"""Rule 4: "has paid none of the earlier items like this" is said only of items the payer was asked about again. Ten claims had one of eleven
units allowed, on the patient's deductible; each was sent back, and each time the insurer agreed: it allowed all eleven units ($55.00), again on
the deductible as such lines are, or it PAID ten of the eleven ($50.00). The eleventh item's step says it "was asked again about 10 earlier items
like this and has paid none: ... it is unlikely to change the amount". Invented data, on the file store and the compact image."""
from __future__ import annotations

import pytest

from remitwatch import story
from remitwatch.actions import apply_status
from tests.test_short_payments_of_several_units import SHORT, on_patient, several
from tests.test_units_left_out_on_the_patient import kind, w  # noqa: F401  (w: Anthem's usual $5.00 a unit of 17003, charged at $12.00)


@pytest.mark.parametrize("answer, closed", [(lambda i: on_patient(i, 11, "55.00"), False), (lambda i: on_patient(i, 11, "55.00"), True),
                                            (lambda i: several(i, 11, "50.00"), False)],
                         ids=["it allowed all eleven", "it allowed all eleven, and each is marked Done", "it paid ten of the eleven"])
def test_an_insurer_that_agreed_every_time_is_not_said_to_pay_none(w, answer, closed):
    ten = [900 + k for k in range(10)]
    w.remit([on_patient(i, 11, "5.00") for i in ten], "20260520")
    w.run(today="2026-05-25")
    rows = w.rows(SHORT)
    assert len(rows) == 10
    for r in rows:
        apply_status(w.store.conn, r["finding_id"], "appealed", "Appeal sent", actor="Biller One", at="2026-05-26T15:00:00+00:00")
    w.store.conn.commit()
    w.remit([answer(i) for i in ten], "20260610")
    w.run(today="2026-06-12")
    if closed:
        for r in rows:
            apply_status(w.store.conn, r["finding_id"], "resolved", "Done: allowed in full", actor="Biller One", at="2026-06-13T15:00:00+00:00")
        w.store.conn.commit()
    w.remit([on_patient(950, 11, "5.00")], "20260615")
    w.run(today="2026-06-20")
    new = [r for r in w.rows(SHORT) if r["finding_id"] not in {x["finding_id"] for x in rows}]
    assert len(new) == 1 and new[0]["work_state"] == "work_now"
    steps = " ".join(story.next_step(w.store.conn, new[0]["finding_id"], today="2026-06-20")["steps"])
    assert "paid none" not in steps and "unlikely" not in steps, steps[-260:]
