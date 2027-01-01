"""
EMA posts a Medicare Advantage plan's payment under the company's plain name (the past-date reruns of 1 Jan 2027).

The visit is charged to "<company> Medicare Advantage" and the payment is posted under "<company>". Read by the name alone the payment was another payer's,
so the second insurer seemed to have paid, and the $50.00 copay it owed was on no list until it paid three months later. The payment is the plan's own where
its remittance is the one on which the plan answered the visit, and where no other insurer of the patient's has that company's name.

Every row is invented. Each story runs on the server's file store, the compact in-memory store, and that store's image opened again.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tests import ema_fixtures as F
from tests.test_detect_second_payer_more import S, _env, ema_claim, first_payer, late, w  # noqa: F401
from tests.test_ema_wiring import pay
from tests.test_second_payer_read_by_hand import state
from tests.test_the_second_payer_has_only_the_old_answer import OPEN, agrees, none

D = dt.date
TODAY = "2026-07-10"
TRICARE = "TRICARE FOR LIFE"
PLANS = [("UNITEDHEALTHCARE", "UHC Medicare Advantage", "UnitedHealthcare"), ("HUMANA", "Humana Medicare Advantage", "Humana"),
         ("ANTHEM BCBS KENTUCKY", "Anthem Medicare Advantage", "Anthem Blue Cross")]


def answered(w, payer, *, n=8, paid=26, share=50, code="99213"):
    """The plan's remittance: $26 paid and a $50 copay (filing indicator 16: a Medicare Advantage plan)."""
    tk = first_payer(w, n, paid_on="2026-04-01", payer=payer, lines=[(S, code, 84, paid, [("PR", "3", share), ("CO", "45", 84 - paid - share)], {"allowed_cents": (paid + share) * 100})])
    w.conn.execute("UPDATE claims SET claim_filing_indicator = '16' WHERE transaction_key = ?", (tk,))
    w.conn.commit()


def in_ema(plan, name, *more, second=TRICARE, n=8, paid=26, check=None, ends=D(2026, 7, 8)):
    return ema_claim(n, second=second, posted=D(2026, 4, 3), paid=paid, co45=8, amount=84, primary=plan, payer=name, check=check) + list(more) + [late(ends)]


@pytest.mark.parametrize("payer,plan,name", PLANS, ids=["UnitedHealthcare", "Humana", "Anthem"])
def test_the_plans_own_payment_is_no_second_payers(w, payer, plan, name):
    answered(w, payer)
    w.load(in_ema(plan, name))
    w.run(TODAY)
    st = state(w)
    assert st and st[0] == "work_now" and st[2] == 5000, (st, w.snb(), w.wiring())
    agrees(w, 5000)


@pytest.mark.parametrize("payer,plan,name", PLANS, ids=["UnitedHealthcare", "Humana", "Anthem"])
def test_with_no_remittance_of_it_on_file_the_name_is_enough(w, payer, plan, name):
    """EMA alone shows the plan's payment: the company is the plan's, and the patient's other insurer is another company."""
    w.load(in_ema(plan, name))
    w.run(TODAY)
    f, = w.items(OPEN)
    assert (f["signal"], f["shortfall_cents"]) == ("SECONDARY_NOT_BILLED", 5000), (f["signal"], f["shortfall_cents"], w.wiring())
    agrees(w, 5000)


@pytest.mark.parametrize("on_file", [True, False], ids=["its remittance on file", "in EMA alone"])
def test_what_the_second_insurer_paid_still_answers(w, on_file):
    payer, plan, name = PLANS[0]
    if on_file:
        answered(w, payer)
    w.load(in_ema(plan, name, pay(F.link_no(8), "T-77", 50, posted=D(2026, 5, 20), payer=TRICARE, patient=2, primary=plan, secondary=TRICARE)))
    w.run(TODAY)
    none(w)
    agrees(w)


@pytest.mark.parametrize("paid", [50, 10], ids=["all of it", "a part"])
def test_a_second_plan_of_the_same_company_is_told_by_its_remittance(w, paid):
    """EMA lists the company twice: its Medicare Advantage plan, and the plan of a former employer. A payment under the company's name that came on no
    remittance of the first plan's can be the second's, so it stays another payer's money."""
    payer, plan, name = PLANS[0]
    answered(w, payer)
    w.load(ema_claim(8, second=name, posted=D(2026, 4, 3), paid=26, co45=8, amount=84, primary=plan, payer=plan)
           + [pay(F.link_no(8), "U-55", paid, posted=D(2026, 5, 20), payer=name, patient=2, primary=plan, secondary=name), late(D(2026, 7, 8))])
    w.run(TODAY)
    none(w)
    agrees(w)


def test_the_first_plans_own_remittance_tells_where_both_plans_are_one_companys(w):
    """The same two plans, and EMA posted the first one's payment and its contract's part under the company's plain name, which is the second's too. The
    remittance is the first plan's: the second has answered nothing. (The weekly check counts no share between two plans of one company.)"""
    payer, plan, name = PLANS[0]
    answered(w, payer)
    w.load(ema_claim(8, second=name, posted=D(2026, 4, 3), paid=26, co45=8, amount=84, primary=plan, payer=name) + [late(D(2026, 7, 8))])
    w.run(TODAY)
    st = state(w)
    assert st and st[0] == "work_now" and st[2] == 5000, (st, w.snb(), w.wiring())


def test_the_companys_medicaid_plan_is_another_payer(w):
    """A dual plan pays as Medicare, and the same company's Medicaid plan pays the share after it: that is the second payer's money."""
    payer, plan, _name = PLANS[0]
    answered(w, payer)
    w.load(in_ema(plan, plan, pay(F.link_no(8), "M-31", 50, posted=D(2026, 5, 20), payer="UnitedHealthcare Medicaid Community Plan", patient=2, primary=plan, secondary=TRICARE)))
    w.run(TODAY)
    none(w)
