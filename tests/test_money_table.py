"""
Money on the table (plans/HANDOFF.md, plan step 3a): the weekly self-audit's dollars by kind of money (the rows of
selfcheck.CATEGORY_ROWS), what the lists hold of them, what a person decided and what has no item, week by week (one entry
per ISO week), with the blind dollars and safe mode beside them; the one reader (selfcheck.money_table) and every place that
shows it (Results' panel, Today's line, the Data tab, the weekly email, the lists behind each figure), on both hosts.

Invented data only: made-up claim ids, payers and amounts (tests/test_selfcheck.py's builders). Every rule test runs on the
server's file store, the compact store of the serverless host and that store's image opened again.
"""
from __future__ import annotations

import datetime as dt
import gzip
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import ema_reports as er  # noqa: E402
from remitwatch import results  # noqa: E402
from remitwatch import selfcheck as sc  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.test_selfcheck import CAN_SERIALIZE, TODAY, Kind, add_item, remit  # noqa: E402

REAL_AUDIT_DUE = sc.audit_due          # taken before the Vercel box fixture turns the audit off
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SVC = "2026-09-20"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    for k in ("VERCEL", "VERCEL_ENV", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_PAYER_ALIASES", "REMITWATCH_EMA_LEDGER",
              "REMITWATCH_TODAY", "REMITWATCH_MEMORY_BUDGET_MB", "REMITWATCH_MAX_SECONDS", "REMITWATCH_CYCLE_BUDGET_SECONDS",
              "REMITWATCH_STALE_DAYS", "REMITWATCH_AUDIT_WASTED_ITEMS", "REMITWATCH_STATE_DIR", "DROPBOX_APP_KEY",
              "DROPBOX_APP_SECRET", "DROPBOX_REFRESH_TOKEN", "SMTP_HOST", "REPORT_TO", "ALERT_WEBHOOK_URL", "TRIZETTO_SFTP_USER",
              "SRFAX_ACCESS_ID", "CRON_SECRET"):
        monkeypatch.delenv(k, raising=False)
    sc._GROUPS.clear()


@pytest.fixture(params=["file", "compact", "image"])
def kind(request, tmp_path):
    if request.param == "image" and not CAN_SERIALIZE:
        pytest.skip("this SQLite build cannot serialize a store image")
    k = Kind(request.param, tmp_path)
    yield k
    k.store.close()


# ------------------------------------------------------------------------------------------------------------ the world
def usual(c) -> None:
    """The payer's usual amount for 99213 is $90 (four paid lines, before Production's span)."""
    for i in range(4):
        remit(c, "2026-02-05", f"ZZ00T{400 + i:04d}C001", [("99213", 150, 90, [("CO", "45", 60)], "2026-02-01")])


def denial(c, n: int, svc: str = SVC, paid_on: str = "2026-10-01", charge: float = 150) -> str:
    """A 99213 the payer denied outright (CO-197), worth the usual $90."""
    return remit(c, paid_on, f"ZZ00T{n:04d}C001", [("99213", charge, 0, [("CO", "197", charge)], svc)])[0]


def ema_check(c, check: str, first: str, last: str, trace_key: str | None = None, cents: int = 0) -> None:
    """A check EMA posted (its Production report): its first and last posting, and the 835 payment it was matched to."""
    c.execute("INSERT INTO ema_checks (check_no, payer, first_posted, last_posted, trace_key, ins_paid) VALUES (?,?,?,?,?,?)",
              (check, "Testcare Health", first, last, trace_key, cents))
    c.commit()


def tk_of(c, line_key: str) -> str:
    return c.execute("SELECT transaction_key FROM lines WHERE line_key = ?", (line_key,)).fetchone()[0]


def world(c) -> None:
    """Every state of the money in one store. Denials of $90: one with no item, one an item lists, one a person let go. A
    99214 paid $110 where the payer's own rate is $120 ($10 short; EMA posted that payment). An 835 payment of $50 EMA never
    posted. Production covers postings from Jun 1 to Nov 20, 2026: the paid lines of February are before it."""
    usual(c)
    denial(c, 1)
    lk2 = denial(c, 2)
    add_item(c, "F-listed", line_key=lk2, patient_control_number="ZZ00T0002C001", service_date=SVC, payment_date="2026-10-01",
             shortfall_cents=5000)
    lk3 = denial(c, 3)
    add_item(c, "F-held", line_key=lk3, patient_control_number="ZZ00T0003C001", service_date=SVC, payment_date="2026-10-01",
             status="dismissed", work_state="accepted")
    remit(c, "2026-02-05", "ZZ00T0500C001", [("99214", 200, 120, [("CO", "45", 80)], "2026-02-01")] * 20)
    short = remit(c, "2026-10-01", "ZZ00T0005C001", [("99214", 200, 110, [("CO", "45", 90)], SVC)])[0]
    remit(c, "2026-10-01", "ZZ00T0006C001", [("99212", 80, 50, [("CO", "45", 30)], SVC)])
    ema_check(c, "CHK-A", "2026-06-01", "2026-06-01")
    ema_check(c, "CHK-B", "2026-10-05", "2026-11-20", trace_key=tk_of(c, short), cents=11000)


def audit(c, today: str = TODAY, why: str = "weekly") -> dict:
    return sc.self_audit(c, today=today, force=True, why=why)


# ============================================================================================= 1. dollars by row
def test_the_self_audit_counts_listed_decided_and_missing_dollars_by_row(kind):
    world(kind.conn)
    kind.reopen()
    a = audit(kind.conn)
    rows = a["rows"]
    assert set(rows) == {r["key"] for r in sc.CATEGORY_ROWS}
    d = rows["denials"]
    assert (d["listed_n"], d["listed_cents"], d["held_n"], d["held_cents"], d["gap_n"], d["gap_cents"]) == (1, 9000, 1, 9000, 1, 9000)
    assert d["share_cents"] == 0.5 and d["share_n"] == 0.5 and d["kind"] == "collect" and d["has_rule"] is True
    s = rows["short_payments"]
    assert (s["listed_n"], s["gap_n"], s["gap_cents"], s["share_cents"]) == (0, 1, 1000, 0.0)
    p = rows["not_posted"]
    assert (p["kind"], p["gap_n"], p["gap_cents"]) == ("post", 1, 5000)
    # takebacks, credits and fees have their money rules (plan step 3c) and nothing to count here; the owner's line has none
    for key in ("takebacks", "credits", "fees", "owner"):
        assert rows[key]["has_rule"] is (key != "owner") and rows[key]["listed_n"] == rows[key]["gap_n"] == 0, key
    assert rows["never_answered"]["has_rule"] is True and rows["never_answered"]["share_cents"] is None   # nothing either side
    t = a["totals"]
    # money on the table: what the lists hold and what no item works, of the money to collect and to post; what a person
    # decided is beside it, never in the share
    assert (t["on_table_cents"], t["listed_cents"], t["gap_cents"], t["held_cents"]) == (24000, 9000, 15000, 9000)
    assert (t["on_table_n"], t["listed_n"], t["gap_n"], t["held_n"]) == (4, 1, 3, 1)
    assert t["share_cents"] == 0.375 and t["share_n"] == 0.25
    assert t["by_kind"]["collect"]["on_table_cents"] == 19000 and t["by_kind"]["post"]["on_table_cents"] == 5000
    assert t["beside"] == {"owed_back_cents": 0, "withheld_cents": 0, "moved_n": 0, "moved_cents": 0}
    assert a["week"] == "2026-W47" and a["audit_version"] == sc.AUDIT_VERSION == "17"
    # the counts by category and the coverage read as before
    assert a["covered_by_category"]["denial_in_window"] == {"lines": 3, "listed": 1, "reason": 1, "unseen": 0, "gap": 1}
    assert a["covered_by_category"]["short_vs_payer_rate"] == {"lines": 1, "listed": 0, "reason": 0, "unseen": 0, "gap": 1}
    assert a["covered_by_category"]["era_payment_not_posted"] == {"lines": 1, "listed": 0, "reason": 0, "unseen": 0, "gap": 1}
    cov = a["coverage"]
    assert (cov["lines"], cov["listed"], cov["held_by_reason"], cov["missed"], cov["missed_cents"], cov["share"]) == (5, 1, 1, 3, 15000, 0.25)
    au = sc.meta_get(kind.conn, sc.K_AUDIT)
    assert au["rows"] == rows and au["totals"] == t and au["week"] == "2026-W47" and au["latest"]["rows"] == rows


def test_every_category_has_one_row_and_an_unknown_one_is_other(kind, monkeypatch):
    keys = [r["key"] for r in sc.CATEGORY_ROWS]
    assert len(keys) == len(set(keys)) and keys[-1] == "other"
    named = [c for r in sc.CATEGORY_ROWS for c in r["audit"]]
    # every line's category has a row; the money EMA posted under the same check to other lines is a row of counts only
    # (era_payment_posted_elsewhere: never a line)
    assert len(named) == len(set(named)) and set(sc.CATEGORY_ORDER) | {"era_payment_posted_elsewhere"} == set(sc.ROW_OF) == set(named)
    assert {r["kind"] for r in sc.CATEGORY_ROWS} == {"collect", "post", "owed_back", "withheld", "move"}
    assert sc.row_of("denial_in_window") == "denials" and sc.row_of("invented_kind") == "other" and sc.row_of(None) == "other"
    world(kind.conn)
    kind.reopen()
    real = sc._cov_short_pay

    def with_a_new_rule(facts, idx):
        return real(facts, idx) + [{"key": f"ZZ00T0009|{SVC}|99213", "category": "invented_kind", "reason": "invented",
                                    "payer_group": "Testcare Health", "month": SVC[:7], "cents": 4200, "deadline": "2027-01-01",
                                    "held": None}]
    monkeypatch.setattr(sc, "_cov_short_pay", with_a_new_rule)
    a = audit(kind.conn)
    o = a["rows"]["other"]
    assert (o["gap_n"], o["gap_cents"], o["has_rule"]) == (1, 4200, True)        # shown, never dropped
    assert a["totals"]["on_table_cents"] == 24000 + 4200
    assert [g["category"] for g in sc.audit_lists(kind.conn, "gap", row="other")] == ["invented_kind"]


def test_the_owners_line_part_is_counted(kind):
    c = kind.conn
    usual(c)
    denial(c, 7)
    add_item(c, "F-own", signal="CONTRACT_RATE_GAP", category="underpayment", patient_control_number="ZZ00T0007C001",
             service_date=SVC, payment_date="2026-10-01")
    denial(c, 8)                                    # the owner's item and a biller's item on the same service: not the owner's alone
    add_item(c, "F-own2", signal="CONTRACT_RATE_GAP", category="underpayment", patient_control_number="ZZ00T0008C001",
             service_date=SVC, payment_date="2026-10-01")
    add_item(c, "F-den", patient_control_number="ZZ00T0008C001", service_date=SVC, payment_date="2026-10-01")
    kind.reopen()
    a = audit(kind.conn)
    d = a["rows"]["denials"]
    assert (d["listed_n"], d["listed_cents"], d["listed_owner_n"], d["listed_owner_cents"]) == (2, 18000, 1, 9000)
    assert a["totals"]["listed_owner_cents"] == 9000
    by = {x["key"].split("|")[0]: x["finding_id"] for x in sc.audit_lists(kind.conn, "listed", row="denials")}
    assert by == {"ZZ00T0007": "F-own", "ZZ00T0008": "F-den"}          # the lowest id among the items that list it
    assert "on the owner's line" in " ".join(sc.money_table(kind.conn, TODAY)["words"]["lines"])


# ============================================================================================= 2. week by week
def _weeks(c) -> list[dict]:
    return sc.meta_get(c, sc.K_AUDIT)["weeks"]


def test_one_entry_per_iso_week(kind):
    c = kind.conn
    usual(c)
    audit(c, "2026-11-16")
    denial(c, 1)                                    # a gap found between the weekly audit and a by-hand one
    audit(c, "2026-11-18", "by hand")
    w = _weeks(c)
    assert [x["week"] for x in w] == ["2026-W47"]
    assert (w[0]["today"], w[0]["why"], w[0]["gaps_n"], w[0]["on_table_cents"]) == ("2026-11-18", "by hand", 1, 9000)
    assert w[0]["rows"]["denials"]["gap_cents"] == 9000 and w[0]["audit_id"] == "2026-11-18-by hand"
    audit(c, "2026-11-23")
    assert [x["week"] for x in _weeks(c)] == ["2026-W47", "2026-W48"]
    assert c.execute("SELECT COUNT(*) FROM selfcheck_audits").fetchone()[0] == 3      # every audit stays in the history
    # the year's end: Dec 28, 2026 and Jan 1, 2027 are one ISO week (2026-W53); a leap day is in its own week
    audit(c, "2026-12-28")
    audit(c, "2027-01-01")
    assert [x["week"] for x in _weeks(c)][-1:] == ["2026-W53"] and _weeks(c)[-1]["today"] == "2027-01-01"
    assert sc._week_of("2028-02-29") == "2028-W09"


def test_twenty_six_weeks_are_kept_by_iso_week_and_a_missed_week_stays_a_hole(kind):
    c = kind.conn
    usual(c)
    days = [(dt.date(2026, 5, 4) + dt.timedelta(weeks=i)).isoformat() for i in range(27)]
    for d in days:
        if d != "2026-08-10":                       # a week with no audit
            audit(c, d)
    w = _weeks(c)
    assert len(w) == 25 and w[0]["today"] == days[1] and w[-1]["today"] == days[-1]
    assert "2026-W33" not in {x["week"] for x in w}
    t = sc.money_table(c, days[-1])
    assert len(t["weeks"]) == 26 and [x["week"] for x in t["weeks"]] == sorted(x["week"] for x in t["weeks"])
    hole = next(x for x in t["weeks"] if x["week"] == "2026-W33")
    assert hole == {"week": "2026-W33", "measured": False}
    assert c.execute("SELECT COUNT(*) FROM selfcheck_audits").fetchone()[0] == 26


def test_meta_in_the_old_shape_is_read_by_week_and_rebuilt_by_the_next_audit(kind):
    c = kind.conn
    usual(c)
    sc.ensure_tables(c)
    old = [("2026-11-16-weekly", "2026-11-16T12:00:00+00:00", "2026-11-16", "weekly", {"gaps_n": 1, "gaps_cents": 300}),
           ("2026-11-18-by hand", "2026-11-18T12:00:00+00:00", "2026-11-18", "by hand", {"gaps_n": 2, "gaps_cents": 500})]
    for aid, at, day, why, s in old:
        c.execute("INSERT INTO selfcheck_audits (audit_id, at, today, why, summary) VALUES (?,?,?,?,?)",
                  (aid, at, day, why, json.dumps(dict(s, audit_id=aid, today=day, at=at))))
    sc.meta_set(c, sc.K_AUDIT, {"latest": {"today": "2026-11-18", "gaps_n": 2, "gaps_cents": 500},
                                "weeks": [{"today": "2026-11-16", "gaps_n": 1, "gaps_cents": 300},
                                          {"today": "2026-11-18", "gaps_n": 2, "gaps_cents": 500}]})
    c.commit()
    t = sc.money_table(c, "2026-11-20")
    w47 = [x for x in t["weeks"] if x["week"] == "2026-W47"]
    assert len(w47) == 1 and w47[0]["today"] == "2026-11-18" and w47[0]["measured"] is True
    assert t["measured"] is False and "Not measured yet" in t["words"]["head"]       # no figure by kind before this build
    audit(c, "2026-11-23")
    w = _weeks(c)
    assert [(x["week"], x["today"]) for x in w] == [("2026-W47", "2026-11-18"), ("2026-W48", "2026-11-23")]
    assert w[0]["rows"] is None and w[0]["gaps_cents"] == 500 and w[1]["rows"]["denials"]["gap_n"] == 0


def test_new_gaps_are_counted_against_an_earlier_week(kind):
    c = kind.conn
    usual(c)
    denial(c, 9, svc="2026-09-10")                  # a gap W45 already had: never new after it
    audit(c, "2026-11-08")                          # W45
    denial(c, 1)
    kind.reopen()
    c = kind.conn
    a = audit(c, TODAY)                             # W47: the new gap
    assert a["new_gaps_n"] == 1 and a["alert"] and a["gaps_n"] == 2
    key = next(x["key"] for x in sc.alert_candidates(c, today=TODAY) if x["kind"] == "AUDIT_GAPS")
    # the same week again, by hand, four times: still counted against W45 (whose lists are kept for it beyond the newest
    # three audits), the alert stands with the same key
    for i in range(4):
        again = audit(c, TODAY, "by hand" if i % 2 else "on demand")
        assert again["new_gaps_n"] == 1 and again["alert"], (i, again["new_gaps_n"])
        cands = [x for x in sc.alert_candidates(c, today=TODAY) if x["kind"] == "AUDIT_GAPS"]
        assert [x["key"] for x in cands] == [key]
    assert sorted((x["key"][:9], x["new"]) for x in sc.audit_lists(c, "gap")) == [("ZZ00T0001", 1), ("ZZ00T0009", 0)]
    nxt = audit(c, "2026-11-29")                    # the next week: the gap is no longer new
    assert nxt["new_gaps_n"] == 0 and not nxt["alert"]


def test_the_matrix_counts_listed_line_dollars_only(kind):
    c = kind.conn
    usual(c)
    lk = denial(c, 2)
    add_item(c, "F-listed", line_key=lk, patient_control_number="ZZ00T0002C001", service_date=SVC, payment_date="2026-10-01",
             shortfall_cents=5000)
    kind.reopen()
    m = audit(kind.conn)["matrix"]["needs_work_listed"]
    # the line's own $90, never mixed with the Work now items' $50 shortfall (each said apart)
    assert m == {"n": 1, "cents": 9000, "lines": 1, "items": 1, "items_cents": 5000, "units": "lines"}


# ============================================================================================= 3. what it cannot see
def test_each_row_says_its_blind_dollars_and_safe_mode(kind):
    c = kind.conn
    world(c)
    sc.meta_set(c, sc.K_BLIND, {"at": "2026-11-21T09:00:00+00:00", "blind": True, "cents": 80000, "banner": "words",
                                "sources": [{"source": "835", "since": "2026-10-01", "days": 52, "cents": 50000, "text": "words"},
                                            {"source": "production", "since": "2026-10-15", "days": 38, "cents": 30000, "text": "w"},
                                            {"source": "ar", "since": "2026-11-01", "days": 21, "cents": 30000, "text": "w"}]})
    c.commit()
    kind.reopen()
    c = kind.conn
    a = audit(c)
    rows = a["rows"]
    assert rows["denials"]["blind"] == {"feeds": ["835", "production"], "cents": 80000, "since": "2026-10-01"}
    assert rows["short_payments"]["blind"]["cents"] == 50000 and rows["owner"]["blind"]["cents"] == 0
    assert a["totals"]["blind_cents"] == 80000                                  # blindness's own figure, once, never a sum of rows
    assert a["blind"] == {"cents": 80000, "at": "2026-11-21T09:00:00+00:00",
                          "sources": [{"source": "835", "since": "2026-10-01", "days": 52, "cents": 50000},
                                      {"source": "production", "since": "2026-10-15", "days": 38, "cents": 30000},
                                      {"source": "ar", "since": "2026-11-01", "days": 21, "cents": 30000}]}
    assert a["safe_mode"] == {"on": False, "since": None}
    sc.meta_set(c, sc.K_SAFE, {"on": True, "since": "2026-11-21T10:00:00+00:00", "text": "words"})
    c.commit()
    b = audit(c, why="by hand")
    assert b["safe_mode"] == {"on": True, "since": "2026-11-21T10:00:00+00:00"}
    assert _weeks(c)[-1]["safe_mode"] is True and _weeks(c)[-1]["blind_cents"] == 80000
    words = sc.money_table(c, TODAY)["words"]
    text = " ".join(words["lines"])
    assert "cannot check $800 (as read on Nov 21, 2026)" in text and "Safe mode was on when this ran" in text
    assert "no remittance since Oct 1, 2026" in text


def test_payments_too_recent_to_check_are_counted_not_dropped(kind):
    c = kind.conn
    usual(c)                                        # paid Feb 5: before Production's first posting
    ema_check(c, "CHK-A", "2026-03-01", "2026-11-20")
    recent = remit(c, "2026-11-10", "ZZ00T0011C001", [("99212", 80, 50, [("CO", "45", 30)], "2026-11-01")])[0]
    posted = remit(c, "2026-11-12", "ZZ00T0012C001", [("99212", 80, 40, [("CO", "45", 40)], "2026-11-01")])[0]
    ema_check(c, "CHK-C", "2026-11-14", "2026-11-14", trace_key=tk_of(c, posted))
    kind.reopen()
    a = audit(kind.conn)
    p = a["rows"]["not_posted"]
    # 10 days before EMA's newest posting: too recent to say EMA never posted it, so counted apart (with the four of
    # February, before Production's span), never a gap and never dropped; the one EMA posted is not counted
    assert (p["unchecked_n"], p["unchecked_cents"]) == (5, 5000 + 4 * 9000)
    assert p["gap_n"] == 0 and a["totals"]["unchecked_cents"] == 41000
    assert recent and not [g for g in sc.audit_lists(kind.conn, "gap") if g["key"].startswith("ZZ00T0011")]


# ============================================================================================= 4. the one reader
def test_money_table_says_what_it_counts_this_week(kind):
    world(kind.conn)
    kind.reopen()
    audit(kind.conn)
    t = sc.money_table(kind.conn, TODAY)
    assert t["measured"] is True and t["this_week"] is True and t["week"] == "2026-W47"
    lt = t["latest"]
    assert [r["key"] for r in lt["rows"]] == [r["key"] for r in sc.CATEGORY_ROWS]
    assert lt["totals"]["on_table_cents"] == 24000 and lt["totals"]["pct"] == 37 and lt["totals"]["pct_n"] == 25
    w = t["words"]
    assert w["head"] == ("Money on the table: $240 on 4 lines still needs work, by the weekly self-audit of Nov 22, 2026 "
                         "(services from Jan 1, 2025).")
    assert w["lines"][0] == "The lists hold $90 of it: 37% of the dollars, 25% of the lines. $150 on 3 lines has no item."
    assert "A person decided $90 on 1 line (let go, accepted or marked paid): not counted above." in w["lines"]
    assert w["today"] == "Money on the table: $240 by the self-audit of Nov 22: the lists hold 37% of it; $150 has no item yet."
    assert w["email"][0] == w["head"] and any(x.startswith("- Denials:") for x in w["email"])
    for x in [w["head"], w["today"]] + w["lines"] + w["email"]:
        assert "—" not in x and "_" not in x, x


def test_a_share_is_rounded_down_never_up():
    assert sc._share(9999, 10000) == 0.9999 and sc._share(19999, 20000) == 0.9999 and sc._share(0, 5) == 0.0
    assert sc._share(1, 0) is None and sc._pct_down(0.9999) == 99 and sc._pct_down(0.29) == 29 and sc._pct_down(None) is None


def test_money_table_says_not_measured_this_week(kind, monkeypatch):
    world(kind.conn)
    kind.reopen()
    audit(kind.conn, "2026-11-29")
    t = sc.money_table(kind.conn, "2026-12-07")
    assert t["measured"] is True and t["this_week"] is False and t["week"] == "2026-W50"
    assert len(t["weeks"]) == 26 and t["weeks"][-1] == {"week": "2026-W50", "measured": False}
    assert t["weeks"][-2] == {"week": "2026-W49", "measured": False} and t["weeks"][-3]["measured"] is True
    head = t["words"]["head"]
    assert head.startswith("Not measured this week.") and "The last one, of Nov 29, 2026, found $240 on the table." in head
    assert "by itself" in head and "Run the analysis now" not in head
    assert t["words"]["today"] == "Money on the table: not measured this week (the last self-audit, of Nov 29, found $240)."
    monkeypatch.setenv("REMITWATCH_MODE", "serverless")
    assert "in the run after someone presses Run the analysis now" in sc.money_table(kind.conn, "2026-12-07")["words"]["head"]


def test_money_table_on_an_empty_or_unreadable_store_never_raises(kind):
    c = kind.conn
    t = sc.money_table(c, TODAY)
    assert t["measured"] is False and t["latest"] is None and len(t["weeks"]) == 26
    assert t["words"]["head"] == "Not measured yet: the weekly self-audit has not run."
    assert t["words"]["today"] == "Money on the table: not measured yet (the weekly self-audit has not run)."
    for bad in ({"weeks": "x", "latest": [1, 2]}, "garbage", {"latest": {"rows": "x", "totals": 3}, "weeks": [1, None, {"x": 1}]},
                {"latest": {"today": "not a day", "rows": {"denials": "x"}, "totals": {"on_table_cents": "lots"}}}):
        sc.meta_set(c, sc.K_AUDIT, bad)
        got = sc.money_table(c, TODAY)
        assert len(got["weeks"]) == 26 and isinstance(got["words"]["head"], str), bad


# ============================================================================================= 5. the lists behind it
def test_the_figures_open_their_lists(kind):
    world(kind.conn)
    kind.reopen()
    c = kind.conn
    audit(c)
    assert [x["finding_id"] for x in sc.audit_lists(c, "listed", row="denials")] == ["F-listed"]
    assert [x["finding_id"] for x in sc.audit_lists(c, "held", row="denials")] == ["F-held"]
    assert [x["cents"] for x in sc.audit_lists(c, "gap", row="short_payments")] == [1000]
    assert sc.audit_lists(c, "listed", row="short_payments") == []
    with pytest.raises(ValueError):
        sc.audit_lists(c, "gap", row="invented")
    with pytest.raises(ValueError):
        sc.audit_lists(c, "junk")
    t = sc.money_table(c, TODAY)
    den = next(r for r in t["latest"]["rows"] if r["key"] == "denials")
    for lst, n in (("listed", den["listed_n"]), ("held", den["held_n"]), ("gap", den["gap_n"])):
        assert len(results.list_entries(c, f"audit:{lst}:denials", TODAY)) == n == 1, lst
    # [the item, its dollars, sized, its charge]: a line no usual payment sizes names its charge on its row (selfcheck.audit_entries)
    assert results.list_entries(c, "audit:listed:denials", TODAY) == [["F-listed", 9000, 1, 15000]]
    with pytest.raises(KeyError):
        results.list_entries(c, "audit:gap:invented", TODAY)
    got = results.list_rows(c, "audit:gap:denials", today=TODAY)
    row = got["items"][0]
    assert got["total"] == 1 and row["label"] == "Denials" and row["service_date"] == "2026-09" and row["cents"] == 9000
    assert row["procedure_code"] == "99213" and row["payer_group"] == "Testcare Health" and row["gap"] is True
    assert "claim_id" not in row and row["finding_id"] is None and "ZZ00T0001" not in json.dumps(got)
    assert row["holding"] == "No item works this line"
    assert results.list_rows(c, "audit:gap:denials", today=TODAY, show_phi=True)["items"][0]["claim_id"] == "ZZ00T0001"
    held = results.list_rows(c, "audit:held:denials", today=TODAY)["items"]
    assert [(x["finding_id"], x["listed"], x["cents"]) for x in held] == [("F-held", True, 9000)]
    csv_text = results.list_csv(c, "audit:gap:denials", today=TODAY)
    assert "ZZ00T0001" not in csv_text and "No item works this line" in csv_text and "90.00" in csv_text
    assert "ZZ00T0001" in results.list_csv(c, "audit:gap:denials", today=TODAY, show_phi=True)


def test_a_gap_remitwatch_closed_by_itself_opens_that_item(kind):
    c = kind.conn
    usual(c)
    lk = denial(c, 1)
    add_item(c, "F-closed", line_key=lk, patient_control_number="ZZ00T0001C001", service_date=SVC, payment_date="2026-10-01",
             status="resolved", work_state="done", auto_note="Paid on a later remittance",
             evidence={"paid_later": {"payment_date": "2026-10-20", "paid_cents": 9000, "trace": "T9"}})
    kind.reopen()
    audit(kind.conn)
    row = results.list_rows(kind.conn, "audit:gap:denials", today=TODAY)["items"][0]
    assert (row["finding_id"], row["listed"], row["holding"]) == ("F-closed", True, "RemitWatch closed its item by itself")
    assert [e["rule"] for e in row["events"]] == ["RemitWatch closed its item by itself"]


def test_the_listed_and_held_lists_keep_this_audit_only_and_gaps_keep_three(kind):
    c = kind.conn
    world(c)
    kind.reopen()
    c = kind.conn
    for day in ("2026-11-08", "2026-11-15", "2026-11-22", "2026-11-29"):
        audit(c, day)
    lists = dict(c.execute("SELECT list, COUNT(DISTINCT audit_id) FROM selfcheck_audit_items GROUP BY list").fetchall())
    assert lists == {"gap": 3, "listed": 1, "held": 1}


def test_the_dashboard_copy_shows_the_same_money_table(kind, tmp_path):
    from remitwatch import cloud
    world(kind.conn)
    kind.reopen()
    c = kind.conn
    audit(c)
    path = str(tmp_path / "serving.sqlite")
    cloud.build_serving(c, path)
    copy = sqlite3.connect(path)
    try:
        assert sc.money_table(copy, TODAY) == sc.money_table(c, TODAY)
        for lst in ("gap", "listed", "held", "wasted"):
            assert sc.audit_lists(copy, lst) == sc.audit_lists(c, lst), lst
        assert sc.audit_lists(copy, "gap") and sc.audit_lists(copy, "gap", row="not_posted") == sc.audit_lists(c, "gap", row="not_posted")
        assert results.list_rows(copy, "audit:gap:denials", today=TODAY) == results.list_rows(c, "audit:gap:denials", today=TODAY)
    finally:
        copy.close()


# ============================================================================================= 6. the routes, both hosts
def _pin_day(monkeypatch, day: str = TODAY) -> None:
    """The practice's day every page counts from (runtime._utc_now), so the audit of TODAY is this week's."""
    from remitwatch import runtime
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime.fromisoformat(day + "T17:00:00+00:00"))


@pytest.fixture
def server(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from remitwatch import actions, api
    k = Kind("file", tmp_path)
    actions.ensure_fax_tables(k.conn)
    world(k.conn)
    audit(k.conn)
    path = str(tmp_path / "s.sqlite")               # where Kind("file") keeps its store
    k.store.close()
    _pin_day(monkeypatch)
    monkeypatch.setattr(api, "DB_PATH", path)
    monkeypatch.setattr(api, "SHOW_PHI", False)
    return TestClient(api.app)


@pytest.fixture
def vercel(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from remitwatch import actions, api, cloud
    from remitwatch.state import LocalState
    k = Kind("compact", tmp_path)
    actions.ensure_fax_tables(k.conn)
    world(k.conn)
    audit(k.conn)
    root = tmp_path / "state"
    st = LocalState(str(root))
    cloud.save_serving(st, k.conn)
    k.store.close()
    _pin_day(monkeypatch)
    monkeypatch.setenv("REMITWATCH_MODE", "serverless")
    monkeypatch.setenv("REMITWATCH_STATE_DIR", str(root))
    monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    monkeypatch.setattr(api, "SHOW_PHI", False)
    return TestClient(api.app)


def _no_audit_on_the_page(monkeypatch):
    """A page reads the stored figures: it never runs the audit's rules itself (the copy holds only part of the store)."""
    def refuse(*a, **k):
        raise AssertionError("a page ran the self-audit")
    monkeypatch.setattr(sc, "_cov_all", refuse)
    monkeypatch.setattr(sc, "self_audit", refuse)


@pytest.mark.parametrize("host", ["server", "vercel"])
def test_the_routes_show_the_same_table_on_both_hosts(host, request, monkeypatch):
    tc = request.getfixturevalue(host)
    _no_audit_on_the_page(monkeypatch)
    page = tc.get("/api/results").json()
    t = page["table"]
    assert t["measured"] and t["this_week"] and t["latest"]["totals"]["on_table_cents"] == 24000, t
    assert t["words"]["head"].startswith("Money on the table: $240 on 4 lines")
    brief = tc.get("/api/brief").json()["money_table"]
    assert brief == {"text": t["words"]["today"], "on_table_cents": 24000, "share_cents": 0.375, "gap_cents": 15000,
                     "this_week": True}
    gap = tc.get("/api/ops/selfcheck/audit/gap", params={"row": "denials"}).json()
    assert [x["cents"] for x in gap["items"]] == [9000] and gap["row"] == "denials"
    assert [x["finding_id"] for x in tc.get("/api/ops/selfcheck/audit/listed", params={"row": "denials"}).json()["items"]] == ["F-listed"]
    assert len(tc.get("/api/ops/selfcheck/audit/gap").json()["items"]) == 3
    bad = tc.get("/api/ops/selfcheck/audit/gap", params={"row": "junk"})
    assert bad.status_code == 400 and bad.json()["detail"] == "That kind of money is not one the self-audit counts."
    assert tc.get("/api/ops/selfcheck/audit/nope").status_code == 422
    lst = tc.get("/api/results/list", params={"key": "audit:gap:denials"}).json()
    assert lst["total"] == 1 and lst["items"][0]["label"] == "Denials" and "ZZ00T0001" not in json.dumps(lst)
    held = tc.get("/api/results/list", params={"key": "audit:held:denials"}).json()
    assert [x["finding_id"] for x in held["items"]] == ["F-held"]
    csv_text = tc.get("/api/results/list.csv", params={"key": "audit:gap:short_payments"}).text
    assert "10.00" in csv_text and "ZZ00T0005" not in csv_text
    assert tc.get("/api/results/list", params={"key": "audit:gap:junk"}).status_code == 404
    panel = tc.get("/api/ops/selfcheck").json()
    assert any("on the table" in x for x in panel["lines"]), panel["lines"]


def test_a_page_that_cannot_read_the_table_says_so_and_the_rest_stands(server, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("invented")
    monkeypatch.setattr(sc, "money_table", broken)
    page = server.get("/api/results").json()
    assert page["table"] == {"error": "The money on the table could not be read just now."} and page["ready"] is not None
    assert server.get("/api/brief").json()["money_table"] is None


# ============================================================================================= 7. both cycles
def test_the_server_cycle_keeps_the_table_and_its_week(tmp_path, monkeypatch):
    from remitwatch import pipeline
    from tests.test_hooks import _db, _feed
    _pin_day(monkeypatch)
    db = _db(tmp_path)
    out = pipeline.run_cycle(db, sync=False, local=_feed(tmp_path), email=False, report=False, log=lambda *a: None)
    au = out["self_audit"]
    conn = sqlite3.connect(db)
    try:
        meta = sc.meta_get(conn, sc.K_AUDIT)
        assert set(meta["latest"]["rows"]) == {r["key"] for r in sc.CATEGORY_ROWS} and meta["week"] == "2026-W47"
        assert au["on_table_cents"] == meta["totals"]["on_table_cents"] and au["share_cents"] == meta["totals"]["share_cents"]
        assert [w["week"] for w in meta["weeks"]] == ["2026-W47"]
        assert sc.money_table(conn)["this_week"] is True
        # privacy: the summary, the weeks and the cycle's own figures hold counts, dollars and row keys only
        for blob in (json.dumps(meta), json.dumps(au)):
            assert "|" not in blob and not re.search(r"CB\d{5}", blob), blob[:300]
    finally:
        conn.close()


def test_on_vercel_the_tidy_run_audits_the_copy_carries_the_table_and_the_report_waits_for_it(tmp_path, monkeypatch):
    from remitwatch import cloud
    from tests.test_cloud import DATA, raw_conn, visits_with_downcodes, write_remits
    from tests.test_hook_review import _chain
    root, client, state = _box(tmp_path, monkeypatch)
    assert sc.audit_due is REAL_AUDIT_DUE           # the audit is the subject here: never turned off
    write_remits(root / DATA, visits_with_downcodes())
    runs = _chain(state, client)
    press, last = runs[0], runs[-1]
    # the press analysed and its weekly report waited for this week's audit, which the chain's tidy run made and then sent
    assert "detect" in press and press.get("report_waits") == "audit" and "report_emailed" not in press, press.get("report_waits")
    assert last["trigger"] == "tidy" and "self_audit" in last and {"on_table_cents", "share_cents"} <= set(last["self_audit"])
    assert "report_emailed" in last
    names = [m["name"] for m in state.list("reports")]
    assert len(names) == 1, names
    text = state.get(names[0]).decode()
    assert "## Money on the table" in text and "Not measured" not in text
    conn = raw_conn(state)
    try:
        t = sc.money_table(conn)
        assert t["this_week"] is True
        # privacy: the run's own figures (its status) and meta hold counts, dollars and row keys only, never a line's key
        for blob in (json.dumps(last["self_audit"]), json.dumps(sc.meta_get(conn, sc.K_AUDIT))):
            assert "|" not in blob, blob[:300]
        path = tmp_path / "copy.sqlite"
        path.write_bytes(gzip.decompress(state.get(cloud.SERVING)))
        copy = sqlite3.connect(str(path))
        try:
            assert sc.money_table(copy) == t and sc.audit_lists(copy, "gap") == sc.audit_lists(conn, "gap")
        finally:
            copy.close()
    finally:
        conn.close()


def _box(tmp_path, monkeypatch):
    """tests/test_cloud.py's box (a fake Dropbox with the state folder inside it), built here."""
    from remitwatch.state import DropboxState
    from tests.fakes import FakeDropbox
    from tests.test_cloud import DATA
    monkeypatch.setenv("REMITWATCH_TMP", str(tmp_path / "scratch"))
    monkeypatch.setenv("DROPBOX_ROOT_PATH", f"/{DATA}")
    root = tmp_path / "dbx"
    client = FakeDropbox(str(root))
    return root, client, DropboxState(client, "/RemitWatch-state")


# ============================================================================================= 8. the email
def test_the_weekly_email_says_the_figure_or_that_it_was_not_measured(kind, monkeypatch):
    from remitwatch import report
    world(kind.conn)
    kind.reopen()
    audit(kind.conn)
    lines = report.table_section(kind.store, TODAY)
    assert lines[0] == "## Money on the table" and lines[1].startswith("Money on the table: $240 on 4 lines")
    later = report.table_section(kind.store, "2026-12-07")
    assert later[1].startswith("Not measured this week.") and "Nov 22, 2026" in later[1]
    _pin_day(monkeypatch)
    assert "## Money on the table" in report.build_report(kind.store)


# ============================================================================================= 9. the pages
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
const out = {};
ctx.state.rsData = { table: data.now, labels: { states: {}, closures: {}, work: {}, signals: {} } };
out.now = ctx.rsTableHtml(data.now);
out.later = ctx.rsTableHtml(data.later);
out.empty = ctx.rsTableHtml(data.empty);
out.missing = ctx.rsTableHtml(null);
out.titles = ['audit:gap:denials', 'audit:listed:short_payments', 'audit:held:not_posted', 'audit:gap:other'].map(k => ctx.rsTitle(k));
out.today = ctx.tdTableHtml({ money_table: data.brief });
out.today_none = ctx.tdTableHtml({ money_table: null });
out.ops = ctx.opSelfcheckHtml({ checks: [], audit: data.audit, lines: [] });
console.log(JSON.stringify(out));
"""


@pytest.fixture
def page(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    k = Kind("compact", tmp_path)
    try:
        world(k.conn)
        audit(k.conn)
        now = sc.money_table(k.conn, TODAY)
        data = {"now": now, "later": sc.money_table(k.conn, "2026-12-07"), "audit": sc.meta_get(k.conn, sc.K_AUDIT),
                "brief": {"text": now["words"]["today"], "on_table_cents": 24000, "share_cents": 0.375, "gap_cents": 15000, "this_week": True}}
    finally:
        k.store.close()
    e = Kind("compact", tmp_path / "e")
    try:
        data["empty"] = sc.money_table(e.conn, TODAY)
    finally:
        e.store.close()
    (tmp_path / "data.json").write_text(json.dumps(data), encoding="utf-8")
    (tmp_path / "page.js").write_text(PAGE_JS, encoding="utf-8")
    res = subprocess.run([node, str(tmp_path / "page.js"), os.path.join(REPO, "remitwatch", "static"), str(tmp_path / "data.json")],
                         capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr[-3000:]
    return json.loads(res.stdout)


def test_the_results_panel_draws_one_row_per_kind_and_opens_each_list(page):
    html = page["now"]
    assert 'id="rs-table"' in html and "Money on the table: $240 on 4 lines" in html
    for r in sc.CATEGORY_ROWS:
        assert f'data-row="{r["key"]}"' in html, r["key"]
    for key in ("audit:listed:denials", "audit:held:denials", "audit:gap:denials", "audit:gap:short_payments", "audit:gap:not_posted"):
        assert f'data-key="{key}"' in html, key
    # every kind has its money rule now (takebacks, credits and fees: plan step 3c) but the owner's line, counted on Today
    assert "no money rule yet" not in html and "its list is counted on Today" in html
    assert 'title="Exactly $240.00"' in html and "37%" in html
    assert html.count('class="rs-week') == 26 and "not measured" in html
    assert "—" not in html


def test_the_panel_says_not_measured_this_week_and_never_measured(page):
    assert "Not measured this week." in page["later"] and "The last one, of Nov 22, 2026, found $240 on the table." in page["later"]
    assert "Not measured yet: the weekly self-audit has not run." in page["empty"]
    assert "could not be read" in page["missing"] and 'id="rs-table"' in page["missing"]


def test_every_audit_list_title_is_plain_words(page):
    assert page["titles"][0] == "Denials with no item, by the self-audit of Nov 22, 2026"
    assert page["titles"][1] == "Short payments on the lists, by the self-audit of Nov 22, 2026"
    assert page["titles"][2] == "Payments EMA never posted: a person decided, by the self-audit of Nov 22, 2026"
    for t in page["titles"]:
        assert t != "Items" and "_" not in t and "audit:" not in t, t


def test_today_and_the_data_tab_carry_the_line(page):
    assert "Money on the table: $240 by the self-audit of Nov 22" in page["today"] and "data-table-go" in page["today"]
    assert page["today_none"] == ""
    assert "$240 on the table, 37% of it on the lists (Results shows it by kind)" in page["ops"]
