"""
A claim that never reached its payer, fixed and sent by a biller, waits for its answer (29 Dec 2026).

EMA gives no day for a claim that goes out. Its reports show it only by the claim status: Rejected, Invalid or in the print batch in one
report, Payment Pending in the next. The never-answered checks count from the day the charge was entered, or from the claim file on record,
so a claim fixed and sent on Monday came back on Tuesday as one its payer had not answered for two months: the biller's work undone by the
next report. Now the first report that shows the claim out starts the wait, on every path that lists such a claim (EMA's reports alone, the
claim files, the weekly exports). It comes back by itself when its payer had its usual time and nothing came, and before that where its
first-filing limit is near: one look tells whether the payer has it while a new claim can still go.

Every patient, claim, day and amount is invented (tests/ema_fixtures.py and the builders of tests/test_detect_unanswered_more.py and
tests/test_837_sends.py).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import actions, ema_checks as ec, ema_reports as er, states, story  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.limits import every_limit_confirmed
from tests.test_837_sends import clm837, send  # noqa: E402
from tests.test_detect_unanswered_more import BCP, D, KINDS, _name, _world, activity, chases, run  # noqa: E402
from tests.test_ema_wiring import adj, charge, load, pay, remit  # noqa: E402
from tests.test_workable import ema  # noqa: E402

N = 313
LK = F.link_no(N)
NOT_OUT = ["Rejected", "Invalid", "Batched for Printing", "Batched for Sending"]
MEDICARE = F.PAYERS["medicare"]
# (the payer, the visit): Medicare takes a claim for a year; a commercial plan for 90 days, so for a visit of April 6 until July 5
FAR, NEAR, LATER = (MEDICARE, D(2026, 4, 6)), (BCP, D(2026, 4, 6)), (BCP, D(2026, 5, 20))
_B = [500]
J1, J8, J15, J22 = "2026-06-01", "2026-06-08", "2026-06-15", "2026-06-22"


class World:
    def __init__(self, s, lg, tmp_path):
        self.s, self.lg, self.tmp = s, lg, tmp_path
        self.payer, self.svc = FAR

    def of(self, case: tuple):
        self.payer, self.svc = case
        return self

    def production(self, status: str | None, on: dt.date, *rows, ar=None) -> None:
        """The Production report of day `on`, with the claim under this status (None: it has nothing of the claim) and another patient's
        visit paid that day: its file, and the payer's answers in it, reach the day."""
        _B[0] += 1
        mine = [charge(LK, cpt="99213", amount=150, patient=_name(N), svc=self.svc, posted=self.svc + dt.timedelta(days=2), status=status,
                       primary=self.payer, payer=self.payer)] if status else []
        load(self.s, self.lg, self.tmp, [*mine, *rows, *activity(on, _B[0], payer=self.payer, lag=6)], ar)

    def ar(self, status: str, on: dt.date, **kw) -> list[dict]:
        row = dict(claim=F.claim_id(N), link=LK, status=status, current=150, aging=on, svc=self.svc, patient=_name(N), primary=self.payer)
        return [F.ar_row(**dict(row, **kw))]

    def listed(self, was: str) -> dict:
        """The A/R of June 1 calls the claim `was`: on June 10 it is on the list, to be fixed or released."""
        self.production(was, max(D(2026, 4, 20), self.svc + dt.timedelta(days=8)))
        self.production(None, D(2026, 6, 5), ar=self.ar(was, D(2026, 6, 1)))
        self.run("2026-06-10")
        f = self.mine()
        assert f and f["work_state"] == "work_now", f and (f["signal"], f["work_state"], f["state_rule"])
        return f

    def next(self, how: str, status: str, on: dt.date) -> None:
        if how == "ar":
            self.production(None, on - dt.timedelta(days=1), ar=self.ar(status, on))
        else:
            self.production(status, on)

    def run(self, today: str) -> None:
        run(self.s, self.lg, today)

    def mine(self) -> dict | None:
        got = [r for r in chases(self.s).values() if r["ema_link"] == LK or str(r["patient_control_number"] or "").startswith(F.bill_id(N))]
        assert len(got) <= 1, [(r["signal"], r["work_state"], r["title"]) for r in got]
        return got[0] if got else None

    def page(self, fid: str, today: str) -> dict:
        self.s.conn.row_factory = None
        got = story.explain(self.s.conn, fid, today=today)
        return got.get("explain", got)


@pytest.fixture(params=KINDS)
def w(request, tmp_path, monkeypatch):
    s, lg = _world(tmp_path, request.param, monkeypatch)
    yield World(s, lg, tmp_path)
    lg.close()
    s.close()


def _is(f: dict | None, *want) -> None:
    got = f and (f["signal"], f["work_state"], f["state_rule"], f["follow_up_on"])
    assert got == want, (got, f and f["state_basis"], f and f["title"])


# --------------------------------------------------------------------------------------------------- the wait
@pytest.mark.parametrize("was,case", [*((was, FAR) for was in NOT_OUT), ("Rejected", LATER), ("Invalid", LATER)])
@pytest.mark.parametrize("how", ["ar", "production"])
def test_a_claim_fixed_and_sent_waits_from_the_first_report_that_shows_it_out(w, was, how, case):
    before = w.of(case).listed(was)
    assert actions.apply_status(w.s.conn, before["finding_id"], "in_progress", "Fixed the policy number", actor="Biller One",
                                at="2026-06-11T15:00:00+00:00")
    w.s.conn.commit()
    w.next(how, "Payment Pending", D(2026, 6, 15))
    w.run("2026-06-16")
    f = w.mine()
    _is(f, "NO_ANSWER", "waiting", "claim_sent_again", "2026-07-15")
    assert f["finding_id"] == before["finding_id"]
    assert f["state_basis"].startswith(f"EMA's claim status went from {was} to Payment Pending, first "), f["state_basis"]
    assert "Jun 15, 2026" in f["state_basis"] and "claim files" not in f["state_basis"], f["state_basis"]
    how_ = "Out of EMA's batch" if "Batched" in was else "Sent again"
    assert f["title"].startswith(f"{how_} by 2026-06-15 (EMA's report), no answer from ") and f["title"].endswith(" yet: 99213"), f["title"]
    # the next reports repeat the status: the wait does not start over
    for on in (D(2026, 6, 22), D(2026, 6, 29), D(2026, 7, 13)):
        w.next(how, "Payment Pending", on)
        w.run((on + dt.timedelta(days=1)).isoformat())
        _is(w.mine(), "NO_ANSWER", "waiting", "claim_sent_again", "2026-07-15")


@pytest.mark.parametrize("was", ["Rejected", "Batched for Printing"])
@pytest.mark.parametrize("how", ["ar", "production"])
def test_it_comes_back_when_the_payer_had_its_time_and_nothing_came(w, was, how):
    before = w.listed(was)
    w.next(how, "Payment Pending", D(2026, 6, 15))
    w.run("2026-06-16")
    # (June's report is the last one: nothing on file can show an answer that came by July 15, so the claim waits for a newer one)
    w.run("2026-08-05")
    _is(w.mine(), "NO_ANSWER", "waiting", "claim_sent_again", "2026-08-12")
    w.next(how, "Payment Pending", D(2026, 8, 7))
    w.run("2026-08-08")
    f = w.mine()
    _is(f, "NO_ANSWER", "work_now", "open", None)
    assert f["finding_id"] == before["finding_id"]
    how_ = "Out of EMA's batch" if "Batched" in was else "Sent again"
    assert f["title"].startswith(f"{how_} by 2026-06-15 (EMA's report), no answer from ") and f["title"].endswith(" in 54 days: 99213"), f["title"]
    do = w.page(f["finding_id"], "2026-08-08")["next_step"]["action"]
    assert "is it on file" in do and "read why it is" not in do and "batch" not in do, do


@pytest.mark.parametrize("was", ["Rejected", "Batched for Printing"])
@pytest.mark.parametrize("how", ["ar", "production"])
def test_near_its_filing_limit_it_comes_back_in_time_for_one_look(w, was, how):
    """The plan takes a claim of April 6 until July 5. Seen out on June 15, it is looked at a week later, not on July 15: a claim the plan
    never got could no longer go then."""
    before = w.of(NEAR).listed(was)
    w.next(how, "Payment Pending", D(2026, 6, 15))
    w.run("2026-06-16")
    f = w.mine()
    _is(f, "NO_ANSWER", "waiting", "claim_sent_again", "2026-06-22")
    w.next(how, "Payment Pending", D(2026, 6, 22))
    w.run("2026-06-23")
    f = w.mine()
    _is(f, "NO_ANSWER", "work_now", "follow_up_due", "2026-06-22")
    assert f["state_basis"].endswith("has it: after Jul 5, 2026 no new claim can go") and "went from " + was in f["state_basis"], f["state_basis"]
    page = w.page(before["finding_id"], "2026-06-23")
    do, steps = page["next_step"]["action"], " ".join(page["next_step"]["steps"])
    assert do.startswith("See that ") and "After Jul 5, 2026, its first-filing limit, no new claim can go" in do, do
    assert "send it again, so that it arrives by Jul 5, 2026" in steps and "It is there: Log what happened > In process" in steps, steps
    # a biller who found it there logs that (features.js xpOutcome): it waits for the answer
    assert actions.apply_status(w.s.conn, before["finding_id"], "appealed", "Call or portal check: in process. It is on file",
                                actor="Biller One", at="2026-06-23T15:00:00+00:00")
    w.s.conn.commit()
    w.run("2026-06-24")
    f = w.mine()
    assert f["work_state"] == "waiting" and f["follow_up_on"] > "2026-07-05", (f["work_state"], f["state_rule"], f["follow_up_on"], f["state_basis"])


def test_its_wait_starts_with_the_first_report_that_shows_it_out_though_each_new_one_moves_its_day(w):
    """Only the A/R of June 1 called the claim rejected, and the Production reports since say nothing but Payment Pending: each gives the day it
    was made. The wait counts from the first of them, June 15, however many follow."""
    w.of(FAR).production(None, D(2026, 6, 5), ar=w.ar("Rejected", D(2026, 6, 1)))
    w.run("2026-06-10")
    assert w.mine()["work_state"] == "work_now"
    w.production("Payment Pending", D(2026, 6, 15))
    w.run("2026-06-16")
    f = w.mine()
    _is(f, "NO_ANSWER", "waiting", "claim_sent_again", "2026-07-15")
    for on in (D(2026, 6, 22), D(2026, 7, 6)):
        w.production("Payment Pending", on)
        w.run(str(on + dt.timedelta(days=1)))
        _is(w.mine(), "NO_ANSWER", "waiting", "claim_sent_again", "2026-07-15")
        assert w.mine()["title"] == f["title"], (w.mine()["title"], f["title"])
    # an A/R of June 29 that shows it out as well does not become the one that showed it first
    w.production("Payment Pending", D(2026, 7, 7), ar=w.ar("Payment Pending", D(2026, 6, 29)))
    w.run("2026-07-08")
    g = w.mine()
    _is(g, "NO_ANSWER", "waiting", "claim_sent_again", "2026-07-15")
    assert "Production report of Jun 15, 2026" in g["state_basis"] and "Jun 29" not in g["state_basis"], g["state_basis"]


def test_an_item_a_rule_took_off_stays_off(w, monkeypatch):
    """This run finds the visit paid under another bill, and the item leaves by that rule: EMA's Payment Pending on the old claim brings nothing
    back."""
    from remitwatch.detect import Detector
    fid = w.of(FAR).listed("Rejected")["finding_id"]
    w.next("ar", "Payment Pending", D(2026, 6, 15))
    whole = Detector.run_ema_report_claims

    def and_the_rule(self, *a, **k):
        got = whole(self, *a, **k)
        self.findings.pop(fid, None)
        self._retire(fid, "export_paid_under_another_bill")
        return got
    monkeypatch.setattr(Detector, "run_ema_report_claims", and_the_rule)
    w.run("2026-06-16")
    assert w.mine() is None


@pytest.mark.parametrize("evidence,was,on", [
    ({}, None, J15), ({"sent": "2026-05-20"}, None, J15),
    ({"status_as_of": J8}, None, J15), ({"status_as_of": J15}, None, None),         # (the report of that day still called it rejected)
    ({"sent": "2026-06-09"}, None, None), ({"sent": J22}, None, None),              # (the claim file of that send is on file: its own day counts)
    ({"sent": J8}, None, J15),                                                      # (sent on the day of that report: before it or after it, it is out now)
    ({}, {"ema": "production", "after": J8, "on": "2026-06-10"}, "2026-06-10"),     # (an earlier run saw the same send on an earlier report)
    ({}, {"ema": "production", "after": J1, "on": J8}, J15),                        # (that was the send before this one)
    ({}, {"after": J8, "on": "2026-06-10"}, J15), ({}, {"ema": "ar", "after": J8, "on": J22}, J15)])
def test_which_day_the_wait_counts_from(w, evidence, was, on):
    """EMA's reports called the claim rejected until June 8 and show it out on June 15."""
    from remitwatch.detect import Detector
    f = w.of(FAR).listed("Rejected")
    det = Detector(w.s, run_id="r9", today="2026-06-23")
    det.run()
    went = {"on": J15, "after": J8, "was": "Rejected", "now": "Payment Pending", "source": "ar"}
    got = det._out_in_ema({f["finding_id"]: (f, evidence, was)}, {f["finding_id"]: went}).get(f["finding_id"])
    assert (got and (got["on"], got["ema"])) == (on and (on, "production" if on == "2026-06-10" else "ar")), got


@pytest.mark.parametrize("who", ["the look", "a call since", "started before"])
def test_what_somebody_did_decides_once_the_look_is_due(w, who):
    """The claim went out on June 15 and is due for its look on June 22. A call a biller made since says more than the look would; and one who
    had started on the claim before it went out has it back as theirs, never as nobody's."""
    fid = w.of(NEAR).listed("Rejected")["finding_id"]
    if who == "started before":
        assert actions.apply_status(w.s.conn, fid, "in_progress", "On it", actor="Biller One", at="2026-06-11T15:00:00+00:00")
        w.s.conn.commit()
    w.next("ar", "Payment Pending", D(2026, 6, 15))
    w.run("2026-06-16")
    _is(w.mine(), "NO_ANSWER", "waiting", "claim_sent_again", "2026-06-22")
    w.production(None, D(2026, 6, 21), ar=w.ar("Payment Pending", D(2026, 6, 22), **({"action": "Claim In Process"} if who == "a call since" else {})))
    w.run("2026-06-23")
    f = w.mine()
    want = {"the look": ("work_now", "follow_up_due"), "a call since": ("waiting", "work_waiting"), "started before": ("work_now", "person_started")}[who]
    assert (f["work_state"], f["state_rule"]) == want, (f["work_state"], f["state_rule"], f["state_basis"])


def test_a_claim_no_run_had_listed_waits_from_the_day_it_went_out_too(w):
    """The practice's reports are loaded in one go: June's still had the claim in the print batch, July's shows it out. The first run after
    them waits from July's report, and does not count from April's charge."""
    w.production("Batched for Printing", D(2026, 4, 20))
    w.production(None, D(2026, 6, 5), ar=w.ar("Batched for Printing", D(2026, 6, 1)))
    w.next("ar", "Payment Pending", D(2026, 7, 6))
    w.next("ar", "Payment Pending", D(2026, 7, 13))
    w.run("2026-07-14")
    f = w.mine()
    assert f is None or (f["work_state"], f["follow_up_on"]) == ("waiting", "2026-08-05"), f and (f["work_state"], f["state_rule"], f["state_basis"])


def _on_the_ar_alone(w, case, was: str) -> dict:
    """No Production report on file holds the claim: the A/R of June 1 calls it `was`, and on June 10 it is on the list."""
    w.of(case).production(None, D(2026, 6, 5), ar=w.ar(was, D(2026, 6, 1)))
    w.run("2026-06-10")
    f = w.mine()
    assert f and f["work_state"] == "work_now", f and (f["signal"], f["work_state"], f["state_rule"])
    return f


@pytest.mark.parametrize("was", ["Rejected", "Batched for Printing"])
def test_a_claim_only_the_ar_knows_never_vanishes_while_the_ar_lists_it(w, was):
    """Its payer's time passes and every new A/R still says Payment Pending. No report on file could show an answer (Production does not hold
    the visit): it is under Can't be checked, not on no list at all. The A/R that no longer holds it, or says it was paid, lets it go."""
    before = _on_the_ar_alone(w, FAR, was)
    for on in (D(2026, 6, 15), D(2026, 8, 7), D(2026, 9, 14), D(2026, 9, 21)):
        w.next("ar", "Payment Pending", on)
        w.run((on + dt.timedelta(days=1)).isoformat())
        f = w.mine()
        assert f and f["finding_id"] == before["finding_id"] and f["signal"] == "NO_ANSWER", (on, f and f["signal"])
        assert f["work_state"] == ("waiting" if on.month == 6 else "cant_check"), (on, f["work_state"], f["state_rule"], f["state_basis"])
        assert "self-check" not in (f["hint"] or ""), f["hint"]
    w.next("ar", "Resolved/Paid", D(2026, 9, 28))
    w.run("2026-09-29")
    assert w.mine() is None


@pytest.mark.parametrize("was", ["Rejected", "Batched for Printing"])
def test_a_claim_sent_in_time_is_not_lost_when_its_filing_limit_passes(w, was):
    """The plan takes the claim until July 5. EMA's A/R of June 15 shows it out, so it went in time, whoever looked at it or not: after that
    day it can still be asked about, with the proof of its send."""
    _on_the_ar_alone(w, NEAR, was)
    w.next("ar", "Payment Pending", D(2026, 6, 15))
    w.run("2026-06-16")
    _is(w.mine(), "NO_ANSWER", "waiting", "claim_sent_again", "2026-06-22")
    w.next("ar", "Payment Pending", D(2026, 6, 22))
    w.run("2026-06-23")
    _is(w.mine(), "NO_ANSWER", "work_now", "follow_up_due", "2026-06-22")
    for on in (D(2026, 7, 6), D(2026, 8, 7), D(2026, 9, 14)):
        w.next("ar", "Payment Pending", on)
        w.run((on + dt.timedelta(days=1)).isoformat())
        f = w.mine()
        assert f and f["work_state"] in ("waiting", "work_now", "cant_check") and f["appeal_deadline"] > "2027-01-01", (
            on, f and (f["work_state"], f["state_rule"], f["appeal_deadline"], f["state_basis"]))


# --------------------------------------------------------------------------------------------- what ends it, and what is none
@pytest.mark.parametrize("said", ["Ready for Posting", "Resolved/Paid", "Denied"])
def test_an_answer_the_ar_shows_ends_the_wait(w, said):
    """The A/R of June 22 says its payer answered. Nothing of it is posted yet, and no remittance is on file."""
    _on_the_ar_alone(w, FAR, "Rejected")
    w.next("ar", "Payment Pending", D(2026, 6, 15))
    w.run("2026-06-16")
    _is(w.mine(), "NO_ANSWER", "waiting", "claim_sent_again", "2026-07-15")
    w.next("ar", said, D(2026, 6, 22))
    w.run("2026-06-23")
    f = w.mine()
    assert f is None or f["state_rule"] != "claim_sent_again", (f["work_state"], f["state_rule"], f["state_basis"])


@pytest.mark.parametrize("how", ["ar", "production"])
@pytest.mark.parametrize("again", ["Rejected", "Invalid"])
def test_turned_back_again_it_is_work_again_at_once(w, how, again):
    before = w.listed("Rejected")
    w.next(how, "Payment Pending", D(2026, 6, 15))
    w.run("2026-06-16")
    w.next(how, again, D(2026, 6, 22))
    w.run("2026-06-23")
    f = w.mine()
    assert f and f["finding_id"] == before["finding_id"] and f["work_state"] == "work_now", f and (f["signal"], f["work_state"], f["state_basis"])
    do = w.page(f["finding_id"], "2026-06-23")["next_step"]["action"]
    assert again.lower() in do.lower() and "Wait for" not in do, do
    # fixed once more: that send starts a wait of its own
    w.next(how, "Payment Pending", D(2026, 6, 29))
    w.run("2026-06-30")
    _is(w.mine(), "NO_ANSWER", "waiting", "claim_sent_again", "2026-07-29")


def test_answered_while_it_waits_it_leaves(w):
    w.listed("Rejected")
    w.next("production", "Payment Pending", D(2026, 6, 15))
    w.run("2026-06-16")
    w.production("Resolved/Paid", D(2026, 7, 10), pay(LK, "PAPER-313", 80, patient=_name(N), svc=w.svc, posted=D(2026, 7, 8), payer=w.payer, primary=w.payer))
    w.run("2026-07-11")
    assert w.mine() is None


def test_a_claim_that_was_out_all_the_time_is_still_listed(w):
    """Control: EMA called it Payment Pending from the start, and its payer never answered."""
    w.production("Payment Pending", D(2026, 4, 20))
    w.production(None, D(2026, 6, 5), ar=w.ar("Payment Pending", D(2026, 6, 1)))
    w.run("2026-06-10")
    _is(w.mine(), "NO_ANSWER", "work_now", "open", None)


def test_of_two_reports_of_one_day_the_ar_decides(w):
    w.listed("Rejected")
    w.production("Payment Pending", D(2026, 6, 15), ar=w.ar("Rejected", D(2026, 6, 15)))
    w.run("2026-06-16")
    _is(w.mine(), "REJECTED_PRE_PAYER", "work_now", "open", None)


@pytest.mark.parametrize("how", ["ar", "production"])
def test_the_items_page_says_what_happened_and_what_to_wait_for(w, how):
    before = w.listed("Rejected")
    w.next(how, "Payment Pending", D(2026, 6, 15))
    w.run("2026-06-16")
    page = w.page(before["finding_id"], "2026-06-16")
    do = page["next_step"]["action"]
    assert do.startswith("Wait for ") and "Jul 15, 2026" in do and "Rejected to Payment Pending" in do, do
    assert "claim files" not in json.dumps(page["next_step"]) and "fix" not in do.lower(), page["next_step"]
    rows = [r["text"] for r in page["story"]["rows"]]
    assert sum("went from Rejected" in t and "sent again" in t for t in rows) == 1, [t for t in rows if "went from" in t]


@pytest.mark.parametrize("how", ["ar", "production"])
def test_a_claim_that_leaves_the_batch_says_so_on_its_page(w, how):
    before = w.listed("Batched for Printing")
    w.next(how, "Payment Pending", D(2026, 6, 15))
    w.run("2026-06-16")
    page = w.page(before["finding_id"], "2026-06-16")
    rows = [r["text"] for r in page["story"]["rows"] if "left the batch" in r["text"]]
    assert len(rows) == 1 and "Jun 15, 2026" in rows[0] and "|" not in rows[0], rows
    assert not any("|" in r["text"] for r in page["story"]["rows"])


# ----------------------------------------------------------------------------------------------- a new claim in its place
OTHER = F.PAYERS["commercial"]


@pytest.mark.parametrize("was", ["Rejected", "Batched for Printing"])
def test_a_new_claim_to_the_same_payer_waits_and_keeps_that_payers_limit(w, was):
    """EMA gives a claim made anew the next number of its bill (C017, then C024). The plan takes a claim of April 6 until July 5, whatever
    its number: one look a week after the A/R first shows it."""
    before = w.of(NEAR).listed(was)
    assert actions.apply_status(w.s.conn, before["finding_id"], "in_progress", "Made it anew", actor="Biller One", at="2026-06-11T15:00:00+00:00")
    w.s.conn.commit()
    new = F.claim_id(N, 2)
    w.production(None, D(2026, 6, 14), ar=w.ar("Payment Pending", D(2026, 6, 15), claim=new))
    w.run("2026-06-16")
    f = w.mine()
    _is(f, "NO_ANSWER", "waiting", "claim_sent_again", "2026-06-22")
    # one visit, one item: the one under the new number, with what the biller recorded on the old one
    assert f["patient_control_number"] == new and f["finding_id"] != before["finding_id"], f["patient_control_number"]
    assert (f["status"], f["notes"]) == ("in_progress", "Made it anew"), (f["status"], f["notes"])
    assert [x["finding_id"] for x in json.loads(f["evidence"])["folded"]] == [before["finding_id"]]
    assert f["state_basis"].startswith(f"EMA has a new claim for this visit ({new}), first on the A/R of Jun 15, 2026"), f["state_basis"]
    assert f["title"].startswith("Sent again as a new claim by 2026-06-15 (EMA's report), no answer from "), f["title"]


@pytest.mark.parametrize("was", ["Rejected", "Batched for Printing"])
def test_a_new_claim_to_another_insurer_waits_for_that_one(w, was):
    """The patient turned out to have another plan: the biller changed the insurer in EMA and made a new claim. That plan is the one to wait
    for and to ask, by its own usual time. The first plan's filing limit of July 5 says nothing about it. What the biller wrote comes along."""
    fid = w.of(NEAR).listed(was)["finding_id"]
    assert actions.apply_status(w.s.conn, fid, "in_progress", "Found the other plan", actor="Biller One", at="2026-06-11T15:00:00+00:00")
    w.s.conn.commit()
    new = F.claim_id(N, 2)
    w.production(None, D(2026, 6, 14), ar=w.ar("Payment Pending", D(2026, 6, 15), claim=new, primary=OTHER))
    w.run("2026-06-16")
    f = w.mine()
    _is(f, "NO_ANSWER", "waiting", "claim_sent_again", "2026-07-15")
    assert (f["patient_control_number"], f["payer_group"], f["payer_name"]) == (new, "Testcare Health", OTHER), (f["patient_control_number"], f["payer_group"])
    assert (f["status"], f["notes"]) == ("in_progress", "Found the other plan"), (f["status"], f["notes"])
    assert f"({new})" in f["state_basis"] and "Testcare Health has until Jul 15, 2026 to answer" in f["state_basis"], f["state_basis"]
    assert f["title"] == "Sent again as a new claim by 2026-06-15 (EMA's report), no answer from Testcare Health yet: 99213", f["title"]
    do = w.page(f["finding_id"], "2026-06-16")["next_step"]
    assert do["action"].startswith("Wait for Testcare Health's answer") and "Jul 15, 2026" in do["action"], do["action"]
    assert "Blue Cross" not in json.dumps([do["action"], do["steps"]]) and "Jul 5, 2026" not in json.dumps([do["action"], do["steps"]]), do
    # that limit passes meanwhile: nothing is lost by it
    w.production(None, D(2026, 7, 5), ar=w.ar("Payment Pending", D(2026, 7, 6), claim=new, primary=OTHER))
    w.run("2026-07-07")
    _is(w.mine(), "NO_ANSWER", "waiting", "claim_sent_again", "2026-07-15")
    # its day passes. Only the first plan's answers are on file up to there: they say nothing of the other's, so the wait goes on
    w.production(None, D(2026, 7, 19), ar=w.ar("Payment Pending", D(2026, 7, 20), claim=new, primary=OTHER))
    w.run("2026-07-21")
    _is(w.mine(), "NO_ANSWER", "waiting", "claim_sent_again", "2026-07-28")
    # the other plan's answers run past that day too, and hold none for this claim: that plan is the one to ask
    w.production(None, D(2026, 7, 27), *activity(D(2026, 7, 27), 990, payer=OTHER, lag=6))
    w.run("2026-07-28")
    f = w.mine()
    _is(f, "NO_ANSWER", "work_now", "open", None)
    assert f["title"] == "Sent again as a new claim by 2026-06-15 (EMA's report), no answer from Testcare Health in 43 days: 99213", f["title"]
    do = w.page(f["finding_id"], "2026-07-28")["next_step"]
    assert "Testcare Health" in do["action"] and "Blue Cross" not in json.dumps([do["action"], do["steps"]]), do


@pytest.mark.parametrize("to,named", [("Riverbend Benefit Administrators", True), ("TESTCARE BENEFIT ADMINISTRATORS", False)],
                         ids=["another_company", "the_same_one"])
def test_two_companies_under_one_label_are_two_insurers(w, to, named):
    """RemitWatch keeps the companies that run employers' own plans under one label. A new claim to another of them is that company's to answer."""
    w.of(("Testcare Benefit Administrators", D(2026, 5, 20))).listed("Rejected")
    w.production(None, D(2026, 6, 14), ar=w.ar("Payment Pending", D(2026, 6, 15), claim=F.claim_id(N, 2), primary=to))
    w.run("2026-06-16")
    f = w.mine()
    _is(f, "NO_ANSWER", "waiting", "claim_sent_again", "2026-07-15")
    assert (("Riverbend" in f["title"] and "Riverbend" in f["state_basis"] and "Riverbend" in f["payer_name"]) is named), (
        f["title"], f["state_basis"], f["payer_name"])


@pytest.mark.parametrize("to,named", [("Riverbend Benefit Administrators", True), ("TESTCARE BENEFIT ADMINISTRATORS", False)],
                         ids=["another_company", "the_same_one"])
def test_two_companies_under_one_label_are_two_insurers_by_claim_file_too(w, to, named):
    """The claim file of April 9 went to one of them, which never answered. The one of June 12 went to the other: the item is that company's from
    then on, in its title, its page and its dates."""
    w.of(("Testcare Benefit Administrators", D(2026, 4, 6)))
    _claim_file(w, APRIL)
    w.production(None, D(2026, 6, 5))
    _remits_to(w, D(2026, 6, 4))
    w.run("2026-06-10")
    _is(w.mine(), "NO_ANSWER", "work_now", "open", None)
    _claim_file(w, SENT, 2, payer=to)
    w.run("2026-06-16")
    f = w.mine()
    assert (f["work_state"], f["state_rule"]) == ("waiting", "claim_sent_again"), (f["work_state"], f["state_rule"], f["state_basis"])
    do = w.page(f["finding_id"], "2026-06-16")["next_step"]
    assert (("Riverbend" in f["title"] and "Riverbend" in f["state_basis"] and "Riverbend" in f["payer_name"]) is named), (
        f["title"], f["state_basis"], f["payer_name"])
    assert ("Riverbend" in do["action"]) is named and ("Testcare" in do["action"].title()) is not named, do["action"]


def test_a_new_claim_the_first_report_already_held_starts_no_wait(w):
    """Control: the first A/R on file lists both numbers, so nobody knows how long the newer one has been out."""
    w.of(FAR).production("Rejected", D(2026, 4, 20))
    both = w.ar("Rejected", D(2026, 6, 1)) + w.ar("Payment Pending", D(2026, 6, 1), claim=F.claim_id(N, 2))
    w.production(None, D(2026, 6, 5), ar=both)
    w.run("2026-06-10")
    f = w.mine()
    assert f is None or f["state_rule"] != "claim_sent_again", (f["state_rule"], f["state_basis"])


# ------------------------------------------------------------------------------------------- a call that finds the claim there
def _never_answered(w, *, action: str | None = None) -> dict:
    """The plan never answered the claim, and takes it until July 5: on June 10 it is on the list."""
    w.of(NEAR).production("Payment Pending", D(2026, 4, 20))
    w.production(None, D(2026, 6, 5), ar=w.ar("Payment Pending", D(2026, 6, 1), action=action))
    w.run("2026-06-10")
    return w.mine()


@pytest.mark.parametrize("action", ["Claim In Process", "Pending Remit Information"])
def test_a_call_that_finds_the_claim_at_its_payer_holds_it_past_the_filing_limit(w, action):
    """A biller calls about the claim 13 days before its filing limit, hears that it is in process and records that in EMA. The plan has it,
    so that limit is met: the item waits the usual time after a call, and is not back the next day."""
    _is(_never_answered(w), "NO_ANSWER", "work_now", "open", None)
    w.production(None, D(2026, 6, 21), ar=w.ar("Payment Pending", D(2026, 6, 22), action=action))
    w.run("2026-06-23")
    f = w.mine()
    assert (f["signal"], f["work_state"], f["state_rule"]) == ("NO_ANSWER", "waiting", "work_waiting"), (f["work_state"], f["state_rule"], f["state_basis"])
    assert f["follow_up_on"] > "2026-07-05", f["follow_up_on"]
    # the wait over with no answer, it is back to be followed up: the filing limit that passed meanwhile lost nothing
    after = str(states._add(f["follow_up_on"], 1))
    w.production(None, D(2026, 6, 23), ar=w.ar("Payment Pending", dt.date.fromisoformat(after), action=action))
    w.run(after)
    f = w.mine()
    assert (f["work_state"], f["state_rule"]) == ("work_now", "follow_up_due"), (f["work_state"], f["state_rule"], f["state_basis"])


@pytest.mark.parametrize("known,state", [("first_seen", "work_now"), ("first_report", "expired")])
def test_a_claim_its_payer_has_is_never_lost_to_a_filing_limit(w, known, state, monkeypatch):
    """The same call, and no day of its own for the claim's first send: only the filing limit, long gone. The plan has the claim, so nothing is
    lost, where a call nobody can date says no such thing."""
    every_limit_confirmed(monkeypatch)
    fid = _never_answered(w)["finding_id"]
    w.production(None, D(2026, 6, 21), ar=w.ar("Payment Pending", D(2026, 6, 22), action="Claim In Process"))
    w.production(None, D(2026, 9, 20), ar=w.ar("Payment Pending", D(2026, 9, 21), action="Claim In Process"))
    w.run("2026-09-22")
    f = dict(w.s.conn.execute("SELECT * FROM findings WHERE finding_id = ?", (fid,)).fetchone())
    evidence = {k: v for k, v in json.loads(f["evidence"]).items() if k not in ("proof_until", "file_by", "file_by_early")}
    f.update(appeal_deadline="2026-07-05", legal_deadline=None, evidence=json.dumps(evidence))
    fx = states.facts_of(w.s.conn, [f], today="2026-09-22")[fid]
    if known == "first_report":
        fx["ctx"]["first_ar"] = "2026-06-22"
    x = states.decide(fx, "2026-09-22", w.s.conn)
    assert x["work_state"] == state, (x["work_state"], x["rule"], x["last_window"], x["state_basis"])


@pytest.mark.parametrize("change,met", [
    ({}, True), ({"signal": "REJECTED_PRE_PAYER"}, False), ({"signal": "NOT_SENT"}, False), ({"signal": "DENIED_MISSING_INFO"}, False),
    ({"kind": "appeal"}, False), ({"action": None}, False), ({"dated_by": "first_report"}, False), ({"row": None}, False),
    ({"ar": "rejected"}, False), ({"ar": "not_sent"}, False), ({"line": "rejected"}, False), ({"line": "void"}, False), ({"line": "paid"}, True),
    ({"line": "rejected", "line_on": "2026-05-01"}, True), ({"ar": "rejected", "line_on": "2026-07-01"}, True),            # (the older report's word)
    ({"line": "rejected", "line_on": "2026-07-01"}, False), ({"ar": "rejected", "line_on": "2026-05-01"}, False), ({"line": None, "ar": None}, True)])
def test_which_call_says_that_the_payer_has_the_claim(change, met):
    """EMA's claim action of a known day on a claim nobody answered. A note about a call may say the opposite, and a claim EMA holds as
    rejected, unsent or voided is with nobody, whatever a call said."""
    row = {"kind": change.get("kind", "call"), "action": change.get("action", True), "dated_by": change.get("dated_by", "first_seen")}
    fx = {"item": {"signal": change.get("signal", "NO_ANSWER")}, "ar": [{"status_class": change.get("ar", "pending"), "as_of": "2026-06-01"}],
          "ema": {"lines": [{"status_class": change.get("line", "pending"), "as_of": change.get("line_on", "2026-06-01")}]}}
    assert states._with_its_payer(fx, change.get("row", row)) is met


def test_a_call_of_unknown_age_leaves_time_to_send_the_claim(w):
    """Control: the first report on file already holds the action, so nobody knows how long ago the plan said so. The item is back two weeks
    before the limit."""
    f = _never_answered(w, action="Claim In Process")
    assert f["work_state"] == "waiting" and f["follow_up_on"] == "2026-06-21", (f["work_state"], f["state_rule"], f["follow_up_on"], f["state_basis"])


def test_a_call_about_a_rejected_claim_leaves_time_to_send_it(w):
    """Control: the plan never got the claim, whatever was said on the phone. It still has to go by July 5."""
    w.of(NEAR).listed("Rejected")
    w.production(None, D(2026, 6, 21), ar=w.ar("Rejected", D(2026, 6, 22), action="Claim In Process"))
    w.run("2026-06-23")
    f = w.mine()
    assert f["work_state"] == "work_now", (f["work_state"], f["state_rule"], f["follow_up_on"], f["state_basis"])


# ------------------------------------------------------------------------ the claim files and the weekly exports give the day itself
def _remits_to(w, on: dt.date, payer: str | None = None) -> None:
    """Another patient's visit on this payer's remittance of the day: its remittances on file reach it."""
    k = 700 + on.toordinal() % 200
    remit(w.s, trace=f"T{on:%m%d}{(payer or w.payer)[:2]}", paid_on=on.isoformat(), payer=payer or w.payer, claims=[
        {"pcn": F.claim_id(k), "last": "OTHER", "first": "PAT",
         "lines": [((on - dt.timedelta(days=20)).isoformat(), "99213", 150, 90, [("CO", "45", 60)])]}])
    w.s.conn.commit()


def _claim_file(w, on: dt.date, sub: int = 1, payer: str | None = None) -> None:
    last, first = _name(N).split(", ", 1)
    send(w.s, w.tmp, [clm837(F.claim_id(N, sub), [("99213", "150", w.svc.strftime("%Y%m%d"))], payer=(payer or w.payer, "TST01"),
                             who=(last.upper(), first.upper()))], on.strftime("%Y%m%d"))


def _export(w, word: str, made: dt.date, submitted: dt.date) -> None:
    """EMA's weekly exports pulled on `made`: the claim's charge (once) and its status, with EMA's submission date."""
    c, cid = w.s.conn, F.claim_id(N)
    if not c.execute("SELECT 1 FROM ema_rows WHERE claim_id = ? AND family = 'charge_lines'", (cid,)).fetchone():
        ema(c, cid, cpt="99213", service_date=w.svc.isoformat(), bill_created=(w.svc + dt.timedelta(days=1)).isoformat(), charges_cents=15000,
            payer=w.payer, payer_id="TST01", source_sha256=f"charges-{made}")
    ema(c, cid, family="claim_status", claim_status=word, claim_submission_date=submitted.isoformat(), service_date=w.svc.isoformat(), cpt="99213",
        payer=w.payer, source_sha256=f"status-{made}")
    for family, sha in (("claim_status", f"status-{made}"), ("charge_lines", f"charges-{made}")):
        c.execute("INSERT OR IGNORE INTO ema_sources (source_name, sha256, family, created_at, rows, recorded_at) VALUES (?,?,?,?,?,?)",
                  (f"{family} {made}.xlsx", sha, family, f"{made}T08:00:00", 1, f"{made}T09:00:00"))
    c.commit()
    _remits_to(w, made - dt.timedelta(days=1))


APRIL, SENT = D(2026, 4, 9), D(2026, 6, 12)         # its first send, and the day the biller sent it again


@pytest.mark.parametrize("april_file", [True, False], ids=["", "known_from_ema_alone"])
@pytest.mark.parametrize("ema_first", [True, False], ids=["emas_report_first", "the_claim_file_first"])
def test_the_claim_file_of_the_new_send_says_the_day_itself(w, ema_first, april_file):
    """The claim file of the new send reaches RemitWatch after EMA's report that shows it out, or before it: one item, that waits from the
    day the file was made, and when nothing came is asked about by that day. The same where only EMA's reports knew the claim before."""
    w.of(FAR)
    if april_file:
        _claim_file(w, APRIL)
    _remits_to(w, D(2026, 6, 4))
    before = w.listed("Rejected")
    actions.apply_status(w.s.conn, before["finding_id"], "in_progress", "Fixed the policy number", actor="Biller One", at="2026-06-11T15:00:00+00:00")
    w.s.conn.commit()
    if ema_first:
        w.next("ar", "Payment Pending", D(2026, 6, 15))
        _remits_to(w, D(2026, 6, 14))
        w.run("2026-06-16")
        _is(w.mine(), "NO_ANSWER", "waiting", "claim_sent_again", "2026-07-15")
    _claim_file(w, SENT)
    w.run("2026-06-20")
    f = w.mine()
    _is(f, "NO_ANSWER", "waiting", "claim_sent_again", "2026-07-12")
    assert f["title"] == "Sent again 2026-06-12, no answer from Medicare Test Region yet: 99213", f["title"]
    assert "Rejected" not in (f["hint"] or ""), f["hint"]
    assert f["state_basis"] == ("Sent again on Jun 12, 2026" + (", after EMA called it Rejected (Jun 1, 2026)" if ema_first or not april_file else "") +
                                ": Medicare (other) has until Jul 12, 2026 to answer"), f["state_basis"]
    assert "the claim files show it sent to " in w.page(f["finding_id"], "2026-06-20")["next_step"]["headline"]
    w.next("ar", "Payment Pending", D(2026, 8, 7))
    _remits_to(w, D(2026, 8, 6))
    w.run("2026-08-08")
    f = w.mine()
    _is(f, "NO_ANSWER", "work_now", "person_started", None)
    assert f["title"] == "Sent electronically 2026-06-12, no answer from Medicare Test Region in 55 days: 99213", f["title"]
    assert (f["status"], f["notes"]) == ("in_progress", "Fixed the policy number"), (f["status"], f["notes"])       # (the biller's work stays with it)


@pytest.mark.parametrize("sub", [1, 2], ids=["the_same_number", "a_new_number"])
@pytest.mark.parametrize("was", ["Rejected", "Batched for Printing"])
def test_known_from_production_alone_it_stays_one_item(w, was, sub):
    """Production carries no claim number: its item is known by EMA's own link. The claim file of the new send brings the number, and later an
    item of its own under it. There is one item all along, and what the biller wrote stays with it."""
    w.of(FAR)
    _remits_to(w, D(2026, 6, 4))
    w.production(was, D(2026, 4, 20))
    w.production(was, D(2026, 6, 1))
    w.run("2026-06-10")
    f = w.mine()
    assert (f["patient_control_number"], f["work_state"]) == (None, "work_now"), (f["patient_control_number"], f["work_state"])
    assert actions.apply_status(w.s.conn, f["finding_id"], "in_progress", "Fixed the policy number", actor="Biller One", at="2026-06-11T15:00:00+00:00")
    w.s.conn.commit()
    w.production("Payment Pending", D(2026, 6, 15))
    _claim_file(w, SENT, sub)
    _remits_to(w, D(2026, 6, 14))
    w.run("2026-06-20")
    _is(w.mine(), "NO_ANSWER", "waiting", "claim_sent_again", "2026-07-12")
    w.production("Payment Pending", D(2026, 8, 7))
    _remits_to(w, D(2026, 8, 6))
    w.run("2026-08-08")
    f = w.mine()
    _is(f, "NO_ANSWER", "work_now", "open", None)
    assert (f["patient_control_number"], f["status"], f["notes"]) == (F.claim_id(N, sub), "in_progress", "Fixed the policy number"), dict(f)
    said = "Biller One marked Started on Jun 11, 2026: the chase's notes are here"
    assert said in f["state_basis"], f["state_basis"]
    w.run("2026-08-09")                             # (the next run finds the hand-over on record)
    assert said in w.mine()["state_basis"], w.mine()["state_basis"]


@pytest.mark.parametrize("by", ["claim_file", "export"])
def test_a_send_with_a_day_of_its_own_is_never_asked_for_again_after_the_limit(w, by):
    """A plan that takes claims for 90 days, until July 5. The claim file, or the submission date in EMA's weekly export, says the biller sent
    it again on June 12: one look while a new claim can still go, and after July 5 nothing asks for one."""
    w.of(NEAR)
    if by == "export":
        _export(w, "Rejected", D(2026, 6, 1), APRIL)
        w.production(None, D(2026, 6, 5))
        w.run("2026-06-10")
        assert w.mine()["signal"] == "REJECTED_PRE_PAYER"
        _export(w, "Payment Pending", D(2026, 6, 15), SENT)
    else:
        _claim_file(w, APRIL)
        _remits_to(w, D(2026, 6, 4))
        w.listed("Rejected")
        _claim_file(w, SENT)
    w.run("2026-06-16")
    f = w.mine()
    _is(f, "NO_ANSWER", "waiting", "claim_sent_again", "2026-06-21")
    assert f["title"] == "Sent again 2026-06-12, no answer from Anthem / BCBS yet: 99213", f["title"]
    said = "EMA shows it sent to" if by == "export" else "the claim files show it sent to"
    assert said in w.page(f["finding_id"], "2026-06-16")["next_step"]["headline"], w.page(f["finding_id"], "2026-06-16")["next_step"]
    w.run("2026-06-23")
    f = w.mine()
    _is(f, "NO_ANSWER", "work_now", "follow_up_due", "2026-06-21")
    assert "after Jul 5, 2026 no new claim can go" in f["state_basis"] and said in f["state_basis"], f["state_basis"]
    for day in ("2026-07-08", "2026-07-20", "2026-08-20"):
        w.run(day)
        f = w.mine()
        assert f and f["work_state"] in ("waiting", "work_now", "cant_check") and f["appeal_deadline"] > "2027-01-01", (day, f and (f["work_state"], f["state_rule"]))
        told = json.dumps(w.page(f["finding_id"], day)["next_step"])
        assert "by Jul 5, 2026" not in told and "after Jul 5, 2026 no new claim" not in told, (day, told)


@pytest.mark.parametrize("case", [FAR, NEAR])
def test_a_weekly_export_that_shows_the_claim_out_starts_the_wait(w, case):
    """EMA's weekly export gives the claim's status with the submission date of its first send: the newer export's own day starts the wait."""
    w.of(case)
    _export(w, "Rejected", D(2026, 6, 1), APRIL)
    w.production(None, D(2026, 6, 5))
    w.run("2026-06-10")
    before = w.mine()
    _is(before, "REJECTED_PRE_PAYER", "work_now", "open", None)
    _export(w, "Payment Pending", D(2026, 6, 15), APRIL)
    w.run("2026-06-16")
    f = w.mine()
    _is(f, "NO_ANSWER", "waiting", "claim_sent_again", "2026-07-15" if case == FAR else "2026-06-22")
    assert f["finding_id"] == before["finding_id"] and "first on the claim status export of Jun 15, 2026" in f["state_basis"], f["state_basis"]
    _export(w, "Payment Pending", D(2026, 6, 20), APRIL)
    w.run("2026-06-21")
    _is(w.mine(), "NO_ANSWER", "waiting", "claim_sent_again", "2026-07-15" if case == FAR else "2026-06-22")


# ------------------------------------------------------------------------------------------------- the second payer's claim
SECOND = F.PAYERS["commercial"]                    # Testcare Health


def _second_payers(w, first: str, second: str, on: dt.date, *rows, ar_on: dt.date | None = None) -> None:
    """The reports of day `on`: Medicare paid its part of the visit, Production calls the visit `first` (its status is the first claim's), and the
    A/R (of `ar_on`) holds the second payer's claim, C002, as `second`."""
    paid = pay(LK, "88123", 70, cpt="99213", patient=_name(N), svc=w.svc, posted=D(2026, 4, 28), payer=w.payer, primary=w.payer, secondary=SECOND,
               allowed=90)
    w.production(first, on, paid, *rows, ar=w.ar(second, ar_on or on, claim=F.claim_id(N, 2), coverage="Secondary", secondary=SECOND, current=20))


@pytest.mark.parametrize("was", ["Rejected", "Batched for Printing"])
@pytest.mark.parametrize("ar_on", [D(2026, 6, 5), D(2026, 6, 3)], ids=["one_day", "the_ar_two_days_older"])
def test_a_second_payers_claim_is_read_from_the_ar(w, was, ar_on):
    """EMA's A/R calls the claim to the second payer Rejected, or in the batch. Production's status speaks of the visit's first claim, paid in
    April: a Production report two days newer than the A/R does not make the second claim a paid one."""
    _second_payers(w.of(FAR), "Resolved/Paid", was, D(2026, 6, 5), ar_on=ar_on)
    w.run("2026-06-10")
    f = w.mine()
    assert f, "the second payer's claim is on no list"
    assert (f["signal"], f["work_state"], f["payer_name"]) == ("REJECTED_PRE_PAYER" if was == "Rejected" else "NOT_SENT", "work_now", SECOND)


@pytest.mark.parametrize("was", ["Rejected", "Batched for Printing"])
def test_a_second_payers_claim_sent_again_waits_for_the_second_payer(w, was):
    _second_payers(w.of(FAR), "Resolved/Paid", was, D(2026, 6, 5))
    w.run("2026-06-10")
    before = w.mine()
    assert before and before["payer_name"] == SECOND
    # Production calls the visit Payment Pending (its first claim, sent again), and the A/R the second claim what it was: nothing went out
    _second_payers(w, "Payment Pending", was, D(2026, 6, 8))
    w.run("2026-06-12")
    f = w.mine()
    assert (f["signal"], f["work_state"]) == (before["signal"], "work_now"), (f["signal"], f["work_state"], f["state_basis"])
    _second_payers(w, "Resolved/Paid", "Payment Pending", D(2026, 6, 15))
    w.run("2026-06-16")
    f = w.mine()
    _is(f, "NO_ANSWER", "waiting", "claim_sent_again", "2026-07-15")
    assert f["payer_name"] == SECOND and "Testcare Health has until Jul 15, 2026 to answer" in f["state_basis"], (f["payer_name"], f["state_basis"])
    # its time passes, and nothing of the second payer's is posted: it is the one to ask
    _second_payers(w, "Resolved/Paid", "Payment Pending", D(2026, 8, 6), *activity(D(2026, 8, 6), 992, payer=SECOND, lag=6))
    w.run("2026-08-07")
    f = w.mine()
    assert f and f["payer_name"] == SECOND and "Testcare Health" in f["title"], f and (f["payer_name"], f["title"])


@pytest.mark.parametrize("answer", [("CO", "16", 0), ("CO", "45", 20)], ids=["refused", "paid"])
def test_an_answer_posted_between_the_two_reports_starts_no_wait(w, answer):
    """Rejected on June 1; the payer's answer posted on June 12; Payment Pending on the A/R of June 15 (EMA's status lags the posting). The answer
    is the claim's newest word: nobody waits for one."""
    w.of(FAR).listed("Rejected")
    grp, code, paid = answer
    rows = [pay(LK, "88124", paid, cpt="99213", patient=_name(N), svc=w.svc, posted=D(2026, 6, 12), payer=w.payer, primary=w.payer, allowed=90 if paid else None)]
    if not paid:
        rows.append(adj(LK, f"{grp}-{code}", 150, patient=_name(N), svc=w.svc, posted=D(2026, 6, 12), payer=w.payer, primary=w.payer))
    w.production("Payment Pending", D(2026, 6, 14), *rows, ar=w.ar("Payment Pending", D(2026, 6, 15)))
    w.run("2026-06-16")
    f = w.mine()
    assert f is None or f["state_rule"] != "claim_sent_again", (f["work_state"], f["state_rule"], f["state_basis"])


def test_a_claim_never_answered_and_sent_again_keeps_the_proof_of_its_first_send(w):
    """Sent on April 9, in time, and never answered; sent again on June 12 by claim file. The plan takes a claim until July 5. While that day is
    ahead one look tells whether the plan has it; once it has passed, the first send's own proof still stands, and nothing asks for a new claim."""
    w.of(NEAR)
    _claim_file(w, APRIL)
    w.production(None, D(2026, 6, 5))
    _remits_to(w, D(2026, 6, 4))
    w.run("2026-06-10")
    before = w.mine()
    _is(before, "NO_ANSWER", "work_now", "open", None)
    assert before["appeal_deadline"] == "2026-07-05", before["appeal_deadline"]
    _claim_file(w, SENT)
    w.run("2026-06-16")
    _is(w.mine(), "NO_ANSWER", "waiting", "claim_sent_again", "2026-06-21")
    w.run("2026-06-23")
    _is(w.mine(), "NO_ANSWER", "work_now", "follow_up_due", "2026-06-21")
    for day in ("2026-07-08", "2026-07-20"):
        w.run(day)
        f = w.mine()
        assert f and f["work_state"] in ("waiting", "work_now", "cant_check") and f["appeal_deadline"] > "2027-01-01", (
            day, f and (f["work_state"], f["state_rule"], f["appeal_deadline"], f["state_basis"]))
        assert "on time" in f["deadline_basis"], f["deadline_basis"]
        told = json.dumps(w.page(f["finding_id"], day)["next_step"])
        assert "by Jul 5, 2026" not in told and "after Jul 5, 2026 no new claim" not in told, (day, told)


def test_a_new_claim_made_after_the_limit_keeps_the_proof_of_the_first_send(w):
    """Sent on April 9, in time, and never answered. The practice makes a new claim for the visit, first on the A/R of July 13: the plan's
    limit of July 5 has passed, and the first claim's own send still shows that the visit was billed in time."""
    w.of(NEAR)
    _claim_file(w, APRIL)
    w.production(None, D(2026, 6, 5), ar=w.ar("Payment Pending", D(2026, 6, 1)))
    _remits_to(w, D(2026, 6, 4))
    w.run("2026-06-10")
    _is(w.mine(), "NO_ANSWER", "work_now", "open", None)
    w.production(None, D(2026, 7, 12), ar=w.ar("Payment Pending", D(2026, 7, 13), claim=F.claim_id(N, 2)))
    _remits_to(w, D(2026, 7, 12))
    w.run("2026-07-14")
    f = w.mine()
    assert f and f["work_state"] in ("waiting", "work_now"), f and (f["work_state"], f["state_rule"], f["state_basis"], f["deadline_basis"])
    assert f["appeal_deadline"] > "2027-01-01" and "on time" in f["deadline_basis"], (f["appeal_deadline"], f["deadline_basis"])


# ---------------------------------------------------------------------------------------------- the reader of EMA's reports, on its own
CID = F.claim_id(N)


@pytest.mark.parametrize("was,now,reads", [
    ("Denied", "Payment Pending", "again"), ("Rejected", "Payment Pending", "again"), ("Invalid", "Payment Pending", "again"),
    ("Resolved/Paid", "Payment Pending", "again"), ("Denied", "Batched for Printing", "again"), ("Invalid", "Batched for Sending", "again"),
    ("DENIED ", "payment  pending", "again"),
    ("Batched for Printing", "Payment Pending", "out"), ("Batched for Sending", "Payment Pending", "out"),
    ("Batched for Printing", "Insurance Reprocessing", "out"),
    ("Payment Pending", "Payment Pending", ""), ("Batched for Printing", "Batched for Sending", ""), ("Batched for Printing", "Denied", ""),
    ("Insurance Reprocessing", "Payment Pending", ""), ("Medical Records Sent", "Payment Pending", ""), ("Denied", "Rejected", ""),
    ("Denied", "Insurance Reprocessing", ""), ("A Word Nobody Knows", "Payment Pending", ""), ("", "Payment Pending", ""),
    (None, "Payment Pending", ""), ("Denied", None, ""), ("Denied", "", "")])
def test_what_a_change_of_status_says(was, now, reads):
    """A claim sent again; a claim that left one of EMA's batches, which is no new send; or nothing."""
    assert (er.sent_again(was, now), er.left_batch(was, now)) == (reads == "again", reads == "out"), (was, now)


def _status_rows(conn, *rows) -> None:
    """(where, day, status[, coverage[, claim id[, more columns]]]): the A/R's history of the claim (its first and its newest status), an
    export's row, the Production report's line, or a change the ledger kept of two of those ((the day of the older, of the newer), the
    older one's status)."""
    for i, (where, on, status, *more) in enumerate(rows):
        cid = more[1] if len(more) > 1 else CID
        if where == "production":
            conn.execute("INSERT OR REPLACE INTO ema_lines (link, svc, cpt, status, status_class, as_of) VALUES (?,?,?,?,?,?)",
                         (LK, "2026-04-06", "99213", status, er.status_class(status), on))
        elif where == "change":
            conn.execute("INSERT INTO ema_link_events (link, kind, value, first_seen) VALUES (?,?,?,?)",
                         (LK, "left_batch" if "Batched" in status else "resent", f"{status}|{on[0]}", on[1]))
        elif where == "ar":
            conn.execute("""INSERT INTO ema_ar_items (item_key, party, coverage, claim_id, link, cpt, svc, first_seen, last_seen, first_status, last_status)
                            VALUES (?,?,?,?,?,?,?,?,?,?,?)""", (f"I|{cid}|{i}", "Insurance", more[0] if more else "Primary", cid, LK, "99213", "2026-04-06",
                                                                on[0], on[1], status[0], status[1]))
            for col, v in (more[2] if len(more) > 2 else {}).items():
                conn.execute(f"UPDATE ema_ar_items SET {col} = ? WHERE item_key = ?", (v, f"I|{cid}|{i}"))
        else:
            _N[0] += 1
            ema(conn, cid, family="claim_status", claim_status=status, source_sha256=f"st-{on}")
            conn.execute("INSERT OR IGNORE INTO ema_sources (source_name, sha256, family, created_at, rows, recorded_at) VALUES (?,?,?,?,?,?)",
                         (f"status {on}.xlsx", f"st-{on}", "claim_status", f"{on}T08:00:00", 1, f"{on}T09:00:00"))
    conn.commit()


_N = [0]


@pytest.mark.parametrize("rows,want", [
    ([("ar", (J1, J15), ("Rejected", "Payment Pending"))], (J15, J1, "Rejected", "ar")),
    # an export of the same day says so too: its day is its own (the A/R's newest day moves with every report)
    ([("ar", (J1, J15), ("Rejected", "Payment Pending")), ("export", J15, "Payment Pending")], (J15, J1, "Rejected", "export")),
    ([("ar", (J1, J15), ("Rejected", "Payment Pending")), ("export", J15, "Rejected")], (J15, J15, "Rejected", "ar")),
    # an export between the two dates it better
    ([("ar", (J1, J15), ("Rejected", "Payment Pending")), ("export", J8, "Payment Pending")], (J8, J1, "Rejected", "export")),
    ([("ar", (J1, J15), ("Rejected", "Payment Pending")), ("export", J8, "Invalid")], (J15, J8, "Invalid", "ar")),
    ([("export", J1, "Batched for Printing"), ("export", J8, "Payment Pending"), ("export", J15, "Payment Pending")],
     (J8, J1, "Batched for Printing", "export")),
    # back again after it went out, or never out
    ([("export", J1, "Payment Pending"), ("export", J8, "Rejected")], None),
    ([("export", J1, "Rejected"), ("export", J8, "Invalid")], None),
    ([("export", J1, "Payment Pending"), ("export", J8, "Payment Pending")], None),
    # answered or paid since; an answer before that send ends nothing
    ([("export", J1, "Rejected"), ("export", J8, "Payment Pending"), ("export", J15, "Resolved/Paid")], None),
    ([("export", J1, "Rejected"), ("export", J8, "Payment Pending"), ("export", J15, "Ready for Posting")], None),
    ([("export", J1, "Resolved/Paid"), ("export", J8, "Rejected"), ("export", J15, "Payment Pending")], (J15, J8, "Rejected", "export")),
    # refused by its payer, and out again
    ([("export", J1, "Denied"), ("export", J8, "Payment Pending")], (J8, J1, "Denied", "export")),
    # a status nobody knows says nothing
    ([("export", J1, "Rejected"), ("export", J8, "Some New Status")], None),
    ([("export", J1, "Rejected"), ("export", J8, "Payment Pending"), ("export", J15, "Some New Status")], (J8, J1, "Rejected", "export")),
    # the Production report against an A/R that was older, and two of its own (the first day is the change's, not the newest report's)
    ([("ar", (J1, J1), ("Rejected", "Rejected")), ("production", J15, "Payment Pending")], (J15, J1, "Rejected", "production")),
    ([("change", (J1, J8), "Rejected"), ("production", J22, "Payment Pending")], (J8, J1, "Rejected", "production")),
    ([("change", (J1, J8), "Batched for Printing"), ("production", J22, "Payment Pending")], (J8, J1, "Batched for Printing", "production")),
    ([("change", (J1, J8), "Rejected"), ("production", J22, "Rejected")], None),
    # what the A/R's own history kept, where its first and its newest status say nothing
    ([("ar", (J1, J22), ("Payment Pending", "Payment Pending"), "Primary", CID, {"resent_on": J15, "resent_from": "Rejected", "resent_after": J8})],
     (J15, J8, "Rejected", "ar")),
    ([("ar", (J1, J22), ("Payment Pending", "Payment Pending"), "Primary", CID, {"left_batch_on": J15, "left_batch_after": J8})],
     (J15, J8, "Batched for Printing", "ar")),
    # the second payer's claim: Production's words are the first claim's
    ([("ar", (J1, J8), ("Rejected", "Rejected"), "Secondary"), ("production", J15, "Payment Pending")], None),
    ([("ar", (J1, J15), ("Rejected", "Payment Pending"), "Secondary"), ("production", J22, "Denied")], (J15, J1, "Rejected", "ar")),
], ids=["ar", "same_day_agrees", "same_day_differs", "export_between", "still_not_out_between", "exports_alone", "back_again", "never_out",
        "always_out", "paid_since", "answered_since", "paid_long_before", "denied_then_out", "unknown_status", "unknown_status_since",
        "production", "production_change", "production_left_batch", "production_back_again", "ar_kept_a_send", "ar_kept_a_batch",
        "second_payer_not_by_production", "second_payer_by_the_ar"])
def test_what_the_reports_say_of_a_claim_that_went_out(w, rows, want):
    _status_rows(w.s.conn, *rows)
    got = ec.went_out(w.s.conn, [(CID, LK)])
    g = got.get((CID, LK))
    assert (g and (g["on"], g["after"], g["was"], g["source"])) == want, got
    assert ec.went_out(w.s.conn, []) == {} and ec.went_out(w.s.conn, [(None, None)]) == {}
    assert ec.went_out(w.s.conn, [(F.claim_id(N + 1), LK + 1)]) == {}


def test_a_claim_known_by_its_ema_number_alone_is_never_read_as_the_second_payers(w):
    """EMA gives both insurers' claims of a visit one number, so a claim nobody knows the id of is the first one's: the A/R's Secondary line that
    went out again says nothing of it, its Primary line does."""
    _status_rows(w.s.conn, ("ar", (J1, J15), ("Rejected", "Payment Pending"), "Secondary", F.claim_id(N, 2)))
    assert ec.went_out(w.s.conn, [(None, LK)]) == {}
    _status_rows(w.s.conn, ("ar", (J1, J8), ("Rejected", "Payment Pending"), "Primary", F.claim_id(N, 3)))
    got = ec.went_out(w.s.conn, [(None, LK)])
    assert (got[(None, LK)]["on"], got[(None, LK)]["was"]) == (J8, "Rejected"), got


@pytest.mark.parametrize("first,side,out", [(True, "Primary", True), (True, "Secondary", False), (False, "Primary", False)])
def test_which_number_is_a_claim_made_anew(w, first, side, out):
    """The bill's later number on the coverage that pays first; the second insurer's claim of the visit has one too. And a claim of one number,
    first listed on a later A/R than another patient's, was never made anew."""
    new = F.claim_id(N, 2)
    _status_rows(w.s.conn, ("ar", (J1, J1), ("Rejected", "Rejected"), "Primary", CID if first else F.claim_id(N + 1)),
                 ("ar", (J15, J22), ("Payment Pending", "Payment Pending"), side, new if first else CID))
    got = ec.went_out(w.s.conn, [(CID, LK)]).get((CID, LK))
    assert (got and got["claim"]) == (new if out else None), got


@pytest.mark.parametrize("held,own,new,out,before,older", [
    (J1, None, J15, J15, J1, "Rejected"),       # the claim was rejected; two weeks later a new number is out
    (J15, None, J15, None, None, None),         # the first A/R on file already holds it: nobody knows since when
    (J1, J22, J15, J22, None, None),            # the claim itself went out after the new number did: its own send is the newest
    (J1, J8, J15, J15, J8, "Payment Pending")])
def test_the_day_of_a_new_number(w, held, own, new, out, before, older):
    """`held`: the A/R that called the claim rejected; `own`: the one that shows this claim out again; `new`: the first with the new number.
    `before`: the last A/R that did not have it; `older`: what the A/R last called the number before it."""
    _status_rows(w.s.conn, ("ar", (held, own or held), ("Rejected", "Payment Pending" if own else "Rejected")),
                 ("ar", (new, J22), ("Payment Pending", "Payment Pending"), "Primary", F.claim_id(N, 2)))
    got = ec.went_out(w.s.conn, [(CID, LK)]).get((CID, LK))
    assert (got and (got["on"], bool(got.get("claim")), got.get("before"), got.get("older"))) == (out and (out, out == new, before, older)), got


def test_the_number_before_a_new_one_is_the_one_just_before_it(w):
    """Billed a third time: the A/R of June 1 had the first number pending, that of June 8 the second one rejected."""
    second, third = F.claim_id(N, 2), F.claim_id(N, 3)
    _status_rows(w.s.conn, ("ar", (J1, J1), ("Payment Pending", "Payment Pending")), ("ar", (J8, J8), ("Rejected", "Rejected"), "Primary", second),
                 ("ar", (J15, J22), ("Payment Pending", "Payment Pending"), "Primary", third))
    got = ec.went_out(w.s.conn, [(CID, LK)])[(CID, LK)]
    assert (got["claim"], got["on"], got["before"], got["older"]) == (third, J15, J8, "Rejected"), got


def test_a_patients_row_of_the_ar_says_nothing_of_the_claim(w):
    _status_rows(w.s.conn, ("ar", (J1, J15), ("Rejected", "Payment Pending")))
    w.s.conn.execute("UPDATE ema_ar_items SET party = 'Patient'")
    w.s.conn.commit()
    assert ec.went_out(w.s.conn, [(CID, LK)]) == {}


@pytest.mark.parametrize("order", [1, -1])
@pytest.mark.parametrize("newest,gone,out", [("Denied", "Payment Pending", False), ("Payment Pending", "Rejected", True)])
def test_a_new_numbers_status_is_that_of_its_newest_line(w, newest, gone, out, order):
    """One line of the new claim left the A/R a week before the other: the claim's status is what the newest A/R says of it."""
    new = F.claim_id(N, 2)
    lines = [("ar", (J8, J22), ("Payment Pending", newest), "Primary", new), ("ar", (J8, J15), ("Payment Pending", gone), "Primary", new)]
    _status_rows(w.s.conn, ("ar", (J1, J1), ("Rejected", "Rejected")), *lines[::order])
    got = ec.went_out(w.s.conn, [(CID, LK)]).get((CID, LK))
    assert (got and got["claim"]) == (new if out else None), got


@pytest.mark.parametrize("by", ["claim_file", "export"])
def test_a_new_number_with_a_send_of_its_own_is_left_to_that(w, by):
    """The A/R of June 15 holds C002, out with its payer. A claim file or a weekly export that holds C002 says itself when it went out."""
    new = F.claim_id(N, 2)
    _status_rows(w.s.conn, ("ar", (J1, J1), ("Rejected", "Rejected")), ("ar", (J15, J15), ("Payment Pending", "Payment Pending"), "Primary", new))
    got = ec.went_out(w.s.conn, [(CID, LK)])[(CID, LK)]
    assert (got["claim"], got["on"], got["was"]) == (new, J15, None), got
    if by == "claim_file":
        _claim_file(w.of(FAR), D(2026, 6, 12), 2)
    else:
        _status_rows(w.s.conn, ("export", J22, "Payment Pending", "Primary", new))
    assert ec.went_out(w.s.conn, [(CID, LK)]) == {}
