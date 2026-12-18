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
