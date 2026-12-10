from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from ..db import get_db
from ..models import Barcode, Batch, Product, ProductUnit, PurchaseLine, SaleLine, User
from ..schemas import ProductIn, ProductOut
from ..security import admin_user, audit, current_user

router = APIRouter(prefix="/api/products", tags=["products"])


def to_out(db: Session, p: Product) -> ProductOut:
    today = date.today()
    qty = db.scalar(select(func.coalesce(func.sum(Batch.qty_on_hand), 0))
                    .where(Batch.product_id == p.id, Batch.qty_on_hand > 0))
    sellable, nearest = db.execute(
        select(func.coalesce(func.sum(Batch.qty_on_hand), 0), func.min(Batch.expiry_date))
        .where(Batch.product_id == p.id, Batch.qty_on_hand > 0,
               (Batch.expiry_date.is_(None)) | (Batch.expiry_date >= today))
    ).one()
    return ProductOut.model_validate({
        **{c: getattr(p, c) for c in ProductOut.model_fields if hasattr(p, c) and c not in ("barcodes", "units")},
        "units": p.units,
        "barcodes": [b.code for b in p.barcodes],
        "qty_on_hand": qty,
        "sellable_qty": sellable,
        "nearest_expiry": nearest,
    })


def _validate(body: ProductIn) -> None:
    if sum(1 for u in body.units if u.factor == 1) != 1:
        raise HTTPException(400, "Exactly one unit must have factor 1 (the base unit)")
    names = [u.name.strip().lower() for u in body.units]
    if len(set(names)) != len(names):
        raise HTTPException(400, "Unit names must be different")


def _set_barcodes(db: Session, p: Product, codes: list[str]) -> None:
    codes = sorted({c.strip() for c in codes if c.strip()})
    taken = db.scalars(select(Barcode).where(Barcode.code.in_(codes), Barcode.product_id != (p.id or 0))).first()
    if taken:
        raise HTTPException(409, f"Barcode {taken.code} already belongs to another product")
    keep = {b.code: b for b in p.barcodes}
    p.barcodes = [keep.get(c) or Barcode(code=c) for c in codes]


@router.get("", response_model=list[ProductOut])
def search_products(q: str = "", include_inactive: bool = False, in_stock: bool = False, limit: int = 50,
                    _: User = Depends(current_user), db: Session = Depends(get_db)):
    stmt = select(Product).options(selectinload(Product.units), selectinload(Product.barcodes))
    if not include_inactive:
        stmt = stmt.where(Product.active.is_(True))
    if q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Product.name.ilike(like), Product.generic_name.ilike(like),
                              Product.id.in_(select(Barcode.product_id).where(Barcode.code == q.strip()))))
    if in_stock:
        today = date.today()
        stmt = stmt.where(Product.id.in_(select(Batch.product_id).where(
            Batch.qty_on_hand > 0, (Batch.expiry_date.is_(None)) | (Batch.expiry_date >= today))))
    rows = db.scalars(stmt.order_by(Product.name).limit(min(limit, 500))).all()
    return [to_out(db, p) for p in rows]


@router.get("/barcode/{code}", response_model=ProductOut)
def by_barcode(code: str, _: User = Depends(current_user), db: Session = Depends(get_db)):
    bc = db.scalar(select(Barcode).where(Barcode.code == code.strip()))
    if not bc:
        raise HTTPException(404, "Barcode not found")
    return to_out(db, bc.product)


@router.get("/{product_id}", response_model=ProductOut)
def get_product(product_id: int, _: User = Depends(current_user), db: Session = Depends(get_db)):
    p = db.get(Product, product_id)
    if not p:
        raise HTTPException(404, "Product not found")
    return to_out(db, p)


@router.get("/{product_id}/alternatives", response_model=list[ProductOut])
def alternatives(product_id: int, _: User = Depends(current_user), db: Session = Depends(get_db)):
    """Other active products with the same generic (scientific) name."""
    p = db.get(Product, product_id)
    if not p or not p.generic_name.strip():
        return []
    rows = db.scalars(select(Product).where(func.lower(Product.generic_name) == p.generic_name.strip().lower(),
                                            Product.id != p.id, Product.active.is_(True))).all()
    return [to_out(db, r) for r in rows]


@router.post("", response_model=ProductOut)
def create_product(body: ProductIn, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    _validate(body)
    data = body.model_dump(exclude={"units", "barcodes"})
    p = Product(**data, units=[ProductUnit(name=u.name.strip(), factor=u.factor, sell_price_fils=u.sell_price_fils)
                               for u in body.units])
    base = next(u for u in body.units if u.factor == 1)
    p.base_unit_name = base.name.strip()
    db.add(p)
    db.flush()
    _set_barcodes(db, p, body.barcodes)
    audit(db, admin, "create_product", "product", p.id, p.name)
    db.commit()
    return to_out(db, p)


@router.put("/{product_id}", response_model=ProductOut)
def update_product(product_id: int, body: ProductIn, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    p = db.get(Product, product_id)
    if not p:
        raise HTTPException(404, "Product not found")
    _validate(body)
    changes = []
    for k, v in body.model_dump(exclude={"units", "barcodes"}).items():
        if getattr(p, k) != v:
            changes.append(f"{k}: {getattr(p, k)} -> {v}")
            setattr(p, k, v)

    existing = {u.id: u for u in p.units}
    old_base = next((u for u in p.units if u.factor == 1), None)
    new_base = next(u for u in body.units if u.factor == 1)
    if old_base and new_base.id != old_base.id and db.scalar(select(func.count()).select_from(Batch).where(Batch.product_id == p.id)):
        raise HTTPException(400, f"Stock is counted in '{old_base.name}', so it must stay the unit with size 1")
    incoming_ids = {u.id for u in body.units if u.id}
    for uid, unit in existing.items():
        if uid not in incoming_ids:
            used = db.scalar(select(func.count()).select_from(SaleLine).where(SaleLine.unit_id == uid)) or \
                db.scalar(select(func.count()).select_from(PurchaseLine).where(PurchaseLine.unit_id == uid))
            if used:
                raise HTTPException(400, f"Unit '{unit.name}' is used in past invoices and cannot be removed")
            p.units.remove(unit)
    db.flush()
    for u in body.units:
        if u.id and u.id in existing:
            unit = existing[u.id]
            if unit.factor != u.factor and (
                    db.scalar(select(func.count()).select_from(PurchaseLine).where(PurchaseLine.unit_id == unit.id))
                    or db.scalar(select(func.count()).select_from(SaleLine).where(SaleLine.unit_id == unit.id))):
                raise HTTPException(400, f"Unit '{unit.name}' is used in past invoices; its size cannot change")
            if unit.sell_price_fils != u.sell_price_fils:
                changes.append(f"price {unit.name}: {unit.sell_price_fils} -> {u.sell_price_fils}")
            unit.name, unit.factor, unit.sell_price_fils = u.name.strip(), u.factor, u.sell_price_fils
        else:
            p.units.append(ProductUnit(name=u.name.strip(), factor=u.factor, sell_price_fils=u.sell_price_fils))
    p.base_unit_name = next(u.name.strip() for u in body.units if u.factor == 1)
    _set_barcodes(db, p, body.barcodes)
    if changes:
        audit(db, admin, "update_product", "product", p.id, "; ".join(changes))
    db.commit()
    db.refresh(p)
    return to_out(db, p)
