"""The owner's decision of 7 Dec 2026: a payer's answer that the patient had no coverage on the date of service (PR-200,
a lapse in coverage; PR-26, before the coverage began; PR-27, after it ended) puts the service on the patient, and
RemitWatch cannot work it: nothing is recovered from a payer, and EMA bills the patient as it bills any patient balance.
So it leaves Work now (done, "moved to the patient", with the payer's answer as its proof). It refines decision 2 of
26 Nov for these three reasons only: another plan EMA holds as the claim's primary payer still gets the claim
(rebill_covering_payer, tests/test_guard_a_settled.py), and the other patient-group denials (PR-288, PR-49, PR-204) stay "bill the patient" until the
owner says otherwise. Invented data only, on both store kinds."""
from __future__ import annotations

import pytest

from tests.test_decisions import TODAY2, _ema_patient, _patient_denial, _state, sstore  # noqa: F401  (the fixture)


@pytest.mark.parametrize("reason", ["200", "26", "27"])
def test_no_coverage_on_the_date_is_the_patients_and_leaves_work_now(sstore, reason):
    _patient_denial(sstore, reason)
    st = _state(sstore)
    assert (st["work_state"], st["rule"]) == ("done", "patient_no_coverage"), st["state_basis"]
    assert "no coverage" in st["state_basis"] and f"PR-{reason}" in st["state_basis"]
    assert "nothing to recover from a payer" in st["state_basis"]


@pytest.mark.parametrize("reason", ["200", "27"])
def test_it_is_the_patients_even_where_ema_cannot_show_the_patients_side(sstore, reason):
    # with no Production report covering the visit, decision 2 made it "can't be checked": the payer's answer alone
    # settles it now, since nothing is asked of a payer
    _patient_denial(sstore, reason, covered=False)
    st = _state(sstore)
    assert (st["work_state"], st["rule"]) == ("done", "patient_no_coverage"), st["state_basis"]


@pytest.mark.parametrize("reason", ["288", "49", "204"])
def test_the_other_patient_group_denials_are_still_billed_to_the_patient(sstore, reason):
    _patient_denial(sstore, reason)
    st = _state(sstore)
    assert (st["work_state"], st["rule"]) == ("work_now", "bill_patient_denial"), st["state_basis"]


def test_a_patient_who_paid_keeps_the_rule_that_says_so(sstore):
    # EMA shows the patient paid and the line closed: the rule that already settles it (moved_to_patient) keeps its words
    _patient_denial(sstore, "200")
    _ema_patient(sstore, balance=0, pat_paid=15000)
    st = _state(sstore)
    assert st["work_state"] == "done" and st["rule"] != "patient_no_coverage", st["state_basis"]


def test_a_contractual_group_lapse_is_not_the_patients(sstore):
    # CO-200 is the practice's, never the patient's: decision 2's rule 8 is for the patient's group only
    _patient_denial(sstore, "200", group="CO")
    st = _state(sstore)
    assert st["rule"] != "patient_no_coverage", st["state_basis"]


def test_the_closure_is_counted_as_moved_to_the_patient(sstore):
    from remitwatch import results
    _patient_denial(sstore, "200")
    st = _state(sstore)
    f = {"work_state": st["work_state"], "status": "open", "state_basis": st["state_basis"], "state_rule": st["rule"]}
    assert results._closure({}, f, 0) == "patient"


@pytest.mark.parametrize("reason", ["200", "27"])
def test_its_verdict_cites_the_payers_answer(sstore, reason):
    # every verdict carries its proof: the remittance row that says the patient had no coverage that day
    from remitwatch import story
    _patient_denial(sstore, reason)
    v = story.explain(sstore.conn, "F1", today=TODAY2)["verdict"]
    assert v["state"] == "done" and v["rows"] and v["strength"] == "proven", v
    assert "no coverage" in v["sentence"] and f"PR-{reason}" in v["sentence"], v["sentence"]


def test_it_is_sized_at_what_the_payer_put_on_the_patient(sstore):
    # the payer put $120.00 on the patient (PR-200) and wrote $30.00 off (CO-45): the item is about the $120.00 moved to the
    # patient, as a bill to the patient would be, never the denial's modelled rate (the measure of 7 Dec: an item of
    # $2,349.09 on the patient fell to the claim's modelled $1,015.14 once done)
    from tests import ema_fixtures as F
    from tests.test_decisions import _production_covers
    from tests.test_states import item, ln, remit
    _production_covers(sstore)
    tk = remit(sstore, trace=F.check_no(1), paid_on="2026-03-28",
               claims=[{"pcn": F.claim_id(1), "received": "2026-03-05", "lines": [ln("99213", 150, 0, [("PR", "200", 120), ("CO", "45", 30)])]}])
    item(sstore, finding_id="F1", signal="CLAIM_DENIED_UNPAID", carc="200", line_key=f"{tk}-0-0", claim_key=f"{tk}-0", transaction_key=tk,
         expected_cents=9000, shortfall_cents=9000, appeal_deadline="2026-09-24",
         evidence={"carc_group": "PR", "archive_rule": {"rule": "pr_group_denials", "action": "raise_item", "strength": "proven"}})
    st = _state(sstore)
    assert (st["work_state"], st["rule"]) == ("done", "patient_no_coverage"), st["state_basis"]
    assert (st.get("size_cents"), st.get("size_by")) == (12000, "patient_share"), {k: st.get(k) for k in ("size_cents", "size_by")}


@pytest.mark.parametrize("kind", ["file", "compact"])
@pytest.mark.parametrize("reason", ["27", "200"])
def test_a_full_run_saves_the_item_at_what_the_payer_put_on_the_patient(tmp_path, kind, reason):
    """A full run on invented remittances: the payer's usual rate for 99214 is $117.60 (25 visits paid), and it denies a
    whole claim with no coverage that day, its $223.65 charge on the patient (PR-<reason>). A whole-claim denial is sized
    by the payer's usual rate ($117.60); this one is Done by patient_no_coverage and saved at $223.65, what the payer put
    on the patient, as its proof says (the measure of 7 Dec: the state's size was not saved for a done item, so an item of
    $2,349.09 on the patient read $1,015.14)."""
    from remitwatch.detect import Detector
    from tests.test_settled_elsewhere import ANTHEM, _add, _clp, _line, _store, _usual
    s = _store(tmp_path, kind)
    lapse = _clp("CB0000L01C017", "4", _line("0.00", f"CAS*PR*{reason}*223.65~"))
    _add(s, tmp_path, _usual("12", "117.60") + [lapse], "20261001", **ANTHEM)
    Detector(s, run_id="t1").run()
    rows = [dict(r) for r in s.query("SELECT signal, work_state, state_rule, shortfall_cents, expected_cents FROM findings "
                                     "WHERE patient_control_number='CB0000L01C017' AND COALESCE(stale,0)=0")]
    assert rows and all((r["work_state"], r["state_rule"]) == ("done", "patient_no_coverage") for r in rows), rows
    assert sum(r["shortfall_cents"] for r in rows) == 22365 and sum(r["expected_cents"] for r in rows) == 22365, rows
    s.close()
