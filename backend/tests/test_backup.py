from datetime import date, timedelta

from conftest import login
from test_core import buy, sell


def test_download_backup_and_restore_it(client, admin, setup, tmp_path):
    buy(client, admin, setup, "A1", date.today() + timedelta(days=400), qty=2)
    r = client.get("/api/backup/download", headers=admin)
    assert r.status_code == 200 and r.content[:15] == b"SQLite format 3"
    backup_file = tmp_path / "b.db"
    backup_file.write_bytes(r.content)

    sell(client, admin, setup, 1)  # a change made after the backup
    assert len(client.get("/api/sales", headers=admin).json()) == 1

    r = client.post("/api/backup/restore", headers=admin, content=backup_file.read_bytes())
    assert r.status_code == 200, r.text
    assert "before-restore" in r.json()["safety_copy"]
    h = login(client)  # sign in again after a restore
    assert client.get("/api/sales", headers=h).json() == []
    assert client.get("/api/stock/batches", headers=h).json()[0]["qty_on_hand"] == 6


def test_restore_rejects_other_files(client, admin):
    assert client.post("/api/backup/restore", headers=admin, content=b"hello").status_code == 400


def test_backup_only_for_admin(client, admin):
    client.post("/api/users", headers=admin, json={"username": "sara", "password": "pass123", "role": "user"})
    u = login(client, "sara", "pass123")
    assert client.get("/api/backup/download", headers=u).status_code == 403
    assert client.post("/api/backup/restore", headers=u, content=b"x").status_code == 403


def test_extra_folder_gets_a_copy_and_close_day_backs_up(client, admin, setup, tmp_path):
    extra = tmp_path / "usb"
    r = client.put("/api/backup/settings", headers=admin, json={"extra_backup_dir": str(extra)})
    assert r.status_code == 200, r.text
    assert (extra / f"pharmacy-{date.today()}.db").exists()
    assert client.get("/api/backup", headers=admin).json()["extra_backup_dir"] == str(extra)
    (extra / f"pharmacy-{date.today()}.db").unlink()
    c = client.post("/api/days/close", headers=admin, json={}).json()
    assert c["backup"]["extra_path"] and (extra / f"pharmacy-{date.today()}.db").exists()
    assert client.put("/api/backup/settings", headers=admin, json={"extra_backup_dir": "relative/dir"}).status_code == 400
