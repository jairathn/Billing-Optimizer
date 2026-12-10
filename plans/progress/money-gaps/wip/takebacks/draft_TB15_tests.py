

# ======================================================================== TB15: a second payer's share taken back rightly
def _answer(c, on: str, paid: float, adj: list, *, status: str = "1", charge: float = 150, who: dict | None = None) -> str:
    """One answer of ZZ00T0101C001's 99213 (Testcare's unless `who`); returns its line key."""
    return remit(c, on, "ZZ00T0101C001", [("99213", charge, paid, adj, SVC_DAY)], status=status, **(who or {}))[0]


def _second_share(c, first: str) -> None:
    """Testcare (usual $90 for 99213) answered ZZ00T0101C001's 99213 ($150 charged) first, on Mar 5; OTHERPLAN paid $40 as
    the second payer (claim status 2; $80 after a first payment) on Mar 20 and took it back on May 1. `first` says
    Testcare's answers (and OTHERPLAN's before its payment)."""
    usual(c)
    co50, undo = [("CO", "50", 150)], [("CO", "50", -150)]
    if first in ("co50", "co50_undone", "co50_denied_again", "co50_then_deductible", "co50_taken_as_first", "share_forwarded"):
        _answer(c, "2026-03-05", 0, co50)
    elif first == "co50_claim_level":
        # the reason written at the claim's level only, none on the line
        lk = _answer(c, "2026-03-05", 0, [])
        tk, ck = c.execute("SELECT transaction_key, claim_key FROM lines WHERE line_key = ?", (lk,)).fetchone()
        c.execute("""INSERT INTO adjustments (transaction_key, claim_key, line_key, level, group_code, reason_code, amount_cents)
                     VALUES (?,?,NULL,'claim','CO','50',15000)""", (tk, ck))
        c.commit()
    elif first == "co50_whole_claim":
        _answer(c, "2026-03-05", 0, co50, status="4")
    elif first == "paid_no_share":
        _answer(c, "2026-03-05", 10, [("CO", "45", 140)])
    elif first == "deductible":
        _answer(c, "2026-03-05", 0, [("CO", "45", 60), ("PR", "1", 90)])
    elif first == "co50_after":
        _answer(c, "2026-05-10", 0, co50)
    elif first == "paid_then_denied":
        # paid, denied on a new answer, then the payment reversed: the reversal undoes the payment, the denial stands
        _answer(c, "2026-03-05", 90, [("CO", "45", 60)])
        _answer(c, "2026-03-25", 0, co50)
        _answer(c, "2026-04-01", -90, [("CO", "45", -60)], status="22", charge=-150)
    elif first == "second_answered_first":
        # OTHERPLAN answered $0 before Testcare's answer was on file, and reversed that answer: its reversal undoes its
        # own answer, never Testcare's
        _answer(c, "2026-03-03", 0, [("OA", "23", 150)], status="2", who=OTHER)
        _answer(c, "2026-03-05", 0, co50)
        _answer(c, "2026-03-15", 0, [("OA", "23", -150)], status="22", charge=-150, who=OTHER)
    if first in ("co50_undone", "co50_denied_again", "co50_then_deductible"):
        _answer(c, "2026-04-01", 0, undo, status="22", charge=-150)          # Testcare reversed its denial
    if first == "co50_denied_again":
        _answer(c, "2026-04-01", 0, co50)
    elif first == "co50_then_deductible":
        _answer(c, "2026-04-01", 0, [("CO", "45", 60), ("PR", "1", 90)])
    status = {"co50_taken_as_first": "1", "share_forwarded": "20"}.get(first, "2")
    share = 80 if first == "paid_no_share" else 40
    _answer(c, "2026-03-20", share, [("CO", "45", 150 - share)], status=status, who=OTHER)
    _answer(c, TAKEN_ON, -share, [("CO", "45", share - 150)], status="22", charge=-150, who=OTHER)


@pytest.mark.parametrize("first,want", [
    ("co50", [("denial_in_window", 9000)]),             # the first payer's denial is the money: its own line, at its usual
    ("co50_claim_level", [("denial_in_window", 9000)]),  # the same written at the claim's level (the line has no reason)
    ("co50_denied_again", [("denial_in_window", 9000)]),  # reversed and denied again: the new denial stands
    ("paid_then_denied", [("denial_in_window", 9000)]),  # its payment reversed, its denial stands: the first payer's money
    ("second_answered_first", [("denial_in_window", 9000)]),  # OTHERPLAN's reversal of its own $0 answer leaves Testcare's
    ("paid_no_share", [("taken_back_in_window", 7000)]),  # the first payer paid $10: a payment, no denial (its $80 less $10)
    ("deductible", [("taken_back_in_window", 4000)]),   # $90 on the patient's deductible: the second payer's share stands
    ("co50_undone", [("taken_back_in_window", 4000)]),  # the denial reversed with no answer since: no standing answer
    ("co50_then_deductible", [("taken_back_in_window", 4000)]),  # reversed and answered onto the deductible since
    ("co50_after", [("taken_back_in_window", 4000)]),   # the denial came after the takeback: not the answer it relied on
    ("none", [("taken_back_in_window", 4000)]),         # no first payer's answer on file
    ("co50_taken_as_first", [("taken_back_in_window", 4000)]),  # OTHERPLAN paid as the first payer: its takeback is money
    ("share_forwarded", [("taken_back_in_window", 4000)]),  # claim status 20: not read as a second payer's (as detection)
    ("co50_whole_claim", [("taken_back_in_window", 4000)]),  # the claim denied as a whole (4): no answer detection reads
])
def test_a_second_payers_share_taken_back_after_the_first_payers_denial_is_the_denials_money(kind, first, want):
    """TB15. A second payer (claim status 2 or 3) that took its share back after the first payer's newest standing answer
    (claim status 1 or 19, no reversal of its own payer group undid it) on or before the takeback paid nothing and put
    nothing on the patient (a CO, OA or PI denial, on the line or, for a line with no reason of its own, at the claim's
    level) owed no share: its takeback is right, never a line. The money is the first payer's denial, which the denial
    rule counts (the takeback's line no longer hides it on the service). A first payer that paid, put a share on the
    patient, answered only after the takeback, or whose denial a reversal undid, or a payer that took back a share it
    paid as the first payer or forwarded on (status 20), leaves the takeback standing, as detection's
    once.second_share_correct does."""
    c = kind.conn
    _second_share(c, first)
    kind.reopen()
    audit(kind.conn, ON)
    got = [(x["category"], x["cents"]) for x in gaps(kind.conn) if x["key"].startswith("ZZ00T0101")]
    assert got == want


@pytest.mark.parametrize("first_on,want", [("2025-12-31", [("denial_in_window", 9000)]),
                                           ("2026-01-06", [("taken_back_in_window", 4000)])])
def test_a_second_share_taken_back_across_a_year_end(kind, first_on, want):
    """TB15 across a year end: Testcare denied the Dec 29 service CO-50 on Dec 31 (or on Jan 6, after the takeback);
    OTHERPLAN paid $40 as the second payer on Jan 2 and took it back on Jan 5."""
    c = kind.conn
    usual(c)
    remit(c, first_on, "ZZ00T0102C001", [("99213", 150, 0, [("CO", "50", 150)], "2025-12-29")])
    remit(c, "2026-01-02", "ZZ00T0102C001", [("99213", 150, 40, [("CO", "45", 110)], "2025-12-29")], status="2", **OTHER)
    remit(c, "2026-01-05", "ZZ00T0102C001", [("99213", -150, -40, [("CO", "45", -110)], "2025-12-29")], status="22", **OTHER)
    kind.reopen()
    audit(kind.conn, "2026-03-01")
    assert [(x["category"], x["cents"]) for x in gaps(kind.conn) if x["key"].startswith("ZZ00T0102")] == want


def test_the_first_payers_listed_denial_holds_the_service_once_the_second_share_is_set_aside(kind):
    c = kind.conn
    _second_share(c, "co50")
    add_item(c, "F-first-denial", signal="DENIED_MEDICAL_NECESSITY", patient_control_number="ZZ00T0101C001", service_date=SVC_DAY,
             procedure_code="99213", payment_date="2026-03-05", carc="50")
    kind.reopen()
    a = audit(kind.conn, ON)
    assert [x for x in gaps(kind.conn) if x["key"].startswith("ZZ00T0101")] == []
    assert [(x["category"], x["cents"], x["finding_id"]) for x in gaps(kind.conn, lst="listed") if x["key"].startswith("ZZ00T0101")] == [
        ("denial_in_window", 9000, "F-first-denial")]
    assert a["rows"]["takebacks"]["listed_n"] == a["rows"]["takebacks"]["gap_n"] == 0
