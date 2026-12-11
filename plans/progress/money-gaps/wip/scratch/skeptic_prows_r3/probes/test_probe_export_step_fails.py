"""Scratch probe (invented data only), expected to FAIL on list/prows at 99f013f: the worklist export says "What to do" by
the item's first problem while its "Kind of work" says what is due now, for items under a follow-up or a check first
(states.WORK_AGAIN). docs/OPERATIONS.md (this branch) says the trace's item's step is "never the appeal of its first denial"
and that the export says so. Run from a checkout's root:
python3 -m pytest -q -p no:cacheprovider -p tests.conftest --rootdir=. <this file>"""
from __future__ import annotations

import csv
import io

import pytest

from remitwatch import insights
from tests.test_selfcheck import add_item
from tests.test_work_again import _site


def _world(conn) -> None:
    add_item(conn, "F-bill-due", signal="SECONDARY_NOT_BILLED", category="denial", actionable="bill", carc=None, state_rule="follow_up_due",
             appeal_block="call", appeal_deadline="2027-03-01", shortfall_cents=2200, patient_control_number="ZZ00T0031C001",
             state_basis="Billed to Otherplan Health by a person on Oct 1, 2026; nothing from Otherplan Health by Nov 1, 2026: follow up")
    add_item(conn, "F-mn-touched", signal="DENIED_MEDICAL_NECESSITY", category="denial", actionable="appeal", carc="50",
             state_rule="touched_unsettled", appeal_block="check_first", appeal_deadline="2027-03-01", shortfall_cents=5500,
             patient_control_number="ZZ00T0033C001",
             state_basis="Nothing settled it by Jun 2, 2026. Something happened on this claim since Mar 28, 2026. Check it before working it.")


@pytest.fixture(params=["server", "serverless"])
def site(request, tmp_path, monkeypatch):
    return _site(request.param, tmp_path, monkeypatch, _world)


def test_the_exports_step_follows_the_kind_it_names(site):
    rows = {r["Claim ID"]: r for r in csv.DictReader(io.StringIO(site.get("/api/findings.csv?status=all&view=worklist").text))}
    bill, touched = rows["ZZ00T0031C001"], rows["ZZ00T0033C001"]
    assert bill["Kind of work"] == "Follow up with the payer"
    # the second payer was billed six weeks ago: the export must not say to send it the claim again
    assert bill["What to do"] != insights.SIGNAL_LABELS["SECONDARY_NOT_BILLED"][1], bill
    assert touched["Kind of work"] == "Check first"
    # the trace's item is a check first: never the appeal of its first denial
    assert not touched["What to do"].startswith("Appeal"), touched
