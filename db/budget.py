"""Budget service: every rupee figure is computed here, never by the LLM.

Ported from data/seed/budget/reference_math.py, reading the DB instead of JSON.
"""

import itertools
import math

from sqlalchemy import func
from sqlmodel import select

from db import database
from db.models import (
    BudgetItem, BudgetProposal, CostDriver, Fact, Member, MemoryOutbox, PastWedding,
    Resource, SavingsOption, Wedding,
)

CATEGORIES = ["venue", "catering", "decor", "photography", "entertainment",
              "makeup_attire", "logistics", "invitations"]


def inr(n: int) -> str:
    """Indian digit grouping: 486000 -> ₹4,86,000, -399000 -> -₹3,99,000."""
    sign, digits = ("-" if n < 0 else ""), str(abs(int(n)))
    head, tail = digits[:-3], digits[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return sign + "₹" + ",".join(([head] if head else []) + groups + [tail])


def _wedding(s, wedding_id: int) -> Wedding:
    w = s.get(Wedding, wedding_id)
    if not w:
        raise LookupError(f"Wedding {wedding_id} not found")
    return w


def _committed(s, wedding_id: int) -> list[BudgetItem]:
    return s.exec(select(BudgetItem).where(BudgetItem.wedding_id == wedding_id,
                                           BudgetItem.status == "committed")).all()


def has_budget(wedding_id: int) -> bool:
    with database.session() as s:
        w = s.get(Wedding, wedding_id)
        return bool(w and w.budget and _committed(s, wedding_id))


def budget_status(wedding_id: int) -> dict:
    with database.session() as s:
        w = _wedding(s, wedding_id)
        items = _committed(s, wedding_id)
    total = int(w.budget or 0)
    committed = sum(i.amount for i in items)
    addons = sum(i.amount for i in items if i.is_addon)
    by_category: dict[str, int] = {}
    for i in items:
        by_category[i.category] = by_category.get(i.category, 0) + i.amount
    return {"total_budget": total, "committed": committed, "addons_total": addons,
            "headroom": total - committed,
            "addon_share_pct": round(addons / total * 100, 1) if total else 0.0,
            "by_category": by_category}


def guest_change_impact(wedding_id: int, new_count: int, old_count: int | None = None) -> dict:
    """Cost of moving to new_count guests. old_count defaults to the wedding's current count."""
    with database.session() as s:
        w = _wedding(s, wedding_id)
        old = w.guest_count if old_count is None else old_count
        delta = new_count - old
        lines = []
        drivers = s.exec(select(CostDriver).where(CostDriver.wedding_id == wedding_id)
                         .order_by(CostDriver.id)).all()
        venue = s.exec(select(Resource).where(func.lower(Resource.name) == (w.venue or "").lower())).first()
        for d in drivers:
            if d.kind == "per_guest" and delta:
                lines.append({"category": d.category, "amount": delta * d.rate,
                              "description": f"{delta:+d} guests x {inr(d.rate)} ({d.label})"})
            elif d.kind == "rooms" and delta > 0:
                rooms = math.ceil(math.ceil(delta * d.out_of_town_ratio) / d.guests_per_room)
                lines.append({"category": d.category, "amount": rooms * d.nights * d.room_rate,
                              "description": f"{rooms} more rooms x {d.nights} nights x {inr(d.room_rate)}"})
            elif d.kind == "capacity" and venue and venue.capacity and new_count > venue.capacity \
                    and venue.upgrade_to:
                up = s.get(Resource, venue.upgrade_to)
                lines.append({"category": "venue", "amount": venue.upgrade_cost or 0,
                              "description": f"{venue.name} holds {venue.capacity}; "
                                             f"upgrade to {up.name} ({up.capacity})"})
    return {"old_count": old, "new_count": new_count, "lines": lines,
            "total": sum(line["amount"] for line in lines)}


def _who(source: str) -> str:
    """'Lakshmi (bride's mother), Telegram message ...' or 'Telegram, Arjun, 2026-11-18' -> the speaker."""
    parts = source.split(", ")
    return parts[1] if parts[0] == "Telegram" and len(parts) > 1 else parts[0]


def priorities(wedding_id: int) -> dict[str, dict]:
    """Latest remembered budget priority per category.

    Read from the facts mirror of the wedding's Hindsight memory, so the cut
    choice is deterministic; record_fact already supersedes older priorities.
    """
    with database.session() as s:
        rows = s.exec(
            select(Fact, MemoryOutbox).join(MemoryOutbox, MemoryOutbox.fact_id == Fact.id, isouter=True)
            .where(Fact.wedding_id == wedding_id, Fact.attribute == "budget_priority",
                   Fact.superseded_by.is_(None))
            .order_by(Fact.created_at)).all()
    out = {}
    for f, m in rows:
        level = f.value.lower().replace("-", "_").replace(" ", "_")
        if f.entity in CATEGORIES and level in ("non_negotiable", "flexible"):
            out[f.entity] = {"category": f.entity, "priority": level, "who": _who(f.source),
                             "said": m.memory_text if m else f"{f.entity}: {level}",
                             "date": f.created_at.date().isoformat()}
    return out


def pick_cuts(wedding_id: int, gap: int, blocked_categories: list[str]) -> dict | None:
    """Smallest set of allowed savings options that closes the gap.

    Ranking: fewest options, then fewest approvals needed, then least overshoot.
    None when no combination closes the gap.
    """
    blocked = sorted(blocked_categories)
    with database.session() as s:
        opts = [o.model_dump() for o in s.exec(
            select(SavingsOption).where(SavingsOption.wedding_id == wedding_id,
                                        SavingsOption.status == "available")
            .order_by(SavingsOption.id)) if o.category not in blocked]
    if gap <= 0:
        return {"gap": gap, "chosen": [], "blocked": blocked, "saving": 0, "needs_ok_from": []}
    best = None
    for n in range(1, len(opts) + 1):
        for combo in itertools.combinations(opts, n):
            total = sum(o["saving"] for o in combo)
            if total < gap:
                continue
            key = (n, sum(1 for o in combo if o["needs_ok_from"]), total - gap)
            if best is None or key < best[0]:
                best = (key, combo)
        if best:
            break
    if not best:
        return None
    chosen = sorted(best[1], key=lambda o: o["id"])
    return {"gap": gap, "chosen": chosen, "blocked": blocked,
            "saving": sum(o["saving"] for o in chosen),
            "needs_ok_from": sorted({o["needs_ok_from"] for o in chosen if o["needs_ok_from"]})}


def plan(wedding_id: int, kind: str, gap: int, impact: dict | None = None) -> dict:
    """Everything the agent needs to explain a proposal; all numbers already computed."""
    prio = priorities(wedding_id)
    blocked = [c for c, p in prio.items() if p["priority"] == "non_negotiable"]
    cuts = pick_cuts(wedding_id, gap, blocked) or {"chosen": [], "saving": 0, "needs_ok_from": []}
    needs_ok = []
    with database.session() as s:
        w = _wedding(s, wedding_id)
        for o in cuts["chosen"]:
            if o["needs_ok_from"]:
                m = s.get(Member, o["needs_ok_from"])
                item = s.get(BudgetItem, o["affects_item"]) if o["affects_item"] else None
                needs_ok.append({"name": m.name if m else "the family", "role": m.role if m else None,
                                 "option": o["description"],
                                 "item": item.description if item else o["description"],
                                 "asked_on": item.requested_on.isoformat()
                                 if item and item.requested_on else None})
    cut_categories = {o["category"] for o in cuts["chosen"]}
    return {
        "wedding_id": wedding_id, "wedding_name": w.name, "kind": kind,
        "old_count": impact["old_count"] if impact else None,
        "new_count": impact["new_count"] if impact else None,
        "impact": impact["lines"] if impact else [], "impact_total": impact["total"] if impact else 0,
        "gap": gap, "options": cuts["chosen"], "saving": cuts["saving"],
        "closes_gap": gap <= 0 or bool(cuts["chosen"]),
        "protected": [prio[c] for c in sorted(blocked)],
        "flexible": [p for c, p in prio.items() if p["priority"] == "flexible" and c in cut_categories],
        "needs_ok_from": needs_ok,
    }


def plan_guest_change(wedding_id: int, new_count: int, old_count: int | None = None) -> dict:
    impact = guest_change_impact(wedding_id, new_count, old_count)
    headroom = budget_status(wedding_id)["headroom"]
    return plan(wedding_id, "guest_change", impact["total"] - headroom, impact) | {"headroom": headroom}


def plan_savings(wedding_id: int, target: int) -> dict:
    return plan(wedding_id, "savings", target) | {"headroom": budget_status(wedding_id)["headroom"]}


def save_proposal(p: dict, explanation: str, lesson: str | None) -> dict:
    with database.session() as s:
        for old in s.exec(select(BudgetProposal).where(BudgetProposal.wedding_id == p["wedding_id"],
                                                       BudgetProposal.status == "pending")):
            old.status = "superseded"
            s.add(old)
        row = BudgetProposal(
            wedding_id=p["wedding_id"], kind=p["kind"], old_count=p["old_count"],
            new_count=p["new_count"], impact=p["impact"], impact_total=p["impact_total"], gap=p["gap"],
            option_ids=[o["id"] for o in p["options"]], saving=p["saving"], protected=p["protected"],
            needs_ok_from=p["needs_ok_from"], lesson=lesson, explanation=explanation)
        s.add(row)
        s.commit()
        return row.model_dump()


def approve_proposal(proposal_id: int) -> dict:
    """Commit the guest-change costs and apply the cuts, in one transaction."""
    with database.session() as s:
        p = s.get(BudgetProposal, proposal_id)
        if not p:
            raise LookupError(f"Proposal {proposal_id} not found")
        if p.status != "pending":
            raise ValueError(f"This proposal is already {p.status}")
        if p.kind == "guest_change":
            for line in p.impact:
                s.add(BudgetItem(wedding_id=p.wedding_id, category=line["category"], amount=line["amount"],
                                 description=f"Guest change {p.old_count} to {p.new_count}: "
                                             f"{line['description']}"))
            w = _wedding(s, p.wedding_id)
            w.guest_count = p.new_count
            s.add(w)
        for oid in p.option_ids:
            o = s.get(SavingsOption, oid)
            if not o or o.status != "available":
                raise ValueError(f"Savings option {oid} is no longer available")
            o.status = "applied"
            s.add(o)
            item = s.get(BudgetItem, o.affects_item) if o.affects_item else None
            if item:
                item.amount = max(0, item.amount - o.saving)
                item.status = "committed" if item.amount else "removed"
                s.add(item)
        p.status = "approved"
        s.add(p)
        s.commit()
        return p.model_dump()


def reject_proposal(proposal_id: int) -> dict:
    with database.session() as s:
        p = s.get(BudgetProposal, proposal_id)
        if not p:
            raise LookupError(f"Proposal {proposal_id} not found")
        if p.status != "pending":
            raise ValueError(f"This proposal is already {p.status}")
        p.status = "rejected"
        s.add(p)
        s.commit()
        return p.model_dump()


def _option_rows(s, ids: list[str]) -> list[dict]:
    return [o.model_dump() for o in (s.get(SavingsOption, i) for i in ids) if o]


def budget_view(wedding_id: int) -> dict:
    """The dashboard's budget card."""
    status = budget_status(wedding_id)
    with database.session() as s:
        members = {m.telegram_user_id: m for m in s.exec(select(Member).where(Member.wedding_id == wedding_id))}
        addons = []
        for i in _committed(s, wedding_id):
            if i.is_addon:
                m = members.get(i.requested_by)
                addons.append(i.model_dump() | {"requested_by_name": f"{m.name} ({m.role})" if m else None})
        p = s.exec(select(BudgetProposal).where(BudgetProposal.wedding_id == wedding_id)
                   .order_by(BudgetProposal.id.desc())).first()
        proposal = p.model_dump() | {"options": _option_rows(s, p.option_ids)} if p else None
        requests = [{"value": f.value, "who": _who(f.source), "date": f.created_at.date().isoformat()}
                    for f in s.exec(select(Fact).where(Fact.wedding_id == wedding_id,
                                                       Fact.attribute == "guest_count_request",
                                                       Fact.superseded_by.is_(None)))]
    pending_cost = proposal["impact_total"] if proposal and proposal["status"] == "pending" else 0
    return status | {"projected_headroom": status["headroom"] - pending_cost, "addons": addons,
                     "proposal": proposal, "requests": requests,
                     "priorities": list(priorities(wedding_id).values())}


def _overrun(planned: int, actual: int) -> float:
    return (actual - planned) / planned * 100


def history_lessons() -> list[str]:
    """Lessons computed from past_weddings, the fallback when Hindsight recall is unavailable."""
    with database.session() as s:
        rows = s.exec(select(PastWedding)).all()
    if not rows:
        return []
    avg = lambda xs: sum(xs) / len(xs) if xs else 0.0  # noqa: E731
    decor = [_overrun(r.planned["decor"], r.actual["decor"]) for r in rows]
    late = [_overrun(r.planned["logistics"], r.actual["logistics"]) for r in rows if r.late_guest_change]
    calm = [_overrun(r.planned["logistics"], r.actual["logistics"]) for r in rows if not r.late_guest_change]
    total = [_overrun(sum(r.planned.values()), sum(r.actual.values())) for r in rows]
    return [
        f"Logistics ran about {avg(late):.0f}% over plan after a late guest-count change "
        f"(about {avg(calm):.0f}% without one).",
        f"Decor finished on average {avg(decor):.0f}% above plan across the last {len(rows)} weddings.",
        f"Total spend finished on average {avg(total):.1f}% over the planned budget.",
    ]


def insights() -> dict:
    """Past weddings, planned vs actual, for the Budget insights panel."""
    with database.session() as s:
        rows = s.exec(select(PastWedding).order_by(PastWedding.id)).all()
    cats = [{"category": c,
             "planned": sum(r.planned.get(c, 0) for r in rows),
             "actual": sum(r.actual.get(c, 0) for r in rows),
             "avg_overrun_pct": round(sum(_overrun(r.planned[c], r.actual[c]) for r in rows) / len(rows), 1)}
            for c in CATEGORIES if rows]
    weddings = [{"id": r.id, "month": r.month, "guests": r.guests, "late_guest_change": r.late_guest_change,
                 "planned_total": sum(r.planned.values()), "actual_total": sum(r.actual.values())}
                for r in rows]
    return {"categories": cats, "weddings": weddings, "lessons": history_lessons()}
