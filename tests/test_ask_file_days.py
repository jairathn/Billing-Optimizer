"""
Ask's file of a list (a Word document, a workbook, a CSV or a PDF) gives each item the day to act by that the Worklist's
export gives it, and a last day that is never a day gone by beside a window still open.

The file has two day columns, "Act by" and "Last day". Act by was our own target, whatever became of it, and Last day the
payer's own limit. Some plans take a corrected claim for months after their window to appeal closed, and others a dispute
long after their corrected-claim limit; since the rows name the last day of the item's own request (states.row_legal), the
file of Dec 31, 2026 listed a denial whose corrected claim can go until Apr 1, 2027 as "Act by 2026-08-08, Last day
2026-09-12": two days gone by, and nothing beside them that says what is open. A biller who works from the file passes over
it. The export's File by said Apr 1, 2027 for the same item.

Now Act by is the export's File by (api.file_by_day), and Last day is the payer's own limit while it is the later of the
two, else that same day. Ask's own queries read the store's columns, so what they are told of legal_deadline says that it
may be another request's limit, and which columns name the window still open.

Every claim, patient, payer and amount here is invented (tests/test_corrected_claim_limit_late's post-op visit and tests/
test_dispute_after_corrected_limit's surgery day), on the server's store file and on the serverless host's compact store
and dashboard copy.
"""
from __future__ import annotations

import csv
import io
import re

import pytest

from remitwatch import api_chat, ask_query
from tests.test_appeal_own_limit_row import _pin
from tests.test_late_started_step import _started
from tests.test_own_limit_on_the_pages import HOSTS, _of, _site, _world


def _days(got: dict, f: dict) -> tuple[str, str]:
    at = {k: got["columns"].index(k) for k in ("Act by", "Last day", "Code", "Claim ID")}
    mine = [r for r in got["rows"] if (r[at["Claim ID"]], r[at["Code"]]) == (f["patient_control_number"], f["procedure_code"])]
    assert len(mine) == 1, got["rows"]
    return mine[0][at["Act by"]], mine[0][at["Last day"]]


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("builder,day,started,act,last", [
    ("appeal", "2026-07-20", False, "2026-08-08", "2026-09-12"),
    ("appeal", "2026-08-20", False, "2026-09-12", "2026-09-12"),
    ("appeal", "2026-12-31", False, "2027-04-01", "2027-04-01"),
    ("appeal", "2026-12-31", True, "2027-04-01", "2027-04-01"),
    ("fix", "2026-05-01", False, "2026-05-31", ""),
    ("fix", "2026-07-15", False, "2027-04-06", "2027-04-06"),
], ids=["inside our target", "past it, inside the appeal's own last day", "open for a corrected claim only", "the same after a Started",
        "a corrected claim inside its limit", "open for a dispute only"])
def test_the_file_of_a_list_dates_an_item_as_the_export_does(host, builder, day, started, act, last, tmp_path, monkeypatch):
    """Both ways round, before and after a person's Started: the file's day to act by is the export's File by, and its last
    day is the item's own limit while it is ahead of that day, else the last day of the window still open."""
    _pin(monkeypatch, day)
    w = _world(host, tmp_path, builder)
    w.run(today=day)
    f = _of(w, builder)
    if started:
        f = _started(w, f, day)
    c, _page, _row = _site(w, host, tmp_path, monkeypatch, f, day)
    assert _days(api_chat._full_list({"list": "work_now"}), f) == (act, last)
    export = [r for r in csv.DictReader(io.StringIO(c.get("/api/findings.csv?view=worklist&status=open,in_progress").text))
              if (r["Claim ID"], r["Code"]) == (f["patient_control_number"], f["procedure_code"])]
    assert [r["File by"] for r in export] == [act], export


@pytest.mark.parametrize("host", HOSTS)
def test_asks_own_queries_are_told_whose_last_day_the_column_holds(host, tmp_path, monkeypatch):
    """The model writes its own SQL over the items where no page has a figure. It is told that legal_deadline may be a
    corrected claim's limit, later than the appeal's, and the columns that say which window is still open: each is one
    the store has."""
    _pin(monkeypatch, "2026-12-31")
    w = _world(host, tmp_path, "appeal")
    w.run(today="2026-12-31")
    said = ask_query.TABLES["findings"]
    assert "another request's" in said and "corrected claim's" in said, said
    have = {r[1] for r in w.store.conn.execute("PRAGMA table_info(findings)")}
    named = {"appeal_deadline", "legal_deadline", "closes_on", "late_kind", "late_until"}
    assert named <= have and all(re.search(rf"\b{c}\b", said) for c in named), said
