"""Business-day helpers: summaries and the closed-day lock."""
from datetime import date, datetime, time

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import DayClosing, PurchaseInvoice, Sale, SaleLine, StockDoc


def is_closed(db: Session, day: date) -> bool:
    return db.scalar(select(DayClosing.id).where(DayClosing.business_date == day,
                                                 DayClosing.status == "closed")) is not None


def is_year_closed(db: Session, day: date) -> bool:
    """Is this day locked by its year's closing? A year closed early locks only the days up to the closing."""
    from .models import YearClosing
    c = db.scalar(select(YearClosing).where(YearClosing.year == day.year, YearClosing.status == "closed"))
    return c is not None and (c.closed_through is None or day <= c.closed_through)


def require_open(db: Session, day: date | None = None) -> None:
    day = day or date.today()
    if is_year_closed(db, day):
        raise HTTPException(423, f"The year {day.year} is closed. An admin can reopen it from Close year.")
    if is_closed(db, day):
        raise HTTPException(423, f"The day {day} is closed. An admin can reopen it from Close day.")


def summarize(db: Session, day: date, last_day: date | None = None) -> dict:
    """Totals for one day, or for day..last_day inclusive."""
    start, end = datetime.combine(day, time.min), datetime.combine(last_day or day, time.max)
    in_day = (Sale.created_at >= start, Sale.created_at <= end)
    done = (*in_day, Sale.status == "completed")
    count, total, tax = db.execute(select(func.count(Sale.id), func.coalesce(func.sum(Sale.total_fils), 0),
                                          func.coalesce(func.sum(Sale.tax_fils), 0)).where(*done)).one()
    voids, void_total = db.execute(select(func.count(Sale.id), func.coalesce(func.sum(Sale.total_fils), 0))
                                   .where(*in_day, Sale.status == "void")).one()
    discount = db.scalar(select(func.coalesce(func.sum(Sale.discount_fils), 0)).where(*done))
    cost = db.scalar(select(func.coalesce(func.sum(SaleLine.cost_fils), 0)).join(Sale).where(*done))
    by = {"cash": 0, "card": 0, "credit": 0}
    for m, amt in db.execute(select(Sale.payment_method, func.sum(Sale.total_fils)).where(*done)
                             .group_by(Sale.payment_method)):
        by[m] = amt
    purchase_count, purchases = db.execute(
        select(func.count(PurchaseInvoice.id), func.coalesce(func.sum(PurchaseInvoice.total_fils), 0))
        .where(PurchaseInvoice.created_at >= start, PurchaseInvoice.created_at <= end)).one()
    in_docs = (StockDoc.created_at >= start, StockDoc.created_at <= end)
    ret_count, returns, ret_tax, ret_cost = db.execute(
        select(func.count(StockDoc.id), func.coalesce(func.sum(StockDoc.total_fils), 0),
               func.coalesce(func.sum(StockDoc.tax_fils), 0), func.coalesce(func.sum(StockDoc.cost_fils), 0))
        .where(*in_docs, StockDoc.kind == "sale_return")).one()
    cash_refund = db.scalar(select(func.coalesce(func.sum(StockDoc.total_fils), 0))
                            .where(*in_docs, StockDoc.kind == "sale_return", StockDoc.payment_method == "cash"))
    purchase_returns = db.scalar(select(func.coalesce(func.sum(StockDoc.total_fils), 0))
                                 .where(*in_docs, StockDoc.kind == "purchase_return"))
    return {"business_date": day, "sales_count": count,
            "return_count": ret_count, "returns_fils": returns, "cash_refund_fils": cash_refund,
            "net_sales_fils": total - returns, "purchase_returns_fils": purchase_returns, "void_count": voids, "total_fils": total,
            "cash_fils": by["cash"], "card_fils": by["card"], "credit_fils": by["credit"], "tax_fils": tax,
            "gross_profit_fils": total - tax - cost - (returns - ret_tax - ret_cost), "purchases_fils": purchases,
            "purchase_count": purchase_count, "discount_fils": discount, "void_fils": void_total}


def unclosed_days(db: Session, before: date) -> list[date]:
    """Past days that had sales but were never closed (newest first, max 30)."""
    closed = select(DayClosing.business_date).where(DayClosing.status == "closed")
    day = func.date(Sale.created_at)
    rows = db.scalars(select(day).where(Sale.created_at < datetime.combine(before, time.min), day.not_in(closed))
                      .group_by(day).order_by(day.desc()).limit(30)).all()
    return [date.fromisoformat(str(d)) for d in rows]
