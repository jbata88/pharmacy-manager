from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session, contains_eager, joinedload
from pydantic import BaseModel, Field

from .. import config
from ..days import require_open
from ..db import get_db
from ..models import Batch, Product, StockMovement, User
from ..schemas import BatchOut, MovementOut, OpeningStockIn
from ..security import admin_user, audit, current_user
from ..stock import move, one_at_a_time

router = APIRouter(prefix="/api/stock", tags=["stock"])


def batch_out(b: Batch, today: date) -> BatchOut:
    return BatchOut(id=b.id, product_id=b.product_id, product_name=b.product.name, batch_no=b.batch_no,
                    expiry_date=b.expiry_date, qty_on_hand=b.qty_on_hand, cost_per_base_fils=b.cost_per_base_fils,
                    days_to_expiry=(b.expiry_date - today).days if b.expiry_date else None)


@router.get("/batches", response_model=list[BatchOut])
def list_batches(product_id: int | None = None, in_stock_only: bool = True,
                 _: User = Depends(current_user), db: Session = Depends(get_db)):
    stmt = select(Batch).join(Product).options(contains_eager(Batch.product))
    if product_id:
        stmt = stmt.where(Batch.product_id == product_id)
    if in_stock_only:
        stmt = stmt.where(Batch.qty_on_hand > 0)
    today = date.today()
    rows = db.scalars(stmt.order_by(Batch.expiry_date.is_(None), Batch.expiry_date, Product.name)).all()
    return [batch_out(b, today) for b in rows]


@router.get("/expiring", response_model=list[BatchOut])
def expiring(days: int = config.NEAR_EXPIRY_DAYS, _: User = Depends(current_user), db: Session = Depends(get_db)):
    """Batches in stock that are expired or expire within `days`, soonest first."""
    today = date.today()
    rows = db.scalars(select(Batch).options(joinedload(Batch.product)).where(Batch.qty_on_hand > 0, Batch.expiry_date.is_not(None),
                                          Batch.expiry_date <= today + timedelta(days=days))
                      .order_by(Batch.expiry_date)).all()
    return [batch_out(b, today) for b in rows]


@router.get("/low", tags=["stock"])
def low_stock(_: User = Depends(current_user), db: Session = Depends(get_db)):
    """Active products at or below their reorder level (unexpired stock only)."""
    today = date.today()
    sellable = (select(Batch.product_id, func.sum(Batch.qty_on_hand).label("qty"))
                .where(Batch.qty_on_hand > 0, (Batch.expiry_date.is_(None)) | (Batch.expiry_date >= today))
                .group_by(Batch.product_id).subquery())
    rows = db.execute(select(Product.id, Product.name, Product.reorder_level, Product.base_unit_name,
                             func.coalesce(sellable.c.qty, 0))
                      .outerjoin(sellable, sellable.c.product_id == Product.id)
                      .where(Product.active.is_(True), Product.reorder_level > 0,
                             func.coalesce(sellable.c.qty, 0) <= Product.reorder_level)
                      .order_by(Product.name)).all()
    return [{"product_id": r[0], "name": r[1], "reorder_level": r[2], "base_unit_name": r[3], "qty_on_hand": r[4]}
            for r in rows]


@router.get("/movements", response_model=list[MovementOut])
def movements(product_id: int, _: User = Depends(current_user), db: Session = Depends(get_db)):
    return db.scalars(select(StockMovement).join(Batch).where(Batch.product_id == product_id)
                      .order_by(StockMovement.id.desc()).limit(500)).all()


@router.post("/opening", response_model=BatchOut)
@one_at_a_time
def opening_stock(body: OpeningStockIn, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    """Add opening stock for a batch (used when starting out or after migration)."""
    if not db.get(Product, body.product_id):
        raise HTTPException(404, "Product not found")
    require_open(db)
    b = db.scalar(select(Batch).where(Batch.product_id == body.product_id, Batch.batch_no == body.batch_no,
                                      Batch.expiry_date.is_(None) if body.expiry_date is None
                                      else Batch.expiry_date == body.expiry_date))
    if not b:
        b = Batch(product_id=body.product_id, batch_no=body.batch_no, expiry_date=body.expiry_date,
                  cost_per_base_fils=body.cost_per_base_fils)
        db.add(b)
        db.flush()
    else:  # stock added to a batch that is already there: average the cost, like a purchase does
        old = max(0, b.qty_on_hand)
        b.cost_per_base_fils = round((old * b.cost_per_base_fils + body.base_qty * body.cost_per_base_fils) / (old + body.base_qty))
    move(db, b, body.base_qty, "opening", user_id=admin.id, note=body.note)
    audit(db, admin, "opening_stock", "batch", b.id, f"+{body.base_qty}")
    db.commit()
    db.refresh(b)
    return batch_out(b, date.today())


class WriteOffIn(BaseModel):
    batch_id: int
    base_qty: int = Field(gt=0)
    reason: str = Field(pattern="^(expired|damaged|lost|recalled|other)$")
    note: str = ""


@router.post("/write-off", response_model=BatchOut)
@one_at_a_time
def write_off(body: WriteOffIn, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    """Remove expired, damaged or lost stock from a batch. The cost value is recorded as a loss."""
    require_open(db)
    b = db.get(Batch, body.batch_id)
    if not b:
        raise HTTPException(404, "Batch not found")
    if body.base_qty > b.qty_on_hand:
        raise HTTPException(400, f"Only {b.qty_on_hand} in this batch")
    note = body.reason + (f": {body.note.strip()}" if body.note.strip() else "")
    move(db, b, -body.base_qty, "write_off", ref_type="write_off", user_id=admin.id, note=note[:200])
    audit(db, admin, "write_off", "batch", b.id, f"-{body.base_qty} {note} value {body.base_qty * b.cost_per_base_fils}")
    db.commit()
    db.refresh(b)
    return batch_out(b, date.today())
