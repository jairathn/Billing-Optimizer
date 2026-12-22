"""
The Worklist's ranking (owner rule 4: dollars times the payer's historical recovery rate for the pattern, with the basis
shown; remitwatch.selfcheck recovery_rates, expected_value, apply_expected_values) reads every answer the store holds:
the 835 archive, and EMA's books for the lines no remittance answers, each answer counted once. A payer's own record for
the code outranks any level that mixes other payers in, and where the run judged the payer and code (remitwatch.rarely_paid,
the item's "Why <payer> does not pay <code>" facts) the rate and its words are that count.

The review of the real Work now list (2026-12-01) found a payer whose remittances never reach the store (EMA's books only)
denying a code it almost never pays, each item ranked by every payer's rate for the denial's reason. Every claim, payer,
name, amount and date here is invented. Each case runs on both kinds of store: the server's file store and the compact
in-memory store of the serverless host (and that store's image, serialized and opened again the way cloud.load_raw does);
the cycle case runs the detection run on the file store and the compact store.
"""
from __future__ import annotations

import datetime as dt
import itertools
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import ema_checks as ec  # noqa: E402
from remitwatch import ema_reports as er  # noqa: E402
from remitwatch import rarely_paid as rp  # noqa: E402
from remitwatch import selfcheck as sc  # noqa: E402
from tests.test_payer_code_rules import eledger, ema_env, estore  # noqa: E402,F401  (the cycle's stores and ledger)
from tests.test_selfcheck import _env, add_item, ema_line, kind, payment, rates_world, remit  # noqa: E402,F401

TESTCARE = "Testcare Health"            # its remittances are on file (sc._group_kind('TESTCARE HEALTH', 'CI'))
RIVERBEND = "Riverbend Test Plan"       # its remittances never reach the store: its answers are in EMA's books only
HOLLOWPINE = "Hollowpine Test Plan"     # another such payer, with a handful of answers
ZEPHYR = "Zephyr Test Health"           # a payer that denies whole claims (sc._group_kind('ZEPHYR TEST HEALTH', 'CI'))
EMA_NEWEST = "2026-08-01"               # the newest posting EMA shows: a denial posted by May 3 has had 90 days to be paid
_LINK = itertools.count(1)


def ema_newest(conn) -> None:
    """A recent charge in EMA's books (no answer yet): it dates the newest posting the books show."""
    ema_line(conn, 79_999_999, svc="2026-07-28", cpt="99212", bill=None, first_posted=EMA_NEWEST, last_posted=EMA_NEWEST)


def ema_denial(conn, *, payer=RIVERBEND, cpt="77600", svc="2026-01-05", reason=("CO", "B15"), cents=30000, posted="2026-01-20",
               bill=None, name_key=None, paid=None, in_835=0) -> int:
    """One line EMA shows its payer denied for a reason (the $0 answer under the payer's check and the reason's adjustment,
    both posted `posted`), then paid later (`paid`: (posted, cents)) or not. `bill`: the 835 bill EMA's claim maps to (None:
    no remittance matched the claim); `in_835`: the payer's check is one an 835 carries."""
    link = 70_000_000 + next(_LINK)
    paid_cents = paid[1] if paid else 0
    ema_line(conn, link, svc=svc, cpt=cpt, bill=bill, map_method="bill" if bill else None, name_key=name_key,
             payer_group=er.payer_group_of(conn, payer)[0], primary_payer=payer, charges=cents, ins_charges=cents,
             ins_paid=paid_cents, noncontractual=cents, nonroutine=cents, denial_first_posted=posted, first_posted=posted,
             last_posted=paid[0] if paid else posted, ins_answer_rows=1, status_class="denied", balance=cents - paid_cents)
    conn.execute("""INSERT INTO ema_line_reasons (link, svc, cpt, grp, code, reason_class, payer, contractual, noncontractual, rows,
                    first_posted, last_posted) VALUES (?,?,?,?,?,'other',?,0,?,1,?,?)""",
                 (link, svc, cpt, reason[0], reason[1], payer, cents, posted, posted))
    payment(conn, link, posted, 0, svc=svc, cpt=cpt, check=f"7{link}", in_835=in_835, payer=payer)
    if paid:
        payment(conn, link, paid[0], paid[1], svc=svc, cpt=cpt, check=f"8{link}", payer=payer)
    conn.commit()
    return link


def b15_world(conn) -> None:
    """Every payer's B15 denials, from the remittances: Testcare denied 17000 for CO-B15 on 12 claims and paid 10 of them
    later (at its usual $120)."""
    for i in range(12):
        pcn = f"ZZ00T{600 + i:04d}C001"
        remit(conn, "2026-01-12", pcn, [("17000", 200, 0, [("CO", "B15", 200)])])
        if i < 10:
            remit(conn, "2026-02-12", pcn, [("17000", 200, 120, [("CO", "45", 80)])])


def riverbend_77600(conn, n: int = 30, b15: int = 8, paid: int = 1, payer: str = RIVERBEND, keys: int = 1000) -> None:
    """`payer` denied 77600 on `n` lines only EMA's books show (`b15` of them for CO-B15, the rest for CO-96) and paid the
    first `paid` of them later."""
    for i in range(n):
        ema_denial(conn, payer=payer, svc=f"2026-01-{5 + i % 20:02d}", reason=("CO", "B15" if i < b15 else "96"),
                   name_key=keys + i, paid=("2026-03-01", 30000) if i < paid else None)


def ema_item(payer=RIVERBEND, carc="B15", code="77600", cents=13500, **kw) -> dict:
    return dict({"category": "denial", "signal": "EMA_DENIED", "carc": carc, "payer_group": payer, "procedure_code": code,
                 "service_date": "2026-01-05", "shortfall_cents": cents,
                 "evidence": json.dumps({"lines": [[code, "2026-01-05", cents, f"CO-{carc}", "2026-01-20", cents]]})}, **kw)


def worklist_order(conn) -> list[str]:
    """The items in the Worklist's "Most likely money first" order (api.findings, sort=value): its own value expression."""
    from remitwatch import api
    v = api._value_sql({"expected_value_cents"})
    return [r[0] for r in conn.execute(f"SELECT finding_id FROM findings WHERE COALESCE(stale, 0) = 0 "
                                       f"ORDER BY ({v}) IS NULL, {v} DESC, finding_id")]


# ============================================================================ a payer's own record outranks the others'
def test_a_payer_whose_answers_only_emas_books_hold_is_ranked_by_its_own_record_for_the_code(kind):
    """Riverbend's remittances never reach the store. EMA's books show it denied 77600 on 30 lines (8 for CO-B15) and paid
    one later. Every payer's CO-B15 denials were mostly paid later (Testcare's, from the remittances), but Riverbend's own
    record for the code decides its item: it ranks below a smaller item of a pattern that pays."""
    c = kind.conn
    rates_world(c)
    b15_world(c)
    ema_newest(c)
    riverbend_77600(c)
    kind.reopen()
    c = kind.conn
    r = sc.recovery_rates(c)
    own = r["levels"]["gc"][f"{RIVERBEND}|77600"]
    assert (own["n"], own["paid_n"]) == (30, 1)
    assert r["levels"]["r"]["B15"]["rate"] > 0.5                        # other payers' B15 denials: mostly paid later
    cents, rate, basis = sc.expected_value(ema_item(), r)
    assert rate == own["rate"] and rate < 0.1 and cents == round(13500 * rate)
    assert basis.startswith(f"payer group x code: {RIVERBEND} later paid 1 of 30 of its denials of 77600"), basis
    # its own B15 denials: 8, all of 77600
    assert "payer group x code x reason and payer group x reason had fewer than 10 cases" in basis
    # the Worklist's order: Testcare's smaller B15 item (a pattern it pays) comes first
    add_item(c, "F-riverbend", signal="EMA_DENIED", carc="B15", payer_group=RIVERBEND, procedure_code="77600", shortfall_cents=13500,
             expected_cents=13500, evidence=ema_item()["evidence"])
    add_item(c, "F-testcare", signal="DENIED_OTHER", carc="B15", payer_group=TESTCARE, procedure_code="17000", shortfall_cents=6000,
             expected_cents=6000, line_key="ZZ-LINE-1")
    sc.apply_expected_values(c, r)
    assert worklist_order(c) == ["F-testcare", "F-riverbend"]
    ev, got, words = c.execute("SELECT expected_value_cents, recovery_rate, recovery_basis FROM findings WHERE finding_id='F-riverbend'").fetchone()
    assert (ev, got) == (cents, rate) and words == basis


def test_the_reason_level_is_used_only_when_the_payer_has_too_few_cases_for_the_code(kind):
    """Riverbend denied 77600 twelve times (twice for CO-B15) and paid none: its B15 item takes its own code's record (0 of
    12), not every payer's B15 rate. Hollowpine has four denials of 77600 on file: too few, so every payer's B15 rate is
    used, and the words say Hollowpine's own count is too small."""
    c = kind.conn
    rates_world(c)
    b15_world(c)
    ema_newest(c)
    riverbend_77600(c, n=12, b15=2, paid=0)
    riverbend_77600(c, n=4, b15=4, paid=0, payer=HOLLOWPINE, keys=3000)
    kind.reopen()
    r = sc.recovery_rates(kind.conn)
    cents, rate, basis = sc.expected_value(ema_item(), r)
    assert (cents, rate) == (0, 0.0)
    assert basis.startswith(f"payer group x code: {RIVERBEND} later paid 0 of 12 of its denials of 77600 (0% of their dollars)"), basis
    cents, rate, basis = sc.expected_value(ema_item(payer=HOLLOWPINE), r)
    reason = r["levels"]["r"]["B15"]
    assert reason["n"] == 12 + 2 + 4 and rate == reason["rate"] and cents == round(13500 * rate)
    assert basis.startswith("reason: all payers later paid"), basis
    assert f"{HOLLOWPINE} has 4 denials of 77600 on file, fewer than 10" in basis


def test_a_payer_with_its_own_remittance_history_keeps_todays_level(kind):
    """Testcare's 12 denials of 99213 for CO-197 (4 paid later) stand in the remittances: its item keeps the payer x code x
    reason rate, now named in its own words. Another payer's denials only EMA saw add nothing to it."""
    c = kind.conn
    rates_world(c)
    ema_newest(c)
    riverbend_77600(c, n=6, b15=0, paid=0)
    for i in range(6):
        ema_denial(c, cpt="99213", reason=("CO", "197"), cents=15000, name_key=5000 + i)
    kind.reopen()
    r = sc.recovery_rates(kind.conn)
    assert r["levels"]["gcr"][f"{TESTCARE}|99213|197"]["n"] == 12
    cents, rate, basis = sc.expected_value({"category": "denial", "signal": "DENIED_AUTH", "carc": "CO-197", "payer_group": TESTCARE,
                                            "procedure_code": "99213", "shortfall_cents": 9000}, r)
    assert cents == 3000 and rate == pytest.approx(4 / 12, abs=0.01)
    assert basis == f"payer group x code x reason: {TESTCARE} later paid 4 of 12 of its denials of 99213 for reason 197 (33% of their dollars)"


def test_a_denial_ema_shows_with_no_reason_is_ranked_by_the_payers_own_record_for_the_code(kind):
    """EMA's A/R shows Riverbend denied 77600 with no reason posted (an "A/R Denied" item: no reason code). Riverbend's own
    denials of 77600 (30, one paid later) decide its rate, never its full dollars as if it were sure to be paid: it ranks
    below a smaller item of a pattern that pays. With too few of its own (Hollowpine), every payer's denials decide, and
    the words say so. A second payer never billed is no payer's denial: its full dollars, as before."""
    c = kind.conn
    rates_world(c)
    b15_world(c)
    ema_newest(c)
    riverbend_77600(c)
    kind.reopen()
    c = kind.conn
    r = sc.recovery_rates(c)
    own = r["levels"]["gc"][f"{RIVERBEND}|77600"]
    ar = ema_item(carc=None, evidence=json.dumps({"lines": [["77600", "2026-01-05", 13500, "A/R Denied", "2026-01-20", 13500]]}))
    cents, rate, basis = sc.expected_value(ar, r)
    assert rate == own["rate"] and rate < 0.1 and cents == round(13500 * rate)
    assert basis == (f"payer group x code: {RIVERBEND} later paid 1 of 30 of its denials of 77600 ({own['rate']:.0%} of their "
                     "dollars), all from EMA's books; EMA shows no reason for this denial"), basis
    cents, rate, basis = sc.expected_value(dict(ar, payer_group=HOLLOWPINE), r)
    assert rate == r["all"]["rate"] and cents == round(13500 * rate)
    assert basis.startswith("all denials:") and basis.endswith(
        f"; EMA shows no reason for this denial, and {HOLLOWPINE} has 0 denials of 77600 on file, fewer than 10"), basis
    second = {"category": "denial", "signal": "SECONDARY_NOT_BILLED", "carc": None, "payer_group": RIVERBEND,
              "procedure_code": "77600", "shortfall_cents": 5000, "line_key": "ZZ-LINE-3"}
    assert sc.expected_value(second, r) == (5000, None, sc.NO_HISTORY_WORDS)
    # the run writes it on the item, and the Worklist ranks it below Testcare's smaller B15 item
    add_item(c, "F-ar-denied", signal="EMA_DENIED", carc=None, payer_group=RIVERBEND, procedure_code="77600", shortfall_cents=13500,
             expected_cents=13500, service_date="2026-01-05", evidence=ar["evidence"])
    add_item(c, "F-testcare", signal="DENIED_OTHER", carc="B15", payer_group=TESTCARE, procedure_code="17000", shortfall_cents=6000,
             expected_cents=6000, line_key="ZZ-LINE-1")
    sc.apply_expected_values(c, r)
    assert worklist_order(c) == ["F-testcare", "F-ar-denied"]


@pytest.mark.parametrize("how", ["bill", "check", "patient"])
def test_an_answer_in_both_the_remittances_and_emas_books_is_counted_once(kind, how):
    """Testcare's denial of 99213 is on an 835 and in EMA's books (EMA's claim maps to the 835's bill, its $0 answer is under a
    check an 835 carries, or the patient, day and code are the 835's): one answer. A second denial only EMA saw is the other."""
    c = kind.conn
    ema_newest(c)
    pcn = "ZZ00T0500C001"
    remit(c, "2026-01-10", pcn, [("99213", 150, 0, [("CO", "197", 150)], "2026-01-02")])
    remit(c, "2026-08-01", "ZZ00T0999C001", [("99213", 150, 90, [("CO", "45", 60)])])          # the newest remittance
    nk = None
    if how == "patient":
        c.execute("UPDATE claims SET patient_last = 'TESTPERSON', patient_first = 'ANN' WHERE patient_control_number = ?", (pcn,))
        ec._prepare(c)
        nk = c.execute("SELECT rw_name_key('TESTPERSON', 'ANN')").fetchone()[0]
        assert nk is not None
    ema_denial(c, payer=TESTCARE, cpt="99213", svc="2026-01-02", reason=("CO", "197"), cents=15000, posted="2026-01-12",
               bill="ZZ00T0500" if how == "bill" else None, in_835=1 if how == "check" else 0, name_key=nk)
    ema_denial(c, payer=TESTCARE, cpt="99213", svc="2026-01-03", reason=("CO", "197"), cents=15000, posted="2026-01-12", name_key=777)
    kind.reopen()
    r = sc.recovery_rates(kind.conn)
    assert r["levels"]["gcr"][f"{TESTCARE}|99213|197"]["n"] == 2
    assert r["sources"] == {"835": 1, "ema": 1}
    assert sc.meta_get(kind.conn, sc.K_RATES)["sources"] == {"835": 1, "ema": 1}


# ================================================================ the run's "why not paid" facts and the rate agree
def test_the_why_not_paid_facts_decide_the_rate_and_the_words(kind):
    """Where the run judged the payer and code (rarely_paid's evidence, kept in meta by the detection run), the item's rate is
    that count and the words name it, the same numbers its "Why <payer> does not pay <code>" block shows: EMA's books for a
    payer whose remittances never reach the store; the remittances when they hold enough answers, even where the payer x
    code x reason level has its own cases. Fewer than 10 answers: the levels decide, as before."""
    c = kind.conn
    rates_world(c)
    b15_world(c)
    ema_newest(c)
    riverbend_77600(c)
    pairs = {rp.pattern_key(RIVERBEND, "77600", "2026-01-05"): {"code": "77600", "answered": 0, "paid": 0, "groups": [RIVERBEND],
                                                               "widened": False, "from": "2025-01-01", "to": None,
                                                               "ema": {"answered": 232, "paid": 3}},
             rp.pattern_key(TESTCARE, "99213", "2026-03-02"): {"code": "99213", "answered": 40, "paid": 2, "groups": [TESTCARE],
                                                              "widened": False, "from": "2025-01-01", "to": None,
                                                              "ema": {"answered": 38, "paid": 30}},
             rp.pattern_key(TESTCARE, "11102", "2026-03-02"): {"code": "11102", "answered": 6, "paid": 0, "groups": [TESTCARE],
                                                              "widened": False, "from": "2025-01-01", "to": None,
                                                              "ema": {"answered": 4, "paid": 0}}}
    rp.save(c, pairs, at="2026-08-02T00:00:00+00:00", run_id="r1")
    c.commit()
    kind.reopen()
    c = kind.conn
    r = sc.recovery_rates(c)
    cents, rate, basis = sc.expected_value(ema_item(), r)
    assert rate == pytest.approx(3 / 232, abs=1e-4) and cents == round(13500 * rate)
    assert basis == (f"payer group x code, all answers: {RIVERBEND} paid 3 of 232 of its answers to 77600 (1%; EMA's books, "
                     "services from 2025-01-01)")
    drawer = rp.evidence_words(pairs[rp.pattern_key(RIVERBEND, "77600", "2026-01-05")], RIVERBEND)
    assert any("insurance paid 3 of the 232 it shows answered" in w for w in drawer)        # the same count, in the drawer
    line = {"category": "denial", "signal": "DENIED_AUTH", "carc": "CO-197", "payer_group": TESTCARE, "procedure_code": "99213",
            "service_date": "2026-03-02", "line_key": "ZZ-LINE-2", "paid_cents": 0, "shortfall_cents": 9000}
    cents, rate, basis = sc.expected_value(line, r)
    assert rate == pytest.approx(2 / 40) and cents == 450
    assert basis.startswith(f"payer group x code, all answers: {TESTCARE} paid 2 of 40 of its answers to 99213 (5%; its remittances"), basis
    cents, rate, basis = sc.expected_value(dict(line, procedure_code="11102", carc="197"), r)
    assert basis.startswith(f"payer group x reason: {TESTCARE} later paid 4 of 15 of its denials for reason 197"), basis
    assert "fewer than 10" in basis
    # the run writes the same on the item, and the Worklist ranks it by it
    add_item(c, "F-riverbend", signal="EMA_DENIED", carc="B15", payer_group=RIVERBEND, procedure_code="77600", shortfall_cents=13500,
             expected_cents=13500, service_date="2026-01-05", evidence=ema_item()["evidence"])
    sc.apply_expected_values(c, r)
    got = c.execute("SELECT recovery_rate, recovery_basis FROM findings WHERE finding_id='F-riverbend'").fetchone()
    assert got[0] == pytest.approx(3 / 232, abs=1e-4) and f"{RIVERBEND} paid 3 of 232 of its answers to 77600" in got[1]


def test_the_payers_own_record_comes_first_its_reason_then_its_code_then_its_answers(kind):
    """The payer's own record, before any payer's: its denials for the reason on every code when they hold 10 (the
    reason foretells a recovery better than the code on the practice's own denials), else its denials of the code, else
    the run's count of its answers to the code (paid or not) where that holds 10, and only then every payer's rate for
    the reason, the words saying how few the payer has. Riverbend has three mature B15 denials of 77600; the run's facts
    hold 12 of its answers to the code, half of them paid (not a code it almost never pays)."""
    c = kind.conn
    rates_world(c)
    b15_world(c)
    ema_newest(c)
    riverbend_77600(c, n=3, b15=3, paid=0)
    facts = {"code": "77600", "answered": 0, "paid": 0, "groups": [RIVERBEND], "widened": False, "from": "2025-01-01", "to": None,
             "ema": {"answered": 12, "paid": 6}}
    rp.save(c, {rp.pattern_key(RIVERBEND, "77600", "2026-01-05"): facts}, at="2026-08-02T00:00:00+00:00", run_id="r1")
    c.commit()
    kind.reopen()
    r = sc.recovery_rates(kind.conn)
    assert r["levels"]["gc"][f"{RIVERBEND}|77600"]["n"] == 3 and r["levels"]["gr"][f"{RIVERBEND}|B15"]["n"] == 3
    cents, rate, basis = sc.expected_value(ema_item(), r)
    assert (cents, rate) == (6750, 0.5)
    assert basis == (f"payer group x code, all answers: {RIVERBEND} paid 6 of 12 of its answers to 77600 (50%; EMA's books, services "
                     "from 2025-01-01); payer group x code x reason and payer group x reason and payer group x code had fewer than "
                     "10 cases")
    # eight answers: too few to stand for the code; every payer's B15 denials, and the words say how few Riverbend has
    rp.save(kind.conn, {rp.pattern_key(RIVERBEND, "77600", "2026-01-05"): dict(facts, ema={"answered": 8, "paid": 4})},
            at="2026-08-02T00:00:00+00:00", run_id="r2")
    r = sc.recovery_rates(kind.conn)
    cents, rate, basis = sc.expected_value(ema_item(), r)
    assert rate == r["levels"]["r"]["B15"]["rate"] and basis.startswith("reason: all payers later paid 10 of 15 of their denials "
                                                                        "for reason B15"), basis
    assert basis.endswith(f"; {RIVERBEND} has 3 denials of 77600 on file, fewer than 10"), basis
    # its B15 denials of another code bring its own reason record to 15: that decides, before its thin record for the code
    for i in range(12):
        ema_denial(kind.conn, cpt="17110", svc=f"2026-02-{1 + i:02d}", name_key=6000 + i)
    r = sc.recovery_rates(kind.conn)
    cents, rate, basis = sc.expected_value(ema_item(), r)
    assert (cents, rate) == (0, 0.0) and basis == (f"payer group x reason: {RIVERBEND} later paid 0 of 15 of its denials for reason "
                                                   "B15 (0% of their dollars), all from EMA's books; payer group x code x reason had "
                                                   "fewer than 10 cases")
    # its denials of the code reach 10 too: its reason record still comes first
    riverbend_77600(kind.conn, n=8, b15=0, paid=0, keys=6100)
    r = sc.recovery_rates(kind.conn)
    assert r["levels"]["gc"][f"{RIVERBEND}|77600"]["n"] == 11
    basis = sc.expected_value(ema_item(), r)[2]
    assert basis.startswith(f"payer group x reason: {RIVERBEND} later paid 0 of 15"), basis
    # a payer with no record of its own: every payer's B15 denials, and the words say how few it has
    cents, rate, basis = sc.expected_value(ema_item(payer="Quillfield Test Plan"), r)
    assert basis.startswith("reason: all payers later paid") and basis.endswith(
        "; Quillfield Test Plan has 0 denials of 77600 on file, fewer than 10"), basis


def test_emas_books_are_judged_mature_by_their_own_newest_posting(kind):
    """EMA's books run on their own clock: their newest posting is a leap day (2028-02-29), so a denial posted 90 days
    before it (2027-12-01, across the year's end) has had its time and counts; one posted a day later has not. The
    remittances' newest payment (years earlier) does not decide for EMA's books."""
    c = kind.conn
    rates_world(c)                                          # the newest remittance: 2026-08-01
    ema_line(c, 79_999_998, svc="2028-02-20", cpt="99212", bill=None, first_posted="2028-02-29", last_posted="2028-02-29")
    for i, posted in enumerate(["2027-12-01"] * 10 + ["2027-12-02"] * 5):
        ema_denial(c, cpt="17110", svc="2027-11-15", posted=posted, name_key=7000 + i)
    kind.reopen()
    r = sc.recovery_rates(kind.conn)
    assert r["levels"]["gc"][f"{RIVERBEND}|17110"]["n"] == 10 and r["sources"]["ema"] == 10


def ema_line_case(c, link: int, *, payer=RIVERBEND, primary=None, cpt="17110", svc="2026-01-05", reason=("CO", "B15"),
                  cents=30000, posted="2026-01-20", name_key=None, pays=(), nonroutine=None, reason_rows=1) -> None:
    """One EMA line denied by `payer` for `reason` (posted `posted`; `reason_rows` posting rows of it, netting to
    `nonroutine` when given: a denial taken back is two rows netting to 0), on a claim whose primary payer is `primary`
    (the denying payer when not given), with the insurance money `pays`: [(posted, cents)] (a negative amount takes
    money back), each under a check no 835 carries."""
    first = primary or payer
    ema_line(c, link, svc=svc, cpt=cpt, bill=None, name_key=name_key, payer_group=er.payer_group_of(c, first)[0], primary_payer=first,
             charges=cents, ins_charges=cents, ins_paid=sum(p[1] for p in pays), noncontractual=cents if nonroutine is None else nonroutine,
             nonroutine=cents if nonroutine is None else nonroutine, denial_first_posted=posted, first_posted=posted,
             last_posted=max([posted] + [p[0] for p in pays]), ins_answer_rows=1 + len(pays), status_class="denied")
    if reason:
        c.execute("""INSERT INTO ema_line_reasons (link, svc, cpt, grp, code, reason_class, payer, contractual, noncontractual, rows,
                     first_posted, last_posted) VALUES (?,?,?,?,?,'other',?,0,?,?,?,?)""",
                  (link, svc, cpt, reason[0], reason[1], payer, cents if nonroutine is None else nonroutine, reason_rows, posted,
                   max([posted] + [p[0] for p in pays]) if reason_rows > 1 else posted))
    payment(c, link, posted, 0, svc=svc, cpt=cpt, check=f"7{link}", payer=payer)
    for j, (day, amount) in enumerate(pays):
        c.execute("""INSERT INTO ema_line_payments (link, svc, cpt, check_no, posted, payer, role, ins_paid, rows, name_key, in_835)
                     VALUES (?,?,?,?,?,?,'primary',?,1,?,0)""", (link, svc, cpt, f"8{link}{j}", day, payer, amount, name_key))
    c.commit()


def test_which_lines_in_emas_books_are_a_payers_denial_and_what_counts_as_paid_later(kind):
    """Only a denial with nothing paid, by the payer the claim went to first, counts; money taken back is no payment; a
    claim sent again for the same patient, date and code and paid there is the denial recovered (71 days later). A
    denial EMA posted and then took back counts when insurance money followed it (the payer overturned it and paid, 49
    days later: the 835 archive counts such a denial line and its later payment too); taken back with nothing paid after
    it, or a reason that was never more than one $0 row, it decides nothing."""
    c = kind.conn
    ema_newest(c)
    ema_line_case(c, 71_000_001)                                                     # denied, never paid: a case
    ema_line_case(c, 71_000_002, pays=[("2026-01-20", 9000)])                        # paid the day it was denied: a reduction
    ema_line_case(c, 71_000_003, pays=[("2026-03-01", 30000), ("2026-03-15", -30000)])   # paid, then taken back: not paid
    ema_line_case(c, 71_000_004, reason=("CO", "B15"), cents=30000, nonroutine=0)        # a $0 reason row: no denial
    ema_line_case(c, 71_000_010, nonroutine=0, reason_rows=2, pays=[("2026-03-10", 30000)])   # overturned and paid: recovered
    ema_line_case(c, 71_000_011, nonroutine=0, reason_rows=2)                        # taken back, nothing paid: a correction?
    ema_line_case(c, 71_000_005, primary="Testcare Health")                          # Riverbend second: not its answer as primary
    ema_line_case(c, 71_000_006, name_key=4242)                                      # denied, then sent again on 71_000_007
    ema_line(c, 71_000_007, svc="2026-01-05", cpt="17110", bill=None, name_key=4242, payer_group=RIVERBEND, primary_payer=RIVERBEND,
             charges=30000, ins_paid=30000, first_posted="2026-02-10", last_posted="2026-04-01", status_class="paid")
    c.execute("""INSERT INTO ema_line_payments (link, svc, cpt, check_no, posted, payer, role, ins_paid, rows, name_key, in_835)
                 VALUES (71000007, '2026-01-05', '17110', '9900001', '2026-04-01', ?, 'primary', 30000, 1, 4242, 0)""", (RIVERBEND,))
    ema_line_case(c, 71_000_008, posted="2026-06-01")                                # too recent to judge (EMA's newest: Aug 1)
    ema_line_case(c, 71_000_009, reason=("CO", "23"))                                # a routine reason for the rates: no denial
    c.commit()
    kind.reopen()
    r = sc.recovery_rates(kind.conn)
    assert r["sources"] == {"835": 0, "ema": 4}
    got = r["levels"]["gc"][f"{RIVERBEND}|17110"]
    assert (got["n"], got["paid_n"], got["ema_n"]) == (4, 2, 4) and r["levels"]["gcr"][f"{RIVERBEND}|17110|B15"]["n"] == 4
    assert got["median_days"] == 49                    # the two recoveries, 49 and 71 days: the lower middle (_pct)
    assert f"{TESTCARE}|17110" not in r["levels"]["gc"]


def test_a_small_cut_weighs_what_was_refused_in_the_payers_rate(kind):
    """Riverbend denied ten whole visits ($150.00 each) and paid five of them $90.00 later: 60% of the dollars it denied. On ten
    other visits it left $90.00 to the deductible, wrote $58.50 down and refused $1.50. Denials are read from $1.00 now, and
    each $1.50 was weighed as a whole denied visit, so the rate fell to 33% and Riverbend's real denials ranked lower. A
    refusal of part of a line weighs the part refused: $15.00 in all."""
    c = kind.conn
    ema_newest(c)
    for i in range(10):
        ema_denial(c, cpt="99213", cents=15_000, reason=("CO", "16"), name_key=8_000 + i, paid=("2026-03-01", 9_000) if i < 5 else None)
    kind.reopen()
    c = kind.conn
    before = sc.recovery_rates(c)["levels"]["gc"][f"{RIVERBEND}|99213"]
    assert (before["n"], before["denied_cents"], before["paid_cents"], before["rate"]) == (10, 75_000, 45_000, 0.6)
    for i in range(10):
        link = ema_denial(c, cpt="99213", cents=15_000, reason=("CO", "104"), name_key=8_100 + i)
        c.execute("UPDATE ema_line_reasons SET noncontractual = 150 WHERE link = ?", (link,))
        c.execute("UPDATE ema_lines SET noncontractual = 150, nonroutine = 150, contractual = 5850, balance = 9000 WHERE link = ?", (link,))
    c.commit()
    kind.reopen()
    r = sc.recovery_rates(kind.conn)
    got = r["levels"]["gc"][f"{RIVERBEND}|99213"]
    assert (got["n"], got["denied_cents"], got["paid_cents"], got["rate"]) == (20, 75_000 + 1_500, 45_000, 0.5882)
    small = r["levels"]["gcr"][f"{RIVERBEND}|99213|104"]
    assert (small["n"], small["denied_cents"], small["paid_cents"]) == (10, 1_500, 0)


def test_facts_the_run_did_not_write_as_counts_are_left_out(kind):
    """The run's facts are read as counts only: a pair that is not an object, counts that are text, true or negative, or
    more paid than answered decide nothing (the levels do). A payer's name in another script is named as it is."""
    c = kind.conn
    rates_world(c)
    pairs = {"x|99213||payer_policy": "not a pair", "y|1||payer_policy": None,
             rp.pattern_key(TESTCARE, "99213", "2026-03-02"): {"code": "99213", "answered": "40", "paid": True, "ema": {"answered": 41}},
             rp.pattern_key(TESTCARE, "11102", "2026-03-02"): {"code": "11102", "answered": 30, "paid": 31},
             rp.pattern_key(TESTCARE, "17000", "2026-03-02"): {"code": "17000", "answered": 30, "paid": 0, "ema": ["232"]},
             rp.pattern_key("Ñandú Salud Plan", "77600", "2026-01-05"): {"code": "77600", "answered": 0, "paid": 0,
                                                                          "ema": {"answered": 40, "paid": -1}},
             rp.pattern_key("Øresund Health Plan", "77600", "2026-01-05"): {"code": "77600", "answered": 0, "paid": 0,
                                                                            "from": "2026-01-01", "to": None,
                                                                            "ema": {"answered": 40, "paid": 1}}}
    c.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (rp.WHY_META, json.dumps({"pairs": pairs})))
    c.commit()
    kind.reopen()
    r = sc.recovery_rates(kind.conn)
    assert set(r["facts"]) == {rp.pattern_key("Øresund Health Plan", "77600", "2026-01-05")}
    line = {"category": "denial", "signal": "DENIED_AUTH", "carc": "CO-197", "payer_group": TESTCARE, "procedure_code": "99213",
            "service_date": "2026-03-02", "line_key": "ZZ-LINE-2", "paid_cents": 0, "shortfall_cents": 9000}
    assert sc.expected_value(line, r)[2].startswith(f"payer group x code x reason: {TESTCARE} later paid 4 of 12")
    assert sc.expected_value(dict(line, procedure_code="11102"), r)[2].startswith("payer group x reason:")
    assert sc.expected_value(ema_item(payer="Ñandú Salud Plan"), r)[2].startswith("all denials:")      # paid -1: not a count
    cents, rate, basis = sc.expected_value(ema_item(payer="Øresund Health Plan"), r)
    assert (cents, rate) == (round(13500 * 0.025), 0.025)
    assert basis == ("payer group x code, all answers: Øresund Health Plan paid 1 of 40 of its answers to 77600 (2%; EMA's books, "
                     "services from 2026-01-01)")


# ============================================================== a whole-claim denial: each unpaid code by its own record
def whole_claim(c, pcn: str, lines: list, *, payer="TESTCARE HEALTH", reason=("CO", "16"), paid_on="2026-07-10") -> str:
    """A whole claim its payer denied (claim status 4): `lines` are (code, charge in dollars, date of service), each denied
    for `reason`. Returns its claim key. A whole-claim denial is no line-level case of the rates (claim status 1 or 19)."""
    keys = remit(c, paid_on, pcn, [(code, chg, 0, [(reason[0], reason[1], chg)], svc) for code, chg, svc in lines], payer=payer,
                 status="4", cfi="CI")
    return keys[0].rsplit("-L", 1)[0]


def claim_item(ck: str, codes: list, *, payer=TESTCARE, carc="16", cents=18000, svc="2026-07-01", **kw) -> dict:
    """The run's item for that claim (CLAIM_DENIED_UNPAID): no line and no code of its own, its unpaid codes and dates in
    its evidence, as detection writes them."""
    return dict({"category": "denial", "signal": "CLAIM_DENIED_UNPAID", "carc": carc, "payer_group": payer, "procedure_code": None,
                 "line_key": None, "claim_key": ck, "service_date": svc, "shortfall_cents": cents, "expected_cents": cents,
                 "paid_cents": 0, "evidence": json.dumps({"codes": sorted(codes), "unpaid": [[code, svc] for code in sorted(codes)]})}, **kw)


def stored(c, fid: str) -> tuple:
    """(expected value, rate, basis) the run wrote on an item (a plain tuple: the store's rows are sqlite3.Row)."""
    return tuple(c.execute("SELECT expected_value_cents, recovery_rate, recovery_basis FROM findings WHERE finding_id = ?",
                           (fid,)).fetchone())


def reason_50_world(c) -> None:
    """Another payer's denials for CO-50, from the remittances: Quillfield denied 17000 on 12 claims and paid 6 later."""
    for i in range(12):
        pcn = f"ZZ00Q{700 + i:04d}C001"
        remit(c, "2026-01-12", pcn, [("17000", 200, 0, [("CO", "50", 200)])], payer="QUILLFIELD TEST PLAN")
        if i < 6:
            remit(c, "2026-02-12", pcn, [("17000", 200, 120, [("CO", "45", 80)])], payer="QUILLFIELD TEST PLAN")


def test_a_whole_claim_denial_is_ranked_by_the_payers_own_record_for_its_code(kind):
    """Testcare denied a whole claim (claim status 4) for CO-16: its one unpaid code, 99213. It has no denial for reason 16
    on file, and no payer has, but it has denied 99213 twelve times (4 paid later): its own record for the code decides,
    never all denials, and the words say whose count it is. The item carries no code of its own (a whole claim's codes are
    in its evidence), so the run reads them there."""
    c = kind.conn
    rates_world(c)
    b15_world(c)
    ck = whole_claim(c, "ZZ00T0700C001", [("99213", 150, "2026-07-01")])
    add_item(c, "F-claim", **claim_item(ck, ["99213"], cents=9000))
    kind.reopen()
    c = kind.conn
    r = sc.recovery_rates(c)
    own = r["levels"]["gc"][f"{TESTCARE}|99213"]
    assert (own["n"], own["paid_n"]) == (12, 4)
    assert f"{TESTCARE}|16" not in r["levels"]["gr"] and "16" not in r["levels"]["r"]        # a whole-claim denial is no case
    words = (f"payer group x code: {TESTCARE} later paid 4 of 12 of its denials of 99213 (33% of their dollars); payer group x "
             "code x reason and payer group x reason had fewer than 10 cases")
    assert sc.expected_value(claim_item(ck, ["99213"], cents=9000), r) == (round(9000 * own["rate"]), own["rate"], words)
    sc.apply_expected_values(c, r)
    assert stored(c, "F-claim") == (round(9000 * own["rate"]), own["rate"], words)


def test_a_whole_claim_denial_of_codes_its_payer_almost_never_pays_is_worth_the_payers_own_count(kind):
    """Zephyr denied a whole claim for CO-208: 99203 (charged $300) and G2211 ($50). The run judged both codes, from its
    remittances: it paid 1 of 48 of its answers to 99203 and 0 of 77 to G2211 (the drawer's "Why Zephyr does not pay"
    blocks). Each code's share of the item's dollars (split by the claim's charges) times its own count: the rate agrees
    with the facts, the words name each count, and the item ranks below a smaller item of a pattern that pays."""
    c = kind.conn
    rates_world(c)
    b15_world(c)
    ck = whole_claim(c, "ZZ00Z0710C001", [("99203", 300, "2026-07-01"), ("G2211", 50, "2026-07-01")], payer="ZEPHYR TEST HEALTH",
                     reason=("CO", "208"))
    pairs = {rp.pattern_key(ZEPHYR, "99203", "2026-07-01"): {"code": "99203", "answered": 48, "paid": 1, "groups": [ZEPHYR],
                                                            "widened": False, "from": "2025-01-01", "to": None},
             rp.pattern_key(ZEPHYR, "G2211", "2026-07-01"): {"code": "G2211", "answered": 77, "paid": 0, "groups": [ZEPHYR],
                                                            "widened": False, "from": "2025-01-01", "to": None}}
    rp.save(c, pairs, at="2026-08-02T00:00:00+00:00", run_id="r1")
    item = claim_item(ck, ["99203", "G2211"], payer=ZEPHYR, carc="208", cents=35000)
    add_item(c, "F-zephyr", **item)
    add_item(c, "F-testcare", signal="DENIED_OTHER", carc="B15", payer_group=TESTCARE, procedure_code="17000", shortfall_cents=6000,
             expected_cents=6000, line_key="ZZ-LINE-1")
    kind.reopen()
    c = kind.conn
    r = sc.recovery_rates(c)
    sc.apply_expected_values(c, r)
    want = round((300 * round(1 / 48, 4) + 50 * 0.0) / 350, 4)
    assert stored(c, "F-zephyr") == (round(35000 * want), want, (
        f"each unpaid code of the claim: {ZEPHYR}'s own record unless said, its dollars split by charge; 99203 $300 at 2% (paid 1 "
        "of 48 of its answers); G2211 $50 at 0% (paid 0 of 77 of its answers)"))
    assert worklist_order(c) == ["F-testcare", "F-zephyr"]
    # the drawer's blocks show the same counts
    blocks = rp.why(c, dict(item, finding_id="F-zephyr"))
    assert [(b["code"], b["evidence"]["answered"], b["evidence"]["paid"]) for b in blocks] == [("99203", 48, 1), ("G2211", 77, 0)]
    # with no charge of the claim on hand, the dollars are split evenly between the codes, and the words say so
    cents, rate, basis = sc.expected_value(item, r)
    even = round((round(1 / 48, 4) + 0.0) / 2, 4)
    assert (cents, rate) == (round(35000 * even), even)
    assert basis.startswith(f"each unpaid code of the claim: {ZEPHYR}'s own record unless said, its dollars split evenly (no charges "
                            "on file); 99203 $175 at 2% (paid 1 of 48 of its answers)"), basis


def test_each_code_of_a_whole_claim_takes_the_most_specific_record_of_the_payers_own(kind):
    """Testcare denied a whole claim for CO-197: 99213 ($150), 11102 ($120) and 17110 ($100). It has denied 99213 for
    reason 197 twelve times: that decides for 99213. It has denied 11102 only three times and 17110 never: its reason 197
    on every code (15 denials) decides for both, told once for the two. Each code's share of the dollars at its own rate."""
    c = kind.conn
    rates_world(c)
    ck = whole_claim(c, "ZZ00T0720C001", [("99213", 150, "2026-07-01"), ("11102", 120, "2026-07-01"), ("17110", 100, "2026-07-01")],
                     reason=("CO", "197"))
    add_item(c, "F-claim", **claim_item(ck, ["99213", "11102", "17110"], carc="197", cents=18500))
    kind.reopen()
    c = kind.conn
    r = sc.recovery_rates(c)
    gcr, gr = r["levels"]["gcr"][f"{TESTCARE}|99213|197"], r["levels"]["gr"][f"{TESTCARE}|197"]
    assert (gcr["n"], gr["n"]) == (12, 15)
    sc.apply_expected_values(c, r)
    want = round((150 * gcr["rate"] + 220 * gr["rate"]) / 370, 4)
    assert stored(c, "F-claim") == (round(18500 * want), want, (
        f"each unpaid code of the claim: {TESTCARE}'s own record unless said, its dollars split by charge; 99213 $75 at "
        f"{gcr['rate']:.0%} (later paid 4 of 12 of its denials of it for reason 197); 11102 and 17110 $110 at {gr['rate']:.0%} "
        "(later paid 4 of 15 of its denials for reason 197)"))


def test_a_whole_claims_line_with_no_date_of_its_own_still_finds_its_charge(kind):
    """A line of the claim carries no date of service (the item's date stands for it among its codes): its share still
    follows its charge on the claim, never an even split."""
    c = kind.conn
    rates_world(c)
    ck = whole_claim(c, "ZZ00T0725C001", [("99213", 150, "2026-07-01"), ("11102", 120, None)], reason=("CO", "197"))
    item = claim_item(ck, ["99213", "11102"], carc="197", cents=18000)
    item["evidence"] = json.dumps({"codes": ["11102", "99213"], "unpaid": [["11102", None], ["99213", "2026-07-01"]]})
    add_item(c, "F-claim", **item)
    kind.reopen()
    c = kind.conn
    r = sc.recovery_rates(c)
    sc.apply_expected_values(c, r)
    basis = stored(c, "F-claim")[2]
    assert "its dollars split by charge; 99213 $100 at " in basis and "; 11102 $80 at " in basis, basis


def test_a_whole_claim_whose_evidence_cannot_be_read_and_a_line_charged_less_than_nothing(kind):
    """A whole claim whose evidence cannot be read names no code: it is ranked by the payer's reason as before, never left
    unranked. A line of the claim charged less than nothing (a correction) brought no dollars: its code takes no share."""
    c = kind.conn
    rates_world(c)
    ck = whole_claim(c, "ZZ00T0770C001", [("99213", 150, "2026-07-01"), ("11102", -20, "2026-07-01")], reason=("CO", "197"))
    add_item(c, "F-unread", **claim_item(ck, [], carc="197", cents=9000, evidence="{not json"))
    add_item(c, "F-negative", **claim_item(ck, ["99213", "11102"], carc="197", cents=9000))
    kind.reopen()
    c = kind.conn
    r = sc.recovery_rates(c)
    sc.apply_expected_values(c, r)
    gr, gcr = r["levels"]["gr"][f"{TESTCARE}|197"], r["levels"]["gcr"][f"{TESTCARE}|99213|197"]
    assert stored(c, "F-unread") == (round(9000 * gr["rate"]), gr["rate"], (
        f"payer group x reason: {TESTCARE} later paid 4 of 15 of its denials for reason 197 ({gr['rate']:.0%} of their dollars)"))
    assert stored(c, "F-negative") == (round(9000 * gcr["rate"]), gcr["rate"], (
        f"each unpaid code of the claim: {TESTCARE}'s own record unless said, its dollars split by charge; 99213 $90 at "
        f"{gcr['rate']:.0%} (later paid 4 of 12 of its denials of it for reason 197); 11102 $0 at {gr['rate']:.0%} (later paid 4 of "
        "15 of its denials for reason 197)"))


def test_the_words_of_a_whole_claim_with_many_codes_keep_the_largest_shares_and_say_how_many_are_left_out(kind):
    """Six codes, each with its own count: the words keep to the length an item holds, the largest shares first, and say
    how many codes they leave out; the rate still weighs every code."""
    c = kind.conn
    rates_world(c)
    codes = [("99203", 300), ("99213", 250), ("11102", 200), ("11103", 150), ("17110", 100), ("17003", 50)]
    ck = whole_claim(c, "ZZ00Z0750C001", [(code, chg, "2026-07-01") for code, chg in codes], payer="ZEPHYR TEST HEALTH",
                     reason=("CO", "208"))
    rp.save(c, {rp.pattern_key(ZEPHYR, code, "2026-07-01"): {"code": code, "answered": 40 + i, "paid": i % 2, "groups": [ZEPHYR],
                                                            "widened": False, "from": "2025-01-01", "to": None}
                for i, (code, _chg) in enumerate(codes)}, at="2026-08-02T00:00:00+00:00", run_id="r1")
    add_item(c, "F-many", **claim_item(ck, [code for code, _chg in codes], payer=ZEPHYR, carc="208", cents=105000))
    kind.reopen()
    c = kind.conn
    sc.apply_expected_values(c, sc.recovery_rates(c))
    cents, rate, basis = stored(c, "F-many")
    want = round(sum(chg * round((i % 2) / (40 + i), 4) for i, (_code, chg) in enumerate(codes)) / 1050, 4)
    assert (cents, rate) == (round(105000 * want), want)
    assert len(basis) <= sc.RATE_BASIS_CHARS and basis.startswith(
        f"each unpaid code of the claim: {ZEPHYR}'s own record unless said, its dollars split by charge; 99203 $300 at 0% (paid 0 of 40 "
        "of its answers); 99213 $250 at 2% (paid 1 of 41 of its answers)"), basis
    shown = [code for code, _chg in codes if f"; {code} $" in basis]
    assert shown == [code for code, _chg in codes][:len(shown)] and basis.endswith(f"; and {len(codes) - len(shown)} more codes"), basis


def test_every_payers_record_ranks_a_code_of_a_whole_claim_only_where_the_payers_own_is_thin(kind):
    """Testcare denied whole claims for CO-50, a reason only another payer's denials hold (Quillfield: 6 of 12 paid later).
    On a claim of 99213 (Testcare's own record: 12 denials) and 11102 (3: too few), 99213 takes Testcare's record and 11102
    every payer's reason 50, the words saying it has too few of its own. On a claim of 11102 and 17110 (0), both thin,
    every payer's rate for reason 50 decides, the words naming Testcare's count of each code."""
    c = kind.conn
    rates_world(c)
    reason_50_world(c)
    mixed = whole_claim(c, "ZZ00T0730C001", [("99213", 150, "2026-07-01"), ("11102", 120, "2026-07-01")], reason=("CO", "50"))
    thin = whole_claim(c, "ZZ00T0731C001", [("11102", 120, "2026-07-01"), ("17110", 100, "2026-07-01")], reason=("CO", "50"))
    add_item(c, "F-mixed", **claim_item(mixed, ["99213", "11102"], carc="50", cents=18000))
    add_item(c, "F-thin", **claim_item(thin, ["11102", "17110"], carc="50", cents=11000))
    kind.reopen()
    c = kind.conn
    r = sc.recovery_rates(c)
    own, every = r["levels"]["gc"][f"{TESTCARE}|99213"], r["levels"]["r"]["50"]
    assert (every["n"], every["paid_n"]) == (12, 6) and f"{TESTCARE}|50" not in r["levels"]["gr"]
    sc.apply_expected_values(c, r)
    want = round((150 * own["rate"] + 120 * every["rate"]) / 270, 4)
    assert stored(c, "F-mixed") == (round(18000 * want), want, (
        f"each unpaid code of the claim: {TESTCARE}'s own record unless said, its dollars split by charge; 99213 $100 at "
        f"{own['rate']:.0%} (later paid 4 of 12 of its denials of it); 11102 $80 at {every['rate']:.0%} (too few of its own: every "
        "payer later paid 6 of 12 of their denials for reason 50)"))
    assert stored(c, "F-thin") == (round(11000 * every["rate"]), every["rate"], (
        f"reason: all payers later paid 6 of 12 of their denials for reason 50 ({every['rate']:.0%} of their dollars); {TESTCARE} "
        "has 3 denials of 11102 and 0 of 17110 on file, fewer than 10 each"))


def test_a_whole_claim_denial_with_no_reason_keeps_its_full_dollars_but_for_codes_its_payer_almost_never_pays(kind):
    """A whole claim denied with no reason on the remittance keeps its full dollars, as before (whether the payer or the
    patient owes it needs a look of its own), except the share of a code the run judged its payer almost never pays: that
    share is worth the payer's own count, as the item's "Why Zephyr does not pay 99203" block says."""
    c = kind.conn
    rates_world(c)
    one = whole_claim(c, "ZZ00Z0740C001", [("99203", 300, "2026-07-01"), ("17000", 100, "2026-07-01")], payer="ZEPHYR TEST HEALTH")
    other = whole_claim(c, "ZZ00Z0741C001", [("17000", 100, "2026-07-01")], payer="ZEPHYR TEST HEALTH")
    rp.save(c, {rp.pattern_key(ZEPHYR, "99203", "2026-07-01"): {"code": "99203", "answered": 48, "paid": 1, "groups": [ZEPHYR],
                                                               "widened": False, "from": "2025-01-01", "to": None}},
            at="2026-08-02T00:00:00+00:00", run_id="r1")
    add_item(c, "F-one", **claim_item(one, ["99203", "17000"], payer=ZEPHYR, carc=None, cents=40000))
    add_item(c, "F-other", **claim_item(other, ["17000"], payer=ZEPHYR, carc=None, cents=10000))
    kind.reopen()
    c = kind.conn
    sc.apply_expected_values(c, sc.recovery_rates(c))
    want = round((300 * round(1 / 48, 4) + 100 * 1.0) / 400, 4)
    assert stored(c, "F-one") == (round(40000 * want), want, (
        f"each unpaid code of the claim: {ZEPHYR}'s own record unless said, its dollars split by charge; 99203 $300 at 2% (paid 1 of "
        "48 of its answers); 17000 $100 at 100% (no reason on the remittance: its full dollars)"))
    assert stored(c, "F-other") == (10000, None, sc.NO_HISTORY_WORDS)


def test_a_code_the_claim_charged_nothing_takes_no_share_and_a_code_on_two_dates_is_told_once(kind):
    """Ñandú (a payer's name in another script, named as it is) denied a whole claim for CO-16: 99203 charged $300, a
    99024 visit charged nothing, and 11102 on two dates at $120 each. The $0 code brought no dollars: it takes no share
    of them, never an even split of the claim's. The code billed on two dates is told once, its two shares added. A claim
    of one code on two dates, the same count for both, reads as an item about that code."""
    nandu = "Ñandú Salud Plan"
    c = kind.conn
    rates_world(c)
    lines = [("99203", 300, "2026-07-01"), ("99024", 0, "2026-07-01"), ("11102", 120, "2026-07-01"), ("11102", 120, "2026-07-08")]
    ck = whole_claim(c, "ZZ00N0760C001", lines, payer="ÑANDÚ SALUD PLAN")
    twice = whole_claim(c, "ZZ00N0761C001", lines[2:], payer="ÑANDÚ SALUD PLAN")
    rp.save(c, {rp.pattern_key(nandu, "99203", "2026-07-01"): {"code": "99203", "answered": 48, "paid": 1, "groups": [nandu],
                                                              "widened": False, "from": "2025-01-01", "to": None},
                rp.pattern_key(nandu, "11102", "2026-07-01"): {"code": "11102", "answered": 40, "paid": 0, "groups": [nandu],
                                                              "widened": False, "from": "2025-01-01", "to": None}},
            at="2026-08-02T00:00:00+00:00", run_id="r1")

    def ev(pairs: list) -> str:
        return json.dumps({"codes": sorted({p[0] for p in pairs}), "unpaid": sorted([list(p) for p in pairs])})
    add_item(c, "F-zero", **claim_item(ck, [], payer=nandu, cents=54000, evidence=ev([(code, svc) for code, _chg, svc in lines])))
    add_item(c, "F-twice", **claim_item(twice, [], payer=nandu, cents=24000, evidence=ev([(code, svc) for code, _chg, svc in lines[2:]])))
    kind.reopen()
    c = kind.conn
    r = sc.recovery_rates(c)
    sc.apply_expected_values(c, r)
    want = round((300 * round(1 / 48, 4) + 0 * r["all"]["rate"] + 240 * 0.0) / 540, 4)
    assert stored(c, "F-zero") == (round(54000 * want), want, (
        f"each unpaid code of the claim: {nandu}'s own record unless said, its dollars split by charge; 99203 $300 at 2% (paid 1 of 48 "
        f"of its answers); 11102 $240 at 0% (paid 0 of 40 of its answers); 99024 $0 at {r['all']['rate']:.0%} (too few of its own: "
        f"{r['all']['paid_n']} of {r['all']['n']} of all denials later paid)"))
    assert stored(c, "F-twice") == (0, 0.0, f"payer group x code, all answers: {nandu} paid 0 of 40 of its answers to 11102 (0%; its "
                                            "remittances, services from 2025-01-01)")
    # a code the claim's lines on file do not hold leaves no charge to split by (never a share of nothing): an even split
    item = claim_item(ck, ["99203", "11102"], payer=nandu, cents=54000, claim_charges={("99203", "2026-07-01"): 30000})
    assert sc.expected_value(item, r)[2].endswith("its dollars split evenly (no charges on file); 11102 $270 at 0% (paid 0 of 40 of "
                                                  "its answers); 99203 $270 at 2% (paid 1 of 48 of its answers)")


# ================================================================================================= the whole cycle
def test_the_cycle_ranks_a_code_the_payer_almost_never_pays_by_the_payers_own_count(estore, eledger, tmp_path):
    """The run as the cycle runs it, through EMA's readers and the detection run: VA denied 77600 on 25 claims only EMA's
    books show (CO-B15) and paid one. Every payer's B15 denials were mostly paid later (Blue Cross's, from the remittances).
    VA's items are worth VA's own count (1 of 25), in the same words as their "why not paid" block, and rank below Blue
    Cross's smaller B15 denial."""
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import D, P, adj, charge, denial_world, items, pay, run
    from tests.test_ema_wiring import remit as eremit
    for n in range(12):
        pcn, who = F.claim_id(300 + n), {"last": f"BEE{n}", "member": f"B{n:011d}"}
        eremit(estore, trace=f"8890{n:05d}", paid_on="2025-10-20",
               claims=[dict(who, pcn=pcn, lines=[("2025-10-01", "17000", 200, 0, [("CO", "B15", 200)])])])
        if n < 10:
            eremit(estore, trace=f"8891{n:05d}", paid_on="2025-11-20",
                   claims=[dict(who, pcn=pcn, lines=[("2025-10-01", "17000", 200, 120, [("CO", "45", 80)], {"allowed_cents": 12000})])])
    eremit(estore, trace="88920001", paid_on="2026-04-10",
           claims=[{"pcn": F.claim_id(330), "last": "BEEX", "member": "B99999999999",
                    "lines": [("2026-04-01", "17000", 60, 0, [("CO", "B15", 60)])]}])
    va, rows = P["va"], []
    for n in range(25):
        kw = dict(patient=f"Testvet, Number{n}", payer=va, primary=va, svc=D(2025, 12, 1) + dt.timedelta(days=n))
        link = F.link_no(700 + n)
        rows += [charge(link, cpt="77600", amount=300, **kw),
                 adj(link, "CO-B15", 300, cpt="77600", posted=D(2026, 1, 5) + dt.timedelta(days=n), **kw)]
        if n == 0:
            rows.append(pay(link, "VA00000001", 300, cpt="77600", posted=D(2026, 3, 15), **kw))
    denial_world(estore, eledger, tmp_path, rows)
    run(estore)
    mine = items(estore, "signal='EMA_DENIED' AND payer_group='VA Community Care' AND COALESCE(stale,0)=0")
    assert len(mine) == 24
    for f in mine:
        assert f["recovery_rate"] == pytest.approx(1 / 25), (f["recovery_rate"], f["recovery_basis"])
        assert f["recovery_basis"] == ("payer group x code, all answers: VA Community Care paid 1 of 25 of its answers to 77600 "
                                       "(4%; EMA's books, services from 2025-01-01)")
        assert f["expected_value_cents"] == round(f["shortfall_cents"] / 25)
    # the drawer's block says the same count
    block = rp.why(estore.conn, mine[0])[0]
    assert any("insurance paid 1 of the 25 it shows answered" in w for w in block["evidence_text"])
    # the history counts VA's answers from EMA's books (no remittance of VA's is on file)
    r = sc.recovery_rates(estore.conn, save=False)
    assert r["levels"]["gc"]["VA Community Care|77600"]["n"] == 25 and r["sources"]["ema"] == 25
    bc = items(estore, "payer_group='Anthem / BCBS' AND procedure_code='17000' AND service_date='2026-04-01' AND COALESCE(stale,0)=0")
    assert len(bc) == 1 and bc[0]["recovery_basis"].startswith("payer group x code x reason: Anthem / BCBS later paid 10 of 12")
    order = worklist_order(estore.conn)
    assert all(order.index(bc[0]["finding_id"]) < order.index(f["finding_id"]) for f in mine)


def test_the_cycle_ranks_a_whole_claim_denial_by_the_payers_own_count_for_each_code(estore):
    """The run as the cycle runs it: Zephyr denied 22 whole claims (claim status 4, CO-16), each a 99203 charged $200 and
    an 11102 charged $150, and paid one other 99203. The run judges both codes from Zephyr's remittances (99203: paid 1 of
    its 23 answers; 11102: 0 of 22), and each item is worth each code's share of its dollars (split by the claim's charges
    on file) at that count, the words naming both counts, the same as the items' "Why Zephyr does not pay" blocks. Blue
    Cross's smaller B15 denial, a pattern it pays, ranks above every one of them."""
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import items, run
    from tests.test_ema_wiring import remit as eremit
    for n in range(12):
        pcn, who = F.claim_id(300 + n), {"last": f"BEE{n}", "member": f"B{n:011d}"}
        eremit(estore, trace=f"8890{n:05d}", paid_on="2025-10-20",
               claims=[dict(who, pcn=pcn, lines=[("2025-10-01", "17000", 200, 0, [("CO", "B15", 200)])])])
        if n < 10:
            eremit(estore, trace=f"8891{n:05d}", paid_on="2025-11-20",
                   claims=[dict(who, pcn=pcn, lines=[("2025-10-01", "17000", 200, 120, [("CO", "45", 80)], {"allowed_cents": 12000})])])
    eremit(estore, trace="88920001", paid_on="2026-04-10",
           claims=[{"pcn": F.claim_id(330), "last": "BEEX", "member": "B99999999999",
                    "lines": [("2026-04-01", "17000", 60, 0, [("CO", "B15", 60)])]}])
    for n in range(22):
        eremit(estore, trace=f"7790{n:05d}", paid_on="2026-04-20", payer="ZEPHYR TEST HEALTH",
               claims=[{"pcn": F.claim_id(400 + n), "last": f"ZED{chr(65 + n)}", "first": "MIKE", "member": f"Z{n:011d}", "status": "4",
                        "lines": [("2026-04-02", "99203", 200, 0, [("CO", "16", 200)]), ("2026-04-02", "11102", 150, 0, [("CO", "16", 150)])]}])
    eremit(estore, trace="77910001", paid_on="2026-04-20", payer="ZEPHYR TEST HEALTH",
           claims=[{"pcn": F.claim_id(430), "last": "ZEDPAID", "first": "MIKE", "member": "Z99999999999",
                    "lines": [("2026-04-02", "99203", 200, 110, [("CO", "45", 90)], {"allowed_cents": 11000})]}])
    run(estore)
    mine = items(estore, "signal='CLAIM_DENIED_UNPAID' AND payer_group=? AND COALESCE(stale,0)=0", ZEPHYR)
    assert len(mine) == 22
    rate = round((200 * round(1 / 23, 4) + 150 * 0.0) / 350, 4)
    for f in mine:
        d = f["shortfall_cents"]
        assert d > 0 and (f["recovery_rate"], f["expected_value_cents"]) == (rate, round(d * rate)), (f["recovery_rate"], f["recovery_basis"])
        assert f["recovery_basis"] == (f"each unpaid code of the claim: {ZEPHYR}'s own record unless said, its dollars split by charge; "
                                       f"99203 {sc.usd0(round(d * 200 / 350))} at 4% (paid 1 of 23 of its answers); 11102 "
                                       f"{sc.usd0(round(d * 150 / 350))} at 0% (paid 0 of 22 of its answers)")
    # the drawer's blocks say the same counts
    assert [(b["code"], b["evidence"]["answered"], b["evidence"]["paid"]) for b in rp.why(estore.conn, mine[0])] == [
        ("11102", 22, 0), ("99203", 23, 1)]
    bc = items(estore, "payer_group='Anthem / BCBS' AND procedure_code='17000' AND service_date='2026-04-01' AND COALESCE(stale,0)=0")
    assert len(bc) == 1 and bc[0]["recovery_basis"].startswith("payer group x code x reason: Anthem / BCBS later paid 10 of 12")
    order = worklist_order(estore.conn)
    assert all(order.index(bc[0]["finding_id"]) < order.index(f["finding_id"]) for f in mine)
