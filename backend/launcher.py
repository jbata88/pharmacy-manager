"""Start Pharmacy Manager in the background (no console window) and open the browser.

Run with pythonw.exe on Windows. If the app is already running, it just opens the browser.
Logs go to <data dir>/pharmacy.log; the process id is kept in <data dir>/pharmacy.pid.
"""
import json
import logging
import os
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import config  # noqa: E402

HOST, PORT = "127.0.0.1", int(os.environ.get("PHARMACY_PORT", "8000"))
URL = f"http://{HOST}:{PORT}/"


def already_running() -> bool:
    try:
        with urllib.request.urlopen(URL + "api/health", timeout=1) as r:
            return json.load(r).get("app") == "pharmacy-manager"
    except Exception:
        return False


def open_when_ready() -> None:
    for _ in range(120):
        if already_running():
            webbrowser.open(URL)
            return
        time.sleep(0.25)


def main() -> None:
    if already_running():
        webbrowser.open(URL)
        return
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=config.DATA_DIR / "pharmacy.log", level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    (config.DATA_DIR / "pharmacy.pid").write_text(str(os.getpid()))
    threading.Thread(target=open_when_ready, daemon=True).start()
    import uvicorn
    from app.main import app
    try:
        # log_config=None: pythonw has no console, so uvicorn must not log to stdout.
        uvicorn.run(app, host=HOST, port=PORT, log_config=None)
    except Exception:
        logging.exception("Server stopped with an error")
        raise


if __name__ == "__main__":
    main()
