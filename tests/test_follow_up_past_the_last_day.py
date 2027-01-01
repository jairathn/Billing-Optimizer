"""A follow-up on work already sent, once every window of the refusal has closed.

The reading of 29 Dec 2026 (the owner's order to read every claim) found an appeal in Work now whose own date nobody knows (EMA's claim action was
already set on the first report). Its answer is worth one call. But the page's last step said to send a new request where the payer has nothing on
file, after the last day for one had passed: work that cannot bring a cent. The page now says that nothing more can be sent, and what is left.

Every payer, claim, amount and date here is invented. Each test runs on the server's store file and on the compact image.
"""
from __future__ import annotations

import pytest

from remitwatch import story
from tests import ema_fixtures as F
from tests.limits import every_limit_confirmed
from tests.test_sweep_fix import (_env, b, B1, dd, S1, st, store, ledger, TCARE, TESTCARE)  # noqa: F401
from tests.test_states import charge, item, later, line_key, ln, load, pay, remit

ACTION = "Initial Appeal Electronic"


def _appealed(s, lg, tmp_path, *, until: int) -> tuple[str, str]:
    """Refused CO-50 on day 29; EMA's claim action 'Initial Appeal' stands on the first report (day 415); the last window closes on day `until`.
    (The page's first line, its steps) on day 520."""
    tk = remit(s, trace=F.check_no(1), paid_on=b(29), payer=TESTCARE, claims=[
        {"pcn": F.claim_id(1), "received": b(20), "lines": [ln("17000", 95, 0, [("CO", "50", 95)], lcn="1", svc=S1)]}])
    item(s, signal="DENIED_MEDNEC", carc="50", procedure_code="17000", service_date=S1, charge_cents=9500, expected_cents=6000, shortfall_cents=6000,
         payer_name=TESTCARE, payer_group=TCARE, payer_kind="commercial", payment_date=b(29), appeal_deadline=b(until), deadline_basis="the test's limit",
         actionable="appeal", line_key=line_key(s, tk), claim_key=f"{tk}-0", transaction_key=tk)
    load(s, lg, tmp_path, [charge(F.link_no(1), cpt="17000", amount=95, action=ACTION, status="Denied", svc=B1),
                           pay(F.link_no(1), F.check_no(1), 0, cpt="17000", svc=B1, posted=dd(31, B1), action=ACTION, status="Denied"),
                           later(posted=dd(415, B1))])
    got = st(s, b(520))
    assert (got["work_state"], got["rule"]) == ("work_now", "follow_up_due"), (got["rule"], got["state_basis"])
    x = story.next_step(s.conn, "F1", today=b(520))
    return x["action"], " ".join(x["steps"])


@pytest.mark.parametrize("confirmed,last", [(True, "Aug 3, 2025"), (False, "Feb 4, 2026, after a year, the longest limit in common use")])
def test_nothing_new_can_be_sent_once_every_window_has_closed(store, ledger, tmp_path, monkeypatch, confirmed, last):     # noqa: F811
    """The plan's own last day where a source confirms its limit; where nobody has, the page says what the day is: the longest limit in common use."""
    if confirmed:
        every_limit_confirmed(monkeypatch)
    action, steps = _appealed(store, ledger, tmp_path, until=209)
    assert action.startswith(f"Follow up with {TCARE} on the appeal"), action
    assert (f"Nothing on file: every window for a new request has closed (the last on {last}). Let it go with that reason, unless a confirmation "
            "shows that the appeal went in time.") in steps, steps
    assert f"Denied: ask {TCARE} whether its next level of appeal is still open, and until when." in steps, steps
    for never in ("It needs the visit note", "send it again", "appeal: "):
        assert never not in steps, (never, steps)


def test_while_a_window_is_open_the_request_itself_is_still_the_way_back(store, ledger, tmp_path):     # noqa: F811
    _action, steps = _appealed(store, ledger, tmp_path, until=530)          # (ten days left)
    assert "Denied again, or nothing on file: appeal:" in steps and "has closed" not in steps, steps
