"""Rule-based conflict detection. The DB detects, the planner decides."""

import re
from datetime import date as Date

from sqlmodel import select

from db import database
from db.models import Booking, ConflictRow, Fact, Resource, Wedding
from db.service import LIVE, _conflict, _is_free
from shared.contracts import Conflict

# impact weight per conflict type (money at risk + relationship risk)
IMPACT = {"capacity": 5, "broken_promise": 4, "catering": 3, "vendor_clash": 3, "over_order": 1}
STOP = {"with", "from", "that", "this", "will", "have", "uses", "instead", "only", "bride", "groom"}


def _opt(label: str, action: dict | None = None) -> dict:
    return {"label": label, "action": action}


def _guests(s, w: Wedding) -> int | None:
    f = s.exec(select(Fact).where(Fact.wedding_id == w.id, Fact.attribute == "guest_count",
                                  Fact.superseded_by.is_(None))
               .order_by(Fact.created_at.desc())).first()
    try:
        return int(f.value) if f else w.guest_count
    except ValueError:
        return w.guest_count


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{4,}", text.lower()) if w not in STOP}


def _found(s, w: Wedding, guests: int | None) -> list[tuple[str, str, list[dict]]]:
    out = []
    rows = s.exec(select(Booking, Resource).join(Resource)
                  .where(Booking.wedding_id == w.id, Booking.status.in_(LIVE))).all()
    for b, r in rows:
        if guests and r.type == "venue" and r.capacity and r.capacity < guests:
            venues = s.exec(select(Resource).where(Resource.type == "venue", Resource.capacity >= guests)
                            .order_by(Resource.capacity)).all()
            # bigger hall at the same property first ("Banjara Hall" -> "Banjara Grand Hall")
            venues.sort(key=lambda v: v.name.split()[0] != r.name.split()[0])
            opts = [_opt(f"Move to {v.name} (capacity {v.capacity})",
                         {"type": "move_booking", "booking_id": b.id, "resource_id": v.id})
                    for v in venues if _is_free(s, v.id, b.date, b.slot)][:2]
            opts.append(_opt(f"Ask the family to cap guests at {r.capacity}"))
            out.append(("capacity", f"{r.name} holds {r.capacity}, guest count is now {guests} "
                                    f"({guests - r.capacity} over) on {b.date} {b.slot}", opts))
        if guests and r.type == "caterer" and b.quantity:
            if b.quantity < guests:
                gap = guests - b.quantity
                out.append(("catering", f"{r.name} quote is short by {gap} plates "
                                        f"({b.quantity} quoted, {guests} guests)",
                            [_opt(f"Add a second batch of {gap} plates",
                                  {"type": "set_quantity", "booking_id": b.id, "quantity": guests})]))
            elif b.quantity > guests * 1.1:
                extra = b.quantity - guests
                out.append(("over_order", f"{r.name} has {extra} extra plates "
                                          f"({b.quantity} ordered, {guests} guests)",
                            [_opt(f"Request a revised quote for {guests} plates",
                                  {"type": "set_quantity", "booking_id": b.id, "quantity": guests})]))
        if r.type != "venue":
            other = s.exec(select(Booking).where(Booking.resource_id == r.id, Booking.date == b.date,
                                                 Booking.wedding_id != w.id,
                                                 Booking.status.in_(LIVE))).first()
            if other:
                out.append(("vendor_clash", f"{r.name} is also booked by another wedding on {b.date}",
                            [_opt("Ask the vendor to confirm they can cover both"),
                             _opt(f"Find another {r.type}")]))
    facts = s.exec(select(Fact).where(Fact.wedding_id == w.id, Fact.superseded_by.is_(None))).all()
    promises = [f for f in facts if f.attribute in ("promise", "constraint")]
    for inv in (f for f in facts if f.attribute == "invoice"):
        for p in promises:
            if _words(inv.value) & _words(p.value):
                out.append(("broken_promise",
                            f"Invoice from {inv.entity} ('{inv.value}') breaks {p.attribute} "
                            f"'{p.value}' (source: {p.source}, {p.created_at:%d %b %Y})",
                            [_opt("Send the vendor a correction (draft for approval)"),
                             _opt("Accept the invoice as is")]))
    return out


def run_conflict_checks(wedding_id: int) -> list[Conflict]:
    with database.session() as s:
        w = s.get(Wedding, wedding_id)
        if not w:
            return []
        days = max((w.date - Date.today()).days, 1) if w.date else 180
        open_q = select(ConflictRow).where(ConflictRow.wedding_id == wedding_id,
                                           ConflictRow.status == "open")
        known = {(r.type, r.details) for r in s.exec(open_q)}
        for typ, details, opts in _found(s, w, _guests(s, w)):
            if (typ, details) not in known:
                known.add((typ, details))
                s.add(ConflictRow(wedding_id=wedding_id, type=typ, details=details, options=opts,
                                  score=round(IMPACT[typ] * 100 / days, 2)))
        s.commit()
        return [_conflict(r) for r in s.exec(open_q.order_by(ConflictRow.score.desc()))]
