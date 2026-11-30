"""
Verification of the second review of the Medicare rule (wip/medicare-window at 46e60b2), lens "the biller's drawer": my own
invented cases for the findings mw2-1 to mw2-4, each written to fail on 46e60b2 only where the claim holds, with controls
that show what the rest of the code does for the same facts.

Every patient, claim, payer and amount is invented (the builders of tests/test_states.py, tests/test_medicare_window.py and
tests/test_medicare_window_review.py; the store fixture of tests/test_scoreboard_year: the file store and the compact image).
"""
from __future__ import annotations

import pytest

from remitwatch import codes, states, story
from tests import ema_fixtures as F
from tests.test_medicare_window import MCARE, MEDICARE, medicaid_answer, medicare_denial
from tests.test_scoreboard_year import store  # noqa: F401  (the file store and the compact image)
from tests.test_states import _env, ln, remit  # noqa: F401  (_env: the readers' settings for every test)

KY_CAID = "KENTUCKY MEDICAID TEST"      # Medicaid KY, fee-for-service (invented payer name)


def drawer(s, today, conn=None) -> dict:
    return story.explain(conn or s.conn, "F1", ledger=None, today=today)


def every_word(out: dict) -> str:
    """Every sentence the drawer shows: the story's rows and notes, the verdict, the next step with its steps, instructions
    and basis, and each clock's date and basis."""
    ns = out["next_step"]
    parts = [r.get("text") or "" for r in out["story"]["rows"]] + list(out["story"].get("notes") or [])
    parts += [out["verdict"]["sentence"], ns["action"], ns.get("instructions") or "", ns.get("basis") or ""] + list(ns["steps"])
    parts += [f"{c.get('what')} {states.day(c.get('date'))} {c.get('basis')}" for c in ns.get("clocks") or []]
    return "\n".join(parts)


def run_saves(s, today: str) -> None:
    """What a detection run on `today` saves on each item: the batch states_of the run calls, written as detect._set_states
    writes it (the state, its rule, its words cut to 300 characters, the last window, the late window)."""
    items = [dict(r) for r in s.conn.execute("SELECT * FROM findings")]
    for fid, st in states.states_of(s.conn, items, today=today).items():
        late = st.get("late_window") or {}
        s.conn.execute("UPDATE findings SET work_state=?, state_rule=?, state_basis=?, follow_up_on=?, appeal_block=?, closes_on=?, "
                       "late_until=?, late_kind=? WHERE finding_id=?",
                       (st.get("work_state"), st.get("rule"), (st.get("state_basis") or "")[:300] or None, st.get("follow_up_on"),
                        st.get("appeal_block"), (st.get("last_window") or {}).get("date"), late.get("date") or None,
                        late.get("process") if late.get("date") else None, fid))
    s.conn.commit()


# ----------------------------------------------------------------- mw2-1: Kentucky Medicaid's window is a corrected-claim window
def test_the_code_itself_says_kentucky_medicaid_takes_no_appeal_of_a_claim_denial():
    """The anchor (passes on 46e60b2): the code's own payer table gives Kentucky Medicaid fee-for-service no appeal of an
    ordinary claim denial (907 KAR 1:671); its denied claims are fixed by a corrected or new claim (907 KAR 1:673)."""
    ar = codes.appeal_rule("Medicaid KY", "medicaid")
    assert ar["no_appeal"] is True and "corrected or new claim" in (ar.get("no_appeal_step") or "")


@pytest.mark.parametrize("phase", ["appeal_open", "reopening_only", "both_closed"])
def test_kentucky_medicaids_corrected_claim_window_is_never_called_a_window_to_dispute(store, phase):
    """Medicare KY denied the line and crossed the claim over to Kentucky Medicaid itself (MA07, the carrier named);
    Kentucky Medicaid denied it CO-204 on Apr 6, 2026. Its open window (to Mar 2, 2027) is the corrected or new claim's,
    as the state's own answer_window says. The words must name it as that, never as a dispute: in the verdict while
    Medicare's redetermination is open (May 12, CO-96), in the reopening step (Sep 10, CO-50), and in the expired words."""
    reason, signal, today = {"appeal_open": (("CO", "96"), "DENIED_NONCOVERED", "2026-05-12"),
                             "reopening_only": (("CO", "50"), "DENIED_MEDICAL_NECESSITY", "2026-09-10"),
                             "both_closed": (("CO", "50"), "DENIED_MEDICAL_NECESSITY", "2027-03-30")}[phase]
    medicare_denial(store, reason=reason, signal=signal, crossover="KENTUCKY MEDICAID")
    medicaid_answer(store, payer=KY_CAID, reason=("CO", "204"), received="2026-04-01", paid_on="2026-04-06")
    out = drawer(store, today)
    st, ns = out["state"], out["next_step"]
    aw = st["answer_window"]
    assert st["answered"]["group"] == "Medicaid KY" and aw["date"] == "2027-03-02" and "corrected claim" in aw["what"], aw
    if phase == "appeal_open":
        assert st["rule"] == "medicare_open", st["state_basis"]
        said = out["verdict"]["sentence"]
    elif phase == "reopening_only":
        assert st["rule"] == "medicare_open" and ns["deadline"] == "2027-03-02", (st["rule"], ns["deadline"])
        assert "corrected or new claim" in (ns.get("basis") or "")     # the step's own deadline basis names the right process
        said = ns["action"]
    else:
        assert st["work_state"] == "expired" and st["closed_on"] == "2027-03-28", st["state_basis"]
        said = st["state_basis"]
    assert "Medicaid KY" in said and "Mar 2, 2027" in said, said
    assert "disput" not in said.lower(), said


# ----------------------------------------------------------------- mw2-2: the other payer's open window, dropped for CO-50
@pytest.mark.parametrize("reason,signal", [(("CO", "96"), "DENIED_NONCOVERED"), (("CO", "50"), "DENIED_MEDICAL_NECESSITY")])
def test_the_other_payers_open_window_is_named_in_the_drawer_whatever_medicares_reason(store, reason, signal):
    """Medicare's crossover reached Indiana Medicaid, which denied it CO-96 on Apr 10, 2026: its 60 days to dispute run to
    Jun 9. On May 1 both windows are open. Design point 2 (and docs/OPERATIONS.md section 8) name the other payer's
    window while it is open. CO-96 (the control) does; CO-50, whose words also name Medicare's reopening, must too."""
    medicare_denial(store, reason=reason, signal=signal)
    medicaid_answer(store, reason=("CO", "96"), received="2026-04-07", paid_on="2026-04-10")
    out = drawer(store, "2026-05-01")
    st = out["state"]
    assert st["rule"] == "medicare_open" and st["answer_window"]["date"] == "2026-06-09", st["state_basis"]
    # a form of the words that names it fits the 300 characters the state keeps: the crossover sentence left out
    without_crossover = st["state_basis"].split("; ", 1)[1].split("; Medicaid IN's answer can be disputed")[0]
    assert len(without_crossover + "; Medicaid IN's answer can be disputed until Jun 9, 2026") <= 300
    assert "Jun 9, 2026" in every_word(out), every_word(out)      # the drawer names Medicaid's open window somewhere
    assert "Jun 9, 2026" in out["verdict"]["sentence"], out["verdict"]["sentence"]


# ----------------------------------------------------------------- mw2-3: words stored in one phase, shown in the next
@pytest.mark.parametrize("where", ["store", "dashboard_copy"])
@pytest.mark.parametrize("case", ["medicare_appeal_closed", "other_payers_window_closed"])
def test_a_stored_medicare_open_verdict_never_says_a_window_that_closed_is_open(store, tmp_path, where, case):
    """The last analysis stored the item's words on May 20, 2026, true that day. Nothing has run since (Vercel analyses
    only on a press; a server only when data changed). The drawer, read later with the live rule still medicare_open, must
    not present a past date as a window still open: Medicare's redetermination ("open until Jul 31") read on Aug 5 (CO-50,
    its reopening left), or Medicaid's dispute window ("until Jun 2") read on Jun 15 (CO-96)."""
    if case == "medicare_appeal_closed":
        medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY")
        today, stale = "2026-08-05", "its window to appeal is open until Jul 31, 2026"
    else:
        medicare_denial(store)
        today, stale = "2026-06-15", "can be disputed until Jun 2, 2026"
    medicaid_answer(store)
    run_saves(store, "2026-05-20")
    rule, words = store.conn.execute("SELECT state_rule, state_basis FROM findings WHERE finding_id='F1'").fetchone()
    assert rule == "medicare_open" and stale in words, words                  # what the run of May 20 stored (true then)
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    live = states.state_of(store.conn, f, today=today)
    assert live["rule"] == "medicare_open" and stale not in live["state_basis"], live["state_basis"]    # the newest data
    conn, copy = store.conn, None
    if where == "dashboard_copy":
        from tests.test_story import dashboard_copy
        copy = dashboard_copy(store, tmp_path)
        conn = copy.conn
    try:
        out = drawer(store, today, conn)
        assert out["state"]["rule"] == "medicare_open"
        assert stale not in out["verdict"]["sentence"], out["verdict"]["sentence"]
    finally:
        if copy is not None:
            copy.close()


def test_control_an_item_whose_phase_changed_under_another_rule_is_shown_with_the_newest_words(store):
    """The control, as the fix of mwr2-beyond-1 has it: the same CO-50 denial with no crossover and no other payer's
    answer, stored as 'open' (act by Jul 31) on Jul 20 and read on Aug 5, when only Medicare's reopening is left
    (open_late). Same work state, a rule that moved with the date: the drawer shows the newest data's rule and words (the
    reopening), never the stored words of a window that closed, and no 'stored differs' sentence."""
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY", crossover=None, rmk=())
    run_saves(store, "2026-07-20")
    rule, words = store.conn.execute("SELECT state_rule, state_basis FROM findings WHERE finding_id='F1'").fetchone()
    assert rule == "open" and "Jul 31, 2026" in words, (rule, words)
    out = drawer(store, "2026-08-05")
    assert out["state"]["rule"] == "open_late" and not out["state"].get("stored_differs"), out["state"].get("rule")
    assert "On the newest data RemitWatch would say" not in out["verdict"]["sentence"], out["verdict"]["sentence"]
    assert "act by Jul 31" not in out["verdict"]["sentence"] and out["next_step"]["deadline"] == "2027-03-28", out["verdict"]["sentence"]


# ----------------------------------------------------------------- mw2-4: Medicare's own answer named as an answer to its crossover
@pytest.mark.parametrize("case", ["denied_again_after", "reversed_before", "paid_short_after"])
def test_medicares_own_answer_is_never_called_its_answer_to_the_crossover(store, case):
    """Medicare crossed the claim over to Indiana Medicaid (MA07, the carrier named), and Medicaid denied it CO-208 on
    Apr 3. Then Medicare answered its own claim again: a reversal and a new $0 answer on May 1, a reversal alone on Apr 1
    (the first review's sr-3 case), or a reversal and a $40 payment on May 1. The work row is the crossover; the answer
    worked is Medicare's own (sr-3). Medicare never received the crossover claim (Medicaid did), so the step must never
    say Medicare answered "the claim Medicare sent on (a crossover)"."""
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY")
    rev = {"pcn": F.claim_id(1), "status": "22", "cfi": "MB", "received": "2026-03-05",
           "lines": [ln("99213", -150, 0, [("CO", "50", -150)], lcn="1")]}
    if case == "reversed_before":
        remit(store, trace="T7", paid_on="2026-04-01", payer=MEDICARE, claims=[rev])
        medicaid_answer(store)
    else:
        medicaid_answer(store)
        again = ([ln("99213", 150, 0, [("CO", "50", 150)], lcn="1")] if case == "denied_again_after" else
                 [ln("99213", 150, 40, [("CO", "45", 100), ("PR", "2", 10)], lcn="1", allowed=50)])
        remit(store, trace="T7", paid_on="2026-05-01", payer=MEDICARE,
              claims=[rev, {"pcn": F.claim_id(1), "status": "1", "cfi": "MB", "received": "2026-03-05", "lines": again}])
    out = drawer(store, "2026-06-15")
    st, ns = out["state"], out["next_step"]
    assert st["rule"] == "work_answered" and (st.get("answered") or {}).get("group") == MCARE, (st["rule"], st["state_basis"])
    assert (st.get("work") or {}).get("crossover") is True, st.get("work")
    assert "the claim Medicare sent on (a crossover)" not in ns["action"], ns["action"]
