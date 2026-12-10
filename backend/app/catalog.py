"""Import a drug catalog (e.g. the JFDA price list, or a product list exported from Falcon) into products.

Rules:
- Rows become products with no stock. Nothing is ever deleted.
- A row that matches an existing product (same barcode, or same trade name + strength + form + pack) is never
  overwritten. Only its empty fields are filled (scientific name, strength, form, manufacturer, a missing barcode,
  a zero price). Prices of existing products change only when update_prices is asked for.
- Column headers are recognised in English or Arabic; the caller can override the guessed mapping.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .models import Barcode, Product, ProductUnit

FIELDS = ["name", "generic_name", "strength", "form", "pack", "manufacturer", "agent", "price", "barcode",
          "reg_no", "prescription", "category"]

FIELD_LABELS = {
    "name": "Trade name", "generic_name": "Scientific name", "strength": "Strength", "form": "Dosage form",
    "pack": "Pack size", "manufacturer": "Manufacturer", "agent": "Agent / drug store", "price": "Public price (JOD)",
    "barcode": "Barcode", "reg_no": "Registration no.", "prescription": "Prescription only", "category": "Category",
}

# Lower-case header fragments; the first field whose synonym appears in the header wins (order matters).
SYNONYMS: list[tuple[str, list[str]]] = [
    ("barcode", ["barcode", "bar code", "gtin", "ean", "الباركود", "باركود"]),
    ("reg_no", ["registration no", "registration number", "reg no", "reg. no", "reg_no", "رقم التسجيل"]),
    ("cost", ["pharmacy price", "pharmacist price", "price to pharmacy", "cost", "سعر الصيدلي", "سعر الصيدلية"]),
    ("price", ["public price", "price to public", "retail price", "consumer price", "selling price", "sell price",
               "pharmacy selling", "سعر الجمهور", "سعر البيع للجمهور", "سعر المستهلك", "السعر للجمهور", "price"]),
    ("generic_name", ["scientific name", "generic name", "generic", "active ingredient", "ingredient", "inn",
                      "composition", "المادة الفعالة", "الاسم العلمي", "المواد الفعالة"]),
    ("strength", ["strength", "concentration", "dose", "التركيز", "القوة"]),
    ("form", ["dosage form", "pharmaceutical form", "form", "الشكل الصيدلاني", "الشكل"]),
    ("pack", ["pack size", "package size", "pack", "package", "packing", "حجم العبوة", "العبوة", "التعبئة"]),
    ("manufacturer", ["manufacturer", "producer", "company", "mah", "الشركة المصنعة", "المصنع", "الشركة"]),
    ("agent", ["agent", "drug store", "drugstore", "distributor", "importer", "الوكيل", "المستودع"]),
    ("prescription", ["prescription", "otc", "legal status", "وصفة"]),
    ("category", ["category", "class", "atc", "الفئة", "التصنيف"]),
    ("name", ["trade name", "brand name", "product name", "drug name", "item name", "name", "description",
              "الاسم التجاري", "اسم الدواء", "اسم المستحضر", "الاسم", "item"]),
]


def _guess(header: str) -> tuple[str, int] | None:
    """(field, rank): rank is the position of the matching synonym, lower = more specific."""
    h = re.sub(r"\s+", " ", str(header or "").strip().lower())
    if not h:
        return None
    for fld, words in SYNONYMS:
        for rank, w in enumerate(words):
            if w in h:
                return fld, rank
    return None


def guess_field(header: str) -> str | None:
    g = _guess(header)
    return g[0] if g else None


def guess_mapping(headers: list[str]) -> dict[str, int]:
    """field -> column index. When several columns fit a field, the most specific header wins, then the leftmost."""
    best: dict[str, tuple[int, int]] = {}
    for i, h in enumerate(headers):
        g = _guess(h)
        if g and g[0] in FIELDS and (g[0] not in best or g[1] < best[g[0]][0]):
            best[g[0]] = (g[1], i)
    return {f: i for f, (_, i) in best.items()}


# ---------------------------------------------------------------- reading files

def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        # Excel stores barcodes and whole prices as floats: 6291100000011.0 -> "6291100000011"
        return str(int(v)) if v.is_integer() else repr(v)
    return str(v).strip()


def read_rows(filename: str, data: bytes) -> list[list[str]]:
    name = filename.lower()
    if name.endswith(".xlsx") or name.endswith(".xlsm") or data[:2] == b"PK":
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        rows: list[list[str]] = []
        for ws in wb.worksheets:  # all sheets; header detection runs per file, sheets usually share columns
            rows.extend([_cell(c) for c in r] for r in ws.iter_rows(values_only=True))
        return rows
    if name.endswith(".xls") or data[:4] == b"\xd0\xcf\x11\xe0":
        import xlrd
        book = xlrd.open_workbook(file_contents=data)
        rows = []
        for sh in book.sheets():
            rows.extend([_cell(c) for c in sh.row_values(r)] for r in range(sh.nrows))
        return rows
    for enc in ("utf-8-sig", "cp1256", "latin-1"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    dialect = csv.Sniffer().sniff(text[:5000], delimiters=",;\t|") if text.strip() else csv.excel
    return [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), dialect)]


def find_header(rows: list[list[str]]) -> int:
    """Index of the header row: the first of the top 30 rows that names a trade name and at least one other field."""
    best, best_score = 0, -1
    for i, r in enumerate(rows[:30]):
        m = guess_mapping(r)
        score = len(m) + (2 if "name" in m else 0)
        if score > best_score:
            best, best_score = i, score
    return best


# ---------------------------------------------------------------- parsing rows

def norm(s: str) -> str:
    return re.sub(r"[^0-9a-z؀-ۿ]+", " ", (s or "").lower()).strip()


def parse_price_fils(s: str) -> int:
    t = re.sub(r"[^0-9.,]", "", s or "").replace(",", ".")
    if t.count(".") > 1:  # "1.250.000"-style junk
        return 0
    try:
        return max(0, int((Decimal(t) * 1000).quantize(Decimal(1)))) if t else 0
    except InvalidOperation:
        return 0


def clean_barcode(s: str) -> str:
    d = re.sub(r"\D", "", s or "")
    return d if 8 <= len(d) <= 14 else ""


@dataclass
class Item:
    row: int
    name: str
    generic_name: str = ""
    strength: str = ""
    form: str = ""
    pack: str = ""
    manufacturer: str = ""
    category: str = ""
    price_fils: int = 0
    barcodes: list[str] = field(default_factory=list)
    reg_no: str = ""
    prescription: bool = False

    @property
    def key(self) -> tuple[str, str, str, str]:
        return norm(self.name), norm(self.strength), norm(self.form), norm(self.pack)

    @property
    def display_name(self) -> str:
        return self.name


def to_items(rows: list[list[str]], header_row: int, mapping: dict[str, int]) -> list[Item]:
    def get(r: list[str], f: str) -> str:
        i = mapping.get(f)
        return r[i].strip() if i is not None and i < len(r) and r[i] is not None else ""

    items: list[Item] = []
    for n, r in enumerate(rows[header_row + 1:], start=header_row + 2):
        name = re.sub(r"\s+", " ", get(r, "name"))
        if not name or guess_field(name) == "name" and norm(name) in ("trade name", "name", "الاسم التجاري"):
            continue  # blank row or a repeated header (e.g. on the next sheet)
        rx = norm(get(r, "prescription"))
        manufacturer = get(r, "manufacturer") or get(r, "agent")
        items.append(Item(
            row=n, name=name[:200], generic_name=get(r, "generic_name")[:200], strength=get(r, "strength")[:50],
            form=get(r, "form")[:50], pack=get(r, "pack")[:50], manufacturer=manufacturer[:150],
            category=get(r, "category")[:100], price_fils=parse_price_fils(get(r, "price")),
            barcodes=[b for b in (clean_barcode(x) for x in re.split(r"[,;/\s]+", get(r, "barcode"))) if b],
            reg_no=get(r, "reg_no")[:80],
            prescription=rx in ("yes", "y", "1", "true", "rx", "prescription", "pom", "نعم") or "prescription only" in rx,
        ))
    # The same trade name, strength and form in several pack sizes: put the pack size in the name so they can be told apart.
    by_name: dict[tuple, set] = {}
    for it in items:
        by_name.setdefault(it.key[:3], set()).add(it.key[3])
    for it in items:
        if it.pack and len(by_name[it.key[:3]]) > 1:
            it.name = f"{it.name} ({it.pack})"[:200]
    return items


# ---------------------------------------------------------------- merging

@dataclass
class Result:
    rows: int = 0
    added: int = 0
    matched: int = 0
    filled: int = 0
    prices_updated: int = 0
    duplicates_in_file: int = 0
    no_price: int = 0
    barcode_conflicts: int = 0
    samples: dict[str, list[dict]] = field(default_factory=lambda: {"added": [], "matched": [], "skipped": []})

    def sample(self, kind: str, item: Item, note: str = "") -> None:
        if len(self.samples[kind]) < 15:
            self.samples[kind].append({"row": item.row, "name": item.name, "generic_name": item.generic_name,
                                       "strength": item.strength, "form": item.form, "pack": item.pack,
                                       "price_fils": item.price_fils, "barcodes": item.barcodes, "note": note})


def _product_key(p: Product) -> tuple[str, str, str]:
    return norm(p.name), norm(p.strength), norm(p.form)


def merge(db: Session, items: list[Item], *, source: str, tax_rate_bp: int = 0, unit_name: str = "box",
          fill_blanks: bool = True, update_prices: bool = False, skip_without_price: bool = False) -> Result:
    """Add or match items. Caller commits (or rolls back for a preview)."""
    res = Result(rows=len(items))
    products = db.scalars(select(Product).options(selectinload(Product.units), selectinload(Product.barcodes))).all()
    by_barcode = {b.code: p for p in products for b in p.barcodes}
    by_key: dict[tuple, Product] = {}
    by_name: dict[str, list[Product]] = {}
    for p in products:
        by_key.setdefault(_product_key(p), p)
        by_name.setdefault(norm(p.name), []).append(p)
    seen: set[tuple] = set()

    for it in items:
        k = (norm(it.name), norm(it.strength), norm(it.form))
        if k in seen:
            res.duplicates_in_file += 1
            res.sample("skipped", it, "same item appears earlier in the file")
            continue
        seen.add(k)

        p = next((by_barcode[b] for b in it.barcodes if b in by_barcode), None) or by_key.get(k)
        if p is None and not it.strength and not it.form:
            same = by_name.get(k[0], [])
            p = same[0] if len(same) == 1 else None
        if p is not None:
            res.matched += 1
            changed = []
            if fill_blanks:
                for attr in ("generic_name", "strength", "form", "manufacturer", "category"):
                    v = getattr(it, attr)
                    if v and not getattr(p, attr):
                        setattr(p, attr, v)
                        changed.append(attr)
                for b in it.barcodes:
                    if b not in by_barcode:
                        p.barcodes.append(Barcode(code=b))
                        by_barcode[b] = p
                        changed.append("barcode")
                    elif by_barcode[b] is not p:
                        res.barcode_conflicts += 1
            top = max(p.units, key=lambda u: u.factor, default=None)
            if top is not None and it.price_fils:
                if top.sell_price_fils == 0 and fill_blanks:
                    top.sell_price_fils = it.price_fils
                    changed.append("price")
                elif update_prices and top.sell_price_fils != it.price_fils:
                    top.sell_price_fils = it.price_fils
                    res.prices_updated += 1
            if changed:
                res.filled += 1
            res.sample("matched", it, f"matches '{p.name}'" + (f"; filled {', '.join(sorted(set(changed)))}" if changed else ""))
            continue

        if not it.price_fils:
            res.no_price += 1
            if skip_without_price:
                res.sample("skipped", it, "no price")
                continue
        codes = []
        for b in dict.fromkeys(it.barcodes):
            if b in by_barcode:
                res.barcode_conflicts += 1
            else:
                codes.append(b)
        p = Product(name=it.name, generic_name=it.generic_name, strength=it.strength, form=it.form,
                    manufacturer=it.manufacturer, category=it.category, base_unit_name=unit_name,
                    tax_rate_bp=tax_rate_bp, prescription_only=it.prescription, active=True, source=source,
                    legacy_id=f"{source}:{it.reg_no}" if it.reg_no else None,
                    units=[ProductUnit(name=unit_name, factor=1, sell_price_fils=it.price_fils)],
                    barcodes=[Barcode(code=b) for b in codes])
        db.add(p)
        for b in codes:
            by_barcode[b] = p
        by_key[k] = p
        by_name.setdefault(k[0], []).append(p)
        res.added += 1
        res.sample("added", it)
    db.flush()
    return res
