import json
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..days import is_closed
from ..models import Sale, User, YearClosing
from ..security import admin_user, audit, current_user
from ..years import unclosed_days_in_year, year_end_backup, year_summary

router = APIRouter(prefix="/api/years", tags=["close year"])


class CloseYearIn(BaseModel):
    year: int
    notes: str = ""
    early: bool = False  # close the current year before 31 December, up to and including today


def last_day(c: YearClosing) -> date:
    """The last day a closing covers (31 December unless the year was closed early)."""
    return c.closed_through or date(c.year, 12, 31)


def out(c: YearClosing) -> dict:
    return {"id": c.id, "year": c.year, "status": c.status, "closed_by": c.closer.full_name or c.closer.username,
            "closed_at": c.closed_at, "reopened_at": c.reopened_at, "backup_path": c.backup_path, "notes": c.notes,
            "closed_through": last_day(c), "early": last_day(c) < date(c.year, 12, 31),
            "summary": json.loads(c.summary_json)}


@router.get("")
def list_years(_: User = Depends(current_user), db: Session = Depends(get_db)):
    """Years that have activity or a closing record, newest first, with their status."""
    first_sale = db.scalar(select(Sale.created_at).order_by(Sale.created_at).limit(1))
    years = set(range(first_sale.year if first_sale else date.today().year, date.today().year + 1))
    closings = {c.year: c for c in db.scalars(select(YearClosing)).all()}
    years |= set(closings)
    return [{"year": y, "status": closings[y].status if y in closings else "open"} for y in sorted(years, reverse=True)]


@router.get("/{year}/summary")
def summary(year: int, _: User = Depends(current_user), db: Session = Depends(get_db)):
    c = db.scalar(select(YearClosing).where(YearClosing.year == year, YearClosing.status == "closed"))
    if c:  # a closed year shows the figures frozen at closing
        o = out(c)
        # closed early: days after the closing are still open, so show which of those need Close day
        later = {"unclosed_days": unclosed_days_in_year(db, year)} if o["early"] else {}
        return {**o["summary"], **later, "closed": o}
    return {**year_summary(db, year), "closed": None}


@router.post("/close")
def close_year(body: CloseYearIn, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    year, today = body.year, date.today()
    last = date(year, 12, 31)
    early = body.early and year == today.year and today < last
    if early:
        if not is_closed(db, today):
            raise HTTPException(400, "To close the year early, close today first (Close day screen).")
    elif year > today.year or (year == today.year and not (today == last and is_closed(db, today))):
        raise HTTPException(400, f"{year} can be closed after its last day ends: close 31 December {year} first.")
    through = today if early else last
    c = db.scalar(select(YearClosing).where(YearClosing.year == year))
    # a year closed early can be closed again later, to take in the days after the first closing
    if c and c.status == "closed" and last_day(c) >= through:
        raise HTTPException(409, f"{year} is already closed")
    s = year_summary(db, year)
    if s["unclosed_days"]:
        days = ", ".join(str(d) for d in s["unclosed_days"][:10])
        raise HTTPException(400, f"Close these days first (Close day screen): {days}"
                                 + (" and more" if len(s["unclosed_days"]) > 10 else ""))
    if not c:
        c = YearClosing(year=year, closed_by=admin.id)
        db.add(c)
    c.status, c.closed_by, c.closed_at = "closed", admin.id, datetime.now()
    c.closed_through = through
    c.reopened_by = c.reopened_at = None
    c.notes = body.notes
    c.summary_json = json.dumps(s, default=str)
    db.flush()
    audit(db, admin, "close_year", "year", c.id, f"{year} up to {through} total {s['total_fils']}")
    db.commit()
    try:
        c.backup_path = year_end_backup(year, today if early else None) or ""
        db.commit()
    except Exception as e:  # never block closing on a backup problem
        c.backup_path = f"backup failed: {e}"
        db.commit()
    db.refresh(c)
    return out(c)


@router.post("/{year}/reopen")
def reopen_year(year: int, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    c = db.scalar(select(YearClosing).where(YearClosing.year == year))
    if not c or c.status != "closed":
        raise HTTPException(404, f"{year} is not closed")
    c.status, c.reopened_by, c.reopened_at = "reopened", admin.id, datetime.now()
    audit(db, admin, "reopen_year", "year", c.id, str(year))
    db.commit()
    db.refresh(c)
    return out(c)
