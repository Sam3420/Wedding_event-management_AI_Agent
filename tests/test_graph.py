import pytest

from agent import answers, fact_service, graph
from db import service


@pytest.fixture
def state(reddy):
    service.register_customer(reddy.invite_code, 111)
    return {"wedding_id": reddy.id, "wedding_name": reddy.name, "chat_id": 111, "text": "a message for the agent"}


def route(monkeypatch, category):
    monkeypatch.setattr(graph, "classify_message", lambda text, history="": category)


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

    assert graph.run_agent(state | {"text": "book it"}) == "booked for 111"
    assert received["chat"] == 111
    assert received["warning"] == (
        "A previous florist missed the delivery deadline."
    )

def test_booking_persists_shared_lesson_warning(monkeypatch, state, reddy):
    route(monkeypatch, "booking")

    lesson = (
        "Banjara Hall: confirm venue delivery access and vendor setup windows "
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

    assert graph.run_agent(state | {"text": "book it"}) == "booking saved"
    assert received["warning"] is None

def test_update_reports_change(monkeypatch, state):
    route(monkeypatch, ["update"])
    monkeypatch.setattr(fact_service, "process_message", lambda *a: [
        {"attribute": "guest_count", "value": "280", "status": "changed", "previous_value": "220"},
        {"attribute": "flowers", "value": "hydrangeas", "status": "duplicate", "previous_value": None}])
    reply = graph.run_agent(state)
    assert "updated the guest count from 220 to 280" in reply
    assert "already have that noted: flowers" in reply


def test_update_and_question_in_one_message(monkeypatch, state):
    """'What did the florist promise? also we are 300 now': save first, then answer."""
    order = []
    route(monkeypatch, ["question", "update"])
    monkeypatch.setattr(fact_service, "process_message", lambda *a: order.append("update") or [
        {"attribute": "guest_count", "value": "300", "status": "changed", "previous_value": "280"}])
    monkeypatch.setattr(answers, "answer_question", lambda wid, q, history="": order.append("answer") or "Hydrangeas.")
    reply = graph.run_agent(state)
    assert order == ["update", "answer"]
    assert reply.startswith("Got it, I've updated the guest count from 280 to 300")
    assert reply.endswith("Hydrangeas.")


@pytest.mark.parametrize("intents", [["question"], ["faq"], ["other"], "faq", []])
def test_questions_faq_and_unclear_all_get_an_answer(monkeypatch, state, intents):
    route(monkeypatch, intents)
    monkeypatch.setattr(answers, "answer_question", lambda wid, q, history="": "Hydrangeas, per the florist.")
    assert graph.run_agent(state) == "Hydrangeas, per the florist."


def test_greeting_only(monkeypatch, state):
    route(monkeypatch, ["greeting"])
    assert graph.run_agent(state).startswith("Hello!")


def test_failures_never_go_silent(monkeypatch, state):
    route(monkeypatch, ["question"])
    monkeypatch.setattr(answers, "answer_question", lambda *a: 1 / 0)
    assert graph.run_agent(state) == graph.FALLBACK

    def boom(text, history=""):
        raise RuntimeError("groq down")

    monkeypatch.setattr(graph, "classify_message", boom)  # classifier down: still tries to answer
    monkeypatch.setattr(answers, "answer_question", lambda *a: "answered anyway")
    assert graph.run_agent(state) == "answered anyway"


def test_failed_answer_keeps_the_update_reply(monkeypatch, state):
    route(monkeypatch, ["update", "question"])
    monkeypatch.setattr(fact_service, "process_message", lambda *a: [
        {"attribute": "guest_count", "value": "300", "status": "new", "previous_value": None}])
    monkeypatch.setattr(answers, "answer_question", lambda *a: 1 / 0)
    reply = graph.run_agent(state)
    assert reply.startswith("Noted: guest count, 300.") and reply.endswith(graph.FALLBACK)


def test_question_syncs_pending_memories_first(monkeypatch, state):
    from agent import fact_service
    from db.models import MemoryOutbox

    route(monkeypatch, "question")
    stored = []
    monkeypatch.setattr(fact_service, "remember", lambda **kw: stored.append(kw["text"]))
    monkeypatch.setattr(answers, "answer_question", lambda wid, q, history="": f"answered after {len(stored)} sync")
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
    monkeypatch.setattr(answers, "answer_question", lambda wid, q, history="": "still answered")
    service.record_fact(state["wedding_id"], "bride", "constraint", "No lilies", "chat")
    assert graph.run_agent(state) == "still answered"
