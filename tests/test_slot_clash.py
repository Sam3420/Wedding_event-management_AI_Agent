from datetime import date

import pytest
from sqlmodel import select

from db import database
from db.models import Booking
from db.service import create_booking_request, handle_booking_message, register_customer
from shared.contracts import SlotTaken

DAY = date(2027, 1, 14)


def test_second_request_for_same_slot_is_blocked(reddy, sharma):
    first = create_booking_request(reddy.id, "Banjara Hall", DAY, "evening")
    assert first.status == "pending"

    with pytest.raises(SlotTaken) as e:
        create_booking_request(sharma.id, "banjara hall", DAY, "evening")
    assert len(e.value.alternatives) == 2

    with database.session() as s:
        statuses = sorted(b.status for b in s.exec(select(Booking)))
    assert statuses == ["pending", "waitlisted"]


def test_booking_message_from_chat(reddy, sharma):
    register_customer(reddy.invite_code, 111)
    register_customer(sharma.invite_code, 222)
    assert "pending" in handle_booking_message(111, "Book Banjara Hall on 14 Jan evening")
    reply = handle_booking_message(222, "Can we get Banjara Hall 14 Jan evening?")
    assert "already taken" in reply and "Options" in reply

def test_booking_rejects_past_date(reddy):
    with pytest.raises(ValueError, match="past"):
        create_booking_request(
            reddy.id, "Banjara Hall", date(2020, 1, 1), "evening"
        )


@pytest.mark.parametrize("slot", ["night", "lunch", "invalid", ""])
def test_booking_rejects_invalid_slot(reddy, slot):
    with pytest.raises(ValueError, match="slot"):
        create_booking_request(reddy.id, "Banjara Hall", DAY, slot)


@pytest.mark.parametrize("quantity", [0, -1])
def test_booking_rejects_nonpositive_quantity(reddy, quantity):
    with pytest.raises(ValueError, match="quantity"):
        create_booking_request(
            reddy.id, "Banjara Hall", DAY, "evening", quantity=quantity
        )


def test_booking_rejects_nonexistent_wedding():
    with pytest.raises(ValueError, match="wedding"):
        create_booking_request(
            99999, "Banjara Hall", DAY, "evening"
        )

def test_completed_wedding_cannot_create_booking(reddy):
    with database.session() as s:
        wedding = s.get(__import__("db.models", fromlist=["Wedding"]).Wedding, reddy.id)
        wedding.status = "completed"
        s.add(wedding)
        s.commit()

    with pytest.raises(ValueError, match="inactive"):
        create_booking_request(reddy.id, "Banjara Hall", DAY, "evening")