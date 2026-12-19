"""Reference budget math for the seed data.

Pure functions over the JSON in seed_data/. The real app should put the same
logic in its budget service (reading from the DB); these give the expected
numbers for tests and for the demo. The LLM never does any of this arithmetic.
"""
from __future__ import annotations

import itertools
import json
import math
from dataclasses import dataclass, field
from pathlib import Path

SEED_DIR = Path(__file__).parent / "seed_data"


def load(seed_dir: Path = SEED_DIR) -> dict:
    def j(name):
        return json.loads((seed_dir / name).read_text())
    return {
        "weddings": {w["id"]: w for w in j("weddings.json")["weddings"]},
        "resources": {r["id"]: r for r in j("vendors.json")["resources"]},
        "items": j("budget_items.json")["budget_items"],
        "drivers": j("cost_drivers.json")["cost_drivers"],
        "options": j("savings_options.json")["savings_options"],
        "memories": j("memories.json")["memories"],
    }


@dataclass
class BudgetStatus:
    total_budget: int
    committed: int
    addons_total: int
    headroom: int          # negative = over budget
    addon_share_pct: float


def budget_status(data: dict, wedding_id: int) -> BudgetStatus:
    w = data["weddings"][wedding_id]
    items = [i for i in data["items"] if i["wedding_id"] == wedding_id]
    committed = sum(i["amount"] for i in items)
    addons = sum(i["amount"] for i in items if i["is_addon"])
    return BudgetStatus(
        total_budget=w["total_budget"],
        committed=committed,
        addons_total=addons,
        headroom=w["total_budget"] - committed,
        addon_share_pct=round(addons / w["total_budget"] * 100, 1),
    )


@dataclass
class Impact:
    old_count: int
    new_count: int
    lines: list[dict] = field(default_factory=list)   # {category, description, amount}

    @property
    def total(self) -> int:
        return sum(l["amount"] for l in self.lines)


def guest_change_impact(data: dict, wedding_id: int, new_count: int) -> Impact:
    w = data["weddings"][wedding_id]
    old = w["guest_count"]
    delta = new_count - old
    imp = Impact(old, new_count)
    for d in (d for d in data["drivers"] if d["wedding_id"] == wedding_id):
        if d["kind"] == "per_guest" and delta:
            imp.lines.append({"category": d["category"],
                              "description": f"{delta:+d} guests x Rs {d['rate']} ({d['label']})",
                              "amount": delta * d["rate"]})
        elif d["kind"] == "rooms" and delta > 0:
            extra_guests = math.ceil(delta * d["out_of_town_ratio"])
            rooms = math.ceil(extra_guests / d["guests_per_room"])
            imp.lines.append({"category": d["category"],
                              "description": f"{rooms} more rooms x {d['nights']} nights x Rs {d['room_rate']}",
                              "amount": rooms * d["nights"] * d["room_rate"]})
        elif d["kind"] == "capacity":
            venue = data["resources"][w["venue_resource_id"]]
            if new_count > venue["capacity"]:
                up = data["resources"][venue["upgrade_to"]]
                cost = up[f"upgrade_cost_from_{venue['id']}"]
                imp.lines.append({"category": "venue",
                                  "description": f"{venue['name']} holds {venue['capacity']}; upgrade to {up['name']} ({up['capacity']})",
                                  "amount": cost})
    return imp


def priorities(data: dict, wedding_id: int) -> dict[str, dict]:
    """Latest decided budget_priority memory per category for this wedding's bank."""
    bank = data["weddings"][wedding_id]["bank_id"]
    out: dict[str, dict] = {}
    for m in sorted((m for m in data["memories"]
                     if m["bank_id"] == bank and m.get("topic") == "budget_priority"
                     and m["status"] == "decided"),
                    key=lambda m: m["timestamp"]):
        out[m["category"]] = m
    return out


@dataclass
class CutPlan:
    gap: int
    chosen: list[dict]
    excluded_categories: list[str]

    @property
    def saving(self) -> int:
        return sum(o["saving"] for o in self.chosen)

    @property
    def needs_ok_from(self) -> list[int]:
        return sorted({o["needs_ok_from"] for o in self.chosen if o["needs_ok_from"]})


def pick_cuts(data: dict, wedding_id: int, gap: int) -> CutPlan | None:
    """Smallest set of allowed savings options whose total >= gap.

    Allowed = categories not marked non_negotiable in memory.
    Ranking: fewest options, then fewest approvals needed, then least overshoot.
    Returns None if no combination closes the gap.
    """
    prio = priorities(data, wedding_id)
    blocked = sorted(c for c, m in prio.items() if m["priority"] == "non_negotiable")
    opts = [o for o in data["options"]
            if o["wedding_id"] == wedding_id and o["category"] not in blocked]
    if gap <= 0:
        return CutPlan(gap, [], blocked)
    best = None
    for n in range(1, len(opts) + 1):
        for combo in itertools.combinations(opts, n):
            s = sum(o["saving"] for o in combo)
            if s < gap:
                continue
            key = (n, sum(1 for o in combo if o["needs_ok_from"]), s - gap)
            if best is None or key < best[0]:
                best = (key, combo)
        if best:
            break
    if not best:
        return None
    return CutPlan(gap, sorted(best[1], key=lambda o: o["id"]), blocked)


if __name__ == "__main__":
    d = load()
    for wid, new in ((1, 280), (2, 180)):
        st = budget_status(d, wid)
        imp = guest_change_impact(d, wid, new)
        gap = imp.total - st.headroom
        plan = pick_cuts(d, wid, gap)
        print(d["weddings"][wid]["name"], st)
        for l in imp.lines:
            print("   ", l)
        print("    impact", imp.total, "gap", gap)
        print("    cuts", [o["id"] for o in plan.chosen], plan.saving,
              "blocked", plan.excluded_categories, "needs ok", plan.needs_ok_from)
