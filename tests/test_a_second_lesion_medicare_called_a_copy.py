"""
A second lesion Medicare refused as a copy of the first (the past dates run again, 1 Jan 2027).

A claim bills one code on two lines, and Medicare answers them on two remittances: one refused as an exact duplicate (OA-18), the other paid or
put on the patient. Three things lost the refused one. The first lesion's share on the patient's deductible was read as this line's answer and
closed it. An older "bill the other insurer" of the same claim, settled since, carried it away. And it closed 125 days after the refusal, though a
refusal as a duplicate is a clerical error, which Medicare reopens for a year (42 CFR 405.980(a)(3)(iii)): of 186 such lines it paid 132 later.

Every claim, name, amount and date here is invented; each test runs on the server's store file and on the compact in-memory store.
"""
from __future__ import annotations

import pytest

from remitwatch import appeals, archive_rules
from tests.test_837_sends import clm837, send
from tests.test_twin_lines import CLAIM, CODE, DOS, HUMANA, KINDS, KY, MEMBER, PLANS, PRICE, TODAY, WHO, answer, ev, line, sent, sv, the_item, world

COPY = {"reason": "OA*18"}


def on_patient(deductible: float, coinsurance: float = 0.0, mods: str = "79", price: float = PRICE) -> str:
    """One answered line, allowed at its price, with that much of it on the patient."""
    said = "".join(f"CAS*PR*{n}*{a:.2f}~" for n, a in ((1, deductible), (2, coinsurance)) if a)
    return sv(CODE, f"{price * 2:.2f}", f"{price - deductible - coinsurance:.2f}", 1, f"CAS*CO*45*{price:.2f}~{said}", DOS, allowed=f"{price:.2f}", mods=mods)


def two_lesions(tmp_path, kind, *answers, mods=("79", "79")):
    """The claim with its two lines, and what Medicare said on each day."""
    w = world(tmp_path, kind, "medicare")
    sent(w, tmp_path, "medicare", CLAIM, *[(CODE, PRICE, m) for m in mods])
    for day, lines in answers:
        w.remit([answer("medicare", CLAIM, *lines)], day, **KY)
    return w


def copy() -> str:
    return line(CODE, PRICE, "79", reason="OA*18")


def words(w, r, today=TODAY) -> str:
    from remitwatch import story
    nxt = story.explain(w.store.conn, r["finding_id"], today=today)["next_step"]
    return " ".join([nxt["action"]] + nxt["steps"])


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("first", [on_patient(PRICE), on_patient(150, 10), on_patient(0, 40)], ids=["all on the deductible", "most of it", "coinsurance"])
@pytest.mark.parametrize("order", ["copy first", "copy last", "one remittance"])
def test_the_first_lesions_share_is_no_answer_to_the_second(tmp_path, kind, first, order):
    told = {"copy first": (("20260421", [copy()]), ("20260426", [first])), "copy last": (("20260421", [first]), ("20260426", [copy()])),
            "one remittance": (("20260421", [first, copy()]),)}[order]
    w = two_lesions(tmp_path, kind, *told)
    w.run(today=TODAY)
    r = the_item(w)
    assert (r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("work_now", "open", 10000), (r["work_state"], r["state_basis"])
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_both_lesions_answered_leave_nothing(tmp_path, kind):
    """Refused as a copy, then put on the patient's deductible by a reopening: as many lines answered as the claim billed."""
    w = two_lesions(tmp_path, kind, ("20260421", [copy()]), ("20260426", [line(CODE, PRICE, "79")]), ("20260510", [on_patient(PRICE)]))
    w.run(today=TODAY)
    assert [(r["signal"], r["work_state"]) for r in w.rows("patient_control_number=? AND work_state='work_now'", CLAIM)] == []
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_whole_service_put_on_the_patient_after_a_copy_still_ends_it(tmp_path, kind):
    """One line billed, refused as a copy, then processed to the deductible: nothing is owed, as before."""
    w = two_lesions(tmp_path, kind, ("20260421", [copy()]), ("20260426", [on_patient(PRICE)]), mods=("79",))
    w.run(today=TODAY)
    assert [(r["signal"], r["work_state"]) for r in w.rows("patient_control_number=? AND work_state='work_now'", CLAIM)] == []
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_an_older_answer_settled_since_never_carries_the_second_lesion_away(tmp_path, kind):
    """Medicare first sent the claim to another insurer (CO-22), took it when it was sent again, and paid one lesion. What is left is the other
    lesion's refusal as a copy, under its own reason."""
    other = line(CODE, PRICE, "79", reason="CO*22")
    w = two_lesions(tmp_path, kind, ("20260410", [other, other]), ("20260421", [copy()]), ("20260426", [on_patient(150, 10)]))
    w.run(today=TODAY)
    now = [(r["signal"], r["carc"], r["shortfall_cents"]) for r in w.rows("patient_control_number=? AND work_state='work_now'", CLAIM)]
    assert now == [("DENIED_DUPLICATE_UNPAID", "18", 10000)], now
    assert "first payment" not in words(w, the_item(w)) and "separate sites" in words(w, the_item(w))
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_copy_of_a_claim_refused_for_another_reason_still_waits_under_that_reason(tmp_path, kind):
    """One line billed: the claim sent again was refused as a copy of the first, which Medicare had refused for a missing code. The reason to
    work is the first one's."""
    w = two_lesions(tmp_path, kind, ("20260410", [line(CODE, PRICE, "79", reason="CO*4")]), ("20260421", [copy()]), mods=("79",))
    w.run(today=TODAY)
    now = [(r["carc"]) for r in w.rows("patient_control_number=? AND work_state='work_now'", CLAIM)]
    assert now == ["4"], now
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("today, state, due, says, never", [
    ("2026-08-20", "work_now", "2026-08-24", "file a redetermination with the note by Aug 24, 2026", "has passed"),
    ("2026-08-25", "work_now", "2027-04-21", "Medicare takes one until Apr 21, 2027. The time for a redetermination has passed", "file a redetermination"),
    ("2027-04-21", "work_now", "2027-04-21", "Medicare takes one until Apr 21, 2027", "file a redetermination"),
    ("2027-04-22", "expired", None, None, None)], ids=["both ways open", "the appeal is over", "its last day", "the day after"])
def test_medicare_reopens_such_a_refusal_for_a_year(tmp_path, kind, today, state, due, says, never):
    w = two_lesions(tmp_path, kind, ("20260421", [copy()]), ("20260426", [line(CODE, PRICE, "79")]))
    w.run(today=today)
    r = the_item(w)
    assert r["work_state"] == state, (r["state_rule"], r["state_basis"], r["deadline_basis"])
    if due:
        assert (r["appeal_deadline"], r["closes_on"]) == (due, "2027-04-21"), (r["appeal_deadline"], r["closes_on"], r["deadline_basis"])
        said = words(w, r, today)
        assert says in said and never not in said, said
        assert appeals.next_step(dict(r)).count("redetermination") == 0, appeals.next_step(dict(r))
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_plan_of_its_own_keeps_its_own_window(tmp_path, kind):
    """The year is Medicare's: a Medicare Advantage plan's second lesion takes a corrected claim by that plan's own limit."""
    from tests.test_twin_lines import HUMANA
    w = world(tmp_path, kind, "humana")
    sent(w, tmp_path, "humana", CLAIM, (CODE, PRICE, "79"), (CODE, PRICE, "79"))
    w.remit([answer("humana", CLAIM, line(CODE, PRICE, "79"), copy())], "20260421", **HUMANA)
    w.run(today=TODAY)
    r = the_item(w)
    assert "reopening" not in words(w, r) and "corrected claim" in words(w, r) and "reopen" not in (r["deadline_basis"] or "").lower(), r["deadline_basis"]
    w.store.close()


# ============================================================================== an answer given in parts bills no second lesion
def part(amount: float, *why: tuple, paid: float = 0.0, mods: str = "") -> str:
    """One line of an answer given in parts: it charges only that part, and says what became of it."""
    return sv(CODE, f"{amount:.2f}", f"{paid:.2f}", 1, "".join(f"CAS*{g}*{rc}*{a:.2f}~" for g, rc, a in why), DOS, mods=mods,
              allowed=f"{amount if paid else 0:.2f}")


@pytest.mark.parametrize("kind", KINDS)
def test_a_payment_said_again_in_parts_is_no_second_lesion(tmp_path, kind):
    """Two lesions: the plan paid one and refused the other as not covered. It answered the claim again with a line for each part of its first answer:
    what it had paid (B13), the write-down, the patient's share. The line of $160.00 is that payment, not a lesion nobody paid (1 Jan 2027: ten such
    services came back). What is left is the other lesion, under its own reason."""
    w = world(tmp_path, kind, "humana")
    sent(w, tmp_path, "humana", CLAIM, (CODE, PRICE, ""), (CODE, PRICE, "59"))
    w.remit([answer("humana", CLAIM, line(CODE, PRICE), line(CODE, PRICE, "59", reason="CO*96"))], "20260410", **HUMANA)
    w.remit([answer("humana", CLAIM, part(160, ("CO", "B13", 160)), part(200, ("CO", "45", 200)), part(40, ("PR", "2", 40)))], "20260421", **HUMANA)
    w.run(today=TODAY)
    got = {(r["signal"], r["carc"]): r["work_state"] for r in w.rows("patient_control_number=?", CLAIM)}
    assert got.pop(("DENIED_DUPLICATE_UNPAID", "B13"), "done") == "done", got
    assert got == {("DENIED_NONCOVERED", "96"): "work_now"}, got
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_higher_charge_sent_again_and_paid_the_difference_is_done(tmp_path, kind):
    """One gel of 200 units, paid, and sent again at a higher charge: the plan paid the difference and said the rest again in parts. Nothing is owed, and no
    part of it is a second gel."""
    w = world(tmp_path, kind, "humana", ("J7345", 1.4))
    sent(w, tmp_path, "humana", CLAIM, ("J7345", 143.0, "", 200))
    gel = lambda c, paid=0.0, *why: sv("J7345", f"{c:.2f}", f"{paid:.2f}", 200, "".join(f"CAS*{g}*{rc}*{a:.2f}~" for g, rc, a in why), DOS,   # noqa: E731
                                       allowed=f"{c if paid else 0:.2f}")
    w.remit([answer("humana", CLAIM, gel(286, 228.8, ("PR", "2", 57.2)))], "20260410", **HUMANA)
    w.remit([answer("humana", CLAIM, gel(58, 46.4, ("PR", "2", 11.6)), gel(228.8, 0, ("CO", "B13", 228.8)), gel(57.2, 0, ("PR", "2", 57.2)),
                    gel(12, 0, ("CO", "45", 12)))], "20260421", **HUMANA)
    w.run(today=TODAY)
    now = [(r["signal"], r["carc"], r["work_state"], r["shortfall_cents"]) for r in w.rows("patient_control_number=? AND work_state <> 'done'", CLAIM)]
    assert now == [], now
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_line_paid_before_our_files_begin_is_none_either(tmp_path, kind):
    """No claim file, and one remittance: it pays one line, and says of the other in parts that it was paid before."""
    w = world(tmp_path, kind, "humana")
    w.remit([answer("humana", CLAIM, line(CODE, PRICE), part(160, ("CO", "B13", 160), mods="76"), part(40, ("PR", "2", 40), mods="76"),
                    part(200, ("CO", "45", 200), mods="76"))], "20260421", **HUMANA)
    w.run(today=TODAY)
    now = [(r["signal"], r["carc"], r["work_state"]) for r in w.rows("patient_control_number=? AND work_state <> 'done'", CLAIM)]
    assert now == [], now
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_lesion_billed_at_what_the_first_was_paid_is_still_one(tmp_path, kind):
    """Two lesions billed at the plan's own price: the second one's charge is what the first was paid, and the claim as sent shows both."""
    w = world(tmp_path, kind, "humana")
    lesion = lambda m, *why, paid=0.0: part(200, *why, paid=paid, mods=m)          # noqa: E731
    sent(w, tmp_path, "humana", CLAIM, (CODE, 100.0, ""), (CODE, 100.0, "59"))
    w.remit([answer("humana", CLAIM, lesion("", paid=200.0))], "20260410", **HUMANA)
    w.remit([answer("humana", CLAIM, lesion("59", ("OA", "18", 200)))], "20260421", **HUMANA)
    w.run(today=TODAY)
    assert [(r["signal"], r["shortfall_cents"]) for r in w.rows("patient_control_number=? AND work_state='work_now'", CLAIM)] \
        == [("DENIED_DUPLICATE_UNPAID", 10000)]
    w.store.close()


AGAIN = CLAIM[:-3] + "018"                                  # the same bill, sent again
OURS, OTHER = "71000001", "71000002"                        # the numbers the practice gives the claim's two lines


def numbered(w, tmp_path, claim: str, day: str) -> None:
    """The claim of two lesions as sent, each line with the practice's own number (REF*6R), which it keeps when the claim is sent again."""
    numbers, out = iter((OURS, OTHER)), []
    for seg in clm837(claim, [(CODE, f"{PRICE * 2:.2f}", DOS, "79")] * 2, payer=PLANS["medicare"][2], member=MEMBER, who=WHO).split("~"):
        out += [seg, f"REF*6R*{next(numbers)}"] if seg.startswith("DTP*472") else [seg]
    send(w.store, tmp_path, ["~".join(out)], day)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("claim, paid, refused, second", [
    (CLAIM, OURS, OURS, False), (CLAIM, OURS, OTHER, True), (AGAIN, OURS, OURS, False), (AGAIN, OURS, OTHER, True),
    (CLAIM, "1", "1", False), (CLAIM, "1", "2", True), (CLAIM, "", "", True)],
    ids=["the paid line", "the other line", "the paid line sent again", "the other line sent again", "the payer's number of the paid line",
         "the payer's number of the other", "no numbers"])
def test_a_copy_that_names_the_line_the_payer_paid_is_no_second_lesion(tmp_path, kind, claim, paid, refused, second):
    """The payer's answer says which line it is about: one that names the line it had paid refuses that very line, sent twice, and nothing is owed for it."""
    w = world(tmp_path, kind, "medicare")
    numbered(w, tmp_path, CLAIM, "20260403")
    if claim == AGAIN:
        numbered(w, tmp_path, AGAIN, "20260428")
    ref = lambda n: f"REF*6R*{n}~" if n else ""      # noqa: E731
    w.remit([answer("medicare", CLAIM, line(CODE, PRICE, "79") + ref(paid))], "20260421", **KY)
    w.remit([answer("medicare", claim, copy() + ref(refused))], "20260505", **KY)
    w.run(today=TODAY)
    rows = [r for r in w.rows("signal = 'DENIED_DUPLICATE_UNPAID' AND COALESCE(stale, 0) = 0") if (r["patient_control_number"] or "")[:9] == CLAIM[:9]]
    assert [(r["work_state"], bool(ev(r).get("twin"))) for r in rows] == [("work_now", True) if second else ("done", False)], \
        [(r["work_state"], r["state_rule"], r["state_basis"], ev(r).get("twin")) for r in rows]
    w.store.close()


# ============================================================================== a second payer that answers as if it were the first
FUND = {"payer": "TEST MINERS FUND", "payer_id": "77001"}


def fund(*lines: str, status: str = "1") -> str:
    """What the patient's second payer says of the claim: a union fund answers it with claim status 1, and names no other payer's payment."""
    said = answer("medicare", CLAIM, *lines).replace("*12*PC", "*12*FD", 1).replace("*MB*", "*ZZ*", 1)
    return said.replace(f"CLP*{CLAIM}*1*", f"CLP*{CLAIM}*{status}*", 1)


def share(cents_of: float = 0.2) -> str:
    """The share Medicare left of one lesion, paid."""
    got = PRICE * cents_of
    return sv(CODE, f"{PRICE * 2:.2f}", f"{got:.2f}", 1, f"CAS*CO*45*{PRICE * 2 - got:.2f}~", DOS, mods="79", allowed=f"{PRICE:.2f}")


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("status", ["1", "2"])
@pytest.mark.parametrize("first, again", [("OA*18", None), ("CO*4", "OA*18"), ("CO*4", "CO*4")], ids=["a copy", "a code, then a copy", "a code, twice"])
def test_the_second_payers_share_of_the_first_lesion_never_pays_the_second(tmp_path, kind, status, first, again):
    """Medicare paid one lesion and refused the other; the patient's fund paid its share of the first one, as if it were the payer that pays first.
    One payer's payment and another's of one lesion are no two lesions."""
    no = lambda why: line(CODE, PRICE, "79", reason=why)        # noqa: E731
    answers = (("20260421", [no(first)]), ("20260426", [line(CODE, PRICE, "79")])) if again is None \
        else (("20260410", [no(first), no(first)]), ("20260421", [line(CODE, PRICE, "79"), no(again)]))
    w = two_lesions(tmp_path, kind, *answers)
    w.remit([fund(share(), status=status)], "20260430", **FUND)
    w.run(today=TODAY)
    now = [(r["work_state"], r["shortfall_cents"]) for r in w.rows("patient_control_number=? AND work_state='work_now'", CLAIM)]
    assert now == [("work_now", 10000)], [(r["signal"], r["carc"], r["work_state"], r["state_rule"], r["shortfall_cents"]) for r in
                                          w.rows("patient_control_number=?", CLAIM)]
    w.store.close()


@pytest.mark.parametrize("beside, remarks, halves, units", [
    ([], [], [], 1), ([{}], [], [], 2), ([{"billed_units": 2}], [], [], 3), ([{"billed_code": "11102"}], [], [], 1), ([{"dos": "2026-03-09"}], [], [], 1),
    ([{"charge": 0}], [], [], 1), ([], [], [{}], 1), ([], ["MA15"], [{}], 2), ([], None, [{}], 1)],
    ids=["alone", "a second line", "a second line of two units", "another code", "another day", "a line of no charge", "a copy refused on the same remittance",
         "the claim's other half", "no remarks"])
def test_the_lines_of_a_claim_are_its_own_answers_lines(beside, remarks, halves, units):
    from types import SimpleNamespace as N
    line_ = lambda n, **kw: N(**{**dict(billed_code=CODE, dos="2026-03-02", charge=40000, billed_units=1, lcn=f"N{n}", line_key=f"L{n}", piece=lambda: False), **kw})  # noqa: E731
    a = line_(0)
    a.claim = N(rem=remarks, lines=[a, *[line_(n, **kw) for n, kw in enumerate(beside, 1)]], halves=[N(lines=[line_(9, **kw)]) for kw in halves])
    assert archive_rules._claim_units(a) == units
    a.charge, a.claim.lines = 0, [a]                # (a line the payer printed with no charge is still this line)
    assert archive_rules._claim_units(a) == 1 + (units == 2 and remarks == ["MA15"])


@pytest.mark.parametrize("paid, units", [
    ([("MEDICARE TEST", "1", 1)], 1), ([("MEDICARE TEST", "1", 1)] * 2, 2), ([("MEDICARE TEST", "1", 1), ("TEST MINERS FUND", "1", 1)], 1),
    ([("MEDICARE TEST", "1", 1), ("TEST MINERS FUND", "1", 2)], 2), ([("MEDICARE TEST", "1", 2), ("TEST MINERS FUND", "2", 3)], 2),
    ([("TEST MINERS FUND", "2", 1), ("SECOND TEST FUND", "2", 1)], 1), ([], 0)],
    ids=["one", "one payer twice", "two payers, one unit each", "two payers, the second one both", "a second payer's answer counts where no first one paid", "two second payers",
         "nobody"])
def test_the_units_paid_are_one_payers(paid, units):
    """Two payers pay parts of the same units: the archive's rules count those of the payer that paid the most of them."""
    from types import SimpleNamespace
    for group in ("Self-funded plan TPAs", None):       # (many payers stand under one such group: each by its own name)
        said = [SimpleNamespace(payer_name=who, payer=who, group=group or who, second_plan=False, status=st, unit_count=n) for who, st, n in paid]
        assert archive_rules._units_paid(said) == units


@pytest.mark.parametrize("kind", KINDS)
def test_both_lesions_paid_with_the_funds_shares_leave_nothing(tmp_path, kind):
    w = two_lesions(tmp_path, kind, ("20260421", [copy()]), ("20260426", [line(CODE, PRICE, "79")]), ("20260505", [line(CODE, PRICE, "79")]))
    w.remit([fund(share(), share())], "20260510", **FUND)
    w.run(today=TODAY)
    assert [(r["signal"], r["shortfall_cents"]) for r in w.rows("patient_control_number=? AND work_state='work_now'", CLAIM)] == []
    w.store.close()


# ============================================================================== asked again, and one lesion paid
def received(said: str, on: str) -> str:
    """An answer with the day Medicare received what it answers (DTM*050)."""
    return said.replace(f"DTM*232*{DOS}~", f"DTM*232*{DOS}~DTM*050*{on}~", 1)


def undone(*reasons: str) -> str:
    """Medicare takes its refusals back, line by line."""
    lines = [sv(CODE, f"{-PRICE * 2:.2f}", "0.00", 1, f"CAS*{why}*{-PRICE * 2:.2f}~", DOS, mods="79") for why in reasons]
    return answer("medicare", CLAIM, *lines).replace(f"CLP*{CLAIM}*1*", f"CLP*{CLAIM}*22*", 1)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("lesions, paid, left", [(2, 1, True), (3, 2, True), (2, 2, False)], ids=["one of two", "two of three", "both"])
def test_a_reopening_that_pays_one_lesion_leaves_the_other_on_the_list(tmp_path, kind, lesions, paid, left):
    """Medicare refused every line, the practice asked for a reopening, and Medicare took its refusals back, paid some of the lesions and refused one
    again as a copy. What it paid is the other lesions' money: the work was not answered with a payment of this one."""
    w = two_lesions(tmp_path, kind, mods=("79",) * lesions)
    w.remit([received(answer("medicare", CLAIM, *[line(CODE, PRICE, "79", reason="CO*4")] * lesions), "20260404")], "20260410", **KY)
    again = [line(CODE, PRICE, "79")] * paid + [copy()] * (lesions - paid)
    w.remit([undone(*["CO*4"] * lesions), received(answer("medicare", CLAIM, *again), "20260425")], "20260505", **KY)
    w.run(today=TODAY)
    now = [(r["signal"], r["shortfall_cents"]) for r in w.rows("patient_control_number=? AND work_state='work_now'", CLAIM)]
    assert now == ([("DENIED_DUPLICATE_UNPAID", 10000)] if left else []), \
        [(r["signal"], r["carc"], r["work_state"], r["state_rule"], r["shortfall_cents"], r["state_basis"]) for r in w.rows("patient_control_number=?", CLAIM)]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_sent_again_with_one_line_less_is_paid_when_that_line_is(tmp_path, kind):
    """Both lines refused; the practice took one off and sent the claim again, and Medicare paid the line that was left: nothing is owed."""
    w = two_lesions(tmp_path, kind, ("20260410", [line(CODE, PRICE, "79", reason="CO*151")] * 2))
    sent(w, tmp_path, "medicare", CLAIM, (CODE, PRICE, "79"), day="20260420")
    w.remit([received(answer("medicare", CLAIM, line(CODE, PRICE, "79")), "20260420")], "20260505", **KY)
    w.run(today=TODAY)
    now = [(r["signal"], r["carc"], r["state_rule"], r["shortfall_cents"]) for r in w.rows("patient_control_number=? AND work_state='work_now'", CLAIM)]
    assert now == [], now
    w.store.close()


def _said(key, paid=0, **kw):
    """One line of an answer, as states.facts_of hands it on: Medicare's first answer (claim C1) unless told otherwise."""
    return {**dict(line_key=key, claim_key="C1", status="1", date="2026-04-10", svc="2026-03-02", code=CODE, ocode=None, paid=paid, charge=40000, units=1,
                   ounits=None, modifiers="79", payer="MEDICARE TEST", cfi="MB", adj=[], cadj=[], reversed_by=None), **kw}


def _billed(*lines, on="2026-04-20", resp="", freq="1"):
    """One claim as it went out: (code, modifiers, units[, day]) a line."""
    return {"date": on, "resp": resp, "freq": freq, "lines": [(x[3] if len(x) > 3 else "", x[0], x[1], x[2]) for x in lines]}


TWICE = [_said("A", adj=[("CO", "4", 40000)]), _said("B", adj=[("CO", "4", 40000)])]          # the item's own answer: both lesions refused
ANEW = dict(claim_key="C2", date="2026-05-05")                                              # the answer that pays
ONE = (CODE, "79", "1")
PR3 = [("PR", "3", 2000)]


@pytest.mark.parametrize("rows, sends, answered", [
    # what it has to pay is what the claim billed by then, on its newest send
    ([*TWICE, _said("P", 8000, adj=PR3, **ANEW)], [_billed(ONE, ONE)], False),
    ([*TWICE, _said("P", 8000, **ANEW), _said("Q", 8000, **ANEW)], [_billed(ONE, ONE)], True),
    ([*TWICE, _said("P", 8000, **ANEW)], [_billed(ONE, ONE, on="2026-03-05"), _billed(ONE)], True),
    ([*TWICE, _said("P", 8000, **ANEW)], [_billed(ONE, ONE), _billed(ONE, on="2026-05-20")], False),
    ([*TWICE, _said("P", 8000, **ANEW)], [_billed(ONE, ONE, on="2026-04-01"), _billed(ONE, resp="S")], False),
    ([*TWICE, _said("P", 8000, **ANEW)], [_billed(ONE, ONE, on="2026-04-01"), _billed(ONE, freq="8")], False),
    ([*TWICE, _said("P", 8000, units=2, **ANEW)], [_billed((CODE, "79", "3"))], False),
    ([*TWICE, _said("P", 8000, **ANEW)], [_billed((CODE, "79", ""))], True),
    # another code, another day and another part of the service on that send are not this one
    ([*TWICE, _said("P", 8000, **ANEW)], [_billed(ONE, ("11102", "79", "1"), (CODE, "79", "1", "2026-03-09"), (CODE, "26", "1"))], True),
    ([*TWICE, _said("P", 8000, code="17000", ocode=CODE, **ANEW)], [_billed(ONE, ONE)], False),
    # with no claim file, the lines of the answer that pays
    ([*TWICE, _said("P", 8000, **ANEW), _said("Q", **ANEW)], None, False),
    ([*TWICE, _said("P", 8000, **ANEW)], [], True),
    ([*TWICE, _said("P", 8000, ounits=2, **ANEW)], [], False),
    ([*TWICE, _said("P", 8000, **ANEW), _said("Q", charge=0, **ANEW), _said("R", code="11102", **ANEW), _said("S", svc="2026-03-09", **ANEW),
      _said("T", modifiers="26", **ANEW), _said(None, **ANEW)], [], True),
    ([*TWICE, _said("O", adj=[("CO", "4", 40000)]), _said("N", 8000, date="2026-04-25"), _said("P", 8000, **ANEW)], [], True),
    # what was paid, or put on the patient, by this payer, for this service
    ([*TWICE, _said("P", 8000, **ANEW), _said("Q", adj=PR3, **ANEW)], [_billed(ONE, ONE)], True),
    ([*TWICE, _said("P", 8000, **ANEW), _said("Q", adj=[("CO", "50", 40000)], **ANEW)], [_billed(ONE, ONE)], False),
    ([_said("A", adj=PR3), TWICE[1], _said("P", 8000, **ANEW)], [_billed(ONE, ONE)], False),
    ([*TWICE, _said("P", 8000, **ANEW), _said("F", 2000, payer="TESTGAP FUND", cfi="CI", date="2026-05-09", claim_key="C3", units=2)],
     [_billed(ONE, ONE)], False),
    ([*TWICE, _said("P", 8000, **ANEW), _said("Q", 8000, code="11102", **ANEW), _said("R", 8000, svc="2026-03-09", **ANEW),
      _said("S", 8000, modifiers="26", **ANEW)], [_billed(ONE, ONE)], False),
    # a code the item's claim holds once, a drug in two lines and a skin substitute are no several lesions
    ([TWICE[0], _said("P", 8000, **ANEW)], [_billed((CODE, "79", "3"))], True),
    ([dict(x, code="J3301", modifiers=m) for x, m in zip(TWICE, ("JZ", "JW"))] + [_said("P", 8000, code="J3301", **ANEW)], [_billed(("J3301", "", "4"))], True),
    ([dict(x, code="Q4205") for x in TWICE] + [_said("P", 8000, code="Q4205", **ANEW)], [_billed(("Q4205", "", "8"))], True),
], ids=["one of two", "both", "a line taken off", "a later send", "the next payer's claim", "a void", "two of three units", "no units printed",
        "other lines on the send", "paid under another code", "no claim file, one refused beside it", "no claim file, one line", "fewer units than billed",
        "no claim file, other lines", "the newest payment", "the other put on the patient", "the other refused", "its own refusal on the patient",
        "another payer's share", "payments of other services", "billed once", "a drug", "a skin substitute"])
def test_what_answers_every_lesion(rows, sends, answered):
    """settled._every_lesion_answered, answer by answer: whether a payment since the work is the whole answer to a code billed on several lines."""
    from remitwatch import settled
    fx = {"item": {"line_key": "A", "payer_group": "Medicare KY"}, "r835": {"rows": rows}, "s837": sends}
    medicare = lambda x: x["payer"].startswith("MEDICARE")      # noqa: E731
    paid = [x for x in rows if x["paid"] and medicare(x) and CODE in (x["code"], x["ocode"]) or x["paid"] and x["code"][0] in "JQ"]
    assert settled._every_lesion_answered(fx, paid, rows, medicare) is answered


# ============================================================================== one lesion paid, the other put on the patient
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("second", [None, "1", "2"], ids=["no second payer", "a fund that answers as the first", "a second payer"])
@pytest.mark.parametrize("order", ["together", "refused later", "refused first"])
def test_a_second_lesion_put_on_the_patient_is_listed_whole(tmp_path, kind, second, order):
    """Medicare paid one lesion and put the other on the patient (PR-96). Neither its payment of the first one nor another payer's share of that answers
    the second, and neither is taken off what the patient owes for it."""
    ok, no = line(CODE, PRICE, "79"), line(CODE, PRICE, "79", reason="PR*96")
    told = {"together": [("20260421", [ok, no])], "refused later": [("20260419", [ok]), ("20260421", [no])],
            "refused first": [("20260419", [no]), ("20260421", [ok])]}[order]
    w = two_lesions(tmp_path, kind, *told)
    if second:
        w.remit([fund(share(), status=second)], "20260430", **FUND)
    w.run(today=TODAY)
    now = [(r["signal"], r["carc"], r["shortfall_cents"]) for r in w.rows("patient_control_number=? AND work_state <> 'done'", CLAIM)]
    assert now == [("DENIED_PLAN_EXCLUSION", "96", 40000)], now
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_one_its_second_payer_paid_too_is_settled(tmp_path, kind):
    w = two_lesions(tmp_path, kind, ("20260421", [line(CODE, PRICE, "79"), line(CODE, PRICE, "79", reason="PR*96")]))
    w.remit([fund(share(), share(1.0), status="2")], "20260430", **FUND)
    w.run(today=TODAY)
    now = [(r["signal"], r["carc"], r["shortfall_cents"]) for r in w.rows("patient_control_number=? AND work_state <> 'done'", CLAIM)]
    assert now == [], now
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("copied", [False, True], ids=["answered anew", "answered anew beside a copy"])
def test_one_line_the_payer_answers_again_is_no_second_line(tmp_path, kind, copied):
    """The claim bills the service once. Its first payer put it on the patient, the second one paid it, and the first took its answer back and gave it again
    under a line number of its own (beside a copy of the claim it refused): still one line, and the second payer paid it."""
    def told(number: str, why: str = "PR*96") -> str:
        return answer("medicare", CLAIM, line(CODE, PRICE, "79", reason=why) + f"REF*6R*{number}~")
    w = two_lesions(tmp_path, kind, mods=("79",))
    w.remit([told("111")], "20260410", **KY)
    w.remit([fund(share(1.0), status="2")], "20260420", **FUND)
    w.remit([undone("PR*96"), told("222")] + ([told("333", "OA*18")] if copied else []), "20260430", **KY)
    w.run(today=TODAY)
    now = [(r["signal"], r["carc"], r["shortfall_cents"]) for r in w.rows("patient_control_number=? AND work_state <> 'done'", CLAIM)]
    assert now == [], now
    w.store.close()
