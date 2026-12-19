"""Load the budget demo data into SQLite and (optionally) Hindsight.

Usage:
  python seed_budget.py --db app.db                 # SQLite only
  python seed_budget.py --db app.db --hindsight     # also retain memories
  python seed_budget.py --db app.db --reset         # drop seed tables first

Hindsight URL comes from HINDSIGHT_URL (default http://localhost:8888).
If your app already has its own tables (SQLModel), map these columns onto them
instead of using the CREATE TABLE statements below.
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
from pathlib import Path

SEED = Path(__file__).parent / "seed_data"

SCHEMA = """
CREATE TABLE IF NOT EXISTS weddings (
  id INTEGER PRIMARY KEY, slug TEXT UNIQUE, name TEXT, date TEXT, city TEXT,
  guest_count INTEGER, total_budget INTEGER, venue_resource_id INTEGER,
  invite_code TEXT UNIQUE, bank_id TEXT UNIQUE, status TEXT);
CREATE TABLE IF NOT EXISTS customers (
  telegram_user_id INTEGER PRIMARY KEY, wedding_id INTEGER, name TEXT, role TEXT,
  side TEXT, is_primary INTEGER, can_confirm_changes INTEGER);
CREATE TABLE IF NOT EXISTS resources (
  id INTEGER PRIMARY KEY, type TEXT, name TEXT, area TEXT, capacity INTEGER,
  upgrade_to INTEGER, upgrade_cost INTEGER, price_per_guest INTEGER);
CREATE TABLE IF NOT EXISTS budget_items (
  id INTEGER PRIMARY KEY, wedding_id INTEGER, category TEXT, description TEXT,
  vendor_id INTEGER, amount INTEGER, is_addon INTEGER, requested_by INTEGER,
  requested_on TEXT, reason TEXT, status TEXT DEFAULT 'committed');
CREATE TABLE IF NOT EXISTS cost_drivers (
  id INTEGER PRIMARY KEY AUTOINCREMENT, wedding_id INTEGER, category TEXT, kind TEXT,
  rate INTEGER, out_of_town_ratio REAL, guests_per_room INTEGER, nights INTEGER,
  room_rate INTEGER, label TEXT);
CREATE TABLE IF NOT EXISTS savings_options (
  id TEXT PRIMARY KEY, wedding_id INTEGER, category TEXT, description TEXT,
  saving INTEGER, affects_item INTEGER, needs_ok_from INTEGER, status TEXT DEFAULT 'available');
CREATE TABLE IF NOT EXISTS past_weddings (
  id TEXT PRIMARY KEY, month TEXT, guests INTEGER, late_guest_change INTEGER,
  planned_json TEXT, actual_json TEXT, planned_total INTEGER, actual_total INTEGER);
CREATE TABLE IF NOT EXISTS facts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, wedding_id INTEGER, bank_id TEXT, kind TEXT,
  topic TEXT, category TEXT, priority TEXT, status TEXT, said_by INTEGER,
  content TEXT, created_at TEXT, superseded_by INTEGER,
  UNIQUE (bank_id, content));
"""
TABLES = ["weddings", "customers", "resources", "budget_items", "cost_drivers",
          "savings_options", "past_weddings", "facts"]


def j(name: str) -> dict:
    return json.loads((SEED / name).read_text())


def seed_sqlite(db: Path, reset: bool) -> None:
    con = sqlite3.connect(db)
    if reset:
        for t in TABLES:
            con.execute(f"DROP TABLE IF EXISTS {t}")
    con.executescript(SCHEMA)

    wd = j("weddings.json")
    bank_to_wedding = {}
    for w in wd["weddings"]:
        bank_to_wedding[w["bank_id"]] = w["id"]
        con.execute("INSERT OR REPLACE INTO weddings VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (w["id"], w["slug"], w["name"], w["date"], w["city"], w["guest_count"],
                     w["total_budget"], w["venue_resource_id"], w["invite_code"], w["bank_id"], w["status"]))
        for m in w["members"]:
            con.execute("INSERT OR REPLACE INTO customers VALUES (?,?,?,?,?,?,?)",
                        (m["telegram_user_id"], w["id"], m["name"], m["role"], m["side"],
                         int(m["is_primary"]), int(m["can_confirm_changes"])))

    for r in j("vendors.json")["resources"]:
        up_cost = next((v for k, v in r.items() if k.startswith("upgrade_cost_from_")), None)
        con.execute("INSERT OR REPLACE INTO resources VALUES (?,?,?,?,?,?,?,?)",
                    (r["id"], r["type"], r["name"], r["area"], r.get("capacity"),
                     r.get("upgrade_to"), up_cost, r.get("price_per_guest")))

    for i in j("budget_items.json")["budget_items"]:
        con.execute("INSERT OR REPLACE INTO budget_items (id, wedding_id, category, description, vendor_id, amount,"
                    " is_addon, requested_by, requested_on, reason) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (i["id"], i["wedding_id"], i["category"], i["description"], i["vendor_id"], i["amount"],
                     int(i["is_addon"]), i.get("requested_by"), i.get("requested_on"), i.get("reason")))

    con.execute("DELETE FROM cost_drivers")
    for d in j("cost_drivers.json")["cost_drivers"]:
        con.execute("INSERT INTO cost_drivers (wedding_id, category, kind, rate, out_of_town_ratio,"
                    " guests_per_room, nights, room_rate, label) VALUES (?,?,?,?,?,?,?,?,?)",
                    (d["wedding_id"], d["category"], d["kind"], d.get("rate"), d.get("out_of_town_ratio"),
                     d.get("guests_per_room"), d.get("nights"), d.get("room_rate"), d["label"]))

    for o in j("savings_options.json")["savings_options"]:
        con.execute("INSERT OR REPLACE INTO savings_options (id, wedding_id, category, description, saving,"
                    " affects_item, needs_ok_from) VALUES (?,?,?,?,?,?,?)",
                    (o["id"], o["wedding_id"], o["category"], o["description"], o["saving"],
                     o["affects_item"], o["needs_ok_from"]))

    for p in j("past_weddings.json")["past_weddings"]:
        con.execute("INSERT OR REPLACE INTO past_weddings VALUES (?,?,?,?,?,?,?,?)",
                    (p["id"], p["month"], p["guests"], int(p["late_guest_change"]),
                     json.dumps(p["planned"]), json.dumps(p["actual"]), p["planned_total"], p["actual_total"]))

    for m in j("memories.json")["memories"]:
        con.execute("INSERT OR IGNORE INTO facts (wedding_id, bank_id, kind, topic, category, priority, status,"
                    " said_by, content, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (bank_to_wedding.get(m["bank_id"]), m["bank_id"], m["kind"], m.get("topic"), m.get("category"),
                     m.get("priority"), m.get("status", "decided"), m.get("said_by"), m["content"], m["timestamp"]))

    con.commit()
    counts = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES}
    con.close()
    print("SQLite seeded:", counts)


def seed_hindsight() -> None:
    try:
        from hindsight_client import Hindsight  # pip install hindsight-client
    except ImportError as e:
        raise SystemExit(f"hindsight-client not installed or import name differs ({e}). "
                         "Check the Hindsight docs for the Python import path.")
    hs = Hindsight(base_url=os.environ.get("HINDSIGHT_URL", "http://localhost:8888"))
    # NOTE: if banks must be created before retain, create these three first
    # (check the Memory Banks API in the Hindsight docs):
    #   wedding-reddy, wedding-sharma, planner-lessons
    n = 0
    for m in j("memories.json")["memories"]:
        hs.retain(bank_id=m["bank_id"], content=m["content"],
                  context=m["context"], timestamp=m["timestamp"])
        n += 1
    print(f"Hindsight: retained {n} memories into wedding-reddy, wedding-sharma, planner-lessons")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="app.db")
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--hindsight", action="store_true")
    a = ap.parse_args()
    seed_sqlite(Path(a.db), a.reset)
    if a.hindsight:
        seed_hindsight()
