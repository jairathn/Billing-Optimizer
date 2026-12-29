"""What a person records while an analysis runs is kept: the run never writes the older status over it.

A run reads the items, works for minutes, and writes them all again as it saves; the site saves a person's change on a connection of
its own at any moment of that. Before 23 Dec 2026 a change saved in the last third of a run, before its save, went back to open with
its note gone, and only the line in its history was left. Invented data only."""
from __future__ import annotations

import os
import sqlite3
import sys
import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import actions, detect, hindsight, mistakes, pipeline, runlog, states  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests.test_runlog import denial_files, file_store  # noqa: E402

NOTE = "Appeal sent by fax"
# yesterday: a report that something waits holds for 30 days, so a fixed day would be over some day and the item back on the list
AT = (datetime.now(timezone.utc) - timedelta(days=1)).replace(hour=15, minute=0, second=0, microsecond=0).isoformat()
# the steps of a run, in its order. The store is free (a change is saved at once) until the save writes the items, and after it
STEPS = ["load", "build_baselines", "run_line_rules", "run_aggregate_rules", "hook_archive_rules", "resolve_elsewhere", "run_more_rules",
         "_rarely_paid_step", "_review_heirs", "_keep_replaced", "_set_states", "_changed_meanwhile", "_save_exposure", "_after_save_checks",
         "_record_decisions", "_page_steps"]
IN_SAVE = STEPS[STEPS.index("_review_heirs"):STEPS.index("_after_save_checks")]
FREE = {(s, w) for s in ("resolve_elsewhere", "run_more_rules", "_review_heirs", "_keep_replaced", "_set_states", "_after_save_checks",
                         "_record_decisions", "_page_steps") for w in ("before", "after")}
HELD = {(s, w) for s in ("_changed_meanwhile", "_save_exposure") for w in ("before", "after")}


def _press(db: str, fid: str, wait: float = 0, **what) -> bool:
    """The site's own way: a connection of its own, one change with a note, saved at once. False where the store is held longer
    than `wait` seconds (the site waits half a minute)."""
    conn = sqlite3.connect(db, timeout=wait)
    try:
        assert actions.apply(conn, {"kind": "status", "finding_id": fid, "status": "appealed", "notes": NOTE, "actor": "A person", "at": AT, **what})
        conn.commit()
        return True
    except sqlite3.OperationalError as exc:
        assert "locked" in str(exc)
        return False
    finally:
        conn.close()


@pytest.fixture
def item(tmp_path):
    """(the store's file, one open item of it), after a first run."""
    store = file_store(tmp_path)
    store.ingest_835_paths(denial_files(tmp_path / "feed"))
    store.close()
    db = str(tmp_path / "data" / "remitwatch.sqlite")
    detect.run_detection(db)
    c = sqlite3.connect(db)
    fid = c.execute("SELECT finding_id FROM findings WHERE signal LIKE 'DENIED%' AND status='open'").fetchone()[0]
    c.close()
    return db, fid


def _at(monkeypatch, step: str, when: str, do) -> None:
    """Does `do` once, before or after the run's step of this name."""
    own, done = getattr(detect.Detector, step), []

    def wrapped(self, *a, **kw):
        if when == "before" and not done:
            done.append(1)
            do()
        out = own(self, *a, **kw)
        if when == "after" and not done:
            done.append(1)
            do()
        return out
    monkeypatch.setattr(detect.Detector, step, wrapped)


def _row(db: str, fid: str) -> dict | None:
    """The item as the store holds it, with whether a change on it asks for one more run. No run was held by the self-check: that
    would put the list before the run back, and hide what the save itself did."""
    c = sqlite3.connect(db)
    c.row_factory = sqlite3.Row
    try:
        assert c.execute("SELECT COUNT(*) FROM selfcheck_held").fetchone()[0] == 0
        r = c.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone()
        return dict(r, again=pipeline.people_changed_since_detection(c)) if r else None
    finally:
        c.close()


def _now(db: str, fid: str) -> tuple:
    r = _row(db, fid)
    return r["status"], r["notes"], r["again"]


KEPT, UNTOUCHED = ("appealed", NOTE, True), ("open", None, False)


@pytest.mark.parametrize("when", ["before", "after"])
@pytest.mark.parametrize("step", STEPS)
def test_a_change_saved_during_a_run_is_kept(item, monkeypatch, step, when):
    db, fid = item
    saved, errors = [], []
    monkeypatch.setattr(runlog, "caught", lambda exc, where, *a, **kw: errors.append((where, str(exc))))
    _at(monkeypatch, step, when, lambda: saved.append(_press(db, fid)))
    detect.run_detection(db)
    assert _now(db, fid) == (KEPT if saved[0] else UNTOUCHED)
    assert step not in IN_SAVE or not errors, "no step of the save trips over it"
    if saved[0]:
        before = STEPS.index(step) < STEPS.index("_set_states") or (step, when) == ("_set_states", "before")
        assert _row(db, fid)["work_state"] == ("waiting" if before else "work_now"), "the states read all that was saved before them"
    assert saved == [True] or (step, when) not in FREE, "nobody waits while the rules and the states work"
    assert saved == [False] or (step, when) not in HELD, "nobody writes between the last look at the items and their save"
    if saved[0]:
        monkeypatch.undo()
        detect.run_detection(db)
        r = _row(db, fid)
        assert (r["status"], r["notes"], r["work_state"], r["again"]) == ("appealed", NOTE, "waiting", False), "the next run judges it on the change"


LATE = [("_set_states", "before"), ("_set_states", "after"), ("_after_save_checks", "before")]


@pytest.mark.parametrize("step, when", LATE)
@pytest.mark.parametrize("status, state", [("resolved", "done"), ("lost", "accepted"), ("dismissed", "accepted"), ("in_progress", "work_now")])
def test_an_item_closed_during_a_run_never_holds_the_run(item, monkeypatch, status, state, step, when):
    """The run decided the item's state while it was still To do. The self-check that nothing is both open and closed reads a person's
    later Paid, Lost or Let go as theirs: it does not hold the run, whose new results everybody would then miss until the next."""
    db, fid = item
    _at(monkeypatch, step, when, lambda: _press(db, fid, status=status))
    detect.run_detection(db)
    r = _row(db, fid)                   # (it looks that no run was held)
    assert (r["status"], r["notes"], r["again"]) == (status, NOTE, True)
    assert (step, when) == LATE[-1] or r["work_state"] == state, "its state follows at once"
    monkeypatch.undo()
    detect.run_detection(db)
    r = _row(db, fid)
    assert (r["status"], r["notes"], r["work_state"], r["again"]) == (status, NOTE, state, False)


def test_the_states_are_decided_on_the_store_as_it_is_now(item, monkeypatch):
    """The save fills tables of its own and reads the store beside them, which keeps the store as it was then in view: it lets go of
    that before the states, or what they write first would be refused and they would read the item as it was."""
    db, fid = item
    errors: list[tuple] = []
    monkeypatch.setattr(runlog, "caught", lambda exc, where, *a, **kw: errors.append((where, str(exc))))
    own = detect.Detector._keep_replaced

    def with_a_table(self, *a, **kw):
        out = own(self, *a, **kw)
        self.conn.execute("CREATE TEMP TABLE IF NOT EXISTS of_its_own (k TEXT)")
        self.conn.execute("INSERT INTO temp.of_its_own VALUES ('x')")
        assert self.conn.execute("SELECT status FROM findings WHERE finding_id=?", (fid,)).fetchone()[0] == "open"
        assert _press(db, fid)
        return out
    monkeypatch.setattr(detect.Detector, "_keep_replaced", with_a_table)
    detect.run_detection(db)
    assert not errors and _now(db, fid) == KEPT and _row(db, fid)["work_state"] == "waiting"


def test_a_change_made_while_the_items_are_written_waits_and_lands_on_them(item, monkeypatch):
    db, fid = item
    saved, begun = [], threading.Event()

    def person():
        begun.set()
        saved.append(_press(db, fid, wait=30))
    who = threading.Thread(target=person)

    def press():
        who.start()
        assert begun.wait(10)
        who.join(0.3)
        assert who.is_alive() and not saved, "it waits for the save"
    _at(monkeypatch, "_save_exposure", "before", press)
    detect.run_detection(db)
    who.join(30)
    assert saved == [True] and _now(db, fid) == KEPT


@pytest.mark.parametrize("step, when", [("hook_archive_rules", "after"), ("_set_states", "before"), ("_set_states", "after")])
def test_a_change_on_an_item_the_run_closes_by_itself_stands(item, tmp_path, monkeypatch, step, when):
    """The run finds the line paid on a later remittance and closes the item; meanwhile a person marked it Sent. Where the save had
    read the item by then it stays Sent, with nothing of the automatic Paid on it, and the next run closes it knowing it was Sent.
    A change made earlier is read by the save, which closes the item in this very run."""
    db, fid = item
    store = Store(db)
    store.ingest_835_paths(denial_files(tmp_path / "later", paid_later=True))
    store.close()
    _at(monkeypatch, step, when, lambda: _press(db, fid))
    detect.run_detection(db)
    r = _row(db, fid)
    if step == "hook_archive_rules":
        assert (r["status"], r["prev_status"], r["notes"], r["recovered_cents"]) == ("resolved", "appealed", NOTE, 12780)
        return
    assert (r["status"], r["notes"], r["auto_note"], r["prev_status"], r["recovered_cents"], r["recovered_date"], r["again"]) == (
        "appealed", NOTE, None, None, None, None, True)
    monkeypatch.undo()
    detect.run_detection(db)
    r = _row(db, fid)
    assert (r["status"], r["prev_status"], r["notes"], r["recovered_cents"]) == ("resolved", "appealed", NOTE, 12780)


def test_a_change_on_an_item_whose_money_moves_to_a_new_id_goes_with_it(item, monkeypatch):
    db, fid = item
    old = "a" * 24
    c = sqlite3.connect(db)             # the line was listed under another id before, and somebody had started it
    c.execute("UPDATE findings SET finding_id=?, signal='DENIED_OTHER', status='in_progress', notes='Called once' WHERE finding_id=?", (old, fid))
    c.commit()
    c.close()
    _at(monkeypatch, "_set_states", "after", lambda: _press(db, old))
    detect.run_detection(db)
    assert _row(db, old) is None and _now(db, fid) == KEPT
    c = sqlite3.connect(db)
    assert c.execute("SELECT finding_id, to_status FROM finding_events WHERE kind='manual'").fetchall() == [(fid, "appealed")]
    c.close()


def _another(db: str, fid: str) -> str:
    """An open item nobody worked, which no rule of a run lists: the next run drops it."""
    gone = "b" * 24
    c = sqlite3.connect(db)
    c.row_factory = sqlite3.Row
    r = dict(c.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone(), finding_id=gone, line_key=None, patient_control_number="CB0009990")
    c.execute(f"INSERT INTO findings ({', '.join(r)}) VALUES ({', '.join('?' * len(r))})", tuple(r.values()))
    c.commit()
    c.close()
    return gone


def test_a_change_on_an_item_the_run_would_drop_stops_the_run_and_nothing_is_lost(item, monkeypatch):
    db, fid = item
    gone = _another(db, fid)
    before = _row(db, fid)
    _at(monkeypatch, "_set_states", "after", lambda: _press(db, gone))
    with pytest.raises(detect.ChangedMeanwhile):
        detect.run_detection(db)
    assert _now(db, gone)[:2] == KEPT[:2] and _row(db, fid)["run_id"] == before["run_id"], "the run saved nothing"
    monkeypatch.undo()
    detect.run_detection(db)
    assert _now(db, gone) == ("appealed", NOTE, False), "kept with the person's work, as any item no longer listed"


@pytest.mark.parametrize("how", ["a fax", "an appeal being prepared"])
def test_a_fax_begun_for_an_item_the_run_would_drop_stops_the_run_too(item, monkeypatch, how):
    """The item stays To do until the line takes the fax: nothing on the item itself says that somebody is at work on it."""
    db, fid = item
    gone = _another(db, fid)

    def begins():
        conn = sqlite3.connect(db)
        if how == "a fax":
            actions.apply_fax(conn, {"fax_key": "out:x:1", "direction": "out", "finding_id": gone, "purpose": "appeal", "level": 1,
                                     "status": "sending", "number": "+15555550123", "created_at": AT})
        else:
            conn.execute("INSERT INTO meta (key, value) VALUES (?, ?)", ("fax:prep:" + gone, "{}"))
        conn.commit()
        conn.close()
    _at(monkeypatch, "_set_states", "after", begins)
    with pytest.raises(detect.ChangedMeanwhile):
        detect.run_detection(db)
    monkeypatch.undo()
    detect.run_detection(db)
    assert _row(db, gone), "the next run knows of the fax, and keeps the item"


def test_a_fax_on_file_before_the_run_never_stops_it(item, monkeypatch):
    """Only one begun meanwhile does. The rules knew of this one, so a run that stopped on it would stop every time."""
    db, fid = item
    gone = _another(db, fid)
    c = sqlite3.connect(db)
    actions.apply_fax(c, {"fax_key": "out:x:1", "direction": "out", "finding_id": gone, "purpose": "appeal", "level": 1, "status": "sent",
                          "number": "+15555550123", "created_at": AT, "sent_at": AT})
    c.commit()
    c.close()
    own = detect.Detector._set_states

    def drops(self, rows, moved=None):
        assert any(r["finding_id"] == gone for r in rows)
        rows[:] = [r for r in rows if r["finding_id"] != gone]
        return own(self, rows, moved)
    monkeypatch.setattr(detect.Detector, "_set_states", drops)
    detect.run_detection(db)


@pytest.mark.parametrize("ends", ["stopped by a person's change", "killed"])
def test_a_run_that_ends_before_its_save_leaves_an_items_history_where_it_was(tmp_path, monkeypatch, ends):
    """The line's money gets a new id in the run. Its history, its fax and the reports on it go there with the save, not before: a run
    that ends early would leave the item listed with none of them, and the next run would not know what a person had decided on it
    (here: that the payment the first run closed it on was for another visit)."""
    store = file_store(tmp_path)
    store.ingest_835_paths(denial_files(tmp_path / "feed", paid_later=True))
    store.close()
    db = str(tmp_path / "data" / "remitwatch.sqlite")
    detect.run_detection(db)
    c = sqlite3.connect(db)
    fid = c.execute("SELECT finding_id FROM findings WHERE signal LIKE 'DENIED%' AND status='resolved' AND auto_note IS NOT NULL").fetchone()[0]
    c.close()
    assert _press(db, fid, status="open", notes="That payment was for another visit", at="2099-01-01T00:00:00+00:00")
    old = "a" * 24
    c = sqlite3.connect(db)             # the line was listed under another id until now
    c.execute("UPDATE findings SET finding_id=?, signal='DENIED_OTHER' WHERE finding_id=?", (old, fid))
    c.execute("UPDATE finding_events SET finding_id=? WHERE finding_id=?", (old, fid))
    actions.apply_fax(c, {"fax_key": "out:x:1", "direction": "out", "finding_id": old, "purpose": "appeal", "level": 1, "status": "sent",
                          "number": "+15555550123", "created_at": AT, "sent_at": AT})
    c.execute("""INSERT INTO item_reports (report_id, finding_id, reported_at, who, reason, note, ended_at, ended_how)
                 VALUES ('r1', ?, ?, 'A person', ?, 'Called on Monday', ?, 'changed')""", (old, AT, mistakes.WAITING, AT))
    c.commit()
    c.close()
    tables = ("finding_events", "faxes", "item_reports")

    def under(which: str) -> list[int]:
        c = sqlite3.connect(db)
        try:
            return [c.execute(f"SELECT COUNT(*) FROM {t} WHERE finding_id=?", (which,)).fetchone()[0] for t in tables]
        finally:
            c.close()
    had = under(old)
    assert all(had) and under(fid) == [0, 0, 0]

    def stop():
        raise detect.ChangedMeanwhile("stopped") if ends.startswith("stopped") else SystemExit(9)
    _at(monkeypatch, "_changed_meanwhile", "before", stop)
    with pytest.raises((detect.ChangedMeanwhile, SystemExit)):
        detect.run_detection(db)
    assert under(old) == had and under(fid) == [0, 0, 0] and _row(db, old)["status"] == "open"
    monkeypatch.undo()
    detect.run_detection(db)
    assert under(old) == [0, 0, 0] and all(a >= b for a, b in zip(under(fid), had))
    r = _row(db, fid)
    assert _row(db, old) is None and (r["status"], r["auto_note"]) == ("open", None), "the person's decision stands"


def test_the_states_read_what_was_recorded_on_an_item_under_its_older_ids(item):
    """Its history in the order of time whatever id a line stands under, its faxes and the report in force; and a claim's chase whose
    history goes to its heir is not read as the one that handed another item its Started."""
    db, fid = item
    old, older = "a" * 24, "c" * 24
    c = sqlite3.connect(db)
    c.row_factory = sqlite3.Row
    c.execute("DELETE FROM finding_events")
    for day, which, to in ((3, older, "in_progress"), (4, fid, "open"), (5, old, "appealed")):
        c.execute("INSERT INTO finding_events (finding_id, at, kind, to_status, actor) VALUES (?, ?, 'manual', ?, 'A person')",
                  (which, f"2026-11-0{day}T15:00:00+00:00", to))
        actions.apply_fax(c, {"fax_key": f"out:x:{day}", "direction": "out", "finding_id": which, "purpose": "appeal", "level": 1, "status": "sent",
                              "number": "+15555550123", "created_at": f"2026-11-0{day}T15:00:00+00:00"})
    c.execute("INSERT INTO item_reports (report_id, finding_id, reported_at, who, reason) VALUES ('r1', ?, ?, 'A person', ?)", (old, AT, mistakes.WAITING))
    f = dict(c.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone(), status="appealed", status_changed_at=AT)
    got = states._rw(c, [f], {older: old, old: fid})[fid]
    assert [e["to"] for e in got["events"]] == ["in_progress", "open", "appealed"]
    assert [x["finding_id"] for x in got["faxes"]] == [fid] * 3 and got["report"]["report_id"] == "r1"
    alone = states._rw(c, [f])[fid]
    assert [e["to"] for e in alone["events"]] == ["open"] and len(alone["faxes"]) == 1 and "report" not in alone
    c.execute("UPDATE findings SET finding_id=?, status='appealed' WHERE finding_id=?", (old, fid))        # the chase, still under its old id
    started = dict(f, finding_id="d" * 24, status="in_progress")
    assert states._handoff_of(c, started, [])["handed"] and not states._handoff_of(c, started, [], {old: fid})["handed"]
    c.close()


def test_a_change_with_no_note_leaves_the_note_of_the_item_it_moves_to(tmp_path):
    """A review folded into one on file: the person marked the old one Sent and typed nothing. The one on file keeps its own note, as it
    would had they pressed a moment later; a note they did type goes with their change."""
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute(f"CREATE TABLE findings (finding_id TEXT, {', '.join(detect.PEOPLES)})")
    db.execute("INSERT INTO findings (finding_id, status, notes) VALUES ('old', 'appealed', 'An old note')")
    was = {"old": dict.fromkeys(detect.PEOPLES), "file": dict.fromkeys(detect.PEOPLES)}
    was["old"].update(status="open", notes="An old note")
    for typed, note in ((None, "Its own note"), ("Sent today", "Sent today")):
        row = dict(dict.fromkeys(detect.PEOPLES), finding_id="file", status="in_progress", notes="Its own note")
        if typed:
            db.execute("UPDATE findings SET notes=? WHERE finding_id='old'", (typed,))
        detect.Detector._changed_meanwhile(SimpleNamespace(conn=db), [row], was, {"old": "file"})
        assert (row["status"], row["notes"]) == ("appealed", note)
    db.close()


def test_a_report_that_an_item_is_already_worked_keeps_where_it_put_the_item(item, monkeypatch):
    """"Already worked or paid?" moves the item off the list at once, before any run: a run that was at its states then does not
    bring it back for the time until the next."""
    db, fid = item

    def report():
        conn = sqlite3.connect(db)
        assert mistakes.apply_report(conn, {"finding_id": fid, "reason": mistakes.WAITING, "note": "Called on Monday", "actor": "A person", "at": AT})
        conn.commit()
        conn.close()
        now.append(_row(db, fid))
    now: list[dict] = []
    _at(monkeypatch, "_set_states", "after", report)
    detect.run_detection(db)
    r = _row(db, fid)
    told = ("status", "notes", "work_state", "follow_up_on", "state_basis", "state_rule")
    assert now[0]["work_state"] == "waiting" and now[0]["follow_up_on"] and [r[k] for k in told] == [now[0][k] for k in told]


def test_a_change_saved_as_a_step_of_the_save_fails_is_kept_too(item, monkeypatch):
    """A step that fails is contained by giving up what was not saved yet; the rest of the save goes on."""
    db, fid = item

    def fails(conn):
        raise ValueError("the days of the claims sent could not be read")
    monkeypatch.setattr(states, "save_span_837", fails)
    _at(monkeypatch, "_set_states", "after", lambda: _press(db, fid))
    detect.run_detection(db)
    assert _now(db, fid) == KEPT


def test_a_change_saved_as_the_checks_read_for_their_record_does_not_stop_them(item, monkeypatch):
    """The checks' record of what left the list reads each item's facts through tables of its own, then writes: it lets go of the store
    as it was then in view first. Else its write was refused, and the Data tab said that the checks could not run."""
    db, fid = item
    assert _press(db, fid, status="dismissed", notes="Already paid")
    own, errors, saved = hindsight._acted_since, [], []

    def reads(conn, *a, **kw):
        out = own(conn, *a, **kw)
        saved.append(_press(db, fid, status="in_progress"))
        return out
    monkeypatch.setattr(hindsight, "_acted_since", reads)
    monkeypatch.setattr(runlog, "caught", lambda exc, where, *a, **kw: errors.append((where, str(exc))))
    detect.run_detection(db)
    assert saved == [True] and not errors and _now(db, fid) == ("in_progress", NOTE, True)


def test_a_change_saved_as_a_closed_items_state_is_decided_again_is_kept(item, monkeypatch):
    """The item was closed while the save worked, so its state is decided once more after it; the person takes that back in the very
    moment. No write is refused, and the item is not given the state of the status it had."""
    db, fid = item
    _at(monkeypatch, "_set_states", "after", lambda: _press(db, fid, status="resolved", notes="Paid by check"))
    own, errors, saved = states.states_of, [], []

    def decides(conn, items, **kw):
        items = list(items)
        got = own(conn, items, **kw)
        if [(f["finding_id"], f["status"]) for f in items] == [(fid, "resolved")]:
            saved.append(_press(db, fid, status="in_progress", notes="Not paid after all"))
        return got
    monkeypatch.setattr(states, "states_of", decides)
    monkeypatch.setattr(runlog, "caught", lambda exc, where, *a, **kw: errors.append((where, str(exc))))
    detect.run_detection(db)
    assert saved == [True] and not errors
    row = _row(db, fid)
    assert (row["status"], row["notes"]) == ("in_progress", "Not paid after all") and row["work_state"] != "done"


def test_what_nobody_changed_is_written_as_the_run_found_it(item, monkeypatch):
    """One item changed by a person: every other row, and every other column of that one, is the run's."""
    db, fid = item
    detect.run_detection(db)
    c = sqlite3.connect(db)
    c.row_factory = sqlite3.Row
    plain = {r["finding_id"]: dict(r) for r in c.execute("SELECT * FROM findings")}
    _at(monkeypatch, "_set_states", "after", lambda: _press(db, fid))
    detect.run_detection(db)
    after = {r["finding_id"]: dict(r) for r in c.execute("SELECT * FROM findings")}
    c.close()
    moving = {"run_id", "last_seen"}
    changed = {(f, k) for f in plain for k, v in plain[f].items() if k not in moving and after[f][k] != v}
    assert set(after) == set(plain) and changed == {(fid, k) for k in ("status", "notes", "status_changed_at", "appealed_at")}
