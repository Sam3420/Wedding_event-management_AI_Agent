import pytest

from agent import answers, graph
from db import service


@pytest.fixture
def state(reddy):
    service.register_customer(reddy.invite_code, 111)
    return {"wedding_id": reddy.id, "wedding_name": reddy.name, "chat_id": 111}


def test_small_talk_skips_the_llm(monkeypatch, state):
    def no_llm(*a, **kw):
        raise AssertionError("classifier should not be called")

    monkeypatch.setattr(graph, "classify_message", no_llm)
    assert graph.run_agent(state | {"text": "Hi!"}).startswith("Hello!")
    assert graph.run_agent(state | {"text": "thank you so much"}).startswith("You're welcome")


def test_turns_are_saved_and_fed_back_capped(monkeypatch, state, reddy, sharma):
    seen = []
    monkeypatch.setattr(graph, "classify_message", lambda text, history="": ["question"])
    monkeypatch.setattr(answers, "answer_question",
                        lambda wid, q, history="": seen.append(history) or f"answer to {q}")
    service.register_customer(sharma.invite_code, 333)
    graph.run_agent({"wedding_id": sharma.id, "wedding_name": "S", "chat_id": 333, "text": "other family"})
    for i in range(5):
        graph.run_agent(state | {"text": f"q{i} " + "x" * 300})
    last = seen[-1].splitlines()
    assert len(last) == graph.HISTORY_TURNS
    assert last[0].startswith("Customer: q1") and last[-1].startswith("Assistant: answer to q3")
    assert all(len(line) <= len("Assistant: ") + graph.HISTORY_CHARS for line in last)
    assert "other family" not in seen[-1]  # never another chat's history


def test_booking_follow_up_completes_the_request(monkeypatch, state, reddy):
    monkeypatch.setattr(graph, "classify_message", lambda text, history="": ["booking"])
    first = graph.run_agent(state | {"text": "Book Banjara Hall on 14 Jan"})
    assert first.startswith(graph.ASKED_FOR_BOOKING_DETAILS)
    second = graph.run_agent(state | {"text": "evening"})
    assert second.startswith("Request saved: Banjara Hall on 14 Jan evening")
    assert service.bookings(reddy.id, "pending")[0]["slot"] == "evening"


def test_wrap_up_deletes_chat_history(state, reddy):
    service.add_chat_message(reddy.id, 111, "customer", "private")
    service.complete_wedding(reddy.id)
    assert service.recent_chat(reddy.id, 111) == []


def test_booking_details_add_up_over_several_messages(monkeypatch, state, reddy):
    """The real chat: 'Book lens and light on 19th Jan' -> 'Morning' -> '19th'."""
    from db import database
    from db.models import Resource

    with database.session() as s:
        s.add(Resource(type="photographer", name="Lens & Light"))
        s.commit()
    monkeypatch.setattr(graph, "classify_message", lambda text, history="": ["booking"])
    first = graph.run_agent(state | {"text": "Book lens and light"})
    assert first.startswith(graph.ASKED_FOR_BOOKING_DETAILS) and "Lens & Light" in first
    second = graph.run_agent(state | {"text": "Morning"})
    assert "the date" in second and "So far I have: Lens & Light, morning" in second
    third = graph.run_agent(state | {"text": "19th"})  # wedding month (Jan) assumed
    assert third.startswith("Request saved: Lens & Light on 19 Jan morning")
