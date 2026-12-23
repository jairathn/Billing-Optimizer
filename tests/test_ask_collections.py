"""The practice's collections (remitwatch/practice_collections.py), the Results tab's Collections panel that draws them
(GET /api/collections, static/results.js) and Ask's collections tool (remitwatch/ask_collections.py).

The money by the month EMA posted it and by payer adds up to hand totals and equals a fresh sum of the posting ledger to the
cent; a stored row no rule places, or pieces that do not add up, is a gap with its amount. The A/R by age adds up to the
A/R's total to the cent, its bands' edges are exact, and its insurance total is the Data tab's. The route is the panel's,
signed in as the rest of the tab, months YYYY-MM, on the server's store and on the serverless site's dashboard copy alike;
a site that does not read EMA's Production report says so in words, never $0, and a stale report is said in words. The
tool's figures are the panel's in dollars, it needs no owner's password, a bad input is told to the model, and nothing
patient-level reaches the model.

Every row is invented (tests/ema_fixtures.py). The clock is pinned to Nov 20, 2026 (runtime._utc_now), so the months and
the reports' ages are the same whenever the suite runs."""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import sqlite3
import subprocess

import pytest

from remitwatch import ask_collections, cloud, ema_checks as ec, ema_ledger as el, ema_reports as er, runtime
from remitwatch.state import LocalState
from remitwatch.store import Store
from tests import ema_fixtures as F
from tests.test_chat import FakeClient, text, tool_results, tool_use

D = dt.date
P = F.PAYERS
SALT_HEX = "5c" * 32
NOW = dt.datetime(2026, 11, 20, 17, 0, tzinfo=dt.timezone.utc)      # noon at the practice: its day is Nov 20, 2026
TODAY = "2026-11-20"
H = {"X-Requested-With": "remitwatch"}
ASK = "/api/chat"
BCBS, MEDICARE, TESTCARE = "Anthem / BCBS", "Medicare (other)", "Testcare Health"
L1, L2, L3, L4, L5 = (F.link_no(i) for i in range(1, 6))
OWNER_PW = "owner-invented-password-for-tests-42"


class Log(list):
    def __call__(self, *a):
        self.append(" ".join(str(x) for x in a))


def _pin(mp) -> None:
    mp.setattr(runtime, "_utc_now", lambda: NOW)
    mp.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    mp.setenv("REMITWATCH_MODE", "server")
    mp.setenv("REMITWATCH_EMA_STRICT", "1")
    for k in ("VERCEL", "VERCEL_ENV", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_CLAIM_URL", "REMITWATCH_EMA_PAYER_ALIASES",
              "REMITWATCH_EMA_LEDGER", "REMITWATCH_EMA_REPORT_KEEP", "REMITWATCH_EMA_CLOSES", "REMITWATCH_STATE_DIR",
              "REMITWATCH_EMA_RETAIN_DAYS", "REMITWATCH_TODAY", "REMITWATCH_TZ", "DROPBOX_APP_KEY", "DROPBOX_APP_SECRET",
              "DROPBOX_REFRESH_TOKEN", "CRON_SECRET", "REMITWATCH_CHAT", "REMITWATCH_CHAT_MODEL", "REMITWATCH_CHAT_EFFORT"):
        mp.delenv(k, raising=False)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    _pin(monkeypatch)


# ----------------------------------------------------------------------------------------------------- the world
def prod_rows() -> list[dict]:
    """The Production postings, three posted months (Sep, Oct, Nov 2026). By hand:
      Sep: charges $500 (Blue Cross: $200 on 99213, $300 on 99214).
      Oct: charges $330 (Medicare: $150, $180); Blue Cross paid $120, contractual $50 (CO-45) and $10 (PR-2, a patient-group
           reason: routine), wrote off $300 for no authorization (CO-197); the patient paid $20.
      Nov: Medicare wrote off $150 for late filing (CO-29), paid $100, contractual $40 (CO-45), $15 Small Balance (EMA's own:
           routine) and $25 for missing information (CO-16, posted as contractual: written off); Testcare Health charged
           $90, paid $60, contractual $30; a product sold at the desk $40, paid by the patient the same day."""
    bc = dict(payer=P["bcbs"], primary=P["bcbs"])
    mc = dict(payer=P["medicare"], primary=P["medicare"])
    tc = dict(payer=P["commercial"], primary=P["commercial"])
    me = dict(payer="Patient", link=None)
    return [
        F.production_row(link=L1, cpt="99213", svc=D(2026, 9, 2), posted=D(2026, 9, 4), charges=200, patient=0, **bc),
        F.production_row(link=L2, cpt="99214", svc=D(2026, 9, 2), posted=D(2026, 9, 4), charges=300, patient=1, **bc),
        F.production_row(link=L1, cpt="99213", svc=D(2026, 9, 2), posted=D(2026, 10, 6), ins_paid=120, check=F.check_no(1), patient=0, **bc),
        F.production_row(link=L1, cpt="99213", svc=D(2026, 9, 2), posted=D(2026, 10, 6), contractual=50, reason="CO-45", patient=0, **bc),
        F.production_row(link=L1, cpt="99213", svc=D(2026, 9, 2), posted=D(2026, 10, 6), noncontractual=10, reason="PR-2", patient=0, **bc),
        F.production_row(link=L2, cpt="99214", svc=D(2026, 9, 2), posted=D(2026, 10, 6), noncontractual=300, reason="CO-197", patient=1, **bc),
        F.production_row(cpt="99213", svc=D(2026, 9, 2), posted=D(2026, 10, 15), pat_paid=20, patient=0, primary=P["bcbs"], **me),
        F.production_row(link=L3, cpt="17000", svc=D(2026, 10, 1), posted=D(2026, 10, 3), charges=150, patient=2, **mc),
        F.production_row(link=L4, cpt="11102", svc=D(2026, 10, 1), posted=D(2026, 10, 3), charges=180, patient=3, **mc),
        F.production_row(link=L3, cpt="17000", svc=D(2026, 10, 1), posted=D(2026, 11, 10), noncontractual=150, reason="CO-29", patient=2, **mc),
        F.production_row(link=L4, cpt="11102", svc=D(2026, 10, 1), posted=D(2026, 11, 12), ins_paid=100, check=F.check_no(2), patient=3, **mc),
        F.production_row(link=L4, cpt="11102", svc=D(2026, 10, 1), posted=D(2026, 11, 12), contractual=40, reason="CO-45", patient=3, **mc),
        F.production_row(link=L4, cpt="11102", svc=D(2026, 10, 1), posted=D(2026, 11, 12), contractual=25, reason="CO-16", patient=3, **mc),
        F.production_row(link=L4, cpt="11102", svc=D(2026, 10, 1), posted=D(2026, 11, 13), noncontractual=15,
                         reason="Adjustment - Small Balance", patient=3, **mc),
        F.production_row(link=L5, cpt="99212", svc=D(2026, 11, 2), posted=D(2026, 11, 4), charges=90, patient=1, **tc),
        F.production_row(link=L5, cpt="99212", svc=D(2026, 11, 2), posted=D(2026, 11, 16), ins_paid=60, check=F.check_no(3), patient=1, **tc),
        F.production_row(link=L5, cpt="99212", svc=D(2026, 11, 2), posted=D(2026, 11, 16), contractual=30, reason="CO-45", patient=1, **tc),
        F.production_row(cpt="Retinol Serum Test", svc=D(2026, 11, 18), posted=D(2026, 11, 18), charges=40, patient=0,
                         primary=P["bcbs"], **me),
        F.production_row(cpt="Retinol Serum Test", svc=D(2026, 11, 18), posted=D(2026, 11, 18), pat_paid=40, patient=0,
                         primary=P["bcbs"], **me),
    ]


def ar_rows() -> list[dict]:
    """The A/R, pulled Nov 17, 2026. Insurance: $120 aged 0 days (Blue Cross), a $300 denial at $0 aged 42 days (Blue Cross),
    $55 aged 68 days and $80 aged 99 days (Medicare), $45 aged 169 days (Testcare Health), a $25 Medicare credit, and $33 with
    no aging date (Blue Cross): $608. Patients: $20 aged 16 days, $70 aged 125 days: $90. A line at $0 counts nothing."""
    return [
        F.ar_row(claim=F.claim_id(11), link=F.link_no(11), current=120, aging=D(2026, 11, 17), svc=D(2026, 11, 2), patient=0),
        F.ar_row(claim=F.claim_id(12), link=F.link_no(12), current=0, denial=300, status="Denied", aging=D(2026, 10, 6),
                 svc=D(2026, 9, 2), patient=1),
        F.ar_row(claim=F.claim_id(13), link=F.link_no(13), current=55, aging=D(2026, 9, 10), svc=D(2026, 9, 1), patient=2,
                 primary=P["medicare"]),
        F.ar_row(claim=F.claim_id(14), link=F.link_no(14), current=80, aging=D(2026, 8, 10), svc=D(2026, 8, 3), patient=3,
                 primary=P["medicare"]),
        F.ar_row(claim=F.claim_id(15), link=F.link_no(15), current=45, aging=D(2026, 6, 1), svc=D(2026, 5, 20), patient=1,
                 primary=P["commercial"]),
        F.ar_row(claim=F.claim_id(16), link=F.link_no(16), current=-25, btype="Credit", aging=D(2026, 7, 2), svc=D(2026, 6, 24),
                 patient=2, primary=P["medicare"]),
        F.ar_row(claim=F.claim_id(17), link=F.link_no(17), current=33, aging=None, svc=D(2026, 10, 20), patient=0),
        F.ar_row(party="Patient", current=20, aging=D(2026, 11, 1), svc=D(2026, 10, 12), patient=0),
        F.ar_row(party="Patient", current=70, aging=D(2026, 7, 15), svc=D(2026, 7, 8), patient=1, primary=P["medicare"]),
        F.ar_row(party="Patient", current=0, aging=D(2026, 11, 2), svc=D(2026, 10, 30), patient=2),
    ]


# what the model must never see: the invented patients, their record numbers, claim ids, claim numbers and check numbers;
# and the days of services, postings and aging, which the tool never sends (it sends months). The reports' own as-of dates
# (the newest posting, the A/R's pull day) go out, as the pages show them beside every EMA figure: one can be one claim's
# own day (the Production report's newest posting here is one sale's), which Ask may read (the owner's decision of 7 Dec
# 2026: Ask reads what the person asking may see on the pages), so they are left out of this list on purpose.
SECRET_DATES = ["2026-09-02", "2026-09-04", "2026-10-06", "2026-10-15", "2026-10-01", "2026-10-03", "2026-11-10", "2026-11-12",
                "2026-11-13", "2026-11-02", "2026-11-04", "2026-11-16", "2026-09-10", "2026-09-01", "2026-08-10", "2026-08-03",
                "2026-06-01", "2026-05-20", "2026-07-02", "2026-06-24", "2026-10-20", "2026-10-12", "2026-07-15", "2026-07-08",
                "2026-11-01", "2026-10-30"]
SECRETS = ([p[0] for p in F.PATIENTS] + [p[0].split(",")[0] for p in F.PATIENTS] + [p[2] for p in F.PATIENTS]
           + [F.claim_id(i) for i in range(11, 18)] + [F.bill_id(i) for i in range(11, 18)]
           + [str(F.link_no(i)) for i in list(range(1, 6)) + list(range(11, 18))] + [F.check_no(i) for i in (1, 2, 3)]
           + F.STAFF + F.CLINICIANS + SECRET_DATES + F.SECRET_DATES + ["Retinol"])


def build(path: str, *, production: bool = True, ar: list[dict] | None = None) -> str:
    """The store as the cycle leaves it: the A/R read, the Production report read into a posting ledger and summed into the
    store, the Data tab's A/R accounted for saved (as detection saves it), and the cycle's money checks run with the ledger
    open (meta selfcheck:money)."""
    from remitwatch import selfcheck
    os.makedirs(path, exist_ok=True)
    db = os.path.join(path, "store.sqlite")
    s = Store(db)
    er.ensure_schema(s.conn)
    s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (SALT_HEX,))
    s.conn.commit()
    lg = el.Ledger.open(os.path.join(path, "ema_ledger.sqlite"))
    try:
        p = F.write(os.path.join(path, "ar.xlsx"), F.ar_xlsx(ar_rows() if ar is None else ar,
                                                             created=dt.datetime(2026, 11, 17, 8, 0)))
        r = er.ingest_file(s, p, via="test", log=Log())
        assert r["status"] == "current", r
        if production:
            p = F.write(os.path.join(path, "prod.csv"), F.production_csv(prod_rows()))
            r = er.ingest_file(s, p, via="test", ledger=lg, log=Log())
            assert r["status"] == "current", r
            el.refresh(s, lg, parts="AB", log=Log())
            selfcheck.check_ledger(s.conn, lg, today=TODAY)
        ec.ar_accounted(s.conn, save=True)
    finally:
        lg.close()
    s.close()
    return db


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """Built once for the module; a test that changes the store works on its own copy (copied)."""
    with pytest.MonkeyPatch.context() as mp:
        _pin(mp)
        return build(str(tmp_path_factory.mktemp("collections")))


def copied(world, tmp_path) -> str:
    d = tmp_path / "w"
    d.mkdir()
    for f in ("store.sqlite", "ema_ledger.sqlite"):
        shutil.copyfile(os.path.join(os.path.dirname(world), f), d / f)
    return str(d / "store.sqlite")


def _site(monkeypatch, db, *, serverless=False, tmp=None):
    """The API on this store: a server reading the store, or a serverless host reading the dashboard's copy of it, built
    as the run builds it (cloud.save_serving) into a state folder, through a fresh ServingCopy (tests/test_ema_pages2.py)."""
    from fastapi.testclient import TestClient

    import remitwatch.api as api
    from remitwatch import api_chat, ask_collections
    api.ensure_server_schema(db)
    monkeypatch.setattr(api, "PASSWORD", "")
    monkeypatch.setattr(api, "OWNER_PASSWORD", "")
    monkeypatch.setattr(api, "SHOW_PHI", False)
    monkeypatch.setattr(api, "_FAILED", {})
    monkeypatch.setattr(api, "DB_PATH", db)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    # Ask registers the module (api_chat.TOOL_MODULES); the module's own tools, by name, whatever else a test changed
    mine = {t["name"] for t in ask_collections.TOOLS}
    monkeypatch.setattr(api_chat, "TOOLS", [t for t in api_chat.TOOLS if t["name"] not in mine] + ask_collections.TOOLS)
    monkeypatch.setattr(api_chat, "RUN", dict(api_chat.RUN, **ask_collections.RUN))
    if serverless:
        monkeypatch.setenv("REMITWATCH_TMP", str(tmp / "scratch"))
        st = LocalState(str(tmp / "state"))
        conn = sqlite3.connect(db)
        try:
            cloud.save_serving(st, conn)
        finally:
            conn.close()
        monkeypatch.setenv("REMITWATCH_STATE_DIR", str(tmp / "state"))
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    else:
        monkeypatch.setenv("REMITWATCH_MODE", "server")
    c = TestClient(api.app)
    return type("Site", (), {"c": c, "api": api, "chat": api_chat, "monkeypatch": monkeypatch, "db": db})


def ask(site, calls, question="How are our collections?", headers=None):
    """One question whose model calls the given tools (one round) and answers."""
    fake = FakeClient([([tool_use(name, args, f"t{i}") for i, (name, args) in enumerate(calls)], "tool_use"),
                       ([text("Here are the figures.")], "end_turn")])
    site.monkeypatch.setattr(site.chat, "_client", lambda: fake)
    r = site.c.post(ASK, json={"messages": [{"role": "user", "text": question}]}, headers=dict(H, **(headers or {})))
    assert r.status_code == 200, r.text
    return tool_results(fake.sent), fake


def dollars(cents):
    return round((cents or 0) / 100, 2)


def figures_of(db, *a, **kw):
    from remitwatch import practice_collections as pc
    conn = sqlite3.connect(db)
    try:
        return pc.figures(conn, *a, **kw)
    finally:
        conn.close()


# ------------------------------------------------------------------------------------------- the rules: by hand
def test_the_months_and_the_payers_add_up_to_the_hand_totals(world):
    d = figures_of(world)
    assert (d["from"], d["to"], d["today"]) == ("2025-11", "2026-11", TODAY)        # this month and the twelve before it
    p = d["production"]
    assert p["available"] and p["as_of"] == "2026-11-18" and p["days"] == 2 and p["stale"] is False and p["stale_words"] == ""
    assert (p["first_month"], p["last_month"]) == ("2026-09", "2026-11")
    assert "from September 2026 to November 2026" in p["outside_words"]           # the year asked for is mostly not on file
    assert "services from September 2026 on" in p["coverage_words"] and p["services_from"] == "2026-09"
    assert "2026-09-02" not in json.dumps(p) and "Sep 2, 2026" not in json.dumps(p)
    by = {m["month"]: m for m in d["months"]}
    assert [m["month"] for m in d["months"]] == ["2026-11", "2026-10", "2026-09"]       # newest first
    assert by["2026-11"]["partial"] is True and by["2026-10"]["partial"] is False
    want = {"2026-09": dict(charges_cents=50000, products_cents=0, ins_paid_cents=0, pat_paid_cents=0, collected_cents=0,
                            contractual_cents=0, written_off_cents=0, late_filing_cents=0),
            "2026-10": dict(charges_cents=33000, products_cents=0, ins_paid_cents=12000, pat_paid_cents=2000, collected_cents=14000,
                            contractual_cents=6000, written_off_cents=30000, late_filing_cents=0),
            "2026-11": dict(charges_cents=13000, products_cents=4000, ins_paid_cents=16000, pat_paid_cents=4000, collected_cents=20000,
                            contractual_cents=8500, written_off_cents=17500, late_filing_cents=15000)}
    for m, w in want.items():
        assert {k: by[m][k] for k in w} == w, m
    assert by["2026-10"]["by_reason"] == [{"reason": "auth", "cents": 30000}]
    assert by["2026-11"]["by_reason"] == [{"reason": "information", "cents": 2500}]          # late filing apart
    t = d["totals"]
    assert (t["charges_cents"], t["products_cents"], t["collected_cents"], t["contractual_cents"], t["written_off_cents"],
            t["late_filing_cents"], t["adjustments_cents"]) == (96000, 4000, 34000, 14500, 47500, 15000, 62000)
    for k in ("charges_cents", "ins_paid_cents", "pat_paid_cents", "collected_cents", "contractual_cents", "written_off_cents"):
        assert sum(m[k] for m in d["months"]) == t[k] == sum(r[k] for r in d["payers"]), k
    pay = {r["payer"]: r for r in d["payers"]}
    assert set(pay) == {BCBS, MEDICARE, TESTCARE, "Patient"}
    assert (pay["Patient"]["pat_paid_cents"], pay["Patient"]["products_cents"]) == (6000, 4000)
    assert (pay[BCBS]["ins_paid_cents"], pay[BCBS]["written_off_cents"]) == (12000, 30000)
    assert [r["payer"] for r in d["payers"]] == sorted(pay, key=lambda k: (-pay[k]["collected_cents"], -pay[k]["charges_cents"], k))
    assert d["reconciled"]["adds_up"] is True and d["reconciled"]["gaps"] == []
    assert "Patient payments by clinician cannot be had" in d["clinicians"]
    assert d["reasons"]["auth"] == "no authorization" and d["words"]["collected"] == "Collected"
    assert {c["id"]: c["status"] for c in d["checks"]} == {"ledger_store": "ok", "money_conservation": "ok"}


def test_the_a_r_by_age_adds_up_to_its_total_and_is_the_data_tabs(world):
    ar = figures_of(world)["ar"]
    assert ar["available"] and ar["as_of"] == "2026-11-17" and ar["days"] == 3 and not ar["stale"] and not ar["window_30"]
    party = {r["party"]: r for r in ar["by_party"]}
    ins, pat = party["insurance"], party["patient"]
    assert ins["bands"] == {"d0_30": 12000, "d31_60": 30000, "d61_90": 5500, "d91_120": 8000, "d121_plus": 4500,
                            "no_aging_date": 3300, "credits": -2500}
    assert (ins["total_cents"], ins["lines"], ins["denied_cents"]) == (60800, 7, 30000)
    assert (pat["total_cents"], pat["lines"], pat["bands"]["d0_30"], pat["bands"]["d121_plus"]) == (9000, 2, 2000, 7000)
    assert ar["adds_up"] is True
    for r in ar["by_party"] + ar["by_payer"]:
        assert sum(r["bands"].values()) == r["total_cents"]
    payers = {(r["party"], r["payer"]): r["total_cents"] for r in ar["by_payer"]}
    assert payers[("insurance", BCBS)] == 12000 + 30000 + 3300 and payers[("insurance", MEDICARE)] == 5500 + 8000 - 2500
    assert payers[("insurance", TESTCARE)] == 4500
    assert sum(v for (who, _p), v in payers.items() if who == "insurance") == ins["total_cents"]
    assert ar["by_payer"][0]["party"] == "insurance" and ar["by_payer"][-1]["party"] == "patient"
    # the Data tab's "A/R accounted for" counts the same insurance lines to the cent
    assert ar["data_tab"] == {"total_cents": 60800, "matches": True}
    assert [b["label"] for b in ar["bands"]] == ["0 to 30 days", "31 to 60 days", "61 to 90 days", "91 to 120 days",
                                                 "Over 120 days", "No aging date", "Credits (below zero)"]


def test_an_a_r_lines_age_band_is_exact_at_every_edge():
    """Days from the aging date to the pull day: 30 is the first band, 31 the second ... 120 the fourth, 121 the last; an
    aging date after the pull day is 0 days; a credit is a credit whatever its age; no date, or a date no calendar has, is
    'no aging date'; a leap day counts as a day."""
    from remitwatch import practice_collections as pc
    conn = sqlite3.connect(":memory:")
    er.ensure_schema(conn)
    as_of = "2026-11-17"
    pull = D(2026, 11, 17)
    cases = [(0, "d0_30"), (30, "d0_30"), (31, "d31_60"), (60, "d31_60"), (61, "d61_90"), (90, "d61_90"), (91, "d91_120"),
             (120, "d91_120"), (121, "d121_plus"), (3000, "d121_plus"), (-1, "d0_30")]
    rows = [((pull - dt.timedelta(days=n)).isoformat(), 100 + i) for i, (n, _b) in enumerate(cases)]
    rows += [(None, 7), ("", 9), ("2026-02-30", 11), ("2024-02-29", 13)]
    for i, (aging, cents) in enumerate(rows):
        conn.execute("INSERT INTO ema_ar (file_id, row_no, as_of, party, payer_group, aging_date, exposure_cents) "
                     "VALUES ('f', ?, ?, 'Insurance', 'Plan A', ?, ?)", (i, as_of, aging, cents))
    for i, (aging, cents) in enumerate((("2026-11-16", -500), (None, -300))):            # credits, dated or not
        conn.execute("INSERT INTO ema_ar (file_id, row_no, as_of, party, payer_group, aging_date, exposure_cents) "
                     "VALUES ('f', ?, ?, 'Insurance', 'Plan A', ?, ?)", (98 + i, as_of, aging, cents))
    got = {}
    for band, cents in conn.execute(f"SELECT {pc._BAND_SQL}, exposure_cents FROM ema_ar"):
        got[cents] = band
    for i, (n, band) in enumerate(cases):
        assert got[100 + i] == band, (n, band, got[100 + i])
    assert (got[7], got[9], got[11]) == ("no_aging_date",) * 3
    assert got[13] == "d121_plus" and got[-500] == got[-300] == "credits"
    ar = pc._ar(conn, {"ar_as_of": as_of, "ar_days": 3, "ar_fresh": True})
    (ins,) = ar["by_party"]
    assert sum(ins["bands"].values()) == ins["total_cents"] == sum(c for _a, c in rows) - 800
    assert ins["bands"]["credits"] == -800 and ins["bands"]["no_aging_date"] == 7 + 9 + 11
    conn.close()


def test_an_a_r_service_year_pulled_long_ago_is_said_in_words(tmp_path):
    """Each service year is the snapshot of the newest A/R that held it: a year no newer pull held is as old as its own pull,
    whatever the newest A/R says, and the page says so."""
    path = str(tmp_path / "two_years")
    os.makedirs(path)
    db = os.path.join(path, "store.sqlite")
    s = Store(db)
    er.ensure_schema(s.conn)
    s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (SALT_HEX,))
    s.conn.commit()
    old = [F.ar_row(claim=F.claim_id(31), link=F.link_no(31), current=50, aging=D(2026, 6, 3), svc=D(2025, 12, 1))]
    new = [F.ar_row(claim=F.claim_id(32), link=F.link_no(32), current=70, aging=D(2026, 11, 17), svc=D(2026, 11, 2), patient=1)]
    for name, rows, made in (("old.xlsx", old, dt.datetime(2026, 6, 3, 8)), ("new.xlsx", new, dt.datetime(2026, 11, 17, 8))):
        r = er.ingest_file(s, F.write(os.path.join(path, name), F.ar_xlsx(rows, created=made)), via="test", log=Log())
        assert r["status"] == "current", r
    s.close()
    ar = figures_of(db)["ar"]
    assert ar["as_of"] == "2026-11-17" and ar["days"] == 3 and ar["stale"] is True
    assert ar["stale_words"] == "The A/R for service year 2025 was pulled Jun 3, 2026, 170 days ago: its balances are as they were then."
    assert [(x["year"], x["as_of"]) for x in ar["snapshots"]] == [("2026", "2026-11-17"), ("2025", "2026-06-03")]
    assert {r["party"]: r["total_cents"] for r in ar["by_party"]} == {"insurance": 12000}


def test_the_months_the_reports_hold_are_said_by_month(monkeypatch):
    """A service-date export holds the postings for its services from its first month on (the ledger's retention counted,
    across a year end); a posted-date export holds every posting of the months it covers whole, in unbroken runs."""
    from remitwatch import practice_collections as pc
    conn = sqlite3.connect(":memory:")
    er.ensure_schema(conn)
    conn.executemany("INSERT INTO ema_report_files (file_id, report, status, scope, svc_lo, svc_hi, posted_lo, posted_hi, as_of) "
                     "VALUES (?, 'production', ?, ?, ?, ?, ?, ?, ?)",
                     [("f1", "current", "service", "2025-01-02", "2025-12-31", "2025-01-03", "2026-12-30", "2026-12-30"),
                      ("f2", "current", "posted", "2024-03-01", "2026-10-30", "2026-08-15", "2026-10-31", "2026-10-31"),
                      ("f3", "partly_replaced", "posted", "2024-05-01", "2027-01-09", "2026-12-01", "2027-01-10", "2027-01-10")])
    cov = pc._coverage(conn, "2027-01-10")
    assert cov["services_from"] == "2025-01"
    assert cov["words"] == ("They hold the postings for services from January 2025 on: a month's postings for older services are "
                            "not in EMA's reports here, so the first months hold less than EMA posted in them. In September "
                            "2026 to October 2026 and December 2026, every posting is in, whatever its service date.")
    monkeypatch.setenv("REMITWATCH_EMA_RETAIN_DAYS", "400")        # the ledger keeps 400 days of service before its newest posting
    cov = pc._coverage(conn, "2027-01-10")
    assert cov["services_from"] == "2025-12" and "services from December 2025 on" in cov["words"]
    assert pc._whole_months("2024-02-01", "2024-02-29") == ["2024-02"] and pc._whole_months("2024-02-02", "2024-03-30") == []
    assert pc._whole_months("2026-12-01", "2027-01-31") == ["2026-12", "2027-01"]
    conn.close()


def test_the_figures_equal_a_fresh_sum_of_the_posting_ledger_to_the_cent(world, tmp_path):
    from remitwatch import practice_collections as pc
    db = copied(world, tmp_path)
    lg = el.Ledger.open(os.path.join(os.path.dirname(db), "ema_ledger.sqlite"))
    conn = sqlite3.connect(db)
    try:
        rec = pc.reconcile_ledger(conn, lg.conn)
        assert rec["adds_up"] is True and rec["off"] == [] and rec["cents"] == 0 and rec["cells"] >= 7
        # the ledger's own sums, independently: what was posted in November, to the cent
        nov = lg.conn.execute("""SELECT SUM(COALESCE(ins_paid, 0)), SUM(COALESCE(pat_paid, 0)), SUM(COALESCE(charges, 0)),
                                        SUM(COALESCE(contractual, 0) + COALESCE(noncontractual, 0))
                                 FROM postings WHERE posted >= '2026-11-01' AND posted < '2026-12-01'""").fetchone()
        m = {r["month"]: r for r in pc.figures(conn)["months"]}["2026-11"]
        assert nov == (m["ins_paid_cents"], m["pat_paid_cents"], m["charges_cents"], m["adjustments_cents"])
        # one cent the store holds that the ledger does not: found, by month, payer and figure
        conn.execute("UPDATE ema_months SET cents = cents + 1 WHERE measure = 'ins_paid' AND month = '2026-10'")
        conn.commit()
        rec = pc.reconcile_ledger(conn, lg.conn)
        assert rec["adds_up"] is False and rec["cents"] == 2          # insurance paid and collected, a cent each
        assert {(o["month"], o["payer"], o["what"], o["store_cents"] - o["ledger_cents"]) for o in rec["off"]} == {
            ("2026-10", BCBS, "ins_paid_cents", 1), ("2026-10", BCBS, "collected_cents", 1)}
    finally:
        conn.close()
        lg.close()


def test_money_no_rule_places_is_a_gap_with_its_amount_never_a_silent_drop(world, tmp_path):
    db = copied(world, tmp_path)
    conn = sqlite3.connect(db)
    try:
        # the ledger's own late-filing total no longer matches its pieces, and a measure no rule knows holds money
        conn.execute("UPDATE ema_months SET cents = cents + 700 WHERE measure = 'timely' AND month = '2026-11'")
        conn.execute("INSERT INTO ema_months (month, payer, measure, detail, cents, rows) VALUES ('2026-10', ?, 'refund', '', 4200, 1)",
                     (P["bcbs"],))
        conn.commit()
    finally:
        conn.close()
    d = figures_of(db)
    rec = d["reconciled"]
    assert rec["adds_up"] is False
    assert {(g["month"], g["payer"], g["cents"]) for g in rec["gaps"]} == {("2026-11", MEDICARE, 700), ("2026-10", BCBS, 4200)}
    assert "do not add up" in rec["words"] and "$49.00" in rec["words"]
    # the figures themselves stay what was placed: nothing invented, nothing dropped silently
    assert {m["month"]: m["late_filing_cents"] for m in d["months"]}["2026-11"] == 15000


def test_a_stale_report_is_said_in_words(world, monkeypatch):
    monkeypatch.setattr(runtime, "_utc_now", lambda: NOW + dt.timedelta(days=30))
    d = figures_of(world)
    p, ar = d["production"], d["ar"]
    assert p["stale"] is True and p["stale_words"] == ("EMA's Production report is 32 days old (its newest posting is from "
                                                       "Nov 18, 2026): money posted since then is not in these figures.")
    assert ar["stale"] is True and "33 days old (pulled Nov 17, 2026)" in ar["stale_words"]
    assert (d["from"], d["to"]) == ("2025-12", "2026-12") and d["months"][0]["month"] == "2026-11"
    assert "from September 2026 to November 2026" in p["outside_words"]


# ------------------------------------------------------------------------------------- the route, on both hosts
def test_the_route_is_the_panels_figures_on_the_store_and_on_the_dashboard_copy(world, tmp_path, monkeypatch):
    server = _site(monkeypatch, world)
    r = server.c.get("/api/collections")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    got = r.json()
    assert got == json.loads(json.dumps(figures_of(world)))
    span = server.c.get("/api/collections?from=2026-10&to=2026-11").json()
    assert [m["month"] for m in span["months"]] == ["2026-11", "2026-10"] and span["production"]["outside_words"] == ""
    assert server.c.get("/api/collections?from=2026-11&to=2026-10").json()["months"] == span["months"]     # turned round
    for bad in ("2026-13", "2026-1", "March", "２０２６-03", "2026-10-01", "2026-00"):
        assert server.c.get("/api/collections", params={"from": bad}).status_code == 422, bad
        assert server.c.get("/api/collections", params={"to": bad}).status_code == 422, bad
    flat = json.dumps(got)
    for s in [x for x in SECRETS if x not in F.SECRET_DATES]:
        assert s not in flat, s
    # the serverless site reads the dashboard's copy: the same figures
    cloud_site = _site(monkeypatch, world, serverless=True, tmp=tmp_path / "vercel")
    copy = cloud_site.c.get("/api/collections").json()
    assert copy == got
    assert cloud_site.c.get("/api/collections?from=2026-10&to=2026-11").json() == span


def test_the_route_needs_the_sign_in_as_the_rest_of_the_results_tab(world, monkeypatch):
    import base64
    site = _site(monkeypatch, world)
    monkeypatch.setattr(site.api, "PASSWORD", "a-long-invented-test-password-42")
    monkeypatch.setattr(site.api, "OWNER_PASSWORD", OWNER_PW)
    assert site.c.get("/api/collections").status_code == 401
    auth = {"Authorization": "Basic " + base64.b64encode(f"{site.api.USERNAME}:a-long-invented-test-password-42".encode()).decode()}
    r = site.c.get("/api/collections", headers=auth)
    assert r.status_code == 200 and r.json()["totals"]["collected_cents"] == 34000      # no owner's password: the Results tab's rule


def test_a_site_that_does_not_read_production_says_so_and_shows_no_zero(tmp_path, monkeypatch):
    """The serverless site reads only EMA's A/R (ema_reports.switch): its months cannot be had, said in words; its A/R by
    age is there. A 30-day A/R export is said in words too. The server with no Production report says none was read."""
    window = [F.ar_row(claim=F.claim_id(21), link=F.link_no(21), current=110, aging=D(2026, 11, 10), svc=D(2026, 11, 3)),
              F.ar_row(claim=F.claim_id(22), link=F.link_no(22), current=0, denial=90, status="Denied", aging=D(2026, 7, 1),
                       svc=D(2026, 6, 25), patient=1)]
    db = build(str(tmp_path / "ar_only"), production=False, ar=window)
    server = _site(monkeypatch, db)
    d = server.c.get("/api/collections").json()
    assert d["production"]["available"] is False and "No Production report from EMA has been read yet" in d["production"]["why"]
    assert d["months"] == [] and d["payers"] == [] and d["totals"] is None
    assert d["ar"]["window_30"] is True and "only lines with activity in the last 30 days" in d["ar"]["window_words"]
    cloud_site = _site(monkeypatch, db, serverless=True, tmp=tmp_path / "vercel")
    c = cloud_site.c.get("/api/collections").json()
    assert c["production"]["available"] is False and c["totals"] is None
    assert c["production"]["why"].startswith("This site reads EMA's A/R report only, not its Production report")
    ins = {r["party"]: r for r in c["ar"]["by_party"]}["insurance"]
    assert ins["total_cents"] == 20000 and ins["bands"]["d0_30"] == 11000 and ins["bands"]["d121_plus"] == 9000
    (err, got), = ask(cloud_site, [("collections", {})])[0]
    assert not err and got["production"] == {"available": False, "why": c["production"]["why"], "instead": ask_collections.INSTEAD}
    assert "view=payments_by_month" in ask_collections.INSTEAD        # (told only that it is not here, Ask went looking through the tables)
    assert "totals" not in got and "months" not in got and got["ar"]["by_party"][0]["total"] == 200.0
    assert got["ar"]["window_words"] == c["ar"]["window_words"]


def test_a_store_with_no_ema_report_at_all_answers_in_words(tmp_path, monkeypatch):
    db = str(tmp_path / "bare.sqlite")
    Store(db).close()
    site = _site(monkeypatch, db)
    d = site.c.get("/api/collections").json()
    assert d["production"]["available"] is False and d["ar"]["available"] is False and d["totals"] is None
    assert "No A/R report from EMA has been read yet" in d["ar"]["why"]


# ------------------------------------------------------------------------------------------------------- Ask
def test_the_tool_gives_the_panels_figures_in_dollars(world, monkeypatch):
    site = _site(monkeypatch, world)
    page = site.c.get("/api/collections").json()
    span = site.c.get("/api/collections?from=2026-10&to=2026-11").json()
    results, fake = ask(site, [("collections", {}), ("collections", {"from": "2026-10", "to": "2026-11", "by": "payer"})],
                        question="What were our total collections last month, insurance and patients together?")
    (e1, by_month), (e2, by_payer) = results
    assert not e1 and not e2, results

    def same(tool_row, page_row):
        assert tool_row["charges"] == dollars(page_row["charges_cents"])
        assert tool_row["of_which_products"] == dollars(page_row["products_cents"])
        assert tool_row["insurance_paid"] == dollars(page_row["ins_paid_cents"])
        assert tool_row["patient_paid"] == dollars(page_row["pat_paid_cents"])
        assert tool_row["collected"] == dollars(page_row["collected_cents"])
        assert tool_row["contractual"] == dollars(page_row["contractual_cents"])
        assert tool_row["written_off"] == dollars(page_row["written_off_cents"])
        assert tool_row["of_which_late_filing"] == dollars(page_row["late_filing_cents"])
        assert tool_row["written_off_by_reason"] == {page["reasons"][r["reason"]]: dollars(r["cents"]) for r in page_row["by_reason"]}
    assert (by_month["from"], by_month["to"]) == (page["from"], page["to"])
    same(by_month["totals"], page["totals"])
    assert [m["month"] for m in by_month["months"]] == [m["month"] for m in page["months"]]
    for t, p in zip(by_month["months"], page["months"]):
        same(t, p)
        assert t["partial"] == p["partial"]
    assert by_month["totals"]["collected"] == 340.0 and by_month["months"][1]["written_off_by_reason"] == {"no authorization": 300.0}
    assert by_month["production"]["as_of"] == "2026-11-18" and by_month["production"]["days_old"] == 2
    assert by_month["production"]["outside_words"] == page["production"]["outside_words"]
    assert by_month["adds_up"] is True and "Patient payments by clinician cannot be had" in by_month["clinicians"]
    assert [c["status"] for c in by_month["ledger_checks"]] == ["ok", "ok"]
    same(by_payer["totals"], span["totals"])
    assert [r["payer"] for r in by_payer["payers"]] == [r["payer"] for r in span["payers"]]
    for t, p in zip(by_payer["payers"], span["payers"]):
        same(t, p)
    # the A/R: the panel's bands, by party and (insurance's, as the panel draws it) by payer, in dollars, in the panel's words
    ar = page["ar"]
    assert by_month["ar"]["as_of"] == ar["as_of"] and by_month["ar"]["days_old"] == ar["days"]
    labels = {b["key"]: b["label"] for b in ar["bands"]}
    for t, p in zip(by_payer["ar"]["by_party"], ar["by_party"]):
        assert t["party"] == p["party"] and t["total"] == dollars(p["total_cents"]) and t["lines"] == p["lines"]
        assert t["by_age"] == {labels[k]: dollars(v) for k, v in p["bands"].items() if v}
    assert [(r["party"], r["payer"], r["total"]) for r in by_payer["ar"]["by_payer"]] == [
        (r["party"], r["payer"], dollars(r["total_cents"])) for r in ar["by_payer"] if r["party"] == "insurance"]
    assert {r["party"] for r in by_month["ar"]["by_payer"]} == {"insurance"}           # the panel's Insurance A/R by payer
    assert by_month["ar"]["same_as_the_data_tabs_insurance_a_r"] is True
    # what the model was told about the tool
    (tool,) = [t for t in fake.sent[0]["tools"] if t["name"] == "collections"]
    assert tool["input_schema"]["additionalProperties"] is False and "Patient payments by clinician cannot be had" in tool["description"]


STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "remitwatch", "static")


def panel_payers() -> int:
    """How many payer groups the Collections panel draws before its one line for the rest (static/results.js)."""
    import re
    with open(os.path.join(STATIC, "results.js"), encoding="utf-8") as fh:
        return int(re.search(r"const RS_COLL_PAYERS = (\d+);", fh.read()).group(1))


def test_long_lists_are_the_panels_own_with_its_line_for_the_rest(world, tmp_path, monkeypatch):
    """The Collections panel draws every month of the span, its first RS_COLL_PAYERS payer groups (static/results.js) and
    one line for the rest: "8 more payers collected $X", "N more payers hold $X of the insurance A/R". The tool listed 15
    payer groups, summed the rest's charges too, and cut the months at 25 with their sum: figures the panel does not show
    (the review of 8 Dec 2026). It lists what the panel lists, in the panel's order, with the panel's line for the rest."""
    db = copied(world, tmp_path)
    conn = sqlite3.connect(db)
    try:
        # thirty more invented payers and thirty more months, each with a dollar collected
        conn.executemany("INSERT INTO ema_months (month, payer, measure, detail, cents, rows) VALUES (?, ?, 'ins_paid', '', 100, 1)",
                         [(f"2026-1{i % 2}", f"Invented Plan {i:02d}", ) for i in range(30)])
        conn.executemany("INSERT INTO ema_months (month, payer, measure, detail, cents, rows) VALUES (?, ?, 'ins_paid', '', 100, 1)",
                         [(f"{2023 + i // 12}-{i % 12 + 1:02d}", P["bcbs"]) for i in range(30)])
        # and thirty more invented insurance payer groups owed on the A/R, $1 to $30 each, ten days old when it was pulled
        file_id, as_of, last = conn.execute("SELECT file_id, as_of, MAX(row_no) FROM ema_ar").fetchone()
        conn.executemany("""INSERT INTO ema_ar (file_id, row_no, as_of, svc_year, svc, party, payer_group, balance_cents,
                                                exposure_cents, aging_date)
                            VALUES (?, ?, ?, '2026', '2026-11-02', 'Insurance', ?, ?, ?, '2026-11-07')""",
                         [(file_id, last + 1 + i, as_of, f"Invented Plan {i:02d}", 100 * (i + 1), 100 * (i + 1)) for i in range(30)])
        conn.commit()
    finally:
        conn.close()
    site = _site(monkeypatch, db)
    span = {"from": "2023-01", "to": "2026-11"}
    (e1, months), (e2, payers) = ask(site, [("collections", span), ("collections", dict(span, by="payer"))])[0]
    page = site.c.get("/api/collections?from=2023-01&to=2026-11").json()
    assert not e1 and not e2, (months, payers)
    n = panel_payers()
    # every month the panel lists, newest first, none left out
    assert len(page["months"]) == 47 and [m["month"] for m in months["months"]] == [m["month"] for m in page["months"]]
    assert "older_months_left_out" not in months
    # the panel's first n payer groups in its order, then its line for the rest: how many, and what they collected
    rest = page["payers"][n:]
    assert rest and [r["payer"] for r in payers["payers"]] == [r["payer"] for r in page["payers"][:n]]
    assert payers["other_payers"] == {"payers": len(rest), "collected": dollars(sum(r["collected_cents"] for r in rest))}
    assert round(sum(r["collected"] for r in payers["payers"]) + payers["other_payers"]["collected"], 2) == payers["totals"]["collected"]
    # the insurance A/R by payer group: the panel's first n in its order, then its line for the rest
    ins = [r for r in page["ar"]["by_payer"] if r["party"] == "insurance"]
    assert len(ins) > n
    for got in (months, payers):
        assert [(r["payer"], r["total"]) for r in got["ar"]["by_payer"]] == [(r["payer"], dollars(r["total_cents"])) for r in ins[:n]]
        assert got["ar"]["other_payers"] == {"payers": len(ins[n:]), "total": dollars(sum(r["total_cents"] for r in ins[n:]))}


def test_a_span_longer_than_one_answer_lists_names_the_months_left_out_never_their_sum(world, tmp_path, monkeypatch):
    """A span of more months than one answer lists (ask_collections.MAX_MONTHS: more than the Production ledger keeps):
    the newest, as the panel lists them, and how many older months the panel lists besides, in words; never a sum of
    them, which the panel does not show. The totals are the whole span's, as the panel's are."""
    from remitwatch import ask_collections
    db = copied(world, tmp_path)
    conn = sqlite3.connect(db)
    try:
        conn.execute("INSERT INTO ema_months (month, payer, measure, detail, cents, rows) VALUES ('2010-01', ?, 'ins_paid', '', 100, 1)",
                     (P["bcbs"],))
        conn.commit()
    finally:
        conn.close()
    site = _site(monkeypatch, db)
    (err, got), = ask(site, [("collections", {"from": "2010-01", "to": "2026-11"})])[0]
    page = site.c.get("/api/collections?from=2010-01&to=2026-11").json()
    cap = ask_collections.MAX_MONTHS
    assert not err and len(page["months"]) == 203 > cap, got
    assert [m["month"] for m in got["months"]] == [m["month"] for m in page["months"][:cap]]
    left = got["older_months_left_out"]
    assert left["months"] == 203 - cap and set(left) == {"months", "words"} and "panel" in left["words"], left
    assert got["totals"]["collected"] == dollars(page["totals"]["collected_cents"])


def test_nothing_patient_level_reaches_the_model(world, monkeypatch):
    site = _site(monkeypatch, world)
    calls = [("collections", {}), ("collections", {"by": "payer"}), ("collections", {"from": "2026-09", "to": "2026-11"})]
    results, fake = ask(site, calls)
    assert all(not err for err, _got in results)
    seen = fake.seen()
    for s in SECRETS:
        assert s not in seen, s
    for _err, got in results:
        flat = json.dumps(got)
        for s in SECRETS:
            assert s not in flat, s
    # only the fields the tool builds: no cents, no keys of a row
    assert "_cents" not in json.dumps([g for _e, g in results]) and "claim" not in json.dumps([g for _e, g in results]).lower()


def test_no_owners_password_is_needed_with_one_set_or_without(world, monkeypatch):
    """The Results tab is everyone's who signs in, so the tool is too: the same figures whether the owner's password is set
    and not sent, or sent."""
    site = _site(monkeypatch, world)
    (err0, open_), = ask(site, [("collections", {})])[0]
    monkeypatch.setattr(site.api, "OWNER_PASSWORD", OWNER_PW)
    (err1, locked), = ask(site, [("collections", {})])[0]
    (err2, sent), = ask(site, [("collections", {})], headers={"X-Owner-Password": OWNER_PW})[0]
    assert not err0 and not err1 and not err2 and open_ == locked == sent
    assert locked["totals"]["collected"] == 340.0


@pytest.mark.parametrize("args", [{"from": "March"}, {"to": "2026-13"}, {"from": "２０２６-01"}, {"from": "2026-10-01"},
                                  {"by": "week"}, {"party": "everyone"}, {"party": "patient"}, {"payer": "Testcare Health"},
                                  {"from": 202611}, {"to": "2026-1\n"},
                                  {"from": "x" * 500}])
def test_a_bad_input_is_told_to_the_model_never_a_500(world, monkeypatch, args):
    site = _site(monkeypatch, world)
    (err, got), = ask(site, [("collections", args)])[0]
    assert err is True and got["error"] and "Traceback" not in got["error"]


@pytest.mark.parametrize("month", ["0000-01", "0000-06", "0000-12"])
def test_a_last_month_of_the_year_0000_is_answered_as_the_panel_answers_it(world, monkeypatch, month):
    """'0000-06' is written as a month (MONTH_PATTERN), and the panel's route answers it. The tool works the months out
    where the panel does, once (practice_collections.figures with the months as asked), so its answer is the panel's
    own (the review of 7 Dec 2026: the tool worked the span out first, handed the result back, and the ValueError of the
    second reading failed the whole question with a 502)."""
    site = _site(monkeypatch, world)
    r = site.c.get("/api/collections", params={"to": month})
    assert r.status_code == 200, r.text
    (err, got), = ask(site, [("collections", {"to": month})])[0]
    assert not err, got
    assert (got["from"], got["to"]) == (r.json()["from"], r.json()["to"])


def test_the_a_r_by_payer_group_is_insurances_as_the_panel_draws_it(world, monkeypatch):
    """The Collections panel draws the A/R by payer group for insurance only, and patients' A/R as one row by who owes it
    ("the dashboard is the answer": Ask's figure is one a page shows). The tool gives the same, and a call that asks for
    patients' A/R by payer group is told so in words (the review of 7 Dec 2026: party=patient or both sent it)."""
    site = _site(monkeypatch, world)
    page = site.c.get("/api/collections").json()
    assert {r["party"] for r in page["ar"]["by_payer"]} == {"insurance", "patient"}      # the route holds both; the panel draws one
    ins = [r for r in page["ar"]["by_payer"] if r["party"] == "insurance"]
    (err, got), = ask(site, [("collections", {"by": "payer"})])[0]
    assert not err, got
    assert [(r["party"], r["payer"], r["total"]) for r in got["ar"]["by_payer"]] == [("insurance", r["payer"], dollars(r["total_cents"])) for r in ins]
    assert [(r["party"], r["total"]) for r in got["ar"]["by_party"]] == [(r["party"], dollars(r["total_cents"])) for r in page["ar"]["by_party"]]
    for party in ("patient", "both"):
        (err, words), = ask(site, [("collections", {"party": party})])[0]
        assert err is True and "insurance" in words["error"] and "by_party" in words["error"], words
    (tool,) = [t for t in site.chat.TOOLS if t["name"] == "collections"]
    assert set(tool["input_schema"]["properties"]) == {"from", "to", "by"}


def test_the_tool_on_the_serverless_sites_copy_gives_the_servers_figures(world, tmp_path, monkeypatch):
    server = _site(monkeypatch, world)
    (e1, a), = ask(server, [("collections", {"by": "payer"})])[0]
    cloud_site = _site(monkeypatch, world, serverless=True, tmp=tmp_path / "vercel")
    (e2, b), = ask(cloud_site, [("collections", {"by": "payer"})])[0]
    assert not e1 and not e2 and a == b and a["totals"]["collected"] == 340.0


# ----------------------------------------------------------------------------------------------------- the panel
PANEL_JS = r"""
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /function qs\([^\n]*\n/].map(re => grab(html, re)).join('\n');
const ctx = { console, state: {}, $: () => null, document: { querySelector: () => null, querySelectorAll: () => [] }, api: async () => ({}) };
vm.createContext(ctx);
vm.runInContext(helpers + read('results.js'), ctx);
const pages = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
console.log(JSON.stringify({ full: ctx.rsCollHtml(pages.full), stale: ctx.rsCollHtml(pages.stale), none: ctx.rsCollHtml(pages.none),
  failed: ctx.rsCollHtml(null) }));
"""


def test_the_panel_draws_the_routes_figures_and_says_what_cannot_be_had(world, tmp_path, monkeypatch):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    site = _site(monkeypatch, world)
    full = site.c.get("/api/collections").json()
    monkeypatch.setattr(runtime, "_utc_now", lambda: NOW + dt.timedelta(days=30))
    stale = site.c.get("/api/collections").json()
    db = build(str(tmp_path / "ar_only"), production=False)
    none = _site(monkeypatch, db, serverless=True, tmp=tmp_path / "vercel").c.get("/api/collections").json()
    pages = tmp_path / "pages.json"
    pages.write_text(json.dumps({"full": full, "stale": stale, "none": none}), encoding="utf-8")
    script = tmp_path / "panel.js"
    script.write_text(PANEL_JS, encoding="utf-8")
    static = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "remitwatch", "static")
    res = subprocess.run([node, str(script), static, str(pages)], capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr[-3000:]
    out = json.loads(res.stdout)
    f = out["full"]
    assert "<h2>Collections</h2>" in f and "<b>$340 collected</b>" in f and "insurance $280, patients $60" in f
    assert "on charges of $960 (products $40)" in f and "written off $475, of which late filing $150" in f
    assert "November 2026" in f and "(to Nov 18, 2026)" in f and 'title="Exactly $200.00"' in f
    assert "No authorization" in f and "Information missing" in f and "Late filing" in f
    assert "Insurance A/R by payer" in f and "0 to 30 days" in f and "Over 120 days" in f and "$608" in f
    assert "the Data tab's A/R accounted for, to the cent" in f and "Patient payments by clinician cannot be had" in f
    assert "warnbox" not in f
    assert 'class="warnbox">EMA&#39;s Production report is 32 days old' in out["stale"] or \
        'class="warnbox">EMA\'s Production report is 32 days old' in out["stale"]
    assert "33 days old (pulled Nov 17, 2026)" in out["stale"]
    n = out["none"]
    assert "This site reads EMA" in n and "collected</b>" not in n and "Month posted" not in n and "$0" not in n.split("A/R by age")[0]
    assert "could not be read just now" in out["failed"]
    for page in out.values():
        assert "\u2014" not in page and "style=" not in page


@pytest.mark.parametrize("serverless", [False, True])
def test_a_span_ending_in_the_year_0000_is_said_in_months(world, tmp_path, monkeypatch, serverless):
    """collections with only to=0000-01 (a month MONTH_PATTERN takes) answered from '-001-01', no month at all
    (practice_collections.span shifted the default start below the year 0000); the panel's route did the same."""
    site = _site(monkeypatch, copied(world, tmp_path), serverless=serverless, tmp=tmp_path)
    for to, start in (("0000-01", "0000-01"), ("0000-12", "0000-01"), ("0001-03", "0000-03")):
        (err, got), = ask(site, [("collections", {"to": to})])[0]
        assert not err and (got["from"], got["to"]) == (start, to), got
        page = site.c.get("/api/collections", params={"to": to}, headers=H).json()
        assert (page["from"], page["to"]) == (start, to), page
