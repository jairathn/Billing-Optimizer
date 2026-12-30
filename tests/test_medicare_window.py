"""
The owner, 29 Nov 2026, on a claim traditional Medicare denied that another payer then answered (Medicare's crossover to
Medicaid or a supplement, or the claim sent to another payer as the one that pays first): "Yes", keep it open while
Medicare's own window is open, even after the other payer answered and its own window closed.

So the other payer's answer never closes the item while Medicare's last window (the item's own last_window, the date the
store keeps as closes_on) is open: it is Work now under its own rule (medicare_open), routed like Medicare's own denial.
Once Medicare's window has closed, the other payer's answer is worked while its window is open, as before; then the item
expires on the later of the two windows. A Medicare denial whose reason says another payer is responsible, and every
first payer that is not Medicare itself (Medicare Advantage above all), keep the old rule: ask the owner before widening.

Every patient, claim, payer and amount is invented (the builders of tests/test_states.py).
"""
from __future__ import annotations

import pytest

from remitwatch import archive_rules, codes, states, story
from tests import ema_fixtures as F
from tests.test_states import _env, item, line_key, ln, remit  # noqa: F401  (_env: the readers' settings for every test)
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_story import plain

MEDICARE, MCARE = "KY MEDICARE TEST", "Medicare KY (CGS J15)"        # traditional Medicare (CGS)
MEDICAID, MCAID = "INDIANA MEDICAID TEST", "Medicaid IN"
PAY = "2026-03-28"              # Medicare's remittance, the denial
OWN = "2026-07-31"              # Medicare's redetermination window: 125 days after the remittance (42 CFR 405.942)
REOPEN = "2027-03-28"           # a Medicare reopening of a medical-necessity denial: one year after it (42 CFR 405.980)
MEDICAID_CLOSES = "2026-06-02"  # Medicaid IN's window to dispute its Apr 3 answer
MBASIS = codes.APPEAL_DEFAULTS["medicare"][1]


def state(s, today: str, fid: str = "F1") -> dict:
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone())
    return states.state_of(s.conn, f, today=today)


def medicare_denial(s, *, reason=("CO", "96"), signal="DENIED_NONCOVERED", crossover="INDIANA MEDICAID", rmk=("MA07",),
                    payer=MEDICARE, group=MCARE, kind="medicare", extra=()) -> str:
    """Medicare's $0 answer to the claim's line (its own remittance), with the crossover it says it made, and the item."""
    tk = remit(s, trace=F.check_no(1), paid_on=PAY, payer=payer, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": "2026-03-05", "crossover": crossover,
         "lines": [ln("99213", 150, 0, [(reason[0], reason[1], 150 - sum(a for _g, _r, a in extra)), *extra], lcn="1", rmk=rmk)]}])
    item(s, signal=signal, carc=reason[1], rarc=",".join(rmk) or None, payer_name=payer, payer_group=group, payer_kind=kind,
         payment_date=PAY, appeal_deadline=OWN, deadline_basis=MBASIS, line_key=line_key(s, tk), claim_key=f"{tk}-0", transaction_key=tk)
    return tk


def medicaid_answer(s, *, received="2026-03-31", paid_on="2026-04-03", status="4", reason=("CO", "208"), pcn=None,
                    payer=MEDICAID, cfi="MC") -> str:
    """The other payer's $0 answer to the same claim."""
    return remit(s, trace="T2", paid_on=paid_on, payer=payer, claims=[
        {"pcn": pcn or F.claim_id(1), "status": status, "cfi": cfi, "received": received,
         "lines": [ln("99213", 150, 0, [(reason[0], reason[1], 150)], lcn="1")]}])


# ----------------------------------------------------------------------------------------------- the owner's rule
def test_a_crossover_another_payer_denied_stays_open_until_medicares_own_window_closes(store):
    """The private copy's case: Medicare denied the line and sent the claim on to Indiana Medicaid itself (MA07, the
    crossover carrier on its remittance); Medicaid denied it for its own reason (CO-208) on Apr 3, and its window to
    dispute that closed on Jun 2. Medicare's own window is open until Jul 31: Work now until then, never expired on Jun 3."""
    medicare_denial(store)
    medicaid_answer(store)
    early = state(store, "2026-04-10")
    assert (early["work_state"], early["rule"]) == ("work_now", "medicare_open"), early["state_basis"]
    assert early["answer_window"]["date"] == MEDICAID_CLOSES and early["last_window"]["date"] == OWN
    assert "Medicaid IN's answer can be disputed until Jun 2, 2026" in early["state_basis"]
    for today in ("2026-06-03", "2026-07-20", OWN):
        st = state(store, today)
        assert (st["work_state"], st["rule"]) == ("work_now", "medicare_open"), (today, st["state_basis"])
        assert st["closed_on"] is None and st["appeal_block"] in (None, "check_first")
        assert "Medicare's denial still stands" in st["state_basis"] and "until Jul 31, 2026" in st["state_basis"]
        assert "can be disputed until" not in st["state_basis"]          # Medicaid's window has closed
    after = state(store, "2026-08-01")
    assert (after["work_state"], after["rule"]) == ("expired", "expired"), after["state_basis"]
    assert after["closed_on"] == OWN and after["closed_basis"] == MBASIS
    assert "Medicare's last window closed on Jul 31, 2026" in after["state_basis"]


def test_the_crossover_is_named_as_medicares_never_as_a_rebill_nobody_sent(store):
    """Nobody rebilled the claim: Medicare forwarded it. The evidence and the state say so (the old words said 'Rebilled to
    Medicaid IN', so a biller would look for a rebill that never happened)."""
    medicare_denial(store)
    medicaid_answer(store)
    st = state(store, "2026-06-15")
    assert "Rebilled" not in st["state_basis"]
    assert "Medicare KY (CGS J15) itself sent the claim on to Medicaid IN (a crossover)" in st["state_basis"]
    row = next(e for e in st["evidence"] if e.get("kind") == "resubmitted")
    assert row.get("crossover") is True and "Rebilled" not in row["text"]


@pytest.mark.parametrize("mark", ["MA07", "N89", "carrier", "status19"])
def test_each_crossover_mark_on_medicares_remittance_names_the_crossover(store, mark):
    """Medicare's remittance shows a crossover by the carrier it names (NM1*TT), its claim status 19, or a remark: MA07
    (forwarded to Medicaid) for a Medicaid plan, MA18 (to the supplemental insurer) for any other, N89 (to more than one)."""
    if mark == "status19":
        tk = remit(store, trace=F.check_no(1), paid_on=PAY, payer=MEDICARE, claims=[
            {"pcn": F.claim_id(1), "cfi": "MB", "received": "2026-03-05", "status": "19",
             "lines": [ln("99213", 150, 0, [("CO", "96", 150)], lcn="1")]}])
        item(store, signal="DENIED_NONCOVERED", carc="96", payer_name=MEDICARE, payer_group=MCARE, payer_kind="medicare",
             payment_date=PAY, appeal_deadline=OWN, deadline_basis=MBASIS, line_key=line_key(store, tk), claim_key=f"{tk}-0",
             transaction_key=tk)
    else:
        medicare_denial(store, crossover="INDIANA MEDICAID" if mark == "carrier" else None, rmk=() if mark == "carrier" else (mark,))
    medicaid_answer(store)
    st = state(store, "2026-06-15")
    assert (st["work_state"], st["rule"]) == ("work_now", "medicare_open")
    assert "(a crossover)" in st["state_basis"] and "Rebilled" not in st["state_basis"]


def test_a_supplemental_crossover_mark_does_not_name_a_medicaid_answer(store):
    """MA18 says Medicare forwarded the claim to the patient's supplemental insurer: a Medicaid plan's answer did not come
    on that crossover, so the words stay those of a claim the other payer received (and the rule still keeps it open)."""
    medicare_denial(store, crossover=None, rmk=("MA18",))
    medicaid_answer(store)
    st = state(store, "2026-06-15")
    assert (st["work_state"], st["rule"]) == ("work_now", "medicare_open")
    assert "(a crossover)" not in st["state_basis"]


def test_a_claim_billed_to_another_payer_as_the_first_payer_stays_open_too_and_is_named_a_rebill(store):
    """No crossover on Medicare's remittance: the practice sent a new claim to Medicaid as the payer that pays first.
    Medicare's denial (not a reason naming another payer) still stands while its window is open."""
    medicare_denial(store, crossover=None, rmk=())
    medicaid_answer(store, pcn=F.claim_id(1, sub=2), status="1", received="2026-04-20", paid_on="2026-04-24")
    st = state(store, "2026-07-01")
    assert (st["work_state"], st["rule"]) == ("work_now", "medicare_open"), st["state_basis"]
    assert "Rebilled to Medicaid IN" in st["state_basis"] and "(a crossover)" not in st["state_basis"]
    assert state(store, "2026-08-01")["work_state"] == "expired"


def test_a_medical_necessity_denial_stays_open_through_medicares_reopening_and_its_next_step_follows(store):
    """CO-50: the redetermination window closes Jul 31, a reopening (a clerical fix: a diagnosis) is open until Mar 28,
    2027. Before Jul 31 the route is Medicare's appeal; after it, the reopening's decision; expired after Mar 28, 2027."""
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY")
    medicaid_answer(store)
    st = state(store, "2026-06-15")
    assert (st["work_state"], st["rule"], st["route"]) == ("work_now", "medicare_open", "appeal"), st["state_basis"]
    assert "until Mar 28, 2027" in st["state_basis"]
    late = state(store, "2026-08-05")
    assert (late["work_state"], late["rule"], late["route"]) == ("work_now", "medicare_open", "decide")
    assert late["late_window"]["process"] == "reopening"
    assert state(store, REOPEN)["work_state"] == "work_now"
    gone = state(store, "2027-03-29")
    assert (gone["work_state"], gone["closed_on"]) == ("expired", REOPEN)
    assert "Medicare's last window closed on Mar 28, 2027" in gone["state_basis"]


def test_once_medicares_window_closed_the_other_payers_open_window_is_worked_as_before_then_the_later_one_closes_it(store):
    """The claim reached Medicaid late (received Jul 15, its answer Jul 20, so its window runs past Medicare's Jul 31):
    after Jul 31 its answer is worked as before (work_answered); the item expires the day after Medicaid's window, and that
    is the day it names."""
    medicare_denial(store, crossover=None, rmk=())
    medicaid_answer(store, pcn=F.claim_id(1, sub=2), status="1", received="2026-07-15", paid_on="2026-07-20")
    before = state(store, "2026-07-25")
    assert (before["work_state"], before["rule"]) == ("work_now", "medicare_open")
    aw = before["answer_window"]["date"]
    assert aw > OWN
    mid = state(store, "2026-08-05")
    assert (mid["work_state"], mid["rule"]) == ("work_now", "work_answered"), mid["state_basis"]
    end = states._add(aw, 1)
    gone = state(store, end)
    assert (gone["work_state"], gone["closed_on"]) == ("expired", aw)


def test_medicares_window_closed_before_the_other_payers_answer_closes_it_on_the_later_day(store):
    """Both windows closed: the item is lost on the later of the two, with that window's basis (the old words named the
    other payer's window, 58 days earlier on four of the private copy's items)."""
    medicare_denial(store)
    medicaid_answer(store)
    st = state(store, "2026-09-01")
    assert (st["work_state"], st["closed_on"], st["closed_basis"]) == ("expired", OWN, MBASIS)


# ----------------------------------------------------------------------------------------------- unchanged cases
WRONG_PAYER = sorted(archive_rules.WRONG_PAYER_CARCS | states.OTHER_PAYER_CARCS)


def test_the_wrong_payer_reasons_are_one_list_the_union_of_both():
    """One list for this rule: every reason either list says names another payer (a work injury, another party's liability and no-fault cover
    among them since 30 Dec 2026), and the misrouted-claim remark."""
    assert states.WRONG_PAYER_CARCS == archive_rules.WRONG_PAYER_CARCS | states.OTHER_PAYER_CARCS
    assert set(WRONG_PAYER) == {"19", "20", "21", "22", "24", "26", "27", "31", "32", "33", "109", "177", "200", "B9", "B11"}
    assert states.WRONG_PAYER_RARCS == frozenset({"N418"})


@pytest.mark.parametrize("carc", WRONG_PAYER)
def test_a_medicare_denial_that_names_another_payer_keeps_the_old_rule(store, carc):
    """Medicare said another payer is responsible (CO-109: not this contractor; CO-24: a managed care plan covers the
    patient; ...): the claim belongs elsewhere, and that payer's answer closes it once its window has closed."""
    medicare_denial(store, reason=("CO", carc), signal="DENIED_OTHER", crossover=None, rmk=())
    medicaid_answer(store, pcn=F.claim_id(1, sub=2), status="1", received="2026-04-01", paid_on="2026-04-03")
    st = state(store, "2026-06-15")
    assert st["rule"] != "medicare_open", st["state_basis"]
    # CO-B11 (sent on to the proper carrier) is not a denial at all: its own rule decides it before any answer is read
    assert st["work_state"] == ("cant_check" if carc == "B11" else "expired"), st["state_basis"]


def test_a_wrong_payer_reason_on_any_of_medicares_adjustments_or_a_misrouted_claim_remark_keeps_the_old_rule(store):
    medicare_denial(store, reason=("CO", "96"), crossover=None, rmk=(), extra=(("CO", "109", 50),))
    medicaid_answer(store, pcn=F.claim_id(1, sub=2), status="1", received="2026-04-01", paid_on="2026-04-03")
    assert state(store, "2026-06-15")["work_state"] == "expired"
    store.conn.execute("DELETE FROM findings")
    store.conn.commit()


def test_a_misrouted_claim_remark_keeps_the_old_rule(store):
    medicare_denial(store, reason=("CO", "16"), signal="DENIED_MISSING_INFO", crossover=None, rmk=("N418",))
    medicaid_answer(store, pcn=F.claim_id(1, sub=2), status="1", received="2026-04-01", paid_on="2026-04-03")
    assert state(store, "2026-06-15")["work_state"] == "expired"


def test_a_medicare_advantage_denial_keeps_the_old_rule(store):
    """Medicare Advantage is not Medicare itself: the owner's 'Yes' covers traditional Medicare only."""
    medicare_denial(store, payer="HUMANA TEST", group="Humana Medicare Advantage", kind="medicare_advantage", crossover=None, rmk=())
    medicaid_answer(store, pcn=F.claim_id(1, sub=2), status="1", received="2026-04-01", paid_on="2026-04-03")
    st = state(store, "2026-06-15")
    assert (st["work_state"], st["closed_on"]) == ("expired", MEDICAID_CLOSES), st["state_basis"]


def test_railroad_medicare_is_medicare_itself(store):
    medicare_denial(store, payer="RAILROAD MEDICARE TEST", group="Railroad Medicare")
    medicaid_answer(store)
    assert state(store, "2026-06-15")["rule"] == "medicare_open"


def test_medicares_own_later_answer_is_worked_as_before(store):
    """Medicare answered the claim again itself: not another payer's answer, so nothing changes."""
    medicare_denial(store, crossover=None, rmk=())
    remit(store, trace="T3", paid_on="2026-05-01", payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1, sub=2), "cfi": "MB", "received": "2026-04-20", "status": "1",
         "lines": [ln("99213", 150, 0, [("CO", "96", 150)], lcn="1")]}])
    st = state(store, "2026-06-15")
    assert st["rule"] != "medicare_open"


# ----------------------------------------------------------------------------------------------- what a person sees
def test_the_verdict_and_next_step_point_to_medicares_appeal(store):
    """The verdict says Medicare's denial still stands and until when; the next step is Medicare's redetermination
    (CGS takes no faxed redeterminations: its portal or mail), dated by Medicare's window, never Medicaid's."""
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY")
    medicaid_answer(store)
    out = story.explain(store.conn, "F1", ledger=None, today="2026-06-15")
    plain(out)
    assert out["verdict"]["sentence"].startswith("Work now:") and "Medicare's denial still stands" in out["verdict"]["sentence"]
    ns = out["next_step"]
    assert ns["route"] == "appeal" and "Medicare KY (CGS J15)" in ns["action"] and "Medicaid IN" not in ns["action"]
    assert ns["deadline"] == OWN
    assert "fax_payer" not in ns["buttons"] and "build_packet" in ns["buttons"]
    assert any("redetermination" in s_ for s_ in ns["steps"])


def test_the_reopening_step_after_the_redetermination_window(store):
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY")
    medicaid_answer(store)
    out = story.explain(store.conn, "F1", ledger=None, today="2026-08-05")
    plain(out)
    assert out["next_step"]["route"] == "decide" and out["next_step"]["deadline"] == REOPEN


def test_the_expired_item_names_medicares_window(store):
    medicare_denial(store)
    medicaid_answer(store)
    out = story.explain(store.conn, "F1", ledger=None, today="2026-08-01")
    plain(out)
    assert "Jul 31, 2026" in out["next_step"]["action"] and "Jun 2, 2026" not in out["next_step"]["action"]
