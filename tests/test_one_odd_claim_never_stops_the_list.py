"""
One claim whose records the rules trip over never stops the rest of the list (the past-date reruns of 1 Jan 2027: the site, set back to an
earlier day, met one claim whose patient's other days could be read in two ways; the rule stopped on it, and with it every other claim was
left without a state. On the live site the whole list would have stood still until somebody mended the rule).

- the two readings of the patient's other days stand together;
- an odd claim stands under Can't be checked and says to work it by hand; every other item has its state; the run's record says so;
- it makes no difference whether the claim's facts or its decision is what breaks;
- an item a person closed keeps the state it has on record;
- a fault that hits many items, or the store's own, still fails the step as a whole (safe mode then keeps the last good list).

Every patient, member number, claim, payer and amount is invented. Each test runs on the server's file store and on the compact in-memory
store the serverless cycle builds.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import answer_steps, detect, states, story  # noqa: E402
from remitwatch.detect import Detector  # noqa: E402
from tests.test_837_sends import _remits  # noqa: E402
from tests.test_features import svc  # noqa: E402
from tests.test_guard_jlm import KINDS, _store, clp  # noqa: E402

TODAY = "2026-05-20"


def _world(tmp_path, kind: str, n: int = 4):
    """n refused visits of n patients."""
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, [clp(f"CB00{10000 + i}C017", f"W55{i:05d}", svc("99213", "150.00", "0.00", None, "CAS*CO*50*150.00~"), charge="150.00")
                          for i in range(1, n + 1)], "20260410", payer="HUMANA", payer_id="61101")
    return s


def _run(s, run_id: str = "r1") -> Detector:
    d = Detector(s, run_id=run_id, today=TODAY)
    d.run()
    return d


def _items(s) -> dict[str, dict]:
    return {r["patient_control_number"][4:9]: dict(r) for r in s.query("SELECT * FROM findings WHERE COALESCE(stale, 0) = 0 AND signal LIKE 'DENIED%'")}


def _errors(s) -> list[dict]:
    return json.loads(s.conn.execute("SELECT value FROM meta WHERE key = ?", (detect.EMA_WIRING_KEY,)).fetchone()[0])["errors"]


@pytest.fixture
def lenient(monkeypatch):
    """As the sites run: the test suite's own switch makes every failed step raise."""
    monkeypatch.delenv("REMITWATCH_EMA_STRICT", raising=False)


def test_the_two_readings_of_the_patients_other_days_stand_together():
    day = lambda d: [f"2026-03-{d:02d}", [], "2026-04-02"]      # noqa: E731
    by_member = {"refused": [day(3)], "lines": ["L3"], "paid": []}
    by_person = {"refused": [day(5)], "lines": ["L5"], "paid": [day(1)], "kx": []}
    got = answer_steps.other_days({}, {"days": by_member, "sisters": by_person})
    assert got["refused"] == [day(3)] and got["lines"] == ["L3"], got           # the refused days and their lines are of one reading
    assert got["paid"] == [day(1)], got
    got = answer_steps.other_days({}, {"days": {"refused": [], "lines": [], "paid": [day(9)]}, "sisters": by_person})
    assert (got["refused"], got["lines"], got["paid"]) == ([day(5)], ["L5"], [day(9)]), got


@pytest.mark.parametrize("where", ["facts", "decision"])
@pytest.mark.parametrize("kind", KINDS)
def test_an_odd_claim_stands_under_cant_be_checked_and_the_rest_have_their_state(tmp_path, kind, where, lenient, monkeypatch):
    s = _world(tmp_path, kind)
    _run(s)
    was = {k: (r["work_state"], r["state_rule"]) for k, r in _items(s).items()}
    assert len(was) == 4 and {w for w, _r in was.values()} == {"work_now"}, was
    odd = _items(s)["10002"]["finding_id"]
    if where == "facts":
        real = states.facts_of
        monkeypatch.setattr(states, "facts_of", lambda conn, items, **kw: real(conn, _breaks(items, odd), **kw))
    else:
        real_decide = states.decide
        monkeypatch.setattr(states, "decide", lambda fx, t, conn=None: real_decide(_breaks([fx["item"]], odd) and fx, t, conn))
    _run(s, "r2")
    now = _items(s)
    assert {k: (r["work_state"], r["state_rule"]) for k, r in now.items() if k != "10002"} == {k: v for k, v in was.items() if k != "10002"}
    r = now["10002"]
    assert (r["work_state"], r["state_rule"]) == ("cant_check", states.ODD_RULE), r
    assert "could not work this claim out" in r["state_basis"] and "by hand" in r["state_basis"]
    assert r["closes_on"], "its last day stays on the row"
    assert any(e["step"] == "states_item" and e["error"] == "1 items, the first: TypeError" for e in _errors(s)), _errors(s)
    # the next run, with the rule mended, gives it its state back
    monkeypatch.undo()
    monkeypatch.delenv("REMITWATCH_EMA_STRICT", raising=False)
    _run(s, "r3")
    assert (_items(s)["10002"]["work_state"], _items(s)["10002"]["state_rule"]) == was["10002"]
    assert not any(e["step"] == "states_item" for e in _errors(s))


def _breaks(items: list[dict], odd: str) -> list[dict]:
    if any(f["finding_id"] == odd for f in items):
        raise TypeError("got multiple values for keyword argument 'lines'")
    return items


@pytest.mark.parametrize("kind", KINDS)
def test_what_a_step_after_the_decision_trips_over_costs_one_item_too(tmp_path, kind, lenient, monkeypatch):
    s = _world(tmp_path, kind)
    _run(s)
    odd = _items(s)["10003"]["finding_id"]
    real = Detector._payer_work_size
    monkeypatch.setattr(Detector, "_payer_work_size", lambda self, r, st, m: real(self, _breaks([r], odd)[0], st, m))
    _run(s, "r2")
    got = {k: r["work_state"] for k, r in _items(s).items()}
    assert got == {"10001": "work_now", "10002": "work_now", "10003": "cant_check", "10004": "work_now"}, got


def test_an_item_a_person_closed_keeps_its_state(tmp_path, lenient, monkeypatch):
    s = _world(tmp_path, "file")
    _run(s)
    odd = _items(s)["10001"]["finding_id"]
    s.conn.execute("UPDATE findings SET status = 'dismissed', work_state = 'accepted', state_rule = 'person', state_basis = 'Let go' WHERE finding_id = ?", (odd,))
    s.conn.commit()
    real_decide = states.decide
    monkeypatch.setattr(states, "decide", lambda fx, t, conn=None: real_decide(_breaks([fx["item"]], odd) and fx, t, conn))
    _run(s, "r2")
    r = s.query("SELECT * FROM findings WHERE finding_id = ?", (odd,))[0]
    assert (r["status"], r["work_state"], r["state_basis"]) == ("dismissed", "accepted", "Let go"), dict(r)


def test_a_fault_of_many_items_or_of_the_store_still_fails_the_step(tmp_path, lenient, monkeypatch):
    s = _world(tmp_path, "file", states.ODD_ITEMS + 3)

    def every(fx, t, conn=None):
        raise KeyError("a rule's own mistake")
    monkeypatch.setattr(states, "decide", every)
    _run(s)
    assert any(e["step"] == "states" for e in _errors(s)) and not any(r["state_rule"] == states.ODD_RULE for r in _items(s).values())

    def locked(fx, t, conn=None):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(states, "decide", locked)
    _run(s, "r2")
    assert any(e["step"] == "states" and "OperationalError" in e["error"] for e in _errors(s))


def test_the_pages_words_pass_one_odd_item_by(tmp_path, lenient, monkeypatch):
    s = _world(tmp_path, "file")
    _run(s)
    items = [r for r in _items(s).values()]
    odd = items[1]["finding_id"]
    real = states.facts_of
    monkeypatch.setattr(states, "facts_of", lambda conn, its, **kw: real(conn, _breaks(its, odd), **kw))
    told: list[Exception] = []
    said = dict(story.page_steps(s.conn, items, today=TODAY, trouble=told.append))
    assert set(said) == {r["finding_id"] for r in items} - {odd} and len(told) == 1, (said, told)
