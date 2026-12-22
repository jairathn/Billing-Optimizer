"""
Kentucky Medicaid takebacks stay on the list for the 12 months a corrected or new claim can go in (the owner's decision of
22 Dec 2026, question 1: TB11 of plans/progress/money-gaps.md).

Kentucky Medicaid (fee-for-service) gives 30 days to dispute an overpayment it takes back (907 KAR 1:671), and takes a
corrected or new claim within 12 months of the date of service (907 KAR 1:673). The dispute was the only window RemitWatch
gave a takeback, so its item was closed as lost 35 days after the money left, while the self-audit still counted the money
as recoverable. Both now keep it until the last day of the later of the two, and the words say which request can still go.

Invented data only (tests/test_takebacks_and_recoveries.World's remittance files: a made-up claim id, member and amounts).
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import insights, selfcheck as sc, story  # noqa: E402
from remitwatch.detect import Detector  # noqa: E402
from tests.review3.r3helpers import sv  # noqa: E402
from tests.test_audit_money_rules import audit, gaps  # noqa: E402
from tests.test_audit_more_takebacks import _answer_as  # noqa: E402
from tests.test_features import clean_visits  # noqa: E402
from tests.test_takebacks_and_recoveries import World  # noqa: E402

BILL, PCN = "CB0000300", "CB0000300C024"
KY = dict(payer="KENTUCKY MEDICAID", payer_id="KYMCD")
ANTHEM_KY = dict(payer="ANTHEM KENTUCKY MEDICAID TEST", payer_id="AKMTS")
# the visit is of Apr 1, 2026: a corrected or new claim goes in until Apr 1, 2027
CLOSES = "2027-04-01"


@pytest.fixture(params=["file", "compact"])
def world(tmp_path, request):
    w = World(tmp_path, request.param)
    yield w
    w.store.close()


def taken_back(w: World, who: dict = KY, *, paid_on: str = "20260520", taken_on: str = "20260610", status: str = "1") -> None:
    """C024's 99214 (Apr 1) paid $117.60 on `paid_on` and taken back whole on `taken_on`, never answered again."""
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301", **who)
    paid = sv("99214", "223.65", "117.60", 1, "CAS*CO*45*106.05~", allowed="117.60")
    w.remit([_answer_as(PCN, status, "223.65", "117.60", paid, "MC", ctl="PC300B")], paid_on, **who)
    taken = sv("99214", "-223.65", "-117.60", -1, "CAS*CO*45*-106.05~")
    w.remit([_answer_as(PCN, "22", "-223.65", "-117.60", taken, "MC", ctl="PC300B")], taken_on, **who)


def item_on(w: World, today: str) -> dict:
    """The TAKEBACK of the bill as an analysis on `today` leaves it."""
    Detector(w.store, run_id=f"r{today}", today=today).run()
    rows = [r for r in w.rows("signal = 'TAKEBACK' AND COALESCE(stale, 0) = 0") if r["patient_control_number"] == PCN]
    assert len(rows) == 1
    return rows[0]


def audit_line(w: World, today: str) -> list[tuple]:
    """The audit's lines of the bill on `today`: (list, cents, deadline, payer group)."""
    audit(w.store.conn, today)
    return [(lst, g["cents"], g.get("deadline"), g.get("payer_group")) for lst in sc.AUDIT_LISTS
            for g in gaps(w.store.conn, "takebacks", lst) if g["key"].startswith(BILL)]


def step(w: World, r: dict, today: str) -> dict:
    """The item's next step in its drawer."""
    return story.explain(w.store.conn, r["finding_id"], ledger=None, today=today)["next_step"]


def words(w: World, r: dict, today: str) -> str:
    """Everything the item's drawer tells a biller: the verdict, the next step and its steps."""
    x = story.explain(w.store.conn, r["finding_id"], ledger=None, today=today)
    return " ".join([str(x["verdict"]["sentence"]), str(x["next_step"]["action"])] + [str(s) for s in x["next_step"].get("steps") or []])


def test_inside_the_30_days_the_dispute_is_named_with_the_later_claim(world):
    """On Jun 20 the 30 days to dispute are open (to Jul 10): the item is due by them, and its words name the corrected or
    new claim that can go until Apr 1, 2027 too."""
    taken_back(world)
    r = item_on(world, "2026-06-20")
    assert (r["work_state"], r["appeal_deadline"], r["closes_on"]) == ("work_now", "2026-07-10", CLOSES)
    said = words(world, r, "2026-06-20")
    assert "dispute" in said and "Jul 10, 2026" in said
    assert "corrected or new claim" in said and "Apr 1, 2027" in said


def test_past_the_30_days_it_stays_on_the_list_for_a_corrected_or_new_claim(world):
    """On Sep 20 the dispute is over (its last day was Jul 15) and a corrected or new claim can still go. The item closed as
    lost to its deadline on Jul 16, and the self-audit counted its $117.60 as missed."""
    taken_back(world)
    r = item_on(world, "2026-09-20")
    assert (r["work_state"], r["closes_on"], r["late_until"], r["late_kind"]) == ("work_now", CLOSES, CLOSES, "corrected"), r["state_basis"]
    assert audit_line(world, "2026-09-20") == [("listed", 11760, CLOSES, "Medicaid KY")]
    said = words(world, r, "2026-09-20")
    assert "corrected or new claim" in said and "Apr 1, 2027" in said and "Jul 15, 2026" in said
    # nothing tells the biller to dispute it now: that window is over, and the step is dated by the claim's own limit
    assert "if it was not owed, dispute it" not in said.lower() and "then dispute" not in said
    assert "Do not dispute the takeback" in said
    assert step(world, r, "2026-09-20")["deadline"] == CLOSES


@pytest.mark.parametrize("today, state, lst", [("2027-04-01", "work_now", "listed"), ("2027-04-02", "expired", None)])
def test_it_leaves_the_list_the_day_after_the_12_months(world, today, state, lst):
    """Its last day is Apr 1, 2027, on the list and in the audit alike; the next day it is over for both."""
    taken_back(world)
    r = item_on(world, today)
    assert r["work_state"] == state, r["state_basis"]
    assert [x[0] for x in audit_line(world, today) if x[0] in ("gap", "listed", "held")] == ([lst] if lst else [])


@pytest.mark.parametrize("today, state, lst", [("2027-04-20", "work_now", "listed"), ("2027-05-05", "expired", None)])
def test_a_takeback_near_the_year_end_keeps_its_own_30_days(world, today, state, lst):
    """Taken back on Mar 25, 2027, a week before the 12 months end: the dispute (30 days, with 5 more for the mail) closes
    after the claim's limit, on Apr 29, and is the last window, on both sides. The audit had dated it by the claim's
    limit alone."""
    taken_back(world, taken_on="20270325")
    r = item_on(world, today)
    assert (r["work_state"], r["closes_on"]) == (state, "2027-04-29"), r["state_basis"]
    got = [x for x in audit_line(world, today) if x[0] in ("gap", "listed", "held")]
    assert got == ([(lst, 11760, "2027-04-29", "Medicaid KY")] if lst else [])


def test_another_payers_takeback_keeps_its_own_window(world):
    """A Kentucky Medicaid managed care plan hears a dispute of a takeback in its own days and nothing here changes it: no
    corrected claim is named."""
    taken_back(world, ANTHEM_KY)
    r = item_on(world, "2026-07-01")
    assert r["work_state"] == "work_now" and r["late_until"] is None
    assert "corrected or new claim" not in words(world, r, "2026-07-01")


def test_a_second_payers_share_stays_too_and_the_member_is_not_billed(world):
    """Kentucky Medicaid's share as second payer, taken back: the same 12 months, and the member is still never billed."""
    taken_back(world, status="2")
    r = item_on(world, "2026-09-20")
    assert (r["work_state"], r["closes_on"]) == ("work_now", CLOSES), r["state_basis"]
    said = words(world, r, "2026-09-20")
    assert "corrected or new claim" in said and "Bill the patient" not in said


@pytest.mark.parametrize("today", ["2026-06-20", "2026-09-20"])
@pytest.mark.parametrize("status,lead", [("1", "99214 paid, then taken back by Medicaid KY on 2026-06-10: find out why; "),
                                         ("2", "99214: Medicaid KY paid its share as second payer, then took it back on 2026-06-10: a Medicaid "
                                               "member is not billed for it; find out why; ")])
def test_the_title_and_the_verdict_name_what_can_still_be_paid_once(world, status, lead, today):
    """The title (the row, the export) names the corrected or new claim, in the rule's own words, whether Kentucky Medicaid paid
    first or second; the verdict tells the story once, with the days, never the title again after it."""
    taken_back(world, status=status)
    r = item_on(world, today)
    assert r["title"] == lead + "a corrected or new claim can be paid within 12 months of the date of service (907 KAR 1:673)"
    said = story.explain(world.store.conn, r["finding_id"], ledger=None, today=today)["verdict"]["sentence"]
    assert said.startswith("99214") and said.count("Jun 10, 2026") == 1 and "2026-06-10" not in said, said
    assert "send a corrected or new claim by Apr 1, 2027" in said and ("dispute it by Jul 10, 2026" in said) == (today < "2026-07-10"), said


@pytest.mark.parametrize("status,tail", [("1", ": find out why, then dispute or bill the right payer"),
                                         ("2", ": a Medicaid member is not billed for it; find out why, then dispute the takeback")])
def test_another_payers_title_names_no_claim(world, status, tail):
    taken_back(world, ANTHEM_KY, status=status)
    assert item_on(world, "2026-07-01")["title"].endswith(tail)


def test_the_rows_step_names_the_claim_once_the_dispute_is_over(world):
    """The Work row and the export read the same: past the 30 days, the step is the corrected or new claim, never the
    dispute."""
    taken_back(world)
    r = item_on(world, "2026-09-20")
    due = insights.due_now(r["signal"], r["actionable"], r["carc"], r["state_rule"], r["state_basis"], r["work_state"], r, "2026-09-20")
    assert due and "send a corrected or new claim by Apr 1, 2027" in due and "then dispute" not in due


# ------------------------------------------------------------ the review of release 3: the claim was sent, or never can be
def sent837(conn, pcn: str, day: str, freq: str = "7") -> None:
    """The visit's claim sent electronically to Kentucky Medicaid on `day` (an 837): a replacement (7) or a new claim (1)."""
    from remitwatch import x12_837
    x12_837.ensure_schema(conn)
    n = conn.execute("SELECT COUNT(*) FROM claims_837").fetchone()[0]
    conn.execute("""INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, original_reference_number,
                    payer_name, payer_id, filing_indicator) VALUES (?,?,?,?,?,?,?,?)""",
                 (f"K837-{n}", pcn, day, freq, "PC300B" if freq == "7" else None, KY["payer"], KY["payer_id"], "MC"))
    row = {"line_837_key": f"K837-{n}-L1", "claim_837_key": f"K837-{n}", "patient_control_number": pcn, "procedure_code": "99214",
           "service_date": "2026-04-01", "charge_cents": 22365, "units": 1, "line_number": 1}
    row = {k: v for k, v in row.items() if k in {r[1] for r in conn.execute("PRAGMA table_info(lines_837)")}}
    conn.execute(f"INSERT INTO lines_837 ({','.join(row)}) VALUES ({','.join('?' * len(row))})", tuple(row.values()))
    conn.commit()


def of_the_bill(w: World, today: str) -> list[dict]:
    """Every item of the bill as an analysis on `today` leaves it."""
    Detector(w.store, run_id=f"r{today}", today=today).run()
    return [r for r in w.rows("COALESCE(stale, 0) = 0") if str(r["patient_control_number"] or "").startswith(BILL)]


NEW = BILL + "C031"             # the bill's next claim number: the claim entered again


@pytest.mark.parametrize("pcn, freq", [(PCN, "7"), (PCN, "1"), (NEW, "1")], ids=["replacement", "same number", "new number"])
def test_the_claim_sent_since_is_waited_for_then_followed_up(world, pcn, freq):
    """The step says to send a corrected or new claim, and it went on Sep 1: the item waits for the answer, comes back as a
    follow-up, and leaves the day after the claim's limit. It never asks for the claim again as if nothing had been sent."""
    taken_back(world)
    sent837(world.store.conn, pcn, "2026-09-01", freq)
    (r,) = of_the_bill(world, "2026-09-10")
    assert (r["signal"], r["work_state"], r["state_rule"], r["follow_up_on"]) == ("TAKEBACK", "waiting", "work_waiting", "2026-10-23")
    assert r["state_basis"].startswith("Sent again electronically to Medicaid KY on Sep 1, 2026")
    said = step(world, r, "2026-09-10")
    assert said["action"].startswith("Wait for Medicaid KY's answer to the resubmitted claim (sent Sep 1, 2026)")
    assert "send it again in writing before Apr 1, 2027" in " ".join(said["steps"]), said["steps"]
    assert audit_line(world, "2026-09-10") == [("listed", 11760, CLOSES, "Medicaid KY")]
    (r,) = of_the_bill(world, "2026-11-20")
    assert (r["work_state"], r["state_rule"]) == ("work_now", "follow_up_due")
    (r,) = of_the_bill(world, "2027-04-02")
    assert r["work_state"] == "expired"


def test_a_claim_sent_before_the_takeback_holds_nothing(world):
    """The first claim of the visit went out weeks before the takeback: it is no work on it."""
    taken_back(world)
    sent837(world.store.conn, PCN, "2026-04-03", "1")
    (r,) = of_the_bill(world, "2026-09-10")
    assert (r["work_state"], r["state_rule"]) == ("work_now", "fees")


def test_a_new_claim_sent_days_before_the_takeback_is_its_work(world):
    """The practice sent the visit again on Jun 8, and the payer's takeback carries the date Jun 10 (a remittance often reaches the
    practice a day or three before the date it carries): the new claim is at the payer already, so the takeback waits for its
    answer. It never asks for one more claim."""
    taken_back(world)
    sent837(world.store.conn, NEW, "2026-06-08", "1")
    (r,) = of_the_bill(world, "2026-06-20")
    assert (r["work_state"], r["state_rule"]) == ("waiting", "work_waiting"), r["state_basis"]
    assert "Jun 8, 2026" in r["state_basis"]


def _in_emas_exports(conn, status: str, sent: str = "2026-09-01") -> None:
    """EMA's weekly exports: the visit's claim, the plan's other visits (paid), and the visit entered again on `sent` under the
    bill's next number, with its status in the claim-status export."""
    from tests.test_workable import charge
    who = dict(payer=KY["payer"], payer_id=KY["payer_id"])
    charge(conn, "o1", PCN, "2026-04-01", "2026-04-02", **who)
    for i in range(1, 26):
        charge(conn, f"k{i}", f"CB{i:07d}C017", "2026-02-01", "2026-02-02", paid=11760, **who)
    charge(conn, "n1", NEW, "2026-04-01", sent, **who)
    charge(conn, "n2", NEW, "2026-04-01", None, family="claim_status", status=status, sent=sent, act=None, cpt=None, cents=None, **who)
    conn.commit()


@pytest.mark.parametrize("status, signal, says", [("Submitted", "NO_ANSWER", "which nobody answered"),
                                                  ("Rejected", "REJECTED_PRE_PAYER", "which never reached the payer")])
def test_the_new_claims_own_item_carries_the_money_once(world, status, signal, says):
    """The new claim was never answered, or was turned back before it reached the payer: that claim is the one item in Work now
    and the takeback waits under it. The same $117.60 is never two items of work. A takeback somebody started keeps the lead."""
    taken_back(world)
    for i, day in enumerate(("20260915", "20261010", "20261115", "20261214")):
        world.remit(clean_visits(60 + 10 * i, 8, "99213", "150.00", "80.00", dos="20260801"), day, **KY)     # the feed goes on
    _in_emas_exports(world.store.conn, status)
    sent837(world.store.conn, NEW, "2026-09-01", "1")
    got = {r["signal"]: r for r in of_the_bill(world, "2026-12-16")}
    assert sorted(got) == sorted([signal, "TAKEBACK"])
    assert got[signal]["work_state"] == "work_now"
    assert (got["TAKEBACK"]["work_state"], got["TAKEBACK"]["state_rule"]) == ("waiting", "listed_under")
    assert says in got["TAKEBACK"]["state_basis"] and got[signal]["finding_id"] in got["TAKEBACK"]["state_basis"]


def test_a_takeback_somebody_started_keeps_the_claim_nobody_answered_under_it(world):
    from remitwatch import actions
    taken_back(world)
    (r,) = of_the_bill(world, "2026-08-10")
    actions.apply_status(world.store.conn, r["finding_id"], "in_progress", "asked for the reason", None, "Biller One", at="2026-08-10T15:00:00+00:00")
    for i, day in enumerate(("20260915", "20261010", "20261115", "20261214")):
        world.remit(clean_visits(60 + 10 * i, 8, "99213", "150.00", "80.00", dos="20260801"), day, **KY)
    _in_emas_exports(world.store.conn, "Submitted")
    sent837(world.store.conn, NEW, "2026-09-01", "1")
    got = {r["signal"]: r for r in of_the_bill(world, "2026-12-16")}
    listed = [s for s, r in got.items() if r["work_state"] == "work_now"]
    assert len(listed) == 1, {s: (r["work_state"], r["state_rule"]) for s, r in got.items()}
    assert (got["NO_ANSWER"]["state_rule"], got["TAKEBACK"]["status"]) == ("listed_under", "in_progress")
    assert "the item of the payment taken back" in got["NO_ANSWER"]["state_basis"]


def test_a_claim_sent_before_the_takeback_and_never_answered_waits_under_it(world):
    """The second claim of the visit went out on May 5, before the payer took the first one's money back on Jun 10: nothing was
    done about the takeback, so the takeback is the item in Work now and the unanswered claim waits under it."""
    taken_back(world)
    for i, day in enumerate(("20260915", "20261010", "20261115", "20261214")):
        world.remit(clean_visits(60 + 10 * i, 8, "99213", "150.00", "80.00", dos="20260801"), day, **KY)
    _in_emas_exports(world.store.conn, "Submitted", sent="2026-05-05")
    sent837(world.store.conn, NEW, "2026-05-05", "1")
    got = {r["signal"]: r for r in of_the_bill(world, "2026-12-16")}
    assert {s: (r["work_state"], r["state_rule"]) for s, r in got.items()} == {"TAKEBACK": ("work_now", "fees"),
                                                                              "NO_ANSWER": ("waiting", "listed_under")}


def test_a_recoupment_that_names_no_claim_keeps_the_disputes_own_window(world):
    """$640.00 withheld under a reference that names no claim on file: the 12 months run from a service nobody can name yet,
    so the item is the dispute's alone and closes with it, never 12 months from the remittance."""
    world.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301", **KY)
    world.remit(clean_visits(200, 25, "99214", "223.65", "117.60"), "20260610", plb="PLB*1777777772*20261231*WO:OVERPAY0001*640.00~", **KY)
    Detector(world.store, run_id="r1", today="2026-06-20").run()
    (r,) = world.rows("signal = 'TAKEBACK' AND COALESCE(stale, 0) = 0")
    assert (r["shortfall_cents"], r["appeal_deadline"], r["closes_on"]) == (64000, "2026-07-10", "2026-07-15")
    assert "12 months" not in words(world, r, "2026-06-20") and "new claim" not in words(world, r, "2026-06-20")
    Detector(world.store, run_id="r2", today="2026-07-16").run()
    (r,) = world.rows("signal = 'TAKEBACK' AND COALESCE(stale, 0) = 0")
    assert r["work_state"] == "expired"


@pytest.mark.parametrize("status", ["1", "2"])
@pytest.mark.parametrize("taken_on, today, has, lacks", [
    # the claim's limit (Apr 1, 2027) passed before the money was taken: only the dispute is offered
    ("20270610", "2027-06-20", "then dispute", "new claim"),
    # it closes before the 30 days to dispute do: both, each with its day
    ("20270320", "2027-03-25", "then dispute it, or send a corrected or new claim by 2027-04-01", "within 12 months"),
    # it outlasts them: the rule's own words
    ("20260610", "2026-06-20", "a corrected or new claim can be paid within 12 months of the date of service", "then dispute")])
def test_the_title_offers_no_claim_that_would_be_too_late(world, status, taken_on, today, has, lacks):
    taken_back(world, taken_on=taken_on, status=status)
    r = item_on(world, today)
    assert has in r["title"] and lacks not in r["title"], r["title"]


def test_the_step_names_the_claims_limit_that_closes_before_the_dispute(world):
    """Taken back on Mar 20, 2027: the dispute is open to Apr 19, a claim only to Apr 1. The step names both days while both
    run, and the dispute alone once the claim is too late."""
    taken_back(world, taken_on="20270320")
    r = item_on(world, "2027-03-25")
    said = step(world, r, "2027-03-25")
    assert "If the claim was wrong, send a corrected or new claim by Apr 1, 2027." in said["action"], said["action"]
    assert any("907 KAR 1:673" in s for s in said["steps"])
    r = item_on(world, "2027-04-10")
    assert "new claim" not in step(world, r, "2027-04-10")["action"] and r["work_state"] == "work_now"


# --------------------------------------------------------------------- the Fees & takebacks page draws the same days
def test_the_page_names_the_claims_day_and_grays_nothing_that_can_still_be_worked():
    """The page's own row (tests/fees_takebacks_check.js runs desk.js): inside the 30 days it says Dispute by; past them, with
    the claim still open, Send a claim by its day and not gray; past both, the window closed, gray."""
    import json
    import shutil
    import subprocess
    here = os.path.dirname(os.path.abspath(__file__))
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    r = subprocess.run([node, os.path.join(here, "fees_takebacks_check.js"), os.path.join(os.path.dirname(here), "remitwatch", "static")],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-2000:]
    out = json.loads(r.stdout)
    assert all(out["checks"].values()), out
