"""Second skeptic review's probes: invented data only (the builders of tests/test_unposted_list_fixes.py)."""
from __future__ import annotations

import datetime as dt
import json

from remitwatch import ema_checks as ec
from remitwatch.detect import _fid
from tests import ema_fixtures as F
from tests.test_guard_unposted_claims import (_env, charge, kind, later, ln, load, pairs, pay, remit, run,  # noqa: F401
                                              summary, unposted, world)
from tests.test_unposted_list_fixes import (FUND, SUPP_WHO, _drawer, _unit_two, bonus, listed, said)  # noqa: F401

D = dt.date
P = F.PAYERS


# ---------------------------------------------------------------- 1. a bonus EMA posted beside a claim EMA posted short
def test_probe_bonus_posted_beside_a_claim_posted_short_hides_the_claims_money(world, tmp_path):
    """The fund's check pays claim 1 $100, claim 2 $50 and its $50 bonus. EMA posted claim 1's $100 and the $50 bonus on
    claim 1's line ($150), and $20 of claim 2. EMA lacks $30 of claim 2: the check holds $170 of the $200 it paid."""
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20", payer=FUND,
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99214", 220, 100, [("CO", "45", 120)])]},
                       {"pcn": F.claim_id(2), "lines": [ln("99213", 150, 50, [("CO", "45", 100)])]}, bonus("QUALITYBONUS", 50)])
    rows = [charge(F.link_no(1), cpt="99214", amount=220), charge(F.link_no(2), status="Payment Pending"),
            pay(F.link_no(1), F.check_no(1), 150, cpt="99214"), pay(F.link_no(2), F.check_no(1), 20), later()]
    load(store, lg, tmp_path, rows, pairs(1, 2))
    run(store)
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_payment", 3000)], (said(store, tk), summary(store))


def test_probe_bonus_posted_beside_a_claim_posted_short_by_more_than_the_bonus(world, tmp_path):
    """The same, claim 2 paid $100 and EMA posted $20 of it: EMA lacks $80 (the check holds $220 of the $300 it paid)."""
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20", payer=FUND,
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99214", 220, 100, [("CO", "45", 120)])]},
                       {"pcn": F.claim_id(2), "lines": [ln("99213", 150, 100, [("CO", "45", 50)])]}, bonus("QUALITYBONUS", 50)])
    rows = [charge(F.link_no(1), cpt="99214", amount=220), charge(F.link_no(2), status="Payment Pending"),
            pay(F.link_no(1), F.check_no(1), 150, cpt="99214"), pay(F.link_no(2), F.check_no(1), 20), later()]
    load(store, lg, tmp_path, rows, pairs(1, 2))
    run(store)
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_payment", 8000)], (said(store, tk), summary(store))


# ---------------------------------------------- 2. an item an earlier release listed for a mixed check leaves on purpose
def test_probe_mixed_check_old_item_leaves_on_purpose(world, tmp_path, monkeypatch):
    """The fund's check pays claim 1 $140, claim 2 $65 and its $35 bonus; EMA posted the claims' $205, split wrong. The
    rules before this branch listed it (the bonus read as a claim EMA lacks). It now leaves Work now by a named route."""
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20", payer=FUND,
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99214", 220, 140, [("CO", "45", 80)])]},
                       {"pcn": F.claim_id(2), "lines": [ln("99213", 150, 65, [("CO", "45", 85)])]}, bonus("QUALITYBONUS", 35)])
    rows = [charge(F.link_no(1), cpt="99214", amount=220), charge(F.link_no(2)),
            pay(F.link_no(1), F.check_no(1), 115, cpt="99214"), pay(F.link_no(2), F.check_no(1), 90), later()]
    load(store, lg, tmp_path, rows, pairs(1, 2))
    with monkeypatch.context() as m:
        m.setattr(ec, "bonus_claim_sql", lambda c="c": "0")       # the rules before: no claim is a payer's bonus
        run(store)
    before = [(f["work_state"], f["shortfall_cents"]) for f in listed(store, tk)]
    assert before, said(store, tk)
    det = run(store, today="2026-05-04")
    assert listed(store, tk) == [], (before, said(store, tk), det.retired.get(_fid("REMIT_NOT_POSTED", tk)))
    assert det.retired.get(_fid("REMIT_NOT_POSTED", tk)), det.retired


def test_probe_mixed_check_claims_posted_old_item_leaves_on_purpose(world, tmp_path, monkeypatch):
    """The same with the claims posted exactly ($140 and $65) and the $35 bonus not posted."""
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20", payer=FUND,
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99214", 220, 140, [("CO", "45", 80)])]},
                       {"pcn": F.claim_id(2), "lines": [ln("99213", 150, 65, [("CO", "45", 85)])]}, bonus("QUALITYBONUS", 35)])
    rows = [charge(F.link_no(1), cpt="99214", amount=220), charge(F.link_no(2)),
            pay(F.link_no(1), F.check_no(1), 140, cpt="99214"), pay(F.link_no(2), F.check_no(1), 65), later()]
    load(store, lg, tmp_path, rows, pairs(1, 2))
    with monkeypatch.context() as m:
        m.setattr(ec, "bonus_claim_sql", lambda c="c": "0")
        run(store)
    before = [(f["work_state"], f["shortfall_cents"]) for f in listed(store, tk)]
    assert before, said(store, tk)
    det = run(store, today="2026-05-04")
    assert listed(store, tk) == [], (before, said(store, tk), det.retired.get(_fid("REMIT_NOT_POSTED", tk)))
    assert det.retired.get(_fid("REMIT_NOT_POSTED", tk)), det.retired


# ------------------------------------- 3. this payment's money EMA posted under the reversal remittance's own number
def test_probe_payment_posted_under_the_unfiled_reversals_number_is_offset(world, tmp_path):
    """The day-31 payment ($74.39) has no check of its own in EMA: EMA posted its four lines under the number of the
    supplement's later $0 remittance (the one that reversed the paper unit), and never posted that reversal. The money is
    in EMA under another 835's number: nothing to post."""
    store, lg = world
    tk, rows, ar = _unit_two(store, reversal_posted=False, back_out=False, rev_on=D(2026, 5, 13))
    sup = SUPP_WHO["secondary"]
    rows = [r for r in rows if r.get("Check Number") != "SUPEFT0031"]
    rows[-1:-1] = [pay(F.link_no(1), "SUPEFT0104", v, cpt=c, posted=D(2026, 5, 20), payer=sup, **SUPP_WHO)
                   for c, v in (("99214", 21.40), ("17262", 31.08), ("17110", 9.25), ("11102", 12.66))]
    load(store, lg, tmp_path, rows, ar)
    run(store, today="2026-09-05")
    got = listed(store, tk)
    assert got == [], (said(store, tk), summary(store))


# ---------------------------------------------------- 4. a person's back-out beside a claim over-posted on the same check
def test_probe_back_out_beside_a_same_check_over_posting_says_one_amount(world, tmp_path):
    """Harbor's check: claim 3's $42.80 posted and backed out by a person, and claim 1 posted $106 for the $96 it paid. EMA
    lacks $32.80 of the check. The step must not say both 'post the $42.80 again' and 'only $32.80 is left to post'."""
    from tests.test_unposted_list_fixes import _harbor, HAR
    store, lg = world
    tk, rows, ar = _harbor(store)
    rows = [r for r in rows if not (r.get("Check Number") == F.check_no(1) and r.get("Insurance Payments") == 96)]
    rows.insert(-1, pay(F.link_no(1), F.check_no(1), 106, posted=D(2026, 4, 24), payer=HAR, patient=1, primary=HAR))
    load(store, lg, tmp_path, rows, ar)
    run(store, today="2026-11-10")
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_payment", 3280)], said(store, tk)
    d = _drawer(store, got[0], "2026-11-10")
    assert not ("post the $42.80 again" in d["text"] and "Only $32.80 is left to post" in d["text"]), d["text"]
