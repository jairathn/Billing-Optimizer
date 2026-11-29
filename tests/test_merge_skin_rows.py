"""The owner's skin substitute policy on main's one last day (merge review, findings o-1 to o-5): the policy's items are
in no work count and every other item in each count once by states.last_day; the Due column and the counts say the same
of each row (a row open only under a later window, after a person presses Started too, never reads closed while the
counts keep it open; with two later windows the row shows the last day and names the nearer one); the policy's figure
counts a held rate review by its claims' own windows; a held item a person lets go leaves the policy's group and Today's
line together. Invented data only: the world of tests/test_skin_subs.py (build_site_world), its items dated as a run stores
them, on both hosts (the server's store and the dashboard's copy, tests/test_ema_pages._site)."""
from __future__ import annotations

import os

os.environ.setdefault("REMITWATCH_ALLOW_OPEN", "1")
os.environ.setdefault("REMITWATCH_BULK_APPEAL", "1")

import datetime as dt  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import shutil  # noqa: E402
import sqlite3  # noqa: E402
import subprocess  # noqa: E402

import pytest  # noqa: E402

D = "2026-12-20"                # the practice's day: after the owner's decision of 28 Nov 2026
HERE = os.path.dirname(os.path.abspath(__file__))
MONEY = "denial,bundling,downcoding,underpayment"
SKIN = "skin_substitute_policy"
XHR = {"X-Requested-With": "remitwatch"}


def day(n: int, base: str = D) -> str:
    return (dt.date.fromisoformat(base) + dt.timedelta(days=n)).isoformat()


def fid(tag: str) -> str:
    return hashlib.sha1(("o-review-" + tag).encode()).hexdigest()[:24]


@pytest.fixture(autouse=True)
def _own_scratch(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("REMITWATCH_TMP", str(tmp_path_factory.mktemp("scratch")))


# (tag, kind, appeal, legal, closes, late_until, late_kind, work_state, state_rule, status, cents[, extra columns])
# kinds: 'skin' clones the held Q4186 row, 'ord' the application billed alone (an ordinary denial)
CASES = [
    ("S_a", "skin", day(10), None, day(10), None, None, "accepted", SKIN, "open", 10000),       # inside our target
    ("S_b", "skin", day(-5), day(5), day(5), None, None, "accepted", SKIN, "open", 20000),     # past it, inside the payer's limit
    ("S_c", "skin", day(-20), day(-10), day(6), day(6), "reopening", "accepted", SKIN, "open", 40000),   # open only by a reopening
    ("S_d", "skin", day(-40), day(-25), day(-15), None, None, "accepted", SKIN, "open", 80000),  # past every window (held: lapsed)
    ("O_a", "ord", day(10), None, day(10), None, None, "work_now", "open", "open", 100),
    ("O_b", "ord", day(-5), day(5), day(5), None, None, "work_now", "open", "open", 200),
    ("O_c", "ord", day(-20), day(-10), day(6), day(6), "reopening", "work_now", "open_late", "open", 400),
    ("O_d", "ord", day(-40), day(-25), day(-15), None, None, "expired", "expired", "open", 800),
    # past every window two days ago, no run since (Vercel analyses only on a press): still stored as Work now
    ("O_d2", "ord", day(-40), day(-25), day(-2), day(-2), "reopening", "work_now", "open_late", "open", 1600),
]


def _clone(c, src: dict, spec: tuple, written_off: bool = True) -> str:
    tag, kind, appeal, legal, closes, late, lkind, ws, rule, status, cents, *extra = spec
    r = dict(src)
    r.update(finding_id=fid(tag), line_key=f"{src.get('line_key')}#{tag}", appeal_deadline=appeal, legal_deadline=legal,
             closes_on=closes, late_until=late, late_kind=lkind, work_state=ws, state_rule=rule, status=status,
             status_changed_at=None, stale=0, shortfall_cents=cents, expected_cents=cents, expected_value_cents=None,
             owner_policy=None, follow_up_on=None)
    if rule == SKIN:
        r["state_basis"] = "Not pursued: the owner's decision for skin substitutes (28 Nov 2026)"
    elif rule == "open_late":
        r["state_basis"] = f"Past its deadline of {appeal}, but a later window is open until {late}"
    else:
        r["state_basis"] = "Invented basis"
    if written_off:
        # EMA wrote the whole line off at posting yesterday: the policy's on a held item (owner_policy), given up otherwise
        r.update(written_off_cents=cents, written_off_on=day(-1), written_off_when="at_posting",
                 owner_policy="skin_substitute" if kind == "skin" else None)
    for more in extra:
        r.update(more)
    cols = list(r)
    c.execute(f"INSERT INTO findings ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", [r[k] for k in cols])
    return r["finding_id"]


def build(path: str, cases: list, written_off: bool = True, registry: bool = True) -> dict:
    from remitwatch import ema_reports as er
    from remitwatch import results
    from tests import ema_fixtures as F
    from tests.test_skin_subs import build_site_world
    old = os.environ.get("REMITWATCH_MODE")
    os.environ["REMITWATCH_MODE"] = "server"
    saved = er.CLAIM_HOST_SUFFIX
    er.CLAIM_HOST_SUFFIX = F.HOST_SUFFIX
    try:
        build_site_world(path)
        c = sqlite3.connect(path)
        c.row_factory = sqlite3.Row
        try:
            skin = dict(c.execute("SELECT * FROM findings WHERE procedure_code='Q4186' AND state_rule=?", (SKIN,)).fetchone())
            ordinary = dict(c.execute("SELECT * FROM findings WHERE procedure_code='15275' AND state_rule<>?", (SKIN,)).fetchone())
            c.execute(f"DELETE FROM findings WHERE category IN ({','.join('?' * 4)})", MONEY.split(","))
            ids = {}
            for spec in cases:
                ids[spec[0]] = _clone(c, skin if spec[1] == "skin" else ordinary, spec, written_off)
            c.commit()
            if registry:
                # the run before the last window of O_d closed (it was Work now then), then the run of D that expired it:
                # the registry counts it lost to its deadline on that run (results.refresh, both hosts' step)
                c.execute("UPDATE findings SET work_state='work_now', state_rule='open' WHERE finding_id=?", (ids.get("O_d", ""),))
                c.commit()
                results.refresh(c, today=day(-16), force=True)
                c.execute("UPDATE findings SET work_state='expired', state_rule='expired' WHERE finding_id=?", (ids.get("O_d", ""),))
                c.commit()
                results.refresh(c, today=D, force=True)
            return ids
        finally:
            c.close()
    finally:
        er.CLAIM_HOST_SUFFIX = saved
        if old is None:
            os.environ.pop("REMITWATCH_MODE", None)
        else:
            os.environ["REMITWATCH_MODE"] = old


def site_on(world: str, tmp_path, monkeypatch, mode: str, today: str = D):
    """The dashboard over a copy of the world on `today`: every page counts from that day (as tests/test_last_window._on)."""
    from tests.test_ema_pages import _site
    site = _site(world, tmp_path, monkeypatch, mode)
    on_day(site, monkeypatch, today)
    return site


def on_day(site, monkeypatch, today: str) -> None:
    from remitwatch import api_results, insights, results
    monkeypatch.setattr(site.api, "_day", lambda off: day(off, today))
    monkeypatch.setattr(results, "_today", lambda *a, **k: str(a[0])[:10] if a and a[0] else today)
    monkeypatch.setattr(insights, "utc_today", lambda *a, **k: today)
    monkeypatch.setattr(api_results, "_today", lambda: today)


def listed(site, **params) -> dict:
    p = {"status": "all", "limit": 2000, "live": 1, "category": MONEY}
    p.update(params)
    r = site.c.get("/api/findings", params=p)
    assert r.status_code == 200, r.text
    return {i["finding_id"]: i for i in r.json()["items"]}


def results_list(site, key: str) -> set:
    got = site.c.get("/api/results/list", params={"key": key}).json()
    return {r.get("finding_id") for r in (got.get("items") or got.get("rows") or [])}


def due_labels(rows: list, today: str, tmp_path) -> dict:
    """desk.js dueOf for the rows the API served, on `today` (o_tests/due_labels.js)."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    from tests.test_skin_subs import STATIC
    f = tmp_path / f"rows-{today}.json"
    f.write_text(json.dumps(rows))
    r = subprocess.run([node, os.path.join(HERE, "due_labels_check.js"), STATIC, str(f), today], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.fixture(scope="module")
def o_world(tmp_path_factory):
    path = str(tmp_path_factory.mktemp("oworld") / "store.sqlite")
    return path, build(path, CASES)


# --------------------------------------------------------------------------------------------- claims that hold
@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_the_policys_items_are_in_no_count_and_the_ordinary_ones_in_each_once_by_the_one_last_day(o_world, tmp_path, monkeypatch, mode):
    from remitwatch import states
    world, ids = o_world
    site = site_on(world, tmp_path, monkeypatch, mode)
    name = {v: k for k, v in ids.items()}
    tags = lambda got: sorted(name.get(i, i) for i in got)        # noqa: E731
    skin = {ids[t] for t in ("S_a", "S_b", "S_c", "S_d")}

    # the policy's own list, its group on the Work page and Today's line: the four, and what is still inside a window by
    # the one last day (states.last_day: S_a, S_b, S_c; S_d's last window closed 15 days ago)
    assert tags(listed(site, state="skin_policy")) == ["S_a", "S_b", "S_c", "S_d"]
    inside = [t for t, _k, a, lg, cl, *_r in CASES if t.startswith("S_") and states.last_day(a, lg, D, cl) >= D]
    assert inside == ["S_a", "S_b", "S_c"]
    b = site.c.get("/api/brief").json()
    sk = b["skin_policy"]
    assert (sk["n"], sk["cents"], sk["recoverable_n"], sk["recoverable_cents"]) == (4, 150000, 3, 70000), sk

    # Work's lists by main's last day: each ordinary item exactly where its last day puts it, no item of the policy anywhere
    want = {"valid": ["O_a"], "week": ["O_b", "O_c"], "month": ["O_a", "O_b", "O_c"], "missed": ["O_d", "O_d2"]}
    for rng, exp in want.items():
        got = listed(site, deadline=rng, status="open,in_progress" if rng != "missed" else "open")
        assert not set(got) & skin, (rng, tags(got))
        assert tags(got) == exp, (rng, tags(got))
    assert tags(listed(site, state="todo")) == ["O_a", "O_b", "O_c", "O_d2"]
    assert tags(listed(site, state="expired")) == ["O_d"]
    assert not listed(site, state="accepted")
    assert not set(listed(site)) & skin

    # Today: the whole count is Work's valid list; the 7- and 30-day parts and the closed windows by the last day
    w = b["work"]["total"]
    assert (w["n"], w["cents"]) == (1, 100)
    assert (w["due7_n"], w["due7_cents"]) == (2, 600) and (w["due30_n"], w["due30_cents"]) == (3, 700), w
    assert (b["work"]["expired_n"], b["work"]["expired_cents"]) == (2, 2400)
    assert (b["missed"]["n"], b["missed"]["cents"]) == (2, 2400), b["missed"]
    assert sum(x.get("cents", 0) for x in b.get("batches") or []) <= 100

    # Results: at risk, given up (with its two parts) and lost to deadlines, each ordinary item once, the policy's never
    assert tags(results_list(site, "at_risk")) == ["O_a", "O_b", "O_c"]
    assert tags(results_list(site, "given_up")) == ["O_a", "O_b", "O_c", "O_d", "O_d2"]
    assert tags(results_list(site, "given_up:recoverable")) == ["O_a", "O_b", "O_c"]
    assert tags(results_list(site, "given_up:past")) == ["O_d", "O_d2"]
    sb = site.c.get("/api/results/scoreboard").json()
    assert (sb["at_risk_cents"], sb["given_up_cents"]) == (700, 3100), (sb["at_risk_cents"], sb["given_up_cents"])
    # lost to deadlines is the scoreboard's own since Jan 1, 2026 (review y-6): O_d's window closed with its whole line
    # written off by EMA, counted once as given up above and never as lost too; the policy's items in neither
    assert (sb["counts"]["lost"], sb["lost_cents"]) == (0, 0), (sb["counts"], sb["lost_cents"])
    assert not results_list(site, "lost:since") and "O_d" in tags(results_list(site, "given_up:since"))
    assert (sb["skin_policy"]["n"], sb["skin_policy"]["recoverable_cents"]) == (4, 70000)
    # this week on Today's strip is Results' this_week row (review uiv-m-2), the policy's money in neither
    row = next(x for x in sb["weeks"] if x["week"] == sb["this_week"])
    assert b["score_week"] == {"week": row["week"], "after_flag_cents": row["after_flag_cents"], "lost_cents": row["lost_cents"]}, (b["score_week"], row)


@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_the_due_column_and_the_counts_say_the_same_of_each_row(o_world, tmp_path, monkeypatch, mode):
    """The Due label of every row the Work page lists, drawn by desk.js from the row the API serves: a row in "Closes in 7
    days" never says its window closed; the policy's rows say open while the figure counts them still inside a window."""
    world, ids = o_world
    site = site_on(world, tmp_path, monkeypatch, mode)
    name = {v: k for k, v in ids.items()}
    rows = list(listed(site, state="todo").values()) + list(listed(site, state="skin_policy").values())
    by = {name[k]: v for k, v in due_labels(rows, D, tmp_path).items()}
    assert by["O_c"]["l1"].startswith("Reopen by") and "closed" not in by["O_c"]["l2"], by["O_c"]
    for t in ("S_a", "S_b", "S_c"):
        assert by[t]["l1"].startswith("Window open until"), (t, by[t])
    assert by["S_d"]["l1"].startswith("Window closed"), by["S_d"]
    for t in {name[i] for i in listed(site, deadline="week", status="open,in_progress")}:
        assert not by[t]["closed"] and "closed" not in (by[t]["l1"] + " " + by[t]["l2"]).lower(), (t, by[t])


# ------------------------------------------------------------------------------------------- the contradictions
# O_e: past our target, open under two later windows, as states.windows gives a Humana Medicare Advantage modifier denial
#      (its corrected-claim limit, then its 18-month dispute window): the run stores the nearest as late_until
#      ("Correct by") and the last as closes_on.
# O_f: a person pressed Started on an item open only by its dispute window (3 days left): its rule is person_started.
# O_g: the payer's own limit passed yesterday, a dispute window is open 60 more days, no run since the limit passed
#      (the run that stored it saw the limit ahead: rule open, no late_until).
# S_e: a held skin item whose nearest later window passed two days ago with no run since, its last window 40 days ahead.
LATE2 = [
    ("O_e", "ord", day(-8), None, day(150), day(3), "corrected", "work_now", "open_late", "open", 3000),
    ("O_f", "ord", day(-20), None, day(3), day(3), "appeal", "work_now", "person_started", "in_progress", 5000),
    ("O_g", "ord", day(-10), day(-1), day(60), None, None, "work_now", "open", "open", 6000),
    ("S_e", "skin", day(-30), None, day(40), day(-2), "corrected", "accepted", SKIN, "open", 70000),
]


@pytest.fixture(scope="module")
def o_world2(tmp_path_factory):
    path = str(tmp_path_factory.mktemp("oworld2") / "store.sqlite")
    return path, build(path, LATE2, written_off=False, registry=False)


@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_a_row_open_by_a_later_window_never_says_closed_while_the_counts_keep_it_open(o_world2, tmp_path, monkeypatch, mode):
    """o-1. The counts date an item by closes_on (states.last_day); the Due column never reads it (not in FINDING_COLS)
    and reads late_until only for the rule open_late."""
    world, ids = o_world2
    site = site_on(world, tmp_path, monkeypatch, mode)
    name = {v: k for k, v in ids.items()}
    week = {name[i] for i in listed(site, deadline="week", status="open,in_progress")}
    todo = {name[i] for i in listed(site, state="todo")}
    missed = {name[i] for i in listed(site, deadline="missed", status="open")}
    assert "O_f" in week and ids["O_f"] in results_list(site, "at_risk")         # the counts: closes in 3 days, at risk
    assert "O_g" in todo and "O_g" not in missed                                  # the counts: open 60 more days, never closed
    sk = site.c.get("/api/brief").json()["skin_policy"]
    assert (sk["recoverable_n"], sk["recoverable_cents"]) == (1, 70000), sk      # S_e: still inside a window
    rows = list(listed(site, state="todo").values()) + list(listed(site, state="skin_policy").values())
    by = {name[k]: v for k, v in due_labels(rows, D, tmp_path).items()}
    problems = []
    for t, why in (("O_f", "in Closes in 7 days and at risk"), ("O_g", "in Work now, in no closed count")):
        if by[t]["closed"] or by[t]["l1"].startswith("Window closed"):
            problems.append(f"{t} is {why}; its row says {by[t]}")
    if by["S_e"]["l1"].startswith("Window closed"):
        problems.append(f"S_e counts as still inside a window on Today's line; its row says {by['S_e']}")
    assert not problems, problems


@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_the_row_and_the_counts_keep_one_last_day_when_two_later_windows_are_open(o_world2, tmp_path, monkeypatch, mode):
    """o-2 (review s-8 on main's definition: 'one last day for the row and every count above it'). O_e's row says
    'Correct by <D+3>, late, in 3 days' (red) while Work's "Closes in 7 days" leaves it out (its last window is 150 days
    ahead); five days later, with no run since, the row says 'late, closed' while Work now still lists it and no count
    calls it closed."""
    world, ids = o_world2
    site = site_on(world, tmp_path, monkeypatch, mode)
    name = {v: k for k, v in ids.items()}
    by = {name[k]: v for k, v in due_labels(list(listed(site, state="todo").values()), D, tmp_path).items()}
    week = {name[i] for i in listed(site, deadline="week", status="open,in_progress")}
    problems = []
    if "in 3 days" in by["O_e"]["l2"] and "O_e" not in week:
        problems.append(f"the row says {by['O_e']}; Closes in 7 days leaves it out")
    on_day(site, monkeypatch, day(5))
    rows5 = list(listed(site, state="todo").values())
    by5 = {name[k]: v for k, v in due_labels(rows5, day(5), tmp_path).items()}
    missed5 = {name[i] for i in listed(site, deadline="missed", status="open")}
    if "O_e" in by5 and "closed" in by5["O_e"]["l2"] and "O_e" not in missed5:
        problems.append(f"five days on, Work now still lists it and no count calls it closed; its row says {by5['O_e']}")
    assert not problems, problems


# ----------------------------------------------------------------------------------- a held routine-rate review
@pytest.fixture(scope="module")
def o_world3(tmp_path_factory):
    """A held routine-rate review of the product (SECOND_RATE on Q4186, review b-1's kind): three claims, two whose
    windows closed 30 days ago ($600.00) and one open 40 more days ($300.00); its row dated by its last claim."""
    ev = json.dumps({"lines": 3, "lines_open": 1, "deadlines": [[day(-30), 2, 60000], [day(40), 1, 30000]],
                     "line_keys": ["LK-o-1", "LK-o-2", "LK-o-3"], "usual_cents": 120000,
                     "claims": [["CLM-O-1", "2026-06-01", 90000, day(-30)], ["CLM-O-2", "2026-06-02", 90000, day(-30)],
                                ["CLM-O-3", "2026-07-15", 90000, day(40)]]})
    pat = {"signal": "SECOND_RATE", "category": "underpayment", "actionable": "review", "line_key": None, "claim_key": None,
           "service_date": None, "evidence": ev}
    cases = [("P_s", "skin", day(40), None, day(40), None, None, "accepted", SKIN, "open", 90000, pat)]
    path = str(tmp_path_factory.mktemp("oworld3") / "store.sqlite")
    return path, build(path, cases, written_off=False, registry=False)


@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_the_skin_figure_counts_a_held_rate_review_by_its_claims_windows(o_world3, tmp_path, monkeypatch, mode):
    """o-3. Work, Today and Results count a routine-rate review by its claims' own windows (insights.claim_windows,
    results.live_cents): $300.00 of this one is still inside a window. Today's line, Results and the weekly summary say
    the policy's 'still inside a window' is the whole $900.00, by the row's single last day."""
    from remitwatch import insights, results
    world, ids = o_world3
    site = site_on(world, tmp_path, monkeypatch, mode)
    sk = site.c.get("/api/brief").json()["skin_policy"]
    assert (sk["n"], sk["cents"]) == (1, 90000), sk
    c = sqlite3.connect(site.db)
    try:
        open_cents = sum(cents for d, cents, _n in insights.claim_windows(c, ("open",)).get(ids["P_s"], []) if d and d >= D)
        w, p = results.live_sql("at_risk", D)
        ce, cp = results.live_cents("at_risk", D)
        # (the same expression at risk adds, without its 14-day end: the claims whose own window is still open)
        by_claims = c.execute(f"SELECT {ce} FROM findings f WHERE finding_id=?", cp + [ids["P_s"]]).fetchone()[0]
    finally:
        c.close()
    assert open_cents == by_claims == 30000, (open_cents, by_claims)
    assert sk["recoverable_cents"] == open_cents, f"Today's line says {sk['recoverable_cents']} still inside a window; its claims say {open_cents}"


# ----------------------------------------------------------------------------- a person's Let go on a held item
@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_a_held_item_a_person_lets_go_leaves_the_policys_group_and_todays_line_together(o_world, tmp_path, monkeypatch, mode):
    """o-4 (review s-7's 'one held definition', for Let go as for Started). A person lets go one held item before the next
    run: Today's line (insights.skin_held_sql: a person's newer status decides) drops it at once; the Work page's group
    and the policy's own list (api._state_sql 'skin_policy': the status Let go reads as accepted, the rule stays the
    policy's) keep it, and the Accepted list, where a person's Let go belongs, leaves it out."""
    world, ids = o_world
    site = site_on(world, tmp_path, monkeypatch, mode)
    r = site.c.post(f"/api/findings/{ids['S_a']}/status", json={"status": "dismissed", "notes": "An invented reason for the review"},
                    headers=XHR)
    assert r.status_code == 200, r.text
    tile = site.c.get("/api/desk", params={"category": MONEY, "tileset": "state"}).json()["tiles"]["skin_policy"]
    line = site.c.get("/api/brief").json()["skin_policy"]
    own = listed(site, state="skin_policy")
    accepted = listed(site, state="accepted")
    problems = []
    if (tile["n"], tile["cents"]) != (line["n"], line["cents"]):
        problems.append(f"the Work page's group says {(tile['n'], tile['cents'])}, Today's line {(line['n'], line['cents'])}")
    if ids["S_a"] in own or ids["S_a"] not in accepted:
        problems.append("the item a person let go is in the policy's own list, not in Accepted")
    assert not problems, problems


# ------------------------------------------------- o-1, the flow behind it: Started turns an open_late row into "closed"
from tests.test_skin_subs import bare_store, store  # noqa: E402,F401  (both store kinds: the server's file store and the compact image)
from tests.test_states import _env as _states_env  # noqa: E402,F401  (the same environment as test_states)


def test_a_person_starting_an_item_open_only_by_a_later_window_keeps_it_open_but_its_row_says_closed(store, tmp_path):  # noqa: F811
    """o-1, end to end on both store kinds. A Medicare denial past its own limit, open by its reopening until Mar 20, 2027
    (states: open_late; its row says 'Reopen by Mar 20, 2027'). The biller presses Started; the run's own state step
    (detect.Detector._set_states) stores person_started with the reopening kept as late_until and closes_on, so every
    count keeps the item open; the Due column, which reads late_until only for open_late, says 'Window closed'."""
    from remitwatch import actions
    from remitwatch.detect import Detector
    from tests.test_story import _medicare_item
    _medicare_item(store, signal="DENIED_NONCOVERED", carc="114", rarc="M51", code="J3301", group="Medicare IN (WPS J8)")
    row = lambda: dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())   # noqa: E731
    first = row()
    Detector(store, run_id="r1", today="2026-10-01")._set_states([first])
    assert (first["state_rule"], first["late_until"], first["closes_on"]) == ("open_late", "2027-03-20", "2027-03-20")
    actions.apply_status(store.conn, "F1", "in_progress", actor="Biller Test", at="2026-10-01T14:00:00+00:00")
    store.conn.commit()
    after = row()
    Detector(store, run_id="r2", today="2026-10-02")._set_states([after])
    assert (after["work_state"], after["state_rule"]) == ("work_now", "person_started")
    assert (after["late_until"], after["closes_on"]) == ("2027-03-20", "2027-03-20")      # still open, by its reopening
    labels = due_labels([dict(first, finding_id="before"), dict(after, finding_id="after")], "2026-10-02", tmp_path)
    assert labels["before"]["l1"] == "Reopen by Mar 20, 2027", labels["before"]
    assert not labels["after"]["l1"].startswith("Window closed") and not labels["after"]["closed"], labels["after"]


@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_after_started_on_a_held_item_the_whole_count_is_still_works_valid_list(o_world, tmp_path, monkeypatch, mode):
    """What the merge's message says the s-7 port checks and it does not: after a person presses Started on a held item,
    Today's whole count is Work's valid list (tests/test_whole_count.py, orchestrator decision 2), on both hosts."""
    world, ids = o_world
    site = site_on(world, tmp_path, monkeypatch, mode)
    r = site.c.post(f"/api/findings/{ids['S_a']}/status", json={"status": "in_progress"}, headers=XHR)
    assert r.status_code == 200, r.text
    w = site.c.get("/api/brief").json()["work"]["total"]
    got = site.c.get("/api/findings", params={"category": MONEY, "live": 1, "limit": 2000, "status": "open,in_progress",
                                                 "deadline": "valid"}).json()
    assert ids["S_a"] in {i["finding_id"] for i in got["items"]}
    assert (w["n"], w["cents"]) == (got["total"], got["shortfall_cents"] or 0) == (2, 10100), (w, got["total"], got["shortfall_cents"])
