"""The customer-message agent: find every intent, then run a LangGraph node for each.

A message like "what did the florist promise? also we're 300 guests now" runs
`update` first (so the answer sees the new value), then `question`.
"""

import logging
import re
import threading
from datetime import date
from typing import TypedDict
from agent.memory_service import recall_lessons
from agent.answers import memory_text
from langgraph.graph import END, START, StateGraph

from agent import answers, budget_agent, fact_service, memory_check
from agent.classifier import classify_message
from db import service

log = logging.getLogger(__name__)

# conflicts/engine.py already checks these against bookings; no need to spend an LLM call
RULE_CHECKED = {"guest_count", "budget", "date"}

FALLBACK = "Sorry, I couldn't handle that just now. Your planner will follow up with you."


class AgentState(TypedDict, total=False):
    wedding_id: int
    wedding_name: str
    chat_id: int
    text: str
    source: str
    intents: list[str]
    history: list[dict]  # recent turns of this chat, oldest first: {"role", "text"}
    reply: str


HISTORY_TURNS = 6  # 3 back-and-forths
HISTORY_CHARS = 160  # per message, to keep Groq tokens low

# whole message is only a greeting or thanks: answer without an LLM call
SMALL_TALK = re.compile(
    r"^\W*(hi+|hello|hey+|hii+|namaste|good (morning|afternoon|evening|night)|"
    r"(thanks|thank you|thank u|thx|ty)( (so|very) much)?|ok(ay)?|cool|great)"
    r"( there| ji| everyone)?\W*$", re.IGNORECASE)
THANKS = re.compile(r"\b(thanks|thank|thx|ty)\b", re.IGNORECASE)
ASKED_FOR_BOOKING_DETAILS = "To book, please tell me"
TENTATIVE = re.compile(r"\b(maybe|may be|might|probably|possibly|perhaps|not sure|could be)\b",
                       re.IGNORECASE)
BOOKING_WORDS = re.compile(r"\b(book|booking|reserve|reservation|slot|cancel|reschedule)\b", re.IGNORECASE)


def history_text(state: AgentState) -> str:
    return "\n".join(
        f"{'Customer' if m['role'] == 'customer' else 'Assistant'}: {m['text'][:HISTORY_CHARS]}"
        for m in state.get("history") or [])


def classify(state: AgentState) -> dict:
    if SMALL_TALK.match(state["text"]):
        return {"intents": ["greeting"]}
    found = classify_message(state["text"], history_text(state))
    found = [found] if isinstance(found, str) else list(found)
    # faq and unclear messages are answered from the wedding records like any question
    intents = ["question" if i in ("faq", "other") else i for i in found]
    return {"intents": intents or ["question"]}


def booking(state: AgentState) -> dict:
    warning = None

    try:
        lessons = recall_lessons(state["text"])
        warning = memory_text(lessons).strip() or None
    except Exception:
        log.exception("Shared lesson recall failed during booking")

    history = state.get("history") or []
    # "evening" answering "To book, please tell me ...": add every message of the
    # request it completes, so details given across several messages add up
    parts, i = [state["text"]], len(history) - 1
    while i >= 1 and history[i]["role"] == "assistant" \
            and history[i]["text"].startswith(ASKED_FOR_BOOKING_DETAILS) \
            and history[i - 1]["role"] == "customer":
        parts.insert(0, history[i - 1]["text"])
        i -= 2
    text = " ".join(parts)
    if len(parts) == 1 and not BOOKING_WORDS.search(text) and not service.mentions_booking_detail(
            state["chat_id"], text):
        return update(state)  # the classifier called it a booking, but nothing in it is bookable

    return {
        "reply": service.handle_booking_message(
            state["chat_id"],
            text,
            lesson_warning=warning,
        )
    }


def _label(attribute: str) -> str:
    return attribute.replace("_", " ")


def update(state: AgentState) -> dict:
    source = state.get("source") or f"Telegram, {date.today():%Y-%m-%d}"
    tentative = bool(TENTATIVE.search(state["text"])) or not service.can_confirm_changes(state.get("chat_id"))
    results = fact_service.process_message(
        state["wedding_id"], state["wedding_name"], state["text"], source, tentative)
    flagged = []
    if any(r["status"] in ("new", "changed") and r["attribute"] not in RULE_CHECKED for r in results):
        flagged = memory_check.review(state["wedding_id"], state["text"], source)
    if not results:
        return {"reply": "Thanks, I've passed that on to your planner."}
    lines = []
    for r in results:
        what = _label(r["attribute"])
        if r["attribute"] == "guest_count" and r["status"] == "changed":
            lines.append(f"Noted: {r['value']} guests (previously {r['previous_value']}). "
                         "Your planner is reviewing venue, catering and budget changes.")
            _budget_proposal(state["wedding_id"], r["previous_value"], r["value"])
        elif r["attribute"] == "guest_count_request" and r["status"] != "duplicate":
            lines.append(f"Noted: {r['value']} guests as a possible change. The guest count stays as it is "
                         "until it's confirmed; your planner will check with the family.")
        elif r["status"] == "changed":
            lines.append(f"Got it, I've updated the {what} from {r['previous_value']} to {r['value']} "
                         "and let your planner know.")
        elif r["status"] == "duplicate":
            lines.append(f"I already have that noted: {what}, {r['value']}.")
        else:
            lines.append(f"Noted: {what}, {r['value']}.")
    reply = " ".join(lines)
    for c in flagged:
        reply += f"\n\nHeads up: {c['details'].rstrip('. ')}. I've flagged this to your planner."
    return {"reply": reply}


def _budget_proposal(wedding_id: int, old: str, new: str) -> None:
    """Price the change and propose cuts for the planner; the customer only gets the holding reply."""
    try:
        budget_agent.propose_for_guest_change(wedding_id, int(old), int(new))
    except Exception:
        log.exception("Budget proposal failed for wedding %s", wedding_id)


def _start(fn, *args) -> None:
    threading.Thread(target=fn, args=args, daemon=True).start()


def _intake(wedding_id: int, text: str, chat_id: int | None) -> None:
    from agent import reality_agent  # lazy: only intake needs the price book

    try:
        reality_agent.intake(wedding_id, text, chat_id=chat_id)
    except Exception:
        log.exception("Wishlist intake failed for wedding %s", wedding_id)


def wishlist(state: AgentState) -> dict:
    """Mood board: reply straight away; parsing, matching and pricing run in the background."""
    from agent import reality_agent

    _start(_intake, state["wedding_id"], state["text"], state.get("chat_id"))
    return {"reply": reality_agent.holding_reply(state.get("chat_id"))}


def question(state: AgentState) -> dict:
    fact_service.sync_pending_memories(state["wedding_id"])  # seeded or earlier facts not yet in Hindsight
    answer = answers.answer_question(state["wedding_id"], state["text"], history_text(state))
    before = state.get("reply")  # set when an update ran first in the same message
    return {"reply": f"{before}\n\n{answer}" if before else answer}


def greeting(state: AgentState) -> dict:
    if THANKS.search(state["text"]):
        return {"reply": "You're welcome! Just message me if you need anything else."}
    return {"reply": f"Hello! I'm here to help with {state['wedding_name']}. "
                     "You can share updates, ask questions or request bookings."}


ROUTES = {"booking": booking, "update": update, "question": question, "greeting": greeting,
          "wishlist": wishlist}


def _safe(name, fn):
    def node(state: AgentState) -> dict:
        try:
            return fn(state)
        except Exception:
            log.exception("Agent node %s failed", name)
            if name == "classify":
                return {"intents": ["question"]}
            before = state.get("reply")  # keep what an earlier node already did
            return {"reply": f"{before}\n\n{FALLBACK}" if before else FALLBACK}
    return node


def _first(state: AgentState) -> str:
    intents = state.get("intents") or ["question"]
    for name in ("wishlist", "booking", "update", "question"):  # booking handles its own reply; update before answers
        if name in intents:
            return name
    return "greeting" if "greeting" in intents else "question"


def _after_update(state: AgentState) -> str:
    return "question" if "question" in state.get("intents", []) else END


def build_graph():
    g = StateGraph(AgentState)
    g.add_node("classify", _safe("classify", classify))
    for name, fn in ROUTES.items():
        g.add_node(name, _safe(name, fn))
    g.add_edge(START, "classify")
    g.add_conditional_edges("classify", _first, list(ROUTES))
    g.add_conditional_edges("update", _after_update, ["question", END])
    for name in ("wishlist", "booking", "question", "greeting"):
        g.add_edge(name, END)
    return g.compile()


agent_graph = build_graph()


def run_agent(state: AgentState) -> str:
    wid, chat = state.get("wedding_id"), state.get("chat_id")
    if wid and chat and "history" not in state:
        try:
            state = state | {"history": service.recent_chat(wid, chat, HISTORY_TURNS)}
        except Exception:
            log.exception("Could not load chat history")
    try:
        reply = agent_graph.invoke(state).get("reply") or FALLBACK
    except Exception:
        log.exception("Agent run failed")
        reply = FALLBACK
    if wid and chat:
        try:  # history is a nice-to-have: never lose the reply over it
            service.add_chat_message(wid, chat, "customer", state["text"])
            service.add_chat_message(wid, chat, "assistant", reply)
        except Exception:
            log.exception("Could not save chat history")
    return reply
