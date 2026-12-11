"""
An item back in Work now after its work was done takes the kind of work its state names, never its first problem's.

The owner, 11 Dec 2026: the practice manager kept meeting items on the lists that were "already worked". A second payer
billed weeks ago with no answer since was listed as "Bill the second payer, bill by ...", a denial with a billing note in EMA
that RemitWatch cannot read as "Get the authorization": the kind of work came from the item's signal alone, while its state
said a follow-up (route_of's 'call' route: "Follow up on work done", a kind of its own, so "Chase the payer" stays the
claims no payer ever answered) or a check first ('decide') was due. Now every list, count, export and row reads
the kind from the state rule where it names one (states.WORK_AGAIN): insights.work_type, insights.kind_sql, Today's work,
the Worklist's kind counts, the brief's work_again, and the rows (today.js kindFor, desk.js dueOf: tests/worked_row_check.js).

Invented data only, on the server's store and the serverless site's dashboard copy.
"""
from __future__ import annotations

import datetime as dt
import itertools
import json
import os
import shutil
import sqlite3
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import insights, states  # noqa: E402
from tests.test_selfcheck import Kind, add_item  # noqa: E402

TODAY = "2026-11-24"
HERE = os.path.dirname(os.path.abspath(__file__))


# ---------------------------------------------------------------------------------------------------------- the table
def test_the_table_names_what_route_of_names_for_each_rule():
    """WORK_AGAIN is route_of's own word for these rules: a 'call' rule is a follow-up on work done, a 'decide' rule a check
    first. A person's decision not to appeal (also given with Accepted) keeps its signal's kind."""
    item = {"item": {"signal": "DENIED_AUTH", "category": "denial"}}
    for rule in states.CALL_RULES:
        assert states.route_of(item, {"work_state": "work_now", "rule": rule}) == "call", rule
        assert states.WORK_AGAIN[rule] == "follow", rule
    for rule in states.DECIDE_RULES:
        assert states.route_of(item, {"work_state": "work_now", "rule": rule}) == "decide", rule
        assert states.WORK_AGAIN.get(rule) == (None if rule == "decided_no_appeal" else "check"), rule
    from remitwatch import hindsight
    assert states.WORK_AGAIN[hindsight.RULE_BACK] == "follow" and states.WORK_AGAIN[hindsight.RULE_ANSWERED] == "check"
    # never "chase": that kind is the claims no payer ever answered, and Today's step for them opens exactly that kind
    assert "chase" not in set(states.WORK_AGAIN.values())
    kinds = {t["key"] for t in insights.WORK_TYPES}
    assert set(states.WORK_AGAIN.values()) <= kinds


@pytest.mark.parametrize("rule", sorted(states.WORK_AGAIN) + [None, "", "open", "open_late", "decided_no_appeal", "no_such_rule"])
def test_the_kind_of_work_follows_the_state_rule(rule):
    want = states.WORK_AGAIN.get(rule or "") or "bill"
    assert insights.work_type("SECONDARY_NOT_BILLED", None, None, rule) == want
    assert insights.work_type("DENIED_AUTH", "appeal", "197", rule) == (states.WORK_AGAIN.get(rule or "") or "auth")


# --------------------------------------------------------------------------------------- a count opens what it counted
SIGNALS = [("SECONDARY_NOT_BILLED", None, None), ("DENIED_AUTH", "appeal", "197"), ("NO_ANSWER", "review", None),
           ("CLAIM_DENIED_UNPAID", "correct_and_resubmit", "16"), ("CLAIM_DENIED_UNPAID", "appeal", "197"),
           ("CLAIM_DENIED_UNPAID", "appeal", "999"), ("NOT_A_KNOWN_SIGNAL", "appeal", None), ("NOT_A_KNOWN_SIGNAL", None, None),
           ("EM_BUNDLED_MOD25", "appeal", "97"), ("REMIT_NOT_POSTED", None, None), (None, None, None)]
RULES = [None, "", "open", "decided_no_appeal", "touched_since"] + sorted(states.WORK_AGAIN)


@pytest.mark.parametrize("with_rule", [True, False])
def test_each_kind_lists_exactly_the_items_it_counts(with_rule):
    """For every kind of work, the rows insights.kind_sql selects are the rows insights.work_type names that kind, so a count
    and the list it opens agree; every row is of exactly one kind. A store that does not keep state_rule yet goes by the
    signal on both sides."""
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE findings (id INTEGER PRIMARY KEY, signal TEXT, actionable TEXT, carc TEXT"
              + (", state_rule TEXT)" if with_rule else ")"))
    rows = []
    for i, ((sig, act, carc), rule) in enumerate(itertools.product(SIGNALS, RULES)):
        if with_rule:
            c.execute("INSERT INTO findings VALUES (?,?,?,?,?)", (i, sig, act, carc, rule))
        else:
            c.execute("INSERT INTO findings VALUES (?,?,?,?)", (i, sig, act, carc))
        rows.append((i, insights.work_type(sig, act, carc, rule if with_rule else None)))
    cols = {r[1] for r in c.execute("PRAGMA table_info(findings)")}
    seen: dict[int, list[str]] = {}
    for t in insights.WORK_TYPES:
        cond, params = insights.kind_sql(t["key"], cols)
        got = {r[0] for r in c.execute(f"SELECT id FROM findings WHERE {cond}", params)}
        assert got == {i for i, k in rows if k == t["key"]}, t["key"]
        for i in got:
            seen.setdefault(i, []).append(t["key"])
    assert all(len(v) == 1 for v in seen.values()) and len(seen) == len(rows)
    # with no columns given, the filter goes by the signal as before (a caller that cannot see the store's columns)
    for t in insights.WORK_TYPES:
        cond, params = insights.kind_sql(t["key"])
        got = {r[0] for r in c.execute(f"SELECT id FROM findings WHERE {cond}", params)}
        assert got == {i for i, ((sig, act, carc), _r) in enumerate(itertools.product(SIGNALS, RULES))
                       if insights.work_type(sig, act, carc) == t["key"]}


# ------------------------------------------------------------------------------------------------ both hosts, end to end
def _world(conn) -> None:
    """Four items in Work now: two second payers never billed (one billed since, a follow-up due), two authorization
    denials (one with a billing note in EMA RemitWatch cannot read)."""
    add_item(conn, "F-bill-open", signal="SECONDARY_NOT_BILLED", category="denial", actionable="bill", carc=None, state_rule="open",
             shortfall_cents=1100, patient_control_number="ZZ00T0011C001")
    add_item(conn, "F-bill-again", signal="SECONDARY_NOT_BILLED", category="denial", actionable="bill", carc=None,
             state_rule="follow_up_due", shortfall_cents=2200, patient_control_number="ZZ00T0012C001",
             state_basis="Nothing came from Otherplan Health by Oct 30, 2026 for its claim of Sep 15, 2026: call Otherplan Health")
    add_item(conn, "F-auth-note", signal="DENIED_AUTH", state_rule="note_unread", shortfall_cents=4400,
             patient_control_number="ZZ00T0013C001",
             state_basis="EMA has a billing note on this line, written after the payer's answer: read it before working")
    add_item(conn, "F-auth-open", signal="DENIED_AUTH", state_rule="open", shortfall_cents=8800, patient_control_number="ZZ00T0014C001")


def _pin_day(monkeypatch) -> None:
    from remitwatch import runtime
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime.fromisoformat(TODAY + "T17:00:00+00:00"))


@pytest.fixture(params=["server", "serverless"])
def client(request, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from remitwatch import api, cloud
    if request.param == "server":
        k = Kind("file", tmp_path)
        _world(k.conn)
        path = str(tmp_path / "s.sqlite")
        k.store.close()
        monkeypatch.setattr(api, "DB_PATH", path)
    else:
        from remitwatch.state import LocalState
        k = Kind("compact", tmp_path)
        _world(k.conn)
        root = tmp_path / "state"
        cloud.save_serving(LocalState(str(root)), k.conn)
        k.store.close()
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setenv("REMITWATCH_STATE_DIR", str(root))
        monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    _pin_day(monkeypatch)
    monkeypatch.setattr(api, "SHOW_PHI", False)
    return TestClient(api.app)


def test_the_lists_counts_and_todays_work_put_a_worked_item_under_what_is_due_now(client):
    ids = lambda kind: sorted(r["finding_id"] for r in client.get(f"/api/findings?kind={kind}&limit=50").json()["items"])  # noqa: E731
    assert ids("bill") == ["F-bill-open"]
    assert ids("follow") == ["F-bill-again"] and ids("chase") == []
    assert ids("check") == ["F-auth-note"]
    assert ids("auth") == ["F-auth-open"]
    counts = client.get("/api/worklist/counts").json()
    kinds = {k["key"]: (k["n"], k["cents"]) for k in counts["kinds"] if k["n"]}
    assert kinds == {"bill": (1, 1100), "follow": (1, 2200), "check": (1, 4400), "auth": (1, 8800)}
    b = client.get("/api/brief").json()
    assert b["work_again"] == states.WORK_AGAIN
    work = {t["key"]: (t["n"], t["cents"]) for t in b["work"]["types"]}
    assert work == {"bill": (1, 1100), "follow": (1, 2200), "check": (1, 4400), "auth": (1, 8800)}
    assert b["no_answer"]["chase"]["n"] == 0             # Today's "Chase claims the payer never answered": none here
    # the Worklist's export says the same in its kind of work column
    import csv
    import io
    got = client.get("/api/findings.csv?view=worklist")
    assert got.status_code == 200
    table = list(csv.DictReader(io.StringIO(got.text)))
    by_kind = sorted((r["Kind of work"], r["Amount ($)"]) for r in table)
    labels = {t["key"]: t["label"] for t in insights.WORK_TYPES}
    assert by_kind == sorted([(labels["bill"], "11.00"), (labels["follow"], "22.00"), (labels["check"], "44.00"), (labels["auth"], "88.00")])


def test_the_rows_say_what_is_due_now_and_what_was_done_on_hover():
    """desk.js and today.js with invented rows (tests/worked_row_check.js), the brief's pieces taken from the server's own
    tables: a second payer billed since says Follow up on work done and Follow up now, the state's words on hover; a note EMA
    holds says Check first; the same kinds with nothing done keep their first problem's kind and date; a denial only EMA
    shows goes by its reason, as on the server (a missing referral: Get the authorization)."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    brief = {"today": TODAY, "work_types": insights.WORK_TYPES, "work_again": states.WORK_AGAIN,
             "claim_kinds": {k: sorted(v) for k, v in insights.CLAIM_KIND_CARCS.items()},
             "labels": {k: {"label": v[0], "next": v[1], "work": insights.SIGNAL_WORK.get(k), "short": insights.SHORT_LABELS.get(k, v[0])}
                        for k, v in insights.SIGNAL_LABELS.items()}}
    path = os.path.join(os.environ.get("TMPDIR", "/tmp"), f"worked_row_brief_{os.getpid()}.json")
    with open(path, "w") as fh:
        json.dump(brief, fh)
    try:
        r = subprocess.run([node, os.path.join(HERE, "worked_row_check.js"), os.path.join(os.path.dirname(HERE), "remitwatch", "static"), path],
                           capture_output=True, text=True, timeout=60)
    finally:
        os.remove(path)
    assert r.returncode == 0, r.stdout + r.stderr
