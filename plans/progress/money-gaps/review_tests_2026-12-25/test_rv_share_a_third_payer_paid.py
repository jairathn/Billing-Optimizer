"""One payer refused a service, Medicare then allowed it on the patient's deductible, and the patient's supplement paid that deductible (or
part of it), or a Medicaid plan answered it. The bill to the patient is what that last payer left, never the whole of what Medicare left.
Invented data, on the file store and the compact image."""
from __future__ import annotations

import pytest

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
