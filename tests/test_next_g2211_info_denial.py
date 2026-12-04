"""A G2211 line the payer declined for missing or invalid information (CO-16 and its kin) at a payer that pays G2211 is a
claim to correct and send again, like any other line's.

Before, the line rules passed over every G2211 line, and a payer's G2211 denials were only ever counted as the owner's
question (G2211_DENIED: whether to keep billing G2211 to a payer that denies it most of the time, one per payer and year,
from 25 answers). At a payer that pays G2211 almost every time, a single G2211 denied CO-16 for its diagnosis pointer (MA63:
the principal diagnosis) was on no list, though a corrected claim recovers it. On the private copy the hand-check of
4 December 2026 found 15 such lines at one Medicare Advantage plan, every one inside both windows, with the visit paid.

The rule now: a G2211 line denied for information (detect.INFO_CARCS) at a payer group that paid G2211 on more than half of
at least 10 answers in the line's year is listed as that denial (DENIED_MISSING_INFO, or the coding or modifier denial its
remark names), at the payer's usual G2211 rate, unless the claim's visit carries modifier 25 (Medicare does not pay G2211
with such a visit, so a corrected claim would not be paid either). Any other G2211 denial stays the owner's question.

Every claim, payer, amount and date here is invented. Both store kinds."""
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
TODAY = "2026-10-01"                 # inside every window of a September answer
VISIT = svc("99214", "223.65", "117.60", "117.60", "CAS*CO*45*106.05~", dos=DOS)
VISIT_25 = svc("99214", "223.65", "117.60", "117.60", "CAS*CO*45*106.05~", dos=DOS, mods="25")
G_PAID = svc("G2211", "16.68", "16.05", "16.05", "CAS*CO*45*0.63~", dos=DOS)
G_CO16 = svc("G2211", "16.68", "0.00", None, "CAS*CO*16*16.68~LQ*HE*MA63~", dos=DOS)
G_CO96 = svc("G2211", "16.68", "0.00", None, "CAS*CO*96*16.68~", dos=DOS)


def _world(tmp_path, kind, others: list[str], n_others: int):
    """`n_others` visits with G2211 answered as `others` (cycled), and one visit (claim 900) whose G2211 is denied CO-16 MA63."""
    s = _store(tmp_path, kind)
    claims = [claim(100 + i, VISIT + others[i % len(others)], dos=DOS) for i in range(n_others)]
    claims.append(claim(900, VISIT + G_CO16, dos=DOS))
    _remits(s, tmp_path, claims, PAID_ON)
    Detector(s, run_id="t", today=TODAY).run()
    return s


def _g2211_items(s, pcn: str = "CB0000900C017") -> list[dict]:
    return [dict(r) for r in s.query(
        """SELECT signal, procedure_code, expected_cents, shortfall_cents, carc, work_state, actionable FROM findings
           WHERE patient_control_number=? AND procedure_code='G2211' AND COALESCE(stale,0)=0""", (pcn,))]


@pytest.mark.parametrize("kind", KINDS)
def test_a_g2211_denied_for_information_at_a_payer_that_pays_g2211_is_listed(tmp_path, kind):
    """30 visits with G2211 paid $16.05; one G2211 denied CO-16 MA63: listed as a denial for missing information, worth the
    payer's usual $16.05, to correct and send again, in Work now."""
    s = _world(tmp_path, kind, [G_PAID], 30)
    items = _g2211_items(s)
    assert [(f["signal"], f["expected_cents"], f["shortfall_cents"], f["carc"], f["work_state"], f["actionable"]) for f in items] \
        == [("DENIED_MISSING_INFO", 1605, 1605, "16", "work_now", "correct_and_resubmit")], items
    assert not s.query("SELECT 1 FROM findings WHERE signal='G2211_DENIED' AND COALESCE(stale,0)=0")
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_at_a_payer_that_denies_g2211_most_of_the_time_it_stays_the_owners_question(tmp_path, kind):
    """The control: 30 visits with G2211 denied as not covered (CO-96) and the one CO-16: the payer's G2211 policy is the
    owner's question (one G2211_DENIED item), and no line of it is listed on its own."""
    s = _world(tmp_path, kind, [G_CO96], 30)
    assert _g2211_items(s) == []
    assert s.query("SELECT 1 FROM findings WHERE signal='G2211_DENIED' AND COALESCE(stale,0)=0")
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_with_too_few_answers_to_know_the_payers_g2211_policy_it_is_not_listed(tmp_path, kind):
    """The control: 8 visits with G2211 paid and the one CO-16 (9 answers in the year, under 10): what the payer does with
    G2211 is not yet known, so its CO-16 is not listed on its own."""
    s = _world(tmp_path, kind, [G_PAID], 8)
    assert _g2211_items(s) == []
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_beside_a_visit_with_modifier_25_it_is_not_listed(tmp_path, kind):
    """The control: the same payer (30 G2211 paid), but the denied G2211's visit carries modifier 25. Medicare does not pay
    G2211 with a visit billed with modifier 25 (MLN Matters MM13473), and plans that follow Medicare's rules do the same, so
    a corrected claim would not be paid: not listed."""
    s = _store(tmp_path, kind)
    claims = [claim(100 + i, VISIT + G_PAID, dos=DOS) for i in range(30)]
    claims.append(claim(900, VISIT_25 + G_CO16, dos=DOS))
    _remits(s, tmp_path, claims, PAID_ON)
    Detector(s, run_id="t", today=TODAY).run()
    assert _g2211_items(s) == []
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_half_paid_is_not_a_payer_that_pays_g2211(tmp_path, kind):
    """The edge: 15 paid and 14 denied CO-96, with the one CO-16 (15 paid of 30 answers): half, not more, so not listed."""
    s = _world(tmp_path, kind, [G_PAID, G_CO96], 29)
    assert _g2211_items(s) == []
    s.close()
