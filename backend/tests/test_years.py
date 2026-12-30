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
    assert summ["sales_count"] == 1 and summ["total_fils"] == 1000 and summ["purchases_fils"] == 3132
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


class FakeDate(date):
    now = date(2026, 12, 30)

    @classmethod
    def today(cls):
        return date(cls.now.year, cls.now.month, cls.now.day)


def freeze(monkeypatch, day):
    """Make the app believe today is `day` (sales are moved to it by hand in the test)."""
    import app.days
    import app.routers.days
    import app.routers.years
    import app.years
    FakeDate.now = day
    for mod in (app.days, app.years, app.routers.days, app.routers.years):
        monkeypatch.setattr(mod, "date", FakeDate)


def stamp(model, i, when):
    from app.db import SessionLocal
    from app.models import StockMovement
    with SessionLocal() as db:
        db.get(model, i).created_at = when
        for m in db.query(StockMovement).filter_by(ref_id=i, ref_type="sale"):
            m.created_at = when
        db.commit()


def test_close_year_early_then_finish_after_31_december(client, admin, setup, monkeypatch):
    from pathlib import Path

    from app.models import Sale
    far = date.today() + timedelta(days=900)
    buy(client, admin, setup, "A1", far, qty=5)
    y = {"year": 2026}

    freeze(monkeypatch, date(2026, 12, 30))
    s1 = sell(client, admin, setup, 2).json()
    stamp(Sale, s1["id"], datetime(2026, 12, 30, 11))
    # not by accident, and only once today is closed
    assert client.post("/api/years/close", headers=admin, json=y).status_code == 400
    r = client.post("/api/years/close", headers=admin, json={**y, "early": True})
    assert r.status_code == 400 and "close today first" in r.text
    assert client.post("/api/days/close", headers=admin, json={}).status_code == 200
    r = client.post("/api/years/close", headers=admin, json={**y, "early": True})
    assert r.status_code == 200, r.text
    first = r.json()
    assert first["early"] and first["closed_through"] == "2026-12-30" and first["summary"]["total_fils"] == 1000
    assert first["backup_path"].endswith("year-end-2026-early-2026-12-30.db")
    assert client.post("/api/years/close", headers=admin, json={**y, "early": True}).status_code == 409
    # up to 30 December is locked
    assert client.post(f"/api/sales/{s1['id']}/void", headers=admin).status_code == 423
    assert client.post("/api/days/2026-12-30/reopen", headers=admin).status_code == 423

    # 31 December works as usual: selling, purchase invoices dated that day, Close day
    freeze(monkeypatch, date(2026, 12, 31))
    s2 = sell(client, admin, setup, 1)
    assert s2.status_code == 200, s2.text
    stamp(Sale, s2.json()["id"], datetime(2026, 12, 31, 11))

    def invoice(d, no):
        return client.post("/api/purchases", headers=admin, json={
            "supplier_id": setup["supplier"]["id"], "invoice_no": no, "invoice_date": d,
            "lines": [{"product_id": setup["product"]["id"], "unit_id": setup["units"]["box"], "qty": 1,
                       "unit_cost_fils": 900, "expiry_date": str(far)}]}).status_code
    assert invoice("2026-12-31", "E1") == 200 and invoice("2026-12-30", "E2") == 423

    # 1 January: selling works, and closing 2026 again takes in 31 December
    freeze(monkeypatch, date(2027, 1, 1))
    assert sell(client, admin, setup, 1).status_code == 200
    summ = client.get("/api/years/2026/summary", headers=admin).json()
    assert summ["total_fils"] == 1000 and "2026-12-31" in summ["unclosed_days"]
    assert client.post("/api/years/close", headers=admin, json=y).status_code == 400
    assert client.post("/api/days/close", headers=admin, json={"business_date": "2026-12-31"}).status_code == 200
    for d in client.get("/api/years/2026/summary", headers=admin).json()["unclosed_days"]:
        client.post("/api/days/close", headers=admin, json={"business_date": d})
    r = client.post("/api/years/close", headers=admin, json=y)
    assert r.status_code == 200, r.text
    done = r.json()
    assert not done["early"] and done["closed_through"] == "2026-12-31" and done["summary"]["total_fils"] >= 1500
    assert Path(first["backup_path"]).exists() and done["backup_path"].endswith("year-end-2026.db")
    assert client.post("/api/days/2026-12-31/reopen", headers=admin).status_code == 423
    assert client.post("/api/years/close", headers=admin, json=y).status_code == 409


def test_early_flag_cannot_close_a_future_year(client, admin):
    r = client.post("/api/years/close", headers=admin, json={"year": date.today().year + 1, "early": True})
    assert r.status_code == 400


def test_year_closed_before_the_update_stays_fully_locked(client, admin):
    from app.db import SessionLocal
    from app.days import is_year_closed
    from app.models import YearClosing
    client.post("/api/years/close", headers=admin, json={"year": LAST})
    with SessionLocal() as db:
        db.query(YearClosing).one().closed_through = None  # as add_missing_columns leaves older rows
        db.commit()
        assert is_year_closed(db, date(LAST, 12, 31))
    assert client.post("/api/years/close", headers=admin, json={"year": LAST}).status_code == 409
