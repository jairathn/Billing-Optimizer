"""
A service a payer paid and took back is one item, and a payment it took back proves nothing (the review of release 3).

Two answers of the owner made this matter: short payments of 3 percent or more are listed (question 2), and Kentucky Medicaid
takebacks stay for 12 months (question 1). One visit could then be two or three items at once: the short payment, now "the whole
line is unpaid", beside its takeback; or a payment for each time the payer paid the service and took it back. And a new claim the
payer refused as a duplicate was closed as paid by the very payment the payer had taken back.

Invented data only, round amounts: a 99214 billed $240.00 that the plan usually allows $120.00 for.
"""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import actions, once, selfcheck as sc  # noqa: E402
from remitwatch.detect import Detector  # noqa: E402
from tests.review3.r3helpers import sv  # noqa: E402
from tests.test_audit_money_rules import audit, gaps  # noqa: E402
from tests.test_audit_more_takebacks import _answer_as  # noqa: E402
from tests.test_features import clean_visits  # noqa: E402
from tests.test_takebacks_and_recoveries import World  # noqa: E402

BILL, PCN, NEW = "CB0000300", "CB0000300C024", "CB0000300C031"
KY = dict(payer="KENTUCKY MEDICAID", payer_id="KYMCD")
ANTHEM = dict(payer="ANTHEM", payer_id="ANTHM")
CFI = {"KYMCD": "MC", "ANTHM": "12"}
BOTH = pytest.mark.parametrize("who", [KY, ANTHEM], ids=["kentucky medicaid", "anthem"])


@pytest.fixture(params=["file", "compact"])
def world(tmp_path, request):
    w = World(tmp_path, request.param)
    yield w
    w.store.close()


def usual(w: World, who: dict) -> None:
    w.remit(clean_visits(1, 25, "99214", "240.00", "120.00"), "20260301", **who)


def paid(pcn: str, amount: str, who: dict, ctl: str) -> str:
    line = sv("99214", "240.00", amount, 1, f"CAS*CO*45*{240 - float(amount):.2f}~", allowed=amount)
    return _answer_as(pcn, "1", "240.00", amount, line, CFI[who["payer_id"]], ctl=ctl)


def back(pcn: str, amount: str, who: dict, ctl: str) -> str:
    line = sv("99214", "-240.00", f"-{amount}", -1, f"CAS*CO*45*-{240 - float(amount):.2f}~")
    return _answer_as(pcn, "22", "-240.00", f"-{amount}", line, CFI[who["payer_id"]], ctl=ctl)


def refused(pcn: str, carc: str, who: dict, ctl: str) -> str:
    return _answer_as(pcn, "1", "240.00", "0.00", sv("99214", "240.00", "0.00", 1, f"CAS*CO*{carc}*240.00~"), CFI[who["payer_id"]], ctl=ctl)


def items(w: World, today: str) -> list[dict]:
    Detector(w.store, run_id=f"r{today}", today=today).run()
    got = [r for r in w.rows("COALESCE(stale, 0) = 0") if str(r["patient_control_number"] or "").startswith(BILL)]
    return [dict(r, ev=json.loads(r["evidence"])) for r in got]


def now(rows: list[dict]) -> list[tuple]:
    return sorted((r["signal"], r["shortfall_cents"]) for r in rows if r["work_state"] == "work_now")


def audited(w: World, today: str) -> list[tuple]:
    audit(w.store.conn, today)
    return [(lst, g["cents"]) for lst in sc.AUDIT_LISTS for g in gaps(w.store.conn, None, lst) if g["key"].startswith(BILL)]


def start(w: World, fid: str, at: str) -> None:
    actions.apply_status(w.store.conn, fid, "in_progress", "asked the payer", None, "Biller One", at=f"{at}T15:00:00+00:00")


# ----------------------------------------------------------------------------------------- short, then taken back whole
@BOTH
@pytest.mark.parametrize("amount", ["100.00", "115.00"])
def test_a_short_payment_taken_back_whole_is_the_takeback_alone(world, who, amount):
    """Paid short, then the payer took the whole payment back with no new answer: the money is the takeback's. The short
    payment's item, listed until then, leaves by its own named reason, never "the whole line is unpaid" beside it."""
    usual(world, who)
    world.remit([paid(PCN, amount, who, "CTLA")], "20260520", **who)
    (short,) = items(world, "2026-05-30")
    assert short["category"] == "underpayment" and short["work_state"] == "work_now"
    world.remit([back(PCN, amount, who, "CTLA")], "20260610", **who)
    cents = int(round(float(amount) * 100))
    for today in ("2026-06-20", "2026-06-30"):
        got = items(world, today)
        assert now(got) == [("TAKEBACK", cents)], got
    # the self-audit lists the service once too, at what the payer took
    assert audited(world, "2026-06-30") == [("listed", cents)]
    (tb,) = got
    assert short["finding_id"] in json.dumps(tb["ev"].get("folded")), "the item that left is named on the one that stays"


@BOTH
def test_the_short_payment_a_person_worked_stays_and_the_takeback_waits_under_it(world, who):
    usual(world, who)
    world.remit([paid(PCN, "100.00", who, "CTLA")], "20260520", **who)
    (short,) = items(world, "2026-05-30")
    start(world, short["finding_id"], "2026-05-31")
    world.remit([back(PCN, "100.00", who, "CTLA")], "20260610", **who)
    got = {r["signal"]: r for r in items(world, "2026-06-20")}
    assert got[short["signal"]]["status"] == "in_progress"
    assert (got["TAKEBACK"]["work_state"], got["TAKEBACK"]["state_rule"]) == ("waiting", "listed_under")
    assert "the item of the short payment somebody worked before it was taken back" in got["TAKEBACK"]["state_basis"]


# ------------------------------------------------------------------------------------------- paid and taken back twice
@BOTH
@pytest.mark.parametrize("pcn", [PCN, NEW], ids=["same claim number", "new claim number"])
@pytest.mark.parametrize("first, second", [("120.00", "120.00"), ("120.00", "100.00"), ("100.00", "120.00")])
def test_a_service_paid_and_taken_back_twice_is_one_item(world, who, pcn, first, second):
    """Paid (whole, or short), taken back, paid again, taken back again: the service is owed once. The item is the newest
    payment's and names the earlier one with its two days."""
    usual(world, who)
    world.remit([paid(PCN, first, who, "CTLA")], "20260520", **who)
    world.remit([back(PCN, first, who, "CTLA")], "20260610", **who)
    world.remit([paid(pcn, second, who, "CTLB")], "20260715", **who)
    world.remit([back(pcn, second, who, "CTLB")], "20260805", **who)
    (tb,) = items(world, "2026-08-10")
    cents = int(round(float(second) * 100))
    assert (tb["signal"], tb["work_state"], tb["shortfall_cents"], tb["payment_date"]) == ("TAKEBACK", "work_now", cents, "2026-08-05")
    (before,) = tb["ev"]["taken_back"]["before"]
    assert (before["date"], before["cents"]) == ("2026-06-10", int(round(float(first) * 100)))
    assert len(audited(world, "2026-08-10")) == 1


@BOTH
def test_both_payments_taken_by_a_recoupment_count_as_listed(world, who):
    """The same with the money held back from later checks (a recoupment naming the claim, no reversal): one item, and both
    payments are marked as worked on it, so neither is read as taken with nobody told."""
    usual(world, who)
    held = lambda ctl, amount: f"PLB*1777777772*20261231*WO:{ctl}*{amount}~"      # noqa: E731
    world.remit([paid(PCN, "100.00", who, "CTLA")], "20260520", **who)
    world.remit(clean_visits(50, 4, "99214", "240.00", "120.00"), "20260610", plb=held("CTLA", "100.00"), **who)
    world.remit([paid(NEW, "120.00", who, "CTLB")], "20260715", **who)
    world.remit(clean_visits(60, 4, "99214", "240.00", "120.00"), "20260805", plb=held("CTLB", "120.00"), **who)
    got = items(world, "2026-08-10")
    assert now(got) == [("TAKEBACK", 12000)], got
    assert [tuple(r) for r in world.store.conn.execute("SELECT taken_cents, listed FROM ledger_taken ORDER BY taken_cents")] == [(10000, 1), (12000, 1)]


@pytest.mark.parametrize("worked", [False, True])
def test_the_first_takebacks_item_hands_its_work_to_the_second(world, worked):
    """The first takeback was an item before the payer paid again and took that back too: it leaves by a named reason, and a
    person's note and status on it go with the service, never lost."""
    usual(world, KY)
    world.remit([paid(PCN, "120.00", KY, "CTLA")], "20260520", **KY)
    world.remit([back(PCN, "120.00", KY, "CTLA")], "20260610", **KY)
    (first,) = items(world, "2026-06-20")
    if worked:
        start(world, first["finding_id"], "2026-06-21")
    world.remit([paid(PCN, "120.00", KY, "CTLB")], "20260715", **KY)
    world.remit([back(PCN, "120.00", KY, "CTLB")], "20260805", **KY)
    listed = [r for r in items(world, "2026-08-10") if r["work_state"] in ("work_now", "waiting")]
    assert len(listed) == 1 and listed[0]["finding_id"] != first["finding_id"] and listed[0]["payment_date"] == "2026-08-05"
    assert first["finding_id"] in json.dumps(listed[0]["ev"].get("folded"))
    assert (listed[0]["status"] == "in_progress") is worked


def test_two_units_of_one_answer_keep_their_two_items(world):
    """One answer that paid the service on two lines, both taken back: two amounts of one payment, two items as before."""
    usual(world, KY)
    lines = sv("99214", "240.00", "120.00", 1, "CAS*CO*45*120.00~", allowed="120.00") + sv("99214", "240.00", "110.00", 1, "CAS*CO*45*130.00~", allowed="110.00")
    world.remit([_answer_as(PCN, "1", "480.00", "230.00", lines, "MC", ctl="CTLA")], "20260520", **KY)
    gone = sv("99214", "-240.00", "-120.00", -1, "CAS*CO*45*-120.00~") + sv("99214", "-240.00", "-110.00", -1, "CAS*CO*45*-130.00~")
    world.remit([_answer_as(PCN, "22", "-480.00", "-230.00", gone, "MC", ctl="CTLA")], "20260610", **KY)
    assert now(items(world, "2026-06-20")) == [("TAKEBACK", 11000), ("TAKEBACK", 12000)]


# --------------------------------------------------------------------- a payment taken back is no proof of anything
@pytest.mark.parametrize("carc", ["18", "97"])
@pytest.mark.parametrize("taken", [True, False], ids=["taken back", "still paid"])
def test_a_new_claims_refusal_is_not_closed_by_the_payment_taken_back(world, carc, taken):
    """The new claim the step asks for, refused as a duplicate (CO-18) or as bundled (CO-97): with the first payment taken back
    nobody paid the visit, so the refusal is work. While that payment stands the visit was paid, and nothing is open."""
    usual(world, KY)
    world.remit([paid(PCN, "120.00", KY, "CTLA")], "20260520", **KY)
    if taken:
        world.remit([back(PCN, "120.00", KY, "CTLA")], "20260610", **KY)
    world.remit([refused(NEW, carc, KY, "CTLB")], "20260915", **KY)
    got = items(world, "2026-10-20")
    open_ = [r for r in got if r["work_state"] in ("work_now", "waiting")]
    if taken:
        assert len(open_) == 1 and open_[0]["work_state"] == "work_now" and open_[0]["patient_control_number"] == NEW, got
        assert open_[0]["shortfall_cents"] == 12000
    else:
        assert open_ == [], got


@pytest.mark.parametrize("listed, stands", [(0, 0), (1, 12000), (2, 12000)])
def test_what_stands_of_a_payment_leaves_out_what_was_taken_and_is_worked_nowhere(world, listed, stands):
    """once._person_lines, the visits' own proof of payment: a recoupment no item carries takes the payment out. One listed as
    a takeback, or on the payer's denial, is worked there, so the payment still answers the service's other items."""
    usual(world, KY)
    world.remit([paid(PCN, "120.00", KY, "CTLA")], "20260520", **KY)
    items(world, "2026-06-20")
    (lk, ck) = world.store.conn.execute("SELECT line_key, claim_key FROM lines WHERE claim_key IN (SELECT claim_key FROM claims "
                                        "WHERE patient_control_number=?)", (PCN,)).fetchone()
    world.store.conn.execute("INSERT INTO ledger_taken (line_key, taken_cents, taken_on, standing_cents, listed) VALUES (?,?,?,?,?)",
                             (lk, 12000, "2026-06-10", 0, listed))
    got = once._person_lines(world.store.conn, {"claim_key": ck}, "2026-04-01", "2026-04-01")
    assert [x["paid"] for x in got if x["line_key"] == lk] == [stands]


# --------------------------------------------------------------- a balance the payer carried forward is not taken twice
BIG = "17311"


def big(sign: str = "") -> str:
    return sv(BIG, f"{sign}1200.00", f"{sign}640.00", -1 if sign else 1, f"CAS*CO*45*{sign}560.00~", allowed=None if sign else "640.00")


def carried(w: World, first: str, later: str = "640.00", ref: str = "OVERPAY 88") -> None:
    """A $640.00 service reversed on a remittance too small to hold the money, which carries the rest forward; a later
    remittance withholds `later` under the same reference, one no claim on file has."""
    w.remit(clean_visits(1, 25, BIG, "1200.00", "640.00"), "20260301", **KY)
    w.remit([_answer_as(PCN, "1", "1200.00", "640.00", big(), "MC", ctl="PC300B")], "20260520", **KY)
    w.remit([_answer_as(PCN, "22", "-1200.00", "-640.00", big("-"), "MC", ctl="PC300B")], "20260610",
            plb=f"PLB*1777777772*20261231*{first}:{ref}*-640.00~", **KY)
    w.remit(clean_visits(50, 12, "99214", "240.00", "120.00"), "20260617", plb=f"PLB*1777777772*20261231*WO:{ref}*{later}~", **KY)


def takebacks(w: World, today: str) -> list[tuple]:
    Detector(w.store, run_id=f"r{today}", today=today).run()
    return sorted(((r["shortfall_cents"], r["patient_control_number"], r["title"]) for r in w.rows("signal = 'TAKEBACK' AND COALESCE(stale, 0) = 0")),
                  key=lambda x: (x[0], x[1] or ""))


@pytest.mark.parametrize("first", ["FB", "WO"])
def test_a_balance_carried_forward_and_withheld_later_is_the_same_takeback(world, first):
    carried(world, first)
    ((cents, pcn, _title),) = takebacks(world, "2026-06-30")
    assert (cents, pcn) == (64000, PCN)


def test_only_what_is_past_the_balance_carried_forward_is_money_of_its_own(world):
    """$1,240.00 withheld where $640.00 had been carried forward: $600.00 of it is new, and the title says so."""
    carried(world, "FB", later="1240.00")
    lump, claim = takebacks(world, "2026-06-30")
    assert (claim[:2], lump[:2]) == ((64000, PCN), (60000, None))
    assert "$600.00 of it past the balance the payer had carried forward" in lump[2]


def test_another_payers_balance_recovers_nothing(world):
    """The balance is Kentucky Medicaid's; Anthem withholds under the same reference: its own money, all of it."""
    world.remit(clean_visits(1, 25, BIG, "1200.00", "640.00"), "20260301", **KY)
    world.remit([_answer_as(PCN, "1", "1200.00", "640.00", big(), "MC", ctl="PC300B")], "20260520", **KY)
    world.remit([_answer_as(PCN, "22", "-1200.00", "-640.00", big("-"), "MC", ctl="PC300B")], "20260610",
                plb="PLB*1777777772*20261231*FB:OVERPAY 88*-640.00~", **KY)
    world.remit(clean_visits(50, 12, "99214", "240.00", "120.00"), "20260617", plb="PLB*1777777772*20261231*WO:OVERPAY 88*640.00~", **ANTHEM)
    assert [t[:2] for t in takebacks(world, "2026-06-30")] == [(64000, None), (64000, PCN)]


def test_the_balances_are_read_in_date_order():
    """Detector._balances_recovered: a balance carried forward recovers only what comes after it, once, by payer and reference."""
    row = lambda ref, cents, day, who="A", tk="t", code="WO": (ref, cents, day, who, tk, code, who)     # noqa: E731
    got = lambda *rows: Detector._balances_recovered(list(rows), [r[0] for r in rows], set())            # noqa: E731
    before, after = row("R1", -60000, "2026-06-10", tk="t1", code="FB"), row("R1", 60000, "2026-06-17", tk="t2")
    assert got(after, before) == {("t2", "R1", 60000): 60000}
    assert got(before, row("R1", 60000, "2026-06-01", tk="t0")) == {}, "withheld before anything was carried forward"
    assert got(before, row("R2", 60000, "2026-06-17", tk="t2")) == {} and got(before, row("R1", 60000, "2026-06-17", who="B", tk="t2")) == {}
    assert got(before, after, row("R1", 60000, "2026-06-24", tk="t3")) == {("t2", "R1", 60000): 60000}, "the balance is used once"
    # a remittance that takes and carries forward itself: the entry that takes stays money of its own
    assert got(row("R1", 60000, "2026-06-10", tk="t1"), row("R1", -60000, "2026-06-10", tk="t1")) == {}
    # a reference naming a claim on file is the ledger's own (it is judged there), and a fee is no balance
    assert Detector._balances_recovered([before, after], ["R1", "R1"], {"R1"}) == {}
    assert got(row("R1", -60000, "2026-06-10", code="CS"), after) == {}
