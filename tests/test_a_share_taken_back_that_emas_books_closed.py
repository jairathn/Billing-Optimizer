"""
A second insurer pays a share, takes it back, and EMA's line for the service shows nothing open all the same (2 Jan 2027).

It does so with nobody having paid: while EMA has not posted the takeback, the payment that went back still stands on its line; and the posting of the
takeback itself takes the share off as "nothing left to pay" (OA-23). Both were read as settled in EMA, so the item was made and closed at once (a
surgery's share, and four more). What settles such a share is the patient's payment, or a write-off a person posted since. Past
the insurer's last day, what EMA's posting took off is counted with the money given up without a decision.

Every row is invented; the remittances and EMA's reports go through the real loaders and the Detector, on the server's store, the compact one and its
image.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3

import pytest

from remitwatch import states as S
from tests import ema_fixtures as F
from tests.test_a_second_insurers_payment_taken_back_in_part import DAY, TODAY, brief, in_ema, page, supplement, taken, takes, took_in_ema, words
from tests.test_detect_second_payer_more import S as S_DAY, SUP, SVC, _env, adj, charge, patient_paid, w  # noqa: F401
from tests.test_the_second_payer_has_only_the_old_answer import medicare
from tests.test_words_second_payers import second_835

D = dt.date
P = F.PAYERS
LINK = F.link_no(8)
TAKEN = D(2026, 5, 20)          # the day EMA posts the check that took the money
WHOLE, PART = 3000, 2700        # the excision's share, $30.00, and a part of it


def an_ar(*more, as_of=D(2026, 7, 8)):
    """EMA's A/R of that day, which holds another patient's claim, and nothing for this one but what is given."""
    return [F.ar_row(claim=F.claim_id(40), link=F.link_no(40), svc=D(2026, 6, 1), patient=3, aging=as_of, current=50.0), *more]


def off(cents, code="OA-23", on=TAKEN, cpt="11402", link=LINK, patient=2, svc=SVC, contractual=True, **kw):
    """EMA takes money off a line, with no check beside it."""
    return adj(link, code, cents / 100, cpt=cpt, svc=svc, posted=on, contractual=contractual, payer=SUP, patient=patient, secondary=SUP, primary=P["medicare"], **kw)


def on_account(dollars):
    """The A/R's row of the patient's own account for the excision."""
    return F.ar_row(party="Patient", current=dollars, svc=SVC, cpt="11402", patient=2, aging=D(2026, 7, 8))


def paid_and_taken(w, cents, *posted, ar=(), ends=D(2026, 7, 8), today=TODAY):
    """Medicare pays the day and leaves its shares, the supplement pays them and takes `cents` back on May 1; EMA's books as `posted` says."""
    medicare(w, "2026-03-20", DAY, k=1)
    supplement(w, 1, "2026-04-05")
    takes(w, cents)
    w.load(in_ema(*posted, ends=ends), ar_rows=an_ar(*ar))
    w.run(today)
    got = taken(w)
    assert len(got) == 1, brief(w.items())
    return got[0]


def said(f):
    return f["work_state"], f["state_rule"], f["shortfall_cents"]


def proof(w, f, today=TODAY):
    """The rows the item's state rests on, in words."""
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    try:
        return [r.get("text") or "" for r in S.state_of(w.conn, f, today=today)["evidence"]]
    finally:
        w.conn.row_factory = was


# ============================================================ what the patient paid comes off their bill
def by_patient(cents, cpt="11402"):
    return patient_paid(8, cents, cpt=cpt, posted=D(2026, 4, 20))


@pytest.mark.parametrize("posted", [True, False], ids=["posted", "not posted"])
@pytest.mark.parametrize("cents, left", [(WHOLE, "$20.00"), (PART, "$17.00")], ids=["whole", "part"])
def test_a_patient_who_paid_a_part_is_billed_the_rest(w, cents, left, posted):
    """They had paid $10.00 at the desk before the supplement paid: the page asked for the whole share once more."""
    f = paid_and_taken(w, cents, *(took_in_ema(("11402", -cents / 100)) if posted else ()), by_patient(1000))
    told, owed = words(w, f), f"${cents / 100:.2f}"
    assert said(f) == ("work_now", "bill_patient", cents), f["state_basis"]
    assert f"bill the patient {'the ' if cents == WHOLE else ''}{left}{' left' if cents == WHOLE else ''} (EMA shows $10.00 of the {owed} paid by the patient)" in told, told
    assert f"put {left} on the patient's next statement (EMA shows $10.00 of the {owed} paid by the patient)" in told and f"put {owed}" not in told, told


@pytest.mark.parametrize("cents", [WHOLE, PART])
def test_a_patient_who_paid_it_all_gets_no_bill(w, cents):
    """EMA has not posted the takeback, so its line holds the supplement's money beside the patient's: that credit is no refund."""
    f = paid_and_taken(w, cents, by_patient(cents))
    told, step = words(w, f), page(w, f)["next_step"]
    assert said(f) == ("work_now", "bill_patient", cents) and f["state_basis"].endswith(": the patient has paid it, so send no bill"), (said(f), f["state_basis"])
    assert step["action"] == (f"Send the patient no bill: EMA shows that they have paid the ${cents / 100:.2f} TEST MEDIGAP LIFE took back on May 1, 2026. "
                              "Post the takeback in EMA."), step["action"]
    assert "refund none of it" in told and "next statement" not in told and "bill the patient" not in told, told
    assert "mark_done" in {b if isinstance(b, str) else b["id"] for b in step["buttons"]}, step["buttons"]


def test_what_the_patient_paid_is_not_called_unpaid(w):
    """EMA's posting took $10.00 off and the patient paid $20.00: its line shows nothing open, and that is not because EMA wrote the share off."""
    f = paid_and_taken(w, WHOLE, *took_in_ema(("11402", -30)), off(1000), by_patient(2000))
    assert said(f) == ("work_now", "bill_patient", WHOLE), f["state_basis"]
    assert "put $10.00 on the patient's next statement" in words(w, f) and "shows nothing open only because" not in words(w, f), words(w, f)


def test_nothing_is_to_post_once_ema_shows_the_takeback(w):
    """The patient has paid and EMA holds the takeback. Its line has $10.00 open for a reason of its own, so nothing closed the item."""
    f = paid_and_taken(w, WHOLE, *took_in_ema(("11402", -30)), off(-1000, "CO-45", on=D(2026, 3, 24)), by_patient(WHOLE))
    told, step = words(w, f), page(w, f)["next_step"]
    assert said(f) == ("work_now", "bill_patient", WHOLE), f["state_basis"]
    assert step["action"] == "Send the patient no bill: EMA shows that they have paid the $30.00 TEST MEDIGAP LIFE took back on May 1, 2026.", step["action"]
    assert "EMA already shows the takeback (posted May 20, 2026)" in told and "refund none of it" not in told, told


def test_after_the_window_the_rest_is_billed(w):
    f = paid_and_taken(w, WHOLE, *took_in_ema(("11402", -30)), by_patient(1000), ends=D(2026, 7, 8), today="2027-06-01")
    assert page(w, f, "2027-06-01")["next_step"]["action"].startswith("Bill the patient $20.00 (EMA shows $10.00 of the $30.00 paid by the patient): "), words(w, f, "2027-06-01")


def test_their_own_deductible_is_no_part_of_the_share(w):
    """Medicare left $20.00 of deductible and $30.00 of coinsurance. The supplement paid the $30.00 and left the rest to the patient, who paid it."""
    medicare(w, "2026-03-20", [(S_DAY, "11402", 300, 120, [("CO", "45", 130), ("PR", "1", 20), ("PR", "2", 30)], {"allowed_cents": 17000})], k=1)
    second_835(w, 1, "2026-04-05", [(S_DAY, "11402", 50, 30, [("PR", "1", 20)])], payer=SUP)
    takes(w, WHOLE)
    w.load(in_ema(*took_in_ema(("11402", -30)), by_patient(2000)), ar_rows=an_ar())
    w.run(TODAY)
    (f,) = taken(w)
    assert "put $30.00 on the patient's next statement and press Billed the patient" in words(w, f) and "paid by the patient" not in words(w, f), words(w, f)


def test_what_its_newest_answer_left_to_them_is_no_part_of_the_share(w):
    """The supplement paid $25.00 of the $30.00 and put $5.00 on the patient, who paid it. It took $20.00 back: all of that is still to bill."""
    medicare(w, "2026-03-20", DAY, k=1)
    second_835(w, 1, "2026-04-05", [(S_DAY, "11402", 30, 25, [("PR", "3", 5)]), (S_DAY, "17000", 12, 12, [])], payer=SUP)
    takes(w, 2000)
    w.load(in_ema(by_patient(500)), ar_rows=an_ar())
    w.run(TODAY)
    (f,) = taken(w)
    assert said(f) == ("work_now", "bill_patient", 2000), f["state_basis"]
    assert "put $20.00 on the patient's next statement and press Billed the patient" in words(w, f) and "paid by the patient" not in words(w, f), words(w, f)


# ============================================================ nobody paid it: it is work
@pytest.mark.parametrize("cents", [WHOLE, PART])
def test_a_takeback_ema_has_not_posted_is_not_settled_by_its_closed_line(w, cents):
    """EMA still counts the $30.00 that went back: its line is closed, and its A/R of Jul 8 holds nothing for the service."""
    f = paid_and_taken(w, cents)
    assert said(f) == ("work_now", "bill_patient", cents), f["state_basis"]
    told = words(w, f)
    assert "post the takeback in EMA" in told, told
    assert "shows nothing open only because" not in told, told


@pytest.mark.parametrize("cents", [WHOLE, PART])
def test_a_share_emas_posting_took_off_with_the_takeback_is_work(w, cents):
    """EMA posts the check on May 20: the $30.00 goes back, and it takes the same off as OA-23 that day. Nobody paid, nobody decided."""
    f = paid_and_taken(w, cents, *took_in_ema(("11402", -cents / 100)), off(cents))
    assert said(f) == ("work_now", "bill_patient", cents), f["state_basis"]
    told, money = words(w, f), f"${cents / 100:.2f}"
    assert (f"EMA already shows the takeback (posted May 20, 2026), and its line shows nothing open only because EMA took off {money} as OA-23: nobody paid it."
            in told), told
    assert f"EMA took {money} off on May 20, 2026 (OA-23), with no person's decision on file: nobody paid it" in proof(w, f), proof(w, f)


def test_a_write_off_posted_on_many_patients_lines_that_day_is_nobodys_decision(w):
    """EMA takes the share off three weeks later, in a posting of the same reason on ten other patients' lines."""
    day = D(2026, 6, 10)
    others = []
    for n in range(20, 30):
        kk = dict(patient=f"CASE{n}, TEST", dob=D(1950, 1, n), svc=D(2026, 6, 1), cpt="99212", primary=P["medicare"])
        others += [charge(F.link_no(n), amount=40, posted=D(2026, 6, 2), **kk), adj(F.link_no(n), "OA-23", 40, posted=day, contractual=True, payer=P["medicare"], **kk)]
    f = paid_and_taken(w, WHOLE, *took_in_ema(("11402", -30)), off(3000, on=day), *others)
    assert said(f) == ("work_now", "bill_patient", WHOLE), f["state_basis"]
    assert "took off $30.00 as OA-23 on Jun 10, 2026: nobody paid it" in words(w, f)


def test_a_part_a_person_wrote_off_leaves_the_rest_work(w):
    """EMA's posting takes $20.00 of the $30.00 off with the takeback, a person the other $10.00 on a later day: most of it is nobody's decision."""
    f = paid_and_taken(w, WHOLE, *took_in_ema(("11402", -30)), off(2000), off(1000, "CO-45", on=D(2026, 6, 10), contractual=False))
    assert said(f) == ("work_now", "bill_patient", WHOLE), f["state_basis"]


# ============================================================ somebody paid it, or decided
@pytest.mark.parametrize("cents", [WHOLE, PART])
def test_a_write_off_a_person_posted_since_is_their_decision(w, cents):
    f = paid_and_taken(w, cents, *took_in_ema(("11402", -cents / 100)), off(cents, on=D(2026, 6, 10)))
    assert said(f)[:2] == ("done", "patient_share_written_off"), f["state_basis"]
    assert "on Jun 10, 2026 (OA-23" in f["state_basis"], f["state_basis"]


def test_a_share_taken_off_the_patients_balance_is_a_persons_decision(w):
    f = paid_and_taken(w, WHOLE, *took_in_ema(("11402", -30)), F.production_row(link=None, cpt="11402", pat_adj=30.0, patient=2, svc=SVC,
                                                                              posted=D(2026, 6, 10), payer="Patient"))
    assert said(f)[:2] == ("done", "patient_share_written_off"), f["state_basis"]


@pytest.mark.parametrize("cents", [WHOLE, PART])
def test_a_share_the_patient_paid_since_is_settled(w, cents):
    f = paid_and_taken(w, cents, *took_in_ema(("11402", -cents / 100)), patient_paid(8, cents, cpt="11402", posted=D(2026, 6, 10)))
    assert said(f)[:2] == ("done", "patient_paid"), f["state_basis"]
    assert f"EMA shows ${cents / 100:.2f} paid by them for this share" in f["state_basis"], f["state_basis"]


def test_what_the_patient_paid_of_another_share_settles_nothing(w):
    """Of the $30.00 share the patient had paid $9.00 (the insurer's own answer left it to them) when it took back its $21.00."""
    medicare(w, "2026-03-20", DAY, k=1)
    supplement(w, 1, "2026-04-05", excision=21)
    takes(w, 2100)
    rows = [r for r in in_ema(*took_in_ema(("11402", -21)), off(2100), patient_paid(8, 900, cpt="11402", posted=D(2026, 4, 20)))]
    w.load(rows, ar_rows=an_ar())
    w.run(TODAY)
    got = taken(w)
    assert [said(f) for f in got] == [("work_now", "bill_patient", 2100)], brief(w.items())


@pytest.mark.parametrize("posted", [True, False])
def test_a_balance_on_the_patients_own_account_is_billed(w, posted):
    """EMA's A/R holds the $30.00 on the patient's account: its statements collect it, whether or not the takeback is posted."""
    f = paid_and_taken(w, WHOLE, *(took_in_ema(("11402", -30)) if posted else ()), ar=[on_account(30.0)])
    assert said(f)[:2] == ("done", "patient_billed_in_ema"), f["state_basis"]


def test_a_smaller_balance_on_the_patients_account_is_not_this_bill(w):
    """The patient's account holds $4.00 for the service: that is not the $30.00 the insurer took back."""
    f = paid_and_taken(w, WHOLE, *took_in_ema(("11402", -30)), off(2600), ar=[on_account(4.0)])
    assert said(f) == ("work_now", "bill_patient", WHOLE), f["state_basis"]


# ============================================================ past the insurer's last day
LATER = "2027-06-30"


def late_files(w, *posted, cents=WHOLE):
    """The same, seen a year and more after the takeback: nothing can be disputed any more."""
    return paid_and_taken(w, cents, *posted, today=LATER)


def test_past_its_last_day_what_emas_posting_took_off_is_given_up_without_a_decision(w):
    f = late_files(w, *took_in_ema(("11402", -30)), off(3000))
    assert said(f) == ("done", "share_written_off_in_ema", WHOLE), f["state_basis"]
    assert "nobody decided it" in f["state_basis"], f["state_basis"]


def test_past_its_last_day_a_takeback_ema_never_posted_is_still_the_patients_share(w):
    f = late_files(w)
    assert said(f) == ("work_now", "bill_patient", WHOLE), f["state_basis"]
    assert "the window to dispute the takeback closed on" in f["state_basis"], f["state_basis"]


def test_the_weekly_figures_keep_the_money_given_up(w):
    """The item's own size is what was given up (states.SIZED_DONE_RULES), and its proof is the posting's day."""
    f = late_files(w, *took_in_ema(("11402", -30)), off(3000))
    assert json.loads(f["evidence"]).get("taken_back", {}).get("cents") == WHOLE
    assert any("Written off in EMA on May 20, 2026: $30.00 (OA-23), the day a remittance was posted on this line" in x for x in proof(w, f, LATER)), proof(w, f, LATER)
