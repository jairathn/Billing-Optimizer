"""
An appeal whose payer takes a corrected claim later than an appeal names the appeal's own last day in its row, its export
and Ask, as its drawer does (the release review of 15 Dec 2026, story_export-1).

Some plans take an appeal within a few months of the remittance and a corrected claim within a year of the date of service.
Detection keeps the corrected-claim limit in the item's legal_deadline column and the appeal's own last day in its evidence
(legal_route, own_limit); states and the drawer read the appeal's own last day. Between our target and that day the drawer
said "the payer's own limit is Sep 12, 2026: send it now. Appeal to ...", but the Work row, the export's File by and Ask's
Due words read the column as the payer's own limit for the appeal: "Appeal by Apr 1, 2027, 224 days left, last chance". A
biller working from the row, the export or Ask let the 23 days pass and the appeal right was lost.

Now every reader of a row names the payer's own limit for the item's own request (states.row_legal; the lists, the export
and Ask's lists read it as SQL, states.row_legal_sql): the appeal's last day, never the corrected claim's. The corrected-claim
limit stays the money's last day (closes_on, states.last_day), the day every count dates the item by.

Every claim, patient, payer and amount here is invented (tests/test_corrected_claim_limit_late's post-op visit, its builders
in tests/review3/r3helpers and tests/test_expected_amounts). Each test runs on the server's store file and on the serverless
host's compact store and dashboard copy.
"""
from __future__ import annotations

import csv
import io
import json
import os
import shutil
import subprocess

import pytest

from remitwatch import states, story
from tests.test_corrected_claim_limit_late import _item, _postop_visit
from tests.test_dispute_after_corrected_limit import _send_site
from tests.test_expected_amounts import World

HERE = os.path.dirname(os.path.abspath(__file__))
BETWEEN = "2026-08-20"      # past our target (Aug 8, 2026), inside the appeal's own last day (Sep 12, 2026)

# desk.js dueOf on each row (argv: the static folder, a brief with the rows): the Due cell's two lines and its hover
_DUE_JS = r"""
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[1], f), 'utf8');
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /const SIGNAL_HELP = \{[\s\S]*?\n\};/]
  .map(re => grab(html, re)).join('\n') + '\n' + grab(read('faxes.js'), /const FAX_KINDS = [^\n]*\n/);
const BRIEF = JSON.parse(process.argv[2]);
const ctx = { console, state: { brief: BRIEF }, api: async () => ({}), render: async () => {}, openDetail: () => {}, closeDetail: () => {}, showPhi: () => false };
vm.createContext(ctx);
for (const src of [helpers, read('features.js'), read('today.js'), read('desk.js')]) vm.runInContext(src, ctx);
console.log(JSON.stringify(BRIEF.rows.map(r => { const d = ctx.dueOf(BRIEF, r); return { l1: d.l1, l2: d.l2, title: d.title, twDue: ctx.twLastDay(r) }; })));
"""


def _pin(monkeypatch, today: str) -> None:
    """The practice's day, for Ask's days left (api_chat._days_left) read before the site is up (_send_site pins it too)."""
    import datetime as dt

    from remitwatch import runtime
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime.fromisoformat(today + "T17:00:00+00:00"))


def _due_cell(row: dict, today: str) -> dict | None:
    """The row's Due cell as the Worklist draws it (desk.js dueOf), and Today's last day for it (today.js twLastDay)."""
    from remitwatch import insights
    node = shutil.which("node")
    if not node:
        return None
    brief = {"today": today, "rows": [row], "work_types": insights.WORK_TYPES, "claim_kinds": {}, "work_again": states.WORK_AGAIN,
             "late_kind_rules": list(states.LATE_KIND_RULES), "labels": {}}
    r = subprocess.run([node, "-e", _DUE_JS, os.path.join(os.path.dirname(HERE), "remitwatch", "static"), json.dumps(brief)],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout)[0]


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_an_appeal_past_our_target_is_due_by_its_own_last_day_in_the_row_the_export_and_ask(host, tmp_path, monkeypatch):
    """The review's case, on each host: past our target and inside the appeal's own last day, the drawer, the Work row, the
    export's File by and Ask (its list and the item read whole) all name the appeal's own last day, Sep 12, 2026, as the
    last chance. The money's last day, the corrected-claim limit, is still the day the lists date the item by."""
    from remitwatch import api_chat, ask_items
    monkeypatch.setattr(ask_items, "mask_question", lambda t: (t, 0))
    _pin(monkeypatch, BETWEEN)
    w = World(tmp_path, "file" if host == "server" else "compact")
    _postop_visit(w)
    w.run(today=BETWEEN)
    f = _item(w)
    # what detection stores: the corrected-claim limit in the column, the appeal's own last day in the evidence
    route = json.loads(f["evidence"])["legal_route"]
    assert (f["appeal_deadline"], f["legal_deadline"], route["own_limit"]) == ("2026-08-08", "2027-04-01", "2026-09-12"), route
    assert (f["work_state"], f["state_rule"], f["closes_on"]) == ("work_now", "open", "2027-04-01"), f["state_basis"]
    # the drawer: the appeal, sent now, by its own last day
    nxt = story.next_step(w.store.conn, f["finding_id"], today=BETWEEN)
    assert nxt["route"] == "appeal" and "own limit is Sep 12, 2026" in nxt["action"], nxt["action"]
    # Ask's item read whole: the same day
    whole = dict(f, evidence=json.loads(f["evidence"]))
    got = ask_items._base(whole, ())
    assert got["last_day_days"] == 23 and got["due"] == "Act by the payer's own limit: 23 days left, last chance", got
    # the money's last day (every count, Today's "closes in 7 days") is still the corrected-claim limit
    assert states.last_day(f["appeal_deadline"], f["legal_deadline"], BETWEEN, f["closes_on"]) == "2027-04-01"
    c = _send_site(w, host, tmp_path, monkeypatch, BETWEEN)
    row = next(r for r in c.get("/api/findings?status=open,in_progress&limit=200").json()["items"] if r["finding_id"] == f["finding_id"])
    assert row["legal_deadline"] == "2026-09-12", row["legal_deadline"]
    # Ask's list reads the list's own row
    assert api_chat.due_words(row) == "Act by the payer's own limit: 23 days left, last chance", api_chat.due_words(row)
    assert api_chat.day_fields(row)["last_day_days"] == 23
    # the export's File by
    table = [r for r in csv.DictReader(io.StringIO(c.get("/api/findings.csv?view=worklist").text))
             if r["Claim ID"] == f["patient_control_number"] and r["Code"] == "99214"]
    assert [r["File by"] for r in table] == ["2026-09-12"], table
    raw = [r for r in csv.DictReader(io.StringIO(c.get("/api/findings.csv").text)) if r["finding_id"] == f["finding_id"]]
    assert [r["legal_deadline"] for r in raw] == ["2026-09-12"], raw
    # the Work row's Due cell, and Today's last day for its deadline mark
    cell = _due_cell(row, BETWEEN)
    if cell:
        assert (cell["l1"], cell["l2"]) == ("Appeal by Sep 12", "23 days left, last chance"), cell
        assert "Apr 1, 2027" not in cell["title"] and cell["twDue"] == "2026-09-12", cell


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_past_the_appeals_own_last_day_the_row_is_dated_by_the_corrected_claim_limit(host, tmp_path, monkeypatch):
    """The day after the appeal's own last day, on the stored row of the run before (no analysis since): the row, the export
    and Ask say the corrected-claim limit as a late window, never "Window closed"; the next analysis makes it the corrected
    claim (open_late) with the same day."""
    from remitwatch import api_chat
    w = World(tmp_path, "file" if host == "server" else "compact")
    _postop_visit(w)
    w.run(today=BETWEEN)
    f = _item(w)
    after = "2026-09-13"
    c = _send_site(w, host, tmp_path, monkeypatch, after)
    row = next(r for r in c.get("/api/findings?status=open,in_progress&limit=200").json()["items"] if r["finding_id"] == f["finding_id"])
    assert api_chat.due_words(row) == "Act by: late, in 200 days", api_chat.due_words(row)
    table = [r for r in csv.DictReader(io.StringIO(c.get("/api/findings.csv?view=worklist").text))
             if r["Claim ID"] == f["patient_control_number"] and r["Code"] == "99214"]
    assert [r["File by"] for r in table] == ["2027-04-01"], table
    cell = _due_cell(row, after)
    if cell:
        assert (cell["l1"], cell["l2"]) == ("Act by Apr 1, 2027", "late, in 200 days"), cell


def test_the_lists_sql_reads_the_items_own_last_day_as_row_legal_does(tmp_path):
    """states.row_legal_sql is row_legal over the findings table, case by case: an appeal keeping its corrected-claim limit
    (with and without an own last day of its own), a corrected claim keeping its dispute window, an item dated again since
    (its column no longer the route's day), a route of the other direction, and a row with no route or no evidence."""
    import sqlite3
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE findings (finding_id TEXT, legal_deadline TEXT, evidence TEXT, actionable TEXT, signal TEXT, "
                 "payer_group TEXT, payer_kind TEXT)")
    fix = "correct_and_resubmit"
    rows = [
        ("a", "2027-04-01", {"legal_route": {"process": "corrected", "date": "2027-04-01", "own_limit": "2026-09-12"}}, "appeal"),
        ("b", "2027-04-01", {"legal_route": {"process": "corrected", "date": "2027-04-01", "own_limit": None}}, "appeal"),
        ("c", "2027-04-06", {"legal_route": {"process": "appeal", "date": "2027-04-06", "own_limit": "2026-06-30"}}, fix),
        ("d", "2027-05-01", {"legal_route": {"process": "corrected", "date": "2027-04-01", "own_limit": "2026-09-12"}}, "appeal"),
        ("e", "2027-04-01", {"legal_route": {"process": "corrected", "date": "2027-04-01", "own_limit": "2026-09-12"}}, fix),
        ("f", "2027-04-01", {"other": 1}, "appeal"),
        ("g", "2027-04-01", None, "appeal"),
        ("h", None, {"legal_route": {"process": "corrected", "date": "2027-04-01", "own_limit": "2026-09-12"}}, "appeal"),
    ]
    for fid, legal, ev, act in rows:
        conn.execute("INSERT INTO findings VALUES (?, ?, ?, ?, 'EM_BUNDLED_MOD24', 'Testcare Health', 'commercial')",
                     (fid, legal, json.dumps(ev) if ev is not None else None, act))
    got = dict(conn.execute(f"SELECT finding_id, {states.row_legal_sql()} FROM findings").fetchall())
    for fid, legal, ev, act in rows:
        want = states.row_legal({"legal_deadline": legal, "evidence": ev, "actionable": act, "signal": "EM_BUNDLED_MOD24",
                                 "payer_group": "Testcare Health", "payer_kind": "commercial"})
        assert got[fid] == want, (fid, got[fid], want)
    assert [got[k] for k in "abcdefgh"] == ["2026-09-12", None, "2026-06-30", "2027-05-01", "2027-04-01", "2027-04-01", "2027-04-01", None]
    # with an alias, as a join reads it
    assert conn.execute(f"SELECT {states.row_legal_sql('x')} FROM findings x WHERE finding_id = 'a'").fetchone()[0] == "2026-09-12"


@pytest.mark.parametrize("host", ["server", "serverless"])
@pytest.mark.parametrize("day, sent", [("2026-09-12", True), ("2026-09-13", False)], ids=["own_last_day", "day_after"])
def test_the_fax_from_the_panel_sends_the_appeal_until_its_own_last_day_only(host, day, sent, tmp_path, monkeypatch):
    """The send from the item's panel (one item a person sends goes until the payer's own limit) read the column too: on the
    stored row of the run before, the day after the appeal's own last day, it would have faxed an appeal the payer no longer
    takes, up to the corrected-claim limit. It goes on the appeal's own last day (here it stops only at the payer's fax
    number, which nobody has saved) and is held the day after, before the next analysis makes the item a corrected claim."""
    from tests.test_dispute_after_corrected_limit import _send
    w = World(tmp_path, "file" if host == "server" else "compact")
    _postop_visit(w)
    w.run(today=BETWEEN)
    f = _item(w)
    r = _send(_send_site(w, host, tmp_path, monkeypatch, day), f["finding_id"])
    if sent:
        assert (r["status"], r["kind"], r["code"]) == ("held", "note", "no_number"), r
    else:
        assert (r["status"], r["code"], r["reason"]) == ("held", "expired", "Not sent: the payer's own limit closed on 2026-09-12."), r
