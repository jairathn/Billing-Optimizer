"""
Money on the table, end to end: the item detection itself makes for a denial only EMA saw (ema_checks.ema_denials, C5)
holds every line of the EMA claim it lists, in the weekly self-audit's count (tests/test_audit_holdings.py has the rule on
each kind of store; this file runs the real analysis on EMA's own reports, so the item is the one the code makes).

Invented data only (tests/ema_fixtures.py, the builders of tests/test_ema_wiring.py).
"""
from __future__ import annotations

import datetime as dt

from remitwatch import selfcheck as sc
from tests import ema_fixtures as F
from tests.test_ema_wiring import _env, adj, charge, items, ledger, load, pay, remit, run, store  # noqa: F401

D = dt.date
SVC = D(2026, 3, 2)


def _ema_only_claim(store, ledger, tmp_path, codes=(("11102", 200), ("99213", 150))) -> None:
    """Blue Cross's usual 11102 ($110) and 99213 ($90) from five 835s; then EMA claim 7, which no 835 answers: each line
    charged, answered by a $0 paper check and its CO-197 denial written off by EMA's posting rule the same day (Mar 31)."""
    for i in range(5):
        remit(store, trace=F.check_no(50 + i), paid_on="2026-02-10",
              claims=[{"pcn": F.claim_id(50 + i), "lines": [("2026-02-02", "99213", 150, 90, [("CO", "45", 60)]),
                                                             ("2026-02-02", "11102", 200, 110, [("CO", "45", 90)])]}])
    rows = []
    for cpt, amt in codes:
        rows += [charge(F.link_no(7), cpt=cpt, amount=amt, svc=SVC),
                 pay(F.link_no(7), "PAPER-7", 0, cpt=cpt, svc=SVC, posted=D(2026, 3, 31)),
                 adj(F.link_no(7), "CO-197", amt, cpt=cpt, svc=SVC, posted=D(2026, 3, 31))]
    # a later charge carries Production's as_of past the answer
    rows += [charge(F.link_no(99), cpt="99212", patient=3, svc=D(2026, 3, 20), posted=D(2026, 5, 1), status="Payment Pending")]
    load(store, ledger, tmp_path, rows, None)


def _audit_lines(conn) -> dict[str, list[tuple]]:
    return {lst: sorted((x["key"].split("|", 1)[1], x["category"], x["finding_id"]) for x in sc.audit_lists(conn, lst))
            for lst in ("gap", "listed")}


def test_the_ema_only_denial_detection_makes_holds_both_lines_of_its_claim(store, ledger, tmp_path):
    _ema_only_claim(store, ledger, tmp_path)
    run(store, today="2026-05-03")
    made = items(store, "signal = 'EMA_DENIED'")
    assert len(made) == 1, [(f["signal"], f["procedure_code"]) for f in items(store)]
    fid = made[0]["finding_id"]
    assert made[0]["work_state"] == "work_now" and made[0]["procedure_code"] == "11102"
    sc.self_audit(store.conn, today="2026-05-03", force=True)
    got = _audit_lines(store.conn)
    assert got["listed"] == [(f"{SVC}|11102", "auto_written_off_appealable", fid), (f"{SVC}|99213", "auto_written_off_appealable", fid)], got
    assert got["gap"] == [], got
