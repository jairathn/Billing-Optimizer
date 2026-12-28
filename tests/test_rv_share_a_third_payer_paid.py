"""One payer refused a service, Medicare then allowed it on the patient's deductible, and the patient's supplement paid that deductible (or
part of it), or a Medicaid plan answered it. The bill to the patient is what that last payer left, never the whole of what Medicare left.
Invented data, on the file store and the compact image."""
from __future__ import annotations

import pytest

from remitwatch import actions, codes
from tests import ema_fixtures as F
from tests.test_bill_the_share_another_payer_left import MEDICARE, OTHER, read
from tests.test_ema_checks import adj, pay
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import D, P, charge, item, later, ledger, line_key, ln, load, remit  # noqa: F401

SUPPLEMENT = "AARP SUPPLEMENT TEST"


def three_answers(s, ledger, tmp_path, *, paid: float, left: float, posted: bool, payer: str = SUPPLEMENT, cfi: str = "12", why: list | None = None) -> None:
    """99214 at $210.00. Mar 2: refused (CO-96). Apr 2: Medicare allows $58.20, all of it on the deductible. Apr 20: `payer`, the supplement
    (claim status 2), pays `paid` of it and leaves `left` on the deductible, or answers with the reasons `why`. `posted`: EMA has its payment,
    so its line holds `left`."""
    tk = remit(s, trace=F.check_no(1), paid_on="2026-03-02", payer=OTHER, claims=[
        {"pcn": F.claim_id(1), "status": "1", "cfi": "12", "received": "2026-02-20", "lines": [ln("99214", 210, 0, [("CO", "96", 210)])]}])
    remit(s, trace=F.check_no(2), paid_on="2026-04-02", payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": "2026-02-21",
         "lines": [ln("99214", 210, 0, [("PR", "1", 58.20), ("CO", "45", 151.80)], allowed=58.20)]}])
    remit(s, trace=F.check_no(3), paid_on="2026-04-20", payer=payer, claims=[
        {"pcn": F.claim_id(1), "status": "2", "cfi": cfi,
         "lines": [ln("99214", 210, paid, why or [("OA", "23", 151.80), *([("PR", "1", left)] if left else [])], allowed=58.20)]}])
    item(s, signal="DENIED_NONCOVERED", carc="96", procedure_code="99214", billed_code="99214", charge_cents=21000,
         payment_date="2026-03-02", payer_kind="commercial", line_key=line_key(s, tk), claim_key=f"{tk}-0", transaction_key=tk)
    rows = [charge(F.link_no(1), cpt="99214", amount=210),
            adj(F.link_no(1), "CO-45", 151.80, cpt="99214", contractual=True, posted=D(2026, 4, 6), payer=P["medicare"])]
    if posted:
        rows.append(pay(F.link_no(1), F.check_no(3), paid, cpt="99214", posted=D(2026, 4, 25), payer=P["bcbs"]))
    load(s, ledger, tmp_path, rows + [later(posted=D(2026, 6, 1))])


def test_a_deductible_the_supplement_paid_is_not_billed_to_the_patient(store, ledger, tmp_path):
    """The supplement paid all $58.20 and EMA has not posted it yet: the patient owes nothing, so no bill of $58.20 goes out."""
    three_answers(store, ledger, tmp_path, paid=58.20, left=0, posted=False)
    x, n = read(store)
    said = " ".join([n["action"], *n["steps"]])
    assert "$58.20 on the patient's next statement" not in said and not n["action"].startswith("Bill the patient $58.20"), (x["work_state"], x["rule"], said)


@pytest.mark.parametrize("posted", [True, False], ids=["posted in EMA", "not posted yet"])
def test_only_what_the_supplement_left_is_billed_to_the_patient(store, ledger, tmp_path, posted):
    """The supplement paid $38.20 and left $20.00 on the deductible: the patient owes $20.00, which is also what EMA shows open once it is posted."""
    three_answers(store, ledger, tmp_path, paid=38.20, left=20.00, posted=posted)
    x, n = read(store)
    assert n["expected_cents"] == 2000, (x["work_state"], x["rule"], n["expected_cents"], " ".join([n["action"], *n["steps"]]))


@pytest.mark.parametrize("why", [[("CO", "45", 210)], [("OA", "23", 151.80), ("CO", "45", 58.20)]], ids=["CO-45 alone", "OA-23 and CO-45"])
def test_a_member_medicaid_answered_for_is_not_billed(store, ledger, tmp_path, why):
    """Medicaid is the patient's second plan. It paid nothing, put nothing on the patient and took the rest off (CO-45): its member owes
    nothing, as settled.share_to_bill itself says where Medicaid is the payer of the item."""
    three_answers(store, ledger, tmp_path, paid=0, left=0, posted=False, payer="KY MEDICAID TEST", cfi="MC", why=why)
    x, n = read(store)
    assert not n["action"].startswith("Bill the patient $58.20"), (x["work_state"], x["rule"], n["action"])


def test_a_deductible_somebody_else_answered_for_is_settled_and_says_by_whom(store, ledger, tmp_path):
    three_answers(store, ledger, tmp_path, paid=58.20, left=0, posted=False)
    x, _n = read(store)
    assert (x["work_state"], x["rule"]) == ("done", "applied_to_patient_share"), x["state_basis"]
    assert "then paid $58.20 on Apr 20, 2026: nothing is left to ask of anyone" in x["state_basis"], x["state_basis"]


def test_a_medicaid_plan_that_paid_nothing_settles_it_too(store, ledger, tmp_path):
    three_answers(store, ledger, tmp_path, paid=0, left=0, posted=False, payer="KENTUCKY MEDICAID TEST", cfi="MC", why=[("OA", "23", 210)])
    x, _n = read(store)
    assert (x["work_state"], x["rule"]) == ("done", "applied_to_patient_share") and "then paid nothing more" in x["state_basis"], x["state_basis"]


def test_a_supplement_that_refused_leaves_the_patient_what_medicare_left(store, ledger, tmp_path):
    three_answers(store, ledger, tmp_path, paid=0, left=0, posted=False, why=[("CO", "96", 210)])
    x, n = read(store)
    assert (x["work_state"], x["rule"], n["expected_cents"]) == ("work_now", "bill_patient_denial", 5820), x["state_basis"]


def _billed(s, on: str) -> None:
    actions.apply_status(s.conn, "F1", "appealed", "Billed the patient", actor="Biller One", at=f"{on}T15:00:00+00:00")
    s.conn.commit()


def test_a_bill_already_out_waits_for_what_the_supplement_left(store, ledger, tmp_path):
    """Billed on Apr 10 for Medicare's $58.20; on Apr 20 the supplement paid all but $20.00. The patient owes $20.00, and the bill is out: nobody bills
    them again before the time for it to be paid is over."""
    three_answers(store, ledger, tmp_path, paid=38.20, left=20.00, posted=True)
    _billed(store, "2026-04-10")
    x, n = read(store, "2026-04-25")
    assert (x["work_state"], x["rule"], n["expected_cents"]) == ("waiting", "billed_patient", 2000), (x["state_basis"], n["expected_cents"])


@pytest.mark.parametrize("since", ["medicaid answered", "medicare took it back and paid"])
def test_a_bill_whose_answer_was_replaced_waits_for_nobody(store, ledger, tmp_path, since):
    """Billed on Apr 10 for Medicare's $58.20. Then the member's Medicaid plan answered, or Medicare took its answer back and paid the $58.20 itself:
    the patient owes nothing, so the item stops waiting for them, and says what it would say if nobody had touched it."""
    if since == "medicaid answered":
        three_answers(store, ledger, tmp_path, paid=0, left=0, posted=False, payer="KENTUCKY MEDICAID TEST", cfi="MC", why=[("OA", "23", 210)])
    else:
        three_answers(store, ledger, tmp_path, paid=0, left=0, posted=False, why=[("CO", "96", 210)])
        remit(store, trace=F.check_no(4), paid_on="2026-05-05", payer=MEDICARE, claims=[
            {"pcn": F.claim_id(1), "status": "22", "cfi": "MB", "lines": [ln("99214", -210, 0, [("PR", "1", -58.20), ("CO", "45", -151.80)], allowed=-58.20)]},
            {"pcn": F.claim_id(1), "cfi": "MB", "lines": [ln("99214", 210, 58.20, [("CO", "45", 151.80)], allowed=58.20)]}])
    untouched, _n = read(store)
    _billed(store, "2026-04-10")
    x, _n = read(store)
    assert (x["work_state"], x["rule"], x["person"]) == (untouched["work_state"], untouched["rule"], True), (x["state_basis"], untouched["state_basis"])
    assert x["rule"] not in ("billed_patient", "patient_unpaid"), x["state_basis"]


def test_a_bill_somebody_sent_for_a_reason_of_their_own_waits_for_the_patient(store, ledger, tmp_path):
    """No answer on file leaves the patient anything (a signed notice does, which the app cannot see), and none came since the bill: the biller's word
    stands, and the item waits for the patient's payment."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-02", payer=OTHER, claims=[
        {"pcn": F.claim_id(1), "status": "1", "cfi": "12", "received": "2026-02-20", "lines": [ln("99214", 210, 0, [("CO", "96", 210)])]}])
    item(store, signal="DENIED_NONCOVERED", carc="96", procedure_code="99214", billed_code="99214", charge_cents=21000, payment_date="2026-03-02",
         payer_kind="commercial", line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="99214", amount=210), later(posted=D(2026, 6, 1))])
    _billed(store, "2026-04-10")
    x, _n = read(store, "2026-04-25")
    assert (x["work_state"], x["rule"], x["person"]) == ("waiting", "billed_patient", True), x["state_basis"]


@pytest.mark.parametrize("paid, off, owed", [(0, 210, 5820), (38.20, 171.80, 2000), (0, 58.20, 5820)],
                         ids=["the whole charge refused", "part paid, the rest of the charge refused", "the share refused"])
def test_a_refusal_puts_no_more_on_the_patient_than_the_first_payer_did(store, ledger, tmp_path, paid, off, owed):
    """The supplement refuses under PR-96: "the patient's". It names the whole charge, or all it did not pay of it, but Medicare allowed $58.20: the patient
    owes that, less what the supplement paid, and it is still the deductible."""
    three_answers(store, ledger, tmp_path, paid=paid, left=0, posted=False, why=[("PR", "96", off)])
    x, n = read(store)
    assert (x["work_state"], x["rule"], n["expected_cents"]) == ("work_now", "bill_patient_denial", owed), x["state_basis"]
    assert x["patient_share"]["pr"] == [("PR", "1", owed)], x["patient_share"]
    assert f"then paid {'$38.20' if paid else 'nothing more'} on Apr 20, 2026" in x["state_basis"], x["state_basis"]      # (it has answered: nobody bills it now)


def test_a_copay_the_supplement_leaves_is_a_copay(store, ledger, tmp_path):
    """Medicare's $58.20 was a deductible. The supplement paid $38.20 and left its member's $20.00 copay: that is what the patient's bill is for."""
    three_answers(store, ledger, tmp_path, paid=38.20, left=0, posted=False, why=[("OA", "23", 151.80), ("PR", "3", 20.00)])
    x, _n = read(store)
    assert x["patient_share"]["pr"] == [("PR", "3", 2000)], x["patient_share"]


def test_a_supplement_that_paid_the_whole_share_settles_it_whatever_else_it_refused(store, ledger, tmp_path):
    three_answers(store, ledger, tmp_path, paid=58.20, left=0, posted=False, why=[("PR", "96", 151.80)])
    x, _n = read(store)
    assert (x["work_state"], x["rule"]) == ("done", "applied_to_patient_share"), x["state_basis"]


def _refused_whole_by_the_supplement(s, ledger, tmp_path, *more, refused: float = 210) -> None:
    """99214 at $210.00. Apr 2: Medicare allows $58.20, all of it on the deductible. Apr 20: the supplement refuses the whole claim (PR-96 on all $210.00).
    `refused`: what it says it refuses.
    The item is that claim's, with no line of its own. `more`: later answers of the supplement."""
    remit(s, trace=F.check_no(2), paid_on="2026-04-02", payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "status": "19", "cfi": "MB", "received": "2026-03-21",
         "lines": [ln("99214", 210, 0, [("PR", "1", 58.20), ("CO", "45", 151.80)], allowed=58.20)]}])
    tk = remit(s, trace=F.check_no(3), paid_on="2026-04-20", payer=SUPPLEMENT, claims=[
        {"pcn": F.claim_id(1), "status": "4", "cfi": "12", "lines": [ln("99214", 210, 0, [("PR", "96", refused), *([("OA", "23", 210 - refused)] if refused < 210 else [])], allowed=58.20)]}])
    for i, (on, paid, why) in enumerate(more):
        remit(s, trace=F.check_no(4 + i), paid_on=on, payer=SUPPLEMENT, claims=[
            {"pcn": F.claim_id(1), "status": "2", "cfi": "12", "lines": [ln("99214", 210, paid, why, allowed=58.20)]}])
    group, kind = codes.normalize_payer(SUPPLEMENT)
    item(s, signal="CLAIM_DENIED_UNPAID", carc="96", charge_cents=21000, payment_date="2026-04-20", payer_name=SUPPLEMENT, payer_group=group, payer_kind=kind,
         procedure_code=None, billed_code=None, claim_key=f"{tk}-0", transaction_key=tk, evidence={"codes": ["99214"], "claim_charge_cents": 21000})
    load(s, ledger, tmp_path, [charge(F.link_no(1), cpt="99214", amount=210),
                               adj(F.link_no(1), "CO-45", 151.80, cpt="99214", contractual=True, posted=D(2026, 4, 6), payer=P["medicare"]),
                               later(posted=D(2026, 6, 1))])


@pytest.mark.parametrize("refused", [210, 58.20], ids=["the whole charge", "the share"])
def test_the_refusal_an_item_is_about_is_no_later_answer(store, ledger, tmp_path, refused):
    """28 Dec 2026, on the practice's own data: the item said to bill the patient the whole charge, because the supplement refused the whole charge."""
    _refused_whole_by_the_supplement(store, ledger, tmp_path, refused=refused)
    x, n = read(store)
    assert (x["work_state"], x["rule"], n["expected_cents"]) == ("work_now", "bill_patient_denial", 5820), x["state_basis"]
    assert "bill the patient $58.20" in x["state_basis"] and "$210.00" not in x["state_basis"] and "paid nothing more" not in x["state_basis"], x["state_basis"]


def test_a_later_payment_of_the_same_supplement_comes_off_the_bill(store, ledger, tmp_path):
    _refused_whole_by_the_supplement(store, ledger, tmp_path, ("2026-05-08", 38.20, [("OA", "23", 151.80), ("PR", "1", 20.00)]))
    x, n = read(store)
    assert "$58.20" not in n["action"] and "$210.00" not in n["action"], (x["work_state"], x["rule"], n["action"], x["state_basis"])
    assert x["work_state"] != "work_now" or n["expected_cents"] == 2000, (x["rule"], n["expected_cents"], x["state_basis"])

