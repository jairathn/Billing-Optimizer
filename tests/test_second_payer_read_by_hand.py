"""
Shares a second payer owes, read by hand (24 Dec 2026): every item of the list was read against its raw rows, and each kind
of mistake the pages made is a rule with a test here (remitwatch/second_payer.py says what each one reads).

Every row is invented (tests/ema_fixtures.py, the builders of tests/test_detect_second_payer_more.py). EMA's reports go
through the real readers and the posting ledger, the Detector runs as the cycle runs it, and each test runs on the server's
file store and on the compact in-memory store a serverless run works on.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3

import pytest

from remitwatch import second_payer as sp, silence, states, story
from tests import ema_fixtures as F
from tests.test_detect_second_payer_more import (_env, MED835, S, SEC, SUP, SVC, W, ar, ema_claim, ema_medicare,  # noqa: F401
                                                 first_payer, late, medicare_crossed, patient_paid)
from tests.test_ema_wiring import adj, charge, pay, remit

D = dt.date
P = F.PAYERS


@pytest.fixture(params=["file", "compact"])
def w(request, tmp_path, monkeypatch):
    got = W(request.param, tmp_path, monkeypatch)
    yield got
    got.close()


def item(w, code=None):
    """Claim 8's listed share (of `code`)."""
    got = [f for f in w.items("signal = 'SECONDARY_NOT_BILLED' AND COALESCE(stale, 0) = 0") if code in (None, f["procedure_code"])
           and f["patient_control_number"].startswith(F.bill_id(8))]
    assert len(got) <= 1, got
    return got[0] if got else None


def state(w, code=None):
    f = item(w, code)
    return f and (f["work_state"], f["state_rule"], f["shortfall_cents"])


def said(w, today, code=None):
    """What the pages say of the item: (the verdict's sentence, the next step's action, every step, the title, the Why line)."""
    f = item(w, code)
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    try:
        verdict = story.explain(w.conn, f["finding_id"], today=today)["verdict"]["sentence"]
        step = story.next_step(w.conn, f["finding_id"], today=today)
    finally:
        w.conn.row_factory = was
    return verdict, step["action"], " ".join(step.get("steps") or []), f["title"], f["state_basis"] or ""


def paid_before(k, *, days, payer=SUP, check=None, primary=P["medicare"]):
    """EMA claim 40+k of another visit: Medicare paid it on Oct 6, 2025, and the second payer's payment was posted `days` later."""
    n, svc, on = 40 + k, D(2025, 9, 1) + dt.timedelta(days=k), D(2025, 10, 6)
    kk = dict(patient=k % 4, secondary=payer, primary=primary, svc=svc)
    return [charge(F.link_no(n), **kk),
            pay(F.link_no(n), F.check_no(400 + k), 72, posted=on, payer=primary, **kk),
            adj(F.link_no(n), "CO-45", 60, posted=on, contractual=True, payer=primary, **kk),
            pay(F.link_no(n), check or f"PAPER-{k}", 18, posted=on + dt.timedelta(days=days), payer=payer, **kk)]


def pays_on_paper(days=60, n=5, **kw):
    return [r for k in range(n) for r in paid_before(k, days=days, **kw)]


# ============================================================ 1: a payer that pays without a remittance, EMA's report too short
def fits(why):
    """The page keeps 300 characters of a reason: this one would fit whole with a long insurer's name and EMA's note beside it."""
    return len(why) + 34 - len(SUP) + len("; EMA has a billing note on this line: read it") <= 300


def test_a_payment_no_file_could_show_yet_is_waited_for(w):
    """Medicare sent the claim on (Apr 1) to a supplement whose payments no remittance ever carried; EMA posts them 60 days
    after Medicare's. EMA's report ends on Apr 15: on May 20 the payment is not due, so it is no work yet."""
    medicare_crossed(w, 8)
    w.load(pays_on_paper() + ema_medicare(8) + [late(D(2026, 4, 15))])
    w.run("2026-05-20")
    assert state(w) == ("waiting", "second_unseen_wait", 1800), w.snb()
    f = item(w)
    assert f["follow_up_on"] == "2026-05-31"
    why = f["state_basis"]
    assert "this payer pays without an electronic remittance; EMA's report of Apr 15, 2026 ends before its payment would show" in why, why
    assert "TEST MEDIGAP LIFE" in why.upper() and "check on May 31, 2026" in why, why
    assert fits(why), why


def test_once_that_day_has_passed_nothing_is_known_while_emas_report_ends_before(w):
    """The payer's usual day has passed and no report on file reaches it: the payment may have been posted weeks ago (until 29 Dec 2026 it
    was listed as work; tests/test_nothing_came_back.py). It cannot be checked until a newer report is loaded."""
    medicare_crossed(w, 8)
    w.load(pays_on_paper() + ema_medicare(8) + [late(D(2026, 4, 15))])
    w.run("2026-05-31")
    assert state(w) == ("waiting", "second_unseen_wait", 1800), w.snb()
    w.run("2026-06-10")
    assert state(w) == ("cant_check", silence.RULE, 1800), w.snb()
    verdict, action, steps, title, why = said(w, "2026-06-10")
    assert action == silence.STEP, action
    # its own usual time, 60 days after Medicare's answer of Apr 1, 2026: longer than the 45 days a forwarded claim gets
    assert "its answer was due by May 31, 2026, and EMA's reports on file end on Apr 15, 2026" in why and fits(why), why
    for text in (verdict, action, title):
        assert "never billed" not in text and "Bill the" not in text, text


def test_near_its_last_day_the_share_is_listed_though_emas_report_ends_before(w):
    """Two weeks before the day the payer must have the claim nobody may wait for a report any more: the share is work, and its step looks
    for the payment in EMA before anybody calls."""
    first_payer(w, 8, status="19", crossover=SEC)
    w.load(pays_on_paper(days=40, payer=SEC, primary=P["bcbs"]) + ema_claim(8) + [late(D(2026, 4, 15))])
    w.run("2026-05-18")
    f = item(w)
    assert (f["appeal_deadline"], f["work_state"], f["state_rule"]) == ("2026-05-31", "work_now", "open"), (w.snb(), f["appeal_deadline"])
    verdict, action, steps, title, why = said(w, "2026-05-18")
    assert action.startswith("Look in EMA for Cigna's payment") and "only when there is none" in action, action
    assert "EMA's report of Apr 15, 2026 ends before it would show" in steps, steps
    assert steps.count("in EMA first") <= 1, steps              # its own step names the posting: the general look in EMA is not said twice
    for text in (verdict, action, title):
        assert "never billed" not in text and "Bill the" not in text, text
    assert "without an electronic remittance: look for its payment in EMA first" in verdict and "ends before it would show" in verdict, verdict
    assert fits(why), why


def test_once_emas_report_reaches_that_day_the_share_is_work_as_before(w):
    medicare_crossed(w, 8)
    w.load(pays_on_paper() + ema_medicare(8) + [late(D(2026, 6, 5))])
    w.run("2026-06-10")
    assert state(w) == ("work_now", "open", 1800), w.snb()
    verdict, action, steps, _title, _why = said(w, "2026-06-10")
    assert action.startswith("Look in EMA for TEST MEDIGAP LIFE's payment") and "only when there is none" in action, action
    assert "EMA's report of Jun 5, 2026 holds none" in steps + verdict, (steps, verdict)
    assert "Bill the patient only when TEST MEDIGAP LIFE says it did not cover the patient that day, or that its plan leaves the coinsurance" in steps, steps


def test_a_payer_whose_payments_come_with_remittances_is_asked_once_emas_report_reaches_the_day(w):
    """The same supplement, its five earlier payments each on a remittance of its own. That none came proves nothing by itself: EMA had
    posted a payment for 37 in 100 of such shares no remittance on file showed. With a report past the day, ask it."""
    for k in range(5):
        remit(w.s, trace=F.check_no(500 + k), paid_on="2025-12-05", payer=SUP, status="2",
              claims=[{"pcn": F.claim_id(40 + k), "last": "OTHER", "first": "ALPHA",
                       "lines": [((D(2025, 9, 1) + dt.timedelta(days=k)).isoformat(), "99213", 150, 18, [("OA", "23", 132)])]}])
    rows = [r for k in range(5) for r in paid_before(k, days=60, check=F.check_no(500 + k))]
    medicare_crossed(w, 8)
    w.load(rows + ema_medicare(8) + [late(D(2026, 4, 15))])
    w.run("2026-06-10")
    assert state(w) == ("cant_check", silence.RULE, 1800), w.snb()
    w.load([late(D(2026, 5, 20))])
    w.run("2026-06-10")
    assert state(w) == ("work_now", "open", 1800), w.snb()


def test_too_few_payments_to_know_wait_the_usual_45_days(w):
    """Two payments say nothing of how this payer pays: the 45 days a forwarded claim gets (May 16), not its 60."""
    medicare_crossed(w, 8)
    w.load(pays_on_paper(n=2) + ema_medicare(8) + [late(D(2026, 4, 15))])
    w.run("2026-06-10")
    assert state(w) == ("cant_check", silence.RULE, 1800), w.snb()
    assert "its answer was due by May 16, 2026" in item(w)["state_basis"], item(w)["state_basis"]
    w.load([late(D(2026, 5, 20))])
    w.run("2026-06-10")
    assert state(w) == ("work_now", "open", 1800), w.snb()


def test_a_second_payer_never_sent_the_claim_is_work_to_bill_once_a_report_shows_no_payment(w):
    """Nothing sent the claim on: that this payer's money comes on paper changes nothing, it has to be billed. Not before a report shows
    that the practice's own bill to it brought no payment (30 days after the first payer's answer: May 1)."""
    first_payer(w, 8, payer=MED835, lines=[(S, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})])
    w.load(pays_on_paper() + ema_medicare(8) + [late(D(2026, 4, 15))])
    w.run("2026-06-10")
    assert state(w) == ("cant_check", silence.RULE, 1800), w.snb()
    w.load([late(D(2026, 5, 2))])
    w.run("2026-06-10")
    assert state(w) == ("work_now", "open", 1800), w.snb()


def test_the_wait_ends_two_weeks_before_the_filing_limit(w):
    """A second payer that pays 80 days after the first and must have the claim within 90 days of the visit: the day to look
    is two weeks before that limit, never past it."""
    first_payer(w, 8, status="19", crossover=SEC)
    w.load(pays_on_paper(days=80, payer=SEC, primary=P["bcbs"]) + ema_claim(8) + [late(D(2026, 4, 15))])
    w.run("2026-05-16")
    f = item(w)
    assert f["appeal_deadline"] == "2026-05-31", f["appeal_deadline"]
    assert (f["work_state"], f["follow_up_on"]) == ("waiting", "2026-05-17"), (w.snb(), f["follow_up_on"])


# ============================================================ 2: EMA holds nothing of the bill
def test_a_bill_ema_does_not_hold_is_looked_up_in_ema_first(w):
    """The four such rows read by hand were all work: open the claim in EMA, and only without a payment there ask the payer or send it
    the claim. Until the payer's usual day it waits, as a bill EMA holds does."""
    medicare_crossed(w, 8)
    w.load(pays_on_paper() + [late(D(2026, 6, 20))])
    w.run("2026-05-20")
    assert state(w) == ("waiting", "second_unseen_wait", 1800), (w.snb(), w.wiring())
    _verdict, action, steps, _title, why = said(w, "2026-05-20")
    assert "EMA's reports on file hold nothing of this bill: look in EMA on May 31, 2026" in why and fits(why), why
    assert action.startswith("Wait for TEST MEDIGAP LIFE's payment until May 31, 2026") and "open the claim in EMA" in steps, (action, steps)
    w.run("2026-06-25")
    assert state(w) == ("work_now", "open", 1800), (w.snb(), w.wiring())
    verdict, action, steps, _title, why = said(w, "2026-06-25")
    assert action.startswith("Open the claim in EMA and look for TEST MEDIGAP LIFE's payment") and "only when there is none" in action, action
    assert "EMA's reports on file hold nothing of this bill" in steps and "pays without an electronic remittance" in steps, steps
    assert f"It never had the claim: send it with {MED835}'s remittance" in steps and fits(why), (steps, why)
    assert "only EMA itself shows whether it paid" in verdict and "never billed" not in verdict + action, verdict
    assert any("hold no line of this bill" in r["text"] for r in states.state_of(w.conn, item(w), today="2026-06-25")["evidence"]), w.snb()


# ------------------------------------------------------------------------------------------- the claims of the tests below
DED = [(S, "99213", 150, 0, [("CO", "45", 60), ("PR", "1", 90)], {"allowed_cents": 9000})]       # Medicare: all of it the deductible
TWO = [(S, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000}),
       (S, "17110", 200, 80, [("CO", "45", 100), ("PR", "2", 20)], {"allowed_cents": 10000})]


def two_in_ema(n=8, *more, second=SUP, office=72, office_off=60, cryo=80, cryo_off=100, primary=P["medicare"]):
    """EMA's claim n with the office visit and a 17110, each with Medicare's payment and write-down."""
    kk = dict(second=second, primary=primary, payer=primary)
    return (ema_claim(n, paid=office, co45=office_off, **kk) + ema_claim(n, paid=cryo, co45=cryo_off, cpt="17110", amount=200, **kk) + list(more))


def on_paper(n, cents, *, cpt="99213", posted=D(2026, 4, 20), payer=SUP, check="PAPER-8", svc=SVC, patient=2, **kw):
    """The second payer's own posting in EMA (a $0 one answers with no reason and no allowed amount), no remittance."""
    return pay(F.link_no(n), check, cents, cpt=cpt, svc=svc, posted=posted, payer=payer, patient=patient, secondary=payer,
               primary=P["medicare"], **kw)


def patients_row(amount, *, cpt="99213", as_of=D(2026, 5, 8), patient=2):
    return F.ar_row(party="Patient", coverage="Self-Pay", current=amount, svc=SVC, cpt=cpt, aging=as_of, patient=patient)


def sent(w, pcn, day, *, payer="MEDICARE TEST REGION", key=None, codes=("99213",)):
    """A claim file (837) the practice sent on `day`."""
    from remitwatch import x12_837
    c = w.conn
    x12_837.ensure_schema(c)
    key = key or f"K{pcn}{day}"
    c.execute("""INSERT INTO claims_837 (claim_837_key, bht_created, patient_control_number, total_charge_cents, frequency_code, payer_name,
                 service_date, filing_indicator) VALUES (?,?,?,?,?,?,?,?)""", (key, day + "T10:00:00", pcn, 15000, "1", payer, S, "MB"))
    for j, code in enumerate(codes):
        c.execute("""INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, charge_cents,
                     units, service_date) VALUES (?,?,?,?,?,?,?,?)""", (f"{key}L{j}", key, pcn, j + 1, code, 15000, 1, S))
    c.commit()


# ============================================================ 3, 17, 23: the second payer's $0 is posted in EMA, no remittance
def test_a_zero_answer_posted_in_ema_is_opened_and_read(w):
    medicare_crossed(w, 8)
    w.load(ema_medicare(8) + [on_paper(8, 0), late(D(2026, 7, 8))])
    w.run("2026-07-10")
    assert state(w) == ("work_now", "second_answered_zero", 1800), w.snb()
    verdict, action, steps, _title, why = said(w, "2026-07-10")
    assert "EMA posted TEST MEDIGAP LIFE's answer on Apr 20, 2026 with $0" in why and "read the reason" in why, why
    for text in (verdict, action, why):
        assert "never billed" not in text and "nothing from" not in text.lower() and "Bill the" not in text, text
    assert "Open TEST MEDIGAP LIFE's answer in EMA and read its reason" in action, action
    assert "move the $18.00 to the patient's responsibility" in steps, steps


def test_a_zero_answer_whose_share_ema_moved_to_the_patient_is_done(w):
    medicare_crossed(w, 8)
    w.load(ema_medicare(8) + [on_paper(8, 0), late(D(2026, 7, 8))], [patients_row(18, as_of=D(2026, 7, 8))])
    w.run("2026-07-10")
    assert state(w)[:2] == ("done", "patient_billed_in_ema"), w.snb()


def test_a_claim_sent_to_the_second_payer_after_its_zero_waits_as_before(w):
    """The practice sent it the claim again after that $0 answer: that send is what waits, never the old answer."""
    first_payer(w, 8, payer=MED835, lines=[(S, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})])
    sent(w, F.claim_id(8, 2), "2026-07-01", payer=SUP)
    w.load(ema_medicare(8) + [on_paper(8, 0), late(D(2026, 7, 8))])
    w.run("2026-07-10")
    assert state(w)[0] == "waiting", w.snb()


# ============================================================ 4: a supplement that does not cover the deductible
def other_bill(w, *, patient_paid_it=True, second_pays=20, year=2026, member="MEMBER000001", payer=None):
    """The same patient's visit of Jan 12: Medicare put $100 on the deductible (99213) and left $20 coinsurance on a 17110; the
    supplement paid `second_pays` of it on paper, and the patient the deductible."""
    svc = D(year, 1, 12)
    lines = [(svc.isoformat(), "99213", 150, 0, [("CO", "45", 50), ("PR", "1", 100)], {"allowed_cents": 10000}),
             (svc.isoformat(), "17110", 200, 80, [("CO", "45", 100), ("PR", "2", 20)], {"allowed_cents": 10000})]
    remit(w.s, trace=F.check_no(309), paid_on=f"{year}-02-02", payer=payer or MED835, status="19",
          claims=[{"pcn": F.claim_id(9), "last": "SAMPLE", "first": "DELTA", "member": member, "crossover": SUP, "lines": lines}])
    kk = dict(second=SUP, primary=P["medicare"], payer=P["medicare"], svc=svc, posted=D(year, 2, 4), check=F.check_no(309))
    rows = ema_claim(9, paid=0, co45=50, **kk) + ema_claim(9, paid=80, co45=100, cpt="17110", amount=200, **kk)
    rows.append(on_paper(9, second_pays, cpt="17110", svc=svc, posted=D(year, 2, 25), check="PAPER-9"))
    if patient_paid_it:
        rows.append(patient_paid(9, 10000, on_link=True, posted=D(year, 3, 1), svc=svc, primary=P["medicare"], secondary=SUP))
    return rows


def deductible_claim(w, lines=DED):
    medicare_crossed(w, 8, lines=lines)
    return ema_claim(8, second=SUP, primary=P["medicare"], payer=P["medicare"], paid=0, co45=60)


def test_a_deductible_the_plan_left_on_another_bill_is_the_patients(w):
    rows = other_bill(w) + deductible_claim(w)
    w.load(rows + [late(D(2026, 7, 8))])
    w.run("2026-07-10")
    assert state(w) == ("work_now", "second_skips_deductible", 9000), (w.snb(), w.wiring())
    verdict, action, steps, _title, why = said(w, "2026-07-10")
    assert action.startswith("Bill the patient $90.00: TEST MEDIGAP LIFE's plan does not cover the deductible"), action
    assert "Jan 12, 2026" in action and "which the patient paid" in action and "Do not bill TEST MEDIGAP LIFE" in action, action
    assert "it is the patient's to pay" in verdict, verdict
    assert json.loads(item(w)["evidence"])["second_deductible"]["deductible_cents"] == 10000


@pytest.mark.parametrize("other", [dict(payer="KY MEDICARE TEST"), dict(second_pays=15)], ids=["another Medicare contractor", "a part of the coinsurance"])
def test_the_other_bill_speaks_whichever_contractor_paid_it_and_whatever_part_of_the_coinsurance_came(w, other):
    """Medicare's yearly deductible is one, whichever state's contractor read the bill; and a plan that paid most of the coinsurance and left the
    deductible, which the patient paid, covers none (two rows of the second read of 24 Dec 2026)."""
    w.load(other_bill(w, **other) + deductible_claim(w) + [late(D(2026, 7, 8))])
    w.run("2026-07-10")
    assert state(w) == ("work_now", "second_skips_deductible", 9000), (w.snb(), w.wiring())


def test_of_a_mixed_share_the_deductible_is_the_patients_and_the_rest_is_asked_for(w):
    """A line that is part deductible, part coinsurance, at a plan that covers no deductible: one page asked the plan for both."""
    mixed = [(S, "99213", 150, 40, [("CO", "45", 60), ("PR", "1", 40), ("PR", "2", 10)], {"allowed_cents": 9000})]
    medicare_crossed(w, 8, lines=mixed)
    w.load(other_bill(w) + ema_claim(8, second=SUP, primary=P["medicare"], payer=P["medicare"], paid=40, co45=60) + [late(D(2026, 7, 8))])
    w.run("2026-07-10")
    assert state(w) == ("work_now", "open", 5000), (w.snb(), w.wiring())
    _verdict, action, steps, _title, _why = said(w, "2026-07-10")
    assert "The deductible of this line ($40.00) is the patient's: on this patient's bill of Jan 12, 2026" in steps, steps
    assert "Bill the patient that part, and ask TEST MEDIGAP LIFE for the other $10.00." in steps, steps
    # the request itself is for the coinsurance alone (25 Dec 2026: it asked for the whole share, above a step that gives part of it to the patient)
    assert "$10.00" in action and "coinsurance" in action and "$50.00" not in action and "deductible" not in action, action


def changed_answer(w, *, first=(54, 36), sent_to=SUP, again=None, n=8):
    """Medicare answers claim 8 on Apr 1 and sends it on; on May 10 it takes that answer back and answers again: $72 paid, $18 left."""
    line = lambda paid, left, sign=1: (S, "99213", 150 * sign, paid * sign, [("CO", "45", 60 * sign)] + ([("PR", "2", left * sign)] if left else [])      # noqa: E731
                                       + ([("CO", "50", 90 * sign)] if not paid and not left else []), {"allowed_cents": 9000 * sign})
    first_payer(w, n, payer=MED835, status="19", crossover=sent_to, lines=[line(*first)], trace=F.check_no(301))
    who = {"pcn": F.claim_id(n), "last": "SAMPLE", "first": "DELTA"}
    remit(w.s, trace=F.check_no(100 + n), paid_on="2026-05-10", payer=MED835, claims=[dict(who, status="22", lines=[line(*first, sign=-1)]),
                                                                                    dict(who, status="1", crossover=again, lines=[line(72, 18)])])


@pytest.mark.parametrize("first, words", [((54, 36), "had left $36.00 of this service to pay. If it paid that, nothing more is due: let this go with that reason."),
                                          ((80, 10), "had left $10.00 of this service to pay. If it paid that, only the difference is still due."),
                                          ((0, 0), "had left nothing of this service to pay then.")], ids=["more", "less", "refused"])
def test_a_share_the_first_payer_sent_on_with_an_older_answer_needs_the_new_one(w, first, words):
    """The page said "on file and was never billed" and to bill it, beside a remittance that names the insurer the claim went to (seven shares of
    the third comparison with the hand read, 25 Dec 2026). That insurer holds the old answer, and may have paid the old share."""
    changed_answer(w, first=first)
    w.load(ema_medicare(8, posted=D(2026, 5, 12)) + [late(D(2026, 7, 8))])
    w.run("2026-07-10")
    assert state(w) == ("work_now", "second_needs_new_answer", 1800), (w.snb(), w.wiring())
    verdict, action, steps, title, why = said(w, "2026-07-10")
    assert action.startswith("Send ") and "new remittance to TEST MEDIGAP LIFE and ask it to process the coinsurance ($18.00) again" in action, action
    assert "sent it the claim on Apr 1, 2026 with its first answer, and changed that answer on May 10, 2026" in action, action
    assert words in steps and "a corrected claim (or the new EOB" in steps, steps
    assert "it has not seen the new one" in verdict and "Not billed" not in verdict, verdict
    assert "never billed" not in title and "old answer" in title, title
    assert "sent TEST MEDIGAP LIFE" in why and "changed that answer on May 10, 2026" in why, why


def test_a_billing_note_nobody_read_comes_before_the_new_answer_and_ends_with_it(w):
    changed_answer(w)
    w.load(ema_medicare(8, posted=D(2026, 5, 12)) + [late(D(2026, 7, 8))],
           [ar(8, current=18, note="WO per LM", second=SUP, primary=P["medicare"], aging=D(2026, 5, 12))])
    w.run("2026-07-10")
    assert state(w) == ("work_now", "note_unread", 1800), (w.snb(), w.wiring())
    _verdict, action, steps, _title, _why = said(w, "2026-07-10")
    assert action.startswith("Read EMA's billing note on this claim first") and "new remittance to TEST MEDIGAP LIFE and ask it to process" in action and "; otherwise send " in action, action
    assert "sent it the claim on Apr 1, 2026 with its first answer" in action and "bill TEST MEDIGAP LIFE" not in action, action
    assert "had left $36.00 of this service to pay" in steps, steps


@pytest.mark.parametrize("how", ["the new answer went on too", "the first one never went on"])
def test_a_changed_answer_is_sent_again_only_where_the_old_one_alone_went_on(w, how):
    changed_answer(w, sent_to=None if how == "the first one never went on" else SUP, again=SUP if how == "the new answer went on too" else None)
    w.load(ema_medicare(8, posted=D(2026, 5, 12)) + [late(D(2026, 7, 8))])
    w.run("2026-07-10")
    assert state(w)[1] != "second_needs_new_answer", (w.snb(), w.wiring())
    assert "with its first answer" not in said(w, "2026-07-10")[1]


@pytest.mark.parametrize("how", ["pays it", "pays nothing", "pays a part and nobody the rest", "last year", "another member"])
def test_a_deductible_is_asked_of_the_plan_where_its_record_does_not_say_so(w, how):
    """The other bill shows the plan paid the deductible too, or nothing at all; or it is last year's, or another patient's."""
    part = how == "pays a part and nobody the rest"
    rows = other_bill(w, second_pays={"pays it": 120, "pays nothing": 0}.get(how, 15 if part else 20), patient_paid_it=not part, year=2025 if how == "last year" else 2026,
                      member="MEMBER000099" if how == "another member" else "MEMBER000001") + deductible_claim(w)
    w.load(rows + [late(D(2026, 7, 8))])
    w.run("2026-07-10")
    assert state(w) == ("work_now", "open", 9000), (how, w.snb())
    assert "second_deductible" not in json.loads(item(w)["evidence"])


def test_a_deductible_the_plan_left_beside_its_payment_of_the_claim_is_the_patients(w):
    medicare_crossed(w, 8, lines=DED + TWO[1:])
    w.load(two_in_ema(8, on_paper(8, 20, cpt="17110"), late(D(2026, 7, 8)), office=0))
    w.run("2026-07-10")
    assert state(w, "99213") == ("work_now", "second_skips_deductible", 9000), (w.snb(), w.wiring())
    assert "on this claim's 17110 (Apr 20, 2026) and left this deductible" in item(w, "99213")["state_basis"]


# ============================================================ 16: it answered the claim and left this line out
def test_a_second_payer_that_paid_the_claims_other_line_is_asked_about_this_one(w):
    medicare_crossed(w, 8, lines=TWO)
    w.load(two_in_ema(8, on_paper(8, 20, cpt="17110"), late(D(2026, 7, 8))))
    w.run("2026-07-10")
    assert state(w, "99213") == ("work_now", "second_left_this_line", 1800), w.snb()
    verdict, action, _steps, _title, why = said(w, "2026-07-10", "99213")
    assert "it paid $20.00 on 17110" in why and "ask why the coinsurance ($18.00) was left out" in why, why
    for text in (verdict, action, why):
        assert "never billed" not in text and "nothing from" not in text.lower(), text
    assert "find out why this line was left out" in action, action


# ============================================================ 15: it answered the first payer's refusal
def test_a_second_payer_that_answered_the_first_refusal_gets_the_new_remittance(w):
    first_payer(w, 8, paid_on="2026-03-20", payer=MED835, trace=F.check_no(208), lines=[(S, "99213", 150, 0, [("CO", "16", 150)])])
    first_payer(w, 8, paid_on="2026-05-01", payer=MED835, lines=[(S, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})])
    w.load(ema_medicare(8, posted=D(2026, 5, 3)) + [on_paper(8, 0, posted=D(2026, 3, 30)), late(D(2026, 7, 8))])
    w.run("2026-07-10")
    assert state(w) == ("work_now", "second_needs_new_answer", 1800), w.snb()
    assert " answered before this payment came" in item(w)["title"] and "never billed" not in item(w)["title"], item(w)["title"]
    verdict, action, steps, _title, why = said(w, "2026-07-10")
    assert f"answered before {MED835}" in why and f"Send {MED835}'s new remittance to TEST MEDIGAP LIFE" in why, why
    assert "never billed" not in verdict + action and "new remittance" in action and "May 1, 2026" in steps, (verdict, action, steps)
    assert "its first answer was to the first payer's refusal" in steps and "it has not seen that payment" in verdict, (verdict, steps)


# ============================================================ 8, 19: the claim's other lines hold the share already
def moved(w, patient_paid_cents, *, moved_share=True, ends=D(2026, 7, 8)):
    """Medicare put a $50 deductible on the 17110, the patient paid it, and Medicare's new answer moved it to the visit."""
    was = [(S, "99213", 150, 90, [("CO", "45", 60)], {"allowed_cents": 9000}),
           (S, "17110", 200, 50, [("CO", "45", 100), ("PR", "1", 50)], {"allowed_cents": 10000})]
    now = [(S, "99213", 150, 40, [("CO", "45", 60), ("PR", "1", 50)], {"allowed_cents": 9000}),
           (S, "17110", 200, 100 if moved_share else 50, [("CO", "45", 100)] + ([] if moved_share else [("PR", "1", 50)]), {"allowed_cents": 10000})]
    first_payer(w, 8, paid_on="2026-04-01", payer=MED835, trace=F.check_no(208), lines=was)
    if moved_share:         # Medicare takes its first answer back, then gives the new one
        first_payer(w, 8, paid_on="2026-05-01", payer=MED835, trace=F.check_no(209), status="22",
                    lines=[(s, c, -ch, -p, [(g, r, -a) for g, r, a in adj_], {}) for s, c, ch, p, adj_, _x in was])
    first_payer(w, 8, paid_on="2026-05-01", payer=MED835, lines=now)
    return two_in_ema(8, patient_paid(8, patient_paid_cents, on_link=True, cpt="17110", primary=P["medicare"], secondary=SUP), late(ends),
                      office=40, cryo=100 if moved_share else 50)


def test_what_the_patient_paid_before_the_deductible_moved_covers_it(w):
    w.load(moved(w, 5000))
    w.run("2026-07-10")
    assert state(w, "99213")[:2] == ("done", "share_covered_on_claim"), (w.snb(), w.wiring())
    assert "Nothing is open" in item(w, "99213")["state_basis"] and "17110" in item(w, "99213")["state_basis"]
    assert w.audit("2026-07-10")["gap"] == []           # the weekly check reads the claim's other line too


def test_only_the_rest_is_asked_where_the_patient_paid_a_part(w):
    w.load(moved(w, 3000))
    w.run("2026-07-10")
    got = state(w, "99213")
    assert got and got[0] == "work_now" and got[2] == 2000, (w.snb(), w.wiring())
    seen = w.audit("2026-07-10")
    assert seen["gap"] == [] and [x[0] for x in seen["listed"]] == ["2026-03-02|99213"], seen


@pytest.mark.parametrize("on_other,left", [(1800, 0), (1000, 800)])
def test_a_credit_on_the_claims_other_line_covers_the_share(w, on_other, left):
    """The patient paid the visit's share, and EMA holds the money as a credit on the claim's other line, which Medicare paid in
    full: the credit's own row says where it belongs, and the share is no second row beside it (only what it does not cover)."""
    first_payer(w, 8, payer=MED835, lines=[(S, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000}),
                                           (S, "17110", 200, 100, [("CO", "45", 100)], {"allowed_cents": 10000})])
    w.load(two_in_ema(8, patient_paid(8, on_other, on_link=True, cpt="17110", primary=P["medicare"], secondary=SUP), late(D(2026, 7, 8)),
                      office=72, cryo=100))
    w.run("2026-07-10")
    got = state(w, "99213")
    if left:
        assert got[0] == "work_now" and got[2] == left, (got, w.snb())
    else:
        assert got[:2] == ("done", "share_covered_on_claim") and "17110" in item(w, "99213")["state_basis"], (got, w.snb())
    seen = w.audit("2026-07-10")
    assert seen["gap"] == [] and [x[0] for x in seen["listed"]] == (["2026-03-02|99213"] if left else []), seen


def test_a_patient_who_paid_more_than_one_line_owed_covers_no_other_line_by_that_alone(w):
    """No credit on the other line and no share that moved: the share stays with the second payer, and the weekly check holds it."""
    first_payer(w, 8, payer=MED835, lines=[(S, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000}),
                                           (S, "17110", 200, 100, [("CO", "45", 100)], {"allowed_cents": 10000})])
    w.load(two_in_ema(8, patient_paid(8, 1800, on_link=True, cpt="17110", primary=P["medicare"], secondary=SUP), late(D(2026, 7, 8)),
                      office=72, cryo=100, cryo_off=82))
    w.run("2026-07-10")
    seen = w.audit("2026-07-10")
    assert state(w, "99213")[0] == "work_now" and [x[0] for x in seen["listed"]] == ["2026-03-02|99213"] and seen["gap"] == [], (w.snb(), seen)


# ============================================================ 5, 18, 21: a mark that is the first payer's, or another line's
def test_the_first_payers_corrected_claim_is_no_work_on_the_second_payers_share(w):
    """EMA's claim action says "corrected claim": it went to Medicare, which paid it since. Nobody billed the second payer."""
    first_payer(w, 8, paid_on="2026-03-20", payer=MED835, trace=F.check_no(208), lines=[(S, "99213", 150, 0, [("CO", "16", 150)])])
    first_payer(w, 8, paid_on="2026-04-10", payer=MED835, pcn=F.claim_id(8, 2),
                lines=[(S, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})])
    w.load(ema_medicare(8, posted=D(2026, 4, 12), action="Corrected Claim") + [late(D(2026, 7, 8))],
           [F.ar_row(claim=F.claim_id(8, 2), link=F.link_no(8), current=18, aging=D(2026, 7, 8), svc=SVC, patient=2, primary=P["medicare"],
                     secondary=SUP, action="Corrected Claim", follow=D(2026, 6, 1))])
    w.run("2026-07-10")
    assert state(w) == ("work_now", "open", 1800), w.snb()
    _verdict, action, steps, _title, why = said(w, "2026-07-10")
    assert action.startswith("Bill TEST MEDIGAP LIFE") and "$18.00" in action, action
    assert "corrected claim" not in (action + why).lower(), (action, why)


def test_a_follow_up_date_of_the_claims_other_line_holds_only_that_line(w):
    first_payer(w, 8, payer=MED835, lines=TWO)
    kk = dict(claim=F.claim_id(8), link=F.link_no(8), svc=SVC, patient=2, primary=P["medicare"], secondary=SUP, aging=D(2026, 7, 8))
    w.load(two_in_ema(8, late(D(2026, 7, 8))), [F.ar_row(current=18, **kk), F.ar_row(current=20, cpt="17110", follow=D(2026, 8, 20), **kk)])
    w.run("2026-07-10")
    assert state(w, "99213") == ("work_now", "open", 1800), w.snb()
    assert state(w, "17110")[0] == "waiting", w.snb()


# ============================================================ 12: EMA lists a claim to it that no claim file shows was sent
def listed_in_ema(w, *, files_to="2026-07-05", files_from="2026-02-20", second_sent=False, first_sent=True):
    first_payer(w, 8, payer=MED835, lines=[(S, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})])
    if first_sent:
        sent(w, F.claim_id(8), "2026-03-04")
    if second_sent:
        sent(w, F.claim_id(8, 2), "2026-04-06", payer=SUP)
    for k, day in enumerate((files_from, files_to)):
        sent(w, F.claim_id(70 + k), day, payer="TESTCARE HEALTH")
    kk = dict(link=F.link_no(8), svc=SVC, patient=2, primary=P["medicare"], secondary=SUP)
    w.load(ema_medicare(8) + [late(D(2026, 5, 8))], [F.ar_row(claim=F.claim_id(8, 2), coverage="Secondary", current=18, aging=D(2026, 5, 8), **kk)])


def test_a_second_claim_ema_lists_and_no_file_holds_is_checked_then_billed(w):
    listed_in_ema(w)
    w.run("2026-07-10")
    assert state(w) == ("work_now", "second_claim_not_seen", 1800), w.snb()
    assert item(w)["title"].endswith(": EMA lists a claim to it, and no claim file shows that it was sent"), item(w)["title"]
    verdict, action, steps, _title, why = said(w, "2026-07-10")
    assert "no claim file shows it was sent" in why and f"if it did not, bill TEST MEDIGAP LIFE with {MED835}" in why, why
    assert "Ask TEST MEDIGAP LIFE whether it has the claim" in action and "look at its submission history" in steps, (action, steps)
    assert "no known date" not in action + steps, (action, steps)
    assert "Apr 1, 2026" in steps, steps
    assert "never billed" not in verdict + action, (verdict, action)


@pytest.mark.parametrize("how", ["sent", "files end before", "files start after", "own claim not in the files"])
def test_a_second_claim_the_files_cannot_speak_of_waits_on_ema_as_before(w, how):
    listed_in_ema(w, second_sent=how == "sent", files_to="2026-05-10" if how == "files end before" else "2026-07-05",
                  files_from="2026-04-10" if how == "files start after" else "2026-02-20",
                  first_sent=how not in ("own claim not in the files", "files start after"))
    w.run("2026-07-10")
    assert state(w)[1] != "second_claim_not_seen", (how, w.snb())


@pytest.mark.parametrize("where", ["the A/R", "Production"])
@pytest.mark.parametrize("marked, waits", [(D(2026, 7, 8), True), (D(2026, 6, 10), False)], ids=["after the files end", "while the files run"])
def test_a_bill_marked_since_the_claim_files_ended_is_not_judged_by_them(w, where, marked, waits):
    """EMA has listed a claim to the second payer since May that never left. A biller has billed it since, and the claim files end before that day:
    the row stayed on the list after the work (the dress rehearsal of 30 Dec 2026). A mark the files do reach is still held against them."""
    listed_in_ema(w)
    mark = "Claim Billed To Secondary Tertiary Insurance"
    if where == "Production":
        w.rows = []
        w.load(ema_medicare(8, action=mark) + [late(marked)])
    else:
        w.load([], [F.ar_row(claim=F.claim_id(8, 2), coverage="Secondary", current=18, aging=marked, action=mark, link=F.link_no(8), svc=SVC, patient=2,
                             primary=P["medicare"], secondary=SUP)])
    w.run("2026-07-10")
    assert (state(w)[0] == "waiting") is waits and (state(w)[1] == "second_claim_not_seen") is not waits, (state(w), item(w)["state_basis"])


# ============================================================ 7, 14 and two insurers named
OTHER = "OMAHA TEST LIFE"


def test_the_insurer_the_first_payer_sent_the_claim_to_is_the_one_asked(w):
    """Medicare forwarded the claim to one insurer and EMA lists another: the claim is with the first of the two."""
    medicare_crossed(w, 8, carrier=OTHER)
    w.load(ema_medicare(8) + [late(D(2026, 7, 8))])
    w.run("2026-07-10")
    assert state(w)[:2] == ("work_now", "open"), w.snb()
    verdict, action, steps, title, why = said(w, "2026-07-10")
    assert title.startswith(f"99213: crossed over to {OTHER}, nothing paid by it yet") and f"EMA lists {SUP}" in title, title
    assert verdict.startswith(f"No payment from {OTHER} on file") and f"ask {OTHER} first" in verdict, verdict
    assert action.startswith(f"Ask {OTHER} for its payment of $18.00") and "Apr 1, 2026" in action, action
    assert f"It did not, and {SUP} did: send {SUP} the claim" in steps, steps
    assert f"bill that one only if {OTHER} did not cover the patient on Mar 2, 2026" in why, why


def test_one_insurer_spelled_two_ways_is_one_insurer(w):
    medicare_crossed(w, 8, carrier="Test Medigap Life Ins. Co.")
    w.load(ema_medicare(8) + [late(D(2026, 7, 8))])
    w.run("2026-07-10")
    assert "second_differs" not in json.loads(item(w)["evidence"]), item(w)["evidence"]
    assert "Test Medigap" not in said(w, "2026-07-10")[1]


def test_a_second_payer_ema_does_not_name_is_the_one_the_remittance_names(w):
    medicare_crossed(w, 8, carrier=OTHER)
    w.load(ema_medicare(8, second="None") + [late(D(2026, 7, 8))])
    w.run("2026-07-10")
    assert state(w) == ("work_now", "open", 1800), (w.snb(), w.wiring())
    assert OTHER in said(w, "2026-07-10")[1]


@pytest.mark.parametrize("a,b,same", [
    ("BANKERS LIFE AND CASUALTY", "Colonial Penn Life Ins Co", True), ("BANKERS LIFE AND CASUALTY", "BANKERS FIDELITY LIFE INS CO", False),
    ("BANKERS FIDELITY LIFE INS CO", "Bankers Fidelity", True), ("COLONIAL PENN", "BANKERS FIDELITY LIFE", False),
    ("AETNA SENIOR SUPPLEMENTAL", "AMERICAN CONTINENTAL INS CO", True), ("AARP", "UNITED HEALTHCARE INS CO", True),
    ("UNITED AMERICAN", "UNITED AMERICAN INS CO", True), ("AMERICAN NATIONAL LIFE", "UNITED AMERICAN INS CO", False),
    ("MUTUAL OF OMAHA", "UNITED OF OMAHA LIFE", True), ("MUTUAL OF OMAHA", "CIGNA HEALTH AND LIFE", False), ("", "CIGNA", False)])
def test_insurers_are_told_apart_by_company_not_by_spelling(a, b, same):
    assert sp.same_insurer(a, b) is same and sp.same_insurer(b, a) is same


# ============================================================ 13: a supplement of a company that also sells other plans
def test_a_senior_supplement_is_no_commercial_plan(w):
    medicare_crossed(w, 8, carrier="AETNA SENIOR SUPPLEMENTAL")
    w.load(ema_medicare(8, second="AETNA") + [late(D(2026, 7, 8))])
    w.run("2026-07-10")
    f, ev = item(w), json.loads(item(w)["evidence"])
    assert ev["second_payer_kind"] == "supplement" and "second_differs" not in ev, ev
    assert (f["appeal_deadline"] or "") >= "2027-02-01", f["appeal_deadline"]
    assert "Supplemental" in said(w, "2026-07-10")[1]


# ============================================================ 6, 9, 11: the words
def test_every_line_of_a_claim_says_they_are_one_call(w):
    medicare_crossed(w, 8, lines=TWO)
    w.load(two_in_ema(8, late(D(2026, 6, 8))))
    w.run("2026-06-10")
    for code in ("99213", "17110"):
        steps = said(w, "2026-06-10", code)[2]
        assert "This claim has 2 lines waiting for the same answer ($38.00 in all)" in steps, (code, steps)


@pytest.mark.parametrize("second", [SUP, "KENTUCKY MEDICAID TEST"])
def test_a_qualified_medicare_beneficiary_is_never_billed(w, second):
    """Medicare's remark says so (N782), or the second plan is Medicaid, whose member it is."""
    tk = medicare_crossed(w, 8, lines=DED + TWO[1:], carrier=second)
    lk = f"{tk}-0-0"
    if second == SUP:
        w.conn.execute("INSERT INTO remarks (transaction_key, claim_key, line_key, level, qualifier, code) VALUES (?,?,?,?,?,?)",
                       (tk, f"{tk}-0", lk, "line", "HE", "N782"))
        w.conn.commit()
    w.load(two_in_ema(8, on_paper(8, 20, cpt="17110", payer=second), late(D(2026, 7, 8)), office=0, second=second))
    w.run("2026-07-10")
    f = item(w, "99213")
    assert f["state_rule"] != "second_skips_deductible", w.snb()
    _verdict, action, steps, _title, _why = said(w, "2026-07-10", "99213")
    assert "Never bill the patient" in steps and not action.startswith("Bill the patient"), (action, steps)


# ============================================================ 20, 22, 23: a second payer's "duplicate" of a share it never paid
REFUSED = [(S, "99213", 150, 0, [("CO", "16", 150)])]
PAID = [(S, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})]
AGAIN = [(S, "99213", 150, 0, [("OA", "18", 150)])]


def second_835(w, k, on, lines, *, status="2", payer=SEC):
    """A remittance of the second payer for claim 8."""
    return remit(w.s, trace=F.check_no(700 + k), paid_on=on, payer=payer, status=status,
                 claims=[{"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA", "lines": lines}])


def in_ema(*more, posted=D(2026, 5, 3)):
    kk = dict(second=SEC, posted=posted, primary=P["medicare"], payer=P["medicare"])
    return ema_claim(8, paid=72, co45=60, **kk) + list(more) + [late(D(2026, 7, 8))]


def refusal(w, today="2026-07-10"):
    """The second payer's refusal: (its state, rule and size, the Why line, the next step's action, its steps, the verdict)."""
    got = [f for f in w.items("signal = 'DENIED_DUPLICATE_UNPAID' AND COALESCE(stale, 0) = 0")]
    assert len(got) == 1, got
    f = got[0]
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    try:
        step, verdict = story.next_step(w.conn, f["finding_id"], today=today), story.explain(w.conn, f["finding_id"], today=today)["verdict"]["sentence"]
    finally:
        w.conn.row_factory = was
    return (f["work_state"], f["state_rule"], f["shortfall_cents"]), f["state_basis"], step["action"], " ".join(step["steps"]), verdict


@pytest.mark.parametrize("answered_first", [True, False])
def test_a_duplicate_refusal_after_the_first_payer_paid_late_is_no_duplicate(w, answered_first):
    first_payer(w, 8, paid_on="2026-03-20", payer=MED835, trace=F.check_no(208), lines=REFUSED)
    if answered_first:
        second_835(w, 1, "2026-03-30", [(S, "99213", 150, 0, [("CO", "16", 150)])])
    first_payer(w, 8, paid_on="2026-05-01", payer=MED835, lines=PAID)
    second_835(w, 2, "2026-05-20", AGAIN)
    w.load(in_ema())
    w.run("2026-07-10")
    state_, why, action, steps, _verdict = refusal(w)
    assert state_ == ("work_now", "open", 1800), w.items("1=1")
    assert why.startswith(f"Not a duplicate: {MED835}") and "first refused this service on Mar 20, 2026, then paid $72.00 on May 1, 2026" in why, why
    assert f"process the claim again with {MED835}" in action and "remittance of May 1, 2026" in action, action
    assert "left $18.00" in steps and "the first payment this denial points to" not in action, (action, steps)


def test_a_payment_as_if_first_taken_back_is_not_asked_back(w):
    """The second payer paid the whole price ($90.00) as if no other plan had paid, took it back and calls the claim a duplicate. It owes
    the $18.00 Medicare left, and never the payment it had made by mistake (the reading of 24 Dec 2026: "restore the $576.19" for a
    share of $61.62)."""
    lines = [(S, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})]
    first_payer(w, 8, payer=MED835, status="19", crossover=SEC, lines=lines)
    second_835(w, 1, "2026-04-20", [(S, "99213", 150, 90, [("CO", "45", 60)])])
    second_835(w, 2, "2026-05-20", [(S, "99213", -150, -90, [("CO", "45", -60)])], status="22")
    second_835(w, 3, "2026-05-20", [(S, "99213", 150, 0, [("OA", "18", 150)])])
    w.load(ema_claim(8, second=SEC, paid=72, co45=60, primary=P["medicare"], payer=P["medicare"]) + [late(D(2026, 7, 8))])
    w.run("2026-07-10")
    state_, why, action, steps, _verdict = refusal(w)
    assert state_ == ("work_now", "open", 1800), state_
    assert "which claim its duplicate refusal points to" in action and f"to pay the $18.00 {MED835} left" in action and "restore" not in action + steps + why, (action, steps, why)
    assert "the $90.00 it took back" in steps and "as if no other plan had paid" in steps, steps


def test_a_duplicate_refusal_of_the_second_of_two_lesions_is_a_separate_lesion(w):
    two = [(S, "17110", 200, 80, [("CO", "45", 100), ("PR", "2", 20)], {"allowed_cents": 10000})] * 2
    first_payer(w, 8, payer=MED835, lines=two)
    second_835(w, 2, "2026-05-20", [(S, "17110", 200, 20, [("OA", "23", 180)]), (S, "17110", 200, 0, [("OA", "18", 200)])])
    w.load(ema_claim(8, second=SEC, paid=160, co45=200, cpt="17110", amount=400, primary=P["medicare"], payer=P["medicare"]) + [late(D(2026, 7, 8))])
    w.run("2026-07-10")
    state_, why, action, steps, _verdict = refusal(w)
    assert state_ == ("work_now", "open", 2000) and why.startswith("A separate lesion, not a duplicate"), (state_, why)
    assert "it is a separate lesion, not a duplicate" in action and "paid 2 lines of 17110" in steps, (action, steps)


@pytest.mark.parametrize("code", ["99213", "G2211"])
def test_a_share_paid_then_taken_back_as_a_duplicate_is_asked_back(w, code):
    """Medicare forwarded the claim and the practice billed it too: the second payer paid one copy, took it back as a duplicate of
    the other, and that one never paid. The same on a G2211, where the first payer's rule for the code has nothing to say."""
    lines = [(S, code, 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})]
    first_payer(w, 8, payer=MED835, status="19", crossover=SEC, lines=lines)
    second_835(w, 1, "2026-04-20", [(S, code, 150, 18, [("OA", "23", 132)])])
    second_835(w, 2, "2026-05-20", [(S, code, -150, -18, [("OA", "23", -132)])], status="22")
    second_835(w, 3, "2026-05-20", [(S, code, 150, 0, [("OA", "18", 150)])])
    w.load(ema_claim(8, second=SEC, paid=72, co45=60, cpt=code, primary=P["medicare"], payer=P["medicare"]) + [late(D(2026, 7, 8))])
    w.run("2026-07-10")
    state_, why, action, steps, verdict = refusal(w)
    assert state_ == ("work_now", "open", 1800), state_
    assert "paid $18.00 of this share on Apr 20, 2026, took it back on May 20, 2026" in why, why
    assert "which claim its duplicate refusal points to" in action and "restore the $18.00" in action, action
    # Medicare's remittance names the plan it sent the claim on to, and the day: the other copy, by name
    assert f"sent the claim on itself, to {SEC} on " in steps and "may have forwarded" not in steps, steps
    assert "keep billing G2211" not in action + steps + verdict and "modifier 25" not in action + steps, (action, steps)


def test_a_duplicate_refusal_of_a_share_ema_holds_on_the_patient_is_the_patients(w):
    """The second payer's $0 answer is in EMA alone and EMA put the share on the patient's account: a later duplicate refusal
    changes nothing."""
    first_payer(w, 8, payer=MED835, status="19", crossover=SEC, lines=PAID)
    second_835(w, 3, "2026-05-20", AGAIN)
    zero = pay(F.link_no(8), "PAPER-1", 0, posted=D(2026, 4, 22), payer=SEC, patient=2, primary=P["medicare"], secondary=SEC)
    w.load(in_ema(zero, posted=D(2026, 4, 3)), [patients_row(18, as_of=D(2026, 7, 8))])
    w.run("2026-07-10")
    f = w.items("signal = 'DENIED_DUPLICATE_UNPAID'")[0]
    assert (f["work_state"], f["state_rule"]) == ("done", "patient_billed_in_ema"), (f["work_state"], f["state_rule"], f["state_basis"])


@pytest.mark.parametrize("forwarded", [None, "2026-04-02", "2026-06-01"])
def test_a_plain_duplicate_refusal_is_asked_for_the_first_payment_as_before(w, forwarded):
    """Where Medicare's own remittance says that it sent the claim on, the steps name that copy, its plan and its day; a copy sent on after the
    refusal is not what the refusal points to."""
    first_payer(w, 8, payer=MED835, lines=PAID, **({"status": "19", "crossover": SEC, "paid_on": forwarded} if forwarded else {}))
    second_835(w, 3, "2026-05-20", AGAIN)
    w.load(in_ema(posted=D(2026, 4, 3)))
    w.run("2026-07-10")
    if forwarded == "2026-06-01":
        assert not w.items("signal = 'DENIED_DUPLICATE_UNPAID' AND work_state = 'work_now'") or "sent the claim on itself" not in refusal(w)[3]
        return
    state_, why, action, steps, _verdict = refusal(w)
    assert state_ == ("work_now", "open", 1800) and "Not a duplicate" not in why, (state_, why)
    assert "find the first payment this denial points to" in action, action
    assert (f"sent the claim on itself, to {SEC} on Apr 2, 2026: that copy is most likely the one" in steps) is bool(forwarded), steps


@pytest.mark.parametrize("change,named", [
    ({}, True), ({"date": "2026-05-20"}, False), ({"date": "2026-06-01"}, False), ({"status": "22"}, False), ({"payer": SEC}, False), ({"crossover": None}, False)],
    ids=["sent on before", "on the day of the refusal", "after it", "that answer was taken back", "the second payer's own answer", "not sent on"])
def test_the_other_copy_is_the_one_the_first_payer_sent_on_before_the_refusal(change, named):
    rows = [{"crossover": "INVENTED PLAN", "status": "19", "date": "2026-04-02", "payer": MED835, "cfi": "MB", **change}]
    f = {"payer_group": states.row_group({"payer": SEC, "cfi": "CI"})[0], "payment_date": "2026-05-20"}
    said = sp.forwarded_copy({"item": f, "r835": {"rows": rows}})
    assert bool(said) is named, said
    assert not named or "to INVENTED PLAN on Apr 2, 2026" in said, said


@pytest.mark.parametrize("change,split", [
    ({}, True), ({"shortfall_cents": 3000}, False), ({"remark": "N781"}, False), ({"kind": "medicaid"}, False), ({"known": False}, False)],
    ids=["both parts are open", "a part of it is paid", "a Qualified Medicare Beneficiary", "a Medicaid plan is second", "nothing shows what the plan leaves"])
def test_the_deductible_in_a_share_is_the_patients_only_where_nothing_forbids_it(change, split):
    """A share of $40.00 deductible and $10.00 coinsurance at a plan that left the deductible to the patient on another bill of the year."""
    other = {"svc": "2026-01-12", "on": "2026-02-02", "deductible_cents": 10000, "coinsurance_cents": 2000, "patient_paid": True}
    f = {"line_key": "L1", "shortfall_cents": change.get("shortfall_cents", 5000), "payer_group": "Medicare",
         "evidence": json.dumps({"second_payer_kind": change.get("kind", "supplement"), **({"second_deductible": other} if change.get("known", True) else {})})}
    row = {"line_key": "L1", "adj": [("CO", "45", 6000), ("PR", "1", 4000), ("PR", "2", 1000)], "rmk": change.get("remark"), "crmk": None}
    said = sp.deductible_part({"item": f, "r835": {"rows": [row]}}, "INVENTED PLAN")
    assert bool(said) is split, said
    assert not split or ("The deductible of this line ($40.00) is the patient's" in said[0] and "ask INVENTED PLAN for the other $10.00." in said[0]), said


# ============================================================ 10: what the first payer paid does not pay the second payer's share
@pytest.mark.parametrize("kind,closed", [("commercial", False), ("supplement", False), ("medicaid", True)])
def test_the_first_payers_payment_never_closes_a_second_payers_refusal_of_its_share(w, kind, closed):
    """The second payer refused the share and somebody closed EMA's line: the first payer's payment is no proof that the share
    was paid. Medicaid, the last payer, owes nothing beside it (its own price is lower): closed as before."""
    first_payer(w, 8, payer=MED835, lines=PAID)
    second_835(w, 1, "2026-05-20", [(S, "99213", 150, 0, [("CO", "96", 150)])])
    w.load(in_ema(posted=D(2026, 4, 3)))
    w.run("2026-07-10")
    f = w.items("signal = 'DENIED_NONCOVERED'")[0]
    from remitwatch import ema_checks as ec, states
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    try:
        got = ec.line_outcomes(w.conn, [f], code_once=lambda *a: True)
        fx = states.facts_of(w.conn, [f], outcomes=got, today="2026-07-10")[f["finding_id"]]
        # (an item whose share the remittances do not give reads the first payer's money as paid before its refusal)
        fx["outcome"] = dict(fx["outcome"], paid_before=7200, paid_before_first={"date": "2026-04-03", "payer": P["medicare"], "check_tail": "0108"})
        fx["ema"]["lines"] = [dict(ln, balance=0) for ln in fx["ema"]["lines"]]         # somebody closed the line since
        fx["item"] = dict(fx["item"], payer_kind=kind)
        proof = states.paid_proof(fx)
    finally:
        w.conn.row_factory = was
    assert bool(proof and proof["rule"] == "paid_before_other_payer") is closed, proof


def test_a_plan_that_allows_less_than_the_first_payer_paid_owes_nothing_for_that_reason(w):
    first_payer(w, 8, payer=MED835, lines=PAID)
    second_835(w, 1, "2026-05-20", [(S, "99213", 150, 0, [("CO", "96", 150)], {"allowed_cents": 6000})], status="1")
    w.load(in_ema(adj(F.link_no(8), "CO-96", 18, posted=D(2026, 5, 21), payer=SEC, patient=2, primary=P["medicare"], secondary=SEC),
                  posted=D(2026, 4, 3)))
    w.run("2026-07-10")
    f = w.items("signal = 'DENIED_NONCOVERED'")[0]
    assert (f["work_state"], f["state_rule"]) == ("done", "paid_before_other_payer"), f["state_basis"]
    assert "EMA lists Cigna as the second payer, and it allows $60.00" in f["state_basis"], f["state_basis"]


# ============================================================ 24: a payer asked as second payer refuses the share, not its own price
MCD = "KENTUCKY MEDICAID TEST"


def to_second(w, day="2026-04-20", *, payer=MCD, paid=7200, left=1800, pr=None, resp="S", codes=("99213",)):
    """The claim sent to the second payer, with what the first payer paid and left."""
    sent(w, F.claim_id(8), day, payer=payer, key="KSECOND", codes=codes)
    w.conn.execute("""UPDATE claims_837 SET payer_resp = ?, other_payer_name = ?, other_payer_resp = 'P', other_paid_cents = ?, other_left_cents = ?,
                      other_pr_cents = ?, read_version = 7, line_count = ? WHERE claim_837_key = 'KSECOND'""",
                   (resp, MED835, paid, left, pr, len(codes)))
    w.conn.commit()


def one(w, signal):
    got = [f for f in w.items(f"signal = '{signal}' AND COALESCE(stale, 0) = 0")]
    assert len(got) == 1, w.items("1=1")
    return got[0]


@pytest.mark.parametrize("left,pr", [(1800, None), (None, 1800)])
def test_medicaids_refusal_is_worth_the_share_the_sent_claim_names(w, left, pr):
    to_second(w, left=left, pr=pr)
    second_835(w, 1, "2026-05-20", [(S, "99213", 150, 0, [("CO", "B7", 150)])], payer=MCD, status="4")
    w.load([late(D(2026, 7, 8))])
    w.run("2026-07-10")
    f = one(w, "CLAIM_DENIED_UNPAID")
    assert (f["work_state"], f["shortfall_cents"], f["expected_cents"]) == ("work_now", 1800, 1800), f
    ev = json.loads(f["evidence"])
    assert ev["asked_share"]["by"] == "837" and "as the claim sent to Medicaid KY on Apr 20, 2026 says" in ev["basis"], ev


def test_medicaids_refusal_of_a_bill_left_to_the_patient_is_worth_what_the_remittance_left(w):
    first_payer(w, 8, payer=MED835, lines=DED)
    second_835(w, 1, "2026-05-20", [(S, "99213", 150, 0, [("CO", "B7", 150)])], payer=MCD)
    w.load(ema_claim(8, second=MCD, paid=0, co45=60, primary=P["medicare"], payer=P["medicare"]) + [late(D(2026, 7, 8))])
    w.run("2026-07-10")
    f = one(w, "DENIED_PROVIDER")
    assert f["shortfall_cents"] == 9000 and json.loads(f["evidence"])["asked_share"]["by"] == "835", f


@pytest.mark.parametrize("shape", ["posted after the refusal, EMA names another second payer", "under another Medicaid plan's name"])
def test_the_first_payers_payment_is_no_question_on_the_second_payers_refusal(w, shape):
    """Two rows of the hand read (29 Dec 2026): the second payer refused the share, and the page said "Check first: EMA shows this line paid
    $72.00 before this denial. Find out whether this denial is a duplicate". That money is the first payer's part, by its own remittance or by
    the claim sent to the second one, which went out after it was posted: the step is the refusal's own."""
    if shape.startswith("posted"):
        first_payer(w, 8, payer=MED835, paid_on="2026-04-01", trace=F.check_no(108), lines=[(S, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)])])
        to_second(w, payer=SEC)
        second_835(w, 1, "2026-05-20", [(S, "99213", 150, 0, [("CO", "B7", 150)])], payer=SEC, status="1")
        rows = ema_claim(8, second="TESTCARE HEALTH PLAN", paid=72, co45=60, posted=D(2026, 5, 25), primary=P["medicare"], payer=P["medicare"])
        owed = 1800
    else:
        to_second(w, paid=1100, left=7900)
        second_835(w, 1, "2026-05-20", [(S, "99213", 150, 0, [("CO", "B7", 150)])], payer=MCD, status="1")
        kk = dict(cpt="99213", svc=SVC, posted=D(2026, 5, 23), payer=MCD, patient=2, secondary=MCD, primary=SEC)
        rows = ema_claim(8, second=MCD, paid=11, co45=60, posted=D(2026, 4, 5), primary=SEC, payer="TESTCARE HEALTH PLAN MEDICAID") + [
            pay(F.link_no(8), F.check_no(701), 0, **kk), adj(F.link_no(8), "CO-B7", 79, **kk)]
        owed = 7900
    w.load(rows + [late(D(2026, 7, 8))])
    w.run("2026-07-10")
    f = one(w, "DENIED_PROVIDER")
    assert (f["work_state"], f["shortfall_cents"]) == ("work_now", owed) and "asked_share" in f["evidence"], f
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    try:
        step = story.next_step(w.conn, f["finding_id"], today="2026-07-10")
    finally:
        w.conn.row_factory = was
    said = " ".join([step["action"], *step["steps"], f["state_basis"]])
    assert not [x for x in ("before this denial", "duplicate", "check whether the denial still matters") if x in said], said
    assert "credentialing" in step["action"], step["action"]


@pytest.mark.parametrize("how", ["sent as the first payer", "sent after the refusal", "nothing left"])
def test_a_sent_claim_that_names_no_share_changes_no_amount(w, how):
    to_second(w, "2026-06-20" if how == "sent after the refusal" else "2026-04-20", resp="P" if how == "sent as the first payer" else "S",
              left=0 if how == "nothing left" else 1800)
    second_835(w, 1, "2026-05-20", [(S, "99213", 150, 0, [("CO", "B7", 150)])], payer=MCD, status="4")
    w.load([late(D(2026, 7, 8))])
    w.run("2026-07-10")
    assert "asked_share" not in one(w, "CLAIM_DENIED_UNPAID")["evidence"]


# ============================================================ 27: the second payer's claim, rejected in EMA
def rejected_row(day=D(2026, 7, 8)):
    return F.ar_row(claim=F.claim_id(8, 2), coverage="Secondary", status="Rejected", current=18, aging=day, link=F.link_no(8), svc=SVC, patient=2,
                    primary=P["medicare"], secondary=SUP)


@pytest.mark.parametrize("where", ["the A/R", "EMA's line", "both"])
@pytest.mark.parametrize("forwarded", [False, True])
def test_a_rejected_second_claim_is_fixed_and_sent_again_on_one_row(w, where, forwarded):
    medicare_crossed(w, 8, status="19" if forwarded else "1", carrier=SUP if forwarded else None)
    status = {} if where == "the A/R" else {"status": "Rejected"}
    w.load(ema_medicare(8, **status) + [late(D(2026, 7, 8))], None if where == "EMA's line" else [rejected_row()])
    w.run("2026-07-10")
    for today in ("2026-07-10", "2026-07-11"):
        w.run(today)
        rows = [(f["signal"], f["shortfall_cents"]) for f in w.items("COALESCE(stale, 0) = 0 AND work_state = 'work_now'")]
        assert rows == [("SECONDARY_NOT_BILLED" if where == "EMA's line" else "REJECTED_PRE_PAYER", 1800)], (rows, w.snb())
    if where == "EMA's line":
        assert state(w)[1] == "second_rejected", w.snb()
        verdict, action, steps, title, why = said(w, "2026-07-11")
        assert "fix what its rejection names and send it again" in action and "there is no payment to ask for" in steps, (action, steps)
        assert "never reached TEST MEDIGAP LIFE" in verdict and "never billed" not in verdict + title + why, (verdict, title, why)
        return
    assert state(w)[:2] == ("waiting", "listed_under") and "never billed" not in item(w)["title"], w.snb()
    f, was = one(w, "REJECTED_PRE_PAYER"), w.conn.row_factory
    w.conn.row_factory = sqlite3.Row
    step = story.next_step(w.conn, f["finding_id"], today="2026-07-11")
    w.conn.row_factory = was
    # (one step for the one row: fix the rejection and send it, with the first payer's answer; nothing asks for a payment, and
    # nothing says to look for Medicare's answer, which is on file)
    words = step["action"] + " ".join(step["steps"] or [])
    assert "fix what it names, and send it again" in step["action"] and f"with {MED835}'s remittance" in step["action"], step["action"]
    assert "ask" not in step["action"].lower() and "Find Medicare" not in words and "medicare_first" not in f["evidence"], words


@pytest.mark.parametrize("where", ["the A/R", "EMA's line"])
def test_a_second_claim_rejected_in_the_first_month_is_one_row_at_once(w, where):
    """Medicare paid on April 1 and EMA's reports of April 12 show the second payer's claim rejected: it was billed, so it is work now, on
    one row, and does not wait out the usual month to bill the second payer (states.second_bill_wait)."""
    medicare_crossed(w, 8, status="1", carrier=None)
    row = [rejected_row(D(2026, 4, 12))] if where == "the A/R" else None
    w.load(ema_medicare(8, **({} if row else {"status": "Rejected"})) + [late(D(2026, 4, 12))], row)
    for today in ("2026-04-14", "2026-04-20"):
        w.run(today)
        rows = [(f["signal"], f["shortfall_cents"]) for f in w.items("COALESCE(stale, 0) = 0 AND work_state = 'work_now'")]
        assert rows == [("REJECTED_PRE_PAYER" if row else "SECONDARY_NOT_BILLED", 1800)], (today, rows)
        assert state(w)[1] == ("listed_under" if row else "second_rejected"), (today, w.snb())


def test_a_rejection_before_ema_holds_the_first_payers_payment_is_not_the_second_claims(w):
    """EMA's line says Rejected and holds only the first payer's earlier $0 answer: that is the first payer's corrected claim,
    fixed and paid since (nobody posted the payment yet). Nothing is said of the second payer's claim, which follows the posting."""
    medicare_crossed(w, 8, status="1", carrier=None)
    w.load(ema_medicare(8, paid=0, co45=0, status="Rejected") + [late(D(2026, 7, 8))])
    w.run("2026-07-10")
    f = item(w)
    assert f["state_rule"] != "second_rejected" and "second_rejected" not in f["evidence"] and "rejected" not in f["title"], (f["state_rule"], f["title"])


# ============================================================ 28: refused as the patient's, and sent on to a second insurer
@pytest.mark.parametrize("paid_on,today,answered,want", [
    ("2026-06-20", "2026-07-10", False, ("waiting", "second_answer_wait", "2026-08-04")),
    ("2026-06-20", "2026-08-05", False, ("work_now", "bill_patient_denial", None)),
    ("2026-06-20", "2026-07-10", True, ("work_now", "bill_patient_denial", None))])
def test_the_patient_is_billed_only_once_the_second_insurer_has_had_its_time(w, paid_on, today, answered, want):
    first_payer(w, 8, payer=MED835, paid_on=paid_on, status="19", crossover=SEC, lines=[(S, "99213", 150, 0, [("PR", "204", 150)])])
    if answered:
        second_835(w, 1, "2026-07-02", [(S, "99213", 150, 0, [("PR", "204", 150)])])
    w.load(ema_claim(8, second=SEC, paid=0, co45=0, posted=D(2026, 6, 22), primary=P["medicare"], payer=P["medicare"]) + [late(D(2026, 7, 8))])
    w.run(today)
    f = next(x for x in w.items("signal = 'DENIED_PLAN_EXCLUSION' AND COALESCE(stale, 0) = 0") if x["payer_group"].startswith("Medicare"))
    assert (f["work_state"], f["state_rule"], f["follow_up_on"]) == want, (f["work_state"], f["state_rule"], f["follow_up_on"], f["state_basis"])
    if want[0] == "waiting":
        was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
        step = story.next_step(w.conn, f["finding_id"], today=today)
        w.conn.row_factory = was
        assert step["action"].startswith("Wait for CIGNA TEST PLAN's answer until Aug 4, 2026"), step["action"]
        assert "Bill the patient only if CIGNA TEST PLAN pays nothing" in f["state_basis"], f["state_basis"]


@pytest.mark.parametrize("today", ["2026-07-10", "2026-08-05"])
@pytest.mark.parametrize("code, reason", [("99213", "49"), ("99385", "49"), ("99213", "204")])
def test_a_problem_visit_refused_as_a_routine_exam_is_looked_at_now(w, code, reason, today):
    """The read's two visits: Medicare took a problem visit as a routine exam (PR-49) and sent the claim on. Its diagnoses are looked at
    now; only the bill to the patient waits for the second insurer. A preventive visit, or a service that is not covered, waits whole."""
    first_payer(w, 8, payer=MED835, paid_on="2026-06-20", status="19", crossover=SEC, lines=[(S, code, 150, 0, [("PR", reason, 150)])])
    w.load(ema_claim(8, second=SEC, paid=0, co45=0, posted=D(2026, 6, 22), cpt=code, primary=P["medicare"], payer=P["medicare"])
           + [late(D(2026, 7, 8))])
    w.run(today)
    f = next(x for x in w.items("signal = 'DENIED_PLAN_EXCLUSION' AND COALESCE(stale, 0) = 0") if x["payer_group"].startswith("Medicare"))
    waits, exam = today == "2026-07-10", (code, reason) == ("99213", "49")
    want = ("waiting", "second_answer_wait") if waits and not exam else ("work_now", "bill_patient_denial")
    assert (f["work_state"], f["state_rule"], f["shortfall_cents"]) == (*want, 15000), (f["state_rule"], f["state_basis"])
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    step = story.next_step(w.conn, f["finding_id"], today=today)
    w.conn.row_factory = was
    if exam:
        assert step["action"].startswith("Look at the order of the diagnoses on 99213 first"), step["action"]
        assert (f"only once CIGNA TEST PLAN, to which {MED835} forwarded the claim, has answered (usually by Aug 4, 2026)" in step["action"]) == waits, step["action"]
        assert ("once CIGNA TEST PLAN has answered (by Aug 4, 2026)" in f["state_basis"]) == waits and fits(f["state_basis"]), f["state_basis"]


# ============================================================ 29: the first payer's "corrected claim" mark on the second payer's refusal
@pytest.mark.parametrize("coverage,want", [("Primary", "work_now"), ("Secondary", "waiting")])
def test_the_first_payers_corrected_claim_holds_no_refusal_of_the_second_payer(w, coverage, want):
    first_payer(w, 8, payer=MED835, lines=PAID)
    second_835(w, 1, "2026-05-20", [(S, "99213", 150, 0, [("CO", "16", 150)])], payer=SUP)
    w.conn.execute("""INSERT INTO remarks (transaction_key, claim_key, line_key, level, qualifier, code)
                      SELECT transaction_key, claim_key, line_key, 'line', 'HE', 'N258' FROM lines WHERE claim_status_code = '2'""")
    w.conn.commit()
    mark = F.ar_row(claim=F.claim_id(8), coverage=coverage, status="Payment Pending", action="Corrected claim", current=18, aging=D(2026, 7, 8),
                    link=F.link_no(8), svc=SVC, patient=2, primary=P["medicare"], secondary=SUP)
    w.load(ema_medicare(8, action="Corrected claim") + [late(D(2026, 7, 8))], [mark])
    w.run("2026-07-10")
    f = one(w, "DENIED_MISSING_INFO")
    assert (f["work_state"], f["shortfall_cents"]) == (want, 1800), (f["work_state"], f["state_rule"], f["state_basis"])
    if want == "work_now":
        was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
        step = story.next_step(w.conn, f["finding_id"], today="2026-07-10")
        w.conn.row_factory = was
        assert "street address on the claim" in step["action"] + " ".join(step["steps"]), step


# ============================================================ 30: an adjustment posted twice and taken back is no work on the share
@pytest.mark.parametrize("marked,follow,want", [
    # whose work it was, by the day the A/R first showed it: the refusal is no answer to Medicare's corrected claim (it read "work its
    # answer"). The note is the work here: a biller wrote it after the refusal
    ("before", None, ("waiting", "note_waiting")), ("after", None, ("waiting", "work_waiting")),
    # and set a day to come back to it
    ("before", D(2026, 8, 20), ("waiting", "ema_follow_up"))])
def test_a_later_note_does_not_make_the_first_payers_mark_newer(w, marked, follow, want):
    """29 Dec 2026: the A/R's one mark of the newest change (a note) stood for the day of the corrected claim beside it."""
    first_payer(w, 8, payer=MED835, lines=PAID)
    second_835(w, 1, "2026-05-20", [(S, "99213", 150, 0, [("CO", "16", 150)])], payer=SUP)
    w.conn.execute("""INSERT INTO remarks (transaction_key, claim_key, line_key, level, qualifier, code)
                      SELECT transaction_key, claim_key, line_key, 'line', 'HE', 'N258' FROM lines WHERE claim_status_code = '2'""")
    w.conn.commit()
    kk = dict(claim=F.claim_id(8), link=F.link_no(8), current=18, status="Payment Pending", svc=SVC, patient=2, primary=P["medicare"], secondary=SUP)
    act = {"action": "Corrected claim"}
    w.load(ema_medicare(8) + [late(D(2026, 4, 20))], [F.ar_row(aging=D(2026, 4, 20), **kk, **(act if marked == "before" else {}))])
    w.load(ema_medicare(8) + [late(D(2026, 7, 6))], [F.ar_row(aging=D(2026, 7, 6), note="Left a message.", follow=follow, **kk, **act)])
    w.run("2026-07-10")
    f = one(w, "DENIED_MISSING_INFO")
    assert (f["work_state"], f["state_rule"]) == want, (f["work_state"], f["state_rule"], f["state_basis"])


def test_an_adjustment_that_leaves_the_whole_share_open_is_no_work_on_it(w):
    medicare_crossed(w, 8)
    w.load(ema_medicare(8) + [late(D(2026, 5, 20))])
    w.run("2026-05-25")
    kk = dict(contractual=True, payer=P["medicare"], patient=2, primary=P["medicare"], secondary=SUP)
    twice = [adj(F.link_no(8), "CO-45", 60, posted=D(2026, 6, 1), **kk), adj(F.link_no(8), "CO-45", -60, posted=D(2026, 6, 6), **kk)]
    w.load(ema_medicare(8) + twice + [late(D(2026, 6, 8))])
    for today in ("2026-06-10", "2026-07-10"):
        w.run(today)
        assert state(w) == ("work_now", "open", 1800), (today, w.snb())


@pytest.mark.parametrize("rule,end", [("second_claim_not_seen", ": EMA lists a claim to it, and no claim file shows that it was sent"),
                                      ("second_answered_zero", " answered with $0: read its reason in EMA"),
                                      ("second_left_this_line", " answered the claim and paid nothing on this line"),
                                      ("second_needs_new_answer", " answered before this payment came"), ("open", None)])
def test_a_title_never_says_never_billed_above_a_claim_or_an_answer_on_file(rule, end):
    from remitwatch import second_payer
    f = {"signal": "SECONDARY_NOT_BILLED", "title": "99213: Medicare paid and left $18.00 (coinsurance); HUMANA is on file and was never billed; EMA wrote "
                                                    "the share off"}
    want = end and f"99213: Medicare paid and left $18.00 (coinsurance); HUMANA{end}; EMA wrote the share off"
    assert second_payer.titled(f, {"rule": rule}) == want
    assert second_payer.titled(dict(f, signal="NO_ANSWER"), {"rule": rule}) is None
    assert second_payer.titled(dict(f, title="99213: crossed over to HUMANA, nothing paid by it yet"), {"rule": rule}) is None


# ============================================================ 31: a second payer that always leaves the share to the patient
def test_a_payer_that_always_leaves_the_share_is_never_said_to_be_unbilled():
    from remitwatch import second_payer
    ev = {"second_payer": "Humana", "second_payer_kind": "commercial", "second_history": {
        "n": 4, "left_n": 4, "paid_cents": 0, "other_paid_cents": 0, "first": "2024-02-01", "last": "2026-01-15", "share": "coinsurance"}}

    class Det:
        findings = {"a": {"evidence": json.dumps(ev), "title": "99213: Medicare paid and left $18.00 (coinsurance); HUMANA is on file and was never billed"},
                    "b": {"evidence": "{}", "title": "99213: Medicare paid and left $18.00 (coinsurance); HUMANA is on file and was never billed"}}
    det = Det()
    assert second_payer.leaves_it_title(det, [("a", None, None), ("b", None, None)]) == 1
    assert det.findings["a"]["title"].endswith("HUMANA left this share to the patient on each of the patient's 4 earlier bills")
    assert det.findings["b"]["title"].endswith("was never billed")
    words = second_payer.verdict_words({"item": {"evidence": json.dumps(ev)}, "ema": {"lines": []}}, {"rule": "second_pays_nothing"}, "Humana")
    assert "paid $0 on each of the patient's 4 earlier bills" in words and "patient's too" in words, words


# ============================================================ 32: Medicaid refused the claim, then processed it at $0
@pytest.mark.parametrize("again,done", [([("OA", "23", 72), ("CO", "45", 78)], True), ([("OA", "23", 72), ("CO", "16", 78)], False),
                                        ([("CO", "45", 150)], False)])
def test_a_claim_medicaid_processed_at_zero_after_its_refusal_is_done(w, again, done):
    second_835(w, 1, "2026-05-20", [(S, "99213", 150, 0, [("CO", "B7", 150)])], payer=MCD, status="4")
    second_835(w, 2, "2026-06-20", [(S, "99213", 150, 0, again)], payer=MCD)
    w.load([late(D(2026, 7, 8))])
    w.run("2026-07-10")
    f = one(w, "CLAIM_DENIED_UNPAID")
    assert (f["state_rule"] == "second_processed_zero") is done, (f["work_state"], f["state_rule"])
    if done:
        assert f["work_state"] == "done" and "processed this claim on Jun 20, 2026" in f["state_basis"], f["state_basis"]
