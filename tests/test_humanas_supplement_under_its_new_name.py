"""
Humana's Medicare supplement under the name Humana prints since June 2026 (2 Jan 2027).

Until June 2026 Humana's remittances said HUMANA, and the claim filing indicator told its plans apart: 16 for Medicare Advantage, 15 for the
supplement that pays after Original Medicare. Since then every one of them says HUMANA CARE PLAN. The name rules read that name as the Medicare
Advantage plan whatever the indicator said, so every answer of the supplement since then was filed under a plan nobody with Original Medicare can
have. ModMed kept calling it "Humana Commercial": the two were no longer one payer, and what ModMed had written off under Humana's name read as
somebody else's. Two shares of one surgery were on no list: Medicare had refused it, then paid it, and Humana took the new claim for a copy.

Every row is invented.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import codes
from tests import ema_fixtures as F
from tests.test_detect_second_payer_more import MED835, S, SVC, _env, ema_medicare, first_payer, late, w  # noqa: F401
from tests.test_ema_wiring import adj, pay
from tests.test_words_second_payers import second_835

D = dt.date
P = F.PAYERS
TODAY = "2026-09-10"
NEW, OLD = "HUMANA CARE PLAN", "HUMANA"
MODMEDS = "Humana Commercial"
REFUSED = [(S, "99213", 150, 0, [("CO", "97", 150)])]
PAID = [(S, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})]
OPEN = "COALESCE(stale, 0) = 0 AND work_state IN ('work_now', 'waiting', 'cant_check')"


@pytest.mark.parametrize("cfi,group,kind", [
    ("15", "Humana", "commercial"), ("12", "Humana", "commercial"),                                    # the supplement; a PPO
    ("16", "Humana Medicare Advantage", "medicare_advantage"), ("13", "Humana Medicare Advantage", "medicare_advantage"),
    (None, "Humana Medicare Advantage", "medicare_advantage"), ("", "Humana Medicare Advantage", "medicare_advantage"),
    ("MC", "Humana Medicaid", "medicaid"), ("CH", "Humana Medicare Advantage", "tricare"), ("VA", "Humana Medicare Advantage", "va")])
def test_the_filing_indicator_tells_humanas_plans_apart_under_the_new_name(cfi, group, kind):
    assert codes.payer_group_kind(NEW, cfi) == (group, kind)
    assert codes.payer_group_kind(NEW.title() + " ", cfi) == (group, kind)          # (names are read whatever their letters)


@pytest.mark.parametrize("cfi", ["15", "12", "16", "MC"])
def test_the_new_name_reads_as_the_old_one_did(cfi):
    assert codes.payer_group_kind(NEW, cfi) == codes.payer_group_kind(OLD, cfi)


@pytest.mark.parametrize("name", ["HUMANA GOLD PLUS", "HUMANA MEDICARE ADVANTAGE", "HUMANA DUAL SELECT"])
def test_a_name_that_says_medicare_advantage_stays_one(name):
    assert codes.payer_group_kind(name, "15") == ("Humana Medicare Advantage", "medicare_advantage")


def humana(w, k, on, *adj_, paid=0, name=NEW):
    """Humana's answer as the insurer that pays after Medicare, with the filing indicator its supplement prints."""
    tk = second_835(w, k, on, [(S, "99213", 150, paid, list(adj_))], payer=name)
    w.conn.execute("UPDATE claims SET claim_filing_indicator = '15' WHERE payer_name = ?", (name,))
    w.conn.commit()
    return tk


def posted(check, on, *, off=0):
    """ModMed's posting of a $0 answer of Humana's, with what it took off the share that day."""
    kw = dict(cpt="99213", svc=SVC, posted=on, payer=MODMEDS, patient=2, secondary=MODMEDS, primary=P["medicare"])
    return [pay(F.link_no(8), F.check_no(check), 0, **kw)] + ([adj(F.link_no(8), "OA-23", off, contractual=True, **kw)] if off else [])


@pytest.mark.parametrize("name", [NEW, OLD])
def test_a_share_modmed_wrote_off_under_humanas_name_is_still_humanas_to_pay(w, name):
    """Medicare refused the visit and sent the claim on: Humana answered $0. Medicare paid it after all, and Humana took the claim that said so for a copy.
    ModMed's posting rule had written the $18.00 off with Humana's first $0."""
    first_payer(w, 8, paid_on="2026-07-01", payer=MED835, trace=F.check_no(209), status="19", crossover="HUMANA", lines=REFUSED)
    humana(w, 1, "2026-07-10", ("CO", "45", 150), name=name)
    first_payer(w, 8, paid_on="2026-07-12", payer=MED835, status="19", crossover="HUMANA", lines=PAID)
    humana(w, 2, "2026-07-25", ("OA", "18", 150), name=name)
    w.load(ema_medicare(8, second=MODMEDS, posted=D(2026, 7, 15), paid=72, co45=60) + posted(701, D(2026, 7, 16), off=18) + posted(702, D(2026, 7, 28))
           + [late(D(2026, 9, 8))])
    w.run(TODAY)
    got = w.items(OPEN)
    assert [(f["signal"], f["carc"], f["work_state"], f["shortfall_cents"], f["payer_group"]) for f in got] \
        == [("DENIED_DUPLICATE_UNPAID", "18", "work_now", 1800, "Humana")], \
        ([(f["signal"], f["carc"], f["work_state"], f["state_rule"], f["shortfall_cents"], f["payer_group"]) for f in w.items("1=1")], w.wiring())
