"""
Money on the table keeps the owner's rule 1 (every dollar accounted for, to the cent, each once) where one bill, one check or
one service carries several kinds of money: the defects the second review of the fix round found.

Money to post is judged bill by bill, once: what the payers paid a bill (every remittance, the checks EMA never posted
among them, a later payment EMA already posted, less what a payer took back from a whole payment naming the bill beyond
the bill's own reversals) against what EMA holds on it (less what a payer that sent no remittance posted), so a dollar EMA
holds is credited once, whatever check it came on. Each kind of money is one line per service and per payer whose turn it
is (the first payer's money and the second payer's are two lines). A rule that reads what is owed from EMA's postings, or
counts a line apart, reads the payments EMA never posted too, so the same dollars are never said twice: on a line, in a
note or past their window.

Each scenario states the money it holds; the audit's lines, notes and lines past their window must hold exactly those
dollars, on the right row, on the server's file store, the compact store of the serverless host and that store's image.

Section 7 holds what the verification of the second round found: a check EMA posted is checked whatever day the payer
paid it (Production's first days), a check a recoupment netted to $0 still paid its claims, money a payer paid at the
claim's level is money to post (and answers the claim), a recoupment its own adjustment cancels took nothing, a takeback
naming a corrected claim is taken from it even beside a reversal, a second payer's paper money never hides the primary's,
one of a service's payments EMA keyed twice never pays another service's check, EMA's write-off never cuts the second
payer's balance, and detection's item for an unposted payment holds the audit's line for it.

Section 8 judges each check whole, as detection's own check of unposted payments (ema_checks C4) does: a service's money
to post is on the table only when EMA's postings under its check net short of what the 835 paid under that check, after
what the payment's claims explain. A check EMA posted in full to other lines or claims is a posting to move in EMA, on its
own row; one posted short overall is money to post up to its shortfall; one EMA never posted stays money to post.

Invented data only: made-up claim ids, payers and amounts (the builders of tests/test_selfcheck.py and
tests/test_audit_money_rules.py).
"""
from __future__ import annotations

import csv
import io
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import selfcheck as sc  # noqa: E402
from tests.limits import confirm_filing  # noqa: E402
from tests.test_audit_money_rules import (AFTER, SVC2, _env, _written_off, audit, check, denial, ema_check, gaps,  # noqa: E402,F401
                                          kind, plb, tk_of)
from tests.test_selfcheck import add_item, ema_line, payment, remit  # noqa: E402

NOTE_CENTS = ("unchecked_cents", "paid_twice_cents", "nolines_cents", "filed_late_cents", "explained_cents", "moved_cents")
# The last day of Aetna's 90 days for a service on SVC2 (Aug 20). Aetna's rule does not say how it counts a claim it gets
# second, so its limit runs from the date of service (C22, the owner's default of 2 Dec 2026: stakes.second_limit), as
# detection dates its item and the self-audit dates its line (SB1). On AFTER, the day after, a second payer's share of a
# service on SVC2 is past its window: counted there once, never on the table.
SECOND_LAST = "2026-11-18"


@pytest.fixture(autouse=True)
def _aetnas_ninety_days_are_its_own(monkeypatch):
    """Aetna's 90 days for a claim it gets second end in these tests (SECOND_LAST): its manual says so here. A limit nobody confirmed
    closes nothing (usual_limit), and has tests of its own."""
    confirm_filing(monkeypatch, r"^Aetna$")


# ------------------------------------------------------------------------------------------------------------ the world
def background(c) -> None:
    """What sizes the lines, sent as informational remittances (never checked against EMA's postings): the payer's usual $90
    for 99213 (four paid lines) and its own rate of $120 for 99214 (twenty paid lines), all of February."""
    for i in range(4):
        remit(c, "2026-02-05", f"ZZ00T{400 + i:04d}C001", [("99213", 150, 90, [("CO", "45", 60)], "2026-02-01")], method="NON")
    remit(c, "2026-02-05", "ZZ00T0500C001", [("99214", 200, 120, [("CO", "45", 80)], "2026-02-01")] * 20, method="NON")


def span(c) -> None:
    """EMA's Production covers postings from Jun 1 to Oct 20, 2026: a payment up to Sep 29 is checked against EMA."""
    ema_check(c, "CHK-0", "2026-06-01", "2026-06-01")
    ema_check(c, "CHK-X", "2026-09-05", "2026-10-20")


def accounted(a: dict) -> dict[str, int]:
    """Every dollar the audit says, by row: its lines (on the lists, decided, no item), what its rules counted apart (the
    notes) and its lines past their window (said on the page and in the email as 'Past its window ... $X')."""
    out = {}
    for key, r in a["rows"].items():
        cents = r["listed_cents"] + r["held_cents"] + r["gap_cents"] + sum(r.get(f, 0) for f in NOTE_CENTS)
        if cents:
            out[key] = cents
    for key, p in (a.get("past_window") or {}).items():
        if p.get("cents"):
            out[f"past:{key}"] = int(p["cents"])
    return out


def lines_of(c) -> list[tuple]:
    return sorted((x["key"], x["category"], x["reason"], x["cents"]) for lst in ("gap", "listed", "held") for x in gaps(c, lst=lst))


def run(kind, build, today: str = AFTER) -> tuple[dict, dict]:
    c = kind.conn
    background(c)
    span(c)
    want = build(c)
    kind.reopen()
    return audit(kind.conn, today), want


# ========================================================== 1. EMA's money on a bill is credited once, whatever check it came on
def unmatched_check_posted_and_a_check_posted_short_elsewhere(c) -> dict:
    """Bill 801. A check RemitWatch could not match to EMA's postings pays its 99213 $40, and EMA's 99213 holds that $40
    (EMA posted the check; the match failed). A check EMA matched pays its 99212 $60, and EMA posted only $20 of it. The
    payers paid the bill $100; EMA holds $60: $40 to post, on the 99212."""
    check(c, "2026-09-02", [("ZZ00T0801", SVC2, "99213", 40)])
    posted = check(c, "2026-09-01", [("ZZ00T0801", SVC2, "99212", 60)])
    ema_check(c, "CHK-801", "2026-09-05", "2026-09-05", trace_key=posted)
    ema_line(c, 801, svc=SVC2, cpt="99213", bill="ZZ00T0801", ins_paid=4000, balance=11000, status_class="pending")
    ema_line(c, 801, svc=SVC2, cpt="99212", bill="ZZ00T0801", charges=10000, ins_charges=10000, ins_paid=2000, balance=8000,
             status_class="pending")
    return {"not_posted": 4000}


def posted_on_the_wrong_service_and_a_check_never_posted(c) -> dict:
    """Bill 802. A check EMA matched pays its 99212 $60; EMA posted the $60 on the 99213 by mistake. A check EMA never
    posted pays the 99213 $40. The payers paid the bill $100; EMA holds $60: $40 to post."""
    posted = check(c, "2026-09-01", [("ZZ00T0802", SVC2, "99212", 60)])
    ema_check(c, "CHK-802", "2026-09-05", "2026-09-05", trace_key=posted)
    check(c, "2026-09-02", [("ZZ00T0802", SVC2, "99213", 40)])
    ema_line(c, 802, svc=SVC2, cpt="99213", bill="ZZ00T0802", ins_paid=6000, balance=9000, status_class="pending")
    ema_line(c, 802, svc=SVC2, cpt="99212", bill="ZZ00T0802", charges=10000, ins_charges=10000, ins_paid=0, balance=10000,
             status_class="pending")
    return {"not_posted": 4000}


def never_posted_where_a_second_payer_paid_on_paper(c) -> dict:
    """Bill 803's 99213. The primary paid $90 on a check EMA never posted. The second payer (Aetna) paid its $30 on paper
    (no remittance), and EMA posted that $30 as insurance money from Aetna. EMA holds none of the primary's $90: $90 to
    post."""
    check(c, "2026-09-02", [("ZZ00T0803", SVC2, "99213", 90)])
    ema_line(c, 803, svc=SVC2, cpt="99213", bill="ZZ00T0803", secondary_payer="AETNA", ins_paid=3000, balance=12000,
             last_ins_paid="2026-09-25", status_class="pending", first_charge_posted="2026-08-21")
    payment(c, 803, "2026-09-25", 3000, svc=SVC2, cpt="99213", check="PAPER-803", role="secondary", payer="Aetna")
    return {"not_posted": 9000}


def posted_by_ema_on_another_line_of_the_bill(c) -> dict:
    """Bill 768: a check EMA's postings were never matched to pays its 99213 $40, and a check EMA matched pays its 99212 $60.
    EMA holds all $100 on the 99212 (it posted the $40 there by mistake) and $0 on the 99213. The payers paid $100 and EMA
    holds $100: a line to correct, no money to post."""
    check(c, "2026-09-02", [("ZZ00T0768", SVC2, "99213", 40)])
    posted = check(c, "2026-09-01", [("ZZ00T0768", SVC2, "99212", 60)])
    ema_check(c, "CHK-768", "2026-09-05", "2026-09-05", trace_key=posted)
    ema_line(c, 768, svc=SVC2, cpt="99213", bill="ZZ00T0768", ins_paid=0, balance=15000, status_class="pending")
    ema_line(c, 768, svc=SVC2, cpt="99212", bill="ZZ00T0768", charges=10000, ins_charges=10000, ins_paid=10000, balance=0,
             status_class="paid")
    return {}


BILL_SCENARIOS = {f.__name__: f for f in (unmatched_check_posted_and_a_check_posted_short_elsewhere,
                                          posted_on_the_wrong_service_and_a_check_never_posted,
                                          never_posted_where_a_second_payer_paid_on_paper,
                                          posted_by_ema_on_another_line_of_the_bill)}


@pytest.mark.parametrize("name", list(BILL_SCENARIOS))
def test_what_the_payers_paid_a_bill_less_what_ema_holds_is_the_money_to_post(kind, name):
    a, want = run(kind, BILL_SCENARIOS[name])
    assert accounted(a) == want, (accounted(a), want, lines_of(kind.conn))
    assert a["totals"]["on_table_cents"] == want.get("not_posted", 0)


def test_the_part_of_a_check_ema_posted_short_is_on_its_own_service_beside_a_check_posted_unmatched(kind):
    run(kind, unmatched_check_posted_and_a_check_posted_short_elsewhere)
    assert [(k, cents) for k, _cat, _r, cents in lines_of(kind.conn)] == [("ZZ00T0801|2026-08-20|99212", 4000)], lines_of(kind.conn)


# =================================================================== 2. a check EMA posted after the checked days, or a PLB takeback
def recent_check_posted_in_full_and_an_older_check_posted_short(c) -> dict:
    """Bill 810. A check EMA matched pays its 99212 $60 on Sep 1; EMA posted none of it. A later check EMA matched (Oct 12,
    inside the 21 days before EMA's newest posting) pays its 99213 $90, and EMA posted all of it. $60 to post, on the
    99212."""
    p1 = check(c, "2026-09-01", [("ZZ00T0810", SVC2, "99212", 60)])
    ema_check(c, "CHK-810A", "2026-09-05", "2026-09-05", trace_key=p1)
    p2 = check(c, "2026-10-12", [("ZZ00T0810", SVC2, "99213", 90)])
    ema_check(c, "CHK-810B", "2026-10-14", "2026-10-14", trace_key=p2)
    ema_line(c, 810, svc=SVC2, cpt="99213", bill="ZZ00T0810", ins_paid=9000, balance=0, status_class="paid")
    ema_line(c, 810, svc=SVC2, cpt="99212", bill="ZZ00T0810", charges=10000, ins_charges=10000, ins_paid=0, balance=10000,
             status_class="pending")
    return {"not_posted": 6000}


def primary_posted_short_and_a_recent_second_payer_posted(c) -> dict:
    """Bill 818's 99213 (the common case). The primary paid $90 on Sep 1 on a check EMA matched; EMA posted $60 of it. The
    second payer (Aetna) paid the $30 coinsurance on Oct 12 (inside the 21 days before EMA's newest posting) on a check
    EMA matched and posted in full. The payers paid $120 and EMA holds $90: the primary's $30 is still to post."""
    p1 = check(c, "2026-09-01", [("ZZ00T0818", SVC2, "99213", 90)])
    ema_check(c, "CHK-818A", "2026-09-05", "2026-09-05", trace_key=p1)
    p2 = check(c, "2026-10-12", [("ZZ00T0818", SVC2, "99213", 30)], payer="AETNA")
    ema_check(c, "CHK-818B", "2026-10-14", "2026-10-14", trace_key=p2)
    ema_line(c, 818, svc=SVC2, cpt="99213", bill="ZZ00T0818", ins_paid=9000, balance=3000, status_class="pending")
    return {"not_posted": 3000}


def plb_recoupment_ema_applied_to_its_line(c) -> dict:
    """A check EMA matched pays bill 811's 11102 $100 on Jul 1. On Sep 1 the payer takes the $100 back from a later check
    (an 835 PLB WO naming the bill's claim: no line of its own), and EMA, posting that check, applies the -$100 to bill
    811's 11102. The payer paid the bill $0 net and EMA holds $0: nothing to post. The $100 is the PLB account's (recouped:
    counted beside the table)."""
    lk = remit(c, "2026-07-01", "ZZ00T0811C001", [("11102", 200, 100, [("CO", "45", 100)], "2026-06-20")])[0]
    ema_check(c, "CHK-811", "2026-07-06", "2026-07-06", trace_key=tk_of(c, lk))
    later = remit(c, "2026-09-01", "ZZ00T0812C001", [("99213", 300, 200, [("CO", "45", 100)], "2026-08-20")])[0]
    tk = tk_of(c, later)
    c.execute("UPDATE transactions SET payment_amount_cents = 10000 WHERE transaction_key = ?", (tk,))
    plb(c, tk, "WO", "ZZ00T0811C001", 10000, "TESTCARE HEALTH", "2026-09-01")
    ema_check(c, "CHK-812", "2026-09-05", "2026-09-05", trace_key=tk)
    ema_line(c, 811, svc="2026-06-20", cpt="11102", bill="ZZ00T0811", charges=20000, ins_charges=20000, ins_paid=0,
             contractual=10000, balance=10000, status_class="pending", first_charge_posted="2026-06-21")
    ema_line(c, 812, svc="2026-08-20", cpt="99213", bill="ZZ00T0812", charges=30000, ins_charges=30000, ins_paid=20000,
             contractual=10000, balance=0, status_class="paid", first_charge_posted="2026-08-21")
    return {}


def reversal_whose_carried_balance_a_plb_recovers_and_a_correction_never_posted(c) -> dict:
    """Bill 840's 99213. A check EMA matched paid it $90 on Jul 1, and EMA posted it. On Sep 1 the payer reversed the claim
    (-$90) on a check that carried what it could not take forward (PLB FB, naming no claim), and on a check EMA matched it
    paid the corrected $60, which EMA never posted (it posted the reversal only: its line holds $0). On Sep 10 the payer
    recovered the carried balance from another check (PLB WO naming the claim), which EMA posted as an adjustment of that
    check. The reversal already took the money back from the claim: the payers paid the bill $60 net and EMA holds $0, so
    $60 is to post (never $30: the recovery is not taken from the bill twice)."""
    first = remit(c, "2026-07-01", "ZZ00T0840C001", [("99213", 150, 90, [("CO", "45", 60)], "2026-06-20")])[0]
    ema_check(c, "CHK-840A", "2026-07-06", "2026-07-06", trace_key=tk_of(c, first))
    rev = remit(c, "2026-09-01", "ZZ00T0840C001", [("99213", -150, -90, [("CO", "45", -60)], "2026-06-20")], status="22")[0]
    plb(c, tk_of(c, rev), "FB", "BALANCE FWD 0001", -3000, "TESTCARE HEALTH", "2026-09-01")
    fixed = remit(c, "2026-09-01", "ZZ00T0840C002", [("99213", 150, 60, [("CO", "45", 90)], "2026-06-20")])[0]
    ema_check(c, "CHK-840B", "2026-09-04", "2026-09-04", trace_key=tk_of(c, fixed))
    other = remit(c, "2026-09-10", "ZZ00T0841C001", [("99212", 150, 100, [("CO", "45", 50)], "2026-08-20")])[0]
    tk = tk_of(c, other)
    c.execute("UPDATE transactions SET payment_amount_cents = 7000 WHERE transaction_key = ?", (tk,))
    plb(c, tk, "WO", "ZZ00T0840C001", 3000, "TESTCARE HEALTH", "2026-09-10")
    ema_check(c, "CHK-841", "2026-09-14", "2026-09-14", trace_key=tk)
    ema_line(c, 840, svc="2026-06-20", cpt="99213", bill="ZZ00T0840", ins_paid=0, balance=15000, status_class="pending",
             first_charge_posted="2026-06-21")
    ema_line(c, 841, svc="2026-08-20", cpt="99212", bill="ZZ00T0841", ins_paid=10000, contractual=5000, balance=0,
             status_class="paid", first_charge_posted="2026-08-21")
    return {"not_posted": 6000}


CHECK_SCENARIOS = {f.__name__: f for f in (recent_check_posted_in_full_and_an_older_check_posted_short,
                                           primary_posted_short_and_a_recent_second_payer_posted,
                                           plb_recoupment_ema_applied_to_its_line,
                                           reversal_whose_carried_balance_a_plb_recovers_and_a_correction_never_posted)}


@pytest.mark.parametrize("name", list(CHECK_SCENARIOS))
def test_a_later_payment_ema_posted_or_a_plb_takeback_never_hides_nor_makes_money_to_post(kind, name):
    a, want = run(kind, CHECK_SCENARIOS[name])
    assert accounted(a) == want, (accounted(a), want, lines_of(kind.conn))
    assert a["totals"]["on_table_cents"] == want.get("not_posted", 0)


def test_a_recoupment_ema_applied_to_its_line_is_counted_in_the_plb_account_only(kind):
    a, _want = run(kind, plb_recoupment_ema_applied_to_its_line)
    assert a["plb"]["recouped_cents"] == 10000
    assert a["totals"]["on_table_cents"] == 0


# ============================================================= 3. a second payment, a duplicate, and every cent beside a duplicate
def supplemental_payment_ema_never_posted(c) -> dict:
    """Bill 813's 99213: the payer paid $90 on a check EMA matched and posted, then $20 more on a later check EMA also
    matched (a supplemental payment: another amount, no reversal); EMA posted none of the $20. $20 to post, never a possible
    refund."""
    p1 = check(c, "2026-08-25", [("ZZ00T0813", SVC2, "99213", 90)])
    ema_check(c, "CHK-813A", "2026-08-28", "2026-08-28", trace_key=p1)
    p2 = check(c, "2026-09-10", [("ZZ00T0813", SVC2, "99213", 20)])
    ema_check(c, "CHK-813B", "2026-09-12", "2026-09-12", trace_key=p2)
    ema_line(c, 813, svc=SVC2, cpt="99213", bill="ZZ00T0813", ins_paid=9000, balance=0, status_class="paid")
    return {"gap": 2000, "paid_twice": 0}


def duplicate_payment_on_two_checks_ema_matched(c) -> dict:
    """Bill 820's 99213: the payer paid $90 on a check EMA matched and posted, then the same $90 again on another check EMA
    matched (no reversal); EMA holds $90. Paid twice: a possible refund, never on the table."""
    p1 = check(c, "2026-08-25", [("ZZ00T0820", SVC2, "99213", 90)])
    ema_check(c, "CHK-820A", "2026-08-28", "2026-08-28", trace_key=p1)
    p2 = check(c, "2026-09-10", [("ZZ00T0820", SVC2, "99213", 90)])
    ema_check(c, "CHK-820B", "2026-09-12", "2026-09-12", trace_key=p2)
    ema_line(c, 820, svc=SVC2, cpt="99213", bill="ZZ00T0820", ins_paid=9000, balance=0, status_class="paid")
    return {"gap": 0, "paid_twice": 9000}


def duplicate_payment_on_a_check_ema_never_posted(c) -> dict:
    """Bill 819's 99213: the same duplicate, its second check never posted (so never matched). The same possible refund:
    never $90 on the table only because one check was not matched."""
    p1 = check(c, "2026-08-25", [("ZZ00T0819", SVC2, "99213", 90)])
    ema_check(c, "CHK-819", "2026-08-28", "2026-08-28", trace_key=p1)
    check(c, "2026-09-10", [("ZZ00T0819", SVC2, "99213", 90)])
    ema_line(c, 819, svc=SVC2, cpt="99213", bill="ZZ00T0819", ins_paid=9000, balance=0, status_class="paid")
    return {"gap": 0, "paid_twice": 9000}


def remainder_beside_a_service_paid_twice(c) -> dict:
    """Bill 830's 99213 is paid $90 twice by one payer, on two checks EMA matched; EMA holds $90 on it (paid twice: a
    possible refund of $90) and a -$50 takeback on a 99211 no remittance names. The bill's 835 money is $180 against EMA's
    $40: $90 is the duplicate, and the other $50 is a remainder no service explains, placed on the service the checks paid.
    $140 in all: $90 counted apart and $50 to post."""
    p1 = check(c, "2026-08-25", [("ZZ00T0830", SVC2, "99213", 90)])
    ema_check(c, "CHK-830A", "2026-08-28", "2026-08-28", trace_key=p1)
    p2 = check(c, "2026-09-10", [("ZZ00T0830", SVC2, "99213", 90)])
    ema_check(c, "CHK-830B", "2026-09-12", "2026-09-12", trace_key=p2)
    ema_line(c, 830, svc=SVC2, cpt="99213", bill="ZZ00T0830", ins_paid=9000, balance=0, status_class="paid")
    ema_line(c, 830, svc=SVC2, cpt="99211", bill="ZZ00T0830", charges=5000, ins_charges=5000, ins_paid=-5000, balance=10000,
             status_class="pending")
    return {"gap": 5000, "paid_twice": 9000}


TWICE_SCENARIOS = {f.__name__: f for f in (supplemental_payment_ema_never_posted, duplicate_payment_on_two_checks_ema_matched,
                                           duplicate_payment_on_a_check_ema_never_posted, remainder_beside_a_service_paid_twice)}


@pytest.mark.parametrize("name", list(TWICE_SCENARIOS))
def test_a_service_is_paid_twice_only_by_the_same_amount_from_one_payer_and_every_cent_beside_it_is_placed(kind, name):
    a, want = run(kind, TWICE_SCENARIOS[name])
    p = a["rows"]["not_posted"]
    assert (p["gap_cents"], p["paid_twice_cents"]) == (want["gap"], want["paid_twice"]), (p["gap_cents"], p["paid_twice_cents"],
                                                                                          lines_of(kind.conn))
    assert accounted(a) == {"not_posted": want["gap"] + want["paid_twice"]}, accounted(a)


# =============================================================== 4. the first payer's money and the next payer's on one service
def short_payment_and_money_for_the_second_payer(c) -> dict:
    """Bill 809's 99214 (Sep 15). The primary's own rate for 99214 is $120 (twenty paid lines); it allowed $95 here, paid $65
    and put $30 on OA-209 (the patient cannot be billed for it; it goes to the next payer). EMA posted the $65, wrote the
    rest off (balance $0) and names Aetna as the second payer, never billed. Two payers owe two sums: the primary $25 more
    (below its own rate) and Aetna the $30."""
    lk = remit(c, "2026-09-25", "ZZ00T0809C001", [("99214", 200, 65, [("CO", "45", 105), ("OA", "209", 30)], "2026-09-15",
                                                     {"allowed": 95})])[0]
    ema_check(c, "CHK-809", "2026-09-28", "2026-09-28", trace_key=tk_of(c, lk))
    ema_line(c, 809, svc="2026-09-15", cpt="99214", bill="ZZ00T0809", secondary_payer="AETNA", charges=20000, ins_charges=20000,
             ins_paid=6500, contractual=13500, balance=0, last_ins_paid="2026-09-28", status_class="paid",
             first_charge_posted="2026-09-16")
    payment(c, 809, "2026-09-28", 6500, svc="2026-09-15", cpt="99214")
    return {"short_payments": 2500, "second_payer": 3000}


def short_payment_and_coinsurance_for_the_second_payer(c) -> dict:
    """Bill 815's 99214 (Sep 15). The primary's own rate is $120; it allowed $95 here, paid $65 and left $30 coinsurance
    (PR-2). EMA posted the $65 and the contractual $105; its balance is the $30 coinsurance, for Aetna, the second payer on
    file, never billed. The primary owes $25 more and Aetna the $30."""
    lk = remit(c, "2026-09-25", "ZZ00T0815C001", [("99214", 200, 65, [("CO", "45", 105), ("PR", "2", 30)], "2026-09-15",
                                                     {"allowed": 95})])[0]
    ema_check(c, "CHK-815", "2026-09-28", "2026-09-28", trace_key=tk_of(c, lk))
    ema_line(c, 815, svc="2026-09-15", cpt="99214", bill="ZZ00T0815", secondary_payer="AETNA", charges=20000, ins_charges=20000,
             ins_paid=6500, contractual=10500, balance=3000, last_ins_paid="2026-09-28", status_class="pending",
             first_charge_posted="2026-09-16")
    payment(c, 815, "2026-09-28", 6500, svc="2026-09-15", cpt="99214")
    return {"short_payments": 2500, "second_payer": 3000}


def remainder_placed_on_a_service_whose_balance_is_the_second_payers(c) -> dict:
    """Bill 808. One check pays its 99213 $90 (allowed $120, $30 coinsurance) and its 99212 $60; EMA matched it and holds
    both in full. EMA also holds a $20 takeback on a 99211 no remittance names, so $20 of the bill is missing and is placed
    on the 99213 (the service the check paid most). The 99213's own EMA line is right: $90 paid and a $30 balance for
    Aetna, the second payer on file, never billed. $20 to post and $30 to bill the second payer."""
    lk = remit(c, "2026-09-01", "ZZ00T0808C001", [("99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], SVC2),
                                                  ("99212", 100, 60, [("CO", "45", 40)], SVC2)])[0]
    ema_check(c, "CHK-808", "2026-09-05", "2026-09-05", trace_key=tk_of(c, lk))
    ema_line(c, 808, svc=SVC2, cpt="99213", bill="ZZ00T0808", ins_paid=9000, contractual=3000, balance=3000,
             secondary_payer="AETNA", last_ins_paid="2026-09-05", status_class="pending", first_charge_posted="2026-08-21")
    payment(c, 808, "2026-09-05", 9000, svc=SVC2, cpt="99213")
    ema_line(c, 808, svc=SVC2, cpt="99212", bill="ZZ00T0808", charges=10000, ins_charges=10000, ins_paid=6000, contractual=4000,
             balance=0, status_class="paid", first_charge_posted="2026-08-21")
    ema_line(c, 808, svc=SVC2, cpt="99211", bill="ZZ00T0808", charges=5000, ins_charges=5000, ins_paid=-2000, balance=7000,
             status_class="pending", first_charge_posted="2026-08-21")
    return {"not_posted": 2000, "second_payer": 3000}


def posted_short_with_the_rest_adjusted_off(c) -> dict:
    """Bill 816's 99213: the payer allowed $120, paid $90 and left $30 coinsurance for Aetna (the second payer on file).
    EMA matched the check, posted $60 of it and adjusted $60 off (the $30 contractual and the $30 it did not post), so its
    balance is Aetna's $30. $30 to post and $30 to bill the second payer."""
    lk = remit(c, "2026-09-01", "ZZ00T0816C001", [("99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], SVC2)])[0]
    ema_check(c, "CHK-816", "2026-09-05", "2026-09-05", trace_key=tk_of(c, lk))
    ema_line(c, 816, svc=SVC2, cpt="99213", bill="ZZ00T0816", ins_paid=6000, contractual=6000, balance=3000,
             secondary_payer="AETNA", last_ins_paid="2026-09-05", status_class="pending", first_charge_posted="2026-08-21")
    payment(c, 816, "2026-09-05", 6000, svc=SVC2, cpt="99213")
    return {"not_posted": 3000, "second_payer": 3000}


def money_for_the_second_payer_on_a_check_never_posted(c) -> dict:
    """The primary paid bill 779's 99213 $90 on Sep 10 and put $30 on OA-209 (the patient cannot be billed; it may go to a
    next payer), on a check EMA never posted. EMA names Aetna as the second payer and holds nothing yet. $90 to post and
    $30 for the second payer, whose 90 days from the date of service are still open on its last day (SECOND_LAST)."""
    remit(c, "2026-09-10", "ZZ00T0779C001", [("99213", 150, 90, [("CO", "45", 30), ("OA", "209", 30)], SVC2)])
    ema_line(c, 779, svc=SVC2, cpt="99213", bill="ZZ00T0779", secondary_payer="AETNA", ins_paid=0, balance=15000,
             status_class="pending", first_charge_posted="2026-08-21")
    return {"not_posted": 9000, "second_payer": 3000}


PAYER_SCENARIOS = {f.__name__: f for f in (short_payment_and_money_for_the_second_payer,
                                           short_payment_and_coinsurance_for_the_second_payer,
                                           remainder_placed_on_a_service_whose_balance_is_the_second_payers,
                                           posted_short_with_the_rest_adjusted_off,
                                           money_for_the_second_payer_on_a_check_never_posted)}


# the scenarios whose second payer's share is of a service on SVC2: on the table until Aetna's last day (SECOND_LAST)
ON_SVC2 = {"remainder_placed_on_a_service_whose_balance_is_the_second_payers", "posted_short_with_the_rest_adjusted_off",
           "money_for_the_second_payer_on_a_check_never_posted"}


@pytest.mark.parametrize("name", list(PAYER_SCENARIOS))
def test_the_first_payers_money_and_the_second_payers_on_one_service_are_both_counted_each_once(kind, name):
    """Both payers' money on one service, each counted once. A second payer's share of a service on SVC2 is on the table
    until Aetna's last day (SECOND_LAST); the day after, it is counted once past its window and the first payer's money
    stays as it was."""
    a, want = run(kind, PAYER_SCENARIOS[name], today=SECOND_LAST if name in ON_SVC2 else AFTER)
    assert accounted(a) == want, (accounted(a), want, lines_of(kind.conn))
    assert a["totals"]["on_table_cents"] == sum(want.values())
    if name in ON_SVC2:
        a = audit(kind.conn, AFTER)
        first = {k: v for k, v in want.items() if k != "second_payer"}
        assert accounted(a) == {**first, "past:second_payer": want["second_payer"]}, (accounted(a), lines_of(kind.conn))
        assert a["totals"]["on_table_cents"] == sum(first.values())


# ============================================ 5. a payment EMA never posted, beside a write-off, a denial, a window or a note
def written_off_past_its_window_then_paid_on_a_check_never_posted(c) -> dict:
    """Bill 807's 99213. The payer denied it (CO-197) on Mar 20 and EMA wrote the denial off by its posting rule; the appeal
    window closed on Sep 16. The payer had paid the usual $90 on Sep 10, on a check EMA never posted. One kind of money: $90
    to post. Nothing was lost past a window: the write-off's dollars are that payment."""
    denial(c, 807, svc="2026-03-02", paid_on="2026-03-20")
    _written_off(c, 807, "2026-03-02", "2026-03-20", code="197", cls="auth", group="Testcare Health", payer="TESTCARE HEALTH",
                 status_class="denied")
    check(c, "2026-09-10", [("ZZ00T0807", "2026-03-02", "99213", 90)])
    return {"not_posted": 9000}


def second_payer_past_its_window_on_a_check_posted_short(c) -> dict:
    """Bill 806's 99213. The payer allowed $120, paid $90 on Jul 1 and left $30 coinsurance for Aetna, the second payer on
    file. EMA matched the check but posted $60, so its balance ($60) is the $30 coinsurance and the $30 it did not post.
    Aetna's time from the payment closed before the audit. $30 to post; $30 of the second payer's past its window."""
    lk = remit(c, "2026-07-01", "ZZ00T0806C001", [("99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], "2026-06-20")])[0]
    ema_check(c, "CHK-806", "2026-07-06", "2026-07-06", trace_key=tk_of(c, lk))
    ema_line(c, 806, svc="2026-06-20", cpt="99213", bill="ZZ00T0806", ins_paid=6000, contractual=3000, balance=6000,
             secondary_payer="AETNA", last_ins_paid="2026-07-06", status_class="pending", first_charge_posted="2026-06-21")
    payment(c, 806, "2026-07-06", 6000, svc="2026-06-20", cpt="99213")
    return {"not_posted": 3000, "past:second_payer": 3000}


def timely_write_off_with_no_proof_then_paid_on_a_check_never_posted(c) -> dict:
    """Bill 817's 99213 (Feb 2). Cigna denied it CO-29 on Sep 1 and EMA wrote the denial off by its posting rule; no 837
    proves a timely send. On reconsideration Cigna paid the usual $90 on Sep 10, on a check EMA never posted. One kind of
    money: $90 to post. Nothing was lost to timely filing: the write-off's dollars are that payment."""
    for i in range(4):
        remit(c, "2026-02-05", f"ZZ00T{430 + i:04d}C001", [("99213", 150, 90, [("CO", "45", 60)], "2026-02-01")],
              payer="CIGNA", payer_id="CG001", method="NON")
    denial(c, 817, svc="2026-02-02", paid_on="2026-09-01", carc="29", payer="CIGNA", payer_id="CG001")
    _written_off(c, 817, "2026-02-02", "2026-09-01", code="29", cls="timely", group="Cigna", payer="CIGNA", status_class="denied")
    check(c, "2026-09-10", [("ZZ00T0817", "2026-02-02", "99213", 90)], payer="CIGNA")
    return {"not_posted": 9000}


def written_off_then_paid_too_recently_to_check(c) -> dict:
    """The payer denied bill 777's 99213 (CO-197) on Aug 28 and EMA wrote it off by its posting rule. The payer then paid
    the usual $90 on Oct 10, inside the 21 days before EMA's newest posting: too recent to say EMA never posted it (counted
    apart, not checked). Nothing is left to collect: the write-off's dollars are that payment."""
    denial(c, 777, svc=SVC2, paid_on="2026-08-28")
    _written_off(c, 777, SVC2, "2026-08-28", code="197", cls="auth", group="Testcare Health", payer="TESTCARE HEALTH",
                 status_class="denied")
    check(c, "2026-10-10", [("ZZ00T0777", SVC2, "99213", 90)])
    return {"not_posted": 9000}             # the unchecked note: the payment too recent to check


NOTE_SCENARIOS = {f.__name__: f for f in (written_off_past_its_window_then_paid_on_a_check_never_posted,
                                          second_payer_past_its_window_on_a_check_posted_short,
                                          timely_write_off_with_no_proof_then_paid_on_a_check_never_posted,
                                          written_off_then_paid_too_recently_to_check)}


@pytest.mark.parametrize("name", list(NOTE_SCENARIOS))
def test_a_payment_ema_never_posted_is_never_counted_again_past_a_window_lost_or_still_owed(kind, name):
    a, want = run(kind, NOTE_SCENARIOS[name])
    assert accounted(a) == want, (accounted(a), want, a["past_window"], a["rows"]["denials"]["filed_late_n"], lines_of(kind.conn))
    # the page and the email say the past-window figure: the same dollars
    assert a["totals"]["past_window"]["cents"] == sum(v for k, v in want.items() if k.startswith("past:")), a["totals"]["past_window"]
    assert a["totals"]["on_table_cents"] == sum(v for k, v in want.items() if not k.startswith("past:")) - a["totals"]["unchecked_cents"]


def unsized_write_off_then_paid_on_a_check_never_posted(c) -> dict:
    """Bill 814's 11102 ($200 charged; with the payment below the payer has paid 11102 only twice: no usual payment on file).
    The payer denied it (CO-197) on Aug 28 and EMA wrote it off by its posting rule; the payer then paid $90 on a check EMA
    never posted. $90 to post; the denial was answered with money, so no line of it still needs work."""
    remit(c, "2026-02-05", "ZZ00T0410C001", [("11102", 200, 90, [("CO", "45", 110)], "2026-02-01")], method="NON")
    denial(c, 814, svc=SVC2, paid_on="2026-08-28", code="11102", charge=200)
    ema_line(c, 814, svc=SVC2, cpt="11102", bill="ZZ00T0814", charges=20000, ins_charges=20000, nonroutine=20000,
             noncontractual=20000, balance=0, denial_first_posted="2026-08-28", first_charge_posted=SVC2, status_class="denied")
    c.execute("""INSERT INTO ema_line_reasons (link, svc, cpt, grp, code, reason_class, payer, contractual, noncontractual, rows,
                 first_posted, last_posted) VALUES (814, ?, '11102', 'CO', '197', 'auth', 'TESTCARE HEALTH', 0, 20000, 1, ?, ?)""",
              (SVC2, "2026-08-28", "2026-08-28"))
    c.commit()
    check(c, "2026-09-10", [("ZZ00T0814", SVC2, "11102", 90)])
    return {"not_posted": 9000}


def test_an_unsized_write_off_paid_on_a_check_never_posted_is_no_line_still_needing_work(kind):
    a, want = run(kind, unsized_write_off_then_paid_on_a_check_never_posted)
    assert accounted(a) == want, (accounted(a), want, lines_of(kind.conn))
    d, t = a["rows"]["denials"], a["totals"]
    assert (d["gap_n"], d["unsized_n"], t["on_table_n"]) == (0, 0, 1), (d["gap_n"], d["unsized_n"], t["on_table_n"])
    # counted apart once, as part paid with no usual payment to judge what is left (both rules read the same service)
    assert (d["part_paid_n"], d["part_paid_charge_cents"]) == (1, 20000), d
    w = sc.money_table(kind.conn, AFTER)["words"]
    assert not any("no usual payment on file to size" in x for x in [w["head"], w["today"]] + w["lines"] + w["email"]), w
    assert not sc.meta_get(kind.conn, sc.K_AUDIT)["latest"]["gaps_unsized_n"]


# =================================================================== 6. the lists and the CSV files behind every figure, and the copy
def test_each_figure_opens_its_own_lines_and_dollars_when_two_kinds_share_a_service(kind, tmp_path):
    """Two kinds of money on one service (to post and to collect), listed by items, decided by a person, or with no item:
    every row's listed, held and no-item figures open lists (and CSV files) of exactly their lines and dollars, on the store
    and on the dashboard's copy. Audited on Aetna's last day for bills 808 and 816 (SECOND_LAST, a service on SVC2); the day
    after, their second payer's shares are past their window and every other figure is as it was."""
    from remitwatch import cloud, results
    c = kind.conn
    background(c)
    span(c)
    remainder_placed_on_a_service_whose_balance_is_the_second_payers(c)     # bill 808's 99213: to post and a second payer
    short_payment_and_money_for_the_second_payer(c)
    posted_short_with_the_rest_adjusted_off(c)
    # bill 808's 99213: each kind listed by its own item; bill 816's 99213: a person let both go. A first payer's item holds
    # only the first payer's money: the second payer's share is held by the second payer item (other finding 2 of the
    # money-gaps catalog: a first payer's item, or a person's decision on it, is no work or decision about the next payer)
    lk = c.execute("SELECT line_key FROM lines WHERE patient_control_number = 'ZZ00T0808C001' AND procedure_code = '99213'").fetchone()[0]
    add_item(c, "F-808", signal="REMIT_NOT_POSTED", category="posting", line_key=lk, patient_control_number="ZZ00T0808C001",
             service_date=SVC2, procedure_code="99213", shortfall_cents=2000)
    add_item(c, "F-808S", signal="SECONDARY_NOT_BILLED", category="denial", line_key=lk, patient_control_number="ZZ00T0808C001",
             service_date=SVC2, procedure_code="99213", shortfall_cents=3000)
    lk = c.execute("SELECT line_key FROM lines WHERE patient_control_number = 'ZZ00T0816C001'").fetchone()[0]
    add_item(c, "F-816", line_key=lk, patient_control_number="ZZ00T0816C001", service_date=SVC2, procedure_code="99213",
             status="dismissed", work_state="accepted")
    add_item(c, "F-816S", signal="SECONDARY_NOT_BILLED", category="denial", line_key=lk, patient_control_number="ZZ00T0816C001",
             service_date=SVC2, procedure_code="99213", status="dismissed", work_state="accepted", shortfall_cents=3000)
    kind.reopen()
    c = kind.conn
    a = audit(c, SECOND_LAST)
    on = [r for r in a["rows"].values() if r["kind"] in sc.ON_TABLE_KINDS]
    assert a["totals"]["on_table_cents"] == sum(r["listed_cents"] + r["gap_cents"] for r in on)
    # each kind of money on its own list: the item lists both of bill 808's, a person decided both of bill 816's, and the
    # short payment and the second payer's money on bill 809 have no item
    figures = {(key, lst): (r[f"{lst}_n"], r[f"{lst}_cents"]) for key, r in a["rows"].items() for lst in ("listed", "held", "gap")
               if r[f"{lst}_n"]}
    assert figures == {("not_posted", "listed"): (1, 2000), ("second_payer", "listed"): (1, 3000),
                       ("not_posted", "held"): (1, 3000), ("second_payer", "held"): (1, 3000),
                       ("short_payments", "gap"): (1, 2500), ("second_payer", "gap"): (1, 3000)}, figures
    path = str(tmp_path / "serving.sqlite")
    cloud.build_serving(c, path)
    copy = sqlite3.connect(path)
    try:
        for db in (c, copy):
            for (key, lst), (n, cents) in figures.items():
                ents = results.list_entries(db, f"audit:{lst}:{key}", SECOND_LAST)
                assert (len(ents), sum(e[1] for e in ents)) == (n, cents), (key, lst, ents, n, cents)
                rows = list(csv.reader(io.StringIO(results.list_csv(db, f"audit:{lst}:{key}", today=SECOND_LAST))))[1:]
                got = sum(int(round(float(x[8]) * 100)) for x in rows if x[8])
                assert (len(rows), got) == (n, cents), (key, lst, rows)
    finally:
        copy.close()
    # the day after: bills 808's and 816's second payer's shares are past their window (Aetna's 90 days from the date of
    # service, C22), counted there once; bill 809's (a service on Sep 15) and every other figure stay as they were
    a = audit(c, AFTER)
    figures = {(key, lst): (r[f"{lst}_n"], r[f"{lst}_cents"]) for key, r in a["rows"].items() for lst in ("listed", "held", "gap")
               if r[f"{lst}_n"]}
    assert figures == {("not_posted", "listed"): (1, 2000), ("not_posted", "held"): (1, 3000),
                       ("short_payments", "gap"): (1, 2500), ("second_payer", "gap"): (1, 3000)}, figures
    assert int((a.get("past_window") or {}).get("second_payer", {}).get("cents") or 0) == 6000, a.get("past_window")


# ===================================================== 7. what the verification of the second round found (bills 901 to 992)
def primary_paid_just_before_the_span_then_second_payer_never_posted(c) -> dict:
    """Bill 901's 99213 (service May 4). The primary paid $90 on May 28 on a check EMA posted on Jun 1 (the first posting
    Production holds: its check is matched), so EMA's line holds that $90. The second payer paid $30 on Sep 2 on a check
    EMA never posted. EMA holds none of the $30: $30 to post."""
    lk = remit(c, "2026-05-28", "ZZ00T0901C001", [("99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], "2026-05-04")])[0]
    ema_check(c, "CHK-901", "2026-06-01", "2026-06-01", trace_key=tk_of(c, lk))
    remit(c, "2026-09-02", "ZZ00T0901C001", [("99213", 150, 30, [("OA", "23", 120)], "2026-05-04")], status="2",
          payer="AETNA", payer_id="AE001")
    ema_line(c, 901, svc="2026-05-04", cpt="99213", bill="ZZ00T0901", secondary_payer="AETNA", ins_paid=9000, balance=3000,
             last_ins_paid="2026-06-01", status_class="pending", first_charge_posted="2026-05-05")
    return {"not_posted": 3000}


def paid_before_the_span_taken_back_in_it_and_paid_again_never_posted(c) -> dict:
    """Bill 902's 99213. Paid $90 on May 28 (check posted Jun 1), taken back on Jul 10 on a check EMA posted (EMA holds $0
    now), paid $90 again on Sep 2 on a check EMA never posted. The payers net paid $90; EMA holds $0: $90 to post."""
    lk = remit(c, "2026-05-28", "ZZ00T0902C001", [("99213", 150, 90, [("CO", "45", 60)], "2026-05-04")])[0]
    ema_check(c, "CHK-902a", "2026-06-01", "2026-06-01", trace_key=tk_of(c, lk))
    lk = remit(c, "2026-07-10", "ZZ00T0902C001", [("99213", -150, -90, [("CO", "45", -60)], "2026-05-04")], status="22")[0]
    tk = tk_of(c, lk)
    c.execute("UPDATE transactions SET payment_amount_cents = 5000 WHERE transaction_key = ?", (tk,))
    ema_check(c, "CHK-902b", "2026-07-12", "2026-07-12", trace_key=tk)
    remit(c, "2026-09-02", "ZZ00T0902C001", [("99213", 150, 90, [("CO", "45", 60)], "2026-05-04")])
    ema_line(c, 902, svc="2026-05-04", cpt="99213", bill="ZZ00T0902", ins_paid=0, balance=15000, status_class="pending",
             first_charge_posted="2026-05-05")
    return {"not_posted": 9000}


def primary_paid_inside_the_span_then_second_payer_never_posted(c) -> dict:
    """As bill 901, the primary's $90 paid Jun 20, inside the span: $30 to post."""
    lk = remit(c, "2026-06-20", "ZZ00T0903C001", [("99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], "2026-05-04")])[0]
    ema_check(c, "CHK-903", "2026-06-25", "2026-06-25", trace_key=tk_of(c, lk))
    remit(c, "2026-09-02", "ZZ00T0903C001", [("99213", 150, 30, [("OA", "23", 120)], "2026-05-04")], status="2",
          payer="AETNA", payer_id="AE001")
    ema_line(c, 903, svc="2026-05-04", cpt="99213", bill="ZZ00T0903", secondary_payer="AETNA", ins_paid=9000, balance=3000,
             last_ins_paid="2026-06-25", status_class="pending", first_charge_posted="2026-05-05")
    return {"not_posted": 3000}


def posted_short_on_a_check_paid_just_before_the_span(c) -> dict:
    """One check, paid May 28, pays bill 904's 99213 $90 and bill 905's 99212 $60. EMA posted it on Jun 1 (the first day
    Production holds: the check is matched) and holds bill 904's $90 and $0 on bill 905: $60 to post."""
    tk = check(c, "2026-05-28", [("ZZ00T0904", "2026-05-04", "99213", 90), ("ZZ00T0905", "2026-05-04", "99212", 60)])
    ema_check(c, "CHK-904", "2026-06-01", "2026-06-01", trace_key=tk)
    ema_line(c, 904, svc="2026-05-04", cpt="99213", bill="ZZ00T0904", ins_paid=9000, balance=0, status_class="paid",
             first_charge_posted="2026-05-05")
    ema_line(c, 905, svc="2026-05-04", cpt="99212", bill="ZZ00T0905", charges=10000, ins_charges=10000, ins_paid=0,
             balance=10000, status_class="pending", first_charge_posted="2026-05-05")
    return {"not_posted": 6000}


def _netted_to_zero(method: str):
    def build(c) -> dict:
        """Bill 921's 99213 is paid $90 on a remittance whose PLB WO recoups $90 of bill 922's earlier overpayment: the check
        is $0. EMA never posted bill 921's $90 (its line holds $0, balance open): $90 to post."""
        lk = remit(c, "2026-09-02", "ZZ00T0921C001", [("99213", 150, 90, [("CO", "45", 60)], SVC2)], method=method)[0]
        tk = tk_of(c, lk)
        c.execute("UPDATE transactions SET payment_amount_cents = 0 WHERE transaction_key = ?", (tk,))
        plb(c, tk, "WO", "ZZ00T0922C001", 9000, "TESTCARE HEALTH", "2026-09-02")
        ema_line(c, 921, svc=SVC2, cpt="99213", bill="ZZ00T0921", ins_paid=0, balance=15000, status_class="pending",
                 first_charge_posted="2026-08-21")
        c.commit()
        return {"not_posted": 9000}
    return build


def claim_answered_at_its_level_only_on_a_check_never_posted(c) -> dict:
    """Bill 991's claim is paid $90 with no service line (the payer answered the claim at its level only), on a check EMA
    never posted. EMA's 99213 holds $0: $90 to post, never "never answered"."""
    lk = remit(c, "2026-09-02", "ZZ00T0991C001", [("99213", 150, 90, [("CO", "45", 60)], SVC2)])[0]
    c.execute("DELETE FROM adjustments WHERE line_key = ?", (lk,))
    c.execute("DELETE FROM lines WHERE line_key = ?", (lk,))
    c.execute("""UPDATE claims SET line_count = 0, line_charge_total_cents = 0, line_paid_total_cents = 0,
                 claim_paid_minus_lines_cents = 9000 WHERE patient_control_number = 'ZZ00T0991C001'""")
    c.commit()
    ema_line(c, 991, svc=SVC2, cpt="99213", bill="ZZ00T0991", ins_paid=0, balance=15000, status_class="pending",
             first_charge_posted="2026-08-21")
    return {"not_posted": 9000}


def claim_answered_at_its_level_only_on_a_check_ema_posted(c) -> dict:
    """The same claim on a check EMA matched and posted on its 99213: nothing to post, and never "never answered"."""
    lk = remit(c, "2026-09-02", "ZZ00T0993C001", [("99213", 150, 90, [("CO", "45", 60)], SVC2)])[0]
    tk = tk_of(c, lk)
    c.execute("DELETE FROM adjustments WHERE line_key = ?", (lk,))
    c.execute("DELETE FROM lines WHERE line_key = ?", (lk,))
    c.execute("UPDATE claims SET line_count = 0 WHERE patient_control_number = 'ZZ00T0993C001'")
    c.commit()
    ema_check(c, "CHK-993", "2026-09-05", "2026-09-05", trace_key=tk)
    ema_line(c, 993, svc=SVC2, cpt="99213", bill="ZZ00T0993", ins_paid=9000, contractual=6000, balance=0, status_class="paid",
             first_charge_posted="2026-08-21")
    return {}


def claim_paid_above_its_lines_on_a_check_never_posted(c) -> dict:
    """Bill 992's claim is paid $95 ($90 on its 99213 and $5 of interest at the claim's level), on a $95 check EMA never
    posted: $95 to post."""
    lk = remit(c, "2026-09-02", "ZZ00T0992C001", [("99213", 150, 90, [("CO", "45", 60)], SVC2)])[0]
    tk = tk_of(c, lk)
    c.execute("""UPDATE claims SET paid_cents = 9500, line_count = 1, line_paid_total_cents = 9000, claim_paid_minus_lines_cents = 500
                 WHERE transaction_key = ?""", (tk,))
    c.execute("UPDATE transactions SET payment_amount_cents = 9500, claim_paid_total_cents = 9500 WHERE transaction_key = ?", (tk,))
    c.commit()
    ema_line(c, 992, svc=SVC2, cpt="99213", bill="ZZ00T0992", ins_paid=0, balance=15000, status_class="pending",
             first_charge_posted="2026-08-21")
    return {"not_posted": 9500}


def recoupment_cancelled_by_its_own_adjustment(c) -> dict:
    """Bill 931's 99213 is paid $90 on a check EMA matched, and EMA holds $0 on it (posted short). A later payment carries a
    PLB WO of $90 naming bill 931 and a PLB CS of -$90 naming bill 931: the payer's own adjustment cancels the recoupment.
    Nothing was taken back: $90 to post."""
    tk = check(c, "2026-09-01", [("ZZ00T0931", SVC2, "99213", 90)])
    ema_check(c, "CHK-931", "2026-09-05", "2026-09-05", trace_key=tk)
    ema_line(c, 931, svc=SVC2, cpt="99213", bill="ZZ00T0931", ins_paid=0, balance=15000, status_class="pending",
             first_charge_posted="2026-08-21")
    lk = remit(c, "2026-09-10", "ZZ00T0932C001", [("99212", 100, 60, [("CO", "45", 40)], SVC2)])[0]
    tk2 = tk_of(c, lk)
    plb(c, tk2, "WO", "ZZ00T0931C001", 9000, "TESTCARE HEALTH", "2026-09-10")
    plb(c, tk2, "CS", "ZZ00T0931C001", -9000, "TESTCARE HEALTH", "2026-09-10")
    ema_check(c, "CHK-932", "2026-09-12", "2026-09-12", trace_key=tk2)
    ema_line(c, 932, svc=SVC2, cpt="99212", bill="ZZ00T0932", charges=10000, ins_charges=10000, ins_paid=6000, balance=0,
             status_class="paid", first_charge_posted="2026-08-21")
    return {"not_posted": 9000}


def _claim_on(c, tk: str, n: int, pcn: str, status: str, code: str, dos: str, charge: int, paid: int) -> None:
    """One more claim (one line, cents) on an existing remittance: a reversal (status 22) and its corrected claim on the
    same check, as a payer sends them."""
    paid_on, trace = c.execute("SELECT payment_date, trace_number FROM transactions WHERE transaction_key = ?", (tk,)).fetchone()
    ck = f"{tk}-X{n}"
    c.execute("""INSERT INTO claims (claim_key, transaction_key, patient_control_number, claim_status_code, charge_cents, paid_cents,
                 claim_filing_indicator, payer_name, payer_id, payment_date, trace_number, statement_from, statement_to)
                 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""", (ck, tk, pcn, status, charge, paid, "CI", "TESTCARE HEALTH", "TC001", paid_on,
                                                        trace, dos, dos))
    c.execute("""INSERT INTO lines (line_key, claim_key, transaction_key, procedure_code, charge_cents, paid_cents, allowed_cents,
                 paid_units, service_date, patient_control_number, claim_status_code, payer_name, payer_id, payment_date)
                 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (f"{ck}-L0", ck, tk, code, charge, paid, paid, 1, dos, pcn, status,
                                                            "TESTCARE HEALTH", "TC001", paid_on))
    c.execute("""INSERT INTO adjustments (transaction_key, claim_key, line_key, level, group_code, reason_code, amount_cents)
                 VALUES (?,?,?,?,?,?,?)""", (tk, ck, f"{ck}-L0", "line", "CO", "45", charge - paid))
    c.commit()


def plb_recoupment_on_a_bill_whose_reversal_was_paid_again(c) -> dict:
    """Bill 851's 99213. Jul 1: paid $90 on a check EMA matched and posted. Aug 3: on one check EMA matched and posted (it
    also pays bill 853's 99212 $100), the payer reversed the claim (-$90) and paid the corrected claim (C002) $70. Sep 10:
    the payer took $30 of the corrected payment back from another check (a PLB WO naming the corrected claim), and EMA
    applied the -$30 to bill 851's line. The payers paid the bill $40 net and EMA holds $40: nothing to post (the $30 is
    the PLB account's)."""
    first = remit(c, "2026-07-01", "ZZ00T0851C001", [("99213", 150, 90, [("CO", "45", 60)], "2026-06-20")])[0]
    ema_check(c, "CHK-851A", "2026-07-06", "2026-07-06", trace_key=tk_of(c, first))
    lk = remit(c, "2026-08-03", "ZZ00T0853C001", [("99212", 150, 100, [("CO", "45", 50)], "2026-07-20")])[0]
    tk = tk_of(c, lk)
    _claim_on(c, tk, 1, "ZZ00T0851C001", "22", "99213", "2026-06-20", -15000, -9000)
    _claim_on(c, tk, 2, "ZZ00T0851C002", "1", "99213", "2026-06-20", 15000, 7000)
    c.execute("UPDATE transactions SET payment_amount_cents = 8000 WHERE transaction_key = ?", (tk,))
    c.commit()
    ema_check(c, "CHK-851B", "2026-08-06", "2026-08-06", trace_key=tk)
    ema_line(c, 853, svc="2026-07-20", cpt="99212", bill="ZZ00T0853", ins_paid=10000, contractual=5000, balance=0,
             status_class="paid", first_charge_posted="2026-07-21")
    other = remit(c, "2026-09-10", "ZZ00T0852C001", [("99212", 150, 100, [("CO", "45", 50)], "2026-08-20")])[0]
    tk = tk_of(c, other)
    c.execute("UPDATE transactions SET payment_amount_cents = 7000 WHERE transaction_key = ?", (tk,))
    plb(c, tk, "WO", "ZZ00T0851C002", 3000, "TESTCARE HEALTH", "2026-09-10")
    ema_check(c, "CHK-852", "2026-09-14", "2026-09-14", trace_key=tk)
    ema_line(c, 851, svc="2026-06-20", cpt="99213", bill="ZZ00T0851", ins_paid=4000, contractual=8000, balance=3000,
             status_class="pending", first_charge_posted="2026-06-21")
    ema_line(c, 852, svc="2026-08-20", cpt="99212", bill="ZZ00T0852", ins_paid=10000, contractual=5000, balance=0,
             status_class="paid", first_charge_posted="2026-08-21")
    return {}


def posted_short_and_a_second_payer_on_paper(c) -> dict:
    """Bill 850's 99213. The primary paid $90 on Sep 1 on a check EMA matched; EMA posted $60 of it. Aetna, the second
    payer, paid $30 on paper (no remittance) and EMA posted it as Aetna's. EMA holds $90 = $60 of the primary's and $30 of
    Aetna's: the primary's other $30 is still to post."""
    posted = check(c, "2026-09-01", [("ZZ00T0850", SVC2, "99213", 90)])
    ema_check(c, "CHK-850", "2026-09-05", "2026-09-05", trace_key=posted)
    ema_line(c, 850, svc=SVC2, cpt="99213", bill="ZZ00T0850", secondary_payer="AETNA", ins_paid=9000, contractual=6000,
             balance=0, last_ins_paid="2026-09-25", status_class="paid", first_charge_posted="2026-08-21")
    payment(c, 850, "2026-09-05", 6000, svc=SVC2, cpt="99213", check="CHK-850")
    payment(c, 850, "2026-09-25", 3000, svc=SVC2, cpt="99213", check="PAPER-850", role="secondary", payer="Aetna")
    return {"not_posted": 3000}


def posted_twice_by_ema_beside_a_check_never_posted(c) -> dict:
    """Bill 862. A check EMA matched pays its 99212 $60, and EMA keyed that payment twice ($120 on the 99212). A check EMA
    never posted pays its 99213 $90; EMA's 99213 holds $0. The $90 is to post: the $60 EMA holds beyond the 835 on the
    99212 is that service's own payment over again, never a payment of the 99213's (bill 768's case, where EMA's extra is
    the other check's amount, stays nothing to post)."""
    posted = check(c, "2026-09-01", [("ZZ00T0862", SVC2, "99212", 60)])
    ema_check(c, "CHK-862", "2026-09-05", "2026-09-05", trace_key=posted)
    check(c, "2026-09-02", [("ZZ00T0862", SVC2, "99213", 90)])
    ema_line(c, 862, svc=SVC2, cpt="99212", bill="ZZ00T0862", charges=10000, ins_charges=10000, ins_paid=12000, contractual=0,
             balance=-2000, status_class="paid")
    ema_line(c, 862, svc=SVC2, cpt="99213", bill="ZZ00T0862", ins_paid=0, balance=15000, status_class="pending")
    return {"not_posted": 9000}


def written_off_in_part_and_a_second_payer_only_ema_names(c) -> dict:
    """Bill 853's 99213 (no remittance on file: the primary answered on paper). The primary paid $30 and denied the rest
    (CO-197) on Sep 5; EMA posted the $30, wrote the denied $60 off by its posting rule that day, and its balance is the
    $20 coinsurance, for Aetna, the second payer on file, never billed. Two payers' money: the primary's $60 (usual $90 less
    the $30 paid: an appeal) and Aetna's $20 (EMA's balance never held the $60 it wrote off), on the table until Aetna's
    last day (SECOND_LAST)."""
    ema_line(c, 853, svc=SVC2, cpt="99213", bill="ZZ00T0853", secondary_payer="AETNA", charges=15000, ins_charges=15000,
             ins_paid=3000, contractual=4000, nonroutine=6000, noncontractual=6000, balance=2000,
             denial_first_posted="2026-09-05", last_ins_paid="2026-09-05", first_charge_posted="2026-08-21",
             status_class="pending")
    payment(c, 853, "2026-09-05", 3000, svc=SVC2, cpt="99213", check="PAPER-853")
    c.execute("""INSERT INTO ema_line_reasons (link, svc, cpt, grp, code, reason_class, payer, contractual, noncontractual, rows,
                 first_posted, last_posted) VALUES (853, ?, '99213', 'CO', '197', 'auth', 'TESTCARE HEALTH', 0, 6000, 1, ?, ?)""",
              (SVC2, "2026-09-05", "2026-09-05"))
    c.commit()
    return {"denials": 6000, "second_payer": 2000}


def never_posted_and_posted_short_on_one_service(c) -> dict:
    """Bill 858's 99213 is paid $60 on a check EMA matched (but did not post to the bill) and $40 on a check EMA never
    posted. EMA's line holds $0: $100 to post, on one line."""
    posted = check(c, "2026-09-01", [("ZZ00T0858", SVC2, "99213", 60)])
    ema_check(c, "CHK-858", "2026-09-05", "2026-09-05", trace_key=posted)
    check(c, "2026-09-02", [("ZZ00T0858", SVC2, "99213", 40)])
    ema_line(c, 858, svc=SVC2, cpt="99213", bill="ZZ00T0858", ins_paid=0, balance=15000, status_class="pending")
    return {"not_posted": 10000}


def posted_short_on_the_service_ema_left_empty(c) -> dict:
    """One check pays bill 860's 99213 $90 (EMA posted it) and its 99212 $60 (EMA's line holds $0): $60 to post."""
    posted = check(c, "2026-09-01", [("ZZ00T0860", SVC2, "99213", 90), ("ZZ00T0860", SVC2, "99212", 60)])
    ema_check(c, "CHK-860", "2026-09-05", "2026-09-05", trace_key=posted)
    ema_line(c, 860, svc=SVC2, cpt="99213", bill="ZZ00T0860", ins_paid=9000, balance=0, status_class="paid")
    ema_line(c, 860, svc=SVC2, cpt="99212", bill="ZZ00T0860", charges=10000, ins_charges=10000, ins_paid=0, balance=10000,
             status_class="pending")
    return {"not_posted": 6000}


VERIFIED = {f.__name__: f for f in (primary_paid_just_before_the_span_then_second_payer_never_posted,
                                    paid_before_the_span_taken_back_in_it_and_paid_again_never_posted,
                                    primary_paid_inside_the_span_then_second_payer_never_posted,
                                    posted_short_on_a_check_paid_just_before_the_span,
                                    claim_answered_at_its_level_only_on_a_check_never_posted,
                                    claim_answered_at_its_level_only_on_a_check_ema_posted,
                                    claim_paid_above_its_lines_on_a_check_never_posted,
                                    recoupment_cancelled_by_its_own_adjustment,
                                    plb_recoupment_on_a_bill_whose_reversal_was_paid_again,
                                    posted_short_and_a_second_payer_on_paper,
                                    posted_twice_by_ema_beside_a_check_never_posted,
                                    written_off_in_part_and_a_second_payer_only_ema_names,
                                    never_posted_and_posted_short_on_one_service,
                                    posted_short_on_the_service_ema_left_empty)}
VERIFIED.update({f"claim_paid_on_a_check_a_recoupment_took_to_zero_{m}": _netted_to_zero(m) for m in ("NON", "ACH")})


# the verified scenarios whose second payer's share is of a service on SVC2: on the table until Aetna's last day
VERIFIED_ON_SVC2 = {"written_off_in_part_and_a_second_payer_only_ema_names"}


@pytest.mark.parametrize("name", list(VERIFIED))
def test_every_dollar_the_verification_named_is_counted_once_on_its_row(kind, name):
    a, want = run(kind, VERIFIED[name], today=SECOND_LAST if name in VERIFIED_ON_SVC2 else AFTER)
    assert accounted(a) == want, (accounted(a), want, lines_of(kind.conn))
    if name == "posted_short_on_the_service_ema_left_empty":
        assert [x[0] for x in lines_of(kind.conn)] == ["ZZ00T0860|2026-08-20|99212"], lines_of(kind.conn)
    if name == "plb_recoupment_on_a_bill_whose_reversal_was_paid_again":
        assert a["plb"]["recouped_cents"] == 3000, a["plb"]
    if name in VERIFIED_ON_SVC2:
        # the day after, the second payer's share is counted once past its window (C22); the primary's money as it was
        a = audit(kind.conn, AFTER)
        first = {k: v for k, v in want.items() if k != "second_payer"}
        assert accounted(a) == {**first, "past:second_payer": want["second_payer"]}, (accounted(a), lines_of(kind.conn))


def test_a_recoupment_its_own_adjustment_cancels_is_never_said_taken_back(kind):
    a, want = run(kind, recoupment_cancelled_by_its_own_adjustment)
    assert accounted(a) == want
    assert (a["plb"]["recouped_cents"], a["plb"]["adjustment_cents"], a["plb"]["total_cents"]) == (0, 0, 0), a["plb"]
    notes = " ".join(n for r in sc.money_table(kind.conn, AFTER)["latest"]["rows"] for n in r["notes"])
    assert "took back" not in notes, notes


def test_detections_not_posted_item_holds_the_line_of_the_payment_it_lists(kind):
    """A check EMA never posted pays bill 911's 99213 $90. Detection lists that payment on Work now the way
    ema_checks.unposted_remits makes its item (one per 835 payment: the payment's key, its one claim's id and first date of
    service, no code). It is the same money as the audit's line: on the lists, never a gap and never a new alert."""
    c = kind.conn
    span(c)
    audit(c, "2026-11-12")                          # last week's audit: nothing to post yet
    lk = remit(c, "2026-09-01", "ZZ00T0911C001", [("99213", 150, 90, [("CO", "45", 60)], SVC2)])[0]
    tk = tk_of(c, lk)
    ema_line(c, 911, svc=SVC2, cpt="99213", bill="ZZ00T0911", ins_paid=0, balance=15000, status_class="pending",
             first_charge_posted="2026-08-21")
    add_item(c, "F-rnp-911", signal="REMIT_NOT_POSTED", category="fees", actionable="review", transaction_key=tk,
             patient_control_number="ZZ00T0911C001", service_date=SVC2, procedure_code=None, payment_date="2026-09-01",
             shortfall_cents=9000, expected_cents=9000, carc=None, title="Paid $90.00 by TESTCARE HEALTH: not posted in EMA")
    kind.reopen()
    a = audit(kind.conn, AFTER)
    r = a["rows"]["not_posted"]
    assert (r["listed_n"], r["listed_cents"], r["gap_n"], r["gap_cents"]) == (1, 9000, 0, 0), (r, lines_of(kind.conn))
    assert not a["alert"] and a["new_big_gaps"] == 0, (a["alert"], a["new_big_gaps"])
    assert [x["finding_id"] for x in gaps(kind.conn, lst="listed")] == ["F-rnp-911"]


# ===================================================== 8. each check judged whole, as C4 judges it (bills 941 to 948)
def _link(c, link: int, bill: str) -> None:
    """EMA's claim `link` is the bill's (the claim-link map C4's claim-by-claim reading follows)."""
    c.execute("""INSERT OR REPLACE INTO ema_link_map (link, bill, claim_id, method, votes, total, conflict, mapped_at, facility)
                 VALUES (?,?,?,?,?,?,?,?,?)""", (link, bill, f"EMA{link}", "test", 1, 1, 0, "2026-09-06", 0))
    c.commit()


def check_posted_in_full_to_another_claim(c) -> dict:
    """One check, Sep 1, pays bill 941's 99213 $90 and bill 942's 99212 $60. EMA posted the whole $150 under the check, all
    of it on bill 942's line (it holds $150 there and $0 on bill 941). Nothing is missing from the check: the $90 is a
    posting to move in EMA, counted on its own row, never money to post."""
    tk = check(c, "2026-09-01", [("ZZ00T0941", SVC2, "99213", 90), ("ZZ00T0942", SVC2, "99212", 60)])
    ema_check(c, "CHK-941", "2026-09-05", "2026-09-05", trace_key=tk, cents=15000)
    ema_line(c, 941, svc=SVC2, cpt="99213", bill="ZZ00T0941", ins_paid=0, balance=15000, status_class="pending")
    ema_line(c, 942, svc=SVC2, cpt="99212", bill="ZZ00T0942", charges=20000, ins_charges=20000, ins_paid=15000, balance=5000,
             status_class="pending")
    return {"posted_elsewhere": 9000}


def check_posted_short_overall(c) -> dict:
    """One check, Sep 1, pays bill 943's 99213 $90 and bill 944's 99212 $60 ($150). EMA posted $120 under the check, all on
    bill 944's line: the check is $30 short overall. $30 is to post, on bill 943 (the line EMA holds short); the other $60
    of bill 943's EMA posted to bill 944's line, a posting to move."""
    tk = check(c, "2026-09-01", [("ZZ00T0943", SVC2, "99213", 90), ("ZZ00T0944", SVC2, "99212", 60)])
    ema_check(c, "CHK-943", "2026-09-05", "2026-09-05", trace_key=tk, cents=12000)
    ema_line(c, 943, svc=SVC2, cpt="99213", bill="ZZ00T0943", ins_paid=0, balance=15000, status_class="pending")
    ema_line(c, 944, svc=SVC2, cpt="99212", bill="ZZ00T0944", charges=20000, ins_charges=20000, ins_paid=12000, balance=8000,
             status_class="pending")
    return {"not_posted": 3000, "posted_elsewhere": 6000}


def check_never_posted(c) -> dict:
    """One check, Sep 2, pays bill 945's 99213 $90; EMA holds nothing under its number and nothing on the bill: $90 to post."""
    check(c, "2026-09-02", [("ZZ00T0945", SVC2, "99213", 90)])
    ema_line(c, 945, svc=SVC2, cpt="99213", bill="ZZ00T0945", ins_paid=0, balance=15000, status_class="pending")
    return {"not_posted": 9000}


def check_posted_short_by_its_own_fee(c) -> dict:
    """One check, Sep 1, pays bill 946's 99213 $90; the payment vendor kept a $5 fee from the deposit (PLB CS naming no
    claim). EMA posted the $85 the deposit holds, under the check, on the bill's EMA claim. C4's own reading: the $5 is the
    fee, never money to post. Counted apart, with its dollars (and in the payment fees beside the table)."""
    tk = check(c, "2026-09-01", [("ZZ00T0946", SVC2, "99213", 90)])
    c.execute("UPDATE transactions SET payment_amount_cents = 8500 WHERE transaction_key = ?", (tk,))
    plb(c, tk, "CS", "PROCESSING FEE", 500, "TESTCARE HEALTH", "2026-09-01")
    ema_check(c, "CHK-946", "2026-09-05", "2026-09-05", trace_key=tk, cents=8500)
    ema_line(c, 946, svc=SVC2, cpt="99213", bill="ZZ00T0946", ins_paid=8500, contractual=6000, balance=500, status_class="pending")
    _link(c, 946, "ZZ00T0946")
    payment(c, 946, "2026-09-05", 8500, svc=SVC2, cpt="99213", check="CHK-946")
    return {"not_posted": 500, "fees": 500}


WHOLE_CHECKS = {f.__name__: f for f in (check_posted_in_full_to_another_claim, check_posted_short_overall, check_never_posted,
                                        check_posted_short_by_its_own_fee)}


@pytest.mark.parametrize("name", list(WHOLE_CHECKS))
def test_a_services_money_to_post_is_what_its_check_is_short_by(kind, name):
    a, want = run(kind, WHOLE_CHECKS[name])
    assert accounted(a) == want, (accounted(a), want, lines_of(kind.conn))
    np_row, moved = a["rows"]["not_posted"], a["rows"].get("posted_elsewhere") or {}
    if name == "check_posted_in_full_to_another_claim":
        assert (np_row["gap_n"], np_row["listed_n"], moved.get("moved_n"), moved.get("moved_cents")) == (0, 0, 1, 9000), (np_row, moved)
        assert a["totals"]["on_table_cents"] == 0 and a["totals"]["beside"]["moved_cents"] == 9000
    elif name == "check_posted_short_overall":
        assert (np_row["gap_n"], np_row["gap_cents"], moved.get("moved_n"), moved.get("moved_cents")) == (1, 3000, 1, 6000), (np_row, moved)
        assert [x[0] for x in lines_of(kind.conn)] == ["ZZ00T0943|2026-08-20|99213"], lines_of(kind.conn)
    elif name == "check_never_posted":
        assert (np_row["gap_n"], np_row["gap_cents"], moved.get("moved_n", 0)) == (1, 9000, 0)
    else:
        assert (np_row["gap_n"], np_row.get("explained_n"), np_row.get("explained_cents")) == (0, 1, 500), np_row


def test_a_check_ema_posted_in_full_is_said_as_a_posting_to_move_never_money_on_the_table(kind, tmp_path):
    """The words: the row says its lines and dollars and what to do (move the postings in EMA), the lead says it beside the
    money on the table and never in it, and the Results panel draws the row with its figure."""
    run(kind, check_posted_in_full_to_another_claim)
    t = sc.money_table(kind.conn, AFTER)
    rows = {r["key"]: r for r in t["latest"]["rows"]}
    row = rows["posted_elsewhere"]
    assert row["label"] == "Posted by EMA to other lines of the same check" and row["kind"] == "move"
    said = " ".join(row["notes"])
    assert "$90 on 1 line" in said and "move the postings" in said.lower() and "not money to recover" in said, said
    w = t["words"]
    assert w["head"].startswith("Money on the table: none found"), w["head"]
    assert any("$90 posted by EMA to other lines of the same check" in x for x in w["lines"]), w["lines"]
    from tests.test_money_review_fixes2_words import _node
    page = _node(tmp_path, {"t": t})["rows"]["posted_elsewhere"]
    assert 'title="Exactly $90.00">$90</span>' in page and "move the postings" in page.lower(), page


def test_an_audit_from_before_the_row_never_says_none_on_it(kind):
    """An audit stored before the row existed: the row has no rule (the page says so), never "none"."""
    run(kind, check_never_posted)
    au = sc.meta_get(kind.conn, sc.K_AUDIT)
    del au["latest"]["rows"]["posted_elsewhere"]
    sc.meta_set(kind.conn, sc.K_AUDIT, au)
    kind.conn.commit()
    rows = {r["key"]: r for r in sc.money_table(kind.conn, AFTER)["latest"]["rows"]}
    assert rows["posted_elsewhere"]["has_rule"] is False and rows["not_posted"]["has_rule"] is True


@pytest.fixture(params=["server", "vercel"])
def moved_host(request, tmp_path, monkeypatch):
    """The web app on each host over the audit of a check EMA posted in full to another claim: the server reads its store,
    Vercel the dashboard's copy of its compact store (a page never runs the audit)."""
    from fastapi.testclient import TestClient

    from remitwatch import actions, api, cloud
    from remitwatch.state import LocalState
    from tests.test_audit_money_rules import _pin_day
    from tests.test_selfcheck import Kind
    k = Kind("file" if request.param == "server" else "compact", tmp_path)
    actions.ensure_fax_tables(k.conn)
    background(k.conn)
    span(k.conn)
    check_posted_in_full_to_another_claim(k.conn)
    audit(k.conn, AFTER)
    if request.param == "vercel":
        root = tmp_path / "state"
        cloud.save_serving(LocalState(str(root)), k.conn)
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setenv("REMITWATCH_STATE_DIR", str(root))
        monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    else:
        monkeypatch.setattr(api, "DB_PATH", str(tmp_path / "s.sqlite"))     # where Kind("file") keeps its store
    k.store.close()
    _pin_day(monkeypatch, AFTER)
    monkeypatch.setattr(api, "SHOW_PHI", False)

    def refuse(*a, **kw):
        raise AssertionError("a page ran the self-audit")
    monkeypatch.setattr(sc, "_cov_all", refuse)
    monkeypatch.setattr(sc, "self_audit", refuse)
    return TestClient(api.app)


def test_both_hosts_show_the_money_to_move_on_its_row_and_no_gap(moved_host):
    table = moved_host.get("/api/results").json()["table"]
    rows = {r["key"]: r for r in table["latest"]["rows"]}
    assert (rows["posted_elsewhere"]["moved_n"], rows["posted_elsewhere"]["moved_cents"]) == (1, 9000), rows["posted_elsewhere"]
    assert (rows["not_posted"]["gap_n"], rows["not_posted"]["listed_n"]) == (0, 0)
    assert table["latest"]["totals"]["on_table_cents"] == 0
    gaps_listed = moved_host.get("/api/ops/selfcheck/audit/gap", params={"row": "not_posted"}).json()["items"]
    assert gaps_listed == [], gaps_listed
