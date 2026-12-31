from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Setting, User, UserSession
from ..schemas import ChangePasswordIn, LoginIn, LoginOut, MeOut, UserCreate, UserOut, UserUpdate
from ..security import (admin_user, audit, create_session, current_user, hash_password,
                        signed_in_user, verify_password)

router = APIRouter(prefix="/api", tags=["auth"])


def _me(db: Session, user: User) -> MeOut:
    s = db.get(Setting, "data_id")
    return MeOut.model_validate(user).model_copy(update={"data_id": s.value if s else ""})


@router.post("/auth/login", response_model=LoginOut)
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.username == body.username.strip().lower()))
    if not user or not user.active or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Wrong username or password")
    return LoginOut(token=create_session(db, user), user=_me(db, user))


@router.post("/auth/logout")
def logout(user: User = Depends(signed_in_user), db: Session = Depends(get_db)):
    db.query(UserSession).filter(UserSession.user_id == user.id).delete()
    db.commit()
    return {"ok": True}


@router.get("/auth/me", response_model=MeOut)
def me(user: User = Depends(signed_in_user), db: Session = Depends(get_db)):
    return _me(db, user)


@router.post("/auth/change-password")
def change_password(body: ChangePasswordIn, user: User = Depends(signed_in_user), db: Session = Depends(get_db)):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, "Current password is wrong")
    user = db.merge(user)
    user.password_hash = hash_password(body.new_password)
    user.must_change_password = False
    audit(db, user, "change_password", "user", user.id)
    db.commit()
    return {"ok": True}


@router.get("/users", response_model=list[UserOut])
def list_users(_: User = Depends(admin_user), db: Session = Depends(get_db)):
    return db.scalars(select(User).order_by(User.username)).all()


@router.post("/users", response_model=UserOut)
def create_user(body: UserCreate, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    name = body.username.strip().lower()
    if db.scalar(select(User).where(User.username == name)):
        raise HTTPException(409, "Username already exists")
    u = User(username=name, full_name=body.full_name, role=body.role,
             password_hash=hash_password(body.password), must_change_password=True)
    db.add(u)
    db.flush()
    audit(db, admin, "create_user", "user", u.id, f"{name} ({body.role})")
    db.commit()
    return u


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: int, body: UserUpdate, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    u = db.get(User, user_id)
    if not u:
        raise HTTPException(404, "User not found")
    if u.id == admin.id and (body.active is False or body.role == "user"):
        raise HTTPException(400, "You cannot deactivate or demote yourself")
    if body.full_name is not None:
        u.full_name = body.full_name
    if body.role is not None:
        u.role = body.role
    if body.active is not None:
        u.active = body.active
    if body.reset_password:
        u.password_hash = hash_password(body.reset_password)
        u.must_change_password = True
    audit(db, admin, "update_user", "user", u.id, body.model_dump_json(exclude_none=True, exclude={"reset_password"}))
    db.commit()
    return u
