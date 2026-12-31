"""Reports. Each returns {"title", "tables": [{"title", "columns", "rows", "totals"}], "notes"}.

Column types tell the screen how to show a value: text, int, money (fils), pct, date, datetime.
Money in sale lines is tax-inclusive; "revenue" in margin reports is net of tax.
"""
import math
from collections import defaultdict
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..security import current_user

router = APIRouter(prefix="/api/reports", tags=["reports"])

WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]


def col(key, label, type="text"):
    return {"key": key, "label": label, "type": type}


def table(title, columns, rows, totals=None):
    return {"title": title, "columns": columns, "rows": rows, "totals": totals}


def rng(date_from: date | None, date_to: date | None, default_days: int = 30):
    date_to = date_to or date.today()
    date_from = date_from or date_to - timedelta(days=default_days - 1)
    if date_from > date_to:
        raise HTTPException(400, "'From' is after 'To'")
    return date_from, date_to, {"start": f"{date_from} 00:00:00", "end": f"{date_to} 23:59:59.999999"}


def q(db: Session, sql: str, **params) -> list[dict]:
    return [dict(r._mapping) for r in db.execute(text(sql), params)]


def sum_of(rows, *keys):
    return {k: sum(r.get(k) or 0 for r in rows) for k in keys}


def pct(part, whole):
    return round(100 * part / whole, 1) if whole else None


# Sellable unexpired quantity per product, and the base-unit (factor 1) shelf price.
STOCK_CTE = """
WITH stock AS (
  SELECT product_id, SUM(qty_on_hand) AS qty, SUM(qty_on_hand * cost_per_base_fils) AS cost_value
  FROM batches WHERE qty_on_hand > 0 AND (expiry_date IS NULL OR expiry_date >= :today) GROUP BY product_id),
base_price AS (SELECT product_id, sell_price_fils FROM product_units WHERE factor = 1)
"""

# Sold per product since :start (smallest unit), Falcon's sales included so the figures are right from go-live on.
SOLD_CTE = """sold AS (SELECT product_id, CAST(ROUND(SUM(qty)) AS INTEGER) AS qty FROM (
            SELECT sl.product_id, sl.base_qty AS qty FROM sale_lines sl JOIN sales s ON s.id = sl.sale_id
            WHERE s.status = 'completed' AND s.created_at >= :start
            UNION ALL
            SELECT lh.product_id, lh.qty * (SELECT MAX(factor) FROM product_units u WHERE u.product_id = lh.product_id)
            FROM legacy_history lh WHERE lh.kind = 'sale' AND lh.product_id IS NOT NULL AND lh.doc_date >= date(:start))
          GROUP BY product_id)"""

REPORTS = {
    "near_expiry": "Near-expiry stock",
    "write_offs": "Write-off log",
    "reorder": "Reorder / low stock",
    "dead_stock": "Dead and slow-moving stock",
    "valuation": "Stock valuation",
    "batch_trace": "Batch / lot traceability",
    "z_report": "Daily sales summary (Z-report)",
    "margin": "Gross margin by item and category",
    "top_sellers": "Top sellers",
    "sales_by_time": "Sales by hour and weekday",
    "by_cashier": "Sales by cashier",
    "purchase_history": "Purchase history by supplier",
    "supplier_compare": "Supplier price comparison",
}


@router.get("")
def list_reports(_: User = Depends(current_user)):
    return [{"key": k, "title": v} for k, v in REPORTS.items()]


# ---------------- inventory ----------------

@router.get("/near_expiry")
def near_expiry(days: int = 90, _: User = Depends(current_user), db: Session = Depends(get_db)):
    today = date.today()
    rows = q(db, """
        SELECT p.name AS product, p.category, b.batch_no, b.expiry_date,
               CAST(julianday(b.expiry_date) - julianday(:today) AS INTEGER) AS days_left,
               b.qty_on_hand AS qty, p.base_unit_name AS unit,
               b.qty_on_hand * b.cost_per_base_fils AS cost_value,
               b.qty_on_hand * COALESCE(bp.sell_price_fils, 0) AS retail_value, s.name AS supplier
        FROM batches b JOIN products p ON p.id = b.product_id
        LEFT JOIN product_units bp ON bp.product_id = p.id AND bp.factor = 1
        LEFT JOIN suppliers s ON s.id = b.supplier_id
        WHERE b.qty_on_hand > 0 AND b.expiry_date IS NOT NULL AND b.expiry_date <= :limit
        ORDER BY b.expiry_date, p.name""", today=str(today), limit=str(today + timedelta(days=days)))
    cols = [col("product", "Product"), col("category", "Category"), col("batch_no", "Batch"), col("expiry_date", "Expiry", "date"),
            col("days_left", "Days left", "int"), col("qty", "Qty", "int"), col("unit", "Unit"),
            col("cost_value", "Cost value", "money"), col("retail_value", "Retail value", "money"), col("supplier", "Supplier")]
    expired = [r for r in rows if r["days_left"] < 0]
    tables = []
    if expired:
        tables.append(table(f"Already expired ({len(expired)} batches)", cols, expired, sum_of(expired, "qty", "cost_value", "retail_value")))
    for lo, hi in ((0, 30), (31, 60), (61, 90), (91, days)):
        if lo > days:
            break
        part = [r for r in rows if lo <= r["days_left"] <= min(hi, days)]
        tables.append(table(f"Expiring in {lo}–{min(hi, days)} days ({len(part)} batches)", cols, part,
                            sum_of(part, "qty", "cost_value", "retail_value")))
    return {"title": REPORTS["near_expiry"], "tables": tables,
            "notes": ["Cost value is what the stock cost you; it is lost if the batch expires unsold.",
                      "Use Stock & expiry to return batches to the supplier or write them off."]}


@router.get("/write_offs")
def write_offs(date_from: date | None = None, date_to: date | None = None,
               _: User = Depends(current_user), db: Session = Depends(get_db)):
    f, t, p = rng(date_from, date_to, 90)
    rows = q(db, """
        SELECT m.created_at AS at, p.name AS product, b.batch_no, b.expiry_date, -m.qty AS qty, p.base_unit_name AS unit,
               -m.qty * b.cost_per_base_fils AS value_lost, m.note AS reason, COALESCE(NULLIF(u.full_name, ''), u.username) AS by_user
        FROM stock_movements m JOIN batches b ON b.id = m.batch_id JOIN products p ON p.id = b.product_id
        LEFT JOIN users u ON u.id = m.user_id
        WHERE m.kind = 'write_off' AND m.created_at BETWEEN :start AND :end ORDER BY m.created_at DESC""", **p)
    by_reason = defaultdict(lambda: {"count": 0, "value_lost": 0})
    for r in rows:
        k = (r["reason"] or "").split(":")[0] or "other"
        by_reason[k]["count"] += 1
        by_reason[k]["value_lost"] += r["value_lost"]
    reason_rows = [{"reason": k, **v} for k, v in sorted(by_reason.items(), key=lambda x: -x[1]["value_lost"])]
    return {"title": REPORTS["write_offs"], "tables": [
        table("By reason", [col("reason", "Reason"), col("count", "Write-offs", "int"), col("value_lost", "Value lost", "money")],
              reason_rows, sum_of(reason_rows, "count", "value_lost")),
        table(f"All write-offs {f} to {t}", [col("at", "When", "datetime"), col("product", "Product"), col("batch_no", "Batch"),
              col("expiry_date", "Expiry", "date"), col("qty", "Qty", "int"), col("unit", "Unit"),
              col("value_lost", "Value lost (cost)", "money"), col("reason", "Reason"), col("by_user", "By")],
              rows, sum_of(rows, "qty", "value_lost"))],
        "notes": ["Write off stock from Stock & expiry (admin): choose a batch and press Write off."]}


@router.get("/reorder")
def reorder(lookback_days: int = 30, cover_days: int = 30, _: User = Depends(current_user), db: Session = Depends(get_db)):
    today = date.today()
    start = f"{today - timedelta(days=lookback_days)} 00:00:00"
    rows = q(db, STOCK_CTE + """,
        """ + SOLD_CTE + """,
        last_buy AS (SELECT pl.product_id, s.name AS supplier, MAX(pi.invoice_date) AS last_date
                     FROM purchase_lines pl JOIN purchase_invoices pi ON pi.id = pl.invoice_id JOIN suppliers s ON s.id = pi.supplier_id
                     GROUP BY pl.product_id)
        SELECT p.id, p.name AS product, p.category, p.base_unit_name AS unit, p.reorder_level,
               COALESCE(st.qty, 0) AS in_stock, COALESCE(sd.qty, 0) AS sold, COALESCE(lb.supplier, (SELECT sp.name FROM batches b2 JOIN suppliers sp ON sp.id = b2.supplier_id
                                     WHERE b2.product_id = p.id ORDER BY b2.id DESC LIMIT 1)) AS last_supplier
        FROM products p LEFT JOIN stock st ON st.product_id = p.id LEFT JOIN sold sd ON sd.product_id = p.id
        LEFT JOIN last_buy lb ON lb.product_id = p.id
        WHERE p.active = 1""", today=str(today), start=start)
    out = []
    for r in rows:
        per_day = r["sold"] / lookback_days
        days_left = (r["in_stock"] / per_day) if per_day else None
        need = per_day * cover_days + r["reorder_level"] - r["in_stock"]
        low = r["in_stock"] <= r["reorder_level"] and (r["reorder_level"] > 0 or r["sold"] > 0)
        if not (low or (days_left is not None and days_left < cover_days)):
            continue
        out.append({**r, "per_day": round(per_day, 2), "days_left": None if days_left is None else round(days_left),
                    "suggested": max(0, math.ceil(need))})
    out.sort(key=lambda r: (r["days_left"] if r["days_left"] is not None else 10 ** 6, r["product"]))
    return {"title": REPORTS["reorder"], "tables": [table(
        f"Items to reorder ({len(out)})",
        [col("product", "Product"), col("category", "Category"), col("in_stock", "In stock", "int"), col("unit", "Unit"),
         col("reorder_level", "Reorder level", "int"), col("sold", f"Sold, last {lookback_days} days", "int"),
         col("per_day", "Avg per day"), col("days_left", "Days of stock left", "int"),
         col("suggested", f"Suggested order (covers {cover_days} days)", "int"), col("last_supplier", "Last supplier")], out)],
        "notes": [f"Suggested order = average daily sales over the last {lookback_days} days × {cover_days} days + reorder level − stock, "
                  "in the smallest unit. Expired stock is not counted.",
                  "Listed: items at or below their reorder level, or that will run out within the cover period."]}


@router.get("/dead_stock")
def dead_stock(days: int = 90, max_sold: int = 0, _: User = Depends(current_user), db: Session = Depends(get_db)):
    today = date.today()
    rows = q(db, STOCK_CTE + """,
        """ + SOLD_CTE + """,
        last_sale AS (SELECT product_id, MAX(at) AS at FROM (
                      SELECT sl.product_id, s.created_at AS at FROM sale_lines sl JOIN sales s ON s.id = sl.sale_id WHERE s.status = 'completed'
                      UNION ALL SELECT product_id, doc_date FROM legacy_history WHERE kind = 'sale' AND product_id IS NOT NULL)
                      GROUP BY product_id)
        SELECT p.name AS product, p.category, st.qty AS in_stock, p.base_unit_name AS unit, st.cost_value,
               st.qty * COALESCE(bp.sell_price_fils, 0) AS retail_value, COALESCE(sd.qty, 0) AS sold, ls.at AS last_sale
        FROM products p JOIN stock st ON st.product_id = p.id LEFT JOIN sold sd ON sd.product_id = p.id
        LEFT JOIN last_sale ls ON ls.product_id = p.id LEFT JOIN base_price bp ON bp.product_id = p.id
        WHERE COALESCE(sd.qty, 0) <= :max_sold ORDER BY st.cost_value DESC""",
             today=str(today), start=f"{today - timedelta(days=days)} 00:00:00", max_sold=max_sold)
    return {"title": REPORTS["dead_stock"], "tables": [table(
        f"In stock, sold {max_sold if max_sold else 'nothing'}{' or less' if max_sold else ''} in the last {days} days ({len(rows)} items)",
        [col("product", "Product"), col("category", "Category"), col("in_stock", "In stock", "int"), col("unit", "Unit"),
         col("sold", f"Sold, last {days} days", "int"), col("last_sale", "Last sold", "datetime"),
         col("cost_value", "Cash tied up (cost)", "money"), col("retail_value", "Retail value", "money")],
        rows, sum_of(rows, "in_stock", "cost_value", "retail_value"))],
        "notes": ["Set 'Max sold' above 0 to include slow movers, not only items with no sales."]}


@router.get("/valuation")
def valuation(_: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = q(db, STOCK_CTE + """
        SELECT COALESCE(NULLIF(p.category, ''), '(no category)') AS category, p.name AS product, st.qty, p.base_unit_name AS unit,
               st.cost_value, st.qty * COALESCE(bp.sell_price_fils, 0) AS retail_value
        FROM products p JOIN stock st ON st.product_id = p.id LEFT JOIN base_price bp ON bp.product_id = p.id
        ORDER BY category, p.name""", today=str(date.today()))
    cats = defaultdict(lambda: {"items": 0, "cost_value": 0, "retail_value": 0})
    for r in rows:
        r["margin"] = r["retail_value"] - r["cost_value"]
        c = cats[r["category"]]
        c["items"] += 1
        c["cost_value"] += r["cost_value"]
        c["retail_value"] += r["retail_value"]
    cat_rows = [{"category": k, **v, "margin": v["retail_value"] - v["cost_value"],
                 "margin_pct": pct(v["retail_value"] - v["cost_value"], v["retail_value"])} for k, v in sorted(cats.items())]
    tot = sum_of(cat_rows, "items", "cost_value", "retail_value", "margin")
    tot["margin_pct"] = pct(tot["margin"], tot["retail_value"])
    return {"title": REPORTS["valuation"], "tables": [
        table("By category", [col("category", "Category"), col("items", "Items", "int"), col("cost_value", "At cost", "money"),
              col("retail_value", "At retail (incl. tax)", "money"), col("margin", "Potential margin", "money"),
              col("margin_pct", "Margin %", "pct")], cat_rows, tot),
        table("By item", [col("category", "Category"), col("product", "Product"), col("qty", "Qty", "int"), col("unit", "Unit"),
              col("cost_value", "At cost", "money"), col("retail_value", "At retail", "money"), col("margin", "Potential margin", "money")],
              rows, sum_of(rows, "cost_value", "retail_value", "margin"))],
        "notes": ["Unexpired stock only (expired stock is in the near-expiry report). Retail uses the smallest-unit shelf price.",
                  "Set a category on each product (Products screen) to get a useful split."]}


@router.get("/batch_trace")
def batch_trace(batch: str = "", product: str = "", _: User = Depends(current_user), db: Session = Depends(get_db)):
    if not batch.strip() and not product.strip():
        return {"title": REPORTS["batch_trace"], "tables": [],
                "notes": ["Enter a batch / lot number (and optionally a product name) to see where it came from and who received it."]}
    params = {"batch": f"%{batch.strip()}%", "product": f"%{product.strip()}%"}
    batches = q(db, """
        SELECT b.id, p.name AS product, b.batch_no, b.expiry_date, s.name AS supplier, b.received_at, b.qty_on_hand AS in_stock
        FROM batches b JOIN products p ON p.id = b.product_id LEFT JOIN suppliers s ON s.id = b.supplier_id
        WHERE b.batch_no LIKE :batch AND (p.name LIKE :product OR p.generic_name LIKE :product)
        ORDER BY p.name, b.batch_no LIMIT 50""", **params)
    ids = [b["id"] for b in batches] or [0]
    sold = q(db, f"""
        SELECT s.id AS sale_no, s.created_at AS at, p.name AS product, b.batch_no, sl.base_qty AS qty,
               NULLIF(s.customer_name, '') AS customer, COALESCE(NULLIF(u.full_name, ''), u.username) AS cashier, s.status
        FROM sale_lines sl JOIN sales s ON s.id = sl.sale_id JOIN batches b ON b.id = sl.batch_id
        JOIN products p ON p.id = sl.product_id JOIN users u ON u.id = s.user_id
        WHERE sl.batch_id IN ({",".join(str(int(i)) for i in ids)}) ORDER BY s.created_at DESC""")
    return {"title": REPORTS["batch_trace"], "tables": [
        table("Matching batches", [col("product", "Product"), col("batch_no", "Batch"), col("expiry_date", "Expiry", "date"),
              col("supplier", "Supplier"), col("received_at", "Received", "datetime"), col("in_stock", "Still in stock", "int")], batches),
        table(f"Sales from these batches ({len(sold)})", [col("sale_no", "Sale #", "int"), col("at", "When", "datetime"),
              col("product", "Product"), col("batch_no", "Batch"), col("qty", "Qty", "int"), col("customer", "Customer"),
              col("cashier", "Cashier"), col("status", "Status")], sold, sum_of(sold, "qty"))],
        "notes": ["Customers are only known when the cashier typed a name on the sale. Patient records are not kept yet."]}


# ---------------- sales ----------------

SALES_WHERE = "s.created_at BETWEEN :start AND :end"
# Sale lines of the period minus the items brought back in it (Return Sales), so profit matches Close day.
NET_LINES = f"""(SELECT sl.product_id, sl.base_qty, sl.line_total_fils, sl.tax_fils, sl.cost_fils
    FROM sale_lines sl JOIN sales s ON s.id = sl.sale_id WHERE s.status = 'completed' AND {SALES_WHERE}
    UNION ALL
    SELECT l.product_id, -(l.base_qty + l.bonus_base_qty), -l.line_total_fils, -l.tax_fils, -l.cost_fils
    FROM stock_doc_lines l JOIN stock_docs s ON s.id = l.doc_id WHERE s.kind = 'sale_return' AND {SALES_WHERE})"""



# ---------------- Falcon (old system) sales, read only ----------------
# Lines copied from Falcon into legacy_history. They are only added to report tables here; they never touch
# stock, day totals or Close day. Falcon quantities are boxes: converted to the item's smallest unit.

def _falcon_params(f, t):
    return {"ff": str(f), "ft": str(t)}


def _falcon_items(db, f, t) -> list[dict]:
    return q(db, """SELECT COALESCE(p.name, NULLIF(lh.item_name, ''), lh.item_code) AS name,
                   SUM(CASE lh.kind WHEN 'sale' THEN 1 ELSE -1 END * lh.qty * COALESCE(u.factor, 1)) AS qty,
                   SUM(CASE lh.kind WHEN 'sale' THEN 1 ELSE -1 END * lh.line_total_fils) AS sales
                   FROM legacy_history lh LEFT JOIN products p ON p.id = lh.product_id
                   LEFT JOIN (SELECT product_id, MAX(factor) AS factor FROM product_units GROUP BY product_id) u ON u.product_id = lh.product_id
                   WHERE lh.kind IN ('sale', 'sale_return') AND lh.doc_date BETWEEN :ff AND :ft GROUP BY 1""", **_falcon_params(f, t))


def _falcon_docs(db, f, t, kind="sale") -> str:
    """One row per Falcon invoice (sale or sale return) in the period."""
    return f"""(SELECT lh.doc_no, lh.doc_date, MIN(lh.doc_time) AS doc_time, MAX(lh.payment) AS payment, MAX(lh.user_code) AS user_code,
               SUM(lh.line_total_fils) AS total FROM legacy_history lh
               WHERE lh.kind = '{kind}' AND lh.doc_date BETWEEN :ff AND :ft GROUP BY lh.doc_no, lh.doc_date)"""


def _falcon_margin_lines(db, f, t) -> tuple[list[dict], int, int]:
    """Falcon sale lines (minus returns) with an ESTIMATED cost: the item's last Falcon purchase before the
    sale date, pre-tax, with bonus lowering it (purchase net before tax / (qty + bonus)). If the item was never
    bought in Falcon before that date, the item's current cost (last cost per box) is used.
    Returns (lines with a cost, lines without any cost, lines that used the fallback)."""
    rows = q(db, """SELECT lh.kind, lh.product_id, lh.qty, lh.line_total_fils AS total, lh.tax_fils AS tax,
                   COALESCE(p.name, NULLIF(lh.item_name, ''), lh.item_code) AS name,
                   COALESCE(NULLIF(p.category, ''), '(no category)') AS category, COALESCE(p.prescription_only, 0) AS rx,
                   COALESCE(u.factor, 1) AS factor,
                   (SELECT 1.0 * (b.line_total_fils - b.tax_fils) / (b.qty + b.bonus_qty) FROM legacy_history b
                    WHERE b.product_id = lh.product_id AND b.kind = 'purchase' AND b.doc_date <= lh.doc_date AND b.qty > 0
                    ORDER BY b.doc_date DESC, b.id DESC LIMIT 1) AS box_cost
                   FROM legacy_history lh LEFT JOIN products p ON p.id = lh.product_id
                   LEFT JOIN (SELECT product_id, MAX(factor) AS factor FROM product_units GROUP BY product_id) u ON u.product_id = lh.product_id
                   WHERE lh.kind IN ('sale', 'sale_return') AND lh.doc_date BETWEEN :ff AND :ft""", **_falcon_params(f, t))
    from ..stock import last_costs
    fallback = last_costs(db, list({r["product_id"] for r in rows if r["product_id"] and r["box_cost"] is None}))
    out, missing, used_fallback = [], 0, 0
    for r in rows:
        box_cost = r["box_cost"]
        if box_cost is None and r["product_id"] and fallback.get(r["product_id"]):
            box_cost = fallback[r["product_id"]] * r["factor"]; used_fallback += 1
        if box_cost is None:
            missing += 1
            continue
        sign = 1 if r["kind"] == "sale" else -1
        revenue = r["total"] - r["tax"]
        cost = round(box_cost * r["qty"])
        out.append({"name": r["name"], "category": r["category"], "rx": r["rx"], "qty": sign * r["qty"] * r["factor"],
                    "sales": sign * r["total"], "revenue": sign * revenue, "cost": sign * cost, "profit": sign * (revenue - cost)})
    return out, missing, used_fallback


def _add_falcon(rows: list[dict], lines: list[dict], key: str) -> list[dict]:
    """Add Falcon lines into margin rows grouped by key (name or category), tracking Falcon's estimated profit."""
    by = {r["name"]: {**r, "falcon_profit": 0} for r in rows}
    for ln in lines:
        k = ln[key]
        m = by.setdefault(k, {"name": k, "category": ln["category"], "rx": ln["rx"], "qty": 0, "sales": 0, "revenue": 0,
                              "cost": 0, "profit": 0, "falcon_profit": 0})
        for c in ("qty", "sales", "revenue", "cost", "profit"):
            m[c] = (m.get(c) or 0) + ln[c]
        m["falcon_profit"] += ln["profit"]
    for m in by.values():
        m["qty"] = round(m.get("qty") or 0)
        m["margin_pct"] = pct(m["profit"], m["revenue"])
    return list(by.values())


def _falcon_cost_note(missing: int, fb: int) -> str:
    return (f"Falcon profit is ESTIMATED: each Falcon sale is costed at the item's last Falcon purchase price before the sale "
            f"(before tax, bonus lowers it); {fb} lines used the item's current cost because it had no earlier Falcon purchase; "
            f"{missing} lines had no cost at all and are left out.")


FALCON_NOTE = "Falcon rows come from the old system's history (read only). They do not change stock, day totals or Close day."


@router.get("/z_report")
def z_report(date_from: date | None = None, date_to: date | None = None,
             _: User = Depends(current_user), db: Session = Depends(get_db)):
    f, t, p = rng(date_from, date_to, 1)
    labels = {"cash": "Cash", "card": "Credit card", "credit": "On account"}
    pay = q(db, f"""SELECT s.payment_method AS method, COUNT(*) AS sales, SUM(s.total_fils) AS total, SUM(s.tax_fils) AS tax,
                     SUM(s.discount_fils) AS discounts FROM sales s WHERE s.status = 'completed' AND {SALES_WHERE}
                     GROUP BY s.payment_method""", **p)
    found = {r["method"] for r in pay}
    pay += [{"method": m, "sales": 0, "total": 0, "tax": 0, "discounts": 0} for m in labels if m not in found]
    for r in pay:
        r["method"] = labels.get(r["method"], r["method"])
    pay.sort(key=lambda r: list(labels.values()).index(r["method"]) if r["method"] in labels.values() else 9)
    voids = q(db, f"""SELECT COUNT(*) AS count, COALESCE(SUM(s.total_fils), 0) AS value FROM sales s
                      WHERE s.status = 'void' AND {SALES_WHERE}""", **p)[0]
    cashiers = q(db, f"""SELECT COALESCE(NULLIF(u.full_name, ''), u.username) AS cashier, COUNT(*) AS sales, SUM(s.total_fils) AS total,
                         SUM(CASE WHEN s.payment_method = 'cash' THEN s.total_fils ELSE 0 END) AS cash
                         FROM sales s JOIN users u ON u.id = s.user_id WHERE s.status = 'completed' AND {SALES_WHERE}
                         GROUP BY u.id ORDER BY total DESC""", **p)
    ret = q(db, f"""SELECT COUNT(*) AS count, COALESCE(SUM(s.total_fils), 0) AS value,
                    COALESCE(SUM(CASE WHEN s.payment_method = 'cash' THEN s.total_fils ELSE 0 END), 0) AS cash
                    FROM stock_docs s WHERE s.kind = 'sale_return' AND {SALES_WHERE}""", **p)[0]
    other = [{"item": "Return Sales", "count": ret["count"], "value": ret["value"]},
             {"item": "Cash refunded", "count": None, "value": ret["cash"]},
             {"item": "Voided sales", "count": voids["count"], "value": voids["value"]},
             {"item": "Discounts given", "count": None, "value": sum(r["discounts"] for r in pay)},
             {"item": "Tax included in sales", "count": None, "value": sum(r["tax"] for r in pay)}]
    fz = q(db, f"""SELECT COALESCE(NULLIF(d.payment, ''), '(not set)') AS method, COUNT(*) AS sales, SUM(d.total) AS total
                   FROM {_falcon_docs(db, f, t)} d GROUP BY 1 ORDER BY total DESC""", **_falcon_params(f, t))
    fr = q(db, f"SELECT COUNT(*) AS n, COALESCE(SUM(d.total), 0) AS total FROM {_falcon_docs(db, f, t, 'sale_return')} d", **_falcon_params(f, t))[0]
    if fr["n"]:
        fz.append({"method": "Falcon sale returns", "sales": fr["n"], "total": -fr["total"]})
    period = str(f) if f == t else f"{f} to {t}"
    falcon_tables = [table("Falcon sales (old system)", [col("method", "Payment"), col("sales", "Invoices", "int"), col("total", "Total", "money")],
                           fz, sum_of(fz, "sales", "total"))] if fz else []
    return {"title": f"{REPORTS['z_report']}: {period}", "tables": [
        table("By payment method", [col("method", "Payment"), col("sales", "Sales", "int"), col("total", "Total", "money"),
              col("discounts", "Discounts", "money"), col("tax", "Tax included", "money")], pay,
              sum_of(pay, "sales", "total", "discounts", "tax")),
        table("Voids, discounts and tax", [col("item", "Item"), col("count", "Count", "int"), col("value", "Value", "money")], other),
        table("By cashier", [col("cashier", "Cashier"), col("sales", "Sales", "int"), col("total", "Total", "money"),
              col("cash", "Of which cash", "money")], cashiers, sum_of(cashiers, "sales", "total", "cash"))] + falcon_tables,
        "notes": ["Insurance and wallet payments are not available as payment methods yet."] + ([FALCON_NOTE] if falcon_tables else [])}


def _margin_rows(db, p, group):
    key = "p.name" if group == "item" else "COALESCE(NULLIF(p.category, ''), '(no category)')"
    rows = q(db, f"""SELECT {key} AS name, MAX(COALESCE(NULLIF(p.category, ''), '(no category)')) AS category,
                     MAX(p.prescription_only) AS rx,
                     SUM(sl.base_qty) AS qty, SUM(sl.line_total_fils) AS sales, SUM(sl.line_total_fils - sl.tax_fils) AS revenue,
                     SUM(sl.cost_fils) AS cost, SUM(sl.line_total_fils - sl.tax_fils - sl.cost_fils) AS profit
                     FROM {NET_LINES} sl JOIN products p ON p.id = sl.product_id GROUP BY {key}""", **p)
    for r in rows:
        r["margin_pct"] = pct(r["profit"], r["revenue"])
    return rows


@router.get("/margin")
def margin(date_from: date | None = None, date_to: date | None = None,
           _: User = Depends(current_user), db: Session = Depends(get_db)):
    f, t, p = rng(date_from, date_to)
    fl, missing, fb = _falcon_margin_lines(db, f, t)
    cats = sorted(_add_falcon(_margin_rows(db, p, "category"), fl, "category"), key=lambda r: -r["profit"])
    items = sorted(_add_falcon(_margin_rows(db, p, "item"), fl, "name"), key=lambda r: -r["profit"])
    rx = q(db, f"""SELECT CASE WHEN p.prescription_only THEN 'Prescription only' ELSE 'Over the counter' END AS name,
                   SUM(sl.line_total_fils - sl.tax_fils) AS revenue, SUM(sl.cost_fils) AS cost,
                   SUM(sl.line_total_fils - sl.tax_fils - sl.cost_fils) AS profit
                   FROM {NET_LINES} sl JOIN products p ON p.id = sl.product_id GROUP BY 1""", **p)
    rx = _add_falcon(rx, [{**ln, "rxname": "Prescription only" if ln["rx"] else "Over the counter"} for ln in fl], "rxname")

    def tot(rows):
        t_ = sum_of(rows, "qty", "sales", "revenue", "cost", "profit", "falcon_profit") if rows and "qty" in rows[0] else sum_of(rows, "revenue", "cost", "profit", "falcon_profit")
        t_["margin_pct"] = pct(t_["profit"], t_["revenue"])
        return t_
    money = [col("revenue", "Revenue (excl. tax)", "money"), col("cost", "Cost", "money"), col("profit", "Gross profit", "money"),
             col("margin_pct", "Margin %", "pct"), col("falcon_profit", "Of which Falcon (estimated)", "money")]
    return {"title": f"{REPORTS['margin']}: {f} to {t}", "tables": [
        table("Prescription vs over the counter", [col("name", "Type")] + money, rx, tot(rx)),
        table("By category", [col("name", "Category"), col("qty", "Qty", "int")] + money, cats, tot(cats)),
        table("By item", [col("name", "Item"), col("category", "Category"), col("qty", "Qty", "int")] + money, items, tot(items))],
        "notes": [_falcon_cost_note(missing, fb), FALCON_NOTE,
                  "Cost is the batch cost of the exact stock sold (bonus goods lower it). Mark prescription-only items and set "
                  "categories (for example Rx, OTC, Cosmetics, Supplements) on the Products screen for a useful split."]}


@router.get("/top_sellers")
def top_sellers(date_from: date | None = None, date_to: date | None = None, limit: int = 20,
                _: User = Depends(current_user), db: Session = Depends(get_db)):
    f, t, p = rng(date_from, date_to)
    rows = _margin_rows(db, p, "item")
    merged = {r["name"]: {**r, "falcon_qty": 0, "falcon_sales": 0} for r in rows}
    for fr in _falcon_items(db, f, t):
        m = merged.setdefault(fr["name"], {"name": fr["name"], "qty": 0, "sales": 0, "profit": None, "margin_pct": None,
                                           "falcon_qty": 0, "falcon_sales": 0})
        m["falcon_qty"] += round(fr["qty"] or 0); m["falcon_sales"] += fr["sales"] or 0
    fl, missing, fb = _falcon_margin_lines(db, f, t)
    for ln in fl:
        m = merged[ln["name"]] if ln["name"] in merged else None
        if m is None:
            continue
        m["profit"] = (m["profit"] or 0) + ln["profit"]; m["revenue"] = (m.get("revenue") or 0) + ln["revenue"]
        m["falcon_profit"] = m.get("falcon_profit", 0) + ln["profit"]
    for m in merged.values():
        m["total_qty"] = (m["qty"] or 0) + m["falcon_qty"]; m["total_sales"] = (m["sales"] or 0) + m["falcon_sales"]
        m["margin_pct"] = pct(m["profit"] or 0, m.get("revenue") or 0)
    cols = [col("rank", "#", "int"), col("name", "Item"), col("total_qty", "Qty", "int"), col("total_sales", "Sales (incl. tax)", "money"),
            col("falcon_sales", "Of which Falcon", "money"), col("profit", "Gross profit", "money"),
            col("falcon_profit", "Of which Falcon (estimated)", "money"), col("margin_pct", "Margin %", "pct")]
    by_rev = [{**r, "rank": i + 1} for i, r in enumerate(sorted(merged.values(), key=lambda r: -r["total_sales"])[:limit])]
    by_profit = [{**r, "rank": i + 1} for i, r in enumerate(sorted(merged.values(), key=lambda r: -(r["profit"] or 0))[:limit])]
    return {"title": f"{REPORTS['top_sellers']}: {f} to {t}", "tables": [
        table(f"Top {limit} by sales", cols, by_rev), table(f"Top {limit} by gross profit", cols, by_profit)],
        "notes": ["Top sellers include Falcon sales (net of Falcon returns) for the same dates. " + FALCON_NOTE, _falcon_cost_note(missing, fb)]}


@router.get("/sales_by_time")
def sales_by_time(date_from: date | None = None, date_to: date | None = None,
                  _: User = Depends(current_user), db: Session = Depends(get_db)):
    f, t, p = rng(date_from, date_to)
    hours = q(db, f"""SELECT CAST(strftime('%H', s.created_at) AS INTEGER) AS h, COUNT(*) AS sales, SUM(s.total_fils) AS total
                      FROM sales s WHERE s.status = 'completed' AND {SALES_WHERE} GROUP BY 1 ORDER BY 1""", **p)
    for r in hours:
        r["hour"] = f"{r['h']:02d}:00–{r['h']:02d}:59"
        r["avg"] = r["total"] // r["sales"] if r["sales"] else 0
    days = q(db, f"""SELECT CAST(strftime('%w', s.created_at) AS INTEGER) AS d, COUNT(*) AS sales, SUM(s.total_fils) AS total,
                     COUNT(DISTINCT date(s.created_at)) AS n_days
                     FROM sales s WHERE s.status = 'completed' AND {SALES_WHERE} GROUP BY 1""", **p)
    for r in days:
        r["weekday"] = WEEKDAYS[r["d"]]
        r["per_day"] = r["total"] // r["n_days"] if r["n_days"] else 0
    fp = _falcon_params(f, t)
    fh = {r["h"]: r for r in q(db, f"""SELECT CAST(strftime('%H', d.doc_time) AS INTEGER) AS h, COUNT(*) AS n, SUM(d.total) AS total
                                      FROM {_falcon_docs(db, f, t)} d WHERE d.doc_time IS NOT NULL GROUP BY 1""", **fp)}
    fd = {r["d"]: r for r in q(db, f"""SELECT CAST(strftime('%w', d.doc_date) AS INTEGER) AS d, COUNT(*) AS n, SUM(d.total) AS total
                                      FROM {_falcon_docs(db, f, t)} d GROUP BY 1""", **fp)}
    for h, r in fh.items():
        if not any(x["h"] == h for x in hours):
            hours.append({"h": h, "hour": f"{h:02d}:00–{h:02d}:59", "sales": 0, "total": 0, "avg": 0})
    for d, r in fd.items():
        if not any(x["d"] == d for x in days):
            days.append({"d": d, "weekday": WEEKDAYS[d], "sales": 0, "total": 0, "n_days": 0, "per_day": 0})
    for r in hours:
        r["falcon_sales"] = fh.get(r["h"], {}).get("n", 0); r["falcon_total"] = fh.get(r["h"], {}).get("total", 0)
    for r in days:
        r["falcon_sales"] = fd.get(r["d"], {}).get("n", 0); r["falcon_total"] = fd.get(r["d"], {}).get("total", 0)
    hours.sort(key=lambda r: r["h"])
    days.sort(key=lambda r: (r["d"] - 6) % 7)  # Saturday first
    return {"title": f"{REPORTS['sales_by_time']}: {f} to {t}", "tables": [
        table("By hour of day", [col("hour", "Hour"), col("sales", "Sales", "int"), col("total", "Total", "money"),
              col("avg", "Average sale", "money"), col("falcon_sales", "Falcon sales", "int"), col("falcon_total", "Falcon total", "money")],
              hours, sum_of(hours, "sales", "total", "falcon_sales", "falcon_total")),
        table("By weekday", [col("weekday", "Day"), col("n_days", "Days with sales", "int"), col("sales", "Sales", "int"),
              col("total", "Total", "money"), col("per_day", "Average per day", "money"), col("falcon_sales", "Falcon sales", "int"),
              col("falcon_total", "Falcon total", "money")], days, sum_of(days, "sales", "total", "falcon_sales", "falcon_total"))],
        "notes": ["Falcon columns: invoices from the old system for the same dates (by the time Falcon recorded). " + FALCON_NOTE]}


@router.get("/by_cashier")
def by_cashier(date_from: date | None = None, date_to: date | None = None,
               _: User = Depends(current_user), db: Session = Depends(get_db)):
    f, t, p = rng(date_from, date_to)
    rows = q(db, f"""SELECT COALESCE(NULLIF(u.full_name, ''), u.username) AS cashier, u.role,
                     SUM(CASE WHEN s.status = 'completed' THEN 1 ELSE 0 END) AS sales,
                     SUM(CASE WHEN s.status = 'completed' THEN s.total_fils ELSE 0 END) AS total,
                     SUM(CASE WHEN s.status = 'completed' THEN s.discount_fils ELSE 0 END) AS discounts,
                     SUM(CASE WHEN s.status = 'void' THEN 1 ELSE 0 END) AS voids,
                     SUM(CASE WHEN s.status = 'void' THEN s.total_fils ELSE 0 END) AS void_value
                     FROM sales s JOIN users u ON u.id = s.user_id WHERE {SALES_WHERE} GROUP BY u.id ORDER BY total DESC""", **p)
    for r in q(db, f"""SELECT COALESCE(NULLIF(d.user_code, ''), '?') AS code, COUNT(*) AS sales, SUM(d.total) AS total
                       FROM {_falcon_docs(db, f, t)} d GROUP BY 1 ORDER BY total DESC""", **_falcon_params(f, t)):
        rows.append({"cashier": f"Falcon user {r['code']}", "role": "Falcon", "sales": r["sales"], "total": r["total"],
                     "discounts": 0, "voids": 0, "void_value": 0})
    for r in rows:
        r["avg"] = r["total"] // r["sales"] if r["sales"] else 0
    return {"title": f"{REPORTS['by_cashier']}: {f} to {t}", "tables": [table("By cashier", [
        col("cashier", "Cashier"), col("role", "Role"), col("sales", "Sales", "int"), col("total", "Total", "money"),
        col("avg", "Average sale", "money"), col("discounts", "Discounts given", "money"),
        col("voids", "Voided sales", "int"), col("void_value", "Voided value", "money")],
        rows, sum_of(rows, "sales", "total", "discounts", "voids", "void_value"))],
        "notes": ["Voided sales are counted against the cashier who made the sale; only an admin can void.",
                  "Rows marked Falcon are invoices from the old system for the same dates, by Falcon user number. " + FALCON_NOTE]}


# ---------------- purchasing ----------------

@router.get("/purchase_history")
def purchase_history(date_from: date | None = None, date_to: date | None = None, supplier_id: int | None = None,
                     product: str = "", _: User = Depends(current_user), db: Session = Depends(get_db)):
    f, t, p = rng(date_from, date_to, 365)
    all_lines = q(db, """
        SELECT pi.id AS invoice, pi.invoice_no, pi.invoice_date, s.id AS supplier_id, s.name AS supplier, p.name AS product,
               pl.product_id, u.name AS unit, pl.unit_id, pl.qty, pl.bonus_qty, pl.unit_cost_fils AS unit_cost, pl.line_total_fils AS line_total
        FROM purchase_lines pl JOIN purchase_invoices pi ON pi.id = pl.invoice_id JOIN suppliers s ON s.id = pi.supplier_id
        JOIN products p ON p.id = pl.product_id JOIN product_units u ON u.id = pl.unit_id
        WHERE p.name LIKE :product ORDER BY pi.invoice_date, pi.id, pl.id""", product=f"%{product.strip()}%")
    prev: dict = {}
    rows = []
    for r in all_lines:  # compare with the previous price from the same supplier for the same item and unit
        k = (r["supplier_id"], r["product_id"], r["unit_id"])
        before = prev.get(k)
        prev[k] = r["unit_cost"]
        if not (str(f) <= str(r["invoice_date"]) <= str(t)) or (supplier_id and r["supplier_id"] != supplier_id):
            continue
        r["prev_cost"] = before
        r["change_pct"] = pct(r["unit_cost"] - before, before) if before else None
        rows.append(r)
    rows.reverse()
    by_sup = defaultdict(lambda: {"invoices": set(), "lines": 0, "total": 0})
    for r in rows:
        b = by_sup[r["supplier"]]
        b["invoices"].add(r["invoice"])
        b["lines"] += 1
        b["total"] += r["line_total"]
    sup_rows = [{"supplier": k, "invoices": len(v["invoices"]), "lines": v["lines"], "total": v["total"]}
                for k, v in sorted(by_sup.items(), key=lambda x: -x[1]["total"])]
    changes = [r for r in rows if r["change_pct"]]
    line_cols = [col("invoice_date", "Date", "date"), col("supplier", "Supplier"), col("invoice_no", "Invoice no."),
                 col("product", "Item"), col("unit", "Unit"), col("qty", "Qty", "int"), col("bonus_qty", "Bonus", "int"),
                 col("unit_cost", "Unit cost", "money"), col("prev_cost", "Previous cost", "money"),
                 col("change_pct", "Change %", "pct"), col("line_total", "Line total", "money")]
    return {"title": f"{REPORTS['purchase_history']}: {f} to {t}", "tables": [
        table("By supplier", [col("supplier", "Supplier"), col("invoices", "Invoices", "int"), col("lines", "Lines", "int"),
              col("total", "Total", "money")], sup_rows, sum_of(sup_rows, "invoices", "lines", "total")),
        table(f"Price changes ({len(changes)})", line_cols, changes),
        table("All purchase lines", line_cols, rows, sum_of(rows, "line_total"))],
        "notes": ["Previous cost is the last price paid to the same supplier for the same item and pack size."]}


@router.get("/supplier_compare")
def supplier_compare(product: str = "", _: User = Depends(current_user), db: Session = Depends(get_db)):
    lines = q(db, """
        SELECT p.name AS product, s.name AS supplier, pi.invoice_date, pl.line_total_fils AS total,
               pl.qty * u.factor AS paid_base, (pl.qty + pl.bonus_qty) * u.factor AS got_base, p.base_unit_name AS unit
        FROM purchase_lines pl JOIN purchase_invoices pi ON pi.id = pl.invoice_id JOIN suppliers s ON s.id = pi.supplier_id
        JOIN products p ON p.id = pl.product_id JOIN product_units u ON u.id = pl.unit_id
        WHERE p.name LIKE :product OR p.generic_name LIKE :product ORDER BY pi.invoice_date, pi.id""", product=f"%{product.strip()}%")
    agg: dict = {}
    for r in lines:
        a = agg.setdefault((r["product"], r["supplier"]), {"product": r["product"], "supplier": r["supplier"], "unit": r["unit"],
                                                           "purchases": 0, "costs": []})
        a["purchases"] += 1
        a["last_date"] = r["invoice_date"]
        list_cost = round(r["total"] / r["paid_base"]) if r["paid_base"] else 0
        eff = round(r["total"] / r["got_base"]) if r["got_base"] else 0
        a["costs"].append(eff)
        a["last_cost"], a["last_effective"] = list_cost, eff
    by_product = defaultdict(list)
    for a in agg.values():
        a["min_cost"], a["max_cost"] = min(a["costs"]), max(a["costs"])
        del a["costs"]
        by_product[a["product"]].append(a)
    rows = []
    for prod in sorted(by_product):
        group = sorted(by_product[prod], key=lambda a: a["last_effective"])
        best = group[0]["last_effective"]
        for a in group:
            a["vs_best_pct"] = pct(a["last_effective"] - best, best) if len(group) > 1 else None
            a["best"] = "cheapest" if len(group) > 1 and a["last_effective"] == best else ""
            rows.append(a)
    multi = [r for r in rows if len(by_product[r["product"]]) > 1]
    cols = [col("product", "Item"), col("supplier", "Supplier"), col("purchases", "Purchases", "int"),
            col("last_date", "Last bought", "date"), col("last_cost", "Last price per unit", "money"),
            col("last_effective", "Last cost incl. bonus", "money"), col("min_cost", "Lowest", "money"),
            col("max_cost", "Highest", "money"), col("vs_best_pct", "vs cheapest %", "pct"), col("best", ""), col("unit", "Per")]
    return {"title": REPORTS["supplier_compare"], "tables": [
        table(f"Items bought from more than one supplier ({len({r['product'] for r in multi})})", cols, multi),
        table("All items and suppliers", cols, rows)],
        "notes": ["Prices are per smallest unit so pack sizes can be compared. 'Incl. bonus' spreads the price over free goods too."]}
