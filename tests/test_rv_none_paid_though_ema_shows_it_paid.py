"""Rule 4: "has paid none of the earlier items like this" is said only of items the payer was asked about again. Ten refused visits (CO-97) were
appealed; the insurer paid each, $90.00, on checks whose 835 is not on file: EMA shows the payments, and each item says "the payer answered on
May 2, 2026 (paid $90.00)". Until a biller marks each one Paid, the eleventh item's step says the insurer "was asked again about 10 earlier items
like this (99213 with 97) and has paid none". Invented data, on the file store and the compact image."""
from __future__ import annotations

import pytest

from remitwatch import actions, states, story
from tests import ema_fixtures as F
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import D, charge, item, later, ledger, line_key, ln, load, pay, remit  # noqa: F401

TODAY = "2026-06-05"


@pytest.fixture(autouse=True)
def read_afresh():
    states._RECOVERY_CACHE.clear()
    yield
    states._RECOVERY_CACHE.clear()


def _refused(s, n: int) -> None:
    """One visit of its own day, refused as bundled, and its item."""
    svc = f"2026-02-{n:02d}"
    tk = remit(s, trace=F.check_no(n), paid_on="2026-03-28", claims=[{"pcn": F.claim_id(n), "pccn": f"PCN-{n}", "received": "2026-03-05",
                                                                     "lines": [ln("99213", 150, 0, [("CO", "97", 150)], svc=svc, lcn="1")]}])
    item(s, finding_id=f"F{n}", signal="PROCEDURE_BUNDLED", category="bundling", carc="97", line_key=line_key(s, tk), claim_key=f"{tk}-0",
         transaction_key=tk, patient_control_number=F.claim_id(n), service_date=svc)


def test_ten_appeals_paid_on_checks_only_ema_shows_are_not_said_to_be_paid_none(store, ledger, tmp_path):
    for n in range(1, 11):
        _refused(store, n)
        actions.apply_status(store.conn, f"F{n}", "appealed", "Appeal sent", actor="Biller One", at="2026-04-03T15:00:00+00:00")
    _refused(store, 11)
    store.conn.commit()
    rows = [charge(F.link_no(11), svc=D(2026, 2, 11)), later(posted=D(2026, 6, 1))]
    for n in range(1, 11):
        rows += [charge(F.link_no(n), svc=D(2026, 2, n)), pay(F.link_no(n), F.check_no(70 + n), 90, svc=D(2026, 2, n), posted=D(2026, 5, 2))]
    load(store, ledger, tmp_path, rows)
    cur = store.conn.execute("SELECT * FROM findings ORDER BY finding_id")
    items = [dict(zip([d[0] for d in cur.description], r)) for r in cur.fetchall()]
    for fid, st in states.states_of(store.conn, items, today=TODAY).items():      # as the analysis saves them (detect.Detector.save)
        store.conn.execute("UPDATE findings SET work_state=?, state_rule=?, state_basis=? WHERE finding_id=?",
                           (st["work_state"], st["rule"], st["state_basis"], fid))
    store.conn.commit()
    said = [r[0] for r in store.conn.execute("SELECT state_basis FROM findings WHERE finding_id<>'F11'")]
    assert len([x for x in said if "(paid $90.00)" in x]) == 10, said[:2]           # RemitWatch says itself that each was paid
    steps = " ".join(story.next_step(store.conn, "F11", today=TODAY)["steps"])
    assert "has paid none" not in steps, steps[-330:]
