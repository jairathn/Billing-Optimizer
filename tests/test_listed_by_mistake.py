"""
"Already worked or paid?" (remitwatch.mistakes): a biller's one click that an item on a list was already worked or paid
(the owner, 1 Dec 2026). It takes the item off everyone's list at once as that person's decision, through the status
machinery every person's decision goes through, on both hosts (a server's store; Vercel's journal, its dashboard copy and
the store image the next run folds the journal into); no later run overwrites it; "Put it back on the list" undoes it; it
is counted apart as "Listed by mistake" (never recovered, written off, lost or given up), by reason, week by week and by
pattern with the similar items still on Work now and the worklist filter that lists exactly them; a still-listed similar
item carries a hint; and the spot checks' "already worked" and "already paid" answers count too.

Every patient, claim, check, payer, person and amount here is invented. The world: thirty paid visits for a rate, three
denials alike (Anthem / BCBS, 99213, CO-197) and four that differ in one part each (the code, the CARC group, the reason,
the payer). The 835s are written straight into the store's tables (tests/test_ema_pages._remit); the Detector runs as
the cycle runs it, on a fixed day.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import sqlite3
from urllib.parse import quote

import pytest

from remitwatch import actions, api_results, cloud, mistakes, results
from remitwatch import ema_ledger as el
from remitwatch.detect import Detector, ensure_schema
from remitwatch.state import LocalState
from remitwatch.store import Store
from tests import ema_fixtures as F
from tests.test_ema_pages import XHR, _remit, _site

TODAY = "2026-05-03"
S = "2026-03-02"
CATS = "denial,bundling,downcoding,underpayment"
STAFF, OTHER = "Quorvalda Tisbenwick", "Inés Zoë-Müller"        # invented billers
ALIKE = (11, 12, 13)            # Anthem / BCBS, 99213, CO-197: one pattern
DIFFER = {21: "code", 31: "carc group", 41: "signal", 51: "payer"}


def as_person(name: str) -> dict:
    return dict(XHR, **{"X-RemitWatch-Person": quote(name)})


def build_world(path: str) -> None:
    store = Store(path)
    try:
        for i in range(100, 130):          # the payer's own rate for each code
            _remit(store, trace=F.check_no(i), paid_on="2026-03-20",
                   claims=[{"pcn": F.claim_id(i), "lines": [(S, "99213", 150, 80, [("CO", "45", 70)]), (S, "99214", 200, 120, [("CO", "45", 80)])]}])
        for i in ALIKE:
            _remit(store, trace=F.check_no(i), paid_on="2026-03-28", claims=[{"pcn": F.claim_id(i), "lines": [(S, "99213", 150, 0, [("CO", "197", 150)])]}])
        _remit(store, trace=F.check_no(21), paid_on="2026-03-28", claims=[{"pcn": F.claim_id(21), "lines": [(S, "99214", 200, 0, [("CO", "197", 200)])]}])
        _remit(store, trace=F.check_no(31), paid_on="2026-03-28", claims=[{"pcn": F.claim_id(31), "lines": [(S, "99213", 150, 0, [("OA", "197", 150)])]}])
        _remit(store, trace=F.check_no(41), paid_on="2026-03-28", claims=[{"pcn": F.claim_id(41), "lines": [(S, "99213", 150, 0, [("CO", "16", 150)])]}])
        _remit(store, trace=F.check_no(51), paid_on="2026-03-28", payer="TESTCARE HEALTH",
               claims=[{"pcn": F.claim_id(51), "lines": [(S, "99213", 150, 0, [("CO", "197", 150)])]}])
        store.conn.execute("UPDATE lines SET allowed_cents=paid_cents WHERE paid_cents > 0")
        store.conn.commit()
        det = Detector(store, run_id="m1", today=TODAY)
        det.run()
        # the run happened a minute ago: a status set in a test is later than the run's start, as it always is on a site
        c, ago = store.conn, (dt.datetime.fromisoformat(det.now) - dt.timedelta(minutes=1)).isoformat(timespec="seconds")
        for col in ("status_changed_at", "last_seen"):
            c.execute(f"UPDATE findings SET {col}=? WHERE {col}=?", (ago, det.now))
        c.execute("UPDATE detection_runs SET started_at=? WHERE started_at=?", (ago, det.now))
        c.commit()
    finally:
        store.close()
    el.Ledger.open(os.path.join(os.path.dirname(path), "ema_ledger.sqlite")).close()


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    old = {k: os.environ.get(k) for k in ("REMITWATCH_MODE", "REMITWATCH_EMA_STRICT")}
    os.environ["REMITWATCH_MODE"] = "server"
    os.environ["REMITWATCH_EMA_STRICT"] = "1"
    try:
        d = tmp_path_factory.mktemp("mistakes")
        path = str(d / "store.sqlite")
        build_world(path)
        yield path
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


@pytest.fixture(params=["server", "serverless"])
def site(request, world, tmp_path, monkeypatch):
    return _site(world, tmp_path, monkeypatch, request.param)


@pytest.fixture()
def server(world, tmp_path, monkeypatch):
    return _site(world, tmp_path, monkeypatch, "server")


def _items(site, **params) -> list[dict]:
    p = {"status": "all", "limit": 2000}
    p.update(params)
    r = site.c.get("/api/findings", params=p)
    assert r.status_code == 200, r.text
    return r.json()["items"]


def _todo(site) -> set[str]:
    return {i["finding_id"] for i in _items(site, category=CATS, live=1, state="todo")}


def ids_of(site) -> dict:
    """The world's items by what they are: 'alike' (three), and one for each way of differing."""
    conn = sqlite3.connect(site.db)
    try:
        out: dict = {"alike": []}
        for fid, pcn in conn.execute("SELECT finding_id, patient_control_number FROM findings ORDER BY patient_control_number"):
            n = next((k for k in list(ALIKE) + list(DIFFER) if pcn == F.claim_id(k)), None)
            if n in ALIKE:
                out["alike"].append(fid)
            elif n in DIFFER:
                out[DIFFER[n]] = fid
        assert len(out["alike"]) == 3 and set(DIFFER.values()) <= set(out), out
        return out
    finally:
        conn.close()


def _report(site, fid, reason, who=STAFF, **body):
    return site.c.post(f"/api/findings/{fid}/report", json=dict(body, reason=reason), headers=as_person(who))


def _journal(site) -> list[dict]:
    return [a for _n, a in cloud.read_actions(LocalState(str(site.tmp / "state")))]


def _copy_or_store(site) -> sqlite3.Connection:
    """The copy the site reads: the server's store, or Vercel's dashboard copy as this instance holds it."""
    if site.mode == "server":
        return sqlite3.connect(site.db)
    conn = cloud.SERVING_COPY.connection()
    conn.row_factory = None
    return conn


# ======================================================================================== each choice, on both hosts
@pytest.mark.parametrize("reason", list(mistakes.REASONS))
def test_each_choice_takes_the_item_off_work_now_at_once_as_a_persons_decision(site, reason):
    ids = ids_of(site)
    fid = ids["alike"][0]
    assert fid in _todo(site)
    note = "Called the payer: reprocessing" if reason != "other" else "Billed twice under two claim numbers"
    r = _report(site, fid, reason, note=note, seen_status="open")
    assert r.status_code == 200, r.text
    # off Work now, its tile and its count, at once, for everyone
    assert fid not in _todo(site)
    want = "waiting" if reason == mistakes.WAITING else "done"
    row = next(i for i in _items(site, category=CATS, live=1, state=want) if i["finding_id"] == fid)
    # every choice that says nothing more is to be done is Paid with $0.00 recovered; waiting on the payer is Sent
    assert row["work_state"] == want and row["status"] == mistakes.status_of(reason) == ("appealed" if reason == mistakes.WAITING else "resolved")
    if reason == mistakes.WAITING:
        assert row["follow_up_on"] == (dt.date.fromisoformat(TODAY) + dt.timedelta(days=30)).isoformat()      # 30 days unless picked
    assert row["state_basis"].startswith(f"Listed by mistake: {STAFF} said on ")
    assert "reprocessing" not in row["state_basis"] and "twice" not in row["state_basis"]          # never the note in a basis
    # the item's panel: the report in force, nothing to report again, and the person's name in its history
    d = site.c.get(f"/api/findings/{fid}").json()
    assert d["report"]["reason"] == reason and d["report"]["who"] == STAFF and d["report"]["note"] == note and d["reportable"] is False
    e = next(x for x in d["events"] if x["kind"] == "manual")
    assert (e["actor"], e["to_status"], e["by"]) == (STAFF, mistakes.status_of(reason), STAFF)
    assert e["note"].startswith(f"Listed by mistake: {mistakes.REASONS[reason]}") and note in e["note"]
    if reason == "patient":
        assert "billed to the patient" in e["note"]
    # nothing recovered: a report is never a Paid with money (a Sent has no recovery at all)
    assert d["finding"]["recovered_cents"] == (None if reason == mistakes.WAITING else 0)
    # the decision log has the person's decision with its reason (the drawer's "Why did this change?")
    conn = _copy_or_store(site)
    try:
        dec = conn.execute("SELECT kind, rule, rule_version, change, evidence FROM item_decisions WHERE finding_id=? AND kind='reported'",
                           (fid,)).fetchall()
        assert len(dec) == 1 and dec[0][1] == f"person:report:{reason}" and dec[0][2] == mistakes.VERSION
        assert note.split()[0] not in dec[0][3] + dec[0][4] and STAFF not in dec[0][4]
        rep = conn.execute("SELECT reason, who, note, signal, payer_group, procedure_code, carc_group, cents, rule, rule_version, source "
                           "FROM item_reports WHERE finding_id=?", (fid,)).fetchall()
        assert rep == [(reason, STAFF, note, "DENIED_AUTH", "Anthem / BCBS", "99213", "CO", 8000, "detect:denied_auth", rep[0][9], "button")]
        assert rep[0][9]                                   # the version of the run that listed it
    finally:
        conn.close()
    if site.mode == "serverless":
        # on Vercel the report is a journal entry under the person's name; the next run folds it into the store
        got = [a for a in _journal(site) if a.get("kind") == "report" and a.get("finding_id") == fid]
        assert len(got) == 1 and got[0]["actor"] == STAFF and got[0]["reason"] == reason and got[0]["seen"] == "open"


def test_something_else_needs_a_note_and_a_bad_choice_day_or_note_is_refused(site):
    fid = ids_of(site)["alike"][0]
    refused = [({"reason": "other"}, "short note"), ({"reason": "other", "note": "   "}, "short note"), ({"reason": "already"}, "Pick what happened"),
               ({}, "Pick what happened"), ({"reason": "paid", "note": 7}, "must be text"),
               ({"reason": "paid", "note": "x" * (mistakes.NOTE_MAX + 1)}, "at most 5,000"),
               ({"reason": "worked_waiting", "follow_up_on": TODAY}, "after today"),
               ({"reason": "worked_waiting", "follow_up_on": "2026-02-30"}, "after today"),
               ({"reason": "worked_waiting", "follow_up_on": "2027-06-01"}, "within a year"),
               ({"reason": "paid", "seen_status": "nonsense"}, "could not be read")]
    for body, words in refused:
        r = site.c.post(f"/api/findings/{fid}/report", json=body, headers=as_person(STAFF))
        assert r.status_code == 400 and words in r.json()["detail"], (body, r.text)
    assert fid in _todo(site)                                      # nothing was changed by a refusal
    assert site.c.post("/api/findings/nope/report", json={"reason": "paid"}, headers=XHR).status_code == 404
    assert site.c.post(f"/api/findings/{fid}/report", json={"reason": "paid"}).status_code in (400, 403)   # a page's own request only
    # an item that is not on a list (done, accepted) is not reported: its page showed no button
    assert _report(site, fid, "paid").status_code == 200
    again = _report(site, fid, "paid_right", seen_status="resolved")
    assert again.status_code == 400 and again.json()["code"] == "not_listed"


def test_a_waiting_report_returns_on_its_day_when_no_answer_came(site):
    """Before any run: the follow-up day the person picked (or 30 days) is the day the item is back on Work now and among the
    follow-ups due, on both hosts, as the lists read the day (the next run decides it again with the payer's answers)."""
    fid = ids_of(site)["alike"][1]
    day = (dt.date.fromisoformat(TODAY) + dt.timedelta(days=12)).isoformat()
    assert _report(site, fid, "worked_waiting", follow_up_on=day, note="appeal faxed by hand").status_code == 200
    assert fid not in _todo(site)
    assert fid in {i["finding_id"] for i in _items(site, category=CATS, live=1, state="waiting")}
    site.api._day = lambda off: (dt.date.fromisoformat(day) + dt.timedelta(days=off - 1)).isoformat()    # the day before
    assert fid not in _todo(site)
    site.api._day = lambda off: (dt.date.fromisoformat(day) + dt.timedelta(days=off)).isoformat()        # its day
    assert fid in _todo(site)
    assert fid in {i["finding_id"] for i in _items(site, category=CATS, live=1, state="followup_due")}
    row = next(i for i in _items(site, category=CATS, live=1, state="todo") if i["finding_id"] == fid)
    assert row["work_state"] == "work_now" and row["follow_up_on"] == day
    assert site.c.get(f"/api/findings/{fid}").json()["finding"]["work_state"] == "work_now"


def test_put_back_on_the_list_undoes_it_and_is_recorded_too(site):
    ids = ids_of(site)
    fid = ids["alike"][0]
    before = next(i for i in _items(site, category=CATS, live=1, state="todo") if i["finding_id"] == fid)
    assert _report(site, fid, "paid", note="EMA shows the check").status_code == 200
    rid = site.c.get(f"/api/findings/{fid}").json()["report"]["report_id"]
    r = site.c.post(f"/api/findings/{fid}/report/undo", json={"report_id": rid}, headers=as_person(OTHER))
    assert r.status_code == 200, r.text
    assert fid in _todo(site)
    after = next(i for i in _items(site, category=CATS, live=1, state="todo") if i["finding_id"] == fid)
    assert (after["status"], after["work_state"]) == (before["status"], before["work_state"]) == ("open", "work_now")
    d = site.c.get(f"/api/findings/{fid}").json()
    assert d["report"] is None and d["reportable"] is True
    # the history keeps both, newest first: the put-back is an Undo line, and the report's own line is kept as undone
    # (release brief of 4 Dec, (b): neither counts as anyone's work)
    lines = [x for x in d["events"] if x["kind"] in ("manual", "undo", "undone")]
    assert [(m["kind"], m["to_status"], m["actor"]) for m in lines] == [("undo", "open", OTHER), ("undone", "resolved", STAFF)]
    assert lines[0]["note"].startswith("Put back on the list") and lines[1]["note"].startswith("Listed by mistake")
    conn = _copy_or_store(site)
    try:
        row = conn.execute("SELECT undone_by, undone_at IS NOT NULL, ended_how FROM item_reports WHERE report_id=?", (rid,)).fetchone()
        assert row == (OTHER, 1, "undone")
        kinds = [r[0] for r in conn.execute("SELECT kind FROM item_decisions WHERE finding_id=? ORDER BY id", (fid,))]
        assert kinds[-2:] == ["reported", "report_undone"]
    finally:
        conn.close()
    # nothing left to put back: said, nothing changed
    again = site.c.post(f"/api/findings/{fid}/report/undo", json={}, headers=XHR)
    assert again.status_code == 409 and "Nothing to put back" in again.json()["detail"]
    # and it can be reported again; counted once
    assert _report(site, fid, "worked_done").status_code == 200
    conn = _copy_or_store(site)
    try:
        counted = mistakes.counted(conn)
    finally:
        conn.close()
    assert [(c["finding_id"], c["reason"]) for c in counted] == [(fid, "worked_done")]


def test_two_people_reporting_at_once_the_later_wins_and_both_are_recorded(site):
    fid = ids_of(site)["alike"][0]
    assert _report(site, fid, "paid", who=STAFF, seen_status="open").status_code == 200
    # the second person's page still showed it open: their report is the later decision, never refused
    r = _report(site, fid, "worked_done", who=OTHER, seen_status="open", note="appeal in EMA")
    assert r.status_code == 200, r.text
    d = site.c.get(f"/api/findings/{fid}").json()
    assert d["report"]["reason"] == "worked_done" and d["report"]["who"] == OTHER
    assert [(m["actor"], m["to_status"]) for m in d["events"] if m["kind"] == "manual"] == [(OTHER, "resolved"), (STAFF, "resolved")]
    conn = _copy_or_store(site)
    try:
        rows = conn.execute("SELECT who, reason, ended_how FROM item_reports WHERE finding_id=? ORDER BY reported_at, rowid", (fid,)).fetchall()
        assert rows == [(STAFF, "paid", "changed"), (OTHER, "worked_done", None)]
        assert [(c["finding_id"], c["reason"]) for c in mistakes.counted(conn)] == [(fid, "worked_done")]       # one item, once
    finally:
        conn.close()
    # put back: the list it came from, never the first report's status
    assert site.c.post(f"/api/findings/{fid}/report/undo", json={}, headers=XHR).status_code == 200
    assert fid in _todo(site)
    conn = _copy_or_store(site)
    try:
        assert mistakes.counted(conn) == []
    finally:
        conn.close()


def test_a_report_racing_a_status_change_the_later_wins_and_both_are_recorded(site):
    fid = ids_of(site)["alike"][2]
    # a Started set first, then a report from a page drawn before it: the report is later and wins
    assert site.c.post(f"/api/findings/{fid}/status", json={"status": "in_progress", "seen_status": "open"}, headers=as_person(OTHER)).status_code == 200
    assert _report(site, fid, "paid", who=STAFF, seen_status="open").status_code == 200
    d = site.c.get(f"/api/findings/{fid}").json()
    assert d["finding"]["status"] == "resolved" and d["report"]["reason"] == "paid"
    assert [(m["actor"], m["to_status"]) for m in d["events"] if m["kind"] == "manual"] == [(STAFF, "resolved"), (OTHER, "in_progress")]
    # a status set after a report (a page that showed the report: it is the later decision) wins too; the report stays on
    # record, ended, and still counts as the person's word when they made it
    assert site.c.post(f"/api/findings/{fid}/status", json={"status": "in_progress", "seen_status": "resolved"}, headers=as_person(OTHER)).status_code == 200
    d = site.c.get(f"/api/findings/{fid}").json()
    assert d["finding"]["status"] == "in_progress" and d["report"] is None
    assert fid in _todo(site)
    conn = _copy_or_store(site)
    try:
        assert conn.execute("SELECT ended_how FROM item_reports WHERE finding_id=?", (fid,)).fetchall() == [("changed",)]
    finally:
        conn.close()


def test_journal_entries_folded_in_their_order_the_later_wins_and_both_are_recorded(world, tmp_path):
    """On Vercel two instances can each journal a decision on the same item before either has seen the other's: the run
    folds them in the order they were made, the later wins, both are in the item's history (cloud.apply_actions)."""
    db = str(tmp_path / "s.sqlite")
    shutil.copy(world, db)
    conn = sqlite3.connect(db)
    try:
        fid = conn.execute("SELECT finding_id FROM findings WHERE patient_control_number=?", (F.claim_id(11),)).fetchone()[0]
        t1, t2, t3 = "2026-05-03T15:00:00+00:00", "2026-05-03T15:00:05+00:00", "2026-05-03T15:00:09+00:00"
        entries = [("a1", {"kind": "report", "finding_id": fid, "reason": "paid", "actor": STAFF, "at": t1, "seen": "open", "entry": "e1"}),
                   ("a2", {"kind": "status", "finding_id": fid, "status": "appealed", "notes": "appeal faxed", "actor": OTHER, "at": t2,
                           "seen": "open", "entry": "e2"}),
                   ("a3", {"kind": "report", "finding_id": fid, "reason": "not_owed", "actor": OTHER, "at": t3, "seen": "appealed", "entry": "e3"})]
        done, left, wrote = cloud.apply_actions(conn, entries)
        conn.row_factory = None                 # (actions.apply_status sets Row on the connection it is given)
        assert done == ["a1", "a2", "a3"] and not left and wrote
        st = conn.execute("SELECT status FROM findings WHERE finding_id=?", (fid,)).fetchone()[0]
        assert st == "resolved"
        rows = conn.execute("SELECT report_id, reason, ended_how FROM item_reports WHERE finding_id=? ORDER BY reported_at", (fid,)).fetchall()
        assert rows == [("e1", "paid", "changed"), ("e3", "not_owed", None)]
        hist = conn.execute("SELECT to_status, actor FROM finding_events WHERE finding_id=? AND kind='manual' ORDER BY id", (fid,)).fetchall()
        assert hist == [("resolved", STAFF), ("appealed", OTHER), ("resolved", OTHER)]
        # read again (a journal entry applied twice): nothing changes
        cloud.apply_actions(conn, entries)
        conn.row_factory = None
        assert conn.execute("SELECT COUNT(*) FROM item_reports").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM finding_events WHERE finding_id=? AND kind='manual'", (fid,)).fetchone()[0] == 3
    finally:
        conn.close()


# ====================================================================== later runs, on both kinds of store (rules only)
REPORT_AT = "2026-05-03T16:00:00+00:00"


def store_of(kind: str, world: str, tmp_path) -> Store:
    """The world as a server's file store, or as the compact in-memory image a serverless run loads (Store.from_bytes)."""
    path = str(tmp_path / f"{kind}.sqlite")
    shutil.copy(world, path)
    if kind == "file":
        return Store(path)
    c = sqlite3.connect(path)
    c.execute("PRAGMA journal_mode=DELETE")
    c.close()
    with open(path, "rb") as fh:
        store = Store.from_bytes(bytearray(fh.read()))
    ensure_schema(store.conn)
    return store


def _fid(conn, n: int) -> str:
    return conn.execute("SELECT finding_id FROM findings WHERE patient_control_number=? AND COALESCE(stale,0)=0 ORDER BY first_seen LIMIT 1",
                        (F.claim_id(n),)).fetchone()[0]


def _row(conn, fid: str) -> dict:
    cur = conn.execute("SELECT status, work_state, follow_up_on, state_rule, recovered_cents, state_basis FROM findings WHERE finding_id=?", (fid,))
    return dict(zip([d[0] for d in cur.description], cur.fetchone()))


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def test_a_later_run_keeps_the_persons_decision_and_a_waiting_report_returns_with_no_answer(kind, world, tmp_path):
    store = store_of(kind, world, tmp_path)
    try:
        c = store.conn
        done, wait = _fid(c, 11), _fid(c, 12)
        assert actions.apply(c, {"kind": "report", "finding_id": done, "reason": "paid", "actor": STAFF, "at": REPORT_AT, "seen": "open"})
        assert actions.apply(c, {"kind": "report", "finding_id": wait, "reason": "worked_waiting", "follow_up_on": "2026-06-02",
                                 "actor": OTHER, "at": REPORT_AT, "seen": "open", "note": "corrected claim sent in EMA"})
        c.commit()
        Detector(store, run_id="m2", today="2026-05-10").run()
        c.row_factory = None
        d, w = _row(c, done), _row(c, wait)
        assert (d["status"], d["work_state"], d["state_rule"], d["recovered_cents"]) == ("resolved", "done", "person_reported", 0)
        assert (w["status"], w["work_state"], w["follow_up_on"], w["state_rule"]) == ("appealed", "waiting", "2026-06-02", "person_reported_waiting")
        assert "corrected claim" not in (w["state_basis"] or "")
        # the follow-up day comes with no answer from the payer: back on Work now, as a follow-up
        Detector(store, run_id="m3", today="2026-06-02").run()
        c.row_factory = None
        w = _row(c, wait)
        assert (w["status"], w["work_state"], w["state_rule"], w["follow_up_on"]) == ("appealed", "work_now", "person_reported_follow_up", "2026-06-02")
        assert w["state_basis"].endswith("no answer from the payer by Jun 2, 2026: follow up")
        assert _row(c, done)["work_state"] == "done"            # the person's decision stands, run after run
        # the person's decision is never an automatic change in the decision log, and no run wrote its status
        assert not c.execute("SELECT 1 FROM finding_events WHERE finding_id IN (?, ?) AND actor='system' AND kind IN ('reopened', 'paid_on_later_remit')",
                             (done, wait)).fetchone()
    finally:
        store.close()


@pytest.mark.parametrize("paid", [0, 80], ids=["denied_again", "paid"])
def test_a_waiting_report_stays_away_when_a_payer_answer_dated_after_it_comes(kind, world, tmp_path, paid):
    store = store_of(kind, world, tmp_path)
    try:
        c = store.conn
        wait = _fid(c, 12)
        assert actions.apply(c, {"kind": "report", "finding_id": wait, "reason": "worked_waiting", "follow_up_on": "2026-06-02",
                                 "actor": OTHER, "at": REPORT_AT, "seen": "open"})
        c.commit()
        # the payer answers the claim again on May 20, after the report: denied again, or paid
        adj = [("CO", "197", 150)] if not paid else [("CO", "45", 70)]
        _remit(store, trace=F.check_no(612), paid_on="2026-05-20", claims=[{"pcn": F.claim_id(12), "lines": [(S, "99213", 150, paid, adj)]}])
        store.conn.execute("UPDATE lines SET allowed_cents=paid_cents WHERE paid_cents > 0 AND allowed_cents IS NULL")
        store.conn.commit()
        Detector(store, run_id="m4", today="2026-06-05").run()
        c.row_factory = None
        w = _row(c, wait)
        # past the follow-up day, and it stays off the lists: the payer answered the work. A payment closes the report's
        # Sent as Paid, as it closes any person's Sent (detect.save): that money is the payer's, counted after the flag
        if paid:
            assert (w["status"], w["work_state"], w["state_rule"]) == ("resolved", "done", "auto_closed"), w
            assert w["recovered_cents"] == 8000
        else:
            assert (w["status"], w["work_state"], w["state_rule"]) == ("appealed", "done", "person_reported_answered"), w
            assert "the payer answered on May 20, 2026 (answered CO-197)" in w["state_basis"]
        # either way it is still counted as listed by mistake: the person's word when they made it
        assert [r["finding_id"] for r in mistakes.counted(c)] == [wait]
        if not paid:
            # the new denial is listed as an item of its own: nothing it says is lost
            new = c.execute("""SELECT work_state FROM findings WHERE patient_control_number=? AND finding_id <> ? AND COALESCE(stale,0)=0
                               AND payment_date='2026-05-20'""", (F.claim_id(12), wait)).fetchall()
            assert new and new[0][0] == "work_now"
    finally:
        store.close()


def test_the_report_follows_the_items_money_to_its_new_id(world, tmp_path):
    """When new information gives the item's money a new id (detect.carry_to_heirs), the report goes with it: the heir is
    decided by it in the same run, never listed again as new work."""
    store = store_of("file", world, tmp_path)
    try:
        c = store.conn
        fid = _fid(c, 13)
        assert actions.apply(c, {"kind": "report", "finding_id": fid, "reason": "not_owed", "actor": STAFF, "at": REPORT_AT, "seen": "open"})
        c.execute("INSERT INTO finding_heirs (old_id, new_id, at, run_id) VALUES (?, 'f' || ?, ?, 'x')", (fid, fid[:23], REPORT_AT)) \
            if c.execute("SELECT 1 FROM sqlite_master WHERE name='finding_heirs'").fetchone() else None
        from remitwatch.detect import carry_to_heirs
        c.execute("UPDATE findings SET finding_id='f' || substr(finding_id, 1, 23) WHERE finding_id=?", (fid,))
        carry_to_heirs(c, [(fid, "f" + fid[:23])], REPORT_AT, "x")
        c.commit()
        assert c.execute("SELECT finding_id FROM item_reports").fetchall()[0][0] == "f" + fid[:23]
    finally:
        store.close()


# ======================================================================================================= the counting
def test_a_report_is_counted_apart_never_recovered_written_off_lost_or_given_up(world, tmp_path):
    store = store_of("file", world, tmp_path)
    try:
        c = store.conn
        a1, a2, other_payer = _fid(c, 11), _fid(c, 12), _fid(c, 51)
        # EMA wrote off the money on two lines nobody decided: given up without a decision, until a person says otherwise
        c.execute("UPDATE findings SET written_off_cents=shortfall_cents, written_off_on='2026-04-01' WHERE finding_id IN (?, ?)", (a1, a2))
        c.commit()
        live = results.live_figures(c, "2026-05-10")
        assert live["given_up"]["n"] == 2
        results.refresh(c, today="2026-05-03", force=True)          # the run of the day: the items were on Work now
        assert actions.apply(c, {"kind": "report", "finding_id": a1, "reason": "paid", "actor": STAFF, "at": REPORT_AT, "seen": "open"})
        assert actions.apply(c, {"kind": "report", "finding_id": other_payer, "reason": "worked_done", "actor": STAFF, "at": REPORT_AT,
                                 "seen": "open"})
        c.commit()
        live = results.live_figures(c, "2026-05-10")
        assert live["given_up"]["n"] == 1                         # a report is a person's decision: never given up without one
        Detector(store, run_id="m5", today="2026-10-01").run()      # past the Testcare item's window: it would have expired
        c.row_factory = None
        assert _row(c, other_payer)["work_state"] == "done"        # the person's word stands: never lost to the deadline
        c.execute("UPDATE findings SET written_off_cents=shortfall_cents, written_off_on='2026-04-01' WHERE finding_id IN (?, ?)", (a1, a2))
        c.commit()
        res = results.refresh(c, today="2026-10-01", force=True)
        assert res["changed"]
        d = results.dashboard(c)
        lists = results._meta(c, results.LISTS_KEY, {})["lists"]
        reported = {a1, other_payer}
        # not money recovered (nothing came back: $0.00), not let go (a write-off with an owner), not lost, not given up
        assert d["money"]["a_cents"] == 0 and not reported & {x[0] for x in lists.get("returned:a", [])}
        assert not reported & {x[0] for x in lists.get("work:let_go", [])}
        assert not reported & {x[0] for x in lists.get("lost", [])}
        assert not reported & {x[0] for x in results.list_entries(c, "given_up", "2026-10-01")}
        yr = results.year_figures(c, "2026-10-01")
        for wk in yr["weeks"].values():
            assert not reported & set(wk["lost"]) and not reported & set(wk["given_up"]) and not reported & set(wk["back"])
        # the open book says why each closed: listed by mistake, never paid
        assert reported <= {x[0] for x in lists.get("closed:reported", [])}
        assert not reported & {x[0] for x in lists.get("closed:paid", [])}
        # counted apart: items and dollars by reason, week by week, each item once
        fig = mistakes.figures(c, "2026-05-04")
        assert (fig["n"], fig["cents"]) == (2, 16000)
        assert {r["reason"]: (r["n"], r["cents"]) for r in fig["by_reason"]} == {"paid": (1, 8000), "worked_done": (1, 8000)}
        wk = fig["weeks"][0]
        assert wk["week"] == "2026-05-04" or wk["week"] == results.week_of("2026-05-03")
        assert (wk["n"], wk["cents"]) == (2, 16000) and set(wk["by_reason"]) == {"paid", "worked_done"}
        assert sorted(x[0] for x in mistakes.list_entries(c, "mistake:all")) == sorted(reported)
        assert [x[0] for x in mistakes.list_entries(c, "mistake:reason:paid")] == [a1]
        assert [x[0] for x in mistakes.list_entries(c, f"mistake:week:{wk['week']}:worked_done")] == [other_payer]
        # the money accounting is unchanged: the line's money is where the payer and EMA put it
        assert c.execute("SELECT paid_cents, written_off_cents FROM findings WHERE finding_id=?", (a1,)).fetchone() == (0, 8000)
    finally:
        store.close()


# ============================================================================= the patterns report and the notice (API)
def test_the_patterns_report_counts_by_pattern_and_its_similar_items_are_exactly_the_worklist_filters_list(site):
    ids = ids_of(site)
    a1, a2, a3 = ids["alike"]
    assert _report(site, a1, "worked_done", note="appeal won in EMA").status_code == 200
    got = site.c.get("/api/results/mistakes")
    assert got.status_code == 200, got.text
    fig = got.json()
    assert (fig["n"], fig["cents"]) == (1, 8000)
    assert [(r["reason"], r["n"], r["cents"]) for r in fig["by_reason"]] == [("worked_done", 1, 8000)]
    (p,) = fig["patterns"]
    assert (p["signal"], p["payer_group"], p["procedure_code"], p["carc_group"], p["reason"]) == ("DENIED_AUTH", "Anthem / BCBS", "99213", "CO", "worked_done")
    assert (p["n"], p["cents"], p["rule"]) == (1, 8000, "detect:denied_auth") and p["last"] == fig["today"]     # the practice's day
    # the similar items still on Work now: the other two alike, and none of the four that differ in one part each
    assert (p["similar"]["n"], p["similar"]["cents"]) == (2, 16000)
    listed = _items(site, category=CATS, live=1, state="todo", pattern=p["pattern"])
    assert {i["finding_id"] for i in listed} == {a2, a3}
    # the Worklist's own count line under the same filter says the same (/api/desk counts through the list's filter)
    desk = site.c.get("/api/desk", params={"category": CATS, "state": "todo", "tileset": "state", "pattern": p["pattern"]}).json()
    assert (desk["tiles"]["todo"]["n"], desk["tiles"]["todo"]["cents"]) == (2, 16000)
    # every number opens the list behind it, and the list's length is the number
    for key, n in [(fig["key"], fig["n"]), (fig["by_reason"][0]["key"], 1), (p["key"], p["n"]), (fig["weeks"][0]["key"], fig["weeks"][0]["n"])]:
        lst = site.c.get("/api/results/list", params={"key": key}).json()
        assert lst["total"] == n and [i["finding_id"] for i in lst["items"]] == [a1], key
    # a pattern that does not read lists nothing, never everything
    assert _items(site, category=CATS, live=1, state="todo", pattern="[not json") == []
    assert _items(site, category=CATS, live=1, state="todo", pattern=json.dumps(["DENIED_AUTH", "Anthem / BCBS"])) == []
    # once the other two are reported too, nothing similar is still listed
    for fid in (a2, a3):
        assert _report(site, fid, "paid").status_code == 200
    fig = site.c.get("/api/results/mistakes").json()
    assert fig["n"] == 3 and all(p["similar"]["n"] == 0 for p in fig["patterns"])


def test_a_still_listed_similar_item_carries_the_hint_and_others_do_not(site):
    ids = ids_of(site)
    a1, a2, a3 = ids["alike"]
    assert _report(site, a1, "paid", who=STAFF).status_code == 200
    rows = {i["finding_id"]: i for i in _items(site, category=CATS, live=1, state="todo")}
    on = site.c.get(f"/api/findings/{a1}").json()["report"]["on"]          # the day it was reported, as the pages write it
    want = f"A person said a similar item was already worked or paid on {on} (already paid). Check EMA first."
    for fid in (a2, a3):
        assert rows[fid]["similar_report"]["text"] == want and rows[fid]["similar_report"]["reason"] == "paid"
        d = site.c.get(f"/api/findings/{fid}").json()
        assert d["finding"]["similar_report"]["text"] == want and d["reportable"] is True
    for k in DIFFER.values():                    # the same in three parts out of four is not similar
        assert "similar_report" not in rows[ids[k]], k
    # a hint only: the similar items keep their state, rank and amount
    before = {fid: (rows[fid]["work_state"], rows[fid]["shortfall_cents"], rows[fid].get("expected_value_cents")) for fid in (a2, a3)}
    assert before == {fid: ("work_now", 8000, rows[fid].get("expected_value_cents")) for fid in (a2, a3)}
    assert a1 not in rows and "similar_report" not in site.c.get(f"/api/findings/{a1}").json()["finding"]   # the reported item itself
    # put back, the hint goes with it
    assert site.c.post(f"/api/findings/{a1}/report/undo", json={}, headers=XHR).status_code == 200
    rows = {i["finding_id"]: i for i in _items(site, category=CATS, live=1, state="todo")}
    assert not any("similar_report" in r for r in rows.values())


def test_an_item_on_no_list_cannot_be_reported(site):
    """Past every window (expired by the rules) its status is still To do, but it is on no list: no button, and the API
    refuses it, so a report never takes a loss to a deadline off the scoreboard."""
    ids = ids_of(site)
    gone = ids["payer"]
    conn = _copy_or_store(site)
    try:
        conn.execute("UPDATE findings SET work_state='expired', state_rule='expired' WHERE finding_id=?", (gone,))
        conn.commit()
    finally:
        conn.close()
    assert site.c.get(f"/api/findings/{gone}").json()["reportable"] is False             # its panel shows no button
    r = _report(site, gone, "paid", seen_status="open")
    assert r.status_code == 400 and r.json()["code"] == "not_listed" and "on a list" in r.json()["detail"]
    assert ids["alike"][0] in _todo(site)
    assert _report(site, ids["alike"][0], "paid", seen_status="open").status_code == 200


def test_unicode_and_the_longest_note_are_kept_whole_and_never_in_a_basis(site):
    fid = ids_of(site)["alike"][0]
    note = ("Zoë called; the payer’s rep said “reprocessed” ✓ 患者 " * 200)[:mistakes.NOTE_MAX]
    assert len(note) == mistakes.NOTE_MAX
    assert _report(site, fid, "other", note=note).status_code == 200
    d = site.c.get(f"/api/findings/{fid}").json()
    assert d["report"]["note"] == note.strip()
    assert note[:40] not in (d["finding"]["state_basis"] or "")
    e = next(x for x in d["events"] if x["kind"] == "manual")
    assert e["note"].endswith(note.strip()[-30:])


# ================================================================================= the spot checks feed the reports
def test_a_spot_checks_already_worked_answer_reports_the_item_on_both_hosts(site):
    got = site.c.get("/api/results/spot").json()
    pick = next((p for p in got["items"] if p.get("stratum") == "work_now"), None)
    assert pick, got["items"]
    fid = pick["finding_id"]
    assert fid in _todo(site)
    r = site.c.post("/api/results/spot", json={"day": got["day"], "finding_id": fid, "answer": "disagree", "reason": "already_worked",
                                               "note": "worked in EMA last week"}, headers=as_person(OTHER))
    assert r.status_code == 200, r.text
    assert r.json()["reported"] is True
    assert fid not in _todo(site)                                  # off the lists at once, as the checker's decision
    d = site.c.get(f"/api/findings/{fid}").json()
    assert d["report"]["source"] == "spot_check" and d["report"]["reason"] == "worked_done" and d["report"]["who"] == OTHER
    fig = site.c.get("/api/results/mistakes").json()
    assert fig["n"] == 1 and fig["by_reason"][0]["reason"] == "worked_done"
    # an agree, or another reason, reports nothing
    other = next((p for p in got["items"] if p.get("stratum") == "work_now" and p["finding_id"] != fid), None)
    if other:
        r = site.c.post("/api/results/spot", json={"day": got["day"], "finding_id": other["finding_id"], "answer": "disagree",
                                                   "reason": "wrong_amount"}, headers=XHR)
        assert r.status_code == 200 and "reported" not in r.json()
        assert other["finding_id"] in _todo(site)


def test_an_older_spot_check_answer_is_counted_as_it_is(world, tmp_path):
    """An answer given before the button existed (no report of its own) still counts, once, from the stratum it was picked
    from; one picked from Done does not (RemitWatch was right that it needed no work)."""
    store = store_of("file", world, tmp_path)
    try:
        c = store.conn
        results.ensure_schema(c)
        a1, a2 = _fid(c, 11), _fid(c, 12)
        for fid, stratum in ((a1, "work_now"), (a2, "done")):
            c.execute("INSERT INTO spot_checks (day, finding_id, stratum, picked_at, state, signal, payer_group, cents, answer, reason, who, "
                      "answered_at) VALUES ('2026-05-04', ?, ?, '2026-05-04T13:00:00+00:00', ?, 'DENIED_AUTH', 'Anthem / BCBS', 8000, 'disagree', "
                      "'already_paid', ?, '2026-05-04T15:00:00+00:00')", (fid, stratum, stratum, STAFF))
        c.commit()
        got = mistakes.counted(c)
        assert [(r["finding_id"], r["reason"], r["source"]) for r in got] == [(a1, "paid", "spot_check")]
        assert mistakes.figures(c, "2026-05-04")["patterns"][0]["carc_group"] == "CO"
    finally:
        store.close()


# ============================================================================ the weekly line and the diagnostic bundle
def test_the_weekly_line_and_the_bundle_count_by_pattern_without_a_note_or_a_person(world, tmp_path):
    from remitwatch import diagnose, report
    store = store_of("file", world, tmp_path)
    try:
        c = store.conn
        a1, a2, other = _fid(c, 11), _fid(c, 12), _fid(c, 51)
        note = "Spoke with Quillabeth Marrowind, born 02/29/1960, member QZX4417"
        for fid, reason in ((a1, "paid"), (a2, "paid"), (other, "not_owed")):
            assert actions.apply(c, {"kind": "report", "finding_id": fid, "reason": reason, "note": note, "actor": STAFF, "at": REPORT_AT,
                                     "seen": "open"})
        c.commit()
        line = mistakes.week_line(c, "2026-05-03")
        assert line.startswith("Listed by mistake this week: 3 items, $240") and "Already paid 2" in line
        assert "Top patterns since the first report:" in line and "Anthem / BCBS, 99213, CO (already paid): 2 items, $160" in line
        assert "Quillabeth" not in line and STAFF not in line and "QZX4417" not in line
        text = report.build_report(store)
        assert line.split(":")[0] in text and "Quillabeth" not in text
        b = mistakes.bundle_counts(c)
        top = b["patterns"][0]
        assert (top["signal"], top["payer_group"], top["procedure_code"], top["carc_group"], top["reason"], top["n"], top["cents"]) == \
            ("DENIED_AUTH", "Anthem / BCBS", "99213", "CO", "paid", 2, 16000)
        assert sorted(top["finding_ids"]) == sorted([a1, a2]) and top["month"] == "2026-05"
        res = diagnose.build_bundle(conn=c, days=2, known=["Quillabeth", "Marrowind", "QZX4417", "02/29/1960", STAFF])
        files = diagnose.unpack(res["bytes"])
        part = json.loads(files["listed_by_mistake.json"])
        assert part["items"] == 3 and sorted(part["patterns"][0]["finding_ids"]) == sorted([a1, a2])
        assert not diagnose.scan_bytes(files, ["Quillabeth", "Marrowind", "QZX4417", "02/29/1960", "1960-02-29"])
    finally:
        store.close()


def test_one_definition_of_the_report_rules():
    assert results.REPORT_RULES == mistakes.RULES
    assert results.REPORT_PREFIX == mistakes.REPORT_NOTE


# ================================================================================================ the pages, in a browser
@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_pages_report_put_back_hint_and_patterns(world, tmp_path):
    """The button on each row, the choice, the item leaving the list, the hint, the panel's Put it back on the list, the
    Results tab's Listed by mistake and its similar items' link, beside the docked panel (no row's button cut: the panel
    has it), at a desk's width and a phone's (the cards keep two lines; the sheet has the button) (tests/report_page.js,
    Playwright through node, on a server over a copy of the invented world)."""
    import socket
    import subprocess
    import sys
    import time
    import urllib.request
    if subprocess.run(["node", "-e", "require('playwright')"], capture_output=True).returncode:
        pytest.skip("needs Playwright for node")
    srv_dir = tmp_path / "srv"
    srv_dir.mkdir()
    db = str(srv_dir / "store.sqlite")
    shutil.copy(world, db)
    shutil.copy(os.path.join(os.path.dirname(world), "ema_ledger.sqlite"), str(srv_dir / "ema_ledger.sqlite"))
    conn = sqlite3.connect(db)
    try:
        by = {pcn: fid for fid, pcn in conn.execute("SELECT finding_id, patient_control_number FROM findings")}
    finally:
        conn.close()
    ids = {"alike": [by[F.claim_id(k)] for k in ALIKE], "differ": [by[F.claim_id(k)] for k in DIFFER]}
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    here = os.path.dirname(os.path.abspath(__file__))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SRFAX_", "DROPBOX_", "TRIZETTO_", "ANTHROPIC_", "MODMED_", "SMTP_", "VERCEL"))
           and k not in ("REMITWATCH_STATE_DIR", "REMITWATCH_SHOW_PHI", "REMITWATCH_SYNC_INTERVAL_MINUTES", "REPORT_TO", "ALERT_WEBHOOK_URL")}
    env.update(REMITWATCH_MODE="server", REMITWATCH_DB=db, REMITWATCH_PASSWORD="pw-invented-7", REMITWATCH_USER="staff",
               REMITWATCH_TMP=str(tmp_path / "scratch"), REMITWATCH_EMA_STRICT="1", PYTHONDONTWRITEBYTECODE="1")
    srv = subprocess.Popen([sys.executable, "-B", "-m", "uvicorn", "remitwatch.api:app", "--host", "127.0.0.1", "--port", str(port),
                            "--log-level", "warning"], cwd=os.path.dirname(here), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        for _ in range(200):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        args = ["node", os.path.join(here, "report_page.js"), str(port), "staff", "pw-invented-7", json.dumps(ids)]
        if os.environ.get("RW_SHOTS"):                  # a folder for a person's own look at the pages: never committed
            args.append(os.environ["RW_SHOTS"])
        run = subprocess.run(args, capture_output=True, text=True, timeout=600)
        out = json.loads((run.stdout.strip().splitlines() or ["{}"])[-1])
    finally:
        srv.terminate()
        srv.wait(timeout=10)
    assert run.returncode == 0 and out.get("fails") == [], (out, run.stderr[-2000:])
    assert set(out["checks"]) == {"button", "note", "choice", "hint", "drawer", "undo", "waiting", "panel", "similar", "docked", "phone"}


def test_a_waiting_report_is_no_work_in_remitwatch_and_no_loss_made_late(world, tmp_path):
    """Waiting on the payer is Sent by a person's report that the work was done elsewhere: never work in RemitWatch (money
    after it is never claimed as RemitWatch's, bucket a), and never a decision made after the deadline (lost at it) even
    when the report comes in the days after the last window closed, while the item was still on Work now."""
    store = store_of("file", world, tmp_path)
    try:
        c = store.conn
        fid = _fid(c, 51)
        last = c.execute("SELECT MAX(COALESCE(appeal_deadline,''), COALESCE(legal_deadline,''), COALESCE(closes_on,'')) FROM findings "
                         "WHERE finding_id=?", (fid,)).fetchone()[0]
        assert last
        after = (dt.date.fromisoformat(last) + dt.timedelta(days=2)).isoformat()
        assert actions.apply(c, {"kind": "report", "finding_id": fid, "reason": "worked_waiting", "follow_up_on": "2027-01-04", "actor": STAFF,
                                 "at": after + "T15:00:00+00:00", "seen": "open"})
        c.commit()
        assert c.execute("SELECT status FROM findings WHERE finding_id=?", (fid,)).fetchone()[0] == "appealed"
        assert results.real_work(results.work_of(c, [fid]).get(fid)) == []
        today = (dt.date.fromisoformat(last) + dt.timedelta(days=9)).isoformat()
        yr = results.year_figures(c, today)
        assert not any(fid in wk["lost"] for wk in yr["weeks"].values())
        # a person's own Sent after the window closed is still a loss at the deadline (the rule the report leaves alone)
        assert actions.apply_status(c, fid, "appealed", "appeal faxed late", None, OTHER, after + "T16:00:00+00:00", "appealed")
        c.commit()
        yr = results.year_figures(c, today)
        assert any(fid in wk["lost"] for wk in yr["weeks"].values())
    finally:
        store.close()


def test_a_waiting_report_is_no_sent_follow_up_before_its_own_day_or_once_answered(site):
    """The report's Sent never comes back through the Sent follow-ups' 30 days (Today's count and its list): its own day
    decides, and once the payer answered it stays away. A person's own Sent of 30 days still does."""
    ids = ids_of(site)
    rep, sent = ids["alike"][0], ids["alike"][1]
    assert _report(site, rep, "worked_waiting", follow_up_on="2026-07-30").status_code == 200
    assert site.c.post(f"/api/findings/{sent}/status", json={"status": "appealed", "seen_status": "open"}, headers=XHR).status_code == 200
    conn = _copy_or_store(site)
    try:
        conn.execute("UPDATE findings SET appealed_at='2026-03-20T15:00:00+00:00' WHERE finding_id IN (?, ?)", (rep, sent))
        conn.commit()
        ups = {i["finding_id"] for i in _items(site, deadline="followup", status="appealed")}
        assert sent in ups and rep not in ups
        from remitwatch import insights
        conn.row_factory = None
        assert insights.follow_ups(conn, None, today=TODAY)["n"] == 1
        # answered since (the run's rule): still no follow-up
        conn.execute("UPDATE findings SET state_rule='person_reported_answered', work_state='done' WHERE finding_id=?", (rep,))
        conn.commit()
        assert rep not in {i["finding_id"] for i in _items(site, deadline="followup", status="appealed")}
    finally:
        conn.close()


def test_the_dashboards_copy_carries_the_reports(world, tmp_path):
    """cloud.build_serving copies item_reports into the dashboard's copy: the lists' states, the Results tab's Listed by
    mistake and the hint read them on the copy as on the store."""
    store = store_of("file", world, tmp_path)
    try:
        c = store.conn
        fid = _fid(c, 11)
        assert actions.apply(c, {"kind": "report", "finding_id": fid, "reason": "paid_right", "note": "Zoë: allowed amount paid", "actor": STAFF,
                                 "at": REPORT_AT, "seen": "open"})
        c.commit()
        path = str(tmp_path / "serving.sqlite")
        cloud.build_serving(c, path)
        copy = sqlite3.connect(path)
        try:
            assert copy.execute("SELECT finding_id, reason, who, note FROM item_reports").fetchall() == [(fid, "paid_right", STAFF, "Zoë: allowed amount paid")]
            assert [r["finding_id"] for r in mistakes.counted(copy)] == [fid]
            assert copy.execute("SELECT status, work_state, state_rule FROM findings WHERE finding_id=?", (fid,)).fetchone() == \
                ("resolved", "done", "person_reported")
        finally:
            copy.close()
    finally:
        store.close()


def test_a_report_counts_in_the_practices_week_not_utcs(world, tmp_path, monkeypatch):
    """Pressed at 9 PM on a Sunday where the practice is (Monday 01:00 in UTC), the report is that Sunday's week's."""
    monkeypatch.setenv("REMITWATCH_TZ", "America/New_York")
    store = store_of("file", world, tmp_path)
    try:
        c = store.conn
        fid = _fid(c, 11)
        assert actions.apply(c, {"kind": "report", "finding_id": fid, "reason": "paid", "actor": STAFF, "at": "2026-05-04T01:00:00+00:00",
                                 "seen": "open"})
        c.commit()
        fig = mistakes.figures(c, "2026-05-04")
        assert fig["weeks"][0]["week"] == results.week_of("2026-05-03") != results.week_of("2026-05-04")
        assert fig["patterns"][0]["last"] == "2026-05-03"
        assert [x[0] for x in mistakes.list_entries(c, f"mistake:week:{fig['weeks'][0]['week']}")] == [fid]
    finally:
        store.close()


# ============================================================ the mend of guard-F (an independent check's findings)
def _run_now(site, *, paid: int | None = None, today: str = "2026-06-05", run_id: str = "m8") -> None:
    """The site's next run, as its host runs it: a server's cycle on its store; on Vercel the run folds the journal of
    people's actions into the store image, analyses, saves the dashboard's copy and drops the entries it folded (the copy
    every instance then loads). `paid`: the payer's later answer on claim 12 (May 20), in dollars (0: denied again)."""
    store = Store(site.db)
    try:
        st = LocalState(str(site.tmp / "state")) if site.mode == "serverless" else None
        if st is not None:
            done, left, _wrote = cloud.apply_actions(store.conn, cloud.read_actions(st))
            assert not left
            store.conn.row_factory = None
            st.delete_many(done)
        if paid is not None:
            adj = [("CO", "45", 150 - paid)] if paid else [("CO", "197", 150)]
            _remit(store, trace=F.check_no(612), paid_on="2026-05-20", claims=[{"pcn": F.claim_id(12), "lines": [(S, "99213", 150, paid, adj)]}])
            store.conn.execute("UPDATE lines SET allowed_cents=paid_cents WHERE paid_cents > 0 AND allowed_cents IS NULL")
            store.conn.commit()
        Detector(store, run_id=run_id, today=today).run()
        store.conn.row_factory = None
        if st is not None:
            cloud.save_serving(st, store.conn)
            cloud.SERVING_COPY.ensure(force=True)
    finally:
        store.close()


def test_a_payment_that_closes_a_waiting_report_ends_it_and_nothing_puts_the_paid_item_back(site):
    """The payer pays after "Already worked, waiting on the payer": the run closes the report's Sent as Paid on that
    payment (detect.save), as it closes any person's Sent. The report is no longer in force from then on: the panel offers
    no Put it back on the list, the API refuses one, and the Paid, the payer's $80.00 and the run's proof stand on both
    hosts, run after run. The report still counts as listed by mistake: the person's word when they made it."""
    fid = ids_of(site)["alike"][1]                          # claim 12
    assert _report(site, fid, "worked_waiting", follow_up_on="2026-06-02", note="corrected claim sent in EMA").status_code == 200
    rid = site.c.get(f"/api/findings/{fid}").json()["report"]["report_id"]
    _run_now(site, paid=80)
    d = site.c.get(f"/api/findings/{fid}").json()
    assert (d["finding"]["status"], d["finding"]["recovered_cents"], d["finding"]["state_rule"]) == ("resolved", 8000, "auto_closed")
    assert d["report"] is None and d["reportable"] is False
    for body in ({"report_id": rid}, {}):
        r = site.c.post(f"/api/findings/{fid}/report/undo", json=body, headers=as_person(OTHER))
        assert r.status_code == 409 and r.json()["detail"] == "This item changed since your page loaded: it is now Paid. It was not changed.", r.text
    d = site.c.get(f"/api/findings/{fid}").json()
    assert (d["finding"]["status"], d["finding"]["recovered_cents"]) == ("resolved", 8000)
    assert [e["to_status"] for e in d["events"] if e["kind"] == "manual"] == ["appealed"]      # the report's alone: no reopening
    if site.mode == "serverless":
        assert not [a for a in _journal(site) if a.get("kind") == "report_undo"]
    _run_now(site, today="2026-06-06", run_id="m9")
    d = site.c.get(f"/api/findings/{fid}").json()
    assert (d["finding"]["status"], d["finding"]["recovered_cents"], d["finding"]["state_rule"]) == ("resolved", 8000, "auto_closed")
    conn = _copy_or_store(site)
    try:
        assert not conn.execute("SELECT 1 FROM item_decisions WHERE finding_id=? AND kind='report_undone'", (fid,)).fetchone()
        assert [r["finding_id"] for r in mistakes.counted(conn)] == [fid]
    finally:
        conn.close()


@pytest.mark.parametrize("same_second", [False, True], ids=["later", "same_second"])
def test_put_back_pressed_before_the_run_closed_the_item_as_paid_is_kept_out(kind, world, tmp_path, same_second):
    """On Vercel a Put it back on the list pressed on a page drawn before the run closed the report's Sent as Paid is
    folded in after that run: the run's Paid and the payer's money stand, the press is a line in the item's history (as a
    status pressed on a page drawn before the run's change is: actions.NOT_APPLIED), and nothing is recorded as undone.
    The run's Paid can fall in the very second of the report (its moment is the run's start): it is still the run's."""
    store = store_of(kind, world, tmp_path)
    try:
        c = store.conn
        wait = _fid(c, 12)
        assert actions.apply(c, {"kind": "report", "finding_id": wait, "reason": "worked_waiting", "follow_up_on": "2026-06-02", "actor": STAFF,
                                 "at": REPORT_AT, "seen": "open", "entry": "w1"})
        c.commit()
        _remit(store, trace=F.check_no(612), paid_on="2026-05-20", claims=[{"pcn": F.claim_id(12), "lines": [(S, "99213", 150, 80, [("CO", "45", 70)])]}])
        c.execute("UPDATE lines SET allowed_cents=paid_cents WHERE paid_cents > 0 AND allowed_cents IS NULL")
        c.commit()
        Detector(store, run_id="m6", today="2026-06-05").run()
        c.row_factory = None
        assert (_row(c, wait)["status"], _row(c, wait)["recovered_cents"]) == ("resolved", 8000)
        if same_second:
            c.execute("UPDATE item_reports SET reported_at=(SELECT status_changed_at FROM findings WHERE finding_id=?) WHERE report_id='w1'", (wait,))
            c.commit()
        assert mistakes.in_force(c, [wait]) == {}                   # the run's Paid ended it: nothing to put back
        assert c.execute(f"SELECT COUNT(*) FROM findings WHERE {mistakes.reported_sql()}").fetchone()[0] == 0
        assert actions.apply(c, {"kind": "report_undo", "finding_id": wait, "report_id": "w1", "actor": OTHER,
                                 "at": "2026-06-05T18:00:00+00:00", "entry": "u1"})
        c.commit()
        c.row_factory = None
        w = _row(c, wait)
        assert (w["status"], w["recovered_cents"], w["work_state"], w["state_rule"]) == ("resolved", 8000, "done", "auto_closed")
        last = c.execute("SELECT kind, actor, note FROM finding_events WHERE finding_id=? ORDER BY id DESC LIMIT 1", (wait,)).fetchone()
        assert last[0] == actions.NOT_APPLIED and last[1] == OTHER
        assert last[2] == 'Put back on the list (the report "Already worked, waiting on the payer") pressed on a page drawn before the run ' \
                          'closed it as Paid: not applied.'

        assert c.execute("SELECT undone_at, undone_by FROM item_reports WHERE report_id='w1'").fetchone() == (None, None)
        assert not c.execute("SELECT 1 FROM item_decisions WHERE finding_id=? AND kind='report_undone'", (wait,)).fetchone()
        # read again (the same journal entry): nothing more
        assert actions.apply(c, {"kind": "report_undo", "finding_id": wait, "report_id": "w1", "actor": OTHER,
                                 "at": "2026-06-05T18:00:00+00:00", "entry": "u1"})
        c.row_factory = None
        assert c.execute("SELECT COUNT(*) FROM finding_events WHERE finding_id=? AND kind=?", (wait, actions.NOT_APPLIED)).fetchone()[0] == 1
        Detector(store, run_id="m7", today="2026-06-06").run()
        c.row_factory = None
        w = _row(c, wait)
        assert (w["status"], w["recovered_cents"], w["state_rule"]) == ("resolved", 8000, "auto_closed")
    finally:
        store.close()


def test_a_report_is_never_sent_or_paid_on_today_the_progress_page_or_the_weekly_report(site):
    """A report is no money and no work: Today's "Sent or paid this week" and the Progress page (Paid back, Being worked,
    Paid back by month, the share paid back, by payer) leave it out, on both hosts; the Progress page counts it apart, as
    Listed by mistake. A person's own Sent still counts, and a report put back is no change of the week either."""
    from remitwatch import report
    a1, a2, a3 = ids_of(site)["alike"]
    done0 = site.c.get("/api/brief").json()["done"]
    prog0 = site.c.get("/api/progress").json()
    assert _report(site, a1, "paid", note="EMA shows the check").status_code == 200
    assert _report(site, a2, "worked_waiting").status_code == 200
    done = site.c.get("/api/brief").json()["done"]
    assert (done["week_n"], done["week_cents"], done["today_n"]) == (done0["week_n"], done0["week_cents"], done0["today_n"])
    prog = site.c.get("/api/progress").json()
    pipe = {r["status"]: r for r in prog["pipeline"]}
    pipe0 = {r["status"]: r for r in prog0["pipeline"]}
    for st in ("resolved", "appealed"):
        assert (pipe.get(st) or {}).get("n", 0) == (pipe0.get(st) or {}).get("n", 0), st
    assert (pipe["reported"]["n"], pipe["reported"]["cents"], pipe["reported"]["recovered_cents"]) == (2, 16000, 0)
    assert prog["recovered_by_month"] == prog0["recovered_by_month"]
    for k in ("resolved_n", "working_n", "recovered_cents"):
        assert sum(r[k] or 0 for r in prog["cohorts"]) == sum(r[k] or 0 for r in prog0["cohorts"]), k
    assert sum(r["resolved_n"] or 0 for r in prog["family_trend"]) == sum(r["resolved_n"] or 0 for r in prog0["family_trend"])
    # a person's own Sent counts as it always did: the report's exclusion is the report's alone
    assert site.c.post(f"/api/findings/{a3}/status", json={"status": "appealed", "seen_status": "open"}, headers=XHR).status_code == 200
    done = site.c.get("/api/brief").json()["done"]
    assert (done["week_n"], done["week_cents"]) == (done0["week_n"] + 1, done0["week_cents"] + 8000)
    assert {r["status"]: r for r in site.c.get("/api/progress").json()["pipeline"]}["appealed"]["n"] == (pipe0.get("appealed") or {}).get("n", 0) + 1
    # put back: back on the list, and neither the report nor its undo is a change of the week
    assert site.c.post(f"/api/findings/{a2}/report/undo", json={}, headers=XHR).status_code == 200
    done = site.c.get("/api/brief").json()["done"]
    assert (done["week_n"], done["week_cents"]) == (done0["week_n"] + 1, done0["week_cents"] + 8000)
    pipe = {r["status"]: r for r in site.c.get("/api/progress").json()["pipeline"]}
    assert (pipe["reported"]["n"], pipe["reported"]["cents"]) == (1, 8000)
    if site.mode == "server":
        # the weekly report's items by status: a report is listed by mistake, never Paid or Sent
        store = Store(site.db)
        try:
            text = report.build_report(store)
        finally:
            store.close()
        table = text.split("## Items by status", 1)[1].split("\n\n", 1)[0]
        assert "| Listed by mistake | 1 | $80 |" in table, table
        assert "| Paid |" not in table and "| Sent | 1 | $80 |" in table, table


def _older_spot_answer(site, fid: str, reason: str = "already_paid") -> None:
    """A spot check's disagree answer with no report of its own (given before the button existed, or on an item no longer
    on a list when it was answered), kept where the host keeps spot checks: a server's store, or Vercel's state folder."""
    pick = {"finding_id": fid, "stratum": "work_now", "picked_at": "2026-05-03T13:00:00+00:00", "state": "work_now", "signal": "DENIED_AUTH",
            "payer_group": "Anthem / BCBS", "cents": 8000, "basis": "invented"}
    ans = {"answer": "disagree", "reason": reason, "note": None, "who": STAFF, "answered_at": "2026-05-03T15:00:00+00:00"}
    if site.mode == "server":
        conn = sqlite3.connect(site.db)
        try:
            results.ensure_schema(conn)
            results._upsert_spot(conn, "2026-05-03", pick, ans)
            conn.commit()
        finally:
            conn.close()
    else:
        st = LocalState(str(site.tmp / "state"))
        st.put("results/spot_checks_2026.json", json.dumps({"days": {"2026-05-03": {"picks": [pick], "answers": {fid: ans}}}}).encode())


def test_a_spot_check_answer_that_reported_nothing_gives_the_hint_on_both_hosts(site):
    """Counted as listed by mistake on both hosts, so the items like it still listed carry the hint on both: a server's
    spot checks are in its store, Vercel's in the state folder (never in the dashboard's copy), and the lists read them
    where the host keeps them, as the Results tab does."""
    a1, a2, a3 = ids_of(site)["alike"]
    _older_spot_answer(site, a1)
    fig = site.c.get("/api/results/mistakes").json()
    assert fig["n"] == 1 and fig["patterns"][0]["similar"]["n"] == 3
    rows = {i["finding_id"]: i for i in _items(site, category=CATS, live=1, state="todo")}
    want = "A person said a similar item was already worked or paid on May 3, 2026 (already paid). Check EMA first."
    for fid in (a2, a3):
        assert (rows[fid].get("similar_report") or {}).get("text") == want, (site.mode, fid)
        assert site.c.get(f"/api/findings/{fid}").json()["finding"]["similar_report"]["text"] == want
    assert "similar_report" not in rows[a1]                 # its own answer is no hint on itself
    assert not [k for k, v in ids_of(site).items() if k != "alike" and "similar_report" in rows.get(v, {})]


def test_an_answer_on_an_item_no_longer_listed_gives_the_hint_at_once_on_both_hosts(site, monkeypatch):
    """Picked from Work now in the morning, let go before the checker answered: the answer reports nothing (the item is
    on no list), is counted as listed by mistake, and the items like it carry the hint at once, on both hosts (on Vercel
    the instance that kept the answer reads it again at once; the others within the journal's few seconds)."""
    a1, a2, a3 = ids_of(site)["alike"]
    pick = {"finding_id": a1, "state": "work_now", "signal": "DENIED_AUTH", "payer_group": "Anthem / BCBS", "cents": 8000, "basis": "invented"}
    monkeypatch.setattr(results, "pick_spot_checks", lambda conn, day, salt, recent: [dict(pick, stratum="work_now", picked_at="2026-05-03T13:00:00+00:00")])
    # (the page picks on the world's own day, as the lists read it: from 2027 on the clock's day left the picks in a year no list of 2026 reads)
    monkeypatch.setattr(api_results, "_today", lambda: TODAY)
    got = site.c.get("/api/results/spot").json()
    assert [p["finding_id"] for p in got["items"]] == [a1]
    rows = {i["finding_id"]: i for i in _items(site, category=CATS, live=1, state="todo")}
    assert "similar_report" not in rows[a2]
    assert site.c.post(f"/api/findings/{a1}/status", json={"status": "dismissed", "seen_status": "open", "notes": "settled at the front desk"},
                       headers=XHR).status_code == 200
    r = site.c.post("/api/results/spot", json={"day": got["day"], "finding_id": a1, "answer": "disagree", "reason": "already_paid"},
                    headers=as_person(OTHER))
    assert r.status_code == 200 and r.json()["reported"] is False, r.text
    rows = {i["finding_id"]: i for i in _items(site, category=CATS, live=1, state="todo")}
    for fid in (a2, a3):
        assert (rows[fid].get("similar_report") or {}).get("reason") == "paid", (site.mode, fid)
