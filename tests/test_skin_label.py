"""
The owner's decision of 29 Nov 2026: "Skin subs should be able to be worked if they are within the claim window, but they
should have a label attached to clearly indicate it's a skin sub case. Otherwise it will look extremely confusing to
billers and they may waste time chasing it only to realize it's a skin sub thing and they don't want to chase it."

  A. the skin substitute policy of 28 Nov (states.SKIN_RULE) is off unless the owner turns it on: with no switch on file
     nothing is held and skin substitute items are ordinary work, in Work now inside their windows (tests/test_skin_subs.py
     holds the policy itself, turned on explicitly, and that it still works when the owner turns it on);
  B. every item that involves a skin substitute carries a label (states.skin_kind: 'product' or 'application'), stored as
     findings.skin_kind for every item, on every list, the item's panel, Find a claim and both CSV views, on both hosts; a
     row saved before the column is labeled by the same rule;
  C. the label is only a label: with the policy off every count, list and figure is what it was with no policy at all (main
     before the 28 Nov policy) and with no label column, and no decision row is written for it.

Every patient, claim, payer and amount is invented (tests/ema_fixtures.py and the builders of tests/test_states.py and
tests/test_skin_subs.py), on both store kinds (the server's file store and the compact image) and both hosts (a server's
store and Vercel's dashboard copy).
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess

import pytest

from remitwatch import codes, insights, report, results, runlog, runtime, states
from remitwatch import ema_ledger as el
from remitwatch import ema_reports as er
from remitwatch.detect import EXTRA_FINDING_COLS, Detector
from remitwatch.store import Store
from tests import ema_fixtures as F
from tests.test_skin_subs import (MONEY_CATS, ROOT, SKIN, STATIC, _schema, compact_store, owner_turns_it_on, skin_claim, skin_item,
                                  skin_world)
from tests.test_states import TODAY, event, item, ln, remit
from tests.test_states import _env as _states_env  # noqa: F401  (the same environment as test_states)

SAY = "a special case. Check it before you work it, and let it go if it is not worth chasing."


@pytest.fixture(params=["file", "compact"])
def store(request, tmp_path):
    """Both store kinds with no switch on file: the policy as the owner left it on 29 Nov 2026 (off)."""
    s = _schema(Store(str(tmp_path / "store.sqlite"))) if request.param == "file" else compact_store()
    yield s
    s.close()


LABEL_COLS = ("work_state", "state_rule", "state_basis", "owner_policy", "follow_up_on", "late_until", "late_kind", "closes_on", "skin_kind")


def restate(store, today: str = TODAY, run_id: str = "rs") -> dict:
    """The run's own state step (detect.Detector._set_states, where the save labels every item) on the rows as stored,
    written back: {finding_id: row}."""
    rows = [dict(r) for r in store.conn.execute("SELECT * FROM findings WHERE COALESCE(stale,0)=0")]
    Detector(store, run_id=run_id, today=today)._set_states(rows)
    store.conn.executemany(f"UPDATE findings SET {', '.join(c + '=?' for c in LABEL_COLS)} WHERE finding_id=?",
                           [tuple(r.get(c) for c in LABEL_COLS) + (r["finding_id"],) for r in rows])
    store.conn.commit()
    return {r["finding_id"]: r for r in rows}


# ------------------------------------------------------------------------------------------------------- the rule
EDGES = [("Q4099", None), ("Q4100", "product"), ("Q4186", "product"), ("Q4999", "product"), ("Q5000", None), ("A1999", None),
         ("A2000", "product"), ("A2999", "product"), ("A3000", None), ("Q4001", None), ("C9250", None), ("C9363", None),
         ("15270", None), ("15271", "application"), ("15275", "application"), ("15278", "application"), ("15279", None),
         ("q4186", "product"), (" Q4186 ", "product"), ("a2001", "product"), ("Q4186-KX", "product"), ("Q4186 KX", "product"),
         ("HC:Q4186:KX", "product"), ("15275-59", "application"), (" 15275 ", "application"), ("Q41000", None), ("Q41", None),
         ("99213", None), ("", None), (None, None),
         # a facility's application codes (review r-7): labeled, never in the policy's scope (see below)
         ("C5270", None), ("C5271", "application"), ("C5275", "application"), ("C5278", "application"), ("C5279", None),
         ("c5271-59", "application")]


@pytest.mark.parametrize("code,kind", EDGES)
def test_the_label_rule_at_every_edge(code, kind):
    assert codes.skin_substitute_kind(code) == kind
    assert states.skin_kind({"line_key": "LK-1", "billed_code": code}) == kind
    assert states.skin_kind({"line_key": "LK-1", "billed_code": None, "procedure_code": code}) == kind


def test_a_facilitys_application_code_is_labeled_but_never_in_the_policys_scope():
    """Review r-7: a surgery center bills applying a low-cost skin substitute as C5271 to C5278; the label shows it (the owner's
    decision of 29 Nov 2026: every item that involves a skin substitute). The policy's scope stays as the owner decided it
    on 28 Nov (15271 to 15278 beside a product), so turning the policy on sets none of these aside."""
    assert not codes.is_skin_substitute_application("C5271")
    fx = {"item": {"line_key": "LK-1", "billed_code": "C5271", "service_date": "2026-03-02"},
          "r835": {"bill_services": [("2026-03-02", "Q4186"), ("2026-03-02", "C5271")]}, "ema": {}, "s837": []}
    assert states.skin_scope(fx) is None
    assert states.skin_scope(dict(fx, item=dict(fx["item"], billed_code="15271"))) is not None       # (the control)


@pytest.mark.parametrize("it,owed", [
    ({"signal": "CREDIT_BALANCE", "category": "refund", "state_rule": "credit_refund"}, True),
    ({"signal": "REMIT_NOT_POSTED", "category": "fees", "state_rule": "post_payment"}, True),
    ({"signal": "REMIT_NOT_POSTED", "category": "fees", "state_rule": None}, True),
    ({"signal": "DENIED_AUTH", "category": "denial", "state_rule": "patient_paid_co"}, True),        # the patient's money
    ({"signal": "DENIED_AUTH", "category": "denial", "state_rule": "possible_overpayment"}, True),
    ({"signal": "TAKEBACK", "category": "fees", "state_rule": "credit_unposted_takeback"}, True),
    ({"signal": "UNDERPAID_VS_OWN_RATE", "category": "refund", "state_rule": None}, True),
    ({"signal": "DENIED_AUTH", "category": "denial", "state_rule": "open"}, False),                  # chasing: the owner's words
    ({"signal": "TAKEBACK", "category": "fees", "state_rule": "open"}, False),                       # disputing it is chasing too
    ({}, False),
])
def test_the_labels_words_never_say_let_it_go_for_money_owed_back_or_to_post(it, owed):
    """Review r-1: what the practice owes back or must post is never the owner's to let go (the policy never covers it:
    states.SKIN_OWE_RULES, SKIN_NOT_RECOVERY), so the label's words for it say to work it as usual (states.skin_owed)."""
    assert states.skin_owed(it) is owed


@pytest.mark.parametrize("it,mixed,code", [
    ({"line_key": None, "evidence": {"codes": ["99213", "Q4186"]}}, True, "Q4186"),          # a visit beside the product
    ({"line_key": None, "evidence": {"codes": ["15275", "Q4186"]}}, False, "Q4186"),         # the product and its application only
    ({"line_key": None, "evidence": {"codes": {"99213": 5, "11102": 3, "17000": 4, "Q4186": 1}}}, True, "Q4186"),   # 1 code of 4
    ({"line_key": None, "evidence": {"codes": ["99213", "15275"]}}, True, "15275"),
    ({"line_key": None, "procedure_code": "A2001", "billed_code": "A2001",                      # a routine-rate review: its one code
      "evidence": {"claims": [["C1", "2026-03-02", 21000, "2026-09-24"]]}}, False, "A2001"),
    ({"line_key": None, "procedure_code": "99213", "billed_code": "99213",                      # a visit's code first on the item
      "evidence": {"unpaid": [["99213", "2026-03-02"], ["Q4186", "2026-03-02"]]}}, True, "Q4186"),
    ({"line_key": None, "evidence": {"codes": ["99213", "11102"]}}, False, None),
    ({"line_key": "LK-1", "billed_code": "Q4186-KX", "procedure_code": "Q4186"}, False, "Q4186-KX"),   # a line: its own code
    ({"line_key": "LK-1", "billed_code": "99213", "procedure_code": "Q4186"}, False, None),
])
def test_an_item_with_other_services_beside_the_skin_substitute_says_so_and_names_the_skin_code(it, mixed, code):
    """Review r-1: a whole-claim item or a repricing request that stands for other services beside the skin substitute is
    money still worth chasing (states.skin_scope), so its label says so (states.skin_mixed); the code the words name is the
    skin substitute's, never a visit's (states.skin_code)."""
    for ev in (it.get("evidence", {}), json.dumps(it.get("evidence", {}))):
        x = dict(it, evidence=ev, service_date="2026-03-02")
        assert (states.skin_mixed(x), states.skin_code(x)) == (mixed, code), x


def test_the_api_says_owed_for_a_refund_or_a_posting_and_nothing_for_an_item_with_no_label():
    """Review r-1, the API's one place for both hosts (api._with_skin): the label's words follow each row's own work."""
    import remitwatch.api as api
    rows = api._with_skin([
        dict(finding_id="R1", line_key="LK-1", billed_code="Q4186", signal="CREDIT_BALANCE", category="refund", state_rule="credit_refund", skin_kind="product"),
        dict(finding_id="R2", line_key="LK-2", billed_code="A2001", signal="REMIT_NOT_POSTED", category="fees", state_rule="post_payment", skin_kind="product"),
        dict(finding_id="R3", line_key="LK-3", billed_code="15275", signal="DENIED_AUTH", category="denial", state_rule="open", skin_kind="application"),
        dict(finding_id="R4", line_key="LK-4", billed_code="99213", signal="CREDIT_BALANCE", category="refund", state_rule="credit_refund", skin_kind="")])
    got = {r["finding_id"]: tuple(r[k] for k in api.SKIN_WORDS) for r in rows}
    assert got == {"R1": ("product", "Q4186", True, False), "R2": ("product", "A2001", True, False),
                   "R3": ("application", "15275", False, False), "R4": (None, None, False, False)}, got


def test_a_line_goes_by_its_own_billed_code_with_or_without_a_product_on_the_bill():
    """An application code is labeled on its own line whatever the bill carries (the policy's scope needs a product the
    same day; the label never does); a visit line beside a product is not labeled."""
    assert states.skin_kind({"line_key": "LK-1", "billed_code": "15275", "procedure_code": "15275"}) == "application"
    assert states.skin_kind({"line_key": "LK-1", "billed_code": "99213", "procedure_code": "Q4186"}) is None
    assert states.skin_kind({"line_key": "LK-1", "billed_code": None, "original_procedure_code": "Q4186", "procedure_code": "99213"}) == "product"


@pytest.mark.parametrize("ev,proc,kind", [
    ({"codes": ["99213", "15275"]}, None, "application"),                      # a whole-claim denial with an application
    ({"codes": ["15275", "Q4186"], "unpaid": [["15275", "2026-03-02"], ["Q4186", "2026-03-02"]]}, None, "product"),  # product first
    ({"codes": ["99213", "11102"]}, None, None),
    ({"claims": [["C1", "2026-03-02", 21000, "2026-09-24"]]}, "Q4186", "product"),   # a routine-rate review: its one code
    ({"codes": {"A2001": 2, "99213": 1}}, None, "product"),                    # a repricing request: its codes as keys
    ({"claims": [["C1", "2026-03-02", "15277", 1000, 1200, "2026-09-24"]]}, None, "application"),   # its claims' codes
    ({"lines": [["Q4186", "2026-03-02", 1, 3000]]}, None, "product"),           # an item from EMA alone
    ({}, None, None),
])
def test_an_item_with_no_line_carries_it_when_any_code_it_stands_for_is_one(ev, proc, kind):
    for evidence in (ev, json.dumps(ev)):                                       # as the run holds it, and as the store keeps it
        assert states.skin_kind({"line_key": None, "procedure_code": proc, "billed_code": proc, "service_date": "2026-03-02",
                                 "evidence": evidence}) == kind


# ------------------------------------------------------------------------------------- the run: every item, both kinds
def test_the_run_labels_every_item_and_holds_none_while_the_policy_is_off(store):
    """With no switch on file (off since 29 Nov 2026): the run stores the label on every item it saves, holds none, and every
    skin substitute item still inside its windows is in Work now."""
    skin_world(store)
    Detector(store, run_id="r1", today=TODAY).run()
    got = {(r[0], r[1]): (r[2], r[3], r[4]) for r in store.conn.execute(
        "SELECT patient_control_number, procedure_code, skin_kind, work_state, state_rule FROM findings WHERE COALESCE(stale,0)=0")}
    want = {(F.claim_id(1), "Q4186"): "product", (F.claim_id(1), "15275"): "application", (F.claim_id(2), "15275"): "application",
            (F.claim_id(3), "Q4001"): "", (F.claim_id(3), "C9250"): "", (F.claim_id(4), "A2001"): "product"}
    for key, kind in want.items():
        assert got[key][0] == kind, (key, got[key])
    assert all(v[0] == "" for k, v in got.items() if k not in want), got            # (the visit line, where it is listed)
    assert store.conn.execute("SELECT COUNT(*) FROM findings WHERE skin_kind IS NULL").fetchone()[0] == 0
    assert not any(v[2] == SKIN for v in got.values()), got
    assert {v[1] for k, v in got.items() if want.get(k)} == {"work_now"}, got
    assert states.skin_policy(store.conn)["on"] is False and states.skin_policy(store.conn)["default"] is True


def test_every_category_and_every_state_carries_the_label(store):
    """Denials, short payments, bundling, downcoding, credits, refunds owed, takebacks, postings and fees; work now, done,
    expired and accepted: the label goes by the codes alone, never by the state or the category."""
    tk = skin_claim(store)
    remit(store, trace="T2", paid_on="2026-04-20", claims=[{"pcn": F.claim_id(1, sub=2), "received": "2026-04-05",
                                                            "lines": [ln("Q4186", 3000, 2600, [("CO", "45", 400)], lcn="1")]}])
    skin_item(store, tk, fid="DONE")
    tk2 = skin_claim(store, pcn=F.claim_id(8), trace="T3", paid_on="2024-01-10")
    skin_item(store, tk2, fid="EXP", patient_control_number=F.claim_id(8), payment_date="2024-01-10", appeal_deadline="2024-07-08",
              service_date="2024-01-02")
    tk3 = skin_claim(store, pcn=F.claim_id(9), trace="T4", code="15275", charge=250)
    skin_item(store, tk3, fid="LET", code="15275", patient_control_number=F.claim_id(9), status="dismissed",
              status_changed_at="2026-04-02T10:00:00", shortfall_cents=25000)
    event(store, "LET", "manual", at="2026-04-02T10:00:00", frm="open", to="dismissed", note="not worth chasing")
    tk4 = skin_claim(store, pcn=F.claim_id(10), trace="T5", code="A2001", charge=2000)
    others = (("UP", "UNDERPAID_VS_OWN_RATE", "underpayment"), ("BU", "PROCEDURE_BUNDLED", "bundling"), ("DC", "DOWNCODE_RATE", "downcoding"),
              ("CR", "CREDIT_BALANCE", "refund"), ("TB", "TAKEBACK", "fees"), ("PO", "REMIT_NOT_POSTED", "denial"), ("FE", "FEE_SKIM", "fees"))
    for fid, signal, cat in others:
        skin_item(store, tk4, fid=fid, code="A2001", signal=signal, category=cat, carc=None, patient_control_number=F.claim_id(10),
                  evidence={"credit_cents": 20000} if signal == "CREDIT_BALANCE" else {})
    item(store, finding_id="VISIT", line_key=None, procedure_code="99213", billed_code="99213")     # a visit: no label
    got = restate(store)
    assert (got["DONE"]["work_state"], got["EXP"]["work_state"], got["LET"]["work_state"]) == ("done", "expired", "accepted"), \
        {k: got[k]["work_state"] for k in ("DONE", "EXP", "LET")}
    assert {k: got[k]["skin_kind"] for k in ("DONE", "EXP", "LET")} == {"DONE": "product", "EXP": "product", "LET": "application"}
    assert {fid: got[fid]["skin_kind"] for fid, _s, _c in others} == {fid: "product" for fid, _s, _c in others}
    assert got["VISIT"]["skin_kind"] == ""
    assert not any(r["state_rule"] == SKIN for r in got.values())


def test_the_label_is_never_a_tracked_field_and_writes_no_decision_row(store):
    """A run that only adds the label (a store saved before its column, the first run after the deploy) writes no decision
    row: the decision log tracks no label (runlog.TRACKED), and the item's own history is unchanged."""
    assert "skin_kind" not in runlog.TRACKED and "skin_kind" not in runlog.CARRIED
    skin_world(store)
    Detector(store, run_id="r1", today=TODAY).run()
    store.conn.execute("UPDATE findings SET skin_kind=NULL")         # as a store saved before the column holds it
    store.conn.commit()
    before = store.conn.execute("SELECT COUNT(*) FROM item_decisions").fetchone()[0]
    Detector(store, run_id="r2", today=TODAY).run()
    assert store.conn.execute("SELECT COUNT(*) FROM findings WHERE skin_kind='product'").fetchone()[0] == 2
    rows = store.conn.execute("SELECT kind, rule, change FROM item_decisions WHERE run_id='r2'").fetchall()
    assert not rows and store.conn.execute("SELECT COUNT(*) FROM item_decisions").fetchone()[0] == before, rows
    assert not store.conn.execute("SELECT COUNT(*) FROM item_decisions WHERE change LIKE '%skin_kind%'").fetchone()[0]


# --------------------------------------------------------------------------- nothing else moves (C), both store kinds
def figures(store, today: str = TODAY) -> dict:
    """Every number a person sees outside the item itself: Today's plan (work, batches, missed), Results' live figures and
    scoreboard, the policy's figure, the weekly deadline alert, the weekly report, and each item's state and ranking."""
    from remitwatch import alerts
    c = store.conn
    out = {"work": insights.work(c, today), "batches": insights.batches(c, today), "missed": insights.missed(c, today),
           "live": results.live_figures(c, today), "board": results.scoreboard(c, today)["counts"],
           "skin": results.skin_policy_figure(c, today)["n"],
           "items": [list(r) for r in c.execute("SELECT finding_id, status, work_state, state_rule, follow_up_on, COALESCE(shortfall_cents, 0), "
                                                "expected_value_cents, recovery_rate, appeal_deadline FROM findings "
                                                "WHERE COALESCE(stale,0)=0 ORDER BY finding_id")]}
    eng = alerts.AlertEngine(c, today=today)
    eng.deadline_rule()
    out["alerts"] = sorted([a["kind"], a.get("n_recent"), a.get("cents_recent")] for a in eng.active.values())
    # (without its title, which holds the minute it was written: two reports of one store differed where the clock's minute turned over
    # between them)
    out["report"] = report.build_report(store).split("\n", 1)[1]
    return json.loads(json.dumps(out, default=str, sort_keys=True))


def _priced(store) -> None:
    c = store.conn
    for code, cents in {"Q4186": 300000, "A2001": 200000, "15275": 25000, "Q4001": 8000, "C9250": 40000, "99213": 6000}.items():
        c.execute("UPDATE findings SET shortfall_cents=?, expected_cents=? WHERE procedure_code=?", (cents, cents, code))
    c.execute("UPDATE findings SET appeal_deadline='2026-05-20', legal_deadline=NULL, actionable='appeal' WHERE COALESCE(stale,0)=0")
    c.commit()


def test_with_the_policy_off_every_figure_is_what_it_was_without_the_policy_or_the_label(store, monkeypatch, tmp_path):
    """C: the same store analysed three ways gives the same numbers on Today, Work's plan, Results, the scoreboard, the
    deadline alert and the weekly report: with the policy off (no switch on file), with no policy at all (the code before
    the 28 Nov policy: main 4ef22b8), and with the label column emptied or gone. Then the owner turns the policy on and it
    sets aside exactly what it did when built."""
    monkeypatch.setattr(runtime, "practice_today", lambda days=0: (dt.date.fromisoformat(TODAY) + dt.timedelta(days=days)).isoformat())
    skin_world(store)
    Detector(store, run_id="r1", today=TODAY).run()
    _priced(store)
    restate(store, run_id="r1s")
    off = figures(store)
    assert off["skin"] == 0 and "Skin substitutes, not pursued" not in off["report"]
    assert off["work"]["total"]["cents"] > 300000 + 200000              # the skin substitute items are in the plan
    # no policy at all: the code before the 28 Nov policy, on the same store
    monkeypatch.setattr(states, "_skin_policy", lambda fx, res: None)
    restate(store, run_id="r1m")
    assert figures(store) == off
    monkeypatch.undo()
    monkeypatch.setattr(runtime, "practice_today", lambda days=0: (dt.date.fromisoformat(TODAY) + dt.timedelta(days=days)).isoformat())
    restate(store, run_id="r1o")
    # the label column emptied (a store saved before it), then gone: nothing counts or ranks by it
    store.conn.execute("UPDATE findings SET skin_kind=NULL")
    store.conn.commit()
    assert figures(store) == off
    store.conn.execute("ALTER TABLE findings DROP COLUMN skin_kind")
    store.conn.commit()
    assert figures(store) == off
    if "skin_kind" not in {r[1] for r in store.conn.execute("PRAGMA table_info(findings)")}:      # (a figure's own schema step may add it back)
        store.conn.execute(f"ALTER TABLE findings ADD COLUMN skin_kind {EXTRA_FINDING_COLS['skin_kind']}")
        store.conn.commit()
    # the owner turns it on: the run sets aside exactly what the policy set aside as built (the product denials and the
    # application billed beside a product), nothing else
    owner_turns_it_on(store.conn, at="2026-11-29T20:00:00+00:00")
    got = restate(store, run_id="r2")
    held = {(r["patient_control_number"], r["procedure_code"]) for r in got.values() if r["state_rule"] == SKIN}
    assert held == {(F.claim_id(1), "Q4186"), (F.claim_id(1), "15275"), (F.claim_id(4), "A2001")}, held
    on = figures(store)
    assert on["skin"] == 3 and on["work"]["total"]["cents"] == off["work"]["total"]["cents"] - (300000 + 25000 + 200000)


# ----------------------------------------------------------------------------------------- both hosts: the API
def build_label_world(path: str, switch_on: bool = False) -> None:
    s = _schema(Store(path))
    try:
        if switch_on:
            owner_turns_it_on(s.conn)
        skin_world(s)
        Detector(s, run_id="w1", today=TODAY).run()
        _priced(s)
        # a whole-claim denial whose services include a product, and a routine-rate review of a product (no line of its own)
        item(s, finding_id="WHOLE", signal="CLAIM_DENIED_UNPAID", line_key=None, procedure_code=None, billed_code=None, carc="50",
             patient_control_number=F.claim_id(1), evidence={"codes": ["99213", "Q4186"]}, shortfall_cents=306000)
        item(s, finding_id="RATE", signal="SECOND_RATE", category="underpayment", actionable="review", line_key=None, claim_key=None,
             patient_control_number=None, service_date=None, procedure_code="A2001", billed_code="A2001", shortfall_cents=36000,
             evidence={"claims": [[F.claim_id(4), "2026-03-02", 21000, "2026-09-24"]], "deadlines": [["2026-09-24", 1, 36000]]})
        restate(s, run_id="w1s")
        ago = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=1)).isoformat(timespec="seconds")
        s.conn.execute("UPDATE findings SET status_changed_at=NULL, last_seen=?", (ago,))
        s.conn.execute("UPDATE detection_runs SET started_at=?", (ago,))
        s.conn.commit()
    finally:
        s.close()
    el.Ledger.open(os.path.join(os.path.dirname(path), "ema_ledger.sqlite")).close()


@pytest.fixture(scope="module")
def label_world(tmp_path_factory):
    old = os.environ.get("REMITWATCH_MODE")
    os.environ["REMITWATCH_MODE"] = "server"
    saved = er.CLAIM_HOST_SUFFIX
    er.CLAIM_HOST_SUFFIX = F.HOST_SUFFIX
    try:
        d = tmp_path_factory.mktemp("labelworld")
        path = str(d / "store.sqlite")
        build_label_world(path)
        old_d = tmp_path_factory.mktemp("labelworld_old")       # the same store as an earlier release saved it: no label column
        shutil.copy(path, str(old_d / "store.sqlite"))
        shutil.copy(os.path.join(str(d), "ema_ledger.sqlite"), str(old_d / "ema_ledger.sqlite"))
        c = sqlite3.connect(str(old_d / "store.sqlite"))
        try:
            c.execute("ALTER TABLE findings DROP COLUMN skin_kind")
            c.commit()
        finally:
            c.close()
        yield {"new": path, "old": str(old_d / "store.sqlite")}
    finally:
        er.CLAIM_HOST_SUFFIX = saved
        if old is None:
            os.environ.pop("REMITWATCH_MODE", None)
        else:
            os.environ["REMITWATCH_MODE"] = old


@pytest.fixture(params=[("server", "new"), ("serverless", "new"), ("server", "old"), ("serverless", "old")],
                ids=["server", "serverless", "server-before-column", "serverless-before-column"])
def site(request, label_world, tmp_path, monkeypatch):
    from tests.test_ema_pages import _site
    s = _site(label_world[request.param[1]], tmp_path, monkeypatch, request.param[0])
    s.saved = request.param[1]
    return s


def _items(site, **params):
    p = {"status": "all", "limit": 2000, "live": 1, "category": MONEY_CATS}
    p.update(params)
    r = site.c.get("/api/findings", params=p)
    assert r.status_code == 200, r.text
    return r.json()


WANT = {"Q4186": "product", "A2001": "product", "15275": "application", "Q4001": None, "C9250": None}


def test_every_list_the_panel_and_find_a_claim_carry_the_label_on_both_hosts(site):
    """The lists, /api/findings/{id} and /api/claims/view say each item's kind (null for none), on a server's store and on
    Vercel's dashboard copy, and on a store saved before the column (the label derived by the same rule, so it shows on
    the first page after the deploy)."""
    if site.saved == "old":
        c = sqlite3.connect(site.db)
        try:
            # control: no label on file (a server adds the missing column, empty, when it starts: api.ensure_server_schema)
            cols = {r[1] for r in c.execute("PRAGMA table_info(findings)")}
            assert "skin_kind" not in cols or not c.execute("SELECT COUNT(*) FROM findings WHERE skin_kind IS NOT NULL").fetchone()[0]
        finally:
            c.close()
    rows = _items(site)["items"]
    by_code = {}
    for r in rows:
        if r["finding_id"] not in ("WHOLE", "RATE"):
            by_code.setdefault((r["procedure_code"], r["patient_control_number"]), r["skin_kind"])
    assert {code: kind for (code, _pcn), kind in by_code.items() if code in WANT} == WANT, by_code
    assert by_code[("15275", F.claim_id(2))] == "application"          # an application with no product on its bill: labeled
    assert {r["finding_id"]: r["skin_kind"] for r in rows if r["finding_id"] in ("WHOLE", "RATE")} == {"WHOLE": "product", "RATE": "product"}
    assert all(r["work_state"] in ("work_now", "waiting") and r["state_rule"] != SKIN for r in rows if r["skin_kind"]), rows
    todo = _items(site, state="todo")["items"]                      # Work now: the skin substitute items are there, labeled
    assert {r["skin_kind"] for r in todo} >= {"product", "application"}
    q = next(r for r in rows if r["procedure_code"] == "Q4186")
    one = site.c.get(f"/api/findings/{q['finding_id']}")
    assert one.status_code == 200, one.text
    assert one.json()["finding"]["skin_kind"] == "product"
    whole = site.c.get("/api/findings/WHOLE")
    assert whole.status_code == 200 and whole.json()["finding"]["skin_kind"] == "product"
    view = site.c.get("/api/claims/view", headers={"X-Claim": F.claim_id(1)})
    assert view.status_code == 200, view.text
    got = {f["finding_id"]: f.get("skin_kind") for f in view.json()["findings"]}
    assert got[q["finding_id"]] == "product" and got.get("WHOLE") == "product", got
    assert {f.get("skin_kind") for f in view.json()["findings"] if f.get("procedure_code") == "99213"} <= {None}


def test_the_labels_words_come_with_it_on_both_hosts(site):
    """Review r-1, on a server's store and Vercel's dashboard copy, with the column and before it: the whole-claim denial of a
    visit beside the product (WHOLE) says it is mixed and names the product, never the visit; a line item names its own code
    and is not mixed; the panel, the lists and Find a claim say the same."""
    keys = ("skin_kind", "skin_code", "skin_mixed", "skin_owed")
    whole = site.c.get("/api/findings/WHOLE").json()["finding"]
    assert tuple(whole.get(k) for k in keys) == ("product", "Q4186", True, False), {k: whole.get(k) for k in keys}
    rows = _items(site)["items"]
    q = next(r for r in rows if r["procedure_code"] == "Q4186" and r.get("line_key"))
    assert tuple(q.get(k) for k in keys) == ("product", "Q4186", False, False), {k: q.get(k) for k in keys}
    assert tuple(next(r for r in rows if r["finding_id"] == "WHOLE").get(k) for k in keys) == ("product", "Q4186", True, False)
    assert tuple(next(r for r in rows if r["procedure_code"] == "C9250").get(k) for k in keys) == (None, None, False, False)
    view = {f["finding_id"]: tuple(f.get(k) for k in keys) for f in site.c.get("/api/claims/view", headers={"X-Claim": F.claim_id(1)}).json()["findings"]}
    assert view["WHOLE"] == ("product", "Q4186", True, False) and view[q["finding_id"]] == ("product", "Q4186", False, False), view


def test_results_item_lists_and_the_policy_pages_items_carry_the_label_on_both_hosts(site):
    """Review r-5: the lists Results opens from its figures (Next in a panel goes down them) carry the label, as every list
    does; the Write-off policy page's items route answers with it too (api._label_skin)."""
    r = site.c.get("/api/results/list", params={"key": "state:work_now", "per": 500})
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    q = [i for i in items if i.get("procedure_code") == "Q4186"]
    assert q, [i.get("procedure_code") for i in items]
    assert all((i.get("skin_kind"), i.get("skin_code")) == ("product", "Q4186") for i in q), q
    assert all(i.get("skin_kind") is None for i in items if i.get("procedure_code") in ("99213", "C9250", "Q4001"))
    pol = site.c.get("/api/ema/policy/items", params={"pattern": "no-such-pattern"})
    assert pol.status_code == 200 and pol.json()["rows"] == [], pol.text


def test_a_store_with_no_label_column_at_all_is_labeled_by_the_same_rule(label_world, tmp_path, monkeypatch):
    """A copy whose findings table has no skin_kind column at all (a dashboard copy saved by an earlier release): the lists
    read NULL for it (api._finding_cols) and label each row from its own codes, a whole-claim item and a rate pattern by
    their evidence (api._with_skin, states.skin_kind)."""
    import remitwatch.api as api
    db = str(tmp_path / "old.sqlite")
    shutil.copy(label_world["old"], db)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    monkeypatch.setattr(api, "DB_PATH", db)
    cols = api._finding_cols()
    assert "NULL AS skin_kind" in cols
    got = {r["finding_id"]: r for r in api._with_skin(api.rows(f"SELECT {cols} FROM findings WHERE COALESCE(stale,0)=0"))}
    assert (got["WHOLE"]["skin_kind"], got["RATE"]["skin_kind"]) == ("product", "product")
    by_code = {r["procedure_code"]: r["skin_kind"] for fid, r in got.items() if fid not in ("WHOLE", "RATE") and r["procedure_code"] in WANT}
    assert by_code == WANT, by_code


def test_the_csv_has_a_skin_substitute_column_on_both_hosts(site):
    r = site.c.get("/api/findings.csv", params={"status": "all", "category": MONEY_CATS})
    assert r.status_code == 200, r.text
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert rows and "Skin substitute" in rows[0] and "skin_kind" not in rows[0]
    got = {}
    for x in rows:
        if x["finding_id"] not in ("WHOLE", "RATE"):
            got.setdefault(x["procedure_code"], x["Skin substitute"])
    assert {k: v for k, v in got.items() if k in WANT} == {k: v or "" for k, v in WANT.items()}, got
    assert {x["finding_id"]: x["Skin substitute"] for x in rows if x["finding_id"] in ("WHOLE", "RATE")} == {"WHOLE": "product", "RATE": "product"}
    w = site.c.get("/api/findings.csv", params={"status": "all", "category": MONEY_CATS, "view": "worklist"})
    assert w.status_code == 200, w.text
    wrows = list(csv.DictReader(io.StringIO(w.text)))
    assert wrows and list(wrows[0]).index("Skin substitute") == list(wrows[0]).index("Code") + 1
    assert {x["Code"]: x["Skin substitute"] for x in wrows if x["Code"] in WANT} == {k: v or "" for k, v in WANT.items()}


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_the_label_moves_no_count_on_either_host(label_world, tmp_path, monkeypatch, host):
    """Work's counts are their lists, Today's plan and Results say the same, and all of it is the same on the store with the
    label column and on the same store saved before it (no column): the label moves no count."""
    from remitwatch import insights as ins
    from tests.test_ema_pages import _site
    monkeypatch.setattr(ins, "utc_today", lambda *a, **k: TODAY)
    seen = []
    for saved in ("new", "old"):
        d = tmp_path / saved
        d.mkdir()
        site = _site(label_world[saved], d, monkeypatch, host)
        desk = site.c.get("/api/desk", params={"category": MONEY_CATS, "tileset": "state"}).json()
        # the list as the page asks for it: the count line is the billers' part (work), the owner's work counted apart
        todo = _items(site, state="todo", owner_last=1)
        assert (desk["tiles"]["todo"]["n"], desk["tiles"]["todo"]["cents"]) == (todo["work"]["n"], todo["work"]["cents"])
        assert todo["work"]["n"] + todo["owner_work"]["n"] == todo["total"]
        assert desk["tiles"].get("skin_policy", {"n": 0})["n"] == 0
        b = site.c.get("/api/brief").json()
        assert b["skin_policy"]["n"] == 0 and b["skin_policy"]["on"] is False
        sb = site.c.get("/api/results/scoreboard").json()
        seen.append(json.loads(json.dumps([desk["tiles"], todo["total"], todo["shortfall_cents"], b["work"]["total"],
                                           {k: sb.get(k) for k in ("counts", "at_risk_cents", "skin_policy")}], sort_keys=True, default=str)))
    assert seen[0] == seen[1]


def test_the_policy_is_off_by_default_on_both_hosts(site):
    """No switch on file: the Write-off policy page says off (never switched), nothing is held, nothing to list."""
    pol = site.c.get("/api/ema/policy").json()["skin"]
    assert (pol["on"], pol["default"], pol["history"], pol["pending"]) == (False, True, [], False)
    assert (pol["items"]["n"], pol["items"]["cents"]) == (0, 0)
    held = _items(site, state="skin_policy")
    assert held["total"] == 0
    sb = site.c.get("/api/results/scoreboard")
    assert sb.status_code == 200 and sb.json()["skin_policy"]["n"] == 0


def test_the_weekly_report_has_no_skin_section_while_the_policy_is_off(store, monkeypatch):
    """Results and the weekly report show no skin policy figure while nothing is held (the choice: no figure, not a zero
    line); once the owner turns the policy on and it holds items, the section is there."""
    monkeypatch.setattr(runtime, "practice_today", lambda days=0: (dt.date.fromisoformat(TODAY) + dt.timedelta(days=days)).isoformat())
    skin_world(store)
    Detector(store, run_id="r1", today=TODAY).run()
    text = report.build_report(store)
    assert "Skin substitutes" not in text and report.skin_section(store, TODAY) == []
    assert not [x for x in results.email_lines(store.conn, TODAY) if "Skin substitutes" in x]
    owner_turns_it_on(store.conn, at="2026-11-29T20:00:00+00:00")
    Detector(store, run_id="r2", today=TODAY).run()
    assert "## Skin substitutes, not pursued (the owner's policy)" in report.build_report(store)


# ------------------------------------------------------------------------------------------------------ the pages
def test_the_pages_show_the_label_and_nothing_else_moves():
    """tests/skin_label_check.js: the Work row (the tag first on its What line, review r-3), the phone card's copy beside the
    amount (review r-4) with the amount cell last (review r-2), the panel head, Find a claim's items, Results' lists, the
    Write-off policy page's items, the Data tab's lists and an archived item's panel (review r-5), the words on hover and
    as the accessible name following the work (review r-1); a row without it is unchanged, and taking the tag away gives
    the same row character for character."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    r = subprocess.run([node, os.path.join(ROOT, "tests", "skin_label_check.js"), STATIC], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr


def _css() -> str:
    return open(os.path.join(STATIC, "rw.css"), encoding="utf-8").read()


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_label_reads_at_4_5_to_1_on_every_row_and_panel(theme):
    """The tag's words are the second text color on whatever is under it (a row, a hovered or open row, the panel, the
    page): measured from rw.css's own tokens in both themes."""
    from tests.test_style import _ratio, _tokens
    css = _css()
    rule = re.search(r"\.skin-tag \{([^}]*)\}", css).group(1)
    assert "color: var(--text-2)" in rule and not re.search(r"danger|warning|success|wait|accent", rule), rule
    t = _tokens(css)[theme]
    low = [(bg, round(_ratio(t["text-2"], t[bg]), 2)) for bg in ("surface", "surface-2", "surface-3", "bg") if _ratio(t["text-2"], t[bg]) < 4.5]
    assert not low, low


def test_the_label_adds_no_height_and_keeps_the_phone_card_at_two_lines():
    """Review r-4 (the owner's tag on a third line cost two cards on a phone's first screen): the phone card shows a short
    copy beside the amount, hidden at every other width, the card keeps its two lines, and the copy gives way before the
    amount does. tests/skin_label_layout.js measures it in a browser."""
    css = _css()
    rule = re.search(r"\.skin-tag \{([^}]*)\}", css).group(1)
    assert "display: inline" in rule and "border:" not in rule and "white-space: nowrap" in rule       # an outline, never a box
    assert re.search(r"\.skin-tag\.skin-ph \{ display: none; \}", css)
    assert "sel skin skin skin" not in css and "has-skin" not in css and "td.skin-ph" not in css
    phone = re.search(r"@media \(max-width: 640px\) \{\s*table\.wl\.wk td\.num \.l1 \{([^}]*)\}\s*table\.wl\.wk td\.num \.l1 > \* \{([^}]*)\}"
                      r"\s*table\.wl\.wk td\.num \.l1 > \.skin-tag\.skin-ph \{([^}]*)\}", css)
    assert phone and "display: flex" in phone.group(1) and "flex: none" in phone.group(2), phone
    assert "display: block" in phone.group(3) and "flex: 0 1 auto" in phone.group(3) and "min-width: 0" in phone.group(3)


def _browser_ready() -> bool:
    node = shutil.which("node")
    return bool(node) and subprocess.run([node, "-e", "require('playwright')"], capture_output=True).returncode == 0


@pytest.mark.skipif(not _browser_ready(), reason="needs node and Playwright for node")
def test_the_label_in_a_browser_moves_no_amount_and_is_never_cut():
    """Reviews r-2, r-3 and r-4 in a browser (invented rows drawn by desk.js rowHtml under rw.css, tests/skin_label_layout.js):
    the amount's right edge is the same on skin and plain rows, wide and beside the docked panel; the tag is whole beside
    the docked panel; on a phone a skin card is as tall as a plain one, its copy whole, and a large amount is never cut."""
    r = subprocess.run([shutil.which("node"), os.path.join(ROOT, "tests", "skin_label_layout.js"), STATIC], capture_output=True, text=True,
                       timeout=180, cwd=ROOT)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-2000:]
