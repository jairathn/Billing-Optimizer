"""
Sweep fix 2 (the sweep of every item on the billers' Work now, 2 Dec 2026): items already handled that the rules missed.
No item on Work now may already be worked, paid or settled, and nothing that truly needs work may leave it.

  P1  a person's clean-up of denied lines in EMA (one reason, the whole charge of many patients' unpaid lines, weeks after
      the payer's answer) is that person's decision, never a bulk posting nobody decided (settled.batch_days);
  P2  a whole denied line a person wrote off is a person's decision at any size, never a small-balance clean-up;
  P3  a second payer's share the patient's spending account paid through the first payer (PR-187): an open item an earlier
      release raised leaves the list as done, with its proof, never kept by the self-check;
  P4  money a remittance added to a line and took back on the same remittance (PLB WO): nothing to post;
  P5  a claim filed late, shown by EMA's own charge-entry date when no 837 is on file;
  P6  an authorization denial past its dispute window when the claim carried an authorization number.

The story says 'owner policy: pursue' only where the owner chose it. Every patient, claim, payer and amount here is
invented (tests/ema_fixtures.py and the builders of tests/test_states.py). Each test runs on the server's file store and
on the compact in-memory image the serverless site builds.
"""
from __future__ import annotations

import datetime as dt

from remitwatch import actions, settled, states, story
from tests import ema_fixtures as F
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import (_env, adj, charge, item, later, ledger, line_key, ln, load, pay,  # noqa: F401
                               remit)

D = dt.date


def st(s, today: str, fid: str = "F1") -> dict:
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone())
    return states.state_of(s.conn, f, today=today)


def listed(x: dict, today: str) -> bool:
    return x["work_state"] == "work_now" or (x["work_state"] == "waiting" and (x.get("follow_up_on") or "") <= today)


# ====================================================================== P1: a person's clean-up is a person's decision
HUM = "HUMANA TEST"                     # an 835 payer the Humana Medicare Advantage group reads (claim filing indicator 16)
HUM_GROUP = "Humana Medicare Advantage"
HUM_EMA = "Humana Test Gold Plus"       # the same plan as EMA names it
ANSWER = "2026-03-28"                   # D: the payer's CO-16 N822 on 99214-57
EMA_ZERO = D(2026, 4, 3)                # D+6: EMA posts the payer's $0 answer, with its check
SWEEP = D(2026, 5, 7)                   # D+40: a person writes the whole charge off on every line at once
TODAY = "2026-05-20"
PATTERN = f"{HUM_GROUP}|99214|57|CO-16"


def _who(i: int) -> dict:
    """Patient i: one of the invented names with a birth date of its own (another person to EMA's keyed hash)."""
    return {"patient": i % 4, "dob": D(1950, 1, i) if i <= 31 else D(1951, 2, i - 31)}


def sweep_world(s, ledger, tmp_path, n: int = 10, *, extra_items: bool = False, swept: bool = True, extra=()) -> None:
    """n patients, each with a 99214-57 Humana Medicare Advantage line answered CO-16 N822 (an 835 and EMA's $0 posting
    with the check six days later). With `swept`, a person writes off each whole charge (CO-16) on one day weeks later,
    no payment posted that day. With `extra_items`, the control: ten more patients whose lines the payer paid $80, a $3
    CO-45 residue written off that same day on each (a real bulk posting)."""
    rows = []
    for i in range(1, n + 1):
        lk = F.link_no(i)
        tk = remit(s, trace=F.check_no(100 + i), paid_on=ANSWER, payer=HUM, claims=[
            {"pcn": F.claim_id(i), "cfi": "16", "received": "2026-03-05",
             "lines": [ln("99214", 180, 0, [("CO", "16", 180)], rmk=("N822",), mods='["57"]')]}])
        item(s, finding_id=f"F{i}", signal="DENIED_MISSING_MODIFIER", category="denial", carc="16", rarc="N822",
             procedure_code="99214", billed_code="99214", modifiers="57", charge_cents=18000, expected_cents=9500,
             shortfall_cents=9500, payer_name=HUM, payer_group=HUM_GROUP, payer_kind="medicare_advantage", payment_date=ANSWER,
             line_key=line_key(s, tk), claim_key=f"{tk}-0", transaction_key=tk, patient_control_number=F.claim_id(i),
             evidence={"ema_link": lk})
        rows += [charge(lk, cpt="99214", amount=180, **_who(i)),
                 pay(lk, F.check_no(100 + i), 0, cpt="99214", posted=EMA_ZERO, payer=HUM_EMA, **_who(i))]
        if swept:
            rows.append(adj(lk, "CO-16", 180, cpt="99214", posted=SWEEP, payer=HUM_EMA, status="Resolved/Other", **_who(i)))
    if extra_items:
        for i in range(21, 31):
            lk = F.link_no(i)
            rows += [charge(lk, cpt="99213", amount=83, **_who(i)),
                     pay(lk, F.check_no(100 + i), 80, cpt="99213", posted=EMA_ZERO, **_who(i)),
                     adj(lk, "CO-45", 3, cpt="99213", posted=SWEEP, contractual=True, status="Resolved/Paid", **_who(i))]
    load(s, ledger, tmp_path, rows + list(extra) + [later(posted=D(2026, 5, 15))])


def test_p1_a_persons_clean_up_of_unpaid_denied_lines_on_many_patients_is_their_decision(store, ledger, tmp_path):
    """The sweep's 27 Humana Medicare Advantage CO-16 items (and CO-97 on 12 and 22 patients): weeks after the payer's
    answer a person wrote the whole charge off on every unpaid line at once. The day carries one reason on ten patients'
    lines, but it is no bulk posting nobody decided: each line's write-off is that person's decision. Accepted, rule
    staff_writeoff, the write-off and the day's clean-up as proof; on the owner's list of staff write-offs."""
    sweep_world(store, ledger, tmp_path, extra_items=True)
    day = SWEEP.isoformat()
    batch = settled.batch_days(store.conn)
    assert (day, "CO", "16") not in batch, batch
    assert (day, "CO", "45") in batch, batch          # the control: a residue on paid lines is still a bulk posting
    for i in range(1, 11):
        x = st(store, TODAY, f"F{i}")
        assert (x["work_state"], x["rule"]) == ("accepted", "staff_writeoff"), (i, x["work_state"], x["rule"], x["state_basis"])
        kinds = [r["kind"] for r in x["evidence"]]
        assert {"write_off", "sweep", "answer", "reconcile"} <= set(kinds), kinds
        sweep = next(r for r in x["evidence"] if r["kind"] == "sweep")
        assert sweep["date"] == day and "10 lines" in sweep["text"] and "10 patients" in sweep["text"], sweep["text"]
        assert "clean-up of 10 patients' lines" in x["state_basis"] and "Apr 3, 2026" in x["state_basis"], x["state_basis"]
    fig = settled.staff_figure(store.conn, TODAY)
    assert fig is not None


def test_p1_a_residue_written_off_on_paid_lines_in_bulk_stays_nobodys_decision(store, ledger, tmp_path):
    """The control: ten patients' lines paid $80 each, a $3 CO-45 left on each written off the same day (no payment that
    day). A bulk posting: never read as a person's decision."""
    sweep_world(store, ledger, tmp_path, n=1, swept=False, extra_items=True)
    item(store, finding_id="C21", signal="UNDERPAID_VS_OWN_RATE", category="underpayment", carc="45", procedure_code="99213",
         billed_code="99213", charge_cents=8300, paid_cents=8000, expected_cents=9000, shortfall_cents=1000, payer_group="Anthem / BCBS",
         payer_kind="commercial", payment_date=ANSWER, patient_control_number=F.claim_id(21), evidence={"ema_link": F.link_no(21)})
    assert (SWEEP.isoformat(), "CO", "45") in settled.batch_days(store.conn)
    assert st(store, TODAY, "C21")["rule"] != "staff_writeoff"


def test_p1_a_later_payer_answer_or_the_owners_pursue_brings_the_items_back(store, ledger, tmp_path):
    """What brings a swept item back to Work now: a payer's answer after the clean-up (patient 1's resubmission, denied
    again ten days later), or the owner's Pursue on the pattern (all ten)."""
    sweep_world(store, ledger, tmp_path)
    assert all(st(store, TODAY, f"F{i}")["rule"] == "staff_writeoff" for i in range(1, 11))
    remit(store, trace=F.check_no(300), paid_on="2026-05-17", payer=HUM, claims=[
        {"pcn": F.claim_id(1, sub=2), "cfi": "16", "received": "2026-05-10",
         "lines": [ln("99214", 180, 0, [("CO", "16", 180)], rmk=("N822",), mods='["57"]')]}])
    x = st(store, TODAY, "F1")
    assert x["rule"] != "staff_writeoff" and listed(x, TODAY), (x["work_state"], x["rule"], x["state_basis"])
    assert st(store, TODAY, "F2")["rule"] == "staff_writeoff"
    assert actions.apply(store.conn, {"kind": "ema_policy", "pattern": PATTERN, "decision": "pursue", "actor": "Owner Test",
                                      "at": "2026-05-18T10:00:00+00:00"})
    store.conn.commit()
    for i in range(2, 11):
        y = st(store, TODAY, f"F{i}")
        assert y["rule"] != "staff_writeoff" and listed(y, TODAY), (i, y["work_state"], y["rule"], y["state_basis"])


def test_p1_a_late_filing_clean_up_is_left_to_its_own_rules(store, ledger, tmp_path):
    """The one gold item judged right on a clean-up day was a CO-29 clean-up: a write-off for late filing on many lines
    is never read as a sweep (the rule leaves code 29 out), so the day stays a bulk posting."""
    rows = []
    for i in range(1, 11):
        lk = F.link_no(40 + i)
        rows += [charge(lk, cpt="99214", amount=180, **_who(40 + i)),
                 pay(lk, F.check_no(400 + i), 0, cpt="99214", posted=EMA_ZERO, payer=HUM_EMA, **_who(40 + i)),
                 adj(lk, "CO-29", 180, cpt="99214", posted=SWEEP, payer=HUM_EMA, status="Resolved/Other", **_who(40 + i))]
    load(store, ledger, tmp_path, rows + [later(posted=D(2026, 5, 15))])
    assert (SWEEP.isoformat(), "CO", "29") in settled.batch_days(store.conn)


def test_p1_the_story_says_owner_policy_pursue_only_where_the_owner_chose_it(store, ledger, tmp_path):
    """story.py said '(owner policy: pursue)' for every item a person wrote off later, with no such policy on file. A
    person set item F1 back to To do after the write-off: it is worked as open, and the drawer says no owner's policy.
    With the owner's Pursue on its pattern, it says so."""
    sweep_world(store, ledger, tmp_path, n=1)
    actions.apply_status(store.conn, "F1", "open", actor="Biller One", at="2026-05-12T15:00:00+00:00")
    store.conn.commit()
    x = st(store, TODAY)
    assert x["work_state"] == "work_now", (x["rule"], x["state_basis"])
    out = story.explain(store.conn, "F1", ledger=None, today=TODAY)
    words = out["verdict"]["sentence"]
    assert "A person wrote this off in EMA" in words and "owner policy: pursue" not in words, words
    actions.apply(store.conn, {"kind": "ema_policy", "pattern": PATTERN, "decision": "pursue", "actor": "Owner Test",
                               "at": "2026-05-13T10:00:00+00:00"})
    store.conn.commit()
    out = story.explain(store.conn, "F1", ledger=None, today=TODAY)
    assert "owner policy: pursue" in out["verdict"]["sentence"], out["verdict"]["sentence"]


# ====================================================================== P2: a whole denied line written off, any size
J_ANSWER = "2026-03-28"


def j3301_world(s, ledger, tmp_path, *, extra=()) -> None:
    """J3301 charged $1.57, answered CO-16 N816 by Blue Cross (an 835, then EMA's $0 posting with the check five days
    later); fifteen days after that a person wrote the whole $1.57 off (CO-16), no payment posted that day."""
    tk = remit(s, trace=F.check_no(1), paid_on=J_ANSWER, claims=[
        {"pcn": F.claim_id(1), "received": "2026-03-05", "lines": [ln("J3301", 1.57, 0, [("CO", "16", 1.57)], rmk=("N816",))]}])
    item(s, signal="DENIED_MISSING_INFO", category="denial", carc="16", rarc="N816", procedure_code="J3301", billed_code="J3301",
         charge_cents=157, expected_cents=90, shortfall_cents=90, payment_date=J_ANSWER, line_key=line_key(s, tk),
         claim_key=f"{tk}-0", transaction_key=tk, evidence={"ema_link": F.link_no(1)})
    load(s, ledger, tmp_path, [charge(F.link_no(1), cpt="J3301", amount=1.57), pay(F.link_no(1), F.check_no(1), 0, cpt="J3301",
                                                                                     posted=D(2026, 4, 2)),
                               adj(F.link_no(1), "CO-16", 1.57, cpt="J3301", posted=D(2026, 4, 17), status="Resolved/Other"),
                               *extra, later(posted=D(2026, 5, 1))])


def test_p2_a_whole_denied_line_a_person_wrote_off_is_their_decision_at_any_size(store, ledger, tmp_path):
    """The sweep's five Anthem J3301 items ($1.57 each): the small-balance exit was meant for cents cleaned up beside an
    automatic write-off. The whole charge of a line the payer paid nothing on, written off weeks after its answer, is a
    person's decision: accepted, staff_writeoff, still counted on the owner's list of staff write-offs."""
    j3301_world(store, ledger, tmp_path)
    x = st(store, "2026-05-03")
    assert (x["work_state"], x["rule"]) == ("accepted", "staff_writeoff"), (x["work_state"], x["rule"], x["state_basis"])
    wo = next(r for r in x["evidence"] if r["kind"] == "write_off")
    assert "$1.57" in wo["text"] and wo["date"] == "2026-04-17"


def test_p2_a_new_answer_after_the_write_off_brings_it_back(store, ledger, tmp_path):
    j3301_world(store, ledger, tmp_path)
    remit(store, trace=F.check_no(2), paid_on="2026-04-27", claims=[
        {"pcn": F.claim_id(1, sub=2), "received": "2026-04-20", "lines": [ln("J3301", 1.57, 0, [("CO", "16", 1.57)], rmk=("N816",))]}])
    x = st(store, "2026-05-03")
    assert x["rule"] != "staff_writeoff" and listed(x, "2026-05-03"), (x["work_state"], x["rule"], x["state_basis"])


def test_p2_a_residue_on_a_paid_line_stays_a_small_balance_clean_up(store, ledger, tmp_path):
    """The control: a line paid $80, $3 of CO-45 left on it written off two weeks after the payment: a small-balance
    clean-up, never a person's decision on the item (unchanged)."""
    tk = remit(store, trace=F.check_no(1), paid_on=J_ANSWER, claims=[
        {"pcn": F.claim_id(1), "received": "2026-03-05", "lines": [ln("99213", 83, 80, [], allowed=80)]}])
    item(store, signal="UNDERPAID_VS_OWN_RATE", category="underpayment", carc="45", procedure_code="99213", billed_code="99213",
         charge_cents=8300, paid_cents=8000, expected_cents=9000, shortfall_cents=1000, payment_date=J_ANSWER,
         line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk, evidence={"ema_link": F.link_no(1)})
    load(store, ledger, tmp_path, [charge(F.link_no(1), amount=83), pay(F.link_no(1), F.check_no(1), 80, posted=D(2026, 4, 2)),
                                   adj(F.link_no(1), "CO-45", 3, posted=D(2026, 4, 17), contractual=True), later(posted=D(2026, 5, 1))])
    assert st(store, "2026-05-03")["rule"] != "staff_writeoff"
