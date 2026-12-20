from datetime import date, datetime, timedelta

from conftest import login
from test_core import buy, sell


def test_close_day_summary_and_cash_difference(client, admin, setup):
    buy(client, admin, setup, "A1", date.today() + timedelta(days=400), qty=3)
    sell(client, admin, setup, 2)  # cash 1000
    client.post("/api/sales", headers=admin, json={"payment_method": "card", "lines": [
        {"product_id": setup["product"]["id"], "unit_id": setup["units"]["box"], "qty": 1}]})
    preview = client.get("/api/days/summary", headers=admin).json()
    assert (preview["cash_fils"], preview["card_fils"], preview["sales_count"]) == (1000, 1400, 2)
    assert (preview["purchases_fils"], preview["purchase_count"]) == (3132, 1)  # 2700 + 16% tax
    assert preview["discount_fils"] == 0 and preview["void_fils"] == 0

    r = client.post("/api/days/close", headers=admin, json={"opening_cash_fils": 20000, "counted_cash_fils": 20900})
    assert r.status_code == 200, r.text
    c = r.json()
    assert c["expected_cash_fils"] == 21000 and c["cash_difference_fils"] == -100
    assert client.get("/api/days/status", headers=admin).json()["today_closed"] is True


def test_closed_day_blocks_sales_purchases_and_voids_until_admin_reopens(client, admin, setup):
    buy(client, admin, setup, "A1", date.today() + timedelta(days=400), qty=3)
    sale = sell(client, admin, setup, 1).json()
    client.post("/api/users", headers=admin, json={"username": "sara", "password": "pass123", "role": "user"})
    u = login(client, "sara", "pass123")
    assert client.post("/api/days/close", headers=u, json={}).status_code == 200  # any user may close
    assert client.post("/api/days/close", headers=u, json={}).status_code == 409

    assert sell(client, admin, setup, 1).status_code == 423
    assert client.post(f"/api/sales/{sale['id']}/void", headers=admin).status_code == 423
    r = client.post("/api/purchases", headers=admin, json={
        "supplier_id": setup["supplier"]["id"], "invoice_date": str(date.today()),
        "lines": [{"product_id": setup["product"]["id"], "unit_id": setup["units"]["box"], "qty": 1,
                   "unit_cost_fils": 900, "expiry_date": str(date.today() + timedelta(days=400))}]})
    assert r.status_code == 423

    today = date.today().isoformat()
    assert client.post(f"/api/days/{today}/reopen", headers=u).status_code == 403
    assert client.post(f"/api/days/{today}/reopen", headers=admin).json()["status"] == "reopened"
    assert sell(client, admin, setup, 1).status_code == 200
    # closing again records the new totals
    assert client.post("/api/days/close", headers=admin, json={}).json()["sales_count"] == 2


def test_unclosed_past_days_are_reported(client, admin, setup):
    from app.db import SessionLocal
    from app.models import Sale
    buy(client, admin, setup, "A1", date.today() + timedelta(days=400), qty=3)
    sale = sell(client, admin, setup, 1).json()
    with SessionLocal() as db:
        db.get(Sale, sale["id"]).created_at = datetime.now() - timedelta(days=2)
        db.commit()
    st = client.get("/api/days/status", headers=admin).json()
    assert st["unclosed_days"] == [str(date.today() - timedelta(days=2))]
    client.post("/api/days/close", headers=admin, json={"business_date": st["unclosed_days"][0]})
    assert client.get("/api/days/status", headers=admin).json()["unclosed_days"] == []


def test_cannot_close_future_day(client, admin):
    r = client.post("/api/days/close", headers=admin, json={"business_date": str(date.today() + timedelta(days=1))})
    assert r.status_code == 400
