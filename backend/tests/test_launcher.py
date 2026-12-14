"""The launcher restarts a server left running from before an update (see launcher.probe)."""
import io
import json

import launcher
from app.version import code_stamp


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _health(monkeypatch, body: dict):
    monkeypatch.setattr(launcher.urllib.request, "urlopen", lambda *a, **k: _Resp(json.dumps(body).encode()))


def test_probe_sees_old_and_current_server(monkeypatch):
    _health(monkeypatch, {"ok": True, "build": code_stamp()})
    assert launcher.probe() == "ours"
    _health(monkeypatch, {"ok": True, "build": "something-older"})
    assert launcher.probe() == "old"
    _health(monkeypatch, {"ok": True})  # a server from before the build stamp existed
    assert launcher.probe() == "old"
    _health(monkeypatch, {"hello": 1})
    assert launcher.probe() == "other"
