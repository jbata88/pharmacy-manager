from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from ..codes import product_ids_for_code
from ..db import get_db
from ..models import Barcode, Batch, Product, ProductUnit, PurchaseLine, SaleLine, StockDocLine, User
from ..schemas import ProductIn, ProductOut
from ..security import admin_user, audit, current_user
from ..stock import last_costs, one_at_a_time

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
        **{c: getattr(p, c) for c in ProductOut.model_fields if hasattr(p, c) and c not in ("barcodes", "qr_codes", "units")},
        "units": p.units,
        "barcodes": [b.code for b in p.barcodes if b.kind != "qr"],
        "qr_codes": [b.code for b in p.barcodes if b.kind == "qr"],
        "qty_on_hand": qty,
        "sellable_qty": sellable,
        "nearest_expiry": nearest,
        "last_cost_fils": round(last_costs(db, [p.id]).get(p.id, 0)),
    })


def _validate(db: Session, body: ProductIn) -> None:
    from ..models import Supplier
    if body.supplier_id and not db.get(Supplier, body.supplier_id):
        raise HTTPException(400, "Choose the dealer (Dealer No or Dealer Name)")
    if sum(1 for u in body.units if u.factor == 1) != 1:
        raise HTTPException(400, "Exactly one unit must have factor 1 (the base unit)")
    names = [u.name.strip().lower() for u in body.units]
    if len(set(names)) != len(names):
        raise HTTPException(400, "Unit names must be different")


def _set_barcodes(db: Session, p: Product, codes: list[str], qr_codes: list[str] | None = None) -> None:
    """Normal barcodes / item codes, and QR codes (kept as scanned; a QR is found again by the GTIN inside it)."""
    kinds = {c.strip(): "barcode" for c in codes if c.strip()}
    if qr_codes is None:  # caller did not send QR codes: keep the ones the item has
        qr_codes = [b.code for b in p.barcodes if b.kind == "qr"]
    for c in qr_codes:
        if c.strip():
            kinds.setdefault(c.strip(), "qr")
    taken = db.scalars(select(Barcode).where(Barcode.code.in_(list(kinds)), Barcode.product_id != (p.id or 0))).first()
    if taken:
        raise HTTPException(409, f"Barcode {taken.code} already belongs to another product")
    keep = {b.code: b for b in p.barcodes}
    out = []
    for c in kinds:  # in the order typed: the first one is the item's main code
        b = keep.get(c) or Barcode(code=c)
        b.kind = kinds[c]
        out.append(b)
    p.barcodes = out


@router.get("", response_model=list[ProductOut])
def search_products(q: str = "", include_inactive: bool = False, in_stock: bool = False, limit: int = 50,
                    min_price_fils: int | None = None, max_price_fils: int | None = None,
                    _: User = Depends(current_user), db: Session = Depends(get_db)):
    """min/max_price_fils: keep items whose retail price (of any unit, box or strip) is in the range."""
    stmt = select(Product).options(selectinload(Product.units), selectinload(Product.barcodes))
    if min_price_fils is not None or max_price_fils is not None:
        u = select(ProductUnit.product_id)
        if min_price_fils is not None:
            u = u.where(ProductUnit.sell_price_fils >= min_price_fils)
        if max_price_fils is not None:
            u = u.where(ProductUnit.sell_price_fils <= max_price_fils)
        stmt = stmt.where(Product.id.in_(u))
    if not include_inactive:
        stmt = stmt.where(Product.active.is_(True))
    if q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Product.name.ilike(like), Product.generic_name.ilike(like),
                              Product.id.in_(product_ids_for_code(q))))
    if in_stock:
        today = date.today()
        stmt = stmt.where(Product.id.in_(select(Batch.product_id).where(
            Batch.qty_on_hand > 0, (Batch.expiry_date.is_(None)) | (Batch.expiry_date >= today))))
    rows = db.scalars(stmt.order_by(Product.name).limit(min(limit, 500))).all()
    return [to_out(db, p) for p in rows]


def _by_code(db: Session, code: str) -> list[Product]:
    """Items whose barcode or item code is exactly `code`. A case-sensitive match wins
    (so V and v can be different items); otherwise capitals do not matter."""
    code = code.strip()
    if not code:
        return []
    bc = db.scalar(select(Barcode).where(Barcode.code == code))
    if bc:
        return [bc.product]
    rows = db.scalars(select(Barcode).where(func.lower(Barcode.code) == code.lower()).order_by(Barcode.id)).all()
    if not rows:
        # a QR / DataMatrix scan (or a barcode) of a pack: match the product number (GTIN) inside it
        from ..gs1 import gtin_of
        g = gtin_of(code)
        if g:
            rows = db.scalars(select(Barcode).where(Barcode.gtin == g).order_by(Barcode.id)).all()
    seen: dict[int, Product] = {}
    for b in rows:
        seen.setdefault(b.product_id, b.product)
    return sorted(seen.values(), key=lambda p: (not p.active, p.name.lower()))


@router.get("/barcode/{code:path}", response_model=ProductOut)
def by_barcode(code: str, _: User = Depends(current_user), db: Session = Depends(get_db)):
    found = _by_code(db, code)
    if not found:
        raise HTTPException(404, "Barcode not found")
    return to_out(db, found[0])


@router.get("/code/{code:path}", response_model=list[ProductOut])
def by_code(code: str, _: User = Depends(current_user), db: Session = Depends(get_db)):
    """Item Code cell: every item with this exact code (scanned barcode or short Falcon code such as V)."""
    return [to_out(db, p) for p in _by_code(db, code)]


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
    _validate(db, body)
    data = body.model_dump(exclude={"units", "barcodes", "qr_codes"})
    p = Product(**data, units=[ProductUnit(name=u.name.strip(), factor=u.factor, sell_price_fils=u.sell_price_fils)
                               for u in body.units])
    base = next(u for u in body.units if u.factor == 1)
    p.base_unit_name = base.name.strip()
    db.add(p)
    db.flush()
    _set_barcodes(db, p, body.barcodes, body.qr_codes)
    audit(db, admin, "create_product", "product", p.id, p.name)
    db.commit()
    return to_out(db, p)


@router.put("/{product_id}", response_model=ProductOut)
def update_product(product_id: int, body: ProductIn, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    p = db.get(Product, product_id)
    if not p:
        raise HTTPException(404, "Product not found")
    _validate(db, body)
    changes = []
    for k, v in body.model_dump(exclude={"units", "barcodes", "qr_codes"}).items():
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
                db.scalar(select(func.count()).select_from(PurchaseLine).where(PurchaseLine.unit_id == uid)) or \
                db.scalar(select(func.count()).select_from(StockDocLine).where(StockDocLine.unit_id == uid))
            if used:
                raise HTTPException(400, f"Unit '{unit.name}' is used in past invoices and cannot be removed")
            p.units.remove(unit)
    db.flush()
    for u in body.units:
        if u.id and u.id in existing:
            unit = existing[u.id]
            if unit.factor != u.factor and (
                    db.scalar(select(func.count()).select_from(PurchaseLine).where(PurchaseLine.unit_id == unit.id))
                    or db.scalar(select(func.count()).select_from(SaleLine).where(SaleLine.unit_id == unit.id))
                    or db.scalar(select(func.count()).select_from(StockDocLine).where(StockDocLine.unit_id == unit.id))):
                raise HTTPException(400, f"Unit '{unit.name}' is used in past invoices; its size cannot change")
            if unit.sell_price_fils != u.sell_price_fils:
                changes.append(f"price {unit.name}: {unit.sell_price_fils} -> {u.sell_price_fils}")
            unit.name, unit.factor, unit.sell_price_fils = u.name.strip(), u.factor, u.sell_price_fils
        else:
            p.units.append(ProductUnit(name=u.name.strip(), factor=u.factor, sell_price_fils=u.sell_price_fils))
    p.base_unit_name = next(u.name.strip() for u in body.units if u.factor == 1)
    _set_barcodes(db, p, body.barcodes, body.qr_codes)
    if changes:
        audit(db, admin, "update_product", "product", p.id, "; ".join(changes))
    db.commit()
    db.refresh(p)
    return to_out(db, p)


class PriceRowIn(BaseModel):
    unit_id: int
    sell_price_fils: int = Field(ge=0)


@router.get("/prices/list")
def price_list(q: str = "", in_stock: bool = True, limit: int = 300,
               _: User = Depends(current_user), db: Session = Depends(get_db)):
    """Falcon's "Change Items Sales Price" grid: one row per item with stock, latest cost, nearest expiry and prices."""
    stmt = select(Product).options(selectinload(Product.units)).where(Product.active.is_(True))
    if q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Product.name.ilike(like), Product.generic_name.ilike(like),
                              Product.id.in_(product_ids_for_code(q))))
    stock = (select(Batch.product_id, func.sum(Batch.qty_on_hand).label("qty"), func.min(Batch.expiry_date).label("exp"))
             .where(Batch.qty_on_hand > 0).group_by(Batch.product_id).subquery())
    stmt = stmt.add_columns(stock.c.qty, stock.c.exp).outerjoin(stock, stock.c.product_id == Product.id)
    if in_stock:
        stmt = stmt.where(stock.c.qty > 0)
    rows = db.execute(stmt.order_by(Product.name).limit(min(limit, 5000))).all()
    ids = [p.id for p, _, _ in rows]
    latest: dict[int, int] = {}
    if ids:
        for pid, cost in db.execute(select(Batch.product_id, Batch.cost_per_base_fils).where(Batch.product_id.in_(ids))
                                    .order_by(Batch.product_id, Batch.received_at, Batch.id)):
            latest[pid] = cost  # last one wins = most recently received
    out = []
    for p, qty, exp in rows:
        cost = latest.get(p.id) or p.cost_price_fils or 0
        out.append({"product_id": p.id, "name": p.name, "base_unit_name": p.base_unit_name, "qty_on_hand": qty or 0,
                    "nearest_expiry": exp, "cost_per_base_fils": cost,
                    "units": [{"id": u.id, "name": u.name, "factor": u.factor, "sell_price_fils": u.sell_price_fils,
                               "cost_fils": cost * u.factor} for u in p.units]})
    return out


@router.put("/prices/save")
def save_prices(rows: list[PriceRowIn], admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    changed = 0
    for r in rows:
        u = db.get(ProductUnit, r.unit_id)
        if not u:
            raise HTTPException(404, f"Unit {r.unit_id} not found")
        if u.sell_price_fils != r.sell_price_fils:
            audit(db, admin, "price_change", "product_unit", u.id,
                  f"{u.product.name} {u.name}: {u.sell_price_fils} -> {r.sell_price_fils}")
            u.sell_price_fils = r.sell_price_fils
            changed += 1
    db.commit()
    return {"changed": changed}


@router.delete("/{product_id}")
def delete_product(product_id: int, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    """Delete an item that was never used. An item with stock or history is made inactive instead."""
    p = db.get(Product, product_id)
    if not p:
        raise HTTPException(404, "Product not found")
    used = any(db.scalar(select(func.count()).select_from(t).where(t.product_id == p.id))
               for t in (Batch, SaleLine, PurchaseLine, StockDocLine))
    if used:
        stock = db.scalar(select(func.coalesce(func.sum(Batch.qty_on_hand), 0)).where(Batch.product_id == p.id))
        if stock:
            raise HTTPException(409, f"{p.name} still has {stock} {p.base_unit_name} in stock. "
                                     "Remove the stock first (OUT voucher or write-off), then delete it.")
        p.active = False
        audit(db, admin, "deactivate_product", "product", p.id, p.name)
        db.commit()
        return {"deleted": False, "deactivated": True,
                "message": f"{p.name} has past sales or purchases, so it was made inactive (hidden) instead of deleted."}
    from ..models import LegacyHistory
    db.query(LegacyHistory).filter(LegacyHistory.product_id == p.id).update({LegacyHistory.product_id: None})
    audit(db, admin, "delete_product", "product", p.id, p.name)
    db.delete(p)
    db.commit()
    return {"deleted": True, "deactivated": False, "message": f"{p.name} was deleted."}


class SplitIn(BaseModel):
    boxes: int = Field(ge=1, le=10000)  # how many boxes are being opened (kept in the stock history note)
    strips_per_box: int = Field(ge=2, le=1000)
    strip_price_fils: int | None = Field(default=None, ge=0)  # shelf price of one strip; default box price / strips


@router.post("/{product_id}/split")
@one_at_a_time
def split_boxes(product_id: int, body: SplitIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Open boxes and sell them by the strip (F3 on the Sales screen).

    Stock is counted in the item's smallest unit. An item sold only by the box gets a Strip unit:
    from now on its stock, its history (sales, purchases, returns, vouchers) and its costs are counted
    in strips, with Box = `strips_per_box` strips. An item that already has strips needs no change;
    the opening is only noted in the stock history."""
    from ..models import StockMovement
    p = db.get(Product, product_id)
    if not p:
        raise HTTPException(404, "Product not found")
    n = body.strips_per_box
    big = max(p.units, key=lambda u: u.factor)
    batches = db.scalars(select(Batch).where(Batch.product_id == p.id).order_by(Batch.id)).all()
    have_boxes = sum(b.qty_on_hand for b in batches) // big.factor
    if body.boxes > have_boxes:
        raise HTTPException(409, f"Only {have_boxes} box(es) of {p.name} in stock")
    note = f"Opened {body.boxes} box(es) into strips (1 box = {n} strips)"
    if big.factor > 1:
        if big.factor != n:
            raise HTTPException(400, f"{p.name} already has {big.factor} strips in a box")
        changed = False
    else:
        if len(p.units) != 1 or p.units[0].name.strip().lower() == "strip":
            raise HTTPException(400, f"{p.name} is already sold by the strip")
        box = p.units[0]
        price = body.strip_price_fils if body.strip_price_fils is not None else round(box.sell_price_fils / n / 5) * 5
        ids = [b.id for b in batches]
        if ids:
            for mv in db.scalars(select(StockMovement).where(StockMovement.batch_id.in_(ids))):
                mv.qty *= n
        for b in batches:
            b.qty_on_hand *= n
            b.cost_per_base_fils = round(b.cost_per_base_fils / n)
        for sl in db.scalars(select(SaleLine).where(SaleLine.product_id == p.id)):
            sl.base_qty *= n
        for dl in db.scalars(select(StockDocLine).where(StockDocLine.product_id == p.id)):
            dl.base_qty *= n
            dl.bonus_base_qty *= n
        box.factor = n
        p.units.append(ProductUnit(name="strip", factor=1, sell_price_fils=price))
        p.base_unit_name = "strip"
        p.cost_price_fils = round(p.cost_price_fils / n)
        p.reorder_level *= n
        changed = True
    stocked = next((b for b in batches if b.qty_on_hand > 0), None)
    if stocked:
        db.add(StockMovement(batch=stocked, qty=0, kind="split", user_id=user.id, note=note))
    audit(db, user, "split_boxes", "product", p.id, f"{p.name}: {note}")
    db.commit()
    db.refresh(p)
    return {"changed": changed, "message": note, "product": to_out(db, p)}
