"""Another insurer refused a visit; Medicare allowed it and put $58.20 on the patient's deductible. The claim went to Medicare a second time
and came back refused as a duplicate (CO-18): that answer says nothing of the service, and the patient still owes the $58.20. The step warns
that Medicare "put this service on the practice (CO-18)" and tells the biller to press Done instead of billing. Invented data, on both kinds
of store."""
from __future__ import annotations

from tests import ema_fixtures as F
from tests.test_bill_the_share_another_payer_left import MEDICARE, OTHER, read
from tests.test_ema_checks import adj
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import D, P, charge, item, later, ledger, line_key, ln, load, remit  # noqa: F401


def test_a_duplicate_refusal_is_no_reason_not_to_bill(store, ledger, tmp_path):
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-02", payer=OTHER, claims=[
        {"pcn": F.claim_id(1), "status": "1", "cfi": "12", "received": "2026-02-20", "lines": [ln("99214", 210, 0, [("CO", "96", 210)])]}])
    remit(store, trace=F.check_no(2), paid_on="2026-04-02", payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": "2026-02-21", "lines": [ln("99214", 210, 0, [("PR", "1", 58.20), ("CO", "45", 151.80)], allowed=58.20)]}])
    remit(store, trace=F.check_no(3), paid_on="2026-05-12", payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": "2026-05-01", "lines": [ln("99214", 210, 0, [("CO", "18", 210)])]}])
    item(store, signal="DENIED_NONCOVERED", carc="96", procedure_code="99214", billed_code="99214", charge_cents=21000,
         payment_date="2026-03-02", payer_kind="commercial", line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="99214", amount=210),
                                   adj(F.link_no(1), "CO-45", 151.80, cpt="99214", contractual=True, posted=D(2026, 4, 6), payer=P["medicare"]),
                                   later(posted=D(2026, 6, 1))])
    x, n = read(store, "2026-06-05")
    assert (x["work_state"], x["rule"], n["expected_cents"]) == ("work_now", "bill_patient_denial", 5820)
    said = " ".join(n["steps"])
    assert "CO-18" not in said and "do not bill" not in said, said
