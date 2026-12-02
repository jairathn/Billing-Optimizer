"""
The trace (remitwatch.hindsight): the net under the named rules. Activity of a handled-evidence kind since an item's
listing evidence holds the item only while it waits for the answer to that activity (the owner, 2 Dec 2026: "If a payer
denied something, it got worked, and the payer denied it again, just because it was worked once doesn't mean it never
needs to be worked again"):
- worked, then denied again: Work now at once, with the new answer and the next step;
- worked, then partly paid: Work now for the rest;
- worked and nothing since: Waiting, visible with its dollars and the day it comes back, and Work now on that day;
- worked twice and denied twice the same way: still listed.
Every open item carries what the trace checked and found (the drawer's block); the miss record names the items that
left the list on evidence dated before they were listed, and the items people closed as already worked or paid.

Every row is invented (tests/ema_fixtures.py, the builders of tests/test_ema_wiring.py). Each case runs on the server's
file store and on the serverless compact image (a store held in memory, as cloud.py makes it).
"""
from __future__ import annotations

import json

import pytest

from remitwatch import api, hindsight, report, states, story
from remitwatch import ema_ledger as el
from remitwatch import ema_reports as er
from remitwatch.store import Store
from tests.test_ema_wiring import (D, F, S, SALT_HEX, SVC, _env, adj, charge, items, load, pay, remit,  # noqa: F401  (_env: autouse)
                                   run)

ANSWER = "2026-04-20"           # the payer's next answer, after the activity of Apr 10


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


@pytest.fixture
def world(kind, tmp_path, monkeypatch):
    """A store of the kind asked for and its posting ledger."""
    if kind == "compact":
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setenv("REMITWATCH_EMA_REPORTS", "all")
        s = Store(":memory:", compact=True)
    else:
        s = Store(str(tmp_path / "store.sqlite"))
    er.ensure_schema(s.conn)
    s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (SALT_HEX,))
    s.conn.commit()
    lg = el.Ledger.open(str(tmp_path / f"ledger_{kind}.sqlite"))
    yield s, lg
    lg.close()
    s.close()


def open_denial(store, ledger, tmp_path, extra=()):
    """Claim 1 (EMA claim 1): a 99213 charged $150, denied by Blue Cross on Mar 28 (835 trace 1, paid $0, CO-16). EMA
    posted the $0 answer on Mar 31 and left the $150 open. A later charge on EMA claim 99 carries Production's as_of to
    May 1. The A/R pairs claim 1 with EMA claim 1."""
    remit(store, trace=F.check_no(1), paid_on="2026-03-28",
          claims=[{"pcn": F.claim_id(1), "lines": [(S, "99213", 150, 0, [("CO", "16", 150)])]}])
    rows = [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 0, posted=D(2026, 3, 31)),
            charge(F.link_no(99), cpt="99212", patient=3, svc=D(2026, 3, 20), posted=D(2026, 5, 1), status="Payment Pending")]
    ar = [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), status="Denied", denial=150, current=0, aging=D(2026, 4, 25), svc=SVC)]
    load(store, ledger, tmp_path, rows + list(extra), ar)


def worked(link_no: int = 1, posted=D(2026, 4, 10), cents: float = 20):
    """The activity: a contractual adjustment EMA posted on the line after the denial (a handled-evidence kind)."""
    return adj(F.link_no(link_no), "CO-45", cents, posted=posted, contractual=True)


def denied_again(store, paid_on: str = ANSWER, reason: str = "16", paid: float = 0):
    """Blue Cross answers the same service again: a denial, or a part payment with the rest denied."""
    adjs = [("CO", reason, 150 - paid)] if not paid else [("CO", "45", 40), ("CO", reason, 150 - paid - 40)]
    remit(store, trace=f"55500{paid_on[-2:]}{reason}", paid_on=paid_on,
          claims=[{"pcn": F.claim_id(1), "lines": [(S, "99213", 150, paid, adjs)]}])


def service_items(store):
    return [i for i in items(store, "signal != 'NOT_SENT'") if i["service_date"] == S and i["status"] in ("open", "in_progress", "appealed")
            and not i["stale"]]


def the_item(store):
    got = [i for i in service_items(store) if i["state_rule"] in hindsight.RULES]
    assert len(got) == 1, [(i["signal"], i["work_state"], i["state_rule"]) for i in service_items(store)]
    return got[0]


# ------------------------------------------------------------------------------------------- worked once is never done
def listed_at_once(store):
    """The service's open items after a payer's newer answer: on Work now, none held or closed by the trace."""
    got = service_items(store)
    assert got and all(i["work_state"] == "work_now" and i["state_rule"] not in (hindsight.RULE, hindsight.RULE_SETTLED)
                       for i in got), [(i["signal"], i["work_state"], i["state_rule"]) for i in got]
    return got


def ema_answer(day, *, paid=0, reason="16", check="PAPER-7"):
    """The payer's answer EMA posted under a check no 835 on file carries: the posting, and its reason that day."""
    rows = [pay(F.link_no(1), check, paid, posted=day)]
    return rows + ([adj(F.link_no(1), f"CO-{reason}", 130 - paid, posted=day)] if reason else [])


def test_worked_and_nothing_since_waits_visibly_and_comes_back_on_its_day(world, tmp_path):
    store, lg = world
    open_denial(store, lg, tmp_path, [worked()])
    run(store, today="2026-05-03")
    it = the_item(store)
    # held, never dropped: on the Waiting list with its dollars, what was found and the day it comes back
    assert (it["work_state"], it["state_rule"], it["follow_up_on"]) == ("waiting", hindsight.RULE, "2026-06-02")
    assert (it["shortfall_cents"] or it["charge_cents"]) == 15000 and it["ema_balance_cents"] == 13000
    assert it["state_basis"].startswith("Something happened on this claim since Mar 28, 2026: a contractual adjustment of $20.00 "
                                        "(CO-45) posted in EMA on Apr 10, 2026. Check it before working it. It comes back on Jun 2, 2026")
    # a later run keeps the day it started (never a new 30 days each run), and on that day it is Work now again
    run(store, today="2026-05-20")
    assert the_item(store)["follow_up_on"] == "2026-06-02"
    run(store, today="2026-06-03")
    it = the_item(store)
    assert (it["work_state"], it["state_rule"]) == ("work_now", hindsight.RULE_BACK)
    assert it["state_basis"].startswith("Nothing settled it by Jun 2, 2026. Something happened on this claim since Mar 28, 2026")


def test_worked_then_denied_again_is_work_now_at_once_with_the_next_step(world, tmp_path):
    store, lg = world
    # the payer's new denial on an 835: the item rests on that answer, Work now with its next step
    open_denial(store, lg, tmp_path, [worked()])
    denied_again(store)
    run(store, today="2026-05-03")
    (it,) = listed_at_once(store)
    assert it["payment_date"] == ANSWER
    assert story.explain(store.conn, it["finding_id"], today="2026-05-03")["next_step"]["action"]


def test_worked_then_denied_again_in_ema_is_work_now_with_that_answer_and_the_next_step(world, tmp_path):
    store, lg = world
    # the payer's new denial only EMA shows (no 835 on file): the trace's own rule lists it with that answer
    open_denial(store, lg, tmp_path, [worked()] + ema_answer(D(2026, 4, 20)))
    run(store, today="2026-05-03")
    listed_at_once(store)
    it = the_item(store)
    assert (it["work_state"], it["state_rule"]) == ("work_now", hindsight.RULE_ANSWERED)
    assert it["state_basis"] == ("Worked since the payer's answer of Mar 28, 2026 (a contractual adjustment of $20.00 (CO-45) posted in "
                                 "EMA on Apr 10, 2026), and Anthem / BCBS answered again on Apr 20, 2026 (CO-16): appeal at the next "
                                 "level, or send a corrected claim if the denial names something to fix.")


def test_worked_then_partly_paid_comes_back_for_the_rest(world, tmp_path):
    store, lg = world
    # the item the trace holds, on each store kind's own facts; then the payer pays part of it after the work
    open_denial(store, lg, tmp_path, [worked()])
    run(store, today="2026-05-03")
    it = the_item(store)
    assert it["work_state"] == "waiting"
    fx = states.facts_of(store.conn, [it], today="2026-05-03")[it["finding_id"]]
    fx["r835"]["rows"].append({"claim_key": "later", "line_key": "later-0", "date": ANSWER, "svc": S, "code": "99213", "ocode": None,
                               "paid": 3000, "status": "1", "payer": "BLUE CROSS TEST", "adj": [("CO", "16", 12000)], "rmk": [],
                               "tk": "TXLATER", "trace": "LATER1"})
    fx.pop("_touches", None)
    st = _decide(fx)
    # never held and never closed: Work now at once with what was paid and the next step for the rest
    assert (st["work_state"], st["rule"]) == ("work_now", hindsight.RULE_ANSWERED)
    assert st["state_basis"] == ("Worked since the payer's answer of Mar 28, 2026 (a contractual adjustment of $20.00 (CO-45) posted in "
                                 "EMA on Apr 10, 2026), and Anthem / BCBS paid $30.00 on Apr 20, 2026: check what is still open "
                                 "($130.00 is still open in EMA) and appeal the rest.")


def test_worked_twice_and_denied_twice_the_same_way_stays_listed(world, tmp_path):
    store, lg = world
    open_denial(store, lg, tmp_path, [worked(), worked(posted=D(2026, 4, 25), cents=5)] + ema_answer(D(2026, 4, 20))
                + ema_answer(D(2026, 5, 1), check="PAPER-8", reason=None))
    run(store, today="2026-05-03")
    listed_at_once(store)
    it = the_item(store)
    assert (it["work_state"], it["state_rule"]) == ("work_now", hindsight.RULE_ANSWERED)
    assert "answered again on May 1, 2026" in it["state_basis"]
    # and on the next run too: worked twice is never done
    run(store, today="2026-05-10")
    listed_at_once(store)


def test_an_answer_the_same_day_as_the_activity_never_holds_the_item(world, tmp_path):
    store, lg = world
    open_denial(store, lg, tmp_path, [worked(posted=D(2026, 4, 20))] + ema_answer(D(2026, 4, 20)))
    run(store, today="2026-05-03")
    listed_at_once(store)
    assert the_item(store)["state_rule"] == hindsight.RULE_ANSWERED


# ----------------------------------------------------------------------------------------- the trace on every item
def test_every_open_item_carries_what_the_trace_checked_and_the_drawer_shows_it(world, tmp_path):
    store, lg = world
    open_denial(store, lg, tmp_path)
    run(store, today="2026-05-03")
    listed = [i for i in service_items(store) if i["work_state"] == "work_now"]
    assert listed
    for it in listed:
        tr = json.loads(it["trace"])
        assert tr["since"] == "2026-03-28" and tr["kinds"] == {}
        # an item still listed says the trace found nothing since the payer's answer, source by source
        assert tr["text"].startswith("The trace found nothing since the payer's answer of Mar 28, 2026: 835s from every payer: "
                                     "none since Mar 28, 2026; 837s: none since Mar 28, 2026; EMA postings: none since Mar 31, 2026;")
        assert "A/R notes: none since Mar 28, 2026" in tr["text"]
        got = story.explain(store.conn, it["finding_id"], today="2026-05-03")
        assert got["trace"]["text"] == tr["text"] and "trace" not in got["state"]


def test_the_dashboards_copy_shows_the_runs_trace(world, tmp_path):
    from remitwatch import cloud
    store, lg = world
    open_denial(store, lg, tmp_path, [worked()])
    run(store, today="2026-05-03")
    it = the_item(store)
    path = str(tmp_path / "serving.sqlite")
    cloud.build_serving(store.conn, path)
    copy = Store(path)
    try:
        got = story.explain(copy.conn, it["finding_id"], today="2026-05-03")
        assert got["trace"]["text"] == json.loads(it["trace"])["text"]
        assert copy.conn.execute("SELECT state_rule FROM findings WHERE finding_id = ?", (it["finding_id"],)).fetchone()[0] == hindsight.RULE
    finally:
        copy.close()


def test_the_trace_names_what_it_found_by_source(world, tmp_path):
    store, lg = world
    open_denial(store, lg, tmp_path, [worked()] + ema_answer(D(2026, 4, 20)))
    run(store, today="2026-05-03")
    tr = json.loads(the_item(store)["trace"])
    assert tr["found"]["835"] == 0 and tr["found"]["ema"] >= 2 and tr["kinds"]["ema_contractual"] == "2026-04-10"
    assert "835s from every payer: none since Mar 28, 2026" in tr["text"]
    assert "EMA postings: " in tr["text"] and "on Apr 20, 2026" in tr["text"]


# -------------------------------------------------------------------------------------------- settled with its proof
def _decide(fx, today="2026-05-03"):
    """The hook alone (states._decide's last fallback) on hand-made facts: what it puts."""
    res: dict = {}

    def put(state, rule, basis, rows=None, follow=None):
        res.update(work_state=state, rule=rule, state_basis=basis, follow_up_on=follow, evidence=list(rows or []))
        return res
    return hindsight.decide(fx, res, today, put)


def test_a_line_settled_since_the_activity_closes_with_its_proof_and_a_write_off_never_does():
    st = _decide(_fx(lines=[_line(balance=0, ins_paid=130, contractual=20, as_of="2026-05-01")]))
    assert (st["work_state"], st["rule"]) == ("done", hindsight.RULE_SETTLED)
    assert "charge $150.00 = insurance paid $130.00 + contractual $20.00 + written off $0.00" in st["state_basis"]
    # the same $0 reached by a write-off after the listing is a person's decision, never a settlement
    st = _decide(_fx(lines=[_line(balance=0, ins_paid=0, contractual=20, nonc=130, as_of="2026-05-01")],
                     reasons=[_reason("CO-45", contr=20, cls="routine"), _reason("CO-197", nonc=130, cls="nonroutine")]))
    assert st["rule"] != hindsight.RULE_SETTLED and st["work_state"] == "waiting"
    # a report dated before the activity proves nothing about it, nor does a line still open
    assert _decide(_fx(lines=[_line(balance=0, ins_paid=130, contractual=20, as_of="2026-04-05")]))["work_state"] == "waiting"
    assert _decide(_fx(lines=[_line(balance=50, ins_paid=80, contractual=20, as_of="2026-05-01")]))["work_state"] == "waiting"
    # nothing held at all when no handled evidence came since the listing
    assert _decide(_fx(lines=[], reasons=[])) is None


def _line(*, balance, ins_paid, contractual, nonc=0, as_of):
    return {"charges": 15000, "ins_paid": ins_paid * 100, "contractual": contractual * 100, "noncontractual": nonc * 100,
            "pat_paid_joined": 0, "pat_adj_joined": 0, "balance": balance * 100, "as_of": as_of, "pat_join": "one"}


def _reason(code, *, contr=0, nonc=0, cls):
    g, c = code.split("-")
    return {"grp": g, "code": c, "contr": contr * 100, "nonc": nonc * 100, "cls": cls, "first": "2026-04-10", "last": "2026-04-10",
            "payer": "BLUE CROSS TEST"}


def _fx(*, lines, reasons=None):
    """An 835 denial of Mar 28 (no later answer), and EMA's line and reasons as given: the facts states.decide reads."""
    item = {"finding_id": "f" * 24, "signal": "DENIED_OTHER", "category": "denial", "status": "open", "payer_group": "BCBS",
            "payment_date": "2026-03-28", "service_date": "2026-03-02", "procedure_code": "99213", "shortfall_cents": 15000,
            "expected_cents": 15000, "carc": "CO-197", "evidence": "{}", "appeal_deadline": "2026-09-24"}
    return {"item": item, "outcome": None, "r835": {"rows": [], "plb": [], "bill": None}, "s837": [], "ar": [], "rw": [], "exports": [],
            "ema": {"lines": lines, "pays": [], "reasons": reasons if reasons is not None else [_reason("CO-45", contr=20, cls="routine")],
                    "events": [], "twins": [], "links": []},
            "ctx": {}}


# ---------------------------------------------------------------------------------------------------- the miss record
def test_an_item_that_left_on_evidence_dated_before_its_listing_is_a_miss_with_its_kind(world, tmp_path):
    store, lg = world
    open_denial(store, lg, tmp_path)
    run(store, today="2026-05-03")
    fid = next(i["finding_id"] for i in service_items(store) if i["work_state"] == "work_now")
    # a late feed: EMA's next report brings a contractual adjustment dated Apr 10, before the item was listed (May 3)
    load(store, lg, tmp_path, [worked(), charge(F.link_no(98), cpt="99212", svc=D(2026, 4, 30), posted=D(2026, 5, 4))])
    run(store, today="2026-05-04")
    got = store.conn.execute("SELECT how, kind, kind_date, listed_on, signal, code FROM hindsight_misses WHERE finding_id = ?",
                             (fid,)).fetchall()
    assert [tuple(r) for r in got] == [("rules", "ema_contractual", "2026-04-10", "2026-05-03", the_item(store)["signal"], "99213")]
    # the item it moved has a decision-log row naming the evidence kind and its date
    rows = [json.loads(r[0]) for r in store.conn.execute("SELECT evidence FROM item_decisions WHERE finding_id = ? AND kind = 'state'",
                                                          (fid,))]
    assert any({"source": "hindsight", "kind": "ema_contractual", "day": "2026-04-10"}.items() <= e.items()
               for ev in rows for e in ev if isinstance(e, dict)), rows
    s = hindsight.week_summary(store.conn, "2026-05-04")
    assert s["n"] == 1 and s["by_kind"][0][:2] == ["ema_contractual", 1]
    lines = hindsight.week_lines(s)
    assert lines[1].startswith("Listed but already handled: 1 items, $") and "a contractual adjustment posted in EMA (1)" in lines[1]
    assert report.misses_section(store, "2026-05-04")[:2] == lines[:2]


def test_a_person_closing_an_item_as_already_paid_is_a_miss_and_the_note_is_never_kept(world, tmp_path):
    from remitwatch import actions
    store, lg = world
    open_denial(store, lg, tmp_path)
    run(store, today="2026-05-03")
    fid = next(i["finding_id"] for i in service_items(store) if i["work_state"] == "work_now")
    actions.apply(store.conn, {"kind": "status", "finding_id": fid, "status": "dismissed", "notes": "Already paid in EMA: TESTPATIENT",
                               "actor": "biller", "at": "2026-05-03T15:00:00Z"})
    store.conn.commit()
    run(store, today="2026-05-04")
    got = store.conn.execute("SELECT how, said, kind FROM hindsight_misses WHERE finding_id = ?", (fid,)).fetchall()
    assert [tuple(r) for r in got] == [("person", "already_paid", "none_on_file")]
    dump = json.dumps(hindsight.bundle_part(store.conn, today="2026-05-04"))
    assert fid in dump and "TESTPATIENT" not in dump and "2026-" not in dump


def test_the_waiting_count_line_counts_what_its_list_holds(world, tmp_path, monkeypatch):
    store, lg = world
    open_denial(store, lg, tmp_path, [worked()])
    run(store, today="2026-05-03")
    monkeypatch.setattr(api, "_run_anchor", lambda: None)       # the list as the run stored it (no person's newer status)
    cols = {r[1] for r in store.conn.execute("PRAGMA table_info(findings)")}
    where, params = api._state_sql("traced", cols, "2026-05-03")
    n = store.conn.execute(f"SELECT COUNT(*) FROM findings WHERE {where}", params).fetchone()[0]
    assert n == 1 and ("traced", "traced", None) in api.STATE_TILES
