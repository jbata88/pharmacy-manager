import base64
import io

import openpyxl

from app import catalog


def xlsx(rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return base64.b64encode(buf.getvalue()).decode()


JFDA_LIKE = [
    ["Jordan Food & Drug Administration - Drug price list"],
    [],
    ["Reg No", "Trade Name", "Scientific Name", "Strength", "Dosage Form", "Pack Size", "Manufacturer",
     "Pharmacy Price", "Public Price", "Barcode"],
    ["R-1", "PANADOL 500MG", "Paracetamol", "500 mg", "Tablet", "24", "GSK", 1.1, 1.45, 6291100000011.0],
    ["R-2", "BRUFEN", "Ibuprofen", "400 mg", "Tablet", "30", "Abbott", 2.0, "2.650", ""],
    ["R-3", "AUGMENTIN", "Amoxicillin + Clavulanic acid", "1 g", "Tablet", "14", "GSK", 6.0, 7.9, "5000123000017"],
    ["R-4", "AUGMENTIN", "Amoxicillin + Clavulanic acid", "1 g", "Tablet", "20", "GSK", 8.0, 10.5, ""],
    ["R-5", "BRUFEN", "Ibuprofen", "400 mg", "Tablet", "30", "Abbott", 2.0, "2.650", ""],  # duplicate row
    ["R-6", "NEWDRUG", "Something", "5 mg", "Tablet", "10", "X", "", "", ""],  # no price
]


def body(data, **kw):
    return {"filename": "list.xlsx", "data_b64": data, **kw}


def test_guess_mapping_english_and_arabic():
    m = catalog.guess_mapping(JFDA_LIKE[2])
    assert m["name"] == 1 and m["generic_name"] == 2 and m["price"] == 8 and m["barcode"] == 9 and m["pack"] == 5
    ar = ["الاسم التجاري", "المادة الفعالة", "التركيز", "الشكل الصيدلاني", "سعر الصيدلي", "سعر الجمهور", "الباركود"]
    m = catalog.guess_mapping(ar)
    assert m == {"name": 0, "generic_name": 1, "strength": 2, "form": 3, "price": 5, "barcode": 6}


def test_preview_saves_nothing_then_import_adds_products_without_stock(client, admin, setup):
    data = xlsx(JFDA_LIKE)
    r = client.post("/api/catalog/preview", headers=admin, json=body(data))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["header_row"] == 2
    res = out["result"]
    # Panadol matches the existing product by barcode; Brufen duplicate skipped; two Augmentin packs both added
    assert res["matched"] == 1 and res["added"] == 4 and res["duplicates_in_file"] == 1 and res["no_price"] == 1
    assert client.get("/api/products?q=AUGMENTIN", headers=admin).json() == []

    r = client.post("/api/catalog/import", headers=admin, json=body(data, tax_rate_bp=0))
    assert r.status_code == 200, r.text
    aug = client.get("/api/products?q=AUGMENTIN", headers=admin).json()
    assert sorted(p["name"] for p in aug) == ["AUGMENTIN (14)", "AUGMENTIN (20)"]
    a14 = next(p for p in aug if p["name"] == "AUGMENTIN (14)")
    assert a14["qty_on_hand"] == 0 and a14["barcodes"] == ["5000123000017"]
    assert a14["units"][0]["name"] == "box" and a14["units"][0]["sell_price_fils"] == 7900
    brufen = client.get("/api/products?q=BRUFEN", headers=admin).json()
    assert len(brufen) == 1 and brufen[0]["units"][0]["sell_price_fils"] == 2650

    # the existing product was not overwritten: name and prices stay, blank strength/form/manufacturer are filled
    p = client.get(f"/api/products/{setup['product']['id']}", headers=admin).json()
    assert p["name"] == "Panadol 500mg" and p["generic_name"] == "Paracetamol"
    assert {u["name"]: u["sell_price_fils"] for u in p["units"]} == {"strip": 500, "box": 1400}
    assert p["strength"] == "500 mg" and p["manufacturer"] == "GSK"

    # importing the same file again adds nothing
    again = client.post("/api/catalog/import", headers=admin, json=body(data)).json()["result"]
    assert again["added"] == 0 and again["matched"] == 5
    assert client.get("/api/catalog/summary", headers=admin).json() == {"typed in": 1, "catalog": 4}


def test_update_prices_only_when_asked(client, admin, setup):
    data = xlsx(JFDA_LIKE)
    client.post("/api/catalog/import", headers=admin, json=body(data, update_prices=True))
    p = client.get(f"/api/products/{setup['product']['id']}", headers=admin).json()
    assert {u["name"]: u["sell_price_fils"] for u in p["units"]} == {"strip": 500, "box": 1450}


def test_csv_with_manual_mapping_and_skip_without_price(client, admin):
    csv_text = "code;item;price\n111;Vitamin C 1000;3.5\n222;Zinc;\n"
    data = base64.b64encode(csv_text.encode("utf-8")).decode()
    r = client.post("/api/catalog/import", headers=admin, json={
        "filename": "falcon.csv", "data_b64": data, "header_row": 0, "mapping": {"name": 1, "price": 2},
        "source": "falcon", "skip_without_price": True})
    assert r.status_code == 200, r.text
    assert r.json()["result"]["added"] == 1
    assert [p["name"] for p in client.get("/api/products?q=Vitamin", headers=admin).json()] == ["Vitamin C 1000"]
    assert client.get("/api/products?q=Zinc", headers=admin).json() == []


def test_only_admin_can_import(client, admin):
    from conftest import login
    client.post("/api/users", headers=admin, json={"username": "sara", "password": "pass123", "role": "user"})
    u = login(client, "sara", "pass123")
    assert client.post("/api/catalog/preview", headers=u, json=body(xlsx(JFDA_LIKE))).status_code == 403


def test_builtin_jordan_list(client, admin):
    r = client.post("/api/catalog/preview", headers=admin, json={"builtin": True})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["mapping"]["name"] == 0 and out["mapping"]["price"] == 8 and out["mapping"]["barcode"] == 11
    assert out["result"]["added"] > 9000
