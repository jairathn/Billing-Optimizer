"""An Undo leaves no work behind (the release brief of 4 Dec 2026, after review G-1; items (a) and (b)).

(a) The panel's Mark billed writes two lines: a 'billed' line (the panel's event('billed', ...)) and a status change to
Sent whose note says "Billed: ...". The panel's Undo (actions.undo_change) took back the Sent and kept its line as
'undone', but the 'billed' line stayed: Results (results.work_of), the scoreboard's Worked (its weeks, the lists they open
and the Since line), Who is working (api.people) and the weekly email's "items worked" still counted it as work, while
Today did not.

(b) "Put it back on the list" (mistakes.apply_undo, the report's Undo) wrote a 'manual' line of its own and left the
report's own 'manual' line as it was: the scoreboard and Who is working counted both as work, a put-back to Sent read as a
new Sent for Results, and the next run read a waiting report's Sent as "Marked Sent" (states._evidence), so the report's
day stayed a day of work (findings.work_days).

One rule, in one place: an Undo relabels what it takes back. The undone change's line, and the 'billed' line its status
repeats (results.repeated_line, on the FOLD_DAYS pairing results.py already counts the two as one piece of work by),
become 'undone'; the Undo's own line is 'undo'. A put-back relabels the report's line (and the line of a report it stood
on) 'undone', and its own line is 'undo'. Every reader already leaves both kinds out, so the scoreboard, Today, the weekly
email, Results and Who is working agree, and the item's history still shows what was done and that it was undone.

Both store kinds (the server's file store and the compact image a serverless run holds) and both hosts. Every patient,
claim, payer, person and amount is invented (the builders of tests/test_results.py, tests/test_rv_g1_undo.py and
tests/test_listed_by_mistake.py).
"""
from __future__ import annotations

import json
import sqlite3
import time
from datetime import date, datetime, timedelta

import pytest

from remitwatch import actions, cloud, hindsight, insights, mistakes, report, results, runtime, selfcheck
from remitwatch.detect import Detector
from tests.test_cloud import box, cycle, raw_conn  # noqa: F401  (box is a fixture)
from tests.test_listed_by_mistake import OTHER, STAFF, _copy_or_store, _journal, _report, as_person, ids_of, site, world  # noqa: F401
from tests.test_results import _env, denial  # noqa: F401  (_env: the practice in US Eastern time, autouse)
from tests.test_rv_g1_undo import PERSON, T0, _analysed, _api_world, kind  # noqa: F401  (kind is a fixture)
from tests.test_scoreboard_year import store  # noqa: F401  (the file store and the compact image)

TODAY = "2026-06-30"            # a Tuesday
WEEK = "2026-06-29"             # its Monday: every line below is that day's, 11 AM where the practice is
ONE, TWO = "Biller One", "Biller Two"
BILLED = "Billed: Second payer, invented"


def _at(sec: float, day: str = WEEK) -> str:
    return (datetime.fromisoformat(f"{day}T15:00:00+00:00") + timedelta(seconds=sec)).isoformat()


def _mark_billed(c, fid: str, sec: float = 0, actor: str = ONE, change: str = "b1") -> None:
    """The panel's Mark billed as it saves: its own 'billed' line, then the status Sent that says who was billed."""
    seen = c.execute("SELECT status FROM findings WHERE finding_id=?", (fid,)).fetchone()[0]
    assert actions.apply_event(c, {"finding_id": fid, "event": "billed", "note": BILLED, "actor": actor, "at": _at(sec)})
    assert actions.apply_status(c, fid, "appealed", BILLED, None, actor, _at(sec + 1), seen, change=change)
    c.commit()


def _worked(c, today: str = TODAY) -> set[str]:
    """The items the scoreboard counts worked in WEEK: the week's row, the list it opens and the Since line agree."""
    sb = results.scoreboard(c, today)
    row = next(w for w in sb["weeks"] if w["week"] == WEEK)
    week = {f for f, _c in results.list_entries(c, f"worked:week:{WEEK}", today)}
    since = {f for f, _c in results.list_entries(c, "worked:since", today)}
    assert (row["worked_n"], sb["since"]["worked_n"]) == (len(week), len(since)) and week == since, (row, sb["since"], week, since)
    return week


def _email_worked(store, monkeypatch, today: str = TODAY) -> str:
    """The weekly email's line of items worked since Jan 1 (report.year_section, as the email writes it on `today`)."""
    monkeypatch.setattr(runtime, "practice_today", lambda offset=0: (date.fromisoformat(today) + timedelta(days=offset)).isoformat())
    got = [x for x in report.year_section(store) if "items worked" in x]
    assert len(got) == 1, got
    return got[0]


def _history(c, fid: str) -> list[tuple]:
    return [tuple(r) for r in c.execute("SELECT kind, actor, note FROM finding_events WHERE finding_id=? ORDER BY id", (fid,))]


def _undo_of(c, line_id: int) -> dict:
    return json.loads(c.execute("SELECT undo FROM finding_events WHERE id=?", (line_id,)).fetchone()[0])


# =============================================================================================== (a) Mark billed
def test_an_undone_mark_billed_is_no_work_anywhere_and_its_history_keeps_both_lines(store, monkeypatch):
    """Biller One presses Mark billed (the second payer billed) and Undo five seconds later. Before the Undo the scoreboard,
    Today, Results and the weekly email count one item worked; after it none of them counts anything, and the history keeps
    both lines, each marked undone, and the Undo's own line."""
    fid, _ = denial(store, 1)
    c = store.conn
    _mark_billed(c, fid)
    assert [w["kind"] for w in results.work_of(c, [fid])[fid]] == ["billed"]          # one piece of work: the Sent repeats the line
    assert _worked(c) == {fid}
    assert insights.done(c, TODAY)["week_n"] == 1
    assert "items worked: 1 item (" in _email_worked(store, monkeypatch)
    assert actions.undo_change(c, fid, "b1", ONE, _at(6)) == ("undone", fid)
    c.commit()
    assert results.work_of(c, [fid])[fid] == []
    assert _worked(c) == set()
    assert insights.done(c, TODAY)["week_n"] == 0
    assert "items worked: 0 items (" in _email_worked(store, monkeypatch)
    assert hindsight._acted_since(c, {fid: WEEK}) == set()                            # no act on the item either
    # the history: what was done (both lines, their words) and that it was undone
    assert _history(c, fid) == [("undone", ONE, BILLED), ("undone", ONE, BILLED), ("undo", ONE, None)]
    ids = [r[0] for r in c.execute("SELECT id FROM finding_events WHERE finding_id=? ORDER BY id", (fid,))]
    assert _undo_of(c, ids[0]) == {"was": "billed", "with": "b1"}
    assert _undo_of(c, ids[2])["also"] == [ids[0]] and _undo_of(c, ids[2])["line"] == ids[1]


def test_an_undo_takes_back_only_the_billed_line_of_its_own_press(store):
    """Two presses of Mark billed (the patient, then the second payer): Undo of the second takes back the second press's
    two lines only; the first press stays one piece of work. A Sent typed by hand that says "Billed: ..." with no line of
    its own takes nobody's line back with it, nor does another person's Undo."""
    fid, _ = denial(store, 1)
    c = store.conn
    _mark_billed(c, fid, 0, change="b1")
    _mark_billed(c, fid, 30, change="b2")
    assert actions.undo_change(c, fid, "b2", ONE, _at(35)) == ("undone", fid)
    c.commit()
    assert [k for k, _a, _n in _history(c, fid)] == ["billed", "manual", "undone", "undone", "undo"]
    assert [w["kind"] for w in results.work_of(c, [fid])[fid]] == ["billed"] and _worked(c) == {fid}
    # a Sent typed by hand with the same words: its Undo leaves the press's 'billed' line where it is
    f2, _ = denial(store, 2)
    _mark_billed(c, f2, 0, change="b3")
    assert actions.apply_status(c, f2, "appealed", BILLED, None, ONE, _at(40), "appealed", change="b4")
    assert actions.undo_change(c, f2, "b4", ONE, _at(45)) == ("undone", f2)
    c.commit()
    assert [k for k, _a, _n in _history(c, f2)] == ["billed", "manual", "undone", "undo"]
    # another person's Sent saying "Billed: ..." beside Biller One's press, undone: Biller One's line stays
    f3, _ = denial(store, 3)
    assert actions.apply_event(c, {"finding_id": f3, "event": "billed", "note": BILLED, "actor": ONE, "at": _at(0)})
    assert actions.apply_status(c, f3, "appealed", BILLED, None, TWO, _at(1), "open", change="b5")
    assert actions.undo_change(c, f3, "b5", TWO, _at(4)) == ("undone", f3)
    c.commit()
    assert [k for k, _a, _n in _history(c, f3)] == ["billed", "undone", "undo"]
    assert {f for f in (fid, f2, f3) if results.work_of(c, [f])[f]} == {fid, f2, f3}


def test_of_two_billed_lines_before_one_sent_the_undo_takes_back_the_nearer(store):
    """Biller One's Mark billed for the patient wrote its 'billed' line but its Sent never landed (another person had just
    changed the item); pressed again for the second payer, both lines landed. The Undo of that Sent takes back the second
    press's line, the one nearest it, never the first's: the history says which billing was undone, and the first press
    stays one piece of work."""
    fid, _ = denial(store, 1)
    c = store.conn
    first = "Billed: the patient, invented"
    assert actions.apply_event(c, {"finding_id": fid, "event": "billed", "note": first, "actor": ONE, "at": _at(0)})
    _mark_billed(c, fid, 30, change="b2")
    assert actions.undo_change(c, fid, "b2", ONE, _at(35)) == ("undone", fid)
    c.commit()
    assert _history(c, fid) == [("billed", ONE, first), ("undone", ONE, BILLED), ("undone", ONE, BILLED), ("undo", ONE, None)]
    assert [w["kind"] for w in results.work_of(c, [fid])[fid]] == ["billed"] and _worked(c) == {fid}


def _entries_billed(fid: str) -> list[tuple[str, dict]]:
    """Mark billed and its Undo as the serverless journal keeps them."""
    return [("actions/20260629T150000000000-aaaaaa.json",
             {"kind": "event", "finding_id": fid, "event": "billed", "note": BILLED, "actor": ONE, "at": _at(0), "entry": "e0ffee00e0ffee01"}),
            ("actions/20260629T150001000000-bbbbbb.json",
             {"kind": "status", "finding_id": fid, "status": "appealed", "notes": BILLED, "recovered_cents": None, "actor": ONE,
              "seen": "open", "at": _at(1), "entry": "e0ffee00e0ffee02", "change": "e0ffee00e0ffee02"}),
            ("actions/20260629T150006000000-cccccc.json",
             {"kind": "status_undo", "finding_id": fid, "change": "e0ffee00e0ffee02", "actor": ONE, "at": _at(6), "entry": "e0ffee00e0ffee03"})]


def test_mark_billed_and_its_undo_from_the_journal_apply_once(store):
    """The journal is read again and again (each instance's copy, the next run's fold, a fold done again): the 'billed'
    line an Undo took back is recognised as already there, and never written a second time as work."""
    fid, _ = denial(store, 1)
    c = store.conn
    done, left, wrote = cloud.apply_actions(c, _entries_billed(fid))
    assert (len(done), left, wrote) == (3, [], True)
    lines = _history(c, fid)
    assert [k for k, _a, _n in lines] == ["undone", "undone", "undo"]
    assert results.work_of(c, [fid])[fid] == [] and _worked(c) == set()
    for again in (_entries_billed(fid), _entries_billed(fid)[:1], _entries_billed(fid)[1:]):
        done, left, wrote = cloud.apply_actions(c, again)
        assert (len(done), left, wrote) == (len(again), [], False), again
        assert _history(c, fid) == lines


def test_mark_billed_and_its_undo_on_a_server(tmp_path, monkeypatch):
    """The server's API: the panel's two saves, then its Undo. Who is working, the scoreboard (both read on the store as the
    pages read it) and Today count nothing after the Undo; the drawer's history shows the two lines undone and the Undo."""
    c, h, db, _api, fid = _api_world(tmp_path, monkeypatch)
    n0 = c.get("/api/results/scoreboard", headers=h).json()["since"]["worked_n"]
    r = c.post(f"/api/findings/{fid}/event", json={"event": "billed", "note": "Second payer, invented"}, headers=h)
    assert r.status_code == 200, r.json()
    r = c.post(f"/api/findings/{fid}/status", json={"status": "appealed", "seen_status": "open", "notes": BILLED}, headers=h)
    assert r.status_code == 200, r.json()
    change = r.json()["change"]
    one = c.get("/api/people?days=1", headers=h).json()["people"]
    assert [(p["name"], p["days"]["items"], p["days"]["lines"], p["days"]["statuses"]) for p in one] == [(ONE, 1, 1, {"appealed": 1})], one
    assert c.get("/api/results/scoreboard", headers=h).json()["since"]["worked_n"] == n0 + 1
    r = c.post(f"/api/findings/{fid}/status", json={"undo_of": change}, headers=h)
    assert r.status_code == 200, r.json()
    people = c.get("/api/people?days=1", headers=h).json()
    assert people["people"] == [] and people["unnamed"]["days"]["changes"] == 0, people
    assert c.get("/api/results/scoreboard", headers=h).json()["since"]["worked_n"] == n0
    got = c.get(f"/api/findings/{fid}", headers=h).json()
    assert [(e["kind"], e["note"]) for e in got["events"]][:3] == [("undo", None), ("undone", BILLED), ("undone", BILLED)]
    con = sqlite3.connect(db)
    try:
        assert results.work_of(con, [fid])[fid] == []
        assert insights.done(con, runtime.practice_today())["week_n"] == 0
        assert "items worked: 0 items (" in results.year_lines(con, runtime.practice_today())[0]
    finally:
        con.close()


def test_mark_billed_and_its_undo_on_vercel_go_through_the_journal_once(box, monkeypatch):
    """The serverless host: the two saves and the Undo are each journaled and applied to the dashboard's copy at once (the
    copy shows the two lines undone and nobody working); a copy another instance builds from the journal shows the same;
    the next run folds all three into the store image once, and the journal read again writes nothing."""
    from tests.test_status_and_sends import _denied_site
    s = _denied_site(box, monkeypatch)
    fid = s.ids[0]
    h = dict(s.h, **PERSON)
    assert s.c.post(f"/api/findings/{fid}/event", json={"event": "billed", "note": "Second payer, invented"}, headers=h).status_code == 200
    r = s.c.post(f"/api/findings/{fid}/status", json={"status": "appealed", "seen_status": "open", "notes": BILLED}, headers=h)
    assert r.status_code == 200, r.json()
    assert s.c.post(f"/api/findings/{fid}/status", json={"undo_of": r.json()["change"]}, headers=h).status_code == 200
    got = s.c.get(f"/api/findings/{fid}", headers=h).json()
    assert got["finding"]["status"] == "open" and [e["kind"] for e in got["events"]][:3] == ["undo", "undone", "undone"]
    assert s.c.get("/api/people?days=1", headers=h).json()["people"] == []
    journal = cloud.read_actions(s.state)
    assert [a["kind"] for _n, a in journal] == ["event", "status", "status_undo"], journal
    want = [("undone", "open", "open", ONE), ("undone", "open", "appealed", ONE), ("undo", "appealed", "open", ONE)]
    fresh = cloud.ServingCopy().connection()                            # another instance: its copy and the journal
    try:
        assert _person(fresh, fid) == want
    finally:
        fresh.close()
    time.sleep(1.05)
    out = cycle(s.state, s.client)
    assert "error" not in out and out["actions_folded"] == 3 and not out.get("actions_waiting"), out
    conn = raw_conn(s.state)
    assert _person(conn, fid) == want
    assert results.work_of(conn, [fid])[fid] == []
    assert cloud.apply_actions(conn, journal)[1:] == ([], False)        # read again: nothing written
    assert _person(conn, fid) == want


def _person(conn, fid: str) -> list[tuple]:
    return [tuple(r) for r in conn.execute("""SELECT kind, from_status, to_status, actor FROM finding_events WHERE finding_id=?
                                              AND kind IN ('manual', 'billed', 'undone', 'undo', 'not_applied') ORDER BY id""", (fid,))]


# ========================================================================================= (b) put back on the list
@pytest.mark.parametrize("reason", ["paid", "worked_waiting"])
def test_a_report_put_back_is_no_work_anywhere_and_its_history_keeps_both(store, monkeypatch, reason):
    """Biller One reports an item listed by mistake (Already paid, or Already worked and waiting on the payer); Biller Two
    puts it back on the list a minute later. While it stood the scoreboard counted the report (a status a person set; Today
    leaves a report out: kept as it was). Put back, neither line is work anywhere: the scoreboard, Today and the weekly
    email agree on the one item Biller Two really sent, and the history keeps both lines."""
    f1, _ = denial(store, 1)
    f2, _ = denial(store, 2)
    c = store.conn
    assert actions.apply_status(c, f2, "appealed", "Appeal mailed (invented)", None, TWO, _at(10), "open")
    assert mistakes.apply_report(c, {"finding_id": f1, "reason": reason, "note": "Invented note", "actor": ONE, "at": _at(0), "seen": "open"})
    c.commit()
    assert _worked(c) == {f1, f2}
    assert insights.done(c, TODAY)["week_n"] == 1
    assert mistakes.apply_undo(c, {"finding_id": f1, "actor": TWO, "at": _at(60)})
    c.commit()
    assert _worked(c) == {f2}
    assert results.work_of(c, [f1])[f1] == []
    assert insights.done(c, TODAY)["week_n"] == 1
    assert "items worked: 1 item (" in _email_worked(store, monkeypatch)
    assert hindsight._acted_since(c, {f1: WEEK}) == set()
    got = [(k, a, (n or "").split(":")[0]) for k, a, n in _history(c, f1)]
    assert got == [("undone", ONE, mistakes.REPORT_NOTE), ("undo", TWO, mistakes.UNDO_NOTE)], got
    row = c.execute("SELECT status, work_state FROM findings WHERE finding_id=?", (f1,)).fetchone()
    assert tuple(row) == ("open", "work_now")


def test_a_put_back_to_sent_is_no_new_sent_and_the_sent_stays_its_senders(store):
    """An item Biller Two sent a week earlier is reported Already paid by Biller One and put back: it is Sent again, by
    Biller Two's own Sent. The put-back is no second Sent for Results, and the week of the put-back has no work."""
    fid, _ = denial(store, 1)
    c = store.conn
    assert actions.apply_status(c, fid, "appealed", "Appeal mailed (invented)", None, TWO, _at(0, "2026-06-22"), "open")
    assert mistakes.apply_report(c, {"finding_id": fid, "reason": "paid", "actor": ONE, "at": _at(0), "seen": "appealed"})
    assert mistakes.apply_undo(c, {"finding_id": fid, "actor": ONE, "at": _at(60)})
    c.commit()
    assert c.execute("SELECT status FROM findings WHERE finding_id=?", (fid,)).fetchone()[0] == "appealed"
    assert [(w["date"], w["who"]) for w in results.work_of(c, [fid])[fid]] == [("2026-06-22", TWO)]
    sb = results.scoreboard(c, TODAY)
    weeks = {w["week"]: w["worked_n"] for w in sb["weeks"]}
    assert (weeks["2026-06-22"], weeks[WEEK], sb["since"]["worked_n"]) == (1, 0, 1), (weeks, sb["since"])
    assert [f for f, _c in results.list_entries(c, f"worked:week:{WEEK}", TODAY)] == []
    assert [f for f, _c in results.list_entries(c, "worked:week:2026-06-22", TODAY)] == [fid]


def test_a_put_back_of_two_reports_at_once_takes_back_both(store):
    """Two people report the same item at once (the later report stands on the first: actions.apply_report); one put-back
    puts the item back on the list as it was before both, and neither report's line is work or a decision any more."""
    fid, _ = denial(store, 1)
    c = store.conn
    assert mistakes.apply_report(c, {"finding_id": fid, "reason": "paid", "actor": ONE, "at": _at(0), "seen": "open"})
    assert mistakes.apply_report(c, {"finding_id": fid, "reason": "worked_done", "actor": TWO, "at": _at(5), "seen": "open"})
    assert mistakes.apply_undo(c, {"finding_id": fid, "actor": TWO, "at": _at(60)})
    c.commit()
    assert [(k, a) for k, a, _n in _history(c, fid)] == [("undone", ONE), ("undone", TWO), ("undo", TWO)]
    assert _worked(c) == set() and mistakes.counted(c) == []
    assert c.execute("SELECT status FROM findings WHERE finding_id=?", (fid,)).fetchone()[0] == "open"
    ids = [r[0] for r in c.execute("SELECT id FROM finding_events WHERE finding_id=? ORDER BY id", (fid,))]
    assert _undo_of(c, ids[2])["line"] == ids[1] and _undo_of(c, ids[2])["also"] == [ids[0]]


def test_a_put_back_on_both_hosts(site):
    """The report and its put-back through the pages, on a server and on Vercel: Who is working and the scoreboard count the
    report while it stands and nothing once it is put back, Today never counts either, the drawer shows both lines, and on
    Vercel the run's fold writes the same lines into the store once."""
    fid = ids_of(site)["alike"][0]
    n0 = site.c.get("/api/results/scoreboard").json()["since"]["worked_n"]
    done0 = site.c.get("/api/brief").json().get("done")
    assert _report(site, fid, "paid", note="EMA shows the check (invented)", seen_status="open").status_code == 200
    staff = site.c.get("/api/people?days=1").json()["people"]
    assert [(p["name"], p["days"]["statuses"]) for p in staff] == [(STAFF, {"resolved": 1})], staff
    assert site.c.get("/api/results/scoreboard").json()["since"]["worked_n"] == n0 + 1
    rid = site.c.get(f"/api/findings/{fid}").json()["report"]["report_id"]
    r = site.c.post(f"/api/findings/{fid}/report/undo", json={"report_id": rid}, headers=as_person(OTHER))
    assert r.status_code == 200, r.text
    assert site.c.get("/api/people?days=1").json()["people"] == []
    assert site.c.get("/api/results/scoreboard").json()["since"]["worked_n"] == n0
    assert site.c.get("/api/brief").json().get("done") == done0
    d = site.c.get(f"/api/findings/{fid}").json()
    got = [(e["kind"], e["actor"], (e["note"] or "").split(":")[0]) for e in d["events"]][:2]
    assert got == [("undo", OTHER, mistakes.UNDO_NOTE), ("undone", STAFF, mistakes.REPORT_NOTE)], got
    if site.mode == "serverless":
        conn = sqlite3.connect(site.db)
        try:
            journal = [(f"actions/{i:04d}.json", a) for i, a in enumerate(_journal(site))]
            assert cloud.apply_actions(conn, journal)[1:] == ([], True)
            want = [(k, a) for k, a, _n in _history(conn, fid)]
            assert want[-2:] == [("undone", STAFF), ("undo", OTHER)], want
            assert cloud.apply_actions(conn, journal)[1:] == ([], False)
        finally:
            conn.close()


def _report_entries(fid: str) -> list[tuple[str, dict]]:
    return [("actions/20260629T150000000000-aaaaaa.json",
             {"kind": "report", "finding_id": fid, "reason": "paid", "actor": ONE, "at": _at(0), "seen": "open", "entry": "r0ffee00r0ffee01"}),
            ("actions/20260629T150100000000-bbbbbb.json",
             {"kind": "report_undo", "finding_id": fid, "actor": TWO, "at": _at(60), "entry": "r0ffee00r0ffee02"})]


def test_a_put_back_read_again_from_the_journal_writes_nothing_and_never_undoes_a_later_report(store):
    """A report and its put-back folded from the journal, then a new report: the journal read again (a fold done again)
    writes nothing, and the old put-back never takes back the new report."""
    fid, _ = denial(store, 1)
    c = store.conn
    assert cloud.apply_actions(c, _report_entries(fid))[1:] == ([], True)
    lines = _history(c, fid)
    assert [(k, a) for k, a, _n in lines] == [("undone", ONE), ("undo", TWO)]
    assert mistakes.apply_report(c, {"finding_id": fid, "reason": "worked_done", "actor": ONE, "at": _at(120), "seen": "open"})
    c.commit()
    for again in (_report_entries(fid), _report_entries(fid)[1:]):
        assert cloud.apply_actions(c, again)[1:] == ([], False), again
    assert c.execute("SELECT status FROM findings WHERE finding_id=?", (fid,)).fetchone()[0] == "resolved"
    assert [(r["reason"], r["who"]) for r in mistakes.counted(c)] == [("worked_done", ONE)]


def test_safe_mode_puts_a_put_back_back_with_its_state(store):
    """A put-back saved while a run ran that the self-check held: safe mode puts the item back as the last good worklist had
    it, then every person's change since. The put-back is an Undo's line now: it brings back the status and the state."""
    fid, _ = denial(store, 1)
    c = store.conn
    assert mistakes.apply_report(c, {"finding_id": fid, "reason": "worked_waiting", "actor": ONE, "at": _at(0), "seen": "open"})
    c.commit()
    held = {k: v for k, v in zip(actions.UNDO_FIELDS + actions.UNDO_STATE, _kept(c, fid))}
    since = c.execute("SELECT MAX(id) FROM finding_events").fetchone()[0]
    assert mistakes.apply_undo(c, {"finding_id": fid, "actor": TWO, "at": _at(60)})
    c.commit()
    after = _kept(c, fid)
    assert after[0] == "open" and held["work_state"] == "waiting"
    # the held run puts the item back as it was (the report's), then the people's changes since
    c.execute(f"UPDATE findings SET {', '.join(f'{k}=?' for k in held)} WHERE finding_id=?", (*held.values(), fid))
    assert selfcheck._reapply_person_changes(c, since) >= 1
    assert _kept(c, fid) == after


def _kept(c, fid: str) -> tuple:
    return tuple(c.execute(f"SELECT {', '.join(actions.UNDO_FIELDS + actions.UNDO_STATE)} FROM findings WHERE finding_id=?", (fid,)).fetchone())


@pytest.mark.parametrize("run_between", [False, True], ids=["put_back_before_a_run", "a_run_between"])
def test_a_put_back_waiting_report_leaves_no_sent_and_no_day_of_work(tmp_path, kind, monkeypatch, run_between):
    """Both kinds of store. A waiting report (Already worked, waiting on the payer) put back on the list: the next run reads
    no "Marked Sent" from it, the item is Work now again, and the report's day is no day of work, whether or not a run came
    between the report and the put-back (the run kept the day the report stood on: the put-back takes it back)."""
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    s, fid = _analysed(tmp_path, kind)
    c = s.conn
    assert mistakes.apply_report(c, {"finding_id": fid, "reason": "worked_waiting", "actor": ONE, "at": T0, "seen": "open"})
    c.commit()
    back = "2026-08-20T15:01:00+00:00"
    if run_between:
        Detector(s, run_id="r2", today="2026-08-21").run()
        assert c.execute("SELECT work_state FROM findings WHERE finding_id=?", (fid,)).fetchone()[0] == "waiting"
        back = "2026-08-21T16:00:00+00:00"
    assert mistakes.apply_undo(c, {"finding_id": fid, "actor": TWO, "at": back})
    c.commit()
    Detector(s, run_id="r3", today="2026-08-22").run()
    ws, basis, days = c.execute("SELECT work_state, state_basis, work_days FROM findings WHERE finding_id=?", (fid,)).fetchone()
    assert ws == "work_now" and "Marked Sent" not in (basis or ""), (ws, basis)
    assert "2026-08-20" not in json.loads(days or "[]"), days
    assert results.work_of(c, [fid])[fid] == []
    sb = results.scoreboard(c, "2026-08-22")
    assert next(w for w in sb["weeks"] if w["week"] == "2026-08-17")["worked_n"] == 0
    s.close()


@pytest.mark.parametrize("own", ["sent", "fax"])
def test_a_put_back_keeps_the_day_of_work_a_person_did_that_day(tmp_path, kind, monkeypatch, own):
    """Both kinds of store. A waiting report put back on the list takes its day out of the item's work days, unless a
    person's own work that day is work of its own: Biller One's Sent before the report, or a fax that went out that day.
    That day stays among the item's work days."""
    from tests.test_results import fax
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    s, fid = _analysed(tmp_path, kind)
    c = s.conn
    seen = "open"
    if own == "sent":
        assert actions.apply_status(c, fid, "appealed", None, None, ONE, "2026-08-20T14:00:00+00:00", "open")
        seen = "appealed"
    else:
        actions.ensure_fax_tables(c)
        fax(s, fid, "2026-08-20")
    assert mistakes.apply_report(c, {"finding_id": fid, "reason": "worked_waiting", "actor": TWO, "at": T0, "seen": seen})
    c.commit()
    Detector(s, run_id="r2", today="2026-08-21").run()
    days = c.execute("SELECT work_days FROM findings WHERE finding_id=?", (fid,)).fetchone()[0]
    assert "2026-08-20" in json.loads(days or "[]"), days
    assert mistakes.apply_undo(c, {"finding_id": fid, "actor": TWO, "at": "2026-08-21T16:00:00+00:00"})
    c.commit()
    days = c.execute("SELECT work_days FROM findings WHERE finding_id=?", (fid,)).fetchone()[0]
    assert "2026-08-20" in json.loads(days or "[]"), days
    s.close()
