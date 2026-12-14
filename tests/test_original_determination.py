"""
A payer's reprocessing of the same claim never restarts a window that runs from its original determination.

The judge's reads of 11 Dec 2026: a payer whose dispute window runs from its original claim determination denied a visit
billed with modifier 25 on its first answer, then reprocessed the very same claim months later (the same payer claim
number, the same received date) and denied the visit again for another reason. Detection dated the item from the first
answer; the states counted the payer's dispute window from the first denial with the item's own reason only
(states.first_denial), found none (the reason had changed) and counted it from the reprocessing, so the item stayed on
Work now for months after every window had closed. The original determination is the claim's first answer, whatever its
reason: a reprocessing of that claim is not a new one.

A real later determination keeps its own window: a claim the payer received again (a new received date and claim number,
a corrected claim answered as a claim of its own), and a first answer that paid the service. Invented data only (the
builders of tests/test_states.py), on the file store and the compact image, with the drawer's next step.
"""
from __future__ import annotations

import datetime as dt

from remitwatch import states, story
from tests import ema_fixtures as F
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import item, ln, remit  # noqa: F401

PAYER, GROUP = "AETNA TEST", "Aetna"            # its window: 180 days of the initial claim decision
CODE = "99213"
VISIT = dt.date(2025, 2, 10)


def dd(n: int) -> str:
    return (VISIT + dt.timedelta(days=n)).isoformat()


FIRST, AGAIN = dd(23), dd(196)                  # the first answer; the payer's reprocessing of the same claim
OWN = dd(23 + 180)                              # the item's own deadline, counted from the first answer (detection's)
TODAY = dd(260)                                 # past that, inside 180 days of the reprocessing


def _world(s, *, same_claim: bool = True, first_paid: bool = False) -> None:
    """The visit's first answer (day 23: denied CO-97, or paid) and the payer's answer of day 196 (denied CO-B15): the same
    claim reprocessed (same claim number and received date), or with same_claim False a claim it received again on day 170
    under a new claim number. The item is the newest answer's, dated by detection from the first."""
    svc = VISIT.isoformat()
    first = ln(CODE, 160, 92, [("CO", "45", 68)], svc=svc, lcn="1", mods="25") if first_paid else \
        ln(CODE, 160, 0, [("CO", "97", 160)], svc=svc, lcn="1", mods="25")
    remit(s, trace=F.check_no(1), paid_on=FIRST, payer=PAYER,
          claims=[{"pcn": F.claim_id(1), "received": dd(9), "pccn": "PCC-ONE", "lines": [first]}])
    again = {"pcn": F.claim_id(1), "received": dd(9), "pccn": "PCC-ONE"} if same_claim else \
        {"pcn": F.claim_id(1), "received": dd(170), "pccn": "PCC-TWO", "freq": "7"}
    # a payment the reprocessing took back comes back first as its reversal (CLP02 22)
    back = [{"pcn": F.claim_id(1), "received": dd(9), "pccn": "PCC-ONE", "status": "22",
             "lines": [ln(CODE, -160, -92, [("CO", "45", -68)], svc=svc, lcn="1", mods="25")]}] if first_paid else []
    claims = back + [dict(again, lines=[ln(CODE, 160, 0, [("CO", "B15", 160)], svc=svc, lcn="1", mods="25")])]
    tk = remit(s, trace=F.check_no(2), paid_on=AGAIN, payer=PAYER, claims=claims)
    ck = f"{tk}-{len(claims) - 1}"
    item(s, signal="EM_BUNDLED_MOD25", category="bundling", carc="B15", actionable="appeal", procedure_code=CODE, billed_code=CODE,
         modifiers="25", charge_cents=16000, expected_cents=9200, shortfall_cents=9200, service_date=svc, payment_date=AGAIN,
         payer_name=PAYER, payer_group=GROUP, payer_kind="commercial", appeal_deadline=OWN,
         deadline_basis="Aetna: 180 calendar days of the initial claim decision", line_key=f"{ck}-0", claim_key=ck,
         transaction_key=tk)


def _state(s, today: str = TODAY) -> dict:
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    return states.state_of(s.conn, f, today=today)


def _dispute(s) -> list[str]:
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    fx = states.facts_of(s.conn, [f], today=TODAY)["F1"]
    return [w["date"] for w in states.windows(f, f["appeal_deadline"], f["deadline_basis"], fx) if w["what"] == "the payer's dispute window"]


def test_a_reprocessing_of_the_same_claim_never_restarts_the_window_from_the_original_determination(store):
    _world(store)
    assert _dispute(store) == [OWN]                         # 180 days from the first answer, not from the reprocessing
    st = _state(store)
    assert (st["work_state"], st["rule"]) == ("expired", "expired"), (st["work_state"], st["rule"], st["state_basis"])
    assert st["closed_on"] == OWN and st["last_window"]["date"] == OWN, (st["closed_on"], st["last_window"])
    # inside the window it is still worked, by the original determination's last day
    early = _state(store, dd(150))
    assert early["work_state"] == "work_now" and early["last_window"]["date"] == OWN, (early["work_state"], early["last_window"])
    nxt = story.next_step(store.conn, "F1", today=TODAY)
    assert nxt["route"] == "nothing" and nxt["action"].startswith("Nothing can be recovered"), nxt["action"]
    assert "counts as lost to the deadline" in nxt["action"] and nxt["expected_cents"] == 0, nxt["action"]


def test_a_claim_the_payer_received_again_is_a_determination_of_its_own(store):
    """A corrected claim the payer answered as a claim of its own (a new received date and claim number), with another
    reason: its own answer starts its window, as before."""
    _world(store, same_claim=False)
    assert _dispute(store) == [dd(196 + 180)]
    st = _state(store)
    assert st["work_state"] == "work_now" and st["last_window"]["date"] == dd(196 + 180), (st["work_state"], st["last_window"])


def test_a_first_answer_that_paid_the_service_starts_no_earlier_window(store):
    """The claim's first answer paid the visit; the payer's reprocessing denied it: the denial is the first $0 answer, so
    its window runs from it."""
    _world(store, first_paid=True)
    assert _dispute(store) == [dd(196 + 180)]
    assert _state(store)["work_state"] == "work_now"
