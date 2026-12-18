from __future__ import annotations  # field "date" shadows the type in Wedding without this

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Literal, Protocol


# --------------------------------------------------
# Shared data structures
# --------------------------------------------------

@dataclass
class Wedding:
    id: int
    name: str
    date: date | None = None
    venue: str | None = None
    guest_count: int | None = None
    budget: float | None = None
    invite_code: str | None = None
    bank_id: str | None = None
    status: str = "active"


@dataclass
class Booking:
    id: int
    wedding_id: int
    resource_id: int
    date: date
    slot: str
    status: Literal[
        "pending", "confirmed", "rejected", "waitlisted"
    ] = "pending"


@dataclass
class FactResult:
    status: Literal["new", "duplicate", "changed"]
    fact_id: int | None = None
    previous_value: str | None = None
    message: str | None = None


@dataclass
class Conflict:
    id: int
    wedding_id: int
    type: str
    details: str
    options: list[str] = field(default_factory=list)
    score: float = 0.0
    status: str = "open"


@dataclass
class MemoryItem:
    text: str
    source: str | None = None
    timestamp: datetime | None = None


# --------------------------------------------------
# Shared exceptions
# --------------------------------------------------

class SlotTaken(Exception):
    """Raised when a requested booking slot is unavailable."""
    pass


# --------------------------------------------------
# Function contracts
# --------------------------------------------------

class DatabaseContract(Protocol):
    """Functions implemented by Builder B."""

    def get_wedding_for_chat(
        self, chat_id: int
    ) -> Wedding | None:
        ...
    def register_customer(
        self,
        invite_code: str,
        chat_id: int,
        name: str | None = None,
        role: str | None = None,
    ) -> Wedding | None:
        ...
    def create_booking_request(
        self,
        wedding_id: int,
        resource: str,
        date: date,
        slot: str,
    ) -> Booking:
        ...

    def record_fact(
        self,
        wedding_id: int,
        entity: str,
        attribute: str,
        value: str,
        source: str,
    ) -> FactResult:
        ...

    def run_conflict_checks(
        self, wedding_id: int
    ) -> list[Conflict]:
        ...

    def handle_booking_message(
        self, chat_id: int, text: str
    ) -> str:
        ...


class MemoryContract(Protocol):
    """Functions implemented by Builder A."""

    def remember(
        self,
        wedding_id: int,
        text: str,
        source: str,
        ts: datetime,
    ) -> None:
        ...

    def recall_for(
        self, wedding_id: int, query: str
    ) -> list[MemoryItem]:
        ...

    def recall_lessons(
        self, query: str
    ) -> list[MemoryItem]:
        ...

    def wrap_up(
        self, wedding_id: int
    ) -> None:
        ...


class BotContract(Protocol):
    """Telegram messaging function implemented by Builder A."""

    def send_to_customer(
        self, chat_id: int, text: str
    ) -> None:
        ...
