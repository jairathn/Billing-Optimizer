"""
A refusal fixed by a corrected claim or a Medicare reopening is due by the day the right to appeal ends, where that day comes first.

The third comparison of the pages with the hand read of every claim (25 Dec 2026): 20 items stood in the list under a last day up to a year
after the right to appeal was lost, nearly all Medicare's. Medicare takes a reopening for a year and an appeal for 120 days, and asking for the
reopening does not hold the appeal: a request made in the ninth month and refused leaves nothing, for a refusal to reopen cannot be appealed.
The same goes for a plan that takes a corrected claim for a year and a dispute for 90 days. So the list's day is the appeal's while it is
ahead, the later day stays the payer's own limit, and past the appeal's day the item is due by the correction's own.

Three kinds of claim keep the day they had: one Medicare returned as unprocessable (MA130: there is no appeal to lose), one at a payer that
takes no appeal of an ordinary refusal, and one whose correction ends first anyway.

Every claim, patient, payer and amount here is invented. Each test runs detection on the server's store file and on the compact in-memory
store the serverless cycle builds.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import actions, answer_steps, ema_only, second_payer, states, story
from tests.review3.r3helpers import clm, sv
from tests.test_expected_amounts import World, usual, who

KINDS = ["file", "compact"]
MEDICARE = ({"payer": "KY MEDICARE", "payer_id": "MCRKY"}, "MB")
PLAN = ({"payer": "ANTHEM KENTUCKY MEDICAID TEST", "payer_id": "AKMTS"}, "MC")       # a corrected claim within a year of the service, 90 days to dispute
STATE = ({"payer": "KENTUCKY MEDICAID TEST", "payer_id": "KYMCD"}, "MC")             # takes no appeal of an ordinary refusal
VISIT = "CB0000901C017"
DOS, ANSWERED = "20260302", "20260406"


def after(n: int) -> str:
    """n days after the remittance that refused the visit."""
    return (dt.date(2026, 4, 6) + dt.timedelta(days=n)).isoformat()


def _refused(w: World, payer: tuple, cas: str, *, mods: str = "57", moa: str = "") -> None:
    """The payer's usual prices; then a Mohs stage paid and the visit of its day, billed with 57, refused."""
    who_, cfi = payer
    w.remit(usual("99215", "260.00", "150.00", 100, dos="20260202", payer_cfi=cfi) + usual("17311", "650.00", "500.00", 200, dos="20260202", payer_cfi=cfi),
            "20260216", **who_)
    lines = sv("17311", "650.00", "500.00", 1, "CAS*CO*45*150.00~", DOS, allowed="500.00") + sv("99215", "260.00", "0.00", 1, cas, DOS, mods=mods)
    one = clm(VISIT, "1", "910.00", "500.00", lines, who=who(900), payer_ctl="UH900A", dos=DOS).replace("*0.00*12*", f"*0.00*{cfi}*", 1)
    w.remit([one.replace("~SVC*", f"~MOA***{moa}~SVC*", 1) if moa else one], ANSWERED, **who_)


def _item(w: World) -> dict:
    # (a newer answer's own item that waits under the one a person works: tests/test_answered_while_worked.py)
    got = w.rows("patient_control_number=? AND procedure_code='99215' AND state_rule != 'listed_under'", VISIT)
    assert len(got) == 1, [(r["signal"], r["carc"]) for r in w.rows("patient_control_number=?", VISIT)]
    return got[0]


@pytest.mark.parametrize("kind", KINDS)
def test_a_reopening_is_due_by_the_appeals_day_while_the_appeal_is_open(tmp_path, kind):
    w = World(tmp_path, kind)
    _refused(w, MEDICARE, "CAS*CO*97*260.00~")
    w.run(today=after(60))
    f = _item(w)
    assert (f["signal"], f["actionable"], f["work_state"]) == ("EM_BUNDLED_MOD57_MINOR", "correct_and_resubmit", "work_now"), f["state_basis"]
    assert (f["appeal_deadline"], f["legal_deadline"], f["closes_on"]) == (after(125), after(365), after(365))
    assert "The reopening this item asks for first can go until " + after(365) + " and does not stop that clock" in f["deadline_basis"], f["deadline_basis"]
    # the list, the page and every later request say one thing: 65 days are left, not a year
    page = story.next_step(w.store.conn, f["finding_id"], today=after(60))
    assert page["deadline"] == states.last_day(f["appeal_deadline"], f["legal_deadline"], after(60), f["closes_on"]) == after(125), page
    assert "if it refuses, the appeal has to go in by Aug 9, 2026" in " ".join(page["steps"]), page["steps"]
    assert {(x["process"], x["date"]) for x in states.windows(f)} >= {("reopening", after(365))}, states.windows(f)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_past_the_appeals_day_the_same_item_is_due_by_the_reopenings_own(tmp_path, kind):
    """The day the appeal ends it is still due that day; the day after, the reopening's year is what is left, and the item stays open."""
    w = World(tmp_path, kind)
    _refused(w, MEDICARE, "CAS*CO*97*260.00~")
    w.run(today=after(125))
    assert _item(w)["appeal_deadline"] == after(125)
    w.run(run_id="r2", today=after(126))
    f = _item(w)
    assert (f["appeal_deadline"], f["legal_deadline"], f["work_state"], f["state_rule"]) == (after(365), None, "work_now", "open"), f["state_basis"]
    page = story.next_step(w.store.conn, f["finding_id"], today=after(126))
    assert page["deadline"] == after(365) and "Do not wait" not in " ".join(page["steps"]), page
    w.run(run_id="r3", today=after(366))
    assert _item(w)["work_state"] == "expired"
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_plans_corrected_claim_is_due_by_its_shorter_dispute_too(tmp_path, kind):
    w = World(tmp_path, kind)
    _refused(w, PLAN, "CAS*CO*16*260.00~LQ*HE*N822~")
    w.run(today=after(60))
    f = _item(w)
    assert (f["signal"], f["actionable"]) == ("DENIED_MISSING_MODIFIER", "correct_and_resubmit")
    first, own = f["appeal_deadline"], f["legal_deadline"]
    assert after(60) < first < after(125) and own == "2027-03-02", (first, own)          # (a year from the service of Mar 2, 2026)
    assert "The corrected claim this item asks for first can go until 2027-03-02 and does not stop that clock" in f["deadline_basis"], f["deadline_basis"]
    page = story.next_step(w.store.conn, f["finding_id"], today=after(60))
    assert page["route"] == "corrected" and page["deadline"] == first, page
    # and the correction every step is written from: when to send it by, its own last day, and what is lost by waiting
    cor = answer_steps.correction(f, None, after(60))
    assert (cor["way"], cor["until"], cor["own_until"]) == ("corrected", first, own), cor
    assert "limit for it is Mar 2, 2027. Do not wait for it: if Anthem / BCBS Medicaid refuses, the dispute has to go in by Jul 5, 2026." in cor["steps"][0], cor
    w.run(run_id="r2", today=(dt.date.fromisoformat(first) + dt.timedelta(days=1)).isoformat())
    f = _item(w)
    assert (f["appeal_deadline"], f["work_state"]) == (own, "work_now"), (f["appeal_deadline"], f["state_basis"])
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("payer, cas, moa", [(MEDICARE, "CAS*CO*16*260.00~LQ*HE*N822~", "MA130"), (STATE, "CAS*CO*16*260.00~LQ*HE*N822~", "")],
                         ids=["returned as unprocessable", "a payer that takes no appeal"])
def test_a_claim_with_no_appeal_to_lose_keeps_its_own_day(tmp_path, kind, payer, cas, moa):
    w = World(tmp_path, kind)
    _refused(w, payer, cas, moa=moa)
    # on both sides of the 30 days Kentucky Medicaid gives to dispute what it does hear (a takeback)
    for n in (20, 60):
        w.run(run_id=f"r{n}", today=after(n))
        f = _item(w)
        assert f["actionable"] == "correct_and_resubmit" and f["appeal_deadline"] == "2027-03-02", (n, f["appeal_deadline"], f["deadline_basis"])
        assert "does not stop that clock" not in (f["deadline_basis"] or ""), f["deadline_basis"]
        page = story.next_step(w.store.conn, f["finding_id"], today=after(n))
        assert page["deadline"] == "2027-03-02", (n, page)
    w.store.close()


# ------------------------------------------------------------------------------------------ an answer to the practice's own request
AETNA = ({"payer": "AETNA", "payer_id": "60054"}, "12")


@pytest.mark.parametrize("kind", KINDS)
def test_a_payers_shorter_second_level_is_the_lists_day_too(tmp_path, kind):
    """Aetna gives 180 days to dispute its answer, and 60 to appeal what it said to that dispute. The page named the 60 days and the list the 180
    (three claims of 25 Dec 2026, one with 3 days left beside "in 123 days")."""
    w = World(tmp_path, kind)
    _refused(w, AETNA, "CAS*CO*97*260.00~", mods="25")
    w.run(today=after(20))
    f = _item(w)
    first = f["appeal_deadline"]
    assert first == after(180) and f["work_state"] == "work_now", (first, f["state_basis"])
    actions.apply(w.store.conn, {"kind": "status", "finding_id": f["finding_id"], "status": "appealed", "actor": "Biller", "at": after(21) + "T15:00:00"})
    again = clm(VISIT, "1", "260.00", "0.00", sv("99215", "260.00", "0.00", 1, "CAS*CO*97*260.00~", DOS, mods="25"), who=who(900), payer_ctl="UH900B", dos=DOS)
    w.remit([again], after(50).replace("-", ""), **AETNA[0])
    for run, n, due, legal in (("r2", 60, after(110), first), ("r3", 61, after(110), first), ("r4", 111, first, None)):
        w.run(run_id=run, today=after(n))
        f = _item(w)
        assert (f["work_state"], f["state_rule"]) == ("work_now", "work_answered"), (n, f["state_rule"], f["state_basis"])
        assert (f["appeal_deadline"], f["legal_deadline"]) == (due, legal), (n, f["deadline_basis"])
        assert ("its second level" in f["deadline_basis"]) == (n < 111), f["deadline_basis"]
        page = story.next_step(w.store.conn, f["finding_id"], today=after(n))
        assert page["deadline"] == (due if n < 111 else page["deadline"]) and page["deadline"] >= due, (n, page)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("payer, mods, page, window", [
    (AETNA, "", "2026-05-31", "2026-11-22"),        # a corrected claim: the usual 90 days from the visit
    (AETNA, "25", "2026-10-03", "2026-11-22"),      # the modifier was on it both times: a dispute, counted from the first answer
    (MEDICARE, "25", "2026-08-09", "2026-09-28"),   # refused the same way both times: the appeal counts from the first answer
    (PLAN, "25", "2026-07-05", "2027-03-02")], ids=["Aetna", "Aetna with the modifier on it", "Medicare", "a Medicaid plan"])
def test_an_answer_to_the_practices_own_request_is_due_by_its_own_steps_day(tmp_path, kind, payer, mods, page, window):
    """25 Dec 2026: six pages named the last day of the payer's window beside a step whose own day came 3 to 49 days earlier."""
    w = World(tmp_path, kind)
    cas = "CAS*CO*16*260.00~LQ*HE*N822~"
    _refused(w, payer, cas, mods=mods)
    w.run(today=after(20))
    fid = _item(w)["finding_id"]
    actions.apply(w.store.conn, {"kind": "status", "finding_id": fid, "status": "appealed", "actor": "Biller", "at": after(21) + "T15:00:00"})
    again = clm(VISIT, "1", "260.00", "0.00", sv("99215", "260.00", "0.00", 1, cas, DOS, mods=mods), who=who(900), payer_ctl="UH900B", dos=DOS)
    w.remit([again.replace("*0.00*12*", f"*0.00*{payer[1]}*", 1)], after(50).replace("-", ""), **payer[0])
    w.run(run_id="r2", today=after(52))
    f = _item(w)
    assert (f["finding_id"], f["state_rule"]) == (fid, "work_answered"), f["state_basis"]
    st = states.state_of(w.store.conn, dict(f), today=after(52))
    got = story.next_step(w.store.conn, fid, today=after(52))
    assert (st["answer_window"]["date"], got["deadline"]) == (window, page), (st["answer_window"], got)
    if payer is AETNA:
        assert ("dispute the denial with the note by Oct 3, 2026" in got["action"]) == bool(mods), got["action"]
    w.store.close()


# ---------------------------------------------------------------------------------- the functions the pages' words are written from
def _small(**kw) -> dict:
    """One refused visit of Mar 2, 2026, answered on Mar 20, as the pages' functions read an item. By default a plan with 60 days to dispute,
    whose limit for a corrected claim is only in the agreement."""
    return dict({"finding_id": "f" * 24, "signal": "DENIED_CODING", "category": "denial", "status": "open", "line_key": "x:1", "service_date": "2026-03-02",
                 "payment_date": "2026-03-20", "payer_group": "WellCare / Ambetter (Centene)", "payer_kind": "medicare_advantage", "procedure_code": "99215",
                 "carc": "11", "carc_group": "CO", "actionable": "correct_and_resubmit", "appeal_deadline": None, "legal_deadline": None, "evidence": "{}"}, **kw)


COMMERCIAL = {"payer_group": "Aetna", "payer_kind": "commercial"}


def test_a_correction_whose_limit_is_only_in_the_agreement_never_outlasts_the_dispute():
    cor = answer_steps.correction(_small(), None, "2026-04-01")
    assert (cor["way"], cor["until"], cor["own_until"]) == ("corrected", "2026-05-24", "2026-05-31"), cor
    # (it said "Past it: dispute the denial with the correction instead, by May 24": a week after that day was gone)
    assert "end on May 31, 2026. Do not wait for it: if WellCare / Ambetter (Centene) refuses, the dispute has to go in by May 24, 2026." in cor["steps"][0], cor
    assert "Past it" not in cor["steps"][0] + cor["limit"], cor
    # a dispute that runs longer: the usual 90 days first, then the dispute
    cor = answer_steps.correction(_small(**COMMERCIAL), None, "2026-04-01")
    assert (cor["until"], cor["own_until"]) == ("2026-05-31", "2026-05-31") and "Past it: dispute the denial with the correction instead, by Sep 16, 2026." in cor["limit"], cor
    # past the usual 90 days, a corrected claim is asked about first, and the dispute goes in all the same
    cor = answer_steps.correction(_small(**COMMERCIAL), None, "2026-06-10")
    assert (cor["way"], cor["until"]) == ("check", "2026-09-16"), cor
    assert cor["steps"][0].endswith("File the dispute by Sep 16, 2026 all the same, unless the corrected claim is paid before then."), cor


def test_a_refusal_only_ema_shows_is_due_by_the_items_own_days():
    """EMA posts an answer some days after the payer gave it: the item counts that delay back, and so does every step written from it, whichever
    way the refusal is read (as EMA holds it, or as the remittance's refusal it would be)."""
    f = _small(signal="EMA_DENIED", carc="16", appeal_deadline="2026-09-01", legal_deadline="2026-09-10", **COMMERCIAL)
    as_line = ema_only.as_answered(f)
    assert as_line["signal"] != "EMA_DENIED" and as_line["actionable"] == "correct_and_resubmit"
    for x in (f, as_line):
        assert answer_steps.dispute_day(x, None, "2026-04-01") == "2026-09-01"          # the safe day
        assert answer_steps.dispute_day(x, None, "2026-09-05") == "2026-09-10"          # past it, the payer's own last day (never Sep 16)
    # an item of a remittance has no such delay
    assert answer_steps.dispute_day(_small(carc="16", legal_deadline="2026-09-10", **COMMERCIAL), None, "2026-09-05") == "2026-09-16"


@pytest.mark.parametrize("payer, until, why", [
    ({"payer_group": "Medicare KY (CGS J15)", "payer_kind": "medicare"}, "2026-07-23", "the last day to appeal: the reopening asked for first does not hold it"),
    ({"payer_group": "Anthem Medicare Advantage"}, "2026-07-18", "the last day to dispute the answer: the corrected claim asked for first does not hold it"),
    (COMMERCIAL, "2026-05-31", None)], ids=["a reopening", "a corrected claim", "the correction ends first"])
def test_the_page_says_why_its_day_is_the_appeals(payer, until, why):
    step = answer_steps.own(_small(**payer), None, "2026-04-01")
    assert (step["until"], step["basis"]) == (until, why), step


def test_an_add_on_sent_again_is_due_by_its_corrected_claim():
    """Its main code was paid on another claim of the day, so the two have to stand on one: that claim's own limit is the day, not the dispute's."""
    f = _small(procedure_code="11103", carc="16", rarc="MA66", claim_key="x", **COMMERCIAL)
    paid = {"claim_key": "y", "line_key": "y:1", "status": "1", "svc": "2026-03-02", "code": "11102", "date": "2026-03-20", "paid": 9000, "payer": "AETNA",
            "payer_id": "60054", "cfi": "12", "adj": []}
    fx = {"item": f, "r835": {"rows": [paid], "bill_rows": [], "day_rows": [], "plb": []}, "ema": {}, "ar": {}, "s837": {}, "exports": {}}
    step = answer_steps.own(f, fx, "2026-04-01")
    assert step["do"].startswith("Ask Aetna to work the add-on 11103 again") and step["until"] == "2026-05-31", step


def test_a_first_payers_later_answer_is_no_earlier_one():
    """What the second insurer holds is an answer from before the one that stands."""
    sent = {"crossover": "TEST MEDIGAP LIFE", "line_key": "y:1", "status": "1", "svc": "2026-03-02", "code": "99215", "payer": "KY MEDICARE", "payer_id": "MCRKY",
            "cfi": "MB", "adj": [("PR", "2", 3600)]}
    f = _small(payer_group="Medicare KY (CGS J15)", payer_kind="medicare")
    at = {d: second_payer.sent_before({"item": f, "r835": {"rows": [dict(sent, date=d)]}}) for d in ("2026-03-10", "2026-03-20", "2026-04-20")}
    assert at == {"2026-03-10": {"on": "2026-03-10", "sent": "TEST MEDIGAP LIFE", "left": 3600}, "2026-03-20": None, "2026-04-20": None}, at
