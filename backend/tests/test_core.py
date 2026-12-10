from datetime import date, timedelta

from conftest import login


def buy(client, admin, setup, batch_no, expiry, qty, unit="box", cost=900, bonus=0, invoice_no=None):
    r = client.post("/api/purchases", headers=admin, json={
        "supplier_id": setup["supplier"]["id"], "invoice_no": invoice_no or f"INV-{batch_no}", "invoice_date": str(date.today()),
        "lines": [{"product_id": setup["product"]["id"], "unit_id": setup["units"][unit], "qty": qty,
                   "bonus_qty": bonus, "unit_cost_fils": cost, "batch_no": batch_no,
                   "expiry_date": str(expiry) if expiry else None}]})
    assert r.status_code == 200, r.text
    return r.json()


def sell(client, headers, setup, qty, unit="strip", **extra):
    return client.post("/api/sales", headers=headers, json={
        "lines": [{"product_id": setup["product"]["id"], "unit_id": setup["units"][unit], "qty": qty, **extra}]})


def test_login_and_must_change_password(client):
    h = login(client, ready=False)
    me = client.get("/api/auth/me", headers=h).json()
    assert me["must_change_password"] is True
    # nothing else works until the password is changed
    assert client.get("/api/products", headers=h).status_code == 403
    assert client.post("/api/sales", headers=h, json={"lines": [{"product_id": 1, "unit_id": 1, "qty": 1}]}).status_code == 403
    assert client.post("/api/auth/change-password", headers=h,
                       json={"current_password": "admin", "new_password": "s3cret!"}).status_code == 200
    assert client.post("/api/auth/login", json={"username": "admin", "password": "admin"}).status_code == 401
    login(client, password="s3cret!")


def test_user_role_cannot_manage_products(client, admin):
    client.post("/api/users", headers=admin, json={"username": "sara", "password": "pass123", "role": "user"})
    u = login(client, "sara", "pass123")
    r = client.post("/api/products", headers=u, json={"name": "X", "units": [{"name": "pc", "factor": 1, "sell_price_fils": 1}]})
    assert r.status_code == 403
    assert client.get("/api/users", headers=u).status_code == 403


def test_purchase_converts_units_and_bonus_lowers_cost(client, admin, setup):
    buy(client, admin, setup, "A1", date.today() + timedelta(days=400), qty=10, cost=900, bonus=2)
    batches = client.get("/api/stock/batches", headers=admin).json()
    assert batches[0]["qty_on_hand"] == 36  # (10 + 2 bonus) boxes x 3 strips
    assert batches[0]["cost_per_base_fils"] == 250  # 9000 fils / 36 strips


def test_sale_uses_earliest_expiry_first_and_splits_batches(client, admin, setup):
    today = date.today()
    buy(client, admin, setup, "LATE", today + timedelta(days=500), qty=2)   # 6 strips
    buy(client, admin, setup, "SOON", today + timedelta(days=60), qty=1)    # 3 strips
    r = sell(client, admin, setup, 4)
    assert r.status_code == 200, r.text
    lines = r.json()["lines"]
    assert [(l["batch_no"], l["base_qty"]) for l in lines] == [("SOON", 3), ("LATE", 1)]
    assert r.json()["total_fils"] == 2000
    assert sum(l["line_total_fils"] for l in lines) == 2000
    # 16% included: 2000 * 16 / 116 = 275.86 -> split per line and rounded
    assert abs(r.json()["tax_fils"] - 276) <= 1


def test_expired_stock_is_never_sold(client, admin, setup):
    p = setup["product"]["id"]
    client.post("/api/stock/opening", headers=admin, json={
        "product_id": p, "batch_no": "OLD", "expiry_date": str(date.today() - timedelta(days=1)),
        "base_qty": 10, "cost_per_base_fils": 200})
    r = sell(client, admin, setup, 1)
    assert r.status_code == 409
    exp = client.get("/api/stock/expiring", headers=admin).json()
    assert exp[0]["batch_no"] == "OLD" and exp[0]["days_to_expiry"] == -1


def test_cannot_oversell_and_nothing_is_written(client, admin, setup):
    buy(client, admin, setup, "A1", date.today() + timedelta(days=400), qty=1)
    assert sell(client, admin, setup, 4).status_code == 409
    assert client.get("/api/sales", headers=admin).json() == []
    assert client.get("/api/stock/batches", headers=admin).json()[0]["qty_on_hand"] == 3


def test_void_returns_stock_to_same_batch(client, admin, setup):
    buy(client, admin, setup, "A1", date.today() + timedelta(days=400), qty=2)
    sale = sell(client, admin, setup, 1, unit="box").json()
    assert client.get("/api/stock/batches", headers=admin).json()[0]["qty_on_hand"] == 3
    assert client.post(f"/api/sales/{sale['id']}/void", headers=admin).json()["status"] == "void"
    assert client.get("/api/stock/batches", headers=admin).json()[0]["qty_on_hand"] == 6


def test_only_admin_can_override_price(client, admin, setup):
    buy(client, admin, setup, "A1", date.today() + timedelta(days=400), qty=2)
    client.post("/api/users", headers=admin, json={"username": "sara", "password": "pass123", "role": "user"})
    u = login(client, "sara", "pass123")
    assert sell(client, u, setup, 1, unit_price_fils=100).status_code == 403
    assert sell(client, admin, setup, 1, unit_price_fils=100).status_code == 200


def test_barcode_lookup_low_stock_and_ledger_matches(client, admin, setup):
    p = client.get("/api/products/barcode/6291100000011", headers=admin).json()
    assert p["name"] == "Panadol 500mg"
    assert client.get("/api/stock/low", headers=admin).json()[0]["qty_on_hand"] == 0
    buy(client, admin, setup, "A1", date.today() + timedelta(days=400), qty=3)
    sell(client, admin, setup, 2)
    assert client.get("/api/stock/low", headers=admin).json() == []  # 7 strips is above reorder level 6
    moves = client.get(f"/api/stock/movements?product_id={p['id']}", headers=admin).json()
    assert sum(m["qty"] for m in moves) == client.get(f"/api/products/{p['id']}", headers=admin).json()["qty_on_hand"] == 7


def test_purchase_rejects_expired_and_warns_short_dated(client, admin, setup):
    r = client.post("/api/purchases", headers=admin, json={
        "supplier_id": setup["supplier"]["id"], "invoice_date": str(date.today()),
        "lines": [{"product_id": setup["product"]["id"], "unit_id": setup["units"]["box"], "qty": 1,
                   "unit_cost_fils": 900, "expiry_date": str(date.today() - timedelta(days=3))}]})
    assert r.status_code == 400
    out = buy(client, admin, setup, "S", date.today() + timedelta(days=30), qty=1)
    assert any("less than" in w for w in out["warnings"])


def test_product_unit_in_use_cannot_be_removed(client, admin, setup):
    buy(client, admin, setup, "A1", date.today() + timedelta(days=400), qty=1)
    prod = setup["product"]
    body = {k: prod[k] for k in ("name", "generic_name", "base_unit_name", "tax_rate_bp", "reorder_level")}
    body["units"] = [u for u in prod["units"] if u["name"] == "strip"]
    r = client.put(f"/api/products/{prod['id']}", headers=admin, json=body)
    assert r.status_code == 400


def test_product_shows_sellable_qty_and_nearest_unexpired_expiry(client, admin, setup):
    p = setup["product"]["id"]
    client.post("/api/stock/opening", headers=admin, json={
        "product_id": p, "batch_no": "OLD", "expiry_date": str(date.today() - timedelta(days=1)),
        "base_qty": 4, "cost_per_base_fils": 200})
    good = date.today() + timedelta(days=200)
    buy(client, admin, setup, "NEW", good, qty=1)
    out = client.get(f"/api/products/{p}", headers=admin).json()
    assert (out["qty_on_hand"], out["sellable_qty"], out["nearest_expiry"]) == (7, 3, str(good))


def test_backup_copies_database(client, admin, setup, tmp_path):
    from app.backup import backup_now
    dest = backup_now(tmp_path)["path"]
    assert dest and __import__("os").path.getsize(dest) > 0


def test_daily_summary_splits_cash_and_card(client, admin, setup):
    buy(client, admin, setup, "A1", date.today() + timedelta(days=400), qty=3)
    client.post("/api/sales", headers=admin, json={"payment_method": "cash", "lines": [
        {"product_id": setup["product"]["id"], "unit_id": setup["units"]["strip"], "qty": 1}]})
    client.post("/api/sales", headers=admin, json={"payment_method": "card", "lines": [
        {"product_id": setup["product"]["id"], "unit_id": setup["units"]["box"], "qty": 1}]})
    s = client.get("/api/sales/summary/today", headers=admin).json()
    assert s["by_payment_fils"] == {"cash": 500, "card": 1400, "credit": 0}
    assert s["total_fils"] == 1900


def test_in_stock_filter_lists_only_sellable_products(client, admin, setup):
    client.post("/api/products", headers=admin, json={"name": "Empty item", "units": [{"name": "box", "factor": 1, "sell_price_fils": 100}]})
    assert client.get("/api/products?in_stock=true", headers=admin).json() == []
    buy(client, admin, setup, "A1", date.today() + timedelta(days=400), qty=1)
    assert [p["name"] for p in client.get("/api/products?in_stock=true", headers=admin).json()] == ["Panadol 500mg"]


def test_sales_history_search_by_item(client, admin, setup):
    buy(client, admin, setup, "A1", date.today() + timedelta(days=400), qty=3)
    other = client.post("/api/products", headers=admin, json={"name": "Brufen 400mg", "generic_name": "Ibuprofen",
        "units": [{"name": "box", "factor": 1, "sell_price_fils": 2000}]}).json()
    client.post("/api/stock/opening", headers=admin, json={"product_id": other["id"], "base_qty": 5, "cost_per_base_fils": 1000,
        "expiry_date": str(date.today() + timedelta(days=300))})
    s1 = sell(client, admin, setup, 1).json()
    s2 = client.post("/api/sales", headers=admin, json={"lines": [{"product_id": other["id"], "unit_id": other["units"][0]["id"], "qty": 1}]}).json()
    ids = lambda q: [s["id"] for s in client.get(f"/api/sales?q={q}", headers=admin).json()]
    assert ids("brufen") == [s2["id"]]
    assert ids("paracet") == [s1["id"]]
    assert ids("6291100000011") == [s1["id"]]
    assert ids("") == [s2["id"], s1["id"]]
    assert client.get(f"/api/sales?q=brufen&date_from={date.today() + timedelta(days=1)}", headers=admin).json() == []
