"""
Catch-up review A-1: the content bridge never takes another patient's EMA claim as a claim's own.

ema_checks.claim_answers finds a claim's EMA claim by its content (the same day, code and charge on every line, the same
payer) when neither its claim id nor its bill ties it to one. With several such EMA claims it chooses the one whose
patient is the claim's (its keyed name and birth date). With one, it took that one whatever patient it names. Since the
837 reader keeps the claim's own patient (x12_837.READ_VERSION 2), the claim names its patient, and an EMA claim that
names someone else is not its own: another patient's payment must not answer it, and another patient's never-answered
EMA claim must not be hidden behind it. Such a claim is handled as one whose EMA claim was not found: listed when due,
else counted with its dollars (never a silent drop).

Every name, birth date, claim id, EMA claim number, amount and date here is invented (tests/ema_fixtures.py,
tests/test_837_sends, tests/test_fx_837, tests/test_ema_wiring). Each test runs on the server's store file and on the
compact in-memory store the serverless cycle builds.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import Detector  # noqa: E402
from tests.test_837_sends import KINDS, send  # noqa: E402
from tests.test_fx_837 import clm837  # noqa: E402
from tests.test_fx_exports import _ema_store, _read_before_v2, ema_env  # noqa: E402,F401

D = dt.date
BC = ("BLUE CROSS TEST", "BCT01")


def _bc_volume(s) -> None:
    """Blue Cross's remittances that reach May 1 (its usual 99214 at $110)."""
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import remit as raw_remit
    for n in range(25):
        raw_remit(s, trace=f"BC{n:05d}", paid_on="2026-05-01", payer="BLUE CROSS TEST",
                  claims=[{"pcn": F.claim_id(200 + n), "status": "1", "member": f"MB{n:08d}", "last": "VOLUME", "first": f"B{n}",
                           "lines": [("2026-04-20", "99214", 200, 110, [("CO", "45", 90)])]}])


def _send_91(s, tmp_path) -> None:
    """Claim 91 (only the 837s know it): a 99214 at $200 for a March 2 visit, sent to Blue Cross March 20; its 837 names its
    patient, SAMPLE BRAVO, born July 14, 1961 (tests/ema_fixtures.PATIENTS[1])."""
    from tests import ema_fixtures as F
    send(s, tmp_path, [clm837(F.claim_id(91), [("99214", "200.00", "20260302")], payer=BC, member="MEMBER000091",
                              subscriber=("SAMPLE", "BRAVO", "19610714"))], "20260320")


def _listed(s) -> list[dict]:
    return [dict(r) for r in s.query("SELECT patient_control_number, ema_link, source FROM findings WHERE signal='NO_ANSWER' "
                                     "AND COALESCE(stale,0)=0")]


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_is_never_answered_by_the_only_ema_claim_of_its_content_when_that_claim_is_another_patients(tmp_path, kind, ema_env):
    """(The reviewer's test.) No payer ever answered claim 91 and EMA holds no claim of it. EMA holds ONE claim of the same
    day, code, charge and payer: another patient's (EMA claim 92, Example, Charlie Jr, born November 30, 1975), paid April 10.
    The content bridge took the only EMA claim of the content whatever patient it names, so claim 91 read as answered by
    the other patient's payment and left every list and count. Expected: claim 91 stays listed (or, at worst, counted
    unseen)."""
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import charge, denial_world, pay
    s, lg = _ema_store(tmp_path, kind)
    rows = [charge(F.link_no(92), cpt="99214", amount=200, patient=2, posted=D(2026, 3, 3)),
            pay(F.link_no(92), "PAPER-92", 110, cpt="99214", patient=2, posted=D(2026, 4, 10))]
    denial_world(s, lg, tmp_path, rows)
    _bc_volume(s)
    _send_91(s, tmp_path)
    det = Detector(s, run_id="r1", today="2026-05-03")
    det.run()
    assert det.ema_errors == [], det.ema_errors
    lg.close()
    got = _listed(s)
    unseen = json.loads((s.conn.execute("SELECT value FROM meta WHERE key='ema:unanswered_unseen'").fetchone() or ["{}"])[0] or "{}")
    counted = [c[0] for c in unseen.get("claims") or []]
    print("listed:", got, "| unseen:", counted, "| counts:", {k: v for k, v in det.ema_counts.items() if "837" in k})
    own = [g for g in got if g["patient_control_number"] == F.claim_id(91)]
    assert own or F.claim_id(91) in counted, (
        "claim 91 (never answered, its patient named by its 837) was taken as answered by another patient's EMA claim: "
        f"listed {got}, unseen {counted}")
    assert not own or own[0]["ema_link"] != F.link_no(92), own
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_control_the_only_ema_claim_of_the_content_answers_the_claim_when_it_names_the_same_patient(tmp_path, kind, ema_env):
    """Control: EMA's only claim of the content names the claim's own patient (Sample, Bravo Q, born July 14, 1961) and was
    paid April 10, after the send: the claim is answered and not listed."""
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import charge, denial_world, pay
    s, lg = _ema_store(tmp_path, kind)
    rows = [charge(F.link_no(92), cpt="99214", amount=200, patient=1, posted=D(2026, 3, 3)),
            pay(F.link_no(92), "PAPER-92", 110, cpt="99214", patient=1, posted=D(2026, 4, 10))]
    denial_world(s, lg, tmp_path, rows)
    _bc_volume(s)
    _send_91(s, tmp_path)
    det = Detector(s, run_id="r1", today="2026-05-03")
    det.run()
    lg.close()
    assert F.claim_id(91) not in [g["patient_control_number"] for g in _listed(s)]
    assert det.ema_counts.get("837_answered_in_ema") == 1, dict(det.ema_counts)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_control_the_only_ema_claim_of_the_content_answers_a_claim_whose_837_names_no_patient(tmp_path, kind, ema_env):
    """Control: the same world as the first test, but claim 91's 837 was read before the reader kept the patient
    (read_version 0: no patient key, nothing else names the patient). Nothing tells the two patients apart, so the only EMA
    claim of the content is taken as before: the claim reads as answered."""
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import charge, denial_world, pay
    s, lg = _ema_store(tmp_path, kind)
    rows = [charge(F.link_no(92), cpt="99214", amount=200, patient=2, posted=D(2026, 3, 3)),
            pay(F.link_no(92), "PAPER-92", 110, cpt="99214", patient=2, posted=D(2026, 4, 10))]
    denial_world(s, lg, tmp_path, rows)
    _bc_volume(s)
    _send_91(s, tmp_path)
    _read_before_v2(s, F.claim_id(91))
    det = Detector(s, run_id="r1", today="2026-05-03")
    det.run()
    lg.close()
    assert F.claim_id(91) not in [g["patient_control_number"] for g in _listed(s)]
    assert det.ema_counts.get("837_answered_in_ema") == 1, dict(det.ema_counts)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_another_patients_never_answered_ema_claim_is_not_hidden_by_a_claim_the_content_bridge_gave_it_to(tmp_path, kind, ema_env):
    """(The reviewer's test, the other way.) Claim 91 went to Blue Cross March 20 and was never answered; EMA holds no claim
    of it. EMA holds ONE claim of the same day, code, charge and payer: another patient's (EMA claim 92), charged March 3,
    nothing ever posted on it, no remittance or 837 on file for it (Production's never-answered check, G8, is the only rule
    that can list it). The bridge gave EMA claim 92 to claim 91, the 837 pass listed claim 91 with EMA claim 92 as its own
    and marked 92 as listed, and G8 left 92 alone: the other patient's unanswered claim was on no list. Expected: two
    items, claim 91's and EMA claim 92's."""
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import charge, denial_world, pay
    s, lg = _ema_store(tmp_path, kind)
    rows = [charge(F.link_no(92), cpt="99214", amount=200, patient=2, posted=D(2026, 3, 3)),
            charge(F.link_no(93), cpt="99213", amount=150, patient=3, svc=D(2026, 3, 10), posted=D(2026, 3, 11)),
            pay(F.link_no(93), "PAPER-93", 80, cpt="99213", patient=3, svc=D(2026, 3, 10), posted=D(2026, 4, 20))]
    denial_world(s, lg, tmp_path, rows)
    _bc_volume(s)
    _send_91(s, tmp_path)
    det = Detector(s, run_id="r1", today="2026-05-03")
    det.run()
    assert det.ema_errors == [], det.ema_errors
    lg.close()
    got = _listed(s)
    print("listed:", got)
    own = [g for g in got if g["patient_control_number"] == F.claim_id(91)]
    other = [g for g in got if g["patient_control_number"] != F.claim_id(91) and g["ema_link"] == F.link_no(92)]
    assert own and own[0]["ema_link"] != F.link_no(92), got
    assert other, f"EMA claim 92 (another patient's, never answered) is on no list: {got}"
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_control_production_lists_the_other_patients_never_answered_claim_when_no_837_takes_it(tmp_path, kind, ema_env):
    """Control: without claim 91's 837, Production's check lists EMA claim 92 as never answered."""
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import charge, denial_world, pay
    s, lg = _ema_store(tmp_path, kind)
    rows = [charge(F.link_no(92), cpt="99214", amount=200, patient=2, posted=D(2026, 3, 3)),
            charge(F.link_no(93), cpt="99213", amount=150, patient=3, svc=D(2026, 3, 10), posted=D(2026, 3, 11)),
            pay(F.link_no(93), "PAPER-93", 80, cpt="99213", patient=3, svc=D(2026, 3, 10), posted=D(2026, 4, 20))]
    denial_world(s, lg, tmp_path, rows)
    _bc_volume(s)
    det = Detector(s, run_id="r1", today="2026-05-03")
    det.run()
    lg.close()
    assert [g for g in _listed(s) if g["ema_link"] == F.link_no(92)], _listed(s)
    s.close()


def test_the_bridge_takes_a_lone_candidate_only_when_its_patient_is_not_named_otherwise():
    """The rule itself, on ema_checks.claim_answers' content bridge (one EMA claim of the content): the claim's keyed person
    (name and birth date) agrees, or nothing on one side names a patient: taken. The two sides name different people (by
    person where both give one, else by name, as among several): not taken, and the EMA claim is kept as context."""
    from remitwatch import ema_checks as ec
    assert ec._lone_named_otherwise({"persons": [1], "names": [10]}, ({1}, {10})) is False
    assert ec._lone_named_otherwise({"persons": [1], "names": [10]}, ({2}, {10})) is True      # same name, another birth date
    assert ec._lone_named_otherwise({"persons": [1], "names": [10]}, ({2}, {11})) is True
    assert ec._lone_named_otherwise({"persons": [], "names": [10]}, ({2}, {11})) is True       # names compared when no person
    assert ec._lone_named_otherwise({"persons": [], "names": [10]}, ({2}, {10})) is False
    assert ec._lone_named_otherwise({"persons": [], "names": []}, ({2}, {11})) is False        # the claim names no one
    assert ec._lone_named_otherwise({"persons": [1], "names": [10]}, (set(), set())) is False   # EMA names no one
