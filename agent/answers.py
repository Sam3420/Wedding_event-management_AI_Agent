"""Answers to customer questions, from this wedding's own records and memory only."""

import logging
import re

from groq import Groq

from agent.memory_service import recall_for
from db import service
from shared.config import AGENT_MODEL, GROQ_API_KEY

log = logging.getLogger(__name__)

NO_MEMORY = "I don't have that on record yet. I'll check with your planner and get back to you."

ANSWER_PROMPT = """
You are the friendly assistant of an Indian wedding planner, chatting with the
family on Telegram. Answer their question warmly and naturally, like a helpful
person would, in one to three short sentences.

Use ONLY the wedding records below. Never invent names, dates, prices or promises.
- "Current facts" are the latest confirmed values; trust them over older memories.
- When you state a promise or decision, say who made it and when, if the record says so.
- If the records answer only part of the question, answer that part and say the
  planner will confirm the rest.
- The recent conversation only tells you what the question refers to
  (e.g. "and when was that?"); it is not a source of facts.
- If they don't answer it at all, reply exactly: "{no_memory}"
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


def wedding_context(wedding_id: int, question: str) -> str:
    """What the agent knows: live facts and FAQ from SQLite, plus Hindsight recall when it works."""
    parts = []
    facts = service.live_facts(wedding_id)
    if facts:
        parts.append("Current facts:\n" + "\n".join(
            f"- {f['entity']} / {f['attribute'].replace('_', ' ')}: {f['value']} (source: {f['source']})"
            for f in facts))
    faq = service.get_wedding_faq(wedding_id)
    if faq:
        parts.append("Wedding FAQ:\n" + "\n".join(f"- {k}: {v}" for k, v in faq.items()))
    try:  # memory adds older context; the records above still answer if Hindsight is down
        memories = memory_text(recall_for(wedding_id, question))
        if memories:
            parts.append("Older memories:\n" + memories)
    except Exception:
        log.warning("Hindsight recall failed; answering from stored facts only", exc_info=True)
    return "\n\n".join(parts)


def answer_question(wedding_id: int, question: str, history: str = "") -> str:
    context = wedding_context(wedding_id, question)
    if not context:
        return NO_MEMORY
    if not GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY is missing")
    response = Groq(api_key=GROQ_API_KEY).chat.completions.create(
        model=AGENT_MODEL,
        reasoning_effort="low",  # gpt-oss: reasoning tokens count toward the 8k/min limit
        messages=[
            {"role": "system", "content": ANSWER_PROMPT},
            {"role": "user", "content": (f"Recent conversation:\n{history}\n\n" if history else "")
                + f"Question: {question}\n\nWedding records:\n{context}"},
        ],
        temperature=0.2,
    )
    return (response.choices[0].message.content or "").strip() or NO_MEMORY


def pick_faq(faq: dict, text: str) -> str:
    """The FAQ entries whose key words appear in the message; all of them if none match."""
    words = set(re.findall(r"[a-z]+", text.lower()))
    hits = {k: v for k, v in faq.items() if words & set(re.findall(r"[a-z]+", k.lower()))}
    chosen = hits or faq
    lines = [f"• {k.replace('_', ' ').title()}: {v}" for k, v in chosen.items()]
    return ("Here is what I have:\n" if not hits else "") + "\n".join(lines)
