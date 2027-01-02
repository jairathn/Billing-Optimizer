"""
What the page tells the biller about a share a second payer owes, held against the steps the hand read wrote for each item
(24 Dec 2026): every pattern where the page said something else, or left the main thing out, is one rule with a test here.

Every row is invented (tests/ema_fixtures.py, the builders of tests/test_second_payer_read_by_hand.py). EMA's reports go through
the real readers and the posting ledger, the Detector runs as the cycle runs it, and each test runs on the server's file store
and on the compact in-memory store a serverless run works on.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import sqlite3

import pytest

from remitwatch import second_payer, states, story
from tests import ema_fixtures as F
from tests.test_ema_wiring import adj, pay, remit
from tests.test_second_payer_read_by_hand import (AGAIN, DED, MCD, MED835, PAID, REFUSED, S, SEC, SUP, SVC, _env, ema_claim, ema_medicare,  # noqa: F401
                                                  first_payer, in_ema, late, listed_in_ema, medicare_crossed, on_paper, one, patient_paid, pays_on_paper, said,
                                                  second_835, state, to_second, w)

D = dt.date
P = F.PAYERS
OTHER = "ROCK VALLEY LIFE INSURANCE CO"
HAVE = "TEST MEDIGAP LIFE"


# ============================================================ a claim the first payer sent on: its answer is asked for before it is billed again
def test_a_forwarded_claim_silent_for_months_is_asked_about_before_it_is_sent_again(w):
    medicare_crossed(w, 8)
    w.load(ema_medicare(8) + [late(D(2026, 9, 8))])
    w.run("2026-09-10")
    assert state(w) == ("work_now", "open", 1800), w.snb()
    _verdict, action, steps, _title, _why = said(w, "2026-09-10")
    assert action.startswith(f"Ask {HAVE} for its answer on the claim {MED835}") and "forwarded to it on Apr 1, 2026" in action, action
    assert "nothing came in 5 months" in action and action.endswith("Send it the claim only if it has none."), action
    ask, send = steps.index("whether it has the forwarded claim"), steps.index(f"send it from EMA with {MED835}")
    assert ask < send and "It has no claim: send it from EMA" in steps and "Bill the patient only when" in steps, steps


def test_with_its_last_day_two_weeks_away_the_claim_goes_out_first(w):
    """Nobody can wait for an answer then: the claim is sent, and the call is made the same day."""
    medicare_crossed(w, 8)
    w.load(ema_medicare(8) + [late(D(2026, 9, 8))])
    w.run("2026-09-10")
    from tests.test_second_payer_read_by_hand import item
    last = item(w)["appeal_deadline"][:10]
    near, far = [(dt.date.fromisoformat(last) - dt.timedelta(days=n)).isoformat() for n in (14, 15)]
    _verdict, action, steps, _title, _why = said(w, near)
    assert action.startswith(f"Send {HAVE} the claim yourself with {MED835}") and "its filing limit is" in action, action
    assert f"Call {HAVE} the same day" in steps and "do not wait for that copy" in steps, steps
    assert said(w, far)[1].startswith(f"Ask {HAVE} for its answer"), said(w, far)[1]


@pytest.mark.parametrize("ema_names", [SUP, OTHER])
def test_beside_an_unread_note_the_forwarded_claim_is_asked_about_too(w, ema_names):
    """The note comes first; what follows "otherwise" is the open share's own step, with both insurers named where the remittance and
    EMA name two."""
    medicare_crossed(w, 8)
    kk = dict(claim=F.claim_id(8), link=F.link_no(8), svc=SVC, patient=2, primary=P["medicare"], secondary=ema_names, aging=D(2026, 6, 8))
    w.load(ema_medicare(8, second=ema_names) + [late(D(2026, 6, 8))], [F.ar_row(current=18, note="see the account", **kk)])
    w.run("2026-06-10")
    assert state(w) == ("work_now", "note_unread", 1800), w.snb()
    _verdict, action, steps, _title, _why = said(w, "2026-06-10")
    tail = action[action.index("; otherwise "):]
    assert f"otherwise ask {HAVE} for its " in tail and "forwarded" in tail and "Apr 1, 2026" in tail, tail
    if ema_names == OTHER:
        assert "EMA lists" in tail and "ROCK VALLEY" in tail.upper() and "ROCK VALLEY" in steps.upper(), (tail, steps)
    else:
        assert "bill it only if it has no claim" in tail and f"send it from EMA with {MED835}" in steps, (tail, steps)


# ============================================================ a claim EMA lists: the payer is asked about it
def test_a_second_claim_ema_lists_is_asked_about_not_only_looked_up(w):
    listed_in_ema(w)
    w.run("2026-07-10")
    assert state(w) == ("work_now", "second_claim_not_seen", 1800), w.snb()
    _verdict, action, steps, _title, _why = said(w, "2026-07-10")
    assert action.startswith(f"Ask {HAVE} whether it has the claim for the coinsurance ($18.00) and when it will pay."), action
    assert f"If it has none, or EMA shows that the claim never left, send it now with {MED835}" in action, action
    assert steps.index("look at its submission history") < steps.index(f"ask {HAVE} whether it has it"), steps


# ============================================================ the administrator that runs the plan EMA lists is no other insurer
RUNS = "TEST PLAN ADMINISTRATORS LLC"
PLAN = "Rock Valley Life Insurance Co"          # (OTHER, as the pages write it)


@pytest.mark.parametrize("today", ["2026-06-10", "2026-09-10"])
def test_the_administrator_of_the_plan_ema_lists_is_one_cover_with_it(w, today):
    """Medicare sent the claim on to a company that runs other insurers' plans: nobody has to find out which of the two covered the
    patient, and the account is right as it is."""
    medicare_crossed(w, 8, carrier=RUNS)
    w.load(ema_medicare(8, second=OTHER) + [late(D.fromisoformat(today) - dt.timedelta(days=2))])
    w.run(today)
    assert state(w) == ("work_now", "open", 1800), w.snb()
    verdict, action, steps, title, why = said(w, today)
    assert "EMA lists" not in title + verdict + action + steps + why and f"crossed over to {PLAN}" in title, (title, verdict, action, why)
    assert "Put the right second insurer" not in steps and "covered the patient on" not in steps and f"ask {PLAN} for its answer" in why, (steps, why)
    assert f"{RUNS} runs plans for other insurers and answers their claims, so one call to it or to {PLAN} covers both" in steps, steps
    assert f"sent the claim on to {RUNS}, its administrator." in verdict, verdict
    assert action.startswith(f"Ask {PLAN} for its ") and w.items("signal = 'SECONDARY_NOT_BILLED'")[0]["hint"].startswith(f"Ask {PLAN} "), action
    if today == "2026-09-10":
        assert f"forwarded to {RUNS}, its administrator, on Apr 1, 2026" in action, action


@pytest.mark.parametrize("paper", [False, True])
def test_beside_an_unread_note_the_administrator_is_named_the_same_way(w, paper):
    medicare_crossed(w, 8, carrier=RUNS)
    kk = dict(claim=F.claim_id(8), link=F.link_no(8), svc=SVC, patient=2, primary=P["medicare"], secondary=OTHER, aging=D(2026, 6, 8))
    w.load((pays_on_paper(payer=OTHER) if paper else []) + ema_medicare(8, second=OTHER) + [late(D(2026, 6, 8))],
           [F.ar_row(current=18, note="see the account", **kk)])
    w.run("2026-06-10")
    assert state(w) == ("work_now", "note_unread", 1800), w.snb()
    _verdict, action, steps, _title, _why = said(w, "2026-06-10")
    assert (f"otherwise look in EMA for {PLAN}'s payment" if paper else f"otherwise ask {PLAN} for its answer on the claim {MED835}") in action, action
    assert paper or f"forwarded to {RUNS}, its administrator, on Apr 1, 2026" in action, action
    assert f"{RUNS} runs plans for other insurers" in steps and "Put the right second insurer" not in steps, steps


@pytest.mark.parametrize("ends,today,rule", [(D(2026, 4, 15), "2026-05-20", "second_unseen_wait"), (D(2026, 6, 5), "2026-06-10", "open")])
def test_a_plan_that_pays_on_paper_through_its_administrator_is_looked_up_in_ema_first(w, ends, today, rule):
    medicare_crossed(w, 8, carrier=RUNS)
    w.load(pays_on_paper(payer=OTHER) + ema_medicare(8, second=OTHER) + [late(ends)])
    w.run(today)
    assert state(w)[1] == rule, w.snb()
    verdict, action, steps, _title, why = said(w, today)
    if rule == "open":
        assert action.startswith(f"Look in EMA for {PLAN}'s payment") and "only when there is none" in action, action
        assert f"{RUNS} runs plans for other insurers" in steps, steps
    else:
        assert f"sent the claim on to {PLAN}'s administrator on Apr 1, 2026" in why and "check on May 31, 2026" in why, why
    assert "covered the patient on" not in steps and "EMA lists" not in verdict, (steps, verdict)


@pytest.mark.parametrize("name,runs", [("INSURANCE ADMIN TEST SOLUTIONS, LLC", True), ("Test Administrative Solutions", True), ("TEST BENEFIT ADMINISTRATORS", True),
                                       ("ROCK VALLEY TPA", True), ("ILLUMIFIN CORPORATION", True), ("VETERANS ADMINISTRATION", False), ("BADMINTON LIFE", False), (OTHER, False), (None, False)])
def test_a_company_that_runs_plans_says_so_in_its_name(name, runs):
    assert second_payer.administrator(name) is runs
    ev = {"second_differs": True, "forwarded_to": name, "second_name": SUP, "second_payer": "Medicare Supplement carriers"}
    assert (second_payer.run_by(ev) is not None) is runs and (second_payer.two_named(ev) is None) is (runs or not name)


def test_an_administrator_ema_lists_itself_is_named_as_the_second_payer():
    """EMA lists the administrator, and the remittance another insurer: those are two names, as before."""
    ev = {"second_differs": True, "forwarded_to": OTHER, "second_name": RUNS, "second_payer": "Medicare Supplement carriers"}
    assert second_payer.run_by(ev) is None and second_payer.two_named(ev) == (OTHER, RUNS)


def test_the_first_payers_record_says_nothing_of_a_second_payers_money(w, monkeypatch):
    """The record of earlier items is the first payer's: it has paid its part, and "the money is unlikely to come" was said of the
    second payer's."""
    monkeypatch.setattr(states, "recovery_of", lambda *a, **k: {"rate": 0.0, "n": 40, "asked": 40, "paid": 0, "basis": "none of the 40 earlier items like this"})
    medicare_crossed(w, 8)
    kk = dict(claim=F.claim_id(8), link=F.link_no(8), svc=SVC, patient=2, primary=P["medicare"], secondary=SUP, aging=D(2026, 6, 8))
    w.load(ema_medicare(8) + [late(D(2026, 6, 8))], [F.ar_row(current=18, note="see the account", **kk)])
    w.run("2026-06-10")
    assert state(w)[1] == "note_unread" and "earlier items like this" not in said(w, "2026-06-10")[2], said(w, "2026-06-10")[2]


# ============================================================ a refusal of the payer that got the claim second: the first payer's answer goes with it
WITH_IT = "This is the claim to the second payer"


def step_of(w, signal, today="2026-07-10"):
    f = one(w, signal)
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    try:
        got = story.next_step(w.conn, f["finding_id"], today=today)
    finally:
        w.conn.row_factory = was
    assert f["work_state"] == "work_now", (f["work_state"], f["state_rule"], f["state_basis"])
    return got["action"], got["steps"]


def with_it(steps):
    got = [s for s in steps if s.startswith(WITH_IT)]
    assert len(got) <= 1, got
    return got[0] if got else None


def test_what_goes_back_to_a_second_payer_carries_the_first_payers_answer(w):
    """Medicare paid and left $18.00, and the second payer refused the claim for something missing: the corrected claim or the dispute is
    a second claim, which needs Medicare's remittance."""
    first_payer(w, 8, payer=MED835, lines=PAID)
    second_835(w, 1, "2026-05-20", REFUSED)
    w.load(in_ema(posted=D(2026, 4, 3)))
    w.run("2026-07-10")
    got = with_it(step_of(w, "DENIED_MISSING_INFO")[1])
    assert got and "answered first, on Apr 1, 2026, paid $72.00 and left $18.00" in got and f"Send {MED835}'s remittance with whatever goes to Cigna" in got, got


@pytest.mark.parametrize("left,says", [(1800, " answered first and left $18.00."), (0, " answered first.")])
def test_the_claim_sent_as_a_second_one_names_who_answered_first(w, left, says):
    """No remittance of the first payer on file: the claim sent to the second payer says who answered before it."""
    to_second(w, left=left)
    second_835(w, 1, "2026-05-20", [(S, "99213", 150, 0, [("CO", "16", 150)])], payer=MCD, status="4")
    w.load([late(D(2026, 7, 8))])
    w.run("2026-07-10")
    got = with_it(step_of(w, "CLAIM_DENIED_UNPAID")[1])
    assert got and f"the claim sent to Medicaid KY says that {MED835}{says}" in got, got


def test_a_step_that_already_sends_the_first_payers_answer_says_it_once(w):
    """An enrollment refusal's own step sends the claim again with the first payer's answer: nothing says it a second time."""
    to_second(w, left=1800)
    second_835(w, 1, "2026-05-20", [(S, "99213", 150, 0, [("CO", "B7", 150)])], payer=MCD, status="4")
    w.load([late(D(2026, 7, 8))])
    w.run("2026-07-10")
    action, steps = step_of(w, "CLAIM_DENIED_UNPAID")[:2]
    said = " ".join([str(action), *steps])
    assert "answer, which came first" in said and with_it(steps) is None, said


def test_emas_posting_of_the_first_payer_counts_where_no_file_names_it(w):
    """A surgery center's claim, say: neither payer's remittance is on file, and EMA shows both answers."""
    kk = dict(posted=D(2026, 5, 21), patient=2, payer=SEC, primary=P["medicare"], secondary=SEC)
    w.load(in_ema(pay(F.link_no(8), "PAPER-2", 0, **kk), adj(F.link_no(8), "CO-208", 18, **kk), posted=D(2026, 4, 3)))
    w.run("2026-07-10")
    action, steps = step_of(w, "DENIED_ENROLLMENT")
    said = "Medicare Test Region's answer that EMA posted on Apr 3, 2026"
    assert f"Then send the claim again with {said}" in action and any(f"{said}, which came first" in s for s in steps), (action, steps)
    assert with_it(steps) is None, "one name for the first payer in every sentence, so nothing says it a second time"
    # a refusal whose own step does not name that answer says it in a step of its own, from the same posting
    f = dict(one(w, "DENIED_ENROLLMENT"))
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    try:
        fx = states.facts_of(w.conn, [f], today="2026-07-10")[f["finding_id"]]
    finally:
        w.conn.row_factory = was
    got = second_payer.behind_step(fx, "Send the claim again.")
    assert got and ("EMA shows Medicare Test Region's payment of $72.00, posted on Apr 3, 2026. That remittance is not on file here: get the EOB first, from "
                    "EMA's posting or from the payer's portal. Send Medicare Test Region's remittance") in got, got


@pytest.mark.parametrize("how", ["the only payer", "answered after the refusal", "Medicaid, the last payer", "taken back"])
def test_a_refusal_with_no_answer_before_it_says_nothing_of_a_second_claim(w, how):
    if how == "answered after the refusal":
        first_payer(w, 8, payer=MED835, lines=PAID, paid_on="2026-06-01")
    elif how == "Medicaid, the last payer":
        first_payer(w, 8, payer=MCD, lines=PAID)
    elif how == "taken back":
        first_payer(w, 8, payer=MED835, lines=PAID)
        first_payer(w, 8, payer=MED835, paid_on="2026-05-01", status="22", trace=F.check_no(209),
                    lines=[(S, "99213", -150, -72, [("CO", "45", -60), ("PR", "2", -18)])])
    second_835(w, 1, "2026-05-20", REFUSED, status="1")
    w.load([late(D(2026, 7, 8))])
    w.run("2026-07-10")
    f = one(w, "DENIED_MISSING_INFO")
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    try:
        assert second_payer.behind(states.facts_of(w.conn, [f], today="2026-07-10")[f["finding_id"]]) is None
    finally:
        w.conn.row_factory = was


def test_a_step_that_names_the_first_payers_remittance_says_it_once(w):
    """A duplicate refusal after the first payer paid late asks for the claim to be processed with that remittance already."""
    first_payer(w, 8, paid_on="2026-03-20", payer=MED835, trace=F.check_no(208), lines=REFUSED)
    first_payer(w, 8, paid_on="2026-05-01", payer=MED835, lines=PAID)
    second_835(w, 2, "2026-05-20", AGAIN)
    w.load(in_ema())
    w.run("2026-07-10")
    action, steps = step_of(w, "DENIED_DUPLICATE_UNPAID")
    assert f"process the claim again with {MED835}" in action and with_it(steps) is None, (action, steps)


# ============================================================ a denial (claim status 4) of the payer that got the claim second
def test_a_denial_of_the_second_payer_is_read_as_one_whatever_its_claim_status(w):
    """Some insurers refuse a second claim as denied (status 4), which names no place: Medicare refused the service, then paid it, so
    no first payment of the share exists to look for."""
    first_payer(w, 8, paid_on="2026-03-20", payer=MED835, trace=F.check_no(208), lines=REFUSED)
    first_payer(w, 8, paid_on="2026-05-01", payer=MED835, lines=PAID)
    second_835(w, 2, "2026-05-20", AGAIN, status="4")
    w.load(in_ema())
    w.run("2026-07-10")
    action, steps = step_of(w, "DENIED_DUPLICATE_UNPAID")
    assert f"process the claim again with {MED835}" in action and "remittance of May 1, 2026" in action, action
    assert "earlier answer of Mar 20, 2026 paid nothing" in " ".join(steps), steps


def test_the_first_payers_corrected_claim_is_no_work_on_the_second_payers_denial(w):
    """EMA marks the corrected claim that went to Medicare; Medicare has paid it since, and the second payer's denial waits for nothing."""
    first_payer(w, 8, paid_on="2026-03-20", payer=MED835, trace=F.check_no(208), lines=REFUSED)
    first_payer(w, 8, paid_on="2026-05-01", payer=MED835, lines=PAID)
    second_835(w, 2, "2026-05-20", AGAIN, status="4")
    w.load(ema_claim(8, paid=72, co45=60, second=SEC, posted=D(2026, 5, 3), primary=P["medicare"], payer=P["medicare"], action="Corrected Claim")
           + [late(D(2026, 7, 8))], [F.ar_row(current=18, claim=F.claim_id(8), link=F.link_no(8), svc=SVC, patient=2, primary=P["medicare"],
                                              secondary=SEC, action="Corrected Claim", follow=D(2026, 6, 1), aging=D(2026, 7, 8))])
    w.run("2026-07-10")
    f = one(w, "DENIED_DUPLICATE_UNPAID")
    assert (f["work_state"], f["state_rule"]) == ("work_now", "open"), (f["work_state"], f["state_rule"], f["state_basis"])


def duplicate_of(w, on, code, cents):
    """What is known of a duplicate refusal of `on` (second_payer.duplicate), whether the analysis lists it or not: (the item, its facts)."""
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    try:
        line = w.conn.execute("SELECT line_key, claim_key FROM lines WHERE payment_date = ?", (on,)).fetchone()
        f = {"finding_id": "0" * 24, "signal": "DENIED_DUPLICATE_UNPAID", "category": "denial", "line_key": line[0], "claim_key": line[1], "status": "open",
             "patient_control_number": F.claim_id(8), "service_date": S, "procedure_code": code, "payer_group": "Cigna", "payer_kind": "commercial",
             "payment_date": on, "shortfall_cents": cents, "evidence": "{}"}
        return f, second_payer.duplicate(states.facts_of(w.conn, [f], today="2026-07-10")[f["finding_id"]])
    finally:
        w.conn.row_factory = was


@pytest.mark.parametrize("back", [True, False])
def test_a_payment_only_ema_shows_and_took_off_again_is_asked_back(w, back):
    """The second payer's $18.00 stands in EMA alone and came off again; its remittance calls the claim a duplicate."""
    first_payer(w, 8, payer=MED835, lines=PAID)
    second_835(w, 2, "2026-05-20", AGAIN, status="4")
    kk = dict(payer=SEC, patient=2, primary=P["medicare"], secondary=SEC)
    w.load(in_ema(pay(F.link_no(8), "PAPER-8", 18, posted=D(2026, 5, 24), **kk),
                  *([pay(F.link_no(8), "PAPER-9", -18, posted=D(2026, 6, 30), **kk)] if back else []), posted=D(2026, 4, 3)))
    w.run("2026-07-10")
    f = [x for x in w.items("signal = 'DENIED_DUPLICATE_UNPAID' AND COALESCE(stale, 0) = 0")]
    if not back:                # the payment stands: nothing was taken back
        assert (duplicate_of(w, "2026-05-20", "99213", 1800)[1] or {}).get("kind") != "restore"
        return
    action, steps = step_of(w, "DENIED_DUPLICATE_UNPAID")
    assert "which claim its duplicate refusal points to" in action and "restore the $18.00 it paid on May 24, 2026 and took back" in action, action
    assert "took it back on Jun 30, 2026" in f[0]["state_basis"], f[0]["state_basis"]


@pytest.mark.parametrize("told", [True, False])
def test_a_second_lesion_the_first_payer_paid_on_a_later_day_is_no_duplicate(w, told):
    """Medicare called the second 11307 a duplicate too, then paid it beside the first: the second payer paid one share and refuses the
    other the same way. With no such refusal before it, a later answer may be the same line's, answered again."""
    lesion = [(S, "11307", 200, 80, [("CO", "45", 100), ("PR", "2", 20)], {"allowed_cents": 10000})]
    first_payer(w, 8, payer=MED835, lines=lesion)
    if told:
        first_payer(w, 8, payer=MED835, paid_on="2026-04-03", trace=F.check_no(208), lines=[(S, "11307", 200, 0, [("OA", "18", 200)])])
    second_835(w, 1, "2026-04-20", [(S, "11307", 200, 20, [("OA", "23", 180)])])
    first_payer(w, 8, payer=MED835, paid_on="2026-06-01", trace=F.check_no(209), lines=lesion)
    second_835(w, 2, "2026-06-10", [(S, "11307", 200, 0, [("CO", "18", 200)])])
    f, got = duplicate_of(w, "2026-06-10", "11307", 2000)
    if told:
        assert got and (got["kind"], got["lines"], got["second_lines"], got["later"]) == ("lesion", 2, 1, True), got
        said_ = second_payer.duplicate_step({"item": f}, {"second_dup": got}, "")
        assert "it is a separate lesion, not a duplicate" in said_[0] and "it paid this line beside the other one" in said_[1][0], said_
    else:
        assert got is None, got


# ============================================================ the refusal is the answer to the practice's own request; a rule of the payer's own
def test_a_duplicate_refusal_that_answered_a_request_is_said_the_same_way(w):
    """The second payer paid the share, took it back and called the claim a duplicate, all after the practice asked it to look at its
    first refusal again."""
    first_payer(w, 8, payer=MED835, lines=PAID)
    second_835(w, 1, "2026-03-20", REFUSED, status="4")
    second_835(w, 2, "2026-04-20", [(S, "99213", 150, 18, [("OA", "23", 132)])])
    second_835(w, 3, "2026-05-20", [(S, "99213", -150, -18, [("OA", "23", -132)])], status="22")
    second_835(w, 4, "2026-05-20", AGAIN)
    w.load(in_ema(posted=D(2026, 4, 3)))
    w.run("2026-07-10")
    f = one(w, "DENIED_DUPLICATE_UNPAID")
    fx = dict(states.facts_of(w.conn, [f], today="2026-07-10")[f["finding_id"]])
    for on, says in (("2026-05-20", True), ("2026-06-30", False)):
        res = {"work_state": "work_now", "rule": "work_answered", "answered": {"date": on, "paid": 0, "codes": ["OA-18"]}, "evidence": []}
        second_payer.refused_again(fx, res)
        assert (res.get("second_dup") or {}).get("kind") == ("restore" if says else None), res
        action, _steps, _who = story._call_step(w.conn, f, fx, dict(res, work={}), "2026-07-10")
        assert ("restore the $18.00 it paid on Apr 20, 2026 and took back" in action) is says, action


@pytest.mark.parametrize("first,left", [(MED835, True), ("AETNA TEST", False)])
def test_a_commercial_plans_own_rule_is_no_answer_to_the_share_medicare_left(w, monkeypatch, first, left):
    """A commercial plan that never pays a code where it pays first owes the coinsurance Medicare left on it."""
    lines = [(S, "G2211", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})]
    first_payer(w, 8, payer=first, lines=lines)
    second_835(w, 1, "2026-05-20", [(S, "G2211", 150, 0, [("CO", "252", 150)])])
    w.load(ema_claim(8, paid=72, co45=60, cpt="G2211", second=SEC, primary=P["medicare"], payer=P["medicare"]) + [late(D(2026, 7, 8))])
    w.run("2026-07-10")
    block = {"verdict": "never_payable", "single": True, "payer_group": "Cigna", "payer": "Cigna", "code": "G2211", "sources": [], "in_table": False}
    monkeypatch.setattr(story, "_why_unpaid", lambda conn, f: [block])
    f = one(w, "DENIED_MISSING_INFO")
    fx = states.facts_of(w.conn, [f], today="2026-07-10")[f["finding_id"]]
    assert second_payer.medicare_first(fx) is left
    action, _steps = step_of(w, "DENIED_MISSING_INFO")
    assert ("published rule" in action) is not left, action


# ============================================================ a Blue plan of its own
ILLINOIS = "BLUE CROSS BLUE SHIELD OF ILLINOIS"


@pytest.mark.parametrize("carrier,own", [(ILLINOIS, True), ("ANTHEM BLUE CROSS BLUE SHIELD", False)])
def test_a_claim_sent_on_to_another_blue_plan_names_that_plan(w, carrier, own):
    """Every Blue plan is a company of its own: the one Medicare sent the claim on to is the one to ask, and Anthem's filing limit is not
    its limit, so the last day being near does not make the forwarded claim a claim to send again."""
    medicare_crossed(w, 8, carrier=carrier)
    w.load(ema_medicare(8, second=P["bcbs"]) + [late(D(2026, 5, 16))])      # (EMA's report reaches the day its answer was due)
    w.run("2026-05-16")
    f = w.items("signal = 'SECONDARY_NOT_BILLED'")[0]
    near = (dt.date.fromisoformat(f["appeal_deadline"][:10]) - dt.timedelta(days=5)).isoformat()
    for today in ("2026-05-16", near):
        verdict, action, steps, _title, _why = said(w, today)
        if own:
            assert action.startswith(f"Ask {ILLINOIS} for its answer: {MED835} paid") and "forwarded the claim to it on Apr 1, 2026" in action, action
            assert "It is a Blue plan of its own, not Anthem" in steps and "Look at the claim in EMA first" in steps, steps
            assert "Anthem / BCBS's filing limit (its own is not on file)" in steps and "Anthem / BCBS's filing limit (its own is not on file)" in verdict, steps
            assert f"No answer from {ILLINOIS}" in verdict and "do not wait for that copy" not in steps, (verdict, steps)
        else:
            assert "Anthem / BCBS" in action and "Blue plan of its own" not in steps and "its own is not on file" not in verdict + steps, (action, steps)


@pytest.mark.parametrize("name,own", [(ILLINOIS, True), ("BCBS OF FLORIDA - SUPP", True), ("HCSC MEDICARE SUPPLEMENT", True), ("HIGHMARK BCBS", True),
                                      ("BLUE CROSS BLUE SHIELD OF KENTUCKY", False), ("BCBS", False), ("BCBS FEDERAL EMPLOYEE PROGRAM", False),
                                      ("ANTHEM BCBS OF WASHINGTON", False), (None, False)])
def test_only_a_blue_plan_that_is_not_anthems_is_one_of_its_own(name, own):
    ev = {"forwarded_to": name, "second_payer": "Anthem / BCBS", "crossover": True}
    assert second_payer.blue_plan(ev) == (name if own else None)
    assert second_payer.blue_plan(dict(ev, second_payer="Medicare Supplement carriers")) is None
    assert second_payer.blue_plan(dict(ev, second_differs=True, second_name="ROCK VALLEY LIFE")) is None


# ============================================================ a deductible the plan leaves to the patient
def deductible_bill(w, *, answer=None, posted=None, reason=None, allowed=None, year=2026, patient=None):
    """The same patient's bill of Jan 12, wholly on Medicare's deductible ($100.00). `answer`: the supplement's lines on a remittance of
    its own; `posted`: what EMA shows posted from it, with the amount it `allowed` or a `reason` of its own; `patient`: what the patient paid."""
    svc = D(year, 1, 12)
    lines = [(svc.isoformat(), "88305", 150, 0, [("CO", "45", 50), ("PR", "1", 100)], {"allowed_cents": 10000})]
    remit(w.s, trace=F.check_no(309), paid_on=f"{year}-02-02", payer=MED835, status="19",
          claims=[{"pcn": F.claim_id(9), "last": "SAMPLE", "first": "DELTA", "member": "MEMBER000001", "crossover": SUP, "lines": lines}])
    if answer:
        remit(w.s, trace=F.check_no(311), paid_on=f"{year}-02-20", payer=SUP, status="2",
              claims=[{"pcn": F.claim_id(9), "last": "SAMPLE", "first": "DELTA", "member": "MEMBER000001",
                       "lines": [(svc.isoformat(), "88305", 150, answer[0], answer[1])]}])
    kk = dict(second=SUP, primary=P["medicare"], payer=P["medicare"], svc=svc, posted=D(year, 2, 4), check=F.check_no(309))
    rows = ema_claim(9, paid=0, co45=50, cpt="88305", **kk)
    by = dict(cpt="88305", svc=svc, posted=D(year, 2, 25), payer=SUP, primary=P["medicare"], secondary=SUP)
    if posted is not None:
        rows.append(pay(F.link_no(9), "PAPER-9", posted, **dict(by, **({"allowed": allowed} if allowed else {}))))
    if reason:
        rows.append(adj(F.link_no(9), reason, 100, **by))
    if patient:
        rows.append(patient_paid(9, patient * 100, on_link=True, posted=D(year, 3, 1), svc=svc, cpt="88305", primary=P["medicare"], secondary=SUP))
    return rows


LEFT = (0, [("OA", "23", 50), ("PR", "1", 100)])


@pytest.mark.parametrize("shown", [dict(answer=LEFT), dict(answer=(0, [("OA", "23", 50), ("OA", "1", 100)])), dict(answer=(0, [("CO", "1", 100)])),
                                   dict(posted=0, allowed=100), dict(posted=0, patient=100)],
                         ids=["its remittance", "its remittance, under OA", "its remittance, under CO", "EMA alone", "EMA's $0 and the patient's payment"])
def test_a_deductible_bill_the_plan_answered_with_nothing_says_that_it_covers_none(w, shown):
    """The patient's other bill of the year was all deductible, and the supplement paid nothing of it and left it to the patient. Some
    supplements report that under OA or CO instead of PR, with the same reason, 1: the deductible (the read of 24 Dec 2026)."""
    medicare_crossed(w, 8, lines=DED)
    w.load(deductible_bill(w, **shown) + ema_claim(8, second=SUP, primary=P["medicare"], payer=P["medicare"], paid=0, co45=60) + [late(D(2026, 7, 8))])
    w.run("2026-07-10")
    assert state(w) == ("work_now", "second_skips_deductible", 9000), (w.snb(), w.wiring())
    verdict, action, steps, _title, why = said(w, "2026-07-10")
    assert action.startswith(f"Bill the patient $90.00: {HAVE}'s plan does not cover the deductible"), action
    assert "on this patient's bill of Jan 12, 2026 it paid nothing of the deductible" in action, action
    assert "paid nothing of the deductible ($100.00)" in why and "$0.00" not in why + action + steps and "the coinsurance" not in action, (why, steps)


@pytest.mark.parametrize("third", [True, False], ids=["a line of coinsurance beside them", "nothing else left"])
def test_a_line_that_is_the_patients_waits_for_no_answer_of_the_supplement(w, third):
    """One visit: a line wholly on the deductible the supplement leaves to the patient, one partly on it, and one of coinsurance alone. The
    pages count, and call open with the supplement, only what the supplement owes (the read of 29 Dec 2026: "4 lines waiting for the same
    answer, $220.48" where three of them said to bill the patient, and $2.56 was the supplement's)."""
    lines = [(S, "99213", 150, 0, [("CO", "45", 60), ("PR", "1", 90)], {"allowed_cents": 9000}),
             (S, "17003", 20, 6, [("CO", "45", 2), ("PR", "1", 9), ("PR", "2", 3)], {"allowed_cents": 1800})]
    if third:
        lines.append((S, "11102", 120, 80, [("CO", "45", 20), ("PR", "2", 20)], {"allowed_cents": 10000}))
    medicare_crossed(w, 8, lines=lines)
    kw = dict(second=SUP, primary=P["medicare"], payer=P["medicare"])
    rows = [r for _s, code, amount, paid, adj_, _a in lines for r in ema_claim(8, cpt=code, amount=amount, paid=paid, co45=adj_[0][2], **kw)]
    w.load(deductible_bill(w, answer=LEFT) + rows + [late(D(2026, 7, 8))])
    w.run("2026-07-10")
    got = {f["procedure_code"]: f for f in w.items("signal = 'SECONDARY_NOT_BILLED' AND COALESCE(stale, 0) = 0") if f["service_date"] == S}
    assert {c: (f["state_rule"], f["shortfall_cents"]) for c, f in got.items()} == {
        "99213": ("second_skips_deductible", 9000), "17003": ("open", 1200), **({"11102": ("open", 2000)} if third else {})}, got
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    page = {c: story.next_step(w.conn, f["finding_id"], today="2026-07-10") for c, f in got.items()}
    w.conn.row_factory = was
    words = {c: " ".join([n["action"], *n["steps"]]) for c, n in page.items()}
    assert ("2 lines waiting for the same answer ($23.00 in all)" in words["17003"]) == third, words["17003"]
    assert "3 lines waiting" not in " ".join(words.values()) and "lines waiting" not in words["99213"], words
    assert "The deductible of this line ($9.00) is the patient's" in words["17003"] and "99213 (to bill to the patient, $90.00)" in words["17003"], words["17003"]
    if third:
        assert "11102 (no answer from the second payer is on file, $20.00, due " in words["99213"], words["99213"]


@pytest.mark.parametrize("shown", [
    dict(answer=(0, [("CO", "16", 150)])), dict(answer=(100, [("OA", "23", 50)])), dict(posted=100), dict(posted=0, reason="CO-16"), dict(posted=0), dict(),
    dict(posted=0, patient=40), dict(patient=100), dict(answer=LEFT, year=2025)],
    ids=["a denial", "it pays one", "EMA shows it pays one", "EMA shows a denial", "EMA shows $0 and nothing more", "no answer", "the patient paid a part",
         "the patient paid and it said nothing", "last year's"])
def test_a_deductible_bill_that_does_not_say_so_changes_nothing(w, shown):
    medicare_crossed(w, 8, lines=DED)
    w.load(deductible_bill(w, **shown) + ema_claim(8, second=SUP, primary=P["medicare"], payer=P["medicare"], paid=0, co45=60) + [late(D(2026, 7, 8))])
    w.run("2026-07-10")
    assert state(w)[1] != "second_skips_deductible" and "second_deductible" not in json.loads(w.items("signal = 'SECONDARY_NOT_BILLED'")[0]["evidence"]), w.snb()


@pytest.mark.parametrize("today,rule", [("2026-06-20", None), ("2026-08-20", "second_skips_deductible")])
def test_a_deductible_sent_to_the_plan_is_the_patients_once_its_answer_is_overdue(w, today, rule):
    """The claim went to the supplement all the same: its answer is waited for, and then the deductible goes to the patient."""
    medicare_crossed(w, 8, lines=DED)
    to_second(w, "2026-06-10", payer=SUP, paid=0, left=9000)
    w.load(deductible_bill(w, answer=LEFT) + ema_claim(8, second=SUP, primary=P["medicare"], payer=P["medicare"], paid=0, co45=60) + [late(D(2026, 8, 18))])
    w.run(today)
    if rule is None:
        assert state(w)[0] == "waiting", w.snb()
        return
    assert state(w)[:2] == ("work_now", rule), w.snb()
    _verdict, action, _steps, _title, why = said(w, today)
    assert action.startswith("Bill the patient $90.00") and "nothing came from TEST MEDIGAP LIFE by" in why, (action, why)


def test_two_companies_of_one_group_are_one_insurer():
    assert second_payer.same_insurer("NEW ERA LIFE INSURANCE CO", "PHILADELPHIA AMERICAN TEST INS")
    assert not second_payer.same_insurer("PHILADELPHIA AMERICAN TEST INS", "UNITED AMERICAN TEST INS")


@pytest.mark.parametrize("code,kind", [("37", "deductible"), ("36", "copay"), ("96", None)])
def test_a_plans_own_deductible_is_no_refusal_to_answer(w, code, kind):
    """The supplement applied Medicare's coinsurance to a deductible of its own: post its answer and bill the patient. Nothing goes back."""
    medicare_crossed(w, 8, lines=PAID)
    second_835(w, 1, "2026-05-20", [(S, "99213", 150, 0, [("CO", code, 150)])], payer=SUP)
    w.load(ema_medicare(8) + [late(D(2026, 7, 8))])
    w.run("2026-07-10")
    f = [x for x in w.items("category = 'denial' AND COALESCE(stale, 0) = 0")]
    assert len(f) == 1, w.items("1=1")
    action, steps = step_of(w, f[0]["signal"])
    if kind is None:
        assert "to its own" not in action and with_it(steps), (action, steps)
        return
    assert action.startswith(f"Post {HAVE}'s $0 answer of May 20, 2026 in EMA and move the $18.00 to the patient") and f"to its own {kind}" in action, action
    assert "there is nothing to appeal" in " ".join(steps) and with_it(steps) is None, steps


# ============================================================ the second payer answered the first payer's old refusal
def refused_then_paid(w, *, crossover=False):
    """Medicare refused the service on Mar 20 and paid it on May 1 ($72.00, $18.00 left)."""
    first_payer(w, 8, paid_on="2026-03-20", payer=MED835, trace=F.check_no(208), lines=REFUSED)
    first_payer(w, 8, paid_on="2026-05-01", payer=MED835, lines=PAID, **({"crossover": SUP} if crossover else {}))


@pytest.mark.parametrize("seen,crossover", [("2026-04-10", False), ("2026-04-10", True), ("2026-05-20", False)])
def test_a_pending_claim_the_second_payer_answered_on_the_old_refusal_goes_out_with_the_new_remittance(w, seen, crossover):
    """EMA's A/R shows the claim to the second payer pending for weeks. Its own remittance, from before Medicare paid, said $0: it has not
    seen that payment, so asking whether it received the claim brings nothing. The same where Medicare forwarded its new answer too, and
    nothing came of it in time, and where its $0 came after that payment and still says that nothing was left."""
    refused_then_paid(w, crossover=crossover)
    second_835(w, 1, seen, [(S, "99213", 150, 0, [("OA", "23", 150)])], status="1", payer=SUP)
    w.load(ema_medicare(8, posted=D(2026, 5, 3)) + [late(D(2026, 7, 8))],
           [F.ar_row(claim=F.claim_id(8, 2), coverage="Secondary", current=18, aging=D(2026, 5, 8), link=F.link_no(8), svc=SVC, patient=2,
                     primary=P["medicare"], secondary=SUP)])
    w.run("2026-07-10")
    f = w.items("signal = 'SECONDARY_NOT_BILLED' AND COALESCE(stale, 0) = 0")
    assert f and state(w)[:2] == ("work_now", "second_needs_new_answer"), w.snb()
    verdict, action, steps, _title, why = said(w, "2026-07-10")
    if seen > "2026-05-01":         # (19 days after that payment, it still said that nothing was left: it had read the refusal, test_an_answer_that_read_the_old_remittance)
        assert action.startswith(f"Send {MED835}'s new remittance to {HAVE} and ask it to process"), action
        assert "its answer of May 20, 2026 says that nothing was left to pay" in action and "not by the one of May 1, 2026" in why, (action, why)
        assert f"before {MED835} paid" not in action + why and "a date nobody recorded" not in action + steps + verdict, (action, why)
        return
    assert action.startswith(f"Send {MED835}'s new remittance to {HAVE} and ask it to process") and f"it answered on Apr 10, 2026, before {MED835} paid" in action, action
    assert "its remittance of Apr 10, 2026 paid $0" in why and "a date nobody recorded" not in action + steps + verdict, (why, steps)
    assert f"before {MED835} paid" in action and f"before {MED835} paid" in why, (action, why)
    assert second_payer._first_since({}, "Medicare") == "Medicare paid"
    assert second_payer._first_since({"wholly_on_patient": True}, "Medicare") == "Medicare answered", "it paid nothing: the deductible took it all"


@pytest.mark.parametrize("crossover", [True, False])
def test_a_new_answer_the_first_payer_forwarded_itself_has_its_usual_time(w, crossover):
    refused_then_paid(w, crossover=crossover)
    second_835(w, 1, "2026-04-10", [(S, "99213", 150, 0, [("OA", "23", 150)])], status="1", payer=SUP)
    w.load(ema_medicare(8, posted=D(2026, 5, 3)) + [late(D(2026, 7, 8))])
    w.run("2026-07-10")
    assert (state(w)[1] == "second_needs_new_answer") is not crossover, w.snb()


@pytest.mark.parametrize("refused", [True, False])
def test_a_zero_answer_after_a_corrected_one_may_be_about_the_refusal_before_it(w, refused):
    if refused:
        first_payer(w, 8, paid_on="2026-03-20", payer=MED835, trace=F.check_no(208), lines=REFUSED)
    first_payer(w, 8, paid_on="2026-05-01", payer=MED835, lines=PAID)
    w.load(ema_medicare(8, posted=D(2026, 5, 3)) + [on_paper(8, 0, posted=D(2026, 5, 10)), late(D(2026, 7, 8))])
    w.run("2026-07-10")
    assert state(w)[1] == "second_answered_zero", w.snb()
    _verdict, _action, steps, _title, _why = said(w, "2026-07-10")
    assert ("had refused this service on Mar 20, 2026, before it paid on May 1, 2026" in steps) is refused, steps


def test_only_an_answer_from_before_the_payment_is_about_the_refusal():
    """Two dates decide: the refusal before the first payer's standing answer, and the second payer's answer before it."""
    def row(on, payer, paid, adj_, status="1"):
        return {"line_key": on + payer, "date": on, "payer": payer, "status": status, "paid": paid, "svc": S, "code": "99213", "ocode": "99213",
                "adj": adj_}
    first = "MEDICARE TEST REGION"
    f = {"signal": "SECONDARY_NOT_BILLED", "service_date": S, "procedure_code": "99213", "payment_date": "2026-05-01", "shortfall_cents": 1800,
         "payer_group": states.row_group({"payer": first})[0], "evidence": json.dumps({"second_payer": "Cigna", "share": "coinsurance"})}
    refused, zero = [("CO", "16", 15000)], [("OA", "23", 15000)]
    for on, says in (("2026-04-10", True), ("2026-05-01", False), ("2026-06-10", False)):
        fx = {"item": f, "ema": {"pays": [], "reasons": [], "lines": []},
              "r835": {"rows": [row(on, first, 0, refused), row(on, "CIGNA", 0, zero)]}}
        assert second_payer.refused_before(fx) == (on if says else None), on
        got = second_payer.new_answer_needed({}, fx, lambda state_, rule, text, rows, **kw: (state_, rule, text))
        assert (got is not None) is says and (not says or got[1] == "second_needs_new_answer"), (on, got)


# ============================================================ a first payer's bundling refusal, and what the second payer said of the claim
def received(w, paid_on, on):
    """The day a payer says it got the claim, on its remittance of `paid_on`."""
    w.conn.execute("UPDATE claims SET received_date = ? WHERE payment_date = ?", (on, paid_on))
    w.conn.commit()


@pytest.mark.parametrize("second,line,own", [
    (SEC, [("PI", "96", 150)], True), (OTHER, [("PI", "22", 150)], True), (OTHER, [("PI", "96", 150)], False)],
    ids=["EMA lists it second", "it says another pays first", "a claim sent to another payer"])
def test_a_second_payers_answer_is_none_to_the_first_payers_bundling_refusal(w, second, line, own):
    """The first payer took the visit into the procedure of that day. The second payer got the claim later and paid nothing: the visit is still
    the first payer's to pay, and the step stays with it."""
    first_payer(w, 8, payer="AETNA TEST", lines=[(S, "99213", 150, 0, [("CO", "97", 150)], {"modifiers": '["25"]'}),
                                                 (S, "17110", 200, 100, [("CO", "45", 100)], {"allowed_cents": 10000})])
    second_835(w, 1, "2026-05-20", [(S, "99213", 150, 0, line, {"modifiers": '["25"]'})], status="1", payer=second)
    received(w, "2026-05-20", "2026-05-06")
    kk = dict(second=SEC, primary="AETNA TEST", payer="AETNA TEST")
    w.load(ema_claim(8, paid=0, co45=0, **kk) + ema_claim(8, paid=100, co45=100, cpt="17110", amount=200, **kk) + [late(D(2026, 7, 8))])
    w.run("2026-06-20")
    f = one(w, "EM_BUNDLED_MOD25")
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    try:                    # (the item's own state, before the two items of one service are listed as one)
        got = states.decide(states.facts_of(w.conn, [f], today="2026-06-20")[f["finding_id"]], "2026-06-20", w.conn)
    finally:
        w.conn.row_factory = was
    assert got["work_state"] == "work_now" and (got["rule"] != "work_answered") is own, (got["rule"], got["basis"] if "basis" in got else got)
    assert ("Rebilled to" in str(got.get("state_basis"))) is not own, got.get("state_basis")


@pytest.mark.parametrize("known", [True, False])
def test_a_second_plan_that_misses_the_order_of_the_payers_gets_a_call_and_the_first_payers_answer(w, monkeypatch, known):
    """CO-228 from the second plan: a payer before it never got something it had asked for. The first payer has paid: that is what to show.
    Where nobody is known to have answered first, the refusal is read as any other."""
    first_payer(w, 8, payer=MED835, lines=PAID)
    second_835(w, 1, "2026-05-20", [(S, "99213", 150, 0, [("CO", "228", 150)])])
    w.load(in_ema(posted=D(2026, 4, 3)))
    w.run("2026-07-10")
    f = [x for x in w.items("category = 'denial' AND COALESCE(stale, 0) = 0")]
    assert len(f) == 1, w.items("1=1")
    if not known:
        monkeypatch.setattr(second_payer, "behind", lambda fx: None)
    action, steps = step_of(w, f[0]["signal"])
    if not known:
        assert "which payer comes first" not in action, action
        return
    assert f"ask what it is missing to know which payer comes first, and send it {MED835}'s remittance" in action and "($18.00)" in action, action
    assert "it paid $72.00 and left $18.00" in steps[0] and "move the $18.00 to the patient's responsibility" in " ".join(steps), steps


@pytest.mark.parametrize("remarks,bill", [([], True), (["N781"], False)], ids=["a_plain_medicare_patient", "a_qualified_medicare_beneficiary"])
def test_the_order_step_never_bills_a_patient_who_may_not_be_billed(w, remarks, bill):
    """The same refusal, and Medicare's remittance says that the patient is a Qualified Medicare Beneficiary (N781): their share is never billed."""
    first_payer(w, 8, payer=MED835, lines=PAID)
    key, = w.conn.execute("SELECT line_key FROM lines WHERE paid_cents = 7200").fetchone()
    w.conn.executemany("INSERT INTO remarks (line_key, code) VALUES (?, ?)", [(key, code) for code in remarks])
    w.conn.commit()
    second_835(w, 1, "2026-05-20", [(S, "99213", 150, 0, [("CO", "228", 150)])])
    w.load(in_ema(posted=D(2026, 4, 3)))
    w.run("2026-07-10")
    f = [x for x in w.items("category = 'denial' AND COALESCE(stale, 0) = 0")]
    action, steps = step_of(w, f[0]["signal"])
    assert "which payer comes first" in action and ("patient's responsibility" in " ".join(steps)) is bill, (action, steps)


# ============================================================ two sentences that did not read as English, or named nobody to call
@pytest.mark.parametrize("dated,words", [("first_report", "whether it received the claim billed on a date nobody recorded and when it will pay"),
                                         ("ema", "whether it received the claim billed on Apr 20, 2026 and when it will pay")])
def test_the_question_about_a_claim_billed_on_an_unknown_day_reads_as_a_sentence(w, dated, words):
    first_payer(w, 8, payer=MED835, lines=PAID)
    w.load(ema_claim(8, paid=72, co45=60, second=SUP, primary=P["medicare"], payer=P["medicare"], posted=D(2026, 4, 3)) + [late(D(2026, 7, 8))])
    w.run("2026-07-10")
    f = one(w, "SECONDARY_NOT_BILLED")
    fx = dict(states.facts_of(w.conn, [f], today="2026-07-10")[f["finding_id"]])
    st = {"rule": "follow_up_due", "work_state": "work_now", "work": {"kind": "billed", "date": "2026-04-20", "dated_by": dated}}
    action, _steps, _who = story._call_step(w.conn, f, fx, st, "2026-07-10")
    assert words in action and "on on" not in action, action


def test_the_claim_to_the_second_payer_is_named_by_its_insurer_not_by_its_group(w):
    """"Medicare Supplement carriers" is a group of many insurers: nobody can send a claim to it."""
    first_payer(w, 8, payer=MED835, lines=PAID)
    second_835(w, 1, "2026-05-20", [(S, "99213", 150, 0, [("CO", "16", 150)])], payer=SUP)
    w.load(ema_claim(8, paid=72, co45=60, second=SUP, primary=P["medicare"], payer=P["medicare"], posted=D(2026, 4, 3)) + [late(D(2026, 7, 8))])
    w.run("2026-07-10")
    f = [x for x in w.items("category = 'denial' AND COALESCE(stale, 0) = 0")]
    assert len(f) == 1, w.items("1=1")
    fx = states.facts_of(w.conn, f, today="2026-07-10")[f[0]["finding_id"]]
    got = second_payer.behind_step(fx, "")
    assert f[0]["payer_group"] == "Medicare Supplement carriers" and "goes to TEST MEDIGAP LIFE" in got and "carriers" not in got, (f[0]["payer_group"], got)


# ============================================================ a claim that went to another insurer than the one EMA lists
@pytest.mark.parametrize("sent_to,two", [("HOLLOWAY MUTUAL", True), ("ROCK VALLEY MEDICARE SUPPLEMENT", True), (HAVE, False), ("TEST MEDIGAP LIFE INS CO", False)])
def test_a_claim_that_went_to_another_insurer_names_both(w, sent_to, two):
    """The read of 24 Dec 2026: the practice sent the share to one insurer, EMA lists another with a name like it, and the step asked
    the one EMA lists for a claim it never got. The one that has the claim is asked, and the page says that EMA lists another."""
    first_payer(w, 8)
    to_second(w, "2026-04-20", payer=sent_to)
    w.load(ema_medicare(8) + [late(D(2026, 9, 8))])
    w.run("2026-09-10")
    assert state(w)[:2] == ("work_now", "follow_up_due"), w.snb()
    _verdict, action, steps, _title, _why = said(w, "2026-09-10")
    if not two:
        assert action.startswith(f"Ask {HAVE} (one of the Medicare Supplement carriers) whether it received the claim billed on Apr 20, 2026"), action
        assert "EMA lists" not in action + steps, (action, steps)
        return
    to = states.name_words(sent_to)
    assert action.startswith(f"Ask {to} whether it received the claim billed on Apr 20, 2026 and when it will pay the coinsurance ($18.00)."), action
    assert action.endswith(f"EMA lists another insurer as the second payer, {HAVE}."), action
    assert "Check which of the two covered the patient on Mar 2, 2026 (the insurance card, or an eligibility check), and correct it in EMA." in steps, steps
    assert f"It was {HAVE}: send it the claim now, with the first payer's remittance attached." in steps, steps
