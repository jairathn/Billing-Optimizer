"""Rule 4: "was asked again about N earlier items like this and has paid none" is said only of items the payer was asked about again.

Medicare refused ten visits because another plan had the patient (CO-109, CO-24, CO-27). The step says: find the plan that covered the patient and
send it the claim; there is nothing to appeal with Medicare. The biller sent each claim to that plan and marked it Sent. The eleventh item's step
then says Medicare "was asked again about 10 earlier items like this (99213 with 109) and has paid none: ... the money is unlikely to come".
Medicare was asked about none of them.

And ten refusals nobody appealed in time: the page says "Nothing to send: keep it for the record, or mark it Lost or Let go", and offers the reason
"Past the payer's limit". The biller marked them Lost with that reason. The next one's step says the insurer "was asked again about 10 earlier items".

Invented data, on the file store and the compact image."""
from __future__ import annotations

import pytest

from remitwatch import states, story
from remitwatch.actions import apply_status
from tests.test_plan_rates import DR, types
from tests.test_sizes_and_rates import DOC, World, clean, denied

MEDICARE = dict(payer="CGS - MEDICARE KY", payer_id="15102")


@pytest.fixture(autouse=True)
def read_afresh():
    states._RECOVERY_CACHE.clear()
    yield
    states._RECOVERY_CACHE.clear()


def _world(tmp_path, kind) -> World:
    w = World(tmp_path, kind)
    types(w, (DOC, "100.00", DR, 1))
    return w


def _steps_of_the_new_one(w, carc: str, today: str) -> str:
    states._RECOVERY_CACHE.clear()
    new = [r for r in w.rows(f"carc='{carc}'") if "CB0000800" in r["patient_control_number"]]
    assert len(new) == 1
    steps = " ".join(map(str, story.next_step(w.store.conn, new[0]["finding_id"], today=today)["steps"]))
    w.store.close()
    return steps


@pytest.mark.parametrize("kind", ["file", "compact"])
@pytest.mark.parametrize("carc", ["109", "24", "27"])
def test_a_payer_whose_refusals_went_to_the_right_plan_was_not_asked_again(tmp_path, kind, carc):
    w = _world(tmp_path, kind)
    w.remit(clean(100, 25, "99213", "150.00", "90.00", cfi="MB"), "20260320", **MEDICARE)
    w.remit([denied(700 + i, "99213", "150.00", carc=carc, cfi="MB") for i in range(10)], "20260420", **MEDICARE)
    w.run(today="2026-04-25")
    ten = w.rows(f"carc='{carc}'")
    assert len(ten) == 10
    first = story.next_step(w.store.conn, ten[0]["finding_id"], today="2026-04-25")["action"]
    assert "Find the plan that covered the patient on Apr 1, 2026 and" in first, first
    for r in ten:
        apply_status(w.store.conn, r["finding_id"], "appealed", "Billed the patient's Medicare Advantage plan", actor="Biller One",
                     at="2026-04-27T15:00:00+00:00")
    w.store.conn.commit()
    w.remit([denied(800, "99213", "150.00", carc=carc, cfi="MB")], "20260615", **MEDICARE)
    w.run(today="2026-07-20")
    steps = _steps_of_the_new_one(w, carc, "2026-07-20")
    assert "was asked again" not in steps and "has paid none" not in steps, steps[-330:]


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_items_lost_because_the_limit_had_passed_were_not_asked_again(tmp_path, kind):
    w = _world(tmp_path, kind)
    w.remit(clean(100, 25, "99213", "150.00", "90.00"), "20260320")
    w.remit([denied(700 + i, "99213", "150.00", carc="97") for i in range(10)], "20260420")
    w.run(today="2026-04-25")
    ten = w.rows("carc='97'")
    assert len(ten) == 10
    for r in ten:
        apply_status(w.store.conn, r["finding_id"], "lost", "Past the payer's limit", actor="Biller One", at="2026-10-27T15:00:00+00:00")
    w.store.conn.commit()
    w.remit([denied(800, "99213", "150.00", carc="97")], "20261028")
    w.run(today="2026-11-02")
    steps = _steps_of_the_new_one(w, "97", "2026-11-02")
    assert "was asked again" not in steps and "has paid none" not in steps, steps[-330:]
