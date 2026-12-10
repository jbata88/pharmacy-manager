"""Database backups using SQLite's online backup API (safe while the app is running).

- Automatic: one backup per day (first start of the day, and again at Close day) in BACKUP_DIR,
  last 30 kept. If an extra folder is set (USB drive, OneDrive...), the same file is copied there.
- On demand: an admin can download a backup file from the Backup screen.
- Restore: an admin uploads a backup file; the current data is saved first as a safety copy.
"""
import shutil
import sqlite3
import tempfile
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

from . import config

KEEP = 30
REQUIRED_TABLES = {"products", "batches", "stock_movements", "sales", "users"}


def db_path() -> Path | None:
    if not config.DB_URL.startswith("sqlite:///") or ":memory:" in config.DB_URL:
        return None
    return Path(config.DB_URL.removeprefix("sqlite:///"))


def _copy_db(src: Path, dest: Path) -> None:
    with closing(sqlite3.connect(src)) as s, closing(sqlite3.connect(dest)) as d:
        s.backup(d)


def _prune(folder: Path) -> None:
    for old in sorted(folder.glob("pharmacy-*.db"))[:-KEEP]:
        try:
            old.unlink()
        except OSError:
            pass


def get_extra_dir() -> Path | None:
    from .db import SessionLocal
    from .models import Setting
    with SessionLocal() as db:
        s = db.get(Setting, "extra_backup_dir")
        return Path(s.value) if s and s.value.strip() else None


def backup_now(target_dir: Path | None = None, *, copy_extra: bool = True) -> dict:
    """Write today's backup (replacing an earlier one from today). Returns where it went."""
    src = db_path()
    if not src or not src.exists():
        return {"path": None, "extra_path": None, "extra_error": None}
    target_dir = Path(target_dir or config.BACKUP_DIR)
    target_dir.mkdir(parents=True, exist_ok=True)
    dest = target_dir / f"pharmacy-{date.today().isoformat()}.db"
    _copy_db(src, dest)
    _prune(target_dir)
    result = {"path": str(dest), "extra_path": None, "extra_error": None}
    extra = get_extra_dir() if copy_extra else None
    if extra:
        try:
            extra.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dest, extra / dest.name)
            _prune(extra)
            result["extra_path"] = str(extra / dest.name)
        except OSError as e:  # USB not plugged in, etc.
            result["extra_error"] = f"Could not copy to {extra}: {e.strerror or e}"
    return result


def daily_backup() -> dict | None:
    """Make today's backup if it does not exist yet."""
    target = Path(config.BACKUP_DIR) / f"pharmacy-{date.today().isoformat()}.db"
    return None if target.exists() else backup_now()


def list_backups() -> list[dict]:
    folder = Path(config.BACKUP_DIR)
    if not folder.exists():
        return []
    return [{"name": f.name, "size": f.stat().st_size,
             "modified": datetime.fromtimestamp(f.stat().st_mtime).isoformat(timespec="seconds")}
            for f in sorted(folder.glob("pharmacy-*.db"), reverse=True)]


def snapshot_to_temp() -> Path:
    """A consistent copy of the live database in a temp file (for download)."""
    src = db_path()
    if not src or not src.exists():
        raise FileNotFoundError("No database file")
    tmp = Path(tempfile.mkdtemp(prefix="pharmacy-dl-")) / f"pharmacy-backup-{datetime.now():%Y-%m-%d-%H%M}.db"
    _copy_db(src, tmp)
    return tmp


def validate_backup(path: Path) -> None:
    try:
        with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as c:
            if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("The backup file is damaged")
            tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    except sqlite3.DatabaseError:
        raise ValueError("This is not a Pharmacy Manager backup file")
    if not REQUIRED_TABLES <= tables:
        raise ValueError("This is not a Pharmacy Manager backup file")


def restore_from(path: Path) -> str:
    """Replace the live database with the backup at `path`. Returns the safety copy's path."""
    from .db import engine
    validate_backup(path)
    live = db_path()
    safety_dir = Path(config.BACKUP_DIR)
    safety_dir.mkdir(parents=True, exist_ok=True)
    safety = safety_dir / f"before-restore-{datetime.now():%Y-%m-%d-%H%M%S}.db"
    _copy_db(live, safety)
    engine.dispose()  # close pooled connections before overwriting
    _copy_db(path, live)
    engine.dispose()
    from .main import init_db  # an older backup may lack newer tables or columns
    init_db()
    return str(safety)


def safety_copy(prefix: str) -> str:
    """A one-off copy of the live database kept in the backups folder (not rotated)."""
    src = db_path()
    folder = Path(config.BACKUP_DIR)
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"{prefix}-{datetime.now():%Y-%m-%d-%H%M%S}.db"
    _copy_db(src, dest)
    return str(dest)


def wipe_data(keep_user_id: int, remove_other_users: bool) -> None:
    """Delete all business data. Keeps settings and user accounts (or only `keep_user_id`)."""
    from sqlalchemy import text
    from .db import Base, engine
    keep = {"users", "settings", "user_sessions"}
    with engine.begin() as c:
        for t in reversed(Base.metadata.sorted_tables):
            if t.name not in keep:
                c.execute(t.delete())
        if remove_other_users:
            c.execute(text("DELETE FROM user_sessions WHERE user_id != :u"), {"u": keep_user_id})
            c.execute(text("DELETE FROM users WHERE id != :u"), {"u": keep_user_id})
        try:
            c.execute(text("DELETE FROM sqlite_sequence"))  # numbering starts again at 1 (if used)
        except Exception:
            pass
    with engine.connect() as c:
        c.exec_driver_sql("VACUUM")
