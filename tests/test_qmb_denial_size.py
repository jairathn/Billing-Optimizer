"""
A denial of a Qualified Medicare Beneficiary's service is worth the payer's share only.

The judge's reads of 11 Dec 2026: a Humana Medicare Advantage visit denied for a missing modifier was listed at the
plan's whole allowed amount for the code. The claim's paid lines carried N781 and N782 (the patient is a Medicaid or QMB
beneficiary: do not bill, review the patient's liability), and EMA had taken the patient's coinsurance off. Overturned,
the denial brings only what the plan pays of its allowed amount: the coinsurance cannot be billed to the patient. Now
such a denial is sized at the plan's rate times the share of the allowed amount the plan paid on the claim's paid lines
that carry the remark (its coinsurance and sequestration out), in the list and in the drawer alike, and the payer's
rate stays its expected amount (states.RATE_KEPT_SIZES). The same denial without the remark keeps its whole rate.

Invented data only (tests/test_features claim and svc, tests/test_remitwatch remit), on the server's store file and the
compact image the serverless cycle analyses.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# list/states' Humana visit: the merge with list/story named its date and line HUMANA_DOS and HUMANA_VISIT
from tests.test_dispute_after_corrected_limit import BOOK, HUMANA_DOS as DOS, HUMANA_VISIT as VISIT, INSIDE, PAY  # noqa: E402
from tests.test_features import claim, svc  # noqa: E402
from tests.test_payer_windows import _run  # noqa: E402

# the repair the plan paid: allowed $600.00, coinsurance $120.00 on the patient, sequestration $9.60, $470.40 paid
REPAIR_QMB = svc("14040", "900.00", "470.40", "600.00", "CAS*CO*45*300.00~CAS*PR*2*120.00~CAS*CO*253*9.60~", dos=DOS) + "LQ*HE*N781~LQ*HE*N782~"
REPAIR = svc("14040", "900.00", "470.40", "600.00", "CAS*CO*45*300.00~CAS*PR*2*120.00~CAS*CO*253*9.60~", dos=DOS)
# the same repair with the year's deductible ($150.00) met on it first: coinsurance $90.00 and sequestration $7.20 of the
# $450.00 left, $352.80 paid. The deductible is taken once: the visit, overturned, pays the plan's share of its whole rate
REPAIR_QMB_DEDUCTIBLE = svc("14040", "900.00", "352.80", "600.00",
                            "CAS*CO*45*300.00~CAS*PR*1*150.00~CAS*PR*2*90.00~CAS*CO*253*7.20~", dos=DOS) + "LQ*HE*N781~"
# the same repair under a plan with a $40.00 copay and no coinsurance: sequestration $11.20 of the $560.00 left, $548.80
# paid. The copay is the visit's, taken once
REPAIR_QMB_COPAY = svc("14040", "900.00", "548.80", "600.00", "CAS*CO*45*300.00~CAS*PR*3*40.00~CAS*CO*253*11.20~", dos=DOS) + "LQ*HE*N782~"


def _item(tmp_path, compact: bool, repair: str) -> tuple:
    """The refused visit's item. Its modifier 57 is right for the day's 90-day repair, so since 24 Dec 2026 it is filed as a visit
    refused beside a surgery (detect._emit_57), the appeal as billed; what it is worth is the same."""
    got = _run(tmp_path, compact, BOOK + [claim(300, VISIT + repair, cfi="16", plan="", dos=DOS)], PAY, "HUMANA", "61101", today=INSIDE)
    store = got.pop("_store")
    [f] = [f for f in got.values() if f["procedure_code"] == "99215"]
    assert (f["signal"], f["actionable"], f["carc"]) == ("EM_BUNDLED_MOD57_MAJOR", "appeal", "16"), (f["signal"], f["actionable"], f["carc"])
    return store, f


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_a_qmb_patients_denial_is_worth_the_payers_share_in_the_list_and_the_drawer(tmp_path, compact):
    from remitwatch import story
    store, f = _item(tmp_path, compact, REPAIR_QMB)
    try:
        # the plan's rate for 99215 ($131.45) times what it paid of its allowed amount on the claim's QMB line (0.784)
        assert (f["expected_cents"], f["shortfall_cents"]) == (13145, 10306), (f["expected_cents"], f["shortfall_cents"])
        nxt = story.next_step(store.conn, f["finding_id"], today=INSIDE)
        assert nxt["expected_cents"] == 10306, (nxt["expected_cents"], nxt["expected_basis"])
        assert "Qualified Medicare Beneficiary" in nxt["expected_basis"] and "N781" in nxt["expected_basis"], nxt["expected_basis"]
    finally:
        store.close()


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
@pytest.mark.parametrize("repair, cents", [(REPAIR_QMB_DEDUCTIBLE, 10306), (REPAIR_QMB_COPAY, 12882)], ids=["deductible", "copay"])
def test_a_deductible_or_a_copay_the_paid_line_carried_never_shrinks_the_payers_share(tmp_path, compact, repair, cents):
    """The review of 11 Dec 2026 (H1): a deductible (PR-1) or a copay (PR-3) on the claim's paid line is taken once, so it
    is no part of the share the plan keeps of the visit's rate. The share is what the plan paid of its allowed amount less
    them: $131.45 x 0.784 with 20% coinsurance and 2% sequestration, $131.45 x 0.98 with a copay alone."""
    from remitwatch import story
    store, f = _item(tmp_path, compact, repair)
    try:
        assert (f["expected_cents"], f["shortfall_cents"]) == (13145, cents), (f["expected_cents"], f["shortfall_cents"])
        assert story.next_step(store.conn, f["finding_id"], today=INSIDE)["expected_cents"] == cents
    finally:
        store.close()


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_without_the_remark_the_denial_keeps_the_whole_rate(tmp_path, compact):
    from remitwatch import story
    store, f = _item(tmp_path, compact, REPAIR)
    try:
        assert (f["expected_cents"], f["shortfall_cents"]) == (13145, 13145), (f["expected_cents"], f["shortfall_cents"])
        assert story.next_step(store.conn, f["finding_id"], today=INSIDE)["expected_cents"] == 13145
    finally:
        store.close()


def test_the_share_is_read_from_the_claims_paid_lines_that_carry_the_remark():
    from remitwatch import states
    item = {"category": "denial", "payer_kind": "medicare_advantage", "payer_group": "Humana Medicare Advantage", "paid_cents": 0,
            "expected_cents": 10000, "shortfall_cents": 10000, "line_key": "L1", "claim_key": "C1"}
    own = {"line_key": "L1", "claim_key": "C1", "paid": 0, "allowed": None, "charge": 20000, "adj": [("CO", "16", 20000)], "rmk": [],
           "crmk": [], "status": "1", "reversed_by": None, "payer": "HUMANA", "cfi": "16"}
    paid = {"line_key": "L2", "claim_key": "C1", "paid": 7840, "allowed": 10000, "charge": 15000,
            "adj": [("CO", "45", 5000), ("PR", "2", 2000), ("CO", "253", 160)], "rmk": ["N781"], "crmk": [], "status": "1",
            "reversed_by": None, "payer": "HUMANA", "cfi": "16"}
    fx = {"item": item, "r835": {"rows": [own], "day_rows": [paid]}}
    got = states.qmb_share(fx)
    assert got and got["cents"] == 7840 and got["ratio"] == pytest.approx(0.784), got
    assert states.qmb_share(dict(fx, r835={"rows": [own], "day_rows": [dict(paid, rmk=[])]})) is None
    assert states.qmb_share(dict(fx, r835={"rows": [own], "day_rows": [dict(paid, rmk=[], crmk=["N782"])]}))["cents"] == 7840
    assert states.qmb_share(dict(fx, item=dict(item, payer_kind="commercial"))) is None
    assert states.qmb_share(dict(fx, item=dict(item, paid_cents=500))) is None
    # another claim's paid line (another visit) says nothing of this one; another payer's payment may cover the share
    assert states.qmb_share(dict(fx, r835={"rows": [own], "day_rows": [dict(paid, claim_key="C9")]})) is None
    medicaid = dict(paid, line_key="L3", claim_key="C2", paid=2000, allowed=None, rmk=[], adj=[("OA", "23", 8000)], payer="MEDICAID TEST",
                    cfi="MC", svc="2026-03-02", code="14040")
    both = dict(paid, svc="2026-03-02", code="14040")
    assert states.qmb_share(dict(fx, r835={"rows": [own], "day_rows": [both, medicaid]})) is None
    assert states.qmb_share(dict(fx, r835={"rows": [own], "day_rows": [both, dict(medicaid, paid=0)]}))["cents"] == 7840
    # with no allowed amount on the 835, it is the payment, the patient's share and the sequestration
    assert states.qmb_share(dict(fx, r835={"rows": [own], "day_rows": [dict(paid, allowed=None)]}))["cents"] == 7840
    # a deductible (PR-1) or a copay (PR-3) on the paid line is taken once: the share is of the allowed amount less them,
    # with or without the allowed amount on the 835
    met = dict(paid, paid=5880, allowed=10000, adj=[("CO", "45", 5000), ("PR", "1", 2500), ("PR", "2", 1500), ("CO", "253", 120)])
    assert states.qmb_share(dict(fx, r835={"rows": [own], "day_rows": [met]}))["cents"] == 7840
    assert states.qmb_share(dict(fx, r835={"rows": [own], "day_rows": [dict(met, allowed=None)]}))["cents"] == 7840
    copay = dict(paid, paid=9604, allowed=10000, adj=[("CO", "45", 5000), ("PR", "3", 200), ("CO", "253", 196)])
    assert states.qmb_share(dict(fx, r835={"rows": [own], "day_rows": [copay]}))["cents"] == 9800
    # a line the deductible took whole paid nothing: no share is read from it
    assert states.qmb_share(dict(fx, r835={"rows": [own], "day_rows": [dict(met, paid=0, adj=[("CO", "45", 5000), ("PR", "1", 10000)])]})) is None
