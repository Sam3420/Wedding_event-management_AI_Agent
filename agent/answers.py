"""Answers to customer questions, from this wedding's memory only."""

import re

from groq import Groq

from agent.memory_service import recall_for
from shared.config import GROQ_API_KEY

NO_MEMORY = "I don't have that on record yet. I'll check with your planner and get back to you."

ANSWER_PROMPT = """
You answer a family's question for their Indian wedding planner.
Use ONLY the supplied wedding memories. Never invent names, dates, prices or promises.
Mention where a fact came from and when, if the memory says so.
If the memories do not answer the question, reply exactly:
"{no_memory}"
Keep it to two or three short sentences.
""".format(no_memory=NO_MEMORY)


def memory_text(result) -> str:
    """Hindsight's RecallResponse as plain lines; anything else as its string form."""
    items = getattr(result, "results", None)
    if items is None:
        return str(result or "").strip()
    lines = []
    for r in items:
        when = getattr(r, "occurred_start", None) or getattr(r, "mentioned_at", None)
        ctx = getattr(r, "context", None)
        meta = ", ".join(str(x) for x in (ctx, when) if x)
        lines.append(f"- {r.text}" + (f" ({meta})" if meta else ""))
    return "\n".join(lines)


def answer_question(wedding_id: int, question: str) -> str:
    memories = memory_text(recall_for(wedding_id, question))
    if not memories:
        return NO_MEMORY
    if not GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY is missing")
    response = Groq(api_key=GROQ_API_KEY).chat.completions.create(
        model="openai/gpt-oss-120b",
        messages=[
            {"role": "system", "content": ANSWER_PROMPT},
            {"role": "user", "content": f"Question: {question}\n\nWedding memories:\n{memories}"},
        ],
        temperature=0,
    )
    return (response.choices[0].message.content or "").strip() or NO_MEMORY


def pick_faq(faq: dict, text: str) -> str:
    """The FAQ entries whose key words appear in the message; all of them if none match."""
    words = set(re.findall(r"[a-z]+", text.lower()))
    hits = {k: v for k, v in faq.items() if words & set(re.findall(r"[a-z]+", k.lower()))}
    chosen = hits or faq
    lines = [f"• {k.replace('_', ' ').title()}: {v}" for k, v in chosen.items()]
    return ("Here is what I have:\n" if not hits else "") + "\n".join(lines)
