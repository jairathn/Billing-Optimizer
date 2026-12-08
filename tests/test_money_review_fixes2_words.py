"""
Money on the table is said the same way everywhere, and never wrongly: the words defects the second review of the fix round
found. Today's line and the weekly email give the share of the dollars as such beside a line with no usual payment; the
owner's part names such a line with its charge; the lists and CSV files behind a figure name it with its charge too; a
line with money under 50 cents is "under $1" and a figure with no line is "none", never "$0"; the parts said add up to the
whole said, in the words and in the Results panel's cells; the Data tab says "Not measured this week" with an audit of an
earlier week, gives this host's schedule before any audit, and stands when a stored summary cannot be read; one line with
no usual payment reads "to size it". And from the verification of the second round: a part under a dollar beside a whole
that holds it is said "$1" so the parts still add up, a cell with no line reads "none", the takebacks note never says
"took back $0", the payments' claim adjustments and interest are said with their dollars, the lead's sentences about one
service or one bill read right, and a damaged blindness reading or summary never takes a page down or shows "NaN".

Every rule runs on the server's file store, the compact store of the serverless host and that store's image opened again;
the pages run in the node harness. Invented data only (the builders the money tests use).
"""
from __future__ import annotations

import copy
import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import results  # noqa: E402
from remitwatch import selfcheck as sc  # noqa: E402
from tests.test_audit_money_rules import (AFTER, SVC2, _env, _two_paid_11102, audit, check, credit, denial, ema_check,  # noqa: E402,F401
                                          kind, plb, tk_of)
from tests.test_money_review_fixes import background, span  # noqa: E402
from tests.test_selfcheck import TODAY, add_item, ema_line, remit  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ZERO = re.compile(r"\$0(?!\d)")         # "$0", "$0.00": a figure said as zero dollars


def _usual_99213(c, paid: float = 90) -> None:
    """The payer's usual 99213 payment (four paid lines, informational remittances so no check is matched to them)."""
    for i in range(4):
        remit(c, "2026-02-05", f"ZZ00T{420 + i:04d}C001", [("99213", 150, paid, [("CO", "45", 150 - paid)], "2026-02-01")],
              method="NON")


def _item(c, n: int, lk: str, code: str = "99213", **kw) -> None:
    add_item(c, f"F-{n}", line_key=lk, patient_control_number=f"ZZ00T{n:04d}C001", service_date="2026-09-20",
             procedure_code=code, payment_date="2026-10-01", **kw)


# ------------------------------------------------------------------------------------------------- the pages (node)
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
if (data.t) {
  ctx.state.rsData = { table: data.t, labels: { states: {}, closures: {}, work: {}, signals: {} } };
  out.rows = {};
  for (const r of (data.t.latest ? data.t.latest.rows : [])) out.rows[r.key] = ctx.rsTableRowHtml(r);
  out.panel = ctx.rsTableHtml(data.t);
  out.today = ctx.tdTableHtml({ money_table: { text: data.t.words.today } });
}
if (data.s) out.ops = ctx.opSelfcheckHtml(data.s);
console.log(JSON.stringify(out));
"""


def _node(tmp_path, data: dict) -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    (tmp_path / "d.json").write_text(json.dumps(data), encoding="utf-8")
    (tmp_path / "p.js").write_text(PAGE_JS, encoding="utf-8")
    res = subprocess.run([node, str(tmp_path / "p.js"), os.path.join(REPO, "remitwatch", "static"), str(tmp_path / "d.json")],
                         capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr[-3000:]
    return json.loads(res.stdout)


@pytest.fixture
def on_day(monkeypatch):
    """The practice's day the pages are read on (REMITWATCH_TODAY, as selfcheck.today_of reads it)."""
    def pin(day: str) -> str:
        monkeypatch.setenv("REMITWATCH_TODAY", day)
        return day
    pin(TODAY)
    return pin


def _page(conn, tmp_path, day: str = TODAY) -> dict:
    """Results' panel, Today's line and the Data tab's "Running on its own", as the pages draw them on `day` (the panel
    reads the day the on_day fixture pinned)."""
    return _node(tmp_path, {"t": sc.money_table(conn, day), "s": sc.panel(conn)})


# ======================================= 1. beside a line with no usual payment, the share said is the share of the dollars
def lists_hold_only_a_line_with_no_usual_payment(c) -> None:
    """An item lists a CO-197 denial of 11102 ($300 charged, no usual payment on file); a 99213 denial the usual $90
    sizes has no item."""
    _usual_99213(c)
    _two_paid_11102(c)
    _item(c, 42, denial(c, 42, code="11102", charge=300), code="11102")
    denial(c, 45)


def a_line_with_no_usual_payment_has_no_item(c) -> None:
    """An item lists a 99213 denial ($90 at the usual payment); a CO-197 denial of 11102 ($200 charged, no usual payment
    on file) has no item."""
    _usual_99213(c)
    _two_paid_11102(c)
    _item(c, 46, denial(c, 46))
    denial(c, 41, code="11102", charge=200)


SHARE_WORLDS = {"the_lists_hold_only_a_line_with_no_usual_payment": (lists_hold_only_a_line_with_no_usual_payment, 0, 50),
                "a_line_with_no_usual_payment_has_no_item": (a_line_with_no_usual_payment_has_no_item, 100, 50)}


@pytest.mark.parametrize("world", list(SHARE_WORLDS))
def test_today_and_the_email_say_the_share_of_the_dollars_as_such_beside_a_line_with_no_usual_payment(kind, on_day, world):
    """With a line no usual payment sizes on the table, the share of the dollars is not the share of the money: Today's
    line and the email's lines by kind say "P% of the dollars (Q% of the lines)", as the lead and the Data tab do, never
    "the lists hold P% of it" (0% while the lists hold a line, 100% while a line has no item)."""
    build, pct, pct_n = SHARE_WORLDS[world]
    build(kind.conn)
    kind.reopen()
    a = audit(kind.conn)
    assert a["totals"]["unsized_n"] == 1
    w = sc.money_table(kind.conn, TODAY)["words"]
    assert f"the lists hold {pct}% of the dollars ({pct_n}% of the lines)" in w["today"], w["today"]
    assert not re.search(r"the lists hold \d+% of it\b", w["today"]), w["today"]
    denials = [x for x in w["email"] if x.startswith("- Denials")]
    assert len(denials) == 1 and f", {pct}% of the dollars ({pct_n}% of the lines) on the lists" in denials[0], denials
    assert "of its dollars on the lists" in " ".join(sc.panel(kind.conn)["lines"])


# ======================================= 2. the owner's part of a listed line with no usual payment
def owners_line_with_no_usual_payment(c) -> None:
    """The owner's item (an enrollment denial is the owner's question) lists a CO-197 denial of 11102 ($200 charged, no
    usual payment on file); a 99213 denial the usual $90 sizes has no item."""
    _usual_99213(c)
    _two_paid_11102(c)
    _item(c, 47, denial(c, 47, code="11102", charge=200), code="11102", signal="DENIED_ENROLLMENT")
    denial(c, 45)


def test_the_owners_part_of_a_line_with_no_usual_payment_is_named_with_its_charge(kind, tmp_path, on_day):
    owners_line_with_no_usual_payment(kind.conn)
    kind.reopen()
    a = audit(kind.conn)
    d = a["rows"]["denials"]
    assert (d["listed_n"], d["listed_owner_n"], d["listed_owner_cents"]) == (1, 1, 0), d
    w = sc.money_table(kind.conn, TODAY)["words"]
    said = "Of what the lists hold, 1 line with no usual payment on file ($200 charged) is on the owner's line."
    assert said in w["lines"] and said in w["email"], w["lines"]
    listed = re.findall(r'<td class="num">(.*?)</td>', _page(kind.conn, tmp_path)["rows"]["denials"], re.S)[0]
    owner = re.findall(r'<div class="small muted">(.*?) of it on the owner\'s line</div>', listed, re.S)
    assert owner and "1 line with no usual payment on file ($200 charged)" in owner[0] and not ZERO.search(owner[0]), listed
    # the figures behind the words: the owner's part counts its lines no usual payment sizes, with their charge
    assert (d["listed_owner_unsized_n"], d["listed_owner_unsized_charge_cents"]) == (1, 20000), d
    assert (a["totals"]["listed_owner_unsized_n"], a["totals"]["listed_owner_unsized_charge_cents"]) == (1, 20000)


# ======================================= 3. the lists and CSV files behind a figure name a line with no usual payment
def test_the_lists_and_csv_files_behind_a_figure_name_a_line_with_no_usual_payment_with_its_charge(kind):
    """The payer paid 11102 only twice: one 11102 denial has no item ($200 charged), one an item lists ($300) and one a
    person let go ($250). The rows of each list and CSV file leave the dollars blank (never 0.00, never the item's own
    figure) and name the charge, as the figure that opens them does."""
    c = kind.conn
    _usual_99213(c)
    _two_paid_11102(c)
    denial(c, 41, code="11102", charge=200)
    _item(c, 42, denial(c, 42, code="11102", charge=300), code="11102", shortfall_cents=10000)
    _item(c, 43, denial(c, 43, code="11102", charge=250), code="11102", shortfall_cents=10000, status="dismissed",
          work_state="accepted")
    kind.reopen()
    a = audit(kind.conn)
    d = a["rows"]["denials"]
    assert (d["gap_unsized_n"], d["listed_unsized_n"], d["held_unsized_n"]) == (1, 1, 1), d
    for lst, charge in (("gap", "$200"), ("listed", "$300"), ("held", "$250")):
        page = results.list_rows(kind.conn, f"audit:{lst}:denials", today=TODAY)
        assert page["total"] == 1, (lst, page)
        row = page["items"][0]
        assert row["cents"] is None and row.get("sized") is False, (lst, row)
        assert any(f"No usual payment on file to size it ({charge} charged)" == e.get("rule") for e in row["events"]), (lst, row)
        out = list(csv.DictReader(io.StringIO(results.list_csv(kind.conn, f"audit:{lst}:denials", today=TODAY))))
        assert len(out) == 1 and out[0]["Dollars"] == "" and f"({charge} charged)" in out[0]["Why it counts"], (lst, out)


LIST_JS = r"""
const fs = require('fs'), vm = require('vm'), path = require('path');
const dir = process.argv[2], data = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const read = f => fs.readFileSync(path.join(dir, f), 'utf8');
const html = read('index.html');
const grab = re => { const m = html.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /function qs\([^\n]*\n/].map(grab).join('\n');
const box = { dataset: {}, innerHTML: '', querySelector: () => ({ focus(){}, onclick: null }), querySelectorAll: () => [] };
const modal = { classList: { add(){}, contains: () => false } };
const ctx = { console, state: {}, CSS: { escape: s => s }, $: sel => sel === '#modalBox' ? box : modal,
  document: { activeElement: null, querySelector: () => null, getElementById: () => null }, api: async () => data.list };
vm.createContext(ctx);
for (const src of [helpers, read('today.js'), read('results.js')]) vm.runInContext(src, ctx);
ctx.rsWatch = () => {};
ctx.rsOpenList('audit:listed:denials', 'On the lists', 0).then(() => console.log(JSON.stringify({ html: box.innerHTML })));
"""


def test_a_list_row_with_no_usual_payment_shows_no_dollars_on_the_page(kind, tmp_path):
    """The list a figure opens draws a line with no usual payment with its dollars blank and its charge in its words,
    never the item's own figure ($100 here) nor $0."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    c = kind.conn
    _usual_99213(c)
    _two_paid_11102(c)
    _item(c, 42, denial(c, 42, code="11102", charge=300), code="11102", shortfall_cents=10000)
    kind.reopen()
    audit(kind.conn)
    lst = results.list_rows(kind.conn, "audit:listed:denials", today=TODAY)
    (tmp_path / "d.json").write_text(json.dumps({"list": lst}), encoding="utf-8")
    (tmp_path / "l.js").write_text(LIST_JS, encoding="utf-8")
    res = subprocess.run([node, str(tmp_path / "l.js"), os.path.join(REPO, "remitwatch", "static"), str(tmp_path / "d.json")],
                         capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr[-3000:]
    row = re.search(r"<tbody>(.*)</tbody>", json.loads(res.stdout)["html"], re.S).group(1)
    assert "No usual payment on file to size it ($300 charged)" in row, row
    dollars = re.findall(r'<td class="num">(.*?)</td>', row, re.S)
    assert dollars == [""], dollars                      # never the item's own $100, never $0


# ======================================= 4. the Data tab before any audit gives this host's schedule
@pytest.mark.parametrize("host, words", [("server", "it runs once a week by itself, in the first daily cycle of each week."),
                                         ("serverless", "it runs once a week (on this site, in the run after someone presses Run "
                                                        "the analysis now).")])
def test_the_data_tab_before_any_audit_gives_this_hosts_schedule(kind, tmp_path, monkeypatch, host, words):
    """A server audits by itself in the first daily cycle of each week, analysing or not; the Vercel site in the run after
    a press. Before any audit the Data tab says this host's schedule, never "the first run of the week that does not
    analyse" (which is neither)."""
    monkeypatch.setenv("REMITWATCH_MODE", host)
    s = sc.panel(kind.conn)
    ops = _node(tmp_path, {"s": s})["ops"]
    said = re.search(r"The weekly self-audit has not run yet[^<]*", ops).group(0)
    assert said == "The weekly self-audit has not run yet: " + words, said


# ======================================= 5. a damaged audit summary never takes the Data tab down
@pytest.mark.parametrize("field, value", [("gaps_n", "x"), ("gaps_owed_back_n", [1]), ("wasted_n", {"n": 2}), ("today", 7),
                                          ("gaps_by_category", ["x", {"category": 3, "n": "y"}])])
def test_a_damaged_audit_summary_never_raises_on_the_data_tab_or_in_data_health(kind, field, value):
    c = kind.conn
    _usual_99213(c)
    denial(c, 45)
    credit(c, 501, [-4500, 0])
    kind.reopen()
    audit(kind.conn)
    m = sc.meta_get(kind.conn, sc.K_AUDIT)
    m["latest"][field] = value
    sc.meta_set(kind.conn, sc.K_AUDIT, m)
    sc.money_table(kind.conn, TODAY)
    p = sc.panel(kind.conn)                             # the Data tab's "Running on its own"
    assert any(x.startswith("Self-audit of ") for x in p["lines"]), p["lines"]
    sc.data_health(kind.conn, TODAY)
    sc.alert_candidates(kind.conn, today=TODAY)


ODD = [None, "x", "", [], {}, [1, 2], -1, 0, 1.5, True, 10 ** 30, {"n": "x"}, "2026-13-45"]


def _mutate(obj, rng, depth: int = 0) -> None:
    """One field somewhere in the stored summary set to an odd value (an older build's, or a damaged one)."""
    import copy
    if isinstance(obj, dict) and obj:
        k = rng.choice(sorted(obj, key=str))
        if (depth > 0 and rng.random() < 0.35) or not isinstance(obj[k], (dict, list)) or not obj[k]:
            obj[k] = copy.deepcopy(rng.choice(ODD))
        else:
            _mutate(obj[k], rng, depth + 1)
    elif isinstance(obj, list) and obj:
        i = rng.randrange(len(obj))
        if rng.random() < 0.35 or not isinstance(obj[i], (dict, list)) or not obj[i]:
            obj[i] = copy.deepcopy(rng.choice(ODD))
        else:
            _mutate(obj[i], rng, depth + 1)


def test_no_damaged_field_of_the_stored_audit_makes_a_reader_raise(kind):
    """Odd values anywhere in meta selfcheck:audit (seeded, 150 summaries of one to four damaged fields): the one reader,
    the Data tab's panel, Data health and the alerts each answer, never raise."""
    import copy
    import random
    from tests.test_money_review_fixes import background, unsized_world
    c = kind.conn
    unsized_world(c)
    background(c)
    span(c)
    check(c, "2026-09-01", [("ZZ00T0061", SVC2, "99213", 60)])
    credit(c, 501, [-4500, 0])
    kind.reopen()
    audit(kind.conn, AFTER)
    good = sc.meta_get(kind.conn, sc.K_AUDIT)
    rng = random.Random(20261208)
    raised = set()
    for _ in range(150):
        bad = copy.deepcopy(good)
        for _n in range(rng.randint(1, 4)):
            _mutate(bad, rng)
        sc.meta_set(kind.conn, sc.K_AUDIT, bad)
        for name, fn in (("money_table", lambda: sc.money_table(kind.conn, AFTER)), ("panel", lambda: sc.panel(kind.conn)),
                         ("data_health", lambda: sc.data_health(kind.conn, AFTER)),
                         ("alert_candidates", lambda: sc.alert_candidates(kind.conn, today=AFTER))):
            try:
                json.dumps(fn(), default=str)
            except Exception as exc:  # noqa: BLE001  (the test collects what raised, to name it)
                raised.add((name, type(exc).__name__, str(exc)[:80]))
    assert not raised, sorted(raised)[:12]


def test_the_data_tab_stands_when_its_self_check_panel_cannot_be_read(tmp_path, monkeypatch):
    """One panel that cannot be read never takes the other two down: /api/ops/panels answers with the logs and the store
    panels, and the self-check panel's words that it could not be read (logged); the page says those words."""
    from remitwatch import pipeline
    from remitwatch import selfcheck
    from tests.test_hooks import _db, _feed, _server_client
    db = _db(tmp_path)
    pipeline.run_cycle(db, sync=False, local=_feed(tmp_path), email=False, report=False, log=lambda *a: None)
    tc, auth = _server_client(monkeypatch, db)

    def broken(conn, today=None):
        raise ValueError("a summary that cannot be read")
    monkeypatch.setattr(selfcheck, "panel", broken)
    r = tc.get("/api/ops/panels", headers=auth)
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["logs"]["runs"] and got["archive"]["lines"], got
    assert got["selfcheck"] == {"error": "The self-checks could not be read just now. Reload the page in a minute."}
    assert tc.get("/api/ops/selfcheck", headers=auth).json() == got["selfcheck"]
    ops = _node(tmp_path, {"s": got["selfcheck"]})["ops"]
    assert "The self-checks could not be read just now" in ops and "has not run yet" not in ops, ops


# ======================================= 6. money under 50 cents, and a figure with no line, are never "$0"
def test_a_figure_of_a_line_with_money_under_50_cents_is_never_said_as_0(kind, tmp_path, on_day):
    """A check EMA never posted paid a service 40 cents: one line of money to post, 40 cents on it."""
    c = kind.conn
    span(c)
    check(c, "2026-09-01", [("ZZ00T0081", SVC2, "99213", 0.40)])
    kind.reopen()
    a = audit(kind.conn, AFTER)
    assert (a["totals"]["on_table_n"], a["totals"]["on_table_cents"]) == (1, 40), a["totals"]
    w = sc.money_table(kind.conn, AFTER)["words"]
    on_day(AFTER)
    said = [w["head"], w["today"]] + list(w["lines"]) + list(w["email"]) + sc.panel(kind.conn)["lines"]
    assert not [x for x in said if ZERO.search(x)], [x for x in said if ZERO.search(x)]
    assert w["head"].startswith("Money on the table: under $1 on 1 line still needs work"), w["head"]
    page = _page(kind.conn, tmp_path, day=AFTER)
    # the pages say the figure the same way: the lead, the row's and the all row's no-item cells, Today's line, the Data tab
    lead = re.search(r'<div class="rs-table-lead">.*?</div>', page["panel"], re.S).group(0)
    all_gap = re.findall(r'<td class="num">(.*?)</td>', re.search(r'<tr class="rs-table-all">.*?</tr>', page["panel"], re.S).group(0),
                         re.S)[1]
    row_gap = re.findall(r'<td class="num">(.*?)</td>', page["rows"]["not_posted"], re.S)[1]
    for where, text in (("lead", lead), ("all row", all_gap), ("row", row_gap), ("today", page["today"]), ("ops", page["ops"])):
        shown = re.sub(r'title="[^"]*"', "", text)         # the hover gives the exact cents: $0.40
        assert not ZERO.search(shown) and "under $1" in shown, (where, text)
    assert 'title="Exactly $0.40"' in row_gap, row_gap


def test_a_figure_with_no_line_reads_none_never_0(kind, tmp_path, on_day):
    """Only a credit to refund or fix ($45): nothing on the table, no payment fees."""
    credit(kind.conn, 501, [-4500, 0])
    kind.reopen()
    audit(kind.conn)
    w = sc.money_table(kind.conn, TODAY)["words"]
    p = sc.panel(kind.conn)
    said = [w["head"], w["today"]] + list(w["lines"]) + list(w["email"]) + p["lines"]
    assert not [x for x in said if ZERO.search(x)], [x for x in said if ZERO.search(x)]
    assert "Not counted as money on the table: $45 of credits to refund or fix." in w["lines"]
    assert any("every line with money to recover has an item" in x and "Money on the table: none" in x for x in p["lines"]), p["lines"]
    ops = _node(tmp_path, {"s": p})["ops"]
    assert not ZERO.search(ops) and "No money on the table" in ops, ops


# ======================================= 7. the parts said add up to the whole said
def test_the_parts_said_add_up_to_the_whole_said_in_the_words_and_the_panels_cells(kind, tmp_path, on_day):
    """The usual 99213 payment is $90.40: one denial an item lists, one no item works. The whole is $180.80, said "$181":
    its parts are said "$91" and "$90" (the exact cents on hover), in the line under the lead, Today's line, the email's
    lines by kind and the Results panel's cells."""
    c = kind.conn
    _usual_99213(c, paid=90.40)
    denial(c, 45)
    _item(c, 46, denial(c, 46))
    kind.reopen()
    a = audit(kind.conn)
    assert (a["totals"]["listed_cents"], a["totals"]["gap_cents"]) == (9040, 9040)
    w = sc.money_table(kind.conn, TODAY)["words"]
    whole = int(re.search(r"Money on the table: \$([\d,]+)", w["head"]).group(1).replace(",", ""))
    listed = int(re.search(r"The lists hold \$([\d,]+)", w["lines"][0]).group(1).replace(",", ""))
    gap = int(re.search(r"\$([\d,]+) on \d+ lines? (?:has|have) no item", w["lines"][0]).group(1).replace(",", ""))
    assert (whole, listed + gap) == (181, 181), (w["head"], w["lines"][0])
    assert w["today"].endswith("$90 has no item yet."), w["today"]
    assert "- Denials: $91 on the lists, $90 with no item, 50% on the lists" in w["email"], w["email"]
    page = _page(kind.conn, tmp_path)
    for row in (re.search(r'<tr class="rs-table-all">.*?</tr>', page["panel"], re.S).group(0), page["rows"]["denials"]):
        cells = re.findall(r'<td class="num">(.*?)</td>', row, re.S)
        shown = [int(x) for x in (re.search(r">\$([\d,]+)</span>", cells[i]).group(1).replace(",", "") for i in (0, 1))]
        assert shown == [91, 90], (shown, row)
        assert 'title="Exactly $90.40"' in cells[0] and 'title="Exactly $90.40"' in cells[1], row


# ======================================= 8. the Data tab with an audit of an earlier ISO week
def test_the_data_tab_says_not_measured_this_week_with_an_audit_of_an_earlier_week(kind, tmp_path, on_day):
    """docs/TROUBLESHOOTING.md: 'Money on the table says "Not measured this week" (Results' panel, Today's line, the Data
    tab, the weekly email)'. An audit of Nov 22 read on Dec 7 (another ISO week): the Data tab says so too, with the last
    figure and its day."""
    c = kind.conn
    _usual_99213(c)
    denial(c, 45)
    _item(c, 46, denial(c, 46))
    kind.reopen()
    audit(kind.conn)
    t = sc.money_table(kind.conn, "2026-12-07")
    assert not t["this_week"] and t["words"]["head"].startswith("Not measured this week")
    on_day("2026-12-07")
    p = sc.panel(kind.conn)
    assert any(x.startswith("Self-audit of 2026-11-22 (not measured this week: this is the last one): ") for x in p["lines"]), p["lines"]
    page = _node(tmp_path, {"t": t, "s": p})
    assert "not measured this week" in page["today"].lower()
    line = re.findall(r'data-op-table="1">([^<]*)', page["ops"])
    assert line == ["Not measured this week (the last self-audit, of Nov 22, found $180 on the table)"], line
    assert (p["audit_this_week"], p["audit_day"]) == (False, "Nov 22")
    # the same audit read in its own week: the figure as it stands
    on_day(TODAY)
    p = sc.panel(kind.conn)
    assert p["audit_this_week"] is True
    line = re.findall(r'data-op-table="1">([^<]*)', _node(tmp_path, {"s": p})["ops"])
    assert line == ["$180 on the table, 50% of it on the lists (Results shows it by kind)"], line


# ======================================= 9. one line with no usual payment reads "to size it"
def test_the_rows_line_about_one_line_with_no_usual_payment_reads_it(kind, tmp_path, on_day):
    c = kind.conn
    _usual_99213(c)
    _two_paid_11102(c)
    denial(c, 41, code="11102", charge=200)
    kind.reopen()
    audit(kind.conn)
    row = _page(kind.conn, tmp_path)["rows"]["denials"]
    said = re.findall(r'<div class="small muted">(\d+ lines? with no usual payment to size[^<]*)', row)
    assert said == ["1 line with no usual payment to size it ("], said


# ======================================= 10. a part under a dollar beside a whole that holds it
DOLLARS = re.compile(r"\$(\d[\d,]*)")


def _cents_said(text: str) -> int:
    m = DOLLARS.search(text)
    return int(m.group(1).replace(",", "")) if m else 0


def listed_90_60_and_a_gap_of_60_cents(c) -> None:
    """Two checks EMA never posted: bill 871's 99213 $90.60 (an item lists it) and bill 870's 99213 $0.60 (no item). The
    table holds $91.20, said "$91"."""
    background(c)
    span(c)
    tk = check(c, "2026-09-02", [("ZZ00T0871", SVC2, "99213", 90.60)])
    lk = c.execute("SELECT line_key FROM lines WHERE transaction_key = ?", (tk,)).fetchone()[0]
    ema_line(c, 871, svc=SVC2, cpt="99213", bill="ZZ00T0871", ins_paid=0, balance=15000, status_class="pending")
    add_item(c, "F-871", signal="REMIT_NOT_POSTED", category="posting", line_key=lk, patient_control_number="ZZ00T0871C001",
             service_date=SVC2, procedure_code="99213", shortfall_cents=9060)
    check(c, "2026-09-03", [("ZZ00T0870", SVC2, "99213", 0.60)])
    ema_line(c, 870, svc=SVC2, cpt="99213", bill="ZZ00T0870", ins_paid=0, balance=15000, status_class="pending")


def test_the_parts_said_add_up_to_the_whole_said_when_a_part_is_under_a_dollar(kind, tmp_path, on_day):
    """$91.20 said "$91": its parts $90.60 and $0.60 are said "$90" and "$1" (never "$91" and "$1"), under the lead, in the
    email's row and in the Results panel's cells."""
    listed_90_60_and_a_gap_of_60_cents(kind.conn)
    kind.reopen()
    a = audit(kind.conn, AFTER)
    t = a["totals"]
    assert (t["listed_cents"], t["gap_cents"], t["on_table_cents"]) == (9060, 60, 9120), t
    on_day(AFTER)
    table = sc.money_table(kind.conn, AFTER)
    w = table["words"]
    whole = _cents_said(w["head"])
    under = [x for x in w["lines"] if x.startswith("The lists hold")]
    assert whole == 91 and under, (w["head"], w["lines"])
    said = [int(x.replace(",", "")) for x in DOLLARS.findall(under[0])][:2]
    assert said == [90, 1], under[0]
    row = [x for x in w["email"] if x.startswith("- Payments EMA never posted")]
    assert [int(x.replace(",", "")) for x in DOLLARS.findall(row[0])][:2] == [90, 1], row
    cells = re.findall(r'title="Exactly [^"]*">([^<]*)</span>', _node(tmp_path, {"t": table})["rows"]["not_posted"])
    assert [int(x.replace("$", "").replace(",", "")) for x in cells if x.startswith("$")][:2] == [90, 1], cells


def test_a_part_with_money_that_takes_no_dollar_is_said_under_1():
    """$1.20 said "$1" over two parts of $0.60: one takes the dollar, the other is "under $1", never a second "$1"."""
    assert sc._parts_said(120, [60, 60]) == [100, 49]
    assert [sc._dollars(x) for x in sc._parts_said(120, [60, 60])] == ["$1", "under $1"]
    assert sc._parts_said(18080, [9040, 9040]) == [9100, 9000]      # the largest remainder, as before
    assert sc._parts_said(10049, [10000, 49]) == [10000, 49]        # $100 said whole: its 49 cents stay under $1


def test_a_cell_with_no_line_reads_none_never_0(kind, tmp_path, on_day):
    """Only bill 871's $90.60, which an item lists: the not-posted row's No item and Decided cells hold no line, and nothing
    on the table is decided by a person (the All row's Decided cell). They read "none", never "$0"."""
    listed_90_60_and_a_gap_of_60_cents(kind.conn)
    for table in ("lines", "claims"):           # bill 870's answer gone whole (a claim with no line is paid at its level)
        kind.conn.execute(f"DELETE FROM {table} WHERE patient_control_number = 'ZZ00T0870C001'")
    kind.conn.commit()
    kind.reopen()
    audit(kind.conn, AFTER)
    on_day(AFTER)
    out = _node(tmp_path, {"t": sc.money_table(kind.conn, AFTER)})
    every = re.search(r'<tr class="rs-table-all">.*?</tr>', out["panel"], re.S).group(0)
    for row, none_at in ((out["rows"]["not_posted"], [1, 3]), (every, [3])):
        cells = [x.strip() for x in re.findall(r'<td class="num">(.*?)</td>', row, re.S)]
        assert not [x for x in cells if ZERO.search(x)], cells
        assert [i for i, x in enumerate(cells) if '<span class="muted">none</span>' in x] == none_at, cells


# ======================================= 11. the account of the payments' own adjustments, said with its dollars
def test_the_takebacks_note_never_says_0_taken_back_when_only_money_was_paid_back(kind):
    """The payer's whole payments only paid money back (an 835 PLB WO below zero: $5 returned); nothing was taken."""
    c = kind.conn
    background(c)
    span(c)
    lk = remit(c, "2026-09-01", "ZZ00T0880C001", [("99213", 150, 90, [("CO", "45", 60)], SVC2)])[0]
    tk = tk_of(c, lk)
    ema_check(c, "CHK-880", "2026-09-05", "2026-09-05", trace_key=tk)
    plb(c, tk, "WO", "ZZ00T0880C001", -500, "TESTCARE HEALTH", "2026-09-01")
    ema_line(c, 880, svc=SVC2, cpt="99213", bill="ZZ00T0880", ins_paid=9500, contractual=6000, balance=0, status_class="paid")
    kind.reopen()
    a = audit(kind.conn, AFTER)
    assert a["plb"]["recouped_cents"] == 0 and a["plb"]["returned_cents"] == -500, a["plb"]
    rows = {r["key"]: r for r in sc.money_table(kind.conn, AFTER)["latest"]["rows"]}
    notes = " ".join(rows["takebacks"]["notes"])
    assert not ZERO.search(notes) and "paid back $5" in notes, notes


def _said(t: dict) -> str:
    """Every word the money on the table says: its head, its lines, Today's line, the email's section and each row's notes."""
    w = t["words"]
    rows = (t.get("latest") or {}).get("rows") or []
    return " | ".join([w["head"], w["today"]] + list(w["lines"]) + list(w["email"]) + [n for r in rows for n in r["notes"]])


def test_money_a_payer_kept_as_a_claim_adjustment_or_paid_as_interest_is_said_with_its_dollars(kind):
    """A payment's PLB CS of $40 (money the payer kept from the check that is not a fee) and an L6 of -$7 (interest paid)
    land in the account's adjustment and interest buckets: both are said with their dollars (the owner's rule 1), on the
    page's lines and on the takebacks and fees rows."""
    c = kind.conn
    lk = remit(c, "2026-04-10", "ZZ00T0981C001", [("99213", 150, 90, [("CO", "45", 60)], "2026-04-01")])[0]
    tk = tk_of(c, lk)
    c.execute("UPDATE transactions SET payment_amount_cents = 5700 WHERE transaction_key = ?", (tk,))
    plb(c, tk, "CS", "ADJUSTMENT", 4000, "TESTCARE HEALTH", "2026-04-10")
    plb(c, tk, "L6", "INTEREST", -700, "TESTCARE HEALTH", "2026-04-10")
    kind.reopen()
    a = audit(kind.conn)
    assert (a["plb"]["adjustment_cents"], a["plb"]["interest_cents"]) == (4000, -700)
    t = sc.money_table(kind.conn, TODAY)
    words = _said(t)
    assert "kept $40 as claim adjustments" in words and "paid $7 of interest" in words, words
    rows = {r["key"]: r for r in t["latest"]["rows"]}
    assert any("$40" in n and "$7" in n for n in rows["takebacks"]["notes"]), rows["takebacks"]["notes"]


def test_the_leads_sentences_for_one_bill_and_one_service_read_right(kind):
    """One service paid twice by one payer while EMA holds one payment, and one bill paid on a check EMA posted that EMA has
    no lines for: '1 service looks paid twice' and '1 bill ... has no lines in EMA to compare it with'."""
    c = kind.conn
    ema_check(c, "CHK-0", "2026-06-01", "2026-06-01")
    tk1 = check(c, "2026-09-01", [("ZZ00T0054", SVC2, "99213", 90)])
    tk2 = check(c, "2026-09-08", [("ZZ00T0054", SVC2, "99213", 90)])
    ema_check(c, "CHK-1", "2026-09-05", "2026-09-05", trace_key=tk1)
    ema_check(c, "CHK-2", "2026-09-12", "2026-10-20", trace_key=tk2)
    ema_line(c, 554, svc=SVC2, cpt="99213", bill="ZZ00T0054", ins_paid=9000, balance=0, status_class="paid")
    check(c, "2026-09-01", [("ZZ00T0056", SVC2, "99213", 90)])
    tk3 = check(c, "2026-09-02", [("ZZ00T0057", SVC2, "99213", 70)])
    ema_check(c, "CHK-3", "2026-09-06", "2026-09-06", trace_key=tk3)
    kind.reopen()
    a = audit(kind.conn, AFTER)
    p = a["rows"]["not_posted"]
    assert (p["paid_twice_n"], p["nolines_n"]) == (1, 1)
    lines = sc.money_table(kind.conn, AFTER)["words"]["lines"]
    twice = [x for x in lines if "paid twice" in x]
    nolines = [x for x in lines if "no lines in EMA" in x]
    assert twice and twice[0].startswith("1 service looks paid twice"), twice
    assert nolines and "1 bill paid on checks EMA posted has no lines in EMA to compare it with" in nolines[0], nolines


# ======================================= 12. a damaged blindness reading or summary never takes a page down
def test_money_table_stands_when_the_stored_blindness_reading_is_damaged(kind):
    from remitwatch.detect import ensure_schema
    ensure_schema(kind.conn)
    background(kind.conn)
    audit(kind.conn, AFTER)
    au = copy.deepcopy(sc.meta_get(kind.conn, sc.K_AUDIT))
    au["latest"]["blind"] = {"cents": 500, "sources": 7}
    sc.meta_set(kind.conn, sc.K_AUDIT, au)
    kind.conn.commit()
    t = sc.money_table(kind.conn, AFTER)
    assert t["measured"] and any("RemitWatch cannot check $5" in x for x in t["words"]["lines"]), t["words"]["lines"]


def test_the_data_tab_page_stands_on_a_damaged_audit_summary(kind, tmp_path, on_day):
    """Figures of the stored summary that are not numbers (a dict, a list, text) and a day or totals that cannot be read:
    the Data tab's page shows no "NaN" and no "[object Object]"."""
    background(kind.conn)
    audit(kind.conn, AFTER)
    au = copy.deepcopy(sc.meta_get(kind.conn, sc.K_AUDIT))
    au["latest"].update(gaps_n={"n": 2}, gaps_cents="x", today=5, totals="abc", gaps_owed_back_n=[1], wasted_n={"n": 2})
    sc.meta_set(kind.conn, sc.K_AUDIT, au)
    kind.conn.commit()
    on_day(AFTER)
    ops = _node(tmp_path, {"s": sc.panel(kind.conn)})["ops"]
    assert "NaN" not in ops and "[object Object]" not in ops, ops[:2000]
    assert "of an unknown day" in ops, ops[:2000]


# ======================================= 13. what the audit could not measure is named, never counted as none
def test_a_rule_that_could_not_run_and_emas_lines_missing_are_said_as_left_out(kind, monkeypatch, on_day):
    """The denials rule raises (a store it cannot read) and EMA's lines are not on file: the money table's lines and the
    email say what is left out of the figures, and Today's line that part could not be checked, never "none found" alone.
    The error itself is never said (the bundle carries it)."""
    import sqlite3

    def broken(facts, idx):
        raise sqlite3.OperationalError("no such column")
    monkeypatch.setattr(sc, "_cov_denials", broken)
    _usual_99213(kind.conn)
    denial(kind.conn, 45)
    kind.reopen()
    audit(kind.conn)
    w = sc.money_table(kind.conn, TODAY)["words"]
    said = [x for x in w["lines"] if x.startswith("Left out of these figures")]
    assert said == ["Left out of these figures, never counted as none: the self-audit's rule for denials could not run. The "
                    "diagnostic bundle on the Data tab says why.",
                    "Left out of these figures, never counted as none: EMA's lines are not on file, so EMA's automatic "
                    "write-offs, claims never answered, second payers and credits were not checked."], w["lines"]
    assert all(x in w["email"] for x in said)
    assert w["today"].endswith("Part of it could not be checked: Results says which."), w["today"]
    assert "OperationalError" not in " ".join(w["lines"]) and "no such column" not in " ".join(w["lines"])
