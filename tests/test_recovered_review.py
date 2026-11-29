"""
The independent review of the Recovered change (db81d94: what RemitWatch claims as its own counts only results' bucket a,
the money paid after a person's work in RemitWatch; the owner, 29 Nov 2026: "RemitWatch hasn't saved us any money because
nothing has been worked on the platform yet"). Each test failed on db81d94 for the reason its docstring gives.

The rules these tests hold (both store kinds wherever a store is used):
- one definition of Recovered on every page and in the email the hosts send, every figure opening the exact list it
  counts, with words that never call money nobody worked RemitWatch's, "found by RemitWatch" or "paid after rework";
- money paid after the flag and taken back is paid back first, in the group it was counted in, by any later payment:
  a reprocessing never turns money paid before anyone worked the item into money recovered by the work, however the payer
  splits it, and a same-day reprocessing nets on that day and leaves nothing owed;
- bookkeeping (a payment marked posted) is never work that recovers money;
- every counted dollar is in the return on cost and the month, week, person and work lists, never only the first twelve
  events an item keeps for display;
- both hosts' runs work the Results figures out, and figures an older build stored are worked out again.

Every patient, claim, check, payer, person and amount is invented (the builders of tests/test_results.py and
tests/test_states.py). Several tests are the reviewers' own, from the review's two lenses (figures and words).
"""
from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess

import pytest

from remitwatch import actions, report, results, runtime
from tests import ema_fixtures as F
from tests.test_results import TODAY, _env, dash, denial, ema_line, ema_pay, fax, money_of, paid, run  # noqa: F401  (_env: the practice's zone)
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import event, item, ln, new_store, remit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(ROOT, "remitwatch", "static")

# Results' own code (results.js) with index.html's helpers, in node (tests/test_scoreboard_year.py's way): the scoreboard
# and the figures of an invented world, as the API gives them
PAGE_JS = r"""
const fs = require('fs'), path = require('path'), vm = require('vm');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /function qs\([^\n]*\n/].map(re => grab(html, re)).join('\n');
const ctx = { console, state: {}, $: () => null, document: { querySelector: () => null, querySelectorAll: () => [], getElementById: () => null } };
vm.createContext(ctx);
vm.runInContext(helpers + read('results.js'), ctx);
const p = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
ctx.state.rsScore = p.sb; ctx.state.rsData = p.d;
const out = { score: ctx.rsScoreHtml(p.sb), sum: ctx.rsSumFigsHtml(p.sb), money: ctx.rsMoneyHtml(p.d) };
const box = { clientWidth: 900, hidden: true, innerHTML: '', querySelectorAll: () => [] };
ctx.rsChartDraw(box, p.sb, p.d.money);
out.chart = box.innerHTML; out.chart_hidden = box.hidden;
console.log(JSON.stringify(out));
"""


def _page(tmp_path, sb: dict, d: dict) -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    js, data = tmp_path / "page.js", tmp_path / "page.json"
    js.write_text(PAGE_JS, encoding="utf-8")
    data.write_text(json.dumps({"sb": sb, "d": d}), encoding="utf-8")
    res = subprocess.run([node, str(js), STATIC, str(data)], capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr[-2000:]
    return json.loads(res.stdout)


def _tile(page_html: str, pattern: str) -> tuple[str, str, str]:
    """(the list it opens, the words on hover, the figure shown) of a Results tile whose name matches the pattern."""
    m = re.search(r'<div class="kpi rs-tile[^"]*"([^>]*)><div class="l">(?:' + pattern + r')</div><div class="v">([^<]*)</div>', page_html)
    assert m, f"no tile named {pattern!r}"
    key = re.search(r'data-key="([^"]*)"', m.group(1))
    hover = re.search(r'title="([^"]*)"', m.group(1))
    return (key.group(1) if key else ""), html.unescape(hover.group(1) if hover else ""), m.group(2)


def _cents(entries) -> int:
    return sum(int(c) for _f, c in entries)


def _worked_and_unworked(s):
    """F1: faxed through RemitWatch on Apr 5, paid $150 on Apr 20 (bucket a). F2: nobody worked it, paid $50 on Apr 25
    (bucket c). RemitWatch can claim $150; $200 came back after the flag."""
    fid, _ = denial(s, 1)
    fax(s, fid, "2026-04-05")
    paid(s, 1, on="2026-04-20", amount=150)
    denial(s, 2)
    paid(s, 2, on="2026-04-25", amount=50)
    run(s)
    return fid


def _week(sb: dict) -> dict:
    return next(w for w in sb["weeks"] if w["week"] == sb["this_week"])


# ====================================================================================== the pages: one definition each
def test_the_week_by_week_recovered_tile_opens_the_list_it_counts(store, tmp_path):
    """rv2-1. Results' "Week by week" panel shows the scoreboard's Recovered (bucket a) in a tile that opened 'returned',
    every dollar after the flag, worked or not, and said so on hover: the $150 tile opened a $200 list."""
    _worked_and_unworked(store)
    sb = results.scoreboard(store.conn, TODAY)
    assert (sb["recovered_cents"], dash(store)["money"]["returned_cents"]) == (15000, 20000)
    got = _page(tmp_path, sb, {"money": dash(store)["money"]})
    key, hover, shown = _tile(got["score"], r"Recovered(?: through RemitWatch)?")
    assert shown == "$150"
    assert (key, _cents(results.list_entries(store.conn, key, TODAY))) == (sb["keys"]["recovered"], sb["recovered_cents"])
    assert "worked or not" not in hover and "worked the item in RemitWatch" in hover, hover


def test_this_weeks_back_figure_has_its_own_words_never_recovereds(store, tmp_path):
    """rv2-2. Results' "This week" Back is the week's money after the flag, worked or not, but its hover read the
    scoreboard's Recovered basis ("... with nobody working it in RemitWatch is not counted"): money nobody worked, under
    words that say such money is not counted. The week rows' figure also carried Recovered's own name (recovered_cents):
    one name now means one figure (after_flag_cents)."""
    denial(store, 1)
    paid(store, 1, on="2026-06-29")             # this week (Monday Jun 29); nobody worked the item in RemitWatch
    run(store)
    sb = results.scoreboard(store.conn, TODAY)
    cw = _week(sb)
    assert "recovered_cents" not in cw, sorted(cw)
    assert (sb["this_week"], cw["after_flag_cents"], sb["recovered_cents"]) == ("2026-06-29", 9000, 0)
    got = _page(tmp_path, sb, {"money": dash(store)["money"]})
    m = re.search(r'<a href="#" class="rs-fig[^"]*" data-key="returned:week:2026-06-29" title="([^"]*)"><span class="rs-fig-l">Back</span>'
                  r'<span class="rs-fig-v">\$90</span>', got["sum"])
    assert m, got["sum"][:1500]
    hover = html.unescape(m.group(1))
    assert "worked the item in RemitWatch" not in hover and "is not counted" not in hover, hover
    assert "worked or not" in hover, hover


def test_the_recovered_panel_holds_no_chart_of_money_nobody_worked(store, tmp_path):
    """rv2-3. Nothing was worked in RemitWatch: the panel says "Recovered through RemitWatch $0.00", and the chart drawn
    inside it rose to "$90 since Apr 1" with no visible word that nobody worked that money. The chart of money after the
    flag now stands in Week by week, beside the weeks' own after-flag figures, and its key says what it counts."""
    denial(store, 1)
    paid(store, 1, on="2026-04-20")
    run(store)
    sb = results.scoreboard(store.conn, TODAY)
    m = dash(store)["money"]
    assert (m["a_cents"], m["returned_cents"]) == (0, 9000)
    got = _page(tmp_path, sb, {"money": m})
    assert "<h2>Recovered through RemitWatch</h2>" in got["money"] and 'id="rsChart"' not in got["money"]
    assert 'id="rsChart"' in got["score"]
    assert got["chart_hidden"] is False
    key = html.unescape(re.sub(r"<[^>]+>", " ", got["chart"].split('<div class="rs-key">', 1)[1]))
    assert "$90" in key and "worked or not" in key, key


def test_the_money_panel_explains_each_group_by_its_tiles_name(store, tmp_path):
    """rv2-4 (words). The tiles were renamed, but "How this is counted" still explained "After RemitWatch work", "Found by
    RemitWatch" and "Flagged, no recorded work", and the (c) tile's hover still said "it may have come back anyway"."""
    _worked_and_unworked(store)
    got = _page(tmp_path, results.scoreboard(store.conn, TODAY), {"money": dash(store)["money"]})
    money = got["money"]
    words = html.unescape(money)
    assert "Found by RemitWatch" not in words and "may have come back anyway" not in words
    names = re.findall(r'<div class="kpi rs-tile[^"]*"[^>]*><div class="l">([^<]*)</div>', money)
    assert len(names) == 3, names
    explained = re.search(r"<details[^>]*>(.*?)</details>", money, re.S).group(1)
    for name in names:
        assert f"<b>{html.unescape(name)}</b>" in html.unescape(explained), (name, explained)
    assert "a payment marked posted" not in words          # bookkeeping is not work (see the bookkeeping test below)


def test_money_nobody_worked_is_never_called_found_by_remitwatch_in_a_list_row_or_the_csv(store):
    """rv2-5 (words). Each (b) list row's reason said "found by RemitWatch on <day>", and the CSV's columns and the bucket
    labels the page shows said "Found by RemitWatch" and "After RemitWatch work"."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 80, [("PR", "2", 20), ("CO", "45", 50)])]}])
    item(store, finding_id="S1", signal="SECONDARY_NOT_BILLED", category="denial", line_key=f"{tk}-0-0", claim_key=f"{tk}-0",
         transaction_key=tk, first_seen="2026-04-01T08:00:00+00:00", work_state="work_now", shortfall_cents=2000)
    remit(store, trace=F.check_no(2), paid_on="2026-05-02", payer="MEDICARE SUPPLEMENT TEST",
          claims=[{"pcn": F.claim_id(1, sub=2), "status": "2", "lines": [ln("99213", 150, 20, [("CO", "45", 130)])]}])
    run(store)
    m = dash(store)["money"]
    assert (m["a_cents"], m["b_cents"]) == (0, 2000)
    rows = results.list_rows(store.conn, "returned:b", today=TODAY, per=50)["items"]
    rule = rows[0]["events"][0]["rule"]
    assert "found by RemitWatch" not in rule and "no work in RemitWatch" in rule, rule
    header = results.list_csv(store.conn, "returned:b", today=TODAY).splitlines()[0]
    assert "Found by RemitWatch" not in header and "After RemitWatch work" not in header, header
    assert "Found by RemitWatch" not in json.dumps(results.BUCKET_LABELS) and "Found by RemitWatch" not in json.dumps(m["rules"])


def test_money_paid_late_on_an_item_worked_in_remitwatch_is_never_said_to_have_had_no_work(store, tmp_path):
    """rv2-9 / rv2-3 (readers). Bucket (c) also holds money paid after the payer's answer time on an item a person worked in
    RemitWatch. The new words said all of (c) "came back with no work in RemitWatch", "Flagged, not worked", "came back
    on its own": false for the biller who faxed the appeal 66 days before the payer paid."""
    late, _ = denial(store, 1)
    fax(store, late, "2026-04-05")
    paid(store, 1, on="2026-06-10")                 # 66 days later: past the payer's 45-day answer time, so bucket (c)
    run(store)
    m = dash(store)["money"]
    assert (m["a_cents"], m["c_cents"], m["c_items"]) == (0, 9000, 1)
    assert money_of(store, late)["events"][0]["bucket"] == "c"
    assert results.work_of(store.conn, [late])[late]          # the item was worked in RemitWatch
    no_work = re.compile(r"(no work in RemitWatch|not worked|on its own)(?![^.;]*(answer time|in time))")
    got = _page(tmp_path, results.scoreboard(store.conn, TODAY), {"money": m})
    panel = html.unescape(re.sub(r"<[^>]+>", " ", got["money"].split("<details", 1)[0]))
    assert not [x.group(0) for x in no_work.finditer(panel)], panel
    assert "Nothing worked in RemitWatch has been paid" not in panel, panel      # it was worked, and it was paid (late)
    assert not [x for x in results.email_lines(store.conn, TODAY) if no_work.search(x)]


# =============================================================================================== the email the hosts send
def test_the_weekly_email_that_is_sent_says_what_remitwatch_recovered(store, monkeypatch):
    """rv2-6 / rv2-9. The email both hosts send is report.build_report; results.email_lines, the function the change
    rewrote, had no caller. The owner's email never said what was recovered through RemitWatch."""
    _worked_and_unworked(store)
    monkeypatch.setattr(runtime, "practice_today", lambda *a, **k: TODAY)
    text = report.build_report(store)
    assert "Recovered through work in RemitWatch: $150.00 on 1 item." in text
    came = [x for x in text.splitlines() if "with no work in RemitWatch" in x]
    assert came and "$50.00" in came[0] and "not counted as RemitWatch's" in came[0], came
    # the status table is "Items by status": "scoreboard" means one thing (Results' and Today's)
    assert "## Scoreboard" not in text and "## Items by status" in text


def test_the_weekly_email_lines_say_one_item_in_the_singular(store):
    _worked_and_unworked(store)
    lines = results.email_lines(store.conn, TODAY)
    assert lines[0] == "Recovered through work in RemitWatch: $150.00 on 1 item.", lines[0]
    assert "on 1 item (" in lines[1], lines[1]


def test_items_that_came_back_with_no_work_are_counted_once(store, tmp_path):
    """rv2-7 (figures). One second-payer item: the second payer pays $20 (b) and the first payer later pays $30 (c). The
    email and the Results panel added b_items and c_items: "on 2 items" for one item."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 80, [("PR", "2", 20), ("CO", "45", 50)])]}])
    item(store, finding_id="S1", signal="SECONDARY_NOT_BILLED", category="denial", line_key=f"{tk}-0-0", claim_key=f"{tk}-0",
         transaction_key=tk, first_seen="2026-04-01T08:00:00+00:00", work_state="work_now", shortfall_cents=2000)
    remit(store, trace=F.check_no(2), paid_on="2026-05-02", payer="MEDICARE SUPPLEMENT TEST",
          claims=[{"pcn": F.claim_id(1, sub=2), "status": "2", "lines": [ln("99213", 150, 20, [("CO", "45", 130)])]}])
    remit(store, trace=F.check_no(3), paid_on="2026-05-20",
          claims=[{"pcn": F.claim_id(1, sub=3), "status": "1", "received": "2026-05-10", "lines": [ln("99213", 150, 30, [("CO", "45", 120)])]}])
    run(store)
    m = dash(store)["money"]
    assert (m["b_cents"], m["c_cents"], m["items"], m["bc_items"]) == (2000, 3000, 1, 1)
    came = [x for x in results.email_lines(store.conn, TODAY) if "with no work in RemitWatch" in x]
    assert came and "on 1 item (" in came[0], came
    page = _page(tmp_path, results.scoreboard(store.conn, TODAY), {"money": m})["money"]
    assert "on 2 items" not in html.unescape(re.sub(r"<[^>]+>", " ", page))


# ======================================================================================== the money: what is RemitWatch's
def test_a_posted_in_ema_line_is_bookkeeping_not_work_that_recovers_money(store):
    """rv2-4 (readers). A biller logs "Posted in EMA" on a denial (kind 'posted', bookkeeping: real_work leaves it out).
    The payer pays 13 days later with nobody having asked it anything. results._bucket credited the payment to that line:
    Recovered $90.00, while the lift counted the same item as unworked and paid."""
    fid, _ = denial(store, 1)
    event(store, fid, "posted", at="2026-04-07T14:00:00+00:00", actor="Biller One", note="Posted in EMA")
    paid(store, 1, on="2026-04-20")
    run(store)
    assert fid in {f for f, _c in results.list_entries(store.conn, "lift:unworked:paid", TODAY)}
    sb = results.scoreboard(store.conn, TODAY)
    assert sb["recovered_cents"] == 0, (sb["recovered_cents"], money_of(store, fid)["events"])
    assert "posted" not in sb["basis"]["recovered"]


def test_a_reprocessing_after_work_never_claims_the_money_paid_before_the_work(store):
    """rv2-5 (readers, high). Flagged Apr 1. The payer pays 50 dollars on Apr 10 with nobody working the item. A fax goes
    out on Apr 12; on Apr 25 the payer reprocesses on one remittance: it reverses the 50 and pays 90. Only 40 dollars came
    after the work; Recovered said 90 (the reversed 50 was dropped and the whole 90 credited to the fax)."""
    fid, _ = denial(store, 1)
    paid(store, 1, on="2026-04-10", amount=50)                      # sub 2: after the flag, before any work
    fax(store, fid, "2026-04-12")
    remit(store, trace=F.check_no(150), paid_on="2026-04-25",
          claims=[{"pcn": F.claim_id(1, sub=2), "status": "22", "received": "2026-04-02", "lines": [ln("99213", -150, -50, [("CO", "45", -100)])]},
                  {"pcn": F.claim_id(1, sub=3), "status": "1", "received": "2026-04-02", "lines": [ln("99213", 150, 90, [("CO", "45", 60)])]}])
    run(store)
    m = dash(store)["money"]
    assert (m["returned_cents"], m["a_cents"], m["c_cents"]) == (9000, 4000, 5000), money_of(store, fid)["events"]
    assert results.scoreboard(store.conn, TODAY)["recovered_cents"] == 4000


def test_a_reprocessing_split_over_two_remittances_counts_as_on_one(store):
    """The same reprocessing as above, the reversal on Apr 25 and the new payment on May 2 (two remittances): the 50 dollars
    paid before the work and taken back is paid back first, as it was counted (not RemitWatch's); only the 40 beyond it is
    money after the work."""
    fid, _ = denial(store, 1)
    paid(store, 1, on="2026-04-10", amount=50)
    fax(store, fid, "2026-04-12")
    remit(store, trace=F.check_no(150), paid_on="2026-04-25",
          claims=[{"pcn": F.claim_id(1, sub=2), "status": "22", "received": "2026-04-02", "lines": [ln("99213", -150, -50, [("CO", "45", -100)])]}])
    paid(store, 1, on="2026-05-02", amount=90, sub=3)
    run(store)
    m = dash(store)["money"]
    assert (m["returned_cents"], m["a_cents"], m["c_cents"], m["taken_back_cents"]) == (9000, 4000, 5000, 0), money_of(store, fid)["events"]
    rules = " | ".join(e.get("rule") or "" for e in money_of(store, fid)["events"])
    assert "taken back" in rules, rules


def test_money_paid_and_taken_back_before_the_work_is_paid_back_first_by_a_payment_after_it(store):
    """The payer paid 50 on Apr 10 and took it back on Apr 11, both before anyone worked the item; a fax on Apr 12; 90 on
    Apr 25. The first 50 of the 90 pays back money the payer had already paid with nobody working the item: never
    RemitWatch's. Only the 40 beyond it is recovered through RemitWatch."""
    fid, _ = denial(store, 1)
    paid(store, 1, on="2026-04-10", amount=50)
    remit(store, trace=F.check_no(150), paid_on="2026-04-11",
          claims=[{"pcn": F.claim_id(1, sub=2), "status": "22", "received": "2026-04-02", "lines": [ln("99213", -150, -50, [("CO", "45", -100)])]}])
    fax(store, fid, "2026-04-12")
    paid(store, 1, on="2026-04-25", amount=90, sub=3)
    run(store)
    m = dash(store)["money"]
    assert (m["returned_cents"], m["a_cents"], m["c_cents"]) == (9000, 4000, 5000), money_of(store, fid)["events"]


@pytest.mark.parametrize("repaid_on", ["2026-04-25", "2026-05-02"])
def test_a_reprocessing_in_emas_postings_counts_the_same_on_one_day_or_two(store, repaid_on):
    """The same with EMA's postings of checks no 835 carries: 50 posted Apr 10 (nobody worked the item), a fax Apr 12, a
    takeback of the 50 posted Apr 25 and 90 posted on Apr 25 or May 2. Before, the two-day order gave Recovered 90."""
    fid, _ = denial(store, 1, ema_link=F.link_no(1))
    ema_line(store, F.link_no(1), bill=F.bill_id(1))
    ema_pay(store, F.link_no(1), posted="2026-04-10", cents=5000, check="PAPER1")
    fax(store, fid, "2026-04-12")
    ema_pay(store, F.link_no(1), posted="2026-04-25", cents=-5000, check="PAPER2")
    ema_pay(store, F.link_no(1), posted=repaid_on, cents=9000, check="PAPER3")
    run(store)
    m = dash(store)["money"]
    assert (m["returned_cents"], m["a_cents"], m["c_cents"]) == (9000, 4000, 5000), money_of(store, fid)["events"]


def test_a_same_day_reprocessing_of_money_paid_before_the_flag_leaves_nothing_owed(store):
    """Money paid before the flag (50), reversed after it on the remittance that pays 90 again (nobody worked the item):
    40 dollars came after the flag, on that day. A fax on Jun 1 and 30 dollars more on Jun 10 (inside the answer time):
    those 30 are recovered through RemitWatch. The same-day reprocessing nets on its day; it never leaves 50 dollars
    'owed' that a later payment would pay back in the wrong group."""
    fid, _ = denial(store, flagged="2026-04-10")
    paid(store, on="2026-04-01", amount=50)                         # before the flag: not counted
    remit(store, trace=F.check_no(160), paid_on="2026-05-20",
          claims=[{"pcn": F.claim_id(1, sub=2), "status": "22", "received": "2026-04-02", "lines": [ln("99213", -150, -50, [("CO", "45", -100)])]},
                  {"pcn": F.claim_id(1, sub=3), "status": "1", "received": "2026-05-10", "lines": [ln("99213", 150, 90, [("CO", "45", 60)])]}])
    fax(store, fid, "2026-06-01")
    paid(store, on="2026-06-10", amount=30, sub=4)
    run(store)
    m = dash(store)["money"]
    assert (m["returned_cents"], m["a_cents"], m["c_cents"], m["taken_back_cents"]) == (7000, 3000, 4000, 0), money_of(store, fid)["events"]


def test_a_payment_after_work_that_the_payer_reverses_is_not_an_answer_won(store):
    """A payment now counted and then taken back (the 835 pair is no longer dropped): the worked item is not an answer won
    (the outcomes and the lift read 'answered'), as before the change, and nothing counts."""
    fid, _ = denial(store, 1)
    fax(store, fid, "2026-04-05")
    paid(store, 1, on="2026-04-20")
    remit(store, trace=F.check_no(150), paid_on="2026-05-20",
          claims=[{"pcn": F.claim_id(1, sub=2), "status": "22", "received": "2026-04-02", "lines": [ln("99213", -150, -90, [("CO", "45", -60)])]}])
    run(store)
    att = results.attribute(store.conn, TODAY)
    assert att["answered"].get(fid) != "win"
    m = dash(store)["money"]
    assert (m["returned_cents"], m["items"], m["taken_back_cents"]) == (0, 0, 0)


def test_recovered_opens_an_item_whose_own_history_holds_the_work_or_names_it(store):
    """rv2-12. Two items on one line: F1 (flagged Apr 1, nobody works it) and F2 (flagged Apr 3, Biller Two faxes it on
    Apr 5). The payer pays on Apr 20. The dollar counts once, on F1, as (a) through F2's fax: the list Recovered opens
    shows F1, so its proof names the item that holds the fax."""
    f1, tk = denial(store, 1)
    item(store, finding_id="F2", signal="DENIED_OTHER", line_key=f"{tk}-0-0", claim_key=f"{tk}-0", transaction_key=tk,
         first_seen="2026-04-03T08:00:00+00:00", work_state="work_now")
    fax(store, "F2", "2026-04-05", actor="Biller Two")
    paid(store, 1, on="2026-04-20")
    run(store)
    opened = results.list_entries(store.conn, "returned:a", TODAY)
    assert _cents(opened) == 9000 and len(opened) == 1
    fid = opened[0][0]
    holds = [f for f in (f1, "F2") if results.work_of(store.conn, [f])[f]]
    assert holds == ["F2"]
    rule = money_of(store, fid)["events"][0]["rule"]
    assert fid in holds or any(h in rule for h in holds), (fid, rule)


# ============================================================================ every counted dollar, in every figure of it
def test_the_return_on_cost_and_its_month_lists_add_up_to_recovered(store):
    """rv2-6 (figures). The return on cost and its months' lists were worked out from each item's first 12 events
    (keep_events, kept for display): 13 payments after a fax lost the 13th from the return, the months, the weeks and the
    people, while Recovered counted all of it."""
    fid, _ = denial(store, 1)
    fax(store, fid, "2026-04-05")
    for i in range(13):
        paid(store, 1, on=f"2026-04-{6 + i:02d}", amount=10, sub=2 + i)
    run(store)
    sb = results.scoreboard(store.conn, TODAY)
    assert sb["recovered_cents"] == 13000
    assert _cents(results.list_entries(store.conn, "returned:a", TODAY)) == 13000
    rec = results.save_settings({"costs": {"hosting_month": 40}}, who="o", base_version="", conn=store.conn)
    r = results.roi(dash(store), rec, TODAY)
    assert r["returned_cents"] == sb["recovered_cents"], r["returned_cents"]
    months = [x for x in r["months"] if x["returned_cents"]]
    assert sum(_cents(results.list_entries(store.conn, f"returned:a_month:{x['month']}", TODAY)) for x in months) == sb["recovered_cents"]
    m = dash(store)["money"]
    for rows in ("by_week", "by_month", "by_action", "by_person"):
        assert sum(r["a"] for r in m[rows]) == 13000, rows


def test_the_scoreboard_knows_every_day_money_was_counted_on_an_item(store):
    """The scoreboard's weeks tell a closing payment from money already counted by the days money was counted on each
    item (year_parts' paid_days). Those days were read from the 12 events kept for display: the 13th payment's day was
    missing, so a closure near it could count the same dollars twice in Money back."""
    fid, _ = denial(store, 1)
    fax(store, fid, "2026-04-05")
    for i in range(13):
        paid(store, 1, on=f"2026-04-{6 + i:02d}", amount=10, sub=2 + i)
    run(store)
    days = dash(store)["year_parts"]["paid_days"][fid]
    assert days[0] == "2026-04-06" and days[-1] == "2026-04-18" and len(days) == 13, days


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_a_repricing_requests_recovered_money_is_all_in_the_return_on_cost(tmp_path, kind, monkeypatch):
    """rv2-6 (figures), the realistic way past the 12-event cap: a repricing request (OLD_FEE_SCHEDULE) for 15 visits paid
    on last year's schedule, flagged Apr 15 and faxed Apr 20. On May 1 the payer reprices 13 of them on one remittance
    (each $76.64 reversed and $82.36 paid): 13 x $5.72 = $74.36 recovered through RemitWatch. The return on cost and its
    May list held $68.64."""
    from remitwatch import states
    from tests.test_plan_rates import DOC, DR, many, reversal, types
    from tests.test_sizes_and_rates import World as RWorld
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    monkeypatch.setenv("REMITWATCH_TZ", "America/New_York")
    for k in ("VERCEL", "REMITWATCH_STATE_DIR", "REMITWATCH_EMA_REPORTS"):
        monkeypatch.delenv(k, raising=False)
    states._RESPONSE_CACHE.clear()
    states._RECOVERY_CACHE.clear()
    w = RWorld(tmp_path, kind)
    actions.ensure_fax_tables(w.store.conn)
    types(w, (DOC, "127.80", DR, 1))
    payer = dict(payer="UNITEDHEALTHCARE", payer_id="UHCTEST")
    w.remit(many(100, 25, "99213", "156.66", "76.64", cfi="16", dos="20250610"), "20250701", **payer)
    w.remit(many(200, 25, "99213", "156.66", "82.36", cfi="16", dos="20260105"), "20260310", **payer)
    w.remit(many(900, 15, "99213", "156.66", "76.64", cfi="16", dos="20260112"), "20260215", **payer)
    w.run(today="2026-04-15")
    fid = w.one("signal='OLD_FEE_SCHEDULE'")["finding_id"]
    w.store.conn.execute("UPDATE findings SET first_seen='2026-04-15T12:00:00+00:00' WHERE finding_id=?", (fid,))
    w.store.conn.commit()
    results.refresh(w.store.conn, today="2026-04-15", force=True)
    fax(w.store, fid, "2026-04-20")
    w.remit([reversal(900 + k, "99213", "156.66", "76.64", cfi="16", dos="20260112") for k in range(13)]
            + many(900, 13, "99213", "156.66", "82.36", cfi="16", dos="20260112"), "20260501", **payer)
    w.run(today="2026-06-15")
    results.refresh(w.store.conn, today="2026-06-15", force=True)
    sb = results.scoreboard(w.store.conn, "2026-06-15")
    try:
        assert sb["recovered_cents"] == 13 * (8236 - 7664), sb["recovered_cents"]
        rec = results.save_settings({"costs": {"hosting_month": 40}}, who="o", base_version="", conn=w.store.conn)
        r = results.roi(results.dashboard(w.store.conn), rec, "2026-06-15")
        may = _cents(results.list_entries(w.store.conn, "returned:a_month:2026-05", "2026-06-15"))
        assert (r["returned_cents"], may) == (sb["recovered_cents"], sb["recovered_cents"])
    finally:
        w.store.close()


def test_the_return_counts_money_after_work_dated_ahead_as_the_list_it_opens_and_the_headline_do(store):
    """rv2-10. An EFT dated the first of next month after a fax (the scoreboard keeps such money as a later row): Recovered
    says $90 and its list holds $90; the Return on cost said "$0.00 recovered through RemitWatch" (roi added only the
    months up to today's) and opened that same $90 list."""
    fid, _ = denial(store, 1)
    fax(store, fid, "2026-06-20")
    paid(store, 1, on="2026-07-01")
    run(store)                                      # today is Jun 30
    rec = results.save_settings({"costs": {"hosting_month": 40}}, who="o", base_version="", conn=store.conn)
    r = results.roi(dash(store), rec, TODAY)
    sb = results.scoreboard(store.conn, TODAY)
    listed = _cents(results.list_entries(store.conn, "returned:a", TODAY))
    assert sb["recovered_cents"] == listed == 9000
    assert r["returned_cents"] == listed, (r["returned_cents"], listed)


def test_the_return_counts_every_month_from_the_first_flag_however_long_ago():
    """roi() added at most 36 months counted from the first flag and showed the last 24 of those: three years after the
    first flag, the month money came after work was never in the return."""
    payload = {"money": {"first_flag": "2022-01-15", "by_month": [{"key": "2022-03", "a": 5000, "b": 0, "c": 0, "cents": 5000},
                                                                  {"key": "2026-06", "a": 9000, "b": 0, "c": 0, "cents": 9000}]},
               "lift": {}, "work": {}, "ai_calls_by_month": {}}
    r = results.roi(payload, {"values": {"costs": {"hosting_month": 40}}}, "2026-06-30")
    # every month counts in the return (the page shows the newest 24 of them)
    assert r["returned_cents"] == 14000 and r["months_all"] == 54 and r["cost_cents"] == 54 * 4000
    assert len(r["months"]) == results.MONTHS_SHOWN and r["months"][-1]["month"] == "2026-06" and r["months"][-1]["returned_cents"] == 9000


# ===================================================================================== figures stored by an older build
def _as_the_build_before(store) -> None:
    """The run's lists and figures as the build before db81d94 stored them: no returned:a_month lists, version 1 (and so
    another data_rev: VERSION is part of it)."""
    lists = results._meta(store.conn, results.LISTS_KEY, {})
    lists["lists"] = {k: v for k, v in lists["lists"].items() if not k.startswith("returned:a_month:")}
    results._set_meta(store.conn, results.LISTS_KEY, lists)
    d = dash(store)
    d["counts"] = {k: v for k, v in d["counts"].items() if not k.startswith("returned:a_month:")}
    d["version"] = "1"
    d["rev"] = "an older build's"
    results._set_meta(store.conn, results.DASH_KEY, d)
    store.conn.commit()


def test_figures_stored_by_the_build_before_open_the_months_the_return_on_cost_links(store):
    """rv2-8. With figures the build before stored, the return on cost's month cells linked returned:a_month:<month>, which
    raised KeyError (the page's 404 said to reload, which could not help), and nothing worked them out again: VERSION was
    still "1" and needs_compute compared the analysis only."""
    fid, _ = denial(store, 1)
    fax(store, fid, "2026-04-05")
    paid(store, 1, on="2026-04-20")
    run(store)
    _as_the_build_before(store)
    r = results.roi(dash(store), {"values": {"costs": {"hosting_month": 40}}}, TODAY)
    linked = [x for x in r["months"] if x["returned_cents"]]
    assert [x["month"] for x in linked] == ["2026-04"]
    # the stored figures open the month's list even before they are worked out again
    for x in linked:
        assert _cents(results.list_entries(store.conn, f"returned:a_month:{x['month']}", TODAY)) == x["returned_cents"]
    # and a server's page works them out again after a deploy that changed the rules (no newer analysis needed)
    assert results.needs_compute(store.conn)
    results.refresh(store.conn, today=TODAY)
    assert dash(store)["version"] == results.VERSION and not results.needs_compute(store.conn)
    assert "returned:a_month:2026-04" in results._meta(store.conn, results.LISTS_KEY, {})["lists"]


def test_a_server_page_answers_the_return_on_costs_month_list_with_figures_stored_by_the_build_before(tmp_path, monkeypatch):
    """The same on a server's page (GET /api/results/list): 404 for the month the Return column links."""
    from fastapi.testclient import TestClient

    import remitwatch.api as api
    db = str(tmp_path / "store.sqlite")
    s = new_store(db)
    actions.ensure_fax_tables(s.conn)
    fid, _ = denial(s, 1)
    fax(s, fid, "2026-04-05")
    paid(s, 1, on="2026-04-20")
    run(s)
    _as_the_build_before(s)
    s.close()
    monkeypatch.setattr(results, "_today", lambda *a, **k: str(a[0])[:10] if a and a[0] else TODAY)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    monkeypatch.setattr(api, "PASSWORD", "")
    monkeypatch.setattr(api, "DB_PATH", db)
    api.ensure_server_schema(db)
    c = TestClient(api.app)
    page = c.get("/api/results").json()
    assert page["money"]["a_cents"] == 9000
    r = c.get("/api/results/list", params={"key": "returned:a_month:2026-04", "per": 500})
    assert r.status_code == 200, (r.status_code, r.text)
    from remitwatch import api_results
    api_results.wait_background()


# =========================================================================================== both hosts' runs work them out
def test_a_serverless_run_works_out_the_results_figures_the_pages_read(tmp_path, monkeypatch):
    """rv2-11. results.py said "The daily run calls refresh() on the full store (both hosts)", and the serverless page only
    reads what the run stored, but neither cycle called results.refresh: on the serverless host a full run left no
    figures, so Recovered through RemitWatch, the return and every Results list stayed empty there. The chain is followed
    to its last run: a run that analyses leaves the figures to it (review rv3-hosts-1)."""
    import datetime as dt

    from remitwatch import cloud, ema_reports as er
    from tests import ema_fixtures as EF
    from tests.test_cycle_converges import DATA, _serverless
    for k in ("VERCEL", "VERCEL_ENV", "REMITWATCH_EMA_CLAIM_URL", "REMITWATCH_EMA_PAYER_ALIASES", "REMITWATCH_EMA_LEDGER",
              "REMITWATCH_EMA_REPORT_KEEP", "REMITWATCH_EMA_RETAIN_DAYS", "REMITWATCH_STATE_DIR", "DROPBOX_APP_KEY",
              "DROPBOX_APP_SECRET", "DROPBOX_REFRESH_TOKEN", "SMTP_HOST", "REPORT_TO", "ALERT_WEBHOOK_URL",
              "TRIZETTO_SFTP_USER", "SRFAX_ACCESS_ID", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("REMITWATCH_TMP", str(tmp_path / "scratch"))
    monkeypatch.setenv("DROPBOX_ROOT_PATH", f"/{DATA}")
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", EF.HOST_SUFFIX)
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime(2026, 5, 20, 16, 0, tzinfo=dt.timezone.utc))
    client, state = _serverless(tmp_path, monkeypatch)
    outs = []
    for _ in range(8):
        outs.append(cloud.run_cloud_cycle(state, client, budget_s=600, email=False, log=lambda *a: None))
        if not (outs[-1].get("more") or outs[-1].get("tidy")):
            break
    assert any("detect" in o for o in outs), outs
    assert any("results" in o and "detect" not in o for o in outs), outs
    store, existed = cloud.load_raw(state)
    try:
        assert existed and store.conn.execute("SELECT COUNT(*) FROM detection_runs").fetchone()[0] >= 1
        d = results.dashboard(store.conn)
        assert d is not None and d["version"] == results.VERSION
        assert d["detect_run"] == results.detect_run(store.conn)
    finally:
        store.close()


def test_a_server_cycle_works_out_the_results_figures_before_the_weekly_report_reads_them(tmp_path, monkeypatch):
    """The server's cycle too: the weekly report reads the figures (Recovered through RemitWatch, the year's lines), so the
    cycle works them out after its analysis; before, only a person opening Results did."""
    import datetime as dt

    from remitwatch import ema_reports as er, pipeline
    from remitwatch.store import Store
    from tests import ema_fixtures as EF
    from tests.test_cycle_converges import DATA, world
    for k in ("VERCEL", "VERCEL_ENV", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_CLAIM_URL", "REMITWATCH_EMA_PAYER_ALIASES",
              "REMITWATCH_EMA_LEDGER", "REMITWATCH_EMA_REPORT_KEEP", "REMITWATCH_EMA_RETAIN_DAYS", "REMITWATCH_STATE_DIR",
              "DROPBOX_APP_KEY", "DROPBOX_APP_SECRET", "DROPBOX_REFRESH_TOKEN", "SMTP_HOST", "REPORT_TO", "ALERT_WEBHOOK_URL",
              "TRIZETTO_SFTP_USER", "SRFAX_ACCESS_ID", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    monkeypatch.setenv("REMITWATCH_TMP", str(tmp_path / "scratch"))
    monkeypatch.setenv("DROPBOX_ROOT_PATH", f"/{DATA}")
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", EF.HOST_SUFFIX)
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime(2026, 5, 20, 16, 0, tzinfo=dt.timezone.utc))
    db = str(tmp_path / "data" / "remitwatch.sqlite")
    world(tmp_path / "drop")
    out = pipeline.run_cycle(db, sync=False, local=str(tmp_path / "drop"), force_detect=True, email=False, report=False,
                             log=lambda *a: None)
    assert "detect" in out and "error" not in out, out.get("error")
    s = Store(db)
    try:
        d = results.dashboard(s.conn)
        assert d is not None and d["detect_run"] == results.detect_run(s.conn)
    finally:
        s.close()


# ===================================================================================== the other pages and the docs
def test_the_progress_tab_never_shows_money_nobody_worked_as_recovered_after_rework():
    """rv2-8 / rv2-10. The Progress tab (Insights, Progress) showed every Paid item's dollars, the rules' own closures
    included, as "Paid back: N items paid after rework", "Recovered by month", "Share recovered" and a "Recovered" column
    by payer: a second definition of Recovered, and a claim of work that did not happen. The explorer's column and the
    item's own field said Recovered for the same dollars, and the status filter called Paid "Recovered"."""
    js = open(os.path.join(STATIC, "features.js"), encoding="utf-8").read()
    tab = js[js.index("async function progressTab("):js.index("// each card opens the Worklist list of its own number")]
    assert "paid after rework" not in tab and "after a fix or appeal" not in tab
    assert "<h2>Recovered by month</h2>" not in tab and "Share recovered" not in tab and '<th class="num">Recovered</th>' not in tab
    explorer = js[js.index("function listHtml("):js.index("// ---------------------------------------------------------------- progress")]
    assert '<th class="num">Recovered</th>' not in explorer
    assert "['Recovered', f.recovered_cents" not in js
    index = open(os.path.join(STATIC, "index.html"), encoding="utf-8").read()
    assert '<option value="resolved">Recovered</option>' not in index


def test_the_docs_say_what_the_code_does():
    """rv2-7. OPERATIONS said Money back "Neither counts money paid before RemitWatch flagged an item" (Money back does);
    results.py's docstring said (c) is "Labelled on the page as money that may have come back anyway" and named (b)
    "found by RemitWatch"; the Recovered basis listed "a payment marked posted" as work."""
    ops = " ".join(open(os.path.join(ROOT, "docs", "OPERATIONS.md"), encoding="utf-8").read().split())
    bullet = ops[ops.index("- **Money back**"):ops.index("- **Lost to deadlines**")]
    assert "Neither counts money paid before RemitWatch flagged an item" not in bullet
    assert "a payment marked posted" not in ops
    assert "recovered dollars by month" not in ops
    readme = " ".join(open(os.path.join(ROOT, "README.md"), encoding="utf-8").read().split())
    assert "recovered dollars by month" not in readme
    doc = " ".join(results.__doc__.split())
    assert "Labelled on the page as money that may have come back anyway, with the measured rate" not in doc
    assert "(b) found by RemitWatch" not in doc
    assert "a payment marked posted" not in doc
