"""Stock ledger and earliest-expiry-first (FEFO) allocation."""
from dataclasses import dataclass
from datetime import date

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Batch, StockMovement


def move(db: Session, batch: Batch, qty: int, kind: str, *, ref_type: str = "", ref_id: int | None = None,
         user_id: int | None = None, note: str = "") -> StockMovement:
    """Record a stock movement and update the batch's cached quantity."""
    if batch.qty_on_hand + qty < 0:
        raise HTTPException(409, f"Batch {batch.batch_no or batch.id} would go below zero")
    batch.qty_on_hand += qty
    mv = StockMovement(batch=batch, qty=qty, kind=kind, ref_type=ref_type, ref_id=ref_id,
                       user_id=user_id, note=note)
    db.add(mv)
    return mv


@dataclass
class Allocation:
    batch: Batch
    qty: int


def sellable_batches(db: Session, product_id: int, today: date | None = None) -> list[Batch]:
    """Batches with stock that are not expired, earliest expiry first; unknown expiry last."""
    today = today or date.today()
    rows = db.scalars(
        select(Batch)
        .where(Batch.product_id == product_id, Batch.qty_on_hand > 0)
        .where((Batch.expiry_date.is_(None)) | (Batch.expiry_date >= today))
    ).all()
    return sorted(rows, key=lambda b: (b.expiry_date is None, b.expiry_date or date.max, b.id))


def allocate_fefo(db: Session, product_id: int, base_qty: int, today: date | None = None) -> list[Allocation]:
    remaining = base_qty
    out: list[Allocation] = []
    batches = sellable_batches(db, product_id, today)
    for b in batches:
        take = min(b.qty_on_hand, remaining)
        out.append(Allocation(b, take))
        remaining -= take
        if remaining == 0:
            return out
    from .models import Product
    p = db.get(Product, product_id)
    have = sum(b.qty_on_hand for b in batches)
    raise HTTPException(409, f"Not enough stock of {p.name if p else 'this item'}: "
                             f"{have} {p.base_unit_name if p else ''} left that is not expired, {base_qty} needed")


def tax_included(amount_fils: int, rate_bp: int) -> int:
    """Tax portion of a tax-inclusive amount, rounded to the nearest fils."""
    if rate_bp <= 0:
        return 0
    return round(amount_fils * rate_bp / (10_000 + rate_bp))
