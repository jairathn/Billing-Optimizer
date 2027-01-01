"""
Every refusal an insurer puts on the patient has a row, whatever its reason (the past-date reruns of 1 Jan 2027).

The owner's decision of 26 Nov 2026: a refusal an insurer files under the patient's group (PR) is billed to the patient. The rules knew six such reasons
(288, 27, 26, 200, 49, 204). Under any other one (96 "not covered", 50, 119, 274, 243 ...) the visit stood on no list while EMA held its whole charge
open. Three kinds of reasons are told apart (remitwatch/on_patient.py):
 - the patient's own part of a price (a deductible, a copay, a spending account): no refusal, no row;
 - a fault of the claim (filed too late, sent twice, part of another service): worked as the same reason under CO is, never a bill to the patient;
 - every other one: a bill to the patient, with what comes before it.

Every row is invented. Each story runs on the server's file store, the compact in-memory store, and that store's image opened again.
"""
from __future__ import annotations

import datetime as dt
import sqlite3

import pytest

from remitwatch import flags, states, story
from tests import ema_fixtures as F
from tests.test_detect_second_payer_more import MED835, P, S, SEC, _env, ema_claim, first_payer, late, patient_paid, w  # noqa: F401
from tests.test_ema_wiring import pay
from tests.test_837_sends import clm837, send
from tests.test_second_payer_read_by_hand import second_835
from tests.test_deductible_with_a_second_insurer import checked
from tests.test_an_insurer_that_answered_as_if_it_paid_first import sent

D = dt.date
TODAY = "2026-07-10"
ANTHEM = ("BLUE CROSS TEST", P["bcbs"])
MEDICARE = (MED835, P["medicare"])
SIGNALS = ("DENIED_PLAN_EXCLUSION", "DENIED_REFERRAL", "DENIED_COVERAGE_DATES")


def refused(w, *why, remarks=(), payer=ANTHEM, second=None, status="1", code="99213", paid=0, rows=(), on="2026-06-20", member=None):
    """The insurer's answer of June 20 to a $150 visit: `why` are its reasons, [(group, reason, dollars)]; EMA posted its $0 two days later."""
    why = [(g, c, a) for g, c, a in why]
    tk = first_payer(w, 8, payer=payer[0], paid_on=on, lines=[(S, code, 150, paid, why)], status=status)
    for r in remarks:
        w.conn.execute("""INSERT INTO remarks (transaction_key, claim_key, line_key, level, qualifier, code)
                          SELECT transaction_key, claim_key, line_key, 'line', 'HE', ? FROM lines WHERE transaction_key = ?""", (r, tk))
    w.conn.commit()
    w.load(ema_claim(8, second=second, paid=paid, co45=0, posted=D(2026, 6, 22), cpt=code, primary=payer[1], payer=payer[1]) + list(rows) + [late(D(2026, 7, 8))])
    w.run(TODAY)
    return tk


def rows(w, where="1=1"):
    return w.items(f"COALESCE(stale, 0) = 0 AND {where}")


def one(w):
    got = [f for f in rows(w) if f["signal"] not in ("REMIT_NOT_POSTED",)]
    assert len(got) == 1, [(f["signal"], f["work_state"], f["state_rule"], f["shortfall_cents"]) for f in got]
    return got[0]


def page(w, f):
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    try:
        return story.explain(w.conn, f["finding_id"], today=TODAY)["next_step"]
    finally:
        w.conn.row_factory = was


NOT_COVERED = {"96": "a service the plan does not cover", "50": "not medically necessary by the payer's rules", "55": "experimental by the payer's rules",
               "51": "a condition from before the cover", "119": "the plan's limit for this service had been reached", "35": "the plan's lifetime limit had been reached",
               "40": "not an emergency by the payer's rules", "151": "more often than the plan covers", "179": "the plan's waiting period was not over",
               "167": "a diagnosis the plan does not cover", "170": "a service the plan does not cover from this kind of clinician",
               "274": "not payable under the patient's care plan", "276": "the plan before it had refused the service", "B1": "a visit the plan does not cover",
               "A1": "refused with no reason given", "272": "reason 272"}


@pytest.mark.parametrize("reason", sorted(NOT_COVERED))
def test_a_service_the_plan_does_not_cover_is_a_bill_to_the_patient(w, reason):
    refused(w, ("PR", reason, 150))
    f = one(w)
    assert (f["signal"], f["carc"], f["work_state"], f["state_rule"], f["shortfall_cents"]) == ("DENIED_PLAN_EXCLUSION", reason, "work_now", "bill_patient_denial", 15000), \
        (f["signal"], f["carc"], f["work_state"], f["state_rule"], f["shortfall_cents"], f["state_basis"])
    step = page(w, f)
    assert step["action"] == f"Bill the patient $150.00: {step['action'].split(': ')[1].split(' put ')[0]} put this service on the patient (PR-{reason} $150.00: " \
                             f"{NOT_COVERED[reason]}). Service year: 2026.", step["action"]
    assert flags.BILL in flags.keys_of(f) and "billed_patient" in step["buttons"], (flags.keys_of(f), step["buttons"])
    assert f"(PR-{reason}): bill the patient $150.00" in f["state_basis"], f["state_basis"]


@pytest.mark.parametrize("payer, reason, notice", [(MEDICARE, "50", True), (MEDICARE, "151", True), (MEDICARE, "96", False), (ANTHEM, "50", False)],
                         ids=["Medicare: not necessary", "Medicare: too often", "Medicare never covers it", "another insurer"])
def test_a_medicare_patients_signed_notice_is_looked_for_before_the_bill(w, payer, reason, notice):
    """Medicare lets a patient be billed for a service it calls not medically necessary only where they had signed an advance notice (the read of 1 Jan 2027:
    a page that went straight to the statement). A service Medicare never covers needs none, and no other insurer uses it."""
    refused(w, ("PR", reason, 150), payer=payer)
    step = page(w, one(w))
    said = [i for i, x in enumerate(step["steps"]) if "advance notice (ABN)" in x]
    assert bool(said) == notice and step["action"].startswith("Bill the patient $150.00"), step
    if notice:
        bill = [i for i, x in enumerate(step["steps"]) if "next statement" in x]
        assert said[0] < bill[0] and "ask the practice manager" in step["steps"][said[0]], step["steps"]


def test_what_the_patient_paid_comes_off_and_closes_it(w):
    refused(w, ("PR", "96", 150), remarks=["N130"], rows=[patient_paid(8, 15000, posted=D(2026, 7, 2))])
    f = one(w)
    assert f["work_state"] == "done" and f["state_rule"] in ("patient_paid", "moved_to_patient", "patient_settled_in_ema"), (f["work_state"], f["state_rule"], f["state_basis"])


def test_a_part_the_patient_paid_leaves_the_rest_to_bill(w):
    refused(w, ("PR", "96", 150), remarks=["N30"], rows=[patient_paid(8, 5000, posted=D(2026, 7, 2))])
    f = one(w)
    assert (f["work_state"], f["state_rule"], f["shortfall_cents"]) == ("work_now", "bill_patient_denial", 10000), (f["state_rule"], f["shortfall_cents"], f["state_basis"])


def test_the_contracts_part_is_not_the_patients(w):
    """The insurer takes its contract's part off and puts the rest on the patient."""
    refused(w, ("CO", "45", 60), ("PR", "96", 90))
    f = one(w)
    assert (f["work_state"], f["shortfall_cents"]) == ("work_now", 9000), (f["state_rule"], f["shortfall_cents"])
    assert page(w, f)["action"].startswith("Bill the patient $90.00"), page(w, f)["action"]


@pytest.mark.parametrize("reason,said", [("243", "not authorized by the plan's network or primary care office"), ("197", "no authorization")])
def test_an_authorization_is_looked_for_before_the_bill(w, reason, said):
    """One plan paid all fourteen visits it had refused as not authorized by its network, once it was asked."""
    refused(w, ("PR", reason, 150))
    f = one(w)
    assert (f["signal"], f["work_state"], f["state_rule"], f["shortfall_cents"]) == ("DENIED_REFERRAL", "work_now", "bill_patient_denial", 15000), (f["signal"], f["state_rule"])
    step = page(w, f)
    assert step["action"].startswith("Look for the ") and "authorization of 99213 first" in step["action"] and f"(PR-{reason} $150.00: {said})" in step["action"], step["action"]
    # (a missing referral: the remittance does not say whether the member is on the company's Medicaid plan, whose members are never billed for one)
    last = "Bill the patient $150.00 only if there is none." if reason == "197" else "any other member is billed $150.00."
    assert last in step["action"] and flags.BILL not in flags.keys_of(f), step["action"]


def test_a_visit_outside_the_network_asks_whether_that_is_so(w):
    refused(w, ("PR", "242", 150))
    f = one(w)
    assert (f["signal"], f["state_rule"]) == ("DENIED_REFERRAL", "bill_patient_denial"), (f["signal"], f["state_rule"])
    assert page(w, f)["action"].startswith("Check first whether the clinician and the practice were in the network"), page(w, f)["action"]


@pytest.mark.parametrize("reason,said", [("31", "does not know the patient by the member number sent"), ("109", "another plan covers this service")])
def test_a_plan_that_does_not_know_the_patient_sends_us_to_the_right_one(w, reason, said):
    refused(w, ("PR", reason, 150))
    f = one(w)
    assert (f["signal"], f["work_state"], f["state_rule"], f["shortfall_cents"]) == ("DENIED_COVERAGE_DATES", "work_now", "bill_patient_denial", 15000), \
        (f["signal"], f["state_rule"], f["state_basis"])
    step = page(w, f)
    assert step["action"].startswith("Find the plan that covered the patient on ") and said in step["action"], step["action"]
    assert "Bill the patient $150.00 only if no plan covered that day." in step["action"] and flags.BILL not in flags.keys_of(f), step["action"]
    card = [s for s in step["steps"] if "member number" in s and "card" in s]
    assert bool(card) == (reason == "31"), step["steps"]


@pytest.mark.parametrize("reason", ["32", "33", "177"])
def test_no_cover_for_this_patient_is_the_patients_as_a_lapse_is(w, reason):
    """The owner's decision of 7 Dec 2026: no cover on the day is the patient's, and EMA bills it as any patient balance."""
    refused(w, ("PR", reason, 150))
    f = one(w)
    assert (f["signal"], f["work_state"], f["state_rule"]) == ("DENIED_COVERAGE_DATES", "done", "patient_no_coverage"), (f["signal"], f["work_state"], f["state_rule"])


# ------------------------------------------------------------------------------ a fault of the claim is never the patient's
@pytest.mark.parametrize("reason", ["29", "18", "97", "234", "16", "4", "226"])
def test_a_fault_of_the_claim_is_worked_as_under_co_and_never_billed(w, reason):
    refused(w, ("PR", reason, 150))
    f = one(w)
    under_pr = (f["signal"], f["category"], f["work_state"], f["state_rule"], f["shortfall_cents"])
    step = page(w, f)
    said = " ".join([step["action"], *step["steps"], f["state_basis"] or ""])
    assert f["signal"] not in SIGNALS and flags.BILL not in flags.keys_of(f), under_pr
    assert "ill the patient" not in said or "ot bill the patient" in said, said
    assert "billed_patient" not in (step["buttons"] or []), step["buttons"]
    w.conn.execute("UPDATE adjustments SET group_code = 'CO' WHERE group_code = 'PR'")
    w.conn.commit()
    w.run(TODAY)
    f = one(w)
    assert (f["signal"], f["category"], f["work_state"], f["state_rule"], f["shortfall_cents"]) == under_pr, under_pr


@pytest.mark.parametrize("remark", ["N479", "MA04", "N4", "N480"])
def test_not_covered_until_it_sees_the_other_insurers_answer_is_a_question(w, remark):
    """PR-96 with a remark that the other insurer's explanation of benefits is missing: one plan paid such a visit in full five months later."""
    refused(w, ("PR", "96", 150), remarks=[remark])
    f = one(w)
    assert f["signal"] not in SIGNALS and f["work_state"] == "work_now" and flags.BILL not in flags.keys_of(f), (f["signal"], f["work_state"], f["state_rule"])
    step = page(w, f)
    said = " ".join([step["action"], *step["steps"]])
    assert "EOB" in said or "explanation of benefits" in said or "other insur" in said, said
    assert not step["action"].startswith("Bill the patient") and "billed_patient" not in step["buttons"], (step["action"], step["buttons"])


@pytest.mark.parametrize("why", [[("PR", "1", 150)], [("PR", "3", 40), ("CO", "45", 110)], [("PR", "45", 150)], [("PR", "96", 1), ("CO", "45", 149)], [("PR", "187", 150)]],
                         ids=["the deductible", "a copay", "above the allowed amount", "a dollar", "a spending account"])
def test_the_patients_own_part_of_a_price_is_no_refusal(w, why):
    refused(w, *why)
    assert [f["signal"] for f in rows(w) if f["signal"] in SIGNALS] == []


# ------------------------------------------------------------------------------ the second insurer before the patient
def test_a_second_insurer_that_never_answered_comes_before_the_patient(w):
    """Medicare as the second insurer paid seven of nine such services that the first insurer had put on the patient."""
    refused(w, ("PR", "50", 150), second=P["medicare"])
    f = one(w)
    assert (f["work_state"], f["state_rule"], f["shortfall_cents"]) == ("work_now", "bill_patient_denial", 15000), (f["state_rule"], f["state_basis"])
    step = page(w, f)
    assert step["action"].startswith("Send the claim to Medicare") and "Bill the patient $150.00 only once it has answered and left it to the patient." in step["action"], step["action"]
    assert flags.BILL not in flags.keys_of(f) and step["buttons"][0] == "mark_sent", (flags.keys_of(f), step["buttons"])
    assert "send the claim to Medicare" in f["state_basis"] and "only once it has answered" in f["state_basis"], f["state_basis"]


def test_a_second_insurer_that_followed_the_first_leaves_it_to_the_patient(w):
    second_835(w, 1, "2026-07-01", [(S, "99213", 150, 0, [("PR", "96", 150)])], payer=MED835)
    refused(w, ("PR", "50", 150), second=P["medicare"])
    got = [f for f in rows(w) if f["signal"] == "DENIED_PLAN_EXCLUSION"]
    assert got and all(page(w, f)["action"].startswith("Bill the patient $150.00") for f in got), [(f["payer_group"], page(w, f)["action"]) for f in got]


def test_an_answer_that_only_followed_leaves_by_name(w, monkeypatch):
    """Anthem put the visit's price on the deductible; Medicare then refused it as if it came first (its cover began later). The release before made an item of
    Medicare's refusal. The first insurer's answer is the one that stands: no item, and the self-check knows why it left."""
    from remitwatch import archive_rules
    from tests.test_audit_second_payer_more import check
    second_835(w, 1, "2026-07-01", [(S, "99213", 150, 0, [("PR", "26", 150)])], payer=MED835, status="1")
    with monkeypatch.context() as m:
        m.setattr(archive_rules, "_followed", lambda *a: False)
        refused(w, ("CO", "45", 50), ("PR", "1", 100), second=P["medicare"])
    before = [f for f in rows(w) if f["signal"] == "DENIED_COVERAGE_DATES"]
    assert len(before) == 1, rows(w)
    det = w.run("2026-07-11")
    assert det.retired.get(before[0]["finding_id"]) == "pr_followed_another" and [f for f in rows(w) if f["signal"] == "DENIED_COVERAGE_DATES"] == []
    for which in ("vanished", "left_record"):
        assert check(w, which)["status"] == "ok", check(w, which)


def test_a_supplement_follows_medicare(w):
    """A Medicare supplement pays nothing where Medicare has not: nothing is sent to it before the patient's bill."""
    refused(w, ("PR", "96", 150), payer=MEDICARE, second="AARP MEDICARE SUPPLEMENT")
    f = one(w)
    assert page(w, f)["action"].startswith("Bill the patient $150.00"), page(w, f)["action"]


def test_cover_that_had_ended_goes_to_the_second_insurer_on_file(w):
    """Nine of eleven visits an insurer refused because its cover had ended were paid by the other insurer on file."""
    refused(w, ("PR", "27", 150), second=SEC)
    f = one(w)
    assert f["work_state"] == "work_now" and f["state_rule"] == "rebill_covering_payer", (f["work_state"], f["state_rule"], f["state_basis"])
    step = page(w, f)
    assert "Cigna" in step["action"] and "primary payer" not in step["action"] + f["state_basis"], (step["action"], f["state_basis"])


# ------------------------------------------------------------------------------ an insurer that answers after another one
def after_medicare(w, medicare, *second, on="2026-07-01", second_name="AARP MEDICARE SUPPLEMENT", status="1", medicare_paid=0):
    """Medicare's answer of June 20 (`medicare`: its reasons), then its supplement's of July 1 (`second`), written as if it paid first (claim status 1)."""
    second_835(w, 1, on, [(S, "99213", 150, 0, list(second))], payer=second_name, status=status)
    refused(w, *medicare, payer=MEDICARE, second=second_name, paid=medicare_paid)


def listed(w):
    return [(f["signal"], f["carc"], f["payer_group"], f["work_state"], f["state_rule"]) for f in rows(w) if f["signal"] in SIGNALS]


@pytest.mark.parametrize("reason", ["276", "96", "274"])
def test_what_medicare_put_on_the_practice_is_never_the_patients_by_the_supplements_word(w, reason):
    """Medicare refused the visit under CO: the practice's to appeal, never the patient's to pay. The supplement follows, and files it under PR."""
    after_medicare(w, [("CO", "50", 150)], ("PR", reason, 150))
    assert listed(w) == [], listed(w)
    kept = [f for f in rows(w) if f["category"] == "denial"]
    assert [(f["carc"], f["payer_group"]) for f in kept] == [("50", "Medicare (other)")], [(f["carc"], f["payer_group"]) for f in kept]
    assert flags.BILL not in flags.keys_of(kept[0]), flags.keys_of(kept[0])


@pytest.mark.parametrize("first,reason", [("49", "276"), ("204", "96"), ("96", "96")])
def test_one_service_both_insurers_put_on_the_patient_is_one_bill(w, first, reason):
    after_medicare(w, [("PR", first, 150)], ("PR", reason, 150))
    got = listed(w)
    assert len(got) == 1 and got[0][1:3] == (first, "Medicare (other)"), got


@pytest.mark.parametrize("reason", ["96", "274"])
def test_the_deductible_the_supplement_does_not_cover_is_no_refusal_of_the_service(w, reason):
    """Medicare allowed the visit and put it on the patient's deductible; the supplement does not cover the deductible. EMA bills it as any
    patient balance."""
    after_medicare(w, [("CO", "45", 60), ("PR", "1", 90)], ("PR", reason, 90))
    assert listed(w) == [], listed(w)


def test_the_share_a_supplement_refuses_after_medicare_paid_is_no_refusal_of_the_service(w):
    after_medicare(w, [("CO", "45", 60), ("PR", "2", 18)], ("PR", "96", 18), medicare_paid=72)
    assert listed(w) == [], listed(w)


@pytest.mark.parametrize("gone", [("PR", "27"), ("CO", "109"), ("PR", "31")], ids=["its cover had ended", "another plan's claim", "not its member"])
def test_the_plan_that_covered_the_day_is_the_one_whose_answer_counts(w, gone):
    """The first plan did not cover the patient, so the claim went to the right one, which refused it as not covered."""
    second_835(w, 1, "2026-07-01", [(S, "99213", 150, 0, [("PR", "96", 150)])], payer=SEC, status="1")
    refused(w, (*gone, 150), second=SEC)
    got = [x for x in listed(w) if x[3] != "done"]
    assert [x[1:3] for x in got] == [("96", "Cigna")], listed(w)


# ------------------------------------------------------------------------------ the second insurer has the claim already
SENT_ON = {"the service is not covered": ("50", MED835, "15202", P["medicare"]), "its cover had ended": ("27", SEC, "62308", SEC)}


@pytest.mark.parametrize("case", list(SENT_ON))
def test_a_claim_that_went_to_the_second_insurer_since_waits_for_its_answer(w, case):
    reason, payer, pid, second = SENT_ON[case]
    send(w.s, w.tmp, [clm837(F.claim_id(8), [("99213", 150.0, "20260302")], payer=(payer, pid)).replace("SBR*P*", "SBR*S*", 1)], "20260630")
    refused(w, ("PR", reason, 150), second=second)
    f = one(w)
    assert f["work_state"] == "waiting", (f["work_state"], f["state_rule"], f["state_basis"])
    said = " ".join([page(w, f)["action"], f["state_basis"]])
    assert "Jun 30, 2026" in said and flags.BILL not in flags.keys_of(f), said


def test_a_second_insurer_that_stays_silent_is_asked(w):
    """Our claim went to Medicare on April 1 and nothing came back by July 10: ask it, before any bill goes to the patient."""
    send(w.s, w.tmp, [clm837(F.claim_id(8), [("99213", 150.0, "20260302")], payer=(MED835, "15202")).replace("SBR*P*", "SBR*S*", 1)], "20260401")
    refused(w, ("PR", "50", 150), second=P["medicare"], on="2026-03-25")
    f = one(w)
    assert (f["work_state"], f["state_rule"]) == ("work_now", "bill_patient_denial"), (f["work_state"], f["state_rule"], f["state_basis"])
    step = page(w, f)
    assert step["action"].startswith("Ask Medicare Test Region about the claim sent to it on Apr 1, 2026"), step["action"]
    assert "ask Medicare Test Region about the claim sent to it on Apr 1, 2026 first" in f["state_basis"] and flags.BILL not in flags.keys_of(f), f["state_basis"]


# ------------------------------------------------------------------------------ the first insurer's payment is in EMA alone (no remittance of it came)
FUND = ("SAMPLE WORKERS HEALTH FUND", "Sample Workers Health Fund")


def refused_as_first(w, *why, paid=90, left=30, status="1", rows=(), run=TODAY, entered=True):
    """Anthem paid `paid` of the $150 visit, by EMA's postings alone, and left `left`; the patient's other plan, second in EMA, refused the whole visit.
    EMA has its $0 too (`entered`), which ties its remittance to the charge."""
    first_payer(w, 8, payer=FUND[0], paid_on="2026-06-20", lines=[(S, "99213", 150, 0, list(why) or [("PR", "96", 150)])], status=status)
    zero = [pay(F.link_no(8), F.check_no(108), 0, cpt="99213", svc=D(2026, 3, 2), posted=D(2026, 6, 22), payer=FUND[1], patient=2, secondary=FUND[1],
                primary=P["bcbs"])] if entered else []
    w.load(ema_claim(8, second=FUND[1], paid=paid, co45=150 - (paid or 0) - left, posted=D(2026, 6, 5), check=F.check_no(990)) + zero + list(rows) +
           [late(D(2026, 7, 8))])
    if run:
        w.run(run)


@pytest.mark.parametrize("left", [30, 5])
def test_a_plan_that_refused_as_if_it_paid_first_is_asked_again_and_the_patient_never_billed_the_whole_visit(w, left):
    """Only EMA shows that another insurer had paid: what is open is what that one left. The plan refused the whole visit as if nobody had paid yet, and
    such a plan paid each of the 22 it was asked to look at again as the second insurer (on_patient.as_first)."""
    refused_as_first(w, left=left)
    f = one(w)
    assert (f["signal"], f["work_state"], f["state_rule"], f["shortfall_cents"]) == ("DENIED_PLAN_EXCLUSION", "work_now", "bill_patient_denial", left * 100), \
        (f["state_rule"], f["shortfall_cents"], f["state_basis"])
    step = page(w, f)
    said = " ".join([step["action"], *step["steps"]])
    assert step["action"].startswith("Ask Sample Workers Health Fund to work the claim again as the second insurer, with Anthem / BCBS's remittance: "), step["action"]
    assert f"Anthem / BCBS paid $90.00 first, by EMA, and left ${left}.00" in step["action"], step["action"]
    assert f"Bill the patient ${left}.00 only once it has answered and left it to the patient" in step["action"], step["action"]
    assert "$150.00 " not in said.replace("PR-96 $150.00", "") and flags.BILL not in flags.keys_of(f), said
    assert "ask it to work the claim again as the second insurer first" in f["state_basis"] and f"bill the patient ${left}.00 only" in f["state_basis"], f["state_basis"]


def test_what_the_patient_paid_since_comes_off_what_the_first_insurer_left(w):
    refused_as_first(w, rows=[patient_paid(8, 1000, posted=D(2026, 7, 2))])
    f = one(w)
    assert (f["state_rule"], f["shortfall_cents"]) == ("bill_patient_denial", 2000), (f["state_rule"], f["shortfall_cents"], f["state_basis"])


@pytest.mark.parametrize("why,status", [([("PR", "96", 30), ("OA", "23", 120)], "1"), ([("PR", "204", 30)], "2")], ids=["it saw the payment", "as the second insurer"])
def test_a_plan_that_answered_what_was_left_bills_the_patient_that(w, why, status):
    """An answer to the share itself is the plan's last word: what it put on the patient is billed, never more than the first insurer left."""
    refused_as_first(w, *why, status=status)
    for f in rows(w, "signal = 'DENIED_PLAN_EXCLUSION'"):
        assert f["shortfall_cents"] == 3000, (f["state_rule"], f["shortfall_cents"], f["state_basis"])
        assert page(w, f)["action"].startswith("Bill the patient $30.00"), page(w, f)["action"]


def test_once_it_has_paid_what_was_left_nothing_is_open(w):
    refused_as_first(w)
    assert one(w)["work_state"] == "work_now"
    second_835(w, 2, "2026-07-05", [(S, "99213", 150, 30, [("OA", "23", 120)])], status="2", payer=FUND[0])
    w.run("2026-07-12")
    assert not rows(w, "work_state <> 'done' AND signal <> 'REMIT_NOT_POSTED'"), [(f["signal"], f["state_rule"], f["state_basis"]) for f in rows(w)]


def test_the_claim_sent_to_it_again_waits_for_its_answer(w):
    refused_as_first(w, run=None)
    sent(w, F.claim_id(8, 2), "2026-07-01", payer=FUND[1])
    w.conn.execute("UPDATE claims_837 SET payer_resp = 'S'")
    w.conn.commit()
    w.run(TODAY)
    f = one(w)
    assert (f["work_state"], f["shortfall_cents"]) == ("waiting", 3000), (f["state_rule"], f["shortfall_cents"], f["state_basis"])


def test_the_weekly_check_finds_it_on_its_list(w):
    refused_as_first(w)
    lists, _notes = checked(w)
    assert lists["gap"] == [], lists


def test_with_no_payment_of_another_insurer_in_ema_the_whole_is_the_patients(w):
    refused_as_first(w, paid=None, left=150)
    f = one(w)
    assert f["shortfall_cents"] == 15000, (f["state_rule"], f["shortfall_cents"], f["state_basis"])


def test_the_table_has_words_for_every_reason_and_no_reason_twice():
    from remitwatch import on_patient as op
    kinds = (op.SHARES, op.CLAIMS, set(op.REASONS))
    assert all(not a & set(b) for i, a in enumerate(map(set, kinds)) for b in kinds[i + 1:]), "a reason is one kind"
    for reason in [*op.REASONS, "999"]:
        got = op.of(reason)
        assert got.signal in states.PATIENT_DENIAL_SIGNALS and got.label and got.why and got.who and got.fix, reason
    assert op.kind("96") == "refused" and op.kind("29") == "claim" and op.kind("1") == "share" and op.kind("999") == "refused"


# ---------------------------------------------------------------------- a referral is the practice's to fix, and a whole claim refused
MEDICAID = ("UNITEDHEALTHCARE COMMUNITY PLAN", "UnitedHealthcare Community Plan Medicaid Test")


@pytest.mark.parametrize("reason", ["243", "288"])
def test_a_medicaid_member_is_never_billed_for_a_missing_referral(w, reason):
    """PR-243 ("not authorized by the plan's network or primary care office") is a missing referral as PR-288 is (the owner's decision 2)."""
    refused(w, ("PR", reason, 150), payer=MEDICAID)
    f = one(w)
    s = page(w, f)
    assert f["work_state"] == "work_now" and "a missing referral is never billed to the patient" in s["action"], s["action"]
    assert s["buttons"][0] == "mark_sent" and "billed_patient" not in s["buttons"], s["buttons"]
    assert not any("next statement" in x for x in s["steps"]), s["steps"]
    assert flags.BILL not in flags.keys_of(f) and "never billed" in (f["evidence"] + (f["hint"] or "")), (f["hint"], f["evidence"])


def test_a_plan_nobody_can_tell_is_asked_for_the_referral_and_then_for_the_cover(w):
    """A company with a Medicaid plan whose remittance does not say which plan the member is on: the referral first, a bill only for any other member."""
    refused(w, ("PR", "243", 150))
    f = one(w)
    s = page(w, f)
    assert s["action"].startswith("Look for the referral or authorization of 99213 first") and "A Medicaid member is never billed for a missing referral" in s["action"], s
    assert "Bill the patient" not in s["action"] and "only if the member is not on a Medicaid plan" in " ".join(s["steps"]), s["steps"]
    assert "check the member's coverage before any bill goes out" in f["state_basis"], f["state_basis"]


@pytest.mark.parametrize("reason, bill", [("96", True), ("204", True), ("29", False), ("18", False)])
def test_a_whole_claim_refused_reads_its_reason_as_a_line_does(w, reason, bill):
    """Claim status 4: the same three kinds of reasons. Filed too late or sent twice is the claim's own fault, whoever's group it stands under."""
    refused(w, ("PR", reason, 150), status="4")
    got = [f for f in rows(w) if f["signal"] not in ("REMIT_NOT_POSTED",)]
    assert len(got) == 1, [(f["signal"], f["work_state"], f["state_rule"]) for f in got]
    s = page(w, got[0])
    assert (got[0]["state_rule"] == "bill_patient_denial") == bill and ("billed_patient" in s["buttons"]) == bill, (got[0]["state_rule"], s["action"], s["buttons"])
    assert s["action"].startswith("Bill the patient $150.00") == bill, s["action"]
