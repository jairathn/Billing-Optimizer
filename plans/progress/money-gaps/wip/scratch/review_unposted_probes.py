"""Scratch probes for the review of branch list/unposted (invented data only; never committed)."""
from __future__ import annotations

import datetime as dt
import json

from remitwatch import ema_checks as ec
from tests import ema_fixtures as F
from tests.test_guard_unposted_claims import (_env, charge, kind, later, ln, load, pairs, pay, remit, run,  # noqa: F401
                                              summary, unposted, world)
from tests.test_unposted_list_fixes import FUND, SUP, WHO, bonus, listed, said, _drawer

D = dt.date
P = F.PAYERS


# A. the $0-row path with two claims: one posted under the supplement's paper number, one never posted
def test_probe_zero_row_two_claims_one_posted_elsewhere(world, tmp_path):
    store, lg = world
    l2, f2 = F.x12_name(1)
    remit(store, trace="880000040", paid_on="2026-03-10", payer="MEDICARE OF KENTUCKY",
          claims=[{"pcn": F.claim_id(1), "status": "19", "lines": [ln("88304", 300, 0, [("PR", "1", 48.27), ("CO", "45", 251.73)])]},
                  {"pcn": F.claim_id(2), "status": "19", "last": l2, "first": f2,
                   "lines": [ln("88305", 200, 0, [("PR", "1", 60), ("CO", "45", 140)])]}])
    tk = remit(store, trace="SUPCHK0001", paid_on="2026-03-27", payer=SUP, method="CHK",
               claims=[{"pcn": F.claim_id(1), "status": "1", "lines": [ln("88304", 300, 48.27, [("OA", "23", 251.73)])]},
                       {"pcn": F.claim_id(2), "status": "1", "last": l2, "first": f2,
                        "lines": [ln("88305", 200, 60, [("OA", "23", 140)])]}])
    rows = [charge(F.link_no(1), cpt="88304", amount=300, **WHO),
            pay(F.link_no(1), "880000040", 0, cpt="88304", posted=D(2026, 3, 12), payer=P["medicare"], **WHO),
            charge(F.link_no(2), cpt="88305", amount=200, patient=1, status="Payment Pending", **WHO),
            pay(F.link_no(2), "880000040", 0, cpt="88305", patient=1, posted=D(2026, 3, 12), payer=P["medicare"], **WHO),
            later(posted=D(2026, 5, 2)),
            pay(F.link_no(1), "SUPPAPER77", 48.27, cpt="88304", posted=D(2026, 4, 30), payer=WHO["secondary"], **WHO),
            pay(F.link_no(1), "SUPCHK0001", 0, cpt="88304", posted=D(2026, 4, 30), payer=WHO["secondary"], **WHO)]
    load(store, lg, tmp_path, rows, pairs(1) + pairs(2, patient=1))
    run(store, today="2026-05-04")
    got = [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk)]
    print("ZERO-MIXED", got, said(store, tk))
    f0 = listed(store, tk)[0]
    print("ZERO-MIXED TEXT", _drawer(store, f0, "2026-05-04")["text"])
    assert got == [("post_payment", 6000)], said(store, tk)


# B. a bonus taken back on the same remittance as a real claim EMA never posted
def test_probe_bonus_takeback_beside_real_claim_same_remittance(world, tmp_path):
    store, lg = world
    tk = remit(store, trace="REALPAY001", paid_on="2026-03-20", payer=FUND,
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 75, [("CO", "45", 75)])]}, bonus("QUALITYBONUS", -30)])
    load(store, lg, tmp_path, [charge(F.link_no(1), status="Payment Pending"), later()], pairs(1))
    run(store)
    got = [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk)]
    print("BONUS-TAKEBACK-SAME", got, said(store, tk), summary(store)["bonus_n"])
    assert got == [("post_payment", 7500)], said(store, tk)


# F. the named claims add up to more than the item because EMA put money on another claim of the SAME check
def test_probe_named_claims_step_wording_same_check_overposting(world, tmp_path):
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99214", 300, 200, [("CO", "45", 100)])]},
                       {"pcn": F.claim_id(2), "lines": [ln("99213", 150, 50, [("CO", "45", 100)])]}])
    rows = [charge(F.link_no(1), cpt="99214", amount=300, status="Payment Pending"), charge(F.link_no(2), patient=1),
            pay(F.link_no(1), F.check_no(1), 100, cpt="99214"), pay(F.link_no(2), F.check_no(1), 80, patient=1), later()]
    load(store, lg, tmp_path, rows, pairs(1) + pairs(2, patient=1))
    run(store)
    got = listed(store, tk)
    print("SAMECHECK", [(f["state_rule"], f["shortfall_cents"]) for f in got])
    assert got, said(store, tk)
    d = _drawer(store, got[0], "2026-05-03")
    print("SAMECHECK TEXT", d["text"])
    assert "under another check" not in d["text"], d["text"]


# G. a check with a bonus beside real claims, EMA posted the real claims' money in full under the check but put $30 of
# claim 1's money on claim 2: nothing is missing from EMA (a posting to move), as on the same check with no bonus
def _bonus_mispost(store, lg, tmp_path, with_bonus):
    claims = [{"pcn": F.claim_id(1), "lines": [ln("99214", 220, 100, [("CO", "45", 120)])]},
              {"pcn": F.claim_id(2), "last": F.x12_name(1)[0], "first": F.x12_name(1)[1], "lines": [ln("99213", 150, 50, [("CO", "45", 100)])]}]
    if with_bonus:
        claims.append(bonus("QUALITYBONUS", 50))
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28", payer=FUND, claims=claims)
    rows = [charge(F.link_no(1), cpt="99214", amount=220, status="Payment Pending"), charge(F.link_no(2), patient=1),
            pay(F.link_no(1), F.check_no(1), 70, cpt="99214"), pay(F.link_no(2), F.check_no(1), 80, patient=1), later()]
    load(store, lg, tmp_path, rows, pairs(1) + pairs(2, patient=1))
    run(store)
    return tk


def test_probe_bonus_mispost_control_no_bonus(world, tmp_path):
    store, lg = world
    tk = _bonus_mispost(store, lg, tmp_path, False)
    print("MISPOST-NOBONUS", said(store, tk))
    assert listed(store, tk) == [], said(store, tk)


def test_probe_bonus_mispost_with_bonus(world, tmp_path):
    store, lg = world
    tk = _bonus_mispost(store, lg, tmp_path, True)
    print("MISPOST-BONUS", said(store, tk), summary(store).get("bonus_n"), summary(store).get("bonus_cents"))
    assert listed(store, tk) == [], said(store, tk)


# H. the unfiled reversal EMA never posted, within 60 days of the payment: does it offset the back-out shortfall?
from tests.test_unposted_list_fixes import SUPP, SUPP_WHO, FOUR  # noqa: E402


def _unit_two_near(store, *, rev_on="2026-05-20", paper_on=D(2026, 5, 12), unit2=15.54, reversal_posted=False):
    remit(store, trace="MCR0000001", paid_on="2026-03-26", payer="MEDICARE OF KENTUCKY",
          claims=[{"pcn": F.claim_id(1), "status": "1", "lines": [ln(c, a, round(4 * v, 2), [("PR", "2", v), ("CO", "45", round(a - 5 * v, 2))])
                                                                  for c, a, v in FOUR]}])
    tk = remit(store, trace="SUPEFT0031", paid_on="2026-04-02", payer=SUPP,
               claims=[{"pcn": F.claim_id(1), "status": "2", "lines": [ln(c, a, v, [("OA", "23", round(a - v, 2))]) for c, a, v in FOUR]}])
    rev = remit(store, trace="SUPEFT0104", paid_on=rev_on, payer=SUPP, deposit=0, plb=[("WO", "DEFERRED", -unit2)],
                claims=[{"pcn": F.claim_id(1), "status": "22", "lines": [ln("17262", -130, -unit2, [("OA", "23", -round(130 - unit2, 2))])]}])
    sup = SUPP_WHO["secondary"]
    rows = [charge(F.link_no(1), cpt=c, amount=a, status="Payment Pending", **SUPP_WHO) for c, a, _v in FOUR]
    rows += [pay(F.link_no(1), "MCR0000001", round(4 * v, 2), cpt=c, posted=D(2026, 3, 28), payer=P["medicare"], **SUPP_WHO)
             for c, _a, v in FOUR]
    rows += [pay(F.link_no(1), "SUPEFT0031", v, cpt=c, posted=D(2026, 4, 5), payer=sup, **SUPP_WHO) for c, _a, v in FOUR]
    rows.append(pay(F.link_no(1), "SUPPAPER77", unit2, cpt="17262", posted=paper_on, payer=sup, **SUPP_WHO))
    if reversal_posted:
        rows.append(pay(F.link_no(1), "SUPEFT0104", -unit2, cpt="17262", posted=D(2026, 5, 25), payer=sup, **SUPP_WHO))
    rows += [pay(F.link_no(1), "SUPEFT0031", -v, cpt=c, posted=D(2026, 8, 19), payer=sup, **SUPP_WHO)
             for c, v in (("99214", 21.40), ("17262", 15.54), ("17110", 9.25), ("11102", 12.66))]
    rows.append(later(posted=D(2026, 9, 1)))
    return tk, rev, rows, pairs(1)


def test_probe_unfiled_reversal_unposted_within_60_days(world, tmp_path):
    store, lg = world
    tk, rev, rows, ar = _unit_two_near(store)
    load(store, lg, tmp_path, rows, ar)
    run(store, today="2026-09-05")
    got = [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk)]
    s = summary(store)
    print("UNFILED-NEAR", got, said(store, rev), (s["offset_n"], s["offset_cents"], s["over_n"], s["over_cents"]))
    assert got == [("post_backed_out", 5885)], said(store, tk)


# I. the paper payment's reversal posted by EMA under THIS payment's own check (not the reversal's), 73 days apart
from tests.test_unposted_list_fixes import _unit_two  # noqa: E402


def test_probe_unfiled_reversal_posted_under_this_payments_check(world, tmp_path):
    store, lg = world
    tk, rows, ar = _unit_two(store, partial_back=True)
    load(store, lg, tmp_path, rows, ar)
    run(store, today="2026-09-05")
    got = [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk)]
    print("UNFILED-UNDER-OWN", got)
    assert got == [("post_backed_out", 5885)], said(store, tk)
