"""
The first payer's payment that stands is known from EMA alone, and its answers on file are an older payment it took back and refusals (1 Jan 2027).

Medicare paid a graft and left a share, the second insurer paid that share, and Medicare then took its payment back and refused the service. Weeks
later it paid again, less than the first time, on a check whose remittance never reached us: EMA's posting is all there is of it. The second insurer
took its own payment back and answered the new share "previously paid". EMA shows that share open, and it was on no list and named by no check: each
rule for a second insurer's share began with a remittance of the first one that stands, or with a service no remittance of it ever answered.

Every row is invented. EMA's reports go through the real readers and the posting ledger, the Detector runs as the cycle runs it, and each story runs
on the server's file store, the compact in-memory store and that store's image saved and opened again.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3

import pytest

from remitwatch import answer_steps
from remitwatch import ema_checks as ec
from remitwatch import second_payer
from remitwatch import selfcheck as sc
from remitwatch import states
from remitwatch import story
from tests import ema_fixtures as F
from tests.test_detect_second_payer_more import S, SUP, SVC, _env, adj, charge, ema_medicare, late, patient_paid, pay, remit, w  # noqa: F401
from tests.test_the_second_payer_has_only_the_old_answer import OPEN, PAID, TODAY, back, medicare, posting, supplement
from tests.test_words_second_payers import second_835

D = dt.date
P = F.PAYERS


def medicares(check, cents, on):
    """EMA's posting of Medicare's remittance with that check."""
    return posting(on, cents, check=F.check_no(check), payer=P["medicare"])


LEFT_5 = [(S, "99213", 150, 72, [("CO", "45", 73), ("PR", "2", 5)], {"allowed_cents": 7700})]


def paid_refused_and_paid_again(w, *more, again=36, co45=105, standing=False, check=None, ends=D(2026, 7, 8), first=PAID, allowed=None):
    """Medicare paid $72.00 on Mar 20 and left $18.00 (`first`), took it back on Apr 20 and refused the visit (CO-151). On May 10 EMA posts `again` paid on
    a check no remittance on file has (`check`: one that is on file), and holds what that payment left, $9.00, open. `standing`: nothing was taken back.
    `allowed`: the amount allowed EMA's line has, which it keeps from the first payment."""
    medicare(w, "2026-03-20", first, k=1)
    if not standing:
        medicare(w, "2026-04-20", back(first), status="22", k=2)
        medicare(w, "2026-04-20", [(S, "99213", 150, 0, [("CO", "151", 150)])], k=2)
    undo = [] if standing else [medicares(210, -72, D(2026, 4, 23))]
    w.load(ema_medicare(8, posted=D(2026, 5, 10), paid=again, co45=co45, allowed=allowed, **({"check": check} if check else {}))
           + [medicares(209, 72, D(2026, 3, 25)), *undo, *more, late(ends)])


def second_paid_and_took_it_back(w):
    """The supplement paid the first share, $18.00, on Apr 5, and took it back on May 1: both on file, both posted."""
    supplement(w, "2026-04-05", paid=18, charge_=18, k=1)
    supplement(w, "2026-05-01", paid=-18, charge_=-18, status="22", k=2)
    return posting(D(2026, 4, 12), 18, k=1), posting(D(2026, 5, 4), -18, k=2)


def page(w, f):
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    try:
        out = story.explain(w.conn, f["finding_id"], today=TODAY)
    finally:
        w.conn.row_factory = was
    return out


def opened(w):
    return [(f["signal"], f["carc"], f["work_state"], f["shortfall_cents"]) for f in w.items(OPEN)]


def told(w, f):
    """All the page says: its sentence, what to do, and the steps."""
    out = page(w, f)
    return " ".join([out["verdict"]["sentence"], out["next_step"]["action"], *(out["next_step"].get("steps") or [])])


def refused(w, group, carc, on_file=False, on="2026-06-01"):
    """The supplement paid the first share and took it back, and refused the new one on Jun 1. `on_file`: Medicare's new payment came on a remittance."""
    more = second_paid_and_took_it_back(w)
    supplement(w, on, (group, carc, 9), charge_=9, k=3)
    if on_file:
        medicare(w, "2026-05-08", [(S, "99213", 150, 36, [("CO", "45", 105), ("PR", "2", 9)], {"allowed_cents": 4500})], k=5)
    paid_refused_and_paid_again(w, *more, posting(D(2026, 6, 4), 0, k=3), check=F.check_no(213) if on_file else None)
    w.run(TODAY)
    return w.items(OPEN)


REASONS = [("PI", "B13"), ("OA", "18"), ("CO", "16")]


@pytest.mark.parametrize("on_file", [False, True])
@pytest.mark.parametrize("group,carc", REASONS)
def test_the_second_insurers_refusal_of_the_new_share_is_listed(w, group, carc, on_file):
    """Whatever the reason it gives: "previously paid", a copy, something missing. And the page is the same story whether Medicare's new remittance is
    on file or only posted in EMA: the new share, nothing of the payment taken back, and where to get what has to go with it."""
    got = refused(w, group, carc, on_file)
    assert opened(w) == [(got[0]["signal"], carc, "work_now", 900)] if got else False, (opened(w), w.wiring())
    share = json.loads(got[0]["evidence"])["second_share"]
    assert (share["share_cents"], share["left_cents"], share["first_paid_cents"]) == (900, 900, 3600), share
    text = told(w, got[0])
    assert "$9.00" in text and "$36.00" in text, text
    assert ("get the EOB first" in text) == (not on_file), text
    assert "$108.00" not in text, text                                  # both of Medicare's payments together: the first went back
    assert "dispute the takeback" not in text and "restore the $18.00" not in text, text
    assert "Check first" not in text, text                              # "look up the payment it means": it is on file, and so is its takeback
    if carc != "16":
        assert "Do not ask for the $18.00 it took back: that answered the $18.00" in text and "as if no other plan" not in text, text


def test_a_refusal_from_just_before_ema_posted_the_new_payment_still_names_it(w):
    """EMA posts a check some days after it was paid. The supplement refused on May 8 what Medicare's new payment left, and EMA posted that payment on
    May 10: the page names it all the same, and says where to get its EOB."""
    got = refused(w, "CO", "16", on="2026-05-08")
    assert opened(w) == [("DENIED_MISSING_INFO", "16", "work_now", 900)], (opened(w), w.wiring())
    text = told(w, got[0])
    assert "$36.00" in text and "$9.00" in text and "get the EOB first" in text, text


def test_what_the_first_insurer_took_back_is_no_part_of_what_it_paid(w):
    """Read from EMA's postings alone, without what the run kept beside the item: Medicare paid $72.00, took it back and paid $36.00. That is $36.00."""
    got = refused(w, "CO", "16")
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    try:
        fx = states.facts_of(w.conn, [dict(got[0])], today=TODAY)[got[0]["finding_id"]]
    finally:
        w.conn.row_factory = was
    fx["item"] = {**fx["item"], "evidence": json.dumps({k: v for k, v in json.loads(fx["item"]["evidence"]).items() if k != "second_share"})}
    fx["r835"] = {**fx["r835"], "rows": []}
    first = second_payer.behind(fx)
    assert (first["by"], first["paid"], first["on"]) == ("ema", 3600, "2026-05-10"), first


@pytest.mark.parametrize("told,share,older", [
    (dict(on="2026-04-05", paid=1800, back=True), dict(first_paid_on="2026-05-10", share_cents=900), True),
    (dict(on="2026-04-05", paid=800, patient=1000, back=True), dict(first_paid_on="2026-05-10", share_cents=900), True),
    (dict(on="2026-04-05", paid=1800, back=False), dict(first_paid_on="2026-05-10", share_cents=900), False),       # its payment stands
    (dict(on="2026-05-10", paid=1800, back=True), dict(first_paid_on="2026-05-10", share_cents=900), False),        # an answer to this very payment
    (dict(on="2026-04-05", paid=900, back=True), dict(first_paid_on="2026-05-10", share_cents=900), False),         # the same share, left again
    (None, dict(first_paid_on="2026-05-10", share_cents=900), False)])
def test_a_takeback_of_an_older_share_was_right(told, share, older):
    """The page tells nobody to dispute it. Where the share it paid and took back is the one it still owes, disputing it is the work."""
    f = {"evidence": json.dumps({"second_share": {**share, **({"answered_before": told} if told else {})}})}
    assert answer_steps._answered_an_older_share(f) is older
    assert answer_steps._answered_an_older_share({"evidence": json.dumps({"second_share": None})}) is False


def test_a_share_nobody_can_read_from_ema_is_not_told_as_known(w):
    """EMA holds no amount allowed and no write-down of the new payment, and the refusal denies all the rest of the charge: what Medicare left, nobody
    knows, so no sentence says it."""
    more = second_paid_and_took_it_back(w)
    supplement(w, "2026-06-01", ("CO", "16", 114), charge_=114, k=3)
    paid_refused_and_paid_again(w, *more, posting(D(2026, 6, 4), 0, k=3), co45=None)
    w.run(TODAY)
    got = w.items(OPEN)
    assert len(got) == 1, (opened(w), w.wiring())
    share = json.loads(got[0]["evidence"])["second_share"]
    assert share.get("share_unknown") is True, share
    text = told(w, got[0])
    assert "payment of $36.00" in text and "which left" not in text, text


def test_the_new_share_the_second_insurer_never_got_is_listed(w):
    """The supplement never answered at all: the share of the payment that stands is its to pay."""
    paid_refused_and_paid_again(w)
    w.run(TODAY)
    assert opened(w) == [("SECONDARY_NOT_BILLED", None, "work_now", 900)], (opened(w), w.wiring())


def checked(w):
    """What the weekly check counts as a next payer's share: with the items, and with them taken away."""
    lines = lambda got: {lst: sorted(c for _k, _cat, c, _how in got[lst]) for lst in ("listed", "gap", "held") if got[lst]}       # noqa: E731
    first = lines(w.audit(TODAY))
    w.conn.execute("DELETE FROM findings WHERE signal = 'SECONDARY_NOT_BILLED'")
    w.conn.commit()
    return first, lines(w.audit(TODAY))


@pytest.mark.parametrize("before", ["nothing", "a refusal", "a payment taken back", "a share it keeps"])
def test_the_weekly_check_names_that_share_too(w, before):
    """By its own rules: listed while its item is there, and a gap once it is taken away."""
    more, cents = [], 900
    if before == "a refusal":
        supplement(w, "2026-04-25", ("CO", "16", 150), charge_=150, k=3)
        more = [posting(D(2026, 4, 28), 0, k=3)]
    elif before == "a payment taken back":
        more = second_paid_and_took_it_back(w)
    elif before == "a share it keeps":
        supplement(w, "2026-04-05", paid=5, charge_=5, k=1)
        more, cents = [posting(D(2026, 4, 12), 5, k=1)], 400
    paid_refused_and_paid_again(w, *more, first=LEFT_5 if before == "a share it keeps" else PAID)
    w.run(TODAY)
    assert [x for x in opened(w) if x[0] == "SECONDARY_NOT_BILLED"] == [("SECONDARY_NOT_BILLED", None, "work_now", cents)], (opened(w), w.wiring())
    assert checked(w) == ({"listed": [cents]}, {"gap": [cents]})


@pytest.mark.parametrize("since", ["paid", "refused"])
def test_the_weekly_check_counts_no_share_the_second_insurer_answered(w, since):
    more = second_paid_and_took_it_back(w)
    if since == "refused":
        supplement(w, "2026-06-01", ("PI", "B13", 9), charge_=9, k=3)
    paid_refused_and_paid_again(w, *more, posting(D(2026, 6, 4), 9 if since == "paid" else 0, k=3))
    w.run(TODAY)
    assert checked(w) == ({}, {})


@pytest.mark.parametrize("kept,named,cents,ids,how", [
    (3, 3, 900, None, {}), (3, 2, 600, None, {}), (3, None, 600, None, {}), (8, 8, 900, None, {}), (8, None, None, None, {}), (3, 3, 900, "one", {}),
    (3, 3, 600, "two", {}), (3, 3, 600, None, {"why": ("CO", "45")}), (3, 3, 600, None, {"on": "2026-04-03"}), (3, 3, 600, None, {"code": "99213"}),
    (18, 18, None, None, {}), (3, 3, 900, None, {"status": "1"}), (3, None, 600, None, {"status": "1"}), (3, 3, 900, None, {"parts": True}),
    (3, None, 600, None, {"parts": True}), (18, 18, None, None, {"parts": True})],
    ids=["the rest is the lesion's", "another amount named", "no word of it", "nearly all of it the lesion's", "nearly all kept, no word",
         "one payer id under two names", "another payer's word", "another reason for that amount", "said before it paid", "said of the visit itself",
         "nothing taken back", "paid with claim status 1", "paid with claim status 1, no word", "a line for each part of its answer",
         "a line for each part, no word", "a line for each part, nothing taken back"])
def test_what_it_kept_of_the_old_payment_for_another_line_is_no_payment_of_this_one(w, kept, named, cents, ids, how):
    """The supplement paid the visit's $18.00. Medicare took the visit's payment back and paid the lesion, which left `kept`: the supplement withheld the
    rest and answered the lesion "previously paid" (`named`). What it holds is the lesion's. Of the visit's new $9.00 it has paid nothing. One payer can
    print two names on its remittances, with one payer id (`ids`: it answers the lesion under another name, by that id or by one of its own). `how`: the
    reason, the day or the service of that answer, where it says something else, the claim status its payment came with, and a payer that gives every part
    of its answer (paid, written down, paid by Medicare) a line of its own, as if the visit had been three."""
    lesion = lambda paid, *why: (S, "17000", 60, paid, list(why), {"allowed_cents": 4000 if paid else 0})        # noqa: E731
    medicare(w, "2026-03-20", PAID + [lesion(0, ("CO", "16", 60))], k=1)
    first = how.get("status") == "1"
    if parts := how.get("parts"):
        second_835(w, 1, "2026-04-05", [(S, "99213", 18, 18, []), (S, "99213", 60, 0, [("CO", "45", 60)]), (S, "99213", 72, 0, [("OA", "23", 72)])], payer=SUP)
    else:
        supplement(w, "2026-04-05", *([("OA", "23", 132)] if first else []), paid=18, charge_=150 if first else 18, k=1, **({"status": "1"} if first else {}))
    medicare(w, "2026-04-20", back(PAID), status="22", k=2)
    medicare(w, "2026-04-20", [(S, "99213", 150, 0, [("CO", "151", 150)]), lesion(40 - kept, ("CO", "45", 20), ("PR", "2", kept))], k=2)
    if named:
        supplement(w, how.get("on", "2026-04-28"), (*how.get("why", ("PI", "B13")), named), code=how.get("code", "17000"), charge_=kept, k=2,
                   **({"payer": "TEST CARE PLAN"} if ids else {}))
    tk = remit(w.s, trace=F.check_no(709), paid_on="2026-05-01", payer=SUP, claims=[
        {"pcn": F.claim_id(60), "last": "OTHER", "first": "ECHO", "lines": [("2026-03-05", "99212", 90, 30, [("CO", "45", 60)])]}])
    if kept < 18:
        w.conn.execute("INSERT INTO plb (transaction_key, payer_name, payment_date, reason_code, reference, amount_cents) VALUES (?, ?, '2026-05-01', 'WO', ?, ?)",
                       (tk, SUP, F.claim_id(8), (18 - kept) * 100))
    if parts:
        second_835(w, 3, "2026-06-01", [(S, "99213", 9, 0, [("PI", "B13", 9)]), (S, "99213", 105, 0, [("CO", "45", 105)]), (S, "99213", 36, 0, [("OA", "23", 36)])],
                   payer=SUP)
    else:
        supplement(w, "2026-06-01", ("PI", "B13", 9), charge_=9, k=3)
    if ids:
        for table in ("transactions", "claims", "lines"):
            w.conn.execute(f"UPDATE {table} SET payer_id = '99301' WHERE payer_name = ?", (SUP,))
            w.conn.execute(f"UPDATE {table} SET payer_id = ? WHERE payer_name = 'TEST CARE PLAN'", ("99301" if ids == "one" else "99302",))
    kk = dict(patient=2, secondary=SUP, primary=P["medicare"], svc=SVC, cpt="17000")
    w.load(ema_medicare(8, posted=D(2026, 5, 10), paid=36, co45=105)
           + [medicares(209, 72, D(2026, 3, 25)), medicares(210, -72, D(2026, 4, 23)), posting(D(2026, 4, 12), 18, k=1), posting(D(2026, 5, 4), -18, k=9),
              charge(F.link_no(8), amount=60, **kk), adj(F.link_no(8), "CO-45", 20, posted=D(2026, 4, 23), contractual=True, payer=P["medicare"], **kk),
              pay(F.link_no(8), F.check_no(210), 40 - kept, posted=D(2026, 4, 23), payer=P["medicare"], **kk),
              posting(D(2026, 5, 4), kept, cpt="17000", k=2), posting(D(2026, 6, 4), 0, k=3), late(D(2026, 7, 8))])
    w.run(TODAY)
    got = [(f["carc"], f["work_state"], f["shortfall_cents"]) for f in w.items(OPEN) if f["procedure_code"] == "99213"]
    assert got == ([("B13", "work_now", cents)] if cents else []), (got, opened(w), w.wiring())
    assert denials_counted(w) == (({"listed": [cents]}, {"gap": [cents]}) if cents else ({}, {})), "the weekly check reads the same"


def denials_counted(w):
    """What the weekly check counts as a second payer's denial: with its item, and with that taken away."""
    def lines():
        sc.self_audit(w.conn, today=TODAY, force=True)
        return {lst: got for lst in ("listed", "gap") if (got := [x["cents"] for x in sc.audit_lists(w.conn, lst, limit=1000) if x["category"] == "second_payer_denied"])}
    first = lines()
    w.conn.execute("DELETE FROM findings WHERE signal LIKE 'DENIED%'")
    w.conn.commit()
    return first, lines()


@pytest.mark.parametrize("on", ["2026-06-01", "2026-05-06"], ids=["after EMA posted the payment", "four days before"])
@pytest.mark.parametrize("group,carc", REASONS)
def test_the_weekly_check_counts_a_refusal_of_that_share(w, group, carc, on):
    """EMA posts a remittance some days after the payer sent it, so a refusal of those days is about the new payment too."""
    got = refused(w, group, carc, on=on)
    assert [(f["carc"], f["shortfall_cents"], f["payment_date"]) for f in got] == [(carc, 900, on)], got
    assert w.audit(TODAY) == {"gap": [], "listed": [], "held": [], "past_window": []}, "the share has its answer"
    assert denials_counted(w) == ({"listed": [900]}, {"gap": [900]})


def test_the_weekly_check_counts_a_refusal_where_no_remittance_of_the_first_insurer_is_on_file(w):
    """Medicare's only payment, $72.00, is known from EMA alone. The supplement refuses the $18.00 it left."""
    supplement(w, "2026-06-01", ("CO", "16", 18), charge_=18, k=3)
    w.load(ema_medicare(8, posted=D(2026, 3, 25)) + [posting(D(2026, 6, 4), 0, k=3), late(D(2026, 7, 8))])
    w.run(TODAY)
    assert opened(w) == [("DENIED_MISSING_INFO", "16", "work_now", 1800)]
    assert denials_counted(w) == ({"listed": [1800]}, {"gap": [1800]})


def test_the_weekly_check_counts_no_refusal_the_second_insurer_paid_since(w):
    """It refused the share, and EMA shows it paid since."""
    supplement(w, "2026-06-01", ("CO", "16", 18), charge_=18, k=3)
    w.load(ema_medicare(8, posted=D(2026, 3, 25)) + [posting(D(2026, 6, 4), 0, k=3), posting(D(2026, 6, 25), 18, k=4), late(D(2026, 7, 8))])
    w.run(TODAY)
    assert denials_counted(w) == ({}, {})


def test_the_weekly_check_reads_no_payment_whose_remittance_is_on_file_as_known_to_modmed_alone(w):
    """EMA posted Medicare's payment on the check of a remittance on file, which answered another service: what it says of this one is not known."""
    medicare(w, "2026-03-20", [(S, "11102", 200, 90, [("CO", "45", 87.5), ("PR", "2", 22.5)], {"allowed_cents": 11250})], k=0)
    supplement(w, "2026-06-01", ("CO", "16", 18), charge_=18, k=3)
    w.load(ema_medicare(8, posted=D(2026, 3, 25)) + [posting(D(2026, 6, 4), 0, k=3), late(D(2026, 7, 8))])
    w.run(TODAY)
    assert denials_counted(w) == ({}, {})


def test_what_the_second_insurer_paid_of_the_new_share_closes_it(w):
    """The control: it took the old payment back and paid the new share."""
    more = second_paid_and_took_it_back(w)
    supplement(w, "2026-06-01", paid=9, charge_=9, k=3)
    paid_refused_and_paid_again(w, *more, posting(D(2026, 6, 4), 9, k=3))
    w.run(TODAY)
    assert opened(w) == [], (opened(w), w.wiring())


def test_a_check_on_file_that_does_not_name_the_service_says_nothing(w):
    """EMA posted the new payment on a check whose remittance is on file and holds no such service: whose money it is, nobody can say from here."""
    medicare(w, "2026-05-08", [(S, "17110", 150, 36, [("CO", "45", 105), ("PR", "2", 9)], {"allowed_cents": 4500})], k=4, pcn=F.claim_id(31))
    paid_refused_and_paid_again(w, check=F.check_no(212))
    w.run(TODAY)
    assert [x for x in opened(w) if x[0] == "SECONDARY_NOT_BILLED"] == [], (opened(w), w.wiring())


# ------------------------------------------------------------------ which answers of the second insurer are about the new share
def test_an_answer_from_before_the_new_payment_is_none_to_its_share(w):
    """The supplement refused the visit on Apr 25, after Medicare's refusal: it has never seen the payment of May 10. The share is asked of it with that
    payment's EOB, and its old refusal is no item of its own."""
    supplement(w, "2026-04-25", ("CO", "16", 150), charge_=150, k=3)
    paid_refused_and_paid_again(w, posting(D(2026, 4, 28), 0, k=3))
    w.run(TODAY)
    assert opened(w) == [("SECONDARY_NOT_BILLED", None, "work_now", 900)], (opened(w), w.wiring())
    f = w.items(OPEN)[0]
    before = json.loads(f["evidence"])["second_before"]
    assert (before["on"], before["paid"], before["known"], before["back"]) == ("2026-04-25", 0, 0, False), before
    assert "answered before this payment came" in f["title"], f["title"]
    text = told(w, f)
    assert "May 10, 2026" in text and "EOB" in text and "$9.00" in text, text


@pytest.mark.parametrize("on,named,item", [
    ("2026-05-06", None, "refusal"),                # EMA posts a remittance some days after its own date: within that time the answer is of the new share
    ("2026-04-25", 36, "refusal"),                  # an older one that names just that payment (reason 23), posted in EMA weeks late
    ("2026-04-25", 72, "share"),                    # ... or the first payment, which went back
    ("2026-04-25", None, "share"),
])
def test_the_day_or_the_payment_it_names_tells_which_share_an_answer_is_of(w, on, named, item):
    supplement(w, on, ("CO", "16", 9), *([("OA", "23", named)] if named else []), charge_=9 + (named or 0), k=3)
    day = dt.date.fromisoformat(on) + dt.timedelta(days=3)
    paid_refused_and_paid_again(w, posting(day, 0, k=3))
    w.run(TODAY)
    want = ("DENIED_MISSING_INFO", "16") if item == "refusal" else ("SECONDARY_NOT_BILLED", None)
    assert opened(w) == [(*want, "work_now", 900)], (opened(w), w.wiring())


def test_what_ema_alone_posts_from_the_second_insurer_after_the_new_payment_answers_it(w):
    """Its payment of the new share, on a check whose remittance never came either."""
    more = second_paid_and_took_it_back(w)
    paid_refused_and_paid_again(w, *more, posting(D(2026, 6, 4), 9, k=3))
    w.run(TODAY)
    assert opened(w) == [], (opened(w), w.wiring())


def test_a_bare_zero_of_the_second_insurer_has_to_be_read(w):
    """A $0 with no reason proves nothing: the share stays, and the page says to read that answer first."""
    more = second_paid_and_took_it_back(w)
    paid_refused_and_paid_again(w, *more, posting(D(2026, 6, 4), 0, k=3))
    w.run(TODAY)
    assert opened(w) == [("SECONDARY_NOT_BILLED", None, "work_now", 900)], (opened(w), w.wiring())
    text = told(w, w.items(OPEN)[0])
    assert "Jun 4, 2026" in text and "read its reason" in text and "Nothing from" not in text, text


@pytest.mark.parametrize("story_,words", [
    ("refused", "answered on Apr 25, 2026, before"),
    ("took back", "answered on Apr 5, 2026, before"),
    ("nothing left", "as if nothing were left"),
])
def test_the_page_says_what_the_second_insurer_answered_and_when(w, story_, words):
    """Never "nothing from it on file" beside an answer of its: it refused after Medicare's refusal, or paid and took its payment back on May 1 (its
    answer is the payment's: taking it back says nothing of the share), or said after the new payment that nothing was left (it went by the old
    answer)."""
    if story_ == "refused":
        supplement(w, "2026-04-25", ("CO", "16", 150), charge_=150, k=3)
        more = [posting(D(2026, 4, 28), 0, k=3)]
    elif story_ == "took back":
        more = second_paid_and_took_it_back(w)
    else:
        supplement(w, "2026-05-20", ("OA", "23", 150), charge_=150, k=3)
        more = [posting(D(2026, 5, 24), 0, k=3)]
    paid_refused_and_paid_again(w, *more)
    w.run(TODAY)
    assert opened(w) == [("SECONDARY_NOT_BILLED", None, "work_now", 900)], (opened(w), w.wiring())
    f = w.items(OPEN)[0]
    text = told(w, f)
    assert words in text and "Nothing from" not in text and "was never billed" not in f["title"] + text, text
    assert ("it took its payment back" in text) == (story_ == "took back"), text
    assert f["state_rule"] == "second_needs_new_answer" and "newest remittance" in text or "new remittance" in text, text


@pytest.mark.parametrize("beside", [True, False], ids=["it names the payment beside it", "it names none at all"])
def test_one_that_names_no_payment_for_this_service_alone_went_by_the_refusal(w, beside):
    """It took the whole visit off as its own contract's, and named Medicare's $64.00 on the procedure of the same claim: it knew the visit as refused. Where it names
    no payment anywhere, its contract is all it says."""
    wart = [(S, "17110", 100, 64, [("CO", "45", 20), ("PR", "2", 16)], {"allowed_cents": 8000})]
    medicare(w, "2026-03-20", wart, k=5)
    second_835(w, 3, "2026-05-20", [(S, "99213", 150, 0, [("CO", "45", 150)]),
                                    (S, "17110", 100, 16, [("OA", "23", 64), ("CO", "45", 20)] if beside else [("CO", "45", 84)])], payer=SUP)
    paid_refused_and_paid_again(w, *ema_medicare(8, posted=D(2026, 3, 25), paid=64, co45=20, cpt="17110", amount=100, check=F.check_no(213)),
                                posting(D(2026, 5, 24), 16, k=3, cpt="17110"), posting(D(2026, 5, 24), 0, k=3))
    w.run(TODAY)
    if not beside:
        assert opened(w) == [], (opened(w), w.wiring())
        return
    assert opened(w) == [("SECONDARY_NOT_BILLED", None, "work_now", 900)], (opened(w), w.wiring())
    text = told(w, w.items(OPEN)[0])
    assert "had paid nothing" in text and "nothing was left" not in text and "was never billed" not in text, text
    assert checked(w) == ({"listed": [900]}, {"gap": [900]})


def test_what_the_second_insurer_still_holds_of_the_old_share_is_more_than_the_new_one(w):
    """It paid $18.00 and took nothing back: it holds more than it owes now, and nothing is asked of it."""
    supplement(w, "2026-04-05", paid=18, charge_=18, k=1)
    paid_refused_and_paid_again(w, posting(D(2026, 4, 12), 18, k=1))
    w.run(TODAY)
    assert [x for x in opened(w) if x[0] != "CREDIT_BALANCE"] == [], (opened(w), w.wiring())


@pytest.mark.parametrize("allowed", [None, 77], ids=["no allowed amount", "the first payment's allowed amount"])
@pytest.mark.parametrize("posted", [True, False], ids=["posted in EMA", "never posted"])
def test_what_the_second_insurer_still_holds_comes_off_the_new_share(w, posted, allowed):
    """Medicare first left $5.00, which the supplement paid and kept. Of the $9.00 Medicare leaves now it owes the other $4.00. EMA's line can still
    have the $77.00 Medicare allowed the first time, which is $41.00 more than it has paid now: that is no share of today's."""
    supplement(w, "2026-04-05", paid=5, charge_=5, k=1)
    paid_refused_and_paid_again(w, *([posting(D(2026, 4, 12), 5, k=1)] if posted else []), first=LEFT_5, allowed=allowed)
    w.run(TODAY)
    never = [] if posted else [("REMIT_NOT_POSTED", None, "work_now", 500)]
    assert sorted(opened(w), key=str) == never + [("SECONDARY_NOT_BILLED", None, "work_now", 400)], (opened(w), w.wiring())
    assert checked(w) == ({"listed": [400]}, {"gap": [400]})


@pytest.mark.parametrize("paid,patients,cents", [(5, 2, 200), (3, 0, 400)], ids=["the patient paid $2.00 too", "it put $2.00 of it on the patient"])
def test_what_it_has_dealt_with_of_the_old_share_is_not_asked_again(w, paid, patients, cents):
    """Medicare first left $5.00. The supplement paid all of it, or paid $3.00 and said that the other $2.00 is the patient's. Of today's $9.00 only $4.00
    is new to it, less what the patient has paid."""
    from tests.test_detect_second_payer_more import patient_paid
    supplement(w, "2026-04-05", *([("PR", "2", 5 - paid)] if paid < 5 else []), paid=paid, charge_=5, k=1)
    paid_refused_and_paid_again(w, *([patient_paid(8, patients * 100)] if patients else [posting(D(2026, 4, 12), paid, k=1)]), first=LEFT_5)
    w.run(TODAY)
    assert [x for x in opened(w) if x[0] != "REMIT_NOT_POSTED"] == [("SECONDARY_NOT_BILLED", None, "work_now", cents)], (opened(w), w.wiring())
    assert checked(w) == ({"listed": [cents]}, {"gap": [cents]})


def test_what_ema_alone_posted_from_the_second_insurer_before_the_new_payment_is_an_older_answer(w):
    """Its payment of the old $5.00 came on a check that never reached us either. Of the $9.00 Medicare leaves now it owes the other $4.00, and the page says
    when it answered."""
    paid_refused_and_paid_again(w, posting(D(2026, 4, 12), 5, k=1), first=LEFT_5)
    w.run(TODAY)
    assert opened(w) == [("SECONDARY_NOT_BILLED", None, "work_now", 400)], (opened(w), w.wiring())
    f = w.items(OPEN)[0]
    before = json.loads(f["evidence"])["second_before"]
    assert (before["source"], before["on"], before["paid"], before["known"]) == ("production", "2026-04-12", 500, 500), before
    text = told(w, f)
    assert "Apr 12, 2026" in text and "Nothing from" not in text, text
    assert checked(w) == ({"listed": [400]}, {"gap": [400]})


def test_a_write_off_ema_alone_posts_from_the_second_insurer_after_the_new_payment_answers_it(w):
    """It wrote $2.00 of the new share off and paid nothing, by a remittance only EMA has: it has seen the new payment, and the rest is its answer."""
    kk = dict(patient=2, secondary=SUP, primary=P["medicare"], svc=SVC, cpt="99213")
    paid_refused_and_paid_again(w, posting(D(2026, 6, 4), 0, k=3), adj(F.link_no(8), "CO-45", 2, posted=D(2026, 6, 4), contractual=True, payer=SUP, **kk))
    w.run(TODAY)
    assert opened(w) == [] and w.wiring().get("snb_second_answered_ema") == 1, (opened(w), w.wiring())
    assert checked(w) == ({}, {})


def test_an_old_payment_ema_never_took_back_leaves_the_new_one_unproved(w):
    """EMA holds both of Medicare's payments: nobody posted the takeback. What stands there is more than the one payment EMA alone shows, so its balance is
    no share of that one."""
    medicare(w, "2026-03-20", PAID, k=1)
    medicare(w, "2026-04-20", back(PAID), status="22", k=2)
    medicare(w, "2026-04-20", [(S, "99213", 150, 0, [("CO", "151", 150)])], k=2)
    w.load(ema_medicare(8, posted=D(2026, 5, 10), paid=36, co45=20) + [medicares(209, 72, D(2026, 3, 25)), late(D(2026, 7, 8))])
    w.run(TODAY)
    assert [x for x in opened(w) if x[0] == "SECONDARY_NOT_BILLED"] == [], (opened(w), w.wiring())
    assert checked(w) == ({}, {})


def test_a_payment_older_than_the_one_taken_back_is_no_new_one(w):
    """EMA alone shows a payment from before the one Medicare took back: which share stands, its postings do not say."""
    medicare(w, "2026-03-20", PAID, k=1)
    medicare(w, "2026-04-20", back(PAID), status="22", k=2)
    medicare(w, "2026-04-20", [(S, "99213", 150, 0, [("CO", "151", 150)])], k=2)
    w.load(ema_medicare(8, posted=D(2026, 3, 12), paid=36, co45=105)
           + [medicares(209, 72, D(2026, 3, 25)), medicares(210, -72, D(2026, 4, 23)), late(D(2026, 7, 8))])
    w.run(TODAY)
    assert [x for x in opened(w) if x[0] == "SECONDARY_NOT_BILLED"] == [], (opened(w), w.wiring())
    assert checked(w) == ({}, {})


@pytest.mark.parametrize("line,x,anew", [
    ({}, {}, True), ({}, {"on_check": True}, False), ({}, {"whole": True}, False), ({"stands": 7200, "paid_cents": 7200}, {}, False),
    ({"paid_cents": 7200}, {}, True), ({"share": 9000}, {}, False), ({"share": 100}, {}, True), ({"share": 1800, "paid_cents": 7200}, {}, True),
    ({"payer_group": "Aetna"}, {}, False), ({"claim_status_code": "2"}, {}, False), ({"claim_status_code": "22"}, {}, False), ({"claim_status_code": "4"}, {}, True)],
    ids=["refused", "on a check on file", "priced, and paid nothing", "its payment on file stands", "its payment on file went back",
         "it left the service to the patient", "a dollar on the patient", "the share of a payment that went back", "another payer's refusal",
         "its answer as second payer", "its reversal alone", "the whole claim refused"])
def test_when_a_payment_ema_alone_shows_is_the_one_that_stands(line, x, anew):
    """Each condition of the one rule (Detector._snb_paid_anew)."""
    from types import SimpleNamespace
    from remitwatch.detect import Detector
    l = {"line_key": "L1", "claim_status_code": "1", "payer_group": "Medicare KY (CGS J15)", "paid_cents": 0, **line}
    det = SimpleNamespace(standing={"L1": line["stands"]} if "stands" in line else {}, _snb_share=lambda y: y.get("share", 0))
    assert Detector._snb_paid_anew(det, {"group": "Medicare KY (CGS J15)", "on_check": False, "whole": False, **x}, [l]) is anew


def test_an_old_answer_to_less_than_a_dollar_is_none_to_the_new_share(w):
    """Medicare first left $0.80. The supplement paid it, wrote the rest of the charge off and kept its payment. It refuses the new $9.00: that old answer,
    however large its write-off, was about $0.80."""
    first = [(S, "99213", 150, 76.2, [("CO", "45", 73), ("PR", "2", 0.8)], {"allowed_cents": 7700})]
    supplement(w, "2026-04-05", ("CO", "45", 149.2), paid=0.8, charge_=150, k=1)
    supplement(w, "2026-06-01", ("PI", "B13", 9), charge_=9, k=3)
    medicare(w, "2026-03-20", first, k=1)
    medicare(w, "2026-04-20", back(first), status="22", k=2)
    medicare(w, "2026-04-20", [(S, "99213", 150, 0, [("CO", "151", 150)])], k=2)
    w.load(ema_medicare(8, posted=D(2026, 5, 10), paid=39, co45=102)
           + [medicares(209, 76.2, D(2026, 3, 25)), medicares(210, -76.2, D(2026, 4, 23)), posting(D(2026, 4, 12), 0.8, k=1), posting(D(2026, 6, 4), 0, k=3),
              late(D(2026, 7, 8))])
    w.run(TODAY)
    assert opened(w) == [("DENIED_DUPLICATE_UNPAID", "B13", "work_now", 820)], (opened(w), w.wiring())


@pytest.mark.parametrize("reasons,paid,cut", [
    ([("253", 144)], 7056, 144),
    ([("253", 288)], 7056, 146),                    # a supplement's remittance repeats Medicare's cut, and EMA adds both: at most a 49th, and two cents
    ([("253", -144)], 7056, 0), ([("253", 144)], 0, 2), ([("253", 144)], -7056, 2), ([], 7056, 0), ([("45", 6000)], 7056, 0),
    ([("253", 144), ("144", -50)], 7056, 94),       # an incentive it adds to its payment
    ([("253", 144), ("237", 200)], 7056, 344), ([("144", 30)], 7056, 30)])
def test_what_a_payer_keeps_of_its_own_payment(reasons, paid, cut):
    assert ec.own_cut(reasons, paid) == cut


@pytest.mark.parametrize("posted", [True, False], ids=["the cut posted", "no cut posted"])
def test_what_medicare_holds_back_of_its_own_payment_is_nobodys_share(w, posted):
    """Medicare allowed $90.00, left $18.00 and held back the federal 2 percent: it paid $70.56. The supplement paid the $18.00 and kept it. Medicare took
    its payment back and made the same one again on a check not on file. EMA's line still says that $18.00 is open (somebody posted it back): nothing is,
    and the $1.44 is no share either. Where EMA holds no cut, the $1.44 is what its figures leave."""
    first = [(S, "99213", 150, 70.56, [("CO", "45", 60), ("CO", "253", 1.44), ("PR", "2", 18)], {"allowed_cents": 9000})]
    kk = dict(patient=2, secondary=SUP, primary=P["medicare"], svc=SVC, cpt="99213", payer=P["medicare"], contractual=True)
    supplement(w, "2026-04-05", paid=18, charge_=18, k=1)
    cut = [adj(F.link_no(8), "CO-253", 1.44, posted=D(2026, 5, 10), **kk)] if posted else []
    medicare(w, "2026-03-20", first, k=1)
    medicare(w, "2026-04-20", back(first), status="22", k=2)
    medicare(w, "2026-04-20", [(S, "99213", 150, 0, [("CO", "151", 150)])], k=2)
    w.load(ema_medicare(8, posted=D(2026, 5, 10), paid=70.56, co45=60, allowed=90)
           + [medicares(209, 70.56, D(2026, 3, 25)), medicares(210, -70.56, D(2026, 4, 23)), posting(D(2026, 4, 12), 18, k=1),
              adj(F.link_no(8), "OA-23", -18, posted=D(2026, 5, 10), **kk), *cut, late(D(2026, 7, 8))])
    w.run(TODAY)
    assert opened(w) == ([] if posted else [("SECONDARY_NOT_BILLED", None, "work_now", 144)]), (opened(w), w.wiring())
    assert checked(w) == (({}, {}) if posted else ({"listed": [144]}, {"gap": [144]}))


@pytest.mark.parametrize("medicare_refused,on,row", [
    (False, "2026-05-20", ("CLAIM_DENIED_UNPAID", "252", "work_now", None)),
    (True, "2026-05-20", ("DENIED_MISSING_INFO", "252", "work_now", 900)),
    (True, "2026-04-28", ("SECONDARY_NOT_BILLED", None, "work_now", 900))],
    ids=["nothing of Medicare's on file", "after Medicare refused and paid", "before Medicare paid"])
def test_a_claim_the_second_insurer_refused_whole_is_one_row(w, medicare_refused, on, row):
    """The supplement refused the whole claim (claim status 4) for want of Medicare's remittance, and EMA alone shows Medicare's payment. The refusal is
    the row; the payment makes no second one of the same money (1 Jan 2027: one claim stood twice). A refusal that came before that payment says
    nothing of what it left: that share is the row."""
    if medicare_refused:
        medicare(w, "2026-04-20", [(S, "99213", 150, 0, [("CO", "151", 150)])], k=2)
    supplement(w, on, ("CO", "252", 150), charge_=150, status="4", k=1)
    w.load(ema_medicare(8, posted=D(2026, 5, 10), paid=36, co45=105) + [posting(D.fromisoformat(on) + dt.timedelta(days=2), 0, k=1), late(D(2026, 7, 8))])
    w.run(TODAY)
    assert opened(w) == [row], (opened(w), w.wiring())
    assert "not on file here" not in told(w, w.items(OPEN)[0])       # (the supplement's remittance is)
    kind = "secondary_not_billed" if row[0] == "SECONDARY_NOT_BILLED" else "second_payer_denied"
    def named():
        sc.self_audit(w.conn, today=TODAY, force=True)
        return {lst: got for lst in ("listed", "gap", "held", "unseen", "past_window") if (got := [(x["category"], x["cents"]) for x in sc.audit_lists(w.conn, lst, limit=100)])}
    assert named() == {"listed": [(kind, 900)]}
    w.conn.execute("DELETE FROM findings")
    w.conn.commit()
    assert named() == {"gap": [(kind, 900)]}


def test_a_whole_refusal_with_no_payment_of_medicares_anywhere_is_the_claims_own(w):
    """The supplement refused the whole claim, and Medicare paid nothing by any record: nobody left a share. The refused claim is the row, and the weekly
    check names it where that row is missing."""
    supplement(w, "2026-05-20", ("CO", "252", 150), charge_=150, status="4", k=1)
    w.load(ema_medicare(8, posted=D(2026, 5, 10), paid=0, co45=0) + [posting(D(2026, 5, 22), 0, k=1), late(D(2026, 7, 8))])
    w.run(TODAY)
    assert opened(w) == [("CLAIM_DENIED_UNPAID", "252", "work_now", None)], (opened(w), w.wiring())
    def named():
        sc.self_audit(w.conn, today=TODAY, force=True)
        return {lst: got for lst in ("listed", "gap", "held", "unseen", "past_window") if (got := [x["category"] for x in sc.audit_lists(w.conn, lst, limit=100)])}
    assert named() == {"listed": ["denial_in_window"]}
    w.conn.execute("DELETE FROM findings")
    w.conn.commit()
    assert named() == {"gap": ["denial_in_window"]}


@pytest.mark.parametrize("payer", ["the second insurer", "another one"])
def test_a_refused_share_is_never_sized_at_what_medicare_held_back_too(w, payer):
    """Medicare refused the visit, and EMA alone shows that it paid since: $90.00 allowed, $70.56 paid, $1.44 held back. EMA's line holds $19.44 open. The
    whole claim was refused for the other insurer's remittance, by the supplement EMA names, or by a plan it does not name: that asks for the $18.00 left."""
    who = {} if payer == "the second insurer" else {"payer": "TESTCARE HEALTH"}
    medicare(w, "2026-04-20", [(S, "99213", 150, 0, [("CO", "151", 150)])], k=2)
    supplement(w, "2026-05-20", ("CO", "252", 150), charge_=150, status="4", k=1, **who)
    kk = dict(patient=2, secondary=SUP, primary=P["medicare"], svc=SVC, cpt="99213", payer=P["medicare"])
    w.load(ema_medicare(8, posted=D(2026, 5, 10), paid=70.56, co45=60, allowed=90)
           + [adj(F.link_no(8), "CO-253", 1.44, posted=D(2026, 5, 10), **kk, contractual=True), adj(F.link_no(8), "OA-23", -1.44, posted=D(2026, 5, 11), **kk, contractual=True),
              posting(D(2026, 5, 22), 0, k=1, **({"payer": "Testcare Health"} if who else {})), late(D(2026, 7, 8))])
    w.run(TODAY)
    assert opened(w) == [("DENIED_MISSING_INFO", "252", "work_now", 1800)], (opened(w), w.wiring())
    def named():
        sc.self_audit(w.conn, today=TODAY, force=True)
        return {lst: got for lst in ("listed", "gap", "held", "unseen", "past_window") if (got := [(x["category"], x["cents"]) for x in sc.audit_lists(w.conn, lst, limit=100)])}
    assert named() == {"listed": [("second_payer_denied", 1800)]}
    w.conn.execute("DELETE FROM findings")
    w.conn.commit()
    assert named() == {"gap": [("second_payer_denied", 1800)]}


def test_a_share_its_own_remittance_left_stays_the_other_rules(w):
    """Medicare's remittance on file left the whole visit on the patient and was never undone: that is the share, whatever EMA posted since."""
    medicare(w, "2026-03-20", [(S, "99213", 150, 0, [("CO", "45", 60), ("PR", "1", 90)], {"allowed_cents": 9000})], k=1)
    w.load(ema_medicare(8, posted=D(2026, 5, 10), paid=36, co45=60) + [medicares(209, 0, D(2026, 3, 25)), late(D(2026, 7, 8))])
    w.run(TODAY)
    got = [json.loads(f["evidence"]).get("first_remittance") for f in w.items(OPEN)]
    assert "not on file" not in got, (opened(w), got, w.wiring())


# ----------------------------------------------------------- what the second insurer's own answer puts on the patient (the weekly check of 1 Jan 2027)
PUT = [(None, [1800]), (5, [1300]), (18, None), (20, None)]


@pytest.mark.parametrize("status", ["2", "1"], ids=["as the second insurer", "as if it came first"])
@pytest.mark.parametrize("on_file", [True, False], ids=["Medicare's remittance on file", "its payment in EMA alone"])
@pytest.mark.parametrize("put,named", PUT)
def test_what_a_second_insurer_puts_on_the_patient_it_did_not_refuse(w, put, named, on_file, status):
    """Medicare paid $72.00 and left $18.00. The second insurer answered with $0: a part "not covered" (CO-96), and `put` of it on the patient (its own
    coinsurance). What it put there is the patient's, so the weekly check names as refused only what is beyond it. It had named the whole share of a
    visit that the insurer had priced below the share and left to the patient; the lists never did."""
    if on_file:
        medicare(w, "2026-03-20", PAID, k=0)
    supplement(w, "2026-06-01", ("CO", "96", 150 - (put or 0)), *([("PR", "2", put)] if put else []), status=status, k=3)
    w.load(ema_medicare(8, posted=D(2026, 3, 25), paid=72, co45=60) + [posting(D(2026, 6, 4), 0, k=3), late(D(2026, 7, 8))])
    w.run(TODAY)
    _with_item, without = denials_counted(w)
    assert without == ({"gap": named} if named else {}), (without, [(f["signal"], f["state_rule"], f["shortfall_cents"]) for f in w.items("1=1")])


@pytest.mark.parametrize("status", ["2", "1"], ids=["as the second insurer", "as if it came first"])
def test_what_the_second_insurer_put_on_the_patient_and_what_the_patient_paid_count_once(w, status):
    """Of a share of $18.00 the second insurer put $5.00 on the patient, and the patient paid $5.00: that is the same money. $13.00 is refused."""
    medicare(w, "2026-03-20", PAID, k=0)
    supplement(w, "2026-06-01", ("CO", "96", 145), ("PR", "2", 5), status=status, k=3)
    w.load(ema_medicare(8, posted=D(2026, 3, 25), paid=72, co45=60) + [posting(D(2026, 6, 4), 0, k=3), patient_paid(8, 500, posted=D(2026, 6, 10)), late(D(2026, 7, 8))])
    w.run(TODAY)
    assert denials_counted(w)[1] == {"gap": [1300]}


# ------------------------------------------------------------------------- whose answer is about which payment (each thing the weekly check looks at, alone)
def test_a_refusal_that_names_just_the_new_payment_is_about_it_however_early_it_came(w):
    """The supplement paid the first share and took it back. Twelve days before EMA posted Medicare's new payment, it refused: its remittance names $36.00 as
    paid before it, which is just that payment. The refusal is counted as one of the new share, not the share as never asked for."""
    more = second_paid_and_took_it_back(w)
    supplement(w, "2026-04-28", ("OA", "23", 36), ("CO", "16", 9), charge_=45, k=3)
    paid_refused_and_paid_again(w, *more, posting(D(2026, 6, 4), 0, k=3))
    w.run(TODAY)
    assert checked(w) == ({}, {})
    assert denials_counted(w) == ({"listed": [900]}, {"gap": [900]})


def test_an_answer_that_saw_nothing_left_has_not_heard_of_the_new_share(w):
    """After the new payment the supplement answered $0 once more, and its remittance says that others had paid the whole charge: an older answer of Medicare's.
    The new share was never asked for."""
    more = second_paid_and_took_it_back(w)
    supplement(w, "2026-06-01", ("OA", "23", 150), charge_=150, k=3)
    paid_refused_and_paid_again(w, *more, posting(D(2026, 6, 4), 0, k=3))
    w.run(TODAY)
    assert checked(w) == ({"listed": [900]}, {"gap": [900]})


def test_a_deductible_on_file_is_what_the_second_insurer_was_asked_for(w):
    """Medicare's remittance put $90.00 on the patient's deductible and stands, and the supplement refused it. That EMA alone shows $5.00 paid since makes the
    share no new one: what is left of it is refused, and listed as that."""
    medicare(w, "2026-03-20", [(S, "99213", 150, 0, [("CO", "45", 60), ("PR", "1", 90)], {"allowed_cents": 9000})], k=1)
    supplement(w, "2026-04-05", ("CO", "16", 90), charge_=90, k=1)
    w.load(ema_medicare(8, posted=D(2026, 5, 10), paid=5, co45=60) + [medicares(209, 0, D(2026, 3, 25)), posting(D(2026, 4, 12), 0, k=1), late(D(2026, 7, 8))])
    w.run(TODAY)
    assert checked(w) == ({}, {})
    assert denials_counted(w) == ({"listed": [8500]}, {"gap": [8500]})


@pytest.mark.parametrize("refused_first", [False, True], ids=["its first answer", "after a refusal"])
@pytest.mark.parametrize("posted,check", [(D(2026, 3, 25), 209), (D(2026, 5, 10), 333)], ids=["as it came", "late and under another number"])
def test_a_payment_on_file_that_stands_is_no_new_one(w, posted, check, refused_first):
    """Medicare's payment is on file and stands. EMA posted it weeks later under a check number no remittance has, and the supplement's refusal of the share
    came in between: it is a refusal of that share, whenever EMA posted the payment. Medicare having refused the visit before it paid changes nothing: the
    weekly check said nothing at all of the refusal there, where no usual price of the code was on file (2 Jan 2027)."""
    if refused_first:
        medicare(w, "2026-02-20", [(S, "99213", 150, 0, [("CO", "16", 150)])], k=3)
    medicare(w, "2026-03-20", PAID, k=1)
    supplement(w, "2026-04-05", ("CO", "16", 18), charge_=18, k=1)
    w.load(ema_medicare(8, posted=posted, check=F.check_no(check)) + [posting(D(2026, 4, 12), 0, k=1), late(D(2026, 7, 8))])
    w.run(TODAY)
    assert [f["shortfall_cents"] for f in w.items(OPEN)] == [1800], opened(w)
    assert checked(w) == ({}, {})
    assert denials_counted(w) == ({"listed": [1800]}, {"gap": [1800]})
