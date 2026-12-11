"""Trial import of Falcon's backup.

    python -m app.falcon "C:\\path\\BACKUP_Thu.dmp"            (or the .zip)

Builds a separate trial copy of the app's data in <data folder>\FalconTrial (its own pharmacy.db,
logs and backups), starting from empty every time, so it can be run again with a newer backup.
The everyday database is not touched. Writes a check sheet (falcon-trial-check.xlsx) in the same
folder comparing Falcon's figures with the import. run_trial.bat opens the app on that copy.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.falcon", description="Trial import of a Falcon backup")
    ap.add_argument("dump", help="Falcon backup: .dmp file, or a .zip holding it")
    ap.add_argument("--out", help="folder for the trial data and check sheet (default: <data folder>\\FalconTrial)")
    ap.add_argument("--no-history", action="store_true", help="skip copying past invoices")
    a = ap.parse_args(argv)

    # Point the app at the trial database before any app module opens the everyday one.
    from app import config
    out = Path(a.out) if a.out else config.DATA_DIR / "FalconTrial"
    out.mkdir(parents=True, exist_ok=True)
    if out.resolve() == config.DATA_DIR.resolve():
        print("The trial must go in its own folder, not the everyday data folder.")
        return 2
    trial = out / "pharmacy.db"
    for suffix in ("", "-wal", "-shm"):
        Path(str(trial) + suffix).unlink(missing_ok=True)
    os.environ["PHARMACY_DB_URL"] = f"sqlite:///{trial.as_posix()}"
    config.DB_URL = os.environ["PHARMACY_DB_URL"]

    assert "app.db" not in sys.modules, "the trial database must be chosen before the app opens one"
    from app import db as dbmod
    from app.main import init_db
    init_db()

    from app.falcon.dump import Dump, DumpError, open_dump
    from app.falcon.importer import run
    from app.falcon.report import write_check_sheet

    t0 = time.time()
    try:
        path = open_dump(a.dump, out)
        with Dump(path) as dump, dbmod.SessionLocal() as db:
            print(f"Reading {path} ...")
            rep = run(db, dump, history=not a.no_history)
            db.commit()
    except DumpError as e:
        print(f"Cannot read this backup: {e}")
        return 2
    sheet = write_check_sheet(rep, out / "falcon-trial-check.xlsx")
    print(f"\nDone in {time.time() - t0:.0f} s.")
    for k, v in {**rep.counts, **rep.stock}.items():
        print(f"  {k}: {v}")
    print(f"\nTrial database: {trial}\nCheck sheet:    {sheet}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
