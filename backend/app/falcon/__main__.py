"""Import Falcon's backup.

Trial (default): python -m app.falcon "C:\\path\\BACKUP_Thu.dmp"      (or the .zip)
    Builds a separate trial copy in <data folder>\\FalconTrial (its own pharmacy.db, logs and backups),
    starting from empty every time. The everyday database is not touched. run_trial.bat opens it.

Go-live:          python -m app.falcon --go-live "C:\\path\\BACKUP.dmp"
    Loads Falcon into the everyday database. The app must be shut down. A full copy of the current
    database is saved first; then practice data (products, stock, sales, purchases, suppliers, closings)
    is cleared, keeping user accounts and settings, and Falcon's items, stock and history are loaded.
    Refuses to run again once sales or purchases have been made after a go-live.

Both write a check sheet comparing Falcon's figures with the import.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path


def app_running(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1):
            return True
    except Exception:
        return False


def fill_costs_main(dump_path: str) -> int:
    """Everyday database: fill empty cost prices of Falcon items from the backup. Safe to repeat."""
    from app import config
    from app import db as dbmod
    from app.backup import safety_copy
    from app.falcon.dump import Dump, open_dump
    from app.falcon.importer import fill_costs, fill_taxes
    from app.main import init_db
    from app.models import AuditLog
    init_db()
    path = open_dump(dump_path, config.DATA_DIR / "FalconTrial")
    print(f"Saved a copy of the current data: {safety_copy('before-falcon-costs')}")
    with Dump(path) as dump, dbmod.SessionLocal() as db:
        print(f"Reading {path} ...")
        res = fill_costs(db, dump)
        tax = fill_taxes(db, dump)
        db.add(AuditLog(action="falcon_fill_costs", entity="import",
                        detail=json.dumps({"filled": res["filled"], "batches": res["batches"], "tax_updated": tax["updated"]})))
        db.commit()
    print(f"\nCost price filled in for {res['filled']} items ({res['batches']} stock batches with no cost fixed too).")
    print(f"Tax % set from Falcon for {tax['updated']} items" + (f" ({tax['kept']} items you changed yourself were kept)" if tax["kept"] else "") + ".")
    print("Active items by tax rate: " + ", ".join(f"{k}: {v}" for k, v in tax["rates"].items()))
    if res["still_missing"]:
        print(f"{len(res['still_missing'])} items have no cost in Falcon either, e.g.: " + ", ".join(res["still_missing"][:10]))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.falcon", description="Import a Falcon backup")
    ap.add_argument("dump", help="Falcon backup: .dmp file, or a .zip holding it")
    ap.add_argument("--go-live", action="store_true", help="load into the everyday database (not a trial)")
    ap.add_argument("--fill-costs", action="store_true",
                    help="only fill missing cost prices of imported Falcon items in the everyday database")
    ap.add_argument("--yes", action="store_true", help="do not ask for confirmation (go-live)")
    ap.add_argument("--out", help="trial only: folder for the trial data (default: <data folder>\\\\FalconTrial)")
    ap.add_argument("--no-history", action="store_true", help="skip copying past invoices")
    a = ap.parse_args(argv)

    from app import config
    if a.fill_costs:
        return fill_costs_main(a.dump)
    if a.go_live:
        out = config.DATA_DIR
        sheet_name = "falcon-go-live-check.xlsx"
        if app_running(int(os.environ.get("PHARMACY_PORT", "8000"))):
            print("Pharmacy Manager is running. Use 'Shut down app' in its menu (or stop.bat), then try again.")
            return 2
    else:
        # Point the app at the trial database before any app module opens the everyday one.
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
        config.BACKUP_DIR = out / "backups"
        sheet_name = "falcon-trial-check.xlsx"

    assert "app.db" not in sys.modules, "the database must be chosen before the app opens one"
    from sqlalchemy import func, select

    from app import db as dbmod
    from app.main import init_db
    from app.models import AuditLog, Product, PurchaseInvoice, Sale, Setting
    init_db()

    from app.falcon.dump import Dump, DumpError, open_dump
    from app.falcon.importer import run
    from app.falcon.report import write_check_sheet

    try:
        path = open_dump(a.dump, out / "FalconTrial" if a.go_live else out)
    except Exception as e:
        print(f"Cannot open the backup: {e}")
        return 2

    if a.go_live:
        # Read the backup through once before anything is cleared: a damaged or old file must not replace the data.
        from datetime import date
        from app.falcon.importer import check_dump
        print(f"Checking {path} ...")
        try:
            with Dump(path) as dump:
                info = check_dump(dump)
                taken = dump.info().created
        except Exception as e:
            info = {"problem": str(e) or type(e).__name__}
        if info["problem"]:
            print(f"This backup cannot be used: {info['problem']}.\nNothing was changed. Make a new Falcon backup, wait until it "
                  "has finished, copy it here and try again.")
            return 2
        last = info["last_invoice"]
        print(f"Falcon backup taken:       {taken or 'unknown'}")
        print(f"Last invoice in it:        {last:%d %b %Y}" if last else "Last invoice in it:        none")
        print(f"Items in it:               {info['items']}")
        if last and (date.today() - last).days > 1:
            print("\n*** CAREFUL: the last invoice in this backup is " + f"{(date.today() - last).days} days old. "
                  "Is this really the newest Falcon backup? ***\n")
        from app.backup import safety_copy, wipe_data
        with dbmod.SessionLocal() as db:
            n_prod = db.scalar(select(func.count()).select_from(Product))
            n_sales = db.scalar(select(func.count()).select_from(Sale))
            n_purch = db.scalar(select(func.count()).select_from(PurchaseInvoice))
            done = db.get(Setting, "falcon_go_live")
        if done and (n_sales or n_purch):
            info = json.loads(done.value or "{}")
            print(f"Falcon was already loaded on {info.get('at', '?')} and {n_sales} sales / {n_purch} purchases "
                  "have been made since. Loading again would erase them, so nothing was changed.\n"
                  "If you really need to start over, restore the backup 'before-falcon-go-live' from the Backup screen.")
            return 2
        print(f"Everyday database now has: {n_prod} products, {n_sales} sales, {n_purch} purchase invoices.")
        print("These will be cleared (user accounts and settings are kept) and replaced with Falcon's data from")
        print(f"  {path}  (saved {datetime.fromtimestamp(path.stat().st_mtime):%d %b %Y %H:%M})")
        if not a.yes and input('A full copy is saved first. Type GO and press Enter to continue: ').strip().upper() != "GO":
            print("Nothing was changed.")
            return 1
        saved = safety_copy("before-falcon-go-live")
        print(f"Saved a copy of the current data: {saved}")
        wipe_data(keep_user_id=0, remove_other_users=False)

    t0 = time.time()
    try:
        with Dump(path) as dump, dbmod.SessionLocal() as db:
            print(f"Reading {path} ...")
            rep = run(db, dump, history=not a.no_history)
            if a.go_live:
                info = {"at": datetime.now().isoformat(timespec="seconds"), "backup": str(path),
                        "stock_date": rep.stock_date, "opening_at": rep.opening_at}
                s = db.get(Setting, "falcon_go_live") or Setting(key="falcon_go_live")
                s.value = json.dumps(info)
                db.add(s)
                db.add(AuditLog(action="falcon_go_live", entity="import", detail=json.dumps(info)))
            db.commit()
    except DumpError as e:
        print(f"Cannot read this backup: {e}")
        return 2
    if a.go_live:
        # A fresh backup of the go-live data. Replaces today's earlier one, which (if the app ran over
        # midnight) still holds the practice data from before the import.
        from app.backup import backup_now
        try:
            b = backup_now(kind="go-live")
            print(f"Backup of the new data: {b['path']}")
        except Exception as e:
            print(f"Warning: could not make a backup of the new data ({e}). Use Back up now in the app.")
    sheet = write_check_sheet(rep, out / sheet_name)
    print(f"\nDone in {time.time() - t0:.0f} s. Opening stock dated {rep.opening_at}.")
    for k, v in {**rep.counts, **rep.stock}.items():
        print(f"  {k}: {v}")
    print(f"\nDatabase:    {dbmod.engine.url.database}\nCheck sheet: {sheet}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
