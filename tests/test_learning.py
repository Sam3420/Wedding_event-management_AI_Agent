from datetime import date

import pytest
from fastapi.testclient import TestClient

from agent import fact_service, memory_check, memory_service
from api.main import app
from db import database, service
from db.models import Resource

LESSONS = ("- Petal Studio substituted lilies despite a written promise; confirm flowers in writing.\n"
           "- Book caterers 3 months ahead in wedding season.")


@pytest.fixture
def client():
    return TestClient(app)


def test_booking_gets_only_the_lesson_about_that_vendor(reddy):
    with database.session() as s:
        s.add(Resource(type="florist", name="Petal Studio"))
        s.commit()
    service.register_customer(reddy.invite_code, 111)
    service.handle_booking_message(111, "Book Petal Studio on 19 Jan morning", lesson_warning=LESSONS)
    service.handle_booking_message(111, "Book Banjara Hall on 19 Jan morning", lesson_warning=LESSONS)
    by_name = {b["resource"]: b["lesson_warning"] for b in service.bookings(reddy.id, "pending")}
    assert by_name["Petal Studio"].startswith("- Petal Studio substituted lilies")
    assert "caterers" not in by_name["Petal Studio"]
    assert by_name["Banjara Hall"] is None


def test_notes_endpoint_remembers_then_reviews(client, monkeypatch, reddy):
    calls = []
    monkeypatch.setattr(fact_service, "process_message", lambda wid, name, text, src: calls.append(src) or [])
    monkeypatch.setattr(memory_check, "review", lambda wid, text, src: [{"type": "broken_promise"}])
    r = client.post(f"/weddings/{reddy.id}/notes", json={"text": "white lilies", "source": "Petal Studio invoice"})
    assert r.status_code == 200 and r.json()["conflicts"] == [{"type": "broken_promise"}]
    assert calls[0] == f"Petal Studio invoice, {date.today():%Y-%m-%d}"
    assert client.post("/weddings/99/notes", json={"text": "x"}).status_code == 404
    assert client.post(f"/weddings/{reddy.id}/notes", json={"text": " "}).status_code == 422


def test_lessons_endpoint(client, monkeypatch):
    assert client.get("/lessons").json() == []  # Hindsight blocked in tests
    monkeypatch.setattr(memory_service, "recall_lessons", lambda q: LESSONS)
    assert client.get("/lessons").json()[0].startswith("Petal Studio substituted lilies")


def test_wrap_up_returns_the_lessons(client, monkeypatch, sharma):
    monkeypatch.setattr(memory_service, "wrap_up", lambda wid: {"lessons": LESSONS})
    assert client.post(f"/weddings/{sharma.id}/wrap-up").json()["lessons"] == LESSONS
