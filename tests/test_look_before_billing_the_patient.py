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
from tests.test_states import charge, item, later, ledger, line_key, ln, load, pay, remit, state, store  # noqa: F401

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
    f, got = visit(w, code=code, why=why, second=None)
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


def test_an_answer_with_a_reason_of_its_own_stays_the_patients(store, ledger, tmp_path):  # noqa: F811
    x, got = _asked_for(store, ledger, tmp_path, "204", None)
    assert (x["work_state"], x["rule"]) == ("work_now", "bill_patient_denial"), (x["rule"], x["state_basis"])
    assert got["next_step"]["action"].startswith("Bill the patient $150.00: Humana put this service on the patient (PR-204 $150.00"), got["next_step"]["action"]
