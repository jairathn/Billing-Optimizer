"""
What a biller did on a claim is dated by the A/R that first showed it, never by the first A/R that listed the claim.

29 Dec 2026: EMA's A/R names the claim action a biller set (an appeal sent, a corrected claim, a call). RemitWatch dated it by the day the claim's
line first stood on an A/R. A claim that was on the November A/R and was appealed in December read "already on the first A/R (Nov 20)", so its wait
for an answer was counted from November, and it would have been back on the list days after the new A/R was loaded. The Production report names the
action too, but an export of the last weeks' postings leaves out a claim nothing was posted on: there the A/R is the only place that shows it.

Now the A/R's history keeps the day of the A/R that first showed the present action (ema_ar_items.action_on), beside the days it keeps for a billing
note, a follow-up date and a claim sent again. Invented data only, on the file store and the compact image.
"""
from __future__ import annotations

import pytest

from remitwatch import ema_ledger, ema_reports, states, story
from tests import ema_fixtures as F
from tests.test_a_claim_sent_again_in_ema import _ar, _ar_alone, _refused, _report
from tests.test_a_wait_never_outlasts_the_appeal import PLAN, _state
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_sent_again_without_a_fix import dd
from tests.test_states import ledger  # noqa: F401
from tests.test_story import _env  # noqa: F401  (fixture, as the suite imports it)

ACTIONS = {"Initial Appeal Electronic": "appeal", "Submitted Corrected Claim Portal": "corrected", "Sent Medical Records Fax": "records",
           "Claim Reprocessing": "reprocess", "Claim In Process": "call"}


def _first(s, ledger, tmp_path, action: str | None = None, **kw) -> None:
    """The plan refused the claim, and EMA's first reports (day 30) list it."""
    _refused(s, **kw)
    _report(s, ledger, tmp_path, "Denied", 30, ar="Denied") if action is None else (
        _report(s, ledger, tmp_path, "Denied", 30), _ar_alone(s, ledger, tmp_path, 31, _ar("Denied", action=action)))


def _next(s, ledger, tmp_path, on: int, action: str | None, status: str = "Denied") -> None:
    _ar_alone(s, ledger, tmp_path, on, _ar(status, action=action))


@pytest.mark.parametrize("action", ACTIONS)
def test_the_wait_starts_on_the_ar_that_first_showed_the_work(store, ledger, tmp_path, action):
    _first(store, ledger, tmp_path)
    assert _state(store, 119)["work_state"] == "work_now"
    _next(store, ledger, tmp_path, 120, action)
    x, kind = _state(store, 121), ACTIONS[action]
    usual = states.response_days(store.conn, PLAN["payer_group"], kind, "commercial")
    assert (x["work_state"], x["rule"], x["work"]["kind"], x["work"]["date"]) == ("waiting", "work_waiting", kind, dd(120)), (x["work_state"], x["state_basis"])
    assert x["follow_up_on"] == dd(120 + usual), (x["follow_up_on"], x["state_basis"])
    assert f"A/R claim action '{action}', first on the A/R of {states.day(dd(120))}" in x["state_basis"] and "already" not in x["state_basis"], x["state_basis"]


def test_the_day_does_not_move_with_each_ar(store, ledger, tmp_path):
    _first(store, ledger, tmp_path)
    for on in (120, 127, 134):
        _next(store, ledger, tmp_path, on, "Initial Appeal Electronic")
    assert _state(store, 135)["work"]["date"] == dd(120)


def test_the_next_action_has_a_day_of_its_own(store, ledger, tmp_path):
    _first(store, ledger, tmp_path)
    for on, action in ((60, "Claim In Process"), (90, "Initial Appeal Electronic"), (97, "Initial Appeal Electronic")):
        _next(store, ledger, tmp_path, on, action)
    x = _state(store, 98)
    assert (x["work"]["kind"], x["work"]["date"]) == ("appeal", dd(90)), x["state_basis"]


def test_an_action_set_again_is_new_work(store, ledger, tmp_path):
    _first(store, ledger, tmp_path)
    for on, action in ((60, "Claim In Process"), (90, None), (120, "Claim In Process")):
        _next(store, ledger, tmp_path, on, action)
    assert _state(store, 121)["work"]["date"] == dd(120)


def test_a_note_written_later_does_not_move_the_actions_day(store, ledger, tmp_path):
    _first(store, ledger, tmp_path)
    _next(store, ledger, tmp_path, 60, "Initial Appeal Electronic")
    _ar_alone(store, ledger, tmp_path, 90, _ar("Denied", action="Initial Appeal Electronic", note="Left a message."))
    row = dict(store.conn.execute("SELECT action_on, worked_on, worked_how FROM ema_ar_items WHERE last_action IS NOT NULL").fetchone())
    assert row == {"action_on": dd(60), "worked_on": dd(90), "worked_how": "note"}, row
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    assert [e["date"] for e in states.work_evidence(store.conn, f, today=dd(91)) if e.get("action")] == [dd(60)]


def test_an_action_that_came_with_the_first_ar_has_no_day(store, ledger, tmp_path):
    """Control: nobody knows when that was done, whatever the later A/Rs show."""
    _first(store, ledger, tmp_path, action="Initial Appeal Electronic")
    _next(store, ledger, tmp_path, 60, "Initial Appeal Electronic")
    x = _state(store, 61)
    assert (x["work"]["date"], x["work"]["dated_by"]) == (dd(31), "first_report") and "already on the first A/R" in x["state_basis"], x["state_basis"]


def test_an_action_that_came_with_a_line_new_to_the_ar_is_dated_by_that_ar(store, ledger, tmp_path):
    """Control: the line itself first stands on the second A/R."""
    _refused(store)
    _report(store, ledger, tmp_path, "Denied", 30)
    _ar_alone(store, ledger, tmp_path, 31)
    _next(store, ledger, tmp_path, 60, "Initial Appeal Electronic")
    x = _state(store, 61)
    assert (x["work"]["date"], x["work"]["dated_by"]) == (dd(60), "first_seen"), x["state_basis"]


def test_the_items_page_says_when_the_action_first_showed(store, ledger, tmp_path):
    _first(store, ledger, tmp_path)
    _next(store, ledger, tmp_path, 60, "Initial Appeal Electronic")
    _next(store, ledger, tmp_path, 67, "Initial Appeal Electronic")
    said = " ".join(r["text"] for r in story.explain(store.conn, "F1", today=dd(68))["story"]["rows"])
    assert f"claim action 'Initial Appeal Electronic', first on the A/R of {states.day(dd(60))}" in said, said


# --------------------------------------------------------------- a report loaded before these days were kept (rules 2.23 and older)
NEW_COLUMNS = ("resent_on", "resent_from", "resent_after", "left_batch_on", "left_batch_after", "action_on")


def _as_an_older_build_left_it(s, how: str | None = None) -> None:
    """The store as rules 2.23 wrote it: one mark for the newest change of any kind (worked_on) and what changed (worked_how)."""
    s.conn.execute("DELETE FROM ema_link_events WHERE kind IN ('resent', 'left_batch')")
    if how is not None:
        s.conn.execute("UPDATE ema_ar_items SET worked_how = ? WHERE last_action IS NOT NULL", (how,))
    for c in NEW_COLUMNS:
        s.conn.execute(f"ALTER TABLE ema_ar_items DROP COLUMN {c}")
    s.conn.commit()
    ema_reports.ensure_schema(s.conn)
    assert set(NEW_COLUMNS) <= {r[1] for r in s.conn.execute("PRAGMA table_info(ema_ar_items)")}


@pytest.mark.parametrize("how,day", [("action", 60), ("note,action", 60), ("note", 31), ("resubmitted", 31)])
def test_an_action_on_an_ar_loaded_before_keeps_its_day(store, ledger, tmp_path, how, day):
    _refused(store)
    _report(store, ledger, tmp_path, "Denied", 30)
    _ar_alone(store, ledger, tmp_path, 31, _ar("Denied"))
    _next(store, ledger, tmp_path, 60, "Initial Appeal Electronic")
    _as_an_older_build_left_it(store, how)
    assert _state(store, 61)["work"]["date"] == dd(day)


def _sends(s, today: int) -> list[tuple]:
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    return [(e["date"], e["source"]) for e in states.work_evidence(s.conn, f, today=dd(today)) if e["kind"] == "resubmitted"]


@pytest.mark.parametrize("statuses,seen", [
    ([("Denied", 31), ("Payment Pending", 60)], [(dd(60), "ar")]), ([("Resolved/Other", 31), ("Payment Pending", 60)], [(dd(60), "ar")]),
    ([("Denied", 31), ("Payment Pending", 60), ("Payment Pending", 90)], [(dd(60), "ar")]),         # (the mark says when)
    ([("Payment Pending", 31), ("Payment Pending", 60)], []), ([("Payment Pending", 31), ("Denied", 60)], []), ([("Payment Pending", 60)], [])])
def test_a_claim_sent_again_on_an_ar_loaded_before_is_seen_too(store, ledger, tmp_path, statuses, seen):
    _refused(store)
    _report(store, ledger, tmp_path, "Payment Pending", 30)
    for status, on in statuses:
        _ar_alone(store, ledger, tmp_path, on, _ar(status))
    _as_an_older_build_left_it(store)
    assert _sends(store, 91) == seen


@pytest.mark.parametrize("statuses,left", [
    ([("Batched for Printing", 31), ("Payment Pending", 60)], (dd(60), dd(31))), ([("Batched for Printing", 31), ("Batched for Printing", 60)], (None, None)),
    ([("Denied", 31), ("Payment Pending", 60)], (None, None))])
def test_a_claim_that_left_its_batch_on_an_ar_loaded_before_keeps_the_day(store, ledger, tmp_path, statuses, left):
    _refused(store)
    _report(store, ledger, tmp_path, "Payment Pending", 30)
    for status, on in statuses:
        _ar_alone(store, ledger, tmp_path, on, _ar(status))
    _as_an_older_build_left_it(store)
    got = store.conn.execute("SELECT left_batch_on, left_batch_after FROM ema_ar_items WHERE claim_id = ? AND cpt = '88305'", (F.claim_id(1),)).fetchone()
    assert tuple(got) == left, tuple(got)


def test_two_ars_of_one_day_loaded_before_show_no_change(store, ledger, tmp_path, monkeypatch):
    """The second file of a day corrects the first: nothing happened to the claim between them."""
    _refused(store)
    _report(store, ledger, tmp_path, "Payment Pending", 30)
    _ar_alone(store, ledger, tmp_path, 31, _ar("Denied"))
    monkeypatch.setattr(ema_reports, "_now", lambda: "2099-01-01T00:00:00+00:00")
    _ar_alone(store, ledger, tmp_path, 31, _ar("Payment Pending"))
    _as_an_older_build_left_it(store)
    assert _sends(store, 91) == []
    assert store.conn.execute("SELECT COUNT(*) FROM ema_ar_items WHERE resent_on IS NOT NULL OR left_batch_on IS NOT NULL").fetchone()[0] == 0


def test_two_production_reports_of_one_day_loaded_before_show_no_change(store, ledger, tmp_path, monkeypatch):
    """The same for the Production report: both statuses stand with the day they share."""
    _refused(store)
    _report(store, ledger, tmp_path, "Denied", 30)
    for reader in (ema_reports, ema_ledger):
        monkeypatch.setattr(reader, "_now", lambda: "2099-01-01T00:00:00+00:00")
    _report(store, ledger, tmp_path, "Payment Pending", 30)
    said = {tuple(r) for r in store.conn.execute("SELECT value, first_seen FROM ema_link_events WHERE kind = 'status' AND link = ?", (F.link_no(1),))}
    assert said == {("Denied", dd(30)), ("Payment Pending", dd(30))}, said
    _as_an_older_build_left_it(store)
    assert store.conn.execute("SELECT COUNT(*) FROM ema_link_events WHERE kind IN ('resent', 'left_batch')").fetchone()[0] == 0


@pytest.mark.parametrize("statuses,kept", [
    ([("Denied", 30), ("Payment Pending", 60)], [("resent", f"Denied|{dd(30)}", dd(60))]),
    ([("Payment Pending", 30), ("Denied", 60)], []),
    ([("Batched for Printing", 30), ("Payment Pending", 60)], [("left_batch", f"Batched for Printing|{dd(30)}", dd(60))])])
def test_a_claim_sent_again_on_a_production_report_loaded_before_is_seen_too(store, ledger, tmp_path, statuses, kept):
    _refused(store)
    for status, on in statuses:
        _report(store, ledger, tmp_path, status, on)
    _as_an_older_build_left_it(store)
    assert [tuple(r) for r in store.conn.execute("SELECT kind, value, first_seen FROM ema_link_events WHERE kind IN ('resent', 'left_batch')")] == kept


def test_the_days_are_worked_out_once(store, ledger, tmp_path):
    """A store that has the columns keeps what each report wrote there, whatever its marks say later."""
    _first(store, ledger, tmp_path)
    _next(store, ledger, tmp_path, 60, "Initial Appeal Electronic")
    store.conn.execute("UPDATE ema_ar_items SET worked_on = ?, worked_how = 'action' WHERE last_action IS NOT NULL", (dd(200),))
    store.conn.commit()
    ema_reports.ensure_schema(store.conn)
    assert store.conn.execute("SELECT action_on FROM ema_ar_items WHERE last_action IS NOT NULL").fetchone()[0] == dd(60)
