
import json
import logging

from groq import Groq
from shared.config import AGENT_MODEL, GROQ_API_KEY

logger = logging.getLogger(__name__)

EXTRACTION_PROMPT = """
You extract explicit, useful facts from messages sent to an
Indian wedding-planning assistant.

Extract facts about:
- Guest count
- Budget
- Preferences and constraints
- Venue and event details
- Vendor decisions
- Promises and commitments
- Changes to previously stated information
- Important requirements of guests or family members

Return ONLY valid JSON in this format:

{
  "facts": [
    {
      "entity": "Reddy wedding",
      "attribute": "guest_count",
      "value": "300"
    }
  ]
}

Rules:
1. Extract only information explicitly stated or clearly implied.
2. Never invent names, dates, values or decisions.
3. Use concise entity names.
4. Use snake_case for attributes.
5. Values must be strings.
6. If the message contains no useful wedding fact, return {"facts": []}.
7. Do not extract greetings, casual conversation or questions
   as facts.
8. Extract multiple facts when the message contains multiple
   distinct pieces of information.
9. When someone says a budget area must not be cut, or can be cut or
   kept simple, extract entity = the area, one of: venue, catering,
   decor, photography, entertainment, makeup_attire, logistics,
   invitations (food -> catering, flowers -> decor, photos -> photography,
   DJ/band/music -> entertainment, rooms/cars -> logistics);
   attribute = "budget_priority"; value = "non_negotiable" or "flexible".
"""


def extract_facts(text: str, wedding_name: str) -> list[dict]:
    """
    Extract structured wedding facts from a message.

    Returns:
        [
            {
                "entity": str,
                "attribute": str,
                "value": str
            }
        ]
    """

    if not text or not text.strip():
        return []

    if not GROQ_API_KEY:
        logger.error("GROQ_API_KEY is missing")
        return []

    try:
        client = Groq(api_key=GROQ_API_KEY)

        response = client.chat.completions.create(
            model=AGENT_MODEL,
            reasoning_effort="low",  # gpt-oss: reasoning tokens count toward the 8k/min limit
            messages=[
                {
                    "role": "system",
                    "content": EXTRACTION_PROMPT,
                },
                {
                    "role": "user",
                    "content": (
                        f"Wedding: {wedding_name}\n"
                        f"Message: {text.strip()}"
                    ),
                },
            ],
            temperature=0,
            response_format={"type": "json_object"},
        )

        result = json.loads(
            response.choices[0].message.content
        )

        facts = result.get("facts", [])

        if not isinstance(facts, list):
            return []

        cleaned = []

        for fact in facts:
            if not isinstance(fact, dict):
                continue

            entity = fact.get("entity")
            attribute = fact.get("attribute")
            value = fact.get("value")

            if not all(
                isinstance(v, str) and v.strip()
                for v in (entity, attribute, value)
            ):
                continue

            cleaned.append({
                "entity": entity.strip(),
                "attribute": attribute.strip().lower(),
                "value": value.strip(),
            })

        return cleaned

    except Exception:
        logger.exception("Fact extraction failed")
        return []
