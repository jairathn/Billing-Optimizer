"""
An item open only under a later corrected-claim window takes a corrected claim, so its kind of work is "Fix and resubmit"
(the judge read of 11 Dec 2026). Past its window to appeal, a visit inside a surgery's global period (billed with modifier
24) at a plan whose corrected-claim limit runs later is worked by a corrected claim (states' open_late, late window 'corrected': its step
says not to appeal), while its row, the counts and Today's plan still called it "Appeal with the visit note" from its
signal. Now insights.work_type, insights.kind_sql, Today's work and batches, the Worklist's counts and export, Ask, and the
rows (today.js kindFor) read the later window's kind (findings.late_kind) beside the state rule. A denial only EMA saw gets
its EOB first, and an authorization denial finds its authorization first: they keep their own kinds.

Invented data only, on the server's store and the serverless site's dashboard copy.
"""
from __future__ import annotations

import itertools
import json
import os
import shutil
import sqlite3
import subprocess

import pytest

from remitwatch import insights, states
from tests.test_selfcheck import add_item
from tests.test_work_again import HERE, RULES, SIGNALS

LATE = [None, "", "corrected", "appeal", "reopening", "first_filing"]
MORE = [("EM_BUNDLED_MOD24", "appeal", "97"), ("PROCEDURE_BUNDLED", "appeal", "236"), ("DENIED_MISSING_PRIMARY", "review", "B15"),
        ("EMA_DENIED", "appeal", "97"), ("DENIED_AUTH", "appeal", "197"), ("CLAIM_DENIED_UNPAID", "appeal", "97")]


def test_a_late_corrected_claim_is_fix_and_nothing_else_moves():
    assert insights.work_type("EM_BUNDLED_MOD24", "appeal", "97", "open_late", "corrected") == "fix"
    assert insights.work_type("EM_BUNDLED_MOD24", "appeal", "97", "open", None) == "note"
    assert insights.work_type("EM_BUNDLED_MOD24", "appeal", "97", "open_late", "appeal") == "note"
    assert insights.work_type("PROCEDURE_BUNDLED", "appeal", "236", "open_late", "corrected") == "fix"
    assert insights.work_type("DENIED_MISSING_PRIMARY", "review", "B15", "open_late", "corrected") == "fix"
    # Medicare takes no corrected claims: a reopening changes the claim it has (rules 2.32), never an appeal with the note
    assert insights.work_type("EM_BUNDLED_MOD57_MAJOR", "appeal", "97", "open_late", "reopening") == "fix"
    assert insights.work_type("PROCEDURE_BUNDLED", "appeal", "236", "person_started", "reopening") == "fix"
    assert insights.work_type("EMA_DENIED", "appeal", "97", "open_late", "reopening") == "rule"
    # its EOB first (route eob_first), its authorization first (route decide), a follow-up's own kind
    assert insights.work_type("EMA_DENIED", "appeal", "97", "open_late", "corrected") == "rule"
    assert insights.work_type("DENIED_AUTH", "appeal", "197", "open_late", "corrected") == "auth"
    assert insights.work_type("EM_BUNDLED_MOD24", "appeal", "97", "follow_up_due", "corrected") == "follow"


@pytest.mark.parametrize("signal, carc, rarc, late, says", [
    ("EM_BUNDLED_MOD57_MAJOR", "97", None, "reopening", "Do not appeal: the window to appeal has passed. Medicare takes no corrected claims: ask it for a reopening"),
    ("EM_BUNDLED_MOD57_MAJOR", "97", None, "corrected", "Do not appeal: the payer's window to appeal has passed. Send a corrected claim"),
    ("PROCEDURE_BUNDLED", "236", None, "reopening", "Ask Medicare for a reopening to add modifier 59 or XS to 11403"),
    # (an answer that names what the claim lacks has its own words, which speak of the reopening already: they stay, never the general ones)
    ("DENIED_OTHER", "16", "N822", "reopening", "Add or correct the modifier on 11403, then ask Medicare for a reopening to change it")])
def test_the_words_of_a_row_its_page_has_not_worded(signal, carc, rarc, late, says):
    """Where no run kept the page's first line (the serverless site, a row a person has touched since), the row's own words: no appeal there."""
    import datetime as dt

    from remitwatch import appeals
    ago = lambda n: (dt.date.today() - dt.timedelta(days=n)).isoformat()  # noqa: E731
    f = {"finding_id": "L1", "signal": signal, "category": "bundling", "actionable": "appeal", "carc": carc, "rarc": rarc, "work_state": "work_now", "state_rule": "open_late",
         "late_kind": late, "payer_kind": "medicare" if late == "reopening" else "commercial", "payer_group": "Medicare (other)" if late == "reopening" else "Cigna",
         "procedure_code": "99213" if signal.startswith("EM") else "11403", "service_date": ago(220), "payment_date": ago(200), "evidence": "{}"}
    said = appeals.next_step(f)
    assert says in said and not any(x in said for x in ("letter", "redetermination", "Appeal only")), said


def test_each_kind_lists_exactly_the_items_it_counts_with_the_later_window():
    """For every kind of work, the rows insights.kind_sql selects are the rows insights.work_type names that kind, whatever
    the state rule and the later window's kind, so a count and the list it opens agree; every row is of exactly one kind."""
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE findings (id INTEGER PRIMARY KEY, signal TEXT, actionable TEXT, carc TEXT, state_rule TEXT, late_kind TEXT)")
    rows = []
    for i, ((sig, act, carc), rule, late) in enumerate(itertools.product(SIGNALS + MORE, RULES + ["open_late"], LATE)):
        c.execute("INSERT INTO findings VALUES (?,?,?,?,?,?)", (i, sig, act, carc, rule, late))
        rows.append((i, insights.work_type(sig, act, carc, rule, late)))
    cols = {r[1] for r in c.execute("PRAGMA table_info(findings)")}
    seen: dict[int, list[str]] = {}
    for t in insights.WORK_TYPES:
        cond, params = insights.kind_sql(t["key"], cols)
        got = {r[0] for r in c.execute(f"SELECT id FROM findings WHERE {cond}", params)}
        assert got == {i for i, k in rows if k == t["key"]}, t["key"]
        for i in got:
            seen.setdefault(i, []).append(t["key"])
    assert all(len(v) == 1 for v in seen.values()) and len(seen) == len(rows)
    assert any(k == "fix" for _i, k in rows) and any(k == "note" for _i, k in rows)


def _late_world(conn) -> None:
    """Two visits inside a surgery's global period denied at one plan: one still inside its window to appeal, one past it
    and open only under the plan's corrected-claim limit."""
    add_item(conn, "F-mod24-open", signal="EM_BUNDLED_MOD24", category="bundling", actionable="appeal", carc="97", state_rule="open",
             shortfall_cents=3300, patient_control_number="ZZ00T0021C001", procedure_code="99214")
    add_item(conn, "F-mod24-late", signal="EM_BUNDLED_MOD24", category="bundling", actionable="appeal", carc="97",
             state_rule="open_late", late_kind="corrected", late_until="2027-04-01", closes_on="2027-04-01", shortfall_cents=5500,
             patient_control_number="ZZ00T0022C001", procedure_code="99214", appeal_deadline="2026-08-08", legal_deadline="2027-04-01")


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_the_lists_counts_and_export_put_a_late_corrected_claim_under_fix(host, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from remitwatch import api, cloud
    from tests.test_selfcheck import Kind
    from tests.test_work_again import _pin_day
    if host == "server":
        k = Kind("file", tmp_path)
        _late_world(k.conn)
        path = str(tmp_path / "s.sqlite")
        k.store.close()
        monkeypatch.setattr(api, "DB_PATH", path)
    else:
        from remitwatch.state import LocalState
        k = Kind("compact", tmp_path)
        _late_world(k.conn)
        root = tmp_path / "state"
        cloud.save_serving(LocalState(str(root)), k.conn)
        k.store.close()
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setenv("REMITWATCH_STATE_DIR", str(root))
        monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    _pin_day(monkeypatch)
    monkeypatch.setattr(api, "SHOW_PHI", False)
    client = TestClient(api.app)
    ids = lambda kind: sorted(r["finding_id"] for r in client.get(f"/api/findings?kind={kind}&limit=50").json()["items"])  # noqa: E731
    assert ids("fix") == ["F-mod24-late"] and ids("note") == ["F-mod24-open"]
    counts = {x["key"]: (x["n"], x["cents"]) for x in client.get("/api/worklist/counts").json()["kinds"] if x["n"]}
    assert counts == {"fix": (1, 5500), "note": (1, 3300)}, counts
    import csv
    import io
    table = list(csv.DictReader(io.StringIO(client.get("/api/findings.csv?view=worklist").text)))
    labels = {t["key"]: t["label"] for t in insights.WORK_TYPES}
    assert sorted((r["Kind of work"], r["Amount ($)"]) for r in table) == sorted([(labels["fix"], "55.00"), (labels["note"], "33.00")])


def test_the_row_says_fix_and_resubmit_and_correct_by():
    """today.js kindFor and desk.js's row (tests/worked_row_check.js): the late visit's kind is Fix and resubmit and its date
    cell says Correct by its corrected-claim limit; the one inside its window to appeal keeps its own kind."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    brief = {"today": "2026-12-31", "work_types": insights.WORK_TYPES, "claim_kinds": {}, "work_again": states.WORK_AGAIN,
             "labels": {k: {"label": v[0], "next": v[1], "work": insights.SIGNAL_WORK.get(k), "short": insights.SHORT_LABELS.get(k, v[0])}
                        for k, v in insights.SIGNAL_LABELS.items()}}
    path = os.path.join(os.environ.get("TMPDIR", "/tmp"), f"late_kind_brief_{os.getpid()}.json")
    with open(path, "w") as fh:
        json.dump(brief, fh)
    try:
        r = subprocess.run([node, os.path.join(HERE, "late_kind_row_check.js"), os.path.join(os.path.dirname(HERE), "remitwatch", "static"), path],
                           capture_output=True, text=True, timeout=60)
    finally:
        os.remove(path)
    assert r.returncode == 0, r.stdout + r.stderr
