"""
The weekly self-audit agrees with detection on a payer's bonus check (the judge read of 11 Dec 2026). A fund pays its bonus
on a remittance as a 'claim' of its own whose only line is procedure code BONUS, paid as charged; the practice never posts
it to a claim in EMA. Detection no longer lists such a check to post (tests/test_unposted_list_fixes.py), so the audit's
row of payments EMA never posted must not count it as money to post with no item (a gap): it is counted apart, in the row's
notes, with its dollars. A real claim paid on the same check EMA never posted stays money to post.

Every rule runs on the server's file store, the compact store of the serverless host and that store's image opened again.
Invented data only (the builders the money tests use).
"""
from __future__ import annotations

import pytest

from remitwatch import selfcheck as sc
from tests.test_audit_money_rules import AFTER, SVC2, _env, audit, check, ema_check, gaps, kind  # noqa: F401
from tests.test_selfcheck import ema_line, payment, remit

FUND = "WELFARE TEST FUND"


def bonus_claim(c, tk: str, pcn: str, dollars: float) -> None:
    """A payer's bonus paid as a claim of its own on payment `tk`: one line, procedure code BONUS, paid as charged."""
    payer, trace, paid_on = c.execute("SELECT payer_name, trace_number, payment_date FROM transactions WHERE transaction_key = ?",
                                      (tk,)).fetchone()
    ck, cents = f"{tk}-B{pcn}", int(round(dollars * 100))
    c.execute("""INSERT INTO claims (claim_key, transaction_key, patient_control_number, claim_status_code, charge_cents, paid_cents,
                 claim_filing_indicator, payer_name, payer_id, payment_date, trace_number, statement_from, statement_to)
                 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""", (ck, tk, pcn, "1", cents, cents, "15", payer, "WF001", paid_on, trace, SVC2, SVC2))
    c.execute("""INSERT INTO lines (line_key, claim_key, transaction_key, procedure_code, charge_cents, paid_cents, allowed_cents,
                 paid_units, service_date, patient_control_number, claim_status_code, payer_name, payer_id, payment_date)
                 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (f"{ck}-L0", ck, tk, "BONUS", cents, cents, cents, 1, SVC2, pcn, "1", payer,
                                                         "WF001", paid_on))
    c.execute("""UPDATE transactions SET claim_paid_total_cents = COALESCE(claim_paid_total_cents, 0) + ?,
                 payment_amount_cents = COALESCE(payment_amount_cents, 0) + ? WHERE transaction_key = ?""", (cents, cents, tk))
    c.commit()


def span(c) -> None:
    """Production's first and newest postings (the span the audit checks payments EMA never posted in)."""
    ema_check(c, "CHK-0", "2026-06-01", "2026-06-01")
    ema_check(c, "CHK-L", "2026-10-20", "2026-10-20")


def test_a_bonus_check_ema_never_posted_is_counted_apart_never_a_gap(kind):
    """The fund's check pays two bonus 'claims' ($12.34 and $400.16) and nothing else; EMA never posted it. No line of
    money to post, no gap: the row's notes count it apart with its dollars."""
    c = kind.conn
    span(c)
    lk = remit(c, "2026-09-01", "QUALITYBONUS", [("BONUS", 12.34, 12.34, [], SVC2)], payer=FUND, payer_id="WF001", cfi="15",
               method="CHK")[0]
    tk = c.execute("SELECT transaction_key FROM lines WHERE line_key = ?", (lk,)).fetchone()[0]
    bonus_claim(c, tk, "BONUSPAYMENT", 400.16)
    kind.reopen()
    a = audit(kind.conn, AFTER)
    assert gaps(kind.conn, "not_posted") == [], gaps(kind.conn, "not_posted")
    p = a["rows"]["not_posted"]
    assert (p["gap_n"], p["gap_cents"], p["bonus_n"], p["bonus_cents"]) == (0, 0, 1, 41250), p
    rows = {r["key"]: r for r in sc.money_table(kind.conn, AFTER)["latest"]["rows"]}
    assert any("bonus" in n and "$413" in n for n in rows["not_posted"]["notes"]), rows["not_posted"]["notes"]   # whole dollars


def test_a_real_claim_on_a_check_with_a_bonus_stays_money_to_post(kind):
    """Control: the same check also pays a real claim ($60 for a 99213) EMA never posted. That claim's $60 is a line of
    money to post (a gap with no item); the $25 bonus beside it is counted apart."""
    c = kind.conn
    span(c)
    tk = check(c, "2026-09-01", [("ZZ00T0071", SVC2, "99213", 60)], payer=FUND)
    bonus_claim(c, tk, "QUALITYBONUS", 25)
    kind.reopen()
    a = audit(kind.conn, AFTER)
    got = [(x["key"], x["reason"], x["cents"]) for x in gaps(kind.conn, "not_posted")]
    assert got == [("ZZ00T0071|2026-08-20|99213", "check_not_posted", 6000)], got
    p = a["rows"]["not_posted"]
    assert (p["bonus_n"], p["bonus_cents"]) == (1, 2500), p


def test_a_bonus_beside_claims_ema_posted_in_full_is_no_money_to_post(kind):
    """A check pays bill 951's 99213 $90 and bill 952's 99212 $60, and the payer's $40 bonus beside them. EMA posted the
    claims' $150 under the check, all on bill 952's line. The bonus in the check's sum made it $40 short, read as money to
    post on bill 951. EMA does not post a bonus to a claim: the check holds what its claims paid, and the $90 is a
    posting to move in EMA, never money to post."""
    c = kind.conn
    span(c)
    tk = check(c, "2026-09-01", [("ZZ00T0951", SVC2, "99213", 90), ("ZZ00T0952", SVC2, "99212", 60)])
    bonus_claim(c, tk, "QUALITYBONUS", 40)
    ema_check(c, "CHK-951", "2026-09-05", "2026-09-05", trace_key=tk, cents=15000)
    ema_line(c, 951, svc=SVC2, cpt="99213", bill="ZZ00T0951", ins_paid=0, balance=15000, status_class="pending")
    ema_line(c, 952, svc=SVC2, cpt="99212", bill="ZZ00T0952", charges=20000, ins_charges=20000, ins_paid=15000, balance=5000,
             status_class="pending")
    kind.reopen()
    a = audit(kind.conn, AFTER)
    np_row, moved = a["rows"]["not_posted"], a["rows"].get("posted_elsewhere") or {}
    assert (np_row["gap_n"], np_row["gap_cents"], moved.get("moved_n"), moved.get("moved_cents")) == (0, 0, 1, 9000), (np_row, moved)


def test_a_bonus_taken_back_beside_a_claim_ema_never_posted_leaves_the_claims_money_to_post(kind):
    """A check pays bill 953's 99213 $82, which EMA never posted, and takes $24 of the payer's earlier bonus back (a bonus
    'claim' paid -$24). The check's sum, $58, capped the money to post and put the rest down as posted elsewhere. The
    claim's $82 is all money to post."""
    c = kind.conn
    span(c)
    tk = check(c, "2026-09-02", [("ZZ00T0953", SVC2, "99213", 82)])
    bonus_claim(c, tk, "QUALITYBONUS", -24)
    ema_line(c, 953, svc=SVC2, cpt="99213", bill="ZZ00T0953", ins_paid=0, balance=15000, status_class="pending")
    kind.reopen()
    a = audit(kind.conn, AFTER)
    got = [(x["key"], x["reason"], x["cents"]) for x in gaps(kind.conn, "not_posted")]
    assert got == [("ZZ00T0953|2026-08-20|99213", "check_not_posted", 8200)], got
    assert not (a["rows"].get("posted_elsewhere") or {}).get("moved_n"), a["rows"].get("posted_elsewhere")


def test_a_bonus_ema_holds_beside_claims_it_over_posts_never_hides_what_a_claim_lacks(kind):
    """The review of 11 Dec 2026: a check pays bill 961's 99213 $85 and bill 962's 99212 $55, and the payer's $45 bonus
    beside them. EMA posted $130 on bill 961's line (its $85 and the bonus) and $25 on bill 962's: bill 962 lacks $30. With
    the bonus left out of the check's sum, its claims ($140) read over-posted (EMA holds $155), and no gap was counted.
    EMA holds more under the check than its claims paid, and bill 961 holds the bonus beyond its own $85: the bonus is in
    it, the check is judged whole, and bill 962's $30 is money to post. Where the bonus sits is read on the claims' own
    side of EMA (each bill's EMA claim and EMA's postings on it under the check, as C4 reads them, which Production's
    lines always come with): the review's third pass, EMA's money under a check on another claim is never the bonus."""
    c = kind.conn
    span(c)
    tk = check(c, "2026-09-01", [("ZZ00T0961", SVC2, "99213", 85), ("ZZ00T0962", SVC2, "99212", 55)])
    bonus_claim(c, tk, "QUALITYBONUS", 45)
    ema_check(c, "CHK-961", "2026-09-05", "2026-09-05", trace_key=tk, cents=15500)
    ema_line(c, 961, svc=SVC2, cpt="99213", bill="ZZ00T0961", charges=20000, ins_charges=20000, ins_paid=13000, balance=7000,
             status_class="paid")
    ema_line(c, 962, svc=SVC2, cpt="99212", bill="ZZ00T0962", ins_paid=2500, balance=12500, status_class="pending")
    _claims_with_links(c, tk, "CHK-961", {(961, "ZZ00T0961", "99213"): 130, (962, "ZZ00T0962", "99212"): 25})
    kind.reopen()
    audit(kind.conn, AFTER)
    got = [(x["key"], x["reason"], x["cents"]) for x in gaps(kind.conn, "not_posted")]
    assert got == [("ZZ00T0962|2026-08-20|99212", "posted_short", 3000)], got


def _claims_with_links(c, tk: str, check_no: str, posted: dict) -> None:
    """EMA's side of a check C4's claim-by-claim reading sees: each bill's EMA claim (the claim-link map) and EMA's
    postings under the check on its line, {(link, bill, code): dollars}."""
    for (link, bill, code), dollars in posted.items():
        c.execute("INSERT INTO ema_link_map (link, bill) VALUES (?, ?)", (link, bill))
        payment(c, link, "2026-09-05", int(round(dollars * 100)), svc=SVC2, cpt=code, check=check_no, in_835=1)
    c.commit()


@pytest.mark.parametrize("on_971", [130, 100], ids=["bonus_on_a_claim", "split_wrong"])
def test_a_bonus_on_a_claim_ema_over_posted_by_it_is_in_the_checks_sum(kind, on_971):
    """A check pays bill 971's 99213 $85 and bill 972's 99212 $95, and the payer's $45 bonus. EMA posted $25 of bill
    972's $95 (it lacks $70) and, on bill 971, $130: its $85 and the bonus. With the bonus left out the check read $25
    short, and $25 was the money to post. Bill 971 holds more than it paid by the bonus: the bonus is in the check's sum,
    and bill 972's $70 is money to post. Control: with bill 971 posted $100 (its $85 and $15 of bill 972's money, never
    the bonus), no claim holds the bonus: the check's claims are $55 short, and that is the money to post."""
    c = kind.conn
    span(c)
    tk = check(c, "2026-09-01", [("ZZ00T0971", SVC2, "99213", 85), ("ZZ00T0972", SVC2, "99212", 95)])
    bonus_claim(c, tk, "QUALITYBONUS", 45)
    ema_check(c, "CHK-971", "2026-09-05", "2026-09-05", trace_key=tk, cents=int((on_971 + 25) * 100))
    ema_line(c, 971, svc=SVC2, cpt="99213", bill="ZZ00T0971", charges=20000, ins_charges=20000, ins_paid=on_971 * 100,
             balance=20000 - on_971 * 100, status_class="paid")
    ema_line(c, 972, svc=SVC2, cpt="99212", bill="ZZ00T0972", ins_paid=2500, balance=12500, status_class="pending")
    _claims_with_links(c, tk, "CHK-971", {(971, "ZZ00T0971", "99213"): on_971, (972, "ZZ00T0972", "99212"): 25})
    kind.reopen()
    audit(kind.conn, AFTER)
    got = [(x["key"], x["reason"], x["cents"]) for x in gaps(kind.conn, "not_posted")]
    assert got == [("ZZ00T0972|2026-08-20|99212", "posted_short", 7000 if on_971 == 130 else 5500)], got


@pytest.mark.parametrize("with_bonus", [False, True], ids=["no_bonus", "bonus_beside"])
def test_money_ema_holds_under_a_mixed_check_on_another_claim_is_never_its_bonus(kind, with_bonus):
    """The review of 11 Dec 2026, its third pass: a check pays bill 981's 99213 $100 and, beside it, the payer's $40 bonus,
    which EMA never posts. EMA posted $110 under the check: $60 on bill 981, and $50 on bill 983, a claim the check did
    not pay ($40 of bill 981's money on the wrong claim, and $10 of another payment's). EMA holds the check's money, $40 of
    it on the wrong claim: a posting to move, no money to post, as with no bonus. Counted as the bonus EMA holds, the $10
    beyond the claim's money kept the bonus in the check's sum ($140, $30 short), and $30 of bill 981's $40 read as money
    to post. EMA's money on another claim is never the bonus: only the check's own claims holding it beyond what they
    paid are."""
    c = kind.conn
    span(c)
    tk = check(c, "2026-09-01", [("ZZ00T0981", SVC2, "99213", 100)])
    if with_bonus:
        bonus_claim(c, tk, "QUALITYBONUS", 40)
    ema_check(c, "CHK-981", "2026-09-05", "2026-09-05", trace_key=tk, cents=11000)
    ema_line(c, 981, svc=SVC2, cpt="99213", bill="ZZ00T0981", ins_paid=6000, balance=9000, status_class="pending")
    ema_line(c, 983, svc=SVC2, cpt="99212", bill="ZZ00T0983", ins_paid=5000, balance=10000, status_class="pending")
    _claims_with_links(c, tk, "CHK-981", {(981, "ZZ00T0981", "99213"): 60, (983, "ZZ00T0983", "99212"): 50})
    kind.reopen()
    a = audit(kind.conn, AFTER)
    np_row, moved = a["rows"]["not_posted"], a["rows"].get("posted_elsewhere") or {}
    assert (np_row["gap_n"], np_row["gap_cents"], moved.get("moved_n"), moved.get("moved_cents")) == (0, 0, 1, 4000), (np_row, moved)


def test_a_bonus_and_a_claims_money_on_one_claim_leave_the_rest_to_post(kind):
    """A check pays bill 961's 99213 $85 and bill 962's 99212 $55, and the payer's $45 bonus. EMA posted $140 on bill 961
    (its $85, the bonus and $10 of bill 962's money) and $25 on bill 962: bill 962 lacks $30, $10 of it on bill 961. EMA
    holds more under the check than its claims paid, and bill 961 holds more than the bonus beyond its own money: the
    bonus is in the check's sum ($185, $20 short). $20 of bill 962's $30 is money to post; the $10 on bill 961 is a
    posting to move."""
    c = kind.conn
    span(c)
    tk = check(c, "2026-09-01", [("ZZ00T0961", SVC2, "99213", 85), ("ZZ00T0962", SVC2, "99212", 55)])
    bonus_claim(c, tk, "QUALITYBONUS", 45)
    ema_check(c, "CHK-961", "2026-09-05", "2026-09-05", trace_key=tk, cents=16500)
    ema_line(c, 961, svc=SVC2, cpt="99213", bill="ZZ00T0961", charges=20000, ins_charges=20000, ins_paid=14000, balance=6000,
             status_class="paid")
    ema_line(c, 962, svc=SVC2, cpt="99212", bill="ZZ00T0962", ins_paid=2500, balance=12500, status_class="pending")
    _claims_with_links(c, tk, "CHK-961", {(961, "ZZ00T0961", "99213"): 140, (962, "ZZ00T0962", "99212"): 25})
    kind.reopen()
    a = audit(kind.conn, AFTER)
    got = [(x["key"], x["reason"], x["cents"]) for x in gaps(kind.conn, "not_posted")]
    assert got == [("ZZ00T0962|2026-08-20|99212", "posted_short", 2000)], got
    moved = a["rows"].get("posted_elsewhere") or {}
    assert (moved.get("moved_n"), moved.get("moved_cents")) == (1, 1000), moved


def test_a_bonus_on_a_large_check_is_weighed_beyond_1_dollar_never_within_half_a_percent(kind):
    """The check above, made large (release 2's merge of NP12, tests/test_audit_unposted_more.py: a check is posted in full
    only within $1): it also pays bill 963's 99215 $9,860, which EMA posted in full. With the bonus in its sum the check
    is $20 short of EMA's $10,025: inside C4's 0.5% share of $10,045 ($50.22), beyond $1. The bonus is weighed as on the
    small check, and bill 962's $20 is money to post, the $10 on bill 961 a posting to move. Within the share, the bonus
    was never weighed: the check read over-posted, and bill 962's $20 was hidden among the postings to move."""
    c = kind.conn
    span(c)
    tk = check(c, "2026-09-01", [("ZZ00T0961", SVC2, "99213", 85), ("ZZ00T0962", SVC2, "99212", 55),
                                 ("ZZ00T0963", SVC2, "99215", 9860)])
    bonus_claim(c, tk, "QUALITYBONUS", 45)
    ema_check(c, "CHK-961", "2026-09-05", "2026-09-05", trace_key=tk, cents=1002500)
    ema_line(c, 961, svc=SVC2, cpt="99213", bill="ZZ00T0961", charges=20000, ins_charges=20000, ins_paid=14000, balance=6000,
             status_class="paid")
    ema_line(c, 962, svc=SVC2, cpt="99212", bill="ZZ00T0962", ins_paid=2500, balance=12500, status_class="pending")
    ema_line(c, 963, svc=SVC2, cpt="99215", bill="ZZ00T0963", charges=986000, ins_charges=986000, ins_paid=986000, balance=0,
             status_class="paid")
    _claims_with_links(c, tk, "CHK-961", {(961, "ZZ00T0961", "99213"): 140, (962, "ZZ00T0962", "99212"): 25,
                                          (963, "ZZ00T0963", "99215"): 9860})
    kind.reopen()
    of, checks = sc._whole_checks(kind.conn, [tk])
    got = checks[of[tk]]
    assert (got["paid"], got["posted"], got["short"], got["full"]) == (1004500, 1002500, 2000, False), got
    a = audit(kind.conn, AFTER)
    got = [(x["key"], x["reason"], x["cents"]) for x in gaps(kind.conn, "not_posted")]
    assert got == [("ZZ00T0962|2026-08-20|99212", "posted_short", 2000)], got
    moved = a["rows"].get("posted_elsewhere") or {}
    assert (moved.get("moved_n"), moved.get("moved_cents")) == (1, 1000), moved


@pytest.mark.parametrize("zero_line", [False, True], ids=["claim_lists_its_own_line", "claim_lists_a_line_at_0"])
def test_a_line_the_check_paid_nothing_never_holds_its_bonus(kind, zero_line):
    """The audit's whole-check reading on detection's own-line rule (ema_checks.bonus_on_claims): a check pays bill 991's
    99213 $100, bill 992's 99212 $60 and the payer's $40 bonus. EMA posted bill 992's $60 under a paper number (money
    posted elsewhere, none to post), and under the check $140 on bill 991's 99213 (its $100 and the bonus, on the line
    the check paid) and $50 on bill 991's 99214, another payment's money. The bonus is on the check's own line: the check
    is judged whole with it, $200 against EMA's $190. Where the check also lists the 99214 at $0 (CO-18: the payer lists a
    line another payment paid), the own-line reading counted that line too: the $50 read as the check's own, the bonus
    was left out, and the check read $160 against $190, over-posted by the other payment's money. A line the check paid
    nothing is never its own line: the same $200."""
    c = kind.conn
    span(c)
    tk = check(c, "2026-09-01", [("ZZ00T0991", SVC2, "99213", 100), ("ZZ00T0992", SVC2, "99212", 60)])
    if zero_line:
        ck = f"{tk}-C0"
        c.execute("""INSERT INTO lines (line_key, claim_key, transaction_key, procedure_code, charge_cents, paid_cents, allowed_cents,
                     paid_units, service_date, patient_control_number, claim_status_code, payer_name, payer_id, payment_date)
                     SELECT ?, claim_key, transaction_key, '99214', 30000, 0, 0, 1, service_date, patient_control_number,
                            claim_status_code, payer_name, payer_id, payment_date FROM lines WHERE line_key = ?""",
                  (f"{ck}-L1", f"{ck}-L0"))
        c.execute("""INSERT INTO adjustments (transaction_key, claim_key, line_key, level, group_code, reason_code, amount_cents)
                     VALUES (?,?,?,?,?,?,?)""", (tk, ck, f"{ck}-L1", "line", "CO", "18", 30000))
        c.execute("UPDATE claims SET charge_cents = charge_cents + 30000 WHERE claim_key = ?", (ck,))
    bonus_claim(c, tk, "QUALITYBONUS", 40)
    ema_check(c, "CHK-991", "2026-09-05", "2026-09-05", trace_key=tk, cents=19000)
    ema_line(c, 991, svc=SVC2, cpt="99213", bill="ZZ00T0991", charges=15000, ins_charges=15000, ins_paid=14000, balance=1000,
             status_class="paid")
    ema_line(c, 991, svc=SVC2, cpt="99214", bill="ZZ00T0991", charges=30000, ins_charges=30000, ins_paid=5000, balance=25000,
             status_class="pending")
    ema_line(c, 992, svc=SVC2, cpt="99212", bill="ZZ00T0992", ins_paid=6000, balance=9000, status_class="pending")
    for link, bill in ((991, "ZZ00T0991"), (992, "ZZ00T0992")):
        c.execute("INSERT INTO ema_link_map (link, bill) VALUES (?, ?)", (link, bill))
    payment(c, 991, "2026-09-05", 14000, svc=SVC2, cpt="99213", check="CHK-991", in_835=1)
    payment(c, 991, "2026-09-05", 5000, svc=SVC2, cpt="99214", check="CHK-991", in_835=1)
    payment(c, 992, "2026-09-08", 6000, svc=SVC2, cpt="99212", check="PAPER00077", in_835=0)
    kind.reopen()
    of, checks = sc._whole_checks(kind.conn, [tk])
    got = checks[of[tk]]
    assert (got["paid"], got["posted"], got["full"]) == (20000, 19000, False), got
    audit(kind.conn, AFTER)
    assert gaps(kind.conn, "not_posted") == [], gaps(kind.conn, "not_posted")
