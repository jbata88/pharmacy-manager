"""Return Sales, Return Purchase, IN/OUT vouchers, purchase discounts and the Falcon-style item screens."""
from datetime import date, timedelta

from conftest import login
from test_core import buy, sell


def stock(client, admin, setup):
    return client.get(f"/api/products/{setup['product']['id']}", headers=admin).json()["qty_on_hand"]


def doc(client, h, setup, kind, unit="strip", qty=1, **extra):
    line = {"product_id": setup["product"]["id"], "unit_id": setup["units"][unit], "qty": qty}
    for k in ("bonus_qty", "unit_price_fils", "expiry_date", "batch_id"):
        if k in extra:
            line[k] = extra.pop(k)
    return client.post("/api/docs", headers=h, json={"kind": kind, "lines": [line], **extra})


def test_sale_return_adds_stock_refunds_cash_and_shows_on_close_day(client, admin, setup):
    exp = date.today() + timedelta(days=300)
    buy(client, admin, setup, "A", exp, 2)  # 6 strips at 300 each
    sell(client, admin, setup, 2)  # 2 strips x 500, cash
    user = admin
    r = doc(client, user, setup, "sale_return", qty=1, payment_method="cash")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["doc_no"] == 1 and d["total_fils"] == 500 and d["lines"][0]["expiry_date"] == str(exp)
    assert stock(client, admin, setup) == 5
    s = client.get("/api/days/summary", headers=admin).json()
    assert s["return_count"] == 1 and s["returns_fils"] == 500 and s["cash_refund_fils"] == 500
    assert s["net_sales_fils"] == 500
    # profit: sold 2 strips (2x(431-300)), one came back -> one strip's profit left
    one_profit = 500 - round(500 * 1600 / 11600) - 300
    assert s["gross_profit_fils"] == one_profit
    c = client.post("/api/days/close", headers=admin, json={"opening_cash_fils": 0, "counted_cash_fils": 500}).json()
    assert c["expected_cash_fils"] == 500 and c["cash_difference_fils"] == 0 and c["returns_fils"] == 500
    assert client.get("/api/docs/next?kind=sale_return", headers=admin).json()["doc_no"] == 2


def test_sale_return_with_new_expiry_creates_batch(client, admin, setup):
    buy(client, admin, setup, "A", date.today() + timedelta(days=300), 1)
    exp2 = date.today() + timedelta(days=500)
    r = doc(client, admin, setup, "sale_return", unit="box", qty=1, payment_method="card", expiry_date=str(exp2))
    assert r.status_code == 200, r.text
    assert r.json()["total_fils"] == 1400
    batches = client.get(f"/api/stock/batches?product_id={setup['product']['id']}", headers=admin).json()
    assert {b["expiry_date"]: b["qty_on_hand"] for b in batches}[str(exp2)] == 3


def test_purchase_return_takes_named_expiry_even_if_expired(client, admin, setup):
    soon = date.today() + timedelta(days=40)
    later = date.today() + timedelta(days=400)
    buy(client, admin, setup, "A", soon, 1)
    buy(client, admin, setup, "B", later, 1)
    r = doc(client, admin, setup, "purchase_return", unit="box", qty=1, payment_method="credit",
            supplier_id=setup["supplier"]["id"], expiry_date=str(later), original_no="R-9")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["lines"][0]["expiry_date"] == str(later) and d["total_fils"] == 900  # cost of a box
    assert d["supplier_name"] == "Med Supplies"
    assert stock(client, admin, setup) == 3
    # too many
    r = doc(client, admin, setup, "purchase_return", unit="box", qty=5, payment_method="credit",
            supplier_id=setup["supplier"]["id"])
    assert r.status_code == 409
    assert stock(client, admin, setup) == 3
    # dealer is required
    assert doc(client, admin, setup, "purchase_return", qty=1, payment_method="credit").status_code == 400
    s = client.get("/api/days/summary", headers=admin).json()
    assert s["purchase_returns_fils"] == 900


def test_in_and_out_vouchers(client, admin, setup):
    exp = date.today() + timedelta(days=200)
    r = doc(client, admin, setup, "stock_in", unit="box", qty=2, bonus_qty=1, unit_price_fils=600,
            expiry_date=str(exp), party="Al Shifa Pharmacy")
    assert r.status_code == 200, r.text
    assert r.json()["total_fils"] == 1200 and stock(client, admin, setup) == 9
    b = client.get(f"/api/stock/batches?product_id={setup['product']['id']}", headers=admin).json()[0]
    assert b["cost_per_base_fils"] == round(1200 / 9)
    r = doc(client, admin, setup, "stock_out", unit="strip", qty=4, party="Branch 2")
    assert r.status_code == 200, r.text
    assert stock(client, admin, setup) == 5
    assert r.json()["doc_no"] == 1  # numbered separately from IN vouchers
    lst = client.get("/api/docs?kind=stock_in,stock_out", headers=admin).json()
    assert [x["kind"] for x in lst] == ["stock_out", "stock_in"]


def test_staff_can_enter_returns_but_closed_day_blocks(client, admin, setup):
    client.post("/api/users", headers=admin, json={"username": "doaa", "password": "secret1", "role": "user"})
    h = login(client, "doaa", "secret1")
    buy(client, admin, setup, "A", date.today() + timedelta(days=300), 1)
    assert doc(client, h, setup, "sale_return", qty=1, payment_method="cash").status_code == 200
    client.post("/api/days/close", headers=admin, json={})
    assert doc(client, h, setup, "sale_return", qty=1, payment_method="cash").status_code == 423


def test_purchase_line_and_invoice_discount(client, admin, setup):
    r = client.post("/api/purchases", headers=admin, json={
        "supplier_id": setup["supplier"]["id"], "invoice_no": "D1", "invoice_date": str(date.today()),
        "payment_method": "cash", "discount_fils": 300,
        "lines": [{"product_id": setup["product"]["id"], "unit_id": setup["units"]["box"], "qty": 2,
                   "unit_cost_fils": 900, "discount_fils": 300, "expiry_date": str(date.today() + timedelta(days=400))}]})
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["total_fils"] == 1800 - 300 - 300 and p["payment_method"] == "cash" and p["discount_fils"] == 300
    assert p["lines"][0]["line_total_fils"] == 1500 and p["lines"][0]["discount_fils"] == 300
    b = client.get(f"/api/stock/batches?product_id={setup['product']['id']}", headers=admin).json()[0]
    assert b["cost_per_base_fils"] == round(1200 / 6)


def test_sale_notes_saved(client, admin, setup):
    buy(client, admin, setup, "A", date.today() + timedelta(days=300), 1)
    r = sell(client, admin, setup, 1)
    assert r.json()["notes"] == ""
    r = client.post("/api/sales", headers=admin, json={"notes": "regular customer", "lines": [
        {"product_id": setup["product"]["id"], "unit_id": setup["units"]["strip"], "qty": 1}]})
    assert r.json()["notes"] == "regular customer"


def test_item_card_fields_price_grid_and_delete(client, admin, setup):
    p = setup["product"]
    body = {**{k: p[k] for k in ("name", "generic_name", "form", "strength", "manufacturer", "category", "base_unit_name",
                                 "tax_rate_bp", "reorder_level", "prescription_only", "active", "units", "barcodes")},
            "supplier_id": setup["supplier"]["id"], "location": "Shelf A3", "expiry_warning_days": 90,
            "classification": "Analgesic", "dosage": "1 tab x3", "precautions": "liver", "interactions": "alcohol",
            "remarks": "fast mover", "cost_price_fils": 280}
    r = client.put(f"/api/products/{p['id']}", headers=admin, json=body)
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["location"] == "Shelf A3" and got["supplier_id"] == setup["supplier"]["id"] and got["remarks"] == "fast mover"

    buy(client, admin, setup, "A", date.today() + timedelta(days=300), 1, cost=960)
    rows = client.get("/api/products/prices/list", headers=admin).json()
    assert len(rows) == 1 and rows[0]["qty_on_hand"] == 3 and rows[0]["cost_per_base_fils"] == 320
    box = next(u for u in rows[0]["units"] if u["name"] == "box")
    assert box["cost_fils"] == 960
    r = client.put("/api/products/prices/save", headers=admin, json=[{"unit_id": box["id"], "sell_price_fils": 1500}])
    assert r.json()["changed"] == 1
    assert next(u for u in client.get(f"/api/products/{p['id']}", headers=admin).json()["units"]
                if u["name"] == "box")["sell_price_fils"] == 1500

    # with stock: refused; a never-used item is really deleted
    assert client.delete(f"/api/products/{p['id']}", headers=admin).status_code == 409
    new = client.post("/api/products", headers=admin, json={"name": "Unused", "units": [
        {"name": "box", "factor": 1, "sell_price_fils": 100}]}).json()
    r = client.delete(f"/api/products/{new['id']}", headers=admin)
    assert r.json()["deleted"] is True
    assert client.get(f"/api/products/{new['id']}", headers=admin).status_code == 404
