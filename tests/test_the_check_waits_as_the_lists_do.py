"""The weekly self-audit waits for a payer's answer by the clock the worklist waits by (selfcheck._cov_unanswered against detect's
open-claim passes), and counts apart what nothing on file can judge yet.

Read on 30 Dec 2026: 71 claims the check called missed were on no list because their answers were not due, or could not show yet.
The check went by the newest payment of any payer where the lists go by the day most payers' files reach; it asked EMA's name for
the payer where the lists ask the payer the claim file went to; it did not see that a payer's own remittances had stopped; and it
never waited for a payer that pays by paper check. Both ask the same questions now.

Invented data only (tests/test_audit_unanswered_more.py's builders). Every rule test runs on the server's file store, the compact
store of the serverless host and that store's image opened again; the last part runs the real detection first.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import selfcheck as sc
from remitwatch import unanswered
from tests import ema_fixtures as F
from tests import test_ema_wiring as wiring
from tests.test_audit_money_rules import audit, gaps, kind, sent, usual  # noqa: F401
from tests.test_audit_unanswered_more import (BCT, MCR, TCO, D, P, claim_items, holding, line, observe, one_claim, open_line,
                                              other_activity, production, unseen, usual_835, w, where)  # noqa: F401
from tests.test_selfcheck import ema_line, remit

TODAY = "2026-06-10"
NAMES = {"Medicare (other)": ("MEDICARE TEST REGION", "MT001"), "Anthem / BCBS": ("BLUE CROSS TEST", "BC001"),
         "Testcare Health": ("TESTCARE HEALTH", "TC001")}


def reaches(c, group: str, day: str, n: int = 1, start: int = 8800) -> None:
    """`n` remittances of a payer dated `day`, each for a visit of its own."""
    name, pid = NAMES[group]
    for i in range(n):
        remit(c, day, f"ZZ00T{start + i:04d}C001", [("99213", 150, 90, [("CO", "45", 60)], "2026-04-28")], payer=name, payer_id=pid)


def takes(c, **days) -> None:
    """How long payers take from the visit to their answer, as ema_checks.turnaround measures it (95th percentile)."""
    names = {"medicare": "Medicare (other)", "bluecross": "Anthem / BCBS", "testcare": "Testcare Health"}
    c.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:turnaround', ?)",
              (json.dumps({"groups": {names[k]: {"svc_p95": v, "n": 20} for k, v in days.items()}}),))
    c.commit()


def row(a: dict) -> tuple:
    r = a["rows"]["never_answered"]
    return r["gap_n"], r["unseen_n"], r["waiting_n"]


# ============================================================================== the day the payers' files reach
@pytest.mark.parametrize("most,want", [("2026-06-01", "unseen"), ("2026-06-04", "unseen"), ("2026-06-05", "gap"), ("2026-06-08", "gap")])
def test_an_answer_is_judged_by_the_day_most_payers_files_reach_never_by_one_small_payers_newest(kind, most, want):
    """Testcare's answer was due June 5, and Testcare's one newest remittance is of June 8. Medicare's and Blue Cross's, most of what
    comes in, reach `most`: the lists wait until most payers' files show the day (detect.feed_date), and so does the check."""
    c = kind.conn
    takes(c, medicare=20, bluecross=20, testcare=20)
    key = open_line(c, 901, "2026-05-04", "2026-05-05", TCO)
    sent(c, "ZZ00T0901C001", "2026-05-06", payer="TESTCARE HEALTH")
    reaches(c, "Medicare (other)", most, 6, 8800)
    reaches(c, "Anthem / BCBS", most, 6, 8810)
    reaches(c, "Testcare Health", "2026-06-08", 1, 8820)
    kind.reopen()
    a = audit(kind.conn, TODAY)
    assert where(kind.conn, key)[0] == want, (where(kind.conn, key), a["unseen_by_holding"])
    assert row(a) == ((0, 1, 0) if want == "unseen" else (1, 0, 0))


@pytest.mark.parametrize("own,report,want", [
    ("2026-05-01", None, "unseen"),             # Testcare's own remittances stop three weeks before its answer was due
    ("2026-05-19", None, "unseen"),
    ("2026-05-20", None, "gap"),                # they reach the day it was due
    ("2026-05-01", "2026-05-19", "unseen"),     # EMA's report stops before it too
    ("2026-05-01", "2026-05-20", "gap"),        # EMA's report runs to it and shows no answer
    (None, None, "gap")])                       # a payer with no remittance on file: nothing stopped (its item says what can't be checked)
def test_a_payer_whose_own_remittances_stop_before_its_answer_was_due_cannot_be_judged_by_the_others(kind, own, report, want):
    c = kind.conn
    takes(c, medicare=20, bluecross=20, testcare=20)
    ema_line(c, 902, svc="2026-04-17", cpt="99213", bill="ZZ00T0902", first_charge_posted="2026-04-18", **TCO)
    sent(c, "ZZ00T0902C001", "2026-04-20", payer="TESTCARE HEALTH")
    reaches(c, "Medicare (other)", "2026-06-08", 6, 8800)
    reaches(c, "Anthem / BCBS", "2026-06-08", 6, 8810)
    if own:
        reaches(c, "Testcare Health", own, 1, 8820)
    if report:
        production(c, report)
    kind.reopen()
    a = audit(kind.conn, TODAY)
    assert where(kind.conn, "ZZ00T0902|2026-04-17|99213")[0] == want
    assert (unseen(a) if want == "unseen" else holding(a)).keys() == ({"feed_behind"} if want == "unseen" else {"no_item"})


def test_emas_own_postings_for_a_payer_carry_it_past_its_last_remittance(kind):
    """Testcare's remittances stop on May 1 and most payers' files on May 10, but EMA's report of June 8 shows its payments posted to
    June 5: its answers are known to May 31 (the report less the days a posting takes), as the lists read it, and its answer, due May 20,
    is not there. The report does not hold this visit's own postings (it starts on May 1): with no posting of Testcare's either,
    nothing could judge it."""
    c = kind.conn
    takes(c, medicare=20, bluecross=20, testcare=20)
    ema_line(c, 910, svc="2026-04-17", cpt="99213", bill="ZZ00T0910", first_charge_posted="2026-04-18", **TCO)
    sent(c, "ZZ00T0910C001", "2026-04-20", payer="TESTCARE HEALTH")
    reaches(c, "Medicare (other)", "2026-05-10", 6, 8800)
    reaches(c, "Anthem / BCBS", "2026-05-10", 6, 8810)
    reaches(c, "Testcare Health", "2026-05-01", 1, 8820)
    c.execute("""INSERT INTO ema_report_files (file_id, report, scope, posted_lo, posted_hi, as_of, status)
                 VALUES ('PROD-MAY', 'production', 'posted', '2026-05-01', '2026-06-08', '2026-06-08', 'current')""")
    c.execute("INSERT INTO ema_checks (check_no, payer, payer_group, first_posted, last_posted, ins_paid) VALUES (?,?,?,?,?,?)",
              ("CHK-910", "Testcare Health", "Testcare Health", "2026-05-04", "2026-06-05", 9000))
    c.commit()
    kind.reopen()
    key = "ZZ00T0910|2026-04-17|99213"
    a = audit(kind.conn, TODAY)
    assert where(kind.conn, key)[0] == "gap" and row(a) == (1, 0, 0)
    kind.conn.execute("DELETE FROM ema_checks WHERE check_no = 'CHK-910'")
    kind.conn.commit()
    a = audit(kind.conn, "2026-06-11")
    assert where(kind.conn, key)[0] == "unseen" and row(a) == (0, 1, 0)


# ============================================================================== the payer the claim went to
@pytest.mark.parametrize("day,want", [("2026-06-10", None), ("2026-06-27", None), ("2026-06-28", "gap")])
def test_the_wait_is_the_one_of_the_payer_the_claim_file_went_to(kind, day, want):
    """EMA names the plan (Testcare, which answers in 20 days); the claim file went to the company that runs it (Blue Cross, 90 days):
    a visit of March 30 sent on April 1 is due June 28, not May 1. On that day, with files that reach it, the wait is over, as on the
    lists."""
    c = kind.conn
    takes(c, bluecross=90, testcare=20)
    key = open_line(c, 903, "2026-03-30", "2026-03-31", TCO)
    sent(c, "ZZ00T0903C001", "2026-04-01", payer="BLUE CROSS TEST")
    for g, s in (("Medicare (other)", 8800), ("Anthem / BCBS", 8810), ("Testcare Health", 8820)):
        reaches(c, g, "2026-06-29", 2, s)
    kind.reopen()
    a = audit(kind.conn, day)
    assert (where(kind.conn, key) or [None])[0] == want, a["rows"]["never_answered"]
    assert row(a) == ((1, 0, 0) if want else (0, 0, 1))


def test_the_newest_claim_file_says_whom_it_went_to_and_a_void_says_nothing(kind):
    """First sent to Testcare, then to Blue Cross, whose answer is due June 28: the claim waits. The void of May 28 to Testcare is no
    claim. The other way round (first Blue Cross, then Testcare on April 2) Testcare's answer was due May 2: a gap."""
    c = kind.conn
    takes(c, bluecross=90, testcare=20)
    waits = open_line(c, 904, "2026-03-30", "2026-03-31", TCO)
    for payer, on, freq in (("TESTCARE HEALTH", "2026-04-01", "1"), ("BLUE CROSS TEST", "2026-04-02", "1"), ("TESTCARE HEALTH", "2026-05-28", "8")):
        sent(c, "ZZ00T0904C001", on, payer=payer, freq=freq)
    late = open_line(c, 905, "2026-03-30", "2026-03-31", TCO, start=5010)
    for payer, on in (("BLUE CROSS TEST", "2026-04-01"), ("TESTCARE HEALTH", "2026-04-02")):
        sent(c, "ZZ00T0905C001", on, payer=payer)
    for g, s in (("Medicare (other)", 8800), ("Anthem / BCBS", 8810), ("Testcare Health", 8820)):
        reaches(c, g, "2026-06-08", 2, s)
    kind.reopen()
    a = audit(kind.conn, TODAY)
    assert where(kind.conn, waits) is None and where(kind.conn, late)[0] == "gap" and row(a) == (1, 0, 1)


def test_the_payer_id_of_a_claim_file_is_read_by_the_answers_its_claims_got(kind):
    """The claim file's name for the payer says nothing ("PLAN SERVICES 12"), but the claims sent under its payer id were answered by
    Blue Cross: this one is waited for as Blue Cross's is (unanswered.sent_to, the reading the lists use)."""
    c = kind.conn
    takes(c, bluecross=90, testcare=20)
    key = open_line(c, 906, "2026-03-30", "2026-03-31", TCO)
    sent(c, "ZZ00T0906C001", "2026-04-01", payer="PLAN SERVICES 12")
    for i in range(4):
        sent(c, f"ZZ00T{8810 + i}C001", "2026-04-29", payer="PLAN SERVICES 12")
    for g, s in (("Medicare (other)", 8800), ("Anthem / BCBS", 8810), ("Testcare Health", 8820)):
        reaches(c, g, "2026-06-08", 4, s)
    kind.reopen()
    assert unanswered.answered_as(kind.conn)[0]["PPLAN"] == {("Anthem / BCBS", "commercial"): 4}
    a = audit(kind.conn, TODAY)
    assert where(kind.conn, key) is None and row(a) == (0, 0, 1)


def test_a_plan_named_by_its_own_name_is_waited_for_by_the_companys_remittances_of_that_plan(kind):
    """The claim file went to "UHC DUAL COMPLETE", a name no remittance is under: the plan's remittances come under the company's name with
    Medicare Advantage's filing indicator, and take 90 days (codes.GROUP_TWINS, as the lists read it)."""
    c, plan = kind.conn, "UnitedHealthcare Medicare Advantage"
    c.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:turnaround', ?)",
              (json.dumps({"groups": {plan: {"svc_p95": 90, "n": 20}, "Testcare Health": {"svc_p95": 20, "n": 20}}}),))
    key = open_line(c, 911, "2026-03-30", "2026-03-31", TCO)
    sent(c, "ZZ00T0911C001", "2026-04-01", payer="UHC DUAL COMPLETE")
    remit(c, "2026-06-08", "ZZ00T8830C001", [("99213", 150, 90, [("CO", "45", 60)], "2026-04-28")], payer="UNITED HEALTHCARE",
          payer_id="87726", cfi="16")
    kind.reopen()
    a = audit(kind.conn, TODAY)
    assert where(kind.conn, key) is None and row(a) == (0, 0, 1), a["rows"]["never_answered"]


def test_a_claim_file_that_names_no_payer_leaves_the_wait_to_emas_name(kind):
    """No name and no id on the claim file: EMA's name says who answers (Blue Cross, 90 days), and the claim is not due."""
    c = kind.conn
    takes(c, bluecross=90)
    key = open_line(c, 912, "2026-03-30", "2026-03-31", BCT)
    sent(c, "ZZ00T0912C001", "2026-04-01", payer="")
    c.execute("UPDATE claims_837 SET payer_name = NULL, payer_id = NULL")
    c.commit()
    reaches(c, "Anthem / BCBS", "2026-06-08")
    kind.reopen()
    a = audit(kind.conn, TODAY)
    assert where(kind.conn, key) is None and row(a) == (0, 0, 1)


def test_a_claim_only_a_claim_file_shows_is_the_payers_it_names_whatever_the_company(kind):
    """The claim file went to another name of the company EMA names, which takes 90 days: with no export of the claim, its file decides."""
    c = kind.conn
    c.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:turnaround', ?)", (json.dumps({"groups": {
        "Testcare Health Shared Services": {"svc_p95": 90, "n": 20}, "Testcare Health": {"svc_p95": 20, "n": 20}}}),))
    key = open_line(c, 914, "2026-03-30", "2026-03-31", TCO)
    sent(c, "ZZ00T0914C001", "2026-04-01", payer="TESTCARE HEALTH SHARED SERVICES")
    reaches(c, "Testcare Health", "2026-06-08")
    kind.reopen()
    a = audit(kind.conn, TODAY)
    assert where(kind.conn, key) is None and row(a) == (0, 0, 1)


@pytest.mark.parametrize("payer,pid,stops,want", [
    ("BLUE CROSS TEST", None, "Testcare Health", "gap"),            # EMA's payer went silent, the one that has the claim did not
    ("BLUE CROSS TEST", None, "Anthem / BCBS", "unseen"),           # the one that has the claim did
    ("UHC DUAL COMPLETE", None, "UnitedHealthcare Medicare Advantage", "unseen"),       # by the company's remittances for that plan
    ("UNITED HEALTHCARE", None, "UnitedHealthcare Medicare Advantage", "unseen"),       # none for this plan: by the company's name
    ("OPTUM UNITEDHEALTH CARE", "VACCN", "Optum (UHC)", "unseen"),                      # the VA sends none: by its network's name
    ("OPTUM UNITEDHEALTH CARE", "VACCN", "VA Community Care", "unseen")])               # its claims came under a plan code: by its own name
def test_whose_remittances_stopped_is_asked_of_the_payer_the_claim_file_went_to(kind, payer, pid, stops, want):
    """A visit of April 17 sent on April 20, due May 20 at every payer; `stops` sent its last remittance on May 1, the others on June 8."""
    c = kind.conn
    days = {"svc_p95": 20, "n": 20}
    c.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:turnaround', ?)", (json.dumps({"groups": {g: days for g in (
        "Medicare (other)", "Anthem / BCBS", "Testcare Health", "UnitedHealthcare", "UnitedHealthcare Medicare Advantage", "VA Community Care")}}),))
    ema_line(c, 915, svc="2026-04-17", cpt="99213", bill="ZZ00T0915", first_charge_posted="2026-04-18", **TCO)
    sent(c, "ZZ00T0915C001", "2026-04-20", payer=payer)
    if pid:
        c.execute("UPDATE claims_837 SET payer_id = ?", (pid,))
    who = {"UnitedHealthcare Medicare Advantage": ("UNITED HEALTHCARE", "87726", "16"), "Optum (UHC)": ("OPTUM UNITEDHEALTH CARE", "OPT01", "CI"),
           **{g: (*n, "CI") for g, n in NAMES.items()}}
    if stops == "VA Community Care":
        who[stops] = ("OPTUM VA CCN TEST", "VATST", "16")
    for i, (g, (name, payer_id, cfi)) in enumerate(who.items()):
        for j in range(1 if g == stops else 4):
            remit(c, "2026-05-01" if g == stops else "2026-06-08", f"ZZ00T{8800 + 10 * i + j}C001",
                  [("99213", 150, 90, [("CO", "45", 60)], "2026-04-28")], payer=name, payer_id=payer_id, cfi=cfi)
    kind.reopen()
    a = audit(kind.conn, TODAY)
    assert where(kind.conn, "ZZ00T0915|2026-04-17|99213")[0] == want and row(a) == ((1, 0, 0) if want == "gap" else (0, 1, 0))


# ============================================================================== a payer that pays by paper check
def paper_checks(c, n: int = 20, days: int = 70, *, with_835: int = 0) -> None:
    """Testcare's payments in EMA: `n` posted `days` after the visit from checks with no 835, `with_835` more that an 835 brought."""
    for i in range(n + with_835):
        svc = dt.date(2026, 1, 5) + dt.timedelta(days=i % 20)
        paid = (svc + dt.timedelta(days=days)).isoformat()
        ema_line(c, 7000 + i, svc=svc.isoformat(), cpt="99213", bill=f"ZZ00T{7000 + i}", ins_paid=9000, contractual=6000, balance=0,
                 ins_answer_rows=1, status_class="paid", first_ins_paid=paid, ins_paid_no835=9000 if i < n else 0,
                 first_charge_posted=svc.isoformat(), **TCO)
    c.commit()


def exported(c, n: int, on: str) -> None:
    """EMA's weekly claims export names bill `n`'s claim, submitted `on` (the exports' path chases it)."""
    c.execute("INSERT INTO ema_rows (row_fingerprint, family, claim_id, claim_submission_date) VALUES (?,?,?,?)",
              (f"RF-{n}", "claims", f"ZZ00T{n:04d}C001", on))
    c.commit()


@pytest.mark.parametrize("n,with_835,day,want", [
    (20, 0, "2026-06-10", None),        # a visit of April 6, answered by paper check within 70 days: due June 15
    (20, 0, "2026-06-14", None),
    (20, 0, "2026-06-15", "gap"),
    (20, 20, "2026-06-10", None),       # half its payments come by paper check
    (20, 21, "2026-06-10", "gap"),      # most come in an 835: its few paper checks hold nothing back
    (19, 0, "2026-06-10", "gap")])      # too few to tell
def test_a_payer_that_pays_by_paper_check_is_waited_for_as_long_as_its_checks_take(kind, n, with_835, day, want):
    c = kind.conn
    takes(c, testcare=20)
    paper_checks(c, n, with_835=with_835)
    key = open_line(c, 907, "2026-04-06", "2026-04-07", TCO)
    exported(c, 907, "2026-04-08")
    reaches(c, "Testcare Health", "2026-06-16")
    kind.reopen()
    a = audit(kind.conn, day)
    assert (where(kind.conn, key) or [None])[0] == want, a["rows"]["never_answered"]


def test_a_claim_the_claim_files_pass_chases_keeps_the_time_of_the_payers_835s(kind):
    """The same payer, a claim only a claim file shows: the lists do not wait for a paper check there (Detector._turnaround_days), and
    nor does the check. One EMA names in no export and no claim file is waited for by EMA's own clock, as before."""
    c = kind.conn
    takes(c, testcare=20)
    paper_checks(c)
    key = open_line(c, 908, "2026-04-06", "2026-04-07", TCO)
    sent(c, "ZZ00T0908C001", "2026-04-08", payer="TESTCARE HEALTH")
    reaches(c, "Testcare Health", "2026-06-16")
    kind.reopen()
    audit(kind.conn, TODAY)
    assert where(kind.conn, key)[0] == "gap"


@pytest.mark.parametrize("to,want", [("BLUE CROSS TEST", None), ("TESTCARE HEALTH", "gap"), ("TESTCARE HEALTH SHARED SERVICES", "gap")])
def test_a_claim_the_exports_chase_is_waited_for_by_the_claim_files_payer_only_where_it_is_another_payer(kind, to, want):
    """EMA's export names the claim, and a claim file of it is on file too. Where that went to Blue Cross (90 days), it is waited for as
    Blue Cross's claim is; where it went to the payer EMA names, or to another name of the same company (90 days as well), by EMA's
    name: the lists read a claim of the exports that way (unanswered.other_payer)."""
    c, slow = kind.conn, {"svc_p95": 90, "n": 20}
    c.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:turnaround', ?)", (json.dumps({"groups": {
        "Anthem / BCBS": slow, "Testcare Health Shared Services": slow, "Testcare Health": {"svc_p95": 20, "n": 20}}}),))
    key = open_line(c, 909, "2026-03-30", "2026-03-31", TCO)
    exported(c, 909, "2026-04-01")
    sent(c, "ZZ00T0909C001", "2026-04-01", payer=to)
    for g, s in (("Medicare (other)", 8800), ("Anthem / BCBS", 8810), ("Testcare Health", 8820)):
        reaches(c, g, "2026-06-08", 2, s)
    kind.reopen()
    audit(kind.conn, TODAY)
    assert (where(kind.conn, key) or [None])[0] == want


# ============================================================================== beside the real detection
def files_reach(world, payer: str, day: str, n: int = 1, base: int = 1900) -> None:
    """`n` remittances of a payer dated `day`, each for another patient's visit."""
    for i in range(n):
        wiring.remit(world.s, trace=F.check_no(base + i), paid_on=day, payer=payer,
                     claims=[{"pcn": F.claim_id(base + i), "lines": [("2026-04-28", "99213", 150, 80, [("CO", "45", 70)])]}])


def claim_file(world, n: int, svc: str, on: str, payer: tuple) -> None:
    from tests.test_837_sends import clm837, send
    send(world.s, world.d, [clm837(F.claim_id(n), [("99213", "150.00", svc)], payer=payer, who=F.x12_name(0))], on)


def the_line(o: dict, n: int, svc: str) -> str | None:
    """Where the check holds claim n's visit: the list it is on, or None (its answer is not due)."""
    ln = line(o, f"{F.bill_id(n)}|{svc}|99213")
    return ln and ln["list"]


@pytest.mark.parametrize("day,reach,want", [("2026-06-10", "2026-06-09", None), ("2026-07-02", "2026-07-01", "listed")])
def test_beside_detection_a_claim_waits_by_the_payer_its_claim_file_went_to(w, day, reach, want):
    """EMA calls the payer Testcare (45 days, nothing measured); the claim file went to Blue Cross, which answers 95% of its claims
    within 90 days of the visit. A visit of April 1 is due June 30: on June 10 the lists hold it on their waiting view and the check
    counts it as not yet due (it was missed since May 16 before); on July 2 it is listed and the check says listed."""
    usual_835(w.s, "99213", 80, 150, base=1000, n=20, svc="2026-01-12", paid_on="2026-04-12")
    files_reach(w, "BLUE CROSS TEST", reach)
    claim_file(w, 910, "20260401", "20260402", ("BLUE CROSS TEST", "BC001"))
    rows, ar = one_claim(910, D(2026, 4, 1), D(2026, 4, 2), payer=P["commercial"], primary=P["commercial"])
    w.load(rows + other_activity(D(2026, 6, 1), base=1050), ar)
    w.run(day)
    o = observe(w, day)
    assert the_line(o, 910, "2026-04-01") == want and len(claim_items(o)) == (1 if want else 0), (o["lines"], o["items"])
    if not want:
        assert o["waiting"][F.claim_id(910)][3] == "2026-06-30" and (o["row"]["waiting_n"], o["row"]["gap_n"]) == (1, 0)


@pytest.mark.parametrize("most,want", [("2026-06-01", "unseen"), ("2026-06-08", "listed")])
def test_beside_detection_one_small_payers_newer_remittance_judges_nothing(w, most, want):
    """Testcare's claim was due June 5. Its own newest remittance is of June 8; most payers' files reach `most`."""
    files_reach(w, "MEDICARE TEST REGION", most, 6, 1900)
    files_reach(w, "BLUE CROSS TEST", most, 6, 1910)
    files_reach(w, "TESTCARE HEALTH", "2026-06-08", 1, 1920)
    claim_file(w, 911, "20260406", "20260506", ("TESTCARE HEALTH", "TC001"))
    rows, ar = one_claim(911, D(2026, 4, 6), D(2026, 4, 7), payer=P["commercial"], primary=P["commercial"])
    w.load(rows + other_activity(D(2026, 5, 20), base=1050), ar)
    w.run("2026-06-10")
    o = observe(w, "2026-06-10")
    assert the_line(o, 911, "2026-04-06") == want and len(claim_items(o)) == (want == "listed"), (o["lines"], o["items"], o["waiting"])


@pytest.mark.parametrize("own,report,want", [("2026-05-01", D(2026, 5, 10), "unseen"), ("2026-05-01", D(2026, 6, 1), "listed"),
                                             ("2026-06-08", D(2026, 5, 10), "listed")])
def test_beside_detection_a_payer_whose_own_remittances_stopped_is_judged_by_emas_report_or_not_at_all(w, own, report, want):
    """Testcare's claim was due May 21 and most payers' files reach June 8. Testcare's own stop on May 1: neither the lists nor the check
    can say whether it answered, unless EMA's report runs to the day."""
    files_reach(w, "MEDICARE TEST REGION", "2026-06-08", 6, 1900)
    files_reach(w, "BLUE CROSS TEST", "2026-06-08", 6, 1910)
    files_reach(w, "TESTCARE HEALTH", own, 1, 1920)
    claim_file(w, 912, "20260406", "20260407", ("TESTCARE HEALTH", "TC001"))
    rows, ar = one_claim(912, D(2026, 4, 6), D(2026, 4, 7), payer=P["commercial"], primary=P["commercial"])
    w.load(rows + other_activity(report, base=1050), ar)
    w.run("2026-06-10")
    o = observe(w, "2026-06-10")
    assert the_line(o, 912, "2026-04-06") == want and len(claim_items(o)) == (want == "listed"), (o["lines"], o["items"], o["waiting"])


@pytest.mark.parametrize("day,want", [("2026-06-10", None), ("2026-06-16", "listed")])
def test_beside_detection_a_payer_that_pays_by_paper_check(w, day, want):
    """Testcare pays with no 835: EMA shows twenty of its payments posted 70 days after the visit. EMA's weekly export names the claim,
    submitted April 8: a visit of April 6 is waited for until June 15."""
    from tests.test_workable import ema
    c, cid, who = w.s.conn, F.claim_id(913), dict(service_date="2026-04-06", payer=P["commercial"], payer_id="TC001")
    files_reach(w, "BLUE CROSS TEST", day, 4)
    ema(c, cid, cpt="99213", bill_created="2026-04-07", charges_cents=15000, source_sha256="charges-0410", **who)
    ema(c, cid, family="claim_status", claim_status="Submitted", claim_submission_date="2026-04-08", source_sha256="status-0410", **who)
    for name, sha, fam in (("Claim & Claim Status 04-10.xlsx", "status-0410", "claim_status"),
                           ("Encounter & Charge Lines 04-10.xlsx", "charges-0410", "charge_lines")):
        c.execute("INSERT INTO ema_sources (source_name, sha256, family, created_at, rows, recorded_at) VALUES (?,?,?,?,?,?)",
                  (name, sha, fam, "2026-04-10T08:00:00", 1, "2026-04-10T09:00:00"))
    c.commit()
    rows, ar = one_claim(913, D(2026, 4, 6), D(2026, 4, 7), payer=P["commercial"], primary=P["commercial"])
    w.load(rows + other_activity(D(2026, 5, 10), payer=P["commercial"], base=1050, n=20, svc=D(2026, 3, 1))
           + other_activity(D.fromisoformat(day), base=1100), ar)
    w.run(day)
    o = observe(w, day)
    assert the_line(o, 913, "2026-04-06") == want and len(claim_items(o)) == (1 if want else 0), (o["lines"], o["items"], o["waiting"])
