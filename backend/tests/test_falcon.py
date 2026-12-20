"""Falcon import: a small hand-made exp backup in the same layout as Falcon's."""
import datetime as dt
import struct
from decimal import Decimal

from sqlalchemy import func, select

from app.falcon.dump import Dump, dec_number
from app.falcon.importer import run
from app.models import Batch, LegacyHistory, Product, StockMovement, Supplier


def enc_number(v) -> bytes:
    if v == 0:
        return b"\x80"
    d = Decimal(str(v))
    neg = d < 0
    d = abs(d)
    # base-100 digits
    exp = 0
    while d >= 100:
        d /= 100
        exp += 1
    while d < 1:
        d *= 100
        exp -= 1
    digits = []
    for _ in range(20):
        i = int(d)
        digits.append(i)
        d = (d - i) * 100
        if d == 0:
            break
    if neg:
        return bytes([62 - exp] + [101 - x for x in digits] + [102])
    return bytes([193 + exp] + [x + 1 for x in digits])


def enc_date(d: dt.datetime) -> bytes:
    return bytes([d.year // 100 + 100, d.year % 100 + 100, d.month, d.day, d.hour + 1, d.minute + 1, d.second + 1])


def table(name: str, cols: list[tuple[str, str]], rows: list[list]) -> bytes:
    """cols: (name, 'c' text | 'n' number | 'd' date)."""
    out = f'CREATE TABLE "{name}" ()\n'.encode()
    out += (f'INSERT INTO "{name}" (' + ", ".join(f'"{c}"' for c, _ in cols) + ") VALUES ("
            + ", ".join(f":{i + 1}" for i in range(len(cols))) + ")\n").encode()
    out += struct.pack("<H", len(cols))
    for _, t in cols:
        if t == "c":
            out += struct.pack("<HHHH", 1, 100, 178, 1)
        elif t == "n":
            out += struct.pack("<HH", 2, 22)
        else:
            out += struct.pack("<HH", 12, 7)
    out += b"\0\0\0\0"
    for r in rows:
        for (_, t), v in zip(cols, r):
            if v is None:
                out += b"\xfe\xff"
                continue
            raw = v.encode("cp1256") if t == "c" else enc_number(v) if t == "n" else enc_date(v)
            out += struct.pack("<H", len(raw)) + raw
        out += b"\0\0"
    return out + b"\xff\xff"


D = dt.datetime


def make_dump(path):
    s = "P2026_250"
    data = b"\x03\x00\xb2EXPORT:V11.01.00\nDBAH\nRENTIRE\n2048\n0\n72\n0\n" + b"\0" * 40
    data += b"Thu Dec 10 13:6:32 2026\0" + b"\0" * 20
    data += f"CONNECT {s}\n".encode()
    data += table("Item_Card", [("ItemOCode", "c"), ("ItemNCode", "c"), ("ItemNameA", "c"), ("SalePrice", "n"),
                                ("LLCPrice", "n"), ("AVG_Cost", "n"), ("ExgPrc", "n"), ("AvalQ", "n"), ("AccCode", "c"),
                                ("GenericName", "c"), ("OrdLvl", "n")], [
        ["6291100000011", "040010", "PANADOL 500MG 24 TAB", 1.5, 1.14, 1.14, 4, 10, "30020", "PARACETAMOL", 2],
        ["6221035404005", "021007", "COLI-URINAL GR.", 1.47, 1.0, 64.5, 16, 3, "30020", None, 0],
        ["5000000000001", "099999", "OLD ITEM", 4048846022, 2, 2, 0, -2, None, None, 0],
        [None, None, "NO CODE CREAM", 3, 1.5, 1.5, 16, 1, None, None, 0],
    ])
    data += table("ITEMSWICH", [("ItemOCode", "c"), ("ItemNCode", "c")], [["6221035404005", "6251151000461"]])
    data += table("QDP_S", [("ItemOCode", "c"), ("ItemNameA", "c"), ("ExpDate", "d"), ("PriceCL", "n"), ("Qty", "n")], [
        [None, "PANADOL 500MG 24 TAB", D(2027, 5, 1), 1.1, 6],
        [None, "PANADOL 500MG 24 TAB", D(2026, 2, 1), 1.0, 7],   # older; only 4 of it are left
        [None, "COLI-URINAL GR.", D(2028, 1, 1), 1.0, 1],
    ])
    data += table("AcctsA", [("AccCode", "c"), ("AccNameA", "c"), ("AccNameE", "c"), ("TypeNo", "n")], [
        ["30020", "مستودع الشرق", None, 23], ["00001", "CASH", None, 1], ["10013", "INS CO", None, 25]])
    data += table("Dealer", [("AccCode", "c"), ("Telephone", "c")], [["30020", "065555555"]])
    data += table("Uhead", [("AccountNo", "c"), ("AccountName", "c"), ("APass", "c")], [["01000", "ADMIN", "9999"]])
    data += table("Header_S", [("TransKind", "n"), ("VHFNo", "c"), ("VHFDate", "d"), ("NetTotL", "n"), ("CAccNo", "c"),
                               ("DAccNo", "c"), ("HCaseTxt", "c")], [
        [1, "100", D(2026, 12, 9), 3.0, "00002", "00001", "Cash"],
        [2, "7", D(2026, 12, 1), 47.04, "30020", "00003", "Credit"],
    ])
    data += table("TransActn_S", [("TransKind", "n"), ("VHFNo", "c"), ("VHFDate", "d"), ("ItemOCode", "c"),
                                  ("ItemNCode", "c"), ("ItemNameA", "c"), ("Qty", "n"), ("QtyIO", "n"), ("Bonus", "n"),
                                  ("PriceL", "n"), ("NetTL", "n"), ("TaxLV", "n"), ("ExpDate", "d"), ("HCaseTxt", "c")], [
        [1, "100", D(2026, 12, 9), "6291100000011", "6291100000011", "PANADOL 500MG 24 TAB", 2, -2, 0, 1.5, 3.0, 0.115,
         D(2027, 5, 1), "Cash"],
        [2, "7", D(2026, 12, 1), None, "6251151000461", "COLI-URINAL GR.", 48, 48, 2, 0.98, 47.04, 0, D(2029, 4, 1),
         "Credit"],
    ])
    path.write_bytes(data)
    return path


def test_number_decoding():
    for v in (0, 1, 1.5, 0.042, 123456, -3, -0.97, 64.5, 4048846022):
        assert dec_number(enc_number(v)) == v


def test_read_dump(tmp_path):
    with Dump(make_dump(tmp_path / "b.dmp")) as d:
        info = d.info()
        assert info.version == "V11.01.00" and info.encoding == "cp1256" and info.mode == "full database"
        assert d.year_schemas() == {2026: "P2026_250"}
        acc = list(d.rows("P2026_250", "AcctsA"))
        assert acc[0]["AccNameA"] == "مستودع الشرق"
        assert d.count("P2026_250", "TransActn_S") == 2


def test_import(client, tmp_path):
    from app.db import SessionLocal
    with Dump(make_dump(tmp_path / "b.dmp")) as d, SessionLocal() as db:
        rep = run(db, d, log=lambda *_: None)
        db.commit()
    with SessionLocal() as db:
        prods = {p.legacy_id: p for p in db.scalars(select(Product))}
        pan = prods["falcon:6291100000011"]
        assert pan.source == "falcon" and pan.tax_rate_bp == 400 and pan.units[0].sell_price_fils == 1500
        assert {b.code for b in pan.barcodes} == {"6291100000011", "040010"}  # short Falcon code too
        assert pan.generic_name == "PARACETAMOL" and pan.reorder_level == 2
        assert pan.cost_price_fils == 1140  # Falcon's last purchase cost, not its average cost
        assert prods["falcon:6221035404005"].cost_price_fils == 1000
        coli = prods["falcon:6221035404005"]
        assert {b.code for b in coli.barcodes} == {"6221035404005", "021007", "6251151000461"}
        assert prods["falcon:5000000000001"].units[0].sell_price_fils == 0  # barcode typed as price
        assert "falcon:name:NO CODE CREAM" in prods

        # Stock: 10 Panadol = 6 of the latest expiry + 4 of the older one; Coli 3 = 1 listed + 2 from last purchase
        def batches(p):
            return sorted((b.expiry_date, b.qty_on_hand) for b in db.scalars(select(Batch).where(Batch.product_id == p.id)))
        assert batches(pan) == [(dt.date(2026, 2, 1), 4), (dt.date(2027, 5, 1), 6)]
        assert batches(coli) == [(dt.date(2028, 1, 1), 1), (dt.date(2029, 4, 1), 2)]
        assert batches(prods["falcon:5000000000001"]) == []  # negative stock is not imported
        assert db.scalar(select(func.sum(StockMovement.qty)).where(StockMovement.kind == "opening")) == 10 + 3 + 1

        sup = db.scalar(select(Supplier))
        assert sup.name == "مستودع الشرق" and sup.phone == "065555555"
        hist = db.scalars(select(LegacyHistory).order_by(LegacyHistory.doc_date)).all()
        assert [(h.kind, h.product_id, h.line_total_fils) for h in hist] == [("purchase", coli.id, 47040), ("sale", pan.id, 3000)]
        assert hist[0].supplier_id == sup.id
    assert rep.stock["Quantity imported (boxes and strips)"] == 14
    assert any("negative" in p["problem"] for p in rep.problems)
    assert rep.users == [{"code": "01000", "name": "ADMIN"}]


def test_import_is_repeatable_and_keeps_existing_products(client, admin, tmp_path):
    """An item whose barcode is already in the app is linked to that product, not duplicated or overwritten."""
    client.post("/api/products", headers=admin, json={
        "name": "Panadol (mine)", "base_unit_name": "box", "units": [{"name": "box", "factor": 1, "sell_price_fils": 1600}],
        "barcodes": ["6291100000011"]})
    from app.db import SessionLocal
    from app.falcon.report import write_check_sheet
    with Dump(make_dump(tmp_path / "b.dmp")) as d, SessionLocal() as db:
        rep = run(db, d, log=lambda *_: None)
        db.commit()
    with SessionLocal() as db:
        p = db.scalar(select(Product).where(Product.legacy_id == "falcon:6291100000011"))
        assert p.name == "Panadol (mine)" and p.units[0].sell_price_fils == 1600
        assert db.scalar(select(func.count()).select_from(Product)) == 4
    assert write_check_sheet(rep, tmp_path / "check.xlsx").exists()


def test_strip_unit_names():
    from app.falcon.importer import unit_for
    for n in ("MINIRIN 120 MG. 1 SACHET.", "INDOMIN 25MG 10 SA 1SH.", "ALBOTHYL 1SACH", "DRAMAMINE TAB/ONE SH",
              "LUKAST 4MG   1SACHT", "GLUCOPHAGE 850 MG 1 SACHETS"):
        assert unit_for(n) == "strip", n
    for n in ("SALONPAS LS 1 SHEET", "FAWAR FRUIT 6 SACHETS", "ACCU CHECK 1 STRIP.", "PANADOL 500MG 24 TAB", "NUK 1ST CHOICE"):
        assert unit_for(n) == "box", n


def test_go_live_command(tmp_path):
    """--go-live loads the everyday database once, saves a copy first, dates stock after the backup's last
    day, and refuses to run again after sales were made."""
    import os
    import sqlite3
    import subprocess
    import sys
    dump = make_dump(tmp_path / "BACKUP_Thu.dmp")
    data = tmp_path / "data"
    env = {**os.environ, "PHARMACY_DATA_DIR": str(data), "PHARMACY_PORT": "18999"}
    env.pop("PHARMACY_DB_URL", None)
    env.pop("PHARMACY_BACKUP_DIR", None)
    cmd = [sys.executable, "-m", "app.falcon", "--go-live", "--yes", str(dump)]
    r = subprocess.run(cmd, env=env, capture_output=True, text=True, cwd=os.path.dirname(os.path.dirname(__file__)))
    assert r.returncode == 0, r.stdout + r.stderr
    db = sqlite3.connect(data / "pharmacy.db")
    assert db.execute("select count(*) from products where source='falcon'").fetchone()[0] == 4
    assert db.execute("select min(created_at) from stock_movements").fetchone()[0].startswith("2026-12-10 00:00")
    assert db.execute("select count(*) from users").fetchone()[0] == 1
    assert list((data / "backups").glob("before-falcon-go-live-*.db"))
    from datetime import date
    fresh = data / "backups" / f"pharmacy-{date.today()}.db"  # backup of the go-live data
    assert sqlite3.connect(fresh).execute("select count(*) from products where source='falcon'").fetchone()[0] == 4
    db.execute("insert into sales (user_id, customer_name, total_fils, discount_fils, tax_fils, payment_method, status, created_at)"
               " values (1, '', 100, 0, 0, 'cash', 'completed', '2027-01-01 09:00:00')")
    db.commit()
    db.close()
    r = subprocess.run(cmd, env=env, capture_output=True, text=True, cwd=os.path.dirname(os.path.dirname(__file__)))
    assert r.returncode == 2 and "already loaded" in r.stdout


def test_fill_costs_only_fills_empty(client, tmp_path):
    from app.db import SessionLocal
    from app.falcon.importer import fill_costs
    with Dump(make_dump(tmp_path / "b.dmp")) as d, SessionLocal() as db:
        run(db, d, history=False, log=lambda *_: None)
        prods = {p.legacy_id: p for p in db.scalars(select(Product))}
        prods["falcon:6291100000011"].cost_price_fils = 0
        prods["falcon:6221035404005"].cost_price_fils = 777  # typed in by hand: kept
        db.commit()
        res = fill_costs(db, d)
        db.commit()
        assert res["filled"] == 1
        assert prods["falcon:6291100000011"].cost_price_fils == 1140
        assert prods["falcon:6221035404005"].cost_price_fils == 777


def test_fill_taxes_from_falcon_keeps_user_changes(client, tmp_path):
    from app.db import SessionLocal
    from app.falcon.importer import fill_taxes
    from app.models import AuditLog
    with Dump(make_dump(tmp_path / "t.dmp")) as d, SessionLocal() as db:
        run(db, d, history=False, log=lambda *_: None)
        prods = {p.legacy_id: p for p in db.scalars(select(Product))}
        assert prods["falcon:6291100000011"].tax_rate_bp == 400 and prods["falcon:6221035404005"].tax_rate_bp == 1600
        prods["falcon:6291100000011"].tax_rate_bp = 0          # lost: filled again
        prods["falcon:6221035404005"].tax_rate_bp = 800        # changed by a user: kept
        db.add(AuditLog(action="update_product", entity="product", entity_id=prods["falcon:6221035404005"].id, detail="tax_rate_bp: 1600 -> 800"))
        db.commit()
        res = fill_taxes(db, d)
        db.commit()
        assert res["updated"] == 1 and res["kept"] == 1
        assert prods["falcon:6291100000011"].tax_rate_bp == 400 and prods["falcon:6221035404005"].tax_rate_bp == 800
        assert "4%" in res["rates"]
