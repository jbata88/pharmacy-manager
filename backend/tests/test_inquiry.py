"""Falcon-style inquiry screens and price-range search."""
from datetime import date, datetime, time, timedelta

from conftest import login
from test_core import buy, sell
from test_docs import doc


def test_tally_hand_over_needs_password_and_counts_own_cash(client, admin, setup):
    client.post("/api/users", headers=admin, json={"username": "doaa", "password": "secret1", "role": "user"})
    client.post("/api/users", headers=admin, json={"username": "ahmad", "password": "secret2", "role": "user"})
    doaa = login(client, "doaa", "secret1")
    buy(client, admin, setup, "A", date.today() + timedelta(days=300), 3)
    sell(client, doaa, setup, 2)  # 1000 cash
    client.post("/api/sales", headers=doaa, json={"payment_method": "card", "lines": [
        {"product_id": setup["product"]["id"], "unit_id": setup["units"]["strip"], "qty": 1}]})  # 500 card
    sell(client, admin, setup, 1)  # admin's sale is not doaa's
    r = doc(client, doaa, setup, "sale_return", qty=1, payment_method="cash")  # -500
    assert r.status_code == 200, r.text
    st = client.get("/api/inquiry/tally/status", headers=doaa).json()
    assert st["expected_cash_fils"] == 500 and st["card_fils"] == 500 and st["cash_refund_fils"] == 500
    ahmad = next(u for u in st["users"] if u["username"] == "ahmad")
    r = client.post("/api/inquiry/tally", headers=doaa, json={"counted_fils": 450, "to_user_id": ahmad["id"], "to_password": "nope"})
    assert r.status_code == 403
    r = client.post("/api/inquiry/tally", headers=doaa, json={"counted_fils": 450, "to_user_id": ahmad["id"], "to_password": "secret2"})
    assert r.status_code == 200, r.text
    assert r.json()["difference_fils"] == -50
    # a new shift starts from zero
    assert client.get("/api/inquiry/tally/status", headers=doaa).json()["expected_cash_fils"] == 0
    assert len(client.get("/api/inquiry/tally", headers=admin).json()) == 1


def test_daily_transactions_lists_every_voucher(client, admin, setup):
    buy(client, admin, setup, "A", date.today() + timedelta(days=300), 3)
    sell(client, admin, setup, 2)
    doc(client, admin, setup, "sale_return", qty=1, payment_method="cash")
    doc(client, admin, setup, "stock_out", qty=1)
    rows = client.get("/api/inquiry/transactions", headers=admin).json()
    assert [r["kind"] for r in rows] == ["purchase", "sale", "sale_return", "stock_out"]
    assert rows[1]["net_fils"] == 1000 and rows[1]["lines"][0]["qty"] == 2
    only = client.get("/api/inquiry/transactions?kind=sale_return", headers=admin).json()
    assert len(only) == 1 and only[0]["trans_name"] == "Return Sales Voucher"


def test_sales_profit_and_sales_cost(client, admin, setup):
    buy(client, admin, setup, "A", date.today() + timedelta(days=300), 2, cost=900)  # 6 strips at 300
    sell(client, admin, setup, 2)  # 1000 incl tax, cost 600
    doc(client, admin, setup, "sale_return", qty=1, payment_method="cash")  # 500 back, cost 300
    p = {r["title"]: r["amount_fils"] for r in client.get("/api/inquiry/sales-profit", headers=admin).json()["rows"]}
    assert p["Initial Stock"] == 0 and p["Purchase"] == 1800 and p["Net Sales"] == 500 and p["Sales Cost"] == 300
    assert p["Last Inventory"] == 1500
    tax = round(1000 * 1600 / 11600) - round(500 * 1600 / 11600)
    assert p["Sales Profit"] == 500 - tax - 300
    c = client.get("/api/inquiry/sales-cost", headers=admin).json()
    assert c["groups"][0]["totals"]["qty"] == 2 and c["groups"][1]["totals"]["qty"] == -1
    assert c["totals"]["profit_fils"] == p["Sales Profit"]


def test_daily_inquiry_by_user(client, admin, setup):
    buy(client, admin, setup, "A", date.today() + timedelta(days=300), 2)
    sell(client, admin, setup, 2)
    d = {r["title"]: r["amount"] for r in client.get("/api/inquiry/daily?user_id=1", headers=admin).json()["rows"]}
    assert d["Sales invoices"] == 1 and d["Cash sales"] == 1000


def test_suggested_order_and_item_inquiry(client, admin, setup):
    buy(client, admin, setup, "A", date.today() + timedelta(days=300), 2)  # 2 boxes = 6 strips
    sell(client, admin, setup, 1, unit="box")
    r = client.get(f"/api/inquiry/suggested-order?supplier_id={setup['supplier']['id']}&date_from={date.today()}&months=2",
                   headers=admin).json()
    row = r["rows"][0]
    assert row["available"] == 1 and row["sold"] == 1 and row["soq"] >= 1
    other = client.post("/api/products", headers=admin, json={"name": "Adol 500", "generic_name": "paracetamol",
                        "units": [{"name": "box", "factor": 1, "sell_price_fils": 900}]}).json()
    it = client.get(f"/api/inquiry/item/{setup['product']['id']}", headers=admin).json()
    assert dict(it["details"])["OnHand"] == "1 box"
    assert it["quantities"][0]["qty"] == 1 and it["alternatives"][0]["item_name"] == "Adol 500"
    it = client.get(f"/api/inquiry/item/{setup['product']['id']}?only_with_qty=true", headers=admin).json()
    assert it["alternatives"] == []
    assert other["id"]


def test_price_range_search(client, admin, setup):
    client.post("/api/products", headers=admin, json={"name": "Cheap", "units": [{"name": "box", "factor": 1, "sell_price_fils": 200}]})
    names = lambda r: sorted(p["name"] for p in r.json())  # noqa: E731
    assert names(client.get("/api/products?min_price_fils=1000&max_price_fils=2000", headers=admin)) == ["Panadol 500mg"]
    assert names(client.get("/api/products?max_price_fils=300", headers=admin)) == ["Cheap"]
    assert names(client.get("/api/products?min_price_fils=450&max_price_fils=550", headers=admin)) == ["Panadol 500mg"]  # strip 500


def test_short_item_code_lookup(client, admin, setup):
    unit = lambda: [{"name": "box", "factor": 1, "sell_price_fils": 1000}]  # noqa: E731
    client.post("/api/products", headers=admin, json={"name": "Voltfast", "units": unit(), "barcodes": ["V", "8000000000017"]})
    client.post("/api/products", headers=admin, json={"name": "Vitamin small", "units": unit(), "barcodes": ["v"]})
    client.post("/api/products", headers=admin, json={"name": "Aspirin", "units": unit(), "barcodes": ["AS"]})
    names = lambda code: [p["name"] for p in client.get(f"/api/products/code/{code}", headers=admin).json()]  # noqa: E731
    assert names("V") == ["Voltfast"]            # exact code wins
    assert names("v") == ["Vitamin small"]
    assert names("as") == ["Aspirin"]            # capitals do not matter when there is no exact match
    assert names("6291100000011") == ["Panadol 500mg"]
    assert names("ZZ") == []
    assert client.get("/api/products/barcode/as", headers=admin).json()["name"] == "Aspirin"


def test_qr_code_and_barcode_both_find_the_item(client, admin, setup):
    from urllib.parse import quote
    from app.gs1 import parse
    unit = [{"name": "box", "factor": 1, "sell_price_fils": 1000}]
    qr = "0108000000000017172805311" + "0B77\x1d21SN0001"  # GTIN of 8000000000017, expiry 31/05/2028, batch B77
    p = client.post("/api/products", headers=admin, json={"name": "Voltfast", "units": unit, "barcodes": ["V", "8000000000017"],
                                                          "qr_codes": [qr]}).json()
    assert p["barcodes"] == ["8000000000017", "V"] and p["qr_codes"] == [qr]
    names = lambda code: [x["name"] for x in client.get(f"/api/products/code/{quote(code, safe='')}", headers=admin).json()]  # noqa: E731
    assert names(qr) == ["Voltfast"]                        # the saved QR
    other_pack = "]d2010800000000001717290228" + "10C12\x1d21SN0002"   # another pack: other expiry, batch and serial
    assert names(other_pack) == ["Voltfast"]                # found by the GTIN inside
    assert names("8000000000017") == ["Voltfast"] and names("V") == ["Voltfast"]
    # Panadol only has its normal barcode; its pack QR still finds it
    assert names("0106291100000011172812311" + "0X") == ["Panadol 500mg"]
    assert parse(other_pack)["expiry"].isoformat() == "2029-02-28" and parse(other_pack)["batch"] == "C12"
    # a QR with slashes (a web address) can be saved and scanned too
    url = "https://example.com/p/123"
    p = client.put(f"/api/products/{p['id']}", headers=admin, json={**{k: p[k] for k in ("name", "units")}, "barcodes": p["barcodes"], "qr_codes": [url]}).json()
    assert p["qr_codes"] == [url] and names(url) == ["Voltfast"]
    # changing the item without sending QR codes keeps them
    p = client.put(f"/api/products/{p['id']}", headers=admin, json={**{k: p[k] for k in ("name", "units")}, "barcodes": p["barcodes"]}).json()
    assert p["qr_codes"] == [url]
    # another item cannot take the same QR
    r = client.post("/api/products", headers=admin, json={"name": "X", "units": unit, "qr_codes": [url]})
    assert r.status_code == 409


def test_split_boxes_into_strips(client, admin, setup):
    p = client.post("/api/products", headers=admin, json={"name": "Voltfast", "units": [{"name": "box", "factor": 1, "sell_price_fils": 3000}],
                                                          "barcodes": ["V"], "reorder_level": 2, "cost_price_fils": 2000}).json()
    box = p["units"][0]["id"]
    r = client.post("/api/purchases", headers=admin, json={"supplier_id": setup["supplier"]["id"], "invoice_no": "S1", "invoice_date": str(date.today()),
        "lines": [{"product_id": p["id"], "unit_id": box, "qty": 5, "unit_cost_fils": 2000, "expiry_date": str(date.today() + timedelta(days=400))}]})
    assert r.status_code == 200, r.text
    assert client.post("/api/sales", headers=admin, json={"lines": [{"product_id": p["id"], "unit_id": box, "qty": 1}]}).status_code == 200
    assert client.post(f"/api/products/{p['id']}/split", headers=admin, json={"boxes": 9, "strips_per_box": 3}).status_code == 409  # only 4 boxes
    r = client.post(f"/api/products/{p['id']}/split", headers=admin, json={"boxes": 1, "strips_per_box": 3})
    assert r.status_code == 200, r.text
    out = r.json()["product"]
    assert out["base_unit_name"] == "strip" and out["qty_on_hand"] == 12 and out["reorder_level"] == 6
    units = {u["name"]: u for u in out["units"]}
    assert units["box"]["factor"] == 3 and units["strip"]["sell_price_fils"] == 1000
    # sell one strip, then one box: 12 - 1 - 3 = 8 strips
    assert client.post("/api/sales", headers=admin, json={"lines": [{"product_id": p["id"], "unit_id": units["strip"]["id"], "qty": 1}]}).status_code == 200
    assert client.post("/api/sales", headers=admin, json={"lines": [{"product_id": p["id"], "unit_id": box, "qty": 1}]}).status_code == 200
    assert client.get("/api/products/code/V", headers=admin).json()[0]["qty_on_hand"] == 8
    # the first sale is now counted as 3 strips; the history still reads 1 box
    sales = client.get("/api/sales", headers=admin).json()
    first = min(sales, key=lambda s: s["id"])
    assert first["lines"][0]["base_qty"] == 3 and first["lines"][0]["unit_name"] == "box"
    # opening more boxes later changes nothing; a different pack size is refused
    assert client.post(f"/api/products/{p['id']}/split", headers=admin, json={"boxes": 1, "strips_per_box": 3}).json()["changed"] is False
    assert client.post(f"/api/products/{p['id']}/split", headers=admin, json={"boxes": 1, "strips_per_box": 4}).status_code == 400


def test_order_preparation_lists_the_suppliers_items(client, admin, setup):
    sup = setup["supplier"]["id"]
    other = client.post("/api/suppliers", headers=admin, json={"name": "Other Dealer"}).json()["id"]
    unit = [{"name": "box", "factor": 1, "sell_price_fils": 2000}]
    # dealer on the item card, never bought: still listed
    client.post("/api/products", headers=admin, json={"name": "Card Dealer Item", "units": unit, "supplier_id": sup, "cost_price_fils": 1200})
    client.post("/api/products", headers=admin, json={"name": "Other Item", "units": unit, "supplier_id": other})
    buy(client, admin, setup, "A", date.today() + timedelta(days=200), 2, cost=900)  # Panadol bought from this supplier
    sell(client, admin, setup, 1)
    rows = {r["name"]: r for r in client.get(f"/api/inquiry/order-prep?supplier_id={sup}", headers=admin).json()["rows"]}
    assert set(rows) == {"Card Dealer Item", "Panadol 500mg"}
    p = rows["Panadol 500mg"]
    assert p["unit"] == "box" and p["factor"] == 3 and p["stock"] == round(5 / 3, 2) and p["sold_30_days"] == round(1 / 3, 2)
    assert p["nearest_expiry"] == str(date.today() + timedelta(days=200)) and p["cost_fils"] == 900
    c = rows["Card Dealer Item"]
    assert c["stock"] == 0 and c["nearest_expiry"] is None and c["cost_fils"] == 1200
    assert [r["name"] for r in client.get(f"/api/inquiry/order-prep?supplier_id={other}", headers=admin).json()["rows"]] == ["Other Item"]


def test_daily_inquiry_shows_own_purchases_cash_and_credit(client, admin, setup):
    buy(client, admin, setup, "A", date.today() + timedelta(days=300), 3)  # credit, 2700
    r = client.post("/api/purchases", headers=admin, json={
        "supplier_id": setup["supplier"]["id"], "invoice_no": "C-1", "invoice_date": str(date.today()), "payment_method": "cash",
        "lines": [{"product_id": setup["product"]["id"], "unit_id": setup["units"]["box"], "qty": 2, "unit_cost_fils": 1000,
                   "batch_no": "B", "expiry_date": str(date.today() + timedelta(days=300))}]})
    assert r.status_code == 200, r.text
    sell(client, admin, setup, 2)  # 1000 cash
    st = client.get("/api/inquiry/tally/status", headers=admin).json()
    assert st["purchase_count"] == 2 and st["purchase_credit_fils"] == 3132 and st["purchase_cash_fils"] == 2320
    assert st["expected_cash_fils"] == 1000  # purchases are shown, not taken from the drawer


def test_last_inventory_leaves_bonus_out(client, admin, setup):
    buy(client, admin, setup, "A", date.today() + timedelta(days=300), 10, cost=1000, bonus=2)
    inv = lambda: {r["title"]: r["amount_fils"] for r in client.get("/api/inquiry/sales-profit", headers=admin).json()["rows"]}["Last Inventory"]
    assert inv() == 10 * 1000  # 12 on the shelf, 2 of them bonus
    assert sell(client, admin, setup, 6, unit="box").status_code == 200
    assert inv() == 4 * 1000  # 6 left - 2 bonus
    assert sell(client, admin, setup, 5, unit="box").status_code == 200
    assert inv() == 0  # never below zero


def test_dealer_numbers(client, admin, db_session=None):
    a = client.post("/api/suppliers", headers=admin, json={"name": "Falcon dealer", "code": "30020"}).json()
    b = client.post("/api/suppliers", headers=admin, json={"name": "New dealer"}).json()
    assert a["code"] == "30020" and b["code"] == "30021"
    assert client.post("/api/suppliers", headers=admin, json={"name": "Clash", "code": "030020"}).status_code == 409
    r = client.put(f"/api/suppliers/{b['id']}", headers=admin, json={"name": "New dealer", "phone": "1"}).json()
    assert r["code"] == "30021"  # empty code keeps the number


def test_falcon_history_in_transactions_and_item_inquiry(client, admin, setup):
    from app.db import SessionLocal
    from app.models import LegacyHistory
    d = date.today() - timedelta(days=3)
    with SessionLocal() as db:
        for i in range(2):
            db.add(LegacyHistory(kind="purchase", doc_no="555", doc_date=d, product_id=setup["product"]["id"], item_code="X",
                                 item_name="ITEM", qty=2, unit_price_fils=1000, line_total_fils=2000, supplier_id=setup["supplier"]["id"]))
        db.add(LegacyHistory(kind="sale", doc_no="77", doc_date=d, product_id=setup["product"]["id"], qty=1, unit_price_fils=1500, line_total_fils=1500))
        db.commit()
    rows = client.get(f"/api/inquiry/transactions?date_from={d}&date_to={date.today()}", headers=admin).json()
    f = [r for r in rows if r.get("falcon")]
    assert len(f) == 2
    pur = next(r for r in f if r["kind"] == "purchase")
    assert pur["trans_name"] == "Falcon Purchase Voucher" and pur["net_fils"] == 4000 and len(pur["lines"]) == 2
    assert client.get(f"/api/inquiry/transactions?kind=sale&date_from={d}&date_to={date.today()}", headers=admin).json()[0]["no"] == "77"
    ii = client.get(f"/api/inquiry/item/{setup['product']['id']}", headers=admin).json()
    assert ii["falcon_count"] == 3 and len(ii["falcon_history"]) == 3


def test_reports_include_falcon_sales(client, admin, setup):
    from app.db import SessionLocal
    from app.models import LegacyHistory
    d = date.today() - timedelta(days=2)
    with SessionLocal() as db:
        db.add(LegacyHistory(kind="sale", doc_no="9", doc_date=d, doc_time=datetime.combine(d, time(10, 30)), product_id=setup["product"]["id"],
                             qty=2, unit_price_fils=1500, line_total_fils=3000, payment="Cash", user_code="7"))
        db.add(LegacyHistory(kind="sale_return", doc_no="3", doc_date=d, product_id=setup["product"]["id"], qty=1, line_total_fils=1500))
        db.commit()
    stock_before = client.get("/api/reports/valuation", headers=admin).json()
    top = client.get("/api/reports/top_sellers", headers=admin).json()["tables"][0]["rows"]
    assert top and top[0]["falcon_sales"] == 1500 and top[0]["total_sales"] == 1500
    z = client.get(f"/api/reports/z_report?date_from={d}&date_to={d}", headers=admin).json()
    fz = next(t for t in z["tables"] if t["title"].startswith("Falcon"))
    assert fz["totals"]["total"] == 1500
    bt = client.get("/api/reports/sales_by_time", headers=admin).json()["tables"]
    assert bt[0]["totals"]["falcon_total"] == 3000 and bt[1]["totals"]["falcon_sales"] == 1
    bc = client.get("/api/reports/by_cashier", headers=admin).json()["tables"][0]["rows"]
    assert any(r["cashier"] == "Falcon user 7" and r["total"] == 3000 for r in bc)
    assert client.get("/api/reports/valuation", headers=admin).json() == stock_before



def test_falcon_profit_estimated_from_last_falcon_purchase(client, admin, setup):
    from app.db import SessionLocal
    from app.models import LegacyHistory
    d = date.today() - timedelta(days=2)
    pid = setup["product"]["id"]
    with SessionLocal() as db:
        # bought 10 + 2 bonus for 12.000 (+ 0.0 tax) before the sale -> 1.000 per box
        db.add(LegacyHistory(kind="purchase", doc_no="P1", doc_date=d - timedelta(days=10), product_id=pid, qty=10, bonus_qty=2,
                             unit_price_fils=1200, line_total_fils=12000, tax_fils=0))
        db.add(LegacyHistory(kind="sale", doc_no="9", doc_date=d, product_id=pid, qty=2, line_total_fils=3000, tax_fils=0))
        db.add(LegacyHistory(kind="sale", doc_no="10", doc_date=d, product_id=None, item_name="UNKNOWN", qty=1, line_total_fils=500))
        db.commit()
    m = client.get("/api/reports/margin", headers=admin).json()
    items = m["tables"][2]["rows"]
    it = next(r for r in items if r["falcon_profit"])
    assert it["cost"] == 2000 and it["profit"] == 1000 and it["falcon_profit"] == 1000
    assert "1 lines had no cost" in m["notes"][0]
    top = client.get("/api/reports/top_sellers", headers=admin).json()["tables"][1]["rows"]
    assert top[0]["falcon_profit"] == 1000
