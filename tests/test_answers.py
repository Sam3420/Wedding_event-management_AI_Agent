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
