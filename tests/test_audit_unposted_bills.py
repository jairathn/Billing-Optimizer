"""
Money to post is read bill by bill (the weekly self-audit, selfcheck._by_whole_check): a check gives a line no more than EMA
lacks of the check on that very bill, once for all of the bill's lines, and explains no more than that bill's own claims do.
Beside tests/test_audit_unposted_more.py (the same worlds and helpers), the cases where two lines of a bill, two payments of a
check, or a payment's fee and another's shortfall meet. Every case runs on each store. Invented data only.
"""
from __future__ import annotations

import pytest

from tests.test_audit_unposted_more import D, F, G, OTHER, OTHER_EMA, gap, listed_and_proven, moved, one_run, world  # noqa: F401


FIRST_CHECK = {44: "880000101", 45: "880000102", 46: "880000103"}        # the first payer's check for each claim


def paid_first(s, rows, pcns, n: int, *codes: tuple, moved_off: int = 0, to: int | None = None) -> None:
    """Claim `n`'s lines [(code, charge, paid, the patient's share)] as its first payer paid them, on its FIRST_CHECK. EMA posted
    the check in full, `moved_off` dollars of the first line's money on claim `to`, which the check paid $80 too."""
    check = FIRST_CHECK[n]
    claims = [{"pcn": F.claim_id(n), "lines": [G.ln(code, charge, paid, [("CO", "45", charge - paid - share), ("PR", "2", share)])
                                               for code, charge, paid, share in codes]}]
    if to:
        claims.append({"pcn": F.claim_id(to), "lines": [G.ln("99213", 150, 80, [("CO", "45", 70)])]})
        rows += [G.charge(F.link_no(to)), G.pay(F.link_no(to), check, 80 + moved_off, posted=D(2026, 3, 21))]
        pcns.append(to)
    G.remit(s, trace=check, paid_on="2026-03-18", claims=claims)
    for i, (code, charge, paid, _share) in enumerate(codes):
        rows += [G.charge(F.link_no(n), cpt=code, amount=charge, secondary=OTHER_EMA),
                 G.pay(F.link_no(n), check, paid - (0 if i else moved_off), cpt=code, posted=D(2026, 3, 21), secondary=OTHER_EMA)]
    pcns.append(n)


def second_of(n: int, *codes: tuple) -> dict:
    """Claim `n` as its second payer answered it: [(code, charge, paid)]."""
    return {"pcn": F.claim_id(n), "status": "2",
            "lines": [G.ln(code, charge, paid, [("OA", "23", charge - paid)]) for code, charge, paid in codes]}


def test_two_lines_of_one_bill_share_what_ema_lacks_of_a_check_there(world, monkeypatch):
    """The second payer's check paid claim 45 $30 on each of two lines, and claim 46 $15. EMA posted $15 of it on each line of
    claim 45 and nothing on claim 46: of claim 45 it lacks $30, whichever line asks first. The first payer's check, posted in
    full, has $30 of claim 45's money on claim 47: a posting to move. The $30 is never given out twice, once to each line, which
    left claim 46's $15 off the lists."""
    def build(s, rows, pcns):
        paid_first(s, rows, pcns, 45, ("99213", 150, 100, 30), ("99212", 90, 50, 30), moved_off=30, to=47)
        paid_first(s, rows, pcns, 46, ("99213", 150, 100, 15))
        tk = G.remit(s, trace="880000201", paid_on="2026-03-25", payer=OTHER, claims=[
            second_of(45, ("99213", 150, 30), ("99212", 90, 30)), second_of(46, ("99213", 150, 15))])
        rows += [G.pay(F.link_no(45), "880000201", 15, cpt=code, posted=D(2026, 3, 28), payer=OTHER_EMA, secondary=OTHER_EMA)
                 for code in ("99213", "99212")]
        return {"second": tk}
    o = one_run(world, monkeypatch, build)
    assert moved(o) == (2, 3000), (o["elsewhere"], o["row"])
    listed_and_proven(world, monkeypatch, o, o["tks"]["second"], gap(45, 3000, "posted_short"), gap(46, 1500, "posted_short"))


def test_one_payments_fee_is_never_another_payments_shortfall(world, monkeypatch):
    """One check number on two 835s paid the same day. The first's vendor kept a $40 fee, and EMA posted claim 47 $40 short; the
    second, with no fee, is $30 short on claim 48. The $30 is money to post, on claim 48. The $40 never arrived: counted apart,
    never a gap on claim 47."""
    def build(s, rows, pcns):
        a = G.remit(s, trace="880000202", paid_on="2026-03-20", plb=[("CS", "PROCESSING FEE", 40)],
                    claims=[{"pcn": F.claim_id(47), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]}])
        b = G.remit(s, trace="880000202", paid_on="2026-03-20",
                    claims=[{"pcn": F.claim_id(48), "lines": [G.ln("99213", 150, 80, [("CO", "45", 70)])]}])
        rows += [G.charge(F.link_no(47)), G.charge(F.link_no(48)), G.pay(F.link_no(47), "880000202", 60, posted=D(2026, 3, 24)),
                 G.pay(F.link_no(48), "880000202", 50, posted=D(2026, 3, 24))]
        pcns += [47, 48]
        return {"a": a, "b": b}
    o = one_run(world, monkeypatch, build)
    assert (moved(o)[1] or 0) + (o["row"].get("explained_cents") or 0) == 4000, (o["elsewhere"], o["row"])
    listed_and_proven(world, monkeypatch, o, o["tks"]["b"], gap(48, 3000))


@pytest.mark.parametrize("who,left", [(OTHER_EMA, 0), (F.PAYERS["medicare"], 3000)], ids=["that_payer", "another_payer"])
def test_a_posting_elsewhere_counts_only_by_the_payer_ema_names_under_the_number(world, monkeypatch, who, left):
    """EMA holds the second payer's check as a $0 row, and $30 on the same claim under a number no 835 carries. By the payer of the
    $0 row it is that payment: nothing to post. By another payer it is other money, and the second payer's $30 is still to post."""
    def build(s, rows, pcns):
        paid_first(s, rows, pcns, 44, ("99213", 150, 100, 30), moved_off=30, to=47)
        tk = G.remit(s, trace="880000244", paid_on="2026-03-25", payer=OTHER, claims=[second_of(44, ("99213", 150, 30))])
        rows += [G.pay(F.link_no(44), "880000244", 0, posted=D(2026, 3, 26), payer=OTHER_EMA, secondary=OTHER_EMA),
                 G.pay(F.link_no(44), "PAPER0244", 30, posted=D(2026, 3, 27), payer=who, secondary=OTHER_EMA)]
        return {"second": tk}
    o = one_run(world, monkeypatch, build)
    assert moved(o) == (1, 3000), (o["elsewhere"], o["row"])      # (the first payer's money EMA put on claim 47)
    if left:
        listed_and_proven(world, monkeypatch, o, o["tks"]["second"], gap(44, left, "posted_short"))
    else:
        assert o["items"] == [] and o["gaps"] == [] and o["lines"] == [], (o["items"], o["lines"])


def test_a_claim_its_payer_answered_again_lacks_what_the_last_word_left(world, monkeypatch):
    """The payer paid claim 50 $100, took that back a week later and paid $130 in the same remittance. EMA posted $60 of the first
    check and the second one in full: of the $130 it holds $90, and $40 of the first check is money to post on that claim."""
    def build(s, rows, pcns):
        one = G.remit(s, trace="880000031", paid_on="2026-03-18",
                      claims=[{"pcn": F.claim_id(50), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]}])
        G.remit(s, trace="880000032", paid_on="2026-03-25", claims=[
            {"pcn": F.claim_id(50), "status": "22", "lines": [G.ln("99213", -150, -100, [("CO", "45", -50)])]},
            {"pcn": F.claim_id(50), "lines": [G.ln("99213", 150, 130, [("CO", "45", 20)])]}])
        rows += [G.charge(F.link_no(50)), G.pay(F.link_no(50), "880000031", 60, posted=D(2026, 3, 21)),
                 G.pay(F.link_no(50), "880000032", -100, posted=D(2026, 3, 27)), G.pay(F.link_no(50), "880000032", 130, posted=D(2026, 3, 28))]
        pcns += [50]
        return {"one": one}
    o = one_run(world, monkeypatch, build)
    assert not moved(o)[0], o["elsewhere"]
    listed_and_proven(world, monkeypatch, o, o["tks"]["one"], gap(50, 4000, "posted_short"))
