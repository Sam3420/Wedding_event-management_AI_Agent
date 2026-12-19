"""Planner decisions: the only place bookings get confirmed or changed."""

import asyncio
import logging
from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from db import database
from db.models import (
    Booking, ConflictRow, Customer, Draft, DraftDelivery,
    Reminder, ReminderDelivery, Resource,
)
from shared.config import PLANNER_CHAT_ID

log = logging.getLogger(__name__)


async def _send(chat_id: int, text: str) -> None:
    from bot.telegram_bot import send_to_customer  # lazy: pulls in telegram and the agent

    await send_to_customer(chat_id, text)


def send_to_customer(chat_id: int, text: str) -> None:
    """Best-effort notice from sync code; a failed send never undoes the planner's decision."""
    try:
        asyncio.run(_send(chat_id, text))
    except Exception:
        log.exception("Telegram send to %s failed", chat_id)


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


def approve_budget_proposal(proposal_id: int) -> dict:
    from db import budget  # lazy: keeps this module's imports light

    p = budget.approve_proposal(proposal_id)
    cuts = [o["description"] for o in budget.budget_view(p["wedding_id"])["proposal"]["options"]]
    what = (f"the budget for {p['new_count']} guests" if p["kind"] == "guest_change"
            else "the budget changes")
    text = f"Your planner approved {what}." + (f" Changes: {'; '.join(cuts)}." if cuts else "")
    with database.session() as s:
        _notify_wedding(s, p["wedding_id"], text)
    return p


def reject_budget_proposal(proposal_id: int) -> dict:
    from db import budget

    return budget.reject_proposal(proposal_id)


def reject_conflict(conflict_id: int) -> dict:
    with database.session() as s:
        c = s.get(ConflictRow, conflict_id)
        if not c:
            raise LookupError(f"Conflict {conflict_id} not found")
        c.status = "rejected"
        s.add(c)
        s.commit()
        return c.model_dump()


async def approve_draft(draft_id: int, text: str | None = None) -> dict:
    """Send a draft and track delivery separately for each recipient."""
    with database.session() as s:
        d = s.get(Draft, draft_id)
        if not d or d.status != "pending":
            raise LookupError(f"Pending draft {draft_id} not found")

        d.text = (text or d.text).strip()
        if not d.text:
            raise ValueError("Message cannot be empty")

        if d.recipient_type == "vendor":
            d.status = "approved"
            s.add(d)
            s.commit()
            return d.model_dump()

        chats = [d.chat_id] if d.chat_id else [
            c.chat_id
            for c in s.exec(
                select(Customer).where(Customer.wedding_id == d.wedding_id)
            )
        ]

        if not chats:
            raise ValueError("No customer has joined this wedding on Telegram yet")

        # Persist the edited draft before attempting delivery.
        s.add(d)
        s.commit()

        for chat in chats:
            delivery = s.exec(
                select(DraftDelivery).where(
                    DraftDelivery.draft_id == draft_id,
                    DraftDelivery.chat_id == chat,
                )
            ).first()

            if delivery and delivery.status == "sent":
                continue

            if not delivery:
                delivery = DraftDelivery(
                    draft_id=draft_id,
                    chat_id=chat,
                )
                s.add(delivery)
                s.commit()
                s.refresh(delivery)

            # Mark sent only after Telegram confirms success.
            await _send(chat, d.text)

            delivery.status = "sent"
            delivery.sent_at = datetime.now(timezone.utc)
            s.add(delivery)
            s.commit()

        d.status = "sent"
        s.add(d)
        s.commit()
        return d.model_dump()


def reject_draft(draft_id: int) -> dict:
    with database.session() as s:
        d = s.get(Draft, draft_id)
        if not d or d.status != "pending":
            raise LookupError(f"Pending draft {draft_id} not found")
        d.status = "rejected"
        s.add(d)
        s.commit()
        return d.model_dump()


async def send_due_reminders(now: datetime | None = None) -> int:
    """Send due reminders, tracking delivery separately for each recipient."""
    now = now or datetime.now(timezone.utc)
    done = 0

    with database.session() as s:
        reminders = s.exec(
            select(Reminder).where(Reminder.sent == False)  # noqa: E712
        ).all()

        for r in reminders:
            due = (
                r.due_at
                if r.due_at.tzinfo
                else r.due_at.replace(tzinfo=timezone.utc)
            )
            if due > now:
                continue

            if r.audience == "planner":
                chats = [int(PLANNER_CHAT_ID)] if PLANNER_CHAT_ID else []
            else:
                chats = [
                    c.chat_id for c in s.exec(
                        select(Customer).where(Customer.wedding_id == r.wedding_id)
                    )
                ]

            if not chats:
                log.warning("Reminder %s is due but has no recipients", r.id)
                continue

            failed = False

            for chat in chats:
                delivery = s.exec(
                    select(ReminderDelivery).where(
                        ReminderDelivery.reminder_id == r.id,
                        ReminderDelivery.chat_id == chat,
                    )
                ).first()

                if delivery and delivery.status == "sent":
                    continue

                if not delivery:
                    delivery = ReminderDelivery(
                        reminder_id=r.id,
                        chat_id=chat,
                    )
                    s.add(delivery)
                    s.commit()
                    s.refresh(delivery)

                try:
                    await _send(chat, f"Reminder: {r.text}")
                except Exception:
                    log.exception(
                        "Reminder %s send to %s failed", r.id, chat
                    )
                    failed = True
                    continue

                delivery.status = "sent"
                delivery.sent_at = datetime.now(timezone.utc)
                s.add(delivery)
                s.commit()

            if not failed:
                r.sent = True
                s.add(r)
                s.commit()
                done += 1

    return done