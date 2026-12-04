from datetime import date, datetime, time

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..days import require_open
from ..db import get_db
from ..models import Product, ProductUnit, Sale, SaleLine, User
from ..schemas import SaleIn, SaleLineOut, SaleOut
from ..security import admin_user, audit, current_user
from ..stock import allocate_fefo, move, tax_included

router = APIRouter(prefix="/api/sales", tags=["sales"])


def sale_out(s: Sale) -> SaleOut:
    return SaleOut(
        id=s.id, user_name=s.user.full_name or s.user.username, customer_name=s.customer_name,
        total_fils=s.total_fils, discount_fils=s.discount_fils, tax_fils=s.tax_fils,
        payment_method=s.payment_method, status=s.status, created_at=s.created_at,
        lines=[SaleLineOut(id=l.id, product_id=l.product_id, product_name=l.product.name, unit_name=l.unit.name,
                           batch_no=l.batch.batch_no, expiry_date=l.batch.expiry_date, base_qty=l.base_qty,
                           unit_price_fils=l.unit_price_fils, line_total_fils=l.line_total_fils,
                           tax_fils=l.tax_fils) for l in s.lines])


@router.post("", response_model=SaleOut)
def create_sale(body: SaleIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_open(db)
    sale = Sale(user_id=user.id, payment_method=body.payment_method, customer_name=body.customer_name.strip())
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
def list_sales(day: date | None = None, limit: int = 200, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    stmt = select(Sale)
    if day:
        stmt = stmt.where(Sale.created_at >= datetime.combine(day, time.min),
                          Sale.created_at <= datetime.combine(day, time.max))
    return [sale_out(s) for s in db.scalars(stmt.order_by(Sale.id.desc()).limit(min(limit, 1000))).all()]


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
    return sale_out(s)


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
    for l in s.lines:
        move(db, l.batch, l.base_qty, "sale_void", ref_type="sale", ref_id=s.id, user_id=admin.id)
    s.status = "void"
    audit(db, admin, "void_sale", "sale", s.id, f"total {s.total_fils}")
    db.commit()
    return sale_out(s)
