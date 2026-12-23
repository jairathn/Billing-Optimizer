"""One last day for the Work row and every count above it, after the skin substitute policy merged onto main's last day
(merge review, findings m-1 to m-4): the row's Due cell reads closes_on (states.last_day) and never says a window closed
while the counts keep the item open; the policy's own rows agree with its "still inside a window"; the deadline alert and
the weekly report date a last-chance item by the same last day; a held item a person let go since the run leaves the
policy's group and Today's line together. Invented data only (the tests/test_skin_subs.py site world)."""
from __future__ import annotations

import datetime as dt
import gzip
import json
import os
import shutil
import sqlite3
import subprocess

import pytest

from tests.conftest import _own_scratch_folder  # noqa: F401  (each test its own scratch folder, as the suite does)
from tests.test_skin_subs import MONEY_CATS, SKIN, TODAY, _items, site_world  # noqa: F401  (the site world fixture)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
STATIC = os.path.join(ROOT, "remitwatch", "static")


def _day(n: int) -> str:
    return (dt.date.fromisoformat(TODAY) + dt.timedelta(days=n)).isoformat()


def _short(d: str) -> str:
    x = dt.date.fromisoformat(d)
    return f"{x.strftime('%b')} {x.day}"


def _world(site_world, tmp_path_factory, name: str, sql: list[tuple]) -> str:
    """A copy of the skin site world with some rows edited (as the merged tests edit theirs)."""
    d = tmp_path_factory.mktemp(name)
    path = str(d / "store.sqlite")
    shutil.copy(site_world, path)
    shutil.copy(os.path.join(os.path.dirname(site_world), "ema_ledger.sqlite"), str(d / "ema_ledger.sqlite"))
    c = sqlite3.connect(path)
    try:
        for q, args in sql:
            c.execute(q, args)
        c.commit()
    finally:
        c.close()
    return path


def _site(world, tmp_path, monkeypatch, mode):
    from tests.test_ema_pages import _site as make
    return make(world, tmp_path, monkeypatch, mode)


def _due(rows: list[dict], tmp_path, today: str = TODAY) -> list[dict]:
    """The Due cell the Work page draws for each row (desk.js dueOf), on the site's day."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    f = tmp_path / "rows.json"
    f.write_text(json.dumps(rows))
    r = subprocess.run([node, os.path.join(HERE, "due_of_check.js"), STATIC, today, str(f)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout)


# ------------------------------------------------------------------------------------------------------------- m-1
# An item open under two later windows: the nearest (late_until, the row's "Dispute by", "Correct by") and the last one
# (closes_on, a Medicare reopening a year out), as states.state_of stores them for a Medicare denial whose payer's own
# limit is not on the row (states.windows: the item's deadline, the payer's dispute window 5 days later, the reopening).
# The run that stored them was on TODAY - 3; the nearest window passed yesterday; no run since (Vercel runs on a press).
@pytest.fixture(scope="module")
def stale_world(site_world, tmp_path_factory):
    return _world(site_world, tmp_path_factory, "m1stale", [
        ("UPDATE findings SET late_until=?, late_kind='appeal', closes_on=? WHERE state_rule='open_late'", (_day(-1), _day(20))),
        # and an ordinary row the run left open while its own date was ahead (no late window then): its own date passed two
        # days ago, its last window (closes_on) is open 25 days more; no run since
        ("UPDATE findings SET appeal_deadline=?, legal_deadline=NULL, late_until=NULL, late_kind=NULL, closes_on=? "
         "WHERE procedure_code='15275' AND state_rule<>?", (_day(-2), _day(25), SKIN))])


@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_m1_a_row_every_count_keeps_open_never_says_its_window_closed(stale_world, tmp_path, monkeypatch, mode):
    site = _site(stale_world, tmp_path, monkeypatch, mode)
    rows = [r for r in _items(site, state="todo")["items"] if r["state_rule"] == "open_late" or r["procedure_code"] == "15275"]
    assert len(rows) == 2, [(r["procedure_code"], r["state_rule"]) for r in rows]
    month = {r["finding_id"] for r in _items(site, deadline="month", status="open,in_progress")["items"]}
    missed = {r["finding_id"] for r in _items(site, deadline="missed", status="open")["items"]}
    # the counts: still in Work now, in "Closes in 30 days", never among the windows that closed (states.last_day, closes_on)
    assert all(r["finding_id"] in month and r["finding_id"] not in missed for r in rows)
    cells = _due(rows, tmp_path)
    # the rows: "Dispute by <yesterday>, late, closed" in red, and "Window closed <2 days ago>" (marked closed: left out of
    # Appeal by fax and of bulk Sent and Started), over items every count above them keeps open
    said = [(r["state_rule"], c["l1"], c["l2"]) for r, c in zip(rows, cells) if "closed" in (c["l1"] + " " + c["l2"]).lower()]
    assert not said, said


def test_an_expired_item_whose_own_date_is_still_ahead_names_no_day_to_act_by(tmp_path):
    """A claim that reached the payer too late is refused rightly, and no appeal wins it (stakes, filed_late): it is Expired while the days to send an
    appeal still run. Its row said "Decide by Jan 12, 20 days left, last chance" beside "Expired", and its panel "Window closed" with a
    day still to come. The row, the panel, the box drawn where the item's explanation fails, Ask and the export say why it closed, and no
    day; nor is Ask given a count of days to it. Nor does the panel's note say the payer can still be asked for what EMA wrote off, or its
    table of facts give the day."""
    from remitwatch import api, api_chat, runtime
    _day, today = runtime.practice_today, runtime.practice_today()      # (Ask counts from the practice's own day)
    base = {"finding_id": "0" * 24, "status": "open", "signal": "DENIED_TIMELY_FILING", "carc": "29", "actionable": "appealable", "work_state": "expired",
            "state_rule": "filed_late", "state_basis": "Lost to timely filing: no appeal can win it", "appeal_deadline": _day(3), "legal_deadline": None,
            "closes_on": _day(3), "service_date": _day(-300), "deadline_basis": "an invented rule", "written_off_cents": 7000}
    told = [base, dict(base, appeal_deadline=_day(-200), legal_deadline=_day(20), closes_on=_day(20)), dict(base, state_rule="expired"),
            dict(base, appeal_deadline=_day(-40), closes_on=_day(-10)), dict(base, work_state="work_now", state_rule="open")]
    why = ("filed too late", "filed too late", "its last day has passed")
    cells = _due(told, tmp_path, today)
    for r, c, w in zip(told, cells, why):
        assert (c["l1"], c["l2"], c["cls"], c["closed"]) == ("Window closed", w, "muted", True) and c["title"] == r["state_basis"], c
        assert c["panel"] == ["Window closed", None, w[0].upper() + w[1:]], c
        assert f"Window closed: {w} " in c["box"] and "Nothing to send" in c["box"] and "File by" not in c["box"] and " in 3 days" not in c["box"], c["box"]
        assert [api_chat.day_fields(r)[k] for k in ("days_left", "last_day_days", "due_days", "late_window_days")] == [None] * 4, api_chat.day_fields(r)
        assert api_chat.due_words(r) == f"Window closed: {w}", api_chat.due_words(r)
        assert api.file_by_day(r, today) is None and api_chat.act_and_last(r, today) == ["", ""], r
        assert "Its filing window has closed." in c["notes"] and "can still be asked" not in c["notes"], c["notes"]
    assert [c["facts"].split("Filing window ")[-1] for c in cells[:2]] == ["closed. an invented rule", f"by {_said(_day(-200))} . an invented rule"], cells[:2]
    # one whose days all passed names the last of them, in its row, its panel, Ask and the file, and one still to work keeps its day, as before
    assert cells[3]["l1"].startswith("Window closed ") and not cells[3]["l2"] and api_chat.act_and_last(told[3], today) == [_day(-10)] * 2, cells[3]
    assert cells[3]["panel"] == ["Window closed", _day(-10), ""] and api_chat.day_fields(told[3])["due_days"] == -10, cells[3]["panel"]
    assert "File by" in cells[4]["box"] and "(in 3 days)" in cells[4]["box"] and api_chat.day_fields(told[4])["days_left"] == 3, cells[4]["box"]
    assert " by " in cells[4]["l1"] and cells[4]["l2"] == "in 3 days" and api_chat.act_and_last(told[4], today)[0] == _day(3), cells[4]
    assert "The payer can still be asked for it" in cells[4]["notes"] and f"Filing window by {_said(_day(3))} ." in cells[4]["facts"], (cells[4]["notes"], cells[4]["facts"])


# the nearest later window in 3 days, the last one in 60: the row says "in 3 days" in red, the counts and the sort say 60
@pytest.fixture(scope="module")
def two_window_world(site_world, tmp_path_factory):
    return _world(site_world, tmp_path_factory, "m1two", [
        ("UPDATE findings SET late_until=?, late_kind='corrected', closes_on=? WHERE state_rule='open_late'", (_day(3), _day(60))),
        # an ordinary item to work, due in 10 days by its own date
        ("UPDATE findings SET appeal_deadline=?, legal_deadline=NULL, closes_on=? WHERE procedure_code='15275' AND state_rule<>?",
         (_day(10), _day(10), SKIN)),
    ])


def _said(day: str) -> str:
    """A day as the pages write it in full ("Jun 12, 2027")."""
    d = dt.date.fromisoformat(day)
    return f"{d:%b} {d.day}, {d.year}"


def _shown(cell: dict) -> str | None:
    """The day a Due cell names ("Correct by May 6", "Appeal by Jun 12, 2027"), as a date."""
    import re
    m = re.search(r"([A-Z][a-z]{2}) (\d{1,2})(?:, (\d{4}))?$", cell["l1"])
    if not m:
        return None
    return dt.datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3) or TODAY[:4]}", "%b %d %Y").date().isoformat()


@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_m1_due_soonest_and_closes_in_7_days_go_by_the_day_the_due_cell_shows(two_window_world, tmp_path, monkeypatch, mode):
    """One last day for the row and every count above it (the skin branch's reviews s-8 and b-3): the day a row's Due
    cell names is the day "Due soonest" orders it by and the day "Closes in 7 days" counts it by."""
    site = _site(two_window_world, tmp_path, monkeypatch, mode)
    rows = [r for r in _items(site, state="todo", sort="deadline")["items"] if r.get("appeal_deadline")]
    cells = _due(rows, tmp_path)
    days = [_shown(c) for c in cells]
    week = {r["finding_id"] for r in _items(site, deadline="week", status="open,in_progress")["items"]}
    problems = []
    for r, c, d in zip(rows, cells, days):
        if d and d >= TODAY and (d < _day(7)) != (r["finding_id"] in week):
            problems.append(f"Due cell '{c['l1']}, {c['l2']}' but {'left out of' if d < _day(7) else 'counted in'} 'Closes in 7 days'")
    open_days = [d for d in days if d and d >= TODAY]
    if open_days != sorted(open_days):
        problems.append(f"'Due soonest' order by the days the rows show: {open_days}")
    assert not problems, problems


# ------------------------------------------------------------------------------------------------------------- m-2
# A skin substitute item the policy holds whose own date passed after the run (late_until empty: the run saw its own window
# open), with a later window open until TODAY + 40 (closes_on). Today and Results count it "still inside a window"
# (results.skin_policy_figure, closes_on); its row in the policy's own list says "Window closed".
@pytest.fixture(scope="module")
def skin_late_world(site_world, tmp_path_factory):
    return _world(site_world, tmp_path_factory, "m2skin", [
        ("UPDATE findings SET appeal_deadline=?, legal_deadline=NULL, late_until=NULL, late_kind=NULL, closes_on=? "
         "WHERE procedure_code='Q4186' AND state_rule=?", (_day(-5), _day(40), SKIN))])


@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_m2_a_held_rows_due_cell_agrees_with_still_inside_a_window(skin_late_world, tmp_path, monkeypatch, mode):
    site = _site(skin_late_world, tmp_path, monkeypatch, mode)
    fig = site.c.get("/api/brief").json()["skin_policy"]
    held = _items(site, state="skin_policy")["items"]
    q = next(r for r in held if r["procedure_code"] == "Q4186")
    # the figure: every held item still inside a window, this one by its later window (closes_on)
    assert fig["recoverable_n"] == fig["n"] == len(held), fig
    [cell] = _due([q], tmp_path)
    assert cell["l1"].startswith("Window open until"), (cell, "the figure counts it still inside a window")


# --------------------------------------------------------------------------------------- checks that hold (no finding)
# A dashboard copy made by build 12 (main before the merge): findings without owner_policy, late_until and late_kind; and an
# older one without closes_on and state_rule either. Every page the merge touched must answer from it until the next run
# makes the copy again (Vercel runs on a press).
def _strip_copy(site, cols: tuple[str, ...]) -> None:
    from remitwatch import cloud
    p = os.path.join(str(site.tmp), "state", cloud.SERVING)
    raw = gzip.decompress(open(p, "rb").read())
    db = os.path.join(str(site.tmp), "copy-edit.sqlite")
    with open(db, "wb") as fh:
        fh.write(raw)
    c = sqlite3.connect(db)
    try:
        for col in cols:
            c.execute(f"ALTER TABLE findings DROP COLUMN {col}")
        c.commit()
        c.execute("VACUUM")
    finally:
        c.close()
    with open(p, "wb") as fh:
        fh.write(gzip.compress(open(db, "rb").read()))
    os.remove(db)
    cloud.SERVING_COPY.checked = 0.0          # read the copy again


@pytest.mark.parametrize("cols", [("owner_policy", "late_until", "late_kind"),
                                  ("owner_policy", "late_until", "late_kind", "closes_on", "state_rule")],
                         ids=["build12", "older"])
def test_ok_every_page_answers_from_a_dashboard_copy_older_than_the_merge(site_world, tmp_path, monkeypatch, cols):
    site = _site(site_world, tmp_path, monkeypatch, "serverless")
    _strip_copy(site, cols)
    from remitwatch import cloud
    path = cloud.SERVING_COPY.ensure(force=True)
    c = sqlite3.connect(path)
    have = {r[1] for r in c.execute("PRAGMA table_info(findings)")}
    c.close()
    assert not (set(cols) & have), have                   # the copy the pages read is the older one
    bad = []
    gets = [("/api/brief", {}), ("/api/desk", {"category": MONEY_CATS, "tileset": "state"}), ("/api/desk", {"category": MONEY_CATS}),
            ("/api/results/scoreboard", {}), ("/api/ema/policy", {})]
    for key in ("at_risk", "given_up", "given_up:recoverable", "given_up:past", "state:work_now", "state:accepted"):
        gets.append(("/api/results/list", {"key": key}))
    for state in ("todo", "skin_policy", "accepted", ""):
        for deadline in ("", "week", "month", "missed", "expired", "valid", "due"):
            gets.append(("/api/findings", {"status": "all", "live": 1, "category": MONEY_CATS, "state": state, "deadline": deadline,
                                           "sort": "deadline", "limit": 500}))
    for path, params in gets:
        r = site.c.get(path, params=params)
        if r.status_code != 200:
            bad.append((path, params, r.status_code, r.text[:200]))
    assert not bad, (bad[:5], len(bad))


# ------------------------------------------------------------------------------------------------------------- m-3
# Pre-existing on main (4ef22b8), not made by the merge: the weekly DEADLINE alert and the weekly report's "Appeals due in
# the next 45 days" date an item by our target (appeal_deadline) alone. An item past its target and inside the payer's own
# limit, closing in 5 days (the "last chance", states.last_day), is in Today's "closes in 7 days" and Work's "Closes in 7
# days", and in neither the alert nor the report.
def test_m3_the_deadline_alert_and_the_weekly_report_count_a_last_chance_item(site_world, tmp_path_factory, monkeypatch):
    from remitwatch import alerts, insights, report, runtime
    from remitwatch.store import Store
    path = _world(site_world, tmp_path_factory, "m4", [
        ("UPDATE findings SET appeal_deadline=?, legal_deadline=NULL, closes_on=? WHERE COALESCE(stale,0)=0", (_day(60), _day(60))),
        ("UPDATE findings SET appeal_deadline=?, legal_deadline=?, closes_on=?, late_until=NULL, state_rule='open', actionable='appeal', "
         "shortfall_cents=150000 WHERE procedure_code='C9250'", (_day(-2), _day(5), _day(5)))])
    monkeypatch.setattr(runtime, "practice_today", lambda days=0: _day(days))
    s = Store(path)
    try:
        c = s.conn
        assert insights.work(c, TODAY)["total"]["due7_cents"] >= 150000          # Today: it closes in 7 days
        eng = alerts.AlertEngine(c, today=TODAY)
        eng.deadline_rule()
        got = [a for a in eng.active.values() if a["kind"] == "DEADLINE"]
        problems = []
        if not got or got[0]["cents_recent"] < 150000:
            problems.append("the DEADLINE alert leaves out $1,500 that closes in 5 days")
        due = report.build_report(s).split("## Appeals due in the next 45 days", 1)[1].split("\n## ", 1)[0]
        if "Nothing due." in due or "1 item is due" not in due:      # (the summary form: a count, no dollars)
            problems.append(f"the weekly report's 'Appeals due in the next 45 days' leaves it out: {due.strip()!r}")
        assert not problems, problems
    finally:
        s.close()


# ------------------------------------------------------------------------------------------------------------- m-4
# Pre-existing on wip/skin-subs, carried into the merge: two definitions of "the policy holds it". A person lets go of a
# held item after the newest run: api._skin_aside and the Work page's group read api._state_expr (a Let go reads as
# 'accepted', the stored rule is still the policy's), Today's line and Results read insights.skin_held_sql (a status a
# person set since the run is theirs). Until the next run the group and the line count different items.
@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_m4_a_let_go_after_the_run_leaves_the_group_and_todays_line_alike(site_world, tmp_path, monkeypatch, mode):
    from tests.test_skin_subs import XHR
    site = _site(site_world, tmp_path, monkeypatch, mode)
    q = next(r for r in _items(site, state="skin_policy")["items"] if r["procedure_code"] == "Q4186")
    r = site.c.post(f"/api/findings/{q['finding_id']}/status", json={"status": "dismissed", "notes": "invented reason"}, headers=XHR)
    assert r.status_code == 200, r.text
    tile = site.c.get("/api/desk", params={"category": MONEY_CATS, "tileset": "state"}).json()["tiles"]["skin_policy"]
    line = site.c.get("/api/brief").json()["skin_policy"]
    assert (tile["n"], tile["cents"]) == (line["n"], line["cents"]), (tile, line)


@pytest.mark.parametrize("cols", [("owner_policy", "late_until", "late_kind"),
                                  ("owner_policy", "late_until", "late_kind", "closes_on", "state_rule"),
                                  ("owner_policy", "late_until", "late_kind", "closes_on", "state_rule", "legal_deadline")],
                         ids=["build12", "older", "oldest"])
def test_ok_the_runs_figures_read_a_store_older_than_the_merge(site_world, tmp_path_factory, monkeypatch, cols):
    """The run's own readers on a store saved before the merge's columns (a run that reads before ensure_schema, the
    serverless tidy run, a store image restored from a backup): every figure the merge touched answers."""
    from remitwatch import alerts, insights, report, results, runtime, selfcheck
    from remitwatch.store import Store
    path = _world(site_world, tmp_path_factory, "m3run", [(f"ALTER TABLE findings DROP COLUMN {c}", ()) for c in cols])
    monkeypatch.setattr(runtime, "practice_today", lambda days=0: _day(days))
    s = Store(path)
    try:
        c = s.conn
        assert not (set(cols) & {r[1] for r in c.execute("PRAGMA table_info(findings)")})
        insights.work(c, TODAY), insights.missed(c, TODAY), insights.batches(c, TODAY), insights.to_decide(c, TODAY, today=TODAY)
        results.live_figures(c, TODAY), results.skin_policy_figure(c, TODAY), results.scoreboard(c, TODAY)
        for key in results.LIVE_KEYS:
            results.list_entries(c, key, TODAY)
        selfcheck.given_up(c, today=TODAY, save=False)
        eng = alerts.AlertEngine(c, today=TODAY)
        eng.deadline_rule()
        report.build_report(s)
    finally:
        s.close()
