"""Return Sales, Return Purchase and IN/OUT vouchers (Falcon's screens of the same names)."""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..days import require_open
from ..codes import product_ids_for_code
from ..db import get_db
from ..models import Barcode, Batch, Product, ProductUnit, Sale, SaleLine, StockDoc, StockDocLine, Supplier, User
from ..security import audit, current_user
from ..stock import move, one_at_a_time, tax_included

router = APIRouter(prefix="/api/docs", tags=["returns and vouchers"])

KINDS = ("sale_return", "purchase_return", "stock_in", "stock_out")
INCOMING = ("sale_return", "stock_in")
LABEL = {"sale_return": "Return sales", "purchase_return": "Return purchase", "stock_in": "IN voucher",
         "stock_out": "OUT voucher"}
PAYMENTS = {"sale_return": ("cash", "card", "credit"), "purchase_return": ("cash", "credit"),
            "stock_in": ("",), "stock_out": ("",)}


class DocLineIn(BaseModel):
    product_id: int
    unit_id: int
    qty: int = Field(default=0, ge=0)
    bonus_qty: int = Field(default=0, ge=0)
    unit_price_fils: int | None = Field(default=None, ge=0)  # default: shelf price (sale return) or cost
    expiry_date: date | None = None  # which stock: for stock coming in, the expiry on the pack
    batch_id: int | None = None  # for stock going out: take from this batch
    sale_line_id: int | None = None  # return sales: a line of the sale the item came from (required)


class DocIn(BaseModel):
    kind: str
    doc_date: date | None = None  # defaults to today
    payment_method: str = ""
    supplier_id: int | None = None
    party: str = ""
    original_no: str = ""
    notes: str = ""
    discount_fils: int = Field(default=0, ge=0)
    lines: list[DocLineIn] = Field(min_length=1)


def doc_out(d: StockDoc) -> dict:
    return {
        "id": d.id, "kind": d.kind, "label": LABEL.get(d.kind, d.kind), "doc_no": d.doc_no, "doc_date": d.doc_date,
        "payment_method": d.payment_method, "supplier_id": d.supplier_id,
        "supplier_name": d.supplier.name if d.supplier else "", "party": d.party, "original_no": d.original_no,
        "notes": d.notes, "discount_fils": d.discount_fils, "total_fils": d.total_fils, "tax_fils": d.tax_fils,
        "user_name": d.user.full_name or d.user.username, "created_at": d.created_at,
        "lines": [{"product_id": l.product_id, "product_name": l.product.name, "unit_name": l.unit.name,
                   "qty": l.base_qty / l.unit.factor, "bonus_qty": l.bonus_base_qty / l.unit.factor,
                   "batch_no": l.batch.batch_no, "expiry_date": l.batch.expiry_date,
                   "unit_price_fils": l.unit_price_fils, "line_total_fils": l.line_total_fils,
                   "sale_id": l.sale_line.sale_id if l.sale_line else None} for l in d.lines],
    }


def next_no(db: Session, kind: str) -> int:
    return (db.scalar(select(func.max(StockDoc.doc_no)).where(StockDoc.kind == kind)) or 0) + 1


def _latest_cost(db: Session, product: Product) -> int:
    """Cost per base unit of the most recently received stock, else the item card's cost."""
    b = db.scalar(select(Batch).where(Batch.product_id == product.id).order_by(Batch.received_at.desc(), Batch.id.desc()))
    return b.cost_per_base_fils if b and b.cost_per_base_fils else (product.cost_price_fils or 0)


def _batch_in(db: Session, kind: str, product: Product, expiry: date | None, cost_per_base: int, base_in: int,
              supplier_id: int | None) -> Batch:
    """Where stock coming back in goes: a batch of this item with the same expiry, else a new one."""
    if expiry is None and kind == "sale_return":
        # no expiry typed: put it back in the batch it was most likely sold from
        last = db.scalar(select(SaleLine).where(SaleLine.product_id == product.id).order_by(SaleLine.id.desc()))
        if last:
            return last.batch
    stmt = select(Batch).where(Batch.product_id == product.id,
                               Batch.expiry_date.is_(None) if expiry is None else Batch.expiry_date == expiry)
    b = db.scalar(stmt.order_by(Batch.id.desc()))
    if b:
        if kind == "stock_in" and b.qty_on_hand + base_in > 0:
            b.cost_per_base_fils = round((b.qty_on_hand * b.cost_per_base_fils + base_in * cost_per_base)
                                         / (b.qty_on_hand + base_in))
        return b
    b = Batch(product_id=product.id, batch_no="", expiry_date=expiry, cost_per_base_fils=cost_per_base,
              supplier_id=supplier_id)
    db.add(b)
    db.flush()
    return b


def _batches_out(db: Session, product: Product, base_out: int, ln: DocLineIn) -> list[tuple[Batch, int]]:
    """Which stock leaves. Expired stock may leave too (it is often what goes back to the dealer)."""
    stmt = select(Batch).where(Batch.product_id == product.id, Batch.qty_on_hand > 0)
    if ln.batch_id:
        stmt = stmt.where(Batch.id == ln.batch_id)
    elif ln.expiry_date:
        stmt = stmt.where(Batch.expiry_date == ln.expiry_date)
    rows = sorted(db.scalars(stmt).all(), key=lambda b: (b.expiry_date is None, b.expiry_date or date.max, b.id))
    out, left = [], base_out
    for b in rows:
        take = min(b.qty_on_hand, left)
        if take <= 0:
            continue  # already used up by an earlier line of the same document
        out.append((b, take))
        left -= take
        if not left:
            return out
    have = sum(b.qty_on_hand for b in rows)
    which = f" with expiry {ln.expiry_date:%d/%m/%Y}" if ln.expiry_date and not ln.batch_id else ""
    raise HTTPException(409, f"Not enough stock of {product.name}{which}: {have} {product.base_unit_name} in stock, "
                             f"{base_out} needed")


def _sale_group(db: Session, sl: SaleLine) -> list[SaleLine]:
    """All rows of one sold item in a sale (a sale line is split per batch)."""
    return db.scalars(select(SaleLine).where(SaleLine.sale_id == sl.sale_id, SaleLine.product_id == sl.product_id,
                                             SaleLine.unit_id == sl.unit_id).order_by(SaleLine.id)).all()


def _returned(db: Session, ids: list[int]) -> dict[int, int]:
    rows = db.execute(select(StockDocLine.sale_line_id, func.sum(StockDocLine.base_qty + StockDocLine.bonus_base_qty))
                      .where(StockDocLine.sale_line_id.in_(ids)).group_by(StockDocLine.sale_line_id)).all()
    return {k: int(v or 0) for k, v in rows}


@router.get("/returnable")
def returnable(q: str = "", by: str = "", limit: int = 40, _: User = Depends(current_user), db: Session = Depends(get_db)):
    """Return Sales search: only items that were sold, one row per item per sale, newest first.
    `q` is an item name, generic name, barcode / short code, or a receipt number (#12 or 12)."""
    q = q.strip()
    if not q:
        return []
    stmt = (select(SaleLine).join(Sale, Sale.id == SaleLine.sale_id).join(Product, Product.id == SaleLine.product_id)
            .where(Sale.status == "completed"))
    conds = []
    num = q.lstrip("#")
    if by != "name" and num.isdigit() and len(num) <= 7:
        conds.append(Sale.id == int(num))
    conds.append(SaleLine.product_id.in_(product_ids_for_code(q)))  # barcode, short code or a pack QR code
    if by != "code" and not q.startswith("#"):  # by=code: Item Code box (barcode, short code, receipt no) only
        like = f"%{q.lower()}%"
        conds += [func.lower(Product.name).like(like), func.lower(Product.generic_name).like(like)]
    from sqlalchemy import or_
    rows = db.scalars(stmt.where(or_(*conds)).order_by(SaleLine.sale_id.desc(), SaleLine.id).limit(400)).all()
    groups: dict[tuple, list[SaleLine]] = {}
    for sl in rows:
        groups.setdefault((sl.sale_id, sl.product_id, sl.unit_id), []).append(sl)
    ret = _returned(db, [sl.id for sl in rows])
    out = []
    for (sale_id, _pid, _uid), sls in groups.items():
        sold = sum(x.base_qty for x in sls)
        back = sum(ret.get(x.id, 0) for x in sls)
        first, sale = sls[0], sls[0].sale
        f = first.unit.factor
        out.append({"sale_line_id": first.id, "sale_id": sale_id, "sold_at": sale.created_at,
                    "cashier": sale.user.full_name or sale.user.username if sale.user else "",
                    "customer": sale.customer_name, "product_id": first.product_id, "product_name": first.product.name,
                    "unit_id": first.unit_id, "unit_name": first.unit.name, "factor": f,
                    "sold_qty": sold / f, "returned_qty": back / f, "can_return_base": sold - back,
                    "unit_price_fils": round(sum(x.line_total_fils for x in sls) / sold * f) if sold else 0,
                    "expiry_date": first.batch.expiry_date})
        if len(out) >= limit:
            break
    return out


@router.get("/next")
def next_number(kind: str, _: User = Depends(current_user), db: Session = Depends(get_db)):
    if kind not in KINDS:
        raise HTTPException(400, "Unknown kind")
    return {"kind": kind, "doc_no": next_no(db, kind)}


@router.get("")
def list_docs(kind: str | None = None, limit: int = 50, _: User = Depends(current_user), db: Session = Depends(get_db)):
    stmt = select(StockDoc)
    if kind:
        stmt = stmt.where(StockDoc.kind.in_(kind.split(",")))
    return [doc_out(d) for d in db.scalars(stmt.order_by(StockDoc.id.desc()).limit(min(limit, 500))).all()]


@router.get("/{doc_id}")
def get_doc(doc_id: int, _: User = Depends(current_user), db: Session = Depends(get_db)):
    d = db.get(StockDoc, doc_id)
    if not d:
        raise HTTPException(404, "Not found")
    return doc_out(d)


@router.post("")
@one_at_a_time
def create_doc(body: DocIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if body.kind not in KINDS:
        raise HTTPException(400, "Unknown kind")
    if body.payment_method not in PAYMENTS[body.kind]:
        raise HTTPException(400, f"Payment method must be one of: {', '.join(p or 'none' for p in PAYMENTS[body.kind])}")
    if body.kind == "purchase_return" and not body.supplier_id:
        raise HTTPException(400, "Choose the dealer the goods go back to")
    if body.supplier_id and not db.get(Supplier, body.supplier_id):
        raise HTTPException(404, "Dealer not found")
    require_open(db)
    doc_date = body.doc_date or date.today()
    require_open(db, doc_date)
    incoming = body.kind in INCOMING
    sign = 1 if incoming else -1

    # check the lines and work out prices first
    prepared = []
    claimed: dict[int, int] = {}  # sale line group -> base units returned by this document
    for i, ln in enumerate(body.lines, start=1):
        product = db.get(Product, ln.product_id)
        unit = db.get(ProductUnit, ln.unit_id)
        if not product or not unit or unit.product_id != product.id:
            raise HTTPException(400, f"Line {i}: unknown item or unit")
        if ln.qty + ln.bonus_qty <= 0:
            raise HTTPException(400, f"Line {i}: {product.name}: enter a quantity")
        if body.kind == "stock_in" and ln.expiry_date and ln.expiry_date < date.today():
            raise HTTPException(400, f"Line {i}: {product.name} is already expired ({ln.expiry_date:%d/%m/%Y})")
        group = None
        if body.kind == "sale_return":
            # a return is only accepted against a real sale, for no more than was sold and not yet returned
            sl = db.get(SaleLine, ln.sale_line_id) if ln.sale_line_id else None
            if not sl:
                raise HTTPException(400, f"Line {i}: {product.name}: choose the sale it was sold in")
            if sl.product_id != product.id or sl.sale.status != "completed":
                raise HTTPException(400, f"Line {i}: {product.name} is not in sale #{sl.sale_id}")
            group = _sale_group(db, sl)
            sold = sum(x.base_qty for x in group)
            back = sum(_returned(db, [x.id for x in group]).values())
            want = (ln.qty + ln.bonus_qty) * unit.factor
            if want + claimed.get(group[0].id, 0) > sold - back:
                left = sold - back
                raise HTTPException(409, f"Line {i}: only {left} {product.base_unit_name} of {product.name} "
                                         f"from sale #{sl.sale_id} can still be returned")
            claimed[group[0].id] = claimed.get(group[0].id, 0) + want
            # refund at the price paid in that sale (after its discount)
            price = round(sum(x.line_total_fils for x in group) / sold * unit.factor) if sold else 0
        elif ln.unit_price_fils is not None:
            price = ln.unit_price_fils
        elif body.kind == "sale_return":
            price = unit.sell_price_fils
        else:
            price = _latest_cost(db, product) * unit.factor
        prepared.append((ln, product, unit, price, ln.qty * price, group))
    gross = sum(p[4] for p in prepared)
    if body.discount_fils > gross:
        raise HTTPException(400, "The discount is bigger than the total")

    doc = StockDoc(kind=body.kind, doc_no=next_no(db, body.kind), doc_date=doc_date,
                   payment_method=body.payment_method, supplier_id=body.supplier_id, party=body.party.strip(),
                   original_no=body.original_no.strip(), notes=body.notes.strip(), discount_fils=body.discount_fils,
                   user_id=user.id)
    db.add(doc)
    db.flush()
    total = tax = cost = 0
    disc_left = body.discount_fils
    for n, (ln, product, unit, price, line_gross, group) in enumerate(prepared, start=1):
        share = disc_left if n == len(prepared) else (round(body.discount_fils * line_gross / gross) if gross else 0)
        disc_left -= share
        net = line_gross - share
        base_qty, base_bonus = ln.qty * unit.factor, ln.bonus_qty * unit.factor
        if group:
            # back into the batches it was sold from, the latest part of the sale first
            left = base_qty + base_bonus
            done = _returned(db, [x.id for x in group])
            parts = []
            for x in reversed(group):
                room = x.base_qty - done.get(x.id, 0)
                take = min(room, left)
                if take > 0:
                    parts.append((x.batch, take, x.id))
                    done[x.id] = done.get(x.id, 0) + take
                    left -= take
        elif incoming:
            cost_per_base = round(price / unit.factor) if body.kind == "stock_in" else _latest_cost(db, product)
            if body.kind == "stock_in" and base_bonus:
                cost_per_base = round(net / (base_qty + base_bonus))
            parts = [(_batch_in(db, body.kind, product, ln.expiry_date, cost_per_base, base_qty + base_bonus,
                                body.supplier_id), base_qty + base_bonus, None)]
        else:
            parts = [(b, q, None) for b, q in _batches_out(db, product, base_qty + base_bonus, ln)]
        whole = base_qty + base_bonus
        remaining = net
        charged_left = base_qty
        for j, (batch, q, sale_line_id) in enumerate(parts):
            part_total = remaining if j == len(parts) - 1 else round(net * q / whole)
            remaining -= part_total
            part_charged = min(q, charged_left)  # charged stock first, free (bonus) stock after
            charged_left -= part_charged
            part_bonus = q - part_charged
            line_tax = tax_included(part_total, product.tax_rate_bp) if body.kind == "sale_return" else 0
            line_cost = q * (batch.cost_per_base_fils or 0)
            move(db, batch, sign * q, body.kind, ref_type="doc", ref_id=doc.id, user_id=user.id,
                 note=f"{LABEL[body.kind]} {doc.doc_no}")
            db.add(StockDocLine(doc_id=doc.id, product_id=product.id, unit_id=unit.id, batch_id=batch.id,
                                base_qty=q - part_bonus, bonus_base_qty=part_bonus, sale_line_id=sale_line_id, unit_price_fils=price,
                                line_total_fils=part_total, tax_fils=line_tax, cost_fils=line_cost))
            tax += line_tax
            cost += line_cost
        db.flush()  # so a second line of the same sale item sees what this one returned
        total += net
    doc.total_fils, doc.tax_fils, doc.cost_fils = total, tax, cost
    audit(db, user, body.kind, "doc", doc.id, f"{LABEL[body.kind]} {doc.doc_no}: {total}")
    db.commit()
    db.refresh(doc)
    return doc_out(doc)
