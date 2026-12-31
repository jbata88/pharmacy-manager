"""Falcon-style inquiry screens: Tally Amounts (cash hand-over), Daily Transactions, Sales Profit List,
Sales Cost, Detail Daily Inquiry, Suggested Order Items and Item Inquiry."""
import math
from collections import defaultdict
from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, selectinload

from ..db import get_db
from ..models import (Batch, CashTally, LegacyHistory, Product, ProductUnit, PurchaseInvoice, PurchaseLine, Sale, SaleLine,
                      StockDoc, StockDocLine, Supplier, User)
from ..security import audit, current_user, verify_password
from ..stock import last_costs

router = APIRouter(prefix="/api/inquiry", tags=["inquiry"])

KIND_LABEL = {"sale": "Sales Voucher", "purchase": "Purchase Voucher", "sale_return": "Return Sales Voucher",
              "purchase_return": "Return Purchase Voucher", "stock_in": "IN VOUCHER", "stock_out": "OUT VOUCHER"}


def _span(date_from: date | None, date_to: date | None) -> tuple[datetime, datetime, date, date]:
    date_to = date_to or date.today()
    date_from = date_from or date_to
    if date_from > date_to:
        raise HTTPException(400, "'From Date' is after 'To Date'")
    return datetime.combine(date_from, time.min), datetime.combine(date_to, time.max), date_from, date_to


def _uname(u: User | None) -> str:
    return (u.full_name or u.username) if u else ""


def _big_factor(p: Product) -> int:
    return max((u.factor for u in p.units), default=1)


# ---------------- Daily Inquiry (was Tally Amounts) ----------------

def _user_cash(db: Session, user_id: int, start: datetime, end: datetime) -> dict:
    by = {"cash": 0, "card": 0, "credit": 0}
    for m, amt in db.execute(select(Sale.payment_method, func.sum(Sale.total_fils))
                             .where(Sale.user_id == user_id, Sale.status == "completed",
                                    Sale.created_at > start, Sale.created_at <= end).group_by(Sale.payment_method)):
        by[m] = amt or 0
    refunds = {"cash": 0, "card": 0, "credit": 0}
    for m, amt in db.execute(select(StockDoc.payment_method, func.sum(StockDoc.total_fils))
                             .where(StockDoc.user_id == user_id, StockDoc.kind == "sale_return",
                                    StockDoc.created_at > start, StockDoc.created_at <= end).group_by(StockDoc.payment_method)):
        refunds[m] = amt or 0
    count = db.scalar(select(func.count(Sale.id)).where(Sale.user_id == user_id, Sale.status == "completed",
                                                        Sale.created_at > start, Sale.created_at <= end))
    pur = {"cash": 0, "credit": 0}; pur_count = 0
    for m, amt, n in db.execute(select(PurchaseInvoice.payment_method, func.sum(PurchaseInvoice.total_fils), func.count(PurchaseInvoice.id))
                                .where(PurchaseInvoice.user_id == user_id, PurchaseInvoice.created_at > start,
                                       PurchaseInvoice.created_at <= end).group_by(PurchaseInvoice.payment_method)):
        pur["cash" if m == "cash" else "credit"] += amt or 0; pur_count += n
    return {"purchase_count": pur_count, "purchase_cash_fils": pur["cash"], "purchase_credit_fils": pur["credit"],
            "sales_count": count, "cash_sales_fils": by["cash"], "card_fils": by["card"] - refunds["card"],
            "credit_fils": by["credit"] - refunds["credit"], "cash_refund_fils": refunds["cash"],
            "expected_cash_fils": by["cash"] - refunds["cash"]}


def _since(db: Session, user_id: int) -> datetime:
    """A user's takings count from their last tally today, or from the start of today."""
    start = datetime.combine(date.today(), time.min)
    last = db.scalar(select(func.max(CashTally.created_at)).where(CashTally.user_id == user_id, CashTally.created_at >= start))
    return last or start - timedelta(microseconds=1)


@router.get("/tally/status")
def tally_status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    since = _since(db, user.id)
    users = db.scalars(select(User).where(User.active.is_(True), User.id != user.id).order_by(User.username)).all()
    return {"user_id": user.id, "user_name": _uname(user), "date": date.today(), "since": max(since, datetime.combine(date.today(), time.min)),
            **_user_cash(db, user.id, since, datetime.now()),
            "users": [{"id": u.id, "name": _uname(u), "username": u.username} for u in users]}


class TallyIn(BaseModel):
    counted_fils: int = Field(ge=0)
    to_user_id: int
    to_password: str = ""
    notes: str = ""


@router.post("/tally")
def save_tally(body: TallyIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Hand the cash drawer to another user. The receiving user confirms with their password."""
    to = db.get(User, body.to_user_id)
    if not to or not to.active or to.id == user.id:
        raise HTTPException(400, "Choose the user who takes over the drawer")
    if not verify_password(body.to_password, to.password_hash):
        raise HTTPException(403, f"Wrong password for {to.username}")
    since = _since(db, user.id)
    s = _user_cash(db, user.id, since, datetime.now())
    t = CashTally(user_id=user.id, to_user_id=to.id, business_date=date.today(), counted_fils=body.counted_fils,
                  expected_cash_fils=s["expected_cash_fils"], card_fils=s["card_fils"], credit_fils=s["credit_fils"],
                  notes=body.notes.strip())
    db.add(t)
    db.flush()
    audit(db, user, "tally", "cash_tally", t.id, f"to {to.username}: counted {body.counted_fils}, expected {s['expected_cash_fils']}")
    db.commit()
    return {**_tally_out(db, t)}


def _tally_out(db: Session, t: CashTally) -> dict:
    return {"id": t.id, "user_name": _uname(db.get(User, t.user_id)), "to_user_name": _uname(db.get(User, t.to_user_id)),
            "created_at": t.created_at, "counted_fils": t.counted_fils, "expected_cash_fils": t.expected_cash_fils,
            "difference_fils": t.counted_fils - t.expected_cash_fils, "card_fils": t.card_fils,
            "credit_fils": t.credit_fils, "notes": t.notes}


@router.get("/tally")
def tally_history(day: date | None = None, _: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(CashTally).where(CashTally.business_date == (day or date.today())).order_by(CashTally.id.desc())).all()
    return [_tally_out(db, t) for t in rows]


# ---------------- Daily Transactions Report ----------------

def _line_loads(lines, cls):
    """Fetch the lines with their items, units and batches in a few queries instead of several per line."""
    ln = selectinload(lines)
    return (ln.selectinload(cls.product).selectinload(Product.barcodes), ln.selectinload(cls.unit), ln.selectinload(cls.batch))


@router.get("/transactions")
def transactions(kind: str = "all", date_from: date | None = None, date_to: date | None = None, use_dates: bool = True,
                 no_from: int | None = None, no_to: int | None = None, user_id: int | None = None,
                 _: User = Depends(current_user), db: Session = Depends(get_db)):
    """One list of every voucher (sales, purchases, returns, IN/OUT) with its lines, like Falcon's report."""
    if kind != "all" and kind not in KIND_LABEL:
        raise HTTPException(400, "Unknown transaction type")
    start, end, _, _ = _span(date_from, date_to)
    out = []

    def keep(no: int, uid: int | None, when: datetime) -> bool:
        if use_dates and not (start <= when <= end):
            return False
        if no_from is not None and no < no_from or no_to is not None and no > no_to:
            return False
        return user_id is None or uid == user_id

    if kind in ("all", "sale"):
        stmt = select(Sale).order_by(Sale.id).options(selectinload(Sale.user), *_line_loads(Sale.lines, SaleLine))
        if use_dates:
            stmt = stmt.where(Sale.created_at >= start, Sale.created_at <= end)
        for s in db.scalars(stmt):
            if not keep(s.id, s.user_id, s.created_at):
                continue
            gross = sum(l.unit_price_fils * l.base_qty / l.unit.factor for l in s.lines)
            out.append({"kind": "sale", "trans_name": KIND_LABEL["sale"] + (" (void)" if s.status == "void" else ""),
                        "date": s.created_at, "no": s.id, "acc_code": "", "acc_name": s.customer_name,
                        "case": s.payment_method, "total_fils": round(gross), "disc_fils": s.discount_fils,
                        "tax_fils": s.tax_fils, "net_fils": s.total_fils, "user": _uname(s.user), "notes": s.notes or "",
                        "lines": [{"item_code": (l.product.barcodes[0].code if l.product.barcodes else ""),
                                   "item_name": l.product.name, "exp_date": l.batch.expiry_date,
                                   "qty": l.base_qty / l.unit.factor, "unit": l.unit.name, "bonus": 0,
                                   "price_fils": l.unit_price_fils, "total_fils": round(l.unit_price_fils * l.base_qty / l.unit.factor),
                                   "disc_fils": round(l.unit_price_fils * l.base_qty / l.unit.factor) - l.line_total_fils,
                                   "net_fils": l.line_total_fils, "tax_pct": l.product.tax_rate_bp / 100} for l in s.lines]})
    if kind in ("all", "purchase"):
        stmt = select(PurchaseInvoice).order_by(PurchaseInvoice.id).options(selectinload(PurchaseInvoice.supplier), *_line_loads(PurchaseInvoice.lines, PurchaseLine))
        if use_dates:
            stmt = stmt.where(PurchaseInvoice.created_at >= start, PurchaseInvoice.created_at <= end)
        for p in db.scalars(stmt):
            if not keep(p.id, p.user_id, p.created_at):
                continue
            gross = sum(l.qty * l.unit_cost_fils for l in p.lines)
            out.append({"kind": "purchase", "trans_name": KIND_LABEL["purchase"], "date": p.created_at, "no": p.id,
                        "acc_code": p.supplier.code or str(p.supplier_id), "acc_name": p.supplier.name, "case": p.payment_method or "credit",
                        "total_fils": gross, "disc_fils": gross - (p.total_fils - (p.tax_fils or 0)), "tax_fils": p.tax_fils or 0, "net_fils": p.total_fils,
                        "user": _uname(db.get(User, p.user_id)), "notes": p.notes or "", "original_no": p.invoice_no,
                        "lines": [{"item_code": (l.product.barcodes[0].code if l.product.barcodes else ""),
                                   "item_name": l.product.name, "exp_date": l.batch.expiry_date, "qty": l.qty, "unit": l.unit.name,
                                   "bonus": l.bonus_qty, "price_fils": l.unit_cost_fils, "total_fils": l.qty * l.unit_cost_fils,
                                   "disc_fils": l.discount_fils or 0, "net_fils": l.line_total_fils,
                                   "tax_pct": l.product.tax_rate_bp / 100} for l in p.lines]})
    doc_kinds = [k for k in ("sale_return", "purchase_return", "stock_in", "stock_out") if kind in ("all", k)]
    if doc_kinds:
        stmt = (select(StockDoc).where(StockDoc.kind.in_(doc_kinds)).order_by(StockDoc.id)
                .options(selectinload(StockDoc.supplier), selectinload(StockDoc.user), *_line_loads(StockDoc.lines, StockDocLine)))
        if use_dates:
            stmt = stmt.where(StockDoc.created_at >= start, StockDoc.created_at <= end)
        for d in db.scalars(stmt):
            if not keep(d.doc_no, d.user_id, d.created_at):
                continue
            gross = d.total_fils + d.discount_fils
            out.append({"kind": d.kind, "trans_name": KIND_LABEL[d.kind], "date": d.created_at, "no": d.doc_no,
                        "acc_code": (d.supplier.code or str(d.supplier_id)) if d.supplier else "", "acc_name": d.supplier.name if d.supplier else d.party,
                        "case": d.payment_method, "total_fils": gross, "disc_fils": d.discount_fils, "tax_fils": d.tax_fils,
                        "net_fils": d.total_fils, "user": _uname(d.user), "notes": d.notes, "original_no": d.original_no,
                        "lines": [{"item_code": (l.product.barcodes[0].code if l.product.barcodes else ""),
                                   "item_name": l.product.name, "exp_date": l.batch.expiry_date,
                                   "qty": l.base_qty / l.unit.factor, "unit": l.unit.name, "bonus": l.bonus_base_qty / l.unit.factor,
                                   "price_fils": l.unit_price_fils, "total_fils": round(l.unit_price_fils * l.base_qty / l.unit.factor),
                                   "disc_fils": round(l.unit_price_fils * l.base_qty / l.unit.factor) - l.line_total_fils,
                                   "net_fils": l.line_total_fils, "tax_pct": l.product.tax_rate_bp / 100} for l in d.lines]})
    # Falcon history (read-only): invoice lines copied from the old system, one row per Falcon voucher
    legacy_kinds = [k for k in ("sale", "purchase", "sale_return", "purchase_return", "stock_in", "stock_out") if kind in ("all", k)]
    if legacy_kinds and use_dates and user_id is None:
        stmt = (select(LegacyHistory).where(LegacyHistory.kind.in_(legacy_kinds), LegacyHistory.doc_date >= start.date(),
                                            LegacyHistory.doc_date <= end.date())
                .order_by(LegacyHistory.doc_date, LegacyHistory.kind, LegacyHistory.doc_no, LegacyHistory.id))
        groups: dict[tuple, dict] = {}
        sup_codes = dict(db.execute(select(Supplier.id, Supplier.code)).all())
        sup_names = dict(db.execute(select(Supplier.id, Supplier.name)).all())
        for h in db.scalars(stmt):
            no = int(h.doc_no) if (h.doc_no or "").isdigit() else 0
            if (no_from is not None and no < no_from) or (no_to is not None and no > no_to):
                continue
            g = groups.get((h.kind, h.doc_no, h.doc_date))
            if g is None:
                g = groups[(h.kind, h.doc_no, h.doc_date)] = {
                    "kind": h.kind, "trans_name": "Falcon " + KIND_LABEL[h.kind], "date": h.doc_time or datetime.combine(h.doc_date, time.min),
                    "no": h.doc_no, "acc_code": (sup_codes.get(h.supplier_id) or "") if h.supplier_id else "",
                    "acc_name": sup_names.get(h.supplier_id, "") if h.supplier_id else "", "case": h.payment or "",
                    "total_fils": 0, "disc_fils": 0, "tax_fils": 0, "net_fils": 0, "user": h.user_code, "notes": "Falcon (old system), read only",
                    "falcon": True, "lines": []}
            g["total_fils"] += h.line_total_fils; g["net_fils"] += h.line_total_fils; g["tax_fils"] += h.tax_fils
            g["lines"].append({"item_code": h.item_code, "item_name": h.item_name, "exp_date": h.expiry_date, "qty": h.qty, "unit": "box",
                               "bonus": h.bonus_qty, "price_fils": h.unit_price_fils, "total_fils": h.line_total_fils, "disc_fils": 0,
                               "net_fils": h.line_total_fils, "tax_pct": 0})
        out.extend(groups.values())
    out.sort(key=lambda r: r["date"])
    return out


# ---------------- Sales Profit List ----------------

def _stock_value_at(db: Session, when: datetime) -> int:
    """Stock value at cost, without bonus goods (Jamal, 16 Dec 2026): each batch counts its stock minus the
    bonus it received, valued at the invoice price before bonus (last purchase line of the batch).
    Batches that were not purchased (opening stock, IN vouchers without bonus) use their cost."""
    row = db.execute(text("""
        WITH pl_last AS (
          SELECT pl.batch_id, 1.0 * pl.line_total_fils / (pl.qty * u.factor) AS price
          FROM purchase_lines pl JOIN product_units u ON u.id = pl.unit_id
          WHERE pl.id IN (SELECT MAX(pl2.id) FROM purchase_lines pl2 WHERE pl2.qty > 0 GROUP BY pl2.batch_id)),
        bonus AS (
          SELECT batch_id, SUM(b) AS bonus FROM (
            SELECT pl.batch_id, pl.bonus_qty * u.factor AS b FROM purchase_lines pl
              JOIN product_units u ON u.id = pl.unit_id JOIN purchase_invoices pi ON pi.id = pl.invoice_id
              WHERE pl.bonus_qty > 0 AND pi.created_at <= :w
            UNION ALL
            SELECT l.batch_id, l.bonus_base_qty FROM stock_doc_lines l JOIN stock_docs d ON d.id = l.doc_id
              WHERE d.kind = 'stock_in' AND l.bonus_base_qty > 0 AND d.created_at <= :w) GROUP BY batch_id)
        SELECT COALESCE(SUM(MAX(q.qty - COALESCE(bonus.bonus, 0), 0) * COALESCE(pl_last.price, b.cost_per_base_fils)), 0)
        FROM batches b JOIN
        (SELECT batch_id, SUM(qty) AS qty FROM stock_movements WHERE created_at <= :w GROUP BY batch_id) q ON q.batch_id = b.id
        LEFT JOIN pl_last ON pl_last.batch_id = b.id LEFT JOIN bonus ON bonus.batch_id = b.id
        WHERE q.qty > 0"""), {"w": str(when)}).scalar()
    return int(round(row or 0))


@router.get("/sales-profit")
def sales_profit(date_from: date | None = None, date_to: date | None = None,
                 _: User = Depends(current_user), db: Session = Depends(get_db)):
    start, end, d1, d2 = _span(date_from, date_to)
    done = (Sale.created_at >= start, Sale.created_at <= end, Sale.status == "completed")
    sales, tax = db.execute(select(func.coalesce(func.sum(Sale.total_fils), 0), func.coalesce(func.sum(Sale.tax_fils), 0))
                            .where(*done)).one()
    sales_cost = db.scalar(select(func.coalesce(func.sum(SaleLine.cost_fils), 0)).join(Sale).where(*done))
    purchases = db.scalar(select(func.coalesce(func.sum(PurchaseInvoice.total_fils - PurchaseInvoice.tax_fils), 0))
                          .where(PurchaseInvoice.created_at >= start, PurchaseInvoice.created_at <= end))

    def docs(kind):
        return db.execute(select(func.coalesce(func.sum(StockDoc.total_fils), 0), func.coalesce(func.sum(StockDoc.tax_fils), 0),
                                 func.coalesce(func.sum(StockDoc.cost_fils), 0))
                          .where(StockDoc.kind == kind, StockDoc.created_at >= start, StockDoc.created_at <= end)).one()
    ret_sales, ret_tax, ret_cost = docs("sale_return")
    ret_purchase = docs("purchase_return")[0]
    in_v = docs("stock_in")[2]
    out_v = docs("stock_out")[2]
    write_offs = -int(db.execute(text("""SELECT COALESCE(SUM(m.qty * b.cost_per_base_fils), 0) FROM stock_movements m
        JOIN batches b ON b.id = m.batch_id WHERE m.kind = 'write_off' AND m.created_at BETWEEN :s AND :e"""),
        {"s": str(start), "e": str(end)}).scalar() or 0)
    # opening stock entered (or copied from Falcon) inside the period is what the period started with
    opening = db.execute(text("""SELECT COALESCE(SUM(m.qty * b.cost_per_base_fils), 0) FROM stock_movements m
        JOIN batches b ON b.id = m.batch_id WHERE m.kind = 'opening' AND m.created_at BETWEEN :s AND :e"""),
        {"s": str(start), "e": str(end)}).scalar() or 0
    initial = _stock_value_at(db, start - timedelta(microseconds=1)) + int(opening)
    last = _stock_value_at(db, end)
    net_sales = sales - ret_sales
    net_cost = sales_cost - ret_cost
    net_tax = tax - ret_tax
    profit = net_sales - net_tax - net_cost
    rows = [
        ("Initial Stock", initial, ""), ("Purchase", purchases, ""), ("Return Purchase", ret_purchase, ""),
        ("Net Purchase", purchases - ret_purchase, "red"), ("Sales", sales, ""), ("Return Sales", ret_sales, ""),
        ("Net Sales", net_sales, "red"), ("Tax included in sales", net_tax, ""), ("Sales Cost", net_cost, ""),
        ("In Voucher", in_v, ""), ("Out Voucher", out_v, ""), ("Expired / damaged written off", write_offs, ""),
        ("Last Inventory", last, ""), ("Sales Profit", profit, "blue"),
    ]
    return {"date_from": d1, "date_to": d2, "rows": [{"title": t, "amount_fils": a, "style": s} for t, a, s in rows],
            "notes": ["Stock values (Initial Stock, Last Inventory, Sales Cost, vouchers) are at cost. Initial Stock and Last Inventory leave bonus goods out and value the rest at the purchase price before bonus.",
                      "Sales Profit = Net Sales − tax − Sales Cost. Expenses are not recorded in the app."]}


# ---------------- Sales Cost ----------------

@router.get("/sales-cost")
def sales_cost(date_from: date | None = None, date_to: date | None = None,
               _: User = Depends(current_user), db: Session = Depends(get_db)):
    start, end, d1, d2 = _span(date_from, date_to)
    groups = []
    rows = db.execute(text("""
        SELECT p.id, p.name, (SELECT code FROM barcodes WHERE product_id = p.id ORDER BY id LIMIT 1) AS code,
               SUM(sl.base_qty) AS qty, SUM(sl.line_total_fils) AS net, SUM(sl.tax_fils) AS tax, SUM(sl.cost_fils) AS cost
        FROM sale_lines sl JOIN sales s ON s.id = sl.sale_id JOIN products p ON p.id = sl.product_id
        WHERE s.status = 'completed' AND s.created_at BETWEEN :s AND :e GROUP BY p.id ORDER BY p.name"""),
        {"s": str(start), "e": str(end)}).all()
    groups.append(("Sales Invoice", rows, 1))
    rows = db.execute(text("""
        SELECT p.id, p.name, (SELECT code FROM barcodes WHERE product_id = p.id ORDER BY id LIMIT 1) AS code,
               SUM(l.base_qty) AS qty, SUM(l.line_total_fils) AS net, SUM(l.tax_fils) AS tax, SUM(l.cost_fils) AS cost,
               SUM(l.bonus_base_qty) AS bonus
        FROM stock_doc_lines l JOIN stock_docs d ON d.id = l.doc_id JOIN products p ON p.id = l.product_id
        WHERE d.kind = 'sale_return' AND d.created_at BETWEEN :s AND :e GROUP BY p.id ORDER BY p.name"""),
        {"s": str(start), "e": str(end)}).all()
    groups.append(("Return Sales", rows, -1))
    out = []
    for name, rs, sign in groups:
        items = []
        for r in rs:
            m = r._mapping
            net_ex_tax = (m["net"] or 0) - (m["tax"] or 0)
            items.append({"item_code": m["code"] or "", "item_name": m["name"], "qty": sign * (m["qty"] or 0),
                          "bonus": sign * (m.get("bonus") or 0), "net_fils": sign * (m["net"] or 0),
                          "cost_fils": sign * (m["cost"] or 0), "profit_fils": sign * (net_ex_tax - (m["cost"] or 0))})
        out.append({"trans_name": name, "items": items,
                    "totals": {k: sum(i[k] for i in items) for k in ("qty", "bonus", "net_fils", "cost_fils", "profit_fils")}})
    grand = {k: sum(g["totals"][k] for g in out) for k in ("net_fils", "cost_fils", "profit_fils")}
    return {"date_from": d1, "date_to": d2, "groups": out, "totals": grand,
            "notes": ["Quantities are in each item's smallest unit. Profit is after tax: net total − tax − cost."]}


# ---------------- Detail Daily Inquiry ----------------

@router.get("/daily")
def daily(user_id: int | None = None, date_from: date | None = None, date_to: date | None = None,
          _: User = Depends(current_user), db: Session = Depends(get_db)):
    start, end, d1, d2 = _span(date_from, date_to)
    su = (Sale.user_id == user_id,) if user_id else ()
    du = (StockDoc.user_id == user_id,) if user_id else ()
    pu = (PurchaseInvoice.user_id == user_id,) if user_id else ()
    in_s = (Sale.created_at >= start, Sale.created_at <= end, *su)
    rows = []

    def add(title, amount, kind="money"):
        rows.append({"title": title, "amount": amount, "type": kind})
    cnt, total, tax, disc = db.execute(select(func.count(Sale.id), func.coalesce(func.sum(Sale.total_fils), 0),
                                              func.coalesce(func.sum(Sale.tax_fils), 0), func.coalesce(func.sum(Sale.discount_fils), 0))
                                       .where(*in_s, Sale.status == "completed")).one()
    by = {"cash": 0, "card": 0, "credit": 0}
    for m, amt in db.execute(select(Sale.payment_method, func.sum(Sale.total_fils)).where(*in_s, Sale.status == "completed")
                             .group_by(Sale.payment_method)):
        by[m] = amt or 0
    vcnt, vtot = db.execute(select(func.count(Sale.id), func.coalesce(func.sum(Sale.total_fils), 0))
                            .where(*in_s, Sale.status == "void")).one()
    add("Sales invoices", cnt, "int")
    add("Total sales", total)
    add("Cash sales", by["cash"])
    add("Credit card sales", by["card"])
    add("On account sales", by["credit"])
    add("Discounts given", disc)
    add("Tax included", tax)
    add(f"Voided sales ({vcnt})", vtot)

    def docsum(kind, method=None):
        w = [StockDoc.kind == kind, StockDoc.created_at >= start, StockDoc.created_at <= end, *du]
        if method:
            w.append(StockDoc.payment_method == method)
        return db.execute(select(func.count(StockDoc.id), func.coalesce(func.sum(StockDoc.total_fils), 0)).where(*w)).one()
    rc, rt = docsum("sale_return")
    add(f"Return sales ({rc})", rt)
    cash_ref = docsum("sale_return", "cash")[1]
    add("Cash refunded", cash_ref)
    add("Net sales after returns", total - rt)
    add("Net cash (cash sales − cash refunds)", by["cash"] - cash_ref)
    pc, pt = db.execute(select(func.count(PurchaseInvoice.id), func.coalesce(func.sum(PurchaseInvoice.total_fils), 0))
                        .where(PurchaseInvoice.created_at >= start, PurchaseInvoice.created_at <= end, *pu)).one()
    add(f"Purchases ({pc})", pt)
    prc, prt = docsum("purchase_return")
    add(f"Return purchases ({prc})", prt)
    ic, it_ = docsum("stock_in")
    add(f"IN vouchers ({ic})", it_)
    oc, ot = docsum("stock_out")
    add(f"OUT vouchers ({oc})", ot)
    who = db.get(User, user_id) if user_id else None
    return {"user_name": _uname(who) if who else "All users", "date_from": d1, "date_to": d2, "rows": rows}


# ---------------- Suggested Order Items ----------------

@router.get("/suggested-order")
def suggested_order(supplier_id: int | None = None, date_from: date | None = None, date_to: date | None = None,
                    months: float = 1, only_needed: bool = False,
                    _: User = Depends(current_user), db: Session = Depends(get_db)):
    """Falcon's Suggested Order Items: per item available stock, sold in the period, sold this year and last year,
    monthly average and suggested order quantity. Quantities are in boxes (each item's largest unit).
    Sales copied from Falcon count too."""
    date_to = date_to or date.today()
    # from 1 January, but at least 90 days, or the monthly average is meaningless at the start of a year
    date_from = date_from or min(date(date_to.year, 1, 1), date_to - timedelta(days=89))
    if date_from > date_to:
        raise HTTPException(400, "'Sold Items From Date' is after 'To Date'")
    year_start, prev_start, prev_end = date(date_to.year, 1, 1), date(date_to.year - 1, 1, 1), date(date_to.year - 1, 12, 31)
    lo = min(date_from, prev_start)
    today = date.today()

    stmt = select(Product).where(Product.active.is_(True))
    if supplier_id:
        bought = select(PurchaseLine.product_id).join(PurchaseInvoice).where(PurchaseInvoice.supplier_id == supplier_id)
        batches = select(Batch.product_id).where(Batch.supplier_id == supplier_id)
        legacy = select(LegacyHistory.product_id).where(LegacyHistory.supplier_id == supplier_id, LegacyHistory.product_id.is_not(None))
        stmt = stmt.where((Product.supplier_id == supplier_id) | Product.id.in_(bought) | Product.id.in_(batches) | Product.id.in_(legacy))
    products = {p.id: p for p in db.scalars(stmt)}
    if not products:
        return {"rows": [], "date_from": date_from, "date_to": date_to, "months": months}

    # daily sold quantity per product (base units), app sales minus returns, plus Falcon history (boxes)
    sold: dict[int, dict[date, float]] = defaultdict(lambda: defaultdict(float))
    for pid, d, qty in db.execute(text("""SELECT sl.product_id, date(s.created_at), SUM(sl.base_qty) FROM sale_lines sl
            JOIN sales s ON s.id = sl.sale_id WHERE s.status = 'completed' AND date(s.created_at) BETWEEN :a AND :b
            GROUP BY sl.product_id, date(s.created_at)"""), {"a": str(lo), "b": str(date_to)}):
        sold[pid][date.fromisoformat(d)] += qty
    for pid, d, qty in db.execute(text("""SELECT l.product_id, date(sd.created_at), SUM(l.base_qty + l.bonus_base_qty)
            FROM stock_doc_lines l JOIN stock_docs sd ON sd.id = l.doc_id WHERE sd.kind = 'sale_return'
            AND date(sd.created_at) BETWEEN :a AND :b GROUP BY l.product_id, date(sd.created_at)"""), {"a": str(lo), "b": str(date_to)}):
        sold[pid][date.fromisoformat(d)] -= qty
    for pid, kind, d, qty, bonus in db.execute(select(LegacyHistory.product_id, LegacyHistory.kind, LegacyHistory.doc_date,
                                                      func.sum(LegacyHistory.qty), func.sum(LegacyHistory.bonus_qty))
                                               .where(LegacyHistory.kind.in_(("sale", "sale_return")),
                                                      LegacyHistory.product_id.in_(list(products)),
                                                      LegacyHistory.doc_date >= lo, LegacyHistory.doc_date <= date_to)
                                               .group_by(LegacyHistory.product_id, LegacyHistory.kind, LegacyHistory.doc_date)):
        f = _big_factor(products[pid])
        sold[pid][d] += (1 if kind == "sale" else -1) * ((qty or 0) + (bonus or 0)) * f

    stock = dict(db.execute(select(Batch.product_id, func.sum(Batch.qty_on_hand))
                            .where(Batch.qty_on_hand > 0, (Batch.expiry_date.is_(None)) | (Batch.expiry_date >= today))
                            .group_by(Batch.product_id)).all())
    period_months = max(((date_to - date_from).days + 1) / 30.44, 1 / 30.44)
    rows = []
    for pid, p in products.items():
        f = _big_factor(p)
        days = sold.get(pid, {})
        s_period = sum(q for d, q in days.items() if date_from <= d <= date_to) / f
        s_year = sum(q for d, q in days.items() if year_start <= d <= date_to) / f
        s_prev = sum(q for d, q in days.items() if prev_start <= d <= prev_end) / f
        avail = (stock.get(pid) or 0) / f
        avg = s_period / period_months
        soq = max(0, math.ceil(avg * months - avail - 1e-9))
        if not (avail or s_period or s_year or s_prev):
            continue
        if only_needed and soq == 0:
            continue
        rows.append({"product_id": pid, "item_name": p.name, "available": round(avail, 2), "sold": round(s_period, 2),
                     "year_sale": round(s_year, 2), "prev_year": round(s_prev, 2), "monthly_avg": round(avg, 1),
                     "soq": soq, "reorder_level": p.reorder_level})
    rows.sort(key=lambda r: r["item_name"])
    return {"rows": rows, "date_from": date_from, "date_to": date_to, "months": months}


# ---------------- Item Inquiry ----------------

@router.get("/item/{product_id}")
def item_inquiry(product_id: int, only_with_qty: bool = False, _: User = Depends(current_user), db: Session = Depends(get_db)):
    p = db.get(Product, product_id)
    if not p:
        raise HTTPException(404, "Item not found")
    today = date.today()
    f = _big_factor(p)
    big = max(p.units, key=lambda u: u.factor)
    batches = db.scalars(select(Batch).where(Batch.product_id == p.id, Batch.qty_on_hand > 0)
                         .order_by(Batch.expiry_date.is_(None), Batch.expiry_date)).all()
    on_hand = sum(b.qty_on_hand for b in batches)
    latest = db.scalar(select(Batch).where(Batch.product_id == p.id).order_by(Batch.received_at.desc(), Batch.id.desc()))
    cost = (latest.cost_per_base_fils if latest and latest.cost_per_base_fils else p.cost_price_fils) * f
    sup = db.get(Supplier, p.supplier_id) if p.supplier_id else None
    year_start = datetime(today.year, 1, 1)

    def sold_this_year(pid: int, factor: int) -> float:
        q = db.scalar(select(func.coalesce(func.sum(SaleLine.base_qty), 0)).join(Sale)
                      .where(SaleLine.product_id == pid, Sale.status == "completed", Sale.created_at >= year_start)) or 0
        lq = db.scalar(select(func.coalesce(func.sum(LegacyHistory.qty), 0)).where(
            LegacyHistory.product_id == pid, LegacyHistory.kind == "sale", LegacyHistory.doc_date >= year_start.date())) or 0
        return round(q / factor + lq, 2)

    alts = []
    if p.generic_name.strip():
        for a in db.scalars(select(Product).where(func.lower(Product.generic_name) == p.generic_name.strip().lower(),
                                                  Product.id != p.id, Product.active.is_(True)).order_by(Product.name)):
            af = _big_factor(a)
            qty = db.scalar(select(func.coalesce(func.sum(Batch.qty_on_hand), 0)).where(
                Batch.product_id == a.id, Batch.qty_on_hand > 0, (Batch.expiry_date.is_(None)) | (Batch.expiry_date >= today))) or 0
            if only_with_qty and qty <= 0:
                continue
            al = db.scalar(select(Batch).where(Batch.product_id == a.id).order_by(Batch.received_at.desc(), Batch.id.desc()))
            alts.append({"product_id": a.id, "item_name": a.name, "on_hand": round(qty / af, 2),
                         "cost_fils": ((al.cost_per_base_fils if al and al.cost_per_base_fils else a.cost_price_fils) * af),
                         "retail_fils": max(a.units, key=lambda u: u.factor).sell_price_fils,
                         "sales": sold_this_year(a.id, af)})
    return {
        "product_id": p.id, "item_name": p.name, "item_code": p.barcodes[0].code if p.barcodes else "", "unit": big.name,
        "details": [("Dealer", sup.name if sup else ""), ("Generic Name", p.generic_name), ("Category", p.category),
                    ("Classification", p.classification), ("Location", p.location),
                    ("Order Level", str(p.reorder_level)), ("OnHand", f"{round(on_hand / f, 2):g} {big.name}"),
                    ("O. Cost", f"{cost / 1000:.3f}"), ("O. Retail", f"{big.sell_price_fils / 1000:.3f}"),
                    ("Sold this year", f"{sold_this_year(p.id, f):g} {big.name}")],
        "quantities": [{"expiry_date": b.expiry_date, "qty": round(b.qty_on_hand / f, 2), "retail_fils": big.sell_price_fils,
                        "expired": bool(b.expiry_date and b.expiry_date < today)} for b in batches],
        "alternatives": alts,
        "info": {"dosage": p.dosage, "precautions": p.precautions, "interactions": p.interactions, "remarks": p.remarks},
        "falcon_count": db.scalar(select(func.count(LegacyHistory.id)).where(LegacyHistory.product_id == p.id)) or 0,
        "falcon_history": [{"date": h.doc_date, "kind": "Falcon " + KIND_LABEL.get(h.kind, h.kind), "no": h.doc_no, "qty": h.qty,
                            "bonus": h.bonus_qty, "price_fils": h.unit_price_fils, "total_fils": h.line_total_fils,
                            "expiry_date": h.expiry_date, "party": (db.get(Supplier, h.supplier_id).name if h.supplier_id and db.get(Supplier, h.supplier_id) else "")}
                           for h in db.scalars(select(LegacyHistory).where(LegacyHistory.product_id == p.id)
                                               .order_by(LegacyHistory.doc_date.desc(), LegacyHistory.id.desc()).limit(300))],
    }


# ---------------- Orders preparation ----------------

@router.get("/order-prep")
def order_prep(supplier_id: int, _: User = Depends(current_user), db: Session = Depends(get_db)):
    """All items of one supplier (its dealer on the item card, or bought from it before) with stock, expiry,
    order level, cost and recent sales, so the user can type how many boxes to order of each.
    Quantities are in boxes (each item's largest unit)."""
    bought = select(PurchaseLine.product_id).join(PurchaseInvoice).where(PurchaseInvoice.supplier_id == supplier_id)
    batches = select(Batch.product_id).where(Batch.supplier_id == supplier_id)
    legacy = select(LegacyHistory.product_id).where(LegacyHistory.supplier_id == supplier_id, LegacyHistory.product_id.is_not(None))
    products = db.scalars(select(Product).where(Product.active.is_(True),
                                                (Product.supplier_id == supplier_id) | Product.id.in_(bought)
                                                | Product.id.in_(batches) | Product.id.in_(legacy))
                          .order_by(Product.name)).all()
    if not products:
        return {"rows": []}
    ids = [p.id for p in products]
    today = date.today()
    good, nearest, expired = {}, {}, {}
    for pid, qty, exp in db.execute(select(Batch.product_id, Batch.qty_on_hand, Batch.expiry_date)
                                    .where(Batch.product_id.in_(ids), Batch.qty_on_hand > 0)):
        if exp is not None and exp < today:
            expired[pid] = expired.get(pid, 0) + qty
        else:
            good[pid] = good.get(pid, 0) + qty
            if exp is not None and (pid not in nearest or exp < nearest[pid]):
                nearest[pid] = exp
    since = today - timedelta(days=30)
    sold = dict(db.execute(select(SaleLine.product_id, func.sum(SaleLine.base_qty)).join(Sale, Sale.id == SaleLine.sale_id)
                           .where(Sale.status == "completed", SaleLine.product_id.in_(ids), func.date(Sale.created_at) >= str(since))
                           .group_by(SaleLine.product_id)).all())
    # Falcon's sales in the same 30 days count too (boxes), so the column is right from the first day after go-live
    falcon_sold = dict(db.execute(select(LegacyHistory.product_id, func.sum(LegacyHistory.qty))
                                  .where(LegacyHistory.kind == "sale", LegacyHistory.product_id.in_(ids), LegacyHistory.doc_date >= since)
                                  .group_by(LegacyHistory.product_id)).all())
    last_cost = {}
    for pid, cost, uf in db.execute(select(PurchaseLine.product_id, PurchaseLine.unit_cost_fils, ProductUnit.factor)
                                    .join(PurchaseInvoice).join(ProductUnit, ProductUnit.id == PurchaseLine.unit_id)
                                    .where(PurchaseLine.product_id.in_(ids), PurchaseInvoice.supplier_id == supplier_id)
                                    .order_by(PurchaseLine.id)):
        last_cost[pid] = cost / (uf or 1)  # per base unit; the latest purchase from this supplier wins
    any_cost = last_costs(db, ids)  # no purchase from this supplier: last cost from anyone / Falcon stock / card
    rows = []
    for p in products:
        f = _big_factor(p)
        big = max(p.units, key=lambda u: u.factor) if p.units else None
        per_base = last_cost.get(p.id) or any_cost.get(p.id) or 0
        cost_box = round(per_base * f) if per_base else None
        rows.append({"product_id": p.id, "code": next((b.code for b in p.barcodes if b.kind != "qr"), ""), "name": p.name,
                     "generic_name": p.generic_name, "unit": big.name if big else p.base_unit_name, "factor": f,
                     "stock": round(good.get(p.id, 0) / f, 2), "expired": round(expired.get(p.id, 0) / f, 2),
                     "nearest_expiry": nearest.get(p.id), "reorder_level": round(p.reorder_level / f, 2),
                     "sold_30_days": round((sold.get(p.id) or 0) / f + (falcon_sold.get(p.id) or 0), 2), "cost_fils": cost_box,
                     "price_fils": big.sell_price_fils if big else 0})
    return {"rows": rows}
