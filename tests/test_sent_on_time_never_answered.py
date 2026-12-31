"""
How long a claim stays on the list when it went out on time and no payer ever answered it (the hand read of 24 Dec 2026:
three such claims, each sent within days of the visit or of the first payer's answer, had been closed as "past every
window" and are still due: look the claim up with the payer it went to, and send it again with proof of the first send).

No payer answered, so none of a payer's own windows has started. The item is dated by the payer's first-filing limit and
then its window to dispute, which no payer confirms for such a claim (detect._open_claim_dates). Two ways that guess closed
the item early:

  1  A payer the claim file gave the first place, whose name no rule knows or which reads as a supplement carrier's, is
     called commercial so that its claim is worth the whole price (unanswered.first_by_its_claim), and with the kind came
     the commercial plans' 90 days. Nobody knows that payer's limit: it is dated by the longest common one, a year, and the
     shortest is named beside it (codes.filing_rule), as any payer the rules do not know.
  2  A payer whose limit is known and shorter than a year: the item stays until a year from the visit and then the payer's
     window to dispute, 180 days at most (codes.unanswered_until), as a later window of its own (states.windows).

A claim that went out late, that never reached its payer, or that EMA alone knows (a charge posted on time proves no send)
ends as before. The weekly audit dates its line by the same call (ema_checks.never_answered_dates).

Every claim, patient, member number, payer id, date and amount here is invented. Each detection test runs on the server's
store file and on the compact in-memory store.
"""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import codes, ema_checks as ec, story  # noqa: E402
from tests.test_837_sends import _chased, _remits, _store, _visits, clm837, send  # noqa: E402
from tests.test_audit_money_rules import _env, audit, kind, sent, usual  # noqa: E402,F401
from tests import ema_fixtures as F, test_states as T  # noqa: E402
from tests.test_audit_unanswered_more import where  # noqa: E402
from tests.test_gap_unseen import clm837_second  # noqa: E402
from tests.test_longer_window import analysed  # noqa: E402
from tests.test_scoreboard_year import store  # noqa: E402,F401  (a fixture: the file store and the compact image)
from tests.test_selfcheck import ema_line, remit  # noqa: E402

KINDS = ["file", "compact"]
CLAIM = "CB0000S11C017"
VISIT = [("99214", "223.65", "20260302")]           # the visit of March 2, 2026
WELLCARE, INDIANA, ADMIN = ("WELLCARE MEDICARE", "WCM01"), ("INDIANA MEDICAID", "IMC01"), ("MERITAIN HEALTH", "MRT01")
UNKNOWN, SUPPLEMENT_NAME = ("TESTWORKS EMPLOYEE HEALTH", "T0034"), ("OMAHA TESTWORKS PLAN", "T0033")


def _world(tmp_path, which: str, payer: tuple, on: str = "20260305", claim: str | None = None):
    """The visit's claim, sent to `payer` on `on` and never answered; that payer's remittances reach December 20, 2026."""
    s = _store(tmp_path, which)
    send(s, tmp_path, [claim or clm837(CLAIM, VISIT, payer=payer)], on)
    _remits(s, tmp_path, _visits(), "20261220", payer=payer[0], payer_id=payer[1])
    return s


def _item(s, today: str) -> dict:
    return _chased(s, "t-" + today, today=today)[CLAIM]


def _states(s, *days: str) -> list[tuple]:
    out = []
    for today in days:
        f = _item(s, today)
        out.append((f["work_state"], f["state_rule"]))
    return out


# ------------------------------------------------------------------------------------- 1: a first payer nobody knows
@pytest.mark.parametrize("which", KINDS)
@pytest.mark.parametrize("payer", [UNKNOWN, SUPPLEMENT_NAME])
def test_a_first_payer_no_rule_knows_is_dated_by_the_longest_limit_and_names_the_shortest(tmp_path, which, payer):
    """Sent three days after the visit to a plan the claim file puts first, and never answered. The plan is commercial for its
    price; its limit is not known, so the item runs a year (Mar 2, 2027) and the common 180 days past it, and names the 90
    days (May 31, 2026). Before: 90 days and 180 more, so the item closed on Nov 27, 2026."""
    s = _world(tmp_path, which, payer)
    f = _item(s, "2026-12-24")
    ev = json.loads(f["evidence"])
    assert f["payer_kind"] == "commercial", f["payer_kind"]
    assert (ev["file_by"], ev["file_by_early"], ev["proof_until"]) == ("2027-03-02", "2026-05-31", "2027-08-29"), f["deadline_basis"]
    assert f["appeal_deadline"] == "2027-03-02" and f["closes_on"] >= "2027-08-29", (f["appeal_deadline"], f["closes_on"])
    assert (f["work_state"], f["state_rule"]) == ("work_now", "open"), f["state_basis"]
    assert "limit is not known" in f["deadline_basis"], f["deadline_basis"]
    s.close()


def test_only_a_payer_no_rule_places_takes_the_limits_of_an_unknown_one():
    """A plan the rules name keeps its own limits; so does a supplement or a payer of another kind that is not called
    commercial; and the VA's network keeps its own by its payer id, whatever the name."""
    limit = lambda g, k, **kw: (codes.filing_rule(g, k, **kw)["days"], codes.filing_rule(g, k, **kw)["earliest"])     # noqa: E731
    assert limit("Testworks Employee Health", "commercial") == limit("Testworks Employee Health", "other") == (365, 90)
    assert limit("Medicare Supplement carriers", "commercial") == (365, 90)
    assert limit("Self-funded plan TPAs", "commercial") == limit("Cigna", "commercial") == (90, None)
    assert limit("Medicare Supplement carriers", "supplement") == (365, None)
    assert limit("Testworks Employee Health", "medicare_advantage") == (365, None)
    assert limit("Testworks Employee Health", "commercial", payer_id="VACCN") == (180, None)
    # its window to dispute an answer stays the commercial plans': only the first-filing limit was a guess that closed items
    assert codes.appeal_rule("Testworks Employee Health", "commercial")["label"].startswith("Commercial plans: 180 days")
    assert codes.rule_kind("Cigna") == "commercial" and codes.rule_kind("Testworks Employee Health") is None and codes.rule_kind(None) is None


# ----------------------------------------------------------------------- 2: a payer whose limit is shorter than a year
@pytest.mark.parametrize("which", KINDS)
@pytest.mark.parametrize("payer,filed,own_last,until", [
    # 180 days from the visit, then 60 (65 at the latest), and a year from the visit, then 60
    (WELLCARE, "Aug 29, 2026", "2026-11-02", "2027-05-01"),
    (INDIANA, "Aug 29, 2026", "2026-10-28", "2027-05-01"),
    # 90 days, then 180, and a year, then 180
    (ADMIN, "May 31, 2026", "2026-11-27", "2027-08-29")])
def test_a_claim_sent_on_time_is_not_closed_by_its_payers_short_limit(tmp_path, which, payer, filed, own_last, until):
    """On its item's own last day the claim is worked under it; the day after it is still Work now, under the later window, and
    says so; it is closed the day after that one ends. The step leads with the look-up and asks for proof of the first send."""
    s = _world(tmp_path, which, payer)
    assert _states(s, own_last) == [("work_now", "open")]
    f = _item(s, "2026-12-24")
    assert (f["work_state"], f["state_rule"], f["closes_on"], f["late_until"], f["late_kind"]) == (
        "work_now", "open_late", until, until, "first_filing"), f["state_basis"]
    assert codes.UNANSWERED_WHAT + " is open until" in f["state_basis"] and "a year from the visit" in f["state_basis"], f["state_basis"]
    nxt = story.explain(s.conn, f["finding_id"], today="2026-12-24")["next_step"]
    assert nxt["action"].startswith(f"Look it up today: its first-filing limit passed on {filed}."), nxt["action"]
    assert "send it again at once as a new claim, with proof it was first sent on time" in nxt["action"], nxt["action"]
    assert (nxt["route"], nxt["deadline"]) == ("call", until), (nxt["route"], nxt["deadline"])
    last, after = until, ec._add(until, 1)
    assert _states(s, last, after) == [("work_now", "open_late"), ("expired", "expired")]
    s.close()


@pytest.mark.parametrize("which", KINDS)
def test_a_second_payers_claim_sent_on_time_stays_as_long(tmp_path, which):
    """Indiana Medicaid as the second payer: its claim went out May 5 with the first payer's answer and what that one left,
    inside the 180 days, and nobody answered. It is still due on December 24, at the share the first payer left."""
    second = clm837_second(CLAIM, VISIT, INDIANA, "M0035", first="TESTCARE LIFE", paid="60.00", left="17.25")
    s = _world(tmp_path, which, INDIANA, "20260505", second)
    f = _item(s, "2026-12-24")
    assert (f["work_state"], f["state_rule"], f["closes_on"], f["shortfall_cents"]) == ("work_now", "open_late", "2027-05-01", 1725), f["state_basis"]
    s.close()


TWIN = {"sent_to": "IMC01", "use": "IMC02", "service_date": "2026-02-23", "resent": "2026-04-10", "paid_on": "2026-05-01"}
LEFT_OUT = {"codes": ["99213"], "on": "2026-04-20", "source": "835"}


def _indiana(store, **evidence) -> None:
    """An Indiana Medicaid claim of March 2, 2026, sent on time and never answered, as the analysis stores its item."""
    T.item(store, signal="NO_ANSWER", carc=None, payment_date=None, payer_name="INDIANA MEDICAID", payer_group="Medicaid IN", payer_kind="medicaid",
           service_date="2026-03-02", appeal_deadline="2026-10-28",
           evidence={"sent": "2026-03-05", "file_by": "2026-08-29", "codes": ["99214"], "lines": [["99214", "2026-03-02"]], **evidence})


@pytest.mark.parametrize("said", [{"payer_id_twin": TWIN}, {"answered_in_part": LEFT_OUT}])
def test_past_its_own_day_every_page_says_to_send_it_by_the_day_still_open(store, said):
    """An Indiana Medicaid claim of March 2, sent on time: the patient's other claim was paid under another payer ID, or the
    payer's remittance left this line out. On December 24 its own day (October 28) has passed: the drawer, the export, Ask and
    the What to do box all say May 1, 2027, the day still open. Before: the drawer named the day that had passed."""
    T.remit(store, trace=F.check_no(7), paid_on="2026-12-20", payer="INDIANA MEDICAID",
            claims=[{"pcn": F.claim_id(7), "cfi": "MC", "lines": [T.ln("99213", 150, 40)]}])
    _indiana(store, **said)
    row = analysed(store, "2026-12-24")
    assert (row["work_state"], row["state_rule"], row["closes_on"]) == ("work_now", "open_late", "2027-05-01"), row["state_basis"]
    act = story.explain(store.conn, "F1", today="2026-12-24")["next_step"]["action"]
    assert "with proof it was first sent on time" in act and "by May 1, 2027" in act and "Oct 28" not in act, act
    assert story.short_step(row, "2026-12-24") == act


def test_a_claim_no_source_can_show_the_answer_to_names_the_day_still_open(store):
    """The same claim with no remittance of that payer on file: nobody can see its answer here ('Can't check'), and what it says
    to do if the payer has no record of it is dated May 1, 2027 too, never the day that has passed."""
    _indiana(store)
    row = analysed(store, "2026-12-24")
    assert row["work_state"] == "cant_check", (row["work_state"], row["state_basis"])
    act = story.explain(store.conn, "F1", today="2026-12-24")["next_step"]["action"]
    assert "with proof it was first sent on time" in act and "by May 1, 2027" in act and "Oct 28" not in act, act


@pytest.mark.parametrize("which", KINDS)
def test_a_claim_first_sent_after_its_limit_is_closed_by_the_limit(tmp_path, which):
    """Sent September 25 to a payer whose 180 days ended August 29: there is no proof to send it again with."""
    s = _world(tmp_path, which, INDIANA, "20260925")
    f = _item(s, "2026-12-24")
    assert (f["work_state"], f["appeal_deadline"], f["closes_on"]) == ("expired", "2026-08-29", "2026-08-29"), f["state_basis"]
    s.close()


@pytest.mark.parametrize("which", KINDS)
def test_a_payers_own_longer_windows_are_never_shortened(tmp_path, which):
    """Humana's commercial plans take a dispute for 18 months past their 90 days (Nov 30, 2027), longer than a year and 180
    days (Aug 29, 2027): the item keeps its own day."""
    s = _world(tmp_path, which, ("HUMANA TEST", "HUX01"))
    f = _item(s, "2026-12-24")
    assert (f["work_state"], f["state_rule"], f["appeal_deadline"], f["closes_on"]) == ("work_now", "open", "2027-11-30", "2027-11-30"), f["state_basis"]
    s.close()


@pytest.mark.parametrize("dos,rule,want", [
    ("2026-03-02", {"days": 60}, "2027-05-01"), ("2026-03-02", {"days": 180}, "2027-08-29"),
    # a window in months, and any longer than 180 days, runs 180 days at most
    ("2026-03-02", {"days": 90, "months": 3}, "2027-06-02"), ("2026-03-02", {"days": 365, "months": 12}, "2027-08-29"),
    ("2028-02-29", {"days": 60}, "2029-04-29"), ("2025-12-31", {"days": 60}, "2027-03-01"),      # a leap day, a year's end
    (None, {"days": 60}, None), ("2026-03-02", None, None), ("no date", {"days": 60}, None)])
def test_the_last_day_is_a_year_from_the_visit_then_the_window_to_dispute(dos, rule, want):
    assert codes.unanswered_until(dos, rule) == want


# -------------------------------------------------------------------------------- the weekly audit dates its line alike
def test_the_audits_call_ends_with_the_item_only_where_a_send_is_on_file():
    """The one call both date by: with a send on file, the later day; for a claim EMA alone knows, one that never reached its
    payer and one that went out late, the day it was before."""
    def last(on: str, **kw) -> str:
        return ec.never_answered_dates("Medicaid IN", "medicaid", "2026-03-02", "INDIANA MEDICAID", on, "2026-04-20", **kw)["last"]
    assert last("2026-03-05", sent=True) == "2027-05-01"
    assert last("2026-03-05") == "2026-10-28"
    assert last("2026-03-05", sent=True, reached=False) == last("2026-09-25", sent=True) == "2026-08-29"
    # a payer whose own windows run longer keeps them
    humana = ec.never_answered_dates("Humana", "commercial", "2026-03-02", "HUMANA TEST", "2026-03-05", "2026-04-20", sent=True)
    assert humana["last"] == "2027-11-30"


def test_the_audit_keeps_a_line_sent_on_time_while_its_item_is_worked(kind):
    """Two Indiana Medicaid visits of March 2, 2026 no payer answered. Bill 741 went out March 5 by its claim file; bill 742
    EMA alone knows, by a charge posted on time. The payer's remittances reach December 20. On December 24 the first is still
    money to ask for, until May 1, 2027, and the second is past its window since October 28."""
    c = kind.conn
    usual(c, "99213", payer="INDIANA MEDICAID", payer_id="IMC01", start=5400)
    remit(c, "2026-12-20", "ZZ00T0790C001", [("99213", 150, 54, [("CO", "45", 96)], "2026-12-01")], payer="INDIANA MEDICAID", payer_id="IMC01")
    for n in (741, 742):
        ema_line(c, n, svc="2026-03-02", cpt="99213", bill=f"ZZ00T{n:04d}", first_charge_posted="2026-03-04", payer_group="Medicaid IN",
                 payer_kind="medicaid", primary_payer="INDIANA MEDICAID", as_of="2026-12-23")
    sent(c, "ZZ00T0741C001", "2026-03-05", payer="INDIANA MEDICAID")
    kind.reopen()
    audit(kind.conn, "2026-12-24")
    assert where(kind.conn, "ZZ00T0741|2026-03-02|99213")[:2] == ("gap", "2027-05-01")
    assert where(kind.conn, "ZZ00T0742|2026-03-02|99213")[:2] == ("past_window", "2026-10-28")
