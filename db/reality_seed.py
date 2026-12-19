"""Load data/seed/reality into the app's tables (called by db/seed.py).

The Iyer wedding gets the app's own id and bank id (wedding-<id>). Its wishlist is
left out by default: the demo creates it live from Divya's Telegram message.
"""

import json
from datetime import date, datetime, timezone
from pathlib import Path

from sqlmodel import select

from db import database
from db.models import (
    Fact, Lookalike, Member, MemoryOutbox, PlannerSetting, PriceItem, PriceObservation, Wedding, WishlistItem,
)
from db.service import create_wedding, record_fact

SEED = Path(__file__).resolve().parent.parent / "data" / "seed" / "reality" / "seed_data"
PLANNER_NAME = "Priya"  # data/seed/budget/seed_data/weddings.json: planner Priya Rao


def _j(name: str) -> dict:
    return json.loads((SEED / name).read_text(encoding="utf-8"))


def load(with_wishlist: bool = False) -> tuple[int, list[dict]]:
    """Seed the price book and the Iyer wedding. Returns (wedding id, planner-lesson memories)."""
    iy = _j("iyer_wedding.json")
    w = iy["wedding"]
    wedding, _ = create_wedding(w["name"], date.fromisoformat(w["date"]), None, w["guest_count"], w["total_budget"])
    with database.session() as s:
        row = s.get(Wedding, wedding.id)
        row.status = w["status"]
        s.add(row)
        s.add_all(Member(wedding_id=wedding.id, **{k: m[k] for k in (
            "telegram_user_id", "name", "role", "side", "is_primary", "can_confirm_changes")})
            for m in w["members"])
        s.merge(PlannerSetting(key="reserve_pct", value=str(iy["planner_settings"]["reserve_pct"])))
        s.merge(PlannerSetting(key="planner_name", value=PLANNER_NAME))
        for it in _j("price_book.json")["items"]:
            s.add(PriceItem(id=it["id"], name=it["name"], category=it["category"], unit=it["unit"]))
            s.add_all(PriceObservation(item_id=it["id"], **o) for o in it["observations"])
        s.add_all(Lookalike(**lk) for lk in _j("lookalikes.json")["lookalikes"])
        if with_wishlist:
            s.add_all(WishlistItem(wedding_id=wedding.id, wish=x["wish"], item_id=x["expected_item_id"],
                                   tag=x["tag"]) for x in iy["wishlist"])
        s.commit()

    members = {m["telegram_user_id"]: m for m in w["members"]}
    wish_by_item = {x["expected_item_id"]: x["wish"] for x in iy["wishlist"]}
    lessons = []
    for m in _j("reality_memories.json")["memories"]:
        if m["bank_id"] == "planner-lessons":
            lessons.append(m)
            continue
        if not with_wishlist:
            continue
        who = members[m["said_by"]]
        source = f"{who['name']} ({who['role']}), {m['context']}"
        if m["topic"] == "wish_priority":
            result = record_fact(wedding.id, wish_by_item[m["item_id"]], "wish_priority", m["priority"], source)
        else:
            result = record_fact(wedding.id, "mood board", "wishlist", m["content"], source)
        with database.session() as s:  # full statement for Hindsight, dated when it was said
            f = s.get(Fact, result.fact_id)
            f.created_at = datetime.fromisoformat(m["timestamp"]).astimezone(timezone.utc)
            s.add(f)
            outbox = s.exec(select(MemoryOutbox).where(MemoryOutbox.fact_id == f.id)).first()
            if outbox:
                outbox.memory_text = m["content"]
                s.add(outbox)
            s.commit()
    return wedding.id, lessons
