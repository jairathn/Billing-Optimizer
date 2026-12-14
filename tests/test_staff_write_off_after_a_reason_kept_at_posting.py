"""
A person's write-off is read as theirs though EMA kept the payer's reason, with no money, on the remittance's posting.

The judge's reads of 11 Dec 2026: Medicare denied a visit billed with modifiers 24 and 25 as bundled (CO-97 with M80).
EMA posted that remittance with the reason on the line and no money for it. Months later, inside the redetermination
window, a person wrote the line off in EMA with the same reason, on a day no remittance was posted, and the line closed.
The item stayed on Work now as "follow up": an EMA claim action on the whole claim, first seen on the first Production
report long after every window closed, read as work still at the payer. A person had decided it: the write-off is theirs.

guard A's staff_writeoff dated a write-off by the first posting of its reason, and that first posting was the
remittance's own, which carried no money. Now the day the reason's money was posted dates it (the line's first denial
money, ema_lines.denial_first_posted), when that reason is the line's only one with money and no remittance was posted on
the line between the reason's first posting and its last. Where the money came with a later remittance's posting, it is
EMA's posting of that answer, never a person's decision. Invented data only (the builders of tests/test_states.py and
tests/test_guard_a_settled.py), on the server's file store and on the compact image the serverless site builds.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import settled, states
from tests import ema_fixtures as F
from tests.test_ema_checks import adj
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import D, P, charge, item, later, ledger, line_key, ln, load, pay, remit  # noqa: F401

MEDICARE, MCARE = "KY MEDICARE TEST", "Medicare KY (CGS J15)"
VISIT = D(2025, 2, 10)


def dd(n: int) -> str:
    return (VISIT + dt.timedelta(days=n)).isoformat()


def _others(zero_row: bool, whole: bool = False) -> list:
    """BATCH_PATIENTS other patients' visits Medicare denied the same way on the same remittance, each posted in EMA as the
    item's was (the reason kept with no money when zero_row, the routine part taken off) and written off with CO-97 the
    same Jun 20: EMA's bulk posting of that reason, nobody's decision on any one line. whole: nothing taken off at posting,
    and each line's whole charge written off that day (a person's clean-up of unpaid denied lines, bulk_days' sweep)."""
    mc = P["medicare"]
    rows = []
    for i in range(1, settled.BATCH_PATIENTS + 1):
        lk, svc, dob = F.link_no(20 + i), VISIT + dt.timedelta(days=i), D(1951, 2, i + 1)
        who = dict(patient=i % 4, dob=dob, svc=svc, cpt="99213", payer=mc)
        rows += [charge(lk, amount=128, primary=mc, **who),
                 pay(lk, F.check_no(1), 0, posted=D(2025, 3, 17), **who, **({"reason": "CO-97"} if zero_row else {})),
                 adj(lk, "CO-97", 128 if whole else 62.15, posted=D(2025, 6, 20), status="Resolved/Other", contractual=True, **who)]
        if not whole:
            rows.append(adj(lk, "CO-45", 65.85, posted=D(2025, 3, 17), contractual=True, check=F.check_no(1), **who))
    return rows


def _world(s, ledger, tmp_path, *, zero_row: bool = True, again_on: D | None = None, bulk: bool = False,
           sweep: bool = False) -> None:
    """Medicare's $0 answer of Mar 14 (CO-97, M80) of 99213 billed 24 and 25, posted in EMA Mar 17 with the routine part
    taken off; the rest written off with CO-97 on Jun 20, a day no remittance was posted (or, with again_on, with a later
    remittance's posting). EMA's claim action on the whole claim, first seen on the only Production report, of Jan 6.
    bulk: other patients' lines written off the same way the same day (_others); sweep: their whole charges written off."""
    ans = dd(32)
    tk = remit(s, trace=F.check_no(1), paid_on=ans, payer=MEDICARE,
               claims=[{"pcn": F.claim_id(1), "cfi": "MB", "received": dd(4),
                        "lines": [ln("99213", 128, 0, [("CO", "97", 128)], svc=VISIT.isoformat(), lcn="1", rmk=["M80"], mods="24,25")]}])
    item(s, signal="EM_BUNDLED_MOD25", category="bundling", carc="97", rarc="M80", actionable="appeal", procedure_code="99213",
         billed_code="99213", modifiers="24,25", charge_cents=12800, expected_cents=6215, shortfall_cents=6215, payment_date=ans,
         service_date=VISIT.isoformat(), payer_name=MEDICARE, payer_group=MCARE, payer_kind="medicare", appeal_deadline=dd(157),
         deadline_basis="Medicare redetermination: 120 days from the initial determination",
         line_key=line_key(s, tk), claim_key=f"{tk}-0", transaction_key=tk)
    mc = P["medicare"]
    wo = {"posted": again_on, "check": F.check_no(2)} if again_on else {"posted": D(2025, 6, 20)}
    rows = [charge(F.link_no(1), cpt="99213", amount=128, svc=VISIT, primary=mc, payer=mc, action="Resubmitted Initial Appeal Portal"),
            pay(F.link_no(1), F.check_no(1), 0, cpt="99213", svc=VISIT, posted=D(2025, 3, 17), payer=mc,
                **({"reason": "CO-97"} if zero_row else {})),
            adj(F.link_no(1), "CO-45", 65.85, cpt="99213", svc=VISIT, posted=D(2025, 3, 17), payer=mc, contractual=True,
                check=F.check_no(1)),
            adj(F.link_no(1), "CO-97", 62.15, cpt="99213", svc=VISIT, payer=mc, status="Resolved/Other", contractual=True, **wo),
            later(posted=D(2026, 1, 6))]
    if again_on:
        rows.insert(2, pay(F.link_no(1), F.check_no(2), 0, cpt="99213", svc=VISIT, posted=again_on, payer=mc, reason="CO-97"))
    load(s, ledger, tmp_path, rows + (_others(zero_row, whole=sweep) if bulk or sweep else []))


def _state(s) -> dict:
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    return states.state_of(s.conn, f, today=dd(335))


def test_a_write_off_after_the_reason_was_kept_with_no_money_at_posting_is_the_persons(store, ledger, tmp_path):
    _world(store, ledger, tmp_path)
    x = _state(store)
    assert (x["work_state"], x["rule"]) == ("accepted", "staff_writeoff"), (x["rule"], x["state_basis"])
    assert "Jun 20, 2025" in x["state_basis"] and "$62.15" in x["state_basis"], x["state_basis"]
    wo = next(r for r in x["evidence"] if r["kind"] == "write_off")
    assert wo["date"] == "2025-06-20", wo


def test_the_same_write_off_with_no_reason_kept_at_posting_was_already_the_persons(store, ledger, tmp_path):
    _world(store, ledger, tmp_path, zero_row=False)
    x = _state(store)
    assert (x["work_state"], x["rule"]) == ("accepted", "staff_writeoff"), (x["rule"], x["state_basis"])


def test_money_posted_with_a_later_remittance_is_that_answers_posting_and_stays_listed(store, ledger, tmp_path):
    """The reason kept with no money on the first remittance's posting, then its money posted with a later remittance's
    check: EMA's posting of that answer, nobody's decision. The item stays the billers' work."""
    _world(store, ledger, tmp_path, again_on=D(2025, 6, 20))
    x = _state(store)
    assert x["rule"] != "staff_writeoff", x["state_basis"]
    assert x["work_state"] == "work_now", (x["rule"], x["state_basis"])


@pytest.mark.parametrize("zero_row", [True, False], ids=["reason_kept_at_posting", "money_on_its_first_posting"])
def test_a_bulk_write_off_on_the_money_day_is_nobodys_decision_however_the_reason_was_posted(store, ledger, tmp_path, zero_row):
    """The review of 11 Dec 2026 (H3): the same write-off posted the same day on many patients' lines is EMA's bulk posting
    (settled.bulk_days), nobody's decision. bulk_days grouped a reason by its first posting, which for a reason EMA kept with
    no money is the remittance's own day (left out: a payment was posted then), so the bulk day was never seen there and each
    line read as a person's write-off. It now groups such a reason by the day its money was posted, as staff_writeoff dates it
    (settled._money_day): either way the day is a bulk posting and the item stays the billers' work."""
    _world(store, ledger, tmp_path, zero_row=zero_row, bulk=True)
    assert ("2025-06-20", "CO", "97") in settled.batch_days(store.conn)
    x = _state(store)
    assert x["rule"] != "staff_writeoff", x["state_basis"]
    assert x["work_state"] == "work_now", (x["rule"], x["state_basis"])


def test_a_persons_clean_up_on_the_money_day_is_read_as_that_persons_decision(store, ledger, tmp_path):
    """The same day's write-offs of whole charges of unpaid denied lines, each reason kept with no money at its remittance's
    posting: a person's clean-up (bulk_days' sweep), read on the money day as well, so the item is that person's decision
    with the day's count as its proof."""
    _world(store, ledger, tmp_path, sweep=True)
    batch, sweeps = settled.bulk_days(store.conn)
    assert ("2025-06-20", "CO", "97") in sweeps and ("2025-06-20", "CO", "97") not in batch, (batch, sweeps)
    x = _state(store)
    assert (x["work_state"], x["rule"]) == ("accepted", "staff_writeoff"), (x["rule"], x["state_basis"])
    assert "in a clean-up of 11 patients' lines the same day" in x["state_basis"], x["state_basis"]
    assert any(r["kind"] == "sweep" for r in x["evidence"]), x["evidence"]
