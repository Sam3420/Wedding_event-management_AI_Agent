import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from conflicts import actions
from db import service

NOW = datetime(2027, 1, 13, 5, 0, tzinfo=timezone.utc)


def test_due_reminder_goes_to_customers_once(reddy, sharma, sent):
    service.register_customer(reddy.invite_code, 111)
    service.register_customer(sharma.invite_code, 333)
    service.add_reminder(reddy.id, NOW - timedelta(minutes=5), "Mehendi at 4 pm")
    service.add_reminder(reddy.id, NOW + timedelta(days=1), "Wedding day")
    assert asyncio.run(actions.send_due_reminders(NOW)) == 1
    assert sent == [(111, "Reminder: Mehendi at 4 pm")]
    assert asyncio.run(actions.send_due_reminders(NOW)) == 0  # never twice
    assert [r["sent"] for r in service.reminders(reddy.id)] == [True, False]


def test_planner_reminder_and_no_recipients(reddy, sent, monkeypatch):
    service.add_reminder(reddy.id, NOW, "Call florist", "planner")
    assert asyncio.run(actions.send_due_reminders(NOW)) == 0  # no PLANNER_CHAT_ID: waits
    monkeypatch.setattr(actions, "PLANNER_CHAT_ID", "999")
    assert asyncio.run(actions.send_due_reminders(NOW)) == 1
    assert sent == [(999, "Reminder: Call florist")]


def test_failed_send_retries_and_bad_input(reddy, monkeypatch):
    service.register_customer(reddy.invite_code, 111)
    service.add_reminder(reddy.id, NOW, "Hello")

    async def boom(chat_id, text):
        raise RuntimeError("telegram down")

    monkeypatch.setattr(actions, "_send", boom)
    assert asyncio.run(actions.send_due_reminders(NOW)) == 0
    assert service.reminders(reddy.id)[0]["sent"] is False
    with pytest.raises(ValueError):
        service.add_reminder(reddy.id, datetime(2027, 1, 1), "naive time")

def test_reminder_retry_does_not_resend_to_successful_recipients(
    reddy, monkeypatch
):
    service.register_customer(reddy.invite_code, 111)
    service.register_customer(reddy.invite_code, 222)
    service.add_reminder(reddy.id, NOW, "Wedding update")

    delivered = []
    failed_once = False

    async def flaky_send(chat_id, text):
        nonlocal failed_once

        if chat_id == 222 and not failed_once:
            failed_once = True
            raise RuntimeError("Telegram temporarily unavailable")

        delivered.append(chat_id)

    monkeypatch.setattr(actions, "_send", flaky_send)

    assert asyncio.run(actions.send_due_reminders(NOW)) == 0
    assert asyncio.run(actions.send_due_reminders(NOW)) == 1

    assert delivered.count(111) == 1
    assert delivered.count(222) == 1