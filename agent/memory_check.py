"""The agent compares each new message with what it remembers and flags contradictions.

This is where memory drives decisions: a florist's invoice is checked against the
promise from a voice note months ago, and one relative's instruction against another's.
"""

import json
import logging
from datetime import datetime, timezone

from groq import Groq

from agent.answers import memory_text
from agent.memory_service import recall_for, remember
from db import service
from shared.config import AGENT_MODEL, GROQ_API_KEY

log = logging.getLogger(__name__)

KINDS = ("broken_promise", "family_conflict")
REMEMBERED = ("promise", "constraint", "preference")  # fact attributes worth checking against

PROMPT = """
You review a new message for an Indian wedding planner against what was said before.

Report a conflict ONLY when the new message clearly contradicts an earlier record:
- broken_promise: a vendor's message, invoice or plan goes against what that vendor
  promised, or against a family constraint the vendor was told about.
- family_conflict: one family member's instruction contradicts another's
  (or the same person's earlier one).
A new detail that doesn't contradict anything is NOT a conflict.

For each conflict write "details" as one sentence the planner can act on, quoting
the earlier record with who said it, the source and the date, e.g.
"Petal Studio invoice lists white lilies, but Petal Studio promised hydrangeas instead
of lilies (voice note from florist, 12 Sep 2026)."

Return only JSON: {"conflicts": [{"type": "broken_promise" | "family_conflict", "details": "..."}]}
Return {"conflicts": []} when there is none.
"""


def _records(wedding_id: int, text: str) -> str:
    facts = [f for f in service.live_facts(wedding_id) if f["attribute"] in REMEMBERED]
    parts = []
    if facts:
        parts.append("Earlier records:\n" + "\n".join(
            f"- {f['entity']} ({f['attribute']}): {f['value']} "
            f"(source: {f['source']}, {f['created_at']:%d %b %Y})" for f in facts))
    try:
        memories = memory_text(recall_for(wedding_id, text))
        if memories:
            parts.append("Older memories:\n" + memories)
    except Exception:
        log.warning("Hindsight recall failed; checking against stored facts only", exc_info=True)
    return "\n\n".join(parts)


def review(wedding_id: int, text: str, source: str) -> list[dict]:
    """Open a conflict for every contradiction with memory. Never raises; [] on any failure."""
    try:
        records = _records(wedding_id, text)
        if not records or not GROQ_API_KEY:
            return []
        response = Groq(api_key=GROQ_API_KEY).chat.completions.create(
            model=AGENT_MODEL,
            reasoning_effort="low",  # gpt-oss: reasoning tokens count toward the 8k/min limit
            messages=[{"role": "system", "content": PROMPT},
                      {"role": "user", "content": f"New message (from {source}):\n{text}\n\n{records}"}],
            temperature=0,
            response_format={"type": "json_object"},
        )
        found = json.loads(response.choices[0].message.content).get("conflicts") or []
    except Exception:
        log.exception("Memory review failed")
        return []

    opened = []
    for c in found:
        if not isinstance(c, dict) or c.get("type") not in KINDS or not str(c.get("details", "")).strip():
            continue
        try:
            row = service.add_memory_conflict(wedding_id, c["type"], str(c["details"]))
        except Exception:
            log.exception("Could not save memory conflict")
            continue
        if row:
            opened.append(row)
            try:  # so the wrap-up's reflect learns which vendors broke promises
                remember(wedding_id, f"Conflict flagged ({row['type'].replace('_', ' ')}): {row['details']}",
                         source=source, ts=datetime.now(timezone.utc).isoformat())
            except Exception:
                log.warning("Could not store the conflict in Hindsight", exc_info=True)
    return opened
