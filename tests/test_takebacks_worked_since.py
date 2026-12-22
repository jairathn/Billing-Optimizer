"""
A payment the payer took back, worked since: the item waits for the payer's answer, then is a follow-up (the review of release 3).

A takeback of Kentucky Medicaid's stays on the list for the 12 months a corrected or new claim can go in (the owner's answer to
question 1 of 22 Dec 2026). Its step asks for that claim, but nothing read whether it had gone: the item said "find out why" for
as long as the claim could be sent. Now the evidence every denial is read by decides here too: a billing note, an electronic
claim, EMA's export, a person's entry. The claim is followed up inside its own limit, a dispute inside the dispute's, and work
from before the payer took the money is no work on it.

Invented data only (tests/test_states.py's builders: an invented claim id, payer names of tests, round amounts).
"""
from __future__ import annotations

import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import story  # noqa: E402
from remitwatch.detect import Detector  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.test_706_worked_rules import CALLED, other_row  # noqa: E402
from tests.test_scoreboard_year import store  # noqa: E402,F401
from tests.test_states import _env, charge, later, ledger, ln, load, pay, remit  # noqa: E402,F401

D = dt.date
PCN = F.claim_id(1)
# the payer as its 835 and as EMA name it, its claim filing, the item's group
KY = ("KY MEDICAID TEST", "KY Medicaid Test", "MC")
ANTHEM = ("BLUE CROSS TEST", "Blue Cross Test", "12")
CLOSES = "2027-03-02"           # 12 months from the service, Mar 2, 2026
DISPUTE = "2026-05-25"          # Kentucky Medicaid's last day to dispute a takeback of Apr 20, 2026


def taken_back(s, ledger, tmp_path, who=KY, note: str | None = None, seen: dt.date = D(2026, 9, 7), posted_late: int = 0,  # noqa: F811
               action: str | None = None) -> None:
    """99213 of Mar 2, paid $80.00 on Mar 28 and taken back whole on Apr 20, 2026; EMA holds both postings, and its A/R of `seen`
    the line, Payment Pending, with the billing `note`. `posted_late`: EMA posts the takeback only on Sep 3, under the check of
    this number. `action`: EMA's claim action on the line, there on its very first A/R (Apr 10) already."""
    name, primary, cfi = who
    remit(s, trace=F.check_no(1), paid_on="2026-03-28", payer=name, claims=[
        {"pcn": PCN, "cfi": cfi, "pccn": "ICN1", "lines": [ln("99213", 150, 80.00, [("CO", "45", 70.00)], allowed=80.00, lcn="1")]}])
    remit(s, trace=F.check_no(2), paid_on="2026-04-20", payer=name, claims=[
        {"pcn": PCN, "cfi": cfi, "pccn": "ICN1", "status": "22", "lines": [ln("99213", -150, -80.00, [("CO", "45", -70.00)], lcn="1")]}])
    back = pay(F.link_no(1), F.check_no(posted_late or 2), -80.00, posted=D(2026, 9, 3) if posted_late else D(2026, 4, 22), payer=primary)
    line = lambda aging, note=None: F.ar_row(claim=PCN, link=F.link_no(1), svc=D(2026, 3, 2), cpt="99213", status="Payment Pending",  # noqa: E731
                                             current=80.00, aging=aging, note=note, action=action, primary=primary)
    load(s, ledger, tmp_path, [charge(F.link_no(1), primary=primary), later(posted=D(2026, 4, 10)),
                               pay(F.link_no(1), F.check_no(1), 80.00, payer=primary)] + ([] if posted_late else [back]),
         ar_rows=[other_row(D(2026, 4, 10))] + ([line(D(2026, 4, 10))] if action else []))
    load(s, ledger, tmp_path, [later(link=80, posted=seen)] + ([back] if posted_late else []),
         ar_rows=[other_row(seen)] + ([line(seen, note)] if note or action else []))


def on(s, today: str) -> dict:
    """The bill's one item as an analysis on `today` leaves it."""
    Detector(s, run_id=f"r{today}", today=today).run()
    (r,) = [dict(r) for r in s.query("SELECT * FROM findings WHERE COALESCE(stale, 0) = 0 AND patient_control_number = ?", (PCN,))]
    assert r["signal"] == "TAKEBACK"
    return r


def state(r: dict) -> tuple:
    return r["work_state"], r["state_rule"], r["follow_up_on"]


def test_a_billing_note_that_the_claim_was_resubmitted_holds_it(store, ledger, tmp_path):  # noqa: F811
    """The note says the claim went again on Sep 1: it waits, comes back as a follow-up, and is lost only after the claim's own
    limit. Before, "find out why, then send a corrected or new claim" on every one of these days."""
    taken_back(store, ledger, tmp_path, note="Test note: resubmitted fixture claim 9/1/26")
    r = on(store, "2026-09-08")
    assert state(r) == ("waiting", "work_waiting", "2026-10-23"), r["state_basis"]
    said = story.explain(store.conn, r["finding_id"], ledger=None, today="2026-09-08")["next_step"]
    assert said["action"].startswith("Wait for Medicaid KY's answer to the resubmitted claim (sent Sep 1, 2026)")
    assert "before Mar 2, 2027" in " ".join(said["steps"]) and "May 20" not in " ".join(said["steps"]), said["steps"]
    assert state(on(store, "2026-12-20"))[:2] == ("work_now", "follow_up_due")
    assert on(store, "2027-03-03")["work_state"] == "expired"


def test_a_dispute_is_followed_up_inside_its_own_window(store, ledger, tmp_path):  # noqa: F811
    """Appealed on May 1, inside the 30 days: it waits for that answer and is due again before the window to dispute closes,
    where a claim sent again would have until next March."""
    taken_back(store, ledger, tmp_path, note="Test note: appealed fixture claim 5/1/26", seen=D(2026, 5, 4))
    r = on(store, "2026-05-05")
    assert r["work_state"] == "waiting" and r["state_rule"] == "work_waiting", r["state_basis"]
    assert "2026-05-05" < r["follow_up_on"] <= DISPUTE, r["follow_up_on"]
    assert on(store, "2026-07-01")["work_state"] == "work_now"


def test_a_note_from_before_the_takeback_is_no_work_on_it(store, ledger, tmp_path):  # noqa: F811
    """The claim was sent again on Apr 2, before the payer took the money back on Apr 20: nothing was done about the takeback."""
    taken_back(store, ledger, tmp_path, note="Test note: resubmitted fixture claim 4/2/26")
    assert state(on(store, "2026-09-08")) == ("work_now", "fees", None)


def test_work_already_on_emas_first_report_is_no_work_on_a_later_takeback(store, ledger, tmp_path):  # noqa: F811
    """EMA's first A/R, of Apr 10, already said the claim was to be corrected: whatever that was about, it came before the payer
    took the money back. (On a denial such work counts whatever its date, which EMA does not give.)"""
    taken_back(store, ledger, tmp_path, action="Correct and Resubmit")
    assert state(on(store, "2026-09-08")) == ("work_now", "fees", None)


@pytest.mark.parametrize("check", [2, 55], ids=["its own check", "another check"])
def test_emas_late_posting_of_the_takeback_is_no_answer_to_the_claim(store, ledger, tmp_path, check):  # noqa: F811
    """EMA posts the takeback on Sep 3, two days after the claim went again, under its own check or the one the payer held it back
    from: that posting is the money leaving, not the payer's answer to the claim, so the item still waits."""
    taken_back(store, ledger, tmp_path, note="Test note: resubmitted fixture claim 9/1/26", posted_late=check)
    r = on(store, "2026-09-08")
    assert state(r) == ("waiting", "work_waiting", "2026-10-23"), r["state_basis"]


@pytest.mark.parametrize("who", [KY, ANTHEM], ids=["kentucky medicaid", "anthem"])
def test_every_payers_takeback_waits_for_the_claim_sent_since(store, ledger, tmp_path, who):  # noqa: F811
    taken_back(store, ledger, tmp_path, who=who, note="Test note: resubmitted fixture claim 5/1/26", seen=D(2026, 5, 4))
    r = on(store, "2026-05-10")
    assert state(r)[:2] == ("waiting", "work_waiting"), (r["state_rule"], r["state_basis"])


def test_a_call_after_the_dispute_closed_is_given_its_time(store, ledger, tmp_path):  # noqa: F811
    """A call to the payer on Sep 1, long after the 30 days to dispute: the claim can still go until March, so the call gets the
    time a call is given (45 days) before it is a follow-up. Its follow-up day was the day of the call itself."""
    taken_back(store, ledger, tmp_path, note=f"{CALLED} 9/1/26")
    r = on(store, "2026-09-08")
    assert state(r) == ("waiting", "takeback_call_pending", "2026-10-16"), r["state_basis"]
    r = on(store, "2027-03-03")
    assert r["work_state"] == "expired" and "Mar 2, 2027" in r["state_basis"]
