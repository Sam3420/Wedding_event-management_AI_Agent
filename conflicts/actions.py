"""Planner decisions: the only place bookings get confirmed or changed."""

import logging

import httpx
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from db import database
from db.models import Booking, ConflictRow, Customer, Resource
from shared.config import TELEGRAM_BOT_TOKEN

log = logging.getLogger(__name__)


def send_to_customer(chat_id: int, text: str) -> None:
    # shortcut: direct Bot API call, swap for A's send_to_customer at checkpoint 2
    if not TELEGRAM_BOT_TOKEN:
        log.warning("No TELEGRAM_BOT_TOKEN, not sending to %s: %s", chat_id, text)
        return
    try:
        httpx.post(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                   json={"chat_id": chat_id, "text": text}, timeout=10).raise_for_status()
    except httpx.HTTPError as e:
        log.error("Telegram send to %s failed: %s", chat_id, e)


def _notify_wedding(s, wedding_id: int, text: str) -> None:
    for cust in s.exec(select(Customer).where(Customer.wedding_id == wedding_id)):
        send_to_customer(cust.chat_id, text)


def _set_booking(booking_id: int, status: str) -> dict:
    with database.session() as s:
        b = s.get(Booking, booking_id)
        if not b:
            raise LookupError(f"Booking {booking_id} not found")
        b.status = status
        s.add(b)
        try:
            s.commit()
        except IntegrityError:
            raise ValueError("That slot is already held by another booking") from None
        r = s.get(Resource, b.resource_id)
        if b.chat_id:
            word = "confirmed" if status == "confirmed" else "could not be confirmed"
            send_to_customer(b.chat_id, f"Your booking for {r.name} on {b.date:%d %b} {b.slot} is {word}.")
        return b.model_dump()


def approve_booking(booking_id: int) -> dict:
    return _set_booking(booking_id, "confirmed")


def reject_booking(booking_id: int) -> dict:
    return _set_booking(booking_id, "rejected")


def resolve_conflict(conflict_id: int, option_idx: int) -> dict:
    with database.session() as s:
        c = s.get(ConflictRow, conflict_id)
        if not c or c.status != "open":
            raise LookupError(f"Open conflict {conflict_id} not found")
        if not 0 <= option_idx < len(c.options):
            raise ValueError("Unknown option")
        opt = c.options[option_idx]
        act = opt.get("action") or {}
        if act:
            b = s.get(Booking, act["booking_id"])
            if act["type"] == "move_booking":
                b.resource_id = act["resource_id"]
            elif act["type"] == "set_quantity":
                b.quantity = act["quantity"]
            s.add(b)
        c.status = "resolved"
        s.add(c)
        try:
            s.commit()
        except IntegrityError:
            raise ValueError("That option is no longer free; re-run the checks") from None
        if act:  # options without an action are notes for the planner, not customer news
            _notify_wedding(s, c.wedding_id, f"Update from your planner: {opt['label']}.")
        return c.model_dump()


def reject_conflict(conflict_id: int) -> dict:
    with database.session() as s:
        c = s.get(ConflictRow, conflict_id)
        if not c:
            raise LookupError(f"Conflict {conflict_id} not found")
        c.status = "rejected"
        s.add(c)
        s.commit()
        return c.model_dump()
