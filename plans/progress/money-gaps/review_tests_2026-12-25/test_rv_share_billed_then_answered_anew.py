"""A biller pressed "Billed the patient" on the bill for the share Medicare left ($58.20, its deductible), of a service another insurer had
refused. Two weeks later Medicare takes that answer back and gives a new one. Nothing was ever sent to the insurer that refused, so nothing is
waited for from it (rule 3: "I billed the patient" waits for the patient, not for the payer). Invented data, on both kinds of store."""
from __future__ import annotations

import pytest

from remitwatch import actions, states
from tests import ema_fixtures as F
from tests.test_bill_the_share_another_payer_left import MEDICARE, NO, OTHER, read
from tests.test_ema_checks import adj
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import D, P, charge, item, later, ledger, line_key, ln, load, remit  # noqa: F401

PAID = ln("99214", 210, 46.56, [("PR", "2", 11.64), ("CO", "45", 151.80)], allowed=58.20)          # the deductible was met after all
SAME = ln("99214", 210, 0, [("PR", "1", 58.20), ("CO", "45", 151.80)], allowed=58.20)              # the same answer again
REFUSED = ln("99214", 210, 0, [("CO", "50", 210)])                                                 # refused after a review


def _billed_then(s, ledger, tmp_path, new: dict | None) -> None:
    tk = remit(s, trace=F.check_no(1), paid_on="2026-03-02", payer=OTHER, claims=[
        {"pcn": F.claim_id(1), "status": "1", "cfi": "12", "received": "2026-02-20", "lines": [ln("99214", 210, 0, [("CO", "96", 210)])]}])
    remit(s, trace=F.check_no(2), paid_on="2026-04-02", payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": "2026-02-21", "lines": [SAME]}])
    item(s, signal="DENIED_NONCOVERED", carc="96", procedure_code="99214", billed_code="99214", charge_cents=21000,
         payment_date="2026-03-02", payer_kind="commercial", line_key=line_key(s, tk), claim_key=f"{tk}-0", transaction_key=tk)
    load(s, ledger, tmp_path, [charge(F.link_no(1), cpt="99214", amount=210),
                               adj(F.link_no(1), "CO-45", 151.80, cpt="99214", contractual=True, posted=D(2026, 4, 6), payer=P["medicare"]),
                               later(posted=D(2026, 7, 1))])
    x, n = read(s, "2026-06-05")
    assert x["rule"] == "bill_patient_denial" and n["expected_cents"] == 5820, (x["rule"], n["expected_cents"])
    actions.apply_status(s.conn, "F1", "appealed", states.BILLED_PATIENT, actor="Biller One", at="2026-06-05T15:00:00+00:00")
    s.conn.commit()
    if new:
        remit(s, trace=F.check_no(4), paid_on="2026-06-20", payer=MEDICARE, claims=[
            {"pcn": F.claim_id(1), "status": "22", "cfi": "MB", "lines": [ln("99214", -210, 0, [("PR", "1", -58.20), ("CO", "45", -151.80)], allowed=-58.20)]},
            {"pcn": F.claim_id(1), "status": "1", "cfi": "MB", "lines": [new]}])


@pytest.mark.parametrize("new", [None, SAME, PAID, REFUSED], ids=["no new answer", "the same again", "it pays, $11.64 coinsurance", "it refuses"])
def test_a_bill_to_the_patient_never_waits_for_the_insurer_that_refused(store, ledger, tmp_path, new):
    _billed_then(store, ledger, tmp_path, new)
    x, n = read(store, "2026-07-02")
    assert f"Wait for {NO}'s answer" not in n["action"], (x["work_state"], x["rule"], n["action"])
