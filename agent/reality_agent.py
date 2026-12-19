"""Wishlist reality check, agent side: split the mood board into wishes, match them to
the planner's price book, remember the client's must-haves, and explain the plan.

The LLM never prices anything: db/reality.py does every sum.
"""

import hashlib
import json
import logging
import re
from datetime import date

from groq import Groq
from sqlmodel import select

from agent.answers import memory_text
from agent.fact_service import sync_pending_memories
from agent.memory_service import recall_planner_lessons, remember_planner_lesson
from db import database, reality, service
from db.budget import inr
from db.models import Customer, Member, PriceItem, RealityText, WishlistItem
from shared.config import AGENT_MODEL, GROQ_API_KEY

log = logging.getLogger(__name__)

PARSE_PROMPT = """Split a wedding client's mood-board message into separate wishes.
Return JSON {"wishes": [{"wish": "...", "tag": "must|want|nice"}]}.
- One wish per thing they want, in their words, short (e.g. "Floral entrance tunnel").
- Keep a package joined by "plus" / "with" / "and" inside one item as one wish
  (e.g. "Candid photos plus a cinematic film", "Designer invites with return gifts").
- tag "must" only if they said it is a must-have / non-negotiable; "nice" only if they said
  nice-to-have / optional / if possible; otherwise "want".
- No prices, no extra wishes they did not ask for."""

MATCH_PROMPT = """Match each wedding wish to the planner's price book.
Return JSON {"matches": [{"wish": "...", "item_id": "..."}]}, one per wish, same order.
- item_id must be one id from the price book, or "unknown" if no item is the same thing.
- Same thing means the same service (a band is not a DJ, Goa is not Hyderabad), not a similar word.
- The memory lines show what each item is; use them only to decide the match."""

TEXT_PROMPT = """You write two short texts about a wedding wishlist reality check.
Use ONLY the JSON facts. Return JSON {"summary": "...", "client_draft": "..."}.
summary: for the planner, at most 90 words. The gap; which must-haves stay and who said so and
when; each change with its saving and the evidence from past weddings.
client_draft: for the client, at most 120 words, warm and plain, starts with their first name.
What the full wishlist would realistically cost, the version that fits and its total (with the
reserve), what changed and why in plain words, and that they can add something back or raise
the budget. Never name vendors or other clients.
Copy money amounts exactly as written in the JSON. Never compute, round, add up or invent an
amount: to mention a total saving use total_saving; in client_draft prefer the *_short figures."""

MONEY = re.compile(r"(?:₹|\bRs\.?|\bINR)\s*\d[\d,]*(?:\.\d+)?\s*(?:L\b|lakhs?\b|crores?\b|cr\b)?", re.IGNORECASE)
WORD = re.compile(r"[a-z0-9]+")
STOP = {"a", "an", "the", "in", "for", "with", "plus", "and", "of", "from", "by", "to", "at", "our", "my"}


def _groq_json(system: str, user: str, max_tokens: int = 900) -> dict:
    if not GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY is missing")
    response = Groq(api_key=GROQ_API_KEY).chat.completions.create(
        model=AGENT_MODEL, reasoning_effort="low", temperature=0, max_tokens=max_tokens,
        response_format={"type": "json_object"},
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}])
    return json.loads(response.choices[0].message.content or "{}")


# ---------- parse and match ----------

TAG_WORDS = (("must", re.compile(r"must[- ]haves?|non[- ]negotiable", re.I)),
             ("nice", re.compile(r"nice[- ]to[- ]haves?|optional|if possible", re.I)))
LIST_SPLIT = re.compile(r",\s*(?:and\s+)?|;\s*|\s+and\s+(?=(?:a|an|the)\s)", re.I)


def rule_parse(text: str) -> list[dict]:
    """Fallback when Groq is down: commas list the wishes; a sentence saying "… are must-haves"
    or "… are nice-to-have" tags the wishes it names. Never invents a wish."""
    wishes, tagged = [], []
    sentences = [x for x in re.split(r"(?<=[.!?])\s+", text.strip()) if x.strip()]
    for sent in sentences:
        tag = next((t for t, rx in TAG_WORDS if rx.search(sent)), None)
        body = re.split(r"\b(?:are|is)\b", sent, maxsplit=1)[0] if tag else sent
        split = re.compile(r",\s*|;\s*|\s+and\s+", re.I) if tag else LIST_SPLIT  # tag lines name short items
        parts = [x.strip(" .!?:") for x in split.split(body) if x.strip(" .!?:")]
        if tag:
            tagged += [(tag, _tokens(x)) for x in parts if _tokens(x)]
        elif len(parts) > 1 or len(sentences) == 1:  # skip lone lines like "Here's my mood board!"
            wishes += parts
    out = []
    for w in wishes:
        words = _tokens(w)
        tag = next((t for t, names in tagged if names <= words), "want")
        out.append({"wish": w[:1].upper() + w[1:120], "tag": tag})
    return out


def parse_wishlist(text: str) -> list[dict]:
    try:
        wishes = _groq_json(PARSE_PROMPT, text).get("wishes") or []
    except Exception:
        log.warning("Wishlist parsing failed (Groq); using the rule-based split", exc_info=True)
        return rule_parse(text)
    return [{"wish": str(w["wish"]).strip()[:120], "tag": w.get("tag") if w.get("tag") in ("must", "nice") else "want"}
            for w in wishes if str(w.get("wish", "")).strip()]


def _tokens(text: str) -> set[str]:
    return {t[:-1] if len(t) > 3 and t.endswith("s") else t for t in WORD.findall(text.lower())} - STOP


def keyword_match(wish: str, items: dict[str, str]) -> str | None:
    """Fallback when Groq is down: a clear word match only, never a guess."""
    words = _tokens(wish)
    scored = []
    for item_id, name in items.items():
        overlap = len(words & _tokens(name))
        if overlap and overlap / len(words) >= 0.5 and overlap / len(_tokens(name)) >= 0.5:
            scored.append((overlap / len(_tokens(name)), overlap, item_id))
    scored.sort(reverse=True)
    if not scored or (len(scored) > 1 and scored[0][:2] == scored[1][:2]):
        return None
    return scored[0][2]


def match_items(wishes: list[str]) -> list[str | None]:
    """One price-book id per wish (None = needs a quote). Memory helps, the LLM picks, code checks."""
    with database.session() as s:
        items = {i.id: i.name for i in s.exec(select(PriceItem))}
    hints = {}
    for wish in wishes:
        try:
            hints[wish] = service.lesson_lines(memory_text(recall_planner_lessons(wish)))[:2]
        except Exception:
            hints[wish] = []
    try:
        payload = {"price_book": [{"id": k, "name": v} for k, v in items.items()],
                   "wishes": [{"wish": w, "memory": hints[w]} for w in wishes]}
        got = _groq_json(MATCH_PROMPT, json.dumps(payload, ensure_ascii=False)).get("matches") or []
        ids = [m.get("item_id") for m in got]
        if len(ids) != len(wishes):
            raise ValueError(f"matcher returned {len(ids)} ids for {len(wishes)} wishes")
        return [i if i in items else None for i in ids]
    except Exception:
        log.warning("LLM matcher failed; matching by keywords", exc_info=True)
        return [keyword_match(w, items) for w in wishes]


def _speaker(wedding_id: int, chat_id: int | None, from_user_id: int | None) -> str:
    with database.session() as s:
        m = s.get(Member, from_user_id) if from_user_id else None
        if m and m.wedding_id == wedding_id:
            return f"{m.name} ({m.role})"
        c = s.get(Customer, chat_id) if chat_id else None
        return c.name if c and c.name else "the client"


RANK = {"must": 0, "want": 1, "nice": 2}


def _merge_same_item(wishes: list[dict], ids: list) -> tuple[list[dict], list]:
    """Two wishes on one price-book item ("Candid photos", "Cinematic film") become one row:
    the wording is joined and the strongest tag wins, so the item is priced once."""
    out, out_ids, at = [], [], {}
    for w, item_id in zip(wishes, ids):
        if item_id and item_id in at:
            first = out[at[item_id]]
            first["wish"] = f"{first['wish']} + {w['wish']}"
            first["tag"] = min(first["tag"], w["tag"], key=RANK.get)
            continue
        if item_id:
            at[item_id] = len(out)
        out.append(dict(w))
        out_ids.append(item_id)
    return out, out_ids


def intake(wedding_id: int, text: str, chat_id: int | None = None, from_user_id: int | None = None,
           tag: str | None = None) -> list[dict]:
    """Store the wishes as wishlist rows and remember the must/nice tags with who said them.

    tag given: the text is one wish the planner adds by hand (no parsing call).
    """
    wishes = [{"wish": text.strip(), "tag": tag}] if tag else parse_wishlist(text)
    wishes, ids = _merge_same_item(wishes, match_items([w["wish"] for w in wishes]))
    who = _speaker(wedding_id, chat_id, from_user_id)
    if tag and not (chat_id or from_user_id):
        who = "the planner"
    source = f"{who}, {'planner form' if tag else 'Telegram'}, {date.today():%Y-%m-%d}"
    with database.session() as s:
        existing = s.exec(select(WishlistItem).where(WishlistItem.wedding_id == wedding_id)).all()
        have = {w.wish.lower() for w in existing}
        have_items = {w.item_id for w in existing if w.item_id}
        for w, item_id in zip(wishes, ids):
            # an item already on the list is never priced twice, however it was worded
            if w["wish"].lower() not in have and (item_id is None or item_id not in have_items):
                s.add(WishlistItem(wedding_id=wedding_id, wish=w["wish"], item_id=item_id, tag=w["tag"],
                                   status="wished" if item_id else "needs_quote"))
        s.commit()
    if not tag:
        service.record_fact(wedding_id, "mood board", "wishlist", text.strip(), source)
    for w in wishes:
        if w["tag"] in ("must", "nice"):
            service.record_fact(wedding_id, w["wish"], "wish_priority", w["tag"], source)
    sync_pending_memories(wedding_id)  # retains the message and tags in the wedding's bank
    return [{"wish": w["wish"], "tag": w["tag"], "item_id": i} for w, i in zip(wishes, ids)]


# ---------- explanation ----------

def _short(n: int) -> str:
    return f"₹{n / 100000:.1f}L"


def _client_name(wedding_id: int) -> str:
    with database.session() as s:
        m = s.exec(select(Member).where(Member.wedding_id == wedding_id, Member.is_primary)).first()
        c = s.exec(select(Customer).where(Customer.wedding_id == wedding_id)).first()
    return (m.name if m else None) or (c.name if c and c.name else "there")


def _facts(check: dict) -> dict:
    p = check["plan"]
    return {
        "client_first_name": _client_name(check["wedding_id"]),
        "budget": inr(check["budget"]), "budget_short": _short(check["budget"]),
        "reserve": f"{inr(check['reserve'])} ({check['reserve_pct']}%, because past weddings ran over plan)",
        "spendable_target": inr(check["target"]),
        "full_wishlist_expected": inr(check["expected"]), "full_wishlist_short": _short(check["expected"]),
        "full_wishlist_range": f"{inr(check['low'])} to {inr(check['high'])}",
        "full_wishlist_with_reserve": inr(check["full_with_reserve"]),
        "gap": inr(check["gap"]) if check["gap"] > 0 else None,
        "plan_fits": p["fits"], "plan_total": inr(p["total"]),
        "plan_total_with_reserve": inr(p["total_with_reserve"]),
        "plan_total_with_reserve_short": _short(p["total_with_reserve"]), "total_saving": inr(p["saving"]),
        "must_haves_kept": [{"wish": t["wish"], "who": t["who"], "date": t["date"]} for t in check["protected"]]
        or [line["wish"] for line in check["lines"] if line["tag"] == "must"],
        "changes": [{"wish": c["wish"], "change": f"swap to {c['to_name']}" if c["action"] == "swap" else "drop",
                     "saving": inr(c["saving"]), "evidence": c["evidence"],
                     "add_back_cost": (f"{c['add_back']['name']}: {inr(c['add_back']['cost'])}"
                                       if c.get("add_back") else None)} for c in p["changes"]],
        "needs_a_quote": [line["wish"] for line in check["lines"] if line["needs_quote"]],
    }


def _rupees(token: str) -> tuple[float, float]:
    """A money token as (rupees, rounding tolerance): "₹6.07 L" -> (607000, 500), "Rs 80,000," -> (80000, 0)."""
    t = re.sub(r"\s+", "", token.lower())
    num = re.search(r"\d[\d,]*(?:\.\d+)?", t).group().replace(",", "").rstrip(".")
    scale = 1e7 if re.search(r"(?:crores?|cr)$", t) else 1e5 if re.search(r"(?:lakhs?|l)$", t) else 1
    decimals = len(num.split(".")[1]) if "." in num else 0
    return float(num) * scale, (0.5 * 10 ** -decimals * scale if scale > 1 else 0)


def money_ok(text: str, source_text: str) -> bool:
    """Every money figure in text must be one in source_text (the facts the LLM was given).
    A lakh/crore figure may round one of them to the decimals it shows; nothing else may differ."""
    allowed = [_rupees(m)[0] for m in MONEY.findall(source_text)]
    for m in MONEY.findall(text):
        value, tol = _rupees(m)
        if not any(abs(value - a) <= tol + 1e-6 for a in allowed):
            return False
    return True


def templates(check: dict) -> tuple[str, str]:
    """Both texts without the LLM, for when Groq is down or invents an amount."""
    p, f = check["plan"], _facts(check)
    musts = ", ".join(line["wish"] for line in check["lines"] if line["tag"] == "must") or "your must-haves"
    who = "; ".join(f"{t['wish']} ({t['who']}, {t['date']})" for t in check["protected"])
    changes = "; ".join(
        f"{c['wish']}: {'swap to ' + c['to_name'] if c['action'] == 'swap' else 'drop'}, saves {inr(c['saving'])}"
        for c in p["changes"])
    if check["gap"] > 0:
        summary = (f"The wishlist would cost about {f['full_wishlist_expected']} ({f['full_wishlist_range']}) "
                   f"against a spendable {f['spendable_target']} after a {check['reserve_pct']}% reserve: "
                   f"{inr(check['gap'])} over. Must-haves kept: {who or musts}. "
                   f"Changes: {changes or 'none possible without touching must-haves'}. "
                   f"Plan: {f['plan_total']} + reserve {inr(check['reserve'])} = {f['plan_total_with_reserve']}.")
    else:
        summary = f"The wishlist fits: about {f['full_wishlist_expected']} against a spendable {f['spendable_target']}."
    what = "; ".join(f"{c['wish']} {'becomes ' + c['to_name'] if c['action'] == 'swap' else 'is left out'}"
                     for c in p["changes"])
    client = (f"Hi {f['client_first_name']}! Based on recent weddings, your full wishlist would cost about "
              f"{f['full_wishlist_expected']}. Here's a version at {f['plan_total_with_reserve']} that keeps your "
              f"{musts}" + (f". What changed: {what}." if what else ".") +
              " If you'd like something back, or can raise the budget, just tell us and we'll rework it.")
    return summary, client


def texts(check: dict) -> tuple[str, str]:
    """Planner summary + client draft for this exact plan; generated once, then cached."""
    if not check["lines"]:
        return "", ""
    facts = _facts(check)
    key = hashlib.sha256(json.dumps(facts, sort_keys=True).encode()).hexdigest()
    with database.session() as s:
        cached = s.get(RealityText, check["wedding_id"])
        if cached and cached.plan_key == key:
            return cached.summary, cached.client_draft
    source = json.dumps(facts, ensure_ascii=False)
    summary, client = templates(check)
    try:
        out = _groq_json(TEXT_PROMPT, source, max_tokens=1200)
        s_txt, c_txt = str(out.get("summary", "")).strip(), str(out.get("client_draft", "")).strip()
        if s_txt and c_txt and money_ok(s_txt, source) and money_ok(c_txt, source) \
                and len(s_txt.split()) <= 130 and len(c_txt.split()) <= 170:
            summary, client = s_txt, c_txt
        else:
            log.warning("Reality texts rejected (invented amount or too long); using templates")
    except Exception:
        log.warning("Reality texts failed; using templates", exc_info=True)
        return summary, client  # Groq down or rate-limited: not cached, so the next load retries
    with database.session() as s:
        s.merge(RealityText(wedding_id=check["wedding_id"], plan_key=key, summary=summary, client_draft=client))
        s.commit()
    return summary, client


def reality_check(wedding_id: int) -> dict:
    check = reality.reality_check(wedding_id)
    summary, client = texts(check)
    return check | {"summary": summary, "client_draft": client}


def holding_reply(chat_id: int | None) -> str:
    with database.session() as s:
        c = s.get(Customer, chat_id) if chat_id else None
    name = (c.name or "").split()[0] if c and c.name else "there"
    planner = reality.setting("planner_name", "Your planner")
    return (f"Thanks, {name}! I'm checking what this costs based on recent weddings. "
            f"{planner} will share a plan shortly.")


# ---------- wrap-up: every finished wedding sharpens the price book ----------

def learn_prices(wedding_id: int) -> list[str]:
    """Record final bills as price observations and retain each item's new summary."""
    added = reality.record_actuals(wedding_id)
    for item_id in added:
        try:
            remember_planner_lesson(reality.price_summary(item_id),
                                    f"Wrap-up price summary, updated after wedding-{wedding_id}, no client names",
                                    date.today().isoformat())
        except Exception:
            log.warning("Could not retain the new price summary for %s", item_id, exc_info=True)
    return added
