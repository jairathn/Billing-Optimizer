"""A second payer's refusal with nothing left to collect from it.

The reading of 29 Dec 2026 (the owner's order to read every claim) found three such rows in Work now:
- a second payer refused a copay the first payer had left, and EMA's newest A/R already held that copay on the patient's own account and nothing
  of the service on a payer's claim: the practice bills the patient for it, so no insurer has anything left to answer;
- a second payer refused one line of a claim and paid, on the claim's other line, exactly all that the first payer had left on the claim;
- a second payer refused an add-on's small share and paid more on the visit than the first payer had left on the visit and the add-on together.

Every payer, patient, claim, amount and date here is invented. Each test runs on the server's store file and on the compact image.
"""
from __future__ import annotations

import datetime as dt
import sqlite3

import pytest

from remitwatch import story
from tests.test_detect_second_payer_more import _env, ema_claim, first_payer, late, MED835, P, S, SEC, W  # noqa: F401
from tests.test_second_payer_read_by_hand import in_ema, MCD, one, patients_row, second_835, to_second
from tests.test_ema_wiring import remit
from tests import ema_fixtures as F

D = dt.date
ALLOWED = {"allowed_cents": 9000}
NAME = "Cigna"              # how the pages name SEC
COPAY = [(S, "99213", 150, 72, [("CO", "45", 60), ("PR", "3", 18)], ALLOWED)]


@pytest.fixture(params=["file", "compact"])
def w(request, tmp_path, monkeypatch):
    x = W(request.param, tmp_path, monkeypatch)
    yield x
    x.close()


def _refusal(w, code="99213"):
    got = [f for f in w.items("category IN ('denial', 'bundling', 'downcoding') AND COALESCE(stale, 0) = 0") if f["procedure_code"] == code]
    assert len(got) == 1, [(f["signal"], f["procedure_code"], f["work_state"], f["state_basis"]) for f in w.items()]
    return got[0]


def _copay(w, *, ar=None, reason=("OA", "102"), payer=SEC, first=COPAY, status="2"):
    """The first payer left a copay of $18.00; the second payer refused it on May 20; EMA's A/R of July 8 (`ar`: its rows)."""
    first_payer(w, 8, payer=MED835, lines=first)
    second_835(w, 1, "2026-05-20", [(S, "99213", 150, 0, [(*reason, 150)])], payer=payer, status=status)
    w.load(in_ema(), [patients_row(18, as_of=D(2026, 7, 8))] if ar is None else ar)
    w.run("2026-07-10")
    return _refusal(w)


def test_a_share_ema_holds_on_the_patients_own_account_is_no_work_with_the_payer(w):
    f = _copay(w)
    assert (f["work_state"], f["state_rule"]) == ("done", "patient_billed_in_ema"), (f["work_state"], f["state_rule"], f["state_basis"])
    said = f["state_basis"]
    assert f"{MED835} left $18.00 on the patient" in said and f"{NAME} refused it as second payer on May 20, 2026 (OA-102)" in said, said
    assert "EMA's A/R of Jul 8, 2026 holds $18.00 on the patient's own account and none on a payer's claim" in said and len(said) <= 300, said
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    try:
        step = story.next_step(w.conn, f["finding_id"], today="2026-07-10")
    finally:
        w.conn.row_factory = was
    steps = " ".join(step["steps"])
    assert step["action"].startswith("Nothing to do: Billed to the patient in EMA") and "its statements collect it" in steps and NAME not in steps, step


@pytest.mark.parametrize("case", ["the A/R is older than the refusal", "a payer's claim still holds it", "the patient's account holds another amount",
                                  "nothing on the patient's account"])
def test_the_share_stays_work_where_emas_a_r_does_not_say_so(w, case):
    held = F.ar_row(claim=F.claim_id(8), link=F.link_no(8), status="Payment Pending", current=18, aging=D(2026, 7, 8), svc=D(2026, 3, 2), patient=2,
                    primary=P["medicare"], secondary=SEC, coverage="Secondary")
    ar = {"the A/R is older than the refusal": [patients_row(18, as_of=D(2026, 5, 8))],
          "a payer's claim still holds it": [patients_row(18, as_of=D(2026, 7, 8)), held],
          "the patient's account holds another amount": [patients_row(60, as_of=D(2026, 7, 8))],
          "nothing on the patient's account": [held]}[case]
    f = _copay(w, ar=ar)
    assert f["work_state"] == "work_now", (f["work_state"], f["state_rule"], f["state_basis"])


def test_a_medicaid_members_share_on_the_patients_account_stays_work(w):
    """A Medicaid member is never billed: that EMA holds it on the patient's account settles nothing."""
    to_second(w)
    second_835(w, 1, "2026-05-20", [(S, "99213", 150, 0, [("CO", "B7", 150)])], payer=MCD, status="4")
    w.load(in_ema(), [patients_row(18, as_of=D(2026, 7, 8))])
    w.run("2026-07-10")
    f = one(w, "CLAIM_DENIED_UNPAID")
    assert (f["work_state"], f["shortfall_cents"]) == ("work_now", 1800), (f["work_state"], f["state_rule"], f["state_basis"])


def test_the_first_payers_own_refusal_is_not_settled_by_the_patients_account(w):
    first_payer(w, 8, payer=MED835, lines=[(S, "99213", 150, 0, [("CO", "16", 150)])])
    w.load(ema_claim(8, second=SEC, paid=0, co45=0, primary=P["medicare"], payer=P["medicare"]) + [late(D(2026, 7, 8))],
           [patients_row(150, as_of=D(2026, 7, 8))])
    w.run("2026-07-10")
    f = _refusal(w)
    assert f["state_rule"] != "patient_billed_in_ema", (f["state_rule"], f["state_basis"])


# ================================================================================== it paid the claim's whole share on another line
def _two_lines(w, *, other=(0, [("CO", "150", 700)]), pays=60, code="17312", back=False, refused="17311", status="2"):
    """The first payer paid `refused` $240.00 and left $60.00 of it; `other`: what it left on the claim's other line, and why.
    The second payer refused that line and paid `pays` on the other one."""
    left, why = other
    first_payer(w, 8, payer=MED835, lines=[(S, refused, 600, 240, [("CO", "45", 300), ("PR", "2", 60)], {"allowed_cents": 30000}),
                                           (S, code, 700, 700 - left - sum(a for _g, _c, a in why), why + ([("PR", "2", left)] if left else []))])
    lines = [(S, refused, 600, 0, [("CO", "96", 600)]), (S, code, 700, pays, [("OA", "94", 700 - pays)])]
    second_835(w, 1, "2026-05-20", lines, status=status)
    if back:
        second_835(w, 2, "2026-06-05", [(S, code, -700, -pays, [("OA", "94", pays - 700)])], status="22")
    w.load([late(D(2026, 7, 8))])
    w.run("2026-07-10")
    return _refusal(w, refused)


def test_a_second_payer_that_paid_all_the_claims_share_on_another_line_owes_nothing(w):
    f = _two_lines(w)
    assert (f["work_state"], f["state_rule"]) == ("done", "second_paid_the_claims_share"), (f["work_state"], f["state_rule"], f["state_basis"])
    said = f["state_basis"]
    assert f"{NAME} paid $60.00 on this claim's 17312, all that {MED835} left on the claim ($60.00)" in said and "nothing is owed on 17311" in said, said


def test_a_second_payer_that_paid_more_than_the_other_lines_share_owes_nothing(w):
    """The first payer left $60.00 here and $80.00 on the visit; the second payer paid $150.00 on the visit: $70.00 beyond the visit's own share."""
    f = _two_lines(w, other=(80, [("CO", "45", 220)]), code="99214", pays=150)
    assert (f["work_state"], f["state_rule"]) == ("done", "second_paid_the_claims_share"), (f["work_state"], f["state_rule"], f["state_basis"])
    said = f["state_basis"]
    assert f"{NAME} paid $150.00 on this claim's 99214, more than the $140.00 {MED835} left on the claim" in said, said


@pytest.mark.parametrize("case", ["it paid a part", "it took the payment back", "the payment is the other line's own share", "a little beyond the other line's share",
                                  "the first payer refused the other line and it paid its own price there"])
def test_what_it_paid_on_another_line_settles_nothing_less(w, case):
    f = _two_lines(w, **{"it paid a part": dict(pays=59), "it took the payment back": dict(back=True),
                         "the payment is the other line's own share": dict(other=(60, [("CO", "45", 300)])),
                         "a little beyond the other line's share": dict(other=(80, [("CO", "45", 220)]), pays=120),
                         "the first payer refused the other line and it paid its own price there": dict(pays=210)}[case])
    assert f["work_state"] == "work_now", (f["work_state"], f["state_rule"], f["state_basis"])


def test_an_open_balance_on_emas_line_keeps_it_on_the_list(w):
    """EMA still shows this line's money open: a person has to see where the payment went."""
    first_payer(w, 8, payer=MED835, lines=[(S, "17311", 600, 240, [("CO", "45", 300), ("PR", "2", 60)], {"allowed_cents": 30000}),
                                           (S, "17312", 700, 0, [("CO", "150", 700)])])
    second_835(w, 1, "2026-05-20", [(S, "17311", 600, 0, [("CO", "96", 600)]), (S, "17312", 700, 60, [("OA", "94", 640)])])
    kk = dict(second=SEC, primary=P["medicare"], payer=P["medicare"])
    w.load(ema_claim(8, paid=240, co45=300, cpt="17311", amount=600, **kk) + ema_claim(8, paid=None, co45=0, cpt="17312", amount=700, **kk) + [late(D(2026, 7, 8))])
    w.run("2026-07-10")
    f = _refusal(w, "17311")
    assert f["state_rule"] != "second_paid_the_claims_share", (f["work_state"], f["state_basis"])


# ================================================================================== it counted the line into another code
def _recoded(w, *, first=True):
    """The first payer paid G6001 as billed; the second payer answered it as 77401 and paid nothing (CO-97)."""
    remit(w.s, trace="CHK-USUAL", paid_on="2026-02-20", payer=SEC, claims=[      # (what that payer usually allows for the code)
        {"pcn": F.claim_id(300 + i), "last": f"PERSON{i}", "member": f"MEMBER{i:06d}",
         "lines": [(f"2026-01-{i + 1:02d}", "G6001", 150, 120, [("CO", "45", 30)], {"allowed_cents": 12000})]} for i in range(25)])
    if first:
        first_payer(w, 8, payer=MED835, lines=[(S, "G6001", 150, 120, [("PR", "2", 30)], {"allowed_cents": 15000}),
                                               (S, "77401", 35, 28, [("PR", "2", 7)], {"allowed_cents": 3500})])      # (that code is a line of its own too)
    second_835(w, 1, "2026-05-20", [(S, "77401", 150, 0, [("CO", "97", 150)], {"original_procedure_code": "G6001"})], status="2" if first else "1")
    w.load([late(D(2026, 7, 8))])
    w.run("2026-07-10")
    f = _refusal(w, "77401")
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    try:
        step = story.next_step(w.conn, f["finding_id"], today="2026-07-10")
    finally:
        w.conn.row_factory = was
    return f, step["action"], " ".join(step["steps"])


def test_a_share_a_second_payer_counted_into_another_code_is_asked_for_as_the_first_payer_paid_it(w):
    """The coding is no question: the first payer paid the code as billed. What is missing is the second payer's part of it."""
    f, action, steps = _recoded(w)
    assert (f["signal"], f["work_state"], f["shortfall_cents"]) == ("CODE_CHANGED", "work_now", 3000), (f["signal"], f["work_state"], f["shortfall_cents"])
    assert action.startswith(f"Ask {NAME} to process G6001 as the second payer: {MED835} paid it as billed on Apr 1, 2026 and left $30.00"), action
    assert "answered it as 77401" in action and "Compare the note" not in action, action
    assert f"Send {MED835}'s remittance" in steps, steps
