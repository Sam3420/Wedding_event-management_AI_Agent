"""The customer-message agent: find every intent, then run a LangGraph node for each.

A message like "what did the florist promise? also we're 300 guests now" runs
`update` first (so the answer sees the new value), then `question`.
"""

import logging
from datetime import date
from typing import TypedDict
from agent.memory_service import recall_lessons
from agent.answers import memory_text
from langgraph.graph import END, START, StateGraph

from agent import answers, fact_service
from agent.classifier import classify_message
from db import service

log = logging.getLogger(__name__)

FALLBACK = "Sorry, I couldn't handle that just now. Your planner will follow up with you."


class AgentState(TypedDict, total=False):
    wedding_id: int
    wedding_name: str
    chat_id: int
    text: str
    source: str
    intents: list[str]
    reply: str


def classify(state: AgentState) -> dict:
    found = classify_message(state["text"])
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

    return {
        "reply": service.handle_booking_message(
            state["chat_id"],
            state["text"],
            lesson_warning=warning,
        )
    }


def _label(attribute: str) -> str:
    return attribute.replace("_", " ")


def update(state: AgentState) -> dict:
    results = fact_service.process_message(
        state["wedding_id"], state["wedding_name"], state["text"],
        state.get("source") or f"Telegram, {date.today():%Y-%m-%d}")
    if not results:
        return {"reply": "Thanks, I've passed that on to your planner."}
    lines = []
    for r in results:
        what = _label(r["attribute"])
        if r["status"] == "changed":
            lines.append(f"Got it, I've updated the {what} from {r['previous_value']} to {r['value']} "
                         "and let your planner know.")
        elif r["status"] == "duplicate":
            lines.append(f"I already have that noted: {what}, {r['value']}.")
        else:
            lines.append(f"Noted: {what}, {r['value']}.")
    return {"reply": " ".join(lines)}


def question(state: AgentState) -> dict:
    fact_service.sync_pending_memories(state["wedding_id"])  # seeded or earlier facts not yet in Hindsight
    answer = answers.answer_question(state["wedding_id"], state["text"])
    before = state.get("reply")  # set when an update ran first in the same message
    return {"reply": f"{before}\n\n{answer}" if before else answer}


def greeting(state: AgentState) -> dict:
    return {"reply": f"Hello! I'm here to help with {state['wedding_name']}. "
                     "You can share updates, ask questions or request bookings."}


ROUTES = {"booking": booking, "update": update, "question": question, "greeting": greeting}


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
    for name in ("booking", "update", "question"):  # booking handles its own reply; update before answers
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
    for name in ("booking", "question", "greeting"):
        g.add_edge(name, END)
    return g.compile()


agent_graph = build_graph()


def run_agent(state: AgentState) -> str:
    try:
        return agent_graph.invoke(state).get("reply") or FALLBACK
    except Exception:
        log.exception("Agent run failed")
        return FALLBACK
