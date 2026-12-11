"""Review probe of branch p-rows (invented data only, the builders of tests/test_trace_net.py and tests/test_ema_wiring.py).
Run from a checkout's root: python3 -m pytest -q -s -p tests.conftest <this file>

A medical-necessity denial (CO-50: an appeal with the visit note) that EMA posted a contractual adjustment on after the
denial (hindsight's handled evidence): the full run holds it, then puts it back on Work now (touched_unsettled), or a payer
answers again (touched_answered). What do the run's states give it: its appeal_block, its route, its bulk-rule membership,
and its kind of work with and without its rule?
"""
from __future__ import annotations

import json

from remitwatch import api, hindsight, insights, story
from tests.test_ema_wiring import D, F, SVC, adj, charge, load, pay, remit, run  # noqa: F401
from tests.test_trace_net import ANSWER, kind, world  # noqa: F401
from tests.test_ema_wiring import _env  # noqa: F401  (autouse)


def _denial(store, ledger, tmp_path, extra=()):
    remit(store, trace=F.check_no(1), paid_on="2026-03-28",
          claims=[{"pcn": F.claim_id(1), "lines": [(SVC.isoformat(), "99213", 150, 0, [("CO", "50", 150)])]}])
    rows = [charge(F.link_no(1), svc=SVC), pay(F.link_no(1), F.check_no(1), 0, svc=SVC, posted=D(2026, 3, 31)),
            charge(F.link_no(99), cpt="99212", patient=3, svc=D(2026, 3, 20), posted=D(2026, 5, 1), status="Payment Pending")]
    ar = [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), status="Denied", denial=150, current=0, aging=D(2026, 4, 25), svc=SVC)]
    load(store, ledger, tmp_path, rows + list(extra), ar)


def _held(store):
    store.conn.row_factory = None
    cols = [r[1] for r in store.conn.execute("PRAGMA table_info(findings)")]
    got = [dict(zip(cols, r)) for r in store.conn.execute("SELECT * FROM findings WHERE state_rule IN (?,?,?,?)", hindsight.RULES)]
    return got


def _report(store, tag):
    for it in _held(store):
        bulk = store.conn.execute(f"SELECT 1 FROM findings WHERE finding_id=? AND {api.BULK_RULE}", (it["finding_id"], "2026-06-03")).fetchone()
        nxt = story.next_step(store.conn, it["finding_id"], today="2026-06-03")
        print("PROBE", tag, json.dumps({"signal": it["signal"], "actionable": it["actionable"], "state": it["work_state"], "rule": it["state_rule"],
                                        "appeal_block": it["appeal_block"], "bulk_rule": bool(bulk), "route": nxt.get("route"),
                                        "appeal_ok": nxt.get("appeal_ok"), "action": (nxt.get("action") or "")[:120],
                                        "kind_by_signal": insights.work_type(it["signal"], it["actionable"], it["carc"]),
                                        "kind_listed": insights.work_type(it["signal"], it["actionable"], it["carc"], it["state_rule"])},
                                       sort_keys=True))


def test_back_after_the_wait(world, tmp_path):  # noqa: F811
    store, lg = world
    _denial(store, lg, tmp_path, [adj(F.link_no(1), "CO-45", 20, posted=D(2026, 4, 10), contractual=True, svc=SVC)])
    run(store, today="2026-05-03")
    run(store, today="2026-06-03")
    _report(store, "back")


def test_answered_after_the_activity(world, tmp_path):  # noqa: F811
    """The payer answers the same service again after the activity, in EMA (touched_answered), as tests/test_trace_net does."""
    from tests.test_trace_net import ema_answer
    store, lg = world
    _denial(store, lg, tmp_path, [adj(F.link_no(1), "CO-45", 20, posted=D(2026, 4, 10), contractual=True, svc=SVC)]
            + ema_answer(D(2026, 4, 20), reason="50"))
    run(store, today="2026-05-03")
    _report(store, "answered")
