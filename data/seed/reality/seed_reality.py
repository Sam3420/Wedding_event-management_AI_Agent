"""Load the wishlist reality-check seed data into SQLite and (optionally) Hindsight.

Usage:
  python seed_reality.py --db app.db                # SQLite only
  python seed_reality.py --db app.db --hindsight    # also retain memories
Adds tables price_items, price_observations, lookalikes, wishlist_items,
planner_settings; adds the Iyer wedding and its members; mirrors memories
into facts. Safe to run after the guest-count budget seed (seed_budget.py).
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
CREATE TABLE IF NOT EXISTS facts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, wedding_id INTEGER, bank_id TEXT, kind TEXT,
  topic TEXT, category TEXT, priority TEXT, status TEXT, said_by INTEGER,
  content TEXT, created_at TEXT, superseded_by INTEGER, UNIQUE (bank_id, content));
CREATE TABLE IF NOT EXISTS price_items (
  id TEXT PRIMARY KEY, name TEXT, category TEXT, unit TEXT);
CREATE TABLE IF NOT EXISTS price_observations (
  id INTEGER PRIMARY KEY AUTOINCREMENT, item_id TEXT, past_wedding TEXT, month TEXT,
  guests INTEGER, quoted INTEGER, actual INTEGER, UNIQUE (item_id, past_wedding));
CREATE TABLE IF NOT EXISTS lookalikes (
  from_item TEXT PRIMARY KEY, to_item TEXT, evidence TEXT, seen_at TEXT);
CREATE TABLE IF NOT EXISTS wishlist_items (
  id INTEGER PRIMARY KEY AUTOINCREMENT, wedding_id INTEGER, wish TEXT, item_id TEXT,
  tag TEXT, status TEXT DEFAULT 'wished', replaced_by TEXT, UNIQUE (wedding_id, wish));
CREATE TABLE IF NOT EXISTS planner_settings (key TEXT PRIMARY KEY, value TEXT);
"""


def j(name: str) -> dict:
    return json.loads((SEED / name).read_text())


def seed_sqlite(db: Path) -> None:
    con = sqlite3.connect(db)
    con.executescript(SCHEMA)
    iy = j("iyer_wedding.json")
    w = iy["wedding"]
    con.execute("INSERT OR REPLACE INTO weddings VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (w["id"], w["slug"], w["name"], w["date"], w["city"], w["guest_count"], w["total_budget"],
                 None, w["invite_code"], w["bank_id"], w["status"]))
    for m in w["members"]:
        con.execute("INSERT OR REPLACE INTO customers VALUES (?,?,?,?,?,?,?)",
                    (m["telegram_user_id"], w["id"], m["name"], m["role"], m["side"],
                     int(m["is_primary"]), int(m["can_confirm_changes"])))
    con.execute("INSERT OR REPLACE INTO planner_settings VALUES ('reserve_pct', ?)",
                (str(iy["planner_settings"]["reserve_pct"]),))
    for it in j("price_book.json")["items"]:
        con.execute("INSERT OR REPLACE INTO price_items VALUES (?,?,?,?)",
                    (it["id"], it["name"], it["category"], it["unit"]))
        for o in it["observations"]:
            con.execute("INSERT OR REPLACE INTO price_observations (item_id, past_wedding, month, guests, quoted, actual)"
                        " VALUES (?,?,?,?,?,?)",
                        (it["id"], o["past_wedding"], o["month"], o["guests"], o["quoted"], o["actual"]))
    for l in j("lookalikes.json")["lookalikes"]:
        con.execute("INSERT OR REPLACE INTO lookalikes VALUES (?,?,?,?)",
                    (l["from_item"], l["to_item"], l["evidence"], l["seen_at"]))
    # The wishlist rows are what the agent produces after parsing Divya's message.
    # Seed them only for UI work; the demo should create them live (use --no-wishlist).
    for wi in iy["wishlist"]:
        con.execute("INSERT OR IGNORE INTO wishlist_items (wedding_id, wish, item_id, tag) VALUES (?,?,?,?)",
                    (w["id"], wi["wish"], wi["expected_item_id"], wi["tag"]))
    banks = {w["bank_id"]: w["id"]}
    for m in j("reality_memories.json")["memories"]:
        con.execute("INSERT OR IGNORE INTO facts (wedding_id, bank_id, kind, topic, category, priority, status,"
                    " said_by, content, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (banks.get(m["bank_id"]), m["bank_id"], m["kind"], m.get("topic"), m.get("category"),
                     m.get("priority"), m.get("status", "decided"), m.get("said_by"), m["content"], m["timestamp"]))
    con.commit()
    print("SQLite seeded:", {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                             for t in ["price_items", "price_observations", "lookalikes", "wishlist_items", "facts"]})
    con.close()


def drop_wishlist(db: Path) -> None:
    con = sqlite3.connect(db)
    con.execute("DELETE FROM wishlist_items WHERE wedding_id = 3")
    con.execute("DELETE FROM facts WHERE bank_id = 'wedding-iyer'")
    con.commit()
    con.close()
    print("Removed the Iyer wishlist so the demo can create it live.")


def seed_hindsight(include_wishlist: bool) -> None:
    try:
        from hindsight_client import Hindsight  # pip install hindsight-client
    except ImportError as e:
        raise SystemExit(f"hindsight-client missing or import path differs ({e}); check the Hindsight docs.")
    hs = Hindsight(base_url=os.environ.get("HINDSIGHT_URL", "http://localhost:8888"))
    # If banks must exist before retain, create planner-lessons and wedding-iyer first (Memory Banks API).
    n = 0
    for m in j("reality_memories.json")["memories"]:
        if m["bank_id"] == "wedding-iyer" and not include_wishlist:
            continue
        hs.retain(bank_id=m["bank_id"], content=m["content"], context=m["context"], timestamp=m["timestamp"])
        n += 1
    print(f"Hindsight: retained {n} memories")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="app.db")
    ap.add_argument("--hindsight", action="store_true")
    ap.add_argument("--no-wishlist", action="store_true",
                    help="leave Divya's wishlist out so the live demo creates it")
    a = ap.parse_args()
    seed_sqlite(Path(a.db))
    if a.no_wishlist:
        drop_wishlist(Path(a.db))
    if a.hindsight:
        seed_hindsight(include_wishlist=not a.no_wishlist)
