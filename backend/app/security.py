"""Password hashing (PBKDF2, standard library) and session tokens."""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta

from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from . import config
from .db import get_db
from .models import AuditLog, User, UserSession

_ITERATIONS = 240_000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), _ITERATIONS).hex()
    return f"pbkdf2_sha256${_ITERATIONS}${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iterations, salt, digest = stored.split("$")
    except ValueError:
        return False
    test = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iterations)).hex()
    return hmac.compare_digest(test, digest)


def create_session(db: Session, user: User) -> str:
    token = secrets.token_hex(32)
    db.add(UserSession(token=token, user_id=user.id,
                       expires_at=datetime.now() + timedelta(hours=config.SESSION_HOURS)))
    db.commit()
    return token


def signed_in_user(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> User:
    """Any valid session, even one that still has to change its password."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Not signed in")
    sess = db.get(UserSession, authorization.removeprefix("Bearer ").strip())
    if not sess or sess.expires_at < datetime.now() or not sess.user.active:
        raise HTTPException(401, "Session expired, please sign in again")
    return sess.user


def current_user(user: User = Depends(signed_in_user)) -> User:
    if user.must_change_password:
        raise HTTPException(403, "Please change your password first")
    return user


def admin_user(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(403, "Admin only")
    return user


def audit(db: Session, user: User | None, action: str, entity: str = "", entity_id: int | None = None,
          detail: str = "") -> None:
    db.add(AuditLog(user_id=user.id if user else None, action=action, entity=entity,
                    entity_id=entity_id, detail=detail))
