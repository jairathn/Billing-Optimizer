"""Five units of 17003, one allowed on the patient's deductible: a biller worked that item (let it go, or marked it lost). A week later the
bill's second claim (its claim number ends in C018) brings the eight lesions left off the first, billed as 17003-59 (thirteen in all, the most
the code takes in a day), and the insurer PAYS one of the eight. That is another short payment, $35.00, on another line for other lesions:
nobody worked it. Invented data, on the file store and the compact image."""
from __future__ import annotations

import pytest

from remitwatch.actions import apply_status
from tests.test_plan_rates import claim
from tests.test_short_payments_of_several_units import SHORT, on_patient, several
from tests.test_sizes_and_rates import sv
from tests.test_units_left_out_on_the_patient import kind, w  # noqa: F401  (w: Anthem's usual $5.00 a unit of 17003, charged at $12.00)


def _eight_more(paid: str) -> str:
    share = "" if float(paid) else "CAS*PR*1*5.00~"
    return claim(900, sv("17003", "96.00", paid, "5.00", "8", f"{share}CAS*CO*45*91.00~", mods="59"), "96.00", paid).replace("C017", "C018")


@pytest.mark.parametrize("status", [None, "dismissed", "lost"], ids=["nobody worked the first", "the first let go", "the first lost"])
@pytest.mark.parametrize("paid", ["5.00", "0.00"], ids=["one of the eight paid", "one on the deductible"])
def test_other_lesions_paid_short_are_listed_beside_a_worked_item(w, status, paid):
    w.remit([on_patient(900, 5, "5.00")], "20260520")
    w.run(today="2026-05-25")
    if status:
        for r in w.rows(SHORT):
            apply_status(w.store.conn, r["finding_id"], status, "The note shows one lesion", actor="Biller One", at="2026-05-26T15:00:00+00:00")
        w.store.conn.commit()
    w.remit([_eight_more(paid)], "20260528")
    det = w.run(today="2026-06-20")
    got = [(r["ev"]["units_billed"], r["shortfall_cents"], r["work_state"]) for r in w.rows(SHORT) if r["ev"].get("units_billed") == 8]
    assert got == [(8, 3500, "work_now")], (got, {k: v for k, v in det.ema_counts.items() if v and "patient" in k})
