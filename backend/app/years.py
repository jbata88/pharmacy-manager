"""Year-end figures and the year-end backup."""
import shutil
from datetime import date, datetime, time
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import config
from .days import summarize
from .models import Batch, DayClosing, Product, Sale, StockMovement


def stock_at(db: Session, when: datetime, expired_by: date) -> dict:
    """Stock on hand at `when`, valued at cost; plus how much of it had expired by `expired_by`."""
    qty_at = (select(StockMovement.batch_id, func.sum(StockMovement.qty).label("qty"))
              .where(StockMovement.created_at <= when).group_by(StockMovement.batch_id).subquery())
    rows = db.execute(select(Batch.expiry_date, Batch.cost_per_base_fils, qty_at.c.qty, Product.name)
                      .join(qty_at, qty_at.c.batch_id == Batch.id).join(Product)
                      .where(qty_at.c.qty > 0)).all()
    value = sum(q * c for _, c, q, _ in rows)
    expired = [(n, q, q * c) for e, c, q, n in rows if e is not None and e <= expired_by]
    return {"stock_value_fils": value, "stock_batches": len(rows),
            "expired_value_fils": sum(v for _, _, v in expired), "expired_batches": len(expired)}


def unclosed_days_in_year(db: Session, year: int) -> list[date]:
    start, end = datetime(year, 1, 1), datetime.combine(date(year, 12, 31), time.max)
    sale_days = db.scalars(select(func.date(Sale.created_at)).where(Sale.created_at >= start, Sale.created_at <= end)
                           .group_by(func.date(Sale.created_at))).all()
    closed = set(db.scalars(select(DayClosing.business_date).where(DayClosing.status == "closed")).all())
    return sorted(d for d in (date.fromisoformat(str(x)) for x in sale_days) if d not in closed)


def year_summary(db: Session, year: int) -> dict:
    first, last = date(year, 1, 1), date(year, 12, 31)
    today = date.today()
    totals = summarize(db, first, last)
    totals.pop("business_date", None)
    months = []
    for m in range(1, 13):
        m_first = date(year, m, 1)
        if m_first > today:
            break
        m_last = date(year + (m == 12), m % 12 + 1, 1).toordinal() - 1
        s = summarize(db, m_first, date.fromordinal(m_last))
        months.append({"month": f"{year}-{m:02d}", "sales_count": s["sales_count"], "total_fils": s["total_fils"],
                       "cash_fils": s["cash_fils"], "card_fils": s["card_fils"], "credit_fils": s["credit_fils"],
                       "gross_profit_fils": s["gross_profit_fils"], "purchases_fils": s["purchases_fils"]})
    as_of = min(last, today)
    stock = stock_at(db, datetime.combine(as_of, time.max), as_of)
    days_closed = db.scalar(select(func.count(DayClosing.id)).where(
        DayClosing.business_date >= first, DayClosing.business_date <= last, DayClosing.status == "closed"))
    return {"year": year, "stock_as_of": as_of, **totals, **stock, "months": months,
            "days_closed": days_closed, "unclosed_days": unclosed_days_in_year(db, year)}


def year_end_backup(year: int, early_day: date | None = None) -> str | None:
    """A copy kept for good (not part of the 30-day rotation). An early closing gets its own file."""
    from .backup import _copy_db, db_path, get_extra_dir
    src = db_path()
    if not src or not src.exists():
        return None
    folder = Path(config.BACKUP_DIR) / "year-end"
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / (f"year-end-{year}-early-{early_day}.db" if early_day else f"year-end-{year}.db")
    _copy_db(src, dest)
    extra = get_extra_dir()
    if extra:
        try:
            (extra / "year-end").mkdir(parents=True, exist_ok=True)
            shutil.copy2(dest, extra / "year-end" / dest.name)
        except OSError:
            pass
    return str(dest)
