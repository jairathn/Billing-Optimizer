"""Today's plan counts what Work now holds, and each step opens just that (GET /api/brief, static/today.js). The biggest batch, the
batches under the plan, what EMA wrote off and the claims never answered went by an item's status and window alone: an item the analysis
had found done, let go or past every window was still "to do" by its status, so a person was sent to a pile whose items were mostly
settled. Step 1 (what closes this week) was counted as its list before. What a person already sent stays named on its batch.

Both hosts: the server's store and the serverless host's copy of it. The rows are invented and written in by hand, the way the analysis
writes them."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

from tests.test_ask_rates import built, get     # noqa: F401  (built: a store the analysis has run on)
from tests.test_open_and_expired import ACORN, BIRCH, KIND, NPI_A, add, fill_live, rows_of, site     # noqa: F401  (site: both hosts)

CLAIM = "denial,bundling,downcoding,underpayment"
STATES = ("work_now", "done", "accepted", "expired", "cant_check", "waiting")


def item(i: int, state: str, cents: int, payer: str = ACORN, **kw) -> dict:
    row = dict(rows_of()[0], signal="DENIED_OTHER", category="denial", actionable="appeal", carc="50", status="open", month="2026-03", year="2026",
               payer_group=payer, payer_kind=KIND[payer], rendering_provider_npi=NPI_A, appeal_deadline="2099-01-01", line_key=f"line-{i:03d}",
               finding_id=f"{0xB1000 + i:024x}", work_state=state, shortfall_cents=cents)
    return dict(row, **kw)


def pile(first: int, cents: int, payer: str = ACORN, **kw) -> list[dict]:
    """One item of each state, the settled ones worth the most."""
    return [item(first + i, state, cents * (1 if state == "work_now" else 7), payer, **kw) for i, state in enumerate(STATES)]


def behind(site, **kw) -> tuple[int, int]:     # noqa: F811
    """The list a step's button opens (today.js goWork: To do and Started, inside a window, in Work now)."""
    got = get(site, "/api/findings", **dict(dict(category=CLAIM, live=1, status="open,in_progress", deadline="valid", state="todo", limit=1), **kw))
    return got["total"], got["shortfall_cents"] or 0


def figure(x: dict) -> tuple[int, int]:
    return x["n"], x["cents"]


def test_a_batch_holds_what_is_in_work_now(site):     # noqa: F811
    """Acorn's pile holds the most money by status, and all but one item of it is settled: Birch's is the biggest to work."""
    acorn, birch = pile(0, 5000), [item(20 + i, "work_now", 4000, BIRCH) for i in range(2)]
    sent, started = item(30, "waiting", 900, BIRCH, status="appealed"), item(31, "work_now", 300, BIRCH, status="in_progress")
    fill_live(site, acorn + birch + [sent, started])
    b = get(site, "/api/brief")
    top, second = b["batches"]
    assert [(x["payer_group"], figure(x)) for x in (top, second)] == [(BIRCH, (3, 8300)), (ACORN, (1, 5000))]
    assert (top["started_n"], top["sent_n"], second["sent_n"]) == (1, 1, 0)       # what was sent left the pile, and is still said
    for x in (top, second):
        assert behind(site, payer=x["payer_group"], kind=x["kind"]) == figure(x)
    assert figure(b["work"]["total"]) == (4, 13300)                               # the line over the batches: what they add up to


def test_a_batch_whose_every_item_is_settled_is_no_batch(site):     # noqa: F811
    fill_live(site, [x for x in pile(0, 5000) if x["work_state"] in ("done", "accepted", "expired")])
    b = get(site, "/api/brief")
    assert b["batches"] == [] and figure(b["work"]["total"]) == (0, 0)


def test_a_waiting_item_whose_follow_up_day_came_is_in_its_batch(site):     # noqa: F811
    """Work now's list holds the follow-ups that are due: so does the batch."""
    fill_live(site, [item(0, "waiting", 700, follow_up_on="2026-01-05"), item(1, "waiting", 900, follow_up_on="2099-01-05")])
    (x,) = get(site, "/api/brief")["batches"]
    assert figure(x) == (1, 700) == behind(site, payer=ACORN, kind=x["kind"])


def test_what_ema_wrote_off_is_counted_as_the_list_it_opens(site):     # noqa: F811
    items = pile(0, 6000, written_off_cents=800, ema_handling="written_off") + pile(10, 1000, BIRCH, written_off_cents=100, ema_handling="written_off")
    fill_live(site, items)
    wo = get(site, "/api/brief")["written_off"]
    now = [x for x in items if x["work_state"] == "work_now"]
    assert figure(wo) == add(now) == (2, 7000) == behind(site, handling="written_off")
    assert wo["written_off_cents"] == 900
    assert [(p["payer_group"], p["n"], p["cents"]) for p in wo["payers"]] == [(ACORN, 1, 6000), (BIRCH, 1, 1000)]


def test_claims_never_answered_are_counted_as_the_list_they_open(site):     # noqa: F811
    items = pile(0, 2000, signal="NO_ANSWER", actionable="review", carc=None) + pile(10, 3000, signal="REJECTED_PRE_PAYER", actionable="correct_and_resubmit", carc=None)
    items[1]["appeal_deadline"] = "2098-01-01"                                      # a done one with the soonest date
    fill_live(site, items)
    na = get(site, "/api/brief")["no_answer"]
    assert figure(na["chase"]) == (1, 2000) == behind(site, kind="chase")
    assert na["chase"]["first_deadline"] == "2099-01-01"
    assert figure(na["rejected"]) == (1, 3000)


def test_items_with_no_filing_date_wait_for_a_decision_while_they_are_in_work_now(site):     # noqa: F811
    from remitwatch import runtime
    day = runtime.practice_today(-10)
    items = pile(0, 1500, signal="CODE_CHANGED", category="downcoding", actionable="review", appeal_deadline=None, payment_date=day)
    old = pile(10, 400, signal="CODE_CHANGED", category="downcoding", actionable="review", appeal_deadline=None, payment_date="2025-02-01")
    fill_live(site, items + old)
    with_day = item(40, "work_now", 100, payment_date=day)
    fill_live(site, items + old + [with_day])
    b = get(site, "/api/brief")
    assert figure(b["decide"]) == (1, 1500) == behind(site, deadline="decide")
    assert (b["work"]["undated_n"], b["work"]["undated_cents"]) == (2, 1900)


def test_ask_says_the_plan_as_today_does(site):     # noqa: F811
    from remitwatch import ask_status
    fill_live(site, pile(0, 5000, written_off_cents=800, ema_handling="written_off") + pile(10, 2000, BIRCH, signal="NO_ANSWER", actionable="review", carc=None))
    got = ask_status.tool_today({}, {})
    said = {s["title"]: (s.get("items") or s.get("claims"), s["dollars"]) for s in got["plan"]["steps"] if s.get("dollars")}
    assert set(said.values()) == {(1, 50), (1, 20)}, said
    assert [(x["payer"], x["items"], x["dollars"]) for x in got["batches"]["batches"]] == [(ACORN, 1, 50), (BIRCH, 1, 20)]
    assert got["batches"]["inside_a_filing_window_dollars"] == 70


STEPS = r"""
const fs = require('fs'), vm = require('vm');
const box = { state: { meta: {}, brief: null }, window: {}, document: { addEventListener() {} }, localStorage: { getItem() { return null; } }, console,
  matchMedia: () => ({ matches: false, addEventListener() {} }), esc: x => String(x == null ? '' : x), money: c => '$' + c, setTimeout() {}, addEventListener() {} };
vm.createContext(box);
vm.runInContext(fs.readFileSync(process.argv[2] + '/today.js', 'utf8'), box);
const b = JSON.parse(fs.readFileSync(0, 'utf8'));
box.b = b;
const went = vm.runInContext(`(() => { const out = tdSteps(b, {blind: false}).filter(s => s.btn).map(s => [s.title, s.go]); let g = null; goWork = f => { g = f; };
  const bt = {dataset: {batch: '0'}}; bindBatches({querySelectorAll: () => [bt]}, b); bt.onclick(); return JSON.stringify({steps: out, batch: g}); })()`, box);
console.log(went);
"""


def test_every_button_of_the_plan_opens_work_now(tmp_path):
    """The list behind a step is asked for by its state: without it the Worklist lists every state (desk.js deskFilter)."""
    b = {"ready": True, "today": "2026-12-01", "work": {"total": {"n": 3, "cents": 300, "due7_n": 0, "due30_n": 0}, "types": [], "undated_n": 5, "undated_cents": 50},
         "work_types": [], "labels": {}, "batches": [{"kind": "check", "payer_group": ACORN, "n": 1, "cents": 100, "claims": 1, "first_deadline": "2026-12-20"}],
         "written_off": {"n": 1, "cents": 100, "payers": []}, "no_answer": {"chase": {"n": 1, "cents": 100}, "rejected": {"n": 0}},
         "decide": {"n": 1, "cents": 10, "groups": [{"signal": "CODE_CHANGED", "payer_group": ACORN, "n": 1, "cents": 10}], "days": 120}}
    js = tmp_path / "steps.js"
    js.write_text(STEPS, encoding="utf-8")
    static = str(Path(__file__).resolve().parents[1] / "remitwatch" / "static")
    run = subprocess.run(["node", str(js), static], input=json.dumps(b), capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr[-1500:]
    got = json.loads(run.stdout)
    assert len(got["steps"]) == 4 and all(go.get("state") == "todo" for _title, go in got["steps"]), got["steps"]
    assert got["batch"]["state"] == "todo" and got["batch"]["payer"] == ACORN
    text = Path(static, "today.js").read_text(encoding="utf-8")
    assert re.search(r"see-undated'\)\.forEach\(.*?deadline:'older', state:'todo'", text)     # the link inside the decide step's words


@pytest.mark.parametrize("live", [None, ("1", [])])
def test_the_brief_without_a_state_asked_for_reads_every_item(live):
    """The brief itself (remitwatch.insights) takes the condition from the site: called without one it counts by status and window, as the
    stores of an earlier release are read."""
    import sqlite3

    from remitwatch import detect, insights
    c = sqlite3.connect(":memory:")
    detect.ensure_schema(c)
    c.execute("INSERT INTO findings (finding_id, signal, category, actionable, status, work_state, payer_group, shortfall_cents, appeal_deadline) "
              "VALUES ('a','DENIED_OTHER','denial','appeal','open','done','Acorn Health',500,'2099-01-01')")
    kw = {} if live is None else {"live": live}
    assert [x["n"] for x in insights.batches(c, "2026-12-01", **kw)] == [1] and insights.work(c, "2026-12-01", **kw)["total"]["n"] == 1
