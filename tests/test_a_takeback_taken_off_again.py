"""
A takeback that EMA posted and a person took off again is still the payer's: that remittance is on file, and it withheld the money.

29 Dec 2026: a plan paid one surgery visit three times and withheld all three payments. EMA carried every payment and two of the withholdings; the
second one had been posted and taken off again under its own check number, so EMA showed the visit paid and RemitWatch closed the two takebacks as
"part of a correction": about $890 was on no list. The credit beside them asked to post the last withholding, which EMA already had, split over
two checks and three lines.

Now (once._not_taken_back, states.plb_unbooked): what EMA holds under the number of a remittance that withheld is read against that remittance, so the
takebacks are work, and the posting asked for is the one that was taken off. Money posted again under a number of its own stays a payment.
Invented data only, on the file store and the compact image.
"""
from __future__ import annotations

import datetime as dt
import sqlite3

import pytest

from remitwatch import states, story
from tests import ema_fixtures as F
from tests.test_guard_ci import items
from tests.test_guard_unposted_claims import _env, charge, kind, later, ln, load, pay, remit, run, world  # noqa: F401

VISIT = dt.date(2025, 10, 6)
CID, LINK, TODAY = F.claim_id(1), F.link_no(1), "2026-12-01"


def day(n: int) -> dt.date:
    return VISIT + dt.timedelta(days=n)


def _answer(store, trace: str, on: int, icn: str, paid: dict, freq: str = "1") -> None:
    charges = {"14040": 700, "17311": 500, "99213": 90}
    lines = [ln(code, charges[code], cents, [("CO", "45", charges[code] - cents - more), *([("PR", "3", more)] if more else [])] if cents else
                [("CO", "18", charges[code])], svc=VISIT.isoformat()) for code, (cents, more) in paid.items()]
    remit(store, trace=trace, paid_on=day(on).isoformat(), claims=[{"pcn": CID, "icn": icn, "freq": freq, "lines": lines}])


def _withhold(store, trace: str, on: int, *entries) -> None:
    """A remittance that pays another patient and withholds these amounts of the claim (insurer's claim number, dollars)."""
    remit(store, trace=trace, paid_on=day(on).isoformat(), plb=[("WO", f"{icn} {CID}", dollars) for icn, dollars in entries],
          claims=[{"pcn": F.claim_id(9), "last": "OTHERPATIENT", "lines": [ln("99212", 900, 800, [("CO", "45", 100)], svc=day(on).isoformat())]}])


def _paid_and_taken_three_times(store, lg, tmp_path, *, off_under: str | None, copay: int = 0) -> None:
    """Paid $700 (day 11), $780 (day 57) and $750 with a $30 copay (day 231); withheld $700 (day 69), $760 (day 158) and $750 (day 375, on two
    checks); day 338 called it a duplicate: $20 is left. EMA posted all of it, and on day 354 a person posted the $760 again under `off_under`."""
    _answer(store, "880000101", 11, "PC1", {"14040": (500, 0), "17311": (200, 0), "99213": (0, 0)})
    _answer(store, "880000102", 57, "PC2", {"14040": (520, 0), "17311": (200, 0), "99213": (60, 0)}, freq="7")
    _withhold(store, "880000103", 69, ("PC1", 700))
    _withhold(store, "880000104", 158, ("PC2", 690), ("PC2", 70))
    _answer(store, "880000105", 231, "PC3", {"14040": (520, 0), "17311": (200, 0), "99213": (30, 30)}, freq="7")
    _answer(store, "880000106", 338, "PC2", {"14040": (0, 0), "17311": (0, 0), "99213": (0, 0)})
    _withhold(store, "880000107", 375, ("PC3", 540))
    _withhold(store, "880000108", 375, ("PC3", 210))
    books = [("880000101", 14, {"14040": 500, "17311": 200}), ("880000102", 59, {"14040": 520, "17311": 200, "99213": 60}),
             ("880000104", 163, {"14040": -520, "17311": -200, "99213": -40}), ("880000105", 234, {"14040": 520, "17311": 200, "99213": 30}),
             *([(off_under, 354, {"14040": 520, "17311": 200, "99213": 40})] if off_under else []),
             ("880000103", 358, {"14040": -500, "17311": -200}), ("880000107", 378, {"14040": -340, "17311": -200}),
             ("880000108", 378, {"14040": -180, "99213": -30})]
    rows = [charge(LINK, "14040", 700, svc=VISIT, contractual=180), charge(LINK, "17311", 500, svc=VISIT, contractual=300),
            charge(LINK, "99213", 90, svc=VISIT, contractual=30)]
    rows += [pay(LINK, check, dollars, code, svc=VISIT, posted=day(on)) for check, on, lines in books for code, dollars in lines.items()]
    if copay:
        rows.append(F.production_row(payer="Patient", link=None, svc=VISIT, posted=day(240), cpt="99213", pat_paid=copay, reason="Payment"))
    load(store, lg, tmp_path, rows + [later(posted=day(400))], [F.ar_row(claim=CID, link=LINK, svc=VISIT, current=0, aging=day(400))])


def _page(store, f: dict) -> dict:
    store.conn.row_factory = sqlite3.Row
    got = story.explain(store.conn, f["finding_id"], today=TODAY)
    return (got.get("explain") or got)["next_step"]


OFF, ON_ITS_OWN, NEVER = "880000104", "HAND-7", None


@pytest.mark.parametrize("off_under,state", [(OFF, ("work_now", "fees")), (NEVER, ("work_now", "fees")), (ON_ITS_OWN, ("done", "takeback_netted"))])
def test_the_takebacks_are_work_unless_the_money_came_under_a_number_of_its_own(world, tmp_path, off_under, state):
    store, lg = world
    _paid_and_taken_three_times(store, lg, tmp_path, off_under=off_under)
    run(store, today=TODAY)
    takes = {r["procedure_code"]: (r["shortfall_cents"], r["work_state"], r["state_rule"]) for r in items(store, "TAKEBACK")}
    assert takes == {"14040": (52000, *state), "17311": (20000, *state)}


@pytest.mark.parametrize("off_under", [OFF, NEVER])
def test_the_page_asks_only_for_the_posting_that_was_taken_off(world, tmp_path, off_under):
    store, lg = world
    _paid_and_taken_three_times(store, lg, tmp_path, off_under=off_under)
    run(store, today=TODAY)
    for f in items(store, "TAKEBACK"):
        steps = [s for s in _page(store, f)["steps"] if "provider-level adjustment" in s]
        assert len(steps) == (2 if off_under else 0), steps
        for dollars, said in zip(("$690.00", "$70.00"), steps):
            assert f"took back {dollars} on {states.day(day(158).isoformat())}" in said
            assert "EMA had posted it under that check, and the posting was taken off again: post it again" in said


def test_the_credit_beside_them_names_that_posting_whole(world, tmp_path):
    """The credit is $30, on the visit's code alone; what was taken off is $760, of three services."""
    store, lg = world
    _paid_and_taken_three_times(store, lg, tmp_path, off_under=OFF, copay=30)
    run(store, today=TODAY)
    (f,) = items(store, "CREDIT_BALANCE")
    assert (f["work_state"], f["state_rule"], f["shortfall_cents"]) == ("work_now", "credit_unposted_takeback", 3000)
    took = f"takeback of $760.00 (835 of {states.day(day(158).isoformat())}, check ending 0104)"
    assert f["state_basis"].startswith("EMA shows a credit of $30.00 on this claim because the posting of ") and took in f["state_basis"]
    assert f["state_basis"].endswith("was taken off again: post the takeback again; nothing is owed back")
    assert "a takeback taken off again in EMA; nothing is owed back" in f["title"]
    step = _page(store, f)
    assert took in step["action"] and "on this claim again. EMA shows a credit of $30.00 because that posting was taken off." in step["action"]
    asked = [s for s in step["steps"] if s.startswith("Post $")]
    assert [s.split(" from ")[0] for s in sorted(asked)] == ["Post $690.00", "Post $70.00"], asked
    assert all("EMA had it there, and the posting was taken off again." in s and "Only $" not in s for s in asked)


def test_a_payment_withheld_again_on_its_own_remittance_is_no_posting_to_ask_for(world, tmp_path):
    """The second payer paid $40 of a $20 share, then sent one remittance that pays the $20 and withholds $20: no money moved, EMA has neither
    half, and its credit of $20 is that insurer's own money to ask for. (Its remittances give no day of service, as many second payers'.)"""
    store, lg = world
    sup, seen = "TESTGAP MEDICARE SUPPLEMENT", VISIT.isoformat()
    remit(store, trace="880000201", paid_on=day(11).isoformat(), payer="MEDICARE TEST REGION",
          claims=[{"pcn": CID, "lines": [ln("99213", 120, 80, [("CO", "45", 20), ("PR", "2", 20)], svc=seen)]}])
    for trace, on, paid, plb in (("880000202", 25, 40, ()), ("880000203", 50, 20, [("WO", f"SUP2 {CID}", 20)])):
        remit(store, trace=trace, paid_on=day(on).isoformat(), payer=sup, plb=plb,
              claims=[{"pcn": CID, "status": "2", "icn": f"S{on}", "lines": [ln("99213", 120, paid, [("OA", "23", 120 - paid)], svc=None)]}])
    load(store, lg, tmp_path, [
        charge(LINK, "99213", 120, svc=VISIT, primary="Medicare Test Region", contractual=20),
        pay(LINK, "880000201", 80, "99213", svc=VISIT, posted=day(12), payer="Medicare Test Region"),
        pay(LINK, "880000202", 40, "99213", svc=VISIT, posted=day(27), payer=sup),
        later(posted=day(400))], [F.ar_row(claim=CID, link=LINK, svc=VISIT, current=0, aging=day(400))])
    run(store, today=TODAY)
    (f,) = items(store, "CREDIT_BALANCE")
    assert (f["work_state"], f["state_rule"]) == ("done", "insurer_has_to_ask"), (f["work_state"], f["state_rule"], f["state_basis"])


def _books(plb, *, nets, paid=(), negs=()):
    """A claim's facts: withholdings (remittance, dollars), what EMA holds under each number, what the remittances paid it, EMA's takebacks."""
    return {"r835": {"plb": [{"reason": "WO", "cents": c * 100, "date": "2026-03-13", "payer": "P", "tk": tk, "trace": f"88000{tk}"} for tk, c in plb],
                     "bill_rows": [{"tk": tk, "paid": c * 100, "status": st} for tk, c, st in paid]},
            "ema": {"link_nets": [(check, key, c * 100) for check, key, c in nets], "pays": [],
                    "link_negs": [{"check": check, "trace_key": key, "posted": on, "cents": c * 100} for check, key, on, c in negs]}}


@pytest.mark.parametrize("name,fx,want", [
    ("split over two days and two lines under its own number", _books([("0001", 100)], nets=[("880000001", "", -100)],
                                                                      negs=[("880000001", "", "2026-04-01", -60), ("880000001", "", "2026-04-08", -40)]), []),
    ("two entries of one remittance, posted as one", _books([("0001", 70), ("0001", 30)], nets=[("880000001", "", -100)],
                                                            negs=[("880000001", "", "2026-04-01", -100)]), []),
    ("its number damaged in EMA, the remittance known", _books(
        [("0001", 100), ("0002", 100)], nets=[("8.8E+08", "0001", 0), ("880000002", "", -100)],
        negs=[("8.8E+08", "0001", "2026-04-01", -100), ("880000002", "", "2026-05-01", -100)]), [("0001", 10000, True)]),
    ("taken off again", _books([("0001", 100)], nets=[("880000001", "", 0)], negs=[("880000001", "", "2026-04-01", -100)]), [("0001", 10000, True)]),
    ("taken off again, though another takeback has its amount", _books(
        [("0001", 100), ("0002", 100)], nets=[("880000001", "", 0), ("880000002", "", -100)],
        negs=[("880000001", "", "2026-04-01", -100), ("880000002", "", "2026-05-01", -100)]), [("0001", 10000, True)]),
    ("taken off again beside what that remittance paid", _books([("0001", 100)], nets=[("880000001", "", 25)], paid=[("0001", 25, "1")],
                                                                negs=[("880000001", "", "2026-04-01", -100)]), [("0001", 10000, True)]),
    ("only part of it taken off: its amount is still there", _books([("0001", 100)], nets=[("880000001", "", -40)],
                                                                    negs=[("880000001", "", "2026-04-01", -100)]), []),
    ("paid and withheld on one remittance, neither posted", _books([("0001", 20)], nets=[], paid=[("0001", 20, "2")]), []),
    ("paid and withheld on one remittance, only the payment posted", _books([("0001", 20)], nets=[("880000001", "", 20)], paid=[("0001", 20, "2")]),
     [("0001", 2000, None)]),
    ("never posted", _books([("0001", 100)], nets=[]), [("0001", 10000, None)]),
    ("posted under another number, by its amount", _books([("0001", 100)], nets=[("HAND", "", -100)], negs=[("HAND", "", "2026-04-01", -100)]), []),
    ("beside a reversal of the claim: that reversal's postings are not its own", _books(
        [("0001", 20)], nets=[("880000001", "", -80)], paid=[("0001", -100, "22"), ("0001", 20, "1")],
        negs=[("880000001", "", "2026-04-01", -100)]), [("0001", 2000, None)]),
])
def test_what_ema_holds_under_the_remittances_own_number(name, fx, want):
    assert [(p["tk"], p["cents"], p.get("off")) for p in states.plb_unbooked(fx)] == want, name
