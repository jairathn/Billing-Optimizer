"""
EMA's late posting of the remittance a claim sent again followed is no answer to that claim.

The review of 11 Dec 2026 (L1): states._payer_answers_after read a reason EMA posted on any day it posted a check as the
payer's answer after the work. EMA often posts a remittance days or weeks after its 835, so when the practice sent the
claim again in between, EMA's posting of the first denial, with its reason, came after the resend: the item read "the payer
answered on <EMA's posting day>: work its answer", while nothing had answered the claim sent again. The item stayed on Work
now, so no money was hidden, but its step was wrong: the claim sent again waits for its own answer, then a follow-up.

Now EMA's posting of a check the check match pairs with an 835 of the bill dated on or before the work's day (exactly, or
loosely: a number keyed with dashes) is that earlier answer, posted late: neither the posting nor a reason EMA posted with
it that day is an answer after the work. A check no 835 on file carries (the payer's answer that reached EMA only), and the
835 that answers the claim sent again, still answer it. Invented data only (the builders of tests/test_states.py), on the
file store and the compact image.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import states, x12_837
from tests import ema_fixtures as F
from tests.test_ema_checks import adj
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import D, charge, item, later, ledger, ln, load, pay, remit  # noqa: F401

VISIT = D(2025, 6, 2)


def dd(n: int) -> str:
    return (VISIT + dt.timedelta(days=n)).isoformat()


def _send(s, *, day: str, freq: str, mods: str | None) -> None:
    x12_837.ensure_schema(s.conn)
    key = f"K837-{day}-{freq}"
    s.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, payer_name, payer_id) "
                   "VALUES (?,?,?,?,?,?)", (key, F.claim_id(1), day, freq, "BLUE CROSS TEST", "BCBS1"))
    s.conn.execute("INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, modifiers, "
                   "service_date, units) VALUES (?,?,?,?,?,?,?,?)", (f"{key}-1", key, F.claim_id(1), 1, "11200", mods, VISIT.isoformat(), 1))
    s.conn.commit()


def _world(s, ledger, tmp_path, *, first_check: str | None = None, first_posted: int = 30, answer: str | None = None) -> None:
    """The claim went on day 1; Blue Cross denied 11200 for a missing modifier (CO-4) on its 835 of day 20 (check
    F.check_no(1)); the practice sent a corrected claim with the modifier on day 24; EMA posted the day-20 check on day
    `first_posted`, under `first_check` (the 835's own number unless given), with the reason and the write-off. answer:
    'ema', the payer's answer to the corrected claim reached EMA only (day 52, a check no 835 carries); 'ema_same_day', so
    did it, posted the same day as the day-20 check; '835', it came on an 835 of its own (day 50, the claim received on day
    25)."""
    svc = VISIT.isoformat()
    _send(s, day=dd(1), freq="1", mods=None)
    _send(s, day=dd(24), freq="7", mods="59")
    tk = remit(s, trace=F.check_no(1), paid_on=dd(20), claims=[
        {"pcn": F.claim_id(1), "status": "1", "received": dd(1), "pccn": "PCN-L1",
         "lines": [ln("11200", 95, 0, [("CO", "4", 95)], svc=svc, lcn="1")]}])
    item(s, signal="DENIED_MISSING_MODIFIER", category="denial", carc="4", actionable="correct_and_resubmit", procedure_code="11200",
         billed_code="11200", charge_cents=9500, expected_cents=6100, shortfall_cents=6100, payment_date=dd(20), service_date=svc,
         appeal_deadline=dd(385), deadline_basis="Anthem: a year from the date of service for a corrected claim",
         line_key=f"{tk}-0-0", claim_key=f"{tk}-0", transaction_key=tk)
    if answer == "835":
        remit(s, trace=F.check_no(7), paid_on=dd(50), claims=[
            {"pcn": F.claim_id(1), "status": "4", "received": dd(25), "pccn": "PCN-L1", "freq": "7",
             "lines": [ln("11200", 95, 0, [("CO", "4", 95)], svc=svc, lcn="1", mods="59")]}])
    first = first_check or F.check_no(1)
    rows = [charge(F.link_no(1), cpt="11200", amount=95, svc=VISIT, status="Denied"),
            pay(F.link_no(1), first, 0, cpt="11200", svc=VISIT, posted=VISIT + dt.timedelta(days=first_posted), reason="CO-4"),
            adj(F.link_no(1), "CO-4", 95, cpt="11200", svc=VISIT, posted=VISIT + dt.timedelta(days=first_posted), check=first)]
    if answer:
        check, day = {"835": (F.check_no(7), 52), "ema": (F.check_no(8), 52), "ema_same_day": (F.check_no(8), first_posted)}[answer]
        rows.append(pay(F.link_no(1), check, 0, cpt="11200", svc=VISIT, posted=VISIT + dt.timedelta(days=day), reason="CO-4"))
    load(s, ledger, tmp_path, rows + [later(posted=D(2026, 1, 15))])


def _state(s, today: str) -> dict:
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    return states.state_of(s.conn, f, today=today)


def _dashed(n: str) -> str:
    return "-".join(n[i:i + 3] for i in range(0, len(n), 3))


@pytest.mark.parametrize("check", ["exact", "dashes"])
def test_emas_late_posting_of_the_answer_the_resend_followed_is_no_answer_to_it(store, ledger, tmp_path, check):
    _world(store, ledger, tmp_path, first_check=None if check == "exact" else _dashed(F.check_no(1)))
    x = _state(store, dd(40))
    assert (x["work_state"], x["rule"]) == ("waiting", "work_waiting"), (check, x["rule"], x["state_basis"])
    assert x["state_basis"].startswith("Sent again") and "the payer answered on" not in x["state_basis"], (check, x["state_basis"])
    assert x["follow_up_on"] > dd(40) and not x.get("answered"), (check, x["follow_up_on"], x.get("answered"))
    later_ = _state(store, dd(200))
    assert (later_["work_state"], later_["rule"]) == ("work_now", "follow_up_due"), (check, later_["rule"], later_["state_basis"])
    assert "work its answer" not in later_["state_basis"], later_["state_basis"]


@pytest.mark.parametrize("answer, day", [("ema", 52), ("ema_same_day", 30), ("835", 50)])
def test_the_payers_answer_to_the_claim_sent_again_is_still_its_answer(store, ledger, tmp_path, answer, day):
    """The real answer stays: a check no 835 on file carries, posted after the resend (the payer's answer that reached EMA
    only, on the day EMA posted the earlier check late too), or the 835 of the claim received the day after the resend,
    answers the claim sent again: work its answer."""
    _world(store, ledger, tmp_path, answer=answer)
    x = _state(store, dd(60))
    assert (x["work_state"], x["rule"]) == ("work_now", "work_answered"), (answer, x["rule"], x["state_basis"])
    assert x["answered"]["date"] >= dd(day) and "work its answer" in x["state_basis"], (x["answered"], x["state_basis"])
    assert "(answered CO-4)" in x["state_basis"], x["state_basis"]       # the reason EMA posted with the answer is its own
