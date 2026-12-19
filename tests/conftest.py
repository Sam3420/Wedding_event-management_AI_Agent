from datetime import date

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import create_engine

from conflicts import actions
from db import database
from db.models import Booking, Resource
from db.service import create_wedding


@pytest.fixture(autouse=True)
def db(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    monkeypatch.setattr(database, "engine", engine)
    database.init_db()
    with database.session() as s:
        s.add_all([Resource(type="venue", name="Banjara Hall", capacity=250),
                   Resource(type="venue", name="Banjara Grand Hall", capacity=400),
                   Resource(type="caterer", name="Annapurna Caterers")])
        s.commit()


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Tests never call Groq or Hindsight; a test that needs one fakes it."""
    from agent import (answers, budget_agent, classifier, drafts, extractor, fact_service, graph,
                       memory_service, reality_agent)

    def blocked(*a, **kw):
        raise RuntimeError("network disabled in tests")

    for mod in (answers, budget_agent, classifier, drafts, extractor, reality_agent):
        monkeypatch.setattr(mod, "Groq", blocked)
    monkeypatch.setattr(answers, "recall_for", blocked)
    monkeypatch.setattr(drafts, "recall_for", blocked)
    monkeypatch.setattr(drafts, "recall_lessons", blocked)
    monkeypatch.setattr(graph, "recall_lessons", blocked)
    monkeypatch.setattr(fact_service, "remember", blocked)
    monkeypatch.setattr(memory_service, "get_client", blocked)  # every Hindsight call, at the root


@pytest.fixture(autouse=True)
def sent(monkeypatch):
    """Telegram stand-in: records (chat_id, text) instead of sending."""
    out = []

    async def fake_send(chat_id, text):
        out.append((chat_id, text))

    monkeypatch.setattr(actions, "_send", fake_send)
    return out


@pytest.fixture
def reddy():
    w, _ = create_wedding("Reddy wedding", date(2027, 1, 15), guest_count=220)
    return w


@pytest.fixture
def sharma():
    w, _ = create_wedding("Sharma wedding", date(2027, 1, 20), guest_count=180)
    return w


def book(wedding_id, resource_id, day, slot, status="confirmed", quantity=None):
    with database.session() as s:
        s.add(Booking(wedding_id=wedding_id, resource_id=resource_id, date=day, slot=slot,
                      status=status, quantity=quantity))
        s.commit()
