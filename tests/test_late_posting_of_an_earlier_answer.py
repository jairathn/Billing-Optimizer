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


# ------------------------------------------------------------------- work dated only by the report that first showed it
# The review of 13 Dec 2026 (G1): the rule above read the work's day as exact. Work an EMA report dates (a claim action or
# a billing note, dated by the report that first showed it) has only a latest day: it may have gone out weeks before that
# report, and an 835 dated in between may be the payer's answer to it. EMA's posting of that 835 after the report, with
# its reason, was the only answer the rules could see, and the rule above dropped it: the item waited off Work now, then
# read "no answer from the payer: follow up" while the payer's denial of the work was on file. For such work, EMA's posting
# after the report still answers it, as before the rule.

def _report_world(s, ledger, tmp_path, *, with_837: bool = True) -> None:
    """Blue Cross denied 11200 CO-4 on its 835 of day 20 (EMA posted it on day 22). A corrected claim with modifier 59 went
    out on day 24 (its 837 on file when `with_837`). The payer denied the corrected claim CO-16 on an 835 of day 35 (claim
    received on day 25), which EMA posted under its own number on day 45. Production pulls: day 30 (no claim action), day
    40 (EMA's claim action 'Corrected Claim Sent', first seen) and day 50."""
    svc = VISIT.isoformat()
    _send(s, day=dd(1), freq="1", mods=None)
    if with_837:
        _send(s, day=dd(24), freq="7", mods="59")
    tk = remit(s, trace=F.check_no(1), paid_on=dd(20), claims=[
        {"pcn": F.claim_id(1), "status": "1", "received": dd(1), "pccn": "PCN-L1",
         "lines": [ln("11200", 95, 0, [("CO", "4", 95)], svc=svc, lcn="1")]}])
    item(s, signal="DENIED_MISSING_MODIFIER", category="denial", carc="4", actionable="correct_and_resubmit", procedure_code="11200",
         billed_code="11200", charge_cents=9500, expected_cents=6100, shortfall_cents=6100, payment_date=dd(20), service_date=svc,
         appeal_deadline=dd(385), deadline_basis="Anthem: a year from the date of service for a corrected claim",
         line_key=f"{tk}-0-0", claim_key=f"{tk}-0", transaction_key=tk)
    remit(s, trace=F.check_no(7), paid_on=dd(35), claims=[
        {"pcn": F.claim_id(1), "status": "4", "received": dd(25), "pccn": "PCN-L1", "freq": "7",
         "lines": [ln("11200", 95, 0, [("CO", "16", 95)], svc=svc, lcn="1", mods="59")]}])
    act = "Corrected Claim Sent"

    def first(action=None) -> list:
        return [charge(F.link_no(1), cpt="11200", amount=95, svc=VISIT, status="Denied", action=action),
                pay(F.link_no(1), F.check_no(1), 0, cpt="11200", svc=VISIT, posted=VISIT + dt.timedelta(days=22), reason="CO-4",
                    action=action),
                adj(F.link_no(1), "CO-4", 95, cpt="11200", svc=VISIT, posted=VISIT + dt.timedelta(days=22), check=F.check_no(1))]
    load(s, ledger, tmp_path, first() + [later(posted=VISIT + dt.timedelta(days=30))])
    load(s, ledger, tmp_path, first(act) + [later(posted=VISIT + dt.timedelta(days=40))])
    load(s, ledger, tmp_path, first(act) + [
        pay(F.link_no(1), F.check_no(7), 0, cpt="11200", svc=VISIT, posted=VISIT + dt.timedelta(days=45), reason="CO-16", action=act),
        later(posted=VISIT + dt.timedelta(days=50))])


@pytest.mark.parametrize("with_837", [True, False])
def test_the_answer_to_work_a_report_dates_on_an_835_before_that_report_is_still_its_answer(store, ledger, tmp_path, with_837):
    """The work is dated by the report of day 40 that first showed EMA's claim action; the payer's answer to it is an 835
    of day 35, which EMA posted on day 45. That posting, with its CO-16, is the payer's answer to the work: work its answer,
    at once, never Waiting until a follow-up day and then 'no answer from the payer'."""
    _report_world(store, ledger, tmp_path, with_837=with_837)
    for today in (dd(55), dd(100)):
        x = _state(store, today)
        assert (x["work_state"], x["rule"]) == ("work_now", "work_answered"), (with_837, today, x["rule"], x["state_basis"])
        assert x["answered"]["date"] == dd(45) and "(answered CO-16)" in x["state_basis"], (x["answered"], x["state_basis"])
        assert "work its answer" in x["state_basis"] and "no answer from the payer" not in x["state_basis"], x["state_basis"]
    from remitwatch import story
    out = story.explain(store.conn, "F1", ledger=None, today=dd(55))
    # the drawer's step says the same, and what that answer needs
    assert "without paying (CO-16). Supply what the remark asks for" in out["next_step"]["action"], out["next_step"]


def test_a_decision_a_report_dates_keeps_the_payers_answer_on_an_835_before_that_report(store, ledger, tmp_path):
    """A decision not to appeal in a billing note already on the first A/R (Apr 28: its own date unknown), and Medicare's
    new answer (CO-16 N382) on an 835 of Apr 20 that EMA posted on May 5. The note may be older than that answer: the answer
    is worked, never accepted off every list as the person's decision."""
    from tests.test_sweep_fix import MEDICARE, P, d, p2_world
    p2_world(store, ledger, tmp_path, note="per payer rules no appeal, adjust")
    remit(store, trace=F.check_no(2), paid_on="2026-04-20", payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": d(5),
         "lines": [ln("99212", 120, 0, [("CO", "16", 120)], rmk=("N382",), lcn="1", mods="57")]}])
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="99212", amount=120, status="Denied", payer=P["medicare"], primary=P["medicare"]),
                                   pay(F.link_no(1), F.check_no(1), 0, cpt="99212", posted=D(2026, 4, 1), payer=P["medicare"],
                                       primary=P["medicare"]),
                                   pay(F.link_no(1), F.check_no(2), 0, cpt="99212", posted=D(2026, 5, 5), payer=P["medicare"],
                                       primary=P["medicare"], reason="CO-16"),
                                   later(posted=D(2026, 5, 8))])
    x = _state(store, "2026-05-10")
    assert (x["work_state"], x["rule"]) == ("work_now", "work_answered"), (x["rule"], x["state_basis"])
    assert x["answered"]["date"] == "2026-05-05" and "CO-16" in x["state_basis"], (x["answered"], x["state_basis"])


def test_a_corrected_claim_action_on_the_first_report_is_answered_by_emas_posting_of_an_835_before_it(store, ledger, tmp_path):
    """EMA's claim action 'corrected claim sent' is already on the first Production report (day 415): its own date is
    unknown. Medicare answered the claim again (CO-50) on an 835 of day 410, which EMA posted on day 418. That answer is
    worked (work_answered), never lost to the deadline as a corrected claim that never went."""
    from tests.test_sweep_fix import B1, MEDICARE, P, b, dd as sdd, p1_world, S1
    p1_world(store, ledger, tmp_path)
    remit(store, trace=F.check_no(2), paid_on=b(410), payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": b(24), "lines": [ln("88331", 90.44, 0, [("CO", "50", 90.44)], lcn="1", svc=S1)]}])
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="88331", amount=90.44, action="Corrected Claim Submission Electronic",
                                          status="Denied", svc=B1, payer=P["medicare"], primary=P["medicare"]),
                                   pay(F.link_no(1), F.check_no(1), 0, cpt="88331", svc=B1, posted=sdd(31, B1), payer=P["medicare"],
                                       primary=P["medicare"]),
                                   pay(F.link_no(1), F.check_no(2), 0, cpt="88331", svc=B1, posted=sdd(418, B1), payer=P["medicare"],
                                       primary=P["medicare"], reason="CO-50"),
                                   later(posted=sdd(420, B1))])
    x = _state(store, b(425))
    assert (x["work_state"], x["rule"]) == ("work_now", "work_answered"), (x["rule"], x["state_basis"])
    assert x["answered"]["date"] == b(418) and x["answered"]["codes"] == ["CO-50"], (x["answered"], x["state_basis"])


def test_a_note_a_later_ar_dates_keeps_the_payers_answer_on_an_835_before_that_ar(store, ledger, tmp_path):
    """A billing note nobody can read, first on the A/R of May 4 (the A/R of Apr 10 did not list the line): its own date is
    only on or before May 4. Blue Cross answered the line again (CO-16) on an 835 of Apr 28, which EMA posted on May 8. That
    answer is worked (read the note, then work its answer), never held a month from the A/R that first showed the note."""
    from tests.test_states import P, denied
    from tests.test_706_worked_rules import other_row
    tk = denied(store)
    item(store, signal="DENIED_NONCOVERED", category="denial", carc="197", procedure_code="99213", billed_code="99213",
         charge_cents=15000, expected_cents=9000, shortfall_cents=9000, payment_date="2026-03-28", appeal_deadline="2026-09-24",
         line_key=f"{tk}-0-0", claim_key=f"{tk}-0", transaction_key=tk)
    first = [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 0, posted=D(2026, 3, 31), reason="CO-197")]
    load(store, ledger, tmp_path, first + [later(posted=D(2026, 4, 10))], ar_rows=[other_row(D(2026, 4, 10))])
    load(store, ledger, tmp_path, [later(posted=D(2026, 5, 4))], ar_rows=[
        F.ar_row(claim=F.claim_id(1), link=F.link_no(1), svc=D(2026, 3, 2), cpt="99213", current=150, denial=150, status="Denied",
                 note="see attached", aging=D(2026, 5, 4), primary=P["bcbs"]), other_row(D(2026, 5, 4))])
    store.conn.execute("UPDATE ema_ar SET note_kind=NULL, note_date=NULL WHERE note_kind IS NOT NULL OR note_date IS NOT NULL")
    store.conn.commit()
    remit(store, trace=F.check_no(2), paid_on="2026-04-28", claims=[
        {"pcn": F.claim_id(1), "received": "2026-03-05", "lines": [ln("99213", 150, 0, [("CO", "16", 150)], lcn="1")]}])
    load(store, ledger, tmp_path, first + [pay(F.link_no(1), F.check_no(2), 0, posted=D(2026, 5, 8), reason="CO-16"),
                                           later(posted=D(2026, 5, 10))])
    x = _state(store, "2026-05-12")
    assert (x["work_state"], x["rule"]) == ("work_now", "work_answered"), (x["rule"], x["state_basis"])
    assert x["answered"]["date"] == "2026-05-08" and "read the note, then work its answer" in x["state_basis"], x["state_basis"]


# ----------------------------------------------------------- a claim sent again between the ERA's arrival and its date
# An ERA reaches the practice up to settled.SEND_LEAD_DAYS days before the payment date it carries, so a corrected claim
# can go out the day before the denial it follows is dated (the review of 13 Dec 2026, L1's last case). That denial is the
# item's own answer, which the claim sent again followed (states._follow, C-3): EMA's posting of it after the send is no
# answer to the send either.

def _lead_world(s, ledger, tmp_path, *, answer: str | None = None) -> None:
    """The L1 world with the corrected claim sent on day 19, the day before the payment date (day 20) of the ERA that
    denied 11200 CO-4; EMA posted that check on day 30. answer: 'ema', the payer's answer to the corrected claim reached
    EMA only (day 52, a check no 835 carries); '835', it came on an 835 of its own (day 50, the claim received on day 21)."""
    svc = VISIT.isoformat()
    _send(s, day=dd(1), freq="1", mods=None)
    _send(s, day=dd(19), freq="7", mods="59")
    tk = remit(s, trace=F.check_no(1), paid_on=dd(20), claims=[
        {"pcn": F.claim_id(1), "status": "1", "received": dd(1), "pccn": "PCN-L1",
         "lines": [ln("11200", 95, 0, [("CO", "4", 95)], svc=svc, lcn="1")]}])
    item(s, signal="DENIED_MISSING_MODIFIER", category="denial", carc="4", actionable="correct_and_resubmit", procedure_code="11200",
         billed_code="11200", charge_cents=9500, expected_cents=6100, shortfall_cents=6100, payment_date=dd(20), service_date=svc,
         appeal_deadline=dd(385), deadline_basis="Anthem: a year from the date of service for a corrected claim",
         line_key=f"{tk}-0-0", claim_key=f"{tk}-0", transaction_key=tk)
    if answer == "835":
        remit(s, trace=F.check_no(7), paid_on=dd(50), claims=[
            {"pcn": F.claim_id(1), "status": "4", "received": dd(21), "pccn": "PCN-L1", "freq": "7",
             "lines": [ln("11200", 95, 0, [("CO", "4", 95)], svc=svc, lcn="1", mods="59")]}])
    rows = [charge(F.link_no(1), cpt="11200", amount=95, svc=VISIT, status="Denied"),
            pay(F.link_no(1), F.check_no(1), 0, cpt="11200", svc=VISIT, posted=VISIT + dt.timedelta(days=30), reason="CO-4"),
            adj(F.link_no(1), "CO-4", 95, cpt="11200", svc=VISIT, posted=VISIT + dt.timedelta(days=30), check=F.check_no(1))]
    if answer:
        check = {"835": F.check_no(7), "ema": F.check_no(8)}[answer]
        rows.append(pay(F.link_no(1), check, 0, cpt="11200", svc=VISIT, posted=VISIT + dt.timedelta(days=52), reason="CO-4"))
    load(s, ledger, tmp_path, rows + [later(posted=D(2026, 1, 15))])


def test_emas_late_posting_of_the_denial_a_claim_sent_before_its_date_followed_is_no_answer(store, ledger, tmp_path):
    _lead_world(store, ledger, tmp_path)
    x = _state(store, dd(40))
    assert (x["work_state"], x["rule"]) == ("waiting", "work_waiting"), (x["rule"], x["state_basis"])
    assert x["state_basis"].startswith("Sent again") and "the payer answered on" not in x["state_basis"], x["state_basis"]
    assert x["follow_up_on"] > dd(40) and not x.get("answered"), (x["follow_up_on"], x.get("answered"))
    later_ = _state(store, dd(200))
    assert (later_["work_state"], later_["rule"]) == ("work_now", "follow_up_due"), (later_["rule"], later_["state_basis"])


@pytest.mark.parametrize("answer", ["ema", "835"])
def test_the_answer_to_a_claim_sent_before_the_denials_date_is_still_its_answer(store, ledger, tmp_path, answer):
    _lead_world(store, ledger, tmp_path, answer=answer)
    x = _state(store, dd(60))
    assert (x["work_state"], x["rule"]) == ("work_now", "work_answered"), (answer, x["rule"], x["state_basis"])
    assert x["answered"]["date"] >= dd(50) and "work its answer" in x["state_basis"], (x["answered"], x["state_basis"])
