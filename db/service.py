"""Builder B's DatabaseContract plus read helpers for the API."""

import hashlib
import re
import secrets
from datetime import date as Date
from datetime import datetime, timedelta

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from db import database
from db.models import Booking, ConflictRow, Customer, Draft, Fact, Reminder, Resource, Wedding
from shared import contracts as c
from shared.config import BOT_USERNAME

SLOTS = ["morning", "afternoon", "evening"]
LIVE = ("pending", "confirmed")
# a new value for one of these replaces the old one; other attributes accumulate
SINGLE_VALUED = {"guest_count", "venue", "budget", "date", "menu"}


# ---------- converters to the shared contract ----------

def _wedding(w: Wedding) -> c.Wedding:
    return c.Wedding(w.id, w.name, w.date, w.venue, w.guest_count, w.budget,
                     w.invite_code, w.bank_id, w.status)


def _booking(b: Booking) -> c.Booking:
    return c.Booking(b.id, b.wedding_id, b.resource_id, b.date, b.slot, b.status)


def _conflict(r: ConflictRow) -> c.Conflict:
    return c.Conflict(r.id, r.wedding_id, r.type, r.details,
                      [o["label"] for o in r.options], r.score, r.status)


# ---------- weddings and customers ----------

def invite_link(code: str) -> str:
    return f"https://t.me/{BOT_USERNAME}?start={code}"


def create_wedding(name: str, date: Date | None = None, venue: str | None = None,
                   guest_count: int | None = None, budget: float | None = None,
                   faq: dict | None = None) -> tuple[c.Wedding, str]:
    with database.session() as s:
        w = Wedding(name=name, date=date, venue=venue, guest_count=guest_count,
                    budget=budget, faq=faq or {}, invite_code=secrets.token_hex(4))
        s.add(w)
        s.flush()
        w.bank_id = f"wedding-{w.id}"
        s.commit()
        return _wedding(w), invite_link(w.invite_code)


def get_wedding_for_chat(chat_id: int) -> c.Wedding | None:
    with database.session() as s:
        cust = s.get(Customer, chat_id)
        return _wedding(s.get(Wedding, cust.wedding_id)) if cust else None


def get_wedding_faq(wedding_id: int) -> dict:
    with database.session() as s:
        w = s.get(Wedding, wedding_id)
        return dict(w.faq) if w else {}


def register_customer(invite_code: str, chat_id: int, name: str | None = None,
                      role: str | None = None) -> c.Wedding | None:
    """Map a Telegram chat to a wedding (/start CODE). None if the code is unknown."""
    with database.session() as s:
        w = s.exec(select(Wedding).where(Wedding.invite_code == invite_code)).first()
        if not w:
            return None
        s.merge(Customer(chat_id=chat_id, wedding_id=w.id, name=name, role=role))
        s.commit()
        return _wedding(w)


def list_weddings() -> list[dict]:
    with database.session() as s:
        return [w.model_dump() | {"invite_link": invite_link(w.invite_code)}
                for w in s.exec(select(Wedding).order_by(Wedding.date))]


# ---------- bookings ----------

def _resource_by_name(s, name: str) -> Resource | None:
    return s.exec(select(Resource).where(func.lower(Resource.name) == name.lower())).first()


def _is_free(s, resource_id: int, day: Date, slot: str) -> bool:
    return s.exec(select(Booking).where(
        Booking.resource_id == resource_id, Booking.date == day,
        Booking.slot == slot, Booking.status.in_(LIVE))).first() is None


def find_alternatives(resource_id: int, day: Date, slot: str, n: int = 2) -> list[dict]:
    """Nearest free slots of the same resource within 3 days, then same-type resources."""
    with database.session() as s:
        res = s.get(Resource, resource_id)
        out = []
        for delta in (0, 1, -1, 2, -2, 3, -3):
            for sl in SLOTS:
                d = day + timedelta(days=delta)
                if (d, sl) != (day, slot) and _is_free(s, resource_id, d, sl):
                    out.append({"resource": res.name, "date": d.isoformat(), "slot": sl})
                if len(out) >= n:
                    return out
        others = s.exec(select(Resource).where(Resource.type == res.type, Resource.id != res.id))
        for o in others:
            if len(out) >= n:
                break
            if _is_free(s, o.id, day, slot):
                out.append({"resource": o.name, "date": day.isoformat(), "slot": slot})
        return out


def create_booking_request(wedding_id: int, resource: str, date: Date, slot: str,
                           quantity: int | None = None, chat_id: int | None = None) -> c.Booking:
    """Save a pending booking. Raises SlotTaken (with .alternatives) if the slot is held;
    the request is then kept as waitlisted so the planner sees demand."""
    with database.session() as s:
        res = _resource_by_name(s, resource)
        if not res:
            raise ValueError(f"Unknown resource: {resource}")
        b = Booking(wedding_id=wedding_id, resource_id=res.id, date=date, slot=slot,
                    quantity=quantity, chat_id=chat_id)
        s.add(b)
        try:
            s.commit()
            return _booking(b)
        except IntegrityError:
            s.rollback()
        s.add(Booking(wedding_id=wedding_id, resource_id=res.id, date=date, slot=slot,
                      quantity=quantity, chat_id=chat_id, status="waitlisted"))
        s.commit()
        err = c.SlotTaken(f"{res.name} is taken on {date} {slot}")
        err.alternatives = find_alternatives(res.id, date, slot)
        raise err


def _parse_date(text: str, year: int) -> Date | None:
    m = re.search(r"\b(\d{1,2})\s*([A-Za-z]{3})[a-z]*\b", text)
    if not m:
        return None
    try:
        return datetime.strptime(f"{m.group(1)} {m.group(2).title()} {year}", "%d %b %Y").date()
    except ValueError:
        return None


def handle_booking_message(chat_id: int, text: str) -> str:
    """Rule-based booking handler for A's router. No LLM call."""
    wedding = get_wedding_for_chat(chat_id)
    if not wedding:
        return "Please join with your wedding invite link first."
    with database.session() as s:
        names = [r.name for r in s.exec(select(Resource))]
    low = text.lower()
    # longest name first so "Banjara Grand Hall" wins over "Banjara Hall"
    resource = next((n for n in sorted(names, key=len, reverse=True) if n.lower() in low), None)
    day = _parse_date(text, (wedding.date or Date.today()).year)
    slot = next((sl for sl in SLOTS if sl in low), None)
    missing = [k for k, v in (("which venue or vendor", resource), ("the date (e.g. 14 Jan)", day),
                              ("morning, afternoon or evening", slot)) if not v]
    if missing:
        return "To book, please tell me " + ", ".join(missing) + "."
    try:
        create_booking_request(wedding.id, resource, day, slot, chat_id=chat_id)
    except c.SlotTaken as e:
        alts = "; ".join(f"{a['resource']} on {a['date']} {a['slot']}" for a in e.alternatives)
        return (f"Sorry, {resource} is already taken on {day:%d %b} {slot}. "
                f"Options: {alts or 'none nearby'}. The planner will confirm.")
    return (f"Request saved: {resource} on {day:%d %b} {slot}. "
            "It is pending until the planner approves it.")


def bookings(wedding_id: int, status: str | None = None) -> list[dict]:
    with database.session() as s:
        q = select(Booking, Resource).join(Resource).where(Booking.wedding_id == wedding_id)
        if status:
            q = q.where(Booking.status == status)
        return [b.model_dump() | {"resource": r.name, "resource_type": r.type}
                for b, r in s.exec(q.order_by(Booking.date))]


# ---------- facts ----------

def _norm(v: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", str(v).lower()).split())


def record_fact(wedding_id: int, entity: str, attribute: str, value: str,
                source: str) -> c.FactResult:
    entity, attribute, value = _norm(entity), _norm(attribute).replace(" ", "_"), str(value).strip()
    h = hashlib.sha256(f"{entity}|{attribute}|{_norm(value)}".encode()).hexdigest()
    with database.session() as s:
        live = select(Fact).where(Fact.wedding_id == wedding_id, Fact.superseded_by.is_(None))
        duplicate = s.exec(live.where(Fact.hash == h)).first()
        if duplicate:
            # Repair the wedding summary even when the fact already exists.
            if attribute == "guest_count":
                try:
                    count = int(value)
                    if count > 0:
                        wedding = s.get(Wedding, wedding_id)
                        if wedding and wedding.guest_count != count:
                            wedding.guest_count = count
                            s.add(wedding)
                            s.commit()
                except ValueError:
                    pass

            return c.FactResult("duplicate", message=f"Already known: {attribute} = {value}")
        old = None
        if attribute in SINGLE_VALUED:
            old = s.exec(live.where(Fact.entity == entity, Fact.attribute == attribute)).first()
        f = Fact(wedding_id=wedding_id, entity=entity, attribute=attribute,
                 value=value, hash=h, source=source)
        s.add(f)
        s.flush()
        if old:
            old.superseded_by = f.id
            s.add(old)

        # Keep the dashboard's Wedding record in sync with guest-count facts.
        if attribute == "guest_count":
            try:
                count = int(value)
                if count > 0:
                    wedding = s.get(Wedding, wedding_id)
                    if wedding:
                        wedding.guest_count = count
                        s.add(wedding)
            except ValueError:
                pass

        s.commit()
    if not old:
        return c.FactResult("new", fact_id=f.id)
    from conflicts.engine import run_conflict_checks  # avoids circular import

    found = run_conflict_checks(wedding_id)
    return c.FactResult("changed", fact_id=f.id, previous_value=old.value,
                        message=f"{attribute}: {old.value} -> {value}; {len(found)} open conflict(s)")


def live_facts(wedding_id: int) -> list[dict]:
    with database.session() as s:
        q = select(Fact).where(Fact.wedding_id == wedding_id, Fact.superseded_by.is_(None))
        return [f.model_dump() for f in s.exec(q.order_by(Fact.created_at.desc()))]


def change_log(wedding_id: int) -> list[dict]:
    with database.session() as s:
        olds = s.exec(select(Fact).where(Fact.wedding_id == wedding_id,
                                         Fact.superseded_by.is_not(None)))
        out = []
        for o in olds:
            n = s.get(Fact, o.superseded_by)
            out.append({"entity": o.entity, "attribute": o.attribute, "old": o.value,
                        "new": n.value, "old_source": o.source, "source": n.source,
                        "changed_at": n.created_at})
        return sorted(out, key=lambda x: x["changed_at"], reverse=True)


# ---------- conflicts ----------

def top_conflicts(wedding_id: int | None = None, n: int = 3) -> list[dict]:
    with database.session() as s:
        q = select(ConflictRow).where(ConflictRow.status == "open")
        if wedding_id:
            q = q.where(ConflictRow.wedding_id == wedding_id)
        return [r.model_dump() for r in s.exec(q.order_by(ConflictRow.score.desc()).limit(n))]


def complete_wedding(wedding_id: int) -> dict:
    with database.session() as s:
        w = s.get(Wedding, wedding_id)
        if not w:
            raise LookupError(f"Wedding {wedding_id} not found")
        w.status = "completed"
        s.add(w)
        s.commit()
        return w.model_dump()


# ---------- drafts ----------

def save_draft(wedding_id: int, text: str, request: str = "", chat_id: int | None = None,
               recipient_type: str = "customer") -> int:
    """Store an agent draft as pending. Nothing is sent until the planner approves it."""
    if not text or not text.strip():
        raise ValueError("Draft text is empty")
    if recipient_type not in ("customer", "vendor"):
        raise ValueError("recipient_type must be customer or vendor")
    with database.session() as s:
        d = Draft(wedding_id=wedding_id, chat_id=chat_id, recipient_type=recipient_type,
                  request=request, text=text.strip())
        s.add(d)
        s.commit()
        return d.id


def drafts(wedding_id: int, status: str | None = None) -> list[dict]:
    with database.session() as s:
        q = select(Draft).where(Draft.wedding_id == wedding_id)
        if status:
            q = q.where(Draft.status == status)
        return [d.model_dump() for d in s.exec(q.order_by(Draft.created_at.desc()))]


# ---------- reminders ----------

def add_reminder(wedding_id: int, due_at: datetime, text: str, audience: str = "customers") -> dict:
    if not text or not text.strip():
        raise ValueError("Reminder text is empty")
    if audience not in ("customers", "planner"):
        raise ValueError("audience must be customers or planner")
    if due_at.tzinfo is None:
        raise ValueError("due_at needs a timezone")
    with database.session() as s:
        if not s.get(Wedding, wedding_id):
            raise LookupError(f"Wedding {wedding_id} not found")
        r = Reminder(wedding_id=wedding_id, due_at=due_at, text=text.strip(), audience=audience)
        s.add(r)
        s.commit()
        return r.model_dump()


def reminders(wedding_id: int) -> list[dict]:
    with database.session() as s:
        q = select(Reminder).where(Reminder.wedding_id == wedding_id).order_by(Reminder.due_at)
        return [r.model_dump() for r in s.exec(q)]
