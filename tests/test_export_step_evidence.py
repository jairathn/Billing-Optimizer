"""
The Worklist export's "What to do" for an item whose step rests on its evidence (review of 11 Dec 2026). The export reads
the findings the lists read, and those rows carry no evidence: appeals.next_step, which names the step for a modifier
denial the payer paid as billed on its other lines (evidence paid_as_billed) and for a line that lacks only the 79 its
paid twin line carries (evidence global_79), never saw either. The export said "Add or correct the modifier the remark
names and resubmit as a corrected claim" for both, beside "Appeal with the visit note" for the first, while the drawer said
to ask for the line as billed, or to add the 79.

Now the export reads the evidence of the items whose step rests on it (appeals.STEP_EVIDENCE_SIGNALS), so its "What to do"
is the drawer's. Every claim, patient, payer and amount here is invented (the builders of the tests named); each test runs
through the export on the server's store and on the serverless host's dashboard copy.
"""
from __future__ import annotations

import csv
import io

import pytest

from remitwatch import appeals, insights
from tests.test_dispute_after_corrected_limit import _send_site
from tests.test_expected_amounts import World

HOSTS = ["server", "serverless"]
LABELS = {t["key"]: t["label"] for t in insights.WORK_TYPES}


def _export(c, claim_id: str) -> list[tuple]:
    rows = csv.DictReader(io.StringIO(c.get("/api/findings.csv?view=worklist").text))
    return [(r["Code"], r["Kind of work"], r["What to do"]) for r in rows if r["Claim ID"] == claim_id]


@pytest.mark.parametrize("host", HOSTS)
def test_a_denial_the_payer_paid_as_billed_is_asked_as_billed_in_the_export(host, tmp_path, monkeypatch):
    from tests.test_paid_as_billed_pattern import TODAY, VISIT, _item_world
    w = World(tmp_path, "file" if host == "server" else "compact")
    _item_world(w)
    w.run(today=TODAY)
    c = _send_site(w, host, tmp_path, monkeypatch, TODAY)
    assert _export(c, VISIT) == [("99215", LABELS["note"], appeals.AS_BILLED_NEXT)]


@pytest.mark.parametrize("host", HOSTS)
def test_a_line_lacking_the_79_its_paid_twin_carries_gets_the_79_in_the_export(host, tmp_path, monkeypatch):
    from tests.test_global_period_79 import DAY, PLAN, TODAY, _graft_days
    w = World(tmp_path, "file" if host == "server" else "compact")
    _graft_days(w, PLAN)
    w.run(today=TODAY)
    c = _send_site(w, host, tmp_path, monkeypatch, TODAY)
    assert _export(c, DAY) == [("15002", LABELS["fix"], appeals.GLOBAL_79_NEXT)]



@pytest.mark.parametrize("host", HOSTS)
def test_past_the_corrected_claim_limit_the_export_disputes_for_the_79(host, tmp_path, monkeypatch):
    """The same line once the plan's corrected-claim limit has passed: the export's dispute asks for the 79, never for the
    line as billed."""
    from tests.test_global_period_79 import DAY, LATE, PLAN, _graft_days
    w = World(tmp_path, "file" if host == "server" else "compact")
    _graft_days(w, PLAN)
    w.run(today=LATE)
    c = _send_site(w, host, tmp_path, monkeypatch, LATE)
    # (the plan's corrected-claim limit is not confirmed for this practice, and the words say so)
    assert _export(c, DAY) == [("15002", LABELS["note"], appeals.LATE_79_NEXT + " " + appeals.UNCONFIRMED_LIMIT_NEXT)]
