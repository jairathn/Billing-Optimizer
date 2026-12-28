"""
The owner's work (CRITIQUE_biller change 19, widened on 1 Dec 2026). A contract question (a payer's routine lower rate, a fee
schedule loaded late, a commercial or Medicare Advantage rate below Medicare, a clinician paid at a level of their own, a
charge below what the payer allows, a routine multiple-procedure cut, denials EMA posts as contractual) and a payment
vendor's fees are the owner's to settle once with the payer or the vendor: no biller can appeal them claim by claim. On
the practice's real data they were 54% of Work now's dollars and 24 of the 25 rows a biller saw first.

One definition (detect.OWNER_WORK_SIGNALS) decides it everywhere:
  - every list a biller works lists the owner's work after the billers' items, whatever the order, counted and findable;
  - every total of money a biller can recover or of money at risk leaves it out, and the owner's open questions are said
    once, on a line of their own ("Contract questions for the owner: N, $X"), never added into the billers' money.
Both hosts (the server's store, the serverless host's dashboard copy) and both store kinds (the server's file store, the
compact in-memory image the serverless cycle builds) give the same figures.

Every row is invented: the EMA pages' world (tests/test_ema_pages2.build: two Blue Cross denials in Work now, a payment
EMA never posted, a credit) with the owner's work and a few more claims written into its findings.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import sqlite3

import pytest

from remitwatch import detect, ema_checks as ec, ema_reports as er, runtime
from remitwatch.store import Store
from tests import ema_fixtures as F
from tests import test_ema_pages2 as P2

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "remitwatch")
BCBS = P2.BCBS
iso = P2.iso

# the owner's work planted in the world: signal, category, cents, state, status, last day (days from today), extra columns
OWNER = {
    "o_gap":   ("CONTRACT_RATE_GAP", "contract", 5_000_000, "work_now", "open", None, {"actionable": "renegotiate"}),
    "o_rate":  ("SECOND_RATE", "underpayment", 300_000, "work_now", "open", -5, {"actionable": "review"}),
    "o_fee":   ("FEE_SKIM", "fees", 40_000, "work_now", "open", None, {"actionable": "opt_out"}),
    "o_ma":    ("MA_BELOW_MEDICARE", "contract", 200_000, "waiting", "appealed", None, {"actionable": "review", "follow_up_on": 30}),
    "o_lost":  ("FEE_SKIM", "fees", 70_000, "expired", "open", 10, {"actionable": "opt_out"}),
}
# a biller's claims planted beside them: an underpayment on the Contracts page, a denial due within 14 days, and a loss
BILLER = {
    "b_under": ("UNDERPAID_VS_OWN_RATE", "underpayment", 1_500, "work_now", "open", -10, {"actionable": "appeal"}),
    "b_due":   ("DENIED_MEDICAL_NECESSITY", "denial", 120_000, "work_now", "open", -15, {"actionable": "appeal"}),
    "b_lost":  ("DENIED_OTHER", "denial", 5_500, "expired", "open", 12, {"actionable": "review"}),
}
OWNER_OPEN = ("o_gap", "o_rate", "o_fee", "o_ma")                 # the owner's open questions: Work now and Waiting
OWNER_TODO = ("o_gap", "o_rate", "o_fee")                         # of them, in Work now (no follow-up due on o_ma)
OWNER_OPEN_CENTS = sum(OWNER[k][2] for k in OWNER_OPEN)
# the world's own claims in Work now (tests/test_ema_pages2.build) and the ones planted beside them
WORLD_TODO = {"DENIED_AUTH": 9000, "DENIED_MISSING_INFO": 12000}
BILLER_TODO_CENTS = sum(WORLD_TODO.values()) + BILLER["b_under"][2] + BILLER["b_due"][2]
WORKLIST = "denial,bundling,downcoding,underpayment,owner"
CONTRACTS = "underpayment,owner"
EVERY = "denial,bundling,downcoding,underpayment,fees,contract"     # every money category by name (the trial's ranking)
SORTS = ("value", "shortfall", "deadline", "payer_money", "payer", "date", "paid")
# the owner's work as the owner's rule states it (1 Dec 2026): the two rate patterns, every contract question, the payment
# vendor's fees; and (2 Dec 2026, guard JLM) whether to keep billing G2211 to a payer, a clinician's enrollment with a payer,
# a payer's routine half rate for a visit with 25 and $0 allowed on an HMO product; and (25 Dec 2026) whether the practice
# bought a drug it billed at a token charge. The orderings below are checked against this statement, never against the code's
# own list alone
OWNER_RULE = {"SECOND_RATE", "OLD_FEE_SCHEDULE", "CONTRACT_RATE_GAP", "MA_BELOW_MEDICARE", "MPPR_POLICY", "CHARGE_BELOW_RATE",
              "PROVIDER_RATE_GAP", "EMA_DENIAL_AS_CONTRACTUAL", "FEE_SKIM", "G2211_DENIED", "DENIED_ENROLLMENT",
              "EM25_REDUCTION_POLICY", "HMO_ZERO_ALLOWED", "DRUG_TOKEN_CHARGE"}
OWN_SQL = "COALESCE(signal,'') IN (" + ",".join(f"'{x}'" for x in sorted(OWNER_RULE)) + ")"   # the same, as SQL over findings


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    monkeypatch.setenv("REMITWATCH_EMA_STRICT", "1")
    for k in ("VERCEL", "VERCEL_ENV", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_CLAIM_URL", "REMITWATCH_EMA_PAYER_ALIASES",
              "REMITWATCH_EMA_LEDGER", "REMITWATCH_EMA_REPORT_KEEP", "REMITWATCH_EMA_CLOSES", "REMITWATCH_STATE_DIR",
              "DROPBOX_APP_KEY", "DROPBOX_APP_SECRET", "DROPBOX_REFRESH_TOKEN", "CRON_SECRET"):
        monkeypatch.delenv(k, raising=False)
    ec._LAST_POST.clear()


@pytest.fixture(autouse=True, scope="module")
def _practice_day():
    """The world's dates count from P2.T, the practice's day when the suite was collected; the pages count from the
    practice's day when they run. A run that crosses the practice's midnight between the two (05:00 UTC in winter) put a
    denial due in 15 days inside the 14 days at risk. Every test here reads the world's own day."""
    midday = dt.datetime(P2.T.year, P2.T.month, P2.T.day, 17, 0, tzinfo=dt.timezone.utc)   # the same day in every US zone
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(runtime, "_utc_now", lambda: midday)
        yield


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """The EMA pages' world, built once (its readers, ledger and Detector run take a while); each test works on a copy."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
        mp.setenv("REMITWATCH_MODE", "server")
        mp.setenv("REMITWATCH_EMA_STRICT", "1")
        for k in ("REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_LEDGER", "REMITWATCH_EMA_CLOSES"):
            mp.delenv(k, raising=False)
        ec._LAST_POST.clear()
        return P2.build(str(tmp_path_factory.mktemp("owner_world")))


def _fid(key: str) -> str:
    """A finding id of the store's shape (24 hex characters), one per planted item."""
    return (key.encode().hex() + "0" * 24)[:24]


def plant(db: str) -> str:
    """The owner's work and the billers' claims above, written into the world's findings as the run stores items."""
    conn = sqlite3.connect(db)
    try:
        run = conn.execute("SELECT MAX(started_at) FROM detection_runs").fetchone()[0]
        for key, (sig, cat, cents, ws, st, days, extra) in {**OWNER, **BILLER}.items():
            due = None if days is None else iso(days)           # iso(n): n days ago (a negative n is ahead)
            ev = None
            if sig == "SECOND_RATE":
                # a routine lower rate on three claims, each with its own window (detect._emit_pattern's evidence)
                ev = json.dumps({"deadlines": [[due, 3, cents]], "usual_cents": 12000, "lines": 3})
            fu = iso(-extra["follow_up_on"]) if "follow_up_on" in extra else None
            conn.execute(
                """INSERT INTO findings (finding_id, signal, category, severity, actionable, title, payer_name, payer_group, payer_kind,
                                         year, month, expected_cents, shortfall_cents, expected_value_cents, evidence, appeal_deadline,
                                         status, first_seen, last_seen, stale, source, work_state, follow_up_on, state_basis,
                                         appeal_block, state_rule)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,'835',?,?,?,?,?)""",
                (_fid(key), sig, cat, "medium", extra["actionable"], f"Invented {sig.lower().replace('_', ' ')}", BCBS, BCBS,
                 "commercial", iso(40)[:4], iso(40)[:7], cents, cents, cents, ev, due, st, run, run, ws, fu, "invented",
                 "owner" if key.startswith("o_") else None, "invented"))
        conn.commit()
    finally:
        conn.close()
    return db


@pytest.fixture
def owned(world, tmp_path):
    d = tmp_path / "w"
    d.mkdir()
    for f in ("store.sqlite", "ema_ledger.sqlite"):
        src = os.path.join(os.path.dirname(world), f)
        if os.path.exists(src):
            shutil.copyfile(src, d / f)
    return plant(str(d / "store.sqlite"))


def hosts(monkeypatch, db, tmp_path):
    """The API on this store as the server serves it, then as the serverless host serves its dashboard copy."""
    yield "server", P2._site(monkeypatch, db)
    (tmp_path / "vercel").mkdir(exist_ok=True)
    yield "serverless", P2._site(monkeypatch, db, serverless=True, tmp=tmp_path / "vercel")


def items(c, **params):
    base = {"category": WORKLIST, "live": 1, "state": "todo", "status": "all", "limit": 500}
    return c.get("/api/findings", params=dict(base, **params)).json()


def owner_ids(keys) -> set:
    return {_fid(k) for k in keys}


# --------------------------------------------------------------------------------------------------- the one definition
def test_the_owners_work_is_one_list_that_holds_every_contract_question_and_the_vendors_fees():
    """One constant says what the owner's work is: the two rate patterns as before, every signal the rules emit in the
    'contract' category (found in the code itself, so a contract signal added later cannot be left out), and the payment
    vendor's fees (FEE_SKIM: the owner's decision about a vendor, not a claim to appeal). A claim a biller works is never
    in it. The pages keep no list of their own: each row says whether it is the owner's (owner_work)."""
    own = set(detect.OWNER_WORK_SIGNALS)
    emitted = set()
    for name in ("detect.py", "ema_checks.py"):
        src = open(os.path.join(SRC, name), encoding="utf-8").read()
        emitted |= set(re.findall(r'_emit\(\s*"([A-Z0-9_]+)",\s*"contract"', src))
        emitted |= set(re.findall(r'"([A-Z0-9_]+)",\s*"contract",\s*"(?:high|medium|low)', src))
    assert {"CONTRACT_RATE_GAP", "MA_BELOW_MEDICARE", "MPPR_POLICY", "CHARGE_BELOW_RATE", "PROVIDER_RATE_GAP",
            "EMA_DENIAL_AS_CONTRACTUAL"} <= emitted, emitted               # the scan finds what it looks for
    assert emitted <= own, emitted - own
    readme = open(os.path.join(os.path.dirname(SRC), "README.md"), encoding="utf-8").read()
    table = set(re.findall(r"^\| contract \| ([A-Z0-9_]+) \|", readme, re.M))
    assert table and table <= own, table - own
    assert set(detect.PATTERN_SIGNALS) <= own and "FEE_SKIM" in own
    assert own == OWNER_RULE, own ^ OWNER_RULE
    for sig in ("UNDERPAID_VS_OWN_RATE", "MPPR_EXCESS", "TAKEBACK", "REMIT_NOT_POSTED", "CREDIT_BALANCE", "DENIED_AUTH",
                "CLAIM_DENIED_UNPAID", "NO_ANSWER", "SECONDARY_NOT_BILLED", "DENIED_CONTRACT_RATE"):
        assert sig not in own, sig
    assert detect.OWNER_WORK_SQL == "(" + ",".join(f"'{s}'" for s in detect.OWNER_WORK_SIGNALS) + ")"
    desk = open(os.path.join(SRC, "static", "desk.js"), encoding="utf-8").read()
    assert "OWNER_SIGNALS" not in desk and "r.owner_work" in desk


# --------------------------------------------------------------------------------------------- the lists a biller works
def test_the_worklist_lists_the_owners_work_after_every_claim_in_every_order_on_both_hosts(owned, tmp_path, monkeypatch):
    """A contract question worth more than every claim, a routine lower rate due in 5 days and a payment vendor's fees come
    after every claim a biller works, whatever the order, under "For the owner": the list counts them apart (owner_work)
    from the billers' items (work), which add up to the list, and each row says which it is. One payer in one sitting
    ranks the payers by the billers' money only, and its groups count the billers' items. The Contracts page lists its
    claims first and the owner's work after them. The same on both hosts."""
    for host, c in hosts(monkeypatch, owned, tmp_path):
        for sort in SORTS:
            got = items(c, sort=sort, owner_last=1)
            sigs = [(r["finding_id"], r["signal"], r["owner_work"]) for r in got["items"]]
            flags = [o for _f, _s, o in sigs]
            assert flags == sorted(flags), (host, sort, sigs)                  # every claim first, then the owner's work
            assert {f for f, s, o in sigs if o} == owner_ids(OWNER_TODO), (host, sort, sigs)
            assert all(o == (s in detect.OWNER_WORK_SIGNALS) for _f, s, o in sigs), (host, sort)
            assert got["owner_work"] == {"n": 3, "cents": sum(OWNER[k][2] for k in OWNER_TODO)}, (host, sort, got["owner_work"])
            assert got["work"] == {"n": 4, "cents": BILLER_TODO_CENTS}, (host, sort, got["work"])
            assert (got["total"], got["shortfall_cents"]) == (got["work"]["n"] + got["owner_work"]["n"],
                                                             got["work"]["cents"] + got["owner_work"]["cents"])
            if sort == "payer_money":
                assert sum(g["n"] for g in got["groups"]) == got["work"]["n"], (host, got["groups"])
                assert sum(g["cents"] for g in got["groups"]) == got["work"]["cents"], (host, got["groups"])
        # the owner's open questions on their own: findable in one click (owner=only), Work now and Waiting both
        mine = items(c, state="work_now,waiting", owner="only", sort="value", owner_last=1)
        assert {r["finding_id"] for r in mine["items"]} == owner_ids(OWNER_OPEN), host
        assert mine["owner_work"] == {"n": 4, "cents": OWNER_OPEN_CENTS} and mine["work"] == {"n": 0, "cents": 0}, host
        # the Contracts page: its claim, then the owner's work (whatever its category), never ranked among the claims
        con = items(c, category=CONTRACTS, sort="value", owner_last=1)
        assert [r["signal"] for r in con["items"]][0] == "UNDERPAID_VS_OWN_RATE", host
        assert {r["finding_id"] for r in con["items"] if r["owner_work"]} == owner_ids(OWNER_TODO), host
        assert con["work"] == {"n": 1, "cents": 1500}, host


def test_a_contract_question_worth_more_than_every_claim_is_never_ranked_among_them(owned, tmp_path, monkeypatch):
    """What the trial saw on the practice's data: ranked by value, a contract question (its full dollars as its value)
    came first, 24 of the 25 rows a biller saw first. Whatever list names its category (the Worklist, Contracts, every money
    category by name) and whatever the order, every claim comes before the owner's work, and the first row is a claim.
    The same on both hosts."""
    for host, c in hosts(monkeypatch, owned, tmp_path):
        for cats in (EVERY, WORKLIST, CONTRACTS):
            for sort in SORTS:
                got = items(c, category=cats, sort=sort, owner_last=1)
                sigs = [r["signal"] for r in got["items"]]
                flags = [s in OWNER_RULE for s in sigs]
                assert flags == sorted(flags), (host, cats, sort, sigs)        # every claim first, then the owner's work
                assert sigs and sigs[0] not in OWNER_RULE, (host, cats, sort, sigs)
                assert "CONTRACT_RATE_GAP" in sigs, (host, cats, sort, sigs)    # listed, findable, never ranked first


def test_the_work_pages_count_the_billers_items_and_say_the_owners_once(owned, tmp_path, monkeypatch):
    """The Work pages' counts (Work now, Closes in 7 days, Waiting, the kinds of work) are the billers' items only: the
    count line of the list each opens. The owner's open questions are one count of their own beside them, the list it opens
    holds exactly those, and Today's strip and the brief give the same line. Today's plan, its 7-day step and the red
    numbers on the tabs leave out the routine lower rate due in 5 days. The same on both hosts."""
    for host, c in hosts(monkeypatch, owned, tmp_path):
        d = c.get("/api/desk", params={"category": WORKLIST, "status": "all", "state": "todo", "tileset": "state"}).json()
        t = d["tiles"]
        assert (t["todo"]["n"], t["todo"]["cents"]) == (4, BILLER_TODO_CENTS), (host, t["todo"])
        assert (t["waiting"]["n"], t["waiting"]["cents"]) == (0, 0), (host, t["waiting"])          # o_ma waits: the owner's
        assert (t["owner"]["n"], t["owner"]["cents"]) == (4, OWNER_OPEN_CENTS), (host, t["owner"])
        assert (d["scope"]["n"], d["scope"]["cents"]) == (4, BILLER_TODO_CENTS), (host, d["scope"])
        assert not any(k["key"] == "rate" and k["cents"] >= 300_000 for k in d["scope"]["kinds"]), (host, d["scope"]["kinds"])
        # the list each count opens: the billers' part of its count line, and the owner's line's own list
        assert items(c, owner_last=1)["work"] == {"n": t["todo"]["n"], "cents": t["todo"]["cents"]}, host
        mine = items(c, state="work_now,waiting", owner="only")
        assert (mine["total"], mine["shortfall_cents"]) == (t["owner"]["n"], t["owner"]["cents"]), host
        # Today: the strip's Work now, its owner's line, the plan and the badges
        td = c.get("/api/ema/today").json()
        assert (td["states"]["todo"]["n"], td["states"]["todo"]["cents"]) == (4, BILLER_TODO_CENTS), (host, td["states"]["todo"])
        assert (td["states"]["waiting"]["n"], td["states"]["waiting"]["cents"]) == (0, 0), host
        assert (td["owner"]["n"], td["owner"]["cents"]) == (4, OWNER_OPEN_CENTS), (host, td.get("owner"))
        assert td["owner"]["label"] == "Contract questions for the owner", host
        b = c.get("/api/brief").json()
        assert (b["owner_work"]["n"], b["owner_work"]["cents"]) == (4, OWNER_OPEN_CENTS), (host, b.get("owner_work"))
        total = b["work"]["total"]
        assert total["due7_cents"] == 0 and total["due30_cents"] == 1_500 + 120_000, (host, total)
        assert total["cents"] == BILLER_TODO_CENTS, (host, total)
        assert "rate" not in {k["key"] for k in b["work"]["types"] if k.get("due7_n")}, host
        assert (b["badges"]["underpayment"]["n"], b["badges"]["underpayment"]["cents"]) == (0, 0), (host, b["badges"])
        assert b["batches"] and all(x["cents"] < 300_000 for x in b["batches"]), (host, b["batches"])


# ------------------------------------------------------------------------------------- the Overview, Progress, payers
def test_the_overview_progress_and_payers_leave_the_owners_work_out_of_the_billers_money(owned, tmp_path, monkeypatch):
    """The Overview's money due in 30 days, Progress's open and still-appealable figures and the payers' open dollars are
    the billers': the routine lower rate due in 5 days is in none of them. The owner's open questions are one figure of
    their own on the Overview and on Progress, and a column of their own by payer, never added in. By payer that column is what
    the owner can still ask for: one past every date is in the payer's expired money. Both hosts."""
    own, left = OWN_SQL, "COALESCE(work_state,'') NOT IN ('expired','done','accepted')"
    claims = "category IN ('denial','bundling','downcoding','underpayment') AND COALESCE(stale,0)=0"
    money = "category IN ('downcoding','bundling','denial','underpayment','fees','contract') AND COALESCE(stale,0)=0"
    today, soon = runtime.practice_today(), runtime.practice_today(30)
    conn = sqlite3.connect(owned)
    try:
        q = lambda sql, *a: tuple(conn.execute(f"SELECT COUNT(*), COALESCE(SUM(shortfall_cents),0) FROM findings WHERE {sql}", a).fetchone())  # noqa: E731
        want = {
            "due30": q(f"status='open' AND COALESCE(stale,0)=0 AND actionable IN ('appeal','correct_and_resubmit') AND appeal_deadline >= ? "
                       f"AND appeal_deadline < ? AND NOT {own}", today, soon),
            "open": q(f"{claims} AND status='open' AND NOT {own}"),
            "live": q(f"{claims} AND status IN ('open','in_progress') AND appeal_deadline >= ? AND NOT {own}", today),
            "payer_open": q(f"{money} AND status='open' AND payer_group=? AND NOT {own} AND {left}", BCBS),
            "payer_owner": q(f"{money} AND status='open' AND payer_group=? AND {own} AND {left}", BCBS),
            "payer_gone": q(f"{money} AND status='open' AND payer_group=? AND work_state='expired'", BCBS),
        }
        q_owner_gone = q(f"{money} AND status='open' AND payer_group=? AND {own} AND work_state='expired'", BCBS)[0]
        # the routine lower rate (underpayment, To do, its claims due in 5 days) was in each of the billers' figures before
        assert q(f"{claims} AND status='open'") == (want["open"][0] + 1, want["open"][1] + 300_000)
    finally:
        conn.close()
    for host, c in hosts(monkeypatch, owned, tmp_path):
        s = c.get("/api/summary").json()
        due = {d["bucket"]: d for d in s["deadlines"]}.get("due_30d") or {"n": 0, "shortfall_cents": 0}
        assert (due["n"], due["shortfall_cents"] or 0) == want["due30"], (host, s["deadlines"], want["due30"])
        assert not {r["actionable"] for r in s["by_actionable"]} & {"renegotiate", "opt_out"}, (host, s["by_actionable"])
        p = c.get("/api/progress").json()
        st = {r["status"]: r for r in p["pipeline"]}
        assert (st["open"]["n"], st["open"]["cents"]) == want["open"], (host, st.get("open"), want["open"])
        assert (p["live"]["n"], p["live"]["cents"]) == want["live"], (host, p["live"], want["live"])
        # the owner's open questions, once, on each page
        assert (s["owner_work"]["n"], s["owner_work"]["cents"]) == (4, OWNER_OPEN_CENTS), (host, s.get("owner_work"))
        assert (p["owner_work"]["n"], p["owner_work"]["cents"]) == (4, OWNER_OPEN_CENTS), (host, p.get("owner_work"))
        row = next(r for r in c.get("/api/payers").json() if r["payer_group"] == BCBS)
        assert (row["open_cents"] - row["expired_cents"], row["owner_cents"], row["expired_cents"]) == \
            tuple(want[k][1] for k in ("payer_open", "payer_owner", "payer_gone")), (host, row, want)
        assert want["payer_gone"][1] and q_owner_gone, "an owner's question past every date is in this store"


# ------------------------------------------------------------------------------------------------- the weekly email
def _stores(db: str):
    """The server's file store, then the compact in-memory image the serverless cycle opens (cloud.load_raw) of the same
    data: the image a serverless store saves is never in WAL mode, so the file is set back to a rollback journal first."""
    yield "file", Store(db)
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA journal_mode=DELETE")
    conn.close()
    with open(db, "rb") as fh:
        image = fh.read()
    yield "compact", Store.from_bytes(image)


def test_the_weekly_email_leaves_the_owners_work_out_of_the_billers_money_and_says_it_once(owned):
    """The weekly email (both hosts send it from their own store): its items by status, what is due in 45 days, what is
    still appealable by payer and the scoreboard's lost to deadlines are the billers' money; the owner's open questions and
    what their windows took are one line of their own, never added into it. What EMA's reports add is the billers' too: the
    work nobody touched (the run's own step, ema_checks.unworked, as the run stores it) and what EMA wrote off by itself
    that a biller can still appeal leave out the routine lower rate due in 5 days, untouched and written off by EMA."""
    from remitwatch.report import build_report, money
    conn = sqlite3.connect(owned)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("UPDATE findings SET ema_outcome='auto_written_off' WHERE finding_id=?", (_fid("o_rate"),))
        through = json.loads(conn.execute("SELECT value FROM meta WHERE key=?", (ec.UNWORKED_KEY,)).fetchone()[0])["data_through"]
        ec.unworked(conn, [dict(r) for r in conn.execute("SELECT * FROM findings")], data_through=through)
        conn.commit()
        # what each line counted before: the same rule with the owner's work in it (the routine lower rate, $3,000)
        raw = ("category IN ('denial','bundling','downcoding','underpayment') AND status='open' AND COALESCE(stale,0)=0 "
               "AND (appeal_deadline IS NULL OR appeal_deadline >= ?) AND (ema_worked_on IS NULL OR ema_worked_on < date(?, '-21 days'))")
        auto = ("ema_outcome='auto_written_off' AND COALESCE(stale,0)=0 AND status IN ('open','in_progress') AND appeal_deadline >= ?")
        own = OWN_SQL
        counts = {}
        for name, cond, args in (("untouched", raw, (through, through)), ("auto", auto, (runtime.practice_today(),))):
            for part, extra in (("all", ""), ("billers", f" AND NOT {own}")):
                counts[name, part] = tuple(conn.execute(f"SELECT COUNT(*), COALESCE(SUM(shortfall_cents),0) FROM findings WHERE {cond}{extra}",
                                                        args).fetchone())
    finally:
        conn.close()
    for name in ("untouched", "auto"):
        assert counts[name, "all"] == (counts[name, "billers"][0] + 1, counts[name, "billers"][1] + 300_000), (name, counts)
    for kind, store in _stores(owned):
        try:
            text = build_report(store)
        finally:
            store.close()
        lines = text.splitlines()
        todo = [x for x in lines if x.startswith("| To do |")]
        assert todo == ["| To do | 4 | $1,425 |"], (kind, todo)          # two world denials, b_under, b_due
        # b_lost is past every date to ask for it: To do held it until such items were given a row of their own
        gone = [x for x in lines if x.startswith("| Expired ")]
        assert gone == ["| Expired (past every date to ask for it) | 1 | $55 |"], (kind, gone)
        sent = [x for x in lines if x.startswith("| Sent |")]
        assert sent == [], (kind, sent)                                   # o_ma waits on the payer: the owner's, not here
        assert "2 items are due; open Work in RemitWatch for the list." in lines, (kind, [x for x in lines if "due" in x])
        by_payer = [x for x in lines if x.startswith(f"| {BCBS} |")]
        assert by_payer == [f"| {BCBS} | 4 | $1,425 |"], (kind, by_payer)
        owner = [x for x in lines if "Contract questions for the owner" in x]
        assert len(owner) == 1 and owner[0].startswith("Contract questions for the owner: 4, $55,400"), (kind, owner)
        assert "$700 of their money passed its filing window" in owner[0], (kind, owner)
        lost = [x for x in lines if "lost to deadlines" in x]
        assert lost == ["- Since Jan 1, 2026, lost to deadlines: $55.00 on 1 item."], (kind, lost)
        n, c = counts["untouched", "billers"]
        untouched = [x for x in lines if x.startswith("- Untouched work inside its window:")]
        assert len(untouched) == 1 and untouched[0].startswith(f"- Untouched work inside its window: {n} item{'' if n == 1 else 's'}, "
                                                               f"{money(c)} "), (kind, untouched, n, c)
        n, c = counts["auto", "billers"]
        auto_line = [x for x in lines if x.startswith("- Written off automatically by EMA and still appealable:")]
        assert auto_line == [f"- Written off automatically by EMA and still appealable: {n} item{'' if n == 1 else 's'}, {money(c)}"], \
            (kind, auto_line, n, c)


# ------------------------------------------------------------------------------------------------ Results and the scoreboard
def test_results_and_the_scoreboard_leave_the_owners_work_out_and_give_it_one_line(owned):
    """Results' counts by state, at risk in the next 14 days and lost to deadlines are the billers' money: the routine
    lower rate due in 5 days is not at risk there, the vendor's fees whose window closed are not lost there. The owner's
    open questions (Work now and Waiting) and what their windows took are one line of their own. A closed state (done,
    accepted, expired) keeps every item, so each item is in exactly one figure. Both store kinds."""
    from remitwatch import results
    today = runtime.practice_today()
    for kind, store in _stores(owned):
        try:
            results.refresh(store.conn, today=today)             # the run's figures, as the daily run works them out
            live = results.live_figures(store.conn, today)
            sb = results.scoreboard(store.conn, today)
            lines = results.email_lines(store.conn, today)
            # the lists each figure opens (counts equal lists): Work now, at risk, the owner's line and what its windows took
            lists = {k: results.list_entries(store.conn, k, today) for k in ("state:work_now", "at_risk", "owner_work", "owner_lost:since",
                                                                             "lost:since", "state:expired")}
        finally:
            store.close()
        st = live["states"]
        # Work now: the two world denials, b_under, b_due and the payment EMA never posted (fees, a biller's to post)
        assert (st["work_now"]["n"], st["work_now"]["cents"]) == (5, BILLER_TODO_CENTS + 8500), (kind, st["work_now"])
        assert (st["waiting"]["n"], st["waiting"]["cents"]) == (0, 0), (kind, st["waiting"])
        assert (st["expired"]["n"], st["expired"]["cents"]) == (2, 70_000 + 5_500), (kind, st["expired"])
        assert live["owner_work"] == {"n": 4, "cents": OWNER_OPEN_CENTS}, (kind, live.get("owner_work"))
        assert (live["at_risk"]["n"], live["at_risk"]["cents"]) == (1, 1_500), (kind, live["at_risk"])
        assert (sb["at_risk_cents"], sb["counts"]["at_risk"]) == (1_500, 1), kind
        assert (sb["lost_cents"], sb["counts"]["lost"]) == (5_500, 1), (kind, sb["lost_cents"])
        ow = sb["owner_work"]
        assert (ow["n"], ow["cents"], ow["lost_cents"], ow["lost_n"]) == (4, OWNER_OPEN_CENTS, 70_000, 1), (kind, ow)
        assert ow["label"] == "Contract questions for the owner", kind
        ids = {k: {f for f, _c in v} for k, v in lists.items()}
        cents = {k: sum(c for _f, c in v) for k, v in lists.items()}
        assert (len(lists["state:work_now"]), cents["state:work_now"]) == (st["work_now"]["n"], st["work_now"]["cents"]), kind
        assert not ids["state:work_now"] & owner_ids(OWNER), kind
        assert ids["at_risk"] == owner_ids(["b_under"]), (kind, lists["at_risk"])
        assert ids["owner_work"] == owner_ids(OWNER_OPEN) and cents["owner_work"] == OWNER_OPEN_CENTS, (kind, lists["owner_work"])
        assert lists["owner_lost:since"] == [[_fid("o_lost"), 70_000]], (kind, lists["owner_lost:since"])
        assert ids["lost:since"] == owner_ids(["b_lost"]), (kind, lists["lost:since"])
        assert ids["state:expired"] == owner_ids(["o_lost", "b_lost"]), (kind, lists["state:expired"])   # a closed state: every item
        # the email's own lines (results.email_lines): the billers' at risk, and the owner's line once
        assert "At risk in the next 14 days: $15.00 on 1 item." in lines, (kind, lines)
        assert sum("Contract questions for the owner" in x for x in lines) == 1, (kind, lines)


# ------------------------------------------------------------------------ the owner's loss on an item no longer listed
# When the two items' last windows close, and the days of the three runs: the run that flags both in Work now, the run
# after the windows closed that counts each lost, and the run after the rules stopped finding the vendor's fees (the day
# the pages are read)
GONE_WEEKS = {
    # the windows closed on Wednesday May 6: that week settled and was frozen by the run of June 5 (SETTLE_DAYS)
    "past_week": {"deadline": "2026-05-01", "closes": "2026-05-06", "runs": ("2026-04-20", "2026-06-05", "2026-06-06")},
    # the windows closed on Monday June 1, the week the pages are read (Wednesday June 3): Today's strip shows the week's
    # loss (api._score_week: the scoreboard's current week)
    "this_week": {"deadline": "2026-05-27", "closes": "2026-06-01", "runs": ("2026-05-20", "2026-06-02", "2026-06-03")},
}
GONE_KEYS = ("lost:since", "owner_lost:since")


def _gone_owner_store(kind: str, path: str, figures: str, when: dict):
    """A biller's takeback and a payment vendor's fees ($90 each: tests/test_results.py's 835 denials, invented), both in
    Work now, whose last windows closed with nobody's work: the run after counts each lost. Then the rules stop finding the
    vendor's fees: it is gone from the findings, and the Results registry keeps it with its loss. kind: the server's file
    store or the compact image a serverless run works on. when: GONE_WEEKS' dates. figures: the Results figures the pages
    read then: 'this_build' (the last run worked them out again), 'the_build_before' (the same, as the build before this one
    stored them: its year_parts named the items lost without their signals; a site shows them until its next run), or
    'no_refresh_since' (the run that stopped finding the item had no time left for the figures, as a serverless run that
    analysed leaves them to the next run of its chain: the figures and the registry are the run before's, which still list
    it)."""
    from remitwatch import actions, results
    from tests.test_results import compact_store, denial, run
    from tests.test_states import new_store
    flag_day, lost_day, gone_day = when["runs"]
    s = new_store(path) if kind == "file" else compact_store()
    actions.ensure_fax_tables(s.conn)
    for n, sig in ((2, "TAKEBACK"), (4, "FEE_SKIM")):
        denial(s, n, signal=sig, category="fees", appeal_deadline=when["deadline"], closes_on=when["closes"])
    run(s, today=flag_day)
    s.conn.execute("UPDATE findings SET work_state='expired' WHERE finding_id IN ('F2','F4')")
    s.conn.commit()
    run(s, today=lost_day)
    s.conn.execute("DELETE FROM findings WHERE finding_id='F4'")
    s.conn.commit()
    if figures != "no_refresh_since":
        run(s, today=gone_day)
    if figures == "the_build_before":
        d = results.dashboard(s.conn)
        d["year_parts"].pop("lost_signals", None)
        results._set_meta(s.conn, results.DASH_KEY, d)
        s.conn.commit()
    return s


def _lost_reading(sb: dict, lists: dict, week: str, today: dict | None) -> dict:
    """What a host says of the money lost to deadlines: the billers' figure, the owner's line, the lists each opens, the row
    of the week the windows closed (a settled week frozen by a run, with today's reading beside it where it moved), and
    Today's strip (its week and that week's lost to deadlines)."""
    row = next((w for w in sb["weeks"] if w["week"] == week), {})
    return {"lost": (sb["lost_cents"], sb["counts"]["lost"]), "owner_lost": (sb["owner_work"]["lost_cents"], sb["owner_work"]["lost_n"]),
            "lists": lists, "week": (row.get("lost_cents"), row.get("lost_n"), row.get("now")),
            "today": (today or {}).get("week"), "today_lost": (today or {}).get("lost_cents")}


def _pages_reading(c, week: str) -> dict:
    """The same reading through a host's pages (the routes): Results' scoreboard and the lists its figures open, and Today's
    strip (/api/brief's score_week)."""
    from remitwatch import states
    states._RESPONSE_CACHE.clear()
    lists = {k: [[r["finding_id"], r["cents"]] for r in c.get("/api/results/list", params={"key": k, "per": 500}).json()["items"]]
             for k in GONE_KEYS}
    return _lost_reading(c.get("/api/results/scoreboard").json(), lists, week, c.get("/api/brief").json().get("score_week"))


@pytest.mark.parametrize("figures,when", [("this_build", "past_week"), ("the_build_before", "past_week"),
                                          ("no_refresh_since", "past_week"), ("this_build", "this_week")])
def test_the_owners_loss_on_an_item_no_longer_listed_is_the_owners_on_every_host(tmp_path, monkeypatch, figures, when):
    """A payment vendor's fees whose window closed with nobody's work is the owner's loss, never a biller's. Once the rules
    stop finding it (gone from the findings; the Results registry keeps it and its loss, and the dashboard's copy holds no
    registry), every host still puts its $90 on the owner's line, and the billers' Lost to deadlines holds the takeback's $90
    alone, on Results, its lists, the week's row and Today's strip: the server's pages over its store, the compact image a
    serverless run works on (its weekly email) and the dashboard's copy each one makes (the serverless pages, read by the
    same routes). The same with the figures the build before stored, which a site shows until its next run, and with the
    figures of the run before, when the run that stopped finding it had no time left to work them out again (its registry
    still lists the item). The loss in a week that settled and froze, and in the week the pages are read."""
    from fastapi.testclient import TestClient

    import remitwatch.api as api
    from remitwatch import cloud, results, states
    from remitwatch.state import LocalState
    dates = GONE_WEEKS[when]
    day = dates["runs"][-1]
    monkeypatch.setenv("REMITWATCH_TZ", "America/New_York")
    states._RESPONSE_CACHE.clear()
    states._RECOVERY_CACHE.clear()
    monkeypatch.setattr(results, "_today", lambda today=None: str(today)[:10] if today else day)
    monkeypatch.setattr(api, "PASSWORD", "")
    week = results.week_of(dates["closes"])
    got, emails, signals = {}, {}, {}
    for kind in ("file", "compact"):
        path = str(tmp_path / f"{kind}.sqlite")
        s = _gone_owner_store(kind, path, figures, dates)
        try:
            reg = s.conn.execute("SELECT gone_on, lost_cents, signal FROM results_items WHERE finding_id='F4'").fetchone()
            gone_on = None if figures == "no_refresh_since" else day
            assert tuple(reg) == (gone_on, 9000, "FEE_SKIM"), (kind, reg)        # no longer listed; the registry keeps its loss
            assert not s.conn.execute("SELECT 1 FROM findings WHERE finding_id='F4'").fetchone(), kind
            signals[kind] = (results.dashboard(s.conn).get("year_parts") or {}).get("lost_signals")
            if kind == "compact":
                # the image has no pages: its own figures, and Today's strip as api._score_week reads it (the current week)
                sb = results.scoreboard(s.conn, day)
                cw = next((w for w in sb["weeks"] if w["week"] == sb["this_week"]), {})
                got[kind] = _lost_reading(sb, {k: results.list_entries(s.conn, k, day) for k in GONE_KEYS}, week,
                                          {"week": cw.get("week"), "lost_cents": cw.get("lost_cents")})
            emails[kind] = [x for x in results.email_lines(s.conn, day) if "lost to deadlines" in x or "for the owner" in x]
            # the dashboard's copy, made as the run makes it, in this test's own folders
            monkeypatch.setenv("REMITWATCH_TMP", str(tmp_path / kind / "scratch"))
            cloud.save_serving(LocalState(str(tmp_path / kind / "state")), s.conn)
        finally:
            s.close()
        if kind == "file":
            # the server's pages: the routes over its store
            monkeypatch.setenv("REMITWATCH_MODE", "server")
            monkeypatch.setattr(api, "DB_PATH", path)
            api.ensure_server_schema(path)
            got[kind] = _pages_reading(TestClient(api.app), week)
        # the serverless pages: the same routes, over the dashboard's copy (api.db() through a fresh ServingCopy)
        monkeypatch.setenv("REMITWATCH_STATE_DIR", str(tmp_path / kind / "state"))
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
        got[f"{kind} copy"] = _pages_reading(TestClient(api.app), week)
        monkeypatch.setenv("REMITWATCH_MODE", "server")
    want = {"lost": (9000, 1), "owner_lost": (9000, 1), "lists": {"lost:since": [["F2", 9000]], "owner_lost:since": [["F4", 9000]]},
            "week": (9000, 1, None), "today": results.week_of(day), "today_lost": 9000 if when == "this_week" else 0}
    assert got == {where: want for where in got}
    for kind, lines in emails.items():
        lost = [x for x in lines if "lost to deadlines" in x]
        owner = [x for x in lines if "for the owner" in x]
        assert len(lost) == 1 and "$90.00 on 1 item" in lost[0], (kind, lines)
        assert len(owner) == 1 and "$90.00 of their money passed its filing windows" in owner[0], (kind, lines)
    # how: the run's figures name the signal of each item they count lost, so no page needs the lists (large) or the
    # registry (not on the dashboard's copy) to tell the owner's loss from a biller's
    if figures == "this_build":
        assert signals == {k: {"F2": "TAKEBACK", "F4": "FEE_SKIM"} for k in signals}, signals


# ------------------------------------------------------------------------------------------------------ the alert
def test_the_deadline_alert_counts_the_billers_money_and_names_the_owners_apart(owned):
    """The alert of money reaching its filing deadline within 30 days counts the billers' items; the routine lower rate's
    claims closing then are named apart, once, never added into its dollars."""
    from remitwatch.alerts import run_alerts
    today = runtime.practice_today()
    conn = sqlite3.connect(owned)
    conn.row_factory = sqlite3.Row
    try:
        run_alerts(conn, today=today)
        got = [dict(r) for r in conn.execute("SELECT title, detail, cents_recent FROM alerts WHERE kind='DEADLINE'")]
    finally:
        conn.close()
    assert len(got) == 1, got
    a = got[0]
    detail = json.loads(a["detail"])
    assert (detail["count"], detail["cents"]) == (2, 1_500 + 120_000), detail
    assert detail["owner_work"] == {"n": 1, "cents": 300_000}, detail
    assert a["title"].startswith("2 open findings worth $1,215 reach their filing deadline by"), a["title"]
    assert a["title"].count("Contract questions for the owner") == 1 and "$3,000" in a["title"], a["title"]


def test_the_owners_claims_reaching_their_windows_raise_the_alert_on_their_own(owned):
    """With no biller's appeal due within 30 days, the routine lower rate whose claims close in 5 days ($3,000) still raises
    the alert, said as the owner's: money reaching its windows is never silent, and never counted as the billers'."""
    from remitwatch.alerts import run_alerts
    today = runtime.practice_today()
    conn = sqlite3.connect(owned)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("UPDATE findings SET status='appealed', work_state='waiting' WHERE finding_id IN (?,?)", (_fid("b_due"), _fid("b_under")))
        conn.commit()
        run_alerts(conn, today=today)
        got = [dict(r) for r in conn.execute("SELECT title, detail, cents_recent, n_recent FROM alerts WHERE kind='DEADLINE'")]
    finally:
        conn.close()
    assert len(got) == 1, got
    a = got[0]
    detail = json.loads(a["detail"])
    assert (detail["count"], detail["cents"], a["n_recent"], a["cents_recent"]) == (0, 0, 0, 0), (detail, a)
    assert detail["owner_work"] == {"n": 1, "cents": 300_000}, detail
    assert a["title"].startswith("Contract questions for the owner: 1 with $3,000 of claims reach their filing windows by"), a["title"]


# ------------------------------------------------------------------------------------------------------------ the pages
def test_the_pages_draw_the_owners_work_after_the_claims_under_its_own_line(owned, tmp_path, monkeypatch):
    """What a person sees, drawn by the pages themselves from the server's answers (tests/owner_work_page.js): the
    Worklist asks for the owner's work last and lists every claim before it, under one "For the owner" line, each of its
    rows marked as the owner's; the counts at the top are the billers' items, the owner's open questions one segment of
    their own; Today says the owner's line once, outside Work now, and its link opens the owner's own list."""
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    c = P2._site(monkeypatch, owned)
    params = {"category": WORKLIST, "live": 1, "status": "all", "state": "todo", "sort": "value", "limit": 20, "offset": 0, "owner_last": 1}
    answers = {
        "/api/brief": c.get("/api/brief").json(),
        "/api/desk": c.get("/api/desk", params={"category": WORKLIST, "status": "all", "state": "todo", "tileset": "state"}).json(),
        "/api/findings": c.get("/api/findings", params=params).json(),
        "/api/payers": c.get("/api/payers").json(),
        "/api/meta": c.get("/api/meta").json(),
        "/api/ema/today": c.get("/api/ema/today").json(),
        "/api/ema/blind": c.get("/api/ema/blind").json(),
        "/api/hide": {"rules": []},
        "/api/results/scoreboard": c.get("/api/results/scoreboard").json(),
        "/api/results": c.get("/api/results").json(),
    }
    src = tmp_path / "answers.json"
    src.write_text(json.dumps(answers), encoding="utf-8")
    import subprocess
    res = subprocess.run(["node", os.path.join(HERE, "owner_work_page.js"), os.path.join(SRC, "static"), str(src)],
                         capture_output=True, text=True, timeout=120)
    assert res.returncode == 0, res.stderr[-3000:]
    out = json.loads(res.stdout)
    assert "owner_last=1" in out["list_call"] and "owner" in out["list_call"].split("category=")[1].split("&")[0], out["list_call"]
    flags = [r["owner"] for r in out["rows"]]
    assert flags == sorted(flags) and sum(flags) == 3 and len(flags) == 7, out["rows"]           # every claim first
    assert {r["id"] for r in out["rows"] if r["owner"]} == owner_ids(OWNER_TODO), out["rows"]
    assert out["owner_badges"] == 3, out
    assert len(out["groups"]) == 1 and out["groups"][0].startswith("For the owner: 3 contract questions · $53,400 in this list."), out["groups"]
    assert out["owner_seg"] and out["owner_seg"].startswith("For the owner 4"), out["owner_seg"]
    work_now = [x for x in out["segs"] if x.startswith("Work now")]
    assert work_now and work_now[0].startswith("Work now 4") and "$1,425" in work_now[0], out["segs"]
    assert len(out["today_owner"]) == 1 and out["today_owner"][0].startswith("Contract questions for the owner: 4, $55,400."), out["today_owner"]
    assert out["today_text"].count("Contract questions for the owner") == 1, out["today_text"]
    goes = out["today_owner_goes"]
    assert goes and goes["owner"] == "only" and goes["state"] == "work_now,waiting", goes
    # Results: the owner's line once, under the four figures and in none of them, with what their windows took; the items
    # by state with Work now the billers' and the owner's open questions a tile of their own that opens their list
    assert out["results_owner"] and out["results_owner"].startswith("Contract questions for the owner: 4, $55,400.00. In none of the four"), \
        out["results_owner"]
    assert "$700.00 of their money passed its filing windows (1 item)" in out["results_owner"], out["results_owner"]
    tiles = {t["key"]: t["text"].replace(" ", "") for t in out["results_tiles"]}       # label, count and dollars, run together
    assert tiles.get("owner_work") == "Contractquestionsfortheowner4$55,400.00", tiles
    assert tiles.get("state:work_now") == "Worknow5$1,510.00", tiles                   # the billers' items and EMA's unposted payment
