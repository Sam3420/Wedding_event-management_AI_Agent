"""Builder B's DatabaseContract plus read helpers for the API."""

import hashlib
import re
import secrets
from datetime import date as Date
from datetime import datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlmodel import select
from sqlalchemy import delete, func

from db import database
from db.models import (
    Booking, BookingLessonWarning, ChatMessage, ConflictRow, Customer, Draft, Fact,
    MemoryOutbox, Reminder, ReminderDelivery, DraftDelivery, Resource, Wedding,
)
from shared import contracts as c
from shared.config import BOT_USERNAME

SLOTS = ["morning", "afternoon", "evening"]
LIVE = ("pending", "confirmed")
# a new value for one of these replaces the old one; other attributes accumulate
SINGLE_VALUED = {"guest_count", "venue", "budget", "date", "menu", "budget_priority"}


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


def can_confirm_changes(chat_id: int | None) -> bool:
    """False for family members whose changes are only requests (e.g. a cousin)."""
    with database.session() as s:
        cust = s.get(Customer, chat_id) if chat_id is not None else None
        return cust.can_confirm_changes if cust else True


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
    """Save a validated pending booking, or waitlist it if the slot is taken."""

    if date < Date.today():
        raise ValueError("Booking date cannot be in the past")

    slot = str(slot).strip().lower()
    if slot not in SLOTS:
        raise ValueError(f"Invalid slot: {slot}")

    if quantity is not None and quantity <= 0:
        raise ValueError("Booking quantity must be positive")

    with database.session() as s:
        wedding = s.get(Wedding, wedding_id)
        if not wedding:
            raise ValueError(f"Unknown wedding: {wedding_id}")

        if wedding.status != "active":
            raise ValueError("Cannot create bookings for an inactive wedding")

        res = _resource_by_name(s, resource)
        if not res:
            raise ValueError(f"Unknown resource: {resource}")

        b = Booking(
            wedding_id=wedding_id,
            resource_id=res.id,
            date=date,
            slot=slot,
            quantity=quantity,
            chat_id=chat_id,
        )
        s.add(b)

        try:
            s.commit()
            return _booking(b)
        except IntegrityError:
            s.rollback()

        s.add(Booking(
            wedding_id=wedding_id,
            resource_id=res.id,
            date=date,
            slot=slot,
            quantity=quantity,
            chat_id=chat_id,
            status="waitlisted",
        ))
        s.commit()

        err = c.SlotTaken(f"{res.name} is taken on {date} {slot}")
        err.alternatives = find_alternatives(res.id, date, slot)
        raise err


_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_DAY = r"(\d{1,2})(?:st|nd|rd|th)?"
_DATE_PATTERNS = [  # (regex, index of day group, index of month group)
    (re.compile(rf"\b{_DAY}\s*(?:of\s+)?{_MONTH}\b", re.I), 1, 2),   # 19 Jan, 19th of January
    (re.compile(rf"\b{_MONTH}\s+{_DAY}\b", re.I), 2, 1),             # Jan 19, January 19th
    (re.compile(r"\b(\d{1,2})(st|nd|rd|th)\b", re.I), 1, None),       # 19th: the wedding's month
]


def _parse_date(text: str, year: int, month: int | None = None) -> Date | None:
    """The last date mentioned, so "14 Jan ... actually 15 Jan" gives 15 Jan."""
    found = []
    for rx, d, mo in _DATE_PATTERNS:
        for m in rx.finditer(text):
            if mo:
                mon = datetime.strptime(m.group(mo)[:3].title(), "%b").month
            elif month:
                mon = month
            else:
                continue
            try:
                found.append((m.start(), Date(year, mon, int(m.group(d)))))
            except ValueError:
                pass
    if not found:
        return None
    # a bare "19th" inside "19th Jan" must not shadow the full date
    full = [f for f in found if f[0] == max(p for p, _ in found)]
    return full[0][1]


def _name_key(text: str) -> str:
    """'Lens & Light' and 'lens and light' compare equal."""
    return " " + " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower().replace("&", " and ")).split()) + " "


def _find_resource(names: list[str], text: str) -> str | None:
    """The last resource mentioned: full name, or a first word only one resource has ("lens")."""
    key = _name_key(text)
    hits = [(key.rfind(_name_key(n)), len(n), n) for n in names if _name_key(n) in key]
    if not hits:
        first = {}
        for n in names:
            w = _name_key(n).split()[0]
            first.setdefault(w, []).append(n)
        hits = [(key.rfind(f" {w} "), len(ns[0]), ns[0]) for w, ns in first.items()
                if len(ns) == 1 and len(w) >= 4 and f" {w} " in key]
    # latest mention wins; at the same spot the longer name ("Banjara Grand Hall") wins
    return max(hits)[2] if hits else None


def lesson_lines(text: str) -> list[str]:
    """Recalled lessons as clean lines: no bullet marks, no Hindsight context/timestamp suffix."""
    out = []
    for line in text.splitlines():
        line = re.sub(r"\s*\((Source: )?Anonymised lessons from a completed wedding[^)]*\)\s*$", "", line)
        # "(Wrap-up summary over 6 past weddings (Nov 2025 to Feb 2026), 2026-02-20T12:30:00+00:00)"
        line = re.sub(r"\s*\((?:[^()]|\([^()]*\))*,\s*\d{4}-\d{2}-\d{2}T[^()]*\)\s*$", "", line)
        line = re.sub(r"^[-*•\s]+", "", line).strip()
        if line:
            out.append(line)
    return out


def _lessons_about(resource: str, lessons: str, rtype: str | None = None) -> str:
    """Lesson lines that name this resource; failing that, ones about its type ("florist").

    An unrelated lesson is noise, so anything else is dropped.
    """
    lines = lesson_lines(lessons)
    full = _name_key(resource)
    first = full.split()[0]
    named = [l for l in lines
             if full in _name_key(l) or (len(first) >= 4 and f" {first} " in _name_key(l))]
    if named or not rtype:
        return "\n".join(named)
    return "\n".join(l for l in lines if f" {rtype.lower()} " in _name_key(l))


def mentions_booking_detail(chat_id: int, text: str) -> bool:
    """True if the text names a resource, a date or a slot, i.e. it could be part of a booking."""
    wedding = get_wedding_for_chat(chat_id)
    with database.session() as s:
        names = [r.name for r in s.exec(select(Resource))]
    wd = (wedding.date if wedding else None) or Date.today()
    low = text.lower()
    return bool(_find_resource(names, text) or _parse_date(text, wd.year, wd.month)
                or any(sl in low for sl in SLOTS))


def handle_booking_message(
    chat_id: int,
    text: str,
    lesson_warning: str | None = None,
) -> str:
    """Rule-based booking handler for A's router. No LLM call."""
    wedding = get_wedding_for_chat(chat_id)
    if not wedding:
        return "Please join with your wedding invite link first."
    with database.session() as s:
        names = [r.name for r in s.exec(select(Resource))]
    low = text.lower()
    resource = _find_resource(names, text)
    wd = wedding.date or Date.today()
    day = _parse_date(text, wd.year, wd.month)
    slot = max(((low.rfind(sl), sl) for sl in SLOTS if sl in low), default=(0, None))[1]
    missing = [k for k, v in (("which venue or vendor", resource), ("the date (e.g. 14 Jan)", day),
                              ("morning, afternoon or evening", slot)) if not v]
    if missing:
        have = [x for x in (resource, day and f"{day:%d %b}", slot) if x]
        so_far = f" So far I have: {', '.join(have)}." if have else ""
        return "To book, please tell me " + " and ".join(missing) + "." + so_far
    try:
        booking = create_booking_request(
            wedding.id, resource, day, slot, chat_id=chat_id
        )

        with database.session() as s2:
            rtype = s2.exec(select(Resource.type).where(Resource.name == resource)).first()
        relevant = _lessons_about(resource, lesson_warning or "", rtype)
        if relevant:
            save_booking_lesson_warning(
                booking.id, wedding.id, relevant
            )
    except c.SlotTaken as e:
        alts = "; ".join(f"{a['resource']} on {a['date']} {a['slot']}" for a in e.alternatives)
        return (f"Sorry, {resource} is already taken on {day:%d %b} {slot}. "
                f"Options: {alts or 'none nearby'}. The planner will confirm.")
    return (f"Request saved: {resource} on {day:%d %b} {slot}. "
            "It is pending until the planner approves it.")


def bookings(wedding_id: int, status: str | None = None) -> list[dict]:
    with database.session() as s:
        q = select(Booking, Resource).join(Resource).where(
            Booking.wedding_id == wedding_id
        )
        if status:
            q = q.where(Booking.status == status)

        rows = s.exec(q.order_by(Booking.date)).all()
        results = []

        for booking, resource in rows:
            warning = s.exec(
                select(BookingLessonWarning).where(
                    BookingLessonWarning.booking_id == booking.id
                )
            ).first()

            results.append(
                booking.model_dump()
                | {
                    "resource": resource.name,
                    "resource_type": resource.type,
                    "lesson_warning": warning.lesson_text if warning else None,
                }
            )

        return results

def save_booking_lesson_warning(
    booking_id: int,
    wedding_id: int,
    lesson_text: str,
) -> None:
    """Attach a shared lesson warning to a specific booking."""
    lesson_text = lesson_text.strip()
    if not lesson_text:
        return

    with database.session() as s:
        booking = s.get(Booking, booking_id)
        if not booking or booking.wedding_id != wedding_id:
            raise ValueError("Booking does not belong to this wedding")

        warning = s.exec(
            select(BookingLessonWarning).where(
                BookingLessonWarning.booking_id == booking_id
            )
        ).first()

        if warning:
            warning.lesson_text = lesson_text
        else:
            s.add(
                BookingLessonWarning(
                    booking_id=booking_id,
                    wedding_id=wedding_id,
                    lesson_text=lesson_text,
                )
            )

        s.commit()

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

            return c.FactResult(
                "duplicate",
                fact_id=duplicate.id,
                message=f"Already known: {attribute} = {value}",
            )
        old = None
        if attribute in SINGLE_VALUED:
            old = s.exec(live.where(Fact.entity == entity, Fact.attribute == attribute)).first()

        # Use the wedding record as the initial baseline when no previous
        # guest-count fact exists.
        if attribute == "guest_count" and old is None:
            wedding = s.get(Wedding, wedding_id)
            if wedding and wedding.guest_count is not None:
                try:
                    baseline = int(wedding.guest_count)
                    new_count = int(value)

                    if baseline > 0 and new_count > 0 and baseline != new_count:
                        old = Fact(
                            wedding_id=wedding_id,
                            entity=entity,
                            attribute=attribute,
                            value=str(baseline),
                            hash=hashlib.sha256(
                                f"{entity}|{attribute}|{_norm(str(baseline))}".encode()
                            ).hexdigest(),
                            source="wedding_record",
                        )
                        s.add(old)
                        s.flush()
                except ValueError:
                    pass

        f = Fact(
            wedding_id=wedding_id,
            entity=entity,
            attribute=attribute,
            value=value,
            hash=h,
            source=source,
        )
        s.add(f)
        s.flush()

        # Create the Hindsight sync entry in the same SQLite transaction.
        if old:
            memory_text = (
                f"{entity} {attribute} changed from {old.value} to {value}."
            )
        else:
            memory_text = f"{entity}: {attribute} is {value}."

        s.add(
            MemoryOutbox(
                fact_id=f.id,
                wedding_id=wedding_id,
                memory_text=memory_text,
                source=source,
            )
        )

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


# ---------- chat history ----------

def add_chat_message(wedding_id: int, chat_id: int, role: str, text: str) -> None:
    with database.session() as s:
        s.add(ChatMessage(wedding_id=wedding_id, chat_id=chat_id, role=role, text=text))
        s.commit()


def recent_chat(wedding_id: int, chat_id: int, n: int = 6) -> list[dict]:
    """The last n messages of this chat in this wedding, oldest first."""
    with database.session() as s:
        q = (select(ChatMessage)
             .where(ChatMessage.wedding_id == wedding_id, ChatMessage.chat_id == chat_id)
             .order_by(ChatMessage.id.desc()).limit(n))
        return [{"role": m.role, "text": m.text} for m in reversed(s.exec(q).all())]


# ---------- conflicts found from memory ----------

MEMORY_CONFLICT_OPTIONS = {
    "broken_promise": ["Send the vendor a correction (draft for approval)", "Accept as is"],
    "family_conflict": ["Ask the couple which instruction stands", "Keep the newer instruction"],
}


def add_memory_conflict(wedding_id: int, type: str, details: str) -> dict | None:
    """Open a conflict the agent found by comparing a message with memory. None if already open."""
    from conflicts.engine import IMPACT  # avoids circular import

    if type not in MEMORY_CONFLICT_OPTIONS or not details.strip():
        raise ValueError(f"Unknown memory conflict {type!r}")
    with database.session() as s:
        w = s.get(Wedding, wedding_id)
        if not w:
            raise LookupError(f"Wedding {wedding_id} not found")
        dup = s.exec(select(ConflictRow).where(
            ConflictRow.wedding_id == wedding_id, ConflictRow.status == "open",
            ConflictRow.type == type, ConflictRow.details == details.strip())).first()
        if dup:
            return None
        days = max((w.date - Date.today()).days, 1) if w.date else 180
        row = ConflictRow(wedding_id=wedding_id, type=type, details=details.strip(), origin="memory",
                          options=[{"label": o, "action": None} for o in MEMORY_CONFLICT_OPTIONS[type]],
                          score=round(IMPACT[type] * 100 / days, 2))
        s.add(row)
        s.commit()
        return row.model_dump()


def complete_wedding(wedding_id: int) -> dict:
    """Anonymise private wedding data while preserving booking history."""
    with database.session() as s:
        w = s.get(Wedding, wedding_id)
        if not w:
            raise LookupError(f"Wedding {wedding_id} not found")

        if w.status == "completed":
            return w.model_dump()

        # Remove per-recipient delivery records before deleting their parents.
        draft_ids = select(Draft.id).where(Draft.wedding_id == wedding_id)
        reminder_ids = select(Reminder.id).where(Reminder.wedding_id == wedding_id)

        s.exec(
            delete(DraftDelivery).where(DraftDelivery.draft_id.in_(draft_ids))
        )
        s.exec(
            delete(ReminderDelivery).where(ReminderDelivery.reminder_id.in_(reminder_ids))
        )
        # Remove client-specific records.
        for model in (
            Customer,
            Fact,
            Draft,
            Reminder,
            ConflictRow,
            MemoryOutbox,
            BookingLessonWarning,
            ChatMessage,
        ):
            s.exec(
                delete(model).where(model.wedding_id == wedding_id)
            )

        # Preserve booking history, but remove personal Telegram identifiers.
        bookings = s.exec(
            select(Booking).where(Booking.wedding_id == wedding_id)
        ).all()

        for booking in bookings:
            booking.chat_id = None
            s.add(booking)

        # Retain an anonymised completed-wedding record.
        w.name = f"Completed wedding {wedding_id}"
        w.date = None
        w.venue = None
        w.guest_count = None
        w.budget = None
        w.invite_code = secrets.token_urlsafe(16)
        w.bank_id = None
        w.faq = {}
        w.status = "completed"

        s.add(w)
        s.commit()
        s.refresh(w)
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
