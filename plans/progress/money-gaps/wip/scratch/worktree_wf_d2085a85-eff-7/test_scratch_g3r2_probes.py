"""Review probes for the second-payer round (scratch, never committed). Invented data only."""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import ema_reports as er, selfcheck as sc
from tests import ema_fixtures as F
from tests import test_ema_wiring as WR
from tests.test_audit_second_payer_more import (  # noqa: F401
    EMPTY, K8, LINE8, S, SUP, TODAY, _env, ar, cents_of, ema, ema_claim, ema_med, ema_medicare, first, first_payer, kind,
    late, lines, medicare_crossed, one, other_items, w, wiring)

D = dt.date
P = F.PAYERS


# P1: a payer that counts from the remittance (Ambetter); the first payer's newest own payment on the service left no
# share (a second line of the code paid on Apr 20, no PR): detection dates its item from the share's remittance (Apr 1)
def test_P1_newest_own_payment_without_share_cob_remit(w):
    first_payer(w, 8)                                   # Apr 1: $90 paid, PR-2 $30
    first_payer(w, 8, paid_on="2026-04-20", trace=F.check_no(400),
                lines_=[(S, "99213", 150, 150, [], {"allowed_cents": 15000})])   # Apr 20: a second line, paid whole
    rows = ema_claim(8, second="AMBETTER TEST PLAN") + [
        WR.charge(F.link_no(8), cpt="99213", amount=150, svc=D(2026, 3, 2), patient=2, secondary="AMBETTER TEST PLAN",
                  primary=P["bcbs"]),
        WR.pay(F.link_no(8), F.check_no(400), 150, cpt="99213", svc=D(2026, 3, 2), posted=D(2026, 4, 22), payer=P["bcbs"],
               patient=2, secondary="AMBETTER TEST PLAN", primary=P["bcbs"])]
    w.load(rows + [late(D(2026, 10, 8))], [ar(8, second="AMBETTER TEST PLAN")])
    w.run("2026-10-10")
    snb = w.snb()
    got, _ = w.audit("2026-10-10")
    print("SNB", snb)
    print("AUDIT", got, w.deadlines())
    assert snb and snb[0][5:] == ("2026-06-30", "2026-09-28"), snb
    # detection's item is expired on Oct 10; the audit dates the line from Apr 20 (Oct 17) and counts it in window
    assert w.deadlines() == ["2026-10-17"], w.deadlines()
    assert got["gap"], got


# P3: Medicare crossed the claim over; a supplement whose name the payer rules do not know (kind 'other') paid the
# share with claim status 1 and filing indicator MB, on a check EMA never posted; EMA spells the supplement otherwise
def test_P3_unknown_supplement_with_MB_read_as_medicare_by_the_bridge(kind):
    c = kind.conn
    first(c, 10, payer="MEDICARE TEST REGION", payer_id="MR001", cfi="MB", status="19", paid=72,
          adjs=[("CO", "45", 60), ("PR", "2", 18)])
    first(c, 10, payer="ACME SENIOR CARE TEST", payer_id="AS001", cfi="MB", status="1", paid=18, paid_on="2026-04-20",
          adjs=[("OA", "23", 132)])
    ema(c, 10, second="ACME SENIOR", group="Medicare (other)", kind_="medicare", primary="MEDICARE TEST REGION", ins_paid=7200,
        balance=1800)
    kind.reopen()
    print(sc._group_kind("ACME SENIOR CARE TEST", "MB"))
    got = lines(kind.conn, "2026-06-10")
    print("AUDIT", got)
    assert cents_of(got) == [], got


# P4: a crossover with no carrier named (status 19 alone): both sides wait 45 days, then the open balance is listed
def test_P4_status_19_with_no_carrier_named(w):
    medicare_crossed(w, 10, carrier=None)
    w.load(ema_medicare(10) + [late(D(2026, 5, 13))], [ar(10, second=SUP, current=18, primary=P["medicare"])])
    w.run("2026-05-15")
    got, _ = w.audit("2026-05-15")
    assert w.snb() == [] and got == EMPTY, (w.snb(), got)
    w.load([late(D(2026, 5, 15))])
    w.run("2026-05-17")
    got, _ = w.audit("2026-05-17")
    assert [x[:2] for x in w.snb()] == [("work_now", "open")], w.snb()
    assert got["gap"] == [] and [x[:4] for x in got["listed"]] == [
        ("2026-03-02|99213", "open_balance_in_window", "crossover_no_answer", 1800)], got


# P5: Passport's Medicare Advantage plan named as the second payer: both sides now read it as Medicaid
@pytest.mark.parametrize("name", ["PASSPORT ADVANTAGE TEST", "TEST MEDICARE MEDICAID PLAN"])
def test_P5_medicare_named_plans_read_as_medicaid(kind, name):
    print(name, er.payer_group_of(kind.conn, name), er.medicaid_payer(kind.conn, name))
    from remitwatch import codes
    print("names_medicaid_plan", codes.names_medicaid_plan(name))
    assert er.medicaid_payer(kind.conn, name) is True


# P6: the patient paid the whole share, on a crossover, with 209 money as well: the 209 money stays
def test_P6_patient_paid_share_with_209_on_a_crossover(kind):
    c = kind.conn
    first(c, 10, payer="MEDICARE TEST REGION", payer_id="MR001", cfi="MB", status="19", paid=72, charge=180,
          adjs=[("CO", "45", 60), ("PR", "2", 18), ("CO", "209", 30)])
    ema(c, 10, second=SUP, group="Medicare (other)", kind_="medicare", primary="MEDICARE TEST REGION", ins_paid=7200,
        balance=3000, pat=1800, charges=18000, ins_charges=18000)
    kind.reopen()
    got = lines(kind.conn, "2026-05-25")
    print("AUDIT", got)
    assert cents_of(got) == [3000], got
