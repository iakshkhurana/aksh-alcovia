import pytest
from fastapi.testclient import TestClient

from app import store
from app.main import app


@pytest.fixture(autouse=True)
def clean_state(tmp_path, monkeypatch):
    """Every test starts from the original data with an empty, private action log."""
    monkeypatch.setattr(store, "LOG", tmp_path / "actions_log.jsonl")
    store.reset()


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def call(client):
    """call("list_sessions", "ST001", "teen", student_id="ST001") -> parsed JSON response."""
    def _call(tool, caller_id, role, **args):
        body = {"caller_id": caller_id, "role": role, "args": args}
        resp = client.post(f"/tools/{tool}", json=body)
        assert resp.status_code == 200
        return resp.json()
    return _call


def data(resp):
    assert resp["ok"] is True, resp
    return resp["data"]


def error(resp):
    assert resp["ok"] is False, resp
    return resp["error"]["code"]
