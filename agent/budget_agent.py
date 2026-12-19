"""Budget proposals: code computes every number, memory decides what is protected,
the LLM only explains. Proposals stay pending until the planner approves them.
"""

import json
import logging
import re
from datetime import date

from groq import Groq

from agent.answers import memory_text
from agent.memory_service import recall_planner_lessons
from db import budget, service
from db.budget import inr
from shared.config import AGENT_MODEL, GROQ_API_KEY

log = logging.getLogger(__name__)

PROMPT = """You write a short budget proposal for an Indian wedding planner.
Use ONLY the JSON facts. Rules:
- At most 80 words, plain sentences, no lists or headings.
- Start with what happened and how far over budget it puts the wedding (or how much the planner wants to save).
- For each protected category, say it stays and cite who said so and when, e.g. "Catering stays (Lakshmi, 14 Aug: food is non-negotiable)".
- Name the proposed cuts in plain words and the total saving.
- If a cut needs someone's OK, say whose, and that they asked for that item (with the date).
- Copy rupee amounts exactly as written in the JSON. Never compute, round, convert to lakh or invent a number.
- Do not mention past weddings; that line is added separately."""

AMOUNT = re.compile(r"(?:₹|\bRs\.?|\bINR)\s*-?([\d,]+)", re.IGNORECASE)
WORDY_AMOUNT = re.compile(r"\b(lakh|lakhs|lac|crore|crores)\b", re.IGNORECASE)


def _day(iso: str | None) -> str:
    return f"{date.fromisoformat(iso):%d %b %Y}".lstrip("0") if iso else "earlier"


def allowed_amounts(p: dict) -> set[int]:
    """Every rupee figure the explanation may contain: the ones code computed."""
    nums = [p["gap"], p["impact_total"], p["saving"], p.get("headroom", 0)]
    nums += [line["amount"] for line in p["impact"]] + [o["saving"] for o in p["options"]]
    return {abs(int(n)) for n in nums}


def amounts_ok(text: str, allowed: set[int]) -> bool:
    if WORDY_AMOUNT.search(text):
        return False
    return all(int(m.group(1).replace(",", "") or 0) in allowed for m in AMOUNT.finditer(text))


def template(p: dict) -> str:
    """The same proposal without the LLM, used when Groq fails or invents a number."""
    name, gap = p["wedding_name"], p["gap"]
    if p["kind"] == "guest_change":
        out = [f"{p['new_count']} guests (from {p['old_count']}) puts the {name} {inr(gap)} over budget."
               if gap > 0 else f"{p['new_count']} guests still fits the {name} budget."]
    else:
        out = [f"You asked where the {name} can save {inr(gap)}."]
    out += [f"{x['category'].replace('_', ' ').capitalize()} stays ({x['who']}, {_day(x['date'])})."
            for x in p["protected"]]
    if p["options"]:
        cuts = "; ".join(o["description"][0].lower() + o["description"][1:] for o in p["options"])
        out.append(f"Proposed: {cuts}. Saves {inr(p['saving'])}.")
    elif gap > 0:
        out.append("No allowed cut closes the gap without touching a protected category; "
                   "this needs a conversation with the family.")
    out += [f"{n['option']} needs {n['name']}'s OK ({n['name']} asked for the {n['item']} "
            f"on {_day(n['asked_on'])})." for n in p["needs_ok_from"]]
    return " ".join(out)


def _facts_for_llm(p: dict) -> dict:
    return {
        "wedding": p["wedding_name"],
        "change": (f"guest count {p['old_count']} -> {p['new_count']}" if p["kind"] == "guest_change"
                   else f"the planner wants to find {inr(p['gap'])} of savings (a request, not an overrun)"),
        "cost_of_change": inr(p["impact_total"]) if p["kind"] == "guest_change" else None,
        "headroom_before": inr(p["headroom"]) if p["kind"] == "guest_change" else None,
        "over_budget_by": inr(p["gap"]) if p["kind"] == "guest_change" and p["gap"] > 0 else None,
        "protected": [{"category": x["category"], "who": x["who"], "date": _day(x["date"]), "said": x["said"]}
                      for x in p["protected"]],
        "can_be_simpler": [{"category": x["category"], "who": x["who"], "date": _day(x["date"])}
                           for x in p["flexible"]],
        "proposed_cuts": [{"cut": o["description"], "saving": inr(o["saving"])} for o in p["options"]],
        "total_saving": inr(p["saving"]),
        "needs_ok_from": [{"who": n["name"], "role": n["role"], "for": n["option"],
                           "they_asked_for": n["item"], "asked_on": _day(n["asked_on"])}
                          for n in p["needs_ok_from"]],
    }


def explain(p: dict) -> str:
    if p["gap"] <= 0 or not p["options"] or not GROQ_API_KEY:
        return template(p)
    try:
        response = Groq(api_key=GROQ_API_KEY).chat.completions.create(
            model=AGENT_MODEL,
            reasoning_effort="low",
            messages=[{"role": "system", "content": PROMPT},
                      {"role": "user", "content": json.dumps(_facts_for_llm(p), ensure_ascii=False)}],
            temperature=0.2,
            max_tokens=700,
        )
        text = (response.choices[0].message.content or "").strip()
        if text and amounts_ok(text, allowed_amounts(p)) and len(text.split()) <= 110:
            return text
        log.warning("Budget explanation rejected (invented amount or too long): %r", text)
    except Exception:
        log.exception("Budget explanation failed; using the template")
    return template(p)


def lesson(p: dict) -> str | None:
    """One lesson from past weddings: Hindsight's planner-lessons bank, else the past-weddings table."""
    want = "guest" if p["kind"] == "guest_change" else None
    cats = [o["category"] for o in p["options"]]
    try:
        query = ("cost overruns after a late guest-count change" if want
                 else f"budget overruns for {', '.join(cats) or 'weddings'}")
        lines = service.lesson_lines(memory_text(recall_planner_lessons(query)))
    except Exception:
        log.warning("planner-lessons recall failed; using past_weddings numbers", exc_info=True)
        lines = []
    lines = lines or budget.history_lessons()
    for line in lines:
        if (want and want in line.lower()) or (not want and any(c in line.lower() for c in cats)):
            return line
    return next((line for line in lines if "total" in line.lower()), lines[0] if lines else None)


def propose(p: dict) -> dict:
    tip = lesson(p)
    text = explain(p) + (f"\n\nPast weddings: {tip}" if tip else "")
    return budget.save_proposal(p, text, tip)


def propose_for_guest_change(wedding_id: int, old_count: int, new_count: int) -> dict | None:
    if not budget.has_budget(wedding_id):
        return None
    return propose(budget.plan_guest_change(wedding_id, new_count, old_count))


def propose_savings(wedding_id: int, target: int) -> dict:
    return propose(budget.plan_savings(wedding_id, target))
