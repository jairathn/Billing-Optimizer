"""The insurer map's check, round 2 (rate audit item d): a surgery-center line whose office's state nothing tells.

The practice's offices are in two states, and either state's fee schedule prices a surgery center's repair at about 55
percent of the office figure (Indiana 54.7, Kentucky 56.2). Where nothing tells the office's state (no state on the claim's
837, no Medicare claim by the clinician that day, no EMA location, no state in the payer group's name), no surgery-center
line is held to the full office figure, which no surgery center is paid:
- a paid line the payer allowed either state's facility share of its office rate was priced at the facility, so it is held
  to that share and is not short (the map listed a line paid Kentucky's share $437.79 short of the $1,000.00 office rate,
  and the release before listed a line paid Indiana's share $452.58 short of it);
- a denied or never-answered line is sized at Kentucky's facility share ($562.21), as the release before sized it, and its
  basis says the office's state is not known and gives Indiana's share (the map sized it at $1,000.00, a sum no
  surgery-center claim can recover). Whether the lower of the two shares, or no size, should hold instead is the owner's
  to say.
The payer group here is its own rate base (Anthem-like commercial lines, no contract class), where the map must change no
item and no dollar against the release before. The one change is the line paid Indiana's share, no longer listed short.

Everything is invented: payer, payer id, claim ids and amounts. Both kinds of store: the server's file and the serverless
image held in memory."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.x12_837 import DDL as DDL_837, ensure_schema  # noqa: E402
from tests.test_plan_rates import claim, many, pcn, visit  # noqa: E402
from tests.test_sizes_and_rates import World, sv  # noqa: E402

PAYER = dict(payer="ANTHEM", payer_id="ANTTEST")
KY_SHARE, IN_SHARE = 56221, 54742          # the $1,000.00 office figure at either state's facility share


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def _world(tmp_path, kind) -> World:
    w = World(tmp_path, kind)
    w.remit(many(100, 25, "13132", "1500.00", "1000.00"), "20260420", **PAYER)     # the payer's office rate: $1,000.00
    return w


def _no_state_837(w: World, i: int) -> None:
    """The claim's 837: billed from a surgery center (place of service 24), naming no state."""
    w.store.conn.executescript(DDL_837)
    ensure_schema(w.store.conn)
    w.store.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, place_of_service, service_date) "
                         "VALUES (?, ?, '24', '2026-04-01')", (f"k837-{i}", pcn(i)))
    w.store.conn.commit()


@pytest.mark.parametrize("allowed", ["562.21", "547.42"])
def test_a_surgery_center_repair_paid_the_facility_share_is_not_listed_short_when_the_state_is_unknown(tmp_path, kind, allowed):
    """The remittance gives an office; the 837 says surgery center and names no state; the clinician sent Medicare nothing
    that day. Allowed Kentucky's facility share ($562.21) or Indiana's ($547.42): either way the payer priced it at the
    facility, so it is held to that share and no item is listed."""
    w = _world(tmp_path, kind)
    w.remit([visit(800, "13132", "1500.00", allowed)], "20260425", **PAYER)
    _no_state_837(w, 800)
    det = w.run(today="2026-06-15")
    line = next(x for x in det.lines if x.get("patient_control_number") == pcn(800))
    assert det._office_state(line) is None
    got = [(r["signal"], r["expected_cents"], r["shortfall_cents"]) for r in w.rows(f"patient_control_number='{pcn(800)}'")]
    assert got == [], got
    w.store.close()


def test_a_denied_surgery_center_repair_is_never_sized_at_the_office_rate(tmp_path, kind):
    """The remittance gives the surgery center (place of service 24), no 837 is on file, and nothing places the office:
    the denial is sized at Kentucky's facility share of the office rate, as before the map, and says why."""
    w = _world(tmp_path, kind)
    w.remit([claim(811, sv("13132", "1500.00", "0.00", None, "1", "CAS*CO*50*1500.00~"), "1500.00", "0.00", pos="24")],
            "20260425", **PAYER)
    w.run(today="2026-06-15")
    got = w.rows(f"patient_control_number='{pcn(811)}'")
    assert len(got) == 1, [(r["signal"], r["expected_cents"]) for r in got]
    assert got[0]["expected_cents"] == KY_SHARE, (got[0]["expected_cents"], got[0]["ev"].get("basis"))
    basis = got[0]["ev"]["basis"]
    assert "Kentucky's fee schedule facility share of it (56%)" in basis and "the office's state is not known" in basis, basis
    assert "Indiana's share is 55%" in basis, basis
    w.store.close()


def test_a_never_answered_surgery_center_repair_is_never_sized_at_the_office_rate(tmp_path, kind):
    """The 837 bills a repair from a surgery center (place of service 24) and names no state (read before the reader kept
    the states), the payer never answered, and nothing else places the office. It is sized at Kentucky's facility share of
    the office rate ($562.21), as the release before sized it."""
    w = _world(tmp_path, kind)
    c = w.store.conn
    c.executescript(DDL_837)
    ensure_schema(c)
    c.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, payer_name, payer_id, filing_indicator, "
              "bht_created, frequency_code, place_of_service, service_date, subscriber_id, billing_npi, total_charge_cents, "
              "line_count) VALUES ('k837-900', ?, 'ANTHEM', 'ANTTEST', '12', '2026-03-03', '1', '24', '2026-03-02', "
              "'M00000900', '1999999999', 150000, 1)", (pcn(900),))
    c.execute("INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, "
              "charge_cents, units, service_date) VALUES ('l837-900', 'k837-900', ?, 1, '13132', 150000, 1, '2026-03-02')",
              (pcn(900),))
    c.commit()
    w.run(today="2026-06-15")
    got = [(r["signal"], r["expected_cents"]) for r in w.rows(f"patient_control_number='{pcn(900)}'")]
    assert [s for s, _ in got] == ["NO_ANSWER"], got
    assert got[0][1] == KY_SHARE, got
    w.store.close()
