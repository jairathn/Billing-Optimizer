"""
What a payer allowed on a claim line, as EMA's Production report shows it (ema_lines.allowed), and who reads it.

EMA repeats an answer's allowed amount on every row it posts of that answer: the payment, the contractual write-down, the
deductible, often the charge row too. The column added them up, so a line allowed $100.00 and posted in three rows said
$300.00. It is now one answer's amount: less a reversal of it, the newest answer where a payer answered again, and never two
payers' amounts added. ema_line_payments.allowed (one posting's) was right and stays as it is.

A store whose summaries an earlier build made is summarized again once, from the ledger, with no new report.

Every patient, claim, payer and amount is invented (tests/ema_fixtures.py and the builders of tests/test_guard_unposted_claims.py);
each test runs on the server's file store and on the compact in-memory image the serverless site builds.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import ema_ledger as el
from tests import ema_fixtures as F
from tests.test_guard_unposted_claims import _env, charge, kind, load, pay, run, world  # noqa: F401

D = dt.date
P = F.PAYERS
SVC = D(2026, 3, 2)
APRIL, MAY, JUNE = D(2026, 4, 1), D(2026, 5, 4), D(2026, 6, 3)
FIRST, SECOND = P["bcbs"], P["commercial"]


def row(link, allowed, *, posted=APRIL, cpt="99213", payer=FIRST, reason=None, contractual=0.0, patient=0, **kw):
    """A row beside a payment (a write-down, the patient's share) that repeats the answer's allowed amount."""
    return F.production_row(link=link, cpt=cpt, svc=SVC, posted=posted, payer=payer, reason=reason, contractual=contractual,
                            ins_paid=0.0, allowed=allowed, patient=patient, **kw)


def answer(link, allowed, paid, *, posted=APRIL, check="CHECK88001", payer=FIRST, **kw):
    """One answer in three rows, each with the allowed amount: the payment, the contractual write-down and the deductible."""
    return [pay(link, check, paid, svc=SVC, posted=posted, payer=payer, allowed=allowed, **kw),
            row(link, allowed, posted=posted, payer=payer, reason="CO-45", contractual=150 - allowed if allowed > 0 else 0, **kw),
            row(link, allowed, posted=posted, payer=payer, reason="PR-1", **kw)]


def allowed_of(store, link, cpt="99213"):
    got = store.conn.execute("SELECT allowed FROM ema_lines WHERE link = ? AND cpt = ?", (link, cpt)).fetchall()
    assert len(got) == 1, got
    return got[0][0]


CASES = {
    # one answer in three rows (it read $300.00), and beside a charge row that names the amount as well
    "three rows": (lambda n: [charge(n)] + answer(n, 100, 80), 100),
    "the charge row too": (lambda n: [charge(n, allowed=100)] + answer(n, 100, 80), 100),
    # the answer taken back: nothing the payer allowed stands; and with only its payment row reversed
    "reversed": (lambda n: [charge(n)] + answer(n, 100, 80) + answer(n, -100, -80, posted=MAY, check="CHECK88002"), None),
    "reversed in one row": (lambda n: [charge(n)] + answer(n, 100, 80)
                            + [pay(n, "CHECK88002", -80, svc=SVC, posted=MAY, allowed=-100)], None),
    # taken back and answered again, on one day, for more and for less
    "corrected up": (lambda n: [charge(n)] + answer(n, 100, 80) + answer(n, -100, -80, posted=MAY, check="CHECK88002")
                     + answer(n, 120, 96, posted=MAY, check="CHECK88002"), 120),
    "corrected down": (lambda n: [charge(n)] + answer(n, 100, 80) + answer(n, -100, -80, posted=MAY, check="CHECK88002")
                       + answer(n, 75, 60, posted=MAY, check="CHECK88002"), 75),
    "the same again": (lambda n: [charge(n)] + answer(n, 100, 80) + answer(n, -100, -80, posted=MAY, check="CHECK88002")
                       + answer(n, 100, 80, posted=MAY, check="CHECK88003"), 100),
    # all three on the first day EMA posted anything
    "all in one day": (lambda n: [charge(n)] + answer(n, 100, 80) + answer(n, -100, -80) + answer(n, 75, 60), 75),
    # answered again with nothing taken back: the newest answer, for more and for less
    "a second answer for more": (lambda n: [charge(n)] + answer(n, 100, 80) + answer(n, 120, 16, posted=MAY, check="CHECK88002"), 120),
    "a second answer for less": (lambda n: [charge(n)] + answer(n, 120, 80) + answer(n, 90, 10, posted=MAY, check="CHECK88002"), 90),
    # the newest answer taken back leaves the one before it
    "the newer one reversed": (lambda n: [charge(n)] + answer(n, 100, 80) + answer(n, 120, 16, posted=MAY, check="CHECK88002")
                               + answer(n, -120, -16, posted=JUNE, check="CHECK88003"), 100),
    # part of the amount taken back
    "part of it": (lambda n: [charge(n)] + answer(n, 100, 80) + answer(n, -40, -32, posted=MAY, check="CHECK88002"), 60),
    # taken back and paid as at first, after another answer: the newest answer is the day's own, not the one before it
    "as at first": (lambda n: [charge(n)] + answer(n, 100, 80) + answer(n, 120, 16, posted=MAY, check="CHECK88002")
                    + answer(n, -100, -80, posted=JUNE, check="CHECK88003") + answer(n, 100, 80, posted=JUNE, check="CHECK88003"), 100),
    # a cent's rounding is no part left
    "taken back but for a cent": (lambda n: [charge(n)] + answer(n, 100, 80) + answer(n, -99.99, -80, posted=MAY, check="CHECK88002"), None),
    # two lesions paid alike on one day, and one of the two payments taken back
    "one of two alike": (lambda n: [charge(n, amount=300, units=2.0)] + answer(n, 60, 48, units=2.0)
                         + [pay(n, check, cents, svc=SVC, posted=on, allowed=way * 60, units=2.0)
                            for check, cents, on, way in (("CHECK88003", 48, APRIL, 1), ("CHECK88002", -48, MAY, -1))], 60),
    # a posting that takes all the payer's money back and repeats the amount above zero
    "taken back, the amount repeated": (lambda n: [charge(n)] + answer(n, 100, 80)
                                        + [pay(n, "CHECK88002", -80, svc=SVC, posted=MAY, allowed=100)], None),
    # two payers: never added, the larger one stands; and the other's where the first took its answer back
    "two payers": (lambda n: [charge(n)] + answer(n, 100, 80) + answer(n, 90, 20, posted=MAY, check="PAPER-2", payer=SECOND), 100),
    "two payers, one reversed": (lambda n: [charge(n)] + answer(n, 100, 80) + answer(n, 90, 20, posted=MAY, check="PAPER-2", payer=SECOND)
                                 + answer(n, -100, -80, posted=JUNE, check="CHECK88002"), 90),
    # the same, the amount on the row of the write-down and not on the payment taken back
    "taken back, the amount on the write-down": (lambda n: [charge(n)] + answer(n, 100, 80) + [
        pay(n, "CHECK88002", -80, svc=SVC, posted=MAY), row(n, 100, posted=MAY, reason="CO-45", contractual=-50)], None),
    # a newer answer's own money taken back, its amount repeated above zero: the one before it stands
    "the newer one taken back, the amount repeated": (lambda n: [charge(n)] + answer(n, 100, 80) + answer(n, 120, 16, posted=MAY, check="CHECK88002")
                                                      + [pay(n, "CHECK88003", -16, svc=SVC, posted=JUNE, allowed=120)], 100),
    # part of the money taken back, the amount repeated: one answer still, so the reversal that follows leaves nothing of it
    "taken back in two steps": (lambda n: [charge(n)] + answer(n, 100, 80) + [pay(n, "CHECK88002", -20, svc=SVC, posted=MAY, allowed=100)]
                                + answer(n, -100, -60, posted=JUNE, check="CHECK88003"), None),
    # the first answer's amount said again for $0.00 after another one: the newest answer
    "said again for nothing": (lambda n: [charge(n)] + answer(n, 100, 80) + answer(n, 120, 16, posted=MAY, check="CHECK88002")
                               + [pay(n, "CHECK88003", 0, svc=SVC, posted=JUNE, allowed=100)], 100),
    # taken back and answered again for $0.00 on one day (all of it to the deductible): the new answer stands
    "answered again to the deductible": (lambda n: [charge(n)] + answer(n, 100, 80) + answer(n, -100, -80, posted=MAY, check="CHECK88002")
                                         + [pay(n, "CHECK88002", 0, svc=SVC, posted=MAY, allowed=100)], 100),
    "answered again to the deductible for more": (lambda n: [charge(n)] + answer(n, 90, 45) + answer(n, -90, -45, posted=MAY, check="CHECK88002")
                                                  + [pay(n, "CHECK88002", 0, svc=SVC, posted=MAY, allowed=100)], 100),
    # nothing allowed anywhere
    "no amount": (lambda n: [charge(n), pay(n, "CHECK88001", 80, svc=SVC, posted=APRIL)], None),
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_a_lines_allowed_amount_is_one_answers(world, tmp_path, case):
    store, lg = world
    rows, want = CASES[case]
    n = F.link_no(1)
    load(store, lg, tmp_path, rows(n))
    assert allowed_of(store, n) == (None if want is None else want * 100)


def test_two_units_answered_one_at_a_time_are_added_while_the_charge_holds_them(world, tmp_path):
    """Two lesions of one code on one EMA line, each answered by itself: $100.00 and $60.00 are $160.00 of the $300.00 charged.
    Where the charge cannot hold both, the payer answered the line again: the newest amount."""
    store, lg = world
    a, b = F.link_no(1), F.link_no(2)
    two = {"units": 2.0}
    load(store, lg, tmp_path,
         [charge(a, amount=300, **two)] + answer(a, 100, 80, **two) + answer(a, 60, 48, posted=MAY, check="CHECK88002", **two)
         + [charge(b, amount=150, patient=1, **two)] + answer(b, 100, 80, patient=1, **two)
         + answer(b, 120, 16, posted=MAY, check="CHECK88002", patient=1, **two))
    assert (allowed_of(store, a), allowed_of(store, b)) == (16000, 12000)


def test_the_charge_rows_of_two_units_are_no_answer_of_their_own(world, tmp_path):
    """EMA's charge row repeats the allowed amount of the answer that came later. Two units entered as two charges, both paid on one check at $60.00
    each: the payer allowed $120.00. The charges' own day was read as a third answer: $180.00 where the charge holds it, and one unit's $60.00 where
    it does not."""
    store, lg = world
    a, b = F.link_no(1), F.link_no(2)

    def line(n, amount, **kw):
        two = answer(n, 60, 48, **kw)
        return [charge(n, amount=amount, allowed=60, **kw)] * 2 + two + two
    load(store, lg, tmp_path, line(a, 150) + line(b, 75, patient=1))
    assert (allowed_of(store, a), allowed_of(store, b)) == (12000, 12000)


def test_a_write_down_that_names_another_amount_is_no_second_units_answer(world, tmp_path):
    """Two units paid in one row at $90.00 allowed, and that day a write-down for the second of them whose row names $30.00: the payer allowed $90.00,
    and not $120.00. Where nothing was paid that day, and no check named, the write-down's row is the newest answer: it brings no money, so it
    is not added either."""
    store, lg = world
    a, b = F.link_no(1), F.link_no(2)
    load(store, lg, tmp_path,
         [charge(a, amount=300, units=2.0), pay(a, "CHECK88001", 72, svc=SVC, posted=APRIL, allowed=90), row(a, 30, reason="CO-59", contractual=30)]
         + [charge(b, amount=300, units=2.0, patient=1), pay(b, "CHECK88001", 72, svc=SVC, posted=APRIL, allowed=90, patient=1),
            row(b, 30, reason="PR-1", posted=MAY, patient=1)])
    assert (allowed_of(store, a), allowed_of(store, b)) == (9000, 3000)


UNITS = {
    # five more lesions on one line, one answer for all of them: said again for $0.00 under another check
    "said again for nothing": (5, lambda n: answer(n, 60, 48, units=5.0) + [pay(n, "CHECK88002", 0, svc=SVC, posted=MAY, allowed=60, units=5.0)], 60),
    # part of its money taken back, the amount repeated above zero
    "part of the money taken back": (5, lambda n: answer(n, 60, 48, units=5.0)
                                     + [pay(n, "CHECK88002", -20, svc=SVC, posted=MAY, allowed=60, units=5.0)], 60),
    # answered again for $0.00 with another amount: the newest answer, never the two added
    "another amount for nothing": (5, lambda n: answer(n, 60, 48, units=5.0)
                                   + [pay(n, "CHECK88002", 0, svc=SVC, posted=MAY, allowed=75, units=5.0)], 75),
    # two lesions, each answered by itself for the same amount on one day; and one of the two taken back since
    "two alike in one day": (2, lambda n: answer(n, 60, 48, units=2.0) + answer(n, 60, 48, check="CHECK88002", units=2.0), 120),
    "one of two alike taken back": (2, lambda n: answer(n, 60, 48, units=2.0) + answer(n, 60, 48, check="CHECK88002", units=2.0)
                                    + answer(n, -60, -48, posted=MAY, check="CHECK88003", units=2.0), 60),
    # two lesions answered on two days; the second one's answer taken back in full, the amount repeated above zero
    "one of two taken back, the amount repeated": (2, lambda n: answer(n, 100, 80, units=2.0) + answer(n, 60, 48, posted=MAY, check="CHECK88002", units=2.0)
                                                   + [pay(n, "CHECK88003", -48, svc=SVC, posted=JUNE, allowed=60, units=2.0)], 100),
    # two lesions, the second one's answer said again for $0.00: $160.00 still
    "two, one said again": (2, lambda n: answer(n, 100, 80, units=2.0) + answer(n, 60, 48, posted=MAY, check="CHECK88002", units=2.0)
                            + [pay(n, "CHECK88003", 0, svc=SVC, posted=JUNE, allowed=60, units=2.0)], 160),
}


@pytest.mark.parametrize("case", sorted(UNITS))
def test_only_an_answer_that_brings_money_is_another_units_own(world, tmp_path, case):
    """A line of several units charged $300.00. An answer for each unit is added; one that brings no insurance money and repeats
    an amount already standing is the same answer said again (it read $120.00 for the $60.00 allowed on five lesions)."""
    store, lg = world
    units, rows, want = UNITS[case]
    n = F.link_no(1)
    load(store, lg, tmp_path, [charge(n, amount=300, units=float(units))] + rows(n))
    assert allowed_of(store, n) == want * 100


@pytest.mark.parametrize("answers, units, charge_, want", [
    # a reversal takes an answer of an earlier day before one of its own: $100.00 and then $90.00 in April; on one day in May the
    # $100.00 is taken back and answered again
    ([("2026-04-01", 100, 1, 80), ("2026-04-20", 90, 1, 5), ("2026-05-04", -100, 1, -80), ("2026-05-04", 100, 1, 80)], 1, 150, 100),
    # one cent apart is the same amount
    ([("2026-04-01", 100, 1, 80), ("2026-05-04", -99.99, 1, -80)], 1, 150, 0),
    ([("2026-04-01", 100, 1, 80), ("2026-05-04", -99.98, 1, -80)], 1, 150, 0.02),
    # the charge holds the two answers to the cent, or not
    ([("2026-04-01", 100, 1, 80), ("2026-05-04", 60, 1, 48)], 2, 160, 160),
    ([("2026-04-01", 100, 1, 80), ("2026-05-04", 60, 1, 48)], 2, 159.99, 60),
    ([("2026-04-01", 100, 1, 80), ("2026-05-04", 60, 1, 48)], 1, 300, 60),
    # five lesions, one answer that paid and a newer one that did not: the newest
    ([("2026-04-01", 60, 1, 48), ("2026-05-04", 75, 1, 0)], 5, 300, 75),
    ([], 1, 150, 0),
])
def test_what_one_payer_allowed_from_its_postings_alone(answers, units, charge_, want):
    cents = lambda x: round(x * 100)      # noqa: E731
    got = el.allowed_standing([(d, cents(a), n, cents(m), n if m > 0 else 0) for d, a, n, m in answers], units, cents(charge_))
    assert got == cents(want)


def test_one_postings_allowed_amount_stays_as_it_was(world, tmp_path):
    store, lg = world
    n = F.link_no(1)
    load(store, lg, tmp_path, CASES["corrected up"][0](n))
    got = store.conn.execute("SELECT posted, check_no, allowed FROM ema_line_payments WHERE link = ? ORDER BY posted, allowed", (n,)).fetchall()
    assert [(str(p)[:10], c, a) for p, c, a in got] == [("2026-04-01", "CHECK88001", 10000), ("2026-05-04", "CHECK88002", 2000)], got


def test_a_store_summarized_by_an_earlier_build_is_summarized_again_once_with_no_new_report(world, tmp_path):
    """The old amounts stay in the store until its summaries are made again. The rule they were made by is recorded
    (meta ema:keep_rule): another one means the ledger is read once more, by the next refresh, and never again after."""
    store, lg = world
    n = F.link_no(1)
    load(store, lg, tmp_path, CASES["three rows"][0](n))
    store.conn.execute("UPDATE ema_lines SET allowed = 30000 WHERE link = ?", (n,))
    store.conn.execute("UPDATE meta SET value = '5' WHERE key = 'ema:keep_rule'")
    store.conn.commit()
    again = el.refresh(store, lg, log=lambda *_a: None)
    assert again["part_a"] and allowed_of(store, n) == 10000, again
    assert el.refresh(store, lg, log=lambda *_a: None)["part_a"] is None


# --------------------------------------------------------------------------------------------------- who reads it
@pytest.mark.parametrize("rows, want", [
    # one service paid in two rows of one check, each with the allowed amount: it was read as twice that
    (lambda n: [charge(n), pay(n, "CHECK88001", 40, svc=SVC, posted=APRIL, allowed=60), pay(n, "CHECK88001", 8, svc=SVC, posted=APRIL, allowed=60)], 60),
    # allowed at $100.00, taken back, and allowed again at $75.00: the first answer no longer stands
    (lambda n: CASES["corrected down"][0](n), 75),
    # two units, a payment for each: both
    (lambda n: [charge(n, amount=300, units=2.0)] + answer(n, 100, 80, units=2.0) + answer(n, 60, 48, posted=MAY, check="CHECK88002", units=2.0), 160)])
def test_the_first_payers_allowed_amount_is_the_one_that_stands(world, tmp_path, rows, want):
    """What the items and the weekly check size a second payer's share by (ema_checks.FIRST_ALLOWED_SQL)."""
    from remitwatch.ema_checks import FIRST_ALLOWED_SQL
    store, lg = world
    n = F.link_no(1)
    load(store, lg, tmp_path, rows(n))
    (got,), = store.conn.execute(f"""SELECT {FIRST_ALLOWED_SQL} FROM ema_lines l JOIN ema_line_payments y ON y.link = l.link AND y.svc = l.svc AND y.cpt = l.cpt
                                     GROUP BY l.link, l.svc, l.cpt""").fetchall()
    assert got == want * 100


def _denied(store, link):
    store.conn.row_factory = None
    cols = [r[1] for r in store.conn.execute("PRAGMA table_info(findings)")]
    return [dict(zip(cols, r)) for r in store.conn.execute(
        "SELECT * FROM findings WHERE signal = 'EMA_DENIED' AND COALESCE(stale, 0) = 0 AND ema_link = ?", (link,))]


def test_a_denial_ema_posted_as_its_reasons_alone_is_worth_what_the_payer_allowed(world, tmp_path):
    """A visit charged $250.00: the payer allowed $150.00, cut the $100.00 above it and refused the $150.00 (CO-16). EMA posted
    the two reasons under no check, so only the line's own column says what was allowed. The item is worth $150.00: the two
    rows added up made it worth the whole charge."""
    store, lg = world
    n, kw = F.link_no(1), {"payer": SECOND, "primary": SECOND, "status": "Payment Pending"}
    load(store, lg, tmp_path, [
        charge(n, amount=250, **kw), row(n, 150, reason="CO-45", contractual=100, **kw),
        F.production_row(link=n, cpt="99213", svc=SVC, posted=APRIL, reason="CO-16", noncontractual=150, allowed=150, **kw)])
    run(store, today="2026-05-03")
    got = _denied(store, n)
    assert [(r["expected_cents"], r["shortfall_cents"], r["work_state"]) for r in got] == [(15000, 15000, "work_now")], got


@pytest.mark.parametrize("allowed, want", [(300, 65000), (700, 32500)])
def test_a_refused_procedure_is_the_days_second_only_beside_one_that_was_allowed_more(world, tmp_path, monkeypatch, allowed, want):
    """A Mohs stage worth $650.00 at the payer's usual rate, refused whole, on the day of a repair the payer paid. The payer has
    no usual rate for the repair, so the amount it allowed says what the repair is worth: $300.00 leaves the Mohs the day's
    first procedure, owed in full; $700.00 makes it the second, owed half. Posted in three rows, the $300.00 read as $900.00
    and the Mohs was asked for at half."""
    from remitwatch.detect import Detector
    monkeypatch.setattr(Detector, "_rate", lambda self, g, c, y=None, *a, **k: {"17311": 65000}.get(c))
    store, lg = world
    n, kw = F.link_no(1), {"payer": SECOND, "primary": SECOND, "status": "Payment Pending"}
    load(store, lg, tmp_path, [
        charge(n, "17311", 900, **kw),
        F.production_row(link=n, cpt="17311", svc=SVC, posted=APRIL, reason="CO-16", noncontractual=900, **kw),
        charge(n, "13121", 1000, **kw), pay(n, "PAPER-1", allowed, "13121", svc=SVC, posted=APRIL, allowed=allowed, **kw),
        row(n, allowed, cpt="13121", reason="CO-45", contractual=1000 - allowed, **kw), row(n, allowed, cpt="13121", reason="PR-1", **kw)])
    run(store, today="2026-05-03")
    got = _denied(store, n)
    assert [(r["procedure_code"], r["expected_cents"]) for r in got] == [("17311", want)], got


def test_the_weekly_check_gives_the_patient_no_more_than_the_payer_allowed(world, tmp_path):
    """A visit charged before EMA's report begins, so no charge row says what was left on the patient. The payer allowed $60.00,
    put it on the deductible and refused the $50.00 it usually pays beyond that (CO-97), which EMA wrote off. The patient's
    part is the $60.00: the $50.00 is owed and no item holds it. Its two rows added up made the patient's part $120.00, more
    than the visit is worth, and the check said nothing was owed."""
    from remitwatch import selfcheck as sc
    from tests.test_audit_money_rules import gaps, usual
    store, lg = world
    usual(store.conn, code="99214", payer="CIGNA", payer_id="CG001", paid=110, charge=200)
    n, kw = F.link_no(1), {"payer": "CIGNA", "primary": "CIGNA", "status": "Resolved/Paid"}
    load(store, lg, tmp_path, [
        F.production_row(link=n, cpt="99214", svc=SVC, posted=APRIL, reason="CO-97", noncontractual=50, allowed=60, **kw),
        row(n, 60, cpt="99214", reason="PR-1", **kw)])
    sc.self_audit(store.conn, today="2026-05-03", force=True, why="weekly")
    got = [(x["category"], x["cents"]) for x in gaps(store.conn) if x["key"].endswith("|2026-03-02|99214")]
    assert got == [("auto_written_off_appealable", 5000)], got
