import os
import tempfile

import pytest

_tmp = tempfile.mkdtemp(prefix="pharmacy-test-")
os.environ["PHARMACY_DATA_DIR"] = _tmp
os.environ["PHARMACY_DB_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["PHARMACY_NO_SCHEDULER"] = "1"  # tests drive the nightly backup by hand

from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, engine  # noqa: E402
from app.main import app, init_db  # noqa: E402


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)
    init_db()
    with TestClient(app) as c:
        yield c


def login(c, username="admin", password="admin", ready=True):
    """Sign in. With ready=True, also does the forced first-time password change (keeping the same password)."""
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    h = {"Authorization": f"Bearer {r.json()['token']}"}
    if ready and r.json()["user"]["must_change_password"]:
        from app.db import SessionLocal
        from app.models import User
        with SessionLocal() as db:
            db.get(User, r.json()["user"]["id"]).must_change_password = False
            db.commit()
    return h


@pytest.fixture()
def admin(client):
    return login(client)


@pytest.fixture()
def setup(client, admin):
    """A supplier and a product sold by box (3 strips) or by strip, 16% tax."""
    sup = client.post("/api/suppliers", json={"name": "Med Supplies"}, headers=admin).json()
    prod = client.post("/api/products", headers=admin, json={
        "name": "Panadol 500mg", "generic_name": "Paracetamol", "base_unit_name": "strip", "tax_rate_bp": 1600,
        "reorder_level": 6,
        "units": [{"name": "strip", "factor": 1, "sell_price_fils": 500},
                  {"name": "box", "factor": 3, "sell_price_fils": 1400}],
        "barcodes": ["6291100000011"]}).json()
    units = {u["name"]: u["id"] for u in prod["units"]}
    return {"supplier": sup, "product": prod, "units": units}
