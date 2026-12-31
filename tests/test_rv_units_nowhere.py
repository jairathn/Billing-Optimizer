"""Review: a token dose whose units are nowhere (the insurer's remittance names none or one for any drug, and no claim file of that bill is on
hand) is read as ONE unit. A dollar for it is then a dollar a unit, more than a tenth of what a unit usually costs, and two dollars is over the
dollar a line: either way the dose is taken for a dose at its price. Nobody is asked, nothing counts it, and beside another dose of that insurer
the question says that "a dose at its price is paid $2.00"."""
from __future__ import annotations

import pytest

from remitwatch import detect, token_drug
from tests.test_a_drug_at_a_token_charge_and_at_its_price import (  # noqa: F401
    KINDS, TODAY, _no_step_fails_quietly, _store, answer, ev, questions, run)

UMR = dict(payer="UMR", payer_id="39026")
DRUG = "J0585"              # a drug counted in many small units: 200 of them a dose, $7.50 each ($1,500.00 the dose, $1,200.00 allowed)


def _world(tmp_path, kind, tokens):
    s = _store(tmp_path, kind)
    for n, dos in ((1, "2026-05-04"), (2, "2026-05-11"), (3, "2026-05-18")):
        answer(s, tmp_path, n, 150_000, 96_000, "2026-06-01", dos=dos, left=24_000, units=200, code=DRUG)
        answer(s, tmp_path, n, 150_000, 24_000, "2026-06-15", dos=dos, units=200, code=DRUG, who=dict(payer="RIVERBEND HEALTH NETWORK", payer_id="90210"),
               cfi="12", status="2")
    for n, (cents, dos, units) in enumerate(tokens, 10):        # (of the patients who had the drug at its price in May)
        answer(s, tmp_path, n, cents, cents, "2026-09-28", dos=dos, units=units, code=DRUG, who=UMR, cfi="12", member=f"W{n - 9:05d}00")
    return s


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("units", ["", 1], ids=["no units", "one unit for any drug"])
@pytest.mark.parametrize("cents", [100, 200], ids=["a dollar for the line", "a cent a unit, 200 units"])
def test_a_token_dose_whose_units_are_nowhere_is_asked_about(tmp_path, kind, units, cents):
    s = _world(tmp_path, kind, [(cents, "2026-09-10", units)])
    det = detect.Detector(s, run_id="r1", today=TODAY)
    det.run()
    rows = [dict(r) for r in s.query("SELECT * FROM findings")]
    counted = {k: v for k, v in det.ema_counts.items() if "token" in k}
    assert [(f["payer_group"], f["shortfall_cents"]) for f in questions({r["finding_id"]: r for r in rows})] == [("UMR", 120_000 - cents)], \
        f"a dose usually billed at $1,500.00 went out at ${cents / 100:.2f}: no question, and counted as {counted or 'nothing'}"


@pytest.mark.parametrize("kind", KINDS)
def test_a_token_dose_is_never_the_price_another_is_measured_by(tmp_path, kind):
    """The same drug with 50 and 200 units at a cent each at one insurer: $0.50 and $2.00, for doses that are billed at $375 and $1,500."""
    s = _world(tmp_path, kind, [(50, "2026-09-10", ""), (200, "2026-09-12", "")])
    f, = questions(run(s, today=TODAY))
    assert ev(f)["price_cents"] == 120_000, f["title"]
