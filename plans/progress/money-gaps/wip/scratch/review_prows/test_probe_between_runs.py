"""Review probe of branch p-rows (invented data only). Run from a checkout's root:
python3 -m pytest -q -s -p tests.conftest <this file>

A second payer billed by a person (Mark billed: Sent) waits on the second payer (work_waiting). Its follow-up day passes
before the next run: the Worklist's default view (state=todo, Work now and follow-ups due) lists it. Which kind of work does
it go under, and what is due on the never-answered claims' step (Chase claims the payer never answered)?
The client fixture is tests/test_work_again.py's (copied: that file is new on the branch), on both hosts.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from tests.test_selfcheck import Kind, add_item

TODAY = "2026-11-24"


def _world(conn) -> None:
    # billed by a person on Oct 1; the follow-up day (Nov 1) passed before the next run
    add_item(conn, "F-billed-due", signal="SECONDARY_NOT_BILLED", category="denial", actionable="bill", carc=None, status="appealed",
             appealed_at="2026-10-01T15:00:00+00:00", work_state="waiting", state_rule="work_waiting", follow_up_on="2026-11-01",
             appeal_block="waiting", shortfall_cents=2200, patient_control_number="ZZ00T0021C001",
             state_basis="Billed to Otherplan Health by a person on Oct 1, 2026; follow up with Otherplan Health on Nov 1, 2026 if it has not paid")
    # a claim no payer ever answered, sent again per EMA's A/R since (work seen: open, follow_up_due), and one nobody worked
    add_item(conn, "F-na-worked", signal="NO_ANSWER", category="denial", actionable="review", carc=None, status="open",
             work_state="work_now", state_rule="follow_up_due", appeal_block="call", shortfall_cents=3300,
             patient_control_number="ZZ00T0022C001", appeal_deadline="2027-06-01")
    add_item(conn, "F-na-open", signal="NO_ANSWER", category="denial", actionable="review", carc=None, status="open",
             work_state="work_now", state_rule="open", shortfall_cents=4400, patient_control_number="ZZ00T0023C001",
             appeal_deadline="2027-06-01")


@pytest.fixture(params=["server", "serverless"])
def client(request, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from remitwatch import api, cloud, runtime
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
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime.fromisoformat(TODAY + "T17:00:00+00:00"))
    monkeypatch.setattr(api, "SHOW_PHI", False)
    return TestClient(api.app)


def test_probe(client):
    counts = {k["key"]: k["n"] for k in client.get("/api/worklist/counts?state=todo&status=all").json()["kinds"] if k["n"]}
    bill = [r["finding_id"] for r in client.get("/api/findings?kind=bill&state=todo&status=all&limit=50").json()["items"]]
    rows = {r["finding_id"]: (r.get("work_state"), r.get("state_rule"))
            for r in client.get("/api/findings?state=todo&status=all&limit=50").json()["items"]}
    b = client.get("/api/brief").json()
    print("PROBE", json.dumps({"todo_counts": counts, "bill_list": bill, "todo_rows": rows, "chase_step": b["no_answer"]["chase"]["n"],
                               "work_types": {t["key"]: t["n"] for t in b["work"]["types"]}}, sort_keys=True))
