import pytest
from fastapi.testclient import TestClient

from agent import memory_service
from api.main import app
from db import service


@pytest.fixture
def client():
    return TestClient(app)  # no lifespan: keeps the test engine and skips the reminder loop


def status(wid):
    return next(w["status"] for w in service.list_weddings() if w["id"] == wid)


def test_wrap_up_marks_completed_once(client, monkeypatch, sharma):
    calls = []
    monkeypatch.setattr(memory_service, "wrap_up", lambda wid: calls.append(wid))
    assert client.post(f"/weddings/{sharma.id}/wrap-up").status_code == 200
    assert status(sharma.id) == "completed" and calls == [sharma.id]
    assert client.post(f"/weddings/{sharma.id}/wrap-up").status_code == 409
    assert client.post("/weddings/99/wrap-up").status_code == 404


def test_failed_wrap_up_keeps_wedding_active(client, monkeypatch, reddy):
    def boom(wid):
        raise ValueError("no reflection")

    monkeypatch.setattr(memory_service, "wrap_up", boom)
    assert client.post(f"/weddings/{reddy.id}/wrap-up").status_code == 502
    assert status(reddy.id) == "active"
