from db.service import get_wedding_for_chat, live_facts, record_fact, register_customer


def test_weddings_never_share_data(reddy, sharma):
    register_customer(reddy.invite_code, 111)
    register_customer(sharma.invite_code, 222)
    assert get_wedding_for_chat(111).id == reddy.id
    assert get_wedding_for_chat(222).id == sharma.id
    assert get_wedding_for_chat(999) is None
    assert register_customer("bad-code", 333) is None

    record_fact(reddy.id, "bride", "constraint", "Bride hates lilies", "chat")
    # same fact in another wedding is new there, not a duplicate
    assert record_fact(sharma.id, "bride", "constraint", "Bride hates lilies", "chat").status == "new"
    record_fact(sharma.id, "bride", "preference", "Marigold decor", "chat")

    assert {f["value"] for f in live_facts(reddy.id)} == {"Bride hates lilies"}
    assert all(f["wedding_id"] == sharma.id for f in live_facts(sharma.id))
