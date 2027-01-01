"""
Money an insurer took back, condition by condition (29 Dec 2026). Like test_each_condition_of_rules_223: every condition of these small rules was
put out of action on purpose, one at a time, and where no test noticed, the case it is there for stands here. Invented rows only.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from remitwatch import answer_steps as A, detect

DOS, PAID_ON, BACK_ON = "2026-03-02", "2026-03-20", "2026-05-02"


# ------------------------------------------------------------------- why the insurer took it back
def item(**kw) -> dict:
    ev = {"taken_back": {"date": BACK_ON, "cents": 6000, "paid": {"date": PAID_ON}}, "taken_cents": 6000, **kw.pop("ev", {})}
    return {"signal": "TAKEBACK", "line_key": "L1", "procedure_code": "99213", "service_date": DOS, "payer_group": "Anthem / BCBS",
            "payer_name": "BLUE CROSS TEST", "payer_kind": "commercial", "evidence": ev, **kw}


def line(**kw) -> dict:
    return {"line_key": "L1", "svc": DOS, "code": "99213", "payer": "BLUE CROSS TEST", "status": "1", "date": PAID_ON, "paid": 6000, "adj": [], "rmk": [], "crmk": [], **kw}


def back(**kw) -> dict:
    return line(**{"line_key": "L2", "status": "22", "date": BACK_ON, "paid": -6000, "adj": [("CO", "186", -6000)], **kw})


def why(*rows, **kw) -> str | None:
    got = A.takeback_reason(item(**kw), {"r835": {"rows": list(rows)}})
    return got and got["codes"]


@pytest.mark.parametrize("name,rows,said", [
    ("the reversal's own reason", [line(), back()], "(CO-186)"),
    ("with its remark", [line(), back(rmk=["N362"])], "(CO-186 with N362)"),
    ("a remark on the claim", [line(), back(crmk=["N362"])], "(CO-186 with N362)"),
    ("a remark alone", [line(), back(adj=[], rmk=["N362"])], "(N362)"),
    ("a whole claim's reversal, no line", [line(), back(line_key=None)], None),
    ("another service's reversal", [line(), back(code="17110")], None),
    ("another day of service", [line(), back(svc="2026-03-09")], None),
    ("another insurer's reversal", [line(), back(payer="CIGNA TEST")], None),
    ("a reversal of another day", [line(), back(date="2026-04-20")], None),
    ("no reversal, an answer of that day", [line(), back(status="1", paid=0)], None),
    ("the payment had said it already", [line(adj=[("CO", "186", 100)]), back()], None),
    ("the payment's own remark", [line(rmk=["N362"]), back(rmk=["N362"])], "(CO-186)"),
    ("the payment's remark on its claim", [line(crmk=["N362"]), back(rmk=["N362"])], "(CO-186)"),
    ("an answer that paid nothing had said it", [line(), line(line_key="L0", paid=0, adj=[("CO", "186", 100)]), back()], "(CO-186)"),
    ("another reversal had said it", [line(), back(line_key="L0", date="2026-04-20"), back()], "(CO-186)"),
    ("a reason with no money", [line(), back(adj=[("CO", "186", 0)])], None),
    ("a reason nobody can read", [line(), back(adj=[("CO", "999", -6000)])], None),
    ("a remark nobody can read", [line(), back(rmk=["N99999"])], "(CO-186)"),
    ("the remark of every such payment", [line(), back(rmk=["N807"])], "(CO-186)"),
    ("two reasons", [line(), back(adj=[("CO", "186", -1000), ("OA", "18", -5000)])], "(CO-186 and OA-18)"),
    ("no reason at all", [line(), back(adj=[])], None)])
def test_the_reason_of_a_takeback_is_its_own_remittances(name, rows, said):
    assert why(*rows) == said, name


def test_the_reason_is_only_for_a_payment_taken_back():
    rows = [line(), back()]
    assert why(*rows) and why(*rows, signal="DENIED_OTHER") is None
    assert A.takeback_reason(item(), None) is None and why(*rows, ev={"taken_back": None}) is None


def test_the_reason_in_a_sentence_only_where_there_is_one():
    fx = {"r835": {"rows": [line(), back(rmk=["N362"])]}}
    assert A.takeback_why(item(), fx).startswith("Its remittance of May 2, 2026 gives the reason (CO-186 with N362): ")
    assert A.takeback_why(item(), {"r835": {"rows": [line()]}}) is None


@pytest.mark.parametrize("rmk,lapse", [(["N30"], True), (["N362"], False)])
def test_not_eligible_that_day_is_a_reason_of_its_own(rmk, lapse):
    fx = {"r835": {"rows": [line(), back(adj=[], rmk=rmk)]}, "ema": {"pays": []}}
    assert A.takeback_reason(item(), fx)["lapse"] is lapse
    step = A.takeback_step(item(), fx, "2026-09-01", "Post it.")
    assert ("Check the patient's coverage" in step["do"]) is lapse and "by Sep 1, 2026" in step["do"]
    assert A.takeback_basis(item(), fx, "Taken back")[1].startswith(": the patient was not eligible" if lapse else ": its remittance gives the reason")
    # with no day left to name, the step names none
    assert " by " not in A.takeback_step(item(), fx, None, "Post it.")["do"]


@pytest.mark.parametrize("paid", [{"date": PAID_ON}, {}])
def test_the_dispute_names_the_payment_only_where_its_day_is_known(paid):
    fx = {"r835": {"rows": [line(), back(adj=[], rmk=["N30"])]}, "ema": {"pays": []}}
    f = item(ev={"taken_back": {"date": BACK_ON, "cents": 6000, "paid": paid}})
    asked = next(s for s in A.takeback_step(f, fx, None, "Post it.")["steps"] if "proof of coverage" in s)
    assert asked.endswith("and its own payment of Mar 20, 2026." if paid else "proof of coverage."), asked


@pytest.mark.parametrize("until,refused", [("2026-09-01", BACK_ON), (None, BACK_ON), ("2026-09-01", "2026-05-09")])
def test_a_duplicate_of_the_payment_taken_back_is_asked_for_again(until, refused):
    got = {"paid": 6000, "on": PAID_ON, "back_on": BACK_ON, "refused": refused}
    step = A.pay_it_again(item(), None, got, until, "Post it.")
    assert (" by Sep 1, 2026: name" in step["steps"][0]) is bool(until) and ("dispute by" in step["steps"][0]) is bool(until)
    assert ("and on May 9, 2026 refused" in step["do"]) is (refused != BACK_ON), step["do"]


# ------------------------------------------------------------------- the day EMA posted it
@pytest.mark.parametrize("name,pays,day", [
    ("posted whole", [(-6000, "2026-05-05")], "2026-05-05"),
    ("in two parts, the last day", [(-4000, "2026-05-05"), (-2000, "2026-05-09")], "2026-05-09"),
    ("on the very day", [(-6000, BACK_ON)], BACK_ON),
    ("before it was taken: another takeback", [(-6000, "2026-05-01")], None),
    ("only a part", [(-4000, "2026-05-05")], None),
    ("a payment since", [(6000, "2026-05-05")], None),
    ("a payment beside it says nothing", [(-6000, "2026-05-05"), (3000, "2026-05-20")], "2026-05-05"),
    ("nothing posted", [], None)])
def test_the_day_ema_posted_a_takeback(name, pays, day):
    fx = {"ema": {"pays": [{"cents": c, "posted": on} for c, on in pays]}}
    assert A.takeback_posted(item(), fx) == day, name


def test_a_takeback_of_no_known_amount_is_never_posted():
    fx = {"ema": {"pays": [{"cents": -6000, "posted": "2026-05-05"}]}}
    assert A.takeback_posted(item(ev={"taken_back": {"date": BACK_ON, "cents": 0}, "taken_cents": 0}), fx) is None
    assert A.takeback_posted(item(), None) is None and A.takeback_posted(item(ev={"taken_back": None}), fx) is None


# ------------------------------------------------------------------- which service an entry for the whole claim is about
def pay_line(key: str, paid: int, **kw) -> dict:
    return {"line_key": key, "claim_key": "C1", "patient_control_number": "AB12CDEF3C017", "payment_date": PAID_ON, "procedure_code": "11102", "service_date": DOS,
            "payer_group": "G", "paid_cents": paid, **kw}


def later_answer(**kw) -> dict:
    """A later answer to the claim that pays nothing for 11102 and says $55 of it was paid before (B13)."""
    return pay_line("N1", 0, **{"claim_key": "C2", "payment_date": "2026-04-20", **kw})


def told(cents: int, paid: list, *, left=None, kept=None, later=()) -> list[str]:
    adj = {**{k: [("CO", "253", v)] for k, v in (kept or {}).items()}, "N1": [("CO", "B13", 5500)]}
    stub = SimpleNamespace(adj=adj, _bills_index=lambda: {detect.bill_of("AB12CDEF3C017"): [*paid, *later]})
    return [x["line_key"] for x in detect.Detector._told_by_amount(stub, paid, left or {x["line_key"]: x["paid_cents"] for x in paid}, cents)]


TWO = [pay_line("P1", 9800), pay_line("P2", 4900, procedure_code="99213")]


@pytest.mark.parametrize("name,cents,kw,want", [
    ("the payment and the cut kept of it", 10000, {"kept": {"P1": 200, "P2": 100}}, ["P1"]),
    ("no cut was kept", 9800, {}, []),
    ("part of it is gone already", 6000, {"kept": {"P1": 200}, "left": {"P1": 5800, "P2": 4900}}, []),
    ("two payments fit", 5000, {"kept": {"P2": 100, "P3": 100}}, []),
    ("what a later answer lowered it by", 4300, {"later": [later_answer()]}, ["P1"]),
    ("another claim's later answer", 4300, {"later": [later_answer(patient_control_number="AB12CDEF3C024")]}, []),
    ("the same claim's own answer", 4300, {"later": [later_answer(claim_key="C1")]}, []),
    ("an earlier answer", 4300, {"later": [later_answer(payment_date="2026-03-01")]}, []),
    ("an answer of the same day", 4300, {"later": [later_answer(payment_date=PAID_ON)]}, []),
    ("another service's answer", 4300, {"later": [later_answer(procedure_code="17000")]}, []),
    ("another day's answer", 4300, {"later": [later_answer(service_date="2026-03-09")]}, []),
    ("another insurer's answer", 4300, {"later": [later_answer(payer_group="H")]}, []),
    ("an answer that paid again", 4300, {"later": [later_answer(paid_cents=100)]}, []),
    ("an answer that says nothing of a payment before", 4300, {"later": [later_answer(line_key="N2")]}, []),
    ("a payment's own amount is not read here", 9800, {"later": [later_answer(line_key="N2")]}, []),
    ("the cut kept comes before a later answer", 5100, {"kept": {"P2": 200}, "left": {"P1": 10600, "P2": 4900}, "later": [later_answer()]}, ["P2"]),
    ("not by exactly that", 4200, {"later": [later_answer()]}, []),
    ("a cent short of the payment: its pieces, each rounded", 9799, {}, ["P1"]),
    ("two cents over it", 9802, {}, ["P1"]),
    ("three cents short", 9797, {}, []),
    ("a cent short of what was allowed", 9999, {"kept": {"P1": 200}}, ["P1"]),
    ("a cent short of a payment part of which is gone", 5799, {"left": {"P1": 5800, "P2": 4900}}, []),
    ("a cent from two payments", 4899, {"kept": {"P3": 100}}, []),
    ("what was allowed, to the cent, comes before a payment a cent away", 9800, {"kept": {"P2": 200}, "left": {"P1": 9801, "P2": 9600}, "paid": {"P1": 9801, "P2": 9600}}, ["P2"]),
    ("a dollar or less", 99, {"left": {"P1": 100, "P2": 4900}, "paid": {"P1": 100}}, [])])
def test_the_service_an_amount_names(name, cents, kw, want):
    paid = [*TWO, pay_line("P3", 4900, procedure_code="17110")] if "P3" in (kw.get("kept") or {}) else TWO
    now = kw.pop("paid", {}) if "paid" in kw else {}
    paid = [dict(x, paid_cents=now.get(x["line_key"], x["paid_cents"])) for x in paid]
    assert told(cents, paid, **kw) == want, name


# ------------------------------------------------------------------- the day's main procedure, paid in a later answer
def ranked(p: dict, other: dict) -> int:
    second = other.pop("second", False)
    mine = pay_line("P1", 6000, **{"allowed_cents": 7500, "surg_rank": 1, "modifiers": "", **p})
    x = pay_line("P2", 20000, **{"claim_key": "C2", "procedure_code": "14040", "allowed_cents": 25000, "modifiers": "", **other})
    stub = SimpleNamespace(standing={"P1": 6000, "P2": x["paid_cents"]}, _bills_index=lambda: {detect.bill_of(mine["patient_control_number"]): [mine, x]},
                           _second_plan=lambda key: second and key == "P2", _same_plan=lambda a, b: detect.Detector._same_plan(stub, a, b))
    return detect.Detector._beside_a_dearer(stub, mine)["surg_rank"]


@pytest.mark.parametrize("name,p,other,rank", [
    ("a dearer surgery paid later", {}, {}, 2),
    ("it was a later procedure already", {"surg_rank": 3}, {}, 3),
    ("a visit is no procedure", {"procedure_code": "99213"}, {}, 1),
    ("an add-on code has no rank", {"procedure_code": "17312"}, {}, 1),
    ("on the same claim: ranked there already", {}, {"claim_key": "C1"}, 1),
    ("on another day", {}, {"service_date": "2026-03-09"}, 1),
    ("the same code again", {}, {"procedure_code": "11102"}, 1),
    ("beside a visit", {}, {"procedure_code": "99215"}, 1),
    ("beside an add-on code", {}, {"procedure_code": "17312"}, 1),
    ("another insurer's payment", {}, {"payer_group": "H"}, 1),
    ("the payment of the patient's other plan with it", {}, {"second": True}, 1),
    ("paid and taken back since", {}, {"paid_cents": 0}, 1),
    ("a cheaper one", {}, {"allowed_cents": 5000}, 1)])
def test_a_procedure_beside_a_dearer_one_paid_later_is_the_days_second(name, p, other, rank):
    assert ranked(p, other) == rank, name
