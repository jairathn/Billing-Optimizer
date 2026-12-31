"""The weekly self-audit's figure of its own for the money nothing on file can judge yet (selfcheck.UNSEEN_AS): an answer due after
the newest files end, or a line whose own item says it can't be checked.

Until 30 Dec 2026 the check counted such lines as money with no item (625 of its 902 gaps), so a real miss could not be seen among
them, and the share on the lists read 76% where nothing was wrong. They are neither on the lists nor missed: their dollars and their
own list stand beside both on the Results tab, on Today, in the Data tab, in the weekly email and in Ask, and a line that newer files
prove unanswered is a new miss then.

Invented data only. The rule tests run on the server's file store, the compact store of the serverless host and that store's image
opened again; the routes and the pages on both hosts.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import sqlite3
import subprocess

import pytest

from remitwatch import ask_status, results
from remitwatch import selfcheck as sc
from tests.test_audit_money_rules import Kind, audit, credit, kind, sent  # noqa: F401
from tests.test_audit_unanswered_more import BCT, TCO, open_line, where
from tests.test_selfcheck import add_item, ema_line, remit
from tests.test_the_check_waits_as_the_lists_do import reaches, takes

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TODAY, LATER = "2026-06-10", "2026-06-17"
SIZED, UNSIZED = "ZZ00T0921|2026-04-17|99213", "ZZ00T0922|2026-04-17|99214"
MISSED, LISTED = "ZZ00T0923|2026-04-17|99213", "ZZ00T0924|2026-04-17|99213"
SAID = "$90 on 1 line and 1 line with no usual payment on file ($150 charged)"
UNTIL = "cannot be judged until newer files come"


def world(c, *, missed: bool = True, unsized: bool = True) -> None:
    """Visits of April 17, sent April 20, their answers due May 20. Two at Testcare Health, whose remittances stop on May 1: a 99213
    (its usual payment is $90) and a 99214 it never paid before. Two at Blue Cross, whose remittances reach June 8: one no item holds,
    one an item lists."""
    takes(c, bluecross=20, testcare=20)
    remit(c, "2026-05-01", "ZZ00T8820C001", [("99212", 80, 50, [("CO", "45", 30)], "2026-04-20")])
    open_line(c, 921, "2026-04-17", "2026-04-18", TCO)
    sent(c, "ZZ00T0921C001", "2026-04-20", payer="TESTCARE HEALTH")
    if unsized:
        ema_line(c, 922, svc="2026-04-17", cpt="99214", bill="ZZ00T0922", first_charge_posted="2026-04-18", **TCO)
        sent(c, "ZZ00T0922C001", "2026-04-20", payer="TESTCARE HEALTH")
    if missed:
        for n in (923, 924):
            open_line(c, n, "2026-04-17", "2026-04-18", BCT)
            sent(c, f"ZZ00T0{n}C001", "2026-04-20", payer="BLUE CROSS TEST")
        add_item(c, "F-924", patient_control_number="ZZ00T0924C001", service_date="2026-04-17", payer_group="Anthem / BCBS",
                 signal="NO_ANSWER_PAST_DUE", category="denial", shortfall_cents=9000)
    reaches(c, "Anthem / BCBS", "2026-06-08", 6, 8800)
    c.commit()


@pytest.fixture
def done(kind):  # noqa: F811
    world(kind.conn)
    kind.reopen()
    return kind.conn, audit(kind.conn, TODAY)


# ============================================================================== the figure
def test_the_money_nothing_can_judge_yet_is_in_neither_side_of_the_share(done):
    c, a = done
    assert [where(c, k)[0] for k in (SIZED, UNSIZED, MISSED, LISTED)] == ["unseen", "unseen", "gap", "listed"]
    r = a["rows"]["never_answered"]
    assert (r["unseen_n"], r["unseen_cents"], r["unseen_unsized_n"], r["unseen_unsized_charge_cents"]) == (2, 9000, 1, 15000)
    assert (r["listed_n"], r["listed_cents"], r["gap_n"], r["gap_cents"], r["held_n"]) == (1, 9000, 1, 9000, 0)
    assert (r["share_cents"], r["share_n"]) == (0.5, 0.5)
    assert (r["unsized_n"], r["unsized_charge_cents"]) == (0, 0)            # no line of the figure itself is without a usual payment
    t = a["totals"]
    assert (t["on_table_n"], t["on_table_cents"], t["unsized_n"], t["share_cents"]) == (2, 18000, 0, 0.5)
    assert (t["unseen_n"], t["unseen_cents"], t["unseen_unsized_n"], t["unseen_unsized_charge_cents"]) == (2, 9000, 1, 15000)
    cov = a["coverage"]
    assert (cov["lines"], cov["listed"], cov["missed"], cov["held_by_reason"], cov["unseen"], cov["unseen_cents"]) == (4, 1, 1, 0, 2, 9000)
    assert cov["share"] == 0.5 and cov["unseen_by"] == {"feed_behind": 2} and cov["missed_by"] == {"no_item": 1}
    assert a["covered_by_category"]["unanswered_in_filing_limit"] == {"lines": 4, "listed": 1, "reason": 0, "unseen": 2, "gap": 1}
    assert (a["gaps_n"], a["gaps_cents"], a["unseen_n"], a["unseen_cents"]) == (1, 9000, 2, 9000)


def test_every_line_is_in_one_state_and_no_dollar_is_lost(done):
    c, a = done
    got = c.execute("SELECT list, COUNT(*), SUM(cents) FROM selfcheck_audit_items GROUP BY list ORDER BY list").fetchall()
    assert [tuple(x) for x in got] == [("gap", 1, 9000), ("listed", 1, 9000), ("unseen", 2, 9000)]


def test_newer_files_make_it_a_new_miss_that_raises_its_alert(done):
    """Testcare's remittances reach June 15 and show no answer: both lines are misses now, counted as new, and the alert says so."""
    c, _a = done
    reaches(c, "Testcare Health", "2026-06-15", 6, 8830)
    b = audit(c, LATER)
    r = b["rows"]["never_answered"]
    assert (r["unseen_n"], r["gap_n"], r["gap_cents"]) == (0, 3, 18000) and b["new_gaps_n"] == 2
    assert {where(c, k)[0] for k in (SIZED, UNSIZED)} == {"gap"}
    alert = next(x for x in sc.alert_candidates(c, today=LATER) if x["kind"] == "AUDIT_GAPS")
    assert alert["n"] == 2
    # (the list of what cannot be judged is the newest audit's own: last week's is gone with it)
    assert c.execute("SELECT COUNT(*) FROM selfcheck_audit_items WHERE list = 'unseen'").fetchone()[0] == 0


def test_a_line_that_cannot_be_judged_yet_raises_no_alert(kind):  # noqa: F811
    world(kind.conn, missed=False)
    kind.reopen()
    a = audit(kind.conn, TODAY)
    assert a["gaps_n"] == 0 and a["unseen_n"] == 2 and not a["new_gaps_n"]
    assert not [x for x in sc.alert_candidates(kind.conn, today=TODAY) if x["kind"] == "AUDIT_GAPS"]


# ============================================================================== its list
def test_its_lines_open_as_a_list_of_their_own(done):
    c, _a = done
    assert sorted((x["key"], x["cents"], x["sized"], x["finding_id"]) for x in sc.audit_lists(c, "unseen", row="never_answered")) == [
        (SIZED, 9000, 1, None), (UNSIZED, 0, 0, None)]
    assert results.list_entries(c, "audit:unseen:never_answered", TODAY) == [[SIZED, 9000, 1, 15000], [UNSIZED, 0, 0, 15000]]
    got = results.list_rows(c, "audit:unseen:never_answered", today=TODAY)
    first, second = got["items"]
    assert got["total"] == 2 and first["holding"] == second["holding"] == "Its answer was due after the newest files end"
    assert (first["label"], first["procedure_code"], first["service_date"], first["payer_group"], first["cents"]) == (
        "Never answered", "99213", "2026-04", "Testcare Health", 9000)
    assert second["cents"] is None and second["events"][0]["rule"] == "No usual payment on file to size it ($150 charged)"
    assert "ZZ00T0921" not in json.dumps(got)                                    # the bill only where the names show
    shown = results.list_rows(c, "audit:unseen:never_answered", today=TODAY, show_phi=True)["items"]
    assert [x["claim_id"] for x in shown] == ["ZZ00T0921", "ZZ00T0922"]
    text = results.list_csv(c, "audit:unseen:never_answered", today=TODAY)
    assert "Its answer was due after the newest files end" in text and "90.00" in text and "ZZ00T0921" not in text
    assert results.list_entries(c, "audit:unseen:denials", TODAY) == []
    with pytest.raises(KeyError):
        results.list_entries(c, "audit:unseen:invented", TODAY)
    with pytest.raises(KeyError):
        results.list_entries(c, "audit:unjudged:never_answered", TODAY)


def test_a_line_whose_own_item_cannot_be_checked_opens_that_item(kind):  # noqa: F811
    c = kind.conn
    world(c, missed=False, unsized=False)
    add_item(c, "F-921", patient_control_number="ZZ00T0921C001", service_date="2026-04-17", payer_group="Testcare Health",
             signal="NO_ANSWER_PAST_DUE", category="denial", shortfall_cents=9000, work_state="cant_check")
    kind.reopen()
    a = audit(kind.conn, TODAY)
    assert a["unseen_n"] == 1 and a["gaps_n"] == 0
    row = results.list_rows(kind.conn, "audit:unseen:never_answered", today=TODAY)["items"][0]
    assert a["coverage"]["unseen_by"] == {"cant_check": 1}
    assert (row["finding_id"], row["holding"], row["listed"]) == ("F-921", "Its item cannot be checked", True)


def test_a_credit_whose_item_cannot_be_checked_is_no_part_of_the_money_to_recover(kind):  # noqa: F811
    """A credit is the payer's money: it has its own row, and the figure of the money to recover holds only money to recover."""
    c = kind.conn
    world(c, missed=False, unsized=False)
    credit(c, 501, [-4500], as_of="2026-06-08", svc="2026-04-02")
    add_item(c, "C-501", patient_control_number="ZZ00T0501C001", service_date="2026-04-02", payer_group="Testcare Health",
             signal="CREDIT_BALANCE", category="refund", shortfall_cents=4500, work_state="cant_check", ema_link=501)
    kind.reopen()
    a = audit(kind.conn, TODAY)
    assert (a["rows"]["credits"]["unseen_n"], a["rows"]["never_answered"]["unseen_n"]) == (1, 1), a["rows"]["credits"]
    assert (a["coverage"]["unseen"], a["coverage"]["unseen_cents"], a["unseen_n"]) == (1, 9000, 1), a["coverage"]


# ============================================================================== its words
def test_every_place_says_its_dollars(done):
    c, _a = done
    t = sc.money_table(c, TODAY)
    w = t["words"]
    assert w["head"].startswith("Money on the table: $180 on 2 lines still needs work")
    assert (f"{SAID} {UNTIL}: the answers were due after the newest files end, or nothing on file can show them. Not counted above."
            in w["lines"]), w["lines"]
    assert w["today"] == ("Money on the table: $180 by the self-audit of Jun 10: the lists hold 50% of it; $90 has no item yet. "
                          f"$90 and 1 line with no usual payment on file ($150 charged) {UNTIL}.")
    kind_line = next(x for x in w["email"] if x.startswith("- Never answered:"))
    assert kind_line.endswith(f"; $90 and 1 line with no usual payment on file ($150 charged) {UNTIL}"), kind_line
    assert not any("no usual payment on file to size" in x for x in w["lines"])      # (those lines are not of the figure)
    row = next(r for r in t["latest"]["rows"] if r["key"] == "never_answered")
    assert (row["unseen_n"], row["unseen_cents"], row["pct"], row["pct_n"]) == (2, 9000, 50, 50)


def test_one_line_alone_is_said_as_one_and_never_as_nothing_found(kind):  # noqa: F811
    world(kind.conn, missed=False, unsized=False)
    kind.reopen()
    audit(kind.conn, TODAY)
    w = sc.money_table(kind.conn, TODAY)["words"]
    assert (f"$90 on 1 line {UNTIL}: the answer was due after the newest files end, or nothing on file can show it. Not counted above."
            in w["lines"]), w["lines"]
    assert w["today"] == f"Money on the table: none found by the self-audit of Jun 10. $90 {UNTIL}."
    assert any(x == f"- Never answered: none on the lists, none without an item; $90 {UNTIL}" for x in w["email"]), w["email"]


def test_the_data_tab_and_data_health_never_say_that_all_of_it_has_an_item(kind):  # noqa: F811
    world(kind.conn, missed=False)
    kind.reopen()
    audit(kind.conn, TODAY)
    line = next(x for x in sc.panel(kind.conn, TODAY)["lines"] if x.startswith("Self-audit of"))
    assert "every line with money to recover that can be judged now has an item" in line and f" {SAID} {UNTIL}." in line, line
    assert not [x for x in sc.data_health(kind.conn, TODAY) if x["key"] == "selfcheck_audit"]


def test_data_health_names_it_beside_the_lines_with_no_item(done):
    c, _a = done
    said = next(x for x in sc.data_health(c, TODAY) if x["key"] == "selfcheck_audit")
    assert said["title"] == "1 line with money to recover has no item ($90)" and said["detail"].endswith(f" {SAID} {UNTIL}.")


def test_with_nothing_unjudged_nothing_is_said_of_it(kind):  # noqa: F811
    c = kind.conn
    world(c)
    reaches(c, "Testcare Health", "2026-06-08", 6, 8830)
    kind.reopen()
    a = audit(kind.conn, TODAY)
    said = [sc.money_table(kind.conn, TODAY)["words"], sc.panel(kind.conn, TODAY)["lines"], sc.data_health(kind.conn, TODAY)]
    assert a["unseen_n"] == 0 and UNTIL not in json.dumps(said) and "judged" not in json.dumps(said)


# ============================================================================== an audit made before the figure was told apart
def _before(c) -> None:
    """The newest audit as the build before wrote it: the two lines among the gaps, and no figure of their own."""
    old = json.loads(c.execute("SELECT summary FROM selfcheck_audits ORDER BY audit_id DESC LIMIT 1").fetchone()[0])
    meta = sc.meta_get(c, sc.K_AUDIT)
    for a in (old, meta["latest"]):
        for part in [a["totals"], a["coverage"], *a["rows"].values(), *a["covered_by_category"].values(), a]:
            for k in [k for k in part if k.startswith("unseen")]:
                del part[k]
        a["audit_version"] = "12"
    c.execute("UPDATE selfcheck_audits SET summary = ?", (json.dumps(old),))
    c.execute("UPDATE selfcheck_audit_items SET list = 'gap' WHERE list = 'unseen'")
    for k in [k for k in meta["coverage"] if k.startswith("unseen")]:
        del meta["coverage"][k]
    sc.meta_set(c, sc.K_AUDIT, meta)
    c.commit()


def test_an_audit_from_before_the_figure_still_draws(done):
    c, _a = done
    _before(c)
    t = sc.money_table(c, TODAY)
    assert t["measured"] and UNTIL not in json.dumps(t["words"])
    assert all(r.get("unseen_n") == 0 for r in t["latest"]["rows"]) and t["latest"]["totals"]["unseen_n"] == 0
    assert sc.audit_lists(c, "unseen") == [] and results.list_rows(c, "audit:unseen:never_answered", today=TODAY)["total"] == 0
    # the next audit tells them apart, and none of what it still calls missed is new
    b = audit(c, LATER)
    assert b["unseen_n"] == 2 and b["gaps_n"] == 1 and b["new_gaps_n"] == 0


def test_ask_says_the_figure_and_none_for_an_audit_from_before_it(done):
    c, _a = done
    now = ask_status._audit({"audit": sc.meta_get(c, sc.K_AUDIT)})
    _before(c)
    then = ask_status._audit({"audit": sc.meta_get(c, sc.K_AUDIT)})
    assert (now["coverage"]["cannot_be_judged_yet"], now["coverage"]["cannot_be_judged_yet_dollars"]) == (2, 90.0)
    assert then["coverage"]["cannot_be_judged_yet"] is None and then["coverage"]["cannot_be_judged_yet_dollars"] is None


# ============================================================================== both hosts
def _pin_day(monkeypatch) -> None:
    from remitwatch import runtime
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime.fromisoformat(TODAY + "T17:00:00+00:00"))


@pytest.fixture
def server(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from remitwatch import actions, api
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    k = Kind("file", tmp_path)
    actions.ensure_fax_tables(k.conn)
    world(k.conn)
    audit(k.conn, TODAY)
    path = k.conn.execute("PRAGMA database_list").fetchone()[2]
    k.store.close()
    _pin_day(monkeypatch)
    monkeypatch.setattr(api, "DB_PATH", path)
    monkeypatch.setattr(api, "SHOW_PHI", False)
    return TestClient(api.app)


@pytest.fixture
def vercel(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from remitwatch import actions, api, cloud
    from remitwatch.state import LocalState
    k = Kind("compact", tmp_path)
    actions.ensure_fax_tables(k.conn)
    world(k.conn)
    audit(k.conn, TODAY)
    root = tmp_path / "state"
    cloud.save_serving(LocalState(str(root)), k.conn)
    k.store.close()
    _pin_day(monkeypatch)
    monkeypatch.setenv("REMITWATCH_MODE", "serverless")
    monkeypatch.setenv("REMITWATCH_STATE_DIR", str(root))
    monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    monkeypatch.setattr(api, "SHOW_PHI", False)
    return TestClient(api.app)


@pytest.mark.parametrize("host", ["server", "vercel"])
def test_the_routes_show_it_on_both_hosts(host, request):
    tc = request.getfixturevalue(host)
    t = tc.get("/api/results").json()["table"]
    row = next(r for r in t["latest"]["rows"] if r["key"] == "never_answered")
    assert (row["unseen_n"], row["unseen_cents"]) == (2, 9000)
    assert tc.get("/api/brief").json()["money_table"]["text"].endswith(f"$90 and 1 line with no usual payment on file ($150 charged) {UNTIL}.")
    lst = tc.get("/api/results/list", params={"key": "audit:unseen:never_answered"}).json()
    assert lst["total"] == 2 and "ZZ00T0921" not in json.dumps(lst)
    text = tc.get("/api/results/list.csv", params={"key": "audit:unseen:never_answered"}).text
    assert "Its answer was due after the newest files end" in text and "ZZ00T0921" not in text
    ops = tc.get("/api/ops/selfcheck/audit/unseen", params={"row": "never_answered"}).json()
    assert [x["cents"] for x in ops["items"]] == [9000, 0]
    assert len(tc.get("/api/ops/selfcheck/audit/unseen").json()["items"]) == 2
    assert tc.get("/api/ops/selfcheck/audit/unjudged").status_code == 422
    assert tc.get("/api/results/list", params={"key": "audit:unseen:junk"}).status_code == 404


def test_the_dashboards_copy_carries_its_list(kind, tmp_path):  # noqa: F811
    from remitwatch import cloud
    c = kind.conn
    world(c)
    kind.reopen()
    c = kind.conn
    audit(c, TODAY)
    path = str(tmp_path / "serving.sqlite")
    cloud.build_serving(c, path)
    copy = sqlite3.connect(path)
    try:
        assert sc.audit_lists(copy, "unseen") == sc.audit_lists(c, "unseen") != []
        assert results.list_rows(copy, "audit:unseen:never_answered", today=TODAY) == results.list_rows(c, "audit:unseen:never_answered", today=TODAY)
        assert sc.money_table(copy, TODAY) == sc.money_table(c, TODAY)
    finally:
        copy.close()


def test_the_weekly_email_says_it(done, kind):  # noqa: F811
    from remitwatch import report
    text = "\n".join(report.table_section(kind.store, TODAY))
    assert f"{SAID} {UNTIL}" in text


# ============================================================================== the pages
PAGE_JS = r"""
const fs = require('fs'), vm = require('vm'), path = require('path');
const dir = process.argv[2], data = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const read = f => fs.readFileSync(path.join(dir, f), 'utf8');
const html = read('index.html');
const grab = re => { const m = html.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /function qs\([^\n]*\n/].map(grab).join('\n');
const asked = [];
const ctx = { console, state: {}, $: () => null, document: { querySelector: () => null, getElementById: () => null },
              api: async u => { asked.push(u); return { items: data.items }; } };
vm.createContext(ctx);
for (const src of [helpers, read('today.js'), read('results.js'), read('ops.js')]) vm.runInContext(src, ctx);
(async () => {
  const out = {};
  ctx.state.rsData = { table: data.now, labels: { states: {}, closures: {}, work: {}, signals: {} } };
  out.now = ctx.rsTableHtml(data.now);
  out.before = ctx.rsTableHtml(data.before);
  out.alone = ctx.rsTableHtml(data.alone);
  out.ops_alone = ctx.opSelfcheckHtml({ checks: [], audit: data.audit_alone, lines: [] });
  const other = data.now.latest.rows.find(r => r.key === 'other');
  out.other = [other, Object.assign({}, other, { unseen_n: 2, unseen_cents: 9000 })].map(r => ctx.rsTableRowHtml(r));
  out.title = ctx.rsTitle('audit:unseen:never_answered');
  out.basis = ctx.rsBasisOf('audit:unseen:never_answered');
  out.ops = ctx.opSelfcheckHtml({ checks: [], audit: data.audit, lines: [] });
  out.ops_before = ctx.opSelfcheckHtml({ checks: [], audit: data.audit_before, lines: [] });
  // press the Data tab's figure: its list opens under its own heading, each line in its own words
  const box = { innerHTML: '', querySelectorAll: () => [] }, pressed = {};
  const button = which => ({ getAttribute: () => which, addEventListener: (e, f) => { pressed[which] = f; } });
  const el = { querySelector: s => s.includes('data-op-list') ? box : null,
               querySelectorAll: s => s === '[data-op-audit]' ? [button('unseen'), button('wasted'), button('gap')] : [] };
  ctx.opBind(el, {});
  out.lists = {};
  for (const which of ['unseen', 'wasted', 'gap']) { await pressed[which](); out.lists[which] = box.innerHTML; }
  out.asked = asked;
  console.log(JSON.stringify(out));
})();
"""


@pytest.fixture
def page(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    k = Kind("compact", tmp_path)
    try:
        world(k.conn)
        audit(k.conn, TODAY)
        data = {"now": sc.money_table(k.conn, TODAY), "audit": sc.panel(k.conn, TODAY)["audit"], "items": sc.audit_lists(k.conn, "unseen")}
        _before(k.conn)
        data["before"], data["audit_before"] = sc.money_table(k.conn, TODAY), sc.panel(k.conn, TODAY)["audit"]
    finally:
        k.store.close()
    (tmp_path / "alone").mkdir()
    k = Kind("compact", tmp_path / "alone")          # a week in which only lines nothing can judge yet are left
    try:
        world(k.conn, missed=False)
        audit(k.conn, TODAY)
        data["alone"], data["audit_alone"] = sc.money_table(k.conn, TODAY), sc.panel(k.conn, TODAY)["audit"]
    finally:
        k.store.close()
    (tmp_path / "data.json").write_text(json.dumps(data), encoding="utf-8")
    (tmp_path / "page.js").write_text(PAGE_JS, encoding="utf-8")
    res = subprocess.run([node, str(tmp_path / "page.js"), os.path.join(REPO, "remitwatch", "static"), str(tmp_path / "data.json")],
                         capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr[-3000:]
    return json.loads(res.stdout)


def test_the_results_panel_shows_it_in_the_cannot_check_column(page):
    row = page["now"].split('data-row="never_answered"', 1)[1].split("</tr>", 1)[0]
    last = row.rsplit('<td class="num">', 1)[1]
    assert 'data-key="audit:unseen:never_answered"' in last and "$90" in last and "until newer files come" in last and "–" not in last
    assert 'data-key="audit:gap:never_answered"' in row and "50%" in row
    whole = page["now"].split('rs-table-all', 1)[1].split("</tr>", 1)[0].rsplit('<td class="num">', 1)[1]
    assert "$90" in whole and "until newer files come" in whole
    assert "until newer files come" not in page["before"] and "audit:unseen" not in page["before"]
    assert page["title"] == "Never answered: cannot be judged until newer files come, by the self-audit of Jun 10, 2026"
    assert page["basis"].startswith("The weekly self-audit's lines nothing on file can judge yet") and "\u2014" not in page["now"]
    # (a kind whose every line waits for newer files still has its row, with that figure)
    row = page["alone"].split('data-row="never_answered"', 1)[1].split("</tr>", 1)[0]
    assert "$90" in row.rsplit('<td class="num">', 1)[1] and "audit:gap:never_answered" not in row and "audit:listed:never_answered" not in row, row
    # (so has a kind no row names: the row "Other" says nothing only while it holds nothing)
    nothing, held = page["other"]
    assert "nothing this week" in nothing and "nothing this week" not in held and "$90" in held.rsplit('<td class="num">', 1)[1], held


def test_the_data_tab_names_it_and_opens_its_list_under_its_own_heading(page):
    assert 'data-op-audit="unseen"' in page["ops"]
    assert "Cannot be judged until newer files come: $90 on 1 line and 1 line with no usual payment on file ($150 charged)" in page["ops"]
    assert "Cannot be judged" not in page["ops_before"] and "can be judged now" not in page["ops"]
    assert "Every line with money to recover that can be judged now has an item." in page["ops_alone"], page["ops_alone"]
    assert page["asked"] == ["/api/ops/selfcheck/audit/unseen", "/api/ops/selfcheck/audit/wasted", "/api/ops/selfcheck/audit/gap"]
    lists = page["lists"]
    assert "Lines nothing on file can judge until newer files come" in lists["unseen"] and "look settled" not in lists["unseen"]
    assert "an answer due after the newest files end $90" in lists["unseen"] and "a line with no item" not in lists["unseen"]
    assert "Items on Work now that look settled already" in lists["wasted"] and "Lines with no item working them" in lists["gap"]
