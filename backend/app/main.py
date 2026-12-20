"""Pharmacy Manager: FastAPI app. Serves the API under /api and the built UI from ./static."""
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text, select

from .backup import Scheduler
from .db import Base, SessionLocal, add_missing_columns, engine
from .models import User
from .routers import auth, backup, catalog, days, docs, inquiry, years, reports, products, purchases, sales, stock, suppliers
from .security import admin_user, audit, current_user, hash_password, signed_in_user
from fastapi import Depends

STATIC_DIR = Path(__file__).parent / "static"


def init_db() -> None:
    Base.metadata.create_all(engine)
    add_missing_columns(engine)
    with SessionLocal() as db:
        # codes saved before QR support: work out the GTIN so a QR scan finds them too
        from .gs1 import gtin_of, parse
        from .models import Barcode
        for b in db.scalars(select(Barcode).where(Barcode.gtin.is_(None))).all():
            g = gtin_of(b.code)
            if g:
                b.gtin = g
                if parse(b.code) and len(b.code.strip()) > 16:
                    b.kind = "qr"
        db.commit()
        db.execute(text('CREATE INDEX IF NOT EXISTS ix_legacy_product_kind_date ON legacy_history (product_id, kind, doc_date)'))
        from .stock import backfill_supplier_codes
        backfill_supplier_codes(db)
        db.commit()
        if not db.scalar(select(User).limit(1)):
            # First run: one admin account that must change its password at first sign-in.
            db.add(User(username="admin", full_name="Administrator", role="admin",
                        password_hash=hash_password(os.environ.get("PHARMACY_ADMIN_PASSWORD", "admin")),
                        must_change_password=True))
            db.commit()


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    scheduler = Scheduler()  # nightly 00:00 backup, plus catch-up of a missed one (first check runs now)
    if os.environ.get("PHARMACY_NO_SCHEDULER") != "1":
        scheduler.start()
    yield
    scheduler.stop()


app = FastAPI(title="Pharmacy Manager", lifespan=lifespan)
for r in (auth, suppliers, products, catalog, stock, purchases, sales, docs, inquiry, days, backup, years, reports):
    app.include_router(r.router)


from .version import code_stamp  # noqa: E402

BUILD = code_stamp()  # the program files this server was started from


@app.get("/api/health")
def health():
    return {"ok": True, "app": "pharmacy-manager", "build": BUILD, "pid": os.getpid()}


@app.post("/api/shutdown")
def shutdown(user: User = Depends(signed_in_user)):
    """Stop the app (there is no console window to close). Data is already saved."""
    import threading
    with SessionLocal() as db:
        audit(db, user, "shutdown")
        db.commit()
    threading.Timer(0.5, lambda: os._exit(0)).start()
    return {"ok": True}


if STATIC_DIR.exists():
    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = (STATIC_DIR / path).resolve()
        if path and f.is_file() and f.is_relative_to(STATIC_DIR.resolve()):
            return FileResponse(f)
        return FileResponse(STATIC_DIR / "index.html")
