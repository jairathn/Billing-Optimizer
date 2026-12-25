"""
A refund never asks for more than was really paid too much (25 Dec 2026, remitwatch.once.really_overpaid).

EMA's balance counts what EMA itself posted wrong: a write-off posted twice, a write-off of a share the patient owes, a payment
of another claim. The credit's refund was sized from that balance wherever the payers' 835s could not size it alone, so the page
asked to send back money nobody had paid. What goes back is now what the 835s and the patient's payments show was paid beyond
what the claim was owed; the rest of EMA's credit is named as EMA's own posting to fix.

Every patient, claim, payer and amount is invented. Each test of a run is made on the server's file store and on the compact
in-memory image the serverless site builds.
"""
from __future__ import annotations

import pytest

from remitwatch import once, refunds, states, story
from tests import ema_fixtures as F
from tests.test_guard_ci import brief, items
from tests.test_guard_unposted_claims import _env, charge, kind, ln, pay, remit, run, world  # noqa: F401
from tests.test_paid_too_much import (ADVANTAGE, AETNA, BCBS, MEDICARE, SUPP, SVC, TRICARE, load_all, of, on, recoup, reverse, said,
                                      visit)

TODAY = "2026-07-03"
DAY = SVC.isoformat()


def steps(store, n):
    """The page's step of claim n, as one text."""
    r, _ev = of(store, n)
    ns = story.explain(store.conn, r["finding_id"], today=TODAY)["next_step"]
    return " ".join([ns["action"], *ns["steps"]])


def ar(n):
    return [F.ar_row(claim=F.claim_id(n), link=F.link_no(n), svc=SVC, current=0, aging=on(60))]


def answer(store, n, who, lines, *, trace, after, status="1", icn=None, plb=()):
    """One answer of claim n from `who`: lines as (code, charge, paid, [(group, reason, dollars)])."""
    return remit(store, trace=trace, paid_on=on(after).isoformat(), payer=who[0], plb=plb, claims=[
        {"pcn": F.claim_id(n), "icn": icn or f"N{n}{trace[-2:]}", "cfi": who[2], "status": status,
         "lines": [ln(c, ch, p, adj, svc=DAY) for c, ch, p, adj in lines]}])


def two_services(store, n, *, patient=48, wrote_off=16):
    """Claim n of Medicare: a visit ($40.00) and a procedure ($300.00). It first refused the visit and paid the procedure in full,
    leaving $48.00, which the patient paid. Then it took that answer back: the visit is paid with a share of $8.00, the
    procedure at half with a share of $24.00. EMA posted both answers and wrote the visit's $8.00 off: the patient paid $48.00
    against $32.00, while EMA's balance shows $24.00 on the procedure."""
    link, names = F.link_no(n), {"primary": MEDICARE[1]}
    first = [("99213", 40, 0, [("CO", "97", 40)]), ("17311", 300, 192, [("CO", "45", 60), ("PR", "2", 48)])]
    answer(store, n, MEDICARE, first, trace=f"51{n:04d}00", after=12)
    answer(store, n, MEDICARE, [(c, -ch, -p, [(g, r, -a) for g, r, a in adj]) for c, ch, p, adj in first], trace=f"51{n:04d}01", after=30,
           status="22", icn=f"N{n}00")
    answer(store, n, MEDICARE, [("99213", 40, 32, [("PR", "2", 8)]), ("17311", 300, 96, [("CO", "59", 180), ("PR", "2", 24)])],
           trace=f"51{n:04d}01", after=30, icn=f"N{n}02")
    return [charge(link, "99213", 40, svc=SVC, contractual=8, **names),
            charge(link, "17311", 300, svc=SVC, contractual=180, pat_paid=patient, **names),
            pay(link, f"51{n:04d}00", 192, "17311", svc=SVC, posted=on(14), payer=MEDICARE[1], **names),
            pay(link, f"51{n:04d}01", -96, "17311", svc=SVC, posted=on(33), payer=MEDICARE[1], **names),
            pay(link, f"51{n:04d}01", 32, "99213", svc=SVC, posted=on(33), payer=MEDICARE[1], **names)], ar(n)


def test_a_share_ema_wrote_off_is_not_medicares_overpayment(world, tmp_path):
    """The patient paid $48.00 and owes $32.00 by Medicare's newest answer. EMA wrote $8.00 of that off and shows $24.00: the item
    named Medicare for $8.00 it never paid too much, with its 60 days. $16.00 goes back to the patient, no payer is named and no
    day runs; the other $8.00 is EMA's posting."""
    store, lg = world
    load_all(store, lg, tmp_path, [two_services(store, 1)])
    run(store, today=TODAY)
    r, ev = of(store, 1)
    assert said(store, 1) == ("work_now", "credit_refund", 16, None, "the patient", {}), (said(store, 1), r["state_basis"])
    assert (ev["credit_cents"], ev["insurance_over_cents"], ev["patient_over_cents"]) == (2400, 0, 1600), ev
    assert ev["real_over"]["owed_cents"] == [12800, 3200] and ev["real_over"]["received_cents"] == [12800, 4800], ev["real_over"]
    proof = [x["text"] for x in states.state_of(store.conn, r, today=TODAY)["evidence"]]
    assert ("The first payer's newest answer pays $128.00 and leaves a share of $32.00. The insurers paid no more than that, and the patient "
            "paid $48.00: $16.00 was paid too much") in proof, proof
    assert "the patient paid $16.00 more than their share" in r["state_basis"] and "Medicare" not in r["state_basis"], r["state_basis"]
    assert "The other $8.00 is EMA's own posting: fix it; nobody is owed it." in r["state_basis"], r["state_basis"]
    said_now = steps(store, 1)
    assert "refund them $16.00" in said_now and "$8.00 of EMA's credit is its own posting" in said_now, said_now
    assert "$24.00" not in said_now, said_now


def test_the_recoupment_of_a_reversal_ema_posted_is_no_second_takeback_to_post(world, tmp_path):
    """Medicare's later check keeps back what its reversal took (a WO that names the claim). EMA posted the reversal and the new answer:
    the step asked to post that same money once more, which would have put the claim wrong."""
    store, lg = world
    built = [two_services(store, 1)]
    remit(store, trace="5100019", paid_on=on(48).isoformat(), payer=MEDICARE[0], plb=[("WO", f"N100 {F.claim_id(1)}", 64)], claims=[
        {"pcn": F.claim_id(91), "last": "OTHERPATIENT", "cfi": MEDICARE[2], "lines": [ln("99212", 200, 150, [("CO", "45", 50)], svc=on(20).isoformat())]}])
    load_all(store, lg, tmp_path, built)
    run(store, today=TODAY)
    said_now = steps(store, 1)
    assert said(store, 1)[:3] == ("work_now", "credit_refund", 16), of(store, 1)[0]["state_basis"]
    assert "takeback" not in said_now and "took back" not in said_now, said_now


def posted_twice(store, n, *, patient=70, off=(35, 20)):
    """Claim n of a Medicare Advantage plan: a treatment of $200.00 paid $135.00 with a share of $30.00, and a small one of $30.00 it
    first refused and then paid. It answered twice and took the first answer back. EMA holds both answers' write-offs (`off`: the
    treatment's and the small one's, once too often), both payments (the takeback was never posted) and the patient's `patient`."""
    link, names = F.link_no(n), {"primary": ADVANTAGE[1]}
    first = [("77280", 200, 135, [("CO", "45", 35), ("PR", "3", 30)]), ("77401", 30, 0, [("CO", "151", 30)])]
    answer(store, n, ADVANTAGE, first, trace=f"52{n:04d}00", after=12)
    answer(store, n, ADVANTAGE, [(c, -ch, -p, [(g, r, -a) for g, r, a in adj]) for c, ch, p, adj in first], trace=f"52{n:04d}01", after=30,
           status="22", icn=f"N{n}00")
    answer(store, n, ADVANTAGE, [("77280", 200, 135, [("CO", "45", 35), ("PR", "3", 30)]), ("77401", 30, 20, [("CO", "45", 10)])],
           trace=f"52{n:04d}01", after=30, icn=f"N{n}02")
    return [charge(link, "77280", 200, svc=SVC, contractual=35 + off[0], pat_paid=patient, **names),
            charge(link, "77401", 30, svc=SVC, contractual=10 + off[1], **names),
            pay(link, f"52{n:04d}00", 135, "77280", svc=SVC, posted=on(14), payer=ADVANTAGE[1], **names),
            pay(link, f"52{n:04d}01", 135, "77280", svc=SVC, posted=on(33), payer=ADVANTAGE[1], **names),
            pay(link, f"52{n:04d}01", 20, "77401", svc=SVC, posted=on(33), payer=ADVANTAGE[1], **names)], ar(n)


def test_write_offs_ema_posted_twice_are_not_an_insurers_overpayment(world, tmp_path):
    """EMA shows $230.00: $135.00 is a takeback it never posted, $55.00 its own write-offs posted once too often, and $40.00 what the
    patient paid above their $30.00. The page asked to refund the plan the $55.00. Only the patient's $40.00 goes back."""
    store, lg = world
    load_all(store, lg, tmp_path, [posted_twice(store, 1), posted_twice(store, 2, patient=30), posted_twice(store, 3, patient=30, off=(0, 0))])
    run(store, today=TODAY)
    r, ev = of(store, 1)
    assert ev["credit_cents"] == 23000 and said(store, 1) == ("work_now", "credit_refund", 40, None, "the patient", {}), (said(store, 1), r["state_basis"])
    assert "$135.00" in r["state_basis"] and "$55.00 is EMA's own posting" in r["state_basis"] and "$95.00" not in r["state_basis"], r["state_basis"]
    said_now = steps(store, 1)
    assert "refund them $40.00" in said_now and "First post" in said_now and "$55.00 of EMA's credit is its own posting" in said_now, said_now
    # with the patient's own part gone, only postings are left: the takeback to post and the write-offs to correct
    r, ev = of(store, 2)
    assert said(store, 2)[:4] == ("work_now", "credit_unposted_takeback", 190, None), (said(store, 2), r["state_basis"])
    assert "Another $55.00 of its $190.00 credit is EMA's own posting: fix it too. Nothing is owed back." in r["state_basis"], r["state_basis"]
    said_now = steps(store, 2)
    assert "do not refund the $190.00 credit" in said_now and "refund them" not in said_now and "$55.00 of EMA's credit" in said_now, said_now
    # and with EMA's write-offs right, the takeback is the whole of it, as before
    r, _ev = of(store, 3)
    assert said(store, 3)[:3] == ("work_now", "credit_unposted_takeback", 135) and "own posting" not in r["state_basis"], r["state_basis"]


def second_payers(store, n, *, other_day=True, wrong=20):
    """Claim n: a Medicare Advantage plan pays $60.00 of $100.00 and leaves $20.00, which TRICARE pays. EMA also holds `wrong` from
    TRICARE under a check whose own 835 pays another visit of the patient, of another day (or, other_day=False, of the same day)."""
    rows, a = visit(store, n, ADVANTAGE, (60,), second=TRICARE, second_paid=20)
    remit(store, trace=f"53{n:04d}00", paid_on=on(24).isoformat(), payer=TRICARE[0], claims=[
        {"pcn": F.claim_id(80 + n), "icn": f"SX{n}", "status": "2", "cfi": TRICARE[2],
         "lines": [ln("99214", 130, wrong, [("OA", "23", 130 - wrong)], svc=on(-9 if other_day else 0).isoformat())]}])
    rows.append(pay(F.link_no(n), f"53{n:04d}00", wrong, "99213", svc=SVC, posted=on(26), payer=TRICARE[1], primary=ADVANTAGE[1],
                    secondary=TRICARE[1]))
    return rows, a


def test_a_payment_of_another_claim_posted_on_this_one_is_moved_and_never_refunded(world, tmp_path):
    """EMA holds two $20.00 payments of TRICARE on a visit whose share was $20.00. One check's own 835 pays another visit: that payment
    is on the wrong claim. The page asked to refund it."""
    store, lg = world
    load_all(store, lg, tmp_path, [second_payers(store, 1), second_payers(store, 2, other_day=False)])
    run(store, today=TODAY)
    r, ev = of(store, 1)
    assert said(store, 1)[:4] == ("work_now", "credit_posting_gap", 20, None), (said(store, 1), r["state_basis"])
    assert "nobody paid too much" in r["state_basis"] and "nobody is owed it" in r["state_basis"], r["state_basis"]
    assert [x[0] for x in ev["real_over"]["elsewhere"]] == [2000] and "nothing is owed back" in r["title"], (ev["real_over"], r["title"])
    said_now = steps(store, 1)
    assert "that check's own 835 pays another claim: move the payment to the claim it pays" in said_now and "do not refund it" in said_now, said_now
    proof = states.state_of(store.conn, r, today=TODAY)["evidence"]
    assert any("EMA holds $20.00 from Tricare" in x["text"] and "pays another claim" in x["text"] for x in proof), proof
    # an 835 that pays a visit of the same day may be this one's under another number: nothing is taken off
    assert said(store, 2)[:3] == ("work_now", "credit_refund", 20), said(store, 2)


def test_a_patient_is_never_refunded_more_than_they_paid(world, tmp_path):
    """The payer paid, then took the payment back and refused the visit; EMA took the charge off and holds a write-off of the patient's
    beside their $50.00. No 835 sets their share and EMA shows $100.00: they can get back $50.00 at the most."""
    store, lg = world
    link, names = F.link_no(1), {"primary": BCBS[1]}
    answer(store, 1, BCBS, [("99213", 50, 30, [("CO", "45", 10), ("PR", "2", 10)])], trace="5400100", after=12)
    answer(store, 1, BCBS, [("99213", -50, -30, [("CO", "45", -10), ("PR", "2", -10)])], trace="5400101", after=40, status="22", icn="N100")
    answer(store, 1, BCBS, [("99213", 50, 0, [("CO", "45", 50)])], trace="5400101", after=40, status="4")
    rows = [charge(link, "99213", 50, svc=SVC, pat_paid=50, **names), charge(link, "99213", -50, svc=SVC, posted=on(45), pat_adj=50, **names),
            pay(link, "5400100", 30, "99213", svc=SVC, posted=on(14), payer=BCBS[1], **names),
            pay(link, "5400101", -30, "99213", svc=SVC, posted=on(42), payer=BCBS[1], **names)]
    load_all(store, lg, tmp_path, [(rows, ar(1))])
    run(store, today=TODAY)
    r, ev = of(store, 1)
    assert ev["credit_cents"] == 10000 and ev["real_over"]["owed_cents"] is None, ev
    assert said(store, 1) == ("work_now", "credit_refund", 50, None, "the patient", {}), (said(store, 1), r["state_basis"])
    assert "paid $50.00 more than EMA leaves them owing" in r["state_basis"] and "The other $50.00 is EMA's own posting" in r["state_basis"], r["state_basis"]


def paid_twice_then_another_plan_refused(store, n, *, reason="27"):
    """Claim n: a Medicare Advantage plan paid $60.00 on paper and again on an 835 that leaves $20.00; EMA posted its write-off twice.
    The patient paid $30.00. Then another company's plan refused the claim: coverage ended, the whole charge the patient's."""
    link, names = F.link_no(n), {"primary": ADVANTAGE[1]}
    rows, a = visit(store, n, ADVANTAGE, (60,), patient=30, contractual=40)
    rows.append(pay(link, f"55{n:04d}00", 60, "99213", svc=SVC, posted=on(8), payer=ADVANTAGE[1], **names))
    answer(store, n, UNITED, [("99213", 100, 0, [("PR", reason, 100)])], trace=f"55{n:04d}01", after=90)
    return rows, a


UNITED = ("UNITEDHEALTHCARE", "UnitedHealthcare", "16")


@pytest.mark.parametrize("reason", ["27", "109"])
def test_a_plan_that_says_another_covers_the_patient_sets_no_share(world, tmp_path, reason):
    """'Coverage ended' puts the whole charge on the patient on paper. It was read as their share, so all their $30.00 was theirs to
    get back beside an insurer that had paid. The plan that paid left $20.00: the patient gets $10.00 back, and the plan the
    $60.00 it paid twice; EMA's second write-off is nobody's money."""
    store, lg = world
    load_all(store, lg, tmp_path, [paid_twice_then_another_plan_refused(store, 1, reason=reason)])
    run(store, today=TODAY)
    r, ev = of(store, 1)
    assert ev["credit_cents"] == 9000 and ev["patient_share_835_cents"] == 2000, ev
    assert (ev["insurance_over_cents"], ev["patient_over_cents"]) == (6000, 1000), ev
    assert said(store, 1)[:3] == ("work_now", "credit_refund", 70) and "The other $20.00 is EMA's own posting" in r["state_basis"], \
        (said(store, 1), r["state_basis"])


def test_an_insurers_own_overpayment_beside_emas_posting_is_sized_by_the_remittances(world, tmp_path):
    """A second insurer paid $20.00, then $20.00 more on a new answer; EMA also wrote $15.00 too much off. An insurer's own money is
    its own to ask for ($20.00); the posting ($15.00) is the work."""
    store, lg = world
    built = []
    for n, who in ((1, SUPP), (2, TRICARE)):
        rows, a = visit(store, n, MEDICARE, (60,), second=who, second_paid=20, contractual=35)
        remit(store, trace=f"56{n:04d}00", paid_on=on(50).isoformat(), payer=who[0], claims=[
            {"pcn": F.claim_id(n), "icn": f"SY{n}", "status": "2", "cfi": who[2], "lines": [ln("99213", 100, 20, [("OA", "23", 80)], svc=DAY)]}])
        rows.append(pay(F.link_no(n), f"56{n:04d}00", 20, "99213", svc=SVC, posted=on(52), payer=who[1], primary=MEDICARE[1], secondary=who[1]))
        built.append((rows, a))
    load_all(store, lg, tmp_path, built)
    run(store, today=TODAY)
    r, ev = of(store, 1)
    assert ev["credit_cents"] == 3500 and said(store, 1)[:3] == ("work_now", "credit_posting_gap", 15), (said(store, 1), r["state_basis"])
    assert sum(said(store, 1)[5].values()) == 20, ev.get("insurer_asks")
    # a program's goes back: the $20.00 it paid, never the $35.00 EMA shows
    r, ev = of(store, 2)
    assert said(store, 2)[:3] == ("work_now", "credit_refund", 20), (said(store, 2), r["state_basis"])
    assert "$15.00 of EMA's credit is its own posting, and nobody is owed it" in steps(store, 2), steps(store, 2)


@pytest.mark.parametrize("who", [MEDICARE, ADVANTAGE])
def test_a_payment_ema_posted_twice_is_nobodys_money(world, tmp_path, who):
    """One 835 pays $60.00 and EMA holds it twice: there is no money to send back, by any payer's plan. Where that payer also took
    money back that EMA never posted, that takeback is to post and only the rest is a wrong posting."""
    store, lg = world
    built, names = [], {"primary": who[1]}
    for n, paid in ((1, (60,)), (2, (60, 60))):
        rows, a = visit(store, n, who, paid, patient=20)
        rows.append(pay(F.link_no(n), f"88{n:04d}00", 60, "99213", svc=SVC, posted=on(15), payer=who[1], **names))
        built.append((rows, a))
    recoup(store, 2, who, 60, k=1)
    load_all(store, lg, tmp_path, built)
    run(store, today=TODAY)
    r, ev = of(store, 1)
    assert ev["credit_cents"] == 6000 and ev["overpaid_by"] == "nobody", ev
    assert ev["next_step"] == "Fix EMA's posting on this claim: nobody was paid too much, so nobody is owed the credit.", ev
    assert said(store, 1)[:4] == ("work_now", "credit_posting_gap", 60, None), (said(store, 1), r["state_basis"])
    r, ev = of(store, 2)
    assert ev["credit_cents"] == 12000 and ev["real_over"]["to_post_cents"] == 6000, ev
    assert said(store, 2)[:4] == ("work_now", "credit_unposted_takeback", 120, None), (said(store, 2), r["state_basis"])
    assert "Another $60.00 of its $120.00 credit is EMA's own posting" in r["state_basis"], r["state_basis"]


def test_a_second_takeback_undoes_one_of_two_answers_of_its_own_day(world, tmp_path):
    """The plan paid a claim ($140.00), split it in two answers, then took both back and paid it whole again: in all it paid $140.00.
    The last takeback came on one day with two answers of the visit, so both were read as standing and the plan's $60.00 was
    asked back. EMA never posted the first takeback's $60.00, wrote $20.00 off twice, and the patient paid $20.00 above the
    share: the patient's $20.00 goes back, the plan's nothing."""
    store, lg = world
    link, names = F.link_no(1), {"primary": ADVANTAGE[1]}
    visit_, other = ("99213", 100, 60, [("CO", "45", 20), ("PR", "3", 20)]), ("17000", 100, 80, [("CO", "45", 20)])
    back = [(c, -ch, -p, [(g, r, -a) for g, r, a in adj]) for c, ch, p, adj in (visit_, other)]
    answer(store, 1, ADVANTAGE, [visit_, other], trace="62000100", after=12, icn="N1")
    answer(store, 1, ADVANTAGE, back, trace="62000101", after=30, status="22", icn="N1")
    answer(store, 1, ADVANTAGE, [other], trace="62000101", after=30, icn="N2")
    answer(store, 1, ADVANTAGE, back, trace="62000102", after=40, status="22", icn="N2")
    answer(store, 1, ADVANTAGE, [visit_], trace="62000102", after=40, icn="N3")
    answer(store, 1, ADVANTAGE, [visit_, other], trace="62000102", after=40, icn="N4")
    rows = [charge(link, "99213", 100, svc=SVC, contractual=40, pat_paid=40, **names),
            charge(link, "17000", 100, svc=SVC, contractual=20, **names),
            *(pay(link, t, c, cpt, svc=SVC, posted=on(d), payer=ADVANTAGE[1], **names) for t, d, cpt, c in (
                ("62000100", 14, "99213", 60), ("62000100", 14, "17000", 80), ("62000101", 33, "99213", 0), ("62000101", 33, "17000", 0),
                ("62000102", 42, "99213", 60), ("62000102", 42, "17000", 0)))]
    load_all(store, lg, tmp_path, [(rows, ar(1))])
    run(store, today=TODAY)
    r, ev = of(store, 1)
    assert ev["credit_cents"] == 10000 and ev["real_over"]["received_cents"] == [14000, 4000], ev
    assert said(store, 1) == ("work_now", "credit_refund", 20, None, "the patient", {}), (said(store, 1), r["state_basis"])
    text = steps(store, 1)
    assert "First post" in text and "$60.00" in text and "$20.00 of EMA's credit is its own posting" in text, text


def test_each_insurer_is_named_for_its_own_part(world, tmp_path):
    """Medicare answered a copy of the claim: one service again ($60.00 more), the others refused as paid before; the supplement paid
    its share of that service again ($20.00). EMA also wrote the service off twice. Medicare's $60.00 goes back; the
    supplement's $20.00 is its own to ask for, and was sent to Medicare with it; $20.00 is EMA's own posting."""
    store, lg = world
    link, names = F.link_no(1), {"primary": MEDICARE[1], "secondary": SUPP[1]}
    paid = lambda c: (c, 100, 60, [("CO", "45", 20), ("PR", "2", 20)])             # noqa: E731
    second = lambda c: (c, 100, 20, [("OA", "23", 80)])                            # noqa: E731
    codes = ("99213", "17000", "17003")
    answer(store, 1, MEDICARE, [paid(c) for c in codes], trace="63000100", after=12, icn="M1")
    answer(store, 1, SUPP, [second(c) for c in codes], trace="63000200", after=25, status="2", icn="S1")
    refused = [("99213", 100, 0, [("CO", "B13", 100)]), ("17000", 100, 0, [("CO", "151", 100)])]
    answer(store, 1, MEDICARE, [*refused, paid("17003")], trace="63000101", after=40, icn="M2")
    answer(store, 1, SUPP, [("99213", 100, 0, [("OA", "23", 100)]), ("17000", 100, 0, [("OA", "23", 100)]), second("17003")],
           trace="63000201", after=52, status="2", icn="S2")
    rows = [charge(link, c, 100, svc=SVC, contractual=40 if c == "17003" else 20, **names) for c in codes]
    for t, d, who, amounts in (("63000100", 14, MEDICARE, (60, 60, 60)), ("63000200", 27, SUPP, (20, 20, 20)),
                               ("63000101", 42, MEDICARE, (0, 0, 60)), ("63000201", 54, SUPP, (0, 0, 20))):
        rows += [pay(link, t, a, c, svc=SVC, posted=on(d), payer=who[1], **names) for c, a in zip(codes, amounts)]
    load_all(store, lg, tmp_path, [(rows, ar(1))])
    run(store, today=TODAY)
    r, ev = of(store, 1)
    assert ev["credit_cents"] == 10000 and (ev["real_over"]["insurers_cents"], ev["real_over"]["patient_cents"]) == (8000, 0), ev
    state, rule, dollars, due, who, asks = said(store, 1)
    assert (state, rule, dollars) == ("work_now", "credit_refund", 60) and due, (said(store, 1), r["state_basis"])
    assert sum(asks.values()) == 20 and list(asks) == [SUPP[1]], asks
    assert "$20.00 of EMA's credit is its own posting" in steps(store, 1), steps(store, 1)


COPAY = lambda paid, left: ("99213", 100, paid, [("OA", "23", 100 - paid - left), ("PR", "3", left)])      # noqa: E731  a second payer's answer


def test_a_supplement_that_paid_its_answer_twice_is_the_one_paid_too_much(world, tmp_path):
    """Medicare corrected its answer: $50.00, share $30.00. The supplement took its first payment back, paid $20.00 on the new
    answer and left the patient $10.00, which they paid; then it paid the same answer again. Its two payments came to no more
    than the share, so the patient's own $10.00 was read as theirs to get back. It is the supplement's $20.00."""
    store, lg = world
    link, names = F.link_no(1), {"primary": MEDICARE[1], "secondary": SUPP[1]}
    first = lambda paid, share, s=1: [("99213", s * 100, s * paid, [("CO", "45", s * 20), ("PR", "2", s * share)])]     # noqa: E731
    answer(store, 1, MEDICARE, first(60, 20), trace="64000100", after=12, icn="M1")
    answer(store, 1, SUPP, [COPAY(10, 10)], trace="64000200", after=20, status="2", icn="S1")
    answer(store, 1, MEDICARE, first(60, 20, -1), trace="64000101", after=30, status="22", icn="M1")
    answer(store, 1, MEDICARE, first(50, 30), trace="64000101", after=30, icn="M2")
    answer(store, 1, SUPP, [COPAY(20, 10)], trace="64000201", after=40, status="2", icn="S2")
    answer(store, 1, SUPP, [COPAY(20, 10)], trace="64000202", after=90, status="2", icn="S3")
    rows = [charge(link, "99213", 100, svc=SVC, contractual=20, pat_paid=10, **names)]
    rows += [pay(link, t, c, "99213", svc=SVC, posted=on(d), payer=who[1], **names) for t, d, who, c in (
        ("64000100", 14, MEDICARE, 60), ("64000200", 22, SUPP, 10), ("64000101", 32, MEDICARE, -10), ("64000201", 42, SUPP, 20),
        ("64000300", 60, SUPP, -10), ("64000202", 92, SUPP, 20))]
    recoup(store, 1, SUPP, 10, k=3, after=58)
    load_all(store, lg, tmp_path, [(rows, ar(1))])
    run(store, today=TODAY)
    r, ev = of(store, 1)
    assert ev["credit_cents"] == 2000 and ev["second_said"] == {"payer": SUPP[1], "held_cents": 4000, "owed_cents": 2000, "left_cents": 1000,
                                                                "to_post_cents": 0}, ev
    state, rule, _dollars, due, _who, asks = said(store, 1)
    assert (state, rule, due, asks) == ("done", "insurer_has_to_ask", None, {SUPP[1]: 20}), (said(store, 1), r["state_basis"])
    # Medicare holds most of the money and was paid nothing too much: the item is the supplement's, in its name and its title
    assert (r["payer_name"], ev["overpaid_by"]) == (SUPP[1], SUPP[1]) and f"$20.00: {SUPP[1]} paid more" in r["title"], (r["title"], ev)
    st = states.state_of(store.conn, r, today=TODAY)
    assert any(f"By its own answer {SUPP[1]} owed $20.00 and left the patient $10.00; it paid $40.00: $20.00 more" == x["text"]
               for x in st["evidence"]), st["evidence"]


def test_a_refund_to_medicare_shows_the_supplements_own_answer_too(world, tmp_path):
    """Medicare took its $60.00 back, paid it again and then paid it once more; the supplement paid twice the $10.00 of the $20.00 share
    it owed, and the patient the other $10.00. Medicare's $60.00 goes back, the supplement has to ask for its $10.00, and the proof
    says what its answer said."""
    store, lg = world
    link, names = F.link_no(1), {"primary": MEDICARE[1], "secondary": SUPP[1]}
    first = lambda s=1: [("99213", s * 100, s * 60, [("CO", "45", s * 20), ("PR", "2", s * 20)])]           # noqa: E731
    rows = [charge(link, "99213", 100, svc=SVC, contractual=20, pat_paid=10, **names)]
    for k, (d, who, lines, status, cents) in enumerate(((12, MEDICARE, first(), "1", 60), (20, SUPP, [COPAY(10, 10)], "2", 10),
                                                        (40, MEDICARE, first(-1), "22", -60), (44, MEDICARE, first(), "1", 60),
                                                        (50, MEDICARE, first(), "1", 60), (58, SUPP, [COPAY(10, 10)], "2", 10))):
        answer(store, 1, who, lines, trace=f"6900010{k}", after=d, status=status, icn=f"A{k}")
        rows.append(pay(link, f"6900010{k}", cents, "99213", svc=SVC, posted=on(d + 2), payer=who[1], **names))
    load_all(store, lg, tmp_path, [(rows, ar(1))])
    run(store, today=TODAY)
    r, ev = of(store, 1)
    assert ev["credit_cents"] == 7000 and "real_over" not in ev, ev              # EMA's credit is all of what was paid too much
    state, rule, dollars, due, _who, asks = said(store, 1)
    assert (state, rule, dollars, asks) == ("work_now", "credit_refund", 60, {SUPP[1]: 10}) and due, (said(store, 1), r["state_basis"])
    proof = [x["text"] for x in states.state_of(store.conn, r, today=TODAY)["evidence"]]
    assert f"By its own answer {SUPP[1]} owed $10.00 and left the patient $10.00; it paid $20.00: $10.00 more" in proof, proof


def test_a_supplement_that_paid_a_new_answer_on_paper_is_asked_for_nothing_of_the_patients(world, tmp_path):
    """Two services. Medicare left $20.00 and $8.00; the supplement paid $14.00 of the first, left $6.00 and refused the second
    (CO-96), so the patient paid $14.00. Medicare then left $24.00 and $8.00. In claim 1 the supplement paid $18.00 for that on
    no 835 and never took its $14.00 back: what the patient paid is still what is theirs, and the $14.00 is the supplement's. In
    claim 2 it paid the $4.00 that was missing: nobody was paid too much."""
    store, lg = world
    built = []
    for n, more in ((1, 18), (2, 4)):
        link, names = F.link_no(n), {"primary": MEDICARE[1], "secondary": SUPP[1]}
        first = lambda paid, share, s=1: [("99213", s * 100, s * paid, [("CO", "45", s * 20), ("PR", "2", s * share)]),      # noqa: E731
                                          ("11102", s * 50, s * 32, [("CO", "45", s * 10), ("PR", "2", s * 8)])]
        t = lambda k: f"66{n:04d}{k:02d}"            # noqa: E731, B023
        answer(store, n, MEDICARE, first(60, 20), trace=t(0), after=12, icn=f"M{n}1")
        answer(store, n, SUPP, [COPAY(14, 6), ("11102", 50, 0, [("CO", "96", 50)])], trace=t(1), after=20, status="2", icn=f"S{n}1")
        answer(store, n, MEDICARE, first(60, 20, -1), trace=t(2), after=60, status="22", icn=f"M{n}1")
        answer(store, n, MEDICARE, first(56, 24), trace=t(2), after=60, icn=f"M{n}2")
        rows = [charge(link, "99213", 100, svc=SVC, contractual=20, pat_paid=6, **names),
                charge(link, "11102", 50, svc=SVC, contractual=10, pat_paid=8, **names)]
        rows += [pay(link, c, a, code, svc=SVC, posted=on(d), payer=who[1], **names) for c, d, who, code, a in (
            (t(0), 14, MEDICARE, "99213", 60), (t(0), 14, MEDICARE, "11102", 32), (t(1), 22, SUPP, "99213", 14),
            (t(2), 62, MEDICARE, "99213", -4), (f"PAPER{n}", 75, SUPP, "99213", more))]
        built.append((rows, ar(n)))
    load_all(store, lg, tmp_path, built)
    run(store, today=TODAY)
    _r, ev = of(store, 1)
    assert ev["credit_cents"] == 1400 and (ev["insurance_over_cents"], ev["patient_over_cents"]) == (1400, 0), ev
    state, rule, _dollars, due, _who, asks = said(store, 1)
    assert (state, rule, due, asks) == ("done", "insurer_has_to_ask", None, {SUPP[1]: 14}), said(store, 1)
    assert "second_left_cents" not in ev, ev
    assert not [r for r in items(store) if r["signal"] == "CREDIT_BALANCE" and r["patient_control_number"] == F.claim_id(2)]


def test_the_supplements_payment_posted_again_under_another_name_is_no_third_insurers(world, tmp_path):
    """The supplement paid $10.00 of a $20.00 share and left $10.00, which the patient paid. In claim 1 EMA holds its $10.00 once
    more under another insurer's name, on no 835: that was read as a payment of the patient's part, and theirs as money to give
    back. In claim 2 that other insurer paid $6.00 of what the supplement left: $6.00 goes back to the patient."""
    store, lg = world
    built = []
    for n, other in ((1, 10), (2, 6)):
        link, names = F.link_no(n), {"primary": MEDICARE[1], "secondary": SUPP[1]}
        answer(store, n, MEDICARE, [("99213", 100, 60, [("CO", "45", 20), ("PR", "2", 20)])], trace=f"67{n:04d}00", after=12)
        answer(store, n, SUPP, [COPAY(10, 10)], trace=f"67{n:04d}01", after=20, status="2")
        built.append(([charge(link, "99213", 100, svc=SVC, contractual=20, pat_paid=10, **names),
                       pay(link, f"67{n:04d}00", 60, "99213", svc=SVC, posted=on(14), payer=MEDICARE[1], **names),
                       pay(link, f"67{n:04d}01", 10, "99213", svc=SVC, posted=on(22), payer=SUPP[1], **names),
                       pay(link, f"PAPER{n}", other, "99213", svc=SVC, posted=on(24), payer=AETNA[1], **names)], ar(n)))
    load_all(store, lg, tmp_path, built)
    run(store, today=TODAY)
    r, ev = of(store, 1)
    assert ev["credit_cents"] == 1000 and ev["patient_over_cents"] == 0, ev
    assert (r["work_state"], r["state_rule"]) == ("done", "insurer_has_to_ask"), r["state_basis"]
    assert ev["second_said"]["payer"] == SUPP[1] and ev["second_said"]["other_name"] == "Aetna", ev["second_said"]
    proof = " ".join(x["text"] for x in states.state_of(store.conn, r, today=TODAY)["evidence"])
    assert "it paid $20.00, part of it posted in EMA under Aetna: $10.00 more" in proof, proof
    assert said(store, 2)[:5] == ("work_now", "credit_refund", 6, None, "the patient"), said(store, 2)
    assert "answered second" not in steps(store, 2), steps(store, 2)       # its answer agrees with the share: nothing to ask


def test_a_supplement_paid_twice_is_named_though_the_patients_payment_is_shared(world, tmp_path):
    """The patient's $10.00 is on two visits of one day, so what they paid on this one is not known. The supplement's own answers
    say it paid the $20.00 share twice and took $5.00 back, which EMA never posted: all of the credit is its own."""
    store, lg = world
    built = []
    recoup(store, 1, SUPP, 5, k=5, after=70)
    for n, again in ((1, True), (2, False)):
        link, names = F.link_no(n), {"primary": MEDICARE[1], "secondary": SUPP[1]}
        answer(store, n, MEDICARE, [("99213", 100, 60, [("CO", "45", 20), ("PR", "2", 20)])], trace=f"68{n:04d}00", after=12)
        answer(store, n, SUPP, [COPAY(20, 0)], trace=f"68{n:04d}01", after=20, status="2", icn=f"S{n}1")
        rows = [charge(link, "99213", 100, svc=SVC, contractual=20, **names),
                pay(link, f"68{n:04d}00", 60, "99213", svc=SVC, posted=on(14), payer=MEDICARE[1], **names),
                pay(link, f"68{n:04d}01", 20, "99213", svc=SVC, posted=on(22), payer=SUPP[1], **names)]
        if again:
            answer(store, n, SUPP, [COPAY(20, 0)], trace=f"68{n:04d}02", after=50, status="2", icn=f"S{n}2")
            rows.append(pay(link, f"68{n:04d}02", 20, "99213", svc=SVC, posted=on(52), payer=SUPP[1], **names))
        else:
            rows.append(F.production_row(payer="Patient", link=None, cpt="99213", svc=SVC, posted=on(5), pat_paid=10))
        built.append((rows, ar(n)))
    load_all(store, lg, tmp_path, built)
    run(store, today=TODAY)
    assert {j for (j,) in store.conn.execute("SELECT DISTINCT pat_join FROM ema_lines WHERE cpt = '99213'")} == {"several"}
    _r, ev = of(store, 1)
    assert ev["credit_cents"] == 2000, ev
    state, rule, _dollars, due, _who, asks = said(store, 1)
    assert (state, rule, due, asks) == ("work_now", "credit_unposted_takeback", None, {SUPP[1]: 15}), (said(store, 1), ev["owed_to"])
    assert ev["owed_to"] == [[SUPP[1], 2000, refunds.INSURER]] and ev["second_said"]["to_post_cents"] == 500, ev


def test_a_second_payer_that_allows_more_changes_nothing_of_the_refund(world, tmp_path):
    """Control: the first plan allowed $60.00 and put it on the deductible; Medicare, second, allows $80.00: it paid $64.00 and left
    the patient $16.00, which they paid. The practice agreed to the first plan's $60.00, so the two answers disagree on what the
    patient owes: the credit of $20.00 is read as before, Medicare's $4.00 and the patient's $16.00, and nobody's never."""
    store, lg = world
    link, names = F.link_no(1), {"primary": BCBS[1], "secondary": MEDICARE[1]}
    answer(store, 1, BCBS, [("99213", 100, 0, [("CO", "45", 40), ("PR", "1", 60)])], trace="65000100", after=12, icn="B1")
    answer(store, 1, MEDICARE, [("99213", 100, 64, [("CO", "45", 20), ("PR", "2", 16)])], trace="65000200", after=30, status="2", icn="M1")
    rows = [charge(link, "99213", 100, svc=SVC, contractual=40, pat_paid=16, **names),
            pay(link, "65000100", 0, "99213", svc=SVC, posted=on(14), payer=BCBS[1], **names),
            pay(link, "65000200", 64, "99213", svc=SVC, posted=on(32), payer=MEDICARE[1], **names)]
    load_all(store, lg, tmp_path, [(rows, ar(1))])
    run(store, today=TODAY)
    r, ev = of(store, 1)
    assert (ev["credit_cents"], ev["insurance_over_cents"], ev["patient_over_cents"]) == (2000, 400, 1600) and "second_said" not in ev, ev
    assert ev["second_left_cents"] == 1600 and "the insurer that answered second says they owe $16.00" in steps(store, 1), ev
    assert said(store, 1)[:3] == ("work_now", "credit_refund", 20), (said(store, 1), r["state_basis"])


def test_two_policies_with_one_insurer_leave_the_patients_copay_to_decide(world, tmp_path):
    """The patient has two policies with one insurer. The first paid $55.00 and left a copay of $25.00; the second answered as second,
    paid $60.00 as if it were first and named its own copay of $20.00, which the patient paid; it took that payment back and paid
    it once more. The first answer stands: the second policy's money pays the $25.00 it left, the other $35.00 is the insurer's
    to ask for, and the patient's $20.00 is theirs to decide. Never all of it the insurer's."""
    store, lg = world
    link, names = F.link_no(1), {"primary": BCBS[1], "secondary": BCBS[1]}
    second = lambda s=1: [("99213", s * 100, s * 60, [("CO", "45", s * 20), ("PR", "3", s * 20)])]     # noqa: E731
    answer(store, 1, BCBS, [("99213", 100, 55, [("CO", "45", 20), ("PR", "3", 25)])], trace="69000100", after=12, icn="P1")
    answer(store, 1, BCBS, second(), trace="69000101", after=25, status="2", icn="Q1")
    answer(store, 1, BCBS, second(-1), trace="69000102", after=60, status="22", icn="Q1")
    answer(store, 1, BCBS, second(), trace="69000103", after=75, status="2", icn="Q2")
    rows = [charge(link, "99213", 100, svc=SVC, contractual=20, pat_paid=20, **names)]
    rows += [pay(link, t, c, "99213", svc=SVC, posted=on(d), payer=BCBS[1], **names)
             for t, d, c in (("69000100", 14, 55), ("69000101", 27, 60), ("69000102", 62, -60), ("69000103", 77, 60))]
    load_all(store, lg, tmp_path, [(rows, ar(1))])
    run(store, today=TODAY)
    r, ev = of(store, 1)
    assert (ev["credit_cents"], ev["insurance_over_cents"], ev["patient_over_cents"]) == (5500, 3500, 2000), ev
    assert ev["second_left_cents"] == 2000 and "the insurer that answered second says they owe $20.00. Ask it whether that is right" in steps(store, 1), ev
    assert said(store, 1)[:4] == ("work_now", "credit_refund", 20, None), (said(store, 1), r["state_basis"])


def test_a_takebacks_page_names_the_claims_credit_once(world, tmp_path):
    """Medicare paid a visit and a procedure, then took the procedure's $60.00 back and refused it; EMA posted neither, and $20.00 of
    the visit is still open. The claim is $40.00 in credit: the page's sentence, its step and the item say that one figure."""
    store, lg = world
    link, names = F.link_no(1), {"primary": MEDICARE[1]}
    share = [("CO", "45", 20), ("PR", "2", 20)]
    answer(store, 1, MEDICARE, [("99213", 100, 60, share), ("17000", 100, 60, share)], trace="61000100", after=12)
    answer(store, 1, MEDICARE, [("17000", -100, -60, [("CO", "45", -20), ("PR", "2", -20)])], trace="61000101", after=40, status="22", icn="N100")
    answer(store, 1, MEDICARE, [("17000", 100, 0, [("CO", "50", 100)])], trace="61000101", after=40, icn="N102")
    rows = [charge(link, "99213", 100, svc=SVC, contractual=20, **names),
            charge(link, "17000", 100, svc=SVC, contractual=100, **names),
            *(pay(link, "61000100", 60, c, svc=SVC, posted=on(14), payer=MEDICARE[1], **names) for c in ("99213", "17000"))]
    load_all(store, lg, tmp_path, [(rows, ar(1))])
    run(store, today=TODAY)
    r, ev = of(store, 1)
    assert ev["credit_cents"] == 4000 and said(store, 1)[:3] == ("work_now", "credit_unposted_takeback", 40), (said(store, 1), r["state_basis"])
    assert "EMA shows a credit of $40.00" in r["state_basis"], r["state_basis"]
    assert "EMA shows a credit of $40.00 only because it was never posted" in steps(store, 1), steps(store, 1)


@pytest.mark.parametrize("who", [MEDICARE, ADVANTAGE])
def test_a_real_overpayment_is_asked_for_in_full(world, tmp_path, who):
    """The controls: the same payment made twice, on two 835s or once on paper, goes back in full; a payment reversed in part, or a
    reversal that names no amount, never makes it smaller."""
    store, lg = world
    link, names = F.link_no(2), {"primary": who[1]}
    paper, a = visit(store, 2, who, (60,), patient=20)
    paper.append(pay(link, "5700200", 60, "99213", svc=SVC, posted=on(6), payer=who[1], **names))
    load_all(store, lg, tmp_path, [visit(store, 1, who, (60, 60), patient=20), (paper, a)])
    run(store, today=TODAY)
    for n in (1, 2):
        r, ev = of(store, n)
        assert said(store, n)[:3] == ("work_now", "credit_refund", 60) and "real_over" not in ev, (n, said(store, n), r["state_basis"])


def test_a_refund_posted_on_paper_comes_off_once(world, tmp_path):
    """The plan paid twice ($60.00 each) and the practice already sent $60.00 back, posted in EMA with no 835, while EMA wrote $25.00 too
    much off. Nothing is left to send: the credit is EMA's posting (the page asked to refund the $60.00 once more). Where the
    payer's own reversal took the money back too, nothing goes back either: that reversal is still to post."""
    store, lg = world
    built = []
    for n, takes in ((1, False), (2, True)):
        rows, a = visit(store, n, ADVANTAGE, (60, 60), patient=20, contractual=45)
        rows.append(pay(F.link_no(n), f"58{n:04d}00", -60, "99213", svc=SVC, posted=on(80), payer=ADVANTAGE[1], primary=ADVANTAGE[1]))
        if takes:
            reverse(store, n, ADVANTAGE, 60, k=1)
        built.append((rows, a))
    load_all(store, lg, tmp_path, built)
    run(store, today=TODAY)
    for n, rule in ((1, "credit_posting_gap"), (2, "credit_unposted_takeback")):
        r, ev = of(store, n)
        assert said(store, n)[:3] == ("work_now", rule, 25), (n, said(store, n), r["state_basis"])
        assert "refund $" not in steps(store, n) and "recoup" not in steps(store, n), steps(store, n)


def test_a_patients_payment_several_claims_share_leaves_the_credit_as_it_was(world, tmp_path):
    """The control: two claims of one patient, day and code, and a payment of the patient's EMA ties to neither. What they paid on
    each is not known, so how much of the credit is really owed back is not either: it stays for a person to check."""
    store, lg = world
    built = [visit(store, n, ADVANTAGE, (60,), contractual=45) for n in (1, 2)]
    built[0][0].append(F.production_row(payer="Patient", link=None, svc=SVC, posted=on(30), cpt="99213", pat_paid=20))
    load_all(store, lg, tmp_path, built)
    run(store, today=TODAY)
    for n in (1, 2):
        r, ev = of(store, n)
        assert store.conn.execute("SELECT DISTINCT pat_join FROM ema_lines WHERE link=?", (F.link_no(n),)).fetchall()[0][0] == "several"
        assert ev["credit_cents"] == 500 and "real_over" not in ev and said(store, n)[1] == "credit_refund", (ev, r["state_basis"])


def test_every_credits_parts_add_up_to_emas_credit(world, tmp_path):
    """What insurers have to ask for, what goes back, the takebacks to post and EMA's own posting make the whole credit, to the cent."""
    store, lg = world
    load_all(store, lg, tmp_path, [two_services(store, 1), posted_twice(store, 2), posted_twice(store, 3, patient=30), second_payers(store, 4),
                                   paid_twice_then_another_plan_refused(store, 5), visit(store, 6, BCBS, (60,), second=AETNA, second_paid=45,
                                                                                        contractual=45)])
    run(store, today=TODAY)
    got = items(store, "CREDIT_BALANCE")
    assert len(got) == 6, brief(got)
    for r in got:
        st = states.state_of(store.conn, r, today=TODAY)
        ev = states._ev(r)
        back = sum(c for _n, c, _p in st.get("goes_back") or []) + int(st.get("patient_back") or 0)
        asked, taken = int((st.get("insurer_asks") or {}).get("cents") or 0), int((st.get("takeback") or {}).get("cents") or 0)
        gap = int(st.get("gap_cents") or 0) if st["rule"] != "credit_unposted_takeback" or st.get("gap_cents") else 0
        assert back + asked + taken + gap == ev["credit_cents"], (r["patient_control_number"][-2:], st["rule"], back, asked, taken, gap, ev["credit_cents"])
        # and the reason line holds the whole of it: a page keeps 300 characters
        assert len(st["state_basis"]) < 300 and st["state_basis"].rstrip()[-1] in ".)" or st["rule"] == "credit_posting_gap", st["state_basis"]


# ---------------------------------------------------------------------------------------------------- the reading by itself
class Run:
    """What really_overpaid reads of a run: its 835 lines, their adjustments, what still stands, and the store."""

    def __init__(self, lines, adj, standing=None, claims=()):
        import sqlite3
        self.lines, self.adj = lines, adj
        self.standing = standing if standing is not None else {x["line_key"]: x["paid_cents"] for x in lines if x["paid_cents"] > 0}
        self.conn = sqlite3.connect(":memory:")
        self.conn.execute("CREATE TABLE claims (claim_key, transaction_key, patient_control_number, statement_from, payer_claim_control_number)")
        self.conn.execute("CREATE TABLE lines (claim_key, service_date)")
        for ck, tk, pcn, day in claims:
            self.conn.execute("INSERT INTO claims VALUES (?,?,?,?,?)", (ck, tk, pcn, day, ck))
            self.conn.execute("INSERT INTO lines VALUES (?,?)", (ck, day))


def line(k, paid, *, status="1", payer="AETNA", day="2026-04-01", n=1, code="99213"):
    return {"line_key": k, "claim_key": f"C{k}", "transaction_key": f"T{k}", "patient_control_number": F.claim_id(n), "procedure_code": code,
            "service_date": DAY, "paid_cents": paid, "claim_status_code": status, "payer_name": payer, "payer_group": None, "payment_date": day}


def key(n=1, code="99213"):
    from remitwatch.ema_reports import bill_of_claim
    return (bill_of_claim(F.claim_id(n)), DAY, code)


def test_a_doubt_never_makes_a_refund_smaller():
    adj = {"a": [("PR", "2", 2000), ("CO", "45", 2000)]}
    det = Run([line("a", 6000)], adj, claims=[("X", "TX", F.claim_id(7), "2026-02-01"), ("Y", "TY", F.claim_id(8), DAY), ("Z", "TZ", F.claim_id(9), None),
                                             ("W", "TW", F.claim_id(1), "2026-02-01")])
    # nothing on file for the services: every dollar received is the most that can go back
    got = once.really_overpaid(det, [key(code="99214")], [(None, "Aetna", 6000, "Ta", None, None)], 1500)
    assert got["owed_cents"] is None and (got["insurers_cents"], got["patient_cents"]) == (6000, 1500), got
    ev = {"evidence": {"real_over": got, "ema_as_of": "2026-06-30"}}
    assert [x["text"] for x in states._real_rows(ev["evidence"])] == [
        "What the insurers paid and did not take back comes to $60.00, and the patient paid $15.00: no more than $75.00 can go back"]
    assert once.really_overpaid(det, [], [], 1500) is None
    # an 835 not on file, or one that names a visit of the same day, one with no day or this very claim, is money received; one of
    # another visit alone is not
    for tk, over, moved in (("GONE", 1000, 0), ("TY", 1000, 0), ("TZ", 1000, 0), ("TW", 1000, 0), ("TX", 0, 1), (None, 1000, 0)):
        got = once.really_overpaid(det, [key()], [(None, "Aetna", 6000, "Ta", None, None), (None, "Aetna", 1000, tk, "2026-04-09", "0012345678")], 2000)
        assert (got["insurers_cents"], got["patient_cents"], len(got["elsewhere"])) == (over, 0, moved), (tk, got)
    assert got["owed_cents"] == [6000, 2000]
    moved = once.really_overpaid(det, [key()], [(None, "Aetna", 1000, "TX", "2026-04-09", "0012345678")], 0)["elsewhere"]
    assert moved == [[1000, "2026-04-09", "5678", "Aetna"]], moved


def test_a_recoupment_ema_posted_comes_off_an_insurer_with_no_answer_on_file():
    """A plan with no 835 paid the share twice on paper and took one payment back by a recoupment whose 835 is on file (it names the
    claim and pays another): EMA posted it. It holds one share, and owes nothing. Where its own 835s already count the
    takeback, the posting is not taken off again; and EMA's name of a payer is read as the one its 835 came under."""
    adj = {"a": [("PR", "2", 2000), ("CO", "45", 2000)], "b": [("OA", "23", 8000)]}
    paper = [(None, "SUPPLEMENT TEST", 2000, None, None, "1"), (None, "SUPPLEMENT TEST", 2000, None, None, "2"),
             (None, "SUPPLEMENT TEST", -2000, "TX", None, "3")]
    det = Run([line("a", 6000)], adj, claims=[("X", "TX", F.claim_id(7), "2026-02-01")])
    got = once.really_overpaid(det, [key()], [(None, "Aetna", 6000, "Ta", None, None), *paper], 0)
    assert (got["insurers_cents"], got["patient_cents"], got["to_post_cents"]) == (0, 0, 0), got
    det = Run([line("a", 6000), line("b", 2000, status="2", payer="SUPPLEMENT TEST")], adj, standing={"a": 6000},
              claims=[("X", "TX", F.claim_id(7), "2026-02-01")])
    got = once.really_overpaid(det, [key()], [(None, "Aetna", 6000, "Ta", None, None), (None, "SUPPLEMENT TEST", 2000, "Tb", None, "1"),
                                              (None, "SUPPLEMENT TEST", 2000, None, None, "2"), paper[2]], 0)
    assert (got["insurers_cents"], got["to_post_cents"]) == (0, 0), got                      # one stands (on paper): the share, once
    got = once.really_overpaid(det, [key()], [(None, "Aetna", 6000, "Ta", None, None), (None, "TESTCARE LIFE", 6000, "Ta", None, None),
                                              (None, "TESTCARE LIFE", 3000, None, None, "9")], 0)
    assert got["insurers_cents"] == 3000, got          # EMA's other name of the first payer: its money, all of it above its answer


def test_a_refusal_that_names_another_plan_says_the_share_only_where_no_other_company_answered():
    paid, ended = [("PR", "2", 2000), ("CO", "45", 2000)], [("PR", "27", 10000)]
    share = lambda adj, *ls: once.patient_share(Run(list(ls), adj), [key()], [])          # noqa: E731
    a, b = line("a", 6000), line("b", 0, payer="CIGNA TEST", day="2026-06-01")
    assert share({"b": ended}, b) == (10000, 10000)                                       # the only answer there is
    assert share({"a": [("CO", "109", 10000)], "b": ended}, line("a", 0), b) == (10000, 10000)    # both say so: the newest
    assert share({"a": paid, "b": ended}, a, b) == (2000, 2000)                           # the plan that paid says the share
    assert share({"a": paid, "b": [("PR", "27", 8000), ("PR", "1", 2000)]}, a, b) == (10000, 10000)       # a share of its own beside it
    # an answer that paid is that plan's answer, whatever reason stands beside the money: two paid as the first, so nothing is said
    assert share({"a": paid, "b": [("PR", "27", 9000)]}, a, line("b", 1000, payer="CIGNA TEST", day="2026-06-01")) is None


def test_the_other_insurers_money_counts_only_above_what_it_owed():
    adj = {"a": [("PR", "2", 2000), ("CO", "45", 2000)], "b": [("CO", "45", 7000)]}
    second = lambda **k: dict(line("b", 3000, status="2", payer="CIGNA TEST"), **k)     # noqa: E731
    det = Run([line("a", 6000), second()], adj)
    got = once.really_overpaid(det, [key()], [], 500)
    assert (got["insurers_cents"], got["patient_cents"]) == (1000, 500), got          # the share was covered: all the patient paid is theirs
    assert once.really_overpaid(det, [key()], [], 0)["patient_cents"] == 0
    # its own answer counts only where it agrees with the share: Medicare, second, that allows more is read the same way
    got = once.really_overpaid(Run([line("a", 6000), second(payer_name="MEDICARE OF KENTUCKY", payer_kind="medicare")], adj), [key()], [], 500)
    assert (got["insurers_cents"], got["patient_cents"], got["second"]) == (1000, 500, None), got
    # where it agrees, what it left is the patient's: $12.00 paid of the $20.00 and $8.00 left, paid twice
    agrees = dict(adj, b=[("OA", "23", 8000), ("PR", "3", 800)], c=[("OA", "23", 8000), ("PR", "3", 800)])
    twice = [line("a", 6000), dict(second(), paid_cents=1200), dict(line("c", 1200, status="2", payer="CIGNA TEST", day="2026-06-01"))]
    got = once.really_overpaid(Run(twice, agrees), [key()], [], 800)
    assert (got["insurers_cents"], got["patient_cents"]) == (1200, 0), got


def test_the_second_payers_answer_is_read_only_where_it_stands_for_the_whole_share():
    adj = {"a": [("PR", "2", 2000), ("CO", "45", 2000)], "e": [("PR", "2", 1000), ("CO", "45", 1000)]}
    cigna = lambda k, paid, **x: dict(line(k, paid, status="2", payer="CIGNA TEST"), **x)                  # noqa: E731
    held = lambda *cents: [(None, "CIGNA TEST", c, f"T{k}", "2026-04-02") for k, c in zip("bc", cents)]    # noqa: E731  (what EMA holds of it)
    keys = [key(), key(code="99214")]
    both = [line("a", 6000), line("e", 3000, code="99214")]
    # it paid the first service's $20.00 twice and refused the second as a copy of a claim no file shows: what it owed there is not known
    copy = dict(adj, b=[("OA", "23", 8000)], c=[("OA", "23", 8000)], d=[("CO", "18", 5000)])
    twice = both + [cigna("b", 2000), cigna("c", 2000, payment_date="2026-06-01"), cigna("d", 0, procedure_code="99214", payment_date="2026-06-01")]
    got = once._shares(Run(twice, copy), keys, held(2000, 2000))
    assert (got["share"], got["left"], got["owed"]) == (3000, 0, None), got
    # nor where it paid once more on paper: that payment can be the second service's
    paper = held(2000) + [(None, "CIGNA TEST", 2000, None, "2026-06-02")]
    got = once._shares(Run([x for x in twice if x["line_key"] != "c"], copy), keys, paper)
    assert (got["left"], got["owed"]) == (0, None), got
    # an answer with $0 and a share of its own is an answer: the patient's $10.00
    deductible = dict(copy, d=[("OA", "23", 4000), ("PR", "1", 1000)])
    got = once._shares(Run(twice, deductible), keys, held(2000, 2000))
    assert (got["left"], got["owed"]) == (1000, 2000), got

    # a refusal that came after its payment takes nothing back: $12.00 of the $20.00 is still its answer, paid twice
    left8 = dict(adj, b=[("OA", "23", 8000), ("PR", "3", 800)], c=[("OA", "23", 8000), ("PR", "3", 800)], d=[("CO", "96", 10000)])
    paid = [line("a", 6000), cigna("b", 1200), cigna("c", 1200, payment_date="2026-05-20")]
    refused = paid + [cigna("d", 0, payment_date="2026-06-01")]
    for lines in (paid, refused):
        got = once._shares(Run(lines, left8), [key()], held(1200, 1200))
        assert (got["left"], got["owed"]) == (800, 1200), got

    # a payment that adds to its first one: the two together are its answer, so $3.00 of the $20.00 is left, not $15.00
    adds = dict(adj, b=[("OA", "23", 8000), ("CO", "45", 800)], c=[("OA", "23", 9200), ("CO", "45", 300)])
    got = once._shares(Run([line("a", 6000), cigna("b", 1200), cigna("c", 500, payment_date="2026-06-01")], adds), [key()], held(1200, 500))
    assert (got["left"], got["owed"]) == (300, None), got


def test_a_payment_after_a_new_answer_is_read_only_where_it_leaves_what_the_older_one_left():
    # the first payer's older answer left $20.00, of which the second paid $12.00; the new one leaves $30.00
    adj = {"a": [("PR", "2", 2000), ("CO", "45", 2000)], "n": [("PR", "2", 3000), ("CO", "45", 2000)], "b": [("OA", "23", 8000), ("PR", "3", 800)]}
    lines = [line("a", 6000), dict(line("r", -6000, status="22", day="2026-05-01")), line("n", 5000, day="2026-05-01"),
             line("b", 1200, status="2", payer="CIGNA TEST", day="2026-04-10")]
    stands = {"a": 0, "n": 5000, "b": 1200}
    held = lambda cents: [(None, "CIGNA TEST", 1200, "Tb", "2026-04-11"), (None, "CIGNA TEST", cents, None, "2026-05-20")]     # noqa: E731
    # $22.00 more leaves the $8.00 its older answer left: it paid the claim again, and the older $12.00 is too much
    got = once._shares(Run(lines, adj, stands), [key()], held(2200))
    assert (got["share"], got["left"], got["owed"]) == (3000, 800, 2200), got
    # $15.00 more does not: nothing says what it left the patient, so all its money counts toward the share
    got = once._shares(Run(lines, adj, stands), [key()], held(1500))
    assert (got["share"], got["left"], got["owed"]) == (3000, 300, None), got


def test_a_second_policy_with_the_first_insurer_pays_of_the_share():
    adj = {"a": [("PR", "2", 2000), ("CO", "45", 2000)], "b": [("OA", "23", 8000)]}
    got = once.really_overpaid(Run([line("a", 6000), line("b", 2000, status="2")], adj), [key()], [], 0)
    assert (got["insurers_cents"], got["patient_cents"]) == (0, 0), got               # $60.00 and the $20.00 share: nothing too much
    got = once.really_overpaid(Run([line("a", 6000), line("b", 2000, status="2")], adj), [key()], [], 2000)
    assert (got["insurers_cents"], got["patient_cents"]) == (0, 2000), got            # and what the patient paid is theirs
    got = once.really_overpaid(Run([line("a", 7000), line("b", 2000, status="2")], dict(adj, a=[("PR", "2", 2000), ("CO", "45", 1000)])),
                               [key()], [], 0)
    assert (got["insurers_cents"], got["patient_cents"]) == (0, 0), got


def test_a_payers_own_part_holds_what_it_took_back_and_ema_still_shows():
    adj = {"a": [("PR", "2", 2000), ("CO", "45", 2000)], "b": [("OA", "23", 8000)], "c": [("OA", "23", 8000)]}
    lines = [line("a", 6000), line("b", 2000, status="2", payer="CIGNA TEST"), line("c", 2000, status="2", payer="CIGNA TEST", day="2026-05-01"),
             line("r", -2000, status="22", payer="CIGNA TEST", day="2026-06-01")]
    held = [(None, "AETNA", 6000, "Ta", "2026-04-02"), (None, "CIGNA TEST", 2000, "Tb", "2026-04-02"), (None, "CIGNA TEST", 2000, "Tc", "2026-05-02")]
    det = Run(lines, adj, {"a": 6000, "b": 2000, "c": 0})
    det.conn.execute("CREATE TABLE ema_lines (link, primary_payer)")
    got = once.really_overpaid(det, [key()], held, 0, link="L1")
    assert (got["insurers_cents"], got["to_post_cents"]) == (0, 2000), got            # nobody is owed anything; the takeback has to be posted
    assert sorted(got["over_by"].values()) == [0, 2000], got                          # and the part of the credit it makes is that payer's


def test_a_credits_parts_follow_what_each_insurer_was_paid_too_much(monkeypatch):
    kentucky, cigna, medicaid = "Medicare KY (CGS J15)", "Cigna", "Medicaid KY"
    plans = {kentucky: refunds.MEDICARE, cigna: refunds.INSURER, medicaid: refunds.MEDICAID}
    said_final = {"final": 6000, "stand": 7500, "share": 2000, "answered": "2026-05-01", "negative": False}

    def split(money, named, over, by, cleared=None, said_of=None):
        monkeypatch.setattr(once, "_ema_money", lambda det, link: [(g, g, c) for g, c in money])
        monkeypatch.setattr(once, "_first_payer_said", lambda det, keys, first: said_of)
        monkeypatch.setattr(once, "_another_paid_first", lambda *a: False)
        return once.credit_split(None, "L1", [key()], (named, named), over, plans, cleared=cleared, over_by=by)

    # the 835s explain only $8.00 of the $20.00: EMA holds $15.00 more of Medicare's money than its answers paid, and that is its part
    parts, proof = split([(kentucky, 7500), (cigna, 2500)], kentucky, 2000, {kentucky: 500, cigna: 300}, said_of=said_final)
    assert parts == [[kentucky, 1500, refunds.MEDICARE], [cigna, 500, refunds.INSURER]] and proof["ema_cents"] == 7500, (parts, proof)
    # they explain all of it: each has its own part
    parts, _proof = split([(kentucky, 7500), (cigna, 2500)], kentucky, 2000, {kentucky: 500, cigna: 1500}, said_of=said_final)
    assert parts == [[kentucky, 500, refunds.MEDICARE], [cigna, 1500, refunds.INSURER]], parts
    # the two were paid $25.00 too much and EMA's credit is $20.00: the program's $10.00 comes first
    parts, _proof = split([(cigna, 7500), (medicaid, 3000)], cigna, 2000, {cigna: 1500, medicaid: 1000})
    assert parts == [[cigna, 1000, refunds.INSURER], [medicaid, 1000, refunds.MEDICAID]], parts
    # Medicare's own answers show it was paid nothing too much, and no one is named instead: the 835s say whose it is
    parts, _proof = split([(kentucky, 7500), (cigna, 2500)], kentucky, 2000, {kentucky: 0, cigna: 2000}, cleared={"payer": None})
    assert parts == [[cigna, 2000, refunds.INSURER]], parts
    # where one is named instead, that stands
    assert split([(kentucky, 7500), (cigna, 2500)], kentucky, 2000, {kentucky: 0, cigna: 2000}, cleared={"payer": cigna}) is None


def test_an_insurer_that_answered_second_did_not_pay_as_the_first():
    """Beside Medicare, an insurer that holds more than twice the share may be the one that had to pay first. Its own 835 says it
    answered second: what it paid above the share is its own."""
    adj = {"a": [("PR", "2", 2000), ("CO", "45", 2000)], "b": [("OA", "23", 5470)]}
    held = [(None, "MEDICARE OF KENTUCKY", 6000, "Ta", "2026-04-02"), (None, "CIGNA TEST", 4530, "Tb", "2026-04-12")]
    first = line("a", 6000, payer="MEDICARE OF KENTUCKY")
    for lines, by in (([first, line("b", 4530, status="2", payer="CIGNA TEST")], [0, 2530]), ([first], [])):
        det = Run(lines, adj)
        det.conn.execute("CREATE TABLE ema_lines (link, primary_payer)")
        got = once.really_overpaid(det, [key()], held if by else [*held[:1], (*held[1][:3], None, held[1][4])], 0, link="L1")
        assert sorted(got["over_by"].values()) == by and got["insurers_cents"] == 2530, got


def test_the_proof_says_what_the_second_insurer_owed_by_its_own_answer():
    e = {"ema_as_of": "2026-06-30", "real_over": {"received_cents": [8000, 1000], "owed_cents": [6000, 2000], "insurers_cents": 1000,
                                                  "patient_cents": 0, "elsewhere": []}}
    said_too = dict(e, second_said={"payer": "Supplement Test Life", "held_cents": 2000, "owed_cents": 1000, "left_cents": 1000, "to_post_cents": 0})
    first = "The first payer's newest answer pays $60.00 and leaves a share of $20.00. "
    assert states._real_rows(said_too)[0]["text"] == first + (
        "Supplement Test Life, second, owed $10.00 by its own answer and left the patient $10.00; it paid $20.00 and the patient $10.00: "
        "$10.00 was paid too much")
    assert states._real_rows(e)[0]["text"] == first + (
        "The insurers paid $10.00 more than that, and the patient paid $10.00: $10.00 was paid too much")
