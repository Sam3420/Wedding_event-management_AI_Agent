"""Demo data: `python -m db.seed` resets the DB; `--if-empty` only seeds a fresh DB."""

import sys
from datetime import date, datetime, timezone

from sqlmodel import SQLModel, select

from db import budget_seed, database, reality_seed
from db.models import Booking, Fact, Resource, Wedding
from db.service import add_reminder, create_wedding, invite_link, record_fact

RESOURCES = [
    ("venue", "Banjara Hall", 250),
    ("venue", "Banjara Grand Hall", 400),
    ("venue", "Lotus Lawn", 300),
    ("caterer", "Annapurna Caterers", None),
    ("florist", "Petal Studio", None),
    ("photographer", "Lens & Light", None),
]


def service_code(wedding_id: int) -> str:
    with database.session() as s:
        return s.get(Wedding, wedding_id).invite_code


def seed() -> None:
    SQLModel.metadata.drop_all(database.engine)
    database.init_db()
    with database.session() as s:
        s.add_all(Resource(type=t, name=n, capacity=cap) for t, n, cap in RESOURCES)
        s.commit()

    reddy, reddy_link = create_wedding(
        "Reddy wedding", date(2027, 1, 15), "Banjara Hall", 220, 4_000_000,
        faq={"sangeet": "Sangeet is on 14 Jan at 7 pm, Lotus Lawn.",
             "dress code": "Sangeet: pastels. Wedding: traditional.",
             "venue address": "Banjara Hall, Road No. 12, Banjara Hills, Hyderabad."})
    sharma, sharma_link = create_wedding(
        "Sharma wedding", date(2027, 1, 20), "Lotus Lawn", 150, 2_500_000,
        faq={"sangeet": "Sangeet is on 19 Jan at 6 pm, Lotus Lawn.",
             "dress code": "Sangeet: Indo-western. Wedding: traditional.",
             "venue address": "Lotus Lawn, Gachibowli, Hyderabad."})

    with database.session() as s:
        rid = {r.name: r.id for r in s.exec(select(Resource))}
        s.add_all([
            Booking(wedding_id=reddy.id, resource_id=rid["Banjara Hall"], date=date(2027, 1, 15),
                    slot="evening", status="confirmed"),
            Booking(wedding_id=reddy.id, resource_id=rid["Annapurna Caterers"], date=date(2027, 1, 15),
                    slot="evening", status="confirmed", quantity=220),
            Booking(wedding_id=reddy.id, resource_id=rid["Petal Studio"], date=date(2027, 1, 15),
                    slot="morning", status="confirmed"),
            Booking(wedding_id=sharma.id, resource_id=rid["Lotus Lawn"], date=date(2027, 1, 20),
                    slot="evening", status="confirmed"),
        ])
        s.commit()

    record_fact(reddy.id, "Reddy wedding", "guest_count", "220", "planner form, 2026-08-02")
    record_fact(reddy.id, "bride", "constraint", "Bride hates lilies", "chat with bride, 2026-08-20")
    record_fact(reddy.id, "Petal Studio", "promise", "Hydrangeas instead of lilies for the mandap",
                "voice note from florist, 2026-09-12")
    record_fact(reddy.id, "bride's mother", "preference", "Fully vegetarian menu for all events",
                "chat with bride's mother, 2026-10-02")
    record_fact(reddy.id, "groom's grandmother", "constraint", "Needs ground-floor room, no stairs",
                "chat with groom, 2026-10-05")
    record_fact(sharma.id, "Sharma wedding", "guest_count", "150", "planner form, 2026-09-01")
    record_fact(sharma.id, "bride", "preference", "Marigold and jasmine decor",
                "chat with bride, 2026-09-15")
    # backdate seed facts so the dashboard shows realistic sources
    with database.session() as s:
        for f in s.exec(select(Fact)):
            f.created_at = datetime.fromisoformat(f.source.rsplit(", ", 1)[1]).replace(tzinfo=timezone.utc)
            s.add(f)
        s.commit()
    # budgets, family roster and remembered budget priorities (data/seed/budget)
    lessons = budget_seed.load({"Reddy wedding": reddy.id, "Sharma wedding": sharma.id})
    # price book + Iyer wedding at intake; --with-wishlist pre-fills Divya's wishlist for UI work
    iyer_id, price_lessons = reality_seed.load(with_wishlist="--with-wishlist" in sys.argv)
    lessons += price_lessons

    add_reminder(reddy.id, datetime(2027, 1, 13, 4, 30, tzinfo=timezone.utc),  # 10 am IST
                 "Mehendi tomorrow at 4 pm, Lotus Lawn. Please arrive by 3:45.")
    add_reminder(reddy.id, datetime(2027, 1, 8, 4, 30, tzinfo=timezone.utc),
                 "Confirm the final plate count with Annapurna Caterers.", "planner")

    print(f"Reddy wedding  invite: {reddy_link}")
    print(f"Sharma wedding invite: {sharma_link}")
    print(f"Iyer wedding   invite: {invite_link(service_code(iyer_id))}")

    # best effort: if Hindsight is down, facts stay pending and sync on the next message
    from agent.fact_service import sync_pending_memories  # lazy: needs hindsight-client
    from agent.memory_service import remember_planner_lesson

    for wid in (reddy.id, sharma.id, iyer_id):
        sync_pending_memories(wid)
    try:
        for m in lessons:
            remember_planner_lesson(m["content"], m["context"], m["timestamp"])
        print(f"planner-lessons: {len(lessons)} lessons retained")
    except Exception as e:  # the budget still works: lessons fall back to past_weddings numbers
        print(f"planner-lessons not retained ({e}); budget lessons use the past-weddings table")


if __name__ == "__main__":
    database.init_db()
    with database.session() as s:
        has_data = s.exec(select(Wedding)).first() is not None
    if "--if-empty" in sys.argv and has_data:
        print("DB already seeded, skipping")
    else:
        seed()
