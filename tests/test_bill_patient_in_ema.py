"""
"Bill the patient" only while EMA still holds the money on the insurance side (the owner's order of 8 Dec 2026: the
first claim a biller opened said "bill the patient" for a patient EMA had already billed). A patient-group denial
(decision 2 of 26 Nov: PR-288, PR-49, PR-204) and every other rule of the bill-the-patient category
(states.BILL_PATIENT_RULES) reads what EMA's own reports hold before the item is put in Work now, in this order, each
with its dated proof rows:

  1  EMA's line shows an insurance payment posted after the denial and nothing open, nothing written off beside it:
     done, settled by insurance;
  2  the patient paid what the payer put on them: done (part of it: Work now for the rest, as before);
  3  EMA wrote the patient's share off: not Work now. One a person posted (a day no remittance was posted) is that
     person's decision, on the owner's report of staff write-offs; one EMA's posting rule made the day it posted a
     remittance is nobody's decision and is counted with the money given up without a decision (the owner's rule 2);
  4  EMA's newest A/R holds the balance on the patient's side (party Patient, tied to the line by the patient's keyed
     name, the date and the code, only when they name one patient): the patient was billed in EMA, done;
  5  EMA's newest A/R holds nothing for the service on either side and EMA's line is closed (a charge on it, EMA's
     Production report from after the answer): settled in EMA, done;
  6  money EMA still holds on the insurance side (the A/R's insurance row) is the work: Work now, "bill the patient".

Where EMA's reports cannot tell (no line, no A/R covering the date), the item is decided as before. A person's decision
is never overwritten. Every patient, claim, check, payer and amount is invented (tests/ema_fixtures.py and the builders
of tests/test_states.py); each case runs on the server's file store and on the compact image the serverless site builds.
"""
from __future__ import annotations

import ast
import os
import re

import pytest

from remitwatch import actions, selfcheck, settled, states, story
from remitwatch.detect import Detector
from tests import ema_fixtures as F
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import (SVC, D, P, _env, adj, charge, denied, item, later, ledger, line_key, ln, load,  # noqa: F401
                               pay, patient_pay, remit)

TODAY = "2026-11-25"
AR_DAY = D(2026, 11, 15)            # the newest A/R's date: the newest aging date its rows carry
AR_ISO = AR_DAY.isoformat()
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def st(s, today: str = TODAY, fid: str = "F1") -> dict:
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone())
    return states.state_of(s.conn, f, today=today)


def denial(s, *, reason: str = "204", signal: str = "DENIED_PLAN_EXCLUSION", group: str = "PR", amount: int = 150,
           payer_kind: str = "commercial", deadline: str = "2026-09-24") -> str:
    """Blue Cross put the $150.00 visit of Mar 2 on the patient on Mar 28 (PR-<reason>): a patient-group denial as archive
    rule 8 raises it."""
    tk = denied(s, reason=(group, reason), charge_=amount)
    item(s, signal=signal, category="denial", carc=reason, carc_group=group, procedure_code="99213", billed_code="99213",
         charge_cents=amount * 100, expected_cents=amount * 100, shortfall_cents=amount * 100, payment_date="2026-03-28",
         line_key=line_key(s, tk), claim_key=f"{tk}-0", transaction_key=tk, appeal_deadline=deadline, payer_kind=payer_kind,
         evidence={"carc_group": group, "archive_rule": {"rule": "pr_group_denials", "action": "raise_item", "strength": "proven"}})
    return tk


def ema(s, ledger, tmp_path, *more, ar=None, status="Resolved/Other", answer=True):
    """EMA's line for the visit: the $150.00 charge and (`answer`) the payer's $0 answer posted Mar 31 under its 835's
    check, then `more` postings; EMA's Production report runs through Nov 20; `ar`: the rows of EMA's newest A/R."""
    rows = [charge(F.link_no(1), amount=150)] + ([pay(F.link_no(1), F.check_no(1), 0, posted=D(2026, 3, 31), status=status)]
                                                 if answer else []) + [*more, later(posted=D(2026, 11, 20))]
    load(s, ledger, tmp_path, rows, ar_rows=ar)


def patient_row(amount=150.0, **kw) -> dict:
    """The visit on EMA's A/R on the patient's side: a self-pay row (EMA names no claim on it)."""
    return F.ar_row(**dict(dict(party="Patient", coverage="Self-Pay", current=amount, svc=SVC, cpt="99213", aging=AR_DAY), **kw))


def insurance_row(amount=150.0, **kw) -> dict:
    """The visit on EMA's A/R on the insurance side: Blue Cross's claim, denied, the money still on the payer."""
    return F.ar_row(**dict(dict(party="Insurance", coverage="Primary", claim=F.claim_id(1), link=F.link_no(1), current=amount,
                                denial=amount, status="Denied", svc=SVC, cpt="99213", aging=AR_DAY), **kw))


def other_row() -> dict:
    """Another patient's claim on the same A/R: the A/R covers the year and holds nothing for this visit."""
    return F.ar_row(party="Insurance", coverage="Primary", claim=F.claim_id(5), link=F.link_no(5), patient=2, current=80.0,
                    svc=D(2026, 10, 1), cpt="99214", aging=AR_DAY)


def rows_of(x: dict, source: str) -> list[dict]:
    return [r for r in x.get("evidence") or [] if r.get("source") == source]


def closure(x: dict) -> str | None:
    """Where the Results tab's open book counts the item once it leaves the lists (results._closure)."""
    from remitwatch import results
    return results._closure({}, {"work_state": x["work_state"], "status": "open", "state_basis": x["state_basis"],
                                 "state_rule": x["rule"]}, 0)


# ================================================================= 4: the patient was billed in EMA (the owner's example)
def test_the_balance_ema_moved_to_the_patient_is_not_work_now(store, ledger, tmp_path):
    """The owner's example (8 Dec 2026): Blue Cross put the visit on the patient (PR-204) and the practice billed the
    patient in EMA: EMA's newest A/R (Nov 15) holds the $150.00 on the patient's own account, none of it on the insurance
    side. Nothing is left to bill: done, with the A/R row and its date as proof, sized at what the payer put on the
    patient. It used to say "Bill the patient $150.00"."""
    denial(store)
    ema(store, ledger, tmp_path, ar=[patient_row(), other_row()])
    x = st(store)
    assert (x["work_state"], x["rule"]) == ("done", "patient_billed_in_ema"), (x["rule"], x["state_basis"])
    ar = rows_of(x, "ar")
    assert ar and ar[0]["date"] == AR_ISO and "$150.00" in ar[0]["text"] and "patient" in ar[0]["text"].lower(), ar
    assert "A/R" in x["state_basis"] and "Nov 15, 2026" in x["state_basis"], x["state_basis"]
    assert (x.get("size_cents"), x.get("size_by")) == (15000, "patient_share")
    assert x["route"] == "nothing" and x["rule"] in states.PATIENT_SIDE_RULES and x["rule"] in states.SIZED_DONE_RULES
    n = story.next_step(store.conn, "F1", today=TODAY)
    assert n["action"].startswith("Nothing to do:") and not {"billed_patient", "mark_billed", "log_outcome"} & set(n["buttons"]), n
    # what EMA's line still shows open is the patient's own balance, which EMA's statements collect: never a statement from here
    assert any("the patient's own balance, which EMA's statements collect" in s for s in n["steps"]), n["steps"]
    v = story.explain(store.conn, "F1", today=TODAY)["verdict"]
    assert v["state"] == "done" and v["rows"] and "A/R" in v["sentence"], v
    assert closure(x) == "patient"          # moved to the patient, on the Results tab


@pytest.mark.parametrize("held", ["the patient's account", "the plan's claim"])
def test_a_medicaid_members_bill_comes_off_their_account(store, ledger, tmp_path, held):
    """A member of a Medicaid plan is never billed for a missing referral, and EMA holds the whole visit on the member's own account: a
    statement goes out for it. The step to get the referral was right and said nothing of that (the read of 29 Dec 2026)."""
    denial(store, reason="288", signal="DENIED_REFERRAL", payer_kind="medicaid", deadline="2027-01-31")
    store.conn.execute("UPDATE findings SET payer_group=? WHERE finding_id='F1'", ("Testcare Health Medicaid",))
    store.conn.commit()
    ema(store, ledger, tmp_path, ar=[patient_row() if held == "the patient's account" else insurance_row(), other_row()])
    x = st(store)
    assert x["work_state"] == "work_now", (x["rule"], x["state_basis"])
    n = story.next_step(store.conn, "F1", today=TODAY)
    assert n["action"].startswith("Get a retroactive referral and send a corrected claim"), n["action"]
    off = [s for s in n["steps"] if "own account" in s]
    if held == "the patient's account":
        assert off == ["EMA's A/R of Nov 15, 2026 holds $150.00 of this visit on the patient's own account: move it back to the plan's claim, so that no "
                       "statement goes out for it."], n["steps"]
    else:
        assert not off, off


def test_the_balance_still_on_the_insurance_side_is_the_work(store, ledger, tmp_path):
    """The control: EMA's newest A/R holds the $150.00 on Blue Cross's claim (denied), none on the patient: moving it to
    the patient's side is the work, so it stays "Bill the patient", the A/R row among its proof and named in its step."""
    denial(store)
    ema(store, ledger, tmp_path, ar=[insurance_row()], status="Denied")
    x = st(store)
    assert (x["work_state"], x["rule"], x["route"]) == ("work_now", "bill_patient_denial", "bill_patient"), x["state_basis"]
    ar = rows_of(x, "ar")
    assert ar and ar[0]["date"] == AR_ISO and "insurance side" in ar[0]["text"], ar
    n = story.next_step(store.conn, "F1", today=TODAY)
    assert n["action"].startswith("Bill the patient $150.00"), n["action"]
    assert any("insurance side" in s and "Nov 15, 2026" in s for s in n["steps"]), n["steps"]


def test_a_denied_line_ema_still_lists_with_nothing_open_holds_no_money_on_the_payers_claim(store, ledger, tmp_path):
    """EMA's A/R export lists denied lines whatever their age: Blue Cross's claim for the visit is still on it, Denied, with
    a $150.00 denial amount and nothing open on the payer's side, while the $150.00 sits on the patient's own account. The
    denial amount is no money the payer's claim holds: billed in EMA, done."""
    denial(store)
    ema(store, ledger, tmp_path, ar=[patient_row(), insurance_row(0.0, denial=150.0), other_row()], status="Denied")
    x = st(store)
    assert (x["work_state"], x["rule"]) == ("done", "patient_billed_in_ema"), (x["rule"], x["state_basis"])


def test_another_service_of_the_claim_on_the_payers_side_is_not_this_ones(store, ledger, tmp_path):
    """The claim's other service (11102 the same day) is still on Blue Cross's claim on EMA's newest A/R; the visit's own
    $150.00 is on the patient's own account. Only the visit's own rows decide: billed in EMA, done."""
    denial(store)
    ema(store, ledger, tmp_path, ar=[patient_row(), insurance_row(80.0, cpt="11102", denial=0.0, status="Payment Pending"), other_row()])
    x = st(store)
    assert (x["work_state"], x["rule"]) == ("done", "patient_billed_in_ema"), (x["rule"], x["state_basis"])


def test_money_on_both_sides_stays_work_while_the_insurance_side_holds_any(store, ledger, tmp_path):
    """EMA moved $50.00 to the patient and still holds $100.00 on Blue Cross's claim: the insurance side still holds money,
    so it is still the work."""
    denial(store)
    ema(store, ledger, tmp_path, ar=[patient_row(50.0), insurance_row(100.0)], status="Denied")
    x = st(store)
    assert (x["work_state"], x["rule"]) == ("work_now", "bill_patient_denial"), x["state_basis"]


def test_a_credit_on_the_ar_holds_no_money(store, ledger, tmp_path):
    """A credit row holds no money to move or bill: Blue Cross's claim showing a credit is not money on the insurance side
    (the patient's own account holds the $150.00: billed in EMA, done), and a credit on the patient's account is no bill
    (the item stays the work)."""
    denial(store)
    ema(store, ledger, tmp_path, ar=[patient_row(), insurance_row(20.0, btype="Credit", denial=0.0), other_row()])
    x = st(store)
    assert (x["work_state"], x["rule"]) == ("done", "patient_billed_in_ema"), (x["rule"], x["state_basis"])


def test_a_credit_on_the_patients_account_is_no_bill_on_it(store, ledger, tmp_path):
    denial(store)
    ema(store, ledger, tmp_path, ar=[patient_row(150.0, btype="Credit"), other_row()])
    x = st(store)
    assert (x["work_state"], x["rule"]) == ("work_now", "bill_patient_denial"), (x["rule"], x["state_basis"])


@pytest.mark.parametrize("where", ["two_on_emas_lines", "two_on_the_ar"])
def test_a_patient_row_two_people_of_one_name_could_own_is_tied_to_neither(store, ledger, tmp_path, where):
    """EMA's A/R names no claim on a patient's row: it is tied to the item's line by the patient's keyed name, the date and
    the code. Two people of one name seen the same day for the same code cannot be told apart that way: another patient
    called the same (another birth date) has her own 99213 of Mar 2 on EMA's lines, or EMA's A/R holds two patient rows of
    that name under two record numbers. Neither row is the item's: it stays "bill the patient" (never closed on a guess)."""
    denial(store)
    if where == "two_on_emas_lines":
        ema(store, ledger, tmp_path, charge(F.link_no(7), amount=150, dob=D(1990, 5, 5)), ar=[patient_row(), other_row()])
    else:
        ema(store, ledger, tmp_path, ar=[patient_row(), patient_row(mrn="TSTMRN0099"), other_row()])
    x = st(store)
    assert (x["work_state"], x["rule"]) == ("work_now", "bill_patient_denial"), (where, x["rule"], x["state_basis"])
    assert not [r for r in x["evidence"] if r.get("kind") == "ar_patient"], x["evidence"]


def test_a_patient_row_of_a_full_export_counts_its_older_aging_buckets(store, ledger, tmp_path):
    """The A/R export with every aging bucket (what RemitWatch asks EMA support for): the patient's $150.00 sits in the
    31-60 day bucket, nothing in the current one. It is still on the patient's own account: billed in EMA, done, worth the
    $150.00."""
    denial(store)
    old = {"31-60 A/R ($) (Aging)": 150.0}
    ema(store, ledger, tmp_path, ar=[patient_row(0.0, buckets=old), dict(other_row(), **{"31-60 A/R ($) (Aging)": 0.0})])
    x = st(store)
    assert (x["work_state"], x["rule"], x.get("size_cents")) == ("done", "patient_billed_in_ema", 15000), (x["rule"], x["state_basis"])
    assert "$150.00" in x["state_basis"], x["state_basis"]
    rows = [r for r in story.item_story(store.conn, "F1")["rows"] if "ar_patient" in r["tags"]]
    assert rows and "balance $150.00 on the patient's own account" in rows[0]["text"], rows


def test_the_rest_a_second_payer_left_on_the_patients_account_is_billed_in_ema(store, ledger, tmp_path):
    """Testcare paid $110.00 of the visit on Apr 20 on a check no 835 on file carries, and EMA's newest A/R holds the $40.00
    left on the patient's own account: the patient was billed in EMA for what is open, done, worth the $40.00 (never the
    $150.00 Blue Cross put on the patient, which the payment brought down)."""
    denial(store)
    ema(store, ledger, tmp_path, pay(F.link_no(1), F.check_no(2), 110, posted=D(2026, 4, 20), payer=P["commercial"],
                                     secondary=P["commercial"]), ar=[patient_row(40.0), other_row()])
    x = st(store)
    assert (x["work_state"], x["rule"], x.get("size_cents")) == ("done", "patient_billed_in_ema", 4000), (x["rule"], x["state_basis"])
    assert "$40.00" in x["state_basis"], x["state_basis"]


def test_the_rest_a_person_left_after_writing_part_off_stays_a_persons_call(store, ledger, tmp_path):
    """The control: a person took $110.00 of the patient's share off in EMA on Jun 15 (a courtesy adjustment) and the A/R
    holds the other $40.00 on the patient's own account. A write-off took the rest off, not a payment: the item stays
    "bill the patient", its step naming the write-off, for a person to decide (never closed with the write-off unowned)."""
    denial(store)
    ema(store, ledger, tmp_path, adj(F.link_no(1), "Adjustment - Courtesy", 110, posted=D(2026, 6, 15)),
        ar=[patient_row(40.0), other_row()])
    x = st(store)
    assert (x["work_state"], x["rule"]) == ("work_now", "bill_patient_denial"), (x["rule"], x["state_basis"])
    n = story.next_step(store.conn, "F1", today=TODAY)
    assert any("$110.00 off" in s for s in n["steps"]), n["steps"]


def test_an_ar_from_before_the_denial_tells_nothing(store, ledger, tmp_path):
    """A patient row on an A/R older than the payer's answer (Mar 20, before the denial of Mar 28) is not the move to the
    patient this denial asks for: no A/R covers the denial, so it is decided as before (bill the patient)."""
    denial(store)
    ema(store, ledger, tmp_path, ar=[patient_row(aging=D(2026, 3, 20), svc=SVC)])
    x = st(store)
    assert (x["work_state"], x["rule"]) == ("work_now", "bill_patient_denial"), x["state_basis"]


def test_with_no_ema_line_and_no_report_covering_the_date_it_still_cannot_be_checked(store):
    """EMA's reports cannot tell (no line, no Production report and no A/R covering the date): today's can't-check, with
    its dollars, never a bill on a guess and never done on a guess."""
    denial(store)
    x = st(store)
    assert (x["work_state"], x["rule"]) == ("cant_check", "cant_check_patient"), x["state_basis"]


# ============================================================================ 1: insurance paid after the denial
def test_insurance_paid_after_the_denial_and_nothing_open_is_settled(store, ledger, tmp_path):
    """The patient's second plan paid $100.00 on Apr 20, after Blue Cross's PR-204 of Mar 28, and took $50.00 off under
    its contract: EMA's line has nothing open. Nothing is left to bill and nobody's work is needed: done, settled by
    another payer, the posting and EMA's line reconciled to the cent as proof (it used to stay on Work now as "EMA shows
    this line settled: find which payer paid")."""
    denial(store)
    ema(store, ledger, tmp_path,
        pay(F.link_no(1), F.check_no(2), 100, posted=D(2026, 4, 20), payer=P["commercial"], secondary=P["commercial"]),
        adj(F.link_no(1), "CO-45", 50, posted=D(2026, 4, 20), contractual=True, payer=P["commercial"], secondary=P["commercial"]),
        ar=[other_row()])
    x = st(store)
    assert (x["work_state"], x["rule"]) == ("done", "insurance_paid_after_denial"), (x["rule"], x["state_basis"])
    assert x["state_basis"].startswith("Settled by another payer after the denial: EMA shows $100.00 paid by"), x["state_basis"]
    kinds = {r["kind"]: r for r in x["evidence"]}
    assert kinds["payment"]["date"] == "2026-04-20" and "$100.00" in kinds["payment"]["text"], x["evidence"]
    assert "reconcile" in kinds and "open $0" in kinds["reconcile"]["text"], kinds.get("reconcile")
    assert x["route"] == "nothing"
    n = story.next_step(store.conn, "F1", today=TODAY)
    assert n["action"].startswith("Nothing to do: Settled by another payer after the denial"), n["action"]
    assert {"mark_done", "log_outcome"} <= set(n["buttons"]), n["buttons"]       # the payment can be logged as what came
    v = story.explain(store.conn, "F1", today=TODAY)["verdict"]
    assert v["state"] == "done" and v["rows"], v
    assert closure(x) == "secondary"        # settled by another payer, on the Results tab


def test_a_share_written_off_beside_the_second_payers_payment_is_counted_not_settled(store, ledger, tmp_path):
    """Testcare paid $80.00 on Apr 20 and took $50.00 off under its contract, and EMA's posting rule wrote off the $20.00
    Testcare put on the patient (PR-2) the same day: the line closed. The payment alone did not leave nothing open; the
    write-off of the patient's share did, and nobody decided it: counted with the money given up without a decision,
    worth the $20.00, with the day and the reason (never "settled by another payer" with the write-off unowned)."""
    denial(store)
    ema(store, ledger, tmp_path,
        pay(F.link_no(1), F.check_no(2), 80, posted=D(2026, 4, 20), payer=P["commercial"], secondary=P["commercial"]),
        adj(F.link_no(1), "CO-45", 50, posted=D(2026, 4, 20), contractual=True, payer=P["commercial"], secondary=P["commercial"]),
        adj(F.link_no(1), "PR-2", 20, posted=D(2026, 4, 20), payer=P["commercial"], secondary=P["commercial"]), ar=[other_row()])
    x = st(store)
    assert (x["work_state"], x["rule"]) == ("done", "share_written_off_in_ema"), (x["rule"], x["state_basis"])
    assert x["written_off"] == {"cents": 2000, "on": "2026-04-20", "when": "at_posting", "kind": "patient_share"}, x.get("written_off")
    assert "PR-2" in x["state_basis"] and "$20.00" in x["state_basis"], x["state_basis"]


def test_the_payers_own_remittance_of_its_answer_is_never_a_payment_after_it():
    """What came after the answer (states.paid_after): EMA posts the payer's own remittance of the answer a few days after
    the answer's date, under its check or tied to its 835. That posting is the answer itself, never a payment after it;
    nor is one posted before the answer. Only Testcare's payment of Apr 20 is."""
    fx = {"item": {"line_key": "L1", "claim_key": "C1", "transaction_key": "TX1"},
          "r835": {"rows": [{"line_key": "L1", "claim_key": "C1", "trace": F.check_no(1), "status": "1"}]},
          "ema": {"pays": [{"check": F.check_no(1), "posted": "2026-03-31", "cents": 5000, "trace_key": None},
                           {"check": "PAPER-7", "posted": "2026-04-02", "cents": 1000, "trace_key": "TX1"},
                           {"check": F.check_no(2), "posted": "2026-04-20", "cents": 10000, "trace_key": None},
                           {"check": F.check_no(3), "posted": "2026-03-20", "cents": 2000, "trace_key": None}]}}
    assert [p["check"] for p in states.paid_after(fx, "2026-03-28")] == [F.check_no(2)]


@pytest.mark.parametrize("came, cents, since", [("2026-03-20", 7200, False), ("2026-03-28", 7200, False), ("2026-03-29", 7200, True), ("2026-03-20", -7200, True),
                                                (None, 7200, True)], ids=["before", "the same day", "after", "a takeback", "no remittance on file"])
def test_a_payment_came_the_day_its_remittance_says(came, cents, since):
    """EMA posted the first payer's payment in April, weeks after its remittance. The next payer had refused the share on Mar 28."""
    fx = {"item": {"line_key": "L1", "claim_key": "C1", "transaction_key": "TX1"}, "r835": {"rows": []},
          "ema": {"pays": [{"check": F.check_no(4), "posted": "2026-04-25", "cents": cents, "trace_key": "TX9", "trace_date": came}]}}
    assert bool(states.paid_after(fx, "2026-03-28")) is since


def test_insurance_money_that_leaves_the_balance_open_settles_nothing(store, ledger, tmp_path):
    """The control: the second plan paid $40.00 and $110.00 is still open on EMA's line, on Blue Cross's claim on the
    newest A/R: the money is still on the insurance side, so it stays the work."""
    denial(store)
    ema(store, ledger, tmp_path,
        pay(F.link_no(1), F.check_no(2), 40, posted=D(2026, 4, 20), payer=P["commercial"], secondary=P["commercial"]),
        ar=[insurance_row(110.0)], status="Denied")
    x = st(store)
    assert x["work_state"] == "work_now" and x["rule"] != "insurance_paid_after_denial", (x["rule"], x["state_basis"])


# =============================================================================== 2: the patient paid (as before)
def test_the_patient_paid_it_all_is_done(store, ledger, tmp_path):
    """The patient paid all $150.00: done, settled by the patient (as before, whichever A/R is on file)."""
    denial(store)
    ema(store, ledger, tmp_path, patient_pay(150, posted=D(2026, 5, 4)), ar=[other_row()])
    x = st(store)
    assert x["work_state"] == "done" and x["rule"] in ("patient_paid", "moved_to_patient"), (x["rule"], x["state_basis"])
    assert x["state_basis"].startswith(("Paid by the patient", "Settled by the patient")), x["state_basis"]


def test_the_rest_after_a_part_payment_billed_in_ema_is_done(store, ledger, tmp_path):
    """The patient paid $90.00 and EMA's newest A/R holds the other $60.00 on the patient's account: the rest was billed in
    EMA, done, sized at the $60.00."""
    denial(store)
    ema(store, ledger, tmp_path, patient_pay(90, posted=D(2026, 5, 4)), ar=[patient_row(60.0)])
    x = st(store)
    assert (x["work_state"], x["rule"]) == ("done", "patient_billed_in_ema"), x["state_basis"]
    assert x.get("size_cents") == 6000, x.get("size_cents")


def test_the_rest_after_a_part_payment_not_billed_in_ema_is_still_billed_from_here(store, ledger, tmp_path):
    """The same $90.00 paid, and the newest A/R holds nothing for the visit while EMA's line still shows $60.00 open: the
    $60.00 left is still billed from here (Work now for the rest, as before)."""
    denial(store)
    ema(store, ledger, tmp_path, patient_pay(90, posted=D(2026, 5, 4)), ar=[other_row()])
    x = st(store)
    assert (x["work_state"], x["rule"]) == ("work_now", "bill_patient_denial"), x["state_basis"]
    assert "the $60.00 left" in x["state_basis"], x["state_basis"]


# ==================================================================================== 3: the share written off
def test_a_share_emas_posting_rule_wrote_off_is_counted_as_given_up_not_work(store, ledger, tmp_path):
    """EMA's posting rule wrote the patient's $150.00 off (PR-204) on Mar 31, the day it posted Blue Cross's answer, and
    the line closed. Nobody decided it, so it is the owner's rule 2: not Work now, counted with the money given up without
    a decision, with when EMA's rows say it happened. It used to stay on Work now as "Bill the patient $150.00"."""
    denial(store)
    ema(store, ledger, tmp_path, adj(F.link_no(1), "PR-204", 150, posted=D(2026, 3, 31)), ar=[other_row()])
    x = st(store)
    assert (x["work_state"], x["rule"]) == ("done", "share_written_off_in_ema"), (x["rule"], x["state_basis"])
    assert "Mar 31, 2026" in x["state_basis"] and "posting rule" in x["state_basis"], x["state_basis"]
    assert "given up without a decision" in x["state_basis"], x["state_basis"]
    wo = [r for r in x["evidence"] if r["kind"] == "write_off"]
    assert wo and wo[0]["date"] == "2026-03-31" and "$150.00" in wo[0]["text"] and "PR-204" in wo[0]["text"], x["evidence"]
    assert x["written_off"] == {"cents": 15000, "on": "2026-03-31", "when": "at_posting", "kind": "patient_share"}, x.get("written_off")
    assert x["rule"] not in settled.STAFF_RULES
    assert closure(x) == "given_up"         # given up without a decision, never "moved to the patient"
    from remitwatch import results
    assert "given up without a decision" in results.CLOSURE_LABELS["given_up"]
    n = story.next_step(store.conn, "F1", today=TODAY)
    assert n["action"].startswith("Nothing to do: EMA's posting rule wrote the patient's $150.00 off"), n["action"]
    assert any("reverse that write-off in EMA and bill the patient" in s for s in n["steps"]) and "mark_done" in n["buttons"], n
    assert "log_outcome" not in n["buttons"], n["buttons"]          # nothing came in: never logged as a payment


def test_the_run_saves_that_write_off_where_the_given_up_figure_counts_it(store, ledger, tmp_path):
    """The run's own state step (Detector._set_states) keeps EMA's write-off of the share on the item, and the weekly figure
    of money given up without a decision (selfcheck.given_up) counts its $150.00, by payer and reason."""
    denial(store)
    ema(store, ledger, tmp_path, adj(F.link_no(1), "PR-204", 150, posted=D(2026, 3, 31)), ar=[other_row()])
    row = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    Detector(store, run_id="r1", today=TODAY)._set_states([row])
    assert (row["work_state"], row["state_rule"]) == ("done", "share_written_off_in_ema"), row["state_basis"]
    assert (row["written_off_cents"], row["written_off_when"], row["written_off_on"]) == (15000, "at_posting", "2026-03-31")
    cols = ("work_state", "state_rule", "state_basis", "written_off_cents", "written_off_when", "written_off_on", "written_off_kind",
            "written_off_source", "shortfall_cents")
    store.conn.execute(f"UPDATE findings SET {', '.join(c + '=?' for c in cols)} WHERE finding_id='F1'", [row[c] for c in cols])
    store.conn.commit()
    g = selfcheck.given_up(store.conn, today=TODAY, save=False)
    assert g["items"] == 1 and g["cents"] == 15000, g
    assert any(r["reason"] == "204" and r["payer_group"] == "Anthem / BCBS" for r in g["rows"]), g["rows"]


def test_a_share_a_person_wrote_off_later_is_that_persons_decision(store, ledger, tmp_path):
    """A person took the patient's $150.00 off in EMA on Jun 15 (a courtesy adjustment, a day no remittance was posted),
    after the second plan's $10.00 there that left the rest open: the line closed by that person's write-off, which the
    owner's report of staff write-offs counts. Not Work now, with who did it and when as EMA's rows say."""
    denial(store)
    ema(store, ledger, tmp_path,
        pay(F.link_no(1), F.check_no(2), 10, posted=D(2026, 3, 31), payer=P["commercial"], secondary=P["commercial"]),
        adj(F.link_no(1), "Adjustment - Courtesy", 140, posted=D(2026, 6, 15)), ar=[other_row()])
    x = st(store)
    assert (x["work_state"], x["rule"]) == ("done", "patient_share_written_off"), (x["rule"], x["state_basis"])
    assert "Jun 15, 2026" in x["state_basis"] and "a person" in x["state_basis"].lower(), x["state_basis"]
    assert x["rule"] in settled.STAFF_RULES and not x.get("written_off")
    ex = story.explain(store.conn, "F1", today=TODAY)
    assert ex["verdict"]["rows"], ex["verdict"]             # the write-off's own posting is named as the proof
    assert any(s.startswith("Nothing to bill: a person wrote the patient's share off in EMA") for s in ex["next_step"]["steps"]), \
        ex["next_step"]["steps"]


def test_a_write_off_the_owner_chose_to_pursue_stays_the_work(store, ledger, tmp_path):
    """The owner chose Pursue on the Write-off policy page for this payer, code and reason: the page promises "the items
    stay in the work queue", so EMA's write-off decides nothing and it stays "Bill the patient"."""
    from remitwatch import ema_checks as ec
    denial(store)
    ema(store, ledger, tmp_path, adj(F.link_no(1), "PR-204", 150, posted=D(2026, 3, 31)), ar=[other_row()])
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    ec.set_policy(store.conn, ec._pattern(f, "PR-204"), "pursue", "Owner")
    x = st(store)
    assert (x["work_state"], x["rule"]) == ("work_now", "bill_patient_denial"), (x["rule"], x["state_basis"])


# ========================================================================================= 5: settled in EMA
def test_a_closed_line_the_newest_ar_holds_nothing_for_is_settled_in_ema(store, ledger, tmp_path):
    """EMA's line is closed (Blue Cross's own contractual reduction of $150.00 posted with its answer, nothing open) and
    EMA's newest A/R, of Nov 15, holds nothing for the visit on either side: settled in EMA, done, its postings, EMA's line
    reconciled to the cent and the A/R's date as proof (never EMA's status word alone)."""
    denial(store)
    ema(store, ledger, tmp_path, adj(F.link_no(1), "CO-45", 150, posted=D(2026, 3, 31), contractual=True), ar=[other_row()])
    x = st(store)
    assert (x["work_state"], x["rule"]) == ("done", "patient_settled_in_ema"), (x["rule"], x["state_basis"])
    assert "Nov 15, 2026" in x["state_basis"], x["state_basis"]
    kinds = [r["kind"] for r in x["evidence"]]
    assert "reconcile" in kinds and "ar_none" in kinds, x["evidence"]
    assert next(r for r in x["evidence"] if r["kind"] == "ar_none")["date"] == AR_ISO
    assert closure(x) == "other"            # otherwise settled on the Results tab, never "moved to the patient"


def test_a_closed_line_with_no_ar_covering_the_date_is_decided_as_before(store, ledger, tmp_path):
    """The control: the same closed line and no A/R on file: EMA's reports do not tell whether the money moved, so the
    item is decided as before (bill the patient)."""
    denial(store)
    ema(store, ledger, tmp_path, adj(F.link_no(1), "CO-45", 150, posted=D(2026, 3, 31), contractual=True))
    x = st(store)
    assert (x["work_state"], x["rule"]) == ("work_now", "bill_patient_denial"), (x["rule"], x["state_basis"])


@pytest.mark.parametrize("why", ["no_charge_posted", "production_before_the_answer"])
def test_a_line_that_only_looks_closed_settles_nothing(store, ledger, tmp_path, why):
    """EMA's line shows nothing open, but not as a settled service: no charge was ever posted on it (only the payer's $0
    answer), or EMA's newest Production report is from Mar 20, before the payer's answer of Mar 28, so it cannot show what
    happened after. The newest A/R holding nothing for the visit says nothing either. Decided as before (bill the patient),
    never settled in EMA."""
    denial(store)
    if why == "no_charge_posted":
        rows = [pay(F.link_no(1), F.check_no(1), 0, posted=D(2026, 3, 31)), later(posted=D(2026, 11, 20))]
    else:
        rows = [charge(F.link_no(1), amount=150), adj(F.link_no(1), "CO-45", 150, posted=D(2026, 3, 10), contractual=True),
                later(posted=D(2026, 3, 20))]
    load(store, ledger, tmp_path, rows, ar_rows=[other_row()])
    x = st(store)
    assert (x["work_state"], x["rule"]) == ("work_now", "bill_patient_denial"), (why, x["rule"], x["state_basis"])


def test_a_closed_line_with_only_an_ar_older_than_the_answer_is_decided_as_before(store, ledger, tmp_path):
    """The same closed line, and the only A/R of the year is as of Mar 20, before the payer's answer of Mar 28: it cannot
    say where the money went after the answer, so its silence settles nothing (decided as before)."""
    denial(store)
    old = F.ar_row(party="Insurance", coverage="Primary", claim=F.claim_id(5), link=F.link_no(5), patient=2, current=80.0,
                   svc=D(2026, 3, 1), cpt="99214", aging=D(2026, 3, 20))
    ema(store, ledger, tmp_path, adj(F.link_no(1), "CO-45", 150, posted=D(2026, 3, 31), contractual=True), ar=[old])
    x = st(store)
    assert (x["work_state"], x["rule"]) == ("work_now", "bill_patient_denial"), (x["rule"], x["state_basis"])


# ================================================================================ a person's decision stands
def test_a_persons_billed_the_patient_and_done_are_never_overwritten(store, ledger, tmp_path):
    """A person pressed Billed the patient on Nov 20: it waits for the patient's payment, whatever EMA's A/R shows (their
    decision); a person's Done stays done by that person."""
    denial(store)
    ema(store, ledger, tmp_path, ar=[patient_row(), other_row()])
    actions.apply_status(store.conn, "F1", "appealed", "Billed the patient: statement of Nov 20", actor="Biller One",
                         at="2026-11-20T15:00:00+00:00")
    x = st(store)
    assert (x["work_state"], x["rule"]) == ("waiting", "billed_patient"), x["state_basis"]
    # two statements later, nothing paid: the person's own follow-up (another statement) stands, whatever the A/R shows
    y = st(store, today="2027-01-25")
    assert (y["work_state"], y["rule"]) == ("work_now", "patient_unpaid"), (y["rule"], y["state_basis"])
    actions.apply_status(store.conn, "F1", "resolved", "Done: billed at the front desk", 0, actor="Biller One",
                         at="2026-11-21T15:00:00+00:00")
    assert (st(store)["work_state"], st(store)["rule"]) == ("done", "person_done")


def test_a_medicaid_members_missing_referral_is_never_closed_as_billed(store, ledger, tmp_path):
    """A Medicaid plan's member is never billed for a missing referral (PR-288): the work is a retroactive referral and a
    corrected claim. EMA's A/R holding the visit on the patient's own account does not make that done (whoever put it
    there, the member owes nothing): it stays the work, as before."""
    denial(store, reason="288", signal="DENIED_REFERRAL", payer_kind="medicaid", deadline="2027-03-28")
    ema(store, ledger, tmp_path, ar=[patient_row(), other_row()])
    x = st(store)
    assert (x["work_state"], x["rule"]) == ("work_now", "bill_patient_denial"), (x["rule"], x["state_basis"])
    assert "retroactive referral" in x["state_basis"], x["state_basis"]


# ==================================================================== what the run saves, and the dashboard's copy
def test_the_dashboards_copy_shows_the_billed_in_ema_state_the_run_saved(store, ledger, tmp_path):
    """The run's own state step saves the owner's example as done, billed in EMA, and the decision log names the rule. The
    serverless dashboard reads a copy of the store that keeps no keyed name (cloud.build_serving), so it cannot tie the
    A/R's patient row to the line itself: its panel shows the state the run saved, never "bill the patient" again."""
    from remitwatch import cloud, runlog
    from remitwatch.store import Store
    denial(store)
    ema(store, ledger, tmp_path, ar=[patient_row(), other_row()])
    # the detection run's own figure for the denial (the payer's usual rate): the state's size, what moved to the patient,
    # replaces it (states.SIZED_DONE_RULES)
    store.conn.execute("UPDATE findings SET shortfall_cents=9000, expected_cents=9000 WHERE finding_id='F1'")
    store.conn.commit()
    row = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    before = runlog.snapshot_items(store.conn)
    det = Detector(store, run_id="r1", today=TODAY)
    det.state_rules = {}            # (as Detector.run starts it: the decision log's rule for each state)
    det._set_states([row])
    cols = ("work_state", "state_rule", "state_basis", "appeal_block", "shortfall_cents", "expected_cents")
    store.conn.execute(f"UPDATE findings SET {', '.join(c + '=?' for c in cols)} WHERE finding_id='F1'", [row[c] for c in cols])
    store.conn.commit()
    assert (row["work_state"], row["state_rule"], row["shortfall_cents"]) == ("done", "patient_billed_in_ema", 15000), row["state_basis"]
    runlog.record_decisions(store.conn, "r1", before, rules=getattr(det, "state_rules", {}))
    logged = store.conn.execute("SELECT kind, rule, change FROM item_decisions WHERE finding_id='F1' AND run_id='r1'").fetchall()
    assert [(k, r) for k, r, _c in logged] == [("state", "states:patient_billed_in_ema")], logged
    copy = str(tmp_path / "serving.sqlite")
    cloud.build_serving(store.conn, copy)
    served = Store(copy)
    try:
        assert served.conn.execute("SELECT COUNT(*) FROM ema_ar WHERE name_key IS NOT NULL").fetchone()[0] == 0
        x = story.explain(served.conn, "F1", today=TODAY)
        assert x["next_step"]["action"].startswith("Nothing to do: Billed to the patient in EMA"), x["next_step"]["action"]
        assert x["verdict"]["state"] == "done" and "billed_patient" not in x["next_step"]["buttons"], x["verdict"]
    finally:
        served.close()


# ========================================================================== the other routes to "bill the patient"
@pytest.mark.parametrize("side", ["patient", "insurance"])
def test_a_second_payers_share_taken_back_and_billed_in_ema_is_not_work(store, ledger, tmp_path, side):
    """Another route to "bill the patient" (states.BILL_PATIENT_RULES): a second payer's $40.00 share, taken back in full
    on Jun 1 after the first payer left it on the patient. EMA's newest A/R holds the $40.00 on the patient's account: the
    patient was billed in EMA, so it is not Work now. With the A/R holding it on the second payer's claim it stays the
    work."""
    first = remit(store, trace=F.check_no(7), paid_on="2026-03-20", payer="MEDICARE TEST",
                  claims=[{"pcn": F.claim_id(1), "received": "2026-03-05", "status": "19", "cfi": "MB",
                           "lines": [ln("99213", 150, 70, [("CO", "45", 40), ("PR", "2", 40)])]}])
    second = remit(store, trace=F.check_no(8), paid_on="2026-04-10", payer="BLUE CROSS TEST",
                   claims=[{"pcn": F.claim_id(1), "received": "2026-03-25", "status": "2",
                            "lines": [ln("99213", 150, 40, [("OA", "23", 110)])]}])
    assert first and second
    item(store, finding_id="F1", signal="TAKEBACK", category="fees", carc=None, procedure_code="99213", billed_code="99213",
         line_key=line_key(store, second), claim_key=f"{second}-0", transaction_key=second, payment_date="2026-06-01",
         expected_cents=4000, shortfall_cents=4000, appeal_deadline="2026-12-31",
         evidence={"second_payer": "Anthem / BCBS", "taken_back": {"date": "2026-06-01", "cents": 4000}})
    money = [pay(F.link_no(1), F.check_no(7), 70, posted=D(2026, 3, 24), payer=P["medicare"]),
             adj(F.link_no(1), "CO-45", 40, posted=D(2026, 3, 24), contractual=True, payer=P["medicare"]),
             pay(F.link_no(1), F.check_no(8), 40, posted=D(2026, 4, 14)), pay(F.link_no(1), F.check_no(9), -40, posted=D(2026, 6, 3))]
    held = (patient_row(40.0) if side == "patient" else
            insurance_row(40.0, coverage="Secondary", denial=0.0, status="Resolved/Other"))
    ema(store, ledger, tmp_path, *money, answer=False, ar=[held, other_row()])
    x = st(store)
    want = ("done", "patient_billed_in_ema") if side == "patient" else ("work_now", "bill_patient")
    assert (x["work_state"], x["rule"]) == want, (x["rule"], x["state_basis"])
    if side == "insurance":
        n = story.next_step(store.conn, "F1", today=TODAY)
        assert n["steps"][0].startswith("EMA's A/R of Nov 15, 2026 still holds $40.00 on the insurance side (Secondary, claim "
                                        "status Resolved/Other): move $40.00 to the patient's responsibility in EMA"), n["steps"]


def test_a_second_payers_denial_of_the_first_payers_share_billed_in_ema_is_not_work(store, ledger, tmp_path):
    """Another route (settled.applied_to_share, D2): Medicare put $127.80 of the visit on the patient's deductible and the
    supplement then denied the visit. EMA's newest A/R holds the $127.80 on the patient's own account: billed in EMA, done,
    sized at the bill. With no A/R on file it is still the patient's bill (as before)."""
    from tests.test_guard_a_settled import first_payer_share
    first_payer_share(store, ledger=ledger, tmp_path=tmp_path)
    x = st(store)
    assert (x["work_state"], x["rule"], x.get("size_cents")) == ("work_now", "bill_patient_denial", 12780), x["state_basis"]
    load(store, ledger, tmp_path, [], ar_rows=[patient_row(127.80, cpt="99214"), other_row()])
    y = st(store)
    assert (y["work_state"], y["rule"], y.get("size_cents")) == ("done", "patient_billed_in_ema", 12780), (y["rule"], y["state_basis"])


def test_a_patient_row_holding_less_than_the_first_payers_share_bills_nothing_closed(store, ledger, tmp_path):
    """The same supplement's denial, and EMA's A/R holds only $20.00 for the visit on the patient's own account while its line
    still shows the $127.80 open: what the bill asks ($127.80, the share the first payer left) is not on the patient's
    side, so it stays "bill the patient $127.80". (The bill's size is set before EMA's reports are read: the supplement's
    own answer puts nothing on the patient, so without it the bill would read as asking nothing.)"""
    from tests.test_guard_a_settled import first_payer_share
    first_payer_share(store, ledger=ledger, tmp_path=tmp_path)
    load(store, ledger, tmp_path, [], ar_rows=[patient_row(20.0, cpt="99214"), other_row()])
    x = st(store)
    assert (x["work_state"], x["rule"], x.get("size_cents")) == ("work_now", "bill_patient_denial", 12780), (x["rule"], x["state_basis"])


@pytest.mark.parametrize("on_patient", [20.0, 95.0])
def test_a_line_the_payer_reprocessed_to_the_patient_reads_ema_at_what_the_bill_asks(store, ledger, tmp_path, on_patient):
    """Another route (the payer's reprocessing, rule bill_patient): Blue Cross reversed its denial of the $150.00 visit and
    reprocessed it, $95.00 to the patient's deductible, and EMA shows the $95.00 open. With only $20.00 of it on the patient's
    own account on EMA's newest A/R, the bill of $95.00 is still the work; with the $95.00 there, the patient was billed in
    EMA, done, worth the $95.00. (The bill's size is set before EMA's reports are read: the payer's first answer on the
    item's own line puts nothing on the patient.)"""
    tk = denied(store, reason=("CO", "B7"))
    remit(store, trace=F.check_no(2), paid_on="2026-04-25",
          claims=[{"pcn": F.claim_id(1), "status": "22", "pccn": "PCN-A", "received": "2026-03-05",
                   "lines": [ln("99213", -150, 0, [("CO", "B7", -150)], lcn="1")]},
                  {"pcn": F.claim_id(1), "status": "1", "pccn": "PCN-A", "received": "2026-03-05",
                   "lines": [ln("99213", 150, 0, [("PR", "1", 95), ("CO", "45", 55)], lcn="1")]}])
    item(store, signal="DENIED_PROVIDER", carc="B7", line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk,
         expected_cents=15000, shortfall_cents=15000)
    ema(store, ledger, tmp_path, pay(F.link_no(1), F.check_no(2), 0, posted=D(2026, 4, 28)),
        adj(F.link_no(1), "CO-45", 55, contractual=True, posted=D(2026, 4, 28)), status="Payment Pending",
        ar=[patient_row(on_patient), other_row()])
    x = st(store)
    want = ("work_now", "bill_patient", 9500) if on_patient < 95 else ("done", "patient_billed_in_ema", 9500)
    assert (x["work_state"], x["rule"], x.get("size_cents")) == want, (x["rule"], x["state_basis"])


def test_an_answer_to_the_practices_work_that_billed_the_patient_reads_ema_at_what_it_asks(store, ledger, tmp_path):
    """Another route (settled.patient_answer, K7): the plan denied 99213 CO-236, the practice sent a corrected claim and the
    plan answered it PR-204, putting the $150.00 on the patient. EMA's A/R holds only $20.00 for the visit on the patient's
    own account while the line shows $150.00 open: still "bill the patient $150.00". With the $150.00 on the patient's
    account it is billed in EMA, done, worth the $150.00."""
    from tests.test_guard_a_settled import send_837
    tk = denied(store, reason=("CO", "236"), paid_on="2026-03-18")
    item(store, signal="PROCEDURE_BUNDLED", category="bundling", carc="236", payment_date="2026-03-18", line_key=line_key(store, tk),
         claim_key=f"{tk}-0", transaction_key=tk)
    send_837(store, day="2026-04-25", payer="BLUE CROSS TEST", payer_id="BCBS1", freq="7")
    remit(store, trace=F.check_no(3), paid_on="2026-05-08", claims=[{"pcn": F.claim_id(1), "freq": "7", "received": "2026-04-25",
                                                                    "lines": [ln("99213", 150, 0, [("PR", "204", 150)], lcn="1")]}])
    ema(store, ledger, tmp_path, ar=[patient_row(20.0), other_row()])
    x = st(store)
    assert (x["work_state"], x["rule"], x.get("size_cents")) == ("work_now", "bill_patient_denial", 15000), (x["rule"], x["state_basis"])
    assert "put the service on the patient (PR-204)" in x["state_basis"], x["state_basis"]
    load(store, ledger, tmp_path, [], ar_rows=[patient_row(150.0), other_row()])
    y = st(store)
    assert (y["work_state"], y["rule"], y.get("size_cents")) == ("done", "patient_billed_in_ema", 15000), (y["rule"], y["state_basis"])


# ===================================================================== the category's rules, in one constant
def _rule_literals() -> set[str]:
    """Every state rule the code can give: the second argument of each put(...) call (and the rule an EMA reading hands
    on) in the modules that decide states, written out or by its constant in that module (second_payer.py names its rules so)."""
    out: set[str] = set()
    for name in ("states.py", "settled.py", "once.py", "stakes.py", "second_payer.py"):
        tree = ast.parse(open(os.path.join(HERE, "remitwatch", name), encoding="utf-8").read())
        names: dict[str, str] = {}
        for node in tree.body:
            if isinstance(node, ast.Assign):
                pairs = zip(node.targets[0].elts, node.value.elts) if isinstance(node.targets[0], ast.Tuple) and isinstance(node.value, ast.Tuple) \
                    else [(node.targets[0], node.value)]
                names.update({t.id: v.value for t, v in pairs if isinstance(t, ast.Name) and isinstance(v, ast.Constant) and isinstance(v.value, str)})
        for node in ast.walk(tree):
            call = getattr(node.func, "id", getattr(node.func, "attr", "")) if isinstance(node, ast.Call) else ""
            at = {"put": 1, "_put": 1, "_set": 2}.get(call)         # (_set names the result it changes first)
            if at and len(node.args) > at:
                got = node.args[at]
                rule = got.value if isinstance(got, ast.Constant) else names.get(getattr(got, "id", ""))
                if isinstance(rule, str):
                    out.add(rule)
    return out


def test_every_rule_routed_to_bill_the_patient_is_in_the_one_constant():
    """states.BILL_PATIENT_RULES is the bill-the-patient category: route_of sends exactly its rules to "bill_patient", and
    every state the code can give whose words tell a person to bill the patient or send another statement is in it (a new
    rule of the category that is not in it would skip EMA's reading before Work now, and the category's filter)."""
    rules = _rule_literals()
    assert states.BILL_PATIENT_RULES <= rules, states.BILL_PATIENT_RULES - rules
    fx = {"item": {"signal": "DENIED_PLAN_EXCLUSION", "category": "denial", "carc": "204"}, "outcome": {}}
    routed = {r for r in rules if states.route_of(fx, {"work_state": "work_now", "rule": r}) == "bill_patient"}
    assert routed == set(states.BILL_PATIENT_RULES), (routed ^ set(states.BILL_PATIENT_RULES))
    # the words: each work_now put whose text bills the patient (never one that says not to)
    said = set()
    for name in ("states.py", "settled.py"):
        src = open(os.path.join(HERE, "remitwatch", name), encoding="utf-8").read()
        for m in re.finditer(r'put\("work_now",\s*"(\w+)",', src):
            text = re.split(r"\bput\(|\breturn\b", src[m.end():m.end() + 500])[0].lower()
            if re.search(r"(?<!not )bill the patient|another statement", text):
                said.add(m.group(1))
    assert said and said <= set(states.BILL_PATIENT_RULES), said - set(states.BILL_PATIENT_RULES)
    # what EMA showed instead of a bill is the patient's side of the denial (states.PATIENT_SIDE_RULES: sized at the
    # patient's share, never at the payer's rate), and each of its rules is one the code gives
    ema_side = {"patient_billed_in_ema", "share_written_off_in_ema", "patient_share_written_off", "patient_settled_in_ema"}
    assert ema_side <= states.PATIENT_SIDE_RULES and states.EMA_PATIENT_SIDE_RULES <= rules, ema_side - states.PATIENT_SIDE_RULES
