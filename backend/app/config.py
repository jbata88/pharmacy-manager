"""Runtime settings. Everything can be overridden with environment variables."""
import os
from pathlib import Path


def _default_data_dir() -> Path:
    # On Windows keep data under %LOCALAPPDATA%\PharmacyManager, elsewhere ./data
    base = os.environ.get("LOCALAPPDATA")
    if base:
        return Path(base) / "PharmacyManager"
    return Path(__file__).resolve().parents[2] / "data"


DATA_DIR = Path(os.environ.get("PHARMACY_DATA_DIR", _default_data_dir()))
DB_URL = os.environ.get("PHARMACY_DB_URL", f"sqlite:///{(DATA_DIR / 'pharmacy.db').as_posix()}")
BACKUP_DIR = Path(os.environ.get("PHARMACY_BACKUP_DIR", DATA_DIR / "backups"))
SESSION_HOURS = int(os.environ.get("PHARMACY_SESSION_HOURS", "12"))
# Days before expiry at which a batch counts as "near expiry" on dashboards.
NEAR_EXPIRY_DAYS = int(os.environ.get("PHARMACY_NEAR_EXPIRY_DAYS", "90"))
