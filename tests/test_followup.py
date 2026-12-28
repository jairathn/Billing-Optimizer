"""
A visit or a procedure refused for another surgery of the patient: the surgery is looked for on every bill, answered or only
sent, and named with the modifier it asks for (the read of the list against its raw rows, 24 Dec 2026).

- Modifier 57 is right when a 90-day surgery was done that day or the next, on whichever bill: it is never called wrong then. A
  same-day minor procedure asks for 25 beside it.
- A visit in an earlier surgery's follow-up period asks for 24, one before a next-day flap for 57: both are named.
- A procedure refused with M144 or N525 is refused as part of a surgery's follow-up period where an earlier surgery is on file
  or the payer paid no procedure that day: 79 (or the 58 or 78 a paid line of the claim carries) comes first, the appeal only
  where that is refused, never "bundled into another same-day service". B15 beside such a line is the same refusal.

Every claim, member number, name, amount and date here is invented; each test runs on the server's store file and on the compact
in-memory store.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import appeals, routes, states, story  # noqa: E402
from remitwatch.detect import _fid  # noqa: E402
from tests.review3.r3helpers import NPI, clm, sv  # noqa: E402
from tests.test_837_sends import clm837, send  # noqa: E402
from tests.test_expected_amounts import KINDS, KY, World, _with_clinician, ev, usual  # noqa: E402

HUMANA = {"payer": "HUMANA", "payer_id": "61101"}
PLANS = {"medicare": (KY, "MB", ("MEDICARE KENTUCKY", "15102")), "humana": (HUMANA, "16", ("HUMANA", "61101"))}
CLAIM, OTHER = "CB0000961C017", "CB0000962C017"
MEMBER, WHO = "Z00000961", ("PATIENT961", "TEST")
BEFORE, DAY, NEXT, LATER = "20260327", "20260401", "20260402", "20260403"
TODAY = "2026-05-20"
PRICE = {"99204": 160.0, "99213": 90.0, "99212": 60.0, "17313": 700.0, "14021": 800.0, "15576": 900.0, "14040": 750.0, "17110": 110.0,
         "17000": 70.0, "12042": 300.0, "11421": 200.0, "12031": 240.0, "29580": 60.0, "15630": 420.0, "15004": 360.0, "17314": 200.0,
         "15260": 820.0, "17311": 650.0}


def line(code: str, mods: str = "", refused: str = "", remark: str = "", share: float = 1.0, dos: str = DAY) -> str:
    """One answered line charged twice its price: paid (a fifth on the patient), or refused for `refused` ('CO*97') with a remark."""
    price = PRICE[code]
    if refused:
        said = f"LQ*HE*{remark}~" if remark else ""
        return sv(code, f"{price * 2:.2f}", "0.00", 1, f"CAS*{refused}*{price * 2:.2f}~{said}", dos, mods=mods)
    got = price * share
    return sv(code, f"{price * 2:.2f}", f"{got * 0.8:.2f}", 1, f"CAS*CO*45*{price * 2 - got:.2f}~CAS*PR*2*{got * 0.2:.2f}~", dos,
              allowed=f"{got:.2f}", mods=mods)


def answer(plan: str, claim: str, *lines: str, who: tuple = WHO, member: str = MEMBER, dos: str = DAY) -> str:
    text = "".join(lines)
    charge, total = (sum(float(s.split("*")[i]) for s in text.split("~") if s.startswith("SVC*")) for i in (2, 3))
    return clm(claim, "1", f"{charge:.2f}", f"{total:.2f}", text, who=f"{who[0]}*{who[1]}****MI*{member}", payer_ctl="PC" + claim[4:9],
               dos=dos).replace("*0.00*12*", f"*0.00*{PLANS[plan][1]}*", 1)


def sent(w: World, tmp_path, plan: str, claim: str, *codes: tuple, who: tuple = WHO, member: str = MEMBER, dos: str = DAY) -> None:
    rows = [(c, f"{PRICE[c] * 2:.2f}", dos, m) for c, m in codes]
    send(w.store, tmp_path, [_with_clinician(clm837(claim, rows, payer=PLANS[plan][2], member=member, who=who), NPI)], "20260404")


def world(tmp_path, kind: str, plan: str, *codes: str) -> World:
    w = World(tmp_path, kind)
    claims = []
    for i, code in enumerate(codes):
        claims += usual(code, f"{PRICE[code] * 2:.2f}", f"{PRICE[code]:.2f}", 100 + 30 * i, payer_cfi=PLANS[plan][1])
    w.remit(claims, "20260320", **PLANS[plan][0])
    return w


def run(w: World, today: str = TODAY) -> None:
    w.run(today=today)


def item(w: World, code: str, claim: str = CLAIM) -> dict:
    got = w.rows("patient_control_number=? AND procedure_code=? AND status='open' AND category IN ('denial','bundling')", claim, code)
    assert len(got) == 1, [(r["signal"], r["procedure_code"], r["title"]) for r in w.rows("patient_control_number=?", claim)]
    return got[0]


def step(w: World, r: dict, today: str = TODAY) -> tuple[str, dict]:
    nxt = story.explain(w.store.conn, r["finding_id"], today=today)["next_step"]
    return " ".join([nxt["action"]] + list(nxt["steps"]) + list(nxt.get("needs") or [])), nxt


def request(w: World, r: dict, nxt: dict) -> str | None:
    f = dict(r, evidence=ev(r))
    st = {"work_state": r["work_state"], "rule": r["state_rule"], "deadline": r["appeal_deadline"], "deadline_basis": r["deadline_basis"]}
    return routes.request_for(w.store.conn, f, st, dict(nxt, route=states.route_of({"item": f, "outcome": {}}, st)), TODAY)[0]


def packet(r: dict) -> dict:
    return appeals.build_packet({"finding": dict(r, evidence=ev(r)), "remit": {}, "claim": {}, "lines": [], "adjustments": []})


NEVER_57 = ("modifier 57 is wrong", "57 does not apply", "57 to 25", "25 in place of 57")


# ============================================================================================ 1. a visit with modifier 57
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("flap, dos, answered", [("14021", DAY, True), ("15576", NEXT, True), ("15576", NEXT, False)],
                         ids=["that day, on another bill", "the next day", "the next day, only sent"])
def test_57_stands_beside_a_flap_on_another_bill_and_takes_25_for_the_days_minor_procedure(tmp_path, kind, flap, dos, answered):
    """The visit's own claim holds one Mohs stage (no 90-day period). The flap is on another bill of that day, or was done the next
    day: 57 is right. What the visit lacks is 25 for the Mohs stage, beside 57, on a corrected claim."""
    w = world(tmp_path, kind, "humana", "99204", "17313", flap)
    w.remit([answer("humana", CLAIM, line("99204", "57", "CO*97", "N525"), line("17313"))], "20260421", **HUMANA)
    if answered:
        w.remit([answer("humana", OTHER, line(flap, dos=dos), dos=dos)], "20260423", **HUMANA)
    else:
        sent(w, tmp_path, "humana", OTHER, (flap, ""), dos=dos)
    run(w)
    r = item(w, "99204")
    assert (r["signal"], r["actionable"]) == ("DENIED_MISSING_MODIFIER", "correct_and_resubmit"), r["title"]
    assert r["finding_id"] == _fid("EM_BUNDLED_MOD57_MINOR", r["line_key"])          # the id it had: a person's work stays with it
    assert "keep 57" in r["title"] and "add 25 for the same-day 17313" in r["title"] and flap in r["title"], r["title"]
    said, nxt = step(w, r)
    box, letter = appeals.next_step(dict(r)), packet(r)["corrected_claim_instructions"]
    # the step and the row's line name the claim's two modifiers and what each answers (surgery_days); the instructions say it whole
    for text in (said, box):
        assert "send a corrected claim with 57 and 25 on 99204" in text and "17313" in text, text
    assert f"57 was on the claim and answers {flap}. It says nothing of 17313: that is what 25 is for" in said, said
    assert "Add modifier 25 beside 57 on 99204, and keep 57" in letter and flap in letter, letter
    assert OTHER in letter and ("not on file" in letter) is not answered, letter
    for text in (said, box, letter):
        assert not any(x in text for x in NEVER_57) and "in place of 57" not in text, text
    assert request(w, r, nxt) == "corrected_claim"
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("refused, remark, was", [("CO*97", "", "EM_BUNDLED_MOD57_MINOR"), ("CO*16", "N822", "DENIED_MISSING_MODIFIER"),
                                                  ("CO*4", "", "DENIED_CODING")])
def test_57_with_no_minor_procedure_that_day_goes_as_billed(tmp_path, kind, refused, remark, was):
    """The visit alone on its claim, the flap the next day on another bill: nothing is missing, whatever words the payer refused the
    visit with. It is disputed as billed, with the note that made the decision, and 57 is never taken off."""
    w = world(tmp_path, kind, "humana", "99204", "15576")
    w.remit([answer("humana", CLAIM, line("99204", "57", refused, remark))], "20260421", **HUMANA)
    w.remit([answer("humana", OTHER, line("15576", dos=NEXT), dos=NEXT)], "20260423", **HUMANA)
    run(w)
    r = item(w, "99204")
    assert (r["signal"], r["actionable"], r["finding_id"]) == ("EM_BUNDLED_MOD57_MAJOR", "appeal", _fid(was, r["line_key"])), r["title"]
    assert "modifier 57 is right, the 90-day 15576 was done the next day" in r["title"], r["title"]
    said, _nxt = step(w, r)
    assert "modifier 57 is right on 99204-57" in said and "Do not take 57 off" in said and "15576" in said, said
    box = appeals.next_step(dict(r))
    assert "Dispute it as billed" in box and "15576" in box, box
    letter = packet(r)["letter"]
    assert "15576" in letter and "decision for" in letter, letter
    assert not any(x in " ".join([said, box, letter]) for x in NEVER_57)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_modifier_refusal_beside_a_flap_on_its_own_claim_goes_as_billed(tmp_path, kind):
    """CO-16 with N822 on a visit with 57 while the flap of the same claim was paid: 57 is right, so the claim is disputed as it
    went out; "add or correct the modifier" sent the biller to change a right one."""
    w = world(tmp_path, kind, "humana", "99213", "14021")
    w.remit([answer("humana", CLAIM, line("99213", "57", "CO*16", "N822"), line("14021"))], "20260421", **HUMANA)
    run(w)
    r = item(w, "99213")
    assert (r["signal"], r["actionable"]) == ("EM_BUNDLED_MOD57_MAJOR", "appeal"), r["title"]
    said, _nxt = step(w, r)
    assert "57 is right" in said and "Add or correct the modifier" not in said, said
    assert "denied for its modifier" in packet(r)["letter"]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_medicare_returned_unprocessed_is_sent_again_with_57_kept(tmp_path, kind):
    """MA130 leaves no appeal: whatever else the remark names is corrected on a new claim, and 57 stays on it."""
    w = world(tmp_path, kind, "medicare", "99213", "14021")
    w.remit([answer("medicare", CLAIM, line("99213", "57", "CO*16", "N822~LQ*HE*MA130"), line("14021"))], "20260421", **KY)
    run(w)
    r = item(w, "99213")
    assert (r["signal"], r["actionable"]) == ("DENIED_MISSING_MODIFIER", "correct_and_resubmit"), r["title"]
    said, nxt = step(w, r)
    assert "Keep modifier 57 on 99213" in said and "14021" in said, said
    assert "Add or correct the modifier" not in said and not any(x in said for x in NEVER_57), said
    box = appeals.next_step(dict(r))
    # (its box says the same change as its step since 25 Dec 2026, where it said "fix what the remark codes name")
    assert "Keep modifier 57 on 99213" in box and "send Medicare a new claim" in box and "new claim" in said and "reopening" not in box, box
    assert request(w, r, nxt) == "corrected_claim", said           # (the card's name for a claim sent again: here a new one)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("flap, asks", [("20260303", "appeal"), ("20260304", "correct_and_resubmit")], ids=["the next day", "two days later"])
def test_the_payers_record_of_paying_57_as_billed_holds_for_a_flap_done_the_next_day(tmp_path, kind, flap, asks):
    """The plan refused three other visits with 57 and paid them later as billed. This visit had only small procedures that day; its
    flap came the next day, on another bill: 57 was right, so the plan's record holds for it. With the flap two days later it does not."""
    import json

    from tests import test_paid_as_billed_pattern as pab
    from tests.review3.r3helpers import clm, sv
    from tests.test_expected_amounts import who
    w = World(tmp_path, kind)
    pab._rates(w)
    pab._earlier(w)
    w.remit([pab._minor_claim(pab.VISIT, 900, pab.DOS, pab._denied_visit(pab.DOS), "UH900A")], "20260406", **pab.PLAN)
    w.remit([clm("CB0000902C017", "1", "900.00", "700.00", sv("14040", "900.00", "700.00", 1, "CAS*CO*45*200.00~", flap, allowed="700.00"),
                 who=who(900), payer_ctl="UH900B", dos=flap)], "20260407", **pab.PLAN)
    w.run(today=pab.TODAY)
    f = pab._item(w)
    assert f["actionable"] == asks, f["title"]
    assert ("paid_as_billed" in json.loads(f["evidence"])) is (asks == "appeal"), f["evidence"]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["no other surgery", "two days later", "another person of the family"])
def test_57_is_wrong_only_when_no_90_day_surgery_was_done_that_day_or_the_next(tmp_path, kind, case):
    """The control: a Mohs stage alone that day, the only flap two days later, or on a family member under the same member number."""
    w = world(tmp_path, kind, "humana", "99204", "17313", "15576")
    w.remit([answer("humana", CLAIM, line("99204", "57", "CO*97", "N525"), line("17313"))], "20260421", **HUMANA)
    if case == "two days later":
        w.remit([answer("humana", OTHER, line("15576", dos=LATER), dos=LATER)], "20260423", **HUMANA)
    if case == "another person of the family":
        w.remit([answer("humana", OTHER, line("15576", dos=NEXT), who=("PATIENT961", "SECOND"), dos=NEXT)], "20260423", **HUMANA)
    run(w)
    r = item(w, "99204")
    assert r["signal"] == "EM_BUNDLED_MOD57_MINOR" and "modifier 57 is wrong, use 25" in r["title"], r["title"]
    said, _nxt = step(w, r)
    assert "send a corrected claim with 25 in place of 57 on 99204" in said and "57 and 25" not in said, said
    assert "no surgery with a 90-day period was done that day or the next" in said, said
    got = packet(r)
    assert "Replace modifier 57 with modifier 25 on 99204" in got["corrected_claim_instructions"], got["corrected_claim_instructions"]
    assert "reprocessed with 25 for 17313, in place of 57, and paid" in got["letter"], got["letter"]
    w.store.close()


# ================================================================================ 2. a visit that lacks 24 or 57
@pytest.mark.parametrize("kind", KINDS)
def test_a_visit_names_the_next_days_flap_and_the_earlier_surgery_whose_period_it_fell_in(tmp_path, kind):
    """Medicare refused a visit with 25 (CO-97 M144) beside a wart destruction it paid. The flap of the next day and a repair of
    five days before are on other bills, one of them only sent: the visit lacks 57 for the one and 24 for the other, and says so."""
    w = world(tmp_path, kind, "medicare", "99213", "17110", "14040", "12031")
    w.remit([answer("medicare", CLAIM, line("99213", "25", "CO*97", "M144"), line("17110"))], "20260421", **KY)
    w.remit([answer("medicare", OTHER, line("14040", dos=NEXT), dos=NEXT)], "20260423", **KY)
    sent(w, tmp_path, "medicare", "CB0000963C017", ("12031", ""), dos=BEFORE)
    run(w)
    r = item(w, "99213")
    assert (r["signal"], r["actionable"]) == ("EM_BUNDLED_MOD25", "appeal"), r["title"]
    said, _nxt = step(w, r)
    for words in ("a reopening to add to 99213 what the note supports", "14040 of the next day", "12031 of Mar 27, 2026", "10-day follow-up period",
                  "99213 went out with 25", "25 was on the claim and answers 17110", "that is what 24 and 57 are for"):
        assert words in said, (words, said)
    box = appeals.next_step(dict(r))
    assert "24" in box and "57" in box and "14040" in box and "12031" in box, box
    letter = packet(r)["letter"]
    assert "Modifier 57, for 14040" in letter and "Modifier 24, for the 12031 of Mar 27, 2026" in letter and "Modifier 25, for 17110" in letter, letter
    assert "24 and 57 were left off" in letter, letter
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_visit_with_25_and_no_other_surgery_keeps_its_words(tmp_path, kind):
    w = world(tmp_path, kind, "medicare", "99213", "17110")
    w.remit([answer("medicare", CLAIM, line("99213", "25", "CO*97", "M144"), line("17110"))], "20260421", **KY)
    run(w)
    r = item(w, "99213")
    assert "visit_days" not in ev(r) and "lacks modifier" not in step(w, r)[0] and appeals.next_step(dict(r)) is None
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_visit_with_no_modifier_after_a_surgery_only_sent_takes_24_never_25(tmp_path, kind):
    """No procedure that day, and a repair five days before on a claim with no answer yet: a post-op visit, which takes 24 only for
    an unrelated problem. 25 answers a procedure of the same day, and there was none."""
    w = world(tmp_path, kind, "humana", "99213", "12031")
    w.remit([answer("humana", CLAIM, line("99213", "", "CO*97", "M144"))], "20260421", **HUMANA)
    sent(w, tmp_path, "humana", OTHER, ("12031", ""), dos=BEFORE)
    run(w)
    r = item(w, "99213")
    said, _nxt = step(w, r)
    assert "12031" in r["title"] and "post-op visit" in r["title"], r["title"]
    assert "24" in said and "modifier 25" not in said, said
    w.store.close()


def biopsy(w: World, plan: str, dos: str, npi: str = NPI) -> None:
    """A biopsy the payer answered on another claim."""
    text = answer(plan, "CB0000964C017", sv("11102", "220.00", "88.00", 1, "CAS*CO*45*110.00~CAS*PR*2*22.00~", dos, allowed="110.00"), dos=dos)
    w.remit([text.replace(NPI, npi)], "20260418", **PLANS[plan][0])


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("own_claim", [True, False], ids=["flap on the visit's claim", "flap the next day"])
def test_a_visit_whose_surgery_was_planned_at_the_clinicians_biopsy_is_in_that_surgerys_payment(tmp_path, kind, own_claim):
    """The same clinician took the biopsy 20 days before the flap: the decision was made then, so the visit beside the flap is its
    pre-op care. 57 is not asked for, and the appeal goes only where the note shows a separate problem."""
    w = world(tmp_path, kind, "medicare", "99213", "14040")
    biopsy(w, "medicare", "20260312")
    lines = [line("99213", "25", "CO*97")] + ([line("14040")] if own_claim else [])
    w.remit([answer("medicare", CLAIM, *lines)], "20260421", **KY)
    if not own_claim:
        w.remit([answer("medicare", OTHER, line("14040", dos=NEXT), dos=NEXT)], "20260423", **KY)
    run(w)
    r = item(w, "99213")
    said, _nxt = step(w, r)
    for text in (said, appeals.next_step(dict(r))):
        assert "biopsy of Mar 12, 2026 (11102, 20 days before) had planned" in text and "14040" in text, text
        assert "pre-op care" in text and "et it go" in text and "57" not in text, text
    letter = packet(r)["letter"]
    assert "57" not in letter, letter
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["no biopsy on file", "another clinician's biopsy", "a biopsy 61 days before"])
def test_a_visit_on_the_day_of_a_flap_nobody_planned_before_asks_for_57(tmp_path, kind, case):
    """Nothing on file says the surgery was decided earlier: the visit may be the decision, which is modifier 57, never 25 alone."""
    w = world(tmp_path, kind, "medicare", "99213", "14040")
    if case == "another clinician's biopsy":
        biopsy(w, "medicare", "20260312", "1999999995")
    elif case == "a biopsy 61 days before":
        biopsy(w, "medicare", "20260130")
    w.remit([answer("medicare", CLAIM, line("99213", "25", "CO*97"), line("14040"))], "20260421", **KY)
    run(w)
    r = item(w, "99213")
    said, _nxt = step(w, r)
    for text in (said, appeals.next_step(dict(r))):
        assert "for a reopening to add 57 to 99213" in text and "the decision for 14040 (on this bill) was made at this visit" in text, text
        assert "pre-op care" not in text and "25 in place" not in text, text
        # a colleague's biopsy decides nothing by itself; the biller is asked whether the surgery was planned that day (the read of
        # 24 Dec 2026). One over 60 days before is not asked about.
        assert ("not already on Mar 12, 2026" in text) == (case == "another clinician's biopsy"), text
    w.store.close()


# ============================================================================ 3. a procedure refused with M144 or N525
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("plan", ["medicare", "humana"])
def test_a_claim_refused_whole_with_m144_is_an_earlier_surgerys_follow_up_period(tmp_path, kind, plan):
    """A repair and an excision both refused CO-97 M144, nothing on the claim paid; a wart destruction of five days before (10-day
    period) is on another bill, only sent. The refusal is that surgery's follow-up period: the item names it and leads with 79 on
    both lines, by one reopening (Medicare) or one corrected claim, and the appeal comes only if that is refused."""
    w = world(tmp_path, kind, plan, "12042", "11421", "17110", "17000")
    w.remit([answer(plan, CLAIM, line("12042", "", "CO*97", "M144"), line("11421", "", "CO*97", "M144"))], "20260421", **PLANS[plan][0])
    sent(w, tmp_path, plan, OTHER, ("17110", ""), ("17000", "59"), dos=BEFORE)
    run(w)
    for code, other in (("12042", "11421"), ("11421", "12042")):
        r = item(w, code)
        assert r["signal"] == "PROCEDURE_BUNDLED" and "same-day service" not in r["title"], r["title"]
        assert r["title"].startswith(f"{code} refused as part of an earlier surgery's follow-up period (97 M144): the 17"), r["title"]
        said, nxt = step(w, r)
        if plan == "medicare":          # the two notes first, then one reopening for both lines (surgery_days)
            assert "for a reopening by" in nxt["action"] and f"that adds 79 to {code} and {other} if they had nothing to do with" in nxt["action"], nxt["action"]
            assert "If that is refused: file a redetermination with both notes" in said and "or 58 if they were planned at it" in said, said
        else:
            assert "a corrected claim that adds modifier 79 to" in nxt["action"] and "appeal only if it is refused" in nxt["action"], nxt["action"]
            assert "58 instead" in said and OTHER in said, said
        for words in (f"{code} and {other}", "Mar 27, 2026", "79 (not 59 or XS)", "let it go"):
            assert words in said, (words, said)
        assert not any(x in said for x in ("Mohs", "NCCI", "no earlier surgery")), said
        assert request(w, r, nxt) == ("medicare_reopening" if plan == "medicare" else "corrected_claim")
        if plan == "medicare":  # (the card shows the redetermination beside the reopening, with when it is for: never a filing limit)
            also = routes.card(w.store.conn, r["finding_id"], explain=story.explain(w.store.conn, r["finding_id"], today=TODAY), today=TODAY)["also"]
            assert (also["request"], also["why"]) == ("medicare_redetermination", "Only if Medicare turns the reopening down."), also
        assert "modifier 79" in packet(r)["letter"] and "NCCI" not in packet(r)["letter"]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_with_no_surgery_on_file_the_step_says_where_to_look(tmp_path, kind):
    """M144 on every line of a claim that got nothing, and no earlier surgery on any bill: it still is no bundle of the same day."""
    w = world(tmp_path, kind, "medicare", "12042", "11421")
    w.remit([answer("medicare", CLAIM, line("12042", "", "CO*97", "M144"), line("11421", "", "CO*97", "M144"))], "20260421", **KY)
    run(w)
    r = item(w, "12042")
    said, _nxt = step(w, r)
    assert "follow-up period (97 M144)" in r["title"] and "look in the chart for one in the 90 days before" in said, (r["title"], said)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_m144_beside_a_procedure_paid_that_day_stays_a_same_day_question(tmp_path, kind):
    """The control: the payer paid the claim's other procedure and no earlier surgery is on file."""
    w = world(tmp_path, kind, "humana", "17313", "11421")
    w.remit([answer("humana", CLAIM, line("17313"), line("11421", "59", "CO*97", "M144"))], "20260421", **HUMANA)
    run(w)
    r = item(w, "11421")
    assert r["title"] == "11421 bundled into another same-day service (97)" and "follow_up" not in ev(r), r["title"]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_b15_beside_a_line_refused_with_m144_is_the_same_refusal(tmp_path, kind):
    """An Unna boot refused B15 (no main service) beside a visit refused CO-97 M144, five days after a repair on another bill. The
    boot is no add-on: no main procedure is missing. It takes 79, the visit 24, and both name the repair."""
    w = world(tmp_path, kind, "medicare", "99212", "29580", "12031")
    w.remit([answer("medicare", OTHER, line("12031", dos=BEFORE), dos=BEFORE)], "20260415", **KY)
    w.remit([answer("medicare", CLAIM, line("29580", "LT", "CO*B15"), line("99212", "25", "CO*97", "M144"))], "20260421", **KY)
    run(w)
    boot = item(w, "29580")
    assert (boot["signal"], boot["finding_id"]) == ("PROCEDURE_BUNDLED", _fid("DENIED_MISSING_PRIMARY", boot["line_key"])), boot["title"]
    said, nxt = step(w, boot)
    assert "79" in nxt["action"] and "12031" in said and "main procedure" not in said, said
    assert "24" in step(w, item(w, "99212"))[0] and "12031" in step(w, item(w, "99212"))[0]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_b15_on_an_add_on_still_asks_for_its_main_procedure(tmp_path, kind):
    w = world(tmp_path, kind, "medicare", "99212", "17314", "12031")
    w.remit([answer("medicare", CLAIM, line("17314", "", "CO*B15"), line("99212", "25", "CO*97", "M144"))], "20260421", **KY)
    run(w)
    assert item(w, "17314")["signal"] == "DENIED_MISSING_PRIMARY"
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("plan", ["medicare", "humana"])
def test_the_modifier_a_paid_line_of_the_claim_carries_is_named_first(tmp_path, kind, plan):
    """The flap went out with 58 and was paid; its site preparation without a modifier, refused CO-97 M144: 58 first, 79 only where the
    note shows it was unrelated to the earlier surgery."""
    w = world(tmp_path, kind, plan, "15630", "15004")
    w.remit([answer(plan, CLAIM, line("15630", "58"), line("15004", "", "CO*97", "M144"))], "20260421", **PLANS[plan][0])
    run(w)
    r = item(w, "15004")
    assert r["signal"] == "DENIED_MISSING_MODIFIER" and "billed without the 58 that 15630-58" in r["title"], r["title"]
    said, nxt = step(w, r)
    for text in (said, appeals.next_step(dict(r)), packet(r)["corrected_claim_instructions"]):
        assert "modifier 58 to 15004, as 15630-58 on the same claim" in text and "add 79 instead" in text, text
    assert request(w, r, nxt) == ("medicare_reopening" if plan == "medicare" else "corrected_claim")
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["58 of a paid line", "25 beside 57"])
def test_past_the_corrected_claim_limit_the_letter_asks_for_the_same_change_as_the_step(tmp_path, kind, case):
    """Past the plan's year for a corrected claim only a dispute can go: its letter asks for the modifier the corrected claim would have
    added, never for the line as billed and never for 25 in place of 57."""
    late = "2027-05-20"
    if case == "25 beside 57":
        w = world(tmp_path, kind, "humana", "99204", "17313", "14021")
        w.remit([answer("humana", CLAIM, line("99204", "57", "CO*16", "N822"), line("17313"), line("14021"))], "20260421", **HUMANA)
        code, asks = "99204", "with modifier 25 added beside 57"
    else:
        w = world(tmp_path, kind, "humana", "15630", "15004")
        w.remit([answer("humana", CLAIM, line("15630", "58"), line("15004", "", "CO*97", "M144"))], "20260421", **HUMANA)
        code, asks = "15004", "with modifier 58"
    run(w, today=late)
    r = item(w, code)
    assert (r["state_rule"], r["late_kind"]) == ("open_late", "appeal"), r["state_basis"]
    said, _nxt = step(w, r, today=late)
    letter = packet(r)["letter"]
    assert "Do not send a corrected claim" in said and asks[5:] in said, said
    assert f"We ask that CPT {code} be reprocessed {asks} and paid." in letter, letter
    assert "as billed" not in letter and "in place of 57" not in letter + said, letter
    w.store.close()
