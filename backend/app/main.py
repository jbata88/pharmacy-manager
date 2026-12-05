"""Pharmacy Manager: FastAPI app. Serves the API under /api and the built UI from ./static."""
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select

from .backup import backup_now, daily_backup
from .db import Base, SessionLocal, engine
from .models import User
from .routers import auth, days, products, purchases, sales, stock, suppliers
from .security import admin_user, audit, current_user, hash_password
from fastapi import Depends

STATIC_DIR = Path(__file__).parent / "static"


def init_db() -> None:
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        if not db.scalar(select(User).limit(1)):
            # First run: one admin account that must change its password at first sign-in.
            db.add(User(username="admin", full_name="Administrator", role="admin",
                        password_hash=hash_password(os.environ.get("PHARMACY_ADMIN_PASSWORD", "admin")),
                        must_change_password=True))
            db.commit()


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    daily_backup()
    yield


app = FastAPI(title="Pharmacy Manager", lifespan=lifespan)
for r in (auth, suppliers, products, stock, purchases, sales, days):
    app.include_router(r.router)


@app.get("/api/health")
def health():
    return {"ok": True, "app": "pharmacy-manager"}


@app.post("/api/shutdown")
def shutdown(user: User = Depends(current_user)):
    """Stop the app (there is no console window to close). Data is already saved."""
    import threading
    with SessionLocal() as db:
        audit(db, user, "shutdown")
        db.commit()
    threading.Timer(0.5, lambda: os._exit(0)).start()
    return {"ok": True}


@app.post("/api/backup", dependencies=[Depends(admin_user)])
def make_backup():
    path = backup_now()
    return {"path": str(path) if path else None}


if STATIC_DIR.exists():
    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = STATIC_DIR / path
        if path and f.is_file():
            return FileResponse(f)
        return FileResponse(STATIC_DIR / "index.html")
