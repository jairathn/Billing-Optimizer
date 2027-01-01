"""
Money on the table, claims no payer answered (the audit's side of NA2, NA3, NA5, NA6, NA10 and NA1c in
plans/progress/money-gaps.md): the weekly self-audit's rule for money never answered (selfcheck._cov_unanswered) dates a
line, waits for its answer, finds the item that lists it and reads its 835 lines as detection does, so that a line the
worklist rightly leaves alone is never a gap, and a line no item works always is.

Invented data only: made-up claim ids (ZZ00T...), payers and amounts (tests/test_selfcheck.py's builders; for the worlds
detection runs on, tests/ema_fixtures.py and tests/test_ema_wiring.py's). Every rule test runs on the server's file store,
the compact store of the serverless host and that store's image opened again; the last part runs the real detection
first and checks that the audit and detection agree on the same money.

In several of those worlds EMA's reports on the claim end in January or March 2026, before its answer was due. Since 29 Dec 2026 such a
claim waits under "Can't be checked" for a newer report (remitwatch.silence) instead of standing on Work now: the item, its dates and the
audit's line it holds are the same, so those cases say cant_check.
"""
from __future__ import annotations

import datetime as dt
import itertools
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import ema_checks as ec  # noqa: E402
from remitwatch import ema_ledger as el  # noqa: E402
from remitwatch import ema_reports as er  # noqa: E402
from remitwatch import selfcheck as sc  # noqa: E402
from remitwatch.detect import Detector, ensure_schema  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests import test_ema_wiring as wiring  # noqa: E402
from tests.limits import every_limit_confirmed
from tests.test_audit_money_rules import OTHER, _env, audit, ema_check, gaps, kind, sent, usual  # noqa: E402,F401
from tests.test_selfcheck import CAN_SERIALIZE, add_item, ema_line, remit  # noqa: E402

# the invented payers as EMA names them on its lines (payer group, kind, primary payer), and their 835 names for the usual
# payment (remit's payer and payer id)
MCR = dict(payer_group="Medicare (other)", payer_kind="medicare", primary_payer="MEDICARE TEST REGION")
BCT = dict(payer_group="Anthem / BCBS", payer_kind="commercial", primary_payer="BLUE CROSS TEST")
TCO = dict(payer_group="Testcare Health", payer_kind="other", primary_payer="TESTCARE HEALTH")
REMIT_AS = {"Medicare (other)": ("MEDICARE TEST REGION", "MT001"), "Anthem / BCBS": ("BLUE CROSS TEST", "BC001"),
            "Testcare Health": ("TESTCARE HEALTH", "TC001")}


def open_line(c, n: int, svc: str, charged: str, payer: dict, *, cpt: str = "99213", start: int | None = None, **kw) -> str:
    """An EMA claim (link n, bill ZZ00T<n>) of one $150 line no payer answered, charged on `charged`, and its payer's usual
    $90 for the code (four paid lines in February 2026). Returns the line's key in the audit."""
    name, pid = REMIT_AS[payer["payer_group"]]
    usual(c, cpt, payer=name, payer_id=pid, start=start if start is not None else 4000 + n * 4)
    ema_line(c, n, svc=svc, cpt=cpt, bill=f"ZZ00T{n:04d}", first_charge_posted=charged, **dict(payer, **kw))
    return f"ZZ00T{n:04d}|{svc}|{cpt}"


def where(c, key: str) -> tuple | None:
    """The newest audit's list that holds a line (gap, listed, held, unseen or past_window), with its last day and its dollars."""
    for lst in ("gap", "listed", "held", "unseen", "past_window"):
        for g in gaps(c, lst=lst):
            if g["key"] == key:
                return lst, g["deadline"], g["cents"]
    return None


# ============================================================================== NA2: dated as detection dates its item
def test_NA2_the_helper_gives_g8s_dates_and_the_last_day_its_item_is_worked():
    """ema_checks.never_answered_dates, the one call G8 and the audit date a claim no payer answered by: Medicare's year from
    the date of service is firm, moved off a weekend to the payer's own last day; a claim charged after the limit, or that
    never reached the payer, is dated by the limit; one charged on time runs the payer's appeal window past it."""
    nd = ec.never_answered_dates("Medicare (other)", "medicare", "2025-05-31", "MEDICARE TEST REGION", "2025-06-03", "2025-07-18")
    assert (nd["file_by"], nd["legal"], nd["deadline"], nd["timely"], nd["last"]) == ("2026-05-31", "2026-06-01", "2026-05-31",
                                                                                       False, "2026-06-01")
    nd = ec.never_answered_dates("Anthem / BCBS", "commercial", "2026-01-05", "BLUE CROSS TEST", "2026-04-20", "2026-06-04")
    assert (nd["file_by"], nd["deadline"], nd["timely"], nd["last"]) == ("2026-04-05", "2026-04-05", False, "2026-04-05")
    nd = ec.never_answered_dates("Anthem / BCBS", "commercial", "2026-01-05", "BLUE CROSS TEST", "2026-01-07", "2026-02-21",
                                 reached=False)
    assert (nd["deadline"], nd["timely"], nd["last"]) == ("2026-04-05", False, "2026-04-05")
    nd = ec.never_answered_dates("Anthem / BCBS", "commercial", "2026-01-05", "BLUE CROSS TEST", "2026-01-07", "2026-02-21")
    assert (nd["deadline"], nd["legal"], nd["timely"], nd["last"]) == ("2028-04-04", "2028-04-05", True, "2028-04-05")
    # the payer's own limit not known: only a claim charged by the shortest common limit (90 days) was surely on time
    nd = ec.never_answered_dates("Testcare Health", "other", "2025-06-02", "TESTCARE HEALTH", "2025-09-15", "2025-10-30")
    assert (nd["early"], nd["deadline"], nd["timely"], nd["last"]) == ("2025-08-31", "2026-06-02", False, "2026-06-02")
    nd = ec.never_answered_dates("Testcare Health", "other", "2025-06-02", "TESTCARE HEALTH", "2025-08-29", "2025-10-13")
    assert (nd["deadline"], nd["timely"], nd["last"]) == ("2026-11-29", True, "2026-11-29")
    # nothing to date by: no date of service
    assert ec.never_answered_dates("Testcare Health", "other", None, None, None, None)["last"] is None


def test_NA2_a_medicare_claim_is_past_its_window_a_year_after_its_service(kind):
    """Medicare's year from the date of service is firm: a line of Apr 1, 2025 charged on time and never answered is past its
    window on Jun 10, 2026 (its item expired after Apr 1, 2026), never a gap. Before: the audit added the appeal window to
    the year and counted it a gap until late July."""
    key = open_line(kind.conn, 701, "2025-04-01", "2025-04-03", MCR)
    kind.reopen()
    a = audit(kind.conn, "2026-06-10")
    assert where(kind.conn, key) == ("past_window", "2026-04-01", 9000)
    assert a["rows"]["never_answered"]["gap_n"] == 0
    assert (a["past_window"]["never_answered"]["n"], a["past_window"]["never_answered"]["cents"]) == (1, 9000)


def test_NA2_a_medicare_year_that_ends_on_a_weekend_runs_to_the_next_workday(kind):
    """A line of May 31, 2025: Medicare's year ends on Sunday, May 31, 2026, and its own last day is Monday, June 1. On
    June 1 the line is still a gap with that day; on June 2 it is past its window."""
    key = open_line(kind.conn, 702, "2025-05-31", "2025-06-03", MCR)
    kind.reopen()
    audit(kind.conn, "2026-06-01")
    assert where(kind.conn, key) == ("gap", "2026-06-01", 9000)
    audit(kind.conn, "2026-06-02")
    assert where(kind.conn, key) == ("past_window", "2026-06-01", 9000)


def test_NA2_a_medicare_claim_inside_its_year_and_at_the_year_end_stays_a_gap_until_its_last_day(kind):
    """Inside its year a Medicare line is a gap dated by the year's end, never later: Aug 4, 2025 runs to Aug 4, 2026; a line
    of Dec 31, 2025 runs to Dec 31, 2026 and is past its window on Jan 1, 2027."""
    key = open_line(kind.conn, 703, "2025-08-04", "2025-08-06", MCR)
    end = open_line(kind.conn, 704, "2025-12-31", "2026-01-02", MCR, start=4900)
    kind.reopen()
    audit(kind.conn, "2026-06-10")
    assert where(kind.conn, key) == ("gap", "2026-08-04", 9000)
    audit(kind.conn, "2026-12-31")
    assert where(kind.conn, end) == ("gap", "2026-12-31", 9000)
    audit(kind.conn, "2027-01-01")
    assert where(kind.conn, end)[:2] == ("past_window", "2026-12-31")


def test_NA2_a_claim_first_charged_after_its_limit_is_dated_by_the_limit(kind):
    """Blue Cross's 90 days from a service of Jan 5, 2026 end on Apr 5; the claim was first charged on Apr 20. Nothing proves
    a timely filing, so its item is dated Apr 5 and the line is past its window on Jun 25. Before: the audit ran the 24-month
    appeal window past the limit and counted it a gap."""
    key = open_line(kind.conn, 705, "2026-01-05", "2026-04-20", BCT)
    kind.reopen()
    a = audit(kind.conn, "2026-06-25")
    assert where(kind.conn, key) == ("past_window", "2026-04-05", 9000)
    assert a["rows"]["never_answered"]["gap_n"] == 0


def test_NA2_a_claim_rejected_before_the_payer_is_dated_by_the_limit(kind):
    """EMA shows the claim rejected (it never reached the payer): no appeal runs past the limit of Apr 5, 2026. A service
    whose rejected claim was sent again (a second EMA claim, pending) did reach the payer: it keeps the appeal window."""
    key = open_line(kind.conn, 706, "2026-01-05", "2026-01-07", BCT, status_class="rejected")
    again = open_line(kind.conn, 709, "2026-01-05", "2026-01-07", BCT, status_class="rejected", start=4960)
    ema_line(kind.conn, 710, svc="2026-01-05", cpt="99213", bill="ZZ00T0709", first_charge_posted="2026-01-20",
             status_class="pending", **BCT)
    kind.reopen()
    audit(kind.conn, "2026-06-10")
    assert where(kind.conn, key) == ("past_window", "2026-04-05", 9000)
    assert where(kind.conn, again) == ("gap", "2028-04-05", 9000)


def test_NA2_a_service_one_of_whose_claims_ema_shows_with_no_status_or_an_unknown_one_reached_the_payer(kind):
    """The service's first claim was rejected; EMA shows its second with no status, or with a status word EMA's dictionary
    does not know. Detection's never-answered pass (G8) lists such a claim as one that reached the payer and runs the appeal
    window past the limit, to Apr 5, 2028: the line is dated the same, a gap on Jun 10, 2026. Before: only the rejected
    claim was read, and the line was past its window on Apr 5, 2026 while its item was still worked. A service whose two
    claims were rejected and never sent never reached the payer: dated by the limit."""
    c = kind.conn
    blank = open_line(c, 715, "2026-01-05", "2026-01-07", BCT, status_class="rejected", start=5100)
    ema_line(c, 716, svc="2026-01-05", cpt="99213", bill="ZZ00T0715", first_charge_posted="2026-01-20", status_class="none",
             **BCT)
    odd = open_line(c, 717, "2026-01-05", "2026-01-07", BCT, status_class="rejected", start=5110)
    ema_line(c, 718, svc="2026-01-05", cpt="99213", bill="ZZ00T0717", first_charge_posted="2026-01-20",
             status_class="unknown", **BCT)
    never = open_line(c, 719, "2026-01-05", "2026-01-07", BCT, status_class="rejected", start=5120)
    ema_line(c, 720, svc="2026-01-05", cpt="99213", bill="ZZ00T0719", first_charge_posted="2026-01-20",
             status_class="not_sent", **BCT)
    kind.reopen()
    audit(kind.conn, "2026-06-10")
    assert [where(kind.conn, k) for k in (blank, odd, never)] == [("gap", "2028-04-05", 9000), ("gap", "2028-04-05", 9000),
                                                                ("past_window", "2026-04-05", 9000)]


def test_NA2_a_claim_ema_calls_resolved_with_no_answer_and_a_balance_is_money_never_answered(kind):
    """EMA's Production calls these Blue Cross claims (service Jan 5, 2026, charged Jan 7) Resolved/Paid, Resolved/Other with
    an answer on file, or Resolved/Other with none (given up), yet no payer answered them and each holds its $150 open.
    Detection lists each as never answered (G8 drops only a claim not sent, rejected or voided; the 837 and exports' passes
    keep the status as context), so each line is money never answered: a gap to Apr 5, 2028 on Jun 10, 2026, with no item.
    Before: the audit dropped them, the money on no list and in no gap. A voided claim is still left out."""
    c = kind.conn
    lines = [open_line(c, n, "2026-01-05", "2026-01-07", BCT, status_class=cls, start=s)
             for n, cls, s in ((771, "paid", 6000), (772, "settled", 6010), (773, "gave_up", 6020), (774, "void", 6030))]
    kind.reopen()
    a = audit(kind.conn, "2026-06-10")
    assert [where(kind.conn, k) for k in lines] == [("gap", "2028-04-05", 9000)] * 3 + [None]
    assert a["rows"]["never_answered"]["gap_n"] == 3


def ar_status(c, row: int, link: int, word: str, as_of: str = "2026-06-01") -> None:
    """An A/R row that gives an EMA claim's status as of `as_of` (the A/R's own word for the claim)."""
    c.execute("INSERT INTO ema_ar (file_id, row_no, as_of, link, claim_status) VALUES (?,?,?,?,?)", ("AR-NA2", row, as_of, link, word))
    c.commit()


def test_NA2_each_claim_of_a_line_counts_by_its_newest_status_else_by_productions(kind):
    """Each EMA claim of a line counts by its newest status, as detection routes a claim (ema_checks.claim_statuses: the A/R
    first on a tie), and by Production's class where nothing newer names it. Bill ZZ00T0741: Production calls claim 741
    rejected and the A/R, newer, Payment Pending; Production calls claim 742 rejected. One claim is with the payer, so the
    line runs the appeal window past the limit: a gap to Apr 5, 2028 on Jun 10, 2026. Bill ZZ00T0743: Production calls claim
    743 pending and the A/R Rejected, and calls claim 744 not sent: neither reached the payer, so the line is dated by the
    limit and past its window on Apr 5, 2026. Before: Production's classes alone, the other way round each time."""
    c = kind.conn
    reached = open_line(c, 741, "2026-01-05", "2026-01-07", BCT, status_class="rejected", start=5740)
    ema_line(c, 742, svc="2026-01-05", cpt="99213", bill="ZZ00T0741", first_charge_posted="2026-01-20", status_class="rejected",
             **BCT)
    never = open_line(c, 743, "2026-01-05", "2026-01-07", BCT, start=5750)
    ema_line(c, 744, svc="2026-01-05", cpt="99213", bill="ZZ00T0743", first_charge_posted="2026-01-20", status_class="not_sent",
             **BCT)
    ar_status(c, 1, 741, "Payment Pending")
    ar_status(c, 2, 743, "Rejected")
    kind.reopen()
    audit(kind.conn, "2026-06-10")
    assert where(kind.conn, reached) == ("gap", "2028-04-05", 9000)
    assert where(kind.conn, never) == ("past_window", "2026-04-05", 9000)


def test_NA2_a_rejection_or_unsent_status_older_than_the_bills_newest_send_counts_as_a_claim_that_went_out(kind):
    """A status counts only where it is newer than the bill's newest send, as P2 reads a claim's status (detection reads it
    only when its day is after the claim's newest send, and P1 drops a rejection the 837s show sent again after it). Each
    claim of these Blue Cross lines (service Jan 5, 2026, charged Jan 6) went out on Jan 8: bill ZZ00T0751, which
    Production calls rejected as of Jan 20, went out again on Feb 1; so did bill ZZ00T0752, which the A/R calls Rejected as
    of Jan 25, and bill ZZ00T0753, which Production calls not sent as of Jan 20; bill ZZ00T0754, rejected as of Feb 1, went
    out again that same day. Each reached the payer: a gap to Apr 5, 2028 (before: past its window on Apr 5, 2026, while P2
    works the claim sent again). Bill ZZ00T0755, rejected as of Jan 20 and sent again on May 28, waits for that send's
    answer (due Jun 27), counted apart, never a gap. Bill ZZ00T0756, rejected as of Feb 10, after its newest send of Feb 1,
    never reached the payer: past its window on Apr 5, 2026."""
    c = kind.conn
    older = open_line(c, 751, "2026-01-05", "2026-01-06", BCT, status_class="rejected", as_of="2026-01-20", start=5760)
    by_ar = open_line(c, 752, "2026-01-05", "2026-01-06", BCT, as_of="2026-01-20", start=5770)
    ar_status(c, 1, 752, "Rejected", as_of="2026-01-25")
    unsent = open_line(c, 753, "2026-01-05", "2026-01-06", BCT, status_class="not_sent", as_of="2026-01-20", start=5780)
    same_day = open_line(c, 754, "2026-01-05", "2026-01-06", BCT, status_class="rejected", as_of="2026-02-01", start=5790)
    recent = open_line(c, 755, "2026-01-05", "2026-01-06", BCT, status_class="rejected", as_of="2026-01-20", start=5800)
    newer = open_line(c, 756, "2026-01-05", "2026-01-06", BCT, status_class="rejected", as_of="2026-02-10", start=5810)
    for n, again in ((751, "2026-02-01"), (752, "2026-02-01"), (753, "2026-02-01"), (754, "2026-02-01"), (755, "2026-05-28"),
                     (756, "2026-02-01")):
        sent(c, f"ZZ00T0{n}C001", "2026-01-08", payer="BLUE CROSS TEST")
        sent(c, f"ZZ00T0{n}C002", again, payer="BLUE CROSS TEST", freq="7")
    newer_835(c)
    kind.reopen()
    a = audit(kind.conn, "2026-06-10")
    assert [where(kind.conn, k) for k in (older, by_ar, unsent, same_day)] == [("gap", "2028-04-05", 9000)] * 4
    assert where(kind.conn, recent) is None
    assert where(kind.conn, newer) == ("past_window", "2026-04-05", 9000)
    r = a["rows"]["never_answered"]
    assert (r["gap_n"], r["waiting_n"], r["waiting_cents"]) == (4, 1, 9000)


def test_NA2_a_not_sent_status_after_the_837_pass_send_dates_its_line_only_where_ema_checks_own_rule_lists_it(kind):
    """A claim the 837s show sent, which EMA's weekly exports do not list (the 837 pass's, P2), and which EMA's newest report
    calls not sent as of a day after that send: P2 hands it to EMA's own check (C3b, ema_checks.not_sent), which lists it as
    never sent, dated by the first-filing limit, only where the status is at most 14 days old on the day and 14 days or more
    (3 for Invalid) passed from the first charge to the status's day. Where C3b does not list it, detection lists it as the
    837 pass lists it (_left_unsent), as a claim that went out, the appeal window running past the limit. Each line: Blue
    Cross, service Jan 5, 2026, sent on Jan 8, audited on Jun 10.
    - ZZ00T0761 (Production 'not sent' as of Jan 20) and ZZ00T0762 (the A/R 'Batched for Printing' as of Jan 25): a status
      too old for C3b, so a gap to Apr 5, 2028 (before: past its window on Apr 5, 2026, while its item was worked).
    - ZZ00T0763 (the A/R 'Batched for Sending' as of Jun 5): C3b's NOT_SENT, past its window on Apr 5, 2026.
    - ZZ00T0764 (charged May 25, the A/R 'Batched for Printing' as of Jun 5, 11 days later): too soon for C3b, a gap.
    - ZZ00T0765 (charged May 31, the A/R 'Invalid' as of Jun 5, 5 days later): C3b lists it, past its window; ZZ00T0766
      (charged Jun 3, 'Invalid' 2 days later): too soon, a gap.
    - ZZ00T0767: EMA's exports list its claim id, so the exports' path has it (never sent, dated by the limit): past its
      window. ZZ00T0768: the exports list C001 but the 837s show C002 sent, the 837 pass's: a gap.
    - ZZ00T0769: a remittance answered the bill's other service as its primary payer, so the 837 pass chases nothing on
      it: past its window, as before."""
    c = kind.conn
    stale = open_line(c, 761, "2026-01-05", "2026-01-06", BCT, status_class="not_sent", as_of="2026-01-20", start=5900)
    by_ar = open_line(c, 762, "2026-01-05", "2026-01-06", BCT, as_of="2026-01-20", start=5910)
    ar_status(c, 1, 762, "Batched for Printing", as_of="2026-01-25")
    fresh = open_line(c, 763, "2026-01-05", "2026-01-06", BCT, as_of="2026-01-20", start=5920)
    ar_status(c, 2, 763, "Batched for Sending", as_of="2026-06-05")
    young = open_line(c, 764, "2026-01-05", "2026-05-25", BCT, as_of="2026-05-26", start=5930)
    ar_status(c, 3, 764, "Batched for Printing", as_of="2026-06-05")
    invalid = open_line(c, 765, "2026-01-05", "2026-05-31", BCT, as_of="2026-06-01", start=5940)
    ar_status(c, 4, 765, "Invalid", as_of="2026-06-05")
    invalid_young = open_line(c, 766, "2026-01-05", "2026-06-03", BCT, as_of="2026-06-04", start=5950)
    ar_status(c, 5, 766, "Invalid", as_of="2026-06-05")
    exported = open_line(c, 767, "2026-01-05", "2026-01-06", BCT, status_class="not_sent", as_of="2026-01-20", start=5960)
    newer_sub = open_line(c, 768, "2026-01-05", "2026-01-06", BCT, status_class="not_sent", as_of="2026-01-20", start=5970)
    for fp, cid in (("RF-767", "ZZ00T0767C001"), ("RF-768", "ZZ00T0768C001")):
        c.execute("INSERT INTO ema_rows (row_fingerprint, family, claim_id) VALUES (?,?,?)", (fp, "claims", cid))
    answered = open_line(c, 769, "2026-01-05", "2026-01-06", BCT, status_class="not_sent", as_of="2026-01-20", start=5980)
    remit(c, "2026-02-10", "ZZ00T0769C001", [("11102", 120, 70, [("CO", "45", 50)], "2026-01-05")], payer="BLUE CROSS TEST",
          payer_id="BC001")
    for n in range(761, 770):
        sent(c, f"ZZ00T0{n}C00{2 if n == 768 else 1}", "2026-01-08", payer="BLUE CROSS TEST")
    newer_835(c)
    kind.reopen()
    audit(kind.conn, "2026-06-10")
    assert [where(kind.conn, k) for k in (stale, by_ar, young, invalid_young, newer_sub)] == [("gap", "2028-04-05", 9000)] * 5
    assert [where(kind.conn, k) for k in (fresh, invalid, exported, answered)] == [("past_window", "2026-04-05", 9000)] * 4


def export_status(c, cid: str, word: str, made: str, submitted: str | None = None) -> None:
    """A row of EMA's weekly Claim & Claim Status export, pulled on `made`, giving claim `cid` the status `word` (and the
    submission date `submitted`)."""
    sha = f"status-{made}"
    n = c.execute("SELECT COUNT(*) FROM ema_rows").fetchone()[0]
    c.execute("""INSERT INTO ema_rows (row_fingerprint, family, source_sha256, row_index, claim_id, claim_status,
                 claim_submission_date, service_date, cpt) VALUES (?,?,?,?,?,?,?,?,?)""",
              (f"RS-{n}", "claim_status", sha, n, cid, word, submitted, "2026-01-05", "99213"))
    c.execute("""INSERT OR IGNORE INTO ema_sources (source_name, sha256, family, created_at, rows, recorded_at)
                 VALUES (?,?,?,?,?,?)""", (f"Claim & Claim Status {made}.xlsx", sha, "claim_status", made + "T08:00:00", 1,
                                           made + "T09:00:00"))
    c.commit()


def test_NA2_the_exports_own_status_of_the_claim_their_path_chases_dates_its_line_as_that_path_reads_it(kind):
    """A bill whose newest submission EMA's weekly exports list is the exports' path's (P1). P1 reads the claim's status in
    the newest export that gives one, where no A/R or Production status is newer: Rejected stays rejected unless an 837 of
    the claim went out after that export; a print batch was never sent only where no send of the bill is on file; any other
    word reached the payer. Each line: Blue Cross, service Jan 5, 2026, charged Jan 6, the 837 sent on Jan 8 (bill
    ZZ00T0785 has none), audited on Jun 10; the A/R calls each claim Rejected as of Jan 25.
    - ZZ00T0781: the export of Feb 5 calls it Rejected, with a submission date of Feb 1. P1 lists it rejected, dated by the
      limit: past its window on Apr 5, 2026. Before: the A/R's Jan 25 was older than that submission date, so the line was
      read as sent again and stayed a gap to 2028 after P1's item expired.
    - ZZ00T0782: the export calls it Payment Pending: it reached the payer, a gap to Apr 5, 2028.
    - ZZ00T0783: the export calls it Rejected, then its 837 went out again on Feb 10: a gap to 2028.
    - ZZ00T0784: the export calls it Batched for Printing, with a submission date: it went out, a gap to 2028.
    - ZZ00T0785: no A/R row, no send on file, and the export calls it Batched for Printing: never sent, past its window.
    - ZZ00T0786: the exports list C001 (Rejected, in the export of Feb 6) and C002 (Payment Pending, Feb 5, submitted Feb 3):
      P1 chases C002, the newest submission, so the line reached the payer: a gap to 2028.
    - ZZ00T0787: the exports list C001 (Rejected as of Feb 12), but the 837s show C002 sent on Feb 10: the 837 pass's claim
      (P2), which reads no export's status: a gap to 2028."""
    c = kind.conn
    keys = {}
    for n, s in ((781, 6100), (782, 6110), (783, 6120), (784, 6130), (785, 6140), (786, 6150), (787, 6160)):
        keys[n] = open_line(c, n, "2026-01-05", "2026-01-06", BCT, as_of="2026-01-20", start=s)
        if n != 785:
            ar_status(c, n - 780, n, "Rejected", as_of="2026-01-25")
            sent(c, f"ZZ00T0{n}C001", "2026-01-08", payer="BLUE CROSS TEST")
    export_status(c, "ZZ00T0781C001", "Rejected", "2026-02-05", "2026-02-01")
    export_status(c, "ZZ00T0782C001", "Payment Pending", "2026-02-05", "2026-02-01")
    export_status(c, "ZZ00T0783C001", "Rejected", "2026-02-05", "2026-02-01")
    sent(c, "ZZ00T0783C001", "2026-02-10", payer="BLUE CROSS TEST", freq="7")
    export_status(c, "ZZ00T0784C001", "Batched for Printing", "2026-02-05", "2026-02-01")
    export_status(c, "ZZ00T0785C001", "Batched for Printing", "2026-02-05")
    export_status(c, "ZZ00T0786C001", "Rejected", "2026-02-06", "2026-02-01")
    export_status(c, "ZZ00T0786C002", "Payment Pending", "2026-02-05", "2026-02-03")
    export_status(c, "ZZ00T0787C001", "Rejected", "2026-02-12", "2026-02-01")
    sent(c, "ZZ00T0787C002", "2026-02-10", payer="BLUE CROSS TEST", freq="7")
    newer_835(c)
    kind.reopen()
    audit(kind.conn, "2026-06-10")
    assert [where(kind.conn, keys[n]) for n in (781, 785)] == [("past_window", "2026-04-05", 9000)] * 2
    assert [where(kind.conn, keys[n]) for n in (782, 783, 784, 786, 787)] == [("gap", "2028-04-05", 9000)] * 5


def test_NA2_a_print_batch_of_the_claim_the_exports_chase_is_never_sent_unless_that_claim_itself_went_out(kind):
    """P1 reads a print batch claim by claim (detect.run_ema_open_claims: a claim in the print batch with no submission date
    of its own and no 837 of its own claim id was never sent), so a send of the bill's older submission says nothing of the
    newer one EMA made again. Each line: Blue Cross, service Jan 5, 2026, charged Jan 6. C001 went out on Jan 8 (its 837),
    and the export of Jan 15 calls it Payment Pending, submitted Jan 8. The A/R calls the claim Batched for Printing as of
    Jan 25. The export of Mar 15 lists C002, the bill made again, as Batched for Printing. Audited on Jun 10.
    - ZZ00T0791: C002 has no submission date and no 837: never sent, dated by the limit, past its window on Apr 5, 2026.
      Before: C001's send counted for C002, so the line was read as reached and stayed a gap to 2028 after P1's item (in
      EMA's print batch, never sent) had expired.
    - ZZ00T0792: the export gives C002 a submission date of Mar 10: it went out, due Apr 9, a gap to Apr 9, 2028.
    - ZZ00T0793: no submission date, but C002's 837 went out on Mar 12 (sent electronically): due Apr 11, a gap to Apr 11,
      2028."""
    c = kind.conn
    keys = {}
    for n, s in ((791, 6200), (792, 6210), (793, 6220)):
        keys[n] = open_line(c, n, "2026-01-05", "2026-01-06", BCT, as_of="2026-01-20", start=s)
        ar_status(c, n - 780, n, "Batched for Printing", as_of="2026-01-25")
        sent(c, f"ZZ00T0{n}C001", "2026-01-08", payer="BLUE CROSS TEST")
        export_status(c, f"ZZ00T0{n}C001", "Payment Pending", "2026-01-15", "2026-01-08")
    export_status(c, "ZZ00T0791C002", "Batched for Printing", "2026-03-15")
    export_status(c, "ZZ00T0792C002", "Batched for Printing", "2026-03-15", "2026-03-10")
    export_status(c, "ZZ00T0793C002", "Batched for Printing", "2026-03-15")
    sent(c, "ZZ00T0793C002", "2026-03-12", payer="BLUE CROSS TEST", freq="7")
    newer_835(c)
    kind.reopen()
    audit(kind.conn, "2026-06-10")
    assert where(kind.conn, keys[791]) == ("past_window", "2026-04-05", 9000)
    assert [where(kind.conn, keys[n]) for n in (792, 793)] == [("gap", "2028-04-09", 9000), ("gap", "2028-04-11", 9000)]


def test_NA2_a_bill_that_went_out_is_on_time_by_its_first_send_not_its_first_charge(kind):
    """EMA posted the charge on Jan 6, 2026, a day after the service, but the claim first went to Blue Cross on May 20, past
    its limit of Apr 5. Detection's open-claim passes judge a claim that went out by its sends (P1, P2): nothing proves a
    timely filing, its item is dated Apr 5, and the line is past its window, never a gap until 2028. So is one whose only
    send is EMA's submission date of May 28, and one whose first 837 on Jan 8 was a void (a void is no send). One sent on
    Jan 8 and again on May 20 was on time: the appeal window runs from its newest send's answer (Jun 19) to Jun 19, 2028,
    whether the two sends are two claim ids' 837s, one claim id's two 837s, two submission dates EMA's exports give, or an
    837 and an export either way round. At the year end: a service of Dec 31, 2025 sent on Mar 31, 2026, its limit's last
    day, is on time; sent Apr 1, it is dated by that limit. Before: every one was judged by its first charge, on time."""
    c = kind.conn
    late = open_line(c, 721, "2026-01-05", "2026-01-06", BCT, start=5130)
    sent(c, "ZZ00T0721C001", "2026-05-20", payer="BLUE CROSS TEST")
    exported = open_line(c, 722, "2026-01-05", "2026-01-06", BCT, start=5140)
    c.execute("INSERT INTO ema_rows (row_fingerprint, family, claim_id, claim_submission_date) VALUES (?,?,?,?)",
              ("RF-722", "claims", "ZZ00T0722C001", "2026-05-28"))
    voided = open_line(c, 723, "2026-01-05", "2026-01-06", BCT, start=5150)
    sent(c, "ZZ00T0723C001", "2026-01-08", payer="BLUE CROSS TEST", freq="8")
    sent(c, "ZZ00T0723C002", "2026-05-20", payer="BLUE CROSS TEST")
    first = open_line(c, 724, "2026-01-05", "2026-01-06", BCT, start=5160)
    sent(c, "ZZ00T0724C001", "2026-01-08", payer="BLUE CROSS TEST")
    sent(c, "ZZ00T0724C002", "2026-05-20", payer="BLUE CROSS TEST")
    same_id = open_line(c, 727, "2026-01-05", "2026-01-06", BCT, start=5190)
    sent(c, "ZZ00T0727C001", "2026-01-08", payer="BLUE CROSS TEST")
    sent(c, "ZZ00T0727C001", "2026-05-20", payer="BLUE CROSS TEST", freq="7")
    exports = open_line(c, 728, "2026-01-05", "2026-01-06", BCT, start=5200)
    then_837 = open_line(c, 729, "2026-01-05", "2026-01-06", BCT, start=5210)
    then_export = open_line(c, 730, "2026-01-05", "2026-01-06", BCT, start=5220)
    for fp, cid, day in (("RF-728a", "ZZ00T0728C001", "2026-01-08"), ("RF-728b", "ZZ00T0728C001", "2026-05-20"),
                         ("RF-729", "ZZ00T0729C001", "2026-01-08"), ("RF-730", "ZZ00T0730C002", "2026-05-20")):
        c.execute("INSERT INTO ema_rows (row_fingerprint, family, claim_id, claim_submission_date) VALUES (?,?,?,?)",
                  (fp, "claims", cid, day))
    sent(c, "ZZ00T0729C002", "2026-05-20", payer="BLUE CROSS TEST")
    sent(c, "ZZ00T0730C001", "2026-01-08", payer="BLUE CROSS TEST")
    on_last = open_line(c, 725, "2025-12-31", "2026-01-02", BCT, start=5170)
    sent(c, "ZZ00T0725C001", "2026-03-31", payer="BLUE CROSS TEST")
    day_after = open_line(c, 726, "2025-12-31", "2026-01-02", BCT, start=5180)
    sent(c, "ZZ00T0726C001", "2026-04-01", payer="BLUE CROSS TEST")
    newer_835(c, "2026-06-22")
    kind.reopen()
    audit(kind.conn, "2026-06-25")
    assert [where(kind.conn, k) for k in (late, exported, voided)] == [("past_window", "2026-04-05", 9000)] * 3
    assert [where(kind.conn, k) for k in (first, same_id, exports, then_837, then_export)] == [("gap", "2028-06-19", 9000)] * 5
    assert where(kind.conn, on_last) == ("gap", "2028-04-30", 9000)
    assert where(kind.conn, day_after) == ("past_window", "2026-03-31", 9000)


def test_NA2_the_first_filing_limits_own_last_day_counts_where_it_is_the_latest(monkeypatch):
    """The last day is the latest of the item's date, its payer's own limit and the first-filing limit with its own last
    day, as states.windows keeps an item: a first-filing limit whose own last day falls after the appeal window keeps it."""
    rule = ec.filing_rule("Anthem / BCBS", "commercial", payer_name="BLUE CROSS TEST")
    real = ec._legal_deadline
    monkeypatch.setattr(ec, "filing_rule", lambda *a, **k: rule)
    monkeypatch.setattr(ec, "_legal_deadline", lambda day, r: "2031-01-02" if r is rule else real(day, r))
    nd = ec.never_answered_dates("Anthem / BCBS", "commercial", "2026-01-05", "BLUE CROSS TEST", "2026-01-07", "2026-02-21")
    assert (nd["timely"], nd["deadline"], nd["last"]) == (True, "2028-04-04", "2031-01-02")


def test_NA2_a_payer_whose_limit_is_not_known_dates_a_late_charge_by_the_longest_limit(kind):
    """Testcare (its limit not known): charged Sep 15, 2025 for a service of Jun 2, after the shortest common limit (90 days,
    Aug 31). It is dated by the longest (Jun 2, 2026) and is past its window on Jun 10, 2026."""
    key = open_line(kind.conn, 707, "2025-06-02", "2025-09-15", TCO)
    kind.reopen()
    audit(kind.conn, "2026-06-10")
    assert where(kind.conn, key) == ("past_window", "2026-06-02", 9000)


def test_NA2_guard_a_claim_charged_on_time_stays_a_gap_to_the_payers_own_last_day(kind):
    """Charged two days after its service, a Blue Cross claim is timely: its item runs the payer's appeal window past the
    limit, to Apr 4, 2028, and the payer's own last day for it, Apr 5, 2028. The line stays a gap with that day, and a line
    of the same claim with a second code is dated the same. One charged on time but late in the limit (Mar 20) is due an
    answer after the limit (G8's 45 days: May 4), and the appeal window runs from that day: May 4, 2028."""
    key = open_line(kind.conn, 708, "2026-01-05", "2026-01-07", BCT)
    two = open_line(kind.conn, 708, "2026-01-05", "2026-01-07", BCT, cpt="11102", start=4950)
    late = open_line(kind.conn, 711, "2026-01-05", "2026-03-20", BCT, start=4970)
    kind.reopen()
    a = audit(kind.conn, "2026-06-10")
    assert where(kind.conn, key) == ("gap", "2028-04-05", 9000)
    assert where(kind.conn, two)[:2] == ("gap", "2028-04-05")
    assert where(kind.conn, late) == ("gap", "2028-05-04", 9000)
    assert a["rows"]["never_answered"]["gap_n"] == 3


# Anthem's Medicaid plans as EMA names them: the payer says no state, the plan's name does (codes.plan_state). Kentucky's
# plan takes a claim for 365 days from the service, Anthem's other Medicaid plans for 90 (codes.FILING_RULES)
AMD = dict(BCT, payer_kind="medicaid", primary_payer="ANTHEM MEDICAID")


def test_NA2_the_helper_dates_a_claim_by_its_plans_limit_where_the_payers_name_says_no_state():
    """Given the plan, the helper reads its state as the window rules do: Anthem Kentucky Medicaid's year from a service of
    Jan 5, 2026 runs to Jan 5, 2027, so a claim first charged on Apr 20 was on time, and its date runs the plan's appeal
    window past that year (90 days, and Kentucky's 125 days in law: May 10, 2027). EMA's own way of naming the plan ('<plan>
    Medicaid of Ky') says the same. With no plan, an empty one, or one that names no state, the payer's name alone gives
    Anthem Medicaid's 90 days: the claim was charged late and is dated Apr 5, 2026, as G8 dates its item."""
    for plan in ("ANTHEM KENTUCKY MEDICAID", "TESTPLAN MEDICAID OF KY"):
        nd = ec.never_answered_dates("Anthem / BCBS", "medicaid", "2026-01-05", "ANTHEM MEDICAID", "2026-04-20", "2026-06-04",
                                     plan=plan)
        assert (nd["file_by"], nd["timely"], nd["deadline"], nd["legal"], nd["last"]) == (
            "2027-01-05", True, "2027-04-05", "2027-05-10", "2027-05-10"), (plan, nd)
        assert "Kentucky" in nd["limit"] and "Kentucky" in nd["ap"]["label"], nd
    for plan in (None, "", "ANTHEM MEDICAID PLAN"):
        nd = ec.never_answered_dates("Anthem / BCBS", "medicaid", "2026-01-05", "ANTHEM MEDICAID", "2026-04-20", "2026-06-04",
                                     plan=plan)
        assert (nd["file_by"], nd["timely"], nd["last"]) == ("2026-04-05", False, "2026-04-05"), (plan, nd)
    # the plan alone, with no payer's name, gives its state too
    nd = ec.never_answered_dates("Anthem / BCBS", "medicaid", "2026-01-05", None, "2026-04-20", "2026-06-04",
                                 plan="ANTHEM KENTUCKY MEDICAID")
    assert (nd["file_by"], nd["last"]) == ("2027-01-05", "2027-05-10"), nd


def test_NA2_a_line_of_a_plan_whose_name_gives_its_state_is_dated_by_that_plans_limit(kind):
    """EMA names the payer Anthem Medicaid and the plan Anthem Kentucky Medicaid (or, its own way, '<plan> Medicaid of Ky'):
    a claim of Jan 5, 2026 first charged on Apr 20 is inside Kentucky's year, so on Jun 25, 2026 its line is a gap to the
    last day of the plan's appeal window, May 10, 2027 (before: the plan was not read, and the line was past its window on
    Apr 5, 2026, the money counted lost while the plan still takes the claim). The same plan's claim first charged after its
    year (service Apr 20, 2025, charged Apr 27, 2026) is dated by that year and past its window. A line whose plan names no
    state keeps the payer's 90 days."""
    c = kind.conn
    ky = open_line(c, 731, "2026-01-05", "2026-04-20", AMD, plan="ANTHEM KENTUCKY MEDICAID", start=5700)
    own = open_line(c, 732, "2026-01-05", "2026-04-20", AMD, plan="TESTPLAN MEDICAID OF KY", start=5710)
    late = open_line(c, 733, "2025-04-20", "2026-04-27", AMD, plan="ANTHEM KENTUCKY MEDICAID", start=5720)
    none = open_line(c, 734, "2026-01-05", "2026-04-20", AMD, plan="ANTHEM MEDICAID PLAN", start=5730)
    kind.reopen()
    a = audit(kind.conn, "2026-06-25")
    assert [where(kind.conn, k) for k in (ky, own)] == [("gap", "2027-05-10", 9000)] * 2
    assert where(kind.conn, late) == ("past_window", "2026-04-20", 9000)
    assert where(kind.conn, none) == ("past_window", "2026-04-05", 9000)
    assert a["rows"]["never_answered"]["gap_n"] == 2


# ============================================================================== NA3: due as detection works it out
def production(c, as_of: str) -> None:
    """EMA's Production report on file, read through `as_of`."""
    c.execute("""INSERT INTO ema_report_files (file_id, report, scope, posted_lo, posted_hi, as_of, status)
                 VALUES (?, 'production', 'posted', ?, ?, ?, 'current')""", (f"PROD-{as_of}", "2025-01-01", as_of, as_of))
    c.commit()


def newer_835(c, paid_on: str = "2026-06-05") -> None:
    """A Blue Cross remittance of another bill, so the 835s on file reach `paid_on`."""
    remit(c, paid_on, "ZZ00T0899C001", [("99213", 150, 90, [("CO", "45", 60)], "2026-05-01")], payer="BLUE CROSS TEST",
          payer_id="BC001")


def holding(a: dict) -> dict:
    return {h["held_as"]: (h["n"], h["cents"]) for h in a["gaps_by_holding"]}


def unseen(a: dict) -> dict:
    """What nothing on file can judge yet, by how RemitWatch holds it: beside the gaps, never in them."""
    return {h["held_as"]: (h["n"], h["cents"]) for h in a["unseen_by_holding"]}


def test_NA3_a_claim_sent_again_waits_for_the_answer_to_its_newest_send(kind):
    """Claim ZZ00T0801C001 went to Blue Cross on Jan 8, 2026 and was never answered; its replacement C002 went out on May 28.
    Detection waits for C002's answer until Jun 27 (the newest send + 30 days): on Jun 10 the line is counted apart as not
    yet due, with its dollars, neither a gap nor dropped. Before: a gap with no item. A claim of Mar 2 first sent on May 20
    waits the same way (due Jun 19), and so does one whose only send is the submission date EMA's weekly exports give (May
    28). Blue Cross answers 95% of claims within 90 days of the service: a claim of Mar 30 sent Apr 1 is due Jun 28, not
    May 1. A Medicare claim sent again on May 28 for a service of Apr 1, 2025 is past its window all the same (its year
    ended Apr 1, 2026): never waiting. Nor is a claim of Jan 5 first sent on May 20, or on May 28 by the exports: it went
    out past its limit of Apr 5, and is dated by it (NA2)."""
    c = kind.conn
    c.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:turnaround', ?)",
              ('{"groups": {"Anthem / BCBS": {"svc_p95": 90, "n": 20}}}',))
    key = open_line(c, 801, "2026-01-05", "2026-01-06", BCT)
    sent(c, "ZZ00T0801C001", "2026-01-08", payer="BLUE CROSS TEST")
    sent(c, "ZZ00T0801C002", "2026-05-28", payer="BLUE CROSS TEST")
    late = open_line(c, 802, "2026-01-05", "2026-01-06", BCT, start=5010)
    sent(c, "ZZ00T0802C001", "2026-05-20", payer="BLUE CROSS TEST")
    exported = open_line(c, 812, "2026-01-05", "2026-01-06", BCT, start=5050)
    c.execute("INSERT INTO ema_rows (row_fingerprint, family, claim_id, claim_submission_date) VALUES (?,?,?,?)",
              ("RF-812", "claims", "ZZ00T0812C001", "2026-05-28"))
    slow = open_line(c, 811, "2026-03-30", "2026-03-31", BCT, start=5060)
    sent(c, "ZZ00T0811C001", "2026-04-01", payer="BLUE CROSS TEST")
    past = open_line(c, 813, "2025-04-01", "2025-04-03", MCR, start=5070)
    sent(c, "ZZ00T0813C002", "2026-05-28", payer="MEDICARE TEST REGION")
    first = open_line(c, 815, "2026-03-02", "2026-03-03", BCT)
    sent(c, "ZZ00T0815C001", "2026-05-20", payer="BLUE CROSS TEST")
    first_exported = open_line(c, 816, "2026-03-02", "2026-03-03", BCT)
    c.execute("INSERT INTO ema_rows (row_fingerprint, family, claim_id, claim_submission_date) VALUES (?,?,?,?)",
              ("RF-816", "claims", "ZZ00T0816C001", "2026-05-28"))
    newer_835(c)
    kind.reopen()
    a = audit(kind.conn, "2026-06-10")
    assert [where(kind.conn, k) for k in (key, first, first_exported, slow)] == [None] * 4
    assert [where(kind.conn, k) for k in (late, exported)] == [("past_window", "2026-04-05", 9000)] * 2
    assert where(kind.conn, past) == ("past_window", "2026-04-01", 9000)
    r = a["rows"]["never_answered"]
    assert (r["gap_n"], r["waiting_n"], r["waiting_cents"], r["waiting_charge_cents"]) == (0, 4, 36000, 0)
    row = next(x for x in sc.money_table(kind.conn, "2026-06-10")["latest"]["rows"] if x["key"] == "never_answered")
    assert any("4 lines billed and not yet due an answer" in w and "about $360 at the usual payment" in w for w in row["notes"]), row["notes"]


def test_NA3_guard_a_resend_whose_answer_is_overdue_is_a_gap_and_a_listed_one_stays_listed(kind):
    """Sent again on Mar 2, 2026, the claim's answer was due Apr 1; the 835s on file reach Jun 5: a gap with no item on Jun
    10. A claim sent on Jan 8 and again on May 28, not yet due, that an item already lists stays listed. A void sent on May
    28 is no send: a claim sent Mar 2 and voided since is due Apr 1 and a gap too."""
    c = kind.conn
    key = open_line(c, 803, "2026-01-05", "2026-01-06", BCT)
    sent(c, "ZZ00T0803C001", "2026-01-08", payer="BLUE CROSS TEST")
    sent(c, "ZZ00T0803C002", "2026-03-02", payer="BLUE CROSS TEST")
    voided = open_line(c, 814, "2026-01-05", "2026-01-06", BCT, start=5080)
    sent(c, "ZZ00T0814C001", "2026-03-02", payer="BLUE CROSS TEST")
    sent(c, "ZZ00T0814C001", "2026-05-28", payer="BLUE CROSS TEST", freq="8")
    listed = open_line(c, 804, "2026-01-05", "2026-01-06", BCT, start=5020)
    sent(c, "ZZ00T0804C001", "2026-01-08", payer="BLUE CROSS TEST")
    sent(c, "ZZ00T0804C002", "2026-05-28", payer="BLUE CROSS TEST")
    add_item(c, "F-na3-listed", signal="NO_ANSWER", category="denial", patient_control_number="ZZ00T0804C002",
             service_date="2026-01-05", procedure_code="99213", payer_group="Anthem / BCBS", appeal_deadline="2028-04-04")
    newer_835(c)
    kind.reopen()
    a = audit(kind.conn, "2026-06-10")
    assert where(kind.conn, key) == ("gap", "2028-04-05", 9000)
    assert where(kind.conn, voided)[:2] == ("gap", "2028-04-05")
    assert where(kind.conn, listed)[0] == "listed"
    assert holding(a) == {"no_item": (2, 18000)}
    assert a["rows"]["never_answered"]["waiting_n"] == 0


def test_NA3_a_claim_due_after_productions_last_day_cannot_be_judged_yet(kind):
    """EMA alone knows the claim (no 837): charged Apr 20, 2026, its answer is due Jun 4 (G8's 45 days), and EMA's
    Production report reaches only Jun 1. On Jun 10 nothing on file can say whether it was answered: no gap of the lists, and
    never dropped or waiting forever on a stalled feed, but a line of its own list with its dollars (blindness is loud). A claim
    charged Apr 1 (due May 16) is a plain gap: Production shows no answer through Jun 1. A claim sent on Mar 2 (due Apr 1) whose
    payer's 835s on file stop on Feb 5 cannot be judged either."""
    c = kind.conn
    behind = open_line(c, 805, "2026-04-17", "2026-04-20", BCT)
    plain = open_line(c, 806, "2026-03-30", "2026-04-01", BCT, start=5030)
    stopped = open_line(c, 810, "2026-01-05", "2026-01-06", BCT, start=5040)
    sent(c, "ZZ00T0810C001", "2026-03-02", payer="BLUE CROSS TEST")
    production(c, "2026-06-01")
    kind.reopen()
    a = audit(kind.conn, "2026-06-10")
    assert [where(kind.conn, k)[0] for k in (behind, plain, stopped)] == ["unseen", "gap", "unseen"]
    assert holding(a) == {"no_item": (1, 9000)} and unseen(a) == {"feed_behind": (2, 18000)}
    r = a["rows"]["never_answered"]
    assert (r["gap_n"], r["gap_cents"], r["unseen_n"], r["unseen_cents"], r["waiting_n"]) == (1, 9000, 2, 18000, 0)
    # neither side of the share, nor the money on the table
    assert (a["gaps_n"], a["gaps_cents"], a["unseen_n"], a["unseen_cents"]) == (1, 9000, 2, 18000)
    assert (a["coverage"]["missed"], a["coverage"]["unseen"], a["coverage"]["unseen_cents"]) == (1, 2, 18000)
    assert (a["totals"]["gap_n"], a["totals"]["unseen_n"], a["totals"]["unseen_cents"]) == (1, 2, 18000)


def test_NA3_a_bill_sent_with_no_answers_on_file_at_all_cannot_be_judged_yet(kind):
    """No remittance is on file at all and no Production report: nothing can show the payer's answer. A claim sent on Mar 2,
    2026 (due Apr 1) is on Jun 10 one nothing on file can judge, with its charge (no usual payment sizes it): never waiting, never
    dropped, never a gap."""
    c = kind.conn
    ema_line(c, 820, svc="2026-01-05", cpt="99213", bill="ZZ00T0820", first_charge_posted="2026-01-06", **BCT)
    sent(c, "ZZ00T0820C001", "2026-03-02", payer="BLUE CROSS TEST")
    kind.reopen()
    a = audit(kind.conn, "2026-06-10")
    assert where(kind.conn, "ZZ00T0820|2026-01-05|99213") == ("unseen", "2028-04-05", 0)
    assert holding(a) == {} and unseen(a) == {"feed_behind": (1, 0)}
    r = a["rows"]["never_answered"]
    assert (r["waiting_n"], r["gap_n"], r["unseen_n"], r["unseen_unsized_n"], r["unseen_unsized_charge_cents"]) == (0, 0, 1, 1, 15000)
    assert (r["unsized_n"], r["unsized_charge_cents"]) == (0, 0)       # (the money on the table's own unsized lines)


def test_NA3_a_line_past_the_feeds_last_day_keeps_the_holding_of_the_item_remitwatch_set_aside(kind):
    """Due Jun 4 by G8's clock while Production reaches Jun 1, the feeds cannot judge the line. Where RemitWatch's own item for it
    says it can't be checked, it is named by that item, with its id. Where the item expired, RemitWatch decided on it: that is a gap,
    whatever the feeds show, named by its item as every other gap is. Only a line no item works is named by the feeds."""
    c = kind.conn
    aside = open_line(c, 821, "2026-04-17", "2026-04-20", BCT)
    gone = open_line(c, 822, "2026-04-17", "2026-04-20", BCT, start=5600)
    add_item(c, "F-na3-aside", signal="NO_ANSWER", category="denial", work_state="cant_check",
             patient_control_number="ZZ00T0821C001", service_date="2026-04-17", procedure_code="99213",
             payer_group="Anthem / BCBS", appeal_deadline="2028-07-16")
    add_item(c, "F-na3-gone", signal="NO_ANSWER", category="denial", work_state="expired",
             patient_control_number="ZZ00T0822C001", service_date="2026-04-17", procedure_code="99213",
             payer_group="Anthem / BCBS", appeal_deadline="2026-06-01")
    production(c, "2026-06-01")
    kind.reopen()
    a = audit(kind.conn, "2026-06-10")
    assert [where(kind.conn, k)[0] for k in (aside, gone)] == ["unseen", "gap"]
    assert holding(a) == {"expired": (1, 9000)} and unseen(a) == {"cant_check": (1, 9000)}
    got = {g["key"]: g["finding_id"] for lst in ("gap", "unseen") for g in gaps(kind.conn, "never_answered", lst)}
    assert (got[aside], got[gone]) == ("F-na3-aside", "F-na3-gone")


def test_NA3_the_audit_waits_g8s_charge_to_answer_time_not_the_835s_service_to_answer_time(kind):
    """Blue Cross answers its 835s 15 days after the service, and Production has too few claims to measure its time from
    charge to answer (45 days). A claim EMA alone knows, charged May 5, 2026, is due Jun 19 by G8's clock: on Jun 10 it is
    counted apart as not yet due (before: a gap after 30 days). A line no usual payment sizes waits with its charge, and
    one at the year's end waits into the next year."""
    c = kind.conn
    c.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:turnaround', ?)",
              ('{"groups": {"Anthem / BCBS": {"svc_p95": 15, "n": 20}}}',))
    key = open_line(c, 807, "2026-05-04", "2026-05-05", BCT)
    ema_line(c, 808, svc="2026-05-04", cpt="99215", bill="ZZ00T0808", first_charge_posted="2026-05-05", charges=25000,
             ins_charges=25000, balance=25000, **BCT)
    production(c, "2026-06-10")
    kind.reopen()
    a = audit(kind.conn, "2026-06-10")
    assert where(kind.conn, key) is None
    r = a["rows"]["never_answered"]
    assert (r["gap_n"], r["waiting_n"], r["waiting_cents"], r["waiting_charge_cents"]) == (0, 2, 9000, 25000)
    year_end = open_line(kind.conn, 809, "2026-12-18", "2026-12-20", BCT, start=5040)
    production(kind.conn, "2027-01-02")
    a = audit(kind.conn, "2027-01-02")
    assert where(kind.conn, year_end) is None and a["rows"]["never_answered"]["waiting_n"] == 1


def test_NA3_a_claim_ema_shows_rejected_waits_for_no_answer(kind):
    """A claim EMA shows rejected before the payer (service May 28, 2026, charged May 30) waits for no answer: detection
    lists a rejected claim at once (P1 and C3f; G8 leaves it to them). On Jun 10, with no item listing it, its line is a gap
    with no item, dated by Blue Cross's limit (Aug 26): never counted apart as not yet due, and never named as a gap the
    feeds cannot check yet (before: counted apart, waiting for an answer due Jul 14). So is one Production calls pending and
    the A/R, newer, Rejected. A claim EMA shows never sent keeps waiting (P1 waits for an unsent claim against the exports'
    day), and so does a service whose rejected claim went out again on another EMA claim."""
    c = kind.conn
    rejected = open_line(c, 905, "2026-05-28", "2026-05-30", BCT, status_class="rejected", start=7200)
    by_ar = open_line(c, 906, "2026-05-28", "2026-05-30", BCT, start=7210)
    ar_status(c, 1, 906, "Rejected", as_of="2026-06-08")
    unsent = open_line(c, 907, "2026-05-28", "2026-05-30", BCT, status_class="not_sent", start=7220)
    again = open_line(c, 908, "2026-05-28", "2026-05-30", BCT, status_class="rejected", start=7230)
    ema_line(c, 909, svc="2026-05-28", cpt="99213", bill="ZZ00T0908", first_charge_posted="2026-06-02", **BCT)
    production(c, "2026-06-09")
    kind.reopen()
    a = audit(kind.conn, "2026-06-10")
    assert [where(kind.conn, k) for k in (rejected, by_ar)] == [("gap", "2026-08-26", 9000)] * 2
    assert [where(kind.conn, k) for k in (unsent, again)] == [None, None]
    r = a["rows"]["never_answered"]
    assert (r["gap_n"], r["waiting_n"], r["waiting_cents"]) == (2, 2, 18000)
    assert holding(a) == {"no_item": (2, 18000)}


# ============================================================================== NA5: a claim item lists its EMA claim
def test_NA5_an_837_claims_item_lists_the_ema_claim_it_names_where_ema_knows_no_bill(kind):
    """EMA claim 308 carries no claim id (no A/R row, no 835): the audit keys its line by the EMA claim number. Detection's
    item for 837 claim ZZ00T0308C001 names EMA claim 308: the line is listed by it, and when that item has expired the line
    is a gap held as expired, never as one no item works. EMA claim 309, which no item names, stays a gap with no item.
    Before: the item was filed under its claim id only, and both lines were gaps with no item."""
    c = kind.conn
    usual(c, payer="BLUE CROSS TEST", payer_id="BC001", start=5100)
    ema_line(c, 308, svc="2026-04-06", bill=None, first_charge_posted="2026-04-07", **BCT)
    ema_line(c, 309, svc="2026-04-06", bill=None, first_charge_posted="2026-04-07", **BCT)
    add_item(c, "F-na5-listed", signal="NO_ANSWER", category="denial", patient_control_number="ZZ00T0308C001", ema_link=308,
             service_date="2026-04-06", procedure_code="99213", payer_group="Anthem / BCBS", appeal_deadline="2028-04-04")
    kind.reopen()
    a = audit(kind.conn, "2026-06-25")
    assert where(kind.conn, "link:308|2026-04-06|99213")[0] == "listed"
    assert where(kind.conn, "link:309|2026-04-06|99213")[0] == "gap"
    assert holding(a) == {"no_item": (1, 9000)}
    kind.conn.execute("UPDATE findings SET work_state = 'expired' WHERE finding_id = 'F-na5-listed'")
    kind.conn.commit()
    a = audit(kind.conn, "2026-06-26")
    assert where(kind.conn, "link:308|2026-04-06|99213")[0] == "gap"
    assert holding(a) == {"expired": (1, 9000), "no_item": (1, 9000)}


def test_NA5_guard_an_item_of_a_bill_ema_knows_holds_its_line_and_a_denial_item_holds_no_unanswered_line(kind):
    """EMA claim 311's bill is known (ZZ00T0311): the item of its claim id holds its line as before. A denial item that
    names EMA claim 312 is not a claim item: it holds no unanswered line of that claim."""
    c = kind.conn
    usual(c, payer="BLUE CROSS TEST", payer_id="BC001", start=5110)
    ema_line(c, 311, svc="2026-04-06", bill="ZZ00T0311", first_charge_posted="2026-04-07", **BCT)
    add_item(c, "F-na5-bill", signal="NO_ANSWER", category="denial", patient_control_number="ZZ00T0311C001", ema_link=311,
             service_date="2026-04-06", procedure_code="99213", payer_group="Anthem / BCBS", appeal_deadline="2028-04-04")
    ema_line(c, 312, svc="2026-04-06", bill=None, first_charge_posted="2026-04-07", **BCT)
    add_item(c, "F-na5-denial", signal="DENIED_AUTH", patient_control_number="ZZ00T0312C001", ema_link=312,
             service_date="2026-04-06", procedure_code="99214", payer_group="Anthem / BCBS")
    kind.reopen()
    a = audit(kind.conn, "2026-06-25")
    assert where(kind.conn, "ZZ00T0311|2026-04-06|99213")[0] == "listed"
    assert where(kind.conn, "link:312|2026-04-06|99213")[0] == "gap"
    assert holding(a) == {"no_item": (1, 9000)}


def test_NA5_guard_a_claim_item_holds_the_lines_of_its_bill_it_does_not_name(kind):
    """Detection's never-answered item for claim ZZ00T0351C001 names its visit (99213); the claim's biopsy (11102), never
    answered either, has no item of its own: the item holds it through its bill, so both lines are listed, never a gap.
    The same claim's item names EMA claim 351 too: filing it there as well never lists the line twice."""
    c = kind.conn
    key = open_line(c, 351, "2026-01-05", "2026-01-07", BCT, start=5500)
    two = open_line(c, 351, "2026-01-05", "2026-01-07", BCT, cpt="11102", start=5510)
    add_item(c, "F-na5-bill2", signal="NO_ANSWER", category="denial", patient_control_number="ZZ00T0351C001", ema_link=351,
             service_date="2026-01-05", procedure_code="99213", payer_group="Anthem / BCBS", appeal_deadline="2028-04-04")
    kind.reopen()
    a = audit(kind.conn, "2026-06-10")
    assert [where(kind.conn, k)[0] for k in (key, two)] == ["listed", "listed"]
    listed = [g for g in gaps(kind.conn, lst="listed") if g["key"] in (key, two)]
    assert len(listed) == 2 and a["rows"]["never_answered"]["gap_n"] == 0, listed


# ============================================================================== NA6: a copy of a claim a payer answered
def visit(c, link: int, nk: int, *, charge: int = 15000, answered: bool = False, cpt: str = "99213", payer: dict = BCT,
          svc: str = "2026-03-02") -> str:
    """One service of a patient (EMA's name key `nk`) on EMA claim `link` (bill ZZ00T<link>): answered (paid $80, nothing
    left open) or not (its charge open). Returns the audit's key of its line."""
    open_bal = 0 if answered else charge
    ema_line(c, link, svc=svc, cpt=cpt, bill=f"ZZ00T{link:04d}", name_key=nk, charges=charge, ins_charges=charge,
             ins_paid=8000 if answered else 0, balance=open_bal, first_charge_posted="2026-03-03",
             status_class="paid" if answered else "pending", **payer)
    return f"ZZ00T{link:04d}|{svc}|{cpt}"


def test_NA6_a_line_its_payer_answered_on_another_ema_claim_is_counted_apart_never_a_gap(kind):
    """One visit on two EMA claims of one patient: 309 and 310, both 99213 $150 on Mar 2, 2026, to Blue Cross. Blue Cross
    answered 310 (paid $80); 309 was never answered. 309's $150 is a copy to take off in EMA, counted apart with its
    dollars: never a gap, whatever its age. Before: a gap of $90 with no item."""
    c = kind.conn
    usual(c, payer="BLUE CROSS TEST", payer_id="BC001", start=5200)
    copy = visit(c, 309, 77)
    visit(c, 310, 77, answered=True)
    kind.reopen()
    a = audit(kind.conn, "2026-06-10")
    assert where(kind.conn, copy) is None
    r = a["rows"]["never_answered"]
    assert (r["gap_n"], r["copy_n"], r["copy_cents"]) == (0, 1, 15000)
    row = next(x for x in sc.money_table(kind.conn, "2026-06-10")["latest"]["rows"] if x["key"] == "never_answered")
    assert any("answered on another of EMA's claims" in w and "$150" in w for w in row["notes"]), row["notes"]


def test_NA6_guard_another_charge_another_payer_or_a_second_service_stays_a_gap(kind):
    """Not a copy, so still a gap: a line charged $95 beside an answered $150 one (more than 2% apart); a line whose
    other claim another payer answered; of two open claims beside one answered, the second (two services that day);
    and the professional part (26) of a test whose other claim billed the technical part (TC) at the same charge."""
    c = kind.conn
    usual(c, payer="BLUE CROSS TEST", payer_id="BC001", start=5210)
    usual(c, "88305", payer="BLUE CROSS TEST", payer_id="BC001", start=5220)
    cheap = visit(c, 311, 78, charge=9500)
    visit(c, 312, 78, answered=True)
    other = visit(c, 313, 79)
    visit(c, 314, 79, answered=True, payer=dict(BCT, payer_group="Testcare Health"))
    first, second = visit(c, 315, 80), visit(c, 316, 80)
    visit(c, 317, 80, answered=True)
    part = visit(c, 318, 81, cpt="88305")
    visit(c, 319, 81, cpt="88305", answered=True)
    from remitwatch import x12_837
    x12_837.ensure_schema(c)
    for link, mod in ((318, "26"), (319, "TC")):
        c.execute("INSERT INTO ema_claim_links (claim_id, link, bill) VALUES (?,?,?)", (f"ZZ00T{link:04d}C001", link, f"ZZ00T{link:04d}"))
        c.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code) VALUES (?,?,?,?)",
                  (f"K-{link}", f"ZZ00T{link:04d}C001", "2026-03-03", "1"))
        c.execute("""INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, procedure_code, modifiers,
                     charge_cents, service_date) VALUES (?,?,?,?,?,?,?)""",
                  (f"L-{link}", f"K-{link}", f"ZZ00T{link:04d}C001", "88305", mod, 15000, "2026-03-02"))
    newer_835(c)            # (the part's claim file was sent in March: Blue Cross's remittances reach the day its answer was due)
    kind.reopen()
    a = audit(kind.conn, "2026-06-10")
    gap = {g["key"] for g in gaps(kind.conn, "never_answered")}
    assert {cheap, other, part} <= gap and len({first, second} & gap) == 1, gap
    r = a["rows"]["never_answered"]
    assert (r["gap_n"], r["copy_n"], r["copy_cents"]) == (4, 1, 15000)


def test_NA6_a_copy_counts_its_open_balance_and_a_bill_with_one_copy_of_two_claims_stays_a_gap(kind):
    """A copy whose EMA claim (320) holds $120 of its $150 charge open is counted apart at $120, the balance to take off in
    EMA. A bill with two open EMA claims for the service (330 and 331), beside one answered claim of another bill (332),
    holds one copy and one claim no payer answered: the line stays a gap of one usual payment ($90), never counted apart."""
    c = kind.conn
    usual(c, payer="BLUE CROSS TEST", payer_id="BC001", start=5230)
    ema_line(c, 320, svc="2026-03-02", cpt="99213", bill="ZZ00T0320", name_key=82, charges=15000, ins_charges=15000,
             balance=12000, first_charge_posted="2026-03-03", **BCT)
    visit(c, 321, 82, answered=True)
    for link in (330, 331):
        ema_line(c, link, svc="2026-03-02", cpt="99213", bill="ZZ00T0330", name_key=83, charges=15000, ins_charges=15000,
                 balance=15000, first_charge_posted="2026-03-03", **BCT)
    visit(c, 332, 83, answered=True)
    kind.reopen()
    a = audit(kind.conn, "2026-06-10")
    assert where(kind.conn, "ZZ00T0320|2026-03-02|99213") is None
    got = where(kind.conn, "ZZ00T0330|2026-03-02|99213")
    assert (got[0], got[2]) == ("gap", 9000), got
    r = a["rows"]["never_answered"]
    assert (r["gap_n"], r["copy_n"], r["copy_cents"]) == (1, 1, 12000)


def test_NA6_a_line_whose_other_claim_an_835_answered_that_ema_never_posted_is_a_copy(kind):
    """One visit on two EMA claims of one patient (340 and 341, 99213 $150 on Mar 2, 2026, Blue Cross). Blue Cross answered
    claim ZZ00T0341C001 in an 835 (paid $80) that EMA never posted, so EMA shows neither claim answered. 341's line is
    answered (the 835), and 340's is a copy of that service: counted apart at its $150 balance, never a gap. Before: a gap
    of $90 beside the payment to post on 341, the one service counted twice. Two open claims beside the one answered: one
    is the copy, the other stays a gap (a second service that day)."""
    c = kind.conn
    usual(c, payer="BLUE CROSS TEST", payer_id="BC001", start=5240)
    copy = visit(c, 340, 84)
    visit(c, 341, 84)
    remit(c, "2026-03-28", "ZZ00T0341C001", [("99213", 150, 80, [("CO", "45", 70)], "2026-03-02")], payer="BLUE CROSS TEST",
          payer_id="BC001")
    first, second = visit(c, 342, 85), visit(c, 343, 85)
    visit(c, 344, 85)
    remit(c, "2026-03-28", "ZZ00T0344C001", [("99213", 150, 80, [("CO", "45", 70)], "2026-03-02")], payer="BLUE CROSS TEST",
          payer_id="BC001")
    kind.reopen()
    a = audit(kind.conn, "2026-06-10")
    gap = {g["key"] for g in gaps(kind.conn, "never_answered")}
    assert copy not in gap and "ZZ00T0341|2026-03-02|99213" not in gap and len({first, second} & gap) == 1, gap
    r = a["rows"]["never_answered"]
    assert (r["gap_n"], r["copy_n"], r["copy_cents"]) == (1, 2, 30000)


def test_NA6_guard_an_835_answer_of_another_payer_another_code_or_a_later_payer_leaves_the_line_a_gap(kind):
    """The other claim's 835 answer makes the open line a copy only when it is its first payer's answer to the same service:
    an answer from another payer (Otherplan), one for another code (99214), or one Blue Cross made as a later payer (status 2)
    leaves the line a gap. So does an open claim billed for two units ($300) beside an answered one-unit claim."""
    c = kind.conn
    usual(c, payer="BLUE CROSS TEST", payer_id="BC001", start=5250)
    other = visit(c, 345, 86)
    visit(c, 346, 86)
    remit(c, "2026-03-28", "ZZ00T0346C001", [("99213", 150, 80, [("CO", "45", 70)], "2026-03-02")], **OTHER)
    code = visit(c, 347, 87)
    visit(c, 348, 87)
    remit(c, "2026-03-28", "ZZ00T0348C001", [("99214", 150, 80, [("CO", "45", 70)], "2026-03-02")], payer="BLUE CROSS TEST",
          payer_id="BC001")
    later = visit(c, 349, 88)
    visit(c, 350, 88)
    remit(c, "2026-03-28", "ZZ00T0350C001", [("99213", 150, 80, [("CO", "45", 70)], "2026-03-02")], payer="BLUE CROSS TEST",
          payer_id="BC001", status="2")
    units = visit(c, 351, 89, charge=30000)
    visit(c, 352, 89)
    remit(c, "2026-03-28", "ZZ00T0352C001", [("99213", 150, 80, [("CO", "45", 70)], "2026-03-02")], payer="BLUE CROSS TEST",
          payer_id="BC001")
    kind.reopen()
    a = audit(kind.conn, "2026-06-10")
    gap = {g["key"] for g in gaps(kind.conn, "never_answered")}
    assert {other, code, later, units} <= gap, gap
    assert a["rows"]["never_answered"]["copy_n"] == 0


def answered_unpaid(c, link: int, nk: int, **kw) -> None:
    """EMA claim `link` (bill ZZ00T<link>) of a patient (name key `nk`): Blue Cross's 99213 $150 of Mar 2, 2026 that its payer
    answered in EMA with nothing paid (a reason posted on it; kw: what else EMA holds on the line)."""
    row = dict(svc="2026-03-02", cpt="99213", bill=f"ZZ00T{link:04d}", name_key=nk, charges=15000, ins_charges=15000,
               ins_paid=0, balance=15000, ins_answer_rows=1, first_charge_posted="2026-03-03", status_class="denied")
    row.update(kw)
    ema_line(c, link, **dict(BCT, **row))


def test_NA6_a_claim_its_payer_answered_in_ema_with_nothing_paid_leaves_its_copy_a_line(kind):
    """The other claim is the answered service where its payer paid it in EMA, as G8 reads a service paid on another of
    EMA's claims, or where an 835 shows its first payer's answer. Blue Cross answered the visit in EMA alone, nothing paid:
    on claim 361 a denial reason with the $150 left open, on 364 the $150 written off, on 366 $80 allowed to the patient's
    deductible. EMA claims 362, 365 and 367 (the same patient, date, code and charge, never answered) are each a gap of $90,
    as G8 lists each (the claim sent again may be live money): never counted apart as a copy. Before: copies, on no list
    and in no gap. A claim answered with nothing paid is no line no payer answered either: beside a claim the payer paid
    (372), the open claim 371 is the copy, not left a gap by an answered claim (370) read as open."""
    c = kind.conn
    usual(c, payer="BLUE CROSS TEST", payer_id="BC001", start=5260)
    answered_unpaid(c, 361, 91)
    reason = visit(c, 362, 91)
    answered_unpaid(c, 364, 92, noncontractual=15000, balance=0)
    written_off = visit(c, 365, 92)
    answered_unpaid(c, 366, 93, allowed=8000, contractual=7000, balance=8000, status_class="paid")
    deductible = visit(c, 367, 93)
    answered_unpaid(c, 370, 94)
    copy = visit(c, 371, 94)
    visit(c, 372, 94, answered=True)
    kind.reopen()
    a = audit(kind.conn, "2026-06-10")
    assert [where(kind.conn, k)[::2] for k in (reason, written_off, deductible)] == [("gap", 9000)] * 3
    assert where(kind.conn, copy) is None
    r = a["rows"]["never_answered"]
    assert (r["gap_n"], r["copy_n"], r["copy_cents"]) == (3, 1, 15000)


def test_NA6_guard_a_claim_whose_answer_with_nothing_paid_an_835_shows_is_the_answered_service(kind):
    """Blue Cross denied the visit on claim ZZ00T0368C001 in an 835 (CO-50, nothing paid), and EMA posted that denial: G8
    skips the open claim 369 (its 835 test reads the patient, date and code), and the denial rule counts the denied money.
    369 stays a copy, counted apart, so the service's money is counted once, never also a gap of money no payer answered."""
    c = kind.conn
    usual(c, payer="BLUE CROSS TEST", payer_id="BC001", start=5270)
    answered_unpaid(c, 368, 95, noncontractual=15000, balance=0)
    remit(c, "2026-03-28", "ZZ00T0368C001", [("99213", 150, 0, [("CO", "50", 150)], "2026-03-02")], payer="BLUE CROSS TEST",
          payer_id="BC001")
    copy = visit(c, 369, 95)
    kind.reopen()
    a = audit(kind.conn, "2026-06-10")
    assert where(kind.conn, copy) is None
    r = a["rows"]["never_answered"]
    assert (r["gap_n"], r["copy_n"], r["copy_cents"]) == (0, 1, 15000)


def test_NA6_a_payment_ema_shows_taken_back_on_the_other_claim_leaves_its_copy_a_line(kind):
    """EMA shows Blue Cross paid the visit $80 on claim 373 and took it back: nothing paid now, while the allowed amount and
    the write-down EMA posted with the payment still stand, and no 835 is on file. G8 lists the open claim 374 (nothing paid
    on another claim: it may be the claim sent again after the takeback), and the audit's takeback rule reads the 835s only,
    so 374 stays a gap of $90, never counted apart as a copy of a payment that no longer stands. Beside a payment that
    stands (375 paid $80), the open claim 376 is the copy."""
    c = kind.conn
    usual(c, payer="BLUE CROSS TEST", payer_id="BC001", start=5280)
    answered_unpaid(c, 373, 96, ins_answer_rows=2, allowed=8000, contractual=7000, balance=8000, status_class="pending")
    rebill = visit(c, 374, 96)
    visit(c, 375, 97, answered=True)
    copy = visit(c, 376, 97)
    kind.reopen()
    a = audit(kind.conn, "2026-06-10")
    assert where(kind.conn, rebill)[::2] == ("gap", 9000)
    assert where(kind.conn, copy) is None
    r = a["rows"]["never_answered"]
    assert (r["gap_n"], r["copy_n"], r["copy_cents"]) == (1, 1, 15000)


@pytest.mark.parametrize("case, copy", [
    ("denied_then_voided", False),              # the practice's void went out after the denial
    ("the_payers_answer_to_the_void", False),   # the $0 answer on file is the payer's answer to the void
    ("paid_voided_and_taken_back", False),      # the payment came back out: nothing of the claim stands
    ("denied", True),                           # the denial stands: its line is the money, and this claim its copy
    ("denied_voided_and_sent_again", True),     # the first claim went out again after the void: it stands
    ("paid_and_voided", True),                  # the payment still stands: the service is paid
], ids=["denied_then_voided", "the_payers_answer_to_the_void", "paid_voided_and_taken_back", "denied",
        "denied_voided_and_sent_again", "paid_and_voided"])
def test_NA6_a_claim_sent_in_place_of_one_the_practice_withdrew_is_never_its_copy(kind, case, copy):
    """NA6 beside DN9 and TB12: Blue Cross answered the visit on claim ZZ00T0381C001 in an 835 (a CO-16 denial, or $80), and
    the same visit is on EMA claim 382 of the same patient, never answered. Where the practice voided 381 since, and nothing
    Blue Cross paid stands on it, the denial (or the takeback) is counted apart as withdrawn, so 382, sent in its place, is
    the service's money: a gap of the usual $90 (before the two rules met, a copy of the withdrawn claim, counted apart too:
    the money was in no row). Where the answer or its payment stands, 382 stays the copy, counted once."""
    c = kind.conn
    bc = dict(payer="BLUE CROSS TEST", payer_id="BC001")
    usual(c, start=5284, **bc)
    first, again = visit(c, 381, 110), visit(c, 382, 110)
    if case.startswith("paid"):
        remit(c, "2026-03-28", "ZZ00T0381C001", [("99213", 150, 80, [("CO", "45", 70)], "2026-03-02")], **bc)
    else:
        lk = remit(c, "2026-03-28", "ZZ00T0381C001", [("99213", 150, 0, [("CO", "16", 150)], "2026-03-02")], **bc)[0]
    if case == "the_payers_answer_to_the_void":
        c.execute("UPDATE claims SET claim_frequency_code = '8' WHERE claim_key = (SELECT claim_key FROM lines WHERE line_key = ?)", (lk,))
    elif case != "denied":
        sent(c, "ZZ00T0381C001", "2026-04-02", payer="BLUE CROSS TEST", freq="8")
    if case == "denied_voided_and_sent_again":
        sent(c, "ZZ00T0381C001", "2026-04-06", payer="BLUE CROSS TEST", freq="1")
    if case == "paid_voided_and_taken_back":
        remit(c, "2026-04-20", "ZZ00T0381C001", [("99213", -150, -80, [("CO", "45", -70)], "2026-03-02")], status="22", **bc)
    c.commit()
    kind.reopen()
    a = audit(kind.conn, "2026-06-10")
    r = a["rows"]["never_answered"]
    assert (r["gap_n"], r["gap_cents"], r["copy_n"], r["copy_cents"]) == ((0, 0, 1, 15000) if copy else (1, 9000, 0, 0))
    assert (where(kind.conn, again) or (None,))[0] == (None if copy else "gap")
    apart = a["rows"]["takebacks" if case == "paid_voided_and_taken_back" else "denials"]
    assert (apart["withdrawn_n"], apart["gap_n"]) == {"denied": (0, 1), "denied_voided_and_sent_again": (0, 1),
                                                      "paid_and_voided": (0, 0)}.get(case, (1, 0)), (first, apart)


def paid_on(c, link: int, group: str, cents: int, check: str) -> None:
    """A payment EMA posted on claim `link`'s 99213 of Mar 2, 2026 by a payer of `group` (its payments' table, as EMA's
    ledger writes it)."""
    c.execute("""INSERT INTO ema_line_payments (link, svc, cpt, check_no, posted, payer, payer_group, role, ins_paid, rows, in_835)
                 VALUES (?, '2026-03-02', '99213', ?, '2026-04-20', ?, ?, 'primary', ?, 1, 0)""",
              (link, check, group.upper(), group, cents))
    c.commit()


def test_NA6_the_other_claim_is_the_answered_service_where_its_own_payer_paid_it_or_ema_shows_it_settled(kind):
    """The other claim is the answered service where a payment of its own payer group stands on it, as G8 reads a service
    paid on another of EMA's claims (who paid, not what EMA's line holds), or where EMA shows it settled (nothing open, the
    write-down posted, money paid on it by any payer or the patient), as detection's answered rule reads a settled line.
    Blue Cross claim 385 holds $20 that Testcare, its second payer, paid: Blue Cross paid nothing, so the open claim 386 is
    a gap of $90, as G8 lists it (before: a copy). Beside claim 387, which Blue Cross paid $80 and Testcare $20, the open
    claim 388 is a copy. So is 390 beside 389, which the patient's deductible payment settled (nothing paid by insurance:
    before, a gap no rule lists), and 392 beside 391, which Testcare settled. Claim 393 holds a non-contractual write-off
    as well: not settled, so 394 stays a gap. Where EMA names no payer group for the claims (Unknown), no payment is
    shown to be the claim's own payer's, as G8 reads it: 396, beside 395 paid $80, stays a gap."""
    c = kind.conn
    usual(c, payer="BLUE CROSS TEST", payer_id="BC001", start=5290)
    answered_unpaid(c, 385, 98, ins_paid=2000, balance=13000, ins_answer_rows=2, status_class="pending")
    paid_on(c, 385, "Testcare Health", 2000, "880000385")
    second = visit(c, 386, 98)
    answered_unpaid(c, 387, 99, ins_paid=10000, contractual=5000, balance=0, ins_answer_rows=2, status_class="paid")
    paid_on(c, 387, "Anthem / BCBS", 8000, "880000387")
    paid_on(c, 387, "Testcare Health", 2000, "880000388")
    both = visit(c, 388, 99)
    answered_unpaid(c, 389, 100, allowed=8000, contractual=7000, pat_paid_joined=8000, balance=0, status_class="paid")
    patient = visit(c, 390, 100)
    answered_unpaid(c, 391, 101, ins_paid=8000, contractual=7000, balance=0, ins_answer_rows=2, status_class="paid")
    paid_on(c, 391, "Testcare Health", 8000, "880000391")
    by_second = visit(c, 392, 101)
    answered_unpaid(c, 393, 102, allowed=8000, contractual=7000, noncontractual=3000, pat_paid_joined=5000, balance=0,
                    status_class="paid")
    written_off = visit(c, 394, 102)
    unknown = dict(BCT, payer_group="Unknown")
    answered_unpaid(c, 395, 103, ins_paid=8000, balance=7000, ins_answer_rows=2, status_class="pending", payer_group="Unknown")
    paid_on(c, 395, "Unknown", 8000, "880000395")
    no_group = visit(c, 396, 103, payer=unknown)
    kind.reopen()
    a = audit(kind.conn, "2026-06-10")
    assert [where(kind.conn, k)[::2] for k in (second, written_off)] == [("gap", 9000)] * 2
    assert where(kind.conn, no_group)[0] == "gap"
    assert [where(kind.conn, k) for k in (both, patient, by_second)] == [None] * 3
    r = a["rows"]["never_answered"]
    assert (r["gap_n"], r["copy_n"], r["copy_cents"]) == (3, 3, 45000)


# ============================================================================== NA10: an 835 line dated by its period
def period_remit(c, n: int, svc: str, *, end: str | None = None, statement: tuple | None = None, period: bool = True) -> str:
    """Blue Cross's 835 of Mar 28, 2026 for claim ZZ00T<n>C001: one 99213 line, $150, paid $80 (CO-45 $70), with no date of
    service of its own: dated by its service period (svc to end), or by its claim's statement only (period False)."""
    lk = remit(c, "2026-03-28", f"ZZ00T{n:04d}C001", [("99213", 150, 80, [("CO", "45", 70)], svc)], payer="BLUE CROSS TEST",
               payer_id="BC001")[0]
    c.execute("UPDATE lines SET service_date = NULL, service_period_start = ?, service_period_end = ? WHERE line_key = ?",
              (svc if period else None, (end or svc) if period else None, lk))
    st = statement or (svc, end or svc)
    c.execute("UPDATE claims SET statement_from = ?, statement_to = ? WHERE claim_key = (SELECT claim_key FROM lines WHERE line_key = ?)",
              (st[0], st[1], lk))
    c.commit()
    return lk


def kinds_of(c, key: str) -> set:
    """The categories of the newest audit's lines on a key, in any list."""
    return {g["category"] for lst in ("gap", "listed", "held", "unseen", "past_window") for g in gaps(c, lst=lst) if g["key"] == key}


def test_NA10_an_835_line_dated_by_its_service_period_answers_its_ema_line(kind):
    """The 835 line has no date of service of its own, only a one-day service period (Mar 2, 2026): detection dates it by
    that day, and so does the audit, so the line answers EMA's claim and is never a claim no payer answered. A line dated
    only by its claim's one-day statement is answered the same way. Before: both were gaps of money never answered."""
    c = kind.conn
    usual(c, payer="BLUE CROSS TEST", payer_id="BC001", start=5300)
    ema_line(c, 314, svc="2026-03-02", bill="ZZ00T0314", first_charge_posted="2026-03-03", **BCT)
    period_remit(c, 314, "2026-03-02")
    ema_line(c, 315, svc="2026-03-02", bill="ZZ00T0315", first_charge_posted="2026-03-03", **BCT)
    period_remit(c, 315, "2026-03-02", period=False)
    kind.reopen()
    audit(kind.conn, "2026-06-10")
    assert "unanswered_in_filing_limit" not in kinds_of(kind.conn, "ZZ00T0314|2026-03-02|99213")
    assert "unanswered_in_filing_limit" not in kinds_of(kind.conn, "ZZ00T0315|2026-03-02|99213")


def test_NA10_a_period_dated_payment_ema_never_posted_is_money_to_post(kind):
    """Inside the span EMA's Production report covers (its postings from Mar 10 to May 20, 2026), the period-dated 835 line
    EMA never posted is money to post ($80), on its own day. Before: the payment was on no line of that kind, and the
    service was a gap of money never answered instead."""
    c = kind.conn
    usual(c, payer="BLUE CROSS TEST", payer_id="BC001", start=5310)
    ema_check(c, "CHK-0", "2026-03-10", "2026-03-10")
    ema_check(c, "CHK-X", "2026-03-10", "2026-05-20")
    ema_line(c, 316, svc="2026-03-02", bill="ZZ00T0316", first_charge_posted="2026-03-03", **BCT)
    period_remit(c, 316, "2026-03-02")
    kind.reopen()
    audit(kind.conn, "2026-06-10")
    got = [(g["category"], g["cents"]) for lst in ("gap", "listed") for g in gaps(kind.conn, lst=lst)
           if g["key"] == "ZZ00T0316|2026-03-02|99213"]
    assert got == [("era_payment_not_posted", 8000)], got


def test_NA10_guard_a_period_of_several_days_stays_undated_as_in_detection(kind):
    """A service period of Mar 2 to Mar 4, 2026 on a claim of the same days names no one day: detection leaves the line
    undated, and so does the audit, so EMA's line of Mar 2 is still a claim no payer answered."""
    c = kind.conn
    usual(c, payer="BLUE CROSS TEST", payer_id="BC001", start=5320)
    ema_line(c, 317, svc="2026-03-02", bill="ZZ00T0317", first_charge_posted="2026-03-03", **BCT)
    period_remit(c, 317, "2026-03-02", end="2026-03-04")
    kind.reopen()
    audit(kind.conn, "2026-06-10")
    assert where(kind.conn, "ZZ00T0317|2026-03-02|99213")[0] == "gap"


def test_NA10_a_period_dated_payment_that_names_no_claim_is_money_to_post_on_its_own_day(kind):
    """A payment line whose claim carries no claim id cannot be compared with EMA's lines: what a check EMA never posted paid
    it is money to post as it is, keyed by its own day, the one-day service period of Mar 2, 2026 (before: its payment was
    on no line at all)."""
    c = kind.conn
    usual(c, payer="BLUE CROSS TEST", payer_id="BC001", start=5330)
    ema_check(c, "CHK-0", "2026-03-10", "2026-03-10")
    ema_check(c, "CHK-X", "2026-03-10", "2026-05-20")
    lk = period_remit(c, 318, "2026-03-02")
    c.execute("UPDATE lines SET patient_control_number = NULL WHERE line_key = ?", (lk,))
    c.execute("UPDATE claims SET patient_control_number = NULL WHERE claim_key = (SELECT claim_key FROM lines WHERE line_key = ?)",
              (lk,))
    c.commit()
    kind.reopen()
    audit(kind.conn, "2026-06-10")
    got = [(g["key"], g["cents"]) for lst in ("gap", "listed") for g in gaps(kind.conn, lst=lst)
           if g["category"] == "era_payment_not_posted" and g["key"].endswith("|99213") and not g["key"].startswith("ZZ00T")]
    assert got == [("|2026-03-02|99213", 8000)], got


# ============================================================================== NA1c: a G2211 beside a visit with modifier 25
@pytest.mark.parametrize("mods,visit_payer,visit_bill,g2211_day,gap", [
    ('["25"]', None, "ZZ00T0341", "2026-03-02", False),
    ('["59"]', None, "ZZ00T0341", "2026-03-02", True),
    (None, None, "ZZ00T0341", "2026-03-02", True),
    ('["25"]', ("OTHERPLAN HEALTH", "OP001"), "ZZ00T0341", "2026-03-02", True),
    ('["25"]', None, "ZZ00T0341", "2026-03-03", True),
    ('["25"]', None, "ZZ00T0342", "2026-03-02", True)])
def test_NA1c_a_g2211_never_answered_beside_a_visit_billed_with_modifier_25_is_no_money(kind, mods, visit_payer, visit_bill,
                                                                                        g2211_day, gap):
    """Blue Cross answered claim ZZ00T0341C001's visit (99214 of Mar 2, 2026, paid $90) and never answered its G2211, which
    EMA leaves open at $40. G2211 is never paid beside a visit billed with modifier 25 (MLN Matters MM13473), as the denial
    and write-off rules read it: with the visit billed 99214-25 the G2211 is no money, never a gap of money no payer
    answered (before: a gap of $16, its usual payment). Beside a visit billed with another modifier or none, a visit with
    25 another payer answered, a G2211 of another day, or another patient's visit with 25 that day (bill ZZ00T0342), it
    stays a gap. The claim's biopsy (11102) no payer answered stays a gap whatever the visit's modifier."""
    c = kind.conn
    usual(c, "G2211", payer="BLUE CROSS TEST", payer_id="BC001", paid=16, charge=40, start=5400)
    usual(c, "11102", payer="BLUE CROSS TEST", payer_id="BC001", start=5410)
    name, pid = visit_payer or ("BLUE CROSS TEST", "BC001")
    remit(c, "2026-03-28", visit_bill + "C001", [("99214", 180, 90, [("CO", "45", 90)], "2026-03-02", {"mods": mods})],
          payer=name, payer_id=pid)
    ema_line(c, 341, svc="2026-03-02", cpt="99214", bill=visit_bill, charges=18000, ins_charges=18000, ins_paid=9000,
             contractual=9000, balance=0, ins_answer_rows=1, first_charge_posted="2026-03-04", **BCT)
    link = 341 if visit_bill == "ZZ00T0341" else 343      # the G2211 and the biopsy on the visit's own EMA claim
    ema_line(c, link, svc=g2211_day, cpt="G2211", bill="ZZ00T0341", charges=4000, ins_charges=4000, balance=4000,
             first_charge_posted="2026-03-04", **BCT)
    ema_line(c, link, svc="2026-03-02", cpt="11102", bill="ZZ00T0341", first_charge_posted="2026-03-04", **BCT)
    kind.reopen()
    audit(kind.conn, "2026-06-10")
    got = [(g["category"], g["cents"]) for g in gaps(kind.conn) if g["key"] == f"ZZ00T0341|{g2211_day}|G2211"]
    assert got == ([("unanswered_in_filing_limit", 1600)] if gap else []), got
    assert gap or where(kind.conn, f"ZZ00T0341|{g2211_day}|G2211") is None     # no money: on no list, past its window or not
    assert [(g["category"], g["cents"]) for g in gaps(kind.conn) if g["key"] == "ZZ00T0341|2026-03-02|11102"] == [
        ("unanswered_in_filing_limit", 9000)]


# ============================================================================== detection and the audit side by side
# The reproductions of plans/progress/money-gaps/scenarios/unanswered_scenarios.py, turned into tests of the fixed behaviour:
# each world runs the real detection (Detector.run: every item, its state and its date come from the code), then the weekly
# self-audit, on the server's file store, the serverless compact store and that store's image saved after detection and
# opened again for the audit (the serverless host's next invocation). The audit and detection must agree on the same money.
D = dt.date
P = F.PAYERS
CAT = "unanswered_in_filing_limit"
CLAIM_SIGNALS = ("NO_ANSWER", "REJECTED_PRE_PAYER", "NOT_SENT")
_RUN = itertools.count(1)


class World:
    """One invented world: a store of one kind, EMA's posting ledger and a folder for the report files."""

    def __init__(self, kind: str, tmp_path):
        self.kind, self.d = kind, tmp_path
        self.s = Store(str(tmp_path / "s.sqlite")) if kind == "file" else Store(":memory:", compact=True)
        er.ensure_schema(self.s.conn)
        self.s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", ("ab" * 32,))
        self.s.conn.commit()
        self.lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))

    def load(self, rows, ar=None):
        wiring.load(self.s, self.lg, self.d, rows, ar)

    def run(self, today: str) -> None:
        det = Detector(self.s, run_id=f"r{next(_RUN)}", today=today)
        det.run()
        assert det.ema_errors == [], det.ema_errors
        if self.kind == "image":
            data = self.s.to_bytes()
            self.s.close()
            self.s = Store.from_bytes(data)
            ensure_schema(self.s.conn)

    def close(self):
        self.lg.close()
        self.s.close()


@pytest.fixture(params=["file", "compact", "image"])
def w(request, tmp_path, monkeypatch):
    if request.param == "image" and not CAN_SERIALIZE:
        pytest.skip("this SQLite build cannot serialize a store image")
    monkeypatch.setenv("REMITWATCH_EMA_STRICT", "1")
    for k in ("REMITWATCH_EMA_CLAIM_URL", "REMITWATCH_EMA_REPORT_KEEP", "REMITWATCH_EMA_CLOSES", "VERCEL_ENV", "ANTHROPIC_BASE_URL"):
        monkeypatch.delenv(k, raising=False)
    ec._LAST_POST.clear()
    x = World(request.param, tmp_path)
    yield x
    x.close()


def observe(w: World, today: str) -> dict:
    """The weekly self-audit run on the world, read back: its lines of every list with the item each names, the never-answered
    row's figures, the gaps' holdings, the items detection made (with the last day each is worked) and the waiting view."""
    a = sc.self_audit(w.s.conn, today=today, force=True)
    c = w.s.conn
    aid = c.execute("SELECT audit_id FROM selfcheck_audits ORDER BY today DESC, at DESC LIMIT 1").fetchone()[0]
    lines = [dict(zip(("list", "key", "category", "cents", "deadline", "finding_id", "signal", "work_state"), r)) for r in c.execute(
        """SELECT i.list, i.key, i.category, i.cents, i.deadline, i.finding_id, f.signal, f.work_state
           FROM selfcheck_audit_items i LEFT JOIN findings f ON f.finding_id = i.finding_id WHERE i.audit_id = ?""", (aid,))]
    items = [dict(zip(("finding_id", "signal", "pcn", "ema_link", "work_state", "deadline", "legal"), r)) for r in c.execute(
        """SELECT finding_id, signal, patient_control_number, ema_link, work_state, appeal_deadline, legal_deadline
           FROM findings WHERE COALESCE(stale, 0) = 0 ORDER BY finding_id""")]
    r = c.execute("SELECT value FROM meta WHERE key = 'feed:waiting_837'").fetchone()
    waiting = {x[0]: x for x in (json.loads(r[0]).get("claims") or [])} if r and r[0] else {}
    return {"lines": lines, "items": items, "row": a["rows"]["never_answered"], "holding": holding(a), "waiting": waiting}


def line(o: dict, key: str, category: str = CAT) -> dict | None:
    got = [x for x in o["lines"] if x["key"] == key and x["category"] == category]
    assert len(got) <= 1, got
    return got[0] if got else None


def claim_items(o: dict) -> list[dict]:
    return [it for it in o["items"] if it["signal"] in CLAIM_SIGNALS]


def last_day(it: dict) -> str:
    """The last day an item is worked: the later of its date and the payer's own last day (states.windows)."""
    return max(d for d in (it["deadline"], it["legal"]) if d)


def other_activity(posted_last, payer=P["bcbs"], base=900, n=4, svc=D(2026, 4, 1), cpt="99213", paid=80, patient=1):
    """Paid lines of other EMA claims of one payer, posted `posted_last`: Production's as_of and the group's newest posting."""
    rows = []
    for k in range(n):
        lk = F.link_no(base + k)
        rows.append(wiring.charge(lk, cpt=cpt, amount=150, patient=patient, svc=svc, posted=svc + dt.timedelta(days=2),
                                  payer=payer, primary=payer, status="Resolved/Paid"))
        rows.append(wiring.pay(lk, F.check_no(base), paid, cpt=cpt, patient=patient, svc=svc, posted=posted_last, payer=payer,
                               primary=payer, allowed=paid, status="Resolved/Paid"))
    return rows


def usual_835(s, code: str, paid: float, charge_: float, *, base: int, n: int = 4, payer: str = "BLUE CROSS TEST",
              svc: str = "2026-01-12", paid_on: str = "2026-02-05") -> None:
    """The payer's usual amount for a code in the audit's eyes: n paid one-unit 835 lines on bills of their own."""
    for i in range(n):
        wiring.remit(s, trace=F.check_no(base + i), paid_on=paid_on, payer=payer,
                     claims=[{"pcn": F.claim_id(base + i), "lines": [(svc, code, charge_, paid, [("CO", "45", charge_ - paid)])]}])


def one_claim(n: int, svc, posted, *, status="Payment Pending", ar=True, payer=None, **kw) -> tuple[list, list]:
    """EMA claim n: one 99213 $150 on `svc` charged on `posted`, and its A/R row (its claim id) unless ar is False: (rows, A/R
    rows) for one load (a later load's Production report would replace an earlier one's)."""
    lk = F.link_no(n)
    who = dict(payer=payer, primary=payer) if payer else {}
    rows = [wiring.charge(lk, cpt="99213", amount=150, svc=svc, posted=posted, status=status, **who)]
    return rows, ([F.ar_row(claim=F.claim_id(n), link=lk, status=status, current=150, aging=D(2026, 6, 1), svc=svc, **kw)] if ar else [])


def test_side_by_side_NA2_each_line_never_answered_ends_with_its_item(w, monkeypatch):
    """Four claims no payer answered, each past the last day detection's item for it is worked on Jun 25, 2026: Medicare's
    year from a service of Apr 1, 2025 (its item ends Apr 1, 2026); Blue Cross's 90 days from a service of Jan 5, 2026 for a
    claim first charged on Apr 20 (Apr 5); a claim EMA's A/R calls Rejected (REJECTED_PRE_PAYER, Apr 5); a payer whose limit
    is not known, charged after the shortest common limit (Jun 2, 2026). Each item has expired, and the audit counts each
    line past its window on that same day, never a gap. Before: each was a gap held as expired until 2026-08 to 2028-04."""
    every_limit_confirmed(monkeypatch)
    s = w.s
    med, small = P["medicare"], P["commercial"]
    usual_835(s, "99213", 80, 150, base=840, payer="MEDICARE TEST REGION", svc="2025-03-03", paid_on="2025-03-20")
    usual_835(s, "99213", 80, 150, base=850)
    usual_835(s, "99213", 80, 150, base=865, payer="TESTCARE HEALTH", svc="2025-05-05", paid_on="2025-05-20")
    rows, ar = [], []
    for got in (one_claim(302, D(2025, 4, 1), D(2025, 4, 3), ar=False, payer=med), one_claim(322, D(2026, 1, 5), D(2026, 4, 20), ar=False),
                one_claim(331, D(2026, 1, 5), D(2026, 1, 7), status="Rejected"),
                one_claim(332, D(2025, 6, 2), D(2025, 9, 15), ar=False, payer=small)):
        rows, ar = rows + got[0], ar + got[1]
    rows += other_activity(D(2026, 6, 20), payer=med, base=910) + other_activity(D(2026, 6, 20), base=920)
    rows += other_activity(D(2026, 6, 20), payer=small, base=1065)
    w.load(rows, ar)
    w.run("2026-06-25")
    o = observe(w, "2026-06-25")
    for key, n, signal, day in (("link:90000302|2025-04-01|99213", 302, "NO_ANSWER", "2026-04-01"),
                                ("link:90000322|2026-01-05|99213", 322, "NO_ANSWER", "2026-04-05"),
                                ("ZZ00T0331|2026-01-05|99213", 331, "REJECTED_PRE_PAYER", "2026-04-05"),
                                ("link:90000332|2025-06-02|99213", 332, "NO_ANSWER", "2026-06-02")):
        it = [x for x in claim_items(o) if x["ema_link"] == F.link_no(n)]
        assert [(x["signal"], x["work_state"], last_day(x)) for x in it] == [(signal, "expired", day)], (key, it)
        ln = line(o, key)
        assert (ln["list"], ln["deadline"], ln["cents"]) == ("past_window", day, 8000), ln
    assert o["row"]["gap_n"] == 0


def test_side_by_side_NA2_a_claim_charged_on_time_is_listed_to_the_last_day_its_item_is_worked(w):
    """Blue Cross claim 335 (service Jan 5, 2026), charged on time and never answered: on Jun 10, past its first-filing limit,
    G8 lists it, its date running the payer's appeal window past that limit. The audit's line is listed by that item, dated
    the last day the item is worked."""
    usual_835(w.s, "99213", 80, 150, base=980)
    rows, ar = one_claim(335, D(2026, 1, 5), D(2026, 1, 7))
    w.load(rows + other_activity(D(2026, 6, 1), base=1080), ar)
    w.run("2026-06-10")
    o = observe(w, "2026-06-10")
    ln = line(o, "ZZ00T0335|2026-01-05|99213")
    it = [x for x in claim_items(o) if x["finding_id"] == ln["finding_id"]]
    assert (ln["list"], ln["signal"]) == ("listed", "NO_ANSWER")
    assert ln["deadline"] == last_day(it[0]) == "2028-04-05" and it[0]["deadline"] == "2028-04-04"


@pytest.mark.parametrize("production_says,ar_says,signal,state,ends,want", [
    ("Rejected", "Payment Pending", "NO_ANSWER", "waiting", "2026-04-05", ("listed", "2028-04-05")),
    ("Payment Pending", "Rejected", "REJECTED_PRE_PAYER", "expired", "2026-04-05", ("past_window", "2026-04-05"))])
def test_side_by_side_NA2_a_line_is_dated_by_its_claims_newest_status_as_detection_routes_the_claim(
        w, production_says, ar_says, signal, state, ends, want, monkeypatch):
    """Blue Cross claim 337 (service Jan 5, 2026, charged Jan 7), never answered: Production's line gives one status and the
    A/R of the same day another. Detection routes the claim by its newest status, the A/R's on a tie (G8 and C3f read
    ema_checks.claim_statuses). Production 'Rejected' and the A/R 'Payment Pending': G8 lists the claim as one the payer has,
    and the audit's line, dated by its first charge to Apr 5, 2028, is listed by that item (before: past its window on Apr 5,
    2026, the money counted lost while its item was worked). The item waits for the payer until Jul 1: the A/R's word is the
    newer, so the claim EMA called Rejected went out by then (29 Dec 2026). Its own last day is the filing limit, Apr 5, 2026:
    EMA still called the claim Rejected on Jun 1, so no send had reached the payer in time, whatever day it was charged.
    Production 'Payment Pending' and the A/R 'Rejected': C3f lists the claim as one that never reached the payer, its item
    expired after the limit, and the line is past its window that day (before: a gap to 2028)."""
    every_limit_confirmed(monkeypatch)
    usual_835(w.s, "99213", 80, 150, base=1500)
    lk = F.link_no(337)
    rows = [wiring.charge(lk, cpt="99213", amount=150, svc=D(2026, 1, 5), posted=D(2026, 1, 7), status=production_says)]
    ar = [F.ar_row(claim=F.claim_id(337), link=lk, status=ar_says, current=150, aging=D(2026, 6, 1), svc=D(2026, 1, 5))]
    w.load(rows + other_activity(D(2026, 6, 1), base=1510), ar)
    w.run("2026-06-10")
    o = observe(w, "2026-06-10")
    it = [x for x in claim_items(o) if x["ema_link"] == lk or (x["pcn"] or "").startswith("ZZ00T0337")]
    assert [(x["signal"], x["work_state"], last_day(x)) for x in it] == [(signal, state, ends)], it
    ln = line(o, "ZZ00T0337|2026-01-05|99213")
    assert (ln["list"], ln["deadline"], ln["cents"]) == (want[0], want[1], 8000), ln
    assert ln["list"] == "past_window" or ln["finding_id"] == it[0]["finding_id"]


def _rejected_then_sent(w: World, second: str | None) -> int:
    """Anthem claim ZZ00T0395C001 (99213 $150, service Jan 5, 2026, charged Jan 6) went out on Jan 8. Production (as of Jan
    20) and the A/R (as of Jan 25) call it Rejected. Its replacement C002 (frequency 7) went out on `second` (or never), and
    no payer answered. A later Production holds only other claims. Returns EMA's claim number."""
    from tests.test_837_sends import clm837, send
    s, lk = w.s, F.link_no(395)
    usual_835(s, "99213", 80, 150, base=870)
    send(s, w.d, [clm837(F.claim_id(395), [("99213", "150.00", "20260105")], who=F.x12_name(0))], "20260108")
    if second:
        send(s, w.d, [clm837(F.claim_id(395, sub=2), [("99213", "150.00", "20260105")], freq="7", who=F.x12_name(0))], second)
    wiring.remit(s, trace=F.check_no(975), paid_on="2026-06-01",
                 claims=[{"pcn": F.claim_id(975), "lines": [("2026-05-01", "99213", 150, 80, [("CO", "45", 70)])]}])
    rows = [wiring.charge(lk, cpt="99213", amount=150, svc=D(2026, 1, 5), posted=D(2026, 1, 6), payer="Anthem", primary="Anthem",
                          status="Rejected")]
    rows += other_activity(D(2026, 1, 20), base=1540, svc=D(2025, 12, 1))
    ar = [F.ar_row(claim=F.claim_id(395), link=lk, status="Rejected", current=150, aging=D(2026, 1, 25), svc=D(2026, 1, 5),
                   primary="Anthem")]
    w.load(rows, ar)
    w.load(other_activity(D(2026, 6, 1), base=1550))
    got = ec.claim_statuses(s.conn, links=[lk])[lk]
    assert (got["class"], got["as_of"][:10]) == ("rejected", "2026-01-25"), got
    return lk


@pytest.mark.parametrize("second,signal,state,want", [
    ("20260201", "NO_ANSWER", "cant_check", ("listed", "2028-04-05")),
    (None, "REJECTED_PRE_PAYER", "expired", ("past_window", "2026-04-05"))])
def test_side_by_side_NA2_a_rejection_older_than_the_claims_newest_send_does_not_date_its_line(w, second, signal, state, want, monkeypatch):
    """The claim EMA called Rejected in January (_rejected_then_sent). Detection reads a claim's status only where it is
    newer than the claim's newest send (P2): sent again on Feb 1, after the rejection, P2 lists C002 as never answered, its
    date running the appeal window past the limit, and the audit's line is listed by that item to Apr 5, 2028 (before: past
    its window on Apr 5, 2026, the money counted lost while its item was worked). With no send after the rejection, C3f's
    item for the rejected claim ended with the limit, and the line is past its window that day."""
    every_limit_confirmed(monkeypatch)
    lk = _rejected_then_sent(w, second)
    w.run("2026-06-10")
    o = observe(w, "2026-06-10")
    it = [x for x in claim_items(o) if x["ema_link"] == lk or (x["pcn"] or "").startswith("ZZ00T0395")]
    assert [(x["signal"], x["work_state"], last_day(x)) for x in it] == [(signal, state, want[1])], it
    ln = line(o, "ZZ00T0395|2026-01-05|99213")
    assert (ln["list"], ln["deadline"], ln["cents"]) == (want[0], want[1], 8000), ln
    assert ln["list"] == "past_window" or ln["finding_id"] == it[0]["finding_id"]


def test_side_by_side_NA2_a_claim_sent_again_after_its_rejection_waits_with_detection(w):
    """The claim EMA called Rejected in January, sent again on May 28 (_rejected_then_sent): P2 holds the claim sent again
    on its waiting view, due Jun 27. On Jun 10 the audit counts the line apart as not yet due: no item and no gap (before:
    past its window on Apr 5, 2026)."""
    _rejected_then_sent(w, "20260528")
    w.run("2026-06-10")
    o = observe(w, "2026-06-10")
    assert o["waiting"][F.claim_id(395, sub=2)][2:4] == ["2026-05-28", "2026-06-27"]
    assert claim_items(o) == [] and line(o, "ZZ00T0395|2026-01-05|99213") is None
    assert (o["row"]["gap_n"], o["row"]["waiting_n"], o["row"]["waiting_cents"]) == (0, 1, 8000)


@pytest.mark.parametrize("ar_as_of,signal,state,want", [
    (D(2026, 1, 25), "NO_ANSWER", "cant_check", ("listed", "2028-04-05")),
    (D(2026, 6, 5), "NOT_SENT", "expired", ("past_window", "2026-04-05"))])
def test_side_by_side_NA2_a_not_sent_status_after_the_837_send_dates_its_line_as_detection_lists_the_claim(
        w, ar_as_of, signal, state, want, monkeypatch):
    """Anthem claim ZZ00T0397C001 (99213 $150, service Jan 5, 2026, charged Jan 6) went out on Jan 8, and only the 837s show
    it (EMA's weekly exports do not list it). Production (as of Jan 20) and the A/R (as of `ar_as_of`) call it Batched for
    Printing, a day after that send; no later send and no answer. A later Production holds only other claims. The 837 pass
    hands the claim to EMA's own check (C3b), which lists a status at most 14 days old. The A/R of Jan 25 is too old on
    Jun 10: C3b leaves it, and detection lists it as the 837 pass does, never answered, its date running the appeal window
    past the limit; the audit's line is listed by that item to Apr 5, 2028 (before: past its window on Apr 5, 2026, the
    money counted lost while a biller worked it). With the A/R of Jun 5, C3b lists it as never sent, dated by the limit,
    and the line is past its window that day."""
    every_limit_confirmed(monkeypatch)
    from tests.test_837_sends import clm837, send
    s, lk = w.s, F.link_no(397)
    usual_835(s, "99213", 80, 150, base=880)
    send(s, w.d, [clm837(F.claim_id(397), [("99213", "150.00", "20260105")], who=F.x12_name(0))], "20260108")
    wiring.remit(s, trace=F.check_no(977), paid_on="2026-06-01",
                 claims=[{"pcn": F.claim_id(977), "lines": [("2026-05-01", "99213", 150, 80, [("CO", "45", 70)])]}])
    rows = [wiring.charge(lk, cpt="99213", amount=150, svc=D(2026, 1, 5), posted=D(2026, 1, 6), payer="Anthem", primary="Anthem",
                          status="Batched for Printing")]
    rows += other_activity(D(2026, 1, 20), base=1640, svc=D(2025, 12, 1))
    ar = [F.ar_row(claim=F.claim_id(397), link=lk, status="Batched for Printing", current=150, aging=ar_as_of, svc=D(2026, 1, 5),
                   primary="Anthem")]
    w.load(rows, ar)
    w.load(other_activity(D(2026, 6, 1), base=1650))
    got = ec.claim_statuses(s.conn, links=[lk])[lk]
    assert (got["class"], got["as_of"][:10]) == ("not_sent", ar_as_of.isoformat()), got
    w.run("2026-06-10")
    o = observe(w, "2026-06-10")
    it = [x for x in claim_items(o) if x["ema_link"] == lk or (x["pcn"] or "").startswith("ZZ00T0397")]
    assert [(x["signal"], x["work_state"], last_day(x)) for x in it] == [(signal, state, want[1])], it
    ln = line(o, "ZZ00T0397|2026-01-05|99213")
    assert (ln["list"], ln["deadline"], ln["cents"]) == (want[0], want[1], 8000), ln
    assert ln["list"] == "past_window" or ln["finding_id"] == it[0]["finding_id"]
    assert o["row"]["gap_n"] == 0


@pytest.mark.parametrize("c2_submitted,c2_837,signal,state,want", [
    (None, None, "REJECTED_PRE_PAYER", "expired", ("past_window", "2026-04-05")),
    ("2026-03-10", None, "NO_ANSWER", "cant_check", ("listed", "2028-04-09")),
    (None, "20260312", "NO_ANSWER", "cant_check", ("listed", "2028-04-11"))])
def test_side_by_side_NA2_a_print_batch_of_a_newer_submission_beside_an_older_send_dates_the_line_as_their_path_does(
        w, c2_submitted, c2_837, signal, state, want, monkeypatch):
    """Anthem bill ZZ00T0398 (99213 $150, service Jan 5, 2026, charged Jan 6): C001 went out on Jan 8 (its 837, and the
    export of Jan 15 gives it that submission date and Payment Pending). C002, the bill made again, is in EMA's print batch
    in the export of Mar 15 (with the submission date `c2_submitted`, and an 837 of its own sent on `c2_837`). Production
    (as of Jan 20) and the A/R (as of Jan 25) call the claim Batched for Printing; no answer. The exports' path (P1) chases
    C002 and reads its print batch by its own sends. With none, it was never sent ("In EMA's print batch"), dated by the
    first-filing limit: on Jun 10 its item has expired and the line is past its window on Apr 5, 2026 (before: C001's send
    counted for C002, so the audit read the line as reached and counted a gap to 2028 that named the expired item). With a
    submission date or an 837 of its own, C002 went out: never answered, the line listed by that item."""
    every_limit_confirmed(monkeypatch)
    from tests.test_837_sends import clm837, send
    from tests.test_workable import ema
    s, lk = w.s, F.link_no(398)
    c1, c2 = F.claim_id(398), F.claim_id(398, sub=2)
    usual_835(s, "99213", 80, 150, base=900)
    send(s, w.d, [clm837(c1, [("99213", "150.00", "20260105")], who=F.x12_name(0))], "20260108")
    if c2_837:
        send(s, w.d, [clm837(c2, [("99213", "150.00", "20260105")], freq="7", who=F.x12_name(0))], c2_837)
    wiring.remit(s, trace=F.check_no(978), paid_on="2026-06-01",
                 claims=[{"pcn": F.claim_id(978), "lines": [("2026-05-01", "99213", 150, 80, [("CO", "45", 70)])]}])
    c = s.conn
    ema(c, c1, cpt="99213", service_date="2026-01-05", bill_created="2026-01-06", charges_cents=15000, source_sha256="charges-0115")
    ema(c, c1, family="claim_status", claim_status="Payment Pending", claim_submission_date="2026-01-08", service_date="2026-01-05",
        cpt="99213", source_sha256="status-0115")
    ema(c, c2, cpt="99213", service_date="2026-01-05", bill_created="2026-01-06", charges_cents=15000, source_sha256="charges-0315")
    ema(c, c2, family="claim_status", claim_status="Batched for Printing", claim_submission_date=c2_submitted,
        service_date="2026-01-05", cpt="99213", source_sha256="status-0315")
    for name, sha, fam, made in (("Claim & Claim Status 01-15.xlsx", "status-0115", "claim_status", "2026-01-15"),
                                 ("Encounter & Charge Lines 01-15.xlsx", "charges-0115", "charge_lines", "2026-01-15"),
                                 ("Claim & Claim Status 03-15.xlsx", "status-0315", "claim_status", "2026-03-15"),
                                 ("Encounter & Charge Lines 03-15.xlsx", "charges-0315", "charge_lines", "2026-03-15")):
        c.execute("INSERT INTO ema_sources (source_name, sha256, family, created_at, rows, recorded_at) VALUES (?,?,?,?,?,?)",
                  (name, sha, fam, made + "T08:00:00", 1, made + "T09:00:00"))
    c.commit()
    rows = [wiring.charge(lk, cpt="99213", amount=150, svc=D(2026, 1, 5), posted=D(2026, 1, 6), payer="Anthem", primary="Anthem",
                          status="Batched for Printing")]
    rows += other_activity(D(2026, 1, 20), base=1720, svc=D(2025, 12, 1))
    ar = [F.ar_row(claim=c2, link=lk, status="Batched for Printing", current=150, aging=D(2026, 1, 25), svc=D(2026, 1, 5),
                   primary="Anthem")]
    w.load(rows, ar)
    w.load(other_activity(D(2026, 6, 1), base=1730))
    w.run("2026-06-10")
    o = observe(w, "2026-06-10")
    it = [x for x in claim_items(o) if x["ema_link"] == lk or (x["pcn"] or "").startswith("ZZ00T0398")]
    assert [(x["signal"], x["work_state"], last_day(x), x["pcn"]) for x in it] == [(signal, state, want[1], c2)], it
    ln = line(o, "ZZ00T0398|2026-01-05|99213")
    assert (ln["list"], ln["deadline"], ln["cents"]) == (want[0], want[1], 8000), ln
    assert ln["list"] == "past_window" or ln["finding_id"] == it[0]["finding_id"]
    assert o["row"]["gap_n"] == 0


@pytest.mark.parametrize("export_says", [None, "Payment Pending"])
def test_side_by_side_NA2_a_rejection_older_than_the_claims_own_submission_date_in_the_exports_stays_on_the_table(
        w, export_says):
    """Anthem claim ZZ00T0394C001 (99213 $150, service Jan 5, 2026, charged Jan 6) went out on Jan 8 (its 837). Production
    (as of Jan 20) and the A/R (as of Jan 25) call it Rejected. EMA's charge export of Feb 5 gives the claim a submission
    date of Feb 1, after that rejection, with the status `export_says`; no Claim & Claim Status export, and no answer. The
    claim went out again on Feb 1, inside its limit, so the payer has it: the audit counts the line as money never
    answered to Apr 5, 2028, and never past its window on Apr 5, 2026.
    With Payment Pending, detection agrees: the exports' path (P1) lists NO_ANSWER and the line is listed by it. With no
    status word, P1's report check finds no export status to compare (NEW-4): it reads the A/R's Rejected of Jan 25 as
    newer than the export of Feb 5 and lists the claim rejected before the payer, dated by the limit, so on Jun 10 its item
    has expired. The audit then counts a gap of $80 to 2028 that names that expired item: the money stays loud. Dating the
    line by the limit would hide money the payer still owes. The lasting fix is in P1's report check (a report status no
    newer than the claim's own submission date is a claim sent again since), and once it is made the line is listed."""
    from tests.test_837_sends import clm837, send
    from tests.test_workable import ema
    s, lk = w.s, F.link_no(394)
    cid = F.claim_id(394)
    usual_835(s, "99213", 80, 150, base=910)
    send(s, w.d, [clm837(cid, [("99213", "150.00", "20260105")], who=F.x12_name(0))], "20260108")
    wiring.remit(s, trace=F.check_no(974), paid_on="2026-06-01",
                 claims=[{"pcn": F.claim_id(974), "lines": [("2026-05-01", "99213", 150, 80, [("CO", "45", 70)])]}])
    c = s.conn
    ema(c, cid, cpt="99213", service_date="2026-01-05", bill_created="2026-01-06", charges_cents=15000,
        claim_submission_date="2026-02-01", claim_status=export_says, source_sha256="charges-0205")
    c.execute("INSERT INTO ema_sources (source_name, sha256, family, created_at, rows, recorded_at) VALUES (?,?,?,?,?,?)",
              ("Encounter & Charge Lines 02-05.xlsx", "charges-0205", "charge_lines", "2026-02-05T08:00:00", 1, "2026-02-05T09:00:00"))
    c.commit()
    rows = [wiring.charge(lk, cpt="99213", amount=150, svc=D(2026, 1, 5), posted=D(2026, 1, 6), payer="Anthem", primary="Anthem",
                          status="Rejected")]
    rows += other_activity(D(2026, 1, 20), base=1760, svc=D(2025, 12, 1))
    ar = [F.ar_row(claim=cid, link=lk, status="Rejected", current=150, aging=D(2026, 1, 25), svc=D(2026, 1, 5), primary="Anthem")]
    w.load(rows, ar)
    w.load(other_activity(D(2026, 6, 1), base=1770))
    got = ec.claim_statuses(s.conn, links=[lk])[lk]
    assert (got["class"], got["as_of"][:10]) == ("rejected", "2026-01-25"), got
    w.run("2026-06-10")
    o = observe(w, "2026-06-10")
    it = [x for x in claim_items(o) if x["ema_link"] == lk or (x["pcn"] or "").startswith("ZZ00T0394")]
    assert len(it) == 1, it
    ln = line(o, "ZZ00T0394|2026-01-05|99213")
    assert (ln["deadline"], ln["cents"], ln["finding_id"]) == ("2028-04-05", 8000, it[0]["finding_id"]), ln
    if export_says:
        assert (it[0]["signal"], it[0]["work_state"], ln["list"]) == ("NO_ANSWER", "cant_check", "listed"), (it, ln)
    else:
        # listed once P1's report check reads the claim's own submission date; a gap naming its item until then
        assert ln["list"] in ("gap", "listed"), ln
        assert ln["list"] == "listed" or it[0]["work_state"] == "expired", (it, ln)


@pytest.mark.parametrize("ar_as_of,signal", [(D(2026, 1, 25), "REJECTED_PRE_PAYER"), (D(2026, 6, 5), "NOT_SENT")])
def test_side_by_side_NA2_a_claim_of_the_exports_path_that_a_newer_report_calls_not_sent_keeps_the_limit(w, ar_as_of, signal, monkeypatch):
    """The other side of the 837 pass's rule above: Anthem claim ZZ00T0396C001 (99213 $150, service Jan 5, 2026, charged
    Jan 6) went out on Jan 8 (its 837, and the submission date EMA's weekly exports of Jan 10 give, calling it Payment
    Pending). Production and the A/R (as of `ar_as_of`, after that export) call it Batched for Printing; no answer. The
    exports' path (P1) hands it to EMA's own check (C3b): a status of Jun 5 is listed NOT_SENT, and one of Jan 25, too old
    for C3b, is listed never sent all the same (_left_unsent: in EMA's print batch). Either way its item is dated by the
    first-filing limit and has expired on Jun 10, and the audit's line is past its window on Apr 5, 2026, never a gap."""
    every_limit_confirmed(monkeypatch)
    from tests.test_837_sends import clm837, send
    from tests.test_workable import ema
    s, lk = w.s, F.link_no(396)
    cid = F.claim_id(396)
    usual_835(s, "99213", 80, 150, base=870)
    send(s, w.d, [clm837(cid, [("99213", "150.00", "20260105")], who=F.x12_name(0))], "20260108")
    wiring.remit(s, trace=F.check_no(976), paid_on="2026-06-01",
                 claims=[{"pcn": F.claim_id(976), "lines": [("2026-05-01", "99213", 150, 80, [("CO", "45", 70)])]}])
    c = s.conn
    ema(c, cid, cpt="99213", service_date="2026-01-05", bill_created="2026-01-06", charges_cents=15000, source_sha256="charges-0110")
    ema(c, cid, family="claim_status", claim_status="Payment Pending", claim_submission_date="2026-01-08", service_date="2026-01-05",
        source_sha256="status-0110")
    for name, sha, fam in (("Claim & Claim Status 01-10.xlsx", "status-0110", "claim_status"),
                           ("Encounter & Charge Lines 01-10.xlsx", "charges-0110", "charge_lines")):
        c.execute("INSERT INTO ema_sources (source_name, sha256, family, created_at, rows, recorded_at) VALUES (?,?,?,?,?,?)",
                  (name, sha, fam, "2026-01-10T08:00:00", 1, "2026-01-10T09:00:00"))
    c.commit()
    rows = [wiring.charge(lk, cpt="99213", amount=150, svc=D(2026, 1, 5), posted=D(2026, 1, 6), payer="Anthem", primary="Anthem",
                          status="Batched for Printing")]
    rows += other_activity(D(2026, 1, 20), base=1700, svc=D(2025, 12, 1))
    ar = [F.ar_row(claim=cid, link=lk, status="Batched for Printing", current=150, aging=ar_as_of, svc=D(2026, 1, 5),
                   primary="Anthem")]
    w.load(rows, ar)
    w.load(other_activity(D(2026, 6, 1), base=1710))
    w.run("2026-06-10")
    o = observe(w, "2026-06-10")
    it = [x for x in claim_items(o) if x["ema_link"] == lk or (x["pcn"] or "").startswith("ZZ00T0396")]
    assert [(x["signal"], x["work_state"], last_day(x)) for x in it] == [(signal, "expired", "2026-04-05")], it
    ln = line(o, "ZZ00T0396|2026-01-05|99213")
    assert (ln["list"], ln["deadline"], ln["cents"]) == ("past_window", "2026-04-05", 8000), ln
    assert o["row"]["gap_n"] == 0


@pytest.mark.parametrize("export_says,signal,state,want", [
    ("Rejected", "REJECTED_PRE_PAYER", "expired", ("past_window", "2026-04-05")),
    ("Submitted", "NO_ANSWER", "cant_check", ("listed", "2028-04-05"))])
def test_side_by_side_NA2_the_exports_own_status_after_their_submission_date_dates_the_line_as_their_path_does(
        w, export_says, signal, state, want, monkeypatch):
    """Anthem claim ZZ00T0399C001 (99213 $150, service Jan 5, 2026, charged Jan 6) went out on Jan 8 (its 837). Production
    (as of Jan 20) and the A/R (as of Jan 25) call it Rejected. EMA's weekly exports of Feb 5 list it with a submission date
    of Feb 1 and the status `export_says`; no later 837 and no answer. The exports' path (P1) chases the claim and reads the
    export's own status, the newest: Rejected (no 837 after that export) lists it rejected before the payer, dated by the
    limit, so on Jun 10 its item has expired and the line is past its window on Apr 5, 2026 (before: the A/R's Rejected was
    older than the submission date of Feb 1, so the audit read the claim as sent again and counted a gap to 2028 that no
    live item works). Submitted reached the payer: never answered, the line listed by that item to Apr 5, 2028."""
    every_limit_confirmed(monkeypatch)
    from tests.test_837_sends import clm837, send
    from tests.test_workable import ema
    s, lk = w.s, F.link_no(399)
    cid = F.claim_id(399)
    usual_835(s, "99213", 80, 150, base=890)
    send(s, w.d, [clm837(cid, [("99213", "150.00", "20260105")], who=F.x12_name(0))], "20260108")
    wiring.remit(s, trace=F.check_no(979), paid_on="2026-06-01",
                 claims=[{"pcn": F.claim_id(979), "lines": [("2026-05-01", "99213", 150, 80, [("CO", "45", 70)])]}])
    c = s.conn
    ema(c, cid, cpt="99213", service_date="2026-01-05", bill_created="2026-01-06", charges_cents=15000, source_sha256="charges-0205")
    ema(c, cid, family="claim_status", claim_status=export_says, claim_submission_date="2026-02-01", service_date="2026-01-05",
        source_sha256="status-0205")
    for name, sha, fam in (("Claim & Claim Status 02-05.xlsx", "status-0205", "claim_status"),
                           ("Encounter & Charge Lines 02-05.xlsx", "charges-0205", "charge_lines")):
        c.execute("INSERT INTO ema_sources (source_name, sha256, family, created_at, rows, recorded_at) VALUES (?,?,?,?,?,?)",
                  (name, sha, fam, "2026-02-05T08:00:00", 1, "2026-02-05T09:00:00"))
    c.commit()
    rows = [wiring.charge(lk, cpt="99213", amount=150, svc=D(2026, 1, 5), posted=D(2026, 1, 6), payer="Anthem", primary="Anthem",
                          status="Rejected")]
    rows += other_activity(D(2026, 1, 20), base=1680, svc=D(2025, 12, 1))
    ar = [F.ar_row(claim=cid, link=lk, status="Rejected", current=150, aging=D(2026, 1, 25), svc=D(2026, 1, 5), primary="Anthem")]
    w.load(rows, ar)
    w.load(other_activity(D(2026, 6, 1), base=1690))
    got = ec.claim_statuses(s.conn, links=[lk])[lk]
    assert (got["class"], got["as_of"][:10]) == ("rejected", "2026-01-25"), got
    w.run("2026-06-10")
    o = observe(w, "2026-06-10")
    it = [x for x in claim_items(o) if x["ema_link"] == lk or (x["pcn"] or "").startswith("ZZ00T0399")]
    assert [(x["signal"], x["work_state"], last_day(x)) for x in it] == [(signal, state, want[1])], it
    ln = line(o, "ZZ00T0399|2026-01-05|99213")
    assert (ln["list"], ln["deadline"], ln["cents"]) == (want[0], want[1], 8000), ln
    assert ln["list"] == "past_window" or ln["finding_id"] == it[0]["finding_id"]
    assert o["row"]["gap_n"] == 0


@pytest.mark.parametrize("production_says,ar_says", [("Resolved/Other", None), ("Resolved/Other", "Payment Pending"),
                                                     ("Resolved/Paid", None), ("Resolved/Paid", "Payment Pending")])
def test_side_by_side_NA2_a_claim_ema_calls_resolved_with_no_answer_is_listed_by_its_item(w, production_says, ar_says):
    """Blue Cross claim 398 (99213 $150, service Jan 5, 2026, charged Jan 7): Production calls it Resolved/Other (given up:
    no answer on file) or Resolved/Paid, with or without a newer A/R calling it Payment Pending, yet no payer answered it and
    its $150 is open. On Jun 10 G8 lists it as never answered, on Work now to Apr 5, 2028, and the audit's line is listed by
    that item for $80. Before: the audit dropped the line, so money a biller works was in no row of Money on the table.
    One given up that a newer A/R calls Payment Pending was opened and sent again: it waits for the payer until Jul 3."""
    usual_835(w.s, "99213", 80, 150, base=1660)
    lk = F.link_no(398)
    rows = [wiring.charge(lk, cpt="99213", amount=150, svc=D(2026, 1, 5), posted=D(2026, 1, 7), status=production_says)]
    ar = ([F.ar_row(claim=F.claim_id(398), link=lk, status=ar_says, current=150, aging=D(2026, 6, 3), svc=D(2026, 1, 5))]
          if ar_says else None)
    w.load(rows + other_activity(D(2026, 6, 1), base=1670), ar)
    w.run("2026-06-10")
    o = observe(w, "2026-06-10")
    it = [x for x in claim_items(o) if x["ema_link"] == lk or (x["pcn"] or "").startswith("ZZ00T0398")]
    state = "waiting" if (production_says, ar_says) == ("Resolved/Other", "Payment Pending") else "work_now"
    assert [(x["signal"], x["work_state"], last_day(x)) for x in it] == [("NO_ANSWER", state, "2028-04-05")], it
    ln = line(o, ("ZZ00T0398" if ar_says else f"link:{lk}") + "|2026-01-05|99213")
    assert ln and (ln["list"], ln["deadline"], ln["cents"], ln["finding_id"]) == ("listed", "2028-04-05", 8000, it[0]["finding_id"])
    assert o["row"]["gap_n"] == 0


def _sent_again(w: World, n: int, second: str | None, *, first: str = "20260108") -> None:
    """Anthem claim ZZ00T0<n>C001 (service Jan 5, 2026, charged Jan 6) sent on `first`, and its replacement C002 (frequency 7)
    sent on `second`; never answered. EMA's claim n; the A/R lists the newest claim id."""
    from tests.test_837_sends import clm837, send
    s = w.s
    lk = F.link_no(n)
    usual_835(s, "99213", 80, 150, base=860)
    send(s, w.d, [clm837(F.claim_id(n), [("99213", "150.00", "20260105")], who=F.x12_name(0))], first)
    if second:
        send(s, w.d, [clm837(F.claim_id(n, sub=2), [("99213", "150.00", "20260105")], freq="7", who=F.x12_name(0))], second)
    wiring.remit(s, trace=F.check_no(960), paid_on="2026-06-01",
                 claims=[{"pcn": F.claim_id(960), "lines": [("2026-05-01", "99213", 150, 80, [("CO", "45", 70)])]}])
    rows = [wiring.charge(lk, cpt="99213", amount=150, svc=D(2026, 1, 5), posted=D(2026, 1, 6), payer="Anthem", primary="Anthem",
                          status="Payment Pending")]
    rows += other_activity(D(2026, 6, 1), base=960)
    ar = [F.ar_row(claim=F.claim_id(n, sub=2 if second else 1), link=lk, status="Payment Pending", current=150,
                   aging=D(2026, 6, 1), svc=D(2026, 1, 5), primary="Anthem")]
    w.load(rows, ar)


def test_side_by_side_NA3_a_claim_sent_again_waits_with_detection(w):
    """Sent on Jan 8, 2026 and again on May 28: detection holds the resend on its waiting view, due Jun 27. On Jun 10 the
    audit counts the line apart as not yet due, with its dollars: no item, and no gap. Before: a gap with no item."""
    _sent_again(w, 307, "20260528")
    w.run("2026-06-10")
    o = observe(w, "2026-06-10")
    assert o["waiting"][F.claim_id(307, sub=2)][2:4] == ["2026-05-28", "2026-06-27"]
    assert claim_items(o) == [] and line(o, "ZZ00T0307|2026-01-05|99213") is None
    assert (o["row"]["gap_n"], o["row"]["waiting_n"], o["row"]["waiting_cents"]) == (0, 1, 8000)


def test_side_by_side_NA3_a_resend_whose_answer_is_overdue_is_listed_by_its_item(w):
    """Sent again on Apr 1, 2026 (due May 1): on Jun 10 detection lists the resend, and the audit's line is listed by it."""
    _sent_again(w, 307, "20260401")
    w.run("2026-06-10")
    o = observe(w, "2026-06-10")
    ln = line(o, "ZZ00T0307|2026-01-05|99213")
    assert (ln["list"], ln["signal"]) == ("listed", "NO_ANSWER")
    assert [x["pcn"] for x in claim_items(o) if x["finding_id"] == ln["finding_id"]] == [F.claim_id(307, sub=2)]


def test_side_by_side_NA3_a_claim_first_sent_past_its_limit_is_past_its_window(w):
    """Charged Jan 6, 2026 but first sent on May 20, past Blue Cross's limit of Apr 5: detection waits for the send's answer
    (due Jun 19), and its item, once listed, is dated by that limit. The audit counts the line past its window on that day,
    never a gap. Before: a gap with no item."""
    _sent_again(w, 323, None, first="20260520")
    w.run("2026-06-10")
    o = observe(w, "2026-06-10")
    assert o["waiting"][F.claim_id(323)][2:4] == ["2026-05-20", "2026-06-19"]
    ln = line(o, "ZZ00T0323|2026-01-05|99213")
    assert (ln["list"], ln["deadline"]) == ("past_window", "2026-04-05") and o["row"]["gap_n"] == 0


def test_side_by_side_NA3_a_claim_due_after_productions_last_day_is_one_neither_side_can_judge_yet(w):
    """Blue Cross EMA claim 324 charged Apr 20, 2026: G8's answer is due Jun 4, and Production reaches Jun 1, so detection
    lists nothing yet. On Jun 10 the audit counts it, with its dollars, as one nothing on file can judge. Once Production reaches
    Jun 25, G8 lists it and the audit's line is listed."""
    usual_835(w.s, "99213", 80, 150, base=880)
    rows, ar = one_claim(324, D(2026, 4, 17), D(2026, 4, 20))
    w.load(rows + other_activity(D(2026, 6, 1), base=970), ar)
    w.run("2026-06-10")
    o = observe(w, "2026-06-10")
    assert claim_items(o) == [] and line(o, "ZZ00T0324|2026-04-17|99213")["list"] == "unseen"
    assert o["holding"] == {} and (o["row"]["unseen_n"], o["row"]["unseen_cents"]) == (1, 8000)
    w.load(other_activity(D(2026, 6, 25), base=975, svc=D(2026, 5, 11)), None)
    w.run("2026-06-30")
    o = observe(w, "2026-06-30")
    ln = line(o, "ZZ00T0324|2026-04-17|99213")
    assert (ln["list"], ln["signal"]) == ("listed", "NO_ANSWER")


def test_side_by_side_NA3_a_claim_ema_alone_knows_waits_g8s_time_from_its_charge(w):
    """Blue Cross answers its 835s 15 days after the service (20 bills), and Production has too few claims to measure its
    time from charge to answer (45 days). A claim charged May 5, 2026 is due Jun 19 by G8's clock: on Jun 10 the audit counts
    it apart as not yet due (before: a gap after 30 days); on Jun 25 G8 lists it and the line is listed."""
    usual_835(w.s, "99213", 80, 150, base=1200, n=20, svc="2026-04-20", paid_on="2026-05-05")
    lk = F.link_no(340)
    base = [wiring.charge(lk, cpt="99213", amount=150, svc=D(2026, 5, 4), posted=D(2026, 5, 5), status="Payment Pending")]
    ar = [F.ar_row(claim=F.claim_id(340), link=lk, status="Payment Pending", current=150, aging=D(2026, 6, 10), svc=D(2026, 5, 4))]
    w.load(base + other_activity(D(2026, 6, 10), base=1230), ar)
    w.run("2026-06-10")
    o = observe(w, "2026-06-10")
    assert claim_items(o) == [] and line(o, "ZZ00T0340|2026-05-04|99213") is None
    assert (o["row"]["gap_n"], o["row"]["waiting_n"]) == (0, 1)
    w.load(base + other_activity(D(2026, 6, 25), base=1230), None)
    w.run("2026-06-25")
    o = observe(w, "2026-06-25")
    ln = line(o, "ZZ00T0340|2026-05-04|99213")
    assert (ln["list"], ln["signal"]) == ("listed", "NO_ANSWER")


@pytest.mark.parametrize("today", ["2026-06-10", "2026-06-20"])
def test_side_by_side_NA3_a_claim_ema_shows_rejected_waits_for_no_answer(w, today):
    """EMA's A/R and Production call Blue Cross claim 342 Rejected as of May 30, 2026, the day it was charged (service May
    28): it never reached the payer, and no answer is awaited. On Jun 10 C3f lists it at once (REJECTED_PRE_PAYER, dated by
    the limit, Aug 26) and the audit's line is listed by that item. On Jun 20 the status is three weeks old: C3f lists a
    rejected claim only while its status is at most 14 days old, and G8 never lists one, so no item lists it (NA7, for
    detection). The audit's line is then a gap with no item, dated by the limit, never counted apart as waiting for an
    answer due Jul 14 (before: waiting, the money on no list and in no gap); listed by its item if one lists it."""
    usual_835(w.s, "99213", 80, 150, base=1520)
    lk = F.link_no(342)
    rows = [wiring.charge(lk, cpt="99213", amount=150, svc=D(2026, 5, 28), posted=D(2026, 5, 30), status="Rejected")]
    ar = [F.ar_row(claim=F.claim_id(342), link=lk, status="Rejected", current=150, aging=D(2026, 5, 30), svc=D(2026, 5, 28))]
    w.load(rows + other_activity(D(2026, 5, 30), base=1530), ar)
    w.run(today)
    o = observe(w, today)
    it = claim_items(o)
    ln = line(o, "ZZ00T0342|2026-05-28|99213")
    assert ln is not None and (ln["deadline"], ln["cents"], o["row"]["waiting_n"]) == ("2026-08-26", 8000, 0), (ln, o["row"])
    if today == "2026-06-10":
        assert [(x["signal"], x["work_state"], last_day(x)) for x in it] == [("REJECTED_PRE_PAYER", "work_now", "2026-08-26")]
    if it:
        assert (ln["list"], ln["finding_id"]) == ("listed", it[0]["finding_id"])
    else:
        assert ln["list"] == "gap" and o["holding"] == {"no_item": (1, 8000)}, o["holding"]


@pytest.mark.parametrize("with_ar", [False, True])
def test_side_by_side_NA5_the_837_claims_item_lists_its_ema_claims_line(w, with_ar):
    """An 837 to Anthem (ZZ00T0308C001, 99213 $150 on Feb 2, 2026) that no 835 answers; EMA claim 308 charged it. Detection's
    item names EMA claim 308, and lists the audit's line whether EMA's A/R names the claim (keyed by its bill) or not (keyed
    by the EMA claim). Before: with no A/R row, a gap with no item."""
    from tests.test_837_sends import clm837, send
    s = w.s
    usual_835(s, "99213", 80, 150, base=900)
    send(s, w.d, [clm837(F.claim_id(308), [("99213", "150.00", "20260202")], who=F.x12_name(0))], "20260210")
    wiring.remit(s, trace=F.check_no(970), paid_on="2026-06-01",
                 claims=[{"pcn": F.claim_id(971), "lines": [("2026-05-01", "99213", 150, 80, [("CO", "45", 70)])]}])
    rows, ar = one_claim(308, D(2026, 2, 2), D(2026, 2, 4), ar=with_ar, payer="Anthem", primary="Anthem")
    w.load(rows + other_activity(D(2026, 6, 1), base=995), ar or None)
    w.run("2026-06-10")
    o = observe(w, "2026-06-10")
    ln = line(o, ("ZZ00T0308" if with_ar else "link:90000308") + "|2026-02-02|99213")
    it = claim_items(o)
    assert [(x["signal"], x["pcn"], x["ema_link"]) for x in it] == [("NO_ANSWER", F.claim_id(308), F.link_no(308))]
    assert (ln["list"], ln["finding_id"]) == ("listed", it[0]["finding_id"])


def _copy_world(w: World, charge_309: float) -> dict:
    """One visit on two EMA claims of one patient: 309 (99213 at `charge_309`, open) and 310 ($150), Mar 2, 2026. Blue Cross's
    835 answers ZZ00T0310C001 (paid $80), and EMA posted it on 310."""
    s = w.s
    svc = D(2026, 3, 2)
    a, b = F.link_no(309), F.link_no(310)
    usual_835(s, "99213", 80, 150, base=910)
    last, first = F.x12_name(0)
    wiring.remit(s, trace=F.check_no(310), paid_on="2026-03-28", claims=[
        {"pcn": F.claim_id(310), "last": last, "first": first, "lines": [(svc.isoformat(), "99213", 150, 80, [("CO", "45", 70)])]}])
    rows = [wiring.charge(a, cpt="99213", amount=charge_309, svc=svc, posted=D(2026, 3, 4), status="Payment Pending"),
            wiring.charge(b, cpt="99213", amount=150, svc=svc, posted=D(2026, 3, 5), status="Resolved/Paid"),
            wiring.pay(b, F.check_no(310), 80, cpt="99213", svc=svc, posted=D(2026, 3, 31), allowed=80, status="Resolved/Paid"),
            wiring.adj(b, "CO-45", 70, cpt="99213", svc=svc, posted=D(2026, 3, 31), contractual=True, status="Resolved/Paid")]
    rows += other_activity(D(2026, 6, 1), base=1000)
    ar = [F.ar_row(claim=F.claim_id(309), link=a, status="Payment Pending", current=charge_309, aging=D(2026, 6, 1), svc=svc)]
    w.load(rows, ar)
    w.run("2026-06-10")
    return observe(w, "2026-06-10")


def test_side_by_side_NA6_a_copy_of_the_visit_its_payer_answered_is_counted_apart(w):
    """The $150 claim 309 copies the visit Blue Cross answered on 310: detection lists nothing, and the audit counts its $150
    apart as a balance to take off in EMA, never a gap. Before: a gap of $80 with no item."""
    o = _copy_world(w, 150)
    assert claim_items(o) == [] and line(o, "ZZ00T0309|2026-03-02|99213") is None
    assert (o["row"]["gap_n"], o["row"]["copy_n"], o["row"]["copy_cents"]) == (0, 1, 15000)


def test_side_by_side_NA6_guard_a_claim_of_another_charge_stays_a_gap(w):
    """Claim 309 charged $95 beside the $150 visit answered on 310 is not a copy (more than 2% apart): detection's G8 skips it
    all the same (its test by patient, date and code reads no charge), and the audit keeps it a gap with no item, so the
    money no rule lists is shown."""
    o = _copy_world(w, 95)
    assert claim_items(o) == []
    ln = line(o, "ZZ00T0309|2026-03-02|99213")
    assert (ln["list"], ln["cents"]) == ("gap", 8000) and o["row"]["copy_n"] == 0


def test_side_by_side_NA6_a_copy_of_a_visit_an_835_answered_that_ema_never_posted_is_counted_once(w):
    """The visit on two EMA claims, 309 and 310, both open in EMA: Blue Cross's 835 answered ZZ00T0310C001 (paid $80) and EMA
    never posted it. Detection lists the payment to post (REMIT_NOT_POSTED) and no claim no payer answered. The audit counts
    the $80 to post on 310, listed by that item, and 309's $150 apart as a copy: the one service once. Before: 309 was also
    a gap of money never answered."""
    s = w.s
    svc = D(2026, 3, 2)
    a, b = F.link_no(309), F.link_no(310)
    usual_835(s, "99213", 80, 150, base=910)
    last, first = F.x12_name(0)
    wiring.remit(s, trace=F.check_no(310), paid_on="2026-03-28", claims=[
        {"pcn": F.claim_id(310), "last": last, "first": first, "lines": [(svc.isoformat(), "99213", 150, 80, [("CO", "45", 70)])]}])
    rows = [wiring.charge(a, cpt="99213", amount=150, svc=svc, posted=D(2026, 3, 4), status="Payment Pending"),
            wiring.charge(b, cpt="99213", amount=150, svc=svc, posted=D(2026, 3, 5), status="Payment Pending")]
    rows += other_activity(D(2026, 3, 10), base=1056, n=1, svc=D(2026, 2, 2)) + other_activity(D(2026, 6, 1), base=1000)
    ar = [F.ar_row(claim=F.claim_id(n), link=lk, status="Payment Pending", current=150, aging=D(2026, 6, 1), svc=svc)
          for n, lk in ((309, a), (310, b))]
    w.load(rows, ar)
    w.run("2026-06-10")
    o = observe(w, "2026-06-10")
    assert claim_items(o) == []
    rnp = [x for x in o["items"] if x["signal"] == "REMIT_NOT_POSTED" and x["pcn"] == F.claim_id(310)]
    post = line(o, "ZZ00T0310|2026-03-02|99213", "era_payment_not_posted")
    assert len(rnp) == 1 and (post["list"], post["finding_id"], post["cents"]) == ("listed", rnp[0]["finding_id"], 8000)
    assert line(o, "ZZ00T0309|2026-03-02|99213") is None and line(o, "ZZ00T0310|2026-03-02|99213") is None
    assert (o["row"]["gap_n"], o["row"]["copy_n"], o["row"]["copy_cents"]) == (0, 1, 15000)


@pytest.mark.parametrize("how", ["reason", "written_off"])
def test_side_by_side_NA6_a_visit_denied_in_ema_alone_leaves_its_other_claim_listed_by_g8(w, how):
    """Blue Cross denied the visit on EMA claim 361 in EMA alone: a $0 row under its check with a CO-50 reason, the $150 left
    open (or written off), no 835 on file. EMA claim 362, the same patient, date, code and charge, was charged later and
    never answered: nothing was paid on 361 and no 835 names the visit, so G8 lists 362 (it may be the denied claim sent
    again). The audit's line is listed by that item, never counted apart as a copy of 361. Before: a copy, '$150 a balance
    to take off in EMA, not money to recover', and no line for the service at all."""
    svc = D(2026, 3, 2)
    a, b = F.link_no(361), F.link_no(362)
    usual_835(w.s, "99213", 80, 150, base=1400)
    rows = [wiring.charge(a, cpt="99213", amount=150, svc=svc, posted=D(2026, 3, 4), status="Denied"),
            wiring.pay(a, F.check_no(361), 0, cpt="99213", svc=svc, posted=D(2026, 3, 31), reason="CO-50", status="Denied"),
            wiring.adj(a, "CO-50", 150 if how == "written_off" else 0, cpt="99213", svc=svc, posted=D(2026, 3, 31),
                       status="Denied"),
            wiring.charge(b, cpt="99213", amount=150, svc=svc, posted=D(2026, 4, 2), status="Payment Pending")]
    rows += other_activity(D(2026, 6, 1), base=1410)
    ar = [F.ar_row(claim=F.claim_id(n), link=lk, status=st, current=150, aging=D(2026, 6, 1), svc=svc)
          for n, lk, st in ((361, a, "Denied"), (362, b, "Payment Pending"))]
    w.load(rows, ar)
    w.run("2026-06-10")
    o = observe(w, "2026-06-10")
    na = [x for x in claim_items(o) if x["ema_link"] == b]
    assert [(x["signal"], x["work_state"]) for x in na] == [("NO_ANSWER", "work_now")], na
    ln = line(o, "ZZ00T0362|2026-03-02|99213")
    assert ln is not None and (ln["list"], ln["finding_id"], ln["cents"]) == ("listed", na[0]["finding_id"], 8000), ln
    assert o["row"]["copy_n"] == 0


def test_side_by_side_NA6_a_payment_ema_shows_taken_back_leaves_its_other_claim_listed_by_g8(w):
    """Blue Cross paid the visit $80 on EMA claim 373 (allowed $80, $70 written down) and EMA posted the $80 taken back on
    Apr 20, 2026, with no 835 on file: EMA keeps the allowed amount and the write-down, nothing paid. EMA claim 374, the same
    visit charged on Apr 2, was never answered: nothing paid stands on another claim, so G8 lists 374, and the audit's line
    is listed by that item, never counted apart as a copy of a payment that no longer stands (an allowed amount or a
    write-down taken for payment would count it apart while G8 works it)."""
    svc = D(2026, 3, 2)
    a, b = F.link_no(373), F.link_no(374)
    usual_835(w.s, "99213", 80, 150, base=1460)
    rows = [wiring.charge(a, cpt="99213", amount=150, svc=svc, posted=D(2026, 3, 4), status="Payment Pending"),
            wiring.pay(a, F.check_no(373), 80, cpt="99213", svc=svc, posted=D(2026, 3, 31), allowed=80, status="Payment Pending"),
            wiring.adj(a, "CO-45", 70, cpt="99213", svc=svc, posted=D(2026, 3, 31), contractual=True, status="Payment Pending"),
            wiring.pay(a, F.check_no(374), -80, cpt="99213", svc=svc, posted=D(2026, 4, 20), status="Payment Pending"),
            wiring.charge(b, cpt="99213", amount=150, svc=svc, posted=D(2026, 4, 2), status="Payment Pending")]
    rows += other_activity(D(2026, 6, 1), base=1470)
    ar = [F.ar_row(claim=F.claim_id(n), link=lk, status="Payment Pending", current=cur, aging=D(2026, 6, 1), svc=svc)
          for n, lk, cur in ((373, a, 80), (374, b, 150))]
    w.load(rows, ar)
    w.run("2026-06-10")
    o = observe(w, "2026-06-10")
    held = w.s.conn.execute("SELECT ins_paid, allowed, contractual FROM ema_lines WHERE link = ?", (a,)).fetchone()
    assert tuple(held) == (0, 8000, 7000), tuple(held)
    na = [x for x in claim_items(o) if x["ema_link"] == b]
    assert [(x["signal"], x["work_state"]) for x in na] == [("NO_ANSWER", "work_now")], na
    ln = line(o, "ZZ00T0374|2026-03-02|99213")
    assert ln is not None and (ln["list"], ln["finding_id"], ln["cents"]) == ("listed", na[0]["finding_id"], 8000), ln
    assert o["row"]["copy_n"] == 0


@pytest.mark.parametrize("first_answer", ["denied", "deductible"])
def test_side_by_side_NA6_a_second_payers_money_on_the_other_claim_leaves_its_copy_listed_by_g8(w, first_answer):
    """EMA claim 381 bills Blue Cross first and Testcare second for a 99213 of $150 on Mar 2, 2026. Blue Cross paid nothing
    (a $0 row with CO-50, or $80 allowed to the patient's deductible and $70 written down), and Testcare paid $20 on Apr 20:
    EMA's line holds $20 of insurance money, none of it Blue Cross's. EMA claim 382, the same patient, date, code and
    charge, was charged on Apr 2 and never answered. G8 reads who paid (a payment of the claim's own payer group on another
    claim), so it lists 382; the audit's line is listed by that item, never counted apart as a copy of a visit its payer
    paid (before: a copy, '$150 a balance to take off in EMA, not money to recover', and no line for the service)."""
    svc = D(2026, 3, 2)
    a, b = F.link_no(381), F.link_no(382)
    usual_835(w.s, "99213", 80, 150, base=1560)
    two = dict(secondary=P["commercial"])
    rows = [wiring.charge(a, cpt="99213", amount=150, svc=svc, posted=D(2026, 3, 4), status="Payment Pending", **two)]
    if first_answer == "denied":
        rows.append(wiring.pay(a, F.check_no(381), 0, cpt="99213", svc=svc, posted=D(2026, 3, 31), reason="CO-50",
                               status="Payment Pending", **two))
    else:
        rows += [wiring.pay(a, F.check_no(381), 0, cpt="99213", svc=svc, posted=D(2026, 3, 31), allowed=80, reason="PR-1",
                            status="Payment Pending", **two),
                 wiring.adj(a, "CO-45", 70, cpt="99213", svc=svc, posted=D(2026, 3, 31), contractual=True, status="Payment Pending",
                            **two)]
    rows += [wiring.pay(a, F.check_no(383), 20, cpt="99213", svc=svc, posted=D(2026, 4, 20), payer=P["commercial"],
                        status="Payment Pending", **two),
             wiring.charge(b, cpt="99213", amount=150, svc=svc, posted=D(2026, 4, 2), status="Payment Pending")]
    rows += other_activity(D(2026, 6, 1), base=1570)
    ar = [F.ar_row(claim=F.claim_id(382), link=b, status="Payment Pending", current=150, aging=D(2026, 6, 1), svc=svc)]
    w.load(rows, ar)
    w.run("2026-06-10")
    o = observe(w, "2026-06-10")
    held = w.s.conn.execute("SELECT ins_paid, payer_group FROM ema_lines WHERE link = ?", (a,)).fetchone()
    assert tuple(held) == (2000, "Anthem / BCBS"), tuple(held)
    na = [x for x in claim_items(o) if x["ema_link"] == b]
    assert [(x["signal"], x["work_state"]) for x in na] == [("NO_ANSWER", "work_now")], na
    ln = line(o, "ZZ00T0382|2026-03-02|99213")
    assert ln is not None and (ln["list"], ln["finding_id"], ln["cents"]) == ("listed", na[0]["finding_id"], 8000), ln
    assert o["row"]["copy_n"] == 0


def test_side_by_side_NA6_a_copy_of_a_visit_ema_shows_settled_by_the_patients_deductible_is_counted_apart(w):
    """Blue Cross allowed $80 of the visit on EMA claim 383 (99213 $150, Mar 2, 2026) to the patient's deductible and $70 was
    written down; the patient paid the $80. EMA shows the line settled: nothing open, the write-down posted, money paid on
    it. EMA claim 384, the same visit charged again, was never answered. Detection lists nothing for 384 (its answered rule
    reads 383 settled), and the audit counts 384's $150 apart as a copy to take off in EMA, never a gap with no item
    (before: a gap of $80 that no rule lists)."""
    svc = D(2026, 3, 2)
    a, b = F.link_no(383), F.link_no(384)
    usual_835(w.s, "99213", 80, 150, base=1580)
    rows = [wiring.charge(a, cpt="99213", amount=150, svc=svc, posted=D(2026, 3, 4), status="Resolved/Paid"),
            wiring.pay(a, F.check_no(383), 0, cpt="99213", svc=svc, posted=D(2026, 3, 31), allowed=80, reason="PR-1",
                       status="Resolved/Paid"),
            wiring.adj(a, "CO-45", 70, cpt="99213", svc=svc, posted=D(2026, 3, 31), contractual=True, status="Resolved/Paid"),
            F.production_row(link=a, cpt="99213", pat_paid=80, svc=svc, posted=D(2026, 4, 15), payer="Patient",
                             status="Resolved/Paid"),
            wiring.charge(b, cpt="99213", amount=150, svc=svc, posted=D(2026, 4, 2), status="Payment Pending")]
    rows += other_activity(D(2026, 6, 1), base=1590)
    ar = [F.ar_row(claim=F.claim_id(384), link=b, status="Payment Pending", current=150, aging=D(2026, 6, 1), svc=svc)]
    w.load(rows, ar)
    w.run("2026-06-10")
    o = observe(w, "2026-06-10")
    held = w.s.conn.execute("SELECT ins_paid, balance, contractual, pat_paid_joined FROM ema_lines WHERE link = ?", (a,)).fetchone()
    assert tuple(held) == (0, 0, 7000, 8000), tuple(held)
    assert claim_items(o) == []
    assert line(o, "ZZ00T0384|2026-03-02|99213") is None
    assert (o["row"]["gap_n"], o["row"]["copy_n"], o["row"]["copy_cents"]) == (0, 1, 15000)


def test_side_by_side_NA6_guard_a_visit_denied_in_an_835_is_counted_once_by_its_denial(w):
    """Blue Cross's 835 denied the visit on claim ZZ00T0363C001 (CO-50, nothing paid) and EMA posted that denial, the $150
    written off; EMA claim 364, the same visit charged again, was never answered. Detection lists the denial and nothing for
    364 (G8's 835 test reads the patient, date and code). The audit counts the denied money once, on 363, listed by that
    item, and 364 apart as a copy: never also a gap of money no payer answered."""
    svc = D(2026, 3, 2)
    a, b = F.link_no(363), F.link_no(364)
    usual_835(w.s, "99213", 80, 150, base=1440)
    last, first = F.x12_name(0)
    wiring.remit(w.s, trace=F.check_no(363), paid_on="2026-03-28", claims=[
        {"pcn": F.claim_id(363), "last": last, "first": first, "lines": [(svc.isoformat(), "99213", 150, 0, [("CO", "50", 150)])]}])
    rows = [wiring.charge(a, cpt="99213", amount=150, svc=svc, posted=D(2026, 3, 4), status="Denied"),
            wiring.pay(a, F.check_no(363), 0, cpt="99213", svc=svc, posted=D(2026, 3, 31), reason="CO-50", status="Denied"),
            wiring.adj(a, "CO-50", 150, cpt="99213", svc=svc, posted=D(2026, 3, 31), status="Denied"),
            wiring.charge(b, cpt="99213", amount=150, svc=svc, posted=D(2026, 4, 2), status="Payment Pending")]
    rows += other_activity(D(2026, 6, 1), base=1450)
    ar = [F.ar_row(claim=F.claim_id(n), link=lk, status=st, current=150, aging=D(2026, 6, 1), svc=svc)
          for n, lk, st in ((363, a, "Denied"), (364, b, "Payment Pending"))]
    w.load(rows, ar)
    w.run("2026-06-10")
    o = observe(w, "2026-06-10")
    assert claim_items(o) == []
    denied = [x for x in o["lines"] if x["key"] == "ZZ00T0363|2026-03-02|99213"]
    assert [(x["list"], x["signal"]) for x in denied] == [("listed", "DENIED_MEDICAL_NECESSITY")], denied
    assert line(o, "ZZ00T0364|2026-03-02|99213") is None
    assert (o["row"]["gap_n"], o["row"]["copy_n"], o["row"]["copy_cents"]) == (0, 1, 15000)


@pytest.mark.parametrize("early_check", [False, True])
def test_side_by_side_NA10_a_period_dated_answer_is_read_as_detection_reads_it(w, early_check):
    """Blue Cross's 835 for ZZ00T0314C001 pays its one 99213 $80, dated by its one-day service period only (no DTM*472), and
    EMA never posted it. Detection lists the payment to post (REMIT_NOT_POSTED). The audit reads the 835 line on the same day:
    never a claim no payer answered. With an EMA check posted earlier (Mar 10), so that the payment is inside the span EMA's
    Production covers, the audit counts it money to post, listed by that item. Before: a gap of money never answered."""
    s = w.s
    S = "2026-03-02"
    lk = F.link_no(314)
    usual_835(s, "99213", 80, 150, base=950)
    wiring.remit(s, trace=F.check_no(314), paid_on="2026-03-28", claims=[{"pcn": F.claim_id(314), "lines": [
        (S, "99213", 150, 80, [("CO", "45", 70)], {"service_date": None, "service_period_start": S, "service_period_end": S})]}])
    rows = [wiring.charge(lk, cpt="99213", amount=150, svc=D(2026, 3, 2), posted=D(2026, 3, 4), status="Payment Pending")]
    if early_check:
        rows += other_activity(D(2026, 3, 10), base=1056, n=1, svc=D(2026, 2, 2))
    rows += other_activity(D(2026, 6, 1), base=1050)
    ar = [F.ar_row(claim=F.claim_id(314), link=lk, status="Payment Pending", current=150, aging=D(2026, 6, 1), svc=D(2026, 3, 2))]
    w.load(rows, ar)
    w.run("2026-06-10")
    o = observe(w, "2026-06-10")
    rnp = [x for x in o["items"] if x["signal"] == "REMIT_NOT_POSTED" and x["pcn"] == F.claim_id(314)]
    assert len(rnp) == 1 and line(o, "ZZ00T0314|2026-03-02|99213") is None
    post = line(o, "ZZ00T0314|2026-03-02|99213", "era_payment_not_posted")
    if early_check:
        assert (post["list"], post["finding_id"], post["cents"]) == ("listed", rnp[0]["finding_id"], 8000)
    else:
        assert post is None             # before EMA's first posting on file: a payment not checked yet, counted apart


def test_side_by_side_NA1c_a_g2211_beside_a_visit_billed_with_modifier_25_is_on_no_list(w):
    """Blue Cross answered the 99214-25 of claim ZZ00T0341C001 and never its G2211 ($40 open in EMA): detection lists nothing
    (G2211 is never paid beside a visit billed with modifier 25), and the audit counts no money never answered on it. Before:
    a gap of $16, its usual payment."""
    s = w.s
    svc = D(2026, 3, 2)
    lk = F.link_no(341)
    usual_835(s, "G2211", 16, 40, base=1250)
    wiring.remit(s, trace=F.check_no(341), paid_on="2026-03-28", claims=[{"pcn": F.claim_id(341), "lines": [
        (svc.isoformat(), "99214", 180, 90, [("CO", "45", 90)], {"modifiers": json.dumps(["25"])})]}])
    rows = [wiring.charge(lk, cpt="99214", amount=180, svc=svc, posted=D(2026, 3, 4), status="Payment Pending"),
            wiring.charge(lk, cpt="G2211", amount=40, svc=svc, posted=D(2026, 3, 4), status="Payment Pending"),
            wiring.pay(lk, F.check_no(341), 90, cpt="99214", svc=svc, posted=D(2026, 3, 31), allowed=180, status="Payment Pending"),
            wiring.adj(lk, "CO-45", 90, cpt="99214", svc=svc, posted=D(2026, 3, 31), contractual=True, status="Payment Pending")]
    rows += other_activity(D(2026, 6, 1), base=1260)
    ar = [F.ar_row(claim=F.claim_id(341), link=lk, status="Payment Pending", current=40, aging=D(2026, 6, 1), svc=svc, cpt="G2211")]
    w.load(rows, ar)
    w.run("2026-06-10")
    o = observe(w, "2026-06-10")
    assert line(o, "ZZ00T0341|2026-03-02|G2211") is None and o["row"]["gap_n"] == 0
    assert not [it for it in o["items"] if (it["pcn"] or "").startswith("ZZ00T0341")]
