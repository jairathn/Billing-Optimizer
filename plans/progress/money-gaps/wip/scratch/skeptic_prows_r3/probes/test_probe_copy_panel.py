"""Scratch probe (invented data only): the item the trace put back (touched_unsettled, touched_answered), as the panel tells
it on the serverless dashboard's copy (cloud.build_serving) and on the store: its route, appeal_ok, block and buttons.
Run from a checkout's root: python3 -m pytest -q -s -p no:cacheprovider -p tests.conftest --rootdir=. <this file>"""
from __future__ import annotations

import json

import pytest

from remitwatch import api, cloud, hindsight, story
from remitwatch.store import Store
from tests.test_ema_wiring import D, run  # noqa: F401
from tests.test_ema_wiring import _env  # noqa: F401  (autouse)
from tests.test_trace_net import ema_answer, kind, open_denial, the_item, worked, world  # noqa: F401


@pytest.mark.parametrize("how", ["back", "answered"])
def test_copy_panel(world, tmp_path, how, kind):  # noqa: F811
    store, lg = world
    if how == "back":
        open_denial(store, lg, tmp_path, [worked()], reason="50")
        run(store, today="2026-05-03")
        today = "2026-06-03"
    else:
        open_denial(store, lg, tmp_path, [worked()] + ema_answer(D(2026, 4, 20), reason="50"), reason="50")
        today = "2026-05-03"
    run(store, today=today)
    it = the_item(store)
    path = str(tmp_path / f"serving_{kind}_{how}.sqlite")
    cloud.build_serving(store.conn, path)
    served = Store(path)
    out = {}
    for where, conn in (("store", store.conn), ("copy", served.conn)):
        nxt = story.next_step(conn, it["finding_id"], today=today)
        row = conn.execute("SELECT state_rule, appeal_block, work_state FROM findings WHERE finding_id=?", (it["finding_id"],)).fetchone()
        bulk = conn.execute(f"SELECT 1 FROM findings WHERE finding_id=? AND {api._bulk_rule({'state_rule','work_state','appeal_block'})}",
                            (it["finding_id"], today)).fetchone()
        out[where] = {"stored": tuple(row), "route": nxt.get("route"), "appeal_ok": nxt.get("appeal_ok"), "block": nxt.get("appeal_block"),
                      "fax_btn": "fax_payer" in (nxt.get("buttons") or []), "packet_btn": "build_packet" in (nxt.get("buttons") or []),
                      "bulk": bool(bulk), "action": (nxt.get("action") or "")[:90]}
    served.close()
    print("PROBE", kind, how, json.dumps(out, sort_keys=True))
    assert out["store"]["route"] == "decide" and not out["store"]["fax_btn"]
    assert out["copy"]["route"] == "decide" and not out["copy"]["fax_btn"] and out["copy"]["appeal_ok"] is False, out["copy"]
