"""A put-back takes back the report's own Sent, never a day of real work (findings.work_days, the scoreboard's Worked).

"Put it back on the list" (mistakes.apply_undo, and mistakes.relabel_older_put_backs, which detect.ensure_schema runs on
every store and copy for a put-back an older release saved) takes back the day the report's own Sent or Started line gave
the item's work days. Those days are a merged set: every run keeps every day it saw (detect.merge_work_days), from the A/R's
billing notes and follow-up dates, EMA's claim actions, a bill the payer or EMA shows sent again, the 837s, faxes and
statuses. A day a biller's EMA note gave the item stays a day of work when a report made that same day is put back.

Every patient, claim, payer, person and amount is invented (the builders of tests/test_results.py and tests/test_rv_g1_undo.py,
the helpers of tests/test_rv_e4_undo_work.py and tests/test_rv_e4_review_older_put_back.py). The store fixture of
tests/test_scoreboard_year.py runs each test on the server's file store and on the compact in-memory image a serverless run
holds.
"""
from __future__ import annotations

import json
import sqlite3

import pytest

from remitwatch import actions, cloud, detect, mistakes, results
from remitwatch.detect import Detector
from remitwatch.store import Store
from tests.test_results import _env, compact_store, denial  # noqa: F401  (_env: the practice in US Eastern time)
from tests.test_rv_e4_review_older_put_back import _put_back_as_saved_before_this_branch
from tests.test_rv_e4_undo_work import ONE, TWO, WEEK, _at, _worked
from tests.test_rv_g1_undo import kind  # noqa: F401  (the file store and the compact image, by name)
from tests.test_scoreboard_year import store  # noqa: F401  (the file store and the compact image)


def _days(c, fid: str) -> list[str]:
    raw = c.execute("SELECT work_days FROM findings WHERE finding_id=?", (fid,)).fetchone()[0]
    return [str(d)[:10] for d in json.loads(raw or "[]")]


@pytest.mark.parametrize("how", ["put_back_now", "older_put_back_relabeled"])
def test_a_put_back_keeps_a_day_of_work_an_ema_note_gave_the_item_that_day(store, how):
    """Biller Two worked F1 in EMA on Monday: a run read the A/R's billing note of that day and kept Monday among F1's work
    days (detect.merge_work_days keeps it: the A/R holds only a line's newest note, so a later pull no longer shows it).
    Biller One, seeing that note, reports F1 listed by mistake (Already worked, waiting on the payer) the same Monday, and
    puts it back a minute later. The put-back takes back the report's own Sent, never Biller Two's real work: Monday stays a
    day of work and the scoreboard still counts F1 worked that week. Both on this release's put-back and on an older
    release's put-back that detect.ensure_schema relabels."""
    f1, _ = denial(store, 1, work_days=json.dumps([WEEK]))
    c = store.conn
    assert _worked(c) == {f1}                     # Biller Two's note: F1 worked on Monday
    assert mistakes.apply_report(c, {"finding_id": f1, "reason": "worked_waiting", "note": "Invented note", "actor": ONE,
                                     "at": _at(0), "seen": "open"})
    c.commit()
    if how == "put_back_now":
        assert mistakes.apply_undo(c, {"finding_id": f1, "actor": ONE, "at": _at(60)})
        c.commit()
    else:
        _put_back_as_saved_before_this_branch(c, f1, ONE, _at(60))
        detect.ensure_schema(c)                  # a server's start, the start of every run on both hosts
    assert WEEK in _days(c, f1), ("the put-back took away a day of real work from another source", _days(c, f1))
    assert _worked(c) == {f1}


# ============================================================================ a note read after the report (whole runs)
REPORT_AT = "2026-05-11T15:00:00+00:00"         # Monday May 11, 11 AM where the practice is
BACK_AT = "2026-05-15T16:00:00+00:00"           # Friday, after the run that read the next A/R
REPORT_DAY = "2026-05-11"


def _ar_item(tmp_path, monkeypatch, kind):
    """One denial (claim 1) on either store kind, analysed once on May 3: the A/R's billing note of Apr 20 made Apr 20 a
    day of work (the whole-run world of tests/test_scoreboard_year.py). Returns the store, EMA's ledger and the item."""
    from remitwatch import ema_ledger as el
    from remitwatch.store import Store
    from tests import ema_fixtures as F
    from tests import test_ema_wiring as W
    from tests.test_states import D
    monkeypatch.setenv("REMITWATCH_EMA_STRICT", "1")
    if kind == "file":
        s = W._new_store(str(tmp_path / "store.sqlite"))
    else:
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setenv("REMITWATCH_EMA_REPORTS", "all")
        s = Store(":memory:", compact=True)
        W.er.ensure_schema(s.conn)
        s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (W.SALT_HEX,))
        s.conn.commit()
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    W.remit(s, trace=F.check_no(1), paid_on="2026-03-28",
            claims=[{"pcn": F.claim_id(1), "lines": [(W.S, "99213", 150, 0, [("CO", "197", 150)])]}])
    rows = [W.charge(F.link_no(1)), W.pay(F.link_no(1), F.check_no(1), 0),
            W.charge(F.link_no(99), cpt="99212", patient=3, svc=D(2026, 3, 20), posted=D(2026, 5, 1), status="Payment Pending")]
    ar = [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), status="Denied", denial=150, current=150, aging=D(2026, 4, 28),
                   svc=W.SVC, note="04/20 spoke with rep, reprocessing request, allow 30 days")]
    W.load(s, lg, tmp_path, rows, ar)
    W.run(s, today="2026-05-03")
    fid = W.one(s, "signal = 'DENIED_AUTH'")["finding_id"]
    assert _days(s.conn, fid) == ["2026-04-20"]
    return s, lg, fid


def _next_ar(s, lg, tmp_path, note: str, today: str = "2026-05-15") -> None:
    """The next A/R (aging May 12), which holds only the line's newest note, read by the run of `today`."""
    from tests import ema_fixtures as F
    from tests import test_ema_wiring as W
    from tests.test_states import D
    ar = [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), status="Denied", denial=150, current=150, aging=D(2026, 5, 12),
                   svc=W.SVC, note=note)]
    W.load(s, lg, tmp_path, [W.charge(F.link_no(98), cpt="99212", patient=3, svc=D(2026, 3, 21), posted=D(2026, 5, 12),
                                      status="Payment Pending")], ar)
    W.run(s, today=today)


def _report_waiting(c, fid: str) -> None:
    """Biller One: "Already worked, waiting on the payer", on Monday May 11."""
    seen = c.execute("SELECT status FROM findings WHERE finding_id=?", (fid,)).fetchone()[0]
    assert mistakes.apply_report(c, {"finding_id": fid, "reason": "worked_waiting", "note": "Invented note", "actor": ONE,
                                     "at": REPORT_AT, "seen": seen})
    c.commit()


def _record(c, fid: str) -> list:
    return [r[0] for r in c.execute("SELECT work_days_before FROM item_reports WHERE finding_id=? ORDER BY reported_at", (fid,))]


@pytest.mark.parametrize("note_on", ["the_report_day", "another_day"])
@pytest.mark.parametrize("kind", ["file", "compact"])
def test_a_put_back_keeps_a_day_a_note_read_after_the_report_gives(tmp_path, monkeypatch, kind, note_on):
    """Biller One reports the denial "Already worked, waiting on the payer" on Monday May 11. That Monday was no day of work
    before the report (only Apr 20 was: the report's record says so). The next A/R holds a biller's note of that same
    Monday, and the run of May 15 reads it. Put back on the list on May 15, the item keeps May 11: its evidence on file
    gives the day once the report's own Sent is taken back, and the scoreboard still counts it worked that week. When the
    note is of another day (Friday May 8), May 11 came from the report's Sent alone, and it goes."""
    from tests.test_scoreboard_year import weeks_of
    s, lg, fid = _ar_item(tmp_path, monkeypatch, kind)
    try:
        c = s.conn
        _report_waiting(c, fid)
        assert _record(c, fid) == ['["2026-04-20"]']
        _next_ar(s, lg, tmp_path, ("05/11" if note_on == "the_report_day" else "05/08") + " called the payer, sent a corrected claim")
        before = _days(c, fid)
        assert {"2026-04-20", REPORT_DAY} <= set(before), before
        assert mistakes.apply_undo(c, {"finding_id": fid, "actor": ONE, "at": BACK_AT})
        c.commit()
        assert c.execute("SELECT status FROM findings WHERE finding_id=?", (fid,)).fetchone()[0] == "open"
        weeks = weeks_of(results.scoreboard(c, "2026-05-15"))
        if note_on == "the_report_day":
            assert _days(c, fid) == before, ("the put-back took away the day of a note read after the report", before, _days(c, fid))
            assert weeks["2026-05-11"]["worked_n"] == 1
        else:
            assert _days(c, fid) == [d for d in before if d != REPORT_DAY] and "2026-05-08" in before, (before, _days(c, fid))
            assert weeks["2026-05-11"]["worked_n"] == 0 and weeks["2026-05-04"]["worked_n"] == 1
        assert weeks["2026-04-20"]["worked_n"] == 1
    finally:
        lg.close()
        s.close()


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_a_report_an_older_release_made_keeps_the_rule_before_the_record(tmp_path, monkeypatch, kind):
    """A report an older release made has no record of the item's days before it: the store it lives in had no such column,
    and mistakes.ensure_schema adds it empty (detect.ensure_schema, at a server's start and the start of every run). Its
    put-back keeps the rule before the record: the report's day goes unless a person's status or a fax that day keeps it,
    even where a note of that day is on file. The next run keeps again every day the evidence gives (detect.merge_work_days),
    and a report made after the upgrade has its record."""
    from tests import test_ema_wiring as W
    s, lg, fid = _ar_item(tmp_path, monkeypatch, kind)
    try:
        c = s.conn
        _report_waiting(c, fid)
        c.execute("ALTER TABLE item_reports DROP COLUMN work_days_before")     # the table as an older release made it
        c.commit()
        detect.ensure_schema(c)
        assert _record(c, fid) == [None]
        _next_ar(s, lg, tmp_path, "05/11 called the payer, sent a corrected claim")
        assert REPORT_DAY in _days(c, fid)
        assert mistakes.apply_undo(c, {"finding_id": fid, "actor": ONE, "at": BACK_AT})
        c.commit()
        assert _days(c, fid) == ["2026-04-20"]
        W.run(s, today="2026-05-16")
        assert _days(c, fid) == ["2026-04-20", REPORT_DAY]
        assert mistakes.apply_report(c, {"finding_id": fid, "reason": "paid", "actor": ONE, "at": "2026-05-16T15:00:00+00:00",
                                         "seen": "open"})
        c.commit()
        assert _record(c, fid) == [None, '["2026-04-20","2026-05-11"]']
    finally:
        lg.close()
        s.close()


@pytest.mark.parametrize("lag", ["kept", "not_kept"])
def test_a_put_back_on_a_server_reads_the_evidence_inside_its_own_request(tmp_path, monkeypatch, lag):
    """The server's "Put it back on the list" is one transaction (api._person_report_undo: BEGIN IMMEDIATE, the put-back,
    COMMIT). Reading the item's evidence commits nothing inside it: the request answers, and the day the note of the
    report's day gives stays. A store with EMA's checks and no posting lag kept (no finished run leaves one) is not read,
    since the shared facts would first work the lag out and save it: the request still answers in one transaction, the
    report's day goes as before the record, and the next run keeps it again."""
    from remitwatch.ema_checks import LAG_KEY
    from tests import test_ema_wiring as W
    from tests.test_hotfix2d import _site
    from tests.test_rv_g1_undo import PERSON
    from tests.test_status_and_sends import XHR
    s, lg, fid = _ar_item(tmp_path, monkeypatch, "file")
    try:
        _report_waiting(s.conn, fid)
        _next_ar(s, lg, tmp_path, "05/11 called the payer, sent a corrected claim")
        if lag == "not_kept":
            s.conn.execute("DELETE FROM meta WHERE key=?", (LAG_KEY,))
            s.conn.commit()
    finally:
        s.close()
    db = str(tmp_path / "store.sqlite")
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    client, _line, _api = _site(tmp_path, monkeypatch, db)
    r = client.post(f"/api/findings/{fid}/report/undo", json={}, headers=dict(XHR, **PERSON))
    assert r.status_code == 200, r.text
    con = sqlite3.connect(db)
    try:
        assert con.execute("SELECT ended_how FROM item_reports WHERE finding_id=?", (fid,)).fetchone()[0] == "undone"
        assert con.execute("SELECT status FROM findings WHERE finding_id=?", (fid,)).fetchone()[0] == "open"
        assert (REPORT_DAY in _days(con, fid)) == (lag == "kept"), _days(con, fid)
    finally:
        con.close()
    if lag == "not_kept":
        s = Store(db)
        try:
            W.run(s, today="2026-05-16")
            assert REPORT_DAY in _days(s.conn, fid)
        finally:
            s.close()
    lg.close()


# ======================================================================== two people at once: the first report's record
@pytest.mark.parametrize("worked_before", [False, True], ids=["no_work_that_day", "a_note_that_day"])
def test_a_put_back_of_two_reports_counts_the_days_before_the_first(tmp_path, monkeypatch, kind, worked_before):
    """Biller One reports the denial "Already worked, waiting on the payer" on Aug 20; the run of Aug 21 reads that Sent and
    keeps Aug 20 among its days of work. Biller Two then reports it "Already worked, nothing more to do" on top of it (it
    stands on the first: mistakes.apply_report), and puts it back on the list. Both reports' lines are taken back, and the
    days that count are the ones before the first report: Aug 20 goes, though it stood among the days just before the second
    report. When a biller's note had made Aug 20 a day of work before the first report, it stays."""
    from tests.test_rv_g1_undo import T0, _analysed
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    s, fid = _analysed(tmp_path, kind)
    try:
        c = s.conn
        if worked_before:
            c.execute("UPDATE findings SET work_days=? WHERE finding_id=?", (detect.merge_work_days(
                c.execute("SELECT work_days FROM findings WHERE finding_id=?", (fid,)).fetchone()[0], ["2026-08-20"]), fid))
        assert mistakes.apply_report(c, {"finding_id": fid, "reason": "worked_waiting", "actor": ONE, "at": T0, "seen": "open"})
        c.commit()
        Detector(s, run_id="r2", today="2026-08-21").run()
        assert "2026-08-20" in _days(c, fid)
        assert mistakes.apply_report(c, {"finding_id": fid, "reason": "worked_done", "actor": TWO, "at": "2026-08-21T15:00:00+00:00",
                                         "seen": "appealed"})
        c.commit()
        first, second = _record(c, fid)
        assert "2026-08-20" in json.loads(second) and ("2026-08-20" in json.loads(first)) == worked_before, (first, second)
        assert mistakes.apply_undo(c, {"finding_id": fid, "actor": TWO, "at": "2026-08-21T15:01:00+00:00"})
        c.commit()
        assert c.execute("SELECT status FROM findings WHERE finding_id=?", (fid,)).fetchone()[0] == "open"
        assert ("2026-08-20" in _days(c, fid)) == worked_before, _days(c, fid)
    finally:
        s.close()


# =============================================================== the serverless host: the store image and the dashboard's copy
def test_the_record_rides_in_the_store_image_and_the_dashboards_copy(tmp_path):
    """Vercel. The journal's report is folded into the compact store image a run saves (Store.to_bytes) and the next run
    loads (Store.from_bytes), and the dashboard's copy (cloud.build_serving) carries item_reports with the record. A put-back
    pressed there is applied at once to the copy (cloud.ServingCopy.record) and folded into the image by the next run
    (cloud.apply_actions): on both, the day of work the item had before the report stays."""
    s = compact_store()
    actions.ensure_fax_tables(s.conn)
    f1, _ = denial(s, 1, work_days=json.dumps([WEEK]))
    report = {"kind": "report", "finding_id": f1, "reason": "worked_waiting", "actor": ONE, "at": _at(0), "seen": "open", "entry": "e1"}
    assert cloud.apply_actions(s.conn, [("j1.json", report)])[:2] == (["j1.json"], [])
    img = Store.from_bytes(s.to_bytes()) if hasattr(sqlite3.Connection, "serialize") else s
    rec = json.dumps([WEEK], separators=(",", ":"))
    assert [tuple(r) for r in img.conn.execute("SELECT finding_id, work_days_before FROM item_reports")] == [(f1, rec)]
    path = str(tmp_path / "serving.sqlite")
    cloud.build_serving(img.conn, path)
    undo = {"kind": "report_undo", "finding_id": f1, "actor": ONE, "at": _at(60), "entry": "e2"}
    copy = sqlite3.connect(path)
    try:
        assert copy.execute("SELECT finding_id, work_days_before FROM item_reports").fetchall() == [(f1, rec)]
        assert cloud.apply_actions(copy, [("j2.json", undo)], copy=True)[:2] == (["j2.json"], [])
        copy.row_factory = None              # (the journal's status changes read rows by name: actions.apply_status)
        assert copy.execute("SELECT status, work_days FROM findings WHERE finding_id=?", (f1,)).fetchone() == ("open", rec)
    finally:
        copy.close()
    assert cloud.apply_actions(img.conn, [("j2.json", undo)])[:2] == (["j2.json"], [])
    assert WEEK in _days(img.conn, f1) and _worked(img.conn) == {f1}
    if img is not s:
        img.close()
    s.close()


def test_a_dashboards_copy_an_older_release_built_takes_the_put_back(tmp_path):
    """A dashboard's copy an older release built has item_reports without the record. The journal's put-back applied to it
    (mistakes.apply_undo through cloud.apply_actions) adds the column first and puts the item back on the list, where it
    would otherwise fail on the missing column and the journal would drop the entry as one it cannot read. The report has
    no record there, so its day goes as before the record; the store image the next run folds the entry into keeps it."""
    s = compact_store()
    actions.ensure_fax_tables(s.conn)
    f1, _ = denial(s, 1, work_days=json.dumps([WEEK]))
    report = {"kind": "report", "finding_id": f1, "reason": "worked_waiting", "actor": ONE, "at": _at(0), "seen": "open", "entry": "e1"}
    cloud.apply_actions(s.conn, [("j1.json", report)])
    path = str(tmp_path / "serving.sqlite")
    cloud.build_serving(s.conn, path)
    copy = sqlite3.connect(path)
    try:
        copy.execute("ALTER TABLE item_reports DROP COLUMN work_days_before")     # the copy as an older release built it
        copy.commit()
        undo = {"kind": "report_undo", "finding_id": f1, "actor": ONE, "at": _at(60), "entry": "e2"}
        assert cloud.apply_actions(copy, [("j2.json", undo)], copy=True)[:2] == (["j2.json"], [])
        copy.row_factory = None
        assert copy.execute("SELECT ended_how, work_days_before FROM item_reports").fetchall() == [("undone", None)]
        assert copy.execute("SELECT status FROM findings WHERE finding_id=?", (f1,)).fetchone()[0] == "open"
        assert WEEK not in _days(copy, f1)
    finally:
        copy.close()
    cloud.apply_actions(s.conn, [("j2.json", undo)])
    assert WEEK in _days(s.conn, f1)
    s.close()
