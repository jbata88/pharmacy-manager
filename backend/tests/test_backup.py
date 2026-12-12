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


def _clear_backups():
    import shutil
    from app import config
    shutil.rmtree(config.BACKUP_DIR, ignore_errors=True)


def test_nightly_backup_made_when_due_and_catches_up(client, admin, setup, monkeypatch):
    """daily_backup is what the background job runs every 30 s: the first run after 00:00, or after the
    laptop wakes / the app starts again, makes the day's backup; later runs do nothing."""
    from app import backup, config
    _clear_backups()
    buy(client, admin, setup, "N1", date.today() + timedelta(days=400), qty=2)
    r = backup.daily_backup()
    assert r and r["path"].endswith(f"pharmacy-{date.today()}.db")
    assert backup.daily_backup() is None  # already done today
    st = client.get("/api/backup", headers=admin).json()["status"]
    assert st["last_ok_kind"] == "automatic" and st["warning"] is None
    assert st["next_at"].endswith("T00:00:00")

    # Next day (laptop was off at midnight): the first check makes the missed backup.
    tomorrow = date.today() + timedelta(days=1)

    class D(date):
        @classmethod
        def today(cls):
            return tomorrow
    monkeypatch.setattr(backup, "date", D)
    r = backup.daily_backup()
    assert r and (config.BACKUP_DIR / f"pharmacy-{tomorrow}.db").exists()


def test_scheduler_thread_runs_the_check(client, monkeypatch):
    from app import backup
    calls = []
    monkeypatch.setattr(backup, "daily_backup", lambda: calls.append(1))
    monkeypatch.setattr(backup, "CHECK_EVERY_S", 0.05)
    s = backup.Scheduler()
    s.start()
    import time
    time.sleep(0.3)
    s.stop()
    assert len(calls) >= 2


def test_old_backups_pruned(client):
    from app import backup, config
    _clear_backups()
    config.BACKUP_DIR.mkdir(parents=True)
    for i in range(35):
        (config.BACKUP_DIR / f"pharmacy-2026-01-{i + 1:02d}.db").write_bytes(b"x")
    backup.backup_now(kind="automatic")
    left = sorted(p.name for p in config.BACKUP_DIR.glob("pharmacy-*.db"))
    assert len(left) == backup.KEEP and left[-1] == f"pharmacy-{date.today()}.db"


def test_failed_backup_shows_warning_and_unavailable_extra_folder_is_retried(client, admin, tmp_path, monkeypatch):
    from app import backup, config
    _clear_backups()
    monkeypatch.setattr(backup, "_copy_db", lambda s, d: (_ for _ in ()).throw(OSError(28, "No space left on device")))
    r = client.post("/api/backup", headers=admin)
    assert r.status_code == 500 and "No space" in r.json()["detail"]
    st = client.get("/api/backup/status", headers=admin).json()
    assert "No space" in st["warning"]
    monkeypatch.undo()

    # Second folder missing (USB unplugged): local backup is fine, copy is retried later.
    usb = tmp_path / "usb"
    client.put("/api/backup/settings", headers=admin, json={"extra_backup_dir": str(usb)})
    import shutil
    shutil.rmtree(usb)
    usb.write_text("not a folder")  # makes the copy fail
    (config.BACKUP_DIR / f"pharmacy-{date.today()}.db").unlink()
    r = backup.daily_backup()
    assert r["path"] and r["extra_error"]
    st = client.get("/api/backup/status", headers=admin).json()
    assert st["last_error"] is None and "will try again" in st["warning"]
    assert backup.daily_backup() is None  # not retried within 15 minutes
    usb.unlink()
    st_file = backup._status_file()
    import json
    j = json.loads(st_file.read_text())
    j["extra_error_at"] = "2000-01-01T00:00:00"
    st_file.write_text(json.dumps(j))
    r = backup.daily_backup()
    assert r["extra_path"] and (usb / f"pharmacy-{date.today()}.db").exists()
    assert client.get("/api/backup/status", headers=admin).json()["warning"] is None
