"""Daily database backup using SQLite's online backup API (safe while the app is running)."""
import sqlite3
from datetime import date
from pathlib import Path

from . import config

KEEP = 30


def db_path() -> Path | None:
    if not config.DB_URL.startswith("sqlite:///") or ":memory:" in config.DB_URL:
        return None
    return Path(config.DB_URL.removeprefix("sqlite:///"))


def backup_now(target_dir: Path | None = None) -> Path | None:
    src = db_path()
    if not src or not src.exists():
        return None
    target_dir = Path(target_dir or config.BACKUP_DIR)
    target_dir.mkdir(parents=True, exist_ok=True)
    dest = target_dir / f"pharmacy-{date.today().isoformat()}.db"
    with sqlite3.connect(src) as s, sqlite3.connect(dest) as d:
        s.backup(d)
    for old in sorted(target_dir.glob("pharmacy-*.db"))[:-KEEP]:
        old.unlink()
    return dest


def daily_backup() -> Path | None:
    """Make today's backup if it does not exist yet."""
    target = Path(config.BACKUP_DIR) / f"pharmacy-{date.today().isoformat()}.db"
    return None if target.exists() else backup_now()
