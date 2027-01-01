"""
Services nobody paid whose insurer's answer only ModMed (EMA) holds, with no reason beside it (1 Jan 2027). Of all of them since January
2025 the site named nothing for a handful. Each was read by hand, and each is a way such an answer is posted:

  another name  a dual plan's payments of the visit's other services stand under the company's Medicaid plan, or under its plain name: the
                visit beside them, nothing paid and all of it open, was on no list, because "the first insurer" had paid nothing there.
  taken off     the whole charge written off as the contract's reduction (CO-45) with nothing allowed and nothing on the patient. On a
                remittance that is a refusal (DENIED_OTHER). Where only ModMed holds the answer it was nothing at all.
  taken back    the same, after the insurer's payment and the payment's takeback.
  Medicaid      a Medicaid plan's answer of $0 with no reason and the whole charge open. At another insurer that is the patient's
                deductible. A Medicaid member has none, so the plan is asked.

Every claim, name, amount and day here is invented. Each test runs on the server's store file and on the compact store of the other host.
"""
from __future__ import annotations

import datetime as dt
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import ema_checks as ec, story  # noqa: E402
from tests import ema_fixtures as F, test_ema_wiring as TW  # noqa: E402
from tests.test_left_on_table import LINK_E2 as LINK, P, _ema_world, _load, ema_env  # noqa: E402,F401
from tests.test_listed_once import KINDS  # noqa: E402

DUAL, PLAIN, ITS_MEDICAID = "UHC Medicare Advantage Test Plan", "UnitedHealthcare Test Plan", "UnitedHealthcare Community Plan Medicaid Test"
HUMANA_MA, HUMANA, STATE = "Humana Medicare Advantage Test", "Humana Test Plan", "KENTUCKY MEDICAID TEST"
SVC = dt.date(2026, 3, 2)
VISIT, CHARGE = "99214", 215.40


def on(days: int) -> dt.date:
    return SVC + dt.timedelta(days=days)


def kw(primary: str, *, second: str | None = None, status: str = "Payment Pending", svc: dt.date = SVC) -> dict:
    return dict(patient=2, svc=svc, primary=primary, status=status, **({"secondary": second} if second else {}))


def beside_paid(primary: str, by: str, *, second: str | None = None, answered: int = 30, status: str = "Payment Pending", extra=()) -> list[dict]:
    """A visit and a 17000 of one claim: 17000 paid under `by`, the visit answered with $0 under the same check, all of it still open."""
    k = kw(primary, second=second, status=status)
    return [TW.charge(LINK, cpt="17000", amount=98.40, payer=primary, **k), TW.charge(LINK, cpt=VISIT, amount=CHARGE, payer=primary, **k),
            TW.pay(LINK, "PAPER-7", 51.20, cpt="17000", posted=on(answered), payer=by, **k),
            TW.adj(LINK, "CO-45", 47.20, cpt="17000", posted=on(answered), contractual=True, payer=by, **k),
            TW.pay(LINK, "PAPER-7", 0, cpt=VISIT, posted=on(answered), payer=by, **k), *extra]


def taken_off(primary: str = P["commercial"], *, by: str | None = None, second: str | None = None, answered: int = 30, off: float = CHARGE, reason: str = "CO-45",
              status: str = "Resolved/Other", svc: dt.date = SVC, code: str = VISIT, extra=()) -> list[dict]:
    """The visit's whole charge written down by its insurer as the contract's reduction, nothing allowed."""
    k, day = kw(primary, second=second, status=status, svc=svc), svc + dt.timedelta(days=answered)
    return [TW.charge(LINK, cpt=code, amount=CHARGE, payer=primary, **k), TW.pay(LINK, "PAPER-8", 0, cpt=code, posted=day, payer=by or primary, **k),
            TW.adj(LINK, reason, off, cpt=code, posted=day, contractual=True, payer=by or primary, **k), *extra]


def nothing_said(primary: str, *, status: str = "Resolved/Paid", allowed: float = CHARGE, answered: int = 30, by: str | None = None, second: str | None = None,
                 extra=()) -> list[dict]:
    """The insurer's $0 under its check, no reason and no reduction posted, the whole charge open."""
    k = kw(primary, second=second, status=status)
    return [TW.charge(LINK, cpt=VISIT, amount=CHARGE, payer=primary, **k),
            TW.pay(LINK, "PAPER-9", 0, cpt=VISIT, posted=on(answered), payer=by or primary, allowed=allowed, **k), *extra]


def asked(s, today: dt.date = None) -> list[dict]:
    return [i for i in ec.ema_denials(s.conn, today=(today or on(120)).isoformat()) if i["key_parts"][0] == LINK]


@pytest.fixture(params=KINDS)
def world(request, tmp_path, ema_env):           # noqa: F811
    s, lg = _ema_world(tmp_path, request.param)

    def load(rows, svc=SVC):
        _load(s, lg, tmp_path, svc, rows)
        return s
    yield load
    lg.close()
    s.close()


def only(got: list[dict], code: str = VISIT) -> dict:
    assert len(got) == 1, [(x["title"], x["evidence"]["lines"]) for x in got]
    assert [x[0] for x in got[0]["evidence"]["lines"]] == [code]
    assert got[0]["signal"] == "EMA_DENIED"
    return got[0]


# ------------------------------------------------------------------------------------------- paid under the company's other name
@pytest.mark.parametrize("primary,by,second", [
    (DUAL, DUAL, None), (DUAL, PLAIN, None), (DUAL, ITS_MEDICAID, None), (DUAL, ITS_MEDICAID, STATE), (DUAL, PLAIN, "TRICARE EAST TEST"),
    (HUMANA_MA, HUMANA, None), (HUMANA_MA, HUMANA, STATE)])
def test_a_visit_beside_services_paid_under_the_companys_other_name_is_listed(world, primary, by, second):
    it = only(asked(world(beside_paid(primary, by, second=second))))
    assert it["title"].startswith("Not paid in EMA (the payer answered the visit and paid nothing here)")
    assert it["evidence"]["lines"][0][3] == ec.NOTHING_PAID and 0 < it["shortfall_cents"] <= 21540
    assert it["evidence"]["first_denial_posted"] == on(30).isoformat()


@pytest.mark.parametrize("primary,by,second", [
    (DUAL, STATE, STATE),               # the second insurer's payments
    (DUAL, STATE, None),                # a state's Medicaid is no plan of the company's
    (DUAL, HUMANA, None),               # another company
    (DUAL, PLAIN, PLAIN),               # the patient's second insurer is that company too: whose payment it is, nothing says
    (DUAL, ITS_MEDICAID, ITS_MEDICAID),
    (PLAIN, DUAL, None),                # a commercial plan's claim is not its company's Medicare Advantage plan's
    (P["commercial"], PLAIN, None)])
def test_a_payment_that_is_not_the_first_insurers_answers_nothing_of_the_visit(world, primary, by, second):
    assert asked(world(beside_paid(primary, by, second=second))) == []


def test_such_a_visit_still_waits_its_usual_days(world):
    s = world(beside_paid(DUAL, ITS_MEDICAID))
    assert asked(s, on(30 + ec.UNPAID_WAIT_DAYS - 1)) == []
    assert asked(s, on(30 + ec.UNPAID_WAIT_DAYS))


# ------------------------------------------------------------------------------------------- the whole charge taken off
@pytest.mark.parametrize("status", ["Resolved/Other", "Resolved/Paid", "Denied", "Payment Pending"])
@pytest.mark.parametrize("primary", [P["commercial"], P["bcbs"], HUMANA_MA, STATE])
def test_a_whole_charge_taken_off_as_the_contracts_reduction_is_asked_about(world, primary, status):
    it = only(asked(world(taken_off(primary, status=status))))
    assert it["title"].startswith("Not paid in EMA (the payer took the whole charge as the contract's reduction)"), it["title"]
    assert it["evidence"]["lines"][0][3] == ec.TAKEN_OFF and it["evidence"]["whole_off"] is True
    assert 0 < it["shortfall_cents"] <= 21540 and it["evidence"]["first_denial_posted"] == on(30).isoformat()


@pytest.mark.parametrize("svc", [dt.date(2024, 2, 29), dt.date(2025, 12, 31)])
def test_on_a_leap_day_and_at_the_years_end(world, svc):
    s = world(taken_off(svc=svc), svc)
    it = only([i for i in ec.ema_denials(s.conn, today=(svc + dt.timedelta(days=60)).isoformat()) if i["key_parts"][0] == LINK])
    assert it["evidence"]["lines"][0][1] == svc.isoformat()


def test_it_is_listed_the_day_it_is_posted(world):
    """The answer is whole: nothing of it is still to be posted."""
    assert only(asked(world(taken_off()), on(31)))


@pytest.mark.parametrize("name,rows", [
    ("another insurer's reduction", lambda: taken_off(P["commercial"], by=P["bcbs"], second=P["bcbs"])),
    ("not the whole charge", lambda: taken_off(off=CHARGE - 60)),
    ("a reduction that is no price", lambda: taken_off(reason="CO-24")),
    ("no charge to speak of", lambda: [TW.charge(LINK, cpt=VISIT, amount=1, payer=P["commercial"], **kw(P["commercial"])),
                                       TW.adj(LINK, "CO-45", 1, cpt=VISIT, posted=on(30), contractual=True, payer=P["commercial"], **kw(P["commercial"]))]),
    ("voided", lambda: taken_off(status="Inactive/Voided")),
    ("paid since", lambda: taken_off(extra=[TW.pay(LINK, "PAPER-9", 92.10, cpt=VISIT, posted=on(50), payer=P["commercial"], **kw(P["commercial"])),
                                            TW.adj(LINK, "CO-45", -92.10, cpt=VISIT, posted=on(50), contractual=True, payer=P["commercial"],
                                                   **kw(P["commercial"]))])),
    ("the second insurer paid it", lambda: taken_off(P["commercial"], second=P["bcbs"], extra=[
        TW.pay(LINK, "PAPER-9", 92.10, cpt=VISIT, posted=on(50), payer=P["bcbs"], **kw(P["commercial"], second=P["bcbs"]))])),
    ("paid on another claim", lambda: taken_off(extra=[
        TW.charge(F.link_no(5), cpt=VISIT, amount=CHARGE, payer=P["commercial"], **kw(P["commercial"])),
        TW.pay(F.link_no(5), "PAPER-9", 120.10, cpt=VISIT, posted=on(50), payer=P["commercial"], **kw(P["commercial"]))])),
    ("a service nobody pays", lambda: taken_off(code="99024")),
])
def test_what_is_no_refusal_is_not_listed(world, name, rows):
    assert asked(world(rows())) == [], name


def test_the_patient_paid_it(world):
    """Money of the patient's on the line: the amount was theirs."""
    s = world(taken_off())
    s.conn.execute("UPDATE ema_lines SET pat_paid_joined = 4000 WHERE link = ?", (LINK,))
    assert asked(s) == []


def test_a_payment_taken_back_and_the_whole_charge_written_off(world):
    """Paid, taken back, and the charge closed as a contract reduction: worth what the insurer had paid before it took it back."""
    k = kw(P["commercial"], status="Resolved/Other")
    it = only(asked(world(taken_off(extra=[TW.pay(LINK, "PAPER-6", 63.10, cpt=VISIT, posted=on(30), payer=P["commercial"], **k),
                                           TW.pay(LINK, "PAPER-10", -63.10, cpt=VISIT, posted=on(64), payer=P["commercial"], **k)]))))
    assert it["title"].startswith("Not paid in EMA (the payer took its payment back and has not paid again)")
    assert it["evidence"]["lines"][0][3] == ec.TAKEN_BACK and it["evidence"]["first_denial_posted"] == on(64).isoformat()
    assert it["shortfall_cents"] == 6310


def test_a_remittance_on_file_decides(world, tmp_path):
    s = world(taken_off())
    TW.remit(s, trace="E8-835", paid_on=on(28).isoformat(), claims=[{
        "pcn": F.claim_id(3), "lines": [(SVC.isoformat(), VISIT, CHARGE, 0, [("CO", "45", CHARGE)])]}])
    s.conn.execute("INSERT INTO ema_claim_links (claim_id, link, bill, first_seen, last_seen) VALUES (?,?,?,?,?)",
                   (F.claim_id(3), LINK, F.bill_id(3), on(28).isoformat(), on(28).isoformat()))
    s.conn.execute("UPDATE ema_lines SET bill = ?, claim_id = ?, map_method = 'ar' WHERE link = ?", (F.bill_id(3), F.claim_id(3), LINK))
    assert asked(s) == []


# ------------------------------------------------------------------------------------------- $0, no reason, everything open
@pytest.mark.parametrize("primary", [STATE, ITS_MEDICAID])
@pytest.mark.parametrize("allowed", [CHARGE, 0.0])
def test_a_medicaid_plans_zero_with_no_reason_is_asked_about(world, primary, allowed):
    it = only(asked(world(nothing_said(primary, allowed=allowed))))
    assert it["title"].startswith("Not paid in EMA (the payer answered the visit and paid nothing here)")
    assert 0 < it["shortfall_cents"] < 21540, "never the whole charge: what the plan usually pays"


@pytest.mark.parametrize("primary", [P["commercial"], P["medicare"], HUMANA_MA])
def test_at_any_other_insurer_the_whole_allowed_amount_is_the_patients_deductible(world, primary):
    assert asked(world(nothing_said(primary))) == []


def test_a_medicaid_plans_zero_is_listed_as_soon_as_modmed_shows_the_line_closed(world):
    assert only(asked(world(nothing_said(STATE)), on(31)))


@pytest.mark.parametrize("primary", [P["commercial"], HUMANA_MA, STATE])
def test_a_zero_on_a_line_modmed_does_not_show_closed_is_no_answer_yet(world, primary):
    """Denied or pending with nothing but a $0 under a check: the never-answered rule lists the claim, once."""
    s = world(nothing_said(primary, status="Denied", allowed=0.0))
    assert asked(s) == []
    TW.run(s, on(80).isoformat())
    assert [(f["signal"], f["work_state"]) for f in TW.items(s, "stale = 0 AND ema_link = ?", LINK)] == [("NO_ANSWER", "work_now")]


@pytest.mark.parametrize("name,rows", [
    ("its second insurer's zero", lambda: nothing_said(STATE, by=P["bcbs"], second=P["bcbs"])),
    ("no answer posted", lambda: [TW.charge(LINK, cpt=VISIT, amount=CHARGE, payer=P["commercial"], **kw(P["commercial"], status="Denied"))]),
    ("a zero that waits", lambda: nothing_said(P["commercial"], status="Payment Pending", allowed=0.0)),
    ("rejected before it got there", lambda: nothing_said(P["commercial"], status="Rejected", allowed=0.0)),
])
def test_a_zero_that_is_no_refusal_is_left_to_the_other_rules(world, name, rows):
    assert asked(world(rows())) == [], name


# ------------------------------------------------------------------------------------------- a payment posted as one sum
def one_sum(primary: str, rest: list[dict], *, paid: float = 145.78, charge: float = 145.78, check: str = "PAPER-8") -> list[dict]:
    """A claim whose payment a person posted on its first line, as much as the line's whole charge, and closed the others."""
    k = kw(primary, status="Resolved/Paid")
    return [TW.charge(LINK, cpt="17000", amount=charge, payer=primary, **k), TW.pay(LINK, check, paid, cpt="17000", posted=on(30), payer=primary, **k),
            *([TW.adj(LINK, "CO-45", charge - paid, cpt="17000", posted=on(30), contractual=True, payer=primary, **k)] if paid < charge else []), *rest]


CHAMPVA = "CHAMPVA Test"


@pytest.mark.parametrize("primary,rest", [
    (P["commercial"], taken_off(status="Resolved/Paid")), (CHAMPVA, taken_off(CHAMPVA, status="Resolved/Paid")), (STATE, nothing_said(STATE))],
    ids=["a commercial plan", "CHAMPVA", "a Medicaid plan's zero"])
def test_a_payment_posted_as_one_sum_says_nothing_of_the_other_lines(world, primary, rest):
    """A claim paid on paper: a person posted the whole sum on the first lines, each up to its full charge, and closed the rest. No insurer
    pays a whole charge, so what it paid for the rest is inside that sum (a CHAMPVA claim of the practice's, 1 Jan 2027)."""
    assert not asked(world(one_sum(primary, rest)), on(120))


def test_a_first_line_paid_at_its_price_leaves_the_rest_to_ask_about(world):
    assert only(asked(world(one_sum(P["commercial"], taken_off(status="Resolved/Paid"), paid=61.30)), on(120)))["evidence"]["whole_off"]


def test_the_vas_price_is_the_charge_itself(world):
    """The VA's network pays some services at the practice's own charge: that is its price, not a sum posted whole."""
    assert asked(world(one_sum(P["va"], taken_off(P["va"], status="Resolved/Paid"))), on(60))


def test_a_sum_of_another_claim_says_nothing_of_this_one(world):
    other = [dict(r) for r in one_sum(P["commercial"], [])]
    k = dict(kw(P["commercial"], status="Resolved/Paid"))
    here = taken_off(status="Resolved/Paid")
    apart = [TW.charge(LINK + 1, cpt="17000", amount=145.78, payer=P["commercial"], **k), TW.pay(LINK + 1, "PAPER-8", 145.78, cpt="17000", posted=on(30), payer=P["commercial"], **k)]
    assert other and only(asked(world([*here, *apart]), on(120)))


# ------------------------------------------------------------------------------------------- what the page says
def page(s, today: dt.date) -> tuple[dict, dict]:
    """The one item of the claim after a whole run, and its page."""
    TW.run(s, today.isoformat())
    f = next(x for x in TW.items(s, "stale = 0 AND ema_link = ?", LINK) if x["signal"] == "EMA_DENIED")
    was, s.conn.row_factory = s.conn.row_factory, sqlite3.Row
    try:
        return f, story.explain(s.conn, f["finding_id"], today=today.isoformat())
    finally:
        s.conn.row_factory = was


def words(told: dict) -> str:
    return " ".join([told["verdict"]["sentence"], told["next_step"]["action"], *told["next_step"]["steps"]])


def test_the_page_of_a_whole_charge_taken_off(world):
    f, told = page(world(taken_off()), on(60))
    assert (f["work_state"], f["state_rule"]) == ("work_now", "open")
    assert told["verdict"]["sentence"].startswith("Unpaid: Testcare Health took the whole charge ($215.40) off as the contract's reduction and allowed nothing, "
                                                  "by EMA's posting (rows ")
    assert f["state_basis"].startswith("EMA shows the whole charge taken off as the contract's reduction, no remittance on file; act by ")
    step = told["next_step"]
    assert step["action"] == ("Get the EOB: EMA shows that Testcare Health took the whole charge of 99214 off as the contract's reduction (CO-45), allowed "
                              "nothing and gave no other reason.")
    assert any(x.startswith("It shows CO-45 alone: Testcare Health has no price on file for 99214") for x in step["steps"])
    assert "Do not bill the patient: the payer put the amount on the practice (CO)." in step["steps"]
    assert "remittance posted" not in words(told) and "refused" not in words(told), "no remittance came, and nobody said it was refused"


def test_the_page_of_a_visit_beside_a_procedure_names_the_likely_reason(world):
    k = kw(P["bcbs"])
    f, told = page(world(taken_off(P["bcbs"], extra=[
        TW.charge(LINK, cpt="17110", amount=180.10, payer=P["bcbs"], **k), TW.pay(LINK, "PAPER-8", 60.10, cpt="17110", posted=on(30), payer=P["bcbs"], **k),
        TW.adj(LINK, "CO-45", 120.00, cpt="17110", posted=on(30), contractual=True, payer=P["bcbs"], **k)])), on(60))
    steps = told["next_step"]["steps"]
    assert any("if the visit note shows a problem of its own, beside 17110" in x for x in steps) and "It gives another reason: work that one." in steps


def test_the_page_of_a_payment_taken_back(world):
    k = kw(P["commercial"], status="Resolved/Other")
    f, told = page(world(taken_off(extra=[TW.pay(LINK, "PAPER-6", 63.10, cpt=VISIT, posted=on(30), payer=P["commercial"], **k),
                                          TW.pay(LINK, "PAPER-10", -63.10, cpt=VISIT, posted=on(50), payer=P["commercial"], **k)])), on(60))
    assert told["verdict"]["sentence"].startswith("Paid, then taken back: EMA shows $63.10 from Testcare Health on Apr 1, 2026, taken off again on Apr 21, 2026, and "
                                                  "nothing paid since (rows ")
    assert told["next_step"]["action"] == ("Find out why Testcare Health took its payment of 99214 back: EMA shows $63.10 posted on Apr 1, 2026 and taken off again on "
                                           "Apr 21, 2026, and nothing paid since.")
    assert f["state_basis"].startswith("EMA shows it paid and then taken back, no remittance on file; act by ")


def test_the_page_of_a_medicaid_plans_zero(world):
    f, told = page(world(nothing_said(STATE)), on(60))
    assert "Medicaid KY paid nothing for it and gave no reason, and EMA shows $215.40 still open" in told["verdict"]["sentence"]
    assert told["next_step"]["action"] == "Get the EOB for the reason: EMA shows that Medicaid KY paid nothing for 99214 and holds no reason for it."
    assert "Do not bill the patient: a Medicaid member owes nothing for it." in told["next_step"]["steps"]
    assert f["state_basis"].startswith("Not paid in EMA, no remittance on file; EMA shows it open; act by ")


def test_the_page_of_a_visit_paid_nothing_beside_a_dual_plans_payment(world):
    f, told = page(world(beside_paid(DUAL, ITS_MEDICAID, second=STATE)), on(95))
    assert "UHC Medicare Advantage paid nothing for it and gave no reason" in told["verdict"]["sentence"]
    assert "a Medicaid member" not in words(told)


def test_the_row_says_the_same_as_the_page(world):
    f, told = page(world(taken_off()), on(60))
    assert f["page_step"].startswith(told["next_step"]["action"][:60])


# ------------------------------------------------------------------------------------------- the second insurer's remittance on file
SUP = "TEST MEDIGAP LIFE"


def two_insurers(s_load, *, whose: str, status: str = "Denied", tied: bool = True, said: bool = False) -> list[dict]:
    """Medicare paid 17000 and nothing on the visit beside it, and the supplement paid its share of 17000 and nothing on the visit. Only one of the two
    remittances is on file (`whose`); ModMed holds both answers. `tied` False: that remittance names another patient's claim alone, so ModMed's claim is
    tied to no claim number. `said`: ModMed holds the reason Medicare gave."""
    medicare, k = F.PAYERS["medicare"], kw(F.PAYERS["medicare"], second=SUP, status=status)
    rows = beside_paid(medicare, medicare, second=SUP, status=status, extra=(
        TW.pay(LINK, "SUP-7", 12.80, cpt="17000", posted=on(41), payer=SUP, **k), TW.pay(LINK, "SUP-7", 0, cpt=VISIT, posted=on(41), payer=SUP, **k),
        *([TW.adj(LINK, "CO-50", CHARGE, cpt=VISIT, posted=on(30), payer=medicare, **k)] if said else [])))
    s = s_load([TW.charge(F.link_no(77), patient=3, svc=SVC)])
    name = F.x12_name(2 if tied else 1)
    day = (SVC if tied else SVC - dt.timedelta(days=9)).isoformat()
    second = [(day, "17000", 98.40, 12.80, [("OA", "23", 85.60)]), (day, VISIT, CHARGE, 0, [("OA", "96", CHARGE)])]
    first = [(day, "17000", 98.40, 51.20, [("CO", "45", 34.40), ("PR", "2", 12.80)]), (day, VISIT, CHARGE, 0, [("CO", "50", CHARGE)])]
    TW.remit(s, trace="SUP-7" if whose == "second" else "PAPER-7", paid_on=on(40 if whose == "second" else 30).isoformat(), payer=SUP if whose == "second" else "MEDICARE TEST REGION",
             status="2" if whose == "second" else "1", claims=[{"pcn": F.claim_id(66 if tied else 65), "last": name[0], "first": name[1], "lines": second if whose == "second" else first}])
    s_load(rows)
    return asked(s)


@pytest.mark.parametrize("said", [False, True], ids=["nothing said", "its reason in ModMed"])
@pytest.mark.parametrize("tied", [True, False], ids=["tied", "not tied"])
def test_the_second_insurers_remittance_says_nothing_of_what_the_first_left_unpaid(world, tied, said):
    """Medicare's own answer to the visit is on no remittance, only in ModMed. The supplement's is on file, and was read as the visit's: a visit of $43 that
    Medicare paid a month later stood on no list (June 30, 2026, run again). So too where ModMed's claim is tied to no claim number and one of its
    checks, the supplement's, is on file: that alone had set the claim aside."""
    it = only(two_insurers(world, whose="second", tied=tied, said=said))
    assert it["title"].startswith("Denied in EMA (CO-50: medical necessity)" if said else "Not paid in EMA (the payer answered the visit and paid nothing here)"), it["title"]
    assert it["evidence"]["first_denial_posted"] == on(30).isoformat() and 0 < it["shortfall_cents"] <= 21540


@pytest.mark.parametrize("said", [False, True], ids=["nothing said", "its reason in ModMed"])
@pytest.mark.parametrize("tied", [True, False], ids=["tied", "not tied"])
def test_the_first_insurers_own_remittance_decides(world, tied, said):
    """Control: with Medicare's remittance on file its refusal is that remittance's item, never a second one of ModMed's."""
    assert two_insurers(world, whose="first", tied=tied, said=said) == []
