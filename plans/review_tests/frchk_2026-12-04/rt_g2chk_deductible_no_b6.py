"""
Independent check of the G2211 fix (baaf100): G2211 answers that went to the patient's deductible when the payer sends no
allowed amount (no AMT*B6 on the line).

  1. Finding 5's case without AMT*B6: a payer's G2211 answers each put the whole charge on the patient's deductible (PR-1,
     nothing paid, nothing written down), and the payer names no allowed amount. Those answers count as covered for the
     half test (stakes.g2211_answer), so the one CO-16 is listed; but the size (_g2211_size) reads the allowed amount only
     from AMT*B6, so at a payer with few paid lines the listed item carries no amount and ranks $0, the symptom finding 5
     was about. The allowed amount is plain on the line: the charge less what was written down (here, the whole charge).

  2. The same answers with a contractual write-down (PR-1 for the allowed amount, CO-45 for the rest) and no AMT*B6: the
     payer allowed G2211 and put it on the deductible, but stakes.g2211_answer reads each one as a denial (it is "covered"
     only with AMT*B6 or with patient-share reasons alone). The owner is asked about a payer that "denied G2211 on 31 of 31
     visits" though it covered 30 of them, and the payable CO-16 is not listed. This one is older than the fix (guard JLM A
     and 074f161 read the same count); the fix's per-payer count keeps it.

Invented data only (tests/test_features builders, tests/test_837_sends' remittances), on both store kinds.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import Detector  # noqa: E402
from tests.test_837_sends import KINDS, _remits, _store  # noqa: E402
from tests.test_features import claim, svc  # noqa: E402

DOS = "20260901"
PAID_ON = "20260920"
TODAY = "2026-10-01"
VISIT = svc("99214", "223.65", "117.60", "117.60", "CAS*CO*45*106.05~", dos=DOS)
G_CO16 = svc("G2211", "16.68", "0.00", None, "CAS*CO*16*16.68~LQ*HE*MA63~", dos=DOS)
TARGET = "CB0000900C017"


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
        """SELECT finding_id, signal, expected_cents, shortfall_cents, work_state, status FROM findings
           WHERE patient_control_number=? AND procedure_code='G2211' AND COALESCE(stale,0)=0""", (pcn,))]


def _questions(s) -> list[dict]:
    return [dict(r) for r in s.query("SELECT payer_group, title FROM findings WHERE signal='G2211_DENIED' AND COALESCE(stale,0)=0")]


@pytest.mark.parametrize("kind", KINDS)
def test_a_g2211_listed_at_a_payer_whose_deductible_answers_name_no_allowed_amount_carries_an_amount(tmp_path, kind):
    """12 visits whose G2211 the payer put wholly on the deductible (CAS*PR*1 for the whole $16.68 charge, nothing paid,
    nothing written down, no AMT*B6), and one CO-16. The CO-16 is listed (12 covered answers of 13); the payer allowed the
    whole charge on each covered answer, so the item is worth more than $0 and no more than its charge. Today it is listed
    with no amount at all (expected_cents None), so it ranks $0 like the case finding 5 fixed for answers with AMT*B6."""
    s = _store(tmp_path, kind)
    g_ded = svc("G2211", "16.68", "0.00", None, "CAS*PR*1*16.68~", dos=DOS)
    claims = [claim(100 + i, VISIT + g_ded, dos=DOS) for i in range(12)] + [claim(900, VISIT + G_CO16, dos=DOS)]
    _remits(s, tmp_path, claims, PAID_ON)
    _det(s, "r1")
    got = _g_items(s)
    assert [(f["signal"], f["work_state"]) for f in got] == [("DENIED_MISSING_INFO", "work_now")], got
    worth = got[0]["expected_cents"]
    assert worth is not None and 0 < worth <= 1668, got
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_deductible_g2211_answers_with_a_write_down_and_no_allowed_amount_count_as_covered(tmp_path, kind):
    """30 visits whose G2211 the payer allowed at $16.05 and put on the deductible (CAS*PR*1*16.05 and CAS*CO*45*0.63,
    nothing paid, no AMT*B6), and one CO-16. The payer covered G2211 on 30 of 31 answers: it is not a payer that denies
    G2211, so the owner is not asked about it, and the CO-16 is listed to correct and send again. Today the 30 covered
    answers are read as denials: the owner's question says "denied on 31 of 31 visits" and the CO-16 is not listed."""
    s = _store(tmp_path, kind)
    g_ded = svc("G2211", "16.68", "0.00", None, "CAS*PR*1*16.05~CAS*CO*45*0.63~", dos=DOS)
    claims = [claim(100 + i, VISIT + g_ded, dos=DOS) for i in range(30)] + [claim(900, VISIT + G_CO16, dos=DOS)]
    _remits(s, tmp_path, claims, PAID_ON)
    _det(s, "r1")
    assert _questions(s) == [], _questions(s)
    got = _g_items(s)
    assert [(f["signal"], f["work_state"]) for f in got] == [("DENIED_MISSING_INFO", "work_now")], got
    s.close()
