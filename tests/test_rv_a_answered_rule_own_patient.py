"""
Catch-up review A-4: the one answered rule reads who a claim's patient is from the claim's own evidence.

The rule (detect._answered_rule) finds a never-answered claim's services answered on another bill, or in EMA's postings,
for the claim's patient. It took the patient's names from detect._patient_keys with the member ids' names: a member id
remitted under one name only gave that name to every claim of the member id. A subscriber's id covers the family, so a
dependent never remitted took the subscriber's name, and the subscriber's paid visit of that day answered the
dependent's claim. Since x12_837.READ_VERSION 2 the claim's 837 names its own patient (the patient loop), as _who reads
it for every other rule that tells people apart (fx-exports r1-5, r2-3: a member id's one remitted name never joins and
never chooses). The rule now reads _who's own evidence, and a member id's one remitted name only when nothing of the
claim's own names its patient (an 837 read before version 2), as the before-send bridge does.

Every name, birth date, member id, claim id, amount and date here is invented (tests/test_837_sends, tests/test_fx_837,
tests/test_ema_wiring). Each test runs on the server's store file and on the compact in-memory store the serverless cycle
builds.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import Detector  # noqa: E402
from tests.test_837_sends import KINDS, send  # noqa: E402
from tests.test_fx_837 import clm837  # noqa: E402
from tests.test_fx_exports import _ema_store, _read_before_v2, ema_env  # noqa: E402,F401

BC = ("BLUE CROSS TEST", "BCT01")


def _bc_volume(s) -> None:
    """Blue Cross's remittances that reach May 1 (its usual 99214 at $110)."""
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import remit as raw_remit
    for n in range(25):
        raw_remit(s, trace=f"BC{n:05d}", paid_on="2026-05-01", payer="BLUE CROSS TEST",
                  claims=[{"pcn": F.claim_id(200 + n), "status": "1", "member": f"MB{n:08d}", "last": "VOLUME", "first": f"B{n}",
                           "lines": [("2026-04-20", "99214", 200, 110, [("CO", "45", 90)])]}])


def _family(s, tmp_path, parent_paid: bool) -> None:
    """A parent and a child, both on the parent's Blue Cross plan (member MKIDS0001), were seen on March 2 for a 99213 at
    $175. When parent_paid, the parent's bill CB0000K01 was paid March 25 and its 835 names the parent. The child's bill
    CB0000K02 went to Blue Cross March 3; its 837 names the child in the patient loop (FAMILY CHILDB, born January 1, 2010)
    under the parent's member id. No payer ever answered the child's claim."""
    from tests.test_ema_wiring import denial_world, remit as raw_remit
    denial_world(s, s.__dict__["_lg"], tmp_path, [])
    _bc_volume(s)
    if parent_paid:
        raw_remit(s, trace="PARENT0001", paid_on="2026-03-25", payer="BLUE CROSS TEST",
                  claims=[{"pcn": "CB0000K01C017", "status": "1", "member": "MKIDS0001", "last": "FAMILY", "first": "PARENTA",
                           "lines": [("2026-03-02", "99213", 175, 80, [("CO", "45", 95)])]}])
    send(s, tmp_path, [clm837("CB0000K02C017", [("99213", "175.00", "20260302")], payer=BC, member="MKIDS0001",
                              subscriber=("FAMILY", "PARENTA", "19700101"), patient=("FAMILY", "CHILDB", "20100101"))], "20260303")


def _listed(s) -> list[str]:
    return [r["patient_control_number"] for r in s.query("SELECT patient_control_number FROM findings WHERE signal='NO_ANSWER' "
                                                          "AND COALESCE(stale,0)=0")]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("parent_paid", [True, False])
def test_a_childs_never_answered_claim_is_not_answered_by_the_parents_paid_visit_under_one_member_id(tmp_path, kind, ema_env,
                                                                                                   parent_paid):
    """(The reviewer's test.) EMA's reports are in the store, so the one answered rule runs on the child's claim. The rule
    read the member id's one remitted name, the parent's (the child was never remitted), as the child's, and the parent's
    paid 99213 of that day, by the same payer, answered the child's claim: it left every list (837_answered_in_ema). The
    child's 837 names the child: the parent's payment answers nothing of it. Control (parent_paid False): the child's
    claim is listed."""
    s, lg = _ema_store(tmp_path, kind)
    s.__dict__["_lg"] = lg
    _family(s, tmp_path, parent_paid)
    det = Detector(s, run_id="r1", today="2026-05-03")
    det.run()
    assert det.ema_errors == [], det.ema_errors
    lg.close()
    got = _listed(s)
    print("listed:", got, "| counts:", {k: v for k, v in det.ema_counts.items() if k.startswith("837")})
    assert "CB0000K02C017" in got, f"the child's never-answered claim was taken as answered by the parent's paid visit: {got}"
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_control_with_nothing_of_its_own_naming_the_patient_a_member_ids_one_remitted_name_still_finds_the_answer(tmp_path, kind,
                                                                                                                ema_env):
    """Control: the same world, but the child's 837 was read before the reader kept the patient (read_version 0) and nothing
    else names the claim's patient. The member id is then the only lead, as before: the parent's paid visit of that day
    answers the claim (undecidable until the hosts read the 837 again; their reread names the child)."""
    s, lg = _ema_store(tmp_path, kind)
    s.__dict__["_lg"] = lg
    _family(s, tmp_path, True)
    _read_before_v2(s, "CB0000K02C017")
    det = Detector(s, run_id="r1", today="2026-05-03")
    det.run()
    lg.close()
    assert "CB0000K02C017" not in _listed(s), _listed(s)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_control_the_patients_own_visit_paid_on_another_bill_answers_the_claim(tmp_path, kind, ema_env):
    """Control: the bill made again. The child's own 99213 of March 2 was paid March 25 on another bill (CB0000K03, its 835
    names the child, FAMILY CHILDB); the claim on bill CB0000K02 (its 837 names the child) was never answered. The visit is
    paid: the rule finds the child's answer on the other bill by the child's own name, and the claim is not listed."""
    from tests.test_ema_wiring import denial_world, remit as raw_remit
    s, lg = _ema_store(tmp_path, kind)
    denial_world(s, lg, tmp_path, [])
    _bc_volume(s)
    raw_remit(s, trace="CHILD00001", paid_on="2026-03-25", payer="BLUE CROSS TEST",
              claims=[{"pcn": "CB0000K03C017", "status": "1", "member": "MKIDS0001", "last": "FAMILY", "first": "CHILDB",
                       "lines": [("2026-03-02", "99213", 175, 80, [("CO", "45", 95)])]}])
    send(s, tmp_path, [clm837("CB0000K02C017", [("99213", "175.00", "20260302")], payer=BC, member="MKIDS0001",
                              subscriber=("FAMILY", "PARENTA", "19700101"), patient=("FAMILY", "CHILDB", "20100101"))], "20260303")
    det = Detector(s, run_id="r1", today="2026-05-03")
    det.run()
    lg.close()
    assert "CB0000K02C017" not in _listed(s), _listed(s)
    s.close()
