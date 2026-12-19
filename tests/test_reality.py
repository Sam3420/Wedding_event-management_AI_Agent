"""Wishlist reality check: the numbers in data/seed/reality/test_reality_math.py, against the real DB."""

import json
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from agent import graph, reality_agent
from db import budget_seed, database, reality, reality_seed
from db.models import PriceItem, PriceObservation, Resource, Wedding, WishlistItem

SEED = json.loads(open("data/seed/reality/seed_data/iyer_wedding.json", encoding="utf-8").read())
OTHERS = ["Lakshmi", "Arjun", "Ravi", "Kiran", "Meena", "Rohit", "LED wall", "Reddy", "Sharma"]
PLAN = [("prewedding_destination", "drop", None), ("crystal_chandeliers", "swap", "fairy_light_canopy"),
        ("venue_premium_hall", "swap", "venue_garden_lawn"), ("live_band", "swap", "dj_dhol"),
        ("catering_3_live", "swap", "catering_1_live")]


@pytest.fixture
def iyer(reddy, sharma):
    """All three weddings seeded, so isolation is tested against real neighbours."""
    with database.session() as s:
        s.add(Resource(type="venue", name="Lotus Lawn", capacity=300))
        s.commit()
    budget_seed.load({"Reddy wedding": reddy.id, "Sharma wedding": sharma.id})
    wid, _ = reality_seed.load(with_wishlist=True)
    return wid


@pytest.fixture
def empty_iyer(reddy, sharma):
    wid, _ = reality_seed.load(with_wishlist=False)
    return wid


def fake_groq(reply: dict, seen: list):
    class FakeGroq:
        def __init__(self, api_key):
            self.chat = NS(completions=NS(create=self.create))

        def create(self, **kw):
            seen.append(kw["messages"][-1]["content"])
            return NS(choices=[NS(message=NS(content=json.dumps(reply)))])
    return FakeGroq


# ---------- 2. reference numbers from the DB ----------

def test_estimates_use_past_actuals(iyer):
    assert reality.estimate("mandap_fresh_flower", 150)["expected"] == 360_000
    assert reality.estimate("catering_3_live", 150)["expected"] == 540_000
    assert reality.estimate("crystal_chandeliers", 150)["expected"] == 165_000


def test_wishlist_does_not_fit_and_the_plan_matches(iyer):
    c = reality.reality_check(iyer)
    assert (c["budget"], c["reserve"], c["target"]) == (2_500_000, 125_000, 2_375_000)
    assert (c["expected"], c["low"], c["high"], c["gap"]) == (2_982_500, 2_735_000, 3_230_000, 607_500)
    p = c["plan"]
    assert [(x["item_id"], x["action"], x["to_item"]) for x in p["changes"]] == PLAN
    assert (p["saving"], p["total"], p["total_with_reserve"], p["fits"]) == (615_000, 2_367_500, 2_492_500, True)
    musts = {line["item_id"] for line in c["lines"] if line["tag"] == "must"}
    assert not musts & {x["item_id"] for x in p["changes"]}
    assert c["quote_gap_pct"] == 8.1
    assert {x["item_id"]: x["seen_month"] for x in p["changes"]}["crystal_chandeliers"] == "2025-12"  # P3
    assert {t["wish"] for t in c["protected"]} == {"fresh flower mandap", "floral entrance tunnel",
                                                   "candid photos plus a cinematic film"}


def test_seed_counts(iyer):
    with database.session() as s:
        assert len(s.exec(select(PriceItem)).all()) == 21
        assert len(s.exec(select(PriceObservation)).all()) == 55
        assert len(s.exec(select(WishlistItem)).all()) == 13


# ---------- 3. matcher ----------

def test_keyword_matcher_maps_all_13_seeded_wishes(empty_iyer):
    with database.session() as s:
        items = {i.id: i.name for i in s.exec(select(PriceItem))}
    for w in SEED["wishlist"]:
        assert reality_agent.keyword_match(w["wish"], items) == w["expected_item_id"], w["wish"]
    assert reality_agent.keyword_match("ice sculpture swan", items) is None
    assert reality_agent.keyword_match("fresh juice bar", items) is None


def test_llm_matcher_rejects_ids_outside_the_price_book(empty_iyer, monkeypatch):
    monkeypatch.setattr(reality_agent, "GROQ_API_KEY", "k")
    monkeypatch.setattr(reality_agent, "Groq", fake_groq(
        {"matches": [{"wish": "Drone shots", "item_id": "drone"}, {"wish": "Swan", "item_id": "ice_swan"}]}, []))
    assert reality_agent.match_items(["Drone shots", "Ice sculpture swan"]) == ["drone", None]


def test_unknown_wish_needs_a_quote_and_is_left_out(iyer):
    before = reality.reality_check(iyer)["expected"]
    reality_agent.intake(iyer, "Ice sculpture swan", tag="want")
    c = reality.reality_check(iyer)
    swan = next(line for line in c["lines"] if line["wish"] == "Ice sculpture swan")
    assert swan["needs_quote"] and swan["plan"] == "needs_quote"
    assert c["expected"] == before


def test_intake_stores_tags_and_remembers_who_said_them(empty_iyer, monkeypatch):
    monkeypatch.setattr(reality_agent, "parse_wishlist", lambda text: [
        {"wish": "Fresh flower mandap", "tag": "must"}, {"wish": "Drone shots", "tag": "nice"},
        {"wish": "Live band for the sangeet", "tag": "want"}])
    rows = reality_agent.intake(empty_iyer, SEED["wishlist_message"]["text"], from_user_id=57001)
    assert [r["item_id"] for r in rows] == ["mandap_fresh_flower", "drone", "live_band"]
    tags = reality.wish_tags_memory(empty_iyer)
    assert {(t["wish"], t["tag"], t["who"]) for t in tags} == {
        ("fresh flower mandap", "must", "Divya (bride)"), ("drone shots", "nice", "Divya (bride)")}


# ---------- 4. planner overrides ----------

def test_adjust_locks_must_haves_and_never_drops_a_want(iyer):
    with pytest.raises(ValueError, match="must-have"):
        reality.apply_adjustment(iyer, "mandap_fresh_flower", "drop")
    with pytest.raises(ValueError, match="must-have"):
        reality.apply_adjustment(iyer, "floral_tunnel", "swap")
    with pytest.raises(ValueError, match="only be swapped"):
        reality.apply_adjustment(iyer, "live_band", "drop")


def test_keeping_the_live_band_covers_the_gap_another_way(iyer):
    c = reality.apply_adjustment(iyer, "live_band", "keep")
    assert "live_band" not in {x["item_id"] for x in c["plan"]["changes"]}
    assert c["plan"]["fits"] and c["plan"]["total"] <= c["target"]
    back = reality.apply_adjustment(iyer, "live_band", "swap")
    assert [(x["item_id"], x["action"], x["to_item"]) for x in back["plan"]["changes"]] == PLAN


# ---------- 5. no invented money ----------

def test_invented_amount_falls_back_to_templates(iyer, monkeypatch):
    monkeypatch.setattr(reality_agent, "GROQ_API_KEY", "k")
    monkeypatch.setattr(reality_agent, "Groq", fake_groq(
        {"summary": "Over by ₹7,00,000.", "client_draft": "Hi Divya, it costs ₹30L."}, []))
    c = reality_agent.reality_check(iyer)
    assert (c["summary"], c["client_draft"]) == reality_agent.templates(reality.reality_check(iyer))


def test_every_money_figure_comes_from_the_service(iyer, monkeypatch):
    good = {"summary": "Gap ₹6,07,500; plan ₹23,67,500 saves ₹6,15,000 (Rs 1.1L less for the lawn).",
            "client_draft": "Hi Divya! Your full wishlist would cost about ₹29.8L. Here's a version at ₹24.9L."}
    monkeypatch.setattr(reality_agent, "GROQ_API_KEY", "k")
    monkeypatch.setattr(reality_agent, "Groq", fake_groq(good, []))
    c = reality_agent.reality_check(iyer)
    assert (c["summary"], c["client_draft"]) == (good["summary"], good["client_draft"])
    source = json.dumps(reality_agent._facts(reality.reality_check(iyer)), ensure_ascii=False)
    for text in reality_agent.templates(reality.reality_check(iyer)):
        assert reality_agent.money_ok(text, source)


def test_texts_are_cached_until_the_plan_changes(iyer, monkeypatch):
    seen = []
    monkeypatch.setattr(reality_agent, "GROQ_API_KEY", "k")
    monkeypatch.setattr(reality_agent, "Groq", fake_groq({"summary": "s", "client_draft": "c"}, seen))
    reality_agent.reality_check(iyer)
    reality_agent.reality_check(iyer)
    assert len(seen) == 1
    reality.apply_adjustment(iyer, "live_band", "keep")
    reality_agent.reality_check(iyer)
    assert len(seen) == 2


# ---------- 6. isolation ----------

def test_iyer_never_mentions_other_weddings(iyer, monkeypatch):
    seen = []
    monkeypatch.setattr(reality_agent, "GROQ_API_KEY", "k")
    monkeypatch.setattr(reality_agent, "Groq", fake_groq({"summary": "s", "client_draft": "c"}, seen))
    out = json.dumps(reality_agent.reality_check(iyer), ensure_ascii=False) + seen[0]
    assert not [n for n in OTHERS if n in out]
    assert reality_agent.templates(reality.reality_check(iyer))[1].startswith("Hi Divya!")


# ---------- bot, approval, wrap-up ----------

def test_bot_replies_at_once_and_parses_in_the_background(empty_iyer, monkeypatch):
    from db import service

    with database.session() as s:
        code = s.get(Wedding, empty_iyer).invite_code
    service.register_customer(code, 4242, "Divya")
    calls = []
    monkeypatch.setattr(graph, "_start", lambda fn, *a: calls.append(a))
    monkeypatch.setattr(graph, "classify_message", lambda t, h="": ["wishlist"])
    reply = graph.run_agent({"wedding_id": empty_iyer, "wedding_name": "Iyer wedding", "chat_id": 4242,
                             "text": SEED["wishlist_message"]["text"]})
    assert reply == ("Thanks, Divya! I'm checking what this costs based on recent weddings. "
                     "Priya will share a plan shortly.")
    assert calls == [(empty_iyer, SEED["wishlist_message"]["text"], 4242)]


def test_api_approve_sends_the_planners_message_and_marks_rows(iyer, sent):
    from api.main import app
    from db import service

    with database.session() as s:
        service.register_customer(s.get(Wedding, iyer).invite_code, 4242, "Divya")
    client = TestClient(app)
    check = client.get(f"/weddings/{iyer}/reality-check").json()
    assert (check["gap"], check["plan"]["total"]) == (607_500, 2_367_500)
    assert client.post(f"/weddings/{iyer}/reality-check/adjust",
                       json={"item_id": "mandap_fresh_flower", "action": "drop"}).status_code == 409
    r = client.post(f"/weddings/{iyer}/reality-check/approve", json={"client_message": "Hi Divya, here's the plan."})
    assert r.status_code == 200
    assert sent == [(4242, "Hi Divya, here's the plan.")]
    with database.session() as s:
        rows = {w.item_id: w for w in s.exec(select(WishlistItem))}
    assert (rows["live_band"].status, rows["live_band"].replaced_by) == ("swapped", "dj_dhol")
    assert rows["prewedding_destination"].status == "dropped"
    assert rows["mandap_fresh_flower"].status == "kept"
    assert len(client.get("/price-book").json()["items"]) == 21


def test_wrap_up_adds_a_price_observation_and_retains_a_summary(iyer, monkeypatch):
    retained = []
    monkeypatch.setattr(reality_agent, "remember_planner_lesson", lambda text, ctx, ts: retained.append(text))
    reality.approve(iyer)
    with database.session() as s:
        dj = s.exec(select(WishlistItem).where(WishlistItem.item_id == "live_band")).first()
    reality.set_actual(dj.id, 90_000)  # bought DJ + dhol for 90,000
    assert reality_agent.learn_prices(iyer) == ["dj_dhol"]
    assert reality.estimate("dj_dhol", 1)["seen_times"] == 4
    assert retained == ["DJ + dhol for Sangeet actually cost Rs 70,000 to Rs 90,000 across 4 past weddings "
                        "(median Rs 77,500)."]
    assert reality_agent.learn_prices(iyer) == []  # once per wedding


def test_two_wishes_on_one_item_are_priced_once(empty_iyer, monkeypatch):
    """Live Groq split "candid photos plus a cinematic film" in two; both match one item."""
    monkeypatch.setattr(reality_agent, "parse_wishlist", lambda text: [
        {"wish": "Candid photos", "tag": "want"}, {"wish": "Cinematic film", "tag": "must"},
        {"wish": "Drone shots", "tag": "nice"}])
    monkeypatch.setattr(reality_agent, "match_items", lambda wishes: ["candid_photo_film", "candid_photo_film", "drone"])
    rows = reality_agent.intake(empty_iyer, "mood board")
    assert [(r["wish"], r["item_id"], r["tag"]) for r in rows] == [
        ("Candid photos + Cinematic film", "candid_photo_film", "must"), ("Drone shots", "drone", "nice")]
    reality_agent.intake(empty_iyer, "Candid photography and film", tag="want")  # same item, new wording
    assert len(reality.reality_check(empty_iyer)["lines"]) == 2


def test_money_check_compares_figures_not_punctuation():
    src = '{"saving": "₹2,00,000", "evidence": "cost Rs 80,000 instead", "short": "₹29.8L"}'
    assert reality_agent.money_ok("Drop Goa (saving ₹2,00,000, shoot Rs 80,000), about ₹29.8L.", src)
    assert reality_agent.money_ok("A local shoot is ₹80,000.", src)
    assert not reality_agent.money_ok("Saving ₹4,15,000 total.", src)  # a sum the model made up
    src2 = '{"gap": "₹6,07,500", "target": "₹23,75,000"}'
    assert reality_agent.money_ok("₹6.07\u202fL over the spendable ₹23.75L (₹6.1L)", src2)  # rounding, live Groq
    assert not reality_agent.money_ok("over by ₹6.2L", src2)
    assert not reality_agent.money_ok("saved ₹4.15L", src2)


def test_a_wish_the_planner_tags_is_credited_to_the_planner(empty_iyer):
    reality_agent.intake(empty_iyer, "Guest transfers", tag="must")
    assert [t["who"] for t in reality.wish_tags_memory(empty_iyer)] == ["the planner"]


def test_a_groq_error_is_not_cached(iyer, monkeypatch):
    monkeypatch.setattr(reality_agent, "GROQ_API_KEY", "k")

    class Down:
        def __init__(self, api_key):
            raise RuntimeError("429 rate limited")
    monkeypatch.setattr(reality_agent, "Groq", Down)
    first = reality_agent.reality_check(iyer)
    assert (first["summary"], first["client_draft"]) == reality_agent.templates(reality.reality_check(iyer))
    monkeypatch.setattr(reality_agent, "Groq", fake_groq({"summary": "s", "client_draft": "c"}, []))
    assert reality_agent.reality_check(iyer)["summary"] == "s"


def test_mood_board_survives_groq_being_down(empty_iyer, monkeypatch):
    """Groq's daily cap ran out during the live run and the mood board was lost; now rules take over."""
    monkeypatch.setattr(reality_agent, "GROQ_API_KEY", "k")

    class Down:
        def __init__(self, api_key):
            raise RuntimeError("429 requests per day")
    monkeypatch.setattr(reality_agent, "Groq", Down)
    rows = reality_agent.intake(empty_iyer, SEED["wishlist_message"]["text"], from_user_id=57001)
    expected = {(w["expected_item_id"], w["tag"]) for w in SEED["wishlist"] if w["expected_item_id"] != "guest_transfers"}
    assert {(r["item_id"], r["tag"]) for r in rows} == expected
    assert len(rows) == 12
