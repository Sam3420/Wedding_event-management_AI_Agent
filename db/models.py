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
    can_confirm_changes: bool = True  # False: their guest-count changes are only requests


class Member(SQLModel, table=True):
    """The family roster from the planner's records; who said what, and who can approve changes."""
    __tablename__ = "members"
    telegram_user_id: int = Field(primary_key=True)
    wedding_id: int = Field(foreign_key="weddings.id", index=True)
    name: str
    role: str | None = None
    side: str | None = None
    is_primary: bool = False
    can_confirm_changes: bool = True


class Resource(SQLModel, table=True):
    __tablename__ = "resources"
    id: int | None = Field(default=None, primary_key=True)
    type: str  # venue, caterer, florist, photographer
    name: str = Field(unique=True)
    capacity: int | None = None
    upgrade_to: int | None = None  # resources.id of the bigger venue
    upgrade_cost: int | None = None  # rupees to move to upgrade_to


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


# ---------- budget (all amounts are whole rupees) ----------

class BudgetItem(SQLModel, table=True):
    __tablename__ = "budget_items"
    id: int | None = Field(default=None, primary_key=True)
    wedding_id: int = Field(foreign_key="weddings.id", index=True)
    category: str
    description: str
    amount: int
    is_addon: bool = False  # added after the original plan (scope creep)
    requested_by: int | None = None  # members.telegram_user_id
    requested_on: Date | None = None
    reason: str | None = None
    status: str = "committed"  # committed, removed


class CostDriver(SQLModel, table=True):
    """How a guest-count change moves money: per_guest, rooms or capacity."""
    __tablename__ = "cost_drivers"
    id: int | None = Field(default=None, primary_key=True)
    wedding_id: int = Field(foreign_key="weddings.id", index=True)
    category: str
    kind: str
    label: str
    rate: int | None = None
    out_of_town_ratio: float | None = None
    guests_per_room: int | None = None
    nights: int | None = None
    room_rate: int | None = None


class SavingsOption(SQLModel, table=True):
    __tablename__ = "savings_options"
    id: str = Field(primary_key=True)  # e.g. R1
    wedding_id: int = Field(foreign_key="weddings.id", index=True)
    category: str
    description: str
    saving: int
    affects_item: int | None = None  # budget_items.id
    needs_ok_from: int | None = None  # members.telegram_user_id
    status: str = "available"  # available, applied


class PastWedding(SQLModel, table=True):
    """Finished weddings, client names removed: planned vs actual per category."""
    __tablename__ = "past_weddings"
    id: str = Field(primary_key=True)
    month: str
    guests: int
    late_guest_change: bool = False
    planned: dict = Field(default_factory=dict, sa_column=Column(JSON))
    actual: dict = Field(default_factory=dict, sa_column=Column(JSON))


class BudgetProposal(SQLModel, table=True):
    """Cuts the agent proposes; nothing changes until the planner approves."""
    __tablename__ = "budget_proposals"
    id: int | None = Field(default=None, primary_key=True)
    wedding_id: int = Field(foreign_key="weddings.id", index=True)
    kind: str  # guest_change, savings
    old_count: int | None = None
    new_count: int | None = None
    impact: list = Field(default_factory=list, sa_column=Column(JSON))  # [{category, description, amount}]
    impact_total: int = 0
    gap: int = 0  # rupees the cuts must close
    option_ids: list = Field(default_factory=list, sa_column=Column(JSON))
    saving: int = 0
    protected: list = Field(default_factory=list, sa_column=Column(JSON))  # [{category, said, source, date}]
    needs_ok_from: list = Field(default_factory=list, sa_column=Column(JSON))  # [{name, role, item, asked_on}]
    lesson: str | None = None
    explanation: str = ""
    status: str = "pending"  # pending, approved, rejected, superseded
    created_at: datetime = Field(default_factory=_now)


# ---------- wishlist reality check ----------

class PriceItem(SQLModel, table=True):
    """The planner's price book: things clients ask for, priced from past weddings."""
    __tablename__ = "price_items"
    id: str = Field(primary_key=True)  # e.g. mandap_fresh_flower
    name: str
    category: str
    unit: str  # fixed, per_guest


class PriceObservation(SQLModel, table=True):
    """What an item actually cost at one finished wedding; wrap-up adds new rows."""
    __tablename__ = "price_observations"
    __table_args__ = (Index("uq_item_wedding", "item_id", "past_wedding", unique=True),)
    id: int | None = Field(default=None, primary_key=True)
    item_id: str = Field(foreign_key="price_items.id", index=True)
    past_wedding: str  # P1..P6, or wedding-<id> for weddings wrapped up in the app
    month: str
    guests: int
    quoted: int | None = None
    actual: int


class Lookalike(SQLModel, table=True):
    """A cheaper swap that worked at a past wedding, with the evidence the agent cites."""
    __tablename__ = "lookalikes"
    from_item: str = Field(primary_key=True, foreign_key="price_items.id")
    to_item: str = Field(foreign_key="price_items.id")
    evidence: str
    seen_at: str | None = None


class WishlistItem(SQLModel, table=True):
    __tablename__ = "wishlist_items"
    __table_args__ = (Index("uq_wedding_wish", "wedding_id", "wish", unique=True),)
    id: int | None = Field(default=None, primary_key=True)
    wedding_id: int = Field(foreign_key="weddings.id", index=True)
    wish: str
    item_id: str | None = None  # None: no price-book match, needs a quote
    tag: str = "want"  # must (never changed), want (swap only), nice (swap or drop)
    status: str = "wished"  # wished, kept, swapped, dropped, needs_quote
    replaced_by: str | None = None
    override: str | None = None  # planner's keep / swap / drop, fixed when the plan is refitted
    actual: int | None = None  # final bill, recorded into price_observations at wrap-up


class PlannerSetting(SQLModel, table=True):
    __tablename__ = "planner_settings"
    key: str = Field(primary_key=True)
    value: str


class RealityText(SQLModel, table=True):
    """LLM texts for one plan, so reloading the page doesn't spend Groq tokens again."""
    __tablename__ = "reality_texts"
    wedding_id: int = Field(primary_key=True, foreign_key="weddings.id")
    plan_key: str
    summary: str
    client_draft: str
