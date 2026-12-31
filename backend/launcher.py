"""Start Pharmacy Manager in the background (no console window) and open the browser.

Run with pythonw.exe on Windows. Shows a small "starting" window with a progress bar until the
app is ready, then opens the browser. If the app is already running, it just opens the browser.

Everything the launcher does is written to <data dir>\\launcher.log (send this file if the app
does not open). Server messages go to <data dir>\\pharmacy.log.
"""
import json
import logging
import os
import queue
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

HOST, PORT = "127.0.0.1", int(os.environ.get("PHARMACY_PORT", "8000"))
URL = f"http://{HOST}:{PORT}/"
START_TIMEOUT = 90  # seconds

log = logging.getLogger("launcher")


def setup_logging() -> Path:
    from app import config
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(config.DATA_DIR / "launcher.log", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    server_handler = logging.FileHandler(config.DATA_DIR / "pharmacy.log", encoding="utf-8")
    server_handler.setFormatter(handler.formatter)
    logging.getLogger("uvicorn").addHandler(server_handler)  # children (error, access) propagate here
    return config.DATA_DIR


def probe(tries: int = 1) -> str:
    """Ask who is on the port. A busy app can be slow to answer, so with tries > 1 'other' is only believed
    after asking again."""
    for i in range(tries):
        state = _probe()
        if state != "other" or i == tries - 1:
            return state
        time.sleep(1)
    return "other"


def _probe() -> str:
    """'ours' if Pharmacy Manager answers, 'old' if it answers but runs the files from before an update,
    'other' if something else holds the port, '' if nothing."""
    try:
        with urllib.request.urlopen(URL + "api/health", timeout=3) as r:
            data = json.load(r)
            if not data.get("ok"):
                return "other"
            from app.version import code_stamp
            return "ours" if data.get("build") == code_stamp() else "old"
    except urllib.error.URLError as e:
        return "" if isinstance(e.reason, (ConnectionRefusedError, TimeoutError, OSError)) else "other"
    except Exception:
        return "other"


def open_browser() -> None:
    """Try several ways; a hidden pythonw process can't always use the default one."""
    attempts = []
    if sys.platform == "win32":
        attempts.append(("os.startfile", lambda: os.startfile(URL)))  # type: ignore[attr-defined]
        attempts.append(("cmd start", lambda: subprocess.Popen(
            ["cmd", "/c", "start", "", URL], creationflags=0x08000000)))  # CREATE_NO_WINDOW
    attempts.append(("webbrowser", lambda: webbrowser.open(URL) or (_ for _ in ()).throw(RuntimeError("returned False"))))
    for name, fn in attempts:
        try:
            fn()
            log.info("Opened browser with %s", name)
            return
        except Exception as e:
            log.warning("Could not open browser with %s: %s", name, e)
    log.error("All ways of opening the browser failed; open %s by hand", URL)


class Splash:
    """Small always-on-top window with an indeterminate progress bar. No-op if tkinter is missing."""

    def __init__(self) -> None:
        self.root = None
        self.q: queue.Queue = queue.Queue()
        try:
            import tkinter as tk
            from tkinter import ttk
        except Exception as e:
            log.warning("No splash window (tkinter unavailable: %s)", e)
            return
        self.tk = tk
        try:
            root = tk.Tk()
        except Exception as e:
            log.warning("No splash window (%s)", e)
            return
        root.title("Pharmacy Manager")
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        w, h = 380, 130
        root.geometry(f"{w}x{h}+{(root.winfo_screenwidth() - w) // 2}+{(root.winfo_screenheight() - h) // 3}")
        frame = tk.Frame(root, bg="#12343b", padx=22, pady=18)
        frame.pack(fill="both", expand=True)
        self.frame = frame
        tk.Label(frame, text="Pharmacy Manager", fg="white", bg="#12343b", font=("Segoe UI", 14, "bold")).pack(anchor="w")
        self.status = tk.StringVar(value="Starting, please wait...")
        tk.Label(frame, textvariable=self.status, fg="#cfe3e0", bg="#12343b", font=("Segoe UI", 10),
                 wraplength=w - 44, justify="left").pack(anchor="w", pady=(4, 10))
        style = ttk.Style(root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("P.Horizontal.TProgressbar", troughcolor="#1f4a52", background="#2bb39a", bordercolor="#12343b")
        self.bar = ttk.Progressbar(frame, mode="indeterminate", length=w - 44, style="P.Horizontal.TProgressbar")
        self.bar.pack(anchor="w")
        self.bar.start(12)
        self.root = root

    # The worker thread never touches Tk directly: it queues commands that the Tk thread runs.
    def set(self, text: str) -> None:
        self.q.put(("set", text))

    def fail(self, text: str) -> None:
        self.q.put(("fail", text))

    def close(self, delay_ms: int = 0) -> None:
        self.q.put(("close", delay_ms))

    def _poll(self) -> None:
        try:
            while True:
                cmd, arg = self.q.get_nowait()
                if cmd == "set":
                    self.status.set(arg)
                elif cmd == "fail":
                    self.bar.stop()
                    self.status.set(arg)
                    self.root.geometry("380x200")
                    self.tk.Button(self.frame, text="Close", command=self.root.destroy).pack(anchor="e", pady=(8, 0))
                elif cmd == "close":
                    self.root.after(arg, self.root.destroy)
        except queue.Empty:
            pass
        self.root.after(100, self._poll)

    def run(self) -> None:
        if self.root:
            self.root.after(100, self._poll)
            self.root.mainloop()


def stop_old_server() -> bool:
    """An update was installed while the app was still running: stop the old server so the new files are used."""
    from app import config
    pidfile = config.DATA_DIR / "pharmacy.pid"
    try:
        pid = int(pidfile.read_text().strip())
    except Exception:
        log.warning("Old server is running but there is no pid file")
        return False
    log.info("Stopping the old server (pid %s) so the updated program starts", pid)
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/pid", str(pid), "/f"], capture_output=True, creationflags=0x08000000)
        else:
            import signal
            os.kill(pid, signal.SIGTERM)
    except Exception as e:
        log.warning("Could not stop pid %s: %s", pid, e)
    deadline = time.time() + 15
    while time.time() < deadline:
        if probe() == "":
            return True
        time.sleep(0.25)
    return False


def start_server():
    import uvicorn
    from app.main import app
    from app import config
    (config.DATA_DIR / "pharmacy.pid").write_text(str(os.getpid()))
    # log_config=None: pythonw has no console, so uvicorn must not log to stdout.
    server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=PORT, log_config=None))
    t = threading.Thread(target=server.run, name="server", daemon=False)
    t.start()
    return server, t


def main() -> None:
    try:
        data_dir = setup_logging()
    except Exception:
        data_dir = HERE
        logging.basicConfig(filename=HERE / "launcher.log", level=logging.INFO)
    log.info("Launcher started: python=%s pid=%s", sys.executable, os.getpid())
    try:
        splash = Splash()
    except Exception:
        log.warning("Splash window failed:\n%s", traceback.format_exc())
        splash = Splash.__new__(Splash)
        splash.root = None
        splash.q = queue.Queue()

    def work():
        try:
            state = probe(tries=4)
            if state == "old":
                splash.set("Restarting to use the updated program...")
                if not stop_old_server():
                    msg = ("Pharmacy Manager is still running from before the update. Click \"Shut down app\" "
                           "in its menu (or restart the laptop), then start it again.")
                    log.error(msg)
                    splash.fail(msg)
                    return
                state = probe()
            if state == "ours":
                log.info("Already running; opening browser")
                splash.set("Already running. Opening your browser...")
                open_browser()
                splash.close(800)
                return
            if state == "other":
                msg = (f"Another program is using port {PORT}, so Pharmacy Manager cannot start. "
                       f"Restart the laptop and try again.")
                log.error(msg)
                splash.fail(msg)
                return
            splash.set("Starting the database and server...")
            server, thread = start_server()
            deadline = time.time() + START_TIMEOUT
            while time.time() < deadline:
                if probe() in ("ours", "old"):
                    log.info("Server is ready")
                    splash.set("Ready. Opening your browser...")
                    open_browser()
                    splash.close(1200)
                    return
                if not thread.is_alive():
                    break
                time.sleep(0.25)
            msg = f"Pharmacy Manager did not start. Please send the file {data_dir / 'launcher.log'}."
            log.error("Server not ready (thread alive=%s)", thread.is_alive())
            splash.fail(msg)
        except Exception:
            log.error("Launcher failed:\n%s", traceback.format_exc())
            splash.fail(f"Something went wrong. Please send the file {data_dir / 'launcher.log'}.")

    worker = threading.Thread(target=work, name="launcher", daemon=True)
    worker.start()
    splash.run()      # returns when the splash closes (or at once if there is no splash)
    worker.join()     # the server thread keeps the process alive after this


if __name__ == "__main__":
    main()
