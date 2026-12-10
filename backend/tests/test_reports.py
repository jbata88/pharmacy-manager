from datetime import date, timedelta

from conftest import login
from test_core import buy, sell


def batches(client, admin, setup):
    return client.get(f"/api/stock/batches?product_id={setup['product']['id']}", headers=admin).json()


def test_write_off_reduces_stock_and_is_logged(client, admin, setup):
    buy(client, admin, setup, "W1", date.today() + timedelta(days=20), qty=2)  # 6 strips @300
    b = batches(client, admin, setup)[0]
    client.post("/api/users", headers=admin, json={"username": "sara", "password": "pass123", "role": "user"})
    u = login(client, "sara", "pass123")
    body = {"batch_id": b["id"], "base_qty": 2, "reason": "damaged", "note": "dropped"}
    assert client.post("/api/stock/write-off", headers=u, json=body).status_code == 403
    assert client.post("/api/stock/write-off", headers=admin, json={**body, "base_qty": 99}).status_code == 400
    r = client.post("/api/stock/write-off", headers=admin, json=body)
    assert r.status_code == 200, r.text
    assert r.json()["qty_on_hand"] == 4

    rep = client.get("/api/reports/write_offs", headers=admin).json()
    rows = rep["tables"][-1]["rows"]
    assert len(rows) == 1 and rows[0]["qty"] == 2 and rows[0]["value_lost"] == 600
    assert "damaged" in str(rep["tables"][0]["rows"])


def test_all_reports_run(client, admin, setup):
    buy(client, admin, setup, "R1", date.today() + timedelta(days=20), qty=2)
    buy(client, admin, setup, "R2", date.today() + timedelta(days=400), qty=2, cost=840)
    sell(client, admin, setup, 2)
    client.post("/api/sales", headers=admin, json={"payment_method": "card", "lines": [
        {"product_id": setup["product"]["id"], "unit_id": setup["units"]["box"], "qty": 1}]})
    listing = client.get("/api/reports", headers=admin).json()
    assert len(listing) >= 13
    for key in [r["key"] if isinstance(r, dict) else r for r in listing]:
        params = {"batch_trace": "?batch=R1", "supplier_compare": "?product=Panadol"}.get(key, "")
        r = client.get(f"/api/reports/{key}{params}", headers=admin)
        assert r.status_code == 200, (key, r.text)
        assert r.json()["tables"], key


def test_report_numbers(client, admin, setup):
    buy(client, admin, setup, "N1", date.today() + timedelta(days=20), qty=2)   # 6 strips, cost 300 each
    sell(client, admin, setup, 2)                                                # cash 1000
    client.post("/api/sales", headers=admin, json={"payment_method": "card", "lines": [
        {"product_id": setup["product"]["id"], "unit_id": setup["units"]["box"], "qty": 1}]})  # card 1400

    z = client.get("/api/reports/z_report", headers=admin).json()
    pay = {r["method"]: r["total"] for r in z["tables"][0]["rows"]}
    assert pay["Cash"] == 1000 and pay["Credit card"] == 1400

    ne = client.get("/api/reports/near_expiry?days=30", headers=admin).json()
    rows = ne["tables"][-1]["rows"]
    assert sum(r["qty"] for r in rows) == 1  # 6 bought - 5 sold

    m = client.get("/api/reports/margin", headers=admin).json()
    tot = m["tables"][-1]["totals"]
    assert tot["cost"] == 1500  # 5 strips x 300

    ps = client.get("/api/reports/purchase_history", headers=admin).json()
    assert len(ps["tables"][0]["rows"]) == 1
