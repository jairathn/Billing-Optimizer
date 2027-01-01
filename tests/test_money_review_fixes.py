"""
Money on the table keeps the owner's rule 1 (every dollar accounted for, to the cent): the fixes of the independent review
of plan steps 3a and 3c.

1. Lines of the same kind of money on one service (two checks EMA never posted, a check never posted and one posted short)
   are one line whose dollars are the sum, with both reasons kept.
2. The part of a check EMA left unposted is placed service by service first (the 835's net on the service less what EMA
   holds on it); only a remainder no service explains is spread largest first. Each line is held by its own service's items.
3. A line with no usual payment on file is never said as "$0": Today's line, the lead, the weekly email, the Results panel's
   cells and hovers and the Data tab name it with its charge.
5. Lines of different kinds of money on one service (money to post and money to collect) stay two lines, each in its own
   row, and a rule that reads what is owed from EMA's own postings never counts again a payment EMA never posted.
And the reconciliation: on services that carry several kinds of money, the audit's lines and notes add up to the money each
scenario holds, to the cent, on every store kind. (4, the ISO week: tests/test_money_review_fixes_hosts.py; 6, privacy:
tests/test_money_review_fixes_privacy.py.)

Invented data only: made-up claim ids, payers and amounts (tests/test_selfcheck.py's builders and those of
tests/test_audit_money_rules.py). Every rule test runs on the server's file store, the compact store of the serverless host
and that store's image opened again.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import results  # noqa: E402
from remitwatch import selfcheck as sc  # noqa: E402
from tests.limits import every_limit_confirmed
from tests.test_audit_money_rules import (AFTER, SVC2, TC, _env, _two_paid_11102, _written_off, audit, check, denial,  # noqa: E402,F401
                                          ema_check, gaps, kind, plus, tk_of)
from tests.test_selfcheck import TODAY, Kind, add_item, ema_line, remit  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ZERO = re.compile(r"\$0(?!\d)")         # "$0", "$0.00", "$0 ": a figure said as zero dollars


def _zeros(texts) -> list[str]:
    return [x for x in texts if ZERO.search(x)]


# ------------------------------------------------------------------------------------------------------------ the world
def background(c) -> None:
    """What sizes the lines, sent as informational remittances (so no payment of them is one EMA's postings could be
    checked against: they stay out of the notes): the payer's usual $90 for 99213 (four paid lines) and its own rate of $120
    for 99214 (twenty paid lines), all of February."""
    for i in range(4):
        remit(c, "2026-02-05", f"ZZ00T{400 + i:04d}C001", [("99213", 150, 90, [("CO", "45", 60)], "2026-02-01")], method="NON")
    remit(c, "2026-02-05", "ZZ00T0500C001", [("99214", 200, 120, [("CO", "45", 80)], "2026-02-01")] * 20, method="NON")


def span(c) -> None:
    """EMA's Production covers postings from Jun 1 to Oct 20, 2026 (two checks matched to no remittance here)."""
    ema_check(c, "CHK-0", "2026-06-01", "2026-06-01")
    ema_check(c, "CHK-X", "2026-09-05", "2026-10-20")


def two_checks_never_posted(c) -> dict:
    """Bill 61's 99213 is paid $60 and then $40 on two checks EMA never posted: $100 to post."""
    check(c, "2026-09-01", [("ZZ00T0061", SVC2, "99213", 60)])
    check(c, "2026-09-02", [("ZZ00T0061", SVC2, "99213", 40)])
    ema_line(c, 561, svc=SVC2, cpt="99213", bill="ZZ00T0061", ins_paid=0, balance=15000, status_class="pending")
    return {"not_posted": 10000}


def never_posted_and_posted_short(c) -> dict:
    """Bill 58's 99213 is paid $60 on a check EMA matched (and posted none of it to the bill) and $40 on a check EMA never
    posted: $100 to post."""
    posted = check(c, "2026-09-01", [("ZZ00T0058", SVC2, "99213", 60)])
    ema_check(c, "CHK-58", "2026-09-05", "2026-09-05", trace_key=posted)
    check(c, "2026-09-02", [("ZZ00T0058", SVC2, "99213", 40)])
    ema_line(c, 558, svc=SVC2, cpt="99213", bill="ZZ00T0058", ins_paid=0, balance=15000, status_class="pending")
    return {"not_posted": 10000}


def posted_short_and_short_paid(c) -> dict:
    """Bill 59's 99214 is paid $110 on a check EMA matched, and EMA's line holds none of it; the payer's own rate is $120.
    Two kinds of money: $110 to post and $10 the payer still owes."""
    lk = remit(c, "2026-09-01", "ZZ00T0059C001", [("99214", 200, 110, [("CO", "45", 90)], SVC2)])[0]
    ema_check(c, "CHK-59", "2026-09-05", "2026-09-05", trace_key=tk_of(c, lk))
    ema_line(c, 559, svc=SVC2, cpt="99214", bill="ZZ00T0059", charges=20000, ins_charges=20000, ins_paid=0, balance=20000,
             status_class="pending")
    return {"not_posted": 11000, "short_payments": 1000}


def posted_short_on_one_service(c) -> dict:
    """One check pays bill 60's 99213 $90 and its 99212 $60; EMA posted the 99213's $90 and holds $0 on the 99212: $60 to
    post, on the 99212."""
    lk = remit(c, "2026-09-01", "ZZ00T0060C001", [("99213", 150, 90, [("CO", "45", 60)], SVC2),
                                                  ("99212", 100, 60, [("CO", "45", 40)], SVC2)])[0]
    ema_check(c, "CHK-60", "2026-09-05", "2026-09-05", trace_key=tk_of(c, lk))
    ema_line(c, 560, svc=SVC2, cpt="99213", bill="ZZ00T0060", ins_paid=9000, balance=0, status_class="paid")
    ema_line(c, 560, svc=SVC2, cpt="99212", bill="ZZ00T0060", charges=10000, ins_charges=10000, ins_paid=0, balance=10000,
             status_class="pending")
    return {"not_posted": 6000}


def paid_after_ema_wrote_it_off(c) -> dict:
    """The payer denied bill 93's 99213 (CO-197) and EMA wrote the denial off by its posting rule; the payer then paid the
    usual $90 on a check EMA never posted. One kind of money: $90 to post. EMA's write-off reads the service as unpaid, but
    that payment is the $90 on the line to post, never also $90 to collect."""
    denial(c, 93, svc=SVC2, paid_on="2026-08-28")
    _written_off(c, 93, SVC2, "2026-08-28", code="197", cls="auth", group="Testcare Health", payer="TESTCARE HEALTH",
                 status_class="denied")
    check(c, "2026-09-10", [("ZZ00T0093", SVC2, "99213", 90)])
    return {"not_posted": 9000}


def paid_then_taken_back(c) -> dict:
    """Bill 94's 99213 is paid $90 on a check EMA never posted, then the payer takes it back (a reversal) and never pays
    again. Nothing is left to post (EMA holds $0, the payer net paid $0): $90 to collect, a takeback."""
    check(c, "2026-09-01", [("ZZ00T0094", SVC2, "99213", 90)])
    remit(c, "2026-09-15", "ZZ00T0094C001", [("99213", -150, -90, [("CO", "45", -60)], SVC2)], status="22")
    return {"takebacks": 9000}


def reversed_and_paid_again_on_a_check_ema_posted(c) -> dict:
    """Bill 96's 99212 is paid $90 on a check EMA never posted; the payer then reverses it and pays $80 on a check EMA
    matched and posted (EMA's line holds -$10). The payer paid $80 net and EMA holds -$10: $90 to post (the check EMA never
    posted), and nothing taken back for good."""
    check(c, "2026-09-01", [("ZZ00T0096", SVC2, "99212", 90)])
    lk = remit(c, "2026-09-12", "ZZ00T0096C001", [("99212", -150, -90, [("CO", "45", -60)], SVC2)], status="22")[0]
    remit(c, "2026-09-12", "ZZ00T0096C002", [("99212", 150, 80, [("CO", "45", 70)], SVC2)])
    ema_check(c, "CHK-96", "2026-09-15", "2026-09-15", trace_key=tk_of(c, lk))
    ema_line(c, 596, svc=SVC2, cpt="99212", bill="ZZ00T0096", ins_paid=-1000, balance=16000, status_class="pending")
    return {"not_posted": 9000}


SCENARIOS = {f.__name__: f for f in (two_checks_never_posted, never_posted_and_posted_short, posted_short_and_short_paid,
                                     posted_short_on_one_service, paid_after_ema_wrote_it_off, paid_then_taken_back,
                                     reversed_and_paid_again_on_a_check_ema_posted)}
NOTE_CENTS = ("unchecked_cents", "paid_twice_cents", "nolines_cents", "filed_late_cents")


def accounted(a: dict) -> dict[str, int]:
    """Every dollar the audit holds, by row: its lines (on the lists, decided by a person, with no item) and what its rules
    counted apart (the notes' dollars); rows with none left out."""
    out = {}
    for key, r in a["rows"].items():
        cents = r["listed_cents"] + r["held_cents"] + r["gap_cents"] + sum(r[f] for f in NOTE_CENTS)
        if cents:
            out[key] = cents
    return out


def stored(c) -> int:
    """The dollars of the lines the audit's lists store (what each figure opens): one line per key, so a line two kinds of
    money share must never replace the other."""
    return sum(int(x["cents"] or 0) for lst in ("gap", "listed", "held") for x in gaps(c, lst=lst))


# ============================================================================== the reconciliation, every scenario
@pytest.mark.parametrize("name", list(SCENARIOS) + ["all_together"])
def test_the_audits_lines_and_notes_add_up_to_the_money_each_scenario_holds(kind, name):
    """On services that carry several kinds of money (two checks for one service, money to post and to collect on one
    service, a payment EMA never posted beside EMA's own write-off, a payment taken back), the audit's lines and notes add
    up, row by row and in all, to the money the scenario holds, to the cent; the lists behind the figures hold every line."""
    c = kind.conn
    background(c)
    span(c)
    want: dict[str, int] = {}
    for f in (SCENARIOS.values() if name == "all_together" else [SCENARIOS[name]]):
        for row, cents in f(c).items():
            want[row] = want.get(row, 0) + cents
    kind.reopen()
    a = audit(kind.conn, AFTER)
    assert accounted(a) == want, (accounted(a), want, [(g["key"], g["reason"], g["cents"]) for g in gaps(kind.conn)])
    lines = sum(r["listed_cents"] + r["held_cents"] + r["gap_cents"] for r in a["rows"].values())
    assert stored(kind.conn) == lines
    t = a["totals"]
    assert t["on_table_cents"] == sum(v for k, v in want.items() if sc.ROWS[k]["kind"] in sc.ON_TABLE_KINDS)


# ============================================================================== 1. one kind of money on one service: one line
def test_two_checks_ema_never_posted_for_one_service_are_one_line_of_both_dollars(kind):
    c = kind.conn
    span(c)
    two_checks_never_posted(c)
    kind.reopen()
    a = audit(kind.conn, AFTER)
    assert [(x["key"], x["reason"], x["cents"]) for x in gaps(kind.conn, "not_posted")] == [
        ("ZZ00T0061|2026-08-20|99213", "check_not_posted", 10000)]
    r = a["rows"]["not_posted"]
    assert (r["gap_n"], r["gap_cents"]) == (1, 10000)


def test_a_check_never_posted_and_a_check_posted_short_on_one_service_are_one_line_with_both_reasons(kind):
    c = kind.conn
    span(c)
    never_posted_and_posted_short(c)
    kind.reopen()
    a = audit(kind.conn, AFTER)
    assert [(x["key"], x["reason"], x["cents"]) for x in gaps(kind.conn, "not_posted")] == [
        ("ZZ00T0058|2026-08-20|99213", "check_not_posted+posted_short", 10000)]
    assert (a["rows"]["not_posted"]["gap_n"], a["rows"]["not_posted"]["gap_cents"]) == (1, 10000)


def test_a_check_never_posted_whose_payment_was_taken_back_leaves_nothing_to_post(kind):
    """The never-posted check's $90 was taken back since: the money is the takeback's to collect, never also $90 to post."""
    c = kind.conn
    span(c)
    paid_then_taken_back(c)
    kind.reopen()
    a = audit(kind.conn, AFTER)
    assert not gaps(kind.conn, "not_posted") and a["rows"]["not_posted"]["gap_cents"] == 0
    assert [(x["key"], x["category"], x["cents"]) for x in gaps(kind.conn, "takebacks")] == [
        ("ZZ00T0094|2026-08-20|99213", "taken_back_in_window", 9000)]


@pytest.mark.parametrize("held, left", [(9000, 0), (5000, 4000)])
def test_money_ema_holds_on_the_service_is_never_money_to_post(kind, held, left):
    """A check EMA's postings were never matched to pays bill 63's 99213 $90. EMA's line holds $90 (posted from a check
    RemitWatch could not match to this one): nothing is left to post. Holding $50: $40 is."""
    c = kind.conn
    span(c)
    check(c, "2026-09-01", [("ZZ00T0063", SVC2, "99213", 90)])
    ema_line(c, 563, svc=SVC2, cpt="99213", bill="ZZ00T0063", ins_paid=held, balance=15000 - held, status_class="pending")
    kind.reopen()
    a = audit(kind.conn, AFTER)
    assert [x["cents"] for x in gaps(kind.conn, "not_posted")] == ([left] if left else [])
    assert a["rows"]["not_posted"]["gap_cents"] == left


# ============================================================================== 5. two kinds of money on one service: two lines
def test_a_short_payment_on_a_check_ema_posted_short_is_two_lines_each_in_its_own_row(kind):
    c = kind.conn
    background(c)
    span(c)
    posted_short_and_short_paid(c)
    kind.reopen()
    c = kind.conn
    a = audit(c, AFTER)
    p, s = a["rows"]["not_posted"], a["rows"]["short_payments"]
    assert (p["gap_n"], p["gap_cents"], s["gap_n"], s["gap_cents"]) == (1, 11000, 1, 1000)
    assert a["totals"]["on_table_cents"] == 12000 and (a["gaps_n"], a["gaps_cents"]) == (2, 12000)
    assert a["covered_by_category"]["short_vs_payer_rate"]["gap"] == 1
    assert [(x["category"], x["cents"]) for x in gaps(c, "not_posted")] == [("era_payment_not_posted", 11000)]
    assert [(x["category"], x["cents"]) for x in gaps(c, "short_payments")] == [("short_vs_payer_rate", 1000)]
    # each figure opens its own line: the service, its month and code, never the other kind's dollars
    for row, cents in (("not_posted", 11000), ("short_payments", 1000)):
        got = results.list_rows(c, f"audit:gap:{row}", today=AFTER)
        assert got["total"] == 1 and (got["items"][0]["cents"], got["items"][0]["procedure_code"]) == (cents, "99214"), row
        assert got["items"][0]["service_date"] == "2026-08" and "ZZ00T0059" not in json.dumps(got)


def test_an_item_on_the_service_holds_both_kinds_of_money_on_it(kind):
    c = kind.conn
    background(c)
    span(c)
    posted_short_and_short_paid(c)
    lk = c.execute("SELECT line_key FROM lines WHERE patient_control_number = 'ZZ00T0059C001'").fetchone()[0]
    add_item(c, "F-unposted-59", signal="REMIT_NOT_POSTED", category="posting", line_key=lk, patient_control_number="ZZ00T0059C001",
             service_date=SVC2, procedure_code="99214", shortfall_cents=11000)
    kind.reopen()
    a = audit(kind.conn, AFTER)
    for row, cents in (("not_posted", 11000), ("short_payments", 1000)):
        r = a["rows"][row]
        assert (r["listed_n"], r["listed_cents"], r["gap_n"]) == (1, cents, 0), row
        assert [x["finding_id"] for x in gaps(kind.conn, row, "listed")] == ["F-unposted-59"], row


def test_a_kind_of_money_found_on_a_service_with_a_line_of_another_kind_is_new_by_its_own_kind(kind):
    """Week 47: EMA holds the $110 paid, the $10 short payment is a gap. Week 48: EMA's posting is gone, and the $110 is a
    new line to post. Only that line is new: the short payment was a gap last week, whatever key it is stored under now."""
    c = kind.conn
    background(c)
    span(c)
    posted_short_and_short_paid(c)
    c.execute("UPDATE ema_lines SET ins_paid = 11000, balance = 0 WHERE bill = 'ZZ00T0059'")
    c.commit()
    kind.reopen()
    first = audit(kind.conn, AFTER)
    assert (first["gaps_n"], first["gaps_cents"]) == (1, 1000)
    kind.conn.execute("UPDATE ema_lines SET ins_paid = 0, balance = 20000 WHERE bill = 'ZZ00T0059'")
    kind.conn.commit()
    nxt = audit(kind.conn, plus(AFTER, 7))
    assert (nxt["gaps_n"], nxt["gaps_cents"]) == (2, 12000)
    assert (nxt["new_gaps_n"], nxt["new_gaps_cents"], nxt["new_big_gaps"]) == (1, 11000, 1)
    assert {(x["category"], x["new"]) for x in gaps(kind.conn)} == {("era_payment_not_posted", 1), ("short_vs_payer_rate", 0)}
    again = audit(kind.conn, plus(AFTER, 14))
    assert again["new_gaps_n"] == 0 and again["new_big_gaps"] == 0 and not again["alert"]


def test_a_payment_ema_never_posted_is_never_also_counted_by_emas_own_write_off(kind):
    """EMA wrote the denial off and shows the service unpaid; the payer paid the $90 on a check EMA never posted. The $90
    is money to post, on its line; the write-off rule reads EMA's postings, so its line keeps only what is left beyond that
    payment: nothing."""
    c = kind.conn
    background(c)
    span(c)
    paid_after_ema_wrote_it_off(c)
    kind.reopen()
    a = audit(kind.conn, AFTER)
    assert [(x["key"], x["cents"]) for x in gaps(kind.conn, "not_posted")] == [("ZZ00T0093|2026-08-20|99213", 9000)]
    assert not gaps(kind.conn, "denials") and a["rows"]["denials"]["gap_n"] == 0
    assert a["totals"]["on_table_cents"] == 9000


def test_a_part_payment_ema_never_posted_leaves_the_rest_of_emas_write_off(kind):
    """As above, but the payer paid $30 of the usual $90: $30 to post, and EMA's write-off keeps the $60 still owed."""
    c = kind.conn
    background(c)
    span(c)
    denial(c, 95, svc=SVC2, paid_on="2026-08-28")
    _written_off(c, 95, SVC2, "2026-08-28", code="197", cls="auth", group="Testcare Health", payer="TESTCARE HEALTH",
                 status_class="denied")
    check(c, "2026-09-10", [("ZZ00T0095", SVC2, "99213", 30)])
    kind.reopen()
    a = audit(kind.conn, AFTER)
    assert [(x["category"], x["cents"]) for x in gaps(kind.conn)] == [("auto_written_off_appealable", 6000),
                                                                       ("era_payment_not_posted", 3000)]
    assert a["totals"]["on_table_cents"] == 9000


# ============================================================================== 2. the part of a check EMA left unposted
def test_the_part_of_a_check_ema_left_unposted_is_on_the_service_ema_did_not_post(kind):
    c = kind.conn
    span(c)
    posted_short_on_one_service(c)
    kind.reopen()
    audit(kind.conn, AFTER)
    got = [(x["key"], x["reason"], x["cents"]) for x in gaps(kind.conn, "not_posted")]
    assert got == [("ZZ00T0060|2026-08-20|99212", "posted_short", 6000)], got


def test_an_item_on_the_service_ema_did_not_post_holds_the_part_posted_short(kind):
    """The billers' item on the 99212 (EMA never posted its $60): the line is listed, never a gap that raises AUDIT_GAPS."""
    c = kind.conn
    span(c)
    posted_short_on_one_service(c)
    lk = c.execute("SELECT line_key FROM lines WHERE patient_control_number = 'ZZ00T0060C001' AND procedure_code = '99212'").fetchone()[0]
    add_item(c, "F-unposted-99212", signal="REMIT_NOT_POSTED", category="posting", line_key=lk,
             patient_control_number="ZZ00T0060C001", service_date=SVC2, procedure_code="99212", shortfall_cents=6000)
    kind.reopen()
    a = audit(kind.conn, AFTER)
    r = a["rows"]["not_posted"]
    assert (r["listed_n"], r["listed_cents"], r["gap_n"]) == (1, 6000, 0), gaps(kind.conn, "not_posted")
    assert [x["finding_id"] for x in gaps(kind.conn, "not_posted", "listed")] == ["F-unposted-99212"]
    assert not a["alert"]


def test_what_no_services_shortfall_explains_is_spread_largest_first(kind):
    """One check pays bill 62's 99213 $90 and its 99212 $60. EMA holds the 99213's $90, nothing on the 99212, and a takeback
    of $20 on a 99211 no remittance names: $80 is missing from the bill. The 99212's own $60 goes on the 99212; the $20 no
    service explains goes on the service the check paid most, the 99213. Every cent placed."""
    c = kind.conn
    span(c)
    lk = remit(c, "2026-09-01", "ZZ00T0062C001", [("99213", 150, 90, [("CO", "45", 60)], SVC2),
                                                  ("99212", 100, 60, [("CO", "45", 40)], SVC2)])[0]
    ema_check(c, "CHK-62", "2026-09-05", "2026-09-05", trace_key=tk_of(c, lk))
    ema_line(c, 562, svc=SVC2, cpt="99213", bill="ZZ00T0062", ins_paid=9000, balance=0, status_class="paid")
    ema_line(c, 562, svc=SVC2, cpt="99212", bill="ZZ00T0062", charges=10000, ins_charges=10000, ins_paid=0, balance=10000,
             status_class="pending")
    ema_line(c, 562, svc=SVC2, cpt="99211", bill="ZZ00T0062", charges=5000, ins_charges=5000, ins_paid=-2000, balance=7000,
             status_class="pending")
    kind.reopen()
    a = audit(kind.conn, AFTER)
    got = sorted((x["key"], x["reason"], x["cents"]) for x in gaps(kind.conn, "not_posted"))
    assert got == [("ZZ00T0062|2026-08-20|99212", "posted_short", 6000), ("ZZ00T0062|2026-08-20|99213", "posted_short", 2000)]
    assert a["rows"]["not_posted"]["gap_cents"] == 8000


# ============================================================================== 3. a line with no usual payment, never "$0"
def unsized_world(c) -> dict:
    """Lines of 11102, which the payer has paid only twice (no usual payment on file), in every state: one with no item
    ($200 charged), one an item lists ($300), one a person let go ($250), one past its window that closed in the last 90
    days ($120); and a 99213 denial sized at the usual $90 with no item."""
    _two_paid_11102(c)
    for i in range(4):
        remit(c, "2026-02-05", f"ZZ00T{420 + i:04d}C001", [("99213", 150, 90, [("CO", "45", 60)], "2026-02-01")], method="NON")
    denial(c, 41, code="11102", charge=200)
    lk = denial(c, 42, code="11102", charge=300)
    add_item(c, "F-listed-11102", line_key=lk, patient_control_number="ZZ00T0042C001", service_date="2026-09-20",
             procedure_code="11102", payment_date="2026-10-01")
    lk = denial(c, 43, code="11102", charge=250)
    add_item(c, "F-held-11102", line_key=lk, patient_control_number="ZZ00T0043C001", service_date="2026-09-20",
             procedure_code="11102", payment_date="2026-10-01", status="dismissed", work_state="accepted")
    denial(c, 44, code="11102", charge=120, svc="2026-03-02", paid_on="2026-03-20")
    denial(c, 45)                                    # a 99213 the usual $90 sizes
    deadline = sc._appeal_end("Testcare Health", "other", "2026-03-20", "2026-03-02", **TC, carc="197", paid=False)
    assert plus(TODAY, -sc.PAST_RECENT_DAYS) <= deadline < TODAY
    return {"deadline": deadline}


def all_words(c, day: str = TODAY) -> list[str]:
    """Every sentence the app says about money on the table: the head, the lines and Today's line of money_table, the
    weekly email's section, the Data tab's panel lines, Data health and the alert titles."""
    w = sc.money_table(c, day)["words"]
    out = [w["head"], w["today"]] + list(w["lines"]) + list(w["email"])
    out += sc.panel(c)["lines"]
    out += [f"{x['title']} {x['detail']}" for x in sc.data_health(c, day)]
    out += [x["title"] for x in sc.alert_candidates(c, today=day)]
    return out


def test_a_line_with_no_usual_payment_is_never_said_as_0_and_is_named_with_its_charge(kind, monkeypatch):
    every_limit_confirmed(monkeypatch)
    c = kind.conn
    sc.self_audit(c, today="2026-11-15", force=True)        # an earlier week's audit: this week's gaps are new and alert
    unsized_world(c)
    kind.reopen()
    c = kind.conn
    a = audit(c)
    assert a["alert"] and any(x["kind"] == "AUDIT_GAPS" for x in sc.alert_candidates(c, today=TODAY))
    d = a["rows"]["denials"]
    assert (d["listed_n"], d["listed_unsized_n"], d["listed_unsized_charge_cents"]) == (1, 1, 30000)
    assert (d["held_n"], d["held_unsized_n"], d["held_unsized_charge_cents"]) == (1, 1, 25000)
    assert (d["gap_n"], d["gap_cents"], d["gap_unsized_n"], d["gap_unsized_charge_cents"]) == (2, 9000, 1, 20000)
    assert a["totals"]["past_window"]["recent_unsized_n"] == 1
    said = all_words(c)
    assert not _zeros(said), _zeros(said)
    w = sc.money_table(c, TODAY)["words"]
    assert w["head"] == ("Money on the table: $90 on 1 line and 2 lines with no usual payment on file ($500 charged) still need "
                         "work, by the weekly self-audit of Nov 22, 2026 (services from Jan 1, 2025).")
    assert w["lines"][0] == ("Of it, the lists hold 1 line with no usual payment on file ($300 charged): 0% of the dollars, 33% of "
                             "the lines. $90 on 1 line and 1 line with no usual payment on file ($200 charged) have no item.")
    assert ("A person decided 1 line with no usual payment on file ($250 charged) (let go, accepted or marked paid): not counted "
            "above.") in w["lines"]
    assert ("Past its window by RemitWatch's window rules: 1 line with no usual payment on file ($120 charged) (all closed in "
            "the last 90 days). Never on the table; the Data tab lists the lines of the last 90 days.") in w["lines"]
    # beside lines no usual payment sizes the share of the dollars is never said as the share of all of it (the second
    # review: "the lists hold 0% of it" while they hold a line): the dollars' share and the lines' share, both
    assert w["today"] == ("Money on the table: $90 and 2 lines with no usual payment on file ($500 charged) by the self-audit of "
                          "Nov 22: the lists hold 0% of the dollars (33% of the lines); $90 and 1 line with no usual payment on file "
                          "($200 charged) have no item yet.")
    assert ("- Denials: 1 line with no usual payment on file ($300 charged) on the lists, $90 and 1 line with no usual payment "
            "on file ($200 charged) with no item, 0% of the dollars (33% of the lines) on the lists; a person decided 1 line with "
            "no usual payment on file ($250 charged)") in w["email"]
    # a later week: the last figure, named the same way
    later = sc.money_table(c, "2026-12-07")["words"]
    assert "found $90 and 2 lines with no usual payment on file ($500 charged) on the table" in later["head"]
    assert not _zeros([later["head"], later["today"]] + list(later["lines"]) + list(later["email"]))
    for x in said:
        assert "—" not in x and "_" not in x, x


def test_a_table_whose_only_line_has_no_usual_payment_says_its_charge(kind):
    """The review's case: the only money line is a denial no usual payment sizes ($200 charged)."""
    c = kind.conn
    _two_paid_11102(c)
    denial(c, 41, code="11102", charge=200)
    kind.reopen()
    audit(kind.conn)
    said = all_words(kind.conn)
    assert not _zeros(said), _zeros(said)
    w = sc.money_table(kind.conn, TODAY)["words"]
    assert w["today"] == ("Money on the table: 1 line with no usual payment on file ($200 charged) by the self-audit of Nov 22; "
                          "none of it has an item yet.")
    assert w["lines"][0] == "The lists hold none of it. 1 line with no usual payment on file ($200 charged) has no item."


def test_the_words_of_a_sized_table_read_as_before(kind):
    """Lines a usual payment sizes keep their words: dollars on lines, the share, "has no item"."""
    c = kind.conn
    for i in range(4):
        remit(c, "2026-02-05", f"ZZ00T{420 + i:04d}C001", [("99213", 150, 90, [("CO", "45", 60)], "2026-02-01")], method="NON")
    denial(c, 45)
    lk = denial(c, 46)
    add_item(c, "F-46", line_key=lk, patient_control_number="ZZ00T0046C001", service_date="2026-09-20", payment_date="2026-10-01")
    kind.reopen()
    audit(kind.conn)
    w = sc.money_table(kind.conn, TODAY)["words"]
    assert w["lines"][0] == "The lists hold $90 of it: 50% of the dollars, 50% of the lines. $90 on 1 line has no item."
    assert w["today"] == "Money on the table: $180 by the self-audit of Nov 22: the lists hold 50% of it; $90 has no item yet."
    assert "- Denials: $90 on the lists, $90 with no item, 50% on the lists" in w["email"]


# ------------------------------------------------------------------------------------------- the pages (node harness)
PAGE_JS = r"""
const fs = require('fs'), vm = require('vm'), path = require('path');
const dir = process.argv[2], data = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const read = f => fs.readFileSync(path.join(dir, f), 'utf8');
const html = read('index.html');
const grab = re => { const m = html.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /function qs\([^\n]*\n/].map(grab).join('\n');
const ctx = { console, state: {}, $: () => null, document: { querySelector: () => null, getElementById: () => null }, api: async () => ({}) };
vm.createContext(ctx);
for (const src of [helpers, read('today.js'), read('results.js'), read('ops.js')]) vm.runInContext(src, ctx);
ctx.state.rsData = { table: data.t, labels: { states: {}, closures: {}, work: {}, signals: {} } };
const out = {};
out.denials = ctx.rsTableRowHtml(data.t.latest.rows.find(r => r.key === 'denials'));
out.panel = ctx.rsTableHtml(data.t);
out.today = ctx.tdTableHtml({ money_table: { text: data.t.words.today } });
out.ops = ctx.opSelfcheckHtml({ checks: [], audit: data.audit, lines: data.lines });
out.reasons = ['check_not_posted+posted_short', 'posted_short'].map(r => ctx.opReasonWords(r));
console.log(JSON.stringify(out));
"""


def _page(tmp_path, build, day: str = TODAY) -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    k = Kind("compact", tmp_path)
    try:
        build(k.conn)
        audit(k.conn)
        data = {"t": sc.money_table(k.conn, day), "audit": sc.meta_get(k.conn, sc.K_AUDIT), "lines": sc.panel(k.conn)["lines"]}
    finally:
        k.store.close()
    (tmp_path / "d.json").write_text(json.dumps(data), encoding="utf-8")
    (tmp_path / "p.js").write_text(PAGE_JS, encoding="utf-8")
    res = subprocess.run([node, str(tmp_path / "p.js"), os.path.join(REPO, "remitwatch", "static"), str(tmp_path / "d.json")],
                         capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr[-3000:]
    return json.loads(res.stdout)


def _cells(row_html: str) -> list[str]:
    return re.findall(r'<td class="num">(.*?)</td>', row_html, re.S)


def test_the_results_panel_names_a_line_with_no_usual_payment_with_its_charge_in_every_cell_and_hover(tmp_path, monkeypatch):
    every_limit_confirmed(monkeypatch)
    page = _page(tmp_path, unsized_world)
    den = page["denials"]
    # the denials row: on the lists, no item and decided by a person each hold such a line; none says "$0", hover included
    assert not ZERO.search(den), den
    listed, gap, _share, held, _blind = _cells(den)
    assert "1 line with no usual payment on file ($300 charged)" in listed and 'data-key="audit:listed:denials"' in listed
    assert "$90" in gap and "1 line with no usual payment on file ($200 charged)" in gap and "(2 lines)" in gap
    assert "1 line with no usual payment on file ($250 charged)" in held
    panel = page["panel"]
    all_row = re.search(r'<tr class="rs-table-all">.*?</tr>', panel, re.S).group(0)
    assert not ZERO.search(all_row), all_row
    lead = re.search(r'<div class="rs-table-lead">.*?</div>', panel, re.S).group(0)
    assert not ZERO.search(lead), lead
    assert 'title="Exactly $90.00, and 2 lines with no usual payment on file ($500.00 charged)"' in lead
    week = re.findall(r'<div class="rs-week[^"]*" title="[^"]*">.*?</div>', panel, re.S)[-1]
    assert not ZERO.search(week) and "2 lines with no usual payment on file" in week, week
    assert not ZERO.search(page["today"]) and "($200 charged)" in page["today"]
    ops = page["ops"]
    assert not ZERO.search(ops), ops
    assert "$90 and 2 lines with no usual payment on file ($500 charged) on the table, 0% of its dollars on the lists" in ops
    assert "Past its window by RemitWatch&#39;s window rules: 1 line with no usual payment on file ($120 charged)" in ops
    assert page["reasons"] == ["a check EMA never posted and EMA posted less than the check paid", "EMA posted less than the check paid"]


def test_a_panel_whose_only_line_has_no_usual_payment_shows_no_0(tmp_path):
    """The review's case on the page: the denials row's "No item" cell and Today's line name the $200 charge."""
    def build(c):
        _two_paid_11102(c)
        denial(c, 41, code="11102", charge=200)
    page = _page(tmp_path, build)
    gap = _cells(page["denials"])[1]
    assert not ZERO.search(gap) and "1 line with no usual payment on file ($200 charged)" in gap, gap
    assert not ZERO.search(page["today"]), page["today"]
    week = re.findall(r'<div class="rs-week[^"]*" title="[^"]*">.*?</div>', page["panel"], re.S)[-1]
    assert not ZERO.search(week) and ">1 line<" in week, week
