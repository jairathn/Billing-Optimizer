"""Ask's tools for what payers pay and for the analysis pages' counts (remitwatch/ask_rates.py, plugged into Ask by
remitwatch/api_chat.py): every figure is the page's own, read here through the page's route on the same invented store,
on the server's store and on the serverless host's dashboard copy; a cell a page keeps for the owner reaches Ask as it
reaches the owner, since Ask is open to everyone signed in; the labels are the page scripts' own words; nothing about a
patient (a name, a claim or member id) and no clinician's NPI reaches the model, and a day goes out as days ago; a bad
input is told to the model in words, never a 500, and so is a site before its first analysis. The model is a scripted stand-in (tests/test_chat.py's FakeClient): no call leaves
the test.

Invented data only: tests/test_activity.py's two clinicians and their remittances, tests/test_ratebook.py's rate rows
(numbered apart from the clinicians' bills), a few denied visits, tests/test_features.py's patient store, and a contract
year and the owner's fee questions written in by hand the way the analysis writes them."""
from __future__ import annotations

import datetime as dt
import json
import math
import re
import shutil
import sqlite3
import types
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from remitwatch import ask_rates as AR
from tests.test_activity import ANN, BOB, FILES as CLINIC, GROUP, clp, svc, write_files
from tests.test_chat import ASK, H, FakeClient, text, tool_results, tool_use
from tests.test_ratebook import three

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "remitwatch" / "static"
OWNER_PW = "owner-invented-password-for-tests-42"
OWNER = {"X-Owner-Password": OWNER_PW}
TC, BP = "Testcare Health", "Inventa Advantage"
NAMELESS = "3333333333"         # a billing number with a denial and no name on file
# Ask names a clinician as the pages do; the group's number carries Ann's name too, so the two are told apart
NAMES = {ANN: "ALPHA ANN (NPI ending 1111)", BOB: "BRAVO BOB", NAMELESS: "(a clinician with no name on file, NPI ending 3333)"}
# what this world must never send: its patients' names, claim and member ids, payer claim numbers and the clinicians'
# NPIs; and no whole date, since the tools give a day as days ago (their one form for a date: with today's date in Ask's
# instructions that tells the date, which the pages show too)
WORLD_SECRETS = re.compile(r"PATIENT\d|TWICE|TINA|CB\d{7}|\bM\d{6}\b|\bPC\d|" + "|".join((ANN, BOB, GROUP, NAMELESS))
                           + r"|\d{4}-\d\d-\d\d|\b20\d{6}\b")


def d(cents) -> float:
    return round((cents or 0) / 100, 2)


def half_up(x: float) -> int:
    """Math.round, as the page scripts round."""
    return math.floor(x + 0.5)


def to_fixed(x: float, places: int) -> float:
    """Number.prototype.toFixed, as features.js per100 rounds: half up on the exact value."""
    from decimal import ROUND_HALF_UP, Decimal
    return float(Decimal(x).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def per100(rate):
    """Who & what's per 100 as the page draws it (static/features.js per100)."""
    return None if rate is None else to_fixed(100 * rate, 2 if rate < 0.01 else 1)


# ------------------------------------------------------------------------------------------------------------ the world
def rate_files() -> list:
    """The rows of Average paid by payer and code (tests/test_ratebook.py's Alpha Health Plan, numbered apart from the clinicians' bills): kept its
    word on 99213, short with no reason on 99214, short with the reason named on 99212; 99213 again under an HMO at a lower
    rate on more lines, so the tab's answer weighs the rows by their lines and lands on half a cent, which the page rounds
    up; and Medicare Part B with its 2% sequestration."""
    hmo = [clp(2500 + i, svc("99213", "150.00", "62.04", "80.00", "20260302", lcn=f"L{2500 + i}", cas="CAS*CO*45*70.00~CAS*PR*2*17.96~"),
               cfi="HM") for i in range(5)]
    return [("20260320", "ALPHA HEALTH PLAN", three(2100, "99213", "150.00", "70.00", "90.00", "CAS*CO*45*60.00~CAS*PR*2*20.00~")
             + three(2200, "99214", "150.00", "60.00", "90.00", "CAS*CO*45*60.00~CAS*PR*2*20.00~")
             + three(2300, "99212", "150.00", "60.00", "90.00", "CAS*CO*45*60.00~CAS*CO*97*10.00~CAS*PR*2*20.00~")),
            ("20260321", "ALPHA HEALTH PLAN", hmo),
            ("20260321", "MEDICARE PART B CONTRACTOR", three(3000, "99213", "150.00", "78.40", "100.00",
                                                             "CAS*CO*45*50.00~CAS*CO*253*1.60~CAS*PR*2*20.00~", cfi="MB"))]


def denied(n: int, dos: str, **kw) -> str:
    return clp(n, svc("99214", "200.00", "0.00", None, dos, lcn=f"L{n}", cas="CAS*CO*50*200.00~"), **kw)


# visits denied as not medically necessary: two of Ann's paid in March and one in April, one of Bob's in March
DENIED = [("20260324", "ANTHEM", [denied(301, "20260302"), denied(302, "20260302")]),
          ("20260326", "KY MEDICARE", [denied(311, "20260303", who="bob", cfi="MB")]),
          ("20260415", "ANTHEM", [denied(321, "20260402")])]


def plant(db: str) -> None:
    """A full contract year (2025) for two invented payers, as the analysis writes it (payer_rates, exposure): Testcare's
    physician lines are all Bob's (one clinician's volume), Inventa's are split between the two, and Testcare's PA and NP
    lines are all Ann's. The owner's fee questions (CHARGE_BELOW_RATE) as the analysis files them. One item a person let go,
    which Who & what's "All" leaves out and the Overview's "All" counts. And a denial under a billing number with no name
    on file, which the pages label by the number itself."""
    conn = sqlite3.connect(db)
    conn.execute("""UPDATE findings SET status='dismissed' WHERE finding_id =
                    (SELECT finding_id FROM findings WHERE signal='DOWNCODE_CHARGE' ORDER BY finding_id LIMIT 1)""")
    for g, kind, code, tier, mode, n, med in ((TC, "commercial", "99213", "physician", 7000, 150, 9000),
                                              (TC, "commercial", "99214", "physician", 9000, 150, 12000),
                                              (BP, "medicare_advantage", "99213", "physician", 9500, 150, 9000),
                                              (BP, "medicare_advantage", "99214", "physician", 11000, 150, 12000),
                                              (TC, "commercial", "99213", "nonphysician", 6000, 30, 7650)):
        conn.execute("""INSERT INTO payer_rates (payer_group, payer_kind, year, code, tier, mode_cents, n, medicare_cents, pct_of_medicare, pos_class)
                        VALUES (?, ?, '2025', ?, ?, ?, ?, ?, ?, 'office')""", (g, kind, code, tier, mode, n, med, round(mode / med, 3)))
    for g, kind, npi, tier, code, lines in ((TC, "commercial", BOB, "physician", "99213", 150), (TC, "commercial", BOB, "physician", "99214", 150),
                                            (BP, "medicare_advantage", BOB, "physician", "99213", 150),
                                            (BP, "medicare_advantage", ANN, "physician", "99214", 150),
                                            (TC, "commercial", ANN, "nonphysician", "99213", 30)):
        conn.execute("""INSERT INTO exposure (month, payer_group, payer_kind, npi, tier, code, pos_class, plan, lines)
                        VALUES ('2025-06', ?, ?, ?, ?, ?, 'office', '', ?)""", (g, kind, npi, tier, code, lines))
    cols = {r[1] for r in conn.execute("PRAGMA table_info(findings)")}
    row = {"finding_id": f"{0xD0:024x}", "signal": "DENIED_OTHER", "category": "denial", "severity": "medium", "actionable": "appeal",
           "title": "Paid $0 for another reason", "payer_group": "Anthem / BCBS", "payer_kind": "commercial", "rendering_provider_npi": NAMELESS,
           "procedure_code": "99213", "billed_code": "99213", "service_date": "2026-04-06", "payment_date": "2026-04-15", "year": "2026",
           "month": "2026-04", "service_month": "2026-04", "shortfall_cents": 5000, "status": "open", "stale": 0}
    row = {k: v for k, v in row.items() if k in cols}
    conn.execute(f"INSERT INTO findings ({','.join(row)}) VALUES ({','.join('?' * len(row))})", tuple(row.values()))
    for i, (code, payer, year, cents, ev) in enumerate((("11102", TC, "2025", 4000, {"lines": 4, "charge_cents": 9000, "payer_rate_cents": 10500}),
                                                         ("11102", BP, "2026", 6000, {"lines": 6, "charge_cents": 9500, "payer_rate_cents": 11000}),
                                                         ("17000", TC, "2026", 2500, {"lines": 5, "charge_cents": 6000, "payer_rate_cents": 6500}))):
        row = {"finding_id": f"{0xFEE0 + i:024x}", "signal": "CHARGE_BELOW_RATE", "category": "contract", "severity": "low",
               "actionable": "contract", "title": "Your fee is lower than what the payer allows", "payer_group": payer,
               "payer_kind": "commercial", "procedure_code": code, "year": year, "shortfall_cents": cents, "status": "open",
               "stale": 0, "evidence": json.dumps(ev), "month": f"{year}-06"}
        row = {k: v for k, v in row.items() if k in cols}
        conn.execute(f"INSERT INTO findings ({','.join(row)}) VALUES ({','.join('?' * len(row))})", tuple(row.values()))
    conn.commit()
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """The world, analysed once as a server's cycle analyses it (detection, the provider tables, the rate book)."""
    from remitwatch.detect import run_detection
    from remitwatch.store import Store
    folder = tmp_path_factory.mktemp("ask_rates_world")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("REMITWATCH_TMP", str(folder / "scratch"))
        mp.delenv("REMITWATCH_MODE", raising=False)
        db = str(folder / "s.sqlite")
        store = Store(db)
        assert store.ingest_835_paths(write_files(folder, CLINIC + rate_files() + DENIED))["errors"] == 0
        store.close()
        run_detection(db)
        plant(db)
        with sqlite3.connect(db) as conn:       # no insurer map: with one, Raise the rates has its figures (tests/test_one_medicare_percent.py)
            conn.execute("DELETE FROM meta WHERE key LIKE 'imap:%'")
        conn.close()
    return db


def _host(monkeypatch, db: str, tmp: Path, kind: str, bare: bool = False):
    """The API on this store with Ask's tools plugged in: as the server serves it, or as the serverless host serves its
    dashboard copy (cloud.save_serving into a state folder, read through a fresh ServingCopy). bare: a site before its
    first analysis, a server's store file with no table yet, or a serverless state folder with no copy yet (the
    ServingCopy starts from the empty copy every host starts with)."""
    from remitwatch import api, api_chat, cloud
    from remitwatch.state import LocalState
    if bare:
        sqlite3.connect(db).close()
    else:
        api.ensure_server_schema(db)
    for k, v in (("DB_PATH", db), ("PASSWORD", ""), ("SHOW_PHI", False), ("OWNER_PASSWORD", ""), ("_FAILED", {}), ("_OWNER_FAILED", {})):
        monkeypatch.setattr(api, k, v)
    mine = {t["name"] for t in AR.TOOLS}
    monkeypatch.setattr(api_chat, "TOOLS", [t for t in api_chat.TOOLS if t["name"] not in mine] + AR.TOOLS)
    monkeypatch.setattr(api_chat, "RUN", dict(api_chat.RUN, **AR.RUN))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    for name in ("REMITWATCH_CHAT", "REMITWATCH_CHAT_MODEL", "REMITWATCH_CHAT_EFFORT", "VERCEL"):
        monkeypatch.delenv(name, raising=False)
    if kind == "serverless":
        state = LocalState(str(tmp / "state"))
        if not bare:
            conn = sqlite3.connect(db)
            try:
                cloud.save_serving(state, conn)
            finally:
                conn.close()
        monkeypatch.setenv("REMITWATCH_STATE_DIR", str(tmp / "state"))
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    else:
        monkeypatch.setenv("REMITWATCH_MODE", "server")
    return types.SimpleNamespace(c=TestClient(api.app), api=api, chat=api_chat, mp=monkeypatch, kind=kind)


@pytest.fixture(params=["server", "serverless"])
def site(request, built, tmp_path, monkeypatch):
    db = str(tmp_path / "s.sqlite")
    shutil.copyfile(built, db)
    return _host(monkeypatch, db, tmp_path, request.param)


@pytest.fixture
def server(built, tmp_path, monkeypatch):
    db = str(tmp_path / "s.sqlite")
    shutil.copyfile(built, db)
    return _host(monkeypatch, db, tmp_path, "server")


def run(site, name: str, args: dict) -> tuple[dict, bool]:
    """One tool call as Ask makes it (api_chat.run_tool: the question's context holds its files only)."""
    out, err = site.chat.run_tool(name, args, {"files": []})
    json.dumps(out)
    return out, err


def ok(site, name: str, args: dict) -> dict:
    out, err = run(site, name, args)
    assert not err, out
    return out


def ask(site, calls: list, headers: dict | None = None, question: str = "What do the payers pay us?"):
    fake = FakeClient([([tool_use(n, a, f"t{i}") for i, (n, a) in enumerate(calls)], "tool_use"), ([text("Done.")], "end_turn")])
    site.mp.setattr(site.chat, "_client", lambda: fake)
    r = site.c.post(ASK, json={"messages": [{"role": "user", "text": question}]}, headers=dict(H, **(headers or {})))
    assert r.status_code == 200, r.text
    return tool_results(fake.sent), fake


def get(site, path: str, headers: dict | None = None, **params):
    r = site.c.get(path, params={k: v for k, v in params.items() if v is not None}, headers=headers or {})
    assert r.status_code == 200, (path, r.text)
    return r.json()


# ------------------------------------------------------------------------------------------- the tools, and their words
def test_each_tool_is_defined_for_the_model_and_runs():
    from remitwatch import api
    assert [t["name"] for t in AR.TOOLS] == ["rates", "breakdown"] and set(AR.RUN) == {"rates", "breakdown"}
    for t, takes in zip(AR.TOOLS, (AR.RATES_TAKES, AR.BREAKDOWN_TAKES)):
        schema = t["input_schema"]
        assert schema["type"] == "object" and schema["additionalProperties"] is False
        assert schema["properties"]["view"]["enum"] == list(takes)
        assert set().union(*takes.values()) | {"view"} == set(schema["properties"])
        assert all(p.get("description") for p in schema["properties"].values()), t["name"]
        assert "—" not in json.dumps(t, ensure_ascii=False)     # house style: no em dashes
    props = AR.TOOLS[1]["input_schema"]["properties"]
    assert set(props["by"]["enum"]) == set(api.DIMS) == set(AR.DIM_WORDS) and set(props["family"]["enum"]) == set(api.FAMILY)
    assert set(props["category"]["enum"]) == set(api.MONEY_CATEGORIES)


def _js_object(src: str, name: str) -> dict:
    body = re.search(rf"const {name} = \{{(.*?)\}};", src, re.S).group(1)
    return dict(re.findall(r"(\w+):'([^']*)'", body))


def _flat(src: str) -> str:
    return " ".join(src.replace("\\'", "'").split())


def test_the_labels_and_the_page_arithmetic_are_the_page_scripts_own():
    """The words Ask labels its figures with are the pages' own: the copies here are checked against the scripts that
    write them, and the arithmetic a page does in the browser (Average paid's percent and answer, the Overview's tiles,
    Stop the leaks' trend) is checked to be the arithmetic the tools port."""
    from remitwatch import api
    features, today = (STATIC / "features.js").read_text(), (STATIC / "today.js").read_text()
    index, rates, desk = (STATIC / "index.html").read_text(), (STATIC / "rates.js").read_text(), (STATIC / "desk.js").read_text()
    assert _js_object(features, "DIM_LABELS") == AR.DIM_WORDS and set(AR.DIM_WORDS) == set(api.DIMS)
    assert _js_object(features, "FAMILY_LABELS") == AR.FAMILY_WORDS and set(AR.FAMILY_WORDS) == set(api.FAMILY)
    assert "statusScope = () => state.status==='all' ? 'active' : state.status" in features
    # Open and Expired as Who & what and Findings by payer and clinician draw them (AR._split copies the arithmetic), and the line each page says
    # of the two, which Ask's own words repeat
    assert "openOf = r => ({n:(r.open_n||0) - (r.expired_n||0), cents:(r.open_cents||0) - (r.expired_cents||0)})" in features
    for line in ("Open is what can still be asked for", "Expired is past every date to ask for it"):
        assert all(line in words for words in (_flat(features), _flat(index), AR.BREAKDOWN_BASIS, AR.PAYERS_BASIS, AR.OPEN_AND_EXPIRED)), line
    picker = re.search(r'<select id="statusSel">(.*?)</select>', index, re.S).group(1)
    assert dict(re.findall(r'<option value="(\w+)">([^<]+)</option>', picker)) == AR.STATUS_WORDS
    assert _js_object(today, "OWNER_OF") == AR.WHO_FIXES and "OWNER_OF[x.work]||'Billing'" in today
    assert f"x.cents90 > x.cents_prev * {AR.RISING}" in today and f"x.cents90 < x.cents_prev * {AR.FALLING}" in today
    assert set(re.findall(r"kpi\('([^']+)'", index)) == set(AR.TILES)
    # what is done or accepted is in neither figure, and the pages and Ask say so and name it
    assert "· Done or accepted ${figBtn(money(res.total.settled_cents), res.total.settled_n, 'settled'" in features
    line = "What is done or accepted is in neither."
    assert line in _flat(features) and line in AR.BREAKDOWN_BASIS
    line = "also holds what was started, sent, done, accepted, paid or lost."
    assert f"All $ {line}" in _flat(index) and f"All {line}" in AR.PAYERS_BASIS
    # what expired, and what is done or accepted, is out of the two tiles that say what can be done (AR._overview copies the arithmetic)
    assert ("left = r => ({n:(r.n||0) - (r.expired_n||0) - (r.settled_n||0), "
            "cents:(r.shortfall_cents||0) - (r.expired_cents||0) - (r.settled_cents||0)})") in index
    # and each box of one kind of money says how much of it is each
    assert "past = (kind, less) => parts('of it ', partOf('expired_cents', kind, less), partOf('settled_cents', kind, less))" in index
    assert ("partOf = (key, kind, less) => [s.by_category.filter(r=>r.category===kind), sigRows(less||[])]"
            ".map(rs=>rs.reduce((a,r)=>a+(r[key]||0),0)).reduce((a,b)=>a-b)") in index
    for kind, less in (("contract", ",['CHARGE_BELOW_RATE']"), ("bundling", ""), ("denial", ",['NO_ANSWER','REJECTED_PRE_PAYER']"), ("downcoding", ""), ("fees", "")):
        assert index.count(f"past('{kind}'{less})") == 1, kind
    for formula in ("total(s.by_category)", "parts('of it ', (s.expired||{}).cents, (s.settled||{}).cents)", "money(left(appealable).cents)", "money(left(fix).cents)",
                    "s.by_actionable.find(r=>r.actionable==='appeal')",
                    "s.by_actionable.find(r=>r.actionable==='correct_and_resubmit')",
                    "(cat.contract||0) - total(sigRows(['CHARGE_BELOW_RATE']))", "money(cat.bundling)",
                    "(cat.denial||0) - total(sigRows(['NO_ANSWER','REJECTED_PRE_PAYER']))", "money(cat.downcoding)", "money(cat.fees)",
                    "(dl.due_30d||{}).shortfall_cents", "' appeals · date passed '+money((dl.expired||{}).shortfall_cents)", "s.owner_work.cents",
                    "(s.resolved_by_later_remit||{}).shortfall_cents", "s.by_signal.filter(r=>r.category!=='info')"):
        assert formula in index, formula
    for code in ("Math.round(100 * y / m)", "box = k => rb[k].trim().toUpperCase()", "String(r[C.code]).toUpperCase().startsWith(code)",
                 "!want || String(s).toUpperCase().includes(want)", "if(!rb.code.trim() || !(rb.payer.trim() || rb.plan.trim()) || !rows.length) return ''",
                 "Math.round(rows.reduce((s, r) => s + r[C[k]] * r[C.lines], 0) / n)", "sum = k => rows.reduce((s, r) => s + r[C[k]], 0)",
                 "none = sum('unexplained_lines')", "codes.length === 1 ? (rb.data.medicare || {})[codes[0]] : null"):
        assert code in rates, code
    # the percents as the pages round them, which AR._js_round and AR._per100 copy: the Contracts table's and Bigger wins'
    # shares of Medicare to a whole percent, Who & what's per 100 to one place (two under 0.01)
    for code in ("Math.round(x.pct*100)+'%'", "Math.round(p.pct_of_medicare*100)", "Math.round(p.visit_pct_of_medicare*100)"):
        assert code in desk, code
    assert "const per100 = x => x==null ? '–' : (100*x).toFixed(x<0.01?2:1);" in features
    assert (AR._per100(0.0219), AR._per100(0.005), AR._per100(None), AR._js_round(105.5), AR._js_round(105.49)) == (2.2, 0.5, None, 106, 105)
    flat_rates, flat_desk, flat_today, flat_features = _flat(rates), _flat(desk), _flat(today), _flat(features)
    for words in (AR.RATES_NOT_YET, AR.RATES_FAILED, "with no reason given", "named reductions",
                  "Medicare sequestration and quality adjustments", "added by quality-program bonuses, net of sequestration",
                  "What each insurer allows per unit of each code, and what you actually collect, by payer and plan type. From "
                  "every line a primary payer paid at its full rate", AR.ACCOUNTED_WORDS):
        assert words in flat_rates, words
    assert AR.TABLE_BASIS in flat_desk and "mx.payers.slice(0,25)" in desk and AR.MAX_TABLE_PAYERS == 25
    assert all(f">{w}</option>" in desk for w in AR.TIER_WORDS.values())
    for words in (AR.CAUSES_BASIS, AR.LEVERS_NONE, AR.FEES_NONE, AR.FEES_BASIS.split(" Fee and")[0], "A year below Medicare",
                  AR.LEVERS_BASIS.split(" A year below")[0].split("in the last full year")[1], "'Medicare Advantage':'commercial'",
                  "What each commercial and Medicare Advantage payer allowed for office services in", "'the last full year'"):
        assert words in flat_today, words
    assert AR.LOCKED_WORDS in flat_features and AR.OVERVIEW_BASIS in flat_today


# --------------------------------------------------------------------------------------------- rates: Average paid by payer and code
def same_rows(got: list, want: list, med: dict) -> None:
    """The tool's rows are the page's rows (GET /api/ratebook), in its order, figure for figure, in dollars."""
    assert [(g["code"], g["insurer"], g["plan_type"], g["lines"]) for g in got] == [(w["code"], w["payer"], w["plan"], w["lines"]) for w in want]
    for g, w in zip(got, want):
        assert (g["collected_per_unit"], g["allowed_per_unit"], g["insurer_paid_per_unit"], g["patient_owed_per_unit"]) == \
            (d(w["collected_avg_cents"]), d(w["allowed_avg_cents"]), d(w["paid_avg_cents"]), d(w["patient_avg_cents"]))
        assert g["this_years_median_allowed"] == (None if w["year_allowed_median_cents"] is None else d(w["year_allowed_median_cents"]))
        assert g["short_of_allowed_all_lines"] == {
            "with_no_reason_given": {"lines": w["unexplained_lines"], "dollars": d(w["unexplained_cents"])},
            "named_reductions": d(w["named_gap_cents"]), "medicare_sequestration_and_quality_adjustments": d(w["law_gap_cents"])}
        m = med.get(w["code"])
        assert g["vs_medicare_pct"] == (half_up(100 * w["year_allowed_median_cents"] / m) if m and w["year_allowed_median_cents"] is not None else None)


def test_the_rates_tabs_rows_and_its_answer_are_the_pages_own(site):
    page = get(site, "/api/ratebook")
    rows, med = [dict(zip(page["columns"], r)) for r in page["rows"]], page["medicare"]
    every = ok(site, "rates", {"accounted": True})
    same_rows(every["rows"], rows, med)
    assert every["rows_matched"] == len(rows) and len(every["rows"]) == min(len(rows), AR.MAX_RATE_ROWS) and "answers" not in every
    # Medicare Part B's own row: 1.60 a line of 2% sequestration (CO-253) is the law, not money kept
    part_b = next(g for g in every["rows"] if g["insurer"] == "MEDICARE PART B CONTRACTOR")
    assert part_b["short_of_allowed_all_lines"]["medicare_sequestration_and_quality_adjustments"] == 4.8
    # the Code box matches a code from its start, as the tab's box does
    assert ok(site, "rates", {"codes": ["213"]})["rows_matched"] == 0
    assert ok(site, "rates", {"codes": ["9921"]})["rows_matched"] == sum(r["code"].startswith("9921") for r in rows) == len(rows)
    got = ok(site, "rates", {"codes": ["99213", "99214"], "payer": "alpha"})
    want = [r for r in rows if r["code"].startswith(("99213", "99214")) and "ALPHA" in r["payer"]]
    assert got["ready"] is True and got["rows_matched"] == len(want) == 3 and "rows_left_out" not in got
    same_rows(got["rows"], want, med)
    # the PPO kept its word at Medicare's rate, the HMO allows 80 against Medicare's 90; no Part B row for 99214
    assert med["99213"] == 9000 and "99214" not in med
    assert [g["vs_medicare_pct"] for g in got["rows"]] == [89, 100, None]
    assert got["medicare_part_b_allowed"] == {"99213": 90.0} and got["medicare_year"] == page["info"]["year"] == "2026"
    # the tab's one answer for a code and an insurer: the rows' per-unit figures weighted by their lines (3 at the PPO's 70.00
    # and 20.00, 5 at the HMO's 62.04 and 17.96), a half cent rounded up as the page rounds it (6502.5 and 1872.5 cents)
    a13, a14 = got["answers"]
    assert {k: a13[k] for k in ("codes", "paid_lines", "allowed_per_unit", "collected_per_unit", "insurer_paid_per_unit", "patient_owed_per_unit")} == \
        {"codes": ["99213"], "paid_lines": 8, "allowed_per_unit": 83.75, "collected_per_unit": 83.75, "insurer_paid_per_unit": 65.03,
         "patient_owed_per_unit": 18.73}
    assert a13["short_with_no_reason_given"] == {"lines": 0, "dollars": 0.0} and a13["medicare_part_b_allowed"] == 90.0
    assert (a14["paid_lines"], a14["allowed_per_unit"], a14["collected_per_unit"], a14["short_with_no_reason_given"]) == \
        (3, 90.0, 80.0, {"lines": 3, "dollars": 30.0}) and "medicare_part_b_allowed" not in a14
    assert a13["insurer_typed"] == "alpha" and a13["plan_type_typed"] is None
    # a plan type narrows it as the tab's Plan box does
    hmo = ok(site, "rates", {"codes": ["99213"], "plan": "hmo"})
    assert [(r["insurer"], r["plan_type"]) for r in hmo["rows"]] == [("ALPHA HEALTH PLAN", "HMO")] and hmo["answers"][0]["allowed_per_unit"] == 80.0
    # the newest payment as days ago (the tools' one form for a date), and every line accounted for
    newest = dt.date.fromisoformat(page["info"]["last_payment"])
    from remitwatch import runtime
    assert every["newest_payment_days_ago"] == (dt.date.fromisoformat(runtime.practice_today()) - newest).days
    acc = every["every_line_accounted_for"]
    assert acc["rows"] == [{"lines": b, "count": n, "insurer_paid": d(c)} for b, n, c in page["recon"]]
    assert acc["store_lines"] == page["info"]["lines"] == sum(r["count"] for r in acc["rows"])
    assert acc["store_insurer_paid"] == d(page["info"]["paid_cents"])


def test_an_insurer_the_rates_tab_does_not_have_is_answered_with_those_it_has(server):
    page = get(server, "/api/ratebook")
    got = ok(server, "rates", {"payer": "Nobody Mutual", "plan": "Indemnity"})
    assert got["rows"] == [] and got["rows_matched"] == 0
    assert got["insurers_on_file"] == sorted({r[1] for r in page["rows"]}) and "Indemnity" not in got["plan_types_on_file"]


# ---------------------------------------------------------------------------------- rates: Contracts and Bigger wins
def _cells(page: dict) -> list:
    return [(p["payer_group"], p["payer_kind"], p["lines"],
             {c: (d(x["cents"]), None if x["pct"] is None else half_up(100 * x["pct"]), d(x["medicare_cents"]), x["n"])
              for c, x in p["codes"].items()})
            for p in page["payers"]]


def _got_cells(got: dict) -> list:
    return [(p["payer"], p["kind"], p["lines"], {c: (x["usual_allowed"], x["share_of_medicare_pct"], x["medicare"], x["lines"])
                                                 for c, x in p["codes"].items()}) for p in got["payers"]]


def test_the_contracts_table_is_the_pages_own_with_the_owners_password_for_everyone_in_ask(site):
    """The Contracts page leaves a payer's line counts out where they are one clinician's volume, unless the owner's
    password came with the request. Ask is everyone's (the owner's decision of 7 Dec 2026: "Ask shouldn't be locked to
    Owners"): its table is the page's with the password, whatever comes with the question."""
    year = get(site, "/api/brief")["contracts"]["year"]
    assert year == "2025"                       # the page's year: the last full year Bigger wins measures
    for tier in ("physician", "nonphysician"):  # no owner's password set: the page shows every count, and Ask the same
        got = ok(site, "rates", {"view": "contracts_table", "tier": tier})
        assert _got_cells(got) == _cells(get(site, "/api/rates/matrix", year=year, tier=tier)) and "lines_left_out" not in got
    site.mp.setattr(site.api, "OWNER_PASSWORD", OWNER_PW)
    for tier in ("physician", "nonphysician"):
        locked = get(site, "/api/rates/matrix", year=year, tier=tier)
        page = get(site, "/api/rates/matrix", headers=OWNER, year=year, tier=tier)
        got = ok(site, "rates", {"view": "contracts_table", "tier": tier})
        assert (got["year"], got["codes"], got["clinician_type"]) == (year, page["codes"], AR.TIER_WORDS[tier])
        assert got["title"] == f"Allowed as a share of Medicare, {year}"
        assert _got_cells(got) == _cells(page) != _cells(locked), tier
        assert "lines_left_out" not in got, tier
    # Testcare's physician lines are all Bob's, so the page without the password leaves its counts out; Ask gives them
    by = {p["payer"]: p for p in ok(site, "rates", {"view": "contracts_table"})["payers"]}
    assert by[TC]["lines"] == 300 and all(c["lines"] == 150 for c in by[TC]["codes"].values())
    # the share as the table draws it, a whole percent (desk.js Math.round(x.pct*100)), and the exact share beside it
    assert by[BP]["lines"] == 300 and by[BP]["codes"]["99213"] == {"usual_allowed": 95.0, "share_of_medicare_pct": 106,
                                                                  "share_of_medicare": round(95 / 90, 3), "medicare": 90.0, "lines": 150}
    # the same through Ask itself, whatever password comes with the question
    for headers in (None, {"X-Owner-Password": "not-the-password"}, OWNER):
        (err, got), = ask(site, [("rates", {"view": "contracts_table", "codes": ["99214"], "payer": "testcare"})], headers=headers)[0]
        assert not err and got["codes"] == ["99214"], got
        assert [(p["payer"], p["lines"], p["codes"]["99214"]["lines"]) for p in got["payers"]] == [(TC, 300, 150)]
        assert got["payers"][0]["codes"]["99214"]["share_of_medicare_pct"] == 75.0


def test_bigger_wins_rates_and_fees_are_the_home_screens_own(site):
    brief = get(site, "/api/brief")
    lev = ok(site, "rates", {"view": "vs_medicare"})
    assert lev["year"] == brief["contracts"]["year"] == "2025"
    assert [(p["payer"], p["kind"], p["lines"], p["all_office_services_pct_of_medicare"], p["office_visits_pct_of_medicare"],
             p["a_year_below_medicare"]) for p in lev["payers"]] == \
        [(p["payer_group"], "Medicare Advantage" if p["payer_kind"] == "medicare_advantage" else "commercial", p["lines"],
          half_up(100 * p["pct_of_medicare"]), half_up(100 * p["visit_pct_of_medicare"]), d(p["gap_cents"])) for p in brief["contracts"]["payers"]]
    # Testcare: 150 lines each of 99213 at 70 and 99214 at 90 (Medicare 90 and 120), and 30 PA and NP lines at 60 (76.50)
    assert [(p["payer"], p["lines"], p["a_year_below_medicare"]) for p in lev["payers"]] == [(TC, 330, 7995.0), (BP, 300, 750.0)]
    assert [p["payer"] for p in ok(site, "rates", {"view": "vs_medicare", "payer": "inventa"})["payers"]] == [BP]
    fees = ok(site, "rates", {"view": "your_fees"})
    caps = brief["fees"]["charge_caps"]
    assert fees["every_code"] == {"codes": len(caps), "left_unpaid_so_far": d(brief["fees"]["charge_cap_cents"])}
    assert [(c["code"], c["your_fee"], c["a_payer_allows"], c["left_unpaid"], c["lines"], c["payers"]) for c in fees["codes"]] == \
        [(c["code"], d(c["charge_cents"]), d(c["top_rate_cents"]), d(c["cents"]), c["lines"], c["payers"]) for c in caps]
    assert [(c["code"], c["years"], c["your_fee"], c["a_payer_allows"], c["left_unpaid"], c["lines"]) for c in fees["codes"]] == \
        [("11102", "2025 to 2026", 95.0, 110.0, 100.0, 10), ("17000", "2026", 60.0, 65.0, 25.0, 5)]
    assert [c["code"] for c in ok(site, "rates", {"view": "your_fees", "payer": "inventa adv"})["codes"]] == ["11102"]
    assert [c["code"] for c in ok(site, "rates", {"view": "your_fees", "codes": ["17000"]})["codes"]] == ["17000"]


def test_bigger_wins_are_measured_from_the_day_the_home_screen_measures_them_from(server, monkeypatch):
    """insights.brief measures the levers from the day the remittances reach for most payers, not the newest payment: with
    that day in mid-2025 the last full year is 2024 (nothing to compare yet), as the home screen and the Contracts page say."""
    from remitwatch import insights, runtime
    monkeypatch.setattr(insights, "feed_day", lambda conn, today: "2025-07-01")
    brief = get(server, "/api/brief")
    assert brief["contracts"] == {"year": "2024", "payers": []}
    lev = ok(server, "rates", {"view": "vs_medicare"})
    assert (lev["year"], lev["payers"], lev["message"]) == ("2024", [], AR.LEVERS_NONE)
    table = ok(server, "rates", {"view": "contracts_table"})
    assert (table["year"], table["payers"]) == ("2024", []) and table["title"] == "Allowed as a share of Medicare, 2024"
    causes = ok(server, "breakdown", {"view": "causes"})
    assert causes["through_days_ago"] == (dt.date.fromisoformat(runtime.practice_today()) - dt.date(2025, 7, 1)).days
    assert [c["last_90_days"]["items"] for c in causes["causes"]] == [c["n90"] for c in brief["causes"]]


# -------------------------------------------------------------------------------------------------- breakdown: Who & what
CASES = [  # (the tool's input, the page's own request to /api/breakdown)
    ({"by": "provider", "family": "denial", "status": "all"}, {"dim": "provider", "family": "denial", "status": "active"}),
    ({"by": "payer", "then_by": "provider", "family": "denial", "status": "all"},
     {"dim": "payer", "dim2": "provider", "family": "denial", "status": "active"}),
    ({"by": "month", "then_by": "payer", "status": "all"}, {"dim": "month", "dim2": "payer", "family": "all", "status": "active"}),
    ({"by": "billed_code", "family": "denial", "status": "all"}, {"dim": "billed_code", "family": "denial", "status": "active"}),
    ({"by": "tier", "family": "denial", "status": "all"}, {"dim": "tier", "family": "denial", "status": "active"}),
    ({"by": "signal"}, {"dim": "signal", "family": "all", "status": "open"}),
    ({"by": "payer", "provider": "bravo", "status": "all"}, {"dim": "payer", "family": "all", "status": "active", "provider": BOB}),
    ({"by": "status", "payer": "anthem", "status": "all"}, {"dim": "status", "family": "all", "status": "active", "payer": "Anthem / BCBS"}),
]


def split(row: dict) -> dict:
    """Open and Expired of a page's row, as the page draws them (features.js openOf) and Ask gives them, and what is done or accepted,
    which is in neither. Open and Expired stood as one figure with "expired_of_them" beside it until the page drew them apart."""
    return {"open": {"findings": row["open_n"] - row["expired_n"], "dollars": d(row["open_cents"] - row["expired_cents"])},
            "expired": {"findings": row["expired_n"], "dollars": d(row["expired_cents"])},
            "done_or_accepted": {"findings": row["settled_n"], "dollars": d(row["settled_cents"])}}


@pytest.mark.parametrize("kind", ["server", "serverless"])
def test_what_expired_stands_apart_from_the_open_money(built, tmp_path, monkeypatch, kind):
    """An answer called money past its last day money still to chase. The pages and Ask gave one open figure that held it, and Ask
    a note of how much of it had expired. Now both pages draw Open without it and Expired beside it, and Ask says the same two."""
    db = str(tmp_path / "s.sqlite")
    shutil.copyfile(built, db)
    anthem = "payer_group='Anthem / BCBS' AND category='denial' AND status='open'"
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE findings SET work_state='work_now', shortfall_cents=10000 WHERE status='open'")
        ids = [r[0] for r in conn.execute(f"SELECT finding_id FROM findings WHERE {anthem} ORDER BY finding_id")]
        assert len(ids) >= 3
        conn.execute("UPDATE findings SET work_state='expired', shortfall_cents=4000 WHERE finding_id=?", (ids[0],))
        # one the newest run called expired and a person took up since: the lists hold it in Work now, so nothing of it is gone
        conn.execute("UPDATE findings SET work_state='expired', status_changed_at='2999-01-01T00:00:00+00:00' WHERE finding_id=?", (ids[1],))
        # and one the newest run found settled though its status is still Open: in neither figure, and the Overview names it apart
        conn.execute("UPDATE findings SET work_state='done', shortfall_cents=700 WHERE finding_id=?", (ids[2],))
    conn.close()
    site = _host(monkeypatch, db, tmp_path, kind)
    part, nothing = {"findings": 1, "dollars": 40.0}, {"findings": 0, "dollars": 0.0}
    for args in ({"by": "payer", "family": "denial"}, {"by": "payer", "family": "denial", "status": "all"}):
        got = ok(site, "breakdown", args)
        row = next(r for r in got["rows"] if r["payer"] == "Anthem / BCBS")
        assert (row["open"], row["expired"]) == ({"findings": len(ids) - 2, "dollars": 100.0 * (len(ids) - 2)}, part), args
        assert got["total"]["expired"] == part and "for money to chase give open" in got["expired_words"]
        assert row["done_or_accepted"] == got["total"]["done_or_accepted"] == {"findings": 1, "dollars": 7.0}, args
        assert got["total"]["open"] == {"findings": sum(r["open"]["findings"] for r in got["rows"]), "dollars": sum(r["open"]["dollars"] for r in got["rows"])}
        assert all(r["expired"] == nothing for r in got["rows"] if r is not row)
        assert "Expired is past every date to ask for it. What is done or accepted is in neither." in got["basis"]
    payers = ok(site, "breakdown", {"view": "payers"})
    mine = next(r for r in payers["by_payer"] if r["payer"] == "Anthem / BCBS")
    assert (mine["expired_dollars"], mine["open_dollars"]) == (40.0, row["open"]["dollars"]) and payers["expired_words"] == got["expired_words"]
    assert all(r["expired_dollars"] == 0 for r in payers["by_payer"] if r is not mine)
    assert sum(r["expired_dollars"] for r in payers["by_rendering_provider"]) == 40 and "past every date to ask for it" in payers["basis"]
    # the Overview's tiles that say what can be done leave it out as the page does, and name it beside
    tile = {t["tile"]: t for t in ok(site, "breakdown", {"view": "overview"})["tiles"]}
    whole = get(site, "/api/summary", status="open")
    assert [r["expired_cents"] for r in whole["by_actionable"] if r["expired_n"]] == [4000] and whole["expired"] == {"n": 1, "cents": 4000}
    assert tile["Appealable"]["expired_dollars"] + tile["Correctable billing errors"]["expired_dollars"] == tile["Identified leakage"]["of_it_expired_dollars"] == 40
    kinds = ("Contract gap vs Medicare", "Bundled away", "Denied, never paid", "Downcoded", "Fees and takebacks")
    assert sorted(tile[k]["of_it_expired_dollars"] for k in kinds) == [0, 0, 0, 0, 40]
    assert [r["settled_cents"] for r in whole["by_actionable"] if r["settled_n"]] == [700] and whole["settled"] == {"n": 1, "cents": 700}
    assert tile["Appealable"]["done_or_accepted_dollars"] + tile["Correctable billing errors"]["done_or_accepted_dollars"] == 7
    assert tile["Identified leakage"]["of_it_done_or_accepted_dollars"] == 7 and sorted(tile[k]["of_it_done_or_accepted_dollars"] for k in kinds) == [0, 0, 0, 0, 7]
    assert {k: tile[k]["dollars"] for k in tile} == page_tiles(whole)
    n = {r["actionable"]: r["n"] - r["expired_n"] - r["settled_n"] for r in whole["by_actionable"]}
    assert (tile["Appealable"]["findings"], tile["Correctable billing errors"]["lines_to_resubmit"]) == \
        (n["appeal"], n.get("correct_and_resubmit", 0))
    # nothing expired: the figure is 0, as on the page, and nothing more is said of it
    none = ok(site, "breakdown", {"by": "payer", "family": "denial", "payer": "medicare"})
    assert none["rows"] and "expired_words" not in none and none["total"]["expired"] == nothing
    assert "expired_of_them" not in json.dumps([got, payers, none])


def test_the_dollars_of_who_and_what_say_what_they_are(server):
    """A denial's dollars were told as what the practice had billed."""
    words = ok(server, "breakdown", {"by": "payer"})["basis"]
    assert "what the insurer usually allows for the service less what it allowed, the patient's part in both, never the charge" in words


def test_who_and_what_is_the_pages_own_with_the_owners_password_for_everyone_in_ask(site):
    """Who & what leaves the lines billed by clinician (and the rates that give them back) out unless the owner's password
    came with the request. Ask is everyone's (the owner's decision of 7 Dec 2026): its rows are the page's with the
    password."""
    from remitwatch.insights import SHORT_LABELS
    site.mp.setattr(site.api, "OWNER_PASSWORD", OWNER_PW)
    locked_seen = False
    for args, params in CASES:
        page = get(site, "/api/breakdown", headers=OWNER, **params)
        locked = get(site, "/api/breakdown", **params)
        got = ok(site, "breakdown", args)
        rows = page["rows"]
        if params["dim"] in AR.TIME_DIMS:           # a list in time order comes newest first
            rows = sorted(rows, key=lambda r: str(r["k1"]), reverse=True)
        assert len(got["rows"]) == len(rows), args
        assert got["total"] == {"findings": page["total"]["n"], "dollars": d(page["total"]["cents"])} | split(page["total"])
        assert (got["total_lines_billed"], got["rates_locked"]) == (page["total_lines"], page["rates_locked"]) and not page["rates_locked"], args
        assert "locked" not in got
        dims = [params["dim"]] + ([params["dim2"]] if params.get("dim2") else [])
        for g, w in zip(got["rows"], rows):
            for i, dim in enumerate(dims, 1):
                k = w[f"k{i}"]
                assert g[dim] == (NAMES[k] if dim == "provider" else (str(k) if k not in (None, "") else "(none)")), (args, dim)
            assert {k: g[k] for k in ("open", "expired", "done_or_accepted")} == split(w), (args, w)
            assert (g["findings"], g["dollars"], g["still_appealable"], g["paid_back"], g["lost"]) == \
                (w["n"], d(w["cents"]),
                 {"findings": w["live_n"] or 0, "dollars": d(w["live_cents"])},
                 {"findings": w["resolved_n"] or 0, "dollars": d(w["recovered_cents"])}, w["lost_n"] or 0)
            assert g["lines_billed"] == w["lines"] and g["per_100"] == per100(w["rate"])
            if params["dim"] == "signal":
                assert g["signal_words"] == SHORT_LABELS[w["k1"]]
        locked_seen |= locked["rates_locked"]
        if "provider" in dims or params.get("provider"):
            # lines billed by clinician, and the rate that gives them back: the page keeps them for the owner, Ask gives them
            assert locked["rates_locked"] is True and locked["total_lines"] is None, args
            assert any(g["lines_billed"] for g in got["rows"]), args
    assert locked_seen
    # the time list: April's denials come before March's
    months = ok(site, "breakdown", {"by": "month", "family": "denial", "status": "all"})
    assert [r["month"] for r in months["rows"]] == ["2026-04", "2026-03"]
    # a list cut short says how much it left out, so the rows shown and the rest add up to the page's total
    page = get(site, "/api/breakdown", dim="provider", family="denial", status="active")
    cut = ok(site, "breakdown", {"by": "provider", "family": "denial", "status": "all", "top": 1})
    assert len(page["rows"]) == 3 and len(cut["rows"]) == 1
    assert cut["left_out"] == {"rows": 2, "findings": page["total"]["n"] - page["rows"][0]["n"],
                               "dollars": d(page["total"]["cents"] - page["rows"][0]["cents"])}
    # the page's own words for what it counts
    who = ok(site, "breakdown", {"by": "provider", "family": "denial", "status": "all"})
    assert (who["family"], who["by"], who["status"]) == ("Denials", "Provider", "All (every status but Dismissed)")
    assert who["per_100_of"] == "service lines billed" and who["filters"] == {}


def test_a_clinician_is_named_never_numbered(server):
    """Ann's name is on two billing numbers (the payer named her under the group's number too): Ask tells them apart by
    the number's last four digits, as the page tells them apart by the whole number, and takes either back as a filter."""
    (err, got), = ask(server, [("breakdown", {"by": "payer", "provider": "ann", "status": "all"})])[0]
    assert err is True and got["error"] == "More than one clinician matches: ALPHA ANN (NPI ending 1111); ALPHA ANN (NPI ending 7772)."
    page = get(server, "/api/breakdown", dim="payer", family="all", status="active", provider=ANN)
    for who in ("ann 1111", "Alpha Ann (NPI ending 1111)", ANN):        # the providers tool's id is taken too, and never echoed
        got = ok(server, "breakdown", {"by": "payer", "provider": who, "status": "all"})
        assert got["filters"] == {"provider": "ALPHA ANN (NPI ending 1111)"} and got["total"]["findings"] == page["total"]["n"]
    assert ok(server, "breakdown", {"by": "payer", "provider": "bob"})["filters"] == {"provider": "BRAVO BOB"}
    out, err = run(server, "breakdown", {"by": "payer", "provider": "Nobody Atall"})
    assert err and "No clinician by that name" in out["error"]


# --------------------------------------------------------------------------------- breakdown: the Overview and the rest
def page_tiles(s: dict) -> dict:
    """The Overview's tiles as static/index.html overview() works them out of /api/summary (the sync test above holds the
    page to these formulas)."""
    cat: dict = {}
    for r in s["by_category"]:
        cat[r["category"]] = cat.get(r["category"], 0) + (r["shortfall_cents"] or 0)
    sig = lambda names: sum(r["shortfall_cents"] or 0 for r in s["by_signal"] if r["signal"] in names)     # noqa: E731
    act = {r["actionable"]: r for r in s["by_actionable"]}
    left = lambda r: (r.get("shortfall_cents") or 0) - (r.get("expired_cents") or 0) - (r.get("settled_cents") or 0)      # noqa: E731
    dl = {r["bucket"]: r for r in s["deadlines"]}
    out = {"Identified leakage": sum(r["shortfall_cents"] or 0 for r in s["by_category"]),
           "Appealable": left(act.get("appeal") or {}), "Correctable billing errors": left(act.get("correct_and_resubmit") or {}),
           "Contract gap vs Medicare": (cat.get("contract") or 0) - sig(("CHARGE_BELOW_RATE",)), "Bundled away": cat.get("bundling"),
           "Denied, never paid": (cat.get("denial") or 0) - sig(("NO_ANSWER", "REJECTED_PRE_PAYER")), "Downcoded": cat.get("downcoding"),
           "Fees and takebacks": cat.get("fees"), "Due in 30 days": (dl.get("due_30d") or {}).get("shortfall_cents"),
           "Paid on a later remittance": (s["resolved_by_later_remit"] or {}).get("shortfall_cents")}
    if (s["owner_work"] or {}).get("n"):
        out["Contract questions for the owner"] = s["owner_work"]["cents"]
    return {k: d(v) for k, v in out.items()}


def test_the_overview_is_the_pages_own_with_its_tiles_worked_out_as_the_page_works_them_out(site):
    from remitwatch.insights import SHORT_LABELS
    for status, year in (("open", None), ("all", "2026"), ("dismissed", None)):
        s = get(site, "/api/summary", status=status, year=year)
        got = ok(site, "breakdown", {"view": "overview", "status": status, "year": year})
        assert {t["tile"]: t["dollars"] for t in got["tiles"]} == page_tiles(s), status
        assert got["by_category"] == [{"category": r["category"], "findings": r["n"], "dollars": d(r["shortfall_cents"])} for r in s["by_category"]]
        assert got["by_signal"] == [{"signal": r["signal"], "words": SHORT_LABELS.get(r["signal"]), "category": r["category"],
                                     "severity": r["severity"], "action": r["actionable"], "findings": r["n"],
                                     "dollars": d(r["shortfall_cents"])} for r in s["by_signal"]]
        assert got["by_payer"] == [{"payer": r["payer_group"], "kind": r["payer_kind"], "findings": r["n"], "dollars": d(r["shortfall_cents"])}
                                   for r in s["by_payer"]]
        flat = [(m["month"], c, v["findings"], v["dollars"]) for m in got["by_month_of_service"] for c, v in m["by_category"].items()]
        assert sorted(flat) == sorted((r["month"], r["category"], r["n"], d(r["shortfall_cents"])) for r in s["by_month"])
        months = [m["month"] for m in got["by_month_of_service"]]
        assert months == sorted(months, reverse=True)
        dl = {r["bucket"]: r for r in s["deadlines"]}
        buckets = {"date_passed": "expired", "due_30d": "due_30d", "due_90d": "due_90d", "later": "later"}
        assert {b: got["deadlines"][b] for b in buckets} == \
            {b: {"findings": (dl.get(x) or {}).get("n") or 0, "dollars": d((dl.get(x) or {}).get("shortfall_cents"))} for b, x in buckets.items()}
        # beside each tile what the page says beside it: what expired, and what is done or accepted, is out of the two that say what
        # can be done, and named
        tile, act = {t["tile"]: t for t in got["tiles"]}, {r["actionable"]: r for r in s["by_actionable"]}
        for name, what, count in (("Appealable", "appeal", "findings"), ("Correctable billing errors", "correct_and_resubmit", "lines_to_resubmit")):
            r = act.get(what) or {}
            assert (tile[name][count], tile[name]["expired_dollars"], tile[name]["done_or_accepted_dollars"]) == (
                (r.get("n") or 0) - (r.get("expired_n") or 0) - (r.get("settled_n") or 0), d(r.get("expired_cents")), d(r.get("settled_cents"))), (status, name)
        assert tile["Identified leakage"]["of_it_expired_dollars"] == d(s["expired"]["cents"])
        assert tile["Identified leakage"]["of_it_done_or_accepted_dollars"] == d(s["settled"]["cents"])
        past = lambda rs, key="expired_cents": sum(r[key] for r in rs)      # noqa: E731
        assert past(s["by_category"]) == past(s["by_signal"]) == s["expired"]["cents"], status
        assert past(s["by_category"], "settled_cents") == past(s["by_signal"], "settled_cents") == s["settled"]["cents"], status
        for name, kind, less in (("Contract gap vs Medicare", "contract", ("CHARGE_BELOW_RATE",)), ("Bundled away", "bundling", ()),
                                 ("Denied, never paid", "denial", ("NO_ANSWER", "REJECTED_PRE_PAYER")), ("Downcoded", "downcoding", ()), ("Fees and takebacks", "fees", ())):
            for word, key in (("expired", "expired_cents"), ("done_or_accepted", "settled_cents")):
                c = past((r for r in s["by_category"] if r["category"] == kind), key) - past((r for r in s["by_signal"] if r["signal"] in less), key)
                assert tile[name][f"of_it_{word}_dollars"] == d(c), (status, name, word)
        assert tile["Due in 30 days"]["date_passed_dollars"] == d((dl.get("expired") or {}).get("shortfall_cents"))
        assert got["owner_line"]["items"] == s["owner_work"]["n"] and got["owner_line"]["dollars"] == d(s["owner_work"]["cents"])
        assert got["context"] == [{"signal": r["signal"], "words": SHORT_LABELS.get(r["signal"]), "year": r["year"],
                                   "dollars": d(r["shortfall_cents"])} for r in sorted(s["info"], key=lambda r: r["year"], reverse=True)]
        assert s["info"] and "title" not in got["context"][0]          # the context rows' finding type, year and dollars only
        assert got["years"] == s["years"] and got["status"] == AR.STATUS_WORDS[status]
    # the fee questions are open contract money, so the contract tile takes them out as the page does
    tiles = {t["tile"]: t for t in ok(site, "breakdown", {"view": "overview"})["tiles"]}
    assert tiles["Contract gap vs Medicare"]["dollars"] == 0.0 and tiles["Contract questions for the owner"]["items"] == 3
    assert tiles["Denied, never paid"]["dollars"] > 0


def test_payers_and_rates_trends_and_the_denial_causes_are_the_pages_own(site):
    payers, provs = get(site, "/api/payers"), get(site, "/api/providers")
    got = ok(site, "breakdown", {"view": "payers"})
    def money(r):       # the four dollar columns of both tables
        return {"open_dollars": d(r["open_cents"] - r["expired_cents"]), "expired_dollars": d(r["expired_cents"]),
                "done_or_accepted_dollars": d(r["settled_cents"]),
                "for_the_owner_dollars": d(r["owner_cents"]), "all_dollars": d(r["shortfall_cents"])}
    assert got["by_payer"] == [{"payer": r["payer_group"], "kind": r["payer_kind"], "findings": r["findings"], **money(r)} for r in payers]
    assert got["by_rendering_provider"] == [{"provider": NAMES[r["npi"]], "type": r["tier"], "findings": r["findings"], **money(r)} for r in provs]
    one = ok(site, "breakdown", {"view": "payers", "top": 1})
    assert len(one["by_payer"]) == 1 and one["payers_left_out"]["rows"] == len(payers) - 1
    assert one["payers_left_out"]["findings"] == sum(r["findings"] for r in payers[1:])
    for args, params in (({"view": "trends", "category": "denial"}, {"category": "denial"}),
                         ({"view": "trends", "by": "signal"}, {"by": "signal"})):
        page = get(site, "/api/trends", **params)
        rows = ok(site, "breakdown", args)["rows"]
        key = "signal" if params.get("by") == "signal" else "payer"
        assert sorted((r["month"], r[key], r["findings"], r["dollars"]) for r in rows) == sorted((r["month"], r["grp"], r["n"], d(r["cents"])) for r in page)
        assert [r["month"] for r in rows] == sorted((r["month"] for r in rows), reverse=True)
    # one payer from a month on: the route's own rows for that payer, newest month first; other payers have rows in March
    page = get(site, "/api/trends")
    anthem = ok(site, "breakdown", {"view": "trends", "payer": "anthem", "month_from": "2026-03"})
    assert anthem["filters"] == {"payer": "Anthem / BCBS", "month_from": "2026-03"}
    assert [(r["month"], r["payer"], r["findings"], r["dollars"]) for r in anthem["rows"]] == \
        sorted(((r["month"], r["grp"], r["n"], d(r["cents"])) for r in page if r["grp"] == "Anthem / BCBS" and r["month"] >= "2026-03"), reverse=True)
    assert [r["month"] for r in anthem["rows"]] == ["2026-04", "2026-03"]
    assert {r["grp"] for r in page if r["month"] == "2026-03"} - {"Anthem / BCBS"}
    brief = get(site, "/api/brief")
    causes = ok(site, "breakdown", {"view": "causes"})
    want = [(c["label"], c["signal"], AR.WHO_FIXES.get(c["work"], "Billing"), {"items": c["n90"], "dollars": d(c["cents90"])},
             {"items": c["n_prev"], "dollars": d(c["cents_prev"])}) for c in brief["causes"]]
    assert want and [(c["cause"], c["finding_type"], c["who_fixes_it"], c["last_90_days"], c["the_90_days_before"])
                     for c in causes["causes"]] == want
    from remitwatch import runtime
    day = brief["feed_date"] or brief["newest_payment"]
    assert causes["through_days_ago"] == (dt.date.fromisoformat(runtime.practice_today()) - dt.date.fromisoformat(day)).days


def test_a_causes_trend_is_the_pages_own_rule(monkeypatch):
    def cause(n_prev, cents_prev, cents90):
        return {"signal": "DENIED_AUTH", "label": "No authorization", "work": "auth", "n90": 3, "cents90": cents90, "n_prev": n_prev,
                "cents_prev": cents_prev}
    causes = [cause(2, 10000, 11600), cause(2, 10000, 11500), cause(2, 10000, 8400), cause(2, 10000, 8500), cause(0, 0, 9000)]
    monkeypatch.setattr(AR, "_wins", lambda *names: {"ready": True, "day": None, "denial_causes": causes})
    got = AR.tool_breakdown({"view": "causes"}, {"files": []})
    assert [c["trend"] for c in got["causes"]] == ["rising", "steady", "falling", "steady", None]
    assert {c["who_fixes_it"] for c in got["causes"]} == {"Front desk"}


# ---------------------------------------------------------------------------------------------------------- privacy
ALL_CALLS = [("rates", {}), ("rates", {"codes": ["99213", "99214"], "payer": "a", "accounted": True}),
             ("rates", {"view": "contracts_table"}), ("rates", {"view": "vs_medicare"}), ("rates", {"view": "your_fees"}),
             ("breakdown", {"by": "provider", "then_by": "payer", "status": "all"}), ("breakdown", {"by": "month", "status": "all"}),
             ("breakdown", {"by": "diagnosis", "then_by": "location", "status": "all"}), ("breakdown", {"by": "plan", "status": "all"}),
             ("breakdown", {"view": "overview", "status": "all"}), ("breakdown", {"view": "payers"}),
             ("breakdown", {"view": "trends"}), ("breakdown", {"view": "causes"})]


def test_nothing_about_a_patient_and_no_npi_reaches_the_model(site):
    site.mp.setattr(site.api, "OWNER_PASSWORD", "")
    results, fake = ask(site, ALL_CALLS, question="Show me every rate and every breakdown.")
    assert len(results) == len(ALL_CALLS) and not any(err for err, _ in results), results
    found = WORLD_SECRETS.findall(json.dumps([r for _, r in results]).upper())
    assert not found, found
    sent = fake.seen().upper()
    for secret in ("PATIENT0", "PATIENT2", "TWICE", "TINA", "CB0000", ANN, BOB, GROUP, "2026-03-02", "2026-03-24", "2026-05-01"):
        assert secret not in sent, secret


def test_nothing_about_a_patient_reaches_the_model_from_the_patient_store(tmp_path, monkeypatch):
    """tests/test_features.py's six patients (a policy holder and a dependent, a Social Security number as a member number,
    a name a spreadsheet would run as a formula): every view of both tools, the rate book built, and not one of them."""
    from remitwatch import ratebook
    from remitwatch.store import Store
    from tests.test_features import NPI, PATIENT_SECRETS, patient_store
    patient_store(tmp_path)
    db = str(tmp_path / "s.sqlite")
    store = Store(db)
    ratebook.refresh(store.conn, log=lambda *a: None)
    store.close()
    site = _host(monkeypatch, db, tmp_path, "server")
    calls = ALL_CALLS + [("rates", {"codes": ["99214"], "payer": "anthem"}), ("breakdown", {"by": "carc", "family": "denial", "status": "all"})]
    results, fake = ask(site, calls, question="Every figure, please.")
    assert not any(err for err, _ in results), results
    assert results[0][1]["rows"] and results[-2][1]["answers"][0]["paid_lines"] == 25
    assert not re.search(r"\d{4}-\d\d-\d\d", json.dumps([r for _, r in results]))
    sent = fake.seen().upper()
    for secret in PATIENT_SECRETS + ("SAMPLE", "CB0000", "M0000", "PC30", NPI, "2026-04-01", "2026-04-15"):
        assert secret not in sent, secret


# ------------------------------------------------------------------------------------------------------- what is wrong
BAD = [("rates", {"view": "everything"}), ("rates", {"codes": ["99213; DROP TABLE"]}), ("rates", {"codes": [str(99200 + i) for i in range(21)]}),
       ("rates", {"view": "contracts_table", "codes": ["11104"]}), ("rates", {"view": "contracts_table", "tier": "doctor"}),
       ("rates", {"view": "contracts_table", "year": "25"}), ("rates", {"view": "vs_medicare", "codes": ["99213"]}),
       ("rates", {"view": "your_fees", "plan": "PPO"}), ("rates", {"payer": "x" * 81}), ("rates", {"payer": "line\nbreak"}),
       ("breakdown", {"view": "everything"}), ("breakdown", {"by": "patient"}), ("breakdown", {"by": "payer", "then_by": "payer"}),
       ("breakdown", {"family": "fees"}), ("breakdown", {"status": "open,lost"}), ("breakdown", {"year": "last year"}),
       ("breakdown", {"month_from": "2026-13"}), ("breakdown", {"code": "99213,99214"}), ("breakdown", {"signal": "denied auth!"}),
       ("breakdown", {"provider": "Nobody Atall"}), ("breakdown", {"payer": "Nowhere Mutual"}), ("breakdown", {"payer": "a"}),
       ("breakdown", {"top": "many"}), ("breakdown", {"view": "overview", "payer": "Anthem / BCBS"}),
       ("breakdown", {"view": "payers", "status": "all"}), ("breakdown", {"view": "trends", "by": "provider"}),
       ("breakdown", {"view": "trends", "category": "info"}), ("breakdown", {"view": "causes", "year": "2026"}),
       ("breakdown", {"unknown": 1}),
       # a list or an object where a word goes (the review of 7 Dec 2026: `x in dict` raised TypeError, a 502)
       ("rates", {"view": ["code_rates"]}), ("rates", {"view": {"x": 1}}), ("rates", {"view": "contracts_table", "tier": ["physician"]}),
       ("breakdown", {"view": ["breakdown"]}), ("breakdown", {"family": ["denial"]}), ("breakdown", {"by": ["payer"]}),
       ("breakdown", {"then_by": {"a": 1}}), ("breakdown", {"status": ["open"]}), ("breakdown", {"view": "overview", "status": ["open"]})]


@pytest.mark.parametrize("call", BAD)
def test_a_bad_input_is_told_to_the_model_never_a_500(server, call):
    (err, got), = ask(server, [call])[0]
    assert err is True and got["error"] and "Traceback" not in got["error"], (call, got)


def test_a_list_or_an_object_for_any_input_of_any_view_is_told_in_words(server):
    """The schema says a string, but the model can send a list or an object: every input of every view, given one, is
    answered or told to the model in words, never an exception that fails the whole question."""
    for tool, takes in zip(AR.TOOLS, (AR.RATES_TAKES, AR.BREAKDOWN_TAKES)):
        for base in [{}] + [{"view": v} for v in takes]:
            for prop in tool["input_schema"]["properties"]:
                for odd in (["x"], {"a": 1}):
                    out, err = run(server, tool["name"], dict(base, **{prop: odd}))
                    assert not err or (out["error"] and "Traceback" not in out["error"]), (tool["name"], base, prop, out)


def test_an_input_a_view_does_not_take_is_named_never_dropped():
    """A payer given to the Overview, which counts every payer, would read as that payer's figure: it is refused in words."""
    from remitwatch.api_chat import ToolError
    with pytest.raises(ToolError) as e:
        AR.tool_breakdown({"view": "overview", "payer": "Anthem / BCBS", "top": 5}, {"files": []})
    assert str(e.value) == "The overview view does not take payer, top; it takes status, year."
    with pytest.raises(ToolError) as e:
        AR.tool_rates({"view": "vs_medicare", "codes": ["99213"], "accounted": True}, {"files": []})
    assert str(e.value) == "The vs_medicare view does not take accounted, codes; it takes payer."


BARE_CALLS = ([("rates", {"view": v}) for v in AR.RATES_TAKES] + [("rates", {"view": "contracts_table", "year": "2025"})]
              + [("breakdown", {"view": v}) for v in AR.BREAKDOWN_TAKES] + [("breakdown", {"by": "provider", "status": "all"})])
# the views that read the analysis's own tables, which a store before its first analysis does not hold yet
NEED_ANALYSIS = [("rates", {"view": "contracts_table", "year": "2025"}), ("breakdown", {"view": "breakdown"}),
                 ("breakdown", {"view": "overview"}), ("breakdown", {"view": "payers"}), ("breakdown", {"view": "trends"}),
                 ("breakdown", {"by": "provider", "status": "all"})]


@pytest.mark.parametrize("kind", ["server", "serverless"])
def test_a_store_before_its_first_analysis_is_said_in_words_never_a_failed_question(tmp_path, monkeypatch, kind):
    """Before the first analysis a server's store file holds no table yet, and a serverless host starts from its empty
    dashboard copy. Every view answers as the pages do: one that reads the analysis's tables says in words that nothing is
    analysed yet (the review of 7 Dec 2026: sqlite3.OperationalError escaped run_tool, and the question failed with a
    502), the rest give their own words or empty figures."""
    from remitwatch.api_chat import NOT_ANALYSED
    site = _host(monkeypatch, str(tmp_path / "bare.sqlite"), tmp_path, kind, bare=True)
    for name, args in BARE_CALLS:
        out, err = run(site, name, args)
        assert not err or out["error"] == NOT_ANALYSED, (name, args, out)
        if kind == "server" and (name, args) in NEED_ANALYSIS:
            assert err and out["error"] == NOT_ANALYSED, (name, args, out)
    results, _fake = ask(site, BARE_CALLS)          # the question is answered (ask holds it to a 200)
    assert len(results) == len(BARE_CALLS)


def test_a_site_with_nothing_analysed_says_so_and_never_fails(tmp_path, monkeypatch):
    db = str(tmp_path / "empty.sqlite")
    site = _host(monkeypatch, db, tmp_path, "server")
    assert ok(site, "rates", {})["message"] == AR.RATES_NOT_YET
    table = ok(site, "rates", {"view": "contracts_table"})
    assert table["payers"] == [] and table["message"] == AR.LEVERS_NONE
    assert ok(site, "rates", {"view": "vs_medicare"})["message"] == AR.LEVERS_NONE
    assert ok(site, "rates", {"view": "your_fees"})["message"] == AR.FEES_NONE
    assert ok(site, "breakdown", {"view": "causes"})["causes"] == []
    assert ok(site, "breakdown", {})["rows"] == [] and ok(site, "breakdown", {"view": "payers"})["by_payer"] == []
    assert {t["dollars"] for t in ok(site, "breakdown", {"view": "overview"})["tiles"]} == {0.0}
    assert ok(site, "breakdown", {"view": "trends"})["rows"] == []


# ---------------------------------------------------------------- as the pages draw them (the review of 8 Dec 2026)
def test_trends_by_finding_type_for_one_payer_is_refused_in_words(site):
    """GET /api/trends by finding type counts every payer together (its rows' grp is the finding type): the trends view
    took a payer with by=signal and kept the rows whose grp was that payer, which none is, and answered no rows and no
    words, read as "this payer has no findings". Refused in words naming what to ask instead."""
    by_payer = ok(site, "breakdown", {"view": "trends", "by": "payer", "payer": "anthem"})
    assert by_payer["rows"] and by_payer["filters"]["payer"] == "Anthem / BCBS", by_payer
    got, err = run(site, "breakdown", {"view": "trends", "by": "signal", "payer": "anthem"})
    assert err is True and "every payer together" in got["error"] and "by signal" in got["error"], got
    assert ok(site, "breakdown", {"view": "trends", "by": "signal"})["rows"]


def test_a_payers_share_of_medicare_is_the_pages_whole_percent(site):
    """The Contracts table and Bigger wins' "Raise the rates" draw a payer's share of Medicare as a whole percent
    (desk.js Math.round(x.pct*100)); Ask gave tenths, so it said 105.6% where the page says 106%."""
    year = get(site, "/api/brief")["contracts"]["year"]
    page = get(site, "/api/rates/matrix", headers=OWNER, year=year, tier="physician")
    drawn = {(p["payer_group"], c): half_up(100 * x["pct"]) for p in page["payers"] for c, x in p["codes"].items() if x.get("pct") is not None}
    got = ok(site, "rates", {"view": "contracts_table"})
    told = {(p["payer"], c): x["share_of_medicare_pct"] for p in got["payers"] for c, x in p["codes"].items()
            if x["share_of_medicare_pct"] is not None}
    assert told == drawn and drawn, (told, drawn)
    assert {(BP, "99213"): 106}.items() <= told.items()
    brief = get(site, "/api/brief")
    want = [(p["payer_group"], half_up(100 * p["pct_of_medicare"]),
             None if p["visit_pct_of_medicare"] is None else half_up(100 * p["visit_pct_of_medicare"])) for p in brief["contracts"]["payers"]]
    lev = ok(site, "rates", {"view": "vs_medicare"})
    assert [(p["payer"], p["all_office_services_pct_of_medicare"], p["office_visits_pct_of_medicare"]) for p in lev["payers"]] == want
