"""
A drug put on a claim at a cent a unit is no money owed.

The read of every claim on the billers' list, 24 Dec 2026: a drug the practice did not buy (the patient or a pharmacy
brought it) is reported beside its injection at a cent a unit, so 150 units carry $1.50. Refused, that line stood on Work
now with $0.00 and "send the authorization". It is not a small amount somebody should chase: the practice never asked for
the drug's price. The owner's decision stands beside it ("No dollar floor", 2 Dec 2026): a real charge is listed whatever
its size, so the rule reads the charge against the units, never the dollars alone.

Invented patients, claims and amounts only, on the file store and on the compact image.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import states
from tests import ema_fixtures as F
from tests import test_states as TS
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import P, S, _env, charge, item, later, ledger, line_key, ln, load, pay, remit  # noqa: F401

DRUG = "J2327"


def _item(s, tk, cents, **kw) -> None:
    item(s, **{**dict(signal="DENIED_AUTH", procedure_code=DRUG, billed_code=DRUG, charge_cents=cents, expected_cents=None,
                      shortfall_cents=0, line_key=line_key(s, tk), claim_key=f"{tk}-0", transaction_key=tk), **kw})


def _refused(s, cents, units, *, ounits=None, **kw) -> None:
    tk = remit(s, trace=F.check_no(1), paid_on="2026-03-28",
               claims=[{"pcn": F.claim_id(1), "received": "2026-03-05",
                        "lines": [ln(DRUG, cents / 100, 0, [("CO", "197", cents / 100)], units=units, ounits=ounits, lcn="1")]}])
    _item(s, tk, cents, **kw)


@pytest.mark.parametrize("cents,units", [(150, 150), (60, 60), (2, 2), (75, 150)],
                         ids=["150_units", "60_units", "two_units", "half_a_cent"])
def test_a_refused_drug_at_a_cent_a_unit_has_nothing_at_stake(store, cents, units):
    _refused(store, cents, units)
    x = TS.state(store)
    assert (x["work_state"], x["rule"]) == ("accepted", "nothing_at_stake"), (x["rule"], x["state_basis"])
    assert f"{units} units" in x["state_basis"] and "a cent a unit" in x["state_basis"], x["state_basis"]
    assert "If the practice did buy it, correct the charge" in x["state_basis"] and x["evidence"], x["state_basis"]


@pytest.mark.parametrize("cents,units,why", [(151, 150, "over a cent a unit"), (150, 1, "one unit at $1.50 is a price"),
                                             (1, 1, "one unit at a cent: the owner's list keeps it"), (4500, 3, "$15.00 a unit")],
                         ids=["over_a_cent", "one_unit", "one_cent", "a_real_price"])
def test_a_real_charge_is_listed_whatever_its_size(store, cents, units, why):
    _refused(store, cents, units)
    assert TS.state(store)["rule"] != "nothing_at_stake", why


def test_a_drug_a_payers_rate_gives_an_amount_is_worked(store):
    """The payer pays this drug: the charge is wrong, the money is not nothing."""
    _refused(store, 150, 150, expected_cents=9000, shortfall_cents=9000)
    assert TS.state(store)["rule"] != "nothing_at_stake"


def test_the_units_are_read_from_ema_where_the_remittance_gives_none(store, ledger, tmp_path):
    """The refusal says 0 units (paid units); EMA's line holds what was billed."""
    _refused(store, 150, 0)
    assert TS.state(store)["rule"] != "nothing_at_stake"
    svc = dt.date.fromisoformat(S)
    load(store, ledger, tmp_path, [
        charge(F.link_no(1), cpt=DRUG, amount=1.50, units=150.0, svc=svc, primary=P["bcbs"]),
        pay(F.link_no(1), F.check_no(1), 0, cpt=DRUG, svc=svc, posted=dt.date(2026, 3, 30), units=0), later()])
    assert TS.state(store)["rule"] == "nothing_at_stake"


def test_a_person_working_the_item_wins(store):
    _refused(store, 150, 150)
    TS.event(store, "F1", "manual", at="2026-04-10T10:00:00+00:00", frm="open", to="appealed")
    store.conn.execute("UPDATE findings SET status='appealed'")
    store.conn.commit()
    assert TS.state(store)["rule"] != "nothing_at_stake"


def test_the_day_matters_to_nothing_here(store):
    """The same answer months later: no window has to be open for a charge nobody owes."""
    _refused(store, 150, 150)
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    assert states.state_of(store.conn, f, today="2027-11-01")["rule"] == "nothing_at_stake"
