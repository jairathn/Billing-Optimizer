"""
Review short_payments-1 (commit 6088df3a, SP1: the weekly self-audit holds a short line to "its own plan's rate").

The self-audit's money rules are its own reading, but each must agree with what detection does for the same money: a line
detection lists in Work now (UNDERPAID_VS_OWN_RATE, or the owner's routine-rate question SECOND_RATE) is money on the
table, and with no item it is a gap. These worlds put a few visits of one plan below the payer's rate and check both:
first the audit with no item (the money must be a gap), then detection (remitwatch.detect.Detector) and the audit again
(detection lists the lines, so the audit must count them on its lists, with the same dollars). The plan's "rate" the audit
reads under keys detection never reads a product's own amount by (an employer group, a product type, a contract class
with no office state), counting the very lines it judges and lines it reads itself as a PA's or NP's 85 percent, takes the
lines out of the money altogether; and whether it does depends on the claim's filing indicator (CLP06).

Invented data only: bills ZZ00T..., the payer TESTCARE HEALTH and its group numbers BIG00x, the builders of
tests/test_audit_money_rules.py and tests/test_selfcheck.py. Each test runs on the file store, the compact store and its
image (the "kind" fixture). Run it from the repository's root with its path.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.environ.get("RW_REPO") or os.getcwd())

from remitwatch.detect import Detector  # noqa: E402
from tests.conftest import _no_live_ai, _own_scratch_folder  # noqa: E402,F401  (the suite's own autouse settings)
from tests.test_audit_money_rules import (  # noqa: E402,F401  (the fixtures: _env is autouse, kind is the store kind)
    PLAN_CASES, SP_TODAY, _env, _plan_line, audit, gaps, kind, usual)

RATE_ITEMS = ("UNDERPAID_VS_OWN_RATE", "SECOND_RATE", "PROVIDER_RATE_GAP", "OLD_FEE_SCHEDULE", "MPPR_EXCESS")


def _detect(kind) -> None:
    """One detection run on the store, as the cycle makes it, then the store saved and opened again (the image's next run)."""
    Detector(kind.store, "review-sp1", today=SP_TODAY).run()
    kind.reopen()


def _work_now(c) -> list[tuple]:
    """Detection's open Work now items for a payer's rate: (signal, claim id or None for an item of many claims, dollars)."""
    return sorted((tuple(r) for r in c.execute(f"""SELECT signal, patient_control_number, shortfall_cents FROM findings
                                WHERE signal IN ({','.join('?' * len(RATE_ITEMS))}) AND status = 'open'
                                  AND work_state = 'work_now' AND COALESCE(stale, 0) = 0""", RATE_ITEMS)),
                  key=lambda x: (x[0], str(x[1])))


def _row(kind) -> dict:
    """The audit's short-payment row: how many lines and cents it lists, lists on the owner's line, and counts as gaps."""
    kind.reopen()
    r = audit(kind.conn, SP_TODAY)["rows"]["short_payments"]
    return {k: r.get(k) for k in ("listed_n", "listed_cents", "listed_owner_n", "listed_owner_cents", "gap_n", "gap_cents")}


def _keys(c, lst: str) -> list[tuple]:
    return sorted((x["key"], x["cents"]) for x in gaps(c, "short_payments", lst=lst))


def test_two_short_visits_of_an_employer_group_never_make_their_own_rate(kind):
    """The payer allows a 99213 $120 on forty visits. An employer group (REF*1L) has three visits: two allowed $105, one
    the payer's $120. Nothing reads the group apart (detection reads an employer plan apart only on ten clean lines that
    differ on two codes, and its own-amount test K12 never keys on a group number): both $105 visits are $15 short and
    detection lists each in Work now (UNDERPAID_VS_OWN_RATE). The audit counted them (the release before: two lines,
    $30). Its plan rate is the two short visits themselves (two in three of three), so they leave the money: no gap with
    no item, nothing on the lists after detection lists them."""
    c = kind.conn
    usual(c, n=40, paid=120)
    for n, paid in ((31, 105), (32, 105), (33, 120)):
        _plan_line(c, n, paid, group="BIG001")
    before = _row(kind)
    assert (before["gap_n"], before["gap_cents"]) == (2, 3000), before
    _detect(kind)
    assert _work_now(kind.conn) == [("UNDERPAID_VS_OWN_RATE", "ZZ00T0031C001", 1500),
                                    ("UNDERPAID_VS_OWN_RATE", "ZZ00T0032C001", 1500)]
    after = _row(kind)
    assert (after["listed_n"], after["listed_cents"], after["gap_n"]) == (2, 3000, 0), after


def test_visits_the_audit_reads_as_a_pa_or_np_85_percent_never_make_a_groups_rate(kind):
    """An employer group's three visits allowed $102 (85 percent of the payer's $120: the audit's own PA/NP cut, so no
    short payment of its own) and one allowed $110, $10 short of the payer's rate. Detection lists the $110 visit in Work
    now. The audit's plan rate for the group is $102, the cut visits' amount, so the $110 visit reads as paid above its
    plan's rate and leaves the money."""
    c = kind.conn
    usual(c, n=40, paid=120)
    for n in (31, 32, 33):
        _plan_line(c, n, 102, group="BIG003")
    _plan_line(c, 34, 110, group="BIG003")
    _row(kind)
    assert ("ZZ00T0034|2026-04-01|99213", 1000) in _keys(kind.conn, "gap")
    _detect(kind)
    assert ("UNDERPAID_VS_OWN_RATE", "ZZ00T0034C001", 1000) in _work_now(kind.conn)
    _row(kind)
    assert ("ZZ00T0034|2026-04-01|99213", 1000) in _keys(kind.conn, "listed")


@pytest.mark.parametrize("cfi", ["CI", "12"])
@pytest.mark.parametrize("case", sorted(PLAN_CASES))
def test_the_owners_routine_rate_question_and_the_one_offs_detection_lists_stay_in_the_money(kind, case, cfi):
    """The commit's own world (tests/test_audit_money_rules.py PLAN_CASES): eighty visits in Kentucky's offices allowed the
    payer's $120; six of one plan (an employer group, a named product, or Indiana's offices) allowed $108, one $95, one
    $91.80. Six lines at one amount are the payer's routine lower amount: detection lists them as the owner's routine-rate
    question (SECOND_RATE, $72, on Work now), never taken away by a product's own amount (K12), and the $95 and $91.80
    visits as one-off underpayments ($25 and $28.20). The release before counted all eight lines, $125.20, $72 of it on the
    owner's line. The commit's test says "no item and no money" and counts one line, $13; filed CLP06 12, the office-state
    plan counts all eight again (its product type's key, the whole payer, answers first)."""
    c = kind.conn
    plan = PLAN_CASES[case]
    for i in range(80):
        _plan_line(c, 400 + i, 120, paid_on="2026-02-05", svc="2026-02-01", state="KY", cfi=cfi)
    for n in range(31, 37):
        _plan_line(c, n, 108, cfi=cfi, **plan)
    _plan_line(c, 37, 95, cfi=cfi, **plan)
    _plan_line(c, 38, 91.80, cfi=cfi, **plan)
    _detect(kind)
    assert _work_now(kind.conn) == [("SECOND_RATE", None, 7200), ("UNDERPAID_VS_OWN_RATE", "ZZ00T0037C001", 2500),
                                    ("UNDERPAID_VS_OWN_RATE", "ZZ00T0038C001", 2820)], (case, cfi)
    row = _row(kind)
    assert (row["listed_n"], row["listed_cents"], row["listed_owner_n"], row["listed_owner_cents"], row["gap_n"]) == (
        8, 12520, 6, 7200, 0), (case, cfi, row)


@pytest.mark.parametrize("cfi", ["CI", "12"])
def test_the_filing_indicator_never_changes_which_visits_a_product_pays_at_its_own_amount(kind, cfi):
    """Eighty visits in Kentucky's offices allowed $120; four in Indiana's allowed $108 (the product's own amount there,
    too few for the owner's routine-rate question) and one allowed $95. Detection reads the four as paid the product's
    own amount (K12) whether the claims are filed CLP06 CI or 12, and lists only the $95 visit. The audit agrees filed
    CI; filed 12 its product type's key (PPO: the whole payer) answers first with $120, so the four are counted as gaps
    ($48) nobody should work."""
    c = kind.conn
    for i in range(80):
        _plan_line(c, 400 + i, 120, paid_on="2026-02-05", svc="2026-02-01", state="KY", cfi=cfi)
    for n in range(31, 35):
        _plan_line(c, n, 108, cfi=cfi, state="IN")
    _plan_line(c, 37, 95, cfi=cfi, state="IN")
    kind.reopen()
    audit(kind.conn, SP_TODAY)
    assert [k for k, _cents in _keys(kind.conn, "gap")] == ["ZZ00T0037|2026-04-01|99213"], cfi
    _detect(kind)
    assert [(s, b) for s, b, _cents in _work_now(kind.conn)] == [("UNDERPAID_VS_OWN_RATE", "ZZ00T0037C001")], cfi


def test_an_employer_groups_routine_lower_amount_on_one_code_stays_the_owners_question(kind):
    """A hundred and twenty visits allowed the payer's $120; an employer group's twelve visits allowed $108 (under a tenth
    of the payer's lines, so no schedule of the payer's own by the audit's 10 percent rule). One code: detection never
    reads the group apart (it needs two codes that differ), so twelve visits at one amount are the payer's routine lower
    amount, the owner's routine-rate question (SECOND_RATE, $144 on Work now). With no item the audit must show the $144
    as a gap; once the question lists it, on the owner's line. The audit reads the group's own "rate" from its three lines
    or more and counts nothing either way."""
    c = kind.conn
    usual(c, n=120, paid=120)
    for n in range(31, 43):
        _plan_line(c, n, 108, group="BIG009")
    before = _row(kind)
    assert (before["gap_n"], before["gap_cents"]) == (12, 14400), before
    _detect(kind)
    assert _work_now(kind.conn) == [("SECOND_RATE", None, 14400)]
    after = _row(kind)
    assert (after["listed_n"], after["listed_cents"], after["listed_owner_n"], after["listed_owner_cents"],
            after["gap_n"]) == (12, 14400, 12, 14400, 0), after
