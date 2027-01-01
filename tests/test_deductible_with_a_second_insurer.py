"""
A bill the first payer allowed and put wholly on the patient (its deductible, a copay or a coinsurance as large as the
allowed amount), with a second insurer on file that nothing says answered: listed, as a share the first payer left beside
a payment is (the owner's decision of 22 Dec 2026, question 7: "Yes"). Until then no list held it: the rule for a second
payer never billed read the first payer's payment, and there is none.

What each test holds:
- the bill is an item, sized at the share the first payer left less what the patient paid, whether the first payer sent
  the claim on itself (then the second insurer's answer is what is missing) or nobody ever sent it (then it is billed);
- nothing that says the second insurer was asked, or that the share is settled, is listed: its answer in an 835 at any
  status and any amount, its answer in EMA, the patient's payment, the first payer's own later payment, denial or reversal;
- the words never say the first payer paid: it allowed the service and put all of it on the patient;
- the item is ranked by what the second insurer paid on such bills before (this patient's, else its own record), and the
  words name that record;
- the weekly check counts the same bills by rules of its own.

Every row is invented (tests/ema_fixtures.py, the builders of tests/test_detect_second_payer_more.py). Each test runs on the
server's file store, the compact in-memory store a serverless run works on, and that store's image saved and opened again.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3

import pytest

from remitwatch import actions, selfcheck as sc, story
from tests import ema_fixtures as F
from tests.limits import confirm_filing
from tests.test_detect_second_payer_more import (_env, w, MED835, S, SEC, SUP, SVC, ar, charge, ema_claim, first_payer,  # noqa: F401
                                                 late, patient_paid)
from tests.test_ema_wiring import adj, pay, remit

D = dt.date
P = F.PAYERS
TODAY = "2026-05-20"                 # 49 days after the first payer's answer of April 1: past a crossover's 45 days
KEY = "2026-03-02|99213"


# ------------------------------------------------------------------------------------------------------------ the world
def on_patient(w, n=8, *, cents=120, reason="1", extra=(), allowed=None, **kw):
    """The first payer's 835 allowed $120 of a $150 99213 and put all of it on the patient: paid $0, CO-45 $30, PR-1 $120."""
    lines = [(kw.get("svc") or S, "99213", 150, 0, [("CO", "45", 30), ("PR", reason, cents), *extra],
              {"allowed_cents": int((allowed if allowed is not None else cents) * 100)})]
    return first_payer(w, n, lines=lines, **kw)


def ema_on_patient(n=8, *, second=SEC, primary=P["bcbs"], **kw):
    """EMA's claim of it: the charge, the first payer's $0 posting and its CO-45 write-down, $120 open, `second` on file."""
    return ema_claim(n, second=second, paid=0, co45=30, primary=primary, payer=primary, **kw)


def second_answers(w, n=8, paid=0, *, on="2026-04-20", payer="CIGNA TEST", status="2", adj_=None):
    """The second insurer's own 835 of the claim: it paid `paid` dollars, the rest of the $120 on the patient."""
    return remit(w.s, trace=F.check_no(200 + n), paid_on=on, payer=payer, status=status,
                 claims=[{"pcn": F.claim_id(n), "last": "SAMPLE", "first": "DELTA",
                          "lines": [(S, "99213", 150, paid, adj_ or [("CO", "45", 30), ("PR", "1", 120 - paid)], {"allowed_cents": 12000})]}])


def item(w):
    got = [f for f in w.items("signal = 'SECONDARY_NOT_BILLED' AND COALESCE(stale, 0) = 0")]
    assert len(got) <= 1, got
    return got[0] if got else None


def state(w):
    f = item(w)
    return f and (f["work_state"], f["state_rule"], f["shortfall_cents"])


def said(w, today=TODAY):
    """What the drawer says of the item: (the verdict's sentence, the next step with its steps, the title, the Why line)."""
    f = item(w)
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    try:
        verdict = story.explain(w.conn, f["finding_id"], today=today)["verdict"]["sentence"]
        step = story.next_step(w.conn, f["finding_id"], today=today)
    finally:
        w.conn.row_factory = was
    return verdict, json.dumps(step, ensure_ascii=False), f["title"], f["state_basis"] or ""


def checked(w, today=TODAY):
    """The weekly check's lines of the bill: {list: [(category, cents)]}, and what its row counts as wholly on the patient."""
    got = w.audit(today)
    row = next(x for x in sc.money_table(w.conn, today)["latest"]["rows"] if x["key"] == "second_payer")
    return {k: [(x[1], x[2]) for x in v if x[0] == KEY] for k, v in got.items()}, " ".join(row.get("notes") or [])


NEVER_SAYS = ("paid $0.00 and left", "paid $0.00 on", "paid $0 and left", "paid $0 on", "paid and left")


# ============================================================================== listed: never sent, and sent on by the payer
def test_a_bill_wholly_on_the_deductible_that_nobody_sent_is_listed_to_be_billed(w):
    on_patient(w)
    w.load(ema_on_patient() + [late(D(2026, 5, 18))], [ar(8, current=120)])
    w.run(TODAY)
    assert state(w) == ("work_now", "open", 12000), w.snb()
    f = item(w)
    ev = json.loads(f["evidence"])
    assert ev["wholly_on_patient"] is True and ev["share"] == "deductible" and not ev["crossover"], ev
    assert f["appeal_deadline"], "the second insurer's filing limit dates it"
    verdict, step, title, why = said(w)
    for text in (verdict, step, title, why):
        assert not any(x in text for x in NEVER_SAYS), text
    assert "never billed" in title and "deductible" in title and "$120.00" in title, title
    assert "deductible" in verdict and "Cigna" in verdict and "$120.00" in verdict, verdict
    assert ("Bill Cigna for $120.00 (deductible): Blue Cross put the whole allowed amount on the patient on Apr 1, 2026, and Cigna is on "
            "file and was never billed.") in step.replace("Anthem / BCBS", "Blue Cross"), step
    assert "If it leaves the deductible to the patient too, move it to the patient in EMA and send one statement." in step, step
    assert "Nothing from Cigna on file: bill it for the share the first payer left (the whole allowed amount)" in why, why
    lists, notes = checked(w)
    assert lists["listed"] == [("secondary_not_billed", 12000)] and lists["gap"] == [], lists
    assert "$120 of this row is 1 service the first payer paid nothing on" in notes and "No list" not in notes, notes


@pytest.mark.parametrize("status", ["19", "1"])
def test_a_bill_wholly_on_the_deductible_the_payer_sent_on_is_listed_to_be_chased(w, status):
    """Medicare allowed $90, put all of it on the Part B deductible and sent the claim on to the supplement itself (claim
    status 19, or the ordinary status with the carrier named). The answer is what is missing: ask for it, never "never billed"."""
    on_patient(w, cents=90, payer=MED835, status=status, crossover=SUP)
    w.load(ema_claim(8, second=SUP, paid=0, co45=60, primary=P["medicare"], payer=P["medicare"]) + [late(D(2026, 5, 18))])
    w.run(TODAY)
    assert state(w) == ("work_now", "open", 9000), w.snb()
    verdict, step, title, why = said(w)
    for text in (verdict, step, title, why):
        assert not any(x in text for x in NEVER_SAYS) and "never billed" not in text, text
    assert "deductible" in title and "$90.00" in title, title
    assert "sent" in verdict and "TEST MEDIGAP LIFE" in verdict, verdict
    assert "portal" in step and "TEST MEDIGAP LIFE" in step, step
    assert f"for its answer: {MED835} put the whole allowed amount on the patient on Apr 1, 2026: $90.00 (deductible), and forwarded " \
        "the claim, and nothing from TEST MEDIGAP LIFE" in step and "for its payment" not in step, step
    assert "Nothing from TEST MEDIGAP LIFE on file: the first payer sent it the claim, so ask TEST MEDIGAP LIFE for its answer on the share " \
        "(the whole allowed amount)" in why, why
    assert "for its answer: the first payer forwarded the claim" in item(w)["hint"], item(w)["hint"]
    lists, _notes = checked(w)
    assert lists["listed"] == [("open_balance_in_window", 9000)] and lists["gap"] == [], lists


def test_a_bill_the_payer_sent_on_waits_its_45_days(w):
    """The second insurer's usual time has not passed: counted with its dollars, not listed, in both."""
    on_patient(w, cents=90, payer=MED835, status="19", crossover=SUP)
    w.load(ema_claim(8, second=SUP, paid=0, co45=60, primary=P["medicare"], payer=P["medicare"]) + [late(D(2026, 5, 8))])
    w.run("2026-05-10")
    assert item(w) is None
    assert w.wiring().get("snb_crossover_wait_cents") == 9000, w.wiring()
    lists, _notes = checked(w, "2026-05-10")
    assert lists["listed"] == [] and lists["gap"] == [], lists


@pytest.mark.parametrize("posted", [True, False])
def test_a_bill_nobody_sent_yet_waits_as_any_second_bill_does(w, posted):
    """Eleven days after the answer the practice may still be sending the second bill: waiting, with words of its own. They say
    whether EMA has read the remittance yet (no payment shows it: the write-down posted with the $0 does)."""
    on_patient(w)
    w.load((ema_on_patient() if posted else ema_claim(8, paid=None, co45=None)) + [late(D(2026, 4, 10))],
           [ar(8, current=120 if posted else 150, as_of=D(2026, 4, 10))])
    w.run("2026-04-12")
    f = item(w)
    assert (f["work_state"], f["state_rule"]) == ("waiting", "second_bill_wait"), w.snb()
    said = f["state_basis"]
    assert not any(x in said for x in NEVER_SAYS) and "deductible" in said, said
    assert "(deductible), for Cigna; EMA has " + ("posted it" if posted else "not posted it yet") in said, said
    assert "within 30 days of that answer: check on May 1, 2026 that Cigna was billed" in said, said


def test_a_bill_the_payer_sent_on_and_answered_again_without_saying_so_is_still_chased(w):
    """Medicare put $90 on the deductible and sent the claim on to the supplement (Apr 1), then answered a resend the same way on Apr
    20 and named no one. The supplement had the claim since Apr 1: ask it, never bill it as if it had not."""
    on_patient(w, cents=90, payer=MED835, status="19", crossover=SUP)
    on_patient(w, cents=90, payer=MED835, paid_on="2026-04-20", trace=F.check_no(300))
    w.load(ema_claim(8, second=SUP, paid=0, co45=60, primary=P["medicare"], payer=P["medicare"]) + [late(D(2026, 6, 18))])
    w.run("2026-06-20")
    assert state(w) == ("work_now", "open", 9000), w.snb()
    assert json.loads(item(w)["evidence"])["crossover"], item(w)["evidence"]
    assert "never billed" not in " ".join(said(w, "2026-06-20"))
    lists, _notes = checked(w, "2026-06-20")
    assert lists["listed"] == [("open_balance_in_window", 9000)] and lists["gap"] == [], lists


def test_the_first_payers_own_word_that_it_pays_second_is_no_answer_of_the_second_insurer(w):
    """Blue Cross first answered as the second payer ($0, another plan pays first: Mar 20), then as the first, all of it on the
    deductible (Apr 1). Cigna was never asked: listed, and the weekly check counts the $120 once, as listed."""
    remit(w.s, trace=F.check_no(301), paid_on="2026-03-20", payer="BLUE CROSS TEST", status="2",
          claims=[{"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA", "lines": [(S, "99213", 150, 0, [("CO", "22", 150)])]}])
    on_patient(w)
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    w.run(TODAY)
    assert state(w) == ("work_now", "open", 12000), w.snb()
    sc.self_audit(w.conn, today=TODAY, force=True)
    got = {lst: [(x["key"], x["cents"]) for x in sc.audit_lists(w.conn, lst, limit=100)] for lst in ("gap", "listed", "held", "past_window")}
    assert got == {"gap": [], "listed": [(f"ZZ00T0008|{KEY}", 12000)], "held": [], "past_window": []}, got


@pytest.mark.parametrize("reason,word", [("2", "coinsurance"), ("3", "copay")])
def test_a_copay_or_coinsurance_as_large_as_the_allowed_amount_is_the_same_case(w, reason, word):
    on_patient(w, reason=reason)
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    w.run(TODAY)
    assert state(w) == ("work_now", "open", 12000) and word in item(w)["title"], item(w)
    assert checked(w)[0]["listed"] == [("secondary_not_billed", 12000)]


def test_what_the_patient_paid_comes_off(w):
    on_patient(w)
    w.load(ema_on_patient() + [patient_paid(8, 4500), late(D(2026, 5, 18))])
    w.run(TODAY)
    assert state(w) == ("work_now", "open", 7500), w.snb()
    lists, _notes = checked(w)
    assert lists["listed"] == [("secondary_not_billed", 7500)] and lists["gap"] == [], lists


def test_a_bill_the_patient_paid_is_no_item(w):
    on_patient(w)
    w.load(ema_on_patient() + [patient_paid(8, 12000), late(D(2026, 5, 18))])
    w.run(TODAY)
    assert item(w) is None
    lists, _notes = checked(w)
    assert lists["listed"] == [] and lists["gap"] == [], lists


# ============================================================================== the second insurer was asked: its answer
@pytest.mark.parametrize("how", ["as second, $0", "as second, paid", "as if first, $0", "in EMA, paid", "in EMA, its reason"])
def test_a_second_insurer_that_answered_makes_no_item(w, how):
    on_patient(w)
    rows = ema_on_patient()
    if how == "as second, $0":
        second_answers(w)
    elif how == "as second, paid":
        second_answers(w, paid=90)
    elif how == "as if first, $0":
        second_answers(w, status="1")
    elif how == "in EMA, paid":
        rows += [pay(F.link_no(8), "PAPER-8", 90, svc=SVC, posted=D(2026, 4, 25), payer=SEC, patient=2, secondary=SEC, primary=P["bcbs"])]
    else:
        rows += [adj(F.link_no(8), "OA-23", 120, svc=SVC, posted=D(2026, 4, 25), payer=SEC, patient=2, secondary=SEC, primary=P["bcbs"])]
    w.load(rows + [late(D(2026, 5, 18))])
    w.run(TODAY)
    assert item(w) is None, w.snb()
    lists, _notes = checked(w)
    assert lists["listed"] == [] and lists["gap"] == [], lists


def test_the_second_insurers_answer_before_the_first_payers_newest_one_still_answers_it(w):
    """The first payer put the service on the deductible on Apr 1 and again on May 2 (it answered a resend the same way); the
    second insurer answered in between, on Apr 20. It was asked: the newest answer of the first payer asks it nothing new."""
    on_patient(w)
    second_answers(w, status="1")
    on_patient(w, paid_on="2026-05-02", trace=F.check_no(300))
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    w.run("2026-06-20")
    assert item(w) is None, w.snb()
    lists, _notes = checked(w, "2026-06-20")
    assert lists["listed"] == [] and lists["gap"] == [], lists


def test_the_second_insurer_refusing_as_not_the_first_leaves_the_bill_to_send(w):
    """Cigna was billed first by mistake and said another payer pays first (CO-22, Mar 20). Blue Cross then put the service
    on the deductible (Apr 1). Cigna has not been asked for that share yet: listed."""
    second_answers(w, on="2026-03-20", status="1", adj_=[("CO", "22", 150)])
    on_patient(w)
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    w.run(TODAY)
    # (until the read of 24 Dec 2026 the row said only that nobody had billed it: Cigna has to see Blue Cross's answer now)
    assert state(w) == ("work_now", "second_needs_new_answer", 12000), w.snb()
    basis, words = item(w)["state_basis"], json.dumps(said(w))
    assert "refused the claim on Mar 20, 2026, before Anthem / BCBS answered on Apr 1, 2026" in basis, basis
    assert "had not answered yet" in words and "first payer's refusal" not in words and "it has not seen that answer" in words, words


# ============================================================================== the first payer changed its answer since
def test_a_bill_the_first_payer_paid_since_is_the_ordinary_case(w):
    """Blue Cross answered again on Apr 28 and paid $90, leaving $30 of coinsurance: that share is the item's, not the $120."""
    on_patient(w)
    first_payer(w, 8, paid_on="2026-04-28", trace=F.check_no(300))
    w.load(ema_claim(8) + [late(D(2026, 5, 28))])
    w.run("2026-05-29")
    f = item(w)
    assert (f["work_state"], f["shortfall_cents"]) == ("work_now", 3000), w.snb()
    assert not json.loads(f["evidence"]).get("wholly_on_patient")


def test_a_bill_the_first_payer_paid_in_full_since_is_no_item(w):
    on_patient(w)
    first_payer(w, 8, paid_on="2026-04-28", trace=F.check_no(300), lines=[(S, "99213", 150, 120, [("CO", "45", 30)], {"allowed_cents": 12000})])
    w.load(ema_claim(8, paid=120) + [late(D(2026, 5, 18))])
    w.run(TODAY)
    assert item(w) is None, w.snb()
    assert (w.wiring().get("snb_answered_since"), w.wiring().get("snb_answered_since_cents")) == (1, 12000), w.wiring()


def test_a_bill_the_first_payer_denied_since_is_the_denials(w):
    """Blue Cross answered again on Apr 28 and denied the service (CO-16): the denial is the work, never this share too."""
    on_patient(w)
    first_payer(w, 8, paid_on="2026-04-28", trace=F.check_no(300), lines=[(S, "99213", 150, 0, [("CO", "16", 150)])])
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    w.run(TODAY)
    assert item(w) is None, w.snb()
    assert w.wiring().get("snb_answered_since_cents") == 12000, w.wiring()
    lists, _notes = checked(w)
    assert lists["listed"] == [] and lists["gap"] == [], lists


def test_a_bill_the_first_payer_took_its_answer_back_on_is_no_item(w):
    """Blue Cross reversed its answer on Apr 28 and has not answered again: there is no share to bill until it does."""
    on_patient(w)
    remit(w.s, trace=F.check_no(300), paid_on="2026-04-28", payer="BLUE CROSS TEST", status="22",
          claims=[{"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA",
                   "lines": [(S, "99213", -150, 0, [("CO", "45", -30), ("PR", "1", -120)], {"allowed_cents": -12000})]}])
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    w.run(TODAY)
    assert item(w) is None, w.snb()
    assert w.wiring().get("snb_answered_since_cents") == 12000, w.wiring()
    lists, _notes = checked(w)
    assert lists["listed"] == [] and lists["gap"] == [], lists


@pytest.mark.parametrize("later", [[("CO", "18", 150)], [("CO", "45", 150)], []], ids=["a_copy", "a_notice", "no_reason"])
def test_a_later_answer_that_says_nothing_of_the_service_leaves_the_share_as_it_was(w, later):
    """Blue Cross answered again on Apr 28 and denied nothing: a resend refused as a duplicate, a $0 notice with only its
    contract's write-down, or a line with no reason. What it said on Apr 1 stands."""
    on_patient(w)
    first_payer(w, 8, paid_on="2026-04-28", trace=F.check_no(300), lines=[(S, "99213", 150, 0, later)])
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    w.run(TODAY)
    f = item(w)
    assert (f["work_state"], f["shortfall_cents"], str(f["payment_date"])[:10]) == ("work_now", 12000, "2026-04-01"), w.snb()
    assert checked(w)[0]["listed"] == [("secondary_not_billed", 12000)]


# ============================================================================== not this rule's
def test_a_service_denied_beside_the_deductible_is_the_denials(w):
    """CO-16 took $50 of it and the deductible the other $70: the denial's item works the service, and its answer may change
    the share."""
    on_patient(w, cents=70, extra=[("CO", "16", 50)], allowed=70)
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    w.run(TODAY)
    assert item(w) is None, w.snb()
    assert w.wiring().get("snb_denied_beside_cents") == 7000, w.wiring()


@pytest.mark.parametrize("second,counter", [("Self Pay", "snb_self_pay"), (None, "snb_no_second_payer"),
                                            (P["bcbs"], "snb_same_payer")])
def test_no_second_insurer_to_bill_makes_no_item_and_is_counted(w, second, counter):
    on_patient(w)
    w.load(ema_on_patient(second=second) + [late(D(2026, 5, 18))])
    w.run(TODAY)
    assert item(w) is None, w.snb()
    assert w.wiring().get(counter) == 1 and w.wiring().get(counter + "_cents") == 12000, w.wiring()
    lists, _notes = checked(w)
    assert lists["listed"] == [] and lists["gap"] == [], lists


@pytest.mark.parametrize("first", ["wholly", "ordinary"])
def test_what_only_medicaid_could_be_asked_for_is_listed_whether_the_first_payer_paid_or_not(w, first):
    """Medicaid as the second insurer. A bill the first payer paid nothing on is listed (the owner's decision of 23 Dec 2026: until
    then it was only counted, snb_medicaid_second_whole, to have a figure to decide on), so it is counted nowhere else. So is a share
    beside the first payer's payment, at a plan whose price and record nothing on file shows, and the item says that less may come (1 Jan
    2027: until then it was only counted; tests/test_what_a_medicaid_second_still_owes.py has the rest)."""
    if first == "wholly":
        on_patient(w)
        w.load(ema_on_patient(second="KENTUCKY MEDICAID") + [late(D(2026, 5, 18))])
    else:
        first_payer(w, 8)
        w.load(ema_claim(8, second="KENTUCKY MEDICAID") + [late(D(2026, 5, 18))])
    w.run(TODAY)
    counts = {k: v for k, v in w.wiring().items() if k.startswith("snb_medicaid")}
    assert state(w) == ("work_now", "open", 12000 if first == "wholly" else 3000) and counts == {}, (w.snb(), counts)
    assert "so less may come" in item(w)["title"], item(w)["title"]


def test_an_answer_that_is_not_the_payers_ema_bills_first_is_no_share_of_its(w):
    """EMA bills Medicare first, and the only answer on file is another company's, on its own deductible: that company is the
    second insurer (or a wrong plan), and the share is not the first payer's."""
    on_patient(w)
    w.load(ema_claim(8, second=SUP, paid=None, co45=None, primary=P["medicare"], payer=P["medicare"]) + [late(D(2026, 5, 18))],
           [ar(8, second=SUP, current=150, primary=P["medicare"])])
    w.run(TODAY)
    assert item(w) is None, w.snb()
    assert w.wiring().get("snb_first_payer_differs_cents") == 12000, w.wiring()
    lists, _notes = checked(w)
    assert lists["listed"] == [] and lists["gap"] == [], lists


def test_a_bill_past_the_second_insurers_limit_is_counted_not_listed(w, monkeypatch):
    """Cigna's own limit (May 31), confirmed by its manual, has passed by more than a month: a loss, counted with its dollars in both."""
    confirm_filing(monkeypatch, r"^Cigna$")
    on_patient(w)
    w.load(ema_on_patient() + [late(D(2026, 7, 8))])
    w.run("2026-07-10")
    assert item(w) is None, w.snb()
    assert w.wiring().get("snb_past_limit_cents") == 12000, w.wiring()
    lists, _notes = checked(w, "2026-07-10")
    assert lists["listed"] == [] and lists["gap"] == [] and lists["past_window"] == [("secondary_not_billed", 12000)], lists


def test_no_ema_line_and_no_carrier_named_is_counted_not_listed(w):
    on_patient(w)
    w.load([late(D(2026, 5, 18))])
    w.run(TODAY)
    assert item(w) is None
    assert w.wiring().get("snb_no_ema_line_cents") == 12000, w.wiring()


def test_a_person_who_billed_it_keeps_the_item_and_its_answer_closes_or_lists_it(w):
    """The biller marked it billed: it waits on the second insurer. That insurer then puts all of it on its own deductible
    ($0): the item says so, and is never dropped."""
    on_patient(w)
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    w.run(TODAY)
    fid = item(w)["finding_id"]
    assert actions.apply_status(w.conn, fid, "appealed", "Billed: Cigna", None, "Biller One", at="2026-05-20T15:00:00+00:00")
    w.conn.commit()
    w.run("2026-05-22")
    f = item(w)
    assert (f["finding_id"], f["status"], f["work_state"]) == (fid, "appealed", "waiting"), f
    second_answers(w, on="2026-06-10")
    w.run("2026-06-12")
    f = item(w)
    assert (f["finding_id"], f["status"], f["work_state"], f["state_rule"]) == (fid, "appealed", "work_now", "second_pays_nothing"), f
    assert "put the whole allowed amount on the patient ($120.00, deductible); billed to Cigna, which paid nothing and left $120.00 to the patient" \
        in f["title"], f["title"]


def test_a_person_who_billed_it_sees_it_paid(w):
    """The same, and the second insurer pays the $120: done, with the money, and never "the first payer paid"."""
    on_patient(w)
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    w.run(TODAY)
    fid = item(w)["finding_id"]
    assert actions.apply_status(w.conn, fid, "appealed", "Billed: Cigna", None, "Biller One", at="2026-05-20T15:00:00+00:00")
    w.conn.commit()
    second_answers(w, paid=120, on="2026-06-10")
    w.run("2026-06-12")
    (f,) = w.items("finding_id = ?", fid)
    assert f["work_state"] == "done" and "put the whole allowed amount on the patient ($120.00, deductible); billed to Cigna, which paid $120.00" \
        in f["title"], f


# ============================================================================== ranked by the second insurer's own record
def _record(w, n0, bills, paid_on_first, *, second="CIGNA TEST", year=2025, last="", first="", member=None):
    """`bills` earlier bills, a visit each, wholly on the first payer's deductible ($100), that the second insurer answered: it
    paid the first `paid_on_first` of them in full and left the others to the patient. Each is another patient's, unless
    `member` names one."""
    for i in range(bills):
        n = n0 + i
        day = dt.date(year, 1 + i % 12, 3 + i % 20)
        who = {"last": last or f"SAMPLE{n}", "first": first or f"DELTA{n}", "member": member or f"TESTMEMBER{n}"}
        got = 100 if i < paid_on_first else 0
        left = [("PR", "1", 100 - got)] if got < 100 else []
        remit(w.s, trace=F.check_no(n * 2), paid_on=(day + dt.timedelta(days=20)).isoformat(), payer="BLUE CROSS TEST", status="1",
              claims=[{"pcn": F.claim_id(n), **who,
                       "lines": [(day.isoformat(), "99213", 150, 0, [("CO", "45", 50), ("PR", "1", 100)], {"allowed_cents": 10000})]}])
        remit(w.s, trace=F.check_no(n * 2 + 1), paid_on=(day + dt.timedelta(days=40)).isoformat(), payer=second, status="2",
              claims=[{"pcn": F.claim_id(n), **who,
                       "lines": [(day.isoformat(), "99213", 150, got, [("CO", "45", 50), *left], {"allowed_cents": 10000})]}])


def test_the_rank_is_the_second_insurers_own_record_of_such_bills(w):
    """Twelve earlier bills of other patients like this one: Cigna paid 3 and left 9 to the patient. The $120 is worth a
    quarter of its dollars in the ranking, and the words name the count."""
    _record(w, 400, 12, 3)
    on_patient(w)
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    w.run(TODAY)
    f = item(w)
    assert (f["shortfall_cents"], f["expected_value_cents"], f["recovery_n"]) == (12000, 3000, 12), f
    assert round(f["recovery_rate"], 2) == 0.25 and "Cigna" in f["recovery_basis"] and "3 of the 12" in f["recovery_basis"], f["recovery_basis"]


def test_too_few_answers_of_its_own_fall_back_on_every_second_insurers(w):
    """Two answers of Cigna's are no record: the ranking uses every second insurer's answers to such bills, and says so."""
    _record(w, 400, 2, 2)
    _record(w, 450, 18, 9, second="HUMANA TEST")
    on_patient(w)
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    w.run(TODAY)
    f = item(w)
    assert f["recovery_n"] == 20 and round(f["recovery_rate"], 2) == 0.55, (f["recovery_n"], f["recovery_rate"], f["recovery_basis"])
    assert "11 of the 20" in f["recovery_basis"] and "2" in f["recovery_basis"], f["recovery_basis"]


PAIRS = 12           # patients whose first bill the insurer answered one way and whose next one it answered too


def _positions(w, n0, first_paid, next_paid, *, second="CIGNA TEST"):
    """PAIRS patients with two earlier bills each: the insurer answered the first of each alike (paid, or left to the patient),
    and paid the second of the first `next_paid` of them."""
    for i in range(PAIRS):
        who = dict(last=f"SAMPLE{n0 + i}", first=f"DELTA{n0 + i}", member=f"TESTMEMBER{n0 + i}")
        _record(w, n0 + 2 * i, 1, int(first_paid), second=second, year=2024, **who)
        _record(w, n0 + 2 * i + 1, 1, int(i < next_paid), second=second, year=2025, **who)


@pytest.mark.parametrize("was,next_paid,did,expect", [
    (True, 12, "paid the share", "expect it to pay this one"),
    (False, 1, "left the share to the patient", "expect the same answer")])
def test_the_insurers_last_answer_for_this_patient_outweighs_its_record(w, was, next_paid, did, expect):
    """Cigna's plan covers a deductible or it does not, and the patient's last bill says which: ranked by what second insurers
    did next with patients in the same position, not by Cigna's record as a whole; the step says which answer to expect."""
    _positions(w, 500, was, next_paid)
    _record(w, 700, 1, int(was), last="SAMPLE", first="DELTA", member="MEMBER000001")         # this patient's own last bill
    on_patient(w)
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    w.run(TODAY)
    f = item(w)
    odds = json.loads(f["evidence"])["second_odds"]
    assert (odds["level"], odds["last"], odds["n"], odds["paid_n"]) == ("patient", "paid" if was else "nothing", PAIRS, next_paid), odds
    assert (f["recovery_n"], round(f["recovery_rate"], 2)) == (PAIRS, round(next_paid / PAIRS, 2)), f
    assert f["expected_value_cents"] == round(12000 * next_paid / PAIRS, -2) or abs(f["expected_value_cents"] - 12000 * next_paid / PAIRS) < 2
    assert did in f["recovery_basis"] and f"{next_paid} of the {PAIRS}" in f["recovery_basis"], f["recovery_basis"]
    _verdict, step, _title, _why = said(w)
    assert expect in step and "Jan 3, 2025" in step, step


def test_another_patient_of_the_same_first_name_or_member_number_is_not_this_one(w):
    """A family shares a member number: the brother's bill says nothing of this patient's."""
    _positions(w, 500, True, 12)
    _record(w, 700, 1, 1, last="SAMPLE", first="OMEGA", member="MEMBER000001")
    _record(w, 710, 1, 1, last="SAMPLE", first="DELTA", member="MEMBER000009")
    on_patient(w)
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    w.run(TODAY)
    odds = json.loads(item(w)["evidence"])["second_odds"]
    assert odds["level"] == "payer" and "last" not in odds, odds


def test_a_bill_after_this_one_says_nothing_of_it(w):
    """The insurer's answer to a later visit is not the last one before this bill: it is left out of the patient's record."""
    _positions(w, 500, True, 12)
    n = 700
    for trace, payer, status, put in ((1, "BLUE CROSS TEST", "1", [("CO", "45", 50), ("PR", "1", 100)]), (2, "CIGNA TEST", "2", [("CO", "45", 50)])):
        remit(w.s, trace=F.check_no(n * 2 + trace), paid_on=f"2026-04-{10 + trace}", payer=payer, status=status,
              claims=[{"pcn": F.claim_id(n), "last": "SAMPLE", "first": "DELTA",
                       "lines": [("2026-03-20", "99213", 150, 100 if status == "2" else 0, put, {"allowed_cents": 10000})]}])
    on_patient(w)
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    w.run(TODAY)
    assert "last" not in json.loads(item(w)["evidence"])["second_odds"]


def test_with_no_record_at_all_it_ranks_at_its_dollars_and_says_so(w):
    on_patient(w)
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    w.run(TODAY)
    f = item(w)
    assert (f["expected_value_cents"], f["recovery_rate"]) == (12000, None), f
    assert f["recovery_basis"], "the words say there is no record"


# ============================================================================== D1: the first payer paid it since
CLAIM8 = dict(patient=2, secondary=SEC, primary=P["bcbs"])       # EMA claim 8 as ema_on_patient makes it


def paid_on_paper(dollars, *, posted=D(2026, 4, 28), link=8, **kw):
    """Blue Cross's later payment by a paper check that no 835 on file carries, as EMA posted it on claim `link`."""
    return pay(F.link_no(link), "PAPER-77", dollars, svc=SVC, posted=posted, payer=P["bcbs"], **{**CLAIM8, **kw})


def test_a_bill_the_first_payer_paid_since_on_a_paper_check_is_no_item(w):
    """Blue Cross put $120 on the deductible (Apr 1), then paid the $120 itself on a paper check only EMA shows (Apr 28): nothing is
    left for Cigna, and nobody wrote anything off. Counted with its dollars; the weekly check has no line for it either, now
    or once the payment is a month old."""
    on_patient(w)
    w.load(ema_on_patient() + [paid_on_paper(120), late(D(2026, 5, 18))])
    for day in (TODAY, "2026-05-29"):
        w.run(day)
        assert item(w) is None, w.snb()
        assert (w.wiring().get("snb_answered_since"), w.wiring().get("snb_answered_since_cents")) == (1, 12000), w.wiring()
        lists, _notes = checked(w, day)
        assert not any(lists.values()), (day, lists)


def test_what_the_first_payer_paid_since_comes_off_and_is_named(w):
    """The same, and the paper check is $90: Cigna is billed for the $30 left. The words name the $120, the payment and the $30, never
    a write-off, and the claim goes with both of Blue Cross's EOBs."""
    on_patient(w)
    w.load(ema_on_patient() + [paid_on_paper(90), late(D(2026, 5, 18))])
    w.run(TODAY)
    assert state(w) == ("work_now", "open", 3000), w.snb()
    verdict, step, title, why = said(w)
    assert "put the whole allowed amount on the patient ($120.00, deductible) and paid $90.00 since: $30.00 left" in title, title
    assert "put the whole allowed amount on the patient on Apr 1, 2026 ($120.00 of deductible) and paid $90.00 since; $30.00 is still open" \
        in verdict, verdict
    assert "Bill Cigna for $30.00 (deductible)" in step and "and paid $90.00 since" in step and "both of" in step, step
    for text in (verdict, step, title, why):
        assert "wrote" not in text and not any(x in text for x in NEVER_SAYS), text
    for day in (TODAY, "2026-05-29"):
        w.run(day)
        assert checked(w, day)[0]["listed"] == [("secondary_not_billed", 3000)] and checked(w, day)[0]["gap"] == [], checked(w, day)


def test_an_adjustment_that_closed_the_rest_is_still_a_write_off(w):
    """Blue Cross paid $90 since and somebody wrote the other $30 off: that $30 is Cigna's to answer, and the write-off is named."""
    on_patient(w)
    w.load(ema_on_patient() + [paid_on_paper(90), adj(F.link_no(8), "Small balance write-off", 30, svc=SVC, posted=D(2026, 4, 29), **CLAIM8),
                               late(D(2026, 5, 18))])
    w.run(TODAY)
    assert state(w) == ("work_now", "open", 3000) and "EMA wrote the share off" in item(w)["title"], item(w)
    assert checked(w)[0]["listed"] == [("secondary_not_billed", 3000)], checked(w)


def test_a_payment_that_closed_the_line_by_itself_leaves_nothing(w):
    """Blue Cross answered again by paper, allowed $100 this time and paid it, its own write-down taking the other $20: the line is closed
    by the payer's answer, and nobody wrote a share off."""
    on_patient(w)
    w.load(ema_on_patient() + [paid_on_paper(100), adj(F.link_no(8), "CO-45", 20, svc=SVC, posted=D(2026, 4, 28), contractual=True, payer=P["bcbs"],
                                                       **CLAIM8), late(D(2026, 5, 18))])
    for day in (TODAY, "2026-05-29"):
        w.run(day)
        assert item(w) is None and w.wiring().get("snb_answered_since_cents") == 12000, w.snb()
        lists, _notes = checked(w, day)
        assert not any(lists.values()), (day, lists)


def test_the_first_answers_own_check_under_a_wrong_number_is_no_payment_since(w):
    """EMA posted the $90 of Blue Cross's own remittance under a mistyped check number: that is the payment the share was left beside,
    never one made since. The $30 is still Cigna's."""
    first_payer(w, 8)
    w.load(ema_claim(8, check="WRONG-NUMBER-1") + [late(D(2026, 5, 18))])
    w.run(TODAY)
    assert state(w) == ("work_now", "open", 3000), w.snb()
    assert checked(w)[0]["listed"] == [("secondary_not_billed", 3000)], checked(w)


def test_a_later_payment_the_payer_took_back_pays_nothing(w):
    """The paper check was taken back: the $120 is the patient's again, and Cigna's to answer."""
    on_patient(w)
    w.load(ema_on_patient() + [paid_on_paper(120), pay(F.link_no(8), "PAPER-78", -120, svc=SVC, posted=D(2026, 5, 4), payer=P["bcbs"], **CLAIM8),
                               late(D(2026, 5, 18))])
    w.run(TODAY)
    assert state(w) == ("work_now", "open", 12000), w.snb()


def test_an_ordinary_share_the_first_payer_paid_since_is_no_item_either(w):
    """Blue Cross paid $90 on its 835 and left $30, then paid the $30 on a paper check: the same reading, whatever it paid at first."""
    first_payer(w, 8)
    w.load(ema_claim(8) + [paid_on_paper(30), late(D(2026, 5, 18))])
    w.run("2026-05-29")
    assert item(w) is None, w.snb()
    assert w.wiring().get("snb_answered_since_cents") == 3000, w.wiring()
    lists, _notes = checked(w, "2026-05-29")
    assert not any(lists.values()), lists


def billed_again(w, paid, *, share=0, on="2026-04-28", mods="", svc=S):
    """The same visit billed again as claim 9 for the same patient, and Blue Cross's own 835 of it: `paid` dollars, `share` on the patient."""
    lines = [(svc, "99213", 150, paid, [("CO", "45", 150 - paid - share), *([("PR", "2", share)] if share else [])],
              {"allowed_cents": (paid + share) * 100, "modifiers": json.dumps([mods]) if mods else None})]
    remit(w.s, trace=F.check_no(301), paid_on=on, payer="BLUE CROSS TEST", status="1",
          claims=[{"pcn": F.claim_id(9), "last": "SAMPLE", "first": "DELTA", "lines": lines}])


def ema_claim_9(paid, *, posted=D(2026, 4, 30), co45=30):
    return ema_claim(9, paid=paid, co45=co45, posted=posted, check=F.check_no(301), second=SEC)


TAKEN_OFF = dict(svc=SVC, posted=D(2026, 4, 20))


@pytest.mark.parametrize("posted", [True, False], ids=["posted", "not_posted"])
def test_a_visit_billed_again_and_paid_there_is_no_item(w, posted):
    """The visit was billed again as claim 9, Blue Cross paid the $120 there (Apr 28), and claim 8 was taken off with an adjustment. The
    service is paid: no list asks Cigna for it, whether EMA has posted that payment yet or not."""
    on_patient(w)
    billed_again(w, 120)
    rows = ema_on_patient() + [adj(F.link_no(8), "BILLED IN ERROR", 120, **TAKEN_OFF, **CLAIM8)]
    w.load(rows + (ema_claim_9(120) if posted else [charge(F.link_no(9), svc=SVC, **CLAIM8)]) + [late(D(2026, 5, 18))],
           [ar(8, current=0), ar(9, current=0 if posted else 150)])
    for day in (TODAY, "2026-05-29"):
        w.run(day)
        assert not w.items("signal = 'SECONDARY_NOT_BILLED' AND COALESCE(stale, 0) = 0"), w.snb()
        assert w.wiring().get("snb_answered_since_cents") == 12000, w.wiring()
        lists, _notes = checked(w, day)
        assert not any(lists.values()), (day, lists)


def test_a_visit_billed_again_leaves_one_share_never_two(w):
    """The visit was billed again as claim 9 and Blue Cross paid $90 there, leaving $30: that $30 is claim 9's item, and claim 8's $120 is
    no second one."""
    on_patient(w)
    billed_again(w, 90, share=30)
    w.load(ema_on_patient() + [adj(F.link_no(8), "BILLED IN ERROR", 120, **TAKEN_OFF, **CLAIM8)] + ema_claim_9(90) + [late(D(2026, 5, 28))],
           [ar(8, current=0), ar(9, current=30)])
    w.run("2026-06-01")
    f = item(w)
    assert (f["patient_control_number"], f["shortfall_cents"]) == (F.claim_id(9), 3000), w.snb()


@pytest.mark.parametrize("how", ["same day", "another service", "another patient", "another day"])
def test_another_claims_payment_that_is_not_this_services_leaves_the_share(w, how):
    """A second claim of the same code is another service when the payer answered both the same day, when a modifier says so, or when the
    patient or the date is another: its payment pays nothing here."""
    on_patient(w)
    if how == "another patient":
        remit(w.s, trace=F.check_no(301), paid_on="2026-04-28", payer="BLUE CROSS TEST", status="1",
              claims=[{"pcn": F.claim_id(9), "last": "SAMPLE", "first": "OMEGA", "lines": [(S, "99213", 150, 120, [("CO", "45", 30)], {"allowed_cents": 12000})]}])
        rows = ema_claim(9, paid=120, posted=D(2026, 4, 30), check=F.check_no(301), second=SEC, patient=3)
    else:
        other = "2026-03-09" if how == "another day" else S
        billed_again(w, 120, on="2026-04-01" if how == "same day" else "2026-04-28", mods="59" if how == "another service" else "", svc=other)
        rows = ema_claim(9, paid=120, posted=D(2026, 4, 30), check=F.check_no(301), second=SEC, svc=dt.date.fromisoformat(other))
    w.load(ema_on_patient() + rows + [late(D(2026, 5, 18))])
    w.run(TODAY)
    f = item(w)
    assert f and (f["patient_control_number"], f["shortfall_cents"]) == (F.claim_id(8), 12000), (w.snb(), w.wiring())
    assert checked(w)[0]["listed"] == [("secondary_not_billed", 12000)], checked(w)


def billed_by_a_person(w, at="2026-05-20T15:00:00+00:00", today=TODAY):
    """The biller marks the listed item billed to Cigna; returns its id."""
    w.run(today)
    fid = item(w)["finding_id"]
    assert actions.apply_status(w.conn, fid, "appealed", "Billed: Cigna", None, "Biller One", at=at)
    w.conn.commit()
    return fid


def the_item(w, fid):
    (f,) = w.items("finding_id = ?", fid)
    return f


@pytest.mark.parametrize("shape", ["wholly", "ordinary"])
def test_a_billed_item_the_first_payer_paid_itself_closes_and_is_never_dropped(w, shape):
    """The biller sent the bill to Cigna; Blue Cross then paid the share itself on a paper check. The item stays the biller's and is done:
    who paid, when and how much, with the payment as its proof. It is no money that billing Cigna brought back."""
    share = 120 if shape == "wholly" else 30
    if shape == "wholly":
        on_patient(w)
        w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    else:
        first_payer(w, 8)
        w.load(ema_claim(8) + [late(D(2026, 5, 18))])
    fid = billed_by_a_person(w)
    w.load([paid_on_paper(share, posted=D(2026, 6, 5)), late(D(2026, 6, 10))])
    w.run("2026-06-12")
    f = the_item(w, fid)
    assert (f["stale"] or 0, f["status"], f["work_state"], f["recovered_cents"] or 0) == (0, "resolved", "done", 0), f["state_basis"]
    assert "billed to Cigna, and Anthem / BCBS paid it itself since" in f["title"], f["title"]
    verdict, step, _title, why = said_of(w, fid, "2026-06-12")
    for text in (verdict, step, why):
        assert "Ask Cigna" not in text and "never billed" not in text, text
    assert f"Anthem / BCBS paid ${share}.00 itself on Jun 5, 2026" in verdict, verdict
    lists, _notes = checked(w, "2026-06-12")
    assert not any(lists.values()), lists


def said_of(w, fid, today):
    """`said` of one item by its id, on whatever list it is."""
    f = the_item(w, fid)
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    try:
        verdict = story.explain(w.conn, fid, today=today)["verdict"]["sentence"]
        step = story.next_step(w.conn, fid, today=today)
    finally:
        w.conn.row_factory = was
    return verdict, json.dumps(step, ensure_ascii=False), f["title"], f["state_basis"] or ""


def test_a_billed_item_the_first_payer_paid_in_part_asks_cigna_for_the_rest(w):
    on_patient(w)
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    fid = billed_by_a_person(w)
    w.load([paid_on_paper(90, posted=D(2026, 6, 5)), late(D(2026, 6, 10))])
    w.run("2026-06-12")
    f = the_item(w, fid)
    assert (f["stale"] or 0, f["status"], f["work_state"], f["state_rule"], f["shortfall_cents"]) == (0, "appealed", "waiting", "work_waiting", 3000), \
        f["state_basis"]


def test_a_resend_the_first_payer_denied_never_drops_the_bill_a_person_sent(w):
    """The biller sent the bill to Cigna; Blue Cross then denied a copy of the claim for missing information (CO-16). Cigna has not
    answered: the item stays the biller's, waits for Cigna, and comes back on its follow-up day."""
    on_patient(w)
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    fid = billed_by_a_person(w)
    remit(w.s, trace=F.check_no(301), paid_on="2026-06-05", payer="BLUE CROSS TEST", status="1",
          claims=[{"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA", "lines": [(S, "99213", 150, 0, [("CO", "16", 150)])]}])
    w.load([late(D(2026, 6, 10))])
    for today, state in (("2026-06-12", ("waiting", "work_waiting")), ("2026-07-20", ("work_now", "follow_up_due"))):
        w.run(today)
        f = the_item(w, fid)
        assert (f["stale"] or 0, f["status"], f["work_state"], f["state_rule"], f["shortfall_cents"]) == (0, "appealed", *state, 12000), f["state_basis"]
        # (the refusal of the copy is closed with its reason: Blue Cross had put the whole visit on the patient)
        assert [x["finding_id"] for x in w.items("shortfall_cents > 0 AND COALESCE(stale, 0) = 0 AND work_state <> 'done'")] == [fid]
        assert [(x["signal"], x["state_rule"]) for x in w.items("COALESCE(stale, 0) = 0 AND work_state = 'done'")] == [
            ("DENIED_MISSING_INFO", "applied_to_patient_share")]


# ============================================================================== D4: a bill with more than one line of the code
KEY2 = "2026-03-02|11301"


def lesion(paid, share, reason, *, mods=None):
    """One shave removal (11301, $150) as Blue Cross answered it: `paid` dollars, `share` on the patient, the rest its write-down."""
    left = [("PR", reason, share)] if share else []
    return (S, "11301", 150, paid, [("CO", "45", 150 - paid - share), *left],
            {"allowed_cents": (paid + share) * 100, "modifiers": json.dumps([mods]) if mods else None})


def two_lesions_in_ema(paid=0, co45=120):
    """EMA's one line for both: 2 units, $300 charged."""
    return ema_claim(8, paid=paid, co45=co45, cpt="11301", amount=300, units=2.0)


def checked2(w, today=TODAY):
    got = w.audit(today)
    return {k: [(x[1], x[2]) for x in v if x[0] == KEY2] for k, v in got.items()}


TWO_LINES = {
    # Blue Cross's two lines of the code: what it did with each; EMA's payment; the share of both; the words that name it
    "both on the deductible": ([(0, 120, "1"), (0, 60, "1")], 0, 18000, "($180.00, deductible)"),
    "one on the deductible, one paid with coinsurance": ([(0, 120, "1"), (48, 12, "2")], 48, 13200, "$132.00 (deductible, coinsurance)"),
    "one on the deductible, one paid in full": ([(0, 120, "1"), (60, 0, "")], 60, 12000, "($120.00, deductible)"),
    "both paid with coinsurance": ([(96, 24, "2"), (48, 12, "2")], 144, 3600, "$36.00 (coinsurance)"),
}


@pytest.mark.parametrize("shape", TWO_LINES, ids=[k.replace(" ", "_") for k in TWO_LINES])
def test_every_line_of_the_code_the_first_payer_left_a_share_on_is_asked_for(w, shape):
    """Two lesions of one code on one claim: the second insurer is asked for what the first payer left on both lines, and the weekly
    check counts the same dollars. A line paid in full beside one on the deductible is another lesion, never that one paid since."""
    lines, paid, cents, words = TWO_LINES[shape]
    first_payer(w, 8, lines=[lesion(*x, mods="59" if i else None) for i, x in enumerate(lines)])
    w.load(two_lesions_in_ema(paid) + [late(D(2026, 5, 18))])
    w.run(TODAY)
    assert state(w) == ("work_now", "open", cents), (w.snb(), w.wiring())
    verdict, step, title, why = said(w)
    assert words in title and f"${cents // 100}.00" in step, (title, step)
    for text in (verdict, step, title, why):
        assert "wrote" not in text and "paid $0.00" not in text, text
    if paid and "one paid in full" not in shape:
        assert f"paid ${paid}.00 on Apr 1, 2026 and left ${cents // 100}.00" in verdict, verdict
    assert checked2(w)["listed"] == [("secondary_not_billed", cents)] and checked2(w)["gap"] == [], checked2(w)


def answered(w, lines, on, trace, *, status="1", n=8, suffix=None, number=None):
    """Blue Cross's 835 of claim `n` (`suffix`: another claim of the same bill; `number`: its own number for the claim)."""
    extra = {"payer_claim_control_number": number} if number else {}
    return remit(w.s, trace=F.check_no(trace), paid_on=on, payer="BLUE CROSS TEST", status=status,
                 claims=[{"pcn": F.claim_id(n, suffix) if suffix else F.claim_id(n), "last": "SAMPLE", "first": "DELTA", "lines": lines, **extra}])


@pytest.mark.parametrize("shape", ["whole", "paid"])
def test_two_lesions_on_two_claims_of_the_bill_are_two_shares(w, shape):
    """The two lesions went on two claims of the visit, answered Apr 1 and Apr 10; EMA billed both. Both shares are asked for."""
    a, b, paid, cents = ((0, 120, "1"), (0, 60, "1"), 0, 18000) if shape == "whole" else ((96, 24, "2"), (48, 12, "2"), 144, 3600)
    answered(w, [lesion(*a)], "2026-04-01", 108)
    answered(w, [lesion(*b)], "2026-04-10", 301, suffix=2)
    w.load(two_lesions_in_ema(paid) + [late(D(2026, 5, 18))])
    w.run(TODAY)
    assert state(w) == ("work_now", "open", cents), (w.snb(), w.wiring())
    assert checked2(w)["listed"] == [("secondary_not_billed", cents)], checked2(w)


def test_the_same_claim_answered_again_is_asked_for_once(w):
    """The claim with both lesions was sent again and answered the same way (Apr 20): $180, never $360."""
    both = [lesion(0, 120, "1"), lesion(0, 60, "1", mods="59")]
    answered(w, both, "2026-04-01", 108)
    answered(w, both, "2026-04-20", 301)
    w.load(two_lesions_in_ema() + [late(D(2026, 5, 18))])
    w.run(TODAY)
    assert state(w) == ("work_now", "open", 18000), (w.snb(), w.wiring())
    assert checked2(w)["listed"] == [("secondary_not_billed", 18000)], checked2(w)


def test_a_later_answer_to_one_line_settles_that_line_alone(w):
    """Blue Cross answered the second lesion again on Apr 20 and paid it: the first one's $120 is still on the deductible."""
    answered(w, [lesion(0, 120, "1"), lesion(0, 60, "1", mods="59")], "2026-04-01", 108)
    answered(w, [lesion(60, 0, "", mods="59")], "2026-04-20", 301)
    w.load(two_lesions_in_ema() + [pay(F.link_no(8), F.check_no(301), 60, cpt="11301", svc=SVC, posted=D(2026, 4, 22), payer=P["bcbs"], **CLAIM8),
                                   late(D(2026, 5, 18))])
    w.run(TODAY)
    assert state(w) == ("work_now", "open", 12000), (w.snb(), w.wiring())
    assert checked2(w)["listed"] == [("secondary_not_billed", 12000)], checked2(w)


def test_a_new_answer_that_puts_both_lesions_on_one_line_leaves_neither(w):
    """Blue Cross answered both lesions again on one line of two units and paid it all: nothing is left of either share."""
    answered(w, [lesion(0, 120, "1"), lesion(0, 60, "1", mods="59")], "2026-04-01", 108)
    answered(w, [(S, "11301", 300, 180, [("CO", "45", 120)], {"allowed_cents": 18000})], "2026-04-20", 301)
    w.load(two_lesions_in_ema() + [pay(F.link_no(8), F.check_no(301), 180, cpt="11301", svc=SVC, posted=D(2026, 4, 22), payer=P["bcbs"], **CLAIM8),
                                   late(D(2026, 5, 18))])
    w.run(TODAY)
    assert item(w) is None, w.snb()
    assert not any(checked2(w).values()), checked2(w)


# ========================================================================== D3: the same answer given again changes nothing
@pytest.mark.parametrize("again", ["the same answer", "taken back and given again", "a smaller share"])
def test_an_answer_only_ema_holds_still_answers_the_bill_after_the_first_payer_repeats_itself(w, again):
    """EMA alone shows Cigna's $0 answer of Apr 20; Blue Cross then answered the claim the same way again on Apr 25. Cigna's
    answer came after the day Blue Cross first put the visit on the patient, so the bill was never "never billed"."""
    on_patient(w)
    if again == "taken back and given again":
        on_patient(w, paid_on="2026-04-25", trace=F.check_no(300), status="22")
    on_patient(w, paid_on="2026-04-25", trace=F.check_no(301), cents=100 if again == "a smaller share" else 120)
    w.load(ema_on_patient() + [pay(F.link_no(8), "PAPER-7", 0, svc=SVC, posted=D(2026, 4, 20), payer=SEC, allowed=120, reason="PR-1", **CLAIM8),
                               late(D(2026, 5, 18))])
    w.run(TODAY)
    assert item(w) is None, w.snb()
    assert w.wiring()["snb_second_answered_ema"] == 1, w.wiring()
    lists, _notes = checked(w)
    assert lists["listed"] == [] and lists["gap"] == [], lists


def test_the_same_answer_given_again_starts_no_wait_anew(w):
    """Blue Cross sent the claim on to Cigna itself on Apr 1. Its answer to a resend, the same, came on May 18: the 45 days a
    forwarded claim waits count from Apr 1, so on May 20 Cigna is chased."""
    on_patient(w, status="19", crossover="CIGNA TEST")
    on_patient(w, paid_on="2026-05-18", trace=F.check_no(300))
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    w.run(TODAY)
    assert state(w) == ("work_now", "open", 12000), (w.snb(), w.wiring())
    assert "Apr 1, 2026" in said(w)[1] and "May 18" not in said(w)[1], said(w)[1]
    lists, _notes = checked(w)
    assert lists["listed"] == [("open_balance_in_window", 12000)] and lists["gap"] == [], lists


@pytest.mark.parametrize("did", ["dismissed", "appealed"])
def test_the_same_answer_given_again_leaves_a_persons_item_as_it_was(w, did):
    """A person let the bill go (or billed Cigna), and Blue Cross then answered a resend the same way: that is no new share, so
    it stays the item the person decided, and nothing comes back on the list."""
    on_patient(w)
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    if did == "appealed":
        fid = billed_by_a_person(w)
    else:
        w.run(TODAY)
        fid = item(w)["finding_id"]
        assert actions.apply_status(w.conn, fid, "dismissed", "Cigna never covers the deductible", None, "Biller One", at="2026-05-20T15:00:00+00:00")
        w.conn.commit()
    on_patient(w, paid_on="2026-05-22", trace=F.check_no(300))
    w.load([late(D(2026, 5, 23))])
    w.run("2026-05-25")
    f = the_item(w, fid)
    assert (f["status"], f["work_state"], f["stale"] or 0) == (did, "waiting" if did == "appealed" else "accepted", 0), f["state_basis"]
    assert [x["finding_id"] for x in w.items("signal = 'SECONDARY_NOT_BILLED'")] == [fid]


# ================================================================= D2: what the second insurer owes once it answered the bill
OWES = {
    # Cigna's answer to the $120 billed to it: what it allowed, what it paid, its reasons
    "all but its own coinsurance": (120, 96, [("CO", "45", 30), ("PR", "2", 24)]),
    "a lower price of its own": (100, 80, [("CO", "45", 50), ("PR", "2", 20)]),
}


def cigna_answers(w, allowed, paid, reasons, *, on="2026-06-10", trace=208, status="2"):
    return remit(w.s, trace=F.check_no(trace), paid_on=on, payer="CIGNA TEST", status=status,
                 claims=[{"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA",
                          "lines": [(S, "99213", 150, paid, reasons, {"allowed_cents": allowed * 100})]}])


@pytest.mark.parametrize("shape", OWES, ids=[k.replace(" ", "_") for k in OWES])
def test_a_second_insurer_that_paid_all_it_owes_closes_the_bill(w, shape):
    """Blue Cross paid nothing, so Cigna owes its own allowed amount less the share it sets for the patient. It paid that: the bill is
    done as Paid, and Cigna is never asked for what it left to the patient."""
    allowed, paid, reasons = OWES[shape]
    on_patient(w)
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    fid = billed_by_a_person(w)
    cigna_answers(w, allowed, paid, reasons)
    w.run("2026-06-12")
    f = the_item(w, fid)
    assert (f["stale"] or 0, f["status"], f["work_state"], f["recovered_cents"]) == (0, "resolved", "done", paid * 100), (f["title"], f["state_basis"])
    note = json.loads(f["evidence"])["paid_later"]
    assert (note["billed_cents"], note["owed_cents"]) == (12000, paid * 100), note
    assert f"${paid}.00" in f["auto_note"] and "$0.00" not in f["auto_note"], f["auto_note"]


def test_a_second_insurer_that_paid_less_than_it_owes_is_asked_for_the_rest(w):
    """Cigna allowed $120, left $24 to the patient and refused $36 of the rest for missing information: it owes $96 and paid $60."""
    on_patient(w)
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    fid = billed_by_a_person(w)
    cigna_answers(w, 120, 60, [("CO", "45", 30), ("PR", "2", 24), ("CO", "16", 36)])
    w.run("2026-06-12")
    f = the_item(w, fid)
    assert (f["status"], f["work_state"], f["state_rule"], f["shortfall_cents"]) == ("appealed", "work_now", "work_answered", 3600), f["state_basis"]
    assert "$36.00 of the $96.00 it owes is left" in f["state_basis"], f["state_basis"]


@pytest.mark.parametrize("shape", ["835", "835, a lower price of its own", "EMA alone", "ordinary share"])
def test_a_second_insurer_that_left_it_to_the_patient_too_says_to_bill_the_patient(w, shape):
    """Cigna paid nothing and put the bill on its own deductible. It owes nothing, and asking it why is no work: the item says to move
    the amount to the patient in EMA and send one statement."""
    share = {"835, a lower price of its own": 100, "ordinary share": 30}.get(shape, 120)
    if shape == "ordinary share":
        first_payer(w, 8)
        w.load(ema_claim(8) + [late(D(2026, 5, 18))])
    else:
        on_patient(w)
        w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    fid = billed_by_a_person(w)
    if shape == "EMA alone":
        w.load([pay(F.link_no(8), "PAPER-78", 0, svc=SVC, posted=D(2026, 6, 10), payer=SEC, allowed=120, reason="PR-1", **CLAIM8)])
    else:
        cigna_answers(w, share, 0, [("OA", "23", 120), ("PR", "1", 30)] if share == 30 else [("CO", "45", 150 - share), ("PR", "1", share)])
    w.run("2026-06-12")
    f = the_item(w, fid)
    assert (f["stale"] or 0, f["status"], f["work_state"], f["state_rule"], f["shortfall_cents"]) == \
        (0, "appealed", "work_now", "second_pays_nothing", share * 100), f["state_basis"]
    verdict, step, title, why = said_of(w, fid, "2026-06-12")
    for text in (verdict, step, title, why):
        assert "it owes" not in text and "why, if the answer" not in text and "work its answer" not in text and "earlier bills" not in text, text
        assert "Not billed" not in text and "never billed" not in text, text
    assert verdict.startswith("Work now: Billed to Cigna by Biller One on May 20, 2026") and "filing limit" not in verdict, verdict
    assert f"Bill the patient ${share}.00" in step and "to the patient's responsibility in EMA" in step and "send one statement" in step, step
    assert "Cigna answered on Jun 10, 2026" in why and f"left ${share}.00 to the patient" in why, why
    assert f"which paid nothing and left ${share}.00 to the patient" in title, title


def test_a_second_insurers_denial_of_the_bill_is_worked_and_never_called_money_it_owes(w):
    """Cigna refused the bill for missing information (CO-16): its answer is the work, and nothing says yet that it owes the $120."""
    on_patient(w)
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    fid = billed_by_a_person(w)
    cigna_answers(w, 0, 0, [("CO", "16", 150)])
    w.run("2026-06-12")
    f = the_item(w, fid)
    assert (f["status"], f["work_state"], f["state_rule"], f["shortfall_cents"]) == ("appealed", "work_now", "work_answered", 12000), f["state_basis"]
    assert "CO-16" in f["state_basis"] and "work its answer" in f["state_basis"] and "it owes" not in f["state_basis"], f["state_basis"]


# ============================ D3: the second insurer answered the whole claim, with no service lines (its reasons on the claim)
def whole_claim_answer(w, reasons, *, on="2026-04-20", status="4", paid=0, payer="CIGNA TEST", trace=208, n=8, svc=S):
    """The second insurer's 835 answers the claim as a whole: its reasons stand on the claim, and it sent no service lines."""
    tk = remit(w.s, trace=F.check_no(trace), paid_on=on, payer=payer, status=status,
               claims=[{"pcn": F.claim_id(n), "last": "SAMPLE", "first": "DELTA", "lines": [(svc, "99213", 150, paid, reasons)]}])
    c = w.s.conn
    c.execute("UPDATE adjustments SET line_key = NULL, level = 'claim' WHERE transaction_key = ?", (tk,))
    c.execute("DELETE FROM lines WHERE transaction_key = ?", (tk,))
    c.commit()
    return tk


def on_the_lists(w):
    """The items of the bill a biller sees on Work now or Waiting: [(signal, cents)], and the rows."""
    got = w.items("COALESCE(stale, 0) = 0 AND work_state IN ('work_now', 'waiting')")
    return [(f["signal"], f["shortfall_cents"]) for f in got], got


def refused_in_the_check(w):
    """The weekly check's lines of a share the second insurer refused, by list, and the items it calls wasted work (after `checked`)."""
    out = {k: [int(x["cents"]) for x in sc.audit_lists(w.conn, k, limit=1000) if x["category"] == "second_payer_denied"]
           for k in ("gap", "listed", "held", "past_window")}
    return {**out, "wasted": [(x["finding_id"], x["cents"]) for x in sc.audit_lists(w.conn, "wasted", limit=1000)]}


REFUSED = {"wrong_or_missing_information": ("4", "16"), "another_payer_first": ("4", "22"), "coverage_ended": ("4", "27"),
           "as_second_payer": ("2", "16")}


@pytest.mark.parametrize("shape", REFUSED)
@pytest.mark.parametrize("first", ["wholly", "ordinary"])
def test_a_second_insurers_refusal_of_the_whole_claim_carries_the_bill(w, first, shape):
    """Cigna refused the claim and named no service. It was billed, so nothing says 'never billed': its refusal is the one item, with
    the dollars Blue Cross left on the patient instead of $0.00."""
    status, reason = REFUSED[shape]
    cents = 12000 if first == "wholly" else 3000
    if first == "wholly":
        on_patient(w)
        w.load(ema_on_patient() + [late(D(2026, 5, 18))], [ar(8, current=120)])
    else:
        first_payer(w, 8)
        w.load(ema_claim(8) + [late(D(2026, 5, 18))])
    whole_claim_answer(w, [("CO", reason, 150)], status=status)
    w.run(TODAY)
    listed, rows = on_the_lists(w)
    assert listed == [("CLAIM_DENIED_UNPAID", cents)], [(f["title"], f["state_basis"]) for f in rows]
    f = rows[0]
    assert (f["work_state"], f["payer_group"]) == ("work_now", "Cigna"), f["state_basis"]
    counts = w.wiring()
    assert (counts.get("snb_second_answered_835"), counts.get("snb_second_answered_835_cents")) == (1, cents), counts
    verdict, step, title, why = said_of(w, f["finding_id"], TODAY)
    for text in (verdict, step, title, why):
        assert "never billed" not in text and "Nothing from Cigna" not in text and "$0.00" not in text, text
    usd = f"${cents / 100:.2f}"
    assert usd in title and "Cigna" in title and f"CO-{reason}" in title and "no service lines" in title, title
    assert f"BLUE CROSS TEST as primary on 2026-04-01 (${120 if first == 'wholly' else 90}.00)" in why, why
    assert (first == "wholly") == ("put on the patient by BLUE CROSS TEST" in why), why
    lists, _notes = checked(w)
    assert lists["gap"] == [] and lists["listed"] == [], lists
    assert refused_in_the_check(w) == {"gap": [], "listed": [cents], "held": [], "past_window": [], "wasted": []}


@pytest.mark.parametrize("again", [False, True], ids=["once", "the_first_payer_repeats_itself"])
def test_a_refusal_of_the_whole_claim_is_worked_on_the_bill_a_person_sent(w, again):
    """The biller sent the bill to Cigna, and Cigna refused the claim with no service lines. The biller's own item says so and stays the
    only one, also once Blue Cross answered a resend the same way."""
    on_patient(w)
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    fid = billed_by_a_person(w)
    whole_claim_answer(w, [("CO", "16", 150)], on="2026-06-10")
    if again:
        on_patient(w, paid_on="2026-06-11", trace=F.check_no(300))
    w.run("2026-06-12")
    listed, rows = on_the_lists(w)
    assert listed == [("SECONDARY_NOT_BILLED", 12000)], [(f["title"], f["state_basis"]) for f in rows]
    f = rows[0]
    assert (f["finding_id"], f["status"], f["work_state"], f["state_rule"]) == (fid, "appealed", "work_now", "work_answered"), f["state_basis"]
    assert "Cigna answered on Jun 10, 2026 (answered CO-16)" in f["state_basis"] and "work its answer" in f["state_basis"], f["state_basis"]
    said_of(w, fid, "2026-06-12")               # (the drawer reads an answer that names no line)
    assert checked(w, "2026-06-12")[0]["gap"] == [] and refused_in_the_check(w)["gap"] == [], refused_in_the_check(w)


@pytest.mark.parametrize("how", ["put it on the patient", "paid it", "refused it, then paid it"])
def test_a_second_insurers_other_answers_to_the_whole_claim_end_the_bill(w, how):
    """Cigna answered the whole claim: it left the $120 to the patient too, or paid it. Nothing is left to bill or to work with it."""
    on_patient(w)
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    if "refused" in how:
        whole_claim_answer(w, [("CO", "16", 150)])
    put = "patient" in how
    whole_claim_answer(w, [("OA", "23", 30)] + ([("PR", "1", 120)] if put else []), status="2", paid=0 if put else 120, on="2026-05-05", trace=209)
    w.run(TODAY)
    listed, rows = on_the_lists(w)
    assert [x for x in listed if x[0] != "REMIT_NOT_POSTED"] == [], [(f["title"], f["state_basis"]) for f in rows]
    counts = w.wiring()
    assert (counts.get("snb_second_answered_835"), counts.get("snb_second_answered_835_cents")) == (1, 12000), counts
    lists, _notes = checked(w)
    assert not any(lists.values()) and not any(refused_in_the_check(w).values()), (lists, refused_in_the_check(w))


@pytest.mark.parametrize("first", ["wholly", "ordinary"])
def test_a_payment_of_the_whole_claim_never_drops_the_bill_a_person_sent(w, first):
    """Cigna paid the claim the biller sent it, with no service lines to say what for. The item stays the biller's, on Work now, until EMA
    posts that payment on the service: then it is done as Paid, with what arrived."""
    share = 120 if first == "wholly" else 30
    if first == "wholly":
        on_patient(w)
        w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    else:
        first_payer(w, 8)
        w.load(ema_claim(8) + [late(D(2026, 5, 18))])
    fid = billed_by_a_person(w)
    whole_claim_answer(w, [("OA", "23", 150 - share)], status="2", paid=share, on="2026-06-10")
    w.run("2026-06-12")
    f = the_item(w, fid)
    assert (f["stale"] or 0, f["status"], f["work_state"], f["shortfall_cents"]) == (0, "appealed", "work_now", share * 100), f["state_basis"]
    verdict, step, _title, why = said_of(w, fid, "2026-06-12")
    for text in (verdict, step, why):
        assert "$0" not in text and "no payment" not in text and "a denial" not in text, text
    assert f"paid ${share}.00 for the whole claim" in why and "Post it in EMA" in step, (why, step)
    w.load([pay(F.link_no(8), F.check_no(208), share, svc=SVC, posted=D(2026, 6, 18), payer=SEC, **CLAIM8)])
    w.run("2026-06-20")
    f = the_item(w, fid)
    assert (f["stale"] or 0, f["status"], f["work_state"], f["recovered_cents"]) == (0, "resolved", "done", share * 100), f["state_basis"]


def test_a_second_insurer_that_left_the_whole_claim_to_the_patient_says_to_bill_the_patient(w):
    """The biller sent the bill to Cigna, which put the claim on its own deductible and named no service: the patient's to pay (D2)."""
    on_patient(w)
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    fid = billed_by_a_person(w)
    whole_claim_answer(w, [("OA", "23", 30), ("PR", "1", 120)], status="2", on="2026-06-10")
    w.run("2026-06-12")
    f = the_item(w, fid)
    assert (f["status"], f["work_state"], f["state_rule"], f["shortfall_cents"]) == ("appealed", "work_now", "second_pays_nothing", 12000), f["state_basis"]
    assert "Bill the patient $120.00" in said_of(w, fid, "2026-06-12")[1], said_of(w, fid, "2026-06-12")[1]


@pytest.mark.parametrize("patient", [False, True], ids=["nobody_paid", "the_patient_paid_one"])
def test_a_refusal_of_the_whole_claim_carries_every_service_of_the_visit(w, patient):
    """Two services of the visit, $120 and $60 on the deductible: one refusal, one item, worth what is left of both."""
    first_payer(w, 8, lines=[(S, "99213", 150, 0, [("CO", "45", 30), ("PR", "1", 120)], {"allowed_cents": 12000}),
                             (S, "17000", 100, 0, [("CO", "45", 40), ("PR", "1", 60)], {"allowed_cents": 6000})])
    w.load(ema_on_patient() + ema_claim(8, paid=0, co45=40, cpt="17000", amount=100) + [late(D(2026, 5, 18))]
           + ([patient_paid(8, 6000, on_link=True, cpt="17000")] if patient else []))
    whole_claim_answer(w, [("CO", "16", 250)])
    w.run(TODAY)
    left = 12000 if patient else 18000
    listed, rows = on_the_lists(w)
    assert listed == [("CLAIM_DENIED_UNPAID", left)], [(f["title"], f["state_basis"]) for f in rows]
    codes = "99213" if patient else "17000, 99213"
    assert f"the ${left / 100:.2f} Anthem / BCBS left on the patient for {codes} (deductible)" in rows[0]["title"], rows
    checked(w)
    assert refused_in_the_check(w) == {"gap": [], "listed": [12000] if patient else [12000, 6000], "held": [], "past_window": [], "wasted": []}


@pytest.mark.parametrize("how", ["before the first payer answered", "from another plan", "taken back since"])
def test_a_refusal_that_answers_nothing_of_the_share_leaves_the_bill_to_send(w, how):
    """Cigna was asked first by mistake and refused, a plan the patient had before refused, or Cigna took its refusal back: Cigna still
    has to be billed for the $120. That is the one item, with no $0.00 item of the refusal beside it."""
    on_patient(w)
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    if how == "from another plan":
        whole_claim_answer(w, [("CO", "27", 150)], payer="AETNA TEST")
    else:
        whole_claim_answer(w, [("CO", "22", 150)], on="2026-03-20" if "before" in how else "2026-04-20")
    if "back" in how:
        whole_claim_answer(w, [("CO", "22", -150)], on="2026-05-05", trace=209, status="22")
    w.run(TODAY)
    listed, rows = on_the_lists(w)
    assert listed == [("SECONDARY_NOT_BILLED", 12000)], [(f["title"], f["state_basis"]) for f in rows]
    assert "never billed" in rows[0]["title"], rows[0]["title"]
    lists, _notes = checked(w)
    assert lists["listed"] == [("secondary_not_billed", 12000)] and lists["gap"] == [] and not any(refused_in_the_check(w).values()), lists


def test_a_refused_claim_whose_share_the_patient_paid_is_no_item(w):
    on_patient(w)
    w.load(ema_on_patient() + [patient_paid(8, 12000, on_link=True), late(D(2026, 5, 18))])
    whole_claim_answer(w, [("CO", "16", 150)])
    w.run(TODAY)
    assert on_the_lists(w)[0] == [], on_the_lists(w)[1]
    assert w.wiring().get("snb_patient_paid") == 1, w.wiring()
    assert not any(checked(w)[0].values()) and not any(refused_in_the_check(w).values()), refused_in_the_check(w)


def test_a_refusal_names_a_share_the_first_payer_put_on_the_patient_twice_once(w):
    """Blue Cross answered a resend the same way: $120 is on the patient, never $240."""
    on_patient(w)
    on_patient(w, paid_on="2026-04-08", trace=F.check_no(300))
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    whole_claim_answer(w, [("CO", "16", 150)])
    w.run(TODAY)
    listed, rows = on_the_lists(w)
    assert listed == [("CLAIM_DENIED_UNPAID", 12000)] and "($120.00)" in rows[0]["state_basis"] and "$240" not in rows[0]["state_basis"], rows


# ===================================================================================== D8: the words agree with each other
@pytest.mark.parametrize("posted", [True, False], ids=["posted", "not_posted"])
def test_a_waiting_bill_says_one_thing_about_posting_and_never_that_the_first_payer_paid(w, posted):
    """While the bill waits its 30 days, the reason and the step say the same: EMA holds Blue Cross's $0 answer (its write-down shows
    it), or it does not and posting it is the step. Blue Cross put it on the patient: it never "paid"."""
    on_patient(w)
    w.load((ema_on_patient() if posted else ema_claim(8, paid=None, co45=None)) + [late(D(2026, 4, 10))],
           [ar(8, current=120 if posted else 150, as_of=D(2026, 4, 10))])
    w.run("2026-04-12")
    assert item(w)["state_rule"] == "second_bill_wait", item(w)["state_basis"]
    _verdict, step, _title, why = said(w, "2026-04-12")
    assert ("EMA has posted it" in why) == posted, why
    assert ("EMA has not posted it yet" in step) == (not posted), step
    assert not any(x in step for x in ("Anthem / BCBS paid on", "that payment", "payment of", "first payer's payment")), step
    assert ("Anthem / BCBS put the whole allowed amount on the patient on Apr 1, 2026, and the practice bills Cigna when EMA posts that "
            "answer") in step, step


def test_a_share_a_spending_account_reason_names_has_a_name_too(w):
    """PR-187 alone holds the share: the title and the steps name it, with no empty brackets and no word twice."""
    on_patient(w, reason="187")
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    w.run(TODAY)
    assert state(w) == ("work_now", "open", 12000), w.snb()
    texts = said(w)
    assert "($120.00, spending account share)" in texts[2] and "$120.00 of spending account share" in texts[0], texts
    assert "If it leaves the spending account share to the patient too, move it to the patient in EMA and send one statement." in texts[1], texts[1]
    assert not any(x in t for t in texts for x in ("the the", ", )", "()")), texts
