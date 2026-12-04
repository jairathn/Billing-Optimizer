"""
G2211 denied for missing or invalid information at a payer that pays G2211 (detect._g2211_correctable), and the owner's
G2211 question (G2211_DENIED), on one count of each payer's G2211 answers (detect._g2211_counts):

  - a G2211 line denied for missing information (CO-16 and its kin) is listed to correct and send again only at a payer
    that paid G2211 on more than half of at least 10 answers in the line's year; in a group that holds many payers (the
    self-funded plans' administrators, the Medicare supplement carriers) each payer is counted on its own, and the owner's
    question is one per payer too;
  - never when the visit it goes with carries modifier 25 on any answer the payer gave for that patient and day (the same
    answer, another answer to the same claim id, another claim that day), and never when no answer of the payer shows an
    office visit that day (so nothing is listed beside a code the owner does not pursue);
  - a listed one the rule stops listing leaves by a named rule with its decision-log row, never vanished; one a person
    worked stays as they left it;
  - at a payer with no G2211 rate of its own yet (its answers all went to the patient's deductible), the amount is the
    middle of what the payer allowed for G2211, capped at the charge, and the item says so.

Invented data only (tests/test_features builders, tests/test_837_sends' remittances), on both store kinds (the server's
file store and the compact image the serverless cycle holds in memory).
"""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import actions  # noqa: E402
from remitwatch.detect import Detector, _fid  # noqa: E402
from tests.test_837_sends import KINDS, _remits, _store  # noqa: E402
from tests.test_code_policy import RULE  # noqa: E402
from tests.test_features import claim, svc  # noqa: E402

DOS = "20260901"
PAID_ON = "20260920"
TODAY = "2026-10-01"
VISIT = svc("99214", "223.65", "117.60", "117.60", "CAS*CO*45*106.05~", dos=DOS)
VISIT_25 = svc("99214", "223.65", "117.60", "117.60", "CAS*CO*45*106.05~", dos=DOS, mods="25")
BIOPSY = svc("11102", "150.00", "95.00", "95.00", "CAS*CO*45*55.00~", dos=DOS)
G_PAID = svc("G2211", "16.68", "16.05", "16.05", "CAS*CO*45*0.63~", dos=DOS)
G_CO16 = svc("G2211", "16.68", "0.00", None, "CAS*CO*16*16.68~LQ*HE*MA63~", dos=DOS)
G_CO96 = svc("G2211", "16.68", "0.00", None, "CAS*CO*96*16.68~", dos=DOS)
TARGET = "CB0000900C017"
TPAS = "Self-funded plan TPAs"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    for k in ("VERCEL", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_LEDGER", "REMITWATCH_TODAY"):
        monkeypatch.delenv(k, raising=False)


def _det(s, run_id: str, today: str = TODAY) -> Detector:
    d = Detector(s, run_id=run_id, today=today)
    d.run()
    return d


def _g_items(s, pcn: str = TARGET) -> list[dict]:
    return [dict(r) for r in s.query(
        """SELECT finding_id, signal, expected_cents, shortfall_cents, carc, work_state, status, stale, evidence FROM findings
           WHERE patient_control_number=? AND procedure_code='G2211' AND COALESCE(stale,0)=0""", (pcn,))]


def _decisions(s, fid: str) -> list[tuple]:
    return [tuple(r) for r in s.conn.execute("SELECT run_id, kind, rule FROM item_decisions WHERE finding_id=? ORDER BY id", (fid,))]


def _same_patient(n: int, lines: str, dos: str = DOS) -> str:
    """The target's patient on another claim, number n: claim() names the patient by the number it is given, so the loop is
    built for the target's number and given claim n's claim id and payer claim number."""
    loop = claim(900, lines, dos=dos)
    return loop.replace(f"CLP*{TARGET}*", f"CLP*CB{n:07d}C017*", 1).replace("*PC900*", f"*PC{n}*", 1)


def _status(s, fid: str, to: str, at: str) -> None:
    actions.apply(s.conn, {"kind": "status", "finding_id": fid, "status": to, "actor": "biller", "at": at})
    s.conn.commit()


def _failing(d: Detector) -> list:
    return list((d.selfcheck or {}).get("failing") or [])


# ------------------------------------------------------------------------- a listed G2211 the rule stops listing (2)
@pytest.mark.parametrize("kind", KINDS)
def test_a_listed_g2211_whose_payer_count_moves_below_half_leaves_by_a_rule(tmp_path, kind):
    """Run 1: 9 visits with G2211 paid and the one CO-16 (10 answers, 9 paid): the CO-16 is listed at the payer's usual
    G2211 rate. Run 2: 10 more G2211 answers of the same payer and year arrive, denied CO-96 (9 paid of 20: not more than
    half). The target claim has no new answer. The item leaves by the named rule g2211_payer_policy: its dollars counted
    under it, the decision log's "gone" row naming it, and the self-check finds its route out (nothing vanished)."""
    s = _store(tmp_path, kind)
    claims = [claim(100 + i, VISIT + G_PAID, dos=DOS) for i in range(9)] + [claim(900, VISIT + G_CO16, dos=DOS)]
    _remits(s, tmp_path, claims, PAID_ON)
    _det(s, "r1")
    first = _g_items(s)
    assert [(f["signal"], f["expected_cents"], f["work_state"]) for f in first] == [("DENIED_MISSING_INFO", 1605, "work_now")]
    fid = first[0]["finding_id"]
    _remits(s, tmp_path, [claim(200 + i, VISIT + G_CO96, dos=DOS) for i in range(10)], "20260925")
    d2 = _det(s, "r2", "2026-10-02")
    assert _g_items(s) == []
    assert d2.retired.get(fid) == "g2211_payer_policy"
    assert (d2.ema_counts["g2211_payer_policy"], d2.ema_counts["g2211_payer_policy_cents"]) == (1, 1605)
    assert ("r2", "gone", "detect:g2211_payer_policy") in _decisions(s, fid), _decisions(s, fid)
    assert not {"vanished", "left_record"} & set(_failing(d2)), _failing(d2)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("steps", [("in_progress",), ("in_progress", "open")], ids=["started", "set_back_to_do"])
def test_a_g2211_a_person_worked_stays_listed_when_its_payer_count_moves_below_half(tmp_path, kind, steps):
    """The same two runs, but a biller worked the item between them (Started; or Started and then set back to To do). A
    person's decision is never overwritten by an automatic one: the item stays listed as they left it, and is not retired."""
    s = _store(tmp_path, kind)
    claims = [claim(100 + i, VISIT + G_PAID, dos=DOS) for i in range(9)] + [claim(900, VISIT + G_CO16, dos=DOS)]
    _remits(s, tmp_path, claims, PAID_ON)
    _det(s, "r1")
    fid = _g_items(s)[0]["finding_id"]
    for n, to in enumerate(steps):
        _status(s, fid, to, f"2026-10-01T1{5 + n}:00:00+00:00")
    _remits(s, tmp_path, [claim(200 + i, VISIT + G_CO96, dos=DOS) for i in range(10)], "20260925")
    d2 = _det(s, "r2", "2026-10-02")
    got = _g_items(s)
    assert [(f["finding_id"], f["status"]) for f in got] == [(fid, steps[-1])], got
    assert fid not in d2.retired
    assert "vanished" not in _failing(d2), _failing(d2)
    s.close()


# ------------------------------------------------------------------------- the visit's modifier 25, that day (3, 9)
@pytest.mark.parametrize("kind", KINDS)
def test_a_g2211_whose_visit_with_25_the_payer_answered_on_a_split_claim_is_not_listed(tmp_path, kind):
    """The payer split one bill into two answers (two CLP loops, one claim id): the visit with modifier 25 and a biopsy on
    one, the G2211 (CO-16) on the other. Medicare does not pay G2211 beside a visit billed with 25, so a corrected claim
    would not be paid: not listed, as when the visit is on the G2211's own answer."""
    s = _store(tmp_path, kind)
    claims = [claim(100 + i, VISIT + G_PAID, dos=DOS) for i in range(30)]
    claims.append(claim(900, VISIT_25 + BIOPSY, dos=DOS))
    claims.append(claim(900, G_CO16, dos=DOS))
    _remits(s, tmp_path, claims, PAID_ON)
    _det(s, "r1")
    assert _g_items(s) == [], _g_items(s)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_g2211_whose_visit_without_25_the_payer_answered_on_a_split_claim_is_listed(tmp_path, kind):
    """The same split, with the visit billed without 25: the G2211's visit is on the other answer to the same claim id, so
    a corrected claim is paid: listed."""
    s = _store(tmp_path, kind)
    claims = [claim(100 + i, VISIT + G_PAID, dos=DOS) for i in range(30)]
    claims.append(claim(900, VISIT + BIOPSY, dos=DOS))
    claims.append(claim(900, G_CO16, dos=DOS))
    _remits(s, tmp_path, claims, PAID_ON)
    _det(s, "r1")
    assert [f["signal"] for f in _g_items(s)] == ["DENIED_MISSING_INFO"], _g_items(s)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("visit, listed", [(VISIT, True), (VISIT_25, False)], ids=["without_25", "with_25"])
def test_a_g2211_is_read_beside_its_visit_on_another_answer_to_the_same_claim_id_whatever_member_id_it_writes(tmp_path, kind, visit,
                                                                                                           listed):
    """The same split, where the answer with the visit writes the member id another way (a payer that corrected it): the
    answers are still one claim id, so the G2211 is read beside that visit. Without 25 it has its visit and is listed; with
    25 it is not."""
    s = _store(tmp_path, kind)
    claims = [claim(100 + i, VISIT + G_PAID, dos=DOS) for i in range(30)]
    claims.append(claim(900, visit + BIOPSY, dos=DOS).replace("MI*M00000900~", "MI*W00000900~", 1))
    claims.append(claim(900, G_CO16, dos=DOS))
    _remits(s, tmp_path, claims, PAID_ON)
    _det(s, "r1")
    assert [f["signal"] for f in _g_items(s)] == (["DENIED_MISSING_INFO"] if listed else []), _g_items(s)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case, listed", [("same patient, same day", False), ("same patient, another day", True),
                                          ("another patient, same day", True)])
def test_a_g2211_is_read_beside_the_visits_with_25_of_the_same_patient_and_day_on_other_claims(tmp_path, kind, case, listed):
    """The G2211 (CO-16) and a visit without 25 on one claim; on another claim id of the same payer, a visit with 25 and a
    biopsy. Only a visit with 25 of the same patient on the same day keeps the G2211 off the list."""
    s = _store(tmp_path, kind)
    claims = [claim(100 + i, VISIT + G_PAID, dos=DOS) for i in range(30)] + [claim(900, VISIT + G_CO16, dos=DOS)]
    day = "20260902" if case == "same patient, another day" else DOS
    lines = (svc("99214", "223.65", "117.60", "117.60", "CAS*CO*45*106.05~", dos=day, mods="25")
             + svc("11102", "150.00", "95.00", "95.00", "CAS*CO*45*55.00~", dos=day))
    claims.append(_same_patient(901, lines, day) if case.startswith("same patient") else claim(901, lines, dos=day))
    _remits(s, tmp_path, claims, PAID_ON)
    _det(s, "r1")
    assert [f["signal"] for f in _g_items(s)] == (["DENIED_MISSING_INFO"] if listed else []), (case, _g_items(s))
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_g2211_alone_on_its_claim_is_read_beside_the_same_patients_visit_that_day(tmp_path, kind):
    """The G2211 (CO-16) alone on its claim; the patient's visit, without 25, on another claim of the same payer that day.
    The G2211 has its visit: a corrected claim is paid, so it is listed."""
    s = _store(tmp_path, kind)
    claims = [claim(100 + i, VISIT + G_PAID, dos=DOS) for i in range(30)] + [claim(900, G_CO16, dos=DOS)]
    claims.append(_same_patient(901, VISIT + BIOPSY))
    _remits(s, tmp_path, claims, PAID_ON)
    _det(s, "r1")
    assert [f["signal"] for f in _g_items(s)] == ["DENIED_MISSING_INFO"], _g_items(s)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_g2211_beside_a_visit_without_25_is_listed_though_another_day_on_the_claim_has_one(tmp_path, kind):
    """One claim with two visit days: 3 Sept a visit with 25 and a biopsy; 10 Sept a visit with no 25 and its G2211 denied
    CO-16. The G2211's own visit carries no 25: a corrected claim is paid, so it is listed."""
    s = _store(tmp_path, kind)
    claims = [claim(100 + i, VISIT + G_PAID, dos=DOS) for i in range(30)]
    d1, d2 = "20260903", "20260910"
    v25 = svc("99214", "223.65", "117.60", "117.60", "CAS*CO*45*106.05~", dos=d1, mods="25")
    bx = svc("11102", "150.00", "95.00", "95.00", "CAS*CO*45*55.00~", dos=d1)
    v = svc("99213", "150.00", "83.30", "83.30", "CAS*CO*45*66.70~", dos=d2)
    g = svc("G2211", "16.68", "0.00", None, "CAS*CO*16*16.68~LQ*HE*MA63~", dos=d2)
    claims.append(claim(900, v25 + bx + v + g, dos=d1))
    _remits(s, tmp_path, claims, PAID_ON)
    _det(s, "r1")
    assert [f["signal"] for f in _g_items(s)] == ["DENIED_MISSING_INFO"], _g_items(s)
    s.close()


# ------------------------------------------------------------------------- a group of many payers (4)
@pytest.mark.parametrize("kind", KINDS)
def test_a_g2211_co16_at_a_tpa_that_never_paid_g2211_is_not_listed_for_other_tpas_payments(tmp_path, kind):
    """Self-funded plan TPAs is a group of many payers. One TPA pays G2211 on 30 visits; another, which has answered
    G2211 three times and paid it never, denies the target's G2211 CO-16. Whether that payer pays G2211 is not known from
    other TPAs' answers: not listed."""
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, [claim(100 + i, VISIT + G_PAID, dos=DOS) for i in range(30)], PAID_ON, payer="MERITAIN HEALTH",
            payer_id="41124")
    other = [claim(300 + i, VISIT + G_CO16, dos=DOS) for i in range(2)] + [claim(900, VISIT + G_CO16, dos=DOS)]
    _remits(s, tmp_path, other, PAID_ON, payer="AUXIANT", payer_id="39113")
    _det(s, "r1")
    got = _g_items(s)
    assert got == [], [(f["signal"], f["expected_cents"]) for f in got]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_in_a_group_of_many_payers_each_payer_has_its_own_g2211_question_on_the_count_its_lines_use(tmp_path, kind):
    """One TPA pays G2211 on 30 visits and denies one CO-16; another denies it on 26 visits (CO-96) and one CO-16. The
    first's CO-16 is listed to correct; the second has the owner's G2211 question, named for it, and its CO-16 is not
    listed. Counted as one group (30 paid of 58) the question would not be raised and both CO-16s would be listed."""
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, [claim(100 + i, VISIT + G_PAID, dos=DOS) for i in range(30)] + [claim(901, VISIT + G_CO16, dos=DOS)],
            PAID_ON, payer="MERITAIN HEALTH", payer_id="41124")
    _remits(s, tmp_path, [claim(300 + i, VISIT + G_CO96, dos=DOS) for i in range(26)] + [claim(902, VISIT + G_CO16, dos=DOS)],
            PAID_ON, payer="AUXIANT", payer_id="39113")
    _det(s, "r1")
    assert [f["signal"] for f in _g_items(s, "CB0000901C017")] == ["DENIED_MISSING_INFO"]
    assert _g_items(s, "CB0000902C017") == []
    q = [dict(r) for r in s.query("SELECT finding_id, payer_group, payer_name, title, evidence FROM findings WHERE signal='G2211_DENIED'")]
    assert [(r["payer_group"], r["payer_name"]) for r in q] == [(TPAS, "AUXIANT")], q
    assert q[0]["title"] == f"AUXIANT ({TPAS}) 2026: G2211 denied on 27 of 27 visits"
    assert q[0]["finding_id"] != _fid("G2211_DENIED", TPAS, "2026")
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("worked", [False, True], ids=["untouched", "worked"])
def test_a_groups_g2211_question_from_before_leaves_by_a_rule_once_each_payer_has_its_own(tmp_path, kind, worked):
    """A G2211 question an earlier release raised for the whole group of TPAs on the group's count (one TPA paid G2211 on
    30 visits, another denied it on 35: 35 of 65) is no longer made: each payer has its own. Untouched, it leaves by the
    named rule g2211_per_payer with its decision-log row; one a person worked stays listed as they left it."""
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, [claim(100 + i, VISIT + G_PAID, dos=DOS) for i in range(30)], PAID_ON, payer="MERITAIN HEALTH",
            payer_id="41124")
    _remits(s, tmp_path, [claim(300 + i, VISIT + G_CO96, dos=DOS) for i in range(35)], PAID_ON, payer="AUXIANT", payer_id="39113")
    _det(s, "r1")
    row = dict(s.query("SELECT * FROM findings WHERE signal='G2211_DENIED'")[0])
    old = _fid("G2211_DENIED", TPAS, "2026")
    row.update(finding_id=old, payer_name=TPAS, title=f"{TPAS} 2026: G2211 denied on 35 of 65 visits")
    cols = sorted(row)
    s.conn.execute(f"INSERT OR REPLACE INTO findings ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [row[c] for c in cols])
    s.conn.commit()
    if worked:
        _status(s, old, "in_progress", "2026-10-01T15:00:00+00:00")
    d2 = _det(s, "r2", "2026-10-02")
    left = [dict(r) for r in s.query("SELECT status, stale, evidence FROM findings WHERE finding_id=?", (old,))]
    if worked:
        assert [(r["status"], r["stale"]) for r in left] == [("in_progress", 0)] and old not in d2.retired, left
        assert json.loads(left[0]["evidence"]).get("kept_for_its_work") is True
    else:
        assert left == [] and d2.retired.get(old) == "g2211_per_payer"
        assert ("r2", "gone", "detect:g2211_per_payer") in _decisions(s, old), _decisions(s, old)
    assert not {"vanished", "left_record"} & set(_failing(d2)), _failing(d2)
    s.close()


# ------------------------------------------------------------------------- the amount at a payer with no G2211 rate (5)
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("charge, worth", [("16.68", 1605), ("10.00", 1000)], ids=["below_charge", "capped"])
def test_a_g2211_listed_at_a_payer_whose_g2211_answers_all_went_to_the_deductible_carries_an_amount(tmp_path, kind, charge, worth):
    """Anthem answered G2211 on 12 visits, each allowed $16.05 and put on the patient's deductible (PR-1, nothing paid):
    covered answers, so the one CO-16 is listed. No line was paid, so the payer has no usual G2211 rate: the item is worth
    the middle of what the payer allowed for G2211 ($16.05), never above the line's charge, and its basis says so."""
    s = _store(tmp_path, kind)
    g_ded = svc("G2211", "16.68", "0.00", "16.05", "CAS*PR*1*16.05~CAS*CO*45*0.63~", dos=DOS)
    target = svc("G2211", charge, "0.00", None, f"CAS*CO*16*{charge}~LQ*HE*MA63~", dos=DOS)
    claims = [claim(100 + i, VISIT + g_ded, dos=DOS) for i in range(12)] + [claim(900, VISIT + target, dos=DOS)]
    _remits(s, tmp_path, claims, PAID_ON)
    _det(s, "r1")
    got = _g_items(s)
    assert [(f["signal"], f["expected_cents"], f["work_state"]) for f in got] == [("DENIED_MISSING_INFO", worth, "work_now")], got
    basis = json.loads(got[0]["evidence"]).get("basis") or ""
    assert "no usual G2211 rate" in basis and "($16.05)" in basis and "12 answers in 2026" in basis, basis
    assert ("capped at the line's charge" in basis) == (worth < 1605), basis
    s.close()


# ------------------------------------------------------------------------- beside a code the owner does not pursue
def _owner_rule(s, at: str) -> None:
    actions.apply(s.conn, dict(RULE, at=at))
    s.conn.commit()


@pytest.mark.parametrize("kind", KINDS)
def test_a_g2211_with_no_visit_that_day_is_not_listed_beside_a_code_the_owner_does_not_pursue(tmp_path, kind):
    """A claim of a 77600 and a G2211, both denied CO-16, no office visit on any answer of the payer that day; the payer pays
    G2211. G2211 is an add-on to a visit: with none, there is nothing to correct, so it is never listed, before or after the
    owner's rule lets the 77600 go (the operations guide: G2211 beside a code not pursued is nothing to chase)."""
    s = _store(tmp_path, kind)
    claims = [claim(100 + i, VISIT + G_PAID, dos=DOS) for i in range(12)]
    claims.append(claim(900, svc("77600", "400.00", "0.00", None, "CAS*CO*16*400.00~LQ*HE*MA130~", dos=DOS) + G_CO16, dos=DOS))
    _remits(s, tmp_path, claims, PAID_ON)
    _det(s, "r1")
    assert _g_items(s) == [], _g_items(s)
    _owner_rule(s, "2026-10-01T15:00:00+00:00")
    _det(s, "r2", "2026-10-02")
    assert _g_items(s) == [], _g_items(s)
    rows = [dict(r) for r in s.query("""SELECT procedure_code, status FROM findings WHERE patient_control_number=?
                                         AND COALESCE(stale,0)=0""", (TARGET,))]
    assert rows and all(r["procedure_code"] != "G2211" and r["status"] == "dismissed" for r in rows), rows
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_g2211_beside_a_paid_visit_stays_listed_beside_a_code_the_owner_does_not_pursue(tmp_path, kind):
    """The same claim with its office visit paid: the G2211 has its visit, the payer pays G2211, so its CO-16 is listed to
    correct, and stays listed after the owner's rule lets the 77600 beside it go."""
    s = _store(tmp_path, kind)
    claims = [claim(100 + i, VISIT + G_PAID, dos=DOS) for i in range(12)]
    claims.append(claim(900, VISIT + svc("77600", "400.00", "0.00", None, "CAS*CO*16*400.00~LQ*HE*MA130~", dos=DOS) + G_CO16,
                        dos=DOS))
    _remits(s, tmp_path, claims, PAID_ON)
    _det(s, "r1")
    assert [(f["signal"], f["status"]) for f in _g_items(s)] == [("DENIED_MISSING_INFO", "open")], _g_items(s)
    _owner_rule(s, "2026-10-01T15:00:00+00:00")
    _det(s, "r2", "2026-10-02")
    assert [(f["signal"], f["status"]) for f in _g_items(s)] == [("DENIED_MISSING_INFO", "open")], _g_items(s)
    held = [dict(r) for r in s.query("""SELECT status FROM findings WHERE patient_control_number=? AND procedure_code='77600'
                                         AND COALESCE(stale,0)=0""", (TARGET,))]
    assert [r["status"] for r in held] == ["dismissed"], held
    s.close()
