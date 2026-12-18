from datetime import date

from db import database
from db.models import Booking, Fact, Wedding
from db.service import record_fact, top_conflicts
from conflicts.actions import resolve_conflict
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

    # planner approves the bigger hall: booking moves, conflict closes
    cap = conflicts["capacity"]
    resolve_conflict(cap["id"], 0)
    with database.session() as s:
        assert s.get(Booking, 1).resource_id == 2
    assert "capacity" not in {c["type"] for c in top_conflicts(reddy.id)}


def test_invoice_against_promise(reddy):
    record_fact(reddy.id, "Petal Studio", "promise", "Hydrangeas instead of lilies", "voice note")
    record_fact(reddy.id, "Petal Studio", "invoice", "200 stems of lilies", "invoice pdf")
    from conflicts.engine import run_conflict_checks

    assert any(c.type == "broken_promise" for c in run_conflict_checks(reddy.id))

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
