"""
A claim a biller sends again in EMA leaves the list, also before the clearinghouse's claim file of it is loaded.

EMA keeps the claim's number when it goes out again (19 in 20 of the claims this practice sent again): the only thing its reports show is the
status, back from Denied, Rejected or Resolved to Payment Pending. RemitWatch read that nowhere, so where the claim files on hand ended before
EMA's reports did, a claim sent again last week stood on the list as one nobody had worked (29 Dec 2026, found by playing the billers' work
through before the new reports came).

Now the store keeps the day EMA's Production report (ema_link_events, kind 'resent') or A/R (ema_ar_items.resent_on) first showed such a change,
and states._evidence reads it as a claim sent again that nobody can confirm: it waits for the payer's usual answer, two weeks before the last
day at the latest. A status that was Payment Pending all along says nothing, and neither does one that changed because the payer took money back.
Invented data only, on the file store and the compact image.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import states, story
from tests import ema_fixtures as F
from tests.test_a_wait_never_outlasts_the_appeal import CGS, PLAN, _state
from tests.test_706_worked_rules import other_row
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_sent_again_without_a_fix import DAY, _send, dd
from tests.test_states import D, charge, item, later, ledger, line_key, ln, load, pay, remit  # noqa: F401
from tests.test_story import _env  # noqa: F401  (fixture, as the suite imports it)

ANSWERED = ["Denied", "Rejected", "Resolved/Paid", "Resolved/Other", "Ready for Posting"]
OUT = ["Payment Pending", "Batched for Sending", "Batched for Printing"]


def _day(n: int) -> dt.date:
    return dt.date.fromisoformat(dd(n))


def _refused(s, *, payer: dict = PLAN, last: int = 200, signal: str = "DENIED_MEDICAL_NECESSITY", **kw) -> None:
    """The payer refused 88305 on day 20 (F1); the last day to ask it is day `last`. The claim files on hand hold the first send alone."""
    _send(s, dd(8), lines=(("88305", "", 1),), payer=payer["payer_name"], pid="TST01")
    tk = remit(s, trace=F.check_no(1), paid_on=dd(20), payer=payer["payer_name"], claims=[{
        "pcn": F.claim_id(1), "cfi": "MB" if payer is CGS else "12", "received": dd(8),
        "lines": [ln("88305", 120, 0, [("CO", "50", 120)], svc=DAY.isoformat(), lcn="1")]}])
    item(s, **{**dict(signal=signal, category="denial", carc="50", actionable="appeal", procedure_code="88305", billed_code="88305", charge_cents=12000,
                      expected_cents=6100, shortfall_cents=6100, payment_date=dd(20), service_date=DAY.isoformat(), appeal_deadline=dd(last),
                      deadline_basis="Commercial plans: 180 days is the common default", evidence={"carc_group": "CO"}, line_key=line_key(s, tk),
                      claim_key=f"{tk}-0", transaction_key=tk, **payer), **kw})


def _report(s, ledger, tmp_path, status: str, on: int, *, payer: dict = PLAN, action: str | None = None, more: tuple = (), ar: str | None = None) -> None:
    """EMA's Production report of day `on` gives the claim this status (its A/R of that day `ar`)."""
    plan = payer["payer_name"].title()
    rows = [charge(F.link_no(1), cpt="88305", amount=120, svc=DAY, status=status, primary=plan, payer=plan, action=action),
            pay(F.link_no(1), F.check_no(1), 0, cpt="88305", svc=DAY, posted=_day(22), primary=plan, payer=plan, reason="CO-50", status=status), *more]
    load(s, ledger, tmp_path, [*rows, later(posted=_day(on))], ar_rows=[_ar(ar, payer=payer), other_row(_day(on))] if ar else None)


def _ar_alone(s, ledger, tmp_path, on: int, *rows: dict) -> None:
    """EMA's A/R of day `on` with these lines, while the Production report on file is older."""
    load(s, ledger, tmp_path, [], ar_rows=[*rows, other_row(_day(on))])


def _ar(status: str, *, payer: dict = PLAN, coverage: str = "Primary", **kw) -> dict:
    plan = payer["payer_name"].title()
    return F.ar_row(**{**dict(claim=F.claim_id(1), link=F.link_no(1), svc=DAY, cpt="88305", coverage=coverage, status=status, aging=DAY, primary=plan), **kw})


@pytest.mark.parametrize("was", ANSWERED)
@pytest.mark.parametrize("now", OUT)
def test_a_status_back_to_payment_pending_is_a_claim_sent_again(store, ledger, tmp_path, was, now):
    _refused(store)
    _report(store, ledger, tmp_path, was, 30)
    assert _state(store, 31)["work_state"] == "work_now"
    _report(store, ledger, tmp_path, now, 60)
    x = _state(store, 61)
    usual = states.response_days(store.conn, PLAN["payer_group"], "resubmitted", "commercial")
    assert (x["work_state"], x["rule"], x["work"]["kind"], x["follow_up_on"]) == ("waiting", "work_waiting", "resubmitted", dd(60 + usual)), x["state_basis"]
    assert x["state_basis"].startswith(f"EMA's claim status went from {was} back to {now}, first seen on the Production report of {states.day(dd(60))}: "
                                       "the claim was sent again"), x["state_basis"]


@pytest.mark.parametrize("seen", [
    [("Payment Pending", 30), ("Payment Pending", 60)],     # never anything else: a refused claim often keeps that status
    [("Denied", 30), ("Denied", 60)], [("Payment Pending", 30), ("Denied", 60)], [("Denied", 30), ("Resolved/Other", 60)],
    [("Denied", 30), ("Invalid", 60)],                      # (changed, and stopped before it went)
    [("Denied", 30), ("Inactive/Voided", 60)], [("Payment Pending", 60)],
    [("Batched for Sending", 30), ("Payment Pending", 60)],                     # (the same send on its way)
    [(None, 30), ("Payment Pending", 60)], [("Some New Word", 30), ("Payment Pending", 60)]])       # (nobody knows what it was)
def test_any_other_status_says_nothing_was_sent(store, ledger, tmp_path, seen):
    _refused(store)
    for status, on in seen:
        _report(store, ledger, tmp_path, status, on)
    x = _state(store, 61)
    assert (x["work_state"], x["rule"]) == ("work_now", "open"), (x["work_state"], x["rule"], x["state_basis"])


def test_the_newest_send_counts_and_its_day_does_not_move_with_each_report(store, ledger, tmp_path):
    """Pending, denied, pending again (the usual life of a claim worked twice), then a week with nothing new."""
    _refused(store)
    for status, on in (("Payment Pending", 24), ("Denied", 30), ("Payment Pending", 60), ("Payment Pending", 67)):
        _report(store, ledger, tmp_path, status, on)
    assert _state(store, 68)["work"]["date"] == dd(60)
    for status, on in (("Denied", 90), ("Payment Pending", 120), ("Payment Pending", 127)):
        _report(store, ledger, tmp_path, status, on)
    assert _state(store, 128)["work"]["date"] == dd(120)


@pytest.mark.parametrize("report", ["production", "ar"])
@pytest.mark.parametrize("was", ["Denied", "Batched for Printing"])
def test_two_reports_of_one_day_show_no_change(store, ledger, tmp_path, monkeypatch, report, was):
    """A second file of the same day corrects the first: nothing happened to the claim between them, so no day is kept for a send."""
    from remitwatch import ema_ledger, ema_reports
    _refused(store)
    _report(store, ledger, tmp_path, was, 30, ar=was)
    for reader in (ema_reports, ema_ledger):
        monkeypatch.setattr(reader, "_now", lambda: "2027-01-01T00:00:00+00:00")          # (of two files of one day the one received last stands)
    if report == "production":
        _report(store, ledger, tmp_path, "Payment Pending", 30)
    else:
        _ar_alone(store, ledger, tmp_path, 30, _ar("Payment Pending"))
    c = store.conn
    now = {"production": "SELECT status FROM ema_lines WHERE cpt = '88305'", "ar": "SELECT last_status FROM ema_ar_items WHERE claim_id IS NOT NULL AND cpt = '88305'"}[report]
    assert [r[0] for r in c.execute(now)] == ["Payment Pending"]                # (the second file is the one that stands)
    assert not c.execute("SELECT 1 FROM ema_link_events WHERE kind IN ('resent', 'left_batch')").fetchall()
    assert not c.execute("SELECT 1 FROM ema_ar_items WHERE resent_on IS NOT NULL OR left_batch_on IS NOT NULL").fetchall()


def test_the_insurers_own_reprocessing_that_ends_is_no_send(store, ledger, tmp_path):
    _refused(store)
    _report(store, ledger, tmp_path, "Insurance Reprocessing", 30)
    _report(store, ledger, tmp_path, "Payment Pending", 60)
    assert _seen(store, 61) == []


def test_the_ars_newest_send_counts_too(store, ledger, tmp_path):
    _refused(store)
    _report(store, ledger, tmp_path, "Payment Pending", 30, ar="Denied")
    for status, on in (("Payment Pending", 60), ("Denied", 90), ("Payment Pending", 120), ("Payment Pending", 127)):
        _ar_alone(store, ledger, tmp_path, on, _ar(status))
    assert _seen(store, 128) == [(dd(120), "ar")]


def test_a_claim_sent_again_near_the_last_day_gets_its_week(store, ledger, tmp_path):
    _refused(store)
    _report(store, ledger, tmp_path, "Denied", 100)
    _report(store, ledger, tmp_path, "Payment Pending", 188)
    x = _state(store, 189)
    assert (x["work_state"], x["follow_up_on"]) == ("waiting", dd(195)), (x["follow_up_on"], x["state_basis"])
    y = _state(store, 196)
    assert (y["work_state"], y["rule"]) == ("work_now", "follow_up_due"), y["state_basis"]


def test_original_medicares_appeal_still_has_to_go(store, ledger, tmp_path):
    """Medicare takes no corrected claim: one sent again holds no window open, whichever report shows it."""
    _refused(store, payer=CGS, last=145)
    _report(store, ledger, tmp_path, "Denied", 100, payer=CGS)
    _report(store, ledger, tmp_path, "Payment Pending", 120, payer=CGS)
    assert (_state(store, 121)["work_state"], _state(store, 121)["follow_up_on"]) == ("waiting", dd(131))
    y = story.explain(store.conn, "F1", today=dd(133))["next_step"]["action"]
    assert "A claim sent again holds no window open: if Medicare KY (CGS J15) has not paid it, send the appeal by" in y, y


def test_a_status_that_changed_with_a_payment_taken_back_is_nobodys_send(store, ledger, tmp_path):
    """EMA puts a claim back to Payment Pending when an insurer's payment is taken off it: nobody sent anything."""
    plan = PLAN["payer_name"].title()
    _refused(store)
    _report(store, ledger, tmp_path, "Resolved/Paid", 30)
    _report(store, ledger, tmp_path, "Payment Pending", 60,
            more=(pay(F.link_no(1), F.check_no(2), -40, cpt="88305", svc=DAY, posted=_day(55), primary=plan, payer=plan, status="Payment Pending"),))
    x = _state(store, 61)
    assert (x["work_state"], x["rule"]) == ("work_now", "open"), (x["rule"], x["state_basis"])


@pytest.mark.parametrize("how", ["production", "remittance"])
def test_a_payment_taken_back_on_another_line_opens_the_claim_too(store, ledger, tmp_path, how):
    """The status is the whole claim's: the insurer took back what it had paid for the visit on the same claim, and nobody sent anything."""
    plan = PLAN["payer_name"].title()
    _refused(store)
    visit = lambda status: (charge(F.link_no(1), cpt="99213", amount=150, svc=DAY, status=status, primary=plan, payer=plan),     # noqa: E731
                            pay(F.link_no(1), F.check_no(1), 90, cpt="99213", svc=DAY, posted=_day(22), primary=plan, payer=plan, status=status))
    _report(store, ledger, tmp_path, "Resolved/Paid", 30, more=visit("Resolved/Paid"))
    if how == "production":
        _report(store, ledger, tmp_path, "Payment Pending", 60, more=(*visit("Payment Pending"), pay(
            F.link_no(1), F.check_no(2), -90, cpt="99213", svc=DAY, posted=_day(55), primary=plan, payer=plan, status="Payment Pending")))
    else:
        remit(store, trace=F.check_no(4), paid_on=dd(40), payer=PLAN["payer_name"], claims=[{
            "pcn": F.claim_id(1), "cfi": "12", "status": "22", "lines": [ln("99213", -150, -90, [("CO", "45", -60)], svc=DAY.isoformat(), lcn="2")]}])
        _ar_alone(store, ledger, tmp_path, 60, _ar("Payment Pending"))
    assert _seen(store, 61) == []


@pytest.mark.parametrize("report", ["production", "ar"])
def test_the_page_calls_a_change_a_send_only_where_the_rules_do(store, ledger, tmp_path, report):
    """The insurer took back what it had paid for the visit, and EMA opened the claim again: the item stays work, and its page may not say that
    somebody sent the claim."""
    plan = PLAN["payer_name"].title()
    _refused(store)
    back = pay(F.link_no(1), F.check_no(2), -40, cpt="99213", svc=DAY, posted=_day(55), primary=plan, payer=plan, status="Payment Pending")
    if report == "production":
        _report(store, ledger, tmp_path, "Resolved/Paid", 30)
        _report(store, ledger, tmp_path, "Payment Pending", 60, more=(back,))
    else:
        _report(store, ledger, tmp_path, "Payment Pending", 30, ar="Resolved/Paid")
        _report(store, ledger, tmp_path, "Payment Pending", 60, ar="Payment Pending", more=(back,))
    assert _state(store, 61)["work_state"] == "work_now"
    rows = [r for r in story.explain(store.conn, "F1", today=dd(61))["story"]["rows"] if "went from Resolved/Paid" in r["text"]]
    where = "Production report" if report == "production" else "A/R"
    assert [r["text"] for r in rows] == [f"EMA's claim status went from Resolved/Paid (its {'report' if report == 'production' else 'A/R'} of {states.day(dd(30))}) back "
                                         f"to waiting on the payer, first seen on the {where} of {states.day(dd(60))}."], rows
    assert "work" not in rows[0]["tags"], rows


def test_the_payers_answer_since_decides(store, ledger, tmp_path):
    _refused(store)
    _report(store, ledger, tmp_path, "Denied", 30)
    _report(store, ledger, tmp_path, "Payment Pending", 60)
    remit(store, trace=F.check_no(3), paid_on=dd(75), payer=PLAN["payer_name"], claims=[{
        "pcn": F.claim_id(1), "cfi": "12", "received": dd(61), "lines": [ln("88305", 120, 61, [("CO", "45", 59)], svc=DAY.isoformat(), lcn="1")]}])
    assert _state(store, 76)["work_state"] == "done"


@pytest.mark.parametrize("was,now,work", [("Denied", "Payment Pending", True), ("Rejected", "Batched for Sending", True),
                                          ("Payment Pending", "Payment Pending", False), ("Denied", "Invalid", False), ("Denied", "Denied", False)])
def test_the_ar_shows_it_too(store, ledger, tmp_path, was, now, work):
    """An A/R loaded while the Production report is older, whose line still said Payment Pending."""
    _refused(store)
    _report(store, ledger, tmp_path, "Payment Pending", 30, ar=was)
    _ar_alone(store, ledger, tmp_path, 60, _ar(now))
    x = _state(store, 61)
    assert x["work_state"] == ("waiting" if work else "work_now"), (x["rule"], x["state_basis"])
    if work:
        assert x["state_basis"].startswith(f"EMA's claim status went from {was} back to {now}, first on the A/R of {states.day(dd(60))}: the claim was "
                                           "sent again"), x["state_basis"]


def _seen(s, today: int) -> list[tuple]:
    """The claims sent again that the item's evidence holds: (day, source)."""
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    fx = states.facts_of(s.conn, [f], today=dd(today))["F1"]
    return [(e["date"], e["source"]) for e in states._evidence(fx) if e["kind"] == "resubmitted"]


def test_the_ar_against_an_older_production_report(store, ledger, tmp_path):
    """The usual week after a gap: the Production report on file still said Denied, and the claim's first A/R says it is out again."""
    _refused(store)
    _report(store, ledger, tmp_path, "Denied", 30)
    _ar_alone(store, ledger, tmp_path, 60, _ar("Payment Pending"))
    x = _state(store, 61)
    assert (x["work_state"], x["rule"], x["work"]["date"]) == ("waiting", "work_waiting", dd(60)), x["state_basis"]
    assert x["state_basis"].startswith(f"EMA's claim status went from Denied back to Payment Pending, first on the A/R of {states.day(dd(60))}"), x["state_basis"]
    # (a week later nothing has changed: its day stays)
    _ar_alone(store, ledger, tmp_path, 67, _ar("Payment Pending", note="called, no answer"))
    assert _seen(store, 68) == [(dd(60), "ar")]


@pytest.mark.parametrize("ar_first", [True, False])
def test_one_send_seen_in_both_reports_counts_from_the_first_of_them(store, ledger, tmp_path, ar_first):
    """The A/R shows the claim out again on day 60, and the Production report catches up on day 95 (or the other way round): one send, and
    its wait never starts over."""
    _refused(store)
    _report(store, ledger, tmp_path, "Denied", 30, ar=None if ar_first else "Denied")
    if ar_first:
        _ar_alone(store, ledger, tmp_path, 60, _ar("Payment Pending"))
        _report(store, ledger, tmp_path, "Payment Pending", 95, ar="Payment Pending")
    else:
        _report(store, ledger, tmp_path, "Payment Pending", 60)
        _ar_alone(store, ledger, tmp_path, 95, _ar("Payment Pending"))
    assert _seen(store, 96) == [(dd(60), "ar" if ar_first else "production")]


def test_two_reports_of_one_day_that_disagree_show_no_change(store, ledger, tmp_path):
    _refused(store)
    _report(store, ledger, tmp_path, "Denied", 30, ar="Payment Pending")
    _ar_alone(store, ledger, tmp_path, 60, _ar("Payment Pending"))
    assert _seen(store, 61) == [] and _state(store, 61)["work_state"] == "work_now"


def test_a_note_written_later_does_not_hide_the_send(store, ledger, tmp_path):
    """The A/R's worked mark moves with every note and follow-up date; the day the claim went out again does not."""
    _refused(store)
    _report(store, ledger, tmp_path, "Payment Pending", 30, ar="Denied")
    _ar_alone(store, ledger, tmp_path, 60, _ar("Payment Pending"))
    _ar_alone(store, ledger, tmp_path, 67, _ar("Payment Pending", follow=_day(90)))
    assert _seen(store, 68) == [(dd(60), "ar")]


@pytest.mark.parametrize("old,seen", [(12, []), (15, [(dd(60), "ar")]), (30, [(dd(60), "ar")])])
def test_a_status_older_than_the_refusal_says_nothing_of_it(store, ledger, tmp_path, old, seen):
    """The report that said Denied is older than this refusal (day 20): the claim may have gone out before it, and this is its answer. EMA
    posts an answer up to five days before the day it carries."""
    _refused(store)
    plan = PLAN["payer_name"].title()
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="88305", amount=120, svc=DAY, status="Denied", primary=plan, payer=plan), later(posted=_day(old))])
    _ar_alone(store, ledger, tmp_path, 60, _ar("Payment Pending"))
    assert _seen(store, 61) == seen


def test_the_claim_files_own_day_counts_where_it_is_on_file(store, ledger, tmp_path):
    _refused(store)
    _report(store, ledger, tmp_path, "Denied", 30)
    _send(store, dd(40), lines=(("88305", "", 1),), payer=PLAN["payer_name"], pid="TST01", freq="7")
    _report(store, ledger, tmp_path, "Payment Pending", 60, ar="Payment Pending")
    assert _seen(store, 61) == [(dd(40), "837")]


def test_an_answer_between_the_two_reports_may_be_the_answer_to_it(store, ledger, tmp_path):
    """Refused, sent again and refused again before the next report came: the change is the send that answer answered."""
    _refused(store)
    _report(store, ledger, tmp_path, "Denied", 30)
    remit(store, trace=F.check_no(3), paid_on=dd(50), payer=PLAN["payer_name"], claims=[{
        "pcn": F.claim_id(1), "cfi": "12", "lines": [ln("88305", 120, 0, [("CO", "50", 120)], svc=DAY.isoformat(), lcn="1")]}])
    _report(store, ledger, tmp_path, "Payment Pending", 60, ar="Payment Pending")
    assert _seen(store, 61) == []


@pytest.mark.parametrize("sub,to,known,seen", [(2, "", False, [(dd(60), "ar")]), (2, "", True, [(dd(45), "837")]), (2, "Holloway Mutual", False, []), (1, "", False, [])])
def test_a_new_claim_number_to_the_same_payer(store, ledger, tmp_path, sub, to, known, seen):
    """A new claim of the visit EMA made for the same insurer; one for another insurer is read by the rules for that insurer."""
    _refused(store)
    _report(store, ledger, tmp_path, "Payment Pending", 30, ar="Payment Pending")
    if known:
        _send(store, dd(45), lines=(("88305", "", 1),), payer=PLAN["payer_name"], pid="TST01")
        for t in ("claims_837", "lines_837"):
            store.conn.execute(f"UPDATE {t} SET patient_control_number=? WHERE claim_837_key LIKE ?", (F.claim_id(1, sub=2), f"%{dd(45)}%"))
    row = _ar("Payment Pending", claim=F.claim_id(1, sub=sub), **({"primary": to} if to else {}))
    _ar_alone(store, ledger, tmp_path, 60, row)
    assert _seen(store, 61) == seen
    if seen and not known:
        x = _state(store, 61)
        assert x["work_state"] == "waiting" and x["state_basis"].startswith("EMA has a new claim for the visit to "), x["state_basis"]


def test_a_paid_claim_the_payer_took_back_opens_by_itself(store, ledger, tmp_path):
    """The takeback is on file as a remittance while EMA's Production report is older than its posting."""
    _refused(store)
    _report(store, ledger, tmp_path, "Resolved/Paid", 30)
    remit(store, trace=F.check_no(4), paid_on=dd(40), payer=PLAN["payer_name"], claims=[{
        "pcn": F.claim_id(1), "cfi": "12", "status": "22", "lines": [ln("88305", -120, -61, [("CO", "45", -59)], svc=DAY.isoformat(), lcn="1")]}])
    _ar_alone(store, ledger, tmp_path, 60, _ar("Payment Pending"))
    assert _seen(store, 61) == []


@pytest.mark.parametrize("remitted,posted,sent", [(False, 26, True), (False, 30, False), (False, 45, False), (False, 60, False), (True, 26, True),
                                                  (True, 30, False), (True, 45, False), (True, 60, False), (True, None, False)])
def test_a_takeback_ema_held_before_does_not_explain_a_later_change(store, ledger, tmp_path, remitted, posted, sent):
    """The insurer took a payment back on day 24. EMA's report of day 30 already held that takeback and still called the claim Resolved: the
    Payment Pending of day 60 has another cause, the claim sent again. A takeback EMA posted later, or never, may be the cause itself."""
    plan = PLAN["payer_name"].title()
    _refused(store)
    if remitted:
        remit(store, trace=F.check_no(4), paid_on=dd(24), payer=PLAN["payer_name"], claims=[{
            "pcn": F.claim_id(1), "cfi": "12", "status": "22", "lines": [ln("99213", -150, -90, [("CO", "45", -60)], svc=DAY.isoformat(), lcn="2")]}])

    def visit(status, on):
        rows = [charge(F.link_no(1), cpt="99213", amount=150, svc=DAY, status=status, primary=plan, payer=plan),
                pay(F.link_no(1), F.check_no(3), 90, cpt="99213", svc=DAY, posted=_day(14), primary=plan, payer=plan, status=status)]
        if posted and posted <= on:
            rows.append(pay(F.link_no(1), F.check_no(4), -90, cpt="99213", svc=DAY, posted=_day(posted), primary=plan, payer=plan, status=status))
        return tuple(rows)
    _report(store, ledger, tmp_path, "Resolved/Other", 30, more=visit("Resolved/Other", 30 if posted != 30 else 29))
    _report(store, ledger, tmp_path, "Payment Pending", 60, more=visit("Payment Pending", 60))
    assert _seen(store, 61) == ([(dd(60), "production")] if sent else [])


@pytest.mark.parametrize("again,sent", [([(90, "1")], True), ([(95, "1")], True), ([(60, "1")], False), ([], False)],
                         ids=["the_same", "more", "less", "nothing"])
def test_a_reversal_answered_again_with_the_same_money_took_nothing_back(store, ledger, tmp_path, again, sent):
    """One remittance reverses the insurer's first answer and gives the claim a new one. Where that leaves as much money on the claim as
    before, nothing was taken back that could open it in EMA: Payment Pending in the next report is a claim sent again."""
    _refused(store)
    remit(store, trace=F.check_no(3), paid_on=dd(14), payer=PLAN["payer_name"], claims=[{
        "pcn": F.claim_id(1), "cfi": "12", "status": "1", "lines": [ln("99213", 150, 90, [("CO", "45", 60)], svc=DAY.isoformat(), lcn="2")]}])
    remit(store, trace=F.check_no(4), paid_on=dd(24), payer=PLAN["payer_name"], claims=[{
        "pcn": F.claim_id(1), "cfi": "12", "status": "22", "lines": [ln("99213", -150, -90, [("CO", "45", -60)], svc=DAY.isoformat(), lcn="2")]}, *({
            "pcn": F.claim_id(1), "cfi": "12", "status": status, "lines": [ln("99213", 150, paid, [("CO", "45", 150 - paid)], svc=DAY.isoformat(), lcn="2")]}
            for paid, status in again)])
    _report(store, ledger, tmp_path, "Resolved/Other", 30)
    _report(store, ledger, tmp_path, "Payment Pending", 60)
    assert _seen(store, 61) == ([(dd(60), "production")] if sent else [])


@pytest.mark.parametrize("coverage,was,now,work", [("Secondary", "Denied", "Payment Pending", True), ("Secondary", "Payment Pending", "Payment Pending", False),
                                                   ("Primary", "Denied", "Payment Pending", False)])
def test_a_second_insurers_refusal_is_read_on_its_own_claim(store, ledger, tmp_path, coverage, was, now, work):
    """Production's status, and the A/R's Primary line, are the first insurer's claim: a change there is no work on the second one's refusal."""
    first, mine = "HOLLOWAY MUTUAL", PLAN["payer_name"].title()
    remit(store, trace=F.check_no(8), paid_on=dd(12), payer=first, claims=[{
        "pcn": F.claim_id(1), "cfi": "12", "received": dd(5),
        "lines": [ln("88305", 120, 60, [("CO", "45", 40), ("PR", "2", 20)], svc=DAY.isoformat(), lcn="1")]}])
    tk = remit(store, trace=F.check_no(1), paid_on=dd(20), payer=PLAN["payer_name"], claims=[{
        "pcn": F.claim_id(1), "cfi": "12", "status": "2", "received": dd(13), "lines": [ln("88305", 120, 0, [("CO", "50", 120)], svc=DAY.isoformat(), lcn="1")]}])
    item(store, **{**dict(signal="DENIED_MEDICAL_NECESSITY", category="denial", carc="50", actionable="appeal", procedure_code="88305", billed_code="88305",
                          charge_cents=12000, expected_cents=2000, shortfall_cents=2000, payment_date=dd(20), service_date=DAY.isoformat(), appeal_deadline=dd(200),
                          deadline_basis="Commercial plans: 180 days is the common default", evidence={"carc_group": "CO"}, line_key=line_key(store, tk),
                          claim_key=f"{tk}-0", transaction_key=tk, **PLAN)})
    rows = [charge(F.link_no(1), cpt="88305", amount=120, svc=DAY, status="Denied", primary=first.title(), secondary=mine, payer=first.title()),
            pay(F.link_no(1), F.check_no(8), 60, cpt="88305", svc=DAY, posted=_day(14), primary=first.title(), secondary=mine, payer=first.title(), status="Denied")]
    names = {"primary": first.title(), "secondary": mine}
    load(store, ledger, tmp_path, [*rows, later(posted=_day(30))], ar_rows=[_ar(was, coverage=coverage, **names), other_row(_day(30))])
    rows = [dict(r, **{"Claim Status": "Payment Pending"}) for r in rows]
    load(store, ledger, tmp_path, [*rows, later(posted=_day(60))], ar_rows=[_ar(now, coverage=coverage, **names), other_row(_day(60))])
    assert _seen(store, 61) == ([(dd(60), "ar")] if work else [])


@pytest.mark.parametrize("carc,counts", [("24", True), ("109", True), ("32", True), ("33", True), ("31", True), ("50", False)])
def test_a_claim_sent_to_the_plan_the_refusal_points_to_is_work(store, ledger, tmp_path, carc, counts):
    """Medicare's CO-24 says the patient has a Medicare Advantage plan, and the item's own step is a new claim to that plan: the claim file
    of it counts, as it does after CO-109 (the A/R's new claim already did). A refusal over the service itself names no other plan."""
    _refused(store, payer=CGS, last=145, signal="DENIED_NONCOVERED", carc=carc)
    _send(store, dd(40), lines=(("88305", "", 1),), payer="HUMANA TEST MEDICARE ADVANTAGE", pid="TST02")
    _report(store, ledger, tmp_path, "Resolved/Other", 45, payer=CGS)
    x = _state(store, 46)
    assert x["work_state"] == ("waiting" if counts else "work_now"), (carc, x["rule"], x["state_basis"])
    if counts:
        assert x["work"]["other_payer"] and x["state_basis"].startswith("Billed to Humana Medicare Advantage on "), x["state_basis"]


def test_the_items_page_says_so_too(store, ledger, tmp_path):
    _refused(store)
    _report(store, ledger, tmp_path, "Denied", 30)
    _report(store, ledger, tmp_path, "Payment Pending", 60)
    out = story.explain(store.conn, "F1", today=dd(61))
    rows = [r["text"] for r in out["story"]["rows"]]
    assert f"EMA's claim status went from Denied (its report of {states.day(dd(30))}) back to the payer: the claim was sent again, first seen on the " \
           f"Production report of {states.day(dd(60))}." in rows, rows
    assert not [r for r in rows if "|" in r], rows
    assert out["next_step"]["action"] == f"Wait for Bigco Health's answer to the resubmitted claim (first on EMA's report of {states.day(dd(60))}); " \
        f"follow up on {states.day(_state(store, 61)['follow_up_on'])} if nothing comes.", out["next_step"]["action"]


# ------------------------------------------------------------------------------------------------------------- one fact at a time
def _facts(s, today: int = 61) -> dict:
    """The item's facts as its state reads them, so that one of them can be changed."""
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    return states.facts_of(s.conn, [f], today=dd(today))["F1"]


def _answer(on: int, status: str = "1", paid: int = 0, payer: str | None = None, *, whole_claim: bool = False):
    """One more answer on file: of the item's own service, or of another line of its claim."""
    def change(fx):
        rows = fx["r835"]["bill_rows" if whole_claim else "rows"]
        rows.append(dict(rows[0], date=dd(on), status=status, paid=paid, tk="T2", **({"payer": payer} if payer else {})))
    return change


def _taken_back(on: int):
    return _answer(on, "22", -9000, whole_claim=True)


def _posted(on: int, tk: str = "T2"):
    return lambda fx: fx["ema"]["link_negs"].append({"posted": dd(on), "trace_key": tk})


def _file(freq: str):
    return lambda fx: fx["s837"].append(dict(fx["s837"][0], date=dd(45), freq=freq))


def _the_other_service_went_out(fx):
    own = fx["ema"]["lines"][0]
    fx["ema"]["lines"] = [dict(own, status="Denied"), dict(own, cpt="99213", status="Payment Pending")]


def _coordination(second):
    def change(fx):
        fx["r835"]["rows"][0]["adj"] = [["CO", "22", 12000]]
        fx["ema"]["lines"][0]["secondary_payer"] = second
        assert states.as_second_payer(fx)
    return change


def _a_share_nobody_billed(fx):
    fx["item"]["signal"] = "SECONDARY_NOT_BILLED"


@pytest.mark.parametrize("was,beside,sent", [
    pytest.param(was, beside, sent, id=f"{was[:6]}-{name}") for was, name, beside, sent in [
        ("Denied", "nothing", [], True), ("Resolved/Other", "nothing", [], True),
        # EMA's status of another service of the visit is not the item's
        ("Denied", "another_service", [_the_other_service_went_out], False),
        # an answer between the two reports may have ended the send, but only this insurer's own, and never a reversal
        ("Denied", "its_answer", [_answer(45)], False), ("Denied", "another_insurers_answer", [_answer(45, "2", payer="HOLLOWAY MUTUAL")], True),
        ("Denied", "a_reversal", [_answer(45, "22")], True),
        # a payment taken back opens a paid claim, never a denied one
        ("Denied", "taken_back", [_taken_back(40)], True), ("Resolved/Other", "taken_back", [_taken_back(40)], False),
        ("Resolved/Other", "taken_back_before_the_refusal", [_taken_back(10)], True),
        ("Resolved/Other", "taken_back_and_posted_later", [_taken_back(40), _posted(80)], False),
        ("Resolved/Other", "taken_back_and_posted_before", [_taken_back(24), _posted(26)], True),
        ("Resolved/Other", "another_takeback_posted_before", [_taken_back(24), _posted(26, "T3")], False),
        # a claim file dates the send itself; one that voids the claim sends nothing
        ("Denied", "claim_file", [_file("1")], False), ("Denied", "corrected_claim_file", [_file("7")], False), ("Denied", "void_file", [_file("8")], True),
        # whose claim the status is: a first insurer that says another one pays first is still the visit's first claim
        ("Denied", "first_insurer", [_coordination(None)], True), ("Denied", "first_and_second", [_coordination("Bigco Health")], False),
        ("Denied", "a_share_nobody_billed", [_a_share_nobody_billed], False)]])
def test_what_stands_beside_the_change(store, ledger, tmp_path, was, beside, sent):
    _refused(store)
    _report(store, ledger, tmp_path, was, 30)
    _report(store, ledger, tmp_path, "Payment Pending", 60)
    fx = _facts(store)
    for change in beside:
        change(fx)
    assert [(e["date"], e["source"]) for e in states._sent_again_in_ema(fx)] == ([(dd(60), "production")] if sent else [])


@pytest.mark.parametrize("change,refused_on,sent", [
    ({}, 20, True), ({"coverage": "Secondary"}, 20, False), ({"party": "Patient"}, 20, False), ({"status": "Denied"}, 20, False),
    ({"status": "Resolved/Paid"}, 20, False), ({"hist_first_seen": dd(30)}, 20, False), ({"claim_id": F.claim_id(1)}, 20, False),
    ({"cpt": "99213"}, 20, False), ({"hist_first_seen": dd(61)}, 20, True), ({}, 59, True), ({}, 60, False), ({}, 70, False)])
def test_which_line_of_the_ar_is_a_new_claim_to_the_same_insurer(store, ledger, tmp_path, change, refused_on, sent):
    """A later claim number on the A/R: on the coverage that pays first, the insurance's, out to the payer, for the item's own service, new
    since the first A/R (nobody knows when the claims on that one were made) and since the refusal (nobody sent it because of one that came
    later)."""
    _refused(store)
    _report(store, ledger, tmp_path, "Payment Pending", 30, ar="Payment Pending")
    _ar_alone(store, ledger, tmp_path, 60, _ar("Payment Pending", claim=F.claim_id(1, sub=2)))
    fx = _facts(store)
    row, = [a for a in fx["ar"] if a["claim_id"] == F.claim_id(1, sub=2)]
    row.update(change)
    fx["item"]["payment_date"] = dd(refused_on)
    assert [e["date"] for e in states._sent_again_in_ema(fx)] == ([row["hist_first_seen"]] if sent else [])


def test_the_second_insurers_line_is_not_read_against_the_first_claims_status(store, ledger, tmp_path):
    """The Production report's Denied is the first claim's; the A/R's Secondary line of the second insurer, out since its first A/R, is no change."""
    _refused(store)
    _report(store, ledger, tmp_path, "Denied", 30)
    _ar_alone(store, ledger, tmp_path, 60, _ar("Payment Pending"))
    fx = _facts(store)
    assert [e["date"] for e in states._sent_again_in_ema(fx)] == [dd(60)]            # (the first insurer's own line: a claim sent again)
    fx["r835"]["rows"][0]["status"], fx["ar"][0]["coverage"] = "2", "Secondary"
    fx["ema"]["lines"][0].update(primary_payer="Holloway Mutual", secondary_payer="Bigco Health")
    assert states.as_second_payer(fx) and states._sent_again_in_ema(fx) == []
