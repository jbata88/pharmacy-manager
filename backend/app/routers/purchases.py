from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..days import require_open
from ..db import get_db
from ..models import Batch, Product, ProductUnit, PurchaseInvoice, PurchaseLine, Supplier, User
from ..schemas import PurchaseIn, PurchaseLineOut, PurchaseOut
from ..security import audit, current_user
from ..stock import move, one_at_a_time

router = APIRouter(prefix="/api/purchases", tags=["purchases"])

SHORT_DATED_DAYS = 180


def purchase_out(inv: PurchaseInvoice, warnings: list[str] | None = None) -> PurchaseOut:
    return PurchaseOut(
        id=inv.id, supplier_id=inv.supplier_id, supplier_name=inv.supplier.name, invoice_no=inv.invoice_no,
        invoice_date=inv.invoice_date, total_fils=inv.total_fils, notes=inv.notes, created_at=inv.created_at,
        payment_method=inv.payment_method or "credit", discount_fils=inv.discount_fils or 0, tax_fils=inv.tax_fils or 0,
        warnings=warnings or [],
        lines=[PurchaseLineOut(id=l.id, product_id=l.product_id, product_name=l.product.name, unit_name=l.unit.name,
                               batch_no=l.batch.batch_no, expiry_date=l.batch.expiry_date, qty=l.qty,
                               bonus_qty=l.bonus_qty, unit_cost_fils=l.unit_cost_fils,
                               discount_fils=l.discount_fils or 0, line_total_fils=l.line_total_fils) for l in inv.lines])


@router.post("", response_model=PurchaseOut)
@one_at_a_time
def create_purchase(body: PurchaseIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not db.get(Supplier, body.supplier_id):
        raise HTTPException(404, "Supplier not found")
    require_open(db)
    from ..days import is_year_closed
    if is_year_closed(db, body.invoice_date):
        raise HTTPException(423, f"The year {body.invoice_date.year} is closed; this invoice date cannot be used.")
    if body.invoice_no.strip():
        dup = db.scalar(select(PurchaseInvoice).where(PurchaseInvoice.supplier_id == body.supplier_id,
                                                      func.lower(PurchaseInvoice.invoice_no) == body.invoice_no.strip().lower()))
        if dup:
            raise HTTPException(409, f"Invoice {dup.invoice_no} from this supplier was already entered on "
                                     f"{dup.created_at:%Y-%m-%d} (purchase #{dup.id})")
    today = date.today()
    inv = PurchaseInvoice(supplier_id=body.supplier_id, invoice_no=body.invoice_no.strip(),
                          invoice_date=body.invoice_date, notes=body.notes, user_id=user.id,
                          payment_method=body.payment_method, discount_fils=body.discount_fils)
    db.add(inv)
    db.flush()
    warnings: list[str] = []
    total = 0
    gross_lines = [ln.qty * ln.unit_cost_fils - ln.discount_fils for ln in body.lines]
    for i, (ln, g) in enumerate(zip(body.lines, gross_lines), start=1):
        if g < 0:
            raise HTTPException(400, f"Line {i}: the discount is bigger than the line total")
    gross_sum = sum(gross_lines)
    if body.discount_fils > gross_sum:
        raise HTTPException(400, "The invoice discount is bigger than the invoice total")
    disc_left = body.discount_fils
    tax_total = 0
    for i, ln in enumerate(body.lines, start=1):
        product = db.get(Product, ln.product_id)
        unit = db.get(ProductUnit, ln.unit_id)
        if not product or not unit or unit.product_id != product.id:
            raise HTTPException(400, f"Line {i}: unknown product or unit")
        if ln.expiry_date and ln.expiry_date < today:
            raise HTTPException(400, f"Line {i}: {product.name} is already expired ({ln.expiry_date})")
        if ln.expiry_date and (ln.expiry_date - today).days < SHORT_DATED_DAYS:
            warnings.append(f"{product.name}: expires {ln.expiry_date}, less than {SHORT_DATED_DAYS} days away")

        base_in = (ln.qty + ln.bonus_qty) * unit.factor
        line_total = gross_lines[i - 1]
        # the invoice discount lowers each line's real cost in proportion to its value
        share = disc_left if i == len(body.lines) else (round(body.discount_fils * line_total / gross_sum) if gross_sum else 0)
        disc_left -= share
        tax_total += round((line_total - share) * (product.tax_rate_bp or 0) / 10000)  # tax on the price after discounts
        cost_per_base = round((line_total - share) / base_in) if base_in else 0  # bonus goods lower the real cost

        batch_no = ln.batch_no.strip()
        batch = db.scalar(select(Batch).where(
            Batch.product_id == product.id, Batch.batch_no == batch_no,
            Batch.expiry_date.is_(None) if ln.expiry_date is None else Batch.expiry_date == ln.expiry_date))
        if batch:
            # weighted average cost for stock already in this batch
            old = batch.qty_on_hand
            batch.cost_per_base_fils = round((old * batch.cost_per_base_fils + base_in * cost_per_base) / (old + base_in))
        else:
            batch = Batch(product_id=product.id, batch_no=batch_no, expiry_date=ln.expiry_date,
                          cost_per_base_fils=cost_per_base, supplier_id=body.supplier_id)
            db.add(batch)
            db.flush()
        move(db, batch, base_in, "purchase", ref_type="purchase", ref_id=inv.id, user_id=user.id)
        db.add(PurchaseLine(invoice_id=inv.id, product_id=product.id, unit_id=unit.id, batch_id=batch.id,
                            qty=ln.qty, bonus_qty=ln.bonus_qty, unit_cost_fils=ln.unit_cost_fils,
                            discount_fils=ln.discount_fils, line_total_fils=line_total))
        total += line_total

        if ln.new_sell_price_fils is not None and ln.new_sell_price_fils != unit.sell_price_fils:
            audit(db, user, "price_change", "product_unit", unit.id,
                  f"{product.name} {unit.name}: {unit.sell_price_fils} -> {ln.new_sell_price_fils} (purchase {inv.id})")
            unit.sell_price_fils = ln.new_sell_price_fils
        if unit.sell_price_fils and unit.sell_price_fils < ln.unit_cost_fils:
            warnings.append(f"{product.name}: sell price per {unit.name} is below cost")

    inv.tax_fils = tax_total
    inv.total_fils = total - body.discount_fils + tax_total  # what is owed to the dealer
    db.commit()
    db.refresh(inv)
    return purchase_out(inv, warnings)


@router.get("", response_model=list[PurchaseOut])
def list_purchases(limit: int = 100, _: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(PurchaseInvoice).order_by(PurchaseInvoice.id.desc()).limit(min(limit, 500))).all()
    return [purchase_out(r) for r in rows]


@router.get("/{purchase_id}", response_model=PurchaseOut)
def get_purchase(purchase_id: int, _: User = Depends(current_user), db: Session = Depends(get_db)):
    inv = db.get(PurchaseInvoice, purchase_id)
    if not inv:
        raise HTTPException(404, "Purchase not found")
    return purchase_out(inv)
