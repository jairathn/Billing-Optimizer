"""Scratch probe (invented data only): every kind's count equals its list, and the export, Ask and the batches name each
item's kind as its list does, on the server's file store, the serverless copy and a copy without state_rule.
Run from a checkout's root: python3 -m pytest -q -p no:cacheprovider -p tests.conftest --rootdir=. <this file>"""
from __future__ import annotations

import csv
import io
import sqlite3

import pytest

from remitwatch import insights, states
from tests.test_selfcheck import add_item
from tests.test_work_again import TODAY, _pin_day, _site  # noqa: F401

SIGS = [("SECONDARY_NOT_BILLED", "bill", None, "denial"), ("NO_ANSWER", "review", None, "denial"),
        ("FORWARDED_TO_CARRIER", "review", None, "denial"), ("DENIED_MEDICAL_NECESSITY", "appeal", "50", "denial"),
        ("UNDERPAID_VS_OWN_RATE", "appeal", "45", "underpayment"), ("CLAIM_DENIED_UNPAID", "appeal", "197", "denial"),
        ("DENIED_AUTH", "appeal", "197", "denial")]
RULES = ["open", "decided_no_appeal", "work_waiting"] + sorted(states.WORK_AGAIN)
DROP = {"on": False}


def _world(conn) -> None:
    i = 0
    for sig, act, carc, cat in SIGS:
        for rule in RULES:
            i += 1
            add_item(conn, f"F-{i:03d}", signal=sig, actionable=act, carc=carc, category=cat, state_rule=rule, status="open",
                     work_state="waiting" if rule == "work_waiting" else "work_now", follow_up_on="2026-12-20" if rule == "work_waiting" else None,
                     appeal_block=None, appeal_deadline="2027-03-01", shortfall_cents=1000 + i, claim_key=f"CK-{i:03d}",
                     patient_control_number=f"ZZ00T{i:04d}C001")
    if DROP["on"]:
        conn.execute("ALTER TABLE findings DROP COLUMN state_rule")
        conn.commit()


@pytest.fixture(params=["server", "serverless", "server-no-rule"])
def site(request, tmp_path, monkeypatch):
    DROP["on"] = request.param == "server-no-rule"
    try:
        c = _site("server" if request.param.startswith("server") and request.param != "serverless" else "serverless", tmp_path, monkeypatch, _world)
    finally:
        DROP["on"] = False
    c.no_rule = request.param == "server-no-rule"
    return c


def test_each_kind_count_is_its_list_and_every_reader_agrees(site):
    labels = {t["key"]: t["label"] for t in insights.WORK_TYPES}
    for q in ("state=todo&status=all", "status=open,in_progress", "status=all"):
        counts = {k["key"]: k["n"] for k in site.get(f"/api/worklist/counts?{q}").json()["kinds"]}
        allrows = {r["finding_id"]: r for r in site.get(f"/api/findings?{q}&limit=2000").json()["items"]}
        seen = {}
        for k in labels:
            got = [r["finding_id"] for r in site.get(f"/api/findings?{q}&kind={k}&limit=2000").json()["items"]]
            assert counts.get(k, 0) == len(got), (q, k, counts.get(k), len(got))
            for fid in got:
                seen.setdefault(fid, []).append(k)
        assert set(seen) == set(allrows) and all(len(v) == 1 for v in seen.values()), (q, len(seen), len(allrows))
        # the export (worklist view) names each item's kind as the list it is in
        text = site.get(f"/api/findings.csv?{q}&view=worklist").text
        rd = list(csv.DictReader(io.StringIO(text)))
        by_claim = {r["Claim ID"]: r["Kind of work"] for r in rd}
        for fid, r in allrows.items():
            assert by_claim.get(r["patient_control_number"]) == labels[seen[fid][0]], (q, fid, by_claim.get(r["patient_control_number"]), seen[fid])
            # Ask's kind of work
            from remitwatch import ask_items
            assert ask_items._work_kind(r)["key"] == seen[fid][0], (fid, r.get("state_rule"))
    # the brief's kinds (in window) and Today's chase step against their lists
    b = site.get("/api/brief").json()
    types = {t["key"]: t["n"] for t in b["work"]["types"] if t["n"]}
    for k, n in types.items():
        got = site.get(f"/api/findings?kind={k}&status=open,in_progress&deadline=valid&limit=2000").json()["items"]
        assert n == len(got), (k, n, len(got))
    chase = site.get("/api/findings?kind=chase&status=open,in_progress&deadline=valid&limit=2000").json()["items"]
    assert b["no_answer"]["chase"]["n"] == len(chase)
    # the batches' kinds, as the list a batch opens holds them
    for bt in b["batches"]:
        got = site.get(f"/api/findings?kind={bt['kind']}&payer={bt['payer_group']}&status=open,in_progress&deadline=valid&limit=2000").json()["items"]
        assert bt["n"] == len([r for r in got if r["status"] in ("open", "in_progress")]), bt
    rows_ = site.get("/api/findings?status=all&limit=5").json()["items"]
    if site.no_rule:
        assert all(r.get("state_rule") is None for r in rows_) and "follow" not in types and "check" not in types, (rows_[0].keys(), types)
    else:
        assert "follow" in types and "check" in types, types
