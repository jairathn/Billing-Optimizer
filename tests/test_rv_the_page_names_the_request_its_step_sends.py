"""
A refusal that says only "see the remark" (reason A1), with the remark that a modifier is missing (N822), at a commercial plan. The step now
says to send a corrected claim, whose usual 90 days end on May 31, and to dispute the denial by its own last day only where the claim was right.
The sentence above the step and the card on how to send it still speak of an appeal, and give it the corrected claim's day: "You can still
appeal until May 31, 2026", under a card headed "Reconsideration or first-level appeal", while the list, the export and the step's own words
have the appeal open until Sep 21. docs/OPERATIONS.md says the card and the step say the same. Invented data only.
"""
from __future__ import annotations

import csv
import datetime as dt
import io

import pytest

from tests.review3.r3helpers import clm, sv
from tests.test_dispute_after_corrected_limit import _send_site
from tests.test_expected_amounts import World, usual, who

ANTHEM = {"payer": "ANTHEM", "payer_id": "00660"}
CLAIM, TODAY = "CB0000977C017", "2026-05-04"


def _page(tmp_path, monkeypatch, kind) -> tuple[dict, dict, dict]:
    """(the item, its page, its row in the billers' export) after a whole analysis."""
    w = World(tmp_path, kind)
    w.remit(usual("J9190", "90.00", "60.00", 100, mods="JZ"), "20260320", **ANTHEM)
    w.remit([clm(CLAIM, "1", "90.00", "0.00", sv("J9190", "90.00", "0.00", 1, "CAS*CO*A1*90.00~LQ*HE*N822~", "20260302"), who=who(977),
                 payer_ctl="MC977A", dos="20260302")], "20260325", **ANTHEM)
    w.run(today=TODAY)
    f, = w.rows("patient_control_number=? AND COALESCE(stale,0)=0", CLAIM)
    assert (f["carc"], f["rarc"], f["work_state"]) == ("A1", "N822", "work_now"), f
    c = _send_site(w, "server" if kind == "file" else "serverless", tmp_path, monkeypatch, TODAY)
    row, = [r for r in csv.DictReader(io.StringIO(c.get("/api/findings.csv?view=worklist").text)) if r["Claim ID"] == CLAIM]
    page = c.get(f"/api/findings/{f['finding_id']}?story=1").json()
    assert "then send a corrected claim" in page["explain"]["next_step"]["action"], page["explain"]["next_step"]["action"]
    return f, page, row


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_the_day_of_the_corrected_claim_is_not_called_the_appeals(tmp_path, monkeypatch, kind):
    f, page, row = _page(tmp_path, monkeypatch, kind)
    said, step = page["explain"]["verdict"]["sentence"], page["explain"]["next_step"]
    appeal = dt.date.fromisoformat(f["appeal_deadline"]).strftime("%b %-d, %Y")
    # the item's own day is the appeal's, and so say the export and the step's last line
    assert row["File by"] == f["appeal_deadline"] and any("dispute the denial" in s and f"by {appeal}" in s for s in step["steps"]), (row, step["steps"])
    if "You can still appeal until" in said:
        assert f"You can still appeal until {appeal}" in said, (appeal, said)


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_the_card_sends_what_the_step_says(tmp_path, monkeypatch, kind):
    f, page, _row = _page(tmp_path, monkeypatch, kind)
    step, card = page["explain"]["next_step"], page["route_card"]
    assert card["deadline"] == step["deadline"], (card["deadline"], step["deadline"])
    assert (card["request_label"], card["sent_words"]) == ("Corrected claim", "a corrected claim"), (card["request_label"], card["deadline"], step["action"])


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_a_visit_that_went_out_with_its_modifiers_is_disputed_and_the_card_says_so(tmp_path, monkeypatch, kind):
    """The other way round. A visit within the follow-up days of a repair went out with 24 and 25, so nothing on the claim is to be corrected: the
    step disputes the denial, though a corrected claim could still go, by a day of its own. The card and the sentence above the step are the
    dispute's, with its day."""
    w = World(tmp_path, kind)
    w.remit(usual("99213", "210.00", "90.00", 200), "20260320", **ANTHEM)
    repair = sv("13101", "900.00", "400.00", 1, "CAS*CO*45*500.00~", "20260225")
    w.remit([clm("CB0000976C017", "1", "900.00", "400.00", repair, who=who(977), payer_ctl="MC976A", dos="20260225")], "20260318", **ANTHEM)
    lines = (sv("17110", "300.00", "120.00", 1, "CAS*CO*45*180.00~", "20260302")
             + sv("99213", "210.00", "0.00", 1, "CAS*CO*97*210.00~LQ*HE*N19~", "20260302", mods="24:25"))
    w.remit([clm(CLAIM, "1", "510.00", "120.00", lines, who=who(977), payer_ctl="MC977A", dos="20260302")], "20260325", **ANTHEM)
    w.run(today=TODAY)
    f, = w.rows("patient_control_number=? AND COALESCE(stale,0)=0", CLAIM)
    c = _send_site(w, "server" if kind == "file" else "serverless", tmp_path, monkeypatch, TODAY)
    page = c.get(f"/api/findings/{f['finding_id']}?story=1").json()
    step, card, appeal = page["explain"]["next_step"], page["route_card"], dt.date.fromisoformat(f["appeal_deadline"]).strftime("%b %-d, %Y")
    assert step["action"].startswith("If the visit note of Mar 2, 2026 shows a problem unrelated to the 13101 of Feb 25, 2026"), step["action"]
    assert f"dispute the denial with it by {appeal}. 99213 went out with 24 and 25, so the note is what answers it." in step["action"], step["action"]
    assert card["request_label"] != "Corrected claim" and card["deadline"] == f["appeal_deadline"], (card["request_label"], card["deadline"], f["appeal_deadline"])
    assert f"You can still appeal until {appeal}" in page["explain"]["verdict"]["sentence"], page["explain"]["verdict"]["sentence"]
