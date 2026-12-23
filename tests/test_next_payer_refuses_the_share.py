"""
A next payer that refused the share the first payer left, on an answer whose claim status does not say it answered as second payer
(detect._refused_after_first, 23 Dec 2026). Nobody worked that money: it was on no list, and the weekly self-check counted it as missed.

- The whole claim refused (claim status 4) after another payer had paid every service of it: the rule for whole refused claims lets
  such a claim go, as every service of it is paid.
- The share refused as a duplicate (CO-18): the duplicates rule read the first payer's payment as the payment it duplicates.
- A refused share of a G2211: the line rules leave the code out whoever refuses it.

One item for each service, worth what is left of its share, as when the same answer comes with claim status 2 (DN7,
tests/test_second_payer_denies_the_share.py): the tests of that file that say what a refused share is worth and what closes it are run here
again, with the whole claim refused.

Every row is invented (the builders of tests/test_detect_second_payer_more.py). Each test runs on the server's file store, the compact
in-memory store a serverless run works on, and that store's image saved and opened again.
"""
from __future__ import annotations

import datetime as dt
import functools
import json

import pytest

from remitwatch import actions, states
from tests import ema_fixtures as F
from tests import test_second_payer_denies_the_share as T
from tests.test_detect_second_payer_more import (ME, W, _env, ar, ema_claim, failing_checks, first_payer, late, remit, w)  # noqa: F401
from tests.test_second_payer_denies_the_share import PENDING, audited

D = dt.date
S, TODAY = "2026-03-02", "2026-05-25"
CIGNA, BLUE = "CIGNA TEST", "BLUE CROSS TEST"


def refused(code="99213", charge=150, left=30, reason="16", **more):
    """A line the next payer paid nothing of: `left`, the share, for a reason of its own, the rest the first payer's adjudication."""
    return (S, code, charge, 0, [("CO", reason, left), ("OA", "23", charge - left)], more)


def answers(w, lines, *, on="2026-05-20", status="4", payer=CIGNA, n=8, check=208):
    return remit(w.s, trace=F.check_no(check), paid_on=on, payer=payer, status=status,
                 claims=[{"pcn": F.claim_id(n), "last": ME[0], "first": ME[1], "lines": lines}])


def ema(w, *more):
    """EMA's reports: the visit's charge and Blue Cross's payment, $30 open, Cigna on file as second payer, and no answer of Cigna's."""
    w.load(ema_claim(8, **PENDING) + [r for rows in more for r in rows] + [late(D(2026, 5, 22))], [ar(8)])


def live(w) -> list[tuple]:
    """The items the rules raise today: (signal, code, payer group, state, cents)."""
    return sorted((f["signal"], f["procedure_code"], f["payer_group"], f["work_state"], f["shortfall_cents"])
                  for f in w.items("COALESCE(stale, 0) = 0"))


def missed(w) -> list[tuple]:
    """What the weekly self-check finds on no list."""
    return [x for x in audited(w, TODAY) if x[0] == "gap"]


SHARE = [("DENIED_MISSING_INFO", "99213", "Cigna", "work_now", 3000)]
COPY = [("DENIED_DUPLICATE_UNPAID", "99213", "Cigna", "work_now", 3000)]
NEVER_BILLED = ("SECONDARY_NOT_BILLED", "99213", "Anthem / BCBS", "work_now", 3000)


@pytest.mark.parametrize("with_ema", [True, False], ids=["ema", "no_ema"])
@pytest.mark.parametrize("reason,want", [("16", SHARE), ("18", COPY)], ids=["information_missing", "a_duplicate"])
@pytest.mark.parametrize("status", ["4", "2"], ids=["the_whole_claim", "as_second_payer"])
def test_the_refused_share_is_listed(w, status, reason, want, with_ema):
    """Blue Cross paid $90 of the visit and left $30 on the patient; Cigna, the second payer, refused it."""
    first_payer(w, 8)
    answers(w, [refused(reason=reason)], status=status)
    if with_ema:
        ema(w)
    w.run(TODAY)
    assert live(w) == want, live(w)
    assert missed(w) == [] and failing_checks(w, TODAY) == [], audited(w, TODAY)
    it = w.items("COALESCE(stale, 0) = 0")[0]
    share = json.loads(it["evidence"])["second_share"]
    assert (share["first_payer"], share["first_paid_on"], share["share"], share["left_cents"]) == ("Anthem / BCBS", "2026-04-01", "coinsurance", 3000), share
    assert "the patient's share the primary left, $30.00" in it["hint"] and "never a Medicaid member" in it["hint"], it["hint"]


def test_a_duplicate_refused_as_if_by_the_first_payer_is_listed(w):
    """The same answer with claim status 1: the first payer's payment is no earlier answer of Cigna's."""
    first_payer(w, 8)
    answers(w, [refused(reason="18")], status="1")
    ema(w)
    w.run(TODAY)
    assert live(w) == COPY and missed(w) == [], (live(w), missed(w))


@pytest.mark.parametrize("status", ["4", "2", "1"])
@pytest.mark.parametrize("paid_as", ["2", "1"], ids=["as_second_payer", "as_if_the_first"])
def test_a_duplicate_of_a_share_its_payer_paid_is_no_work(w, paid_as, status):
    """Cigna paid the $30 on May 10, saying it paid after Blue Cross (OA-23) with claim status 2, or with 1 as some supplements do. It
    refuses a copy of the claim on May 20: nothing is owed."""
    first_payer(w, 8)
    answers(w, [(S, "99213", 150, 30, [("OA", "23", 120)], {})], on="2026-05-10", status=paid_as)
    answers(w, [refused(reason="18")], status=status, check=209)
    w.run(TODAY)
    assert live(w) == [], live(w)


@pytest.mark.parametrize("status", ["4", "2", "1"])
def test_a_share_refused_twice_is_one_item(w, status):
    """Refused for missing information on May 10, and the claim sent again refused as a duplicate on May 20: the $30 is one item."""
    first_payer(w, 8)
    answers(w, [refused()], on="2026-05-10", status=status)
    answers(w, [refused(reason="18")], status=status, check=209)
    ema(w)
    w.run(TODAY)
    assert live(w) == SHARE and missed(w) == [], (live(w), missed(w))


@pytest.mark.parametrize("status", ["4", "2", "1"])
def test_a_payment_already_made_is_no_payment_of_the_share(w, status):
    """Cigna refused the visit saying payment was already made for it (CO-151 with remark M86). Blue Cross's $90 is the payment on the
    bill, and none of Cigna's: the $30 is still Cigna's to pay."""
    first_payer(w, 8)
    tk = answers(w, [refused(reason="151")], status=status)
    w.conn.execute("INSERT INTO remarks (transaction_key, claim_key, line_key, level, code) SELECT transaction_key, claim_key, line_key, 'line', 'M86' "
                   "FROM lines WHERE transaction_key = ?", (tk,))
    w.conn.commit()
    w.run(TODAY)
    assert live(w) == [("DENIED_FREQUENCY", "99213", "Cigna", "work_now", 3000)], live(w)


def test_a_refused_claim_the_practice_voided_asks_for_nothing(w):
    first_payer(w, 8)
    tk = answers(w, [refused()])
    w.conn.execute("UPDATE claims SET claim_frequency_code = '8' WHERE transaction_key = ?", (tk,))
    w.conn.commit()
    assert w.run(TODAY)._refused_after_first() == frozenset()
    assert live(w) == [], live(w)


@pytest.mark.parametrize("code,charge", [("G8427", 0.01), ("G2211", 20), ("99024", 5)], ids=["a_quality_code", "the_g2211", "a_post_op_visit"])
def test_a_line_with_nothing_to_ask_for_holds_nothing_back(w, code, charge):
    """The claim to Cigna carries a line Blue Cross's remittance does not name, one nobody asks for on its own (a quality code charged a cent, a
    G2211, a post-operative visit): the visit's share is listed all the same."""
    first_payer(w, 8)
    answers(w, [refused(), (S, code, charge, 0, [("CO", "16", charge)], {})])
    w.run(TODAY)
    assert [x for x in live(w) if x[1] == "99213"] == SHARE, live(w)


def _visit_and_g2211(w):
    first_payer(w, 8, lines=[(S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000}),
                             (S, "G2211", 20, 12, [("CO", "45", 4), ("PR", "2", 4)], {"allowed_cents": 1600})])


@pytest.mark.parametrize("status", ["4", "2", "1"])
def test_the_share_of_a_g2211_is_listed(w, status):
    """Blue Cross paid the G2211 beside the visit and left $4 of it. Cigna owes that as it owes the visit's $30: no rule of its own for
    the code was asked."""
    _visit_and_g2211(w)
    answers(w, [refused(), refused("G2211", 20, 4)], status=status)
    ema(w, ema_claim(8, cpt="G2211", amount=20, paid=12, co45=4, **PENDING))
    w.run(TODAY)
    assert live(w) == sorted([*SHARE, ("DENIED_MISSING_INFO", "G2211", "Cigna", "work_now", 400)]), live(w)
    assert missed(w) == [], missed(w)


def test_a_g2211_the_first_payer_refused_is_nothing_to_ask_for(w):
    """Blue Cross paid the visit and refused the G2211: Cigna refused a claim whose one paid service left $30, and that is the item."""
    first_payer(w, 8, lines=[(S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000}),
                             (S, "G2211", 20, 0, [("CO", "97", 20)], {})])
    answers(w, [refused(), refused("G2211", 20, 20)])
    w.run(TODAY)
    assert [x for x in live(w) if x[2] == "Cigna"] == SHARE, live(w)


@pytest.mark.parametrize("status", ["4", "2"])
def test_a_service_both_payers_refused_is_the_first_payers_item(w, status):
    """Blue Cross paid the visit and refused the biopsy; Cigna refused the whole claim. The biopsy is asked of Blue Cross, which owes it,
    and the $30 of the visit of Cigna."""
    first_payer(w, 8, lines=[(S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000}),
                             (S, "11102", 200, 0, [("CO", "16", 200)], {})])
    answers(w, [refused(), refused("11102", 200, 200)], status=status)
    w.run(TODAY)
    assert [x for x in live(w) if x[2] == "Cigna"] == SHARE, live(w)
    assert [x[:4] for x in live(w) if x[2] != "Cigna"] == [("DENIED_MISSING_INFO", "11102", "Anthem / BCBS", "work_now")], live(w)
    assert missed(w) == [], missed(w)


def test_a_service_the_first_payer_never_answered_stays_the_claims_own_item(w):
    """Blue Cross's remittance names the visit alone; Cigna refused the visit and the biopsy as one claim. Nobody paid the biopsy: the
    claim's own item asks for it, as before, and the visit's share is no second item for the same claim."""
    first_payer(w, 8)
    answers(w, [refused(), refused("11102", 200, 200)])
    w.run(TODAY)
    assert [(s, st) for s, _c, g, st, _x in live(w) if g == "Cigna"] == [("CLAIM_DENIED_UNPAID", "work_now")], live(w)


def test_each_service_of_a_refused_claim_is_an_item_of_its_share(w):
    """Two services, both paid by Blue Cross, $30 and $25 left; Cigna refused the claim: two shares, and no item for the whole claim."""
    first_payer(w, 8, lines=[(S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000}),
                             (S, "11102", 200, 100, [("CO", "45", 75), ("PR", "2", 25)], {"allowed_cents": 12500})])
    answers(w, [refused(), refused("11102", 200, 25)])
    w.run(TODAY)
    assert live(w) == sorted([*SHARE, ("DENIED_MISSING_INFO", "11102", "Cigna", "work_now", 2500)]), live(w)
    assert missed(w) == [], missed(w)


def test_two_units_one_of_them_paid_stay_the_claims_own_item(w):
    """The claim bills the biopsy on two lines and Blue Cross answered one: the other is unpaid by everyone, the claim's own item."""
    first_payer(w, 8, lines=[(S, "11102", 200, 100, [("CO", "45", 75), ("PR", "2", 25)], {"allowed_cents": 12500})])
    answers(w, [refused("11102", 200, 25), refused("11102", 200, 25)])
    w.run(TODAY)
    assert [(s, st) for s, _c, g, st, _x in live(w) if g == "Cigna"] == [("CLAIM_DENIED_UNPAID", "work_now")], live(w)


@pytest.mark.parametrize("payer,status", [(BLUE, "4"), (BLUE, "1"), ("KENTUCKY MEDICAID", "4"), ("KENTUCKY MEDICAID", "2")])
def test_what_is_no_next_payers_refusal(w, payer, status):
    """Blue Cross refusing a copy of the claim it paid itself: its share is still Cigna's to be asked for. Medicaid, which pays after the
    others only up to its own price: its refusal of a share is no item, and is read apart."""
    first_payer(w, 8)
    answers(w, [refused(reason="18")], status=status, payer=payer)
    ema(w)
    assert w.run(TODAY)._refused_after_first() == frozenset()
    assert [x for x in live(w) if x[3] != "done"] == ([NEVER_BILLED] if payer == BLUE else []), live(w)


def test_a_payer_that_paid_first_itself_refused_a_copy(w):
    """Blue Cross and Cigna each paid the visit as if first (two plans, each taking itself for the first). Cigna's refusal of a copy, on
    May 20, is of its own answer: no share of Blue Cross's is asked for."""
    first_payer(w, 8)
    answers(w, [(S, "99213", 150, 80, [("CO", "45", 50), ("PR", "2", 20)], {"allowed_cents": 10000})], on="2026-05-10", status="1")
    answers(w, [refused(reason="18")], check=209)
    w.run(TODAY)
    assert [x for x in live(w) if x[2] == "Cigna"] == [], live(w)


def test_a_refusal_before_the_first_payer_answered_is_no_refusal_of_its_share(w):
    """Cigna refused the claim on March 20, before Blue Cross had answered it: the claim's own item, and then Cigna is still to be asked for
    the $30 Blue Cross left on April 1."""
    answers(w, [refused(left=150, reason="22")], on="2026-03-20")
    first_payer(w, 8)
    ema(w)
    w.run(TODAY)
    assert NEVER_BILLED in live(w), live(w)
    assert [x for x in live(w) if x[0].startswith("DENIED")] == [], live(w)


def test_a_refusal_after_its_own_payment_was_taken_back_is_of_no_share_yet(w):
    """Cigna paid the visit as if it paid first, took that back and refused the claim on March 20: another insurer pays first. Blue Cross
    answered on April 1, so Cigna has never been asked for the $30 it left."""
    answers(w, [(S, "99213", 150, 80, [("CO", "45", 50), ("PR", "2", 20)], {"allowed_cents": 10000})], on="2026-03-10", status="1", check=304)
    answers(w, [(S, "99213", -150, -80, [("CO", "45", -50), ("PR", "2", -20)], {"allowed_cents": -10000})], on="2026-03-16", status="22", check=305)
    answers(w, [refused(left=150, reason="22")], on="2026-03-20")
    first_payer(w, 8)
    ema(w)
    assert w.run(TODAY)._refused_after_first() == frozenset()
    assert NEVER_BILLED in live(w) and missed(w) == [], (live(w), missed(w))


@pytest.mark.parametrize("status", ["4", "2"])
def test_a_share_put_on_the_patient_since_asks_for_no_work(w, status):
    """Cigna refused the $30, received the claim again and put the $30 on the patient: it owes nothing. The item stood on Work now, worth
    $0.00, with "work its answer" (two such items were found on 23 Dec 2026)."""
    first_payer(w, 8)
    answers(w, [refused(reason="29")], on="2026-04-10", status=status)
    tk = answers(w, [(S, "99213", 150, 0, [("OA", "23", 120), ("PR", "2", 30)])], status="2", check=209)
    w.conn.execute("UPDATE claims SET received_date = '2026-05-02' WHERE transaction_key = ?", (tk,))
    w.conn.commit()
    w.run(TODAY)
    assert live(w) == [("DENIED_TIMELY_FILING", "99213", "Cigna", "done", 0)], live(w)
    (item,) = w.items("COALESCE(stale, 0) = 0 AND payer_group = 'Cigna'")
    assert states.state_of(w.conn, dict(item), today=TODAY)["work_state"] == "done"
    # with money still owed on it, the same answer is one to work: only an item worth nothing is let go
    owed = states.state_of(w.conn, dict(item, shortfall_cents=1200), today=TODAY)
    assert (owed["work_state"], owed["rule"]) == ("work_now", "work_answered"), owed["state_basis"]


TAKEN = {"posted_and_taken_back_after": ([(3000, 21), (-3000, 23)], 3000), "a_part_kept": ([(3000, 21), (-2000, 23)], 2000),
         "posted_before_taken_back_after": ([(3000, 11), (-3000, 23)], 3000), "paid_again": ([(3000, 11), (-3000, 23), (3000, 24)], None)}


@pytest.mark.parametrize("posts,left", TAKEN.values(), ids=TAKEN)
@pytest.mark.parametrize("status", ["4", "2"], ids=["the_whole_claim", "as_second_payer"])
def test_a_payment_ema_took_off_again_pays_no_share(w, status, posts, left):
    """Cigna refused the $30 on May 20. EMA posted a payment of Cigna's that no remittance on file carries, and took it off again: the
    share is as unpaid as before, less what was kept (23 Dec 2026: two shares were on no list, though EMA held them open)."""
    first_payer(w, 8)
    answers(w, [refused()], status=status)
    w.load(ema_claim(8, **PENDING) + [T._on_paper(c, day=d) for c, d in posts] + [late(D(2026, 5, 24))], [ar(8, current=(left or 0) / 100)])
    w.run(TODAY)
    assert live(w) == ([(*SHARE[0][:4], left)] if left else []), live(w)
    assert missed(w) == [], missed(w)


@pytest.mark.parametrize("person", [None, "in_progress", "appealed"], ids=["nobody", "started", "sent"])
def test_the_claims_item_a_person_works_is_not_doubled(w, person):
    """Blue Cross put the whole visit on the deductible, paying nothing: the refused claim's own item, as before. It pays the visit in
    June, $90 of it, leaving $30: the item of the claim is closed, or stays with the person who works it, and is never listed beside a
    second one for the same money in Work now."""
    first_payer(w, 8, lines=[(S, "99213", 150, 0, [("CO", "45", 30), ("PR", "1", 120)], {"allowed_cents": 12000})])
    answers(w, [refused(left=120)])
    w.run(TODAY)
    assert [(x[0], x[3]) for x in live(w) if x[2] == "Cigna"] == [("CLAIM_DENIED_UNPAID", "work_now")], live(w)
    if person:
        fid = w.items("signal = 'CLAIM_DENIED_UNPAID'")[0]["finding_id"]
        assert actions.apply_status(w.conn, fid, person, "Called Cigna", None, "Biller One", at="2026-05-26T15:00:00+00:00")
        w.conn.commit()
    remit(w.s, trace=F.check_no(300), paid_on="2026-06-10", payer=BLUE, claims=[{"pcn": F.claim_id(8), "last": ME[0], "first": ME[1], "lines": [
        (S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000})]}])
    w.run("2026-06-15")
    assert len([x for x in live(w) if x[2] == "Cigna" and x[3] == "work_now"]) <= 1, live(w)


# ---- what a second reader proved on 23 Dec 2026: the same share on two items, a worked item that vanished, and shares on none
VISIT = (S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000})
BIOPSY = refused("11102", 200, 200)


def cigna(w) -> list[tuple]:
    return [(s, st, c) for s, _c, g, st, c in live(w) if g == "Cigna"]


def works(w, status, day):
    """A person records `status` on the one item of Cigna's, at 11 in the morning of `day`."""
    (f,) = w.items("payer_group = 'Cigna' AND COALESCE(stale, 0) = 0")
    assert actions.apply_status(w.conn, f["finding_id"], status, "Called Cigna", None, "Biller One", at=f"{day}T15:00:00+00:00")
    w.conn.commit()


def blue(w, claims, *, on, check, payer=BLUE):
    who = {"pcn": F.claim_id(8), "last": ME[0], "first": ME[1]}
    return remit(w.s, trace=F.check_no(check), paid_on=on, payer=payer, claims=[{**who, **c} for c in claims])


def _contract(w):
    """Blue Cross took the whole biopsy as its contract's reduction (CO-45 with remark N381): on no list of its own."""
    first_payer(w, 8, lines=[VISIT, (S, "11102", 200, 0, [("CO", "45", 200)], {})])
    w.conn.execute("INSERT INTO remarks (transaction_key, claim_key, line_key, level, code) SELECT transaction_key, claim_key, line_key, 'line', 'N381' "
                   "FROM lines WHERE procedure_code = '11102'")
    answers(w, [refused(), BIOPSY])


def _undone(w):
    """Blue Cross refused the biopsy and took that answer back, with no new one."""
    no = (S, "11102", 200, 0, [("CO", "16", 200)], {})
    first_payer(w, 8, lines=[VISIT, no])
    blue(w, [dict(status="22", lines=[(S, "11102", -200, 0, [("CO", "16", -200)], {})])], on="2026-04-20", check=310)
    answers(w, [refused(), BIOPSY])


def _copy(status):
    """Blue Cross never answered the biopsy. Cigna refused both on May 1, and the visit alone as a duplicate on May 20."""
    def put(w):
        first_payer(w, 8)
        answers(w, [refused(), BIOPSY], on="2026-05-01")
        answers(w, [refused(reason="18")], status=status, check=209)
    return put


TWICE = {"the_first_payers_contract": _contract, "a_refusal_taken_back": _undone, "a_copy_refused_whole": _copy("4"),
         "a_copy_refused_as_second": _copy("2"), "a_copy_refused_as_first": _copy("1")}


@pytest.mark.parametrize("put", TWICE.values(), ids=TWICE)
def test_a_share_the_claims_own_item_holds_is_no_second_item(w, put):
    """The rule for whole refused claims lists the claim (nobody answered the biopsy so that it is settled), at the $30 left of the visit:
    the visit's line is no item beside it. The $30 stood on Work now twice."""
    put(w)
    w.run(TODAY)
    assert cigna(w) == [("CLAIM_DENIED_UNPAID", "work_now", 3000)], live(w)
    assert missed(w) == [], missed(w)


def test_a_deductible_beside_a_service_nobody_answered_stays_the_claims(w):
    """Blue Cross put the visit on the deductible, paid the wart and never answered the biopsy. Cigna refused the visit and the biopsy: the
    claim's own item asks for both, and the visit's $120 is no second item beside it."""
    first_payer(w, 8, lines=[(S, "99213", 150, 0, [("CO", "45", 30), ("PR", "1", 120)], {"allowed_cents": 12000}),
                             (S, "17110", 180, 100, [("CO", "45", 80)], {"allowed_cents": 10000})])
    answers(w, [refused(left=120), BIOPSY])
    assert w.run(TODAY)._refused_after_first() == frozenset()
    assert [x[:2] for x in cigna(w)] == [("CLAIM_DENIED_UNPAID", "work_now")], live(w)


@pytest.mark.parametrize("person,state", [("in_progress", "work_now"), ("appealed", "waiting"), ("dismissed", "accepted")])
def test_the_claims_item_a_person_works_keeps_the_share(w, person, state):
    """Cigna refused the visit and the biopsy; a person works the claim's item. Blue Cross then refuses the biopsy (bundled), so each service
    of Cigna's claim is paid or refused elsewhere: the $30 stays on the person's item, whatever they decided, and comes back on no other."""
    first_payer(w, 8)
    answers(w, [refused(), BIOPSY], on="2026-05-01")
    w.run("2026-05-02")
    works(w, person, "2026-05-02")
    blue(w, [dict(lines=[(S, "11102", 200, 0, [("CO", "97", 200)], {})])], on="2026-05-10", check=300)
    w.run(TODAY)
    assert [x[:2] for x in cigna(w)] == [("CLAIM_DENIED_UNPAID", state)], live(w)


@pytest.mark.parametrize("status", ["4", "2"])
@pytest.mark.parametrize("person,state,copy_on,apart", [
    ("appealed", "waiting", "2026-05-12", False), ("appealed", "waiting", "2026-05-20", True), ("dismissed", "accepted", "2026-05-12", True)],
    ids=["before_the_work", "after_the_work", "let_go"])
def test_a_copy_refused_after_a_persons_work_is_seen(w, person, state, copy_on, apart, status):
    """A person works the claim's item on May 15. The visit alone refused again after that is an item of its own, so that the person sees it
    (as a claim refused again is); one refused before that day, whose remittance came late, is part of what they work. An item a person let
    go holds nothing: the share stays in sight."""
    first_payer(w, 8)
    answers(w, [refused(), BIOPSY], on="2026-05-01")
    w.run("2026-05-02")
    works(w, person, "2026-05-15")
    answers(w, [refused(reason="18")], on=copy_on, status=status, check=209)
    w.run(TODAY)
    assert cigna(w) == [("CLAIM_DENIED_UNPAID", state, 3000)] + [("DENIED_DUPLICATE_UNPAID", "work_now", 3000)] * apart, live(w)


@pytest.mark.parametrize("person", [None, "in_progress"], ids=["nobody", "started"])
def test_the_shares_item_a_person_works_is_never_withdrawn(w, person):
    """The visit's share was refused first and a person works its item; Cigna then refuses the whole claim, the biopsy with it."""
    first_payer(w, 8)
    answers(w, [refused(reason="18")], on="2026-05-01", status="2")
    w.run("2026-05-02")
    if person:
        works(w, person, "2026-05-03")
    answers(w, [refused(), BIOPSY], on="2026-05-12", check=209)
    w.run(TODAY)
    assert (("DENIED_DUPLICATE_UNPAID", "work_now", 3000) in cigna(w)) is bool(person), live(w)


def test_another_payers_refusal_of_the_share_keeps_its_item(w):
    """Cigna refused the visit and the biopsy; a third payer refused the visit's $30 as well: an item of its own, whoever else was asked."""
    first_payer(w, 8)
    answers(w, [refused(), BIOPSY], on="2026-05-01")
    answers(w, [refused()], status="3", payer="AETNA TEST", check=209)
    w.run(TODAY)
    assert cigna(w) == [("CLAIM_DENIED_UNPAID", "work_now", 3000)]
    assert [x[0] for x in live(w) if x[2] == "Aetna"] == ["DENIED_MISSING_INFO"], live(w)


def test_a_refusal_of_a_service_the_claim_does_not_name_keeps_its_item(w):
    """Cigna's refused claim names the visit and the biopsy; its other answer refused the share of a third service of that day."""
    first_payer(w, 8, lines=[VISIT, (S, "17000", 100, 60, [("CO", "45", 20), ("PR", "2", 20)], {"allowed_cents": 8000})])
    answers(w, [refused(), BIOPSY], on="2026-05-01")
    answers(w, [refused("17000", 100, 20)], status="2", check=209)
    w.run(TODAY)
    assert cigna(w) == [("CLAIM_DENIED_UNPAID", "work_now", 3000), ("DENIED_MISSING_INFO", "work_now", 2000)], live(w)


@pytest.mark.parametrize("person", [None, "in_progress", "appealed"], ids=["nobody", "started", "sent"])
@pytest.mark.parametrize("status", ["4", "2"])
def test_the_share_paid_later_as_if_first_closes_the_item(w, status, person):
    """Cigna refused the $30 on May 10 and paid it on May 20, its answer saying it paid first (claim status 1): the item is done, $30 back.
    With the whole claim refused the item left the lists without a word, a person's work with it."""
    first_payer(w, 8)
    answers(w, [refused()], on="2026-05-10", status=status)
    w.run("2026-05-12")
    if person:
        works(w, person, "2026-05-13")
    answers(w, [(S, "99213", 150, 30, [("CO", "45", 120)], {"allowed_cents": 3000})], on="2026-05-20", status="1", check=209)
    w.run(TODAY)
    got = [(f["status"], f["work_state"], int(f["stale"] or 0), f["recovered_cents"]) for f in w.items("payer_group = 'Cigna'")]
    assert got == [("resolved", "done", 0, 3000)], got


@pytest.mark.parametrize("status", ["4", "2"])
def test_a_first_payer_the_remittance_does_not_name(w, status):
    """No payer's name or id on the first payer's remittance, which put the visit on the deductible, took that back and gave it again on one
    day, and paid the biopsy: the run stopped. The two shares are Cigna's to pay."""
    ded = (S, "99213", 150, 0, [("CO", "45", 30), ("PR", "1", 120)], {"allowed_cents": 12000})
    first_payer(w, 8, payer=None, lines=[ded, (S, "11102", 200, 100, [("CO", "45", 75), ("PR", "2", 25)], {"allowed_cents": 12500})])
    blue(w, [dict(status="22", lines=[(S, "99213", -150, 0, [("CO", "45", -30), ("PR", "1", -120)], {"allowed_cents": -12000})]),
             dict(status="1", lines=[ded])], on="2026-04-20", check=301, payer=None)
    answers(w, [refused(left=120), refused("11102", 200, 25)], status=status)
    w.run(TODAY)
    assert cigna(w) == [("DENIED_MISSING_INFO", "work_now", 2500), ("DENIED_MISSING_INFO", "work_now", 12000)], live(w)


@pytest.mark.parametrize("again", [False, True], ids=["answered_once", "the_first_payer_answered_again"])
@pytest.mark.parametrize("status", ["4", "2"])
def test_a_reason_given_for_the_whole_claim_is_its_lines(w, status, again):
    """Cigna gave its reason (CO-16) for the claim, and none on the line."""
    first_payer(w, 8)
    tk = answers(w, [refused()], on="2026-04-20", status=status)
    w.conn.execute("UPDATE adjustments SET line_key = NULL, level = 'claim' WHERE transaction_key = ?", (tk,))
    if again:
        blue(w, [dict(status="22", lines=[(S, "99213", -150, -90, [("CO", "45", -30), ("PR", "2", -30)], {"allowed_cents": -12000})]),
                 dict(status="1", lines=[VISIT])], on="2026-05-10", check=302)
    ema(w)
    w.run(TODAY)
    assert live(w) == SHARE and missed(w) == [], (live(w), missed(w))


@pytest.mark.parametrize("status", ["4", "2"])
def test_a_share_the_claims_own_adjustments_put_on_the_patient_is_no_refusal(w, status):
    """The same, with $30 of Cigna's claim put on its member (PR-1): it owes nothing."""
    first_payer(w, 8)
    tk = answers(w, [(S, "99213", 150, 0, [("CO", "16", 5), ("OA", "23", 115), ("PR", "1", 30)], {})], status=status)
    w.conn.execute("UPDATE adjustments SET line_key = NULL, level = 'claim' WHERE transaction_key = ?", (tk,))
    w.conn.commit()
    w.run(TODAY)
    assert [x for x in live(w) if x[2] == "Cigna"] == [], live(w)


@pytest.mark.parametrize("status", ["4", "2"])
def test_the_claims_reason_is_not_that_of_a_line_with_an_adjustment_of_its_own(w, status):
    """Cigna took the whole visit off itself (OA-23: what Blue Cross's answer left nothing of); its reason for the claim is about another line."""
    first_payer(w, 8)
    tk = answers(w, [(S, "99213", 150, 0, [("OA", "23", 150), ("CO", "16", 30)], {})], status=status)
    w.conn.execute("UPDATE adjustments SET line_key = NULL, level = 'claim' WHERE transaction_key = ? AND reason_code = '16'", (tk,))
    w.conn.commit()
    w.run(TODAY)
    assert cigna(w) == [], live(w)


@pytest.mark.parametrize("status", ["4", "2"])
def test_the_first_payers_own_money_is_no_second_payers(w, status):
    """Blue Cross paid $20 more, its answer naming its own $90 as what was paid before (OA-23). Cigna refused the $30 on May 20."""
    first_payer(w, 8)
    blue(w, [dict(status="1", lines=[(S, "99213", 150, 20, [("OA", "23", 90), ("CO", "45", 40)], {})])], on="2026-04-20", check=303)
    answers(w, [refused()], status=status)
    w.run(TODAY)
    assert live(w) == SHARE, live(w)


@pytest.mark.parametrize("back_on,want", [("2026-05-01", SHARE), ("2026-05-23", [])], ids=["before_the_refusal", "after_it"])
def test_a_payment_taken_back_before_the_refusal_is_no_answer_it_copies(w, back_on, want):
    """Cigna paid the visit as if it paid first, and took that back once Blue Cross was known to pay first. Its refusal of the claim sent to
    it as second payer is of the share. A refusal it gave while its own payment stood is of a copy of that answer."""
    first_payer(w, 8)
    own = (S, "99213", 150, 80, [("CO", "45", 50), ("PR", "2", 20)], {"allowed_cents": 10000})
    answers(w, [own], on="2026-04-10", status="1", check=304)
    answers(w, [(S, "99213", -150, -80, [("CO", "45", -50), ("PR", "2", -20)], {"allowed_cents": -10000})], on=back_on, status="22", check=305)
    answers(w, [refused()])
    w.run(TODAY)
    assert [x for x in live(w) if x[2] == "Cigna" and x[0].startswith("DENIED")] == want, live(w)


def test_a_service_the_first_payer_paid_after_the_refusal_hides_no_share(w):
    """Cigna refused the visit and the biopsy on May 1. Blue Cross had paid the visit, and paid the biopsy on May 10: the visit's $30 is
    listed (on no list before), and the biopsy's $25 was never asked of Cigna."""
    first_payer(w, 8)
    answers(w, [refused(), BIOPSY], on="2026-05-01")
    blue(w, [dict(status="1", lines=[(S, "11102", 200, 100, [("CO", "45", 75), ("PR", "2", 25)], {"allowed_cents": 12500})])], on="2026-05-10", check=306)
    w.run(TODAY)
    assert [x for x in live(w) if x[1] == "99213"] == SHARE and not any(x[0] == "CLAIM_DENIED_UNPAID" for x in live(w)), live(w)


def test_one_payer_under_two_names_refused_a_copy_of_its_own_answer(w):
    """Blue Cross paid the visit. The refusal of a copy comes from the same payer id, under a name of another group."""
    first_payer(w, 8)
    answers(w, [refused(reason="18")])
    for t in ("transactions", "claims", "lines"):
        w.conn.execute(f"UPDATE {t} SET payer_id = 'SAME1'")
    w.conn.commit()
    w.run(TODAY)
    assert [x for x in live(w) if x[2] == "Cigna"] == [], live(w)


@pytest.mark.parametrize("code", ["11102", "%"], ids=["one_line", "every_line"])
def test_a_refused_line_with_no_code_does_not_stop_the_run(w, code):
    """Two lines of a refused claim, one of them (or both) with no code on the remittance: the run stopped on the claim (an older fault)."""
    tk = answers(w, [refused(left=150), BIOPSY])
    w.conn.execute("UPDATE lines SET procedure_code = NULL WHERE transaction_key = ? AND procedure_code LIKE ?", (tk, code))
    w.conn.commit()
    w.run(TODAY)
    assert [x[0] for x in cigna(w)] == ["CLAIM_DENIED_UNPAID"], live(w)


def test_a_share_that_came_after_the_refused_claim_keeps_its_own_item(w):
    """Cigna refused the visit and the biopsy on March 20, before Blue Cross answered the visit on April 1 (never the biopsy), and the visit
    alone on May 20. The claim's item is about the biopsy; the $30 is in no item but the visit's own."""
    answers(w, [refused(left=150), BIOPSY], on="2026-03-20")
    first_payer(w, 8)
    answers(w, [refused()], check=209)
    w.run(TODAY)
    assert ("DENIED_MISSING_INFO", "work_now", 3000) in cigna(w) and len(cigna(w)) == 2, live(w)


def test_a_share_left_after_the_claim_was_refused_is_not_in_its_item(w):
    """Blue Cross paid the visit on April 1 and the wart only on May 10, and never answered the biopsy. Cigna refused all three on May 1, and
    the wart alone on May 20. The claim's item holds the $30 left of the visit, and the wart's own item the $20 left after it."""
    wart = refused("17110", 100, 20)
    first_payer(w, 8)
    answers(w, [refused(), BIOPSY, wart], on="2026-05-01")
    blue(w, [dict(lines=[(S, "17110", 100, 60, [("CO", "45", 20), ("PR", "2", 20)], {"allowed_cents": 8000})])], on="2026-05-10", check=310)
    answers(w, [wart], check=209)
    w.run(TODAY)
    assert sorted(cigna(w)) == [("CLAIM_DENIED_UNPAID", "work_now", 3000), ("DENIED_MISSING_INFO", "work_now", 2000)], live(w)


@pytest.mark.parametrize("status", ["2", "4"])
def test_a_share_the_claims_item_does_not_hold_keeps_its_own_item(w, status):
    """The first payer put the visit on the deductible and never answered the biopsy: the claim's own item has no amount, so the $120 of the
    visit, refused again on May 20, stays on an item that says it."""
    first_payer(w, 8, lines=[(S, "99213", 150, 0, [("CO", "45", 30), ("PR", "1", 120)], {"allowed_cents": 12000}),
                             (S, "17110", 180, 100, [("CO", "45", 80)], {"allowed_cents": 10000})])
    answers(w, [refused(left=120), BIOPSY], on="2026-05-01")
    answers(w, [refused(left=120)], status=status, check=209)
    w.run(TODAY)
    assert sorted(cigna(w), key=str) == [("CLAIM_DENIED_UNPAID", "work_now", None), ("DENIED_MISSING_INFO", "work_now", 12000)], live(w)


def test_a_refusal_with_no_service_lines_and_one_with_them_are_one_item(w):
    """Cigna sent the claim back with no service lines, and then refused the visit by name: the $30 once."""
    first_payer(w, 8)
    tk = answers(w, [refused()], on="2026-05-10")
    w.conn.execute("UPDATE adjustments SET line_key = NULL, level = 'claim' WHERE transaction_key = ? AND reason_code = '16'", (tk,))
    w.conn.execute("DELETE FROM adjustments WHERE transaction_key = ? AND line_key IS NOT NULL", (tk,))
    w.conn.execute("DELETE FROM lines WHERE transaction_key = ?", (tk,))
    answers(w, [refused()], check=209)
    ema(w)
    w.run(TODAY)
    assert sum(c for _s, st, c in cigna(w) if st == "work_now") == 3000 and missed(w) == [], (live(w), missed(w))


# what a refused share is worth and what closes it, as the same answer with claim status 2 is read: that file's own tests, with the whole claim
# refused. (Left out: a first payer known to EMA alone and a service wholly on the deductible, which stay the refused claim's own item)
AGAIN = [
    *[(T.test_the_denial_of_a_recoded_lines_share_is_listed_once, dict(code=c, billed=b, ema_code=e)) for c, b in T.NAMED for e in ("99213", "99212")],
    *[(T.test_what_the_patient_paid_comes_off_a_recoded_lines_share, dict(code="99213", billed=None, ema_code="99213", paid=p, left=x))
      for p, x in ((2000, 1000), (3000, 0))],
    (T.test_a_share_a_person_billed_is_one_item_when_the_second_payer_denies_it, dict(code="99213", billed=None)),
    (T.test_a_first_payer_that_denied_the_service_left_no_share, {}),
    (T.test_the_first_payers_newest_answer_says_what_the_share_is, {}),
    *[(T.test_the_first_payers_own_later_payment_never_pays_the_second_payers_denial, dict(person=p, paid=a, pr=b))
      for p in T.STATE_OF for a, b in ((90, 30), (20, 0))],
    (T.test_the_second_payers_own_payment_still_closes_its_denial_after_the_first_payer_paid_again, {}),
    *[(T.test_a_first_payer_that_takes_its_answer_back_and_answers_again_leaves_the_denial_listed, dict(person=p, paid=a, pr=b, reason=c))
      for p in T.STATE_OF for a, b, c in ((90, 30, "2"), (0, 120, "1"))],
    *[(T.test_the_second_payers_payment_closes_its_denial_when_ema_has_posted_it, dict(person=p)) for p in T.STATE_OF],
    *[(T.test_a_denied_share_stays_listed_when_ema_posts_the_denial, dict(person=p)) for p in T.STATE_OF],
    (T.test_two_denied_lesions_ema_wrote_off_keep_their_own_shares, {}),
]


@pytest.mark.parametrize("test,kw", AGAIN, ids=[f"{t.__name__[5:50]}-{i}" for i, (t, _kw) in enumerate(AGAIN)])
def test_a_refused_claim_is_read_as_the_same_answer_of_a_second_payer(w, monkeypatch, test, kw):
    monkeypatch.setattr(T, "cigna_denies", functools.partial(T.cigna_denies, status="4"))
    test(w, **kw)
