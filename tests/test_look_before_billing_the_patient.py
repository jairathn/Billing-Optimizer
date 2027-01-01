"""An answer that puts a service on the patient is not always a bill to send. Where the item's page asks for something else first, the red
"BILL THE PATIENT" box, the state's words, the list, the export and Ask must not say "bill the patient".

29 Dec 2026, on the practice's own list: two visits Medicare refused as a routine exam (reason 49) had a counselling code listed first and a
skin cancer behind it. Their page said to bill the patient, because the second insurer had put the visit on the patient too; that insurer
only follows Medicare. The list of Dec 24 had been read by hand: the diagnoses are put in the right order and Medicare is asked again. Two
claims whose cover had ended carried the red box above a page that says to find the plan that covered the day. Invented data only."""
from __future__ import annotations

import json
import sqlite3

import pytest

from remitwatch import answer_steps, flags, states, story
from tests import ema_fixtures as F
from tests.test_detect_second_payer_more import _env, MED835, P, S, SEC, W, D, ema_claim, first_payer, late  # noqa: F401
from tests.test_guard_a import send_837
from tests.test_second_payer_read_by_hand import second_835
from tests.test_scoreboard_year import store  # noqa: F401
from tests.test_states import adj, charge, denied, item, later, ledger, line_key, ln, load, patient_pay, pay, remit, state  # noqa: F401

CLAIM, BEHIND = F.claim_id(8), "C44.311"
PR49, PR204 = [("PR", "49", 150)], [("PR", "204", 150)]


@pytest.fixture(params=["file", "compact"])
def w(request, tmp_path, monkeypatch, _env):  # noqa: F811
    x = W(request.param, tmp_path, monkeypatch)
    yield x
    x.close()


def visit(w, *, code="99213", why=PR49, sent=("Z71.89", "Z08", BEHIND), second=PR49):
    """Medicare's refusal of June 20, its second insurer's answer of July 1 (`second`: its reasons), and the diagnoses EMA billed (`sent`)."""
    first_payer(w, 8, payer=MED835, paid_on="2026-06-20", lines=[(S, code, 150, 0, why)], status="1")
    if second:
        second_835(w, 1, "2026-07-01", [(S, code, 150, 0, second)])
    w.load(ema_claim(8, second=SEC, paid=0, co45=0, posted=D(2026, 6, 22), cpt=code, primary=P["medicare"], payer=P["medicare"]) + [late(D(2026, 7, 8))])
    for k, dx in enumerate(sent):
        w.conn.execute("INSERT INTO ema_rows (row_fingerprint, row_index, family, claim_id, service_date, cpt, icd10) VALUES (?,?,'charge_lines',?,?,?,?)",
                       (f"dx-{k}", k, CLAIM, S, code, dx))
    w.conn.commit()
    w.run("2026-07-10")
    (f,) = [x for x in w.items("signal = 'DENIED_PLAN_EXCLUSION' AND COALESCE(stale, 0) = 0") if x["payer_group"].startswith("Medicare")]
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    got = story.explain(w.conn, f["finding_id"], today="2026-07-10")
    w.conn.row_factory = was
    assert (f["work_state"], f["state_rule"], f["shortfall_cents"]) == ("work_now", "bill_patient_denial", 15000), (f["state_rule"], f["state_basis"])
    return f, got


@pytest.mark.parametrize("second", [PR49, None], ids=["the second insurer followed it", "nobody after it"])
def test_a_problem_behind_a_counselling_code_is_put_first_whoever_followed(w, second):
    f, got = visit(w, second=second)
    step, all_ = got["next_step"], " ".join(got["next_step"]["steps"])
    assert step["action"].startswith(f"Look at the order of the diagnoses on 99213 first: {MED835} took the visit as a routine exam"), step["action"]
    assert f"ask {MED835} for a reopening to change it, by" in step["action"], step["action"]
    assert "Bill the patient $150.00 only if the note says the visit was routine." in step["action"], step["action"]
    assert step["steps"][0].startswith(f"The claim lists Z71.89 first and {BEHIND} after it"), step["steps"]
    assert (f"Cigna followed {MED835}'s answer" in all_) == bool(second), all_
    assert step["who"] == "Coder, then the biller" and step["buttons"][0] == "mark_sent", (step["who"], step["buttons"])
    # the day the appeal ends is the page's day, never "the next statement cycle"; and no step bills the patient but on the one condition
    assert step["ask_first"] == "diagnoses" and step["deadline"] and f"by {states.day(step['deadline'])}" in step["action"], (step["deadline"], step["basis"])
    assert [s for s in step["steps"] if "next statement" in s] == [s for s in step["steps"] if s.startswith("Only if the note says the visit was routine: ")] != []
    assert "check its diagnoses first" in f["state_basis"] and "If it was routine, bill the patient $150.00" in f["state_basis"], f["state_basis"]
    assert flags.BILL not in flags.keys_of(f), "the red box never says to bill a patient whose visit may have been coded wrong"
    if w.kind == "file":
        assert f["page_step"] == step["action"]


@pytest.mark.parametrize("sent", [(), ("Z00.00",), ("Z71.89", "Z85.828"), (BEHIND, "Z71.89")],
                         ids=["no diagnosis on file", "a routine exam alone", "no problem named", "the problem was first already"])
def test_two_payers_that_read_it_the_same_way_leave_it_to_the_patient(w, sent):
    """Nothing on file says the order was wrong: the second insurer's own answer stands beside Medicare's, and the patient owes it."""
    f, got = visit(w, sent=sent)
    assert got["next_step"]["action"].startswith(f"Bill the patient $150.00: {MED835} put this service on the patient"), got["next_step"]["action"]
    assert "ask_first" not in got["next_step"] and got["next_step"]["deadline"] is None, got["next_step"]
    # (Original Medicare takes no corrected claim: the other way out is a reopening)
    assert any(s.startswith(f"If the visit treated a problem rather than a routine check, correct the diagnosis and ask {MED835} for a reopening")
               for s in got["next_step"]["steps"]), got["next_step"]["steps"]
    assert flags.BILL in flags.keys_of(f) and "bill the patient $150.00" in f["state_basis"] and "diagnoses" not in f["state_basis"], f["state_basis"]


@pytest.mark.parametrize("code, why", [("99395", PR49), ("99213", PR204)], ids=["a preventive visit", "a service the plan does not cover"])
def test_another_refusal_is_no_question_of_the_diagnoses(w, code, why):
    f, got = visit(w, code=code, why=why, second=why)       # (the second insurer said the same: nobody is left to ask)
    assert got["next_step"]["action"].startswith("Bill the patient $150.00"), got["next_step"]["action"]
    assert flags.BILL in flags.keys_of(f), json.dumps(flags.keys_of(f))


def test_what_counts_as_a_problem_behind_a_code_that_names_none():
    of = answer_steps.problem_behind
    assert of(["Z71.89", "Z08", BEHIND, "L57.0"]) == ("Z71.89", BEHIND)
    for dx in ([], None, ["Z00.00"], ["Z71.89", "Z08"], [BEHIND, "Z71.89"], ["L57.0"]):
        assert of(dx) is None, dx


# ------------------------------------------------------------------------------ an answer that asks for a paper, with its dollars under PR
def _asked_for(store, ledger, tmp_path, reason: str, remark: str | None):
    """The plan said the cover had lapsed (PR-200), the claim went to the plan that covered the day, and that plan answered `reason` with
    `remark`, its dollars under the patient's group (PR)."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-27", claims=[{"pcn": F.claim_id(1), "status": "4", "received": "2026-03-05",
                                                                          "lines": [ln("99213", 150, 0, [("PR", "200", 150)], lcn="1")]}])
    item(store, signal="DENIED_COVERAGE_DATES", category="denial", carc="200", carc_group="PR", evidence={"carc_group": "PR"},
         payment_date="2026-03-27", line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    send_837(store, day="2026-04-25", payer="HUMANA TEST", payer_id="61101", sub=8)
    remit(store, trace=F.check_no(3), paid_on="2026-05-08", payer="HUMANA TEST", claims=[
        {"pcn": F.claim_id(1, sub=8), "status": "1", "received": "2026-04-25",
         "lines": [ln("99213", 150, 0, [("PR", reason, 150)], lcn="1", rmk=[remark] if remark else [])]}])
    load(store, ledger, tmp_path, [charge(F.link_no(1), amount=150), pay(F.link_no(1), F.check_no(1), 0), later()])
    x = state(store, today="2026-06-01")
    was, store.conn.row_factory = store.conn.row_factory, sqlite3.Row
    got = story.explain(store.conn, "F1", today="2026-06-01")
    store.conn.row_factory = was
    return x, got.get("explain") or got


@pytest.mark.parametrize("reason, remark", [("A1", "N480"), ("16", "MA04"), ("22", "N4"), ("A1", "M127")],
                         ids=["the other insurer's EOB cannot be read", "the first insurer's payment is not named", "the first insurer's EOB is missing",
                              "the medical record is missing"])
def test_an_answer_that_asks_for_a_paper_is_no_bill_to_the_patient(store, ledger, tmp_path, reason, remark):  # noqa: F811
    x, got = _asked_for(store, ledger, tmp_path, reason, remark)
    assert (x["work_state"], x["rule"]) == ("work_now", "work_answered"), (x["rule"], x["state_basis"])
    assert not x.get("bills_patient") and "bill the patient" not in x["state_basis"], x["state_basis"]
    step = got["next_step"]
    assert "Bill the patient" not in step["action"] and "billed_patient" not in step["buttons"], step["action"]
    # the page names the very paper: the first insurer's answer, by its day and its reason, or the record; and never argues the first insurer's case
    want = "Send Humana the visit note of Mar 2, 2026" if remark == "M127" else "Anthem / BCBS's answer of Mar 27, 2026 (its EOB: it paid nothing, PR-200)"
    said = step["action"] + " ".join(step["steps"])
    assert want in said and "work that answer" not in said and "The case for it" not in said, (step["action"], step["steps"])
    assert "Do not bill the patient for this answer" in said, step["steps"]


@pytest.mark.parametrize("reason, remark, asks", [
    ("22", None, "find the plan that pays first and bill it"), ("227", None, "asked the patient"), ("227", "N479", "asked the patient")],
    ids=["another insurer pays first", "the patient has not answered", "the patient has not answered about the other insurance"])
def test_an_answer_that_waits_for_somebody_else_is_no_bill_to_the_patient(store, ledger, tmp_path, reason, remark, asks):  # noqa: F811
    """The insurer files the dollars under the patient's group and only says who has to act first: nobody owes them yet."""
    x, got = _asked_for(store, ledger, tmp_path, reason, remark)
    assert (x["work_state"], x["rule"]) == ("work_now", "work_answered"), (x["rule"], x["state_basis"])
    assert not x.get("bills_patient") and "bill the patient" not in x["state_basis"], x["state_basis"]
    step = got["next_step"]
    assert "Bill the patient" not in step["action"] and "billed_patient" not in step["buttons"], step["action"]
    said = " ".join([step["action"], *step["steps"]])
    assert asks in said and "work that answer" not in said, said
    # who owes it in the end: for another insurer nobody here, for the patient's silence the patient, once they have been asked
    assert ("Do not bill the patient for this answer" in said) == (reason == "22"), said
    assert ("They do not answer: bill the patient" in said) == (reason == "227" and not remark), said
    # the paper it misses is on file, and named with what it says
    assert ("Send Humana Anthem / BCBS's answer of Mar 27, 2026 (its EOB: it paid nothing, PR-200), and call the patient" in said) == (remark == "N479"), said


def test_an_answer_with_a_reason_of_its_own_stays_the_patients(store, ledger, tmp_path):  # noqa: F811
    x, got = _asked_for(store, ledger, tmp_path, "204", None)
    assert (x["work_state"], x["rule"]) == ("work_now", "bill_patient_denial"), (x["rule"], x["state_basis"])
    assert got["next_step"]["action"].startswith("Bill the patient $150.00: Humana put this service on the patient (PR-204 $150.00"), got["next_step"]["action"]


@pytest.mark.parametrize("carc", ["22", "227"])
@pytest.mark.parametrize("whole", [True, False], ids=["the whole claim", "one service"])
@pytest.mark.parametrize("paid", [150, 149, 0], ids=["paid in full", "a dollar short", "nothing paid"])
def test_a_visit_the_patient_has_paid_is_settled_whatever_the_insurer_asked(store, ledger, tmp_path, carc, whole, paid):  # noqa: F811
    """The insurer put the visit on the patient until somebody answers its question, and the patient paid the practice all of it: there is
    nothing left to get. Until then the question is the practice's work."""
    tk = denied(store, reason=("PR", carc), status="4" if whole else "1")
    item(store, signal="CLAIM_DENIED_UNPAID" if whole else "DENIED_OTHER" if carc == "22" else "DENIED_MISSING_INFO", carc=carc, carc_group="PR",
         evidence={"unpaid": [["99213", S]], "codes": ["99213"]} if whole else {"carc_group": "PR"},
         line_key=None if whole else line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk,
         procedure_code=None if whole else "99213")
    load(store, ledger, tmp_path, [charge(F.link_no(1), amount=150), pay(F.link_no(1), F.check_no(1), 0), later(),
                                   *([patient_pay(paid)] if paid else [])])
    x = state(store, today="2026-06-01")
    if paid == 150:
        assert x["work_state"] == "done" and x["rule"] in ("patient_paid", "settled_by_patient", "moved_to_patient"), (x["rule"], x["state_basis"])
        assert "paid by the patient" in x["state_basis"] or "the patient paid $150.00" in x["state_basis"], x["state_basis"]
    else:
        assert x["work_state"] == "work_now" and x["rule"] not in ("bill_patient_denial", "patient_unpaid"), (x["work_state"], x["rule"], x["state_basis"])


@pytest.mark.parametrize("carc,rule,said", [
    ("22", "patient_paid", "Paid by the patient: EMA shows $60.00 paid by the patient, what Anthem / BCBS, which processed the claim first, left"),
    ("227", "moved_to_patient", "Settled by the patient: EMA shows $60.00 paid by the patient and the line closed")])
@pytest.mark.parametrize("paid", [60, 59, 0], ids=["paid in full", "a dollar short", "nothing paid"])
def test_the_share_the_first_insurer_left_is_settled_once_the_patient_paid_it(store, ledger, tmp_path, carc, rule, said, paid):  # noqa: F811
    """The first insurer left $60.00 of a $150.00 visit on the patient; the second one refused the whole claim until somebody answers its
    question, and the patient paid the $60.00. Nothing is left to get. (Dec 30, 2026: two such visits on the practice's own list.)"""
    remit(store, trace=F.check_no(1), paid_on="2026-03-27",
          claims=[{"pcn": F.claim_id(1), "status": "1", "received": "2026-03-05", "lines": [ln("99213", 150, 0, [("PR", "1", 60), ("CO", "45", 90)], lcn="1")]}])
    tk = denied(store, trace=F.check_no(2), paid_on="2026-04-10", payer="TESTCARE LIFE", reason=("PR", carc), status="4", received="2026-03-30")
    item(store, signal="CLAIM_DENIED_UNPAID", carc=carc, evidence={"unpaid": [["99213", S]], "codes": ["99213"]}, line_key=None, claim_key=f"{tk}-0",
         transaction_key=tk, procedure_code=None, payer_name="TESTCARE LIFE", payer_group="Testcare Life", payer_kind="other", payment_date="2026-04-10",
         expected_cents=6000, shortfall_cents=6000)
    load(store, ledger, tmp_path, [charge(F.link_no(1), amount=150), pay(F.link_no(1), F.check_no(1), 0), adj(F.link_no(1), "CO-45", 90), later(),
                                   *([patient_pay(paid)] if paid else [])])
    x = state(store, today="2026-06-01")
    if paid == 60:
        assert (x["work_state"], x["rule"]) == ("done", rule) and x["state_basis"].startswith(said), (x["rule"], x["state_basis"])
        assert x["proof"] and x["evidence"], x["proof"]
    else:
        assert x["work_state"] == "work_now" and x["rule"] not in ("bill_patient_denial", "patient_unpaid"), (x["work_state"], x["rule"], x["state_basis"])


@pytest.mark.parametrize("first,own,paid", [
    ([("CO", "45", 150)], [("PR", "22", 150)], 0),                                  # the first insurer left nothing on the patient
    ([("PR", "1", 60), ("CO", "45", 90)], [("CO", "22", 125), ("PR", "3", 25)], 25)],  # the copay is paid, and the insurer kept the rest itself
    ids=["nothing was the patient's", "only the copay was"])
def test_a_patient_who_owes_nothing_of_it_settles_nothing(store, ledger, tmp_path, first, own, paid):  # noqa: F811
    remit(store, trace=F.check_no(1), paid_on="2026-03-27",
          claims=[{"pcn": F.claim_id(1), "status": "1", "received": "2026-03-05", "lines": [ln("99213", 150, 0, first, lcn="1")]}])
    tk = remit(store, trace=F.check_no(2), paid_on="2026-04-10", payer="TESTCARE LIFE",
               claims=[{"pcn": F.claim_id(1), "status": "4", "received": "2026-03-30", "lines": [ln("99213", 150, 0, own, lcn="1")]}])
    item(store, signal="CLAIM_DENIED_UNPAID", carc="22", evidence={"unpaid": [["99213", S]], "codes": ["99213"]}, line_key=None, claim_key=f"{tk}-0",
         transaction_key=tk, procedure_code=None, payer_name="TESTCARE LIFE", payer_group="Testcare Life", payer_kind="other", payment_date="2026-04-10",
         expected_cents=6000, shortfall_cents=6000)
    load(store, ledger, tmp_path, [charge(F.link_no(1), amount=150), pay(F.link_no(1), F.check_no(1), 0), later(), *([patient_pay(paid)] if paid else [])])
    x = state(store, today="2026-06-01")
    assert x["work_state"] == "work_now" and x["rule"] != "patient_paid", (x["work_state"], x["rule"], x["state_basis"])
