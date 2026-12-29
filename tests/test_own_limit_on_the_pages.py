"""
The payer's own limit for the item's own request on the pages that read one item apart from the lists: the drawer's date
line, the Write-off policy page's window and the item's What to do box (the gate review of the branch, r1left-4).

Some plans take a corrected claim for months after their window to appeal closed, and others a dispute long after their
corrected-claim limit. Detection keeps the later of the two in the item's legal_deadline column, with the item's own last day
in its evidence. The Work row, the exports and Ask name the item's own last day since the release review (states.row_legal);
three places still read the column. On Aug 20, 2026 an appeal to an Anthem Medicare Advantage plan that closes on Sep 7 said
"By Sep 7, 2026 (in 18 days) · Payer's limit: Apr 1, 2027" in its drawer: a biller read seven months where 18 days were left.
A corrected claim due by May 31 said "Payer's limit: Apr 6, 2027", the last day of the payer's window to dispute. The policy
page said "payer's limit Apr 1, 2027 ... send it now, one at a time" for an appeal its Worklist row dated Sep 12, 23 days
left, last chance.

Now the item's page and the policy page's items carry the item's own last day (states.row_legal, row_legal_sql). Past it, a
later window that is still open is named for what it is: the policy page says "Correct by Apr 1, 2027, late", and the What to
do box is dated by it, as the Work row is, never "The filing window closed" over a claim that can still go.

Every claim, patient, payer and amount here is invented (tests/test_corrected_claim_limit_late's post-op visit and tests/
test_dispute_after_corrected_limit's surgery day). Each test runs on the server's store file and on the serverless host's
compact store and dashboard copy, and draws the page's own code in node.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess

import pytest

from remitwatch import insights, states
from tests import test_dispute_after_corrected_limit as surgery
from tests.test_appeal_own_limit_row import _due_cell, _pin
from tests.test_corrected_claim_limit_late import _item, _postop_visit
from tests.test_dispute_after_corrected_limit import _send_site, _surgery_day
from tests.test_expected_amounts import World

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "remitwatch", "static")
HOSTS = ["server", "serverless"]
SHORT_PLAN = {"payer": "ANTHEM MEDICARE ADVANTAGE TEST", "payer_id": "AMATS"}      # an appeal closes on our target's own day
PATTERN = "Anthem / BCBS Medicaid|||CO97|||EM_BUNDLED_MOD24"

# the pages' own code on what the site serves (stdin: a brief, and the item's page or a policy row): the drawer's box
# (features.js xpBoxHtml), the item's What to do box (today.js whatToDoHtml) and the policy page's window (policy.js polWindow)
_PAGE_JS = r"""
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[1], f), 'utf8');
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /const SIGNAL_HELP = \{[\s\S]*?\n\};/]
  .map(re => grab(html, re)).join('\n') + '\n' + grab(read('faxes.js'), /const FAX_KINDS = [^\n]*\n/);
const A = JSON.parse(fs.readFileSync(0, 'utf8'));
const ctx = { console, state: { brief: A.brief, worklist: [], wlTotal: 0, filt: {} }, $: () => null, api: async () => ({}), render: async () => {},
              openDetail: () => {}, closeDetail: () => {}, showPhi: () => false };
vm.createContext(ctx);
for (const src of [helpers, read('features.js'), read('today.js'), read('policy.js'), read('desk.js'), read('data.js')]) vm.runInContext(src, ctx);
const out = {};
if (A.page) { out.drawer = ctx.xpBoxHtml(A.page.finding, A.page, { packets: [] }); out.box = ctx.whatToDoHtml(A.page.finding, ''); }
if (A.row) out.window = ctx.polWindow(A.row);
if (A.table) {
  const p = A.table.patterns.find(x => x.pattern === A.pattern);
  Object.assign(out, { totals: ctx.polTotalsHtml(A.table, A.table.patterns), cell: ctx.polAppealable(p), card: ctx.polCard(p, 0), accept: ctx.polAcceptWords(p),
                       dataLine: ctx.dtPolicyHtml({ policy: { patterns: 1, ...A.table.totals } }) });       // the Data tab's line reads the same totals
}
console.log(JSON.stringify(out));
"""


def _drawn(brief: dict, **what) -> dict | None:
    """What the pages draw, None where node is not installed (what the site serves is still checked)."""
    node = shutil.which("node")
    if not node:
        return None
    r = subprocess.run([node, "-e", _PAGE_JS, STATIC], input=json.dumps(dict(what, brief=brief)), capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout)


def _text(html: str) -> str:
    return re.sub(r"\s+([.,;)])", r"\1", re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))).strip().replace("( ", "(").replace("&#39;", "'")


def _date_line(drawer: str) -> str:
    """The drawer's line under the next step: the day to act by, and the payer's limit beside it."""
    got = re.search(r'next-due">(.*?)</div>', drawer, re.S)
    return _text(got.group(1)) if got else ""


def _site(w: World, host: str, tmp_path, monkeypatch, f: dict, day: str):
    """(the site on `day`, the item's page, its Work row)"""
    c = _send_site(w, host, tmp_path, monkeypatch, day)
    page = c.get(f"/api/findings/{f['finding_id']}?story=1").json()
    row = next(r for r in c.get("/api/findings?status=open,in_progress&limit=200").json()["items"] if r["finding_id"] == f["finding_id"])
    return c, page, row


def _world(host: str, tmp_path, builder: str) -> World:
    w = World(tmp_path, "file" if host == "server" else "compact")
    {"appeal": lambda: _postop_visit(w), "short appeal": lambda: _postop_visit(w, payer=SHORT_PLAN), "fix": lambda: _surgery_day(w)}[builder]()
    return w


def _of(w: World, builder: str) -> dict:
    return surgery._item(w) if builder == "fix" else _item(w)


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("builder,day,stored,own,line", [
    ("short appeal", "2026-08-20", "2027-04-01", None, "By Sep 7, 2026 (in 18 days)"),
    ("fix", "2026-05-01", "2027-04-06", None, "By May 31, 2026 (in 30 days)"),
    ("appeal", "2026-07-20", "2027-04-01", "2026-09-12", "By Aug 8, 2026 (in 19 days) · Payer's limit: Sep 12, 2026"),
    ("appeal", "2026-08-20", "2027-04-01", "2026-09-12", "By Aug 8, 2026 (passed 12 days ago) · Payer's limit: Sep 12, 2026"),
], ids=["an appeal with no later day", "a corrected claim", "inside our target", "past our target"])
def test_the_drawers_date_line_names_the_items_own_last_day(host, builder, day, stored, own, line, tmp_path, monkeypatch):
    """The review's cases: "Payer's limit" beside the day to act by is the last day of the item's own request (the appeal, or
    the corrected claim), or nothing where it has none beyond that day; never the other request's limit, which is the store's
    legal_deadline and still the money's last day (closes_on)."""
    _pin(monkeypatch, day)
    w = _world(host, tmp_path, builder)
    w.run(today=day)
    f = _of(w, builder)
    assert (f["state_rule"], f["legal_deadline"], f["closes_on"]) == ("open", stored, stored), f["state_basis"]
    c, page, row = _site(w, host, tmp_path, monkeypatch, f, day)
    assert (page["finding"]["legal_deadline"], row["legal_deadline"]) == (own, own), (page["finding"]["legal_deadline"], row["legal_deadline"])
    assert page["finding"]["closes_on"] == stored
    drawn = _drawn(c.get("/api/brief").json(), page=page)
    if drawn:
        assert _date_line(drawn["drawer"]) == line, _date_line(drawn["drawer"])


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("day,window,row_words", [
    ("2026-07-20", "in 19 days", ("Appeal by Aug 8", "in 19 days")),
    ("2026-08-20", "payer's limit Sep 12, 2026", ("Appeal by Sep 12", "23 days left, last chance")),
    ("2026-09-20", "Correct by Apr 1, 2027, late", ("Correct by Apr 1, 2027", "late, in 193 days")),
], ids=["inside our target", "past it", "past its own last day"])
def test_the_policy_page_dates_an_item_as_its_work_row_does(host, day, window, row_words, tmp_path, monkeypatch):
    """The review's case: a denial EMA wrote off by its posting rule, on the Write-off policy page. Past our target the page
    names the appeal's own last day (Sep 12), the day its Work row says, never the corrected-claim limit as a day to appeal.
    Past that day it says the corrected claim's own window, still open, as the row does, never that the window passed."""
    _pin(monkeypatch, day)
    w = _world(host, tmp_path, "appeal")
    w.run(today=day)
    f = _of(w, "appeal")
    ev = dict(json.loads(f["evidence"]), writeoff_pattern=PATTERN)
    w.store.conn.execute("UPDATE findings SET ema_outcome = 'auto_written_off', evidence = ? WHERE finding_id = ?",
                         (json.dumps(ev), f["finding_id"]))
    w.store.conn.commit()
    c, _page, row = _site(w, host, tmp_path, monkeypatch, f, day)
    got = c.get("/api/ema/policy/items", params={"pattern": PATTERN}).json()["rows"]
    assert [(r["finding_id"], r["appeal_deadline"], r["legal_deadline"]) for r in got] == [(f["finding_id"], "2026-08-08", "2026-09-12")], got
    drawn, cell = _drawn(c.get("/api/brief").json(), row=got[0]), _due_cell(row, day)
    if drawn:
        assert (_text(drawn["window"]), (cell["l1"], cell["l2"])) == (window, row_words), (drawn["window"], cell)


def _written_off(w: World, f: dict, **columns) -> None:
    """EMA's posting rule wrote the item off, under PATTERN; `columns` are set on it too."""
    ev = dict(json.loads(f["evidence"]), writeoff_pattern=PATTERN)
    columns = {"evidence": json.dumps(ev), **columns}
    w.store.conn.execute(f"UPDATE findings SET ema_outcome = 'auto_written_off', {', '.join(c + ' = ?' for c in columns)} WHERE finding_id = ?",
                         (*columns.values(), f["finding_id"]))
    w.store.conn.commit()


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("builder,day,appealable,own_limit,later,window", [
    ("appeal", "2026-07-20", True, False, False, "in 19 days"),
    ("appeal", "2026-08-20", True, True, False, "payer's limit Sep 12, 2026"),
    ("appeal", "2026-09-20", False, False, True, "Correct by Apr 1, 2027, late"),
    ("fix", "2026-05-01", True, False, False, "in 30 days"),
    ("fix", "2026-07-15", False, False, True, "Dispute by Apr 6, 2027, late"),
    ("appeal", "2027-04-02", False, False, False, "passed 237 days ago"),
], ids=["inside our target", "past it", "past its own last day", "a corrected claim in its limit", "a dispute only", "every window closed"])
def test_the_policy_pages_counts_say_what_their_list_says(host, builder, day, appealable, own_limit, later, window, tmp_path, monkeypatch):
    """The same denials on the counts above that list. On Sep 20 the page said "$88.00 still appealable, only by the payer's own
    limit, one at a time" for an appeal that closed on Sep 12: the count read the store's day, which keeps the corrected-claim
    limit. It now reads the item's own last day, as the row under it does. What only a later window still holds is said apart, in
    the owner's Accept question too: it can still be recovered, and no count said so."""
    _pin(monkeypatch, day)
    w = _world(host, tmp_path, builder)
    w.run(today=day)
    f = _of(w, builder)
    _written_off(w, f)
    c = _send_site(w, host, tmp_path, monkeypatch, day)
    table, cents = c.get("/api/ema/policy").json(), f["shortfall_cents"]
    p = next(x for x in table["patterns"] if x["pattern"] == PATTERN)
    is_ = lambda yes: (1, cents) if yes else (0, 0)
    for at, got in (("the row", p), ("the totals", table["totals"])):
        assert (got["appealable"], got["appealable_cents"]) == is_(appealable), (at, got)
        assert (got["legal_only"], got["legal_only_cents"]) == is_(own_limit), (at, got)
        assert (got.get("later_only") or 0, got.get("later_only_cents") or 0) == is_(later), (at, got)
    items = c.get("/api/ema/policy/items", params={"pattern": PATTERN}).json()["rows"]
    assert [r["finding_id"] for r in items] == [f["finding_id"]]
    drawn = _drawn(c.get("/api/brief").json(), row=items[0], table=table, pattern=PATTERN)
    if not drawn:
        return
    drawn = {k: _text(v) for k, v in drawn.items()}
    usd, open_late = f"${cents // 100}", "past its own deadline, with a later window still open"       # the page's whole dollars
    assert drawn["window"] == window, drawn["window"]
    assert ("payer's own limit" in drawn["cell"]) == ("payer's own limit" in drawn["totals"]) == ("payer's own limit" in drawn["card"]) == own_limit, drawn
    assert drawn["cell"].startswith("$" if appealable else "none"), drawn["cell"]
    for at in ("totals", "cell", "card", "accept", "dataLine"):
        assert (f"1 item ({usd}) {open_late}" in drawn[at]) == later, (at, drawn[at])
    assert ("still appealable" in drawn["accept"]) == appealable and ("can still be recovered" in drawn["accept"]) == later, drawn["accept"]


@pytest.mark.parametrize("host", HOSTS)
def test_a_window_of_another_request_is_counted_apart_where_the_item_keeps_no_route(host, tmp_path, monkeypatch):
    """Medicare's reopening after its window to appeal: the item's own limit has passed and its last window is still open
    (closes_on), with no other request's limit in its day. The list says "Reopen by", and no count said the money could still
    come back. An item with no date, a closed one and one with a closed last window are in no such count."""
    day = "2026-09-20"
    _pin(monkeypatch, day)
    w = _world(host, tmp_path, "appeal")
    w.run(today=day)
    f = _of(w, "appeal")
    ev = {k: v for k, v in json.loads(f["evidence"]).items() if k != "legal_route"}
    f = dict(f, evidence=json.dumps(ev))
    _written_off(w, f, legal_deadline="2026-09-12", closes_on="2027-03-01", late_until="2027-03-01", late_kind="reopening")
    names = [r[1] for r in w.store.conn.execute("PRAGMA table_info(findings)")]
    for n, change in enumerate((dict(appeal_deadline=None, legal_deadline=None), dict(status="lost"), dict(closes_on="2026-09-19"))):
        row = dict(zip(names, w.store.conn.execute(f"SELECT {', '.join(names)} FROM findings WHERE finding_id = ?", (f["finding_id"],)).fetchone()))
        row.update(finding_id=f"{n:024x}", **change)
        w.store.conn.execute(f"INSERT INTO findings ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})", tuple(row.values()))
    w.store.conn.commit()
    c = _send_site(w, host, tmp_path, monkeypatch, day)
    p = next(x for x in c.get("/api/ema/policy").json()["patterns"] if x["pattern"] == PATTERN)
    assert (p["items"], p["appealable"], p["legal_only"], p["later_only"], p["later_only_cents"]) == (4, 0, 0, 1, f["shortfall_cents"]), p


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("builder,analysed,day,head,what", [
    ("short appeal", "2026-08-20", "2026-08-20", "File by Sep 7, 2026 (in 18 days)", "appeal to Anthem Medicare Advantage for modifier 24"),
    ("appeal", "2026-08-20", "2026-08-20", "File by Sep 12, 2026 (in 23 days)", "Medicaid's own limit is Sep 12, 2026 (23 days left): send it now. Have a coder read the visit note"),
    ("appeal", "2026-09-20", "2026-09-20", "File by Apr 1, 2027 (in 193 days); its own deadline passed on Sep 12, 2026", "What to do: Do not appeal"),
    # the day after the appeal's own last day, on the row of the run before: the day the row says, never a closed window
    ("appeal", "2026-08-20", "2026-09-13", "File by Apr 1, 2027 (in 200 days); its own deadline passed on Sep 12, 2026", "What to do:"),
    ("fix", "2026-07-15", "2026-07-15", "File by Apr 6, 2027 (in 265 days), estimated rule; its own deadline passed on May 31, 2026", "What to do: Do not send a corrected claim"),
    ("appeal", "2026-09-20", "2027-04-02", "File by Apr 1, 2027 (passed yesterday)", "The filing window closed on Apr 1, 2027. Nothing to send"),
], ids=["an appeal with no later day", "past our target", "past its own last day", "no analysis since", "a dispute only", "every window closed"])
def test_the_what_to_do_box_is_dated_as_the_row_is(host, builder, analysed, day, head, what, tmp_path, monkeypatch):
    """The box the drawer falls back to when the next step cannot be worked out: our target, then the item's own last day,
    then the later window still open, and "The filing window closed" only once every one of them has."""
    _pin(monkeypatch, analysed)
    w = _world(host, tmp_path, builder)
    w.run(today=analysed)
    f = _of(w, builder)
    c = _send_site(w, host, tmp_path, monkeypatch, day)
    page = c.get(f"/api/findings/{f['finding_id']}?story=1").json()
    drawn = _drawn(c.get("/api/brief").json(), page=page)
    if drawn:
        box = _text(drawn["box"])
        assert head in box and what in box, box


@pytest.mark.parametrize("legal,closes,today,head,shut", [
    ("2026-07-06", "2027-02-01", "2026-08-01", "File by Feb 1, 2027 (in 184 days); its own deadline passed on Jul 6, 2026", False),
    ("2026-07-06", None, "2026-08-01", "File by Jul 6, 2026 (passed 26 days ago)", True),
    (None, "2027-02-01", "2026-08-01", "File by Feb 1, 2027 (in 184 days); its own deadline passed on Jul 1, 2026", False),
    ("2026-07-06", "2027-02-01", "2026-07-01", "File by Jul 1, 2026 (closes today)", False),
    ("2026-07-06", "2027-02-01", "2026-07-06", "File by Jul 6, 2026 (closes today)", False),
    ("2026-07-06", "2027-02-01", "2027-02-02", "File by Feb 1, 2027 (passed yesterday)", True),
], ids=["a reopening year", "no later window", "no limit of its own", "our target's day", "its own last day", "all closed"])
def test_the_box_reads_a_later_window_of_any_payer(legal, closes, today, head, shut):
    """The same day rule for any payer (a Medicare denial past its redetermination, open for a reopening): a store with no
    later window on its rows keeps the days it has."""
    f = {"finding_id": "F1", "signal": "DENIED_MEDICAL_NECESSITY", "actionable": "appeal", "carc": "50", "status": "open",
         "shortfall_cents": 5000, "appeal_deadline": "2026-07-01", "legal_deadline": legal, "closes_on": closes, "evidence": {}}
    brief = {"today": today, "work_types": insights.WORK_TYPES, "labels": {}, "work_again": states.WORK_AGAIN,
             "late_kind_rules": list(states.LATE_KIND_RULES)}
    drawn = _drawn(brief, page={"finding": f})
    if drawn:
        box = _text(drawn["box"])
        assert head in box and ("The filing window closed" in box) is shut, box
