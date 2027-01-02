"""
A check that says it paid a claim and keeps the same money back: an entry of that very check (PLB WO) names the claim (2 Jan 2027).

The remittance reads as a payment and EMA posts it as one, so nothing showed that the money never came: four claims of one year, about $140, were on
no list. The insurer counts the claim as paid before, by a check nobody here has, so that check is what to ask for first. Most such entries are
harmless: one claim printed on two checks, each holding back what the other one pays, or a claim answered again beside a payment that stays.

And two lesions under one code, each with its share: the payment of one lesion's share is no payment of the other's, which was taken back.

Every row is invented; the remittances and EMA's reports go through the real loaders and the Detector, on the server's store, the compact one and its
image.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from tests import ema_fixtures as F
from tests.test_a_second_insurers_payment_taken_back_in_part import (DAY, SUP, TODAY, brief, excision, in_ema, page, supplement, taken, takes,
                                                                      wart, whole_claim, words)
from tests.test_detect_second_payer_more import S, SVC, _env, patient_paid, pay, w  # noqa: F401
from tests.test_guard_jlm import _send837, _tables_837
from tests.test_the_second_payer_has_only_the_old_answer import back, medicare
from tests.test_words_second_payers import second_835

PAID_ON = "2026-04-05"


def entry(w, tk, cents, reason="WO", names=None, on=PAID_ON, payer=SUP):
    """An entry of that remittance which names our claim (or the insurer's own number for it)."""
    w.conn.execute("INSERT INTO plb (transaction_key, payer_name, payment_date, reason_code, reference, amount_cents) VALUES (?, ?, ?, ?, ?, ?)",
                   (tk, payer, on, reason, names or F.claim_id(8), cents))
    w.conn.commit()


def rows(w):
    """The takeback items, by service."""
    return sorted(taken(w), key=lambda f: (f["procedure_code"], f["service_date"]))


def kept(w, cents=4200, **kw):
    """Medicare left $30.00 and $12.00 on the patient; the supplement's check says it paid both, and keeps `cents` back by an entry of its own."""
    medicare(w, "2026-03-20", DAY, k=1)
    tk = supplement(w, 1, PAID_ON)
    entry(w, tk, cents, **kw)
    return tk


# ================================================================== the money never came: a row
def test_a_check_that_keeps_back_what_it_pays_is_a_row(w):
    kept(w)
    w.run(TODAY)
    assert brief(rows(w)) == [("TAKEBACK", "11402", "work_now", "bill_patient", 3000), ("TAKEBACK", "17000", "work_now", "bill_patient", 1200)], brief(w.items())
    for f in rows(w):
        tb = json.loads(f["evidence"])["taken_back"]
        assert tb["same_check"] is True and tb["date"] == tb["paid"]["date"] == PAID_ON, tb
        assert "says it paid its share as second payer on 2026-04-05, but it kept the money back on the same check: find out why" in f["title"], f["title"]
    once = [(f["finding_id"], f["title"], f["state_basis"]) for f in rows(w)]
    w.run(TODAY)
    assert [(f["finding_id"], f["title"], f["state_basis"]) for f in rows(w)] == once, "a second run says the same"


def test_a_part_kept_back_is_a_row_of_that_part(w):
    """$27.00 is no service's own amount, and the claim has no other payment: it is counted on the largest."""
    kept(w, 2700)
    w.run(TODAY)
    got = rows(w)
    assert brief(got) == [("TAKEBACK", "11402", "work_now", "bill_patient", 2700)], brief(w.items())
    assert "says it paid $30.00 as second payer on 2026-04-05, but it kept $27.00 of it back on the same check" in got[0]["title"], got[0]["title"]
    assert "remittance of Apr 5, 2026 says it paid $30.00 as second payer, but it kept $27.00 of that back on the same check, which leaves $3.00 of the $30.00" \
        in got[0]["state_basis"], got[0]["state_basis"]


def test_the_page_asks_for_the_first_check(w):
    """One question for the whole claim: the entry names it, not the service."""
    kept(w)
    w.run(TODAY)
    f = rows(w)[0]
    said, step = words(w, f), page(w, f)["next_step"]
    assert step["action"].startswith("Ask TEST MEDIGAP LIFE which check paid this claim first: its remittance of Apr 5, 2026 says it paid $42.00 for this claim as "
                                     "second payer and kept all of that back on that same check, so that money never came."), step["action"]
    for part in ("No other payment of it is on file here.", "$30.00 of it is counted on this service. The remittance names the claim, not the service, and it paid 2 services of it.",
                 "It was never cashed, or there was none: ask TEST MEDIGAP LIFE to pay the $30.00, and press Mark sent.",
                 "The practice cashed it: find it at the bank, post it in EMA on this claim, and press Done.",
                 "says it owes nothing: put $30.00 on the patient's next statement and press Billed the patient"):
        assert part in said, said
    assert "took it back" not in said and "post the takeback" not in said, said
    assert {"mark_sent", "mark_done", "billed_patient"} <= set(step["buttons"]), step["buttons"]
    assert f["state_basis"].startswith("TEST MEDIGAP LIFE's remittance of Apr 5, 2026 says it paid"), f["state_basis"]        # (never the group's name)


def test_one_service_kept_back_whole_is_told_alone(w):
    """$30.00 is the excision's payment to the cent: the question is about that amount."""
    kept(w, 3000)
    w.run(TODAY)
    assert brief(rows(w)) == [("TAKEBACK", "11402", "work_now", "bill_patient", 3000)], brief(w.items())
    step = page(w, rows(w)[0])["next_step"]
    assert "says it paid $30.00 as second payer and kept the same money back on that same check" in step["action"] and "names the claim" not in " ".join(step["steps"]), step


def test_each_page_names_the_entrys_whole_amount(w):
    """More than the largest payment, and no sum of payments: one service whole and a part of the next. Each page names the entry's whole amount."""
    kept(w, 3700)
    w.run(TODAY)
    got = rows(w)
    assert brief(got) == [("TAKEBACK", "11402", "work_now", "bill_patient", 3000), ("TAKEBACK", "17000", "work_now", "bill_patient", 700)], brief(w.items())
    for f, mine in zip(got, ("$30.00", "$7.00")):
        said = words(w, f)
        assert "says it paid $42.00 for this claim as second payer and kept $37.00 of that back on that same check" in said, said
        assert said.count("The remittance names the claim, not the service") == 1 and f"{mine} of it is counted on this service." in said, said


def test_a_supplement_that_prints_its_day_as_a_period_reads_the_same(w):
    """A group of supplements gives no day, but a period of one. Its answer was none of the visit's to the item's state, so the page said that the
    first insurer's answer was not on file (2 Jan 2027)."""
    tk = kept(w)
    w.conn.execute("UPDATE lines SET service_date = NULL, service_period_start = ?, service_period_end = ? WHERE transaction_key = ?", (S, S, tk))
    w.conn.execute("UPDATE claims SET statement_from = NULL, statement_to = NULL WHERE transaction_key = ?", (tk,))
    w.conn.commit()
    w.run(TODAY)
    assert brief(rows(w)) == [("TAKEBACK", "11402", "work_now", "bill_patient", 3000), ("TAKEBACK", "17000", "work_now", "bill_patient", 1200)], brief(w.items())
    assert not any("not on file, so" in f["state_basis"] for f in rows(w)), [f["state_basis"] for f in rows(w)]


def test_the_page_of_a_part_says_the_sums(w):
    kept(w, 2700)
    w.load(in_ema())
    w.run(TODAY)
    said = words(w, rows(w)[0])
    assert "says it paid $30.00 as second payer and kept $27.00 of that back on that same check" in said, said
    assert "The amount is counted on this service's payment: ask which service it means." in said and "EMA posted it on" not in said, said
    assert "What is open: Medicare left $30.00 to the patient, and $3.00 of that is paid." in said and "ask TEST MEDIGAP LIFE to pay the $27.00" in said, said


def test_emas_line_shows_it_as_paid(w):
    """EMA posted the supplement's two payments and shows nothing open. That settles nothing: no money came. The page says what EMA shows."""
    kept(w)
    w.load(in_ema())
    w.run(TODAY)
    got = rows(w)
    assert brief(got) == [("TAKEBACK", "11402", "work_now", "bill_patient", 3000), ("TAKEBACK", "17000", "work_now", "bill_patient", 1200)], brief(w.items())
    said = words(w, got[0])
    assert "No other payment of it is on file here, and EMA shows only this one." in said, said
    assert "EMA shows this payment as received: once you know, correct it there, so EMA's balance is right." in said and "post the takeback" not in said, said


def paid_in_ema(payer=SUP, on=dt.date(2026, 4, 1), check=F.check_no(990)):
    """EMA holds a payment of both shares under a check that no remittance on file carries."""
    return [pay(F.link_no(8), check, n, cpt=c, svc=SVC, posted=on, payer=payer, patient=2, secondary=SUP, primary=F.PAYERS["medicare"])
            for c, n in (("11402", 30), ("17000", 12))]


def test_its_first_check_in_ema_settles_it(w):
    """The supplement had paid the claim four days before, by a check whose remittance never came, and EMA holds it: nothing is missing."""
    kept(w)
    w.load(in_ema(*paid_in_ema()))
    w.run(TODAY)
    assert brief(rows(w)) == [("TAKEBACK", "11402", "done", "repaid_after_takeback", 3000), ("TAKEBACK", "17000", "done", "repaid_after_takeback", 1200)], brief(w.items())
    assert rows(w)[0]["state_basis"].startswith("Paid by an earlier check: EMA shows $30.00 from TEST MEDIGAP LIFE posted Apr 1, 2026"), rows(w)[0]["state_basis"]


def test_a_later_check_in_ema_is_a_payment_again(w):
    kept(w)
    w.load(in_ema(*paid_in_ema(on=dt.date(2026, 5, 4))))
    w.run(TODAY)
    assert {(f["work_state"], f["state_rule"]) for f in rows(w)} == {("done", "repaid_after_takeback")}, brief(w.items())
    assert rows(w)[0]["state_basis"].startswith("Paid again after the takeback: EMA shows $30.00"), rows(w)[0]["state_basis"]


def test_another_insurers_check_in_ema_is_not_its_first(w):
    """Medicare's own payment under a check without a remittance says nothing of the supplement's."""
    kept(w)
    w.load(in_ema(*paid_in_ema(payer=F.PAYERS["medicare"])))
    w.run(TODAY)
    assert [x[2:] for x in brief(rows(w))] == [("work_now", "bill_patient", 3000), ("work_now", "bill_patient", 1200)], brief(w.items())


def test_a_patient_who_paid_the_share_gets_no_bill_for_it(w):
    kept(w)
    w.load(in_ema(patient_paid(8, 3000, cpt="11402", posted=dt.date(2026, 4, 20))))
    w.run(TODAY)
    f = rows(w)[0]
    step = page(w, f)["next_step"]
    assert f["state_basis"].endswith("it kept that money back on the same check: the patient has paid it, so send no bill"), f["state_basis"]
    assert step["action"] == ("Send the patient no bill: EMA shows that they have paid the $30.00 TEST MEDIGAP LIFE never sent (its remittance of Apr 5, 2026 says it paid, "
                              "but it kept the money back on the same check)."), step["action"]
    assert "take it off there" in words(w, f) and "next statement" not in words(w, f), words(w, f)
    assert "put $12.00 on the patient's next statement and press Billed the patient" in words(w, rows(w)[1]), words(w, rows(w)[1])


def test_the_page_after_the_window_to_dispute_it_asks_for_the_check_first(w):
    """A year later nothing can be disputed, but the check can still be asked for: the patient is billed only once the insurer owes nothing."""
    kept(w)
    w.load(in_ema())
    w.run("2027-06-01")
    f = rows(w)[0]
    assert brief([f]) == [("TAKEBACK", "11402", "work_now", "bill_patient", 3000)], brief([f])
    assert page(w, f, "2027-06-01")["next_step"]["action"].startswith("Ask TEST MEDIGAP LIFE which check paid this claim first"), words(w, f, "2027-06-01")


def test_a_first_insurers_check_that_keeps_its_payment_back(w):
    """The same from the insurer that pays first: what its check says it paid never came, so its page asks for the first check too."""
    tk = medicare(w, "2026-03-20", [excision(), wart()], k=1)
    payer = w.conn.execute("SELECT payer_name FROM transactions WHERE transaction_key = ?", (tk,)).fetchone()[0]
    entry(w, tk, 16800, on="2026-03-20", payer=payer)
    w.run("2026-05-01")
    got = rows(w)
    assert [x[:3] + x[4:] for x in brief(got)] == [("TAKEBACK", "11402", "work_now", 12000), ("TAKEBACK", "17000", "work_now", 4800)], brief(w.items())
    assert "says it paid on 2026-03-20, but it kept the money back on the same check: find out why" in got[0]["title"], got[0]["title"]
    said = words(w, got[0], "2026-05-01")
    assert "which check paid this claim first" in said and "if it was not, dispute it by" in said and "says it owes nothing" not in said, said
    assert "overpayment letter" not in said and "post it in EMA as a takeback" not in said, said


# ================================================================== nothing is missing: no row
def the_first_payer_lowered_it(w):
    """Medicare halved the excision, and the supplement answered again with $15.00, keeping $15.00 back: its first $30.00 stays."""
    medicare(w, "2026-03-20", DAY, k=1)
    supplement(w, 1, PAID_ON)
    medicare(w, "2026-04-20", back([excision()]), status="22", k=3)
    medicare(w, "2026-04-20", [excision(15)], k=4)
    entry(w, second_835(w, 2, "2026-05-01", [(S, "11402", 30, 15, [("OA", "23", 15)])], payer=SUP), 1500, on="2026-05-01")


def answered_again(w):
    """It printed the whole claim again and kept all of it back: the first check's payment stays."""
    medicare(w, "2026-03-20", DAY, k=1)
    supplement(w, 1, PAID_ON)
    entry(w, supplement(w, 2, "2026-05-01"), 4200, on="2026-05-01")


def on_two_checks(w):
    """One claim on two checks of one day: each says it paid $42.00 and keeps back what the other one pays."""
    medicare(w, "2026-03-20", DAY, k=1)
    entry(w, supplement(w, 1, PAID_ON), 1200)
    entry(w, supplement(w, 2, PAID_ON), 3000)


def on_two_checks_by_another_name(w):
    """The two checks name the insurer differently, and their entries fit no service: nothing tells which payment is meant, and the claim is paid."""
    medicare(w, "2026-03-20", DAY, k=1)
    entry(w, supplement(w, 1, PAID_ON), 1000)
    entry(w, supplement(w, 2, "2026-04-07", payer="TEST MEDIGAP ADMINISTRATORS"), 3200, on="2026-04-07", payer="TEST MEDIGAP ADMINISTRATORS")


def paid_before_for_the_whole_claim(w):
    """Its first check paid the claim as a whole and named no service; the new one names them and keeps $40.00 back: the first check holds the money."""
    medicare(w, "2026-03-20", DAY, k=1)
    whole_claim(w, 1, PAID_ON, 42, "OA", "23")
    entry(w, supplement(w, 2, "2026-05-01"), 4000, on="2026-05-01")


def an_older_balance(w):
    """An FB recovers a balance carried forward from another check: what this one pays stands."""
    kept(w, reason="FB")


def given_back(w):
    """The entry's money came back on a later check."""
    kept(w)
    takes(w, -4200, on="2026-05-01")


@pytest.mark.parametrize("happened", [the_first_payer_lowered_it, answered_again, on_two_checks, on_two_checks_by_another_name, paid_before_for_the_whole_claim,
                                      an_older_balance, given_back],
                         ids=lambda x: x.__name__.replace("_", " "))
def test_an_entry_that_leaves_every_share_paid_is_no_row(w, happened):
    happened(w)
    w.run(TODAY)
    assert brief(rows(w)) == [], brief(w.items())


def test_what_its_first_check_paid_is_taken_first(w):
    """It paid the claim, then paid it anew and took the first payment back on the new check: the new payment stands."""
    medicare(w, "2026-03-20", DAY, k=1)
    supplement(w, 1, PAID_ON)
    entry(w, supplement(w, 2, "2026-05-01"), 4200, on="2026-05-01")
    w.run(TODAY)
    rows = w.conn.execute("SELECT l.payment_date, SUM(t.taken_cents) FROM ledger_taken t JOIN lines l ON l.line_key = t.line_key GROUP BY 1").fetchall()
    assert [tuple(r) for r in rows] == [(PAID_ON, 4200)], rows


def test_an_entry_can_recover_what_the_insurer_paid_under_its_other_name(w):
    """Medicare raised one service, and the supplement, which prints another name now, answered the whole claim again and kept back what it had paid
    under the old one. Its new check holds the larger payment, and nothing says that the entry is that payment's: nothing is taken from it."""
    medicare(w, "2026-03-20", DAY, k=1)
    supplement(w, 1, PAID_ON, payer="TEST MEDIGAP ADMINISTRATORS")
    medicare(w, "2026-04-20", back(DAY), status="22", k=3)
    medicare(w, "2026-04-20", [excision(36), wart()], k=4)
    entry(w, second_835(w, 2, "2026-05-01", [(S, "11402", 36, 36, []), (S, "17000", 12, 12, [])], payer=SUP), 4200, on="2026-05-01")
    w.run(TODAY)
    took = w.conn.execute("SELECT l.procedure_code, t.taken_cents FROM ledger_taken t JOIN lines l ON l.line_key = t.line_key WHERE l.payment_date = '2026-05-01'").fetchall()
    assert [tuple(r) for r in took] == [], took
    assert brief(rows(w)) == [], brief(w.items())


def test_what_it_paid_as_the_first_insurer_is_taken_first(w):
    """It paid the claim as if it came first. Medicare did, and its next check pays only the share, and keeps back a part of that old payment."""
    second_835(w, 3, "2026-03-10", [(S, "11402", 300, 120, [("CO", "45", 180)]), (S, "17000", 150, 48, [("CO", "45", 102)])], status="1", payer=SUP)
    medicare(w, "2026-03-20", DAY, k=1)
    entry(w, supplement(w, 1, PAID_ON), 10000)
    w.run(TODAY)
    took = w.conn.execute("SELECT l.payment_date, SUM(t.taken_cents) FROM ledger_taken t JOIN lines l ON l.line_key = t.line_key GROUP BY 1").fetchall()
    assert [tuple(r) for r in took] == [("2026-03-10", 10000)], took
    assert brief(rows(w)) == [], brief(w.items())


def test_a_reversal_of_the_claim_explains_the_entry(w):
    """It turned its first payment round on a check too small to hold it, paid the claim anew, and recovered the old balance from that check: an entry
    of a claim whose answers the insurer reverses is never read as its new payment kept back."""
    medicare(w, "2026-03-20", DAY, k=1)
    supplement(w, 1, PAID_ON)
    second_835(w, 2, "2026-04-20", [(S, "11402", -30, -30, []), (S, "17000", -12, -12, [])], status="22", payer=SUP)
    entry(w, supplement(w, 3, "2026-05-01"), 4200, on="2026-05-01")
    w.run(TODAY)
    assert brief(rows(w)) == [], brief(w.items())


# ================================================================== two lesions under one code
AGAIN = (S, "11402", 300, 12, [("OA", "23", 288)])


def two_excisions(w, *, billed=2, second_paid=True, kept_back=1200, share=12, first=12):
    """Medicare paid two excisions of one day on two claims, each with a share. The supplement paid the first one's, then answered the claim of the second as
    a new answer to the same claim: $12.00 paid, and `kept_back` kept on that check. One share is open, and its payment of the other one stands."""
    _tables_837(w.s)
    _send837(w.s, "K0", F.claim_id(8), "2026-03-04", [("11402", "59" if n else "", 1, S) for n in range(billed)], payer="MEDICARE", payer_id="15102")
    medicare(w, "2026-03-20", [excision(first)], k=1)
    second_835(w, 1, PAID_ON, [(S, "11402", first, first, [])], payer=SUP)
    if second_paid:
        medicare(w, "2026-04-20", [excision(share)], k=4)
    tk = second_835(w, 3, "2026-05-01", [AGAIN], payer=SUP)
    if kept_back:
        entry(w, tk, kept_back, on="2026-05-01")


def test_the_share_of_one_lesion_does_not_pay_the_others(w):
    two_excisions(w)
    w.run(TODAY)
    assert brief(rows(w)) == [("TAKEBACK", "11402", "work_now", "bill_patient", 1200)], brief(w.items())


def test_a_lesions_row_asks_for_its_own_share_to_the_cent(w):
    """The second lesion's share is $11.60. The $12.00 the supplement printed for it, and kept back, was the first lesion's."""
    two_excisions(w, share=11.6)
    w.run(TODAY)
    assert brief(rows(w)) == [("TAKEBACK", "11402", "work_now", "bill_patient", 1160)], brief(w.items())


def test_the_page_names_the_payment_of_the_other_lesion(w):
    """Its payment of Apr 5 is for the other excision, so "no other payment is on file" would be wrong, and the share is asked for as a service of its own."""
    two_excisions(w, first=30)
    w.run(TODAY)
    f = rows(w)[0]
    said = page(w, f)["next_step"]
    assert said["action"] == (f"Ask {SUP} to pay the other 11402 of this visit: its remittance of May 1, 2026 says it paid $12.00 for it, but it kept the money back on the "
                              "same check."), said["action"]
    told = words(w, f)
    assert f"{SUP}'s payment of Apr 5, 2026 ($30.00) is for another one" in told and "No other payment" not in told, told
    assert "(its payment of Apr 5, 2026 is for another 11402 of that day)" in f["state_basis"], f["state_basis"]
    assert {"mark_sent", "billed_patient"} <= {b if isinstance(b, str) else b["id"] for b in said["buttons"]}, said["buttons"]


def test_a_later_takeback_of_one_lesions_share_names_the_other_payment_too(w):
    """Paid for both on two checks, and a check of May 20 takes one back."""
    two_excisions(w, kept_back=0)
    takes(w, 1200, on="2026-05-20")
    w.run(TODAY)
    f = rows(w)[0]
    said, told = page(w, f)["next_step"], words(w, f)
    assert said["action"] == f"Ask {SUP} to pay the other 11402 of this visit: it paid $12.00 for it and took the money back on May 20, 2026.", said["action"]
    assert "is for another one" in told and "Send " in told and "post the takeback in EMA" in told, told


@pytest.mark.parametrize("how", [dict(billed=1), dict(second_paid=False), dict(kept_back=0), dict(share=5)],
                         ids=["billed once", "Medicare paid one", "both shares paid", "less is open than was taken"])
def test_nothing_of_a_second_lesion_is_open(w, how):
    two_excisions(w, **how)
    w.run(TODAY)
    assert brief(rows(w)) == [], brief(w.items())
