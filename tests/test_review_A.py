"""
Review A (never-answered claims and answers), invented data only. Each test states the failure it shows.
Builders: tests/test_837_sends, tests/test_fx_837, tests/test_fx_exports, tests/test_ema_wiring, tests/ema_fixtures.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import Detector  # noqa: E402
from tests.test_837_sends import ANTHEM, KINDS, V, _chased, _remits, _store, _visits, answer, send  # noqa: E402
from tests.test_fx_837 import clm837  # noqa: E402
from tests.test_fx_exports import _ema_store, ema_env  # noqa: E402,F401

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


# ============================================================ the content bridge and the only EMA claim of the content
@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_is_never_answered_by_the_only_ema_claim_of_its_content_when_that_claim_is_another_patients(tmp_path, kind, ema_env):
    """Only the 837s know claim F.claim_id(91): a 99214 at $200 for a March 2 visit, sent to Blue Cross March 20, and its 837
    names its patient (SAMPLE BRAVO, born 1961-07-14). No payer ever answered it and EMA holds no claim of it. EMA holds ONE
    claim of the same day, code, charge and payer: another patient's (claim 92, 'Example, Charlie Jr'), paid April 10.
    The content bridge (ema_checks.claim_answers) takes the only EMA claim of the content whatever patient it names (it
    reads the patient only to choose among several), so claim 91 reads as answered by the other patient's payment and
    leaves every list and count: owed money falls off. Expected: claim 91 stays listed (or, at worst, counted unseen)."""
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import charge, denial_world, pay
    s, lg = _ema_store(tmp_path, kind)
    rows = [charge(F.link_no(92), cpt="99214", amount=200, patient=2, posted=D(2026, 3, 3)),
            pay(F.link_no(92), "PAPER-92", 110, cpt="99214", patient=2, posted=D(2026, 4, 10))]
    denial_world(s, lg, tmp_path, rows)
    _bc_volume(s)
    send(s, tmp_path, [clm837(F.claim_id(91), [("99214", "200.00", "20260302")], payer=BC, member="MEMBER000091",
                              subscriber=("SAMPLE", "BRAVO", "19610714"))], "20260320")
    det = Detector(s, run_id="r1", today="2026-05-03")
    det.run()
    assert det.ema_errors == [], det.ema_errors
    lg.close()
    got = [dict(r) for r in s.query("SELECT patient_control_number, ema_link, source FROM findings WHERE signal='NO_ANSWER' "
                                    "AND COALESCE(stale,0)=0")]
    unseen = json.loads((s.conn.execute("SELECT value FROM meta WHERE key='ema:unanswered_unseen'").fetchone() or ["{}"])[0] or "{}")
    counted = [c[0] for c in unseen.get("claims") or []]
    wiring = json.loads((s.conn.execute("SELECT value FROM meta WHERE key='ema:wiring'").fetchone() or ["{}"])[0] or "{}")
    print("listed:", got, "| unseen:", counted, "| counts:", {k: v for k, v in (wiring.get("counts") or wiring).items()
                                                               if "837" in str(k)} if isinstance(wiring, dict) else wiring)
    own = [g for g in got if g["patient_control_number"] == F.claim_id(91)]
    assert own or F.claim_id(91) in counted, (
        "claim 91 (never answered, its patient named by its 837) was taken as answered by another patient's EMA claim: "
        f"listed {got}, unseen {counted}")
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_control_the_only_ema_claim_of_the_content_answers_the_claim_when_it_names_the_same_patient(tmp_path, kind, ema_env):
    """Control for the test above: EMA's only claim of the content names the claim's own patient (Sample, Bravo Q, born
    July 14, 1961) and was paid April 10, after the send: the claim is answered and not listed."""
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import charge, denial_world, pay
    s, lg = _ema_store(tmp_path, kind)
    rows = [charge(F.link_no(92), cpt="99214", amount=200, patient=1, posted=D(2026, 3, 3)),
            pay(F.link_no(92), "PAPER-92", 110, cpt="99214", patient=1, posted=D(2026, 4, 10))]
    denial_world(s, lg, tmp_path, rows)
    _bc_volume(s)
    send(s, tmp_path, [clm837(F.claim_id(91), [("99214", "200.00", "20260302")], payer=BC, member="MEMBER000091",
                              subscriber=("SAMPLE", "BRAVO", "19610714"))], "20260320")
    det = Detector(s, run_id="r1", today="2026-05-03")
    det.run()
    lg.close()
    got = [r["patient_control_number"] for r in s.query("SELECT patient_control_number FROM findings WHERE signal='NO_ANSWER' "
                                                         "AND COALESCE(stale,0)=0")]
    assert F.claim_id(91) not in got, got
    s.close()


# ============================================================ a void of an older submission sent after the newer one
@pytest.mark.parametrize("kind", KINDS)
def test_a_live_submission_is_chased_when_the_older_submission_it_replaced_is_voided_days_later(tmp_path, kind):
    """Bill CB0000V71: C017 went to Anthem September 15; the practice sent the bill again as C018 (an original, frequency 1)
    September 20 and voided C017 (frequency 8, CLM01 C017: the submission it withdraws) September 22. No payer answered
    either; the remittances reach November 10. C018 is live and was never answered: it must be chased. _load_837 keeps one
    void day per bill (bills[b][2]) and _run_837 drops the whole bill when that day is after the bill's newest live send
    (`bi[2] > bi[1]`), whichever submission the void withdrew: C018 is on no list and in no count."""
    s = _store(tmp_path, kind)
    send(s, tmp_path, [clm837("CB0000V71C017", V)], "20260915")
    send(s, tmp_path, [clm837("CB0000V71C018", V)], "20260920")
    send(s, tmp_path, [clm837("CB0000V71C017", V, freq="8")], "20260922")
    _remits(s, tmp_path, _visits(), "20261110")
    found = _chased(s, "t1")
    print("listed:", sorted(found))
    assert "CB0000V71C018" in found, f"listed {sorted(found)}: C018 was sent, never voided and never answered"
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_control_a_void_of_the_newest_submission_ends_the_bill(tmp_path, kind):
    """Control: the practice voided C018 itself (CLM01 C018, September 22): nothing on the bill is chased."""
    s = _store(tmp_path, kind)
    send(s, tmp_path, [clm837("CB0000V72C017", V)], "20260915")
    send(s, tmp_path, [clm837("CB0000V72C018", V)], "20260920")
    send(s, tmp_path, [clm837("CB0000V72C018", V, freq="8")], "20260922")
    _remits(s, tmp_path, _visits(), "20261110")
    found = _chased(s, "t1")
    assert not [p for p in found if p.startswith("CB0000V72")], sorted(found)
    s.close()


# ============================================================ the exports' answered carrier whose answer only EMA holds
@pytest.mark.parametrize("kind", KINDS)
def test_an_older_exports_bill_does_not_give_way_to_a_newer_bill_whose_denial_no_item_lists(tmp_path, kind):
    """One patient's 99214 of September 14 is on two bills EMA's weekly exports list: CB0000E91 (Submitted September 15)
    and the bill made again, CB0000E92 (Submitted September 25). No remittance on file answers either (the remittances
    reach November 10). EMA's ERA lines export shows Anthem's denial of E92 (CO-16, $0 paid, October 30), whose 835 never
    reached the store; no EMA report (A/R, Production) is in the store. run_ema_open_claims now lets a newer bill a payer
    answered carry the visit (fx-passes, the exports' side of fx-837-r2-6): E91 yields to E92. But E92's denial is worked
    from its remittance, which is not on file, and no rule lists an ERA-lines-only denial: the visit is on no list and in no
    count. Before the release E91 was listed as never answered. Expected: the visit is on some list (E91's chase, or an
    item for E92's denial)."""
    from tests.test_workable import ema
    s = _store(tmp_path, kind)
    for cid, day in (("CB0000E91C017", "2026-09-15"), ("CB0000E92C017", "2026-09-25")):
        ema(s.conn, cid, bill_created=day, patient_id="P0000E91")
        ema(s.conn, cid, family="claim_status", claim_status="Submitted", claim_submission_date=day, patient_id="P0000E91")
    ema(s.conn, "CB0000E92C017", family="era_lines", source_name="ERA & Payment Lines.xlsx", carc="CO-16",
        adjustment_status="DENIED", adjustments_cents=22365, payments_cents=0, transaction_date="2026-10-30", patient_id="P0000E91")
    s.conn.commit()
    _remits(s, tmp_path, _visits(), "20261110")
    Detector(s, run_id="t1").run()
    rows = [dict(r) for r in s.query("SELECT patient_control_number, signal, status FROM findings WHERE COALESCE(stale,0)=0 "
                                     "AND patient_control_number LIKE 'CB0000E9%'")]
    wiring = json.loads((s.conn.execute("SELECT value FROM meta WHERE key='ema:wiring'").fetchone() or ["{}"])[0] or "{}")
    print("items:", rows, "| counts:", {k: v for k, v in (wiring.get("counts") or {}).items() if "export" in k})
    assert rows, "the visit (E91 never answered, E92 denied only in EMA's ERA lines) is on no list"
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_another_patients_never_answered_ema_claim_is_not_hidden_by_a_claim_the_content_bridge_gave_it_to(tmp_path, kind, ema_env):
    """The same bridge, the other way: claim F.claim_id(91) (the 837s alone know it; its 837 names SAMPLE BRAVO born
    1961-07-14) went to Blue Cross March 20 and was never answered; EMA holds no claim of it. EMA holds ONE claim of the same
    day, code, charge and payer: another patient's (claim 92, 'Example, Charlie Jr'), charged March 3, nothing ever posted on
    it, and no remittance or 837 on file for it (Production's never-answered check, G8, is the only rule that can list it).
    The content bridge gives EMA claim 92 to claim 91, the 837 pass lists claim 91 with EMA claim 92 as its own and marks 92
    as listed (_export_links), and G8 leaves 92 alone: the other patient's unanswered claim is on no list. Expected: two
    items, claim 91's and EMA claim 92's."""
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import charge, denial_world, pay
    s, lg = _ema_store(tmp_path, kind)
    rows = [charge(F.link_no(92), cpt="99214", amount=200, patient=2, posted=D(2026, 3, 3)),
            charge(F.link_no(93), cpt="99213", amount=150, patient=3, svc=D(2026, 3, 10), posted=D(2026, 3, 11)),
            pay(F.link_no(93), "PAPER-93", 80, cpt="99213", patient=3, svc=D(2026, 3, 10), posted=D(2026, 4, 20))]
    denial_world(s, lg, tmp_path, rows)
    _bc_volume(s)
    send(s, tmp_path, [clm837(F.claim_id(91), [("99214", "200.00", "20260302")], payer=BC, member="MEMBER000091",
                              subscriber=("SAMPLE", "BRAVO", "19610714"))], "20260320")
    det = Detector(s, run_id="r1", today="2026-05-03")
    det.run()
    assert det.ema_errors == [], det.ema_errors
    lg.close()
    got = [dict(r) for r in s.query("SELECT patient_control_number, ema_link, source FROM findings WHERE signal='NO_ANSWER' "
                                    "AND COALESCE(stale,0)=0")]
    print("listed:", got)
    own = [g for g in got if g["patient_control_number"] == F.claim_id(91)]
    other = [g for g in got if g["patient_control_number"] != F.claim_id(91) and g["ema_link"] == F.link_no(92)]
    assert own, got
    assert other, f"EMA claim 92 (another patient's, never answered) is on no list: {got}"
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_control_production_lists_the_other_patients_never_answered_claim_when_no_837_takes_it(tmp_path, kind, ema_env):
    """Control for the test above: without claim 91's 837, Production's check lists EMA claim 92 as never answered."""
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
    got = [dict(r) for r in s.query("SELECT patient_control_number, ema_link, source FROM findings WHERE signal='NO_ANSWER' "
                                    "AND COALESCE(stale,0)=0")]
    assert [g for g in got if g["ema_link"] == F.link_no(92)], got
    s.close()


# ============================================================ a claim EMA calls Rejected, held on the waiting view
@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_ema_calls_rejected_after_its_send_is_listed_to_be_fixed_not_held_until_its_answer_is_due(tmp_path, kind,
                                                                                                       monkeypatch):
    """Claim F.claim_id(74): a 11102 at $86.66 for a February 10 visit, sent to Blue Cross April 20 (the 837s); Blue Cross's
    first-filing limit is 90 days from the visit (May 11). EMA's Production report of May 1 calls EMA's claim 74 (charged April
    20) Rejected: it never reached the payer. Today is May 3. The 837 pass puts the claim on the waiting view until its
    answer is due (May 20) and, since gapfix G8, the rejected-claims check leaves it to that pass (a note on the waiting row):
    no item tells anyone to fix and resend it until May 20, nine days after the payer's limit. On 4a4ea05 the check listed
    it at once (Fix and resubmit, by May 11). Expected: listed now (REJECTED_PRE_PAYER)."""
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import charge
    from tests.test_gap_one_claim import _run, _world
    rows = [charge(F.link_no(74), cpt="11102", amount=86.66, patient=1, svc=D(2026, 2, 10), posted=D(2026, 4, 20),
                   status="Rejected")]
    s, lg = _world(tmp_path, kind, monkeypatch, rows)
    send(s, tmp_path, [clm837(F.claim_id(74), [("11102", "86.66", "20260210")], payer=BC, member="MEMBER000074")], "20260420")
    _run(s, "m1", today="2026-05-03")
    lg.close()
    got = [dict(r) for r in s.query("SELECT signal, patient_control_number, ema_link, status, appeal_deadline FROM findings "
                                    "WHERE COALESCE(stale,0)=0 AND signal IN ('NO_ANSWER','REJECTED_PRE_PAYER','NOT_SENT')")]
    w = json.loads((s.conn.execute("SELECT value FROM meta WHERE key='feed:waiting_837'").fetchone() or ["{}"])[0])
    row = next((r for r in w.get("claims") or [] if r and r[0] == F.claim_id(74)), None)
    print("listed:", got, "| waiting row:", row)
    assert [g for g in got if g["patient_control_number"] == F.claim_id(74) or g["ema_link"] == F.link_no(74)], (
        f"the rejected claim is on no work list (waiting row {row}); its first-filing limit is May 11")
    s.close()


# ============================================================ an 837 claim and C5's denial of the same claim
@pytest.mark.parametrize("kind", KINDS)
def test_an_837_claim_whose_denial_only_ema_shows_is_listed_once(tmp_path, kind, monkeypatch):
    """Claim F.claim_id(74) (the 837s alone know it): a 11102 at $86.66 for a March 5 visit, sent to Blue Cross March 9.
    EMA's A/R pairs the claim id with EMA claim 74 and calls it Denied with an $86.66 denial amount; no reason is posted in
    Production and no remittance is on file. C5 (ema_checks.ema_denials) lists the denial EMA saw (EMA_DENIED, key (74,
    class)), with heir keys ('EMA_OPEN_CLAIM', claim id). The 837 pass lists the same claim as never answered (a status alone
    never answers it, the A/R's Denied is only context). run_ema_denials drops a NO_ANSWER item a C5 denial answers only
    under the weekly exports' id signal (EMA_OPEN_CLAIM): the 837 pass's item (837_OPEN_CLAIM) stays beside the denial, so
    the claim is worked twice and its dollars counted twice. Expected: one item for the claim."""
    from tests import ema_fixtures as F
    from tests.test_gap_one_claim import _run, _world
    ar = [F.ar_row(claim=F.claim_id(74), link=F.link_no(74), status="Denied", denial=86.66, current=86.66, cpt="11102",
                   svc=D(2026, 3, 5), patient=1, aging=D(2026, 4, 25))]
    from tests.test_ema_wiring import charge
    rows = [charge(F.link_no(74), cpt="11102", amount=86.66, patient=1, svc=D(2026, 3, 5), posted=D(2026, 3, 5), status="Denied")]
    s, lg = _world(tmp_path, kind, monkeypatch, rows, ar=ar)
    send(s, tmp_path, [clm837(F.claim_id(74), [("11102", "86.66", "20260305")], payer=BC, member="MEMBER000074")], "20260309")
    _run(s, "m1", today="2026-05-03")
    lg.close()
    got = [dict(r) for r in s.query("SELECT signal, patient_control_number, ema_link, source, shortfall_cents FROM findings "
                                    "WHERE COALESCE(stale,0)=0 AND status='open' AND (patient_control_number=? OR ema_link=?)",
                                    (F.claim_id(74), F.link_no(74)))]
    print("items of claim 74:", got)
    assert len(got) == 1, f"claim 74 is listed {len(got)} times: {got}"
    s.close()


# ============================================================ an exports' item re-emitted by the cross-pass yield
@pytest.mark.parametrize("kind", KINDS)
def test_an_older_837_bill_folded_into_an_exports_item_stays_folded_when_that_item_yields_another_service(tmp_path, kind):
    """One patient (the 837s name SAMPLE PAT, born 1960-01-01, member WQ0000001) had a 99214 and a 17110 on August 20.
    Run 1: only bill CB0000Q01 is known, an 837 of the 99214 sent August 25 that no payer answered: listed.
    Run 2: two newer bills arrive. CB0000Q02 (EMA's weekly exports list it, Submitted September 5; its 837 is on file too)
    bills the 99214 and the 17110; CB0000Q03 (837 only, September 20) bills the 17110 again. No payer answered any.
    The 837 pass lets Q01 give way to the exports' Q02 for the 99214 (one visit, the newest bill carries it) and names Q01 in
    Q02's 'folded' list, the self-check's route out. Then _exports_yield_to_newer_bills makes Q02 yield its 17110 to Q03 and
    emits Q02's item again with the 99214 alone: _emit replaces the item, and the fold of Q01 (with the hint naming Q01) is
    gone. The vanished self-check finds no route for Q01's departure and keeps it listed beside Q02: the 99214 chased twice.
    Expected: Q01 is no longer listed; Q02 (99214) and Q03 (17110) are."""
    who = dict(member="WQ0000001", subscriber=("SAMPLE", "PAT", "19600101"))
    s = _store(tmp_path, kind)
    send(s, tmp_path, [clm837("CB0000Q01C017", [("99214", "223.65", "20260820")], **who)], "20260825")
    _remits(s, tmp_path, _visits(), "20261010")
    first = _chased(s, "t1")
    assert "CB0000Q01C017" in first, sorted(first)
    from tests.test_workable import ema
    for code, chg in (("99214", 22365), ("17110", 15000)):
        ema(s.conn, "CB0000Q02C017", cpt=code, charges_cents=chg, service_date="2026-08-20", bill_created="2026-09-05",
            patient_id="PQ0000001")
    ema(s.conn, "CB0000Q02C017", family="claim_status", claim_status="Submitted", claim_submission_date="2026-09-05",
        service_date="2026-08-20", patient_id="PQ0000001")
    s.conn.commit()
    send(s, tmp_path, [clm837("CB0000Q02C017", [("99214", "223.65", "20260820"), ("17110", "150.00", "20260820")], **who)],
         "20260905")
    send(s, tmp_path, [clm837("CB0000Q03C017", [("17110", "150.00", "20260820")], **who)], "20260920")
    _remits(s, tmp_path, _visits(start=40), "20261110")
    second = _chased(s, "t2")
    from remitwatch import selfcheck as sc
    van = next((r for r in (sc.meta_get(s.conn, sc.K_LAST) or {}).get("checks") or [] if r["id"] == "vanished"), {})
    print("run 2 listed:", sorted(second), "| vanished:", van.get("status"), van.get("info"))
    assert "CB0000Q02C017" in second and "CB0000Q03C017" in second, sorted(second)
    assert "CB0000Q01C017" not in second, (f"Q01 (its 99214 carried by Q02) is still listed beside Q02: {sorted(second)}; "
                                           f"vanished check {van.get('status')} {van.get('info')}")
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_control_an_older_837_bill_folded_into_an_exports_item_leaves_the_list(tmp_path, kind):
    """Control for the test above, without bill Q03: Q02 is not emitted again, keeps Q01 in its 'folded' list, and Q01
    leaves the list."""
    who = dict(member="WQ0000001", subscriber=("SAMPLE", "PAT", "19600101"))
    s = _store(tmp_path, kind)
    send(s, tmp_path, [clm837("CB0000Q01C017", [("99214", "223.65", "20260820")], **who)], "20260825")
    _remits(s, tmp_path, _visits(), "20261010")
    assert "CB0000Q01C017" in _chased(s, "t1")
    from tests.test_workable import ema
    for code, chg in (("99214", 22365), ("17110", 15000)):
        ema(s.conn, "CB0000Q02C017", cpt=code, charges_cents=chg, service_date="2026-08-20", bill_created="2026-09-05",
            patient_id="PQ0000001")
    ema(s.conn, "CB0000Q02C017", family="claim_status", claim_status="Submitted", claim_submission_date="2026-09-05",
        service_date="2026-08-20", patient_id="PQ0000001")
    s.conn.commit()
    send(s, tmp_path, [clm837("CB0000Q02C017", [("99214", "223.65", "20260820"), ("17110", "150.00", "20260820")], **who)],
         "20260905")
    _remits(s, tmp_path, _visits(start=40), "20261110")
    second = _chased(s, "t2")
    assert "CB0000Q02C017" in second and "CB0000Q01C017" not in second, sorted(second)
    s.close()


# ============================================================ a parent's paid visit answers a child's never-answered claim
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("parent_paid", [True, False])
def test_a_childs_never_answered_claim_is_not_answered_by_the_parents_paid_visit_under_one_member_id(tmp_path, kind, ema_env,
                                                                                                   parent_paid):
    """A parent and a child, both on the parent's Blue Cross plan (member MKIDS0001), were seen on March 2 for a 99213 at $175.
    The parent's bill CB0000K01 was paid March 25 (its 835 names the parent). The child's bill CB0000K02 went to Blue Cross
    March 3; its 837 names the child in the patient loop (FAMILY CHILDB, born 2010-01-01) under the parent's member id. No
    payer ever answered the child's claim. EMA's reports are in the store (the answered rule runs). The one answered rule
    (_answered_rule) reads the patient's names with _patient_keys' default member_names=True: the member id's one remitted
    name, the parent's (the child was never remitted), becomes the child's name, and _answered_by_name takes the parent's
    paid 99213 of that day, by the same payer, as the child's answer: the child's claim leaves every list
    (837_answered_in_ema). Control (parent_paid False): the child's claim is listed."""
    from tests.test_ema_wiring import denial_world, remit as raw_remit
    s, lg = _ema_store(tmp_path, kind)
    denial_world(s, lg, tmp_path, [])
    _bc_volume(s)
    if parent_paid:
        raw_remit(s, trace="PARENT0001", paid_on="2026-03-25", payer="BLUE CROSS TEST",
                  claims=[{"pcn": "CB0000K01C017", "status": "1", "member": "MKIDS0001", "last": "FAMILY", "first": "PARENTA",
                           "lines": [("2026-03-02", "99213", 175, 80, [("CO", "45", 95)])]}])
    send(s, tmp_path, [clm837("CB0000K02C017", [("99213", "175.00", "20260302")], payer=BC, member="MKIDS0001",
                              subscriber=("FAMILY", "PARENTA", "19700101"), patient=("FAMILY", "CHILDB", "20100101"))], "20260303")
    det = Detector(s, run_id="r1", today="2026-05-03")
    det.run()
    lg.close()
    got = [r["patient_control_number"] for r in s.query("SELECT patient_control_number FROM findings WHERE signal='NO_ANSWER' "
                                                         "AND COALESCE(stale,0)=0")]
    wiring = json.loads((s.conn.execute("SELECT value FROM meta WHERE key='ema:wiring'").fetchone() or ["{}"])[0] or "{}")
    print("listed:", got, "| counts:", {k: v for k, v in (wiring.get("counts") or {}).items() if k.startswith("837")})
    assert "CB0000K02C017" in got, f"the child's never-answered claim was taken as answered by the parent's paid visit: {got}"
    s.close()
