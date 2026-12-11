"""Reviewer probes (invented data only) for denials_writeoffs-2: CO-42 or B6 alone."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import Detector  # noqa: E402
from tests.test_audit_money_rules import WO_POSTED, WO_SVC, _ema_writeoff, _env, audit, gaps, kind, usual  # noqa: E402,F401
from tests.test_audit_review_fixes_denials_writeoffs import TODAY_IN_WINDOW, WHOLE_KEY  # noqa: E402
from tests.test_selfcheck import ema_line, remit  # noqa: E402


def _lines(c):
    return sorted((lst, x["key"], x["category"], x["cents"], x["finding_id"]) for lst in ("gap", "listed", "held")
                  for x in gaps(c, lst=lst))


def _items(c):
    return [tuple(r) for r in c.execute("""SELECT signal, work_state, status, expected_cents, carc, procedure_code FROM findings
                                          WHERE work_state IN ('work_now', 'waiting')""")]


@pytest.mark.parametrize("carc", ["42", "B6"])
def test_status4_claim_with_co42_alone(kind, carc):
    """Cigna denied the claim as a whole (status 4): the 99214 paid $0 with CO-<carc> $200, nothing on the patient."""
    c = kind.conn
    usual(c, code="99214", payer="CIGNA", payer_id="CG001", paid=110, charge=200)
    remit(c, WO_POSTED, "ZZ00T0611C001", [("99214", 200, 0, [("CO", carc, 200)], WO_SVC)], payer="CIGNA", payer_id="CG001",
          status="4")
    kind.reopen()
    audit(kind.conn, TODAY_IN_WINDOW)
    before = _lines(kind.conn)
    Detector(kind.store, "d1", today=TODAY_IN_WINDOW).run()
    kind.reopen()
    c = kind.conn
    items = _items(c)
    audit(c, TODAY_IN_WINDOW)
    after = _lines(c)
    print("BEFORE", before)
    print("ITEMS", items)
    print("AFTER", after)
    assert items and after and all(lst == "listed" for lst, *_r in after), (items, after)


@pytest.mark.parametrize("carc", ["42", "B6"])
def test_priced_refusal_under_co42_or_b6(kind, carc):
    """Cigna priced the visit at $110 (AMT*B6) and refused all $200 under CO-<carc>, nothing on the patient; EMA's posting
    rule wrote the $200 off, its allowed amount $110."""
    c = kind.conn
    usual(c, code="99214", payer="CIGNA", payer_id="CG001", paid=110, charge=200)
    remit(c, WO_POSTED, "ZZ00T0611C001", [("99214", 200, 0, [("CO", carc, 200)], WO_SVC, {"allowed": 110})], payer="CIGNA",
          payer_id="CG001")
    _ema_writeoff(c, 611, written=20000, reasons=(("CO", carc, "other"),), allowed=11000)
    Detector(kind.store, "d1", today=TODAY_IN_WINDOW).run()
    kind.reopen()
    c = kind.conn
    items = _items(c)
    audit(c, TODAY_IN_WINDOW)
    after = _lines(c)
    print("ITEMS", items)
    print("AFTER", after)
    assert [i[0] for i in items] == ["DENIED_OTHER"], items
    assert sum(x[3] for x in after if x[1] == WHOLE_KEY) == 11000 and all(x[0] == "listed" for x in after), (items, after)


def test_ema_only_co42_part_written_off_with_patient_balance_and_no_allowed(kind):
    """EMA only: CO-42 $140 written off, $60 open (balance), EMA posted no allowed amount and no PR row."""
    c = kind.conn
    usual(c, code="99214", payer="CIGNA", payer_id="CG001", paid=110, charge=200)
    ema_line(c, 611, svc=WO_SVC, cpt="99214", bill="ZZ00T0611", payer_group="Cigna", payer_kind="commercial", charges=20000,
             ins_charges=20000, ins_paid=0, noncontractual=14000, nonroutine=14000, balance=6000, allowed=0,
             denial_first_posted=WO_POSTED, first_charge_posted=WO_SVC, status_class="paid")
    c.execute("""INSERT INTO ema_line_reasons (link, svc, cpt, grp, code, reason_class, payer, contractual, noncontractual,
                 rows, first_posted, last_posted) VALUES (611, ?, '99214', 'CO', '42', 'other', 'CIGNA', 0, 14000, 1, ?, ?)""",
              (WO_SVC, WO_POSTED, WO_POSTED))
    c.commit()
    Detector(kind.store, "d1", today=TODAY_IN_WINDOW).run()
    kind.reopen()
    c = kind.conn
    items = _items(c)
    audit(c, TODAY_IN_WINDOW)
    after = _lines(c)
    print("ITEMS", items)
    print("AFTER", after)
