"""
Verification of the second review's "beyond Medicare" findings on wip/medicare-window (46e60b2), each with its own test.

Every patient, claim, payer and amount is invented (the builders of tests/test_states.py and tests/test_medicare_window.py,
the store fixture of tests/test_scoreboard_year.py: the file store and the compact image).
"""
from __future__ import annotations

import datetime as dt

from remitwatch import routes, states, story
from tests import ema_fixtures as F
from tests.test_medicare_window import MCARE, MEDICARE, medicaid_answer, medicare_denial
from tests.test_scoreboard_year import store  # noqa: F401  (the file store and the compact image)
from tests.test_states import _env, adj, charge, denied, item, later, line_key, ln, load, pay, remit  # noqa: F401
from tests.test_states import ledger  # noqa: F401
from tests.test_states import store as file_store  # noqa: F401  (the file store alone, for EMA's readers)

D = dt.date


def live(s, today, fid="F1"):
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone())
    return states.state_of(s.conn, f, today=today)


def store_states(s, today):
    """Write each item's state as the detection run's save writes it (detect._set_states' columns)."""
    for f in [dict(r) for r in s.conn.execute("SELECT * FROM findings")]:
        st = states.state_of(s.conn, f, today=today)
        late = st.get("late_window") or {}
        s.conn.execute("UPDATE findings SET work_state=?, state_rule=?, state_basis=?, follow_up_on=?, appeal_block=?, closes_on=?, "
                       "late_until=?, late_kind=? WHERE finding_id=?",
                       (st["work_state"], st["rule"], (st.get("state_basis") or "")[:300] or None, st.get("follow_up_on"),
                        st.get("appeal_block"), (st.get("last_window") or {}).get("date"), late.get("date"), late.get("process"),
                        f["finding_id"]))
    s.conn.commit()


# ----------------------------------------------------------------------------------------------- finding mwr2-beyond-1
def test_v1_open_item_whose_target_passed_since_the_last_analysis_is_dated_by_its_open_window(store, tmp_path):
    """A medical-necessity denial by Testcare Health (CO-50, remittance Mar 28): the practice's target Apr 30, the payer's
    own dispute window later. The last analysis ran Apr 20 (Work now, rule open). On May 12 no analysis has run since; the
    newest data says Work now, open_late (the payer's window). The panel's step must not be dated by Apr 30 (passed)."""
    from tests.test_story import dashboard_copy
    tk = denied(store, reason=("CO", "50"), paid_on="2026-03-28", received="2026-03-05", payer="TESTCARE HEALTH", pccn="TC-CLAIM-1")
    item(store, signal="DENIED_MEDICAL_NECESSITY", carc="50", payer_name="TESTCARE HEALTH", payer_group="Testcare Health",
         payer_kind="other", payment_date="2026-03-28", appeal_deadline="2026-04-30", deadline_basis="our target",
         line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    store_states(store, "2026-04-20")
    assert tuple(store.conn.execute("SELECT work_state, state_rule FROM findings").fetchone()) == ("work_now", "open")
    now = live(store, "2026-05-12")
    assert (now["work_state"], now["rule"]) == ("work_now", "open_late"), now["state_basis"]
    late = now["late_window"]["date"]
    assert late > "2026-05-12"
    copy = dashboard_copy(store, tmp_path)
    got = {}
    try:
        for host, conn in (("store", store.conn), ("dashboard copy", copy.conn)):
            out = story.explain(conn, "F1", ledger=None, today="2026-05-12")
            got[host] = out
            ns = out["next_step"]
            print("\n", host, "| rule", out["state"]["rule"], "| differs", out["state"].get("stored_differs"), "| deadline", ns["deadline"],
                  "| appeal_ok", ns["appeal_ok"], "| route", ns["route"], "\n  ACTION:", ns["action"][:400], "\n  INSTR END:",
                  ns["instructions"][-160:], "\n  VERDICT:", out["verdict"]["sentence"][:500])
    finally:
        copy.close()
    for host, out in got.items():
        ns = out["next_step"]
        # the step is never dated by a day already past while a window is open (the item is Work now under it)
        assert ns["deadline"] and ns["deadline"] >= "2026-05-12", (host, ns["deadline"], ns["instructions"][-160:])
        assert ns["deadline"] == late, (host, ns["deadline"], late)


# ----------------------------------------------------------------------------------------------- finding mwr2-beyond-2
def test_v2_emas_late_posting_of_medicares_own_denial_is_not_a_new_medicare_answer(store, ledger, tmp_path):
    """Traditional Medicare (KY MEDICARE TEST, group Medicare KY) denied 99213 CO-96 on Mar 28 and crossed the claim over to
    Indiana Medicaid itself (MA07 and the crossover carrier on its remittance). Medicaid received it Apr 1 and denied it
    CO-208 on Apr 9. EMA posted Medicare's $0 remittance (its check number) and its CO-96 on Apr 4, a week after the
    remittance date, under an EMA payer name the codes put in Medicare KY's group. No redetermination was ever filed.
    Jun 20: Medicare's own window (Jul 31, 125 days from Mar 28) is open, so the item is Medicare's own denial still
    standing (medicare_open), dated Jul 31, never a "newer answer" from Apr 4 dated 125 days after the posting."""
    medicare_denial(store)                                  # CO-96, MA07, crossover carrier, Mar 28, appeal_deadline Jul 31
    medicaid_answer(store, received="2026-04-01", paid_on="2026-04-09")
    ema_name, posted = "KY MEDICARE PART B TEST", D(2026, 4, 4)
    load(store, ledger, tmp_path, [charge(F.link_no(1), status="Denied", payer=ema_name, primary=ema_name),
                                   pay(F.link_no(1), F.check_no(1), 0, payer=ema_name, posted=posted, primary=ema_name),
                                   adj(F.link_no(1), "CO-96", 150, payer=ema_name, posted=posted, primary=ema_name),
                                   later(posted=D(2026, 6, 1))])
    st_ = live(store, "2026-06-20")
    out = story.explain(store.conn, "F1", ledger=None, today="2026-06-20")
    ns = out["next_step"]
    print("\nSTATE:", st_["rule"], "| answered:", {k: (st_.get("answered") or {}).get(k) for k in ("date", "source", "group", "codes")},
          "\nBASIS:", st_["state_basis"], "\nSTEP:", ns["deadline"], ns["appeal_ok"], ns["route"], "\n  ", ns["action"][:400],
          "\n  STEPS:", ns["steps"][:3])
    assert st_["rule"] == "medicare_open", (st_["rule"], st_["state_basis"])
    assert "Medicare's denial still stands" in st_["state_basis"], st_["state_basis"]
    assert ns["deadline"] == "2026-07-31", (ns["deadline"], ns["action"])


def test_v2b_the_same_world_without_emas_posting_is_medicare_open(store):
    """Control: the same 835s with no EMA report are medicare_open, dated Jul 31 (so the EMA posting alone moves it)."""
    medicare_denial(store)
    medicaid_answer(store, received="2026-04-01", paid_on="2026-04-09")
    st_ = live(store, "2026-06-20")
    out = story.explain(store.conn, "F1", ledger=None, today="2026-06-20")
    assert st_["rule"] == "medicare_open", st_["state_basis"]
    assert out["next_step"]["deadline"] == "2026-07-31", out["next_step"]["deadline"]


# ----------------------------------------------------------------------------------------------- finding mwr2-beyond-3
def test_v3_medicare_msp_denial_works_the_right_payers_answer_until_its_window_closes(store):
    """Medicare denied 99213 CO-22 (another payer is primary, a wrong-payer reason: design point 5, the old rule) on Mar 28.
    The practice billed Testcare Health as the primary payer (a new claim, submission 2, received Apr 8), which denied it
    CO-50 on Apr 20. Medicare had answered its own claim again on Apr 14 with the same CO-22 (a reprocessing that changed
    nothing). The answer that matters is Testcare's: the item is worked on it until its window closes, never closed on
    Medicare's repeat."""
    medicare_denial(store, reason=("CO", "22"), signal="DENIED_OTHER", crossover=None, rmk=())
    remit(store, trace="T5", paid_on="2026-04-14", payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "status": "1", "cfi": "MB", "received": "2026-03-05",
         "lines": [ln("99213", 150, 0, [("CO", "22", 150)], lcn="1")]}])
    remit(store, trace="T6", paid_on="2026-04-20", payer="TESTCARE HEALTH", claims=[
        {"pcn": F.claim_id(1, sub=2), "status": "1", "cfi": "CI", "received": "2026-04-08",
         "lines": [ln("99213", 150, 0, [("CO", "50", 150)], lcn="1")]}])
    from remitwatch import codes
    assert "22" in getattr(states, "WRONG_PAYER_CARCS", states.OTHER_PAYER_CARCS)       # a reason naming another payer
    r = codes.appeal_rule("Testcare Health", "other")
    tc_window = max(d for d in (codes.window_end("2026-04-20", r), codes.legal_deadline("2026-04-20", r)) if d)
    assert tc_window > "2026-08-25", tc_window                 # Testcare's window to dispute its Apr 20 answer is open
    may = live(store, "2026-05-05")
    print("\nMAY:", may["work_state"], may["rule"], {k: (may.get("answered") or {}).get(k) for k in ("date", "group", "codes")},
          may.get("answer_window"), "\n  ", may["state_basis"])
    late = live(store, "2026-08-25")
    print("AUG 25:", late["work_state"], late["rule"], late.get("closed_on"), "| Testcare window", tc_window, "\n  ", late["state_basis"])
    assert (may.get("answered") or {}).get("group") == "Testcare Health", may.get("answered")
    assert (late["work_state"], late["rule"]) == ("work_now", "work_answered"), (late["work_state"], late.get("closed_on"), late["state_basis"])


# ----------------------------------------------------------------------------------------------- finding mwr2-beyond-4
def test_v4_card_and_step_for_another_payers_answer_carry_that_payers_own_facts(store):
    """No Medicare: Testcare Health denied 99213 CO-31 (patient not its member, claim number TC-ORIG-7) on Mar 28. The
    practice billed Blue Cross (a new claim, its claim number BC-NEW-55, received Apr 9), which denied it CO-50 on Apr 17.
    May 5: the item works Blue Cross's answer. The card asks Blue Cross about its own claim, and the step's facts that go
    to Blue Cross must be its own: its reason CO-50, never Testcare's CO-31, and never Testcare's claim number."""
    tk = denied(store, reason=("CO", "31"), paid_on="2026-03-28", received="2026-03-05", payer="TESTCARE HEALTH", pccn="TC-ORIG-7")
    item(store, signal="DENIED_OTHER", carc="31", payer_name="TESTCARE HEALTH", payer_group="Testcare Health", payer_kind="other",
         payment_date="2026-03-28", appeal_deadline="2026-09-24", deadline_basis="the payer's window", line_key=line_key(store, tk),
         claim_key=f"{tk}-0", transaction_key=tk)
    remit(store, trace="T7", paid_on="2026-04-17", payer="BLUE CROSS TEST", claims=[
        {"pcn": F.claim_id(1, sub=2), "status": "1", "cfi": "CI", "received": "2026-04-09", "pccn": "BC-NEW-55",
         "lines": [ln("99213", 150, 0, [("CO", "50", 150)], lcn="1")]}])
    out = story.explain(store.conn, "F1", ledger=None, today="2026-05-05")
    st_ = out["state"]
    print("\nSTATE:", st_["rule"], {k: (st_.get("answered") or {}).get(k) for k in ("date", "group", "codes", "claim_key")})
    card = routes.card(store.conn, "F1", explain=out, today="2026-05-05")
    ns = out["next_step"]
    print("CARD payer:", card and card.get("payer_group"), "\nCOPY ALL:\n", card and card.get("copy_all"))
    print("STEP:", ns["action"], "\nSTEPS:", ns["steps"])
    assert st_["rule"] == "work_answered" and st_["answered"]["group"] == "Anthem / BCBS", st_
    assert card["payer_group"] == "Anthem / BCBS" and "BC-NEW-55" in card["copy_all"], card.get("copy_all")
    # every fact the card hands Blue Cross is Blue Cross's own: its reason, never Testcare's
    assert "CO-31" not in card["copy_all"], card["copy_all"]
    have = next(s for s in ns["steps"] if s.startswith("Have ready"))
    assert ns["action"].startswith("Anthem / BCBS"), ns["action"]
    assert "TC-ORIG-7" not in have and "CO-31" not in have, have


def test_v1b_medicare_item_crossing_into_its_reopening_between_analyses_gets_the_reopening_step(store):
    """Traditional Medicare denied 99213 CO-50 on Mar 28 (no other payer): redetermination until Jul 31, a reopening of a
    clerical error until Mar 28, 2027. The last analysis ran Jul 20 (Work now, open, the redetermination). Aug 6, before
    the next analysis, the newest data says open_late (the reopening). The step must be the reopening's, dated by it,
    never a redetermination due Jul 31 (passed)."""
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY", crossover=None, rmk=())
    store_states(store, "2026-07-20")
    assert tuple(store.conn.execute("SELECT work_state, state_rule FROM findings").fetchone()) == ("work_now", "open")
    now = live(store, "2026-08-06")
    assert (now["work_state"], now["rule"]) == ("work_now", "open_late"), now["state_basis"]
    out = story.explain(store.conn, "F1", ledger=None, today="2026-08-06")
    ns = out["next_step"]
    print("\nV1B:", out["state"]["rule"], ns["route"], ns["deadline"], "\n  ", ns["action"][:300], "\n  ", ns["instructions"][-120:])
    assert ns["deadline"] == now["late_window"]["date"] == "2027-03-28", (ns["deadline"], ns["action"][:200])
    assert "reopening" in ns["action"].lower(), ns["action"]


def test_v1c_the_bulk_list_already_leaves_out_an_item_past_its_own_deadline(store):
    """The bulk list's rule reads the stored appeal_deadline: an item past it is off the bulk list on every version, so the
    appeal_ok difference changes nothing there (checks the reviewer's bulk claim)."""
    import os
    os.environ.setdefault("REMITWATCH_ALLOW_OPEN", "1")
    from remitwatch import api
    tk = denied(store, reason=("CO", "50"), paid_on="2026-03-28", received="2026-03-05", payer="TESTCARE HEALTH", pccn="TC-CLAIM-1")
    item(store, signal="DENIED_MEDICAL_NECESSITY", carc="50", payer_name="TESTCARE HEALTH", payer_group="Testcare Health",
         payer_kind="other", payment_date="2026-03-28", appeal_deadline="2026-04-30", deadline_basis="our target",
         line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    store_states(store, "2026-04-20")
    assert store.conn.execute(f"SELECT 1 FROM findings WHERE finding_id='F1' AND {api.BULK_RULE}", ("2026-04-20",)).fetchone()
    assert not store.conn.execute(f"SELECT 1 FROM findings WHERE finding_id='F1' AND {api.BULK_RULE}", ("2026-05-12",)).fetchone()


def test_v3b_emas_late_posting_of_an_msp_denial_never_replaces_the_right_payers_answer(store, ledger, tmp_path):
    """Medicare denied 99213 CO-22 (another payer is primary) on Mar 28. Working from the 835, the practice billed Testcare
    Health at once (a new claim, received Apr 2), which denied it CO-50 on Apr 20. EMA's posting of Medicare's $0 CO-22
    remittance came Apr 6 (a posting lag), under an EMA name in Medicare KY's group. No Medicare answer is newer than the
    Mar 28 one: the answer to work is Testcare's, open until its window closes."""
    from remitwatch import codes
    medicare_denial(store, reason=("CO", "22"), signal="DENIED_OTHER", crossover=None, rmk=())
    remit(store, trace="T8", paid_on="2026-04-20", payer="TESTCARE HEALTH", claims=[
        {"pcn": F.claim_id(1, sub=2), "status": "1", "cfi": "CI", "received": "2026-04-02",
         "lines": [ln("99213", 150, 0, [("CO", "50", 150)], lcn="1")]}])
    ema_name, posted = "KY MEDICARE PART B TEST", D(2026, 4, 6)
    load(store, ledger, tmp_path, [charge(F.link_no(1), status="Denied", payer=ema_name, primary=ema_name),
                                   pay(F.link_no(1), F.check_no(1), 0, payer=ema_name, posted=posted, primary=ema_name),
                                   adj(F.link_no(1), "CO-22", 150, payer=ema_name, posted=posted, primary=ema_name),
                                   later(posted=D(2026, 6, 1))])
    r = codes.appeal_rule("Testcare Health", "other")
    tc_window = max(d for d in (codes.window_end("2026-04-20", r), codes.legal_deadline("2026-04-20", r)) if d)
    may = live(store, "2026-05-05")
    aug = live(store, "2026-08-20")
    print("\nV3B MAY:", may["rule"], {k: (may.get("answered") or {}).get(k) for k in ("date", "source", "group", "codes")},
          "\nV3B AUG 20:", aug["work_state"], aug["rule"], aug.get("closed_on"), "| Testcare window", tc_window, "\n  ", aug["state_basis"])
    assert (may.get("answered") or {}).get("group") == "Testcare Health", may.get("answered")
    assert (aug["work_state"], aug["rule"]) == ("work_now", "work_answered"), (aug["work_state"], aug.get("closed_on"), aug["state_basis"])
