from datetime import date, datetime, time

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..days import require_open
from ..codes import product_ids_for_code
from ..db import get_db
from ..models import AuditLog, Barcode, CashTally, Product, ProductUnit, Sale, SaleLine, User
from ..schemas import PaymentChange, PaymentChangeIn, SaleIn, SaleLineOut, SaleOut
from ..security import admin_user, audit, current_user
from ..stock import allocate_fefo, move, tax_included

router = APIRouter(prefix="/api/sales", tags=["sales"])


def payment_changes(db: Session, sales: list[Sale]) -> dict[int, list[PaymentChange]]:
    """Payment corrections per sale, oldest first (kept in the audit log as "cash > card")."""
    by_id = {s.id: s for s in sales}
    out: dict[int, list[PaymentChange]] = {}
    if not by_id:
        return out
    for a, u in db.execute(select(AuditLog, User).outerjoin(User, User.id == AuditLog.user_id)
                           .where(AuditLog.action == "change_payment", AuditLog.entity == "sale",
                                  AuditLog.entity_id.in_(by_id)).order_by(AuditLog.id)):
        if a.created_at < by_id[a.entity_id].created_at:
            continue  # belongs to a cleared practice sale that had the same number
        old, _, new = a.detail.partition(" > ")
        out.setdefault(a.entity_id, []).append(PaymentChange(
            user_name=(u.full_name or u.username) if u else "", from_method=old, to_method=new, changed_at=a.created_at))
    return out


def sale_out(s: Sale, matched: set[int] = frozenset(), changes: list[PaymentChange] = ()) -> SaleOut:
    return SaleOut(
        id=s.id, user_name=s.user.full_name or s.user.username, customer_name=s.customer_name,
        total_fils=s.total_fils, discount_fils=s.discount_fils, tax_fils=s.tax_fils,
        payment_method=s.payment_method, status=s.status, notes=s.notes or "", created_at=s.created_at,
        payment_changes=list(changes),
        lines=[SaleLineOut(id=l.id, product_id=l.product_id, product_name=l.product.name, unit_name=l.unit.name,
                           batch_no=l.batch.batch_no, expiry_date=l.batch.expiry_date, base_qty=l.base_qty,
                           unit_price_fils=l.unit_price_fils, line_total_fils=l.line_total_fils,
                           tax_fils=l.tax_fils, matched=l.product_id in matched) for l in s.lines])


@router.post("", response_model=SaleOut)
def create_sale(body: SaleIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_open(db)
    sale = Sale(user_id=user.id, payment_method=body.payment_method, customer_name=body.customer_name.strip(),
                notes=body.notes.strip())
    db.add(sale)
    db.flush()
    total = discount = tax = 0
    for i, ln in enumerate(body.lines, start=1):
        product = db.get(Product, ln.product_id)
        unit = db.get(ProductUnit, ln.unit_id)
        if not product or not unit or unit.product_id != product.id:
            raise HTTPException(400, f"Line {i}: unknown product or unit")
        if not product.active:
            raise HTTPException(400, f"{product.name} is inactive")
        price = unit.sell_price_fils if ln.unit_price_fils is None else ln.unit_price_fils
        if ln.unit_price_fils is not None and ln.unit_price_fils != unit.sell_price_fils and user.role != "admin":
            raise HTTPException(403, "Only an admin can change the price at the till")
        gross = price * ln.qty
        if ln.discount_fils > gross:
            raise HTTPException(400, f"Line {i}: discount is larger than the line total")
        net = gross - ln.discount_fils
        base_qty = ln.qty * unit.factor

        allocations = allocate_fefo(db, product.id, base_qty)
        remaining = net
        for j, a in enumerate(allocations):
            share = remaining if j == len(allocations) - 1 else round(net * a.qty / base_qty)
            remaining -= share
            line_tax = tax_included(share, product.tax_rate_bp)
            move(db, a.batch, -a.qty, "sale", ref_type="sale", ref_id=sale.id, user_id=user.id)
            db.add(SaleLine(sale_id=sale.id, product_id=product.id, unit_id=unit.id, batch_id=a.batch.id,
                            base_qty=a.qty, unit_price_fils=price, line_total_fils=share, tax_fils=line_tax,
                            cost_fils=a.qty * a.batch.cost_per_base_fils))
            tax += line_tax
        total += net
        discount += ln.discount_fils
    sale.total_fils, sale.discount_fils, sale.tax_fils = total, discount, tax
    db.commit()
    db.refresh(sale)
    return sale_out(sale)


@router.get("", response_model=list[SaleOut])
def list_sales(day: date | None = None, date_from: date | None = None, date_to: date | None = None,
               q: str = "", limit: int = 200, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Sales, newest first. `day` or `date_from`/`date_to` limit the dates; `q` keeps only sales that
    contain a product whose name, scientific name or barcode matches."""
    stmt = select(Sale)
    matched: set[int] = set()
    if day:
        date_from = date_to = day
    if date_from:
        stmt = stmt.where(Sale.created_at >= datetime.combine(date_from, time.min))
    if date_to:
        stmt = stmt.where(Sale.created_at <= datetime.combine(date_to, time.max))
    if q.strip():
        like = f"%{q.strip()}%"
        matching = select(Product.id).where(or_(Product.name.ilike(like), Product.generic_name.ilike(like),
                                                Product.id.in_(product_ids_for_code(q))))
        stmt = stmt.where(Sale.id.in_(select(SaleLine.sale_id).where(SaleLine.product_id.in_(matching))))
        matched = set(db.scalars(matching).all())
    sales = db.scalars(stmt.order_by(Sale.id.desc()).limit(min(limit, 1000))).all()
    changes = payment_changes(db, sales)
    return [sale_out(s, matched, changes.get(s.id, ())) for s in sales]


@router.get("/summary/today")
def today_summary(_: User = Depends(current_user), db: Session = Depends(get_db)):
    start = datetime.combine(date.today(), time.min)
    count, total, tax = db.execute(
        select(func.count(Sale.id), func.coalesce(func.sum(Sale.total_fils), 0), func.coalesce(func.sum(Sale.tax_fils), 0))
        .where(Sale.created_at >= start, Sale.status == "completed")).one()
    cost = db.scalar(select(func.coalesce(func.sum(SaleLine.cost_fils), 0)).join(Sale)
                     .where(Sale.created_at >= start, Sale.status == "completed"))
    by_payment = {m: 0 for m in ("cash", "card", "credit")}
    for method, amount in db.execute(select(Sale.payment_method, func.sum(Sale.total_fils))
                                     .where(Sale.created_at >= start, Sale.status == "completed")
                                     .group_by(Sale.payment_method)):
        by_payment[method] = amount
    return {"sales_count": count, "total_fils": total, "tax_fils": tax, "gross_profit_fils": total - tax - cost,
            "by_payment_fils": by_payment}


@router.get("/{sale_id}", response_model=SaleOut)
def get_sale(sale_id: int, _: User = Depends(current_user), db: Session = Depends(get_db)):
    s = db.get(Sale, sale_id)
    if not s:
        raise HTTPException(404, "Sale not found")
    return sale_out(s, changes=payment_changes(db, [s]).get(s.id, ()))


@router.post("/{sale_id}/payment", response_model=SaleOut)
def change_payment(sale_id: int, body: PaymentChangeIn, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    """Correct how a saved sale was paid. Items, prices and stock stay as they are; day totals and reports follow,
    so the sale's day must be open. A shift hand-over that was already confirmed keeps its recorded figures."""
    s = db.get(Sale, sale_id)
    if not s:
        raise HTTPException(404, "Sale not found")
    if s.status == "void":
        raise HTTPException(400, "This sale is void, so its payment cannot be changed")
    if s.payment_method == body.payment_method:
        raise HTTPException(400, "The sale already has this payment method")
    require_open(db, s.created_at.date())
    audit(db, admin, "change_payment", "sale", s.id, f"{s.payment_method} > {body.payment_method}")
    s.payment_method = body.payment_method
    db.commit()
    out = sale_out(s, changes=payment_changes(db, [s]).get(s.id, ()))
    out.handed_over = db.scalar(select(CashTally.id).where(
        CashTally.user_id == s.user_id, CashTally.business_date == s.created_at.date(),
        CashTally.created_at >= s.created_at).limit(1)) is not None
    return out


@router.post("/{sale_id}/void", response_model=SaleOut)
def void_sale(sale_id: int, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    """Cancel a sale entered by mistake: stock goes back to the same batches."""
    s = db.get(Sale, sale_id)
    if not s:
        raise HTTPException(404, "Sale not found")
    if s.status == "void":
        raise HTTPException(400, "Sale is already void")
    require_open(db, s.created_at.date())
    require_open(db)
    from ..models import StockDocLine
    if db.scalar(select(StockDocLine.id).where(StockDocLine.sale_line_id.in_([l.id for l in s.lines])).limit(1)):
        raise HTTPException(409, "Items from this sale were returned (Return Sales), so it cannot be voided")
    for l in s.lines:
        move(db, l.batch, l.base_qty, "sale_void", ref_type="sale", ref_id=s.id, user_id=admin.id)
    s.status = "void"
    audit(db, admin, "void_sale", "sale", s.id, f"total {s.total_fils}")
    db.commit()
    return sale_out(s)
