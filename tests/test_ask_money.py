"""Ask's money tools (remitwatch/ask_money.py): payments (the Fees & takebacks tab and the payments behind it) and policy
(the Write-off policy page and the money EMA wrote off with no decision). Each tool's figures are the page route's own,
read through the route on the same invented store, on the server's store and on the serverless dashboard copy; nothing
patient-level reaches the model (no patient name, member id, record number, claim id, takeback reference, check or trace
number, or note a person typed), and a day goes out as its month or as days from today; a bad input is told to the model,
never a 500, and so is a site before its first analysis; a payer's, a reason's or a month's money given up is its own;
the pages ask for no
owner's password, and neither do the tools; the words are the pages' own. Two invented worlds, each built once: 835s with
payment fees, takebacks, MIPS and the 2% reduction (built here), and EMA's reports with write-offs (tests/test_ema_pages2's
world) with a decision, hidden reasons and a few invented policy rows. The model is a scripted stand-in: no call leaves
the test."""
from __future__ import annotations

import datetime as dt
import json
import re
import shutil
import sqlite3
import types
from pathlib import Path
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from remitwatch import api_chat, ask_money, cloud, ema_checks as ec, ema_reports as er, runtime, selfcheck
from remitwatch.detect import Detector
from remitwatch.state import LocalState
from remitwatch.store import Store
from tests import ema_fixtures as F
from tests.test_chat import FakeClient, text, tool_results, tool_use
from tests.test_features import NPI, svc
from tests.test_remitwatch import remit

XHR = {"X-Requested-With": "remitwatch"}
OWNER_PW = "owner-invented-password-for-tests-42"
T = dt.date.fromisoformat(runtime.practice_today())
STATIC = Path(__file__).resolve().parent.parent / "remitwatch" / "static"
HOSTS = ("server", "serverless")
TB = "/api/findings?signal=TAKEBACK&status=open,in_progress&live=1"            # desk.js feesDesk's tb
# notes a person typed: kept by the app, never sent to the model
TAKEBACK_NOTE = "TYPED-NOTE-WREN called the payer"
HIDE_NOTE = "TYPED-NOTE-ZEBRA this payer never pays"
CODE_NOTE = "TYPED-NOTE-OTTER never pursued"
DECIDER = "Biller Rowan"                                                       # a staff name the page shows: Ask may give it


def ago(n: int) -> dt.date:
    return T - dt.timedelta(days=n)


def x12(d: dt.date) -> str:
    return d.strftime("%Y%m%d")


def d(cents) -> float:
    return round((cents or 0) / 100, 2)


def _env(mp) -> None:
    mp.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    mp.setenv("REMITWATCH_MODE", "server")
    mp.setenv("REMITWATCH_EMA_STRICT", "1")
    for k in ("VERCEL", "VERCEL_ENV", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_CLAIM_URL", "REMITWATCH_EMA_PAYER_ALIASES",
              "REMITWATCH_EMA_LEDGER", "REMITWATCH_EMA_REPORT_KEEP", "REMITWATCH_EMA_CLOSES", "REMITWATCH_STATE_DIR",
              "DROPBOX_APP_KEY", "DROPBOX_APP_SECRET", "DROPBOX_REFRESH_TOKEN", "CRON_SECRET", "REMITWATCH_CHAT",
              "REMITWATCH_CHAT_MODEL", "REMITWATCH_CHAT_EFFORT"):
        mp.delenv(k, raising=False)


def _api_on(mp, db: str):
    import remitwatch.api as api
    api.ensure_server_schema(db)
    mp.setattr(api, "DB_PATH", db)
    mp.setattr(api, "PASSWORD", "")
    mp.setattr(api, "OWNER_PASSWORD", "")
    mp.setattr(api, "SHOW_PHI", False)
    mp.setattr(api, "_FAILED", {})
    return api, TestClient(api.app)


def _copy_for_serverless(root: Path, db: str) -> str:
    """The dashboard's copy of the store, built as the run builds it (cloud.save_serving) into a state folder."""
    state = root / "state"
    conn = sqlite3.connect(db)
    try:
        cloud.save_serving(LocalState(str(state)), conn)
    finally:
        conn.close()
    return str(state)


def _store_secrets(db: str) -> set[str]:
    """Every claim id and takeback reference the store holds, which may never reach the model, and every day of one claim
    (service, payment, filing and dispute-by days), which goes out as its month or as days from today: the tools' one form
    for a date (with today's date in Ask's instructions that tells the date, which the pages show too)."""
    conn = sqlite3.connect(db)
    try:
        out = set()
        have = {r[1] for r in conn.execute("PRAGMA table_info(findings)")}
        days = [c for c in ("service_date", "payment_date", "appeal_deadline", "legal_deadline", "closes_on", "written_off_on") if c in have]
        for row in conn.execute(f"SELECT {', '.join(days)} FROM findings"):
            out |= {str(v)[:10] for v in row if v and re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", str(v))}
        out |= {r[0] for r in conn.execute("SELECT DISTINCT patient_control_number FROM claims WHERE patient_control_number IS NOT NULL")}
        out |= {r[0] for r in conn.execute("SELECT DISTINCT reference FROM plb WHERE reference IS NOT NULL AND reason_code = 'WO'")}
        out |= {r[0] for r in conn.execute("SELECT DISTINCT trace_number FROM transactions WHERE trace_number IS NOT NULL")}
        for (sd,) in conn.execute("SELECT DISTINCT service_date FROM lines WHERE service_date IS NOT NULL"):
            out.add(str(sd)[:10])
        for (pd,) in conn.execute("SELECT DISTINCT payment_date FROM transactions WHERE payment_date IS NOT NULL"):
            out.add(str(pd)[:10])
        return {s for s in out if s and s != T.isoformat()}
    finally:
        conn.close()


# ------------------------------------------------------------------------------------------------ the payments world
FIRST = ("HAZELNUT", "IRISWOOD", "JADESTONE", "KALEFIELD", "LIMEGROVE", "MYRTLEDALE", "NUTMEGRIDGE")
PAY_SECRETS = ["QUINCE", *FIRST, "MQ700000", "QZ0000", "TRACE0000", TAKEBACK_NOTE, "TYPED-NOTE"]


def _visit(n: int, dos: dt.date, cas: str = "CAS*CO*45*60.00~") -> str:
    """One invented claim of one invented patient, paid $90 for 99213."""
    return (f"CLP*QZ{n:07d}C017*1*150.00*90.00*0.00*12*PQ{n}*11~NM1*QC*1*QUINCE*{FIRST[n - 1]}****MI*MQ{7000000 + n}~"
            f"NM1*82*2*TEST PROVIDER*****XX*{NPI}~REF*CE*PPO~DTM*232*{x12(dos)}~" + svc("99213", "150.00", "90.00", "90.00", cas, dos=x12(dos)))


def _build_payments(root: Path) -> str:
    """Two payers (so the remittances reach the newest payment's day). ANTHEM: Zelis fees 10, 70 and 480 days ago (the
    first in the month still being paid, the last before the 12 months), $12,500 paid 10 days ago, and takebacks of
    $5,200 70 days ago and $820 200 days ago. MEDICARE TEST: an origination fee 45 days ago (asked about), takebacks of
    $650 45 days ago and $900 300 days ago (its window to dispute closed), the 2% reduction on a visit 60 days ago and a
    MIPS adjustment on one 420 days ago. Each takeback's reference names an invented claim, as a payer's recoupment does."""
    files = []

    def put(claim: str, paid: dt.date, payer="ANTHEM", payer_id="ANTHM", plb="", bpr="100.00"):
        n = len(files) + 1
        p = root / f"r{n:03d}.RMT"
        p.write_bytes(remit(claim, bpr, payer=payer, payer_id=payer_id, seg_count=99, isa_ctrl=f"{n:09d}", plb=plb, pay_date=x12(paid)))
        files.append(str(p))
    pl = "PLB*1777777772*20261231*"
    put(_visit(1, ago(30)), ago(10), plb=pl + "CS:ZELIS TRANSACTION FEE*3.50~", bpr="12500.00")
    put(_visit(2, ago(60), "CAS*CO*45*57.60~CAS*CO*253*2.40~"), ago(45), "MEDICARE TEST", "MCARE",
        pl + "WO:QZ0000777C017*650.00*AH:ORIGINATION FEE*1.25~")
    put(_visit(3, ago(420), "CAS*CO*45*58.80~CAS*CO*144*1.20~"), ago(400), "MEDICARE TEST", "MCARE")
    put(_visit(4, ago(80)), ago(70), plb=pl + "WO:QZ0000778C017*5200.00*CS:ZELIS TRANSACTION FEE*4.10~")
    put(_visit(5, ago(220)), ago(200), plb=pl + "WO:QZ0000779C017*820.00~")
    put(_visit(6, ago(320)), ago(300), "MEDICARE TEST", "MCARE", pl + "WO:QZ0000780C017*900.00~")
    put(_visit(7, ago(500)), ago(480), plb=pl + "CS:ZELIS TRANSACTION FEE*2.00*L6:INTEREST*-0.75~")
    db = str(root / "pay.sqlite")
    store = Store(db)
    assert store.ingest_835_paths(files)["errors"] == 0
    Detector(store, run_id="ask-money", today=T.isoformat()).run()
    store.close()
    return db


@pytest.fixture(scope="module")
def pay_world(tmp_path_factory):
    """Built once for the module, then people's work through the pages: Mark asked on one payer's fees, and one takeback
    Started with a note. Every test only reads it."""
    root = tmp_path_factory.mktemp("pay")
    with pytest.MonkeyPatch.context() as mp:
        _env(mp)
        db = _build_payments(root)
        _api, c = _api_on(mp, db)
        fp = c.get("/api/fees/payers").json()
        med = next(p for p in fp["payers"] if p["payer_name"] == "MEDICARE TEST")
        assert c.post("/api/findings/bulk-status", json={"ids": med["ids"], "status": "appealed"}, headers=XHR).status_code == 200
        small = next(r for r in c.get(TB + "&limit=50").json()["items"] if r["shortfall_cents"] == 82000)
        r = c.post(f"/api/findings/{small['finding_id']}/status", json={"status": "in_progress", "notes": TAKEBACK_NOTE}, headers=XHR)
        assert r.status_code == 200, r.text
        state = _copy_for_serverless(root, db)
    return types.SimpleNamespace(db=db, state=state, secrets=sorted(set(PAY_SECRETS) | _store_secrets(db)))


# -------------------------------------------------------------------------------------------------- the policy world
C7_ID = "c7a1c7a1c7a1c7a1c7a1c7a1"           # an invented EMA_DENIAL_AS_CONTRACTUAL item
STAFF_ID = "5af75af75af75af75af75af7"        # an invented item a person wrote off in EMA
RT_ID = "776007760077600776007760"           # an invented open denial on 77600, which the owner's rule lets go
POLICY_SECRETS = sorted({*F.SECRET_STRINGS, *F.SECRET_DATES, "TESTPATIENT", "MEMBER000001", "TSTMRN", "ZZ00T", "88000000",
                         "9000000", "PAPER-", "777000555", "ema.test", HIDE_NOTE, CODE_NOTE, "TYPED-NOTE"})


def _insert(conn: sqlite3.Connection, row: dict) -> None:
    have = {r[1] for r in conn.execute("PRAGMA table_info(findings)")}
    row = {k: v for k, v in row.items() if k in have}
    conn.execute(f"INSERT INTO findings ({','.join(row)}) VALUES ({','.join('?' * len(row))})", tuple(row.values()))


@pytest.fixture(scope="module")
def policy_world(tmp_path_factory):
    """tests/test_ema_pages2's invented practice (EMA's reports read by the real readers, the ledger, the Detector: two
    denials EMA wrote off the day they posted), with what the run and people add: the self-check's count of money given
    up (stored as the run stores it), a code a payer almost never pays (meta ema:payer_policy, as the run folds it), a
    reason EMA posts as contractual and a staff write-off (invented items in the run's shape); then through the pages a
    decision on a pattern, a reason hidden for a payer with a note, and the owner's code rule for 77600."""
    from tests import test_ema_pages2 as P2
    root = tmp_path_factory.mktemp("policy")
    with pytest.MonkeyPatch.context() as mp:
        _env(mp)
        ec._LAST_POST.clear()
        db = P2.build(str(root / "world"), fresh=True)
        conn = sqlite3.connect(db)
        try:
            selfcheck.given_up(conn)
            conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:payer_policy', ?)", (json.dumps({"patterns": {
                "Anthem / BCBS|17110||payer_policy": {"group": "Anthem / BCBS", "code": "17110", "paid": 1, "answered": 40,
                                                      "n": 0, "cents": 0}}}),))
            _insert(conn, {"finding_id": C7_ID, "signal": "EMA_DENIAL_AS_CONTRACTUAL", "category": "contract", "severity": "medium",
                           "actionable": "review", "title": "Anthem / BCBS: CO-97 denials posted as contractual", "payer_group": "Anthem / BCBS",
                           "payer_name": "Anthem / BCBS", "carc": "97", "status": "open", "stale": 0, "year": str(T.year),
                           "evidence": json.dumps({"reason": "CO-97", "year": str(T.year), "written_off_cents": 30000, "lines": 4,
                                                   "top_codes": [["99213", 3], ["11102", 1]], "inside_window_cents": 12000})})
            _insert(conn, {"finding_id": STAFF_ID, "signal": "DENIED_AUTH", "category": "denial", "severity": "medium", "actionable": "appeal",
                           "title": "Staff write-off", "payer_group": "Anthem / BCBS", "payer_name": "BLUE CROSS TEST", "carc": "45",
                           "procedure_code": "99212", "shortfall_cents": 4500, "status": "open", "stale": 0, "state_rule": "staff_writeoff",
                           "work_state": "accepted", "closes_on": (T + dt.timedelta(days=40)).isoformat()})
            _insert(conn, {"finding_id": RT_ID, "signal": "DENIED_MEDICAL_NECESSITY", "category": "denial", "severity": "medium",
                           "actionable": "appeal", "title": "77600 denied", "payer_group": "Anthem / BCBS", "payer_name": "BLUE CROSS TEST",
                           "procedure_code": "77600", "billed_code": "77600", "line_key": "ask-money-line-77600", "carc": "50",
                           "shortfall_cents": 25000, "status": "open", "stale": 0, "work_state": "work_now",
                           "appeal_deadline": (T + dt.timedelta(days=60)).isoformat(), "closes_on": (T + dt.timedelta(days=60)).isoformat()})
            conn.commit()
        finally:
            conn.close()
        _api, c = _api_on(mp, db)
        pats = c.get("/api/ema/policy").json()["patterns"]
        auth = next(p for p in pats if p["kind"] == "write_off" and p["reason"] == "CO-197")
        r = c.post("/api/ema/policy", json={"pattern": auth["pattern"], "decision": "accept", "name": DECIDER}, headers=XHR)
        assert r.status_code == 200, r.text
        n = c.get("/api/hide/preview", params={"payer_group": "Anthem / BCBS", "signal": "DENIED_MISSING_INFO"}).json()["n"]
        assert n == 1
        r = c.post("/api/hide", json={"payer_group": "Anthem / BCBS", "signal": "DENIED_MISSING_INFO", "note": HIDE_NOTE, "confirm": n},
                   headers=XHR)
        assert r.status_code == 200, r.text
        n = c.get("/api/hide/preview", params={"payer_group": "*", "code": "77600"}).json()["n"]
        assert n == 1
        r = c.post("/api/hide", json={"payer_group": "*", "code": "77600", "note": CODE_NOTE, "confirm": n}, headers=XHR)
        assert r.status_code == 200, r.text
        state = _copy_for_serverless(root, db)
    return types.SimpleNamespace(db=db, state=state, secrets=sorted(set(POLICY_SECRETS) | _store_secrets(db)))


# ------------------------------------------------------------------------------------------------------- the two hosts
def _serve(monkeypatch, world, host: str, tmp_path):
    """The API and Ask on one world: a server reading the store, or a serverless host reading the dashboard's copy of it
    through a fresh ServingCopy; the money tools registered as api_chat._plug registers a tool module."""
    _env(monkeypatch)
    api, _c = _api_on(monkeypatch, world.db)
    mine = {t["name"] for t in ask_money.TOOLS}
    monkeypatch.setattr(api_chat, "TOOLS", [t for t in api_chat.TOOLS if t["name"] not in mine] + ask_money.TOOLS)
    monkeypatch.setattr(api_chat, "RUN", dict(api_chat.RUN, **ask_money.RUN))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    monkeypatch.setenv("REMITWATCH_TMP", str(tmp_path / "scratch"))
    if host == "serverless":
        monkeypatch.setenv("REMITWATCH_STATE_DIR", world.state)
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    c = TestClient(api.app)

    def run(name: str, args: dict) -> dict:
        out, err = api_chat.run_tool(name, args, {"files": []})
        assert not err, out
        return out

    def ask(calls: list, headers: dict | None = None):
        fake = FakeClient([([tool_use(n, a, f"t{i}") for i, (n, a) in enumerate(calls)], "tool_use"), ([text("Here.")], "end_turn")])
        monkeypatch.setattr(api_chat, "_client", lambda: fake)
        r = c.post("/api/chat", json={"messages": [{"role": "user", "text": "What about our payments?"}]}, headers=dict(XHR, **(headers or {})))
        return r, fake
    return types.SimpleNamespace(c=c, run=run, ask=ask, api=api, host=host, world=world)


@pytest.fixture(params=HOSTS)
def pay_site(request, pay_world, monkeypatch, tmp_path):
    return _serve(monkeypatch, pay_world, request.param, tmp_path)


@pytest.fixture(params=HOSTS)
def policy_site(request, policy_world, monkeypatch, tmp_path):
    return _serve(monkeypatch, policy_world, request.param, tmp_path)


# ------------------------------------------------------------------------------------------- payments: the routes' figures
def test_payment_fees_are_the_fees_tabs_own_figures(pay_site):
    page = pay_site.c.get("/api/fees/payers").json()
    got = pay_site.run("payments", {"view": "fees", "limit": 25})
    assert got["last_12_full_months"] == {"from": page["from"], "to": page["to"]}
    h = page["history"]
    assert got["what_vendors_took"] == {"dollars_last_12_full_months": d(h["cents12"]), "payers_last_12_full_months": h["payers12"],
                                        "dollars_since_first_fee": d(h["cents"]), "first_fee_month": h["since"]}
    assert got["still_to_ask"] == {"payers_still_charging": page["payers12"], "dollars_last_12_full_months": d(page["cents12"]),
                                   "dollars_since_first_fee": d(page["cents"]),
                                   "more_payers_with_no_fee_in_that_time": len(page["payers"]) - page["payers12"]}

    def page_row(p):
        return p["payer_name"], p["payer_group"], d(p["cents12"]), d(p["cents"]), p["months"], p["first_month"], p["last_month"], p["vendors"]

    def tool_row(r):
        return (r["payer"], r["payer_group"], r["dollars_last_12_full_months"], r["dollars_since_first_fee"], r["months_with_a_fee"],
                r["first_fee_month"], r["last_fee_month"], r["vendors"])
    assert [tool_row(r) for r in got["payers"]] == [page_row(p) for p in page["payers"]]
    assert [tool_row(r) for r in got["asked"]["rows"]] == [page_row(p) for p in page["asked"]]
    assert got["asked"]["payers"] == len(page["asked"]) and got["asked"]["dollars_last_12_full_months"] == d(sum(p["cents12"] for p in page["asked"]))
    # the invented world: ANTHEM's three Zelis fees ($9.60, one in the 12 months), MEDICARE TEST's origination fee asked today
    (anthem,), (medicare,) = got["payers"], got["asked"]["rows"]
    assert (anthem["payer"], anthem["dollars_since_first_fee"], anthem["dollars_last_12_full_months"], anthem["vendors"]) == ("ANTHEM", 9.6, 4.1, ["Zelis"])
    assert (medicare["payer"], medicare["dollars_since_first_fee"], medicare["asked_days_ago"]) == ("MEDICARE TEST", 1.25, 0)
    assert got["what_vendors_took"]["dollars_since_first_fee"] == 10.85
    # a payer named in part keeps the tab's totals and lists the payers that match
    one = pay_site.run("payments", {"view": "fees", "payer": "medicare"})
    assert one["payers"] == [] and [r["payer"] for r in one["asked"]["rows"]] == ["MEDICARE TEST"]
    assert one["what_vendors_took"] == got["what_vendors_took"] and one["payer_filter"]


def test_takebacks_are_the_fees_tabs_own_counts_and_list(pay_site):
    """What the tab asks the site for (desk.js feesDesk) is what the tool counts and lists: the takebacks to check (the
    Worklist's Work now and follow-ups due, whatever their age), every one open or started, and those of $5,000 or more."""
    c, run = pay_site.c, pay_site.run
    todo = "/api/findings?signal=TAKEBACK&status=all&state=todo&live=1"
    now, tb_all = c.get(todo + "&limit=1").json(), c.get(TB + "&limit=1").json()
    big = c.get(TB + "&min=5000&limit=1").json()
    open_now, open_all = c.get(todo + "&deadline=valid&limit=1").json(), c.get(TB + "&deadline=valid&limit=1").json()
    desk = c.get("/api/desk?category=fees&signal=TAKEBACK&status=all&state=todo&tiles=0").json()
    top = desk["scope"]["kinds"][0]["piles"][0]
    got = run("payments", {"view": "takebacks"})
    assert got["to_check"] == {"items": now["total"], "dollars": d(now["shortfall_cents"]),
                               "still_disputable": {"items": open_now["total"], "dollars": d(open_now["shortfall_cents"])}}
    assert got["all"] == {"items": tb_all["total"], "dollars": d(tb_all["shortfall_cents"]),
                          "still_disputable": {"items": open_all["total"], "dollars": d(open_all["shortfall_cents"])},
                          "at_5000_or_more": {"items": big["total"], "dollars": d(big["shortfall_cents"])}}
    assert got["most_to_check"] == {"payer": top["payer"], "items": top["n"], "dollars": d(top["cents"])}
    # the invented world: four in all, $7,570, one of $5,000 or more. The $900 one's window closed, so it is on no list of work;
    # the $820 one, 200 days old, is still to check, which the list of the last 90 days left out
    assert (got["to_check"]["items"], got["to_check"]["dollars"]) == (3, 6670.0)
    assert (got["all"]["items"], got["all"]["dollars"], got["all"]["at_5000_or_more"]["items"]) == (4, 7570.0, 1)
    assert got["all"]["still_disputable"] == {"items": 3, "dollars": 6670.0}
    # the list as the tab draws it: newest taken first, the month taken, the dollars, the days left to dispute, the status
    for which, url in (("to_check", todo), ("all", TB)):
        listed = c.get(url + "&sort=paid&limit=10").json()
        mine = run("payments", {"view": "takebacks", "takebacks": which})
        want = [(r["payer_group"], r["payment_date"][:7], d(r["shortfall_cents"]),
                 (dt.date.fromisoformat(r["appeal_deadline"][:10]) - T).days, {"open": "To do", "in_progress": "Started"}[r["status"]])
                for r in listed["items"]]
        assert [(r["payer"], r["month_taken"], r["dollars"], r["days_left_to_dispute"], r["status"]) for r in mine["rows"]] == want
        assert mine["shown"] == len(want) and mine["left_out"] == listed["total"] - len(want)
    assert [r["dollars"] for r in run("payments", {"view": "takebacks"})["rows"]] == [650.0, 5200.0, 820.0], "the list the tab opens on"
    every = run("payments", {"view": "takebacks", "takebacks": "all"})
    assert [r["dollars"] for r in every["rows"]] == [650.0, 5200.0, 820.0, 900.0] and every["list"] == "All takebacks"
    assert [r["status"] for r in every["rows"]] == ["To do", "To do", "Started", "To do"]
    assert every["rows"][3]["days_left_to_dispute"] < 0 <= every["rows"][2]["days_left_to_dispute"]
    assert not any("days_left_to_send_a_claim" in r for r in every["rows"]), "neither payer takes a claim once the dispute has closed"
    for bad in ("last_90_days", 7):
        out, err = api_chat.run_tool("payments", {"view": "takebacks", "takebacks": bad}, {"files": []})
        assert err and "to_check or all" in str(out), out
    # cut to the rows asked for, with the rest counted; one payer group, named in part, as the route filters by it
    cut = run("payments", {"view": "takebacks", "takebacks": "all", "limit": 1})
    assert (cut["shown"], cut["left_out"]) == (1, 3)
    anthem = run("payments", {"view": "takebacks", "takebacks": "all", "payer": "anthem"})
    group = anthem["payer"]
    want = c.get(TB + "&sort=paid&limit=10&payer=" + quote(group, safe="")).json()
    assert [r["dollars"] for r in anthem["rows"]] == [d(r["shortfall_cents"]) for r in want["items"]] == [5200.0, 820.0]
    assert anthem["all"]["items"] == want["total"] == 2


def test_insurer_payments_by_month_and_by_payer_and_year_are_the_volume_routes(pay_site):
    vol = pay_site.c.get("/api/volume").json()
    got = pay_site.run("payments", {"view": "payments_by_month"})
    newest_first = vol["by_month"][::-1]
    assert [(m["month"], m["remittances"], m["insurer_dollars"]) for m in got["months"]] == \
        [(r["month"], r["remits"], d(r["paid_cents"])) for r in newest_first][:ask_money.MONTHS_SHOWN]
    assert [(r["payer"], r["year"], r["remittances"], r["insurer_dollars"]) for r in got["by_payer_and_year"]] == \
        [(r["payer_name"], r["year"], r["remits"], d(r["paid_cents"])) for r in vol["by_payer_year"]][:ask_money.MAX_LIST]
    assert got["by_payer_and_year"] and got["by_payer_and_year"][0]["payer"] == "ANTHEM"           # the $12,500 remittance's year
    assert "patient payments are not in it" in got["words"]
    # a span of months: the months in it, newest first; the payer-years of its years
    lo, hi = ago(75).strftime("%Y-%m"), ago(5).strftime("%Y-%m")
    span = pay_site.run("payments", {"view": "payments_by_month", "from": hi, "to": lo})           # given backwards: put in order
    assert [m["month"] for m in span["months"]] == [r["month"] for r in newest_first if lo <= r["month"] <= hi]
    # one payer: its years only; the months are every payer's together on the route, so they are not given under its name
    anthem = pay_site.run("payments", {"view": "payments_by_month", "payer": "anthem"})
    assert "months" not in anthem and "never one payer" in anthem["payer_note"]
    # and how to have one payer's months: the query the note gives runs as it stands, and adds up to the payer's years
    by_month = pay_site.run("query", {"sql": anthem["payer_note"].split("is a query: ")[1].replace("the payer", "anthem")})
    assert by_month["columns"] == ["month", "cents"] and len(by_month["rows"]) > 1
    assert sum(cents for _month, cents in by_month["rows"]) == pay_site.api.rows(
        "SELECT SUM(payment_amount_cents) AS cents FROM transactions WHERE superseded = 0 AND payer_name = 'ANTHEM'")[0]["cents"]
    assert [r["payer"] for r in anthem["by_payer_and_year"]] == [r["payer_name"] for r in vol["by_payer_year"] if r["payer_name"] == "ANTHEM"]
    nobody = pay_site.run("payments", {"view": "payments_by_month", "payer": "nobody here"})
    assert nobody["by_payer_and_year"] == [] and "No payer-year" in nobody["payer_note"]


def test_one_payers_months_leave_out_an_older_version_of_a_payment(pay_world, monkeypatch, tmp_path):
    """The query the note gives, on a store that holds an older version of one of the payer's payments: its money once."""
    db = str(tmp_path / "again.sqlite")
    shutil.copyfile(pay_world.db, db)
    with sqlite3.connect(db) as conn:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(transactions)")]
        old = dict(zip(cols, conn.execute("SELECT * FROM transactions WHERE payer_name='ANTHEM' ORDER BY payment_date DESC LIMIT 1").fetchone()))
        before = conn.execute("SELECT SUM(payment_amount_cents) FROM transactions WHERE payer_name='ANTHEM'").fetchone()[0]
        old.update(transaction_key="an-older-version", superseded=1)
        conn.execute(f"INSERT INTO transactions ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", tuple(old[c] for c in cols))
    conn.close()
    site = _serve(monkeypatch, types.SimpleNamespace(db=db, state=pay_world.state), "server", tmp_path)
    note = site.run("payments", {"view": "payments_by_month", "payer": "anthem"})["payer_note"]
    got = site.run("query", {"sql": note.split("is a query: ")[1].replace("the payer", "anthem")})
    assert sum(cents for _month, cents in got["rows"]) == before


def test_a_payer_that_has_no_fee_or_takeback_is_an_answer(pay_site):
    """Asked for one payer's takebacks where it has none, the tool said it failed, and the answer said it could not be looked up."""
    fees = pay_site.run("payments", {"view": "fees", "payer": "no payer by this name"})
    assert fees["payers"] == [] and "No payment fee is on file from a payer of that name" in fees["none"] and "ANTHEM" in fees["none"]
    assert "what_vendors_took" not in fees                          # (every payer's totals would read as this one's)
    back = pay_site.run("payments", {"view": "takebacks", "payer": "nobody at all"})
    assert back["rows"] == [] and "No open takeback is from a payer of that name" in back["none"] and "Anthem / BCBS" in back["none"]
    assert "to_check" not in back and "all" not in back


def test_money_held_back_is_the_details_chart_by_month_and_reason(pay_site):
    vol = pay_site.c.get("/api/volume").json()
    got = pay_site.run("payments", {"view": "held_back", "from": "2000-01", "to": "2099-12"})
    flat = [(m["month"], r["reason"], r["adjustments"], r["dollars"]) for m in got["months"] for r in m["reasons"]]
    want = [(r["month"], r["reason_code"], r["n"], d(r["cents"])) for r in vol["plb"]]
    assert sorted(flat) == sorted(want) and len(flat) == len(want)
    assert [m["month"] for m in got["months"]] == sorted({m for m, *_ in want}, reverse=True)         # newest first
    words = {r["reason"]: r["words"] for m in got["months"] for r in m["reasons"]}
    assert words["WO"] == "Taken back" and words["CS"] == "Adjustment (payment fees)" and words["L6"] == "Interest"
    assert words["AH"] == "Origination fee"
    # the newest year by default: the oldest fee month (480 days ago) is left out and counted
    recent = pay_site.run("payments", {"view": "held_back"})
    assert len(recent["months"]) <= ask_money.HELD_MONTHS_SHOWN and recent["months"][0] == got["months"][0]


def test_mips_and_the_federal_reduction_are_the_overviews_info_rows(pay_site):
    info = pay_site.c.get("/api/summary?year=&status=open").json()["info"]
    got = pay_site.run("payments", {"view": "mips_sequestration"})
    for key, signal in (("mips", "MIPS_ADJUSTMENT"), ("federal_2_percent_reduction", "SEQUESTRATION")):
        rows = sorted((r for r in info if r["signal"] == signal), key=lambda r: r["year"], reverse=True)
        assert [(y["year"], y["dollars"]) for y in got[key]["years"]] == [(r["year"], d(r["shortfall_cents"])) for r in rows]
    assert [y["dollars"] for y in got["mips"]["years"]] == [-1.2] and [y["dollars"] for y in got["federal_2_percent_reduction"]["years"]] == [2.4]
    assert got["mips"]["title"] == "Medicare quality program (MIPS)" and got["federal_2_percent_reduction"]["title"] == "Federal 2% reduction"


# --------------------------------------------------------------------------------------------- policy: the routes' figures
def test_money_given_up_is_the_self_checks_stored_count(policy_site):
    stored = policy_site.c.get("/api/ops/selfcheck").json()["given_up"]
    got = policy_site.run("policy", {"view": "given_up"})
    assert got["ready"] is True and got["title"] == "Written off with no decision (2025 on)"
    assert (got["items"], got["dollars"], got["still_recoverable_dollars"], got["lost_dollars"]) == \
        (stored["n"], d(stored["cents"]), d(stored["recoverable_cents"]), d(stored["lost_cents"]))
    assert got["counted_days_ago"] == 0
    for mine, theirs, key in (("by_payer", "by_payer", "payer_group"), ("by_reason", "by_reason", "reason"),
                              ("by_service_month", "by_month", "month")):
        first = {"by_payer": "payer", "by_reason": "reason", "by_service_month": "service_month"}[mine]
        assert [(r[first], r["items"], r["still_recoverable_dollars"], r["lost_dollars"], r["dollars"]) for r in got[mine]] == \
            [(r[key], r["items"], d(r["recoverable_cents"]), d(r["lost_cents"]), d(r["recoverable_cents"] + r["lost_cents"]))
             for r in stored[theirs]]
    assert [(w["week"], w["dollars"]) for w in got["weeks"]] == [(w["week"], d(w["cents"])) for w in stored["weeks"]][::-1]
    # the invented world: the two denials EMA wrote off the day they posted, by reason in words
    assert (got["items"], got["dollars"]) == (2, 210.0)
    assert {r["reason"]: r["words"] for r in got["by_reason"]} == {"16": "Claim lacks information or has billing error (see RARC)",
                                                                  "197": "Precertification/authorization absent"}
    # the cells the self-check keeps, for one reason (typed with its group) and one month of service
    month = got["by_service_month"][0]["service_month"]
    one = policy_site.run("policy", {"view": "given_up", "reason": "CO-197", "month": month})
    assert [(r["reason"], r["service_month"], r["dollars"]) for r in one["cells"]] == [("197", month, 90.0)]
    assert [r["reason"] for r in one["by_reason"]] == ["197"] and one["cells_left_out"] == 0
    # a bare reason the self-check keeps is any group's: OA-16 finds 16
    sixteen = next(r for r in got["by_reason"] if r["reason"] == "16")
    assert policy_site.run("policy", {"view": "given_up", "reason": "OA-16"})["by_reason"] == [sixteen]
    assert (sixteen["items"], sixteen["dollars"], sixteen["still_recoverable_dollars"]) == (1, 120.0, 120.0)


def test_given_up_says_when_the_self_check_has_not_counted_yet(pay_site):
    got = pay_site.run("policy", {"view": "given_up"})
    assert got["ready"] is False and "next analysis run" in got["message"]


# the self-check's stored count (meta selfcheck:given_up, in the run's own shape): two payers, two reasons, two months of
# service, every cell kept
GIVEN_UP = {"at": "2026-12-01T10:00:00+00:00", "today": "2026-12-01", "week": "2026-W49", "cents": 50000, "recoverable_cents": 20000,
            "lost_cents": 30000, "items": 3, "n": 3, "window_from_payer_cents": 1500, "window_unknown_cents": 0, "with_no_item_cents": 1000,
            "rows": [{"payer_group": "Humana", "reason": "16", "month": "2025-03", "recoverable_cents": 0, "lost_cents": 30000, "items": 2},
                     {"payer_group": "Anthem / BCBS", "reason": "197", "month": "2025-06", "recoverable_cents": 20000, "lost_cents": 0,
                      "items": 1}],
            "by_payer": [{"payer_group": "Humana", "recoverable_cents": 0, "lost_cents": 30000, "items": 2},
                         {"payer_group": "Anthem / BCBS", "recoverable_cents": 20000, "lost_cents": 0, "items": 1}],
            "by_reason": [{"reason": "16", "recoverable_cents": 0, "lost_cents": 30000, "items": 2},
                          {"reason": "197", "recoverable_cents": 20000, "lost_cents": 0, "items": 1}],
            "by_month": [{"month": "2025-03", "recoverable_cents": 0, "lost_cents": 30000, "items": 2},
                         {"month": "2025-06", "recoverable_cents": 20000, "lost_cents": 0, "items": 1}],
            "weeks": [{"week": "2026-W49", "cents": 50000, "recoverable_cents": 20000, "lost_cents": 30000, "items": 3}],
            "by_staff": {"items": 1, "cents": 4500, "recoverable_cents": 4500, "lost_cents": 0}}


def _given_up_site(policy_world, monkeypatch, tmp_path, host, stored, staff=False):
    """The policy world with the self-check's stored count set to `stored`, and (staff) a second write-off a person
    decided, for another payer and already past its window: on a server, or on the dashboard copy built from it."""
    root = tmp_path / "gu"
    root.mkdir()
    db = str(root / "w.sqlite")
    shutil.copyfile(policy_world.db, db)
    conn = sqlite3.connect(db)
    try:
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('selfcheck:given_up', ?)", (json.dumps(stored),))
        if staff:
            _insert(conn, {"finding_id": "5af85af85af85af85af85af8", "signal": "DENIED_AUTH", "category": "denial", "severity": "medium",
                           "actionable": "appeal", "title": "Staff write-off", "payer_group": "Humana", "payer_name": "HUMANA TEST",
                           "carc": "16", "procedure_code": "99213", "shortfall_cents": 7000, "status": "open", "stale": 0,
                           "state_rule": "staff_writeoff", "work_state": "accepted", "closes_on": (T - dt.timedelta(days=10)).isoformat()})
        conn.commit()
    finally:
        conn.close()
    world = types.SimpleNamespace(db=db, state=_copy_for_serverless(root, db), secrets=[])
    return _serve(monkeypatch, world, host, tmp_path)


@pytest.mark.parametrize("host", HOSTS)
def test_money_given_up_for_one_payer_reason_or_month_is_worked_out_from_the_self_checks_cells(policy_world, monkeypatch, tmp_path, host):
    """Asked for one payer, the totals and the lists are that payer's, worked out from the self-check's own cells (payer,
    reason and month of service), not every payer's under its name (the review of 7 Dec 2026: only by_payer and the cells
    were narrowed). What the self-check keeps for every payer together (the weeks, the windows judged, the staff's
    decisions) is given apart and named so."""
    site = _given_up_site(policy_world, monkeypatch, tmp_path, host, GIVEN_UP)
    got = site.run("policy", {"view": "given_up", "payer": "anthem"})
    assert (got["items"], got["dollars"], got["still_recoverable_dollars"], got["lost_dollars"]) == (1, 200.0, 200.0, 0.0)
    assert [(r["payer"], r["items"], r["dollars"]) for r in got["by_payer"]] == [("Anthem / BCBS", 1, 200.0)]
    assert [(r["reason"], r["dollars"]) for r in got["by_reason"]] == [("197", 200.0)]
    assert [(r["service_month"], r["dollars"]) for r in got["by_service_month"]] == [("2025-06", 200.0)]
    assert [c["payer"] for c in got["cells"]] == ["Anthem / BCBS"] and "every cell" in got["worked_out_from"]
    for key in ("weeks", "window_judged_by_the_payers_appeal_window_dollars", "written_off_at_posting_with_no_item_dollars",
                "staff_decided_when_counted"):
        assert key not in got, key
    apart = got["every_payer"]
    assert "every payer" in apart["words"] and [w["dollars"] for w in apart["weeks"]] == [500.0]
    assert apart["window_judged_by_the_payers_appeal_window_dollars"] == 15.0 and apart["staff_decided_when_counted"]["dollars"] == 45.0
    # a reason and a month narrow it the same way
    sixteen = site.run("policy", {"view": "given_up", "reason": "CO-16"})
    assert (sixteen["items"], sixteen["dollars"], sixteen["lost_dollars"]) == (2, 300.0, 300.0)
    assert [r["payer"] for r in sixteen["by_payer"]] == ["Humana"] and [r["service_month"] for r in sixteen["by_service_month"]] == ["2025-03"]
    june = site.run("policy", {"view": "given_up", "month": "2025-06", "payer": "humana"})
    assert (june["items"], june["dollars"], june["by_payer"], june["cells"]) == (0, 0.0, [], [])
    # no filter: the self-check's own figure, whole, as the Data tab shows it
    whole = site.run("policy", {"view": "given_up"})
    assert (whole["items"], whole["dollars"]) == (3, 500.0) and "every_payer" not in whole and whole["weeks"]


def test_money_given_up_for_one_payer_says_when_the_self_check_kept_only_its_largest_cells(policy_world, monkeypatch, tmp_path):
    """The self-check keeps its 200 largest cells: when its whole is more than they hold, a payer's figure worked out from
    them is said to be so, with what the smaller cells hold beside it."""
    stored = dict(GIVEN_UP, cents=53000, lost_cents=33000, items=5, n=5)       # 2 more items, $30, in cells it did not keep
    site = _given_up_site(policy_world, monkeypatch, tmp_path, "server", stored)
    got = site.run("policy", {"view": "given_up", "payer": "anthem"})
    assert (got["items"], got["dollars"]) == (1, 200.0)
    assert "200 largest" in got["worked_out_from"] and "2 more items" in got["worked_out_from"] and "$30.00" in got["worked_out_from"]


@pytest.mark.parametrize("host", HOSTS)
def test_the_staffs_write_offs_for_one_payer_are_that_payers_own(policy_world, monkeypatch, tmp_path, host):
    """Asked for one payer (or reason), the staff's write-offs are that payer's: the totals add up the rows that match
    (the page holds every row), and the owner's switches and the nothing-at-stake floor are named as the whole site's
    (the review of 7 Dec 2026: the totals stayed every payer's with nothing said)."""
    site = _given_up_site(policy_world, monkeypatch, tmp_path, host, GIVEN_UP, staff=True)
    whole = site.run("policy", {"view": "staff"})
    assert (whole["items"], whole["dollars"], whole["still_recoverable_dollars"], whole["lost_dollars"]) == (2, 115.0, 45.0, 70.0)
    anthem = site.run("policy", {"view": "staff", "payer": "anthem"})
    assert (anthem["items"], anthem["dollars"], anthem["still_recoverable_dollars"], anthem["lost_dollars"]) == (1, 45.0, 45.0, 0.0)
    assert [r["payer"] for r in anthem["rows"]] == ["Anthem / BCBS"] and "whole site" in anthem["every_payer"]
    humana = site.run("policy", {"view": "staff", "reason": "16"})
    assert (humana["items"], humana["dollars"], humana["lost_dollars"]) == (1, 70.0, 70.0) and "every_payer" not in whole


@pytest.mark.parametrize("view,flt", [("patterns", {"payer": "anthem"}), ("patterns", {"code": "99213"}), ("rarely_paid", {"payer": "anthem"}),
                                      ("contractual", {"reason": "97"}), ("hidden", {"payer": "anthem"})])
def test_a_policy_views_totals_line_under_a_filter_is_named_as_the_whole_pages(policy_site, view, flt):
    """The Write-off policy page's totals line (and the hidden reasons' line) counts every payer, reason and code: with a
    filter the rows are those that match, and the answer says the totals are the whole page's, never leaving them to
    read as the filter's own (as the fees view says of its totals)."""
    whole = policy_site.run("policy", {"view": view})
    got = policy_site.run("policy", dict(flt, view=view))
    assert "whole page" in got["filter_words"] and "filter_words" not in whole
    for key in ("totals", "waiting_for_your_decision", "reasons_hidden", "items_hidden"):
        assert got.get(key) == whole.get(key), key


@pytest.mark.parametrize("host", HOSTS)
def test_the_payments_views_before_the_first_analysis_say_so_in_words(host, monkeypatch, tmp_path):
    """Before the first analysis a server's store file holds no table yet: every payments view says in words that nothing
    is analysed yet, as the Fees tab does (the review of 7 Dec 2026: sqlite3.OperationalError escaped run_tool and the
    question failed with a 502); the Write-off policy page's views answer in their own words. A serverless host starts
    from the empty dashboard copy, and answers."""
    import remitwatch.api as api
    from remitwatch.api_chat import NOT_ANALYSED
    _env(monkeypatch)
    db = str(tmp_path / "bare.sqlite")
    sqlite3.connect(db).close()
    for k, v in (("DB_PATH", db), ("PASSWORD", ""), ("OWNER_PASSWORD", ""), ("SHOW_PHI", False), ("_FAILED", {})):
        monkeypatch.setattr(api, k, v)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    if host == "serverless":
        monkeypatch.setenv("REMITWATCH_STATE_DIR", str(tmp_path / "state"))
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    calls = [("payments", {"view": v}) for v in ask_money.PAY_VIEWS] + [("policy", {"view": v}) for v in ask_money.POLICY_VIEWS]
    fake = FakeClient([([tool_use(n, a, f"t{i}") for i, (n, a) in enumerate(calls)], "tool_use"), ([text("Nothing yet.")], "end_turn")])
    monkeypatch.setattr(api_chat, "_client", lambda: fake)
    r = TestClient(api.app).post("/api/chat", json={"messages": [{"role": "user", "text": "Fees?"}]}, headers=XHR)
    assert r.status_code == 200, r.text
    results = tool_results(fake.sent)
    assert len(results) == len(calls) and all(not e or g["error"] for e, g in results)
    if host == "server":
        assert [(e, g.get("error")) for e, g in results[:len(ask_money.PAY_VIEWS)]] == [(True, NOT_ANALYSED)] * len(ask_money.PAY_VIEWS)
        assert not any(e for e, _g in results[len(ask_money.PAY_VIEWS):])


def test_write_off_patterns_and_their_totals_are_the_policy_pages_own(policy_site):
    t = policy_site.c.get("/api/ema/policy").json()
    got = policy_site.run("policy", {"view": "patterns", "limit": 25})
    tot = t["totals"]
    assert got["totals"] == {
        "patterns_on_the_page": len(t["patterns"]), "items": tot["items"], "dollars": d(tot["cents"]),
        "still_appealable_items": tot["appealable"], "still_appealable_dollars": d(tot["appealable_cents"]),
        "only_inside_the_payers_own_limit_items": tot["legal_only"], "only_inside_the_payers_own_limit_dollars": d(tot["legal_only_cents"]),
        "patterns_accepted": tot["accepted"],
        "codes_a_payer_almost_never_pays_waiting_for_your_decision": {"codes": tot["decide"]["patterns"], "denials": tot["decide"]["items"],
                                                                       "dollars": d(tot["decide"]["cents"])},
        "reasons_ema_posts_as_contractual": {"reasons": tot["contractual"]["patterns"], "items": tot["contractual"]["items"],
                                             "written_off_dollars": d(tot["contractual"]["written_off_cents"])}}
    wo = [p for p in t["patterns"] if p["kind"] == "write_off"]
    assert [(r["payer"], r["code"], r["reason"], r["items"], r["dollars"], r["still_appealable_items"], r["still_appealable_dollars"],
             r["by_emas_rule"], r["paid_later_before_share"], r["decision"], r.get("decided_by")) for r in got["rows"]] == \
        [(p["payer_group"], p["code"] or None, p["reason"] or None, p["items"], d(p["cents"]), p["appealable"], d(p["appealable_cents"]),
          p["auto"], p["later_paid_share"], p["decision"], p["decided_by"]) for p in wo]
    accepted = next(r for r in got["rows"] if r["reason"] == "CO-197")
    assert accepted["decision_words"] == "Accept" and accepted["decided_by"].startswith(DECIDER) and accepted["decided_days_ago"] == 0
    assert accepted["next_run_applies_it"] is True and accepted["reason_words"] == "Precertification/authorization absent"
    assert got["totals"]["patterns_accepted"] == 1
    # filtered by a reason typed without its group, and by a code
    assert [r["reason"] for r in policy_site.run("policy", {"view": "patterns", "reason": "16"})["rows"]] == ["CO-16"]
    assert [r["code"] for r in policy_site.run("policy", {"view": "patterns", "code": "99213"})["rows"]] == ["99213"]


def test_codes_a_payer_almost_never_pays_and_the_contractual_reasons_are_the_pages_rows(policy_site):
    t = policy_site.c.get("/api/ema/policy").json()
    rare = policy_site.run("policy", {"view": "rarely_paid"})
    pp = [p for p in t["patterns"] if p["kind"] == "payer_policy"]
    assert [(r["payer"], r["code"], r["share_paid"], r["lines_paid"], r["lines_answered"], r["denials"], r["dollars"], r["decision"])
            for r in rare["rows"]] == [(p["payer_group"], p["code"], p["later_paid_share"], p["paid"], p["answered"], p["items"], d(p["cents"]),
                                        p["decision"]) for p in pp]
    assert [(r["payer"], r["code"], r["share_paid"], r["lines_answered"]) for r in rare["rows"]] == [("Anthem / BCBS", "17110", 0.025, 40)]
    c7 = policy_site.run("policy", {"view": "contractual"})
    rows = [p for p in t["patterns"] if p.get("contractual_items")]
    assert [(r["payer"], r["reason"], r["items"], r["written_off_dollars"], r["inside_a_window_dollars"], r["lines"], r["decision"])
            for r in c7["rows"]] == [(p["payer_group"], p["reason"], p["contractual_items"], d(p["written_off_cents"]), d(p["inside_cents"]),
                                      p["lines"], p["decision"]) for p in rows]
    assert [(r["reason"], r["written_off_dollars"], r["inside_a_window_dollars"]) for r in c7["rows"]] == [("CO-97", 300.0, 120.0)]
    assert c7["totals"] == {"reasons": t["totals"]["contractual"]["patterns"], "items": t["totals"]["contractual"]["items"],
                            "written_off_dollars": d(t["totals"]["contractual"]["written_off_cents"])}


def test_the_skin_policy_the_77600_rule_and_the_staffs_write_offs_are_the_pages_panels(policy_site):
    t = policy_site.c.get("/api/ema/policy").json()
    sk = policy_site.run("policy", {"view": "skin"})
    it = t["skin"]["items"]
    assert (sk["on"], sk["never_turned_on"], sk["policy"]) == (t["skin"]["on"], t["skin"]["default"], "Skin substitutes: pursued")
    assert sk["held_now"] == {"items": it["n"], "dollars": d(it["cents"]), "still_inside_a_window_items": it["recoverable_n"],
                              "still_inside_a_window_dollars": d(it["recoverable_cents"]), "written_off_dollars": d(it["written_off_cents"])}
    codes = policy_site.run("policy", {"view": "codes"})
    fig = t["codes"]["figure"]
    assert [(r["code"], r["made_by"]) for r in codes["rules"]] == [(r["code"], r["actor"]) for r in t["codes"]["rules"][::-1]] and \
        [r["code"] for r in codes["rules"]] == ["77600"] and codes["rules"][0]["days_ago"] == 0
    assert (codes["let_go"]["items"], codes["let_go"]["dollars"], codes["let_go"]["codes"], codes["let_go"]["words"]) == \
        (fig["n"], d(fig["cents"]), fig["codes"], fig["words"])
    assert (codes["let_go"]["items"], codes["let_go"]["dollars"], codes["let_go"]["still_inside_a_window_items"]) == (1, 250.0, 1)
    assert [(r["code"], r["items"], r["dollars"]) for r in codes["by_code"]] == [(r["code"], r["n"], d(r["cents"])) for r in t["codes"]["by_code"]]
    staff = policy_site.run("policy", {"view": "staff"})
    st = t["staff"]
    assert (staff["items"], staff["dollars"], staff["still_recoverable_dollars"], staff["lost_dollars"]) == \
        (st["items"], d(st["cents"]), d(st["recoverable_cents"]), d(st["lost_cents"]))
    assert [(r["payer"], r["reason"], r["items"], r["still_recoverable_dollars"], r["lost_dollars"]) for r in staff["rows"]] == \
        [(r["payer_group"], r["reason"], r["items"], d(r["recoverable_cents"]), d(r["lost_cents"])) for r in st["rows"]]
    assert [(r["payer"], r["how"], r["still_recoverable_dollars"]) for r in staff["rows"]] == [("Anthem / BCBS", "Written off by staff in EMA", 45.0)]
    assert [(w["title"], w["on"]) for w in staff["switches"]] == [(w["title"], w["on"]) for w in t["switches"]]
    fl = t["floor"]
    assert (staff["nothing_at_stake"]["floor_dollars"], staff["nothing_at_stake"]["accepted_items"], staff["nothing_at_stake"]["words"]) == \
        (d(fl["cents"]), fl["items"], fl["words"])


def test_the_hidden_reasons_are_the_hide_routes_rules(policy_site):
    h = policy_site.c.get("/api/hide").json()
    got = policy_site.run("policy", {"view": "hidden"})
    assert (got["reasons_hidden"], got["items_hidden"]) == (len(h["rules"]), sum(r["n"] for r in h["rules"]))
    assert [(r["reason"], r["items"], r["dollars"], r["hidden_by"]) for r in got["rows"]] == \
        [(r["label"], r["n"], d(r["cents"]), r["actor"]) for r in h["rules"]]
    by = {r["payer"]: r for r in got["rows"]}
    assert set(by) == {"Anthem / BCBS", "Every payer"} and (by["Anthem / BCBS"]["items"], by["Anthem / BCBS"]["dollars"]) == (1, 120.0)
    assert (by["Every payer"]["code"], by["Every payer"]["items"], by["Every payer"]["dollars"]) == ("77600", 1, 250.0)
    assert by["Anthem / BCBS"]["finding_type"] == "DENIED_MISSING_INFO" and by["Anthem / BCBS"]["days_ago"] == 0
    assert got["items_hidden"] == 2
    # a payer named in part: its own rules, and the owner's rule for every payer, which covers it too
    assert {r["payer"] for r in policy_site.run("policy", {"view": "hidden", "payer": "anthem"})["rows"]} == {"Anthem / BCBS", "Every payer"}
    assert [r["payer"] for r in policy_site.run("policy", {"view": "hidden", "payer": "aetna"})["rows"]] == ["Every payer"]


# ----------------------------------------------------------------------------------------------------------- privacy
PAY_CALLS = [("payments", {"view": "fees", "limit": 25}), ("payments", {"view": "fees", "payer": "medicare"}),
             ("payments", {"view": "takebacks", "takebacks": "all", "limit": 25}), ("payments", {"view": "takebacks", "payer": "anthem"}),
             ("payments", {"view": "payments_by_month", "from": "2000-01", "to": "2099-12"}),
             ("payments", {"view": "held_back", "from": "2000-01", "to": "2099-12"}), ("payments", {"view": "mips_sequestration"})]
POLICY_CALLS = [("policy", {"view": v, "limit": 25}) for v in ask_money.POLICY_VIEWS] + [
    ("policy", {"view": "given_up", "payer": "anthem", "reason": "197"}), ("policy", {"view": "patterns", "payer": "anthem"})]


def _keys(o):
    if isinstance(o, dict):
        for k, v in o.items():
            yield k
            yield from _keys(v)
    elif isinstance(o, list):
        for v in o:
            yield from _keys(v)


# every key an answer may carry: those this module writes (a dict key, a keyword, or a key it sets), never a page row's own
_SRC = Path(ask_money.__file__).read_text()
WRITTEN = set(re.findall(r'"([a-z_0-9]+)"\s*:', _SRC)) | set(re.findall(r"\b([a-z_0-9]+)=", _SRC)) | \
    set(re.findall(r'\["([a-z_0-9]+)"\]\s*=', _SRC))
NEVER_KEYS = {"finding_id", "ids", "seen", "patient_control_number", "claim_key", "line_key", "transaction_key", "reference",
              "note", "notes", "evidence", "patient", "member_id", "service_date", "payment_date", "appeal_deadline", "pattern"}


@pytest.mark.parametrize("world,calls", [("pay", PAY_CALLS), ("policy", POLICY_CALLS)])
def test_nothing_patient_level_reaches_the_model(world, calls, request, monkeypatch, tmp_path):
    w = request.getfixturevalue(f"{world}_world")
    for host in HOSTS:
        site = _serve(monkeypatch, w, host, tmp_path / host)
        r, fake = site.ask(calls)
        assert r.status_code == 200, r.text
        results = tool_results(fake.sent)
        assert len(results) == len(calls) and not any(err for err, _out in results), results
        # all that was sent but the API's own beta header: its name holds a day, which on 23 Dec 2026 was the day of a payment here too
        seen = fake.seen()
        leaked = [s for s in w.secrets if s in seen]
        assert leaked == [], (host, leaked)
        # each answer is built from the module's own fields: no item id, claim id, takeback reference, note or date key,
        # and every amount in dollars, never in cents
        keys = {k for _err, out in results for k in _keys(out)}
        assert keys <= WRITTEN and not keys & NEVER_KEYS, (keys - WRITTEN, keys & NEVER_KEYS)
        assert not [k for k in keys if "cents" in k], keys
        if world == "policy":
            assert DECIDER in seen                       # a staff name the page shows: Ask may give it


# ----------------------------------------------------------------------------------------------------- the owner's gate
@pytest.mark.parametrize("world,calls", [("pay", PAY_CALLS[:1] + PAY_CALLS[2:3]), ("policy", POLICY_CALLS[:2])])
def test_the_pages_ask_no_owners_password_and_neither_do_the_tools(world, calls, request, monkeypatch, tmp_path):
    w = request.getfixturevalue(f"{world}_world")
    site = _serve(monkeypatch, w, "server", tmp_path)
    monkeypatch.setattr(site.api, "OWNER_PASSWORD", OWNER_PW)
    for path in ("/api/fees/payers", "/api/volume", "/api/ema/policy", "/api/hide", "/api/ops/selfcheck", TB + "&limit=1"):
        assert site.c.get(path).status_code == 200, path            # no owner's password asked
    r1, f1 = site.ask(calls)
    r2, f2 = site.ask(calls, headers={"X-Owner-Password": OWNER_PW})
    assert r1.status_code == r2.status_code == 200
    without, with_it = tool_results(f1.sent), tool_results(f2.sent)
    assert not any(e for e, _ in without) and without == with_it
    # and the tools themselves answer the same: Ask is not locked to the owner (the owner's decision of 7 Dec 2026)
    assert [site.run(n, a) for n, a in calls] == [out for _e, out in without]


# ------------------------------------------------------------------------------------------------------- bad inputs
BAD = [("payments", {"view": "nope"}), ("payments", {"view": "held_back", "from": "March"}),
       ("payments", {"view": "payments_by_month", "to": "2026-13"}), ("payments", {"view": "fees", "payer": "x" * 300}),
       ("payments", {"view": "fees", "payer": 7}), ("payments", {"view": "fees", "payer": "a\x00b"}),
       ("payments", {"view": "takebacks", "takebacks": "week"}),
       ("payments", {"view": "takebacks", "limit": "ten"}), ("payments", {"view": "takebacks", "limit": True}),
       ("payments", {"view": "fees", "limit": [3]}),
       ("policy", {"view": "nope"}), ("policy", {"view": "given_up", "month": "2026-13"}), ("policy", {"view": "given_up", "month": 202603}),
       ("policy", {"view": "patterns", "reason": "CO-197; DROP TABLE"}), ("policy", {"view": "patterns", "code": "99213'--"}),
       ("policy", {"view": "hidden", "limit": 2.5}), ("policy", {"view": "staff", "payer": ["Anthem"]}),
       # a filter the view's page cannot apply is refused, never ignored (an all-payer figure under one payer's name)
       ("payments", {"view": "held_back", "payer": "Anthem"}), ("payments", {"view": "mips_sequestration", "from": "2025-01"}),
       ("payments", {"view": "fees", "month": "2026-10"}), ("policy", {"view": "skin", "payer": "Anthem"}),
       ("policy", {"view": "rarely_paid", "reason": "CO-197"}), ("policy", {"view": "hidden", "code": "77600"}),
       ("policy", {"view": "given_up", "from": "2026-01"}), ("payments", {"view": ["fees"]}),
       ("payments", {"view": "takebacks", "takebacks": ["all"]}), ("policy", {"view": {"x": 1}})]


@pytest.mark.parametrize("call", BAD)
def test_a_bad_input_is_told_to_the_model_never_a_500(call, pay_world, monkeypatch, tmp_path):
    site = _serve(monkeypatch, pay_world, "server", tmp_path)
    r, fake = site.ask([call])
    assert r.status_code == 200, r.text
    (err, got), = tool_results(fake.sent)
    assert err is True and got["error"] and "Traceback" not in got["error"], got


def test_limits_are_held_between_one_and_the_most_a_list_gives(pay_site):
    assert pay_site.run("payments", {"view": "takebacks", "takebacks": "all", "limit": 0})["shown"] == 1
    assert pay_site.run("payments", {"view": "takebacks", "takebacks": "all", "limit": "2"})["shown"] == 2
    assert pay_site.run("payments", {"view": "takebacks", "takebacks": "all", "limit": 99})["shown"] == 4


# ---------------------------------------------------------------------------------------------- the pages' own words
def test_the_words_are_the_pages_own():
    desk = (STATIC / "desk.js").read_text()
    m = re.search(r"const PLB_WORDS = \{(.*?)\};", desk)
    assert m, "desk.js names PLB_WORDS"
    page = dict(re.findall(r"'?([A-Z0-9]+)'?\s*:\s*'([^']+)'", m.group(1)))
    assert page == ask_money.PLB_WORDS
    for words in (ask_money.MIPS_TITLE, ask_money.MIPS_WORDS, ask_money.SEQ_TITLE, ask_money.SEQ_WORDS, ask_money.FEE_TODO,
                  "To check", "All takebacks", "Each line keeps one reason off the lists for one payer"):
        assert words.replace("'", "\\'") in desk or words in desk, words
    assert ask_money.TAKEBACK_TODO.replace("'", "") in desk.replace("'", "").replace('"', "")
    policy = (STATIC / "policy.js").read_text()
    kinds = dict(re.findall(r"(\w+):\s*'([^']+)'", re.search(r"const POL_KIND = \{(.*?)\};", policy).group(1)))
    assert kinds == ask_money.KIND_WORDS
    assert ask_money.DECISION_WORDS["decide"] in policy and ">Pursue<" in policy and ">Accept<" in policy
    assert "Skin substitutes: " in policy and "not pursued" in policy
    # the staff's write-offs in the panel's own sentence; the given-up figure in the Data tab's own line (selfcheck.panel)
    sentence = re.sub(r"\s+", " ", policy).lower()
    assert all(w.lower() in sentence for w in ask_money.STAFF_RULE_WORDS.values())
    assert ask_money.GIVEN_UP_TITLE in Path(selfcheck.__file__).read_text()
    from remitwatch.insights import STATUS_LABELS
    today = (STATIC / "today.js").read_text()
    assert all(f"{k}:'{v}'" in today for k, v in STATUS_LABELS.items())


# ------------------------------------------------------------------------------------------------- the tools themselves
def test_the_tool_definitions_are_plain_and_closed():
    others = {t["name"] for t in api_chat.TOOLS if t not in ask_money.TOOLS}       # Ask's other tools: no name taken twice
    for t in ask_money.TOOLS:
        assert set(t) == {"name", "description", "input_schema"} and t["name"] not in others
        assert t["input_schema"]["additionalProperties"] is False and t["input_schema"]["type"] == "object"
        assert len(t["description"]) < 1500 and "\u2014" not in t["description"]          # house style: no em dash
        assert set(t["input_schema"]["properties"]["view"]["enum"]) == set(
            ask_money.PAY_VIEWS if t["name"] == "payments" else ask_money.POLICY_VIEWS)
    assert set(ask_money.RUN) == {t["name"] for t in ask_money.TOOLS}


def test_api_chat_plugs_the_module_in(monkeypatch):
    """Ask registers the module (api_chat.TOOL_MODULES) once: plugging it in again changes nothing."""
    assert "ask_money" in api_chat.TOOL_MODULES
    assert [t for t in api_chat.TOOLS if t["name"] in ("payments", "policy")] == ask_money.TOOLS
    assert api_chat.RUN["payments"] is ask_money.tool_payments and api_chat.RUN["policy"] is ask_money.tool_policy
    monkeypatch.setattr(api_chat, "TOOLS", list(api_chat.TOOLS))
    monkeypatch.setattr(api_chat, "RUN", dict(api_chat.RUN))
    before = [t["name"] for t in api_chat.TOOLS]
    api_chat._plug()
    assert sorted(t["name"] for t in api_chat.TOOLS) == sorted(before) and len(before) == len(set(before))
