"""
The self-audit's rule for a second payer's denial in its 835 (selfcheck._second_denials) when the second payer is Medicaid
(the release review's audit-2).

Medicaid as the second payer pays the share the first payer left only up to its own rate (the answer key's R3). The
write-off rule reads it so (selfcheck._cov_auto_writeoffs, AW8 (ii)), and detection's C5 lists none of these denials
(second_payer_medicaid). The 835 rule valued Medicaid's denial at the whole share the first payer left, whatever Medicaid's
rate: a first payer that paid $90 on a visit Medicaid pays $50 for left $30 that Medicaid owes nothing of, and the audit
showed it as $30 on the table, a gap no item can hold. The two audit rules gave the same money two answers, by whether EMA
wrote it off or the 835 showed it. It now counts as the write-off rule does: Medicaid's usual payment less what came in, and
with no Medicaid rate on file for the code, counted apart with its charge.

Every claim, payer and amount is invented (tests/test_selfcheck.py's builders); each test runs on the server's file store,
the compact in-memory store and a serialized store image (the kind fixture).
"""
from __future__ import annotations

import pytest

from tests.test_audit_money_rules import AFTER, SVC2, _denied_lines, _env, audit, kind, usual  # noqa: F401
from tests.test_selfcheck import ema_line, payment, remit

KYM = dict(payer="KENTUCKY MEDICAID", payer_id="KYM01")


def _medicaid_second_world(c, medicaid_rate: float | None) -> None:
    """Bill 961's 99213: the primary (Testcare) paid $90 on Sep 1, leaving $30 coinsurance (PR-2) for the second payer on
    file, Kentucky Medicaid, which answered on Sep 20 with nothing paid (CO-16, information missing, on the $30; OA-23 on
    the primary's part). EMA posted the $90 and holds $30 open. medicaid_rate: Medicaid's usual payment for the code (its
    own paid lines), or None for no Medicaid line of the code on file."""
    usual(c)
    if medicaid_rate is not None:
        usual(c, paid=medicaid_rate, start=500, **KYM)
    remit(c, "2026-09-01", "ZZ00T0961C001", [("99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], SVC2)], method="NON")
    remit(c, "2026-09-20", "ZZ00T0961C001", [("99213", 150, 0, [("OA", "23", 120), ("CO", "16", 30)], SVC2)], status="2",
          cfi="MC", method="NON", **KYM)
    ema_line(c, 961, svc=SVC2, cpt="99213", bill="ZZ00T0961", secondary_payer="KENTUCKY MEDICAID", ins_paid=9000, balance=3000,
             last_ins_paid="2026-09-05", status_class="pending", first_charge_posted="2026-08-21")
    payment(c, 961, "2026-09-05", 9000, svc=SVC2, cpt="99213", in_835=1)


@pytest.mark.parametrize("rate,cents", [(50, 0), (105, 1500), (150, 3000)], ids=["below_what_came_in", "above_it", "above_the_share"])
def test_medicaids_denial_as_the_second_payer_counts_up_to_its_rate(kind, rate, cents):
    """Medicaid's usual payment $50, under the $90 the first payer paid: Medicaid owes nothing, no line. $105: it owes $15
    of the $30 share. $150: the whole $30 share (never more than the share). The line is the second payer's own
    (second_payer_denied, in the denials' row), never the first payer's denial."""
    c = kind.conn
    _medicaid_second_world(c, rate)
    kind.reopen()
    a = audit(kind.conn, AFTER)
    lines = _denied_lines(kind.conn)
    assert a["totals"]["on_table_cents"] == cents, (a["totals"]["on_table_cents"], lines)
    assert lines == ([("ZZ00T0961|2026-08-20|99213", "second_payer_denied", cents)] if cents else []), lines
    d = a["rows"]["denials"]
    assert (d.get("gap_cents") or 0, d.get("medicaid_second_n") or 0) == (cents, 0), d


def test_with_no_medicaid_rate_on_file_the_denial_is_counted_apart_with_its_charge(kind):
    """No Medicaid line of the code on file: what Medicaid owes is not known. The line is counted apart in the denials' row
    with its charge, never a gap sized by a guess and never dropped, as the write-off rule counts it."""
    c = kind.conn
    _medicaid_second_world(c, None)
    kind.reopen()
    a = audit(kind.conn, AFTER)
    assert a["totals"]["on_table_cents"] == 0 and _denied_lines(kind.conn) == [], _denied_lines(kind.conn)
    d = a["rows"]["denials"]
    assert (d.get("medicaid_second_n"), d.get("medicaid_second_charge_cents")) == (1, 15000), d
