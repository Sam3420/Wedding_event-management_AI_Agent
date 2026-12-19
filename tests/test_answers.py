from types import SimpleNamespace as NS

from agent import answers


def test_pick_faq_matches_or_lists_all():
    faq = {"sangeet": "7 pm", "dress_code": "pastels"}
    assert answers.pick_faq(faq, "What is the dress code?") == "• Dress Code: pastels"
    assert "Sangeet" in answers.pick_faq(faq, "tell me everything") and "Dress Code" in answers.pick_faq(faq, "x")


def test_memory_text_shapes():
    r = NS(results=[NS(text="Bride hates lilies", context="Source: chat", occurred_start=None,
                       mentioned_at="2026-08-20")])
    assert answers.memory_text(r) == "- Bride hates lilies (Source: chat, 2026-08-20)"
    assert answers.memory_text(NS(results=[])) == ""
    assert answers.memory_text("plain") == "plain"


def test_answer_uses_only_memories(monkeypatch):
    seen = {}

    class FakeGroq:
        def __init__(self, api_key):
            self.chat = NS(completions=NS(create=self.create))

        def create(self, **kw):
            seen["prompt"] = kw["messages"][1]["content"]
            return NS(choices=[NS(message=NS(content="Hydrangeas."))])

    monkeypatch.setattr(answers, "Groq", FakeGroq)
    monkeypatch.setattr(answers, "GROQ_API_KEY", "k")
    monkeypatch.setattr(answers, "recall_for", lambda wid, q: NS(results=[
        NS(text="Florist promised hydrangeas", context=None, occurred_start=None, mentioned_at=None)]))
    assert answers.answer_question(1, "flowers?") == "Hydrangeas."
    assert "Florist promised hydrangeas" in seen["prompt"]

    monkeypatch.setattr(answers, "recall_for", lambda wid, q: NS(results=[]))
    assert answers.answer_question(1, "flowers?") == answers.NO_MEMORY  # no LLM call on empty memory


def fake_groq(content, seen):
    class FakeGroq:
        def __init__(self, api_key):
            self.chat = NS(completions=NS(create=self.create))

        def create(self, **kw):
            seen.append(kw["messages"][-1]["content"])
            return NS(choices=[NS(message=NS(content=content))])
    return FakeGroq


def test_answer_uses_stored_facts_when_hindsight_is_down(monkeypatch, reddy):
    from db import service

    service.record_fact(reddy.id, "Reddy wedding", "guest_count", "220", "planner form")
    service.record_fact(reddy.id, "Reddy wedding", "guest_count", "300", "Telegram")
    service.record_fact(reddy.id, "Petal Studio", "promise", "Hydrangeas instead of lilies", "voice note, 2026-09-12")
    seen = []
    monkeypatch.setattr(answers, "Groq", fake_groq("You have 300 guests.", seen))
    monkeypatch.setattr(answers, "GROQ_API_KEY", "k")
    # recall_for is blocked by conftest, i.e. Hindsight is down
    assert answers.answer_question(reddy.id, "How many guests do we have?") == "You have 300 guests."
    assert "guest count: 300" in seen[0] and "guest count: 220" not in seen[0]  # only the live value
    assert "Hydrangeas instead of lilies (source: voice note, 2026-09-12)" in seen[0]


def test_classifier_reads_every_intent(monkeypatch):
    from agent import classifier

    monkeypatch.setattr(classifier, "GROQ_API_KEY", "k")
    for content, expected in [('{"intents": ["update", "question"]}', ["update", "question"]),
                              ('{"category": "booking"}', ["booking"]),  # older single-label shape
                              ('{"intents": ["dance"]}', ["other"]),
                              ("not json", ["other"])]:
        monkeypatch.setattr(classifier, "Groq", fake_groq(content, []))
        assert classifier.classify_message("hi") == expected
