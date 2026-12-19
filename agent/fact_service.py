
import logging
from datetime import datetime, timezone

from sqlmodel import select

from agent.extractor import extract_facts
from agent.memory_service import remember
from db import database, service
from db.models import MemoryOutbox

logger = logging.getLogger(__name__)


def sync_pending_memories(wedding_id: int) -> None:
    """Push this wedding's unsynced facts to Hindsight. Never raises: failures stay pending."""
    # Load every pending memory for this wedding, including previous failures.
    with database.session() as s:
        pending = s.exec(
            select(MemoryOutbox)
            .where(
                MemoryOutbox.wedding_id == wedding_id,
                MemoryOutbox.status == "pending",
            )
            .order_by(MemoryOutbox.created_at)
        ).all()

        pending_ids = [entry.id for entry in pending]
        combined_memory = "\n".join(
            entry.memory_text for entry in pending
        )

    if pending:
        try:
            remember(
                wedding_id=wedding_id,
                text=combined_memory,
                source="; ".join(sorted({entry.source for entry in pending})),
                ts=datetime.now(timezone.utc).isoformat(),
            )

            # Mark entries synced only after Hindsight succeeds.
            with database.session() as s:
                entries = s.exec(
                    select(MemoryOutbox).where(
                        MemoryOutbox.id.in_(pending_ids)
                    )
                ).all()

                now = datetime.now(timezone.utc)

                for entry in entries:
                    entry.status = "synced"
                    entry.attempts += 1
                    entry.last_error = None
                    entry.synced_at = now
                    s.add(entry)

                s.commit()

        except Exception as exc:
            logger.exception("Could not sync pending Hindsight memories")

            try:
                with database.session() as s:
                    entries = s.exec(
                        select(MemoryOutbox).where(
                            MemoryOutbox.id.in_(pending_ids)
                        )
                    ).all()

                    for entry in entries:
                        entry.attempts += 1
                        entry.last_error = str(exc)[:1000]
                        s.add(entry)

                    s.commit()
            except Exception:
                logger.exception("Could not update memory outbox retry metadata")


def process_message(
    wedding_id: int,
    wedding_name: str,
    text: str,
    source: str,
    tentative: bool = False,
) -> list[dict]:
    """tentative: a "maybe", or a family member who can't confirm changes; a guest count
    is then stored as a request and the wedding's count stays as it is."""

    facts = extract_facts(text, wedding_name)
    results = []

    for fact in facts:
        if tentative and fact.get("attribute") == "guest_count":
            fact = {**fact, "attribute": "guest_count_request"}
        try:
            result = service.record_fact(
                wedding_id=wedding_id,
                entity=fact["entity"],
                attribute=fact["attribute"],
                value=fact["value"],
                source=source,
            )

            results.append({
                **fact,
                "status": result.status,
                "fact_id": result.fact_id,
                "previous_value": result.previous_value,
                "message": result.message,
                "memory_status": "skipped",
            })

        except Exception:
            logger.exception("Could not process extracted fact")

    sync_pending_memories(wedding_id)

    # Report the sync status for each fact processed in this message.
    with database.session() as s:
        for item in results:
            if item["fact_id"] is None:
                continue

            entry = s.exec(
                select(MemoryOutbox).where(
                    MemoryOutbox.fact_id == item["fact_id"]
                )
            ).first()

            if entry:
                item["memory_status"] = entry.status
                if entry.status == "pending":
                    item["memory_status"] = "failed"

    return results
