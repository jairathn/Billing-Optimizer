"""
Scratch (never committed): the reviewer's cases for the never-answered group (NA2, NA3, NA6), each asserting the behaviour
the review asks for. At head f5c496c every test here fails; with the fixes the review describes they pass. Copy under tests/
to run (it imports the builder's helpers from tests/test_audit_unanswered_more.py). Invented data only.
"""
from __future__ import annotations

import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests import ema_fixtures as F  # noqa: E402
from tests import test_ema_wiring as wiring  # noqa: E402
from tests.test_audit_money_rules import _env, audit, kind, usual  # noqa: E402,F401
from tests.test_audit_unanswered_more import (BCT, claim_items, last_day, line, observe, open_line, other_activity,  # noqa: E402,F401
                                              production, usual_835, w, where)
from tests.test_selfcheck import ema_line  # noqa: E402

D = dt.date


# ------------------------------------------------------------------------------------------ NA2 (7574823): the plan's limit
def test_review_NA2_an_anthem_kentucky_medicaid_plan_keeps_its_365_days(kind):
    """EMA names the plan Anthem Kentucky Medicaid (365 days from the service) and the payer Anthem Medicaid (the generic 90
    days). Charged on day 105, the claim is still inside Kentucky's limit on Jun 25, 2026: a gap, never past its window.
    Before 7574823 the audit read the plan (a gap to 2027-05-10); at head it is past its window on 2026-04-05."""
    c = kind.conn
    ky = dict(payer_group="Anthem / BCBS", payer_kind="medicaid", primary_payer="ANTHEM MEDICAID", plan="ANTHEM KENTUCKY MEDICAID")
    usual(c, "99213", payer="BLUE CROSS TEST", payer_id="BC001", start=7000)
    ema_line(c, 901, svc="2026-01-05", cpt="99213", bill="ZZ00T0901", first_charge_posted="2026-04-20", **ky)
    kind.reopen()
    audit(kind.conn, "2026-06-25")
    got = where(kind.conn, "ZZ00T0901|2026-01-05|99213")
    assert got[0] == "gap" and got[1] > "2027-01-05", got


# ------------------------------------------------------------------------------------ NA2 (7574823): whose status is rejected
@pytest.mark.parametrize("prod_status,ar_status,want", [("Rejected", "Payment Pending", "listed"),
                                                        ("Payment Pending", "Rejected", "past_window")])
def test_review_NA2_the_claims_newest_status_dates_its_line_as_detection_does(w, prod_status, ar_status, want):
    """Blue Cross claim 337 (service Jan 5, 2026, charged Jan 7): Production's line says one status, the A/R of the same day
    the other. G8 and C3f read the claim's newest status (the A/R first on a tie). Production 'Rejected', A/R 'Payment
    Pending': G8 lists NO_ANSWER to 2028-04-05, so the line is listed (head: past its window on 2026-04-05). Production
    'Payment Pending', A/R 'Rejected': REJECTED_PRE_PAYER expired on 2026-04-05, so the line is past its window (head: a gap
    to 2028-04-05)."""
    usual_835(w.s, "99213", 80, 150, base=1500)
    lk = F.link_no(337)
    rows = [wiring.charge(lk, cpt="99213", amount=150, svc=D(2026, 1, 5), posted=D(2026, 1, 7), status=prod_status)]
    ar = [F.ar_row(claim=F.claim_id(337), link=lk, status=ar_status, current=150, aging=D(2026, 6, 1), svc=D(2026, 1, 5))]
    w.load(rows + other_activity(D(2026, 6, 1), base=1510), ar)
    w.run("2026-06-10")
    o = observe(w, "2026-06-10")
    ln = line(o, "ZZ00T0337|2026-01-05|99213")
    its = [x for x in o["items"] if x["ema_link"] == lk or (x["pcn"] or "").startswith("ZZ00T0337")]
    assert len(its) == 1 and ln["list"] == want and ln["deadline"] == last_day(its[0]), (ln, its)


# --------------------------------------------------------------------------------- NA3 (7bf4028): a rejected claim never waits
def test_review_NA3_a_claim_ema_shows_rejected_never_waits_for_an_answer(kind):
    """Charged May 30, 2026 and rejected before the payer (nothing to wait for; detection lists a rejected claim at once).
    On Jun 10 no item lists it: a gap dated by the limit, never counted apart as not yet due (head: waiting_n 1)."""
    c = kind.conn
    key = open_line(c, 905, "2026-05-28", "2026-05-30", BCT, status_class="rejected", start=7200)
    production(c, "2026-06-09")
    kind.reopen()
    a = audit(kind.conn, "2026-06-10")
    assert where(kind.conn, key)[:2] == ("gap", "2026-08-26")
    assert a["rows"]["never_answered"]["waiting_n"] == 0


# ------------------------------------------------------------------- NA6 (032c6f7): a denial EMA alone shows on the other claim
@pytest.mark.parametrize("how", ["reason", "writeoff"])
def test_review_NA6_a_visit_denied_in_ema_on_one_claim_leaves_its_other_claim_listed(w, how):
    """Blue Cross denied the visit on EMA claim 361 in EMA only (a $0 row under its check and a CO-50 reason row; with
    'writeoff' the $150 written off too), no 835 on file; EMA claim 362 (same patient, day, code and charge) went out later
    and was never answered. G8 lists 362 (nothing was paid on 361, no 835 names the visit): the audit's line is listed by
    that item, never counted apart as a copy (head: copy_n 1, $150 'not money to recover', no line for 362)."""
    svc = D(2026, 3, 2)
    a, b = F.link_no(361), F.link_no(362)
    usual_835(w.s, "99213", 80, 150, base=1400)
    rows = [wiring.charge(a, cpt="99213", amount=150, svc=svc, posted=D(2026, 3, 4), status="Denied"),
            wiring.pay(a, F.check_no(361), 0, cpt="99213", svc=svc, posted=D(2026, 3, 31), reason="CO-50", status="Denied"),
            wiring.adj(a, "CO-50", 150 if how == "writeoff" else 0, cpt="99213", svc=svc, posted=D(2026, 3, 31), status="Denied"),
            wiring.charge(b, cpt="99213", amount=150, svc=svc, posted=D(2026, 4, 2), status="Payment Pending")]
    rows += other_activity(D(2026, 6, 1), base=1410)
    ar = [F.ar_row(claim=F.claim_id(n), link=lk, status=st, current=150, aging=D(2026, 6, 1), svc=svc)
          for n, lk, st in ((361, a, "Denied"), (362, b, "Payment Pending"))]
    w.load(rows, ar)
    w.run("2026-06-10")
    o = observe(w, "2026-06-10")
    na = [x for x in claim_items(o) if x["ema_link"] == b]
    assert [(x["signal"], x["work_state"]) for x in na] == [("NO_ANSWER", "work_now")], na
    ln = line(o, "ZZ00T0362|2026-03-02|99213")
    assert ln is not None and (ln["list"], ln["finding_id"]) == ("listed", na[0]["finding_id"]), ln
    assert o["row"]["copy_n"] == 0
