"""
A visit for a problem that an insurer took for a routine exam goes out again with the problem's diagnosis first, for as long as the insurer takes it.

2 Jan 2027, on the practice's own files: Medicare Kentucky refused every one of 73 visits whose first diagnosis was counselling (PR-49). Of those the
staff sent again as a new claim with the problem first, every one was paid or allowed; of those left alone, hardly any. RemitWatch called half of the
last year's finished: EMA's posting rule had written the patient's share off, or the second insurer had followed Medicare's refusal.

- Neither of these settles it while the insurer still takes the claim again. A person's write-off, a payment and the patient's own payment do.
- The problem may stand behind the counselling code on the visit's own line, or only on the claim's other lines.
- How it goes again is read from the practice's record (what_worked): as a new claim where such claims were paid, else by a reopening.
- Once that day has passed, EMA's books decide as before.

Invented data only; on the server's store file and the compact image, on the site and the dashboard's copy.
"""
from __future__ import annotations

import sqlite3

import pytest

from remitwatch import answer_steps, flags, states, story, what_worked
from tests import ema_fixtures as F
from tests.test_detect_second_payer_more import _env, MED835, P, S, SEC, W, D, adj, charge, ema_claim, first_payer, late, pay  # noqa: F401
from tests.test_second_payer_read_by_hand import second_835

CLAIM, BEHIND, ROUTINE = F.claim_id(8), "L57.0", ("Z71.89", "Z08")
PR49 = [("PR", "49", 150)]
TODAY = "2026-07-10"


@pytest.fixture(params=["file", "compact"])
def w(request, tmp_path, monkeypatch, _env):  # noqa: F811
    x = W(request.param, tmp_path, monkeypatch)
    yield x
    x.close()


def dx(w, code: str, *listed: str) -> None:
    for k, c in enumerate(listed):
        w.conn.execute("INSERT INTO ema_rows (row_fingerprint, row_index, family, claim_id, service_date, cpt, icd10) VALUES (?,?,'charge_lines',?,?,?,?)",
                       (f"dx-{code}-{k}", k, CLAIM, S, code, c))


def off_the_line(how: str) -> list:
    """What EMA did with the patient's share: its posting rule wrote it off the day it posted the remittance, or a person did four weeks later: under
    the payer's reason, under another one, or off the patient's balance."""
    if how == "patient's balance":
        return [charge(F.link_no(8), amount=0, patient=2, primary=P["medicare"], secondary=SEC, posted=D(2026, 4, 20), pat_adj=150)]
    return [adj(F.link_no(8), "CO-45" if how == "other reason" else "PR-49", 150, patient=2, posted=D(2026, 3, 23) if how == "rule" else D(2026, 4, 20),
                payer=P["medicare"])]


def visit(w, monkeypatch, *, sent=(*ROUTINE, BEHIND), more=(), second=None, known=True, beside=()) -> dict:
    """Medicare's refusal on March 20 of a visit of March 2 billed for `sent` (`beside`: what the claim's wart removal was billed for); `more`: rows of
    EMA's report; `second`: what the second insurer said on April 10; `known`: the record of such visits sent again is on file."""
    first_payer(w, 8, payer=MED835, paid_on="2026-03-20", lines=[(S, "99213", 150, 0, PR49)], status="1")
    if second:
        second_835(w, 1, "2026-04-10", [(S, "99213", 150, 0, second)])
    w.load([*ema_claim(8, second=SEC, paid=0, co45=0, posted=D(2026, 3, 23), cpt="99213", primary=P["medicare"], payer=P["medicare"]), *more, late(D(2026, 7, 8))])
    dx(w, "99213", *sent)
    dx(w, "17110", *beside)
    w.conn.commit()
    ways = {"changes": {}, "diagnoses": [12, 12], "left": [52, 3]}
    monkeypatch.setattr(what_worked, "record", lambda det: {("Medicare (other)", "49", "visits"): ways} if known else {})
    w.run(TODAY)
    (f,) = [x for x in w.items("signal = 'DENIED_PLAN_EXCLUSION' AND COALESCE(stale, 0) = 0") if x["payer_group"].startswith("Medicare")]
    return f


def page(w, f: dict, today: str = TODAY) -> dict:
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    got = story.explain(w.conn, f["finding_id"], today=today)
    w.conn.row_factory = was
    return got


def stands(f: dict) -> tuple:
    return f["work_state"], f["state_rule"]


OPEN = ("work_now", "bill_patient_denial")
NEW = "put that diagnosis first and send it again as a new claim by Mar 2, 2027."
CONTRACT = [("CO", "96", 150)]


# ================================================================================================= nobody's decision, so it is still work
@pytest.mark.parametrize("more, second", [("rule", None), (None, CONTRACT), ("rule", CONTRACT)],
                         ids=["EMA's posting rule wrote it off", "the second insurer followed Medicare", "both"])
def test_neither_emas_posting_rule_nor_the_second_insurer_settles_it(w, monkeypatch, more, second):
    f = visit(w, monkeypatch, more=off_the_line(more) if more else (), second=second)
    assert stands(f) == OPEN, (f["state_rule"], f["state_basis"])
    got = page(w, f)
    step = got["next_step"]
    assert step["action"].startswith(f"Look at the order of the diagnoses on 99213 first: {MED835} took the visit as a routine exam"), step["action"]
    assert NEW in step["action"] and step["deadline"] == "2027-03-02", (step["action"], step["deadline"])
    assert step["steps"][:2] == [f"The claim lists Z71.89 first and {BEHIND} after it, and {MED835} went by the first one.",
                                 "Send a new claim, not a corrected one: Medicare takes no corrected claims. Change nothing on it that the note does not "
                                 "support."], step["steps"]
    # Medicare calls it a copy of the first one: a reopening changes that one, for a year from its answer
    assert any("It comes back as a duplicate (18): ask" in x and "for a reopening" in x and "until Mar 20, 2027." in x for x in step["steps"]), step["steps"]
    assert step["buttons"][0] == "mark_sent" and flags.BILL not in flags.keys_of(f), step["buttons"]
    assert f["closes_on"] == "2027-03-02", "the list's last day is the new claim's, as the page's"


@pytest.mark.parametrize("more, second, why", [("rule", None, "EMA has closed the line with nothing open"),
                                               (None, CONTRACT, "Cigna put it on the practice under its contract")],
                         ids=["EMA has closed the line", "the second insurer's contract"])
def test_a_visit_that_was_routine_then_leaves_no_bill_to_send(w, monkeypatch, more, second, why):
    f = visit(w, monkeypatch, more=off_the_line(more) if more else (), second=second)
    step = page(w, f)["next_step"]
    said = " ".join([step["action"], *step["steps"]])
    assert f"If the note says the visit was routine, let it go: {why}." in step["action"], step["action"]
    assert "ill the patient" not in said and "statement" not in said and "billed_patient" not in step["buttons"], said
    assert f"If it was routine, let it go: {why}" in f["state_basis"] and "bill the patient" not in f["state_basis"], f["state_basis"]
    back = "When you send it, reverse EMA's write-off of $150.00 so the line shows open until the payer answers."
    assert (back in step["steps"]) is (more == "rule"), step["steps"]


def test_an_open_line_still_says_when_the_patient_is_billed(w, monkeypatch):
    f = visit(w, monkeypatch)
    step = page(w, f)["next_step"]
    assert stands(f) == OPEN and NEW in step["action"], step["action"]
    assert "Bill the patient $150.00 only if the note says the visit was routine." in step["action"], step["action"]
    assert "billed_patient" in step["buttons"] and "If it was routine, bill the patient $150.00" in f["state_basis"], f["state_basis"]


def test_a_problem_named_only_on_the_claims_other_lines_counts(w, monkeypatch):
    f = visit(w, monkeypatch, sent=ROUTINE, beside=("B07.8",), more=off_the_line("rule"))
    step = page(w, f)["next_step"]
    assert stands(f) == OPEN and step["steps"][0] == (f"The visit's own line names Z71.89 and no problem; B07.8 stands only on the claim's other lines, and {MED835} "
                                                      "went by the visit's."), step["steps"]


def test_diagnoses_that_are_not_on_file_are_looked_up_where_the_record_says_why(w, monkeypatch):
    f = visit(w, monkeypatch, sent=(), more=off_the_line("rule"))
    step = page(w, f)["next_step"]
    assert stands(f) == OPEN and NEW in step["action"], (f["state_rule"], step["action"])
    assert not any("went by the" in x for x in step["steps"]), step["steps"]


# ======================================================================================================== what settles it all the same
@pytest.mark.parametrize("how, end", [("person", ("done", "patient_share_written_off")), ("other reason", ("accepted", "staff_writeoff")),
                                      ("patient's balance", ("done", "patient_share_written_off"))])
def test_a_persons_write_off_is_a_decision(w, monkeypatch, how, end):
    f = visit(w, monkeypatch, more=off_the_line(how))
    assert stands(f) == end, (f["state_rule"], f["state_basis"])


def test_a_write_off_made_before_the_second_insurer_answered_is_one_too(w, monkeypatch):
    """A person took the share off on April 5; the second insurer's refusal came on April 10 and changes nothing about that."""
    f = visit(w, monkeypatch, more=[adj(F.link_no(8), "PR-49", 150, patient=2, posted=D(2026, 4, 5), payer=P["medicare"])], second=CONTRACT)
    assert stands(f) == ("done", "patient_share_written_off"), (f["state_rule"], f["state_basis"])


def test_a_patient_who_has_paid_it_owes_nothing_more(w, monkeypatch):
    f = visit(w, monkeypatch, more=[charge(F.link_no(8), amount=0, patient=2, primary=P["medicare"], secondary=SEC, pat_paid=150)])
    assert stands(f) == ("done", "moved_to_patient"), (f["state_rule"], f["state_basis"])


@pytest.mark.parametrize("sent, beside", [(ROUTINE, ()), (("Z00.00",), ("Z23",)), ((BEHIND, "Z71.89"), ())],
                         ids=["no problem on the claim", "a routine exam alone", "the problem was first already"])
def test_a_claim_that_shows_no_wrong_order_is_closed_as_before(w, monkeypatch, sent, beside):
    f = visit(w, monkeypatch, sent=sent, beside=beside, more=off_the_line("rule"))
    assert stands(f) == ("done", "share_written_off_in_ema"), (f["state_rule"], f["state_basis"])


def test_unknown_diagnoses_with_no_record_are_closed_as_before(w, monkeypatch):
    f = visit(w, monkeypatch, sent=(), known=False, more=off_the_line("rule"))
    assert stands(f) == ("done", "share_written_off_in_ema"), (f["state_rule"], f["state_basis"])


# ===================================================================================================================== how, and how long
def test_with_no_record_medicare_is_asked_for_a_reopening(w, monkeypatch):
    """The order is wrong by the claim's own words, whatever became of others; only how it goes again is another matter."""
    f = visit(w, monkeypatch, known=False, more=off_the_line("rule"))
    step = page(w, f)["next_step"]
    assert stands(f) == OPEN and f"put that diagnosis first and ask {MED835} for a reopening to change it, by" in step["action"], step["action"]


def test_the_new_claims_day_then_the_reopenings_then_emas_books(w, monkeypatch):
    f = visit(w, monkeypatch, more=off_the_line("rule"))

    def on(day: str) -> tuple:
        was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
        st = states.state_of(w.conn, f, today=day)
        w.conn.row_factory = was
        return st["work_state"], st["rule"]
    assert on("2027-03-02") == OPEN and NEW in page(w, f, "2027-03-02")["next_step"]["action"]
    last = page(w, f, "2027-03-20")["next_step"]["action"]
    assert on("2027-03-20") == OPEN and f"ask {MED835} for a reopening to change it, by Mar 20, 2027" in last, last
    assert on("2027-03-21") == ("done", "share_written_off_in_ema")


def test_only_while_the_insurer_still_takes_it_again(w, monkeypatch):
    """A dispute is no way to send it again: nobody asks an insurer to look twice at a claim that named the wrong problem first."""
    f = visit(w, monkeypatch)
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    fx = states.facts_of(w.conn, [dict(f)], today=TODAY)[f["finding_id"]]
    for way, until, still in (("dispute", "2026-12-01", False), ("corrected", "2026-07-09", False), ("corrected", TODAY, True), ("reopening", None, False)):
        monkeypatch.setattr(answer_steps, "correction", lambda *a, **k: {"way": way, "until": until})
        assert bool(answer_steps.exam_again(fx, TODAY)) is still, (way, until)
    w.conn.row_factory = was
