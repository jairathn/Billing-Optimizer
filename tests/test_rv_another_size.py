"""Review: a dose is measured by the paid dose of another size, with its whole price: a 30-unit dose "would bring" what 60 units are paid.
Where the other claims of the question have a paid dose of their size, nothing on the page says so either (the warning reads the commonest
size alone). The units of both doses are on file."""
from __future__ import annotations

import pytest

from remitwatch import token_drug
from tests.test_a_drug_at_a_token_charge_and_at_its_price import (  # noqa: F401
    HUM, KINDS, SECOND, TODAY, _no_step_fails_quietly, _store, answer, ev, questions, run)

DRUG = "J2357"              # counted in units of 5 mg: 60 units is 300 mg, 30 units is 150 mg. $50.00 a unit billed, $40.00 a unit paid


def _paid(s, tmp_path, n, units, dos):
    answer(s, tmp_path, n, units * 5000, units * 3200, "2026-06-20", dos=dos, left=units * 800, units=units, code=DRUG)
    answer(s, tmp_path, n, units * 5000, units * 800, "2026-06-25", dos=dos, units=units, code=DRUG, who=SECOND, cfi="12", status="2")


def _world(tmp_path, kind, sizes):
    s = _store(tmp_path, kind)
    for n, dos in ((1, "2026-05-04"), (2, "2026-05-11"), (3, "2026-05-18")):
        _paid(s, tmp_path, n, 60, dos)                                                          # 60 units, $2,400.00 each
    for n, units in enumerate(sizes, 10):                                                       # a cent a unit, of the patient of the first dose above
        answer(s, tmp_path, n, units, units, "2026-09-28", dos=f"2026-09-{n}", units=units, code=DRUG, member="W0000100")
    return s


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("sizes", [(30,), (60, 60, 60, 30, 30)], ids=["one dose of half the size", "three whole doses and two halves"])
def test_a_dose_of_another_size_is_worth_what_its_own_units_are_paid(tmp_path, kind, sizes):
    f, = questions(run(_world(tmp_path, kind, sizes), today=TODAY))
    right = sum(units * 4000 - units for units in sizes)                                        # $40.00 a unit, less the cent a unit it got
    said = " ".join(token_drug.step(f, TODAY)["steps"])
    assert f["shortfall_cents"] == right, \
        f"{sizes} units at $40.00 a unit would bring ${right / 100:,.2f}, the question says ${f['shortfall_cents'] / 100:,.2f}" \
        + ("" if "another size" in said else ", and no word that some doses are of another size: ") + str([c[2] for c in ev(f)["claims"]])


@pytest.mark.parametrize("kind", KINDS)
def test_a_payer_that_paid_a_dose_of_another_size_has_paid_the_price(tmp_path, kind):
    """Medicare paid three doses of 60 units at the price. Because Humana paid one of 30, the size of the dose asked about, the page says that
    Medicare "has paid none at the price yet", and measures Medicare's dose by Humana's price."""
    s = _world(tmp_path, kind, (30,))
    answer(s, tmp_path, 9, 150_000, 90_000, "2026-06-20", dos="2026-05-20", units=30, code=DRUG, who=HUM, cfi="16")
    f, = questions(run(s, today=TODAY))
    said = token_drug.step(f, TODAY)["do"]
    assert "Medicare KY (CGS J15) has paid none at the price yet" not in said, said
