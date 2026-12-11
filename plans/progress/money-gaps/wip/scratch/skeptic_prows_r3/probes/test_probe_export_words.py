"""Scratch probe (invented data only): the worklist export's row for items under a follow-up or a check first: its kind, and
what its "What to do" column says. Run from a checkout's root with -p tests.conftest --rootdir=. -s"""
from __future__ import annotations

import csv
import io
import json

import pytest

from tests.test_selfcheck import add_item
from tests.test_work_again import _site


def _world(conn) -> None:
    add_item(conn, "F-bill-due", signal="SECONDARY_NOT_BILLED", category="denial", actionable="bill", carc=None, state_rule="follow_up_due",
             appeal_block="call", appeal_deadline="2027-03-01", shortfall_cents=2200, patient_control_number="ZZ00T0031C001",
             state_basis="Billed to Otherplan Health by a person on Oct 1, 2026; nothing from Otherplan Health by Nov 1, 2026: follow up")
    add_item(conn, "F-auth-note", signal="DENIED_AUTH", category="denial", actionable="appeal", carc="197", state_rule="note_unread",
             appeal_block="check_first", appeal_deadline="2027-03-01", shortfall_cents=4400, patient_control_number="ZZ00T0032C001")
    add_item(conn, "F-mn-touched", signal="DENIED_MEDICAL_NECESSITY", category="denial", actionable="appeal", carc="50",
             state_rule="touched_unsettled", appeal_block="check_first", appeal_deadline="2027-03-01", shortfall_cents=5500,
             patient_control_number="ZZ00T0033C001")


@pytest.fixture(params=["server", "serverless"])
def site(request, tmp_path, monkeypatch):
    return _site(request.param, tmp_path, monkeypatch, _world)


def test_export_words(site):
    text = site.get("/api/findings.csv?status=all&view=worklist").text
    for r in csv.DictReader(io.StringIO(text)):
        print("PROBE", json.dumps({k: r[k] for k in ("Claim ID", "Kind of work", "What to do", "File by")}))
