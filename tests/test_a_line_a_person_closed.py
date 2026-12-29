"""
A line a person closed in EMA is that person's decision, whatever a payer repeats later and however EMA was told.

The read of every claim on the billers' list, 24 Dec 2026, found three ways a closed line stayed on Work now:

  1. the whole charge written off after the payer's refusal, and then the same refusal once more (or the next payer's): the
     write-off counted only when it came after the payer's last answer;
  2. a refused service moved to the patient's side in EMA and taken off there: EMA keeps that as an adjustment of the
     patient's, which no rule read;
  3. a drug's charge cut to a cent the day after the refusal: EMA's line then carries a cent, not nothing.

What must still come back to the list: money, a share of the patient's, a new reason from the same payer, a claim sent
since, the item set back to To do, and the owner's Pursue.

Invented patients, claims, checks and amounts only, on the file store and on the compact image.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import actions, states
from tests import ema_fixtures as F
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import D, P, _env, adj, charge, event, item, later, ledger, line_key, ln, load, pay, remit  # noqa: F401

PLAN, PLAN_GROUP = "BLUE CROSS TEST", "Anthem / BCBS"
OTHER, OTHER_EMA = "CIGNA COMMERCIAL TEST", "Cigna Test"
VISIT = D(2025, 2, 10)
LINK = F.link_no(1)


def day(n: int) -> D:
    return VISIT + dt.timedelta(days=n)


def dd(n: int) -> str:
    return day(n).isoformat()


def _answer(s, n: int, paid_on: int, adjs, *, payer=PLAN, paid=0, status="1", code="99214", amount=170) -> str:
    return remit(s, trace=F.check_no(n), paid_on=dd(paid_on), payer=payer,
                 claims=[{"pcn": F.claim_id(1), "cfi": "BL" if payer == PLAN else "CI", "received": dd(3), "status": status,
                          "lines": [ln(code, amount, paid, adjs, svc=VISIT.isoformat(), lcn="1")]}])


def _refused(s, reason=("CO", "97"), **kw) -> None:
    """The plan's refusal of a $170 visit, 20 days after it, and its item."""
    tk = _answer(s, 1, 20, [(*reason, 170)])
    f = {"signal": "EM_BUNDLED_MOD25", "category": "bundling", "carc": reason[1], "rarc": None, "actionable": "appeal",
         "procedure_code": "99214", "billed_code": "99214", "charge_cents": 17000, "expected_cents": 9100, "shortfall_cents": 9100,
         "payment_date": dd(20), "service_date": VISIT.isoformat(), "payer_name": PLAN, "payer_group": PLAN_GROUP,
         "payer_kind": "commercial", "appeal_deadline": dd(500), "deadline_basis": "the payer's window",
         "line_key": line_key(s, tk), "claim_key": f"{tk}-0", "transaction_key": tk}
    item(s, **{**f, **kw})


WHO = dict(cpt="99214", svc=VISIT)


def _ema(s, ledger, tmp_path, *more, off=45, reason="CO-97", amount=170, action=None) -> None:
    """EMA: the charge, the plan's $0 posted, the write-off on day `off`, and what else is given."""
    load(s, ledger, tmp_path, [
        charge(LINK, amount=170, primary=P["bcbs"], **WHO), pay(LINK, F.check_no(1), 0, posted=day(22), **WHO),
        *([adj(LINK, reason, amount, posted=day(off), contractual=True, status="Resolved/Other", **WHO)] if off else []),
        *more, later(posted=day(330))])


def _state(s, today: int = 335) -> dict:
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    return states.state_of(s.conn, f, today=dd(today))


def _theirs(x: dict) -> None:
    assert (x["work_state"], x["rule"]) == ("accepted", "staff_writeoff"), (x["work_state"], x["rule"], x["state_basis"])


def _listed(x: dict) -> None:
    assert x["rule"] != "staff_writeoff" and x["work_state"] in ("work_now", "waiting"), (x["work_state"], x["rule"], x["state_basis"])


# ------------------------------------------------------------------------------ 1: the whole charge, and the same refusal again
def test_the_same_refusal_again_leaves_the_write_off_the_persons(store, ledger, tmp_path):
    _refused(store)
    _answer(store, 2, 60, [("CO", "97", 170)])
    _ema(store, ledger, tmp_path, pay(LINK, F.check_no(2), 0, posted=day(62), **WHO))
    x = _state(store)
    _theirs(x)
    assert next(r for r in x["evidence"] if r["kind"] == "write_off")["date"] == dd(45)
    again = [r for r in x["evidence"] if r["kind"] == "answer" and r["date"] == dd(60)]
    assert again and again[0]["source"] == "835" and "same refusal again" in again[0]["text"], x["evidence"]
    assert any(r["kind"] == "answer" and r["date"] in (dd(20), dd(22)) for r in x["evidence"]), x["evidence"]


def test_the_next_payers_refusal_brings_nothing_back(store, ledger, tmp_path):
    """The bill went on to the next payer by itself and that one refused it too: nothing paid, nothing on the patient."""
    _refused(store)
    _answer(store, 2, 60, [("CO", "299", 170)], payer=OTHER, status="2")
    _ema(store, ledger, tmp_path, pay(LINK, F.check_no(2), 0, posted=day(62), payer=OTHER_EMA, **WHO))
    x = _state(store)
    _theirs(x)
    assert any("the next payer gave nothing for it" in r["text"] for r in x["evidence"]), x["evidence"]


@pytest.mark.parametrize("reason,theirs", [("CO-97", True), ("CO-197", False)], ids=["the_same_reason", "a_new_one"])
def test_an_answer_only_ema_shows_is_read_the_same_way(store, ledger, tmp_path, reason, theirs):
    _refused(store)
    _ema(store, ledger, tmp_path, pay(LINK, F.check_no(3), 0, posted=day(90), **WHO),
         adj(LINK, reason, 0.01, posted=day(90), check=F.check_no(3), **WHO))
    x = _state(store)
    (_theirs if theirs else _listed)(x)
    if theirs:
        said = [r for r in x["evidence"] if r["kind"] == "answer" and r["date"] == dd(90)]
        assert said and said[0]["source"] == "production", x["evidence"]


@pytest.mark.parametrize("adjs,paid", [([("CO", "197", 170)], 0), ([("CO", "97", 79)], 91), ([("PR", "1", 91), ("CO", "45", 79)], 0),
                                       ([("CO", "45", 170)], 0)],
                         ids=["a_new_reason", "a_payment", "the_patients_share", "no_reason_at_all"])
def test_what_the_payer_says_anew_brings_the_line_back(store, ledger, tmp_path, adjs, paid):
    _refused(store)
    _answer(store, 2, 60, adjs, paid=paid)
    _ema(store, ledger, tmp_path, pay(LINK, F.check_no(2), paid, posted=day(62), **WHO))
    x = _state(store)
    assert x["rule"] != "staff_writeoff", x["state_basis"]


def test_part_of_the_charge_written_off_before_the_last_answer_decides_nothing(store, ledger, tmp_path):
    _refused(store)
    _answer(store, 2, 60, [("CO", "97", 170)])
    _ema(store, ledger, tmp_path, pay(LINK, F.check_no(2), 0, posted=day(62), **WHO), amount=95)
    _listed(_state(store))


def test_a_write_off_the_day_a_remittance_was_posted_is_emas_posting(store, ledger, tmp_path):
    _refused(store)
    _answer(store, 2, 60, [("CO", "97", 170)])
    _ema(store, ledger, tmp_path, pay(LINK, F.check_no(2), 0, posted=day(62), **WHO), off=22)
    assert _state(store)["rule"] != "staff_writeoff"


def test_the_item_set_back_to_to_do_stays_on_the_list(store, ledger, tmp_path):
    _refused(store)
    _answer(store, 2, 60, [("CO", "97", 170)])
    _ema(store, ledger, tmp_path, pay(LINK, F.check_no(2), 0, posted=day(62), **WHO))
    event(store, "F1", "manual", at=dd(100) + "T12:00:00+00:00", frm="open", to="open")
    _listed(_state(store))


def test_the_owners_switch_turns_it_off(store, ledger, tmp_path):
    _refused(store)
    _answer(store, 2, 60, [("CO", "97", 170)])
    _ema(store, ledger, tmp_path, pay(LINK, F.check_no(2), 0, posted=day(62), **WHO))
    _theirs(_state(store))
    actions.apply(store.conn, {"kind": "owner_switch", "name": "staff_writeoffs", "on": False, "actor": "Owner",
                               "at": dd(336) + "T12:00:00+00:00"})
    store.conn.commit()
    x = _state(store)
    assert x["rule"] != "staff_writeoff", x["state_basis"]


# ------------------------------------------------------------------------------ 2: taken off on the patient's side
def _patient_side(amount, *, on=40, cpt="99214", paid=None):
    money = {"pat_adj": amount} if paid is None else {"pat_adj": amount, "pat_paid": paid}
    return F.production_row(payer="Patient", link=None, cpt=cpt, svc=VISIT, posted=day(on), **money)


def test_a_refused_visit_taken_off_the_patients_side_was_closed_by_a_person(store, ledger, tmp_path):
    _refused(store, reason=("CO", "18"), signal="DENIED_DUPLICATE_UNPAID", category="denial")
    _ema(store, ledger, tmp_path, _patient_side(170), off=None)
    x = _state(store)
    _theirs(x)
    assert "patient's side" in x["state_basis"] and "$170.00" in x["state_basis"], x["state_basis"]
    assert {r["kind"] for r in x["evidence"]} >= {"write_off", "answer"}, x["evidence"]


def test_a_whole_claim_the_plan_put_on_the_patient_and_a_person_took_off(store, ledger, tmp_path):
    """PR-55: a plan calls a treatment experimental and puts it on the patient, a refusal the practice disputes and never bills. Both
    lines were then taken off the patient's balance in EMA (two claims of the hand read stood as "nobody has worked it")."""
    codes = ("77436", "77437")
    tk = remit(store, trace=F.check_no(1), paid_on=dd(20), payer=PLAN, claims=[{"pcn": F.claim_id(1), "cfi": "BL", "received": dd(3), "status": "4", "lines": [
        ln(c, 100, 0, [("PR", "55", 100)], svc=VISIT.isoformat(), lcn=str(i)) for i, c in enumerate(codes, 1)]}])
    item(store, signal="CLAIM_DENIED_UNPAID", category="denial", carc="55", rarc="N19", actionable="appeal", procedure_code=None, billed_code=None,
         charge_cents=20000, expected_cents=15000, shortfall_cents=15000, payment_date=dd(20), service_date=VISIT.isoformat(), payer_name=PLAN,
         payer_group=PLAN_GROUP, payer_kind="commercial", appeal_deadline=dd(500), deadline_basis="the payer's window", line_key=None, claim_key=f"{tk}-0",
         transaction_key=tk, evidence={"codes": list(codes), "unpaid": [[c, VISIT.isoformat()] for c in codes]})
    rows = [x for c in codes for x in (charge(LINK, amount=100, primary=P["bcbs"], cpt=c, svc=VISIT),
                                       pay(LINK, F.check_no(1), 0, posted=day(22), cpt=c, svc=VISIT), _patient_side(100, cpt=c))]
    load(store, ledger, tmp_path, [*rows, later(posted=day(330))])
    x = _state(store)
    _theirs(x)
    assert x["state_basis"].startswith("Anthem / BCBS put this on the patient (PR-55), and a person took it off the patient's balance in EMA ($200.00)"), x


@pytest.mark.parametrize("posted,theirs", [(22, True), (20, True), (19, True), (15, True), (14, False)])
def test_ema_posts_an_answer_a_few_days_before_the_payment_date_on_it(store, ledger, tmp_path, posted, theirs):
    """The plan waits for the patient's answer (PR-227), and the practice wrote the visit off the patient's balance as a bad debt. EMA had posted the
    remittance the day before the payment date it carries, so its line seemed not to have moved since that answer, and a biller was asked to call
    the patient (29 Dec 2026). A posting a week older is no posting of this answer."""
    _refused(store, reason=("PR", "227"), signal="CLAIM_DENIED_UNPAID", category="denial", rarc="N179")
    load(store, ledger, tmp_path, [charge(LINK, amount=170, primary=P["bcbs"], posted=day(5), **WHO), pay(LINK, F.check_no(1), 0, posted=day(posted), **WHO),
                                   _patient_side(170, on=95), later(posted=day(330))])
    x = _state(store)
    if theirs:
        _theirs(x)
        assert x["state_basis"].startswith("Anthem / BCBS put this on the patient (PR-227), and a person took it off the patient's balance in EMA ($170.00)"), x
    else:
        _listed(x)


@pytest.mark.parametrize("ema_shows", ["both lines", "one line only", "one line partly taken off"])
def test_a_line_the_plan_renamed_does_not_hold_the_claim_a_person_closed(store, ledger, tmp_path, ema_shows):
    """The plan answered three lines under two codes: a line billed under another code came back as a second 77436, included in the
    first, and EMA closed it on its own line. The item is worth more than the two lines EMA holds, and a person took all of both off
    the patient's balance: that closed the claim (two claims of the read of 29 Dec 2026 stood as "nobody has worked it" again). Where
    EMA shows only one of the item's services, or a part of one is left, nothing says the rest was decided."""
    v = VISIT.isoformat()
    tk = remit(store, trace=F.check_no(1), paid_on=dd(20), payer=PLAN, claims=[{"pcn": F.claim_id(1), "cfi": "BL", "received": dd(3), "status": "4", "lines": [
        ln("77436", 300, 0, [("CO", "97", 300)], svc=v, lcn="1"), ln("77436", 100, 0, [("PR", "55", 100)], svc=v, lcn="2"),
        ln("77437", 100, 0, [("PR", "55", 100)], svc=v, lcn="3")]}])
    item(store, signal="CLAIM_DENIED_UNPAID", category="denial", carc="55", rarc="N19", actionable="appeal", procedure_code=None, billed_code=None,
         charge_cents=50000, expected_cents=42000, shortfall_cents=42000, payment_date=dd(20), service_date=v, payer_name=PLAN,
         payer_group=PLAN_GROUP, payer_kind="commercial", appeal_deadline=dd(500), deadline_basis="the payer's window", line_key=None, claim_key=f"{tk}-0",
         transaction_key=tk, evidence={"codes": ["77436", "77437"], "unpaid": [["77436", v], ["77437", v]]})
    rows = [charge(LINK, amount=300, primary=P["bcbs"], cpt="77600", svc=VISIT), pay(LINK, F.check_no(1), 0, posted=day(22), cpt="77600", svc=VISIT),
            adj(LINK, "CO-97", 300, posted=day(22), contractual=True, status="Resolved/Other", cpt="77600", svc=VISIT)]
    for c in ("77436", "77437"):
        if c == "77437" and ema_shows == "one line only":
            continue
        off = 60 if c == "77437" and ema_shows == "one line partly taken off" else 100
        rows += [charge(LINK, amount=100, primary=P["bcbs"], cpt=c, svc=VISIT), pay(LINK, F.check_no(1), 0, posted=day(22), cpt=c, svc=VISIT), _patient_side(off, cpt=c)]
    load(store, ledger, tmp_path, [*rows, later(posted=day(330))])
    x = _state(store)
    if ema_shows == "both lines":
        _theirs(x)
        assert "a person took it off the patient's balance in EMA ($200.00)" in x["state_basis"], x["state_basis"]
    else:
        assert x["rule"] != "staff_writeoff", x["state_basis"]


@pytest.mark.parametrize("paid,off", [(99.2, 0.8), (60, 40), (10, 90)], ids=["a few cents taken off", "a part", "most of it"])
def test_what_is_taken_off_beside_the_patients_own_payment_is_no_write_off_of_the_claim(store, ledger, tmp_path, paid, off):
    """The plan had no coverage for the patient that day (PR-200). The patient paid, and a person took the rest of the balance off: that is
    the patient's settlement, never a claim given up "with nothing paid for it" (four finished claims, the read of 29 Dec 2026)."""
    v = VISIT.isoformat()
    tk = remit(store, trace=F.check_no(1), paid_on=dd(20), payer=PLAN, claims=[{"pcn": F.claim_id(1), "cfi": "BL", "received": dd(3), "status": "4", "lines": [
        ln("99214", 100, 0, [("PR", "200", 100)], svc=v, lcn="1")]}])
    item(store, signal="CLAIM_DENIED_UNPAID", category="denial", carc="200", rarc=None, actionable="appeal", procedure_code=None, billed_code=None,
         charge_cents=10000, expected_cents=10000, shortfall_cents=10000, payment_date=dd(20), service_date=v, payer_name=PLAN, payer_group=PLAN_GROUP,
         payer_kind="commercial", appeal_deadline=dd(500), deadline_basis="the payer's window", line_key=None, claim_key=f"{tk}-0", transaction_key=tk,
         evidence={"codes": ["99214"], "unpaid": [["99214", v]]})
    load(store, ledger, tmp_path, [charge(LINK, amount=100, primary=P["bcbs"], **WHO), pay(LINK, F.check_no(1), 0, posted=day(22), **WHO),
                                   _patient_side(off, paid=paid), later(posted=day(330))])
    x = _state(store)
    assert x["rule"] != "staff_writeoff" and x["work_state"] == "done" and "nothing paid" not in x["state_basis"], (x["rule"], x["state_basis"])


@pytest.mark.parametrize("amount,paid,what", [(80, None, "part"), (100, 70, "with a payment"), (190, None, "more than the charge")])
def test_part_of_it_or_beside_a_payment_is_no_such_decision(store, ledger, tmp_path, amount, paid, what):
    """A part leaves money open; beside the patient's own payment it is the patient's settlement; past the charge it was
    posted twice."""
    _refused(store, reason=("CO", "18"), signal="DENIED_DUPLICATE_UNPAID", category="denial",
             **({"expected_cents": 17000, "shortfall_cents": 17000} if paid else {}))
    _ema(store, ledger, tmp_path, _patient_side(amount, paid=paid), off=None)
    assert _state(store)["rule"] != "staff_writeoff", what


def test_the_patients_share_taken_off_beside_a_short_payment_says_nothing_about_the_payer(store, ledger, tmp_path):
    tk = _answer(store, 1, 20, [("CO", "45", 60), ("PR", "2", 20)], paid=90)
    item(store, signal="UNDERPAID_VS_OWN_RATE", category="underpayment", carc=None, actionable="appeal", procedure_code="99214",
         billed_code="99214", charge_cents=17000, expected_cents=12800, shortfall_cents=1800, paid_cents=9000, allowed_cents=11000,
         payment_date=dd(20), service_date=VISIT.isoformat(), payer_name=PLAN, payer_group=PLAN_GROUP, payer_kind="commercial",
         appeal_deadline=dd(500), line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    load(store, ledger, tmp_path, [
        charge(LINK, amount=170, primary=P["bcbs"], **WHO), pay(LINK, F.check_no(1), 90, posted=day(22), **WHO),
        adj(LINK, "CO-45", 60, posted=day(22), contractual=True, check=F.check_no(1), **WHO), _patient_side(20), later(posted=day(330))])
    assert _state(store)["rule"] != "staff_writeoff"


@pytest.mark.parametrize("sent,reason,payers", [(True, ("PR", "26"), True), (True, ("CO", "29"), False), (False, ("PR", "26"), False)],
                         ids=["the plan billed next put it on the patient", "that plan refused it too", "nobody billed that plan"])
def test_an_answer_that_put_it_on_the_patient_is_named_as_the_one_that_moved_it(store, ledger, tmp_path, sent, reason, payers):
    """The practice billed the plan that covers the day, and that plan said the service is the patient's (PR-26). No person moved
    it: one only took it off the patient's balance. That answer is the proof, as before the read of 24 Dec 2026 (guard A's
    case, tests/test_guard_a.py k7_d). A refusal of that plan's, or its answer to a bill nobody here sent, moved nothing."""
    from tests.test_guard_a import send_837
    _refused(store, reason=("OA", "109"), signal="DENIED_NONCOVERED", category="denial")
    if sent:
        send_837(store, day=dd(30), payer=OTHER, payer_id="CIG01", sub=2, code="99214", svc=VISIT.isoformat())
    _answer(store, 2, 36, [(*reason, 170)], payer=OTHER)
    _ema(store, ledger, tmp_path, pay(LINK, F.check_no(2), 0, posted=day(38), payer=OTHER_EMA, **WHO), _patient_side(170), off=None)
    x = _state(store)
    if not payers:
        _theirs(x)
        assert "A person moved this to the patient's side" in x["state_basis"], x["state_basis"]
        return
    assert (x["work_state"], x["rule"]) == ("done", "patient_share_written_off"), (x["work_state"], x["rule"], x["state_basis"])
    assert x["state_basis"].startswith("Billed to Cigna on ") and "put the service on the patient (PR-26): a person took $170.00 off" in x["state_basis"]
    assert {(r["kind"], r["date"]) for r in x["evidence"] if r.get("date")} == {("resubmitted", dd(30)), ("answer", dd(36))}, x["evidence"]


def test_an_adjustment_before_the_answer_was_not_about_it(store, ledger, tmp_path):
    """The patient's side was cleared before the plan answered at all, and EMA's line has not moved since."""
    _refused(store, reason=("CO", "18"), signal="DENIED_DUPLICATE_UNPAID", category="denial")
    load(store, ledger, tmp_path, [charge(LINK, amount=170, primary=P["bcbs"], **WHO), _patient_side(170, on=9), later(posted=day(330))])
    assert _state(store)["rule"] != "staff_writeoff"


# ------------------------------------------------------------------------------ 3: a charge cut to a cent
def _drug(s, ledger, tmp_path, *, now_cents=1, units=1.0, billed=7400, posted=21, more=()) -> dict:
    tk = _answer(s, 1, 20, [("CO", "197", billed / 100)], code="J1000", amount=billed / 100)
    item(s, signal="DENIED_AUTH", category="denial", carc="197", procedure_code="J1000", billed_code="J1000", charge_cents=billed,
         expected_cents=billed, shortfall_cents=billed, payment_date=dd(20), service_date=VISIT.isoformat(), payer_name=PLAN,
         payer_group=PLAN_GROUP, payer_kind="commercial", appeal_deadline=dd(500), line_key=line_key(s, tk), claim_key=f"{tk}-0",
         transaction_key=tk)
    who = dict(cpt="J1000", svc=VISIT)
    load(s, ledger, tmp_path, [
        charge(LINK, amount=billed / 100, primary=P["bcbs"], units=units, **who),
        pay(LINK, F.check_no(1), 0, posted=day(20), units=0, **who),
        charge(LINK, amount=(now_cents - billed) / 100, primary=P["bcbs"], posted=day(posted), units=0, **who), *more, later(posted=day(330))])
    return _state(s)


def test_a_drugs_charge_cut_to_a_cent_is_a_charge_a_person_removed(store, ledger, tmp_path):
    who = dict(cpt="J1000", svc=VISIT)
    x = _drug(store, ledger, tmp_path, more=[adj(LINK, "CO-45", 0.01, posted=day(22), contractual=True, **who)])
    assert (x["work_state"], x["rule"]) == ("done", "charge_removed"), (x["work_state"], x["rule"], x["state_basis"])
    assert "$0.01" in x["state_basis"] and "$74.00" in x["state_basis"], x["state_basis"]
    assert x["evidence"] and x["evidence"][0]["source"] == "production", x["evidence"]


@pytest.mark.parametrize("kw", [dict(now_cents=500), dict(now_cents=1)], ids=["cut_to_five_dollars", "a_cent_still_open"])
def test_a_charge_still_on_the_line_is_not_removed(store, ledger, tmp_path, kw):
    assert _drug(store, ledger, tmp_path, **kw)["rule"] != "charge_removed"
