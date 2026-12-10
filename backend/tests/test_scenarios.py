"""End-to-end scenarios and edge cases across the whole app."""
import sqlite3
from datetime import date, datetime, timedelta

import pytest

from conftest import login
from test_core import buy, sell

FAR = date.today() + timedelta(days=400)


def stock_of(client, h, pid):
    return client.get(f"/api/products/{pid}", headers=h).json()


def ledger_ok():
    """Every batch's cached quantity equals the sum of its movements, and none is negative."""
    from app.db import SessionLocal
    from sqlalchemy import text
    with SessionLocal() as db:
        bad = db.execute(text("""SELECT b.id, b.qty_on_hand, COALESCE(SUM(m.qty), 0) FROM batches b
                                 LEFT JOIN stock_movements m ON m.batch_id = b.id GROUP BY b.id
                                 HAVING b.qty_on_hand != COALESCE(SUM(m.qty), 0) OR b.qty_on_hand < 0""")).all()
    assert not bad, bad


def make_user(client, admin, name="sara", role="user"):
    client.post("/api/users", headers=admin, json={"username": name, "password": "pass123", "role": role})
    return login(client, name, "pass123")


def backdate(model, id_, when):
    from app.db import SessionLocal
    from app import models
    with SessionLocal() as db:
        db.get(getattr(models, model), id_).created_at = when
        db.commit()


# ---------------- sales ----------------

def test_sale_totals_tax_and_discount(client, admin, setup):
    buy(client, admin, setup, "A", FAR, qty=4)  # 12 strips
    r = client.post("/api/sales", headers=admin, json={"payment_method": "card", "customer_name": "  Ali ", "lines": [
        {"product_id": setup["product"]["id"], "unit_id": setup["units"]["box"], "qty": 2, "discount_fils": 300},
        {"product_id": setup["product"]["id"], "unit_id": setup["units"]["strip"], "qty": 1}]})
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["total_fils"] == 2 * 1400 - 300 + 500 == 3000
    assert s["discount_fils"] == 300 and s["customer_name"] == "Ali" and s["payment_method"] == "card"
    assert s["tax_fils"] == sum(l["tax_fils"] for l in s["lines"])
    assert abs(s["tax_fils"] - round(3000 * 16 / 116)) <= len(s["lines"])  # rounding per line only
    assert sum(l["line_total_fils"] for l in s["lines"]) == s["total_fils"]
    assert stock_of(client, admin, setup["product"]["id"])["qty_on_hand"] == 12 - 7
    ledger_ok()


def test_split_across_batches_keeps_exact_total(client, admin, setup):
    buy(client, admin, setup, "A", date.today() + timedelta(days=200), qty=1)  # 3 strips, sells first
    buy(client, admin, setup, "B", FAR, qty=1)
    r = client.post("/api/sales", headers=admin, json={"lines": [
        {"product_id": setup["product"]["id"], "unit_id": setup["units"]["strip"], "qty": 5, "discount_fils": 1}]})
    s = r.json()
    assert [l["batch_no"] for l in s["lines"]] == ["A", "B"] and [l["base_qty"] for l in s["lines"]] == [3, 2]
    assert sum(l["line_total_fils"] for l in s["lines"]) == s["total_fils"] == 2499


def test_same_item_twice_in_one_sale(client, admin, setup):
    buy(client, admin, setup, "A", FAR, qty=1)  # 3 strips
    r = client.post("/api/sales", headers=admin, json={"lines": [
        {"product_id": setup["product"]["id"], "unit_id": setup["units"]["strip"], "qty": 2},
        {"product_id": setup["product"]["id"], "unit_id": setup["units"]["strip"], "qty": 1}]})
    assert r.status_code == 200
    r = sell(client, admin, setup, 1)
    assert r.status_code == 409  # nothing left
    ledger_ok()


def test_sale_validation(client, admin, setup):
    buy(client, admin, setup, "A", FAR, qty=1)
    pid, strip, box = setup["product"]["id"], setup["units"]["strip"], setup["units"]["box"]
    bad = [
        {"lines": []},
        {"lines": [{"product_id": pid, "unit_id": strip, "qty": 0}]},
        {"lines": [{"product_id": pid, "unit_id": strip, "qty": -1}]},
        {"lines": [{"product_id": pid, "unit_id": strip, "qty": 1, "discount_fils": -5}]},
        {"lines": [{"product_id": pid, "unit_id": strip, "qty": 1}], "payment_method": "bitcoin"},
    ]
    for b in bad:
        assert client.post("/api/sales", headers=admin, json=b).status_code == 422, b
    assert client.post("/api/sales", headers=admin, json={"lines": [{"product_id": 999, "unit_id": strip, "qty": 1}]}).status_code == 400
    assert client.post("/api/sales", headers=admin, json={"lines": [
        {"product_id": pid, "unit_id": strip, "qty": 1, "discount_fils": 501}]}).status_code == 400
    # a unit of another product
    other = client.post("/api/products", headers=admin, json={"name": "Other", "units": [{"name": "pc", "factor": 1, "sell_price_fils": 100}]}).json()
    assert client.post("/api/sales", headers=admin, json={"lines": [{"product_id": pid, "unit_id": other["units"][0]["id"], "qty": 1}]}).status_code == 400
    assert stock_of(client, admin, pid)["qty_on_hand"] == 3  # nothing sold by the failed attempts
    assert client.get("/api/sales", headers=admin).json() == []


def test_inactive_product_cannot_be_sold(client, admin, setup):
    buy(client, admin, setup, "A", FAR, qty=1)
    p = setup["product"]
    body = {k: v for k, v in p.items() if k not in ("id", "qty_on_hand", "sellable_qty", "nearest_expiry")}
    body["active"] = False
    assert client.put(f"/api/products/{p['id']}", headers=admin, json=body).status_code == 200
    assert sell(client, admin, setup, 1).status_code == 400


def test_no_expiry_stock_sells_last_and_expired_never(client, admin, setup):
    buy(client, admin, setup, "NOEXP", None, qty=1)
    buy(client, admin, setup, "SOON", date.today() + timedelta(days=30), qty=1)
    s = sell(client, admin, setup, 4).json()
    assert [l["batch_no"] for l in s["lines"]] == ["SOON", "NOEXP"]
    # a batch that expires today can still be sold today; yesterday's cannot
    from app.db import SessionLocal
    from app.models import Batch
    buy(client, admin, setup, "TODAY", date.today() + timedelta(days=10), qty=1)
    with SessionLocal() as db:
        for b in db.query(Batch).all():
            if b.batch_no == "TODAY":
                b.expiry_date = date.today()
            if b.batch_no == "NOEXP":
                b.expiry_date = date.today() - timedelta(days=1)
        db.commit()
    s = sell(client, admin, setup, 3).json()
    assert {l["batch_no"] for l in s["lines"]} == {"TODAY"}
    assert sell(client, admin, setup, 1).status_code == 409  # only expired NOEXP left


def test_void_rules(client, admin, setup):
    buy(client, admin, setup, "A", FAR, qty=1)
    u = make_user(client, admin)
    s = sell(client, u, setup, 2).json()
    assert client.post(f"/api/sales/{s['id']}/void", headers=u).status_code == 403
    assert client.post("/api/sales/9999/void", headers=admin).status_code == 404
    assert client.post(f"/api/sales/{s['id']}/void", headers=admin).json()["status"] == "void"
    assert client.post(f"/api/sales/{s['id']}/void", headers=admin).status_code == 400
    assert stock_of(client, admin, setup["product"]["id"])["qty_on_hand"] == 3
    summ = client.get("/api/days/summary", headers=admin).json()
    assert summ["total_fils"] == 0 and summ["void_count"] == 1 and summ["void_fils"] == 1000
    ledger_ok()


def test_void_after_batch_expired_still_returns_stock(client, admin, setup):
    buy(client, admin, setup, "A", date.today() + timedelta(days=5), qty=1)
    s = sell(client, admin, setup, 1).json()
    from app.db import SessionLocal
    from app.models import Batch
    with SessionLocal() as db:
        db.query(Batch).one().expiry_date = date.today() - timedelta(days=1)
        db.commit()
    assert client.post(f"/api/sales/{s['id']}/void", headers=admin).status_code == 200
    ledger_ok()


def test_void_of_sale_on_a_closed_past_day_is_blocked(client, admin, setup):
    buy(client, admin, setup, "A", FAR, qty=1)
    s = sell(client, admin, setup, 1).json()
    yday = datetime.now() - timedelta(days=1)
    backdate("Sale", s["id"], yday)
    client.post("/api/days/close", headers=admin, json={"business_date": str(yday.date())})
    assert client.post(f"/api/sales/{s['id']}/void", headers=admin).status_code == 423


def test_sales_list_filters(client, admin, setup):
    buy(client, admin, setup, "A", FAR, qty=3)
    a = sell(client, admin, setup, 1).json()
    b = sell(client, admin, setup, 1).json()
    backdate("Sale", a["id"], datetime.now() - timedelta(days=3))
    t = date.today()
    assert [s["id"] for s in client.get(f"/api/sales?day={t}", headers=admin).json()] == [b["id"]]
    assert len(client.get(f"/api/sales?date_from={t - timedelta(days=3)}&date_to={t}", headers=admin).json()) == 2
    assert len(client.get("/api/sales?q=6291100000011", headers=admin).json()) == 2
    assert len(client.get("/api/sales?q=paracet", headers=admin).json()) == 2
    assert client.get("/api/sales?q=nothing-like-this", headers=admin).json() == []


# ---------------- purchases and stock ----------------

def test_same_batch_twice_averages_cost(client, admin, setup):
    buy(client, admin, setup, "A", FAR, qty=1, cost=900)   # 3 strips @300
    buy(client, admin, setup, "A", FAR, qty=1, cost=1200, invoice_no="INV-2")  # 3 strips @400
    b = client.get("/api/stock/batches", headers=admin).json()
    assert len(b) == 1 and b[0]["qty_on_hand"] == 6 and b[0]["cost_per_base_fils"] == 350


def test_purchase_validation(client, admin, setup):
    pid, box = setup["product"]["id"], setup["units"]["box"]
    base = {"supplier_id": setup["supplier"]["id"], "invoice_date": str(date.today())}
    line = {"product_id": pid, "unit_id": box, "qty": 1, "unit_cost_fils": 900, "expiry_date": str(FAR)}
    assert client.post("/api/purchases", headers=admin, json={**base, "supplier_id": 99, "lines": [line]}).status_code == 404
    assert client.post("/api/purchases", headers=admin, json={**base, "lines": []}).status_code == 422
    assert client.post("/api/purchases", headers=admin, json={**base, "lines": [{**line, "qty": 0}]}).status_code == 422
    assert client.post("/api/purchases", headers=admin, json={**base, "lines": [{**line, "unit_cost_fils": -1}]}).status_code == 422
    assert client.post("/api/purchases", headers=admin, json={**base, "lines": [{**line, "unit_id": 999}]}).status_code == 400
    # a bad second line must not leave the first line's stock behind
    r = client.post("/api/purchases", headers=admin, json={**base, "lines": [line, {**line, "expiry_date": str(date.today() - timedelta(days=1))}]})
    assert r.status_code == 400
    assert client.get("/api/stock/batches", headers=admin).json() == []
    assert client.get("/api/purchases", headers=admin).json() == []


def test_free_goods_only_and_zero_cost(client, admin, setup):
    r = client.post("/api/purchases", headers=admin, json={
        "supplier_id": setup["supplier"]["id"], "invoice_date": str(date.today()),
        "lines": [{"product_id": setup["product"]["id"], "unit_id": setup["units"]["box"], "qty": 1, "bonus_qty": 1,
                   "unit_cost_fils": 0, "expiry_date": str(FAR)}]})
    assert r.status_code == 200 and r.json()["total_fils"] == 0
    assert client.get("/api/stock/batches", headers=admin).json()[0]["qty_on_hand"] == 6


def test_purchase_updates_shelf_price_and_warns_below_cost(client, admin, setup):
    r = client.post("/api/purchases", headers=admin, json={
        "supplier_id": setup["supplier"]["id"], "invoice_date": str(date.today()),
        "lines": [{"product_id": setup["product"]["id"], "unit_id": setup["units"]["box"], "qty": 1,
                   "unit_cost_fils": 1500, "expiry_date": str(FAR)}]})
    assert any("below cost" in w for w in r.json()["warnings"])
    r = client.post("/api/purchases", headers=admin, json={
        "supplier_id": setup["supplier"]["id"], "invoice_date": str(date.today()),
        "lines": [{"product_id": setup["product"]["id"], "unit_id": setup["units"]["box"], "qty": 1,
                   "unit_cost_fils": 1500, "expiry_date": str(FAR), "new_sell_price_fils": 1900}]})
    assert not r.json()["warnings"]
    units = {u["name"]: u["sell_price_fils"] for u in stock_of(client, admin, setup["product"]["id"])["units"]}
    assert units["box"] == 1900


def test_regular_user_can_buy_but_not_write_off_or_add_opening(client, admin, setup):
    u = make_user(client, admin)
    buy(client, u, setup, "A", FAR, qty=1)
    b = client.get("/api/stock/batches", headers=u).json()[0]
    assert client.post("/api/stock/write-off", headers=u, json={"batch_id": b["id"], "base_qty": 1, "reason": "lost"}).status_code == 403
    assert client.post("/api/stock/opening", headers=u, json={"product_id": setup["product"]["id"], "base_qty": 1, "cost_per_base_fils": 1}).status_code == 403


def test_write_off_validation(client, admin, setup):
    buy(client, admin, setup, "A", FAR, qty=1)
    b = client.get("/api/stock/batches", headers=admin).json()[0]
    for body in [{"batch_id": b["id"], "base_qty": 0, "reason": "lost"}, {"batch_id": b["id"], "base_qty": 1, "reason": "stolen?"}]:
        assert client.post("/api/stock/write-off", headers=admin, json=body).status_code == 422
    assert client.post("/api/stock/write-off", headers=admin, json={"batch_id": 999, "base_qty": 1, "reason": "lost"}).status_code == 404
    assert client.post("/api/stock/write-off", headers=admin, json={"batch_id": b["id"], "base_qty": 3, "reason": "lost"}).json()["qty_on_hand"] == 0
    assert client.post("/api/stock/write-off", headers=admin, json={"batch_id": b["id"], "base_qty": 1, "reason": "lost"}).status_code == 400
    ledger_ok()


def test_opening_stock_and_expiring_and_low(client, admin, setup):
    pid = setup["product"]["id"]
    r = client.post("/api/stock/opening", headers=admin, json={"product_id": pid, "batch_no": "OLD", "base_qty": 2,
                    "cost_per_base_fils": 250, "expiry_date": str(date.today() + timedelta(days=20))})
    assert r.status_code == 200
    assert client.post("/api/stock/opening", headers=admin, json={"product_id": 999, "base_qty": 1, "cost_per_base_fils": 1}).status_code == 404
    assert [b["batch_no"] for b in client.get("/api/stock/expiring?days=30", headers=admin).json()] == ["OLD"]
    assert client.get("/api/stock/expiring?days=10", headers=admin).json() == []
    assert [l["name"] for l in client.get("/api/stock/low", headers=admin).json()] == ["Panadol 500mg"]  # 2 <= 6


# ---------------- products ----------------

def test_product_rules(client, admin, setup):
    mk = lambda **kw: client.post("/api/products", headers=admin, json={"name": "X", "units": [{"name": "pc", "factor": 1, "sell_price_fils": 1}], **kw})
    assert mk(units=[{"name": "a", "factor": 2, "sell_price_fils": 1}]).status_code == 400  # no base unit
    assert mk(units=[{"name": "a", "factor": 1, "sell_price_fils": 1}, {"name": "b", "factor": 1, "sell_price_fils": 1}]).status_code == 400
    assert mk(units=[{"name": "a", "factor": 1, "sell_price_fils": 1}, {"name": "A ", "factor": 3, "sell_price_fils": 1}]).status_code == 400
    assert mk(barcodes=["6291100000011"]).status_code == 409  # Panadol's barcode
    assert mk(tax_rate_bp=-1).status_code == 422
    assert mk(name="").status_code == 422


def test_unit_size_and_base_unit_are_locked_once_used(client, admin, setup):
    p = setup["product"]
    buy(client, admin, setup, "A", FAR, qty=1)
    body = {k: v for k, v in p.items() if k not in ("id", "qty_on_hand", "sellable_qty", "nearest_expiry")}
    units = [dict(u) for u in p["units"]]
    box = next(u for u in units if u["name"] == "box")
    box["factor"] = 10
    assert client.put(f"/api/products/{p['id']}", headers=admin, json={**body, "units": units}).status_code == 400
    # swapping which unit is the size-1 unit would change what all stock numbers mean
    units = [dict(u) for u in p["units"]]
    for u in units:
        u["factor"] = 1 if u["name"] == "box" else 3
    r = client.put(f"/api/products/{p['id']}", headers=admin, json={**body, "units": units})
    assert r.status_code == 400
    # renaming and repricing is fine
    units = [dict(u) for u in p["units"]]
    units[0]["sell_price_fils"] += 50
    units[0]["name"] = "Strip"
    assert client.put(f"/api/products/{p['id']}", headers=admin, json={**body, "units": units}).status_code == 200


def test_unit_used_only_in_sales_keeps_its_size(client, admin, setup):
    p = setup["product"]
    client.post("/api/stock/opening", headers=admin, json={"product_id": p["id"], "base_qty": 9, "cost_per_base_fils": 1})
    client.post("/api/sales", headers=admin, json={"lines": [{"product_id": p["id"], "unit_id": setup["units"]["box"], "qty": 1}]})
    body = {k: v for k, v in p.items() if k not in ("id", "qty_on_hand", "sellable_qty", "nearest_expiry")}
    units = [dict(u) for u in p["units"]]
    next(u for u in units if u["name"] == "box")["factor"] = 5
    assert client.put(f"/api/products/{p['id']}", headers=admin, json={**body, "units": units}).status_code == 400


# ---------------- users and sign-in ----------------

def test_users_and_sessions(client, admin):
    assert client.post("/api/auth/login", json={"username": "admin", "password": "nope"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "ghost", "password": "x"}).status_code == 401
    u = make_user(client, admin, "Sara")  # stored lower-case
    assert client.post("/api/auth/login", json={"username": " SARA ", "password": "pass123"}).status_code == 200
    assert client.post("/api/users", headers=admin, json={"username": "sara", "password": "pass123", "role": "user"}).status_code == 409
    assert client.post("/api/users", headers=admin, json={"username": "x", "password": "pass123", "role": "user"}).status_code == 422
    assert client.post("/api/users", headers=admin, json={"username": "bob", "password": "12345", "role": "user"}).status_code == 422
    assert client.post("/api/users", headers=admin, json={"username": "bob", "password": "123456", "role": "boss"}).status_code == 422
    sid = next(x["id"] for x in client.get("/api/users", headers=admin).json() if x["username"] == "sara")
    # deactivating signs her out at once
    client.patch(f"/api/users/{sid}", headers=admin, json={"active": False})
    assert client.get("/api/auth/me", headers=u).status_code == 401
    assert client.post("/api/auth/login", json={"username": "sara", "password": "pass123"}).status_code == 401
    # admin cannot lock themselves out
    me = client.get("/api/auth/me", headers=admin).json()
    assert client.patch(f"/api/users/{me['id']}", headers=admin, json={"active": False}).status_code == 400
    assert client.patch(f"/api/users/{me['id']}", headers=admin, json={"role": "user"}).status_code == 400
    # password reset forces a change at next sign-in
    client.patch(f"/api/users/{sid}", headers=admin, json={"active": True, "reset_password": "newpass1"})
    h = login(client, "sara", "newpass1", ready=False)
    assert client.get("/api/products", headers=h).status_code == 403
    assert client.post("/api/auth/change-password", headers=h, json={"current_password": "wrong1", "new_password": "abcdef"}).status_code == 400
    assert client.post("/api/auth/change-password", headers=h, json={"current_password": "newpass1", "new_password": "abc"}).status_code == 422
    assert client.post("/api/auth/change-password", headers=h, json={"current_password": "newpass1", "new_password": "abcdef"}).status_code == 200
    assert client.get("/api/products", headers=h).status_code == 200
    # sign out ends the session
    client.post("/api/auth/logout", headers=h)
    assert client.get("/api/products", headers=h).status_code == 401
    assert client.get("/api/products").status_code == 401
    assert client.get("/api/products", headers={"Authorization": "Bearer junk"}).status_code == 401


def test_expired_session_is_rejected(client, admin):
    from app.db import SessionLocal
    from app.models import UserSession
    with SessionLocal() as db:
        for s in db.query(UserSession).all():
            s.expires_at = datetime.now() - timedelta(minutes=1)
        db.commit()
    assert client.get("/api/auth/me", headers=admin).status_code == 401


def test_regular_user_permissions(client, admin, setup):
    u = make_user(client, admin)
    buy(client, admin, setup, "A", FAR, qty=1)
    assert sell(client, u, setup, 1).status_code == 200
    assert client.post("/api/days/close", headers=u, json={}).status_code == 200  # any user may close the day
    for method, path in [("get", "/api/users"), ("post", "/api/backup"), ("get", "/api/backup"),
                         ("get", "/api/backup/download"), ("post", "/api/years/close"),
                         ("post", f"/api/days/{date.today()}/reopen")]:
        r = getattr(client, method)(path, headers=u, **({"json": {"year": 2000, "name": "x"}} if method == "post" else {}))
        assert r.status_code == 403, (path, r.status_code)
    assert client.get("/api/reports/z_report", headers=u).status_code == 200  # reports are for everyone


# ---------------- close day / close year ----------------

def test_close_day_counts_only_that_day(client, admin, setup):
    buy(client, admin, setup, "A", FAR, qty=3)
    late = sell(client, admin, setup, 1).json()
    early = sell(client, admin, setup, 2).json()
    y = date.today() - timedelta(days=1)
    backdate("Sale", late["id"], datetime.combine(y, datetime.max.time()).replace(microsecond=0))  # 23:59:59 yesterday
    backdate("Sale", early["id"], datetime.combine(date.today(), datetime.min.time()))           # 00:00:00 today
    assert client.get(f"/api/days/summary?day={y}", headers=admin).json()["total_fils"] == 500
    assert client.get("/api/days/summary", headers=admin).json()["total_fils"] == 1000


def test_unclosed_days_found_even_after_many_closed_days(client, admin, setup):
    buy(client, admin, setup, "A", FAR, qty=30)
    old_day = date.today() - timedelta(days=80)
    ids = []
    for i in range(70):
        ids.append(sell(client, admin, setup, 1).json()["id"])
    for i, sid in enumerate(ids):
        d = date.today() - timedelta(days=i + 1) if i < 69 else old_day
        backdate("Sale", sid, datetime.combine(d, datetime.min.time()).replace(hour=10))
        if i < 69:
            client.post("/api/days/close", headers=admin, json={"business_date": str(d)})
    assert client.get("/api/days/status", headers=admin).json()["unclosed_days"] == [str(old_day)]


def test_closed_day_blocks_write_off_and_opening_stock(client, admin, setup):
    buy(client, admin, setup, "A", FAR, qty=1)
    b = client.get("/api/stock/batches", headers=admin).json()[0]
    client.post("/api/days/close", headers=admin, json={})
    assert client.post("/api/stock/write-off", headers=admin, json={"batch_id": b["id"], "base_qty": 1, "reason": "lost"}).status_code == 423
    assert client.post("/api/stock/opening", headers=admin, json={"product_id": setup["product"]["id"], "base_qty": 1, "cost_per_base_fils": 1}).status_code == 423
    assert client.post("/api/days/close", headers=admin, json={"opening_cash_fils": -1}).status_code == 422
    assert client.post("/api/days/1999-01-01/reopen", headers=admin).status_code == 404


def test_close_year_full_cycle(client, admin, setup):
    last_year = date.today().year - 1
    buy(client, admin, setup, "A", FAR, qty=2)
    s = sell(client, admin, setup, 1).json()
    d = date(last_year, 6, 15)
    backdate("Sale", s["id"], datetime(last_year, 6, 15, 12))
    r = client.post("/api/years/close", headers=admin, json={"year": last_year})
    assert r.status_code == 400 and str(d) in r.json()["detail"]
    client.post("/api/days/close", headers=admin, json={"business_date": str(d)})
    r = client.post("/api/years/close", headers=admin, json={"year": last_year})
    assert r.status_code == 200, r.text
    assert r.json()["summary"]["total_fils"] == 500
    assert client.post("/api/years/close", headers=admin, json={"year": last_year}).status_code == 409
    # everything in that year is locked
    assert client.post(f"/api/sales/{s['id']}/void", headers=admin).status_code == 423
    assert client.post(f"/api/days/{d}/reopen", headers=admin).status_code == 423
    assert client.post("/api/days/close", headers=admin, json={"business_date": str(date(last_year, 7, 1))}).status_code == 423
    r = client.post("/api/purchases", headers=admin, json={
        "supplier_id": setup["supplier"]["id"], "invoice_date": str(date(last_year, 12, 30)),
        "lines": [{"product_id": setup["product"]["id"], "unit_id": setup["units"]["box"], "qty": 1, "unit_cost_fils": 900, "expiry_date": str(FAR)}]})
    assert r.status_code == 423
    # this year still works
    assert sell(client, admin, setup, 1).status_code == 200
    # frozen figures stay the same even if data changes underneath
    assert client.get(f"/api/years/{last_year}/summary", headers=admin).json()["total_fils"] == 500
    # reopen unlocks
    assert client.post(f"/api/years/{last_year}/reopen", headers=admin).json()["status"] == "reopened"
    assert client.post(f"/api/days/{d}/reopen", headers=admin).status_code == 200
    assert client.post(f"/api/sales/{s['id']}/void", headers=admin).status_code == 200
    assert client.get(f"/api/years/{last_year}/summary", headers=admin).json()["total_fils"] == 0
    years = client.get("/api/years", headers=admin).json()
    assert {y["year"]: y["status"] for y in years}[last_year] == "reopened"


# ---------------- backup ----------------

def test_restore_of_backup_from_an_older_version_is_upgraded(client, admin, setup, tmp_path):
    buy(client, admin, setup, "A", FAR, qty=1)
    sell(client, admin, setup, 1)
    raw = client.get("/api/backup/download", headers=admin).content
    old = tmp_path / "old.db"
    old.write_bytes(raw)
    # make it look like a backup from before Close year / write-offs / later Close day fields existed
    with sqlite3.connect(old) as c:
        c.execute("DROP TABLE year_closings")
        for col in ("purchase_count", "discount_fils", "void_fils"):
            c.execute(f"ALTER TABLE day_closings DROP COLUMN {col}")
    r = client.post("/api/backup/restore", headers=admin, content=old.read_bytes())
    assert r.status_code == 200, r.text
    h = login(client)
    assert client.get("/api/years", headers=h).status_code == 200
    r = client.post("/api/days/close", headers=h, json={})
    assert r.status_code == 200 and r.json()["purchase_count"] == 1


def test_app_starts_on_an_older_database(client, admin, setup):
    """A laptop that ran an earlier version keeps working after the update."""
    from app.db import engine
    from app.main import init_db
    from sqlalchemy import text
    with engine.begin() as c:
        c.execute(text("DROP TABLE year_closings"))
        c.execute(text("ALTER TABLE day_closings DROP COLUMN void_fils"))
        c.execute(text("ALTER TABLE day_closings DROP COLUMN purchase_count"))
    init_db()
    buy(client, admin, setup, "A", FAR, qty=1)
    assert client.post("/api/days/close", headers=admin, json={}).json()["purchase_count"] == 1
    assert client.get("/api/years", headers=admin).status_code == 200


# ---------------- misc ----------------

def test_static_files_cannot_escape_app_folder(client):
    from app.main import STATIC_DIR
    if not STATIC_DIR.exists():
        pytest.skip("frontend not built")
    r = client.get("/%2e%2e/config.py")
    assert "DATA_DIR" not in r.text
    r = client.get("/..%2fconfig.py")
    assert "DATA_DIR" not in r.text


def test_same_supplier_invoice_cannot_be_entered_twice(client, admin, setup):
    buy(client, admin, setup, "A", FAR, qty=1)  # invoice INV-A
    r = client.post("/api/purchases", headers=admin, json={
        "supplier_id": setup["supplier"]["id"], "invoice_no": " inv-a ", "invoice_date": str(date.today()),
        "lines": [{"product_id": setup["product"]["id"], "unit_id": setup["units"]["box"], "qty": 1, "unit_cost_fils": 900}]})
    assert r.status_code == 409 and "already entered" in r.json()["detail"]
    other = client.post("/api/suppliers", headers=admin, json={"name": "Other"}).json()
    r = client.post("/api/purchases", headers=admin, json={
        "supplier_id": other["id"], "invoice_no": "INV-A", "invoice_date": str(date.today()),
        "lines": [{"product_id": setup["product"]["id"], "unit_id": setup["units"]["box"], "qty": 1, "unit_cost_fils": 900}]})
    assert r.status_code == 200  # another supplier may use the same number


def test_out_of_stock_message_names_the_item(client, admin, setup):
    buy(client, admin, setup, "A", FAR, qty=1)
    r = sell(client, admin, setup, 5)
    assert r.status_code == 409 and r.json()["detail"] == "Not enough stock of Panadol 500mg: 3 strip left that is not expired, 5 needed"


def test_history_search_marks_the_matching_lines(client, admin, setup):
    buy(client, admin, setup, "A", FAR, qty=2)
    other = client.post("/api/products", headers=admin, json={"name": "Other", "units": [{"name": "pc", "factor": 1, "sell_price_fils": 100}]}).json()
    client.post("/api/stock/opening", headers=admin, json={"product_id": other["id"], "base_qty": 5, "cost_per_base_fils": 50})
    client.post("/api/sales", headers=admin, json={"lines": [
        {"product_id": setup["product"]["id"], "unit_id": setup["units"]["strip"], "qty": 2},
        {"product_id": other["id"], "unit_id": other["units"][0]["id"], "qty": 1}]})
    for q in ("paracetamol", "6291100000011", "panadol"):
        lines = client.get(f"/api/sales?q={q}", headers=admin).json()[0]["lines"]
        assert {l["product_name"]: l["matched"] for l in lines} == {"Panadol 500mg": True, "Other": False}, q


def test_suppliers_edit_delete_and_deactivate(client, admin, setup):
    sid = setup["supplier"]["id"]
    new = client.post("/api/suppliers", headers=admin, json={"name": "Unused Co"}).json()
    assert client.post("/api/suppliers", headers=admin, json={"name": "unused co "}).status_code == 409
    assert client.put(f"/api/suppliers/{new['id']}", headers=admin, json={"name": "Med Supplies"}).status_code == 409
    r = client.put(f"/api/suppliers/{new['id']}", headers=admin, json={"name": "Renamed Co", "phone": "0790000000", "notes": "x"})
    assert r.status_code == 200 and r.json()["phone"] == "0790000000"
    u = make_user(client, admin)
    assert client.put(f"/api/suppliers/{new['id']}", headers=u, json={"name": "X"}).status_code == 403
    assert client.delete(f"/api/suppliers/{new['id']}", headers=u).status_code == 403
    assert client.delete(f"/api/suppliers/{new['id']}", headers=admin).status_code == 200
    assert client.delete(f"/api/suppliers/{new['id']}", headers=admin).status_code == 404
    # a supplier with invoices is kept; it can be deactivated
    buy(client, admin, setup, "A", FAR, qty=1)
    r = client.delete(f"/api/suppliers/{sid}", headers=admin)
    assert r.status_code == 409 and "Deactivate" in r.json()["detail"]
    lst = client.get("/api/suppliers", headers=admin).json()
    assert [(s["name"], s["invoice_count"]) for s in lst] == [("Med Supplies", 1)]
    body = {**{k: lst[0][k] for k in ("name", "phone", "notes")}, "active": False}
    assert client.put(f"/api/suppliers/{sid}", headers=admin, json=body).json()["active"] is False
    # renaming keeps the history attached
    client.put(f"/api/suppliers/{sid}", headers=admin, json={**body, "name": "Med Supplies Ltd"})
    assert client.get("/api/purchases", headers=admin).json()[0]["supplier_name"] == "Med Supplies Ltd"


def test_start_fresh_empties_data_after_a_safety_copy(client, admin, setup, tmp_path):
    import os
    buy(client, admin, setup, "A", FAR, qty=1)
    sell(client, admin, setup, 1)
    client.post("/api/days/close", headers=admin, json={})
    make_user(client, admin)
    assert client.post("/api/backup/reset", headers=admin, json={"confirm": "yes", "password": "admin"}).status_code == 400
    assert client.post("/api/backup/reset", headers=admin, json={"confirm": "DELETE ALL DATA", "password": "bad"}).status_code == 400
    u = login(client, "sara", "pass123")
    assert client.post("/api/backup/reset", headers=u, json={"confirm": "DELETE ALL DATA", "password": "pass123"}).status_code == 403
    r = client.post("/api/backup/reset", headers=admin, json={"confirm": "delete all data", "password": "admin"})
    assert r.status_code == 200, r.text
    assert os.path.exists(r.json()["safety_copy"])
    for path in ("/api/products", "/api/suppliers", "/api/sales", "/api/purchases", "/api/stock/batches", "/api/days"):
        assert client.get(path, headers=admin).json() == [], path
    assert client.get("/api/days/status", headers=admin).json()["today_closed"] is False
    assert len(client.get("/api/users", headers=admin).json()) == 2  # accounts kept by default
    assert client.get("/api/auth/me", headers=u).status_code == 200
    # numbering starts again
    sup = client.post("/api/suppliers", headers=admin, json={"name": "First"}).json()
    assert sup["id"] == 1
    # and the safety copy brings everything back
    raw = open(r.json()["safety_copy"], "rb").read()
    assert client.post("/api/backup/restore", headers=admin, content=raw).status_code == 200
    h = login(client)
    assert len(client.get("/api/sales", headers=h).json()) == 1


def test_start_fresh_can_remove_other_users(client, admin, setup):
    u = make_user(client, admin)
    r = client.post("/api/backup/reset", headers=admin, json={"confirm": "DELETE ALL DATA", "password": "admin", "remove_other_users": True})
    assert r.status_code == 200
    assert [x["username"] for x in client.get("/api/users", headers=admin).json()] == ["admin"]
    assert client.get("/api/auth/me", headers=u).status_code == 401
