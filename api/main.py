"""Planner API for the React frontend. Thin layer over db.service and conflicts.actions."""

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from datetime import date as Date
from datetime import datetime
from agent.memory_service import create_shared_bank
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from conflicts import actions
from conflicts.engine import run_conflict_checks
from db import database, service


log = logging.getLogger(__name__)


async def _reminder_loop():
    while True:
        try:
            await actions.send_due_reminders()
        except Exception:
            log.exception("Reminder check failed")
        await asyncio.sleep(60)


@asynccontextmanager
async def lifespan(_app):
    database.init_db()

    try:
        await asyncio.to_thread(create_shared_bank)
        log.info("Shared lessons bank initialized.")
    except Exception:
        log.exception(
            "Could not initialize shared lessons bank. "
            "API will continue without shared memory."
        )

    task = asyncio.create_task(_reminder_loop())
    yield
    task.cancel()


app = FastAPI(title="Wedding Planner Memory Agent", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:5173").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)


class NewWedding(BaseModel):
    name: str
    date: Date | None = None
    venue: str | None = None
    guest_count: int | None = None
    budget: float | None = None
    faq: dict = {}


class Choice(BaseModel):
    option_idx: int


class DraftRequest(BaseModel):
    request: str
    recipient_type: str = "customer"
    chat_id: int | None = None


class NewReminder(BaseModel):
    due_at: datetime  # ISO with timezone, e.g. 2027-01-13T10:00:00+05:30
    text: str
    audience: str = "customers"


class DraftEdit(BaseModel):
    text: str | None = None  # the planner's edited wording; omit to send the draft as written


def _act(fn, *args):
    try:
        return fn(*args)
    except LookupError as e:
        raise HTTPException(404, str(e)) from None
    except ValueError as e:
        raise HTTPException(409, str(e)) from None


@app.get("/weddings")
def weddings():
    return service.list_weddings()


@app.post("/weddings")
def create_wedding(w: NewWedding):
    wedding, link = service.create_wedding(**w.model_dump())
    return {"wedding": wedding, "invite_link": link}


@app.get("/conflicts")
def all_conflicts(top: int = 3):
    return service.top_conflicts(None, top)


@app.get("/weddings/{wedding_id}/conflicts")
def conflicts(wedding_id: int, top: int = 3):
    return service.top_conflicts(wedding_id, top)


@app.post("/weddings/{wedding_id}/checks")
def checks(wedding_id: int):
    return run_conflict_checks(wedding_id)


@app.get("/weddings/{wedding_id}/bookings")
def bookings(wedding_id: int, status: str | None = None):
    return service.bookings(wedding_id, status)


@app.get("/weddings/{wedding_id}/facts")
def facts(wedding_id: int):
    return service.live_facts(wedding_id)


@app.get("/weddings/{wedding_id}/changes")
def changes(wedding_id: int):
    return service.change_log(wedding_id)


@app.post("/conflicts/{conflict_id}/approve")
def approve_conflict(conflict_id: int, choice: Choice):
    return _act(actions.resolve_conflict, conflict_id, choice.option_idx)


@app.post("/conflicts/{conflict_id}/reject")
def reject_conflict(conflict_id: int):
    return _act(actions.reject_conflict, conflict_id)


@app.post("/bookings/{booking_id}/approve")
def approve_booking(booking_id: int):
    return _act(actions.approve_booking, booking_id)


@app.post("/bookings/{booking_id}/reject")
def reject_booking(booking_id: int):
    return _act(actions.reject_booking, booking_id)


@app.post("/weddings/{wedding_id}/wrap-up")
def wrap_up(wedding_id: int):
    """Save anonymised lessons, delete the wedding's private memory, mark it completed."""
    from agent.memory_service import wrap_up as wrap_memory  # lazy: needs Hindsight

    w = next((w for w in service.list_weddings() if w["id"] == wedding_id), None)
    if not w:
        raise HTTPException(404, f"Wedding {wedding_id} not found")
    if w["status"] == "completed":
        raise HTTPException(409, "This wedding is already wrapped up")
    try:
        out = wrap_memory(wedding_id) or {}
    except Exception as e:  # A's wrap_up deletes nothing unless lessons were saved first
        raise HTTPException(502, f"Wrap-up failed, nothing deleted: {e}") from None
    from agent.reality_agent import learn_prices

    try:  # final bills become price observations: the price book improves with every wedding
        learned = learn_prices(wedding_id)
    except Exception:
        log.exception("Price learning failed for wedding %s", wedding_id)
        learned = []
    return service.complete_wedding(wedding_id) | {"lessons": out.get("lessons"), "learned_prices": learned}


class Note(BaseModel):
    text: str
    source: str = "planner note"


@app.post("/weddings/{wedding_id}/notes")
def add_note(wedding_id: int, note: Note):
    """A vendor message or invoice the planner forwards: remember it, then check it against memory."""
    from agent import fact_service, memory_check  # lazy: needs Groq and Hindsight

    w = next((w for w in service.list_weddings() if w["id"] == wedding_id), None)
    if not w:
        raise HTTPException(404, f"Wedding {wedding_id} not found")
    if not note.text.strip():
        raise HTTPException(422, "Note is empty")
    source = f"{note.source.strip() or 'planner note'}, {Date.today():%Y-%m-%d}"
    facts = fact_service.process_message(wedding_id, w["name"], note.text, source)
    return {"facts": facts, "conflicts": memory_check.review(wedding_id, note.text, source)}


@app.get("/lessons")
def lessons():
    """What the agent learned from wrapped-up weddings (Hindsight shared bank)."""
    from agent.answers import memory_text
    from agent.memory_service import recall_lessons

    try:
        text = memory_text(recall_lessons("vendor reliability, scheduling and planning lessons"))
    except Exception:
        return []  # no wedding wrapped up yet, or Hindsight is down
    return service.lesson_lines(text)


class SavingsRequest(BaseModel):
    target: int  # rupees the planner wants to save


@app.get("/weddings/{wedding_id}/budget")
def wedding_budget(wedding_id: int):
    from db import budget

    return _act(budget.budget_view, wedding_id)


@app.post("/weddings/{wedding_id}/budget/savings")
def where_to_save(wedding_id: int, req: SavingsRequest):
    """'Where can we save ₹28,000?': cuts picked from the family's remembered priorities."""
    from agent import budget_agent  # lazy: needs Groq

    if req.target <= 0:
        raise HTTPException(422, "Target must be a positive amount in rupees")
    return _act(budget_agent.propose_savings, wedding_id, req.target)


@app.post("/budget/proposals/{proposal_id}/approve")
def approve_budget(proposal_id: int):
    return _act(actions.approve_budget_proposal, proposal_id)


@app.post("/budget/proposals/{proposal_id}/reject")
def reject_budget(proposal_id: int):
    return _act(actions.reject_budget_proposal, proposal_id)


@app.get("/budget/insights")
def budget_insights():
    """Past weddings planned vs actual, plus lessons from Hindsight's planner-lessons bank."""
    from agent.answers import memory_text
    from agent.memory_service import recall_planner_lessons
    from db import budget

    out = budget.insights()
    try:
        recalled = service.lesson_lines(memory_text(recall_planner_lessons("budget overrun lessons")))
    except Exception:
        recalled = []  # Hindsight down: keep the lessons computed from past_weddings
    return out | {"lessons": recalled or out["lessons"], "lessons_from": "hindsight" if recalled else "history"}


class Wishlist(BaseModel):
    text: str
    from_user_id: int | None = None
    tag: str | None = None  # set when the planner adds one wish by hand: must, want or nice


class Adjustment(BaseModel):
    item_id: str
    action: str  # keep, swap, drop


class RealityApproval(BaseModel):
    approved_by: str = "planner"
    client_message: str


class FinalBill(BaseModel):
    actual: int


@app.post("/weddings/{wedding_id}/wishlist")
def add_wishlist(wedding_id: int, w: Wishlist):
    from agent import reality_agent  # lazy: needs Groq and Hindsight

    if not w.text.strip():
        raise HTTPException(422, "Wishlist is empty")
    if w.tag not in (None, "must", "want", "nice"):
        raise HTTPException(422, "tag must be must, want or nice")
    if not any(x["id"] == wedding_id for x in service.list_weddings()):
        raise HTTPException(404, f"Wedding {wedding_id} not found")
    return reality_agent.intake(wedding_id, w.text, from_user_id=w.from_user_id, tag=w.tag)


@app.get("/weddings/{wedding_id}/reality-check")
def reality_check(wedding_id: int):
    from agent import reality_agent

    return _act(reality_agent.reality_check, wedding_id)


@app.post("/weddings/{wedding_id}/reality-check/adjust")
def adjust_reality(wedding_id: int, a: Adjustment):
    from agent import reality_agent
    from db import reality

    _act(reality.apply_adjustment, wedding_id, a.item_id, a.action)
    return reality_agent.reality_check(wedding_id)


@app.post("/weddings/{wedding_id}/reality-check/approve")
def approve_reality(wedding_id: int, a: RealityApproval):
    """Nothing reaches the client before this: the planner's (edited) message goes out now."""
    from db import reality

    if not a.client_message.strip():
        raise HTTPException(422, "The client message is empty")
    out = _act(reality.approve, wedding_id)
    with database.session() as s:
        actions._notify_wedding(s, wedding_id, a.client_message.strip())
    return out


@app.post("/wishlist-items/{item_id}/actual")
def final_bill(item_id: int, b: FinalBill):
    """The final bill for a wish; wrap-up turns it into a price observation."""
    from db import reality

    if b.actual <= 0:
        raise HTTPException(422, "The final bill must be a positive amount in rupees")
    return _act(reality.set_actual, item_id, b.actual)


@app.get("/price-book")
def price_book():
    from db import reality

    return reality.price_book()


@app.get("/weddings/{wedding_id}/drafts")
def drafts(wedding_id: int, status: str | None = None):
    return service.drafts(wedding_id, status)


@app.post("/weddings/{wedding_id}/drafts")
def new_draft(wedding_id: int, req: DraftRequest):
    from agent.drafts import generate_draft  # lazy: needs Groq and Hindsight

    try:
        d = generate_draft(wedding_id, req.request, req.recipient_type)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    except Exception as e:
        raise HTTPException(502, f"Draft generation failed: {e}") from None
    return {"id": service.save_draft(wedding_id, d["draft"], req.request, req.chat_id, req.recipient_type)}


@app.post("/drafts/{draft_id}/approve")
async def approve_draft(draft_id: int, edit: DraftEdit | None = None):
    try:
        return await actions.approve_draft(draft_id, edit.text if edit else None)
    except LookupError as e:
        raise HTTPException(404, str(e)) from None
    except ValueError as e:
        raise HTTPException(409, str(e)) from None
    except Exception as e:  # Telegram failed: the draft stays pending
        raise HTTPException(502, f"Telegram send failed: {e}") from None


@app.post("/drafts/{draft_id}/reject")
def reject_draft(draft_id: int):
    return _act(actions.reject_draft, draft_id)


@app.get("/weddings/{wedding_id}/reminders")
def reminders(wedding_id: int):
    return service.reminders(wedding_id)


@app.post("/weddings/{wedding_id}/reminders")
def add_reminder(wedding_id: int, r: NewReminder):
    try:
        return service.add_reminder(wedding_id, r.due_at, r.text, r.audience)
    except LookupError as e:
        raise HTTPException(404, str(e)) from None
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
