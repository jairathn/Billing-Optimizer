"""Second review: the Worklist's Export (and the one of "Contracts & underpayment") says of EVERY open drug question that nothing is left to do:
"Nothing to correct any more: every claim that carried J7777 at $0.00 to Medicare ... is past its last day.", beside $23,998.40 and a day to
file by that is ten months ahead. The page, the row and Ask ask "Did the practice buy the J7777 it billed at $1.00?".

The rows of a list carry no evidence. The export reads it only for the items appeals.step_reads_evidence names
(STEP_EVIDENCE_SIGNALS), and DRUG_TOKEN_CHARGE is not among them, so token_drug.step runs on an empty evidence: no claim, no charge."""
from __future__ import annotations

import csv
import io

from tests.test_a_drug_at_a_token_charge_and_at_its_price import (  # noqa: F401
    CLAIMS, DRUG, SIGNAL, _no_step_fails_quietly, _site, hosts, practice_day)


def _export(c, category: str) -> list[dict]:
    """The file the page's Export button brings (static/desk.js exportCsv: view=worklist with the list's own filters)."""
    text = c.get("/api/findings.csv", params={"view": "worklist", "category": category, "live": 1, "state": "todo", "status": "all"}).text
    return [r for r in csv.DictReader(io.StringIO(text)) if r["Code"] == DRUG and r["Kind of work"] == "For the owner"]


def test_the_worklist_export_asks_what_the_page_asks(tmp_path, monkeypatch, practice_day):
    db, fid = _site(tmp_path)
    for host, c in hosts(monkeypatch, db, tmp_path):
        row = c.get(f"/api/findings/{fid}").json()["finding"]["next_step"]
        assert "Did the practice buy" in row, (host, row)
        for category in (f"{CLAIMS},owner", "underpayment,owner"):          # the Worklist, and Contracts & underpayment (desk.js DESKS)
            mine = _export(c, category)
            # (filed by the day of the next of its claims to close, as the row and the panel say it: test_a_drug_question_closes_dose_by_dose)
            assert len(mine) == 1 and mine[0]["Amount ($)"] == "23998.40" and mine[0]["File by"] == "2027-03-20", (host, mine)
            assert mine[0]["What to do"] == row, (host, category, mine[0]["What to do"])
