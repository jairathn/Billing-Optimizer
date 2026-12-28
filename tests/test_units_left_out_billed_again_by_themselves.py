"""Units an insurer left out of a line on the patient, and the bill's second claim (C018 beside C017). Where that claim brings the ten
units left out, by themselves with 59, its answer is the answer to them: paid, the item closes; refused in part again, the money is
asked for once. Where it brings other lesions, it says nothing of the ten. Invented data, on the file store and the compact image."""
from __future__ import annotations

import pytest

from remitwatch.actions import apply_status
from tests.test_plan_rates import claim
from tests.test_short_payments_of_several_units import SHORT, on_patient
from tests.test_sizes_and_rates import sv
from tests.test_units_left_out_on_the_patient import kind, w          # noqa: F401  (fixtures)

TODAY = "2026-06-15"


def _again(units: int, allowed: str, paid: bool, mods: str = "59") -> str:
    """The bill's second claim: `units` more of 17003 with 59, `allowed` of them paid, or on the deductible."""
    charge, got = f"{units * 12}.00", allowed if paid else "0.00"
    off = f"{units * 12 - float(allowed):.2f}"
    line = sv("17003", charge, got, allowed, str(units), ("" if paid else f"CAS*PR*1*{allowed}~") + f"CAS*CO*45*{off}~", mods=mods)
    return claim(900, line, charge, got).replace("C017", "C018")


@pytest.mark.parametrize("paid", [True, False], ids=["paid", "on the deductible"])
def test_the_ten_left_out_billed_by_themselves_and_allowed_close_the_item(w, paid):
    w.remit([on_patient(900, 11, "5.00")], "20260515")
    w.run(today="2026-05-20")
    assert [(r["work_state"], r["shortfall_cents"]) for r in w.rows(SHORT)] == [("work_now", 5000)]
    w.remit([_again(10, "50.00", paid)], "20260601")
    w.run(today=TODAY)
    left = [(r["signal"], r["work_state"], r["shortfall_cents"], r["state_basis"]) for r in w.rows("work_state IN ('work_now', 'waiting')")]
    assert left == []


def test_the_ten_left_out_refused_again_are_asked_for_once(w):
    w.remit([on_patient(900, 11, "5.00")], "20260515")
    w.run(today="2026-05-20")
    fid = w.one(SHORT)["finding_id"]
    apply_status(w.store.conn, fid, "appealed", "Billing the ten again with 59", actor="Biller One", at="2026-05-21T15:00:00+00:00")
    w.store.conn.commit()
    w.remit([_again(10, "5.00", False)], "20260601")
    w.run(today=TODAY)
    left = [(r["finding_id"] == fid, r["work_state"], r["shortfall_cents"]) for r in w.rows("category='underpayment' AND status != 'resolved'")
            if r["work_state"] in ("work_now", "waiting")]
    assert left == [(True, "work_now", 4500)], [(r["title"], r["hint"]) for r in w.rows("category='underpayment'")]
