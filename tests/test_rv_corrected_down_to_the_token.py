"""Review: a dose the practice first billed at its price by mistake and then corrected DOWN to the token charge, because the patient's pharmacy had
supplied the drug (the payer refused the first claim, or took its payment back), is taken for a dose at its price. Its 80 cents become the price of
the drug: the owner reads "a dose at its price is paid $0.80", that the claims "would bring $0.00 more", and to put "$1.00" on them in EMA.

docs/OPERATIONS.md: "The price is the middle one of the paid doses of the same size at that payer". What brought 80 cents was not a dose at its price."""
from __future__ import annotations

import pytest

from remitwatch import token_drug
from tests.test_a_drug_at_a_token_charge_and_at_its_price import (  # noqa: F401
    DRUG, KINDS, KYM, PRICE, TODAY, TOKEN, _no_step_fails_quietly, _remits, _store, answer, bought, clp, pcn, questions, run)

DOWN = "2026-06-10"         # the day of the dose the pharmacy supplied


def _taken_back(s, tmp_path) -> None:
    answer(s, tmp_path, 11, PRICE, 960_000, "2026-06-25", dos=DOWN)
    back = f"SVC*HC:{DRUG}*-15000.00*-9600.00**1~DTM*472*20260610~CAS*CO*45*-5400.00~"
    _remits(s, tmp_path, [clp(pcn(11), "W0001100", back, status="22", cfi="MB", dos="20260610", charge="-15000.00", paid="-9600.00")], "20260720", **KYM)


def _refused(s, tmp_path) -> None:
    no = f"SVC*HC:{DRUG}*15000.00*0.00**1~DTM*472*20260610~CAS*CO*96*15000.00~LQ*HE*N130~"
    _remits(s, tmp_path, [clp(pcn(11), "W0001100", no, status="1", cfi="MB", dos="20260610", charge="15000.00", paid="0.00")], "20260625", **KYM)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("before", [_taken_back, _refused])
def test_a_dose_corrected_down_to_the_token_charge_is_no_price(tmp_path, kind, before):
    s = _store(tmp_path, kind)
    # the one dose at its price: $12,000.00. The patient's own next one went out at $1.00
    bought(s, tmp_path, 1, 960_000, 240_000, "2026-05-01", "2026-05-20", member="W0000500")
    before(s, tmp_path)
    answer(s, tmp_path, 11, TOKEN, 80, "2026-07-20", dos=DOWN, claim="C018")            # its corrected claim, at $1.00
    answer(s, tmp_path, 5, TOKEN, 80, "2026-09-28", dos="2026-09-10")                   # another dose at $1.00, itself never at its price
    f, = questions(run(s, today=TODAY))
    assert f["title"].endswith("a dose is paid $12,000.00") and f["shortfall_cents"] == 1_199_920, \
        (f["title"], f["shortfall_cents"], token_drug.step(f, TODAY)["steps"][1])


@pytest.mark.parametrize("kind", KINDS)
def test_a_drug_nobody_ever_paid_a_price_for_raises_no_question(tmp_path, kind):
    """The one dose billed at its price was refused and corrected down: no insurer ever paid a price for the drug, so there is none to compare with."""
    s = _store(tmp_path, kind)
    _refused(s, tmp_path)
    answer(s, tmp_path, 11, TOKEN, 80, "2026-07-20", dos=DOWN, claim="C018")
    answer(s, tmp_path, 5, TOKEN, 80, "2026-09-28", dos="2026-09-10")
    got = questions(run(s, today=TODAY))
    assert not got, got[0]["title"]
