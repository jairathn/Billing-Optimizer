"""
A Medicaid plan that comes second says "not ours to pay, send it to the right payer" (CO-109), though the payer before it had answered (the past
dates run again, 1 Jan 2027).

A Medicare Advantage plan allowed a visit and put it on the patient's deductible; the state's Medicaid refused the claim with CO-109. The patient owes
nothing (a Medicaid member), and nothing was left to send elsewhere. The rules closed the visit as the patient's share, and where it stayed open its page
sent the claim to the plan that had answered it. The program paid two of three such visits within three months.

Every row is invented; each story runs on the server's file store, the compact in-memory store, and that store's image opened again.
"""
from __future__ import annotations

import datetime as dt
import sqlite3

import pytest

from remitwatch import story
from tests import ema_fixtures as F
from tests.test_detect_second_payer_more import S, ema_claim, first_payer, late, pay, w  # noqa: F401
from tests.test_second_payer_read_by_hand import second_835

D = dt.date
TODAY = "2026-07-10"
PLAN, MEDICAID = ("HUMANA GOLD PLUS", "Humana Gold Plus"), ("KENTUCKY MEDICAID", "Kentucky Medicaid")
SUPPLEMENT = ("AARP MEDICARE SUPPLEMENT", "AARP Medicare Supplement")


def remarks(w, tk, *codes):
    for r in codes:
        w.conn.execute("""INSERT INTO remarks (transaction_key, claim_key, line_key, level, qualifier, code)
                          SELECT transaction_key, claim_key, line_key, 'line', 'HE', ? FROM lines WHERE transaction_key = ?""", (r, tk))
    w.conn.commit()


def refused_second(w, carc, *notes, second=MEDICAID, paid=0, answered=True, on="2026-07-01", status="4", again=None, first=PLAN):
    """The first plan allowed the $150 visit at $90 on June 20: nothing paid and $90 on the deductible, or $72 paid and $18 of coinsurance. Then the second
    plan refused it. `again`: what the second plan paid since."""
    left, why = (18, "2") if paid else (90, "1")
    if answered:
        tk = first_payer(w, 8, payer=first[0], paid_on="2026-06-20", lines=[(S, "99213", 150, paid, [("CO", "45", 60), ("PR", why, left)], {"allowed_cents": 9000})])
        remarks(w, tk, "N781" if not paid else "N782")
    said = [second_835(w, 1, on, [(S, "99213", 150, 0, [("CO", carc, 150)])], payer=second[0], status=status)]
    remarks(w, said[0], *notes)
    if again:
        said.append(second_835(w, 2, "2026-07-06", [(S, "99213", 150, again, [("CO", "45", 150 - again)], {"allowed_cents": again * 100})], payer=second[0]))
    if second is MEDICAID:
        w.conn.executemany("UPDATE claims SET claim_filing_indicator = 'MC' WHERE transaction_key = ?", [(t,) for t in said])
        w.conn.commit()
    kk = dict(second=second[1], primary=first[1], payer=first[1])
    # (the refusal's own $0 posting ties it to its charge, as EMA posts it)
    own = [pay(F.link_no(8), F.check_no(701), 0, cpt="99213", posted=D(2026, 7, 2), payer=second[1], primary=first[1], secondary=second[1], patient=2)]
    w.load(ema_claim(8, paid=paid if answered else None, co45=60 if answered else 0, posted=D(2026, 6, 22), **kk) + own + [late(D(2026, 7, 8))])
    w.run(TODAY)


def rows(w):
    return [f for f in w.items("COALESCE(stale, 0) = 0") if f["signal"] not in ("REMIT_NOT_POSTED", "SECONDARY_NOT_BILLED")]


def page(w, f):
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    try:
        got = story.explain(w.conn, f["finding_id"], today=TODAY)
    finally:
        w.conn.row_factory = was
    return got["next_step"]["action"], " ".join(got["next_step"]["steps"]), got["verdict"]["sentence"]


@pytest.mark.parametrize("notes", [("N255", "N36"), ()], ids=["as Kentucky writes it", "with no remark"])
def test_it_goes_back_to_the_plan_with_the_first_answer(w, notes):
    refused_second(w, "109", *notes)
    got = [(f["carc"], f["work_state"], f["shortfall_cents"]) for f in rows(w)]
    assert got == [("109", "work_now", 9000)], got
    action, steps, verdict = page(w, rows(w)[0])
    assert action.startswith("Send Medicaid KY the claim again as second payer, with Humana Medicare Advantage's remittance"), action
    assert "left $90.00 on the patient (deductible)" in steps and "Send the claim to Humana" not in action + steps, steps
    assert "bill the patient" not in (action + steps + verdict).lower(), (action, steps, verdict)


def test_paid_since_it_is_done(w):
    refused_second(w, "109", "N255", "N36", again=70)
    assert [f["work_state"] for f in rows(w) if f["work_state"] not in ("done", "accepted")] == [], rows(w)


def test_with_no_answer_of_another_plan_the_claim_goes_to_that_plan(w):
    """CO-109 from the only payer that has answered means what it says: the other plan EMA lists gets the claim."""
    refused_second(w, "109", answered=False)
    action, steps, _verdict = page(w, next(f for f in rows(w) if f["carc"] == "109"))
    assert action.startswith("Send the claim to Humana"), action


def test_an_answer_that_came_after_the_refusal_is_none_it_had(w):
    """The plan refused it ten days before the other one answered: "not ours" was right that day, and what that answer left is asked for apart."""
    refused_second(w, "109", on="2026-06-10")
    assert not [f for f in rows(w) if f["work_state"] == "work_now" and "again as second payer" in page(w, f)[0]], [page(w, f) for f in rows(w)]


def test_a_supplements_word_of_that_kind_ends_it_as_before(w):
    """Other insurers' "not ours" after the first one's answer was their last word every time: the deductible is the patient's."""
    refused_second(w, "109", second=SUPPLEMENT)
    assert [(f["work_state"], f["state_rule"]) for f in rows(w)] == [("done", "applied_to_patient_share")], [(f["work_state"], f["state_rule"]) for f in rows(w)]


def test_a_managed_plan_it_names_is_still_to_be_found(w):
    """CO-24: a managed care plan had the patient. It is never the plan that answered first, whose remittance goes with the claim."""
    refused_second(w, "24")
    action, steps, _verdict = page(w, next(f for f in rows(w) if f["carc"] == "24"))
    assert action.startswith("Find the plan that covered the patient on Mar 2, 2026") and "Humana" not in action, action
    assert "the state's Medicaid check names the managed care plan" in steps, steps
    assert "Send Humana Medicare Advantage's remittance with it: the plan that covered the day pays only its part of what is left" in steps, steps
