
import logging
from datetime import datetime, timezone

from agent.extractor import extract_facts
from agent.memory_service import remember
from db import service

logger = logging.getLogger(__name__)


def process_message(
    wedding_id: int,
    wedding_name: str,
    text: str,
    source: str,
) -> list[dict]:

    facts = extract_facts(text, wedding_name)
    results = []
    memory_candidates = []

    for fact in facts:
        try:
            result = service.record_fact(
                wedding_id=wedding_id,
                entity=fact["entity"],
                attribute=fact["attribute"],
                value=fact["value"],
                source=source,
            )

            item = {
                **fact,
                "status": result.status,
                "fact_id": result.fact_id,
                "previous_value": result.previous_value,
                "message": result.message,
                "memory_status": "skipped",
            }

            results.append(item)

            if result.status in ("new", "changed"):
                if result.status == "changed":
                    memory_text = (
                        f"{fact['entity']} {fact['attribute']} "
                        f"changed from {result.previous_value} "
                        f"to {fact['value']}."
                    )
                else:
                    memory_text = (
                        f"{fact['entity']}: "
                        f"{fact['attribute']} is {fact['value']}."
                    )

                memory_candidates.append((item, memory_text))

        except Exception:
            logger.exception("Could not process extracted fact")

    # Store all eligible facts in one Hindsight request.
    if memory_candidates:
        combined_memory = "\n".join(
            memory_text for _, memory_text in memory_candidates
        )

        try:
            remember(
                wedding_id=wedding_id,
                text=combined_memory,
                source=source,
                ts=datetime.now(timezone.utc).isoformat(),
            )

            for item, _ in memory_candidates:
                item["memory_status"] = "stored"

        except Exception:
            logger.exception("Could not store combined Hindsight memory")

            for item, _ in memory_candidates:
                item["memory_status"] = "failed"

    return results
