"""Wishlist reality check: every rupee figure comes from what items actually cost at
past weddings. Ported from data/seed/reality/reality_math.py, reading the DB.

Tags: must = never changed; want = may be swapped for a look-alike; nice = swap or drop.
"""

import itertools
import statistics

from sqlmodel import select

from db import database
from db.budget import _who, inr
from db.models import (
    Fact, Lookalike, PlannerSetting, PriceItem, PriceObservation, Wedding, WishlistItem,
)

ACTIONS = ("keep", "swap", "drop")


def setting(key: str, default: str | None = None) -> str | None:
    with database.session() as s:
        row = s.get(PlannerSetting, key)
        return row.value if row else default


def _book(s) -> tuple[dict, dict, dict]:
    """(items by id, actual costs by item id, look-alikes by from_item)."""
    items = {i.id: i for i in s.exec(select(PriceItem))}
    actuals: dict[str, list[int]] = {}
    for o in s.exec(select(PriceObservation).order_by(PriceObservation.id)):
        actuals.setdefault(o.item_id, []).append(o.actual)
    looks = {lk.from_item: lk for lk in s.exec(select(Lookalike))}
    return items, actuals, looks


def _estimate(items: dict, actuals: dict, item_id: str, guests: int) -> dict | None:
    it, acts = items.get(item_id), actuals.get(item_id)
    if not it or not acts:
        return None
    k = guests if it.unit == "per_guest" else 1
    return {"item_id": item_id, "name": it.name, "category": it.category, "unit": it.unit,
            "expected": round(statistics.median(acts) * k), "low": min(acts) * k,
            "high": max(acts) * k, "seen_times": len(acts)}


def estimate(item_id: str, guests: int) -> dict | None:
    """Median of past actual costs (times guests for per-guest items), with the range."""
    with database.session() as s:
        items, actuals, _ = _book(s)
    return _estimate(items, actuals, item_id, guests)


def quote_gap_pct() -> float:
    """How far vendor quotes ran below the final bills, averaged over every observation."""
    with database.session() as s:
        gaps = [(o.actual - o.quoted) / o.actual * 100
                for o in s.exec(select(PriceObservation)) if o.quoted]
    return round(sum(gaps) / len(gaps), 1) if gaps else 0.0


def _options(line: dict, items: dict, actuals: dict, looks: dict, guests: int) -> dict:
    """The changes a line allows: want -> swap only, nice -> swap or drop, must -> none."""
    out = {}
    lk = looks.get(line["item_id"])
    alt = _estimate(items, actuals, lk.to_item, guests) if lk else None
    if line["tag"] in ("want", "nice") and alt:
        out["swap"] = {"action": "swap", "to_item": lk.to_item, "to_name": alt["name"],
                       "saving": line["expected"] - alt["expected"], "evidence": lk.evidence}
    if line["tag"] == "nice":
        out["drop"] = {"action": "drop", "to_item": None, "to_name": None, "saving": line["expected"],
                       "evidence": lk.evidence if lk else None,
                       "add_back": {"name": alt["name"], "cost": alt["expected"]} if alt else None}
    for o in out.values():
        o |= {"item_id": line["item_id"], "wish": line["wish"], "name": line["name"]}
    return out


def fit_to_budget(lines: list[dict], gap: int, looks_data: tuple) -> list[dict] | None:
    """Fewest changes that close the gap; ranking: fewest changes, fewest drops, least overshoot.

    The planner's keep/swap/drop overrides are fixed first; the search fills the rest.
    None when no allowed combination closes the gap.
    """
    items, actuals, looks, guests = looks_data
    forced, choices = [], []
    for line in lines:
        opts = _options(line, items, actuals, looks, guests)
        if line["override"] == "keep":
            continue
        if line["override"] in opts:
            forced.append(opts[line["override"]])
        elif opts:
            choices.append(list(opts.values()))
    gap -= sum(c["saving"] for c in forced)
    if gap <= 0:
        return forced
    best = None
    for n in range(1, len(choices) + 1):
        for group in itertools.combinations(choices, n):
            for combo in itertools.product(*group):
                saved = sum(c["saving"] for c in combo)
                if saved < gap:
                    continue
                key = (n, sum(c["action"] == "drop" for c in combo), saved - gap)
                if best is None or key < best[0]:
                    best = (key, combo)
        if best:
            break
    return forced + list(best[1]) if best else None


def wish_tags_memory(wedding_id: int) -> list[dict]:
    """Must-have / nice-to-have statements remembered for this wedding: who said it and when."""
    with database.session() as s:
        rows = s.exec(select(Fact).where(Fact.wedding_id == wedding_id, Fact.attribute == "wish_priority",
                                         Fact.superseded_by.is_(None))).all()
    return [{"wish": f.entity, "tag": f.value, "who": _who(f.source), "date": f.created_at.date().isoformat()}
            for f in rows]


def reality_check(wedding_id: int) -> dict:
    with database.session() as s:
        w = s.get(Wedding, wedding_id)
        if not w:
            raise LookupError(f"Wedding {wedding_id} not found")
        wishes = s.exec(select(WishlistItem).where(WishlistItem.wedding_id == wedding_id)
                        .order_by(WishlistItem.id)).all()
        items, actuals, looks = _book(s)
        months = dict(s.exec(select(PriceObservation.past_wedding, PriceObservation.month)).all())
    guests, budget = w.guest_count or 0, int(w.budget or 0)
    pct = int(setting("reserve_pct", "5"))
    reserve = budget * pct // 100
    target = budget - reserve
    lines = []
    for wi in wishes:
        e = _estimate(items, actuals, wi.item_id, guests) if wi.item_id else None
        lines.append({"id": wi.id, "wish": wi.wish, "item_id": wi.item_id, "tag": wi.tag,
                      "override": wi.override, "status": wi.status, "replaced_by": wi.replaced_by,
                      "needs_quote": e is None, "name": None} | (e or {}))
    priced = [line for line in lines if not line["needs_quote"]]
    expected = sum(line["expected"] for line in priced)
    gap = expected - target
    changes = fit_to_budget(priced, gap, (items, actuals, looks, guests)) if priced else []
    fits = changes is not None
    if changes is None:  # nothing closes the gap: keep only the planner's own overrides
        changes = fit_to_budget(priced, 0, (items, actuals, looks, guests))
    changes = sorted(changes, key=lambda c: -c["saving"])
    for c in changes:  # "seen at a Dec 2025 wedding" chip on the dashboard
        lk = looks.get(c["item_id"])
        c["seen_month"] = months.get(lk.seen_at) if lk else None
    by_item = {c["item_id"]: c for c in changes}
    for line in lines:
        c = by_item.get(line["item_id"])
        line["plan"] = "needs_quote" if line["needs_quote"] else (
            "swapped" if c and c["action"] == "swap" else "dropped" if c else "kept")
        line["change"] = c
        line["can"] = sorted(_options(line, items, actuals, looks, guests)) if not line["needs_quote"] else []
    saving = sum(c["saving"] for c in changes)
    total = expected - saving
    return {
        "wedding_id": wedding_id, "wedding_name": w.name, "guests": guests, "status": w.status,
        "budget": budget, "reserve_pct": pct, "reserve": reserve, "target": target,
        "expected": expected, "low": sum(line["low"] for line in priced),
        "high": sum(line["high"] for line in priced), "gap": gap, "lines": lines,
        "plan": {"changes": changes, "total": total, "saving": saving,
                 "fits": fits and total <= target, "total_with_reserve": total + reserve},
        "full_with_reserve": expected + reserve,
        "protected": [t for t in wish_tags_memory(wedding_id) if t["tag"] == "must"],
        "quote_gap_pct": quote_gap_pct(),
    }


def apply_adjustment(wedding_id: int, item_id: str, action: str) -> dict:
    """Planner override for one wish; must-haves stay locked and wants are never dropped."""
    if action not in ACTIONS:
        raise ValueError(f"Unknown action {action!r}; use keep, swap or drop")
    with database.session() as s:
        wi = s.exec(select(WishlistItem).where(WishlistItem.wedding_id == wedding_id,
                                               WishlistItem.item_id == item_id)).first()
        if not wi:
            raise LookupError(f"{item_id} is not on this wishlist")
        items, actuals, looks = _book(s)
        if wi.tag == "must" and action != "keep":
            raise ValueError(f"'{wi.wish}' is a must-have; it can't be swapped or dropped")
        if action == "drop" and wi.tag != "nice":
            raise ValueError(f"'{wi.wish}' isn't marked nice-to-have, so it can only be swapped")
        if action == "swap" and wi.item_id not in looks:
            raise ValueError(f"There's no proven look-alike for '{wi.wish}' yet")
        wi.override = action
        s.add(wi)
        s.commit()
    return reality_check(wedding_id)


def approve(wedding_id: int) -> dict:
    """Write the plan onto the wishlist rows: kept, swapped (with replaced_by) or dropped."""
    check = reality_check(wedding_id)
    with database.session() as s:
        for line in check["lines"]:
            wi = s.get(WishlistItem, line["id"])
            wi.status = line["plan"]
            wi.replaced_by = line["change"]["to_item"] if line["plan"] == "swapped" else None
            s.add(wi)
        s.commit()
    return reality_check(wedding_id)


def price_summary(item_id: str) -> str:
    """The planner-lessons memory line for one item, in the seed's wording."""
    e = estimate(item_id, 1)
    rs = lambda n: f"Rs {inr(n)[1:]}"  # noqa: E731
    per = " per guest" if e["unit"] == "per_guest" else ""
    return (f"{e['name']} actually cost {rs(e['low'])} to {rs(e['high'])}{per} across "
            f"{e['seen_times']} past weddings (median {rs(e['expected'])}{per}).")


def record_actuals(wedding_id: int) -> list[str]:
    """Wrap-up: add a price observation for every wish this wedding bought with a final bill."""
    added = []
    with database.session() as s:
        w = s.get(Wedding, wedding_id)
        tag = f"wedding-{wedding_id}"
        for wi in s.exec(select(WishlistItem).where(WishlistItem.wedding_id == wedding_id,
                                                    WishlistItem.actual.is_not(None),
                                                    WishlistItem.status.in_(("kept", "swapped")))):
            item = s.get(PriceItem, wi.replaced_by or wi.item_id)
            if not item or s.exec(select(PriceObservation).where(PriceObservation.item_id == item.id,
                                                                 PriceObservation.past_wedding == tag)).first():
                continue
            per_guest = item.unit == "per_guest" and w.guest_count
            s.add(PriceObservation(item_id=item.id, past_wedding=tag,
                                   month=f"{w.date:%Y-%m}" if w.date else "", guests=w.guest_count or 0,
                                   actual=round(wi.actual / w.guest_count) if per_guest else wi.actual))
            added.append(item.id)
        s.commit()
    return added


def price_book() -> dict:
    """Every item with its observations, median and range, for the Insights page."""
    with database.session() as s:
        items, actuals, looks = _book(s)
        obs = s.exec(select(PriceObservation).order_by(PriceObservation.month)).all()
    rows = []
    for it in items.values():
        e = _estimate(items, actuals, it.id, 1)
        rows.append({"id": it.id, "name": it.name, "category": it.category, "unit": it.unit,
                     "median": e["expected"], "low": e["low"], "high": e["high"], "seen_times": e["seen_times"],
                     "observations": [o.model_dump() for o in obs if o.item_id == it.id],
                     "lookalike": looks[it.id].to_item if it.id in looks else None})
    lessons = [{"from": items[f].name, "to": items[l.to_item].name, "evidence": l.evidence}
               for f, l in looks.items() if f in items and l.to_item in items]
    return {"items": rows, "quote_gap_pct": quote_gap_pct(), "lessons": lessons}


def set_actual(wishlist_item_id: int, actual: int) -> dict:
    with database.session() as s:
        wi = s.get(WishlistItem, wishlist_item_id)
        if not wi:
            raise LookupError(f"Wishlist item {wishlist_item_id} not found")
        wi.actual = actual
        s.add(wi)
        s.commit()
        return wi.model_dump()
