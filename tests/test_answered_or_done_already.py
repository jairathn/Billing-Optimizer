"""Three shapes of the owner's hand read of every listed claim (24 Dec 2026) whose work was done, or that were no denial.

1. Medicare returned a claim as unprocessable (MA130: no decision, no appeal; only a new claim). The practice had sent its
   new claim to the insurer that is first: it waits for that insurer.
2. The second insurer had answered the claim in full: it paid nothing and left the share on the patient. The first insurer
   repriced the claim months later, the practice sent the second one a copy, and the copy was refused (CO-129, OA-18). The
   page listed the refusal of the copy as a denial.
3. A plan said the patient had no coverage on the date (PR-200), the claim was sent again, and it said so again. Its first
   answer leaves the list as the patient's (the owner's decision of 7 Dec 2026); the second one brought it back.

Invented data only, on the file store and the compact image.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tests import ema_fixtures as F
from tests import test_states as TS
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_sent_again_without_a_fix import _send, dd
from tests.test_states import adj, charge, item, later, ledger, line_key, ln, load, remit  # noqa: F401
from tests.test_unprocessable_no_later_window import MA130

DAY = dd(0)


# ------------------------------------------------------------------------------- 1. returned, and billed to the first plan
def _returned(s, *, basis: str = MA130, resp: str = "P", payer: str = "PLANCO HEALTH", day: int = 22, carc: str = "16",
              lines=(("99213", "", 1),)) -> None:
    _send(s, dd(9), lines=(("99213", "", 1),), payer="MEDICARE IN", pid="15102")
    _send(s, dd(day), lines=lines, resp=resp, payer=payer, pid="PLAN1")
    tk = remit(s, trace=F.check_no(1), paid_on=dd(16), payer="MEDICARE IN", claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": dd(9), "lines": [ln("99213", 180, 0, [("CO", carc, 180)], svc=DAY, lcn="1")]}])
    item(s, signal="DENIED_MISSING_INFO", category="denial", carc=carc, rarc="N382", actionable="correct_and_resubmit",
         procedure_code="99213", billed_code="99213", charge_cents=18000, expected_cents=6500, shortfall_cents=6500,
         payment_date=dd(16), service_date=DAY, payer_name="MEDICARE IN", payer_group="Medicare IN (WPS J8)", payer_kind="medicare",
         appeal_deadline=dd(365), deadline_basis=basis, evidence={"carc_group": "CO"}, line_key=line_key(s, tk), claim_key=f"{tk}-0",
         transaction_key=tk)


def test_a_new_claim_to_the_insurer_that_is_first_is_the_work_of_a_returned_claim(store):
    _returned(store)
    x = TS.state(store, today=dd(30))
    assert (x["work_state"], x["rule"]) == ("waiting", "work_waiting"), (x["work_state"], x["rule"], x["state_basis"])
    assert "Billed to " in x["state_basis"], x["state_basis"]


def test_past_that_insurers_usual_time_it_is_followed_up(store):
    _returned(store)
    x = TS.state(store, today=dd(120))
    assert (x["work_state"], x["rule"]) == ("work_now", "follow_up_due"), (x["work_state"], x["rule"], x["state_basis"])


@pytest.mark.parametrize("case", ["as the second payer", "before the answer", "another service", "a decided denial"])
def test_what_is_no_such_new_claim_leaves_the_refusal_to_work(store, case):
    _returned(store, **{"as the second payer": dict(resp="S"), "before the answer": dict(day=12),
                        "another service": dict(lines=(("11102", "", 1),)),
                        "a decided denial": dict(basis="Medicare: 120 days to a redetermination")}[case])
    x = TS.state(store, today=dd(30))
    assert (x["work_state"], x["rule"]) == ("work_now", "open"), (x["work_state"], x["rule"], x["state_basis"])


# ------------------------------------------------------------------------------- 2. the copy of a claim already answered
SECOND = dict(payer_name="PLANCO HEALTH", payer_group="Planco Health", payer_kind="commercial")


def _second(s, *, earlier: list | None = None, refusal: list | None = None, later: list | None = None, carc: str = "129",
            who: str = "PLANCO HEALTH", kind: dict | None = None, paid: int = 0) -> None:
    """Day 28: the first insurer paid 224.22 and left 57.20. Day 63: the second one's own answer (`earlier`). Day 300: the
    first insurer repriced (68.96 left). Day 336: the refusal of the copy, the item; `later`: an answer of day 364."""
    remit(s, trace=F.check_no(1), paid_on=dd(28), payer="FIRSTCO INSURANCE", claims=[
        {"pcn": F.claim_id(1), "status": "19", "lines": [ln("99213", 286, 224.22, [("CO", "253", 4.58), ("PR", "2", 57.20)], svc=DAY, lcn="1")]}])
    remit(s, trace=F.check_no(2), paid_on=dd(63), payer=who, claims=[
        {"pcn": F.claim_id(1), "status": "2", "lines": [ln("99213", 286, paid, earlier or [("PR", "2", 57.20), ("OA", "23", 228.80)], svc=DAY, lcn="1")]}])
    remit(s, trace=F.check_no(3), paid_on=dd(300), payer="FIRSTCO INSURANCE", claims=[
        {"pcn": F.claim_id(1), "status": "19", "lines": [ln("99213", 344.80, 270.32, [("CO", "253", 5.52), ("PR", "2", 68.96)], svc=DAY, lcn="1")]}])
    tk = remit(s, trace=F.check_no(4), paid_on=dd(336), payer="PLANCO HEALTH", claims=[
        {"pcn": F.claim_id(1), "status": "2", "lines": [ln("99213", 344.80, 0, refusal or [("CO", carc, 68.96), ("OA", "23", 275.84)], svc=DAY, lcn="1")]}])
    if later:
        remit(s, trace=F.check_no(5), paid_on=dd(364), payer="PLANCO HEALTH", claims=[
            {"pcn": F.claim_id(1), "status": "2", "lines": [ln("99213", 344.80, later[1], later[0], svc=DAY, lcn="1")]}])
    item(s, signal="DENIED_OTHER", category="denial", carc=carc, actionable="appeal", procedure_code="99213", billed_code="99213",
         charge_cents=34480, expected_cents=6896, shortfall_cents=1176, payment_date=dd(336), service_date=DAY,
         appeal_deadline=dd(700), evidence={"carc_group": "CO"}, line_key=line_key(s, tk), claim_key=f"{tk}-0", transaction_key=tk,
         **(kind or SECOND))


@pytest.mark.parametrize("carc,later", [("129", None), ("18", None), ("129", ([("OA", "18", 57.20), ("OA", "23", 287.60)], 0))])
def test_a_refused_copy_of_an_answered_share_is_no_denial(store, carc, later):
    _second(store, carc=carc, later=later)
    x = TS.state(store, today=dd(400))
    assert (x["work_state"], x["rule"]) == ("done", "share_already_answered"), (x["work_state"], x["rule"], x["state_basis"])
    assert "left $57.20 on the patient (PR-2)" in x["state_basis"] and "nothing to recover" in x["state_basis"], x["state_basis"]
    assert [r["date"] for r in x["evidence"]] == [dd(63), dd(336)], x["evidence"]


@pytest.mark.parametrize("case", ["refused then too", "another reason", "paid since", "another plan's answer", "a Medicaid plan", "it paid part",
                                  "no benefit of the plan", "it waited for the patient"])
def test_a_share_the_plan_never_left_on_the_patient_stays_listed(store, case):
    _second(store, **{"refused then too": dict(earlier=[("CO", "16", 57.20), ("OA", "23", 228.80)]),
                      "another reason": dict(refusal=[("CO", "252", 68.96), ("OA", "23", 275.84)], carc="252"),
                      "paid since": dict(later=([("OA", "23", 275.84), ("CO", "45", 28.96)], 40)),
                      "another plan's answer": dict(who="THIRDCO LIFE"),
                      "a Medicaid plan": dict(kind=dict(SECOND, payer_kind="medicaid")),
                      "it paid part": dict(earlier=[("PR", "2", 27.20), ("OA", "23", 228.80)], paid=30),
                      # the first insurer had refused the service, so these answered no share: its new answer is news to them
                      "no benefit of the plan": dict(earlier=[("PR", "204", 286)], carc="18"),
                      "it waited for the patient": dict(earlier=[("PR", "227", 286)], carc="18")}[case])
    x = TS.state(store, today=dd(400))
    assert x["rule"] != "share_already_answered", (x["work_state"], x["rule"], x["state_basis"])


@pytest.mark.parametrize("earlier, listed", [([("OA", "23", 228.80), ("CO", "45", 57.20)], False), ([("OA", "23", 286)], False),
                                             ([("CO", "45", 286)], True), ([("OA", "23", 228.80), ("OA", "18", 57.20)], True)],
                         ids=["the first payer's result and a contract cut", "the first payer's result alone", "no word of the first payer",
                              "refused as a copy then too"])
def test_a_copy_refused_after_the_second_payer_answered_at_nothing_is_no_denial(store, earlier, listed):
    """The second payer applied the first one's payment and paid nothing, with no reason of its own (OA-23 and a contract cut): that is its
    answer of the claim. The copies it refused as duplicates later ask nothing of it (two rows of the hand read of 24 Dec 2026)."""
    _second(store, earlier=earlier, carc="18")
    x = TS.state(store, today=dd(400))
    if listed:
        assert x["rule"] != "share_already_answered", (x["work_state"], x["rule"], x["state_basis"])
        return
    assert (x["work_state"], x["rule"]) == ("done", "share_already_answered"), (x["work_state"], x["rule"], x["state_basis"])
    assert "applied the first payer's result and paid nothing (OA-23)" in x["state_basis"] and "nothing to recover" in x["state_basis"], x["state_basis"]
    assert "on the patient" not in x["state_basis"], x["state_basis"]
    assert [r["date"] for r in x["evidence"]] == [dd(63), dd(336)], x["evidence"]


# ------------------------------------------------------------------------- 2b. the copy went out under another claim id
from tests.test_expected_amounts import DOS, KINDS, World, usual  # noqa: E402
from tests.test_refused_procedure_size import CLAIM, MEMBER, OTHER, PLAN, answer, paid, refused, sv  # noqa: E402

VISIT, ADD_ON = "99213", "G2211"
DEDUCTIBLE = "CAS*CO*45*60.00~CAS*PR*1*60.00~"


def _visit(adjust: str = DEDUCTIBLE, allowed: str = "60.00", charge: str = "120.00") -> str:
    return sv(VISIT, charge, "0.00", 1, adjust, DOS, allowed=allowed)


def _copy(tmp_path, kind, first: str | None, *, when: str = "20260410", status: str = "1", member: str = MEMBER, back: bool = False,
          charge: str = "120.00", add_on: bool = True, payer: dict | None = None, seen: int = 25) -> dict:
    """The first claim (OTHER) answered at `when` with `first`; its copy (CLAIM) refused whole as a duplicate on Apr 20, 2026. seen: how
    many visits of the code the plan paid, one a day."""
    w = World(tmp_path, kind)
    w.remit(usual(VISIT, "120.00", "60.00", 300, n=seen, payer_cfi="16"), "20260320", **PLAN)
    extra = refused(ADD_ON, "15.00", ("CO", "97", "")) if add_on else ""
    if first:
        w.remit([answer(OTHER, first, extra, member=member, status=status)], when, **(payer or PLAN))
    if back:
        w.remit([answer(OTHER, sv(VISIT, "-120.00", "0.00", 1, "CAS*CO*45*-60.00~CAS*PR*1*-60.00~", DOS), member=member, status="22")],
                "20260415", **PLAN)
    lines = [sv(VISIT, charge, "0.00", 1, f"CAS*OA*18*{charge}~", DOS)] + ([refused(ADD_ON, "15.00", ("OA", "18", ""))] if add_on else [])
    w.remit([answer(CLAIM, *lines)], "20260420", **PLAN)
    w.run()
    got = [r for r in w.rows("patient_control_number=?", CLAIM)]
    w.store.close()
    return got


@pytest.mark.parametrize("kind", KINDS)
def test_a_copy_of_a_visit_the_plan_put_on_the_patient_under_another_claim_is_done(tmp_path, kind):
    """The visit and its add-on went out twice, ten days apart, under two claim ids. The plan put the first visit on the deductible and
    refused the add-on; then it refused the whole second claim as a duplicate. The refusal is right: done, with the first answer as proof."""
    got = _copy(tmp_path, kind, _visit())
    listed = [(r["procedure_code"], r["work_state"], r["state_rule"]) for r in got if r["status"] == "open"]
    assert listed and all(s == "done" and rule == "copy_of_an_answered_claim" for _c, s, rule in listed), listed
    assert all(OTHER in r["state_basis"] and "$60.00" in r["state_basis"] and len(r["state_basis"]) <= 300 for r in got if r["status"] == "open"), got
    assert not any(r["hint"] for r in got), [r["hint"] for r in got]


@pytest.mark.parametrize("kind", KINDS)
def test_a_copy_of_a_visit_a_second_payer_answered_at_nothing_is_done(tmp_path, kind):
    got = _copy(tmp_path, kind, _visit("CAS*OA*23*70.00~CAS*CO*45*50.00~", allowed="0.00"), status="2", add_on=False)
    assert [(r["work_state"], r["state_rule"]) for r in got if r["status"] == "open"] == [("done", "copy_of_an_answered_claim")], got


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["no other claim", "answered after the refusal", "another patient", "taken back since", "another charge",
                                  "refused there too", "another payer", "a second payer's reason of its own", "a code never seen once a day"])
def test_a_duplicate_of_nothing_on_file_stays_listed(tmp_path, kind, case):
    got = _copy(tmp_path, kind, **{"no other claim": dict(first=None), "answered after the refusal": dict(first=_visit(), when="20260501"),
                                   "another patient": dict(first=_visit(), member="Z00000955"), "taken back since": dict(first=_visit(), back=True),
                                   "another charge": dict(first=_visit(), charge="180.00"),
                                   "refused there too": dict(first=_visit("CAS*CO*16*120.00~", allowed="0.00")),
                                   "another payer": dict(first=_visit(), payer={"payer": "AETNA", "payer_id": "60054"}),
                                   "a second payer's reason of its own": dict(
                                       first=_visit("CAS*OA*23*70.00~CAS*CO*16*50.00~", allowed="0.00"), status="2", add_on=False),
                                   "a code never seen once a day": dict(first=_visit(), seen=10)}[case])
    assert not [r for r in got if r["state_rule"] == "copy_of_an_answered_claim"], [(r["state_rule"], r["state_basis"]) for r in got]
    assert any(r["procedure_code"] in (VISIT, None) and r["work_state"] == "work_now" for r in got) or case == "answered after the refusal", \
        [(r["procedure_code"], r["work_state"], r["state_rule"]) for r in got]


@pytest.mark.parametrize("held", [True, False], ids=["both on the first claim", "one of them only"])
def test_every_service_an_item_was_refused_for_has_to_be_on_the_answered_claim(tmp_path, held):
    """One item can hold two refused lines (a claim refused whole): it is a copy only where the first claim answered both."""
    w = World(tmp_path, KINDS[0])
    w.remit(usual(VISIT, "120.00", "60.00", 300, n=25, payer_cfi="16"), "20260320", **PLAN)
    w.remit([answer(OTHER, _visit(), *([refused(ADD_ON, "15.00", ("CO", "97", ""))] if held else []))], "20260410", **PLAN)
    w.remit([answer(CLAIM, sv(VISIT, "120.00", "0.00", 1, "CAS*OA*18*120.00~", DOS), refused(ADD_ON, "15.00", ("OA", "18", "")))], "20260420", **PLAN)
    det = w.run()
    mine = [l for l in det.lines if l["patient_control_number"] == CLAIM]
    det.lines_by_claim = {}
    for l in det.lines:
        det.lines_by_claim.setdefault(l["claim_key"], []).append(l)
    f = {"payment_date": "2026-04-20", "patient_control_number": CLAIM, "payer_group": mine[0]["payer_group"]}
    claims = {l["claim_key"] for l in det.lines if l["patient_control_number"] == OTHER}
    assert len(mine) == 2 and bool(det._copy_of_answered(f, mine, claims, {VISIT, ADD_ON})) == held
    assert det._copy_of_answered(f, [l for l in mine if l["procedure_code"] == VISIT], claims, {VISIT, ADD_ON})["claim"] == OTHER
    w.store.close()


# ------------------------------------------------------------------------------- 3. no coverage, said twice
def _lapse(s, *, code: str = "200", again: str | None = "200", grp: str = "PR", kind: str = "commercial", paid_first: bool = False) -> None:
    if paid_first:
        for day, st, sign in ((16, "1", 1), (27, "22", -1)):
            remit(s, trace=F.check_no(7 + day), paid_on=dd(day), payer="PLANCO HEALTH", claims=[
                {"pcn": F.claim_id(1), "status": st, "received": dd(9), "lines": [
                    ln("99213", 149 * sign, 26 * sign, [("PR", "3", 25 * sign), ("CO", "45", 98 * sign)], svc=DAY, lcn="1")]}])
    tk = remit(s, trace=F.check_no(1), paid_on=dd(27), payer="PLANCO HEALTH", claims=[
        {"pcn": F.claim_id(1), "received": dd(9), "lines": [ln("99213", 149, 0, [("PR", code, 149)], svc=DAY, lcn="1")]}])
    _send(s, dd(9), lines=(("99213", "", 1),), payer="PLANCO HEALTH", pid="PLAN1")
    if again:
        _send(s, dd(230), lines=(("99213", "", 1),), payer="PLANCO HEALTH", pid="PLAN1")
        remit(s, trace=F.check_no(2), paid_on=dd(244), payer="PLANCO HEALTH", claims=[
            {"pcn": F.claim_id(1), "received": dd(230), "lines": [ln("99213", 149, 0, [(grp, again, 149)], svc=DAY, lcn="1")]}])
    item(s, signal="DENIED_COVERAGE_DATES", category="denial", carc=code, carc_group="PR", actionable="appeal", procedure_code="99213",
         billed_code="99213", charge_cents=14900, expected_cents=5100, shortfall_cents=5100, payment_date=dd(27), service_date=DAY,
         payer_name="PLANCO HEALTH", payer_group="Planco Health", payer_kind=kind, appeal_deadline=dd(700),
         evidence={"carc_group": "PR"}, line_key=line_key(s, tk), claim_key=f"{tk}-0", transaction_key=tk)


@pytest.mark.parametrize("again", [None, "200", "27"])
def test_no_coverage_said_again_is_still_the_patients(store, again):
    _lapse(store, again=again)
    x = TS.state(store, today=dd(300))
    assert (x["work_state"], x["rule"]) == ("done", "patient_no_coverage"), (x["work_state"], x["rule"], x["state_basis"])


@pytest.mark.parametrize("again,grp", [("16", "CO"), ("252", "CO")])
def test_another_answer_to_the_claim_sent_again_is_worked(store, again, grp):
    _lapse(store, again=again, grp=grp)
    x = TS.state(store, today=dd(300))
    assert x["work_state"] == "work_now", (x["work_state"], x["rule"], x["state_basis"])


def test_a_medicaid_member_is_never_left_the_bill(store):
    _lapse(store, kind="medicaid")
    x = TS.state(store, today=dd(300))
    assert x["rule"] != "patient_no_coverage", (x["work_state"], x["rule"], x["state_basis"])


def test_a_plan_that_paid_and_took_it_back_leaves_another_plan_to_find(store):
    """The plan paid on day 16, took its payment back on day 27 with "no coverage on the date" and said so again when it got
    the claim again: another plan covered the day more likely than none, so somebody has to look (the hand read)."""
    _lapse(store, paid_first=True)
    x = TS.state(store, today=dd(300))
    assert x["work_state"] == "work_now", (x["work_state"], x["rule"], x["state_basis"])


@pytest.mark.parametrize("off,stays", [(149, True), (0, False)])
def test_a_line_written_off_in_ema_holds_nothing_to_bill_the_patient(store, ledger, tmp_path, off, stays):
    """EMA took the charge off as filed late: nothing bills the patient any more, so the item stays listed. With the balance
    still open, EMA bills the patient and the item is done."""
    _lapse(store)
    link = F.link_no(1)
    rows = [charge(link, amount=149, svc=dt.date.fromisoformat(DAY), posted=dt.date.fromisoformat(dd(2)))]
    if off:
        rows.append(adj(link, "CO-29", off, svc=dt.date.fromisoformat(DAY), posted=dt.date.fromisoformat(dd(260))))
    load(store, ledger, tmp_path, rows + [later(posted=dt.date.fromisoformat(dd(290)))])
    x = TS.state(store, today=dd(300))
    assert (x["rule"] != "patient_no_coverage") is stays, (x["work_state"], x["rule"], x["state_basis"])
