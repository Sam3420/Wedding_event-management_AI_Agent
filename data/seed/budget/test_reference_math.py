"""Expected numbers for the budget demo. Run: pytest -q test_reference_math.py"""
from reference_math import budget_status, guest_change_impact, load, pick_cuts

D = load()


def test_reddy_status_before_change():
    st = budget_status(D, 1)
    assert st.total_budget == 4_000_000
    assert st.committed == 3_913_000
    assert st.addons_total == 225_000
    assert st.headroom == 87_000


def test_reddy_280_guests_impact():
    imp = guest_change_impact(D, 1, 280)
    by_cat = {l["category"]: l["amount"] for l in imp.lines}
    assert by_cat == {"catering": 216_000, "invitations": 48_000,
                      "logistics": 72_000, "venue": 150_000}
    assert imp.total == 486_000
    assert imp.total - budget_status(D, 1).headroom == 399_000   # over budget by this much


def test_reddy_cuts_respect_remembered_priorities():
    plan = pick_cuts(D, 1, 399_000)
    assert [o["id"] for o in plan.chosen] == ["R1", "R2", "R3", "R4"]
    assert plan.saving == 400_000
    assert plan.excluded_categories == ["catering", "photography"]
    assert plan.needs_ok_from == [55187]          # Arjun asked for the LED wall


def test_sharma_gets_opposite_cuts():
    st = budget_status(D, 2)
    assert st.committed == 2_420_000 and st.headroom == 80_000
    imp = guest_change_impact(D, 2, 180)
    assert imp.total == 108_000
    plan = pick_cuts(D, 2, imp.total - st.headroom)
    assert plan.gap == 28_000
    assert [o["id"] for o in plan.chosen] == ["S2"]   # food cut, decor protected
    assert plan.excluded_categories == ["decor", "photography"]


def test_tentative_statement_does_not_change_guest_count():
    assert D["weddings"][1]["guest_count"] == 220
    kiran = [m for m in D["memories"] if m.get("said_by") == 55311]
    assert kiran and kiran[0]["status"] == "tentative"


def test_no_change_no_cuts():
    assert pick_cuts(D, 1, 0).chosen == []
