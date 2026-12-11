"""Review finding on SB1 (scratch, never committed; invented data only): the day a second payer's limit counts from, for a
payer that counts from the first payer's remittance, is the remittance that left the share, as detection dates its item
(its candidate: the newest own payment with more than $1 of share), never a later payment of the first payer's that left
none."""
from __future__ import annotations

import datetime as dt

from tests import ema_fixtures as F
from tests import test_ema_wiring as WR
from tests.test_audit_second_payer_more import (  # noqa: F401
    EMPTY, LINE8, S, _env, ar, ema, ema_claim, first, first_payer, kind, late, lines, one, w)

D = dt.date
P = F.PAYERS
K8 = "ZZ00T0008|2026-03-02|99213"


def test_P1_the_share_is_dated_by_the_remittance_that_left_it_on_both_sides(w):
    """Blue Cross paid the 99213 on April 1 and left $30 coinsurance; it paid a second 99213 line of the same visit in full
    on April 20 (no share). Ambetter counts 180 days from the first payer's remittance: detection dates its item from
    April 1 (September 28) and it is expired on October 10; the audit counts the line past its window with it, never a
    gap held as expired dated from April 20 (October 17)."""
    first_payer(w, 8)
    first_payer(w, 8, paid_on="2026-04-20", trace=F.check_no(400), lines_=[(S, "99213", 150, 150, [], {"allowed_cents": 15000})])
    kk = dict(patient=2, secondary="AMBETTER TEST PLAN", primary=P["bcbs"])
    rows = ema_claim(8, second="AMBETTER TEST PLAN") + [
        WR.charge(F.link_no(8), cpt="99213", amount=150, svc=D(2026, 3, 2), **kk),
        WR.pay(F.link_no(8), F.check_no(400), 150, cpt="99213", svc=D(2026, 3, 2), posted=D(2026, 4, 22), payer=P["bcbs"], **kk)]
    w.load(rows + [late(D(2026, 10, 8))], [ar(8, second="AMBETTER TEST PLAN")])
    w.run("2026-10-10")
    assert w.snb() == [("expired", "expired", "open", 0, 3000, "2026-06-30", "2026-09-28")], w.snb()
    got, _ = w.audit("2026-10-10")
    assert got == {**EMPTY, "past_window": [LINE8 + (("expired", "expired", "SECONDARY_NOT_BILLED"),)]}, got
    assert w.deadlines() == ["2026-09-28"]


def test_P1_the_audits_own_rule_dates_the_share_by_its_remittance(kind):
    """The audit's rule alone: the share left on April 1, a second line of the code paid in full on April 20; Ambetter's
    day is September 28 (from April 1), on the table until then and past its window after."""
    c = kind.conn
    first(c, 8)
    first(c, 8, paid_on="2026-04-20", paid=150, adjs=[])
    ema(c, 8, second="AMBETTER TEST PLAN", ins_paid=24000, balance=3000, charges=30000, ins_charges=30000)
    kind.reopen()
    assert lines(kind.conn, "2026-09-28") == one(K8, "gap", 3000, "2026-09-28")
    assert lines(kind.conn, "2026-10-10") == one(K8, "past_window", 3000, "2026-09-28")


def test_P1_guard_a_share_its_payer_took_back_and_paid_again_as_209_money_is_dated_by_the_new_payment(kind):
    """The first payer paid on April 1 and left $30 coinsurance, then reversed it on April 20 and paid again with the $30
    on OA-209 (no share left): the 209 money is dated by the April 20 payment, never by the payment it took back."""
    c = kind.conn
    first(c, 8)
    first(c, 8, paid_on="2026-04-20", status="22", paid=-90, charge=-150, adjs=[("CO", "45", -30), ("PR", "2", -30)])
    first(c, 8, paid_on="2026-04-20", adjs=[("CO", "45", 30), ("OA", "209", 30)])
    ema(c, 8, second="AMBETTER TEST PLAN")
    kind.reopen()
    assert lines(kind.conn, "2026-10-10") == one(K8, "gap", 3000, "2026-10-17", reason="209_to_second_payer") \
        or lines(kind.conn, "2026-10-10") == one(K8, "gap", 3000, "2026-10-17")
