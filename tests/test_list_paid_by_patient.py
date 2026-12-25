"""
Work now items that needed no work because the patient's own money settled them (the judges' read of 11 Dec 2026: 162
sampled items read against every raw row, 56 wrong; these are the ones the patient's side of EMA explains).

  C1  A credit EMA shows only because it posted a second charge for a service off the claim's link, which the patient's
      side cancels, beside a claim line its payer settled on its own: there is no credit.
  N1  A claim no payer answered whose service EMA holds only on the patient's side (no claim of its own), where the
      patient paid at least what the payer would pay and nothing is open: settled by the patient.
  A1  A corrected claim whose only answer is the payer's note that it processed the adjustment request on the original
      claim (CO-129 with N770), when EMA posted that processing on paper after the note: the payer's answer. Its
      remainder is the patient's, and the patient's payments that two claims of the visit share are tied to the two lines
      when they meet what the lines leave open to the cent: paid by the patient.

Every patient, claim, payer, code and amount is invented (tests/ema_fixtures.py and the builders of
tests/test_sweep_fix3.py); each test runs detection on the server's file store and on the compact in-memory image the
serverless site builds.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import actions
from tests import ema_fixtures as F
from tests.test_837_sends import send
from tests.test_fx_837 import clm837
from tests.test_sweep_fix3 import (_env, brief, charge, items, kind, later, ln, load, pay, remit, run,  # noqa: F401
                                   state_now, world)

D = dt.date
P = F.PAYERS


# ====================== C1: a claim line its payer settled, and a second charge off the link the patient's side cancels
SVC_C1 = D(2024, 12, 31)                # a year-end service


def c1_world(store, lg, tmp_path, *, n, paid=176.40, pat_paid=4.10, taken_back=True, pat_adj=90.00, off_charge=90.00):
    """EMA claim n holds 11104 (two units, $180.00): the payer paid `paid` and took $3.60 off for sequestration (CO-253),
    and EMA posted both under its check, so the claim's own line is settled when paid is $176.40. The same patient's
    postings with no claim link carry a second charge for 11104 of `off_charge`, a payment of `pat_paid` the patient made
    (taken back a week later when taken_back) and `pat_adj` taken off the patient's balance. Returns EMA's claim number."""
    cid, link, day = F.claim_id(n), F.link_no(n), SVC_C1.isoformat()
    after = lambda d: SVC_C1 + dt.timedelta(days=d)      # noqa: E731
    co253 = round(180.00 - paid, 2) if paid >= 176.40 else 3.60
    remit(store, trace=f"7741{n:02d}101", paid_on=after(26).isoformat(), claims=[
        {"pcn": cid, "received": after(4).isoformat(),
         "lines": [ln("11104", 180.00, paid, [("CO", "253", co253)] + ([("CO", "45", round(180.00 - paid - co253, 2))]
                                                                       if paid < 176.40 else []),
                      svc=day, allowed=180.00 if paid >= 176.40 else paid + co253, units=2)]}])
    rows = [charge(link, "11104", 180.00, svc=SVC_C1, posted=after(2), units=2.0),
            pay(link, f"7741{n:02d}101", paid, "11104", svc=SVC_C1, posted=after(29)),
            F.production_row(link=link, cpt="11104", svc=SVC_C1, posted=after(29), reason="CO-253", contractual=co253,
                             check=f"7741{n:02d}101"),
            F.production_row(payer="Patient", link=None, cpt="11104", svc=SVC_C1, posted=after(9), charges=off_charge)]
    if pat_paid:
        rows.append(F.production_row(payer="Patient", link=None, cpt="11104", svc=SVC_C1, posted=after(31), pat_paid=pat_paid))
        if taken_back:
            rows.append(F.production_row(payer="Patient", link=None, cpt="11104", svc=SVC_C1, posted=after(38), pat_paid=-pat_paid))
    if pat_adj:
        rows.append(F.production_row(payer="Patient", link=None, cpt="11104", svc=SVC_C1, posted=after(38), pat_adj=pat_adj))
    rows.append(later(SVC_C1, after(90)))
    load(store, lg, tmp_path, rows, [F.ar_row(claim=cid, link=link, svc=SVC_C1, current=0, aging=after(60), cpt="11104")])
    return link


TODAY_C1 = "2025-04-02"


def c1_credit(store, link):
    return [r for r in items(store, "CREDIT_BALANCE") if json.loads(r["evidence"]).get("ema_link") == link]


def test_c1_a_second_charge_off_the_link_the_patient_side_cancels_beside_a_settled_claim_line_is_no_credit(world, tmp_path):
    """The judges' case: the payer paid the claim's line in full less sequestration, and EMA posted the same, so the line
    stands at $0 on its own. EMA also posted a second charge of $90.00 for the service on the patient's side, without the
    claim's link; the patient's $4.10 there was taken back and the $90.00 taken off their balance. The line's balance takes
    the patient's $90.00 adjustment off but never adds the second charge it cancels, so EMA's figures show a credit of
    $90.00 that does not exist: it was listed as a posting to fix. Done: no credit, with the claim's line and the patient's
    postings reconciled to the cent as its proof."""
    store, lg = world
    link = c1_world(store, lg, tmp_path, n=41)
    run(store, TODAY_C1)
    got = c1_credit(store, link)
    assert got, brief(items(store))
    r = got[0]
    assert (r["work_state"], r["state_rule"]) == ("done", "credit_settled_off_claim"), (r["state_rule"], r["state_basis"])
    b = r["state_basis"]
    assert "$180.00" in b and "$176.40" in b and "$3.60" in b, b
    assert "$90.00" in b and "no credit" in b, b
    st = state_now(store, r, TODAY_C1)
    assert st["credit_cents"] == 0, st["credit_cents"]
    said = " ".join(e.get("text", "") for e in st["evidence"])
    assert "11104" in said and "$180.00" in said and "$90.00" in said, st["evidence"]
    # the drawer says the same: nothing to refund, nothing to post, $0 at stake
    from remitwatch import story
    store.conn.row_factory = None
    out = story.explain(store.conn, r["finding_id"], today=TODAY_C1)
    assert out["state"]["work_state"] == "done" and out["next_step"]["expected_cents"] == 0, (out["state"], out["next_step"])


@pytest.mark.parametrize("variant", ["patient_cash", "claim_open", "off_open"])
def test_c1_controls_a_credit_that_may_be_real_stays_listed(world, tmp_path, variant):
    """Controls: the patient paid the second charge in cash and kept nothing back while the payer put nothing on them (the
    patient may be owed a refund of $90.00); the payer paid short and the claim's own line is not settled on its own ($26.40
    open there); the patient's side leaves $30.00 of the second charge open (it does not net to $0). None is closed by this
    rule: each is listed as before."""
    store, lg = world
    kw = {"patient_cash": {"pat_paid": 90.00, "taken_back": False, "pat_adj": 0.0},
          "claim_open": {"paid": 150.00},
          "off_open": {"pat_adj": 60.00}}[variant]
    link = c1_world(store, lg, tmp_path, n=42, **kw)
    run(store, TODAY_C1)
    got = c1_credit(store, link)
    assert got and not [r for r in got if r["state_rule"] in ("credit_settled_off_claim", "credit_settled_by_patient")], \
        brief(items(store))
    assert [r["work_state"] for r in got] == ["work_now"], brief(got)


# ==================== N1: a claim no payer answered whose service EMA holds only on the patient's side, paid by the patient
SVC_N1 = D(2025, 2, 28)
DOB_N1 = F.PATIENTS[0][1]               # the patient EMA's postings name (ema_fixtures.PATIENTS[0])


def n1_world(store, lg, tmp_path, *, n, paid=(120.00, 88.00), adj=4.40, charge_=212.40, dob=DOB_N1, more_lines=False):
    """The practice sent claim n (99214, $212.40, and with more_lines a 17000 of $96.00 too) to Blue Cross five days after
    the visit; no payer answered it, and the payer's remittances of other claims (99214 paid $105.00) reach well past its
    due day. EMA holds no claim for the visit: its Production postings carry the 99214 on the patient's side only, with no
    claim link: the charge `charge_` (posted on day 4), the patient's payments `paid` (days 60 and 150) and `adj` taken off
    their balance (day 60). dob: the birth date the 837 gives the patient (another one is another patient of the same
    name). Returns the claim id."""
    cid = F.claim_id(n)
    last, first = F.x12_name(0)
    lines = [("99214", "212.40", SVC_N1.strftime("%Y%m%d"))] + ([("17000", "96.00", SVC_N1.strftime("%Y%m%d"))] if more_lines else [])
    send(store, tmp_path, [clm837(cid, lines, payer=("BLUE CROSS TEST", "BCBS1"), subscriber=(last, first, dob.strftime("%Y%m%d")))],
         (SVC_N1 + dt.timedelta(days=5)).strftime("%Y%m%d"))
    for k, d in enumerate((45, 130, 230)):
        remit(store, trace=f"7742{n:02d}{k}", paid_on=(SVC_N1 + dt.timedelta(days=d)).isoformat(), claims=[
            {"pcn": F.claim_id(n * 100 + k * 10 + i),
             "lines": [ln("99214", 212.40, 105.00, [("CO", "45", 107.40)], svc=(SVC_N1 + dt.timedelta(days=d - 20)).isoformat(),
                          allowed=105.00),
                       ln("17000", 96.00, 52.00, [("CO", "45", 44.00)], svc=(SVC_N1 + dt.timedelta(days=d - 20)).isoformat(),
                          allowed=52.00)]}
            for i in range(5)])
    after = lambda d: SVC_N1 + dt.timedelta(days=d)      # noqa: E731
    rows = [F.production_row(payer="Patient", link=None, cpt="99214", svc=SVC_N1, posted=after(4), charges=charge_)]
    for d, cents in zip((60, 150), paid):
        rows.append(F.production_row(payer="Patient", link=None, cpt="99214", svc=SVC_N1, posted=after(d), pat_paid=cents))
    if adj:
        rows.append(F.production_row(payer="Patient", link=None, cpt="99214", svc=SVC_N1, posted=after(60), pat_adj=adj))
    rows.append(later(SVC_N1, after(240)))
    load(store, lg, tmp_path, rows)
    return cid


TODAY_N1 = "2025-11-03"


def n1_item(store, cid):
    got = [r for r in items(store, "NO_ANSWER") if r["patient_control_number"] == cid]
    assert len(got) == 1, brief(items(store))
    return got[0]


def test_n1_a_claim_no_payer_answered_that_ema_holds_only_on_the_patients_side_paid_by_the_patient_is_settled(world, tmp_path):
    """The judges' case: the claim went to the payer and nothing answered it, so it was listed as "Chase the payer" at the
    payer's $105.00. EMA holds the visit on the patient's side only: the $212.40 charge, the patient's $120.00 and $88.00,
    and $4.40 taken off their balance, nothing open. The patient paid more than the payer would: a payment from the payer
    now would go back to the patient. Done, settled by the patient, with EMA's patient postings reconciled to the cent."""
    store, lg = world
    cid = n1_world(store, lg, tmp_path, n=43)
    run(store, TODAY_N1)
    r = n1_item(store, cid)
    assert (r["work_state"], r["state_rule"]) == ("done", "patient_paid_no_claim"), (r["state_rule"], r["state_basis"])
    assert r["shortfall_cents"] == 10500, r["shortfall_cents"]          # what the payer would pay: the patient paid more
    b = r["state_basis"]
    assert b.startswith("Settled by the patient") and "$208.00" in b and "$212.40" in b and "$4.40" in b, b
    st = state_now(store, r, TODAY_N1)
    said = " ".join(e.get("text", "") for e in st["evidence"])
    assert "99214" in said and "$212.40 = $208.00 + $4.40 + $0.00 open" in said and "no claim" in said, st["evidence"]
    # the drawer agrees: done, nothing to chase, $0 at stake, its proof the patient's postings
    from remitwatch import story
    store.conn.row_factory = None
    out = story.explain(store.conn, r["finding_id"], today=TODAY_N1)
    assert out["state"]["work_state"] == "done" and out["next_step"]["expected_cents"] == 0, (out["state"], out["next_step"])
    assert "Chase" not in out["next_step"]["action"] and "Settled by the patient" in out["verdict"]["sentence"], out["next_step"]
    assert any("patient" in (x.get("tags") or []) for x in out["story"]["rows"]), out["story"]["rows"]
    bal = out["story"]["balance"]
    assert (bal["basis"], bal["open_cents"], bal["reconciles"]) == ("patient_side", 0, True), bal
    assert "patient paid $208.00 + patient adjustments $4.40" in bal["text"], bal["text"]


@pytest.mark.parametrize("variant", ["paid_little", "open", "other_person", "another_service", "switch_off"])
def test_n1_controls_money_the_payer_may_still_owe_stays_listed(world, tmp_path, variant):
    """Controls, each still "Chase the payer": the patient paid $40.00 and $172.40 was taken off their balance (less than the
    payer's $105.00: the payer may still owe the difference); $52.40 is still open on the patient's side; the patient on the
    patient's side has the same name but another birth date (another person: never tied on a guess); the claim bills a
    17000 too, which EMA holds nowhere (the payer may owe it); the owner's switch patient_paid_settles is off."""
    store, lg = world
    if variant == "switch_off":
        actions.apply(store.conn, {"kind": "owner_switch", "name": "patient_paid_settles", "on": False, "actor": "Owner"})
    kw = {"paid_little": {"paid": (40.00,), "adj": 172.40}, "open": {"paid": (160.00,), "adj": 0.0},
          "other_person": {"dob": D(1951, 6, 3)}, "another_service": {"more_lines": True}, "switch_off": {}}[variant]
    cid = n1_world(store, lg, tmp_path, n=44, **kw)
    run(store, TODAY_N1)
    r = n1_item(store, cid)
    assert (r["work_state"], r["state_rule"]) == ("work_now", "open"), (r["state_rule"], r["state_basis"])
    if variant == "paid_little":
        # still chased, and the drawer shows what EMA holds on the patient's side beside it
        from remitwatch import story
        store.conn.row_factory = None
        bal = story.explain(store.conn, r["finding_id"], today=TODAY_N1)["story"]["balance"]
        assert (bal["basis"], bal["patient_paid_cents"], bal["patient_adjusted_cents"]) == ("patient_side", 4000, 17240), bal


def test_n1_a_patient_who_paid_more_than_the_charge_is_a_credit_to_check_never_closed_with_it(world, tmp_path, monkeypatch):
    """The review of 11 Dec 2026 (F6): the patient paid $120.00 and $110.00 against the $212.40 charge, and $4.40 was taken
    off their balance: a credit of $22.00 on the patient's side, which the patient may be owed. The payer owes nothing (as in the judges'
    case), but closing the claim as settled named that credit in one proof row only, on no list. It is Work now as a check
    of the patient's account at $0 from the payer, in the list and the drawer alike: refund the $22.00 or apply it to
    another balance, then mark it Done. Never "chase the payer", never an appeal or a packet, never let go. The dashboard's
    copy, which keeps no patient keys, shows the state the run saved."""
    import sqlite3

    from remitwatch import insights, states, story
    from tests.test_ema_checks import serving_copy
    store, lg = world
    cid = n1_world(store, lg, tmp_path, n=46, paid=(120.00, 110.00))
    run(store, TODAY_N1)
    r = n1_item(store, cid)
    assert (r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("work_now", "patient_side_credit", 0), \
        (r["state_rule"], r["state_basis"])
    b = r["state_basis"]
    assert b.startswith("A credit of $22.00 on the patient's side") and "refund" in b and "no payer answered" in b, b
    assert "payments $230.00 and $4.40 taken off, against the $212.40 charge" in b, b
    assert states.WORK_AGAIN.get(r["state_rule"]) == "check", states.WORK_AGAIN.get(r["state_rule"])
    store.conn.row_factory = None
    out = story.explain(store.conn, r["finding_id"], today=TODAY_N1)
    nxt = out["next_step"]
    assert nxt["route"] == "decide" and nxt["action"].startswith("Refund or apply the patient's credit of $22.00: the patient paid "
                                                                 "$230.00 against the $212.40 charge"), nxt["action"]
    assert nxt["expected_cents"] == r["shortfall_cents"] == 0, (nxt["expected_cents"], nxt["expected_basis"])
    assert "mark_done" in nxt["buttons"] and not {"let_go", "build_packet", "fax_payer"} & set(nxt["buttons"]), nxt["buttons"]
    assert "Chase" not in nxt["action"] and not nxt["appeal_ok"], nxt
    bal = out["story"]["balance"]
    assert (bal["basis"], bal["open_cents"], bal["reconciles"]) == ("patient_side", -2200, True), bal
    path = tmp_path / "serving.sqlite"
    serving_copy(store, path, monkeypatch)
    copy = sqlite3.connect(str(path))
    try:
        got = story.explain(copy, r["finding_id"], today=TODAY_N1)
    finally:
        copy.close()
    assert (got["state"]["work_state"], got["state"]["rule"]) == ("work_now", "patient_side_credit"), got["state"]


def test_n1_a_persons_started_on_the_credit_keeps_the_patients_credit_as_the_work(world, tmp_path, monkeypatch):
    """The release review's critic-3. A person presses Started on the patient's credit (working the refund). The next run
    kept the Started but dropped the check: "Look the claim up on the payer's portal or call ... send it again now as a new
    claim", at $105.00 from the payer, and the patient's credit gone from the step, which is what the docs say never to
    do. A person's Started keeps the credit as the work: $0 from the payer in the list and the drawer, refund or apply the
    credit, then Done, the Started named on top. The dashboard's copy, which keeps no patient keys, shows the same."""
    import sqlite3

    from remitwatch import insights, story
    from tests.test_ema_checks import serving_copy
    store, lg = world
    cid = n1_world(store, lg, tmp_path, n=47, paid=(120.00, 110.00))
    run(store, TODAY_N1)
    r = n1_item(store, cid)
    assert r["state_rule"] == "patient_side_credit", (r["state_rule"], r["state_basis"])
    store.conn.row_factory = None
    before = story.explain(store.conn, r["finding_id"], today=TODAY_N1)["next_step"]
    assert actions.apply_status(store.conn, r["finding_id"], "in_progress", "refunding the credit", None, "Biller One",
                                at=f"{TODAY_N1}T15:00:00+00:00")
    store.conn.commit()
    nxt_day = (dt.date.fromisoformat(TODAY_N1) + dt.timedelta(days=1)).isoformat()
    run(store, nxt_day)
    r = n1_item(store, cid)
    assert (r["status"], r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("in_progress", "work_now", "patient_side_credit", 0), \
        (r["state_rule"], r["shortfall_cents"], r["state_basis"])
    assert r["state_basis"].startswith("Started by Biller One on Nov 3, 2025. A credit of $22.00 on the patient's side"), r["state_basis"]
    assert insights.work_type(r["signal"], r["actionable"], r["carc"], r["state_rule"]) == "check"
    store.conn.row_factory = None
    nxt = story.explain(store.conn, r["finding_id"], today=nxt_day)["next_step"]
    assert (nxt["route"], nxt["expected_cents"]) == ("decide", 0), (nxt["route"], nxt["action"])
    assert (nxt["action"], nxt["steps"], nxt["buttons"]) == (before["action"], before["steps"], before["buttons"]), nxt["action"]
    path = tmp_path / "serving.sqlite"
    serving_copy(store, path, monkeypatch)
    copy = sqlite3.connect(str(path))
    try:
        got = story.explain(copy, r["finding_id"], today=nxt_day)
    finally:
        copy.close()
    assert (got["state"]["work_state"], got["state"]["rule"], got["next_step"]["route"], got["next_step"]["expected_cents"]) == \
        ("work_now", "patient_side_credit", "decide", 0), (got["state"], got["next_step"]["action"])


def test_n1_a_persons_started_after_their_sent_works_the_claim_they_sent(world, tmp_path):
    """The review of 14 Dec 2026 (N1). A person sent the claim again and marked it Sent (the next run waits on it, at the
    payer's $105.00), then pressed Started to work the payer's answer. The next run threw the Sent away: the patient's
    credit again at $0 from the payer, as if nobody had sent anything. A person's Sent ends the check: the Started works
    the claim they sent, at the payer's dollars, in the list and the drawer alike."""
    from remitwatch import story
    store, lg = world
    cid = n1_world(store, lg, tmp_path, n=48, paid=(120.00, 110.00))
    run(store, TODAY_N1)
    r = n1_item(store, cid)
    assert r["state_rule"] == "patient_side_credit", (r["state_rule"], r["state_basis"])
    assert actions.apply_status(store.conn, r["finding_id"], "appealed", "sent the claim again", None, "Biller One",
                                at=f"{TODAY_N1}T15:00:00+00:00")
    store.conn.commit()
    run(store, TODAY_N1)
    r = n1_item(store, cid)
    assert (r["status"], r["work_state"], r["shortfall_cents"]) == ("appealed", "waiting", 10500), (r["state_rule"], r["state_basis"])
    nxt_day = (dt.date.fromisoformat(TODAY_N1) + dt.timedelta(days=1)).isoformat()
    assert actions.apply_status(store.conn, r["finding_id"], "in_progress", "working the answer", None, "Biller One",
                                at=f"{nxt_day}T15:00:00+00:00")
    store.conn.commit()
    run(store, nxt_day)
    r = n1_item(store, cid)
    assert (r["status"], r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("in_progress", "work_now", "person_started", 10500), \
        (r["state_rule"], r["shortfall_cents"], r["state_basis"])
    assert r["state_basis"] == "Started by Biller One on Nov 4, 2025", r["state_basis"]
    store.conn.row_factory = None
    nxt = story.explain(store.conn, r["finding_id"], today=nxt_day)["next_step"]
    assert nxt["route"] != "decide" and nxt["expected_cents"] == r["shortfall_cents"], (nxt["route"], nxt["expected_cents"], nxt["action"])


def test_n1_a_persons_started_after_their_sent_and_to_do_keeps_the_patients_credit(world, tmp_path, monkeypatch):
    """The second review of 14 Dec 2026 (N3). A person marked the credit Sent by mistake (the next run waits at the payer's
    $105.00), set it back to To do the next day (the patient's credit again, at $0 from the payer: the Sent is set aside
    once the person reopened it) and pressed Started the day after to work the refund. The next run dropped the credit:
    "Look the claim up on the payer's portal or call ...", at $105.00 from the payer, the step the docs say never to give,
    with nothing new since the To do. A Sent before the person's newest To do ends nothing: the Started keeps the credit
    the To do showed, at $0 from the payer, in the list and the drawer alike, and on the dashboard's copy."""
    import sqlite3

    from remitwatch import insights, story
    from tests.test_ema_checks import serving_copy
    store, lg = world
    cid = n1_world(store, lg, tmp_path, n=49, paid=(120.00, 110.00))
    run(store, TODAY_N1)
    r = n1_item(store, cid)
    assert r["state_rule"] == "patient_side_credit", (r["state_rule"], r["state_basis"])
    fid = r["finding_id"]
    assert actions.apply_status(store.conn, fid, "appealed", "sent by mistake", None, "Biller One", at=f"{TODAY_N1}T15:00:00+00:00")
    store.conn.commit()
    run(store, TODAY_N1)
    r = n1_item(store, cid)
    assert (r["status"], r["work_state"], r["shortfall_cents"]) == ("appealed", "waiting", 10500), (r["state_rule"], r["state_basis"])
    day1, day2 = ((dt.date.fromisoformat(TODAY_N1) + dt.timedelta(days=k)).isoformat() for k in (1, 2))
    assert actions.apply_status(store.conn, fid, "open", "not sent after all", None, "Biller One", at=f"{day1}T15:00:00+00:00")
    store.conn.commit()
    run(store, day1)
    r = n1_item(store, cid)
    assert (r["status"], r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("open", "work_now", "patient_side_credit", 0), \
        (r["state_rule"], r["shortfall_cents"], r["state_basis"])
    store.conn.row_factory = None
    at_todo = story.explain(store.conn, fid, today=day1)["next_step"]
    assert (at_todo["route"], at_todo["expected_cents"]) == ("decide", 0), (at_todo["route"], at_todo["action"])
    assert actions.apply_status(store.conn, fid, "in_progress", "refunding the credit", None, "Biller One", at=f"{day2}T15:00:00+00:00")
    store.conn.commit()
    run(store, day2)
    r = n1_item(store, cid)
    assert (r["status"], r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("in_progress", "work_now", "patient_side_credit", 0), \
        (r["state_rule"], r["shortfall_cents"], r["state_basis"])
    assert r["state_basis"].startswith("Started by Biller One on Nov 5, 2025. A credit of $22.00 on the patient's side"), r["state_basis"]
    assert insights.work_type(r["signal"], r["actionable"], r["carc"], r["state_rule"]) == "check"
    store.conn.row_factory = None
    nxt = story.explain(store.conn, fid, today=day2)["next_step"]
    assert (nxt["route"], nxt["expected_cents"]) == ("decide", 0), (nxt["route"], nxt["action"])
    assert (nxt["action"], nxt["steps"], nxt["buttons"]) == (at_todo["action"], at_todo["steps"], at_todo["buttons"]), nxt["action"]
    assert "payer's portal" not in nxt["action"], nxt["action"]
    path = tmp_path / "serving.sqlite"
    serving_copy(store, path, monkeypatch)
    copy = sqlite3.connect(str(path))
    try:
        got = story.explain(copy, fid, today=day2)
    finally:
        copy.close()
    assert (got["state"]["work_state"], got["state"]["rule"], got["next_step"]["route"], got["next_step"]["expected_cents"]) == \
        ("work_now", "patient_side_credit", "decide", 0), (got["state"], got["next_step"]["action"])


def test_n1_a_credit_made_by_what_was_taken_off_never_says_the_patient_paid_more_than_the_charge(world, tmp_path):
    """The second review of 11 Dec 2026 (R2-4): the patient paid $120.00 and $90.00 against the $212.40 charge, and $10.00
    was taken off their balance: a credit of $7.60 on the patient's side, though the patient paid $2.40 less than the
    charge. The list says the credit and what EMA holds; the drawer's basis for the $0 size said "the patient paid the
    claim, and more than its charge", which is not so. Both now say what is true: no payer owes the claim, and the patient's
    side holds more than the charge."""
    from remitwatch import story
    store, lg = world
    cid = n1_world(store, lg, tmp_path, n=47, paid=(120.00, 90.00), adj=10.00)
    run(store, TODAY_N1)
    r = n1_item(store, cid)
    assert (r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("work_now", "patient_side_credit", 0), \
        (r["state_rule"], r["state_basis"])
    assert r["state_basis"].startswith("A credit of $7.60 on the patient's side"), r["state_basis"]
    store.conn.row_factory = None
    nxt = story.explain(store.conn, r["finding_id"], today=TODAY_N1)["next_step"]
    assert nxt["expected_cents"] == 0, (nxt["expected_cents"], nxt["expected_basis"])
    assert "paid the claim" not in nxt["expected_basis"] and "more than its charge" in nxt["expected_basis"], nxt["expected_basis"]
    assert nxt["expected_basis"].startswith("nothing from the payer: no payer answered the claim"), nxt["expected_basis"]


def test_n1_the_summaries_keep_the_patients_own_postings_no_single_claim_line_takes(world, tmp_path):
    """What the ledger's summaries keep (ema_patient_side): the patient's own postings with no claim link of a day and code
    that none of the patient's claim lines has, when a charge is posted there (99214: kept, claim_lines 0), or that two of
    the patient's claim lines share (11102 on two claims: kept, claim_lines 2, its money on neither line). Not kept: money
    the one claim line of the day and code takes (99213, in that line's patient money), a patient payment with no charge and
    no claim line (17000), and a product sale (no claim bills it). The keys never leave the store."""
    from tests.test_sweep_fix3 import Log
    store, lg = world
    after = lambda d: SVC_N1 + dt.timedelta(days=d)      # noqa: E731
    pat = lambda cpt, d, **kw: F.production_row(payer="Patient", link=None, cpt=cpt, svc=SVC_N1, posted=after(d), **kw)  # noqa: E731
    rows = [pat("99214", 2, charges=180.00), pat("99214", 30, pat_paid=150.00), pat("99214", 30, pat_adj=30.00),
            charge(F.link_no(51), "99213", 140.00, svc=SVC_N1, posted=after(2)), pat("99213", 20, pat_paid=25.00),
            pat("17000", 20, pat_paid=15.00),
            charge(F.link_no(52), "11102", 160.00, svc=SVC_N1, posted=after(2)), charge(F.link_no(53), "11102", 160.00, svc=SVC_N1, posted=after(3)),
            pat("11102", 25, pat_paid=33.00), pat("TEST CREAM", 1, charges=28.00), pat("TEST CREAM", 1, pat_paid=28.00),
            later(SVC_N1, after(60))]
    load(store, lg, tmp_path, rows)
    got = {r[0]: r[1:] for r in store.conn.execute("SELECT cpt, claim_lines, charges, pat_paid, pat_adj, rows FROM ema_patient_side")}
    assert got == {"99214": (0, 18000, 15000, 3000, 3), "11102": (2, 0, 3300, 0, 1)}, got
    joined = store.conn.execute("SELECT pat_paid_joined, pat_join FROM ema_lines WHERE link = ?", (F.link_no(51),)).fetchone()
    assert tuple(joined) == (2500, "one"), joined
    # a store its summaries were made by the keep rule before this one holds no such rows: summarized again once, at the next
    # refresh, then not again
    from remitwatch import ema_ledger as el_
    store.conn.execute("DELETE FROM ema_patient_side")
    store.conn.execute("UPDATE meta SET value = '3' WHERE key = 'ema:keep_rule'")
    store.conn.commit()
    out = el_.refresh(store, lg, parts="auto", log=Log())
    assert out["part_a"] and out["part_a"]["patient_side"] == 2, out
    assert store.conn.execute("SELECT COUNT(*) FROM ema_patient_side").fetchone()[0] == 2
    assert not el_.refresh(store, lg, parts="auto", log=Log())["part_a"]


def test_n1_the_dashboards_copy_shows_the_state_the_run_saved(world, tmp_path, monkeypatch):
    """The dashboard's copy keeps no keyed name and no patient-side summary, so it cannot find the patient's postings
    again: its drawer shows the state the run saved (done, settled by the patient), never "chase the payer"."""
    import sqlite3

    from remitwatch import story
    from tests.test_ema_checks import serving_copy
    store, lg = world
    cid = n1_world(store, lg, tmp_path, n=45)
    run(store, TODAY_N1)
    r = n1_item(store, cid)
    assert (r["work_state"], r["state_rule"]) == ("done", "patient_paid_no_claim"), (r["state_rule"], r["state_basis"])
    path = tmp_path / "serving.sqlite"
    serving_copy(store, path, monkeypatch)
    copy = sqlite3.connect(str(path))
    try:
        assert copy.execute("SELECT COUNT(*) FROM ema_patient_side").fetchone()[0] == 0
        out = story.explain(copy, r["finding_id"], today=TODAY_N1)
    finally:
        copy.close()
    assert out["state"]["work_state"] == "done", out["state"]
    assert out["state"]["state_basis"].startswith("Settled by the patient"), out["state"]["state_basis"]
    assert "Chase" not in out["next_step"]["action"], out["next_step"]["action"]


# ====================== A1: a corrected claim the payer answered on paper, after its note that the request was processed
SVC_A1 = D(2025, 3, 10)


def a1_world(store, lg, tmp_path, *, n, notice=True, paper_after=True, pat=(30.00, 20.80, 23.30),
             paper_off=(("CO-45", 61.20),), paper_check=None):
    """One patient's 88342 of a day on two bills (EMA claims n and n + 1, $84.50 each). Bill n + 1 billed the reading
    (modifier 26): the payer allowed $50.80, all of it the patient's deductible (PR-1), and took $33.70 off (CO-45). Bill n
    billed the reading too and was denied as a copy of the other (OA-18, whole claim); the practice's corrected claim
    (frequency 7) changed it to the technical part (TC), and the payer answered that CO-129, with remark N770 when notice:
    it processed the adjustment request on the original claim. No 835 carries that processing: EMA posted it on day 39 (on
    day 25, before the note, when not paper_after) under the payer's EOB number, a $0 answer and $61.20 off as contractual
    (`paper_off`: the reasons EMA posted it with, as contractual, and their dollars), so EMA holds $23.30 open on bill n's
    line and $50.80 on the other's. The patient paid `pat` with no claim link (the day-22, day-40 and day-57 payments).
    `paper_check`: the number EMA posted that answer under, when not the payer's EOB number. Returns bill n's EMA claim
    number."""
    b1, b1c, b2 = F.claim_id(n), F.claim_id(n, sub=2), F.claim_id(n + 1)
    l1, l2 = F.link_no(n), F.link_no(n + 1)
    day = SVC_A1.isoformat()
    after = lambda d: SVC_A1 + dt.timedelta(days=d)      # noqa: E731
    mods = lambda m: json.dumps([m])      # noqa: E731
    # the payer's usual rate for the technical part on other patients' claims
    remit(store, trace=f"7743{n:02d}100", paid_on=after(5).isoformat(), claims=[
        {"pcn": F.claim_id(n * 100 + i), "lines": [ln("88342", 84.50, 25.00, [("CO", "45", 59.50)], svc=after(-6).isoformat(),
                                                      allowed=25.00, mods=mods("TC"))]} for i in range(10)])
    remit(store, trace=f"7743{n:02d}101", paid_on=after(16).isoformat(), claims=[
        {"pcn": b2, "icn": f"PCA{n:03d}2", "received": after(3).isoformat(),
         "lines": [ln("88342", 84.50, 0, [("PR", "1", 50.80), ("CO", "45", 33.70)], svc=day, allowed=50.80, mods=mods("26"))]}])
    remit(store, trace=f"7743{n:02d}102", paid_on=after(18).isoformat(), claims=[
        {"pcn": b1, "status": "4", "icn": f"PCA{n:03d}1", "received": after(3).isoformat(),
         "lines": [ln("88342", 84.50, 0, [("OA", "18", 84.50)], svc=day, mods=mods("26"))]}])
    rmk = ["N770"] if notice else []
    remit(store, trace=f"7743{n:02d}103", paid_on=after(32).isoformat(), claims=[
        {"pcn": b1c, "status": "4", "freq": "7", "icn": f"PCA{n:03d}1", "received": after(25).isoformat(),
         "claim_adj": [("CO", "129", 84.50)], "crmk": rmk,
         "lines": [ln("88342", 84.50, 0, [("CO", "129", 84.50)], svc=day, mods=mods("TC"), rmk=rmk)]}])
    paper = after(39 if paper_after else 25)
    paper_check = paper_check or f"EOB{n:05d}"
    rows = [charge(l1, "88342", 84.50, svc=SVC_A1, posted=after(2)), charge(l2, "88342", 84.50, svc=SVC_A1, posted=after(2)),
            pay(l2, f"7743{n:02d}101", 0, "88342", svc=SVC_A1, posted=after(18)),
            F.production_row(link=l2, cpt="88342", svc=SVC_A1, posted=after(18), reason="CO-45", contractual=33.70,
                             check=f"7743{n:02d}101"),
            pay(l1, f"7743{n:02d}102", 0, "88342", svc=SVC_A1, posted=after(20)),
            pay(l1, f"7743{n:02d}103", 0, "88342", svc=SVC_A1, posted=after(34)),
            pay(l1, paper_check, 0, "88342", svc=SVC_A1, posted=paper)]
    rows += [F.production_row(link=l1, cpt="88342", svc=SVC_A1, posted=paper, reason=why, contractual=off, check=paper_check)
             for why, off in paper_off]
    for d, cents in zip((22, 40, 57), pat):
        rows.append(F.production_row(payer="Patient", link=None, cpt="88342", svc=SVC_A1, posted=after(d), pat_paid=cents))
    rows.append(later(SVC_A1, after(92)))
    load(store, lg, tmp_path, rows, [F.ar_row(claim=b1, link=l1, svc=SVC_A1, current=0, aging=after(70), cpt="88342")])
    return l1


TODAY_A1 = "2025-06-20"


def a1_item(store):
    got = [r for r in items(store, "CLAIM_DENIED_UNPAID") if r["carc"] == "129"]
    assert len(got) == 1, brief(items(store))
    return got[0]


def test_a1_a_corrected_claim_answered_on_paper_after_the_payers_note_and_paid_by_the_patient_is_done(world, tmp_path):
    """The judges' case: the corrected claim's answer is only the payer's note that it processed the adjustment request on
    the original claim (CO-129 with N770). The processing itself reached EMA on paper: allowed $23.30, $61.20 taken off,
    nothing paid, the $23.30 left to the patient. Two claims of the patient's day carry the code, so EMA tied the patient's
    payments to neither; but they come to exactly what the two claims leave open ($23.30 and $50.80), so this line's $23.30
    is paid. It was listed as "the payer answered again with $0.00: appeal at the next level". Done: the payer owes nothing,
    the patient paid, with the payer's note, EMA's posting of the answer and the patient's money reconciled as its proof."""
    store, lg = world
    a1_world(store, lg, tmp_path, n=46)
    run(store, TODAY_A1)
    r = a1_item(store)
    assert (r["work_state"], r["state_rule"]) == ("done", "paper_answer"), (r["state_rule"], r["state_basis"])
    b = r["state_basis"]
    assert "N770" in b and "allowed $23.30" in b and "$61.20" in b and "nothing is open" in b, b
    st = state_now(store, r, TODAY_A1)
    said = " ".join(e.get("text", "") for e in st["evidence"])
    assert "$74.10" in said and "$23.30" in said and "$50.80" in said, st["evidence"]
    assert "charge $84.50 = insurance $0 + patient $23.30 + adjustments $61.20 + open $0" in said, st["evidence"]
    # the drawer agrees: nothing to appeal, $0 at stake, and its balance ties the patient's money to this line
    from remitwatch import story
    store.conn.row_factory = None
    out = story.explain(store.conn, r["finding_id"], today=TODAY_A1)
    assert out["state"]["work_state"] == "done" and out["next_step"]["expected_cents"] == 0, (out["state"], out["next_step"])
    assert "appeal" not in out["next_step"]["action"].lower(), out["next_step"]["action"]
    bal = out["story"]["balance"]
    assert (bal["patient_paid_cents"], bal["open_cents"], bal["reconciles"]) == (2330, 0, True), bal
    # with the posting ledger (the server's drawer): each of the day's payments listed, this line's share counted once, the
    # same balance to the cent
    led = story.explain(store.conn, r["finding_id"], ledger=lg, today=TODAY_A1)
    lb = led["story"]["balance"]
    assert (lb["patient_paid_cents"], lb["open_cents"], lb["reconciles"]) == (2330, 0, True), lb
    tied = [x for x in led["story"]["rows"] if "patient_tied" in x["tags"]]
    assert len(tied) == 1 and tied[0]["amount_cents"] == 2330 and "$74.10" in tied[0]["text"], tied
    days = [x for x in led["story"]["rows"] if "patient_day" in x["tags"]]
    assert sorted(x["amount_cents"] for x in days) == [2080, 2330, 3000], days
    assert not [x for x in led["story"]["rows"] if "patient_unjoined" in x["tags"]], led["story"]["rows"]


@pytest.mark.parametrize("variant", ["short", "no_notice", "paper_before"])
def test_a1_controls_stay_as_before(world, tmp_path, variant):
    """Controls: the patient's money does not come to what the claims leave open ($50.80 paid, the $23.30 not: nothing is
    tied, so EMA still shows this line open); the corrected claim's CO-129 carries no N770 (a denial of its own, not the
    note that the original claim was processed); EMA's posting of the payer's answer came before the note (it answers the
    original claim's first copy, not the processing the note names). None is closed by these rules. Without the note
    (no_notice) the answer EMA posted after the denial still priced the line and left the patient the $23.30 they paid: done
    since 24 Dec 2026, under the rule for what a patient paid (states._own_share_paid), never as the note's own answer."""
    store, lg = world
    kw = {"short": {"pat": (30.00, 20.80)}, "no_notice": {"notice": False}, "paper_before": {"paper_after": False}}[variant]
    a1_world(store, lg, tmp_path, n=47, **kw)
    run(store, TODAY_A1)
    r = a1_item(store)
    if variant == "no_notice":
        assert (r["work_state"], r["state_rule"]) == ("done", "moved_to_patient"), (r["state_rule"], r["state_basis"])
        assert "$61.20 written down by contract" in r["state_basis"] and "not on a remittance here" in r["state_basis"], r["state_basis"]
        return
    assert r["state_rule"] != "paper_answer" and r["work_state"] == "work_now", (r["state_rule"], r["state_basis"])


@pytest.mark.parametrize("keyed", ["exact", "loose"])
def test_a1_a_posting_after_the_note_of_an_835s_check_keyed_loosely_is_no_paper_answer(world, tmp_path, keyed):
    """The release review's states-1 (the critic's note): after the payer's N770 note, only a posting no 835 on file carries
    is the payer's answer on paper. EMA's posting under the check of the payer's own 835 of day 18 (the copy denial, its
    trace 7743nn102) repeats that 835, whether EMA keyed the number exactly or with dashes ('7743-nn-102', which the check
    match pairs with that 835 loosely): it is never the processing the note names. Work now, as with the exact number."""
    store, lg = world
    trace = f"7743{48:02d}102"
    a1_world(store, lg, tmp_path, n=48, paper_check=trace if keyed == "exact" else "-".join([trace[:4], trace[4:6], trace[6:]]))
    if keyed == "loose":
        assert {r[0] for r in store.conn.execute("SELECT match FROM ema_checks WHERE check_no LIKE '7743-%'")} == {"loose"}
    run(store, TODAY_A1)
    r = a1_item(store)
    assert r["state_rule"] != "paper_answer" and r["work_state"] == "work_now", (keyed, r["state_rule"], r["state_basis"])


@pytest.mark.parametrize("variant", ["denial_as_contractual", "nothing_allowed", "a_denial_beside_the_reduction"])
def test_a1_a_paper_posting_after_the_note_that_is_a_denial_is_no_answer_that_settles_it(world, tmp_path, variant):
    """The review of 11 Dec 2026 (F2): EMA's paper posting after the payer's N770 note closes the denial only when it is the
    payer's processing with something allowed: every reason posted with it a routine reduction (CO-45, CO-253), and the
    allowed amount above $0. EMA posts some denials as contractual at the practice: a medical-necessity denial (CO-50) of
    the whole charge, posted as contractual, allows nothing and is a denial to work, never "answered on paper, nothing is
    open". So is a routine reduction of the whole charge (nothing allowed), and a bundling denial (CO-97) posted beside the
    reduction. The patient's money meets what the two claims leave open each time (with nothing left on this line, the
    day-22 and day-40 payments alone), so it is tied and nothing else holds the item. Each stays Work now as before."""
    store, lg = world
    off, pat = {"denial_as_contractual": ((("CO-50", 84.50),), (30.00, 20.80)),
                "nothing_allowed": ((("CO-45", 84.50),), (30.00, 20.80)),
                "a_denial_beside_the_reduction": ((("CO-45", 40.00), ("CO-97", 21.20)), (30.00, 20.80, 23.30))}[variant]
    a1_world(store, lg, tmp_path, n=45, paper_off=off, pat=pat)
    run(store, TODAY_A1)
    r = a1_item(store)
    assert r["state_rule"] != "paper_answer" and r["work_state"] == "work_now", (variant, r["state_rule"], r["state_basis"])
    assert (r["shortfall_cents"] or 0) > 0, (variant, brief([r]))


def test_a1_the_processings_own_835_is_read_never_a_paper_copy_of_it(world, tmp_path):
    """Control: the original claim's processing then comes on an 835 too, after the note (allowed $23.30: $10.00 paid, the
    rest the deductible), its check another number than EMA's. The 835 on file is the answer: the rules read it, never
    EMA's posting as a paper answer that paid nothing."""
    store, lg = world
    a1_world(store, lg, tmp_path, n=49)
    run(store, TODAY_A1)
    r = a1_item(store)
    assert r["state_rule"] == "paper_answer", (r["state_rule"], r["state_basis"])
    after = lambda d: (SVC_A1 + dt.timedelta(days=d)).isoformat()      # noqa: E731
    remit(store, trace="7743491040", paid_on=after(37), claims=[
        {"pcn": F.claim_id(49), "icn": "PCA0491", "received": after(25),
         "lines": [ln("88342", 84.50, 10.00, [("PR", "1", 13.30), ("CO", "45", 61.20)], svc=SVC_A1.isoformat(), allowed=23.30,
                      mods=json.dumps(["TC"]))]}])
    st = state_now(store, r, TODAY_A1)
    assert st["rule"] != "paper_answer", (st["rule"], st["state_basis"])


def test_a1_the_patients_money_is_tied_only_when_it_meets_what_the_claims_leave_open_to_the_cent(world, tmp_path):
    """The tie itself (states._tie_several): the patient's money of a day and code two claims share is counted on each claim's
    line, as much as that line leaves open, only when it comes to exactly what they leave open together, with no patient
    adjustment or charge beside it. One cent over or under, and neither line counts any of it."""
    from remitwatch import states
    store, lg = world
    l1 = a1_world(store, lg, tmp_path, n=48)
    store.conn.row_factory = None
    lines = {(r[0], r[1], r[2]): {"link": r[0], "svc": r[1], "cpt": r[2], "balance": r[3], "pat_paid_joined": r[4], "pat_join": r[5]}
             for r in store.conn.execute("SELECT link, svc, cpt, balance, pat_paid_joined, pat_join FROM ema_lines WHERE cpt = '88342'")}
    states._tie_several(store.conn, list(lines.values()))
    assert sorted((d["link"], d["pat_join"], d["balance"], d["pat_paid_joined"]) for d in lines.values()) == [
        (l1, "allocated", 0, 2330), (l1 + 1, "allocated", 0, 5080)], lines
    for cents in (74.09, 74.11):
        store.conn.execute("UPDATE ema_patient_side SET pat_paid = ? WHERE cpt = '88342'", (round(cents * 100),))
        again = {k: dict(v, balance={l1: 2330, l1 + 1: 5080}[v["link"]], pat_paid_joined=0, pat_join="several")
                 for k, v in lines.items()}
        states._tie_several(store.conn, list(again.values()))
        assert {d["pat_join"] for d in again.values()} == {"several"}, again
    # an adjustment beside the payments, or a credit on one of the lines: nothing is tied either
    for side, credit in (("pat_paid = 7410, pat_adj = 500", None), ("pat_paid = 2330, pat_adj = 0", -100)):
        store.conn.execute(f"UPDATE ema_patient_side SET {side} WHERE cpt = '88342'")
        if credit is not None:
            store.conn.execute("UPDATE ema_lines SET balance = ? WHERE link = ? AND cpt = '88342'", (credit, l1 + 1))
        again = {k: dict(v, balance=2330 if v["link"] == l1 else (credit or 5080), pat_paid_joined=0, pat_join="several")
                 for k, v in lines.items()}
        states._tie_several(store.conn, list(again.values()))
        assert {d["pat_join"] for d in again.values()} == {"several"}, (side, again)


def test_n1_a_patients_credit_to_check_is_worth_nothing_in_the_ranking_never_the_payers_rate(world, tmp_path, monkeypatch):
    """The release review's critic-1: the patient's credit is a check of the patient's account at $0 from the payer, its
    expected amount the payer's $105.00, yet the ranking fell back to that rate for an item with nothing to recover from
    the payer, so it ranked as $105 of money. The ranking now gives it $0 and says why, and Ask's likely worth agrees."""
    from remitwatch import ask_items
    store, lg = world
    cid = n1_world(store, lg, tmp_path, n=46, paid=(120.00, 110.00))
    run(store, TODAY_N1)
    r = n1_item(store, cid)
    assert (r["state_rule"], r["shortfall_cents"], r["expected_cents"]) == ("patient_side_credit", 0, 10500), \
        (r["state_rule"], r["shortfall_cents"], r["expected_cents"])
    assert (r["expected_value_cents"], r["recovery_rate"]) == (0, None), (r["expected_value_cents"], r["recovery_basis"])
    assert r["recovery_basis"].startswith("A check at $0"), r["recovery_basis"]
    # Ask's likely worth reads the same figure (its words pass Ask's check for names, which needs a live store: not here)
    monkeypatch.setattr(ask_items, "_said", lambda text, secrets=(), cap=0: text)
    assert ask_items._ranked(r, {}, ())["likely_worth"] == 0, ask_items._ranked(r, {}, ())
