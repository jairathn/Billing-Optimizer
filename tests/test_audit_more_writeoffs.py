"""
The weekly self-audit's rule for EMA's automatic write-offs (auto_written_off_appealable) and the denials beside it, read
as detection and the owner's decisions read the same lines (plans/progress/money-gaps.md, the write-off kind's AW6a,
AW6c, AW9b, AW8 (ii), AW9a, AW2 and AW10 and the denial kind's DN8): an accepted payer-policy pattern holds its lines,
for every reason the evidence of the decided pattern named; a write-off pattern that names a modifier holds the lines
billed with it; the payer who denied dates and sizes the line; a Medicaid second payer owes nothing beyond its rate, the
share it covers is never the member's, and its denial with no Medicaid rate on file is counted apart, never dropped; the
item under the bill of the 835 EMA posted on a line holds it when the A/R names another claim id, a person's decision on
that item too when made on or after that 835's answer (the holdings review's day of a denial, at the merge), and that
835's own line under its bill is the same service's money, counted once with the write-off (a gap when either reading
is one: the merge's review); the window runs from that 835's payment date; and a claim EMA voided with its charge kept
is counted apart, never a gap.

Invented data only: made-up claim ids (ZZ00T....C...), EMA claim numbers, checks, payers and patients (tests/test_selfcheck.py's
builders, and tests/test_ema_wiring.py's for the worlds that run EMA's real readers, the ledger and the Detector). Every
rule test runs on the server's file store, the compact store of the serverless host and that store's image opened again;
every world on the file store and the compact store.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import ema_checks as ec  # noqa: E402
from remitwatch import ema_reports as er  # noqa: E402
from remitwatch import rarely_paid as rp  # noqa: E402
from remitwatch import selfcheck as sc  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.test_audit_money_rules import audit, denial, gaps, kind, named, usual  # noqa: E402,F401  (kind: a fixture)
from tests.test_audit_more_denials import send as send_837  # noqa: E402
from tests.test_ema_wiring import adj, charge, items, ledger, load, pay, run  # noqa: E402,F401  (ledger: a fixture)
from tests.test_ema_wiring import remit as remit_835  # noqa: E402
from tests.test_selfcheck import add_item, ema_line, remit, set_item  # noqa: E402

D = dt.date


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    """The environments of tests/test_audit_money_rules.py and tests/test_ema_wiring.py together: no live feed, no host's
    settings, EMA's errors raised."""
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    monkeypatch.setenv("REMITWATCH_EMA_STRICT", "1")
    for k in ("VERCEL", "VERCEL_ENV", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_PAYER_ALIASES", "REMITWATCH_EMA_LEDGER",
              "REMITWATCH_EMA_CLAIM_URL", "REMITWATCH_EMA_REPORT_KEEP", "REMITWATCH_EMA_CLOSES", "REMITWATCH_TODAY",
              "REMITWATCH_MEMORY_BUDGET_MB", "REMITWATCH_MAX_SECONDS", "REMITWATCH_CYCLE_BUDGET_SECONDS", "REMITWATCH_STALE_DAYS",
              "REMITWATCH_AUDIT_WASTED_ITEMS", "REMITWATCH_STATE_DIR", "DROPBOX_APP_KEY", "DROPBOX_APP_SECRET",
              "DROPBOX_REFRESH_TOKEN", "SMTP_HOST", "REPORT_TO", "ALERT_WEBHOOK_URL", "TRIZETTO_SFTP_USER", "SRFAX_ACCESS_ID",
              "CRON_SECRET"):
        monkeypatch.delenv(k, raising=False)
    sc._GROUPS.clear()
    ec._LAST_POST.clear()


@pytest.fixture(params=["file", "compact"])
def kstore(request, tmp_path):
    """A world's store: the server's file store, or the serverless host's compact in-memory store (tests/test_runlog.py's
    compact_store), each salted as tests/test_ema_wiring.py salts its store."""
    from tests.test_ema_wiring import SALT_HEX, _new_store
    if request.param == "file":
        s = _new_store(str(tmp_path / "kstore.sqlite"))
    else:
        from tests.test_runlog import compact_store
        s = compact_store()
        er.ensure_schema(s.conn)
        s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (SALT_HEX,))
        s.conn.commit()
    yield s
    s.close()

CAT = "auto_written_off_appealable"
TODAY = "2026-05-03"
POSTED = "2026-03-28"                       # the payer's first answer, posted in EMA (and written off by its posting rule)
BC = dict(payer="BLUE CROSS TEST", payer_id="BC001")     # an invented Blue Cross plan: the 'Anthem / BCBS' group
OWNER_AT = "2026-04-01T15:00:00+00:00"


# ------------------------------------------------------------------------------------------------------------ the world
def written_off(c, link: int, *, svc: str = "2026-03-02", code: str = "77600", group: str = "Anthem / BCBS", kind: str = "commercial",
                payer: str = "BLUE CROSS TEST", reasons=(("CO", "96", "other"),), charges: int = 40000, written: int = 40000,
                posted: str = POSTED, bill: str | None = None, status_class: str = "denied", **kw) -> None:
    """EMA claim `link`'s line for `code`: the payer's first answer posted `posted` and EMA's posting rule wrote off `written`
    under the reasons given ((group, code, EMA's class), or with the payer that posted it, its cents and its day after
    them)."""
    ema_line(c, link, svc=svc, cpt=code, bill=bill if bill is not None else f"ZZ00T{link:04d}", payer_group=group, payer_kind=kind,
             primary_payer=payer, charges=charges, ins_charges=charges, nonroutine=written, noncontractual=written,
             balance=0, denial_first_posted=posted, first_charge_posted=svc, status_class=status_class, **kw)
    for r in reasons:
        grp, carc, cls = r[:3]
        by, cents, day = (tuple(r[3:]) + (payer, written, posted)[len(r) - 3:])[:3]
        c.execute("""INSERT INTO ema_line_reasons (link, svc, cpt, grp, code, reason_class, payer, contractual, noncontractual, rows,
                     first_posted, last_posted) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, 1, ?, ?)""",
                  (link, svc, code, grp, carc, cls, by, cents, day, day))
    c.commit()


def decide(c, key: str, decision: str = "accept", at: str = OWNER_AT) -> None:
    """The owner's decision on a pattern (the Write-off policy page: meta ema:writeoff_policy), made at `at`."""
    pol = sc.meta_get(c, ec.POLICY_KEY, {}) or {}
    pol[key] = {"decision": decision, "by": "Owner Test", "at": at}
    c.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (ec.POLICY_KEY, json.dumps(pol)))
    c.commit()


def evidence(c, pairs: dict[str, tuple]) -> None:
    """The run's evidence for payer-policy patterns (meta rarely_paid:why, what the owner's policy page shows): for each key,
    the reasons on the 835's unpaid lines and on EMA's, as (code, lines) pairs."""
    out = {}
    for key, (on_835, on_ema) in pairs.items():
        out[key] = {"answered": 6, "paid": 0, "unpaid": 6, "reasons": [list(r) for r in on_835]}
        if on_ema:
            out[key]["ema"] = {"answered": 3, "paid": 0, "reasons": [list(r) for r in on_ema]}
    rp.save(c, out, at=OWNER_AT, run_id="r-test")
    c.commit()


def lines_of(kind, today: str = TODAY, categories=(CAT, "denial_in_window", "second_payer_denied")) -> dict[str, list[tuple]]:
    """The audit's lines of these kinds on each list: (key, category, cents). A second payer's denial is a category of its
    own (second_payer_denied: the next payer's money)."""
    kind.reopen()
    audit(kind.conn, today)
    return {lst: sorted((x["key"], x["category"], x["cents"]) for x in gaps(kind.conn, lst=lst) if x["category"] in categories)
            for lst in ("gap", "listed", "held")}


PERIOD = rp.pattern_key("Anthem / BCBS", "77600", "2026-03-02")      # 'Anthem / BCBS|77600|from 2026-01-01|payer_policy'
WHOLE = rp.whole_key(PERIOD)                                          # 'Anthem / BCBS|77600||payer_policy'


# ============================================================================== AW6a and DN8: an accepted payer-policy pattern
def test_an_accepted_payer_policy_holds_a_write_off_of_its_code_for_the_reasons_its_evidence_named(kind):
    """Blue Cross's 77600 (never payable from 2026 by the research: rarely_paid's period key). The owner accepted the
    pattern after its evidence named CO-96 on the remittances' unpaid lines and CO-204 on EMA's: detection deletes such an
    item (fold_payer_policy), so a write-off of a 2026 service for those reasons is held by the owner's decision. A service
    of the year before (Dec 31: outside the period), another payer group's 77600, a reason the evidence never named, and a
    line with a named reason beside one it never named still count."""
    assert PERIOD == "Anthem / BCBS|77600|from 2026-01-01|payer_policy" and WHOLE == "Anthem / BCBS|77600||payer_policy"
    c = kind.conn
    usual(c, code="77600", paid=150, charge=400, **BC)
    usual(c, code="77600", payer="CIGNA", payer_id="CG001", paid=150, charge=400, start=410)
    written_off(c, 601)                                                          # held
    written_off(c, 602, svc="2025-12-31")                                        # the year before the period: counts
    written_off(c, 603, group="Cigna", payer="CIGNA")                            # another group's 77600: counts
    written_off(c, 604, reasons=(("CO", "16", "info"),))                         # a reason never named: counts
    written_off(c, 605, reasons=(("CO", "96", "other"), ("CO", "16", "info")))   # one reason never named: counts
    written_off(c, 606, reasons=(("CO", "204", "other"),))                       # named on EMA's lines: held
    written_off(c, 607, svc="2026-01-01")                                        # the period's first day: held
    keys = {n: f"ZZ00T{n:04d}|{'2025-12-31' if n == 602 else '2026-01-01' if n == 607 else '2026-03-02'}|77600" for n in range(601, 608)}
    before = lines_of(kind)
    assert before["gap"] == sorted((keys[n], CAT, 15000) for n in range(601, 608)) and not before["held"]
    decide(kind.conn, PERIOD)
    evidence(kind.conn, {PERIOD: ((("CO-96", 6),), (("CO-204", 2),))})
    after = lines_of(kind)
    assert after["held"] == sorted((keys[n], CAT, 15000) for n in (601, 606, 607))
    assert after["gap"] == sorted((keys[n], CAT, 15000) for n in (602, 603, 604, 605))


def test_an_accepted_payer_policy_holds_the_remittances_denial_of_its_code_never_another_reason_or_date(kind):
    """The same pattern on lines only the 835s hold (no EMA line): Blue Cross denied 77600 CO-96 (held once the owner
    accepted it), CO-16 (a reason the evidence never named: counts) and CO-96 on a service of Dec 31, 2025 (counts)."""
    c = kind.conn
    usual(c, code="77600", paid=150, charge=400, **BC)
    denial(c, 611, svc="2026-03-02", paid_on=POSTED, charge=400, code="77600", carc="96", **BC)
    denial(c, 612, svc="2026-03-02", paid_on=POSTED, charge=400, code="77600", carc="16", **BC)
    denial(c, 613, svc="2025-12-31", paid_on=POSTED, charge=400, code="77600", carc="96", **BC)
    want = [("ZZ00T0611|2026-03-02|77600", "denial_in_window", 15000), ("ZZ00T0612|2026-03-02|77600", "denial_in_window", 15000),
            ("ZZ00T0613|2025-12-31|77600", "denial_in_window", 15000)]
    assert lines_of(kind)["gap"] == want
    decide(kind.conn, PERIOD)
    evidence(kind.conn, {PERIOD: ((("CO-96", 6),), ())})
    after = lines_of(kind)
    assert after["held"] == want[:1] and after["gap"] == want[1:]


def test_a_second_payers_denial_under_its_accepted_payer_policy_is_held(kind):
    """Testcare (first) paid a 77600 and put $150 on the patient's deductible; Blue Cross, the second payer, denied that
    share CO-96. The owner accepted Blue Cross's 77600 pattern for that reason: the second payer's denial is held too."""
    c = kind.conn
    usual(c, code="77600", paid=150, charge=400, **BC)
    remit(c, "2026-03-20", "ZZ00T0614C001", [("77600", 400, 100, [("CO", "45", 150), ("PR", "1", 150)], "2026-03-02")])
    remit(c, POSTED, "ZZ00T0614C001", [("77600", 400, 0, [("CO", "96", 150)], "2026-03-02")], status="2", **BC)
    want = [("ZZ00T0614|2026-03-02|77600", "second_payer_denied", 15000)]
    assert lines_of(kind, categories=("second_payer_denied",))["gap"] == want
    decide(kind.conn, PERIOD)
    evidence(kind.conn, {PERIOD: ((("CO-96", 6),), ())})
    after = lines_of(kind, categories=("second_payer_denied",))
    assert after["held"] == want and not after["gap"]


def test_the_newer_of_the_owners_two_decisions_for_the_pair_decides(kind):
    """A decision made for the pair at every date (the key with no period, before the owner's decision 4) covers each
    period, and the newer of the two decisions wins (rarely_paid.decision_for): the whole pair accepted holds the 2025 and
    the 2026 write-off; a later 'pursue' of the 2026 period counts the 2026 one again; a later accept of the period after a
    pursue of the pair holds it again. With no evidence on file (no run named its reasons), nothing is held."""
    c = kind.conn
    usual(c, code="77600", paid=150, charge=400, **BC)
    written_off(c, 621)
    written_off(c, 622, svc="2025-06-02")
    k26, k25 = "ZZ00T0621|2026-03-02|77600", "ZZ00T0622|2025-06-02|77600"
    decide(c, WHOLE, at="2026-04-01T15:00:00+00:00")
    assert lines_of(kind)["gap"] == [(k26, CAT, 15000), (k25, CAT, 15000)]              # no evidence: nothing named
    evidence(kind.conn, {PERIOD: ((("CO-96", 6),), ()), WHOLE: ((("CO-96", 9),), ())})
    assert lines_of(kind)["held"] == [(k26, CAT, 15000), (k25, CAT, 15000)]
    decide(kind.conn, PERIOD, "pursue", at="2026-04-02T15:00:00+00:00")
    got = lines_of(kind)
    assert got["held"] == [(k25, CAT, 15000)] and got["gap"] == [(k26, CAT, 15000)]
    decide(kind.conn, WHOLE, "pursue", at="2026-04-03T15:00:00+00:00")
    decide(kind.conn, PERIOD, "accept", at="2026-04-04T15:00:00+00:00")
    got = lines_of(kind)
    assert got["held"] == [(k26, CAT, 15000)] and got["gap"] == [(k25, CAT, 15000)]


def test_a_remittance_denial_is_held_only_when_the_evidence_named_every_reason_of_its_line(kind):
    """Every reason of a line must be among those the pattern's evidence named, for the remittances' denials as for EMA's
    write-offs: Blue Cross denied 77600 on bill 615 with CO-96 and CO-16 on the line, as the second payer on bill 616
    (Testcare first, $150 on the deductible) with the same two reasons, and on bill 617 with both at the claim's level (the
    line has no reason of its own). With CO-96 alone named, all three count; once the evidence names CO-16 too, all three
    are held."""
    c = kind.conn
    usual(c, code="77600", paid=150, charge=400, **BC)
    remit(c, POSTED, "ZZ00T0615C001", [("77600", 400, 0, [("CO", "96", 300), ("CO", "16", 100)], "2026-03-02")], **BC)
    remit(c, "2026-03-20", "ZZ00T0616C001", [("77600", 400, 100, [("CO", "45", 150), ("PR", "1", 150)], "2026-03-02")])
    remit(c, POSTED, "ZZ00T0616C001", [("77600", 400, 0, [("CO", "96", 100), ("CO", "16", 50)], "2026-03-02")], status="2", **BC)
    lk = remit(c, POSTED, "ZZ00T0617C001", [("77600", 400, 0, [], "2026-03-02")], **BC)[0]
    tk, ck = c.execute("SELECT transaction_key, claim_key FROM lines WHERE line_key = ?", (lk,)).fetchone()
    for carc, dollars in (("96", 300), ("16", 100)):
        c.execute("""INSERT INTO adjustments (transaction_key, claim_key, line_key, level, group_code, reason_code, amount_cents)
                     VALUES (?, ?, NULL, 'claim', 'CO', ?, ?)""", (tk, ck, carc, dollars * 100))
    c.commit()
    want = [(f"ZZ00T{n:04d}|2026-03-02|77600", "second_payer_denied" if n == 616 else "denial_in_window", 15000)
            for n in (615, 616, 617)]
    decide(kind.conn, PERIOD)
    evidence(kind.conn, {PERIOD: ((("CO-96", 6),), ())})
    got = lines_of(kind, categories=("denial_in_window", "second_payer_denied"))
    assert got["gap"] == want and not got["held"]
    evidence(kind.conn, {PERIOD: ((("CO-96", 6), ("CO-16", 2)), ())})
    got = lines_of(kind, categories=("denial_in_window", "second_payer_denied"))
    assert got["held"] == want and not got["gap"]


def test_a_payer_policy_holds_by_the_evidence_of_the_pattern_whose_decision_applies(kind):
    """The evidence names reasons pattern by pattern: the 2026 period's named CO-96 only, the pair at every date's (an
    earlier run's) CO-16 too. Accepted on the 2026 period's row alone, whose evidence never named CO-16, the pattern holds the
    2026 write-off for CO-96 and counts the one for CO-16; once the newer decision is the pair's at every date (the row whose
    evidence named CO-16), both are held."""
    c = kind.conn
    usual(c, code="77600", paid=150, charge=400, **BC)
    written_off(c, 641, reasons=(("CO", "16", "info"),))
    written_off(c, 642)
    k16, k96 = "ZZ00T0641|2026-03-02|77600", "ZZ00T0642|2026-03-02|77600"
    evidence(kind.conn, {PERIOD: ((("CO-96", 6),), ()), WHOLE: ((("CO-96", 9), ("CO-16", 3)), ())})
    decide(kind.conn, PERIOD)
    got = lines_of(kind)
    assert got["held"] == [(k96, CAT, 15000)] and got["gap"] == [(k16, CAT, 15000)]
    decide(kind.conn, WHOLE, at="2026-04-02T15:00:00+00:00")
    got = lines_of(kind)
    assert got["held"] == [(k16, CAT, 15000), (k96, CAT, 15000)] and not got["gap"]


def test_a_payer_policy_reads_a_write_offs_reasons_as_the_denial_rule_reads_a_remittances(kind):
    """The hold reads only the payer's denial reasons of a write-off, as the denial rule reads a remittance's: never the
    money for a next payer (CO-209), the reporting code (CO-246), a routine reduction (CO-42) or an adjustment of EMA's own
    (no reason group: no evidence ever names one). Blue Cross's 77600 pattern is accepted with CO-96 named. EMA wrote off
    Blue Cross's denial with CO-96 and CO-209 on bill 851, and Blue Cross's 835 denied bill 852 with the same two reasons:
    both are held, as detection takes both off the lists (fold_payer_policy, C5). So are EMA's write-offs of CO-96 beside
    CO-246 (bill 853), CO-42 (bill 854) and EMA's 'Small Balance' (bill 855). CO-96 beside CO-16, a denial reason the
    evidence never named, still counts (bill 856)."""
    c = kind.conn
    usual(c, code="77600", paid=150, charge=400, **BC)
    for n, other in ((851, ("CO", "209", "other")), (853, ("CO", "246", "noncovered")), (854, ("CO", "42", "other")),
                     (855, ("", "Small Balance", "ema_kind")), (856, ("CO", "16", "information"))):
        written_off(c, n, reasons=(("CO", "96", "noncovered"), other))
    remit(c, POSTED, "ZZ00T0852C001", [("77600", 400, 0, [("CO", "96", 300), ("CO", "209", 100)], "2026-03-02")], **BC)
    want = {n: (f"ZZ00T{n:04d}|2026-03-02|77600", "denial_in_window" if n == 852 else CAT, 15000) for n in range(851, 857)}
    assert lines_of(kind)["gap"] == [want[n] for n in range(851, 857)]
    decide(kind.conn, PERIOD)
    evidence(kind.conn, {PERIOD: ((("CO-96", 6),), ())})
    got = lines_of(kind)
    assert got["held"] == [want[n] for n in range(851, 856)] and got["gap"] == [want[856]]


# ------------------------------------------------------------------------------------------------ the worlds, end to end
P = F.PAYERS
MC = "MEDICARE PART B TEST"


def history(store, codes: dict, n: int = 5, start: int = 500, payer: str = "BLUE CROSS TEST", paid_on: str = "2026-02-10",
            svc: str = "2026-02-02") -> None:
    """n paid one-unit 835 lines per code from one payer: its group's usual amount. codes: {code: (charge $, paid $)}."""
    for i in range(n):
        lines = [(svc, code, chg, paid, [("CO", "45", chg - paid)]) for code, (chg, paid) in codes.items()]
        remit_835(store, trace=F.check_no(start + i), paid_on=paid_on, payer=payer,
                  claims=[{"pcn": F.claim_id(start + i), "lines": lines}])


def later_charge(posted=D(2026, 5, 1), svc=D(2026, 3, 20)):
    """A later charge on another EMA claim carries Production's as_of past the answers."""
    return charge(F.link_no(99), cpt="99212", patient=3, svc=svc, posted=posted, status="Payment Pending")


def world_lines(store, today: str, code: str, categories=(CAT, "denial_in_window")) -> dict[str, list[tuple]]:
    """The weekly self-audit itself, then the lines of `code` of these kinds on each list: (key, category, cents)."""
    sc.self_audit(store.conn, today=today, force=True, why=f"world-{today}")
    return {lst: sorted((x["key"], x["category"], x["cents"]) for x in sc.audit_lists(store.conn, lst, limit=10_000)
                        if x["category"] in categories and x["key"].endswith("|" + code))
            for lst in ("gap", "listed", "held", "unseen", "past_window")}


def test_the_owners_accept_of_a_payer_policy_holds_the_line_its_run_took_off_the_list(kstore, ledger, tmp_path):
    """The real run: Blue Cross denied 77600 CO-96 on its 835 of Mar 28 and EMA wrote it off at posting: listed. The owner
    accepts the pattern on the policy page; the next run deletes the item (fold_payer_policy) and keeps the pattern's
    evidence (CO-96 on its unpaid lines): the line is held by the owner's decision, never a gap with no item."""
    s = "2026-03-02"
    history(kstore, {"77600": (400, 150), "99213": (150, 90)}, svc="2025-06-02", paid_on="2025-06-20")
    remit_835(kstore, trace=F.check_no(1), paid_on=POSTED,
              claims=[{"pcn": F.claim_id(1), "lines": [(s, "77600", 400, 0, [("CO", "96", 400)])]}])
    load(kstore, ledger, tmp_path, [charge(F.link_no(1), cpt="77600", amount=400), pay(F.link_no(1), F.check_no(1), 0, cpt="77600"),
                                    adj(F.link_no(1), "CO-96", 400, cpt="77600"), later_charge()])
    run(kstore, today=TODAY)
    assert [f for f in items(kstore) if f["procedure_code"] == "77600"]
    line = ("ZZ00T0001|2026-03-02|77600", CAT, 15000)
    assert world_lines(kstore, TODAY, "77600")["listed"] == [line]
    ec.set_policy(kstore.conn, PERIOD, "accept", "Owner Test")
    run(kstore, today="2026-05-04")
    assert not [f for f in items(kstore) if f["procedure_code"] == "77600"]
    assert "CO-96" in [r[0] for r in sc.meta_get(kstore.conn, rp.WHY_META, {})["pairs"][PERIOD]["reasons"]]
    got = world_lines(kstore, "2026-05-04", "77600")
    assert got["held"] == [line] and not got["gap"] and not got["listed"]


# ============================================================================== AW6c: a write-off pattern that names a modifier
def test_a_write_off_pattern_that_names_a_modifier_holds_the_lines_billed_with_it(kind):
    """Cigna denied 11102 CO-97 and EMA wrote it off at posting, with no item. The 835 billed it with modifier 59 on bill
    631, with RT then 59 on bill 632 (its first modifier is RT), with none on bill 633; bill 634 has no 835 (EMA's lines
    carry no modifier), and on bill 635 only a second payer's 835 answered, billed with 59 (Cigna's own answer is EMA's
    only). The owner's write-off pattern for no modifier ('Cigna|11102||CO-97') holds the lines billed with none (633, 634
    and 635: the first payer's answer names the modifier), never the one billed with 59 (another pattern, never decided);
    the pattern for 59 holds 631 too. With no decision at all every line counts."""
    c = kind.conn
    usual(c, code="11102", payer="CIGNA", payer_id="CG001", paid=100, charge=200)
    for n, mods in ((631, '["59"]'), (632, '["RT","59"]'), (633, None), (634, "none"), (635, "second")):
        if mods == "second":
            remit(c, "2026-04-02", f"ZZ00T{n:04d}C001", [("11102", 200, 0, [("CO", "45", 200)], "2026-03-02", {"mods": '["59"]'})],
                  payer="OTHERPLAN HEALTH", payer_id="OP001", status="2")
        elif mods != "none":
            remit(c, POSTED, f"ZZ00T{n:04d}C001", [("11102", 200, 0, [("CO", "97", 200)], "2026-03-02", {"mods": mods})],
                  payer="CIGNA", payer_id="CG001")
        written_off(c, n, code="11102", group="Cigna", payer="CIGNA", reasons=(("CO", "97", "bundling"),), charges=20000,
                    written=20000)
    key = {n: (f"ZZ00T{n:04d}|2026-03-02|11102", CAT, 10000) for n in (631, 632, 633, 634, 635)}
    assert lines_of(kind)["gap"] == [key[n] for n in (631, 632, 633, 634, 635)]
    decide(kind.conn, "Cigna|11102||CO-97")
    got = lines_of(kind)
    assert got["held"] == [key[633], key[634], key[635]] and got["gap"] == [key[631], key[632]]
    decide(kind.conn, "Cigna|11102|59|CO-97")
    got = lines_of(kind)
    assert got["held"] == [key[631], key[633], key[634], key[635]] and got["gap"] == [key[632]]


def test_the_modifier_is_the_newest_denials_and_a_denial_names_it_before_a_payment(kind):
    """Cigna answered a line twice, and the modifier is read as detection's item for the line reads it: on bill 636 it denied
    the line billed with 59 (Mar 28), then again billed with XS (Apr 10): the newest denial names it, XS; on bill 637 it denied
    the line billed with 59, then paid $5 billed with RT (Apr 10): a denial names it before a payment, 59. The owner's pattern
    for 59 holds 637 only; the pattern for XS then holds 636 too."""
    c = kind.conn
    usual(c, code="11102", payer="CIGNA", payer_id="CG001", paid=100, charge=200)
    for n, (paid, adjs, mods) in ((636, (0, [("CO", "97", 200)], '["XS"]')), (637, (5, [("CO", "45", 195)], '["RT"]'))):
        remit(c, POSTED, f"ZZ00T{n:04d}C001", [("11102", 200, 0, [("CO", "97", 200)], "2026-03-02", {"mods": '["59"]'})],
              payer="CIGNA", payer_id="CG001")
        remit(c, "2026-04-10", f"ZZ00T{n:04d}C001", [("11102", 200, paid, adjs, "2026-03-02", {"mods": mods})],
              payer="CIGNA", payer_id="CG001")
        written_off(c, n, code="11102", group="Cigna", payer="CIGNA", reasons=(("CO", "97", "bundling"),), charges=20000,
                    written=20000)
    k636, k637 = ("ZZ00T0636|2026-03-02|11102", CAT, 10000), ("ZZ00T0637|2026-03-02|11102", CAT, 9500)
    assert lines_of(kind)["gap"] == [k636, k637]
    decide(kind.conn, "Cigna|11102|59|CO-97")
    got = lines_of(kind)
    assert got["held"] == [k637] and got["gap"] == [k636]
    decide(kind.conn, "Cigna|11102|XS|CO-97")
    got = lines_of(kind)
    assert got["held"] == [k636, k637] and not got["gap"]




# ============================================================================== AW9b: the payer that denied
MC_EMA, BC_EMA = "Medicare Test Region", "Blue Cross Test Plan"     # EMA's spellings of the invented Medicare and Blue Cross


def rows_of(kind, today: str = TODAY, lst: str = "gap") -> list[tuple]:
    """This kind's lines on a list, with their payer group and window: (key, cents, payer group, deadline)."""
    kind.reopen()
    audit(kind.conn, today)
    return sorted((x["key"], x["cents"], x["payer_group"], x["deadline"]) for x in gaps(kind.conn, lst=lst) if x["category"] == CAT)


def test_the_payer_that_denied_gives_the_window_and_the_rate_never_emas_primary_payer(kind):
    """EMA's rows name Blue Cross as the claim's primary payer, but Medicare posted the denial of 17003 (CO-97) on Jan 25,
    and EMA wrote it off: Medicare's window (120 days from the presumed receipt) and Medicare's usual amount, never Blue
    Cross's two years and no usual. The reason posted on the day of the first denial names the payer, even when a later
    reason of another payer holds more money; of two payers' reasons posted that day, the one holding more money. A line
    one payer both is primary for and denied does not move, nor one whose reasons name no payer."""
    c = kind.conn
    usual(c, code="17003", payer=MC, payer_id="MC001", paid=6, charge=30)
    first, later = "2026-01-25", "2026-02-20"
    for n in (651, 653, 655):
        written_off(c, n, svc="2025-12-15", code="17003", payer=BC_EMA, charges=3000, written=3000, posted=first,
                    reasons=(("CO", "97", "bundling", MC_EMA, 3000 if n == 651 else 1000, first),)
                    + ((("CO", "16", "info", BC_EMA, 2000, later if n == 653 else first),) if n != 651 else ()))
    written_off(c, 652, svc="2025-12-15", code="17003", group="Cigna", payer="CIGNA", charges=3000, written=3000, posted=first,
                reasons=(("CO", "97", "bundling"),))
    written_off(c, 654, svc="2025-12-15", code="17003", payer=BC_EMA, charges=3000, written=3000, posted=first,
                reasons=(("CO", "97", "bundling", "", 3000, first),))
    medicare = sc._appeal_end("Medicare (other)", "medicare", first, "2025-12-15", **sc._rule_facts(payer_name=MC_EMA, carc="97", paid=False))
    cigna = sc._appeal_end("Cigna", "commercial", first, "2025-12-15", **sc._rule_facts(payer_name="CIGNA", carc="97", paid=False))
    blue = sc._appeal_end("Anthem / BCBS", "commercial", first, "2025-12-15", **sc._rule_facts(payer_name=BC_EMA, paid=False))
    assert medicare == "2026-05-30" and cigna > medicare and blue > medicare
    assert rows_of(kind) == [("ZZ00T0651|2025-12-15|17003", 600, "Medicare (other)", medicare),
                             ("ZZ00T0652|2025-12-15|17003", 0, "Cigna", cigna),
                             ("ZZ00T0653|2025-12-15|17003", 600, "Medicare (other)", medicare),
                             ("ZZ00T0654|2025-12-15|17003", 0, "Anthem / BCBS", blue),
                             ("ZZ00T0655|2025-12-15|17003", 0, "Anthem / BCBS", blue)]
    assert [k for k, *_r in rows_of(kind, "2026-06-01")] == ["ZZ00T0652|2025-12-15|17003", "ZZ00T0654|2025-12-15|17003",
                                                             "ZZ00T0655|2025-12-15|17003"]      # past Medicare's window


def test_the_payer_that_denied_is_named_by_its_denial_reasons_never_by_other_money_posted_that_day(kind):
    """Medicare denied 17003 (CO-97, $10) on Jan 25, and the same day EMA posted under Blue Cross more money that is no
    denial: an adjustment of EMA's own (no reason group, $20) on bill 657, a routine reduction (CO-42, $20) on bill 658, the
    money for a next payer (CO-209, $20) on bill 659. Medicare is the payer that denied each: its window and its usual
    amount. On bill 660 a plan administrator (one of a group of many payers, each its own) denied a G2211 on a claim whose
    primary payer is Testcare: the owner's G2211 question for that administrator, by its own name, holds the line."""
    c = kind.conn
    usual(c, code="17003", payer=MC, payer_id="MC001", paid=6, charge=30)
    first = "2026-01-25"
    for n, other in ((657, ("", "Small Balance", "ema_kind")), (658, ("CO", "42", "other")), (659, ("CO", "209", "other"))):
        written_off(c, n, svc="2025-12-15", code="17003", payer=BC_EMA, charges=3000, written=3000, posted=first,
                    reasons=(("CO", "97", "bundling", MC_EMA, 1000, first), other + (BC_EMA, 2000, first)))
    written_off(c, 660, code="G2211", group="Testcare Health", kind="other", payer="Testcare Health", charges=3000, written=3000,
                reasons=(("CO", "16", "info", "Zorble Benefit Administrators", 3000, POSTED),))
    add_item(c, f"{660:024d}", signal="G2211_DENIED", category="info", severity="low", actionable="review",
             payer_group="Self-funded plan TPAs", payer_name="ZORBLE BENEFIT ADMINISTRATORS", year="2026", patient_control_number=None,
             service_date=None, procedure_code=None, payment_date=None, shortfall_cents=None, expected_cents=None, carc="16")
    medicare = sc._appeal_end("Medicare (other)", "medicare", first, "2025-12-15", **sc._rule_facts(payer_name=MC_EMA, carc="97", paid=False))
    assert medicare == "2026-05-30"
    assert rows_of(kind) == [(f"ZZ00T{n:04d}|2025-12-15|17003", 600, "Medicare (other)", medicare) for n in (657, 658, 659)]
    assert [(k, grp) for k, _c, grp, _d in rows_of(kind, lst="listed")] == [("ZZ00T0660|2026-03-02|G2211", "Self-funded plan TPAs")]


# ============================================================================== AW8 (ii): a Medicaid second payer
KYM = dict(payer="Kentucky Medicaid", payer_id="KYM01")


def test_a_medicaid_second_payers_denial_of_the_first_payers_share_is_counted_only_up_to_medicaids_rate(kind):
    """Blue Cross (first) allowed a visit and put it all on the deductible; Kentucky Medicaid, the second payer on file,
    denied that share CO-16 and EMA wrote it off. A Medicaid second payer owes nothing beyond its own rate (the answer key's
    R3): where Medicaid's usual amount ($50 for a 99213) is above what the first payer paid ($0), it is counted at
    Medicaid's rate (a gap with no item: ema_checks C5 leaves out every such line as second_payer_medicaid), and where the
    first payer paid that much ($50) nothing is left; with no Medicaid rate on file for the code (a 99212) what Medicaid
    owes is not known, so the line is counted apart in the denials row with its charge, never a gap and never dropped.
    Another second payer's denial (Otherplan: sized by its usual amount, or with no usual on file counted with its charge)
    and Medicaid's own denial as the first payer still count."""
    c = kind.conn
    for code in ("99212", "99213"):
        usual(c, code=code, **BC, start=400 if code == "99213" else 440)
    usual(c, code="99213", paid=50, start=420, **KYM)
    usual(c, code="99213", payer="OTHERPLAN HEALTH", payer_id="OP001", start=430)
    for n, code in ((671, "99212"), (672, "99213")):
        written_off(c, n, code=code, payer=BC_EMA, charges=15000, written=9000, secondary_payer="Kentucky Medicaid",
                    reasons=(("CO", "16", "info", "Kentucky Medicaid", 9000, POSTED),))
    written_off(c, 673, code="99213", payer=BC_EMA, charges=15000, written=4000, ins_paid=5000, secondary_payer="Kentucky Medicaid",
                reasons=(("CO", "16", "info", "Kentucky Medicaid", 4000, POSTED),))
    for n, code in ((674, "99213"), (676, "99212")):
        written_off(c, n, code=code, payer=BC_EMA, charges=15000, written=9000, secondary_payer="OTHERPLAN HEALTH",
                    reasons=(("CO", "16", "info", "OTHERPLAN HEALTH", 9000, POSTED),))
    written_off(c, 675, code="99213", group="Medicaid KY", kind="medicaid", payer="Kentucky Medicaid", charges=15000, written=9000,
                reasons=(("CO", "16", "info"),))
    got = [(k, cents, grp) for k, cents, grp, _d in rows_of(kind)]
    assert got == [("ZZ00T0672|2026-03-02|99213", 5000, "Medicaid KY"), ("ZZ00T0674|2026-03-02|99213", 9000, "Otherplan Health"),
                   ("ZZ00T0675|2026-03-02|99213", 5000, "Medicaid KY"), ("ZZ00T0676|2026-03-02|99212", 0, "Otherplan Health")]
    d = audit(kind.conn, TODAY)["rows"]["denials"]
    assert (d.get("medicaid_second_n"), d.get("medicaid_second_charge_cents")) == (1, 9000)


def test_a_medicaid_second_payers_share_is_never_read_as_the_patients(kind):
    """EMA holds the first payer's allowed amount on the line, as it posts it: Blue Cross allowed $90 of a visit and put all
    of it on the deductible (bill 681's 99213) or paid $20 and put $70 on it (bill 682); Kentucky Medicaid, the second payer
    on file, denied that share. For Medicaid as the second payer the share is never the patient's (a member is never billed
    for it: the answer key's R3), so it never settles the line: Medicaid's denial counts at Medicaid's rate less what came
    in ($50, $30). With no Medicaid rate on file for the code (bill 683's 99212) what Medicaid owes is not known: the line
    is counted apart with its charge, never a gap and never dropped."""
    c = kind.conn
    usual(c, code="99213", **BC, start=400)
    usual(c, code="99213", paid=50, start=420, **KYM)
    for n, code, paid in ((681, "99213", 0), (682, "99213", 2000), (683, "99212", 0)):
        written_off(c, n, code=code, payer=BC_EMA, charges=15000, written=9000 - paid, ins_paid=paid, allowed=9000,
                    secondary_payer="Kentucky Medicaid", reasons=(("CO", "16", "info", "Kentucky Medicaid", 9000 - paid, POSTED),))
    got = [(k, cents, grp) for k, cents, grp, _d in rows_of(kind)]
    # (where Blue Cross paid some, the line is kept as the next payer's money, beside Blue Cross's own on the service)
    assert got == [("ZZ00T0681|2026-03-02|99213", 5000, "Medicaid KY"), ("ZZ00T0682|2026-03-02|99213|denials|next", 3000, "Medicaid KY")]
    d = audit(kind.conn, TODAY)["rows"]["denials"]
    assert (d.get("medicaid_second_n"), d.get("medicaid_second_charge_cents")) == (1, 9000)


def test_medicaids_denial_counts_when_medicaid_is_not_the_second_payer_on_file(kind):
    """Kentucky Medicaid denied a 99212 (no Medicaid rate on file for it) on a claim whose second payer on file is Otherplan
    (bill 677), and on one that names no second payer (bill 678): only the second payer on file's denial is left out (C5's
    second_payer_medicaid), so both count, with their charge (no usual payment sizes them)."""
    c = kind.conn
    written_off(c, 677, code="99212", payer=BC_EMA, charges=15000, written=9000, secondary_payer="OTHERPLAN HEALTH",
                reasons=(("CO", "16", "info", "Kentucky Medicaid", 9000, POSTED),))
    written_off(c, 678, code="99212", payer=BC_EMA, charges=15000, written=9000,
                reasons=(("CO", "16", "info", "Kentucky Medicaid", 9000, POSTED),))
    got = [(k, cents, grp) for k, cents, grp, _d in rows_of(kind)]
    assert got == [("ZZ00T0677|2026-03-02|99212", 0, "Medicaid KY"), ("ZZ00T0678|2026-03-02|99212", 0, "Medicaid KY")]


def test_a_medicaid_second_payers_denial_with_no_medicaid_rate_on_file_is_counted_apart_never_dropped(kind):
    """Kentucky Medicaid, the second payer on file, denied CO-16 the $90 Blue Cross allowed of a 99212 and put on the
    deductible, and EMA wrote it off. Medicaid pays that share only up to its own rate, and no Medicaid rate for 99212 is on
    file: what it owes is not known, so the line is never sized by a guess and never dropped. With no item that holds it
    (bill 811: detection's C5 lists none of these) it is counted apart in the denials row with its charge, and the row says
    to check Medicaid's fee schedule. An item that lists it keeps it listed, with its charge (bill 812), and a line past its
    window is counted past its window, with its charge (bill 813, a service of March 2025: Medicaid's window closed on
    March 3, 2026)."""
    c = kind.conn
    for n, svc, day in ((811, "2026-03-02", POSTED), (812, "2026-03-02", POSTED), (813, "2025-03-03", "2025-03-20")):
        written_off(c, n, svc=svc, code="99212", payer=BC_EMA, charges=15000, written=9000, allowed=9000, posted=day,
                    secondary_payer="Kentucky Medicaid", reasons=(("CO", "16", "information", "Kentucky Medicaid", 9000, day),))
    add_item(c, f"{812:024d}", signal="DENIED_MISSING_INFO", patient_control_number="ZZ00T0812C001", procedure_code="99212",
             payer_group="Medicaid KY", payer_kind="medicaid", payer_name="KENTUCKY MEDICAID", carc="16")
    kind.reopen()
    a = audit(kind.conn, TODAY)
    mine = {lst: [(x["key"], x["cents"], x["sized"], x["charge_cents"], x["finding_id"]) for x in gaps(kind.conn, lst=lst)
                  if x["category"] == CAT] for lst in ("gap", "listed", "held", "unseen", "past_window")}
    assert mine == {"gap": [], "listed": [("ZZ00T0812|2026-03-02|99212", 0, 0, 9000, f"{812:024d}")], "held": [], "unseen": [],
                    "past_window": [("ZZ00T0813|2025-03-03|99212", 0, 0, 9000, None)]}
    p = a["past_window"]["denials"]
    assert (p["n"], p["unsized_n"], p["unsized_charge_cents"]) == (1, 1, 9000)
    d = a["rows"]["denials"]
    assert (d.get("medicaid_second_n"), d.get("medicaid_second_charge_cents")) == (1, 9000)
    words = " ".join(next(x for x in sc.money_table(kind.conn, TODAY)["latest"]["rows"] if x["key"] == "denials")["notes"])
    assert ("1 line denied by Medicaid as the second payer, with no Medicaid rate on file for the code ($90 charged): "
            "Medicaid pays what the first payer left only up to its own rate, so what it owes is not known. Check Medicaid's "
            "fee schedule. Not counted.") in words


def test_a_medicaid_second_payer_owes_its_rate_less_the_first_payers_money_whatever_share_of_it_that_was(kind):
    """The release review's audit-1: Blue Cross (first) allowed $90 of a 99213 and paid $25, $30, $45 or $50 of it (bills
    684 to 687); Kentucky Medicaid, the second payer on file, denied the share left CO-16 and EMA wrote it off the day the
    answer posted. Medicaid's usual amount is $50, so it still owes $25, $20 and $5 on the first three: each is counted at
    Medicaid's rate less what came in (a gap: C5 lists none of these). The money in is the first payer's, never a payment
    of Medicaid's, so the half-paid test of the denying payer's own payment never settles the line: only the first
    payer's paying all of Medicaid's rate does (bill 687). With no Medicaid rate on file for the code (a 99212), what
    Medicaid owes is not known, however much the first payer paid ($0 on bill 688, $50 of $90 on bill 689): each is
    counted apart with its charge, never dropped."""
    c = kind.conn
    usual(c, code="99213", **BC, start=400)
    usual(c, code="99213", paid=50, start=420, **KYM)
    for n, code, paid in ((684, "99213", 2500), (685, "99213", 3000), (686, "99213", 4500), (687, "99213", 5000),
                          (688, "99212", 0), (689, "99212", 5000)):
        written_off(c, n, code=code, payer=BC_EMA, charges=15000, written=9000 - paid, ins_paid=paid, allowed=9000,
                    secondary_payer="Kentucky Medicaid", reasons=(("CO", "16", "info", "Kentucky Medicaid", 9000 - paid, POSTED),))
    got = [(k, cents, grp) for k, cents, grp, _d in rows_of(kind)]
    # (each kept as the next payer's money, beside the first payer's own on the service)
    assert got == [(f"ZZ00T0{n}|2026-03-02|99213|denials|next", cents, "Medicaid KY") for n, cents in ((684, 2500), (685, 2000), (686, 500))]
    d = audit(kind.conn, TODAY)["rows"]["denials"]
    assert (d.get("medicaid_second_n"), d.get("medicaid_second_charge_cents")) == (2, 13000)


OP = dict(payer="OTHERPLAN HEALTH", payer_id="OP001")
SECOND_WRITTEN_OFF = {
    # who denied, as the second payer, the $20 the first payer left: its 835's names, the payer EMA's reason names, what it
    # usually pays, and what its denial is worth
    "medicaid": (KYM, "Kentucky Medicaid", 35, 500),            # its $35 less the $30 the first payer paid
    "another_plan": (OP, "OTHERPLAN HEALTH", 90, 2000),
    "no_payer_named": (OP, None, 90, 2000),
}


def _second_denied_and_written_off(c, who: str, first_rate: float, svc: str = "2026-03-02",
                                   days: tuple = ("2026-03-25", "2026-03-27", POSTED), reason: tuple = ("16", "info"),
                                   beside: str | None = None, rated: bool = True, ins_paid: int = 3000, says: str = "denied",
                                   code: str = "99213") -> None:
    """Bill 690's 99213 (or another `code`, $150): Blue Cross (usually `first_rate` for it, 24 lines) allowed $50, paid $30
    and left $20 coinsurance; the second payer denied that $20 on its own 835 (CO-16, information missing, or another
    `reason` with EMA's class of it; `beside`: half of it under this reason too). EMA posted both answers on one day, and its
    posting rule wrote the $20 off. `rated`: the second payer's usual payment is on file; `ins_paid`: the insurance money EMA
    holds; `says`: EMA's status of the claim."""
    payer, by, rate, _cents = SECOND_WRITTEN_OFF[who]
    usual(c, code=code, paid=first_rate, n=24, start=700, **BC)
    if rated:
        usual(c, code=code, paid=rate, start=740, **payer)
    why = [("CO", reason[0], 10), ("CO", beside, 10)] if beside else [("CO", reason[0], 20)]
    remit(c, days[0], "ZZ00T0690C001", [(code, 150, 30, [("CO", "45", 100), ("PR", "2", 20)], svc, {"allowed": 50})], **BC)
    remit(c, days[1], "ZZ00T0690C001", [(code, 150, 0, [("OA", "23", 130), *why], svc)], status="2", **payer)
    written_off(c, 690, svc=svc, code=code, payer=BC_EMA, charges=15000, written=2000, ins_paid=ins_paid, allowed=5000,
                contractual=10000, posted=days[2], secondary_payer=payer["payer"].title(), status_class=says,
                reasons=(("CO", *reason, by, 2000, days[2]),))
    c.execute("""INSERT INTO ema_line_payments (link, svc, cpt, check_no, posted, payer, role, ins_paid, rows, in_835)
                 VALUES (690, ?, ?, '880000690', ?, ?, 'primary', 3000, 1, 1)""", (svc, code, days[2], BC_EMA))
    c.commit()


@pytest.mark.parametrize("first_rate", [50, 90], ids=["first_payer_paid_its_rate", "first_payer_paid_short"])
@pytest.mark.parametrize("who", sorted(SECOND_WRITTEN_OFF))
def test_a_second_payers_denial_ema_wrote_off_too_is_one_line_beside_the_first_payers_own_money(kind, who, first_rate):
    """A second payer's denial is its own money, beside the first payer's on the service (critic-4), and a denial EMA's
    posting rule wrote off is one line with the 835's own (the answer key's R20). When the practice posts both payers'
    answers on one day, the write-off rule reads the second payer's denial too: filed as the first payer's money it made
    the $20 denial $40, and hid the $40 the first payer paid short. It is one line in the second payer's own turn, worth
    what the write-off rule says (Medicaid owes its own rate less what came in: R3), and the first payer's short payment
    is a line beside it. The next week's audit knows both lines again: neither is new."""
    c = kind.conn
    _second_denied_and_written_off(c, who, first_rate)
    kind.reopen()
    a = audit(kind.conn, TODAY)
    cents = SECOND_WRITTEN_OFF[who][3]
    key = "ZZ00T0690|2026-03-02|99213"
    if who == "no_payer_named" and first_rate == 50:
        # read as the first payer's own (EMA names no other), it is settled by what that payer paid: the 835's line alone
        want = [(key, "second_payer_denied", cents)]
    else:
        want = [(key + "|denials|next", CAT, cents)]
    if first_rate == 90:
        want.append((key + "|short_payments", "short_vs_payer_rate", 4000))      # the second line stored on the service
    got = sorted((x["key"], x["category"], x["cents"]) for x in gaps(kind.conn))
    assert got == sorted(want), got
    assert a["totals"]["on_table_cents"] == sum(x[2] for x in want)
    assert (a["rows"]["denials"]["gap_n"], a["rows"]["denials"]["gap_cents"]) == (1, cents)
    kind.reopen()
    audit(kind.conn, "2026-05-10")
    again = kind.conn.execute("""SELECT key, new FROM selfcheck_audit_items WHERE list = 'gap'
                                 AND audit_id = (SELECT audit_id FROM selfcheck_audits ORDER BY today DESC LIMIT 1)""").fetchall()
    assert sorted(tuple(x) for x in again) == sorted((x[0], 0) for x in want), again


def test_a_second_payers_denial_ema_wrote_off_too_is_counted_once_past_its_window(kind):
    """The same denial of a March 2025 service: Medicaid's window closed on March 3, 2026. Past its window it is one line,
    at what Medicaid's rate leaves, never the 835's and the write-off's beside it."""
    c = kind.conn
    _second_denied_and_written_off(c, "medicaid", 50, svc="2025-03-03", days=("2025-03-17", "2025-03-19", "2025-03-20"))
    kind.reopen()
    a = audit(kind.conn, TODAY)
    assert not gaps(kind.conn)
    p = a["past_window"]["denials"]
    assert (p["n"], p["cents"]) == (1, 500), p
    assert [(x["key"], x["category"], x["cents"]) for x in gaps(kind.conn, lst="past_window")] == [
        ("ZZ00T0690|2025-03-03|99213", CAT, 500)]


def test_a_share_two_next_payers_denied_is_one_line_with_emas_write_off_of_either_denial(kind):
    """Two next payers denied the $20 the first payer left: Otherplan on March 27, whose denial EMA wrote off as it posted it,
    and a third payer (Cigna) on April 1. The line is the newest denial's (Cigna's), and EMA's write-off of Otherplan's is
    the same $20: one line of the next payer's money. Read beside Cigna's name alone, the write-off passed for the first
    payer's own money, a second $20."""
    c = kind.conn
    _second_denied_and_written_off(c, "another_plan", 50)
    remit(c, "2026-04-01", "ZZ00T0690C001", [("99213", 150, 0, [("OA", "23", 130), ("CO", "16", 20)], "2026-03-02")], status="3",
          payer="CIGNA TEST", payer_id="CG001")
    kind.reopen()
    a = audit(kind.conn, TODAY)
    got = [(x["key"], x["category"], x["cents"]) for x in gaps(kind.conn)]
    assert got == [("ZZ00T0690|2026-03-02|99213|denials|next", CAT, 2000)], got
    assert a["totals"]["on_table_cents"] == 2000 and a["rows"]["denials"]["gap_n"] == 1, a["totals"]


WRITTEN, DENIED = ("gap", CAT, 2000), ("gap", "second_payer_denied", 2000)
NOT_COVERED, TIMELY = ("27", "other"), ("29", "timely")


@pytest.mark.parametrize("who,how,want", [
    # not its member that day: EMA's write-off of it is the line, whatever EMA calls the claim
    ("another_plan", dict(reason=NOT_COVERED), {"denied": [WRITTEN], "paid": [WRITTEN]}),
    # no usual payment on file: the write-off rule reads the first payer's $30 as settling it, the denials row does not
    ("another_plan", dict(reason=NOT_COVERED, rated=False), {"denied": [("denials", "to_patient", 1, 2000)], "paid": []}),
    # Medicaid with no rate on file: one denial, its charge once
    ("medicaid", dict(rated=False), {"denied": [("denials", "medicaid_second", 1, 15000)],
                                     "paid": [("denials", "medicaid_second", 1, 2000)]}),
    # the same, and EMA never posted the first payer's $30: part paid, with no usual payment to judge it
    ("medicaid", dict(rated=False, ins_paid=0), {"denied": [("denials", "medicaid_second", 1, 15000)],
                                                 "paid": [("denials", "part_paid", 1, 2000)]}),
    # filed late, and no proof on file that it was not: counted apart, whichever rule reads it
    ("another_plan", dict(reason=TIMELY), {"denied": [("denials", "filed_late", 1, 2000)],
                                           "paid": [("denials", "filed_late", 1, 2000)]}),
    # the same, and its 835 says too that the patient was not its member: the patient's share, and no proof makes it a line
    ("another_plan", dict(reason=TIMELY, beside="27"), {"denied": [("denials", "to_patient", 1, 2000)],
                                                        "paid": [("denials", "filed_late", 1, 2000)]}),
    # EMA calls the claim voided, and the charge is still on it
    ("another_plan", {}, {"denied": [WRITTEN], "paid": [WRITTEN], "void": [DENIED]}),
    # a G2211 whose share it denied: on an open claim the denial's own line, else its payer's G2211 policy
    ("another_plan", dict(code="G2211"), {"denied": [DENIED], "paid": [("denials", "g2211_policy", 1, 2000)]}),
], ids=["not_covered", "not_covered_no_rate", "medicaid_no_rate", "medicaid_no_rate_unposted", "timely", "timely_not_covered",
        "missing_information", "g2211"])
def test_a_next_payers_denial_ema_wrote_off_is_named_in_one_place(kind, who, how, want):
    """A next payer denied the $20 the first payer left, and EMA's posting rule wrote it off. Two rules read that one denial:
    the denials rule its 835 (on a claim EMA does not call paid), the write-off rule EMA's posting of it. The $20 is named
    once, by a line or by one figure counted apart (before: a gap the write-off rule counted was also a share 'no payer
    owes', and a denial Medicaid's missing rate leaves unsized counted twice in one figure, '2 lines, $170 charged')."""
    c = kind.conn
    _second_denied_and_written_off(c, who, 50, **how)
    kind.reopen()
    for says, places in want.items():
        kind.conn.execute("UPDATE ema_lines SET status_class = ? WHERE link = 690", (says,))
        kind.conn.commit()
        got = named(kind.conn, audit(kind.conn, TODAY))
        assert got == places, (says, got)


def test_a_next_payers_denial_as_filed_late_with_a_timely_send_on_file_is_named_in_one_place(kind):
    """The next payer denied the $20 share as filed late, and as not its member's; EMA posted the late filing alone and wrote it
    off. The claim file shows the claim sent to that payer in time, so EMA's write-off of it is the line, and the one place
    the $20 is named (never also the share 'no payer owes')."""
    c = kind.conn
    _second_denied_and_written_off(c, "another_plan", 50, reason=TIMELY, beside="27")
    send_837(c, "K600", "ZZ00T0600C001", "2026-02-03", payer=OP["payer"], svc="2026-02-02")      # the file reaches back to the visit
    send_837(c, "K690", "ZZ00T0690C001", "2026-03-26", payer=OP["payer"], svc="2026-03-02")
    kind.reopen()
    got = named(kind.conn, audit(kind.conn, TODAY))
    assert got == [WRITTEN], got


@pytest.mark.parametrize("group,held", [("Otherplan Health", True), ("Anthem / BCBS", False)])
def test_a_next_payers_denial_of_the_whole_claim_works_emas_write_off_of_the_share(kind, group, held):
    """Otherplan denied the whole claim of a bill whose 99213 Blue Cross paid, and EMA wrote the $20 share off. Detection's
    item for the claim lists the 11102 nobody paid, names the 99213 as paid and is worth its share: it works the $20, though
    EMA wrote it off, as it works the 835's own line. Blue Cross's own item of the bill works none of it."""
    c = kind.conn
    _second_denied_and_written_off(c, "another_plan", 50)
    add_item(c, "f" * 24, signal="CLAIM_DENIED_UNPAID", payer_group=group, payer_name=group.upper(), procedure_code=None,
             patient_control_number="ZZ00T0690C001", service_date="2026-03-02", payment_date="2026-03-27",
             evidence=json.dumps({"codes": ["11102"], "unpaid": [["11102", "2026-03-02"]], "codes_paid_on_the_bill": ["99213"]}))
    kind.reopen()
    a = audit(kind.conn, TODAY)
    got = {lst: [(x["key"], x["cents"], x["finding_id"]) for x in gaps(kind.conn, lst=lst)] for lst in ("gap", "listed")}
    line = ("ZZ00T0690|2026-03-02|99213|denials|next", 2000, "f" * 24 if held else None)
    assert got == {"gap": [] if held else [line], "listed": [line] if held else []}, got
    assert a["totals"]["on_table_cents"] == 2000, a["totals"]


# ============================================================================== AW9a: the bill of the 835 EMA posted on the line
def posted(c, link: int, trace_key: str | None, *, svc: str = "2026-03-02", code: str = "11102", day: str = POSTED,
           patient: str = "Testpatient, Alpha", check: str = "880000001", payer: str = BC_EMA) -> None:
    """EMA's posting of a check on its line ($0: a denial) under a payer, the check the ledger matched exactly to the 835
    payment `trace_key` (None: a check no 835 carries), with EMA's patient keyed as EMA keys it."""
    c.execute("""INSERT OR REPLACE INTO ema_line_payments (link, svc, cpt, check_no, posted, payer, role, ins_paid, rows, in_835,
                 trace_key, name_key) VALUES (?, ?, ?, ?, ?, ?, 'primary', 0, 1, ?, ?, ?)""",
              (link, svc, code, check, day, payer, int(trace_key is not None), trace_key, er.name_key(er.stored_salt(c), patient)))
    c.commit()


def answered(c, bill: int, *, svc: str = "2026-03-02", code: str = "11102", last: str = "TESTPATIENT", first: str = "ALPHA",
             day: str = POSTED, corrected: tuple | None = None, charge: float = 200, payer: dict | None = None,
             status: str = "1") -> str:
    """A payer's 835 denial (CO-97; Blue Cross unless another is given; as the first payer unless a claim status says
    otherwise) of a line of claim ZZ00T<bill>C001 for this patient (and the name the payer corrected it to, NM1*74, last
    and first). Returns its payment's key."""
    lk = remit(c, day, f"ZZ00T{bill:04d}C001", [(code, charge, 0, [("CO", "97", charge)], svc)], status=status, **(payer or BC))[0]
    c.execute("""UPDATE claims SET patient_last = ?, patient_first = ?, corrected_patient_last = ?, corrected_patient_first = ?
                 WHERE claim_key = (SELECT claim_key FROM lines WHERE line_key = ?)""", (last, first, *(corrected or (None, None)), lk))
    c.commit()
    return c.execute("SELECT transaction_key FROM lines WHERE line_key = ?", (lk,)).fetchone()[0]


def held_by(kind, today: str = TODAY) -> dict[str, list[tuple]]:
    """This kind's lines on each list with the item that holds each (a gap's: the item that set it aside, if any)."""
    kind.reopen()
    audit(kind.conn, today)
    return {lst: sorted((x["key"], x["cents"], x["finding_id"]) for x in gaps(kind.conn, lst=lst) if x["category"] == CAT)
            for lst in ("gap", "listed", "held")}


def test_the_item_under_the_bill_of_the_835_ema_posted_holds_a_line_its_ar_names_another_claim_id_for(kind):
    """EMA's A/R names claim ZZ00T0681C001 for EMA claim 681 (the audit's key for its line), but the 835 whose check EMA posted
    on the line ($0 for 11102, written off at posting) answered claim ZZ00T0691C001 for the same patient, date and code:
    detection's item for that bill holds the line. So on line 687, whose 835 claim misspells the patient's name and corrects it
    (NM1*74) to EMA's, and on line 688, whose 835 claim the payer denied as a whole (detection's item for the claim names no
    code). Never held so: on line 682 the 835's line of the date and code is another patient's (EMA posted that check on the
    wrong claim); on line 683 the same patient's line on the check is of another date, on line 689 too, on a claim the payer
    denied as a whole; on line 684 of another code; on line 685 EMA's check is one no 835 carries. Line 686's 835 item
    expired: a gap, set aside by that item."""
    c = kind.conn
    usual(c, code="11102", paid=100, charge=200, **BC)
    tk = {n: answered(c, n + 10, **kw) for n, kw in ((681, {}), (682, {"last": "SAMPLE", "first": "BRAVO"}),
                                                     (683, {"svc": "2026-03-03"}), (684, {"code": "11104"}), (686, {}),
                                                     (687, {"first": "ALFA", "corrected": ("TESTPATIENT", "ALPHA")}), (688, {}),
                                                     (689, {"svc": "2026-03-03"}))}
    for n in (681, 682, 683, 684, 685, 686, 687, 688, 689):
        written_off(c, n, code="11102", payer=BC_EMA, reasons=(("CO", "97", "bundling"),), charges=20000, written=20000)
        posted(c, n, tk.get(n))
    for n in (691, 692, 693, 694, 696, 697):
        add_item(c, f"{n:024d}", signal="PROCEDURE_BUNDLED", patient_control_number=f"ZZ00T{n:04d}C001", procedure_code="11102",
                 service_date="2026-03-03" if n == 693 else "2026-03-02", payer_group="Anthem / BCBS", payer_name="BLUE CROSS TEST",
                 **({"work_state": "expired", "status": "open"} if n == 696 else {}))
    for n in (698, 699):
        add_item(c, f"{n:024d}", signal="CLAIM_DENIED_UNPAID", patient_control_number=f"ZZ00T{n:04d}C001", procedure_code=None,
                 service_date="2026-03-03" if n == 699 else "2026-03-02", payer_group="Anthem / BCBS", payer_name="BLUE CROSS TEST")
    got = held_by(kind)
    assert got["listed"] == [(f"ZZ00T{n:04d}|2026-03-02|11102", 10000, f"{n + 10:024d}") for n in (681, 687, 688)]
    assert got["gap"] == [(f"ZZ00T{n:04d}|2026-03-02|11102", 10000, None) for n in (682, 683, 684, 685)] + [
        ("ZZ00T0686|2026-03-02|11102", 10000, f"{696:024d}"), ("ZZ00T0689|2026-03-02|11102", 10000, None)]


@pytest.mark.parametrize("item_on,decided,held", [
    ("2026-03-20", "2026-03-24T15:00:00+00:00", True),    # let go after the 835's denial, before EMA posted it
    ("2026-03-20", None, True),                            # no day of the decision on file: its answer's day (Mar 20)
    ("2026-03-01", "2026-03-02T15:00:00+00:00", False),   # raised and let go before that denial came
])
def test_a_stale_decision_on_the_item_under_the_bill_of_the_835_ema_posted_holds_its_write_off(kind, item_on, decided, held,
                                                                                              monkeypatch):
    """EMA's A/R names claim ZZ00T0681C001 for EMA claim 681, but the 835 whose check EMA posted on its line (Blue Cross's
    denial of 11102 on Mar 20, posted by EMA and written off by its posting rule on Mar 28) answered claim ZZ00T0691C001 for
    the same patient, date and code. A person let detection's item for that bill go, and the rules no longer raise it. The
    line's denial is that 835's answer (Mar 20), as the line's own 835's would be (the holdings review's rule: a decision
    holds EMA's write-off of the denial it decided, posted after it): a decision on the item raised on it holds the
    write-off, never a gap. One on an item raised and let go before that denial came was not about it: a $100 gap."""
    monkeypatch.delenv("REMITWATCH_TZ", raising=False)
    c = kind.conn
    usual(c, code="11102", paid=100, charge=200, **BC)
    tk = answered(c, 691, day="2026-03-20")
    written_off(c, 681, code="11102", payer=BC_EMA, reasons=(("CO", "97", "bundling"),), charges=20000, written=20000)
    posted(c, 681, tk)
    add_item(c, f"{691:024d}", signal="PROCEDURE_BUNDLED", patient_control_number="ZZ00T0691C001", procedure_code="11102",
             payer_group="Anthem / BCBS", payer_name="BLUE CROSS TEST", payment_date=item_on, status="dismissed",
             work_state="done", stale=1, status_changed_at=decided)
    got = held_by(kind)
    key = "ZZ00T0681|2026-03-02|11102"
    if held:
        assert got["held"] == [(key, 10000, f"{691:024d}")] and not got["gap"], got
    else:
        assert got["gap"] == [(key, 10000, None)] and not got["held"], got


# ------------------------------------------------------- one service under two bills: EMA's write-off and the 835's line
K681, K691 = "ZZ00T0681|2026-03-02|11102", "ZZ00T0691|2026-03-02|11102"
F681, F691 = f"{681:024d}", f"{691:024d}"


def two_bills(c, *, own_on: str | None = None, again_on: str | None = None) -> None:
    """One service (the same patient, date and code: 11102, usual $100) under two bills: Blue Cross's 835 denied claim
    ZZ00T0691C001 on Mar 20, and EMA posted that check on its line of EMA claim 681 (whose A/R names ZZ00T0681C001) on
    Mar 28 and wrote it off. `own_on`: bill 681's own 835 denied the service that day too; `again_on`: bill 691 was denied
    again that day, a check EMA never posted on the line."""
    usual(c, code="11102", paid=100, charge=200, **BC)
    if own_on:
        answered(c, 681, day=own_on)
    tk = answered(c, 691, day="2026-03-20")
    written_off(c, 681, code="11102", payer=BC_EMA, reasons=(("CO", "97", "bundling"),), charges=20000, written=20000)
    posted(c, 681, tk)
    if again_on:
        answered(c, 691, day=again_on)


def bill_item(c, bill: int, on: str, **kw) -> None:
    """Detection's item for the service under `bill`, raised on the answer of `on` (in Work now unless `kw` says otherwise)."""
    add_item(c, f"{bill:024d}", signal="PROCEDURE_BUNDLED", patient_control_number=f"ZZ00T{bill:04d}C001", procedure_code="11102",
             payer_group="Anthem / BCBS", payer_name="BLUE CROSS TEST", payment_date=on, **kw)


def every_list(kind, today: str = TODAY, why: str = "weekly") -> tuple[dict, dict[str, list[tuple]]]:
    """The audit's summary and its lines of every category on each list: (key, category, cents, the item that holds it)."""
    kind.reopen()
    a = audit(kind.conn, today, why)
    return a, {lst: sorted((x["key"], x["category"], x["cents"], x["finding_id"]) for x in gaps(kind.conn, lst=lst))
               for lst in ("gap", "listed", "held")}


LET_GO = dict(status="dismissed", work_state="done", stale=1)       # a person let it go; the rules no longer raise it
CLOSED_BY_US = dict(status="resolved", auto_note="Paid on a later remittance", work_state="done")    # RemitWatch closed it


@pytest.mark.parametrize("world,want", [
    # bill 681's own 835 denied the service on Mar 10 and a person let its item go on Mar 15; bill 691's denial of Mar 20,
    # the one EMA wrote off, came after that decision and has no item: one $100 gap with no item
    ("decided_before", {"gap": [(K681, CAT, 10000, None)]}),
    # bill 691's item is current, closed by RemitWatch; a person let bill 681's go on Mar 30, after every answer: that item's
    # state decides (a current item of the work), one $100 gap that names it
    ("closed_by_us", {"gap": [(K681, CAT, 10000, F691)]}),
    # both bills' 835s denied the service and no item holds it: one $100 gap, never one under each bill
    ("no_item", {"gap": [(K681, CAT, 10000, None)]}),
    # bill 691's item in Work now holds both readings: listed once
    ("listed", {"listed": [(K681, CAT, 10000, F691)]}),
    # a person let bill 691's item go on Mar 25, after the denial EMA wrote off and before bill 691 was denied again on Apr 5
    # with no item: that decision holds the write-off, never the newer denial: the 835's line is the gap, counted once
    ("denied_again", {"gap": [(K691, "denial_in_window", 10000, None)]}),
    # only bill 681 has an item (in Work now), which only the write-off's reading finds: the 835's line of bill 691 reads no
    # item, a gap, counted once (the two readings disagree: the gap shows, never hidden)
    ("own_item", {"gap": [(K691, "denial_in_window", 10000, None)]}),
])
def test_one_service_under_two_bills_is_one_line_and_a_gap_when_either_reading_finds_one(kind, world, want, monkeypatch):
    """EMA's write-off of a denial whose 835 answered another bill of the same service (the line's 'alt' key) and that 835's
    own denial line under its bill are the same $100: counted once, never twice (the write-off merge's review, p2 and p4).
    The line that counts it is a gap when either rule's reading of its items is one (a decision or an item only one of them
    reads never hides the other's gap), else the write-off line, the first of the rules' order."""
    monkeypatch.delenv("REMITWATCH_TZ", raising=False)
    c = kind.conn
    two_bills(c, own_on="2026-03-10" if world in ("decided_before", "no_item") else None,
              again_on="2026-04-05" if world == "denied_again" else None)
    if world == "decided_before":
        bill_item(c, 681, "2026-03-10", status_changed_at="2026-03-15T15:00:00+00:00", **LET_GO)
    elif world == "closed_by_us":
        bill_item(c, 691, "2026-03-20", **CLOSED_BY_US)
        bill_item(c, 681, POSTED, status_changed_at="2026-03-30T15:00:00+00:00", **LET_GO)
    elif world == "listed":
        bill_item(c, 691, "2026-03-20")
    elif world == "denied_again":
        bill_item(c, 691, "2026-03-20", status_changed_at="2026-03-25T15:00:00+00:00", **LET_GO)
    elif world == "own_item":
        bill_item(c, 681, POSTED)
    a, got = every_list(kind)
    assert got == {lst: want.get(lst, []) for lst in ("gap", "listed", "held")}, got
    n = len(want.get("gap", []))
    assert (a["gaps_n"], a["gaps_cents"], a["coverage"]["lines"]) == (n, 10000 * n, 1), a["coverage"]


@pytest.mark.parametrize("lists,listed", [("other_service", False), ("this_service", True), ("nothing", True)])
def test_a_whole_claim_denial_under_the_other_bill_holds_the_line_only_for_the_services_it_lists(kind, lists, listed):
    """Blue Cross denied claim ZZ00T0691C001 as a whole (detection's item for the claim names no code) and EMA posted that
    check on line 681 of the same service. The item holds the write-off, as it holds the 835's own line, only when its
    evidence lists the service (11102) or names none (the whole bill); one whose evidence lists only 11104 never holds it:
    one $100 gap with no item (the merge's review, p1)."""
    c = kind.conn
    two_bills(c)
    ev = {"other_service": {"codes": ["11104"], "unpaid": [["11104", "2026-03-02"]], "not_pursued_alone": []},
          "this_service": {"codes": ["11102"], "unpaid": [["11102", "2026-03-02"]], "not_pursued_alone": []},
          "nothing": {}}[lists]
    add_item(c, f"{698:024d}", signal="CLAIM_DENIED_UNPAID", patient_control_number="ZZ00T0691C001", procedure_code=None,
             service_date="2026-03-02", payment_date="2026-03-20", payer_group="Anthem / BCBS", payer_name="BLUE CROSS TEST",
             evidence=json.dumps(ev))
    a, got = every_list(kind)
    line = [(K681, CAT, 10000, f"{698:024d}" if listed else None)]
    assert got == {"gap": [] if listed else line, "listed": line if listed else [], "held": []}, got
    assert (a["gaps_n"], a["gaps_cents"]) == ((0, 0) if listed else (1, 10000))


def test_the_835s_line_past_its_window_beside_the_write_off_inside_its_own_is_the_same_money(kind):
    """EMA posted bill 691's check on line 681 on Mar 29, a day after the denial it wrote off (Mar 28): the write-off's window
    runs from EMA's posting (AW2 dates it from the 835 only for a check posted that day), the 835's line's from its answer
    (Mar 20). Between the two ends the service is counted once, inside the write-off's window, never also past one."""
    c = kind.conn
    usual(c, code="11102", paid=100, charge=200, **BC)
    tk = answered(c, 691, day="2026-03-20")
    written_off(c, 681, code="11102", payer=BC_EMA, reasons=(("CO", "97", "bundling"),), charges=20000, written=20000)
    posted(c, 681, tk, day="2026-03-29")
    a, got = every_list(kind)                                        # inside both windows: one line, as above
    assert got["gap"] == [(K681, CAT, 10000, None)] and a["totals"]["past_window"]["n"] == 0, got
    end = {x["category"]: x["deadline"] for x in gaps(kind.conn)}
    assert end == {CAT: "2028-03-28"}, end
    a, got = every_list(kind, "2028-03-24")                          # the 835's line past its window, the write-off inside
    assert got["gap"] == [(K681, CAT, 10000, None)], got
    assert a["totals"]["past_window"]["n"] == 0 and not gaps(kind.conn, lst="past_window"), a["totals"]["past_window"]


def test_the_835s_line_of_two_units_ema_posted_on_two_of_its_lines_stays_its_own_line(kind):
    """Blue Cross's 835 denied two units of 11102 on claim ZZ00T0691C001 and EMA posted that check on the line of two of its
    claims (681 and 682, the same patient, date and code), writing each off; claim 682's own item lists its line. Two of
    EMA's lines are two services: neither is ever dropped for the 835's line, which stays its own line of both units, as
    before the write-off's lines were counted with the 835's (each unit counted twice, by the 835's line and by one of
    EMA's: the catalog's AW9a leftover)."""
    c = kind.conn
    usual(c, code="11102", paid=100, charge=200, **BC)
    lk = remit(c, "2026-03-20", "ZZ00T0691C001", [("11102", 200, 0, [("CO", "97", 200)], "2026-03-02"),
                                                  ("11102", 200, 0, [("CO", "97", 200)], "2026-03-02")], **BC)
    c.execute("""UPDATE claims SET patient_last = 'TESTPATIENT', patient_first = 'ALPHA'
                 WHERE claim_key = (SELECT claim_key FROM lines WHERE line_key = ?)""", (lk[0],))
    tk = c.execute("SELECT transaction_key FROM lines WHERE line_key = ?", (lk[0],)).fetchone()[0]
    for n in (681, 682):
        written_off(c, n, code="11102", payer=BC_EMA, reasons=(("CO", "97", "bundling"),), charges=20000, written=20000)
        posted(c, n, tk)
    bill_item(c, 682, POSTED)
    _a, got = every_list(kind)
    k682 = "ZZ00T0682|2026-03-02|11102"
    assert got == {"gap": [(K681, CAT, 10000, None), (K691, "denial_in_window", 20000, None)],
                   "listed": [(k682, CAT, 10000, f"{682:024d}")], "held": []}, got


def test_a_gap_of_one_service_under_two_bills_is_the_same_line_under_either_bill(kind, monkeypatch):
    """Week by week, the line that counts one service under two bills can change bills (the gap counts it when only one
    rule's reading finds one): it is still the same line, never a new gap, and a rerun that finds it under the other bill
    never mails the week's alert again."""
    monkeypatch.delenv("REMITWATCH_TZ", raising=False)
    c = kind.conn
    two_bills(c)
    bill_item(c, 691, "2026-03-20")                                   # bill 691's item in Work now holds both
    a, got = every_list(kind, "2026-05-03")
    assert not got["gap"] and got["listed"] == [(K681, CAT, 10000, F691)]
    # the next week, RemitWatch closed bill 691's item and bill 681's is in Work now: only the write-off's reading finds it
    set_item(kind.conn, F691, **CLOSED_BY_US)
    bill_item(kind.conn, 681, POSTED)
    a, got = every_list(kind, "2026-05-05")
    assert got["gap"] == [(K691, "denial_in_window", 10000, F691)] and not got["listed"], got
    assert a["new_gaps_n"] == 1 and a["mail_gaps"] == "2026-05-05-weekly"
    # the next day, a run on demand: RemitWatch closed bill 681's item too: the write-off line counts the same gap, new
    # against last week's, already mailed this week
    set_item(kind.conn, F681, **CLOSED_BY_US)
    b, got = every_list(kind, "2026-05-06", "demand")
    assert got["gap"] == [(K681, CAT, 10000, F681)], got
    assert b["new_gaps_n"] == 1 and b["mail_gaps"] == "2026-05-05-weekly", b["mail_gaps"]
    # the week after, bill 681's item is back in Work now: the 835's line counts it again, the same gap as last week's
    set_item(kind.conn, F681, status="open", auto_note=None, work_state="work_now")
    w, got = every_list(kind, "2026-05-11")
    assert got["gap"] == [(K691, "denial_in_window", 10000, F691)], got
    assert w["new_gaps_n"] == 0 and not w["new_big_gaps"] and [x["new"] for x in gaps(kind.conn)] == [0]


# ------------------------------------------------------------------------------------------------ the world, end to end
@pytest.mark.parametrize("same_patient", [True, False], ids=["same_patient", "another_patient"])
def test_a_line_whose_ar_names_another_claim_id_than_the_835_is_held_by_that_835s_item(kstore, ledger, tmp_path, same_patient):
    """The real run: EMA claim 1's A/R names claim ZZ00T0001C001, but the 835 EMA posted on it (its check, its $0 for 11102
    written off at posting) answered claim ZZ00T0009C001; detection lists the denial under that bill. The audit's line for
    EMA's claim is listed by that item, never a gap with no item. Were the 835's claim another patient's (EMA posted the
    check on the wrong claim), that patient's item never holds it."""
    svc = D(2026, 3, 2)
    s = svc.isoformat()
    history(kstore, {"11102": (200, 100), "17000": (120, 65)})
    who = {} if same_patient else {"last": "SAMPLE", "first": "BRAVO"}
    remit_835(kstore, trace=F.check_no(1), paid_on=POSTED,
              claims=[{"pcn": F.claim_id(9), **who, "lines": [(s, "17000", 120, 65, [("CO", "45", 55)]),
                                                              (s, "11102", 200, 0, [("CO", "97", 200)])]}])
    rows = [charge(F.link_no(1), cpt="17000", amount=120), charge(F.link_no(1), cpt="11102", amount=200),
            pay(F.link_no(1), F.check_no(1), 65, cpt="17000"), adj(F.link_no(1), "CO-45", 55, cpt="17000", contractual=True),
            pay(F.link_no(1), F.check_no(1), 0, cpt="11102"), adj(F.link_no(1), "CO-97", 200, cpt="11102"), later_charge()]
    ar = [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), status="Denied", denial=200, current=0, aging=D(2026, 4, 25), svc=svc,
                   cpt="11102")]
    load(kstore, ledger, tmp_path, rows, ar)
    run(kstore, today=TODAY)
    f = [x for x in items(kstore) if x["procedure_code"] == "11102"]
    assert [(x["signal"], x["patient_control_number"], x["work_state"]) for x in f] == [("PROCEDURE_BUNDLED", F.claim_id(9), "work_now")]
    sc.self_audit(kstore.conn, today=TODAY, force=True, why="world")
    mine = [(lst, x["finding_id"]) for lst in ("gap", "listed") for x in sc.audit_lists(kstore.conn, lst, limit=10_000)
            if x["category"] == CAT and x["key"] == "ZZ00T0001|2026-03-02|11102"]
    assert mine == ([("listed", f[0]["finding_id"])] if same_patient else [("gap", None)])


# ============================================================================== AW2: the window runs from the payer's remittance
MCP = dict(payer=MC, payer_id="MC001")


def test_an_automatic_write_off_is_dated_by_the_835_ema_posted_it_from(kind):
    """Medicare's 835 of Jan 5 denied 17003 (CO-97); EMA posted it on Jan 25 (a 20-day lag) and wrote the denial off. The
    payer's window runs from its remittance, as detection dates its item: Medicare's 120 days from the 835 (May 10), never from
    EMA's posting (May 30), when the check EMA posted that day is matched exactly to an 835 that answered the service: the
    line's own (bill 701), or the same patient's under the bill of another claim id (bill 704). EMA's posting dates the line
    when the 835 matched to the check has no line of the service (bill 702), when EMA's check is one no 835 carries (bill
    703), when the 835's line is another patient's (bill 705), or when EMA posted the check on another day than the first
    denial (bill 706). Of two 835s of the payer that denied EMA posted that day (bill 707: Jan 5, then Jan 12 again), the
    newer dates it, as the denial rule dates a service by its newest answer; a supplement's 835 of Jan 20 posted beside
    Medicare's of Jan 5 (bill 708, Medicare's denial) never dates it. Where no reason names the payer that denied (bill
    709), the 835 EMA posted that day dates it. On May 20 the lines dated by the 835 of Jan 5 are past their window, the
    others still counted."""
    c = kind.conn
    usual(c, code="17003", paid=6, charge=30, **MCP)
    tk = {701: answered(c, 701, svc="2025-12-15", code="17003", charge=30, day="2026-01-05", payer=MCP),
          702: answered(c, 712, svc="2025-12-15", code="17000", charge=30, day="2026-01-05", payer=MCP),
          704: answered(c, 714, svc="2025-12-15", code="17003", charge=30, day="2026-01-05", payer=MCP),
          705: answered(c, 715, svc="2025-12-15", code="17003", charge=30, day="2026-01-05", payer=MCP, last="SAMPLE", first="BRAVO"),
          706: answered(c, 706, svc="2025-12-15", code="17003", charge=30, day="2026-01-05", payer=MCP)}
    sup = dict(payer="SUPPLEMENT TEST PLAN", payer_id="SP001")
    tk[709] = answered(c, 709, svc="2025-12-15", code="17003", charge=30, day="2026-01-05", payer=MCP)
    for n in range(701, 710):
        written_off(c, n, svc="2025-12-15", code="17003", group="Medicare (other)", kind="medicare", payer=MC_EMA, charges=3000,
                    written=3000, posted="2026-01-25", reasons=(("CO", "97", "bundling", "" if n == 709 else MC_EMA, 3000, "2026-01-25"),))
        if n not in (707, 708):
            posted(c, n, tk.get(n), svc="2025-12-15", code="17003", day="2026-01-26" if n == 706 else "2026-01-25", payer=MC_EMA)
    for n, day, check, who, status, by in ((707, "2026-01-12", "880000002", MCP, "1", MC_EMA),
                                           (707, "2026-01-05", "880000003", MCP, "1", MC_EMA),
                                           (708, "2026-01-05", "880000004", MCP, "1", MC_EMA),
                                           (708, "2026-01-20", "880000005", sup, "2", "Supplement Test Plan")):
        posted(c, n, answered(c, n, svc="2025-12-15", code="17003", charge=30, day=day, payer=who, status=status), svc="2025-12-15",
               code="17003", day="2026-01-25", check=check, payer=by)
    key = {n: f"ZZ00T{n:04d}|2025-12-15|17003" for n in range(701, 710)}
    day = {701: "2026-05-10", 704: "2026-05-10", 707: "2026-05-17", 708: "2026-05-10", 709: "2026-05-10"}
    assert rows_of(kind) == sorted((key[n], 600, "Medicare (other)", day.get(n, "2026-05-30")) for n in range(701, 710))
    assert [k for k, *_r in rows_of(kind, "2026-05-20")] == [key[n] for n in (702, 703, 705, 706)]


def test_a_line_the_835_denied_is_past_its_window_when_detection_lets_its_item_expire(kstore, ledger, tmp_path):
    """The real run: Medicare's 835 of Jan 5 denied 17003 CO-97; EMA posted it on Jan 25 and wrote it off. On May 3 the line
    is listed, dated as detection dates its item (May 10). On May 20 the appeal's day is over, but Medicare still adds a modifier the line
    lacked until a year after its answer (42 CFR 405.980: states.medicare_reopening), so the item stays Work now and the line is on the list
    until that day, not past its window. After it detection's item has expired and the line is past its window, never a gap with an expired
    item."""
    svc = D(2025, 12, 15)
    s = svc.isoformat()
    history(kstore, {"17000": (120, 65), "17003": (30, 6), "99213": (150, 90)}, payer=MC, svc="2025-11-03", paid_on="2025-11-20")
    remit_835(kstore, trace=F.check_no(1), paid_on="2026-01-05", payer=MC,
              claims=[{"pcn": F.claim_id(1), "lines": [(s, "17000", 120, 65, [("CO", "45", 55)]),
                                                       (s, "17003", 30, 0, [("CO", "97", 30)])]}])
    mp, post = P["medicare"], D(2026, 1, 25)
    rows = [charge(F.link_no(1), cpt="17000", amount=120, svc=svc, primary=mp),
            charge(F.link_no(1), cpt="17003", amount=30, svc=svc, primary=mp),
            pay(F.link_no(1), F.check_no(1), 65, cpt="17000", svc=svc, posted=post, payer=mp, primary=mp),
            adj(F.link_no(1), "CO-45", 55, cpt="17000", svc=svc, posted=post, contractual=True, payer=mp, primary=mp),
            pay(F.link_no(1), F.check_no(1), 0, cpt="17003", svc=svc, posted=post, payer=mp, primary=mp),
            adj(F.link_no(1), "CO-97", 30, cpt="17003", svc=svc, posted=post, payer=mp, primary=mp),
            later_charge(posted=D(2026, 5, 20), svc=D(2026, 5, 10))]
    load(kstore, ledger, tmp_path, rows)
    run(kstore, today=TODAY)
    f = [x for x in items(kstore) if x["procedure_code"] == "17003"]
    assert [(x["work_state"], x["appeal_deadline"]) for x in f] == [("work_now", "2026-05-10")]
    sc.self_audit(kstore.conn, today=TODAY, force=True, why="world")
    mine = lambda lst: [(x["category"], x["deadline"]) for x in sc.audit_lists(kstore.conn, lst, limit=10_000)  # noqa: E731
                        if x["key"].endswith("|2025-12-15|17003")]
    assert mine("listed") == [(CAT, "2026-05-10")] and not mine("gap")
    run(kstore, today="2026-05-20")
    assert [(x["state_rule"], x["closes_on"]) for x in items(kstore) if x["procedure_code"] == "17003"] == [("open_late", "2027-01-05")]
    sc.self_audit(kstore.conn, today="2026-05-20", force=True, why="world")
    assert mine("listed") == [(CAT, "2027-01-05")] and not mine("gap") and not mine("past_window")
    run(kstore, today="2027-01-20")
    assert [x["state_rule"] for x in items(kstore) if x["procedure_code"] == "17003"] == ["expired"]
    got = sc.self_audit(kstore.conn, today="2027-01-20", force=True, why="world")
    assert not mine("gap") and not mine("listed")
    assert got["totals"]["past_window"]["n"] == 1       # (the list itself names what closed in the last 90 days)


# ============================================================================== AW10: a claim EMA voided with its charge kept
def test_a_write_off_on_a_claim_ema_voided_with_its_charge_kept_is_counted_apart_never_a_gap(kind):
    """EMA's newest status for claim 721's line says voided while its charge stays on the line (EMA contradicting itself: a
    claim voided by mistake and never sent again is money, a void whose charge was never reversed is none). No item lists
    it (detection's C5 leaves voided lines out): it is counted apart in the denials row, with its usual payment, never a gap
    with no item and never dropped; with no usual payment on file (bill 722, an 11104), with its charge. An item that lists
    such a line still lists it (bill 723); a service one of whose EMA claims is voided and another is not still counts
    (bill 724); and a voided line past its window is counted past its window as before (bill 725)."""
    c = kind.conn
    usual(c, code="11102", paid=100, charge=200, **BC)
    for n, code in ((721, "11102"), (722, "11104"), (723, "11102"), (724, "11102")):
        written_off(c, n, code=code, reasons=(("CO", "18", "duplicate"),), charges=20000, written=20000, status_class="void")
    written_off(c, 7240, bill="ZZ00T0724", code="11102", reasons=(("CO", "18", "duplicate"),), charges=20000, written=20000)
    written_off(c, 725, svc="2025-06-02", code="11102", group="Medicare (other)", kind="medicare", payer=MC_EMA, posted="2025-06-20",
                reasons=(("CO", "18", "duplicate"),), charges=20000, written=20000, status_class="void")
    add_item(c, f"{723:024d}", signal="DENIED_DUPLICATE_UNPAID", patient_control_number="ZZ00T0723C001", procedure_code="11102",
             payer_group="Anthem / BCBS", payer_name="BLUE CROSS TEST")
    kind.reopen()
    a = audit(kind.conn, TODAY)
    lists = {lst: [(x["key"], x["cents"]) for x in gaps(kind.conn, lst=lst) if x["category"] == CAT] for lst in ("gap", "listed")}
    assert lists == {"gap": [("ZZ00T0724|2026-03-02|11102", 10000)], "listed": [("ZZ00T0723|2026-03-02|11102", 10000)]}
    d = a["rows"]["denials"]
    assert (d["voided_n"], d["voided_cents"], d["voided_charge_cents"]) == (2, 10000, 20000)
    assert (a["past_window"]["denials"]["n"], a["past_window"]["denials"]["unsized_n"]) == (1, 1)
    words = " ".join(next(x for x in sc.money_table(kind.conn, TODAY)["latest"]["rows"] if x["key"] == "denials")["notes"])
    assert ("2 lines written off on claims EMA shows as voided while the charge stays on the line (about $100 at the usual "
            "payment, and $200 charged on lines with none): no item lists them.") in words


@pytest.mark.parametrize("with_835", [False, True], ids=["ema_only", "with_835"])
def test_a_claim_ema_voided_with_its_charge_left_on_is_counted_apart_or_listed(kstore, ledger, tmp_path, with_835):
    """The real run: EMA claim 3's 11102 was denied CO-18 at its first answer (Mar 28) and written off; on Apr 2 the claim's
    status became Inactive/Voided, its charge left on the line. With no 835 (a paper answer) detection lists nothing (C5
    leaves voids out): the audit counts it apart, never a gap with no item. With the 835 on file, detection's 835 rule lists
    it, void or not, and the audit sees it listed."""
    svc = D(2026, 3, 2)
    s = svc.isoformat()
    history(kstore, {"11102": (200, 100)})
    chk = F.check_no(3) if with_835 else "PAPER-3"
    if with_835:
        remit_835(kstore, trace=chk, paid_on="2026-03-26", claims=[{"pcn": F.claim_id(3), "lines": [(s, "11102", 200, 0, [("CO", "18", 200)])]}])
    rows = [charge(F.link_no(3), cpt="11102", amount=200, svc=svc),
            pay(F.link_no(3), chk, 0, cpt="11102", svc=svc, posted=D(2026, 3, 28)),
            adj(F.link_no(3), "CO-18", 200, cpt="11102", svc=svc, posted=D(2026, 3, 28)),
            F.production_row(link=F.link_no(3), cpt="11102", charges=0, svc=svc, posted=D(2026, 4, 2), status="Inactive/Voided"),
            later_charge()]
    load(kstore, ledger, tmp_path, rows)
    run(kstore, today=TODAY)
    s_ = sc.self_audit(kstore.conn, today=TODAY, force=True, why="world")
    mine = {lst: [x["finding_id"] for x in sc.audit_lists(kstore.conn, lst, limit=10_000)
                  if x["category"] == CAT and x["key"].endswith("|2026-03-02|11102")] for lst in ("gap", "listed")}
    d = s_["rows"]["denials"]
    if with_835:
        f = [x for x in items(kstore) if x["procedure_code"] == "11102"]
        assert [x["signal"] for x in f] == ["DENIED_DUPLICATE_UNPAID"]
        assert mine == {"gap": [], "listed": [f[0]["finding_id"]]} and d["voided_n"] == 0
    else:
        assert mine == {"gap": [], "listed": []} and (d["voided_n"], d["voided_cents"]) == (1, 10000)
