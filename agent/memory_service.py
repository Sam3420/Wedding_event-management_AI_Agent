
import logging
from datetime import datetime, timezone

from hindsight_client import Hindsight

from shared.config import HINDSIGHT_API_URL

logger = logging.getLogger(__name__)

SHARED_BANK_ID = "shared-lessons"
PLANNER_LESSONS_BANK = "planner-lessons"  # budget lessons; planner-only, never in customer replies


def get_client() -> Hindsight:
    """Create a Hindsight API client."""
    return Hindsight(base_url=HINDSIGHT_API_URL)


def wedding_bank_id(wedding_id: int) -> str:
    """Return the isolated memory bank ID for a wedding."""
    return f"wedding-{wedding_id}"


def create_wedding_bank(wedding_id: int, wedding_name: str):
    """Create a dedicated Hindsight bank for a wedding."""
    client = get_client()
    try:
        return client.create_bank(
            bank_id=wedding_bank_id(wedding_id),
            name=wedding_name,
            mission=(
                "Remember wedding-specific preferences, promises, "
                "constraints, decisions and important changes. "
                "Preserve dates and sources. Never invent facts."
            ),
        )
    finally:
        client.close()


def create_shared_bank():
    """Create the planner's shared lessons bank."""
    client = get_client()
    try:
        return client.create_bank(
            bank_id=SHARED_BANK_ID,
            name="Shared Wedding Planning Lessons",
            mission=(
                "Store reusable, anonymised lessons from completed "
                "weddings. Never retain customer or family names "
                "or private identifying information."
            ),
        )
    finally:
        client.close()


def remember(
    wedding_id: int,
    text: str,
    source: str = "unknown",
    ts: str | None = None,
):
    """Store a memory in the correct wedding's private bank."""
    if not text or not text.strip():
        return None

    client = get_client()
    try:
        return client.retain(
            bank_id=wedding_bank_id(wedding_id),
            content=text.strip(),
            timestamp=ts or datetime.now(timezone.utc).isoformat(),
            context=f"Source: {source}",
            metadata={
                "wedding_id": str(wedding_id),
                "source": source,
            },
            tags=["wedding", str(wedding_id)],
        )
    except Exception:
        logger.exception("Could not retain wedding memory")
        raise
    finally:
        client.close()


def recall_for(wedding_id: int, query: str):
    """Retrieve memories only from the requested wedding's bank."""
    client = get_client()
    try:
        return client.recall(
            bank_id=wedding_bank_id(wedding_id),
            query=query,
            budget="low",
            max_tokens=1500,
        )
    except Exception:
        logger.exception("Could not recall wedding memory")
        raise
    finally:
        client.close()


def recall_lessons(query: str):
    """Retrieve reusable lessons from the shared bank."""
    client = get_client()
    try:
        return client.recall(
            bank_id=SHARED_BANK_ID,
            query=query,
            budget="low",
            max_tokens=1000,
            rerank={"prune": True},
        )
    except Exception:
        logger.exception("Could not recall shared lessons")
        raise
    finally:
        client.close()


def remember_planner_lesson(text: str, context: str, ts: str):
    client = get_client()
    try:
        return client.retain(bank_id=PLANNER_LESSONS_BANK, content=text, context=context,
                             timestamp=ts, tags=["lesson"])
    finally:
        client.close()


def recall_planner_lessons(query: str):
    client = get_client()
    try:
        return client.recall(bank_id=PLANNER_LESSONS_BANK, query=query, budget="low", max_tokens=800)
    finally:
        client.close()


def wrap_up(wedding_id: int):
    """
    Reflect on a completed wedding, save anonymised lessons,
    and delete its private memory bank.
    """
    client = get_client()

    try:
        bank_id = wedding_bank_id(wedding_id)

        reflection = client.reflect(
            bank_id=bank_id,
            query=(
                "Identify reusable wedding-planning lessons about "
                "vendor reliability, scheduling, logistics, common "
                "mistakes and successful solutions. Always name the "
                "vendor or venue business and its type, e.g. "
                "'Petal Studio (florist) invoiced lilies despite "
                "promising hydrangeas', because future weddings may "
                "book them. Remove the names of family members, guests and "
                "customers, and all private family information. "
                "Write each lesson as its own line starting with '- '."
            ),
            budget="low",
            max_tokens=1500,
            # search the stored facts themselves: observations are off to save tokens,
            # and without this reflect searches those, finds nothing and writes generic advice
            fact_types=["world", "experience"],
            exclude_mental_models=True,
        )

        # Extract the reflection text from the SDK response.
        if hasattr(reflection, "model_dump"):
            data = reflection.model_dump()
        elif isinstance(reflection, dict):
            data = reflection
        else:
            data = {"result": str(reflection)}

        lesson_text = (
            data.get("text")
            or data.get("response")
            or data.get("result")
            or data.get("content")
        )

        # A refusal ("I don't have any information") is not a lesson: keep the memory.
        lines = [l for l in str(lesson_text or "").splitlines() if l.strip().startswith(("- ", "* ", "• "))]
        if not lines:
            raise ValueError(
                "Hindsight returned no usable lessons. "
                "Private wedding memory has NOT been deleted."
            )
        lesson_text = "\n".join("- " + l.strip()[2:].strip() for l in lines)

        # Create the shared bank if it does not already exist.
        try:
            client.create_bank(
                bank_id=SHARED_BANK_ID,
                name="Shared Wedding Planning Lessons",
                mission=(
                    "Store reusable, anonymised wedding-planning "
                    "lessons without personal identifying details."
                ),
            )
        except Exception:
            logger.info("Shared lessons bank may already exist.")

        client.retain(
            bank_id=SHARED_BANK_ID,
            content=str(lesson_text),
            timestamp=datetime.now(timezone.utc).isoformat(),
            context="Anonymised lessons from a completed wedding",
            metadata={"type": "anonymised_lesson"},
            tags=["shared-lesson"],
        )

        # Delete private data only after lessons have been saved.
        client.delete_bank(bank_id=bank_id)
        return {"lessons": str(lesson_text)}

    except Exception:
        logger.exception("Wedding wrap-up failed")
        raise
    finally:
        client.close()
