"""A payment the payer took back in part, on a later check (a PLB entry WO, FB or J1 naming the claim). The payment still stands
for the rest, so nothing else shows that the service is now paid less than the payer usually pays: it is a takeback item at
what the service is short by. Most such takes recover a double payment, or a payment replaced by a new one: those leave
nothing short, and are counted with their dollars and the reason instead.

Every name, member number, claim id, payer claim number, trace, payer id and amount here is invented. Each test runs on both
kinds of store: the server's file and the serverless image held in memory (compact)."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import actions, appeals, detect, ema_reports as er, insights, once, selfcheck as sc, story  # noqa: E402
from remitwatch.detect import TAKEN_IN_PART_META  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.review3.r3helpers import clm, sv, visit_denied_line, visit_paid, visit_reversed  # noqa: E402
from tests.test_837_sends import clm837, send  # noqa: E402
from tests.test_features import claim as visit_claim, clean_visits, svc  # noqa: E402
from tests.test_fx_ledger import BILL, GAP, KY, OTHER, World, brief  # noqa: E402
from tests.test_states import (SALT_HEX, charge as ema_charge, item, later, ledger, line_key, ln, load, new_store, pay, remit, state)  # noqa: E402,F401

CLAIM = f"{BILL}C017"
OTHER_BILL = "CB0000777C017"        # another bill of the same patient
TODAY = "2026-09-20"
WHO = "DOE*JO****MI*W55500111"


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


@pytest.fixture
def w(tmp_path, kind):
    world = priced(World(tmp_path, kind))
    yield world
    world.store.close()


def priced(world, **payer):
    """The payer's usual amounts: a visit $120, a wart treatment $90, a slide $70, each on 25 clean visits."""
    for start, code, charge, allowed in ((1, "99214", "240.00", "120.00"), (40, "17110", "180.00", "90.00"), (80, "88305", "140.00", "70.00")):
        world.remit(clean_visits(start, 25, code, charge, allowed), "20260301", **payer)
    return world


def paid(allowed="120.00", pcn=CLAIM, ctl="PC300", code="99214", charge="240.00", share=0, status="1", who=WHO, mods="", units=1, dos="20260401",
         claim_cas=""):
    """One visit on a claim of its own: allowed `allowed`, `share` dollars of it the patient's coinsurance, the rest paid."""
    got, off = float(allowed) - share, float(charge) - float(allowed)
    cas = (f"CAS*CO*45*{off:.2f}~" if off else "") + (f"CAS*PR*2*{share:.2f}~" if share else "")
    return clm(pcn, status, charge, f"{got:.2f}", sv(code, charge, f"{got:.2f}", units, cas, dos, allowed=allowed, mods=mods), who, ctl, dos, claim_cas)


def take(world, dollars, day="20260803", reason="WO", claim=CLAIM, more=(), **payer):
    """A later check to other patients that names the claim: the payer took `dollars` of it back (below zero: gave it back)."""
    n = world.n + 900
    world.remit([visit_paid(f"CB0000{n}C017", "120.00", who=OTHER, payer_ctl=f"PC{n}", charge="240.00"), *more], day,
                plb=f"PLB*1777777772*20261231*{reason}:{claim}*{dollars}~", **payer)


def items(world, where="1=1"):
    return [dict(r, ev=json.loads(r["evidence"] or "{}")) for r in world.rows(f"signal='TAKEBACK' AND {where}")]


def one(world):
    got = items(world)
    assert len(got) == 1, brief(world.rows(f"patient_control_number LIKE '{BILL}%'"))
    return got[0]


def apart(world):
    """What the Data tab holds of takes on no item: {reason: [payments, cents]}."""
    return (world.meta(TAKEN_IN_PART_META) or {}).get("why") or {}


def listed_mark(world):
    return [tuple(r) for r in world.store.conn.execute("SELECT taken_cents, standing_cents, listed FROM ledger_taken WHERE standing_cents > 0 ORDER BY 1")]


# ================================================================================================================ listed
@pytest.mark.parametrize("reason", ["WO", "FB", "J1"])
def test_a_cut_of_a_single_service_is_a_takeback_item_at_what_is_short(w, reason):
    """$120 paid in April, $40 of it taken back in August: $80 is left of the $120 the payer usually allows."""
    w.remit([paid()], "20260415")
    take(w, "40.00", reason=reason)
    w.run("r1", today=TODAY)
    f = one(w)
    assert (f["shortfall_cents"], f["expected_cents"], f["work_state"], f["status"], f["category"]) == (4000, 4000, "work_now", "open", "fees"), f
    ev = f["ev"]
    assert {k: ev.get(k) for k in ("taken_part", "paid_cents", "taken_cents", "taken_on", "left_cents", "usual_cents")} == {
        "taken_part": True, "paid_cents": 12000, "taken_cents": 4000, "taken_on": "2026-08-03", "left_cents": 8000, "usual_cents": 12000}, ev
    assert ev["taken_back"]["date"] == "2026-08-03" and ev["taken_back"]["cents"] == 4000 and ev["taken_back"]["paid"]["date"] == "2026-04-15", ev
    assert ev["reason_code"] == reason and ev["reference"] == CLAIM and "claim_services" not in ev, ev
    assert f["title"].startswith("99214: Anthem / BCBS took back $40.00 of its $120.00 payment on 2026-08-03, which leaves $80.00 of the $120.00 it "
                                 "usually allows: find out why"), f["title"]
    assert f["payment_date"] == "2026-08-03" and f["appeal_deadline"] > "2026-08-03", "the window to dispute it runs from the day the money was taken"
    assert listed_mark(w) == [(4000, 8000, 1)] and not w.meta(TAKEN_IN_PART_META), (listed_mark(w), w.meta(TAKEN_IN_PART_META))
    # the next run says the same of it
    w.run("r2", today="2026-09-21")
    again = one(w)
    assert (again["finding_id"], again["shortfall_cents"], again["work_state"], again["title"]) == (f["finding_id"], 4000, "work_now", f["title"])


@pytest.mark.parametrize("says,cut", [("PC300A", "17110"), (f"PC300A {CLAIM}", "17110"), ("PC300B", "99214"), (CLAIM, "99214")],
                         ids=["the smaller claim's number", "its number and the claim id", "the larger claim's number", "the claim id alone"])
def test_the_payers_own_claim_number_says_which_claim_was_cut(w, says, cut):
    """A day's two services went out on two claims, which the payer numbers apart: $120 paid for the visit on one, $90 for the treatment on
    the other. A later check takes $25 back, an amount no payment has. Where it prints one claim's number, that one was cut; a claim
    id of ours names both, and the larger payment stands for them."""
    w.remit([paid("90.00", ctl="PC300A", code="17110", charge="180.00")], "20260415")
    w.remit([paid(ctl="PC300B")], "20260417")
    take(w, "25.00", claim=says)
    w.run("r1", today=TODAY)
    f = one(w)
    assert (f["procedure_code"], f["shortfall_cents"], f["ev"]["left_cents"]) == (cut, 2500, {"17110": 6500, "99214": 9500}[cut]), f


def test_the_patients_share_counts_as_paid(w):
    """The payer allowed its usual $120: $90 from it and $30 from the patient. It took back $40 of its $90."""
    w.remit([paid(share=30)], "20260415")
    take(w, "40.00")
    w.run("r1", today=TODAY)
    f = one(w)
    assert (f["shortfall_cents"], f["ev"]["paid_cents"], f["ev"]["left_cents"], f["ev"]["usual_cents"]) == (4000, 9000, 8000, 12000), f


def test_a_payment_already_short_asks_only_for_what_was_taken(w):
    """It paid $100 of its usual $120, then took back $40: the $20 is the underpayment's own item, the takeback asks for the $40."""
    w.remit([paid("100.00")], "20260415")
    take(w, "40.00")
    w.run("r1", today=TODAY)
    f = one(w)
    assert (f["shortfall_cents"], f["ev"]["left_cents"], f["work_state"]) == (4000, 6000, "work_now"), f
    short = w.rows(f"category='underpayment' AND patient_control_number='{CLAIM}'")
    assert [(r["shortfall_cents"], r["work_state"]) for r in short] == [(2000, "work_now")], brief(short)


@pytest.mark.parametrize("first,second,cut,asked", [("30.00", "90.00", "80.00", [("TAKEBACK", 8000)]),
                                                    ("90.00", "30.00", "80.00", [("TAKEBACK", 8000)]),
                                                    ("30.00", "80.00", "60.00", [("TAKEBACK", 6000), ("UNDERPAID_VS_OWN_RATE", 1000)])],
                         ids=["topped up in full", "the first one cut", "topped up in part"])
def test_a_short_payment_topped_up_and_then_cut_is_asked_for_once(w, first, second, cut, asked):
    """The payer paid a part, then the rest or most of it on a second remittance, and took back a part of one of the two. What it took
    is the takeback's item. The short payment's own asks only for what the two payments had left missing before that, and says what
    the payer paid, not what still stands of it."""
    w.remit([paid(first, ctl="PC301")], "20260405")
    w.remit([paid(second, ctl="PC302")], "20260410")
    take(w, cut)
    w.run("r1", today=TODAY)
    work = w.rows("work_state='work_now' AND service_date='2026-04-01' AND shortfall_cents > 0")
    assert sorted((f["signal"], f["shortfall_cents"]) for f in work) == asked, brief(work)
    said = w.rows("signal='UNDERPAID_VS_OWN_RATE' AND service_date='2026-04-01' AND payment_date='2026-04-10'")[0]["state_basis"]
    assert (f"had already paid this service ${first} on 2026-04-05; this payment is a second one (${second}). It took back ${cut} of its "
            "payments since. " + ("Before that, they paid the service in full" if len(asked) == 1 else
                                  "The rate is still $10.00 short of the expected $120.00")) in said, said


def test_a_short_payment_topped_up_recovers_what_still_stands_of_it(w):
    """The short payment closed on the $90 that came after it. The payer took $80 of that back since, so $10 of it is the recovery, and
    the takeback's item asks for the $80: no dollar is both recovered and asked for."""
    short = lambda: w.rows("signal='UNDERPAID_VS_OWN_RATE' AND service_date='2026-04-01' AND payment_date='2026-04-05'")[0]     # noqa: E731
    w.remit([paid("30.00", ctl="PC301")], "20260405")
    w.run("r1", today="2026-04-08")
    assert (short()["status"], short()["shortfall_cents"]) == ("open", 9000), short()
    w.remit([paid("90.00", ctl="PC302")], "20260410")
    w.run("r2", today="2026-04-12")
    assert (short()["status"], short()["recovered_cents"]) == ("resolved", 9000), short()
    take(w, "80.00")
    for run in ("r3", "r4"):
        w.run(run, today=TODAY)
        assert (short()["status"], short()["recovered_cents"]) == ("resolved", 1000), short()
        assert "paid $90.00 more on 2026-04-10" in short()["state_basis"], short()["state_basis"]
        assert "It took back $80.00 of its payments since." in short()["state_basis"], short()["state_basis"]
        assert one(w)["shortfall_cents"] == 8000


def test_a_service_paid_twice_and_cut_since_is_overpaid_by_what_still_stands(w):
    """The payer paid $80, then the whole $120, and took back $50: it still paid $30 more than the $120 it owes once, not $80 more.
    A commercial plan's own money (24 Dec 2026): it has to ask for the $30, so the item is done at that, on no list, the
    remittances' words its proof."""
    w.remit([paid("80.00", ctl="PC301")], "20260405")
    w.remit([paid("120.00", ctl="PC302")], "20260410")
    take(w, "50.00")
    w.run("r1", today=TODAY)
    f = w.rows("signal='UNDERPAID_VS_OWN_RATE' AND service_date='2026-04-01'")[0]
    assert items(w) == [], brief(w.rows("service_date='2026-04-01'"))
    assert (f["work_state"], f["state_rule"], f["shortfall_cents"]) == ("done", "insurer_has_to_ask", 3000), brief([f])
    assert "($30.00 too much)" in f["state_basis"] and "Nothing to send" in f["state_basis"], f["state_basis"]
    from remitwatch import states
    said = " ".join(x["text"] for x in states.state_of(w.store.conn, dict(f), today=TODAY)["evidence"] if x.get("kind") == "proof")
    assert "paid this line again on 2026-04-10 ($120.00)" in said, said
    assert ("it has now paid $150.00 (after the $50.00 it took back since) for a service it owes $120.00 once, a possible overpayment of $30.00"
            in said), said


def test_a_payment_above_the_usual_amount_asks_only_for_what_falls_below_it(w):
    """It paid $150 where it usually allows $120, then took back $40: $30 put the price right, and $10 of it is short."""
    w.remit([paid("150.00")], "20260415")
    take(w, "40.00")
    w.run("r1", today=TODAY)
    f = one(w)
    assert (f["shortfall_cents"], f["ev"]["taken_cents"], f["ev"]["left_cents"]) == (1000, 4000, 11000), f
    m = w.meta(TAKEN_IN_PART_META)
    assert m == {"claims": 1, "payments": 1, "cents": 3000, "why": {"still_paid": [1, 3000]}}, m


def three_services(slide="70.00", wart="90.00"):
    lines = (sv("99214", "240.00", "120.00", 1, "CAS*CO*45*120.00~", allowed="120.00", mods="25")
             + sv("17110", "180.00", wart, 1, f"CAS*CO*45*{180 - float(wart):.2f}~", allowed=wart)
             + sv("88305", "140.00", slide, 1, f"CAS*CO*45*{140 - float(slide):.2f}~", allowed=slide))
    return clm(CLAIM, "1", "560.00", f"{120 + float(wart) + float(slide):.2f}", lines, WHO, "PC300")


def test_a_claim_of_three_services_with_one_short_is_one_item(w):
    """The remittance names the claim, never the service. The three were paid their usual amounts, so $30 is short whichever it was:
    one item, on the claim's largest payment, that says the claim has three services."""
    w.remit([three_services()], "20260415")
    take(w, "30.00")
    w.run("r1", today=TODAY)
    f = one(w)
    assert (f["procedure_code"], f["shortfall_cents"], f["ev"]["left_cents"], f["ev"]["claim_services"]) == ("99214", 3000, 9000, 3), f
    assert not w.meta(TAKEN_IN_PART_META)


@pytest.mark.parametrize("slide,cents", [("100.00", None), ("85.00", 1500)])
def test_another_service_of_the_claim_paid_above_its_price_explains_the_take(w, slide, cents):
    """The slide was allowed $30 (or $15) above its usual $70: a take of $30 from the claim put that right, and nothing (or $15)
    of the claim is short, though the ledger counts the take on the visit."""
    w.remit([three_services(slide)], "20260415")
    take(w, "30.00")
    w.run("r1", today=TODAY)
    assert [f["shortfall_cents"] for f in items(w)] == ([cents] if cents else []), brief(items(w))
    assert apart(w) == {"still_paid": [1, 3000 - (cents or 0)]}, w.meta(TAKEN_IN_PART_META)


def test_two_takebacks_on_one_payment_are_one_item(w):
    """$20 taken in one check and $15 in the next: one service, one payment, one item at $35, dated on the newer check."""
    w.remit([paid()], "20260415")
    take(w, "20.00")
    w.run("r1", today="2026-08-10")
    first = one(w)
    assert (first["shortfall_cents"], first["ev"]["taken_on"]) == (2000, "2026-08-03"), first
    take(w, "15.00", day="20260817", reason="FB")
    w.run("r2", today=TODAY)
    f = one(w)
    assert (f["finding_id"], f["shortfall_cents"], f["ev"]["taken_cents"], f["ev"]["taken_on"], f["ev"]["left_cents"]) == \
        (first["finding_id"], 3500, 3500, "2026-08-17", 8500), f
    assert f["ev"]["reason_code"] == "FB/WO" and f["appeal_deadline"] > first["appeal_deadline"], f


def test_a_later_procedure_is_held_to_its_reduced_price(w):
    """Two wart treatments on one day: the payer pays the second at half, $45. Paid $45, then $20 of the claim taken back."""
    lines = (sv("17110", "180.00", "90.00", 1, "CAS*CO*45*90.00~", allowed="90.00")
             + sv("17110", "180.00", "45.00", 1, "CAS*CO*45*135.00~", allowed="45.00", mods="59"))
    w.remit([clm(CLAIM, "1", "360.00", "135.00", lines, WHO, "PC300")], "20260415")
    take(w, "45.00")                                # exactly the second one's payment: taken back whole
    take(w, "20.00", day="20260817")                # and $20 of the first
    w.run("r1", today=TODAY)
    got = sorted((f["shortfall_cents"], bool(f["ev"].get("taken_part")), f["ev"].get("usual_cents")) for f in items(w))
    assert sum(c for c, *_x in got) == 6500, got


def test_a_cut_of_a_later_procedure_is_measured_against_its_own_share(w):
    """The day's first wart treatment went to the patient's deductible, the second was paid at half, $45, and $20 of that was
    taken back: $25 is left of $45, never of the $90 a first one is worth."""
    lines = (sv("17110", "180.00", "0.00", 1, "CAS*CO*45*90.00~CAS*PR*1*90.00~", allowed="90.00")
             + sv("17110", "180.00", "45.00", 1, "CAS*CO*45*135.00~", allowed="45.00", mods="59"))
    w.remit([clm(CLAIM, "1", "360.00", "45.00", lines, WHO, "PC300")], "20260415")
    take(w, "20.00")
    w.run("r1", today=TODAY)
    f = one(w)
    assert (f["shortfall_cents"], f["ev"]["usual_cents"], f["ev"]["left_cents"], f["ev"].get("short_before_cents")) == (2000, 4500, 2500, None), f


def test_a_later_procedure_paid_in_full_then_cut_to_its_share_is_not_short(w):
    """Both wart treatments were paid in full, and the payer then took half of one back: its usual price for the second."""
    lines = (sv("17110", "180.00", "90.00", 1, "CAS*CO*45*90.00~", allowed="90.00")
             + sv("17110", "180.00", "90.00", 1, "CAS*CO*45*90.00~", allowed="90.00", mods="59"))
    w.remit([clm(CLAIM, "1", "360.00", "180.00", lines, WHO, "PC300")], "20260415")
    take(w, "45.00")
    w.run("r1", today=TODAY)
    assert items(w) == [] and apart(w) == {"still_paid": [1, 4500]}, (brief(items(w)), w.meta(TAKEN_IN_PART_META))


def with_the_cut(*lines, ctl="PC300", status="1"):
    """One Medicare Advantage answer: (code, charge, allowed, modifiers) each, the payer keeping its 2% cut (CO-253) of what it allows."""
    kept = [(code, charge, allowed, mods, round(allowed * 0.02, 2)) for code, charge, allowed, mods in lines]
    return clm(CLAIM, status, f"{sum(k[1] for k in kept):.2f}", f"{sum(k[2] - k[4] for k in kept):.2f}", "".join(
        sv(code, f"{charge:.2f}", f"{allowed - cut:.2f}", 1, f"CAS*CO*45*{charge - allowed:.2f}**253*{cut:.2f}~", allowed=f"{allowed:.2f}", mods=mods)
        for code, charge, allowed, mods, cut in kept), WHO, ctl)


@pytest.mark.parametrize("dollars,taken", [("70.00", {"88305": (6860, "2026-08-03")}), ("90.00", {"17110": (8820, "2026-08-03")}),
                                           ("68.60", {"88305": (6860, "2026-08-03")})], ids=["the slide", "the wart", "the payment itself"])
def test_a_takeback_of_a_payment_with_the_payers_own_cut_is_that_services(w, dollars, taken):
    """29 Dec 2026, four real claims: the payer took back what it had ALLOWED for one service, its payment and the 2% it had kept (CO-253). No
    payment of the claim is that amount, so the largest one was called cut in part: a visit nobody had touched, or $1.12 of it."""
    w.remit([with_the_cut(("99214", 240, 120, "25"), ("17110", 180, 90, ""), ("88305", 140, 70, ""))], "20260415")
    take(w, dollars)
    w.run("r1", today=TODAY)
    assert asked_for(w)[0] == taken, brief(items(w))
    assert not any(f["ev"].get("taken_part") for f in items(w)), brief(items(w))


def test_the_same_amount_for_two_services_says_nothing_of_which(w):
    """Two services allowed the same: the amount names neither, and what was taken is read as before (in part, off the largest payment)."""
    w.remit([with_the_cut(("99214", 240, 120, "25"), ("17110", 180, 90, ""), ("88305", 140, 90, ""))], "20260415")
    take(w, "90.00")
    w.run("r1", today=TODAY)
    assert {f["procedure_code"] for f in items(w)} == {"99214"}, brief(items(w))


@pytest.mark.parametrize("taken, cents", [(("40.00", "28.59"), 6859), (("40.00", "28.62"), 6862), (("30.01", "20.01", "19.96"), 6998)],
                         ids=["a cent under the payment", "two cents over it", "two cents under what it had allowed"])
def test_a_takeback_split_over_checks_is_that_services_though_the_cents_do_not_add_up(w, taken, cents):
    """1 Jan 2027, one real claim: the payer took a service's whole payment back in four pieces on four checks, and the pieces came to a cent less than
    it. No payment of the claim is that amount to the cent, so the largest one was called cut in part, and nothing said that the service was unpaid,
    three weeks before the last day to dispute it."""
    w.remit([with_the_cut(("99214", 240, 120, "25"), ("17110", 180, 90, ""), ("88305", 140, 70, ""))], "20260415")
    for i, dollars in enumerate(taken):
        take(w, dollars, day=f"202608{3 + 7 * i:02d}")
    w.run("r1", today=TODAY)
    assert asked_for(w)[0] == {"88305": (min(cents, 6860), f"2026-08-{3 + 7 * (len(taken) - 1):02d}")}, brief(items(w))
    assert not any(f["ev"].get("taken_part") for f in items(w)), brief(items(w))
    # (the cent or two it has left pays nothing)
    line, = w.rows("signal='TAKEBACK'")
    assert w.store.conn.execute("SELECT standing_cents FROM ledger_taken WHERE line_key = ?", (line["line_key"],)).fetchone()[0] == 0


def test_two_payments_a_cent_from_what_was_taken_say_nothing_of_which(w):
    """Two services paid within a cent of each other and of the amount taken: it names neither, and it is read as before."""
    w.remit([with_the_cut(("99214", 240, 120, "25"), ("17110", 180, 90, ""), ("88305", 140, 90, ""))], "20260415")
    take(w, "88.19")
    w.run("r1", today=TODAY)
    assert {f["procedure_code"] for f in items(w)} <= {"99214"}, brief(items(w))


def restated(code, charge, now, mods="", kept=0.0):
    """A service a later answer says was paid before, split as the payer sends it: the payment (CO-B13) on a line of its own, the rest beside it."""
    return (sv(code, f"{now:.2f}", "0.00", 1, f"CAS*CO*B13*{now:.2f}~", mods=mods)
            + sv(code, f"{charge - now:.2f}", "0.00", 1, f"CAS*CO*45*{charge - now:.2f}~", mods=mods))


@pytest.mark.parametrize("order", ["restated first", "taken first"])
def test_a_payment_the_payers_own_later_answer_lowered_is_the_one_it_took_from(w, order):
    """29 Dec 2026, $199.55 on one real claim: the payer refused the main procedure, paid the second in full, then paid the main one and halved
    the second, as it always does, and took the half back. The page said it had cut the main procedure, to dispute. Nothing is owed."""
    w.remit([clm(f"CB0000{800 + i}C017", "1", "600.00", "300.00", sv("17311", "600.00", "300.00", 1, "CAS*CO*45*300.00~", allowed="300.00"), payer_ctl=f"PM{i}")
             for i in range(25)], "20260301")
    w.remit([clm(CLAIM, "1", "780.00", "90.00", sv("17311", "600.00", "0.00", 1, "CAS*CO*97*600.00~")
                 + sv("17110", "180.00", "90.00", 1, "CAS*CO*45*90.00~", allowed="90.00", mods="79"), WHO, "PC300")], "20260415")
    main = sv("17311", "600.00", "300.00", 1, "CAS*CO*45*300.00~", allowed="300.00", mods="79")
    paid_now = lambda: w.remit([clm(CLAIM, "1", "780.00", "300.00", main + restated("17110", 180, 45, "79"), WHO, "PC301")], "20260610")      # noqa: E731
    if order == "restated first":
        paid_now()
        take(w, "45.00")
    else:
        take(w, "45.00", day="20260608")
        paid_now()
    w.run("r1", today=TODAY)
    assert items(w) == [], brief(items(w))
    assert apart(w) == {"still_paid": [1, 4500]}, w.meta(TAKEN_IN_PART_META)
    took = [tuple(r) for r in w.store.conn.execute("""SELECT l.procedure_code, t.taken_cents, t.standing_cents FROM ledger_taken t
                                                      JOIN lines l ON l.line_key = t.line_key""")]
    assert took == [("17110", 4500, 4500)], took


def test_a_payment_restated_as_it_was_names_nothing(w):
    """A later answer that repeats the payment says nothing of what was taken: the largest payment is read as cut, as before."""
    w.remit([of_claim(120, 90)], "20260415")
    w.remit([clm(CLAIM, "1", "420.00", "0.00", restated("99214", 240, 120, "25") + restated("17110", 180, 90), WHO, "PC301")], "20260610")
    take(w, "45.00")
    w.run("r1", today=TODAY)
    assert {f["procedure_code"]: f["shortfall_cents"] for f in items(w)} == {"99214": 4500}, brief(items(w))


def two_services(visit, wart, status="1"):
    """A visit and a wart treatment on one claim, allowed and paid at these whole dollars, or their reversal (claim status 22)."""
    sign = -1 if status == "22" else 1
    lines = "".join(sv(code, f"{sign * charge}.00", f"{sign * got}.00", sign, f"CAS*CO*45*{sign * (charge - got)}.00~",
                       allowed=f"{got}.00" if sign > 0 else None, mods=mods)
                    for code, charge, got, mods in (("99214", 240, visit, "25"), ("17110", 180, wart, "")))
    return clm(CLAIM, status, f"{sign * 420}.00", f"{sign * (visit + wart)}.00", lines, WHO, "PC300")


def test_a_withholding_that_cut_two_services_asks_for_what_the_claim_is_short(w):
    """The payer reversed the claim, paid both services more and withheld the $50 it had added (J1), so both stand at what they had
    first: the visit at $140, $20 above its usual $120, and the wart treatment at $60, $30 under its $90. The claim is $10 short."""
    w.remit([two_services(140, 60)], "20260415")
    w.remit([two_services(140, 60, "22"), two_services(160, 90)], "20260510", plb=f"PLB*1777777772*20261231*J1:{CLAIM}*50.00~")
    w.run("r1", today=TODAY)
    f = one(w)
    assert (f["procedure_code"], f["shortfall_cents"], f["ev"]["left_cents"], f["ev"]["over_elsewhere_cents"]) == ("17110", 1000, 6000, 2000), f
    assert apart(w) == {"still_paid": [2, 4000]}, w.meta(TAKEN_IN_PART_META)


def test_a_withholding_beyond_what_the_new_payment_added_is_one_takeback(w):
    """Paid $100, reversed and paid again at $120 with $45 withheld beside it (J1): the $20 it had added, then $25 more of it."""
    w.remit([paid("100.00")], "20260415")
    w.remit([visit_reversed(CLAIM, "100.00", who=WHO, payer_ctl="PC300", charge="240.00"), paid()], "20260510",
            plb=f"PLB*1777777772*20261231*J1:{CLAIM}*45.00~")
    w.run("r1", today=TODAY)
    f = one(w)
    assert (f["shortfall_cents"], f["ev"]["taken_cents"], f["ev"]["left_cents"], f["ev"]["taken_on"]) == (4500, 4500, 7500, "2026-05-10"), f
    assert not w.meta(TAKEN_IN_PART_META), w.meta(TAKEN_IN_PART_META)


# ============================================================================================================ nothing short
def test_a_double_payment_recovered_is_not_listed(w):
    """The claim was paid twice, and the payer took back half of one payment: $180 is left on a $120 service."""
    w.remit([paid()], "20260415")
    w.remit([paid(ctl="PC301")], "20260510")
    take(w, "60.00")
    w.run("r1", today=TODAY)
    assert items(w) == [] and apart(w) == {"still_paid": [1, 6000]}, (brief(items(w)), w.meta(TAKEN_IN_PART_META))
    assert [x[2] for x in listed_mark(w)] == [0], "no item carries it: the other items of the service read the payment at what is left"


def of_claim(*paid_lines, ctl="PC300"):
    """One answer to the claim: a visit, a wart treatment and a slide, as many as there are amounts, allowed and paid at these dollars."""
    services = (("99214", 240, "25"), ("17110", 180, ""), ("88305", 140, ""))[:len(paid_lines)]
    lines = "".join(sv(code, f"{charge}.00", f"{got}.00", 1, f"CAS*CO*45*{charge - got}.00~", allowed=f"{got}.00", mods=mods)
                    for (code, charge, mods), got in zip(services, paid_lines))
    return clm(CLAIM, "1", f"{sum(c for _p, c, _m in services)}.00", f"{sum(paid_lines)}.00", lines, WHO, ctl)


@pytest.mark.parametrize("first,second,cuts", [
    ((120, 90), (120, 90), [210]),
    ((120, 90, 70), (120, 90, 70), [280]),
    ((120, 90), (120, 90), [150, 60]),
    ((120, 90, 70), (120, 90, 70), [100, 100, 50]),
    ((100, 80), (120, 90), [180]),
    ((100, 80), (120, 90), [110, 70]),
], ids=["two services", "three services", "over two checks", "most of it, over three checks", "a payment replaced by a higher one",
        "a payment replaced by a higher one, over two checks"])
def test_a_claim_paid_twice_and_recovered_leaves_no_service_unpaid(w, first, second, cuts):
    """The payer paid every service of the claim twice, or paid the claim again at more, and took one of the two payments back, whole or
    most of it. The other pays every service, so nothing was taken that is still owed: no takeback item, whatever the amounts are."""
    w.remit([of_claim(*first, ctl="PC300")], "20260415")
    w.remit([of_claim(*second, ctl="PC301")], "20260510")
    for i, cut in enumerate(cuts):
        take(w, f"{cut}.00", day=f"202608{3 + i:02d}")
    w.run("r1", today=TODAY)
    assert items(w) == [], brief(items(w))
    left = {r[0]: r[1] for r in w.store.conn.execute("""SELECT l.procedure_code, SUM(l.paid_cents - COALESCE(k.taken_cents, 0)) FROM lines l
                JOIN claims c ON c.claim_key = l.claim_key LEFT JOIN ledger_taken k ON k.line_key = l.line_key
                WHERE c.patient_control_number = ? GROUP BY 1""", (CLAIM,))}
    owed = dict(zip(("99214", "17110", "88305"), (120, 90, 70)))
    assert all(cents >= owed[code] * 100 for code, cents in left.items()) and len(left) == len(first), ("a service was left short", left)
    asked = w.rows(f"patient_control_number='{CLAIM}' AND work_state='work_now' AND COALESCE(shortfall_cents, 0) > 0")
    assert asked == [], brief(asked)


@pytest.mark.parametrize("first,cuts,cents", [((120, 90), [210, 40], 4000), ((120, 90), [40, 210], 4000), ((120, 90), [210, 90], 9000),
                                              ((100, 80), [180, 40], 4000)],
                         ids=["more since", "more before", "a service since", "more than the payment replaced"])
def test_a_claim_paid_twice_with_more_than_one_payment_taken_asks_for_the_rest(w, first, cuts, cents):
    """One of the two payments came back whole, and the payer took more of the claim on another check: only that is short."""
    w.remit([of_claim(*first, ctl="PC300")], "20260415")
    w.remit([of_claim(120, 90, ctl="PC301")], "20260416")
    for i, cut in enumerate(cuts):
        take(w, f"{cut}.00", day=f"202608{3 + i:02d}")
    w.run("r1", today=TODAY)
    assert [f["shortfall_cents"] for f in items(w)] == [cents], brief(items(w))


@pytest.mark.parametrize("code,first,second,cut", [("17110", (100, 80), (120, 90), 150), ("99999", (100, 80), (120, 90), 150)],
                         ids=["its usual amount on file", "no usual amount on file"])
def test_a_service_paid_twice_beside_the_one_the_takeback_is_counted_on(w, code, first, second, cut):
    """The claim was paid $180, then paid again at $210, and the payer has taken $150 of the $180 back so far. The ledger counts it on
    the visit, the largest payment, which leaves the visit short on paper: the wart treatment beside it still stands paid twice, and
    that is what the $150 recovers. It is counted, never asked for."""
    swap = lambda text: text.replace("HC:17110", f"HC:{code}")     # noqa: E731
    w.remit([swap(of_claim(*first, ctl="PC300"))], "20260415")
    w.remit([swap(of_claim(*second, ctl="PC301"))], "20260510")
    take(w, f"{cut}.00")
    w.run("r1", today=TODAY)
    assert items(w) == [] and sum(v[1] for v in apart(w).values()) == sum(r[0] for r in listed_mark(w)) > 0, (brief(items(w)), apart(w), listed_mark(w))


def test_a_service_paid_in_two_parts_explains_nothing_of_the_takeback_beside_it(w):
    """The payer has no usual amount for the second service on file. It paid it $70, then $20 more: the rest of one payment, not a
    second one, so the $40 it took is asked for in full."""
    w.remit([of_claim(120, 70).replace("HC:17110", "HC:99999")], "20260415")
    w.remit([paid("20.00", ctl="PC301", code="99999", charge="180.00")], "20260510")
    take(w, "40.00")
    w.run("r1", today=TODAY)
    f = one(w)
    assert (f["procedure_code"], f["shortfall_cents"], f["ev"].get("over_elsewhere_cents")) == ("99214", 4000, None), f


def test_an_overpaid_service_explains_the_takebacks_of_the_claim_once(w):
    """The payer answered the claim on two remittances and withheld a part of each beside it (J1): $30 of the visit and $20 of the slide.
    It paid the wart treatment $40 more than its usual $90, which explains $40 of the $50 taken, not $40 of each."""
    j1 = lambda cents: f"PLB*1777777772*20261231*J1:{CLAIM}*{cents}.00~"      # noqa: E731
    w.remit([of_claim(120, 130, ctl="PC300")], "20260415", plb=j1(30))
    w.remit([paid("70.00", ctl="PC301", code="88305", charge="140.00")], "20260520", plb=j1(20))
    w.run("r1", today=TODAY)
    assert sorted(r[0] for r in listed_mark(w)) == [2000, 3000], listed_mark(w)
    assert [f["shortfall_cents"] for f in items(w)] == [1000] and apart(w) == {"still_paid": [2, 4000]}, (brief(items(w)), apart(w))


@pytest.mark.parametrize("ctl", ["PC301", "PC302", "PC303", "PC304"])
def test_a_slide_paid_whole_and_again_as_its_two_parts_is_counted_once(w, ctl):
    """The payer paid the slide $50 as one service, then $30 for its reading and $40 for the rest of it: $120 for a service it usually
    pays $70, so $50 of the $60 taken from the visit is explained, whichever of the three is read first."""
    slide = lambda got, mods: sv("88305", "140.00", f"{got}.00", 1, f"CAS*CO*45*{140 - got}.00~", allowed=f"{got}.00", mods=mods)     # noqa: E731
    w.remit([clm(CLAIM, "1", "380.00", "170.00", sv("99214", "240.00", "120.00", 1, "CAS*CO*45*120.00~", allowed="120.00") + slide(50, ""), WHO, "PC300")],
            "20260415")
    w.remit([clm(CLAIM, "1", "280.00", "70.00", slide(30, "26") + slide(40, "TC"), WHO, ctl)], "20260510")
    take(w, "60.00")
    w.run("r1", today=TODAY)
    f = one(w)
    assert (f["procedure_code"], f["shortfall_cents"], f["ev"]["over_elsewhere_cents"]) == ("99214", 1000, 5000), f


def test_a_claim_answered_in_two_parts_gives_back_the_part_the_takeback_names(w):
    """The payer answered the claim's visit on one remittance and its wart treatment and slide on another, and took back $160: the
    second answer, whole. The visit was not touched."""
    whole = of_claim(120, 90, 70)
    lines = whole.split("SVC*")
    head = lines[0]
    assert len(lines) == 4 and head.startswith("CLP*"), "the claim's own segments, then one block a service"
    w.remit([of_claim(120)], "20260415")
    w.remit([head.replace("*560.00*280.00*", "*320.00*160.00*").replace("PC300", "PC301") + "SVC*" + lines[2] + "SVC*" + lines[3]], "20260415")
    take(w, "160.00")
    w.run("r1", today=TODAY)
    assert sorted((f["procedure_code"], f["shortfall_cents"]) for f in items(w)) == [("17110", 9000), ("88305", 7000)], brief(items(w))


def asked_for(world):
    """{service: (what its takeback item asks for, the day the money was taken)}, and what the payer took of the claim in all."""
    took = world.store.conn.execute("SELECT COALESCE(SUM(taken_cents), 0) FROM ledger_taken").fetchone()[0]
    return {f["procedure_code"]: (f["shortfall_cents"], f["ev"]["taken_back"]["date"]) for f in items(world)}, took


@pytest.mark.parametrize("cuts", [
    [(70, {"88305": 70}), (90, {"17110": 90})],
    [(90, {"17110": 90}), (70, {"88305": 70})],
    [(120, {"99214": 120}), (90, {"17110": 90})],
    [(50, {"99214": 50}), (90, {"17110": 90})],
    [(90, {"17110": 90}), (50, {"99214": 50})],
    [(50, {"99214": 50}), (30, {"99214": 80})],
    [(70, {"88305": 70}), (210, {"99214": 120, "17110": 90})],
], ids=["70 then 90", "90 then 70", "120 then 90", "a part, then 90", "90, then a part", "a part, then more of it", "70 then two services"])
def test_a_claim_taken_from_on_two_checks_asks_for_each_service_once(w, cuts):
    """The payer took one service's payment back on one check and another's on the next. Each is asked for at what was taken of it and from
    the day of its own check, after either check: the second never moves the first to a service the payer left alone."""
    w.remit([of_claim(120, 90, 70)], "20260415")
    want, total = {}, 0
    for (cut, services), day in zip(cuts, ("2026-08-03", "2026-09-01")):
        take(w, f"{cut}.00", day=day.replace("-", ""))
        w.run("r" + day, today=TODAY)
        want.update({code: (dollars * 100, day) for code, dollars in services.items()})
        total += cut * 100
        assert asked_for(w) == (want, total), (day, brief(items(w)))
        assert sum(cents for cents, _day in want.values()) == total and not apart(w), apart(w)


@pytest.mark.parametrize("cut,services", [(160, {"17110": 90, "88305": 70}), (190, {"99214": 120, "88305": 70})])
def test_one_recoupment_for_two_services_is_never_put_on_the_third(w, cut, services):
    """The amount is two of the claim's payments added up: those two were taken back, whole, and the third stands."""
    w.remit([of_claim(120, 90, 70)], "20260415")
    take(w, f"{cut}.00")
    w.run("r1", today=TODAY)
    assert asked_for(w) == ({code: (dollars * 100, "2026-08-03") for code, dollars in services.items()}, cut * 100), brief(items(w))


@pytest.mark.parametrize("entries,services", [
    ([(120, "20260803", "WO"), (-50, "20260901", "WO")], {"99214": (70, "2026-08-03")}),
    ([(120, "20260803", "WO"), (-50, "20260901", "WO"), (90, "20260910", "WO")], {"99214": (70, "2026-08-03"), "17110": (90, "2026-09-10")}),
    ([(120, "20260803", "WO"), (-120, "20260901", "WO"), (90, "20260905", "WO"), (70, "20260910", "WO")],
     {"17110": (90, "2026-09-05"), "88305": (70, "2026-09-10")}),
    ([(120, "20260803", "WO"), (-70, "20260803", "FB"), (70, "20260901", "WO")], {"99214": (120, "2026-08-03")}),
    ([(280, "20260803", "WO"), (-280, "20260803", "FB"), (100, "20260810", "WO"), (100, "20260820", "WO"), (80, "20260901", "WO")],
     {"99214": (120, "2026-09-01"), "17110": (90, "2026-09-01"), "88305": (70, "2026-09-01")}),
], ids=["given back in part", "given back in part, then another", "given back, then two others", "carried in part and recovered", "recovered in three pieces"])
def test_what_the_payer_gave_back_comes_off_the_payment_it_was_taken_from(w, entries, services):
    """A recoupment given back or carried forward to a later check is undone where it was taken: what is left of it stays on the same
    service, whatever the payer takes of the others since."""
    w.remit([of_claim(120, 90, 70)], "20260415")
    for dollars, day, reason in entries:
        take(w, f"{dollars}.00", day=day, reason=reason)
    w.run("r1", today=TODAY)
    assert asked_for(w) == ({code: (dollars * 100, day) for code, (dollars, day) in services.items()}, sum(e[0] for e in entries) * 100), brief(items(w))


@pytest.mark.parametrize("cut,services", [(90, {"17110": (90, "2026-09-01")}), (30, {"17110": (30, "2026-09-01")})])
def test_a_recoupment_beside_its_own_reversal_stays_the_same_money_when_another_follows(w, cut, services):
    """The payer reversed the visit and named the $120 again as the money it withheld (WO), then took $90 or $30 more on a later check. The
    visit was taken back once: what the later check took is all that is added."""
    w.remit([of_claim(120, 90, 70)], "20260415")
    take(w, "120.00", more=(visit_reversed(CLAIM, "120.00", payer_ctl="PC300", charge="240.00", who=WHO).replace("HC:99214", "HC:99214:25"),))
    w.run("r1", today=TODAY)
    assert asked_for(w) == ({"99214": (12000, "2026-08-03")}, 0), brief(items(w))
    take(w, f"{cut}.00", day="20260901")
    w.run("r2", today=TODAY)
    services = {"99214": (120, "2026-08-03"), **services}
    assert asked_for(w) == ({code: (dollars * 100, day) for code, (dollars, day) in services.items()}, cut * 100), brief(items(w))
    assert not (w.meta(detect.REVERSALS_NOT_ON_FILE_META) or {}).get("cents"), w.meta(detect.REVERSALS_NOT_ON_FILE_META)


def test_a_reversals_own_recoupment_is_told_apart_from_another_on_the_same_check(w):
    """One remittance reversed the $120 visit, named that $120 as withheld, and withheld $90 more: the wart treatment's payment."""
    w.remit([of_claim(120, 90, 70)], "20260415")
    take(w, f"120.00*WO:{CLAIM}*90.00", more=(visit_reversed(CLAIM, "120.00", payer_ctl="PC300", charge="240.00", who=WHO),))
    w.run("r1", today=TODAY)
    assert asked_for(w) == ({"99214": (12000, "2026-08-03"), "17110": (9000, "2026-08-03")}, 9000), brief(items(w))


def test_of_two_equal_recoupments_on_one_check_its_reversal_tells_only_one(w):
    """One remittance reversed the $600 surgery, and withheld $600 twice for the claim: once for that reversal, once more of the $900 surgery.
    The second one took only a part, so it is listed on its own: it never leaves with the first."""
    w.remit([of_services("PC300", c14041=600, c13132=900)], "20260415")
    back = clm(CLAIM, "22", "-1200.00", "-600.00", sv("14041", "-1200.00", "-600.00", -1, "CAS*CO*45*-600.00~"), WHO, "PC300")
    take(w, f"600.00*WO:{CLAIM}*600.00", more=(back,))
    w.run("r1", today=TODAY)
    got = sorted((f["procedure_code"] or "", f["shortfall_cents"]) for f in items(w))
    assert got == [("", 60000), ("14041", 60000)], brief(items(w))


def test_a_recoupment_and_a_fee_naming_the_claim_are_read_as_one(w):
    """The payer took $120 back (WO) and $20 more as an adjustment (CS) that names the claim. No entry stands for the $20 alone, so the two are
    one $140: every dollar of it is asked for."""
    w.remit([of_claim(120, 90, 70)], "20260415")
    take(w, "120.00")
    take(w, "20.00", day="20260901", reason="CS")
    w.run("r1", today=TODAY)
    assert asked_for(w) == ({"99214": (12000, "2026-09-01"), "17110": (2000, "2026-08-03")}, 14000), brief(items(w))


def test_a_recoupment_never_takes_a_payment_made_after_it(w):
    """The $120 taken on August 3 was paid on a remittance that is not on file. The visit was paid $120 again on August 20 and $30 of that
    was taken in September: that $30 is asked for, and the $120 is counted as a takeback of a payment not on file."""
    take(w, "120.00")
    w.remit([paid()], "20260820")
    take(w, "30.00", day="20260901")
    w.run("r1", today=TODAY)
    assert asked_for(w) == ({"99214": (3000, "2026-09-01")}, 3000), brief(items(w))
    assert (w.meta(detect.REVERSALS_NOT_ON_FILE_META) or {}).get("cents") == 12000, w.meta(detect.REVERSALS_NOT_ON_FILE_META)


def test_a_recoupment_of_one_payments_amount_takes_the_one_the_claim_paid_twice(w):
    """Three answers to the claim paid $120 each: a repair once, and the visit twice. The payer took $120 back: the second payment of the
    visit, never the repair's only one."""
    w.remit([paid(ctl="PC300", code="99999")], "20260415")
    w.remit([paid(ctl="PC301")], "20260510")
    w.remit([paid(ctl="PC302")], "20260520")
    take(w, "120.00")
    w.run("r1", today=TODAY)
    assert asked_for(w) == ({}, 12000), brief(items(w))


def of_services(ctl, **services):
    """One answer to the claim: these codes, allowed and paid at these dollars, billed at twice that."""
    lines = "".join(sv(code[1:], f"{2 * got}.00", f"{got}.00", 1, f"CAS*CO*45*{got}.00~", allowed=f"{got}.00") for code, got in services.items())
    return clm(CLAIM, "1", f"{2 * sum(services.values())}.00", f"{sum(services.values())}.00", lines, WHO, ctl)


def test_two_payments_the_claim_made_twice_go_before_two_it_made_once(w):
    """$180 is the biopsy's $100 with the wart treatment's $80, and the visit's $120 with the slide's $60. A later answer paid the last two
    again, so those are the ones the payer took back, and every service stays paid."""
    w.remit([of_services("PC300", c99214=120, c11102=100, c17110=80, c88305=60)], "20260415")
    w.remit([of_services("PC301", c99214=120, c88305=60, c11900=50)], "20260510")
    take(w, "180.00")
    w.run("r1", today=TODAY)
    assert asked_for(w) == ({}, 18000), brief(items(w))


@pytest.mark.parametrize("more", [0, 350], ids=["now counted on two services", "the rest of the same service taken since"])
def test_a_large_recoupments_own_listing_leaves_once_its_services_carry_it(w, monkeypatch, more):
    """A recoupment of $500 or more that took only a part of a payment is listed on its own. Once all of it is whole payments, each a service's own
    item, that listing leaves by name: the same money is never asked for twice. It happens when the payer takes the rest of the
    service too, and to a listing an earlier release made because it looked for the largest payment alone."""
    w.remit([of_services("PC300", c17311=700, c14041=900, c13132=600)], "20260415")
    first, services = (550, {"14041": 90000}) if more else (1300, {"17311": 70000, "13132": 60000})
    take(w, f"{first}.00")
    with monkeypatch.context() as m:
        m.setattr(detect.Detector, "_adds_up", lambda *a: [])
        w.run("r1", today=TODAY)
    f = one(w)
    assert (f["line_key"], f["shortfall_cents"], f["work_state"]) == (None, first * 100, "work_now"), brief([f])
    if more:
        take(w, f"{more}.00", day="20260901")
    w.run("r2", today="2026-09-21")
    assert {r["procedure_code"]: r["shortfall_cents"] for r in items(w)} == services, brief(items(w))
    gone = w.store.conn.execute("SELECT rule FROM item_decisions WHERE kind = 'gone' AND finding_id = ?", (f["finding_id"],)).fetchall()
    assert [tuple(r) for r in gone] == [("detect:takeback_on_its_services",)], gone


@pytest.mark.parametrize("worked", [False, True], ids=["nobody worked it", "a person appealed it"])
def test_a_large_recoupment_the_payer_gave_back_leaves_by_that_name(w, worked):
    """The payer took $550 of the $900 surgery and gave all of it back on a later check. Nothing is withheld any more, so the recoupment's own
    listing leaves the list by that name. A person's work on it stays as they left it."""
    w.remit([of_services("PC300", c17311=700, c14041=900, c13132=600)], "20260415")
    take(w, "550.00")
    w.run("r1", today=TODAY)
    f = one(w)
    assert (f["line_key"], f["shortfall_cents"]) == (None, 55000), brief([f])
    if worked:
        actions.apply_status(w.store.conn, f["finding_id"], "appealed", "Disputed it by fax", None, "Biller One", at="2026-08-21T10:00:00")
        w.store.conn.commit()
    take(w, "-550.00", day="20260901")
    w.run("r2", today="2026-09-21")
    assert [(r["finding_id"], r["status"]) for r in items(w)] == ([(f["finding_id"], "appealed")] if worked else []), brief(items(w))
    counts = w.meta("ema:wiring")["counts"]
    assert (counts.get("takeback_given_back"), counts.get("takeback_given_back_cents")) == (1, 55000), counts
    if not worked:
        gone = w.store.conn.execute("SELECT rule FROM item_decisions WHERE kind = 'gone' AND finding_id = ?", (f["finding_id"],)).fetchall()
        assert [tuple(r) for r in gone] == [("detect:takeback_given_back",)], gone


def test_the_search_for_payments_that_add_up_stops_at_twelve():
    """A claim of thirteen services is not searched: its recoupment goes on what the claim paid again, then its largest payment."""
    lines = [{"line_key": f"k{i}", "claim_key": "c", "payment_date": "2026-04-15", "procedure_code": str(i)} for i in range(13)]
    left = {l["line_key"]: 10000 + 2 ** i for i, l in enumerate(lines)}
    two = left["k3"] + left["k7"]
    assert {l["line_key"] for l in detect.Detector._adds_up(lines[:12], left, two, set())} == {"k3", "k7"}
    assert detect.Detector._adds_up(lines, left, two, set()) == []
    assert detect.Detector._adds_up(lines, left, sum(left.values()), set()), "a whole answer needs no search"


@pytest.mark.parametrize("told", [True, False], ids=["with a recoupment of its own", "alone"])
def test_a_reversal_stays_on_its_item_beside_a_large_recoupment_of_the_claim(w, told):
    """The payer reversed the $700 surgery, naming the $700 again as the money it withheld or not, then took $550 of the $900 one on a later
    check. That $550 is a recoupment of $500 or more that took only a part, so it is listed on its own: once, on its own check. The
    $700 is on the surgery's item, never on a second listing and never on none."""
    w.remit([of_services("PC300", c17311=700, c14041=900, c13132=600)], "20260415")
    back = clm(CLAIM, "22", "-1400.00", "-700.00", sv("17311", "-1400.00", "-700.00", -1, "CAS*CO*45*-700.00~"), WHO, "PC300")
    if told:
        take(w, "700.00", more=(back,))
    else:
        w.remit([back], "20260803")
    take(w, "550.00", day="20260901")
    w.run("r1", today=TODAY)
    got = sorted((f["procedure_code"] or "", f["shortfall_cents"], f["payment_date"]) for f in items(w))
    assert got == [("", 55000, "2026-09-01"), ("17311", 70000, "2026-08-03")], brief(items(w))


def test_a_payment_cut_and_then_reversed_beside_a_large_recoupment_is_asked_for_once(w):
    """The payer took $550 of the $900 surgery, reversed the claim for the $350 left of it, then took $500 of the $700 one. Nothing is left of the
    first payment, so the surgery's own item asks for the $900. The last recoupment took only a part, so it is listed on its own:
    $1,400 in all."""
    w.remit([of_services("PC300", c17311=700, c14041=900, c13132=600)], "20260415")
    take(w, "550.00", day="20260701")
    w.remit([clm(CLAIM, "22", "-700.00", "-350.00", "", WHO, "PC300")], "20260803")
    take(w, "500.00", day="20260901")
    w.run("r1", today=TODAY)
    got = sorted((f["procedure_code"] or "", f["shortfall_cents"], f["payment_date"]) for f in items(w))
    assert got == [("", 50000, "2026-09-01"), ("14041", 90000, "2026-08-03")], brief(items(w))


def with_stains(world, *answers):
    """The payer's usual amounts for three slide stains ($900, $700 and $600, each on 25 clean visits: no code a later procedure's cut
    price applies to), and its answers to the claim."""
    for start, code, got in ((120, "88342", 900), (160, "88312", 700), (200, "88313", 600)):
        world.remit(clean_visits(start, 25, code, f"{2 * got}.00", f"{got}.00"), "20260301")
    for day, claim in answers:
        world.remit([claim], day)


def asked_in_all(world):
    """What each open takeback item on Work now asks for, in dollars: by its service, 'listing' for a recoupment listed on its own."""
    return sorted((f["procedure_code"] or "listing", f["shortfall_cents"] // 100) for f in items(world, "status = 'open' AND work_state = 'work_now'"))


@pytest.mark.parametrize("each_day", [True, False], ids=["a run after every check", "one run"])
@pytest.mark.parametrize("cuts, want", [
    ([(700, "20260817"), (550, "20260831")], [("88312", 700), ("listing", 550)]),
    ([(550, "20260817"), (700, "20260831")], [("88312", 700), ("listing", 550)]),
    ([(250, "20260803"), (700, "20260817")], [("88342", 250), ("88312", 700)]),
    ([(100, "20260803"), (600, "20260817"), (550, "20260831")], [("88313", 600), ("88342", 100), ("listing", 550)]),
    ([(550, "20260803"), (350, "20260831")], [("88342", 900)]),
    ([(100, "20260803"), (950, "20260831")], [("88342", 100), ("listing", 950)]),
    ([(950, "20260803"), (600, "20260831")], [("88313", 600), ("listing", 950)]),
    ([(950, "20260803"), (-950, "20260817"), (100, "20260831")], [("88342", 100)]),
    ([(250, "20260803"), (-250, "20260817"), (550, "20260831")], [("listing", 550)]),
], ids=["a whole one, then a part", "a part, then a whole one", "a small part, then a whole one", "three", "a part, then the rest", "a small part, then the rest and more",
        "more than one, then a whole one",
        "given back, then a small one", "a small one given back, then a part"])
def test_a_large_recoupments_listing_stands_for_what_it_took_and_no_other(w, cuts, want, each_day):
    """A recoupment of $500 or more that took only a part of a payment is listed on its own. What another check took of the claim is on the
    services' items: never on both, and never on none. The items ask for what the payer holds, to the dollar, whichever run reads it."""
    with_stains(w, ("20260415", of_services("PC300", c88342=900, c88312=700, c88313=600)))
    for dollars, day in cuts:
        take(w, f"{dollars}.00", day=day)
        if each_day:
            w.run(f"r{day}", today="2026-09-20")
    w.run("r1", today="2026-09-21")
    assert asked_in_all(w) == sorted(want), brief(items(w))
    assert sum(dollars for _s, dollars in want) == sum(dollars for dollars, _d in cuts) and apart(w) == {}, apart(w)


def test_a_listing_given_back_leaves_by_that_name_while_another_recoupment_stands(w):
    """The payer took $550 of the $900 stain, gave it back, and took $100 on a later check. The listing leaves because the money came back, not
    because an item carries it, and the $100 is the stain's own item."""
    with_stains(w, ("20260415", of_services("PC300", c88342=900, c88312=700)))
    take(w, "550.00", day="20260803")
    w.run("r1", today="2026-09-20")
    f = one(w)
    take(w, "-550.00", day="20260817")
    take(w, "100.00", day="20260831")
    w.run("r2", today="2026-09-21")
    assert asked_in_all(w) == [("88342", 100)], brief(items(w))
    gone = w.store.conn.execute("SELECT rule FROM item_decisions WHERE kind = 'gone' AND finding_id = ?", (f["finding_id"],)).fetchall()
    assert [tuple(r) for r in gone] == [("detect:takeback_given_back",)], gone


def test_a_small_part_given_back_leaves_as_given_back_where_a_larger_one_took_the_payment_since(w):
    """The payer took $250 of the $900 stain. Before the next run it gave that back and took $550 of the same payment. The first item is closed by
    the money that came back; the $550 is listed on its own."""
    with_stains(w, ("20260415", of_services("PC300", c88342=900)))
    take(w, "250.00", day="20260803")
    w.run("r1", today="2026-09-20")
    f = one(w)
    assert (f["procedure_code"], f["shortfall_cents"]) == ("88342", 25000), brief([f])
    take(w, "-250.00", day="20260817")
    take(w, "550.00", day="20260831")
    w.run("r2", today="2026-09-21")
    assert asked_in_all(w) == [("listing", 550)], brief(items(w))
    g = w.rows(f"finding_id='{f['finding_id']}'")[0]
    assert (g["work_state"], g["recovered_cents"], g["auto_note"][:33]) == ("done", 25000, "The payer gave the money back on "), brief([g])


@pytest.mark.parametrize("each_day", [True, False], ids=["a run after every check", "one run"])
@pytest.mark.parametrize("again, cuts, want", [
    ("20260510", [(550, "20260831"), (1600, "20260907")], []),
    ("20260810", [(550, "20260720"), (900, "20260817"), (550, "20260907")], []),
    ("20260810", [(600, "20260720"), (-100, "20260817"), (600, "20260831")], []),
    ("20260510", [(700, "20260720"), (700, "20260907")], []),
    ("20260510", [(700, "20260720"), (900, "20260817"), (600, "20260831"), (700, "20260907")], [("88312", 700)]),
    ("20260510", [(550, "20260803"), (2200, "20260831")], [("listing", 550)]),
], ids=["a part, then two services' amount", "a part before the second answer, then one service's amount", "one service, a little of it given back, then its amount again",
        "one service's amount twice", "the first answer in three pieces, then one service of the second",
        "a part, then a whole answer: $550 more than was paid twice"])
def test_a_claim_paid_twice_gives_up_its_first_answer_before_its_second(w, again, cuts, want, each_day):
    """The payer answered the claim twice in full, so it holds $2,200 too much, and took most of that back over several checks. A later check of one
    service's very amount is still the first answer's money, of which a part is gone already: the second answer stands, and no
    service is short."""
    services = dict(c88342=900, c88312=700, c88313=600)
    with_stains(w, ("20260415", of_services("PC300", **services)), (again, of_services("PC301", **services)))
    for dollars, day in cuts:
        take(w, f"{dollars}.00", day=day)
        if each_day:
            w.run(f"r{day}", today="2026-09-20")
    w.run("r1", today="2026-09-21")
    assert asked_in_all(w) == want, brief(items(w))


def test_a_service_paid_once_and_taken_back_at_its_amount_is_listed_beside_one_paid_twice(w):
    """The payer paid the $700 stain twice and the other two once, then took $600: the very amount it paid for the third. The amount says which service
    it took, so that one is listed; the $700 paid twice hides nothing."""
    with_stains(w, ("20260415", of_services("PC300", c88342=900, c88312=700, c88313=600)), ("20260510", of_services("PC301", c88312=700)))
    take(w, "600.00", day="20260803")
    w.run("r1", today="2026-09-20")
    assert asked_in_all(w) == [("88313", 600)], brief(items(w))


def test_a_further_payment_taken_back_at_its_own_amount_is_that_payment(w):
    """The payer paid $650 for the stain and $250 more on a later check, then took $250: the whole of its second payment. The two were never one payment
    made twice, so the $650 is left as it was paid. It is $250 short of the usual $900, and that is asked for once."""
    with_stains(w, ("20260415", of_services("PC300", c88342=650)), ("20260510", of_services("PC301", c88342=250)))
    take(w, "250.00", day="20260803")
    w.run("r1", today="2026-09-20")
    marks = w.store.conn.execute("SELECT l.paid_cents, t.taken_cents, t.standing_cents FROM ledger_taken t JOIN lines l ON l.line_key = t.line_key").fetchall()
    assert [tuple(r) for r in marks] == [(25000, 25000, 0)], [tuple(r) for r in marks]
    asked = [(f["signal"], f["shortfall_cents"]) for f in w.rows("status = 'open' AND work_state = 'work_now'")]
    assert asked == [("UNDERPAID_VS_OWN_RATE", 25000)], asked


def test_a_recoupment_of_a_payment_not_on_file_keeps_its_listing_beside_a_larger_one(w):
    """The payer withheld $500 for the claim before the first payment on file, then $550 of the $900 stain. Each is listed at its own amount."""
    take(w, "500.00", day="20260401")
    with_stains(w, ("20260415", of_services("PC300", c88342=900)))
    take(w, "550.00", day="20260831")
    w.run("r1", today="2026-09-20")
    assert asked_in_all(w) == [("listing", 500), ("listing", 550)], brief(items(w))


def test_where_a_claims_entries_are_read_as_one_its_listing_stands_for_the_claim(w):
    """The payer took $550 of the $900 stain (WO) and $20 more as an adjustment (CS) that names the claim: read as one $570. The listing carries the
    claim, so the stain has no item beside it for the same money."""
    with_stains(w, ("20260415", of_services("PC300", c88342=900, c88312=700)))
    take(w, "550.00", day="20260803")
    take(w, "20.00", day="20260831", reason="CS")
    w.run("r1", today="2026-09-20")
    assert asked_in_all(w) == [("listing", 550)] and listed_mark(w) == [(57000, 33000, 1)], (brief(items(w)), listed_mark(w))


def test_two_recoupments_of_one_payment_are_two_sums_and_each_is_named(w):
    """The payer took $250 of the $900 stain, then $550 more of it. The larger one is an item of its own. The first one's item asks for its $250,
    and every sentence that says what is left says what the other took: nobody reads $650 as what the payment has left."""
    with_stains(w, ("20260415", of_services("PC300", c88342=900)))
    take(w, "250.00")
    take(w, "550.00", day="20260831")
    w.run("r1", today="2026-09-20")
    assert asked_in_all(w) == [("88342", 250), ("listing", 550)], brief(items(w))
    assert "takeback_on_its_services" not in (w.meta("ema:wiring") or {}).get("counts", {}), "the larger one keeps its listing"
    f = items(w, "line_key IS NOT NULL")[0]
    ev = f["ev"]
    assert (ev["left_cents"], ev["on_a_listing_cents"], ev["allowed_cents"], ev.get("short_before_cents")) == (65000, 55000, 90000, None), ev
    t, lt = told(w, f=f), json.dumps(letter(w, f=f))
    for text in (f["title"], t["why"]):
        assert "leaves $650.00 of the $900.00 it usually allows, before the $550.00 it took besides (an item of its own)" in text, text
    assert "The payer took $550.00 more of this payment in a larger takeback, which is an item of its own" in t["steps"], t["steps"]
    assert "dispute it: $250.00 is missing" in t["action"], t["action"]
    assert "leaves $650.00 allowed for the service (before a further $550.00 withheld from the same payment in another recoupment)" in lt, lt
    assert "$650.00 (before a further $550.00" in lt, lt
    # the payer pays $300 of it again: the first takeback's $250 came back
    w.remit([of_services("PC301", c88342=300)], "20260910")
    w.run("r2", today="2026-09-21")
    g = items(w, "line_key IS NOT NULL")[0]
    assert (g["finding_id"], g["work_state"], g["recovered_cents"]) == (f["finding_id"], "done", 25000), brief(items(w))


def test_a_large_recoupment_of_a_service_still_paid_is_settled_beside_a_service_that_is_not(w):
    """The $900 stain was paid twice, the $700 one once. The payer took the $700, then $550 of the second $900. The stain is still paid once in
    full, so that recoupment returned a duplicate and is done with that proof. The other service left unpaid is its own item, and no
    reason to keep the first one open."""
    with_stains(w, ("20260415", of_services("PC300", c88342=900, c88312=700)), ("20260510", of_services("PC301", c88342=900)))
    take(w, "700.00")
    take(w, "550.00", day="20260831")
    w.run("r1", today="2026-09-20")
    assert asked_in_all(w) == [("88312", 700)], brief(items(w))
    listing = items(w, "line_key IS NULL")[0]
    assert (listing["shortfall_cents"], listing["work_state"], listing["state_rule"]) == (55000, "done", once.NETTED_RULE), brief([listing])


def test_a_payment_no_item_carries_is_not_marked_as_listed_by_another_recoupment(w):
    """The visit was paid twice and one of the two taken back: nothing to list. The $550 listing of the stain says nothing of it, so the ledger
    does not call it listed: no item of the visit is read as answered by a payment the payer has taken back."""
    with_stains(w, ("20260415", of_services("PC300", c88342=900, c99214=120)), ("20260510", of_services("PC301", c99214=120)))
    take(w, "120.00", day="20260803")
    take(w, "550.00", day="20260831")
    w.run("r1", today="2026-09-20")
    assert asked_in_all(w) == [("listing", 550)], brief(items(w))
    marks = w.store.conn.execute("SELECT taken_cents, standing_cents, listed FROM ledger_taken ORDER BY 1").fetchall()
    assert [tuple(r) for r in marks] == [(12000, 0, 0), (55000, 35000, 1)], [tuple(r) for r in marks]


@pytest.mark.parametrize("worked", [False, True], ids=["nobody worked it", "a person appealed it"])
def test_an_item_whose_takeback_is_now_counted_on_another_payment_leaves_by_that_name(w, monkeypatch, worked):
    """An earlier release put every recoupment on the claim's largest payment, so its item names the visit where the $160 was the wart
    treatment and the slide. It leaves by that name, with its dollars, and the two services' own items carry the $160: never kept
    beside them as one that disappeared for no reason. One a person is working stays theirs, as they left it."""
    w.remit([of_claim(120, 90, 70)], "20260415")
    take(w, "160.00")
    with monkeypatch.context() as m:
        m.setattr(detect.Detector, "_adds_up", lambda *a: [])
        w.run("r1", today=TODAY)
    before = {f["procedure_code"]: f for f in items(w)}
    assert {code: f["shortfall_cents"] for code, f in before.items()} == {"99214": 12000, "17110": 4000}, "as the earlier release listed it"
    visit = before["99214"]["finding_id"]
    if worked:
        actions.apply_status(w.store.conn, visit, "appealed", "Disputed it by fax", None, "Biller One", at="2026-08-21T10:00:00")
        w.store.conn.commit()
    w.run("r2", today="2026-09-21")
    now = {f["procedure_code"]: f["shortfall_cents"] for f in items(w, f"finding_id <> '{visit}'")}
    assert now == {"17110": 9000, "88305": 7000}, brief(items(w))
    row = w.rows(f"finding_id='{visit}'")
    if worked:
        assert [(r["status"], r["notes"], r["shortfall_cents"]) for r in row] == [("appealed", "Disputed it by fax", 12000)], brief(row)
        return
    assert row == [], brief(row)
    gone = w.store.conn.execute("SELECT rule FROM item_decisions WHERE kind = 'gone' AND finding_id = ?", (visit,)).fetchall()
    assert [tuple(r) for r in gone] == [("detect:takeback_on_another_payment",)], gone
    counts = (w.meta("ema:wiring") or {}).get("counts") or {}
    assert (counts.get("takeback_on_another_payment"), counts.get("takeback_on_another_payment_cents")) == (1, 12000), counts


@pytest.mark.parametrize("worked", [False, True], ids=["nobody worked it", "a person appealed it"])
def test_a_duplicate_of_a_payment_that_stands_again_leaves_by_name(w, worked):
    """The payer paid the visit, took all of it back, and refused the claim sent again as a duplicate: the refusal is an item. Then it gave the money
    back, so the refusal repeats a payment that stands: nothing is owed on it. It leaves by that name, never as one that
    disappeared for no reason. One a person is working stays theirs."""
    w.remit([paid()], "20260415")
    take(w, "120.00", day="20260803")
    w.remit([visit_denied_line(CLAIM, carc="18", payer_ctl="PC301", charge="240.00", dos="20260401", who=WHO)], "20260810")
    w.run("r1", today=TODAY)
    refused = [f for f in w.rows("signal='DENIED_DUPLICATE_UNPAID'")]
    assert len(refused) == 1, brief(w.rows(f"patient_control_number = '{CLAIM}'"))
    fid = refused[0]["finding_id"]
    if worked:
        actions.apply_status(w.store.conn, fid, "appealed", "Disputed it by fax", None, "Biller One", at="2026-09-20T10:00:00")
        w.store.conn.commit()
    take(w, "-120.00", day="20260831")
    w.run("r2", today="2026-09-21")
    row = w.rows(f"finding_id='{fid}'")
    if worked:
        assert [(r["status"], r["notes"]) for r in row] == [("appealed", "Disputed it by fax")], brief(row)
        return
    assert row == [], brief(row)
    gone = w.store.conn.execute("SELECT rule FROM item_decisions WHERE kind = 'gone' AND finding_id = ?", (fid,)).fetchall()
    assert [tuple(r) for r in gone] == [("detect:duplicate_of_a_payment",)], gone
    last = json.loads(w.store.conn.execute("SELECT checks FROM selfcheck_runs WHERE run_id = 'r2'").fetchone()[0])
    assert (last["vanished"], last["left_record"]) == ("ok", "ok"), last


def test_a_second_item_an_earlier_release_kept_for_one_takeback_leaves_with_the_money_given_back(w, monkeypatch):
    """The payer took $70, then $50 more: the slide's amount, then the visit's. An earlier release listed the slide, then the visit for the $120, and
    kept both. The payer then gave the $120 back. The visit's item closes with that money. The slide's asks for money that is back
    already, so it leaves by its name and records no second recovery."""
    w.remit([of_claim(120, 90, 70)], "20260415")
    take(w, "70.00", day="20260803")
    w.run("r1", today=TODAY)
    take(w, "50.00", day="20260817")
    with monkeypatch.context() as m:
        m.setattr(detect.Detector, "_given_back", lambda *a: None)
        w.run("r2", today=TODAY)
    before = {f["procedure_code"]: f for f in items(w, "status = 'open'")}
    assert {code: f["shortfall_cents"] for code, f in before.items()} == {"88305": 7000, "99214": 12000}, "as the earlier release left them"
    take(w, "-120.00", day="20260831")
    for run in ("r3", "r4"):
        w.run(run, today="2026-09-21")
        got = [(f["procedure_code"], f["status"], f["recovered_cents"]) for f in items(w)]
        assert got == [("99214", "resolved", 12000)], brief(items(w))
    gone = w.store.conn.execute("SELECT rule FROM item_decisions WHERE kind = 'gone' AND finding_id = ?", (before["88305"]["finding_id"],)).fetchall()
    assert [tuple(r) for r in gone] == [("detect:takeback_on_another_payment",)], gone


@pytest.mark.parametrize("back, since, left", [
    ("-70.00", None, []), ("-70.00", "120.00", [("99214", 12000)]), ("-50.00", None, [("88305", 2000)]),
], ids=["all of it", "all of it, and the visit taken since", "a part of it"])
def test_a_takeback_an_older_remittance_had_given_back_already_is_not_asked_for(w, back, since, left):
    """The payer took the slide's $70 on August 17. A remittance of August 3, read later, shows it had added money for the claim before that. What it added
    is not withheld: with all $70 of it the item leaves by name, and no recovery is recorded for money that was never short."""
    w.remit([of_claim(120, 90, 70)], "20260415")
    take(w, "70.00", day="20260817", claim="PC300")
    w.run("r1", today=TODAY)
    f = one(w)
    assert (f["procedure_code"], f["shortfall_cents"]) == ("88305", 7000), brief([f])
    take(w, back, day="20260803")
    if since:
        take(w, since, day="20260824")
    for run in ("r2", "r3"):
        w.run(run, today="2026-09-21")
        assert [(g["procedure_code"], g["shortfall_cents"]) for g in items(w)] == left, brief(items(w))
    gone = w.store.conn.execute("SELECT rule FROM item_decisions WHERE kind = 'gone' AND finding_id = ?", (f["finding_id"],)).fetchall()
    assert [tuple(r) for r in gone] == ([] if left == [("88305", 2000)] else [("detect:takeback_given_back",)]), gone


def test_a_takeback_is_called_given_back_only_where_the_claims_own_entries_say_so(w):
    """The same item where some of what the payer withheld for the claim is on no payment on file: that may be this money, so nothing says it came
    back. Nor does an entry that gave money back for another claim."""
    w.remit([of_claim(120, 90, 70)], "20260415")
    take(w, "70.00", day="20260817")
    w.run("r1", today=TODAY)
    f = one(w)
    was = {"line_key": f["line_key"], "shortfall_cents": 7000, "title": f["title"], "severity": f["severity"], "evidence": f["ev"]}
    take(w, "-70.00", day="20260803")
    det = w.run("r2", today="2026-09-21")
    assert det.retired[f["finding_id"]] == "takeback_given_back", det.retired
    by = next(k for k in det.plb_sent if k[0] == CLAIM)
    ours, theirs = det.plb_sent, {("CB0000999C017", by[1]): det.plb_sent[by]}
    for unapplied, back, want in ((6000, ours, {}), (0, theirs, {}), (0, ours, {f["finding_id"]: "takeback_given_back"})):
        det.retired.clear()
        det.plb_unapplied, det.plb_sent = {by: unapplied}, back
        det._given_back({f["finding_id"]: was}, set())
        assert dict(det.retired) == want, (unapplied, sorted(back), det.retired)


@pytest.mark.parametrize("state", ["done", "expired", "work_now"])
def test_an_item_that_asked_for_nothing_leaves_by_name_when_its_takeback_is_on_no_payment(w, state):
    """The $70 was taken before any payment of the claim on file: it is money the Data tab counts among the takebacks of payments not on
    file. An earlier release put it on the slide's payment. That item, done or past every date, leaves by that name. One that is
    still work stays on the list: a person looks."""
    w.remit([of_claim(120, 90, 70)], "20260415")
    take(w, "70.00", day="20260817")
    w.run("r1", today=TODAY)
    f = one(w)
    assert (f["procedure_code"], f["shortfall_cents"], f["work_state"]) == ("88305", 7000, "work_now"), brief([f])
    w.store.conn.execute("UPDATE findings SET work_state = ? WHERE finding_id = ?", (state, f["finding_id"]))
    for table in ("plb", "transactions"):
        w.store.conn.execute(f"UPDATE {table} SET payment_date = '2026-03-02' WHERE payment_date = '2026-08-17'")
    w.store.conn.commit()
    w.run("r2", today="2026-09-21")
    gone = w.store.conn.execute("SELECT rule FROM item_decisions WHERE kind = 'gone' AND finding_id = ?", (f["finding_id"],)).fetchall()
    last = json.loads(w.store.conn.execute("SELECT checks FROM selfcheck_runs WHERE run_id = 'r2'").fetchone()[0])
    if state == "work_now":
        assert [g["finding_id"] for g in items(w)] == [f["finding_id"]] and not gone, (brief(items(w)), gone)
    else:
        assert not items(w) and [tuple(r) for r in gone] == [("detect:takeback_payment_not_on_file",)], (brief(items(w)), gone)
        assert (last["vanished"], last["left_record"]) == ("ok", "ok"), last


def test_an_item_whose_remittance_is_gone_is_not_said_to_be_counted_on_another_payment(w):
    """The $70 of the slide was taken on a remittance that names the claim by the payer's own number, and the payer has replaced that remittance since. The
    $120 of the visit was taken and given back. Nothing on file says where the $70 went, so the slide's item stays for a person."""
    w.remit([of_claim(120, 90, 70)], "20260415")
    take(w, "70.00", day="20260803", claim="PC300")
    take(w, "120.00", day="20260817")
    w.run("r1", today=TODAY)
    assert sorted((f["procedure_code"], f["shortfall_cents"]) for f in items(w)) == [("88305", 7000), ("99214", 12000)], brief(items(w))
    assert w.store.conn.execute("DELETE FROM plb WHERE reference = 'PC300'").rowcount == 1
    w.store.conn.commit()
    take(w, "-120.00", day="20260831")
    w.run("r2", today="2026-09-21")
    got = sorted((f["procedure_code"], f["status"], f["recovered_cents"]) for f in items(w))
    assert got == [("88305", "open", None), ("99214", "resolved", 12000)], brief(items(w))


# what the payer paid each claim in April, whether it paid it all again in May, and each later check: the day, and the dollars it took
# (below zero: gave back)
HISTORIES = {
    "CB0000401C017": ({"99214": 120, "17110": 90, "88305": 70}, False, [("0803", 280), ("0831", -70)]),
    "CB0000402C017": ({"99214": 120, "17110": 90, "88305": 70}, False, [("0720", 90), ("0720", -80), ("0831", 270), ("0831", -260), ("0907", 70)]),
    "CB0000403C017": ({"99214": 120, "17110": 90, "88305": 70}, True, [("0720", 120), ("0803", 40), ("0907", 120)]),
    "CB0000404C017": ({"99214": 120, "17110": 90, "88305": 70}, False, [("0803", 70), ("0817", 50), ("0831", -120)]),
    "CB0000405C017": ({"99214": 120, "17110": 90}, False, [("0803", -90), ("0817", 90), ("0831", 40)]),
    "CB0000406C017": ({"88342": 900}, False, [("0803", 250), ("0817", 550), ("0817", -550), ("0831", 650)]),
    "CB0000407C017": ({"88342": 900, "88312": 700}, False, [("0803", 700), ("0831", 550)]),
    "CB0000408C017": ({"88342": 900, "88312": 700, "88313": 600}, True, [("0803", 550), ("0831", 900), ("0907", 600)]),
    "CB0000409C017": ({"88312": 700, "88313": 600}, False, [("0720", 600), ("0817", 100), ("0831", -700)]),
    "CB0000410C017": ({"99214": 120, "17110": 90}, False, [("0803", -90), ("0817", 90)]),
}
ASKED = {
    "CB0000401C017": {"99214": 120, "17110": 90}, "CB0000402C017": {"99214": 10, "17110": 10, "88305": 70}, "CB0000405C017": {"99214": 40},
    "CB0000406C017": {"88342": 900}, "CB0000407C017": {"88312": 700, "listing": 550},
}


@pytest.mark.parametrize("order", ["as dated", "the later checks newest first", "mixed", "one run"])
def test_the_list_is_the_same_whatever_order_the_remittances_are_read_in(w, order):
    """A file can be uploaded or delivered late. Ten claims, read in three orders with a run after each file, end with the list one run makes."""
    for start, code, dollars in ((120, "88342", 900), (160, "88312", 700), (200, "88313", 600)):
        w.remit(clean_visits(start, 25, code, f"{2 * dollars}.00", f"{dollars}.00"), "20260301")
    files = {"0415": [], "0510": []}
    for n, (claim, (services, again, checks)) in enumerate(HISTORIES.items()):
        for day, ctl in (("0415", "A"), ("0510", "B")) if again else (("0415", "A"),):
            lines = "".join(sv(code, f"{2 * d}.00", f"{d}.00", 1, f"CAS*CO*45*{d}.00~", "20260401", allowed=f"{d}.00") for code, d in services.items())
            files[day].append(clm(claim, "1", f"{2 * sum(services.values())}.00", f"{sum(services.values())}.00", lines,
                                  f"DOE*JO****MI*W{6660 * 10000 + n}", f"PC4{n}{ctl}", "20260401"))
        for day, dollars in checks:
            files.setdefault(day, []).append(f"PLB*1777777772*20261231*WO:{claim}*{dollars}.00~")
    days = sorted(files)
    assert days == ["0415", "0510", "0720", "0803", "0817", "0831", "0907"]
    read = {"the later checks newest first": days[:2] + days[:1:-1], "mixed": [days[i] for i in (5, 0, 4, 2, 1, 6, 3)]}.get(order, days)
    for i, day in enumerate(read):
        claims = [x for x in files[day] if not x.startswith("PLB")]
        w.remit(claims or [visit_paid(f"CB0000{950 + i}C017", "120.00", who=OTHER, payer_ctl=f"PC{950 + i}", charge="240.00")], f"2026{day}",
                plb="".join(x for x in files[day] if x.startswith("PLB")))
        if order != "one run":
            w.run(f"r{i}", today="2026-09-20")
    w.run("last", today="2026-09-21")
    got: dict = {}
    for f in items(w, "status = 'open' AND work_state = 'work_now'"):
        claim = f["patient_control_number"] or next(c for c in HISTORIES if c in str(f["ev"].get("reference")))
        got.setdefault(claim, {})[f["procedure_code"] or "listing"] = f["shortfall_cents"] // 100
    assert got == ASKED, brief(items(w, "status = 'open' AND work_state = 'work_now'"))


def repeated(net, ctl="PC302"):
    """The visit answered again with the whole $120 on its line and the earlier payment taken off at the claim (CO-B13): only `net` dollars
    of it are new money."""
    return clm(CLAIM, "1", "240.00", f"{net:.2f}", sv("99214", "240.00", "120.00", 1, "CAS*CO*45*120.00~", "20260401", allowed="120.00"), WHO, ctl,
               "20260401", f"CAS*CO*B13*{120 - net:.2f}~")


@pytest.mark.parametrize("first,net,cut", [("90.00", 30, 20), ("120.00", 0, 50)], ids=["raised to the usual amount", "repeated for nothing"])
def test_an_answer_that_repeats_an_earlier_payment_is_no_second_payment(w, first, net, cut):
    """The two remittances paid the visit once, $120 in all: whatever the payer takes back since is short."""
    w.remit([paid(first, ctl="PC301")], "20260405")
    w.remit([repeated(net)], "20260410")
    take(w, f"{cut}.00")
    w.run("r1", today=TODAY)
    f = one(w)
    assert (f["shortfall_cents"], f["ev"]["left_cents"], f["ev"]["usual_cents"]) == (cut * 100, 12000 - cut * 100, 12000), f["ev"]
    for short in w.rows("signal='UNDERPAID_VS_OWN_RATE' AND service_date='2026-04-01'"):
        assert (short["status"], short["recovered_cents"]) == ("resolved", 3000), short
        assert "paid $30.00 more on 2026-04-10 and now allows $120.00" in short["state_basis"], short["state_basis"]


@pytest.mark.parametrize("net,open_at,got", [(30, 7000, None), (99.5, None, 9950)], ids=["some of it", "all but 50 cents"])
def test_a_corrected_answer_since_closes_only_what_its_claim_paid(w, net, open_at, got):
    """The payer took back $100, then answered again: the line lists $120, its claim paid `net` dollars of it."""
    w.remit([paid(ctl="PC301")], "20260415")
    take(w, "100.00")
    w.run("r1", today="2026-08-10")
    assert one(w)["shortfall_cents"] == 10000
    w.remit([repeated(net)], "20260901")
    w.run("r2", today="2026-09-05")
    f = items(w)[0]
    if open_at:
        assert (f["status"], f["shortfall_cents"], f["work_state"]) == ("open", open_at, "work_now"), f
    else:
        assert (f["status"], f["recovered_cents"], f["work_state"]) == ("resolved", got, "done"), f


def test_the_same_patients_service_paid_on_another_bill_is_a_double_payment(w):
    w.remit([paid()], "20260415")
    w.remit([paid(pcn="CB0000777C017", ctl="PC777")], "20260510")
    take(w, "60.00")
    w.run("r1", today=TODAY)
    assert items(w) == [] and apart(w) == {"still_paid": [1, 6000]}, (brief(items(w)), w.meta(TAKEN_IN_PART_META))
    # another patient's visit on that day is no payment of this one
    w.remit([paid(pcn=f"{BILL[:-1]}5C017", ctl="PC305", who="ROE*AL****MI*W55500222")], "20260415")
    take(w, "60.00", claim=f"{BILL[:-1]}5C017")
    w.run("r2", today=TODAY)
    assert [(f["patient_control_number"], f["shortfall_cents"]) for f in items(w)] == [(f"{BILL[:-1]}5C017", 6000)], brief(items(w))


def other_denied(carc="16", whole=False):
    """The visit on the patient's other bill, denied on its line, or as a whole claim with the reason on the claim."""
    if whole:
        return clm(OTHER_BILL, "4", "240.00", "0.00", sv("99214", "240.00", "0.00"), WHO, "PC777", claim_cas=f"CAS*CO*{carc}*240.00~")
    return visit_denied_line(OTHER_BILL, carc=carc, payer_ctl="PC777", who=WHO, code="99214", charge="240.00")


@pytest.mark.parametrize("second,signal", [(lambda: paid("30.00", pcn=OTHER_BILL, ctl="PC777"), "UNDERPAID_VS_OWN_RATE"), (other_denied, "DENIED_MISSING_INFO"),
                                           (lambda: other_denied(whole=True), "CLAIM_DENIED_UNPAID")], ids=["short", "denied", "whole claim denied"])
def test_what_the_patients_other_bill_asks_for_is_not_asked_again(w, second, signal):
    """The visit was billed twice. The first bill's $120 lost $100 to a takeback, and the second bill's answer has an item of its own,
    a short payment or a denial, that asks for as much and more: the money of one visit is asked for once."""
    w.remit([paid()], "20260415")
    w.remit([second()], "20260510")
    take(w, "100.00")
    w.run("r1", today=TODAY)
    work = w.rows("work_state='work_now' AND service_date='2026-04-01'")
    assert [(f["patient_control_number"], f["signal"]) for f in work] == [(OTHER_BILL, signal)], brief(work)
    assert (work[0]["shortfall_cents"] or work[0]["expected_cents"] or 0) >= 9000, brief(work)
    assert items(w) == [] and apart(w) == {"other_item": [1, 10000]}, (brief(items(w)), w.meta(TAKEN_IN_PART_META))


def test_a_second_bill_short_and_taken_back_too_asks_for_the_visit_alone(w):
    """The second bill's visit was paid $90, $30 short, and $60 of that was taken back as well: its two items ask for the $90 its $30
    is short of the usual $120. Nothing of the $115 taken from the first bill's payment is asked for on top."""
    w.remit([paid()], "20260415")
    w.remit([paid("90.00", pcn=OTHER_BILL, ctl="PC777")], "20260510")
    take(w, "115.00")
    take(w, "60.00", claim=OTHER_BILL)
    w.run("r1", today=TODAY)
    asked = {(f["patient_control_number"], f["signal"]): f["shortfall_cents"] for f in w.rows("work_state='work_now' AND shortfall_cents > 0")
             if f["service_date"] == "2026-04-01"}
    assert asked == {(OTHER_BILL, "UNDERPAID_VS_OWN_RATE"): 3000, (OTHER_BILL, "TAKEBACK"): 6000}, asked
    assert apart(w) == {"other_item": [1, 11500]}, w.meta(TAKEN_IN_PART_META)


@pytest.mark.parametrize("carc,day", [("16", "20260405"), ("18", "20260510")], ids=["denied before it was paid", "a duplicate since"])
def test_a_denial_the_payment_answers_on_the_other_bill_hides_nothing(w, carc, day):
    """The other bill was denied before this one was paid, or denied since as its duplicate: this payment closes that denial, so the
    part taken back of it is on no other item."""
    w.remit([other_denied(carc)], day)
    w.remit([paid()], "20260415")
    take(w, "100.00")
    w.run("r1", today=TODAY)
    assert one(w)["shortfall_cents"] == 10000, one(w)
    work = w.rows("work_state='work_now' AND service_date='2026-04-01'")
    assert [f["signal"] for f in work] == ["TAKEBACK"], brief(work)


@pytest.mark.parametrize("status,cas,first,cents", [("2", "CAS*CO*16*240.00~", True, 6000), ("4", "CAS*CO*16*216.00~CAS*OA*23*24.00~", False, 10000)],
                         ids=["by its claim status", "by its reason"])
def test_a_second_insurers_denial_on_the_other_bill_hides_nothing(w, status, cas, first, cents):
    """A second insurer denied its share of the other bill: that item is for the share, never for what this bill's payer took back. It
    says that it answers second by its claim status, after another first insurer's $40 there, or by the reason 23 alone, where that
    insurer's answer is not on file."""
    w.remit([paid()], "20260415")
    if first:
        w.remit([paid("40.00", share=10, pcn=OTHER_BILL, ctl="PC777")], "20260510", payer="CIGNA", payer_id="CIGN1")
    w.remit([clm(OTHER_BILL, status, "240.00", "0.00", sv("99214", "240.00", "0.00", 1, cas), WHO, "PC778")], "20260520", payer="AETNA", payer_id="AETN1")
    take(w, "100.00")
    w.run("r1", today=TODAY)
    denied = w.rows(f"category='denial' AND patient_control_number='{OTHER_BILL}'")
    assert [f["status"] for f in denied] == ["open"], brief(denied)
    assert one(w)["shortfall_cents"] == cents, one(w)


def test_a_denial_of_the_other_bill_another_insurer_answered_hides_nothing(w):
    """The other bill's denial was answered by a payment of another insurer, $30: $20 and $30 are left of $120, and no other item
    asks for the $70."""
    w.remit([paid()], "20260415")
    w.remit([other_denied()], "20260510")
    w.remit([paid("30.00", pcn=OTHER_BILL, ctl="PC778")], "20260601", payer="CIGNA", payer_id="CIGN1")
    take(w, "100.00")
    w.run("r1", today=TODAY)
    work = w.rows("work_state='work_now' AND service_date='2026-04-01' AND COALESCE(shortfall_cents, expected_cents, 0) > 0")
    assert [(f["signal"], f["shortfall_cents"]) for f in work] == [("TAKEBACK", 7000)], brief(work)


def test_a_short_payment_of_the_other_bill_that_leaves_nothing_missing_says_so(w):
    """$80 is left of one bill's payment and $90 of the other's: more than the visit is worth, so the takeback recovered a double payment,
    whatever the other bill's own item asks for."""
    w.remit([paid()], "20260415")
    w.remit([paid("90.00", pcn=OTHER_BILL, ctl="PC777")], "20260510")
    take(w, "40.00")
    w.run("r1", today=TODAY)
    assert items(w) == [] and apart(w) == {"still_paid": [1, 4000]}, (brief(items(w)), w.meta(TAKEN_IN_PART_META))


def test_two_payments_each_taken_in_part_ask_once_for_what_is_short(w):
    """Paid $120 twice, then $80 of one and $70 of the other taken back: $90 is left of $120, so $30 is asked for, once."""
    w.remit([paid()], "20260415")
    w.remit([paid(pcn="CB0000777C017", ctl="PC777")], "20260510")
    take(w, "80.00")
    take(w, "70.00", claim="CB0000777C017")
    w.run("r1", today=TODAY)
    assert [f["shortfall_cents"] for f in items(w)] == [3000], brief(items(w))
    m = w.meta(TAKEN_IN_PART_META)
    assert m["cents"] == 15000 - 3000 and list(m["why"]) == ["still_paid"], m


@pytest.mark.parametrize("new", ["120.00", "150.00"])
def test_a_payment_replaced_by_a_new_one_is_not_listed(w, new):
    """The payer priced the claim again: it paid it anew and, beside that, took back most of the first payment."""
    w.remit([paid("125.00")], "20260415")
    take(w, "100.00", more=[paid(new, ctl="PC302")])
    w.run("r1", today=TODAY)
    assert items(w) == [] and apart(w) == {"still_paid": [1, 10000]}, (brief(items(w)), w.meta(TAKEN_IN_PART_META))


def test_a_service_put_on_the_patient_since_is_not_listed(w):
    """The payer answered the claim again: all $120 is the patient's deductible. It then took back a first part of what it had paid."""
    w.remit([paid()], "20260415")
    deductible = clm(CLAIM, "1", "240.00", "0.00", sv("99214", "240.00", "0.00", 1, "CAS*CO*45*120.00~CAS*PR*1*120.00~", allowed="120.00"), WHO, "PC303")
    w.remit([deductible], "20260720")
    take(w, "50.00")
    w.run("r1", today=TODAY)
    assert items(w) == [] and apart(w) == {"still_paid": [1, 5000]}, (brief(items(w)), w.meta(TAKEN_IN_PART_META))


def test_no_price_on_file_is_counted_apart(w):
    """The payer has paid this code once: nothing says what it usually allows."""
    w.remit([paid("100.00", code="11900", charge="200.00")], "20260415")
    take(w, "40.00")
    w.run("r1", today=TODAY)
    assert items(w) == [] and w.meta(TAKEN_IN_PART_META) == {"claims": 1, "payments": 1, "cents": 4000, "why": {"no_price": [1, 4000]}}, \
        (brief(items(w)), w.meta(TAKEN_IN_PART_META))


@pytest.mark.parametrize("line", [dict(code="J3301", charge="80.00", allowed="40.00", units=4), dict(code="J3301", charge="20.00", allowed="10.00", mods="52"),
                                  dict(dos="20250401"), dict(code="11901", charge="200.00", allowed="100.00"),
                                  dict(code="11102", charge="200.00", allowed="100.00")],
                         ids=["doses of a drug", "a reduced service", "an earlier year", "paid ten times", "two prices as often"])
def test_an_amount_not_certain_enough_is_no_price(w, line):
    """What an underpayment is never called short by, a payment taken back in part is not either: doses of a drug, a service
    billed as reduced, a year the payer has no amounts of, a code it paid ten times, and one it pays two ways as often."""
    w.remit(clean_visits(400, 25, "J3301", "20.00", "10.00") + clean_visits(430, 10, "11901", "200.00", "100.00")
            + clean_visits(450, 13, "11102", "200.00", "100.00") + clean_visits(470, 12, "11102", "200.00", "80.00"), "20260301")
    w.remit([paid(**line)], "20260415")
    take(w, "5.00")
    w.run("r1", today=TODAY)
    assert items(w) == [] and apart(w) == {"no_price": [1, 500]}, (brief(items(w)), apart(w))


def test_two_units_are_held_to_two_prices(w):
    w.remit([paid("140.00", code="88305", charge="280.00", units=2)], "20260415")
    take(w, "40.00")
    w.run("r1", today=TODAY)
    f = one(w)
    assert (f["shortfall_cents"], f["ev"]["usual_cents"], f["ev"]["left_cents"]) == (4000, 14000, 10000) and "for 2 units" in f["ev"]["basis"], f["ev"]


def test_a_charge_under_the_usual_amount_is_the_most_a_payer_owes(w):
    """The practice charged $100.00 for a visit the payer usually allows $120.00 for."""
    w.remit([paid("100.00", charge="100.00")], "20260415")
    take(w, "40.00")
    w.run("r1", today=TODAY)
    f = one(w)
    assert (f["shortfall_cents"], f["ev"]["usual_cents"], f["ev"].get("short_before_cents")) == (4000, 10000, None), f["ev"]


def with_a_plan(w):
    """One of the payer's plans, on fewer visits than its others, pays its own amounts for the three services: $96, $72 and $56."""
    for start, code, charge, allowed in ((200, "99214", "240.00", "96.00"), (240, "17110", "180.00", "72.00"), (280, "88305", "140.00", "56.00")):
        w.remit(clean_visits(start, 22, code, charge, allowed, plan="TEST PPO HRA"), "20260301")


@pytest.mark.parametrize("taken,cents", [("24.00", None), ("29.00", 2900)])
def test_a_rest_another_of_its_plans_pays_is_not_called_short(w, taken, cents):
    """A payment that names no plan, left with exactly what one plan pays, may be that plan's. Five dollars less is no plan's."""
    with_a_plan(w)
    w.remit([paid()], "20260415")
    take(w, taken)
    det = w.run("r1", today=TODAY)
    assert [s.display for s in det.splits.values()] == ["Anthem / BCBS, TEST PPO HRA"], "the plan is read apart from the payer's usual amounts"
    assert [f["shortfall_cents"] for f in items(w)] == ([cents] if cents else []), brief(items(w))
    assert apart(w) == ({} if cents else {"still_paid": [1, 2400]}), apart(w)


def test_a_plans_code_only_the_payers_other_plans_price_is_no_price(w):
    """The plan pays its own amounts, and none of its own is on file for this code."""
    with_a_plan(w)
    w.remit(clean_visits(400, 25, "11900", "200.00", "100.00"), "20260301")
    w.remit([visit_claim(int(BILL[2:]), svc("11900", "200.00", "100.00", "100.00", "CAS*CO*45*100.00~"), plan="TEST PPO HRA")], "20260415")
    take(w, "40.00")
    w.run("r1", today=TODAY)
    assert items(w) == [] and apart(w) == {"no_price": [1, 4000]}, (brief(items(w)), apart(w))


@pytest.mark.parametrize("taken,cents", [("20.00", None), ("25.00", 2500)])
def test_a_rest_that_is_medicares_own_fee_is_not_called_short(tmp_path, kind, taken, cents):
    """Medicare usually paid the visit $20.00 above its published fee here. A payment cut to the fee is paid right."""
    from remitwatch.mpfs import medicare_amount
    high = f"{medicare_amount('2026', 'KY', '99214') / 100 + 20:.2f}"
    world = World(tmp_path, kind)
    world.remit(clean_visits(1, 25, "99214", "400.00", high), "20260301", **KY)
    world.remit([paid(high, charge="400.00")], "20260415", **KY)
    take(world, taken, **KY)
    world.run("r1", today=TODAY)
    assert [f["shortfall_cents"] for f in items(world)] == ([cents] if cents else []), brief(items(world))
    assert apart(world) == ({} if cents else {"still_paid": [1, 2000]}), apart(world)
    world.store.close()


def test_a_later_procedure_under_medicares_same_day_rule_is_no_price(tmp_path, kind):
    """From 2027 Medicare cuts the services beside a visit with modifier 25 and a biopsy its own way, so a second procedure of
    such a day has two prices. The $120.00 taken is the biopsy's $100.00 and $20.00 of the wart treatment's $45.00."""
    dos, world = "20270105", World(tmp_path, kind)

    def clean(start, code, charge, fee):
        off = f"CAS*CO*45*{float(charge) - float(fee):.2f}~"
        return [visit_claim(start + i, svc(code, charge, fee, fee, off, dos), dos=dos) for i in range(25)]
    world.remit(clean(1, "11102", "200.00", "100.00") + clean(40, "17110", "180.00", "90.00") + clean(80, "99212", "80.00", "40.00"), "20270201", **KY)
    lines = (sv("99212", "80.00", "40.00", 1, "CAS*CO*45*40.00~", dos, "40.00", "25") + sv("11102", "200.00", "100.00", 1, "CAS*CO*45*100.00~", dos, "100.00")
             + sv("17110", "180.00", "45.00", 1, "CAS*CO*45*135.00~", dos, "45.00", "59"))
    world.remit([clm(CLAIM, "1", "460.00", "185.00", lines, dos=dos)], "20270215", **KY)
    take(world, "120.00", day="20270601", **KY)
    world.run("r1", today="2027-07-01")
    assert [(f["procedure_code"], f["shortfall_cents"]) for f in items(world)] == [("11102", 10000)], brief(items(world))
    assert apart(world) == {"no_price": [1, 2000]}, apart(world)
    world.store.close()


def test_a_charge_the_practice_voided_since_is_not_listed(w, tmp_path):
    """The practice sent the claim again as a void after the payment: the takeback answers it."""
    send(w.store, tmp_path, [clm837(CLAIM, [("99214", "240.00", "20260401")])], "20260402")
    w.remit([paid()], "20260415")
    send(w.store, tmp_path, [clm837(CLAIM, [("99214", "240.00", "20260401")], freq="8")], "20260615")
    take(w, "40.00")
    w.run("r1", today=TODAY)
    assert items(w) == [] and apart(w) == {"voided": [1, 4000]}, (brief(items(w)), apart(w))


@pytest.mark.parametrize("status,cas", [("2", "CAS*CO*45*216.00~"), ("1", "CAS*OA*23*216.00~")], ids=["by its claim status", "by its reason"])
def test_a_second_payers_share_is_measured_by_what_the_first_one_left(w, status, cas):
    """A supplement paid the $24 the first payer left, then took back $10 of it: its share is no price of its own, so the $24 says that $10 is open
    (until 2 Jan 2027 such a take was only counted). It says that it pays second by its claim status, or by the reason 23 alone. Without the
    first payer's answer nobody knows the share."""
    def supplement():
        w.remit([clm(CLAIM, status, "240.00", "24.00", sv("99214", "240.00", "24.00", 1, cas, allowed="120.00"), WHO, "PG1")],
                "20260501", **GAP)
        take(w, "10.00", **GAP)
    supplement()
    w.run("r1", today=TODAY)
    assert items(w) == [] and apart(w) == {"share_unknown": [1, 1000]}, (brief(items(w)), w.meta(TAKEN_IN_PART_META))
    w.remit([paid("120.00", share=24)], "20260415")
    w.run("r2", today=TODAY)
    f = one(w)
    assert (f["shortfall_cents"], f["work_state"], f["state_rule"]) == (1000, "work_now", "bill_patient") and not w.meta(TAKEN_IN_PART_META), f


def test_a_post_operative_visit_is_not_listed(w):
    w.remit([paid("20.00", code="99024", charge="30.00")], "20260415")
    take(w, "10.00")
    w.run("r1", today=TODAY)
    assert items(w) == [] and apart(w) == {"not_pursued": [1, 1000]}, (brief(items(w)), w.meta(TAKEN_IN_PART_META))


def test_an_earlier_denial_still_listed_carries_the_take(w):
    """Denied in April, paid its usual $90 in May, and $80 of that taken back in August: the denial is the item again, at the $80
    that is open."""
    w.remit([visit_denied_line(CLAIM, carc="16", payer_ctl="PC300", who=WHO, code="17110", charge="180.00")], "20260415")
    w.remit([paid("90.00", ctl="PC301", code="17110", charge="180.00")], "20260510")
    take(w, "80.00")
    w.run("r1", today=TODAY)
    denial = w.rows(f"category='denial' AND patient_control_number='{CLAIM}'")
    assert [(r["work_state"], r["shortfall_cents"]) for r in denial] == [("work_now", 8000)], brief(denial)
    assert items(w) == [] and apart(w) == {"other_item": [1, 8000]}, (brief(items(w)), w.meta(TAKEN_IN_PART_META))


@pytest.mark.parametrize("denied_on", ["20260720", "20260820"])
def test_a_denial_since_the_payment_never_hides_the_take(w, denied_on):
    """Paid in April, denied when the claim was sent again, and $40 of the payment taken back: what still stands of the payment
    answers the denial, so the $40 is the takeback's own work."""
    w.remit([paid()], "20260415")
    w.remit([visit_denied_line(CLAIM, carc="16", payer_ctl="PC301", who=WHO, charge="240.00")], denied_on)
    take(w, "40.00", day="20260803")
    w.run("r1", today=TODAY)
    denial = w.rows(f"category='denial' AND patient_control_number='{CLAIM}'")
    assert [r["work_state"] for r in denial] == ["done"], brief(denial)
    f = one(w)
    assert (f["shortfall_cents"], f["work_state"]) == (4000, "work_now") and not w.meta(TAKEN_IN_PART_META), f


def test_a_large_recoupment_listed_on_its_own_still_carries_the_claim(w):
    """A WO of $500 or more has a listing of its own: the payment it took in part gets no second item."""
    w.remit(clean_visits(120, 25, "17311", "1800.00", "900.00"), "20260301")
    w.remit([paid("900.00", code="17311", charge="1800.00")], "20260415")
    take(w, "600.00")
    w.run("r1", today=TODAY)
    f = one(w)
    assert f["line_key"] is None and f["shortfall_cents"] == 60000 and not w.meta(TAKEN_IN_PART_META), f


# ==================================================================================================== the money comes back
def back_by_a_plb_entry(w, reason="WO"):
    take(w, "-40.00", day="20260910", reason=reason)


def back_by_an_adjustment(w):
    back_by_a_plb_entry(w, "CS")


def back_by_a_payment_of_the_difference(w):
    w.remit([paid("40.00", ctl="PC305")], "20260910")


def back_by_a_corrected_remittance(w):
    w.remit([visit_reversed(CLAIM, "120.00", who=WHO, payer_ctl="PC300", charge="240.00"), paid(ctl="PC306")], "20260910")


BACK = [back_by_a_plb_entry, back_by_an_adjustment, back_by_a_payment_of_the_difference, back_by_a_corrected_remittance]


@pytest.mark.parametrize("back", BACK)
def test_the_money_given_back_later_closes_it_as_recovered(w, back):
    w.remit([paid()], "20260415")
    take(w, "40.00")
    w.run("r1", today="2026-08-20")
    was = one(w)
    assert was["work_state"] == "work_now"
    back(w)
    for run in ("r2", "r3"):                    # and it stays closed, counted once
        w.run(run, today=TODAY)
        f = one(w)
        assert (f["finding_id"], f["status"], f["work_state"], f["recovered_cents"], f["shortfall_cents"], f["recovered_date"]) == \
            (was["finding_id"], "resolved", "done", 4000, 4000, "2026-09-10"), f
        assert not f["stale"] and f["title"] == was["title"], f
    assert not w.meta(TAKEN_IN_PART_META), w.meta(TAKEN_IN_PART_META)
    if back in (back_by_a_plb_entry, back_by_an_adjustment):
        assert "gave the money back" in f["auto_note"] and "2026-09-10" in f["auto_note"], f["auto_note"]
        assert "later remittance" not in f["auto_note"] and "$40.00" in f["auto_note"], f["auto_note"]


def test_the_difference_paid_in_two_payments_is_recovered_whole(w):
    w.remit([paid()], "20260415")
    take(w, "40.00")
    w.run("r1", today="2026-08-20")
    w.remit([paid("25.00", ctl="PC305")], "20260901")
    w.run("r2", today="2026-09-05")
    f = one(w)
    assert (f["status"], f["shortfall_cents"], f["ev"]["left_cents"], f["ev"]["other_left_cents"]) == ("open", 1500, 10500, 2500), f
    w.remit([paid("15.00", ctl="PC306")], "20260910")
    w.remit([paid("120.00", ctl="PC307")], "20260915")          # and paid once more: no part of what closed it
    w.run("r3", today=TODAY)
    f = one(w)
    assert (f["status"], f["work_state"]) == ("resolved", "done") and f["recovered_cents"] == f["shortfall_cents"] == 1500, f
    assert f["recovered_date"] == "2026-09-10" and "$15.00" in f["auto_note"], (f["recovered_date"], f["auto_note"])


def test_one_payment_that_closes_two_items_is_counted_once(w):
    """The service was paid $120 and then $30 more (the claim's second submission), and the payer took $100 of the one and $20 of the
    other: $30 is left of $120, and the two items ask for the $90. A payment of $89 closes both (a dollar is no work), and they
    recover $89 between them."""
    w.remit([paid()], "20260415")
    w.remit([paid("30.00", pcn=f"{BILL}C117", ctl="PC301")], "20260510")
    take(w, "100.00")
    take(w, "20.00", claim=f"{BILL}C117")
    w.run("r1", today="2026-08-20")
    assert sorted(f["shortfall_cents"] for f in items(w)) == [2000, 7000], brief(items(w))
    first = max(items(w), key=lambda f: f["shortfall_cents"])
    steps = " ".join(story.explain(w.store.conn, first["finding_id"], today="2026-08-20")["next_step"]["steps"])
    assert "$20.00 of the difference is on the item of its other payment of the service." in steps, steps
    w.remit([paid("89.00", ctl="PC305")], "20260910")
    w.run("r2", today=TODAY)
    got = items(w)
    assert {f["work_state"] for f in got} == {"done"} and sorted(f["recovered_cents"] for f in got) == [2000, 6900], brief(got)


def test_paid_again_on_another_bill_of_the_patient_closes_it(w):
    w.remit([paid()], "20260415")
    take(w, "40.00")
    w.run("r1", today="2026-08-20")
    w.remit([paid("40.00", pcn="CB0000777C017", ctl="PC777")], "20260910")
    w.run("r2", today=TODAY)
    f = one(w)
    assert (f["status"], f["work_state"], f["recovered_cents"], f["recovered_date"]) == ("resolved", "done", 4000, "2026-09-10"), f


def test_paid_since_on_a_bill_that_had_a_takeback_of_its_own_closes_it(w):
    """Paid in full on two bills of the patient, then $100 of the one and $110 of the other taken back: $30 is left of $120, and one
    item asks for the $90. The payer pays it on the first bill: the item, of the second, closes by that payment."""
    w.remit([paid()], "20260415")
    w.remit([paid(pcn=OTHER_BILL, ctl="PC777")], "20260510")
    take(w, "100.00")
    take(w, "110.00", claim=OTHER_BILL)
    w.run("r1", today="2026-08-20")
    was = one(w)
    assert (was["patient_control_number"], was["shortfall_cents"]) == (OTHER_BILL, 9000), was
    w.remit([paid("90.00", ctl="PC305")], "20260910")
    w.run("r2", today=TODAY)
    f = one(w)
    assert (f["finding_id"], f["status"], f["work_state"], f["recovered_cents"], f["recovered_date"]) == \
        (was["finding_id"], "resolved", "done", 9000, "2026-09-10"), f


def test_a_corrected_remittance_at_a_lower_price_recovers_only_what_came_back(w):
    """The payer reversed what was left of the payment and paid the visit again at $100: $20 more than the $80 it had left. The $20
    still missing is the new payment's own."""
    w.remit([paid()], "20260415")
    take(w, "40.00")
    w.run("r1", today="2026-08-20")
    w.remit([visit_reversed(CLAIM, "120.00", who=WHO, payer_ctl="PC300", charge="240.00"), paid("100.00", ctl="PC306")], "20260910")
    w.run("r2", today=TODAY)
    f = one(w)
    assert (f["status"], f["work_state"], f["recovered_cents"]) == ("resolved", "done", 2000), f
    short = w.rows(f"category='underpayment' AND patient_control_number='{CLAIM}' AND status='open'")
    assert [r["shortfall_cents"] for r in short] == [2000], brief(short)


def test_a_part_given_back_leaves_the_rest_to_work(w):
    w.remit([paid()], "20260415")
    take(w, "40.00")
    w.run("r1", today="2026-08-20")
    was = one(w)
    take(w, "-15.00", day="20260910")
    w.run("r2", today=TODAY)
    f = one(w)
    assert (f["finding_id"], f["status"], f["work_state"], f["shortfall_cents"], f["ev"]["taken_cents"], f["ev"]["left_cents"]) == \
        (was["finding_id"], "open", "work_now", 2500, 2500, 9500), f
    assert (f["ev"]["taken_on"], f["payment_date"], f["appeal_deadline"]) == ("2026-08-03", "2026-08-03", was["appeal_deadline"]), \
        "the window still runs from the day the money was taken, never from the day some of it came back"


def test_the_rest_taken_too_and_some_of_it_given_back_stay_one_item(w):
    """$40 of the $120 taken, then the other $80, then $70 given back: one item all along, at what is missing after each."""
    w.remit([paid()], "20260415")
    take(w, "40.00")
    w.run("r1", today="2026-08-20")
    fid = one(w)["finding_id"]
    take(w, "80.00", day="20260901")
    w.run("r2", today="2026-09-05")
    f = one(w)
    assert (f["finding_id"], f["status"], f["shortfall_cents"], f["ev"].get("taken_part"), f["work_state"]) == (fid, "open", 12000, None, "work_now"), f
    assert "left_cents" not in f["ev"] and f["title"].startswith("99214 paid, then taken back by Anthem / BCBS on 2026-09-01"), f["title"]
    take(w, "-70.00", day="20260910")
    w.run("r3", today=TODAY)
    f = one(w)
    assert (f["finding_id"], f["status"], f["shortfall_cents"], f["ev"].get("taken_part"), f["ev"]["left_cents"], f["work_state"]) == \
        (fid, "open", 5000, True, 7000, "work_now"), f
    assert (f["ev"]["taken_cents"], f["ev"]["taken_on"]) == (5000, "2026-09-01") and not w.meta(TAKEN_IN_PART_META), f


def test_all_but_cents_given_back_closes_it(w):
    w.remit([paid()], "20260415")
    take(w, "40.00")
    w.run("r1", today="2026-08-20")
    take(w, "-39.50", day="20260910")
    w.run("r2", today=TODAY)
    f = one(w)
    assert (f["status"], f["recovered_cents"]) == ("resolved", 3950), f


def test_a_payment_taken_back_whole_closes_the_same_way_when_the_payer_gives_it_back(w):
    """Before, nothing closed it: the run made the item no more, and the self-check kept it on the list for want of a reason."""
    w.remit([paid()], "20260415")
    take(w, "120.00")
    w.run("r1", today="2026-08-20")
    was = one(w)
    assert (was["shortfall_cents"], was["work_state"], was["ev"].get("taken_part")) == (12000, "work_now", None), was
    take(w, "-120.00", day="20260910")
    w.run("r2", today=TODAY)
    f = one(w)
    assert (f["finding_id"], f["status"], f["work_state"], f["recovered_cents"]) == (was["finding_id"], "resolved", "done", 12000), f


@pytest.mark.parametrize("back,cents", [("200.00", [8000, 12000]), ("199.50", [7950, 12000])], ids=["all of it", "all but 50 cents"])
def test_two_payments_of_one_claim_given_back_share_what_came_back(w, back, cents):
    """A take of $200 took the visit's $120 whole and $80 of the slide and the wart treatment; the payer then gave it back: the two
    items recover what came back between them, never more."""
    w.remit([three_services()], "20260415")
    take(w, "200.00")
    w.run("r1", today="2026-08-20")
    was = {f["finding_id"]: f["shortfall_cents"] for f in items(w)}
    assert sorted(was.values()) == [8000, 12000], brief(items(w))
    take(w, f"-{back}", day="20260910")
    w.run("r2", today=TODAY)
    got = items(w)
    assert {f["finding_id"] for f in got} == set(was) and {f["work_state"] for f in got} == {"done"}, brief(got)
    assert sorted(f["recovered_cents"] for f in got) == cents, brief(got)


@pytest.mark.parametrize("before", [False, True], ids=["one entry", "money added before it"])
def test_no_longer_short_for_another_reason_leaves_by_its_name(w, before):
    """The payer's usual amount moved to what is left (25 clean visits at $80 are now most of the year's): nothing was given back since
    (what the payer added to a check before the takeback is none of it), so the item is no recovery. It leaves the list with the
    counter that holds its dollars."""
    w.remit([paid()], "20260415")
    if before:
        take(w, "-30.00", day="20260601")
    take(w, "70.00" if before else "40.00")
    det = w.run("r1", today="2026-08-20")
    was = one(w)
    w.remit(clean_visits(200, 90, "99214", "240.00", "80.00"), "20260815")
    det = w.run("r2", today=TODAY)
    left = items(w)
    assert det.retired.get(was["finding_id"]) == "taken_in_part_still_paid", (det.retired, brief(left))
    assert not [f for f in left if not f["stale"] and f["status"] == "open"] and apart(w) == {"still_paid": [1, 4000]}, (brief(left), apart(w))


# ========================================================================================================= a person's work
def test_a_persons_work_is_kept_until_the_money_comes_back(w):
    w.remit([paid()], "20260415")
    take(w, "40.00")
    w.run("r1", today="2026-08-20")
    fid = one(w)["finding_id"]
    actions.apply_status(w.store.conn, fid, "appealed", "Disputed the cut by fax", None, "Biller One", at="2026-08-21T10:00:00")
    w.store.conn.commit()
    w.run("r2", today="2026-08-25")
    f = one(w)
    assert (f["status"], f["work_state"], f["shortfall_cents"]) == ("appealed", "waiting", 4000), f
    back_by_a_plb_entry(w)
    w.run("r3", today=TODAY)
    f = one(w)
    assert (f["status"], f["work_state"], f["recovered_cents"]) == ("resolved", "done", 4000), f
    notes = [r[0] for r in w.store.conn.execute("SELECT note FROM finding_events WHERE finding_id=? AND kind='manual'", (fid,))]
    assert notes == ["Disputed the cut by fax"], notes


def test_a_persons_let_go_is_never_undone(w):
    w.remit([paid()], "20260415")
    take(w, "40.00")
    w.run("r1", today="2026-08-20")
    fid = one(w)["finding_id"]
    actions.apply_status(w.store.conn, fid, "dismissed", "The payer's letter is right", None, "Biller One", at="2026-08-21T10:00:00")
    w.store.conn.commit()
    w.run("r2", today=TODAY)
    f = one(w)
    assert (f["finding_id"], f["status"]) == (fid, "dismissed") and f["work_state"] != "work_now", f


# ======================================================================================================= every dollar, once
def test_every_dollar_taken_is_on_an_item_or_counted_once(w):
    """Every case at once: what the ledger took is the items' dollars and the reasons' dollars, to the cent."""
    w.remit([paid()], "20260415")
    w.remit([paid("150.00", pcn="CB0000301C017", ctl="PC31", who="ROE*AL****MI*W55500221")], "20260415")
    w.remit([paid("100.00", pcn="CB0000302C017", ctl="PC32", code="11900", charge="200.00", who="POE*AL****MI*W55500223")], "20260415")
    w.remit([paid(pcn="CB0000303C017", ctl="PC33", who="LOE*AL****MI*W55500224"), paid(pcn="CB0000303C017", ctl="PC34", who="LOE*AL****MI*W55500224")],
            "20260415")
    for claim, dollars in ((CLAIM, "40.00"), ("CB0000301C017", "45.00"), ("CB0000302C017", "25.00"), ("CB0000303C017", "35.00")):
        take(w, dollars, claim=claim)
    det = w.run("r1", today=TODAY)
    took = sum(t[2] for t in det.plb_took)
    on_items = sum(f["shortfall_cents"] for f in items(w))
    m = w.meta(TAKEN_IN_PART_META)
    assert took == 14500 and on_items == 4000 + 1500 and on_items + m["cents"] == took, (took, on_items, m)
    assert m == {"claims": 3, "payments": 3, "cents": 9000, "why": {"no_price": [1, 2500], "still_paid": [2, 6500]}}, m
    c = det.ema_counts
    assert (c["taken_in_part_listed"], c["taken_in_part_listed_cents"], c["taken_in_part_no_price_cents"], c["taken_in_part_still_paid_cents"]) == \
        (2, 5500, 2500, 6500), {k: v for k, v in c.items() if k.startswith("taken")}


def test_the_data_tab_says_what_is_on_no_list_and_why(w):
    w.remit([paid("100.00", code="11900", charge="200.00")], "20260415")
    w.remit([paid(pcn="CB0000303C017", ctl="PC33", who="LOE*AL****MI*W55500224"), paid(pcn="CB0000303C017", ctl="PC34", who="LOE*AL****MI*W55500224")],
            "20260415")
    take(w, "40.00")
    take(w, "35.00", claim="CB0000303C017")
    w.run("r1", today=TODAY)
    row = next(x for x in insights.data_health(w.store.conn, "2026-08-03", TODAY) if x["key"] == "taken_in_part")
    said = re.sub(r"\s+", " ", f"{row['title']} {row['detail']} {row['who']}")
    assert (row["claims"], row["payments"], row["cents"]) == (2, 2, 7500) and "$75.00" in row["title"], row
    assert "$35.00" in said and "$40.00" in said, said


def test_medicares_line_reads_the_same(tmp_path, kind):
    """A Medicare contractor's cut of a visit priced at its own usual amount."""
    world = priced(World(tmp_path, kind), **KY)
    world.remit([paid(share=24)], "20260415", **KY)
    take(world, "36.00", **KY)
    world.run("r1", today=TODAY)
    f = one(world)
    assert (f["payer_kind"], f["shortfall_cents"], f["work_state"]) == ("medicare", 3600, "work_now"), f
    world.store.close()


# ================================================================================================= what a biller reads of it
def told(world, today=TODAY, f=None) -> dict:
    """The item's sentences by place."""
    f = f or one(world)
    x = story.explain(world.store.conn, f["finding_id"], today=today)
    step = x["next_step"]
    return {"title": f["title"], "why": f["state_basis"], "verdict": x["verdict"]["sentence"], "action": step["action"],
            "steps": " ".join(step["steps"]), "basis": step["expected_basis"] or "", "expected": step["expected_cents"], "who": step["who"]}


def letter(world, f=None) -> dict:
    """The dispute letter of the item, as the drawer builds it from the item, its line and its evidence."""
    f = f or one(world)
    lines = [dict(r) for r in world.store.conn.execute("SELECT * FROM lines WHERE line_key=?", (f["line_key"],))]
    return appeals.build_packet({"finding": dict(f, evidence=f["ev"]), "remit": {}, "claim": {}, "lines": lines, "adjustments": [], "remarks": []})


SAID = "Anthem / BCBS paid $120.00 on Apr 15, 2026 and took back $40.00 of it on Aug 3, 2026, which leaves $80.00 of the $120.00 it usually allows"


def test_the_words_say_what_was_paid_taken_left_and_usual(w):
    w.remit([paid()], "20260415")
    take(w, "40.00", reason="FB")
    w.run("r1", today=TODAY)
    t = told(w)
    assert t["why"] == SAID + ": find out why, then dispute it if the cut is wrong", t["why"]
    assert SAID in t["verdict"] and t["verdict"].count("$80.00") == 1, "said once, in the state's words"
    assert t["action"].startswith("Find out why Anthem / BCBS took back $40.00 of this $120.00 payment") and "dispute it: $40.00 is missing" in t["action"]
    assert "$120.00 allowed on Apr 15, 2026, less the $40.00 taken on Aug 3, 2026: $80.00. It usually allows $120.00" in t["steps"], t["steps"]
    assert (t["expected"], t["who"]) == (4000, "Billing lead") and "less what the takeback left of it" in t["basis"], t
    for text in (t["why"], t["verdict"], t["action"], t["steps"]):
        assert "right payer" not in text and "another payer" not in text, f"this payer still pays the rest: {text}"
    lt = letter(w)
    body = json.dumps(lt)
    assert "$40.00" in lt["subject"] and "partial" in lt["subject"], lt["subject"]
    for said in ("paid $120.00 for CPT 99214", "withheld $40.00 of that payment", "adjustment FB", "leaves $80.00 allowed", "is $120.00, as ", "$40.00 is missing",
                 "Left after $40.00 was taken back on 2026-08-03: $80.00"):
        assert said in body, (said, body)
    assert "adjustment WO" not in body and "Actual allowed" not in body, body


def test_each_dollar_between_what_is_left_and_the_usual_amount_has_its_words(w):
    """Paid $100 ($20 of it the patient's) where it usually allows $120, then $40 taken back."""
    w.remit([paid("100.00", share=20)], "20260415")
    take(w, "40.00")
    w.run("r1", today=TODAY)
    f, t = one(w), told(w)
    assert "which leaves $60.00, with the patient's share in it, of the $120.00" in f["title"], f["title"]
    assert "$20.00 of the difference was missing before the takeback" in t["steps"], t["steps"]
    ev = f["ev"]
    assert ev["usual_cents"] - ev["left_cents"] == f["shortfall_cents"] + ev["short_before_cents"], ev
    assert "Listed twice" not in t["verdict"], "the short payment and the part taken back are two sums: " + t["verdict"]
    short = w.rows(f"category='underpayment' AND patient_control_number='{CLAIM}'")[0]
    assert "Listed twice" not in story.explain(w.store.conn, short["finding_id"], today=TODAY)["verdict"]["sentence"]


def test_the_steps_name_an_overpaid_service_and_the_claims_other_services(w):
    w.remit([three_services("85.00")], "20260415")
    take(w, "30.00")
    w.run("r1", today=TODAY)
    f, t = one(w), told(w)
    ev = f["ev"]
    assert ev["usual_cents"] - ev["left_cents"] == f["shortfall_cents"] + ev["over_elsewhere_cents"] == 3000, ev
    assert "$15.00 of the difference is not asked for: another service of the claim was paid that much above" in t["steps"], t["steps"]
    assert "the claim has 3 paid services" in t["steps"] and "dispute it: $15.00 is missing" in t["action"], t
    assert "names the claim and not the service" in json.dumps(letter(w)) and "return $15.00" in json.dumps(letter(w))


def test_the_steps_name_the_services_other_payment(w):
    w.remit([paid()], "20260415")
    w.remit([paid(pcn="CB0000777C017", ctl="PC777")], "20260510")
    take(w, "80.00")
    take(w, "70.00", claim="CB0000777C017")
    w.run("r1", today=TODAY)
    f, t = one(w), told(w)
    assert (f["ev"]["left_cents"], f["ev"]["other_left_cents"], f["shortfall_cents"]) == (9000, 4000, 3000), f
    assert "which leaves $90.00, with its other payment of the service in it, of the $120.00" in f["title"], f["title"]
    assert "and $40.00 left of its other payment of the service: $90.00" in t["steps"], t["steps"]


def test_the_steps_say_what_the_claim_paid_where_its_line_repeats_an_earlier_payment(w):
    """The line lists $120, and the claim paid $30 of it beside the $90 paid before."""
    w.remit([paid("90.00", ctl="PC301")], "20260405")
    w.remit([repeated(30)], "20260410")
    take(w, "20.00")
    w.run("r1", today=TODAY)
    t = told(w)
    assert ("What is left: $30.00 its claim paid on Apr 10, 2026 (its line lists the payer's earlier payment again), less the $20.00 taken on "
            "Aug 3, 2026, and $90.00 left of its other payment of the service: $100.00. It usually allows $120.00") in t["steps"], t["steps"]


def test_a_payer_that_still_takes_a_corrected_claim_names_both_ways_and_no_other_payer(tmp_path, kind):
    """Kentucky Medicaid hears a dispute for 30 days and pays a corrected claim for 12 months from the service."""
    who = dict(payer="KENTUCKY MEDICAID", payer_id="KYMCD")
    world = priced(World(tmp_path, kind), **who)
    world.remit([paid()], "20260415", **who)
    take(world, "40.00", **who)
    world.run("r1", today="2026-08-20")
    t = told(world, today="2026-08-20")
    assert "took back $40.00 of this payment" in t["action"] and "corrected or new claim by Apr 1, 2027" in t["action"], t["action"]
    assert "If another payer covered the day" not in t["steps"] and "less the $40.00 taken" in t["steps"], t["steps"]
    world.run("r2", today="2026-10-20")
    f, t = one(world), told(world, today="2026-10-20")
    assert f["work_state"] == "work_now" and "Do not dispute the takeback" in t["action"] and "took back $40.00 of this payment" in t["action"], t["action"]
    world.store.close()


def test_a_part_taken_late_in_the_claims_year_names_the_claims_own_limit(tmp_path, kind):
    """Taken back three weeks before Kentucky Medicaid's 12 months for a claim are over: the claim closes before the dispute
    does, so the title and the step name its day, for as long as it runs."""
    who = dict(payer="KENTUCKY MEDICAID", payer_id="KYMCD")
    world = priced(World(tmp_path, kind), **who)
    world.remit([paid()], "20260415", **who)
    take(world, "40.00", day="20270310", **who)
    world.run("r1", today="2027-03-20")
    f, t = one(world), told(world, today="2027-03-20")
    assert f["ev"]["claim_until"]["date"] == "2027-04-01" < f["appeal_deadline"], (f["ev"].get("claim_until"), f["appeal_deadline"])
    assert f["title"].endswith("find out why, then dispute it, or send a corrected or new claim by 2027-04-01"), f["title"]
    assert "If the claim was wrong, send a corrected or new claim by Apr 1, 2027." in t["action"], t["action"]
    assert "corrected or new claim" not in told(world, today="2027-04-03")["action"]
    world.store.close()


def test_the_weekly_check_reads_the_item_as_work(w):
    """The rest of the payment still stands, and is no sign that the part taken back was settled."""
    w.remit([paid("100.00")], "20260415")
    take(w, "40.00")
    w.run("r1", today=TODAY)
    assert sc._precision(w.store.conn, TODAY) == []
    got = sc.self_audit(w.store.conn, today=TODAY, force=True)
    assert (got["wasted_n"], got["gaps_n"]) == (0, 0), got
    failing = [r for r in sc.run_checks(w.store.conn, today=TODAY, run_id="r1") if not r.get("ok", True)]
    assert not failing, failing


# =================================================================================== what EMA shows of a part taken back
@pytest.fixture(params=["file", "compact", "image"])
def ema_kind(request):
    return request.param


@pytest.fixture
def es(ema_kind, tmp_path):
    if ema_kind == "file":
        s = new_store(str(tmp_path / "store.sqlite"))
    else:
        s = Store(":memory:", compact=True)
        er.ensure_schema(s.conn)
        detect.ensure_schema(s.conn)
        s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (SALT_HEX,))
        s.conn.commit()
    yield s
    s.close()


def state_on(ema_kind, s, today) -> dict:
    if ema_kind != "image":
        return state(s, today=today)
    img = Store.from_bytes(bytearray(s.to_bytes()))
    try:
        return state(img, today=today)
    finally:
        img.close()


def part_item(s, asked=4000):
    """Blue Cross paid the visit $100.00 on March 28 (its check 1) and took $40.00 of it back on April 20 (its check 2)."""
    tk = remit(s, trace=F.check_no(1), paid_on="2026-03-28",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 100.00, [("CO", "45", 50.00)], allowed=100.00)]}])
    remit(s, trace=F.check_no(2), paid_on="2026-04-20", claims=[{"pcn": F.claim_id(9), "lines": [ln("99212", 90, 50, [("CO", "45", 40)])]}],
          plb=[("WO", F.claim_id(1), 40.00)])
    item(s, signal="TAKEBACK", category="fees", actionable="review", title="99213 taken back in part", line_key=line_key(s, tk), claim_key=f"{tk}-0",
         transaction_key=tk, payment_date="2026-04-20", allowed_cents=10000, paid_cents=10000, expected_cents=asked, shortfall_cents=asked, carc=None,
         appeal_deadline="2028-04-19",
         evidence={"taken_back": {"date": "2026-04-20", "cents": 4000, "payer": "BLUE CROSS TEST", "reasons": ["WO"],
                                  "paid": {"date": "2026-03-28", "cents": 10000, "claim": F.claim_id(1), "trace": F.check_no(1)}},
                   "reference": F.claim_id(1), "reason_code": "WO", "taken_part": True, "paid_cents": 10000, "taken_cents": 4000,
                   "taken_on": "2026-04-20", "allowed_cents": 10000, "left_cents": 6000, "usual_cents": 6000 + asked, "basis": "its usual rate"})


D = dt.date
PAID = [ema_charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 100.00)]
TAKEN = pay(F.link_no(1), F.check_no(2), -40.00, posted=D(2026, 4, 22))


@pytest.mark.parametrize("posted", [[], [TAKEN]], ids=["takeback not posted", "takeback posted"])
def test_the_part_that_still_stands_never_closes_it(ema_kind, es, ledger, tmp_path, posted):
    part_item(es)
    load(es, ledger, tmp_path, PAID + posted + [later()])
    st = state_on(ema_kind, es, "2026-05-03")
    assert (st["work_state"], st["rule"]) == ("work_now", "fees"), (st["rule"], st["state_basis"])
    assert st["state_basis"] == ("Anthem / BCBS paid $100.00 on Mar 28, 2026 and took back $40.00 of it on Apr 20, 2026, which leaves $60.00 of the "
                                 "$100.00 it usually allows: find out why, then dispute it if the cut is wrong"), st["state_basis"]


@pytest.mark.parametrize("asked,back,want", [(4000, 40.00, "done"), (4000, 10.00, "work_now"), (1000, 10.00, "done"), (1000, 5.00, "work_now")])
def test_a_check_emas_books_alone_show_closes_it_when_it_pays_what_was_asked(ema_kind, es, ledger, tmp_path, asked, back, want):
    """The payer paid the difference by a paper check. An item that asks for $10.00 of the $40.00 taken closes on $10.00."""
    part_item(es, asked)
    load(es, ledger, tmp_path, PAID + [TAKEN, pay(F.link_no(1), "PAPER-778", back, posted=D(2026, 5, 10)), later(posted=D(2026, 5, 12))])
    st = state_on(ema_kind, es, "2026-05-13")
    assert st["work_state"] == want, (st["rule"], st["state_basis"])
    if want == "done":
        assert st["rule"] == "repaid_after_takeback" and f"${back:.2f}" in st["state_basis"], (st["rule"], st["state_basis"])


# ================================================================================ each dollar is on one item (once.listed_once)
def listed_beside(other: dict, state: dict, today="2026-08-20") -> dict:
    """The state of a part item ($40.00 of $120.00 taken back) once the pass that lists each dollar once has read it beside
    another item of the same service."""
    tb = {"finding_id": "t" * 24, "signal": "TAKEBACK", "category": "fees", "procedure_code": "99214", "original_procedure_code": None,
          "service_date": "2026-04-01", "shortfall_cents": 4000, "patient_control_number": CLAIM, "payer_group": "Anthem / BCBS", "status": "open",
          "stale": 0, "payment_date": "2026-08-03", "line_key": "L-1", "evidence": json.dumps({
              "taken_back": {"cents": 4000, "date": "2026-08-03", "paid": {"date": "2026-04-15", "cents": 12000}},
              "taken_part": True, "paid_cents": 12000, "taken_cents": 4000, "left_cents": 8000, "usual_cents": 12000})}
    other = dict({"finding_id": "o" * 24, "original_procedure_code": None, "service_date": "2026-04-01", "patient_control_number": CLAIM,
                  "procedure_code": "99214", "payer_group": "Anthem / BCBS", "status": "open", "stale": 0, "payment_date": "2026-04-15",
                  "line_key": None}, **other)
    got = {f["finding_id"]: {"work_state": "work_now", "rule": rule, "state_basis": "decided alone", "follow_up_on": None, "person": None}
           for f, rule in ((tb, "fees"), (other, state["rule"]))}
    got[other["finding_id"]].update(state)
    once.listed_once([tb, other], got, today)
    return got["t" * 24]


@pytest.mark.parametrize("held,want", [(12000, "work_now"), (8000, "waiting"), (0, "waiting")],
                         ids=["ema holds the whole payment", "ema posted the takeback", "ema holds none of it"])
def test_a_part_ema_posted_waits_under_the_credit_on_its_line(held, want):
    """EMA posted the $40.00 taken back and its line still holds more than it is owed: the credit decides that money, as it
    does for a whole payment taken back. While EMA holds the whole $120.00, the takeback is its own work."""
    credit = {"signal": "CREDIT_BALANCE", "category": "refund", "shortfall_cents": 4000,
              "evidence": json.dumps({"lines": [["99214", "2026-04-01", -4000, held]]})}
    st = listed_beside(credit, {"rule": "credit_refund"})
    assert (st["work_state"], st.get("listed_under")) == (want, "o" * 24 if want == "waiting" else None), st


@pytest.mark.parametrize("line_key", ["L-1", "L-2"])
def test_the_short_payment_somebody_works_never_hides_the_part_taken_since(line_key):
    """What the payer paid short and what it took back since are two sums, on the same line too."""
    short = {"signal": "UNDERPAID_VS_ALLOWED", "category": "underpayment", "shortfall_cents": 2000, "status": "in_progress", "line_key": line_key,
             "evidence": "{}"}
    st = listed_beside(short, {"rule": "person_started", "person": "Biller"})
    assert st["work_state"] == "work_now" and "listed_under" not in st, st


def test_a_claim_sent_for_the_service_since_carries_the_part():
    """The service was sent again after the takeback and nobody answered: that claim is the way the money can come back."""
    sent = {"signal": "NO_ANSWER", "category": "denial", "shortfall_cents": 12000, "evidence": json.dumps({"codes": ["99214"], "sent": "2026-08-10"})}
    st = listed_beside(sent, {"rule": "open"})
    assert once.sent_on({"codes": ["99214"], "sent": "2026-08-10"}) == "2026-08-10", "the fixture names the day the claim went out"
    assert (st["work_state"], st.get("listed_under")) == ("waiting", "o" * 24), st


def test_ask_names_what_the_takebacks_list_holds():
    from remitwatch import ask_money
    assert "a payment taken back in part that leaves the service under what the payer usually allows" in ask_money.TAKEBACK_WORDS


# ================================================================ EMA's books say the part came back (the rule of a whole takeback: K10)
def twice_paid(s, ledger, tmp_path, *books, current=0.0, times=2, posted=2):
    """Blue Cross usually pays this visit $120.00. It paid it in March and, `times` 2, its corrected claim in April; then it took back $120.00
    and $100.00 on two later checks (one payment: only the $100.00). `books`: what EMA posted besides those answers (check, dollars, day);
    `posted`: how many of the takebacks it posted."""
    remit(s, trace=F.check_no(50), paid_on="2026-03-02", claims=[
        {"pcn": F.claim_id(100 + n), "patient_id": f"MEMBER-{n}", "lines": [ln("99214", 240, 120.00, [("CO", "45", 120.00)], allowed=120.00)]} for n in range(25)])
    link, other = F.link_no(1), {"pcn": F.claim_id(9), "patient_id": "MEMBER-OTHER", "lines": [ln("99212", 90, 50, [("CO", "45", 40)], allowed=50.00)]}
    rows = [ema_charge(link, "99214", 240.00, contractual=120.00)]
    for i, (day, freq) in enumerate((("2026-03-28", "1"), ("2026-04-20", "7"))[:times]):
        remit(s, trace=F.check_no(1 + i), paid_on=day, claims=[{"pcn": F.claim_id(1), "pccn": f"PC{i}", "freq": freq, "lines": [
            ln("99214", 240, 120.00, [("CO", "45", 120.00)], allowed=120.00)]}])
        rows.append(pay(link, F.check_no(1 + i), 120.00, "99214", posted=D.fromisoformat(day) + dt.timedelta(days=3)))
    for i, (day, cents) in enumerate((("2026-05-10", 120.00), ("2026-05-25", 100.00))[2 - times:]):
        remit(s, trace=F.check_no(5 + i), paid_on=day, claims=[other], plb=[("WO", F.claim_id(1), cents)])
        if i < posted:
            rows.append(pay(link, F.check_no(5 + i), -cents, "99214", posted=D.fromisoformat(day) + dt.timedelta(days=3)))
    rows += [pay(link, trace, cents, "99214", posted=posted) for trace, cents, posted in books] + [later(posted=D(2026, 6, 20))]
    load(s, ledger, tmp_path, rows, [F.ar_row(claim=F.claim_id(1), link=link, svc=dt.date.fromisoformat(ln()["svc"]), current=current, aging=D(2026, 6, 15))])
    detect.Detector(s, run_id="r1", today="2026-06-30").run()
    s.conn.row_factory = None
    cols = [r[1] for r in s.conn.execute("PRAGMA table_info(findings)")]
    return [dict(zip(cols, r)) for r in s.conn.execute("SELECT * FROM findings WHERE signal='TAKEBACK' AND COALESCE(stale,0)=0")]


def test_a_part_that_came_back_on_a_check_ema_alone_shows_is_no_work(ema_kind, es, ledger, tmp_path):
    """The remittances leave $20.00 of the visit paid. EMA posted both takebacks and, between the two, a payment of $100.00 whose remittance is not
    on file: it holds the $120.00 of the newest answer with nothing open. So the part is settled, with EMA's postings as its
    proof, as a whole payment taken back is. (Money EMA alone shows after the takeback closes the item as repaid, as before.)"""
    got = twice_paid(es, ledger, tmp_path, ("PAPER-778", 100.00, D(2026, 5, 15)))
    assert got and all((r["work_state"], r["state_rule"]) == ("done", "takeback_netted") for r in got), [(r["shortfall_cents"], r["work_state"], r["state_rule"]) for r in got]
    part = [json.loads(r["evidence"]) for r in got if json.loads(r["evidence"]).get("taken_part")]
    assert [(e["taken_cents"], e["netted"]["kind"], e["netted"]["ema_cents"], e["netted"]["net_cents"], e["netted"]["gap_cents"]) for e in part] == [
        (10000, "ema", 12000, 2000, 10000)], part
    f = next(r for r in got if json.loads(r["evidence"]).get("taken_part"))
    told = story.explain(es.conn, f["finding_id"], today="2026-06-30")
    assert "EMA posted the takebacks and holds $120.00" in f["state_basis"] and "no 835 on file" in f["state_basis"], f["state_basis"]
    assert "returned a duplicate payment" in told["verdict"]["sentence"] or "Part of a correction" in told["verdict"]["sentence"], told["verdict"]
    assert not sc.self_audit(es.conn, today="2026-06-30", force=True)["wasted_n"]


@pytest.mark.parametrize("books,current,times", [((), 100.0, 2), ((("PAPER-778", 60.00, D(2026, 5, 15)),), 40.0, 2), ((("PAPER-778", 100.00, D(2026, 5, 15)),), 0.0, 1)],
                         ids=["EMA holds what the remittances leave", "a part of it came back", "one payment, never paid again"])
def test_a_part_ema_shows_no_full_payment_for_stays_work(ema_kind, es, ledger, tmp_path, books, current, times):
    """Controls: EMA holds less than the newest answer paid; and a service the remittances show paid once is no correction, whatever EMA holds."""
    got = twice_paid(es, ledger, tmp_path, *books, current=current, times=times)
    assert got and not any(r["state_rule"] == "takeback_netted" or "netted" in json.loads(r["evidence"]) for r in got), got
    assert [(r["shortfall_cents"], r["work_state"], r["state_rule"]) for r in got if json.loads(r["evidence"]).get("taken_part")] == [(10000, "work_now", "fees")], got


def test_a_part_whose_takeback_nobody_posted_in_ema_stays_work(ema_kind, es, ledger, tmp_path):
    """EMA posted the first takeback and not the second: it holds $120.00 with nothing open only because nobody posted the $100.00
    the payer took since, which is on a remittance on file. The item said EMA had posted the takebacks and was done, and the
    $100.00 left the list."""
    got = twice_paid(es, ledger, tmp_path, posted=1)
    part = [r for r in got if json.loads(r["evidence"]).get("taken_part")]
    assert [(r["shortfall_cents"], r["work_state"], r["state_rule"]) for r in part] == [(10000, "work_now", "fees")], got
    assert not any("netted" in json.loads(r["evidence"]) for r in part), part
