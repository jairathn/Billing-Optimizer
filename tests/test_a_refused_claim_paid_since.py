"""
A payer refused a whole claim and named no service line, and the bill was paid since.

Such an item closes on the later payment. The rule that closed it kept only that payment's date, so the closing had no money and no
payment to name, and the self-check that asks every closing for its proof (selfcheck, `closure_proof`) held the whole worklist from
that run on. And it took any payer's later payment: a second insurer's refusal closed when the first insurer paid another service of
the visit, which pays nothing of what the second insurer owes (the review of 22 Dec 2026).

What each test holds, over three runs (the first lists, the second reads the payment, the third has nothing new):
- a payer that refused the whole claim and paid it later closes the item, with the payment's day, number and dollars as the proof, on
  a remittance with service lines and on one without, and nothing is held;
- the first insurer's later payment of another service leaves the second insurer's refusal where it is, at its share, on Work now;
- so does the item a person sent, which stays theirs, and which the second insurer's own payment closes;
- the first insurer's corrected answer leaves the refusal with the share it left now, and closes it once it paid the share itself;
- the second insurer's own later payment closes its refusal, whatever it paid and in whichever role;
- remittances that arrive out of order end in the same list as all of them at once.

Every row is invented. Each test runs on the server's file store, the compact in-memory store and that store's image.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import actions
from remitwatch.detect import Detector
from tests import ema_fixtures as F
from tests.test_deductible_with_a_second_insurer import (_env, w, CLAIM8, P, S, SVC, ema_claim, ema_on_patient, first_payer,  # noqa: F401
                                                         late, on_patient, on_the_lists, the_item, whole_claim_answer)
from tests.test_detect_second_payer_more import patient_paid
from tests.test_ema_wiring import pay, remit

D = dt.date
FULL = [(S, "99213", 150, 100, [("CO", "45", 50)], {"allowed_cents": 10000}),
        (S, "11102", 200, 60, [("CO", "45", 140)], {"allowed_cents": 6000})]
VISIT = (S, "99213", 150, 96, [("CO", "45", 30), ("PR", "2", 24)], {"allowed_cents": 12000})        # $24 coinsurance left


def ran(w, day):
    """One run: nothing held, every closing with its proof. Returns the items by signal and claim id, stale ones left out."""
    det = w.run(day)
    checks = {c["id"]: c for c in (det.selfcheck or {}).get("checks") or [] if isinstance(c, dict)}
    assert not (det.selfcheck or {}).get("held"), {k: (v.get("status"), v.get("n"), v.get("sentence")) for k, v in checks.items()
                                                   if v.get("status") not in ("ok", "skipped", None)}
    assert checks["closure_proof"]["status"] == "ok", checks["closure_proof"]
    return det


def refusal(w):
    """The item of the payer's refusal of the whole claim (at most one)."""
    got = w.items("signal = 'CLAIM_DENIED_UNPAID' AND COALESCE(stale, 0) = 0")
    assert len(got) <= 1, [(f["title"], f["status"]) for f in got]
    return got[0] if got else None


def paid_later(f):
    return json.loads(f["evidence"])["paid_later"]


@pytest.mark.parametrize("lines", [True, False], ids=["with_service_lines", "without"])
@pytest.mark.parametrize("refused_by,answered", [("BLUE CROSS TEST", False), ("CIGNA TEST", False), ("CIGNA TEST", True)],
                         ids=["the_same_payer", "another_payer", "another_payer_after_its_own_answer"])
def test_a_whole_claim_refused_and_paid_since_closes_with_that_payment(w, lines, refused_by, answered):
    """Refused whole by the payer that paid it later, or by one whose coverage had ended before the right one was billed and paid
    (`answered`: that one had first put the visit on the deductible, as the first payer it was billed as)."""
    if answered:
        remit(w.s, trace=F.check_no(400), paid_on="2026-03-20", payer=refused_by, status="1",
              claims=[{"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA",
                       "lines": [(S, "99213", 150, 0, [("CO", "45", 30), ("PR", "1", 120)], {"allowed_cents": 12000})]}])
    whole_claim_answer(w, [("CO", "16", 150)], payer=refused_by, on="2026-04-01", trace=108)
    w.load([late(D(2026, 5, 18))])
    ran(w, "2026-04-20")
    f = refusal(w)
    assert (f["status"], f["work_state"]) == ("open", "work_now"), f["state_basis"]
    if lines:
        first_payer(w, 8, paid_on="2026-05-15", trace=F.check_no(300), lines=FULL)
    else:
        whole_claim_answer(w, [("CO", "45", 50)], payer="BLUE CROSS TEST", on="2026-05-15", trace=300, status="1", paid=100)
    for day in ("2026-05-20", "2026-05-21"):
        ran(w, day)
        f = refusal(w)
        cents = 16000 if lines else 10000               # (both services paid that day; the claim's total where it names none)
        assert (f["status"], f["work_state"], f["recovered_cents"]) == ("resolved", "done", cents), (f["state_basis"], f["auto_note"])
        got = paid_later(f)
        assert (got["payment_date"], got["trace"], got["paid_cents"]) == ("2026-05-15", F.check_no(300), cents), got
        assert f"2026-05-15, trace {F.check_no(300)}, ${cents / 100:.2f}" in f["auto_note"], f["auto_note"]


def visit_and_biopsy(w, *, number=None, wholly=False):
    """Blue Cross paid the 99213 $96 and left $24 on the patient (`wholly`: put all of its $120 on the deductible), and denied the 11102;
    Cigna refused the whole claim (`number`: the practice's own claim to it, under a number of its own)."""
    visit = (S, "99213", 150, 0, [("CO", "45", 30), ("PR", "1", 120)], {"allowed_cents": 12000}) if wholly else VISIT
    first_payer(w, 8, lines=[visit, (S, "11102", 200, 0, [("CO", "16", 200)], {"allowed_cents": 0})])
    w.load(ema_claim(8, paid=0 if wholly else 96, co45=30) + ema_claim(8, paid=None, co45=None, cpt="11102", amount=200) + [late(D(2026, 5, 18))])
    cigna_refuses(w, number)


def cigna_refuses(w, number=None, on="2026-04-20"):
    tk = whole_claim_answer(w, [("CO", "16", 350)], on=on)
    if number:
        w.s.conn.execute("UPDATE claims SET patient_control_number = ? WHERE transaction_key = ?", (number, tk))
        w.s.conn.commit()


def biopsy_paid(w):
    first_payer(w, 8, paid_on="2026-05-15", trace=F.check_no(300),
                lines=[(S, "11102", 200, 100, [("CO", "45", 100)], {"allowed_cents": 10000})])


@pytest.mark.parametrize("wholly", [False, True], ids=["a_coinsurance", "a_deductible"])
@pytest.mark.parametrize("own_number", [False, True], ids=["one_claim_number", "a_number_of_its_own"])
def test_the_first_insurers_payment_of_another_service_leaves_the_second_insurers_refusal(w, own_number, wholly):
    visit_and_biopsy(w, number=F.claim_id(8, 2) if own_number else None, wholly=wholly)
    cents = 12000 if wholly else 2400
    ran(w, "2026-05-10")
    f = refusal(w)
    assert (f["payer_group"], f["shortfall_cents"], f["work_state"]) == ("Cigna", cents, "work_now"), (f["title"], f["state_basis"])
    biopsy_paid(w)
    for day in ("2026-05-20", "2026-05-21"):
        ran(w, day)
        f = refusal(w)
        assert (f["payer_group"], f["shortfall_cents"], f["status"], f["work_state"]) == ("Cigna", cents, "open", "work_now"), \
            (f["title"], f["state_basis"], f["auto_note"])
        assert [x for x in on_the_lists(w)[0] if x[0] != "REMIT_NOT_POSTED"] == [("CLAIM_DENIED_UNPAID", cents)], on_the_lists(w)


@pytest.mark.parametrize("own_number", [False, True], ids=["one_claim_number", "a_number_of_its_own"])
def test_a_refusal_a_person_sent_again_stays_theirs_until_that_insurer_pays(w, own_number):
    visit_and_biopsy(w, number=F.claim_id(8, 2) if own_number else None)
    ran(w, "2026-05-10")
    fid = refusal(w)["finding_id"]
    assert actions.apply_status(w.conn, fid, "appealed", "Corrected claim sent: Cigna", None, "Biller One", at="2026-05-10T15:00:00+00:00")
    w.conn.commit()
    biopsy_paid(w)
    for day in ("2026-05-20", "2026-05-21"):
        ran(w, day)
        f = the_item(w, fid)
        assert (f["stale"] or 0, f["status"], f["work_state"], f["shortfall_cents"]) == (0, "appealed", "waiting", 2400), \
            (f["state_basis"], f["auto_note"])
    remit(w.s, trace=F.check_no(400), paid_on="2026-06-01", payer="CIGNA TEST", status="2",
          claims=[{"pcn": F.claim_id(8, 2 if own_number else 1), "last": "SAMPLE", "first": "DELTA",
                   "lines": [(S, "99213", 150, 24, [("OA", "23", 126)], {"allowed_cents": 12000})]}])
    ran(w, "2026-06-05")
    f = the_item(w, fid)
    assert (f["status"], f["work_state"], f["recovered_cents"]) == ("resolved", "done", 2400), (f["state_basis"], f["auto_note"])
    assert (paid_later(f)["trace"], paid_later(f)["paid_cents"]) == (F.check_no(400), 2400), paid_later(f)


def corrected(w, lines, on="2026-05-15"):
    """Blue Cross takes its answer of the visit back and gives a new one, on one remittance."""
    back = (S, "99213", -150, -96, [("CO", "45", -30), ("PR", "2", -24)], {"allowed_cents": -12000})
    remit(w.s, trace=F.check_no(300), paid_on=on, payer="BLUE CROSS TEST", status="1",
          claims=[{"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA", "status": st, "lines": ls} for st, ls in (("22", [back]), ("1", lines))])


def visit_refused(w, sent):
    """Blue Cross paid the visit $96 and left $24; Cigna refused the whole claim; a biller sent it again, or nobody did."""
    first_payer(w, 8, lines=[VISIT])
    w.load(ema_claim(8, paid=96, co45=30) + [late(D(2026, 5, 18))])
    cigna_refuses(w)
    ran(w, "2026-05-10")
    fid = refusal(w)["finding_id"]
    if sent:
        assert actions.apply_status(w.conn, fid, "appealed", "Corrected claim sent: Cigna", None, "Biller One", at="2026-05-10T15:00:00+00:00")
        w.conn.commit()
    return fid


@pytest.mark.parametrize("sent", [False, True], ids=["nobody_worked_it", "a_person_sent_it"])
@pytest.mark.parametrize("share", [24, 40], ids=["the_same_share", "a_larger_share"])
def test_a_corrected_answer_of_the_first_insurer_leaves_the_refusal_with_what_it_left_now(w, share, sent):
    """Blue Cross took its answer back and gave it again. Cigna was billed and refused: nothing says 'never billed', and the item a
    biller sent stays theirs, with today's share."""
    fid = visit_refused(w, sent)
    corrected(w, [(S, "99213", 150, 120 - share, [("CO", "45", 30), ("PR", "2", share)], {"allowed_cents": 12000})])
    w.load([pay(F.link_no(8), F.check_no(300), dollars, svc=SVC, posted=D(2026, 5, 18), payer=P["bcbs"], **CLAIM8)
            for dollars in (-96, 120 - share)] + [late(D(2026, 5, 19))])
    for day in ("2026-05-20", "2026-05-21"):
        ran(w, day)
        assert [x for x in on_the_lists(w)[0] if x[0] != "REMIT_NOT_POSTED"] == [("CLAIM_DENIED_UNPAID", share * 100)], on_the_lists(w)
        assert the_item(w, fid)["status"] == ("appealed" if sent else "open"), the_item(w, fid)["state_basis"]


@pytest.mark.parametrize("sent", [False, True], ids=["nobody_worked_it", "a_person_sent_it"])
def test_the_first_insurer_paying_the_share_itself_closes_the_refusal_with_that_payment(w, sent):
    """Blue Cross corrected its answer and paid the $120 in full: nothing is left for Cigna. The $24 came with that payment."""
    fid = visit_refused(w, sent)
    corrected(w, [(S, "99213", 150, 120, [("CO", "45", 30)], {"allowed_cents": 12000})])
    for day in ("2026-05-20", "2026-05-21"):
        ran(w, day)
        f = the_item(w, fid)
        assert (f["stale"] or 0, f["status"], f["work_state"], f["shortfall_cents"], f["recovered_cents"]) == (0, "resolved", "done", 2400, 2400), \
            (f["state_basis"], f["auto_note"])
        assert (paid_later(f)["trace"], paid_later(f)["claim"]) == (F.check_no(300), F.claim_id(8)), paid_later(f)
        assert [x for x in on_the_lists(w)[0] if x[0] != "REMIT_NOT_POSTED"] == [], on_the_lists(w)


@pytest.mark.parametrize("sent", [False, True], ids=["nobody_worked_it", "a_person_sent_it"])
def test_a_refusal_whose_share_the_patient_paid_is_never_money_the_first_insurer_brought(w, sent):
    """The patient paid the $24. An item nobody worked leaves; one a biller sent stays theirs to close. Neither is money recovered:
    Blue Cross's payment of April 1 came before the refusal."""
    fid = visit_refused(w, sent)
    w.load([patient_paid(8, 2400, on_link=True, posted=D(2026, 5, 18)), late(D(2026, 5, 19))])
    for day in ("2026-05-20", "2026-05-21"):
        ran(w, day)
        got = [(f["status"], f["recovered_cents"] or 0) for f in w.items("finding_id = ? AND COALESCE(stale, 0) = 0", fid)]
        assert got == ([("appealed", 0)] if sent else []), got


def test_a_refusal_before_the_first_insurer_answered_leaves_the_share_to_bill(w):
    """Cigna, billed first by mistake, put $120 on the deductible, then refused the claim; Blue Cross answered after both. Nobody has asked
    Cigna for the $24 Blue Cross left."""
    remit(w.s, trace=F.check_no(400), paid_on="2026-03-10", payer="CIGNA TEST", status="1",
          claims=[{"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA",
                   "lines": [(S, "99213", 150, 0, [("CO", "45", 30), ("PR", "1", 120)], {"allowed_cents": 12000})]}])
    cigna_refuses(w, on="2026-03-20")
    first_payer(w, 8, lines=[VISIT])
    w.load(ema_claim(8, paid=96, co45=30) + [late(D(2026, 5, 18))])
    ran(w, "2026-05-20")
    assert ("SECONDARY_NOT_BILLED", 2400) in on_the_lists(w)[0], on_the_lists(w)


def test_a_refusal_never_closes_while_the_rule_that_reads_the_share_failed(w, monkeypatch):
    """The rule that says what is left of the share stopped on an error: no payment closes the item, and nothing of it is recovered."""
    fid = visit_refused(w, True)
    corrected(w, [(S, "99213", 150, 80, [("CO", "45", 30), ("PR", "2", 40)], {"allowed_cents": 12000})])

    def fails(*a, **kw):
        raise ValueError("invented")
    monkeypatch.setattr("remitwatch.detect.Detector._snb_ema_lines", fails)
    monkeypatch.delenv("REMITWATCH_EMA_STRICT", raising=False)          # (as on a server: the step is logged, the run goes on)
    with pytest.raises(AssertionError, match="secondary_not_billed"):   # (the test world's own check that no step failed, after the run)
        w.run("2026-05-20")
    f = the_item(w, fid)
    assert (f["status"], f["recovered_cents"] or 0) == ("appealed", 0), (f["state_basis"], f["auto_note"])


@pytest.mark.parametrize("paid", ["in_full", "with_the_same_share_left"])
def test_a_refusal_answered_before_the_first_run_makes_no_closed_item(w, paid):
    """Everything arrived before the first run. Paid in full since: no item at all, as nothing was ever listed. The same share left:
    the refusal is the one item."""
    first_payer(w, 8, lines=[VISIT])
    w.load(ema_claim(8, paid=96, co45=30) + [late(D(2026, 5, 18))])
    cigna_refuses(w)
    corrected(w, [(S, "99213", 150, 120, [("CO", "45", 30)], {"allowed_cents": 12000}) if paid == "in_full" else VISIT])
    ran(w, "2026-05-20")
    assert [(f["signal"], f["status"], f["shortfall_cents"]) for f in w.items("COALESCE(stale, 0) = 0 AND signal <> 'REMIT_NOT_POSTED'")] == \
        ([] if paid == "in_full" else [("CLAIM_DENIED_UNPAID", "open", 2400)])


@pytest.mark.parametrize("status", ["2", "1"], ids=["as_second", "as_if_first"])
def test_a_whole_claim_the_second_insurer_paid_is_not_billed_again_after_a_corrected_answer(w, status):
    """Cigna paid the claim's $24 and named no service; Blue Cross then took its answer back and gave the same one again."""
    first_payer(w, 8, lines=[VISIT])
    whole_claim_answer(w, [("OA", "23", 126)], status=status, paid=24)
    corrected(w, [VISIT])
    w.load(ema_claim(8, paid=96, co45=30) + [late(D(2026, 5, 18))])
    ran(w, "2026-05-20")
    assert [x for x in on_the_lists(w)[0] if x[0] != "REMIT_NOT_POSTED"] == [], on_the_lists(w)


def test_whose_payment_answers_a_refusal():
    """The payer is told by its id, its name or its group; in a group of many payers, only by the name."""
    same = Detector._refused_by
    cigna = {"txn_payer": "CIGNA TEST", "payer_group": "Cigna"}
    assert same(cigna, {"payer_name": "CIGNA TEST", "payer_group": "Cigna"}) and same(cigna, {"payer_name": "CIGNA OTHER", "payer_group": "Cigna"})
    assert not same(cigna, {"payer_name": "BLUE CROSS TEST", "payer_group": "Anthem / BCBS"})
    plan = {"txn_payer": "PLAN ONE TEST", "payer_group": "Self-funded plan TPAs"}
    assert same(plan, {"payer_name": "PLAN ONE TEST", "payer_group": "Self-funded plan TPAs"})
    assert not same(plan, {"payer_name": "PLAN TWO TEST", "payer_group": "Self-funded plan TPAs"})


@pytest.mark.parametrize("status", ["2", "1"], ids=["as_second", "as_if_first"])
def test_the_second_insurers_own_payment_closes_its_refusal_whatever_it_paid(w, status):
    """$120 on the deductible; Cigna refused the claim, then paid $100 of it and left $20 to the patient."""
    on_patient(w)
    w.load(ema_on_patient() + [late(D(2026, 5, 18))])
    whole_claim_answer(w, [("CO", "16", 150)])
    ran(w, "2026-05-10")
    assert (refusal(w)["shortfall_cents"], refusal(w)["work_state"]) == (12000, "work_now")
    remit(w.s, trace=F.check_no(400), paid_on="2026-05-15", payer="CIGNA TEST", status=status,
          claims=[{"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA",
                   "lines": [(S, "99213", 150, 100, [("CO", "45", 30), ("PR", "2", 20)], {"allowed_cents": 12000})]}])
    for day in ("2026-05-20", "2026-05-21"):
        ran(w, day)
        f = refusal(w)
        assert (f["status"], f["work_state"], f["recovered_cents"]) == ("resolved", "done", 10000), (f["title"], f["state_basis"], f["auto_note"])
        assert paid_later(f)["trace"] == F.check_no(400), paid_later(f)
        assert [x for x in on_the_lists(w)[0] if x[0] != "REMIT_NOT_POSTED"] == [], on_the_lists(w)


def test_remittances_out_of_order_end_in_the_same_list(w):
    """Cigna's refusal and Blue Cross's payment of the biopsy arrive first, Blue Cross's first remittance last: the refusal is a second
    insurer's after all, and asks for its $24 again."""
    w.load(ema_claim(8, paid=96, co45=30) + ema_claim(8, paid=None, co45=None, cpt="11102", amount=200) + [late(D(2026, 5, 18))])
    cigna_refuses(w)
    ran(w, "2026-05-10")
    biopsy_paid(w)
    ran(w, "2026-05-20")
    first_payer(w, 8, lines=[VISIT, (S, "11102", 200, 0, [("CO", "16", 200)], {"allowed_cents": 0})])
    w.load([late(D(2026, 5, 19))])              # (the cycle matches EMA's checks with the new remittance before it analyses)
    for day in ("2026-05-21", "2026-05-22"):
        ran(w, day)
        assert [x for x in on_the_lists(w)[0] if x[0] != "REMIT_NOT_POSTED"] == [("CLAIM_DENIED_UNPAID", 2400)], \
            (on_the_lists(w), refusal(w) and refusal(w)["auto_note"])
