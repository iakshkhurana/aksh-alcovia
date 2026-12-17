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
