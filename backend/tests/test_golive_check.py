"""Bugs found in the check before go-live (update 38)."""
import datetime as dt
import os
import sqlite3
import subprocess
import sys
import threading
from datetime import date, timedelta

from test_falcon import make_dump

ROOT = os.path.dirname(os.path.dirname(__file__))
FAR = str(date.today() + timedelta(days=300))


def add_stock(client, admin, pid, qty, expiry=FAR, cost=300, batch="B"):
    r = client.post("/api/stock/opening", headers=admin, json={"product_id": pid, "batch_no": batch, "expiry_date": expiry,
                                                               "base_qty": qty, "cost_per_base_fils": cost})
    assert r.status_code == 200, r.text
    return r.json()


def sell(client, h, setup, qty=1, unit="strip", **kw):
    return client.post("/api/sales", headers=h, json={"payment_method": "cash", "lines": [
        {"product_id": setup["product"]["id"], "unit_id": setup["units"][unit], "qty": qty}], **kw})


def test_go_live_refuses_a_damaged_backup_before_clearing_anything(tmp_path):
    whole = make_dump(tmp_path / "whole.dmp").read_bytes()
    data = tmp_path / "data"
    env = {**os.environ, "PHARMACY_DATA_DIR": str(data), "PHARMACY_PORT": "18998"}
    env.pop("PHARMACY_DB_URL", None)
    env.pop("PHARMACY_BACKUP_DIR", None)

    def go(path):
        return subprocess.run([sys.executable, "-m", "app.falcon", "--go-live", "--yes", str(path)], env=env, capture_output=True, text=True, cwd=ROOT)
    good = tmp_path / "BACKUP_Fri.dmp"
    good.write_bytes(whole)
    r = go(good)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Last invoice in it:        09 Dec 2026" in r.stdout
    count = lambda: sqlite3.connect(data / "pharmacy.db").execute("select count(*) from products").fetchone()[0]
    ident = lambda: sqlite3.connect(data / "pharmacy.db").execute("select value from settings where key='data_id'").fetchone()[0]
    n, first = count(), ident()
    for cut in (len(whole) - 60, whole.index(b'CREATE TABLE "QDP_S"'), whole.index(b'CREATE TABLE "Item_Card"') + 900, 100, 0):
        bad = tmp_path / "cut.dmp"
        bad.write_bytes(whole[:cut])
        r = go(bad)
        assert r.returncode == 2 and "Traceback" not in r.stderr, (cut, r.stdout, r.stderr)
        assert count() == n and ident() == first
    assert go(good).returncode == 0 and ident() != first  # cleared and loaded again: screens forget unsaved entries


def test_last_invoice_warning(tmp_path):
    from app.falcon.dump import Dump
    from app.falcon.importer import check_dump
    with Dump(make_dump(tmp_path / "b.dmp")) as d:
        assert check_dump(d) == {"problem": "", "year": 2026, "items": 4, "last_invoice": date(2026, 12, 9)}


def test_zip_is_always_unpacked_again(tmp_path):
    import zipfile
    from app.falcon.dump import open_dump
    old = make_dump(tmp_path / "BACKUP_Fri.dmp")
    new = old.read_bytes().replace(b"PANADOL", b"PANADIL")
    with zipfile.ZipFile(tmp_path / "b.zip", "w") as z:
        z.writestr("BACKUP_Fri.dmp", new)
    assert open_dump(tmp_path / "b.zip").read_bytes() == new


def test_same_item_on_two_lines(client, admin, setup):
    pid = setup["product"]["id"]
    add_stock(client, admin, pid, 2, str(date.today() + timedelta(days=100)), batch="A")
    add_stock(client, admin, pid, 5, batch="B")
    line = {"product_id": pid, "unit_id": setup["units"]["strip"], "qty": 2}
    s = client.post("/api/sales", headers=admin, json={"payment_method": "cash", "lines": [line, line]}).json()
    assert [ln["base_qty"] for ln in s["lines"]] == [2, 2]  # no empty line for the batch used up by the first
    back = lambda *qtys: client.post("/api/docs", headers=admin, json={"kind": "sale_return", "payment_method": "cash", "lines": [
        {"product_id": pid, "unit_id": setup["units"]["strip"], "qty": q, "sale_line_id": s["lines"][0]["id"]} for q in qtys]})
    assert back(3, 2).status_code == 409  # 5 back of 4 sold (equal lines of one sale count together)
    assert back(3, 1).status_code == 200
    assert client.get(f"/api/products/{pid}", headers=admin).json()["qty_on_hand"] == 7


def test_two_sales_at_the_same_moment(client, admin, setup):
    pid = setup["product"]["id"]
    add_stock(client, admin, pid, 5)
    codes = []
    ts = [threading.Thread(target=lambda: codes.append(sell(client, admin, setup).status_code)) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(codes) == [200] * 5 + [409] * 3 or sorted(codes) == [200] * 5 + [400] * 3, codes
    assert client.get(f"/api/products/{pid}", headers=admin).json()["qty_on_hand"] == 0


def test_opening_stock_added_to_a_batch_averages_cost(client, admin, setup):
    pid = setup["product"]["id"]
    add_stock(client, admin, pid, 10, cost=100)
    assert add_stock(client, admin, pid, 10, cost=300)["cost_per_base_fils"] == 200


def test_sales_totals_count_every_sale(client, admin, setup):
    add_stock(client, admin, setup["product"]["id"], 20)
    for pay in ("cash", "cash", "card"):
        sell(client, admin, setup, payment_method=pay)
    v = sell(client, admin, setup).json()["id"]
    client.post(f"/api/sales/{v}/void", headers=admin)
    t = client.get("/api/sales/totals?q=panadol", headers=admin).json()
    assert (t["rows"], t["count"], t["total_fils"], t["matched_qty"]) == (4, 3, 1500, 3)
    assert t["by_payment_fils"] == {"cash": 1000, "card": 500, "credit": 0}
    assert len(client.get("/api/sales?q=panadol&limit=1", headers=admin).json()) == 1


def test_falcon_dealer_delete_is_refused_politely(client, admin, tmp_path):
    from app.db import SessionLocal
    from app.falcon.dump import Dump
    from app.falcon.importer import run
    with Dump(make_dump(tmp_path / "b.dmp")) as d, SessionLocal() as db:
        run(db, d, log=lambda *_: None)
        db.commit()
    sid = client.get("/api/suppliers", headers=admin).json()[0]["id"]
    r = client.delete(f"/api/suppliers/{sid}", headers=admin)
    assert r.status_code == 409 and "Falcon history" in r.json()["detail"]
    # Falcon's recent sales count in reorder and dead stock
    span = (date.today() - date(2026, 12, 1)).days + 1
    rows = client.get(f"/api/reports/reorder?lookback_days={span}&cover_days=180", headers=admin).json()
    assert "PANADOL 500MG 24 TAB" in str(rows)
    assert "PANADOL 500MG 24 TAB" not in str(client.get(f"/api/reports/dead_stock?days={span}", headers=admin).json())


def test_opening_stock_is_never_in_the_future(client, tmp_path):
    from app.db import SessionLocal
    from app.falcon.dump import Dump
    from app.falcon.importer import run
    from app.models import StockMovement
    from test_falcon import enc_date
    p = make_dump(tmp_path / "b.dmp")
    p.write_bytes(p.read_bytes().replace(enc_date(dt.datetime(2026, 12, 9)), enc_date(dt.datetime.combine(date.today(), dt.time()))))
    with Dump(p) as d, SessionLocal() as db:
        run(db, d, log=lambda *_: None)
        db.commit()
        assert db.query(StockMovement).first().created_at.date() == date.today()


def test_tax_typing_mistakes():
    from app.falcon.importer import tax_rate
    assert [tax_rate({"ExgPrc": x}) for x in (16, 4, 600, None, -1)] == [1600, 400, 0, 0, 0]


def test_small_fixes(client, admin, setup):
    assert client.get("/api/nothing-here", headers=admin).status_code == 404
    assert client.get("/").headers["cache-control"] == "no-cache"
    body = {"name": "X", "base_unit_name": "box", "units": [{"name": "box", "factor": 1, "sell_price_fils": 100}], "supplier_id": 9999}
    assert client.post("/api/products", headers=admin, json=body).status_code == 400
    assert "data_id" in client.get("/api/auth/me", headers=admin).json()


def test_profit_reports_take_off_returns(client, admin, setup):
    pid = setup["product"]["id"]
    add_stock(client, admin, pid, 10)
    s = sell(client, admin, setup, qty=3).json()
    client.post("/api/docs", headers=admin, json={"kind": "sale_return", "payment_method": "cash", "lines": [
        {"product_id": pid, "unit_id": setup["units"]["strip"], "qty": 1, "sale_line_id": s["lines"][0]["id"]}]})
    t = date.today()
    z = str(client.get(f"/api/reports/z_report?date_from={t}&date_to={t}", headers=admin).json())
    assert "Cash refunded" in z
    m = client.get(f"/api/reports/margin?date_from={t}&date_to={t}", headers=admin)
    assert m.status_code == 200 and "1000" in m.text
