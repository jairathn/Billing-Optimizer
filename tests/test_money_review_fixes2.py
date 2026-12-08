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
from tests.test_audit_money_rules import (AFTER, SVC2, _env, _written_off, audit, check, denial, ema_check, gaps,  # noqa: E402,F401
                                          kind, plb, tk_of)
from tests.test_selfcheck import add_item, ema_line, payment, remit  # noqa: E402

NOTE_CENTS = ("unchecked_cents", "paid_twice_cents", "nolines_cents", "filed_late_cents")


# ------------------------------------------------------------------------------------------------------------ the world
def background(c) -> None:
    """What sizes the lines, sent as informational remittances (never checked against EMA's postings): the payer's usual $90
    for 99213 (four paid lines) and its own rate of $120 for 99214 (ten paid lines), all of February."""
    for i in range(4):
        remit(c, "2026-02-05", f"ZZ00T{400 + i:04d}C001", [("99213", 150, 90, [("CO", "45", 60)], "2026-02-01")], method="NON")
    remit(c, "2026-02-05", "ZZ00T0500C001", [("99214", 200, 120, [("CO", "45", 80)], "2026-02-01")] * 10, method="NON")


def span(c) -> None:
    """EMA's Production covers postings from Jun 1 to Oct 20, 2026: a payment up to Sep 29 is checked against EMA."""
    ema_check(c, "CHK-0", "2026-06-01", "2026-06-01")
    ema_check(c, "CHK-X", "2026-09-05", "2026-10-20")


def accounted(a: dict) -> dict[str, int]:
    """Every dollar the audit says, by row: its lines (on the lists, decided, no item), what its rules counted apart (the
    notes) and its lines past their window (said on the page and in the email as 'Past its window ... $X')."""
    out = {}
    for key, r in a["rows"].items():
        cents = r["listed_cents"] + r["held_cents"] + r["gap_cents"] + sum(r[f] for f in NOTE_CENTS)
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
    """Bill 809's 99214 (Sep 15). The primary's own rate for 99214 is $120 (ten paid lines); it allowed $95 here, paid $65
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
    $30 for the second payer, whose time from the payment is still open."""
    remit(c, "2026-09-10", "ZZ00T0779C001", [("99213", 150, 90, [("CO", "45", 30), ("OA", "209", 30)], SVC2)])
    ema_line(c, 779, svc=SVC2, cpt="99213", bill="ZZ00T0779", secondary_payer="AETNA", ins_paid=0, balance=15000,
             status_class="pending", first_charge_posted="2026-08-21")
    return {"not_posted": 9000, "second_payer": 3000}


PAYER_SCENARIOS = {f.__name__: f for f in (short_payment_and_money_for_the_second_payer,
                                           short_payment_and_coinsurance_for_the_second_payer,
                                           remainder_placed_on_a_service_whose_balance_is_the_second_payers,
                                           posted_short_with_the_rest_adjusted_off,
                                           money_for_the_second_payer_on_a_check_never_posted)}


@pytest.mark.parametrize("name", list(PAYER_SCENARIOS))
def test_the_first_payers_money_and_the_second_payers_on_one_service_are_both_counted_each_once(kind, name):
    a, want = run(kind, PAYER_SCENARIOS[name])
    assert accounted(a) == want, (accounted(a), want, lines_of(kind.conn))
    assert a["totals"]["on_table_cents"] == sum(want.values())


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
    """Two kinds of money on one service (to post and to collect), listed by one item, decided by a person, or with no item:
    every row's listed, held and no-item figures open lists (and CSV files) of exactly their lines and dollars, on the store
    and on the dashboard's copy."""
    from remitwatch import cloud, results
    c = kind.conn
    background(c)
    span(c)
    remainder_placed_on_a_service_whose_balance_is_the_second_payers(c)     # bill 808's 99213: to post and a second payer
    short_payment_and_money_for_the_second_payer(c)
    posted_short_with_the_rest_adjusted_off(c)
    # bill 808's 99213: an item lists both kinds; bill 816's 99213: a person let it go (both kinds decided)
    lk = c.execute("SELECT line_key FROM lines WHERE patient_control_number = 'ZZ00T0808C001' AND procedure_code = '99213'").fetchone()[0]
    add_item(c, "F-808", signal="REMIT_NOT_POSTED", category="posting", line_key=lk, patient_control_number="ZZ00T0808C001",
             service_date=SVC2, procedure_code="99213", shortfall_cents=2000)
    lk = c.execute("SELECT line_key FROM lines WHERE patient_control_number = 'ZZ00T0816C001'").fetchone()[0]
    add_item(c, "F-816", line_key=lk, patient_control_number="ZZ00T0816C001", service_date=SVC2, procedure_code="99213",
             status="dismissed", work_state="accepted")
    kind.reopen()
    c = kind.conn
    a = audit(c, AFTER)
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
                ents = results.list_entries(db, f"audit:{lst}:{key}", AFTER)
                assert (len(ents), sum(e[1] for e in ents)) == (n, cents), (key, lst, ents, n, cents)
                rows = list(csv.reader(io.StringIO(results.list_csv(db, f"audit:{lst}:{key}", today=AFTER))))[1:]
                got = sum(int(round(float(x[8]) * 100)) for x in rows if x[8])
                assert (len(rows), got) == (n, cents), (key, lst, rows)
    finally:
        copy.close()
