"""Budget feature: the numbers in data/seed/budget/test_reference_math.py, against the real DB."""

import re
from datetime import date
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from agent import budget_agent, fact_service, graph
from conflicts import actions
from db import budget, budget_seed, database, service
from db.models import BudgetItem, Resource, SavingsOption, Wedding

REDDY_PEOPLE = ["Lakshmi", "Arjun", "Ravi", "Kiran", "LED wall", "Reddy"]
SHARMA_PEOPLE = ["Meena", "Rohit", "tunnel", "Sharma"]


@pytest.fixture
def seeded(reddy, sharma):
    with database.session() as s:
        s.add(Resource(type="venue", name="Lotus Lawn", capacity=300))
        s.commit()
    budget_seed.load({"Reddy wedding": reddy.id, "Sharma wedding": sharma.id})
    return reddy.id, sharma.id


def fake_groq(content, seen):
    class FakeGroq:
        def __init__(self, api_key):
            self.chat = NS(completions=NS(create=self.create))

        def create(self, **kw):
            seen.append(kw["messages"][-1]["content"])
            return NS(choices=[NS(message=NS(content=content))])
    return FakeGroq


def say(monkeypatch, wedding_id, text, guests, chat_id=None):
    """Run the agent's update step with a faked extractor."""
    monkeypatch.setattr(fact_service, "extract_facts",
                        lambda t, n: [{"entity": "Reddy wedding", "attribute": "guest_count", "value": guests}])
    return graph.update({"wedding_id": wedding_id, "wedding_name": "Reddy wedding", "text": text,
                         "chat_id": chat_id, "source": "Telegram, Arjun, 2026-12-01"})["reply"]


# ---------- 1. reference numbers ----------

def test_reddy_status_before_change(seeded):
    st = budget.budget_status(seeded[0])
    assert (st["total_budget"], st["committed"], st["addons_total"], st["headroom"]) == \
        (4_000_000, 3_913_000, 225_000, 87_000)


def test_reddy_280_guests_impact(seeded):
    imp = budget.guest_change_impact(seeded[0], 280)
    assert {line["category"]: line["amount"] for line in imp["lines"]} == \
        {"catering": 216_000, "invitations": 48_000, "logistics": 72_000, "venue": 150_000}
    assert imp["total"] == 486_000
    assert budget.plan_guest_change(seeded[0], 280)["gap"] == 399_000


def test_reddy_cuts_respect_remembered_priorities(seeded):
    p = budget.plan_guest_change(seeded[0], 280)
    assert [o["id"] for o in p["options"]] == ["R1", "R2", "R3", "R4"]
    assert p["saving"] == 400_000
    assert [x["category"] for x in p["protected"]] == ["catering", "photography"]
    assert [(x["who"], x["date"]) for x in p["protected"]] == \
        [("Lakshmi (bride's mother)", "2026-08-14"), ("Arjun (groom)", "2026-08-20")]
    assert [(n["name"], n["asked_on"]) for n in p["needs_ok_from"]] == [("Arjun", "2026-09-10")]


def test_sharma_gets_opposite_cuts(seeded):
    st = budget.budget_status(seeded[1])
    assert (st["committed"], st["headroom"]) == (2_420_000, 80_000)
    p = budget.plan_guest_change(seeded[1], 180)
    assert (p["impact_total"], p["gap"]) == (108_000, 28_000)
    assert [o["id"] for o in p["options"]] == ["S2"]  # food cut, decor protected
    assert [x["category"] for x in p["protected"]] == ["decor", "photography"]


def test_no_change_no_cuts(seeded):
    assert budget.pick_cuts(seeded[0], 0, [])["chosen"] == []


def test_recalled_lesson_suffix_is_removed():
    raw = ("Decor ran 18% over. (Wrap-up summary over 6 past weddings (Nov 2025 to Feb 2026), "
           "no client names, 2026-02-20T12:30:00+00:00)")
    assert service.lesson_lines(raw) == ["Decor ran 18% over."]


def test_inr_indian_grouping():
    assert [budget.inr(n) for n in (486_000, 4_000_000, 1_000, 500, -399_000)] == \
        ["₹4,86,000", "₹40,00,000", "₹1,000", "₹500", "-₹3,99,000"]


# ---------- 2. isolation ----------

def test_proposals_never_mention_the_other_wedding(seeded, monkeypatch):
    seen = []
    monkeypatch.setattr(budget_agent, "GROQ_API_KEY", "k")
    monkeypatch.setattr(budget_agent, "Groq", fake_groq("Proposal.", seen))
    reddy = budget_agent.propose_for_guest_change(seeded[0], 220, 280)
    sharma = budget_agent.propose_for_guest_change(seeded[1], 150, 180)
    assert not any(n in seen[0] or n in reddy["explanation"] for n in SHARMA_PEOPLE)
    assert not any(n in seen[1] or n in sharma["explanation"] for n in REDDY_PEOPLE)


# ---------- 3. tentative or non-approver changes ----------

def test_maybe_does_not_change_guest_count(seeded, monkeypatch):
    reply = say(monkeypatch, seeded[0], "maybe 300 guests will come", "300")
    with database.session() as s:
        assert s.get(Wedding, seeded[0]).guest_count == 220
    assert "possible change" in reply
    assert budget.budget_view(seeded[0])["proposal"] is None
    assert any(r["value"] == "300" for r in budget.budget_view(seeded[0])["requests"])


def test_member_who_cannot_confirm_only_requests(seeded, monkeypatch):
    with database.session() as s:  # Kiran's phone
        w = s.get(Wedding, seeded[0])
    service.register_customer(w.invite_code, 555, "Kiran")
    from db.models import Customer
    with database.session() as s:
        c = s.get(Customer, 555)
        c.can_confirm_changes = False
        s.add(c)
        s.commit()
    say(monkeypatch, seeded[0], "We are 300 guests now", "300", chat_id=555)
    with database.session() as s:
        assert s.get(Wedding, seeded[0]).guest_count == 220


def test_seeded_kiran_request_is_shown_not_applied(seeded):
    view = budget.budget_view(seeded[0])
    assert view["requests"] == [{"value": "300", "who": "Kiran (cousin)", "date": "2026-11-25"}]
    assert view["projected_headroom"] == 87_000


# ---------- 4. guest change -> proposal -> approve ----------

def test_confirmed_change_creates_pending_proposal(seeded, monkeypatch):
    reply = say(monkeypatch, seeded[0], "We are now 280 guests.", "280")
    assert reply.startswith("Noted: 280 guests (previously 220). Your planner is reviewing")
    view = budget.budget_view(seeded[0])
    assert view["proposal"]["status"] == "pending"
    assert view["projected_headroom"] == -399_000
    assert view["headroom"] == 87_000  # nothing changes before approval


def test_approve_leaves_1000_headroom_and_tells_the_family(seeded, monkeypatch, sent):
    with database.session() as s:
        w = s.get(Wedding, seeded[0])
    service.register_customer(w.invite_code, 777, "Arjun")
    say(monkeypatch, seeded[0], "We are now 280 guests.", "280")
    pid = budget.budget_view(seeded[0])["proposal"]["id"]
    actions.approve_budget_proposal(pid)
    assert budget.budget_status(seeded[0])["headroom"] == 1_000
    with database.session() as s:
        assert {o.id for o in s.exec(select(SavingsOption)) if o.status == "applied"} == \
            {"R1", "R2", "R3", "R4"}
        assert s.get(BudgetItem, 1101).status == "removed"  # LED wall dropped
    assert sent and sent[0][0] == 777 and "approved the budget for 280 guests" in sent[0][1]
    with pytest.raises(ValueError):
        actions.approve_budget_proposal(pid)


def test_where_can_we_save_protects_meenas_decor(seeded):
    p = budget_agent.propose_savings(seeded[1], 28_000)
    assert p["option_ids"] == ["S2"]
    assert "Decor stays (Meena (bride)" in p["explanation"]


# ---------- 5. no invented rupee amounts ----------

def test_invented_amount_falls_back_to_template(seeded, monkeypatch):
    monkeypatch.setattr(budget_agent, "GROQ_API_KEY", "k")
    monkeypatch.setattr(budget_agent, "Groq", fake_groq("You are ₹4,10,000 over budget.", []))
    p = budget.plan_guest_change(seeded[0], 280)
    assert budget_agent.explain(p) == budget_agent.template(p)


def test_every_rupee_figure_comes_from_code(seeded, monkeypatch):
    good = "280 guests puts the wedding ₹3,99,000 over budget. Cuts save ₹4,00,000, including ₹80,000 on drapes."
    monkeypatch.setattr(budget_agent, "GROQ_API_KEY", "k")
    monkeypatch.setattr(budget_agent, "Groq", fake_groq(good, []))
    p = budget.plan_guest_change(seeded[0], 280)
    assert budget_agent.explain(p) == good
    allowed = budget_agent.allowed_amounts(p)
    for text in (good, budget_agent.template(p)):
        for m in re.finditer(r"₹([\d,]+)", text):
            assert int(m.group(1).replace(",", "")) in allowed
    assert not budget_agent.amounts_ok("about 4 lakh over", allowed)


# ---------- API ----------

def test_budget_api(seeded):
    from api.main import app

    client = TestClient(app)
    assert client.get(f"/weddings/{seeded[1]}/budget").json()["headroom"] == 80_000
    p = client.post(f"/weddings/{seeded[1]}/budget/savings", json={"target": 28_000}).json()
    assert client.post(f"/budget/proposals/{p['id']}/approve").status_code == 200
    assert client.get(f"/weddings/{seeded[1]}/budget").json()["headroom"] == 80_000 + 35_000
    assert client.post(f"/budget/proposals/{p['id']}/approve").status_code == 409
    assert client.post(f"/weddings/{seeded[1]}/budget/savings", json={"target": 0}).status_code == 422
    insights = client.get("/budget/insights").json()
    assert insights["lessons_from"] == "history"
    assert any("32%" in line for line in insights["lessons"])
    assert {c["category"]: c["avg_overrun_pct"] for c in insights["categories"]}["decor"] == 18.0
