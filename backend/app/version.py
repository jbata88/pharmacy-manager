"""A fingerprint of the program files, so the launcher can tell that a running server is from before an update."""
import hashlib
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent


def code_stamp() -> str:
    h = hashlib.sha1()
    files = sorted(APP_DIR.rglob("*.py")) + [APP_DIR / "static" / "index.html"]
    for f in files:
        if f.is_file() and "__pycache__" not in f.parts:
            h.update(str(f.relative_to(APP_DIR)).encode())
            h.update(f.read_bytes())
    return h.hexdigest()[:16]
