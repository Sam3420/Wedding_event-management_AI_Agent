
from datetime import date

from sqlmodel import select

from db import database
from db.models import Booking, ConflictRow, Fact, Wedding
from db.service import record_fact, top_conflicts
from conflicts.actions import reject_conflict, resolve_conflict
from tests.conftest import book

DAY = date(2027, 1, 15)


def test_guest_count_change_creates_conflicts(reddy):
    book(reddy.id, 1, DAY, "evening")  # Banjara Hall, capacity 250
    book(reddy.id, 3, DAY, "evening", quantity=220)  # caterer, 220 plates
    first = record_fact(reddy.id, "Reddy wedding", "guest_count", "220", "form")

    result = record_fact(reddy.id, "Reddy wedding", "guest_count", "280", "chat")
    assert result.status == "changed" and result.previous_value == "220"

    with database.session() as s:
        assert s.get(Fact, first.fact_id).superseded_by == result.fact_id
        assert s.get(Wedding, reddy.id).guest_count == 280

    conflicts = {c["type"]: c for c in top_conflicts(reddy.id)}
    assert "30 over" in conflicts["capacity"]["details"]
    assert "short by 60 plates" in conflicts["catering"]["details"]

    # Planner approves the bigger hall: booking moves, conflict closes
    cap = conflicts["capacity"]
    resolve_conflict(cap["id"], 0)

    with database.session() as s:
        assert s.get(Booking, 1).resource_id == 2

    assert "capacity" not in {c["type"] for c in top_conflicts(reddy.id)}


def test_invoice_against_promise(reddy):
    record_fact(
        reddy.id,
        "Petal Studio",
        "promise",
        "Hydrangeas instead of lilies",
        "voice note",
    )
    record_fact(
        reddy.id,
        "Petal Studio",
        "invoice",
        "200 stems of lilies",
        "invoice pdf",
    )

    from conflicts.engine import run_conflict_checks

    assert any(
        c.type == "broken_promise"
        for c in run_conflict_checks(reddy.id)
    )


def test_duplicate_guest_count_repairs_wedding_summary(reddy):
    record_fact(reddy.id, "Reddy wedding", "guest_count", "280", "chat")

    # Simulate a stale wedding summary with the fact already stored.
    with database.session() as s:
        wedding = s.get(Wedding, reddy.id)
        wedding.guest_count = 220
        s.add(wedding)
        s.commit()

    result = record_fact(reddy.id, "Reddy wedding", "guest_count", "280", "chat")

    assert result.status == "duplicate"

    with database.session() as s:
        assert s.get(Wedding, reddy.id).guest_count == 280


def test_first_guest_count_fact_checks_existing_wedding_baseline():
    from db.service import create_wedding

    wedding, _ = create_wedding(
        "New wedding",
        date(2027, 2, 15),
        guest_count=220,
    )

    book(wedding.id, 1, date(2027, 2, 15), "evening")
    book(
        wedding.id,
        3,
        date(2027, 2, 15),
        "evening",
        quantity=220,
    )

    result = record_fact(
        wedding.id,
        "New wedding",
        "guest_count",
        "280",
        "chat",
    )

    assert result.status == "changed"

    # Verify that the original wedding guest count became a baseline fact.
    with database.session() as s:
        facts = s.exec(
            select(Fact).where(
                Fact.wedding_id == wedding.id,
                Fact.attribute == "guest_count",
            )
        ).all()

        baseline = next(f for f in facts if f.value == "220")
        updated = next(f for f in facts if f.value == "280")

        assert baseline.source == "wedding_record"
        assert baseline.superseded_by == updated.id
        assert updated.source == "chat"
        assert updated.superseded_by is None

        # There should be exactly one active guest-count fact.
        active_facts = [
            f for f in facts
            if f.superseded_by is None
        ]
        assert len(active_facts) == 1

        assert s.get(Wedding, wedding.id).guest_count == 280

    # Verify that the first change also triggers conflict detection.
    conflicts = {
        c["type"]: c
        for c in top_conflicts(wedding.id)
    }

    assert "capacity" in conflicts
    assert "30 over" in conflicts["capacity"]["details"]
    assert "catering" in conflicts
    assert "short by 60 plates" in conflicts["catering"]["details"]

def test_stale_conflicts_close_when_guest_count_returns_to_baseline(reddy):
    book(reddy.id, 1, DAY, "evening")
    book(reddy.id, 3, DAY, "evening", quantity=220)

    # Establish the initial guest count, then increase it.
    record_fact(reddy.id, "Reddy wedding", "guest_count", "220", "form")
    record_fact(reddy.id, "Reddy wedding", "guest_count", "280", "chat")

    conflicts = {
        c["type"]: c
        for c in top_conflicts(reddy.id)
    }

    assert "capacity" in conflicts
    assert "catering" in conflicts

    # Guest count returns to 220. Both problems should disappear.
    result = record_fact(
        reddy.id,
        "Reddy wedding",
        "guest_count",
        "220",
        "chat",
    )

    assert result.status == "changed"

    remaining = {
        c["type"]
        for c in top_conflicts(reddy.id)
    }

    assert "capacity" not in remaining
    assert "catering" not in remaining

def test_rejected_conflict_stays_rejected(reddy):
    book(reddy.id, 1, DAY, "evening")
    book(reddy.id, 3, DAY, "evening", quantity=220)

    record_fact(reddy.id, "Reddy wedding", "guest_count", "220", "form")
    record_fact(reddy.id, "Reddy wedding", "guest_count", "280", "chat")

    conflicts = {
        c["type"]: c
        for c in top_conflicts(reddy.id)
    }

    capacity = conflicts["capacity"]

    # Planner manually rejects the capacity conflict.
    reject_conflict(capacity["id"])

    # Guest count changes, triggering another conflict check.
    record_fact(reddy.id, "Reddy wedding", "guest_count", "220", "chat")

    # The engine must not change the planner's rejection.
    with database.session() as s:
        rejected = s.get(ConflictRow, capacity["id"])
        assert rejected.status == "rejected"

def test_invoice_does_not_conflict_with_another_vendors_promise(reddy):
    record_fact(
        reddy.id,
        "Petal Studio",
        "promise",
        "Hydrangeas instead of lilies",
        "voice note",
    )

    record_fact(
        reddy.id,
        "Royal Caterers",
        "invoice",
        "Invoice includes lilies",
        "invoice pdf",
    )

    from conflicts.engine import run_conflict_checks

    conflicts = run_conflict_checks(reddy.id)

    assert not any(c.type == "broken_promise" for c in conflicts)