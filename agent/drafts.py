import logging

from groq import Groq
from shared.config import AGENT_MODEL, GROQ_API_KEY
from agent.answers import memory_text
from agent.memory_service import recall_for, recall_lessons
from agent.prompts import DRAFT_SYSTEM_PROMPT

logger = logging.getLogger(__name__)


def generate_draft(
    wedding_id: int,
    request: str,
    recipient_type: str = "customer",
) -> dict:
    """Generate a message draft using wedding-specific memories."""

    if recipient_type not in ("customer", "vendor"):
        raise ValueError("recipient_type must be customer or vendor")

    if not GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY is missing")

    memory_context = memory_text(recall_for(wedding_id, request))
    try:  # the shared bank only exists after the first wrap-up
        lessons = memory_text(recall_lessons(request))
    except Exception:
        logger.info("No shared lessons available")
        lessons = ""

    client = Groq(api_key=GROQ_API_KEY)
    response = client.chat.completions.create(
        model=AGENT_MODEL,
        reasoning_effort="low",  # gpt-oss: reasoning tokens count toward the 8k/min limit
        messages=[
            {"role": "system", "content": DRAFT_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"Recipient: {recipient_type}\n"
                    f"Request: {request}\n"
                    f"Relevant wedding memories:\n{memory_context}\n\n"
                    f"Lessons from past weddings (general advice, not facts about "
                    f"this wedding):\n{lessons or 'none'}\n\n"
                    "Draft an appropriate message. Do not send it."
                ),
            },
        ],
        temperature=0.3,
    )

    draft = response.choices[0].message.content
    if not draft:
        raise RuntimeError("The model returned an empty draft")

    return {
        "wedding_id": wedding_id,
        "recipient_type": recipient_type,
        "request": request,
        "memories_used": memory_context,
        "draft": draft.strip(),
        "status": "pending_approval",
    }
