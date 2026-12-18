import pytest
from fastapi.testclient import TestClient

from agent import memory_service
from api.main import app
from db import service
from datetime import date, datetime, timezone

from sqlmodel import select

from db import database
from db.models import (
    Booking, BookingLessonWarning, ConflictRow, Customer, Draft, Fact,
    MemoryOutbox, Reminder, Resource, Wedding,
)

@pytest.fixture
def client():
    return TestClient(app)  # no lifespan: keeps the test engine and skips the reminder loop


def status(wid):
    return next(w["status"] for w in service.list_weddings() if w["id"] == wid)


def test_wrap_up_marks_completed_once(client, monkeypatch, sharma):
    calls = []
    monkeypatch.setattr(memory_service, "wrap_up", lambda wid: calls.append(wid))
    assert client.post(f"/weddings/{sharma.id}/wrap-up").status_code == 200
    assert status(sharma.id) == "completed" and calls == [sharma.id]
    assert client.post(f"/weddings/{sharma.id}/wrap-up").status_code == 409
    assert client.post("/weddings/99/wrap-up").status_code == 404


def test_failed_wrap_up_keeps_wedding_active(client, monkeypatch, reddy):
    def boom(wid):
        raise ValueError("no reflection")

    monkeypatch.setattr(memory_service, "wrap_up", boom)
    assert client.post(f"/weddings/{reddy.id}/wrap-up").status_code == 502
    assert status(reddy.id) == "active"

def test_wrap_up_removes_private_sqlite_data_but_preserves_booking(
    client, monkeypatch, reddy
):
    monkeypatch.setattr(memory_service, "wrap_up", lambda wid: None)

    with database.session() as s:
        venue = s.exec(
            select(Resource).where(Resource.name == "Banjara Hall")
        ).one()

        s.add(Customer(
            chat_id=12345,
            wedding_id=reddy.id,
            name="Private Customer",
            role="bride",
        ))

        booking = Booking(
            wedding_id=reddy.id,
            resource_id=venue.id,
            date=date(2027, 1, 15),
            slot="evening",
            status="confirmed",
            chat_id=12345,
        )
        s.add(booking)
        s.flush()

        s.add(BookingLessonWarning(
            booking_id=booking.id,
            wedding_id=reddy.id,
            lesson_text="Private wedding-specific warning",
        ))

        fact = Fact(
            wedding_id=reddy.id,
            entity="Bride",
            attribute="preference",
            value="Private preference",
            hash="private-fact-hash",
            source="chat",
        )
        s.add(fact)
        s.flush()

        s.add(MemoryOutbox(
            fact_id=fact.id,
            wedding_id=reddy.id,
            memory_text="Private preference",
            source="chat",
        ))

        s.add(Draft(
            wedding_id=reddy.id,
            text="Private draft message",
        ))

        s.add(Reminder(
            wedding_id=reddy.id,
            due_at=datetime.now(timezone.utc),
            text="Private reminder",
        ))

        s.add(ConflictRow(
            wedding_id=reddy.id,
            type="test",
            details="Private conflict details",
        ))
        s.commit()

    response = client.post(f"/weddings/{reddy.id}/wrap-up")
    assert response.status_code == 200

    with database.session() as s:
        wedding = s.get(Wedding, reddy.id)
        assert wedding.status == "completed"

        assert not s.exec(
            select(Customer).where(Customer.wedding_id == reddy.id)
        ).first()

        assert not s.exec(
            select(Fact).where(Fact.wedding_id == reddy.id)
        ).first()

        assert not s.exec(
            select(MemoryOutbox).where(
                MemoryOutbox.wedding_id == reddy.id
            )
        ).first()

        assert not s.exec(
            select(Draft).where(Draft.wedding_id == reddy.id)
        ).first()

        assert not s.exec(
            select(Reminder).where(Reminder.wedding_id == reddy.id)
        ).first()

        assert not s.exec(
            select(ConflictRow).where(ConflictRow.wedding_id == reddy.id)
        ).first()

        assert not s.exec(
            select(BookingLessonWarning).where(
                BookingLessonWarning.wedding_id == reddy.id
            )
        ).first()

        booking = s.exec(
            select(Booking).where(Booking.wedding_id == reddy.id)
        ).one()

        assert booking.status == "confirmed"
        assert booking.slot == "evening"
        assert booking.chat_id is None