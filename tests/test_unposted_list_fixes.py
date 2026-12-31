"""
The judge read of 11 Dec 2026 on Work now's "Post the payment" items (REMIT_NOT_POSTED, ema_checks.unposted_remits, C4):
items that needed no work, each turned into a rule here.

  1. A payer's bonus check. A fund pays its bonus on a remittance as 'claims' of their own whose only line is procedure
     code BONUS, paid as charged, under claim ids that are no EMA claim's. The practice never posts these to a claim in
     EMA, so EMA's silence says nothing of the money: C4 listed each such check "not posted in EMA". A claim of that shape
     is now never money to post: a payment of such claims alone is a bonus check, counted apart (meta ema:unposted
     bonus_n, bonus_cents; the weekly self-audit's never-posted row notes it apart too), and a payment that also pays real
     claims is judged on those claims, whose money stays money to post.
  2. A payment EMA posted under another number, with a $0 row under its own. A second payer's paper check (its 835 naming
     the payer as processing the claim first, as some supplements do) paid a line; EMA posted that payer's money under
     the number it uses for the payer's paper checks, and a $0 row under the 835's own number the same day. The $0 row
     made the 835 "matched", so the test for money posted under another number never ran, and the claim-by-claim reading
     kept only rows filed under the 835's own role, which this payer's row was not: "EMA posted $0.00, $48.27 short". A
     payment whose own number EMA carries only as $0 rows is now tested like one no EMA check carries, counting the
     postings of the payer EMA names on that $0 row, never another payer's.
  3. A takeback EMA posted twice where the payer gave one back. The payer paid a claim; later it reversed the claim and
     paid it again for less, and on that same remittance a PLB credit naming the claim gave the difference back, so no
     money moved (the refund the practice had sent, applied; or the takeback deferred, then recovered on a later
     remittance). EMA posted the refund (or the later recovery) and the reversal's takeback too, never the credit: it
     holds less than the payer's final word on the claim, and C4 read that as money to post (on the payment the payer
     reprocessed, and on a reversal's own payment). It is a posting to tidy in EMA with no cash in it. What the credit
     gave back is now no money to post when the credit names that claim alone, EMA took back more than the payer's own
     takebacks, and the credit's other side is on file (EMA's refund, posted after the payer's first answer and before
     the credit, or the payer's later recovery naming the claim); it is counted apart (meta ema:unposted credited_n,
     credited_cents) and in the item's evidence.
  4. An over-posting on another patient's claim. Another check of the same payer, within 60 days, that EMA had posted
     over on another patient's claim cut a payment EMA never posted to a few dollars, while that payment's own claim
     showed nothing posted. A payer's over-posted check now offsets only a payment it touches: a bill both pay, EMA's
     money under one's check on the other's bill, or EMA's excess under the over-posted check sitting on the other
     payment's claims or patient (the same patient's other visit included).
  5. A reversal of a payment no 835 carries. A supplement paid a second unit on paper (EMA posted it with no 835) and its
     835 later reversed that payment. C4 took the reversal from the supplement's earlier payment of the whole claim, read
     its final word as lower, and listed too little of what a person had backed out of that payment. When no answer of
     the payer on file paid what a reversal takes back, and EMA holds that other payment, the reversal and EMA's postings
     of that payment are now set aside on both sides (the item's evidence names them).
  6. A payment a person backed out of EMA. EMA posted a payment in full under its own check, and a person later reversed
     part of it under that same check, with no 835 behind the reversal and the claim still open. The item read "find
     which claims are missing and post them" (on a check of many claims, naming none). Every payment EMA posted short now
     names the claims EMA lacks, each with its own step; where a person's back-out is all of it, the item is a check first
     (post_backed_out): post it again if no refund went to the payer, or ask the payer to reprocess the claim if one did
     (a second payer, with the first payer's newest answer).
  7. A claim whose EMA charge was voided. A check of many claims was posted to the cent but for one claim, whose claim
     id no EMA report holds; EMA had charged that patient's service of the day and then voided the charge, so there was
     nothing to post to, yet the item said "find which claims are missing and post them". Such a claim is now named with
     its voided charge, and when it is all the item holds, the item is a decision (post_charge_voided): reinstate the
     charge and post every payment of the service (the other payers' payments of the claim are named too), or refund
     them. A charge still standing keeps the item a payment to post.

Every row is invented (tests/ema_fixtures.py and the builders of tests/test_guard_unposted_claims.py and
tests/test_audit_money_rules.py), the judge's items told in invented figures; both store kinds run the same detection.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import ema_checks as ec
from remitwatch.detect import _fid
from tests import ema_fixtures as F
from tests.test_guard_unposted_claims import (_env, charge, kind, later, ln, load, pairs, pay, remit, run,  # noqa: F401
                                              summary, unposted, world)

D = dt.date
P = F.PAYERS
FUND = "WELFARE TEST FUND"


def listed(store, tk):
    """The item of this payment people are shown as work (Work now, or Waiting past its day), as the lists read it."""
    return [f for f in unposted(store, tk) if f["status"] in ("open", "in_progress") and f["work_state"] in ("work_now", "waiting")]


def said(store, tk):
    return [(f["title"], f["shortfall_cents"], f["work_state"], f["state_rule"]) for f in unposted(store, tk)]


def bonus(pcn, dollars):
    """A payer's bonus paid as a claim of its own: one line, procedure code BONUS, paid as charged (filing indicator 15)."""
    return {"pcn": pcn, "cfi": "15", "lines": [ln("BONUS", dollars, dollars)]}


# ------------------------------------------------------------------------------------------------ 1. a payer's bonus check
def test_a_payers_bonus_check_is_never_a_payment_to_post(world, tmp_path):
    """The fund's paper check pays two 'claims' whose only line is procedure code BONUS ($12.34 and $876.50, each paid as
    charged), under claim ids that are words. No EMA check carries it and nothing in EMA names those ids: C4 listed it
    "Paid $888.84 ... not posted in EMA". It is the fund's bonus, paid outside any claim: no item, counted apart."""
    store, lg = world
    tk = remit(store, trace="BONUSCHK01", paid_on="2026-03-20", method="CHK", payer=FUND,
               claims=[bonus("QUALITYBONUS", 12.34), bonus("BONUSPAYMENT", 876.50)])
    load(store, lg, tmp_path, [charge(F.link_no(1)), later()], pairs(1))
    run(store)
    assert said(store, tk) == [], said(store, tk)
    s = summary(store)
    assert (s["bonus_n"], s["bonus_cents"]) == (1, 88884), s
    assert (s["n"], s["cents"], s["short_n"]) == (0, 0, 0), s
    assert not [r for r in s["rows"] if r[0] == "HK01"], s["rows"]


def test_a_bonus_check_an_earlier_release_listed_leaves_work_now_on_purpose(world, tmp_path, monkeypatch):
    """The item the rules before this one made for a bonus check leaves Work now with the rule that took it off (the
    decision log's 'Why did this change?'), never kept by the self-check as vanished."""
    store, lg = world
    tk = remit(store, trace="BONUSCHK02", paid_on="2026-03-20", method="CHK", payer=FUND,
               claims=[bonus("QUALITYBONUS", 41.10)])
    load(store, lg, tmp_path, [charge(F.link_no(1)), later()], pairs(1))
    with monkeypatch.context() as m:
        m.setattr(ec, "bonus_claim_sql", lambda c="c": "0")       # the rules before: no claim is a payer's bonus
        run(store)
    assert [(f["work_state"], f["shortfall_cents"]) for f in listed(store, tk)] == [("work_now", 4110)]
    det = run(store, today="2026-05-04")
    assert listed(store, tk) == [], said(store, tk)
    assert det.retired.get(_fid("REMIT_NOT_POSTED", tk)) == "unposted_bonus"
    assert summary(store)["bonus_n"] == 1


def test_a_bonus_beside_a_claim_paid_nothing_an_earlier_release_listed_leaves_work_now_on_purpose(world, tmp_path, monkeypatch):
    """The fund's remittance pays its $41.10 bonus beside a claim it paid $0 (a 99213 denied), and EMA holds nothing under
    it. The rules before the bonus rule listed it 'not posted in EMA' for $41.10. With the bonus left out, the claims'
    money is $0, within C4's rounding of what EMA holds: the item leaves Work now with the rule that took it off (the
    decision log's 'Why did this change?'), never kept by the self-check as vanished. A bonus taken back on a check EMA
    posted in full reaches the same rule."""
    store, lg = world
    tk = remit(store, trace="BONUSCHK03", paid_on="2026-03-20", method="CHK", payer=FUND,
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 0, [("CO", "97", 150)])]}, bonus("QUALITYBONUS", 41.10)])
    load(store, lg, tmp_path, [charge(F.link_no(1)), later()], pairs(1))
    with monkeypatch.context() as m:
        m.setattr(ec, "bonus_claim_sql", lambda c="c": "0")       # the rules before: no claim is a payer's bonus
        run(store)
    assert [(f["work_state"], f["shortfall_cents"]) for f in listed(store, tk)] == [("work_now", 4110)], said(store, tk)
    det = run(store, today="2026-05-04")
    assert listed(store, tk) == [], said(store, tk)
    assert det.retired.get(_fid("REMIT_NOT_POSTED", tk)) == "unposted_bonus", det.retired
    s = summary(store)
    assert (s["n"], s["bonus_n"], s["bonus_cents"]) == (0, 1, 4110), s


def test_a_payment_with_a_bonus_and_claim_money_ema_never_posted_is_listed_for_the_claims(world, tmp_path):
    """Control: the same remittance pays the fund's bonus ($50) and a real claim ($120); EMA posted neither. The claim's
    $120 is still a payment to post; the bonus is not part of it."""
    store, lg = world
    tk = remit(store, trace="MIXED00001", paid_on="2026-03-20", payer=FUND,
               claims=[bonus("QUALITYBONUS", 50), {"pcn": F.claim_id(1), "lines": [ln("99214", 220, 120, [("CO", "45", 100)])]}])
    rows = [charge(F.link_no(1), cpt="99214", amount=220, status="Payment Pending"), later()]
    load(store, lg, tmp_path, rows, pairs(1))
    run(store)
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_payment", 12000)], said(store, tk)
    s = summary(store)
    assert (s["n"], s["cents"]) == (1, 12000) and (s["bonus_n"], s["bonus_cents"]) == (1, 5000), s


def test_a_payment_with_a_bonus_whose_claims_ema_posted_is_not_posted_short(world, tmp_path):
    """Control: EMA posted the real claim's $120 under the remittance's own number and, as always, not the $50 bonus. The
    check is not "posted short" by the bonus."""
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20", payer=FUND,
               claims=[bonus("QUALITYBONUS", 50), {"pcn": F.claim_id(1), "lines": [ln("99214", 220, 120, [("CO", "45", 100)])]}])
    rows = [charge(F.link_no(1), cpt="99214", amount=220), pay(F.link_no(1), F.check_no(1), 120, cpt="99214"), later()]
    load(store, lg, tmp_path, rows, pairs(1))
    run(store)
    assert said(store, tk) == [], said(store, tk)
    s = summary(store)
    assert (s["short_n"], s["bonus_n"], s["bonus_cents"]) == (0, 1, 5000), s


def test_a_bonus_taken_back_never_offsets_the_payers_payment_ema_never_posted(world, tmp_path):
    """Control: the fund paid a real claim $75 that EMA never posted, and 16 days later took $75 of an earlier bonus back
    on a remittance of its own (a bonus 'claim' paid -$75). Read as claim money, that takeback was an over-posting that
    offset the real payment, which then left the list unseen. A bonus is never offset against claim money: the $75
    payment stays to post."""
    store, lg = world
    tk = remit(store, trace="REALPAY001", paid_on="2026-03-20", payer=FUND,
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 75, [("CO", "45", 75)])]}])
    remit(store, trace="BONUSREV01", paid_on="2026-04-05", payer=FUND, claims=[bonus("QUALITYBONUS", -75)])
    load(store, lg, tmp_path, [charge(F.link_no(1), status="Payment Pending"), later()], pairs(1))
    run(store)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk)] == [("post_payment", 7500)], said(store, tk)
    s = summary(store)
    # nor is a bonus taken back ever counted as a bonus, nor its check as an over-posting (the release review of 14 Dec
    # 2026 reads EMA's money under a bonus check's number only beside a bonus paid)
    assert (s["offset_n"], s["over_n"], s["bonus_n"], s["bonus_cents"]) == (0, 0, 0, 0), s


def test_a_bonus_taken_back_under_the_claims_own_id_never_offsets_its_payment(world, tmp_path):
    """The same, but the fund's bonus 'claim' taken back carries the real claim's own id: the two remittances share a bill,
    so an over-posting of one would be set against the other. A bonus check is never an over-posting: the $75 stays to
    post (only the bonus rule keeps it here)."""
    store, lg = world
    tk = remit(store, trace="REALPAY004", paid_on="2026-03-20", payer=FUND,
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 75, [("CO", "45", 75)])]}])
    remit(store, trace="BONUSREV04", paid_on="2026-04-05", payer=FUND, claims=[bonus(F.claim_id(1), -75)])
    load(store, lg, tmp_path, [charge(F.link_no(1), status="Payment Pending"), later()], pairs(1))
    run(store)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk)] == [("post_payment", 7500)], said(store, tk)
    assert summary(store)["offset_n"] == 0


def test_a_bonus_beside_claims_ema_posted_in_full_never_makes_the_check_short(world, tmp_path):
    """The fund's check pays claim 1 $140, claim 2 $65 and its $35 bonus. EMA posted all the claims' $205 under the check,
    split wrong ($115 on claim 1, $90 on claim 2): with no bonus the check holds what its claims paid, and nothing is
    listed. The bonus counted in the check's sum made it $35 short, so the claims were read one by one and claim 1 was
    listed '$25.00 short'. EMA does not post a bonus to a claim: the check is judged on its claims' money, and the bonus
    is counted apart in full."""
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20", payer=FUND,
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99214", 220, 140, [("CO", "45", 80)])]},
                       {"pcn": F.claim_id(2), "lines": [ln("99213", 150, 65, [("CO", "45", 85)])]}, bonus("QUALITYBONUS", 35)])
    rows = [charge(F.link_no(1), cpt="99214", amount=220), charge(F.link_no(2)),
            pay(F.link_no(1), F.check_no(1), 115, cpt="99214"), pay(F.link_no(2), F.check_no(1), 90), later()]
    load(store, lg, tmp_path, rows, pairs(1, 2))
    run(store)
    assert said(store, tk) == [], said(store, tk)
    s = summary(store)
    assert (s["short_n"], s["accounted_n"], s["bonus_n"], s["bonus_cents"]) == (0, 0, 1, 3500), s


def test_a_bonus_ema_posted_beside_the_claims_is_no_over_posting(world, tmp_path):
    """Control: EMA posted the claim's $120 and the fund's $50 bonus too, all under the check on the claim's line. The
    check holds what the remittance paid: nothing is listed, and the bonus left out of the claims' money never makes the
    check read as over-posted (an over-posting would be set against the payer's other payments)."""
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20", payer=FUND,
               claims=[bonus("QUALITYBONUS", 50), {"pcn": F.claim_id(1), "lines": [ln("99214", 220, 120, [("CO", "45", 100)])]}])
    rows = [charge(F.link_no(1), cpt="99214", amount=220), pay(F.link_no(1), F.check_no(1), 170, cpt="99214"), later()]
    load(store, lg, tmp_path, rows, pairs(1))
    run(store)
    assert said(store, tk) == [], said(store, tk)
    s = summary(store)
    assert (s["short_n"], s["over_n"], s["bonus_n"]) == (0, 0, 0), s


def _under_the_bonus_check(store, lg, tmp_path, under_b):
    """The release review of 14 Dec 2026. The fund's payment A pays claim 1 $100 by ACH on 2026-03-20; its paper check B
    of 2026-03-23 pays only its $41.10 bonus. No EMA check carries A's number; EMA holds `under_b` dollars on claim 1
    under B's number. Returns A's and B's keys."""
    tk_a = remit(store, trace=F.check_no(2), paid_on="2026-03-20", payer=FUND,
                 claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 100, [("CO", "45", 50)])]}])
    tk_b = remit(store, trace=F.check_no(9), paid_on="2026-03-23", method="CHK", payer=FUND, claims=[bonus("QUALITYBONUS", 41.10)])
    rows = [charge(F.link_no(1), status="Payment Pending"), later()]
    if under_b:
        rows.append(pay(F.link_no(1), F.check_no(9), under_b))
    load(store, lg, tmp_path, rows, pairs(1))
    run(store)
    return tk_a, tk_b


@pytest.mark.parametrize("under_b, want", [(100, []), (60, [("post_payment", 4000)])], ids=["all", "part"])
def test_another_payments_money_ema_filed_under_a_bonus_checks_number_offsets_it(world, tmp_path, under_b, want):
    """The poster filed A's money on claim 1 under the number of the fund's bonus check. EMA does not post a bonus to a
    claim, and the check pays no claim of its own, so all EMA holds under its number is another payment's money: it is
    the payer's over-posting, set against A as any check of the payer is. The bonus check left the run before that, so A
    was listed 'not posted in EMA' for all $100, and no figure of the summary held what EMA filed under B's number. A is
    now listed only for what EMA does not hold of it, and the bonus is counted apart in full."""
    store, lg = world
    tk_a, tk_b = _under_the_bonus_check(store, lg, tmp_path, under_b)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk_a)] == want, said(store, tk_a)
    assert said(store, tk_b) == [], said(store, tk_b)
    s = summary(store)
    assert (s["bonus_n"], s["bonus_cents"]) == (1, 4110), s
    assert (s["over_n"], s["over_cents"], s["offset_n"], s["offset_cents"]) == (1, under_b * 100, 1, under_b * 100), s


@pytest.mark.parametrize("under_b", [0, 41.10], ids=["nothing", "the_bonus"])
def test_a_bonus_check_holding_nothing_or_its_bonus_never_offsets_another_payment(world, tmp_path, under_b):
    """Controls: EMA holds nothing under B's number, or just the bonus. Neither is another payment's money: A stays to
    post in full, B is never listed and never an over-posting."""
    store, lg = world
    tk_a, tk_b = _under_the_bonus_check(store, lg, tmp_path, under_b)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk_a)] == [("post_payment", 10000)], said(store, tk_a)
    assert said(store, tk_b) == [], said(store, tk_b)
    s = summary(store)
    assert (s["over_n"], s["offset_n"]) == (0, 0), s


@pytest.mark.parametrize("posted", [(132, 58), (119, 71)], ids=["in_full", "split_wrong"])
def test_a_bonus_check_whose_claims_ema_posted_leaves_work_now_on_purpose(world, tmp_path, monkeypatch, posted):
    """The review of 11 Dec 2026: the fund's check pays claim 1 $132, claim 2 $58 and its $27 bonus, and EMA posted the
    claims' $190 under it (exactly, or split wrong between the two). The rules before the bonus rule listed it '$27.00
    short'. The bonus rule brings the check within C4's rounding once the bonus is left out, so the check left the run
    before K8 with no route: the self-check kept the old item on Work now as vanished, 'until a person checks it'. It now
    leaves on purpose, with the rule that took it off (the decision log's 'Why did this change?')."""
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20", payer=FUND,
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99214", 220, 132, [("CO", "45", 88)])]},
                       {"pcn": F.claim_id(2), "lines": [ln("99213", 150, 58, [("CO", "45", 92)])]}, bonus("QUALITYBONUS", 27)])
    rows = [charge(F.link_no(1), cpt="99214", amount=220), charge(F.link_no(2)),
            pay(F.link_no(1), F.check_no(1), posted[0], cpt="99214"), pay(F.link_no(2), F.check_no(1), posted[1]), later()]
    load(store, lg, tmp_path, rows, pairs(1, 2))
    with monkeypatch.context() as m:
        m.setattr(ec, "bonus_claim_sql", lambda c="c": "0")       # the rules before: no claim is a payer's bonus
        run(store)
    assert [(f["work_state"], f["shortfall_cents"]) for f in listed(store, tk)] == [("work_now", 2700)], said(store, tk)
    det = run(store, today="2026-05-04")
    assert listed(store, tk) == [], said(store, tk)
    assert det.retired.get(_fid("REMIT_NOT_POSTED", tk)) == "unposted_bonus", det.retired
    s = summary(store)
    assert (s["short_n"], s["bonus_n"], s["bonus_cents"]) == (0, 1, 2700), s


def _bonus_held(store, *, claim2=47, on_claim1=182, on_claim2=19):
    """The fund's check pays claim 1 $118, claim 2 `claim2` dollars and its $64 bonus. EMA posted `on_claim1` dollars on claim
    1 (its $118 and, at 182, the bonus too) and `on_claim2` dollars on claim 2, all under the check."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20", payer=FUND,
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99214", 220, 118, [("CO", "45", 102)])]},
                       {"pcn": F.claim_id(2), "lines": [ln("99213", 150, claim2, [("CO", "45", 150 - claim2)])]},
                       bonus("QUALITYBONUS", 64)])
    rows = [charge(F.link_no(1), cpt="99214", amount=220), charge(F.link_no(2), status="Payment Pending"),
            pay(F.link_no(1), F.check_no(1), on_claim1, cpt="99214"), pay(F.link_no(2), F.check_no(1), on_claim2), later()]
    return tk, rows, pairs(1, 2)


def test_a_bonus_ema_holds_never_hides_what_a_claim_lacks(world, tmp_path):
    """The review of 11 Dec 2026: EMA posted claim 1's $118 and the fund's $64 bonus on claim 1, and $19 of claim 2's $47:
    EMA lacks $28. With the bonus left out, the check's claims ($165) read $36 over-posted (EMA holds $201), so nothing
    was listed and the check counted as an over-posting of the payer. EMA holds more under the check than its claims
    paid: the bonus is in it, so the check is judged whole ($229 paid), and claim 2's $28 is a payment to post."""
    store, lg = world
    tk, rows, ar = _bonus_held(store)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_payment", 2800)], said(store, tk)
    assert "Paid $229.00" in got[0]["title"] and "EMA posted $201.00" in got[0]["title"], got[0]["title"]
    ev = json.loads(got[0]["evidence"])
    assert [(m["claim"], m["cents"]) for m in ev["missing_claims"]] == [(F.claim_id(2), 2800)], ev["missing_claims"]
    assert (ev["claim_paid_cents"], ev["bonus_held_cents"], "bonus_cents" in ev) == (22900, 6400, False), ev
    s = summary(store)
    assert (s["short_n"], s["short_cents"], s["over_n"], s["bonus_n"]) == (1, 2800, 0, 0), s
    d = _drawer(store, got[0], "2026-05-03")
    assert d["expected"] == 2800 and "$28.00" in d["text"], d["text"]


def test_a_bonus_ema_holds_on_a_claim_never_shrinks_what_another_claim_lacks(world, tmp_path):
    """The same, but claim 2 paid $97, of which EMA holds $19: EMA lacks $78. With the bonus left out the check read $14
    short, below the $25 a check EMA posted must lack to be listed, so nothing was. Claim 1 holds $64 more than it paid
    under the check: the fund's bonus, so the check is judged whole and $78 is listed. The step names the bonus EMA holds
    on claim 1 and says what to check: if that money is instead a claim's, move it, and post only what is still missing."""
    store, lg = world
    tk, rows, ar = _bonus_held(store, claim2=97)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_payment", 7800)], said(store, tk)
    ev = json.loads(got[0]["evidence"])
    assert (ev["claim_paid_cents"], ev["bonus_held_cents"]) == (27900, 6400), ev
    assert [(m["claim"], m["cents"]) for m in ev["bonus_on"]] == [(F.claim_id(1), 6400)], ev.get("bonus_on")
    assert not ev.get("over_claims"), ev.get("over_claims")
    d = _drawer(store, got[0], "2026-05-03")
    assert d["expected"] == 7800, d
    for words in ("$78.00", F.claim_id(2), "bonus of $64.00", F.claim_id(1), "move it"):
        assert words in d["text"], (words, d["text"])
    for words in ("$64.00", F.claim_id(1)):
        assert words in d["sentence"], (words, d["sentence"])
    s = summary(store)
    assert (s["short_cents"], s["bonus_n"]) == (7800, 0), s


def test_a_bonus_and_a_misplaced_posting_on_one_claim_leave_the_rest_to_post(world, tmp_path):
    """EMA posted $192 on claim 1 (its $118, the fund's $64 bonus and $10 of claim 2's money) and $49 of claim 2's $97. No
    claim is over by the bonus alone, but EMA holds more under the check than its claims paid ($241 against $215): the
    bonus is in it, and the check is judged whole ($279 paid), $38 short. With the bonus left out the check read as a $26
    over-posting of the payer, and nothing was listed. The step names the $10 of claim 2's money on claim 1, to move, the
    bonus EMA holds there, and the $38 left to post."""
    store, lg = world
    tk, rows, ar = _bonus_held(store, claim2=97, on_claim1=192, on_claim2=49)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_payment", 3800)], said(store, tk)
    ev = json.loads(got[0]["evidence"])
    assert [(m["claim"], m["cents"]) for m in ev["missing_claims"]] == [(F.claim_id(2), 4800)], ev["missing_claims"]
    assert [(m["claim"], m["cents"]) for m in ev["over_claims"]] == [(F.claim_id(1), 1000)], ev["over_claims"]
    assert [(m["claim"], m["cents"]) for m in ev["bonus_on"]] == [(F.claim_id(1), 6400)], ev["bonus_on"]
    d = _drawer(store, got[0], "2026-05-03")
    assert d["expected"] == 3800, d
    for words in ("$48.00", "$10.00", "move it to the claim above", "Only $38.00 is left to post", "bonus of $64.00"):
        assert words in d["text"], (words, d["text"])
    assert summary(store)["over_n"] == 0


def test_a_bonus_ema_never_posted_beside_a_claim_ema_lacks_is_left_out(world, tmp_path):
    """Control: EMA posted claim 1's $118 alone (no bonus) and $19 of claim 2's $97. No claim holds the bonus: the check is
    judged on its claims' money, and claim 2's $78 is listed, the bonus counted apart."""
    store, lg = world
    tk, rows, ar = _bonus_held(store, claim2=97, on_claim1=118)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_payment", 7800)], said(store, tk)
    ev = json.loads(got[0]["evidence"])
    assert (ev["claim_paid_cents"], ev["bonus_cents"], "bonus_held_cents" in ev) == (21500, 6400, False), ev
    s = summary(store)
    assert (s["short_cents"], s["bonus_n"], s["bonus_cents"]) == (7800, 1, 6400), s


def _another_payments_money(store, *, with_bonus, b_under_1=120, a_own=100, b_under_2=30, misplaced=0):
    """The fund's check 1 (payment B) pays claim 1 $220, and EMA posted `b_under_1` dollars of it under check 1. Its check 2,
    13 days later (payment A), pays claim 2 $100, claim 3 $97 when `misplaced` (some of whose money EMA posted on claim 2),
    and, `with_bonus`, the fund's $64 bonus, which EMA never posts. Under check 2 EMA posted `a_own` dollars on claim 2
    (and `misplaced` more of claim 3's), claim 3's $97 less the money on claim 2, and `b_under_2` dollars of claim 1's
    money: payment B's, filed under check 2's number."""
    tk_b = remit(store, trace=F.check_no(1), paid_on="2026-03-20", payer=FUND,
                 claims=[{"pcn": F.claim_id(1), "lines": [ln("99214", 300, 220, [("CO", "45", 80)])]}])
    claims_a = [{"pcn": F.claim_id(2), "lines": [ln("99213", 150, 100, [("CO", "45", 50)])]}]
    if misplaced:
        claims_a.append({"pcn": F.claim_id(3), "lines": [ln("99212", 120, 97, [("CO", "45", 23)])]})
    if with_bonus:
        claims_a.append(bonus("QUALITYBONUS", 64))
    tk_a = remit(store, trace=F.check_no(2), paid_on="2026-04-02", payer=FUND, claims=claims_a)
    rows = [charge(F.link_no(1), cpt="99214", amount=300, status="Payment Pending"), charge(F.link_no(2), status="Payment Pending"),
            pay(F.link_no(1), F.check_no(1), b_under_1, cpt="99214", posted=D(2026, 3, 23)),
            pay(F.link_no(2), F.check_no(2), a_own + misplaced, posted=D(2026, 4, 4)),
            pay(F.link_no(1), F.check_no(2), b_under_2, cpt="99214", posted=D(2026, 4, 4)), later()]
    if misplaced:
        rows += [charge(F.link_no(3), cpt="99212", amount=120, status="Payment Pending"),
                 pay(F.link_no(3), F.check_no(2), 97 - misplaced, cpt="99212", posted=D(2026, 4, 4))]
    return tk_b, tk_a, rows, pairs(1, 2, 3) if misplaced else pairs(1, 2)


def _bonus_cents_said(store):
    """The bonus each item's evidence says EMA holds under its check."""
    return [json.loads(f["evidence"]).get("bonus_held_cents") for f in unposted(store)]


@pytest.mark.parametrize("with_bonus", [False, True], ids=["no_bonus", "bonus_beside"])
@pytest.mark.parametrize("posted", [(120, 30), (190, 30), (150, 70)], ids=["b_short_70", "b_all_posted", "more_than_the_bonus"])
def test_another_payments_money_ema_filed_under_a_mixed_check_is_never_its_bonus(world, tmp_path, with_bonus, posted):
    """The review of 11 Dec 2026: check 2 pays claim 2 $100 beside the fund's $64 bonus, which EMA never posts, and EMA
    holds more under it than its claim paid: claim 2's $100 and some of claim 1's money, which check 1 paid. Counted as
    the bonus EMA holds, that money stayed in check 2's sum, so check 2 no longer offset check 1: check 1 was listed for
    money EMA holds (all $100 it lacks under its own number when $70 is left to post, $30 when none is, and $64 when EMA
    holds $70 of it under check 2). Money EMA holds under the check on another claim is never the bonus: the bonus is left
    out, and the result is the same as with no bonus at all."""
    store, lg = world
    b_under_1, b_under_2 = posted
    tk_b, tk_a, rows, ar = _another_payments_money(store, with_bonus=with_bonus, b_under_1=b_under_1, b_under_2=b_under_2)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    want = [("post_payment", 7000)] if posted == (120, 30) else []
    assert [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk_b)] == want, said(store, tk_b)
    assert listed(store, tk_a) == [], said(store, tk_a)
    if want:
        assert json.loads(listed(store, tk_b)[0]["evidence"])["offset_cents"] == 3000
    assert not any(_bonus_cents_said(store)), _bonus_cents_said(store)
    s = summary(store)
    assert (s["bonus_n"], s["bonus_cents"]) == ((1, 6400) if with_bonus else (0, 0)), s


@pytest.mark.parametrize("with_bonus", [False, True], ids=["no_bonus", "bonus_beside"])
def test_a_mixed_check_short_with_another_payments_money_under_it_lists_only_what_ema_lacks(world, tmp_path, with_bonus):
    """The review of 11 Dec 2026: check 2 pays claim 2 $100 and the fund's $64 bonus; EMA holds $60 of claim 2 and $50 of
    claim 1's money under it, and $170 of claim 1's $220 under check 1. EMA lacks $40 of claim 2 in all. Counted as the
    bonus, the $10 more than check 2's claim paid made check 2 read short, the bonus in its sum: it was listed with a step
    saying EMA holds the fund's bonus under it, and check 1 was listed for the $50 EMA holds under check 2 ($90 in all).
    The bonus is left out: what is listed comes to the $40 EMA lacks, as with no bonus, and no step names a bonus."""
    store, lg = world
    tk_b, tk_a, rows, ar = _another_payments_money(store, with_bonus=with_bonus, b_under_1=170, a_own=60, b_under_2=50)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    got = listed(store, tk_a) + listed(store, tk_b)
    assert sum(f["shortfall_cents"] for f in got) == 4000, (said(store, tk_a), said(store, tk_b))
    assert not any(_bonus_cents_said(store)), _bonus_cents_said(store)
    for f in got:
        assert "bonus" not in _drawer(store, f, "2026-05-03")["text"], _drawer(store, f, "2026-05-03")["text"]


@pytest.mark.parametrize("with_bonus", [False, True], ids=["no_bonus", "bonus_beside"])
def test_a_claims_money_on_the_wrong_claim_beside_another_payments_money_is_never_the_bonus(world, tmp_path, with_bonus):
    """Check 2 pays claim 2 $100, claim 3 $97 and the fund's $64 bonus, which EMA never posts. EMA posted $140 on claim 2
    (its $100 and $40 of claim 3's), $57 on claim 3 and $30 of claim 1's money under check 2; check 1 paid claim 1 $220 and
    EMA holds $190 of it there. Nothing is to post: claim 3's $40 sits on claim 2, and claim 1's $30 under check 2. Claim
    2 holds $40 more than it paid, less than the bonus: that is a claim's money on the wrong claim, never the bonus, so
    the bonus is left out and check 2's over-posting still offsets check 1, as with no bonus."""
    store, lg = world
    tk_b, tk_a, rows, ar = _another_payments_money(store, with_bonus=with_bonus, b_under_1=190, b_under_2=30, misplaced=40)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert listed(store, tk_a) == [], said(store, tk_a)
    assert listed(store, tk_b) == [], said(store, tk_b)
    assert not any(_bonus_cents_said(store)), _bonus_cents_said(store)


def test_a_bonus_ema_posted_on_its_checks_claim_never_offsets_another_payments_shortfall(world, tmp_path):
    """Control: check 2 pays claim 2 $100 and the fund's $64 bonus, and EMA posted $164 on claim 2 (its $100 and the
    bonus) and $30 of claim 1's money under it; check 1 paid claim 1 $220, and EMA holds $120 of it there: EMA lacks $70
    of claim 1. Claim 2 holds the bonus: it is in check 2's sum, whose over-posting is claim 1's $30 alone. With the bonus
    left out, the whole $94 would offset check 1, leaving $6 (nothing listed). Check 2's claims are read for the bonus even
    when the check reads over-posted with the bonus in."""
    store, lg = world
    tk_b, tk_a, rows, ar = _another_payments_money(store, with_bonus=True, b_under_1=120, a_own=164, b_under_2=30)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk_b)] == [("post_payment", 7000)], said(store, tk_b)
    assert json.loads(listed(store, tk_b)[0]["evidence"])["offset_cents"] == 3000
    assert listed(store, tk_a) == [], said(store, tk_a)
    s = summary(store)
    assert (s["bonus_n"], s["over_n"], s["over_cents"]) == (0, 1, 3000), s


@pytest.mark.parametrize("with_bonus", [False, True], ids=["no_bonus", "bonus_beside"])
@pytest.mark.parametrize("b_under_2", [50, 30], ids=["more_than_the_bonus", "less_than_the_bonus"])
def test_another_payments_money_on_the_mixed_checks_own_claim_is_never_its_bonus(world, tmp_path, with_bonus, b_under_2):
    """The review of 11 Dec 2026, its fourth pass: check 1 (payment B) pays claim 1's 99214 $220. Check 2, 13 days later
    (payment A), pays the same claim's 99213 $100 and, beside it, the fund's $40 bonus, which EMA never posts. EMA holds
    $170 of the 99214 under check 1 and, under check 2, the 99213's $100 and the 99214's other $50: B's money, filed on
    the claim check 2 paid. EMA holds all of B's money and nothing is owed. Check 2's claim holds $50 beyond what it paid,
    at least the bonus, and check 2's claims lack nothing: read as the bonus EMA holds, check 2 was judged whole, over by
    $10 alone, and B was listed 'EMA posted $170.00, $40.00 short', a step that posts $40 twice. The claims holding more
    beyond what they paid than the bonus and what the check's own claims lack hold another payment's money: the bonus is
    left out, as with no bonus, and check 2's over-posting offsets B. With $30 of B's money under check 2 (less than the
    bonus) nothing was listed before either."""
    store, lg = world
    tk_b = remit(store, trace=F.check_no(1), paid_on="2026-03-20", payer=FUND,
                 claims=[{"pcn": F.claim_id(1), "lines": [ln("99214", 300, 220, [("CO", "45", 80)])]}])
    claims_a = [{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 100, [("CO", "45", 50)])]}]
    if with_bonus:
        claims_a.append(bonus("QUALITYBONUS", 40))
    tk_a = remit(store, trace=F.check_no(2), paid_on="2026-04-02", payer=FUND, claims=claims_a)
    rows = [charge(F.link_no(1), cpt="99214", amount=300, status="Payment Pending"),
            charge(F.link_no(1), cpt="99213", amount=150, status="Payment Pending"),
            pay(F.link_no(1), F.check_no(1), 220 - b_under_2, cpt="99214", posted=D(2026, 3, 23)),
            pay(F.link_no(1), F.check_no(2), 100, cpt="99213", posted=D(2026, 4, 4)),
            pay(F.link_no(1), F.check_no(2), b_under_2, cpt="99214", posted=D(2026, 4, 4)), later()]
    load(store, lg, tmp_path, rows, pairs(1))
    run(store)
    assert listed(store, tk_b) == [], said(store, tk_b)
    assert listed(store, tk_a) == [], said(store, tk_a)
    assert not any(_bonus_cents_said(store)), _bonus_cents_said(store)
    s = summary(store)
    assert (s["bonus_n"], s["bonus_cents"]) == ((1, 4000) if with_bonus else (0, 0)), s
    assert (s["offset_n"], s["offset_cents"]) == (1, b_under_2 * 100), s


@pytest.mark.parametrize("bonus_posted, claim2, want", [(False, 0, 5000), (True, 0, 5000), (True, 30, 8000)],
                         ids=["bonus_not_posted", "bonus_on_its_line", "bonus_on_its_line_claim_2_short"])
def test_a_bonus_ema_posted_on_its_own_line_beside_another_payments_money_stays_in_the_checks_sum(world, tmp_path, bonus_posted,
                                                                                                  claim2, want):
    """Check 1 (payment B) pays claim 1's 99214 $220; EMA holds $120 of it under check 1 and $50 under check 2, and lacks the
    other $50. Check 2 (payment A) pays the same claim's 99213 $100 and the fund's $40 bonus (and, `claim2`, claim 2's $60,
    of which EMA holds $30). B's $50 that EMA holds nowhere is to post. With the bonus not posted, claim 1 holds $50 beyond
    what A paid there, all on B's line: B's money. Read as the bonus, check 2 offset B by $10 alone and B was listed for
    $90. Where EMA posted the bonus too, on the 99213 A paid (it holds $140 there), the bonus is on A's own line, exactly:
    it stays in check 2's sum, and check 2's over-posting is B's $50 alone. Left out, it offset $40 more of B, the $10
    left was below the $25 a check must lack, and B's $50 went unlisted. With claim 2 short too, the rules cannot tell
    which payment lacks which part: what is listed comes to the $80 EMA lacks."""
    store, lg = world
    tk_b = remit(store, trace=F.check_no(1), paid_on="2026-03-20", payer=FUND,
                 claims=[{"pcn": F.claim_id(1), "lines": [ln("99214", 300, 220, [("CO", "45", 80)])]}])
    claims_a = [{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 100, [("CO", "45", 50)])]}, bonus("QUALITYBONUS", 40)]
    if claim2:
        claims_a.append({"pcn": F.claim_id(2), "lines": [ln("99212", 120, 60, [("CO", "45", 60)])]})
    tk_a = remit(store, trace=F.check_no(2), paid_on="2026-04-02", payer=FUND, claims=claims_a)
    rows = [charge(F.link_no(1), cpt="99214", amount=300, status="Payment Pending"),
            charge(F.link_no(1), cpt="99213", amount=150, status="Payment Pending"),
            pay(F.link_no(1), F.check_no(1), 120, cpt="99214", posted=D(2026, 3, 23)),
            pay(F.link_no(1), F.check_no(2), 140 if bonus_posted else 100, cpt="99213", posted=D(2026, 4, 4)),
            pay(F.link_no(1), F.check_no(2), 50, cpt="99214", posted=D(2026, 4, 4)), later()]
    if claim2:
        rows += [charge(F.link_no(2), cpt="99212", amount=120, status="Payment Pending"),
                 pay(F.link_no(2), F.check_no(2), claim2, cpt="99212", posted=D(2026, 4, 4))]
    load(store, lg, tmp_path, rows, pairs(1, 2) if claim2 else pairs(1))
    run(store)
    got = listed(store, tk_a) + listed(store, tk_b)
    assert sum(f["shortfall_cents"] for f in got) == want, (said(store, tk_a), said(store, tk_b))
    if not claim2:
        assert [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk_b)] == [("post_payment", 5000)], said(store, tk_b)
        d = _drawer(store, listed(store, tk_b)[0], "2026-05-03")
        assert d["expected"] == 5000 and "$50.00" in d["text"], d["text"]
    s = summary(store)
    assert (s["bonus_n"], s["bonus_cents"]) == ((0, 0) if bonus_posted else (1, 4000)), s


@pytest.mark.parametrize("bonus_posted, claim2, want", [(False, 0, 5000), (True, 0, 5000), (True, 30, 8000)],
                         ids=["bonus_not_posted", "bonus_on_its_line", "bonus_on_its_line_claim_2_short"])
def test_a_line_the_bonus_check_paid_nothing_is_never_its_own_line(world, tmp_path, bonus_posted, claim2, want):
    """The case above, but check 2 also lists claim 1's 99214 at $0 (CO-18: the payer lists the line payment B paid before,
    a duplicate). Check 1 (payment B) pays the 99214 $220; EMA holds $120 of it under check 1 and $50 under check 2, and
    lacks the other $50. Check 2 (payment A) pays the 99213 $100 and the fund's $40 bonus, which EMA posted on the 99213
    ($140). The own-line reading counted every line A's claim lists, the $0 one too, so B's $50 on the 99214 read as A's
    own: claim 1's excess on A's lines was $90, not the bonus, the bonus was left out, check 2 read over by $90 and offset
    all but $10 of B, and B's $50 went unlisted (with claim 2 $30 short too, $40 listed of the $80 EMA lacks). A line A
    paid nothing is never A's own line: B's money there stays B's, the bonus stays in check 2's sum, and B is listed for
    its $50, as when A's claim does not list the 99214."""
    store, lg = world
    tk_b = remit(store, trace=F.check_no(1), paid_on="2026-03-20", payer=FUND,
                 claims=[{"pcn": F.claim_id(1), "lines": [ln("99214", 300, 220, [("CO", "45", 80)])]}])
    claims_a = [{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 100, [("CO", "45", 50)]),
                                                 ln("99214", 300, 0, [("CO", "18", 300)])]},
                bonus("QUALITYBONUS", 40)]
    if claim2:
        claims_a.append({"pcn": F.claim_id(2), "lines": [ln("99212", 120, 60, [("CO", "45", 60)])]})
    tk_a = remit(store, trace=F.check_no(2), paid_on="2026-04-02", payer=FUND, claims=claims_a)
    rows = [charge(F.link_no(1), cpt="99214", amount=300, status="Payment Pending"),
            charge(F.link_no(1), cpt="99213", amount=150, status="Payment Pending"),
            pay(F.link_no(1), F.check_no(1), 120, cpt="99214", posted=D(2026, 3, 23)),
            pay(F.link_no(1), F.check_no(2), 140 if bonus_posted else 100, cpt="99213", posted=D(2026, 4, 4)),
            pay(F.link_no(1), F.check_no(2), 50, cpt="99214", posted=D(2026, 4, 4)), later()]
    if claim2:
        rows += [charge(F.link_no(2), cpt="99212", amount=120, status="Payment Pending"),
                 pay(F.link_no(2), F.check_no(2), claim2, cpt="99212", posted=D(2026, 4, 4))]
    load(store, lg, tmp_path, rows, pairs(1, 2) if claim2 else pairs(1))
    run(store)
    got = listed(store, tk_a) + listed(store, tk_b)
    assert sum(f["shortfall_cents"] for f in got) == want, (said(store, tk_a), said(store, tk_b))
    if not claim2:
        assert listed(store, tk_a) == [], said(store, tk_a)
        assert [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk_b)] == [("post_payment", 5000)], said(store, tk_b)
        d = _drawer(store, listed(store, tk_b)[0], "2026-05-03")
        assert d["expected"] == 5000 and "$50.00" in d["text"], d["text"]
    s = summary(store)
    assert (s["bonus_n"], s["bonus_cents"]) == ((0, 0) if bonus_posted else (1, 4000)), s


@pytest.mark.parametrize("bonus_posted", [False, True], ids=["bonus_not_posted", "bonus_on_its_line"])
def test_the_audits_whole_check_reads_the_bonus_on_the_checks_own_line_as_detection_does(world, tmp_path, bonus_posted):
    """The weekly self-audit's whole-check reading (selfcheck._whole_checks) holds a bonus where detection does. Check 2
    pays claim 1's 99213 $100, claim 2's 99212 $60 and the fund's $40 bonus. EMA posted claim 2's $60 under a paper number
    (no money to post: K8's 'elsewhere'), and under check 2 the 99213's $100 (and the bonus too, $140) and $50 on the
    claim's 99214, money of a payment no 835 on file carries. With the bonus in, check 2 reads short; without it, over.
    Where EMA posted the bonus on the 99213 the check paid, both read it as held: the check's sum is $200. Where it did
    not, the $50 is another payment's money, never the bonus: $160."""
    from remitwatch import selfcheck as sc
    store, lg = world
    tk = remit(store, trace=F.check_no(2), paid_on="2026-04-02", payer=FUND,
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 100, [("CO", "45", 50)])]},
                       {"pcn": F.claim_id(2), "lines": [ln("99212", 120, 60, [("CO", "45", 60)])]}, bonus("QUALITYBONUS", 40)])
    rows = [charge(F.link_no(1), cpt="99214", amount=300, status="Payment Pending"),
            charge(F.link_no(1), cpt="99213", amount=150, status="Payment Pending"),
            charge(F.link_no(2), cpt="99212", amount=120, status="Payment Pending"),
            pay(F.link_no(1), F.check_no(2), 140 if bonus_posted else 100, cpt="99213", posted=D(2026, 4, 4)),
            pay(F.link_no(1), F.check_no(2), 50, cpt="99214", posted=D(2026, 4, 4)),
            pay(F.link_no(2), "PAPER00077", 60, cpt="99212", posted=D(2026, 4, 6)), later()]
    load(store, lg, tmp_path, rows, pairs(1, 2))
    run(store)
    assert listed(store, tk) == [], said(store, tk)
    s = summary(store)
    assert (s["bonus_n"], s["bonus_cents"]) == ((0, 0) if bonus_posted else (1, 4000)), s
    of, checks = sc._whole_checks(store.conn, [tk])
    c = checks[of[tk]]
    assert (c["paid"], c["posted"], c["cap"]) == ((20000 if bonus_posted else 16000), (19000 if bonus_posted else 15000), 0), c


def test_a_bonus_taken_back_beside_a_claim_ema_never_posted_never_hides_the_claims_money(world, tmp_path):
    """The fund's remittance pays a claim $82 that EMA never posted and takes $24 of an earlier bonus back (a bonus
    'claim' paid -$24): it was listed at the net $58, hiding $24 of the claim's money. The claim's $82 is to post; the
    bonus taken back is no claim money."""
    store, lg = world
    tk = remit(store, trace="REALPAY003", paid_on="2026-03-20", payer=FUND,
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 82, [("CO", "45", 68)])]}, bonus("QUALITYBONUS", -24)])
    load(store, lg, tmp_path, [charge(F.link_no(1), status="Payment Pending"), later()], pairs(1))
    run(store)
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_payment", 8200)], said(store, tk)
    assert json.loads(got[0]["evidence"])["claim_paid_cents"] == 8200
    d = _drawer(store, got[0], "2026-05-03")
    assert d["expected"] == 8200 and "$82.00" in d["text"], d["text"]
    for words in ("took $24.00 of an earlier bonus back", "The deposit is $58.00"):
        assert words in d["text"], (words, d["text"])


def test_a_bonus_code_on_a_claim_that_pays_less_than_it_charged_is_still_claim_money(world, tmp_path):
    """Control: a line coded BONUS on a claim paid below its charge is not the shape of a payer's bonus: its money stays a
    payment to post, as before."""
    store, lg = world
    tk = remit(store, trace="ODDBONUS01", paid_on="2026-03-20", payer=FUND,
               claims=[{"pcn": F.claim_id(1), "lines": [ln("BONUS", 100, 60, [("CO", "45", 40)])]}])
    load(store, lg, tmp_path, [charge(F.link_no(1), status="Payment Pending"), later()], pairs(1))
    run(store)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk)] == [("post_payment", 6000)], said(store, tk)
    assert summary(store)["bonus_n"] == 0


# ------------------------------------------------------------- 2. posted under another number, a $0 row under its own
SUP = "SUPPLEMENT TEST HEALTH"
WHO = {"primary": P["medicare"], "secondary": "Supplement Test Health"}


def _second_payer(store, *, status="1", own_zero=True, elsewhere=None, payer=None, also=False):
    """Medicare left the 88304's $48.27 deductible; the supplement's paper check paid it 17 days later (its 835's claim
    status `status`). EMA posts, 34 days after that: `elsewhere` dollars under its number for the supplement's paper checks
    (by `payer`, the supplement unless named: EMA files it as the claim's second payer, Medicare as its first), and with
    `own_zero` a $0 row under the 835's own number the same day. With `also`, the same check also paid another patient's
    claim 2, a 99213 the supplement answered first, $57.40, which EMA never posted."""
    remit(store, trace="880000040", paid_on="2026-03-10", payer="MEDICARE OF KENTUCKY",
          claims=[{"pcn": F.claim_id(1), "status": "19", "lines": [ln("88304", 300, 0, [("PR", "1", 48.27), ("CO", "45", 251.73)])]}])
    l2, f2 = F.x12_name(2)
    tk = remit(store, trace="SUPCHK0001", paid_on="2026-03-27", payer=SUP, method="CHK",
               claims=[{"pcn": F.claim_id(1), "status": status, "lines": [ln("88304", 300, 48.27, [("OA", "23", 251.73)])]}]
               + ([{"pcn": F.claim_id(2), "status": "1", "last": l2, "first": f2,
                    "lines": [ln("99213", 150, 57.40, [("CO", "45", 92.60)])]}] if also else []))
    rows = [charge(F.link_no(1), cpt="88304", amount=300, **WHO),
            pay(F.link_no(1), "880000040", 0, cpt="88304", posted=D(2026, 3, 12), payer=P["medicare"], **WHO), later(posted=D(2026, 5, 2))]
    if also:
        rows.append(charge(F.link_no(2), patient=2, primary=WHO["secondary"], status="Payment Pending"))
    if elsewhere is not None:
        rows.append(pay(F.link_no(1), "SUPPAPER77", elsewhere, cpt="88304", posted=D(2026, 4, 30), payer=payer or WHO["secondary"], **WHO))
    if own_zero:
        rows.append(pay(F.link_no(1), "SUPCHK0001", 0, cpt="88304", posted=D(2026, 4, 30), payer=WHO["secondary"], **WHO))
    return tk, rows


def test_a_payment_ema_posted_under_another_number_beside_a_zero_row_under_its_own_is_posted(world, tmp_path):
    """The judge's item: EMA holds the supplement's $48.27 on the 88304 under its paper checks' number, with a $0 row
    under the 835's own number. Nothing to post: counted apart as posted under another number."""
    store, lg = world
    tk, rows = _second_payer(store, elsewhere=48.27)
    load(store, lg, tmp_path, rows, pairs(1))
    run(store, today="2026-05-04")
    assert said(store, tk) == [], said(store, tk)
    s = summary(store)
    assert (s["elsewhere_n"], s["elsewhere_cents"], s["short_n"], s["n"]) == (1, 4827, 0, 0), s


def test_the_same_payment_with_no_row_under_its_own_number_was_already_posted_elsewhere(world, tmp_path):
    """The same postings without the $0 row: posted under another number, as before. The $0 row changes nothing."""
    store, lg = world
    tk, rows = _second_payer(store, elsewhere=48.27, own_zero=False)
    load(store, lg, tmp_path, rows, pairs(1))
    run(store, today="2026-05-04")
    assert said(store, tk) == [], said(store, tk)
    assert summary(store)["elsewhere_n"] == 1


def test_a_zero_row_under_its_own_number_and_nothing_elsewhere_stays_to_post(world, tmp_path):
    """Control: EMA holds only the $0 row; no posting of the supplement's money anywhere. Still a payment to post."""
    store, lg = world
    tk, rows = _second_payer(store)
    load(store, lg, tmp_path, rows, pairs(1))
    run(store, today="2026-05-04")
    assert [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk)] == [("post_payment", 4827)], said(store, tk)


def test_another_payers_money_under_another_number_never_posts_a_zero_row_payment(world, tmp_path):
    """Control: the $48.27 EMA holds under another number is the first payer's (a paper check of the same amount), not
    the supplement's; the supplement's 835 names it the second payer. Its money is still to post."""
    store, lg = world
    tk, rows = _second_payer(store, status="2", elsewhere=48.27, payer=WHO["primary"])
    load(store, lg, tmp_path, rows, pairs(1))
    run(store, today="2026-05-04")
    assert [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk)] == [("post_payment", 4827)], said(store, tk)


def test_a_zero_row_payment_of_two_claims_names_only_the_claim_ema_lacks(world, tmp_path):
    """The same check also paid claim 2 ($57.40), which EMA never posted. Not every claim of the check is posted under
    another number, so the check goes to the claim-by-claim reading, which kept only postings in the place the 835's
    status names (it says the supplement paid first; EMA files it second): the supplement's own $48.27 under its paper
    number was left out, and the item read $105.67, its step saying to post claim 1's $48.27 again. The payer EMA names
    under the payment's own number is the payer, whatever its place on the claim: claim 1 is posted elsewhere, and the
    item is claim 2's $57.40, naming claim 2 alone."""
    store, lg = world
    tk, rows = _second_payer(store, elsewhere=48.27, also=True)
    load(store, lg, tmp_path, rows, pairs(1, 2))
    run(store, today="2026-05-04")
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_payment", 5740)], said(store, tk)
    d = _drawer(store, got[0], "2026-05-04")
    assert F.claim_id(2) in d["text"] and F.claim_id(1) not in d["text"], d["text"]
    # claim 1's $48.27 is never to post again: the step names it only as money EMA holds under another number, which with
    # claim 2's $57.40 makes the check's $105.67 (the release review of 14 Dec 2026: the figures add up to the cent)
    assert "post $48.27" not in d["text"] and "$48.27 is not money to post (posted in EMA under another number)" in d["text"], d["text"]
    assert d["expected"] == 5740
    assert ec.payment_shortfalls(store.conn, [{"tk": tk, "paid_on": "2026-03-27"}]) == {tk: 5740}


def test_a_zero_row_payment_the_payer_answered_again_counts_its_own_postings_elsewhere(world, tmp_path):
    """The supplement's 835 (saying it paid first) paid claim 1's 11102 $61.90 by paper check; EMA holds a $0 row under its
    number. 80 days later the supplement reversed the claim and paid it again at $40.15, and EMA holds the supplement's
    $40.15 under its paper number, filed as the claim's second payer. The payer's final word ($40.15) is what EMA holds
    from it: nothing to post. Its postings were left out by their place on the claim, and the item read $40.15 short."""
    store, lg = world
    sup_who = {"primary": P["medicare"], "secondary": "Supplement Test Health"}
    tk = remit(store, trace="SUPCHK0002", paid_on="2026-03-27", payer=SUP, method="CHK",
               claims=[{"pcn": F.claim_id(1), "status": "1", "lines": [ln("11102", 200, 61.90, [("CO", "45", 138.10)])]}])
    remit(store, trace="SUPEFT0080", paid_on="2026-06-15", payer=SUP,
          claims=[{"pcn": F.claim_id(1), "status": "22", "lines": [ln("11102", -200, -61.90, [("CO", "45", -138.10)])]},
                  {"pcn": F.claim_id(1), "status": "1", "lines": [ln("11102", 200, 40.15, [("CO", "45", 159.85)])]}])
    rows = [charge(F.link_no(1), cpt="11102", amount=200, **sup_who),
            pay(F.link_no(1), "SUPCHK0002", 0, cpt="11102", posted=D(2026, 4, 2), payer=sup_who["secondary"], **sup_who),
            pay(F.link_no(1), "SUPPAPER78", 40.15, cpt="11102", posted=D(2026, 6, 20), payer=sup_who["secondary"], **sup_who),
            later(posted=D(2026, 9, 1))]
    load(store, lg, tmp_path, rows, pairs(1))
    run(store, today="2026-09-05")
    assert listed(store, tk) == [], said(store, tk)


def test_another_payers_money_never_posts_a_zero_row_payments_claim(world, tmp_path):
    """Control: the $48.27 under another number on claim 1 is Medicare's, filed in the first payer's place, the place the
    supplement's 835 names. The $0 row names the supplement as the payer under the payment's own number, so another
    payer's money never counts for it: both claims are still to post, $105.67."""
    store, lg = world
    tk, rows = _second_payer(store, elsewhere=48.27, payer=WHO["primary"], also=True)
    load(store, lg, tmp_path, rows, pairs(1, 2))
    run(store, today="2026-05-04")
    assert [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk)] == [("post_payment", 10567)], said(store, tk)


# ------------------------------------------------------ 3. a takeback EMA posted twice where the payer gave one back
ANTHEM = "ANTHEM TEST"


def _refund_applied(store, *, credit_names=None, ema_short=0.0, post_takeback=True, refund=61.20, refund_on=D(2026, 4, 14)):
    """Days from the visit (day 0). The payer paid claim 1 (99214 $61.20 and 11102 $88.40) and claim 2 ($70) on day 8. The
    practice refunded the 99214's $61.20 and EMA posted the refund under the same check on day 43 (CO-45), with
    `ema_short` dollars of the 11102 never posted in the first place. On day 54 the payer reversed claim 1 and paid it
    again without the 99214 ($88.40): a takeback of $61.20, and a PLB credit of $61.20 naming `credit_names` (claim 1
    unless named) on the same remittance, deposit $0. With `post_takeback`, EMA posted that takeback under the
    reprocessing's number on day 56. Returns the first payment's key and EMA's rows."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-10", payer=ANTHEM,
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99214", 200, 61.20, [("CO", "45", 138.80)]),
                                                         ln("11102", 300, 88.40, [("CO", "45", 211.60)])]},
                       {"pcn": F.claim_id(2), "lines": [ln("99213", 150, 70, [("CO", "45", 80)])]}])
    remit(store, trace=F.check_no(2), paid_on="2026-04-25", payer=ANTHEM, deposit=0,
          plb=[("CS", credit_names or F.claim_id(1), -61.20)],
          claims=[{"pcn": F.claim_id(1), "status": "22", "lines": [ln("99214", -200, -61.20, [("CO", "45", -138.80)]),
                                                                   ln("11102", -300, -88.40, [("CO", "45", -211.60)])]},
                  {"pcn": F.claim_id(1), "lines": [ln("99214", 200, 0, [("CO", "16", 200)]),
                                                   ln("11102", 300, 88.40, [("CO", "45", 211.60)])]}])
    rows = [charge(F.link_no(1), cpt="99214", amount=200), charge(F.link_no(1), cpt="11102", amount=300), charge(F.link_no(2)),
            pay(F.link_no(1), F.check_no(1), 61.20, cpt="99214", posted=D(2026, 3, 12)),
            pay(F.link_no(1), F.check_no(1), round(88.40 - ema_short, 2), cpt="11102", posted=D(2026, 3, 12)),
            pay(F.link_no(2), F.check_no(1), 70, posted=D(2026, 3, 12)), later(posted=D(2026, 5, 2))]
    if refund:
        rows.append(pay(F.link_no(1), F.check_no(1), -refund, cpt="99214", posted=refund_on, contractual=refund))
    if post_takeback:
        rows.append(pay(F.link_no(1), F.check_no(2), -61.20, cpt="99214", posted=D(2026, 4, 27)))
    return tk, rows


def test_a_refund_the_payer_applied_on_its_reprocessing_is_not_money_to_post(world, tmp_path):
    """The judge's items: EMA holds $88.40 of claim 1 under the first check (the payer's newest word on the claim), but
    took the 99214's $61.20 back twice (the refund, and the reprocessing's takeback the payer's credit gave back). It
    used to read '$61.20 short'. Nothing to post: counted apart as a credit EMA did not post."""
    store, lg = world
    tk, rows = _refund_applied(store)
    load(store, lg, tmp_path, rows, pairs(1, 2))
    run(store, today="2026-05-04")
    assert said(store, tk) == [], said(store, tk)
    s = summary(store)
    assert (s["credited_n"], s["credited_cents"], s["short_n"], s["accounted_cents"]) == (1, 6120, 0, 6120), s


def test_a_refund_applied_an_earlier_release_listed_leaves_work_now_on_purpose(world, tmp_path, monkeypatch):
    """The item the rules before this one made for that payment ('$61.20 short') leaves Work now with the rule that took it
    off (the decision log's 'Why did this change?'), never kept by the self-check as vanished."""
    store, lg = world
    tk, rows = _refund_applied(store)
    load(store, lg, tmp_path, rows, pairs(1, 2))
    with monkeypatch.context() as m:
        m.setattr(ec, "_credit_given_back", lambda *a, **k: 0)      # the rules before: a credit explained nothing
        run(store, today="2026-05-04")
    assert [(f["work_state"], f["shortfall_cents"]) for f in listed(store, tk)] == [("work_now", 6120)]
    det = run(store, today="2026-05-05")
    assert listed(store, tk) == [], said(store, tk)
    assert det.retired.get(_fid("REMIT_NOT_POSTED", tk)) == "unposted_explained"


def test_two_claims_refunded_and_a_claim_reversed_on_its_own_payment_are_not_money_to_post(world, tmp_path):
    """The same story on two claims of one payment (a credit naming each on the reprocessing), and a third claim the
    payment itself reversed and paid again (it nets $0, and EMA holds $0 of it): nothing to post."""
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-10", payer=ANTHEM,
               claims=[{"pcn": F.claim_id(n), "lines": [ln("99214", 200, 61.20, [("CO", "45", 138.80)]),
                                                         ln("11104", 300, 104.35, [("CO", "45", 195.65)])]} for n in (1, 2)]
               + [{"pcn": F.claim_id(3), "status": "22", "lines": [ln("99213", -150, -70, [("CO", "45", -80)])]},
                  {"pcn": F.claim_id(3), "lines": [ln("99213", 150, 70, [("CO", "45", 80)])]}])
    remit(store, trace=F.check_no(2), paid_on="2026-04-25", payer=ANTHEM, deposit=0,
          plb=[("CS", F.claim_id(1), -61.20), ("CS", F.claim_id(2), -61.20)],
          claims=[c for n in (1, 2) for c in (
              {"pcn": F.claim_id(n), "status": "22", "lines": [ln("99214", -200, -61.20, [("CO", "45", -138.80)]),
                                                               ln("11104", -300, -104.35, [("CO", "45", -195.65)])]},
              {"pcn": F.claim_id(n), "lines": [ln("99214", 200, 0, [("CO", "16", 200)]), ln("11104", 300, 104.35, [("CO", "45", 195.65)])]})])
    rows = [charge(F.link_no(3)), later(posted=D(2026, 5, 2))]
    for n in (1, 2):
        rows += [charge(F.link_no(n), cpt="99214", amount=200, patient=n - 1), charge(F.link_no(n), cpt="11104", amount=300, patient=n - 1),
                 pay(F.link_no(n), F.check_no(1), 61.20, cpt="99214", posted=D(2026, 3, 12), patient=n - 1),
                 pay(F.link_no(n), F.check_no(1), 104.35, cpt="11104", posted=D(2026, 3, 12), patient=n - 1),
                 pay(F.link_no(n), F.check_no(1), -61.20, cpt="99214", posted=D(2026, 4, 14), contractual=61.20, patient=n - 1),
                 pay(F.link_no(n), F.check_no(2), -61.20, cpt="99214", posted=D(2026, 4, 27), patient=n - 1)]
    load(store, lg, tmp_path, rows, pairs(1) + pairs(2, patient=1) + pairs(3))
    run(store, today="2026-05-04")
    assert said(store, tk) == [], said(store, tk)
    s = summary(store)
    assert (s["credited_n"], s["credited_cents"], s["short_n"]) == (1, 12240, 0), s


def test_a_credit_naming_another_claim_explains_nothing_here(world, tmp_path):
    """Control: the reprocessing's $61.20 credit names claim 2, not the claim it took back. Claim 1's takeback EMA
    posted twice stays money to post, as before."""
    store, lg = world
    tk, rows = _refund_applied(store, credit_names=F.claim_id(2))
    load(store, lg, tmp_path, rows, pairs(1, 2))
    run(store, today="2026-05-04")
    assert [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk)] == [("post_payment", 6120)], said(store, tk)
    assert summary(store)["credited_n"] == 0


def test_a_credit_naming_this_claim_and_another_explains_nothing_here(world, tmp_path):
    """Control: the reprocessing's $61.20 credit names claim 1 and claim 2 together. It is not shown to give claim 1's
    takeback back alone: the takeback EMA posted twice stays money to post."""
    store, lg = world
    tk, rows = _refund_applied(store, credit_names=f"{F.claim_id(1)} {F.claim_id(2)}")
    load(store, lg, tmp_path, rows, pairs(1, 2))
    run(store, today="2026-05-04")
    assert [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk)] == [("post_payment", 6120)], said(store, tk)
    assert summary(store)["credited_n"] == 0


def test_a_credit_never_hides_money_ema_left_short_when_it_did_not_post_the_takeback(world, tmp_path):
    """Control: EMA left $40 of the 11102 unposted from the start, posted the refund, and never posted the reprocessing's
    takeback. EMA took nothing back twice, so the credit explains nothing: the $40 is still to post."""
    store, lg = world
    tk, rows = _refund_applied(store, ema_short=40, post_takeback=False)
    load(store, lg, tmp_path, rows, pairs(1, 2))
    run(store, today="2026-05-04")
    assert [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk)] == [("post_payment", 4000)], said(store, tk)
    assert summary(store)["credited_n"] == 0


def test_a_credit_whose_other_side_is_not_on_file_explains_nothing(world, tmp_path):
    """Control: EMA backed $30 of the 99214 out under the first check (no refund of the credit's amount on file, and no
    later recovery naming the claim), then posted the reprocessing's takeback. The credit is not shown to be the second
    takeback: the $30 is still to post."""
    store, lg = world
    tk, rows = _refund_applied(store, refund=30)
    load(store, lg, tmp_path, rows, pairs(1, 2))
    run(store, today="2026-05-04")
    assert [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk)] == [("post_payment", 3000)], said(store, tk)


def test_a_negative_posting_before_the_payers_first_answer_is_never_the_refund(world, tmp_path):
    """Control: EMA's negative posting of the credit's amount is dated before the payer's first answer on the claim, so
    it cannot be the refund of that answer's money; with no later recovery on file, the credit explains nothing."""
    store, lg = world
    tk, rows = _refund_applied(store, refund_on=D(2026, 3, 5))
    load(store, lg, tmp_path, rows, pairs(1, 2))
    run(store, today="2026-05-04")
    assert [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk)] == [("post_payment", 6120)], said(store, tk)
    assert summary(store)["credited_n"] == 0


# --------------------------------------------- 4. an over-posting under another check offsets only a payment it touches
def _stranger(store, *, over_on="own", over_patient=1):
    """The payer paid claim 1 (the first patient's 99203) $52.17 by ACH; EMA never posted it: no EMA check carries its
    trace and the claim shows only its charge. 13 days later the payer paid claim 2 $100 under check 2, and EMA posted
    $141.26 under that check: $41.26 more than it paid. `over_on` says where EMA put the $41.26: on claim 2 itself ('own',
    claim 2 being patient `over_patient`'s), or on claim 1 ('this': the first payment's money posted under the second's
    number). Returns the first payment's key, EMA's rows and the A/R pairs."""
    tk = remit(store, trace="ACHUNSEEN1", paid_on="2026-03-20",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99203", 250, 52.17, [("CO", "45", 157.83), ("PR", "3", 40)])]}])
    last, first = F.x12_name(over_patient)
    remit(store, trace=F.check_no(2), paid_on="2026-04-02",
          claims=[{"pcn": F.claim_id(2), "last": last, "first": first, "lines": [ln("99213", 150, 100, [("CO", "45", 50)])]}])
    rows = [charge(F.link_no(1), cpt="99203", amount=250, status="Payment Pending"),
            charge(F.link_no(2), patient=over_patient, svc=D(2026, 3, 9), posted=D(2026, 3, 9)),
            pay(F.link_no(2), F.check_no(2), 141.26 if over_on == "own" else 100, patient=over_patient, svc=D(2026, 3, 9),
                posted=D(2026, 4, 4)), later()]
    if over_on == "this":
        rows.append(pay(F.link_no(1), F.check_no(2), 52.17, cpt="99203", posted=D(2026, 4, 4)))
    return tk, rows, pairs(1) + [F.ar_row(claim=F.claim_id(2), link=F.link_no(2), patient=over_patient, svc=D(2026, 3, 9),
                                          current=0, aging=D(2026, 4, 25))]


def test_another_patients_over_posting_never_offsets_a_payment_ema_never_posted(world, tmp_path):
    """The judge's item, in invented figures: EMA's over-posting under the payer's other check sits on another patient's
    claim, and the first payment's own claim shows nothing posted. It was listed at what the offset left ($10.91 here).
    Nothing ties the two: the whole $52.17 is to post, and the over-posting is reported on its own."""
    store, lg = world
    tk, rows, ar = _stranger(store)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk)] == [("post_payment", 5217)], said(store, tk)
    s = summary(store)
    assert (s["offset_n"], s["offset_cents"], s["over_n"], s["over_cents"], s["cents"]) == (0, 0, 1, 4126, 5217), s


def test_the_payment_posted_under_another_check_of_the_payer_is_offset(world, tmp_path):
    """Control: EMA posted the first payment's $52.17 on its own claim under the payer's other check (one payment's money
    under another of its numbers). The two differences are one story: nothing is listed, as before."""
    store, lg = world
    tk, rows, ar = _stranger(store, over_on="this")
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert listed(store, tk) == [], said(store, tk)
    s = summary(store)
    assert (s["offset_n"], s["offset_cents"], s["n"]) == (1, 5217, 0), s


def test_an_over_posting_on_the_same_patients_other_visit_is_offset(world, tmp_path):
    """Control: the over-posted $41.26 sits on another visit of the first payment's own patient (EMA put the money on the
    wrong visit): the patient's money is in EMA, under the payer's other number. Offset, as before: $10.91 is left."""
    store, lg = world
    tk, rows, ar = _stranger(store, over_patient=0)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk)] == [("post_payment", 1091)], said(store, tk)
    assert summary(store)["offset_cents"] == 4126


def _two_checks(store, b_on, under_b):
    """The release review of 14 Dec 2026. The payer's check A pays claim 1 $100 on 2026-03-20; its check B pays claim 2
    $80 on `b_on`. EMA posts claim 2's $80 and `under_b` dollars of claim 1's money on claim 1, both under B's number,
    and nothing under A's. Returns A's key, EMA's rows and the A/R pairs."""
    tk = remit(store, trace=F.check_no(2), paid_on="2026-03-20",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 100, [("CO", "45", 50)])]}])
    remit(store, trace=F.check_no(9), paid_on=b_on,
          claims=[{"pcn": F.claim_id(2), "lines": [ln("99213", 150, 80, [("CO", "45", 70)])]}])
    rows = [charge(F.link_no(1)), charge(F.link_no(2)), pay(F.link_no(1), F.check_no(9), under_b),
            pay(F.link_no(2), F.check_no(9), 80), later()]
    return tk, rows, pairs(1, 2)


@pytest.mark.parametrize("b_on", ["2026-03-20", "2026-03-21", "2026-03-19"], ids=["same_day", "day_after", "day_before"])
@pytest.mark.parametrize("under_b, want", [(100, []), (60, [("post_payment", 4000)])], ids=["all", "part"])
def test_a_payment_posted_under_the_payers_other_check_of_the_same_day_is_offset(world, tmp_path, b_on, under_b, want):
    """Two checks of one payer paid on the same day are the likeliest pair to have their numbers mixed up. A day's gap of
    0 was read as no date at all, so the pair was never set against each other: A was listed 'not posted in EMA' for all
    $100 while EMA held it on A's own claim under B's number, and B was reported over-posted. The same day offsets as a
    day apart does: nothing is listed, or only the $40 EMA does not hold."""
    store, lg = world
    tk, rows, ar = _two_checks(store, b_on, under_b)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk)] == want, said(store, tk)
    s = summary(store)
    assert (s["offset_n"], s["offset_cents"], s["over_n"], s["over_cents"]) == (1, under_b * 100, 1, under_b * 100), s
    assert s["cents"] == 10000 - under_b * 100, s


def test_a_payment_with_no_date_is_never_offset():
    """Control for the same-day fix: a day's gap is tested for being known, never for being more than 0 days. A missing
    date still offsets nothing."""
    assert ec._within("2026-03-20", "2026-03-20", ec.OFFSET_DAYS)
    assert ec._within("2026-03-20", "2026-05-19", ec.OFFSET_DAYS) and not ec._within("2026-03-20", "2026-05-20", ec.OFFSET_DAYS)
    assert not ec._within(None, "2026-03-20", ec.OFFSET_DAYS) and not ec._within("2026-03-20", "", ec.OFFSET_DAYS)


# ------------------------------------------- 5. a reversal of a payment no 835 carries is never taken from this payment
SUPP = "SUPPLEMENT TEST CO"
SUPP_WHO = {"primary": P["medicare"], "secondary": "Supplement Test Co"}
FOUR = (("99214", 180, 21.40), ("17262", 260, 31.08), ("17110", 120, 9.25), ("11102", 110, 12.66))


def _unit_two(store, *, paper=True, reversal_posted=True, back_out=True, partial_back=False, unit2=15.54, rev_on=D(2026, 6, 14),
              repaid_on=None):
    """Days from the visit (day 0). Medicare paid claim 1 on day 24; the supplement's 835 of day 31 paid its coinsurance on
    four lines, $74.39, and EMA posted all four on day 34. With `paper`, the supplement paid `unit2` ($15.54) more on the
    17262 (a second unit) on paper, and EMA posted it with no 835 on day 96. On day 104 the supplement's 835 reversed
    that much on the 17262 (a $0 deposit: a PLB carried it): no 835 on file paid that amount, so its original is not on
    file. With `reversal_posted`, EMA posted that reversal under its check on day 115 (or, with `partial_back`, as a
    takeback under the day-31 check on day 115). With `back_out`, a person posted -$58.85 under the day-31 check on day
    170 (every line but $15.54 of the 17262). EMA shows the claim open. With `rev_on`, the reversal comes on that day
    instead, the paper payment's posting 8 days before it and EMA's posting of the reversal 11 days after. With
    `repaid_on`, the supplement's 835 of that day paid the second unit again (a $0 deposit: a PLB recovered the deferred
    takeback), which EMA never posted. Returns the day-31 payment's key, EMA's rows and the A/R pairs."""
    remit(store, trace="MCR0000001", paid_on="2026-03-26", payer="MEDICARE OF KENTUCKY",
          claims=[{"pcn": F.claim_id(1), "status": "1", "lines": [ln(c, a, round(4 * v, 2), [("PR", "2", v), ("CO", "45", round(a - 5 * v, 2))])
                                                                  for c, a, v in FOUR]}])
    tk = remit(store, trace="SUPEFT0031", paid_on="2026-04-02", payer=SUPP,
               claims=[{"pcn": F.claim_id(1), "status": "2", "lines": [ln(c, a, v, [("OA", "23", round(a - v, 2))]) for c, a, v in FOUR]}])
    remit(store, trace="SUPEFT0104", paid_on=rev_on.isoformat(), payer=SUPP, deposit=0, plb=[("WO", "DEFERRED", -unit2)],
          claims=[{"pcn": F.claim_id(1), "status": "22", "lines": [ln("17262", -130, -unit2, [("OA", "23", -round(130 - unit2, 2))])]}])
    if repaid_on:
        remit(store, trace="SUPEFT0150", paid_on=repaid_on.isoformat(), payer=SUPP, deposit=0, plb=[("WO", "DEFERRED", unit2)],
              claims=[{"pcn": F.claim_id(1), "status": "2", "lines": [ln("17262", 130, unit2, [("OA", "23", round(130 - unit2, 2))])]}])
    sup = SUPP_WHO["secondary"]
    rows = [charge(F.link_no(1), cpt=c, amount=a, status="Payment Pending", **SUPP_WHO) for c, a, _v in FOUR]
    rows += [pay(F.link_no(1), "MCR0000001", round(4 * v, 2), cpt=c, posted=D(2026, 3, 28), payer=P["medicare"], **SUPP_WHO)
             for c, _a, v in FOUR]
    rows += [pay(F.link_no(1), "SUPEFT0031", v, cpt=c, posted=D(2026, 4, 5), payer=sup, **SUPP_WHO) for c, _a, v in FOUR]
    if paper:
        rows.append(pay(F.link_no(1), "SUPPAPER77", unit2, cpt="17262", posted=rev_on - dt.timedelta(days=8), payer=sup, **SUPP_WHO))
    if reversal_posted:
        rows.append(pay(F.link_no(1), "SUPEFT0031" if partial_back else "SUPEFT0104", -unit2, cpt="17262",
                        posted=rev_on + dt.timedelta(days=11), payer=sup, **SUPP_WHO))
    if back_out:
        rows += [pay(F.link_no(1), "SUPEFT0031", -v, cpt=c, posted=D(2026, 8, 19), payer=sup, **SUPP_WHO)
                 for c, v in (("99214", 21.40), ("17262", 15.54), ("17110", 9.25), ("11102", 12.66))]
    rows.append(later(posted=D(2026, 9, 1)))
    return tk, rows, pairs(1)


def test_a_reversal_of_a_payment_no_835_carries_is_not_taken_from_this_payment(world, tmp_path):
    """The judge's item, in invented figures: the supplement's day-104 reversal undid the $15.54 it paid on paper (EMA
    holds that payment and the reversal: they net to $0), not its day-31 payment. C4 took the reversal from the day-31
    payment, read its final word as $58.85 and listed $43.31 ('taken back' $74.39). A person backed $58.85 of that payment
    out under its own check: that is what EMA lacks of it, and the pair it set aside is named in the evidence."""
    store, lg = world
    tk, rows, ar = _unit_two(store)
    load(store, lg, tmp_path, rows, ar)
    run(store, today="2026-09-05")
    got = listed(store, tk)
    # a person's back-out of the day-31 payment, with no 835 behind it: a check first (part 6)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_backed_out", 5885)], said(store, tk)
    ev = json.loads(got[0]["evidence"])
    assert ev["unfiled_reversals"] == [{"date": "2026-06-14", "cents": 1554, "codes": ["17262"], "posted": "2026-06-06",
                                         "reversal_posted": True}], ev
    assert "taken_back_cents" not in ev, ev
    # the weekly self-audit reads the payment with the same rules
    assert ec.payment_shortfalls(store.conn, [{"tk": tk, "paid_on": "2026-04-02"}]) == {tk: 5885}


def test_a_reversal_of_a_paper_payment_ema_never_took_back_is_still_not_this_payments(world, tmp_path):
    """The same, but EMA never posted the supplement's reversal: it still undid the paper payment, not the day-31 one. The
    day-31 payment lacks the $58.85 a person backed out; the reversal EMA left unposted is the paper payment's story. The
    step says so apart: EMA still holds the $15.54 the 835 took back, and the reversal is to post (posting the $58.85
    again as told would otherwise leave EMA holding both)."""
    store, lg = world
    tk, rows, ar = _unit_two(store, reversal_posted=False)
    load(store, lg, tmp_path, rows, ar)
    run(store, today="2026-09-05")
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_backed_out", 5885)], said(store, tk)
    d = _drawer(store, got[0], "2026-09-05")
    for words in ("Separately", "EMA has not posted that reversal", "still holds the $15.54", "post that reversal"):
        assert words in d["text"], (words, d["text"])


def test_a_reversal_ema_posted_under_this_payments_check_is_not_a_persons_back_out(world, tmp_path):
    """The same, but EMA posted the supplement's reversal of its paper payment under the day-31 payment's check, 11 days
    after the reversal came (the reversal's remittance has no check in EMA). That -$15.54 was read as part of a person's
    back-out: 'a person reversed $74.39', and the step said to post all of it again, the $15.54 the payer took back on its
    835 included. EMA's posting of the reversal is now found under any check of the payer on that line, from the day the
    reversal came to 30 days after, and set aside with the paper payment: the person backed out $58.85."""
    store, lg = world
    tk, rows, ar = _unit_two(store, partial_back=True)
    load(store, lg, tmp_path, rows, ar)
    run(store, today="2026-09-05")
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_backed_out", 5885)], said(store, tk)
    ev = json.loads(got[0]["evidence"])
    assert [(u["cents"], u["reversal_posted"]) for u in ev["unfiled_reversals"]] == [(1554, True)], ev
    assert [(m["how"], m["cents"], m["backed_out_cents"], m["backed_out_on"]) for m in ev["missing_claims"]] == \
        [("backed_out", 5885, 5885, "2026-08-19")], ev
    d = _drawer(store, got[0], "2026-09-05")
    assert "$74.39 again" not in d["text"] and "post the $58.85 again" in d["text"], d["text"]
    assert ec.payment_shortfalls(store.conn, [{"tk": tk, "paid_on": "2026-04-02"}]) == {tk: 5885}


def test_a_back_out_of_the_same_amount_long_after_the_reversal_stays_a_back_out(world, tmp_path):
    """Control: EMA never posted the reversal, and on days 170 and 171 a person backed the whole day-31 payment out under
    its check, the 17262's $31.08 as $15.54 each day, the reversal's amount. A negative posting under this payment's check
    more than 30 days after the reversal is never read as EMA's posting of it: the person backed out $74.39."""
    store, lg = world
    tk, rows, ar = _unit_two(store, reversal_posted=False, back_out=False)
    sup = SUPP_WHO["secondary"]
    rows[-1:-1] = [pay(F.link_no(1), "SUPEFT0031", -v, cpt=c, posted=on, payer=sup, **SUPP_WHO)
                   for c, v, on in (("99214", 21.40, D(2026, 8, 19)), ("17262", 15.54, D(2026, 8, 19)), ("17262", 15.54, D(2026, 8, 20)),
                                    ("17110", 9.25, D(2026, 8, 19)), ("11102", 12.66, D(2026, 8, 19)))]
    load(store, lg, tmp_path, rows, ar)
    run(store, today="2026-09-05")
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_backed_out", 7439)], said(store, tk)
    ev = json.loads(got[0]["evidence"])
    assert [(u["cents"], u["reversal_posted"]) for u in ev["unfiled_reversals"]] == [(1554, False)], ev


def test_a_paper_posting_long_after_the_reversal_is_never_the_payment_it_undid(world, tmp_path):
    """Control: EMA's posting of the reversal's amount on the 17262 with no 835 comes 35 days after the reversal: a payment
    made after it, never the one it undid. The reversal's original is then nowhere, and the reversal is read as before (the
    payer's word on the day-31 payment): nothing is set aside."""
    store, lg = world
    tk, rows, ar = _unit_two(store, paper=False, reversal_posted=False)
    rows.insert(-1, pay(F.link_no(1), "SUPPAPER77", 15.54, cpt="17262", posted=D(2026, 7, 19), payer=SUPP_WHO["secondary"], **SUPP_WHO))
    load(store, lg, tmp_path, rows, ar)
    run(store, today="2026-09-05")
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_payment", 2777)], said(store, tk)
    assert "unfiled_reversals" not in json.loads(got[0]["evidence"])


def test_another_payers_paper_posting_is_never_the_payment_a_reversal_undid(world, tmp_path):
    """Control: the posting of the reversal's amount on the 17262 with no 835, 8 days before the reversal, is Medicare's,
    filed as the claim's first payer, while the supplement answered it second. It is never the supplement's payment the
    reversal undid: nothing is set aside, and the reversal is read as before."""
    store, lg = world
    tk, rows, ar = _unit_two(store, paper=False, reversal_posted=False)
    rows.insert(-1, pay(F.link_no(1), "MCRPAPER77", 15.54, cpt="17262", posted=D(2026, 6, 6), payer=P["medicare"], **SUPP_WHO))
    load(store, lg, tmp_path, rows, ar)
    run(store, today="2026-09-05")
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_payment", 4331)], said(store, tk)
    assert "unfiled_reversals" not in json.loads(got[0]["evidence"])


def test_a_reversal_of_another_payment_ema_never_posted_never_offsets_this_one(world, tmp_path):
    """The same reversal, 41 days after the day-31 payment, and EMA never posted it: its remittance reads as EMA holding
    $15.54 more than the supplement paid under its number (nothing against a reversal), within 60 days of the day-31
    payment and on the same claim. The offset of a payer's over-postings took that $15.54 from the day-31 payment anyway:
    'Post the payment', $43.31, though a person backed $58.85 of it out. The reversal undid the paper payment, not this
    one (K8 set it aside): it never cuts this payment. The item stays the $58.85, a check first, and the reversal EMA
    never posted is counted on its own."""
    store, lg = world
    tk, rows, ar = _unit_two(store, reversal_posted=False, rev_on=D(2026, 5, 13))
    load(store, lg, tmp_path, rows, ar)
    run(store, today="2026-09-05")
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_backed_out", 5885)], said(store, tk)
    s = summary(store)
    assert (s["offset_n"], s["offset_cents"], s["over_n"], s["over_cents"]) == (0, 0, 1, 1554), s


def test_a_payment_ema_posted_under_the_reversals_number_is_still_offset_by_it(world, tmp_path):
    """The review of 11 Dec 2026: the same reversal EMA never posted, 41 days after the day-31 payment, but EMA filed the
    day-31 payment's four lines under the reversal remittance's number instead of the payment's own. The rule that keeps
    the reversal off the payment's offset kept that whole remittance off it, so the payment read 'not posted in EMA' for
    the $74.39 EMA holds under that number. Only the reversal's own $15.54 stays off the offset: what EMA holds there
    beyond it is this payment's, and nothing is listed."""
    store, lg = world
    tk, rows, ar = _unit_two(store, reversal_posted=False, back_out=False, rev_on=D(2026, 5, 13))
    for r in rows:
        if r.get("Check Number") == "SUPEFT0031":
            r["Check Number"] = "SUPEFT0104"        # EMA filed this payment under the reversal's number
    load(store, lg, tmp_path, rows, ar)
    run(store, today="2026-09-05")
    assert listed(store, tk) == [], said(store, tk)
    s = summary(store)
    assert (s["offset_n"], s["offset_cents"], s["over_n"], s["n"]) == (1, 7439, 1, 0), s


def test_a_reversal_ema_posted_under_its_own_number_never_keeps_this_payment_off_the_offset(world, tmp_path):
    """The review of 12 Dec 2026: the same shape (EMA filed the day-31 payment's four lines under the reversal remittance's
    number), but EMA posted that reversal too, under its own number. That remittance then reads as EMA holding $74.39 more
    than the supplement paid: all of it the day-31 payment's money. The rule kept the reversal's $15.54 off the offset
    anyway, and listed 'Paid $74.39 ... not posted in EMA' for $15.54, with nothing owed. Only the part of a reversal EMA
    did not post under its own number stays off; here none, and nothing is listed."""
    store, lg = world
    tk, rows, ar = _unit_two(store, reversal_posted=True, back_out=False, rev_on=D(2026, 5, 13))
    for r in rows:
        if r.get("Check Number") == "SUPEFT0031":
            r["Check Number"] = "SUPEFT0104"        # EMA filed this payment under the reversal's number
    load(store, lg, tmp_path, rows, ar)
    run(store, today="2026-09-05")
    assert listed(store, tk) == [], said(store, tk)
    s = summary(store)
    assert (s["offset_n"], s["offset_cents"], s["over_n"], s["over_cents"], s["n"]) == (1, 7439, 1, 7439, 0), s


def test_a_reversal_ema_posted_as_a_paper_takeback_still_never_offsets_this_payment(world, tmp_path):
    """Control for the one above: EMA posted the same reversal, but as a takeback under the paper payment's number, not
    under the reversal's own. Its remittance still reads as EMA holding $15.54 more than the supplement paid, and that is
    the paper payment's story: it never cuts the day-31 payment, which stays the $58.85 a person backed out."""
    store, lg = world
    tk, rows, ar = _unit_two(store, reversal_posted=True, rev_on=D(2026, 5, 13))
    for r in rows:
        if r.get("Check Number") == "SUPEFT0104":
            r["Check Number"] = "SUPPAPER77"        # EMA posted the reversal against the paper payment
    load(store, lg, tmp_path, rows, ar)
    run(store, today="2026-09-05")
    assert [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk)] == [("post_backed_out", 5885)], said(store, tk)
    s = summary(store)
    assert (s["offset_n"], s["offset_cents"], s["over_n"], s["over_cents"]) == (0, 0, 1, 1554), s


def test_a_payment_again_of_the_reversed_unit_is_offset_by_the_reversal_ema_never_posted(world, tmp_path):
    """Control: 45 days after that reversal the supplement paid the second unit again on an 835, and EMA posted neither the
    reversal nor the new payment: EMA still holds the paper payment, which stands for the new one, so the new payment
    has nothing to post (its shortfall and the reversal's over-posting are one story, and offset). The day-31 payment,
    nearer the reversal than the new one, is never offset by it: still the $58.85 a person backed out."""
    store, lg = world
    tk, rows, ar = _unit_two(store, reversal_posted=False, rev_on=D(2026, 5, 13), repaid_on=D(2026, 6, 27))
    load(store, lg, tmp_path, rows, ar)
    run(store, today="2026-09-05")
    assert [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk)] == [("post_backed_out", 5885)], said(store, tk)
    again = [f for f in unposted(store) if f["transaction_key"] != tk]
    assert [f for f in again if f["status"] in ("open", "in_progress") and f["work_state"] in ("work_now", "waiting")] == [], \
        [(f["title"], f["shortfall_cents"], f["state_rule"]) for f in again]
    s = summary(store)
    assert (s["offset_n"], s["offset_cents"], s["over_n"], s["over_cents"]) == (1, 1554, 1, 1554), s


@pytest.mark.parametrize("under", ["paper_number", "own_number"])
def test_a_reversal_whose_original_835_is_on_file_is_never_this_payments(world, tmp_path, under):
    """The review of 11 Dec 2026 (the gate no test held): the supplement's second-unit payment is an 835 on file (8 days
    before the reversal), and EMA posted its $15.54 under its number for the supplement's paper checks. Read as an ordinary
    reversal, the pair stayed in the day-31 payment's story on one side only: EMA's posting of that 835's money counted as
    the day-31 payment's money posted under another number, while its reversal (posted under the reversal's own number)
    did not, and the item was $43.31 where a person backed $58.85 out. That 835 and its reversal are another payment's
    story on both sides, as when the 835 is not on file: the item is the $58.85, and the step names the 835 on file.
    Control: EMA posted that 835 under its own number; the pair is read as before, with the same $58.85."""
    store, lg = world
    tk, rows, ar = _unit_two(store)
    remit(store, trace="SUPEFT0096", paid_on="2026-06-06", payer=SUPP,
          claims=[{"pcn": F.claim_id(1), "status": "2", "lines": [ln("17262", 130, 15.54, [("OA", "23", 114.46)])]}])
    if under == "own_number":
        for r in rows:
            if r.get("Check Number") == "SUPPAPER77":
                r["Check Number"] = "SUPEFT0096"
    load(store, lg, tmp_path, rows, ar)
    run(store, today="2026-09-05")
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_backed_out", 5885)], said(store, tk)
    ev = json.loads(got[0]["evidence"])
    assert "elsewhere_cents" not in ev, ev
    if under == "own_number":
        assert "unfiled_reversals" not in ev, ev
        return
    assert ev["unfiled_reversals"] == [{"date": "2026-06-14", "cents": 1554, "codes": ["17262"], "posted": "2026-06-06",
                                         "reversal_posted": True, "on_file": "2026-06-06"}], ev
    d = _drawer(store, got[0], "2026-09-05")
    for words in ("Separately", "its 835 of Jun 6, 2026", "under another number", "post the $58.85 again"):
        assert words in d["text"], (words, d["text"])
    assert ec.payment_shortfalls(store.conn, [{"tk": tk, "paid_on": "2026-04-02"}]) == {tk: 5885}


def test_a_reversal_ema_took_from_this_payment_with_no_paper_payment_is_read_as_before(world, tmp_path):
    """Control: the supplement's reversal took $26.31 of the 17262, no paper payment of that amount is in EMA, and EMA took
    the $26.31 back under the day-31 check itself. EMA holds no other payment the reversal could have undone, so the rule
    leaves it read as before: the payer's word on this payment, whose $48.08 EMA holds, nothing to post (setting the
    reversal aside would list $26.31)."""
    store, lg = world
    tk, rows, ar = _unit_two(store, paper=False, partial_back=True, back_out=False, unit2=26.31)
    load(store, lg, tmp_path, rows, ar)
    run(store, today="2026-09-05")
    assert listed(store, tk) == [], said(store, tk)


def test_a_reversal_of_this_very_payment_is_its_payers_word_though_ema_filed_it_on_paper(world, tmp_path):
    """The review of 12 Dec 2026 (a gate no test held): a payment paid two claims, $220 and $60. EMA posted the $220 under
    the payment's number and the $60 under a paper number no 835 carries (beside another patient's paper payment). Six
    weeks later the payer's 835 reversed that $60 claim, and EMA never posted the reversal. The reversal undid this very
    payment: the payer's word on it, never another payment's story, so nothing is left to post. Read as another payment's,
    the claim-by-claim reading set the reversal and EMA's $60 aside and found $60 missing that the payer took back: on the
    list, detection's ledger still took the reversal from the payment, but the reading the weekly self-audit asks for
    (payment_shortfalls, with no such ledger) said $60."""
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99214", 300, 220, [("CO", "45", 80)])]},
                       {"pcn": F.claim_id(2), "lines": [ln("17262", 130, 60, [("CO", "45", 70)])]}])
    remit(store, trace=F.check_no(2), paid_on="2026-05-01", deposit=0, plb=[("WO", "DEFERRED", -60)],
          claims=[{"pcn": F.claim_id(2), "status": "22", "lines": [ln("17262", -130, -60, [("CO", "45", -70)])]}])
    rows = [charge(F.link_no(1), cpt="99214", amount=300), charge(F.link_no(2), cpt="17262", amount=130),
            pay(F.link_no(1), F.check_no(1), 220, cpt="99214", posted=D(2026, 3, 23)),
            pay(F.link_no(2), "LOCKBOX77", 60, cpt="17262", posted=D(2026, 3, 23)),
            charge(F.link_no(3), cpt="99212", amount=90, patient=1),
            pay(F.link_no(3), "LOCKBOX77", 45, cpt="99212", patient=1, posted=D(2026, 3, 23)), later(posted=D(2026, 6, 28))]
    load(store, lg, tmp_path, rows, pairs(1, 2))
    run(store, today="2026-07-01")
    assert listed(store, tk) == [], said(store, tk)
    s = summary(store)
    assert (s["accounted_n"], s["accounted_cents"], s["n"]) == (1, 6000, 0), s
    assert ec.payment_shortfalls(store.conn, [{"tk": tk, "paid_on": "2026-03-20"}]) == {tk: 0}


def test_an_835_on_file_set_aside_with_its_reversal_is_out_of_the_claims_final_word(world, tmp_path):
    """The review of 12 Dec 2026 (the other gate no test held): the second-unit payment is an 835 on file ($26.31), EMA
    posted it under its paper number and the supplement's 835 reversed it, as above. The supplement then reprocessed the
    day-31 payment: it reversed all four lines and paid again without the 17262, $43.31, and EMA posted both. EMA had
    filed two of the day-31 lines under another paper number (beside another patient's payment), so the day-31 check reads
    $30.65 short. The claim's final word is $43.31 and EMA holds it: nothing to post. The 835 on file is set aside with
    its reversal on both sides: left in, its $26.31 counted in the final word while its reversal did not, and the item
    read 'Post the rest', $26.31 short."""
    store, lg = world
    tk, rows, ar = _unit_two(store, back_out=False, unit2=26.31)
    remit(store, trace="SUPEFT0096", paid_on="2026-06-06", payer=SUPP,
          claims=[{"pcn": F.claim_id(1), "status": "2", "lines": [ln("17262", 130, 26.31, [("OA", "23", 103.69)])]}])
    for r in rows:
        if r.get("Check Number") == "SUPEFT0031" and r.get("CPT/Product") in ("99214", "17110"):
            r["Check Number"] = "SUPPAPER78"        # two of the day-31 lines, filed under a paper number
    sup = SUPP_WHO["secondary"]
    rows += [charge(F.link_no(3), cpt="99212", amount=90, patient=1),
             pay(F.link_no(3), "SUPPAPER78", 45, cpt="99212", patient=1, posted=D(2026, 4, 5), payer=sup)]
    remit(store, trace="SUPEFT0150", paid_on="2026-07-20", payer=SUPP, deposit=0, plb=[("WO", "DEFERRED", -31.08)],
          claims=[{"pcn": F.claim_id(1), "status": "22",
                   "lines": [ln(c, -a, -v, [("OA", "23", -round(a - v, 2))]) for c, a, v in FOUR]},
                  {"pcn": F.claim_id(1), "status": "2",
                   "lines": [ln(c, a, 0 if c == "17262" else v, [("OA", "23", a if c == "17262" else round(a - v, 2))])
                             for c, a, v in FOUR]}])
    rows += [pay(F.link_no(1), "SUPEFT0150", -v, cpt=c, posted=D(2026, 7, 23), payer=sup, **SUPP_WHO) for c, _a, v in FOUR]
    rows += [pay(F.link_no(1), "SUPEFT0150", v, cpt=c, posted=D(2026, 7, 23), payer=sup, **SUPP_WHO)
             for c, _a, v in FOUR if c != "17262"]
    load(store, lg, tmp_path, rows, ar)
    run(store, today="2026-09-05")
    assert listed(store, tk) == [], said(store, tk)
    s = summary(store)
    assert (s["accounted_n"], s["accounted_cents"], s["short_n"], s["n"]) == (1, 3065, 0, 0), s
    assert ec.payment_shortfalls(store.conn, [{"tk": tk, "paid_on": "2026-04-02"}]) == {tk: 0}


# ------------------------------------- 6. a payment a person backed out of EMA names its claim and asks for a check first
HARBOR = "HARBOR TEST HEALTH"
HAR = "Harbor Test Health"
HAR_SECOND = {"primary": P["medicare"], "secondary": HAR}


def _harbor(store, *, never_posted_2=False):
    """Days from the visit (day 0). Medicare paid claim 3's 88312 on day 33 ($171.20), leaving $42.80 on the patient.
    Harbor's 835 of day 50 paid three claims, $326.25: claims 1 and 2 (other patients) as their first payer, $96.00 and
    $187.45, and claim 3's $42.80 as its second payer. EMA posted all three under Harbor's check on day 53 (with
    `never_posted_2`, not claim 2), and on day 240 a person posted -$42.80 under that same check on claim 3. No 835 of
    Harbor took it back, and EMA shows claim 3's $42.80 open. Returns Harbor's payment key, EMA's rows and the A/R pairs."""
    remit(store, trace="MCR0000033", paid_on="2026-04-04", payer="MEDICARE OF KENTUCKY",
          claims=[{"pcn": F.claim_id(3), "status": "1", "lines": [ln("88312", 300, 171.20, [("PR", "2", 42.80), ("CO", "45", 86.00)])]}])
    l1, f1 = F.x12_name(1)
    l2, f2 = F.x12_name(2)
    tk = remit(store, trace=F.check_no(1), paid_on="2026-04-21", payer=HARBOR,
               claims=[{"pcn": F.claim_id(1), "last": l1, "first": f1, "lines": [ln("99213", 150, 96, [("CO", "45", 54)])]},
                       {"pcn": F.claim_id(2), "last": l2, "first": f2, "lines": [ln("99214", 300, 187.45, [("CO", "45", 112.55)])]},
                       {"pcn": F.claim_id(3), "status": "2", "lines": [ln("88312", 300, 42.80, [("OA", "23", 257.20)])]}])
    rows = [charge(F.link_no(1), patient=1, primary=HAR), charge(F.link_no(2), cpt="99214", amount=300, patient=2, primary=HAR,
                                                                 status="Payment Pending"),
            charge(F.link_no(3), cpt="88312", amount=300, status="Payment Pending", **HAR_SECOND),
            pay(F.link_no(3), "MCR0000033", 171.20, cpt="88312", posted=D(2026, 4, 6), payer=P["medicare"], contractual=86.00, **HAR_SECOND),
            pay(F.link_no(1), F.check_no(1), 96, posted=D(2026, 4, 24), payer=HAR, patient=1, primary=HAR),
            pay(F.link_no(3), F.check_no(1), 42.80, cpt="88312", posted=D(2026, 4, 24), payer=HAR, **HAR_SECOND),
            pay(F.link_no(3), F.check_no(1), -42.80, cpt="88312", posted=D(2026, 10, 28), payer=HAR, **HAR_SECOND),
            later(posted=D(2026, 11, 5))]
    if not never_posted_2:
        rows.append(pay(F.link_no(2), F.check_no(1), 187.45, cpt="99214", posted=D(2026, 4, 24), payer=HAR, patient=2, primary=HAR))
    return tk, rows, pairs(1, patient=1) + pairs(2, patient=2) + pairs(3)


def _drawer(store, f, today):
    """What the biller reads: the drawer's sentence, the next step (action and steps), its route and amount, and the kind
    of work the lists file it under."""
    from remitwatch import insights, story
    ex = story.explain(store.conn, f["finding_id"], today=today)
    nxt = ex["next_step"]
    return {"sentence": ex["verdict"]["sentence"], "text": " ".join([nxt["action"]] + list(nxt["steps"])), "route": nxt["route"],
            "expected": nxt["expected_cents"], "kind": insights.work_type(f["signal"], f["actionable"], f["carc"], f["state_rule"]),
            "buttons": nxt["buttons"]}


def test_a_payment_a_person_backed_out_names_the_claim_and_says_to_check_for_a_refund(world, tmp_path):
    """The judge's item, in invented figures: Harbor's check was posted in full and a person later reversed claim 3's
    $42.80 under it, with no 835 behind the reversal. It read 'EMA posted less than the remittance paid: find which claims
    are missing and post them'. The item now names the claim, the day EMA posted it and the day it was reversed, and asks
    for a check first: if no refund went to Harbor, post it again; if Harbor was refunded, ask it to reprocess with
    Medicare's newest answer. The list and the drawer show the same $42.80, under Check first."""
    store, lg = world
    tk, rows, ar = _harbor(store)
    load(store, lg, tmp_path, rows, ar)
    run(store, today="2026-11-10")
    got = listed(store, tk)
    assert [(f["state_rule"], f["work_state"], f["shortfall_cents"]) for f in got] == [("post_backed_out", "work_now", 4280)], said(store, tk)
    ev = json.loads(got[0]["evidence"])
    assert [(m["claim"], m["how"], m["cents"], m["posted_on"], m["backed_out_on"]) for m in ev["missing_claims"]] == \
        [(F.claim_id(3), "backed_out", 4280, "2026-04-24", "2026-10-28")], ev
    d = _drawer(store, got[0], "2026-11-10")
    assert (d["route"], d["expected"], d["kind"]) == ("decide", 4280, "check"), d
    for words in (F.claim_id(3), "88312", "Apr 24, 2026", "Oct 28, 2026", "$42.80", "no 835", "refund", "post the $42.80 again",
                  "reprocess", "Medicare", "Apr 4, 2026"):
        assert words in d["text"], (words, d["text"])
    assert "a person reversed $42.80" in d["sentence"] and F.claim_id(3) in d["sentence"], d["sentence"]
    assert "mark_posted" in d["buttons"] and "let_go" not in d["buttons"], d["buttons"]


def test_one_claim_backed_out_of_a_many_claim_payment_is_named(world, tmp_path):
    """The judge's second item, in invented figures: a supplement's check paid twelve claims, EMA posted them all, and a
    person later reversed both lines of one claim (99212 and 17110, $40.65) under the same check. The supplement answered
    that claim again weeks later paying nothing as a duplicate (OA-18), which takes nothing back. The item names that one
    claim and its two codes, never 'find which claims are missing' on a twelve-claim check."""
    store, lg = world
    sup, who = "Supplement Test Life", {"primary": P["medicare"], "secondary": "Supplement Test Life"}
    remit(store, trace="MCR0000023", paid_on="2026-03-25", payer="MEDICARE OF KENTUCKY",
          claims=[{"pcn": F.claim_id(7), "status": "1", "lines": [ln("99212", 120, 50.84, [("PR", "2", 12.71), ("CO", "45", 56.45)]),
                                                                   ln("17110", 200, 111.76, [("PR", "2", 27.94), ("CO", "45", 60.30)])]}])
    others = [n for n in range(1, 13) if n != 7]
    tk = remit(store, trace=F.check_no(1), paid_on="2026-04-15", payer="SUPPLEMENT TEST LIFE",
               claims=[{"pcn": F.claim_id(n), "status": "2", "lines": [ln("99212", 120, 20 + n, [("OA", "23", 100 - n)])]} for n in others]
               + [{"pcn": F.claim_id(7), "status": "2", "lines": [ln("99212", 120, 12.71, [("OA", "23", 107.29)]),
                                                                   ln("17110", 200, 27.94, [("OA", "23", 172.06)])]}])
    remit(store, trace=F.check_no(2), paid_on="2026-05-12", payer="SUPPLEMENT TEST LIFE",
          claims=[{"pcn": F.claim_id(7), "status": "2", "lines": [ln("99212", 120, 0, [("OA", "18", 120)]), ln("17110", 200, 0, [("OA", "18", 200)])]}])
    rows = [charge(F.link_no(n), cpt="99212", amount=120, **who) for n in others]
    rows += [pay(F.link_no(n), F.check_no(1), 20 + n, cpt="99212", posted=D(2026, 4, 17), payer=sup, **who) for n in others]
    rows += [charge(F.link_no(7), cpt="99212", amount=120, status="Payment Pending", **who),
             charge(F.link_no(7), cpt="17110", amount=200, status="Payment Pending", **who),
             pay(F.link_no(7), "MCR0000023", 50.84, cpt="99212", posted=D(2026, 3, 27), payer=P["medicare"], contractual=56.45, **who),
             pay(F.link_no(7), "MCR0000023", 111.76, cpt="17110", posted=D(2026, 3, 27), payer=P["medicare"], contractual=60.30, **who),
             pay(F.link_no(7), F.check_no(1), 12.71, cpt="99212", posted=D(2026, 4, 17), payer=sup, **who),
             pay(F.link_no(7), F.check_no(1), 27.94, cpt="17110", posted=D(2026, 4, 17), payer=sup, **who),
             pay(F.link_no(7), F.check_no(1), -12.71, cpt="99212", posted=D(2026, 8, 4), payer=sup, **who),
             pay(F.link_no(7), F.check_no(1), -27.94, cpt="17110", posted=D(2026, 8, 4), payer=sup, **who),
             later(posted=D(2026, 8, 15))]
    load(store, lg, tmp_path, rows, [p for n in range(1, 13) for p in pairs(n)])
    run(store, today="2026-08-20")
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_backed_out", 4065)], said(store, tk)
    d = _drawer(store, got[0], "2026-08-20")
    for words in (F.claim_id(7), "99212", "17110", "Aug 4, 2026", "$40.65"):
        assert words in d["text"], (words, d["text"])
    assert "find which claims" not in d["text"].lower(), d["text"]
    assert not [n for n in others if F.claim_id(n) in d["text"]], d["text"]


def test_a_back_out_beside_a_claim_ema_over_posted_never_says_to_post_it_all_again(world, tmp_path):
    """The review of 11 Dec 2026: Harbor's check, with $10 more posted on claim 1 than the $96 it paid there (EMA holds
    $106). The item is the check's $32.80, rightly, but claim 3's step said to 'post the $42.80 again' while a later step
    said $10 of it sat on claim 1 and only $32.80 was left to post: doing both would over-post the check. The back-out's
    step now says the claim lacks its $42.80, and points to the step that says what to move and what is left to post."""
    store, lg = world
    tk, rows, ar = _harbor(store)
    rows.append(pay(F.link_no(1), F.check_no(1), 10, posted=D(2026, 4, 25), payer=HAR, patient=1, primary=HAR))
    load(store, lg, tmp_path, rows, ar)
    run(store, today="2026-11-10")
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_payment", 3280)], said(store, tk)
    d = _drawer(store, got[0], "2026-11-10")
    assert d["expected"] == 3280, d
    assert "post the $42.80 again" not in d["text"], d["text"]
    for words in (F.claim_id(3), "refund", "lacks its $42.80", "the step below", "$10.00", F.claim_id(1),
                  "Only $32.80 is left to post"):
        assert words in d["text"], (words, d["text"])


def test_a_claim_backed_out_beside_a_claim_never_posted_stays_a_payment_to_post_naming_both(world, tmp_path):
    """Control: on the same check EMA also never posted claim 2 ($187.45). That money is simply to post: the item stays
    'Post the payment' for both claims' $230.25, and names each claim with its own step (post claim 2; check claim 3's
    reversal first)."""
    store, lg = world
    tk, rows, ar = _harbor(store, never_posted_2=True)
    load(store, lg, tmp_path, rows, ar)
    run(store, today="2026-11-10")
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_payment", 23025)], said(store, tk)
    d = _drawer(store, got[0], "2026-11-10")
    assert (d["route"], d["kind"], d["expected"]) == ("post", "post", 23025), d
    for words in (F.claim_id(2), "$187.45", F.claim_id(3), "Oct 28, 2026", "refund"):
        assert words in d["text"], (words, d["text"])
    assert F.claim_id(1) not in d["text"], d["text"]


def test_a_payers_newer_word_on_the_claim_is_never_named_a_persons_back_out(world, tmp_path):
    """Control: the payer paid claim 1 $100 under check 1, and its 835 of 20 days later answered the claim again paying
    nothing, $60 of it 'paid before' (CO-B13 at the claim): the payer's word now values the claim at $60. EMA posted the $100
    and $70 came off under check 1. The payer did not keep all it paid, so the $30 EMA lacks is never named a person's
    back-out with 'no 835 took it back': it stays a payment to post, naming the claim."""
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 100, [("CO", "45", 50)])]}])
    remit(store, trace=F.check_no(2), paid_on="2026-04-09",
          claims=[{"pcn": F.claim_id(1), "paid": 0, "claim_adj": [("CO", "B13", 60)], "lines": [ln("99213", 150, 60, [("CO", "45", 90)])]}])
    rows = [charge(F.link_no(1), status="Payment Pending"), pay(F.link_no(1), F.check_no(1), 100, posted=D(2026, 3, 23)),
            pay(F.link_no(1), F.check_no(1), -70, posted=D(2026, 4, 20)), later()]
    load(store, lg, tmp_path, rows, pairs(1))
    run(store)
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_payment", 3000)], said(store, tk)
    d = _drawer(store, got[0], "2026-05-03")
    assert F.claim_id(1) in d["text"] and "No 835" not in d["text"], d["text"]


def test_a_payment_ema_posted_short_names_the_claim_it_lacks(world, tmp_path):
    """Control (the guard's 'only the claims EMA is missing'): EMA posted claim 1 and nothing of claim 2. The item is still
    claim 2's $120.00 to post, and its step now names claim 2."""
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 45.68, [("CO", "45", 104.32)])]},
                       {"pcn": F.claim_id(2), "lines": [ln("99214", 220, 120, [("CO", "45", 100)])]}])
    rows = [charge(F.link_no(1)), charge(F.link_no(2), cpt="99214", amount=220, status="Payment Pending"),
            pay(F.link_no(1), F.check_no(1), 45.68), later()]
    load(store, lg, tmp_path, rows, pairs(1, 2))
    run(store)
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_payment", 12000)], said(store, tk)
    d = _drawer(store, got[0], "2026-05-03")
    assert F.claim_id(2) in d["text"] and "99214" in d["text"] and F.claim_id(1) not in d["text"], d["text"]
    assert d["expected"] == 12000


def test_a_claim_short_beside_another_claim_ema_over_posted_on_the_same_check_says_to_move_it(world, tmp_path):
    """One check pays claim 1 $185 and claim 2 $45; EMA posted $95 on claim 1 and $72 on claim 2 under it. The item is the
    check's $63 short, rightly, but its step said to post claim 1's $90 under the trace and that 'EMA holds $27.00 of it
    under another check near this one': false (offset_cents is 0), and posting $90 would over-post the check. The $27 sits
    on claim 2 of this check: the step says so, to move it, and that $63 is left to post."""
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99214", 300, 185, [("CO", "45", 115)])]},
                       {"pcn": F.claim_id(2), "lines": [ln("99213", 150, 45, [("CO", "45", 105)])]}])
    rows = [charge(F.link_no(1), cpt="99214", amount=300, status="Payment Pending"), charge(F.link_no(2)),
            pay(F.link_no(1), F.check_no(1), 95, cpt="99214"), pay(F.link_no(2), F.check_no(1), 72), later()]
    load(store, lg, tmp_path, rows, pairs(1, 2))
    run(store)
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_payment", 6300)], said(store, tk)
    assert json.loads(got[0]["evidence"])["offset_cents"] == 0
    d = _drawer(store, got[0], "2026-05-03")
    assert "another check" not in d["text"] and "post $90.00" not in d["text"], d["text"]
    for words in (F.claim_id(1), "$90.00", F.claim_id(2), "$27.00", "this same check", "move", "$63.00"):
        assert words in d["text"], (words, d["text"])
    assert d["expected"] == 6300


def test_a_claim_offset_by_another_check_of_the_payer_still_says_so(world, tmp_path):
    """Control: check 1 pays claim 1 $220 and EMA posted $120 of it under check 1; check 2, 13 days later, pays claim 2 $100
    and EMA posted $130 under it, $30 of that on claim 1. The two are one story (the offset): $70 is left to post. The step
    says EMA holds the $30 under another check of the payer near this one, never on this check."""
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99214", 300, 220, [("CO", "45", 80)])]}])
    remit(store, trace=F.check_no(2), paid_on="2026-04-02",
          claims=[{"pcn": F.claim_id(2), "lines": [ln("99213", 150, 100, [("CO", "45", 50)])]}])
    rows = [charge(F.link_no(1), cpt="99214", amount=300, status="Payment Pending"), charge(F.link_no(2)),
            pay(F.link_no(1), F.check_no(1), 120, cpt="99214", posted=D(2026, 3, 23)),
            pay(F.link_no(2), F.check_no(2), 100, posted=D(2026, 4, 4)),
            pay(F.link_no(1), F.check_no(2), 30, cpt="99214", posted=D(2026, 4, 4)), later()]
    load(store, lg, tmp_path, rows, pairs(1, 2))
    run(store)
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_payment", 7000)], said(store, tk)
    assert json.loads(got[0]["evidence"])["offset_cents"] == 3000
    d = _drawer(store, got[0], "2026-05-03")
    for words in ("$100.00", "$30.00", "under another check", "$70.00"):
        assert words in d["text"], (words, d["text"])
    assert "this same check" not in d["text"], d["text"]


def test_a_back_out_beside_a_reversal_of_another_payment_says_so(world, tmp_path):
    """The judge's fourth item, worded: the supplement's day-31 payment was posted in full and a person backed $58.85 of it
    out under its own check; its day-104 reversal undid a paper payment EMA posted on day 96, not this one. The step asks
    for the refund check on the $58.85, and says apart that the $15.54 reversal is that other payment's, now unpaid."""
    store, lg = world
    tk, rows, ar = _unit_two(store)
    load(store, lg, tmp_path, rows, ar)
    run(store, today="2026-09-05")
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_backed_out", 5885)], said(store, tk)
    d = _drawer(store, got[0], "2026-09-05")
    for words in ("Aug 19, 2026", "$58.85", "Separately", "Jun 14, 2026", "$15.54", "17262", "Jun 6, 2026"):
        assert words in d["text"], (words, d["text"])
    assert "EMA has not posted that reversal" not in d["text"], d["text"]      # it did, under the reversal's own check


# ------------------------------------------- 7. a claim whose EMA charge was voided asks for a decision, never "post it"
LAKE = "Lakeside Test Health"
VOID_WHO = {"primary": P["medicare"], "secondary": LAKE}


def _voided(store, *, voided=True, second=True):
    """Days from the visit (day 0). Medicare's 835 of day 56 paid two claims: claim 1 ($80.00), which EMA posted under its
    check, and claim 3 (another patient's 88307, charge $410.00, paid $289.36, $72.34 left on the patient), whose claim id
    is in no EMA report, so no EMA claim is on file for it. EMA charged that patient's 88307 of the same day on day 37 and,
    with `voided`, voided it on day 44 (Inactive/Voided); without, the charge stands at another amount. With `second`,
    Lakeside paid claim 3's $72.34 as its second payer on day 67. Returns Medicare's payment key, EMA's rows and the A/R
    pairs."""
    l3, f3 = F.x12_name(2)
    tk = remit(store, trace=F.check_no(1), paid_on="2026-04-27", payer="MEDICARE OF KENTUCKY",
               claims=[{"pcn": F.claim_id(1), "status": "1", "lines": [ln("99213", 150, 80, [("PR", "2", 20), ("CO", "45", 50)])]},
                       {"pcn": F.claim_id(3), "status": "19", "last": l3, "first": f3,
                        "lines": [ln("88307", 410, 289.36, [("PR", "2", 72.34), ("CO", "45", 48.30)])]}])
    if second:
        remit(store, trace="LAKE000067", paid_on="2026-05-08", payer="LAKESIDE TEST HEALTH",
              claims=[{"pcn": F.claim_id(3), "status": "2", "last": l3, "first": f3,
                       "lines": [ln("88307", 410, 72.34, [("OA", "23", 337.66)])]}])
    status = "Inactive/Voided" if voided else "Payment Pending"
    rows = [charge(F.link_no(1), **VOID_WHO), pay(F.link_no(1), F.check_no(1), 80, posted=D(2026, 4, 29), payer=P["medicare"], **VOID_WHO),
            charge(F.link_no(3), cpt="88307", amount=410 if voided else 495, patient=2, posted=D(2026, 4, 8), status=status, **VOID_WHO)]
    if voided:
        rows.append(F.production_row(link=F.link_no(3), cpt="88307", charges=-410, patient=2, svc=D(2026, 3, 2),
                                     posted=D(2026, 4, 15), status="Inactive/Voided", **VOID_WHO))
    rows.append(later(posted=D(2026, 6, 1)))
    return tk, rows, pairs(1)


def test_a_claim_whose_ema_charge_was_voided_asks_for_a_decision(world, tmp_path):
    """The judge's item, in invented figures: Medicare's check was posted except one claim, whose claim id no EMA report
    holds; EMA had charged that patient's 88307 of the day and voided it. It read 'find which claims are missing and post
    them', with nothing in EMA to post to. The item now names the claim and the voided charge, and asks for a decision:
    reinstate the charge and post the payments (Medicare's and Lakeside's), or refund both. The list and the drawer show
    Medicare's $289.36, under Check first."""
    store, lg = world
    tk, rows, ar = _voided(store)
    load(store, lg, tmp_path, rows, ar)
    run(store, today="2026-06-05")
    got = listed(store, tk)
    assert [(f["state_rule"], f["work_state"], f["shortfall_cents"]) for f in got] == [("post_charge_voided", "work_now", 28936)], said(store, tk)
    ev = json.loads(got[0]["evidence"])
    m = ev["missing_claims"][0]
    assert (m["claim"], m["how"], m["ema_claim"], m["charged_on"], m["last_posted"]) == \
        (F.claim_id(3), "voided", F.link_no(3), "2026-04-08", "2026-04-15"), m
    assert m["others"] == [{"payer": "LAKESIDE TEST HEALTH", "date": "2026-05-08", "cents": 7234}], m
    d = _drawer(store, got[0], "2026-06-05")
    assert (d["route"], d["expected"], d["kind"]) == ("decide", 28936, "check"), d
    for words in (F.claim_id(3), "88307", "voided", "reinstate", "refund", "$72.34", "May 8, 2026", "both payments", LAKE):
        assert words in d["text"], (words, d["text"])
    assert "voided" in d["sentence"], d["sentence"]


def test_a_voided_charge_with_no_second_payer_names_one_payment(world, tmp_path):
    """The same with no second payer on file: the decision names Medicare's payment alone."""
    store, lg = world
    tk, rows, ar = _voided(store, second=False)
    load(store, lg, tmp_path, rows, ar)
    run(store, today="2026-06-05")
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_charge_voided", 28936)], said(store, tk)
    d = _drawer(store, got[0], "2026-06-05")
    assert "the payment" in d["text"] and "both payments" not in d["text"], d["text"]


def test_a_claim_with_no_ema_claim_and_a_charge_still_standing_stays_a_payment_to_post(world, tmp_path):
    """Control: EMA's charge of that patient's 88307 of the day stands (not voided; at another amount, so the claim is not
    matched to it). Nothing says the service was taken back: the item stays 'Post the payment', naming the claim."""
    store, lg = world
    tk, rows, ar = _voided(store, voided=False)
    load(store, lg, tmp_path, rows, ar)
    run(store, today="2026-06-05")
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_payment", 28936)], said(store, tk)
    d = _drawer(store, got[0], "2026-06-05")
    assert d["route"] == "post" and F.claim_id(3) in d["text"] and "voided" not in d["text"], d["text"]


# --------------------------------------- the release review of 14 Dec 2026: the figures of a payment EMA posted short
@pytest.mark.parametrize("dollars, total", [(35, "$240.00"), (-35, "$170.00")], ids=["bonus", "bonus_taken_back"])
def test_a_check_posted_short_beside_a_bonus_names_the_bonus_in_what_the_835_paid(world, tmp_path, dollars, total):
    """The fund's check pays claim 1 $140 and claim 2 $65, and its $35 bonus beside them (or takes $35 of an earlier bonus
    back). EMA posted claim 1's $140 under it. The item is claim 2's $65, rightly. But the drawer and the step said 'The
    835 paid $205.00', the claims' money alone, and never named the bonus: the biller opening the remittance sees its
    total and cannot reconcile the two. They now give the 835's total and its parts: the claims' $205 and the bonus, which
    EMA does not post to a claim; $205 less EMA's $140 is the $65 short."""
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20", payer=FUND,
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99214", 220, 140, [("CO", "45", 80)])]},
                       {"pcn": F.claim_id(2), "lines": [ln("99213", 150, 65, [("CO", "45", 85)])]}, bonus("QUALITYBONUS", dollars)])
    rows = [charge(F.link_no(1), cpt="99214", amount=220), charge(F.link_no(2), status="Payment Pending"),
            pay(F.link_no(1), F.check_no(1), 140, cpt="99214"), later()]
    load(store, lg, tmp_path, rows, pairs(1, 2))
    run(store)
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_payment", 6500)], said(store, tk)
    d = _drawer(store, got[0], "2026-05-03")
    for said_ in (d["sentence"], d["text"]):
        for words in (total, "$205.00 on its claims", "bonus", "$35.00", "does not post to a claim", "$140.00", "$65.00 short"):
            assert words in said_, (words, said_)


def _taken_back_since(store):
    """The payer paid claim 1 $300 and claim 2 $200 under check 1; its 835 of three weeks later reversed claim 2's $200.
    EMA posted $150 of claim 1 under check 1. Returns check 1's key and EMA's rows."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99214", 400, 300, [("CO", "45", 100)])]},
                       {"pcn": F.claim_id(2), "lines": [ln("99213", 300, 200, [("CO", "45", 100)])]}])
    remit(store, trace=F.check_no(5), paid_on="2026-04-10",
          claims=[{"pcn": F.claim_id(2), "status": "22", "lines": [ln("99213", -300, -200, [("CO", "45", -100)])]}])
    return tk, [charge(F.link_no(1), cpt="99214", amount=400), charge(F.link_no(2), amount=300, status="Payment Pending"),
                pay(F.link_no(1), F.check_no(1), 150, cpt="99214"), later()]


def _offset_by_another_check(store):
    """Check 1 pays claim 1 $220 and EMA posted $120 of it under check 1; check 2 pays claim 2 $100 and EMA posted $130
    under it, $30 of that on claim 1 (the offset). Returns check 1's key and EMA's rows."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99214", 300, 220, [("CO", "45", 80)])]}])
    remit(store, trace=F.check_no(2), paid_on="2026-04-02",
          claims=[{"pcn": F.claim_id(2), "lines": [ln("99213", 150, 100, [("CO", "45", 50)])]}])
    return tk, [charge(F.link_no(1), cpt="99214", amount=300, status="Payment Pending"), charge(F.link_no(2)),
                pay(F.link_no(1), F.check_no(1), 120, cpt="99214", posted=D(2026, 3, 23)),
                pay(F.link_no(2), F.check_no(2), 100, posted=D(2026, 4, 4)),
                pay(F.link_no(1), F.check_no(2), 30, cpt="99214", posted=D(2026, 4, 4)), later()]


@pytest.mark.parametrize("build, short, words", [
    (_taken_back_since, 15000, ("$500.00", "$150.00 under it", "$350.00 less", "$200.00", "taken back", "$150.00 short")),
    (_offset_by_another_check, 7000, ("$220.00", "$120.00 under it", "$100.00 less", "$30.00", "under another check",
                                      "$70.00 short"))], ids=["taken_back", "offset"])
def test_a_check_posted_short_says_what_explains_the_rest_of_the_difference(world, tmp_path, build, short, words):
    """The payer paid $500 under check 1 and took $200 of it back since; EMA holds $150 under the check. The item is $150,
    rightly, but the drawer and the step said 'paid $500.00, EMA holds $150.00: $150.00 short': a biller checking by hand
    gets $350 and cannot see where $200 went. They now say what explains the rest of the difference, from the item's own
    evidence (what the claims explain, and what EMA holds under another check of the payer), so the figures reconcile to
    the cent."""
    store, lg = world
    tk, rows = build(store)
    load(store, lg, tmp_path, rows, pairs(1, 2))
    run(store)
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_payment", short)], said(store, tk)
    d = _drawer(store, got[0], "2026-05-03")
    for said_ in (d["sentence"], d["text"]):
        for w in words:
            assert w in said_, (w, said_)


def test_the_difference_names_each_part_only_when_the_parts_add_up():
    """What the claims explain is named part by part with its dollars when the parts come to the whole; else by name only.
    Evidence whose figures do not add up (an older item) keeps the words it had: never a sum that does not reconcile."""
    from remitwatch import story
    f = {"shortfall_cents": 4000}
    ev = {"claim_paid_cents": 30000, "ema_posted_cents": 20000, "claims_explained_cents": 5000, "taken_back_cents": 3000,
          "fee_cents": 2000, "offset_cents": 1000}
    assert story._short_gap(f, ev, "Test Payer") == (
        ", $100.00 less. Of that, $50.00 is not money to post ($30.00 taken back by the payer since; $20.00 the payment's own "
        "fee), and EMA holds $10.00 under another check of Test Payer near this one: $40.00 short.")
    assert "(taken back by the payer since; the payment's own fee)" in story._short_gap(f, dict(ev, fee_cents=1500), "Test Payer")
    assert story._short_gap(f, dict(ev, offset_cents=0), "Test Payer") is None
    assert story._short_gap(f, {"claim_paid_cents": 30000, "ema_posted_cents": 26000}, "Test Payer") is None


def test_a_payment_ema_never_posted_for_a_voided_charge_never_says_post_it(world, tmp_path):
    """The release review of 14 Dec 2026. Medicare's 835 pays one claim's 88307 $289.36; no EMA check carries its trace, and
    EMA's only charge for that patient's 88307 of the day was voided. The item is rightly a decision (post_charge_voided,
    Check first), but its hint, shown in the row's tooltip and in the drawer as "RemitWatch's hint", still said to post the
    payment under this trace, and the drawer said only 'The 835 paid $289.36 , but EMA never posted it.' The hint and the
    drawer now say what the step says: EMA voided the charge, so decide first."""
    store, lg = world
    l3, f3 = F.x12_name(2)
    tk = remit(store, trace=F.check_no(1), paid_on="2026-04-27", payer="MEDICARE OF KENTUCKY",
               claims=[{"pcn": F.claim_id(3), "status": "19", "last": l3, "first": f3,
                        "lines": [ln("88307", 410, 289.36, [("PR", "2", 72.34), ("CO", "45", 48.30)])]}])
    rows = [charge(F.link_no(1), **VOID_WHO),
            charge(F.link_no(3), cpt="88307", amount=410, patient=2, posted=D(2026, 4, 8), status="Inactive/Voided", **VOID_WHO),
            F.production_row(link=F.link_no(3), cpt="88307", charges=-410, patient=2, svc=D(2026, 3, 2), posted=D(2026, 4, 15),
                             status="Inactive/Voided", **VOID_WHO),
            later(posted=D(2026, 6, 1))]
    load(store, lg, tmp_path, rows, pairs(1))
    run(store, today="2026-06-05")
    got = listed(store, tk)
    assert [(f["state_rule"], f["work_state"], f["shortfall_cents"]) for f in got] == [("post_charge_voided", "work_now", 28936)], \
        said(store, tk)
    assert got[0]["hint"].startswith("EMA voided the charge this payment paid: decide"), got[0]["hint"]
    d = _drawer(store, got[0], "2026-06-05")
    assert (d["route"], d["kind"]) == ("decide", "check"), d
    s_ = d["sentence"]
    for words in ("$289.36", "never posted it", F.claim_id(3), "voided its charge"):
        assert words in s_, (words, s_)
    assert " ," not in s_, s_
    from remitwatch import story
    ex = story.explain(store.conn, got[0]["finding_id"], today="2026-06-05")
    hint = [r["text"] for r in ex["story"]["rows"] if "hint" in (r.get("tags") or [])]
    assert hint and "Post the payment" not in hint[0] and "voided" in hint[0], hint
@pytest.mark.parametrize("case", ["backed_out", "voided"])
def test_a_persons_started_on_the_check_keeps_the_check_and_its_words(world, tmp_path, case):
    """The release review's critic-3. A person presses Started on a payment a person reversed in EMA (check for a refund
    first) or on one whose EMA charge was voided (decide: reinstate and post, or refund). The next run kept the Started
    but dropped the check: "Post the rest of the payment", or "post it", as if the check were done. The check's outcome is
    not the signal's own step (a refund to the payer, or a voided charge, leaves nothing to post), so a person's Started
    keeps the check: Check first, its words and amount, the Started named on top. A put-back item's check (hindsight),
    whose way to its own work is a Started, is tests/test_trace_net.py's."""
    from remitwatch import actions
    store, lg = world
    tk, rows, ar = _harbor(store) if case == "backed_out" else _voided(store)
    rule, today, cents = (("post_backed_out", "2026-11-10", 4280) if case == "backed_out" else ("post_charge_voided", "2026-06-05", 28936))
    load(store, lg, tmp_path, rows, ar)
    run(store, today=today)
    (f,) = listed(store, tk)
    assert (f["state_rule"], f["shortfall_cents"]) == (rule, cents), said(store, tk)
    before = _drawer(store, f, today)
    assert actions.apply_status(store.conn, f["finding_id"], "in_progress", "checking it", None, "Biller One", at=f"{today}T15:00:00+00:00")
    store.conn.commit()
    nxt = (dt.date.fromisoformat(today) + dt.timedelta(days=1)).isoformat()
    run(store, today=nxt)
    (f,) = listed(store, tk)
    assert (f["status"], f["work_state"], f["state_rule"], f["shortfall_cents"]) == ("in_progress", "work_now", rule, cents), said(store, tk)
    assert f["state_basis"].startswith("Started by Biller One on "), f["state_basis"]
    d = _drawer(store, f, nxt)
    assert (d["route"], d["expected"], d["kind"]) == ("decide", cents, "check"), d
    assert d["text"] == before["text"] and d["buttons"] == before["buttons"], (d["text"], before["text"])
    assert d["sentence"].strip() == before["sentence"].strip(), (d["sentence"], before["sentence"])


@pytest.mark.parametrize("case", ["backed_out", "voided"])
def test_a_persons_started_on_the_check_keeps_its_words_whole(world, tmp_path, case):
    """The review of 14 Dec 2026 (N2). The Started went on top of the check's words, which can fill most of the 300 characters an
    item's state keeps, and the whole was cut at 300: the list's hover and the stored state lost the end of the step. The Started is
    named on top in as few words as leave the check's own words whole: the person and the day, else the person, else the word
    alone (a long invented name). The drawer has the person and the day in the item's history either way."""
    from remitwatch import actions
    store, lg = world
    tk, rows, ar = _harbor(store) if case == "backed_out" else _voided(store)
    rule, today = ("post_backed_out", "2026-11-10") if case == "backed_out" else ("post_charge_voided", "2026-06-05")
    load(store, lg, tmp_path, rows, ar)
    run(store, today=today)
    (f,) = listed(store, tk)
    words, fid = f["state_basis"].rstrip(" ."), f["finding_id"]
    assert f["state_rule"] == rule and 100 < len(words) <= 300, (f["state_rule"], len(words), words)
    room = 300 - len(words) - len(". ")
    on = f" on {dt.date.fromisoformat(today):%b} {int(today[8:])}, {today[:4]}"
    fits_all, fits_who = ("B" * (room - len("Started by ") - k) for k in (len(on), 0))
    for who, lead in ((fits_all, f"Started by {fits_all}{on}"), (fits_all + "B", f"Started by {fits_all}B"), (fits_who, f"Started by {fits_who}"),
                      (fits_who + "B", "Started")):
        assert actions.apply_status(store.conn, fid, "open", "", None, who, at=f"{today}T14:00:00+00:00")
        assert actions.apply_status(store.conn, fid, "in_progress", "checking it", None, who, at=f"{today}T15:00:00+00:00")
        store.conn.commit()
        run(store, today=today)
        (f,) = listed(store, tk)
        assert (f["status"], f["state_rule"]) == ("in_progress", rule), said(store, tk)
        assert f["state_basis"].rstrip(".") == f"{lead}. {words}" and len(f["state_basis"]) <= 300, (len(f["state_basis"]), f["state_basis"])


@pytest.mark.parametrize("case", ["backed_out", "voided"])
def test_a_persons_started_after_their_sent_on_the_check_works_their_own_line(world, tmp_path, case):
    """The review of 14 Dec 2026 (N1). A person marked the check Sent (the next run waits on it, at the payment's dollars),
    then pressed Started the next day. The next run threw the Sent away: the check again, as if nobody had acted. A
    person's Sent ends the check: the Started works the person's own line at the payment's dollars, as before the check
    kept a Started, in the list and the drawer alike."""
    from remitwatch import actions
    store, lg = world
    tk, rows, ar = _harbor(store) if case == "backed_out" else _voided(store)
    rule, today, cents = (("post_backed_out", "2026-11-10", 4280) if case == "backed_out" else ("post_charge_voided", "2026-06-05", 28936))
    load(store, lg, tmp_path, rows, ar)
    run(store, today=today)
    (f,) = listed(store, tk)
    assert (f["state_rule"], f["shortfall_cents"]) == (rule, cents), said(store, tk)
    fid = f["finding_id"]
    assert actions.apply_status(store.conn, fid, "appealed", "asked the payer", None, "Biller One", at=f"{today}T15:00:00+00:00")
    store.conn.commit()
    run(store, today=today)
    (f,) = [x for x in unposted(store, tk) if x["finding_id"] == fid]
    assert (f["status"], f["work_state"], f["shortfall_cents"]) == ("appealed", "waiting", cents), said(store, tk)
    nxt = (dt.date.fromisoformat(today) + dt.timedelta(days=1)).isoformat()
    assert actions.apply_status(store.conn, fid, "in_progress", "working it", None, "Biller One", at=f"{nxt}T15:00:00+00:00")
    store.conn.commit()
    run(store, today=nxt)
    (f,) = listed(store, tk)
    assert (f["status"], f["work_state"], f["state_rule"], f["shortfall_cents"]) == ("in_progress", "work_now", "person_started", cents), \
        said(store, tk)
    assert f["state_basis"].startswith("Started by Biller One on ") and len(f["state_basis"]) < 40, f["state_basis"]
    d = _drawer(store, f, nxt)
    assert d["route"] != "decide" and d["expected"] == cents, d
