"""
A Medicaid member's missing referral is worth what the plan pays once the referral is on the claim, not the charge.

The judge's reads of 11 Dec 2026: a Medicaid plan denied a new patient's visit for a missing referral (PR-288) and put
the whole charge on the member. A Medicaid member is never billed: the work is a retroactive referral and a corrected
claim, and what that brings is the plan's own rate for the code. The list showed the charge. detect._payer_work_size
already stores a patient-group denial whose work is with the payer at the payer's rate, but the Medicaid member's
referral item is decided as "bill_patient_denial" (a rule of the patient's side), so it kept the charge.

Now states sizes it at the plan's rate where archive rule 8 kept one (states.MEDICAID_REFERRAL_SIZE), in the list and in
the drawer alike. A member of a plan that is not Medicaid is still billed the share the plan put on them, and with no rate
of the plan's own on file the item keeps that figure and says so. Invented data only (the X12 builders of
tests/test_features.py, detection over them), on the server's store file and on the compact image.
"""
from __future__ import annotations

import json

import pytest

from tests.test_features import claim, clean_visits, svc
from tests.test_payer_windows import _run

DOS = "20260302"
PAY = "20260410"
TODAY = "2026-05-01"


def _item(tmp_path, compact: bool, *, cfi: str = "MC", paid_lines: int = 6) -> tuple:
    """The plan's 25 clean visits, `paid_lines` new-patient visits it allowed $61.40 each, and the denied one (PR-288, the
    $210.00 charge put on the member)."""
    book = clean_visits(1, 25, "99214", "223.65", "117.60", cfi=cfi, plan="", dos=DOS)
    paid = [claim(100 + i, svc("99203", "210.00", "61.40", "61.40", "CAS*CO*45*148.60~", dos=DOS), cfi=cfi, plan="", dos=DOS)
            for i in range(paid_lines)]
    denied = claim(300, svc("99203", "210.00", "0.00", None, "CAS*PR*288*210.00~", dos=DOS, mods="25"), cfi=cfi, plan="", dos=DOS)
    got = _run(tmp_path, compact, book + paid + [denied], PAY, "BIGCO HEALTH", "BIG01", today=TODAY)
    return got.pop("_store"), got["DENIED_REFERRAL"]


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_a_medicaid_members_missing_referral_is_worth_the_plans_rate_in_the_list_and_the_drawer(tmp_path, compact):
    from remitwatch import story
    store, f = _item(tmp_path, compact)
    try:
        assert (f["payer_group"], f["state_rule"]) == ("Bigco Health Medicaid", "bill_patient_denial"), (f["payer_group"], f["state_rule"])
        assert json.loads(f["evidence"])["payer_rate_cents"] == 6140
        assert (f["expected_cents"], f["shortfall_cents"]) == (6140, 6140), (f["expected_cents"], f["shortfall_cents"])
        nxt = story.next_step(store.conn, f["finding_id"], today=TODAY)
        assert nxt["expected_cents"] == 6140, (nxt["expected_cents"], nxt["expected_basis"])
        assert "once the referral is on the claim" in nxt["expected_basis"], nxt["expected_basis"]
        assert "retroactive referral" in nxt["action"] and "never billed" in nxt["action"], nxt["action"]
    finally:
        store.close()


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_a_member_of_a_plan_that_is_not_medicaid_is_still_billed_the_share(tmp_path, compact):
    from remitwatch import story
    store, f = _item(tmp_path, compact, cfi="12")
    try:
        # billed, or checked in EMA first where no EMA report shows the patient's side: either way the share on the member
        assert (f["payer_group"], f["state_rule"]) == ("Bigco Health", "cant_check_patient"), (f["payer_group"], f["state_rule"])
        assert f["shortfall_cents"] == 21000, f["shortfall_cents"]
        assert story.next_step(store.conn, f["finding_id"], today=TODAY)["expected_cents"] == 21000
    finally:
        store.close()


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_with_no_amount_of_the_plans_own_on_file_the_charge_stays_and_says_so(tmp_path, compact):
    from remitwatch import story
    store, f = _item(tmp_path, compact, paid_lines=0)
    try:
        assert "payer_rate_cents" not in json.loads(f["evidence"])
        assert f["shortfall_cents"] == 21000, f["shortfall_cents"]
        nxt = story.next_step(store.conn, f["finding_id"], today=TODAY)
        assert nxt["expected_cents"] == 21000 and "no rate of the plan's own" in nxt["expected_basis"], (nxt["expected_cents"],
                                                                                                         nxt["expected_basis"])
    finally:
        store.close()
