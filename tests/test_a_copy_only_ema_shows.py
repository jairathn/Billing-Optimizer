"""A visit refused as a duplicate, where only EMA holds the refusal, and the visit it repeats was paid on another of EMA's claims.

The reading of 29 Dec 2026 (the owner's order to read every claim): a visit stood in Work now at $60.00 as "denied in EMA (OA-18: a duplicate)".
The same patient's same visit, at the same charge, was on another bill, and the same payer had paid its part of that one, $26.00, less than half
of the price: the rule that looks for a payment on another claim wants half of it. The refusal is right, and nothing is owed on the copy.

Every payer, patient, claim, amount and date here is invented. Each test runs on the server's store file and on the compact image.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from tests import ema_fixtures as F
from tests.test_detect_second_payer_more import W, _env  # noqa: F401  (_env: every step has to pass)
from tests.test_ema_wiring import adj, charge, pay

SVC, PAID, REFUSED = dt.date(2026, 3, 2), dt.date(2026, 3, 20), dt.date(2026, 4, 10)
BLUE, OTHER = "Blue Cross Test Plan", "Testcare Health"


@pytest.fixture(params=["file", "compact"])
def w(request, tmp_path, monkeypatch):
    x = W(request.param, tmp_path, monkeypatch)
    yield x
    x.close()


def _visit(link: int, code: str = "99213", amount: float = 145.78, patient: int = 2, **kw) -> dict:
    return charge(F.link_no(link), cpt=code, amount=amount, patient=patient, svc=SVC, primary=BLUE, payer=BLUE, **kw)


def _world(w, *, code: str = "99213", first: dict | None = None, paid: float = 26.0, by: str = BLUE, back: bool = False, reason: str = "OA-18") -> list[dict]:
    """The claim refused as a duplicate (link 9) and the other claim of that day (link 8, `first`: what is different about it)."""
    f = dict({"code": code, "amount": 145.78, "patient": 2}, **(first or {}))
    on = dict(cpt=f["code"], patient=f["patient"], svc=SVC, payer=by)
    rows = [_visit(8, f["code"], f["amount"], f["patient"], status="Resolved/Paid"),
            pay(F.link_no(8), F.check_no(801), paid, posted=PAID, **on), adj(F.link_no(8), "CO-45", 94.78, posted=PAID, contractual=True, **on)]
    if back:
        rows.append(pay(F.link_no(8), F.check_no(802), -paid, posted=PAID + dt.timedelta(days=9), **on))
    rows += [_visit(9, code, status="Resolved/Other"),
             adj(F.link_no(9), reason, 145.78, cpt=code, patient=2, svc=SVC, posted=REFUSED, payer=BLUE),
             # (a later day in the report, on another patient's claim)
             charge(F.link_no(99), cpt="99212", patient=3, svc=dt.date(2026, 5, 20), posted=dt.date(2026, 5, 22), status="Payment Pending")]
    w.load(rows)
    w.run("2026-05-25")
    return w.items("signal = 'EMA_DENIED'")


def test_the_refusal_of_a_visits_copy_is_no_work(w):
    got = _world(w)
    assert [(i["work_state"], i["state_rule"]) for i in got] == [("done", "copy_of_an_answered_claim")], [(i["title"], i["work_state"], i["state_basis"]) for i in got]
    said, ev = got[0]["state_basis"], json.loads(got[0]["evidence"])["copy_of"]
    assert "Anthem / BCBS processed 99213" in said and "paid $26.00 (EMA has $25.00 left beside it)" in said and len(said) <= 300 and "Mar 20, 2026" in said and "(OA-18)" in said and "nothing is owed on the copy" in said, said
    assert (ev["how"], ev["paid_cents"], ev["share_cents"], ev["charge_cents"], ev["by"]) == ("paid", 2600, 2500, 14578, "ema"), ev


@pytest.mark.parametrize("case", ["another patient", "another charge", "another code", "another payer", "taken back since", "a lesion's code", "another reason"])
def test_what_is_no_copy_of_a_paid_visit_stays_work(w, case):
    got = _world(w, **{"another patient": dict(first={"patient": 1}), "another charge": dict(first={"amount": 180.0}), "another code": dict(first={"code": "99212"}),
                       "another payer": dict(by=OTHER), "taken back since": dict(back=True), "a lesion's code": dict(code="17000"),
                       "another reason": dict(reason="CO-16")}[case])
    assert [i["work_state"] for i in got] == ["work_now"], [(i["title"], i["work_state"], i["state_rule"], i["state_basis"]) for i in got]
    assert "copy_of" not in json.loads(got[0]["evidence"]), got[0]["evidence"]
