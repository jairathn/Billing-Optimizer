"""Which answer on file is about an item's own line, and which one is about another lesion, or came from a payer that has no say: the parts of
the rules of 28 Dec 2026, each on plain rows (settled, archive_rules, detect). Invented data."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from remitwatch import archive_rules, settled
from remitwatch.detect import Detector

MEDICARE, REFUSED_BY, SUPPLEMENT, MEDICAID = "KY MEDICARE TEST", "BLUE CROSS TEST", "AARP SUPPLEMENT TEST", "KENTUCKY MEDICAID TEST"


def row(claim: str, place: int = 1, *, payer: str = MEDICARE, cfi: str = "MB", on: str = "2026-04-02", allowed: int = 12000, paid: int = 0,
        adj: list | None = None, lcn: str | None = None, mods: str = "") -> dict:
    """11402 at $300.00 on Feb 1: by default allowed at $120.00, all of it on the deductible."""
    return {"line_key": f"{claim}-{place}", "claim_key": claim, "status": "1", "code": "11402", "svc": "2026-02-01", "date": on, "payer": payer,
            "cfi": cfi, "modifiers": mods, "charge": 30000, "paid": paid, "allowed": allowed, "lcn": lcn, "cadj": [], "rmk": [], "crmk": [],
            "adj": [("PR", "1", allowed), ("CO", "45", 30000 - allowed)] if adj is None else adj}


def refused(claim: str, place: int = 1, carc: str = "96", **kw) -> dict:
    return row(claim, place, **{"payer": REFUSED_BY, "cfi": "12", "on": "2026-03-02", "allowed": 0, "adj": [("CO", carc, 30000)], **kw})


def fx(rows: list[dict], line: str = "own-1", carc: str = "96") -> dict:
    return {"item": {"line_key": line, "claim_key": line.rsplit("-", 1)[0], "procedure_code": "11402", "service_date": "2026-02-01", "carc": carc,
                     "signal": "DENIED_NONCOVERED", "category": "denial", "payer_group": "Anthem / BCBS", "payer_kind": "commercial",
                     "evidence": json.dumps({})}, "r835": {"rows": rows}}


def answers(rows: list[dict], line: str, carc: str = "96") -> list[str] | None:
    got = settled.share_processing(fx(rows, line, carc))
    return got and [x["line_key"] for x in got]


# ------------------------------------------------------------------------------------------- one lesion of several (settled)
@pytest.mark.parametrize("own, theirs", [
    ([dict(lcn="A1"), dict(lcn="A2")], [dict(lcn="A2"), dict(lcn="A1")]),       # the line control number says which, whatever the place
    ([dict(), dict(mods="59")], [dict(mods="59"), dict()]),                     # else the modifiers do
], ids=["by the line's own number", "by the modifiers"])
def test_the_other_payers_answer_of_the_same_lesion(own, theirs):
    rows = [refused("own", i + 1, **kw) for i, kw in enumerate(own)] + [row("mc", i + 1, **kw) for i, kw in enumerate(theirs)]
    assert (answers(rows, "own-1"), answers(rows, "own-2")) == (["mc-2"], ["mc-1"])


def test_lines_nothing_tells_apart_are_read_in_their_order():
    rows = [refused("own", i) for i in (1, 2, 3)] + [row("mc", 2, allowed=6000), row("mc", 1)]
    assert (answers(rows, "own-1"), answers(rows, "own-2")) == (["mc-1"], ["mc-2"])
    assert answers(rows, "own-3") is None                       # a third lesion the other payer never answered


def test_one_line_for_the_service_answers_it_whatever_it_is_called():
    assert answers([refused("own", 1, lcn="A1", mods="59"), row("mc", 7, lcn="Z9")], "own-1") == ["mc-7"]


def test_another_lesion_of_the_items_own_claim_never_answers_it():
    """Two lesions on one claim: one on the deductible, one refused. The refused one is still to be worked."""
    rows = [row("own", 1, payer=REFUSED_BY, cfi="12"), refused("own", 2)]
    assert answers(rows, "own-2") is None


def test_a_line_refused_as_a_copy_is_answered_by_the_line_it_copies():
    """Refused as a duplicate (CO-18) of the line beside it, which the payer put on the deductible: nothing is owed for the copy."""
    rows = [row("own", 1, payer=REFUSED_BY, cfi="12"), refused("own", 2, "18")]
    assert answers(rows, "own-2", "18") == ["own-1"]
    said = {}
    got = settled.applied_to_share(fx(rows, "own-2", "18"), lambda state, rule, text, proof, **kw: said.update(state=state, rule=rule, text=text) or said)
    assert (got["state"], got["rule"]) == ("done", "applied_to_patient_share") and "a copy of the claim" in got["text"], got


# ------------------------------------------------------------------------------------------- the payer that comes after (settled)
@pytest.mark.parametrize("later, counts", [
    (dict(paid=12000, adj=[("OA", "23", 18000)]), True),                                                   # the supplement paid it
    (dict(paid=0, adj=[("OA", "23", 18000), ("PR", "1", 12000)]), True),                                   # ... or left it on the patient
    (dict(paid=0, adj=[("CO", "96", 30000)]), False),                                                      # refused: the patient owes what they owed
    (dict(paid=12000, adj=[("OA", "23", 18000)], on="2026-04-01"), False),                                 # an answer given before
    (dict(payer=MEDICARE, cfi="MB", paid=0, adj=[("PR", "1", 12000), ("CO", "45", 18000)]), False),        # Medicare's own answer again
    (dict(payer=MEDICAID, cfi="MC", paid=0, adj=[("OA", "23", 30000)]), True),                             # a Medicaid plan's, whatever it says
], ids=["paid", "left on the patient", "refused", "given before", "the same payer again", "medicaid"])
def test_which_later_answer_sets_what_the_patient_owes(later, counts):
    first, y = row("mc"), row("next", **{"payer": SUPPLEMENT, "cfi": "12", "on": "2026-04-20", **later})
    got = settled.answered_after(fx([refused("own"), first, y]), first)
    assert (got is y) is counts and (counts or got is None)


def test_what_the_supplement_did_with_one_lesion_says_nothing_of_the_other():
    paid = dict(payer=SUPPLEMENT, cfi="12", on="2026-04-20", paid=12000, adj=[("OA", "23", 18000)], lcn="A1")
    rows = [refused("own", 1, lcn="A1"), refused("own", 2, lcn="A2"), row("mc", 1, lcn="A1"), row("mc", 2, lcn="A2"),
            row("next", 1, **paid), row("next", 2, payer=SUPPLEMENT, cfi="12", on="2026-04-20", adj=[("CO", "96", 30000)], lcn="A2")]
    assert settled.answered_after(fx(rows, "own-1"), rows[2])["line_key"] == "next-1"
    assert settled.answered_after(fx(rows, "own-2"), rows[3]) is None


# ------------------------------------------------------------------------------------------- lesions billed later (archive_rules, detect)
CASES = [("CB1", 5000, "59", 3, True),          # another claim, charge, modifier and count: lesions of their own
         ("CA0", 5000, "59", 3, False),         # the same claim number: the claim's own answer, whatever it counts
         ("CB1", 15000, "59", 3, False),        # the whole charge again: the same line sent again
         ("CB1", 5000, "", 3, False),           # no modifier that sets it apart: the same service
         ("CB1", 5000, "59", 15, False),        # all the units billed
         ("CB1", 5000, "59", 5, False)]         # the units left out, billed by themselves
WORDS = ["lesions of their own", "the same claim", "the whole charge", "no modifier apart", "all the units", "the units left out"]


@pytest.mark.parametrize("pcn, charge, mod, units, other", CASES, ids=WORDS)
def test_a_later_answer_about_lesions_of_its_own_never_closes_the_units_left_out(pcn, charge, mod, units, other):
    """Fifteen units billed at $150.00, ten allowed."""
    f = {"evidence": json.dumps({"units_billed": 15, "units_allowed": 10})}
    a = archive_rules.Ans(pcn="CA0", charge=15000, orig_units=15, mods=())
    x = archive_rules.Ans(pcn=pcn, charge=charge, orig_units=units, mods=(mod,) if mod else ())
    assert archive_rules._other_lesions(f, a, x) is other


@pytest.mark.parametrize("pcn, charge, mod, units, other", CASES, ids=WORDS)
def test_a_later_answer_about_lesions_of_its_own_never_replaces_the_line(pcn, charge, mod, units, other):
    det = SimpleNamespace(_units_owed=lambda l, _code: l["units"], usual_rate=lambda _l, _code: (500, None, None), paid_units_of=lambda _l: 1)
    a = dict(patient_control_number="CA0", charge_cents=15000, modifiers_list=[], procedure_code="17003", units=15, allowed_cents=5000)
    b = dict(patient_control_number=pcn, charge_cents=charge, modifiers_list=[mod] if mod else [], procedure_code="17003", units=units, allowed_cents=1500)
    assert Detector._another_line(det, a, b) is other


@pytest.mark.parametrize("by, back, on, again", [("person", 7500, "2026-05-10", True),       # the whole payment taken back after the item was closed
                                                 ("person", 5000, "2026-05-10", False),      # only the short answer itself: the closed item stands for it
                                                 ("person", 7500, "2026-04-01", False),      # taken back before the short answer
                                                 ("person", 7500, "2026-06-10", False),      # ... or after the answer that is read now
                                                 ("run", 7500, "2026-05-10", False)],        # an item the analysis closed opens again by itself
                         ids=["taken back", "the short answer itself", "before", "later", "closed by the analysis"])
def test_money_taken_back_after_a_person_closed_the_item(by, back, on, again):
    """$50.00 allowed on Apr 20 of $75.00; the item was closed as paid. The answer read now is of Jun 1."""
    x = {"line_key": "L1", "payment_date": "2026-04-20", "allowed_cents": 5000}
    gone = {"claim_status_code": "22", "payment_date": on, "allowed_cents": -back}
    det = SimpleNamespace(paid_rate_lines={"L1"} if by == "person" else set(), _svc_index=lambda: {"K": [x | {"claim_status_code": "1"}, gone]},
                          _svc_key=lambda _x: "K")
    assert Detector._paid_and_taken_back(det, x, "2026-06-01") is again
