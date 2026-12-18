from sqlmodel import select

from agent import fact_service
from db import database
from db.models import MemoryOutbox


def test_failed_memory_write_retries_when_fact_is_duplicate(
    reddy, monkeypatch
):
    calls = []

    monkeypatch.setattr(
        fact_service,
        "extract_facts",
        lambda text, wedding_name: [
            {
                "entity": "Bride",
                "attribute": "constraint",
                "value": "dislikes carnations",
            }
        ],
    )

    def fake_remember(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise RuntimeError("Hindsight unavailable")

    monkeypatch.setattr(fact_service, "remember", fake_remember)

    first = fact_service.process_message(
        reddy.id, "Reddy wedding", "Bride dislikes carnations", "Test"
    )
    assert first[0]["status"] == "new"
    assert first[0]["memory_status"] == "failed"

    with database.session() as s:
        entry = s.exec(select(MemoryOutbox)).one()
        assert entry.status == "pending"
        assert entry.attempts == 1
        assert entry.last_error == "Hindsight unavailable"

    second = fact_service.process_message(
        reddy.id, "Reddy wedding", "Bride dislikes carnations", "Test"
    )
    assert second[0]["status"] == "duplicate"
    assert second[0]["memory_status"] == "synced"
    assert len(calls) == 2

    with database.session() as s:
        entry = s.exec(select(MemoryOutbox)).one()
        assert entry.status == "synced"
        assert entry.attempts == 2
        assert entry.last_error is None
        assert entry.synced_at is not None