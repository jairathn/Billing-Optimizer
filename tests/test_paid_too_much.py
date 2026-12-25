"""
Money paid beyond what a claim was owed (remitwatch/refunds.py, the change of 24 Dec 2026): whose money it is decides what is
left to do about it.

  - An insurer's own (a commercial plan, a Medicare supplement, a marketplace or self-funded plan): nothing is sent. The item is
    done, on no list and with no day; every such dollar makes one total on the Data tab that opens to its claims.
  - A government program's (Medicare, Medicaid, Medicare Advantage, TRICARE, the VA, a federal employees' plan), the
    patient's own, or money of a plan nobody can name yet: the refunds list. Medicare's and Medicaid's are due back 60 days after
    the first report that shows them.
  - A credit that is only EMA's posting (a takeback never posted, an adjustment posted wrong): a posting to fix, on a list of its
    own; nobody is owed it.

None of it is on the billers' home or Worklist, in the money to get back, in what a deadline took, or in Results' money found.
Every patient, claim, payer and amount is invented (tests/ema_fixtures.py and the builders of
tests/test_guard_unposted_claims.py). Each test of a run is made on the server's file store and on the compact in-memory image
the serverless site builds; the pages are read on both hosts.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import actions, ema_checks, refunds, selfcheck, story
from tests import ema_fixtures as F
from tests.test_audit_money_rules import gaps
from tests.test_guard_ci import brief, items
from tests.test_guard_unposted_claims import _env, charge, kind, ln, load, pay, remit, run, world  # noqa: F401

D = dt.date
P = F.PAYERS
SVC = D(2026, 3, 2)
AS_OF = "2026-06-30"          # Production's last day in the worlds below
DUE = "2026-08-29"            # 60 days on

# a payer: its name on a remittance, its name in EMA, and the filing indicator (CLP06) its remittances carry
BCBS = ("BLUE CROSS TEST", P["bcbs"], "12")
AETNA = ("AETNA", "Aetna", "12")
MEDICARE = ("MEDICARE OF KENTUCKY", "Medicare of Kentucky - J15", "MB")
MEDICAID = ("KENTUCKY MEDICAID", "Medicaid of Kentucky", "MC")
ADVANTAGE = ("HUMANA MEDICARE ADVANTAGE", "Humana Medicare Advantage", "16")
TRICARE = ("TRICARE EAST", "TriCare East Region", "CH")
SUPP = ("SUPPLEMENT TEST LIFE", "Supplement Test Life", "MB")
UNSAID = ("HUMANA", "Humana", "ZZ")           # a company with both kinds of plan, whose remittance does not say which
# how the items name them
BCBS_SAID, MEDICARE_SAID, MEDICAID_SAID = "Anthem / BCBS", "Medicare KY (CGS J15)", "Medicaid KY"
SUPP_SAID = "Supplement Test Life"

OVERPAID = refunds.REFUND_RULES + refunds.POSTING_RULES + (refunds.INSURER_ASKS,)


def on(n, svc=SVC):
    return svc + dt.timedelta(days=n)


def visit(store, n, who=BCBS, paid=(60,), *, share=20, patient=0, second=None, second_paid=0, contractual=20, posted=None, svc=SVC,
          deposit=True):
    """Claim n: one visit charged $100.00 and allowed $80.00. `who` pays it once for each amount in `paid` and leaves `share` to the
    patient; `second` pays `second_paid` after it. EMA posts what `posted` lists (every payment unless given), `contractual` as
    the write-down and `patient` as the patient's money. Returns the rows of EMA's two reports. deposit=False: the second
    payer paid on paper, with no 835."""
    cid, link, day = F.claim_id(n), F.link_no(n), svc.isoformat()
    names = {k: v for k, v in (("primary", who[1]), ("secondary", second[1] if second else None)) if v}
    rows = [charge(link, "99213", 100, svc=svc, contractual=contractual, pat_paid=patient, **names)]
    for i, d in enumerate(paid):
        remit(store, trace=f"88{n:04d}{i:02d}", paid_on=on(12 + 20 * i, svc).isoformat(), payer=who[0], claims=[
            {"pcn": cid, "icn": f"PC{n}{i:02d}", "cfi": who[2],
             "lines": [ln("99213", 100, d, [("CO", "45", 100 - d - share), ("PR", "2", share)], svc=day)]}])
        if posted is None or i in posted:
            rows.append(pay(link, f"88{n:04d}{i:02d}", d, "99213", svc=svc, posted=on(14 + 20 * i, svc), payer=who[1], **names))
    if second and second_paid:
        if deposit:
            remit(store, trace=f"89{n:04d}00", paid_on=on(25, svc).isoformat(), payer=second[0], claims=[
                {"pcn": cid, "icn": f"SC{n}00", "status": "2", "cfi": second[2],
                 "lines": [ln("99213", 100, second_paid, [("OA", "23", 100 - second_paid)], svc=day)]}])
        rows.append(pay(link, f"89{n:04d}00", second_paid, "99213", svc=svc, posted=on(27, svc), payer=second[1], **names))
    return rows, [F.ar_row(claim=cid, link=link, svc=svc, current=0, aging=on(60, svc))]


def reverse(store, n, who, dollars, k=0, *, share=20, after=60, svc=SVC):
    """`who` takes back its answer k of claim n by a reversal on a later remittance, which EMA never posted."""
    remit(store, trace=f"87{n:04d}{k:02d}", paid_on=on(after, svc).isoformat(), payer=who[0], claims=[
        {"pcn": F.claim_id(n), "icn": f"PC{n}{k:02d}", "cfi": who[2], "status": "22",
         "lines": [ln("99213", -100, -dollars, [("CO", "45", -(100 - dollars - share)), ("PR", "2", -share)], svc=svc.isoformat())]}])


def recoup(store, n, who, dollars, k=0, *, after=70, svc=SVC):
    """`who` keeps back `dollars` of its answer k of claim n from a later check that pays another patient's claim."""
    remit(store, trace=f"86{n:04d}{k:02d}", paid_on=on(after, svc).isoformat(), payer=who[0],
          plb=[("WO", f"PC{n}{k:02d} {F.claim_id(n)}", dollars)],
          claims=[{"pcn": F.claim_id(90 + n), "last": "OTHERPATIENT", "cfi": who[2],
                   "lines": [ln("99212", 200, 150, [("CO", "45", 50)], svc=on(30, svc).isoformat())]}])


def load_all(store, lg, tmp_path, built, *, svc=SVC, last=120, ar=True):
    """EMA's two reports with every claim of `built`, and a charge on another claim that carries Production to `last` days on
    (ar=False: a later Production report alone)."""
    rows = [r for b in built for r in b[0]] + [charge(F.link_no(99), cpt="99212", patient=3, svc=svc, posted=on(last, svc), status="Payment Pending")]
    load(store, lg, tmp_path, rows, [a for b in built for a in b[1]] if ar else None)


def of(store, n, signal="CREDIT_BALANCE"):
    """The one item of claim n with this signal, and its evidence."""
    got = [r for r in items(store, signal) if r["patient_control_number"] == F.claim_id(n)]
    assert len(got) == 1, (n, brief(items(store)))
    return got[0], json.loads(got[0]["evidence"] or "{}")


def said(store, n, signal="CREDIT_BALANCE"):
    """What an item says: (state, rule, dollars, due day, whose money goes back, {insurer: what it has to ask for}). Money of an
    item that is all insurers' own is in the last part alone."""
    r, ev = of(store, n, signal)
    asks = {who: c / 100 for who, c in (ev.get("insurer_asks") or {}).get("by") or ()}
    return r["work_state"], r["state_rule"], r["shortfall_cents"] / 100, r["appeal_deadline"], r["payer_name"], asks


# ---------------------------------------------------------------------------------------------------- whose money it is
@pytest.mark.parametrize("name, answers, after_medicare, plan", [
    # the payer's own name says it, whatever its remittance's filing indicator
    ("MEDICARE OF KENTUCKY", [("MB", None)], False, refunds.MEDICARE),
    ("KENTUCKY MEDICAID", [("ZZ", None)], False, refunds.MEDICAID),
    ("AETNA BETTER HEALTH OF KENTUCKY", [], False, refunds.MEDICAID),
    ("HUMANA MEDICARE ADVANTAGE", [("ZZ", None)], False, refunds.MEDICARE_ADVANTAGE),
    ("TRICARE EAST", [("12", None)], False, refunds.TRICARE),
    ("CHAMPVA", [], False, refunds.VA),
    ("GEHA", [("12", None)], False, refunds.FEDERAL),
    ("SUPPLEMENT TEST LIFE", [("MB", None)], True, refunds.INSURER),        # a supplement sends Medicare's own code back
    ("AMBETTER TEST", [("16", None)], False, refunds.INSURER),              # a marketplace plan however its claims are filed
    # its remittance says it
    ("HUMANA", [("16", None)], False, refunds.MEDICARE_ADVANTAGE),
    ("HUMANA", [("12", None)], False, refunds.INSURER),
    ("HUMANA", [("12", None), ("16", None)], False, refunds.MEDICARE_ADVANTAGE),   # two answers that differ: the careful one
    ("TESTCARE HEALTH", [("MC", None)], False, refunds.MEDICAID),
    ("TESTCARE HEALTH", [("CI", None)], False, refunds.INSURER),
    ("BLUE CROSS TEST", [("12", None)], False, refunds.INSURER),
    # Medicare's code on a payer that is not Medicare names no plan
    ("TESTCARE HEALTH", [("MB", None)], False, refunds.UNKNOWN),
    # nothing says it: a company with both kinds of plan, unless traditional Medicare paid before it
    ("HUMANA", [("ZZ", None)], False, refunds.UNKNOWN),
    ("AETNA", [], False, refunds.UNKNOWN),
    ("AETNA", [], True, refunds.INSURER),
    ("MOLINA TEST", [], True, refunds.UNKNOWN),                             # mostly a Medicaid plan's name: never guessed
])
def test_the_payers_name_then_its_own_remittance_say_whose_money_it_is(name, answers, after_medicare, plan):
    assert refunds.plan_of(name, answers=answers, after_medicare=after_medicare) == plan


def test_a_change_to_whose_money_it_is_makes_the_next_run_analyse_again():
    """The rules of remitwatch.refunds decide which list an item is on, so a change to them alone is analysed like any other rule's."""
    from remitwatch import detect
    assert "refunds.py" in detect.RULE_FILES, detect.RULE_FILES


def test_a_day_is_named_only_for_medicares_and_medicaids_money():
    """42 U.S.C. 1320a-7k(d) speaks of Medicare and Medicaid. Money of the others that goes back has no day on file."""
    assert refunds.due_on(refunds.MEDICARE, "2027-12-31") == "2028-02-29"                      # across a year end, to a leap day
    assert refunds.due_on(refunds.MEDICAID, "2026-06-30T08:00:00") == DUE
    for plan in (refunds.MEDICARE_ADVANTAGE, refunds.TRICARE, refunds.VA, refunds.FEDERAL, refunds.INSURER, refunds.UNKNOWN):
        assert refunds.due_on(plan, AS_OF) is None, plan
    assert refunds.due_on(refunds.MEDICARE, None) is None and refunds.due_on(refunds.MEDICARE, "not a day") is None


def test_an_insurers_overpayment_is_done_with_nothing_to_send_and_a_programs_or_the_patients_goes_back(world, tmp_path):
    """The same payment made twice by five kinds of payer, a patient who paid too much, both at once, and a credit only EMA's
    posting made: each comes out by whose money it is, with a day only for Medicare and Medicaid."""
    store, lg = world
    load_all(store, lg, tmp_path, [
        *(visit(store, n, who, (60, 60), patient=20) for n, who in enumerate((BCBS, MEDICAID, MEDICARE, ADVANTAGE, TRICARE, UNSAID), 1)),
        visit(store, 7, BCBS, (60,), patient=55), visit(store, 8, BCBS, (60, 60), patient=55), visit(store, 9, BCBS, (60,), patient=20, contractual=45),
        visit(store, 10, BCBS, (60, 60))])
    run(store, today="2026-08-01")
    back = ("work_now", "credit_refund")
    assert said(store, 1) == ("done", refunds.INSURER_ASKS, 60, None, BCBS_SAID, {BCBS_SAID: 60})
    assert said(store, 2) == (*back, 60, DUE, MEDICAID_SAID, {})
    assert said(store, 3) == (*back, 60, DUE, MEDICARE_SAID, {})
    assert said(store, 4) == (*back, 60, None, "Humana Medicare Advantage", {})
    assert said(store, 5) == (*back, 60, None, "Tricare", {})
    assert said(store, 6) == (*back, 60, None, "Humana", {})
    assert said(store, 7) == (*back, 35, None, "the patient", {})
    assert said(store, 8) == (*back, 35, None, "the patient", {BCBS_SAID: 60})
    assert said(store, 9) == ("work_now", "credit_posting_gap", 25, None, BCBS_SAID, {})
    assert said(store, 10) == ("done", refunds.INSURER_ASKS, 60, None, BCBS_SAID, {BCBS_SAID: 60})   # the patient still owes their $20.00
    assert "EMA shows a credit of $40.00 on this claim: Anthem / BCBS paid $60.00 more than it was owed." in of(store, 10)[0]["state_basis"]
    # what each says to do
    words = {n: of(store, n)[0]["state_basis"] for n in range(1, 10)}
    assert words[1] == ("EMA shows a credit of $60.00 on this claim: Anthem / BCBS paid more than it was owed. Nothing to send: it has to ask "
                        "for it, or take it out of a later payment. When it does, check that it takes the right amount, once."), words[1]
    assert words[2].endswith("decide refund or recoupment (owner). Medicaid expects it back by Aug 29, 2026."), words[2]
    assert words[3].endswith("decide refund or recoupment (owner). Medicare expects it back by Aug 29, 2026."), words[3]
    for n in (4, 5):
        assert words[n].endswith("decide refund or recoupment (owner).") and "expects it back" not in words[n], words[n]
    assert words[6].endswith("check what kind of plan it is. A Medicare Advantage or Medicaid plan's money goes back (owner); any other "
                             "insurer has to ask for it."), words[6]
    assert "the patient paid $35.00 more than their share; refund it to them (owner)" in words[7], words[7]
    assert "the patient paid $35.00 more than their share; refund it to them (owner)" in words[8], words[8]
    assert "Anthem / BCBS also paid $60.00 too much: nothing to send for that, it has to ask." in words[8], words[8]
    assert {of(store, n)[0]["payer_group"] for n in (7, 8)} == {"Patient"}


def test_a_credit_two_payers_paid_is_told_apart_by_whose_money_each_part_is(world, tmp_path):
    """A second payer that paid $45.00 on a $20.00 share, beside a first payer that paid once or twice. Until 24 Dec 2026 a credit
    the 835s could not size named one payer for all of it: the insurer for what Medicaid paid too much, or Medicare for its
    supplement's. Each part now goes where its payer's plan says, and no program's dollar is ever in the insurers' part."""
    store, lg = world
    load_all(store, lg, tmp_path, [
        visit(store, 21, BCBS, (60,), second=MEDICAID, second_paid=45),
        visit(store, 22, BCBS, (60,), second=TRICARE, second_paid=45),
        visit(store, 23, BCBS, (60, 60), second=MEDICAID, second_paid=20),            # Medicaid paid just the share
        visit(store, 24, BCBS, (60, 60), second=MEDICAID, second_paid=45),
        visit(store, 25, MEDICARE, (60,), second=MEDICAID, second_paid=45),
        visit(store, 26, MEDICARE, (60, 60), second=SUPP, second_paid=45),
        visit(store, 27, BCBS, (60,), second=AETNA, second_paid=45),
        visit(store, 28, AETNA, (60,), second=MEDICARE, second_paid=45),
        visit(store, 29, MEDICAID, (60,), second=AETNA, second_paid=45),              # Medicaid pays after a member's other insurance
        visit(store, 30, BCBS, (60,), second=UNSAID, second_paid=45),
        visit(store, 31, BCBS, (60,), second=MEDICAID, second_paid=45, patient=20),
        visit(store, 32, MEDICARE, (60,), second=SUPP, second_paid=20, patient=20),   # both paid what they owed: the patient paid the share too
        visit(store, 33, BCBS, (60, 60), second=AETNA, second_paid=45),
    ])
    run(store, today="2026-07-03")
    back = ("work_now", "credit_refund")
    assert said(store, 21) == (*back, 25, DUE, MEDICAID_SAID, {})
    assert said(store, 22) == (*back, 25, None, "Tricare", {})
    assert said(store, 23) == ("done", refunds.INSURER_ASKS, 60, None, BCBS_SAID, {BCBS_SAID: 60})
    assert said(store, 24) == (*back, 25, DUE, MEDICAID_SAID, {BCBS_SAID: 60})
    assert said(store, 25) == (*back, 25, DUE, MEDICAID_SAID, {})
    assert said(store, 26) == (*back, 60, DUE, MEDICARE_SAID, {SUPP_SAID: 25})
    assert said(store, 27) == ("done", refunds.INSURER_ASKS, 25, None, "Aetna", {"Aetna": 25})
    assert said(store, 28) == (*back, 25, DUE, MEDICARE_SAID, {})
    assert said(store, 29) == (*back, 25, DUE, MEDICAID_SAID, {})
    assert said(store, 30) == (*back, 25, None, "Humana", {})
    assert said(store, 31) == (*back, 45, DUE, MEDICAID_SAID, {})
    assert said(store, 32) == (*back, 20, None, "the patient", {})
    assert said(store, 33) == ("done", refunds.INSURER_ASKS, 85, None, BCBS_SAID, {BCBS_SAID: 60, "Aetna": 25})
    # the day is for Medicaid's part alone, and says so
    r, ev = of(store, 31)
    assert "Medicaid KY ($25.00) and the patient ($20.00) paid more than they were owed" in r["state_basis"], r["state_basis"]
    assert r["deadline_basis"].startswith("Medicaid expects its overpayment ($25.00) back within 60 days of finding it"), r["deadline_basis"]
    r, ev = of(store, 26)
    assert r["deadline_basis"].startswith("Medicare expects its overpayment ($60.00) back"), r["deadline_basis"]
    assert ev["own_part"]["ema_cents"] - ev["own_part"]["paid_cents"] == 6000 and "Supplement Test Life also paid $25.00 too much" in r["state_basis"], ev["own_part"]
    # every dollar of every credit is in one part, once
    for n in range(21, 34):
        r, ev = of(store, n)
        asks = (ev.get("insurer_asks") or {}).get("cents") or 0
        assert ev["credit_cents"] == asks + (0 if r["work_state"] == "done" else r["shortfall_cents"]), (n, ev["credit_cents"], asks, r["shortfall_cents"])
        assert sum(c for _n, c, _p in ev["owed_to"]) + ev["patient_over_cents"] == ev["credit_cents"], (n, ev["owed_to"])


# ------------------------------------------------------------------------- a payment made twice, and money taken back since
def test_a_payment_made_twice_that_ema_never_posted_is_an_insurers_to_ask_for_or_a_refund(world, tmp_path):
    """The payer's 835s pay the claim twice and EMA holds one of them. That was a payment to post (or to look into) for the
    billers; it is money paid too much, and never money to get back: the insurer's own is done, a program's goes back, and
    Medicare's day counts from the day its second payment came."""
    store, lg = world
    load_all(store, lg, tmp_path, [visit(store, n, who, (60, 60), patient=20, posted=(0,))
                                   for n, who in enumerate((BCBS, MEDICARE, MEDICAID, TRICARE, SUPP), 1)])
    run(store, today="2026-07-03")
    got = {n: said(store, n, "REMIT_NOT_POSTED") for n in range(1, 6)}
    # (a payment is named as its remittance names the payer)
    assert got[1] == ("done", refunds.INSURER_ASKS, 60, None, BCBS[0], {BCBS[0]: 60}), got[1]
    assert got[2] == ("work_now", "overpaid_refund", 60, "2026-06-02", MEDICARE[0], {}), got[2]          # paid Apr 3, 60 days on
    assert got[3] == ("work_now", "overpaid_refund", 60, "2026-06-02", MEDICAID[0], {}), got[3]
    assert got[4] == ("work_now", "overpaid_refund", 60, None, TRICARE[0], {}), got[4]
    assert got[5] == ("done", refunds.INSURER_ASKS, 60, None, SUPP[0], {SUPP[0]: 60}), got[5]
    assert {r["category"] for r in items(store, "REMIT_NOT_POSTED")} == {"refund"}, "never the billers' payments to post"
    assert not items(store, "CREDIT_BALANCE"), "one item for one dollar"


def test_while_emas_report_is_too_old_the_payments_it_showed_stay_and_are_judged_by_todays_rules(world, tmp_path):
    """The check of payments EMA never posted reads nothing once Production is more than 14 days old. What an earlier analysis listed
    stays on record and is judged by today's rules, on every run: an insurer's own overpayment an earlier release told the
    practice to refund is the insurer's to ask for, a program's still goes back, and a payment to post says how old the report is.
    None of it is put back by the self-check as an item that left with no reason."""
    store, lg = world
    load_all(store, lg, tmp_path, [visit(store, 1, BCBS, (60, 60), patient=20, posted=(0,)), visit(store, 2, TRICARE, (60, 60), patient=20, posted=(0,)),
                                   visit(store, 3, BCBS, (60,), patient=20, posted=())])
    run(store, today="2026-07-03")
    c = store.conn
    # as an earlier release left it: a refund for the owner, with nothing that says whose money it is, and a person's note
    c.execute("""UPDATE findings SET work_state = 'work_now', state_rule = 'overpaid_refund', state_basis = 'refund it (owner)', category = 'fees',
                 hint = 'wait for the takeback, or refund it', evidence = json_set(json_remove(evidence, '$.owed_to', '$.insurer_asks', '$.overpaid_bills'),
                 '$.steps', json_array('Wait for the payer to take it back, or refund it if it asks.'))
                 WHERE signal = 'REMIT_NOT_POSTED' AND patient_control_number IN (?, ?)""", (F.claim_id(1), F.claim_id(2)))
    c.execute("UPDATE findings SET notes = 'asked for the letter' WHERE patient_control_number = ?", (F.claim_id(1),))
    c.execute("UPDATE findings SET hint = ? WHERE patient_control_number = ?", (selfcheck.KEPT_HINT, F.claim_id(3)))
    c.commit()
    for day in ("2026-08-20", "2026-08-21"):
        run(store, today=day)
        assert said(store, 1, "REMIT_NOT_POSTED") == ("done", refunds.INSURER_ASKS, 60, None, BCBS[0], {BCBS[0]: 60}), day
        assert said(store, 2, "REMIT_NOT_POSTED")[:3] == ("work_now", "overpaid_refund", 60), day
        for n in (1, 2):
            r, ev = of(store, n, "REMIT_NOT_POSTED")
            assert (r["category"], r["hint"]) == ("refund", ema_checks.OVERPAID_HINT) and "or refund it if it asks" not in " ".join(ev["steps"]), (r["category"], ev["steps"])
        assert not json.loads(c.execute("SELECT value FROM meta WHERE key = 'ema:wiring'").fetchone()[0]).get("errors"), day
        r, ev = of(store, 3, "REMIT_NOT_POSTED")
        assert (r["work_state"], r["state_rule"]) == ("work_now", "post_payment") and "Jun 30, 2026" in r["state_basis"], r["state_basis"]
        assert "self-check" not in (r["hint"] or ""), r["hint"]
        step = story.explain(c, r["finding_id"], today=day)["next_step"]
        assert "EMA's Production report on file is of Jun 30, 2026" in step["steps"][0], step["steps"]
        assert not c.execute("SELECT COUNT(*) FROM finding_events WHERE kind = 'kept_by_selfcheck'").fetchone()[0], day
        assert c.execute("SELECT notes FROM findings WHERE patient_control_number = ?", (F.claim_id(1),)).fetchone()[0] == "asked for the letter"


def test_a_payment_ema_posted_since_is_not_carried(world, tmp_path):
    """A later report shows the money posted, and is too old itself by the day of the run: the item leaves, as posted."""
    store, lg = world
    load_all(store, lg, tmp_path, [visit(store, 3, BCBS, (60,), patient=20, posted=()), visit(store, 4, AETNA, (60,), patient=20, posted=())])
    run(store, today="2026-07-03")
    assert len(items(store, "REMIT_NOT_POSTED")) == 2
    late = pay(F.link_no(3), f"88{3:04d}00", 60, "99213", svc=SVC, posted=on(122, SVC), payer=BCBS[1], primary=BCBS[1])
    load_all(store, lg, tmp_path, [([late], [])], last=125, ar=False)
    run(store, today="2026-08-20")
    assert [r["patient_control_number"] for r in items(store, "REMIT_NOT_POSTED")] == [F.claim_id(4)]


@pytest.mark.parametrize("second,plan", [("12", refunds.INSURER), ("16", refunds.MEDICARE_ADVANTAGE)], ids=["both_the_insurers_own", "one_of_a_program"])
def test_a_payment_listed_without_its_claims_is_read_by_every_claim_it_paid(world, second, plan, monkeypatch):
    """One payment on two claims, listed by an earlier release that did not say which it paid too much: it is the insurer's own only
    where every claim it paid something on is; a claim it paid nothing on says nothing."""
    from types import SimpleNamespace
    from remitwatch import once
    from remitwatch.codes import normalize_payer
    store, _lg = world
    one = [ln("99213", 100, 60, [("CO", "45", 20), ("PR", "2", 20)], svc=SVC.isoformat())]
    remit(store, trace="88000100", paid_on=on(12, SVC).isoformat(), payer=BCBS[0], claims=[
        {"pcn": F.claim_id(1), "icn": "PCA", "cfi": "12", "lines": one}, {"pcn": F.claim_id(2), "icn": "PCB", "cfi": second, "lines": one},
        {"pcn": F.claim_id(3), "icn": "PCC", "cfi": "MC", "lines": [ln("99213", 100, 0, [("CO", "16", 100)], svc=SVC.isoformat())]}])
    c = store.conn
    tk = c.execute("SELECT transaction_key FROM transactions").fetchone()[0]
    assert len(refunds.payment_bills(c, tk)) == 2 and refunds.payment_bills(c, None) == []
    group, kind_ = normalize_payer(BCBS[0])
    who = {"payer_name": BCBS[0], "payer_group": group, "payer_kind": kind_}
    idx = {}
    for pcn, cfi, cents in c.execute("SELECT patient_control_number, claim_filing_indicator, paid_cents FROM claims"):
        idx.setdefault(str(once._bill(pcn)), []).append(dict(who, claim_filing_indicator=cfi, contract_class=None, paid_cents=cents))
    monkeypatch.setattr(once, "_claim_index", lambda det: idx)
    assert refunds.payment_parts(SimpleNamespace(conn=c), dict(who, transaction_key=tk), {"overpaid_cents": 6000}) == [[BCBS[0], 6000, plan]]


@pytest.mark.parametrize("bills", [True, False], ids=["names_its_claims", "listed_by_an_earlier_release"])
@pytest.mark.parametrize("credit,waits", [(60, True), (20, False), (None, False)], ids=["the_credit_holds_it", "holds_part_of_it", "no_credit"])
def test_a_payment_made_twice_waits_under_the_credit_that_holds_all_of_it(credit, waits, bills):
    """Each overpaid dollar once, also for an item an earlier release listed, which names no claims: the step that sees to it used
    to stop there, and nothing after it ran."""
    from remitwatch import once
    bill = F.claim_id(1)
    base = {"payer_group": "Tricare", "payer_name": "TRICARE EAST", "patient_control_number": bill, "service_date": "2026-03-02", "stale": 0, "status": "open"}
    twice = dict(base, finding_id="T", signal="REMIT_NOT_POSTED", category="refund", shortfall_cents=6000,
                 evidence=json.dumps(dict({"overpaid": True, "overpaid_cents": 6000}, **({"overpaid_bills": [[bill.split("C")[0], 6000]]} if bills else {}))))
    items_, got = [twice], {"T": {"work_state": "work_now", "rule": "overpaid_refund", "state_basis": "refund it"}}
    if credit is not None:
        items_.append(dict(base, finding_id="C", signal="CREDIT_BALANCE", category="refund", shortfall_cents=credit * 100,
                           evidence=json.dumps({"by_835": {"payer_over": {"Tricare": credit * 100}}})))
        got["C"] = {"work_state": "work_now", "rule": "credit_refund", "state_basis": "refund it"}
    once.listed_once(items_, got, today="2026-07-01")
    assert (got["T"].get("listed_under") == "C") == waits, got["T"]


def test_a_fresh_report_judges_every_payment_and_nothing_is_carried(world, tmp_path, monkeypatch):
    """With Production fresh the check itself decides: a payment it no longer lists is not kept on record by its old finding."""
    from remitwatch import detect
    store, lg = world
    load_all(store, lg, tmp_path, [visit(store, 3, BCBS, (60,), patient=20, posted=())])
    run(store, today="2026-07-03")
    asked = []
    monkeypatch.setattr(detect.Detector, "_carry_unposted", lambda self, refunds: asked.append(self.today))
    run(store, today="2026-07-04")
    assert asked == []
    run(store, today="2026-08-20")
    assert asked == ["2026-08-20"]


def test_a_payment_a_newer_remittance_replaced_is_not_carried(world, tmp_path):
    """With Production too old to check, a payment whose remittance a corrected copy replaced leaves the list all the same."""
    store, lg = world
    load_all(store, lg, tmp_path, [visit(store, 3, BCBS, (60,), patient=20, posted=()), visit(store, 4, AETNA, (60,), patient=20, posted=())])
    run(store, today="2026-07-03")
    assert len(items(store, "REMIT_NOT_POSTED")) == 2
    store.conn.execute("UPDATE transactions SET superseded = 1 WHERE transaction_key = (SELECT transaction_key FROM findings WHERE "
                       "signal = 'REMIT_NOT_POSTED' AND patient_control_number = ?)", (F.claim_id(3),))
    store.conn.commit()
    run(store, today="2026-08-20")
    assert [r["patient_control_number"] for r in items(store, "REMIT_NOT_POSTED")] == [F.claim_id(4)]


def test_a_takeback_ema_never_posted_is_only_a_posting_whoever_paid_twice(world, tmp_path):
    """The payer paid twice and took one payment back (a reversal, or money kept from a later check) and EMA holds both: nothing
    is owed back and nothing is left to ask for. The posting is the work, with no day of its own, for an insurer and for
    Medicare alike; and money taken twice stays the billers' to get back. The takeback is the one payer's: beside Medicare's,
    what a supplement paid too much is still the supplement's to ask for, and nothing is Medicare's."""
    store, lg = world
    built = [visit(store, n, who, (60, 60), patient=20) for n, who in ((1, BCBS), (2, MEDICARE), (3, BCBS), (4, MEDICARE))]
    built.append(visit(store, 5, MEDICARE, (60, 60), second=SUPP, second_paid=45))
    for n, who in ((1, BCBS), (2, MEDICARE), (5, MEDICARE)):
        reverse(store, n, who, 60, k=1)
    for n, who in ((3, BCBS), (4, MEDICARE)):
        recoup(store, n, who, 120, k=1)          # both payments taken, where one was due back
    load_all(store, lg, tmp_path, built)
    run(store, today="2026-07-03")
    for n in range(1, 5):
        assert said(store, n)[:4] == ("work_now", "credit_unposted_takeback", 60, None) and not said(store, n)[5], (n, said(store, n))
    got = said(store, 5)
    assert got[:4] == ("work_now", "credit_unposted_takeback", 60, None) and got[5] == {SUPP_SAID: 25}, got
    listed = {r["patient_control_number"] or json.loads(r["evidence"]).get("claim"): (r["category"], r["work_state"], r["shortfall_cents"])
              for r in items(store, "TAKEBACK")}
    assert sorted(listed.values()) == [("fees", "work_now", 6000)] * 2, brief(items(store))


def test_a_takeback_the_same_remittance_gives_back_is_no_posting_to_make(world, tmp_path):
    """BCBS refused four visits, and the remittance of each names its claim in its adjustments. Claim 1's takes $40.00 and gives the same
    $40.00 back on the spot: no money moved, so nothing is there to post. Claim 2's takes $40.00: its steps ask for that to be posted
    in EMA. Claim 3's gives $15.00 of the $40.00 back: $25.00 is there to post. Claim 4's only gives money back: that is no
    takeback."""
    from remitwatch import story
    store, lg = world
    built = []
    for n, moved in ((1, [("WO", 40), ("CS", -40)]), (2, [("WO", 40)]), (3, [("WO", 40), ("WO", -15)]), (4, [("WO", -40)])):
        cid, link = F.claim_id(n), F.link_no(n)
        remit(store, trace=f"88{n:04d}00", paid_on=on(12).isoformat(), payer=BCBS[0], plb=[(rc, cid, c) for rc, c in moved], claims=[
            {"pcn": cid, "icn": f"PC{n}", "cfi": BCBS[2], "status": "4", "lines": [ln("99213", 100, 0, [("CO", "16", 100)], svc=SVC.isoformat())]}])
        built.append(([charge(link, "99213", 100, svc=SVC, primary=BCBS[1]), pay(link, f"88{n:04d}00", 0, "99213", svc=SVC, posted=on(14))],
                      [F.ar_row(claim=cid, link=link, svc=SVC, current=100, aging=on(60))]))
    load_all(store, lg, tmp_path, built)
    run(store, today="2026-07-03")
    asked = {}
    for r in items(store):
        if r["category"] == "denial" and r["work_state"] == "work_now":
            step = " ".join(story.explain(store.conn, r["finding_id"], today="2026-07-03")["next_step"]["steps"])
            asked[claim_no(r)] = "post the takeback in EMA" in step and next(c for c in (40, 25, 15) if f"took back ${c}.00" in step)
    assert asked == {1: False, 2: 40, 3: 25, 4: False}, asked


# ------------------------------------------------------------------------------------------------- the day it is due back
def test_the_sixty_days_count_from_the_first_report_that_showed_it_and_never_start_again(world, tmp_path):
    """Until 24 Dec 2026 the 60 days were counted from the newest report, so the day moved on every week and never came. They
    count from the first report that showed the credit, and hold still while later reports and runs still show it."""
    store, lg = world
    built = [visit(store, 1, MEDICARE, (60, 60), patient=20), visit(store, 2, MEDICAID, (60, 60), patient=20)]
    load_all(store, lg, tmp_path, built, last=60)              # a report that reaches May 1
    run(store, today="2026-05-04")
    first = {n: of(store, n) for n in (1, 2)}
    assert {n: (r["appeal_deadline"], ev["found_on"], ev["ema_as_of"]) for n, (r, ev) in first.items()} == {
        n: ("2026-06-30", "2026-05-01", "2026-05-01") for n in (1, 2)}
    for last, today in ((95, "2026-06-08"), (120, "2026-07-03")):
        load_all(store, lg, tmp_path, built, last=last, ar=False)        # each week's report shows it again
        run(store, today=today)
        for n in (1, 2):
            r, ev = of(store, n)
            assert ev["ema_as_of"] > "2026-05-01", ev["ema_as_of"]
            assert (r["finding_id"], r["appeal_deadline"], ev["found_on"]) == (first[n][0]["finding_id"], "2026-06-30", "2026-05-01"), (n, today)
    r, _ev = of(store, 1)
    assert (r["work_state"], r["state_rule"]) == ("work_now", "credit_refund"), "past its day it is still to send back, never closed"
    assert "Medicare expects it back by Jun 30, 2026." in r["state_basis"], r["state_basis"]


# ------------------------------------------------------------------------------------------------- the patient's own money
def answers_twice(store, n, *, second=20, on_paper=False, patient=60):
    """Claim n, $200.00 allowed $120.00: Medicare first left a $60.00 deductible, which the patient paid; then it took that answer back
    and paid $96.00, leaving $24.00, of which the supplement paid `second`. EMA posted every step."""
    cid, link, day = F.claim_id(n), F.link_no(n), SVC.isoformat()
    names = {"primary": MEDICARE[1], "secondary": SUPP[1]}
    steps = [("1", 60, 60, 12), ("22", -60, -60, 40), ("1", 96, 24, 40)]
    rows = [charge(link, "99214", 200, svc=SVC, contractual=80, pat_paid=patient, **names)]
    for i, (status, paid, share, after) in enumerate(steps):
        sign = -1 if status == "22" else 1
        remit(store, trace=f"88{n:04d}{0 if i == 0 else 1:02d}", paid_on=on(after).isoformat(), payer=MEDICARE[0], claims=[
            {"pcn": cid, "icn": f"MC{n}{min(i, 1) if status != '22' else 0:02d}", "cfi": "MB", "status": status, "lines": [
                ln("99214", 200 * sign, paid, [("CO", "45", 80 * sign), ("PR", "1" if i < 2 else "2", share)], svc=day)]}])
        rows.append(pay(link, f"88{n:04d}{0 if i == 0 else 1:02d}", paid, "99214", svc=SVC, posted=on(after + 2), payer=MEDICARE[1], **names))
    if not on_paper:
        remit(store, trace=f"89{n:04d}00", paid_on=on(55).isoformat(), payer=SUPP[0], claims=[
            {"pcn": cid, "icn": f"SC{n}", "status": "2", "cfi": "MB", "lines": [ln("99214", 200, second, [("OA", "23", 200 - second)], svc=day)]}])
    rows.append(pay(link, f"89{n:04d}00", second, "99214", svc=SVC, posted=on(57), payer=SUPP[1], **names))
    return rows, [F.ar_row(claim=cid, link=link, svc=SVC, current=0, aging=on(60))]


@pytest.mark.parametrize("on_paper", [False, True], ids=["supplement-on-an-835", "supplement-on-paper"])
def test_a_patient_who_paid_more_than_their_newest_share_is_owed_their_own_money_and_no_payer_is_named(world, tmp_path, on_paper):
    """The patient paid $60.00 when Medicare's first answer left it to them. Medicare then took that answer back, paid more and left
    $24.00, and the supplement paid $20.00 of it: the patient owes $4.00, so $56.00 is theirs. The item used to name Medicare, with
    its 60 days, for money the patient paid. The newest share names whose money it is, and what the second insurer paid of it
    comes off it; no payer is named, asked or due anything. A remittance for the supplement's payment changes nothing."""
    from remitwatch import routes, story
    store, lg = world
    load_all(store, lg, tmp_path, [answers_twice(store, 1, on_paper=on_paper)])
    run(store, today="2026-07-03")
    r, ev = of(store, 1)
    assert said(store, 1) == ("work_now", "credit_refund", 56, None, "the patient", {}), (said(store, 1), r["state_basis"])
    assert (r["payer_group"], ev["patient_over_cents"], ev["insurance_over_cents"]) == ("Patient", 5600, 0), ev
    assert r["deadline_basis"] is None and r["legal_deadline"] is None and "expects it back" not in r["state_basis"], r["state_basis"]
    assert "refund it to them (owner)" in r["state_basis"] and "Medicare" not in r["state_basis"], r["state_basis"]
    ex = story.explain(store.conn, r["finding_id"], today="2026-07-03")
    step = " ".join([ex["next_step"]["action"], *ex["next_step"]["steps"]])
    assert "patient" in step and "recoup" not in step and "Medicare" not in ex["next_step"]["action"], step
    assert routes.card(store.conn, r["finding_id"], explain=ex, today="2026-07-03") is None, "no payer to call or write to"


def test_a_patient_who_paid_less_than_the_new_share_is_owed_nothing(world, tmp_path):
    """The control: with the supplement paying nothing of the $24.00, $36.00 of the patient's $60.00 is theirs, never the $60.00."""
    store, lg = world
    load_all(store, lg, tmp_path, [answers_twice(store, 1, second=0.01), answers_twice(store, 2, second=20, patient=4)])
    run(store, today="2026-07-03")
    assert said(store, 1)[:3] == ("work_now", "credit_refund", 36.01), said(store, 1)
    assert not [r for r in items(store, "CREDIT_BALANCE") if r["patient_control_number"] == F.claim_id(2)], brief(items(store))


def test_a_reversal_undoes_only_the_answer_whose_number_it_carries(world, tmp_path):
    """The payer paid twice and reversed the second payment by its own claim number: the first answer still stands and still says the
    patient's share ($20.00), so a patient who paid $55.00 is owed $35.00, and the takeback is the posting to make beside it."""
    store, lg = world
    built = [visit(store, 1, BCBS, (60, 60), patient=55)]
    reverse(store, 1, BCBS, 60, k=1)
    load_all(store, lg, tmp_path, built)
    run(store, today="2026-07-03")
    r, ev = of(store, 1)
    assert said(store, 1) == ("work_now", "credit_refund", 35, None, "the patient", {}), (said(store, 1), r["state_basis"])
    assert (ev["patient_share_835_cents"], ev["patient_over_cents"]) == (2000, 3500), ev


def test_a_share_the_payer_left_and_then_took_back_says_nothing_of_what_the_patient_owes(world, tmp_path):
    """The payer's first answer paid $60.00 and left $20.00 to the patient. A second one paid $44.00 and left $36.00, and the payer took it
    back by its own claim number. The first still stands, so a patient who paid $55.00 is owed $35.00, never $19.00."""
    store, lg = world
    built = [visit(store, 1, BCBS, (60,), patient=55)]
    for k, (status, sign) in enumerate((("1", 1), ("22", -1))):
        remit(store, trace=f"84000{k}00", paid_on=on(30 + 20 * k).isoformat(), payer=BCBS[0], claims=[
            {"pcn": F.claim_id(1), "icn": "PC1Z", "cfi": BCBS[2], "status": status, "lines": [
                ln("99213", 100 * sign, 44 * sign, [("CO", "45", 20 * sign), ("PR", "2", 36 * sign)], svc=SVC.isoformat())]}])
    load_all(store, lg, tmp_path, built)
    run(store, today="2026-07-03")
    assert said(store, 1) == ("work_now", "credit_refund", 35, None, "the patient", {}), (said(store, 1), of(store, 1)[0]["state_basis"])


def test_money_another_insurer_took_back_pays_nothing_of_the_patients_share(world, tmp_path):
    """Three claims whose patient paid exactly the $20.00 the payer left them, beside another insurer's payment that it took back since,
    which EMA never posted. Claim 1: Blue Cross paid first and took it back, and Aetna, whose claim it was, paid twice. Claim 2:
    Medicare's supplement paid the share and took it back. Neither patient is owed anything: the money taken back paid nothing of
    their share. (It read as if it had, so the patient's own $20.00 was to be refunded to them, and $20.00 less was Aetna's.)
    Claim 3 is claim 1 with $15.00 more of Blue Cross's in EMA, a paper check nobody took back: that did pay $15.00 of the share."""
    store, lg = world
    day, adj, built = SVC.isoformat(), [("CO", "45", 20), ("PR", "2", 20)], []
    for n in (1, 3):
        cid, link, names = F.claim_id(n), F.link_no(n), {"primary": BCBS[1], "secondary": AETNA[1]}
        rows = [charge(link, "99213", 100, svc=SVC, contractual=20, pat_paid=20, **names)]
        for k, (who, icn, paid, after) in enumerate(((BCBS, "P", 60, 12), (BCBS, "P", -60, 30), (AETNA, "S", 60, 35), (AETNA, "T", 60, 40))):
            sign = -1 if paid < 0 else 1
            remit(store, trace=f"88{n:04d}{k:02d}", paid_on=on(after).isoformat(), payer=who[0], claims=[
                {"pcn": cid, "icn": f"{icn}{n}", "cfi": who[2], "status": "1" if sign > 0 else "22", "lines": [
                    ln("99213", 100 * sign, paid, [(g, c, a * sign) for g, c, a in adj], svc=day)]}])
            if paid > 0:
                rows.append(pay(link, f"88{n:04d}{k:02d}", paid, "99213", svc=SVC, posted=on(after + 2), payer=who[1], **names))
        if n == 3:
            rows.append(pay(link, "PAPER3", 15, "99213", svc=SVC, posted=on(45), payer=BCBS[1], **names))
        built.append((rows, [F.ar_row(claim=cid, link=link, svc=SVC, current=0, aging=on(60))]))
    built.append(visit(store, 2, MEDICARE, (60,), second=SUPP, second_paid=20, patient=20))
    remit(store, trace=f"87{2:04d}00", paid_on=on(60).isoformat(), payer=SUPP[0], claims=[
        {"pcn": F.claim_id(2), "icn": "SC200", "cfi": SUPP[2], "status": "22", "lines": [ln("99213", -100, -20, [("OA", "23", -80)], svc=day)]}])
    load_all(store, lg, tmp_path, built)
    run(store, today="2026-07-03")
    r, ev = of(store, 1)
    assert said(store, 1)[:4] == ("work_now", "credit_unposted_takeback", 60, None) and said(store, 1)[5] == {"Aetna": 60}, r["state_basis"]
    assert ev["patient_over_cents"] == 0, ev
    r, ev = of(store, 2)
    assert said(store, 2)[:4] == ("work_now", "credit_unposted_takeback", 20, None) and not said(store, 2)[5], (said(store, 2), r["state_basis"])
    assert said(store, 3) == ("work_now", "credit_refund", 15, None, "the patient", {"Aetna": 60}), (said(store, 3), of(store, 3)[0]["state_basis"])


@pytest.mark.parametrize("paid_on_it", [False, True], ids=["nobody-answered-it", "medicare-paid-it"])
def test_a_line_entered_and_taken_back_changes_nobodys_part(world, tmp_path, paid_on_it):
    """Medicare paid $60.00 twice and kept $45.00 of the second payment, by an adjustment naming the claim that EMA never posted; the patient
    paid $33.00 of a $20.00 share. Claim 1 has that and nothing more: $15.00 is Medicare's, $13.00 the patient's and $45.00 a
    posting. Claim 2 has a second visit code as well, entered in EMA and taken off again, that no payer ever answered: the same
    parts, never $40.00 and $33.00. Where Medicare had paid that code before EMA took it off, its remittance says so, and the
    parts are the same: what is left over is EMA's posting to fix."""
    store, lg = world
    day, built = SVC.isoformat(), []
    for n in (1, 2):
        cid, link = F.claim_id(n), F.link_no(n)
        rows = [charge(link, "99213", 100, svc=SVC, contractual=20, pat_paid=33, primary=MEDICARE[1])]
        if n == 2:
            rows += [charge(link, "99214", c, svc=SVC, primary=MEDICARE[1]) for c in (160, -160)]
        for i in (0, 1):
            lines = [ln("99213", 100, 60, [("CO", "45", 20), ("PR", "2", 20)], svc=day)]
            if paid_on_it and n == 2 and not i:
                lines.append(ln("99214", 160, 90, [("CO", "45", 70)], svc=day))
                rows.append(pay(link, f"88{n:04d}{i:02d}", 90, "99214", svc=SVC, posted=on(14), payer=MEDICARE[1], primary=MEDICARE[1]))
            remit(store, trace=f"88{n:04d}{i:02d}", paid_on=on(12 + 20 * i).isoformat(), payer=MEDICARE[0], plb=[("J1", cid, 45)] if i else [],
                  claims=[{"pcn": cid, "icn": f"PC{n}{i:02d}", "cfi": "MB", "lines": lines}])
            rows.append(pay(link, f"88{n:04d}{i:02d}", 60, "99213", svc=SVC, posted=on(14 + 20 * i), payer=MEDICARE[1], primary=MEDICARE[1]))
        built.append((rows, [F.ar_row(claim=cid, link=link, svc=SVC, current=0, aging=on(60))]))
    load_all(store, lg, tmp_path, built)
    run(store, today="2026-07-03")
    parts = {}
    for n in (1, 2):
        r, ev = of(store, n)
        parts[n] = (said(store, n)[:5], ev["insurance_over_cents"], ev["patient_over_cents"])
    assert parts[1] == (("work_now", "credit_refund", 28, DUE, MEDICARE_SAID), 1500, 1300), parts[1]
    assert parts[2] == parts[1], (parts, of(store, 2)[0]["state_basis"])


def test_an_answer_medicare_took_back_makes_no_money_of_medicares(world, tmp_path):
    """Medicare paid $60.00 and left $20.00, and the supplement paid $45.00 on it: $25.00 too much, the supplement's to ask for. Medicare
    then answered again, $44.00 with $36.00 left, and took that answer back by its own claim number. Its first answer is the one
    that stands, and all it paid by it was owed: nothing is Medicare's, and no day is named. (Read against the answer it took
    back, $16.00 of its payment was too much, due in 60 days.)"""
    store, lg = world
    built = [visit(store, 1, MEDICARE, (60,), second=SUPP, second_paid=45)]
    for k, (status, sign) in enumerate((("1", 1), ("22", -1))):
        remit(store, trace=f"85000{k}00", paid_on=on(30 + 20 * k).isoformat(), payer=MEDICARE[0], claims=[
            {"pcn": F.claim_id(1), "icn": "PC1Z", "cfi": "MB", "status": status, "lines": [
                ln("99213", 100 * sign, 44 * sign, [("CO", "45", 20 * sign), ("PR", "2", 36 * sign)], svc=SVC.isoformat())]}])
    load_all(store, lg, tmp_path, built)
    run(store, today="2026-07-03")
    assert said(store, 1) == ("done", refunds.INSURER_ASKS, 25, None, SUPP_SAID, {SUPP_SAID: 25}), (said(store, 1), of(store, 1)[0]["state_basis"])


# ------------------------------------------------------------------- a patient who paid for what the payer put on the practice
def refused(store, n, who=BCBS, code="96904", carc="96", charged=90, *, paid=60, off=(), copay=0, on_visit=0, again=None, own=0, paper=None):
    """Claim n: `who` refuses `code` (CO-`carc`, on day 12) and the patient pays `paid` for it, so EMA's line is closed. `off`: EMA's
    write-downs of the line, each (dollars, by contract or the reason posted as contractual, the day posted). `copay`: the same
    claim holds a visit allowed $80.00, of which the payer left that copay to the patient, who paid `on_visit` on it. `own`: so
    much of the refused service itself the payer left to the patient. `again`: a later answer that puts so much on the patient.
    `paper`: the day EMA posted a later answer of the payer at $0, under a check no remittance on file carries."""
    cid, link, day, who_ema = F.claim_id(n), F.link_no(n), SVC.isoformat(), {"primary": who[1]}
    lines = [ln(code, charged, 0, [("CO", carc, charged - own)] + ([("PR", "3", own)] if own else []), svc=day)]
    rows = [charge(link, code, charged, svc=SVC, pat_paid=paid, **who_ema),
            pay(link, f"88{n:04d}00", 0, code, svc=SVC, posted=on(14), payer=who[1], reason=f"CO-{carc}", **who_ema)]
    if copay:
        lines.insert(0, ln("99213", 100, 80 - copay, [("CO", "45", 20), ("PR", "3", copay)], svc=day))
        rows += [charge(link, "99213", 100, svc=SVC, contractual=20, pat_paid=on_visit, **who_ema),
                 pay(link, f"88{n:04d}00", 80 - copay, "99213", svc=SVC, posted=on(14), payer=who[1], **who_ema)]
    remit(store, trace=f"88{n:04d}00", paid_on=on(12).isoformat(), payer=who[0], claims=[
        {"pcn": cid, "icn": f"PC{n}", "cfi": who[2], "status": "1" if 0 < copay < 80 else "4", "lines": lines}])
    if again:
        remit(store, trace=f"88{n:04d}01", paid_on=on(40).isoformat(), payer=who[0], claims=[
            {"pcn": cid, "icn": f"PC{n}A", "cfi": who[2],
             "lines": [ln(code, charged, 0, [("CO", "45", charged - again), ("PR", "1", again)], svc=day)]}])
    if paper:
        rows.append(pay(link, f"66{n:04d}77", 0, code, svc=SVC, posted=paper, payer=who[1], **who_ema))
    for dollars, by_contract, posted in off:
        why = by_contract if isinstance(by_contract, str) else "CO-45" if by_contract else "CO-96"
        rows.append(F.production_row(link=link, cpt=code, reason=why, svc=SVC, posted=posted,
                                     payer=who[1], **{"contractual" if by_contract else "noncontractual": dollars}, **who_ema))
    return rows, []


def refusal(store, n):
    """The item of claim n's refused service: (state, rule, dollars), and the item."""
    got = [r for r in items(store) if r["patient_control_number"] == F.claim_id(n) and r["category"] in ("denial", "bundling")]
    assert len(got) == 1, (n, brief(items(store)))
    return (got[0]["work_state"], got[0]["state_rule"], (got[0]["shortfall_cents"] or 0) / 100), got[0]


PATIENTS_OWN = ("work_now", "patient_paid_co")


def test_what_a_patient_paid_for_a_service_the_payer_put_on_the_practice_is_their_own_money(world, tmp_path, site):
    """Three refusals the payer put on the practice (CO) and the patient paid: a scan not covered, part of its price taken off beside
    it; one refused for medical necessity and paid in full; and one refused so whose EMA line was written down by contract. It is
    the patient's own money, never money a payer owes: off the billers' list, on the refunds list at what they paid, with no day,
    and the words say what decides it. It used to stand on the Worklist as 'appeal it, or refund the patient', at the payer's price."""
    from remitwatch import routes, selfcheck, story
    store, lg = world
    load_all(store, lg, tmp_path, [refused(store, 1, off=[(30, False, on(14))]),
                                   refused(store, 2, code="11102", carc="50", charged=150, paid=150),
                                   refused(store, 3, code="11102", carc="50", charged=150, paid=110, off=[(40, True, on(14))])])
    run(store, today="2026-07-03")
    ids = {}
    for n, dollars in ((1, 60), (2, 150), (3, 110)):
        got, r = refusal(store, n)
        ids[r["finding_id"]] = n
        assert got == (*PATIENTS_OWN, dollars), (n, got, r["state_basis"])
        assert refunds.PATIENT_AGREED in r["state_basis"] and f"${dollars:.2f}" in r["state_basis"], r["state_basis"]
        assert "appeal" not in r["state_basis"] and len(r["state_basis"]) < 300, r["state_basis"]
        assert not [r[k] for k in ("appeal_deadline", "legal_deadline", "closes_on", "deadline_basis", "late_until") if r[k]], dict(r)
        assert selfcheck.expected_value(dict(r), {})[0] == 0, "a refund question is no money to recover"
        ex = story.explain(store.conn, r["finding_id"], today="2026-07-03")
        step = ex["next_step"]
        assert refunds.PATIENT_AGREED in step["action"] and "refunds" in step["who"] and "build_packet" not in step["buttons"], step
        assert not step["appeal_ok"] and "appeal" not in " ".join([step["action"], *step["steps"], ex["verdict"]["sentence"]]).lower(), step
        assert routes.card(store.conn, r["finding_id"], explain=ex, today="2026-07-03") is None, "no payer to call or write to"
    c = site()
    r = listed(c, dict(category=MONEY, status="all", state="todo,followup_due", sort="likely"))
    assert r["total"] == 0, r["items"]
    box = c.get("/api/ema/today").json()["other"]["refund"]
    assert (box["n"], box["cents"], box["dated_n"]) == (3, 32000, 0), box
    assert sorted(ids[x["finding_id"]] for x in listed(c, box["go"])["items"]) == [1, 2, 3]


def test_a_visits_own_copay_beside_a_refused_add_on_or_tracking_code_is_no_refund(world, tmp_path):
    """The payer left the whole $80.00 of the visit to the patient (a copay) and refused the other line as part of the visit
    (CO-97), so its remittance paid nothing. What the patient paid up to that share is their copay, wherever EMA posted it: done
    where $16.00 of it is on a procedure's add-on (claim 2), and no item at all beside a visit's add-on code (1) or a tracking code
    billed at a cent (3), which nobody works. Beyond the share it was paid for the refused line, and only that is asked about:
    $30.00 on the add-on (4), $150.00 on a biopsy (5), the whole charge or not. A biopsy nobody paid stays the billers' work,
    whatever copay was paid beside it (6). The same where the payer paid the visit and left a $25.00 copay beside a procedure's
    refused add-on: no more than the copay paid (7), and $16.00 on the add-on beside it (8). Where the payer left $20.00 of the
    refused biopsy itself to the patient, who paid all $150.00, the $20.00 are theirs to pay and the $130.00 beyond them are not (9)."""
    store, lg = world
    add_on, biopsy = dict(code="11103", carc="97", charged=30, copay=80), dict(code="11102", carc="97", charged=150, copay=80)
    load_all(store, lg, tmp_path, [
        refused(store, 1, code="G2211", carc="97", charged=16, copay=80, paid=0, on_visit=80, off=[(16, True, on(14))]),
        refused(store, 2, paid=16, on_visit=64, off=[(14, True, on(14))], **add_on),
        refused(store, 3, code="99024", carc="97", charged=0.01, paid=0, off=[(0.01, True, on(14))], copay=80, on_visit=80),
        refused(store, 4, paid=30, on_visit=80, **add_on), refused(store, 5, paid=150, on_visit=80, **biopsy),
        refused(store, 6, paid=0, on_visit=80, off=[(150, True, on(14))], **biopsy),
        refused(store, 7, code="11103", carc="97", charged=30, paid=16, copay=25, on_visit=9, off=[(14, False, on(14))]),
        refused(store, 8, code="11103", carc="97", charged=30, paid=16, copay=25, on_visit=25, off=[(14, False, on(14))]),
        refused(store, 9, paid=150, on_visit=80, own=20, **biopsy)])
    run(store, today="2026-05-04")
    assert not [r for r in items(store) if r["patient_control_number"] in (F.claim_id(1), F.claim_id(3))]
    for n, code, copay in ((2, "11103", 80), (7, "11103", 25)):
        got, r = refusal(store, n)
        assert got[:2] == ("done", "moved_to_patient"), (n, got, r["state_basis"])
        assert f"${copay}.00 to the patient on 99213 and refused only {code} (CO-97), so nothing goes back" in r["state_basis"], r["state_basis"]
        assert len(r["state_basis"]) < 300, r["state_basis"]
    for n, dollars, beyond in ((4, 30, ""), (5, 150, ""), (9, 130, " beyond the $20.00 the payer left to them,")):
        got, r = refusal(store, n)
        assert got == (*PATIENTS_OWN, dollars), (n, got, r["state_basis"])
        assert f"paid ${dollars:.2f}{beyond} for a service" in r["state_basis"], r["state_basis"]
        assert refunds.PATIENT_AGREED in r["state_basis"], r["state_basis"]
    got, r = refusal(store, 6)
    assert got[0] == "work_now" and got[1] not in refunds.REFUND_RULES, (got, r["state_basis"])
    got, r = refusal(store, 8)
    assert got == (*PATIENTS_OWN, 16) and "beyond" not in r["state_basis"], (got, r["state_basis"])


def test_a_patient_who_paid_the_price_emas_posting_or_the_payers_later_answer_left_them_is_no_refund(world, tmp_path):
    """A scan refused as not covered (CO-96). Claim 1: EMA then posted a later answer of the payer that no remittance here carries,
    which wrote $30.00 of the $90.00 down by contract, and the patient paid the $60.00 it left. Claim 2: the payer answered again
    and put the $60.00 on the deductible. Both are done. The question stays where that does not say so: claim 3, $20.00 written
    down and $10.00 taken off for another reason; claim 4, the write-down was posted before the refusal, for an answer the refusal
    took back; claim 5, it came with the refusal's own check, so no later answer gave a price; claim 6, the later answer's
    write-down is itself a refusal (CO-97) posted as contractual."""
    store, lg = world
    late = on(40)
    load_all(store, lg, tmp_path, [refused(store, 1, off=[(30, True, late)], paper=late), refused(store, 2, off=[(30, True, on(42))], again=60),
                                   refused(store, 3, off=[(20, True, late), (10, False, late)], paper=late),
                                   refused(store, 4, off=[(30, True, on(5))], paper=late), refused(store, 5, off=[(30, True, on(14))]),
                                   refused(store, 6, off=[(20, True, late), (10, "CO-97", late)], paper=late)])
    run(store, today="2026-07-03")
    got, r = refusal(store, 1)
    assert got[:2] == ("done", "moved_to_patient") and "$30.00 written down by contract" in r["state_basis"], (got, r["state_basis"])
    assert "not on a remittance here" in r["state_basis"], r["state_basis"]
    assert "nothing goes back" in r["state_basis"] and len(r["state_basis"]) < 300, r["state_basis"]
    assert not [r for r in items(store) if r["patient_control_number"] == F.claim_id(2) and r["work_state"] == "work_now"], brief(items(store))
    for n in (3, 4, 5, 6):
        got, r = refusal(store, n)
        assert got == (*PATIENTS_OWN, 60), (n, got, r["state_basis"])


def test_a_visit_in_credit_says_nothing_of_the_refused_service_beside_it(world, tmp_path):
    """Two claims refused whole, a visit and a biopsy, whose patient paid $40.00 more than the visit's charge. Nobody paid for claim 1's
    biopsy: it stays the billers' work, and nothing is a refund while it is open. Claim 2's patient paid the biopsy too: those
    $150.00 are theirs unless they had agreed, and the visit's money is not in them, since the credit item has its $40.00."""
    store, lg = world
    built, day = [], SVC.isoformat()
    for n in (1, 2):
        cid, link, names = F.claim_id(n), F.link_no(n), {"primary": BCBS[1]}
        remit(store, trace=f"88{n:04d}00", paid_on=on(12).isoformat(), payer=BCBS[0], claims=[
            {"pcn": cid, "icn": f"PC{n}", "cfi": BCBS[2], "status": "4", "lines": [
                ln("99213", 100, 0, [("CO", "50", 100)], svc=day), ln("11102", 150, 0, [("CO", "50", 150)], svc=day)]}])
        built.append(([charge(link, "99213", 100, svc=SVC, pat_paid=140, **names),
                       charge(link, "11102", 150, svc=SVC, pat_paid=150 if n == 2 else 0, **names),
                       pay(link, f"88{n:04d}00", 0, "99213", svc=SVC, posted=on(14), payer=BCBS[1], **names),
                       pay(link, f"88{n:04d}00", 0, "11102", svc=SVC, posted=on(14), payer=BCBS[1], **names)],
                      [F.ar_row(claim=cid, link=link, svc=SVC, current=0 if n == 2 else 150, aging=on(60))]))
    load_all(store, lg, tmp_path, built)
    run(store, today="2026-07-03")
    got = {n: refusal(store, n) for n in (1, 2)}
    assert got[1][0][:2] == ("work_now", "open") and "owed this back" not in got[1][1]["state_basis"], (got[1][0], got[1][1]["state_basis"])
    assert got[2][0] == (*PATIENTS_OWN, 150), (got[2][0], got[2][1]["state_basis"])
    assert said(store, 2)[:3] == ("work_now", "credit_refund", 40), said(store, 2)
    assert [claim_no(r) for r in items(store, "CREDIT_BALANCE")] == [2], brief(items(store))


# ------------------------------------------------------------------------------------------------- the parts of one credit
def test_a_takeback_comes_off_its_own_payers_part_and_a_doubt_off_the_insurers(world):
    """A credit of $90.00: Medicare's $60.00 and an insurer's $30.00. With Medicare's $60.00 already taken back and never posted, what is
    left is the insurer's to ask for, and nothing goes back. With $30.00 of it explained by nobody, the insurer's part is what gives:
    Medicare's $60.00 still goes back whole."""
    from remitwatch import once
    parts = [[MEDICARE_SAID, 6000, refunds.MEDICARE], [BCBS_SAID, 3000, refunds.INSURER]]
    assert refunds.split(parts, 9000) == ([[BCBS_SAID, 3000]], [[MEDICARE_SAID, 6000, refunds.MEDICARE]])
    assert refunds.split(parts, 3000, {once.company_shown(MEDICARE_SAID): 6000}) == ([[BCBS_SAID, 3000]], [])
    assert refunds.split(parts, 6000) == ([], [[MEDICARE_SAID, 6000, refunds.MEDICARE]])


def test_an_insurer_named_for_a_credit_never_takes_a_programs_money_as_its_own():
    """Neither payer has a remittance on file. EMA holds $60.00 from an insurer and $50.00 from Medicare, $30.00 more than was owed, and
    the rules name the insurer. Medicare's money goes back first: the whole $30.00 is Medicare's part, never the insurer's to
    ask for. A credit of $70.00 is Medicare's $50.00 and the insurer's $20.00."""
    import sqlite3
    import types

    from remitwatch import once
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE ema_line_payments (link INTEGER, payer_group TEXT, payer TEXT, ins_paid INTEGER)")
    conn.executemany("INSERT INTO ema_line_payments VALUES (1,?,?,?)", [(BCBS_SAID, BCBS[1], 6000), (MEDICARE_SAID, MEDICARE[1], 5000)])
    det, plans = types.SimpleNamespace(conn=conn), {BCBS_SAID: refunds.INSURER, MEDICARE_SAID: refunds.MEDICARE}
    for over, parts in ((3000, [[MEDICARE_SAID, 3000, refunds.MEDICARE]]),
                        (7000, [[BCBS_SAID, 2000, refunds.INSURER], [MEDICARE_SAID, 5000, refunds.MEDICARE]])):
        got = once.credit_split(det, 1, [("B1", SVC.isoformat(), "99213")], (BCBS_SAID, BCBS[1]), over, plans)
        assert got is not None and (got[0], got[1]) == (parts, None), (over, got)
    conn.close()


# ---------------------------------------------------------------------------------- a claim's own item that turns out paid twice
@pytest.mark.parametrize("payer, state, due", [
    (("ANTHEM", "ANTHM"), ("done", refunds.INSURER_ASKS), None),
    (("KENTUCKY MEDICAID", "KYMCD"), ("work_now", "possible_overpayment"), "2026-07-19"),          # 60 days from the second payment
    (("HUMANA MEDICARE ADVANTAGE", "HUMMA"), ("work_now", "possible_overpayment"), None)], ids=["insurer", "medicaid", "advantage"])
def test_a_short_payment_the_payer_made_twice_is_money_paid_too_much_with_no_day_to_appeal(tmp_path, kind, payer, state, due):
    """The payer paid a visit short of its own usual rate and paid it again: together $74.00 more than it owes once. The item was
    an underpayment with a day to appeal. It is by whose money it is now: an insurer's own is done, and a program's is a
    refund with the day its law sets, or none; never the window to appeal the short payment."""
    from tests.review3.r3helpers import clm, sv
    from tests.test_features import clean_visits
    from tests.test_takebacks_and_recoveries import World
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99213", "156.00", "94.00"), "20260301", payer=payer[0], payer_id=payer[1])
    short = clm("CB0000800C017", "1", "156.00", "74.00", sv("99213", "156.00", "74.00", 1, "CAS*PR*3*2.00~CAS*CO*45*80.00~", allowed="76.00"),
                payer_ctl="PC800")
    for _ in range(2):
        w.remit([short], "20260520", payer=payer[0], payer_id=payer[1])
    w.run("r1")
    (r,) = w.rows("signal='UNDERPAID_VS_OWN_RATE' AND COALESCE(stale,0)=0")
    assert (r["work_state"], r["state_rule"]) == state, (r["state_rule"], r["state_basis"])
    assert (r["appeal_deadline"], r["legal_deadline"], r["closes_on"]) == (due, None, None), (r["appeal_deadline"], r["deadline_basis"])
    asks = json.loads(r["evidence"]).get("insurer_asks")
    assert (asks or {}).get("cents") == (7400 if state[0] == "done" else None), asks
    assert ("Medicaid expects it back by Jul 19, 2026." in r["state_basis"]) == bool(due), r["state_basis"]
    assert (r["deadline_basis"] or "").startswith("Medicaid expects its overpayment ($74.00) back") == bool(due), r["deadline_basis"]
    w.store.close()


# ------------------------------------------------------------------------------------------------ nobody named, or EMA's posting
def three(store, n, third, *, second=20, amount=30, contractual=20):
    """Claim n: BCBS pays its $60.00 and leaves $20.00; Aetna pays `second` of it and `third` pays `amount`."""
    rows, ar = visit(store, n, BCBS, (60,), second=AETNA, second_paid=second, contractual=contractual)
    remit(store, trace=f"85{n:04d}00", paid_on=on(35).isoformat(), payer=third[0], claims=[
        {"pcn": F.claim_id(n), "icn": f"TC{n}", "status": "3", "cfi": third[2],
         "lines": [ln("99213", 100, amount, [("OA", "23", 100 - amount)], svc=SVC.isoformat())]}])
    rows.append(pay(F.link_no(n), f"85{n:04d}00", amount, "99213", svc=SVC, posted=on(37), payer=third[1], primary=BCBS[1], secondary=AETNA[1]))
    return rows, ar


CIGNA = ("CIGNA TEST", "Cigna", "12")


def test_where_no_one_payer_can_be_named_the_careful_plan_decides_and_no_day_is_given_to_nobody(world, tmp_path):
    """Two insurers beside the first payer hold more than the share between them, and nothing shows which one paid too much. Where
    each has to ask for its own money, which one it was is its own to say: done, under both names. Where one of them is Medicaid
    it is a refund to look into, and since nobody is named, no day."""
    store, lg = world
    load_all(store, lg, tmp_path, [three(store, 1, CIGNA), three(store, 2, MEDICAID)])
    run(store, today="2026-07-03")
    r, ev = of(store, 1)
    assert (r["work_state"], r["state_rule"], r["shortfall_cents"], r["appeal_deadline"]) == ("done", refunds.INSURER_ASKS, 3000, None), r["state_basis"]
    assert ev["insurer_asks"]["cents"] == 3000 and "BCBS" not in r["payer_name"] and {"Aetna", "Cigna"} == set(r["payer_name"].split(" or ")), \
        (r["payer_name"], ev["insurer_asks"])
    r, ev = of(store, 2)
    assert (r["work_state"], r["state_rule"], r["shortfall_cents"], r["appeal_deadline"]) == ("work_now", "credit_refund", 3000, None), r["state_basis"]
    assert not ev.get("insurer_asks") and "check who overpaid" in r["state_basis"], (ev.get("insurer_asks"), r["state_basis"])


def test_emas_own_posting_beside_an_insurers_overpayment_is_the_posting_alone_to_fix(world, tmp_path):
    """EMA wrote $25.00 more off than the payer's answer did, and the second insurer paid $25.00 above the share: EMA shows $50.00. The
    posting is the work, at its own $25.00; the insurer has to ask for the other $25.00; nobody is owed the $50.00."""
    store, lg = world
    load_all(store, lg, tmp_path, [visit(store, 1, BCBS, (60,), second=AETNA, second_paid=45, contractual=45)])
    run(store, today="2026-07-03")
    r, ev = of(store, 1)
    assert said(store, 1) == ("work_now", "credit_posting_gap", 25, None, "Aetna", {"Aetna": 25}), (said(store, 1), r["state_basis"])
    assert ev["credit_cents"] == 5000 and "nobody is owed that" in r["state_basis"], r["state_basis"]


# ------------------------------------------------------------------------------ other work on a claim that was paid too much
def denied_then_paid_over(store, n, second, *, paid=130, more=()):
    """Claim n: BCBS refuses the $100.00 visit for information (CO-16) and `second` pays `paid` on it. `more`: another service, on the
    same claim, that BCBS refuses the same way and nobody pays (code, dollars)."""
    cid, link, day = F.claim_id(n), F.link_no(n), SVC.isoformat()
    names = {"primary": BCBS[1], "secondary": second[1]}
    refused = [ln("99213", 100, 0, [("CO", "16", 100)], svc=day)] + [ln(c, d, 0, [("CO", "16", d)], svc=day) for c, d in more]
    remit(store, trace=f"88{n:04d}00", paid_on=on(12).isoformat(), payer=BCBS[0], claims=[
        {"pcn": cid, "icn": f"PC{n}", "cfi": BCBS[2], "status": "4", "lines": refused}])
    remit(store, trace=f"89{n:04d}00", paid_on=on(25).isoformat(), payer=second[0], claims=[
        {"pcn": cid, "icn": f"SC{n}", "cfi": second[2], "status": "2", "lines": [ln("99213", 100, paid, (), svc=day)]}])
    # (EMA wrote the other service off as it posted the refusal, so the claim as a whole is in credit)
    rows = [charge(link, "99213", 100, svc=SVC, **names), *(charge(link, c, d, svc=SVC, **names) for c, d in more),
            pay(link, f"88{n:04d}00", 0, "99213", svc=SVC, posted=on(14), payer=BCBS[1], **names),
            *(pay(link, f"88{n:04d}00", 0, c, svc=SVC, posted=on(14), payer=BCBS[1], noncontractual=d, **names) for c, d in more),
            pay(link, f"89{n:04d}00", paid, "99213", svc=SVC, posted=on(27), payer=second[1], **names)]
    return rows, [F.ar_row(claim=cid, link=link, svc=SVC, current=0, aging=on(60))]


def test_a_denial_whose_service_an_insurer_paid_too_much_for_never_comes_back_as_money_to_get(world, tmp_path):
    """BCBS refused the visit and another payer paid $30.00 more than its charge. Whoever that payer is, the denial is no work: with
    an insurer's money the credit is done and the denial leaves the lists with it; with Medicaid's it waits under the refund."""
    store, lg = world
    load_all(store, lg, tmp_path, [denied_then_paid_over(store, 1, AETNA), denied_then_paid_over(store, 2, MEDICAID)])
    for today in ("2026-07-03", "2026-07-04"):           # and it stays so on the next run
        run(store, today=today)
        assert said(store, 1) == ("done", refunds.INSURER_ASKS, 30, None, "Aetna", {"Aetna": 30}), said(store, 1)
        assert said(store, 2)[:3] == ("work_now", "credit_refund", 30), said(store, 2)
        others = [r for r in items(store) if r["signal"] != "CREDIT_BALANCE" and r["patient_control_number"] in (F.claim_id(1), F.claim_id(2))]
        assert not [r for r in others if r["work_state"] == "work_now"], brief(others)


def usual_prices(store, prices):
    """BCBS's usual price of each code ({code: (charge, allowed), in dollars}), on 25 other patients' visits each."""
    for i, (code, (charged, allowed)) in enumerate(sorted(prices.items())):
        for n in range(25):
            remit(store, trace=f"7{i}{n:04d}", paid_on=on(60).isoformat(), payer=BCBS[0], claims=[
                {"pcn": F.claim_id(300 + 100 * i + n), "icn": f"RT{i}{n}", "cfi": BCBS[2], "status": "1", "lines": [
                    ln(code, charged, allowed, [("CO", "45", charged - allowed)], svc=on(20 + n).isoformat())]}])
        store.conn.execute("UPDATE lines SET allowed_cents=? WHERE procedure_code=? AND patient_control_number BETWEEN ? AND ?",
                           (allowed * 100, code, F.claim_id(300 + 100 * i), F.claim_id(324 + 100 * i)))


@pytest.mark.parametrize("priced", [False, True], ids=["no-price-on-file", "priced"])
def test_a_service_of_the_claim_that_nobody_paid_stays_the_billers_work_beside_an_insurers_overpayment(world, tmp_path, priced):
    """BCBS refused two services; another insurer paid $30.00 too much for the first and nothing for the second ($150.00). What was
    paid too much is done, and the second service is still money to get, worth its own usual price where one is on file: nothing
    is lost with the credit, and the service paid too much adds nothing to it."""
    store, lg = world
    if priced:
        usual_prices(store, {"99213": (100, 80), "11102": (150, 90)})
    load_all(store, lg, tmp_path, [denied_then_paid_over(store, 1, AETNA, more=[("11102", 150)])])
    run(store, today="2026-07-03")
    assert said(store, 1) == ("done", refunds.INSURER_ASKS, 30, None, "Aetna", {"Aetna": 30}), said(store, 1)
    work = [r for r in items(store) if r["signal"] != "CREDIT_BALANCE" and r["work_state"] == "work_now"
            and r["patient_control_number"] == F.claim_id(1)]
    assert len(work) == 1 and work[0]["state_rule"] not in OVERPAID, (brief(items(store)), [r["state_basis"] for r in items(store)])
    assert work[0]["shortfall_cents"] == (9000 if priced else None), (work[0]["shortfall_cents"], work[0]["state_basis"])


# ------------------------------------------------------------------------------------------------------- a person's work on it
def mark(store, n, status, at, signal="CREDIT_BALANCE", **kw):
    r, _ev = of(store, n, signal)
    actions.apply_status(store.conn, r["finding_id"], status, actor="Casey", at=at, **kw)
    store.conn.commit()


def test_an_overpayment_a_person_started_stays_with_them_and_says_whose_money_it_is(world, tmp_path):
    """A person pressed Started on three credits before this change. The insurer's own stays on the refunds list, in front of whoever
    does it, and says nothing has to be sent; its dollars are not in the insurers' total as well. Medicare's keeps its amount and
    its day. Set back to To do, the insurer's is done like any other."""
    store, lg = world
    load_all(store, lg, tmp_path, [visit(store, 1, BCBS, (60, 60), patient=20), visit(store, 2, MEDICARE, (60, 60), patient=20),
                                   visit(store, 3, MEDICARE, (60, 60), second=SUPP, second_paid=45)])
    run(store, today="2026-07-03")
    for n in (1, 2, 3):
        store.conn.execute("UPDATE findings SET work_state='work_now', state_rule='credit_refund' WHERE finding_id=?", (of(store, n)[0]["finding_id"],))
        mark(store, n, "in_progress", "2026-07-06T14:00:00+00:00")
    run(store, today="2026-07-07")
    r, ev = of(store, 1)
    assert (r["status"], r["work_state"], r["state_rule"], r["shortfall_cents"], r["appeal_deadline"]) == \
        ("in_progress", "work_now", "person_started", 6000, None), (r["state_rule"], r["state_basis"])
    assert r["state_basis"].startswith("Started by Casey") and "Nothing to send: it has to ask for it" in r["state_basis"], r["state_basis"]
    assert not ev.get("insurer_asks"), "counted once: on the list of whoever started it"
    r, ev = of(store, 2)
    assert (r["work_state"], r["state_rule"], r["shortfall_cents"], r["appeal_deadline"]) == ("work_now", "credit_refund", 6000, DUE), r["state_basis"]
    assert r["state_basis"].startswith("Started by Casey") and "Medicare expects it back by Aug 29, 2026" in r["state_basis"], r["state_basis"]
    r, ev = of(store, 3)
    assert (r["shortfall_cents"], ev["insurer_asks"]["cents"]) == (6000, 2500), "each part once, Started or not"
    mark(store, 1, "open", "2026-07-08T14:00:00+00:00")
    run(store, today="2026-07-09")
    assert said(store, 1) == ("done", refunds.INSURER_ASKS, 60, None, BCBS_SAID, {BCBS_SAID: 60}), said(store, 1)


def test_a_refund_a_person_sent_or_closed_is_theirs(world, tmp_path):
    """Sent waits for its follow-up day, and Paid closes it with nothing recovered; no later run opens either again."""
    store, lg = world
    load_all(store, lg, tmp_path, [visit(store, n, MEDICARE, (60, 60), patient=20) for n in (1, 2)])
    run(store, today="2026-07-03")
    mark(store, 1, "appealed", "2026-07-06T14:00:00+00:00")
    mark(store, 2, "resolved", "2026-07-06T14:00:00+00:00", recovered_cents=0)
    run(store, today="2026-07-08")
    r, _ev = of(store, 1)
    assert (r["status"], r["work_state"]) == ("appealed", "waiting") and r["follow_up_on"] > "2026-07-08", (r["state_rule"], r["follow_up_on"])
    r = next(r for r in items(store, "CREDIT_BALANCE") if r["patient_control_number"] == F.claim_id(2))
    assert (r["status"], r["work_state"], r["recovered_cents"]) == ("resolved", "done", 0), (r["work_state"], r["state_rule"])


# ------------------------------------------------------------------------------------------- the lists, the pages, the figures
MONEY = "denial,bundling,downcoding,underpayment,owner"          # the Worklist's categories (static/desk.js MONEY_CATS)
DAY = "2026-07-08"


@pytest.fixture
def site(world, kind, tmp_path, monkeypatch):
    """The pages over the run's own store on a day: a server reads the store's file, the serverless host the dashboard's copy of it."""
    def open_(day=DAY):
        from fastapi.testclient import TestClient

        import remitwatch.api as api
        from remitwatch import cloud, runtime
        from remitwatch.state import LocalState
        store, _lg = world
        base = D.fromisoformat(day)
        monkeypatch.setattr(runtime, "practice_today", lambda offset=0: (base + dt.timedelta(days=offset)).isoformat())
        for k, v in (("PASSWORD", ""), ("SHOW_PHI", False), ("_FAILED", {})):
            monkeypatch.setattr(api, k, v)
        store.conn.commit()
        if kind == "file":
            api.ensure_server_schema(str(tmp_path / "store.sqlite"))
            monkeypatch.setattr(api, "DB_PATH", str(tmp_path / "store.sqlite"))
            monkeypatch.setenv("REMITWATCH_MODE", "server")
        else:
            monkeypatch.setenv("REMITWATCH_TMP", str(tmp_path / "scratch"))
            cloud.save_serving(LocalState(str(tmp_path / "state")), store.conn)
            monkeypatch.setenv("REMITWATCH_STATE_DIR", str(tmp_path / "state"))
            monkeypatch.setenv("REMITWATCH_MODE", "serverless")
            monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
        return TestClient(api.app)
    return open_


def everything(store, lg, tmp_path):
    """One claim of each kind (the numbers the tests below name), analysed on Jul 3."""
    built = [visit(store, 1, BCBS, (60, 60), patient=20),                                # an insurer's: $60.00 to ask for
             visit(store, 2, MEDICARE, (60, 60), patient=20),                            # Medicare's: $60.00 by Aug 29
             visit(store, 3, MEDICARE, (60, 60), second=SUPP, second_paid=45),           # Medicare's $60.00 and a supplement's $25.00
             visit(store, 4, BCBS, (60,), patient=55),                                   # the patient's: $35.00
             visit(store, 5, BCBS, (60, 60), patient=20),                                # a takeback to post: $60.00
             visit(store, 6, BCBS, (60, 60), patient=20, posted=(0,)),                   # an insurer's payment made twice: $60.00
             visit(store, 7, MEDICARE, (60, 60), patient=20, posted=(0,)),               # Medicare's: $60.00, due Jun 2
             denied_then_paid_over(store, 8, AETNA),                                     # an insurer's: $30.00, beside its denial
             denied_then_paid_over(store, 9, AETNA, paid=0),                             # nobody paid: $100.00 to get
             visit(store, 10, BCBS, (60,), patient=20, posted=()),                       # a payment to post: $60.00
             refused(store, 11, off=[(30, False, on(14))])]                              # the patient's: $60.00, for a refused scan
    reverse(store, 5, BCBS, 60, k=1)
    load_all(store, lg, tmp_path, built)
    run(store, today="2026-07-03")


def claim_no(r) -> int:
    """The number a test gave the claim of an item (ZZ00T0007C001: 7)."""
    return int(r["patient_control_number"][5:9])


OVER_CLAIMS = [1, 2, 3, 4, 5, 6, 7, 8, 11]      # the claims whose money was paid too much


def listed(c, go, **kw):
    r = c.get("/api/findings", params=dict(go, live=1, limit=200, **kw))
    assert r.status_code == 200, r.text[:300]
    return r.json()


def test_the_worklist_today_and_the_home_hold_no_money_paid_too_much(world, tmp_path, site):
    """Eleven claims, one of them money to get (nobody paid claim 9). The Worklist as its page asks for it, its count, Today's figures
    and the billers' home hold that one and nothing of the nine claims that were paid too much, also not the denial of claim 8
    whose service another insurer paid, nor claim 11's, which the patient paid."""
    store, lg = world
    everything(store, lg, tmp_path)
    ids = {r["finding_id"]: claim_no(r) for r in items(store)}
    c = site()
    for state in ("todo", "started", "waiting", "live", ""):
        r = listed(c, dict(category=MONEY, status="all", state=state, sort="likely", owner_last=1, questions="shut"))
        got = [ids[x["finding_id"]] for x in r["items"] if x["work_state"] in ("work_now", "waiting")]
        assert got in ([], [9]) and not set(got) & set(OVER_CLAIMS), (state, got)
        if state == "todo":
            assert (got, r["total"]) == ([9], 1), (state, got, r["total"])
    t = c.get("/api/ema/today").json()
    assert {k: t["states"][k]["n"] for k in ("todo", "followup_due", "waiting")} == {"todo": 1, "followup_due": 0, "waiting": 0}
    home = c.get("/api/brief")
    assert (home.json()["work"]["total"]["n"], home.json()["work"]["undated_n"]) == (1, 0), home.json()["work"]
    assert not [n for fid, n in ids.items() if n in OVER_CLAIMS and fid in home.text], "an item paid too much is on the home"
    assert "refund" not in json.dumps(home.json()["work"]).lower() and "credits" not in home.json(), sorted(home.json())


def test_the_three_lists_beside_the_worklist_say_what_they_hold(world, tmp_path, site):
    """The Data tab's counts and the lists they open, on both hosts. Money to send back: Medicare's and the patient's, with what is
    past its day and the next day due. Credits that are only a posting to fix. What insurers have to ask for: one total, each
    dollar once, that opens to its claims with each insurer's part. Each list holds as many items and dollars as its count says."""
    store, lg = world
    everything(store, lg, tmp_path)
    ids = {r["finding_id"]: claim_no(r) for r in items(store)}
    c = site()
    other = c.get("/api/ema/today").json()["other"]
    assert {k: v for k, v in c.get("/api/ema/data").json()["items"].items() if k in other} == other
    got, parts = {}, {}
    for key, box in other.items():
        r = listed(c, box["go"])
        cents = r["insurer_asks_cents"] if key == "insurers" else r["shortfall_cents"]
        assert (r["total"], cents) == (box["n"], box["cents"]), (key, r["total"], cents, box)
        got[key] = (sorted(ids[x["finding_id"]] for x in r["items"]), box["cents"])
        parts[key] = {ids[x["finding_id"]]: x.get("insurer_asks_by") for x in r["items"]}
    assert got == {"post": ([10], 6000), "refund": ([2, 3, 4, 7, 11], 27500), "credit_post": ([5], 6000), "insurers": ([1, 3, 6, 8], 17500)}
    assert parts["insurers"] == {1: [[BCBS_SAID, 6000]], 3: [[SUPP_SAID, 2500]], 6: [[BCBS[0], 6000]], 8: [["Aetna", 3000]]}
    assert {k: other["refund"][k] for k in ("next_due", "past_n", "past_cents", "dated_n")} == \
        {"next_due": "2026-08-29", "past_n": 1, "past_cents": 6000, "dated_n": 3}
    # the insurers' list opens on the largest amount, and any claim is still found by its number
    r = listed(c, other["insurers"]["go"], sort="insurer_asks")
    assert [x["insurer_asks_cents"] for x in r["items"]] == [6000, 6000, 3000, 2500]
    for n in (1, 2, 5, 11):
        assert [ids[x["finding_id"]] for x in listed(c, {"status": "all", "q": F.claim_id(n)})["items"]] == [n]
    # the day after the last day named: both of Medicare's credits are past it, and nothing is due next
    late = site("2026-08-30").get("/api/ema/today").json()["other"]["refund"]
    assert (late["next_due"], late["past_n"], late["past_cents"], late["dated_n"]) == (None, 3, 18000, 3), late


def test_money_paid_too_much_is_counted_once_however_many_items_show_it(world, tmp_path, site):
    """BCBS paid claim 1 three times and EMA holds two of the payments; it refused claim 2 and then paid it twice. The same dollars
    show as a payment EMA never posted, as a refused service paid twice and as EMA's credit. The one total holds each dollar once:
    $120.00 for claim 1 (three payments, one owed) and $60.00 for claim 2."""
    store, lg = world
    names = dict(primary=BCBS[1], secondary=None)
    cid, link, day = F.claim_id(2), F.link_no(2), SVC.isoformat()
    rows = [charge(link, "99213", 100, svc=SVC, contractual=20, pat_paid=20, **names)]
    for k, (status, paid, adj) in enumerate([("4", 0, [("CO", "16", 100)]), ("1", 60, [("CO", "45", 20), ("PR", "2", 20)]),
                                             ("1", 60, [("CO", "45", 20), ("PR", "2", 20)])]):
        remit(store, trace=f"880002{k:02d}", paid_on=on(12 + 9 * k).isoformat(), payer=BCBS[0], claims=[
            {"pcn": cid, "icn": f"PC2{k}", "cfi": BCBS[2], "status": status, "lines": [ln("99213", 100, paid, adj, svc=day)]}])
        rows.append(pay(link, f"880002{k:02d}", paid, "99213", svc=SVC, posted=on(14 + 9 * k), payer=BCBS[1], **names))
    load_all(store, lg, tmp_path, [visit(store, 1, BCBS, (60, 60, 60), patient=20, posted=(0, 1)),
                                   (rows, [F.ar_row(claim=cid, link=link, svc=SVC, current=0, aging=on(60))])])
    run(store, today="2026-07-03")
    c = site()
    box = c.get("/api/ema/today").json()["other"]["insurers"]
    r = listed(c, box["go"])
    ids, by = {i["finding_id"]: claim_no(i) for i in items(store)}, {}
    for x in r["items"]:
        by[ids[x["finding_id"]]] = by.get(ids[x["finding_id"]], 0) + x["insurer_asks_cents"]
    assert by == {1: 12000, 2: 6000}, (by, [(i["patient_control_number"], i["signal"], i["state_rule"], i["shortfall_cents"], i["state_basis"]) for i in items(store)])
    assert (box["cents"], r["insurer_asks_cents"]) == (18000, 18000)
    assert not [i for i in items(store) if i["work_state"] == "work_now"], brief(items(store))


def test_the_weekly_check_holds_an_insurers_overpayment_and_dates_a_programs(world, tmp_path):
    """The weekly check's row of credits: what is to send back or to fix is on a list, what an insurer has to ask for is held by the
    owner's decision, the supplement's $25.00 of claim 5's credit apart from Medicare's $60.00 too, and none of it is a gap or an
    item read as settled. Medicaid's credit carries its 60 days, an insurer's none."""
    from remitwatch import selfcheck as sc
    store, lg = world
    load_all(store, lg, tmp_path, [visit(store, 1, BCBS, (60, 60), patient=20), visit(store, 2, MEDICARE, (60, 60), patient=20),
                                   visit(store, 3, MEDICAID, (60, 60), patient=20), visit(store, 4, BCBS, (60,), patient=55),
                                   visit(store, 5, MEDICARE, (60, 60), second=SUPP, second_paid=45)])
    run(store, today="2026-07-03")
    a = sc.self_audit(store.conn, today=DAY, force=True)
    row = a["rows"]["credits"]
    assert {k: row[k] for k in ("listed_n", "listed_cents", "held_n", "held_cents", "gap_n", "gap_cents")} == \
        {"listed_n": 4, "listed_cents": 21500, "held_n": 2, "held_cents": 8500, "gap_n": 0, "gap_cents": 0}, row
    fid = {n: of(store, n)[0]["finding_id"] for n in range(1, 6)}
    held = {x["finding_id"]: (x["cents"], x["deadline"], x["payer_group"]) for x in gaps(store.conn, lst="held") if x["category"] == "credit_owed_back"}
    assert held == {fid[1]: (6000, None, BCBS_SAID), fid[5]: (2500, None, SUPP_SAID)}, held
    due = {x["finding_id"]: (x["cents"], x["deadline"]) for x in gaps(store.conn, lst="listed") if x["category"] == "credit_owed_back"}
    assert due == {fid[2]: (6000, DUE), fid[3]: (6000, DUE), fid[4]: (3500, None), fid[5]: (6000, DUE)}, due
    # and no check a run makes of its own lists fails over any of them
    assert not [x for x in sc.run_checks(store.conn, today=DAY) if x["status"] in ("fail", "error") and x["id"] not in ("feed_835", "feed_ema")]


def test_results_and_the_weekly_summary_never_count_money_paid_too_much_as_money_to_get(world, tmp_path):
    """Results: at risk, lost and returned hold none of it; the credits' own figures say what is open and what insurers have to ask
    for, the supplement's part of Medicare's credit too. A refund closed Paid with nothing got back is no money recovered. The
    weekly summary's open work, its list of what is due and its payers hold the one denial."""
    from remitwatch import report, results
    store, lg = world
    everything(store, lg, tmp_path)
    mark(store, 2, "resolved", "2026-07-06T14:00:00+00:00", recovered_cents=0)
    run(store, today="2026-07-07")
    payload, lists = results.compute(store.conn, today=DAY)
    assert payload["money"]["returned_cents"] == 0 and payload["money"]["items"] == 0, payload["money"]
    assert payload["credits"] == {"open_n": 3, "open_cents": 15500, "settled_n": 1, "settled_cents": 6000, "medicare_overdue_n": 0,
                                  "insurers_n": 3, "insurers_cents": 11500}, payload["credits"]
    sb = results.scoreboard(store.conn, DAY)
    assert not sb.get("at_risk_cents") and not sum(w.get("lost_cents") or 0 for w in sb["weeks"]), sb
    text = report.build_report(store)
    open_ = text.split("## Open, still appealable, by payer", 1)[1].split("\n## ", 1)[0]
    assert "| Anthem / BCBS | 1 | $0 |" in open_ and "Medicare" not in open_ and "Aetna" not in open_, open_
    assert "| To do | 1 | $0 |" in text and "Nothing due." in text.split("## Appeals due in the next 45 days", 1)[1].split("\n## ", 1)[0]


def test_ask_answers_with_the_three_lists_figures(world, tmp_path, site):
    """Ask's figures are the lists' own: the refunds with what is past its day and when the next is due, the credits to fix in EMA,
    and what insurers have to ask for."""
    from remitwatch import api_chat
    store, lg = world
    everything(store, lg, tmp_path)
    site()
    out, err = api_chat.run_tool("today", {}, {"files": []})
    assert not err, out
    cn = out["counts"]
    assert cn["credits_to_refund"] == {"credits": 5, "dollars": 275.0}
    assert cn["refunds_due"] == {"past_their_due_date": {"credits": 1, "dollars": 60.0}, "next_due_in_days": 52}
    assert {k: cn["credits_to_fix_in_ema"][k] for k in ("credits", "dollars")} == {"credits": 1, "dollars": 60.0}
    assert {k: cn["insurers_overpayments"][k] for k in ("overpayments", "dollars")} == {"overpayments": 4, "dollars": 175.0}
    assert "Nothing to send" in cn["insurers_overpayments"]["words"]


@pytest.mark.parametrize("whose, named", [("KY MEDICARE", "it or let KY MEDICARE recoup it"), (None, "let KY MEDICARE, MUTUAL TEST recoup it")],
                         ids=["whose part goes back is known", "an item saved before it was kept"])
def test_a_refund_names_whose_part_goes_back_never_everyone_who_paid(whose, named):
    """Both insurers paid and one of them too much: the step said to refund it or let either of the two recoup it (the third comparison with the
    hand read, 25 Dec 2026)."""
    from remitwatch import refunds, story
    f = {"finding_id": "F1", "signal": "CREDIT_BALANCE", "payer_group": "Medicare", "payer_kind": "medicare", "evidence": "{}"}
    pays = [{"cents": 6127, "payer": "KY MEDICARE", "posted": "2026-04-01"}, {"cents": 3706, "payer": "MUTUAL TEST", "posted": "2026-04-20"}]
    st = {"rule": "credit_refund", "credit_cents": 3706, **({"goes_back": [[whose, 3706, refunds.MEDICARE]]} if whose else {})}
    action, steps, *_rest = story._refund_step(f, {"ema": {"pays": pays}, "r835": {"rows": []}, "item": f}, st, {}, None, None)
    assert named in action, action
    assert not whose or "MUTUAL TEST" not in action, action
    assert "MUTUAL TEST" in steps[0], steps          # (who paid stays said, with every payment)
