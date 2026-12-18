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
    monkeypatch.setattr(service, "handle_booking_message", lambda chat, text: f"booked for {chat}")
    assert graph.run_agent(state) == "booked for 111"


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
