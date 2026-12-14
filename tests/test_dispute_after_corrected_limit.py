"""
A denial fixed by a corrected claim, past the payer's corrected-claim limit and inside its dispute window, is disputed.

The judge's reads of 11 Dec 2026: four Humana Medicare Advantage denials (a modifier missing on a visit beside a
procedure, a diagnosis missing on G2211) were a year and more past their date of service. Humana takes a corrected claim
within a year of the service and a claim dispute within 18 months of its answer. Detection dates such an item by the
corrected claim's year and keeps the dispute's last day beside it (findings.legal_deadline, detect._dated: "After that,
a dispute of the payer's answer stays open until ..."). The states read that day as the corrected claim's own limit,
so the item stayed a corrected claim ("The safe date passed ..., but Humana's own limit is ...: send it now ... resubmit
as a corrected claim, frequency 7"), which Humana would deny as late. Now, past the corrected claim's limit, the item is
open only under the payer's dispute window (states: open_late, its late window the dispute), its route is the dispute,
its step says to dispute the denial with the fix, and its Work row says "Dispute by".

A real corrected claim stays one: the same denial inside its year, traditional Medicare (an unprocessable claim has no
appeal rights) and Kentucky Medicaid (no appeal of an ordinary denial). Invented data only (tests/test_features claim and
svc, tests/test_remitwatch remit), on the server's store file and the compact image the serverless cycle analyses.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.test_features import claim, clean_visits, svc  # noqa: E402
from tests.test_payer_windows import _run  # noqa: E402

DOS = "20250312"
PAY = "20250402"
# a visit with modifier 57 denied for a missing or wrong modifier (CO-16 N822), beside a procedure the same day that the
# payer paid
VISIT = svc("99215", "305.00", "0.00", None, "CAS*CO*16*305.00~", dos=DOS, mods="57") + "LQ*HE*N822~"
REPAIR = svc("14040", "840.00", "575.00", None, "CAS*CO*45*265.00~", dos=DOS)
CLAIM = claim(300, VISIT + REPAIR, cfi="16", plan="", dos=DOS)
BOOK = clean_visits(1, 25, "99215", "312.40", "131.45", cfi="16", plan="", dos=DOS)
INSIDE = "2026-02-20"           # inside Humana's corrected-claim year (Mar 12, 2026)
PAST = "2026-05-20"             # past it, inside the 18-month dispute (Oct 2, 2026)
CLOSED = "2026-10-20"           # past every window


def _item(tmp_path, compact: bool, today: str) -> tuple:
    got = _run(tmp_path, compact, BOOK + [CLAIM], PAY, "HUMANA", "61101", today=today)
    store = got.pop("_store")
    return store, got["DENIED_MISSING_MODIFIER"]


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_past_the_corrected_claim_limit_the_denial_is_disputed(tmp_path, compact):
    from remitwatch import story
    store, f = _item(tmp_path, compact, PAST)
    try:
        assert f["payer_group"] == "Humana Medicare Advantage" and f["actionable"] == "correct_and_resubmit"
        assert (f["appeal_deadline"], f["legal_deadline"]) == ("2026-03-12", "2026-10-02"), (f["appeal_deadline"], f["legal_deadline"])
        # the run stores the dispute as the window the item is open under: the Work row's Due column says "Dispute by Oct 2"
        assert (f["work_state"], f["state_rule"], f["late_until"], f["late_kind"]) == ("work_now", "open_late", "2026-10-02", "appeal"), \
            (f["work_state"], f["state_rule"], f["late_until"], f["late_kind"], f["state_basis"])
        assert f["closes_on"] == "2026-10-02"
        assert "Mar 12, 2026" in f["state_basis"] and "dispute window" in f["state_basis"], f["state_basis"]
        nxt = story.next_step(store.conn, f["finding_id"], today=PAST)
        assert nxt["route"] == "appeal", nxt["route"]
        words = nxt["action"]
        assert "Dispute the denial with Humana Medicare Advantage" in words, words
        assert "frequency 7" not in words and "send it now" not in words, words
        assert "Mar 12, 2026" in words and "Oct 2, 2026" in words, words
        # the dispute asks for the fix a corrected claim would have made: modifier 57 for the decision to operate, else 25
        assert "57" in words and "25" in words, words
        assert nxt["deadline"] == "2026-10-02", (nxt["deadline"], nxt["basis"])
    finally:
        store.close()


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_inside_the_corrected_claim_limit_it_stays_a_corrected_claim(tmp_path, compact):
    from remitwatch import story
    store, f = _item(tmp_path, compact, INSIDE)
    try:
        assert (f["work_state"], f["state_rule"], f["late_until"], f["late_kind"]) == ("work_now", "open", None, None)
        nxt = story.next_step(store.conn, f["finding_id"], today=INSIDE)
        assert nxt["route"] == "corrected" and "frequency 7" in nxt["action"], (nxt["route"], nxt["action"])
        assert nxt["deadline"] == "2026-03-12"
        # its window names the corrected claim's own day, never the dispute's as if a corrected claim could go until then
        assert "own limit" not in nxt["action"], nxt["action"]
    finally:
        store.close()


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_past_every_window_it_expires_on_the_disputes_last_day(tmp_path, compact):
    store, f = _item(tmp_path, compact, CLOSED)
    try:
        assert f["work_state"] == "expired" and f["closes_on"] == "2026-10-02", (f["work_state"], f["closes_on"], f["state_basis"])
    finally:
        store.close()


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_a_g2211_missing_its_diagnosis_is_disputed_with_the_same_fix(tmp_path, compact):
    """G2211 denied CO-16 MA63 (its first diagnosis missing) beside a visit the payer paid, at a payer that pays G2211:
    past the corrected claim's year the dispute asks the payer to reprocess it with the diagnosis listed first."""
    from remitwatch import story
    other = "20250303"
    book = [claim(1 + i, svc("99204", "250.00", "141.10", "141.10", "CAS*CO*45*108.90~", dos=other)
                  + svc("G2211", "18.00", "14.40", "14.40", "CAS*CO*45*3.60~", dos=other), cfi="16", plan="", dos=other) for i in range(25)]
    denied = (svc("99204", "250.00", "112.88", "141.10", "CAS*CO*45*108.90~CAS*PR*2*28.22~", dos=DOS)
              + svc("G2211", "18.00", "0.00", None, "CAS*CO*16*18.00~", dos=DOS) + "LQ*HE*MA63~")
    got = _run(tmp_path, compact, book + [claim(300, denied, cfi="16", plan="", dos=DOS)], PAY, "HUMANA", "61101", today=PAST)
    store = got.pop("_store")
    try:
        f = got["DENIED_MISSING_INFO"]
        assert f["procedure_code"] == "G2211" and (f["state_rule"], f["late_kind"]) == ("open_late", "appeal"), (f["state_rule"], f["late_kind"])
        nxt = story.next_step(store.conn, f["finding_id"], today=PAST)
        assert nxt["route"] == "appeal" and "Dispute the denial with Humana Medicare Advantage" in nxt["action"], nxt["action"]
        assert "diagnosis first on G2211" in nxt["action"] and "frequency 7" not in nxt["action"], nxt["action"]
    finally:
        store.close()


def test_the_dispute_after_the_corrected_claim_is_read_only_where_detection_kept_it():
    """The payer's dispute window kept beside a corrected claim's limit (detect._dated) is the dispute's, never the
    corrected claim's own last day; traditional Medicare (MA130 has no appeal rights), a payer that takes no appeal of an
    ordinary denial (Kentucky Medicaid), an appeal item and a later day that is not the dispute's keep theirs."""
    from remitwatch import states
    f = {"finding_id": "F1", "signal": "DENIED_MISSING_MODIFIER", "category": "denial", "actionable": "correct_and_resubmit",
         "payer_group": "Humana Medicare Advantage", "payer_kind": "medicare_advantage", "payment_date": "2025-04-02",
         "service_date": "2025-03-12", "carc": "16", "rarc": "N822", "appeal_deadline": "2026-03-12", "legal_deadline": "2026-10-02"}
    assert states.dispute_after_correction(f) == "2026-10-02"
    wins = states.windows(f)
    assert not any(w["own"] and w["date"] == "2026-10-02" for w in wins), wins
    assert any(w["process"] == "appeal" and w["date"] == "2026-10-02" for w in wins), wins
    assert states.dispute_after_correction(dict(f, actionable="appeal")) is None
    assert states.dispute_after_correction(dict(f, legal_deadline="2026-09-30")) is None
    assert states.dispute_after_correction(dict(f, legal_deadline=None)) is None
    med = dict(f, payer_group="Medicare KY (CGS J15)", payer_kind="medicare", rarc="MA130", legal_deadline="2026-03-16")
    assert states.dispute_after_correction(med) is None
    ky = dict(f, payer_group="Medicaid KY", payer_kind="medicaid", legal_deadline="2026-10-02")
    assert states.dispute_after_correction(ky) is None


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_a_dispute_a_person_started_is_dated_by_the_dispute_window(tmp_path, compact):
    """A person pressed Started on it past the corrected claim's limit: its rule is the person's, its step is still the
    dispute, and the date it shows is the dispute's last day, never the corrected claim's limit that passed."""
    from remitwatch import actions, story
    store, f = _item(tmp_path, compact, PAST)
    try:
        assert actions.apply_status(store.conn, f["finding_id"], "in_progress", actor="Biller One", at=PAST + "T15:00:00+00:00")
        store.conn.commit()
        out = story.explain(store.conn, f["finding_id"], today=PAST)
        n = out["next_step"]
        assert out["state"]["rule"] == "person_started", out["state"]["rule"]
        assert n["route"] == "appeal" and "Dispute the denial with Humana Medicare Advantage" in n["action"], (n["route"], n["action"])
        assert n["deadline"] == "2026-10-02", (n["deadline"], n["basis"])
    finally:
        store.close()


# UnitedHealthcare: a corrected claim within the participation agreement's filing limit, which is not on file (the date on
# file is the guide's own example, 90 days from the service); a reconsideration within 12 months of the remittance
UHC_PAST = "2025-08-01"         # past the 90 days (Jun 10, 2025), inside the 12 months (Apr 2, 2026)


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_a_corrected_claim_limit_that_stands_in_for_the_agreements_is_checked_before_the_dispute(tmp_path, compact):
    """The review of 11 Dec 2026 (L2): past a corrected-claim limit the rules do not confirm (the agreement's own number
    is not on file), the step never says a corrected claim sent now would be denied as late. It asks to check the
    agreement's limit first: still open, the corrected claim goes with the fix; passed, the dispute goes."""
    from remitwatch import story
    book = clean_visits(1, 25, "99215", "312.40", "131.45", cfi="CI", dos=DOS)
    got = _run(tmp_path, compact, book + [claim(300, VISIT + REPAIR, cfi="CI", dos=DOS)], PAY, "UNITEDHEALTHCARE", "87726", today=UHC_PAST)
    store = got.pop("_store")
    try:
        f = got["DENIED_MISSING_MODIFIER"]
        assert (f["payer_group"], f["state_rule"], f["late_kind"]) == ("UnitedHealthcare", "open_late", "appeal"), \
            (f["payer_group"], f["state_rule"], f["late_kind"], f["state_basis"])
        nxt = story.next_step(store.conn, f["finding_id"], today=UHC_PAST)
        words = " ".join([nxt["action"]] + list(nxt["steps"]))
        assert nxt["route"] == "appeal" and "Dispute the denial with UnitedHealthcare" in nxt["action"], (nxt["route"], nxt["action"])
        assert "would be denied as late" not in words, words
        assert "not the participation agreement's own" in nxt["action"], nxt["action"]
        assert nxt["steps"][0].startswith("First check the corrected-claim limit in UnitedHealthcare's participation agreement"), nxt["steps"]
        assert "frequency 7" in nxt["steps"][0], nxt["steps"][0]
    finally:
        store.close()
