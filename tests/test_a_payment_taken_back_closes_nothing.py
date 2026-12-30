"""A payment the payer took back since never closes the work it had answered (30 Dec 2026). Five services of one visit, about $450, were refused, sent
again on a corrected claim, paid, and withheld in full from a later check: their items stood as "the work was answered with a payment", because what
closes an item by a payment knew the payer's reversals only, never the recoupments a remittance carries as entries of the check (WO). Where a biller
had marked the item Sent, the page said that the payer had paid, and to close it."""
from __future__ import annotations

import json

import pytest

from remitwatch import actions, answer_steps, hindsight, second_payer, settled, story
from remitwatch import states as S
from tests.review3.r3helpers import clm, sv
from tests.test_837_sends import send
from tests.test_features import clean_visits
from tests.test_fx_837 import clm837
from tests.test_fx_ledger import World

PCN = "CB0000410C017"
DOS, REFUSED, SENT, PAID, BACK, AGAIN, AGAIN_BACK, TODAY = ("20260401", "20260420", "20260601", "20260622", "20261005", "20261102", "20261116",
                                                            "2026-12-01")
CHARGE, PRICE = "223.65", "117.60"


@pytest.fixture(params=["file", "compact"])
def w(request, tmp_path):
    got = World(tmp_path, request.param)
    got.remit(clean_visits(1, 25, "99214", CHARGE, PRICE), "20260301")
    yield got
    got.store.close()


def _line(code: str, amount: str = PRICE, sign: str = "", charge: str = CHARGE) -> str:
    cut = f"CAS*CO*45*{sign}{float(charge) - float(amount):.2f}~"
    return sv(code, f"{sign}{charge}", f"{sign}{amount}", -1 if sign else 1, cut, DOS, allowed=f"{sign}{amount}")


def _paid(amount: str = PRICE, ctl: str = "PC2", sign: str = "") -> str:
    return clm(PCN, "22" if sign else "1", f"{sign}{CHARGE}", f"{sign}{amount}", _line("99214", amount, sign), payer_ctl=ctl, dos=DOS)


def _withheld(w, day: str, amount: str) -> None:
    """The next check, for another patient's visit, with the claim's money kept out of it."""
    other = clm("CB0000999C017", "1", CHARGE, PRICE, sv("99214", CHARGE, PRICE, 1, "CAS*CO*45*106.05~", "20260920", allowed=PRICE), payer_ctl="PC9",
                dos="20260920")
    w.remit([other], day, plb=f"PLB*1777777772*20261231*WO:{PCN}*{amount}~")


def _refused(w, *codes: str, charge: str = CHARGE) -> None:
    lines = [sv(c, charge, "0.00", 1, f"CAS*CO*197*{charge}~", DOS) for c in codes]
    w.remit([clm(PCN, "1", f"{len(codes) * float(charge):.2f}", "0.00", "".join(lines), payer_ctl="PC1", dos=DOS)], REFUSED)


def _worked(w, tmp_path, by: str) -> None:
    """The work on the refusal: a corrected claim in the claim files, a biller's mark on the item, or none on record."""
    if by == "file":
        send(w.store, tmp_path, [clm837(PCN, [("99214", 223.65, DOS)], freq="7")], SENT)
    elif by == "person":
        (f,) = _mine(w)
        actions.apply_status(w.store.conn, f["finding_id"], "appealed", "sent", actor="Biller One", at="2026-06-01T15:00:00+00:00")
        w.store.conn.commit()


def _mine(w) -> list[dict]:
    return [f for f in w.rows("COALESCE(stale, 0) = 0") if f["patient_control_number"] == PCN]


def _page(w, f: dict) -> dict:
    return story.explain(w.store.conn, f["finding_id"], today=TODAY)


# what became of the $117.60 the payer paid on the work: the steps since, whether the refusal is work again, and what stands beside it
SINCE = {
    "never taken back": ([], False, []),
    "all of it, withheld": ([("withheld", BACK, PRICE)], True, []),
    "all of it, reversed": ([("reversed", BACK, PRICE)], True, []),
    "half of it, withheld": ([("withheld", BACK, "58.80")], False, [("TAKEBACK", 5880)]),
    "a little of it, withheld": ([("withheld", BACK, "12.00")], False, [("TAKEBACK", 1200)]),
    "withheld, then paid again": ([("withheld", BACK, PRICE), ("paid", AGAIN, PRICE)], False, []),
    "withheld, paid again, withheld again": ([("withheld", BACK, PRICE), ("paid", AGAIN, PRICE), ("withheld", AGAIN_BACK, PRICE)], True, []),
}


def _then(w, steps: list[tuple]) -> None:
    for kind, day, amount in steps:
        if kind == "withheld":
            _withheld(w, day, amount)
        elif kind == "reversed":
            w.remit([_paid(amount, sign="-")], day)
        else:
            w.remit([_paid(amount, ctl="PC3")], day)


@pytest.mark.parametrize("by", ["file", "person", "nobody"])
@pytest.mark.parametrize("case", SINCE)
def test_money_the_payer_took_back_is_work_again(w, tmp_path, case, by):
    steps, work, beside = SINCE[case]
    _refused(w, "99214")
    w.run("r0", today="2026-05-10")
    _worked(w, tmp_path, by)
    w.remit([_paid()], PAID)
    _then(w, steps)
    w.run("r1", today=TODAY)
    got = _mine(w)
    (f,) = [x for x in got if x["signal"] == "DENIED_AUTH"]
    assert sorted((x["signal"], x["shortfall_cents"]) for x in got if x is not f) == beside
    assert all(x["work_state"] == "work_now" for x in got if x is not f)
    page = _page(w, f)
    if not work:
        assert f["work_state"] == "done", (f["state_rule"], f["state_basis"])
        assert page["state"]["work_state"] == "done"
        return
    assert (f["work_state"], f["shortfall_cents"]) == ("work_now", 11760), (f["state_rule"], f["state_basis"])
    assert page["state"]["work_state"] == "work_now"
    last_paid, gone = ("Nov 2, 2026", "Nov 16, 2026") if len(steps) == 3 else ("Jun 22, 2026", "Oct 5, 2026")
    act, says = page["next_step"]["action"], page["verdict"]["sentence"]
    assert f"it paid 99214 $117.60 on {last_paid}, took the payment back on {gone}" in act, act
    assert "Close the item" not in act and "nobody has worked it" not in says + f["state_basis"]
    # the payer's window counts from the day it took the money back
    assert f["appeal_deadline"] == f"2028-{'11-16' if len(steps) == 3 else '10-05'}"
    # and the newest answer is named as what it was
    if by == "nobody":
        assert "Paid, then taken back" in says, says
    else:
        did = "reversed its answer" if steps[0][0] == "reversed" else "took back the $117.60 it had paid"
        assert f"the payer answered on {gone} ({did})" in f["state_basis"], f["state_basis"]


@pytest.mark.parametrize("back", [True, False])
def test_every_line_of_the_visit_is_work_again(w, tmp_path, back):
    """The visit that showed it: the same service on two lines of the claim, both refused, both paid on the corrected claim, all of it withheld. Each
    line's item had the other line's payment beside its own."""
    w.remit(clean_visits(30, 25, "77436", "190.00", "63.20"), "20260302")
    _refused(w, "77436", "77436", charge="190.00")
    w.run("r0", today="2026-05-10")
    send(w.store, tmp_path, [clm837(PCN, [("77436", 190.0, DOS), ("77436", 190.0, DOS)], freq="7")], SENT)
    w.remit([clm(PCN, "1", "380.00", "126.40", _line("77436", "63.20", charge="190.00") * 2, payer_ctl="PC2", dos=DOS)], PAID)
    if back:
        _withheld(w, BACK, "126.40")
    w.run("r1", today=TODAY)
    got = [(f["work_state"], f["shortfall_cents"]) for f in _mine(w)]
    assert got == [("work_now" if back else "done", 6320)] * 2, [(f["state_rule"], f["state_basis"]) for f in _mine(w)]
    for f in _mine(w) if back else []:
        act = _page(w, f)["next_step"]["action"]
        assert act == ("Ask Anthem / BCBS why it took its payment back, then dispute the takeback by Oct 5, 2028: it paid 77436 $63.20 on Jun 22, 2026, "
                       "took the payment back on Oct 5, 2026 and left it refused (CO-197).")


def test_a_refusal_given_with_the_takeback_keeps_its_own_step_and_names_the_payment(w):
    """Paid first, then taken back and refused for no authorization on one remittance: that reason is what the payer says now, so its step leads, and
    the payer's own payment is part of the argument."""
    w.remit([_paid(ctl="PC1")], REFUSED)
    w.remit([_paid(ctl="PC1", sign="-"),
             clm(PCN, "1", CHARGE, "0.00", sv("99214", CHARGE, "0.00", 1, f"CAS*CO*197*{CHARGE}~", DOS), payer_ctl="PC2", dos=DOS)], BACK)
    w.run("r1", today=TODAY)
    (f,) = _mine(w)
    step = _page(w, f)["next_step"]
    assert (f["signal"], f["work_state"]) == ("DENIED_AUTH", "work_now")
    assert "an office visit seldom needs an authorization of its own" in step["action"], step["action"]
    assert step["steps"][0].startswith("Anthem / BCBS paid it $117.60 on Apr 20, 2026 and took the payment back on Oct 5, 2026: ask why"), step["steps"]


# ------------------------------------------------------------------ what each reader of a payment does with one that was taken back
def _row(key: str, on: str, *, payer: str = "ANTHEM", paid: int = 0, code: str = "99213", status: str = "1", adj: tuple = (), **kw) -> dict:
    return {"line_key": key, "claim_key": "c" + key, "date": on, "payer": payer, "status": status, "code": code, "ocode": None, "svc": "2026-04-01",
            "paid": paid, "charge": 20000, "allowed": paid or None, "adj": [list(a) for a in adj], "cadj": [], "rmk": [], "crmk": [], "tk": "t" + key,
            "pcn": PCN, "pccn": None, "taken": 0, "taken_listed": 0, "taken_on": None, "reversed_by": None, **kw}


def _facts(item: dict, *rows: dict, **kw) -> dict:
    return {"item": {"finding_id": "f1", "category": "denial", "signal": "DENIED_OTHER", "procedure_code": "99213", "service_date": "2026-04-01",
                     "payment_date": "2026-04-20", "line_key": "mine", "claim_key": "cmine", "patient_control_number": PCN, "payer_group": "Anthem / BCBS",
                     "payer_kind": "commercial", "evidence": "{}", "expected_cents": 10000, "shortfall_cents": 10000, **item},
            "r835": {"rows": list(rows), "day_rows": [], "bill_rows": [], "plb": []}, "ema": {"lines": [], "pays": [], "reasons": [], "claim_lines": []},
            "s837": [], "ar": [], "rw": {"events": [], "faxes": [], "report": None}, "ctx": {}, **kw}


MINE = _row("mine", "2026-04-20", adj=(("CO", "109", 20000),))
BACK_SINCE = {"it stands": ({}, 10000), "all taken back": ({"taken": 10000, "taken_on": "2026-10-05"}, None),
              "part taken back": ({"taken": 2500, "taken_on": "2026-10-05"}, 7500),
              "taken back on an item of its own": ({"taken": 10000, "taken_on": "2026-10-05", "taken_listed": 1}, 10000),
              "taken back, carried by another refusal": ({"taken": 10000, "taken_on": "2026-10-05", "taken_listed": 2}, 10000)}


@pytest.mark.parametrize("case", BACK_SINCE)
def test_what_is_left_of_a_payment(case):
    was, left = BACK_SINCE[case]
    fx = _facts({}, MINE, _row("p", "2026-06-01", paid=10000, **was))
    got = [x["paid"] for x in S.still_paid(fx, fx["r835"]["rows"]) if x["line_key"] == "p"]
    assert got == ([] if left is None else [left])
    # the item that carries the takeback itself never counts that payment
    fx = _facts({"evidence": json.dumps({"taken_back_lines": ["p"]})}, MINE, _row("p", "2026-06-01", paid=10000, **was))
    assert [x["line_key"] for x in S.still_paid(fx, fx["r835"]["rows"])] == ["mine"]
    assert [x["line_key"] for x in S.recouped(fx["item"], fx["r835"]["rows"])] == ["p"]


@pytest.mark.parametrize("case", BACK_SINCE)
def test_another_medicare_contractors_payment_closes_only_while_it_stands(case):
    was, left = BACK_SINCE[case]
    item = {"payer_group": "Medicare KY (CGS J15)", "payer_kind": "medicare", "payer_name": "KY MEDICARE TEST"}
    mine = dict(MINE, payer="KY MEDICARE TEST")
    got = S.paid_by_another_contractor(_facts(item, mine, _row("p", "2026-06-01", payer="RAILROAD MEDICARE TEST", paid=10000, **was)))
    assert (got or {}).get("cents") == left


@pytest.mark.parametrize("case", BACK_SINCE)
def test_what_the_patient_owes_counts_only_money_still_held(case):
    was, left = BACK_SINCE[case]
    mine = dict(MINE, adj=[["PR", "1", 20000]])
    fx = _facts({"payer_kind": "commercial"}, mine, _row("p", "2026-06-01", payer="TESTGAP SUPPLEMENT", paid=10000, status="2", **was))
    share = S.patient_share(fx)
    assert (share["paid"], share["cents"]) == (left or 0, 20000 - (left or 0))
    got = S.next_payer_answer(fx)
    assert (got or {}).get("paid") == left
    # and what a later payer's answer leaves of the first one's share
    fx = _facts({"line_key": "mine"}, mine, _row("p", "2026-06-01", payer="TESTGAP SUPPLEMENT", paid=10000, status="2", **was))
    got = settled.answered_after(fx, mine)
    assert (got or {}).get("paid") == left


@pytest.mark.parametrize("case", BACK_SINCE)
def test_the_new_code_answers_the_old_one_only_while_its_payment_stands(case):
    """The practice billed the service again under another code of its family, and the payer paid that one."""
    was, left = BACK_SINCE[case]
    fx = _facts({}, MINE, _row("p", "2026-06-20", code="99212", paid=10000, **was),
                s837=[{"bill": PCN[:9], "key": "s1", "claim_id": PCN, "date": "2026-06-01", "freq": "7", "payer_id": "ANTHM", "payer": "ANTHEM",
                       "services": {("2026-04-01", "99212")}, "resp": "P"}])
    got = settled._recode_of(fx, "99213", "2026-04-01")
    assert (got["paid"]["paid"] if got else None) == left


@pytest.mark.parametrize("case", BACK_SINCE)
def test_a_share_paid_on_another_line_is_none_once_it_went_back(case):
    """The second insurer refused this line and paid the claim's whole share on another one: nothing is owed only while it keeps that payment."""
    was, _left = BACK_SINCE[case]
    item = {"payer_group": "Medicare Supplement carriers", "payer_kind": "supplement", "payer_name": "TESTGAP SUPPLEMENT"}
    first = [_row("a", "2026-04-10", payer="KY MEDICARE TEST", paid=8000, adj=(("PR", "2", 4000),)),
             _row("b", "2026-04-10", payer="KY MEDICARE TEST", paid=12000, code="17110", adj=(("PR", "2", 6000),))]
    second = [_row("mine", "2026-04-20", payer="TESTGAP SUPPLEMENT", status="2", adj=(("OA", "23", 20000),)),
              _row("p", "2026-04-20", payer="TESTGAP SUPPLEMENT", status="2", code="17110", paid=10000, claim_key="cmine", **was)]
    got = second_payer._paid_the_claims_share(_facts(item, *first, *second), 4000)
    assert (got is not None) == (case not in ("all taken back", "part taken back")), got


def test_the_trace_names_a_payment_kept_back():
    fx = _facts({}, MINE, _row("p", "2026-06-01", paid=10000, taken=10000, taken_on="2026-10-05"))
    a = S._payer_answers_after(fx, "2026-04-20")[-1]
    assert (a["date"], a["status"], a["kept"], a["paid"]) == ("2026-10-05", "22", 10000, 0)
    assert S.answer_did(a) == "took back the $100.00 it had paid"
    assert hindsight._answer_words(a) == "Anthem / BCBS took back the $100.00 it had paid on Oct 5, 2026"
    # one the payer kept only a part of is a payment still
    fx = _facts({}, MINE, _row("p", "2026-06-01", paid=10000, taken=2500, taken_on="2026-10-05"))
    assert S._payer_answers_after(fx, "2026-04-20")[-1]["paid"] == 10000
    # nor one whose takeback has an item of its own, or that went back before the day asked about
    fx = _facts({}, MINE, _row("p", "2026-06-01", paid=10000, taken=10000, taken_on="2026-10-05", taken_listed=1))
    assert [x["date"] for x in S._payer_answers_after(fx, "2026-04-20")] == ["2026-06-01"]
    fx = _facts({}, MINE, _row("p", "2026-06-01", paid=10000, taken=10000, taken_on="2026-10-05"))
    assert S._payer_answers_after(fx, "2026-10-05") == []


def test_the_step_counts_every_line_of_the_service_as_taken_back():
    rows = [MINE, _row("p", "2026-06-01", paid=10000, taken=10000, taken_on="2026-10-05"), _row("q", "2026-06-01", paid=10000, taken=10000, taken_on="2026-10-12")]
    fx = _facts({}, *rows)
    got = answer_steps.taken_back(fx["item"], fx)
    assert (got["paid"], got["on"], got["back_on"], got["kept"], got["since"]) == (10000, "2026-06-01", "2026-10-12", True, True)
    # while the other line's payment stands, the service is paid
    rows[2]["taken"] = 0
    assert answer_steps.taken_back(fx["item"], fx) is None
