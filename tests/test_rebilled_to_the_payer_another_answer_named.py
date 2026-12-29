"""
A denial sent again to another Medicare contractor, answered there as another payer's to pay first, and moved by the
practice to that payer, waits on that payer.

The judge's reads of 11 Dec 2026: one Medicare contractor returned a visit's lines as unprocessable, CO-16 with MA114
(where the services were furnished) and MA130 (send a new claim). A week later the practice sent the same lines as a
new claim to the other Medicare contractor, whose jurisdiction it was. That contractor answered "processed as secondary",
PR-22 on every line: another payer pays first. EMA then moved the visit to a new claim with Blue Cross primary and
Medicare secondary, Payment Pending. The items stayed on Work now as "Read EMA's billing note first", though the work
was done and the money waited on Blue Cross. A denial whose own answer says another payer pays first, answered by such a
new claim, already waits on that payer (#706 a, settled.new_claim_pending_in_ema); now the same payer's later answer of
the service counts as that answer too: traditional Medicare is one payer across its contractors, as the 835s of the
bill show. The item waits on Blue Cross for its usual answer time, its words name the answer that said so, and it comes
back as a follow-up with Blue Cross if nothing comes.

Controls keep their states: the later answer paid or named no other payer; it came before the denial; no new claim to
another payer is on EMA's A/R. Invented data only (the builders of tests/test_states.py and tests/test_706_worked_rules.py),
on the server's store file and the compact image the serverless site builds.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import states
from tests import ema_fixtures as F
from tests.test_706_worked_rules import after, d, dd, new_claim, other_row, st, wait_on
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import P, _env, charge, item, later, ledger, line_key, ln, load, remit  # noqa: F401

MA130 = ("Medicare Part B: a claim returned as unprocessable (MA130) is fixed by sending a new claim within 1 calendar year of the "
         "date of service (42 CFR 424.44)")
NOTE = "Test note: fixture claim reviewed"


def _denied(s) -> None:
    """Medicare KY's answer of day 15: 17000 returned CO-16 with MA114 and MA130; the item the detection run raises."""
    tk = remit(s, trace=F.check_no(1), paid_on=d(15), payer="KY MEDICARE TEST", claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": d(3),
         "lines": [ln("17000", 165, 0, [("CO", "16", 165)], lcn="1", rmk=["MA114", "MA130"])]}])
    item(s, signal="DENIED_MISSING_INFO", category="denial", severity="medium", actionable="correct_and_resubmit", carc="16",
         rarc="MA114,MA130", procedure_code="17000", billed_code="17000", charge_cents=16500, expected_cents=9375,
         shortfall_cents=9375, payer_name="KY MEDICARE TEST", payer_group="Medicare KY (CGS J15)", payer_kind="medicare",
         payment_date=d(15), appeal_deadline="2027-03-02", deadline_basis=MA130, ema_link=F.link_no(1),
         line_key=line_key(s, tk), claim_key=f"{tk}-0", transaction_key=tk, title="Denied: information missing")


def _answered(s, *, day: int = 28, adj=(("PR", "22", 165),), paid: float = 0, status: str = "2") -> None:
    """Medicare IN's answer of the new claim (C002) on `day`: processed as secondary, PR-22 (another payer pays first)."""
    remit(s, trace=F.check_no(2), paid_on=d(day), payer="IN MEDICARE TEST", claims=[
        {"pcn": F.claim_id(1, sub=2), "cfi": "MB", "status": status, "received": d(day - 6),
         "lines": [ln("17000", 165, paid, list(adj), lcn="1")]}])


def _moved_to_blue_cross(s, ledger, tmp_path, on=dd(51)) -> None:
    """EMA's first A/R on file, of day 51 (or its next, of day `on`): the service on a new claim (C003), Blue Cross primary and Medicare
    secondary, Payment Pending, with a billing note of its own date unknown."""
    load(s, ledger, tmp_path, [charge(F.link_no(1), cpt="17000", amount=165, primary=P["medicare"]), later(posted=on)],
         ar_rows=[new_claim(sub=3, aging=on, primary=P["bcbs"], secondary=P["medicare"], cpt="17000", balance=165.0, note=NOTE),
                  other_row(on)])


def test_the_same_payers_later_answer_naming_another_payer_holds_the_new_claim_wait(store, ledger, tmp_path):
    _denied(store)
    _answered(store)
    _moved_to_blue_cross(store, ledger, tmp_path)
    x = st(store, d(57))
    follow = after(d(51), wait_on(store, "Anthem / BCBS"))
    assert (x["work_state"], x["rule"], x["follow_up_on"]) == ("waiting", "new_claim_pending_in_ema", follow), (x["rule"], x["state_basis"])
    assert x["route"] == "wait" and x["appeal_block"] == "waiting", (x["route"], x["appeal_block"])
    basis = x["state_basis"]
    # the words name the answer that said another payer pays first, never the first contractor's CO-16 as if it had
    assert "Medicare IN (WPS J8)" in basis and "PR-22" in basis and "Anthem / BCBS" in basis, basis
    assert "Medicare KY (CGS J15) said another payer" not in basis, basis
    assert "Payment Pending" in basis, basis
    # nothing from Blue Cross by then, on EMA's next reports (remitwatch.silence): a follow-up with Blue Cross, never an appeal to Medicare
    assert st(store, after(follow, 1))["rule"] == "cant_check_files_end"
    _moved_to_blue_cross(store, ledger, tmp_path, on=dt.date.fromisoformat(follow))
    y = st(store, after(follow, 1))
    assert (y["work_state"], y["rule"]) == ("work_now", "follow_up_due") and "Anthem / BCBS" in y["state_basis"], (y["rule"], y["state_basis"])


@pytest.mark.parametrize("case", ["paid", "no_other_payer", "before_the_denial", "no_new_claim"])
def test_controls_keep_their_state(store, ledger, tmp_path, case):
    _denied(store)
    if case == "paid":
        _answered(store, adj=(("CO", "45", 70), ("PR", "2", 20)), paid=75, status="1")
    elif case == "no_other_payer":
        _answered(store, adj=(("CO", "16", 165),), status="4")
    elif case == "before_the_denial":
        _answered(store, day=10)
    else:
        _answered(store)
    if case == "no_new_claim":
        load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="17000", amount=165, primary=P["medicare"]), later(posted=dd(51))],
             ar_rows=[new_claim(sub=1, aging=dd(51), primary=P["medicare"], cpt="17000", balance=165.0, note=NOTE, status="Denied"),
                      other_row(dd(51))])
    else:
        _moved_to_blue_cross(store, ledger, tmp_path)
    x = st(store, d(57))
    assert x["rule"] != "new_claim_pending_in_ema", (case, x["rule"], x["state_basis"])


def test_the_later_answer_is_read_for_the_same_payer_only():
    """The same payer: the item's own company, or traditional Medicare beside traditional Medicare (another contractor).
    A Medicare Advantage plan's or another company's answer is not the payer's own."""
    from remitwatch import settled
    f = {"payer_group": "Medicare KY (CGS J15)", "payer_kind": "medicare", "payment_date": "2026-03-17", "service_date": "2026-03-02",
         "procedure_code": "17000", "line_key": "L1", "category": "denial", "signal": "DENIED_MISSING_INFO"}
    row = {"line_key": "L2", "status": "2", "date": "2026-03-30", "svc": "2026-03-02", "code": "17000", "ocode": None, "paid": 0,
           "adj": [("PR", "22", 16500)], "cadj": [], "payer": "IN MEDICARE TEST", "cfi": "MB", "reversed_by": None, "reverses": None}
    fx = {"item": f, "r835": {"rows": [row]}}
    got = settled.later_other_payer_answer(fx)
    assert got and got["group"] == "Medicare IN (WPS J8)" and got["codes"] == ["PR-22"] and got["date"] == "2026-03-30", got
    assert settled.later_other_payer_answer({"item": f, "r835": {"rows": [dict(row, payer="BLUE CROSS TEST", cfi="12")]}}) is None
    assert settled.later_other_payer_answer({"item": f, "r835": {"rows": [dict(row, date="2026-03-10")]}}) is None
    assert settled.later_other_payer_answer({"item": f, "r835": {"rows": [dict(row, paid=5000)]}}) is None
    assert states.OTHER_PAYER_CARCS >= {"22", "109"}
