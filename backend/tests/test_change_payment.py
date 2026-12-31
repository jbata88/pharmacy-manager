from datetime import date, datetime, timedelta

from conftest import login
from test_core import buy, sell


def pay(client, h, sale_id, method):
    return client.post(f"/api/sales/{sale_id}/payment", headers=h, json={"payment_method": method})


def _staff(client, admin, name="sara"):
    client.post("/api/users", headers=admin, json={"username": name, "password": "pass123", "role": "user"})
    return login(client, name, "pass123")


def test_change_moves_totals_and_records_who(client, admin, setup):
    buy(client, admin, setup, "A1", date.today() + timedelta(days=400), qty=3)
    sale = sell(client, admin, setup, 2).json()  # cash 1000
    before = client.get("/api/days/summary", headers=admin).json()
    r = pay(client, admin, sale["id"], "card")
    assert r.status_code == 200, r.text
    assert r.json()["payment_method"] == "card" and r.json()["handed_over"] is False
    after = client.get("/api/days/summary", headers=admin).json()
    assert (after["cash_fils"], after["card_fils"]) == (0, 1000)
    same = {k for k in before if k not in ("cash_fils", "card_fils")}
    assert {k: before[k] for k in same} == {k: after[k] for k in same}  # profit, tax, stock cost, counts untouched
    assert client.get("/api/sales/summary/today", headers=admin).json()["by_payment_fils"] == {"cash": 0, "card": 1000, "credit": 0}
    assert client.get("/api/inquiry/tally/status", headers=admin).json()["expected_cash_fils"] == 0

    assert pay(client, admin, sale["id"], "credit").status_code == 200
    assert pay(client, admin, sale["id"], "cash").status_code == 200
    listed = client.get("/api/sales", headers=admin).json()[0]
    assert [(c["from_method"], c["to_method"]) for c in listed["payment_changes"]] == [
        ("cash", "card"), ("card", "credit"), ("credit", "cash")]
    assert all(c["user_name"] for c in listed["payment_changes"])
    assert client.get("/api/days/summary", headers=admin).json() == before


def test_refused_for_staff_void_same_and_unknown(client, admin, setup):
    buy(client, admin, setup, "A1", date.today() + timedelta(days=400), qty=3)
    sale = sell(client, admin, setup, 1).json()
    assert pay(client, _staff(client, admin), sale["id"], "card").status_code == 403
    assert pay(client, admin, sale["id"], "cash").status_code == 400
    assert pay(client, admin, sale["id"], "wallet").status_code == 422
    assert pay(client, admin, 9999, "card").status_code == 404
    client.post(f"/api/sales/{sale['id']}/void", headers=admin)
    assert pay(client, admin, sale["id"], "card").status_code == 400
    assert client.get(f"/api/sales/{sale['id']}", headers=admin).json()["payment_changes"] == []


def test_closed_day_must_be_reopened_and_closing_again_has_new_figures(client, admin, setup):
    buy(client, admin, setup, "A1", date.today() + timedelta(days=400), qty=3)
    sale = sell(client, admin, setup, 2).json()
    client.post("/api/days/close", headers=admin, json={})
    assert pay(client, admin, sale["id"], "card").status_code == 423
    client.post(f"/api/days/{date.today()}/reopen", headers=admin)
    assert pay(client, admin, sale["id"], "card").status_code == 200
    c = client.post("/api/days/close", headers=admin, json={}).json()
    assert (c["cash_fils"], c["card_fils"], c["expected_cash_fils"]) == (0, 1000, 0)


def test_only_the_day_of_the_sale_has_to_be_open(client, admin, setup):
    from app.db import SessionLocal
    from app.models import Sale
    buy(client, admin, setup, "A1", date.today() + timedelta(days=400), qty=3)
    old, new = sell(client, admin, setup, 1).json(), sell(client, admin, setup, 1).json()
    with SessionLocal() as db:
        db.get(Sale, old["id"]).created_at = datetime.now() - timedelta(days=2)
        db.commit()
    client.post("/api/days/close", headers=admin, json={})
    assert pay(client, admin, new["id"], "card").status_code == 423
    assert pay(client, admin, old["id"], "card").status_code == 200


def test_handed_over_shift_keeps_its_record(client, admin, setup):
    buy(client, admin, setup, "A1", date.today() + timedelta(days=400), qty=3)
    sale = sell(client, admin, setup, 2).json()
    _staff(client, admin)
    st = client.get("/api/inquiry/tally/status", headers=admin).json()
    r = client.post("/api/inquiry/tally", headers=admin, json={"counted_fils": 1000, "to_user_id": st["users"][0]["id"], "to_password": "pass123"})
    assert r.status_code == 200, r.text
    assert pay(client, admin, sale["id"], "card").json()["handed_over"] is True
    assert client.get("/api/inquiry/tally", headers=admin).json()[0]["expected_cash_fils"] == 1000
    assert client.get("/api/days/summary", headers=admin).json()["cash_fils"] == 0


def test_history_of_a_cleared_practice_sale_is_not_shown_on_the_new_sale(client, admin, setup):
    from app.db import SessionLocal
    from app.models import AuditLog
    buy(client, admin, setup, "A1", date.today() + timedelta(days=400), qty=3)
    sale = sell(client, admin, setup, 1).json()
    with SessionLocal() as db:
        db.add(AuditLog(action="change_payment", entity="sale", entity_id=sale["id"], detail="cash > card",
                        created_at=datetime.now() - timedelta(days=3)))
        db.commit()
    assert client.get("/api/sales", headers=admin).json()[0]["payment_changes"] == []
