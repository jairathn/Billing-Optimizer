"""
A share the second payer had answered before it refused the claim.

The first insurer often forwards a claim to the second one, which pays its part of the share and leaves the rest on the patient. The practice's own claim
then reaches it as a second copy and is refused. The list asked for the rest of the share all the same ("the payment is not on file to prove it", though it
was): one such row stood on it on 30 Dec 2026. A payer that has answered the whole share owes nothing on a second copy, whatever reason it gives. Where the
first insurer has left more since, what it had paid answers the smaller share only, and the rest is work.

Each story is told twice, with two insurers and with two plans of one insurer. Invented patients, claims and amounts only.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import ema_ledger, ema_reports, selfcheck, story
from tests import ema_fixtures as F
from tests.test_a_second_plan_of_the_same_insurer import (CODE, DEDUCTIBLE, FIRST, HUMANA, LINK, NEXT, OF, ONE, PCN, REASONS, TODAY, _answer, _ar, _mine, _plain, _reversed,
                                                          _second, _twice, _withheld, _world, adj, charge, later, load, pay)

FORWARDED = dict(pcn=PCN, ctl="PW1")
SAID = {
    "paid part, the rest on the patient": ({CODE: ("40.00", "130.00", "CAS*OA*23*80.00~CAS*PR*1*90.00~")}, "paid $40.00", "left $90.00 on the patient"),
    "paid part, the rest cut by its contract": ({CODE: ("40.00", "130.00", "CAS*OA*23*80.00~CAS*CO*45*90.00~")}, "paid $40.00", None),
    "all of it on the patient": ({CODE: ("0.00", "130.00", "CAS*OA*23*80.00~CAS*PR*3*130.00~")}, None, "left $130.00 on the patient"),
    "all of it on the patient, by a higher price of its own": ({CODE: ("0.00", "160.00", "CAS*OA*23*110.00~CAS*OA*94*-30.00~CAS*PR*1*130.00~")}, None, "left $130.00 on the patient"),
}
PART = SAID["paid part, the rest on the patient"][0]
LITTLE = {CODE: ("10.00", "130.00", "CAS*OA*23*184.00~CAS*PR*1*16.00~")}      # its answer to a share of $26.00
WHY = ("OA-18", "CO-16 MA04", "CO-29", "CO-97", "PR-227 N179", "CO-22", "CO-109 N418")


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def _states(got: dict) -> dict:
    return {k: [(f["signal"], f["work_state"], f["shortfall_cents"], f["recovered_cents"]) for f in _mine(w)] for k, w in got.items()}


def _pages(got: dict) -> dict:
    """The words of the one item of the visit: its state, its hint and its step."""
    out = {}
    for k, w in got.items():
        f, = _mine(w)
        step = story.explain(w.store.conn, f["finding_id"], today=TODAY)["next_step"] or {}
        out[k] = _plain(" ".join([f["state_basis"], f["hint"] or "", step.get("action") or "", *(step.get("steps") or [])]))
    return out


@pytest.mark.parametrize("said", list(SAID))
@pytest.mark.parametrize("name", WHY)
def test_a_refusal_after_the_whole_share_was_answered_is_of_a_second_copy(tmp_path, name, said, kind):
    why, remark = REASONS[name]
    answer, paid, left = SAID[said]
    got = _twice(tmp_path, kind, lambda w, other: (w.remit(_answer(paid=DEDUCTIBLE, codes=ONE, ctl="PQ1"), "20260402", *other), w.remit(_second(paid=answer, **FORWARDED), "20260410"),
                                                   w.remit(_second(why, remark), "20260505")))
    told = _states(got)
    assert told["two plans"] == told["two insurers"] and [(x[1], x[3] or 0) for x in told["two plans"]] == [("done", 0)]
    pages = _pages(got)
    assert pages["two plans"] == pages["two insurers"]
    assert all(x in pages["two plans"].lower() for x in (paid, left) if x) and "not on file" not in pages["two plans"]
    for w in got.values():
        selfcheck.self_audit(w.store.conn, today=TODAY, force=True)
        assert not w.store.conn.execute("SELECT COUNT(*) FROM selfcheck_audit_items WHERE list = 'gap' AND key LIKE ?", (f"%{CODE}%",)).fetchone()[0]


@pytest.mark.parametrize("name", ("OA-18", "CO-16 MA04"))
def test_ema_still_shows_the_share_open(tmp_path, name):
    """The real shape: EMA holds the patient's part open under the insurer, so its balance proves nothing either way. The remittances do."""
    why, remark = REASONS[name]

    def tell(w, other):
        ema_reports.ensure_schema(w.store.conn)
        primary, second = "Humana" if other is HUMANA else F.PAYERS["bcbs"], F.PAYERS["bcbs"]
        both = dict(primary=primary, secondary=second)
        w.remit(_answer(paid=DEDUCTIBLE, codes=ONE, ctl="PQ1"), "20260402", *other)
        rows = [charge(LINK, CODE, 210.0, status="Payment Pending", **both, **OF), pay(LINK, f"TRACE{w.n:09d}", 0, CODE, posted=dt.date(2026, 4, 4), payer=primary, **both, **OF),
                adj(LINK, "CO-45", 80.0, CODE, posted=dt.date(2026, 4, 4), contractual=True, payer=primary, **OF)]
        w.remit(_second(paid=PART, **FORWARDED), "20260410")
        rows += [pay(LINK, f"TRACE{w.n:09d}", 40.0, CODE, posted=dt.date(2026, 4, 12), payer=second, **both, **OF)]
        w.remit(_second(why, remark), "20260505")
        rows += [pay(LINK, f"TRACE{w.n:09d}", 0, CODE, posted=dt.date(2026, 5, 7), payer=second, **both, **OF)]
        load(w.store, ema_ledger.Ledger.open(str(w.tmp / "ema_ledger.sqlite")), w.tmp, [*rows, later(posted=dt.date(2026, 6, 15))],
             [_ar(CODE, 90.0, coverage="Secondary", status="Payment Pending", **both),
              F.ar_row(aging=dt.date(2026, 6, 14), patient=2, svc=dt.date(2026, 3, 2), claim=F.claim_id(5), link=F.link_no(5))])
    told = _states(_twice(tmp_path, "file", tell))
    assert told["two plans"] == told["two insurers"] and [x[1] for x in told["two plans"]] == ["done"]


GREW = {
    "it takes its answer back and leaves more": lambda w, other: w.remit(_reversed(FIRST) + _answer(paid=DEDUCTIBLE, codes=ONE, ctl="PQ1"), "20260420", *other),
    "it answers again and leaves more": lambda w, other: w.remit(_answer(paid=DEDUCTIBLE, codes=ONE, ctl="PQ1"), "20260420", *other),
}


@pytest.mark.parametrize("since", list(GREW))
@pytest.mark.parametrize("name", ("OA-18", "CO-16 MA04", "CO-29"))
def test_what_was_paid_of_a_smaller_share_does_not_answer_the_larger_one(tmp_path, name, since, kind):
    """The second payer paid $10.00 of the $26.00 it was asked for. The first one then left $130.00, and the claim with that answer was refused."""
    why, remark = REASONS[name]
    got = _twice(tmp_path, kind, lambda w, other: (w.remit(_answer(paid=FIRST, codes=ONE, ctl="PQ1"), "20260402", *other), w.remit(_second(paid=LITTLE, **FORWARDED), "20260410"),
                                                   GREW[since](w, other), w.remit(_second(why, remark), "20260505")))
    told, pages = _states(got), _pages(got)
    assert told["two plans"] == told["two insurers"] and [x[1:3] for x in told["two plans"]] == [("work_now", 12000)]
    assert pages["two plans"] == pages["two insurers"]
    if name == "OA-18":
        assert "first left $26.00 on Apr 2, 2026" in pages["two plans"] and "the $10.00 Anthem / BCBS paid on Apr 10, 2026 answered the first of the two" in pages["two plans"]
        assert "$10.00 Anthem / BCBS paid on Apr 10, 2026 was for that" in pages["two plans"] and "to find the first payment" not in pages["two plans"]


def test_the_same_share_again_stays_answered(tmp_path, kind):
    got = _states(_twice(tmp_path, kind, lambda w, other: (
        w.remit(_answer(paid=DEDUCTIBLE, codes=ONE, ctl="PQ1"), "20260402", *other), w.remit(_second(paid=PART, **FORWARDED), "20260410"),
        w.remit(_answer(paid=DEDUCTIBLE, codes=ONE, ctl="PQ1"), "20260420", *other), w.remit(_second("CO*16", "MA04"), "20260505"))))
    assert got["two plans"] == got["two insurers"] and [x[1] for x in got["two plans"]] == ["done"]


BACK = {"withheld": lambda w, answer: _withheld(w, "20260420", answer[CODE][0], PCN), "reversed": lambda w, answer: w.remit(_reversed(answer, ctl="PW1"), "20260420")}


@pytest.mark.parametrize("name", ("OA-18", "CO-16 MA04"))
@pytest.mark.parametrize("back", list(BACK))
def test_a_payer_that_takes_its_part_back_owes_that_part(tmp_path, back, name, kind):
    """It had left $90.00 of the $130.00 on the patient by its own answer: what it took back, $40.00, is what it can owe."""
    why, remark = REASONS[name]
    got = _twice(tmp_path, kind, lambda w, other: (w.remit(_answer(paid=DEDUCTIBLE, codes=ONE, ctl="PQ1"), "20260402", *other), w.remit(_second(paid=PART, **FORWARDED), "20260410"),
                                                   BACK[back](w, PART), w.remit(_second(why, remark), "20260505")))
    told = _states(got)
    assert told["two plans"] == told["two insurers"] and [x[1:3] for x in told["two plans"] if x[0] != "TAKEBACK"] == [("work_now", 4000)]


@pytest.mark.parametrize("back", list(BACK))
def test_a_part_it_paid_by_its_contract_and_took_back_is_all_it_owes(tmp_path, back, kind):
    """It paid $40.00 of the $130.00 and cut the rest by its contract. It took the $40.00 back and refused the claim."""
    cut = SAID["paid part, the rest cut by its contract"][0]
    told = _states(_twice(tmp_path, kind, lambda w, other: (w.remit(_answer(paid=DEDUCTIBLE, codes=ONE, ctl="PQ1"), "20260402", *other), w.remit(_second(paid=cut, **FORWARDED), "20260410"),
                                                            BACK[back](w, cut), w.remit(_second("CO*16", "MA04"), "20260505"))))
    assert told["two plans"] == told["two insurers"] and [x[1:3] for x in told["two plans"] if x[0] != "TAKEBACK"] == [("work_now", 4000)]


@pytest.mark.parametrize("taken_back", (False, True), ids=("stands", "taken back"))
@pytest.mark.parametrize("name", ("OA-18", "CO-16 MA04", "CO-29"))
def test_an_answer_that_crossed_with_a_larger_share_answered_the_smaller_one(tmp_path, name, taken_back, kind):
    """The first payer left $26.00, and a week later $130.00. The second payer's answer came two days after that and still speaks of the $26.00 (the other
    $184.00 is the first payer's part). The claim with the new answer was refused: $104.00 of the share has never been answered."""
    why, remark = REASONS[name]
    old = {CODE: ("26.00", "26.00", "CAS*OA*23*184.00~")}
    got = _twice(tmp_path, kind, lambda w, other: (
        w.remit(_answer(paid=FIRST, codes=ONE, ctl="PQ1"), "20260402", *other), w.remit(_answer(paid=DEDUCTIBLE, codes=ONE, ctl="PQ1"), "20260408", *other), w.remit(_second(paid=old, **FORWARDED), "20260410"),
        *([w.remit(_reversed(old, ctl="PW1"), "20260420")] if taken_back else []), w.remit(_second(why, remark), "20260505")))
    told = _states(got)
    assert told["two plans"] == told["two insurers"]
    assert [x[1:3] for x in told["two plans"] if x[0] != "TAKEBACK"] == [("work_now", 13000 if taken_back else 10400)]
    for w in got.values():
        selfcheck.self_audit(w.store.conn, today=TODAY, force=True)
        assert not w.store.conn.execute("SELECT COUNT(*) FROM selfcheck_audit_items WHERE list IN ('gap', 'wasted') AND key LIKE ?", (f"%{CODE}%",)).fetchone()[0]


@pytest.mark.parametrize("name", ("CO-16 MA04", "CO-29"))
def test_a_claim_refused_after_a_part_it_had_refused_stays_to_work(tmp_path, name, kind):
    """The same with no refusal before that answer: the $90.00 it refused is still open, so this refusal is of no second copy."""
    why, remark = REASONS[name]
    part = {CODE: ("40.00", "130.00", "CAS*OA*23*80.00~CAS*CO*16*90.00~")}
    got = _states(_twice(tmp_path, kind, lambda w, other: (w.remit(_answer(paid=DEDUCTIBLE, codes=ONE, ctl="PQ1"), "20260402", *other), w.remit(_second(paid=part, **FORWARDED), "20260410"),
                                                           w.remit(_second(why, remark), "20260505"))))
    assert got["two plans"] == got["two insurers"] and [x[1:3] for x in got["two plans"]] == [("work_now", 9000)]


def test_a_part_it_refused_for_a_reason_of_its_own_is_no_whole_answer(tmp_path, kind):
    """It paid $40.00 and refused the other $90.00 for a missing paper: that rest is still to work, whatever it says of the copy."""
    part = {CODE: ("40.00", "130.00", "CAS*OA*23*80.00~CAS*CO*16*90.00~")}
    got = _states(_twice(tmp_path, kind, lambda w, other: (
        w.remit(_answer(paid=DEDUCTIBLE, codes=ONE, ctl="PQ1"), "20260402", *other), w.remit(_second("CO*16", "MA04", **FORWARDED), "20260406"),
        w.remit(_second(paid=part, **FORWARDED), "20260410"), w.remit(_second("OA*18"), "20260505"))))
    assert got["two plans"] == got["two insurers"] and any(x[1] == "work_now" for x in got["two plans"])


@pytest.mark.parametrize("name", ("OA-18", "CO-16 MA04", "CO-29"))
def test_an_answer_it_took_back_answers_nothing_though_it_paid_nothing(tmp_path, name, kind):
    """It had put the whole share on the patient, reversed that answer, and refused the claim: the share is open again."""
    why, remark = REASONS[name]
    answer = SAID["all of it on the patient"][0]
    got = _states(_twice(tmp_path, kind, lambda w, other: (
        w.remit(_answer(paid=DEDUCTIBLE, codes=ONE, ctl="PQ1"), "20260402", *other), w.remit(_second(paid=answer, **FORWARDED), "20260410"),
        w.remit(_reversed(answer, ctl="PW1"), "20260420"), w.remit(_second(why, remark), "20260505"))))
    assert got["two plans"] == got["two insurers"] and [x[1:3] for x in got["two plans"]] == [("work_now", 13000)]


@pytest.mark.parametrize("name", ("OA-18", "CO-16 MA04"))
def test_what_it_took_back_of_a_smaller_share_is_no_limit_to_the_larger_one(tmp_path, name, kind):
    """It paid $10.00 of a share of $26.00 and took it back. The first payer has left $130.00 since: that is what it can owe, not the $10.00."""
    why, remark = REASONS[name]
    got = _states(_twice(tmp_path, kind, lambda w, other: (
        w.remit(_answer(paid=FIRST, codes=ONE, ctl="PQ1"), "20260402", *other), w.remit(_second(paid=LITTLE, **FORWARDED), "20260410"), w.remit(_reversed(LITTLE, ctl="PW1"), "20260414"),
        w.remit(_answer(paid=DEDUCTIBLE, codes=ONE, ctl="PQ1"), "20260420", *other), w.remit(_second(why, remark), "20260505"))))
    assert got["two plans"] == got["two insurers"] and [x[1:3] for x in got["two plans"] if x[0] != "TAKEBACK"] == [("work_now", 13000)]


def test_a_payment_taken_back_and_made_again_counts_once(tmp_path, kind):
    pages = _pages(_twice(tmp_path, kind, lambda w, other: (
        w.remit(_answer(paid=DEDUCTIBLE, codes=ONE, ctl="PQ1"), "20260402", *other), w.remit(_second(paid=PART, **FORWARDED), "20260410"),
        w.remit(_reversed(PART, ctl="PW1"), "20260420"), w.remit(_second(paid=PART, pcn=PCN, ctl="PW3"), "20260424"), w.remit(_second("CO*16", "MA04"), "20260505"))))
    assert pages["two plans"] == pages["two insurers"] and "paid $40.00" in pages["two plans"] and "$80.00" not in pages["two plans"]


@pytest.mark.parametrize("answer", list(SAID))
def test_an_answer_that_came_after_the_refusal_is_no_earlier_one(tmp_path, answer, kind):
    """It refused the practice's claim and then answered the share: that settles the refusal, which was of no second copy."""
    got = _twice(tmp_path, kind, lambda w, other: (w.remit(_answer(paid=DEDUCTIBLE, codes=ONE, ctl="PQ1"), "20260402", *other), w.remit(_second("CO*16", "MA04"), "20260410"),
                                                   w.remit(_second(paid=SAID[answer][0], **FORWARDED), "20260505")))
    told, pages = _states(got), _pages(got)
    assert told["two plans"] == told["two insurers"] and [x[1] for x in told["two plans"]] == ["done"]
    assert "copy" not in pages["two plans"] and "answered before" not in pages["two plans"].lower()


@pytest.mark.parametrize("name", ("OA-18", "CO-16 MA04", "CO-29"))
def test_another_payers_answer_is_not_the_one_that_refused_the_claim(tmp_path, name, kind):
    """A supplement put the share on the patient. The plan asked next refused the claim: it has never answered the share."""
    why, remark = REASONS[name]
    got = _states(_twice(tmp_path, kind, lambda w, other: (
        w.remit(_answer(paid=DEDUCTIBLE, codes=ONE, ctl="PQ1"), "20260402", *other),
        w.remit(_second(paid=SAID["all of it on the patient"][0], pcn=PCN, ctl="PT1"), "20260410", "TESTCARE LIFE", "TLIFE"), w.remit(_second(why, remark), "20260505"))))
    assert got["two plans"] == got["two insurers"] and [x[1:3] for x in got["two plans"]] == [("work_now", 13000)]


@pytest.mark.parametrize("first", (dt.date(2026, 4, 4), dt.date(2026, 4, 11)), ids=("posted before it", "posted after it"))
def test_the_first_payers_remittance_is_not_on_file(tmp_path, first):
    """EMA alone shows what the first payer paid, by a paper check, and the day is that of its posting. The second payer's answer dealt with that share, also
    where the posting came a day after it."""
    def tell(w):
        ema_reports.ensure_schema(w.store.conn)
        both = dict(primary="Humana", secondary=F.PAYERS["bcbs"])
        w.remit(_second(paid=PART, **FORWARDED), "20260410")
        rows = [charge(LINK, CODE, 210.0, status="Payment Pending", **both, **OF), pay(LINK, F.check_no(77), 10.0, CODE, posted=first, payer="Humana", **both, **OF),
                adj(LINK, "CO-45", 80.0, CODE, posted=first, contractual=True, payer="Humana", **OF),
                pay(LINK, f"TRACE{w.n:09d}", 40.0, CODE, posted=dt.date(2026, 4, 12), payer=F.PAYERS["bcbs"], **both, **OF)]
        w.remit(_second("CO*16", "MA04"), "20260505")
        load(w.store, ema_ledger.Ledger.open(str(w.tmp / "ema_ledger.sqlite")), w.tmp, [*rows, later(posted=dt.date(2026, 6, 15))],
             [_ar(CODE, 80.0, coverage="Secondary", status="Payment Pending", **both),
              F.ar_row(aging=dt.date(2026, 6, 14), patient=2, svc=dt.date(2026, 3, 2), claim=F.claim_id(5), link=F.link_no(5))])
    w = _world(tmp_path / "world", "file")
    tell(w)
    w.run("r1", TODAY)
    f, = _mine(w)
    assert f["work_state"] == "done" and "it paid $40.00 and left $90.00 on the patient" in f["state_basis"], f["state_basis"]


@pytest.mark.parametrize("before", (None, "00661"), ids=("one id", "its id changed"))
@pytest.mark.parametrize("ctl", ("PQ1", "PQ2"))
@pytest.mark.parametrize("name", ("OA-18", "CO-16 MA04"))
def test_a_line_the_first_payer_answered_twice_is_one_line(tmp_path, name, ctl, before, kind):
    """The first payer paid $104.00 and left $26.00, then answered the same line again and left $120.00, with no reversal on file. The share is what its
    newest answer leaves, never half of the two added up: whatever number it gives the claim then, and whatever id its remittances carried before."""
    why, remark = REASONS[name]
    again = {CODE: ("10.00", "130.00", "CAS*PR*3*120.00~CAS*CO*45*80.00~")}
    under = lambda other: ((other or ("ANTHEM",))[0], before) if before else other        # noqa: E731
    got = _twice(tmp_path, kind, lambda w, other: (w.remit(_answer(paid=FIRST, codes=ONE, ctl="PQ1"), "20260402", *under(other)), w.remit(_answer(paid=again, codes=ONE, ctl=ctl), "20260420", *other),
                                                   w.remit(_second(why, remark), "20260505")))
    told, pages = _states(got), _pages(got)
    assert told["two plans"] == told["two insurers"] and [x[1:3] for x in told["two plans"]] == [("work_now", 12000)]
    assert "2 units" not in pages["two plans"] and "$146" not in pages["two plans"]


LESIONS = {      # the practice's line numbers in the first payer's two answers, the payer's claim number of the second one (or of both), its modifier -> open
    "two lines of the claim": (("LN0011", "LN0012"), "PQ2", "", True), "two lines, one claim of the payer's": (("LN0011", "LN0012"), "PQ1", "", True),
    "one line answered again under a new number": (("LN0011", "LN0011"), "PQ2", "", False), "one line, one number": (("LN0011", "LN0011"), "PQ1", "", False),
    "one line, a modifier the payer added": (("LN0011", "LN0011"), "PQ2", ":51", False),
    "no line numbers, one line answered again": (("", ""), "PQ2", "", False), "no line numbers, one claim processed again": (("", ""), "PQ1", "", False),
    "no line numbers, the second one apart": (("", ""), "PQ2", ":59", True), "one of them has a line number": (("LN0011", ""), "PQ2", "", False),
    "a place on each claim is no number of the line": (("1", "1"), "PQ2", ":59", True), "nor is a word": (("UNKNOWN", "UNKNOWN"), "PQ2", ":59", True),
    "places that differ": (("1", "2"), "PQ1", "", False),
    "no line numbers, a later version of the payer's claim": (("", ""), "PQ1000001A01 PQ1000001A02", ":59", False), "no line numbers, a claim with no number": (("", ""), "", ":59", False)}


@pytest.mark.parametrize("story", LESIONS)
@pytest.mark.parametrize("name", ("CO-16 MA04", "CO-29"))
def test_two_lesions_answered_one_after_the_other_leave_two_shares(tmp_path, name, story, kind):
    """The first payer paid one lesion and left $26.00, and on a later remittance the second one and left $26.00 more. The second payer paid $26.00 and
    refused the claim with the second lesion: that share is open. Where the two answers are of one line, it has been paid."""
    why, remark = REASONS[name]
    numbers, ctl, mod, still = LESIONS[story]
    before, ctl = ctl.split() if " " in ctl else ("PQ1", ctl)
    said = lambda n, m="": {CODE + m: ("104.00", "130.00", "CAS*PR*2*26.00~CAS*CO*45*80.00~" + (f"REF*6R*{n}~" if n else ""))}      # noqa: E731
    apart = ((CODE + mod, ONE[0][1]),)
    got = _twice(tmp_path, kind, lambda w, other: (
        w.remit(_answer(paid=said(numbers[0]), codes=ONE, ctl=before), "20260402", *other), w.remit(_second(paid={CODE: ("26.00", "130.00", "CAS*OA*23*104.00~CAS*CO*45*80.00~")}, **FORWARDED), "20260410"),
        w.remit(_answer(paid=said(numbers[1], mod), codes=apart, ctl=ctl), "20260420", *other), w.remit(_second(why, remark), "20260505")))
    told = _states(got)
    assert told["two plans"] == told["two insurers"]
    assert [x[1:3] for x in told["two plans"] if x[1] != "done"] == [("work_now", 2600)] * still, told


@pytest.mark.parametrize("again", (True, False), ids=("and refuses that claim again", "and says no more of it"))
@pytest.mark.parametrize("name", ("CO-16 MA04", "CO-22", "CO-29"))
def test_a_first_payer_that_takes_an_old_refusal_back_leaves_its_later_answer(tmp_path, name, again, kind):
    """The first payer refused the claim for a missing paper, then put the visit on the deductible on the practice's new claim, and weeks later took the old
    refusal back. That reversal is of the refusal it turns round, never of the later answer, though both are of the same charge and paid nothing: the share
    of $130.00 stands, and the second payer's refusal of it is the work."""
    why, remark = REASONS[name]
    refused, new = {CODE: ("0.00", "0.00", "CAS*CO*252*210.00~")}, "CB0000900C031"
    got = _twice(tmp_path, kind, lambda w, other: (
        w.remit(_answer(paid=refused, codes=ONE, ctl="PQ1", status="4"), "20260402", *other), w.remit(_answer(paid=DEDUCTIBLE, codes=ONE, ctl="PQ2", pcn=new), "20260410", *other),
        w.remit(_second("CO*16", "MA04"), "20260418"), w.remit(_reversed(refused, ctl="PQ1") + (_answer("CO*226", "N706", codes=ONE, ctl="PQ1", status="4") if again else []), "20260424", *other),
        w.remit(_second(why, remark), "20260505")))
    told = _states(got)
    assert told["two plans"] == told["two insurers"]
    assert [x[1:3] for x in told["two plans"] if x[1] == "work_now"] == [("work_now", 13000)], told
