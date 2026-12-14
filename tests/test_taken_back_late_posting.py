"""A takeback EMA posts late, after the payer's repayment (the review's takebacks-4). The TAKEBACK item's state closes a
takeback as paid again on what came back after it (tests/test_taken_back_states.py): the payments posted after the takeback
on checks no 835 carries, less what was taken from the line since. A biller often posts the 835's recoupment days or weeks
late, after the paper repayment. That negative posting is the takeback the item already measures, not money taken from the
repayment: it must not cancel the repayment. A recoupment on a later 835, dated after the takeback, still does, whatever
day EMA posted it. So does a negative off the 835s posted after the takeback once the takeback's own 835 posting is on
file, or posted after the repayment. Every row is invented; each test runs on the server's file store, the serverless
compact store and that store's image."""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import detect, ema_reports as er
from remitwatch.store import Store
from tests import ema_fixtures as F
from tests.test_states import (SALT_HEX, charge, item, later, ledger, line_key, ln, load, new_store, pay, remit,  # noqa: F401
                               state)
from tests.test_taken_back_states import _paid_then_taken

D = dt.date


@pytest.fixture(params=["file", "compact", "image"])
def kind(request):
    return request.param


@pytest.fixture
def kstore(kind, tmp_path):
    if kind == "file":
        s = new_store(str(tmp_path / "store.sqlite"))
    else:
        s = Store(":memory:", compact=True)
        er.ensure_schema(s.conn)
        detect.ensure_schema(s.conn)
        s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (SALT_HEX,))
        s.conn.commit()
    yield s
    s.close()


def _state(kind, s, today):
    """The item's state on the store, or, for the image, on the store rebuilt from its serialized image (as Vercel's
    dashboard copy is)."""
    if kind != "image":
        return state(s, today=today)
    img = Store.from_bytes(bytearray(s.to_bytes()))
    try:
        return state(img, today=today)
    finally:
        img.close()


def _recouped_again(s, paid_on: str, cents: float) -> None:
    """A later Blue Cross 835 (its check 3) that recoups `cents` from the visit's claim, naming it (WO)."""
    remit(s, trace=F.check_no(3), paid_on=paid_on, claims=[{"pcn": F.claim_id(8), "lines": [ln("99212", 90, 50, [("CO", "45", 40)])]}],
          plb=[("WO", f"Q{F.claim_id(1)}/123456789012399", cents)])


def test_the_takeback_posted_after_the_repayment_does_not_cancel_it(kind, kstore, ledger, tmp_path):
    """Blue Cross pays $34.00 (check 1) and recoups it on its 835 of April 20 (check 2). It repays $34.00 by paper check,
    posted May 10; the biller posts the 835's recoupment (-$34.00 on check 2) on May 15. The money came back: done."""
    _paid_then_taken(kstore)
    load(kstore, ledger, tmp_path, [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 34.00),
                                    pay(F.link_no(1), "PAPER-778", 34.00, posted=D(2026, 5, 10)),
                                    pay(F.link_no(1), F.check_no(2), -34.00, posted=D(2026, 5, 15)), later(posted=D(2026, 5, 17))])
    st = _state(kind, kstore, "2026-05-18")
    assert (st["work_state"], st["rule"]) == ("done", "repaid_after_takeback"), (st["rule"], st["state_basis"])
    assert "$34.00" in st["state_basis"], st["state_basis"]


def test_the_late_takeback_and_a_later_835_taking_the_repayment_leave_it_work_now(kind, kstore, ledger, tmp_path):
    """The same, and Blue Cross's 835 of June 1 (check 3) recoups the $34.00 repayment, posted June 3: nothing came back
    to stay. A recoupment on an 835 dated after the repayment takes it back."""
    _paid_then_taken(kstore)
    _recouped_again(kstore, "2026-06-01", 34.00)
    load(kstore, ledger, tmp_path, [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 34.00),
                                    pay(F.link_no(1), "PAPER-778", 34.00, posted=D(2026, 5, 10)),
                                    pay(F.link_no(1), F.check_no(2), -34.00, posted=D(2026, 5, 15)),
                                    pay(F.link_no(1), F.check_no(3), -34.00, posted=D(2026, 6, 3)), later(posted=D(2026, 6, 5))])
    st = _state(kind, kstore, "2026-06-06")
    assert (st["work_state"], st["rule"]) == ("work_now", "fees"), (st["rule"], st["state_basis"])


def test_the_late_takeback_and_a_refund_of_part_of_the_repayment_leave_it_work_now(kind, kstore, ledger, tmp_path):
    """The late posting of the 835's recoupment, then $20.00 of the repayment taken back off any 835 (May 20): $14.00 of
    the $34.00 stayed, under the bar. Still work now."""
    _paid_then_taken(kstore)
    load(kstore, ledger, tmp_path, [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 34.00),
                                    pay(F.link_no(1), "PAPER-778", 34.00, posted=D(2026, 5, 10)),
                                    pay(F.link_no(1), F.check_no(2), -34.00, posted=D(2026, 5, 15)),
                                    pay(F.link_no(1), "PAPER-779", -20.00, posted=D(2026, 5, 20)), later(posted=D(2026, 5, 22))])
    st = _state(kind, kstore, "2026-05-23")
    assert (st["work_state"], st["rule"]) == ("work_now", "fees"), (st["rule"], st["state_basis"])


def test_a_small_repayment_with_the_late_takeback_stays_work_now(kind, kstore, ledger, tmp_path):
    """Only $5.00 came back by paper check, then the 835's recoupment was posted late: $5.00 of $34.00, still work now."""
    _paid_then_taken(kstore)
    load(kstore, ledger, tmp_path, [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 34.00),
                                    pay(F.link_no(1), "PAPER-778", 5.00, posted=D(2026, 5, 10)),
                                    pay(F.link_no(1), F.check_no(2), -34.00, posted=D(2026, 5, 15)), later(posted=D(2026, 5, 17))])
    st = _state(kind, kstore, "2026-05-18")
    assert (st["work_state"], st["rule"]) == ("work_now", "fees"), (st["rule"], st["state_basis"])


def test_recoupment_dated_between_takeback_and_repayment_posting(kind, kstore, ledger, tmp_path):
    """Blue Cross pays $34.00 (check 1), recoups it on its 835 of April 20 (check 2, the item), and recoups $34.00 from the
    line again on its 835 of May 5 (check 3). A $34.00 paper repayment is posted May 10; the biller posts both recoupments
    late (May 15 and 16). On the money $34.00 is still owed: the May 5 recoupment is dated after the takeback, so it counts
    against the repayment even though it is dated before the repayment's posting. Still work now."""
    _paid_then_taken(kstore)
    _recouped_again(kstore, "2026-05-05", 34.00)
    load(kstore, ledger, tmp_path, [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 34.00),
                                    pay(F.link_no(1), "PAPER-778", 34.00, posted=D(2026, 5, 10)),
                                    pay(F.link_no(1), F.check_no(2), -34.00, posted=D(2026, 5, 15)),
                                    pay(F.link_no(1), F.check_no(3), -34.00, posted=D(2026, 5, 16)), later(posted=D(2026, 5, 17))])
    st = _state(kind, kstore, "2026-05-18")
    assert (st["work_state"], st["rule"]) == ("work_now", "fees"), (st["rule"], st["state_basis"])


def test_a_later_recoupment_posted_before_the_repayment_still_counts(kind, kstore, ledger, tmp_path):
    """Blue Cross pays $34.00 (check 1), recoups it on its 835 of April 20 (check 2, the item), and recoups $34.00 again on
    its 835 of May 5 (check 3), which the biller posts on time, May 6. A $34.00 paper repayment is posted May 10, and the
    item's own recoupment late, May 15. On the money (+34 -34 -34 +34) nothing came back to stay: $34.00 is still owed. The
    May 5 recoupment is dated after the takeback, so it counts whatever day EMA posted it. Still work now."""
    _paid_then_taken(kstore)
    _recouped_again(kstore, "2026-05-05", 34.00)
    load(kstore, ledger, tmp_path, [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 34.00),
                                    pay(F.link_no(1), F.check_no(3), -34.00, posted=D(2026, 5, 6)),
                                    pay(F.link_no(1), "PAPER-778", 34.00, posted=D(2026, 5, 10)),
                                    pay(F.link_no(1), F.check_no(2), -34.00, posted=D(2026, 5, 15)), later(posted=D(2026, 5, 17))])
    st = _state(kind, kstore, "2026-05-18")
    assert (st["work_state"], st["rule"]) == ("work_now", "fees"), (st["rule"], st["state_basis"])


def test_a_refund_off_the_835s_before_the_repayment_counts_once_the_takeback_is_posted(kind, kstore, ledger, tmp_path):
    """The item's own recoupment (check 2, April 20) is posted late, May 15. The practice also refunded $34.00 by its own
    check (posted May 6, off any 835), and the payer's $34.00 paper check (posted May 10) returned that refund. On the
    money (+34 -34 -34 +34) $34.00 is still owed. Once the takeback's own 835 posting is on file, a negative off the 835s
    posted after the takeback cannot be that takeback: it counts. Still work now."""
    _paid_then_taken(kstore)
    load(kstore, ledger, tmp_path, [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 34.00),
                                    pay(F.link_no(1), "REFUND-5501", -34.00, posted=D(2026, 5, 6)),
                                    pay(F.link_no(1), "PAPER-778", 34.00, posted=D(2026, 5, 10)),
                                    pay(F.link_no(1), F.check_no(2), -34.00, posted=D(2026, 5, 15)), later(posted=D(2026, 5, 17))])
    st = _state(kind, kstore, "2026-05-18")
    assert (st["work_state"], st["rule"]) == ("work_now", "fees"), (st["rule"], st["state_basis"])


@pytest.mark.parametrize("posted,want", [(D(2026, 5, 6), ("done", "repaid_after_takeback")), (D(2026, 5, 15), ("work_now", "fees"))])
def test_the_takeback_posted_by_hand_off_the_835s(kind, kstore, ledger, tmp_path, posted, want):
    """The item's own recoupment posted by hand under a reference no 835 carries, and no posting of its 835 on file. Posted
    before the $34.00 paper repayment (May 6) it may be the takeback itself: it is not counted, and the repayment closes the
    item, as before takebacks-4. Posted after the repayment (May 15) nothing tells it from money taken back from the
    repayment: it counts, and the item stays work now."""
    _paid_then_taken(kstore)
    load(kstore, ledger, tmp_path, [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 34.00),
                                    pay(F.link_no(1), "RECOUP-0420", -34.00, posted=posted),
                                    pay(F.link_no(1), "PAPER-778", 34.00, posted=D(2026, 5, 10)), later(posted=D(2026, 5, 17))])
    st = _state(kind, kstore, "2026-05-18")
    assert (st["work_state"], st["rule"]) == want, (st["rule"], st["state_basis"])


def test_a_late_posting_whose_835_date_is_unknown_is_judged_as_any_other(kind, kstore, ledger, tmp_path):
    """The late posting of the 835's recoupment (May 15), but the 835 its check matches has no payment date on file: which
    day that 835 carries cannot be read, so the posting is judged as any other negative. Posted after the $34.00 paper
    repayment, it counts against it: work now, as when no 835 is known at all."""
    _paid_then_taken(kstore)
    load(kstore, ledger, tmp_path, [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 34.00),
                                    pay(F.link_no(1), "PAPER-778", 34.00, posted=D(2026, 5, 10)),
                                    pay(F.link_no(1), F.check_no(2), -34.00, posted=D(2026, 5, 15)), later(posted=D(2026, 5, 17))])
    (tk, in835), = kstore.conn.execute("SELECT trace_key, in_835 FROM ema_line_payments WHERE ins_paid < 0").fetchall()
    assert tk and in835 == 1
    kstore.conn.execute("UPDATE transactions SET payment_date = NULL WHERE transaction_key = ?", (tk,))
    kstore.conn.commit()
    st = _state(kind, kstore, "2026-05-18")
    assert (st["work_state"], st["rule"]) == ("work_now", "fees"), (st["rule"], st["state_basis"])


def _paid_then_taken_at_year_end(s) -> None:
    """Blue Cross pays a visit of November 20, 2025 $34.00 (check 1, December 1) and recoups it on its 835 of December 30,
    2025 (check 2, the item)."""
    sv = "2025-11-20"
    tk = remit(s, trace=F.check_no(1), paid_on="2025-12-01",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 34.00, [("CO", "45", 66.00), ("PR", "3", 50)], allowed=84.00, svc=sv)]}])
    remit(s, trace=F.check_no(2), paid_on="2025-12-30", claims=[{"pcn": F.claim_id(9), "lines": [ln("99212", 90, 50, [("CO", "45", 40)], svc=sv)]}],
          plb=[("WO", f"Q{F.claim_id(1)}/123456789012345", 34.00)])
    item(s, signal="TAKEBACK", category="fees", actionable="review", title="99213 paid, then taken back", line_key=line_key(s, tk),
         claim_key=f"{tk}-0", transaction_key=tk, service_date=sv, year="2025", payment_date="2025-12-30", paid_cents=3400,
         expected_cents=3400, shortfall_cents=3400, carc=None, appeal_deadline="2027-12-29",
         evidence={"taken_back": {"date": "2025-12-30", "cents": 3400, "payer": "BLUE CROSS TEST", "reasons": ["WO"]}, "reference": "WO"})


@pytest.mark.parametrize("again,want", [(False, ("done", "repaid_after_takeback")), (True, ("work_now", "fees"))])
def test_the_835_dates_are_compared_across_the_year_end(kind, kstore, ledger, tmp_path, again, want):
    """The takeback's 835 is dated December 30, 2025; the paper repayment is posted January 5, 2026 and the takeback's own
    recoupment late, January 8: done. With Blue Cross's 835 of January 2, 2026 (check 3) recouping $34.00 again, posted
    January 3, before the repayment: that 835 is dated after the takeback, across the year end, so it counts: work now."""
    sv = D(2025, 11, 20)
    _paid_then_taken_at_year_end(kstore)
    rows = [charge(F.link_no(1), svc=sv), pay(F.link_no(1), F.check_no(1), 34.00, svc=sv, posted=D(2025, 12, 3))]
    if again:
        remit(kstore, trace=F.check_no(3), paid_on="2026-01-02",
              claims=[{"pcn": F.claim_id(8), "lines": [ln("99212", 90, 50, [("CO", "45", 40)], svc=sv.isoformat())]}],
              plb=[("WO", f"Q{F.claim_id(1)}/123456789012399", 34.00)])
        rows.append(pay(F.link_no(1), F.check_no(3), -34.00, svc=sv, posted=D(2026, 1, 3)))
    rows += [pay(F.link_no(1), "PAPER-778", 34.00, svc=sv, posted=D(2026, 1, 5)),
             pay(F.link_no(1), F.check_no(2), -34.00, svc=sv, posted=D(2026, 1, 8)),
             charge(F.link_no(99), cpt="99212", patient=3, svc=D(2025, 12, 20), posted=D(2026, 1, 9), status="Payment Pending")]
    load(kstore, ledger, tmp_path, rows)
    st = _state(kind, kstore, "2026-01-10")
    assert (st["work_state"], st["rule"]) == want, (st["rule"], st["state_basis"])


def _loose(check: str) -> str:
    """The same check number keyed with dashes ('880-000-002'): the check match pairs it with its 835 only loosely."""
    return "-".join([check[:3], check[3:6], check[6:]])


@pytest.mark.parametrize("keyed", ["exact", "loose"])
def test_the_takeback_posted_late_under_a_loose_check_number_does_not_cancel_the_repayment(kind, kstore, ledger, tmp_path, keyed):
    """The release review's states-1. The same as the first test, but the biller keys the April 20 835's recoupment as
    '880-000-002'. ema_ledger marks a posting of an 835 (in_835) only for an exact number; the check match (ema_checks)
    pairs this one with the April 20 835 loosely. It is that 835's recoupment all the same, dated April 20: it is the
    takeback the item measures and never cancels the paper repayment. On the money (+34 -34 +34) $34.00 stayed: done."""
    _paid_then_taken(kstore)
    tk_835, = kstore.conn.execute("SELECT transaction_key FROM transactions WHERE trace_number = ?", (F.check_no(2),)).fetchone()
    recoup = F.check_no(2) if keyed == "exact" else _loose(F.check_no(2))
    load(kstore, ledger, tmp_path, [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 34.00),
                                    pay(F.link_no(1), "PAPER-778", 34.00, posted=D(2026, 5, 10)),
                                    pay(F.link_no(1), recoup, -34.00, posted=D(2026, 5, 15)), later(posted=D(2026, 5, 17))])
    assert tuple(kstore.conn.execute("SELECT match, trace_key FROM ema_checks WHERE check_no = ?", (recoup,)).fetchone()) == (keyed, tk_835)
    assert kstore.conn.execute("SELECT SUM(ins_paid) FROM ema_line_payments").fetchone()[0] == 3400
    st = _state(kind, kstore, "2026-05-18")
    assert (st["work_state"], st["rule"]) == ("done", "repaid_after_takeback"), (st["rule"], st["state_basis"])
    assert "$34.00" in st["state_basis"], st["state_basis"]


@pytest.mark.parametrize("keyed", ["exact", "loose"])
def test_a_refund_of_the_repayment_still_counts_beside_a_loosely_keyed_takeback(kind, kstore, ledger, tmp_path, keyed):
    """The guard the other way: the same, and the $34.00 repayment refunded off any 835 (May 20): nothing stayed. Work now,
    however the takeback's own recoupment was keyed."""
    _paid_then_taken(kstore)
    recoup = F.check_no(2) if keyed == "exact" else _loose(F.check_no(2))
    load(kstore, ledger, tmp_path, [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 34.00),
                                    pay(F.link_no(1), "PAPER-778", 34.00, posted=D(2026, 5, 10)),
                                    pay(F.link_no(1), recoup, -34.00, posted=D(2026, 5, 15)),
                                    pay(F.link_no(1), "PAPER-779", -34.00, posted=D(2026, 5, 20)), later(posted=D(2026, 5, 22))])
    st = _state(kind, kstore, "2026-05-23")
    assert (st["work_state"], st["rule"]) == ("work_now", "fees"), (st["rule"], st["state_basis"])


def test_the_first_payment_keyed_loosely_and_posted_late_is_no_repayment(kind, kstore, ledger, tmp_path):
    """The same cause the other way (an item closed with money still owed). Blue Cross's $34.00 of March 28 (check 1) is
    posted late, April 25, keyed '880-000-001'; the April 20 takeback (check 2) is posted on time, April 22. On the money
    (+34 -34) nothing came back, and no paper check was posted. The check match pairs '880-000-001' with the March 28 835
    loosely: it is that 835's payment, never money paid again on a check no 835 carries. Work now."""
    _paid_then_taken(kstore)
    load(kstore, ledger, tmp_path, [charge(F.link_no(1)), pay(F.link_no(1), _loose(F.check_no(1)), 34.00, posted=D(2026, 4, 25)),
                                    pay(F.link_no(1), F.check_no(2), -34.00, posted=D(2026, 4, 22)), later(posted=D(2026, 5, 17))])
    assert tuple(kstore.conn.execute("SELECT match FROM ema_checks WHERE check_no = ?", (_loose(F.check_no(1)),)).fetchone()) == ("loose",)
    assert kstore.conn.execute("SELECT SUM(ins_paid) FROM ema_line_payments").fetchone()[0] == 0
    st = _state(kind, kstore, "2026-05-18")
    assert (st["work_state"], st["rule"]) == ("work_now", "fees"), (st["rule"], st["state_basis"])
