"""
A second insurer pays the shares Medicare left on a claim, then takes part of that money back on a later check, for no new answer (2 Jan 2027).

Its payment still stands for the rest, so nothing else shows that a share is open again: the remittance names the claim and an amount, no service, and
EMA's posting rule closes the line as "nothing left". The first real one: a supplement took back both of a day's surgery shares, paid the visit's
deductible instead, and sent the net as one entry. No list and no check named it. What the take leaves unpaid of the share is a takeback item now, worked as
a share taken back in full is: ask why, then bill the patient or dispute it. Most such takes leave nothing open: the insurer paid the share
again, or Medicare had lowered it, on this service or on another one of the claim.

Every row is invented; the remittances and EMA's reports go through the real loaders and the Detector, on the server's store, the compact one and its
image.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3

import pytest

from remitwatch import answer_letters, appeals, ask_money, insights, story
from remitwatch.detect import TAKEN_IN_PART_META
from tests import ema_fixtures as F
from tests.test_detect_second_payer_more import S, SUP, SVC, _env, adj, charge, late, pay, remit, w  # noqa: F401
from tests.test_the_second_payer_has_only_the_old_answer import back, medicare
from tests.test_words_second_payers import second_835

D = dt.date
TODAY = "2026-07-10"
P = F.PAYERS


def excision(share=30):
    return (S, "11402", 300, share * 4, [("CO", "45", 300 - share * 5), ("PR", "2", share)], {"allowed_cents": share * 500})


def wart(share=12):
    return (S, "17000", 120, share * 4, [("CO", "45", 120 - share * 5), ("PR", "2", share)], {"allowed_cents": share * 500})


VISIT = (S, "99213", 150, 0, [("CO", "45", 130), ("PR", "1", 20)], {"allowed_cents": 2000})
DAY = [excision(), wart(), VISIT]


def supplement(w, k, on, **shares):
    """The supplement's answer: each share paid, and the visit's deductible the patient's (`visit`: what it pays of it)."""
    lines = [(S, code, share, paid, [] if paid == share else [("PR", "1", share - paid)]) for code, share, paid in
             (("11402", 30, shares.get("excision", 30)), ("17000", 12, shares.get("wart", 12)), ("99213", 20, shares.get("visit", 0)))]
    return second_835(w, k, on, [x for x in lines if f"n{x[1]}" not in shares], payer=shares.get("payer", SUP))


def takes(w, cents, on="2026-05-01", k=9, reason="WO", payer=SUP):
    """A later check of the supplement's for another patient, which names our claim: it kept `cents` of what it had paid (below zero: gave it back)."""
    tk = remit(w.s, trace=F.check_no(700 + k), paid_on=on, payer=payer, claims=[
        {"pcn": F.claim_id(50 + k), "last": "OTHER", "first": "ECHO", "lines": [("2026-03-05", "99212", 90, 30, [("CO", "45", 60)])]}])
    w.conn.execute("INSERT INTO plb (transaction_key, payer_name, payment_date, reason_code, reference, amount_cents) VALUES (?, ?, ?, ?, ?, ?)",
                   (tk, payer, on, reason, F.claim_id(8), cents))
    w.conn.commit()


def paid_then_taken(w, cents=2700):
    medicare(w, "2026-03-20", DAY, k=1)
    supplement(w, 1, "2026-04-05")
    takes(w, cents)


def taken(w):
    return w.items("signal = 'TAKEBACK' AND COALESCE(stale, 0) = 0")


def brief(rows):
    return [(f["signal"], f["procedure_code"], f["work_state"], f["state_rule"], f["shortfall_cents"]) for f in rows]


def page(w, f, today=TODAY):
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    try:
        return story.explain(w.conn, f["finding_id"], today=today)
    finally:
        w.conn.row_factory = was


def words(w, f, today=TODAY):
    out = page(w, f, today)
    return " ".join([out["verdict"]["sentence"], out["next_step"]["action"], *(out["next_step"].get("steps") or [])])


# ============================================================ what the take leaves open is a row
def test_what_it_took_back_of_the_shares_is_a_row(w):
    """It paid $30.00 and $12.00 of Medicare's shares, and took $27.00 back on a check that names the claim alone: $3.00 of the excision's $30.00 is left."""
    paid_then_taken(w)
    w.run(TODAY)
    got = taken(w)
    assert brief(got) == [("TAKEBACK", "11402", "work_now", "bill_patient", 2700)], (brief(w.items()), w.wiring())
    ev = json.loads(got[0]["evidence"])
    assert (ev["taken_part"], ev["second_payer"], ev["paid_cents"], ev["taken_cents"], ev["left_cents"], ev["share_cents"]) == (True, True, 3000, 2700, 300, 3000), ev


def test_what_it_took_back_in_two_checks_is_one_row(w):
    paid_then_taken(w, 1500)
    takes(w, 1000, on="2026-05-20", k=10)
    w.run(TODAY)
    got = taken(w)
    assert brief(got) == [("TAKEBACK", "11402", "work_now", "bill_patient", 2500)], brief(w.items())
    ev = json.loads(got[0]["evidence"])
    assert (ev["taken_cents"], ev["left_cents"], ev["taken_on"]) == (2500, 500, "2026-05-20"), ev


def test_two_insurers_that_each_took_a_part_back_leave_one_share(w):
    """Two supplements paid the same $30.00, and each took a part of its payment back: $10.00 and $5.00 are left, and the $15.00 is asked for once."""
    medicare(w, "2026-03-20", [excision()], k=1)
    for k, on, payer in ((1, "2026-04-05", SUP), (2, "2026-04-07", "TEST MEDIGAP ADMINISTRATORS")):
        second_835(w, k, on, [(S, "11402", 30, 30, [])], payer=payer)
        takes(w, 2000 if k == 1 else 2500, k=8 + k, payer=payer)
    w.run(TODAY)
    assert brief(taken(w)) == [("TAKEBACK", "11402", "work_now", "bill_patient", 1500)], brief(w.items())


def test_the_first_payers_newest_answer_says_the_share(w):
    """Medicare answered the claim again and undid nothing: its newest answer leaves $15.00 of the excision, and the supplement still holds $10.00."""
    medicare(w, "2026-03-20", [excision()], k=1)
    second_835(w, 1, "2026-04-05", [(S, "11402", 30, 30, [])], payer=SUP)
    medicare(w, "2026-04-20", [excision(15)], k=4)
    takes(w, 2000)
    w.run(TODAY)
    assert brief(taken(w)) == [("TAKEBACK", "11402", "work_now", "bill_patient", 500)], brief(w.items())


def test_it_pays_second_by_the_reason_alone(w):
    """It answered as if it came first (claim status 1), and says with OA-23 that Medicare had answered before it."""
    medicare(w, "2026-03-20", DAY, k=1)
    second_835(w, 1, "2026-04-05", [(S, "11402", 300, 30, [("OA", "23", 270)]), (S, "17000", 120, 12, [("OA", "23", 108)])], status="1", payer=SUP)
    takes(w, 2700)
    w.run(TODAY)
    assert brief(taken(w)) == [("TAKEBACK", "11402", "work_now", "bill_patient", 2700)], brief(w.items())


def test_what_its_own_answer_puts_on_the_patient_is_not_asked_for(w):
    """It paid $25.00 of the excision's $30.00 and left $5.00 to the patient: after the take $28.00 is open, of which it owes $23.00."""
    medicare(w, "2026-03-20", DAY, k=1)
    supplement(w, 1, "2026-04-05", excision=25)
    takes(w, 2300)
    w.run(TODAY)
    got = taken(w)
    assert brief(got) == [("TAKEBACK", "11402", "work_now", "bill_patient", 2300)], brief(w.items())
    ev = json.loads(got[0]["evidence"])
    assert (ev["left_cents"], ev["share_cents"], ev["patient_share_cents"]) == (200, 3000, 500), ev
    assert "$5.00 of it is the patient's by its own answer" in words(w, got[0])


# ============================================================ most takes leave nothing open
def lowered(w, *lines):
    """Medicare takes its answer back and gives the day anew, with these lines instead."""
    medicare(w, "2026-04-20", back(DAY), status="22", k=2)
    medicare(w, "2026-04-20", list(lines), k=3)


def numbered(w, tk, number):
    """The remittance's claim under the insurer's own number."""
    w.conn.execute("UPDATE claims SET payer_claim_control_number = ? WHERE transaction_key = ?", (number, tk))
    w.conn.commit()


@pytest.mark.parametrize("prints_its_number", [True, False])
def test_a_share_lowered_on_one_of_two_claims_is_no_cut_of_the_other(w, prints_its_number):
    """Medicare answered the day on two claims, and so did the supplement: $24.00 for the wart, $60.00 for the excision. Medicare then lowered
    the wart, and the supplement answered its claim again with $14.00 and kept $10.00 on that check, under that claim's number. Every share is
    paid. Without the number the entry fits either claim, and the larger payment is asked about."""
    big, was, now = excision(60), wart(24), wart(14)
    medicare(w, "2026-03-20", [was], k=1)
    medicare(w, "2026-03-22", [big], k=2)
    numbered(w, second_835(w, 1, "2026-04-05", [(S, "17000", 24, 24, [])], payer=SUP), "SUPPLEMENT0001")
    numbered(w, second_835(w, 2, "2026-04-07", [(S, "11402", 60, 60, [])], payer=SUP), "SUPPLEMENT0002")
    medicare(w, "2026-04-20", back([was]), status="22", k=3)
    medicare(w, "2026-04-20", [now], k=4)
    tk = second_835(w, 3, "2026-05-01", [(S, "17000", 24, 14, [("OA", "23", 10)])], payer=SUP)
    numbered(w, tk, "SUPPLEMENT0001")
    w.conn.execute("INSERT INTO plb (transaction_key, payer_name, payment_date, reason_code, reference, amount_cents) VALUES (?, ?, '2026-05-01', 'WO', ?, 1000)",
                   (tk, SUP, "SUPPLEMENT0001" if prints_its_number else F.claim_id(8)))
    w.conn.commit()
    w.run(TODAY)
    assert brief(taken(w)) == ([] if prints_its_number else [("TAKEBACK", "11402", "work_now", "bill_patient", 1000)]), brief(w.items())


def refuses(w, k, on, *reason, payer=SUP):
    """The supplement answers the excision again and pays nothing."""
    second_835(w, k, on, [(S, "11402", 30, 0, [(*reason, 30)])], payer=payer)


def this_service_lowered(w):
    paid_then_taken(w, 1500)
    lowered(w, excision(15), wart(), VISIT)


def another_service_lowered(w):
    paid_then_taken(w, 600)
    lowered(w, excision(), wart(6), VISIT)


def paid_again(w):
    paid_then_taken(w)
    supplement(w, 2, "2026-05-12", n17000=1, n99213=1)


def nothing_left(w):
    paid_then_taken(w)
    refuses(w, 2, "2026-05-12", "OA", "23")


def whole_claim(w, k, on, paid=0, *reason, status="2", payer=SUP):
    """Its answer to the claim as a whole, which names no service: what it paid and why it cut the rest stand on the claim alone."""
    second_835(w, k, on, [(S, "11402", 62, paid, [(*reason, 62 - paid)] if reason else [])], status=status, payer=payer)
    ck, lk = w.conn.execute("SELECT c.claim_key, l.line_key FROM claims c JOIN lines l USING (claim_key) JOIN transactions t ON t.transaction_key = c.transaction_key "
                            "WHERE t.trace_number = ?", (F.check_no(700 + k),)).fetchone()
    w.conn.execute("UPDATE adjustments SET line_key = NULL, level = 'claim' WHERE line_key = ?", (lk,))
    w.conn.execute("DELETE FROM lines WHERE line_key = ?", (lk,))
    w.conn.execute("UPDATE claims SET statement_from = ?, statement_to = ? WHERE claim_key = ?", (S, S, ck))
    w.conn.commit()


def paid_again_for_the_whole_claim(w):
    paid_then_taken(w)
    whole_claim(w, 2, "2026-05-01", 42, "PR", "1")


def nothing_left_for_the_whole_claim(w):
    paid_then_taken(w)
    whole_claim(w, 2, "2026-05-12", 0, "OA", "23")


def paid_twice_for_the_whole_claim(w):
    """It had paid the claim a second time, for no service by name: what it took back was that money."""
    medicare(w, "2026-03-20", DAY, k=1)
    supplement(w, 1, "2026-04-05")
    whole_claim(w, 2, "2026-04-12", 42, "PR", "1")
    takes(w, 2700)


def the_first_refused_since(w):
    paid_then_taken(w)
    lowered(w, (S, "11402", 300, 0, [("CO", "50", 300)]), wart(), VISIT)


def a_dollar(w):
    paid_then_taken(w, 100)


def no_first_answer(w):
    supplement(w, 1, "2026-04-05")
    takes(w, 2700)


def medicaid(w):
    medicare(w, "2026-03-20", DAY, k=1)
    supplement(w, 1, "2026-04-05", payer="KENTUCKY MEDICAID")
    takes(w, 2700, payer="KENTUCKY MEDICAID")


@pytest.mark.parametrize("happened,why,cents", [
    (this_service_lowered, "share_paid", 1500), (another_service_lowered, "share_paid", 600), (paid_again, "share_paid", 2700),
    (nothing_left, "share_paid", 2700), (the_first_refused_since, "share_paid", 2700), (a_dollar, "share_paid", 100),
    (paid_again_for_the_whole_claim, "share_paid", 2700), (nothing_left_for_the_whole_claim, "share_paid", 2700),
    (paid_twice_for_the_whole_claim, "share_paid", 2700),
    (no_first_answer, "share_unknown", 2700), (medicaid, "second_payer", 2700)], ids=lambda x: getattr(x, "__name__", None))
def test_a_take_that_leaves_nothing_it_owes_is_no_row(w, happened, why, cents):
    """The Data tab counts the money and says why it is on no list."""
    happened(w)
    w.run(TODAY)
    assert taken(w) == [], brief(taken(w))
    got = json.loads(w.conn.execute("SELECT value FROM meta WHERE key = ?", (TAKEN_IN_PART_META,)).fetchone()[0])
    assert got["why"] == {why: [1, cents]} and why in insights.TAKEN_IN_PART_WHY, got


def test_its_refusal_since_is_the_row(w):
    """It took $27.00 back, then refused the service for missing information: the refusal is the work, and the money is listed once."""
    paid_then_taken(w)
    refuses(w, 2, "2026-05-12", "CO", "16")
    w.run(TODAY)
    got = w.items("work_state IN ('work_now', 'waiting') AND COALESCE(stale, 0) = 0")
    assert [(f["signal"], f["procedure_code"], f["shortfall_cents"]) for f in got] == [("DENIED_MISSING_INFO", "11402", 2700)], brief(w.items())


def test_an_answer_to_the_whole_claim_that_was_undone_leaves_it_open(w):
    """It paid the claim a second time and reversed that itself: the $27.00 of the later check came out of the shares."""
    medicare(w, "2026-03-20", DAY, k=1)
    supplement(w, 1, "2026-04-05")
    whole_claim(w, 2, "2026-04-12", 40, "PR", "1")
    whole_claim(w, 3, "2026-04-20", -40, status="22")
    takes(w, 2700)
    w.run(TODAY)
    assert brief(taken(w)) == [("TAKEBACK", "11402", "work_now", "bill_patient", 2700)], (brief(w.items()), w.wiring())


def test_a_payment_of_the_whole_claim_and_its_reversal_leave_the_shares_as_they_were(w):
    """Both name no service: the reversal undoes the payment like it, never the money the shares were paid with."""
    medicare(w, "2026-03-20", DAY, k=1)
    supplement(w, 1, "2026-04-05")
    whole_claim(w, 2, "2026-04-12", 40, "PR", "1")
    whole_claim(w, 3, "2026-04-20", -40, status="22")
    w.run(TODAY)
    assert taken(w) == [], brief(taken(w))


def test_an_answer_to_another_days_claim_is_not_its_word(w):
    """The whole-claim answer is about the statement days it names."""
    paid_then_taken(w)
    whole_claim(w, 2, "2026-05-12", 0, "OA", "23")
    w.conn.execute("UPDATE claims SET statement_from = '2026-02-02', statement_to = '2026-02-02' WHERE statement_from = ? AND claim_key NOT IN (SELECT claim_key FROM lines)", (S,))
    w.conn.commit()
    w.run(TODAY)
    assert brief(taken(w)) == [("TAKEBACK", "11402", "work_now", "bill_patient", 2700)], (brief(w.items()), w.wiring())


# ============================================================ once it is listed
def listed_first(w):
    paid_then_taken(w)
    w.run(TODAY)
    got = taken(w)
    assert brief(got) == [("TAKEBACK", "11402", "work_now", "bill_patient", 2700)], brief(w.items())
    return got[0]["finding_id"]


def the_row(w, fid):
    return w.items("finding_id = ?", fid)[0]


def test_a_second_run_changes_nothing(w):
    fid = listed_first(w)
    was = {k: v for k, v in the_row(w, fid).items() if k not in ("run_id", "last_seen_run", "updated_at", "last_seen")}
    w.run(TODAY)
    now = the_row(w, fid)
    assert {k: now[k] for k in was} == was, {k: (was[k], now[k]) for k in was if now[k] != was[k]}


@pytest.mark.parametrize("how,cents", [("paid again", 2700), ("given back", 2700)])
def test_the_money_that_comes_back_closes_it_as_recovered(w, how, cents):
    fid = listed_first(w)
    if how == "paid again":
        second_835(w, 2, "2026-06-20", [(S, "11402", 30, 27, [("PR", "1", 3)])], payer=SUP)
    else:
        takes(w, -2700, on="2026-06-20", k=11)
    w.run(TODAY)
    f = the_row(w, fid)
    assert (f["status"], f["work_state"], f["recovered_cents"]) == ("resolved", "done", cents), {k: f[k] for k in ("status", "work_state", "state_rule", "recovered_cents")}


def test_a_part_that_comes_back_leaves_the_rest(w):
    fid = listed_first(w)
    takes(w, -1700, on="2026-06-20", k=11)
    w.run(TODAY)
    f = the_row(w, fid)
    assert (f["work_state"], f["shortfall_cents"]) == ("work_now", 1000), brief(w.items())


def test_it_leaves_once_the_supplement_says_nothing_is_left(w):
    """Its new answer is its word on the share: the takeback is no work any more, and nothing is counted as won."""
    fid = listed_first(w)
    refuses(w, 2, "2026-06-20", "OA", "23")
    w.run(TODAY)
    assert w.items("finding_id = ?", fid) == [] and taken(w) == [], brief(w.items())


# ============================================================ what its page says
def in_ema(*more, ends=D(2026, 7, 8)):
    """EMA's claim of the day: the three charges, Medicare's payments and the supplement's shares, as EMA posted them."""
    kk = dict(patient=2, secondary=SUP, primary=P["medicare"])
    link, on, sup = F.link_no(8), D(2026, 3, 24), D(2026, 4, 8)
    rows = [charge(link, cpt=c, amount=n, svc=SVC, **kk) for c, n in (("11402", 300), ("17000", 120), ("99213", 150))]
    for c, paid, off in (("11402", 120, 150), ("17000", 48, 60), ("99213", 0, 130)):
        rows += [pay(link, F.check_no(209), paid, cpt=c, svc=SVC, posted=on, payer=P["medicare"], **kk),
                 adj(link, "CO-45", off, cpt=c, svc=SVC, posted=on, contractual=True, payer=P["medicare"], **kk)]
    rows += [pay(link, F.check_no(701), n, cpt=c, svc=SVC, posted=sup, payer=SUP, **kk) for c, n in (("11402", 30), ("17000", 12), ("99213", 0))]
    return rows + list(more) + [late(ends)]


def took_in_ema(*by, on=D(2026, 5, 20)):
    """EMA's posting of the check that took the money, service by service."""
    return [pay(F.link_no(8), F.check_no(709), n, cpt=c, svc=SVC, posted=on, payer=SUP, patient=2, secondary=SUP, primary=P["medicare"]) for c, n in by]


def test_the_page_says_what_was_taken_and_what_is_open(w):
    paid_then_taken(w)
    w.load(in_ema())
    w.run(TODAY)
    f = taken(w)[0]
    said = words(w, f)
    for part in ("paid $30.00 as second payer on Apr 5, 2026 and took back $27.00 of it on May 1, 2026, which leaves $3.00 of the $30.00 Medicare",
                 "why it took back $27.00 of the $30.00 it had paid as second payer", "if it is right, bill the patient $27.00",
                 "left $30.00 to the patient, and $3.00 of that is paid", "the claim has 2 paid services", "read in the letter which service the payer cut",
                 "put $27.00 on the patient's next statement", "EMA shows no takeback on this line: post the takeback in EMA"):
        assert part in said, (part, said)
    assert said.count("post the takeback in EMA") == 1, said
    for part in ("its coverage had ended", "then took it back", "usually allows"):
        assert part not in said, (part, said)
    assert f["title"] == ("11402: TEST MEDIGAP LIFE paid $30.00 as second payer, then took $27.00 of it back on 2026-05-01: find out why, then "
                          "bill the patient, or dispute the takeback"), f["title"]


def test_the_page_names_the_services_as_modmed_posted_them(w):
    """ModMed's posting of that check is the only record of the services: both shares went back, and $15.00 of the visit's deductible was paid."""
    paid_then_taken(w)
    w.load(in_ema(*took_in_ema(("11402", -30), ("17000", -12), ("99213", 15))))
    w.run(TODAY)
    said = words(w, taken(w)[0])
    assert "EMA posted it on May 20, 2026 as $30.00 off 11402 and $12.00 off 17000, and $15.00 on 99213." in said, said
    assert "read in the letter which service" not in said and "EMA already shows the takeback (posted May 20, 2026)" in said, said


def test_a_takeback_ema_posted_on_two_services_is_posted(w):
    """RemitWatch counts the $27.00 on the excision. EMA's posting of that check has $15.00 of it there and $12.00 on the wart: nothing is left to post."""
    paid_then_taken(w)
    w.load(in_ema(*took_in_ema(("11402", -15), ("17000", -12))))
    w.run(TODAY)
    said = words(w, taken(w)[0])
    assert "EMA already shows the takeback (posted May 20, 2026)" in said and "post the takeback in EMA" not in said, said


def test_the_page_after_the_window_to_dispute_it(w):
    """A year after the takeback nobody can dispute it any more, but the share is still the patient's to pay."""
    paid_then_taken(w)
    w.load(in_ema())
    w.run("2027-06-01")
    f = taken(w)[0]
    assert (f["work_state"], f["state_rule"], f["shortfall_cents"]) == ("work_now", "bill_patient", 2700), brief([f])
    said = words(w, f, "2027-06-01")
    assert "Bill the patient $27.00: " in said and "took back $27.00 of the $30.00 it had paid as second payer" in said and "dispute it with" not in said, said


# ============================================================ the letter and the card
def packet(w, f):
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    try:
        d = {"finding": {**f, "evidence": json.loads(f["evidence"])}, "remit": {}, "claim": {}, "lines": []}
        d.update(answer_letters.facts(w.conn, d["finding"], TODAY))
        return appeals.build_packet(d)
    finally:
        w.conn.row_factory = was


def test_the_letter_measures_it_by_the_share(w):
    """A second insurer has no usual amount for a share: the letter says what Medicare left, and when, and sends that remittance along."""
    paid_then_taken(w)
    w.run(TODAY)
    out = packet(w, taken(w)[0])
    assert "The plan paid $30.00 as second payer for CPT 11402 on the date of service above (2026-04-05)" in out["letter"], out["letter"]
    assert "That leaves $3.00 of the $30.00 that Medicare left for this service on its remittance of 2026-03-20, so $27.00 is missing." in out["letter"], out["letter"]
    assert "The remittance of Medicare of 2026-03-20" in out["attachments"], out["attachments"]
    assert "usual allowed amount" not in out["letter"] and "$0.00" not in out["letter"], out["letter"]
    assert "Share Medicare left: $30.00   Left after $27.00 was taken back on 2026-05-01: $3.00   Shortfall: $27.00" in out["evidence"], out["evidence"]


def test_the_letter_names_what_its_own_answer_put_on_the_patient(w):
    medicare(w, "2026-03-20", DAY, k=1)
    supplement(w, 1, "2026-04-05", excision=25)
    takes(w, 2300)
    w.run(TODAY)
    assert "That leaves $2.00 of the $30.00 that Medicare left for this service on its remittance of 2026-03-20. " \
           "The plan put $5.00 of it on the patient, so $23.00 is missing." in packet(w, taken(w)[0])["letter"]


def test_ask_names_the_share_too():
    assert "or a second insurer's share under what the first one left" in ask_money.TAKEBACK_WORDS
