"""
Review finding short_payments-2 (commit 03b9ee4b): a later answer to ANOTHER line of the same code never makes up a short
line's shortfall.

The weekly self-audit drops a short payment the same payer "made up since" (selfcheck._made_up_since). That rule sums every
later answer of the bill, date of service and code from the same payer group, whatever line it answers. Two excisions of
one size on one date (11402, and 11402-59 for the second lesion): the first is allowed $100 against the payer's $150 rate
($50 short), the second is denied (CO-16) and paid $75 alone on a later remittance. The $75 is the second lesion's money;
the first lesion's $50 is still owed. Detection lists that $50 in Work now and the states keep it open (states.paid_proof's
same_line counts the item's own line: its line control number, or a code billed once; only with the claim file on file
billing both lesions do the states read the $75 as the first lesion's too and set the item aside, the very disagreement
the audit exists to show). The audit read the $75 as the first lesion's and took the $50 off the table: 0 lines and $0
where the money is 1 line and $50 (1 line and $50 before commit 03b9ee4b).

Invented data only (tests/test_selfcheck.py's and tests/test_audit_money_rules.py's builders: ZZ00T bills, TESTCARE
HEALTH). Every test runs on the server's file store, the compact store of the serverless host and that store's image
opened again (the "kind" fixture).

Run from the repository's root: python3 -m pytest -q <this file>.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.getcwd())        # the repository's root (the test imports its tests package)

from remitwatch.detect import Detector  # noqa: E402
from tests.conftest import _no_live_ai, _own_scratch_folder  # noqa: E402,F401  (the suite's autouse fixtures)
from tests.test_audit_money_rules import (SP_PAID, SP_SVC, SP_TODAY, _env, _sent_837, _short_gaps, audit, gaps,  # noqa: E402,F401
                                          kind, usual)
from tests.test_selfcheck import remit  # noqa: E402

BILL = "ZZ00T0991"
LATER = "2026-05-20"
L59 = {"mods": '["59"]'}                 # the second lesion's line (a distinct lesion)
A_LINE = ("11402", 250, 100, [("CO", "45", 150)], SP_SVC)                 # the first lesion: allowed $100 against $150
B_DENIED = ("11402", 250, 0, [("CO", "16", 250)], SP_SVC, L59)            # the second lesion denied (information missing)
B_PAID_75 = ("11402", 250, 75, [("CO", "45", 175)], SP_SVC, L59)          # the second lesion paid at its 50% ($75)
B_PAID_150 = ("11402", 250, 150, [("CO", "45", 100)], SP_SVC, L59)        # the second lesion paid at the full rate


def _number(c, line_key: str, lcn: str) -> None:
    """The line's line control number (REF*6R), as the payer echoes it."""
    c.execute("UPDATE lines SET line_control_number = ? WHERE line_key = ?", (lcn, line_key))
    c.commit()


def _world(c, case: str) -> str:
    """The payer's rate for 11402 ($150 on 25 lines: detection's 20 and the audit's 8 both met), then bill 991's two
    lesions on Apr 15 and what came after. Returns the first lesion's line key."""
    usual(c, code="11402", paid=150, charge=250, n=25)
    b_first = B_PAID_75 if case in ("second_lesion_paid_on_the_first_answer", "first_lesion_topped_up_on_its_own_line",
                                    "whole_claim_reversed_and_first_lesion_paid_at_the_rate",
                                    "first_lesion_paid_at_the_rate_on_a_corrected_claim") else B_DENIED
    a, b = remit(c, SP_PAID, BILL + "C001", [A_LINE, b_first])
    if case == "second_lesion_denied_then_paid_alone_on_its_claim_id":
        remit(c, LATER, BILL + "C001", [B_PAID_75])
    elif case == "second_lesion_denied_then_rebilled_and_paid":
        remit(c, LATER, BILL + "C002", [B_PAID_75])
    elif case == "line_control_numbers_tell_the_lesions_apart":
        later = remit(c, LATER, BILL + "C001", [B_PAID_75])[0]
        _number(c, a, "1")
        _number(c, b, "2")
        _number(c, later, "2")
    elif case == "second_lesion_rebilled_alone_numbered_anew":
        # the second lesion sent again alone on C002: the new claim numbers its only line 1, the first lesion's number on
        # C001. A resubmission's numbers say nothing about the old ones: its modifier (59) says it is the second lesion
        later = remit(c, LATER, BILL + "C002", [B_PAID_75])[0]
        _number(c, a, "1")
        _number(c, b, "2")
        _number(c, later, "1")
    elif case == "first_lesion_paid_at_the_rate_on_a_corrected_claim":
        # the corrected claim (C002, its lines numbered anew) answered: the original reversed, the first lesion at $150
        rev = remit(c, LATER, BILL + "C001", [("11402", -250, -100, [("CO", "45", -150)], SP_SVC),
                                              ("11402", -250, -75, [("CO", "45", -175)], SP_SVC, L59)], status="22")
        new = remit(c, LATER, BILL + "C002", [("11402", 250, 150, [("CO", "45", 100)], SP_SVC), B_PAID_75])
        for lk, n in ((a, "1"), (b, "2"), (rev[0], "1"), (rev[1], "2"), (new[0], "7"), (new[1], "8")):
            _number(c, lk, n)
    elif case == "second_lesion_paid_at_the_full_rate_later":
        remit(c, LATER, BILL + "C001", [B_PAID_150])
    elif case == "first_lesion_topped_up_on_its_own_line":
        # the payer's supplemental payment of the first lesion's own line (its number, 1): the $50 made up
        top = remit(c, LATER, BILL + "C001", [("11402", 250, 50, [("CO", "45", 50), ("OA", "B13", 150)], SP_SVC,
                                                {"allowed": 150})])[0]
        _number(c, a, "1")
        _number(c, b, "2")
        _number(c, top, "1")
    elif case == "whole_claim_reversed_and_first_lesion_paid_at_the_rate":
        # the payer reversed the claim and answered it again: the first lesion now at $150, the second at $75 again
        remit(c, LATER, BILL + "C001", [("11402", -250, -100, [("CO", "45", -150)], SP_SVC),
                                        ("11402", -250, -75, [("CO", "45", -175)], SP_SVC, L59)], status="22")
        remit(c, LATER, BILL + "C001", [("11402", 250, 150, [("CO", "45", 100)], SP_SVC), B_PAID_75])
    return a


SHORT_LESION = f"{BILL}|{SP_SVC}|11402"
CASES = {
    # case: the short payments' gap (lines, cents) the audit must count with no item on file
    "second_lesion_paid_on_the_first_answer": (1, 5000),                 # control: nothing later, the $50 is counted
    "second_lesion_denied_then_paid_alone_on_its_claim_id": (1, 5000),   # the finding's case: the $75 is the other lesion's
    "second_lesion_denied_then_rebilled_and_paid": (1, 5000),            # the same, rebilled as C002 of the bill
    "line_control_numbers_tell_the_lesions_apart": (1, 5000),            # REF*6R says plainly it is line 2, not line 1
    "second_lesion_paid_at_the_full_rate_later": (1, 5000),              # the other line's allowed amount is not this one's
    "second_lesion_rebilled_alone_numbered_anew": (1, 5000),             # a resubmission's line 1 is not the old line 1
    "first_lesion_topped_up_on_its_own_line": (0, 0),                    # control: its own line paid the $50: made up
    "whole_claim_reversed_and_first_lesion_paid_at_the_rate": (0, 0),    # control: answered again at the rate: made up
    "first_lesion_paid_at_the_rate_on_a_corrected_claim": (0, 0),        # control: the same, on a corrected claim
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_a_later_answer_to_another_lesion_never_makes_up_the_short_one(kind, case):
    """No item on file: the audit's own reading. The first lesion is $50 short whatever the second lesion is paid later;
    only a later answer of its own line (its top-up, or the claim answered again at the rate) makes it up."""
    c = kind.conn
    _world(c, case)
    got, lines = _short_gaps(kind)
    want = CASES[case]
    assert got == want, (case, got, lines)
    if want[0]:
        assert lines == [(SHORT_LESION, 5000)], (case, lines)


def _item_of(c, line_key: str) -> dict | None:
    cols = ("finding_id", "signal", "shortfall_cents", "work_state", "status", "state_basis")
    r = c.execute(f"SELECT {', '.join(cols)} FROM findings WHERE line_key = ? AND signal = 'UNDERPAID_VS_OWN_RATE' "
                  "AND COALESCE(stale, 0) = 0", (line_key,)).fetchone()
    return dict(zip(cols, tuple(r))) if r else None


@pytest.mark.parametrize("case", ["second_lesion_denied_then_paid_alone_on_its_claim_id",
                                  "second_lesion_denied_then_rebilled_and_paid",
                                  "line_control_numbers_tell_the_lesions_apart"])
def test_detection_and_the_states_keep_the_short_lesion_listed_and_the_audit_counts_it(kind, case):
    """The real detection run on the same remittances lists the first lesion's $50 (UNDERPAID_VS_OWN_RATE) in Work now, and
    the states keep it open: the money is real, by the product's own rules. The audit must count it on the table, held by
    that item (listed: 1 line, $50), never drop it."""
    c = kind.conn
    a = _world(c, case)
    kind.reopen()
    c = kind.conn
    Detector(kind.store, "d1", today=SP_TODAY).run()
    item = _item_of(c, a)
    assert item and item["shortfall_cents"] == 5000 and item["work_state"] == "work_now" and item["status"] == "open", item
    r = audit(c, SP_TODAY)["rows"]["short_payments"]
    got = (r["listed_n"], r["listed_cents"], r["gap_n"], r["gap_cents"])
    assert got == (1, 5000, 0, 0), (case, got, item, [(x["key"], x["category"], x["cents"]) for x in gaps(c, None, lst="listed")])


def test_a_short_lesion_the_states_set_aside_on_the_other_lesions_payment_stays_on_the_table(kind):
    """With the claim file (837) on file billing both lesions, the states (states.paid_proof's same_line: every unit the
    claim file billed is paid) read the second lesion's $75 as the first lesion's and set its $50 item aside as done.
    That is the disagreement the audit exists to show: the $50 is still owed, so it is on the table, a gap naming that
    item whenever no list holds it. The audit's rule has the same flaw and hid it: no line at all."""
    c = kind.conn
    a = _world(c, "second_lesion_denied_then_rebilled_and_paid")
    _sent_837(c, "K837-991", BILL + "C001", SP_SVC, [("11402", 250), ("11402", 250)])
    kind.reopen()
    c = kind.conn
    Detector(kind.store, "d1", today=SP_TODAY).run()
    item = _item_of(c, a)
    assert item and item["shortfall_cents"] == 5000, item
    r = audit(c, SP_TODAY)["rows"]["short_payments"]
    on_table = (r["listed_n"] + r["gap_n"], r["listed_cents"] + r["gap_cents"])
    assert on_table == (1, 5000), (on_table, item)
    if item["work_state"] not in ("work_now", "waiting"):
        # a gap, named with an item of its service RemitWatch set aside by itself (this one, or the second lesion's denial
        # it closed as paid: the audit names the first of the service's items)
        g = [(x["key"], x["cents"]) for x in gaps(c, "short_payments")]
        assert g == [(SHORT_LESION, 5000)], (g, item)
        held = {x["finding_id"] for x in gaps(c, "short_payments")}
        ids = {r[0] for r in c.execute("SELECT finding_id FROM findings WHERE patient_control_number LIKE ? AND procedure_code = '11402'",
                                       (BILL + "%",))}
        assert held and held <= ids and item["finding_id"] in ids, (held, ids)
