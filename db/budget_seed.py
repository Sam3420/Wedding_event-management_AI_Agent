"""Load data/seed/budget into the app's tables (called by db/seed.py).

Seed ids and bank ids are mapped onto the app's own: weddings by name, venues by
name, Hindsight banks through wedding_id (the app's bank ids come from code).
"""

import json
import re
from datetime import date, datetime, timezone
from pathlib import Path

from sqlmodel import select

from db import database
from db.models import (
    BudgetItem, CostDriver, Fact, Member, MemoryOutbox, PastWedding, Resource, SavingsOption, Wedding,
)
from db.service import record_fact

SEED = Path(__file__).resolve().parent.parent / "data" / "seed" / "budget" / "seed_data"
VENUE_ALIASES = {"Lotus Lawns": "Lotus Lawn"}  # the app's seed spells it without the s


def _j(name: str) -> dict:
    return json.loads((SEED / name).read_text(encoding="utf-8"))


def _fact(m: dict) -> tuple[str, str, str]:
    """A memory as (entity, attribute, value) for the facts mirror."""
    topic = m.get("topic")
    if topic == "budget_priority":
        return m["category"], "budget_priority", m["priority"]
    if topic == "guest_count":
        count = re.search(r"\d+", m["content"]).group()
        return "guest count", "guest_count_request" if m["status"] == "tentative" else "guest_count", count
    if topic == "price_promise":
        return m["category"], "promise", m["content"]
    return m["category"], "addon_request", m["content"]


def load(weddings_by_name: dict[str, int]) -> list[dict]:
    """Seed budgets, members and memories. Returns the planner-lesson memories for Hindsight."""
    wd = _j("weddings.json")["weddings"]
    wid = {w["id"]: weddings_by_name[w["name"]] for w in wd}  # seed id -> app id
    bank = {w["bank_id"]: wid[w["id"]] for w in wd}
    vendors = {r["id"]: r for r in _j("vendors.json")["resources"]}

    with database.session() as s:
        res = {r.name: r for r in s.exec(select(Resource))}

        def app_resource(seed_id: int) -> Resource | None:
            name = vendors[seed_id]["name"]
            return res.get(VENUE_ALIASES.get(name, name))

        for v in vendors.values():
            r = app_resource(v["id"]) if v["type"] == "venue" else None
            if r:
                r.capacity = v["capacity"]
                if v.get("upgrade_to"):
                    r.upgrade_to = app_resource(v["upgrade_to"]).id
                    r.upgrade_cost = vendors[v["upgrade_to"]][f"upgrade_cost_from_{v['id']}"]
                s.add(r)
        for w in wd:
            row = s.get(Wedding, wid[w["id"]])
            row.budget, row.guest_count = w["total_budget"], w["guest_count"]
            row.venue = app_resource(w["venue_resource_id"]).name
            s.add(row)
            s.add_all(Member(wedding_id=row.id, **{k: m[k] for k in (
                "telegram_user_id", "name", "role", "side", "is_primary", "can_confirm_changes")})
                for m in w["members"])
        for i in _j("budget_items.json")["budget_items"]:
            s.add(BudgetItem(id=i["id"], wedding_id=wid[i["wedding_id"]], category=i["category"],
                             description=i["description"], amount=i["amount"], is_addon=i["is_addon"],
                             requested_by=i.get("requested_by"), reason=i.get("reason"),
                             requested_on=date.fromisoformat(i["requested_on"]) if i.get("requested_on") else None))
        for d in _j("cost_drivers.json")["cost_drivers"]:
            s.add(CostDriver(wedding_id=wid[d["wedding_id"]], **{k: d.get(k) for k in (
                "category", "kind", "label", "rate", "out_of_town_ratio", "guests_per_room", "nights", "room_rate")}))
        for o in _j("savings_options.json")["savings_options"]:
            s.add(SavingsOption(wedding_id=wid[o["wedding_id"]], **{k: o[k] for k in (
                "id", "category", "description", "saving", "affects_item", "needs_ok_from")}))
        for p in _j("past_weddings.json")["past_weddings"]:
            s.add(PastWedding(id=p["id"], month=p["month"], guests=p["guests"],
                              late_guest_change=p["late_guest_change"], planned=p["planned"], actual=p["actual"]))
        s.commit()

    members = {m["telegram_user_id"]: m for w in wd for m in w["members"]}
    lessons = []
    for m in _j("memories.json")["memories"]:
        if m["bank_id"] not in bank:
            lessons.append(m)  # planner-lessons: shared across weddings, never in a wedding's facts
            continue
        who = members.get(m.get("said_by"))
        source = f"{who['name']} ({who['role']}), {m['context']}" if who else m["context"]
        result = record_fact(bank[m["bank_id"]], *_fact(m), source)
        with database.session() as s:  # keep the full statement for Hindsight, dated when it was said
            f = s.get(Fact, result.fact_id)
            f.created_at = datetime.fromisoformat(m["timestamp"]).astimezone(timezone.utc)
            s.add(f)
            outbox = s.exec(select(MemoryOutbox).where(MemoryOutbox.fact_id == f.id)).first()
            if outbox:
                outbox.memory_text = m["content"]
                s.add(outbox)
            s.commit()
    return lessons
