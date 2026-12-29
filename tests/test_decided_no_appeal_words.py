"""
A decision not to appeal that EMA's billing note records beside other work, in Work now (states' decided_no_appeal), says
the same thing in every place a biller reads its step (the release review's story_export-3).

The row says "Decide by" its day and the drawer says "If that decision stands, Let go with that reason; if not, appeal by
...". The export's What to do and Ask's what_to_do gave the signal's own step, the appeal, so a biller working from the
export or Ask appealed a claim a person had decided not to appeal, without confirming the decision. Both now give the
drawer's sentence (insights.decided_no_appeal_step), with the day the row shows. The kind of work stays the signal's: it
is the work if the decision does not stand.

The gate review of the branch (r1left-3): the sentence gave the corrected-claim limit as the day to appeal. Between our
target and the appeal's own last day Ask and the item's What to do box read the stored row, whose last day is the
corrected-claim limit ("if not, appeal by Apr 1, 2027" beside "23 days left, last chance"). Past the appeal's own last day
the export, Ask and the box said to appeal by the corrected-claim limit, and the drawer to appeal by a target that had
passed; none named the corrected claim, the only thing that can still go. Now one sentence, worked out from the item's own
windows (insights.decided_no_appeal_step), names the work that can still go and its day in all four places, and the kind of
work in the lists is that work's (states.LATE_KIND_RULES).

Every claim, patient, payer and amount here is invented (tests/test_corrected_claim_limit_late's post-op visit, tests/
test_dispute_after_corrected_limit's surgery day, and EMA's reports in tests/ema_fixtures). Each test runs on the server's
store file and on the serverless host's compact store and dashboard copy.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json

import pytest

from remitwatch import insights, story
from tests import test_dispute_after_corrected_limit as surgery
from tests.test_appeal_own_limit_row import _due_cell, _pin
from tests.test_corrected_claim_limit_late import PLAN, VISIT, _item, _postop_visit
from tests.test_dispute_after_corrected_limit import _send_site, _surgery_day
from tests.test_expected_amounts import World

TODAY = "2026-07-20"            # inside our target for the appeal (Aug 8, 2026)
BASIS = "EMA's billing note records a decision not to appeal (first on the A/R of Jul 1, 2026)"
STEP = BASIS + ". If that decision stands, Let go with that reason; if not, appeal by Aug 8, 2026."


def test_the_words_are_the_drawers_and_only_for_the_decision_in_work_now():
    row = {"signal": "EM_BUNDLED_MOD24", "actionable": "appeal", "carc": "97", "payer_group": "Plan A", "payer_kind": "commercial",
           "appeal_deadline": "2026-08-08", "state_basis": BASIS}
    assert insights.decided_no_appeal_step(row, TODAY) == STEP
    assert insights.decided_no_appeal_step(dict(row, appeal_deadline=None), TODAY) == \
        BASIS + ". If that decision stands, Let go with that reason; if not, appeal it."
    assert insights.due_now("EM_BUNDLED_MOD24", "appeal", "97", "decided_no_appeal", BASIS, state="work_now", item=row, today=TODAY) == STEP
    # accepted: the person's decision stands and is no work; and any other rule keeps what it had
    assert insights.due_now("EM_BUNDLED_MOD24", "appeal", "97", "decided_no_appeal", BASIS, state="accepted", item=row, today=TODAY) == f"Nothing to do: {BASIS}."
    assert insights.due_now("EM_BUNDLED_MOD24", "appeal", "97", "open", BASIS, state="work_now", item=row, today=TODAY) is None


LEAD = BASIS + ". If that decision stands, Let go with that reason; if not, "
APPEAL = {"signal": "EM_BUNDLED_MOD24", "actionable": "appeal", "carc": "97", "payer_group": "Plan A", "payer_kind": "commercial",
          "appeal_deadline": "2026-08-08", "legal_deadline": "2026-09-12", "closes_on": "2027-04-01", "state_basis": BASIS}
FIX = dict(APPEAL, signal="DENIED_MISSING_MODIFIER", actionable="correct_and_resubmit", carc="16", appeal_deadline="2026-05-31",
           legal_deadline=None, closes_on="2027-04-06")
MEDICARE = {"payer_group": "Medicare", "payer_kind": "medicare"}


@pytest.mark.parametrize("row,today,want", [
    (APPEAL, "2026-08-08", "appeal by Aug 8, 2026."),
    (APPEAL, "2026-08-09", "appeal by Sep 12, 2026."),
    (APPEAL, "2026-09-12", "appeal by Sep 12, 2026."),
    (dict(APPEAL, late_kind="corrected", late_until="2027-04-01"), "2026-09-13",
     "send a corrected claim by Apr 1, 2027: the window to appeal closed on Sep 12, 2026."),
    # the row of the run before the appeal's own last day passed names no later window yet: the day, and what closed
    (APPEAL, "2026-09-13", "act by Apr 1, 2027: the window to appeal closed on Sep 12, 2026."),
    (dict(APPEAL, late_kind="corrected", late_until="2027-04-01"), "2027-04-02",
     "nothing can be sent any more: its last window closed on Apr 1, 2027."),
    # an appeal inside its payer's longer dispute window is still the appeal
    (dict(APPEAL, late_kind="appeal", late_until="2027-04-01"), "2026-09-13", "appeal by Apr 1, 2027."),
    # two later windows: the nearer one's work by its own day
    (dict(APPEAL, late_kind="corrected", late_until="2026-12-01"), "2026-09-13",
     "send a corrected claim by Dec 1, 2026: the window to appeal closed on Sep 12, 2026."),
    # the later window the run named closed since, and another is open: its day, never the closed one's work
    (dict(APPEAL, late_kind="corrected", late_until="2026-10-01"), "2026-10-02",
     "act by Apr 1, 2027: the window to appeal closed on Sep 12, 2026."),
    # a denial a corrected claim fixes: never "appeal by" its corrected-claim limit
    (FIX, "2026-05-01", "send the corrected claim by May 31, 2026."),
    (dict(FIX, late_kind="appeal", late_until="2027-04-06"), "2026-07-15",
     "dispute the payer's answer by Apr 6, 2027: the limit for a corrected claim passed on May 31, 2026."),
    # Medicare Part B takes no corrected claim: a reopening, or a new claim for one it returned
    (dict(FIX, **MEDICARE, deadline_basis="Medicare reopening of a clerical error, within one year of the remittance"), "2026-05-01",
     "ask Medicare for a reopening by May 31, 2026."),
    (dict(FIX, **MEDICARE, deadline_basis="returned as unprocessable (MA130): a new claim within one year of the service"), "2026-05-01",
     "send a new claim by May 31, 2026."),
    (dict(APPEAL, **MEDICARE, late_kind="reopening", late_until="2027-04-01"), "2026-09-13",
     "ask Medicare for a reopening (a clerical error only) by Apr 1, 2027: the window to appeal closed on Sep 12, 2026."),
    # no denial to appeal: the payer never answered, the claim never went out, the second payer was never billed
    (dict(APPEAL, signal="NO_ANSWER", actionable="appeal", carc=None), TODAY, "ask the payer where it stands by Aug 8, 2026."),
    (dict(APPEAL, signal="NOT_SENT", actionable="correct_and_resubmit", carc=None), TODAY, "send the claim by Aug 8, 2026."),
    (dict(APPEAL, signal="SECONDARY_NOT_BILLED", actionable="appeal", carc=None), TODAY, "bill the second payer by Aug 8, 2026."),
    (dict(APPEAL, signal="NOT_SENT", actionable="correct_and_resubmit", carc=None, late_kind="corrected", late_until="2027-04-01"),
     "2026-09-13", "send a corrected claim by Apr 1, 2027: the limit to file the claim passed on Sep 12, 2026."),
], ids=["our target's day", "past our target", "its own last day", "a corrected claim only", "no run since", "every window closed",
        "a longer dispute window", "two later windows", "a later window closed since the run", "a corrected claim's denial",
        "a dispute only", "a Medicare reopening", "a new claim to Medicare", "Medicare past its appeal", "never answered", "never sent",
        "second payer never billed", "past its filing limit"])
def test_the_sentence_names_the_work_that_can_still_go_and_its_day(row, today, want):
    assert insights.decided_no_appeal_step(row, today) == LEAD + want


def test_a_payer_that_takes_no_appeal_is_sent_a_corrected_or_new_claim():
    """Kentucky Medicaid takes no appeal of a claim denial (907 KAR 1:671): the sentence never says to appeal."""
    row = dict(APPEAL, payer_group="Medicaid KY", payer_kind="medicaid", payer_name="KENTUCKY MEDICAID TEST")
    from remitwatch import states
    assert states.no_appeal(row)
    assert insights.decided_no_appeal_step(row, TODAY) == LEAD + "send a corrected or new claim by Aug 8, 2026."


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_the_export_and_ask_give_the_decision_to_confirm_never_the_appeal(host, tmp_path, monkeypatch):
    """The post-op visit's denial, listed as an appeal, that EMA's billing note says not to appeal: the export's What to do and Ask's
    what_to_do say to confirm the decision and Let go, or to appeal by the day the row shows (Aug 8, 2026; in 19 days, as Ask says it),
    never the appeal alone."""
    from remitwatch import ask_items
    monkeypatch.setattr(ask_items, "mask_question", lambda t: (t, 0))
    _pin(monkeypatch, TODAY)
    w = World(tmp_path, "file" if host == "server" else "compact")
    _postop_visit(w)
    _noted(w, tmp_path, claim=VISIT, code="99214", charge=210, svc=dt.date(2026, 4, 1), posted=dt.date(2026, 5, 12), note=NOTES["no appeal rights"],
           on=dt.date(2026, 7, 1))
    w.run(today=TODAY)
    f = _item(w)
    assert (f["work_state"], f["state_rule"], f["appeal_deadline"]) == ("work_now", "decided_no_appeal", "2026-08-08"), f["state_basis"]
    STEP = f["state_basis"].rstrip(".") + ". If that decision stands, Let go with that reason; if not, appeal by Aug 8, 2026."
    got = ask_items._base(dict(f, evidence=json.loads(f["evidence"])), ())
    assert got["what_to_do"].endswith("Let go with that reason; if not, appeal by [in 19 days]."), got["what_to_do"]
    c = _send_site(w, host, tmp_path, monkeypatch, TODAY)
    table = [r for r in csv.DictReader(io.StringIO(c.get("/api/findings.csv?view=worklist").text))
             if r["Claim ID"] == f["patient_control_number"] and r["Code"] == "99214"]
    assert [(r["File by"], r["What to do"]) for r in table] == [("2026-08-08", STEP)], table


# EMA's billing notes that record the decision beside other work, or a payer's rule and no decision: a person reads them first
NOTES = {"decision and a call": "per payer rules no appeal, called payer 6/1", "no appeal rights": "no appeal rights"}
SHORT_PLAN = {"payer": "ANTHEM MEDICARE ADVANTAGE TEST", "payer_id": "AMATS"}      # appeal closed on our target's own day


def _noted(w: World, tmp_path, *, claim: str, code: str, charge: float, svc: dt.date, posted: dt.date, note: str, on: dt.date) -> None:
    """EMA's Production report shows the claim denied and open, and its A/R report the billing note, both read on `on`."""
    from remitwatch import ema_ledger as el
    from tests import ema_fixtures as F
    from tests.test_states import charge as billed
    from tests.test_states import later, load, pay
    ledger = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    link = F.link_no(1)
    load(w.store, ledger, tmp_path,
         [billed(link, cpt=code, amount=charge, svc=svc, status="Denied"),
          pay(link, F.check_no(1), 0, cpt=code, svc=svc, posted=posted, status="Denied"), later(posted=on + dt.timedelta(days=4))],
         ar_rows=[F.ar_row(claim=claim, link=link, svc=svc, cpt=code, current=charge, denial=charge, status="Denied", note=note, aging=on)])
    ledger.close()


def _read_everywhere(w: World, host: str, tmp_path, monkeypatch, f: dict, day: str) -> dict:
    """What every place a biller reads says of the item on `day`: Ask's item, the item's What to do box, the drawer's next
    step, and the export's row."""
    from remitwatch import ask_items
    monkeypatch.setattr(ask_items, "mask_question", lambda t: (t, 0))
    ask = ask_items._base(dict(f, evidence=json.loads(f["evidence"])), ())
    c = _send_site(w, host, tmp_path, monkeypatch, day)
    page = c.get(f"/api/findings/{f['finding_id']}?story=1").json()
    row = next(r for r in c.get("/api/findings?status=open,in_progress&limit=200").json()["items"] if r["finding_id"] == f["finding_id"])
    table = [r for r in csv.DictReader(io.StringIO(c.get("/api/findings.csv?view=worklist").text))
             if r["Claim ID"] == f["patient_control_number"] and r["Code"] == f["procedure_code"]]
    assert len(table) == 1, table
    return {"ask": ask["what_to_do"], "ask_kind": ask["kind_of_work"]["key"], "box": page["finding"]["next_step"],
            "drawer": page["explain"]["next_step"], "export": table[0], "row": _due_cell(row, day)}


@pytest.mark.parametrize("host", ["server", "serverless"])
@pytest.mark.parametrize("note", NOTES, ids=str)
@pytest.mark.parametrize("plan,day,days,want", [
    (PLAN, "2026-08-20", "[in 23 days]", "appeal by Sep 12, 2026."),
    (PLAN, "2026-09-20", "[in 193 days]", "send a corrected claim by Apr 1, 2027: the window to appeal closed on Sep 12, 2026."),
    (SHORT_PLAN, "2026-10-15", "[in 168 days]", "send a corrected claim by Apr 1, 2027: the window to appeal closed on Sep 7, 2026."),
], ids=["inside its own last day", "past it", "another plan past it"])
def test_a_real_note_gives_one_sentence_in_the_export_ask_the_box_and_the_drawer(host, note, plan, day, days, want, tmp_path, monkeypatch):
    """The review's cases by the real rule, on each host: EMA's note keeps the denial on Work now for a person. Between our
    target (Aug 8) and the appeal's own last day (Sep 12) every place says to appeal by Sep 12; past it, to send a corrected
    claim by Apr 1, 2027, and that the window to appeal closed. Its kind of work there is the corrected claim's, and the
    drawer is dated by that window and says what the corrected claim changes."""
    _pin(monkeypatch, day)
    w = World(tmp_path, "file" if host == "server" else "compact")
    _postop_visit(w, payer=plan)
    _noted(w, tmp_path, claim=VISIT, code="99214", charge=210, svc=dt.date(2026, 4, 1), posted=dt.date(2026, 5, 12), note=NOTES[note],
           on=dt.date(2026, 6, 5))
    w.run(today=day)
    f = _item(w)
    assert (f["work_state"], f["state_rule"]) == ("work_now", "decided_no_appeal"), (f["state_rule"], f["state_basis"])
    got = _read_everywhere(w, host, tmp_path, monkeypatch, f, day)
    end = "If that decision stands, Let go with that reason; if not, " + want
    assert got["export"]["What to do"].endswith(end), got["export"]
    assert got["box"].endswith(end), got["box"]
    assert got["drawer"]["action"].endswith(end), got["drawer"]["action"]
    late = "corrected" in want
    assert f"{'send a corrected claim' if late else 'appeal'} by {days}" in got["ask"], got["ask"]
    # the kind of work, the day and the change: the corrected claim's once only it can go
    assert (got["export"]["Kind of work"], got["ask_kind"]) == (("Fix and resubmit", "fix") if late else ("Appeal with the visit note", "note"))
    assert got["export"]["File by"] == ("2027-04-01" if late else "2026-09-12"), got["export"]
    if late:
        assert got["drawer"]["deadline"] == "2027-04-01", got["drawer"]["deadline"]
        assert any("If it does not stand: Read the visit note" in s and "frequency 7" in s for s in got["drawer"]["steps"]), got["drawer"]["steps"]
    else:
        assert not any("frequency 7" in s for s in got["drawer"]["steps"]), got["drawer"]["steps"]
        assert got["row"] is None or (got["row"]["l1"], got["row"]["l2"]) == ("Decide by Sep 12", "23 days left, last chance"), got["row"]


@pytest.mark.parametrize("host", ["server", "serverless"])
@pytest.mark.parametrize("day,days,want,kind", [
    ("2026-05-01", "[in 30 days]", "send the corrected claim by May 31, 2026.", ("Fix and resubmit", "fix")),
    ("2026-07-15", "[in 265 days]", "dispute the payer's answer by Apr 6, 2027: the limit for a corrected claim passed on May 31, 2026. The "
     "corrected-claim limit used here is not confirmed for this practice: check the participation agreement first, and if it allows a "
     "corrected claim later, send one instead.", ("Appeal with the visit note", "note")),
], ids=["inside the corrected-claim limit", "past it"])
def test_the_other_way_round_a_corrected_claims_denial_names_its_own_work(host, day, days, want, kind, tmp_path, monkeypatch):
    """A modifier denial a corrected claim fixes, at a plan whose dispute window runs later: the same note never says to
    appeal by the corrected-claim limit. Inside the limit it is the corrected claim, past it the dispute, by its own day."""
    _pin(monkeypatch, day)
    w = World(tmp_path, "file" if host == "server" else "compact")
    _surgery_day(w)
    _noted(w, tmp_path, claim=surgery.VISIT, code="99215", charge=260, svc=dt.date(2026, 3, 2), posted=dt.date(2026, 4, 8),
           note="per payer rules no appeal, called payer 4/20", on=dt.date(2026, 4, 24))
    w.run(today=day)
    f = surgery._item(w)
    assert (f["work_state"], f["state_rule"]) == ("work_now", "decided_no_appeal"), (f["state_rule"], f["state_basis"])
    got = _read_everywhere(w, host, tmp_path, monkeypatch, f, day)
    end = "If that decision stands, Let go with that reason; if not, " + want
    assert got["drawer"]["action"].endswith(end), got["drawer"]["action"]
    # the lists have no steps, so they also say what changes on the claim before anything goes out
    line = story.list_line(f, got["drawer"])
    assert got["export"]["What to do"] == got["box"] == line and line.startswith(got["drawer"]["action"] + " "), (got["box"], line)
    assert "Before anything goes out, add modifier 25 beside 57 on 99215, and keep 57" in line and "Add 25 for the same-day 17311" in line, line
    assert f"by {days}" in got["ask"], got["ask"]
    assert (got["export"]["Kind of work"], got["ask_kind"]) == kind
    assert got["drawer"]["deadline"] == got["export"]["File by"] == ("2026-05-31" if day < "2026-05-31" else "2027-04-06")


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_the_day_after_the_appeals_own_last_day_with_no_analysis_since_nothing_says_to_appeal(host, tmp_path, monkeypatch):
    """The serverless host analyses only when someone presses the button. The row the run of Aug 20 stored names no later
    window yet: on Sep 13 the export and the box say the day still open and that the window to appeal closed, and the
    drawer, which reads the windows as they are that day, names the corrected claim."""
    after = "2026-09-13"
    w = World(tmp_path, "file" if host == "server" else "compact")
    _postop_visit(w)
    _noted(w, tmp_path, claim=VISIT, code="99214", charge=210, svc=dt.date(2026, 4, 1), posted=dt.date(2026, 5, 12),
           note=NOTES["decision and a call"], on=dt.date(2026, 6, 5))
    w.run(today="2026-08-20")
    f = _item(w)
    assert (f["state_rule"], f["late_kind"]) == ("decided_no_appeal", None), f["state_basis"]
    _pin(monkeypatch, after)
    got = _read_everywhere(w, host, tmp_path, monkeypatch, f, after)
    closed = "by Apr 1, 2027: the window to appeal closed on Sep 12, 2026."
    assert got["export"]["What to do"].endswith("if not, act " + closed) and got["box"].endswith("if not, act " + closed), got["box"]
    assert got["drawer"]["action"].endswith("if not, send a corrected claim " + closed), got["drawer"]["action"]
    assert (got["export"]["File by"], got["drawer"]["deadline"]) == ("2027-04-01", "2027-04-01")


def test_a_rows_file_by_reads_the_items_own_last_day_whether_or_not_it_carries_its_evidence():
    """api.file_by_day on a row read whole (the item's page, Ask), whose column keeps the corrected-claim limit, gives the day
    it gives the list's row, which already carries the appeal's own last day (states.row_legal)."""
    from remitwatch import api
    whole = {"actionable": "appeal", "appeal_deadline": "2026-08-08", "legal_deadline": "2027-04-01", "closes_on": "2027-04-01",
             "evidence": json.dumps({"legal_route": {"process": "corrected", "date": "2027-04-01", "own_limit": "2026-09-12"}})}
    listed = {"actionable": "appeal", "appeal_deadline": "2026-08-08", "legal_deadline": "2026-09-12", "closes_on": "2027-04-01"}
    for day, want in (("2026-08-01", "2026-08-08"), ("2026-08-20", "2026-09-12"), ("2026-09-12", "2026-09-12"), ("2026-09-13", "2027-04-01"),
                      ("2027-04-02", "2027-04-01")):
        assert (api.file_by_day(whole, day), api.file_by_day(listed, day)) == (want, want), day
