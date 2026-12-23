"""Ask's pages tool (remitwatch/ask_pages.py) and the pages' figures the other tools gained with it (the re-check of 8 Dec
2026, "Ask can answer any question you can"): each page and panel no tool read before is reached through its own route
function, on both hosts, with no patient detail, item id or file name; the Worklist's other states, filing dates and
EMA filter are its own counts; and the Results tab's items by state and spot checks are the tab's. Invented data only:
the world of tests/test_ema_pages.py with tests/test_ask_status.py's additions, two invented items added here, and the
Providers tab's invented clinicians (tests/test_activity.py) for the Calculator."""
from __future__ import annotations

import importlib
import json
import os
import shutil
import sqlite3

import pytest

from tests import ema_fixtures as F
from tests.conftest import _own_scratch_folder  # noqa: F401
from tests.test_ask_status import _day, _fid, _one_day, _registered, get, rich  # noqa: F401
from tests.test_ema_pages import world  # noqa: F401

H = {"X-Requested-With": "remitwatch"}
CTX = {"files": []}
PAST_FID = "cd" + "0" * 21 + "1"          # a Work now item whose every window closed 45 days ago
FEES_FID = "cd" + "0" * 21 + "2"          # a takeback (category fees) the rules closed as done


@pytest.fixture(scope="module")
def mine(rich, tmp_path_factory):  # noqa: F811
    """rich (tests/test_ask_status.py) with two invented items: a Work now item whose own date and the payer's limit
    passed 45 days ago (on a serverless host the analysis runs only on a press), and a takeback the rules closed as done
    (a figure of the Results tab's items by state, not of Today's)."""
    d = tmp_path_factory.mktemp("askpages")
    path = str(d / "store.sqlite")
    shutil.copy(rich, path)
    shutil.copy(os.path.join(os.path.dirname(rich), "ema_ledger.sqlite"), str(d / "ema_ledger.sqlite"))
    c = sqlite3.connect(path)
    have = {r[1] for r in c.execute("PRAGMA table_info(findings)")}
    base = dict(severity="medium", actionable="appeal", title="An invented item", payer_group="Anthem / BCBS",
                payer_name="BLUE CROSS TEST", procedure_code="99214", stale=0, service_family="other",
                service_date=_day(-200), payment_date=_day(-150), year=_day(-200)[:4], month=_day(-200)[:7])
    rows = [dict(base, finding_id=PAST_FID, signal="DENIED_MEDICAL_NECESSITY", category="denial", shortfall_cents=31415,
                 status="open", work_state="work_now", appeal_deadline=_day(-45), legal_deadline=_day(-45),
                 patient_control_number=F.claim_id(310)),
            dict(base, finding_id=FEES_FID, signal="TAKEBACK", category="fees", shortfall_cents=4321, status="resolved",
                 work_state="done", appeal_deadline=_day(30), legal_deadline=_day(30), patient_control_number=None)]
    for row in rows:
        row = {k: v for k, v in row.items() if k in have}
        c.execute(f"INSERT INTO findings ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))
    c.commit()
    c.close()
    return path


@pytest.fixture(params=["server", "serverless"])
def site(request, mine, tmp_path, monkeypatch):
    return _registered(_one_day(mine, tmp_path, monkeypatch, request.param), monkeypatch)


def run(site, name, args):
    return site.chat.run_tool(name, args, dict(CTX))


def ok(site, name, args):
    out, err = run(site, name, args)
    assert not err, (name, args, out)
    return out


def secrets() -> list[str]:
    """What must never reach the model: the invented patients' names, record numbers and birth dates, the notes typed on
    the A/R, the claim ids, the check numbers and the claim links."""
    out = [p[0] for p in F.PATIENTS] + [p[0].split(",")[0] for p in F.PATIENTS] + [p[2] for p in F.PATIENTS]
    out += F.NOTES + F.SECRET_DATES + [F.claim_id(n) for n in range(1, 400)] + [F.check_no(n) for n in range(1, 40)]
    return out + [F.TEST_HOST]


# ------------------------------------------------------------------ 1. every page's figures reach a tool
PAGES = {
    "Progress tab (GET /api/progress)": ("remitwatch.api", "progress", False),
    "Results: Listed by mistake (GET /api/results/mistakes)": ("remitwatch.mistakes", "figures", False),
    "Results: This week, The team (GET /api/people)": ("remitwatch.api", "people", False),
    "Results: Spot checks, the agreement rate (GET /api/results spot.summary)": ("remitwatch.results", "spot_summary", False),
    "Results: the items by state (GET /api/results live)": ("remitwatch.results", "live_figures", False),
    "Data tab: payments with no remittance, never posted, credits, the A/R accounted for (GET /api/ema/data)":
        ("remitwatch.api_ema", "_reconcile", False),
    "Data tab: remittance weeks that look missing (GET /api/coverage)": ("remitwatch.api", "coverage", False),
    "Data tab: What is loaded, Analysis runs (GET /api/meta)": ("remitwatch.api", "meta", False),
    "Faxes: Appeal everything appealable, the batch (GET /api/appeals/appealable)": ("remitwatch.api", "appeals_appealable", False),
    "Calculator: Medicare's ASC rates (GET /api/activity/asc_rates)": ("remitwatch.ascrates", "lookup", False),
    "Upload page: the visit notes appeals wait for (GET /api/uploads/needed)": ("remitwatch.api", "uploads_needed", True),
}


def test_every_pages_figures_reach_a_tool(site, monkeypatch):
    """The owner: "Anything you can do, Ask should really be able to do", with the page's own figure wherever a page has
    one. Each page or panel below draws its figures from the function named; no tool ran it (the Calculator's schedule
    and ASC rule year are below, on the clinicians' world). Every tool is called with no input and with each value of
    each input that has choices, as the model would."""
    reached: set[str] = set()
    for page, (mod, fn, _server_only) in PAGES.items():
        m = importlib.import_module(mod)

        def spy(*a, _real=getattr(m, fn), _page=page, **kw):
            reached.add(_page)
            return _real(*a, **kw)
        monkeypatch.setattr(m, fn, spy)
    for t in site.chat.TOOLS:
        props = (t.get("input_schema") or {}).get("properties") or {}
        run(site, t["name"], {})
        for k, p in props.items():
            for v in p.get("enum") or []:
                run(site, t["name"], {k: v})
    run(site, "pages", {"view": "asc_rates", "codes": "17311"})
    want = {p for p, (_m, _f, so) in PAGES.items() if not (so and site.mode == "serverless")}
    assert not sorted(want - reached), "no tool runs these pages' code:\n  " + "\n  ".join(sorted(want - reached))


def test_each_view_is_its_pages_own_figures_with_no_patient_detail(site):
    """Each view against its route, as the page reads it: the figures match, every day is days ago, and nothing of a
    patient, no claim id, no item id, no file name and no note reaches the model."""
    flat = []
    got = ok(site, "pages", {"view": "progress"})
    page = get(site, "/api/progress")
    assert sum(r["n"] for r in got["pipeline"]) == sum(r["n"] for r in page["pipeline"])
    assert got["live"]["n"] == page["live"]["n"] and got["expired"]["dollars"] == round(page["expired"]["cents"] / 100, 2)
    assert all("finding_id" not in e and "at_days_ago" in e for e in got.get("events") or []), got.get("events")
    flat.append(got)
    got = ok(site, "pages", {"view": "loaded"})
    page = get(site, "/api/meta")
    assert got["remits"]["n"] == page["remits"]["n"] and got["lines"]["n"] == page["lines"]["n"]
    assert got["mode"] == site.mode and "sync" not in got
    flat.append(got)
    got = ok(site, "pages", {"view": "ema_data"})
    page = get(site, "/api/ema/data")
    assert got["ready"] == page["ready"]
    if page.get("reconcile") and isinstance(page["reconcile"], dict):
        for k, v in page["reconcile"].items():
            if k.endswith("_cents") and isinstance(v, (int, float)):
                assert got["reconcile"][k[:-6] + "_dollars"] == round(v / 100, 2), k
    flat.append(got)
    got = ok(site, "pages", {"view": "coverage"})
    page = get(site, "/api/coverage")
    assert got["ready"] == page["ready"] and len(got.get("gaps") or []) == min(20, len(page["gaps"]))
    flat.append(got)
    got = ok(site, "pages", {"view": "appealable"})
    page = get(site, "/api/appeals/appealable")
    if page.get("paused"):
        assert got["paused"] == page["paused"]
    else:
        assert [p["n"] for p in got.get("payers") or []] == [p["n"] for p in page["payers"]][:20]
        assert got["left_out"]["n"] == page["left_out"]["n"]
    flat.append(got)
    got = ok(site, "pages", {"view": "mistakes"})
    page = get(site, "/api/results/mistakes")
    numbers = {k: v for k, v in page.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
    assert numbers, page
    for k, v in numbers.items():
        if k == "cents" or k.endswith("_cents"):
            assert got["dollars" if k == "cents" else k[:-6] + "_dollars"] == round(v / 100, 2), k
        else:
            assert got[k] == v, k
    flat.append(got)
    got = ok(site, "pages", {"view": "team", "days": 31})
    page = get(site, "/api/people?days=31")
    assert got["days"] == 31 and [p["name"] for p in got.get("people") or []] == [p["name"] for p in page["people"]][:20]
    flat.append(got)
    out, err = run(site, "pages", {"view": "uploads_needed"})
    if site.mode == "server":
        page = get(site, "/api/uploads/needed")
        assert not err and out["total"] == page["total"] and out["covered"] == page["covered"], out
        assert all("note_found" in i for i in out.get("items") or [])
    else:
        assert err is True and out["error"], out                  # a serverless host has no uploads: said in words
    if not err:
        flat.append(out)
    got = ok(site, "pages", {"view": "asc_rates", "codes": "17311", "state": "NY"})
    assert got["total"] >= 1 and got["rule_year"]
    flat.append(got)
    blob = json.dumps(flat)
    assert not [s for s in secrets() if s in blob], [s for s in secrets() if s in blob]
    from remitwatch import ask_pages
    assert not set(_keys(flat)) & ask_pages.HIDDEN, set(_keys(flat)) & ask_pages.HIDDEN
    assert not any(k.endswith("_cents") for k in _keys(flat))
    assert all(isinstance(v, (int, type(None))) for k, v in _pairs(flat) if k.endswith("_days_ago"))


def _keys(o):
    for k, _v in _pairs(o):
        yield k


def _pairs(o):
    if isinstance(o, dict):
        for k, v in o.items():
            yield str(k), v
            yield from _pairs(v)
    elif isinstance(o, list):
        for v in o:
            yield from _pairs(v)


@pytest.mark.parametrize("args", [{"view": "nowhere"}, {"view": "team", "who": "x"}, {"view": "team", "days": "many"},
                                  {"view": "asc_rates", "state": "New York"}, {"view": "appealable", "service": "lasers"},
                                  {"view": "calculator", "from": "March"}, {}])
def test_a_view_or_an_input_it_cannot_take_is_told_in_words(site, args):
    out, err = run(site, "pages", args)
    assert err is True and out["error"] and out["error"] != site.chat.TOOL_FAILED, out


@pytest.mark.parametrize("kind", ["server", "serverless"])
def test_every_view_before_the_first_analysis_answers_or_says_so(tmp_path, monkeypatch, kind):
    """A site before its first analysis (tests/test_chat.py bare_site): each view answers from what there is, or says in
    words that nothing is analysed yet or that the page has nothing, never the words of a lookup that failed."""
    from remitwatch import ask_pages
    from tests.test_chat import bare_site
    site = bare_site(tmp_path, monkeypatch, kind)
    for view in ask_pages.VIEWS:
        out, err = site.chat.run_tool("pages", {"view": view}, dict(CTX))
        assert not err or (out["error"] and out["error"] != site.chat.TOOL_FAILED), (view, out)


# ------------------------------------------------------------------ 2. the Calculator, on the clinicians' world
@pytest.fixture(params=["server", "serverless"])
def clinic(request, tmp_path, monkeypatch):
    """The Providers tab's invented clinicians (tests/test_activity.py) with their remittances and EMA's charge rows,
    analysed, on a server or as the serverless site serves them."""
    from tests.test_ask_items import _chat_env, served
    import types

    import remitwatch.api as api_mod
    from fastapi.testclient import TestClient
    from remitwatch import api_chat
    from remitwatch.detect import run_detection
    from remitwatch.store import Store
    from tests.test_activity import ema_rows, write_files
    db = str(tmp_path / "s.sqlite")
    store = Store(db)
    store.ingest_835_paths(write_files(tmp_path))
    store.ingest_ema_rows(ema_rows())
    store.close()
    run_detection(db)
    monkeypatch.setattr(api_mod, "DB_PATH", db)
    _chat_env(monkeypatch, api_mod)
    monkeypatch.setattr(api_chat, "_MASKER", {"at": 0.0, "db": None, "names": frozenset(), "keep": frozenset()})
    s = types.SimpleNamespace(c=TestClient(api_mod.app), api=api_mod, chat=api_chat, mp=monkeypatch, db=db, tmp=tmp_path,
                              mode=request.param)
    return served(s) if request.param == "serverless" else s


def test_the_calculator_is_the_tabs_own_figures_for_everyone(clinic, monkeypatch):
    """The Calculator (a clinician's schedule at each payer's rates, the ASC rule year, Medicare's ASC rates) keeps the
    owner's password on its tab; Ask answers it for everyone signed in, with the tab's own figures."""
    from remitwatch import calculator
    from tests.test_activity import ANN
    page = clinic.c.get("/api/activity/calculator?provider=mohs&months=6").json()
    rule = clinic.c.get("/api/activity/asc_rule?months=12").json()
    monkeypatch.setattr(clinic.api, "OWNER_PASSWORD", "owner-invented-password-for-tests-42")
    called = []
    real = calculator.calculator
    monkeypatch.setattr(calculator, "calculator", lambda *a, **k: called.append(a[1:]) or real(*a, **k))
    assert page.get("ready") is not False and rule.get("ready") is not False, (page.get("message"), rule.get("message"))
    got, err = clinic.chat.run_tool("pages", {"view": "calculator"}, dict(CTX))
    assert not err, got
    assert called and called[0][0] == "mohs"
    assert got["who"]["name"] == page["who"]["name"] and got["view"] == "calculator"
    one, err = clinic.chat.run_tool("pages", {"view": "calculator", "who": "ann", "months": 12}, dict(CTX))
    assert not err and called[-1][0] == ANN and called[-1][-1] == 12, (one, called)
    rul, err = clinic.chat.run_tool("pages", {"view": "asc_rule"}, dict(CTX))
    assert not err and rul["view"] == "asc_rule", rul
    blob = json.dumps([got, one, rul]).upper()
    assert "PATIENT0" not in blob and "TWICE" not in blob and "_CENTS" not in blob


def test_the_calculators_open_appeals_are_what_can_still_be_asked_for(clinic):
    """"Work the open appeals" plans on what can still be appealed. An item the analysis found done, let go or past every window
    keeps the status To do until a person closes it, so a count by status put money in the plan that nobody can ask for."""
    from tests.test_activity import ANN
    from tests.test_open_and_expired import fill_live
    from tests.test_plan_counts_work_now import item
    states = ("work_now", "cant_check", "done", "accepted", "expired")
    rows = [item(i, state, 1000 * 10 ** i, rendering_provider_npi=ANN) for i, state in enumerate(states)]
    rows.append(item(9, "work_now", 300, rendering_provider_npi=ANN, appeal_deadline=None))
    clinic.kind = clinic.mode
    fill_live(clinic, rows)
    page = clinic.c.get(f"/api/activity/calculator?provider={ANN}&months=6").json()["strategy"]
    assert page["open_findings_total"] == {"denial": {"n": 3, "cents": 11300}} == page["open_findings"]
    said, err = clinic.chat.run_tool("pages", {"view": "calculator", "who": "ann"}, dict(CTX))
    assert not err and said["strategy"]["open_findings"]["denial"]["n"] == 3, said


# ------------------------------------------------------------------ 3. the Worklist's other lists, filing dates and EMA filter
def test_the_worklists_states_filing_dates_and_ema_filter_are_its_own_counts(site):
    """The Worklist lists items by every state (desk.js WL_STATES), by filing date (today.js WL_DEADLINES) and by what EMA
    shows (desk.js WL_EMA). Ask's lists were five, with no 'decide', 'none' or 'expired' date and no EMA filter, and it
    described 'missed' as "past it" where the Worklist says "Window closed in the last 30 days". Each is now offered in
    the page's words and counted as the Worklist counts it."""
    from remitwatch import api_chat, api_ema, ask_items
    states = {k: w for k, w in ask_items.page_words("desk.js", "WL_STATES") if k}
    deadlines = {k: w for k, w in ask_items.page_words("today.js", "WL_DEADLINES") if k}
    ema = {k: w for k, w in ask_items.page_words("desk.js", "WL_EMA") if k}
    # the lists Ask had: work_now (the Worklist's todo), waiting and follow_ups_due; every other state is its own list
    others = [k for k in states if k not in ("todo", "work_now", "followup_due", "waiting")]
    held = {s: api_ema.count({"state": s, "status": "all", "deadline": ""}) for s in others}
    assert held["expired"]["n"] and held["accepted"]["n"] and held["cant_check"]["n"], held
    for s, want in held.items():
        got = ok(site, "count", {"list": s})
        assert (got["items"], got["dollars"]) == (want["n"], round(want["cents"] / 100, 2)), s
        listed = ok(site, "list_items", {"list": s})
        assert listed["shown"] == min(want["n"], site.chat.MAX_LIST), (s, listed)
    for d in deadlines:
        # 'longer' is a choice of the expired items (the page sets that state with it): of Work now it is none, and Ask says so in words
        go, args = (dict(api_ema.TODO_GO), {"list": "work_now"}) if d != "longer" else ({"state": "expired", "status": "all"}, {})
        want = api_ema.count(dict(go, deadline=d))
        got = ok(site, "count", dict(args, deadline=d))
        assert (got["items"], got["dollars"]) == (want["n"], round(want["cents"] / 100, 2)), d
    for e in ema:
        want = api_ema.count(dict(api_ema.TODO_GO, ema=e))
        got = ok(site, "count", {"list": "work_now", "ema": e})
        assert (got["items"], got["dollars"]) == (want["n"], round(want["cents"] / 100, 2)), e
    # the Work now item whose window closed 45 days ago is the Worklist's "Window closed", not its last 30 days
    closed = ok(site, "count", {"list": "work_now", "deadline": "expired"})
    assert closed["items"] == api_ema.count(dict(api_ema.TODO_GO, deadline="expired"))["n"] >= 1
    said = next(t for t in site.chat.TOOLS if t["name"] == "count")["input_schema"]["properties"]["deadline"]["description"]
    assert "missed: Window closed in the last 30 days" in said and "past it" not in said
    # in the page's own words
    assert {k: v for k, v in api_chat.DEADLINE_WORDS.items() if k != "any"} == deadlines and api_chat.EMA_WORDS == ema
    for k in others:
        assert k in api_chat.STATE_LISTS and states[k] in api_chat.LIST_WORDS[k], k


# ------------------------------------------------------------------ 4. the Results tab's items by state and spot checks
def test_the_results_tool_carries_the_tabs_items_by_state_and_spot_checks(site):
    """The Results tab draws "Every item by its state right now" (results.live_figures: the closed states keep every
    item, fees and the owner's work included) and the spot checks' agreement rate (the 95 and 95 check); the results tool
    carried neither. A spot check answered Disagree with a typed note: the note never reaches the model."""
    picks = get(site, "/api/results/spot")["items"]
    assert len(picks) >= 2, picks
    day = get(site, "/api/results/spot")["day"]
    for p, answer in zip(picks[:2], ("agree", "disagree")):
        body = {"day": day, "finding_id": p["finding_id"], "answer": answer, "name": F.STAFF[0]}
        if answer == "disagree":
            body.update(reason="already_paid", note=F.NOTES[0])
        r = site.c.post("/api/results/spot", json=body, headers=H)
        assert r.status_code == 200, r.text
    page = get(site, "/api/results")
    res = ok(site, "results", {})
    states = {s["state"]: s for s in res["items_by_state"]["states"]}
    for k, v in page["live"]["states"].items():
        assert (states[k]["items"], states[k]["dollars"]) == (v["n"], round(v["cents"] / 100, 2)), k
    assert states["done"]["items"] >= 1
    spot = page["spot"]["summary"]
    assert (res["spot_checks"]["answered"], res["spot_checks"]["agree"], res["spot_checks"]["rate"]) == \
        (spot["answered"], spot["agree"], spot["rate"]) == (2, 1, spot["rate"])
    (dis,) = res["spot_checks"]["disagreements_newest_first"]
    assert dis["reason"] == "Already paid" and dis["who"] == F.STAFF[0]
    blob = json.dumps(res)
    assert F.NOTES[0] not in blob and '"note"' not in blob and '"finding_id"' not in blob
