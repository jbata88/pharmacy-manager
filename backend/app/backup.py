"""Database backups using SQLite's online backup API (safe while the app is running).

- Automatic: every night at 00:00 (laptop's local time) while the app is running, and again at
  Close day. If the laptop was off, asleep or the app closed at midnight, the missed backup is made
  as soon as the app runs again (at start, or within a minute of the laptop waking up).
  Kept in BACKUP_DIR, last 30 kept. If an extra folder is set (USB drive, OneDrive...), the same
  file is copied there; if that folder is unavailable the copy is retried every 15 minutes.
- The result of the latest attempt is kept in BACKUP_DIR/backup-status.json for the Backup page.
- On demand: an admin can download a backup file from the Backup screen.
- Restore: an admin uploads a backup file; the current data is saved first as a safety copy.
"""
import json
import logging
import secrets
import shutil
import sqlite3
import tempfile
import threading
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

from . import config

KEEP = 30
CHECK_EVERY_S = 30          # how often the background job checks whether a backup is due
EXTRA_RETRY = timedelta(minutes=15)
STALE_AFTER = timedelta(hours=36)  # warn if no good backup for this long
log = logging.getLogger("pharmacy.backup")
_lock = threading.Lock()   # one backup at a time (midnight job, Close day, Back up now)
REQUIRED_TABLES = {"products", "batches", "stock_movements", "sales", "users"}


def db_path() -> Path | None:
    if not config.DB_URL.startswith("sqlite:///") or ":memory:" in config.DB_URL:
        return None
    return Path(config.DB_URL.removeprefix("sqlite:///"))


def _copy_db(src: Path, dest: Path) -> None:
    with closing(sqlite3.connect(src)) as s, closing(sqlite3.connect(dest)) as d:
        s.backup(d)


def _copy_checked(src: Path, dest: Path) -> None:
    """Copy via a temp file, check it, then put it in place (a half-written file never replaces a good one)."""
    tmp = dest.with_name(dest.name + ".part")
    tmp.unlink(missing_ok=True)
    _copy_db(src, tmp)
    with closing(sqlite3.connect(tmp)) as c:
        if c.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise RuntimeError("the backup copy failed its check")
    tmp.replace(dest)


def _status_file() -> Path:
    return Path(config.BACKUP_DIR) / "backup-status.json"


def read_status() -> dict:
    try:
        return json.loads(_status_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_status(**changes) -> None:
    st = {**read_status(), **changes}
    try:
        f = _status_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(st, indent=1), encoding="utf-8")
    except OSError as e:
        log.warning("Could not save backup status: %s", e)


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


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


def _today_name() -> str:
    return f"pharmacy-{date.today().isoformat()}.db"


def _copy_extra(dest: Path, result: dict) -> None:
    extra = get_extra_dir()
    if not extra:
        _write_status(extra_ok_at=None, extra_error=None, extra_error_at=None)
        return
    try:
        extra.mkdir(parents=True, exist_ok=True)
        shutil.copy2(dest, extra / dest.name)
        _prune(extra)
        result["extra_path"] = str(extra / dest.name)
        _write_status(extra_ok_at=_now(), extra_path=str(extra / dest.name), extra_error=None, extra_error_at=None)
    except OSError as e:  # USB not plugged in, OneDrive folder gone, etc.
        result["extra_error"] = f"Could not copy to {extra}: {e.strerror or e}"
        _write_status(extra_error=result["extra_error"], extra_error_at=_now())


def backup_now(target_dir: Path | None = None, *, copy_extra: bool = True, kind: str = "manual") -> dict:
    """Write today's backup (replacing an earlier one from today). Returns where it went.
    kind: 'automatic' (midnight or catch-up), 'close-day' or 'manual'."""
    src = db_path()
    if not src or not src.exists():
        return {"path": None, "extra_path": None, "extra_error": None}
    with _lock:
        target_dir = Path(target_dir or config.BACKUP_DIR)
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
            dest = target_dir / _today_name()
            _copy_checked(src, dest)
        except Exception as e:
            msg = getattr(e, "strerror", None) or str(e)
            _write_status(last_error=f"Backup failed: {msg}", last_error_at=_now(), last_error_kind=kind)
            log.error("Backup (%s) failed: %s", kind, e)
            raise
        _prune(target_dir)
        _write_status(last_ok_at=_now(), last_ok_kind=kind, last_ok_path=str(dest), last_ok_size=dest.stat().st_size,
                      last_error=None, last_error_at=None)
        log.info("Backup (%s) saved to %s", kind, dest)
        result = {"path": str(dest), "extra_path": None, "extra_error": None}
        if copy_extra:
            _copy_extra(dest, result)
        return result


def daily_backup() -> dict | None:
    """Make today's backup if it does not exist yet (this is the midnight backup, and the catch-up
    when midnight was missed). Also retries the copy to the second folder if it failed earlier."""
    main = Path(config.BACKUP_DIR) / _today_name()
    if not main.exists():
        return backup_now(kind="automatic")
    extra = get_extra_dir()
    if extra and not (extra / main.name).exists():
        st = read_status()
        last_try = st.get("extra_error_at")
        if not last_try or datetime.now() - datetime.fromisoformat(last_try) >= EXTRA_RETRY:
            with _lock:
                result = {"path": str(main), "extra_path": None, "extra_error": None}
                _copy_extra(main, result)
                return result
    return None


def next_midnight(now: datetime | None = None) -> datetime:
    now = now or datetime.now()
    return datetime.combine(now.date() + timedelta(days=1), datetime.min.time())


def status() -> dict:
    """What the Backup page and the warning banner show."""
    st = read_status()
    warning = None
    ok_at = st.get("last_ok_at")
    if st.get("last_error"):
        warning = st["last_error"]
    elif not ok_at or datetime.now() - datetime.fromisoformat(ok_at) > STALE_AFTER:
        warning = "No backup has been made in the last day. Open the Backup page and press Back up now."
    elif st.get("extra_error"):
        warning = st["extra_error"] + " (the backup on this laptop is fine; it will try again every 15 minutes)"
    return {**st, "next_at": next_midnight().isoformat(timespec="seconds"), "warning": warning,
            "keep": KEEP}


class Scheduler:
    """Background job inside the app: checks every 30 seconds whether today's backup exists and
    makes it if not. The first check after 00:00 makes the nightly backup; after the laptop wakes
    up or the app starts again, the first check makes any missed one. Uses the wall clock, so
    sleep/hibernate do not confuse it."""

    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="daily-backup", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                daily_backup()
            except Exception as e:  # already recorded in the status file; keep trying
                log.warning("Daily backup check failed: %s", e)
            self._stop.wait(CHECK_EVERY_S)


def list_backups() -> list[dict]:
    folder = Path(config.BACKUP_DIR)
    if not folder.exists():
        return []
    return [{"name": f.name, "size": f.stat().st_size, "path": str(f),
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
    with _lock:  # not while the nightly backup is copying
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
        # item numbers start again, so unsaved entries kept by the browser must not be matched to the new items
        c.execute(text("DELETE FROM settings WHERE key = 'data_id'"))
        c.execute(text("INSERT INTO settings (key, value) VALUES ('data_id', :v)"), {"v": secrets.token_hex(4)})
        try:
            c.execute(text("DELETE FROM sqlite_sequence"))  # numbering starts again at 1 (if used)
        except Exception:
            pass
    with engine.connect() as c:
        c.exec_driver_sql("VACUUM")
