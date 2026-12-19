import pytest

from agent import answers, fact_service, graph
from db import service


@pytest.fixture
def state(reddy):
    service.register_customer(reddy.invite_code, 111)
    return {"wedding_id": reddy.id, "wedding_name": reddy.name, "chat_id": 111, "text": "hi"}


def route(monkeypatch, category):
    monkeypatch.setattr(graph, "classify_message", lambda text: category)


def test_booking_goes_to_db(monkeypatch, state):
    route(monkeypatch, "booking")
    received = {}

    monkeypatch.setattr(
        graph, "recall_lessons",
        lambda query: "A previous florist missed the delivery deadline."
    )

    def fake_booking(chat, text, lesson_warning=None):
        received["chat"] = chat
        received["warning"] = lesson_warning
        return f"booked for {chat}"

    monkeypatch.setattr(service, "handle_booking_message", fake_booking)

    assert graph.run_agent(state) == "booked for 111"
    assert received["chat"] == 111
    assert received["warning"] == (
        "A previous florist missed the delivery deadline."
    )

def test_booking_persists_shared_lesson_warning(monkeypatch, state, reddy):
    route(monkeypatch, "booking")

    lesson = (
        "Confirm venue delivery access and vendor setup windows "
        "in writing before approving a booking."
    )
    monkeypatch.setattr(graph, "recall_lessons", lambda query: lesson)

    reply = graph.run_agent(
        state | {
            "text": "Please book Banjara Hall on 14 Jan evening."
        }
    )

    assert "Request saved" in reply
    assert "pending" in reply

    bookings = service.bookings(reddy.id, status="pending")
    assert len(bookings) == 1
    assert bookings[0]["resource"] == "Banjara Hall"
    assert bookings[0]["lesson_warning"] == lesson
    
def test_booking_continues_when_shared_memory_is_unavailable(
    monkeypatch, state
):
    route(monkeypatch, "booking")

    def recall_fails(query):
        raise RuntimeError("Hindsight unavailable")

    received = {}

    def fake_booking(chat, text, lesson_warning=None):
        received["warning"] = lesson_warning
        return "booking saved"

    monkeypatch.setattr(graph, "recall_lessons", recall_fails)
    monkeypatch.setattr(service, "handle_booking_message", fake_booking)

    assert graph.run_agent(state) == "booking saved"
    assert received["warning"] is None

def test_update_reports_change(monkeypatch, state):
    route(monkeypatch, "update")
    monkeypatch.setattr(fact_service, "process_message", lambda *a: [
        {"attribute": "guest_count", "value": "280", "status": "changed", "previous_value": "220"},
        {"attribute": "flowers", "value": "hydrangeas", "status": "duplicate", "previous_value": None}])
    reply = graph.run_agent(state)
    assert "guest count: 220 → 280" in reply and "Already noted: flowers" in reply


def test_question_and_unknown_category(monkeypatch, state):
    route(monkeypatch, "question")
    monkeypatch.setattr(answers, "answer_question", lambda wid, q: "Hydrangeas, per the florist.")
    assert graph.run_agent(state) == "Hydrangeas, per the florist."
    route(monkeypatch, "nonsense")
    assert "I can help with" in graph.run_agent(state)


def test_faq_picks_the_matching_entry(monkeypatch, reddy, state):
    route(monkeypatch, "faq")
    with service.database.session() as s:
        w = s.get(service.Wedding, reddy.id)
        w.faq = {"sangeet": "7 pm, 14 Jan", "dress code": "pastels"}
        s.add(w)
        s.commit()
    assert graph.run_agent(state | {"text": "When is the sangeet?"}) == "• Sangeet: 7 pm, 14 Jan"


def test_failures_never_go_silent(monkeypatch, state):
    route(monkeypatch, "question")
    monkeypatch.setattr(answers, "answer_question", lambda *a: 1 / 0)
    assert graph.run_agent(state) == graph.FALLBACK

    def boom(text):
        raise RuntimeError("groq down")

    monkeypatch.setattr(graph, "classify_message", boom)  # classifier down: generic help reply
    assert "I can help with" in graph.run_agent(state)


def test_question_syncs_pending_memories_first(monkeypatch, state):
    from agent import fact_service
    from db.models import MemoryOutbox

    route(monkeypatch, "question")
    stored = []
    monkeypatch.setattr(fact_service, "remember", lambda **kw: stored.append(kw["text"]))
    monkeypatch.setattr(answers, "answer_question", lambda wid, q: f"answered after {len(stored)} sync")
    service.record_fact(state["wedding_id"], "Petal Studio", "promise", "Hydrangeas, no lilies", "voice note")
    assert graph.run_agent(state) == "answered after 1 sync"
    assert "Hydrangeas, no lilies" in stored[0]
    with service.database.session() as s:
        assert {o.status for o in s.exec(service.select(MemoryOutbox))} == {"synced"}


def test_question_answers_even_if_sync_fails(monkeypatch, state):
    from agent import fact_service

    route(monkeypatch, "question")

    def down(**kw):
        raise RuntimeError("hindsight down")

    monkeypatch.setattr(fact_service, "remember", down)
    monkeypatch.setattr(answers, "answer_question", lambda wid, q: "still answered")
    service.record_fact(state["wedding_id"], "bride", "constraint", "No lilies", "chat")
    assert graph.run_agent(state) == "still answered"
