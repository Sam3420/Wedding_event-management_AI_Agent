import asyncio

import pytest

from conflicts import actions
from db import service


def test_draft_waits_for_approval_then_goes_to_every_customer(reddy, sharma, sent):
    service.register_customer(reddy.invite_code, 111)
    service.register_customer(reddy.invite_code, 222)
    service.register_customer(sharma.invite_code, 333)
    d = service.save_draft(reddy.id, "Sangeet is at 7 pm.", "sangeet reminder")
    assert sent == []  # saving never sends
    out = asyncio.run(actions.approve_draft(d, "Sangeet is at 7:30 pm."))
    assert out["status"] == "sent"
    assert sorted(sent) == [(111, "Sangeet is at 7:30 pm."), (222, "Sangeet is at 7:30 pm.")]
    with pytest.raises(LookupError):  # no double send
        asyncio.run(actions.approve_draft(d))


def test_failed_send_keeps_draft_pending(reddy, monkeypatch):
    service.register_customer(reddy.invite_code, 111)
    d = service.save_draft(reddy.id, "Hello", chat_id=111)

    async def boom(chat_id, text):
        raise RuntimeError("telegram down")

    monkeypatch.setattr(actions, "_send", boom)
    with pytest.raises(RuntimeError):
        asyncio.run(actions.approve_draft(d))
    assert service.drafts(reddy.id, "pending")[0]["id"] == d


def test_no_customers_and_reject(reddy, sent):
    d = service.save_draft(reddy.id, "Hello")
    with pytest.raises(ValueError):
        asyncio.run(actions.approve_draft(d))
    assert actions.reject_draft(d)["status"] == "rejected"
    v = service.save_draft(reddy.id, "Send 220 plates", recipient_type="vendor")
    assert asyncio.run(actions.approve_draft(v))["status"] == "approved" and sent == []

def test_draft_retry_does_not_resend_to_successful_recipients(
    reddy, monkeypatch
):
    service.register_customer(reddy.invite_code, 111)
    service.register_customer(reddy.invite_code, 222)

    draft_id = service.save_draft(reddy.id, "Wedding update")

    delivered = []
    failed_once = False

    async def flaky_send(chat_id, text):
        nonlocal failed_once

        if chat_id == 222 and not failed_once:
            failed_once = True
            raise RuntimeError("Telegram temporarily unavailable")

        delivered.append(chat_id)

    monkeypatch.setattr(actions, "_send", flaky_send)

    with pytest.raises(RuntimeError):
        asyncio.run(actions.approve_draft(draft_id))

    result = asyncio.run(actions.approve_draft(draft_id))

    assert result["status"] == "sent"
    assert delivered.count(111) == 1
    assert delivered.count(222) == 1