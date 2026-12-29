"""Review G-1: the panel's Undo (static/features.js panelChanged, panelUndo) posted a brand-new status change ({status: the
status before, seen_status: the status just set, notes: "Undone: back to ..."}). The server kept it as a new 'manual' line
dated now, and the undone change's own line stayed: the rules then read both as work (states._evidence's "Marked Sent by
<who>", states.work_days, results.work_of's Recovered through RemitWatch, the people page), an overdue follow-up left Work
now, a run's Paid closure lost its automatic note, and a change away from Done could not be undone at all (400 PAID_ZERO).

Now the page names the change it undoes ({"undo_of": the id the change's answer gave}), and the server puts the item back
exactly as it was before that change (actions.undo_change), only while nothing else changed the item since, or refuses
(409) and changes nothing. The change's line stays in the history as 'undone' and the Undo writes its own 'undo' line:
neither is work or a decision anywhere. Both hosts, both store kinds (the server's file store and the compact image a
serverless run holds). Invented data only (tests/test_features.py, tests/test_remitwatch.py and tests/test_results.py
builders): names, claims, amounts and dates are made up.
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import time

import pytest

from remitwatch import actions, cloud, results
from remitwatch.detect import Detector
from remitwatch.store import Store
from tests.test_cloud import box, cycle, raw_conn  # noqa: F401  (box is a fixture)
from tests.test_features import claim, clean_visits, svc
from tests.test_remitwatch import remit
from tests.test_results import _env, dash, denial, paid, run  # noqa: F401  (_env: the practice's zone, autouse)
from tests.test_scoreboard_year import store  # noqa: F401  (the file store and the compact image)

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(os.path.dirname(HERE), "remitwatch", "static")
PERSON = {"X-RemitWatch-Person": "Biller%20One"}
# what Undo puts back: a person's status fields and the state the rules wrote
KEPT = actions.UNDO_FIELDS + actions.UNDO_STATE


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def _world(tmp_path, kind):
    """25 clean visits and one visit denied for medical necessity (claim 200), paid 2026-08-10, on either store kind."""
    s = Store(str(tmp_path / "s.sqlite")) if kind == "file" else Store(":memory:", compact=True)
    claims = clean_visits(1, 25, "99214", "223.65", "117.60") + [claim(200, svc("99214", "223.65", "0.00", None, "CAS*CO*50*223.65~"))]
    paths = []
    for n, i in enumerate(range(0, len(claims), 13)):
        p = tmp_path / f"r{n}.RMT"
        p.write_bytes(remit("".join(claims[i:i + 13]), "100.00", seg_count=99, isa_ctrl=f"{n + 1:09d}", pay_date="20260810"))
        paths.append(str(p))
    s.ingest_835_paths(paths)
    return s


def _denied(s) -> str:
    return s.conn.execute("SELECT finding_id FROM findings WHERE signal='DENIED_MEDICAL_NECESSITY'").fetchone()[0]


def _row(c, fid):
    c.row_factory = sqlite3.Row
    return dict(c.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone())


def _kept(c, fid) -> dict:
    r = _row(c, fid)
    return {k: r.get(k) for k in KEPT}


def _lines(c, fid) -> list[tuple]:
    return [tuple(r) for r in c.execute("SELECT kind, from_status, to_status, actor FROM finding_events WHERE finding_id=? ORDER BY id", (fid,))]


# ============================================================================================ the page: what Undo sends
NODE = r"""
const fs = require('fs'), vm = require('vm'), path = require('path');
const dir = process.argv[2];
const html = fs.readFileSync(path.join(dir, 'index.html'), 'utf8');
const grab = re => { const m = html.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/].map(grab).join('\n');
const posted = [];
let answer = {ok: true, change: 'c0ffee00c0ffee00'};
const ctx = { console, setTimeout, Promise, Date, STATUS_WORDS: {open: 'To do', in_progress: 'Started', appealed: 'Sent', resolved: 'Paid', lost: 'Lost', dismissed: 'Let go'},
  state: { brief: null, worklist: [], filt: {}, detailId: null }, $: () => null,
  api: async (p, o) => { posted.push({path: p, body: JSON.parse(o.body)}); return answer; } };
vm.createContext(ctx);
const payer = fs.readFileSync(path.join(dir, 'today.js'), 'utf8').match(/function payerOf\([^\n]*\n/)[0];    // (the page loads both files)
vm.runInContext(helpers + '\n' + payer + fs.readFileSync(path.join(dir, 'features.js'), 'utf8'), ctx);
(async () => {
  const out = {};
  const f = {finding_id: 'f-invented-1', status: 'appealed', recovered_cents: 11760, signal: 'DENIED_MEDICAL_NECESSITY', title: 'Denied (invented)'};
  await ctx.stChange(f, null, 'resolved', {amount: '117.60'});      // the status menu's Paid: saved, the toast's Undo armed
  await ctx.panelUndo();                                              // Undo within its 10 seconds
  await ctx.panelUndo();                                              // a second press: nothing more is sent
  out.menu = posted.splice(0);
  answer = {ok: true};                                                // an answer that names no change: no Undo to offer
  ctx.panelChanged(f, 'open', null, {});
  out.no_id = await ctx.panelUndo();
  out.no_id_posted = posted.splice(0);
  out.words = [ctx.eventWhat({kind: 'undone', from_status: 'open', to_status: 'appealed'}),
               ctx.eventWhat({kind: 'undo', from_status: 'appealed', to_status: 'open'})];
  // a refused Undo (the item moved since): nothing else is sent, and the list is drawn again from what the item is now
  answer = {ok: true, change: 'c0ffee00c0ffee01'};
  await ctx.stChange(f, null, 'open', {});
  ctx.api = async (p, o) => { posted.push({path: p, body: JSON.parse(o.body)});
    const e = new Error('Not undone (invented)'); e.status = 409; e.code = 'changed'; throw e; };
  ctx.state.dirty = false;
  out.refused = await ctx.panelUndo();
  out.refused_posted = posted.splice(0).map(x => x.body);
  out.dirty = ctx.state.dirty;
  console.log(JSON.stringify(out));
})();
"""


def test_the_undo_names_the_change_it_undoes(tmp_path):
    """The page side: after the menu's Paid (its answer names the change), the toast's Undo posts {"undo_of": that id} and
    nothing else (no status, no amount, no note: the server knows what the item was), once. A change whose answer names no
    id offers no Undo. The drawer says what the two lines are."""
    js = tmp_path / "undo_body.js"
    js.write_text(NODE)
    out = subprocess.run(["node", str(js), STATIC], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert got["menu"] == [{"path": "/api/findings/f-invented-1/status", "body": {"status": "resolved", "seen_status": "appealed",
                                                                                  "recovered_cents": 11760}},
                           {"path": "/api/findings/f-invented-1/status", "body": {"undo_of": "c0ffee00c0ffee00"}}], got["menu"]
    assert got["no_id"] is False and got["no_id_posted"] == []
    assert got["words"] == ["Marked <b>Sent</b>, then undone", "<b>Undone</b>: back to To do"]
    # refused because the item moved since: the one Undo was sent, and the list is drawn again
    assert got["refused"] is True and got["refused_posted"][-1] == {"undo_of": "c0ffee00c0ffee01"} and got["dirty"] is True, got


# ============================================================================== the rules: an undone change is no change
@pytest.mark.parametrize("mistake,amount", [("open", None), ("resolved", 1000)], ids=["back-to-to-do", "paid"])
def test_an_undone_mistake_keeps_an_overdue_follow_up_on_work_now(tmp_path, kind, monkeypatch, mistake, amount):
    """A denial Sent on Aug 21 with no answer by Oct 5 is Work now (follow up). On Nov 20 a biller presses Back to To do (one
    click in the status menu, saved at once) or Paid by mistake, and Undo 5 seconds later. The item is exactly as it was
    (every field a status sets and the state the run wrote), and the next run still says Work now, follow up, sent on Aug
    21: never "Marked Sent by Biller One on Nov 20" parked in Waiting for 45 more days."""
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    s = _world(tmp_path, kind)
    Detector(s, run_id="r1", today="2026-08-20").run()
    c = s.conn
    fid = _denied(s)
    assert actions.apply_status(c, fid, "appealed", "Appeal mailed (invented)", None, "Biller One", "2026-08-21T15:00:00+00:00", "open")
    c.commit()
    Detector(s, run_id="r2", today="2026-11-20").run()
    before = _kept(c, fid)
    assert (before["work_state"], before["state_rule"]) == ("work_now", "follow_up_due"), before
    assert actions.apply_status(c, fid, mistake, None, amount, "Biller One", "2026-11-20T15:00:00+00:00", "appealed", change="c1")
    assert actions.undo_change(c, fid, "c1", "Biller One", "2026-11-20T15:00:05+00:00") == ("undone", fid)
    c.commit()
    assert _kept(c, fid) == before
    assert _lines(c, fid)[-2:] == [("undone", "appealed", mistake, "Biller One"), ("undo", mistake, "appealed", "Biller One")]
    Detector(s, run_id="r3", today="2026-11-21").run()
    after = _row(c, fid)
    assert (after["work_state"], after["state_rule"]) == ("work_now", "follow_up_due"), (
        after["work_state"], after["state_rule"], after["follow_up_on"], (after["state_basis"] or "")[:120])
    assert "Nov 20" not in (after["state_basis"] or "")
    s.close()


def test_an_undone_sent_is_no_work_in_remitwatch(tmp_path, kind, monkeypatch):
    """A Sent pressed by mistake and undone 5 seconds later is no work: no worked day, no work for Results, no step of the
    item's story, and the run that follows has no "Marked Sent" to read."""
    from remitwatch import states
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    s = _world(tmp_path, kind)
    Detector(s, run_id="r1", today="2026-08-20").run()
    c = s.conn
    fid = _denied(s)
    before = _kept(c, fid)
    assert actions.apply_status(c, fid, "appealed", "Reference ZZ-123 (invented)", None, "Biller One", "2026-08-20T15:00:00+00:00", "open",
                                change="c2")
    assert actions.undo_change(c, fid, "c2", "Biller One", "2026-08-20T15:00:05+00:00")[0] == "undone"
    c.commit()
    assert _kept(c, fid) == before and _row(c, fid)["appealed_at"] is None
    rw = states._rw(c, [_row(c, fid)])[fid]
    assert rw["events"] == [], rw["events"]
    Detector(s, run_id="r2", today="2026-08-21").run()
    f = _row(c, fid)
    assert json.loads(f.get("work_days") or "[]") == [], f.get("work_days")
    assert results.work_of(c, [fid])[fid] == [], results.work_of(c, [fid])[fid]
    assert "Marked Sent" not in (f["state_basis"] or "")
    s.close()


def test_money_after_an_undone_sent_is_not_recovered_through_remitwatch(store):
    """The owner's decision 1: Recovered through RemitWatch is money after a person's work in RemitWatch. A Sent undone at once
    is no work; the payment two weeks later is money that came back after the flag with nobody working it."""
    fid, _ = denial(store, 1)
    assert actions.apply_status(store.conn, fid, "appealed", None, None, "Biller One", "2026-04-05T12:00:00+00:00", "open", change="c3")
    assert actions.undo_change(store.conn, fid, "c3", "Biller One", "2026-04-05T12:00:05+00:00")[0] == "undone"
    store.conn.commit()
    paid(store, 1, on="2026-04-20")
    run(store)
    m = dash(store)["money"]
    assert (m["returned_cents"], m["a_cents"]) == (9000, 0), (m["returned_cents"], m["a_cents"], m["c_cents"])


# ================================================================================================ the server's API
def _server(tmp_path, monkeypatch, s: Store):
    """The API on this file store (a server), with the person's name sent as the page sends it."""
    from tests.test_hotfix2d import _site
    from tests.test_status_and_sends import XHR
    db = str(tmp_path / "s.sqlite")
    s.close()
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    c, _line, api = _site(tmp_path, monkeypatch, db)
    return c, dict(XHR, **PERSON), db, api


def _db(db) -> sqlite3.Connection:
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    return con


def test_undo_of_back_to_to_do_on_the_runs_paid_puts_the_runs_closure_back(tmp_path, monkeypatch):
    """The run closed a denial as Paid on the later remittance that pays it ($117.60, its automatic note). A biller presses
    Back to To do by mistake and Undo at once: the item is the run's closure again (its note, its recovery, its day, its
    status time), the history shows the change and its Undo, and neither is counted on Who is working (no Paid nobody
    typed, no change at all)."""
    from tests.test_status_and_sends import _paid_by_the_run
    s, fid = _paid_by_the_run(tmp_path, "file")
    before = _kept(s.conn, fid)
    assert before["auto_note"] and before["recovered_cents"] == 11760
    c, h, db, _api = _server(tmp_path, monkeypatch, s)
    r = c.post(f"/api/findings/{fid}/status", json={"status": "open", "seen_status": "resolved", "notes": "Back to To do"}, headers=h)
    assert r.status_code == 200, r.json()
    change = r.json()["change"]
    assert isinstance(change, str) and len(change) == 16
    r = c.post(f"/api/findings/{fid}/status", json={"undo_of": change}, headers=h)
    assert r.status_code == 200, r.json()
    con = _db(db)
    assert _kept(con, fid) == before
    assert con.execute("SELECT COUNT(*) FROM finding_events WHERE finding_id=? AND kind='manual'", (fid,)).fetchone()[0] == 0
    assert _lines(con, fid)[-2:] == [("undone", "resolved", "open", "Biller One"), ("undo", "open", "resolved", "Biller One")]
    con.close()
    people = c.get("/api/people?days=1", headers=h).json()
    assert people["people"] == [] and people["unnamed"]["today"]["changes"] == 0, people
    # the drawer's history shows both lines; the panel names nobody as having set the run's Paid
    got = c.get(f"/api/findings/{fid}", headers=h).json()
    assert [e["kind"] for e in got["events"]][:2] == ["undo", "undone"]
    assert not got["finding"].get("worked_by")
    # the next analysis finds no person's decision on the item: the closure stays the run's (its note, its money)
    s = Store(db)
    Detector(s, run_id="r3").run()
    s.close()
    con = _db(db)
    after = _kept(con, fid)
    con.close()
    assert {k: after[k] for k in actions.UNDO_FIELDS} == {k: before[k] for k in actions.UNDO_FIELDS}, after


def test_undo_of_a_change_away_from_done_puts_done_back(tmp_path, monkeypatch):
    """A patient-group denial (PR-27) a biller marked Done (the owner's decision 2: Paid with $0.00, its note "Done"). Back to
    To do by mistake, then Undo: Done is back as it was (the old Undo posted Paid with $0 and no 'done', which the server
    refused with "Paid needs an amount above $0")."""
    from fastapi.testclient import TestClient

    import remitwatch.api as api
    from remitwatch import ema_reports as er, states
    from tests import ema_fixtures as F
    from tests.test_decisions import _patient_denial, _post
    from tests.test_states import new_store
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    states._RESPONSE_CACHE.clear()
    db = str(tmp_path / "store.sqlite")
    s = new_store(db)
    actions.ensure_fax_tables(s.conn)
    _patient_denial(s, "27")
    s.close()
    monkeypatch.setattr(api, "DB_PATH", db)
    monkeypatch.setattr(api, "PASSWORD", "")
    c = TestClient(api.app)
    assert _post(c, "F1", status="resolved", done=True, seen_status="open").status_code == 200
    con = _db(db)
    done = _kept(con, "F1")
    con.close()
    assert done["status"] == "resolved" and done["recovered_cents"] == 0 and done["notes"].startswith(states.DONE_NOTE)
    r = _post(c, "F1", status="open", seen_status="resolved", notes="Back to To do")
    assert r.status_code == 200
    r = _post(c, "F1", undo_of=r.json()["change"])
    assert r.status_code == 200, r.json()
    con = _db(db)
    assert _kept(con, "F1") == done
    con.close()


def _refused(r, code: str) -> None:
    """A 409 with the code the page reads and the plain words it shows."""
    from remitwatch import api
    assert r.status_code == 409, (r.status_code, r.json())
    assert r.json() == {"detail": api.UNDO_REFUSED[code], "code": code}, r.json()


def _api_world(tmp_path, monkeypatch):
    """The server's API on a file store with one open denial (claim 200, invented), analysed once."""
    s = _world(tmp_path, "file")
    Detector(s, run_id="r1").run()
    fid = _denied(s)
    c, h, db, api = _server(tmp_path, monkeypatch, s)
    return c, h, db, api, fid


def test_an_undo_is_refused_once_another_change_came_after_it(tmp_path, monkeypatch):
    """Biller One marks the denial Sent; Biller Two, a second later, marks it Started. Biller One's Undo would wipe out
    Biller Two's change: refused (409, in words), and nothing is written. Biller Two's own Undo puts the item back as Biller
    One's Sent left it; after that nothing stands on top of the Sent, and its Undo puts the item back as it was before."""
    c, h, db, _api, fid = _api_world(tmp_path, monkeypatch)
    h2 = dict(h, **{"X-RemitWatch-Person": "Biller%20Two"})
    con = _db(db)
    before = _kept(con, fid)
    con.close()
    r = c.post(f"/api/findings/{fid}/status", json={"status": "appealed", "seen_status": "open", "notes": "Mailed (invented)"}, headers=h)
    assert r.status_code == 200, r.json()
    a = r.json()["change"]
    con = _db(db)
    sent = _kept(con, fid)
    con.close()
    r = c.post(f"/api/findings/{fid}/status", json={"status": "in_progress", "seen_status": "appealed"}, headers=h2)
    assert r.status_code == 200, r.json()
    b = r.json()["change"]
    assert a != b
    con = _db(db)
    started, lines = _kept(con, fid), _lines(con, fid)
    con.close()
    _refused(c.post(f"/api/findings/{fid}/status", json={"undo_of": a}, headers=h), "changed")
    con = _db(db)
    assert (_kept(con, fid), _lines(con, fid)) == (started, lines)            # nothing written
    con.close()
    assert c.post(f"/api/findings/{fid}/status", json={"undo_of": b}, headers=h2).status_code == 200
    con = _db(db)
    assert _kept(con, fid) == sent
    con.close()
    assert c.post(f"/api/findings/{fid}/status", json={"undo_of": a}, headers=h).status_code == 200
    con = _db(db)
    assert _kept(con, fid) == before
    assert _lines(con, fid)[-4:] == [("undone", "open", "appealed", "Biller One"), ("undone", "appealed", "in_progress", "Biller Two"),
                                     ("undo", "in_progress", "appealed", "Biller Two"), ("undo", "appealed", "open", "Biller One")]
    con.close()


def test_a_second_press_of_undo_puts_nothing_back_twice(tmp_path, monkeypatch):
    """Undo pressed twice (a double click, or a second tab): the first puts the item back, the second is refused (409,
    "already undone") and writes nothing: one Undo line, the item as it was."""
    c, h, db, _api, fid = _api_world(tmp_path, monkeypatch)
    con = _db(db)
    before = _kept(con, fid)
    con.close()
    r = c.post(f"/api/findings/{fid}/status", json={"status": "lost", "seen_status": "open", "notes": "Pressed by mistake (invented)"},
               headers=h)
    assert r.status_code == 200, r.json()
    change = r.json()["change"]
    assert c.post(f"/api/findings/{fid}/status", json={"undo_of": change}, headers=h).status_code == 200
    con = _db(db)
    lines = _lines(con, fid)
    con.close()
    _refused(c.post(f"/api/findings/{fid}/status", json={"undo_of": change}, headers=h), "undone_already")
    con = _db(db)
    assert _kept(con, fid) == before and _lines(con, fid) == lines
    assert [k for k, *_ in lines].count("undo") == 1 and [k for k, *_ in lines].count("undone") == 1
    con.close()


def test_an_undo_after_an_analysis_is_refused_on_a_server(tmp_path, monkeypatch):
    """The scheduler analysed the store between the change and the Undo: the run read the item with the change and wrote
    what it decided from it. Putting back the fields from before would mix the two, so the Undo is refused and nothing is
    written; the item's history and the run's decision stand."""
    c, h, db, _api, fid = _api_world(tmp_path, monkeypatch)
    r = c.post(f"/api/findings/{fid}/status", json={"status": "appealed", "seen_status": "open"}, headers=h)
    assert r.status_code == 200, r.json()
    change = r.json()["change"]
    s = Store(db)
    Detector(s, run_id="r2").run()
    s.close()
    con = _db(db)
    after_run, lines = _kept(con, fid), _lines(con, fid)
    con.close()
    assert after_run["status"] == "appealed"
    _refused(c.post(f"/api/findings/{fid}/status", json={"undo_of": change}, headers=h), "changed")
    con = _db(db)
    assert (_kept(con, fid), _lines(con, fid)) == (after_run, lines)
    con.close()


def test_an_undo_names_one_change_of_its_own_item_and_nothing_else(tmp_path, monkeypatch):
    """What an Undo request must be: the change's id alone (an id that is no id, or an Undo with a status beside it, is
    refused as unreadable); a change of another item, or an id nobody was given, is not this item's: refused, nothing
    written."""
    c, h, db, api, fid = _api_world(tmp_path, monkeypatch)
    r = c.post(f"/api/findings/{fid}/status", json={"status": "appealed", "seen_status": "open"}, headers=h)
    change = r.json()["change"]
    con = _db(db)
    other = con.execute("SELECT finding_id FROM findings WHERE finding_id<>? AND status='open' LIMIT 1", (fid,)).fetchone()
    kept, lines = _kept(con, fid), _lines(con, fid)
    con.close()
    for body in ({"undo_of": "not an id"}, {"undo_of": 12345}, {"undo_of": None}, {"undo_of": ""}, {"undo_of": "c0ffee" * 10}):
        r = c.post(f"/api/findings/{fid}/status", json=body, headers=h)
        assert r.status_code == 400 and r.json()["detail"] == "The change to undo could not be read. Reload the page.", (body, r.json())
    r = c.post(f"/api/findings/{fid}/status", json={"undo_of": change, "status": "open"}, headers=h)
    assert r.status_code == 400 and r.json()["detail"] == api.UNDO_ONLY, r.json()
    _refused(c.post(f"/api/findings/{fid}/status", json={"undo_of": "0123456789abcdef"}, headers=h), "unknown")
    if other:
        _refused(c.post(f"/api/findings/{other[0]}/status", json={"undo_of": change}, headers=h), "unknown")
    assert c.post("/api/findings/f-invented-none/status", json={"undo_of": change}, headers=h).status_code == 404
    con = _db(db)
    assert (_kept(con, fid), _lines(con, fid)) == (kept, lines)
    con.close()


def _fax_going_out(con, fid: str) -> None:
    """An appeal fax for the item, reserved a moment ago and not yet taken by the line (invented)."""
    from datetime import datetime, timezone
    actions.ensure_fax_tables(con)
    con.execute("INSERT INTO faxes (fax_key, direction, finding_id, purpose, status, created_at) VALUES (?,?,?,?,?,?)",
                ("fax-invented-1", "out", fid, "appeal", "sending", datetime.now(timezone.utc).isoformat(timespec="microseconds")))
    con.commit()


def test_an_undo_waits_while_a_fax_for_the_item_goes_out(tmp_path, monkeypatch):
    """As any status change: while a fax for the item is going out, its Undo is refused (409, in the words a status change
    gets) and nothing is written. Once the line has taken the fax, the Undo is taken."""
    c, h, db, api, fid = _api_world(tmp_path, monkeypatch)
    r = c.post(f"/api/findings/{fid}/status", json={"status": "in_progress", "seen_status": "open"}, headers=h)
    assert r.status_code == 200, r.json()
    change = r.json()["change"]
    con = _db(db)
    _fax_going_out(con, fid)
    kept, lines = _kept(con, fid), _lines(con, fid)
    con.close()
    r = c.post(f"/api/findings/{fid}/status", json={"undo_of": change}, headers=h)
    assert r.status_code == 409 and r.json() == {"detail": api.IN_FLIGHT, "code": "in_flight"}, r.json()
    con = _db(db)
    assert (_kept(con, fid), _lines(con, fid)) == (kept, lines)
    con.execute("UPDATE faxes SET provider_id='p-invented-1' WHERE fax_key='fax-invented-1'")
    con.commit()
    con.close()
    assert c.post(f"/api/findings/{fid}/status", json={"undo_of": change}, headers=h).status_code == 200


UNI_BEFORE = "Résumé · naïve café ✓ 日本語 😀 (invented)"
UNI_CHANGE = "Appel envoyé à l'assureur, réf. ZZ-ÄÖÜ ✓ 😀 (invented)"


def test_unicode_notes_come_back_exactly_through_the_api(tmp_path, monkeypatch):
    """A note in any script, with marks and emoji: the Undo puts back the note the item had before, byte for byte, and the
    undone change keeps its own note in the history (the drawer shows it)."""
    c, h, db, _api, fid = _api_world(tmp_path, monkeypatch)
    assert c.post(f"/api/findings/{fid}/status", json={"status": "in_progress", "seen_status": "open", "notes": UNI_BEFORE},
                  headers=h).status_code == 200
    con = _db(db)
    before = _kept(con, fid)
    con.close()
    assert before["notes"] == UNI_BEFORE
    r = c.post(f"/api/findings/{fid}/status", json={"status": "appealed", "seen_status": "in_progress", "notes": UNI_CHANGE}, headers=h)
    assert r.status_code == 200, r.json()
    assert c.post(f"/api/findings/{fid}/status", json={"undo_of": r.json()["change"]}, headers=h).status_code == 200
    con = _db(db)
    assert _kept(con, fid) == before
    assert con.execute("SELECT note FROM finding_events WHERE finding_id=? AND kind='undone'", (fid,)).fetchone()[0] == UNI_CHANGE
    con.close()
    got = c.get(f"/api/findings/{fid}", headers=h).json()
    assert got["finding"]["notes"] == UNI_BEFORE
    assert [e.get("note") for e in got["events"] if e["kind"] == "undone"] == [UNI_CHANGE]


# ============================================================================== the rules, on both kinds of store
T0 = "2026-08-20T15:00:00+00:00"


def _analysed(tmp_path, kind):
    s = _world(tmp_path, kind)
    Detector(s, run_id="r1", today="2026-08-20").run()
    return s, _denied(s)


def test_an_undo_after_an_analysis_is_refused_and_changes_nothing(tmp_path, kind, monkeypatch):
    """Both kinds of store (a server's file, a serverless run's compact image): an analysis between the change and the
    Undo moves the item, so the Undo is refused ('changed') and writes nothing."""
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    s, fid = _analysed(tmp_path, kind)
    c = s.conn
    assert actions.apply_status(c, fid, "appealed", None, None, "Biller One", T0, "open", change="c4")
    c.commit()
    Detector(s, run_id="r2", today="2026-08-20").run()
    kept, lines = _kept(c, fid), _lines(c, fid)
    assert actions.undo_change(c, fid, "c4", "Biller One", "2026-08-20T15:00:05+00:00") == ("changed", fid)
    assert (_kept(c, fid), _lines(c, fid)) == (kept, lines)
    s.close()


def test_an_undo_too_long_after_the_change_is_refused(tmp_path, kind):
    """The page offers Undo for 10 seconds; the store takes an Undo up to UNDO_SECONDS after the change (a slow network, a
    busy store) and refuses a later one, writing nothing."""
    s, fid = _analysed(tmp_path, kind)
    c = s.conn
    before = _kept(c, fid)
    assert actions.apply_status(c, fid, "dismissed", "Let go (invented)", None, "Biller One", T0, "open", change="c5")
    kept, lines = _kept(c, fid), _lines(c, fid)
    assert actions.UNDO_SECONDS == 120
    assert actions.undo_change(c, fid, "c5", "Biller One", "2026-08-20T15:02:01+00:00") == ("too_late", fid)
    assert (_kept(c, fid), _lines(c, fid)) == (kept, lines)
    assert actions.undo_change(c, fid, "c5", "Biller One", "2026-08-20T15:02:00+00:00") == ("undone", fid)
    assert _kept(c, fid) == before
    s.close()


def test_unicode_notes_come_back_exactly(tmp_path, kind):
    s, fid = _analysed(tmp_path, kind)
    c = s.conn
    assert actions.apply_status(c, fid, "in_progress", UNI_BEFORE, None, "Bíller Ünø 😀", T0, "open")
    before = _kept(c, fid)
    assert actions.apply_status(c, fid, "appealed", UNI_CHANGE, None, "Bíller Ünø 😀", "2026-08-20T15:00:30+00:00", "in_progress", change="c6")
    assert actions.undo_change(c, fid, "c6", "Bíller Ünø 😀", "2026-08-20T15:00:31+00:00") == ("undone", fid)
    assert _kept(c, fid) == before and _kept(c, fid)["notes"] == UNI_BEFORE
    assert _lines(c, fid)[-2:] == [("undone", "in_progress", "appealed", "Bíller Ünø 😀"), ("undo", "appealed", "in_progress", "Bíller Ünø 😀")]
    assert c.execute("SELECT note FROM finding_events WHERE finding_id=? AND kind='undone'", (fid,)).fetchone()[0] == UNI_CHANGE
    s.close()


def _entries(fid: str) -> list[tuple[str, dict]]:
    """A status change and its Undo as the serverless journal keeps them (the change's id is its entry's own)."""
    return [("actions/20260820T150000000000-aaaaaa.json",
             {"kind": "status", "finding_id": fid, "status": "appealed", "notes": "Mailed (invented)", "recovered_cents": None,
              "actor": "Biller One", "seen": "open", "at": T0, "entry": "c0ffee00c0ffee01", "change": "c0ffee00c0ffee01"}),
            ("actions/20260820T150005000000-bbbbbb.json",
             {"kind": "status_undo", "finding_id": fid, "change": "c0ffee00c0ffee01", "actor": "Biller One",
              "at": "2026-08-20T15:00:05+00:00", "entry": "c0ffee00c0ffee02"})]


def test_a_change_and_its_undo_from_the_journal_apply_once(tmp_path, kind):
    """The journal is read again and again (each instance's copy every 15 seconds, the next run's fold, a fold cut short
    and done again): the change and its Undo apply once by their entries' ids. Read a second time, nothing is written: no
    second Undo line, and the undone change is not made again."""
    s, fid = _analysed(tmp_path, kind)
    c = s.conn
    before = _kept(c, fid)
    done, left, wrote = cloud.apply_actions(c, _entries(fid))
    assert (len(done), left, wrote) == (2, [], True)
    assert _kept(c, fid) == before
    lines = _lines(c, fid)
    assert lines[-2:] == [("undone", "open", "appealed", "Biller One"), ("undo", "appealed", "open", "Biller One")]
    for again in (_entries(fid), _entries(fid)[:1], _entries(fid)[1:]):
        done, left, wrote = cloud.apply_actions(c, again)
        assert (len(done), left, wrote) == (len(again), [], False), again
        assert _kept(c, fid) == before and _lines(c, fid) == lines
    s.close()


def test_an_undo_whose_change_is_not_in_the_copy_yet_waits_for_it(tmp_path, kind):
    """An Undo read before its change (two instances' clocks a little apart): it is left in the journal (tried again, never
    dropped), and applied once the change is there."""
    s, fid = _analysed(tmp_path, kind)
    c = s.conn
    before = _kept(c, fid)
    change, undo = _entries(fid)
    done, left, wrote = cloud.apply_actions(c, [undo])
    assert (done, left, wrote) == ([], [undo[0]], False)
    cloud.apply_actions(c, [change])
    done, left, _wrote = cloud.apply_actions(c, [undo])
    assert (done, left) == ([undo[0]], [])
    assert _kept(c, fid) == before
    s.close()


def test_a_refused_undo_read_again_from_the_journal_writes_its_line_once(tmp_path, kind, monkeypatch):
    """An Undo the fold refuses (a run analysed the item after the change) says so once in the item's history, however
    often the journal is read again."""
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    s, fid = _analysed(tmp_path, kind)
    c = s.conn
    change, undo = _entries(fid)
    cloud.apply_actions(c, [change])
    Detector(s, run_id="r2", today="2026-08-20").run()
    kept = _kept(c, fid)
    assert cloud.apply_actions(c, [undo])[1:] == ([], True)
    lines = _lines(c, fid)
    assert lines[-2:] == [("manual", "open", "appealed", "Biller One"), ("not_applied", "appealed", "appealed", "Biller One")]
    for _ in range(2):
        assert cloud.apply_actions(c, [undo])[1:] == ([], False)
    assert _lines(c, fid) == lines and _kept(c, fid) == kept
    s.close()


def test_an_undo_of_a_change_the_fold_kept_out_changes_nothing(tmp_path, kind):
    """A Sent pressed on a page drawn before the run closed the item as Paid is kept out where it is folded (a line says
    so, and the run's Paid stands). Its Undo has nothing to undo: it says so, and the Paid and its money stay."""
    from tests.test_status_and_sends import _paid_by_the_run
    s, fid = _paid_by_the_run(tmp_path, kind)
    c = s.conn
    paid_kept = _kept(c, fid)
    change, undo = _entries(fid)
    assert cloud.apply_actions(c, [change])[1:] == ([], True)
    assert _lines(c, fid)[-1][0] == "not_applied" and _kept(c, fid) == paid_kept
    lines = _lines(c, fid)
    assert actions.undo_change(c, fid, undo[1]["change"], "Biller One", undo[1]["at"]) == ("not_applied", fid)
    assert cloud.apply_actions(c, [undo])[1:] == ([], False)
    assert _lines(c, fid) == lines and _kept(c, fid) == paid_kept
    s.close()


def test_two_people_in_the_same_second_the_first_ones_undo_is_refused(tmp_path, kind):
    """Two billers press Sent on the same item in the same second (both pages showed To do): the item's fields are what
    either change alone leaves, but the second person's Sent is a decision of its own, and the first one's Undo would wipe
    it out: refused. The second one's Undo is taken, and after it the first one's."""
    s, fid = _analysed(tmp_path, kind)
    c = s.conn
    before = _kept(c, fid)
    assert actions.apply_status(c, fid, "appealed", None, None, "Biller One", T0, "open", change="d1")
    sent = _kept(c, fid)
    assert actions.apply_status(c, fid, "appealed", None, None, "Biller Two", T0, "open", change="d2")
    assert _kept(c, fid) == sent
    lines = _lines(c, fid)
    assert actions.undo_change(c, fid, "d1", "Biller One", "2026-08-20T15:00:03+00:00") == ("changed", fid)
    assert _lines(c, fid) == lines and _kept(c, fid) == sent
    assert actions.undo_change(c, fid, "d2", "Biller Two", "2026-08-20T15:00:04+00:00") == ("undone", fid)
    assert _kept(c, fid) == sent
    assert actions.undo_change(c, fid, "d1", "Biller One", "2026-08-20T15:00:05+00:00") == ("undone", fid)
    assert _kept(c, fid) == before
    s.close()


def test_a_report_the_change_ended_is_in_force_again_after_the_undo(tmp_path, kind):
    """"Listed by mistake: already worked, waiting on the payer" was in force; a change ends it (actions.end_reports); the
    change's Undo puts it back in force, as it was."""
    from remitwatch import mistakes
    s, fid = _analysed(tmp_path, kind)
    c = s.conn
    assert mistakes.apply_report(c, {"finding_id": fid, "reason": "worked_waiting", "note": "Called the payer (invented)",
                                     "actor": "Biller One", "at": T0, "entry": "e0ffee00e0ffee00"})
    c.commit()

    def in_force() -> list:
        return [tuple(r) for r in c.execute(f"SELECT r.report_id, r.ended_at, r.ended_how FROM item_reports r WHERE r.finding_id=? "
                                            f"AND {mistakes.in_force_sql()}", (fid,))]
    was, before = in_force(), _kept(c, fid)
    assert was and was[0][1] is None
    status = before["status"]
    assert actions.apply_status(c, fid, "open", None, None, "Biller Two", "2026-08-20T15:01:00+00:00", status, change="c7")
    assert in_force() == []
    assert actions.undo_change(c, fid, "c7", "Biller Two", "2026-08-20T15:01:04+00:00") == ("undone", fid)
    assert in_force() == was and _kept(c, fid) == before
    s.close()


def test_safe_mode_puts_back_what_an_undo_restored(tmp_path, kind):
    """A run the self-check holds puts its items back as they were when it started (safe mode), then every change a person
    made while it ran (selfcheck._reapply_person_changes). A change made before the run and undone while it ran: the
    item comes back as it was before the change, not with the undone change the run's snapshot holds."""
    from remitwatch import selfcheck as sc
    s, fid = _analysed(tmp_path, kind)
    c = s.conn
    before = _kept(c, fid)
    assert actions.apply_status(c, fid, "appealed", "Mailed (invented)", None, "Biller One", T0, "open", change="c8")
    c.commit()
    snap = _row(c, fid)                         # the run starts: its snapshot holds the change
    since = c.execute("SELECT MAX(id) FROM finding_events").fetchone()[0]
    assert actions.undo_change(c, fid, "c8", "Biller One", "2026-08-20T15:00:05+00:00") == ("undone", fid)
    cols = [k for k in snap if k != "finding_id"]
    c.execute(f"UPDATE findings SET {', '.join(f'{k}=?' for k in cols)} WHERE finding_id=?", (*(snap[k] for k in cols), fid))
    assert _kept(c, fid)["status"] == "appealed"            # held: the snapshot is back
    assert sc._reapply_person_changes(c, since) >= 1
    assert _kept(c, fid) == before
    s.close()


def test_an_undo_asks_the_next_run_to_analyse_and_is_a_persons_in_the_decision_log(tmp_path, kind):
    """An Undo is a person's: the next run analyses (pipeline.people_changed_since_detection: a run that started before the
    Undo may have read the item with the change, and the change's own line is no longer 'manual'), and a run's decision
    log never says the run did what the Undo did (runlog._person_touched: a change made before the run's 'before' and
    undone after it)."""
    from remitwatch import pipeline, runlog
    s, fid = _analysed(tmp_path, kind)
    c = s.conn
    assert pipeline.people_changed_since_detection(c) is False
    assert actions.apply_status(c, fid, "appealed", None, None, "Biller One", T0, "open", change="c9")
    c.commit()
    since = c.execute("SELECT MAX(id) FROM finding_events").fetchone()[0]     # a run's 'before' taken here holds the change
    assert actions.undo_change(c, fid, "c9", "Biller One", "2026-08-20T15:00:05+00:00") == ("undone", fid)
    c.commit()
    assert pipeline.people_changed_since_detection(c) is True
    assert fid in runlog._person_touched(c, None, since)
    s.close()


def test_an_undone_change_is_no_act_for_hindsight_references_or_the_authorization_rule(tmp_path, kind):
    """The other readers of an item's history: hindsight's "a person acted on it since it was listed", the references a next
    level quotes from earlier attempts, and the authorization rule's "nobody worked it" (detect, sweep fix 2 P6) read an
    undone change and its Undo as nothing."""
    from types import SimpleNamespace

    from remitwatch import detect, hindsight, routes
    s, fid = _analysed(tmp_path, kind)
    c = s.conn
    pcn = c.execute("SELECT patient_control_number FROM findings WHERE finding_id=?", (fid,)).fetchone()[0]
    det = SimpleNamespace(conn=c, _auth_sends={detect.bill_of(pcn): [1, 1]})

    def auth_route_closed() -> bool:
        return detect.Detector._auth_on_every_send(det, "DENIED_AUTH", "197", {"patient_control_number": pcn}, fid)
    listed = {fid: "2026-08-20"}
    assert hindsight._acted_since(c, listed) == set() and routes._references(c, fid) == [] and auth_route_closed() is True
    assert actions.apply_status(c, fid, "appealed", "Reference ZZ-123 (invented)", None, "Biller One", T0, "open", change="c10")
    assert hindsight._acted_since(c, listed) == {fid} and routes._references(c, fid) == ["ZZ-123 (invented)"] and auth_route_closed() is False
    assert actions.undo_change(c, fid, "c10", "Biller One", "2026-08-20T15:00:05+00:00") == ("undone", fid)
    assert hindsight._acted_since(c, listed) == set()
    assert routes._references(c, fid) == []
    assert auth_route_closed() is True
    s.close()


# ================================================================================================ the serverless host
PERSON_LINES = ("manual", "undone", "undo", "not_applied")


def _person_lines(conn, fid: str) -> list[tuple]:
    return [ln for ln in _lines(conn, fid) if ln[0] in PERSON_LINES]


def _status_part(kept: dict) -> dict:
    return {k: kept[k] for k in actions.UNDO_FIELDS}


def test_serverless_undo_goes_through_the_journal_once(box, monkeypatch):
    """The serverless host: the change and its Undo are each checked on the dashboard's copy, journaled, and applied to the
    copy at once (the panel shows the item back as it was, and a second press is refused there). The next run folds both
    into the store image once: the item as it was, the change kept as undone beside the Undo, nobody's work. Read again,
    the journal writes nothing."""
    from tests.test_status_and_sends import _denied_site
    s = _denied_site(box, monkeypatch)
    fid = s.ids[0]
    h = dict(s.h, **PERSON)
    before = _status_part(_kept(raw_conn(s.state), fid))
    r = s.c.post(f"/api/findings/{fid}/status", json={"status": "appealed", "seen_status": "open", "notes": "Mailed (invented)"}, headers=h)
    assert r.status_code == 200, r.json()
    change = r.json()["change"]
    assert s.c.get(f"/api/findings/{fid}", headers=h).json()["finding"]["status"] == "appealed"
    r = s.c.post(f"/api/findings/{fid}/status", json={"undo_of": change}, headers=h)
    assert r.status_code == 200, r.json()
    got = s.c.get(f"/api/findings/{fid}", headers=h).json()
    assert got["finding"]["status"] == "open" and [e["kind"] for e in got["events"]][:2] == ["undo", "undone"]
    _refused(s.c.post(f"/api/findings/{fid}/status", json={"undo_of": change}, headers=h), "undone_already")
    journal = cloud.read_actions(s.state)
    assert [a["kind"] for _n, a in journal] == ["status", "status_undo"] and journal[0][1]["entry"] == change, journal
    time.sleep(1.05)
    out = cycle(s.state, s.client)
    assert "error" not in out and out["actions_folded"] == 2 and not out.get("actions_waiting"), out
    assert s.state.list(cloud.ACTIONS) == []
    conn = raw_conn(s.state)
    assert _status_part(_kept(conn, fid)) == before
    assert _person_lines(conn, fid) == [("undone", "open", "appealed", "Biller One"), ("undo", "appealed", "open", "Biller One")]
    assert results.work_of(conn, [fid])[fid] == []
    assert cloud.apply_actions(conn, journal)[1:] == ([], False)        # read again: nothing written
    fresh = cloud.ServingCopy().connection()                           # an instance that starts now
    assert fresh.execute("SELECT status FROM findings WHERE finding_id=?", (fid,)).fetchone()[0] == "open"
    assert _person_lines(fresh, fid) == _person_lines(conn, fid)
    fresh.close()


@pytest.mark.parametrize("copy", ["fresh", "drawn_before"])
def test_serverless_undo_after_a_run_is_refused(box, monkeypatch, copy):
    """A run folded the change and analysed the store before the Undo. On a copy made after that run, the Undo is refused at
    once (409) and nothing is journaled. On a copy drawn before it (an instance keeps its copy up to 45 seconds) the copy
    takes it, and the next run refuses it where it folds it: the item stays as the change and the run left it, its history
    says the Undo was not applied and why, and the run's log names the item and the reason."""
    from remitwatch import runlog
    from tests.test_status_and_sends import _denied_site, _history
    s = _denied_site(box, monkeypatch)
    fid = s.ids[0]
    h = dict(s.h, **PERSON)
    r = s.c.post(f"/api/findings/{fid}/status", json={"status": "appealed", "seen_status": "open"}, headers=h)
    assert r.status_code == 200, r.json()
    change = r.json()["change"]
    time.sleep(1.05)
    out = cycle(s.state, s.client)
    assert "error" not in out and out["actions_folded"] == 1 and out.get("people_changed") and "detect" in out, out
    conn = raw_conn(s.state)
    after_run = _kept(conn, fid)
    assert after_run["status"] == "appealed"
    if copy == "fresh":
        cloud.SERVING_COPY.checked = 0              # this instance makes its copy again: the run's store
        _refused(s.c.post(f"/api/findings/{fid}/status", json={"undo_of": change}, headers=h), "changed")
        assert s.state.list(cloud.ACTIONS) == []
        return
    cloud.SERVING_COPY.checked = time.time() + 3600     # this instance still serves the copy drawn before the run
    r = s.c.post(f"/api/findings/{fid}/status", json={"undo_of": change}, headers=h)
    assert r.status_code == 200, r.json()
    time.sleep(1.05)
    out = cycle(s.state, s.client)
    assert "error" not in out and out["actions_folded"] == 1 and not out.get("actions_waiting"), out
    assert s.state.list(cloud.ACTIONS) == []
    conn = raw_conn(s.state)
    assert _status_part(_kept(conn, fid)) == _status_part(after_run)
    assert _history(conn, fid)[-1] == ("not_applied", "appealed", "appealed", "Biller One",
                                       "Undo pressed: not applied, the item changed after that change (another change, or an analysis).")
    assert [ln[0] for ln in _person_lines(conn, fid)] == ["manual", "not_applied"]
    _manifest, events = runlog.read_run(runlog.StateSink(s.state), out["run_id"])
    refused = [e for e in events if e["event"] == "undo_refused"]
    assert [(e["level"], e["item"], e["detail"]) for e in refused] == [("warning", fid, {"why": "changed"})], refused


def test_serverless_undo_served_by_another_instance_reads_the_journal_first(box, monkeypatch):
    """The change was saved by one instance and the Undo reaches another, whose copy read the journal before the change:
    that instance reads the journal again before it answers, and the Undo is taken (not refused as unknown)."""
    from tests.test_status_and_sends import _denied_site
    s = _denied_site(box, monkeypatch)
    fid = s.ids[0]
    h = dict(s.h, **PERSON)
    other = cloud.ServingCopy()
    other.ensure()                                  # its copy and its read of the journal: before the change
    r = s.c.post(f"/api/findings/{fid}/status", json={"status": "appealed", "seen_status": "open"}, headers=h)
    assert r.status_code == 200, r.json()
    monkeypatch.setattr(cloud, "SERVING_COPY", other)
    conn = other.connection()
    assert conn.execute("SELECT status FROM findings WHERE finding_id=?", (fid,)).fetchone()[0] == "open"
    conn.close()
    r = s.c.post(f"/api/findings/{fid}/status", json={"undo_of": r.json()["change"]}, headers=h)
    assert r.status_code == 200, r.json()
    conn = other.connection()
    assert conn.execute("SELECT status FROM findings WHERE finding_id=?", (fid,)).fetchone()[0] == "open"
    assert _person_lines(conn, fid) == [("undone", "open", "appealed", "Biller One"), ("undo", "appealed", "open", "Biller One")]
    conn.close()
    assert [a["kind"] for _n, a in cloud.read_actions(s.state)] == ["status", "status_undo"]


def test_serverless_undo_waits_while_a_fax_for_the_item_goes_out(box, monkeypatch):
    """The serverless host refuses it the same way, before anything is journaled."""
    from tests.test_status_and_sends import _denied_site
    s = _denied_site(box, monkeypatch)
    fid = s.ids[0]
    h = dict(s.h, **PERSON)
    r = s.c.post(f"/api/findings/{fid}/status", json={"status": "in_progress", "seen_status": "open"}, headers=h)
    assert r.status_code == 200, r.json()
    con = sqlite3.connect(cloud.SERVING_COPY.ensure())
    _fax_going_out(con, fid)
    con.close()
    r = s.c.post(f"/api/findings/{fid}/status", json={"undo_of": r.json()["change"]}, headers=h)
    assert r.status_code == 409 and r.json() == {"detail": s.api.IN_FLIGHT, "code": "in_flight"}, r.json()
    assert [a["kind"] for _n, a in cloud.read_actions(s.state)] == ["status"]
