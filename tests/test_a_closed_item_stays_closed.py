"""An item the analysis closed on its own proof stays closed while nothing new arrives (25 Dec 2026).

A plan with a price list of its own is asked for up to that price. The payer then took its short payment back and paid the
service again at that price, so the item closed by itself. The next analysis took the closed item for one a person had worked,
held it to the company's usual price again, and opened it; the one after that closed it. Two items went back and forth on every
run, each time with a new line in their history.

Everything here is invented: names, member numbers, provider ids, claim ids, contract classes and amounts. Each test runs on
both kinds of store: the server's file and the serverless image held in memory."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.test_plan_price import ANTHEM, SHORT, network  # noqa: E402
from tests.test_plan_rates import DR, NP2, NR, NR2, many, pcn, reversal, types, visit  # noqa: E402
from tests.test_short_payments_of_several_units import on_patient, several  # noqa: E402
from tests.test_sizes_and_rates import DOC, NP, World  # noqa: E402

FEP = dict(cls="FEDERAL EMPLOYEE PROGRAM")
CODE, CHARGE, USUAL, OWN, SHORTER = "17311", "1500.00", "660.00", "610.00", "560.00"
FIRST, SECOND, THIRD = "2026-06-10", "2026-06-20", "2026-06-21"


@pytest.fixture(params=["file", "compact"])
def w(request, tmp_path):
    world = World(tmp_path, request.param)
    types(world, (DOC, "127.80", DR, 1), (NP, "108.63", NR, 40), (NP2, "108.63", NR2, 70))
    # the company's usual price, and the lower one its federal plan's other payments agree on
    world.remit(network(CODE, CHARGE, USUAL) + [visit(300 + k, CODE, CHARGE, OWN, dos=f"202602{k + 1:02d}", **FEP) for k in range(3)],
                "20260301", **ANTHEM)
    world.remit([visit(901, CODE, CHARGE, SHORTER, dos="20260513", **FEP)], "20260601", **ANTHEM)
    yield world
    world.store.close()


def paid_again(w: World, at: str) -> None:
    """The plan takes its payment back and pays the service again at `at`."""
    w.remit([reversal(901, CODE, CHARGE, SHORTER, dos="20260513", **FEP), visit(901, CODE, CHARGE, at, dos="20260513", **FEP)], "20260615", **ANTHEM)


def story(w: World) -> tuple:
    """What the store says of the item, and how many lines its history has."""
    r = w.one(SHORT)
    n = w.store.query("SELECT COUNT(*) AS n FROM finding_events WHERE finding_id = ?", (r["finding_id"],))[0]["n"]
    d = w.store.query("SELECT COUNT(*) AS n FROM item_decisions WHERE finding_id = ?", (r["finding_id"],))[0]["n"]
    return r["status"], r["work_state"], r["expected_cents"], r["shortfall_cents"], r["recovered_cents"], n, d


def test_an_item_closed_at_its_plans_own_price_stays_closed_on_every_run_after(w):
    w.run(today=FIRST)
    r = w.one(SHORT)
    assert (r["patient_control_number"], r["status"], r["expected_cents"], r["shortfall_cents"]) == (pcn(901), "open", 61000, 5000), r["title"]
    paid_again(w, OWN)
    w.run(today=SECOND)
    closed = story(w)
    assert closed[:4] == ("resolved", "done", 61000, 5000) and w.one(SHORT)["auto_note"], closed
    for _ in range(3):
        w.run(today=THIRD)
        assert story(w) == closed


def test_an_item_the_plan_paid_short_again_stays_open_at_its_plans_own_price(w):
    """Paid again, and short again: the item stays on the list for the rest, on this run and the next."""
    w.run(today=FIRST)
    paid_again(w, "585.00")
    seen = []
    for day in (SECOND, THIRD, THIRD):
        w.run(today=day)
        rows = w.rows(SHORT)
        assert [r["status"] for r in rows] == ["open"], [(r["status"], r["title"]) for r in rows]
        seen.append((rows[0]["expected_cents"], rows[0]["shortfall_cents"]))
    assert seen == [(61000, 2500)] * 3, seen


@pytest.mark.parametrize("how", ["note", "sent", "someone paid it"])
def test_an_item_a_person_worked_keeps_the_price_it_asked_for(w, how):
    """The item asked for its plan's own price when the person worked it: $50.00 short, never $100.00 from the next run on."""
    w.run(today=FIRST)
    fid = w.one(SHORT)["finding_id"]
    with w.store.conn:
        w.store.conn.execute({"note": "UPDATE findings SET notes = 'asked the plan' WHERE finding_id = ?",
                              "sent": "UPDATE findings SET status = 'appealed', appealed_at = '2026-06-11T12:00:00+00:00' WHERE finding_id = ?",
                              "someone paid it": "UPDATE findings SET status = 'resolved', recovered_cents = 5000 WHERE finding_id = ?"}[how], (fid,))
    for day in ("2026-06-12", "2026-06-13"):
        w.run(today=day)
        r = w.one(SHORT)
        assert (r["finding_id"], r["expected_cents"], r["shortfall_cents"]) == (fid, 61000, 5000), r["title"]
        assert r["ev"]["plan_price_cents"] == 61000 and "its plan's own price $610.00" in r["title"], r["title"]


def test_an_item_worked_at_the_companys_price_keeps_that_one(w):
    """Worked before its plan's own price was read: the item keeps the amount the person sent."""
    w.run(today=FIRST)
    fid = w.one(SHORT)["finding_id"]
    with w.store.conn:
        w.store.conn.execute("""UPDATE findings SET status = 'appealed', appealed_at = '2026-06-11T12:00:00+00:00', expected_cents = 66000,
                                shortfall_cents = 10000, evidence = json_remove(evidence, '$.plan_price_cents') WHERE finding_id = ?""", (fid,))
    for day in ("2026-06-12", "2026-06-13"):
        w.run(today=day)
        assert (w.one(SHORT)["expected_cents"], w.one(SHORT)["shortfall_cents"]) == (66000, 10000)


@pytest.mark.parametrize("own,kept", [(70000, None), (66000, 66000)])
def test_a_price_on_file_at_or_above_the_usual_one_raises_nothing(w, own, kept):
    """The company's usual price has come down to the price the item was worked at, or below it: the item asks for the usual one. Where
    the two are equal its own price stays on file, so that the item is held to it when the usual price moves again."""
    w.run(today=FIRST)
    with w.store.conn:
        w.store.conn.execute(f"UPDATE findings SET notes = 'asked', evidence = json_set(evidence, '$.plan_price_cents', {own}) WHERE " + SHORT)
    for day in ("2026-06-12", "2026-06-13"):
        w.run(today=day)
        r = w.one(SHORT)
        assert (r["expected_cents"], r["shortfall_cents"], r["ev"].get("plan_price_cents")) == (66000, 10000, kept), r["title"]


def test_a_line_is_never_owed_more_than_it_was_billed_at():
    """$610.00 a unit: one unit billed at $600.00 is owed $600.00, two billed at $1,300.00 are owed $1,220.00, and a line whose charge is
    not on file is owed its units' price."""
    from remitwatch.plan_price import _owed
    assert [_owed(61000, n, {"charge_cents": c}) for n, c in ((1, 60000), (2, 130000), (2, 0), (2, None))] == [60000, 122000, 122000, 122000]


def test_a_line_billed_below_the_plans_own_price_asks_only_up_to_its_charge(w):
    """Billed at $600.00, below both the company's $660.00 and the plan's own $610.00, and paid $560.00: $40.00 short, before a person
    works it and after."""
    w.remit([visit(902, CODE, "600.00", SHORTER, dos="20260514", **FEP)], "20260601", **ANTHEM)
    for day in (FIRST, "2026-06-12"):
        w.run(today=day)
        r = w.one(SHORT + f" AND patient_control_number = '{pcn(902)}'")
        assert (r["expected_cents"], r["shortfall_cents"]) == (60000, 4000), (r["title"], r["ev"].get("plan_price_cents"))
        with w.store.conn:
            w.store.conn.execute("UPDATE findings SET notes = 'asked' WHERE finding_id = ?", (r["finding_id"],))


@pytest.mark.parametrize("kind", ["file", "compact"])
@pytest.mark.parametrize("each,due", [(12.00, 5200), (4.40, 5200)])
def test_a_worked_line_of_several_units_keeps_the_price_of_one(tmp_path, kind, each, due):
    """Thirteen units, one allowed at the traditional plan's own $4.00 and put on the patient: the twelve others are asked for at that
    price once a person has worked the item too, never at the insurer's usual $5.00 (nor at what the line was billed at)."""
    w = World(tmp_path, kind)
    types(w, (DOC, "100.00", DR, 1))
    own, cigna = dict(cls="TRADITIONAL INDEMNITY"), dict(payer="CIGNA HEALTHCARE", payer_id="CIGTEST")
    w.remit(many(100, 25, "17003", "12.00", "5.00", dos="20260110") + [several(130, 10, "50.00", dos="20260112"), several(131, 10, "50.00", dos="20260113")]
            + many(140, 4, "17003", "12.00", "4.00", dos="20260301", **own), "20260420", **cigna)
    w.remit([on_patient(900, 13, "4.00", dos="20260512", each=each, **own)], "20260601", **cigna)
    w.run(today="2026-06-15")
    first = w.one(SHORT)
    assert (first["expected_cents"], first["shortfall_cents"], first["ev"]["plan_price_cents"]) == (due, due - 400, 400), first["title"]
    with w.store.conn:
        w.store.conn.execute("UPDATE findings SET notes = 'asked the plan' WHERE finding_id = ?", (first["finding_id"],))
    for day in ("2026-06-16", "2026-06-17"):
        w.run(today=day)
        r = w.one(SHORT)
        assert (r["title"], r["expected_cents"], r["shortfall_cents"]) == (first["title"], due, due - 400), r["title"]
    w.store.close()


def test_a_closed_items_recovery_stays_on_the_record_when_the_plans_price_falls(w):
    """The plan's own price is read again on a closed item to hold it as it was closed, never to take it away: the money it brought in
    stays on the record."""
    w.run(today=FIRST)
    paid_again(w, OWN)
    w.run(today=SECOND)
    fid, got = w.one(SHORT)["finding_id"], w.one(SHORT)["recovered_cents"]
    # the federal plan's newest payments all sit at the amount first paid: were the item open, it would leave the list
    w.remit([visit(400 + k, CODE, CHARGE, SHORTER, dos=f"202606{k + 1:02d}", **FEP) for k in range(6)], "20260622", **ANTHEM)
    w.run(today="2026-06-25")
    rows = [r for r in w.rows(SHORT) if r["finding_id"] == fid]
    assert rows, "the closed item and the money it brought in left the record"
    assert rows[0]["status"] != "resolved" or rows[0]["recovered_cents"] == got
