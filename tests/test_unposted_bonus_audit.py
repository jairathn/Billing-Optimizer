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

from remitwatch import selfcheck as sc
from tests.test_audit_money_rules import AFTER, SVC2, _env, audit, check, ema_check, gaps, kind  # noqa: F401
from tests.test_selfcheck import ema_line, remit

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
