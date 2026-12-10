from datetime import date, datetime, timedelta

from conftest import login
from test_core import buy, sell

LAST = date.today().year - 1


def move_to_last_year(model_ids):
    """Shift the given (Model, id) rows, and their stock movements, to 15 June of last year."""
    from app.db import SessionLocal
    from app.models import Sale, StockMovement
    when = datetime(LAST, 6, 15, 10, 0)
    with SessionLocal() as db:
        for model, i in model_ids:
            db.get(model, i).created_at = when
            if model is Sale:
                for m in db.query(StockMovement).filter_by(ref_type="sale", ref_id=i):
                    m.created_at = when
        for m in db.query(StockMovement).filter(StockMovement.kind == "purchase"):
            m.created_at = when - timedelta(days=1)
        db.commit()


def test_year_summary_close_and_lock(client, admin, setup):
    from app.models import PurchaseInvoice, Sale
    inv = buy(client, admin, setup, "A1", date.today() + timedelta(days=400), qty=3)  # 9 strips at 300 fils
    s1 = sell(client, admin, setup, 2).json()
    move_to_last_year([(Sale, s1["id"]), (PurchaseInvoice, inv["id"])])

    summ = client.get(f"/api/years/{LAST}/summary", headers=admin).json()
    assert summ["sales_count"] == 1 and summ["total_fils"] == 1000 and summ["purchases_fils"] == 2700
    assert summ["stock_value_fils"] == 7 * 300 and len(summ["months"]) == 12
    assert summ["unclosed_days"] == [f"{LAST}-06-15"]

    r = client.post("/api/years/close", headers=admin, json={"year": LAST})
    assert r.status_code == 400 and "Close these days first" in r.text
    client.post("/api/days/close", headers=admin, json={"business_date": f"{LAST}-06-15"})
    r = client.post("/api/years/close", headers=admin, json={"year": LAST})
    assert r.status_code == 200, r.text
    assert r.json()["backup_path"].endswith(f"year-end-{LAST}.db")

    # locked: no void of last year's sale, no back-dated invoice, no reopening a day
    assert client.post(f"/api/sales/{s1['id']}/void", headers=admin).status_code == 423
    r = client.post("/api/purchases", headers=admin, json={
        "supplier_id": setup["supplier"]["id"], "invoice_date": f"{LAST}-12-30",
        "lines": [{"product_id": setup["product"]["id"], "unit_id": setup["units"]["box"], "qty": 1,
                   "unit_cost_fils": 900, "expiry_date": str(date.today() + timedelta(days=400))}]})
    assert r.status_code == 423
    assert client.post(f"/api/days/{LAST}-06-15/reopen", headers=admin).status_code == 423
    # this year still works, and stock carried over
    assert sell(client, admin, setup, 1).status_code == 200
    # figures are frozen
    assert client.get(f"/api/years/{LAST}/summary", headers=admin).json()["closed"]["status"] == "closed"

    assert client.post(f"/api/years/{LAST}/reopen", headers=admin).json()["status"] == "reopened"
    assert client.post(f"/api/days/{LAST}-06-15/reopen", headers=admin).status_code == 200


def test_cannot_close_current_or_future_year_early(client, admin):
    y = date.today().year
    if date.today() != date(y, 12, 31):
        assert client.post("/api/years/close", headers=admin, json={"year": y}).status_code == 400
    assert client.post("/api/years/close", headers=admin, json={"year": y + 1}).status_code == 400


def test_only_admin_closes_year(client, admin):
    client.post("/api/users", headers=admin, json={"username": "sara", "password": "pass123", "role": "user"})
    u = login(client, "sara", "pass123")
    assert client.post("/api/years/close", headers=u, json={"year": LAST}).status_code == 403
    assert client.get("/api/years", headers=u).status_code == 200
