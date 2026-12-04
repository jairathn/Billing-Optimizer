"""Review D: what a payer still owes as secondary (states._second_role_short) is Work now under its own window, but the last
day detection saves for it (states.saved_last_day, findings.closes_on) is the primary denial's, long past (invented data)."""
from __future__ import annotations

from remitwatch import states
from tests import ema_fixtures as F
from tests.test_states import _env, item, line_key, ln, remit  # noqa: F401
from tests.test_scoreboard_year import store  # noqa: F401


def test_a_second_role_shortfall_keeps_its_own_window_as_the_items_last_day(store):
    """Aetna denied the line as primary on Jan 10, 2026 (its 180 days: Jul 9). Billed later as the second payer, it paid on
    Sep 1, 2026, $50.00 less than it owes in that role: the owner's decision 3 keeps the rest in Work now until Aetna's
    window to dispute that answer closes (Feb 28, 2027). On Oct 15, 2026 the state is Work now with that date, but the
    last day saved for the item is Jul 9, 2026 (its primary denial's last window): every list and count that reads the one
    last day (states.last_day: Work's Due cell says 'Window closed', the due and closed ranges, the weekly deadline alert,
    Results' at risk) treats an item still in Work now as past every window, and nothing warns before Feb 28, 2027."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-01-10", payer="AETNA TEST", claims=[
        {"pcn": F.claim_id(1), "cfi": "CI", "received": "2026-01-02",
         "lines": [ln("99213", 150, 0, [("CO", "96", 150)], lcn="1")]}])
    item(store, signal="DENIED_NONCOVERED", carc="96", payer_name="AETNA TEST", payer_group="Aetna", payer_kind="commercial",
         payment_date="2026-01-10", appeal_deadline="2026-07-09", deadline_basis="Aetna: 180 days", legal_deadline=None,
         line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk,
         evidence={"second_role": {"left_cents": 5000, "date": "2026-09-01",
                                   "text": "Paid as the second payer on Sep 1, 2026, $50.00 less than it owes in that role"}})
    today = "2026-10-15"
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    st = states.state_of(store.conn, f, today=today)
    assert (st["work_state"], st["rule"], st["deadline"]) == ("work_now", "second_role_short", "2027-02-28"), (st["rule"], st["deadline"])
    saved = states.saved_last_day(st)
    last = states.last_day(f["appeal_deadline"], f.get("legal_deadline"), today, saved)
    assert saved and saved >= st["deadline"], (saved, st["deadline"])
    assert last >= today, last
