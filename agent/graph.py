"""The customer-message agent: classify, then one LangGraph node per kind of message."""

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
    category: str
    reply: str


def classify(state: AgentState) -> dict:
    return {"category": classify_message(state["text"])}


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


def faq(state: AgentState) -> dict:
    entries = service.get_wedding_faq(state["wedding_id"])
    if not entries:
        return {"reply": "I don't have that information recorded yet. Please check with your wedding planner."}
    return {"reply": answers.pick_faq(entries, state["text"])}


def _label(attribute: str) -> str:
    return attribute.replace("_", " ")


def update(state: AgentState) -> dict:
    results = fact_service.process_message(
        state["wedding_id"], state["wedding_name"], state["text"],
        state.get("source") or f"Telegram, {date.today():%Y-%m-%d}")
    if not results:
        return {"reply": "Got it, I'll pass this on to your planner."}
    lines = []
    for r in results:
        if r["status"] == "changed":
            lines.append(f"Updated {_label(r['attribute'])}: {r['previous_value']} → {r['value']}. "
                         "Your planner has been alerted.")
        elif r["status"] == "duplicate":
            lines.append(f"Already noted: {_label(r['attribute'])} {r['value']}.")
        else:
            lines.append(f"Saved: {_label(r['attribute'])} {r['value']}.")
    return {"reply": "\n".join(lines)}


def question(state: AgentState) -> dict:
    fact_service.sync_pending_memories(state["wedding_id"])  # seeded or earlier facts not yet in Hindsight
    return {"reply": answers.answer_question(state["wedding_id"], state["text"])}


def greeting(state: AgentState) -> dict:
    return {"reply": f"Hello! I'm here to help with {state['wedding_name']}. "
                     "You can share updates, ask questions or request bookings."}


def other(state: AgentState) -> dict:
    return {"reply": "I can help with wedding bookings, arrangements, preferences and questions. "
                     "What would you like to know?"}


ROUTES = {"booking": booking, "faq": faq, "update": update,
          "question": question, "greeting": greeting, "other": other}


def _safe(name, fn):
    def node(state: AgentState) -> dict:
        try:
            return fn(state)
        except Exception:
            log.exception("Agent node %s failed", name)
            return {"reply": FALLBACK} if name != "classify" else {"category": "other"}
    return node


def build_graph():
    g = StateGraph(AgentState)
    g.add_node("classify", _safe("classify", classify))
    for name, fn in ROUTES.items():
        g.add_node(name, _safe(name, fn))
        g.add_edge(name, END)
    g.add_edge(START, "classify")
    g.add_conditional_edges("classify", lambda s: s.get("category") if s.get("category") in ROUTES else "other",
                            list(ROUTES))
    return g.compile()


agent_graph = build_graph()


def run_agent(state: AgentState) -> str:
    try:
        return agent_graph.invoke(state).get("reply") or FALLBACK
    except Exception:
        log.exception("Agent run failed")
        return FALLBACK
