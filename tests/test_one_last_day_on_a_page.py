"""
One page, one last day (remitwatch/story.py: _one_day, _verdict_window, _next). The step, the day beside it and the sentence
above it name the day of the request the step asks for. After the first mending (tests/test_surgery_days.py), 64 of the pages
read by hand on 24 Dec 2026 still named two, for four reasons, one test each. Invented data only.
"""
from __future__ import annotations

import re

import pytest

from remitwatch import story
from tests import ema_fixtures as F
from tests.test_scoreboard_year import store  # noqa: F401
from tests.test_states import item, line_key, ln, remit
from tests.test_step_by_answer import HOSTS, HUM, dd, refused, told
from tests.test_step_of_every_refusal import posted
from tests.test_story import _env, ledger  # noqa: F401
from tests.test_surgery_days import day


def _days(text: str) -> set[str]:
    """The days a sentence says something can be done until."""
    return set(re.findall(r"(?:until|by|closes on|must go by) ([A-Z][a-z]{2} \d{1,2}, \d{4})", text))


@pytest.mark.parametrize("host", HOSTS)
def test_a_refusal_only_ema_saw_is_dated_by_the_claim_its_step_sends(store, ledger, tmp_path, host):
    """The step sends a corrected claim, which Humana takes for a year from the visit, and the page was dated by the dispute (33 pages)."""
    posted(store, ["17000"], "16", "M76")
    store.conn.execute("UPDATE findings SET appeal_deadline = ?", (dd(560),))
    out = told(store, ledger, tmp_path, host, dd(60))
    assert "send a corrected claim" in out["next_step"]["action"], out["next_step"]["action"]
    assert out["next_step"]["deadline"] == dd(365), out["next_step"]["deadline"]
    assert _days(out["verdict"]["sentence"]) == {day(dd(365))}, out["verdict"]["sentence"]


@pytest.mark.parametrize("host", HOSTS)
def test_a_refusal_only_ema_saw_that_is_open_late_never_names_the_day_that_passed(store, ledger, tmp_path, host):
    """Its own day has passed and the plan's longer limit has not: the page is dated by the longer one (it named the passed day)."""
    posted(store, ["17000"], "16", "M76")
    store.conn.execute("UPDATE findings SET appeal_deadline = ?, legal_deadline = ?", (dd(100), dd(250)))
    out = told(store, ledger, tmp_path, host, dd(300))
    late = (out["state"].get("late_window") or {}).get("date")
    assert late and late > dd(300), out["state"]
    assert out["next_step"]["deadline"] == late, (out["next_step"]["deadline"], late)


@pytest.mark.parametrize("host", HOSTS)
def test_a_payment_below_the_usual_rate_is_dated_by_the_first_answer_in_both_places(store, ledger, tmp_path, host, monkeypatch):
    """Paid short twice: the window to dispute counts from the first answer. The step said so and the sentence above it did not (8 pages)."""
    tk = None
    for n, d in ((1, 20), (2, 97)):
        tk = remit(store, trace=F.check_no(n), paid_on=dd(d), payer=HUM["payer_name"], claims=[
            {"pcn": F.claim_id(1), "status": "1", "cfi": "16", "received": dd(5), "pccn": f"PCN-{n}",
             "lines": [ln("17313", 900, 200, [("CO", "45", 700)], svc=dd(0), lcn="1", allowed=200)]}])
    item(store, signal="UNDERPAID_VS_OWN_RATE", category="underpayment", carc="45", carc_group="CO", rarc=None, actionable="appeal", title="Paid short",
         procedure_code="17313", billed_code="17313", charge_cents=90000, paid_cents=20000, expected_cents=50000, shortfall_cents=30000, payment_date=dd(97),
         service_date=dd(0), appeal_deadline=dd(645), deadline_basis="the plan's window to dispute", line_key=line_key(store, tk), claim_key=f"{tk}-0",
         transaction_key=tk, evidence={}, **HUM)
    real = story._clocks
    monkeypatch.setattr(story, "_clocks", lambda *a, **k: list(real(*a, **k)) + [
        {"what": "first denial of this service", "date": dd(568), "basis": "counted from the first answer"}])
    out = told(store, ledger, tmp_path, host, dd(400))
    assert out["next_step"]["deadline"] == dd(568), out["next_step"]["deadline"]
    assert day(dd(568)) in out["verdict"]["sentence"] and day(dd(645)) not in out["verdict"]["sentence"], out["verdict"]["sentence"]


@pytest.mark.parametrize("host", HOSTS)
def test_a_dispute_of_the_newest_answer_is_dated_by_it_in_both_places(store, ledger, tmp_path, host, monkeypatch):
    """Refused twice, and the step disputes the newest answer by that answer's own day: the sentence above it named the first refusal's
    earlier day (10 pages)."""
    refused(store, "17000", "96", "N115,N386", signal="DENIED_NONCOVERED", answers=(20, 97), deadline=dd(562))
    real = story._clocks
    monkeypatch.setattr(story, "_clocks", lambda *a, **k: list(real(*a, **k)) + [
        {"what": "first denial of this service", "date": dd(553), "basis": "counted from the first answer"}])
    out = told(store, ledger, tmp_path, host, dd(400))
    said, nx = out["verdict"]["sentence"], out["next_step"]
    assert nx["deadline"] == dd(562) and day(dd(562)) in nx["action"], (nx["deadline"], nx["action"])
    assert day(dd(553)) not in said and _days(said) <= {day(dd(562))}, said
