
import json
import logging

from groq import Groq
from shared.config import GROQ_API_KEY

logger = logging.getLogger(__name__)

CATEGORIES = {
    "booking",
    "faq",
    "update",
    "question",
    "greeting",
    "other",
}

PROMPT = """
You classify messages sent to an Indian wedding-planning assistant.

Choose exactly one category:

- booking: requesting, changing, or cancelling a booking.
- faq: asking for known wedding information, such as dates, timings,
  venue address, dress code, guest count or arrangements.
- update: sharing a new preference, decision, constraint, promise or change.
- question: asking about previous conversations, decisions or commitments.
- greeting: greetings and casual social messages.
- other: anything else.

Return only JSON in this format:
{"category": "one_category"}
"""


def classify_message(text: str) -> str:
    if not text or not text.strip():
        return "other"

    if not GROQ_API_KEY:
        logger.error("GROQ_API_KEY is missing")
        return "other"

    try:
        client = Groq(api_key=GROQ_API_KEY)

        response = client.chat.completions.create(
            model="openai/gpt-oss-120b",
            messages=[
                {"role": "system", "content": PROMPT},
                {"role": "user", "content": text.strip()},
            ],
            temperature=0,
            response_format={"type": "json_object"},
        )

        result = json.loads(response.choices[0].message.content)
        category = result.get("category", "").lower().strip()

        return category if category in CATEGORIES else "other"

    except Exception:
        logger.exception("Classification failed")
        return "other"
