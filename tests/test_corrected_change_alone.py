"""
The change a corrected claim makes, without how it is sent (story._corrected_change with tail=False; the release review's
story_export-4).

Two steps name the change alone: the one that checks the corrected-claim limit in a participation agreement before a
dispute ("If it has not passed, send the corrected claim (frequency 7) instead, then press Mark sent: <the change>") and
Medicare's new claim ("What the new claim fixes: <the change>"). The change was cut at "; resubmit as a corrected claim",
which dropped every condition written after it: "if the claim already did, a corrected claim changes nothing: let it go"
for a post-op visit with 24 (and the visits with 25 and 57), "if the note shows it was part of that surgery's own care, let
it go" for a missing 79. The biller sent a corrected claim identical to the original, the payer denied it again, and the
dispute that could still have worked was delayed. Only how the claim is sent is left out now.

The modifier 79 changes are the ones a practice reaches: a site preparation left without the 79 its graft carries, worked
past a plan's common corrected-claim limit, has the step that checks the agreement first name the change alone (the gate
review of the branch, r1left-9).

Every claim, patient, payer and amount here is invented (tests/test_corrected_claim_limit_late's post-op visit, tests/
test_global_period_79's graft, and their builders); each test runs on the server's store file and on the compact in-memory
store.
"""
from __future__ import annotations

import pytest

from remitwatch import states as S
from remitwatch import story
from tests.test_corrected_claim_limit_late import _item, _postop_visit
from tests.test_expected_amounts import KINDS, World
from tests.test_global_period_79 import PLAN, _graft_days
from tests.test_global_period_79 import _item as _graft_item

TODAY = "2026-07-20"


@pytest.mark.parametrize("kind", KINDS)
def test_the_change_alone_keeps_its_conditions_and_drops_only_how_it_is_sent(tmp_path, kind):
    """The post-op visit billed 99214-24 and denied as inside the excision's global period: the change alone keeps both of
    its let-go cases (a wound check, and a claim that already pointed the unrelated problem's diagnosis to the line), and
    leaves out only the frequency 7 and the original claim number, which the step that names it says itself."""
    w = World(tmp_path, kind)
    _postop_visit(w)
    w.run(today=TODAY)
    f = _item(w)
    fx = S.facts_of(w.store.conn, [f], today=TODAY)[f["finding_id"]]
    whole = story._corrected_change(f, fx)
    alone = story._corrected_change(f, fx, tail=False)
    assert "resubmit as a corrected claim" in whole and "resubmit as a corrected claim" not in alone, alone
    assert "frequency 7" not in alone and "original claim number" not in alone, alone
    assert alone.startswith("Read the visit note of Apr 1, 2026. If the visit was the earlier surgery's wound check"), alone
    assert alone.endswith("point it there; if the claim already did, a corrected claim changes nothing: let it go"), alone
    w.store.close()


@pytest.mark.parametrize("signal,tail,kept", [
    ("EM_BUNDLED_MOD25", "; if not, or if the claim already did, a corrected claim changes nothing: let it go", True),
    ("EM_BUNDLED_MOD57_MAJOR", "; if not, or if the claim already did, a corrected claim changes nothing: let it go", True),
    ("EM_BUNDLED_MOD57_MINOR", "; repeat every other line unchanged", False),
])
def test_each_change_keeps_what_follows_the_send_unless_it_is_how_to_send(signal, tail, kept):
    """The other visits' changes keep their let-go cases; "repeat every other line unchanged" is how the claim is sent, left
    out with it."""
    f = {"finding_id": "F1", "signal": signal, "procedure_code": "99214", "service_date": "2026-04-01", "modifiers": "57" if signal.endswith("MINOR") else "25,57",
         "evidence": '{"same_day_codes": ["11104"]}'}
    fx = {"item": f, "r835": {"rows": []}}
    whole = story._corrected_change(f, fx)
    alone = story._corrected_change(f, fx, tail=False)
    assert whole.endswith(tail), whole
    assert alone.endswith(tail) is kept and "resubmit as a corrected claim" not in alone, alone


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("line,signal,lead,end", [
    ({}, "DENIED_MISSING_MODIFIER", "Add modifier 79 to 15002, as 15220-79 on the same claim, which UHC Medicare Advantage paid",
     "; if the note shows 15002 was part of that surgery's own care, let it go"),
    ({"graft_mods": ""}, "PROCEDURE_BUNDLED", "CO-97 with M144 puts 15002 inside another surgery's global period",
     "; if it was part of that surgery's own care, let it go"),
    ({"line_mods": "79"}, "PROCEDURE_BUNDLED", "15002 already carries modifier 79", "; if it was part of that surgery's own care, let it go"),
    ({"line_mods": "58"}, "PROCEDURE_BUNDLED", "15002 already carries modifier 58",
     "as billed, or part of that surgery's own care, a corrected claim changes nothing: let it go"),
], ids=["79 left off", "no 79 on the claim", "billed with 79", "billed with 58"])
def test_the_modifier_79_changes_keep_their_let_go_case(tmp_path, kind, line, signal, lead, end):
    """A line denied as inside an earlier surgery's global period: whether the claim lacks the 79, carries it, or carries 58,
    the change alone still says when to let the line go, and names no way of sending it."""
    w = World(tmp_path, kind)
    _graft_days(w, PLAN, **line)
    w.run(today="2026-05-01")
    f = _graft_item(w)
    assert f["signal"] == signal, f["signal"]
    fx = S.facts_of(w.store.conn, [f], today="2026-05-01")[f["finding_id"]]
    whole, alone = story._corrected_change(f, fx), story._corrected_change(f, fx, tail=False)
    assert whole.endswith(end) and alone.endswith(end), alone
    assert alone.startswith(lead), alone
    assert "resubmit as a corrected claim" in whole and "resubmit" not in alone and "frequency 7" not in alone, alone
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_the_step_that_checks_the_agreement_first_says_when_to_let_the_line_go(tmp_path, kind):
    """Past the plan's common corrected-claim limit and inside its window to dispute, the step sends the corrected claim only
    where the agreement's own limit has not passed, and still says when to let the line go."""
    today = "2026-07-15"
    w = World(tmp_path, kind)
    _graft_days(w, PLAN)
    w.run(today=today)
    f = _graft_item(w)
    assert (f["signal"], f["state_rule"], f["late_kind"]) == ("DENIED_MISSING_MODIFIER", "open_late", "appeal"), f["state_basis"]
    steps = story.next_step(w.store.conn, f["finding_id"], today=today)["steps"]
    said = [s for s in steps if s.startswith("First check the corrected-claim limit in UHC Medicare Advantage's participation agreement.")]
    assert len(said) == 1, steps
    assert "send the corrected claim (frequency 7) instead, then press Mark sent: add modifier 79 to 15002, as 15220-79 on the same claim" in said[0], said[0]
    assert "if the note shows 15002 was part of that surgery's own care, let it go. If it has, file the dispute." in said[0], said[0]
    assert "original claim number" not in said[0], said[0]
    w.store.close()
