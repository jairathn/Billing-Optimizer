"""Units left out of a line on the patient: a biller asks the insurer, and the insurer allows every unit, on the patient's deductible.
That is what was asked for, so nothing is left to ask of the insurer. Invented data, on the file store and the compact image."""
from __future__ import annotations

import pytest

from remitwatch import story
from remitwatch.actions import apply_status
from tests.test_plan_rates import claim
from tests.test_short_payments_of_several_units import SHORT, on_patient
from tests.test_units_left_out_on_the_patient import kind, w  # noqa: F401  (w: Anthem's usual $5.00 a unit of 17003)

# the first answer taken back: 11 units billed, one allowed ($5.00), all of it on the deductible
BACK = "SVC*HC:17003*-132.00*0.00**-11~DTM*472*20260515~AMT*B6*-5.00~CAS*PR*1*-5.00~CAS*CO*45*-127.00~"


def _listed(w) -> str:
    """The item for ten of eleven units left out, all on the deductible: listed at $50.00."""
    w.remit([on_patient(900, 11, "5.00")], "20260520")
    w.run(today="2026-05-25")
    row = w.one(SHORT)
    assert (row["work_state"], row["shortfall_cents"]) == ("work_now", 5000), dict(row)
    return row["finding_id"]


@pytest.mark.parametrize("reversed_first", [False, True], ids=["new answer alone", "reversal and new answer"])
@pytest.mark.parametrize("status, note", [("appealed", "Appeal sent"), ("in_progress", "Started")], ids=["sent", "started"])
def test_an_insurer_that_allowed_every_unit_is_not_asked_again(w, status, note, reversed_first):
    mine = _listed(w)
    apply_status(w.store.conn, mine, status, note, actor="Biller One", at="2026-05-26T15:00:00+00:00")
    w.store.conn.commit()
    w.run(today="2026-05-27")
    back = [claim(900, BACK, "-132.00", "0.00", status="22")] if reversed_first else []
    w.remit(back + [on_patient(900, 11, "55.00")], "20260610")
    w.run(today="2026-06-20")
    row = w.one(SHORT)
    n = story.next_step(w.store.conn, mine, today="2026-06-20")
    said = " ".join([n["action"], *n["steps"]])
    assert row["shortfall_cents"] == 0, dict(row)                                # it knows that nothing is short any more
    assert row["work_state"] == "done", (row["work_state"], row["state_rule"], said)


def test_the_same_answer_closes_an_item_nobody_touched(w):
    """The control: with no person's mark the same answer closes the item, as it should."""
    _listed(w)
    w.remit([on_patient(900, 11, "55.00")], "20260610")
    w.run(today="2026-06-20")
    left = w.rows(SHORT)
    assert not left or (left[0]["work_state"], left[0]["state_rule"]) == ("done", "archive_reprocessed_on_patient"), [dict(r) for r in left]


def test_somebody_who_starts_after_that_answer_keeps_the_item(w):
    """Started after the insurer allowed every unit: they had that answer in front of them, so an analysis never closes their work with it."""
    mine = _listed(w)
    w.remit([on_patient(900, 11, "55.00")], "20260610")
    apply_status(w.store.conn, mine, "in_progress", "Started", actor="Biller One", at="2026-06-22T15:00:00+00:00")
    w.store.conn.commit()
    w.run(today="2026-06-25")
    row = w.one(SHORT)
    assert (row["work_state"], row["state_rule"]) == ("work_now", "person_started"), dict(row)
