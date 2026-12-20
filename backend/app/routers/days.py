from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..days import summarize, unclosed_days
from ..db import get_db
from ..models import DayClosing, User
from ..security import admin_user, audit, current_user

router = APIRouter(prefix="/api/days", tags=["close day"])


class CloseIn(BaseModel):
    business_date: date | None = None  # defaults to today
    opening_cash_fils: int = Field(default=0, ge=0)  # float left in the drawer from the morning
    counted_cash_fils: int | None = Field(default=None, ge=0)
    notes: str = ""


def closing_out(c: DayClosing) -> dict:
    expected = c.opening_cash_fils + c.cash_fils - (c.cash_refund_fils or 0)
    return {
        "id": c.id, "business_date": c.business_date, "status": c.status,
        "closed_by": c.closer.full_name or c.closer.username, "closed_at": c.closed_at,
        "sales_count": c.sales_count, "return_count": c.return_count or 0, "returns_fils": c.returns_fils or 0,
        "cash_refund_fils": c.cash_refund_fils or 0, "net_sales_fils": c.total_fils - (c.returns_fils or 0),
        "purchase_returns_fils": c.purchase_returns_fils or 0, "void_count": c.void_count, "total_fils": c.total_fils,
        "cash_fils": c.cash_fils, "card_fils": c.card_fils, "credit_fils": c.credit_fils, "tax_fils": c.tax_fils,
        "gross_profit_fils": c.gross_profit_fils, "purchases_fils": c.purchases_fils,
        "purchase_count": c.purchase_count, "discount_fils": c.discount_fils, "void_fils": c.void_fils,
        "opening_cash_fils": c.opening_cash_fils, "expected_cash_fils": expected,
        "counted_cash_fils": c.counted_cash_fils,
        "cash_difference_fils": None if c.counted_cash_fils is None else c.counted_cash_fils - expected,
        "notes": c.notes, "reopened_at": c.reopened_at,
    }


@router.get("/status")
def status(_: User = Depends(current_user), db: Session = Depends(get_db)):
    today = date.today()
    c = db.scalar(select(DayClosing).where(DayClosing.business_date == today))
    return {"today": today, "today_closed": bool(c and c.status == "closed"),
            "unclosed_days": unclosed_days(db, today)}


@router.get("/summary")
def day_summary(day: date | None = None, _: User = Depends(current_user), db: Session = Depends(get_db)):
    return summarize(db, day or date.today())


@router.post("/close")
def close_day(body: CloseIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    day = body.business_date or date.today()
    if day > date.today():
        raise HTTPException(400, "You cannot close a future day")
    from ..days import is_year_closed
    if is_year_closed(db, day.year):
        raise HTTPException(423, f"The year {day.year} is closed. Reopen the year first.")
    c = db.scalar(select(DayClosing).where(DayClosing.business_date == day))
    if c and c.status == "closed":
        raise HTTPException(409, f"{day} is already closed")
    s = summarize(db, day)
    if not c:
        c = DayClosing(business_date=day, closed_by=user.id)
        db.add(c)
    s.pop("business_date")
    s.pop("net_sales_fils")
    for k, v in s.items():
        setattr(c, k, v)
    c.status, c.closed_by, c.closed_at = "closed", user.id, datetime.now()
    c.opening_cash_fils, c.counted_cash_fils, c.notes = body.opening_cash_fils, body.counted_cash_fils, body.notes
    c.reopened_at = c.reopened_by = None
    db.flush()
    audit(db, user, "close_day", "day", c.id, f"{day} total {c.total_fils}")
    db.commit()
    db.refresh(c)
    out = closing_out(c)
    from ..backup import backup_now
    try:
        out["backup"] = backup_now(kind="close-day")  # end-of-day backup (also copied to the extra folder if set)
    except Exception as e:  # never block closing the day on a backup problem
        out["backup"] = {"path": None, "extra_error": str(e)}
    return out


@router.get("")
def list_closings(limit: int = 60, _: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(DayClosing).order_by(DayClosing.business_date.desc()).limit(min(limit, 400))).all()
    return [closing_out(c) for c in rows]


@router.post("/{day}/reopen")
def reopen_day(day: date, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    c = db.scalar(select(DayClosing).where(DayClosing.business_date == day))
    if not c or c.status != "closed":
        raise HTTPException(404, f"{day} is not closed")
    from ..days import is_year_closed
    if is_year_closed(db, day.year):
        raise HTTPException(423, f"The year {day.year} is closed. Reopen the year first.")
    c.status, c.reopened_by, c.reopened_at = "reopened", admin.id, datetime.now()
    audit(db, admin, "reopen_day", "day", c.id, str(day))
    db.commit()
    db.refresh(c)
    return closing_out(c)
