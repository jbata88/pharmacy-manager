"""Stock ledger and earliest-expiry-first (FEFO) allocation."""
import functools
import threading
from dataclasses import dataclass
from datetime import date

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Batch, StockMovement


_write_lock = threading.RLock()


def one_at_a_time(fn):
    """Run stock-changing requests one after the other, so two saves at the same moment cannot both read the
    same batch quantity (or the same voucher number) and overwrite each other. The function must commit itself."""
    @functools.wraps(fn)
    def wrapper(*a, **k):
        with _write_lock:
            return fn(*a, **k)
    return wrapper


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
        if take <= 0:
            continue  # already used up by an earlier line of the same sale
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


def last_costs(db: Session, product_ids: list[int]) -> dict[int, float]:
    """Last cost per base unit: the latest purchase price (before bonus), else the cost of the most recently
    received batch (e.g. Falcon opening stock), else the item card's cost price."""
    from .models import Product, ProductUnit, PurchaseLine
    out: dict[int, float] = {}
    if not product_ids:
        return out
    for pid, cost in db.execute(select(Product.id, Product.cost_price_fils).where(Product.id.in_(product_ids))):
        if cost:
            out[pid] = cost
    for pid, cost in db.execute(select(Batch.product_id, Batch.cost_per_base_fils).where(Batch.product_id.in_(product_ids))
                                .order_by(Batch.received_at, Batch.id)):
        if cost:
            out[pid] = cost
    for pid, cost, f in db.execute(select(PurchaseLine.product_id, PurchaseLine.unit_cost_fils, ProductUnit.factor)
                                   .join(ProductUnit, ProductUnit.id == PurchaseLine.unit_id)
                                   .where(PurchaseLine.product_id.in_(product_ids), PurchaseLine.qty > 0).order_by(PurchaseLine.id)):
        if cost:
            out[pid] = cost / (f or 1)
    return out


def next_supplier_code(db: Session) -> str:
    """Next Dealer No: the highest numeric code + 1, five digits like Falcon's (00110, 30020)."""
    from .models import Supplier
    nums = [int(c) for c in db.scalars(select(Supplier.code)) if c and c.isdigit()]
    return f"{(max(nums) if nums else 0) + 1:05d}"


def backfill_supplier_codes(db: Session) -> None:
    """Older databases: Falcon suppliers get their account code back from the notes; others get the next number."""
    import re
    from .models import Supplier
    empty = db.scalars(select(Supplier).where((Supplier.code == "") | Supplier.code.is_(None)).order_by(Supplier.id)).all()
    for s in empty:
        m = re.search(r"Falcon account (\w+)", s.notes or "")
        if m:
            s.code = m.group(1)
    db.flush()
    for s in empty:
        if not s.code:
            s.code = next_supplier_code(db)
            db.flush()
