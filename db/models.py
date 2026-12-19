from datetime import date as Date
from datetime import datetime, timezone

from sqlalchemy import JSON, Column, Index, text
from sqlmodel import Field, SQLModel


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Wedding(SQLModel, table=True):
    __tablename__ = "weddings"
    id: int | None = Field(default=None, primary_key=True)
    name: str
    date: Date | None = None
    venue: str | None = None
    guest_count: int | None = None
    budget: float | None = None
    invite_code: str = Field(unique=True, index=True)
    bank_id: str | None = None
    status: str = "active"
    faq: dict = Field(default_factory=dict, sa_column=Column(JSON))


class Customer(SQLModel, table=True):
    __tablename__ = "customers"
    chat_id: int = Field(primary_key=True)
    wedding_id: int = Field(foreign_key="weddings.id", index=True)
    name: str | None = None
    role: str | None = None


class Resource(SQLModel, table=True):
    __tablename__ = "resources"
    id: int | None = Field(default=None, primary_key=True)
    type: str  # venue, caterer, florist, photographer
    name: str = Field(unique=True)
    capacity: int | None = None


class Booking(SQLModel, table=True):
    __tablename__ = "bookings"
    __table_args__ = (
        # NFR-03: no double booking, enforced by the DB, not by code
        Index(
            "uq_live_slot", "resource_id", "date", "slot", unique=True,
            sqlite_where=text("status IN ('pending', 'confirmed')"),
        ),
    )
    id: int | None = Field(default=None, primary_key=True)
    wedding_id: int = Field(foreign_key="weddings.id", index=True)
    resource_id: int = Field(foreign_key="resources.id")
    date: Date
    slot: str  # morning, afternoon, evening
    status: str = "pending"  # pending, confirmed, rejected, waitlisted
    quantity: int | None = None  # plates or rooms
    chat_id: int | None = None  # who asked, to notify on approval
    replaces_id: int | None = None
    created_at: datetime = Field(default_factory=_now)

class BookingLessonWarning(SQLModel, table=True):
    """An anonymised shared lesson relevant to a pending booking."""
    __tablename__ = "booking_lesson_warnings"

    id: int | None = Field(default=None, primary_key=True)
    booking_id: int = Field(
        foreign_key="bookings.id", unique=True, index=True
    )
    wedding_id: int = Field(foreign_key="weddings.id", index=True)
    lesson_text: str
    created_at: datetime = Field(default_factory=_now)
    
class Fact(SQLModel, table=True):
    __tablename__ = "facts"
    __table_args__ = (
        Index(
            "uq_live_fact", "wedding_id", "hash", unique=True,
            sqlite_where=text("superseded_by IS NULL"),
        ),
    )
    id: int | None = Field(default=None, primary_key=True)
    wedding_id: int = Field(foreign_key="weddings.id", index=True)
    entity: str
    attribute: str
    value: str
    hash: str
    source: str
    created_at: datetime = Field(default_factory=_now)
    superseded_by: int | None = None


class MemoryOutbox(SQLModel, table=True):
    """Tracks facts that must be synchronised to Hindsight."""
    __tablename__ = "memory_outbox"

    id: int | None = Field(default=None, primary_key=True)
    fact_id: int = Field(foreign_key="facts.id", unique=True, index=True)
    wedding_id: int = Field(foreign_key="weddings.id", index=True)
    memory_text: str
    source: str
    status: str = "pending"  # pending, synced
    attempts: int = 0
    last_error: str | None = None
    created_at: datetime = Field(default_factory=_now)
    synced_at: datetime | None = None


class ConflictRow(SQLModel, table=True):
    __tablename__ = "conflicts"
    id: int | None = Field(default=None, primary_key=True)
    wedding_id: int = Field(foreign_key="weddings.id", index=True)
    type: str
    details: str
    options: list = Field(default_factory=list, sa_column=Column(JSON))  # [{"label", "action"}]
    score: float = 0.0
    status: str = "open"  # open, resolved, rejected
    origin: str = "rules"  # rules (re-checked by conflicts/engine.py) or memory (found by the agent)
    created_at: datetime = Field(default_factory=_now)


class Reminder(SQLModel, table=True):
    __tablename__ = "reminders"
    id: int | None = Field(default=None, primary_key=True)
    wedding_id: int = Field(foreign_key="weddings.id", index=True)
    due_at: datetime
    text: str
    audience: str = "customers"  # customers (everyone who joined the wedding) or planner
    sent: bool = False

class ReminderDelivery(SQLModel, table=True):
    """Tracks reminder delivery to each individual recipient."""
    __tablename__ = "reminder_deliveries"
    __table_args__ = (
        Index("uq_reminder_recipient", "reminder_id", "chat_id", unique=True),
    )

    id: int | None = Field(default=None, primary_key=True)
    reminder_id: int = Field(foreign_key="reminders.id", index=True)
    chat_id: int
    status: str = "pending"  # pending, sent
    sent_at: datetime | None = None

class Draft(SQLModel, table=True):
    """A message the agent wrote; it reaches Telegram only after the planner approves it."""
    __tablename__ = "drafts"
    id: int | None = Field(default=None, primary_key=True)
    wedding_id: int = Field(foreign_key="weddings.id", index=True)
    chat_id: int | None = None  # None: every customer of the wedding
    recipient_type: str = "customer"  # customer, vendor
    request: str = ""
    text: str
    status: str = "pending"  # pending, sent, approved (vendor: planner sends it), rejected
    created_at: datetime = Field(default_factory=_now)

class DraftDelivery(SQLModel, table=True):
    """Tracks delivery of a draft to each individual recipient."""
    __tablename__ = "draft_deliveries"
    __table_args__ = (
        Index("uq_draft_recipient", "draft_id", "chat_id", unique=True),
    )

    id: int | None = Field(default=None, primary_key=True)
    draft_id: int = Field(foreign_key="drafts.id", index=True)
    chat_id: int
    status: str = "pending"  # pending, sent
    sent_at: datetime | None = None

class ChatMessage(SQLModel, table=True):
    """Recent Telegram turns, so follow-ups like "evening" or "and the caterer?" make sense."""
    __tablename__ = "chat_messages"
    id: int | None = Field(default=None, primary_key=True)
    wedding_id: int = Field(foreign_key="weddings.id", index=True)
    chat_id: int = Field(index=True)
    role: str  # customer, assistant
    text: str
    created_at: datetime = Field(default_factory=_now)
