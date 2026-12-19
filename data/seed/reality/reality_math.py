"""Reference math for the wishlist reality check.

Pure functions over seed_data/. The app's budget service must give the same
results from the DB. The LLM never does any of this arithmetic: it only maps
free-text wishes to price-book item ids and explains the result.

Tags: must = never changed; want = may be swapped for a look-alike;
nice = may be swapped or dropped.
"""
from __future__ import annotations

import itertools
import json
import statistics
from dataclasses import dataclass
from pathlib import Path

SEED = Path(__file__).parent / "seed_data"


def load(seed: Path = SEED) -> dict:
    j = lambda n: json.loads((seed / n).read_text())
    iyer = j("iyer_wedding.json")
    return {
        "items": {i["id"]: i for i in j("price_book.json")["items"]},
        "lookalikes": {l["from_item"]: l for l in j("lookalikes.json")["lookalikes"]},
        "wedding": iyer["wedding"],
        "wishlist": iyer["wishlist"],
        "reserve_pct": iyer["planner_settings"]["reserve_pct"],
    }


@dataclass
class Estimate:
    item_id: str
    expected: int     # median of past actuals, scaled by guests if per_guest
    low: int
    high: int
    seen_times: int


def estimate(data: dict, item_id: str, guests: int) -> Estimate:
    it = data["items"][item_id]
    acts = [o["actual"] for o in it["observations"]]
    k = guests if it["unit"] == "per_guest" else 1
    return Estimate(item_id, round(statistics.median(acts) * k),
                    min(acts) * k, max(acts) * k, len(acts))


def quote_gap_pct(data: dict) -> float:
    """How far quotes ran below actual costs, averaged over every observation."""
    gaps = [(o["actual"] - o["quoted"]) / o["actual"] * 100
            for it in data["items"].values() for o in it["observations"]]
    return round(sum(gaps) / len(gaps), 1)


@dataclass
class Check:
    budget: int
    reserve: int
    target: int               # budget - reserve
    wishlist_expected: int
    wishlist_low: int
    wishlist_high: int
    gap: int                  # wishlist_expected - target (>0 = does not fit)
    lines: list[dict]


def reality_check(data: dict) -> Check:
    w = data["wedding"]
    lines = []
    for wish in data["wishlist"]:
        e = estimate(data, wish["expected_item_id"], w["guest_count"])
        lines.append({"wish": wish["wish"], "item_id": e.item_id, "tag": wish["tag"],
                      "expected": e.expected, "low": e.low, "high": e.high, "seen_times": e.seen_times})
    reserve = w["total_budget"] * data["reserve_pct"] // 100
    target = w["total_budget"] - reserve
    exp = sum(l["expected"] for l in lines)
    return Check(w["total_budget"], reserve, target, exp,
                 sum(l["low"] for l in lines), sum(l["high"] for l in lines), exp - target, lines)


@dataclass
class Plan:
    changes: list[dict]       # {item_id, action: swap|drop, to_item, saving}
    total: int

    @property
    def saving(self) -> int:
        return sum(c["saving"] for c in self.changes)


def fit_to_budget(data: dict, check: Check) -> Plan | None:
    """Fewest changes that bring the wishlist under target.

    Ranking: fewest changes, then fewest drops, then least overshoot.
    must items never change; want -> swap only; nice -> swap or drop.
    """
    guests = data["wedding"]["guest_count"]
    choices = []  # per changeable line: list of possible changes
    for l in check.lines:
        opts = []
        if l["tag"] in ("want", "nice") and l["item_id"] in data["lookalikes"]:
            to = data["lookalikes"][l["item_id"]]["to_item"]
            opts.append({"item_id": l["item_id"], "action": "swap", "to_item": to,
                         "saving": l["expected"] - estimate(data, to, guests).expected})
        if l["tag"] == "nice":
            opts.append({"item_id": l["item_id"], "action": "drop", "to_item": None,
                         "saving": l["expected"]})
        if opts:
            choices.append(opts)
    if check.gap <= 0:
        return Plan([], check.wishlist_expected)
    best = None
    for n in range(1, len(choices) + 1):
        for lines in itertools.combinations(choices, n):
            for combo in itertools.product(*lines):
                s = sum(c["saving"] for c in combo)
                if s < check.gap:
                    continue
                key = (n, sum(c["action"] == "drop" for c in combo), s - check.gap)
                if best is None or key < best[0]:
                    best = (key, combo)
        if best:
            break
    if not best:
        return None
    changes = sorted(best[1], key=lambda c: -c["saving"])
    return Plan(changes, check.wishlist_expected - sum(c["saving"] for c in changes))


if __name__ == "__main__":
    d = load()
    c = reality_check(d)
    for l in c.lines:
        print(f"  {l['tag']:5} {l['item_id']:24} {l['expected']:>8} ({l['low']}-{l['high']}, seen {l['seen_times']}x)")
    print("budget", c.budget, "reserve", c.reserve, "target", c.target)
    print("wishlist expected", c.wishlist_expected, "range", c.wishlist_low, "-", c.wishlist_high, "gap", c.gap)
    p = fit_to_budget(d, c)
    for ch in p.changes:
        print("  ", ch)
    print("plan total", p.total, "saving", p.saving, "headroom under target", c.target - p.total)
    print("quotes below actual by avg %", quote_gap_pct(d))
