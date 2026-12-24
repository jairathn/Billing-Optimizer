"""The owner's contract questions put together on the lists that hold them (remitwatch/contract_questions.py): one group for each price list
and kind of question. It is only how a list shows them, so every total is what it was and every item is still found. The page in a browser is
tests/contract_questions_page.js. Everything here is invented: the insurer map's practice (tests/imap_world.py) with items written beside it."""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.request

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from remitwatch import contract_questions as cq, detect, insurer_map as im, runtime  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests import imap_world as world, test_ema_pages2 as P2  # noqa: E402

NODE = shutil.which("node")
BROWSER = bool(NODE) and subprocess.run([NODE, "-e", "require('playwright')"], capture_output=True).returncode == 0
GAP, MA = im.CONTRACT_SIGNALS
NOWHERE = "Harbor Test, Health & Life"                                   # a payer with no list on the map
APART, SINCE = "Aetna#plan:1f", "Aetna#plan:7c"                         # schedules read apart from Aetna's own: on the map, and since it was made
# the contract questions: (payer, signal, code, year, clinician, cents, state)
QUESTIONS = [("Aetna", GAP, "99214", "2026", "physician", 90_000, "work_now"), ("Aetna", GAP, "99214", "2025", "physician", 50_000, "work_now"),
             ("Aetna", GAP, "99213", "2025", "nonphysician", 7_000, "work_now"), ("Aetna", GAP, "17000", "2026", "physician", 3_000, "waiting"),
             ("Cigna", GAP, "11102", "2026", "physician", 40_000, "work_now"), ("Cigna", GAP, "99213", "2026", "physician", 30_000, "work_now"),
             ("Aetna Medicare Advantage", MA, "99213", "2026", "physician", 20_000, "work_now"),
             (NOWHERE, GAP, "99213", "2026", "physician", 10_000, "work_now"), (NOWHERE, MA, "99213", "2026", "physician", 5_000, "work_now"),
             (SINCE, GAP, "99213", "2026", "physician", 4_000, "work_now"), (None, GAP, None, None, None, None, "work_now"),
             (APART, GAP, "99213", "2026", "physician", 6_000, "work_now")]
LATER = {3, 5}          # those detection asked after the map was made: it does not hold them, and their payers' names lead to their lists
# and beside them the owner's other questions and the billers' items
OTHERS = [("Aetna", "FEE_SKIM", None, "2026", None, 60_000, "work_now"), ("Cigna", "PROVIDER_RATE_GAP", "99213", "2026", None, 1_000, "work_now"),
          ("Aetna", "DENIED_OTHER", "99214", "2026", "physician", 11_000, "work_now"), ("Cigna", "DENIED_AUTH", "99213", "2026", "physician", 9_000, "work_now"),
          ("Humana", "UNDERPAID_VS_OWN_RATE", "11102", "2026", "physician", 2_000, "work_now")]
CATEGORY = {GAP: "contract", MA: "contract", "PROVIDER_RATE_GAP": "contract", "FEE_SKIM": "fees", "TAKEBACK": "fees", "UNDERPAID_VS_OWN_RATE": "underpayment"}
SORTS = ("likely", "value", "shortfall", "deadline", "payer_money", "payer", "date", "paid")
LIST = {"category": "denial,bundling,downcoding,underpayment,owner", "live": 1, "state": "todo", "status": "all", "limit": 500, "owner_last": 1}


def fid(n: int) -> str:
    return f"{n:04x}".rjust(24, "c")


def items(questions, others) -> list[dict]:
    return [{"finding_id": fid(n), "signal": signal, "category": CATEGORY.get(signal, "denial"), "severity": "medium", "actionable": "renegotiate" if signal in (GAP, MA) else "review",
             "title": f"{(payer or 'A payer').partition('#')[0]} pays {code} below Medicare ({year}, {tier}, 60 lines)", "payer_group": payer, "payer_name": payer,
             "payer_kind": "commercial", "procedure_code": code, "year": year, "provider_tier": tier, "shortfall_cents": cents, "expected_value_cents": cents,
             "status": "open", "work_state": state, "stale": 0, "source": "835", "first_seen": "2026-11-02T10:00:00", "last_seen": "2026-12-11T10:00:00",
             "item_flags": "radiation" if code == "77401" else "",
             "line_key": f"line-{n}" if signal not in detect.OWNER_WORK_SIGNALS else None, "service_date": "2026-11-02" if signal not in detect.OWNER_WORK_SIGNALS else None}
            for n, (payer, signal, code, year, tier, cents, state) in enumerate([*questions, *others])]


def fill(conn, questions, others=tuple(OTHERS)) -> None:
    """The practice of the map with these items: no other finding, and the map's own list of items following them."""
    world.write_rows(conn)
    conn.execute("DELETE FROM findings")
    conn.execute("DELETE FROM imap_items")
    world._insert(conn, "findings", items(questions, others))
    conn.execute("INSERT INTO imap_lists (list_id, base, name, apart, plans) VALUES ('ffffffffffff', 'Aetna', 'Aetna commercial HMO', 1, 1)")
    lists = {base: i for i, base in conn.execute("SELECT list_id, base FROM imap_lists WHERE NOT apart")} | {APART: "ffffffffffff"}
    conn.executemany("INSERT INTO imap_items (finding_id, plan_id, list_id, code, signal) VALUES (?, NULL, ?, ?, ?)",
                     [(fid(n), lists[q[0]], q[2], q[1]) for n, q in enumerate(questions) if q[0] in lists and n not in LATER])
    conn.commit()


@pytest.fixture(autouse=True)
def _day(monkeypatch):
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime.fromisoformat(world.TODAY + "T18:00:00+00:00"))


@pytest.fixture(params=["server", "serverless"])
def site(request, tmp_path, monkeypatch):
    """site(questions): the app over the practice with these contract questions, as each host serves it: a server from its file; the
    serverless site, which has no map, from the copy made of the compact image."""
    def make(questions):
        folder = tmp_path / str(len(questions))
        folder.mkdir()
        db = str(folder / "s.sqlite")
        if request.param == "server":
            st = Store(db)
            fill(st.conn, questions)
            st.close()
            return P2._site(monkeypatch, db)
        st = Store(":memory:", compact=True)
        fill(st.conn, questions)
        with sqlite3.connect(db) as file:
            st.conn.backup(file)
        file.close()
        st.close()
        return P2._site(monkeypatch, db, serverless=True, tmp=folder)
    make.host = request.param
    return make


def get(c, **ask) -> dict:
    r = c.get("/api/findings", params=LIST | ask)
    assert r.status_code == 200, r.text
    return r.json()


def grouped(answer: dict) -> list[dict]:
    return [r for g in answer["questions"] for r in g["items"]]


@pytest.mark.parametrize("n", [0, 1, len(QUESTIONS)])
def test_no_item_amount_or_total_changes(site, n):
    """With no contract question, with one, with many: the list's totals are what they were, and the rows and the groups hold each item of
    the list once, as it was, in every order and under every filter."""
    c = site(QUESTIONS[:n][::-1])            # (written the least money first, so that no order is by chance that of the ids)
    for ask in [{"sort": s} for s in SORTS] + [{"payer": "Aetna"}, {"payer": "Cigna", "signal": GAP}, {"code": "99213"}, {"q": "99214"}, {"owner": "only"}, {"owner": "out"},
                                               {"state": "waiting"}, {"state": ""}, {"category": "underpayment,owner"}, {"min": "100"}, {"flags_last": 1}, {"deadline": "valid"}]:
        was, now = get(c, **ask), get(c, **ask, questions="all")
        assert {k: v for k, v in now.items() if k not in ("questions", "listed", "items")} == {k: v for k, v in was.items() if k != "items"}, ask
        both = now["items"] + grouped(now)
        assert sorted(both, key=lambda r: r["finding_id"]) == sorted(was["items"], key=lambda r: r["finding_id"]), ask
        assert not [r for r in now["items"] if r["signal"] in (GAP, MA)] and all(r["signal"] == g["signal"] for g in now["questions"] for r in g["items"])
        assert now["listed"] == len(now["items"]) and now["listed"] + sum(g["n"] for g in now["questions"]) == now["total"] == len(was["items"])
        own = [r for r in was["items"] if r["signal"] in (GAP, MA)]
        assert sum(g["cents"] for g in now["questions"]) == sum(r["shortfall_cents"] or 0 for r in own)
        order = [r["finding_id"] for r in was["items"]]
        for part in [now["items"], *(g["items"] for g in now["questions"])]:         # each part keeps the list's order
            assert [r["finding_id"] for r in part] == sorted((r["finding_id"] for r in part), key=order.index), ask
        assert (n > 0) or now["questions"] == []


def test_one_group_for_each_price_list_and_kind_of_question(site):
    """Named by its price list, with its codes, its items, the years and the money; its largest plan is where its prices are. A list the
    map does not know goes by the payer's name, as every list does on the site without a map."""
    c = site(QUESTIONS)
    got = get(c, questions="shut", state="")["questions"]
    on_the_map = {"Aetna", "Cigna", "Aetna Medicare Advantage"} if site.host == "server" else set()
    assert [(g["name"], g["signal"], g["n"], g["codes"], g["years"], g["cents"]) for g in got] == [
        ("Aetna", GAP, 4, 3, ["2025", "2026"], 150_000), ("Cigna", GAP, 2, 2, ["2026", "2026"], 70_000), ("Aetna Medicare Advantage", MA, 1, 1, ["2026", "2026"], 20_000),
        (NOWHERE, GAP, 1, 1, ["2026", "2026"], 10_000),
        ("Aetna commercial HMO" if on_the_map else "Aetna, a plan with fees of its own", GAP, 1, 1, ["2026", "2026"], 6_000), (NOWHERE, MA, 1, 1, ["2026", "2026"], 5_000),
        ("Aetna, a plan with fees of its own", GAP, 1, 1, ["2026", "2026"], 4_000), ("Payer not known", GAP, 1, 1, [], 0)]
    assert len({g["key"] for g in got}) == len(got) and all(set(g["key"]) <= set("0123456789abcdef-") for g in got)
    assert all(g["items"] == [] for g in got)
    assert {g["name"] for g in got if g["plan_id"]} == on_the_map
    tables = world.tables()
    rows = {p["plan_id"]: p for p in tables["imap_plans"]}
    money = {p: sum(u["year_allowed_cents"] or 0 for u in tables["imap_uses"] if u["plan_id"] == p) for p in rows}
    for g in (g for g in got if g["plan_id"]):
        on = rows[g["plan_id"]]["list_id"]
        assert not rows[g["plan_id"]]["fold"] and money[g["plan_id"]] == max(money[p] for p in rows if rows[p]["list_id"] == on and not rows[p]["fold"]), g["name"]
        assert g["key"].startswith(on)


def test_only_the_groups_asked_for_come_with_their_items(site):
    c = site(QUESTIONS)
    got = get(c, questions="shut")["questions"]
    first, third = got[0]["key"], got[2]["key"]
    now = get(c, questions=f"{third},{first},nothing-1,'")
    assert [g["key"] for g in now["questions"] if g["items"]] == [first, third] and [g["n"] for g in now["questions"]] == [g["n"] for g in got]
    assert [len(g["items"]) for g in now["questions"] if g["items"]] == [got[0]["n"], got[2]["n"]]
    # a page of the list counts the rows alone, and no other caller's answer changes
    page = get(c, questions=first, limit=2, offset=1)
    rows = get(c, questions=first)["items"]
    assert page["items"] == rows[1:3] and len(page["questions"][0]["items"]) == got[0]["n"] and page["listed"] == len(rows)
    for plain in (get(c), get(c, questions=""), c.get("/api/findings", params={**LIST, "owner_last": 0, "questions": "all"}).json()):
        assert "questions" not in plain and "listed" not in plain and len(plain["items"]) == plain["total"]
    assert c.get("/api/findings", params={**LIST, "questions": "x" * 4001}).status_code == 422


@pytest.fixture(params=["file", "compact"])
def conn(request, tmp_path):
    st = Store(str(tmp_path / "s.sqlite")) if request.param == "file" else Store(":memory:", compact=True)
    yield st.conn
    st.close()


def test_its_prices_are_on_the_page_of_its_largest_plan(conn):
    """The plan of a list with the most money in the year, never a fold of small plans: that has no page of prices."""
    fill(conn, QUESTIONS)
    found = [{"finding_id": fid(0), "signal": GAP, "payer_group": "Aetna", "procedure_code": "99214", "year": "2026", "shortfall_cents": 1},
             {"finding_id": fid(4), "signal": GAP, "payer_group": "Cigna", "procedure_code": "11102", "year": "2026", "shortfall_cents": 1}]
    plans = lambda: [g["plan_id"] for g in cq.together(conn, found)]     # noqa: E731
    assert plans() == [world.plan_id("maple"), world.plan_id("cigna")]
    fold = conn.execute("SELECT plan_id FROM imap_plans WHERE fold <> '' AND list_id = (SELECT list_id FROM imap_lists WHERE base = 'Cigna')").fetchone()[0]
    for plan in (world.plan_id("birch"), world.plan_id("cigna_epo"), fold):
        conn.execute("INSERT OR REPLACE INTO imap_uses (plan_id, use, year_allowed_cents) VALUES (?, 'full', ?)", (plan, 10 ** 9))
    assert plans() == [world.plan_id("birch"), world.plan_id("cigna_epo")]


def test_a_store_without_a_map_goes_by_the_payers_name(conn, monkeypatch):
    """Before the first map, and with the tables of another version of it."""
    found = [{"finding_id": fid(n), "signal": s, "payer_group": p, "procedure_code": code, "year": y, "shortfall_cents": c} for n, (p, s, code, y, _t, c, _st) in enumerate(QUESTIONS)]
    without = cq.together(conn, found)
    fill(conn, QUESTIONS)
    with_map = cq.together(conn, found)
    monkeypatch.setattr(im, "VERSION", im.VERSION + "1")
    assert cq.together(conn, found) == without and not any(g["plan_id"] for g in without) and sum(bool(g["plan_id"]) for g in with_map) == 3
    named = {"Aetna commercial HMO": "Aetna, a plan with fees of its own"}
    assert [(g["name"], g["n"], g["cents"], g["ids"]) for g in without] == [(named.get(g["name"], g["name"]), g["n"], g["cents"], g["ids"]) for g in with_map]
    assert cq.together(conn, []) == []


# ==================================================================================================================== in a browser
def serve(db: str, port: int, tmp) -> subprocess.Popen:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SRFAX_", "DROPBOX_", "TRIZETTO_", "ANTHROPIC_", "MODMED_", "SMTP_", "VERCEL", "REMITWATCH_"))
           and k not in ("REPORT_TO", "ALERT_WEBHOOK_URL")}
    env.update(REMITWATCH_MODE="server", REMITWATCH_DB=db, REMITWATCH_PASSWORD="pw-invented-7", REMITWATCH_USER="staff", REMITWATCH_TMP=str(tmp / f"scratch{port}"),
               PYTHONDONTWRITEBYTECODE="1")
    return subprocess.Popen([sys.executable, "-B", "-m", "uvicorn", "remitwatch.api:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
                            cwd=os.path.dirname(HERE), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.mark.skipif(not BROWSER, reason="needs node and Playwright for node")
def test_the_lists_show_one_row_for_each_price_list(tmp_path):
    """The Worklist and Contracts in Chromium, on the app itself. RW_SHOTS=<folder> keeps the pictures."""
    more = [("Humana", "DENIED_OTHER", "99213", "2026", "physician", 8_000 - n, "work_now") for n in range(45)]
    # a list whose first page has a few billers' items, one group of twelve questions, and the first of the owner's many others (and more
    # takebacks than a page of Fees & takebacks shows)
    twelve = [("Aetna", GAP, f"111{n:02d}", "2026", "physician", 5_000 - n, "work_now") for n in range(12)]
    six = [("Humana", signal, "99213", "2026", "physician", 9_000 - n, "work_now") for n, signal in enumerate(
        ("DENIED_OTHER", "DENIED_NONCOVERED", "DENIED_PROVIDER", "DENIED_COVERAGE_DATES", "DENIED_DUPLICATE_UNPAID", "DENIED_MISSING_PRIMARY"))]
    others = [("Cigna", "PROVIDER_RATE_GAP", f"112{n:02d}", "2026", None, 1_000 - n, "work_now") for n in range(49)] + [("Humana", "TAKEBACK", None, "2026", None, 1_000 - n, "work_now") for n in range(24)]
    ports, sites = [], []
    try:
        # (the one question of the long list is about a radiation code, which carries a flag with a press of its own)
        for name, questions, beside in (("many", QUESTIONS, OTHERS), ("long", [("Aetna", GAP, "77401", "2026", "physician", 90_000, "work_now")], OTHERS + more),
                                        ("mixed", twelve, six + others)):
            db = str(tmp_path / f"{name}.sqlite")
            st = Store(db)
            fill(st.conn, questions, beside)
            st.close()
            ports.append(free_port())
            sites.append(serve(db, ports[-1], tmp_path))
        for port in ports:
            for _ in range(300):
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1).close()
                    break
                except OSError:
                    time.sleep(0.1)
        r = subprocess.run([NODE, os.path.join(HERE, "contract_questions_page.js"), *map(str, ports), "staff", "pw-invented-7", *filter(None, [os.environ.get("RW_SHOTS")])],
                           capture_output=True, text=True, timeout=300)
    finally:
        for site in sites:
            site.terminate()
            site.wait(timeout=10)
    assert r.stdout.strip(), r.stderr[-2000:]
    got = json.loads(r.stdout.strip().splitlines()[-1])
    assert got["wrong"] == {} and r.returncode == 0, json.dumps(got["wrong"], indent=1)
    assert got["checks"] == 42
