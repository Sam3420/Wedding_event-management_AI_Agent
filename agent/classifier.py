
import json
import logging

from groq import Groq
from shared.config import FAST_MODEL, GROQ_API_KEY

logger = logging.getLogger(__name__)

CATEGORIES = {
    "booking",
    "faq",
    "update",
    "question",
    "greeting",
    "wishlist",
    "other",
}

PROMPT = """
You read messages a family sends to their Indian wedding-planning assistant
and list every intent the message contains. One message can have several.

- booking: asks to reserve, move or cancel a specific venue, vendor or time slot
  on a date. Asking for changes to food, decor or arrangements is NOT booking.
- update: shares new information to remember: a preference, decision,
  constraint, promise, or a change such as a new guest count.
- question: asks anything about the wedding: timings, venue, dress code,
  guest count, what was agreed or promised, who a vendor is.
- greeting: only a greeting or small talk, with nothing else in it.
- wishlist: a mood board or list of many things they want for the wedding
  (decor, venue, food, photos, music...), often with must-haves or nice-to-haves.
- other: none of the above.

Examples:
"Hi, what flowers did the florist agree on? Also we are now 300 guests"
-> {"intents": ["update", "question"]}
"How many guests do we have?" -> {"intents": ["question"]}
"We want marigolds instead of roses" -> {"intents": ["update"]}
"Book Banjara Hall on 14 Jan evening" -> {"intents": ["booking"]}
"Please add a non-veg counter at the reception" -> {"intents": ["update"]}
"Hello!" -> {"intents": ["greeting"]}
"My mood board: flower mandap, a live band, drone shots and a Goa pre-wedding shoot. The mandap is a must-have."
-> {"intents": ["wishlist"]}

If a recent conversation is given, classify only the new message, but use the
conversation to understand short follow-ups: "evening" after the assistant asked
for a booking slot is booking; "and the caterer?" after a question is question.

Return only JSON: {"intents": ["..."]}
"""


def classify_message(text: str, history: str = "") -> list[str]:
    """Every intent in the message, e.g. ["update", "question"]; ["other"] when unsure."""
    if not text or not text.strip():
        return ["other"]

    if not GROQ_API_KEY:
        logger.error("GROQ_API_KEY is missing")
        return ["other"]

    try:
        client = Groq(api_key=GROQ_API_KEY)

        response = client.chat.completions.create(
            model=FAST_MODEL,
            reasoning_effort="none",  # qwen: answer straight away, no thinking tokens
            max_tokens=60,
            messages=[
                {"role": "system", "content": PROMPT},
                {"role": "user", "content": (
                    f"Recent conversation:\n{history}\n\nNew message: {text.strip()}"
                    if history else text.strip())},
            ],
            temperature=0,
            response_format={"type": "json_object"},
        )

        result = json.loads(response.choices[0].message.content)
        raw = result.get("intents") or [result.get("category", "")]
        intents = [str(i).lower().strip() for i in raw if str(i).lower().strip() in CATEGORIES]
        return intents or ["other"]

    except Exception:
        logger.exception("Classification failed")
        return ["other"]
