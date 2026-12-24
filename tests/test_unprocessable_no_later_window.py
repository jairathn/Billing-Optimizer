"""
A claim traditional Medicare returned as unprocessable (MA130) has one window: a new claim within a year of the service.

The read of the first 200 rows of the billers' list, 24 Dec 2026: a service was sent to Medicare as the second payer seven
times and refused each time as unprocessable (CO-16, MA130, N245), the last time a few days before a year had passed since
the service. Two months later it still stood near the top of the list, "Past its deadline, but the payer's dispute window
is open": states.windows gave it the 125 days Medicare allows to ask for a redetermination, counted from its newest answer.
MA130 says there is none: "no appeal rights are afforded because the claim is unprocessable". It is no initial determination
(42 CFR 405.926(s)), so nothing can be redetermined or reopened, and past the year no new claim is paid either (42 CFR
424.44): the money is lost, and a biller can do nothing with the row.

So such an item runs on the new claim's own limit alone. A denial Medicare did process (CO-50, no MA130) keeps its
redetermination and its reopening, and so does another payer's claim. Invented data only, on the file store and on the
compact image.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import states, story
from tests import ema_fixtures as F
from tests.test_follow_up_nothing_sent import MA130
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import item, line_key, ln, remit
from tests.test_story import _env, dashboard_copy, ledger  # noqa: F401  (fixtures, as the suite imports them)

D = dt.date
SERVICE = D(2025, 9, 10)
MEDICARE = "KY MEDICARE TEST"
REDETERMINATION = ("Medicare Part B: redetermination within 120 days of receipt of the remittance (42 CFR 405.942), which is presumed "
                   "received 5 days after its date (405.942(a)(1)), so the date shown is 125 days after the remittance")


def dd(n: int) -> str:
    return (SERVICE + dt.timedelta(days=n)).isoformat()


def _refused(store, *, answers: tuple = (20, 180, 355), rmk: tuple = ("MA130", "N245"), carc: str = "16", signal: str = "DENIED_MISSING_INFO",
             actionable: str = "correct_and_resubmit", deadline: str | None = None, basis: str = MA130, **kw) -> None:
    """Medicare refused the service on each day of `answers`; the item rests on the newest."""
    tk = None
    for i, n in enumerate(answers):
        tk = remit(store, trace=F.check_no(i + 1), paid_on=dd(n), payer=MEDICARE,
                   claims=[{"pcn": F.claim_id(1, sub=i + 1), "status": "2", "cfi": "MB", "received": dd(n - 7),
                            "lines": [ln("17110", 210, 0, [("CO", carc, 210)], svc=SERVICE.isoformat(), lcn="1", rmk=list(rmk))]}])
    item(store, signal=signal, category="denial", carc=carc, rarc=",".join(rmk), actionable=actionable, title="Denied", procedure_code="17110",
         billed_code="17110", charge_cents=21000, expected_cents=9900, shortfall_cents=9900, payment_date=dd(answers[-1]),
         service_date=SERVICE.isoformat(), payer_name=MEDICARE, payer_group="Medicare KY (CGS J15)", payer_kind="medicare",
         appeal_deadline=deadline or dd(365), deadline_basis=basis, line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk, **kw)


def _item(store) -> dict:
    return dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())


def _state(store, day: int) -> dict:
    return states.states_of(store.conn, [_item(store)], today=dd(day))["F1"]


def test_past_the_year_nothing_is_left_to_send_or_dispute(store):
    _refused(store)
    st = _state(store, 420)          # 65 days after the newest answer: inside the 125 days of a redetermination it does not have
    assert (st["work_state"], st["rule"]) == ("expired", "expired"), (st["rule"], st["state_basis"])
    assert st["closed_on"] == dd(365), st["closed_on"]
    assert "dispute" not in st["state_basis"] and "redetermination" not in st["state_basis"], st["state_basis"]


def test_inside_the_year_its_last_day_is_the_new_claims_own(store):
    _refused(store)
    st = _state(store, 360)
    assert (st["work_state"], st["rule"]) == ("work_now", "open"), (st["rule"], st["state_basis"])
    assert st["last_window"]["date"] == dd(365), st["last_window"]
    assert [(w["date"], w["own"]) for w in states.windows(_item(store))] == [(dd(365), True)]


@pytest.mark.parametrize("signal,carc,rmk", [("DENIED_CODING", "4", ("MA130",)), ("DENIED_MISSING_MODIFIER", "16", ("N822", "M123", "MA130"))])
def test_a_wrong_code_or_modifier_on_such_a_claim_is_not_reopened_either(store, signal, carc, rmk):
    """A clerical error Medicare answered is reopened within a year of the remittance; a claim it never processed is not."""
    _refused(store, signal=signal, carc=carc, rmk=rmk)
    assert {w["process"] for w in states.windows(_item(store))} == {"corrected"}, states.windows(_item(store))
    st = _state(store, 420)
    assert (st["work_state"], st["rule"]) == ("expired", "expired"), (st["rule"], st["state_basis"])


def test_a_denial_medicare_processed_keeps_its_redetermination(store):
    _refused(store, carc="50", rmk=("N115",), signal="DENIED_MEDICAL_NECESSITY", actionable="appeal", deadline=dd(355 + 120), basis=REDETERMINATION)
    st = _state(store, 420)
    assert (st["work_state"], st["rule"]) == ("work_now", "open"), (st["rule"], st["state_basis"])


def test_another_payers_remark_closes_nothing(store):
    """MA130 is Medicare's rule on Medicare's claim: a plan that prints it still hears a dispute of its answer."""
    _refused(store)
    f = dict(_item(store), payer_group="Anthem / BCBS", payer_kind="commercial", payer_name="BLUE CROSS TEST")
    assert "appeal" in {w["process"] for w in states.windows(f)}, states.windows(f)


@pytest.mark.parametrize("host", ["server", "dashboard copy"])
def test_the_drawer_offers_nothing_after_the_year(store, ledger, tmp_path, host):
    _refused(store)
    today = dd(420)
    if host == "server":
        out = story.explain(store.conn, "F1", ledger=ledger, today=today)
    else:
        st = _state(store, 420)
        store.conn.execute("UPDATE findings SET work_state=?, state_basis=?, state_rule=?, appeal_block=?, closes_on=? WHERE finding_id='F1'",
                           (st["work_state"], st["state_basis"], st["rule"], st["appeal_block"], st["last_window"]["date"]))
        store.conn.commit()
        mem = dashboard_copy(store, tmp_path)
        try:
            out = story.explain(mem.conn, "F1", today=today)
        finally:
            mem.close()
    assert out["state"]["work_state"] == "expired", out["state"]
    assert not [c for c in out.get("clocks") or [] if c["what"] in ("appeal", "reopening")], out.get("clocks")
    assert "redetermination" not in out["next_step"]["action"].lower(), out["next_step"]["action"]
