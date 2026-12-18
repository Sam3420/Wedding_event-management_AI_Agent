from sqlmodel import select

from db import database
from db.models import Fact
from db.service import record_fact


def test_same_fact_is_stored_once(reddy):
    assert record_fact(reddy.id, "bride", "constraint", "Bride hates lilies", "chat 1").status == "new"
    assert record_fact(reddy.id, "bride", "constraint", "Bride hates lilies", "chat 2").status == "duplicate"
    # reworded only in case and punctuation
    assert record_fact(reddy.id, "Bride", "constraint", "bride HATES lilies!", "chat 3").status == "duplicate"

    with database.session() as s:
        assert len(s.exec(select(Fact)).all()) == 1
