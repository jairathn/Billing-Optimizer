"""
A person's Started keeps the later window's work: its packet, its kind, its export and its fax (the review of the merge of
list/states and list/story, 14 Dec 2026, M1).

Past a corrected claim's limit, inside the payer's window to dispute the answer, a denial a corrected claim fixes is
disputed (states' open_late, late window 'appeal'). A biller presses Started on it and the next analysis runs: the rule the
run stores is then the person's (person_started), and the later window it stores beside it is still the dispute's
(late_kind 'appeal'). The item's step still said "Do not send a corrected claim ... Dispute it with ..." and "Build the
appeal packet", but the packet was a corrected claim's, its kind in every list and count was "Fix and resubmit", the
Worklist's export said "resubmit as a corrected claim", and the fax from its panel was held as a corrected claim: each of
them read the later window under open_late only. The other way round, an appeal's denial past its window to appeal is
worked by a corrected claim whatever rule a person's action gave it.

Now the state rules under which route_of reads the later window (states.LATE_KIND_RULES: open_late, a person's Started or
reopen, a follow-up date with nothing sent, a claim sent again unchanged, Medicare's own denial another payer answered) are
read the same way by insights.work_type and kind_sql, appeals.late_dispute and late_fix, api._letter_kind and today.js
signalKindFor (the brief's late_kind_rules).

Every claim, patient, payer and amount here is invented (tests/review3/r3helpers, tests/test_expected_amounts). Each test
runs detection on the server's store file and on the compact in-memory store the serverless cycle builds, and the pages'
tests serve both hosts (the server's store file, the serverless site's dashboard copy).
"""
from __future__ import annotations

import csv
import io
import itertools
import json
import os
import re
import shutil
import sqlite3
import subprocess

import pytest

from remitwatch import appeals, insights, states, story, usual_limit
from tests.test_dispute_after_corrected_limit import LATE, _item, _send, _send_site, _surgery_day
from tests.test_expected_amounts import World

KINDS = ["file", "compact"]
HERE = os.path.dirname(os.path.abspath(__file__))


def _started(w: World, f: dict, today: str) -> dict:
    """A biller presses Started on the item, and the next analysis runs on the same day."""
    from remitwatch import actions
    assert actions.apply_status(w.store.conn, f["finding_id"], "in_progress", actor="Biller One", at=today + "T15:00:00+00:00")
    w.store.conn.commit()
    w.run(run_id="r2", today=today)
    return dict(w.store.conn.execute("SELECT * FROM findings WHERE finding_id=?", (f["finding_id"],)).fetchone())


def _with_ev(f: dict) -> dict:
    return dict(f, evidence=json.loads(f["evidence"]) if isinstance(f.get("evidence"), str) else f.get("evidence"))


def _kind(f: dict) -> str:
    return insights.work_type(f["signal"], f["actionable"], f["carc"], f["state_rule"], f["late_kind"])


def _listed_kind(w: World, f: dict) -> str:
    """The kind the lists filter the item under (insights.kind_sql), on the analysed store itself."""
    cols = {r[1] for r in w.store.conn.execute("PRAGMA table_info(findings)")}
    got = [t["key"] for t in insights.WORK_TYPES
           if w.store.conn.execute(f"SELECT 1 FROM findings WHERE finding_id=? AND {insights.kind_sql(t['key'], cols)[0]}",
                                   [f["finding_id"]] + insights.kind_sql(t["key"], cols)[1]).fetchone()]
    assert len(got) == 1, got
    return got[0]


@pytest.mark.parametrize("kind", KINDS)
def test_a_dispute_a_person_started_keeps_its_packet_kind_and_export_after_the_next_analysis(tmp_path, kind):
    """The review's case: a modifier denial past the plan's corrected-claim limit, Started by a biller, then analysed again.
    The step, the packet, the kind, the list it is filtered under and the export's What to do are the dispute's."""
    from remitwatch import api
    w = World(tmp_path, kind)
    _surgery_day(w)
    w.run(today=LATE)
    before = _item(w)
    assert (before["state_rule"], before["late_kind"]) == ("open_late", "appeal"), before["state_basis"]
    f = _started(w, before, LATE)
    try:
        assert (f["work_state"], f["state_rule"], f["late_kind"]) == ("work_now", "person_started", "appeal"), f["state_basis"]
        nxt = story.next_step(w.store.conn, f["finding_id"], today=LATE)
        assert nxt["route"] == "appeal" and "Dispute it with" in nxt["action"] and "build_packet" in nxt["buttons"], nxt
        assert "frequency 7" not in nxt["action"], nxt["action"]
        # the packet the step builds is the dispute, never a corrected claim the payer no longer takes
        p = appeals.build_packet({"finding": _with_ev(f), "remit": {}, "claim": {}, "lines": []})
        assert p["corrected_claim_instructions"] is None, p["corrected_claim_instructions"]
        assert "Claim payment dispute: 99215-57 denied (16" in p["letter"], p["letter"][:400]
        assert appeals.late_dispute(f) and not appeals.late_fix(f)
        # its kind in every list, count and send, the list that holds it, and the export's What to do
        assert _kind(f) == "note" and api._letter_kind(f) == "note" and _listed_kind(w, f) == "note"
        said = appeals.next_step(_with_ev(f))
        assert said and said.startswith("Do not send a corrected claim"), said
        assert said == appeals.next_step(_with_ev(before)), (said, appeals.next_step(_with_ev(before)))
    finally:
        w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_an_appeal_a_person_started_past_its_window_stays_a_corrected_claim_after_the_next_analysis(tmp_path, kind):
    """The other way round: a visit billed 24 denied as post-op care, past the plan's window to appeal and inside its year
    for a corrected claim, Started by a biller, then analysed again: still a corrected claim, in its kind and its export."""
    from remitwatch import api
    from tests.test_corrected_claim_limit_late import LATE as LATE_FIX
    from tests.test_corrected_claim_limit_late import _item as _visit_item
    from tests.test_corrected_claim_limit_late import _postop_visit
    w = World(tmp_path, kind)
    _postop_visit(w)
    w.run(today=LATE_FIX)
    before = _visit_item(w)
    assert (before["state_rule"], before["late_kind"]) == ("open_late", "corrected"), before["state_basis"]
    f = _started(w, before, LATE_FIX)
    try:
        assert (f["state_rule"], f["late_kind"]) == ("person_started", "corrected"), f["state_basis"]
        nxt = story.next_step(w.store.conn, f["finding_id"], today=LATE_FIX)
        assert nxt["route"] == "corrected" and "build_packet" not in nxt["buttons"], nxt
        assert _kind(f) == "fix" and api._letter_kind(f) == "fix" and _listed_kind(w, f) == "fix"
        assert appeals.late_fix(f) and not appeals.late_dispute(f)
        assert appeals.next_step(_with_ev(f)) == appeals.LATE_FIX_NEXT
    finally:
        w.store.close()


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_each_hosts_export_and_fax_keep_the_dispute_a_person_started(host, tmp_path, monkeypatch):
    """On each host: the Worklist's export says the dispute and names its kind, the list filtered by kind holds it, and the
    fax from its panel works it as the dispute (here it stops only at the payer's fax number, which nobody has saved)."""
    w = World(tmp_path, "file" if host == "server" else "compact")
    _surgery_day(w)
    w.run(today=LATE)
    f = _started(w, _item(w), LATE)
    assert f["state_rule"] == "person_started"
    c = _send_site(w, host, tmp_path, monkeypatch, LATE)
    table = [r for r in csv.DictReader(io.StringIO(c.get("/api/findings.csv?view=worklist&status=open,in_progress").text)) if r["Code"] == "99215"]
    labels = {t["key"]: t["label"] for t in insights.WORK_TYPES}
    assert len(table) == 1 and table[0]["Kind of work"] == labels["note"], table
    assert table[0]["What to do"].startswith("Do not send a corrected claim"), table[0]["What to do"]
    assert f["finding_id"] in [r["finding_id"] for r in c.get("/api/findings?kind=note&status=open,in_progress&limit=50").json()["items"]]
    assert f["finding_id"] not in [r["finding_id"] for r in c.get("/api/findings?kind=fix&status=open,in_progress&limit=50").json()["items"]]
    r = _send(c, f["finding_id"])
    assert (r["status"], r["kind"], r["code"]) == ("held", "note", "no_number"), r


# the Work now rules whose route route_of decides by the item's own signal or by what the rule is for, never by a later
# window, though route_of reaches its later-window reading for them with a denial: "open" is given only with no later window
# (states._decide gives open_late then), "stored" is story's own name for a state with no rule stored, and the rest are the
# rules of signals that are not denials (a takeback's fees, a fee schedule's repricing, the owner's contract questions, a
# second payer's bill), whose routes go by those signals first
NOT_LATE = {"open", "stored", "fees", "repricing", "owner_decision", "second_needs_new_answer"}
# the rule whose route is a person's decision, and whose other choice is the later window's work: a decision not to appeal
DECIDED = {"decided_no_appeal"}


def _work_now_rules() -> set[str]:
    from remitwatch import mistakes
    src = open(os.path.join(os.path.dirname(HERE), "remitwatch", "states.py")).read()
    out = {"stored", "stored_person"}
    for x in re.findall(r'put\("work_now", ([A-Za-z_."]+)', src):
        out.add(x.strip('"') if x.startswith('"') else getattr(mistakes, x[2:]) if x.startswith("m.") else getattr(states, x))
    if re.search(r'put\("work_now", "open_late" if [^,]+ else usual_limit\.RULE,', src):
        out.add(usual_limit.RULE)               # (past a limit nobody confirmed)
    return out


def test_the_rules_that_keep_a_later_windows_work_are_the_ones_route_of_reads_it_under():
    """states.LATE_KIND_RULES is exactly the Work now rules under which route_of works a denial by its later window (a
    dispute past a corrected claim's limit, a corrected claim past the window to appeal), less NOT_LATE, and the one rule
    whose route is a decision with that work as its other choice (DECIDED: "if not, send a corrected claim by ..."; the gate
    review, r1left-3); none of them is a rule of WORK_AGAIN, whose own kind comes first."""
    fix = {"signal": "DENIED_MISSING_MODIFIER", "category": "denial", "actionable": "correct_and_resubmit", "carc": "16",
           "payer_group": "Plan A", "payer_kind": "commercial"}
    appeal = {"signal": "EM_BUNDLED_MOD24", "category": "bundling", "actionable": "appeal", "carc": "97", "payer_group": "Plan A",
              "payer_kind": "commercial"}
    rules = _work_now_rules()
    assert "person_started" in rules and states.NOTHING_SENT_RULE in rules and len(rules) > 30, sorted(rules)
    late = set()
    for rule in rules:
        got = [states.route_of({"item": f, "outcome": {}}, {"work_state": "work_now", "rule": rule,
                                                           "late_window": {"process": p, "date": "2027-01-01"}})
               for f, p in ((fix, "appeal"), (appeal, "corrected"))]
        if got == ["appeal", "corrected"]:
            late.add(rule)
    assert late - NOT_LATE == set(states.LATE_KIND_RULES) - DECIDED, sorted(late - NOT_LATE)
    assert DECIDED == set(states.DECIDE_RULES) & set(states.LATE_KIND_RULES) and not DECIDED & late
    assert not set(states.LATE_KIND_RULES) & set(states.WORK_AGAIN)


def test_work_type_reads_the_later_window_under_every_such_rule_and_nothing_else_moves():
    for rule in states.LATE_KIND_RULES:
        assert insights.work_type("DENIED_MISSING_MODIFIER", "correct_and_resubmit", "16", rule, "appeal") == "note", rule
        assert insights.work_type("EM_BUNDLED_MOD24", "appeal", "97", rule, "corrected") == "fix", rule
        f = {"signal": "DENIED_MISSING_MODIFIER", "actionable": "correct_and_resubmit", "carc": "16", "state_rule": rule}
        assert appeals.late_dispute(dict(f, late_kind="appeal")) and not appeals.late_dispute(dict(f, late_kind="corrected"))
        g = {"signal": "EM_BUNDLED_MOD24", "actionable": "appeal", "carc": "97", "state_rule": rule}
        assert appeals.late_fix(dict(g, late_kind="corrected")) and not appeals.late_fix(dict(g, late_kind="appeal"))
    # a rule outside them keeps its signal's kind, or its own (WORK_AGAIN); a denial only EMA saw keeps its own
    assert insights.work_type("DENIED_MISSING_MODIFIER", "correct_and_resubmit", "16", "bill_patient_denial", "appeal") == "fix"
    assert insights.work_type("DENIED_MISSING_MODIFIER", "correct_and_resubmit", "16", "bill_patient", "appeal") == "check"
    assert insights.work_type("DENIED_MISSING_MODIFIER", "correct_and_resubmit", "16", "follow_up_due", "appeal") == "follow"
    assert insights.work_type("EMA_DENIED", "correct_and_resubmit", "16", "person_started", "appeal") == "fix"
    assert not appeals.late_dispute({"signal": "DENIED_MISSING_MODIFIER", "actionable": "correct_and_resubmit", "carc": "16",
                                     "state_rule": "bill_patient", "late_kind": "appeal"})


def test_each_kind_lists_exactly_the_items_it_counts_under_every_such_rule():
    """For every kind of work, the rows insights.kind_sql selects are the rows insights.work_type names that kind, under
    every Work now rule and later window, so a count and the list it opens agree; every row is of exactly one kind."""
    from tests.test_dispute_after_corrected_limit import SIGNALS
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE findings (id INTEGER PRIMARY KEY, signal TEXT, actionable TEXT, carc TEXT, state_rule TEXT, late_kind TEXT)")
    rows = []
    more = [("EM_BUNDLED_MOD24", "appeal", "97"), ("EMA_DENIED", "appeal", "97"), ("DENIED_AUTH", "appeal", "197")]
    for i, ((sig, act, carc), rule, late) in enumerate(itertools.product(
            list(SIGNALS) + more, [None] + sorted(_work_now_rules()), [None, "corrected", "appeal", "reopening"])):
        c.execute("INSERT INTO findings VALUES (?,?,?,?,?,?)", (i, sig, act, carc, rule, late))
        rows.append((i, insights.work_type(sig, act, carc, rule, late)))
    cols = {r[1] for r in c.execute("PRAGMA table_info(findings)")}
    seen: dict[int, list[str]] = {}
    for t in insights.WORK_TYPES:
        cond, params = insights.kind_sql(t["key"], cols)
        got = {r[0] for r in c.execute(f"SELECT id FROM findings WHERE {cond}", params)}
        assert got == {i for i, k in rows if k == t["key"]}, t["key"]
        for i in got:
            seen.setdefault(i, []).append(t["key"])
    assert all(len(v) == 1 for v in seen.values()) and len(seen) == len(rows)


def test_the_brief_carries_the_rules_for_the_rows():
    """today.js signalKindFor reads the rules from the brief (late_kind_rules), as the server reads them."""
    from tests.test_selfcheck import Kind
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        k = Kind("file", __import__("pathlib").Path(d))
        try:
            b = insights.brief(k.conn, "2026-12-14")
        finally:
            k.store.close()
    assert b["late_kind_rules"] == list(states.LATE_KIND_RULES), b.get("late_kind_rules")


def test_the_row_keeps_the_dispute_and_the_corrected_claim_a_person_started():
    """today.js kindFor (tests/late_kind_row_check.js): a dispute and a corrected claim a person started keep their later
    window's kind on the row, as the server's lists do."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    brief = {"today": "2026-12-31", "work_types": insights.WORK_TYPES, "claim_kinds": {}, "work_again": states.WORK_AGAIN,
             "late_kind_rules": list(states.LATE_KIND_RULES),
             "labels": {k: {"label": v[0], "next": v[1], "work": insights.SIGNAL_WORK.get(k), "short": insights.SHORT_LABELS.get(k, v[0])}
                        for k, v in insights.SIGNAL_LABELS.items()}}
    path = os.path.join(os.environ.get("TMPDIR", "/tmp"), f"late_started_brief_{os.getpid()}.json")
    with open(path, "w") as fh:
        json.dump(brief, fh)
    try:
        r = subprocess.run([node, os.path.join(HERE, "late_kind_row_check.js"), os.path.join(os.path.dirname(HERE), "remitwatch", "static"), path],
                           capture_output=True, text=True, timeout=60)
    finally:
        os.remove(path)
    assert r.returncode == 0, r.stdout + r.stderr
    checks = json.loads(r.stdout)["checks"]
    assert checks.get("started_dispute") and checks.get("started_fix"), checks


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("started", [False, True], ids=["open_late", "started"])
def test_asks_item_says_the_later_windows_work_as_the_export_and_the_box_do(tmp_path, kind, started, monkeypatch):
    """The review of 14 Dec 2026 (L2): Ask's item (ask_items._base) said the signal's step ("resubmit as a corrected claim")
    for a denial open only under its window to dispute, beside a kind_of_work of Appeal with the visit note, while the
    Worklist's export and the item's What to do box said the dispute. It says the export's words now (appeals.next_step)."""
    from remitwatch import ask_items
    # Ask's name masker reads the live store's names (api_chat): none are in these fixed words, and this test has no site
    monkeypatch.setattr(ask_items, "mask_question", lambda t: (t, 0))
    w = World(tmp_path, kind)
    _surgery_day(w)
    w.run(today=LATE)
    f = _item(w)
    if started:
        f = _started(w, f, LATE)
    try:
        got = ask_items._base(_with_ev(f), ())
        want = insights.page_step(f, "work_now", LATE)
        assert want and want.startswith("Do not send a corrected claim") and want.endswith("let it go.") and "Dispute it with" in want, want
        assert got["kind_of_work"]["key"] == "note", got["kind_of_work"]
        assert got["what_to_do"] == ask_items._said(want, (), ask_items.STEP_CAP), got["what_to_do"]
        assert got["what_to_do"].endswith("let it go."), got["what_to_do"]              # (the whole of it: never cut off before the condition)
        assert "resubmit as a corrected claim" not in got["what_to_do"], got["what_to_do"]
    finally:
        w.store.close()


# desk.js dueOf on each row (argv: the static folder, a brief with the rows): its Due cell's first line and the row's
# expected day as the page writes a day (shortDay)
_DUE_DAYS_JS = r"""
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
console.log(JSON.stringify(BRIEF.rows.map(r => ({ id: r.finding_id, l1: ctx.dueOf(BRIEF, r).l1, day: ctx.shortDay(r.want) }))));
"""


# the two items of the review of the merge (14 Dec 2026, N1): (the claim's builder, its item, the day, the later window's last day)
def _cases():
    from tests.test_corrected_claim_limit_late import LATE as LATE_FIX
    from tests.test_corrected_claim_limit_late import _item as _visit_item
    from tests.test_corrected_claim_limit_late import _postop_visit
    return {"dispute": (_surgery_day, _item, LATE, "2027-04-06"), "corrected": (_postop_visit, _visit_item, LATE_FIX, "2027-04-01")}


@pytest.mark.parametrize("host", ["server", "serverless"])
@pytest.mark.parametrize("case", ["dispute", "corrected"])
@pytest.mark.parametrize("started", [False, True], ids=["open_late", "started"])
def test_each_hosts_export_files_a_later_windows_work_by_the_day_its_row_shows(host, case, started, tmp_path, monkeypatch):
    """The review of the merge (14 Dec 2026, N1): the Worklist's export dated an item open only under a later window by that
    window's last day under open_late alone. After a person's Started and the next analysis (person_started, one of
    states.LATE_KIND_RULES) its File by fell back to the item's own target, which had passed, while the row's Due column
    (desk.js dueOf), Ask's Due words and Today's counts (states.last_day) all said the later window's last day; the export,
    sorted by File by, sorted a live dispute as if its window had closed. Now File by is the day the row shows, before the
    Started and after it, on each host."""
    from remitwatch import api_chat
    build, item, today, last = _cases()[case]
    w = World(tmp_path, "file" if host == "server" else "compact")
    build(w)
    w.run(today=today)
    f = item(w)
    assert f["state_rule"] == "open_late" and f["closes_on"] == last, f["state_basis"]
    if started:
        f = _started(w, f, today)
        assert (f["state_rule"], f["closes_on"]) == ("person_started", last), f["state_basis"]
        assert f["appeal_deadline"] < today, f["appeal_deadline"]
    # the day every count dates it by (states.last_day) is the later window's
    assert states.last_day(f["appeal_deadline"], f["legal_deadline"], today, f["closes_on"]) == last
    c = _send_site(w, host, tmp_path, monkeypatch, today)
    got = [r for r in csv.DictReader(io.StringIO(c.get("/api/findings.csv?view=worklist&status=open,in_progress").text))
           if r["Claim ID"] == f["patient_control_number"] and r["Code"] == f["procedure_code"]]
    assert [r["File by"] for r in got] == [last], (case, started, got)
    # Ask's Due words for the row say the window is still open (never "Window closed")
    assert "closed" not in (api_chat.due_words(f) or ""), api_chat.due_words(f)


def test_the_exports_file_by_is_the_day_the_rows_due_column_shows():
    """api.file_by_day, row by row, as desk.js rowDay and dueOf date a row: our target while it is open; then the payer's own
    limit while it is open (rule 'open' past its target: the export said the target that passed, the row the payer's own
    limit); then a later window the run named (closes_on) while it is open, under any rule that keeps one; open_late by its
    later window's last day; once every window has closed, the last of them. A routine-rate review's own day is its
    claims'."""
    from remitwatch import api
    today = "2026-12-14"

    def row(rule, own, legal=None, closes=None, late=None):
        return {"state_rule": rule, "appeal_deadline": own, "legal_deadline": legal, "closes_on": closes, "late_until": late}
    cases = [
        (row("open", "2026-12-20", "2027-03-01", "2027-03-01"), "2026-12-20"),        # our target, still ahead
        (row("open", "2026-12-14", "2027-03-01", "2027-03-01"), "2026-12-14"),        # our target, today
        (row("open", "2026-11-30", "2027-03-01", "2027-03-01"), "2027-03-01"),        # the payer's own limit, last chance
        (row("person_started", "2026-05-31", "2027-04-06", "2027-04-06"), "2027-04-06"),  # a Started dispute
        (row("person_started", "2026-08-08", "2026-09-12", "2027-04-01", "2027-04-01"), "2027-04-01"),  # a Started corrected claim
        (row("open_late", "2026-08-08", "2026-09-12", "2027-04-01", "2027-04-01"), "2027-04-01"),
        (row("open_late", "2026-08-08", "2026-09-12", None, "2027-02-01"), "2027-02-01"),  # a store from before closes_on
        (row("open", "2026-08-08", "2026-09-12", "2026-10-01"), "2026-10-01"),        # every window closed: the last of them
        (row("open", "2026-08-08"), "2026-08-08"),                                     # no later window at all
        (row("open", None), None),                                                     # no date
        # let go by the owner's skin substitute policy: the last day still open, as its row says "Window open until"
        (row(states.SKIN_RULE, "2026-12-20", "2027-03-01", "2027-03-01"), "2027-03-01"),
        (row(states.SKIN_RULE, "2026-08-08", "2026-09-12", "2026-10-01"), "2026-10-01"),
    ]
    for r, want in cases:
        assert api.file_by_day(r, today) == want, (r, want)
    # open only past a limit nobody confirmed (its later window's kind is kept and no day of it): the export dates the row by the usual limit that
    # ended, the row's Due column says now
    past = [(dict(row(rule, own, legal, closes), late_kind="corrected"), want) for rule, own, legal, closes, want in (
        (usual_limit.RULE, "2026-08-08", None, "2027-02-04", "2026-08-08"), (usual_limit.RULE, "2026-08-08", "2026-09-12", "2027-02-04", "2026-09-12"),
        ("person_started", "2026-08-08", None, "2027-02-04", "2026-08-08"))]
    for r, want in past:
        assert api.file_by_day(r, today) == want, (r, want)
    # the page's own Due cell (desk.js dueOf) names the same day, row by row
    node = shutil.which("node")
    if node:
        dated = [dict(r, finding_id=f"f{i}", status="open", work_state="work_now", signal="EM_BUNDLED_MOD24", actionable="appeal",
                      carc="97", late_kind=r.get("late_kind") or ("corrected" if r["late_until"] else None), want=want)
                 for i, (r, want) in enumerate([*cases, *past]) if want]
        r = subprocess.run([node, "-e", _DUE_DAYS_JS, os.path.join(os.path.dirname(HERE), "remitwatch", "static"),
                            json.dumps({"today": today, "rows": dated, "work_types": insights.WORK_TYPES, "claim_kinds": {},
                                        "work_again": states.WORK_AGAIN, "late_kind_rules": list(states.LATE_KIND_RULES), "labels": {}})],
                           capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stdout + r.stderr
        now = {f"f{i}" for i in range(len(cases), len(cases) + len(past))}
        for got in json.loads(r.stdout):
            assert got["l1"] == "Correct now" if got["id"] in now else got["l1"].endswith(got["day"]), got
    # a routine-rate review by its claims in range, never the stored target
    assert api.file_by_day(row("open", "2026-01-01"), today, own="2027-01-05") == "2027-01-05"
    # a row waiting on the payer with a follow-up date: its Due column shows the follow-up, its File by the day to file by
    # (the two rows the operations guide names as differing from the column)
    waiting = dict(row("work_waiting", "2027-01-20", "2027-03-01", "2027-03-01"), work_state="waiting", follow_up_on="2026-12-28")
    assert api.file_by_day(waiting, today) == "2027-01-20"
    # Today's counts (states.last_day) never date an open row before the day it shows (a row let go by the skin substitute
    # policy is in none of them)
    for r, want in cases:
        if r["state_rule"] == states.SKIN_RULE:
            continue
        lday = states.last_day(r["appeal_deadline"], r["legal_deadline"], today, r["closes_on"] or r["late_until"])
        if lday and lday >= today and want:
            assert want <= lday, (r, want, lday)
