"""The state of a service a recoupment left unpaid (a TAKEBACK item on a line, tests/test_taken_back.py): work now, with the
payer's words; done once EMA shows the service paid again after the takeback on a check no 835 on file carries (a payer that
repays by paper check, or another payer billed since). Every row is invented (tests/ema_fixtures.py for EMA's side; the
835 side is written straight into the store by tests/test_states.py's builders)."""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import detect, ema_reports as er
from remitwatch.store import Store
from tests import ema_fixtures as F
from tests.test_states import (SALT_HEX, _env, charge, item, later, ledger, line_key, ln, load, new_store, pay, remit, state,  # noqa: F401
                               store)

D = dt.date


def _paid_then_taken(store) -> str:
    """Blue Cross pays the visit $34.00 on March 28 (its check 1) and recoups it on April 20, naming the claim (WO)."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 34.00, [("CO", "45", 66.00), ("PR", "3", 50)], allowed=84.00)]}])
    remit(store, trace=F.check_no(2), paid_on="2026-04-20", claims=[{"pcn": F.claim_id(9), "lines": [ln("99212", 90, 50, [("CO", "45", 40)])]}],
          plb=[("WO", f"Q{F.claim_id(1)}/123456789012345", 34.00)])
    item(store, signal="TAKEBACK", category="fees", actionable="review", title="99213 paid, then taken back", line_key=line_key(store, tk),
         claim_key=f"{tk}-0", transaction_key=tk, payment_date="2026-04-20", paid_cents=3400, expected_cents=3400, shortfall_cents=3400,
         carc=None, appeal_deadline="2028-04-19", evidence={"taken_back": {"date": "2026-04-20", "cents": 3400, "payer": "BLUE CROSS TEST",
                                                                             "reasons": ["WO"]}, "reference": "WO"})
    return tk


def test_a_service_paid_then_taken_back_is_work_now_with_the_payers_words(store, ledger, tmp_path):
    _paid_then_taken(store)
    load(store, ledger, tmp_path, [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 34.00), later()])
    st = state(store, today="2026-05-03")
    assert (st["work_state"], st["rule"]) == ("work_now", "fees"), (st["rule"], st["state_basis"])
    assert st["state_basis"].startswith("Paid, then taken back by Anthem / BCBS on Apr 20, 2026: find out why"), st["state_basis"]


def test_a_service_paid_again_after_the_takeback_on_a_check_with_no_835_is_done(store, ledger, tmp_path):
    """EMA posted the payment (check 1), the takeback (-$34.00) and, on May 10, the payer's new payment of $34.00 on a paper
    check no 835 carries: the service is paid again, the item done with that payment as its proof."""
    _paid_then_taken(store)
    load(store, ledger, tmp_path, [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 34.00),
                                   pay(F.link_no(1), F.check_no(2), -34.00, posted=D(2026, 4, 22)),
                                   pay(F.link_no(1), "PAPER-778", 34.00, posted=D(2026, 5, 10)), later(posted=D(2026, 5, 12))])
    st = state(store, today="2026-05-13")
    assert (st["work_state"], st["rule"]) == ("done", "repaid_after_takeback"), (st["rule"], st["state_basis"])
    assert "no 835" in st["state_basis"] and "$34.00" in st["state_basis"], st["state_basis"]


# ---------------------------------------------------------------------------------------------------------- what came back
# The rule closes a takeback on what the payer paid back after it, never on what EMA still holds of the payment the payer
# took: EMA may never post the takeback, or the payer may have taken only part of a payment. Both store kinds (the rule runs
# on the server's file store and on the serverless compact image).
@pytest.fixture(params=["file", "compact"])
def kstore(request, tmp_path):
    if request.param == "file":
        s = new_store(str(tmp_path / "store.sqlite"))
    else:
        s = Store(":memory:", compact=True)
        er.ensure_schema(s.conn)
        detect.ensure_schema(s.conn)
        s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (SALT_HEX,))
        s.conn.commit()
    yield s
    s.close()


def test_a_small_payment_after_a_takeback_ema_never_posted_leaves_it_work_now(kstore, ledger, tmp_path):
    """EMA posted the payment (check 1) and never the takeback; on May 10 a $5.00 paper payment came. $5.00 of the $34.00
    taken came back: still work now, though EMA's postings of the line add up to $39.00."""
    _paid_then_taken(kstore)
    load(kstore, ledger, tmp_path, [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 34.00),
                                    pay(F.link_no(1), "PAPER-778", 5.00, posted=D(2026, 5, 10)), later(posted=D(2026, 5, 12))])
    st = state(kstore, today="2026-05-13")
    assert (st["work_state"], st["rule"]) == ("work_now", "fees"), (st["rule"], st["state_basis"])


def test_the_payment_back_after_a_takeback_ema_never_posted_closes_it(kstore, ledger, tmp_path):
    """The same, but the paper check repays the whole $34.00: done, its proof that payment."""
    _paid_then_taken(kstore)
    load(kstore, ledger, tmp_path, [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 34.00),
                                    pay(F.link_no(1), "PAPER-778", 34.00, posted=D(2026, 5, 10)), later(posted=D(2026, 5, 12))])
    st = state(kstore, today="2026-05-13")
    assert (st["work_state"], st["rule"]) == ("done", "repaid_after_takeback"), (st["rule"], st["state_basis"])
    assert "$34.00" in st["state_basis"], st["state_basis"]


def test_a_payment_back_taken_again_leaves_it_work_now(kstore, ledger, tmp_path):
    """EMA posted the payment, the takeback and the paper repayment of May 10, then took that repayment back on May 20:
    nothing came back to stay."""
    _paid_then_taken(kstore)
    load(kstore, ledger, tmp_path, [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 34.00),
                                    pay(F.link_no(1), F.check_no(2), -34.00, posted=D(2026, 4, 22)),
                                    pay(F.link_no(1), "PAPER-778", 34.00, posted=D(2026, 5, 10)),
                                    pay(F.link_no(1), "PAPER-779", -34.00, posted=D(2026, 5, 20)), later(posted=D(2026, 5, 22))])
    st = state(kstore, today="2026-05-23")
    assert (st["work_state"], st["rule"]) == ("work_now", "fees"), (st["rule"], st["state_basis"])


def test_a_small_payment_after_part_of_a_payment_was_taken_leaves_it_work_now(kstore, ledger, tmp_path):
    """Blue Cross paid $68.00 and took $34.00 of it back; EMA posted both, then a $5.00 paper payment. The line still holds
    $39.00, more than the $34.00 taken, but only $5.00 of it came back: still work now."""
    tk = remit(kstore, trace=F.check_no(1), paid_on="2026-03-28",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 68.00, [("CO", "45", 32.00), ("PR", "3", 50)], allowed=118.00)]}])
    remit(kstore, trace=F.check_no(2), paid_on="2026-04-20", claims=[{"pcn": F.claim_id(9), "lines": [ln("99212", 90, 50, [("CO", "45", 40)])]}],
          plb=[("WO", f"Q{F.claim_id(1)}/123456789012345", 34.00)])
    item(kstore, signal="TAKEBACK", category="fees", actionable="review", title="99213 paid, then taken back in part",
         line_key=line_key(kstore, tk), claim_key=f"{tk}-0", transaction_key=tk, payment_date="2026-04-20", paid_cents=6800,
         expected_cents=3400, shortfall_cents=3400, carc=None, appeal_deadline="2028-04-19",
         evidence={"taken_back": {"date": "2026-04-20", "cents": 3400, "payer": "BLUE CROSS TEST", "reasons": ["WO"]}, "reference": "WO"})
    load(kstore, ledger, tmp_path, [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 68.00),
                                    pay(F.link_no(1), F.check_no(2), -34.00, posted=D(2026, 4, 22)),
                                    pay(F.link_no(1), "PAPER-778", 5.00, posted=D(2026, 5, 10)), later(posted=D(2026, 5, 12))])
    st = state(kstore, today="2026-05-13")
    assert (st["work_state"], st["rule"]) == ("work_now", "fees"), (st["rule"], st["state_basis"])
