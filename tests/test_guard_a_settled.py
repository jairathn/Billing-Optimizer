"""
Decided, settled or closed, and the patient's side (the item-by-item review of 1 Dec 2026, wave 2a): the billers must
never open an item a person already decided in EMA, the payer's processing or the patient already settled, or the
practice already billed again. remitwatch.settled holds the rules; states._decide calls them.

  G   a line the practice's corrected claim dropped, or billed again under another code that was paid
  H   a charge EMA took off the claim
  K1, L1, M, C19, K2   a write-off staff posted in EMA after the payer's last answer (the owner's switch staff_writeoffs)
  D1, D2, K11   a processing that put the service on the patient's share; a second payer's denial of that share
  E, C05   the patient paid the whole charge (the owner's switch patient_paid_settles)
  S2   a person took the patient's share off the patient's balance
  J   a coverage denial while another payer covered the day: rebill that payer, never the patient
  P, K10   no answer and every window closed; the payer's re-decision on the practice's request
  K4, C06, C11, C20   a duplicate rejection is no answer; the second payer's bill; an action on it; a note after a denial

Every patient, claim, payer and amount is invented (the builders of tests/test_states.py and tests/ema_fixtures.py). Each
test runs on the server's file store and on the compact in-memory image the serverless site builds.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import actions, codes, settled, states
from tests import ema_fixtures as F
from tests.limits import every_limit_confirmed
from tests.test_guard_a import send_837
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import (D, P, S, charge, denied, item, later, ledger, line_key, ln, load, pay,  # noqa: F401
                               remit)
from tests.test_ema_checks import adj, patient_pay

MEDICARE, MCARE = "KY MEDICARE TEST", "Medicare KY (CGS J15)"


def st(s, today: str, fid: str = "F1") -> dict:
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone())
    return states.state_of(s.conn, f, today=today)


def listed(x: dict, today: str) -> bool:
    return x["work_state"] == "work_now" or (x["work_state"] == "waiting" and (x.get("follow_up_on") or "") <= today)


def denial(s, *, code="99213", reason=("CO", "97"), amount=150, paid_on="2026-03-28", signal="PROCEDURE_BUNDLED", cat="bundling",
           **kw) -> str:
    tk = denied(s, code=code, reason=reason, charge_=amount, paid_on=paid_on)
    item(s, signal=signal, category=cat, carc=reason[1], procedure_code=code, billed_code=code, charge_cents=amount * 100,
         payment_date=paid_on, line_key=line_key(s, tk), claim_key=f"{tk}-0", transaction_key=tk, **kw)
    return tk


# ============================================================================================================ G
def test_g_the_archives_proof_that_the_corrected_claim_dropped_the_line_settles_it(store):
    """37a34a81 and four more: the archive rules proved the practice's corrected claim left the denied line off (or billed
    it again under another code) and the payer paid the replacement. Done on that proof, before EMA's settled line or the
    work on the item is read; a line still on the corrected claim and denied again is no such proof."""
    for reclass in ("dropped_on_correction", "recoded"):
        store.conn.execute("DELETE FROM findings")
        tk = denied(store, code="95044", reason=("CO", "151"), charge_=300)
        proof = [{"source": "835", "kind": "proof", "date": "2026-05-01", "decisive": True, "text": "the corrected claim paid 95044"}]
        item(store, signal="DENIED_FREQUENCY", carc="151", procedure_code="95044", billed_code="95044", charge_cents=30000,
             line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk,
             evidence={"archive_rule": {"state_hint": "done", "strength": "proven", "reclass": reclass, "proof": proof,
                                        "hint": "Dropped on the corrected claim"}})
        x = st(store, "2026-06-01")
        assert (x["work_state"], x["rule"]) == ("done", f"archive_{reclass}"), x["state_basis"]
        assert x["evidence"] and x["evidence"][0]["source"] == "835"


def test_g_a_later_bill_of_the_date_under_another_code_that_was_paid_settles_the_old_code(store):
    """14301 denied; the practice billed the date again without 14301 and with 14021, which the payer paid: the line was
    billed again under the new code. Done, with the 837 and the payment as proof. Control: a later bill that still carries
    14301 is a resend of the same code, never a recode."""
    denial(store, code="14301", amount=800)
    send_837(store, day="2026-04-20", payer="BLUE CROSS TEST", payer_id="BCBS1", sub=2, code="14021")
    remit(store, trace=F.check_no(2), paid_on="2026-05-15", claims=[{"pcn": F.claim_id(1, sub=2), "received": "2026-04-22",
                                                                    "lines": [ln("14021", 800, 410, [("CO", "45", 390)])]}])
    x = st(store, "2026-06-01")
    assert (x["work_state"], x["rule"]) == ("done", "recoded"), x["state_basis"]
    assert "14021" in x["state_basis"] and {r["source"] for r in x["evidence"]} == {"837", "835"}
    store.conn.execute("UPDATE lines_837 SET procedure_code='14301'")
    store.conn.commit()
    assert st(store, "2026-06-01")["rule"] != "recoded"


# ============================================================================================================ H
def test_h_a_charge_ema_took_off_the_claim_is_a_persons_decision(store, ledger, tmp_path):
    """744b83bf: EMA reversed the charge to $0 (no units left) and no money was posted: done, the reversal as proof, and
    on the owner's report as a charge removed when no new bill of the service is on file (charge_removed); with the same
    patient's line of the day and code on another EMA claim, the charge was moved (charge_moved)."""
    denial(store, reason=("CO", "B15"), signal="DENIED_MISSING_PRIMARY", cat="denial", evidence={"ema_link": F.link_no(1)})
    rows = [charge(F.link_no(1), amount=150, posted=D(2026, 3, 4)), charge(F.link_no(1), amount=-150, units=-1.0, posted=D(2026, 4, 10)),
            charge(F.link_no(2), amount=155, posted=D(2026, 4, 12), primary=P["medicare"]), later()]
    load(store, ledger, tmp_path, rows)
    y = st(store, "2026-06-01")
    assert (y["work_state"], y["rule"]) == ("done", "charge_moved"), y["state_basis"]
    assert [r["kind"] for r in y["evidence"]] == ["reversal", "rebill"]
    # the new bill's line gone (another patient's): removed, with no new bill on file
    store.conn.execute("UPDATE ema_lines SET person = COALESCE(person, 0) + 1000 WHERE link = ?", (F.link_no(2),))
    store.conn.commit()
    x = st(store, "2026-06-01")
    assert (x["work_state"], x["rule"]) == ("done", "charge_removed"), x["state_basis"]
    assert x["evidence"][0]["kind"] == "reversal" and "owner's report" in x["state_basis"]


@pytest.mark.parametrize("sub, day, rule", [
    (1, "2026-03-05", "charge_removed"),         # C001: the claim's first submission, sent before the answer
    (3, "2026-03-27", "charge_removed"),         # another claim id, sent the day before the answer
    (3, "2026-03-28", "charge_moved"),           # the day of the answer: the service billed again
    (3, "2026-04-05", "charge_moved"),           # or later
])
def test_h_an_837_sent_before_the_payers_answer_is_no_new_bill_of_the_charge_taken_off(store, ledger, tmp_path, sub, day, rule):
    """DN9: EMA gives each submission of a bill its own claim id (C001, C002...). The item's answer (Mar 28) is the payer's
    denial of the claim sent again as C002, and a person then took the charge off in EMA (Apr 10). An 837 of the bill under
    another claim id sent before that answer is an earlier submission of the claim, never a new bill: the charge was
    removed (charge_removed, on the owner's report of staff write-offs). One sent the day of the answer or later is the
    service billed again (charge_moved, naming that 837)."""
    pcn = F.claim_id(1, sub=2)
    tk = denied(store, reason=("CO", "16"), pcn=pcn)
    item(store, signal="DENIED_MISSING_INFO", category="denial", carc="16", patient_control_number=pcn, line_key=line_key(store, tk),
         claim_key=f"{tk}-0", transaction_key=tk, evidence={"ema_link": F.link_no(1)})
    load(store, ledger, tmp_path, [charge(F.link_no(1), amount=150, posted=D(2026, 3, 4)),
                                   charge(F.link_no(1), amount=-150, units=-1.0, posted=D(2026, 4, 10)), later()])
    send_837(store, day=day, payer="BLUE CROSS TEST", payer_id="BCBS1", sub=sub)
    x = st(store, "2026-06-01")
    assert (x["work_state"], x["rule"]) == ("done", rule), x["state_basis"]
    if rule == "charge_moved":
        assert [r["kind"] for r in x["evidence"]] == ["reversal", "rebill"] and x["evidence"][1]["date"] == day
    else:
        assert [r["kind"] for r in x["evidence"]] == ["reversal"] and "owner's report" in x["state_basis"], x["state_basis"]


def test_h_a_line_that_never_carried_the_charge_proves_nothing_unless_the_payer_named_another(store, ledger, tmp_path):
    """e1b851d2 (judged right): EMA's line holds only the payer's $0 posting and the denial is a missing-information one:
    the charge may sit on a line EMA keys another way, so it is worked as before. The same line after a coverage denial
    is the charge moved off this claim only when the new bill is on file (the parametrized test below): with no new bill
    and no reversal posted, nothing proves a person removed it (the independent check of guard A), so it is never closed
    as a charge removed."""
    denial(store, reason=("CO", "16"), signal="DENIED_MISSING_INFO", cat="denial", evidence={"ema_link": F.link_no(1)})
    load(store, ledger, tmp_path, [pay(F.link_no(1), F.check_no(1), 0, posted=D(2026, 3, 31), status="Resolved/Other", units=0.0), later()])
    assert st(store, "2026-06-01")["rule"] not in ("charge_removed", "charge_moved")
    store.conn.execute("UPDATE findings SET carc='27', signal='DENIED_COVERAGE_DATES'")
    store.conn.commit()
    x = st(store, "2026-06-01")
    assert x["rule"] not in ("charge_removed", "charge_moved") and listed(x, "2026-06-01"), (x["rule"], x["state_basis"])


# =========================================================================================== a staff write-off (K1)
def staff_world(s, ledger, tmp_path, *, wo_posted=D(2026, 9, 1), amount=150, reason="CO-97", extra=()):
    """The payer's $0 answer on Mar 28 (835), EMA's posting of it on Mar 31, then a person's write-off of the whole line."""
    denial(s)
    rows = [charge(F.link_no(1), amount=150), pay(F.link_no(1), F.check_no(1), 0, posted=D(2026, 3, 31)),
            adj(F.link_no(1), reason, amount, posted=wo_posted, status="Resolved/Other"), *extra, later(posted=D(2026, 10, 1))]
    load(s, ledger, tmp_path, rows)


def test_k1_a_write_off_a_person_posted_after_the_answer_leaves_the_billers_list(store, ledger, tmp_path):
    """23da8354, 5a06fe54, c282045b: a person wrote the denied line off in EMA months after the payer's answer, on a day
    no remittance was posted on it, and the line closed: that person's decision. Accepted (the owner's list of staff
    write-offs, still counted), with the write-off, the answer and EMA's reconciled line as proof."""
    staff_world(store, ledger, tmp_path)
    x = st(store, "2026-10-05")
    assert (x["work_state"], x["rule"]) == ("accepted", "staff_writeoff"), x["state_basis"]
    kinds = [r["kind"] for r in x["evidence"]]
    assert "write_off" in kinds and "answer" in kinds and "reconcile" in kinds
    wo = next(r for r in x["evidence"] if r["kind"] == "write_off")
    assert wo["date"] == "2026-09-01" and "$150.00" in wo["text"]
    rec = next(r for r in x["evidence"] if r["kind"] == "reconcile")
    assert "charge $150.00" in rec["text"] and rec["text"].endswith("open $0")


def test_k1_the_owners_pursue_and_the_owners_switch_bring_it_back(store, ledger, tmp_path):
    """A person's To do after the write-off (the owner's Pursue) wins over the rule; the owner's switch staff_writeoffs
    off keeps every staff write-off on the billers' list. Both kept the way the owner's other switches are."""
    staff_world(store, ledger, tmp_path)
    actions.apply_status(store.conn, "F1", "open", actor="Owner", at="2026-10-02T15:00:00+00:00")
    store.conn.commit()
    assert st(store, "2026-10-05")["rule"] != "staff_writeoff"
    store.conn.execute("DELETE FROM finding_events")
    store.conn.commit()
    assert actions.apply(store.conn, {"kind": "owner_switch", "name": "staff_writeoffs", "on": False, "actor": "Owner",
                                      "at": "2026-10-03T10:00:00+00:00"})
    store.conn.commit()
    rec = settled.switch_record(store.conn, "staff_writeoffs")
    assert (rec["on"], rec["by"], rec["default"], len(rec["history"])) == (False, "Owner", False, 1)
    assert st(store, "2026-10-05")["rule"] != "staff_writeoff"
    # an older entry read after the newer one changes only the history
    actions.apply(store.conn, {"kind": "owner_switch", "name": "staff_writeoffs", "on": True, "actor": "Owner",
                               "at": "2026-10-01T10:00:00+00:00"})
    assert settled.switch_record(store.conn, "staff_writeoffs")["on"] is False
    assert actions.apply(store.conn, {"kind": "owner_switch", "name": "no_such_switch", "on": True})


def test_k1_a_write_off_at_posting_a_small_balance_or_one_older_than_the_work_is_no_staff_decision(store, ledger, tmp_path):
    """EMA's posting rule (the write-off on the day the payer's answer was posted) and a small-balance clean-up are nobody's
    decision; a write-off followed by a resend is reopened by that work."""
    staff_world(store, ledger, tmp_path, wo_posted=D(2026, 3, 31))
    assert st(store, "2026-10-05")["rule"] != "staff_writeoff"


def test_k1_a_small_balance_write_off_is_no_staff_decision(store, ledger, tmp_path):
    staff_world(store, ledger, tmp_path, amount=3)
    assert st(store, "2026-10-05")["rule"] != "staff_writeoff"


def test_k1_work_after_the_write_off_reopens_it(store, ledger, tmp_path):
    staff_world(store, ledger, tmp_path)
    send_837(store, day="2026-09-20", payer="BLUE CROSS TEST", payer_id="BCBS1", freq="7")
    assert st(store, "2026-10-05")["rule"] != "staff_writeoff"


def test_k1_a_bulk_posting_of_one_reason_on_many_patients_is_no_decision(store, ledger, tmp_path):
    """The review found days with one reason posted on 13 to 39 patients' lines (one the same $29.19 on 39): a bulk
    posting, nobody's decision on the item."""
    bulk = []
    for i in range(1, settled.BATCH_PATIENTS + 1):
        lk = F.link_no(10 + i)
        bulk += [charge(lk, amount=150, patient=i % 4, svc=D(2026, 3, 2) + dt.timedelta(days=i), dob=D(1950, 1, i + 1)),
                 adj(lk, "CO-97", 150, patient=i % 4, svc=D(2026, 3, 2) + dt.timedelta(days=i), dob=D(1950, 1, i + 1),
                     posted=D(2026, 9, 1))]
    staff_world(store, ledger, tmp_path, extra=bulk)
    assert ("2026-09-01", "CO", "97") in settled.batch_days(store.conn)
    assert st(store, "2026-10-05")["rule"] != "staff_writeoff"


def test_k1_the_owners_figure_counts_staff_write_offs_by_payer_and_reason(store):
    """Rule 2: a write-off a person decided is counted every week with what can still be recovered, never as given up
    without a decision."""
    item(store, finding_id="F1", shortfall_cents=9009, carc="29", state_rule="staff_writeoff", work_state="accepted", closes_on="2027-03-01")
    item(store, finding_id="F2", shortfall_cents=5000, carc="97", state_rule="staff_writeoff", work_state="accepted", closes_on="2026-01-01")
    item(store, finding_id="F3", shortfall_cents=7000, carc="97", state_rule="open", work_state="work_now", closes_on="2027-03-01")
    fig = settled.staff_figure(store.conn, "2026-10-05")
    assert (fig["items"], fig["recoverable_cents"], fig["lost_cents"]) == (2, 9009, 5000)
    assert {r["reason"] for r in fig["rows"]} == {"29", "97"}
    from remitwatch import selfcheck
    week = selfcheck.given_up(store.conn, today="2026-10-05")
    assert week["by_staff"]["recoverable_cents"] == 9009 and week["weeks"][-1]["staff_items"] == 2


# ================================================================================================ the patient's side
def first_payer_share(s, *, paid_by_patient=0.0, second_kind="supplement", ledger=None, tmp_path=None, extra=()):
    """Medicare allowed 99214 at $127.80, all of it the patient's deductible (PR-1); the supplement then denied it CO-96."""
    remit(s, trace=F.check_no(1), paid_on="2026-03-20", payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": "2026-03-05",
         "lines": [ln("99214", 200, 0, [("PR", "1", 127.80), ("CO", "45", 72.20)], allowed=127.80)]}])
    tk = remit(s, trace=F.check_no(2), paid_on="2026-04-02", payer="BLUE CROSS TEST", claims=[
        {"pcn": F.claim_id(1), "status": "2", "cfi": "12", "received": "2026-03-22", "lines": [ln("99214", 200, 0, [("CO", "96", 200)])]}])
    item(s, signal="DENIED_NONCOVERED", carc="96", procedure_code="99214", billed_code="99214", charge_cents=20000,
         payment_date="2026-04-02", payer_kind=second_kind, line_key=line_key(s, tk), claim_key=f"{tk}-0", transaction_key=tk)
    rows = [charge(F.link_no(1), cpt="99214", amount=200), adj(F.link_no(1), "CO-45", 72.20, cpt="99214", contractual=True,
                                                               posted=D(2026, 3, 25), payer=P["medicare"])]
    if paid_by_patient:
        rows.append(patient_pay(paid_by_patient, cpt="99214", posted=D(2026, 5, 1)))
    load(s, ledger, tmp_path, rows + list(extra) + [later(posted=D(2026, 6, 1))])


def test_d2_a_second_payers_denial_of_the_share_the_patient_paid_is_done(store, ledger, tmp_path):
    """c5ee1ea9 and six more: the patient paid the deductible Medicare put on them; the supplement's CO-96 asks nothing."""
    first_payer_share(store, paid_by_patient=127.80, ledger=ledger, tmp_path=tmp_path)
    x = st(store, "2026-06-05")
    assert (x["work_state"], x["rule"]) == ("done", "paid_by_patient_after_first_payer"), x["state_basis"]
    assert any(r["source"] == "835" for r in x["evidence"]) and any(r["kind"] == "reconcile" for r in x["evidence"])


def test_d2_unpaid_it_is_the_patients_bill_and_a_medicaid_member_owes_nothing(store, ledger, tmp_path):
    """Not yet paid: rule 8's words, bill the patient the share. A Medicaid plan as second payer: its member is never billed,
    so the denial stays the plan's to work (811dc78e, judged right, stays listed)."""
    first_payer_share(store, ledger=ledger, tmp_path=tmp_path)
    x = st(store, "2026-06-05")
    assert (x["work_state"], x["rule"]) == ("work_now", "bill_patient_denial") and "bill the patient $127.80" in x["state_basis"]
    store.conn.execute("UPDATE findings SET payer_kind='medicaid'")
    store.conn.commit()
    y = st(store, "2026-06-05")
    assert y["work_state"] == "work_now" and y["rule"] != "bill_patient_denial", y["state_basis"]


def test_d1_k11_the_payers_own_processing_to_the_deductible_settles_its_copies(store):
    """c407234d and five more: the payer allowed the line and put it all on the deductible; its later answers to copies
    (OA-18, CO-151) ask nothing. A line the processing denied is never settled by its neighbour's share (K13's check)."""
    remit(store, trace=F.check_no(1), paid_on="2026-03-20", claims=[{"pcn": F.claim_id(1), "received": "2026-03-05", "lines": [
        ln("99203", 180, 0, [("PR", "1", 87.25), ("CO", "45", 92.75)], allowed=87.25),
        ln("17003", 40, 0, [("CO", "97", 40)])]}])
    tk = remit(store, trace=F.check_no(2), paid_on="2026-04-20", claims=[{"pcn": F.claim_id(1), "received": "2026-04-10", "lines": [
        ln("99203", 180, 0, [("OA", "18", 180)], rmk=("N702",)), ln("17003", 40, 0, [("OA", "18", 40)])]}])
    item(store, signal="DENIED_DUPLICATE_UNPAID", carc="18", procedure_code="99203", billed_code="99203", charge_cents=18000,
         payment_date="2026-04-20", line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    item(store, finding_id="F2", signal="DENIED_DUPLICATE_UNPAID", carc="18", procedure_code="17003", billed_code="17003", charge_cents=4000,
         payment_date="2026-04-20", line_key=line_key(store, tk, i=0) + "-x", claim_key=f"{tk}-0", transaction_key=tk)
    x = st(store, "2026-06-01")
    assert (x["work_state"], x["rule"]) == ("done", "applied_to_patient_share"), x["state_basis"]
    assert "deductible" in x["state_basis"]
    assert st(store, "2026-06-01", "F2")["rule"] != "applied_to_patient_share"


def test_e_c05_a_service_the_patient_paid_in_full_is_settled_by_the_patient(store, ledger, tmp_path):
    """0d9c062c: the payer denied 96904 CO-96 N640 and the patient paid the whole charge; the line closed at $0. Done,
    settled by the patient, EMA's line as proof. With the owner's switch patient_paid_settles off it is the patient's money to
    give back unless they had agreed to pay."""
    denial(store, code="96904", reason=("CO", "96"), amount=56, signal="DENIED_NONCOVERED", cat="denial", rarc="N640")
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="96904", amount=56),
                                   pay(F.link_no(1), F.check_no(1), 0, cpt="96904", posted=D(2026, 3, 31)),
                                   patient_pay(56, cpt="96904", posted=D(2026, 4, 20)), later()])
    x = st(store, "2026-06-01")
    assert (x["work_state"], x["rule"]) == ("done", "settled_by_patient"), x["state_basis"]
    assert any(r["kind"] == "reconcile" for r in x["evidence"])
    actions.apply(store.conn, {"kind": "owner_switch", "name": "patient_paid_settles", "on": False, "actor": "Owner"})
    store.conn.commit()
    assert st(store, "2026-06-01")["rule"] == "patient_paid_co"


def test_c05_no_answer_and_the_patient_paid_the_visit_is_done(store, ledger, tmp_path):
    """109649ec: no payer answer on file, and the patient paid the whole charge: never 'appeal it, or refund the patient'."""
    item(store, signal="NO_ANSWER", category="denial", carc=None, line_key=None, claim_key=None, transaction_key=None, payment_date=None,
         procedure_code="99213", billed_code="99213", charge_cents=15000, evidence={"sent": "2026-03-04", "answer_due": "2026-04-03",
                                                                                     "lines": [["99213", S]], "ema_link": F.link_no(1)})
    load(store, ledger, tmp_path, [charge(F.link_no(1), amount=150), patient_pay(150, posted=D(2026, 3, 10)), later()])
    x = st(store, "2026-06-01")
    # with no payer answer the item closes on guard B's path (states.settled_in_ema's patient_paid), under the same owner's
    # switch and Medicaid guard as settled.settled_by_patient (states._patient_paid_may_settle)
    assert (x["work_state"], x["rule"]) == ("done", "patient_paid_no_answer"), x["state_basis"]


@pytest.mark.parametrize("signal", ["REJECTED_PRE_PAYER", "NO_ANSWER"])
def test_d2_a_second_payer_that_never_answered_denied_nothing(store, ledger, tmp_path, signal):
    """Medicare put the visit's $99.00 on the deductible; the claim to the second plan was rejected before it got there (or is unanswered). The page
    said "bill the patient": nobody denied anything, so the claim is fixed and sent again first (the read of 24 Dec 2026, $79.22)."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28", payer=MEDICARE,
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 0, [("CO", "45", 51), ("PR", "1", 99)], allowed=99)]}])
    assert tk
    item(store, signal=signal, category="denial", carc=None, line_key=None, claim_key=None, transaction_key=None, payment_date=None, payer_group="Champva - Hac",
         payer_name="CHAMPVA - HAC", payer_kind="government", procedure_code="99213", billed_code="99213", charge_cents=15000, expected_cents=9900, shortfall_cents=9900,
         evidence={"sent": "2026-04-04", "answer_due": "2026-05-04", "lines": [["99213", S]], "ema_link": F.link_no(1)})
    load(store, ledger, tmp_path, [charge(F.link_no(1), amount=150, payer=P["medicare"]), pay(F.link_no(1), F.check_no(1), 0, posted=D(2026, 3, 30), payer=P["medicare"]),
                                   adj(F.link_no(1), "CO-45", 51, posted=D(2026, 3, 30), payer=P["medicare"]), later()])
    x = st(store, "2026-06-01")
    assert x["rule"] != "bill_patient_denial" and "denied it" not in x["state_basis"] and "bill the patient" not in x["state_basis"], (x["rule"], x["state_basis"])
    assert x["work_state"] not in ("done", "accepted", "expired"), (x["work_state"], x["rule"], x["state_basis"])


@pytest.mark.parametrize("paid, status, zero, done", [
    (90, "Resolved/Paid", True, True),           # the plan's usual price to the dollar
    (87, "Resolved/Paid", True, True),           # 97% of it: what is still open is the contract's reduction nobody posted
    (80, "Resolved/Paid", True, False),          # 89% of it: some of it may still be the plan's to pay
    (120, "Resolved/Paid", True, False),         # more than its price: nothing says what the plan put on them
    (87, "Open/Pending", True, False),           # EMA does not call the line settled
    (87, "Resolved/Paid", False, False),         # no answer of the plan posted: nothing says that it put its price on the patient
])
def test_c05_a_zero_answer_in_ema_with_the_plans_price_paid_by_the_patient_is_done(store, ledger, tmp_path, paid, status, zero, done):
    """No remittance answers the claim, EMA holds the plan's $0 answer, and the patient paid the plan's price ($90.00): the plan put it on
    them. The claim was listed as never answered while EMA still showed the reduction open (the hand read of 24 Dec 2026, $325.45)."""
    ev = {"sent": "2026-03-04", "answer_due": "2026-04-03", "lines": [["99213", S]], "ema_link": F.link_no(1)}
    if zero:
        ev["ema_bare_zero"] = {"on": "2026-03-20", "check_tail": "0007"}
    item(store, signal="NO_ANSWER", category="denial", carc=None, line_key=None, claim_key=None, transaction_key=None, payment_date=None,
         procedure_code="99213", billed_code="99213", charge_cents=15000, expected_cents=9000, shortfall_cents=9000, evidence=ev)
    rows = [charge(F.link_no(1), amount=150, status=status),
            F.production_row(link=F.link_no(1), cpt="99213", svc=D(2026, 3, 2), posted=D(2026, 3, 25), payer="Patient", pat_paid=paid, status=status)]
    load(store, ledger, tmp_path, rows + [later()])
    x = st(store, "2026-06-01")
    assert ((x["work_state"], x["rule"]) == ("done", "patient_paid_no_answer")) is done, (x["work_state"], x["rule"], x["state_basis"])
    if done:
        assert "the payer's usual price" in x["state_basis"] and len(x["state_basis"]) <= 300, x["state_basis"]
        assert f"the ${150 - paid:.2f} still open is the contract's reduction, which nobody posted" in x["state_basis"], x["state_basis"]


def test_c05_with_the_owners_switch_off_the_patients_payment_closes_nothing(store, ledger, tmp_path):
    """The owner's switch patient_paid_settles governs every path that closes a service on the patient's payment: switched
    off, the claim no payer answered stays listed although the patient paid the whole charge."""
    item(store, signal="NO_ANSWER", category="denial", carc=None, line_key=None, claim_key=None, transaction_key=None, payment_date=None,
         procedure_code="99213", billed_code="99213", charge_cents=15000, evidence={"sent": "2026-03-04", "answer_due": "2026-04-03",
                                                                                     "lines": [["99213", S]], "ema_link": F.link_no(1)})
    load(store, ledger, tmp_path, [charge(F.link_no(1), amount=150), patient_pay(150, posted=D(2026, 3, 10)), later()])
    actions.apply(store.conn, {"kind": "owner_switch", "name": "patient_paid_settles", "on": False, "actor": "Owner"})
    x = st(store, "2026-06-01")
    assert x["work_state"] not in ("done", "accepted") and x["rule"] not in ("patient_paid_no_answer", "settled_by_patient"), \
        (x["work_state"], x["rule"], x["state_basis"])


def test_s2_the_whole_patient_share_taken_off_the_patients_balance_is_a_persons_decision(store, ledger, tmp_path):
    """0174e1e4: a patient-group denial whose whole amount a person took off the patient's balance in EMA (no patient
    payment, the line closed): done, on the owner's report. Control (6832cdf6, judged right): a balance still open and
    nothing taken off stays 'bill the patient'."""
    denial(store, code="17312", reason=("PR", "204"), amount=370, signal="DENIED_PLAN_EXCLUSION", cat="denial",
           carc_group="PR", evidence={"carc_group": "PR"})
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="17312", amount=370), pay(F.link_no(1), F.check_no(1), 0, cpt="17312"),
                                   F.production_row(link=F.link_no(1), cpt="17312", pat_adj=370, posted=D(2026, 4, 20)), later()])
    x = st(store, "2026-06-01")
    assert (x["work_state"], x["rule"]) == ("done", "patient_share_written_off"), x["state_basis"]


def test_s2_control_an_open_patient_share_is_billed(store, ledger, tmp_path):
    denial(store, code="17312", reason=("PR", "204"), amount=370, signal="DENIED_PLAN_EXCLUSION", cat="denial",
           carc_group="PR", evidence={"carc_group": "PR"})
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="17312", amount=370), pay(F.link_no(1), F.check_no(1), 0, cpt="17312"), later()])
    x = st(store, "2026-06-01")
    assert (x["work_state"], x["rule"]) == ("work_now", "bill_patient_denial"), x["state_basis"]


def test_j_a_coverage_denial_while_emas_primary_is_another_payer_is_rebilled_never_billed_to_the_patient(store, ledger, tmp_path):
    """a07b09c3, 4c769e87 (judged right, its step changed): a plan said coverage had ended (PR-27) but EMA holds another
    company's plan as the claim's primary: send the claim to that plan; never 'bill the patient'. Control: with no other
    payer on file it was rule 8's 'bill the patient' (1a6034d8); since the owner's decision of 7 Dec 2026 no coverage on
    the date is the patient's and leaves Work now (patient_no_coverage)."""
    denial(store, code="99214", reason=("PR", "27"), amount=180, signal="DENIED_COVERAGE_DATES", cat="denial",
           carc_group="PR", evidence={"carc_group": "PR"})
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="99214", amount=180, primary=P["medicare"], payer=P["medicare"]), later()])
    x = st(store, "2026-06-01")
    if x["rule"] == "rebill_covering_payer":
        assert x["route"] == "cob" and "bill the patient" not in x["state_basis"].replace("do not bill the patient", "")
    else:
        # the fixture names EMA's payer group as the first payer's: rebuild the line's group as another company's
        store.conn.execute("UPDATE ema_lines SET payer_group='Medicare KY (CGS J15)'")
        store.conn.commit()
        x = st(store, "2026-06-01")
        assert (x["work_state"], x["rule"], x["route"]) == ("work_now", "rebill_covering_payer", "cob"), x["state_basis"]
    store.conn.execute("UPDATE ema_lines SET payer_group='Anthem / BCBS'")
    store.conn.commit()
    assert st(store, "2026-06-01")["rule"] == "patient_no_coverage"


# ==================================================================================================== P and K10
def test_p_work_with_no_answer_expires_once_every_window_closed_and_nothing_is_pending(store):
    """2bc40af8, a8e8d2de: a corrected claim went out, no answer came, and every window of the denial closed: lost to the
    deadline (expired), never a follow-up years on."""
    denial(store, reason=("CO", "16"), signal="DENIED_MISSING_INFO", cat="denial", appeal_deadline="2026-09-24")
    send_837(store, day="2026-04-20", payer="BLUE CROSS TEST", payer_id="BCBS1", freq="7")
    inside = st(store, "2026-06-30")
    assert listed(inside, "2026-06-30") and inside["rule"] in ("follow_up_due", "work_waiting")
    x = st(store, "2028-06-01")
    assert (x["work_state"], x["rule"]) == ("expired", "work_unanswered_expired"), x["state_basis"]
    assert x["evidence"] and x["evidence"][0]["source"] == "837"


def test_k10_the_payers_re_decision_on_the_practices_request_is_answered_work(store):
    """39fb8a3c, 7be5dd8a: the payer reversed its first answer and answered again, the request received after that answer
    and after every claim the practice sent: the practice asked, the payer upheld it. Never 'nobody has worked it'; worked
    as the answer to that request while its window is open, expired after (46d6ea96, judged right, stays listed)."""
    remit(store, trace=F.check_no(1), paid_on="2026-06-10", claims=[{"pcn": F.claim_id(1), "pccn": "PCN2", "received": "2026-06-01",
                                                                    "lines": [ln("99214", 150, 0, [("CO", "97", 150)], rmk=("M144",))]}])
    tk = remit(store, trace=F.check_no(2), paid_on="2026-07-23", claims=[
        {"pcn": F.claim_id(1), "pccn": "PCN2", "status": "22", "received": "2026-06-01", "lines": [ln("99214", -150, 0, [("CO", "97", -150)])]},
        {"pcn": F.claim_id(1), "pccn": "PCN1", "received": "2026-07-03", "lines": [ln("99214", 150, 0, [("CO", "97", 150)], rmk=("M144",))]}])
    item(store, signal="EM_BUNDLED_MOD25", category="bundling", carc="97", procedure_code="99214", billed_code="99214", charge_cents=15000,
         payment_date="2026-07-23", line_key=line_key(store, tk, i=1), claim_key=f"{tk}-1", transaction_key=tk, appeal_deadline="2027-01-19")
    send_837(store, day="2026-06-01", payer="BLUE CROSS TEST", payer_id="BCBS1", code="99214")
    x = st(store, "2026-08-01")
    assert not x["state_basis"].startswith("Not paid and nobody has worked it"), x["state_basis"]
    assert any(e["kind"] == "reprocess" and e["date"] == "2026-07-03" for e in states._evidence(states.facts_of(
        store.conn, [dict(store.conn.execute("SELECT * FROM findings").fetchone())], today="2026-08-01")["F1"])
        + settled.redecision_rows(states.facts_of(store.conn, [dict(store.conn.execute("SELECT * FROM findings").fetchone())],
                                                  today="2026-08-01")["F1"]))
    assert x["work_state"] == "work_now" and x["rule"] == "work_answered", x["state_basis"]
    late = st(store, "2029-01-01")
    assert late["work_state"] == "expired", late["state_basis"]


def test_k10_the_payers_own_review_of_a_line_it_paid_is_nobodys_request(store):
    """A first answer that paid, reversed by the payer's own review: no request of the practice's (the K6 cases)."""
    remit(store, trace=F.check_no(1), paid_on="2026-06-10", claims=[{"pcn": F.claim_id(1), "received": "2026-06-01",
                                                                    "lines": [ln("99214", 150, 90, [("CO", "45", 60)])]}])
    tk = remit(store, trace=F.check_no(2), paid_on="2026-09-23", claims=[
        {"pcn": F.claim_id(1), "status": "22", "received": "2026-06-01", "lines": [ln("99214", -150, -90, [("CO", "45", -60)])]},
        {"pcn": F.claim_id(1), "received": "2026-09-03", "lines": [ln("99214", 150, 0, [("CO", "50", 150)])]}])
    item(store, signal="DENIED_MEDICAL_NECESSITY", carc="50", procedure_code="99214", billed_code="99214", charge_cents=15000,
         payment_date="2026-09-23", line_key=line_key(store, tk, i=1), claim_key=f"{tk}-1", transaction_key=tk)
    fx = states.facts_of(store.conn, [dict(store.conn.execute("SELECT * FROM findings").fetchone())], today="2026-10-01")["F1"]
    assert settled.redecision_rows(fx) == []


# ============================================================================================== K4, C06, C11, C20
def test_k4_a_duplicate_rejection_of_a_resend_is_no_answer(store):
    """60ef9a93: every answer after the practice's resends was OA-18 (a duplicate of a claim on file): the claim's own
    answer is still to come, so the resend waits on it; never 'work its answer' on a duplicate rejection."""
    denial(store, reason=("PI", "B10"), appeal_deadline="2027-03-28")
    send_837(store, day="2026-04-25", payer="BLUE CROSS TEST", payer_id="BCBS1")
    remit(store, trace=F.check_no(2), paid_on="2026-05-10", claims=[{"pcn": F.claim_id(1), "received": "2026-04-27",
                                                                    "lines": [ln("99213", 150, 0, [("OA", "18", 150)], rmk=("N702",))]}])
    x = st(store, "2026-05-20")
    assert x["rule"] != "work_answered" and x["work_state"] == "waiting", (x["rule"], x["state_basis"])


def test_c06_the_second_payers_bill_under_the_bills_next_claim_id_is_work_on_it(store):
    """6ea55693, 01ec9999: the second payer was billed under the bill's next claim id on the first payer's own payment
    day: no 'never billed'; the item waits for that payer's answer."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28", claims=[{"pcn": F.claim_id(1), "received": "2026-03-05",
                                                                         "lines": [ln("99213", 150, 50, [("PR", "3", 50), ("CO", "45", 50)])]}])
    item(store, signal="SECONDARY_NOT_BILLED", category="denial", carc=None, shortfall_cents=5000, payment_date="2026-03-28",
         line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk, evidence={"second_payer": "SECOND PAYER CO"})
    before = st(store, "2026-04-02")
    send_837(store, day="2026-03-28", payer="SECOND PAYER CO", payer_id="SPC1", sub=2)
    x = st(store, "2026-04-02")
    assert before["rule"] != "work_waiting" and (x["work_state"], x["rule"]) == ("waiting", "work_waiting"), x["state_basis"]
    assert "second payer" in x["state_basis"]


def test_c20_a_note_written_after_the_denial_holds_the_item_a_month(store, ledger, tmp_path):
    """15601cd0: a billing note RemitWatch cannot read, dated after the denial: a person is working it; it waits 30 days
    from the note's date with 'read the note first', then comes back. A note already on the first A/R with no date of its
    own may be older than the denial: read first at once, as before (judged right: 716b306f, 8315b939)."""
    from tests.test_guard_a import ar_line
    denial(store)
    ar_line(store, ledger, tmp_path, note="see attached", aging=D(2026, 4, 28))
    store.conn.execute("UPDATE ema_ar SET note_kind=NULL, note_date=NULL")
    store.conn.commit()
    assert st(store, "2026-05-01")["rule"] == "note_unread"
    store.conn.execute("UPDATE ema_ar SET note_date='2026-04-20'")
    store.conn.commit()
    x = st(store, "2026-05-01")
    assert (x["work_state"], x["rule"], x["follow_up_on"]) == ("waiting", "note_waiting", "2026-05-20"), x["state_basis"]
    assert "read the note first" in x["state_basis"]
    assert st(store, "2026-05-25")["rule"] == "note_unread"


def test_p_the_archives_reversal_with_no_new_answer_expires_past_every_window(store):
    """44ecb1ed: the payer reversed its answer and never answered again, and every window has closed: expired, never
    'ask the payer where it stands' 650 days on."""
    tk = denied(store, code="G6001", reason=("CO", "272"))
    item(store, signal="DENIED_MEDICAL_NECESSITY", carc="272", procedure_code="G6001", billed_code="G6001", line_key=line_key(store, tk),
         claim_key=f"{tk}-0", transaction_key=tk, appeal_deadline="2026-09-24",
         evidence={"archive_rule": {"state_hint": "waiting", "strength": "proven", "reclass": "reversed_no_answer",
                                    "proof": [{"date": "2026-04-30", "text": "reversed"}], "hint": "Reversed by the payer, no new answer yet"}})
    assert st(store, "2026-05-20")["work_state"] == "waiting"
    x = st(store, "2028-06-01")
    assert x["work_state"] == "expired", x["state_basis"]


def test_k11_s1_a_whole_claim_the_payer_put_on_the_patient_is_read_from_the_remittance(store):
    """352ed435, aa1195b5: the claim-level item carries no reason group of its own (the detection run keeps none); its
    claim's every line is group PR (PR-242, not a deductible): the patient's side, rule 8, never a payer's denial."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28", claims=[{"pcn": F.claim_id(1), "received": "2026-03-05", "lines": [
        ln("99203", 180, 0, [("PR", "242", 180)], rmk=("N130",)), ln("17000", 90, 0, [("PR", "242", 90)])]}])
    item(store, signal="CLAIM_DENIED_UNPAID", carc="242", procedure_code=None, billed_code=None, charge_cents=27000, line_key=None,
         claim_key=f"{tk}-0", transaction_key=tk, evidence={"codes": ["99203", "17000"], "unpaid": [["99203", S], ["17000", S]]})
    x = st(store, "2026-05-01")
    assert x["rule"] in states.PATIENT_SIDE_RULES, (x["rule"], x["state_basis"])
    assert "PR-242" in x["state_basis"]
    # a line of the claim the payer put on the practice: not the patient's side
    store.conn.execute("UPDATE adjustments SET group_code='CO' WHERE reason_code='242' AND amount_cents=9000")
    store.conn.commit()
    assert st(store, "2026-05-01")["rule"] not in states.PATIENT_SIDE_RULES


# ================================================================================ the owner's switches, both hosts
from tests.test_skin_subs import XHR, site, site_world  # noqa: E402,F401  (site: the server and the serverless site)


def test_the_owners_switches_are_shown_and_only_the_owner_turns_them_on_both_hosts(site, monkeypatch):
    """The Write-off policy page carries the owner's switches (on by default) and the staff write-offs; only the owner
    turns a switch, kept with who and when; on the serverless site the change goes through the journal like the skin
    substitute policy's switch and the next run applies it."""
    import json as _json
    import os
    pol = site.c.get("/api/ema/policy").json()
    sws = {w["name"]: w for w in pol["switches"]}
    assert set(sws) == set(settled.SWITCHES) and all(w["on"] and w["default"] for w in sws.values())
    assert {"items", "recoverable_cents", "rows"} <= set(pol["staff"])
    monkeypatch.setattr(site.api, "OWNER_PASSWORD", "owner-pass-for-tests-2026")
    owner = dict(XHR, **{"X-Owner-Password": "owner-pass-for-tests-2026"})
    assert site.c.post("/api/ema/policy/switch", json={"switch": "staff_writeoffs", "on": False}, headers=XHR).status_code == 403
    assert site.c.post("/api/ema/policy/switch", json={"switch": "nope", "on": False}, headers=owner).status_code == 400
    assert site.c.post("/api/ema/policy/switch", json={"switch": "staff_writeoffs", "on": "no"}, headers=owner).status_code == 400
    r = site.c.post("/api/ema/policy/switch", json={"switch": "staff_writeoffs", "on": False, "name": "Owner Test"}, headers=owner)
    assert r.status_code == 200, r.text
    assert r.json()["on"] is False and r.json()["applies"] == "next run" and "Owner Test" in r.json()["by"]
    if site.mode == "serverless":
        st_dir = os.path.join(str(site.tmp), "state", "actions")
        kinds = [_json.load(open(os.path.join(st_dir, n))).get("kind") for n in os.listdir(st_dir)]
        assert "owner_switch" in kinds
    else:
        w = {w["name"]: w for w in site.c.get("/api/ema/policy").json()["switches"]}["staff_writeoffs"]
        assert w["on"] is False and "Owner Test" in w["by"] and w["pending"] is True


# ======================================================================================================= C21
import pytest  # noqa: E402

from tests import test_billed_second_payer_closes_or_stays_listed as B  # noqa: E402


@pytest.mark.parametrize("kind", B.KINDS)
def test_c21_a_spending_accounts_offset_leaves_no_share_for_a_second_payer(tmp_path, monkeypatch, kind):
    """88ee2d4d, 7932af81: the 835 applied the allowed $71.63 to the deductible (PR-1) and offset it at once with the
    patient's spending account (PR-187, -$71.63): the payer paid it all and nothing is left on the patient, so no second
    payer is billed for a share. Control: the same answer without the offset lists the share."""
    for k, v in (("REMITWATCH_MODE", "server"), ("REMITWATCH_EMA_STRICT", "1"), ("REMITWATCH_TZ", "America/New_York")):
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(B.er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    for k in ("VERCEL", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_CLAIM_URL", "REMITWATCH_EMA_PAYER_ALIASES", "REMITWATCH_EMA_LEDGER",
              "REMITWATCH_EMA_REPORT_KEEP", "REMITWATCH_EMA_CLOSES", "REMITWATCH_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)
    B.ec._LAST_POST.clear()
    states._RESPONSE_CACHE.clear()
    states._RECOVERY_CACHE.clear()
    found = {}
    for offset in (True, False):
        d = tmp_path / f"{kind}-{offset}"
        d.mkdir()
        s, lg = B._store(d, kind, monkeypatch)
        # with the offset: allowed and paid $71.63, PR-1 $71.63 set off by PR-187 -$71.63; without: paid $28.37 of $100
        # allowed, PR-1 $71.63 left on the patient (the control a second payer is billed for)
        paid, contr = (71.63, 134.17) if offset else (28.37, 105.80)
        adj_ = [("PR", "1", 71.63), ("CO", "45", contr)] + ([("PR", "187", -71.63)] if offset else [])
        B.remit(s, trace="777000333", paid_on="2026-04-01",
                claims=[{"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA",
                         "lines": [(B.S, "99214", 205.80, paid, adj_, {"allowed_cents": 7163 if offset else 10000})]}])
        kw = dict(patient=2, secondary=P["commercial"])
        rows = [B.charge(F.link_no(8), cpt="99214", amount=205.80, **kw),
                B.pay(F.link_no(8), "777000333", paid, cpt="99214", posted=D(2026, 4, 3), **kw),
                B.adj(F.link_no(8), "CO-45", contr, cpt="99214", posted=D(2026, 4, 3), contractual=True, **kw)]
        ar = [F.ar_row(claim=F.claim_id(8), link=F.link_no(8), status="Payment Pending", current=0 if offset else 71.63,
                       aging=D(2026, 4, 3), svc=B.SVC, patient=2, secondary=P["commercial"], cpt="99214")]
        w = tmp_path / f"w-{kind}-{offset}"
        w.mkdir()
        B.denial_world(s, lg, w, rows, ar_rows=ar)
        B._run(s, B.DAY1, 1)
        found[offset] = [f for f in B._snb(s) if not f["stale"]]
        lg.close()
    assert found[True] == [], [(f["shortfall_cents"], f["work_state"]) for f in found[True]]
    assert len(found[False]) == 1 and found[False][0]["shortfall_cents"] == 7163


# ====================================================================================== the words a person reads
def test_the_story_of_a_staff_write_off_and_of_a_patients_payment_reads_plainly(store, ledger, tmp_path):
    """The drawer's story, verdict and next step of the new states keep the wording rules (no em dashes, no ISO dates,
    zero as $0, no code word for the analysis) and never offer an appeal for an item that is settled."""
    from remitwatch import story
    from tests.test_story import plain
    staff_world(store, ledger, tmp_path)
    out = story.explain(store.conn, "F1", ledger=None, today="2026-10-05")
    plain(out)
    assert out["next_step"]["route"] == "nothing", out["next_step"]


def test_the_story_of_a_whole_charge_the_patient_paid_reads_plainly(store, ledger, tmp_path):
    from remitwatch import story
    from tests.test_story import plain
    denial(store, code="96904", reason=("CO", "96"), amount=56, signal="DENIED_NONCOVERED", cat="denial", rarc="N640")
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="96904", amount=56),
                                   pay(F.link_no(1), F.check_no(1), 0, cpt="96904", posted=D(2026, 3, 31)),
                                   patient_pay(56, cpt="96904", posted=D(2026, 4, 20)), later()])
    out = story.explain(store.conn, "F1", ledger=None, today="2026-06-01")
    plain(out)
    assert out["next_step"]["route"] == "nothing", out["next_step"]


def test_k4_a_call_note_first_shown_after_the_resends_holds_the_item_from_that_report(store, ledger, tmp_path):
    """60ef9a93: the resends (837s) were answered only by duplicate rejections; months later the first A/R shows a note
    that a person called. That call is newer work than the resends: the item waits from the report that first showed it,
    the later of the app's follow-up and the person's. A note of the same family as the dated work (a note about the
    resubmitted claim after the resend, 368a24c8, judged right) is that same work and holds nothing more."""
    from tests.test_guard_a import ar_line
    denial(store, reason=("PI", "B10"), appeal_deadline="2027-03-28")
    send_837(store, day="2026-04-25", payer="BLUE CROSS TEST", payer_id="BCBS1")
    ar_line(store, ledger, tmp_path, note="called payer, rep says claim in process", aging=D(2026, 9, 10))
    x = st(store, "2026-09-15")
    assert (x["work_state"], x["rule"]) == ("waiting", "work_waiting"), x["state_basis"]
    assert x["follow_up_on"] > "2026-09-15"


def test_k10_an_undated_call_note_of_the_request_the_payer_answered_does_not_hold_the_new_decision(store, ledger, tmp_path):
    """46d6ea96 (judged right, stays listed): the payer re-decided on the practice's request (a call or portal request,
    dated by the payer's receipt) and upheld its denial; a call note first shown on a later A/R, its own date unknown, is
    most likely that same request: the new decision is worked while its window is open."""
    from tests.test_guard_a import ar_line
    remit(store, trace=F.check_no(1), paid_on="2026-06-10", claims=[{"pcn": F.claim_id(1), "pccn": "PCN2", "received": "2026-06-01",
                                                                    "lines": [ln("99213", 150, 0, [("CO", "97", 150)], rmk=("M144",))]}])
    tk = remit(store, trace=F.check_no(2), paid_on="2026-07-23", claims=[
        {"pcn": F.claim_id(1), "pccn": "PCN2", "status": "22", "received": "2026-06-01", "lines": [ln("99213", -150, 0, [("CO", "97", -150)])]},
        {"pcn": F.claim_id(1), "pccn": "PCN1", "received": "2026-07-03", "lines": [ln("99213", 150, 0, [("CO", "97", 150)], rmk=("M144",))]}])
    item(store, signal="EM_BUNDLED_MOD25", category="bundling", carc="97", procedure_code="99213", billed_code="99213", charge_cents=15000,
         payment_date="2026-07-23", line_key=line_key(store, tk, i=1), claim_key=f"{tk}-1", transaction_key=tk, appeal_deadline="2027-01-19")
    send_837(store, day="2026-06-01", payer="BLUE CROSS TEST", payer_id="BCBS1")
    ar_line(store, ledger, tmp_path, note="called payer about the denial", aging=D(2026, 9, 10))
    x = st(store, "2026-09-15")
    assert (x["work_state"], x["rule"]) == ("work_now", "work_answered"), x["state_basis"]


# ============================================================================== second pass: the measured edge cases
def test_d2_the_patients_payment_and_a_small_adjustment_settle_the_share(store, ledger, tmp_path):
    """acb5c620: the patient paid $60.00 of the $63.89 deductible and EMA took the $3.89 left off the patient's balance;
    the line closed. Settled by the patient, never 'bill the patient $3.89'."""
    first_payer_share(store, ledger=ledger, tmp_path=tmp_path, paid_by_patient=120,
                      extra=[F.production_row(payer="Patient", link=None, cpt="99214", pat_adj=7.80, posted=D(2026, 5, 2))])
    x = st(store, "2026-06-05")
    assert (x["work_state"], x["rule"]) == ("done", "paid_by_patient_after_first_payer"), x["state_basis"]


def test_k1_a_write_off_that_closed_the_line_counts_whatever_the_items_own_size(store, ledger, tmp_path):
    """8cce8aa1: a claim-level item sized above the line EMA holds (its other lines elsewhere): the person's write-off that
    closed the line is still the decision; half of what the line carried after any money is the measure."""
    staff_world(store, ledger, tmp_path)
    store.conn.execute("UPDATE findings SET shortfall_cents=45000, expected_cents=45000")
    store.conn.commit()
    x = st(store, "2026-10-05")
    assert (x["work_state"], x["rule"]) == ("accepted", "staff_writeoff"), x["state_basis"]


def test_c05_the_patient_paid_part_and_the_rest_was_taken_off_the_patients_balance(store, ledger, tmp_path):
    """52ffa070: no payer answer; the patient paid $43.84 and EMA took the other $161.96 off the patient's balance: the
    line closed on the patient's side, nothing to ask the payer for under the switch; the adjustment is named."""
    item(store, signal="NO_ANSWER", category="denial", carc=None, line_key=None, claim_key=None, transaction_key=None, payment_date=None,
         procedure_code="99214", billed_code="99214", charge_cents=20580, evidence={"sent": "2026-03-04", "answer_due": "2026-04-03",
                                                                                     "lines": [["99214", S]], "ema_link": F.link_no(1)})
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="99214", amount=205.80), patient_pay(43.84, cpt="99214", posted=D(2026, 3, 10)),
                                   F.production_row(payer="Patient", link=None, cpt="99214", pat_adj=161.96, posted=D(2026, 3, 11)), later()])
    x = st(store, "2026-06-01")
    assert (x["work_state"], x["rule"]) == ("done", "settled_by_patient"), x["state_basis"]
    assert "taken off the patient's balance" in x["state_basis"]


def test_c07_a_paper_answer_with_no_allowed_amount_on_file_is_read_from_the_contracts_reduction(store, ledger, tmp_path):
    """b9ccf60c: EMA holds the payer's contractual reduction (CO-45) on every line, posted under the payer's own name, and
    no allowed amount: the payer answered on paper; what is left is the patient's."""
    item(store, signal="NO_ANSWER", category="denial", carc=None, line_key=None, claim_key=None, transaction_key=None, payment_date=None,
         procedure_code="11102", billed_code="11102", charge_cents=8666, evidence={"sent": "2026-03-04", "answer_due": "2026-04-03",
                                                                                   "lines": [["11102", S]], "ema_link": F.link_no(1)})
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="11102", amount=86.66),
                                   adj(F.link_no(1), "CO-45", 6.93, cpt="11102", contractual=True, posted=D(2026, 5, 18)),
                                   F.production_row(payer="Patient", link=None, cpt="11102", pat_adj=79.73, posted=D(2026, 5, 20)),
                                   later(posted=D(2026, 6, 1))])
    x = st(store, "2026-06-05")
    assert (x["work_state"], x["rule"]) == ("done", "paper_answer"), x["state_basis"]


def test_p_an_appeal_filed_is_not_lost_when_the_windows_to_file_close(store, ledger, tmp_path):
    """A filed appeal with no answer yet keeps waiting on the payer whatever the filing windows say: past its follow-up it
    is a follow-up call, never expired (the no-answer expiry is for resends, corrected claims and calls)."""
    from tests.test_guard_a import ar_line
    denial(store, appeal_deadline="2026-06-30")
    ar_line(store, ledger, tmp_path, note="05/10 appeal sent to payer with records", aging=D(2026, 5, 12))
    x = st(store, "2028-06-01")
    assert x["work_state"] != "expired" and x["rule"] in ("follow_up_due", "work_waiting"), (x["rule"], x["state_basis"])


def test_e_a_denial_that_leaves_the_service_on_the_practice_keeps_what_the_patient_paid_as_owed_back_liable(store, ledger, tmp_path):
    """Review s-1's rule kept: no authorization (CO-197), and the patient paid the whole charge: the practice may owe it
    back, so it is on the refunds list whatever the owner's switch says."""
    denial(store, code="17311", reason=("CO", "197"), amount=600, signal="DENIED_AUTH", cat="denial")
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="17311", amount=600),
                                   pay(F.link_no(1), F.check_no(1), 0, cpt="17311", posted=D(2026, 3, 31)),
                                   patient_pay(600, cpt="17311", posted=D(2026, 4, 20)), later()])
    x = st(store, "2026-06-01")
    assert (x["work_state"], x["rule"]) == ("work_now", "patient_paid_co"), x["state_basis"]


# ================================================================ the independent check of the guard (four findings)
import pytest  # noqa: E402

from tests.test_guard_a import E0, MBASIS, d, e  # noqa: E402


@pytest.mark.parametrize("moved", [False, True])
def test_h_a_line_that_never_carried_the_charge_is_no_removal_the_covering_payer_is_billed(store, ledger, tmp_path, moved):
    """676f6eef, 39260d35: a coverage denial (PR-27) on a line EMA never charged on this claim (only the payer's $0 posting
    is on it) while EMA holds another company's plan as the claim's primary. No posting proves a person removed the
    charge, so it is never closed as a charge removed: the claim is sent to the plan that covered the day (J). With the
    same patient's line of the day and code charged on another EMA claim, the visit was billed there: done, moved."""
    denial(store, code="99214", reason=("PR", "27"), amount=180, signal="DENIED_COVERAGE_DATES", cat="denial",
           carc_group="PR", evidence={"carc_group": "PR", "ema_link": F.link_no(1)})
    rows = [pay(F.link_no(1), F.check_no(1), 0, cpt="99214", posted=D(2026, 3, 31), status="Resolved/Other", units=0.0), later()]
    if moved:
        rows.append(charge(F.link_no(2), cpt="99214", amount=180, posted=D(2026, 4, 12), primary=P["medicare"]))
    load(store, ledger, tmp_path, rows)
    store.conn.execute("UPDATE ema_lines SET payer_group=? WHERE link=?", (MCARE, F.link_no(1)))
    store.conn.commit()
    x = st(store, "2026-06-01")
    if moved:
        assert (x["work_state"], x["rule"]) == ("done", "charge_moved"), x["state_basis"]
        assert "took this charge off" not in x["state_basis"] and [r["kind"] for r in x["evidence"]][-1] == "rebill"
    else:
        assert (x["work_state"], x["rule"], x["route"]) == ("work_now", "rebill_covering_payer", "cob"), x["state_basis"]


def test_k1_the_owners_pursue_on_the_write_off_pattern_keeps_staff_write_offs_on_work_now(store, ledger, tmp_path):
    """The Write-off policy page's Pursue on a pattern ('the items stay in the work queue', the 'ema_policy' action) wins
    over the staff write-off rule for every item of the pattern; a decision on another pattern changes nothing."""
    staff_world(store, ledger, tmp_path)
    assert st(store, "2026-10-05")["rule"] == "staff_writeoff"
    grp = store.conn.execute("SELECT payer_group FROM findings WHERE finding_id='F1'").fetchone()[0]
    assert actions.apply(store.conn, {"kind": "ema_policy", "pattern": f"{grp}|99214||CO-97", "decision": "pursue",
                                      "at": "2026-10-02T15:00:00+00:00"})
    store.conn.commit()
    assert st(store, "2026-10-05")["rule"] == "staff_writeoff"
    assert actions.apply(store.conn, {"kind": "ema_policy", "pattern": f"{grp}|99213||CO-97", "decision": "pursue",
                                      "at": "2026-10-02T15:00:00+00:00"})
    store.conn.commit()
    x = st(store, "2026-10-05")
    assert x["rule"] != "staff_writeoff" and listed(x, "2026-10-05"), (x["rule"], x["state_basis"])


def test_p_a_bill_to_another_payer_is_lost_only_when_that_payers_own_limit_closes(store):
    """61e864a5, 2bc40af8: Medicare answered CO-109 (the patient is another payer's) and the practice billed the patient's
    Medicare Advantage plan on day 60; no answer came. The claim pending is that plan's: a follow-up while the plan's own
    limit for the claim is open, though Medicare's windows closed; lost only once that limit closed too."""
    tk = remit(store, trace=F.check_no(1), paid_on=e(8), payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": e(1), "lines": [ln("17311", 615.62, 0, [("CO", "109", 615.62)], lcn="1", svc=E0)]}])
    item(store, signal="DENIED_NONCOVERED", carc="109", procedure_code="17311", billed_code="17311", charge_cents=61562,
         expected_cents=61562, shortfall_cents=61562, payer_name=MEDICARE, payer_group=MCARE, payer_kind="medicare", payment_date=e(8),
         service_date=E0, appeal_deadline=e(128), deadline_basis=MBASIS, line_key=line_key(store, tk), claim_key=f"{tk}-0",
         transaction_key=tk)
    send_837(store, day=e(60), payer="HUMANA CARE PLAN TEST", payer_id="HUM1", sub=2, code="17311", svc=E0)
    for n in (150, 250, 360):
        x = st(store, e(n))
        assert (x["work_state"], x["rule"]) == ("work_now", "follow_up_due"), (n, x["rule"], x["state_basis"])
    x = st(store, e(420))
    assert (x["work_state"], x["rule"]) == ("expired", "work_unanswered_expired"), x["state_basis"]


def test_p_k7_d_the_bill_to_the_payer_that_pays_first_is_followed_up_inside_that_payers_limit(store, monkeypatch):
    """The K7-d world: the plan answered OA-A1 (another payer's EOB is missing) and the practice billed Medicare on day 140.
    On day 330 the plan's windows have closed but Medicare's one-year limit for the claim is open: a follow-up, never
    lost; after Medicare's limit closed, with no answer and nothing pending, lost."""
    every_limit_confirmed(monkeypatch)
    plan = "UMWA HEALTH AND RETIREMENT FUNDS"
    remit(store, trace=F.check_no(1), paid_on=d(29), payer=plan, claims=[{"pcn": F.claim_id(1), "received": d(22), "cfi": "15",
                                                                         "lines": [ln("15260", 900, 0, [("OA", "A1", 900)], rmk=("N479",))]}])
    send_837(store, day=d(131), payer=plan, payer_id="UMWA1", code="15260")
    send_837(store, day=d(140), payer=MEDICARE, payer_id="MCR15", sub=2, code="15260")
    tk = remit(store, trace=F.check_no(2), paid_on=d(141), payer=plan, claims=[{"pcn": F.claim_id(1), "received": d(134), "cfi": "15",
                                                                               "lines": [ln("15260", 900, 0, [("OA", "A1", 900)], rmk=("N479",))]}])
    item(store, signal="DENIED_MISSING_PRIMARY", carc="A1", rarc="N479", procedure_code="15260", billed_code="15260", charge_cents=90000,
         payer_name=plan, payer_group="UMWA Health & Retirement Funds", payer_kind="commercial", payment_date=d(141),
         appeal_deadline=d(321), line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    x = st(store, d(330))
    assert (x["work_state"], x["rule"]) == ("work_now", "follow_up_due"), x["state_basis"]
    y = st(store, d(420))
    assert (y["work_state"], y["rule"]) == ("expired", "work_unanswered_expired"), y["state_basis"]


@pytest.mark.parametrize("case", ["other_company", "on_the_original_claim", "another_family", "paid_by_another", "the_recode"])
def test_g_a_recode_is_the_practices_own_bill_of_a_new_code_of_the_family(store, case):
    """On one claim Blue Cross paid one service and denied a biopsy (11102, CO-97). A later bill of the date that left
    11102 off proves a recode only when it is the practice's corrected claim or a bill to the same company, the paid code
    was not on the original claim already, it is of the biopsy's own family, and the payer it went to paid it. A bill to
    another company, a service the original claim carried, a destruction (17000), or another company's payment of the
    new code is no recode: the denial stays open."""
    other = "17000" if case == "another_family" else "11104"
    first = "11104" if case == "on_the_original_claim" else "17110"
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28", claims=[{"pcn": F.claim_id(1), "received": "2026-03-05", "lines": [
        ln(first, 100, 60, [("CO", "45", 40)], lcn="1"), ln("11102", 150, 0, [("CO", "97", 150)], lcn="2")]}])
    item(store, signal="PROCEDURE_BUNDLED", category="bundling", carc="97", procedure_code="11102", billed_code="11102",
         charge_cents=15000, payment_date="2026-03-28", line_key=line_key(store, tk, 0, 1), claim_key=f"{tk}-0", transaction_key=tk)
    to, pid, freq, sub = (("HUMANA TEST", "HUM2", "1", 2) if case == "other_company" else
                          ("BLUE CROSS TEST", "BCBS1", "1", 2) if case == "on_the_original_claim" else ("BLUE CROSS TEST", "BCBS1", "7", 1))
    send_837(store, day="2026-04-20", payer=to, payer_id=pid, sub=sub, freq=freq, code=other)
    by, psub, pfreq = ("HUMANA TEST", 2, "1") if case == "paid_by_another" else (to, sub, freq)
    remit(store, trace=F.check_no(2), paid_on="2026-05-15", payer=by, claims=[{"pcn": F.claim_id(1, sub=psub), "freq": pfreq,
                                                                              "received": "2026-04-22",
                                                                              "lines": [ln(other, 100, 30, [("CO", "45", 70)])]}])
    x = st(store, "2026-06-01")
    if case == "the_recode":
        assert (x["work_state"], x["rule"]) == ("done", "recoded"), x["state_basis"]
    else:
        assert x["rule"] != "recoded" and x["work_state"] not in ("done", "accepted", "expired"), (x["rule"], x["state_basis"])


def test_j_the_covering_payer_is_billed_only_while_its_own_limit_is_open(store, ledger, tmp_path):
    """J after H's fix: a coverage denial while EMA holds another company's plan is sent to that plan inside that plan's
    own limit for the claim. Once that limit has closed the claim can no longer be sent: lost to the deadline (expired,
    counted with the lost items), never a 'send it' on Work now, whatever window the plan that did not cover leaves open."""
    denial(store, code="99214", reason=("PR", "27"), amount=180, signal="DENIED_COVERAGE_DATES", cat="denial",
           carc_group="PR", evidence={"carc_group": "PR"})
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="99214", amount=180), later()])
    store.conn.execute("UPDATE ema_lines SET payer_group=? WHERE link=?", (MCARE, F.link_no(1)))
    store.conn.commit()
    x = st(store, "2026-06-01")
    assert (x["work_state"], x["rule"], x["route"]) == ("work_now", "rebill_covering_payer", "cob"), x["state_basis"]
    late = st(store, "2027-06-01")       # Medicare's limit: a year from the date of service (Mar 2, 2027)
    assert (late["work_state"], late["rule"]) == ("expired", "expired"), (late["rule"], late["state_basis"])
    assert "Medicare" in late["state_basis"] and late["closed_on"] >= "2027-03-02"


def test_j_a_covering_plans_limit_no_rule_states_never_closes_the_item(store, ledger, tmp_path):
    """676f6eef, 39260d35: the covering plan (here a federal employee plan RemitWatch has no filing rule for) has a limit
    nobody stated: the common limit is a guess, and a guess never makes a claim a loss. The item stays 'send it to the
    plan' however old, and the biller checks the plan's own limit."""
    denial(store, code="99214", reason=("PR", "27"), amount=180, signal="DENIED_COVERAGE_DATES", cat="denial",
           carc_group="PR", evidence={"carc_group": "PR"})
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="99214", amount=180), later()])
    store.conn.execute("UPDATE ema_lines SET payer_group='Mhbp' WHERE link=?", (F.link_no(1),))
    store.conn.commit()
    x = st(store, "2027-09-01")
    assert (x["work_state"], x["rule"], x["route"]) == ("work_now", "rebill_covering_payer", "cob"), (x["rule"], x["state_basis"])


def test_g_a_recode_billed_before_the_payers_reprocessing_under_the_same_claim_id_settles_the_old_code(store):
    """6706a412, c4234eb0, f0bd442c: Medicare paid 14301; the practice then billed the visit again under the same claim id
    with 14041 in place of 14301; Medicare's reprocessing took 14301 back to $0 (the item) and then paid 14041. The recode
    went out before the item's own answer, after the payer's first; 14041 was never billed beside 14301. Done, recoded.
    Control: the same world where the first claim carried 14041 beside 14301 (on the payer's answer, or on the 837 sent)
    is no recode."""
    for beside in (None, "835", "837"):
        from remitwatch import x12_837
        x12_837.ensure_schema(store.conn)
        for t in ("findings", "lines", "claims", "transactions", "claims_837", "lines_837"):
            store.conn.execute(f"DELETE FROM {t}")
        first = [ln("14301", 900, 400, [("CO", "45", 500)], allowed=400, lcn="1")]
        if beside == "835":
            first.append(ln("14041", 700, 350, [("CO", "45", 350)], allowed=350, lcn="2"))
        remit(store, trace=F.check_no(1), paid_on=d(30), payer=MEDICARE, claims=[{"pcn": F.claim_id(1), "cfi": "MB", "received": d(5),
                                                                                  "lines": first}])
        send_837(store, day=d(5), payer=MEDICARE, payer_id="MCR15", code="14301")
        if beside == "837":
            key = store.conn.execute("SELECT claim_837_key FROM claims_837").fetchone()[0]
            store.conn.execute("INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, "
                               "service_date, units) VALUES (?,?,?,?,?,?,?)", (key + "-2", key, F.claim_id(1), 2, "14041", S, None))
        send_837(store, day=d(60), payer=MEDICARE, payer_id="MCR15", code="14041")
        tk = remit(store, trace=F.check_no(2), paid_on=d(90), payer=MEDICARE, plb=[("FB", F.claim_id(1), -400)], claims=[
            {"pcn": F.claim_id(1), "status": "22", "cfi": "MB", "received": d(5),
             "lines": [ln("14301", -900, -400, [("CO", "45", -500)], allowed=-400, lcn="1")]},
            {"pcn": F.claim_id(1), "cfi": "MB", "received": d(62), "lines": [ln("14301", 900, 0, [("CO", "50", 900)], lcn="1")]}])
        item(store, signal="DENIED_MEDICAL_NECESSITY", category="denial", carc="50", procedure_code="14301", billed_code="14301",
             charge_cents=90000, payer_name=MEDICARE, payer_group=MCARE, payer_kind="medicare", payment_date=d(90),
             line_key=line_key(store, tk, 1, 0), claim_key=f"{tk}-1", transaction_key=tk)
        remit(store, trace=F.check_no(3), paid_on=d(100), payer=MEDICARE, claims=[{"pcn": F.claim_id(1), "cfi": "MB", "received": d(62),
                                                                                   "lines": [ln("14041", 700, 350, [("CO", "45", 350)],
                                                                                                allowed=350)]}])
        x = st(store, d(120))
        if beside:
            assert x["rule"] != "recoded", x["state_basis"]
        else:
            assert (x["work_state"], x["rule"]) == ("done", "recoded"), (x["rule"], x["state_basis"])
            assert "14041" in x["state_basis"]


# ========================================================== the patient's bill is worth what it asks (sweep 3's judges)
@pytest.mark.parametrize("paid, left", [(0.0, 12780), (27.80, 10000)])
def test_d2_the_bill_to_the_patient_is_worth_what_it_asks(store, ledger, tmp_path, paid, left):
    """The supplement denied the $200.00 visit after Medicare put $127.80 of it on the patient's deductible. The item asks
    a bill to the patient, so Work now lists and ranks it at what that bill asks: the $127.80 share, less what EMA shows the
    patient paid ($27.80 of it in the second case). Never the supplement's denial of the whole $200.00 charge (sweep 3's
    judges found the list showing one figure and the step another)."""
    first_payer_share(store, paid_by_patient=paid, ledger=ledger, tmp_path=tmp_path)
    x = st(store, "2026-06-05")
    assert (x["work_state"], x["rule"]) == ("work_now", "bill_patient_denial"), x["state_basis"]
    assert f"bill the patient ${left / 100:,.2f}" in x["state_basis"], x["state_basis"]
    assert (x.get("size_cents"), x.get("size_by")) == (left, "patient_share"), (x.get("size_cents"), x.get("size_by"))


@pytest.mark.parametrize("paid, left", [(0.0, 15000), (40.0, 11000)])
def test_k7_an_answer_to_the_practices_work_that_put_the_service_on_the_patient_is_worth_what_the_bill_asks(store, ledger, tmp_path,
                                                                                                           paid, left):
    """The plan denied 99213 CO-236; the practice sent a corrected claim and the plan answered it PR-204 (not covered under
    the patient's plan), paying nothing: rule 8, bill the patient. The item is worth what that bill asks: the $150.00 the
    answer put on the patient, less what EMA shows the patient paid ($40.00 in the second case)."""
    tk = denied(store, reason=("CO", "236"), paid_on="2026-03-18")
    item(store, signal="PROCEDURE_BUNDLED", category="bundling", carc="236", payment_date="2026-03-18", line_key=line_key(store, tk),
         claim_key=f"{tk}-0", transaction_key=tk)
    send_837(store, day="2026-04-25", payer="BLUE CROSS TEST", payer_id="BCBS1", freq="7")
    remit(store, trace=F.check_no(3), paid_on="2026-05-08", claims=[{"pcn": F.claim_id(1), "freq": "7", "received": "2026-04-25",
                                                                    "lines": [ln("99213", 150, 0, [("PR", "204", 150)], lcn="1")]}])
    rows = [charge(F.link_no(1), amount=150), pay(F.link_no(1), F.check_no(1), 0)]
    if paid:
        rows.append(patient_pay(paid, posted=D(2026, 5, 20)))
    load(store, ledger, tmp_path, rows + [later()])
    x = st(store, "2026-06-01")
    assert (x["work_state"], x["rule"]) == ("work_now", "bill_patient_denial"), x["state_basis"]
    assert "put the service on the patient (PR-204)" in x["state_basis"], x["state_basis"]
    assert f"bill the patient ${left / 100:,.2f}" in x["state_basis"], x["state_basis"]
    assert (x.get("size_cents"), x.get("size_by")) == (left, "patient_share"), (x.get("size_cents"), x.get("size_by"))


@pytest.mark.parametrize("paid, open_, words", [(0.0, 9500, "bill the patient their share ($95.00)"),
                                                 (88.30, 670, "bill the patient the $6.70 still open (their share was $95.00)")])
def test_reprocessed_to_the_patient_is_worth_what_is_still_open(store, ledger, tmp_path, paid, open_, words):
    """The payer reversed its denial of the $150.00 visit and reprocessed it: $95.00 to the patient's deductible. EMA
    posted the reprocessing; when the patient has since paid $88.30, EMA shows $6.70 still open. The item asks the patient
    for what is open, at most the share, and is listed and ranked at that, never at the denial's dollars (sweep 3's judges:
    a $4.95 share with $0.67 open was listed at $156.64)."""
    tk = denied(store, reason=("CO", "B7"))
    remit(store, trace=F.check_no(2), paid_on="2026-04-25",
          claims=[{"pcn": F.claim_id(1), "status": "22", "pccn": "PCN-A", "received": "2026-03-05",
                   "lines": [ln("99213", -150, 0, [("CO", "B7", -150)], lcn="1")]},
                  {"pcn": F.claim_id(1), "status": "1", "pccn": "PCN-A", "received": "2026-03-05",
                   "lines": [ln("99213", 150, 0, [("PR", "1", 95), ("CO", "45", 55)], lcn="1")]}])
    item(store, signal="DENIED_PROVIDER", carc="B7", line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk,
         expected_cents=15000, shortfall_cents=15000)
    rows = [charge(F.link_no(1), status="Payment Pending"), pay(F.link_no(1), F.check_no(1), 0),
            pay(F.link_no(1), F.check_no(2), 0, posted=D(2026, 4, 28)),
            adj(F.link_no(1), "CO-45", 55, contractual=True, posted=D(2026, 4, 28))]
    if paid:
        rows.append(patient_pay(paid, posted=D(2026, 5, 20)))
    load(store, ledger, tmp_path, rows + [later(posted=D(2026, 5, 25))])
    x = st(store, "2026-06-01")
    assert (x["work_state"], x["rule"]) == ("work_now", "bill_patient"), x["state_basis"]
    assert words in x["state_basis"], x["state_basis"]
    assert (x.get("size_cents"), x.get("size_by")) == (open_, "patient_open"), (x.get("size_cents"), x.get("size_by"))


# ============================================================== sweep 3: the second payer's payment on another line
def second_on_another_line(s, ledger, tmp_path, *, sec=50.0, sec_cpt="11102", sec_posted=D(2026, 4, 20), sec_payer="commercial",
                           extra=()) -> str:
    """Blue Cross paid both lines of the claim and left a coinsurance on each: $20.00 on 99213, $30.00 on 11102. The
    supplement then paid both shares, $50.00 in one posting that EMA put on the 11102 line: that line shows a credit of
    $20.00 and the 99213 line still shows its $20.00 open, so the claim as a whole has nothing open. The item: the 99213
    share left for the supplement (sweep 3's judges, seven items: a supplement's payment of a whole claim's coinsurance
    posted on one line)."""
    from remitwatch import ema_reports as er
    from tests.test_states import BCBS
    tk = remit(s, trace=F.check_no(1), paid_on="2026-03-28", claims=[{"pcn": F.claim_id(1), "pccn": "PCN-A", "received": "2026-03-05",
               "lines": [ln("99213", 150, 80, [("CO", "45", 50), ("PR", "2", 20)], lcn="1"),
                         ln("11102", 200, 120, [("CO", "45", 50), ("PR", "2", 30)], lcn="2")]}])
    second = er.payer_group_of(s.conn, P["commercial"])[0]
    item(s, signal="SECONDARY_NOT_BILLED", category="denial", actionable="review", carc=None, paid_cents=8000, expected_cents=2000,
         shortfall_cents=2000, appeal_deadline="2026-09-24", deadline_basis=f"{second}'s filing limit", line_key=line_key(s, tk),
         claim_key=f"{tk}-0", transaction_key=tk, evidence={"first_payer": BCBS, "second_payer": second, "share": "coinsurance"})
    lk = F.link_no(1)
    rows = [charge(lk), charge(lk, cpt="11102", amount=200), pay(lk, F.check_no(1), 80), pay(lk, F.check_no(1), 120, cpt="11102"),
            adj(lk, "CO-45", 50, contractual=True), adj(lk, "CO-45", 50, cpt="11102", contractual=True)]
    if sec:
        rows.append(pay(lk, "SEC01", sec, cpt=sec_cpt, posted=sec_posted, payer=P[sec_payer]))
    load(s, ledger, tmp_path, rows + list(extra) + [later()])
    return second


def test_the_second_payers_payment_posted_on_another_line_of_the_claim_settles_the_share(store, ledger, tmp_path):
    """Done, the supplement's payment its proof: the posting, the line EMA put it on, that line's credit and the claim
    with nothing open, so a person can check it in EMA. Worth what this line still shows open ($20.00), never the whole
    posting ($50.00): that is what 'close it as Paid' would record."""
    second = second_on_another_line(store, ledger, tmp_path)
    x = st(store, "2026-06-01")
    assert (x["work_state"], x["rule"]) == ("done", "second_payer_paid"), (x["rule"], x["state_basis"])
    assert x["state_basis"] == (f"Paid by {second}: EMA shows $50.00 from it from Apr 20, 2026 (check ending EC01), posted on the "
                                "claim's 11102 line. That line's credit of $20.00 covers the $20.00 this line still shows open, and "
                                "the claim has nothing open"), x["state_basis"]
    assert x["proof"]["cents"] == 2000 and x["proof"]["rule"] == "second_payer_paid", x["proof"]
    assert [r["kind"] for r in x["evidence"]] == ["proof"] and x["evidence"][0]["source"] == "production", x["evidence"]


def test_what_the_patient_paid_for_both_shares_on_another_line_leaves_nothing_to_ask(store, ledger, tmp_path):
    """The patient paid $50.00, both lines' shares, and EMA holds all of it on the 11102 line, whose own share is $30.00: its credit of
    $20.00 is this line's $20.00, and the claim has nothing open. A control here until 24 Dec 2026 kept the bill to the supplement
    listed, for the supplement had paid nothing. The owner's decision of 22 Dec 2026 counts what the patient paid as paid, wherever EMA
    posted it, and the read of every item found this shape listed beside its own credit (second_payer.covered). Done, by the
    patient's payment: never as money the supplement paid, and nothing is counted as recovered."""
    second = second_on_another_line(store, ledger, tmp_path, sec=0, extra=[patient_pay(50, cpt="11102", posted=D(2026, 4, 20))])
    x = st(store, "2026-06-01")
    assert (x["work_state"], x["rule"]) == ("done", "share_covered_on_claim"), (x["work_state"], x["rule"], x["state_basis"])
    assert x["state_basis"].startswith("Nothing is open: EMA shows $50.00 paid by the patient on the claim's 11102 line") and second not in x["state_basis"], x["state_basis"]
    assert x["proof"]["cents"] == 0 and x["proof"]["payer"] is None, x["proof"]


@pytest.mark.parametrize("case", ["own_share_only", "patients_own_share_only", "before_the_answer", "another_payer"])
def test_a_payment_that_does_not_cover_this_line_never_settles_it(store, ledger, tmp_path, case):
    """Controls. own_share_only: the supplement paid only the 11102 share ($30.00); this line's $20.00 is still open on the
    claim. patients_own_share_only: the patient did. before_the_answer: the posting is dated before Blue Cross's answer, so it
    cannot be the supplement paying the share Blue Cross left. another_payer: the $50.00 came from a payer that is not the
    second payer."""
    kw = {"own_share_only": {"sec": 30.0}, "before_the_answer": {"sec_posted": D(2026, 3, 20)}, "another_payer": {"sec_payer": "optum"},
          "patients_own_share_only": {"sec": 0, "extra": [patient_pay(30, cpt="11102", posted=D(2026, 4, 20))]}}[case]
    second_on_another_line(store, ledger, tmp_path, **kw)
    x = st(store, "2026-06-01")
    assert x["rule"] != "second_payer_paid" and listed(x, "2026-06-01"), (x["work_state"], x["rule"], x["state_basis"])


# ============================================================================== sweep 3: the patient's share written off by hand
def hand_share_world(s, ledger, tmp_path, *, wo_posted=D(2026, 9, 1), wo=150, extra=()):
    """A plan put a routine visit on the patient (PR-49 $150.00 on its 835 of Mar 28, which EMA posted on Mar 31); later a
    person took the share off in EMA as a patient-group write-off (PR-49, non-contractual), and the line closed."""
    denial(s, reason=("PR", "49"), signal="DENIED_PLAN_EXCLUSION", cat="denial", carc_group="PR", evidence={"carc_group": "PR"})
    rows = [charge(F.link_no(1), amount=150), pay(F.link_no(1), F.check_no(1), 0, posted=D(2026, 3, 31)),
            adj(F.link_no(1), "PR-49", wo, posted=wo_posted, status="Resolved/Other"), *extra, later(posted=D(2026, 10, 1))]
    load(s, ledger, tmp_path, rows)


def test_a_patients_share_a_person_wrote_off_by_hand_after_the_answer_is_that_persons_decision(store, ledger, tmp_path):
    """Sweep 3's judges (DENIED_PLAN_EXCLUSION, 99213 PR-49 posted in EMA as a non-contractual write-off 22 to 121 days after
    the answer, on days no remittance was posted, the line closed): a person decided not to bill the patient. Done, on the
    owner's report of staff write-offs (rule 2: the write-off has an owner), with the write-off, the answer and EMA's
    reconciled line as proof; never 'Bill the patient $150.00'."""
    hand_share_world(store, ledger, tmp_path)
    x = st(store, "2026-10-05")
    assert (x["work_state"], x["rule"]) == ("done", "patient_share_written_off"), (x["work_state"], x["rule"], x["state_basis"])
    assert x["state_basis"] == ("A person wrote the patient's share off in EMA on Sep 1, 2026 (PR-49, $150.00), on a day with no "
                                "remittance posted, after the payer's last answer on file (Mar 31, 2026), and the line closed: a "
                                "person's decision not to bill the patient, on the owner's report of staff write-offs"), x["state_basis"]
    wo = next(r for r in x["evidence"] if r["kind"] == "write_off")
    assert wo["date"] == "2026-09-01" and "$150.00" in wo["text"] and "PR-49" in wo["text"], wo
    assert any(r["kind"] == "answer" and r["date"] == "2026-03-31" for r in x["evidence"]), x["evidence"]
    rec = next(r for r in x["evidence"] if r["kind"] == "reconcile")
    assert "charge $150.00" in rec["text"] and rec["text"].endswith("open $0"), rec["text"]
    assert settled.staff_sql() and x["rule"] in settled.STAFF_RULES
    # work on file after the write-off (a call, say, whatever rule hands the item here) reopened it: never read as the decision
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    fx = states.facts_of(store.conn, [f], today="2026-10-05")["F1"]
    put = lambda *a, **k: a     # noqa: E731  (the state's arguments, as states._decide's put takes them)
    assert settled.patient_share_written_off(fx, 15000, put, [])[1] == "patient_share_written_off"
    assert settled.patient_share_written_off(fx, 15000, put, [{"kind": "call", "date": "2026-09-20"}]) is None
    assert settled.patient_share_written_off(fx, 15000, put, [{"kind": "call", "date": "2026-08-20"}])[1] == "patient_share_written_off"


@pytest.mark.parametrize("case", ["at_posting", "part_of_the_share", "work_after", "switch_off", "owners_to_do", "bulk_posting"])
def test_a_patients_share_written_off_by_nobodys_decision_is_never_read_as_a_persons(store, ledger, tmp_path, case):
    """Controls: EMA's posting rule wrote the share off the day it posted the answer (nobody's decision, the owner's rule 2);
    a write-off of part of the share leaves the rest open; work on file after it (a corrected claim) reopened it; the
    owner's switch staff_writeoffs is off; a person set the item back to To do after it; one patient-group reason posted
    that day on many patients' lines (a bulk posting, nobody's decision on the item). None is a person's decision. Until
    8 Dec 2026 the two that are nobody's decision stayed "bill the patient"; the owner's order of that day
    (tests/test_bill_patient_in_ema.py) takes a share EMA wrote off with no decision off Work now and counts it with the
    money given up without a decision."""
    extra = []
    if case == "bulk_posting":
        for i in range(1, settled.BATCH_PATIENTS + 1):
            lk = F.link_no(10 + i)
            svc, dob = D(2026, 3, 2) + dt.timedelta(days=i), D(1950, 1, i + 1)
            extra += [charge(lk, amount=150, patient=i % 4, svc=svc, dob=dob),
                      adj(lk, "PR-49", 20, patient=i % 4, svc=svc, dob=dob, posted=D(2026, 9, 1))]
    hand_share_world(store, ledger, tmp_path, wo_posted=D(2026, 3, 31) if case == "at_posting" else D(2026, 9, 1),
                     wo=100 if case == "part_of_the_share" else 150, extra=extra)
    if case == "work_after":
        send_837(store, day="2026-09-20", payer="BLUE CROSS TEST", payer_id="BCBS1", freq="7")
    if case == "switch_off":
        assert actions.apply(store.conn, {"kind": "owner_switch", "name": "staff_writeoffs", "on": False, "actor": "Owner",
                                          "at": "2026-10-03T10:00:00+00:00"})
        store.conn.commit()
    if case == "owners_to_do":
        actions.apply_status(store.conn, "F1", "open", actor="Owner", at="2026-10-02T15:00:00+00:00")
        store.conn.commit()
    if case == "bulk_posting":
        assert ("2026-09-01", "PR", "49") in settled.batch_days(store.conn)
    x = st(store, "2026-10-05")
    assert x["rule"] != "patient_share_written_off", (case, x["work_state"], x["rule"], x["state_basis"])
    if case in ("part_of_the_share", "switch_off"):
        assert (x["work_state"], x["rule"]) == ("work_now", "bill_patient_denial"), (case, x["state_basis"])
    if case in ("at_posting", "bulk_posting"):
        assert (x["work_state"], x["rule"]) == ("done", "share_written_off_in_ema"), (case, x["state_basis"])
        assert "given up without a decision" in x["state_basis"] and (x["written_off"] or {}).get("when") == "at_posting", x
        assert ("many patients' lines" in x["state_basis"]) == (case == "bulk_posting"), x["state_basis"]


# ================================================== sweep 3: a later payer's answer never bills more than the first payer left
def first_processed_then_other(s, ledger, tmp_path, *, pat_paid=63.89, second="CIGNA TEST", first_status="1", why="22"):
    """The plan that pays first (Blue Cross) processed the visit on Mar 20: 99214 allowed $63.89, all of it the patient's
    deductible (PR-1), the rest contractual (CO-45); G2211 bundled into the visit (CO-97), nothing allowed. A plan of another
    company then answered the whole claim on Apr 20 with PR-22 (another payer is primary), or for a reason of its own (`why`: 204,
    not covered), every line's charge on the patient."""
    visit = ln("99214", 210, 0, [("PR", "1", 63.89), ("CO", "45", 146.11)], allowed=63.89, lcn="1")
    remit(s, trace=F.check_no(1), paid_on="2026-03-20", claims=[{"pcn": F.claim_id(1), "status": first_status, "received": "2026-03-05",
                                                                "lines": [visit, ln("G2211", 40, 0, [("CO", "97", 40)], lcn="2")]}])
    tk = remit(s, trace=F.check_no(2), paid_on="2026-04-20", payer=second, claims=[
        {"pcn": F.claim_id(1), "status": "4", "received": "2026-04-02", "lines": [
            ln("99214", 210, 0, [("PR", why, 210)], lcn="1"), ln("G2211", 40, 0, [("PR", why, 40)], lcn="2")]}])
    item(s, signal="CLAIM_DENIED_UNPAID", carc=why, carc_group="PR", procedure_code=None, billed_code=None, charge_cents=25000,
         expected_cents=25000, shortfall_cents=25000, payer_name=second, payer_group=codes.normalize_payer(second)[0],
         payment_date="2026-04-20", line_key=None, claim_key=f"{tk}-0", transaction_key=tk,
         evidence={"codes": ["99214", "G2211"], "unpaid": [["99214", S], ["G2211", S]], "carc_group": "PR"})
    rows = [charge(F.link_no(1), cpt="99214", amount=210), charge(F.link_no(1), cpt="G2211", amount=40),
            adj(F.link_no(1), "CO-45", 146.11, cpt="99214", contractual=True, posted=D(2026, 3, 25)),
            adj(F.link_no(1), "CO-97", 40, cpt="G2211", contractual=True, posted=D(2026, 3, 25))]
    if pat_paid:
        rows.append(patient_pay(pat_paid, cpt="99214", posted=D(2026, 5, 1)))
    load(s, ledger, tmp_path, rows + [later(posted=D(2026, 6, 1))])


@pytest.mark.parametrize("why", ["22", "204"])
def test_a_later_payers_answer_of_a_share_the_patient_paid_is_done(store, ledger, tmp_path, why):
    """Sweep 3's judges (CLAIM_DENIED_UNPAID, two items): the plan that pays first left $63.89 on the patient (the 99214
    deductible) and took the rest off as contractual; another company's plan then put the whole claim on the patient
    (PR-22). EMA shows the patient paid the $63.89. Nothing is owed: what the first payer took off is never the patient's
    to pay. Done, with the first payer's answer of each line as proof; never 'bill the patient $186.11'."""
    first_processed_then_other(store, ledger, tmp_path, why=why)
    x = st(store, "2026-06-05")
    assert (x["work_state"], x["rule"]) == ("done", "patient_paid"), (x["work_state"], x["rule"], x["state_basis"])
    assert "$63.89" in x["state_basis"] and "Anthem / BCBS" in x["state_basis"], x["state_basis"]
    first = [r for r in x["evidence"] if r["source"] == "835" and r.get("kind") == "first_payer"]
    assert len(first) == 2 and {r["date"] for r in first} == {"2026-03-20"}, x["evidence"]
    assert any("99214" in r["text"] and "$63.89" in r["text"] and "PR-1" in r["text"] for r in first), first
    assert any("G2211" in r["text"] and "CO-97" in r["text"] for r in first), first


@pytest.mark.parametrize("paid, left", [(0.0, 6389), (30.00, 3389)])
def test_a_later_payers_answer_bills_the_patient_only_what_the_first_payer_left(store, ledger, tmp_path, paid, left):
    """Not yet paid (or paid in part): bill the patient what the first payer left on them, less what EMA shows paid, never
    the later plan's whole $250.00; the list ranks it at that bill. (The later plan refused it for good: one that only says another
    plan pays first gets that plan's answer, tests/test_a_refusal_filed_under_the_patients_name.py.)"""
    first_processed_then_other(store, ledger, tmp_path, pat_paid=paid, why="204")
    x = st(store, "2026-06-05")
    assert (x["work_state"], x["rule"]) == ("work_now", "bill_patient_denial"), (x["work_state"], x["rule"], x["state_basis"])
    assert f"${left / 100:,.2f}" in x["state_basis"] and "Anthem / BCBS" in x["state_basis"], x["state_basis"]
    assert (x.get("size_cents"), x.get("size_by")) == (left, "patient_share"), (x.get("size_cents"), x.get("size_by"))


@pytest.mark.parametrize("case", ["same_company", "first_as_second_payer"])
def test_only_another_companys_first_processing_caps_the_patients_bill(store, ledger, tmp_path, case):
    """Controls: the same company's own earlier answer is no first payer (its newest answer stands), and an answer as the
    second payer (status 2) is not the payer that pays first: the bill stays what the answer put on the patient."""
    first_processed_then_other(store, ledger, tmp_path, second="BLUE CROSS TEST" if case == "same_company" else "CIGNA TEST",
                               first_status="2" if case == "first_as_second_payer" else "1", why="204")
    x = st(store, "2026-06-05")
    assert (x["work_state"], x["rule"]) == ("work_now", "bill_patient_denial"), (case, x["work_state"], x["rule"], x["state_basis"])
    assert x.get("size_cents") == 25000 - 6389, (case, x.get("size_cents"), x["state_basis"])


def test_the_bill_after_a_first_payers_answer_says_why_it_is_smaller(store, ledger, tmp_path):
    """The next step bills what the first payer left and says so, with the first payer's answer of each line as proof."""
    from remitwatch import story
    first_processed_then_other(store, ledger, tmp_path, pat_paid=0.0, why="204")
    x = st(store, "2026-06-05")
    proof = [r for r in x["evidence"] if r.get("kind") == "first_payer"]
    assert len(proof) == 2 and any("$146.11 taken off as contractual (CO-45)" in r["text"] for r in proof), proof
    nxt = story.next_step(store.conn, "F1", today="2026-06-05")
    words = " ".join([nxt["action"]] + list(nxt["steps"]))
    assert "Bill the patient $63.89" in nxt["action"], nxt["action"]
    assert "Anthem / BCBS processed the claim first and left $63.89 on the patient (99214 $63.89 (PR-1), G2211 $0)" in words, words


@pytest.mark.parametrize("wo_day,reason,between,decided", [
    (D(2026, 9, 1), "CO-236", False, True),     # three days before the answer's date, bundling as the answer said
    (D(2026, 9, 3), "CO-97", False, True),      # the day before, the answer's own reason
    (D(2026, 8, 31), "CO-236", False, False),   # four days before: made before the answer reached the practice
    (D(2026, 9, 1), "CO-16", False, False),     # another kind of reason than the answer gave
    (D(2026, 9, 1), "CO-236", True, False),     # EMA posted another payment between the write-off and the answer
])
def test_k1_a_write_off_posted_as_the_answer_came_with_its_kind_of_reason_is_that_persons_decision(
        store, ledger, tmp_path, wo_day, reason, between, decided):
    """The judges of 4 Dec 2026: the payer answered again with the visit bundled (CO-97, dated Sep 4) and a person wrote the
    visit off as bundled in EMA on Sep 1; EMA posted the answer on Sep 8. An ERA reaches the practice a day or three before
    the payment date it carries, so the write-off was made on that answer: that person's decision, with the answer as
    proof. A write-off four days before, one of another kind of reason, or one with another payment EMA posted between it
    and the answer stays on the billers' list. (The payer's first answer was another refusal, no authorization: a whole
    charge written off after a refusal the payer only repeats is that person's whatever the days say,
    tests/test_a_line_a_person_closed.py.)"""
    denial(store, reason=("CO", "197"), signal="DENIED_AUTH", cat="denial")
    remit(store, trace=F.check_no(2), paid_on="2026-09-04", claims=[{"pcn": F.claim_id(1), "received": "2026-08-20",
                                                                    "lines": [ln("99213", 150, 0, [("CO", "97", 150)], lcn="1")]}])
    rows = [charge(F.link_no(1), amount=150), pay(F.link_no(1), F.check_no(1), 0, posted=D(2026, 3, 31)),
            adj(F.link_no(1), reason, 150, posted=wo_day, status="Resolved/Other"),
            pay(F.link_no(1), F.check_no(2), 0, posted=D(2026, 9, 8)), later(posted=D(2026, 10, 1))]
    if between:
        rows.append(pay(F.link_no(1), F.check_no(3), 0, posted=D(2026, 9, 2)))
    load(store, ledger, tmp_path, rows)
    x = st(store, "2026-10-05")
    assert (x["rule"] == "staff_writeoff") is decided, x["state_basis"]
    if decided:
        assert x["work_state"] == "accepted"
        ans = next(r for r in x["evidence"] if r["kind"] == "answer")
        assert ans["date"] == "2026-09-04" and ans["source"] == "835" and "bundling" in ans["text"], ans
        assert "before the payment date of the payer's answer of" in x["state_basis"]
