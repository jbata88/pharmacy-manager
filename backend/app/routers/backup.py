import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from .. import config
from ..backup import backup_now, status as backup_status, safety_copy, wipe_data, get_extra_dir, list_backups, restore_from, snapshot_to_temp, validate_backup
from ..db import SessionLocal, get_db
from ..models import Setting, User
from ..security import admin_user, audit, verify_password

router = APIRouter(prefix="/api/backup", tags=["backup"])
MAX_UPLOAD = 2 * 1024 ** 3


class SettingsIn(BaseModel):
    extra_backup_dir: str = ""


@router.get("")
def info(_: User = Depends(admin_user)):
    return {"data_dir": str(config.DATA_DIR), "backup_dir": str(config.BACKUP_DIR),
            "extra_backup_dir": str(get_extra_dir() or ""), "backups": list_backups(), "status": backup_status()}


@router.get("/status")
def status(_: User = Depends(admin_user)):
    """For the warning banner admins see when backups are failing or overdue."""
    return backup_status()


@router.post("")
def make_backup(admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    try:
        r = backup_now(kind="manual")
    except Exception as e:
        raise HTTPException(500, f"Backup failed: {getattr(e, 'strerror', None) or e}")
    audit(db, admin, "backup", detail=str(r))
    db.commit()
    return r


@router.get("/download")
def download(admin: User = Depends(admin_user)):
    tmp = snapshot_to_temp()
    return FileResponse(tmp, filename=tmp.name, media_type="application/octet-stream",
                        background=BackgroundTask(lambda: (tmp.unlink(missing_ok=True), tmp.parent.rmdir())))


@router.put("/settings")
def save_settings(body: SettingsIn, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    folder = body.extra_backup_dir.strip().strip('"')
    if folder:
        p = Path(folder)
        if not p.is_absolute():
            raise HTTPException(400, r"Enter a full folder path, for example E:\PharmacyBackups")
        try:
            p.mkdir(parents=True, exist_ok=True)
            (p / ".write-test").write_text("ok")
            (p / ".write-test").unlink()
        except OSError as e:
            raise HTTPException(400, f"Cannot write to {p}: {e.strerror or e}. Is the drive plugged in?")
    s = db.get(Setting, "extra_backup_dir") or Setting(key="extra_backup_dir")
    s.value = folder
    db.merge(s)
    audit(db, admin, "backup_settings", detail=folder)
    db.commit()
    return {"extra_backup_dir": folder, "backup": backup_now(kind="manual") if folder else None}


@router.post("/restore")
async def restore(request: Request, admin: User = Depends(admin_user)):
    """Body: the raw backup file. Everyone must sign in again afterwards."""
    with tempfile.TemporaryDirectory(prefix="pharmacy-restore-") as d:
        path = Path(d) / "upload.db"
        size = 0
        with path.open("wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_UPLOAD:
                    raise HTTPException(413, "File is too large")
                f.write(chunk)
        try:
            validate_backup(path)
        except ValueError as e:
            raise HTTPException(400, str(e))
        safety = restore_from(path)
    return {"ok": True, "safety_copy": safety}


class ResetIn(BaseModel):
    confirm: str
    password: str
    remove_other_users: bool = False


RESET_WORDS = "DELETE ALL DATA"


@router.post("/reset")
def reset_all(body: ResetIn, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    """Start with an empty database: products, stock, suppliers, sales, purchases, closings and the
    activity log are removed. A full copy is saved first so this can be undone with Restore."""
    if " ".join(body.confirm.split()).upper() != RESET_WORDS:
        raise HTTPException(400, f'Type {RESET_WORDS} to confirm')
    if not verify_password(body.password, admin.password_hash):
        raise HTTPException(400, "Your password is wrong")
    admin_id = admin.id
    db.close()
    saved = safety_copy("before-reset")
    wipe_data(admin_id, body.remove_other_users)
    with SessionLocal() as s2:
        audit(s2, s2.get(User, admin_id), "reset_all_data", detail=f"safety copy {saved}")
        s2.commit()
    return {"ok": True, "safety_copy": saved}
