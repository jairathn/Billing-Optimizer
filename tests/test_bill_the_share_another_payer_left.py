"""
One payer refused a service and another payer allowed it, all of it on the patient's deductible, coinsurance or copay
(settled.applied_to_share). The item is a bill to the patient for that share, and its step has to say so as it is.

25 Dec 2026, a hand read of the list: the step of such an item said "Bill the patient $0", with the refusal's own reason,
because the refusal put nothing on the patient. It also told the two answers in the wrong order when the refusal came first.

Every patient, claim, payer and amount is invented (the builders of tests/test_states.py and tests/ema_fixtures.py). Each
test runs on the server's file store and on the compact in-memory image the serverless site builds.
"""
from __future__ import annotations

import pytest

from remitwatch import actions, states, story
from tests import ema_fixtures as F
from tests.test_ema_checks import adj, patient_pay
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import D, P, charge, item, later, ledger, line_key, ln, load, remit  # noqa: F401

MEDICARE, OTHER, TODAY = "KY MEDICARE TEST", "BLUE CROSS TEST", "2026-06-05"
YES, NO = "Medicare KY (CGS J15)", "Anthem / BCBS"          # the names the pages give the two: the one that allowed the service, the one that refused
DEDUCTIBLE = [("PR", "1", 58.20)]


def two_answers(s, ledger, tmp_path, *, refused="2026-03-02", allowed="2026-04-02", share=DEDUCTIBLE, posted=True, paid=0.0):
    """99214 billed at $210.00: one payer refused it (CO-96) on `refused`; Medicare allowed what `share` adds up to on `allowed`, all of it on
    the patient. `posted`: EMA has Medicare's contractual part, so its line holds the share alone. `paid`: by the patient."""
    left = round(sum(a for _g, _c, a in share), 2)
    off = round(210 - left, 2)

    def refusal():
        return remit(s, trace=F.check_no(1), paid_on=refused, payer=OTHER, claims=[
            {"pcn": F.claim_id(1), "status": "1", "cfi": "12", "received": "2026-02-20", "lines": [ln("99214", 210, 0, [("CO", "96", 210)])]}])

    def answer():
        remit(s, trace=F.check_no(2), paid_on=allowed, payer=MEDICARE, claims=[
            {"pcn": F.claim_id(1), "cfi": "MB", "received": "2026-02-21",
             "lines": [ln("99214", 210, 0, [*share, ("CO", "45", off)], allowed=left)]}])
    tk = refusal() if refused <= allowed else None
    answer()
    tk = tk or refusal()
    item(s, signal="DENIED_NONCOVERED", carc="96", procedure_code="99214", billed_code="99214", charge_cents=21000,
         payment_date=refused, payer_kind="commercial", line_key=line_key(s, tk), claim_key=f"{tk}-0", transaction_key=tk)
    rows = [charge(F.link_no(1), cpt="99214", amount=210)]
    if posted:
        rows.append(adj(F.link_no(1), "CO-45", off, cpt="99214", contractual=True, posted=D(2026, 4, 6), payer=P["medicare"]))
    if paid:
        rows.append(patient_pay(paid, cpt="99214", posted=D(2026, 5, 1)))
    load(s, ledger, tmp_path, rows + [later(posted=D(2026, 6, 1))])


def read(s, today=TODAY):
    """The item's state and its next step."""
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    return states.state_of(s.conn, f, today=today), story.next_step(s.conn, "F1", today=today)


def test_the_step_names_the_amount_the_other_payer_left_on_the_deductible(store, ledger, tmp_path):
    """Refused on Mar 2, allowed on Apr 2 with $58.20 on the deductible: bill the patient $58.20, from that answer, never $0 for the refusal."""
    two_answers(store, ledger, tmp_path)
    x, n = read(store)
    assert (x["work_state"], x["rule"], x["size_cents"]) == ("work_now", "bill_patient_denial", 5820), x["state_basis"]
    assert n["action"].startswith(f"Bill the patient $58.20: {YES} put this service on the patient (PR-1 $58.20: the patient's deductible)."), n["action"]
    assert n["expected_cents"] == 5820 and "$0" not in n["action"] and "CO-96" not in n["action"], n["action"]
    said = " ".join(n["steps"])
    assert "put $58.20 on the patient's next statement" in said and "$0" not in said and "answered after it" not in said, said
    assert NO not in n["action"], n["action"]


def test_the_two_answers_are_told_in_the_order_of_their_dates(store, ledger, tmp_path):
    two_answers(store, ledger, tmp_path)
    x, _n = read(store)
    assert x["state_basis"] == (f"{NO} denied the service (CO-96); {YES} then allowed it and put $58.20 on the patient (PR-1 (deductible)): "
                                "bill the patient $58.20"), x["state_basis"]


def test_a_refusal_after_the_answer_reads_as_before(store, ledger, tmp_path):
    """The other order (a second payer's refusal of what the first left): the words of before, and the same step."""
    two_answers(store, ledger, tmp_path, refused="2026-04-20")
    x, n = read(store)
    assert x["state_basis"] == (f"{YES} allowed the service and put $58.20 on the patient (PR-1 (deductible)); {NO} then denied it (CO-96): "
                                "bill the patient $58.20"), x["state_basis"]
    assert n["action"].startswith(f"Bill the patient $58.20: {YES} put this service on the patient (PR-1 $58.20: the patient's deductible)."), n["action"]


def test_two_answers_of_one_day_are_not_put_in_an_order(store, ledger, tmp_path):
    two_answers(store, ledger, tmp_path, refused="2026-04-02")
    x, _n = read(store)
    assert "denied it the same day (CO-96)" in x["state_basis"] and " then " not in x["state_basis"], x["state_basis"]


@pytest.mark.parametrize("share, pr, why", [
    ([("PR", "2", 41.50)], "PR-2 $41.50", "the patient's coinsurance"),
    ([("PR", "3", 35.00)], "PR-3 $35.00", "the patient's copay"),
    ([("PR", "1", 30.00), ("PR", "2", 12.40)], "PR-1 $30.00, PR-2 $12.40", "the patient's deductible and coinsurance"),
])
def test_the_step_calls_the_share_what_it_is(store, ledger, tmp_path, share, pr, why):
    """A coinsurance is never called a deductible, nor either "not the payer's to pay"."""
    two_answers(store, ledger, tmp_path, share=share)
    _x, n = read(store)
    left = f"${sum(a for _g, _c, a in share):.2f}"
    assert n["action"].startswith(f"Bill the patient {left}: ") and f"({pr}: {why})" in n["action"], n["action"]


def test_what_the_patient_paid_comes_off_the_bill(store, ledger, tmp_path):
    two_answers(store, ledger, tmp_path, paid=20.00)
    x, n = read(store)
    assert x["size_cents"] == 3820 and x["state_basis"].endswith("bill the patient $38.20 (EMA shows $20.00 paid by the patient)"), x["state_basis"]
    assert n["action"].startswith("Bill the patient $38.20 (the rest: EMA shows $20.00 of $58.20 paid by the patient): "), n["action"]


def test_the_patient_paid_it_all_and_the_order_is_right_there_too(store, ledger, tmp_path):
    two_answers(store, ledger, tmp_path, paid=58.20)
    x, _n = read(store)
    assert (x["work_state"], x["rule"]) == ("done", "paid_by_patient_after_first_payer"), x["state_basis"]
    assert x["state_basis"].startswith(f"{NO} denied the service (CO-96); {YES} then allowed it and put all $58.20 on the patient (PR-1 (deductible)), "
                                       "and EMA shows $58.20 paid by the patient"), x["state_basis"]


@pytest.mark.parametrize("posted", [True, False])
def test_the_answer_is_posted_first_only_where_ema_does_not_have_it(store, ledger, tmp_path, posted):
    """EMA's line still at the whole charge: that answer is posted first, so the line shows what the patient owes. Posted already: never asked."""
    two_answers(store, ledger, tmp_path, posted=posted)
    _x, n = read(store)
    assert any(s.startswith(f"Post {YES}'s answer of Apr 2, 2026 in EMA first") for s in n["steps"]) is (not posted), n["steps"]


@pytest.mark.parametrize("today, state, rule", [("2026-06-05", "waiting", "billed_patient"), ("2026-09-15", "work_now", "patient_unpaid")])
def test_the_steps_own_button_waits_for_the_patient_not_for_the_payer(store, ledger, tmp_path, today, state, rule):
    """The step says to press Billed the patient. The item then waits for the patient's $58.20, and once two statements have gone by it says to
    send another: it never waits for an answer of the payer that refused the service, at that payer's price."""
    two_answers(store, ledger, tmp_path)
    actions.apply_status(store.conn, "F1", "appealed", "Billed the patient", actor="Biller One", at="2026-06-03T15:00:00+00:00")
    store.conn.commit()
    x, n = read(store, today)
    assert (x["work_state"], x["rule"], x["person"]) == (state, rule, True), x["state_basis"]
    assert n["expected_cents"] == 5820, n
    said = " ".join([x["state_basis"], n["action"], *n["steps"]])
    assert "the payer has not answered" not in said and NO not in said, said
    if state == "work_now":
        assert n["action"].startswith("Send the patient another statement for $58.20, or mark it Done"), n["action"]


def test_the_patients_payment_closes_it(store, ledger, tmp_path):
    two_answers(store, ledger, tmp_path, paid=58.20)
    actions.apply_status(store.conn, "F1", "appealed", "Billed the patient", actor="Biller One", at="2026-04-10T15:00:00+00:00")
    store.conn.commit()
    x, _n = read(store)
    assert (x["work_state"], x["rule"]) == ("done", "patient_paid") and "$58.20 paid by the patient" in x["state_basis"], x["state_basis"]


def test_a_claim_sent_to_the_payer_still_waits_for_the_payer(store, ledger, tmp_path):
    """Sent, not billed to the patient: the payer that refused it owes the next word, as before."""
    two_answers(store, ledger, tmp_path)
    actions.apply_status(store.conn, "F1", "appealed", "Corrected claim sent", actor="Biller One", at="2026-06-03T15:00:00+00:00")
    store.conn.commit()
    x, _n = read(store)
    assert x["work_state"] == "waiting" and x["rule"] != "billed_patient" and x.get("patient_share") is None, (x["rule"], x["state_basis"])
