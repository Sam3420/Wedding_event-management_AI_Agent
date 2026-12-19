import json
from types import SimpleNamespace as NS

import pytest

from agent import fact_service, graph, memory_check
from conflicts.engine import run_conflict_checks
from db import service


def fake_groq(payload, seen=None):
    class FakeGroq:
        def __init__(self, api_key):
            self.chat = NS(completions=NS(create=self.create))

        def create(self, **kw):
            if seen is not None:
                seen.append(kw["messages"][-1]["content"])
            return NS(choices=[NS(message=NS(content=json.dumps(payload)))])
    return FakeGroq


PROMISE = ("Petal Studio invoice lists white lilies, but Petal Studio promised hydrangeas instead "
           "of lilies (voice note from florist, 12 Sep 2026).")


@pytest.fixture
def judge(monkeypatch, reddy):
    service.record_fact(reddy.id, "Petal Studio", "promise", "Hydrangeas instead of lilies", "voice note")
    monkeypatch.setattr(memory_check, "GROQ_API_KEY", "k")
    stored = []
    monkeypatch.setattr(memory_check, "remember", lambda wid, text, **kw: stored.append(text))
    return stored


def test_contradiction_becomes_one_open_conflict(monkeypatch, reddy, judge):
    seen = []
    monkeypatch.setattr(memory_check, "Groq", fake_groq(
        {"conflicts": [{"type": "broken_promise", "details": PROMISE}]}, seen))
    opened = memory_check.review(reddy.id, "Mandap flowers: white lilies", "Petal Studio invoice")
    assert [c["type"] for c in opened] == ["broken_promise"]
    assert "Hydrangeas instead of lilies (source: voice note" in seen[0]  # judged against memory
    assert judge and "broken promise" in judge[0]  # stored in Hindsight for the wrap-up
    assert memory_check.review(reddy.id, "again", "x") == []  # same conflict: no duplicate
    run_conflict_checks(reddy.id)  # rule re-check must not close it
    assert [c["details"] for c in service.top_conflicts(reddy.id)] == [PROMISE]


def test_no_conflict_and_bad_output(monkeypatch, reddy, judge):
    monkeypatch.setattr(memory_check, "Groq", fake_groq({"conflicts": [
        {"type": "made_up", "details": "x"}, {"type": "family_conflict", "details": " "}, "junk"]}))
    assert memory_check.review(reddy.id, "roses too", "chat") == []

    def down(**kw):
        raise RuntimeError("groq down")
    monkeypatch.setattr(memory_check, "Groq", lambda api_key: NS(chat=NS(completions=NS(create=down))))
    assert memory_check.review(reddy.id, "roses too", "chat") == []
    assert service.top_conflicts(reddy.id) == []


def test_update_reply_flags_family_conflict(monkeypatch, reddy):
    service.register_customer(reddy.invite_code, 111)
    monkeypatch.setattr(graph, "classify_message", lambda text, history="": ["update"])
    monkeypatch.setattr(fact_service, "process_message", lambda *a: [
        {"attribute": "menu", "value": "non-veg counter", "status": "new", "previous_value": None}])
    monkeypatch.setattr(memory_check, "review", lambda wid, text, source: [
        {"type": "family_conflict", "details": "The bride's mother asked for a fully vegetarian menu (2 Oct)."}])
    reply = graph.run_agent({"wedding_id": reddy.id, "wedding_name": reddy.name, "chat_id": 111,
                             "text": "Please add a non-veg counter"})
    assert reply.startswith("Noted: menu, non-veg counter.")
    assert "Heads up: The bride's mother asked for a fully vegetarian menu" in reply


def test_misclassified_booking_falls_back_to_update(monkeypatch, reddy):
    service.register_customer(reddy.invite_code, 111)
    monkeypatch.setattr(graph, "classify_message", lambda text, history="": ["booking"])
    monkeypatch.setattr(fact_service, "process_message", lambda *a: [
        {"attribute": "menu", "value": "non-veg counter", "status": "new", "previous_value": None}])
    monkeypatch.setattr(memory_check, "review", lambda *a: [])
    st = {"wedding_id": reddy.id, "wedding_name": reddy.name, "chat_id": 111}
    assert graph.run_agent(st | {"text": "Please add a non-veg counter at the reception"}).startswith("Noted: menu")
    # real booking wording still asks for the missing details
    assert graph.run_agent(st | {"text": "I want to book a hall"}).startswith(graph.ASKED_FOR_BOOKING_DETAILS)
