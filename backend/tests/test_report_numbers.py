"""Report figures checked against numbers worked out by hand."""
from datetime import date, datetime, timedelta

from conftest import login
from test_core import buy, sell
from test_scenarios import backdate, make_user

T = date.today()


def rep(client, h, name, **params):
    r = client.get(f"/api/reports/{name}", headers=h, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def tbl(report, starts):
    return next(t for t in report["tables"] if t["title"].startswith(starts))


def world(client, admin, setup):
    """Panadol: 16% tax, strip 500 / box(3) 1400, bought at 300 per strip.
    Sales today: admin 2 strips cash (1000); sara 1 box card (1400); sara 1 strip cash, voided (500)."""
    buy(client, admin, setup, "P1", T + timedelta(days=20), qty=2)  # 6 strips @300, expires in 20 days
    u = make_user(client, admin)
    a = sell(client, admin, setup, 2).json()
    b = client.post("/api/sales", headers=u, json={"payment_method": "card", "lines": [
        {"product_id": setup["product"]["id"], "unit_id": setup["units"]["box"], "qty": 1}]}).json()
    v = sell(client, u, setup, 1).json()
    client.post(f"/api/sales/{v['id']}/void", headers=admin)
    backdate("Sale", a["id"], datetime.combine(T, datetime.min.time()).replace(hour=9, minute=15))
    backdate("Sale", b["id"], datetime.combine(T, datetime.min.time()).replace(hour=18, minute=40))
    # a second, never-sold product (cost 2000, price 2500, no tax), stock 4
    slow = client.post("/api/products", headers=admin, json={"name": "Slow Syrup", "category": "OTC", "reorder_level": 0,
                       "units": [{"name": "bottle", "factor": 1, "sell_price_fils": 2500}]}).json()
    client.post("/api/stock/opening", headers=admin, json={"product_id": slow["id"], "base_qty": 4, "cost_per_base_fils": 2000,
                                                         "batch_no": "S1", "expiry_date": str(T + timedelta(days=500))})
    return u, slow


def test_z_report_margin_and_cashiers(client, admin, setup):
    world(client, admin, setup)
    z = rep(client, admin, "z_report")
    pay = {r["method"]: r for r in z["tables"][0]["rows"]}
    assert (pay["Cash"]["sales"], pay["Cash"]["total"]) == (1, 1000)
    assert (pay["Credit card"]["sales"], pay["Credit card"]["total"]) == (1, 1400)
    assert z["tables"][0]["totals"]["total"] == 2400
    assert z["tables"][0]["totals"]["tax"] == 138 + 193  # 1000*16/116, 1400*16/116
    other = {r["item"]: r for r in z["tables"][1]["rows"]}
    assert (other["Voided sales"]["count"], other["Voided sales"]["value"]) == (1, 500)

    m = rep(client, admin, "margin")
    item = tbl(m, "By item")["rows"][0]
    assert (item["qty"], item["sales"], item["revenue"], item["cost"], item["profit"]) == (5, 2400, 2069, 1500, 569)
    assert item["margin_pct"] == round(100 * 569 / 2069, 1)

    top = rep(client, admin, "top_sellers")
    assert [r["name"] for r in top["tables"][0]["rows"]] == ["Panadol 500mg"]

    cash = {r["cashier"]: r for r in rep(client, admin, "by_cashier")["tables"][0]["rows"]}
    assert (cash["Administrator"]["sales"], cash["Administrator"]["total"]) == (1, 1000)
    assert (cash["sara"]["sales"], cash["sara"]["total"], cash["sara"]["voids"], cash["sara"]["void_value"]) == (1, 1400, 1, 500)

    t = rep(client, admin, "sales_by_time")
    assert {r["h"]: r["total"] for r in tbl(t, "By hour")["rows"]} == {9: 1000, 18: 1400}
    wd = tbl(t, "By weekday")["rows"]
    assert len(wd) == 1 and wd[0]["total"] == 2400 and wd[0]["n_days"] == 1


def test_date_range_edges(client, admin, setup):
    world(client, admin, setup)
    yday = T - timedelta(days=1)
    assert rep(client, admin, "z_report", date_from=str(yday), date_to=str(yday))["tables"][0]["totals"]["total"] == 0
    assert client.get("/api/reports/z_report", headers=admin, params={"date_from": str(T), "date_to": str(yday)}).status_code == 400
    assert client.get("/api/reports/margin", headers=admin, params={"date_from": "not-a-date"}).status_code == 422


def test_stock_reports(client, admin, setup):
    _, slow = world(client, admin, setup)
    # Panadol: 1 strip left (6 - 2 - 3), cost 300, shelf 500. Slow Syrup: 4 @2000, shelf 2500.
    v = rep(client, admin, "valuation")
    cats = {r["category"]: r for r in tbl(v, "By category")["rows"]}
    assert (cats["OTC"]["cost_value"], cats["OTC"]["retail_value"]) == (8000, 10000)
    assert (cats["(no category)"]["cost_value"], cats["(no category)"]["retail_value"]) == (300, 500)
    assert tbl(v, "By category")["totals"]["cost_value"] == 8300

    ne = rep(client, admin, "near_expiry", days=30)
    rows = [r for t in ne["tables"] for r in t["rows"]]
    assert [(r["product"], r["qty"], r["cost_value"], r["days_left"]) for r in rows] == [("Panadol 500mg", 1, 300, 20)]
    assert rep(client, admin, "near_expiry", days=10)["tables"][0]["rows"] == []

    dead = rep(client, admin, "dead_stock", days=30)
    assert [(r["product"], r["in_stock"], r["cost_value"]) for r in dead["tables"][0]["rows"]] == [("Slow Syrup", 4, 8000)]
    assert len(rep(client, admin, "dead_stock", days=30, max_sold=10)["tables"][0]["rows"]) == 2

    # Panadol: sold 5 in the last 30 days -> 1/6 a day; cover 30 days -> 5, + reorder level 6 - stock 1 = 10
    ro = {r["product"]: r for r in rep(client, admin, "reorder")["tables"][0]["rows"]}
    assert ro["Panadol 500mg"]["suggested"] == 10 and ro["Panadol 500mg"]["days_left"] == 6
    assert "Slow Syrup" not in ro

    bt = rep(client, admin, "batch_trace", batch="P1")
    assert tbl(bt, "Matching batches")["rows"][0]["supplier"] == "Med Supplies"
    sales = tbl(bt, "Sales from")["rows"]
    assert sorted(r["status"] for r in sales) == ["completed", "completed", "void"]


def test_write_off_log_and_expired_stock(client, admin, setup):
    world(client, admin, setup)
    b = next(x for x in client.get("/api/stock/batches", headers=admin).json() if x["batch_no"] == "S1")
    client.post("/api/stock/write-off", headers=admin, json={"batch_id": b["id"], "base_qty": 1, "reason": "damaged", "note": "broken"})
    client.post("/api/stock/write-off", headers=admin, json={"batch_id": b["id"], "base_qty": 2, "reason": "expired"})
    w = rep(client, admin, "write_offs")
    by = {r["reason"]: r for r in w["tables"][0]["rows"]}
    assert by["damaged"]["value_lost"] == 2000 and by["expired"]["value_lost"] == 4000
    assert w["tables"][0]["totals"]["value_lost"] == 6000
    assert w["tables"][1]["rows"][-1]["reason"] == "damaged: broken" and w["tables"][1]["rows"][0]["by_user"] == "Administrator"
    assert tbl(rep(client, admin, "valuation"), "By category")["totals"]["cost_value"] == 300 + 2000


def test_purchase_history_and_supplier_compare(client, admin, setup):
    s2 = client.post("/api/suppliers", headers=admin, json={"name": "Cheaper Co"}).json()
    pid, box = setup["product"]["id"], setup["units"]["box"]

    def purchase(sup, cost, bonus=0, d=T):
        r = client.post("/api/purchases", headers=admin, json={"supplier_id": sup, "invoice_date": str(d), "lines": [
            {"product_id": pid, "unit_id": box, "qty": 2, "bonus_qty": bonus, "unit_cost_fils": cost, "expiry_date": str(T + timedelta(days=400))}]})
        assert r.status_code == 200
    purchase(setup["supplier"]["id"], 900, d=T - timedelta(days=10))
    purchase(setup["supplier"]["id"], 990)                 # +10%
    purchase(s2["id"], 960, bonus=1)                       # 1920 for 9 strips -> 213 per strip incl. bonus
    ph = rep(client, admin, "purchase_history")
    ch = tbl(ph, "Price changes")["rows"]
    assert len(ch) == 1 and ch[0]["prev_cost"] == 900 and ch[0]["unit_cost"] == 990 and ch[0]["change_pct"] == 10.0
    sup = {r["supplier"]: r for r in tbl(ph, "By supplier")["rows"]}
    assert sup["Med Supplies"]["total"] == 1800 + 1980 and sup["Cheaper Co"]["total"] == 1920
    only = rep(client, admin, "purchase_history", supplier_id=s2["id"])
    assert len(tbl(only, "All purchase lines")["rows"]) == 1

    sc = {r["supplier"]: r for r in rep(client, admin, "supplier_compare", product="Panadol")["tables"][0]["rows"]}
    assert sc["Cheaper Co"]["best"] == "cheapest" and sc["Cheaper Co"]["last_effective"] == 213
    assert sc["Med Supplies"]["last_effective"] == 330 and sc["Med Supplies"]["min_cost"] == 300
