"""Fourth review of the detection group (3b28f73): the cases the proposed fix should pin, never committed. Invented data
only (KY MEDICARE and TESTGAP SUPPLEMENT, tests/test_fx_ledger.py's invented payers; the invented payer id MCRKY2; claim
ids ZZ00T....C...). Run inside a tree copy's tests/ directory: fails at 3b28f73, passes with K14's `again` read by the
payer group (proto_again.diff)."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.test_audit_money_rules import _env, kind  # noqa: E402,F401
from tests.test_detect_more_money_gaps import KYM, SUPP, SVC, _run, failing_checks, items, usual  # noqa: E402
from tests.test_selfcheck import remit  # noqa: E402


@pytest.mark.parametrize("status", ["1", "19", "2"], ids=["share_status_1", "share_status_19", "share_status_2"])
def test_medicares_token_under_another_of_its_payer_ids_beside_the_supplements_share(kind, status):
    """684a1d1's world (Medicare's CO-16 denial, then its token $3.50 of the $4.38 it allowed with PR-2 $0.88, and the
    supplement's $0.88 with OA-23), where Medicare's token came under another of its payer ids (MCRKY2: the same name and
    payer group). Medicare's own payment stands, so K14 keeps the whole worth: $85.62 left, as with its own payer id.
    At 3b28f73 the status 1 share sizes the denial at Medicare's 80 percent ($67.62 left: $18 under); 684a1d1 gave $85.62."""
    c = kind.conn
    usual(c, payer=KYM)
    remit(c, "2026-09-25", "ZZ00T0141C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **KYM)
    remit(c, "2026-10-20", "ZZ00T0141C002", [("99213", 150, 3.50, [("PR", "2", 0.88), ("CO", "45", 145.62)], SVC, {"allowed": 4.38})],
          **dict(KYM, payer_id="MCRKY2"))
    remit(c, "2026-10-27", "ZZ00T0141C002", [("99213", 150, 0.88, [("OA", "23", 149.12)], SVC)], status=status, **SUPP)
    det = _run(kind)
    got = items(kind.conn, "ZZ00T0141")
    assert [(i["work_state"], i["status"], i["shortfall_cents"], i["expected_cents"]) for i in got] == \
        [("work_now", "open", 8562, 9000)], got
    assert got[0]["evidence"]["paid_short"]["left_cents"] == 8562 and "80 percent" not in got[0]["evidence"]["basis"], got[0]
    assert failing_checks(det) == []


@pytest.mark.parametrize("status", ["1", "2"], ids=["share_status_1", "share_status_2"])
def test_medicares_payment_under_another_of_its_payer_ids_beside_the_share_recovers_the_whole_worth(kind, status):
    """Medicare's CO-16 denial, then Medicare paid the corrected claim in full under another of its payer ids ($72, PR-2
    $18) and the supplement paid the $18 with OA-23: the denial closes, and the service brought $90, as with Medicare's own
    payer id. At 3b28f73 the status 1 share sizes the denial at $72 and the closure records $72 recovered."""
    c = kind.conn
    usual(c, payer=KYM)
    remit(c, "2026-09-25", "ZZ00T0141C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **KYM)
    remit(c, "2026-10-20", "ZZ00T0141C002", [("99213", 150, 72, [("PR", "2", 18), ("CO", "45", 60)], SVC, {"allowed": 90})],
          **dict(KYM, payer_id="MCRKY2"))
    remit(c, "2026-10-27", "ZZ00T0141C002", [("99213", 150, 18, [("OA", "23", 132)], SVC)], status=status, **SUPP)
    det = _run(kind)
    got = items(kind.conn, "ZZ00T0141")
    assert [(i["work_state"], i["status"], i["expected_cents"], i["recovered_cents"]) for i in got] == \
        [("done", "resolved", 9000, 9000)], got
    assert failing_checks(det) == []
