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
    assert by_name["Petal Studio"].startswith("Petal Studio substituted lilies")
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


class FakeClient:
    def __init__(self, text):
        self.text, self.deleted, self.retained = text, False, []

    def reflect(self, **kw):
        return {"text": self.text}

    def create_bank(self, **kw):
        pass

    def retain(self, **kw):
        self.retained.append(kw["content"])

    def delete_bank(self, **kw):
        self.deleted = True

    def close(self):
        pass


@pytest.mark.parametrize("reply", ["I'm sorry, but I don't have any information to provide.", ""])
def test_wrap_up_keeps_memory_when_reflect_gives_no_lessons(monkeypatch, reply):
    fake = FakeClient(reply)
    monkeypatch.setattr(memory_service, "get_client", lambda: fake)
    with pytest.raises(ValueError):
        memory_service.wrap_up(1)
    assert not fake.deleted and fake.retained == []


def test_wrap_up_saves_lesson_lines_then_deletes(monkeypatch):
    fake = FakeClient("Here are the lessons:\n- Petal Studio substituted lilies.\n* Book caterers early.")
    monkeypatch.setattr(memory_service, "get_client", lambda: fake)
    out = memory_service.wrap_up(1)
    assert out["lessons"] == "- Petal Studio substituted lilies.\n- Book caterers early."
    assert fake.retained == [out["lessons"]] and fake.deleted


def test_lesson_about_vendor_type_when_name_is_missing():
    from db.service import _lessons_about

    lessons = "- A florist invoiced lilies despite promising hydrangeas.\n- Book caterers early."
    assert _lessons_about("Petal Studio", lessons, "florist") == "A florist invoiced lilies despite promising hydrangeas."
    assert _lessons_about("Petal Studio", "- Petal Studio was late.\n- A florist was rude.", "florist") == "Petal Studio was late."
    assert _lessons_about("Lens & Light", lessons, "photographer") == ""


def test_lesson_lines_are_cleaned():
    raw = ("- - Petal Studio invoiced lilies.\n"
           "- Plan backups. (Anonymised lessons from a completed wedding, 2026-12-19T08:51:35+00:00)")
    assert service.lesson_lines(raw) == ["Petal Studio invoiced lilies.", "Plan backups."]
