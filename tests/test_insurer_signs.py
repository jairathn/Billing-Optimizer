"""The signs that a clinician is not set up with a plan (remitwatch/insurer_signs.py): what counts as one and what never does, what was
paid later or since, the state each gets, the share patients pay, what the worklist already has of it, and the two answers of the page.

The figures are held to a second, plain count of an invented practice (test_the_figures_against_a_second_count). Everything here is
invented: names, member numbers, provider numbers, claim ids, plan names and amounts. Each test runs on both kinds of store."""
from __future__ import annotations

import datetime as dt
import json
import os
import random
import re
import shutil
import subprocess
import sys
from collections import Counter, defaultdict

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import activity, api, codes, detect, insurer_key, insurer_map as im, insurer_map_read as read, insurer_signs as sg, runtime  # noqa: E402
from tests import imap_world as world  # noqa: E402
from tests.test_insurer_map import (ANTHEM, FULL, KINDS, PAID, TODAY, UNITED, build, close, got, on_patient,  # noqa: E402
                                    plan, run, sent, staff, tables)
from tests.test_insurer_moves import came, run as run_in_november  # noqa: E402
from tests.test_plan_rates import DOC, DOC2, NP, claim, many, pcn, reversal, visit  # noqa: E402
from tests.test_sizes_and_rates import World, sv  # noqa: E402

DR2 = "1*DOCTOR*TWO"
TWO = {"npi": DOC2, "prov": DR2}            # the clinician most tests look at: the plan pays DOC, and DOC2 is another physician
ONE, NURSE = {"npi": DOC, "prov": "1*DOCTOR*ONE"}, {"npi": NP, "prov": "1*NURSE*PRAC"}
CODE, CHARGE, ALLOWED = FULL
PPO = "Anthem commercial PPO"
LATE, LONG_AGO = "20260402", "20250610"     # answers of the newest months, and of long before them


@pytest.fixture(params=KINDS)
def w(request, tmp_path):
    made = World(tmp_path, request.param)
    yield made
    made.store.close()


def refused(i: int, reason: str = "B7", remark: str = "", *, group: str = "CO", code: str = CODE, charge: str = CHARGE, dos: str = "20260301",
            mods: str = "", units: str = "1", **kw) -> str:
    """Claim i, whose one service the plan paid nothing for, for this reason and with this remark."""
    said = f"LQ*HE*{remark}~" if remark else ""
    return claim(i, sv(code, charge, "0.00", None, units, f"CAS*{group}*{reason}*{charge}~", dos, mods) + said, charge, "0.00", dos=dos, **kw)


def taken_back(i: int, reason: str = "B7", dos: str = "20260301", **kw) -> str:
    """The insurer's reversal of `refused`: the charge and the reason again, below zero."""
    return claim(i, f"SVC*HC:{CODE}*-{CHARGE}*0.00**-1~DTM*472*{dos}~CAS*CO*{reason}*-{CHARGE}~", f"-{CHARGE}", "0.00", dos=dos, status="22", **kw)


def whole(i: int, reason: str = "B7", *, charge: str = CHARGE, dos: str = "20260301", status: str = "4", **kw) -> str:
    """Claim i refused as a whole: the reason is the claim's, and no service is listed."""
    return claim(i, f"CAS*CO*{reason}*{charge}~", charge, "0.00", dos=dos, status=status, **kw)


def bill(i: int) -> str:
    """The bill of visit i, as a page opens it."""
    return detect.bill_of(pcn(i))


def office(w: World) -> None:
    """A practice whose plan pays 25 visits of DOC in full at $72.00, so that it has a price and a row of its own."""
    staff(w)
    w.remit(many(100, 25, *FULL), PAID, *ANTHEM)


def answer(w: World, plan_id: str | None = None) -> dict:
    a = sg.signs_answer(w.store.conn, plan_id)
    assert world.misfits(a, "SignsAnswer", of=sg) == [] and not a["failed"]
    return a


def signs(w: World) -> list[dict]:
    return answer(w)["signs"]


def one(w: World, name: str = PPO, who: str = DOC2, kind: str = "refused") -> dict:
    """The one sign listed for a plan and a clinician."""
    rows = [s for s in signs(w) if (s["plan"], s["who"], s["sign_kind"]) == (name, who, kind)]
    assert len(rows) == 1, [(s["plan"], s["who"], s["sign_kind"], s["sign_state"]) for s in signs(w)]
    return rows[0]


def left(w: World) -> dict[str, tuple[int, int]]:
    return {r["why"]: (r["lines"], r["charge_cents"]) for r in answer(w)["left"]}


def lines(w: World, sign: dict, page: int = 1) -> dict:
    a = sg.lines_answer(w.store.conn, sign["sign_id"], page)
    assert world.misfits(a, "SignLinesAnswer", of=sg) == [] and a["sign"] == sign
    return a


# ================================================================================================================== what is a sign
IN = ("B7", "185", "208", "147", "170", "172", "8", "242", "256")
# a missing referral (243, 38), the place and the lab's certificate: counted as left out
BESIDE_IT = ("243", "38", "171", "B23")
# authorization, a monthly amount, coverage, medical need, bundled, late, a plain price cut: not counted at all
OUT = ("24", "197", "198", "15", "27", "31", "109", "50", "97", "29", "96", "16", "45")


@pytest.mark.parametrize("reason", IN)
def test_a_reason_that_speaks_of_the_clinician_is_a_sign(w, reason):
    office(w)
    w.remit([refused(200, reason, **TWO)], LATE, *ANTHEM)
    run(w)
    s = one(w)
    assert (s["sign_state"], s["lines"], s["charge_cents"], s["unpaid_cents"], s["answered"]) == ("now", 1, 16000, 16000, 0)
    assert [(x["code"], x["words"], x["lines"]) for x in s["says"]] == [(reason, sg.REASONS[reason][1], 1)]
    assert s["ask"] == [sg.ASK[sg.REASONS[reason][0]].format(who="this clinician")] and left(w) == {}


@pytest.mark.parametrize("reason", (*BESIDE_IT, *OUT))
def test_a_reason_about_the_service_or_the_patient_is_none(w, reason):
    office(w)
    w.remit([refused(200, reason, **TWO)], LATE, *ANTHEM)
    run(w)
    assert signs(w) == [] and left(w) == ({"near": (1, 16000)} if reason in BESIDE_IT else {})


@pytest.mark.parametrize("remark, reason, counts", [
    ("N570", "16", True), ("N767", "185", True), ("N198", "16", True), ("N290", "16", True), ("N95", "96", True), ("N570", "45", True),
    ("N288", "96", True), ("N289", "16", True), ("N291", "16", True), ("N521", "16", True),
    ("N257", "16", False), ("N516", "16", False), ("N574", "16", False), ("N575", "16", False), ("N30", "96", False), ("N382", "16", False), ("M16", "16", False)])
def test_a_remark_that_says_so_is_a_sign_whatever_the_reason_beside_it(w, remark, reason, counts):
    """A remark says it closer than the reason: 185 with N767 is the state's own enrollment. The practice's own number (N257) and the
    patient's coverage are not about the clinician."""
    office(w)
    w.remit([refused(200, reason, remark, **TWO)], LATE, *ANTHEM)
    run(w)
    if not counts:
        assert signs(w) == [] and left(w) == ({"near": (1, 16000)} if remark in sg.NEAR else {})
        return
    s = one(w)
    assert [x["code"] for x in s["says"]] == [remark] and s["ask"] == [sg.ASK[sg.REMARKS[remark][0]].format(who="this clinician")]
    (line,) = lines(w, s)["rows"]
    assert line["said"] == (remark if reason == "45" else f"{reason}, {remark}") and line["words"] == sg.REMARKS[remark][1]


@pytest.mark.parametrize("reason, remark", [
    ("B7", "MA120"), ("208", "N286"), ("208", "N285"), ("208", "N257"), ("185", "N265"), ("B7", "N264"), ("B7", "N255"), ("16", "MA120")])
def test_a_remark_that_names_someone_else_takes_the_reason_with_it(w, reason, remark):
    """The lab's certificate, the referring or the ordering doctor's number, the practice's own: the refusal is about that. Unless a
    remark beside it speaks of the clinician."""
    office(w)
    w.remit([refused(200, reason, remark, **TWO)], LATE, *ANTHEM)
    run(w)
    assert signs(w) == [] and left(w) == {"near": (1, 16000)}
    w.remit([refused(201, reason, f"{remark}~LQ*HE*N570", **TWO)], LATE, *ANTHEM)
    run(w)
    assert (one(w)["lines"], one(w)["says"][0]["code"]) == (1, "N570")


def test_all_a_plan_says_of_the_clinician_and_of_your_practice_is_told(w):
    """A state's Medicaid refuses three visits: not approved (N570), and not under the practice (N198). On two of them it adds that the specialty codes on
    the claim are missing or wrong, the clinician's (N288) and the practice's (N255). Those are what the practice can put right itself, so the page
    must not keep them behind the first."""
    office(w)
    w.remit([refused(200, "B7", "N198~LQ*HE*N570", **TWO), refused(201, "96", "N255~LQ*HE*N198~LQ*HE*N288~LQ*HE*N570", **TWO),
             refused(202, "96", "N288~LQ*HE*N570~LQ*HE*N255~LQ*HE*M16", **TWO)], LATE, *ANTHEM)
    run(w)
    s = one(w)
    assert {x["code"]: x["lines"] for x in s["says"]} == {"N570": 3, "N198": 2, "N255": 2, "N288": 2} and s["says"][0]["code"] == "N570" and s["lines"] == 3
    words = {x["code"]: x["words"] for x in s["says"]}
    assert words["N288"] == "The plan says this clinician's specialty code (taxonomy) is missing or wrong on the claim"
    assert words["N255"] == "The plan says your practice's specialty code (taxonomy) is missing or wrong on the claim"
    assert s["ask"] == [sg.ASK[k].format(who="this clinician") for k in ("list", "practice", "taxonomy")]
    assert [r["said"] for r in sorted(lines(w, s)["rows"], key=lambda r: r["bill"])] == ["B7, N570, N198", "96, N570, N198, N288, N255", "96, N570, N288, N255"]


def test_only_a_first_insurers_answer_counts(w):
    """Processed as the first insurer, the same and sent on to the next, or denied. Not one that says "not our claim", nor an estimate."""
    office(w)
    w.remit([refused(200 + k, status=status, **TWO) for k, status in enumerate(("1", "19", "4", "23", "25"))], LATE, *ANTHEM)
    run(w)
    assert [r["bill"] for r in lines(w, one(w))["rows"]] == [bill(200), bill(201), bill(202)]


def test_every_reason_has_plain_words_and_is_one_the_app_knows():
    """The words are read off the reason's own text (codes.CARC, codes.RARC), and no reason of insurer_key's two sets is left without a
    decision: it is a sign, or counted beside them, or the one that is no refusal at all (24)."""
    known = insurer_key.SIGNAL_CARCS["cred"] | insurer_key.SIGNAL_CARCS["network"] | insurer_key.SIGNAL_RARCS["cred"]
    assert known - sg.NEAR - {"24"} == set(sg.SAYS) - {"N767", "N288", "N289", "N291", "N521"} and not set(sg.SAYS) & sg.NEAR
    assert [codes.RARC[r].split("invalid ")[1].split()[0] for r in ("N255", "N257", "N264", "N265", "N285", "N286")] == [
        "billing", "billing", "ordering", "ordering", "referring", "referring"]
    assert all("invalid rendering provider" in codes.RARC[r] for r in ("N288", "N289", "N290", "N291")) and all("ordering/referring" in codes.RARC[r] for r in ("N574", "N575"))
    assert all(codes.CARC.get(r) or codes.RARC.get(r) for r in sg.SAYS) and set(sg.PRACTICE) <= sg.NEAR
    assert not set(sg.SAYS) & (insurer_key.SIGNAL_CARCS["elig"] | insurer_key.SIGNAL_CARCS["auth"] | insurer_key.SIGNAL_RARCS["elig"])
    assert {k for k, _words in sg.SAYS.values()} | {"share"} == set(sg.ASK)
    network = [code for code, (_ask, words) in sg.SAYS.items() if "network" in words]
    assert network == ["242"] and "network" in codes.CARC["242"], "a network is named only where the remittance names one"
    assert [k for k, words in sg.ASK.items() if "network" in words] == ["network"]
    said = " ".join([*(words for _k, words in (sg.SAYS | sg.PRACTICE).values()), *sg.ASK.values(), *sg.LEFT.values(), *sg.STATES.values(), *sg.WHO.values()])
    assert "\u2014" not in said and "\u2013" not in said and "out of network" not in said.lower() and "deni" not in said.lower()


def test_the_reason_that_took_the_most_is_the_one(w):
    """A price cut beside it says nothing, and where another reason took more, fixing the clinician would not pay the service. Where two
    took the same, the plan says both, and it is a sign. An amount below zero gives back, and refuses nothing."""
    office(w)
    cut = claim(200, sv(CODE, CHARGE, "0.00", None, "1", "CAS*CO*45*88.00**B7*72.00~", "20260301"), CHARGE, "0.00", dos="20260301", **TWO)
    other = claim(201, sv(CODE, CHARGE, "0.00", None, "1", "CAS*CO*50*100.00**B7*60.00~", "20260301"), CHARGE, "0.00", dos="20260301", **TWO)
    both = claim(202, sv(CODE, CHARGE, "0.00", None, "1", "CAS*CO*50*80.00**147*80.00~", "20260301"), CHARGE, "0.00", dos="20260301", **TWO)
    back = claim(203, sv(CODE, CHARGE, "0.00", None, "1", "CAS*CO*45*170.00**B7*-10.00~", "20260301"), CHARGE, "0.00", dos="20260301", **TWO)
    w.remit([cut, other, both, back], LATE, *ANTHEM)
    run(w)
    assert [(r["bill"], r["said"]) for r in lines(w, one(w))["rows"]] == [(bill(200), "B7"), (bill(202), "147")] and one(w)["lines"] == 2


def test_a_reason_on_the_whole_claim_is_its_services_where_they_give_none(w):
    """200 has its reason on the claim alone; 201 a larger one there, and the service's own beside it, which is the one that counts; and
    202 and 203 a remark on the claim, which 203's own remark takes the place of."""
    office(w)
    on_claim = f"CAS*CO*B7*{CHARGE}~" + sv(CODE, CHARGE, "0.00", None, "1", "", "20260301")
    own = "CAS*CO*B7*500.00~" + sv(CODE, CHARGE, "0.00", None, "1", f"CAS*CO*50*{CHARGE}~", "20260301")
    plain = "MOA***N570~" + sv(CODE, CHARGE, "0.00", None, "1", f"CAS*CO*16*{CHARGE}~", "20260301")
    w.remit([claim(200 + k, text, CHARGE, "0.00", dos="20260301", **TWO) for k, text in enumerate((on_claim, own, plain, plain + "LQ*HE*M16~"))], LATE, *ANTHEM)
    run(w)
    assert [(r["bill"], r["said"]) for r in lines(w, one(w))["rows"]] == [(bill(200), "B7"), (bill(202), "16, N570")]


def test_a_service_paid_or_left_to_the_patient_is_no_refusal(w):
    """A PA's lower price sent as a reason, and a visit all of whose allowed amount is the patient's deductible."""
    office(w)
    lower = claim(200, sv(CODE, CHARGE, "61.20", "61.20", "1", "CAS*CO*172*98.80~", "20260301"), CHARGE, "61.20", dos="20260301", **TWO)
    owed = claim(201, sv(CODE, CHARGE, "0.00", ALLOWED, "1", f"CAS*CO*45*88.00~CAS*PR*1*{ALLOWED}~", "20260301") + "LQ*HE*N570~", CHARGE, "0.00",
                 dos="20260301", **TWO)
    w.remit([lower, owed], LATE, *ANTHEM)
    run(w)
    assert signs(w) == [] and left(w) == {}


def test_a_charge_put_on_the_patient_for_the_network_is_a_refusal(w):
    office(w)
    w.remit([refused(200, "242", group="PR", **TWO)], LATE, *ANTHEM)
    run(w)
    s = one(w)
    assert (s["says"][0]["code"], s["lines"]) == ("242", 1) and lines(w, s)["rows"][0]["patient_cents"] == 16000


# ========================================================================================================= answers that are none
def test_a_second_insurers_refusal_is_no_sign(w):
    """By its claim status, by the reason that says another insurer answered first, or because another had paid the visit by then, that
    day too."""
    office(w)
    after = claim(201, sv(CODE, CHARGE, "0.00", None, "1", "CAS*CO*B7*88.00~CAS*OA*23*72.00~", "20260301"), CHARGE, "0.00", dos="20260301", **TWO)
    w.remit([visit(202, *FULL, dos="20260301", **TWO)], "20260320", *UNITED)
    w.remit([visit(203, *FULL, dos="20260301", **TWO)], LATE, *UNITED)
    w.remit([refused(200, status="2", **TWO), after, refused(202, **TWO), refused(203, **TWO)], LATE, *ANTHEM)
    run(w)
    assert signs(w) == [] and left(w) == {"second": (4, 64000)}


def test_the_insurer_asked_first_is_no_second_one(w):
    """Refused by one insurer, then paid by another: the refusal came first, and is a sign. But nobody owes the visit."""
    office(w)
    w.remit([refused(200, **TWO)], LATE, *ANTHEM)
    w.remit([visit(200, *FULL, dos="20260301", **TWO)], "20260420", *UNITED)
    run(w)
    s = one(w)
    assert (s["sign_state"], s["lines"], s["answered"], s["elsewhere"], s["unpaid"], s["unpaid_cents"]) == ("now", 1, 0, 1, 0, 0)


def test_what_another_insurer_paid_since_is_not_unpaid(w):
    """200 and 201 were paid by another insurer after the plan refused them, 202 allowed by it and left to the patient, 203 by nobody; and of two
    claims refused whole it paid 210. Those four are not unpaid, have no worth and are missing from no list. The state is what it was: the plan
    itself has not put the clinician right."""
    office(w)
    w.remit([refused(200 + k, **TWO) for k in range(4)] + [whole(210 + k, **TWO) for k in range(2)], LATE, *ANTHEM)
    run(w)
    s = one(w)
    assert (s["sign_state"], s["lines"], s["elsewhere"], s["unpaid"], s["unpaid_cents"], s["worth_lines"], s["worth_cents"]) == ("now", 6, 0, 6, 96000, 4, 28800)
    w.remit([visit(i, CODE, CHARGE, "80.00", dos="20260301", **TWO) for i in (200, 201, 210)] + [on_patient(202, "80.00", **TWO)], "20260420", *UNITED)
    run(w)
    w.store.conn.execute("UPDATE findings SET stale = 1")            # (no item names any of them)
    s = one(w)
    assert (s["sign_state"], s["lines"], s["charge_cents"], s["answered"], s["elsewhere"], s["unpaid"], s["unpaid_cents"]) == ("now", 6, 96000, 0, 4, 2, 32000)
    assert (s["worth_lines"], s["worth_cents"], s["worth_own"], s["since_n"], s["items"]["unlisted_n"]) == (1, 7200, 1, 0, 2)
    assert {r["bill"]: (r["answered"], r["elsewhere"], r["worth_cents"]) for r in lines(w, s)["rows"]} == {
        **{bill(i): (False, True, None) for i in (200, 201, 202, 210)}, bill(203): (False, False, 7200), bill(211): (False, False, None)}
    # and where the other insurer took its money back, the visit is unpaid again
    w.remit([reversal(200, CODE, CHARGE, "80.00", dos="20260301", **TWO)], "20260428", *UNITED)
    run(w)
    assert (one(w)["elsewhere"], one(w)["unpaid"], one(w)["unpaid_cents"]) == (3, 3, 48000)


def test_another_insurers_payment_covers_as_many_services_as_it_has_units(w):
    """Two lines of one code refused, and paid for one unit elsewhere, by one insurer on two checks of one day and by a second one: one unit all
    the same, so one service is unpaid. That unit is the one the plan then paid its part of, if it did; two units leave nothing unpaid."""
    office(w)
    two = claim(200, sv(CODE, CHARGE, "0.00", None, "1", f"CAS*CO*B7*{CHARGE}~", "20260301") * 2, "320.00", "0.00", dos="20260301", **TWO)
    w.remit([two], "20260310", *ANTHEM)
    for payer in (UNITED, UNITED, ("CIGNA", "CIGNA")):
        w.remit([visit(200, *FULL, dos="20260301", **TWO)], "20260320", *payer)
    run(w)
    figures = lambda: tuple(one(w)[k] for k in ("lines", "answered", "elsewhere", "unpaid", "unpaid_cents"))        # noqa: E731
    assert figures() == (2, 0, 1, 1, 16000)
    w.remit([visit(200, CODE, CHARGE, "14.40", dos="20260301", status="2", **TWO)], LATE, *ANTHEM)
    run(w)
    assert figures() == (2, 1, 0, 1, 16000)
    both = claim(200, sv(CODE, "320.00", "144.00", "144.00", "2", "CAS*CO*45*176.00~", "20260301"), "320.00", "144.00", dos="20260301", **TWO)
    w.remit([both], "20260420", "HUMANA", "HUMAN")
    run(w)
    assert figures() == (2, 1, 1, 0, 0)


def test_a_refusal_paid_later_as_a_second_insurer_is_answered(w):
    """The plan refused the visit, another insurer paid it, and then the plan paid its part, or allowed it and left it to the patient: it
    has the clinician."""
    office(w)
    w.remit([refused(200 + k, **TWO) for k in range(4)], "20260310", *ANTHEM)
    w.remit([visit(200 + k, *FULL, dos="20260301", **TWO) for k in range(3)], "20260320", *UNITED)
    part = claim(201, sv(CODE, CHARGE, "14.40", None, "1", "CAS*CO*45*73.60~CAS*OA*23*72.00~", "20260301"), CHARGE, "14.40", dos="20260301", **TWO)
    w.remit([visit(200, CODE, CHARGE, "14.40", dos="20260301", status="2", **TWO), part, on_patient(202, "14.40", status="2", **TWO)], LATE, *ANTHEM)
    run(w)
    s = one(w)
    assert (s["lines"], s["answered"], s["unpaid_cents"], s["since_n"]) == (4, 3, 16000, 0)


def test_a_refusal_the_insurer_took_back_is_no_sign(w):
    """Taken back and nothing more: none. Taken back and refused again later: one, from its first day. Taken back and paid with it, as
    insurers send an answer they put right: it was refused, and paid later."""
    office(w)
    w.remit([refused(200, **TWO), refused(201, **TWO), refused(202, **TWO)], "20260310", *ANTHEM)
    w.remit([taken_back(200, **TWO), taken_back(201, **TWO), taken_back(202, **TWO), visit(202, *FULL, dos="20260301", npi=DOC)], LATE, *ANTHEM)
    w.remit([refused(201, **TWO)], "20260420", *ANTHEM)
    run(w)
    s = one(w)
    assert (s["lines"], s["answered"], s["first_month"], s["last_month"], s["unpaid_cents"]) == (2, 1, "2026-03", "2026-04", 16000)
    assert [(r["bill"], r["payment_date"], r["answered"]) for r in lines(w, s)["rows"]] == [
        (bill(201), "2026-04-20", False), (bill(202), "2026-03-10", True)]
    assert left(w) == {"again": (1, 16000), "taken_back": (1, 16000)}


def test_only_a_refusal_taken_back_is_no_sign_at_all(w):
    office(w)
    w.remit([refused(200, **TWO)], "20260310", *ANTHEM)
    w.remit([taken_back(200, **TWO)], LATE, *ANTHEM)
    w.remit([refused(201, **TWO), taken_back(201, **TWO)], LATE, *ANTHEM)          # the two in one file
    run(w)
    assert signs(w) == [] and left(w) == {"taken_back": (2, 32000)}


def _story(*steps: tuple) -> tuple[list[tuple], dict[str, int]]:
    """What stands of one service's answers, as (key, first day, older keys, paid), and what was left out. A step: (day, what, charge,
    units, remittance, number)."""
    out: Counter = Counter()
    made = [sg.Answer(what, f"2026-01-{day:02d}", (file, n), cents, units, f"k{at}")
            for at, (day, what, cents, units, file, n) in enumerate((*step, *(100, 1, f"f{at}", 1)[len(step) - 2:]) for at, step in enumerate(steps))]
    held = sg.that_stand(made, lambda why, _cents: out.update([why]))
    again = sg.that_stand(made[::-1], lambda *_: None)
    assert [h.answer.key for h in held] == [h.answer.key for h in again], "in whatever order they are read"
    return [(h.answer.key, h.first[-2:], h.older, h.paid) for h in held], dict(out)


def test_the_answers_to_one_service_edge_by_edge():
    one_, back, paid = "refused", "back", "paid"
    assert _story((1, one_)) == ([("k0", "01", (), False)], {})
    assert _story((1, one_), (2, one_), (3, one_)) == ([("k2", "01", ("k0", "k1"), False)], {"again": 2})
    assert _story((1, one_), (2, back, -100)) == ([], {"taken_back": 1})
    assert _story((1, one_), (2, back, -90)) == ([("k0", "01", (), False)], {}), "a reversal of another charge is of another answer"
    assert _story((1, one_), (2, back, -100), (2, paid)) == ([("k0", "01", (), True)], {}), "put right: refused, and paid later"
    assert _story((1, one_), (2, back, -100), (9, paid)) == ([("k0", "01", (), True)], {})
    assert _story((1, one_), (2, back, -100), (2, one_)) == ([("k2", "01", ("k0",), False)], {"again": 1}), "the new answer is not the one taken back"
    # two refused: each reversal takes back one, and not one that is paid; and the new answer is that of the one taken back, whatever its charge
    assert _story((1, one_), (1, one_), (2, back, -100), (2, back, -100)) == ([], {"taken_back": 2})
    assert _story((1, one_), (1, one_), (3, paid), (4, back, -100)) == ([("k0", "01", (), True)], {"taken_back": 1})
    assert _story((1, one_, 100), (1, one_, 90), (2, back, -90), (3, one_, 100)) == ([("k0", "01", (), False), ("k3", "01", ("k1",), False)], {"again": 1})
    # a reversal of an answer that is not on file, and the new refusal beside it; and a refusal that its own file takes back
    assert _story((2, back, -100, 1, "f", 1), (2, one_, 100, 1, "f", 2)) == ([("k1", "02", (), False)], {})
    assert _story((2, one_, 100, 1, "f", 1), (2, back, -100, 1, "f", 2)) == ([], {"taken_back": 1})
    assert _story((2, one_, 100, 1, "f", 1), (2, back, -90, 1, "f", 2)) == ([("k0", "02", (), False)], {}), "nor there one of another charge"
    assert _story((2, one_, 100, 1, "f", 1), (2, back, -100, 1, "g", 2)) == ([("k0", "02", (), False)], {}), "of two files of a day nobody knows"
    # payments: by their units, the ones taken back first, that day too; and a refusal of what is paid already is none
    assert _story((1, one_), (3, paid)) == ([("k0", "01", (), True)], {})
    assert _story((3, one_), (3, paid)) == ([("k0", "03", (), True)], {})
    assert _story((1, one_, 100, 1), (1, one_, 100, 1), (3, paid, 100, 1)) == ([("k0", "01", (), True), ("k1", "01", (), False)], {})
    assert _story((1, one_, 100, 1), (1, one_, 100, 1), (3, paid, 200, 2)) == ([("k0", "01", (), True), ("k1", "01", (), True)], {})
    assert _story((1, one_, 100), (1, one_, 90), (2, back, -90), (3, paid)) == ([("k0", "01", (), False), ("k1", "01", (), True)], {})
    assert _story((1, paid), (3, one_)) == ([], {"paid_before": 1})
    assert _story((1, one_), (2, paid), (3, one_)) == ([("k0", "01", (), True)], {"paid_before": 1})
    # two refused, one of them again: the one of the same charge
    assert _story((1, one_, 100), (1, one_, 90), (2, one_, 90)) == ([("k0", "01", (), False), ("k2", "01", ("k1",), False)], {"again": 1})
    assert _story((1, one_, 100), (1, one_, 100), (2, one_, 90), (2, one_, 80), (2, one_, 70)) == (
        [("k2", "01", ("k0",), False), ("k3", "01", ("k1",), False), ("k4", "02", (), False)], {"again": 2})


def test_a_payment_taken_back_and_refused_is_a_sign(w):
    """The plan paid a visit, took the money back and then refused it for the clinician: nothing of it is paid, before or since."""
    office(w)
    w.remit([visit(200, *FULL, dos="20260301", **TWO)], "20260310", *ANTHEM)
    w.remit([reversal(200, *FULL, dos="20260301", **TWO), refused(200, **TWO)], LATE, *ANTHEM)
    run(w)
    s = one(w)
    assert (s["sign_state"], s["lines"], s["answered"], s["before_n"], s["since_n"]) == ("now", 1, 0, 0, 0)


def test_a_refusal_whose_payment_was_taken_back_is_unpaid_again(w):
    """Refused, paid, and the money taken back: that takes back the payment, not the refusal."""
    office(w)
    w.remit([refused(200, **TWO)], "20260310", *ANTHEM)
    w.remit([visit(200, *FULL, dos="20260301", **TWO)], LATE, *ANTHEM)
    run(w)
    assert (one(w)["sign_state"], one(w)["answered"]) == ("settled", 1)
    w.remit([reversal(200, *FULL, dos="20260301", **TWO)], "20260420", *ANTHEM)
    run(w)
    assert (one(w)["sign_state"], one(w)["lines"], one(w)["answered"], one(w)["unpaid_cents"]) == ("now", 1, 0, 16000) and left(w) == {}


def test_a_claim_the_practice_voided_asks_for_nothing(w):
    office(w)
    voided = [re.sub(r"(CLP(?:\*[^*~]*){8})~", r"\1*8~", text) for text in (refused(200, **TWO), whole(201, **TWO))]     # (CLP09: 8, a void)
    w.remit(voided, LATE, *ANTHEM)
    run(w)
    assert signs(w) == [] and left(w) == {"taken_back": (2, 32000)}


def test_a_remittance_sent_twice_counts_once(w):
    office(w)
    w.remit([refused(200, **TWO), whole(201, **TWO)], LATE, *ANTHEM)
    twice = w.tmp / "twice.RMT"
    twice.write_bytes((w.tmp / f"r{w.n:04d}.RMT").read_bytes().replace(b"MAIN ST", b"MAIN STREET"))
    w.store.ingest_835_paths([str(twice)])
    w.store.mark_superseded()
    run(w)
    assert w.store.conn.execute("SELECT COUNT(*) FROM lines WHERE patient_control_number = ?", (pcn(200),)).fetchone()[0] == 2
    assert (one(w)["lines"], one(w)["claims"], left(w)) == (2, 1, {})


def test_an_answer_given_again_counts_once(w):
    """The same answer on two checks of one day, and a service refused three times: one service each, the money once."""
    office(w)
    for _check in range(2):
        w.remit([refused(200, **TWO)], LATE, *ANTHEM)
    for day in ("20260310", "20260402", "20260420"):
        w.remit([refused(201, **TWO)], day, *ANTHEM)
    run(w)
    s = one(w)
    assert (s["lines"], s["charge_cents"], s["first_month"], s["last_month"]) == (2, 32000, "2026-03", "2026-04")
    assert left(w) == {"again": (3, 48000)} and [r["payment_date"] for r in lines(w, s)["rows"]] == ["2026-04-02", "2026-04-20"]


def test_two_lines_of_one_code_are_two_services(w):
    """Refused together, then one of them again: two services all the same. Paid for one unit later, one is answered."""
    office(w)
    two = claim(200, sv(CODE, CHARGE, "0.00", None, "1", f"CAS*CO*B7*{CHARGE}~", "20260301") * 2, "320.00", "0.00", dos="20260301", **TWO)
    w.remit([two], "20260310", *ANTHEM)
    w.remit([refused(200, **TWO)], LATE, *ANTHEM)
    run(w)
    assert (one(w)["lines"], one(w)["answered"], left(w)) == (2, 0, {"again": (1, 16000)})
    w.remit([visit(200, *FULL, dos="20260301", npi=DOC)], "20260425", *ANTHEM)
    run(w)
    assert (one(w)["lines"], one(w)["answered"], one(w)["unpaid_cents"]) == (2, 1, 16000)
    # and paid for two units on one line, both are
    both = claim(200, sv(CODE, "320.00", "144.00", "144.00", "2", "CAS*CO*45*176.00~", "20260301"), "320.00", "144.00", dos="20260301", npi=DOC)
    w.remit([reversal(200, *FULL, dos="20260301", npi=DOC), both], "20260428", *ANTHEM)
    run(w)
    assert (one(w)["lines"], one(w)["answered"], one(w)["unpaid_cents"]) == (2, 2, 0)


def test_refused_again_after_a_payment_that_stands_it_stays_paid(w):
    """200 refused, paid and refused once more; 201 paid before it was ever refused."""
    office(w)
    w.remit([refused(200, **TWO), visit(201, *FULL, dos="20260301", npi=DOC)], "20260310", *ANTHEM)
    w.remit([visit(200, *FULL, dos="20260301", npi=DOC)], LATE, *ANTHEM)
    w.remit([refused(200, **TWO), refused(201, **TWO)], "20260420", *ANTHEM)
    run(w)
    s = one(w)
    assert (s["lines"], s["answered"], s["charge_cents"], s["last_month"], s["sign_state"]) == (1, 1, 16000, "2026-03", "settled")
    assert left(w) == {"paid_before": (2, 32000)}


def test_the_surgery_centers_own_claims_are_not_a_clinicians(w):
    """Neither the center's refusals are a clinician's, nor do its payments show that the plan has them on its list."""
    office(w)
    center = lambda text: text.replace(f"CLP*{pcn(200)}", "CLP*FAB01ABCDEC01")            # noqa: E731
    w.remit([center(refused(200, **TWO))], LATE, *ANTHEM)
    w.remit([whole(201).replace(f"CLP*{pcn(201)}", "CLP*FAB01ABCDFC01")], LATE, *ANTHEM)
    run(w)
    assert signs(w) == [] and left(w) == {"center": (2, 32000)}
    w.remit([refused(202, **TWO), visit(203, *FULL, dos="20260320", **TWO).replace(f"CLP*{pcn(203)}", "CLP*FAB01ABCDGC01")], LATE, *ANTHEM)
    run(w)
    assert (one(w)["lines"], one(w)["since_n"], one(w)["sign_state"]) == (1, 0, "now")


# ==================================================================================================== a whole claim, with no service listed
def test_a_whole_claim_refused_with_no_service_is_one_refusal(w):
    office(w)
    part = claim(204, "CAS*CO*B7*88.00~", CHARGE, "72.00", dos="20260301", **TWO)              # (paid in part, and no service listed: no refusal)
    after = claim(205, "CAS*CO*B7*88.00~CAS*OA*23*72.00~", CHARGE, "0.00", dos="20260301", **TWO)       # (what another insurer paid is taken off)
    w.remit([whole(200, **TWO), whole(201, "50", **TWO), whole(202, "243", **TWO), whole(203, status="2", **TWO), part, after], LATE, *ANTHEM)
    run(w)
    s = one(w)
    assert (s["lines"], s["claims"], s["charge_cents"], s["codes"], s["sign_state"]) == (1, 1, 16000, [], "now")
    assert left(w) == {"second": (2, 32000), "near": (1, 16000)}
    (line,) = lines(w, s)["rows"]
    assert (line["bill"], line["code"], line["service_date"], line["payment_date"], line["said"]) == (bill(200), None, "2026-03-01", "2026-04-02", "B7")


def test_whole_claims_refused_again_taken_back_or_paid_later(w):
    """The same claim refused twice is one; one taken back is none; one whose services were paid later is paid; one whose services came
    refused on lines is counted there; one another insurer had paid by then, that day too, was asked second; and what another insurer paid
    later is no answer of this one, though no longer unpaid (206)."""
    office(w)
    w.remit([visit(204, *FULL, dos="20260301", **TWO)], "20260305", *UNITED)
    w.remit([visit(205, *FULL, dos="20260301", **TWO)], "20260310", *UNITED)
    w.remit([whole(i, **TWO) for i in (200, 201, 202, 203, 204, 205, 206)], "20260310", *ANTHEM)
    back = claim(201, f"CAS*CO*B7*-{CHARGE}~", f"-{CHARGE}", "0.00", dos="20260301", status="22", **TWO)
    w.remit([whole(200, **TWO), back, visit(202, *FULL, dos="20260301", npi=DOC), refused(203, **TWO)], LATE, *ANTHEM)
    w.remit([visit(206, *FULL, dos="20260301", **TWO)], LATE, *UNITED)
    run(w)
    s = one(w)
    assert (s["lines"], s["claims"], s["answered"], s["unpaid_cents"], s["first_month"]) == (4, 3, 1, 32000, "2026-03")
    assert left(w) == {"again": (2, 32000), "taken_back": (1, 16000), "second": (2, 32000)}
    assert [(r["bill"], r["code"], r["answered"], r["payment_date"]) for r in lines(w, s)["rows"]] == [
        (bill(200), None, False, "2026-04-02"), (bill(202), None, True, "2026-03-10"), (bill(203), CODE, False, "2026-04-02"), (bill(206), None, False, "2026-03-10")]


def test_a_whole_claim_refused_taken_back_and_refused_again_on_one_day(w):
    """In one remittance: the last answer stands. On a second check of that day too: still one."""
    office(w)
    back = claim(200, f"CAS*CO*B7*-{CHARGE}~", f"-{CHARGE}", "0.00", dos="20260301", status="22", **TWO)
    w.remit([whole(200, **TWO), back, whole(200, **TWO)], LATE, *ANTHEM)
    run(w)
    assert (one(w)["lines"], one(w)["sign_state"], left(w)) == (1, "now", {"taken_back": (1, 16000)})
    w.remit([back, whole(200, **TWO)], LATE, *ANTHEM)
    run(w)
    assert (one(w)["lines"], one(w)["sign_state"]) == (1, "now")


def test_the_same_whole_claim_on_two_checks_of_a_day_and_a_bill_in_two_parts(w):
    """200 comes twice on one day: one. The bill 201 was sent in two parts, each refused whole; a payment of a service of it later pays both,
    since nothing says of which part it is. 202 is refused on two days: one, from the first of them to the last. 203 and 204, of one charge
    and one day, are two bills."""
    office(w)
    w.remit([whole(202, **TWO)], "20260310", *ANTHEM)
    w.remit([whole(202, **TWO)], LATE, *ANTHEM)
    run(w)
    assert (one(w)["lines"], one(w)["first_month"], one(w)["last_month"], left(w)) == (1, "2026-03", "2026-04", {"again": (1, 16000)})
    for charge in (CHARGE, "90.00"):
        w.remit([whole(200, **TWO), whole(201, charge=charge, **TWO)], "20260310", *ANTHEM)
    for i in (203, 204):
        w.remit([whole(i, **TWO)], "20260312", *ANTHEM)
    w.remit([visit(202, *FULL, dos="20260301", npi=DOC)], LATE, *ANTHEM)
    run(w)
    assert (one(w)["lines"], one(w)["claims"], one(w)["charge_cents"], one(w)["answered"], left(w)) == (6, 6, 89000, 1, {"again": (2, 32000)})
    w.remit([visit(201, *FULL, dos="20260301", npi=DOC)], LATE, *ANTHEM)
    run(w)
    assert (one(w)["lines"], one(w)["answered"], one(w)["unpaid_cents"]) == (6, 3, 48000)


def test_the_clinician_of_a_whole_claim_by_the_claim_as_sent(w):
    """As the map names whoever billed a line. The remittance names nobody: 200 is the clinician's the practice's own claim names; 201 has
    none on file, 202's names the practice's own number and 203's somebody of no known type. It names the practice's own number: nobody
    again (204), or whom the claim names (205). 206 it names by a person's own number, whatever is known of them."""
    office(w)
    own, other = "1" + "7" * 8 + "2", "1" + "9" * 9
    practice, untyped = {"npi": own, "prov": "2*TEST DERMATOLOGY*"}, {"npi": other, "prov": "1*UNTYPED*PAT"}
    for at, who in ((320, TWO), (360, practice)):               # (whose number is of which type is read from what Medicare pays under it)
        w.remit([visit(at + k, "99214", "223.65", "127.80", dos="20260110", cfi="MB", **who) for k in range(25)], "20260201", "KY MEDICARE", "15102")
    w.remit([whole(i).replace(f"NM1*82*1*DOCTOR*ONE****XX*{DOC}~", "") for i in (200, 201, 202, 203)]
            + [whole(204, **practice), whole(205, **practice), whole(206, **untyped)], LATE, *ANTHEM)
    for i, npi in ((200, DOC2), (202, own), (203, other), (205, DOC2)):
        sent(w, i, npi)
    run(w)
    assert (one(w)["claims"], one(w, who="unattributed")["claims"], one(w, who=other)["claims"], len(signs(w))) == (2, 4, 1, 3)


def test_a_whole_claim_goes_to_the_plan_its_contract_class_names(w):
    """A class no line on file has, another insurer, and a Medicare plan or an HMO of the same insurer: no plan of the map, so no sign."""
    office(w)
    w.remit(many(300, 12, *FULL, cls="OAK PPO"), PAID, *ANTHEM)
    w.remit([whole(200, cls="OAK PPO", **TWO), whole(201, cls="ELM PPO", **TWO), whole(203, cls="OAK PPO", cfi="16", **TWO),
             whole(204, cfi="HM", **TWO)], LATE, *ANTHEM)
    w.remit([whole(202, **TWO)], LATE, "HUMANA", "HUMAN")
    run(w)
    assert one(w, "Anthem commercial PPO (OAK PPO)")["claims"] == 1 and len(signs(w)) == 1
    assert left(w) == {"no_plan": (4, 64000)}, "a plan no line on file is on"


def test_a_whole_claim_of_an_employer_with_prices_of_its_own_is_on_its_plan(w):
    """The employer's group on the claim names the plan; a group with no plan of its own is on the one most of the insurer's lines have."""
    staff(w)
    own = "GRP" + "8" * 4 + "01"
    for at, (code, charge, usual, theirs) in enumerate((("99213", "160.00", "72.00", "90.00"), ("11102", "150.00", "90.00", "120.00"), ("17110", "180.00", "110.00", "140.00"))):
        w.remit(many(300 + 100 * at, 40, code, charge, usual) + many(350 + 100 * at, 30, code, charge, theirs, group=own), PAID, *ANTHEM)
    w.remit([whole(200, group=own, **TWO), whole(201, group="GRP" + "9" * 4 + "02", **TWO), whole(202, **TWO)], LATE, *ANTHEM)
    run(w)
    usual, theirs = sorted((s for s in signs(w)), key=lambda s: -s["lines"])
    rows = {p["plan_id"]: p["list_id"] for p in got(w.store.conn, "imap_plans")}
    assert (usual["lines"], theirs["lines"]) == (2, 1) and rows[usual["plan_id"]] != rows[theirs["plan_id"]]
    assert [r["bill"] for r in lines(w, theirs)["rows"]] == [bill(200)]


# ========================================================================================================== who, and on which plan
def test_the_clinician_the_claim_as_sent_names(w):
    """Where the remittance names nobody the practice's own claim does; where neither does, the page says so and asks for the name."""
    office(w)
    w.remit(many(300, 12, *FULL, dos="20260110", **TWO), "20260201", *ANTHEM)       # (so that DOC2 is known to be a person)
    w.remit([visit(320 + k, "99214", "223.65", "127.80", dos="20260110", cfi="MB", **TWO) for k in range(25)], "20260201", "KY MEDICARE", "15102")
    quiet = lambda i: refused(i).replace(f"NM1*82*1*DOCTOR*ONE****XX*{DOC}~", "")         # noqa: E731
    w.remit([quiet(200), quiet(201)], LATE, *ANTHEM)
    sent(w, 200, DOC2)
    run(w)
    named, unnamed = one(w), one(w, who="unattributed")
    assert (named["lines"], named["before_n"], unnamed["lines"], unnamed["name"]) == (1, 12, 1, "No clinician named")
    assert unnamed["ask"] == [sg.ASK["list"].format(who="the clinician it means (the remittance names none)")] and unnamed["clinician"] is None


def test_a_clinician_by_the_providers_tabs_name(w):
    office(w)
    w.remit([refused(200, **TWO)], LATE, *ANTHEM)
    run(w)
    assert one(w)["name"] == f"NPI {DOC2}"
    activity.ensure_schema(w.store.conn)
    w.store.conn.execute("INSERT INTO provider_roster (provider_id, name, kind, tier) VALUES (?, 'Doctor, Two', 'person', 'physician')", (DOC2,))
    assert (one(w)["name"], one(w)["clinician"]) == ("Doctor, Two", "physician")


def test_a_plan_too_small_to_name_is_counted_never_named(w):
    office(w)
    w.remit([refused(200 + k, **TWO) for k in range(5)], LATE, "HUMANA", "HUMAN")
    w.remit([refused(210, **TWO)], LATE, *ANTHEM)
    run(w)
    assert {s["plan"] for s in signs(w)} == {PPO} and left(w) == {"small": (5, 80000)}
    held = json.dumps([[list(map(str, r.values())) for r in got(w.store.conn, t)] for t in sg.TABLES])
    assert "HUMANA" not in held.upper() and got(w.store.conn, "imap_signs", "plan_id = ''") == []


def test_one_small_insurer_says_nothing_of_another(w):
    """Small insurers are one row of the map. That one of them paid the clinician since does not mean the other has them on its list."""
    office(w)
    w.remit([*(refused(200 + k, **TWO) for k in range(3)), *many(210, 4, *FULL)], LATE, "HUMANA", "HUMAN")
    w.remit(many(220, 6, *FULL, **TWO), PAID, "CIGNA", "CIGNA")
    run(w)
    s = one(w, "Small insurers")
    assert (s["sign_state"], s["lines"], s["since_n"], s["worth_lines"]) == ("now", 3, 0, 0), "nor does what one pays say what the other would"
    w.remit([refused(230, **TWO)], LATE, "CIGNA", "CIGNA")                  # one of the other as well: a sign of its own
    run(w)
    assert [(s["plan"], s["lines"], s["sign_state"]) for s in signs(w)] == [("Small insurers", 3, "now"), ("Small insurers", 1, "settled")]


def test_a_sign_of_fewer_than_eleven_patients_is_marked(w):
    """By patients, not by visits: Ask and the page say that the figures are of a few people."""
    office(w)
    w.remit([refused(200 + k, **TWO) for k in range(10)], LATE, *ANTHEM)
    run(w)
    assert one(w)["few_patients"] is True
    w.remit([refused(210, pat=200, **TWO)], LATE, *ANTHEM)
    run(w)
    assert (one(w)["lines"], one(w)["few_patients"]) == (11, True)
    w.remit([refused(211, **TWO)], LATE, *ANTHEM)
    run(w)
    assert (one(w)["lines"], one(w)["few_patients"]) == (12, False)


# =========================================================================================================== paid before, between, since
def test_what_the_plan_paid_before_between_and_since(w):
    """By the day of the visit, since a plan's list goes by it: the visits refused are of March 10 and March 20."""
    office(w)
    days = {"20260301": 2, "20260309": 1, "20260310": 1, "20260315": 2, "20260319": 1, "20260320": 1, "20260325": 3}
    at = 300
    for day, n in days.items():
        w.remit(many(at, n, *FULL, dos=day, **TWO), PAID, *ANTHEM)
        at += n
    w.remit([refused(200, dos="20260310", **TWO), refused(201, dos="20260320", **TWO)], LATE, *ANTHEM)
    run(w)
    s = one(w)
    assert (s["before_n"], s["between_n"], s["since_n"], s["sign_state"]) == (3, 4, 4, "settled")


def test_only_full_price_shows_that_the_plan_has_the_clinician(w):
    """A visit all on the patient's deductible at the plan's price does: each January nothing is paid. At another price it does not, nor
    does a procedure paid at half, a second insurer's payment, one taken back, or a visit of another clinician."""
    office(w)
    w.remit([refused(200, dos="20260301", **TWO)], LATE, *ANTHEM)
    half = claim(300, sv("17110", "180.00", "50.00", "50.00", "1", "CAS*CO*45*80.00~CAS*CO*59*50.00~", "20260310"), "180.00", "50.00", dos="20260310", **TWO)
    w.remit([half, on_patient(301, "50.00", dos="20260310", **TWO), visit(302, *FULL, dos="20260310", status="2", **TWO),
             visit(303, *FULL, dos="20260310", **TWO), visit(304, *FULL, dos="20260310"),
             on_patient(306, dos="20260310", **TWO).replace(f"CLP*{pcn(306)}*1*", f"CLP*{pcn(306)}*2*")], PAID, *ANTHEM)
    w.remit([reversal(303, *FULL, dos="20260310", **TWO)], "20260420", *ANTHEM)
    run(w)
    assert (one(w)["sign_state"], one(w)["since_n"]) == ("now", 0)
    w.remit([on_patient(305, dos="20260310", **TWO)], "20260421", *ANTHEM)
    run(w)
    assert (one(w)["sign_state"], one(w)["since_n"]) == ("settled", 1)
    w.remit([visit(305, *FULL, dos="20260310", **TWO)], "20260428", *ANTHEM)        # answered again, with a payment: one visit
    run(w)
    assert one(w)["since_n"] == 1


def test_a_refusal_paid_later_is_not_lost(w):
    office(w)
    w.remit([refused(200 + k, dos=f"202603{k + 1:02d}", **TWO) for k in range(4)], "20260320", *ANTHEM)
    w.remit([visit(200, *FULL, dos="20260301", npi=DOC), on_patient(201, dos="20260302", npi=DOC)], LATE, *ANTHEM)
    run(w)
    s = one(w)
    assert (s["lines"], s["answered"], s["unpaid"], s["charge_cents"], s["unpaid_cents"], s["sign_state"]) == (4, 2, 2, 64000, 32000, "now")
    w.remit([visit(202, *FULL, dos="20260303", npi=DOC), visit(203, *FULL, dos="20260304", npi=DOC)], "20260420", *ANTHEM)
    run(w)
    assert (one(w)["answered"], one(w)["unpaid_cents"], one(w)["sign_state"]) == (4, 0, "settled")


# ================================================================================================================== the state
def _r(visit_day: str, day: str = "", code: str = CODE, answered: bool = False) -> sg.Refused:
    return sg.Refused("k", code, "B7", "B7", visit_day, day or visit_day, day or visit_day, 16000, None, answered, 1)


def test_the_states_edge_by_edge():
    lately = sg.lately_from("2026-05-05")
    assert lately == "2025-12" and sg.lately_from("2026-06-30") == "2026-01" and sg.lately_from(None) == "~"
    new, old, other = "2026-03-01", "2025-06-10", "11102"
    says = lambda *a: sg.state_of(*a, lately)            # noqa: E731
    assert says([_r(new)], []) == ("now", []), "one line, lately, and nothing since"
    assert says([_r("2025-11-20", "2025-12-01")], []) == ("now", []) and says([_r("2025-11-20", "2025-11-30")], []) == ("old", [])
    assert says([_r(old)] * 2, []) == ("old", []) and says([_r(old)] * 2, [(new, CODE)]) == ("old", []) and says([_r(old)] * 3, []) == ("untold", [])
    assert says([_r(old)] * 3, [(new, CODE)]) == ("settled", [])
    assert says([_r(new)], [("2026-02-28", CODE)]) == ("now", []) and says([_r(new)], [(new, other)]) == ("settled", []), "the same day says it"
    assert says([_r(new, answered=True)], []) == ("settled", []) and says([_r(new, answered=True), _r(new)], []) == ("now", [])
    # other services are paid, one is still refused: from the third time on, lately, and not paid since
    assert says([_r(new, code=other)] * 3, [("2026-04-01", CODE)]) == ("some", [other])
    assert says([_r(new, code=other)] * 2, [("2026-04-01", CODE)]) == ("settled", [])
    assert says([_r(new, code=other)] * 3, [("2026-04-01", CODE), (new, other)]) == ("settled", [])
    assert says([_r(old, code=other)] * 3 + [_r(new)], [("2026-04-01", CODE)]) == ("settled", [])
    assert says([_r(new, code=other)] * 2 + [_r(new, code=other, answered=True)], [("2026-04-01", CODE)]) == ("settled", [])
    assert says([_r(new, code="")] * 3, [("2026-04-01", CODE)]) == ("settled", []), "a whole claim names no code"


def test_once_or_twice_long_ago_is_counted_not_listed(w):
    office(w)
    w.remit([refused(200, dos="20250601", **TWO), refused(201, dos="20250601", npi=NP, prov="1*NURSE*PRAC")], LONG_AGO, *ANTHEM)
    w.remit([refused(210 + k, dos="20250601", npi=NP, prov="1*NURSE*PRAC") for k in range(2)], LONG_AGO, *UNITED)
    w.remit(many(300, 12, *FULL), PAID, *UNITED)
    w.remit([refused(220 + k, dos="20250601", **TWO) for k in range(3)], LONG_AGO, *UNITED)
    run(w)
    assert [(s["who"], s["sign_state"], s["lines"]) for s in signs(w)] == [(DOC2, "untold", 3)]
    assert left(w) == {"old": (4, 64000)} and len(got(w.store.conn, "imap_sign_lines")) == 3, "only the services of what is listed are kept"
    assert sg.signs_answer(w.store.conn, plan=signs(w)[0]["plan_id"])["left"] == [], "what is left out is the whole map's, not one plan's"


def test_a_service_still_refused_while_the_others_are_paid(w):
    office(w)
    w.remit(many(300, 5, *FULL, dos="20260310", **TWO), PAID, *ANTHEM)
    w.remit([refused(200 + k, code="88305", charge="200.00", dos="20260305", **TWO) for k in range(3)] + [refused(210, dos="20260305", **TWO)], LATE, *ANTHEM)
    run(w)
    s = one(w)
    assert (s["sign_state"], s["since_n"], [(c["code"], c["lines"]) for c in s["codes"]], s["lines"]) == ("some", 5, [("88305", 3)], 4)
    assert s["codes"][0]["family"] == read._family("88305")


def test_still_refused_are_those_the_plan_did_not_put_right(w):
    """Five pathology services refused, two of them paid later, and other visits paid in full since: three are still refused."""
    office(w)
    w.remit(many(300, 5, *FULL, dos="20260310", **TWO), PAID, *ANTHEM)
    slides = [(200 + k, f"2026030{k + 1}") for k in range(5)]
    w.remit([refused(i, code="88305", charge="200.00", dos=day, **TWO) for i, day in slides], LATE, *ANTHEM)
    w.remit([visit(i, "88305", "200.00", "50.00", dos=day, **TWO) for i, day in slides[:2]], "20260420", *ANTHEM)
    run(w)
    s = one(w)
    assert (s["sign_state"], s["lines"], s["answered"], s["unpaid"], [(c["code"], c["lines"]) for c in s["codes"]]) == ("some", 5, 2, 3, [("88305", 3)])


def test_what_still_happens_comes_first_by_dollars(w):
    office(w)
    w.remit(many(300, 12, *FULL), PAID, *UNITED)
    w.remit([refused(200, **TWO)], LATE, *ANTHEM)
    w.remit([refused(210 + k, npi=NP, prov="1*NURSE*PRAC") for k in range(2)], LATE, *ANTHEM)
    w.remit([refused(220 + k) for k in range(5)], LATE, *UNITED)                 # DOC, whom it paid in full since
    run(w)
    assert [(s["plan"], s["who"], s["sign_state"], s["unpaid_cents"]) for s in signs(w)] == [
        (PPO, NP, "now", 32000), (PPO, DOC2, "now", 16000), (plan(w, "UnitedHealth commercial PPO")["name"], DOC, "settled", 80000)]
    of_one = answer(w, plan(w, PPO)["plan_id"])
    assert of_one["signs"] == signs(w)[:2] and of_one["left"] == [] and of_one["plan_id"] == plan(w, PPO)["plan_id"]
    # with nothing unpaid it comes after those with something, however much was charged
    w.remit([visit(210 + k, *FULL, dos="20260301", npi=NP, prov="1*NURSE*PRAC") for k in range(2)], "20260420", *UNITED)
    run(w)
    assert [(s["who"], s["sign_state"], s["charge_cents"], s["unpaid_cents"]) for s in signs(w)][:2] == [(DOC2, "now", 16000, 16000), (NP, "now", 32000, 0)]


# ================================================================================================================== what it is worth
def test_what_the_refused_services_would_be_allowed(w):
    """At the plan's own price, for every unit billed and never above the charge; at its price list's for what it was never billed; with
    no price in the map, no figure. An answered one is worth nothing more."""
    office(w)
    w.remit(many(300, 25, "11102", "150.00", "90.00"), PAID, *ANTHEM)
    w.remit([refused(200, **TWO), refused(201, code="11102", charge="150.00", units="2", **TWO), refused(202, charge="50.00", **TWO),
             refused(203, code="17000", charge="90.00", **TWO), refused(204, **TWO), whole(205, **TWO)], LATE, *ANTHEM)
    w.remit([visit(204, *FULL, dos="20260301", npi=DOC)], "20260420", *ANTHEM)
    run(w)
    s = one(w)
    assert (s["lines"], s["answered"], s["worth_lines"], s["worth_cents"], s["worth_own"]) == (6, 1, 3, 7200 + 15000 + 5000, 3)
    assert {r["bill"][-3:]: r["worth_cents"] for r in lines(w, s)["rows"]} == {"200": 7200, "201": 15000, "202": 5000, "203": None, "204": None, "205": None}


def test_the_price_of_its_price_list_for_what_the_plan_was_never_billed(w):
    office(w)
    w.remit(many(300, 25, "11102", "150.00", "90.00"), PAID, *ANTHEM)
    w.remit(many(400, 12, *FULL, cls="OAK PPO"), PAID, *ANTHEM)
    w.remit([refused(200, code="11102", charge="150.00", cls="OAK PPO", **TWO)], LATE, *ANTHEM)
    run(w)
    assert plan(w, "Anthem commercial PPO (OAK PPO)")["list_id"] == plan(w, PPO)["list_id"]
    s = one(w, "Anthem commercial PPO (OAK PPO)")
    assert (s["worth_cents"], s["worth_lines"], s["worth_own"], [r["worth_from"] for r in lines(w, s)["rows"]]) == (9000, 1, 0, ["list"])


# ================================================================================================================ the price of its day
# what the plan paid for a visit in 2025, until the summer of 2026, and since
LAST_YEAR, UNTIL_JULY = (2000, 30, "2025-07-07", "80.00", {"every": 5}), (2100, 24, "2026-01-05", "72.00", {"every": 5})
SINCE_JULY = (2200, 20, "2026-07-06", "65.00", {"every": 5})


def _refused_in_june(w: World) -> None:
    """DOC2's visits of June 2 are refused, and those of June 10 to 17 allowed at $72.00, all of it on the patient's deductible."""
    w.remit([refused(200 + k, dos="20260602", **TWO) for k in range(4)], "20260615", *ANTHEM)
    w.remit([on_patient(300 + k, dos=f"202606{10 + k}", **TWO) for k in range(8)], "20260629", *ANTHEM)


@pytest.mark.parametrize("paid", [(UNTIL_JULY,), (UNTIL_JULY, SINCE_JULY), (LAST_YEAR, UNTIL_JULY, (2200, 12, *SINCE_JULY[2:]))],
                         ids=["no_change", "a_change_in_july", "few_payments_since_and_last_years_price"])
def test_a_price_that_moved_later_unsettles_nothing(w, paid):
    """The plan's price of June was $72.00, whatever it pays since July and paid the year before: the visits of June show that it has the
    clinician, and the four refused are worth $72.00 each."""
    staff(w)
    came(w, *paid)
    _refused_in_june(w)
    run_in_november(w)
    s = one(w)
    assert (s["sign_state"], s["since_n"], s["worth_lines"], s["worth_cents"], s["worth_own"]) == ("settled", 8, 4, 28800, 4)


def test_a_price_that_moved_with_the_new_year_unsettles_nothing(w):
    """Refused in October 2025, visits of November 2025 at that year's $72.00 on the deductible, and $65.00 since January."""
    staff(w)
    came(w, (2000, 24, "2025-06-02", "72.00", {"every": 5}), (2100, 30, "2026-01-05", "65.00", {"every": 5}))
    w.remit([refused(200 + k, dos="20251006", **TWO) for k in range(4)], "20251020", *ANTHEM)
    w.remit([on_patient(300 + k, dos=f"202511{10 + k}", **TWO) for k in range(8)], "20251128", *ANTHEM)
    run_in_november(w)
    s = one(w)
    assert (s["sign_state"], s["since_n"], s["worth_cents"], s["worth_own"]) == ("settled", 8, 28800, 4)


def test_each_side_of_a_change_has_its_own_price(w):
    """Refused in June and in July: $72.00 and $65.00. A visit on the deductible is paid in full at the price of its own day alone: in August
    not at $72.00, in June not at $65.00."""
    staff(w)
    came(w, LAST_YEAR, UNTIL_JULY, SINCE_JULY)
    days = "20260602", "20260714", "20251006", "20260706", "20260705"
    w.remit([refused(200 + k, dos=day, **TWO) for k, day in enumerate(days)], "20260731", *ANTHEM)
    w.remit([on_patient(300, dos="20260803", **TWO), on_patient(301, "65.00", dos="20260629", **TWO)], "20260831", *ANTHEM)
    run_in_november(w)
    s = one(w)
    assert {r["bill"][-3:]: (r["worth_cents"], r["worth_from"]) for r in lines(w, s)["rows"]} == {
        "200": (7200, "plan"), "201": (6500, "plan"), "202": (8000, "plan"), "203": (6500, "plan"), "204": (7200, "plan")}
    assert (s["sign_state"], s["before_n"], s["between_n"], s["since_n"]) == ("now", 0, 0, 0)
    w.remit([on_patient(302, "65.00", dos="20260803", **TWO), on_patient(303, dos="20260629", **TWO)], "20260831", *ANTHEM)
    run_in_november(w)
    assert (one(w)["sign_state"], one(w)["between_n"], one(w)["since_n"]) == ("settled", 1, 1)


@pytest.mark.parametrize("since, now", [(22, (8000, "list")), (12, (None, None))], ids=["enough_since", "too_few_since"])
def test_what_its_price_list_paid_that_day(w, since, now):
    """OAK was never billed a biopsy: what the list it shares pays for one, of the year of the service and on its side of a change. Where the list
    says no price in that year (17110: three payments), or since the change, the page has none, and never the one of the year before. What the
    list paid until the change stays known."""
    staff(w)
    biopsy, wart = {"code": "11102", "charge": "250.00", "every": 4}, {"code": "17110", "charge": "250.00", "every": 4}
    came(w, (2000, 24, "2025-07-07", "100.00", biopsy), (2100, 24, "2026-01-05", "90.00", biopsy), (2200, since, "2026-07-06", "80.00", biopsy),
         (2300, 24, "2025-07-07", "110.00", wart), (2400, 3, "2026-01-05", "110.00", wart), (2500, 12, "2026-01-05", "72.00", {"cls": "OAK PPO"}),
         (2600, 24, "2026-01-05", "72.00"))
    asked = ("11102", "20251006"), ("11102", "20260602"), ("11102", "20260714"), ("17110", "20251006"), ("17110", "20260602")
    w.remit([refused(200 + k, code=code, charge="250.00", dos=day, cls="OAK PPO", **TWO) for k, (code, day) in enumerate(asked)], "20260731", *ANTHEM)
    run_in_november(w)
    assert plan(w, "Anthem commercial PPO (OAK PPO)")["list_id"] == plan(w, PPO)["list_id"]
    s = one(w, "Anthem commercial PPO (OAK PPO)")
    assert {r["bill"][-3:]: (r["worth_cents"], r["worth_from"]) for r in lines(w, s)["rows"]} == {
        "200": (10000, "list"), "201": (9000, "list"), "202": now, "203": (11000, "list"), "204": (None, None)}
    assert (s["worth_lines"], s["worth_own"], s["worth_cents"], s["unpaid"]) == (3 + (now[0] is not None), 0, 30000 + (now[0] or 0), 5)


BIOPSY = {"code": "11102", "charge": "250.00", "every": 4}
CLASSES = {name: {"cls": f"{name} PPO"} for name in ("MAPLE", "ELDER", "BIRCH", "CEDAR", "HOLLY")}


def _taken_along(w: World, since: int) -> None:
    """A price list that paid $90.00 for a biopsy until July and $80.00 since (`since`: on how many payments), and five plans on it. MAPLE was paid
    the list's price three times until then, and never since. ELDER was paid $50.00 six times this year, BIRCH three times, and CEDAR last year
    alone. HOLLY was paid the list's three times, and $85.00 six times since."""
    staff(w)
    came(w, (2000, 24, "2026-01-05", "90.00", BIOPSY), (2100, since, "2026-07-06", "80.00", BIOPSY), (2150, 24, "2026-01-05", "72.00"),
         *((2200 + 20 * k, 12, "2026-01-05", "72.00", cls) for k, cls in enumerate(CLASSES.values())),
         *((2300 + 10 * k, n, first, allowed, BIOPSY | CLASSES[name]) for k, (name, n, first, allowed) in enumerate((
             ("MAPLE", 3, "2026-01-07", "90.00"), ("ELDER", 6, "2026-01-07", "50.00"), ("BIRCH", 3, "2026-01-07", "50.00"),
             ("CEDAR", 6, "2025-07-07", "50.00"), ("HOLLY", 3, "2026-01-07", "90.00"), ("HOLLY", 6, "2026-07-07", "85.00")))))


@pytest.mark.parametrize("since, now", [(20, (8000, "list")), (9, (None, None))], ids=["enough_since", "too_few_since"])
def test_a_plan_its_price_list_took_along(w, since, now):
    """MAPLE's price is the list's, before and since. What the list pays or paid says nothing of a plan it paid another amount: ELDER's own price
    stands, and nobody knows what BIRCH or CEDAR pays this year. HOLLY was paid the list's price until July, and its page shows the one since."""
    _taken_along(w, since)
    w.remit([refused(200 + 2 * k + late, code="11102", charge="250.00", dos=("20260602", "20260714")[late], **cls, **TWO)
             for k, cls in enumerate(CLASSES.values()) for late in (0, 1)], "20260731", *ANTHEM)
    run_in_november(w)
    assert worth_of(w, "MAPLE") == [(9000, "list"), now] and worth_of(w, "ELDER") == [(5000, "plan")] * 2
    assert worth_of(w, "HOLLY") == [(9000, "list"), (8500, "plan")] and worth_of(w, "BIRCH") == worth_of(w, "CEDAR") == [(None, None)] * 2


def worth_of(w: World, cls: str) -> list[tuple]:
    """What the refused services of a contract class of Anthem's are worth, and from where, by the day of the service."""
    return [(r["worth_cents"], r["worth_from"]) for r in reversed(lines(w, one(w, f"Anthem commercial PPO ({cls} PPO)"))["rows"])]


ON_THEIR_OWN = {name: {"cls": f"{name} PPO"} for name in ("ASPEN", "HAZEL", "LARCH", "WILLOW", "ROWAN")}


def _on_their_own(w: World) -> None:
    """The same list, and five plans whose own payments since say something. ASPEN's first ones are of July, three at the list's $80.00; so are
    HAZEL's, six at $85.00, and LARCH's, three at the $90.00 of before. WILLOW goes on at $90.00, three times until July and three since; ROWAN
    twice and twice."""
    staff(w)
    daily = BIOPSY | {"every": 1}
    came(w, (2000, 90, "2026-01-05", "90.00", daily), (2100, 90, "2026-07-06", "80.00", daily), (2200, 24, "2026-01-05", "72.00"),
         *((2300 + 20 * k, 12, "2026-01-05", "72.00", cls) for k, cls in enumerate(ON_THEIR_OWN.values())),
         *((2400 + 10 * k, n, first, allowed, BIOPSY | ON_THEIR_OWN[name]) for k, (name, n, first, allowed) in enumerate((
             ("ASPEN", 3, "2026-07-07", "80.00"), ("HAZEL", 6, "2026-07-07", "85.00"), ("LARCH", 3, "2026-07-07", "90.00"),
             ("WILLOW", 3, "2026-01-07", "90.00"), ("WILLOW", 3, "2026-07-08", "90.00"), ("ROWAN", 2, "2026-01-07", "90.00"),
             ("ROWAN", 2, "2026-07-08", "90.00")))))


def test_a_plans_own_payments_since_its_lists_change_say_whether_it_went_along(w):
    """A service of June, at the price of June: ASPEN is on the list, so it was worth what the list paid then, and not July's price. HAZEL pays its
    own price, the only one known of it. LARCH, WILLOW and ROWAN did not go along; what LARCH and ROWAN pay since is too little known to say."""
    _on_their_own(w)
    w.remit([refused(200 + 2 * k + late, code="11102", charge="250.00", dos=("20260602", "20260714")[late], **cls, **TWO)
             for k, cls in enumerate(ON_THEIR_OWN.values()) for late in (0, 1)], "20260731", *ANTHEM)
    run_in_november(w)
    assert worth_of(w, "ASPEN") == [(9000, "list"), (8000, "list")] and worth_of(w, "HAZEL") == [(8500, "plan")] * 2
    assert worth_of(w, "WILLOW") == [(9000, "plan")] * 2 and worth_of(w, "LARCH") == worth_of(w, "ROWAN") == [(9000, "list"), (None, None)]


def test_a_second_procedure_at_half_does_not_say_that_a_plan_left_its_list(w):
    """The same list. PINE's first biopsies are of July, two at the list's $80.00 and three at $40.00, each the second procedure of its day, which
    insurers pay at about half. SPRUCE had two at $90.00 and three such at $45.00 until June. Both are on the list: a biopsy of June was worth the $90.00
    the list paid then, not July's $80.00."""
    staff(w)
    daily, beside = BIOPSY | {"every": 1}, BIOPSY | {"second": True}
    pine, spruce = ({"cls": f"{name} PPO"} for name in ("PINE", "SPRUCE"))
    came(w, (2000, 90, "2026-01-05", "90.00", daily), (2100, 90, "2026-07-06", "80.00", daily), (2200, 24, "2026-01-05", "72.00"),
         (2300, 12, "2026-01-05", "72.00", pine), (2320, 12, "2026-01-05", "72.00", spruce),
         (2400, 2, "2026-07-07", "80.00", BIOPSY | pine), (2410, 3, "2026-07-08", "40.00", beside | pine),
         (2420, 2, "2026-01-07", "90.00", BIOPSY | spruce), (2430, 3, "2026-01-08", "45.00", beside | spruce))
    w.remit([refused(200 + 2 * k + late, code="11102", charge="250.00", dos=("20260602", "20260714")[late], **cls, **TWO)
             for k, cls in enumerate((pine, spruce)) for late in (0, 1)], "20260731", *ANTHEM)
    run_in_november(w)
    assert worth_of(w, "PINE") == worth_of(w, "SPRUCE") == [(9000, "list"), (8000, "list")]


def test_a_plans_own_change_beside_its_lists(w):
    """FIR paid $60.00 for a visit until June and pays its list's $72.00 since July, while the list stayed as it was. ALDER paid $60.00 for a biopsy
    until March, then the list's $90.00, until the list went to $80.00 in July. A service is worth the price of its own stretch."""
    staff(w)
    daily, fir, alder = BIOPSY | {"every": 1}, {"cls": "FIR PPO", "every": 8}, BIOPSY | {"cls": "ALDER PPO", "every": 8}
    came(w, (2000, 60, "2026-01-05", "72.00", {"every": 4}), (2100, 60, "2026-01-05", "90.00", daily), (2200, 60, "2026-07-06", "80.00", daily),
         (2300, 8, "2026-04-07", "60.00", fir), (2310, 8, "2026-07-07", "72.00", fir),
         (2320, 8, "2026-01-07", "60.00", alder), (2330, 8, "2026-04-08", "90.00", alder))
    w.remit([refused(200 + k, dos=day, cls="FIR PPO", **TWO) for k, day in enumerate(("20260602", "20260803"))]
            + [refused(210 + k, code="11102", charge="250.00", dos=day, cls="ALDER PPO", **TWO) for k, day in enumerate(("20260210", "20260512", "20260803"))],
            "20260831", *ANTHEM)
    run_in_november(w)
    assert worth_of(w, "FIR") == [(6000, "plan"), (7200, "list")]
    assert worth_of(w, "ALDER") == [(6000, "plan"), (9000, "plan"), (8000, "list")]


def test_a_plan_with_no_payment_that_year_and_never_on_its_lists_price_has_none(w):
    """CEDAR was paid $50.00 in 2024 and in 2026, and nothing in 2025, when the list went from $90.00 to an amount that too few payments say. Neither
    is a price of CEDAR's: what it refused in 2025 has none, before the change and since."""
    staff(w)
    cedar = {"cls": "CEDAR PPO"}
    came(w, (2000, 24, "2025-01-06", "90.00", BIOPSY), (2100, 9, "2025-07-07", "80.00", BIOPSY), (2200, 24, "2025-01-06", "72.00"),
         (2300, 12, "2026-01-05", "72.00", cedar), (2400, 6, "2024-03-04", "50.00", BIOPSY | cedar), (2500, 6, "2026-01-05", "50.00", BIOPSY | cedar))
    w.remit([refused(200 + k, code="11102", charge="250.00", dos=day, **cedar, **TWO) for k, day in enumerate(("20250602", "20250714", "20260602"))],
            "20260731", *ANTHEM)
    run_in_november(w)
    assert worth_of(w, "CEDAR") == [(None, None), (None, None), (5000, "plan")]


def test_the_price_of_a_year_the_plans_page_does_not_show(w):
    """The plan's payments of 2026 agree on no price, so its page shows none. The visits refused in 2025 are held to that year's price on their
    side of its change all the same, one of 2024 to that of 2024, and those of 2026 to none."""
    staff(w)
    every = {"every": 5}
    came(w, (2000, 24, "2024-03-04", "68.00", every), (2100, 24, "2025-01-06", "72.00", every), (2200, 20, "2025-07-07", "65.00", every),
         (2300, 15, "2026-01-05", "60.00", every), (2400, 15, "2026-01-06", "50.00", every))
    w.remit([refused(200 + k, dos=day, **TWO) for k, day in enumerate(("20240506", "20250602", "20250714", "20260602"))], "20260629", *ANTHEM)
    run_in_november(w)
    (row,) = got(w.store.conn, "imap_cells", "plan_id = ? AND clinician = 'physician'", plan(w, PPO)["plan_id"])
    assert (row["price_from"], row["price_cents"]) == ("differ", None)
    assert {r["bill"][-3:]: (r["worth_cents"], r["worth_from"]) for r in lines(w, one(w))["rows"]} == {
        "200": (6800, "plan"), "201": (7200, "plan"), "202": (6500, "plan"), "203": (None, None)}


def test_a_change_on_small_plans_put_together_is_nobodys(w):
    """MAPLE and ELM have ten people each, so they are one row of the map: $100.00 for a biopsy in spring and $90.00 since August, and nobody can
    say which plan changed what. A biopsy refused there has no price."""
    staff(w)
    biopsy = {"code": "11102", "charge": "300.00"}
    came(w, (2000, 30, "2026-01-05", "100.00", biopsy | {"cls": "OAK PPO", "every": 9}),
         *((2100 + k, 1, f"2026-{month:02d}-{1 + k % 12:02d}", allowed, biopsy | {"cls": ("MAPLE PPO", "ELM PPO")[k % 2], "pat": 900 + k % 20})
           for k, (month, allowed) in enumerate([(3, "100.00")] * 12 + [(8, "90.00")] * 12)))
    w.remit([refused(200 + k, dos=day, cls="MAPLE PPO", pat=900, **biopsy, **TWO) for k, day in enumerate(("20260302", "20260907"))], "20260930", *ANTHEM)
    run_in_november(w)
    (s,) = signs(w)
    (row,) = got(w.store.conn, "imap_plans", "plan_id = ?", s["plan_id"])
    assert row["patients"] == 20 and "MAPLE" not in s["plan"] and (s["lines"], s["worth_lines"], s["unpaid_cents"]) == (2, 0, 60000)


def _by_chance(w: World, seed: int) -> None:
    """Two years of four plans' payments for three codes, by a price list each or by a price of their own, which may move in summer; some at another
    amount, some to a nurse practitioner; and of two plans with eight people each, which the map puts together."""
    draw, at = random.Random(seed), 2000
    staff(w)
    by_month: dict[tuple, list[str]] = defaultdict(list)
    codes_ = (("99213", "160.00", 7200), ("11102", "250.00", 9000), ("17110", "300.00", 11000))
    path = lambda usual: [(f"{y}{m}", usual + draw.choice((-900, -400, 500, 800))) if draw.random() < .6 else (f"{y}{m}", None)       # noqa: E731
                          for y, m in ((2025, "0101"), (2025, "0707"), (2026, "0101"), (2026, "0601"))]
    lists = {(payer, code): path(usual) for payer in (ANTHEM, UNITED) for code, _charge, usual in codes_}
    for payer, cls in ((ANTHEM, None), (ANTHEM, "OAK PPO"), (ANTHEM, "MAPLE PPO"), (UNITED, None), (ANTHEM, "ELM PPO"), (ANTHEM, "FIR PPO")):
        for code, charge, usual in codes_:
            steps = lists[payer, code] if draw.random() < .7 else path(usual)
            for year in (2025, 2026):
                for _n in range(draw.choice((0, 2, 4, 9, 16, 26, 40))):
                    day = f"{year}{draw.randint(1, 10):02d}{draw.randint(1, 28):02d}"
                    cents = next((c for start, c in reversed(steps) if c and start <= day), usual)
                    nurse = draw.random() < .15
                    cents = round(cents * .85) if nurse else cents + 1100 if draw.random() < .04 else cents
                    pat = {"ELM PPO": 100, "FIR PPO": 200}[cls] + draw.randint(0, 7) if cls in ("ELM PPO", "FIR PPO") else None
                    by_month[day[:6], payer].append(visit(at, code, charge, f"{cents / 100:.2f}", dos=day, cls=cls, pat=pat, **(NURSE if nurse else {})))
                    at += 1
    for (month, payer), claims in sorted(by_month.items()):
        w.remit(claims, month + "28", *payer)


@pytest.mark.parametrize("practice", [*(lambda w, seed=seed: _by_chance(w, seed) for seed in range(5)), *(lambda w, n=n: _taken_along(w, n) for n in (20, 9)),
                                      _on_their_own], ids=[*(f"by_chance_{seed}" for seed in range(5)), "a_list_that_moved", "and_few_since", "on_their_own"])
def test_a_year_is_read_as_the_map_reads_it(w, practice):
    """The map keeps the price of two years of a row. The signs read any other year themselves, by the same steps: read so, the years the map keeps
    come to what it says of them, to the last field."""
    practice(w)
    close(w)
    b = im._Build(w.run(today="2026-11-12"))
    b.run()
    s, rows = sg._Signs(b), {row.plan_id: row for row in b.rows}
    kept = {at: price for at, price in s.prices.items() if at[3] != "center"}
    s.prices.clear()
    assert {at: s._in_year(rows[at[0]], *at[1:]) for at in kept} == kept
    assert len(kept) > 10 and {"plan", "few", "none"} <= {p.source for p in kept.values()} and any(p.moves for p in kept.values())


def test_the_few_payments_of_a_plan_say_its_price_as_on_its_own_page(w):
    """ELDER pays $58.00 for a visit, twelve times, where its price list pays $72.00: that is its price. And a plan whose page still shows last year's
    price, for want of 20 payments this year, has this year's for a visit of this year where five or more of them agree."""
    staff(w)
    came(w, (2000, 30, "2025-07-07", "72.00", {"every": 5}), (2100, 24, "2026-01-05", "72.00"), (2200, 12, "2026-01-06", "58.00", {"cls": "ELDER PPO"}))
    came(w, (2300, 30, "2025-07-07", "90.00", {"every": 5}), (2400, 6, "2026-01-05", "84.00"), payer=UNITED)
    w.remit([refused(200, dos="20260602", cls="ELDER PPO", **TWO)], "20260629", *ANTHEM)
    w.remit([refused(201, dos="20260602", **TWO), refused(202, dos="20251006", **TWO)], "20260629", *UNITED)
    run_in_november(w)
    worth = lambda name: {r["bill"][-3:]: (r["worth_cents"], r["worth_from"]) for r in lines(w, one(w, name))["rows"]}         # noqa: E731
    assert worth("Anthem commercial PPO (ELDER PPO)") == {"200": (5800, "plan")}
    assert worth("UnitedHealth commercial PPO") == {"201": (8400, "plan"), "202": (9000, "plan")}


def test_in_january_last_years_own_price_shows_that_a_visit_was_paid_in_full(w):
    """Nothing is paid in January but deductibles, so the new year has no price yet. A visit allowed at just what the plan itself paid all last year
    is one paid in full, unless the plan's few payments of this year say another price. What was refused has no worth until the year has a price of
    its own; and what only the price list paid last year is held to nothing this year."""
    staff(w)
    came(w, (2000, 30, "2025-07-07", "72.00", {"every": 5}), (2100, 3, "2025-07-08", "72.00", {"cls": "OAK PPO"}),
         (2110, 12, "2025-07-08", "90.00", {"cls": "OAK PPO", "code": "11102", "charge": "150.00"}))
    for at, cls in ((0, None), (50, "OAK PPO")):
        w.remit([refused(200 + at + k, dos="20260105", cls=cls, **TWO) for k in range(3)], "20260120", *ANTHEM)
        w.remit([on_patient(210 + at + k, dos="20260112", cls=cls, **TWO) for k in range(3)], "20260126", *ANTHEM)
    run(w)
    of = {s["plan"]: (s["sign_state"], s["since_n"], s["worth_lines"]) for s in signs(w)}
    assert of == {PPO: ("settled", 3, 0), "Anthem commercial PPO (OAK PPO)": ("now", 0, 0)}
    w.remit(many(2200, 2, CODE, CHARGE, "65.00", dos="20260113"), "20260130", *ANTHEM)
    run(w)
    assert (one(w)["sign_state"], one(w)["since_n"]) == ("now", 0)
    w.remit(many(2210, 2, *FULL, dos="20260113"), "20260130", *ANTHEM)
    run(w)
    assert (one(w)["sign_state"], one(w)["since_n"]) == ("settled", 3), "half of them or more at last year's price"


def test_last_years_price_says_nothing_once_this_years_moved_or_agrees_on_none(w):
    """OAK was paid the list's $72.00 all last year and three times this spring. The list moved in July, with too few payments since to say to what: a
    deductible visit of August at $72.00 may be one at the old price or not, and shows nothing; one of March was allowed the price of its day.
    United's payments of this year say $50.00 as often as $72.00, last year's price: that is no price, so its visits show nothing either."""
    staff(w)
    oak, every = {"cls": "OAK PPO"}, {"every": 5}
    came(w, (2000, 30, "2025-07-07", "72.00", every), (2100, 24, "2026-01-05", "72.00", every), (2200, 9, "2026-07-06", "65.00", every),
         (2300, 24, "2025-07-07", "72.00", every | oak), (2400, 3, "2026-01-06", "72.00", every | oak),
         (2450, 12, "2026-01-06", "90.00", oak | {"code": "11102", "charge": "250.00"}))
    came(w, (2500, 24, "2025-07-07", "72.00", every), (2600, 12, "2026-01-07", "72.00", every), (2700, 12, "2026-01-08", "50.00", every), payer=UNITED)
    of = {"Anthem commercial PPO (OAK PPO)": (200, ANTHEM, oak), "UnitedHealth commercial PPO": (210, UNITED, {})}
    for at, payer, cls in of.values():
        w.remit([refused(at + k, dos="20260301", **cls, **TWO) for k in range(3)], "20260331", *payer)
        w.remit([on_patient(at + 3, dos="20260803", **cls, **TWO)], "20260831", *payer)
    run_in_november(w)
    since = lambda: [(one(w, name)["sign_state"], one(w, name)["since_n"]) for name in of]          # noqa: E731
    assert since() == [("untold", 0), ("untold", 0)]
    for at, payer, cls in of.values():
        w.remit([on_patient(at + 4, dos="20260309", **cls, **TWO)], "20260831", *payer)
    run_in_november(w)
    assert since() == [("settled", 1), ("untold", 0)]


def test_a_nurse_practitioners_visit_at_the_physicians_price_is_paid_in_full(w):
    """The plan pays them 85 percent of it, and some visits at the physicians' price: both show that it has them, and $50.00 does not."""
    office(w)
    w.remit(many(300, 25, CODE, CHARGE, "61.20", dos="20260110", **NURSE), "20260201", *ANTHEM)
    w.remit([refused(200, **NURSE)], LATE, *ANTHEM)
    w.remit([on_patient(210 + k, allowed, dos="20260310", **NURSE) for k, allowed in enumerate(("50.00", "61.20", "72.00"))], PAID, *ANTHEM)
    run(w)
    assert (one(w, who=NP)["sign_state"], one(w, who=NP)["since_n"], one(w, who=NP)["worth_cents"]) == ("settled", 2, 6120)


# ================================================================================================================ the patients' share
def shared(i: int, share: str, *, dos: str = "20260310", **kw) -> str:
    """A visit allowed at $100.00 with this much of it the patient's coinsurance."""
    pays = f"{100 - float(share):.2f}"
    part = f"CAS*PR*2*{share}~" if float(share) else ""
    return claim(i, sv(CODE, CHARGE, pays, "100.00", "1", f"CAS*CO*45*60.00~{part}", dos), CHARGE, pays, dos=dos, **kw)


def shares(w: World, *visits: tuple[int, int, str, dict]) -> None:
    """(first claim, how many, the patient's part, whose) of Anthem's visits."""
    staff(w)
    w.remit([shared(at + k, part, **who) for at, n, part, who in visits for k in range(n)], PAID, *ANTHEM)
    run(w)


def test_patients_who_pay_much_more_with_one_clinician_only(w):
    shares(w, (100, 12, "20.00", ONE), (200, 5, "40.00", TWO), (210, 5, "39.00", TWO))
    s = one(w, kind="share")
    assert (s["sign_state"], s["lines"], s["charge_cents"], s["says"], s["items"], s["unpaid"]) == ("now", 5, 80000, [], None, 0)
    assert s["share"] == {"services": 10, "others": 12, "others_high": 0, "allowed_cents": 50000, "patient_cents": 20000}
    assert s["ask"] == [sg.ASK["share"].format(who="this clinician")] and len(signs(w)) == 1
    assert [(r["allowed_cents"], r["patient_cents"], r["said"]) for r in lines(w, s)["rows"]] == [(10000, 4000, "")] * 5


def test_a_visit_with_two_services_counts_as_two(w):
    """Three visits of DOC2 with two services each, and patients pay half: six services, and the page and Ask say services, not visits. It said that patients
    paid half on 6 of 6 visits, and, of the visits since a refusal, twice as many as there were."""
    staff(w)

    def two(i: int, part: str, dos: str, **who) -> str:
        cas = f"CAS*CO*45*60.00~CAS*PR*2*{part}~"
        paid = 100 - float(part)
        return claim(i, "".join(sv(code, CHARGE, f"{paid:.2f}", "100.00", "1", cas, dos) for code in (CODE, "17110")), f"{2 * float(CHARGE):.2f}", f"{2 * paid:.2f}", dos=dos, **who)
    w.remit([two(100 + k, "20.00", "20260310", **ONE) for k in range(8)] + [two(200 + k, "50.00", "20260310", **TWO) for k in range(3)], PAID, *ANTHEM)
    w.remit([refused(300, **TWO)], "20260310", *ANTHEM)
    run(w)
    s = one(w, kind="share")
    assert (s["lines"], s["share"]["services"], s["share"]["others"]) == (6, 6, 16)
    assert one(w, kind="refused")["since_n"] == 6


@pytest.mark.parametrize("why, visits", [
    ("four services are too few", [(100, 12, "20.00", ONE), (200, 4, "50.00", TWO)]),
    ("under half of the clinician's visits", [(100, 12, "20.00", ONE), (200, 5, "50.00", TWO), (210, 6, "20.00", TWO)]),
    ("under 40 percent", [(100, 12, "20.00", ONE), (200, 9, "39.99", TWO)])])
def test_a_share_that_is_no_sign(w, why, visits):
    shares(w, *visits)
    assert signs(w) == [] and left(w) == {}, why


def test_a_plan_whose_patients_all_pay_half_says_nothing(w):
    """The plan's own benefit. A quarter of the other clinicians' visits is enough to say so."""
    shares(w, (100, 9, "20.00", ONE), (120, 3, "50.00", ONE), (200, 6, "50.00", TWO))
    assert signs(w) == [] and left(w) == {"benefit": (6, 96000)}


def test_five_visits_of_the_others_are_enough_to_compare(w):
    shares(w, (100, 5, "20.00", ONE), (200, 6, "50.00", TWO))
    assert one(w, kind="share")["share"]["others"] == 5


def test_a_share_with_no_other_clinician_to_compare(w):
    shares(w, (100, 4, "20.00", ONE), (200, 8, "50.00", TWO))
    assert signs(w) == [] and left(w) == {"alone": (8, 128000)}


def test_one_patients_benefit_is_not_the_clinicians(w):
    """Seven visits of two patients: their own plans ask it of them."""
    staff(w)
    w.remit([shared(100 + k, "20.00", **ONE) for k in range(12)] + [shared(200 + k, "50.00", pat=200 + k % 2, **TWO) for k in range(7)], PAID, *ANTHEM)
    run(w)
    assert signs(w) == []


def test_a_deductible_a_drug_or_a_second_insurer_says_nothing_of_the_share(w):
    """Visits all on the deductible, drugs a plan pays half of, and what a second insurer left: none is held to the share."""
    staff(w)
    drug = lambda i: shared(i, "50.00", **TWO).replace(f"HC:{CODE}", "HC:J3301")         # noqa: E731
    w.remit([shared(100 + k, "20.00", **ONE) for k in range(12)] + [drug(200 + k) for k in range(6)]
            + [shared(210 + k, "50.00", status="2", **TWO) for k in range(6)], PAID, *ANTHEM)
    run(w)
    assert signs(w) == []
    w.remit([shared(300 + k, "50.00", **TWO) for k in range(5)] + [on_patient(320 + k, "100.00", **TWO) for k in range(9)], PAID, *ANTHEM)
    run(w)
    assert one(w, kind="share")["share"]["services"] == 5, "a visit all on the deductible is not in the count"


def test_visits_the_share_is_not_read_on(w):
    """Eight visits at half, of each kind that says nothing: older than the year's months, the surgery center's own, what another insurer
    left, payments taken back, a plan too small to name, visits that name nobody, and a part the remittance does not put on the patient
    (those count as visits the patient paid little of)."""
    def eight(at: int, was: str = "", now: str = "", **kw) -> list[str]:
        texts = [shared(at + k, "50.00", **(TWO | kw)) for k in range(8)]
        assert all(was in text for text in texts)
        return [text.replace(was, now) if was else text for text in texts]

    office(w)
    w.remit([shared(100 + k, "20.00", **ONE) for k in range(12)], PAID, *ANTHEM)
    w.remit(eight(200, dos="20240601"), "20240610", *ANTHEM)
    w.remit([text.replace(f"CLP*{pcn(210 + k)}", f"CLP*FAB01ABCD{chr(65 + k)}C01") for k, text in enumerate(eight(210))], PAID, *ANTHEM)
    w.remit(eight(220, "CAS*PR*2*50.00", "CAS*OA*2*50.00"), PAID, *ANTHEM)
    w.remit(eight(230, "CAS*CO*45*60.00", "CAS*OA*23*60.00"), PAID, *ANTHEM)
    w.remit(eight(240), "20260320", *ANTHEM)
    w.remit([claim(240 + k, sv(CODE, f"-{CHARGE}", "-50.00", None, "1", "CAS*CO*45*-60.00~CAS*PR*2*-50.00~", "20260310"), f"-{CHARGE}", "-50.00", dos="20260310",
                   status="22", **TWO) for k in range(8)], PAID, *ANTHEM)
    w.remit([shared(250 + k, "20.00", **ONE) for k in range(5)] + eight(260)[:5], PAID, "HUMANA", "HUMAN")
    w.remit(eight(270, f"NM1*82*{DR2}****XX*{DOC2}~"), PAID, *ANTHEM)
    run(w)
    assert signs(w) == [] and left(w) == {}
    w.remit(eight(280), PAID, *ANTHEM)
    run(w)
    assert (one(w, kind="share")["lines"], one(w, kind="share")["share"]["services"]) == (8, 16)


def test_visits_that_name_nobody_are_no_other_clinicians(w):
    staff(w)
    w.remit([shared(100 + k, "20.00", **ONE).replace(f"NM1*82*{ONE['prov']}****XX*{DOC}~", "") for k in range(12)]
            + [shared(200 + k, "50.00", **TWO) for k in range(8)], PAID, *ANTHEM)
    run(w)
    assert signs(w) == [] and left(w) == {"alone": (8, 128000)}


def test_a_share_of_long_ago_with_nothing_since_is_untold(w):
    staff(w)
    w.remit([shared(200 + k, "50.00", dos="20250601", **TWO) for k in range(8)], LONG_AGO, *ANTHEM)
    w.remit([shared(100 + k, "20.00", **ONE) for k in range(12)], PAID, *ANTHEM)
    run(w)
    assert (one(w, kind="share")["sign_state"], one(w, kind="share")["last_month"]) == ("untold", "2025-06")


def test_a_share_that_stopped_looks_settled(w):
    staff(w)
    high = [shared(200 + k, "50.00", dos=("20260225", "20260301")[k % 2], **TWO) for k in range(8)]
    w.remit([shared(100 + k, "20.00", **ONE) for k in range(12)] + high + [shared(220 + k, "20.00", dos="20260302", **TWO) for k in range(4)], PAID, *ANTHEM)
    run(w)
    assert (one(w, kind="share")["sign_state"], one(w, kind="share")["since_n"]) == ("now", 4)
    w.remit([shared(230, "20.00", dos="20260302", **TWO)], PAID, *ANTHEM)
    run(w)
    assert (one(w, kind="share")["sign_state"], one(w, kind="share")["since_n"]) == ("settled", 5)


# ============================================================================================================== the plan's own rule
RULES = ("256", ""), ("170", ""), ("172", ""), ("8", ""), ("96", "N95")          # about the contract, or the type of clinician it pays for a service
RECORDS = (("B7", ""), ("185", ""), ("208", ""), ("147", ""), ("242", ""), ("16", "N570"), ("185", "N767"), ("16", "N198"), ("16", "N290"), ("16", "N289"),
           ("16", "N291"), ("16", "N521"), ("96", "N288"))


def each(at: int, *whose: dict, reason: str = "256", remark: str = "", n: int = 3, **kw) -> list[str]:
    """11200 refused n times for each of these clinicians, from claim `at` on, at a charge of $60.00."""
    return [refused(at + 10 * k + j, reason, remark, **{"code": "11200", "charge": "60.00"} | kw | who) for k, who in enumerate(whose) for j in range(n)]


@pytest.mark.parametrize("reason, remark", RULES)
def test_a_service_the_plan_pays_to_nobody_here_is_its_own_rule(w, reason, remark):
    """Refused three times for each of two physicians and a nurse practitioner, whose other visits are paid in full: one question about the
    plan's contract, and nobody wrong on its list."""
    office(w)
    w.remit([*many(300, 5, *FULL, **TWO), *many(310, 5, *FULL, **NURSE)], PAID, *ANTHEM)
    w.remit(each(200, ONE, TWO, NURSE, reason=reason, remark=remark), LATE, *ANTHEM)
    run(w)
    assert signs(w) == [] and left(w) == {"rule": (9, 9 * 6000)}
    (row,) = answer(w)["left"]
    assert row["words"].startswith("The plan pays this service to nobody here") and got(w.store.conn, "imap_sign_lines") == []


@pytest.mark.parametrize("reason, remark", RECORDS)
def test_a_clinicians_own_record_is_a_sign_for_however_many_it_is(w, reason, remark):
    """A plan can have every clinician of a practice wrong on its list: those are the ones to call about."""
    office(w)
    w.remit(each(200, ONE, TWO, NURSE, reason=reason, remark=remark), LATE, *ANTHEM)
    run(w)
    assert {(s["who"], s["lines"]) for s in signs(w)} == {(DOC, 3), (DOC2, 3), (NP, 3)} and left(w) == {}


def test_every_reason_is_a_rule_of_the_plan_or_about_the_clinicians_record():
    of = {remark or reason for reason, remark in RULES}, {remark or reason for reason, remark in RECORDS}
    assert sg.RULE == of[0] and set(sg.SAYS) == of[0] | of[1]


SKIN = ("11200", "60.00", "20.00")
unnamed = lambda *claims: [c.replace(f"NM1*82*1*DOCTOR*ONE****XX*{DOC}~", "") for c in claims]             # noqa: E731


@pytest.mark.parametrize("claims, want", [
    (lambda: each(200, TWO), {(DOC2, 3)}),
    (lambda: each(200, TWO) + unnamed(*each(210, ONE)), {(DOC2, 3), ("unattributed", 3)}),
    (lambda: each(200, TWO) + each(210, NURSE, code="11201"), {(DOC2, 3), (NP, 3)}),
    (lambda: each(200, TWO) + each(210, NURSE, reason="B7"), {(DOC2, 3), (NP, 3)}),
    (lambda: each(200, TWO, NURSE) + many(300, 1, *SKIN, **TWO), {(DOC2, 3), (NP, 3)}),
    (lambda: each(200, TWO, NURSE) + many(300, 1, *SKIN, **ONE), {(DOC2, 3), (NP, 3)}),
    (lambda: each(200, TWO, NURSE) + unnamed(*many(300, 1, *SKIN)), {(DOC2, 3), (NP, 3)}),
    (lambda: each(200, TWO, NURSE) + [on_patient(300, "20.00", **ONE).replace(f"HC:{CODE}", "HC:11200")], {(DOC2, 3), (NP, 3)}),
    (lambda: each(200, TWO, NURSE) + many(200, 1, *SKIN, dos="20260301", **TWO), {(DOC2, 3), (NP, 3)}),
    (lambda: [whole(200 + 10 * k + j, "256", **who) for k, who in enumerate((TWO, NURSE)) for j in range(3)], {(DOC2, 3), (NP, 3)}),
    (lambda: each(200, TWO, NURSE, reason="B7", remark="N95"), {(DOC2, 3), (NP, 3)}),
    (lambda: each(200, TWO, NURSE, reason="170", remark="N95~LQ*HE*N288"), {(DOC2, 3), (NP, 3)}),
    (lambda: each(200, TWO, NURSE, reason="170", remark="N95~LQ*HE*N255"), {(DOC2, 3), (NP, 3)}),
    (lambda: each(200, TWO) + each(210, NURSE, reason="B7", remark="N95"), {(DOC2, 3), (NP, 3)}),
], ids=["one_clinician", "another_nobody_names", "another_code", "another_reason", "one_of_them_was_paid", "a_third_one_was_paid", "somebody_was_paid",
        "allowed_and_left_to_the_patient", "one_was_paid_later", "claims_that_name_no_service", "a_reason_about_their_record_beside_it",
        "a_remark_about_their_record_beside_it", "a_word_about_the_practice_beside_it", "for_one_of_the_two_about_the_record_too"])
def test_what_is_not_the_plans_rule_for_everybody_stays_a_sign(w, claims, want):
    office(w)
    w.remit(claims(), LATE, *ANTHEM)
    run(w)
    assert {(s["who"], s["lines"]) for s in signs(w)} == want and left(w) == {}


def test_a_service_the_plan_ever_paid_is_no_rule_of_its_own(w):
    """It paid DOC for one a year ago, and refuses it to two others now: something changed since, and that is worth a call."""
    office(w)
    w.remit(many(300, 1, *SKIN, dos="20250601", **ONE), LONG_AGO, *ANTHEM)
    w.remit(each(200, TWO, NURSE), LATE, *ANTHEM)
    run(w)
    assert {(s["who"], s["lines"]) for s in signs(w)} == {(DOC2, 3), (NP, 3)} and left(w) == {}


def test_a_plan_that_never_paid_the_practice_anything_has_no_rule_of_its_own(w):
    """It refuses every visit of three clinicians for their type: it can have the whole practice wrong, which is worth one call. A payment to the
    surgery center says nothing of them."""
    office(w)
    w.remit(each(200, ONE, TWO, NURSE, n=5), LATE, *UNITED)
    w.remit([visit(230, *FULL, **ONE).replace(f"CLP*{pcn(230)}", "CLP*FAB01ABCDEC01")], LATE, *UNITED)
    run(w)
    assert {(s["plan"], s["who"], s["lines"]) for s in signs(w)} == {("UnitedHealth commercial PPO", who, 5) for who in (DOC, DOC2, NP)} and left(w) == {}
    w.remit([visit(240, *FULL, **ONE)], LATE, *UNITED)
    run(w)
    assert signs(w) == [] and left(w) == {"rule": (15, 15 * 6000)}, "one visit paid: the service is what it does not pay"


def test_each_plan_has_rules_of_its_own(w):
    """Refused by one plan for one clinician and by another for the next, and paid by a third: nothing one plan says is another's rule."""
    office(w)
    w.remit(many(400, 12, *FULL), PAID, *UNITED)
    w.remit(each(200, TWO), LATE, *ANTHEM)
    w.remit(each(210, NURSE), LATE, *UNITED)
    run(w)
    assert {(s["plan"], s["who"], s["lines"]) for s in signs(w)} == {(PPO, DOC2, 3), ("UnitedHealth commercial PPO", NP, 3)} and left(w) == {}
    w.remit(each(220, ONE) + each(230, ONE, code="11201"), LATE, *UNITED)
    w.remit(many(300, 1, *SKIN, **ONE), LATE, *ANTHEM)
    run(w)
    assert {(s["plan"], s["who"], s["lines"]) for s in signs(w)} == {(PPO, DOC2, 3), ("UnitedHealth commercial PPO", DOC, 3)} and left(w) == {"rule": (6, 36000)}


def test_what_else_the_plan_refused_them_stays(w):
    """The plan's rule takes its services out, those that name nobody and those another insurer paid too, and nothing else: the visits of
    DOC2 it refused as well are a sign as before, and so is the same service refused to DOC because of the clinician's own record. A payment
    the plan took back, and one to the surgery center, are none to a clinician here."""
    office(w)
    w.remit([refused(300 + k, **TWO) for k in range(2)] + each(200, TWO, NURSE) + unnamed(*each(220, ONE, n=2)) + each(250, ONE, reason="B7", n=1), LATE, *ANTHEM)
    w.remit(many(200, 1, *SKIN, dos="20260301", **TWO), "20260420", *UNITED)
    w.remit([visit(230, *SKIN, **ONE), visit(240, *SKIN, **ONE).replace(f"CLP*{pcn(240)}", "CLP*FAB01ABCDEC01")], LATE, *ANTHEM)
    w.remit([reversal(230, *SKIN, **ONE)], "20260420", *ANTHEM)
    run(w)
    assert [(s["who"], s["lines"], s["elsewhere"], s["unpaid_cents"], [(x["code"], x["lines"]) for x in s["says"]], [c["code"] for c in s["codes"]])
            for s in signs(w)] == [(DOC2, 2, 0, 32000, [("B7", 2)], [CODE]), (DOC, 1, 0, 6000, [("B7", 1)], ["11200"])]
    assert left(w) == {"rule": (8, 8 * 6000)}


def test_a_small_plans_rule_is_counted_with_the_small_ones(w):
    office(w)
    w.remit(each(200, TWO, NURSE), LATE, "HUMANA", "HUMAN")
    run(w)
    assert signs(w) == [] and left(w) == {"small": (6, 36000)}


# ================================================================================================ what the worklist has, and the lines
def test_what_the_worklist_already_has_of_them(w):
    """Each item once, by its state now, a person's newer word included; a refusal that no item names is said."""
    office(w)
    w.remit([refused(200 + k, **TWO) for k in range(4)] + [whole(210, **TWO)], LATE, *ANTHEM)
    run(w)
    conn = w.store.conn
    ids = {r["patient_control_number"][5:9]: r["finding_id"] for r in got(conn, "findings") if r["patient_control_number"] in {pcn(i) for i in (200, 201, 202, 203, 210)}}
    assert len(ids) == 5 and one(w)["items"] == {"open_n": 5, "open_cents": 4 * 7200, "waiting_n": 0, "closed_n": 0, "unlisted_n": 0}
    later = "2099-01-01T00:00:00+00:00"
    conn.execute("UPDATE findings SET status = 'appealed', status_changed_at = ? WHERE finding_id = ?", (later, ids["0200"]))
    conn.execute("UPDATE findings SET work_state = 'done' WHERE finding_id = ?", (ids["0201"],))
    conn.execute("UPDATE findings SET stale = 1 WHERE finding_id = ?", (ids["0202"],))
    s = one(w)
    assert s["items"] == {"open_n": 2, "open_cents": 7200, "waiting_n": 1, "closed_n": 1, "unlisted_n": 1}
    rows = {r["bill"][-3:]: (r["finding_id"], r["item_state"]) for r in lines(w, s)["rows"]}
    assert rows == {"200": (ids["0200"], "waiting"), "201": (ids["0201"], "done"), "202": (None, None), "203": (ids["0203"], "work_now"),
                    "210": (ids["0210"], "work_now")}


def test_the_items_of_a_whole_claim_one_put_off_and_one_beside_a_closed_one(w):
    """An item that names the claim and no line is the service's too; one put off is to work again on its day; of two, the open one is shown;
    and a refusal paid later that no item names is no gap."""
    office(w)
    w.remit([refused(200 + k, **TWO) for k in range(5)], LATE, *ANTHEM)
    w.remit([visit(204, *FULL, dos="20260301", npi=DOC)], "20260410", *ANTHEM)
    run(w)
    conn, later = w.store.conn, "2099-01-01T00:00:00+00:00"
    items = {r["patient_control_number"][5:9]: r for r in got(conn, "findings") if r["patient_control_number"] in {pcn(i) for i in range(200, 205)}}
    conn.execute("DELETE FROM findings WHERE finding_id = ?", (items["0204"]["finding_id"],))
    conn.execute("UPDATE findings SET line_key = NULL WHERE finding_id = ?", (items["0200"]["finding_id"],))
    for i, day in (("0201", "2020-01-01"), ("0202", "2099-01-01")):
        conn.execute("UPDATE findings SET status = 'resolved', status_changed_at = ? WHERE finding_id = ?", (later, items[i]["finding_id"]))
        conn.execute("INSERT INTO item_reports (report_id, finding_id, reported_at, reason, state, follow_up_on) VALUES (?, ?, ?, 'paid', 'waiting', ?)",
                     (f"r{i}", items[i]["finding_id"], later, day))
    beside = items["0203"] | {"finding_id": "f" * 24, "work_state": "done", "shortfall_cents": 9900}
    conn.execute(f"INSERT INTO findings ({', '.join(beside)}) VALUES ({', '.join('?' * len(beside))})", tuple(beside.values()))
    s = one(w)
    assert s["items"] == {"open_n": 3, "open_cents": 3 * 7200, "waiting_n": 1, "closed_n": 1, "unlisted_n": 0}
    rows = {r["bill"][-3:]: (r["finding_id"], r["item_state"]) for r in lines(w, s)["rows"]}
    assert rows == {"200": (items["0200"]["finding_id"], "work_now"), "201": (items["0201"]["finding_id"], "work_now"),
                    "202": (items["0202"]["finding_id"], "waiting"), "203": (items["0203"]["finding_id"], "work_now"), "204": (None, None)}


def test_an_item_on_an_older_refusal_is_found(w):
    """The service was refused twice, and the item a person works names the first refusal."""
    office(w)
    w.remit([refused(200, **TWO)], "20260310", *ANTHEM)
    w.remit([refused(200, **TWO)], LATE, *ANTHEM)
    run(w)
    conn = w.store.conn
    (item,) = got(conn, "findings", "patient_control_number = ?", pcn(200))
    (older,) = got(conn, "lines", "patient_control_number = ? AND line_key <> ?", pcn(200), item["line_key"])
    conn.execute("UPDATE findings SET line_key = ?, claim_key = ? WHERE finding_id = ?", (older["line_key"], older["claim_key"], item["finding_id"]))
    s = one(w)
    assert (s["lines"], s["items"]["open_n"], s["items"]["unlisted_n"]) == (1, 1, 0)
    assert [(r["payment_date"], r["finding_id"]) for r in lines(w, s)["rows"]] == [("2026-04-02", item["finding_id"])]


def test_it_makes_no_item_and_changes_none(w):
    office(w)
    w.remit([refused(200 + k, **TWO) for k in range(4)], LATE, *ANTHEM)
    close(w)
    det = w.run(today=TODAY)
    before = tables(w.store.conn, mine=False)
    build(det)
    s = one(w)
    lines(w, s)
    assert tables(w.store.conn, mine=False) == before


def test_the_lines_a_page_at_a_time_and_those_the_archive_took(w, monkeypatch):
    office(w)
    w.remit([refused(200 + k, dos=f"202603{k + 1:02d}", **TWO) for k in range(7)], LATE, *ANTHEM)
    run(w)
    monkeypatch.setattr(im, "LINES_PAGE", 3)
    s = one(w)
    pages = [lines(w, s, n) for n in (1, 2, 3, 4)]
    assert [len(p["rows"]) for p in pages] == [3, 3, 1, 0] and {p["pages"] for p in pages} == {3}
    assert [r["service_date"] for p in pages for r in p["rows"]] == [f"2026-03-0{d}" for d in range(7, 0, -1)]
    w.store.conn.execute("DELETE FROM lines WHERE patient_control_number = ?", (pcn(203),))
    assert (lines(w, s)["archived"], sum(len(lines(w, s, n)["rows"]) for n in (1, 2))) == (1, 6) and one(w)["lines"] == 7


def test_the_part_that_fails_says_so(w, monkeypatch):
    office(w)
    w.remit([refused(200, **TWO)], LATE, *ANTHEM)
    monkeypatch.setattr(sg, "work", lambda build: 1 // 0)
    run(w)
    a = sg.signs_answer(w.store.conn)
    assert world.misfits(a, "SignsAnswer", of=sg) == [] and (a["failed"], a["signs"], a["left"]) == (True, [], [])
    assert a["message"] == sg.FAILED.format(type="ZeroDivisionError")


def test_no_table_holds_a_patient_or_a_claim(w):
    office(w)
    w.remit([refused(200 + k, group="PR", reason="242", cls="OAK PPO", **TWO) for k in range(3)] + [whole(210, **TWO)], LATE, *ANTHEM)
    run(w)
    said = json.dumps([[str(v) for v in r.values()] for t in sg.TABLES for r in got(w.store.conn, t)]).upper()
    for private in (bill(200), f"P{200:05d}", f"M{200:08d}", f"PC{200:07d}", "PATIENT", "TRACE", "OAK"):
        assert private not in said, private


# ===================================================================================================== the figures, counted a second time
def _second_count(visits: list[dict], lately: str) -> dict[tuple, tuple]:
    """{(plan, clinician): figures} by a plain reading of each visit's own answers, one visit at a time. What "another" insurer answered is no
    answer of the plan's; a refusal after it, of a plan asked second, is none either."""
    of: dict[tuple, dict] = defaultdict(lambda: {"refused": [], "paid": []})
    for v in visits:
        theirs = next((day for day, what in v["answers"] if what == "another"), None)
        said = [(day, what) for day, what in v["answers"] if what != "another" and not (theirs and what == "refused" and day >= theirs)]
        if not said:
            continue
        at, last = of[v["plan"], v["who"]], said[-1][1]
        is_paid, days = last in ("paid", "patient"), [day for day, what in said if what == "refused"]
        if is_paid:
            at["paid"].append(v["dos"])
        if days and last != "taken back":
            at["refused"].append((v["dos"], days[0], days[-1], is_paid, bool(theirs)))
    out = {}
    for key, x in of.items():
        if not x["refused"]:
            continue
        days, waits = sorted(d for d, *_ in x["refused"]), [r for r in x["refused"] if not r[3]]
        since = sum(1 for d in x["paid"] if d >= days[-1])
        new = max(r[2] for r in x["refused"])[:6] >= lately
        if len(days) < 3 and not new:
            continue
        # (one code only: it cannot be paid since and still be refused at once)
        state, elsewhere = "settled" if since or not waits else "now" if new else "untold", sum(1 for r in waits if r[4])
        out[key] = (state, len(days), len(days) - len(waits), elsewhere, 16000 * (len(waits) - elsewhere), sum(1 for d in x["paid"] if d < days[0]),
                    sum(1 for d in x["paid"] if days[0] <= d < days[-1]), since)
    return out


@pytest.mark.parametrize("seed", range(6))
def test_the_figures_against_a_second_count(w, seed):
    """An invented practice made by chance: three plans, three clinicians, visits refused, refused again, taken back, paid or left to
    the patient, by the plan or by another insurer, in any order the remittances could have. The answer is what one visit after another gives."""
    draw = random.Random(seed)
    who = {DOC: "1*DOCTOR*ONE", DOC2: DR2, NP: "1*NURSE*PRAC"}
    plans = {"Anthem commercial PPO": (ANTHEM, None), "Anthem commercial PPO (OAK PPO)": (ANTHEM, "OAK PPO"), "UnitedHealth commercial PPO": (UNITED, None)}
    office(w)
    for at, (payer, cls) in enumerate(plans.values()):
        w.remit(many(300 + 100 * at, 25, *FULL, cls=cls, dos="20250105"), "20250120", *payer)
    visits, by_day = [{"plan": name, "who": DOC, "dos": "20250105", "answers": [("20250120", "paid")]} for name in plans for _n in range(25)], defaultdict(list)
    visits += [{"plan": PPO, "who": DOC, "dos": "20260401", "answers": [("20260415", "paid")]} for _n in range(25)]
    days = [f"{y}{m:02d}{d:02d}" for y, m in ((2025, 3), (2025, 6), (2025, 9), (2026, 1), (2026, 2), (2026, 3)) for d in (3, 11, 19)]
    for i in range(1000, 1090):
        name, npi, dos = draw.choice(list(plans)), draw.choice(list(who)), draw.choice(days)
        payer, cls = plans[name]
        story = draw.choice([["refused"], ["refused"], ["refused", "refused"], ["refused", "paid"], ["refused", "taken back", "paid"], ["refused", "refused", "patient"],
                             ["refused", "taken back"], ["paid"], ["patient"], ["refused", "another"], ["refused", "refused", "another"], ["another", "refused"]])
        kw = {"npi": npi, "prov": who[npi], "cls": cls, "dos": dos}
        made = {"refused": lambda: refused(i, **kw), "taken back": lambda: taken_back(i, **kw), "paid": lambda: visit(i, *FULL, **kw),       # noqa: B023
                "patient": lambda: on_patient(i, **kw), "another": lambda: visit(i, *FULL, npi=npi, prov=who[npi], dos=dos)}          # noqa: B023
        answers = []
        for n, what in enumerate(story):
            day = f"{int(dos[:4]):04d}{int(dos[4:6]):02d}{min(20 + 3 * n, 28)}"
            by_day[day, ("HUMANA", "HUMAN") if what == "another" else payer].append(made[what]())
            answers.append((day, what))
        visits.append({"plan": name, "who": npi, "dos": dos, "answers": answers})
    by_day["20260412", ANTHEM].append(refused(1100, dos="20260327", cls="OAK PPO", **TWO))         # (one at least that still happens)
    visits.append({"plan": "Anthem commercial PPO (OAK PPO)", "who": DOC2, "dos": "20260327", "answers": [("20260412", "refused")]})
    for (day, payer), claims in sorted(by_day.items()):
        w.remit(claims, day, *payer)
    run(w)
    said = {(s["plan"], s["who"]): (s["sign_state"], s["lines"], s["answered"], s["elsewhere"], s["unpaid_cents"], s["before_n"], s["between_n"], s["since_n"])
            for s in signs(w)}
    want = _second_count(visits, "202512")
    assert said == want and len(want) >= 5 and len({state for state, *_ in want.values()}) >= 2 and any(figures[3] for figures in want.values())


# ===================================================================================================================== the page
HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(os.path.dirname(HERE), "remitwatch", "static")


def _node(*more: str) -> str:
    """What tests/signs_view_check.js says of the page's scripts."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    r = subprocess.run([node, os.path.join(HERE, "signs_view_check.js"), STATIC, *more], capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stdout[-6000:] + r.stderr[-3000:]
    return r.stdout


def test_the_page_draws_every_kind_of_sign():
    """static/insurer_signs.js: each kind and state, the services behind one, the line on a plan's page, every value escaped, and nothing
    drawn after the lock; from invented answers that have the shapes of the true ones."""
    for shape, answers in json.loads(_node("answers")).items():
        assert [m for a in answers for m in world.misfits(a, shape, of=sg)] == []
    out = json.loads(_node())
    assert out["checks"] > 40 and out["wrong"] == {}


def test_nothing_of_the_page_sticks_out_of_a_laptops_or_a_phones_screen():
    """Each view in Chromium at 1280 and at 390 pixels, in light and in dark: nothing ends outside the page or scrolls sideways, every word of
    a card can be read against what is behind it, and every button can be reached with the keyboard and shows that it was."""
    node = shutil.which("node")
    if not node or subprocess.run([node, "-e", "require('playwright')"], capture_output=True).returncode:
        pytest.skip("needs node and Playwright for node")
    assert json.loads(_node("layout")) == {"checks": 16, "wrong": {}}


def test_the_pages_words_are_the_rules_own():
    """The numbers and the states that the page's sentences name, and the script on the page after the one it adds to."""
    with open(os.path.join(STATIC, "insurer_signs.js"), encoding="utf-8") as f:
        page = f.read()
    assert (sg.AGAIN, sg.SHARE, sg.RECENT_MONTHS, im.MIN_PATIENTS) == (3, 0.4, 6, 11)
    assert "3 times or more" in page and page.count("40% or more") >= 3 and "6 months" in sg.LEFT["old"] and "11 patients" in sg.LEFT["small"]
    means = re.search(r"const SG_MEANS = \{(.*?)\n\};", page, re.S).group(1)
    assert re.findall(r"^  (\w+):", means, re.M) == list(sg.STATES)
    assert set(re.findall(r"(\w+): '", re.search(r"const SG_ITEM = \{(.*?)\};", page).group(1))) | {"cant_check"} == set(sg.CHOICES["item_state"])
    with open(os.path.join(STATIC, "index.html"), encoding="utf-8") as f:
        index = f.read()
    assert index.index("/static/insurers.js") < index.index("/static/insurer_signs.js")


# ==================================================================================================================== the route
KEY = "a-second-long-password-9"
HEAD = {"X-Owner-Password": KEY}


@pytest.fixture
def site(tmp_path, monkeypatch):
    """The app over a server's store with one sign, with an owner's password set."""
    made = World(tmp_path, "file")
    office(made)
    made.remit([refused(200 + k, **TWO) for k in range(3)], LATE, *ANTHEM)
    run(made)
    made.store.conn.commit()
    made.store.close()
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime.fromisoformat(TODAY + "T18:00:00+00:00"))
    monkeypatch.delenv("REMITWATCH_MODE", raising=False)
    for name, value in (("DB_PATH", str(tmp_path / "s.sqlite")), ("USERNAME", "oda"), ("PASSWORD", "a-long-password-for-tests"), ("OWNER_PASSWORD", KEY),
                        ("_FAILED", {}), ("_OWNER_FAILED", {})):
        monkeypatch.setattr(api, name, value)
    client = TestClient(api.app)
    client.auth = ("oda", "a-long-password-for-tests")
    return client


def test_the_routes(site):
    assert site.get("/api/insurers/signs").status_code == 403 and site.get("/api/insurers/signs/lines").status_code == 403
    said = site.get("/api/insurers/signs", headers=HEAD).json()
    assert world.misfits(said, "SignsAnswer", of=sg) == [] and [s["lines"] for s in said["signs"]] == [3]
    (sign,) = said["signs"]
    assert site.get("/api/insurers/signs", params={"plan": sign["plan_id"]}, headers=HEAD).json()["signs"] == [sign]
    behind = site.get("/api/insurers/signs/lines", params={"sign": sign["sign_id"], "page": 1}, headers=HEAD).json()
    assert world.misfits(behind, "SignLinesAnswer", of=sg) == [] and [r["bill"] for r in behind["rows"]] == [bill(200), bill(201), bill(202)]
    for address, asked, status, words in (("signs", {"plan": "f" * 12}, 404, im.UNKNOWN_PLAN), ("signs/lines", {"sign": "f" * 12}, 404, im.UNKNOWN_PLAN),
                                          ("signs/lines", {}, 400, im.NO_CHOICE), ("signs/lines", {"sign": sign["sign_id"], "page": "0"}, 400, im.NO_CHOICE)):
        refusal = site.get(f"/api/insurers/{address}", params=asked, headers=HEAD)
        assert (refusal.status_code, refusal.json()["detail"]) == (status, words)


def test_a_store_with_no_map_and_the_serverless_site_say_why(site, monkeypatch):
    assert set(sg.ANSWERS) == {"/api/insurers/signs", "/api/insurers/signs/lines"}
    monkeypatch.setenv("REMITWATCH_MODE", "serverless")
    for address in sg.ANSWERS:
        said = site.get(address, params={"sign": "0" * 12}, headers=HEAD).json()
        assert said["ready"] is False and "server" in said["message"]
