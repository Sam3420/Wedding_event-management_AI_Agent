"""Expected numbers for the wishlist reality-check demo. Run: pytest -q test_reality_math.py"""
import json
from pathlib import Path

from reality_math import estimate, fit_to_budget, load, quote_gap_pct, reality_check

D = load()


def test_estimates_use_past_actuals():
    assert estimate(D, "mandap_fresh_flower", 150).expected == 360_000
    assert estimate(D, "catering_3_live", 150).expected == 540_000          # 3,600 x 150
    assert estimate(D, "crystal_chandeliers", 150).expected == 165_000      # median of 2 values


def test_wishlist_does_not_fit():
    c = reality_check(D)
    assert (c.budget, c.reserve, c.target) == (2_500_000, 125_000, 2_375_000)
    assert c.wishlist_expected == 2_982_500
    assert (c.wishlist_low, c.wishlist_high) == (2_735_000, 3_230_000)
    assert c.gap == 607_500


def test_fit_plan_keeps_must_haves_and_uses_fewest_changes():
    c = reality_check(D)
    p = fit_to_budget(D, c)
    got = [(ch["item_id"], ch["action"], ch["to_item"]) for ch in p.changes]
    assert got == [
        ("prewedding_destination", "drop", None),
        ("crystal_chandeliers", "swap", "fairy_light_canopy"),
        ("venue_premium_hall", "swap", "venue_garden_lawn"),
        ("live_band", "swap", "dj_dhol"),
        ("catering_3_live", "swap", "catering_1_live"),
    ]
    assert p.saving == 615_000
    assert p.total == 2_367_500
    assert p.total + c.reserve <= c.budget
    musts = {l["item_id"] for l in c.lines if l["tag"] == "must"}
    assert not musts & {ch["item_id"] for ch in p.changes}


def test_quotes_run_below_actuals():
    assert quote_gap_pct(D) == 8.1


def test_memories_cover_every_price_book_item():
    mem = json.loads((Path(__file__).parent / "seed_data/reality_memories.json").read_text())["memories"]
    covered = {m["item_id"] for m in mem if m.get("topic") == "price_book"}
    assert covered == set(D["items"])
