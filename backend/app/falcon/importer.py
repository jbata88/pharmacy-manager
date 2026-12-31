"""Copy Falcon's data (from its Oracle exp backup) into a Pharmacy Manager database.

What is copied
- Items -> products (source "falcon", legacy_id "falcon:<item code>"), one unit: "strip" for items named
  "... 1 SACHET" / "1SH" / "ONE SACH" (Falcon's way of writing a single strip), otherwise "box"; Falcon's sale price
  (tax-inclusive) and tax rate, plus every barcode Falcon knows for the item.
- Stock on hand -> one opening batch per expiry date, from Falcon's stock-by-expiry table; when that table
  does not cover the whole quantity, the rest takes the expiry of the item's latest purchase.
- Suppliers (Arabic names kept) with phone numbers.
- Every sale, return, purchase and stock voucher line of every year -> legacy_history (read-only history
  for reports and reorder advice; it never changes stock or day totals).

What is not copied: Falcon user PINs (create users in the app), insurance plans, patients, cheques, accounts.

Existing products are never overwritten: an item whose barcode is already in the database is linked to that
product (legacy_id and empty fields are filled in) and gets its stock there.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from sqlalchemy import insert, select
from sqlalchemy.orm import Session, selectinload

from ..models import Barcode, Batch, LegacyHistory, Product, ProductUnit, StockMovement, Supplier
from .dump import Dump

SOURCE = "falcon"
KINDS = {1: "sale", 5: "sale_return", 2: "purchase", 6: "purchase_return",
         8: "stock_in", 11: "stock_in", 9: "stock_out", 12: "stock_out", 7: "stock_out"}
SYSTEM_ACCOUNTS = {"00001", "00002", "00003", "00004", "00005", "00006", "00007"}
SUPPLIER_TYPE = 23


def fils(jod) -> int:
    return int(round((jod or 0) * 1000))


# Items Falcon names "... 1 SACHET", "1SH.", "ONE SACH" are sold one strip at a time: their unit is "strip".
STRIP_NAME = re.compile(r"\b(?:1|ONE)\s*(?:SH|SACH|SACHET|SACHETS|SACHT|SAC)\b", re.I)


def unit_for(name: str) -> str:
    return "strip" if STRIP_NAME.search(name or "") else "box"


MAX_PRICE_FILS = 2_000_000  # 2,000 JOD: above this a Falcon price is a typing mistake (e.g. a barcode)


def sale_price(it: dict) -> int:
    f = fils(it.get("SalePrice"))
    return f if 0 < f <= MAX_PRICE_FILS else 0


def unit_cost(it: dict) -> int:
    """Last purchase cost; Falcon's average cost is sometimes far off, so it is only a fallback."""
    for k in ("LLCPrice", "AVG_Cost", "LFCPrice"):
        f = fils(it.get(k))
        if 0 < f <= MAX_PRICE_FILS:
            return f
    return 0


def tax_rate(it: dict) -> int:
    """Falcon's tax % in basis points. More than 100% is a typing mistake (it would multiply purchase totals): 0."""
    bp = int(round((it.get("ExgPrc") or 0) * 100))
    return bp if 0 <= bp <= 10_000 else 0


def clean(s) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def gtin_key(code: str | None) -> str | None:
    """Digits of a GTIN without leading zeros, also from a GS1 scan (01 + 14 digits + ...)."""
    if not code:
        return None
    if code.startswith("01") and len(code) >= 16 and code[2:16].isdigit():
        code = code[2:16]
    return code.lstrip("0") or None if code.isdigit() else None


@dataclass
class Report:
    dump_info: dict = field(default_factory=dict)
    year_schema: str = ""
    stock_date: str = ""
    opening_at: str = ""
    counts: dict = field(default_factory=dict)
    stock: dict = field(default_factory=dict)
    history: list = field(default_factory=list)        # per year and kind: Falcon total vs imported
    stock_rows: list = field(default_factory=list)     # per item with stock
    problems: list = field(default_factory=list)       # (item code, name, problem)
    suppliers: list = field(default_factory=list)
    users: list = field(default_factory=list)

    def problem(self, code, name, text):
        self.problems.append({"code": code or "", "name": name or "", "problem": text})


class ItemIndex:
    """Finds Falcon's item for any code seen on an invoice line."""

    def __init__(self, items: dict[str, dict], switches: list[tuple[str, str]]):
        self.items = items
        self.alt: dict[str, str] = {}
        for code, it in items.items():
            if it.get("ItemNCode"):
                self.alt.setdefault(it["ItemNCode"], code)
        for main, other in switches:
            if main in items and other:
                self.alt.setdefault(other, main)
        self.gtin: dict[str, str] = {}
        for code in items:
            g = gtin_key(code)
            if g:
                self.gtin.setdefault(g, code)
        self.others: dict[str, list[str]] = defaultdict(list)
        names = Counter(clean(it.get("ItemNameA")) for it in items.values())
        self.by_name = {clean(it.get("ItemNameA")): c for c, it in items.items() if names[clean(it.get("ItemNameA"))] == 1}
        for other, main in self.alt.items():
            self.others[main].append(other)
            g = gtin_key(other)
            if g:
                self.gtin.setdefault(g, main)

    def find(self, *codes: str | None, name: str = "") -> str | None:
        k = self._find(*codes)
        return k if k or not name else self.by_name.get(name)

    def _find(self, *codes: str | None) -> str | None:
        for c in codes:
            if c and c in self.items:
                return c
        for c in codes:
            if c and c in self.alt:
                return self.alt[c]
        for c in codes:
            g = gtin_key(c)
            if g and g in self.gtin:
                return self.gtin[g]
        return None

    def codes_for(self, code: str) -> list[str]:
        out = ([] if code.startswith("name:") else [code]) + self.others.get(code, [])
        return [c for c in dict.fromkeys(out) if c and len(c) <= 64]


TABLES = ("Item_Card", "ITEMSWICH", "QDP_S", "AcctsA", "Dealer", "Header_S", "TransActn_S", "Uhead")


def check_dump(dump: Dump) -> dict:
    """Look at a backup before anything is cleared. Returns {"problem": text or "", "year", "items", "last_invoice"}."""
    years = dump.year_schemas()
    if not years:
        return {"problem": "it has no Falcon year data"}
    year = max(years)
    # everything of the newest year is needed; of older years only the invoices (history)
    need = [(years[year], t) for t in TABLES] + [(s, t) for s in years.values() for t in ("Header_S", "TransActn_S")]
    broken = sorted({f"{s}.{t}" for s, t in need if (s, t) in dump.unreadable})
    if broken:
        return {"problem": "the file is damaged or was copied before the backup had finished (" + ", ".join(broken) + ")"}
    missing = [t for t in ("Item_Card", "QDP_S", "Header_S", "TransActn_S") if (years[year], t) not in dump.index()]
    if missing:
        return {"problem": f"part of {year} is missing ({', '.join(missing)}); the backup may not have finished"}
    n = dump.count(years[year], "Item_Card")
    if n <= 0:
        return {"problem": f"it has no items for {year}; the backup may not have finished"}
    last = None
    for y in sorted(years, reverse=True):
        last = max((r["VHFDate"] for r in dump.rows(years[y], "Header_S") if r.get("VHFDate")), default=None)
        if last:
            break
    return {"problem": "", "year": year, "items": n, "last_invoice": last.date() if last else None}


def run(db: Session, dump: Dump, *, history: bool = True, log=print) -> Report:
    rep = Report()
    info = dump.info()
    rep.dump_info = {"made with": f"exp {info.version} (classic export)", "taken": info.created,
                     "type": info.mode, "character set": f"{info.charset_id} ({info.encoding})"}
    years = dump.year_schemas()
    if not years:
        raise ValueError("No Falcon year data (schemas named like P2026_250) found in this backup")
    year = max(years)
    Y = rep.year_schema = years[year]
    log(f"Reading items from {Y}...")

    # ------------------------------------------------------------ Falcon items
    items: dict[str, dict] = {}
    no_code = 0
    for r in dump.rows(Y, "Item_Card"):
        # Falcon's item key is ItemOCode; a few hundred old items only have the short code, or only a name.
        code = clean(r.get("ItemOCode")) or clean(r.get("ItemNCode"))
        if not code:
            if not clean(r.get("ItemNameA")):
                continue
            no_code += 1
            code = "name:" + clean(r.get("ItemNameA"))[:59]
        items.setdefault(code, r)
    switches = [(clean(r["ItemOCode"]), clean(r["ItemNCode"])) for r in dump.rows(Y, "ITEMSWICH")]
    idx = ItemIndex(items, switches)
    # If Falcon's year end was already run, the newest year has items (with opening quantities) but no
    # invoices yet: take dates, purchases and the expiry list from the last year that has invoices.
    H = Y
    for y in sorted(years, reverse=True):
        if any(True for _ in dump.rows(years[y], "Header_S")):
            H = years[y]
            break
    last_dates = [r["VHFDate"] for r in dump.rows(H, "Header_S") if r.get("VHFDate")]
    stock_date = max(last_dates).date() if last_dates else dt.date.today()
    rep.stock_date = stock_date.isoformat()

    # ------------------------------------------------------------ suppliers
    log("Suppliers...")
    accounts = {clean(r["AccCode"]): r for r in dump.rows(Y, "AcctsA")}
    dealers = {clean(r["AccCode"]): r for r in dump.rows(Y, "Dealer")}
    wanted = {c for c, a in accounts.items() if a.get("TypeNo") == SUPPLIER_TYPE}
    wanted |= {clean(it.get("AccCode")) for it in items.values() if it.get("AccCode")}
    purchase_headers = [h for h in dump.rows(H, "Header_S") if h.get("TransKind") in (2, 6)]
    wanted |= {clean(h.get("CAccNo")) for h in purchase_headers if h.get("CAccNo")}
    wanted = {c for c in wanted if c in accounts and c not in SYSTEM_ACCOUNTS}

    existing_sup = {s.name: s for s in db.scalars(select(Supplier))}
    sup_by_code: dict[str, Supplier] = {}
    for code in sorted(wanted):
        a = accounts[code]
        name = clean(a.get("AccNameE")) or clean(a.get("AccNameA")) or f"Falcon supplier {code}"
        d = dealers.get(code, {})
        phone = " / ".join(x for x in (clean(d.get("Telephone")), clean(d.get("Fax"))) if x)[:50]
        s = existing_sup.get(name)
        if s is None:
            s = Supplier(name=name[:150], phone=phone, notes=f"Falcon account {code}", code=str(code)[:20])
            db.add(s)
            existing_sup[name] = s
        if not s.code:
            s.code = str(code)[:20]
        sup_by_code[code] = s
        rep.suppliers.append({"code": code, "name": name, "phone": phone})
    db.flush()

    # ------------------------------------------------------------ products
    log(f"Products ({len(items)})...")
    active_codes: set[str] = set()
    hist_years = list(years.items()) if history else [(year, Y)]
    for y, sch in hist_years:
        if y >= year - 1:
            for r in dump.rows(sch, "TransActn_S"):
                k = idx.find(clean(r.get("ItemOCode")), clean(r.get("ItemNCode")), name=clean(r.get("ItemNameA")))
                if k:
                    active_codes.add(k)

    products = db.scalars(select(Product).options(selectinload(Product.units), selectinload(Product.barcodes))).all()
    by_barcode = {b.code: p for p in products for b in p.barcodes}
    by_legacy = {p.legacy_id: p for p in products if p.legacy_id}
    preexisting = {id(p) for p in products}
    prod_by_code: dict[str, Product] = {}
    added = linked = barcodes_added = barcode_conflicts = no_cost = 0
    for code, it in items.items():
        legacy = f"{SOURCE}:{code}"
        codes = idx.codes_for(code)
        p = by_legacy.get(legacy) or next(
            (by_barcode[c] for c in codes if c in by_barcode and id(by_barcode[c]) in preexisting), None)
        name = clean(it.get("ItemNameA")) or clean(it.get("ItemNameE")) or code
        cat = clean(it.get("Category")) or clean(it.get("Classification"))
        tax_bp = tax_rate(it)
        pct = it.get("ExgPrc") or 0
        if pct and (pct < 1 or pct > 16):
            rep.problem(code, name, f"tax {pct:g}% in Falcon looks wrong" + ("; imported as 0%" if pct and not tax_bp else ""))
        price = sale_price(it)
        if (it.get("SalePrice") or 0) and not price:
            rep.problem(code, name, f"shelf price in Falcon looks wrong ({it['SalePrice']:g} JOD); imported with no price")
        if p is None:
            p = Product(name=name[:200], generic_name=clean(it.get("GenericName"))[:200],
                        strength=clean(it.get("STRENGTH"))[:50], form=clean(it.get("DISPLAYFORM"))[:50],
                        manufacturer=clean(it.get("Manufactorer"))[:150], category=cat[:100],
                        base_unit_name=unit_for(name), tax_rate_bp=tax_bp,
                        reorder_level=max(0, int(round(it.get("OrdLvl") or 0))),
                        active=code in active_codes or (it.get("AvalQ") or 0) > 0,
                        legacy_id=legacy, source=SOURCE,
                        units=[ProductUnit(name=unit_for(name), factor=1, sell_price_fils=price)])
            db.add(p)
            added += 1
        else:
            linked += 1
            if not p.legacy_id:
                p.legacy_id = legacy
            p.tax_rate_bp = tax_bp  # Falcon's tax % on the item card is the one in use at go-live
            for attr, v in (("generic_name", clean(it.get("GenericName"))), ("category", cat),
                            ("manufacturer", clean(it.get("Manufactorer")))):
                if v and not getattr(p, attr):
                    setattr(p, attr, v[:100])
        if not p.cost_price_fils:  # Falcon's "Cost Price" on the item card (last purchase cost)
            p.cost_price_fils = unit_cost(it)
            if not p.cost_price_fils:
                no_cost += 1
                if (it.get("AvalQ") or 0) > 0 or code in active_codes:
                    rep.problem(code, name, "no cost price in Falcon (last, average and first cost are all 0)")
        for c in codes:
            if c in by_barcode:
                if by_barcode[c] is not p:
                    barcode_conflicts += 1
                    rep.problem(code, name, f"code {c} is also used by '{by_barcode[c].name}'; kept on that item only")
                continue
            p.barcodes.append(Barcode(code=c))
            by_barcode[c] = p
            barcodes_added += 1
        by_legacy[legacy] = p
        prod_by_code[code] = p
    db.flush()
    rep.counts.update({"Falcon items": len(items), "Falcon items with no code (kept, found by name)": no_code,
                       "Products added": added, "Items linked to products already in the app": linked,
                       "Products marked active (stock, or sold/bought since last year)":
                           sum(1 for p in prod_by_code.values() if p.active),
                       "Sold by strip (name says 1 SACHET / 1SH)": sum(1 for p in prod_by_code.values() if p.base_unit_name == "strip"),
                       "Items with no cost price in Falcon": no_cost,
                       "Barcodes added": barcodes_added, "Barcode clashes": barcode_conflicts,
                       "Suppliers": len(sup_by_code)})

    # ------------------------------------------------------------ stock on hand
    log("Stock and expiry dates...")
    name_count = Counter(clean(it.get("ItemNameA")) for it in items.values())
    by_expiry: dict[str, list[dict]] = defaultdict(list)
    qdp_schema = Y if any((r.get("Qty") or 0) > 0 for r in dump.rows(Y, "QDP_S")) else H
    for r in dump.rows(qdp_schema, "QDP_S"):
        if (r.get("Qty") or 0) > 0:
            by_expiry[clean(r.get("ItemNameA"))].append(r)
    last_purchase_expiry: dict[str, dt.date] = {}
    for r in dump.rows(H, "TransActn_S"):
        if r.get("TransKind") == 2 and r.get("ExpDate"):
            k = idx.find(clean(r.get("ItemOCode")), clean(r.get("ItemNCode")), name=clean(r.get("ItemNameA")))
            if k and (k not in last_purchase_expiry or r["VHFDate"].date() >= last_purchase_expiry[k][0]):
                last_purchase_expiry[k] = (r["VHFDate"].date(), r["ExpDate"].date())

    # Opening stock is dated the first moment after the backup's last day (go-live on 1 Jan: 2027-01-01 00:00),
    # so it belongs to the new year and not to the year Falcon closed.
    # Never in the future: if Falcon was still used after midnight, or an invoice has a mistyped date, it is today.
    opened_at = dt.datetime.combine(min(stock_date + dt.timedelta(days=1), dt.date.today()), dt.time(0, 0))
    rep.opening_at = opened_at.isoformat(sep=" ")
    tot = Counter()
    for code, it in items.items():
        on_hand = it.get("AvalQ") or 0
        name = clean(it.get("ItemNameA"))
        cost = unit_cost(it)
        price = sale_price(it)
        tot["falcon_qty"] += on_hand if on_hand > 0 else 0
        tot["falcon_cost"] += round(on_hand * cost) if on_hand > 0 else 0
        tot["falcon_retail"] += round(on_hand * price) if on_hand > 0 else 0
        if on_hand < 0:
            rep.problem(code, name, f"Falcon shows negative stock ({on_hand:g}); imported as 0")
            continue
        if on_hand <= 0:
            continue
        qty = int(round(on_hand))
        if qty != on_hand:
            rep.problem(code, name, f"part box in Falcon ({on_hand:g}); imported as {qty}")
        if qty == 0:
            continue
        if price and cost > price:
            rep.problem(code, name, f"cost {cost / 1000:g} is above the shelf price {price / 1000:g}")
        p = prod_by_code[code]
        # Expiry split: Falcon's stock-by-expiry rows (by item name), latest expiry first, since older stock sells first.
        parts: list[tuple[dt.date | None, int, int]] = []
        rows = by_expiry.get(name, []) if name_count[name] == 1 else []
        left = qty
        for r in sorted(rows, key=lambda r: r.get("ExpDate") or dt.datetime.min, reverse=True):
            if left <= 0:
                break
            take = min(left, int(round(r["Qty"])))
            if take <= 0:
                continue
            exp = r["ExpDate"].date() if r.get("ExpDate") else None
            if exp and exp.year > 2100:
                exp = None
            c = fils(r.get("PriceCL")) if 0 < fils(r.get("PriceCL")) <= max(price, cost) * 3 else cost
            parts.append((exp, take, c))
            left -= take
        note = ""
        if left > 0:
            lp = last_purchase_expiry.get(code)
            exp = lp[1] if lp else None
            parts.append((exp, left, cost))
            note = (f"{left} of {qty} without an expiry in Falcon's stock-by-expiry list: "
                    + (f"used last purchase expiry {exp}" if exp else "no expiry known"))
            rep.problem(code, name, note)
        merged: dict[dt.date | None, list[int]] = {}
        for exp, q, c in parts:
            m = merged.setdefault(exp, [0, 0])
            m[0] += q
            m[1] += q * c
        sup = sup_by_code.get(clean(it.get("AccCode")))
        for exp, (q, value) in merged.items():
            b = Batch(product=p, batch_no="", expiry_date=exp, cost_per_base_fils=round(value / q),
                      qty_on_hand=0, supplier_id=sup.id if sup else None, received_at=opened_at)
            db.add(b)
            b.qty_on_hand = q
            db.add(StockMovement(batch=b, qty=q, kind="opening", ref_type="falcon", note=f"Falcon stock on {stock_date}",
                                 created_at=opened_at))
            tot["new_qty"] += q
            tot["new_cost"] += value
            tot["new_retail"] += q * (p.units[0].sell_price_fils if p.units else price)
            if exp and exp < stock_date:
                tot["expired_qty"] += q
        rep.stock_rows.append({
            "code": code, "name": name, "unit": p.base_unit_name, "falcon_qty": on_hand, "imported_qty": qty,
            "expiries": "; ".join(f"{e or 'none'}: {v[0]}" for e, v in sorted(merged.items(), key=lambda x: (x[0] is None, x[0] or dt.date.max))),
            "cost_jod": cost / 1000, "price_jod": price / 1000, "note": note})
    db.flush()
    rep.stock = {"Items with stock": len(rep.stock_rows),
                 "Quantity in Falcon (boxes and strips)": round(tot["falcon_qty"], 2), "Quantity imported (boxes and strips)": tot["new_qty"],
                 "Stock value at last purchase cost in Falcon (JOD)": tot["falcon_cost"] / 1000,
                 "Stock value at batch cost imported (JOD)": tot["new_cost"] / 1000,
                 "Stock value at shelf price in Falcon (JOD)": tot["falcon_retail"] / 1000,
                 "Stock value at shelf price imported (JOD)": tot["new_retail"] / 1000,
                 "Quantity already past expiry on the stock date": tot["expired_qty"]}

    # ------------------------------------------------------------ history
    if history:
        db.query(LegacyHistory).filter(LegacyHistory.source == SOURCE).delete()
        for y, sch in years.items():
            log(f"History {y}...")
            headers = {}
            falcon_tot = Counter()
            for h in dump.rows(sch, "Header_S"):
                headers[(h.get("TransKind"), clean(h.get("VHFNo")))] = h
                kind = KINDS.get(h.get("TransKind"))
                if kind:
                    falcon_tot[kind] += fils(h.get("NetTotL"))
            batch, ours, unmatched, per_doc = [], Counter(), Counter(), Counter()
            for r in dump.rows(sch, "TransActn_S"):
                kind = KINDS.get(r.get("TransKind"))
                if not kind or not r.get("VHFDate"):
                    continue
                h = headers.get((r.get("TransKind"), clean(r.get("VHFNo"))), {})
                ocode, ncode = clean(r.get("ItemOCode")), clean(r.get("ItemNCode"))
                k = idx.find(ocode, ncode, name=clean(r.get("ItemNameA")))
                p = prod_by_code.get(k) if k else None
                if p is None:
                    unmatched[kind] += 1
                sup = sup_by_code.get(clean(h.get("CAccNo") if kind.startswith("purchase") else ""))
                if kind == "purchase_return":
                    sup = sup_by_code.get(clean(h.get("DAccNo"))) or sup
                total, tax = fils(r.get("NetTL")), fils(r.get("TaxLV"))
                if r.get("TransKind") == 7:  # dispatch notes: the invoice total is the line total, not the net
                    total = fils(r.get("TotalL"))
                if kind == "purchase":  # Falcon purchase lines are before tax; the invoice adds it at the end
                    tax = round(total * (r.get("TaxFV") or 0) / 100)
                    total += tax
                ours[kind] += total
                per_doc[(r.get("TransKind"), clean(r.get("VHFNo")))] += total
                batch.append({
                    "source": SOURCE, "kind": kind, "doc_no": clean(r.get("VHFNo"))[:40],
                    "doc_date": r["VHFDate"].date(), "doc_time": r.get("TRUEDATETIME"),
                    "product_id": p.id if p else None, "item_code": (ocode or ncode)[:64],
                    "item_name": clean(r.get("ItemNameA"))[:200], "qty": float(r.get("Qty") or 0),
                    "bonus_qty": float(r.get("Bonus") or 0), "unit_price_fils": fils(r.get("PriceL")),
                    "line_total_fils": total, "tax_fils": tax,
                    "expiry_date": r["ExpDate"].date() if r.get("ExpDate") and r["ExpDate"].year < 2100 else None,
                    "supplier_id": sup.id if sup else None, "payment": clean(r.get("HCaseTxt") or h.get("HCaseTxt"))[:30],
                    "user_code": clean(r.get("UserNo"))[:20]})
                if len(batch) >= 5000:
                    db.execute(insert(LegacyHistory), batch)
                    batch = []
            if batch:
                db.execute(insert(LegacyHistory), batch)
            for (tk, no), lines_total in per_doc.items():
                h = headers.get((tk, no))
                head_total = fils(h.get("NetTotL")) if h else None
                if KINDS.get(tk) in ("sale", "purchase", "purchase_return") and head_total is not None \
                        and abs(head_total - lines_total) > 1000:
                    rep.problem(f"{y} {h.get('TransName') or KINDS[tk]} {no}", "",
                                f"invoice total in Falcon is {head_total / 1000:g} JOD but its lines add up to "
                                f"{lines_total / 1000:g} JOD")
            for kind in ("sale", "sale_return", "purchase", "purchase_return", "stock_in", "stock_out"):
                rep.history.append({"year": y, "kind": kind, "falcon_jod": falcon_tot[kind] / 1000,
                                    "imported_jod": ours[kind] / 1000, "lines_without_item": unmatched[kind]})
        db.flush()

    if history:
        from_hist = cost_from_history(db)
        if from_hist:
            rep.counts["Items given a cost from their last Falcon purchase (card cost was 0)"] = from_hist
            rep.counts["Items with no cost price in Falcon"] -= from_hist
    rep.users = [{"code": clean(u.get("AccountNo")), "name": clean(u.get("AccountName"))} for u in dump.rows(Y, "Uhead")]
    rep.counts["Falcon users (not copied; create them in the app)"] = len(rep.users)
    rep.counts["Insurance companies (not copied)"] = sum(1 for a in accounts.values() if a.get("TypeNo") == 25)
    return rep


def fill_costs(db: Session, dump: Dump, log=print) -> dict:
    """Give imported Falcon items that have no cost price the cost Falcon shows (last purchase cost).
    Only empty costs are filled; nothing else changes. Returns counts and the names still without a cost."""
    years = dump.year_schemas()
    Y = years[max(years)]
    items: dict[str, dict] = {}
    for r in dump.rows(Y, "Item_Card"):
        code = clean(r.get("ItemOCode")) or clean(r.get("ItemNCode"))
        if not code and clean(r.get("ItemNameA")):
            code = "name:" + clean(r.get("ItemNameA"))[:59]
        if code:
            items.setdefault(code, r)
    filled, still, batches = 0, [], 0
    for p in db.scalars(select(Product).where(Product.legacy_id.like(f"{SOURCE}:%"))):
        it = items.get(p.legacy_id[len(SOURCE) + 1:])
        if it is None:
            continue
        cost = unit_cost(it)
        if not p.cost_price_fils:
            if cost:
                p.cost_price_fils = cost
                filled += 1
            else:
                still.append(p.name)
        if cost:
            for b in db.scalars(select(Batch).where(Batch.product_id == p.id, Batch.cost_per_base_fils == 0)):
                b.cost_per_base_fils = cost
                batches += 1
    db.flush()
    from_hist = cost_from_history(db)
    if from_hist:
        still = [n for n in still if n not in set(db.scalars(select(Product.name).where(
            Product.cost_price_fils > 0, Product.name.in_(still))))]
    return {"filled": filled + from_hist, "batches": batches, "still_missing": still}


def cost_from_history(db: Session) -> int:
    """Products still without a cost price take the price of their latest Falcon purchase line."""
    from sqlalchemy import text
    n = db.execute(text("""
        UPDATE products SET cost_price_fils = (
          SELECT h.unit_price_fils FROM legacy_history h
          WHERE h.product_id = products.id AND h.kind = 'purchase' AND h.unit_price_fils > 0
          ORDER BY h.doc_date DESC, h.id DESC LIMIT 1)
        WHERE cost_price_fils = 0 AND EXISTS (
          SELECT 1 FROM legacy_history h WHERE h.product_id = products.id AND h.kind = 'purchase' AND h.unit_price_fils > 0)
    """)).rowcount
    return n or 0


def fill_taxes(db: Session, dump: Dump) -> dict:
    """Set each Falcon item's tax % from Falcon's item card (Item_Card.ExgPrc), except items whose tax a user
    has already changed in this app (seen in the audit log). Returns {"updated": n, "kept": n, "rates": {pct: count}}."""
    from collections import Counter
    from ..models import AuditLog
    years = dump.year_schemas()
    Y = years[max(years)]
    items: dict[str, dict] = {}
    for r in dump.rows(Y, "Item_Card"):
        code = clean(r.get("ItemOCode")) or clean(r.get("ItemNCode"))
        if not code and clean(r.get("ItemNameA")):
            code = "name:" + clean(r.get("ItemNameA"))[:59]
        if code:
            items.setdefault(code, r)
    edited = set(db.scalars(select(AuditLog.entity_id).where(AuditLog.entity == "product", AuditLog.action == "update_product",
                                                             AuditLog.detail.like("%tax_rate_bp%"))))
    updated = kept = 0
    for p in db.scalars(select(Product).where(Product.legacy_id.like(f"{SOURCE}:%"))):
        it = items.get(p.legacy_id[len(SOURCE) + 1:])
        if it is None:
            continue
        bp = tax_rate(it)
        if p.id in edited:
            kept += 1
        elif p.tax_rate_bp != bp:
            p.tax_rate_bp = bp
            updated += 1
    db.flush()
    rates = Counter(f"{bp / 100:g}%" for bp in db.scalars(select(Product.tax_rate_bp).where(Product.active.is_(True))))
    return {"updated": updated, "kept": kept, "rates": dict(sorted(rates.items(), key=lambda kv: float(kv[0][:-1])))}
