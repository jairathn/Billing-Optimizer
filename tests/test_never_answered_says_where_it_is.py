"""
Claims no payer answered, never sent, or rejected before the payer (NO_ANSWER, NOT_SENT, REJECTED_PRE_PAYER): each says
where it stands and what to do about it. The rules of remitwatch/unanswered.py and what detection and the states do with
them, from the hand read of the billers' list (the owner's order of 24 Dec 2026), on the server's file store and on the
compact in-memory image the serverless site builds.

  1   EMA's print batch: a claim that never went out is released and sent as a first claim. Nothing was rejected, nothing
      can be corrected, and the payer has nothing to look up. The same whatever check lists it, and after a billing note.
  2   Rejected before the payer: the rejection is read and fixed, and the claim goes as a new one.
  3   Sent twice or more with no answer: find out why first.
  4   The first-filing limit has passed or is days away: that day leads.
  5   (with 16 and 20) The payer named is the one the claim was sent to, by the newest claim file: its limit and its portal.
      Where only another payer answered, with $0 and no reason, that one is called first.
  6   A plan's own name ("UHC Dual Complete") falls in its company's group, with its prices.
  8   A claim EMA's own books hold nothing for cannot be checked; an answer posted in EMA is read there.
  9   "Ready for posting" that is another payer's answer is no answer of this one.
  10  Pathology billed again under another day and paid there: the first send is superseded.
  11  (with 13 and 19) The claim, or its visit under a new claim number, went out since: it waits for that send's answer,
      and once a payer gives one it is off the list.
  12  A $0 answer posted in EMA whose price the patient settled is done.
  14  EMA's "Invalid": say what is invalid, fix that field, send once. A surgery center's claim too, with its amount.
  15  A payer whose remittances of those weeks look missing here is looked up before anything is sent again.
  18  Refused by its own payer for no coverage that day: find the plan that covered it.
  21  (with 23 and 24) The amount: a second procedure cut once, every unit of an add-on, no service left out in silence.
  22  A supplement as the only payer: Medicare's answer first, and the share it leaves.
  25  The second payer's claim in the batch goes with the first payer's remittance.

Every patient, claim, EMA claim number, check, date and amount here is invented (tests/ema_fixtures.py and the builders of
tests/test_detect_unanswered_more.py, tests/test_837_sends.py and tests/test_ema_wiring.py).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import appeals, ema_checks as ec, states as S, story, unanswered  # noqa: E402
from remitwatch.states import day  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.test_detect_unanswered_more import (BCP, _name, _rejected_world, _world, activity, chases, run)  # noqa: E402
from tests.test_ema_wiring import adj, charge, load, pay  # noqa: E402

KINDS = ["file", "compact"]
D = dt.date
TODAY = "2026-06-10"
BCBS = "Anthem / BCBS"


def drawer(s, f: dict, today: str = TODAY) -> dict:
    s.conn.row_factory = None
    return story.explain(s.conn, f["finding_id"], today=today)["next_step"]


def one_answer(s, f: dict, today: str = TODAY) -> str:
    """The step of an item, the same words in the drawer and in every list (the Worklist export, Ask, What to do)."""
    nxt = drawer(s, f, today)
    said = appeals.next_step(dict(f, evidence=json.loads(f["evidence"])))
    assert said == nxt["action"], (said, nxt["action"])
    return nxt["action"]


# ------------------------------------------------------------------------------------------------ 1: EMA's print batch
NEVER_FOR_A_BATCH = ("reject", "correct", "on file", "where it stands", "portal", "frequency 1")


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("check,signal", [("fresh", "NOT_SENT"), ("old", "NO_ANSWER")])
def test_1_a_claim_in_emas_print_batch_is_released_and_sent_as_a_first_claim(tmp_path, kind, monkeypatch, check, signal):
    """EMA claim 512: Blue Cross's 99213 of April 6, charged April 8, "Batched for Printing" ever since. While that status is
    fresh the not-sent check lists it; once it is old, Production's never-answered check does. No claim file sent it. Both
    say the same: release it from the print batch and send it to Blue Cross as a first claim by its first-filing day."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _rejected_world(s, lg, tmp_path, n=512, svc=D(2026, 4, 6), status="Batched for Printing",
                    ar_status="Batched for Printing" if check == "fresh" else None)
    run(s, lg)
    f = next(r for r in chases(s).values() if r["ema_link"] == F.link_no(512))
    assert (f["signal"], f["work_state"]) == (signal, "work_now"), (f["signal"], f["work_state"], f["state_rule"])
    act = one_answer(s, f)
    assert act.startswith(f"Release it from EMA's print batch and send it to {BCBS} as a first claim: "), act
    assert "It can go electronically or on paper." in act, act
    file_by, _limit = ec._filing(BCBS, "commercial", "2026-04-06", BCP)
    assert f"by {day(file_by)}, its first-filing limit" in act, act
    nxt = drawer(s, f)
    every = " ".join([act] + nxt["steps"]).lower()
    assert not [w for w in NEVER_FOR_A_BATCH if w in every], every
    assert "print batch" in f["title"] or "Batched for Printing" in f["title"], f["title"]
    assert "no answer" not in f["title"], f["title"]
    assert "print batch" in f["state_basis"], f["state_basis"]
    assert "answers 95%" not in story.explain(s.conn, f["finding_id"], today=TODAY)["verdict"]["sentence"]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_1_the_exports_print_batch_claim_says_the_same(tmp_path, kind):
    """EMA's weekly exports still show a bill made September 1 in the print batch on November 15 (REJECTED_PRE_PAYER by its
    signal): never "read the rejection" or "send the corrected claim"."""
    from tests.test_837_sends import _chased, _remits, _store, _visits
    from tests.test_workable import ema
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, _visits(), "20260920")
    c = s.conn
    ema(c, "CB0000X01C017", bill_created="2026-09-01", service_date="2026-09-01", source_sha256="charges-1115")
    ema(c, "CB0000X01C017", family="claim_status", claim_status="Batched for Printing", source_sha256="status-1115",
        service_date="2026-09-01")
    for name, sha, fam in (("Claim & Claim Status 11-15.xlsx", "status-1115", "claim_status"),
                           ("Encounter & Charge Lines 11-15.xlsx", "charges-1115", "charge_lines")):
        c.execute("INSERT INTO ema_sources (source_name, sha256, family, created_at, rows, recorded_at) VALUES (?,?,?,?,?,?)",
                  (name, sha, fam, "2026-11-15T08:00:00", 2, "2026-11-15T09:00:00"))
    c.commit()
    f = _chased(s, "t1", today="2026-11-16")["CB0000X01C017"]
    assert f["signal"] == "REJECTED_PRE_PAYER"
    s.conn.row_factory = None
    nxt = story.explain(s.conn, f["finding_id"], today="2026-11-16")["next_step"]
    assert nxt["action"].startswith(f"Release it from EMA's print batch and send it to {BCBS} as a first claim"), nxt["action"]
    every = " ".join([nxt["action"]] + nxt["steps"]).lower()
    assert not [w for w in NEVER_FOR_A_BATCH if w in every], every
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_1_a_billing_note_nobody_read_comes_first_and_the_same_step_follows(tmp_path, kind, monkeypatch):
    """The same claim with a billing note RemitWatch cannot read: the note is read first, and what follows is the release
    from the print batch, never "send the corrected claim" or "ask the payer where it stands"."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk, svc = F.link_no(513), D(2026, 4, 6)
    load(s, lg, tmp_path, [charge(lk, cpt="99213", amount=150, patient=_name(513), svc=svc, posted=D(2026, 4, 8),
                                  status="Batched for Printing")] + activity(D(2026, 4, 20), 563))
    ar = [F.ar_row(claim=F.claim_id(513), link=lk, status="Batched for Printing", current=150, aging=D(2026, 6, 1), svc=svc,
                   patient=_name(513), note="WO per LM")]
    load(s, lg, tmp_path, activity(D(2026, 6, 5), 573, lag=10) + activity(D(2026, 5, 20), 583, lag=5), ar)
    run(s, lg)
    f = next(r for r in chases(s).values() if r["ema_link"] == lk)
    assert f["state_rule"] == "note_unread", (f["signal"], f["state_rule"], f["state_basis"])
    act = drawer(s, f)["action"]
    assert act.startswith("Read EMA's billing note on this claim first"), act
    assert f"otherwise release it from EMA's print batch and send it to {BCBS} as a first claim" in act, act
    assert "corrected claim" not in act and "where it stands" not in act, act
    lg.close()
    s.close()


@pytest.mark.parametrize("ev,batch", [
    ({"ema_status": "Batched for Printing", "never_reached": True}, "print"),
    ({"ema_status": "Batched for Sending", "not_sent": True}, "sending"),
    ({"ema_status": "PRINT QUEUE", "not_sent": True}, "print"),
    ({"ema_status": "Batched for Printing", "never_reached": True, "sent_837": {"day": "2026-04-09", "first": "2026-04-09"}}, None),
    ({"ema_status": "Payment Pending"}, None), ({"ema_status": "Rejected", "never_reached": True}, None), ({}, None)])
def test_1_only_a_batch_with_no_send_on_file_is_one(ev, batch):
    """A claim a claim file sent is no longer in the batch, whatever EMA's status says; any other status is no batch."""
    f = {"signal": "NO_ANSWER", "payer_group": BCBS, "evidence": ev}
    assert unanswered.batch_of(f) == batch


# ------------------------------------------------------------------------------- 2 and 14: rejected, and EMA's "Invalid"
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("fresh", [True, False])
def test_2_a_rejected_claim_is_read_fixed_and_sent_as_a_new_claim(tmp_path, kind, monkeypatch, fresh):
    """EMA claim 514: Blue Cross's 99213, "Rejected". Fresh, the rejected check lists it; old, Production's never-answered
    check. The payer never got it, so nobody is asked whether it is on file: the rejection is read, fixed, and the claim
    goes as a new one by its first-filing day."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _rejected_world(s, lg, tmp_path, n=514, svc=D(2026, 4, 6), status="Rejected", ar_status="Rejected" if fresh else None)
    run(s, lg)
    f = next(r for r in chases(s).values() if r["ema_link"] == F.link_no(514))
    assert f["signal"] == ("REJECTED_PRE_PAYER" if fresh else "NO_ANSWER")
    act = one_answer(s, f)
    assert act.startswith("Open the clearinghouse's rejection of this claim in EMA, fix what it names, and send it again: "), act
    assert f"{BCBS} never got it, and it goes there as a new claim" in act, act
    file_by, _limit = ec._filing(BCBS, "commercial", "2026-04-06", BCP)
    assert f"by {day(file_by)}, its first-filing limit" in act, act
    assert "is it on file" not in act and "portal" not in act, act
    assert "rejected" in f["state_basis"].lower(), f["state_basis"]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("fresh,signal", [(True, "NOT_SENT"), (False, "NO_ANSWER")])
def test_14_an_invalid_claim_says_to_find_what_is_invalid(tmp_path, kind, monkeypatch, fresh, signal):
    """EMA claim 515, "Invalid": a field on it is wrong and it never went out."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _rejected_world(s, lg, tmp_path, n=515, svc=D(2026, 4, 6), status="Invalid", ar_status="Invalid" if fresh else None)
    run(s, lg)
    f = next(r for r in chases(s).values() if r["ema_link"] == F.link_no(515))
    assert f["signal"] == signal, f["signal"]
    act = one_answer(s, f)
    assert act.startswith("Read what is invalid on this claim in EMA") and "fix that field, then send it once" in act, act
    assert "batch" not in act and "is it on file" not in act, act
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("status", ["Invalid", "Rejected", "Batched for Printing"])
@pytest.mark.parametrize("fresh", [True, False])
def test_14_a_surgery_center_claim_that_never_left_is_fixed_and_sent_never_asked_after(tmp_path, kind, monkeypatch, fresh, status):
    """EMA claim 553, the surgery center's own claim of April 6 for an excision (11402, $900), which EMA calls Invalid (or
    Rejected, or left in its print batch) in its report of April 20, or of June 1. It never reached the payer, so no remittance
    and no EOB of it exists anywhere: the step fixes it and sends it as a new claim by the first-filing limit, with what it is
    worth, never "get the facility's EOB" or "ask the payer". Before, the rule for a surgery center's claims with no source for
    their answers put it on Can't check."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    svc, seen = D(2026, 4, 6), D(2026, 6, 1) if fresh else D(2026, 4, 20)
    _paid_codes(s, tmp_path, [("99213", "150.00", "70.00")], n=6)
    one = [charge(F.link_no(553), cpt="11402", amount=900, patient=_name(553), svc=svc, posted=D(2026, 4, 8), status=status)]
    at = [F.ar_row(claim=F.claim_id(553, facility=True), link=F.link_no(553), status=status, current=900, aging=seen, svc=svc, patient=_name(553),
                   cpt="11402")]
    load(s, lg, tmp_path, one + activity(D(2026, 4, 20), 603), None if fresh else at)
    load(s, lg, tmp_path, activity(D(2026, 6, 5), 613, lag=10) + activity(D(2026, 5, 20), 623, lag=5), at if fresh else None)
    run(s, lg)
    f = next(r for r in chases(s).values() if r["ema_link"] == F.link_no(553))
    assert f["signal"] in (("NOT_SENT", "REJECTED_PRE_PAYER") if fresh else ("NO_ANSWER",)), f["signal"]
    assert (f["work_state"], f["shortfall_cents"] or 0) > ("work_now", 0) and f["work_state"] == "work_now", (
        f["work_state"], f["state_rule"], f["state_basis"], f["shortfall_cents"])
    act = one_answer(s, f)
    assert act.startswith({"Invalid": "Read what is invalid on this claim", "Rejected": "Open the clearinghouse's rejection",
                           "Batched for Printing": "Release it from EMA's print batch"}[status]), act
    assert "EOB" not in act and "where it stands" not in act, act
    lg.close()
    s.close()


def test_14_an_invalid_claim_that_went_out_before_goes_with_the_proof_of_that_send():
    """Its first-filing limit passed: it is sent once, with proof of the first filing."""
    f = {"signal": "REJECTED_PRE_PAYER", "payer_group": BCBS, "service_date": "2026-01-05",
         "evidence": {"ema_status": "Invalid", "sent_837": {"day": "2026-01-09", "first": "2026-01-09", "sends": 1}}}
    said = unanswered.says(f, "2026-04-05", TODAY)
    assert "send it with proof it was first sent on time" in said, said


# ------------------------------------------------------------------------------------- 3 and 4: sent again and again; late
def _sent(sends: int, first: str, last: str, **ev) -> dict:
    return {"signal": "NO_ANSWER", "payer_group": "Testcare Health", "service_date": "2026-03-02", "procedure_code": "99214",
            "evidence": {"sent": last, "codes": ["99214"], "sent_837": {"day": last, "first": first, "sends": sends}, **ev}}


def test_3_a_claim_sent_again_and_again_is_looked_into_before_it_goes_again():
    """Sent March 4, April 6 and May 6 and never answered: one more send alone changes nothing."""
    f = _sent(3, "2026-03-04", "2026-05-06", file_by="2026-08-29")
    said = story._unanswered_says(f, "2027-02-25", TODAY)
    assert said.startswith("Find out why before you send it again: it went to Testcare Health 3 times (Mar 4, 2026 to May 6, 2026) "
                           "with no answer."), said
    assert "covered on Mar 2, 2026" in said and "clearinghouse's reports" in said, said
    assert "by Aug 29, 2026" in said, said
    twice = story._unanswered_says(_sent(2, "2026-03-04", "2026-05-06"), "2026-08-29", TODAY)
    assert "twice (Mar 4, 2026 to May 6, 2026)" in twice, twice


def test_3_one_send_or_two_files_of_one_day_is_no_second_try():
    """The same claim in two files of one day is one send: the usual question comes first (is it on file?)."""
    assert story._unanswered_says(_sent(2, "2026-05-06", "2026-05-06", file_by="2026-08-29"), "2027-02-25", TODAY) is None
    assert story._unanswered_says(_sent(1, "2026-05-06", "2026-05-06", file_by="2026-08-29"), "2027-02-25", TODAY) is None


@pytest.mark.parametrize("file_by,when", [("2026-06-01", "passed on Jun 1, 2026"), ("2026-06-15", "is Jun 15, 2026")])
def test_4_a_first_filing_limit_passed_or_days_away_leads(file_by, when):
    """Sent once on time and never answered; its first-filing limit passed nine days ago, or is five days away."""
    f = _sent(1, "2026-03-04", "2026-03-04", file_by=file_by)
    said = story._unanswered_says(f, "2026-11-28", TODAY)
    assert said.startswith(f"Look it up today: its first-filing limit {when}."), said
    assert "send it again at once as a new claim, with proof it was first sent on time" in said, said


def test_4_a_limit_weeks_away_keeps_the_usual_step():
    f = _sent(1, "2026-03-04", "2026-03-04", file_by="2026-07-20")
    assert story._unanswered_says(f, "2026-11-28", TODAY) is None


# ------------------------------------------------------------------------- 5, 16 and 20: the payer the claim was sent to
def _exports(s, *claims: tuple, seen: str = "2026-11-15") -> None:
    """EMA's weekly exports of one day: (claim id, the day the bill was made and sent, EMA's payer)."""
    from tests.test_workable import ema
    c = s.conn
    for cid, on, payer in claims:
        ema(c, cid, bill_created=on, service_date=on, payer=payer, source_sha256="charges-1115")
        ema(c, cid, family="claim_status", claim_status="Submitted", claim_submission_date=on, service_date=on, payer=payer,
            source_sha256="status-1115")
    for name, sha, fam in (("Claim & Claim Status 11-15.xlsx", "status-1115", "claim_status"),
                           ("Encounter & Charge Lines 11-15.xlsx", "charges-1115", "charge_lines")):
        c.execute("INSERT INTO ema_sources (source_name, sha256, family, created_at, rows, recorded_at) VALUES (?,?,?,?,?,?)",
                  (name, sha, fam, f"{seen}T08:00:00", len(claims), f"{seen}T09:00:00"))
    c.commit()


@pytest.mark.parametrize("kind", KINDS)
def test_5_the_payer_is_the_one_the_claim_file_sent_it_to_not_emas_payer_today(tmp_path, kind):
    """Two 99214s of September 14, made and sent that day. X07: EMA's exports name Testcare Life, the claim file sent it to
    UMR (the plan's administrator). X08: EMA's exports and the claim file name one company two ways. X07 is UMR's: its
    title, its day and its step name UMR, and what EMA calls the payer stays on the evidence. X08 stays as EMA names it."""
    from tests.test_837_sends import V, _chased, _remits, _store, _visits, clm837, send
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, _visits(), "20261110")
    _exports(s, ("CB0000X07C017", "2026-09-14", "Testcare Life"), ("CB0000X08C017", "2026-09-14", "Anthem Blue Cross Test"))
    send(s, tmp_path, [clm837("CB0000X07C017", V, payer=("UMR", "39026")),
                       clm837("CB0000X08C017", V, payer=("BCBS TEST", "ANTHM"))], "20260914")
    got = _chased(s, "t1", today="2026-11-16")
    f = got["CB0000X07C017"]
    assert (f["payer_group"], f["payer_kind"], f["payer_name"]) == ("UMR", "commercial", "UMR"), (f["payer_group"], f["payer_name"])
    ev = json.loads(f["evidence"])
    assert ev["payer_in_ema"] == "Testcare Life" and "UMR" in f["title"] and "Testcare Life" not in f["title"], f["title"]
    assert f["deadline_basis"] and "UMR" in (drawer(s, f, "2026-11-16")["action"]), drawer(s, f, "2026-11-16")["action"]
    assert got["CB0000X08C017"]["payer_group"] == BCBS and got["CB0000X08C017"]["payer_name"] == "Anthem Blue Cross Test"
    s.close()


@pytest.mark.parametrize("sends", [1, 2])
@pytest.mark.parametrize("kind", KINDS)
def test_5_a_claim_that_went_to_a_plans_network_is_asked_after_there(tmp_path, kind, sends):
    """Payer id 90210 is a network's: it passes the claims on, and the plan behind it (Testcare Life) answers them. The claim is listed under
    that plan, whose portal never saw it under its own name; the step starts where the claim file says it went. The other claim went to
    the plan it is listed under, by another spelling of its name: nothing to add."""
    from tests.test_837_sends import V, _chased, _remits, _store, _visits, answer, clm837, send
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, _visits(), "20261110")
    known = [f"CB000{n}C017" for n in range(6201, 6206)]
    net, plan = ("RIVERBEND HEALTH NETWORK", "90210"), ("TESTCARE LIFE", "90211")
    send(s, tmp_path, [clm837(c, V, payer=net) for c in known] + [clm837("CB0000X13C017", V, payer=net), clm837("CB0000X14C017", V, payer=plan)], "20260915")
    if sends == 2:
        send(s, tmp_path, [clm837("CB0000X13C017", V, payer=net)], "20261001")
    _remits(s, tmp_path, [answer(c) for c in known], "20261110", payer="TESTCARE LIFE", payer_id="90210")
    got = _chased(s, "t1", today="2026-11-16")
    a, b = (drawer(s, got[c], "2026-11-16") for c in ("CB0000X13C017", "CB0000X14C017"))
    assert got["CB0000X13C017"]["payer_group"] == got["CB0000X14C017"]["payer_group"] == "Testcare Life"
    said = " ".join([a["action"], *a["steps"]])
    assert "RIVERBEND HEALTH NETWORK" in said, said
    if sends == 2:
        assert "The claim file shows that it went to RIVERBEND HEALTH NETWORK: ask there first." in a["steps"], a["steps"]
    assert any(x.startswith("Ask RIVERBEND HEALTH NETWORK: ") for x in a["steps"]), a["steps"]
    if sends == 1:
        assert a["action"].startswith("Look the claim up with RIVERBEND HEALTH NETWORK, where it was sent, and if they do not know it with Testcare Life: "
                                      "is it on file?"), a["action"]
    assert "RIVERBEND" not in " ".join([b["action"], *b["steps"]]) and "where it was sent" not in b["action"], b["action"]
    s.close()


@pytest.mark.parametrize("listed, sent_to, says", [
    ("Humana", "HUMANA INC", None), ("Humana Medicare Advantage", "HUMANA", None), ("Anthem / BCBS", "ANTHEM BLUE CROSS", None), ("Humana", "", None),
    ("Humana", "RIVERBEND HEALTH NETWORK", "RIVERBEND HEALTH NETWORK"), ("UnitedHealthcare", "UMR", "UMR")])
def test_5_one_company_by_another_name_is_no_other_payer(listed, sent_to, says):
    """The claim file writes a payer's name its own way: that is where the claim went only when it is another company's."""
    from remitwatch import unanswered
    f = {"signal": "NO_ANSWER", "payer_group": listed, "payer_name": sent_to, "evidence": json.dumps({"sent_837": {"payer": sent_to}})}
    assert unanswered.went_to(f) == says


@pytest.mark.parametrize("kind", KINDS)
def test_5_one_payer_id_two_plans_the_claim_files_payer_name_says_which(tmp_path, kind):
    """Payer id 68069 serves the marketplace plan (Ambetter, which answered five claims) and the Medicare Advantage plan of
    one company. A claim sent under it to 'WELLCARE MEDICARE' is the Medicare Advantage plan's, with that plan's own filing
    limit; one sent to 'AMBETTER' stays the marketplace plan's."""
    from tests.test_837_sends import V, _chased, _remits, _store, _visits, answer, clm837, send
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, _visits(), "20261110")
    known = [f"CB000{n}C017" for n in range(6101, 6106)]
    send(s, tmp_path, [clm837(c, V, payer=("AMBETTER", "68069")) for c in known]
         + [clm837("CB0000X11C017", V, payer=("WELLCARE MEDICARE", "68069")), clm837("CB0000X12C017", V, payer=("AMBETTER", "68069"))],
         "20260915")
    _remits(s, tmp_path, [answer(c) for c in known], "20261110", payer="AMBETTER", payer_id="68069")
    got = _chased(s, "t1", today="2026-11-16")
    a, b = got["CB0000X11C017"], got["CB0000X12C017"]
    assert (a["payer_group"], a["payer_kind"]) == ("WellCare / Ambetter (Centene)", "medicare_advantage"), (a["payer_group"], a["payer_kind"])
    assert (b["payer_group"], b["payer_kind"]) == ("Ambetter (Centene)", "commercial"), (b["payer_group"], b["payer_kind"])
    assert json.loads(a["evidence"])["file_by"] == ec._filing(a["payer_group"], a["payer_kind"], "2026-09-14", "WELLCARE MEDICARE")[0]
    s.close()


def _votes(*rows) -> dict:
    from collections import Counter
    out: dict = {}
    for pid, group, n in rows:
        out.setdefault(pid, Counter())[group] += n
    return out


@pytest.mark.parametrize("name,pid,place,want", [
    # the second payer's Medicaid plan under the id of the company's Medicare Advantage plan (16)
    ("UNITEDHEALTHCARE COMMUNITY PLAN", "87726", "S", ("UnitedHealthcare Medicaid", "medicaid")),
    ("UNITEDHEALTHCARE COMMUNITY PLAN MEDICAID", "87726", "S", ("UnitedHealthcare Medicaid", "medicaid")),
    # sent to it as the first payer: the answers under the id say which plan (measured before, kept)
    ("UNITEDHEALTHCARE COMMUNITY PLAN MEDICAID", "87726", "P", ("UnitedHealthcare Medicare Advantage", "medicare_advantage")),
    ("UNITEDHEALTHCARE", "87726", "P", ("UnitedHealthcare Medicare Advantage", "medicare_advantage")),
    ("UHC DUAL COMPLETE", "87726", "P", ("UnitedHealthcare Medicare Advantage", "medicare_advantage")),
    ("HUMANA GOLD PLUS", "61101", "P", ("Humana Medicare Advantage", "medicare_advantage")),
    ("OPTUM TEST", "VACCN", "P", ("VA Community Care", "va")),
    ("INDIANA MEDICAID", "87726", "P", ("Medicaid IN", "medicaid")),
    (None, "nobody", None, ("Unknown", "other"))])
def test_5_whom_a_claim_file_sent_a_claim_to(name, pid, place, want):
    votes = _votes(("87726", ("UnitedHealthcare Medicare Advantage", "medicare_advantage"), 30), ("87726", ("UnitedHealthcare", "commercial"), 12),
                   ("61101", ("Humana", "commercial"), 9))
    assert unanswered.sent_to(pid, name, votes, place) == want


UHC, UHC_MA = ("UnitedHealthcare", "commercial"), ("UnitedHealthcare Medicare Advantage", "medicare_advantage")


@pytest.mark.parametrize("name,own,place,want", [
    # nine in ten claims sent under this very name were answered as the company's commercial plans: so was this one, though most
    # claims under the id are its Medicare Advantage plan's
    ("United HealthCare of all states", {UHC: 45, UHC_MA: 5}, "P", UHC), ("United HealthCare of all states", {UHC: 45, UHC_MA: 5}, "S", UHC),
    ("United HealthCare of all states", {UHC: 39, UHC_MA: 11}, "P", UHC),
    # a state in the name of a company's Medicaid plan: its own answers say it is that company's, never the state's own Medicaid
    ("Humana Healthy Horizons Medicaid", {("Humana Medicaid", "medicaid"): 12}, "P", ("Humana Medicaid", "medicaid")),
    # too few answers, or no plan with most of them: the id's answers, as before
    ("United HealthCare of all states", {UHC: 9}, "P", UHC_MA), ("United HealthCare of all states", {UHC: 25, UHC_MA: 25}, "P", UHC_MA),
    # a name that says one kind of plan stays that kind, whatever name the plan's remittances carry: Aetna's Medicare Advantage plan
    # answers as plain "Aetna"; a fund's claims are answered by Medicare, which pays first; a network's by its administrators
    ("UHC DUAL COMPLETE", {UHC: 45}, "P", UHC_MA), ("AARP Medicare Advantage", {("Self-funded plan TPAs", "commercial"): 41}, "P", UHC_MA),
    ("TESTGAP FUND", {("Medicare KY (CGS J15)", "medicare"): 38}, "P", UHC_MA),
    # a company's Medicaid plan as the second payer is that plan, whatever its claims as a first payer were answered as
    ("UNITEDHEALTHCARE COMMUNITY PLAN MEDICAID", {UHC_MA: 30}, "S", ("UnitedHealthcare Medicaid", "medicaid")),
    # the VA's network goes by its id
    ("OPTUM TEST", {UHC: 30}, "P", ("VA Community Care", "va"))])
def test_5_the_answers_to_claims_sent_under_the_same_name_say_which_plan(name, own, place, want):
    from collections import Counter
    pid = "VACCN" if name == "OPTUM TEST" else "87726"
    votes = _votes(("87726", UHC_MA, 60), ("87726", UHC, 40), ("61101", ("Humana Medicare Advantage", "medicare_advantage"), 40))
    assert unanswered.sent_to(pid, name, votes, place, {unanswered.name_key(pid, name.lower()): Counter(own)}) == want


@pytest.mark.parametrize("exports", [False, True], ids=["the claim files alone", "EMA's weekly exports too"])
@pytest.mark.parametrize("kind", KINDS)
def test_5_a_claim_to_the_companys_commercial_plans_keeps_their_90_days(tmp_path, kind, exports):
    """Four claims of 28 Dec 2026: sent to UnitedHealthcare's commercial plans, shown as its Medicare Advantage plan's with a year to
    send them again. The commercial plans' own 90 days had passed, so only proof of the first send could still save them."""
    from tests.test_837_sends import V, _chased, _remits, _store, _visits, answer, clm837, send
    s = _store(tmp_path, kind)
    name, dual = ("UNITED HEALTHCARE OF ALL STATES", "87726"), ("UHC DUAL COMPLETE", "87726")
    _remits(s, tmp_path, _visits(), "20261110")
    com, adv = [f"CB000{n}C017" for n in range(6201, 6213)], [f"CB000{n}C017" for n in range(6301, 6331)]
    send(s, tmp_path, [clm837(c, V, payer=name) for c in com] + [clm837(c, V, payer=dual) for c in adv] + [clm837("CB0000X31C017", V, payer=name)], "20260915")
    _remits(s, tmp_path, [answer(c) for c in com], "20261110", payer="UNITED HEALTHCARE OF ALL STATES", payer_id="87726")
    _remits(s, tmp_path, [answer(c).replace("*0.00*12*", "*0.00*16*") for c in adv], "20261110", payer="UNITEDHEALTHCARE", payer_id="87726")
    if exports:
        from tests.test_workable import ema
        ema(s.conn, "CB0000X31C017", payer="United HealthCare of all states", payer_id="87726")
        ema(s.conn, "CB0000X31C017", family="claim_status", claim_status="Submitted", claim_submission_date="2026-09-15",
            payer="United HealthCare of all states", payer_id="87726")
        s.conn.commit()
    f = _chased(s, "t1", today="2026-11-16")["CB0000X31C017"]
    assert (f["payer_group"], f["payer_kind"]) == UHC, (f["payer_group"], f["payer_kind"])
    assert json.loads(f["evidence"])["file_by"] == ec._filing("UnitedHealthcare", "commercial", "2026-09-14", "UNITED HEALTHCARE OF ALL STATES")[0] == "2026-12-13"
    s.close()


# ------------------------------------------------------------------------------------------- 6: names in the wrong group
@pytest.mark.parametrize("name,group,kind", [
    ("UHC Dual Complete", "UHC Medicare Advantage", "medicare_advantage"), ("UHC Dual", "UHC Medicare Advantage", "medicare_advantage"),
    ("UHC MA HMO", "UHC Medicare Advantage", "medicare_advantage"), ("AARP MedicareComplete", "UHC Medicare Advantage", "medicare_advantage"),
    ("Humana Dual", "Humana Medicare Advantage", "medicare_advantage"), ("Aetna Dual", "Aetna Medicare Advantage", "medicare_advantage"),
    ("Wellcare Medicare", "WellCare / Ambetter (Centene)", "medicare_advantage"), ("Ambetter", "Ambetter (Centene)", "commercial"),
    ("UHC Integrated Services", "UHC Integrated Services (Wausau)", "commercial"),
    ("Palmetto GBA Railroad", "Railroad Medicare", "medicare"),
    # what the rules said before, unchanged
    ("Humana", "Humana", "commercial"), ("UNITEDHEALTHCARE", "UnitedHealthcare", "commercial"), ("Aetna", "Aetna", "commercial"),
    ("MANHATTAN LIFE", "Medicare Supplement carriers", "supplement"), ("UHC", "UnitedHealthcare", "commercial"),
    ("Individual Health Plan", "Individual Health Plan", "other")])
def test_6_a_plans_own_name_falls_in_its_companys_group(name, group, kind):
    from remitwatch import codes
    assert codes.normalize_payer(name) == (group, kind)


@pytest.mark.parametrize("kind", KINDS)
def test_6_a_dual_plan_is_priced_by_its_companys_medicare_advantage_remittances(tmp_path, kind):
    """UnitedHealthcare's Medicare Advantage remittances (its commercial name with filing indicator 16) allow $117.60 for the
    99214 on 25 claims. A claim sent to 'UHC DUAL COMPLETE' and never answered is worth that, never its $223.65 charge."""
    from tests.test_837_sends import V, _chased, _remits, _store, _visits, clm837, send
    s = _store(tmp_path, kind)
    paid = [c.replace("*0.00*12*", "*0.00*16*") for c in _visits()]
    assert all("*16*" in c for c in paid)
    _remits(s, tmp_path, paid, "20261110", payer="UNITEDHEALTHCARE", payer_id="87726")
    send(s, tmp_path, [clm837("CB0000X21C017", V, payer=("UHC DUAL COMPLETE", "86047"))], "20260915")
    f = _chased(s, "t1", today="2026-11-16")["CB0000X21C017"]
    assert (f["payer_group"], f["shortfall_cents"]) == ("UnitedHealthcare Medicare Advantage", 11760), (f["payer_group"], f["shortfall_cents"])
    s.close()


# --------------------------------------------------------------------- 7, 21, 23 and 24: the amount is the whole claim's
@pytest.mark.parametrize("name,place,want", [
    # another payer of the same kind shares the id, and most of the answers under it are its own: never whom this claim went to
    ("UNITEDHEALTHCARE COMMUNITY PLAN", "S", ("UnitedHealthcare Medicaid", "medicaid")),
    ("UNITEDHEALTHCARE COMMUNITY PLAN MEDICAID", "S", ("UnitedHealthcare Medicaid", "medicaid")),
    ("United Healthcare Medicaid Community Plan", "S", ("UnitedHealthcare Medicaid", "medicaid")),      # (as the claim files write it)
    ("United Healthcare Medicaid Community Plan", "T", ("UnitedHealthcare Medicaid", "medicaid")),
    # a claim that names that other payer went to it
    ("INDIANA MEDICAID", "S", ("Medicaid IN", "medicaid")),
    ("INDIANA MEDICAID", "P", ("Medicaid IN", "medicaid"))])
def test_a_claim_to_a_companys_medicaid_plan_is_never_read_as_the_states_own_medicaid(name, place, want):
    votes = _votes(("87726", ("Medicaid IN", "medicaid"), 40), ("87726", ("UnitedHealthcare Medicare Advantage", "medicare_advantage"), 30))
    assert unanswered.sent_to("87726", name, votes, place) == want


def test_the_answers_under_the_id_say_which_company_where_the_name_says_no_other_kind_of_plan():
    """A name of the same kind as the answers says nothing about the kind of plan: the claim went to the company that answers there."""
    votes = _votes(("61101", ("Humana Medicare Advantage", "medicare_advantage"), 40))
    assert unanswered.sent_to("61101", "AETNA MEDICARE ADVANTAGE", votes, "P") == ("Humana Medicare Advantage", "medicare_advantage")


def _paid_codes(s, tmp_path, codes: list[tuple], n: int = 25, payer: str = "BLUE CROSS TEST", start: int = 1,
                pay_date: str = "20260415") -> None:
    """`n` claims for each (code, charge, allowed), one line each, paid in full by the payer: its usual price of each code."""
    from tests.test_837_sends import _remits
    from tests.test_features import claim, svc
    out = []
    for j, (code, charged, allowed) in enumerate(codes):
        rest = float(charged) - float(allowed)
        out += [claim(start + 100 * j + i, svc(code, charged, allowed, allowed, f"CAS*CO*45*{rest:.2f}~")) for i in range(n)]
    _remits(s, tmp_path, out, pay_date, payer=payer, payer_id="BCT01")


def _held_claims(s, lg, tmp_path, claims: dict[int, list[tuple]], status: str) -> None:
    """EMA claims of April 6 to Blue Cross ({number: [(code, charge in dollars, units)]}), each with its own patient, status
    `status` in Production of April and in the A/R of June 1."""
    svc, first = D(2026, 4, 6), min(claims)
    rows = [charge(F.link_no(n), cpt=c, amount=chg, units=float(u), patient=_name(n), svc=svc, posted=D(2026, 4, 8), status=status)
            for n, lines in claims.items() for c, chg, u in lines]
    load(s, lg, tmp_path, rows + activity(D(2026, 4, 20), first + 50))
    ar = [F.ar_row(claim=F.claim_id(n), link=F.link_no(n), status=status, current=chg, aging=D(2026, 6, 1), svc=svc, patient=_name(n), cpt=c)
          for n, lines in claims.items() for c, chg, _u in lines]
    load(s, lg, tmp_path, activity(D(2026, 6, 5), first + 60, lag=10) + activity(D(2026, 5, 20), first + 70, lag=5), ar)


def _item(s, n: int) -> dict:
    return next(r for r in chases(s).values() if r["ema_link"] == F.link_no(n))


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("status,signal", [("Batched for Printing", "NOT_SENT"), ("Rejected", "REJECTED_PRE_PAYER")])
def test_23_every_unit_of_an_add_on_code_counts(tmp_path, kind, monkeypatch, status, signal):
    """Blue Cross allows $90 for 11102 and $40 for each 11103, $60 for 17000 and $5 for each 17003. A claim with 11102 and
    11103 x2 is worth $170, never $130; one with 17000 and 17003 x20 is worth $60 and thirteen times $5 (17003's own
    definition ends at the 14th lesion)."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _paid_codes(s, tmp_path, [("11102", "200.00", "90.00"), ("11103", "100.00", "40.00"), ("17000", "150.00", "60.00"), ("17003", "20.00", "5.00")])
    _held_claims(s, lg, tmp_path, {521: [("11102", 200, 1), ("11103", 200, 2)], 522: [("17000", 150, 1), ("17003", 400, 20)]}, status)
    run(s, lg)
    f = _item(s, 521)
    assert (f["signal"], f["shortfall_cents"]) == (signal, 9000 + 2 * 4000), (f["signal"], f["shortfall_cents"], f["evidence"])
    assert _item(s, 522)["shortfall_cents"] == 6000 + 13 * 500, _item(s, 522)["evidence"]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("status", ["Batched for Printing", "Rejected"])
def test_21_a_second_procedure_is_cut_once_and_a_single_one_never(tmp_path, kind, monkeypatch, status):
    """Blue Cross allows $200 for 11602 and $120 for 11102. Both on one claim: $200 and half of $120. A visit (99213, $70)
    with one procedure: the procedure at its whole price."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _paid_codes(s, tmp_path, [("11602", "500.00", "200.00"), ("11102", "300.00", "120.00"), ("99213", "150.00", "70.00")])
    _held_claims(s, lg, tmp_path, {523: [("11602", 500, 1), ("11102", 300, 1)], 524: [("99213", 150, 1), ("11102", 300, 1)]}, status)
    run(s, lg)
    assert _item(s, 523)["shortfall_cents"] == 20000 + 6000, _item(s, 523)["evidence"]
    assert _item(s, 524)["shortfall_cents"] == 7000 + 12000, _item(s, 524)["evidence"]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("status", ["Batched for Printing", "Rejected"])
def test_24_a_line_with_no_price_is_counted_by_medicares_list_or_named(tmp_path, kind, monkeypatch, status):
    """Blue Cross's price of the 99213 is known ($70), and it has paid too few claims to measure what it pays of a charge.
    96904 ($300) is priced by Medicare's list; the drug J0717 ($400) by nothing on file: the claim's amount says the drug
    comes on top, with its charge."""
    from remitwatch.mpfs import medicare_amount
    s, lg = _world(tmp_path, kind, monkeypatch)
    _paid_codes(s, tmp_path, [("99213", "150.00", "70.00")], n=6)
    _held_claims(s, lg, tmp_path, {525: [("99213", 150, 1), ("96904", 300, 1), ("J0717", 400, 1)]}, status)
    run(s, lg)
    f = _item(s, 525)
    fee = medicare_amount("2026", "KY", "96904")
    assert fee and f["shortfall_cents"] == 7000 + min(fee, 30000), (f["shortfall_cents"], fee, f["evidence"])
    ev = json.loads(f["evidence"])
    assert ev["unsized_lines"] == [["J0717", "2026-04-06", 40000]], ev.get("unsized_lines")
    assert "J0717 ($400.00 billed)" in f["hint"] and "comes on top" in f["hint"], f["hint"]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("source", ["production", "claim files", "weekly exports"])
def test_24_a_never_answered_claims_largest_service_is_in_its_amount_whichever_report_lists_it(tmp_path, kind, monkeypatch, source):
    """EMA claim 581, never answered: a 99213 ($150, a price of Blue Cross's on file), 77600 ($900, which Blue Cross has never paid here)
    and the drug J0717 ($400). Production, the claim files or the weekly exports list it. 77600, its largest service, is
    counted at Medicare's price and the item says on which basis; the drug, which no price list here has, is counted by the
    share of a charge Blue Cross pays where that is known, else named as left out with its charge. Before, the amount could leave the largest service out without a word (the hand read of 24 Dec)."""
    from remitwatch.mpfs import medicare_amount
    from tests.test_837_sends import clm837
    from tests.test_workable import ema
    s, lg = _world(tmp_path, kind, monkeypatch)
    _paid_codes(s, tmp_path, [("99213", "150.00", "70.00")], n=6, pay_date="20260604")
    svc, lines = D(2026, 3, 2), [("99213", 150), ("77600", 900), ("J0717", 400)]
    if source == "weekly exports":
        bc = dict(payer=BCP, payer_id="BCT01", patient_id="EMA581", service_date="2026-03-02")
        for code, amount in lines:
            ema(s.conn, F.claim_id(581), cpt=code, bill_created="2026-03-04", charges_cents=amount * 100, **bc)
            ema(s.conn, F.claim_id(581), family="claim_status", claim_status="Payment Pending", cpt=code, claim_submission_date="2026-03-05", **bc)
        s.conn.commit()
        load(s, lg, tmp_path, activity(D(2026, 6, 5), 641, lag=10))
    else:
        rows = [charge(F.link_no(581), cpt=code, amount=amount, patient=_name(581), svc=svc, posted=D(2026, 3, 4), status="Payment Pending", payer=BCP,
                       primary=BCP) for code, amount in lines]
        sent = ([clm837(F.claim_id(581), [(code, f"{amount}.00", "20260302") for code, amount in lines], payer=("BLUE CROSS TEST", "BCT01"), who=_who(581))]
                if source == "claim files" else [])
        ar = [F.ar_row(claim=F.claim_id(581), link=F.link_no(581), status="Payment Pending", current=amount, aging=D(2026, 6, 1), svc=svc,
                       patient=_name(581), cpt=code, primary=BCP) for code, amount in lines]
        if sent:
            _sent_beside_ema(s, lg, tmp_path, sent, rows, ar)
        else:
            load(s, lg, tmp_path, rows + activity(D(2026, 6, 5), 641, lag=10), ar)
    run(s, lg)
    got = [r for r in chases(s).values() if r["ema_link"] == F.link_no(581) or r["patient_control_number"] == F.claim_id(581)]
    assert [(r["signal"], r["work_state"]) for r in got] == [("NO_ANSWER", "work_now")], [(r["signal"], r["work_state"], r["state_basis"]) for r in got]
    f, fee = got[0], medicare_amount("2026", "KY", "77600")
    ev = json.loads(f["evidence"])
    sizes = {x[0]: x[3] for x in ev["lines"] if x[3]}
    bases = dict(zip([x[0] for x in ev["lines"]], ev["line_basis"]))
    # (Medicare's price itself, or at Blue Cross's own level against Medicare's prices where that is measured: about 101% here)
    assert fee and abs(sizes["77600"] - fee) <= fee // 50 and "Medicare" in bases["77600"], (fee, ev["lines"], bases)
    assert f["shortfall_cents"] == sum(sizes.values()) and "99213" in sizes, (f["shortfall_cents"], sizes)
    if "J0717" not in sizes:            # (where Blue Cross's share of a charge can be measured, the drug has an amount too)
        assert ev["unsized_lines"] == [["J0717", "2026-03-02", 40000]], ev.get("unsized_lines")
        assert "J0717 ($400.00 billed)" in f["hint"] and "comes on top" in f["hint"], f["hint"]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_24_the_same_companys_other_plan_prices_a_code_before_medicares_list(tmp_path, kind, monkeypatch):
    """Anthem's Medicare Advantage plan has no payment of 96904 on file; Anthem's commercial plan allows $55 for it."""
    from tests.test_837_sends import _chased, _remits, _store, clm837, send
    from tests.test_features import claim, svc
    s = _store(tmp_path, kind)
    ma = [claim(i, svc("99214", "223.65", "117.60", "117.60", "CAS*CO*45*106.05~"), cfi="16") for i in range(1, 16)]
    com = [claim(200 + i, svc("96904", "300.00", "55.00", "55.00", "CAS*CO*45*245.00~")) for i in range(1, 26)]
    _remits(s, tmp_path, ma + com, "20261110")
    send(s, tmp_path, [clm837("CB0000X31C017", [("99214", "223.65", "20260914"), ("96904", "300.00", "20260914")],
                              payer=("ANTHEM MEDICARE ADVANTAGE", "00660"))], "20260915")
    f = _chased(s, "t1", today="2026-11-16")["CB0000X31C017"]
    assert f["payer_kind"] == "medicare_advantage" and f["shortfall_cents"] == 11760 + 5500, (f["payer_group"], f["shortfall_cents"], f["evidence"])
    s.close()


# --------------------------------------------------------------------------------- 25: the second payer's claim in the batch
@pytest.mark.parametrize("kind", KINDS)
def test_25_the_second_payers_claim_goes_with_the_first_payers_remittance(tmp_path, kind, monkeypatch):
    """Medicare paid EMA claim 526 on April 28 (posted that day); its claim to Testcare Health, the second payer, sits in
    EMA's print batch with $26 open. The step sends it to Testcare Health with Medicare's remittance, never "follow up with"
    a payer that never got a claim."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    med, sec = F.PAYERS["medicare"], F.PAYERS["commercial"]
    lk, svc = F.link_no(526), D(2026, 4, 6)
    two = dict(cpt="99213", patient=_name(526), svc=svc, payer=med, primary=med, secondary=sec)
    load(s, lg, tmp_path, [charge(lk, amount=150, posted=D(2026, 4, 8), status="Batched for Printing", **two),
                           pay(lk, "PAPER-526", 104, posted=D(2026, 4, 28), status="Batched for Printing", **two),
                           adj(lk, "CO-45", 20, posted=D(2026, 4, 28), contractual=True, status="Batched for Printing", **two)]
         + activity(D(2026, 4, 28), 576))
    ar = [F.ar_row(claim=F.claim_id(526), link=lk, status="Batched for Printing", coverage="Secondary", current=26, aging=D(2026, 6, 1),
                   svc=svc, patient=_name(526), primary=med, secondary=sec)]
    load(s, lg, tmp_path, activity(D(2026, 6, 5), 586, lag=10) + activity(D(2026, 5, 20), 596, lag=5), ar)
    run(s, lg)
    f = _item(s, 526)
    assert (f["signal"], f["payer_group"], f["shortfall_cents"]) == ("NOT_SENT", "Testcare Health", 2600), (f["signal"], f["payer_group"])
    act = one_answer(s, f)
    assert act.startswith("Take this claim out of EMA's print batch and send it to Testcare Health: it is the second payer, and needs ") \
        and "Medicare" in act and "Apr 28, 2026" in act, act
    assert "first claim" not in act and "follow up" not in act.lower(), act
    lg.close()
    s.close()


# ------------------------------------------------------------------------- 22: a supplement plan as the only payer named
@pytest.mark.parametrize("kind", KINDS)
def test_22_a_supplement_owes_only_what_medicare_leaves(tmp_path, kind):
    """Two claims to a Medicare supplement, never answered. X31's claim file gives it no place, and no answer of Medicare's is
    on file: Medicare pays first, so the step finds Medicare's answer, and the supplement owes about 20% of Medicare's price
    of the 99214, never all of it. X32 went as the second payer's claim: it is what Medicare left, as before."""
    from tests.test_837_sends import V, _chased, _remits, _store, _visits, clm837, send
    from tests.test_gap_unseen import clm837_second
    from remitwatch.mpfs import medicare_amount
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, _visits(), "20261110")
    sup = ("MUTUAL OF OMAHA", "71412")
    send(s, tmp_path, [clm837("CB0000X31C017", V, payer=sup).replace("SBR*P*", "SBR*U*")], "20260915")
    send(s, tmp_path, [clm837_second("CB0000X32C017", V, sup, "M0032", first="MEDICARE TEST", paid="60.00", left="17.25")], "20260915")
    got = _chased(s, "t1", today="2026-11-16")
    f, second = got["CB0000X31C017"], got["CB0000X32C017"]
    whole = medicare_amount("2026", "KY", "99214")
    assert f["payer_kind"] == "supplement" and f["shortfall_cents"] == round(whole * 0.2), (f["shortfall_cents"], whole, f["evidence"])
    assert second["shortfall_cents"] == 1725, second["shortfall_cents"]
    act = one_answer(s, f, "2026-11-16")
    assert act.startswith("Find Medicare's answer first: Medicare pays before a supplement, and nothing of Medicare's is on file for this "
                          "visit."), act
    assert "MUTUAL OF OMAHA" in act and "owes only what Medicare leaves" in act and "Sep 14, 2027" in act, act
    assert "Medicare Supplement carriers" not in act, act
    ordinary = drawer(s, second, "2026-11-16")["action"]
    assert "Find Medicare's answer first" not in ordinary, ordinary
    assert "MUTUAL OF OMAHA" in ordinary and "Medicare Supplement carriers" not in ordinary, ordinary
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_22_a_payer_the_claim_file_puts_first_is_no_supplement_whatever_its_name(tmp_path, kind):
    """Two invented plans, each sent a 99214 as the first payer (SBR01 P) and never answered. X33's name holds a word of the
    supplement carriers' (Omaha), X34's is under no rule: both are commercial first payers with no price of their own, so
    each is worth the best price the store knows (Medicare's list), whole, and nobody is told to find Medicare's answer.
    X35 went to X33's plan as the second payer, with what the first one left: that share, as before. A name alone, with no
    place on file, still falls where the rules put it."""
    from tests.test_837_sends import V, _chased, _remits, _store, _visits, clm837, send
    from tests.test_gap_unseen import clm837_second
    from remitwatch.mpfs import medicare_amount
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, _visits(), "20261110")
    named, unknown = ("OMAHA TESTWORKS PLAN", "T0033"), ("TESTWORKS EMPLOYEE HEALTH", "T0034")
    send(s, tmp_path, [clm837("CB0000X33C017", V, payer=named), clm837("CB0000X34C017", V, payer=unknown),
                       clm837_second("CB0000X35C017", V, named, "M0035", first="TESTCARE LIFE", paid="60.00", left="17.25")], "20260915")
    got = _chased(s, "t1", today="2026-11-16")
    whole = medicare_amount("2026", "KY", "99214")
    for x, (name, _id) in (("X33", named), ("X34", unknown)):
        f = got[f"CB0000{x}C017"]
        ev = json.loads(f["evidence"])
        assert (f["payer_kind"], f["shortfall_cents"]) == ("commercial", whole), (x, f["payer_kind"], f["shortfall_cents"], whole, ev["line_basis"])
        assert "medicare_first" not in ev and "Medicare's price list" in ev["line_basis"][0], ev
        act = drawer(s, f, "2026-11-16")["action"]
        assert name.lower() in act.lower() and "Medicare" not in act, act
    second = got["CB0000X35C017"]
    assert (second["payer_kind"], second["shortfall_cents"]) == ("supplement", 1725), (second["payer_kind"], second["shortfall_cents"])
    s.close()


@pytest.mark.parametrize("group,place,want", [
    (("Medicare Supplement carriers", "supplement"), "P", ("Medicare Supplement carriers", "commercial")),
    (("Testworks Employee Health", "other"), "P", ("Testworks Employee Health", "commercial")),
    (("Medicare Supplement carriers", "supplement"), "S", ("Medicare Supplement carriers", "supplement")),
    (("Medicare Supplement carriers", "supplement"), None, ("Medicare Supplement carriers", "supplement")),
    (("Testworks Employee Health", "other"), None, ("Testworks Employee Health", "other")),
    (("Unknown", "other"), "P", ("Unknown", "other")), (("Medicaid KY", "medicaid"), "P", ("Medicaid KY", "medicaid"))])
def test_22_only_the_first_place_makes_a_first_payer(group, place, want):
    assert unanswered.first_by_its_claim(group, place) == want


@pytest.mark.parametrize("kind", KINDS)
def test_22_a_rejected_claim_sent_to_a_first_payer_is_worth_the_whole_price_too(tmp_path, kind, monkeypatch):
    """EMA claim 529, a 99213 of April 6 to the plan whose name holds a supplement carrier's word: EMA calls it Rejected, and
    its claim file of April 9 had given that plan the first place. It is worth the whole price, never a supplement's share."""
    from tests.test_837_sends import clm837, send
    from remitwatch.mpfs import medicare_amount
    s, lg = _world(tmp_path, kind, monkeypatch)
    plan, svc = "Omaha Testworks Plan", D(2026, 4, 6)
    load(s, lg, tmp_path, [charge(F.link_no(529), patient=_name(529), status="Rejected", cpt="99213", amount=150, svc=svc, posted=D(2026, 4, 8),
                                  payer=plan, primary=plan)] + activity(D(2026, 6, 5), 588, lag=10),
         [F.ar_row(claim=F.claim_id(529), link=F.link_no(529), status="Rejected", current=150, aging=D(2026, 6, 1), svc=svc, patient=_name(529),
                   primary=plan)])
    send(s, tmp_path, [clm837(F.claim_id(529), [("99213", "150.00", "20260406")], payer=(plan.upper(), "T0033"))], "20260409")
    run(s, lg)
    f = _item(s, 529)
    whole = medicare_amount("2026", "KY", "99213")
    assert (f["signal"], f["payer_kind"], f["shortfall_cents"]) == ("REJECTED_PRE_PAYER", "commercial", whole), (
        f["signal"], f["payer_kind"], f["shortfall_cents"], whole, f["evidence"])
    assert "Medicare" not in one_answer(s, f)
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_22_in_emas_print_batch_or_never_answered_there_too(tmp_path, kind, monkeypatch):
    """EMA claims 527 (Batched for Printing) and 528 (Payment Pending since April), each to a Medicare supplement as its
    only payer: sized at about 20% of the price, with Medicare first."""
    from remitwatch.mpfs import medicare_amount
    s, lg = _world(tmp_path, kind, monkeypatch)
    sup, svc = "Mutual of Omaha", D(2026, 1, 6)
    both = dict(cpt="99213", amount=150, svc=svc, posted=D(2026, 1, 8), payer=sup, primary=sup)
    load(s, lg, tmp_path, [charge(F.link_no(527), patient=_name(527), status="Batched for Printing", **both),
                           charge(F.link_no(528), patient=_name(528), status="Payment Pending", **both)]
         + activity(D(2026, 4, 20), 577) + activity(D(2026, 4, 21), 578, payer=sup))
    ar = [F.ar_row(claim=F.claim_id(n), link=F.link_no(n), status=st, current=150, aging=D(2026, 6, 1), svc=svc, patient=_name(n), primary=sup)
          for n, st in ((527, "Batched for Printing"), (528, "Payment Pending"))]
    load(s, lg, tmp_path, activity(D(2026, 6, 5), 587, lag=10, payer=sup) + activity(D(2026, 5, 20), 597, lag=5), ar)
    run(s, lg)
    whole = medicare_amount("2026", "KY", "99213")
    for n, signal in ((527, "NOT_SENT"), (528, "NO_ANSWER")):
        f = _item(s, n)
        assert (f["signal"], f["shortfall_cents"]) == (signal, round(whole * 0.2)), (f["signal"], f["shortfall_cents"], whole, f["evidence"])
        act = one_answer(s, f)
        assert act.startswith("Find Medicare's answer first") and "Mutual of Omaha" in act, act
        assert ("print batch" in act) == (n == 527), act
    lg.close()
    s.close()


# ------------------------------------------------------------- 8: what EMA's own books show of a claim nobody answered
def _who(n: int) -> tuple[str, str]:
    """_name(n) as a claim file writes it (last name, first name)."""
    last, first = _name(n).upper().split(", ")
    return last, first


def _sent_beside_ema(s, lg, tmp_path, claims: list[str], rows: list[dict], ar: list[dict], ar_day=D(2026, 6, 1)) -> None:
    """Claims of March 2 sent to Blue Cross on March 5, beside EMA's Production (March 2 to June 5) and its A/R of `ar_day`,
    with Blue Cross's remittances running from February 27 to June 4."""
    from tests.test_837_sends import send
    load(s, lg, tmp_path, rows + activity(D(2026, 4, 1), 631) + activity(D(2026, 6, 5), 632, lag=20),
         ar + [F.ar_row(claim=F.claim_id(633), link=F.link_no(633), status="Payment Pending", current=80, aging=ar_day, svc=D(2026, 3, 9),
                        patient=_name(633), cpt="99212", primary=BCP)])
    _paid_codes(s, tmp_path, [("99213", "150.00", "90.00")], pay_date="20260227", start=500)
    _paid_codes(s, tmp_path, [("99213", "150.00", "90.00")], pay_date="20260604")
    send(s, tmp_path, claims, "20260305")


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("ar_day", [D(2026, 6, 1), D(2026, 3, 21)])
def test_8_a_claim_emas_books_hold_nothing_for_cannot_be_checked(tmp_path, kind, monkeypatch, ar_day):
    """X41, X42 and X43, never answered. EMA's books hold nothing for X41's patient that day (no charge, no posting, no open
    balance), though both reports reach well past the send: nothing shows it is owed, so it leaves Work now for Can't check,
    with the one thing that settles it, EMA's own record of the claim. EMA charged X42's patient another service that day, and
    the A/R holds one open for X43's: both stay in Work now. With an A/R made 16 days after the send, X41 does too."""
    from tests.test_837_sends import clm837
    s, lg = _world(tmp_path, kind, monkeypatch)
    lines, svc = [("99214", "223.65", "20260302")], D(2026, 3, 2)
    _sent_beside_ema(s, lg, tmp_path, [clm837(f"CB0000X{n}C017", lines, payer=("BLUE CROSS TEST", "BCT01"), who=_who(500 + n)) for n in (41, 42, 43)],
                     [charge(F.link_no(542), cpt="99212", amount=80, patient=_name(542), svc=svc, posted=D(2026, 3, 4), payer=BCP, primary=BCP)],
                     [F.ar_row(claim=F.claim_id(543), link=F.link_no(543), status="Payment Pending", current=80, aging=ar_day, svc=svc,
                               patient=_name(543), cpt="99212", primary=BCP)], ar_day)
    run(s, lg)
    got = chases(s)
    x41, x42, x43 = (got[f"CB0000X{n}C017"] for n in (41, 42, 43))
    assert (x42["work_state"], x43["work_state"]) == ("work_now", "work_now"), (x42["state_basis"], x43["state_basis"])
    assert "ema_nothing" not in json.loads(x42["evidence"]) and "ema_nothing" not in json.loads(x43["evidence"])
    if ar_day.month == 3:
        assert x41["work_state"] == "work_now" and "ema_nothing" not in json.loads(x41["evidence"]), x41["state_basis"]
        lg.close()
        s.close()
        return
    assert (x41["work_state"], x41["state_rule"]) == ("cant_check", "cant_check_not_in_ema"), (x41["work_state"], x41["state_basis"])
    assert json.loads(x41["evidence"])["ema_nothing"] == {"production": "2026-06-05", "ar": "2026-06-01"}, x41["evidence"]
    assert "hold nothing for this claim" in x41["state_basis"] and len(x41["state_basis"]) <= 300, x41["state_basis"]
    nxt = drawer(s, x41)
    assert one_answer(s, x41) == nxt["action"]
    assert nxt["action"].startswith("Look this claim up in EMA, by its claim number and by the patient's visit of Mar 2, 2026"), nxt["action"]
    assert "send it again" not in " ".join([nxt["action"], *nxt["steps"]]).lower(), nxt
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_8_an_answer_posted_in_ema_with_no_remittance_is_read_there_never_sent_again(tmp_path, kind, monkeypatch):
    """EMA claims 551 and 552, sent to Blue Cross on March 5. EMA posted $0 for 551 under a check on April 14, with no reason,
    and calls 552 Resolved/Paid with nothing posted; no remittance on file answers either. Blue Cross has answered both: the
    step opens EMA's posting and gets that remittance, and the claim goes again only where Blue Cross has no record of it (the
    comparison of 24 Dec 2026: its first-filing limit runs on). They stay in Work now."""
    from tests.test_837_sends import clm837
    s, lg = _world(tmp_path, kind, monkeypatch)
    svc = D(2026, 3, 2)
    rows, ar = [], []
    for n, status in ((551, "Payment Pending"), (552, "Resolved/Paid")):
        rows.append(charge(F.link_no(n), cpt="99214", amount=223.65, patient=_name(n), svc=svc, posted=D(2026, 3, 4), status=status, payer=BCP,
                           primary=BCP))
        ar.append(F.ar_row(claim=F.claim_id(n), link=F.link_no(n), status=status, current=223.65, aging=D(2026, 6, 1), svc=svc, patient=_name(n),
                           cpt="99214", primary=BCP))
    rows.append(pay(F.link_no(551), "BATCH551", 0, cpt="99214", patient=_name(551), svc=svc, posted=D(2026, 4, 14), payer=BCP, primary=BCP))
    _sent_beside_ema(s, lg, tmp_path, [clm837(F.claim_id(n), [("99214", "223.65", "20260302")], payer=("BLUE CROSS TEST", "BCT01"), who=_who(n))
                                       for n in (551, 552)], rows, ar)
    run(s, lg)
    got = chases(s)
    for n, seen in ((551, "EMA shows $0 posted for it on Apr 14, 2026 under a check ending H551, with no reason"),
                    (552, "EMA calls it Resolved/Paid (its report of Jun")):
        f = got[F.claim_id(n)]
        assert (f["signal"], f["work_state"]) == ("NO_ANSWER", "work_now"), (n, f["signal"], f["state_basis"])
        nxt = drawer(s, f)
        act = one_answer(s, f)
        assert act.startswith("Open EMA's posting on this claim: it is answered in EMA, and the remittance is not on file here."), (n, act)
        assert seen in act, (n, act)
        first, fallback = act.split(" If Anthem / BCBS has no record of the claim, ")
        assert "again" not in " ".join([first, *nxt["steps"]]).lower() and fallback.startswith("send it again as a new claim"), (n, nxt)
        assert "send it again" not in (f["hint"] or ""), f["hint"]
    lg.close()
    s.close()


# --------------------------------------------------- 11, 13 and 19: the practice has sent the claim, or billed the visit, since
MEDICARE_IN = ("MEDICARE B TEST IN", "MCB01")


def _born(claim: str, day_: str = "1970" + "0101") -> str:
    """The claim with its member's birth date (DMG), as EMA's reports give it for the invented patients of _name."""
    i = claim.index("~", claim.index("NM1*IL*")) + 1
    return claim[:i] + f"DMG*D8*{day_}*F~" + claim[i:]


def _state(s, n: int) -> list[tuple]:
    """What EMA claim n's items are: (signal, state, rule, stale)."""
    s.conn.row_factory = None
    return s.conn.execute("""SELECT signal, work_state, state_rule, COALESCE(stale, 0) FROM findings
                             WHERE signal IN ('NO_ANSWER','REJECTED_PRE_PAYER','NOT_SENT') AND ema_link = ?""", (F.link_no(n),)).fetchall()


def _kept(s) -> int:
    """How many items the self-check put back on the list."""
    return s.conn.execute("SELECT COUNT(*) FROM finding_events WHERE kind='kept_by_selfcheck'").fetchone()[0]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("status,signal", [("Rejected", "REJECTED_PRE_PAYER"), ("Batched for Sending", "NOT_SENT")])
@pytest.mark.parametrize("worked", [False, True])
def test_19_a_claim_listed_before_and_sent_again_since_waits_for_that_send(tmp_path, kind, monkeypatch, status, signal, worked):
    """EMA claim 561 (99213 of April 6, $150) is Rejected, or in a batch, on EMA's A/R of June 1: listed. A claim file then
    shows it sent on June 4: its answer is due on July 4. Nothing is left to do on it until June 21, two weeks before the
    last day Blue Cross takes a new claim, when one look tells whether it has this one: it waits, with that send as its
    proof, whoever had started it before. Once that last day has passed it waits for the answer again. On July 10 Blue
    Cross's remittances reach July 8 and hold no answer: it is back, once, as never answered, and nothing had to put it
    back. Before, it stood on Work now all the while."""
    from tests.test_837_sends import clm837, send
    s, lg = _world(tmp_path, kind, monkeypatch)
    _paid_codes(s, tmp_path, [("99213", "150.00", "70.00")], n=6)
    _held_claims(s, lg, tmp_path, {561: [("99213", 150, 1)]}, status)
    run(s, lg)
    first = _item(s, 561)
    assert (first["signal"], first["work_state"]) == (signal, "work_now"), first["state_basis"]
    if worked:
        at = "2026-06-02T15:00:00+00:00"
        s.conn.execute("UPDATE findings SET status='in_progress', notes='Fixing it', status_changed_at=? WHERE finding_id=?", (at, first["finding_id"]))
        s.conn.execute("""INSERT INTO finding_events (finding_id, at, kind, from_status, to_status, actor, note)
                          VALUES (?, ?, 'manual', 'open', 'in_progress', 'biller', 'Fixing it')""", (first["finding_id"], at))
        s.conn.commit()
    send(s, tmp_path, [clm837(F.claim_id(561), [("99213", "150.00", "20260406")], payer=("BLUE CROSS TEST", "BCT01"), who=_who(561))], "20260604")
    run(s, lg)
    f = _item(s, 561)
    assert (f["finding_id"], f["work_state"], f["state_rule"], f["follow_up_on"]) == (first["finding_id"], "waiting", "claim_sent_again", "2026-06-21"), (
        f["work_state"], f["follow_up_on"], f["state_basis"])
    assert f["state_basis"].startswith("Sent again on Jun 4, 2026") and f"{status} (Jun 1, 2026)" in f["state_basis"], f["state_basis"]
    assert f["notes"] == ("Fixing it" if worked else None) and _kept(s) == 0, (f["notes"], _kept(s))
    act = drawer(s, f)["action"]
    assert act.startswith("Wait for Anthem / BCBS's answer") and "Jun 4, 2026" in act and "Jun 21, 2026" in act, act
    # its day has passed, and Blue Cross's remittances on file still stop in June: silence says nothing yet
    run(s, lg, today="2026-07-06")
    f = _item(s, 561)
    assert f["work_state"] == "waiting" and "its remittances on file stop before that day" in f["state_basis"], (f["work_state"], f["state_basis"])
    # the day passes with no answer, on the remittances and in EMA's newer report: the claim's own item carries it on
    _paid_codes(s, tmp_path, [("99213", "150.00", "70.00")], n=3, start=40, pay_date="20260708")
    load(s, lg, tmp_path, [charge(F.link_no(561), cpt="99213", amount=150, patient=_name(561), svc=D(2026, 4, 6), posted=D(2026, 4, 8), status="Payment Pending")]
         + activity(D(2026, 7, 9), 641, lag=10))
    run(s, lg, today="2026-07-10")
    live = [r for r in chases(s).values() if r["ema_link"] == F.link_no(561)]
    assert [(r["signal"], r["work_state"]) for r in live] == [("NO_ANSWER", "work_now")], (_state(s, 561), [r["state_basis"] for r in live])
    assert _kept(s) == 0
    assert [(r["status"], r["notes"]) for r in live] == [("in_progress", "Fixing it") if worked else ("open", None)], [(r["status"], r["notes"]) for r in live]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("worked", [None, "2026-06-02", "2026-06-05"])
def test_19_once_that_send_is_answered_the_old_word_is_off_the_list(tmp_path, kind, monkeypatch, worked):
    """EMA claim 563, Rejected on June 1 and listed; sent again on June 4 and paid by Blue Cross on June 25: the rejection's
    item leaves by that rule, whoever had started it, before the send or after it (then it stood on Work now until the answer),
    and the self-check, which knows it, puts nothing back."""
    from tests.test_837_sends import _remits, answer, clm837, send
    s, lg = _world(tmp_path, kind, monkeypatch)
    _paid_codes(s, tmp_path, [("99213", "150.00", "70.00")], n=6)
    _held_claims(s, lg, tmp_path, {563: [("99213", 150, 1)]}, "Rejected")
    run(s, lg)
    fid = _item(s, 563)["finding_id"]
    if worked:
        at = worked + "T15:00:00+00:00"
        s.conn.execute("UPDATE findings SET status='in_progress', notes='Fixing it', status_changed_at=? WHERE finding_id=?", (at, fid))
        s.conn.execute("""INSERT INTO finding_events (finding_id, at, kind, from_status, to_status, actor, note)
                          VALUES (?, ?, 'manual', 'open', 'in_progress', 'biller', 'Fixing it')""", (fid, at))
        s.conn.commit()
    send(s, tmp_path, [clm837(F.claim_id(563), [("99213", "150.00", "20260406")], payer=("BLUE CROSS TEST", "BCT01"), who=_who(563))], "20260604")
    run(s, lg)
    assert _item(s, 563)["work_state"] == ("work_now" if worked == "2026-06-05" else "waiting")
    paid = answer(F.claim_id(563), dos="20260406", code="99213", charge="150.00", paid="70.00")
    _remits(s, tmp_path, [paid], "20260625", payer="BLUE CROSS TEST", payer_id="BCT01")
    run(s, lg, today="2026-06-26")
    left = [r for r in _state(s, 563) if not r[3]]
    assert not left and _kept(s) == 0, (_state(s, 563), _kept(s))
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("before", [True, False])
def test_13_a_visit_billed_again_under_another_claim_number_waits_there(tmp_path, kind, monkeypatch, before):
    """EMA claims 564 to 568, each a 99213 of April 6 that EMA's A/R of June 1 calls Rejected. On June 4 a claim file shows
    new claims: 564's patient, day and code to Medicare; another patient's; 566's patient with another code; and 567's
    patient and code on another day; and 568's visit, whose old claim itself went out once more after that, on June 6. Only
    564 is superseded: it waits for Medicare's answer (listed before), or never becomes work at all (the new claim is on the
    waiting view). The other four are still to be fixed and sent."""
    from tests.test_837_sends import clm837, send
    s, lg = _world(tmp_path, kind, monkeypatch)
    _paid_codes(s, tmp_path, [("99213", "150.00", "70.00")], n=6)
    _held_claims(s, lg, tmp_path, {n: [("99213", 150, 1)] for n in (564, 565, 566, 567, 568)}, "Rejected")
    if before:
        run(s, lg)
        assert all(_item(s, n)["work_state"] == "work_now" for n in (564, 565, 566, 567, 568))
    new = F.claim_id(664)
    again = [(664, 564, "99213", D(2026, 4, 6)), (665, 599, "99213", D(2026, 4, 6)), (666, 566, "99212", D(2026, 4, 6)), (667, 567, "99213", D(2026, 4, 13)),
             (668, 568, "99213", D(2026, 4, 6))]
    send(s, tmp_path, [_born(clm837(F.claim_id(m), [(code, "150.00", f"{dos:%Y%m%d}")], payer=MEDICARE_IN, who=_who(n), member=f"MBR{n}B"))
                       for m, n, code, dos in again], "20260604")
    send(s, tmp_path, [_born(clm837(F.claim_id(568), [("99213", "150.00", "20260406")], payer=("BLUE CROSS TEST", "BCT01"), who=_who(568),
                                    member="MBR568B"))], "20260606")
    run(s, lg)
    # EMA's next A/R (June 8, after the new claims went out) holds the new claims, and still calls all five old ones Rejected:
    # an old claim keeps that word for good, and it says nothing about the new one
    med = F.PAYERS["medicare"]

    def ar(as_of: dt.date) -> list[dict]:
        return [F.ar_row(claim=F.claim_id(m), link=F.link_no(m), status="Payment Pending", current=150, aging=as_of, svc=dos, patient=_name(n), cpt=code,
                         primary=med) for m, n, code, dos in again] + [
            F.ar_row(claim=F.claim_id(n), link=F.link_no(n), status="Rejected", current=150, aging=as_of, svc=D(2026, 4, 6), patient=_name(n), cpt="99213",
                     primary=BCP) for n in (564, 565, 566, 567, 568)]
    load(s, lg, tmp_path, activity(D(2026, 6, 8), 651, lag=10) + [
        charge(F.link_no(m), cpt=code, amount=150, patient=_name(n), svc=dos, posted=D(2026, 6, 3), status="Payment Pending", payer=med, primary=med)
        for m, n, code, dos in again], ar(D(2026, 6, 8)))
    run(s, lg)
    for n in (565, 566, 567, 568):
        f = _item(s, n)
        assert (f["signal"], f["work_state"]) == ("REJECTED_PRE_PAYER", "work_now"), (n, f["work_state"], f["state_basis"])
    if not before:
        assert _state(s, 564) == [], _state(s, 564)
    else:
        f = _item(s, 564)
        assert (f["work_state"], f["state_rule"]) == ("waiting", "claim_sent_again"), (f["work_state"], f["state_basis"])
        assert f"as claim {new}" in f["state_basis"] and "Medicare" in f["state_basis"], f["state_basis"]
        assert "send it again" not in drawer(s, f)["action"].lower()
        # a biller's note on the old claim goes with the visit: Medicare's day (July 4) passes with no answer
        s.conn.execute("UPDATE findings SET status='in_progress', notes='Sent to Medicare', status_changed_at='2026-06-04T15:00:00+00:00' WHERE finding_id=?",
                       (f["finding_id"],))
        s.conn.execute("""INSERT INTO finding_events (finding_id, at, kind, from_status, to_status, actor, note)
                          VALUES (?, '2026-06-04T15:00:00+00:00', 'manual', 'open', 'in_progress', 'biller', 'Sent to Medicare')""", (f["finding_id"],))
        s.conn.commit()
        _paid_codes(s, tmp_path, [("99213", "150.00", "70.00")], n=3, start=40, payer=MEDICARE_IN[0], pay_date="20260708")
        load(s, lg, tmp_path, activity(D(2026, 7, 9), 641, lag=10), ar(D(2026, 7, 9)))
        run(s, lg, today="2026-07-10")
        f = chases(s)[new]
        assert (f["work_state"], f["status"], f["notes"]) == ("work_now", "in_progress", "Sent to Medicare"), (f["state_basis"], f["notes"])
        assert [r for r in _state(s, 564) if not r[3]] == [], _state(s, 564)
    assert _kept(s) == 0
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("what,gone", [("the visit", True), ("the visit, started by a biller", True), ("another patient", False),
                                       ("pathology, to the same payer", False), ("pathology, to another payer", True)])
def test_13_once_the_new_claim_is_answered_the_old_one_is_off_the_list(tmp_path, kind, monkeypatch, what, gone):
    """EMA claim 569, Rejected on June 1 and listed; its visit went to Medicare as claim 669 on June 4, and Medicare paid it on
    June 25: the old claim's item leaves by that rule, though EMA's A/R still calls the old claim Rejected, with its balance
    open. A biller had started it on June 5, after the send, so it stood on Work now until then: the self-check, which knows
    the rule, does not put it back either. Another patient's claim says nothing of this one, nor does a second pathology
    reading of that day sent to the same payer: it may be another specimen."""
    from tests.test_837_sends import _remits, answer, clm837, send
    s, lg = _world(tmp_path, kind, monkeypatch)
    code, worked = "88305" if "pathology" in what else "99213", "biller" in what
    to = ("BLUE CROSS TEST", "BCT01") if "same payer" in what else MEDICARE_IN
    their, m = F.PAYERS["bcbs" if "same payer" in what else "medicare"], 599 if what == "another patient" else 569
    _paid_codes(s, tmp_path, [("99213", "150.00", "70.00")], n=6)
    _held_claims(s, lg, tmp_path, {569: [(code, 150, 1)]}, "Rejected")
    run(s, lg)
    fid = _item(s, 569)["finding_id"]
    if worked:
        at = "2026-06-05T15:00:00+00:00"
        s.conn.execute("UPDATE findings SET status='in_progress', notes='Fixing it', status_changed_at=? WHERE finding_id=?", (at, fid))
        s.conn.execute("""INSERT INTO finding_events (finding_id, at, kind, from_status, to_status, actor, note)
                          VALUES (?, ?, 'manual', 'open', 'in_progress', 'biller', 'Fixing it')""", (fid, at))
        s.conn.commit()
    send(s, tmp_path, [_born(clm837(F.claim_id(669), [(code, "150.00", "20260406")], payer=to, who=_who(m), member=f"MBR{m}B"))], "20260604")
    new = dict(cpt=code, patient=_name(m), svc=D(2026, 4, 6), payer=their, primary=their)
    entered = charge(F.link_no(669), amount=150, posted=D(2026, 6, 3), status="Payment Pending", **new)
    load(s, lg, tmp_path, activity(D(2026, 6, 6), 661, lag=10) + [entered])
    run(s, lg)
    assert _item(s, 569)["work_state"] == ("waiting" if gone and not worked else "work_now")
    _remits(s, tmp_path, [answer(F.claim_id(669), dos="20260406", code=code, charge="150.00", paid="70.00")], "20260625", payer=to[0], payer_id=to[1])
    new["status"] = "Resolved/Paid"
    load(s, lg, tmp_path, activity(D(2026, 6, 25), 651, lag=10) + [
        pay(F.link_no(669), "BATCH669", 70, posted=D(2026, 6, 25), **new), adj(F.link_no(669), 45, 80, posted=D(2026, 6, 25), **new)], [
        F.ar_row(claim=F.claim_id(569), link=F.link_no(569), status="Rejected", current=150, aging=D(2026, 6, 25), svc=D(2026, 4, 6), patient=_name(569),
                 cpt=code, primary=BCP)])
    run(s, lg, today="2026-06-26")
    left = [r for n in (569, 669) for r in _state(s, n) if not r[3]]
    assert [r[:2] for r in left] == ([] if gone else [("REJECTED_PRE_PAYER", "work_now")]) and _kept(s) == 0, (left, _kept(s))
    if gone:
        assert s.conn.execute("SELECT notes FROM findings WHERE finding_id=?", (fid,)).fetchone() == (("Fixing it",) if worked else None)
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_13_only_a_claim_a_payer_answered_takes_the_old_one_off_the_list(tmp_path, kind, monkeypatch):
    """Two claims of the same day and code went to Medicare on June 4, and Medicare answered one. The other, answered by no one
    (voided since, say), is no reason to take an old claim off the list; nor is one that did not go out after the day asked."""
    from remitwatch.detect import Detector, _another_payer
    from tests.test_837_sends import _remits, answer, clm837, send
    s, lg = _world(tmp_path, kind, monkeypatch)
    send(s, tmp_path, [clm837(F.claim_id(n), [("99213", "150.00", "20260406")], payer=MEDICARE_IN, who=_who(n)) for n in (671, 672)], "20260604")
    _remits(s, tmp_path, [answer(F.claim_id(671), dos="20260406", code="99213", charge="150.00", paid="70.00")], "20260625",
            payer=MEDICARE_IN[0], payer_id=MEDICARE_IN[1])
    got = Detector(s)._answered_sends({("2026-04-06", "99213")}, "2026-06-01")
    assert {k: (x["sent"], x["grp"], [i[:2] for i in x["items"]]) for k, x in got.items()} == {
        F.claim_id(671): ("2026-06-04", "Medicare (other)", [("99213", "2026-04-06")])}, got
    assert [_another_payer(a, b) for a, b in (("Medicare", "Medicare (other)"), (BCBS, BCBS), (None, BCBS), (BCBS, "Medicare"))] == [False, False, False, True]
    assert Detector(s)._answered_sends({("2026-04-06", "99213")}, "2026-06-04") == {}
    lg.close()
    s.close()


# ------------------------------------------------- 5, 9, 12, 15 and 18: the payer's silence is not the whole story
def _sent_and_silent(s, lg, tmp_path, n: int, extra_claims: list[str] = (), extra_rows: list[dict] = (), status: str = "Payment Pending",
                     current: float = 223.65, sub: int = 1, day: str = "20260305") -> None:
    """EMA claim n: a 99214 of March 2 at $223.65, sent to Blue Cross on March 5 under submission `sub`, with nothing of Blue
    Cross's on file for it. `extra_claims`: remittance claims read beside it; `extra_rows`: Production's rows of it."""
    from tests.test_837_sends import clm837
    svc = D(2026, 3, 2)
    rows = [charge(F.link_no(n), cpt="99214", amount=223.65, patient=_name(n), svc=svc, posted=D(2026, 3, 4), status=status, payer=BCP, primary=BCP),
            *extra_rows]
    ar = [F.ar_row(claim=F.claim_id(n, sub), link=F.link_no(n), status=status, current=current, aging=D(2026, 6, 1), svc=svc, patient=_name(n),
                   cpt="99214", primary=BCP)]
    _sent_beside_ema(s, lg, tmp_path, [clm837(F.claim_id(n, sub), [("99214", "223.65", "20260302")], payer=("BLUE CROSS TEST", "BCT01"), who=_who(n))],
                     rows, ar)


def _claim_835(n: int, sub: int, status: str, cas: str = "") -> str:
    """An 835 answer of $0 on submission `sub` of EMA claim n's bill, with these adjustments or none."""
    from tests.test_837_sends import member_of
    from tests.test_features import NPI, svc
    cid = F.claim_id(n, sub)
    last, first = _who(n)
    return (f"CLP*{cid}*{status}*223.65*0.00*0.00*12*PX{n}*11~NM1*QC*1*{last}*{first}****MI*{member_of(cid)}~NM1*82*2*TEST PROVIDER*****XX*{NPI}~"
            "DTM*232*20260302~" + svc("99214", "223.65", "0.00", None, cas, dos="20260302"))


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("reason", [False, True])
def test_5_another_payer_answered_with_zero_and_no_reason_is_called_first(tmp_path, kind, monkeypatch, reason):
    """EMA claim 573, sent to Blue Cross: only Aetna answered it, as a second payer, with $0. With no reason on that answer the
    step is to call Aetna and ask how it decided; an answer with a reason says so itself, and the usual step stands."""
    from tests.test_837_sends import _remits
    s, lg = _world(tmp_path, kind, monkeypatch)
    _remits(s, tmp_path, [_claim_835(573, 1, "2", "CAS*OA*23*223.65~" if reason else "")], "20260320", payer="AETNA TEST", payer_id="60054")
    _sent_and_silent(s, lg, tmp_path, 573)
    run(s, lg)
    f = _item(s, 573)
    assert (f["signal"], f["work_state"]) == ("NO_ANSWER", "work_now"), f["state_basis"]
    act = one_answer(s, f)
    assert act.startswith("Call Aetna and ask how it decided this claim: it answered it on Mar 20, 2026 with $0 and no reason") is not reason, act
    if not reason:
        assert "Anthem / BCBS, the payer it was sent to, has not answered" in act and "bill the patient" in " ".join(drawer(s, f)["steps"]).lower(), act
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("status,cas,asks", [("2", "CAS*CO*27*223.65~", True), ("2", "CAS*PR*26*223.65~", True), ("2", "CAS*CO*16*223.65~", False),
                                             ("1", "CAS*CO*27*223.65~", None)])
def test_18_a_bill_its_payer_refused_for_no_coverage_is_that_refusal(tmp_path, kind, monkeypatch, status, cas, asks):
    """Blue Cross refused the first submission of EMA claim 574's bill on March 20, because the patient was not covered that
    day; the second submission went out on April 1 and nothing answered it. Answered as the claim's first payer, the refusal
    is the row (a denial) and no chase stands beside it. Answered as a later payer, the claim is still unanswered as the
    first: its step is to find the plan that covered the day, not to chase Blue Cross. Refused for another reason, the
    resend is looked up as before."""
    from tests.test_837_sends import _remits, clm837, send
    s, lg = _world(tmp_path, kind, monkeypatch)
    _remits(s, tmp_path, [_claim_835(574, 1, status, cas)], "20260320", payer="BLUE CROSS TEST", payer_id="BCT01")
    _sent_and_silent(s, lg, tmp_path, 574)
    send(s, tmp_path, [clm837(F.claim_id(574, 2), [("99214", "223.65", "20260302")], payer=("BLUE CROSS TEST", "BCT01"), who=_who(574))], "20260401")
    run(s, lg)
    if asks is None:
        s.conn.row_factory = None
        got = s.conn.execute("SELECT signal, carc FROM findings WHERE patient_control_number LIKE ? AND COALESCE(stale, 0) = 0", (F.bill_id(574) + "%",)).fetchall()
        assert [(sig in S.CLAIM_SIGNALS, carc) for sig, carc in got] == [(False, "27")], got
        lg.close()
        return s.close()
    f = _item(s, 574)
    assert (f["signal"], f["work_state"]) == ("NO_ANSWER", "work_now"), f["state_basis"]
    act = one_answer(s, f)
    assert act.startswith("Look up which plan covered the patient on Mar 2, 2026: Anthem / BCBS refused this bill on Mar 20, 2026") is asks, act
    if asks:
        assert "overage" in act and "Bill the plan that covered that day" in act, act
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("weeks", [("2026-03-23", "2026-04-05", "BLUE CROSS TEST"), ("2025-11-03", "2025-11-16", "BLUE CROSS TEST"),
                                   ("2026-03-23", "2026-04-05", "AETNA TEST")])
def test_15_a_payer_whose_remittances_of_those_weeks_are_missing_is_looked_up_first(tmp_path, kind, monkeypatch, weeks):
    """EMA claim 575, sent to Blue Cross on March 5, with no answer on file. The provider tables' last pass found two weeks of
    Blue Cross's remittances missing in the weeks after that send: its silence proves nothing, and the step says so. Weeks
    missing long before the send, or of another payer, change nothing."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _sent_and_silent(s, lg, tmp_path, 575)
    s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('activity:info', ?)",
                   (json.dumps({"gaps": [{"payer": weeks[2], "payer_id": "", "from": weeks[0], "to": weeks[1], "weeks": 2}]}),))
    s.conn.commit()
    run(s, lg)
    f = _item(s, 575)
    act = one_answer(s, f)
    says = weeks[0] == "2026-03-23" and weeks[2] == "BLUE CROSS TEST"
    assert (f["signal"], f["work_state"]) == ("NO_ANSWER", "work_now"), f["state_basis"]
    assert ("2 weeks of Anthem / BCBS's remittances look missing here (Mar 23, 2026 to Apr 5, 2026), so its answer may have come. Send it again only "
            "if it was never answered" in act) is says, act
    assert ("remittances look missing here" in act) is says, act
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("paid,off,done", [(90.0, 0, True), (20.0, 70.0, True), (0, 90.0, True), (0, 45.0, False)])
def test_12_a_zero_answer_posted_in_ema_whose_price_the_patient_settled_is_done(tmp_path, kind, monkeypatch, paid, off, done):
    """EMA claim 571: a 99213 of March 2 at $150, whose price at Blue Cross is $90 (six payments on file). EMA posted its answer
    on April 14 at $0, wrote off the rest of the charge (with no reason), and closed the rest with the patient: paid, taken off their balance,
    or both. No remittance on file carries that answer. The plan put its own price on the patient and it is settled: done,
    with EMA's line as proof. Where the patient's part is not the payer's price, nothing says so and it stays to work."""
    from tests.test_837_sends import clm837
    s, lg = _world(tmp_path, kind, monkeypatch)
    _paid_codes(s, tmp_path, [("99213", "150.00", "70.00")], n=6)
    svc = D(2026, 3, 2)
    own = dict(cpt="99213", patient=_name(571), svc=svc, payer=BCP, primary=BCP, status="Resolved/Paid")
    his = dict(cpt="99213", patient=_name(571), svc=svc, payer="Patient", primary=BCP, status="None", link=None, posted=D(2026, 5, 10))
    rows = [charge(F.link_no(571), amount=150, posted=D(2026, 3, 4), **own), pay(F.link_no(571), "BATCH571", 0, posted=D(2026, 4, 14), **own),
            F.production_row(link=F.link_no(571), noncontractual=150 - paid - off, posted=D(2026, 4, 15), **own)]
    rows += [F.production_row(pat_paid=paid, **his)] if paid else []
    rows += [F.production_row(pat_adj=off, **his)] if off else []
    ar = [F.ar_row(claim=F.claim_id(571), link=F.link_no(571), status="Resolved/Paid", current=0, aging=D(2026, 6, 1), svc=svc, patient=_name(571),
                   cpt="99213", primary=BCP)]
    _sent_beside_ema(s, lg, tmp_path, [clm837(F.claim_id(571), [("99213", "150.00", "20260302")], payer=("BLUE CROSS TEST", "BCT01"), who=_who(571))],
                     rows, ar)
    run(s, lg)
    f = _item(s, 571)
    assert (f["work_state"] == "done") is done, (f["work_state"], f["state_rule"], f["state_basis"])
    if done:
        assert f["state_basis"].startswith("Settled ") and "patient" in f["state_basis"] and "$90.00" in f["state_basis"], f["state_basis"]
    lg.close()
    s.close()


@pytest.mark.parametrize("what,waits", [({}, True), ({"secondary_answer": {"payer": "Medicare", "date": "2026-05-01", "paid_cents": 0}}, False),
                                        ({"secondary_answer": {"payer": "Medicare", "date": "2026-01-05", "paid_cents": 0}}, True),
                                        ({"secondary_answer": {"payer": "Anthem / BCBS", "date": "2026-05-01", "paid_cents": 0}}, True)])
def test_9_ready_for_posting_that_is_another_payers_answer_is_no_answer_of_this_one(what, waits):
    """EMA had a remittance Ready for Posting on May 5 for a claim Blue Cross has not answered. It waits for that posting,
    unless the only answer near that day is another payer's (Medicare's $0 of May 1): Blue Cross has then said nothing."""
    from remitwatch import stakes
    f = {"signal": "NO_ANSWER", "payer_group": "Anthem / BCBS", "evidence": json.dumps({"sent": "2026-03-05", **what})}
    fx = {"item": f, "ctx": {}, "r835": {"rows": []}, "ema": {"events": [], "pays": [], "lines": [{"status": "Ready for Posting", "as_of": "2026-05-05"}]}}
    got = stakes._ready_for_posting(fx, None, "2026-05-08", lambda state, rule, *a, **k: (state, rule), {}, False)
    assert got == (("waiting", "ready_for_posting") if waits else None), got


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("what,gone", [("the same specimen", True), ("a second biopsy", False), ("two specimens that day", False), ("no biopsy on file", False), ("five weeks apart", False),
                                       ("an office visit", False), ("another patient", False), ("the member's brother", False),
                                       ("another charge", False)])
def test_10_pathology_billed_again_under_another_day_and_paid_there_is_superseded(tmp_path, kind, monkeypatch, what, gone):
    """Claim CB0000X91C001: a biopsy's pathology (88305, $150) of March 2, sent to Blue Cross on March 5 and never answered.
    The same reading was billed again as CB0000X92C001 with the day March 12, and Blue Cross paid that one on April 10. The
    patient has one biopsy on file, of March 2: one specimen, paid. Two biopsy days, two biopsies that day, none on file, two readings five weeks
    apart, an office visit, another patient (a brother under the same member id too) or another charge may each be a second
    service, and the first claim stays to work."""
    from tests.test_837_sends import _remits, answer, clm837, member_of, send
    s, lg = _world(tmp_path, kind, monkeypatch)
    bc, code = ("BLUE CROSS TEST", "BCT01"), "99213" if what == "an office visit" else "88305"
    first, again, bx = "CB0000X91C001", "CB0000X92C001", "CB0000X93C001"
    mine = member_of(first)
    day2 = "20260406" if what == "five weeks apart" else "20260312"
    send(s, tmp_path, [clm837(first, [(code, "150.00", "20260302")], payer=bc, member=mine)], "20260305")
    named = lambda x, m: x.replace(member_of(x.split("*")[1]), m)  # noqa: E731
    got = [named(answer(again, dos=day2, code=code, charge="180.00" if what == "another charge" else "150.00", paid="70.00"),
                 "MBROTHER0001" if what == "another patient" else mine).replace("SAMPLE*PAT", "SAMPLE*KID" if "brother" in what else "SAMPLE*PAT")]
    if what != "no biopsy on file":
        got.append(named(answer(bx, dos="20260302", code="11102", charge="200.00", paid="90.00"), mine))
    if what in ("a second biopsy", "two specimens that day"):
        got.append(named(answer("CB0000X94C001", dos="20260312" if what == "a second biopsy" else "20260302", code="11102", charge="200.00", paid="90.00"), mine))
    _remits(s, tmp_path, got, "20260410", payer=bc[0], payer_id=bc[1])
    _paid_codes(s, tmp_path, [("99213", "150.00", "70.00")], n=6, pay_date="20260604")
    load(s, lg, tmp_path, activity(D(2026, 6, 5), 641, lag=10))
    det = run(s, lg)
    held = first in chases(s) or bool((det.ema_counts.get("837_waiting") or 0) and first in (det.__dict__.get("_waiting") or {}))
    assert held is not gone and det.ema_counts["837_paid_under_another_day"] == int(gone), (held, {k: v for k, v in det.ema_counts.items() if v and "837" in k})
    lg.close()
    s.close()


def test_the_payers_own_name_is_said_never_a_group_of_many_payers():
    f = {"signal": "NOT_SENT", "payer_group": "Self-funded plan TPAs", "payer_name": "Testcare TPA", "service_date": "2026-04-06",
         "evidence": {"ema_status": "Batched for Printing", "not_sent": True}}
    said = unanswered.says(f, "2026-10-04", TODAY)
    assert "send it to Testcare TPA as a first claim" in said and "TPAs" not in said, said


# --------------------------------------------------------------------------- a claim called late, and a payer that has grown slower
def _slower(monkeypatch, days_: int, on_file: int | None = None) -> None:
    """Every payer usually answers within `days_` days of the visit; its remittances on file alone within `on_file` days, where its checks
    on paper take longer."""
    from remitwatch.detect import Detector

    def days(self, group, paper=True):
        if on_file is not None:
            self.__dict__.setdefault("_jlm_base_wait", {})[group or ""] = on_file       # (as stakes.answer_wait notes it)
        return days_ if paper or on_file is None else on_file
    monkeypatch.setattr(Detector, "_turnaround_days", days)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("on_file", [None, 30], ids=["slower", "checks_on_paper"])
def test_a_claim_of_the_exports_called_late_stays_on_the_list_when_its_payer_has_grown_slower(tmp_path, kind, monkeypatch, on_file):
    """The same for a claim that only EMA's weekly exports hold: 584 was submitted to Blue Cross on May 1 and listed in July, due since May 31.
    585, submitted on July 1 and never listed, is given the 120 days the payer takes by August. Where it is the payer's checks on paper that
    take 120 days, 584 waits for them, and its item leaves by that rule's name (stakes.PAPER_WAIT)."""
    from remitwatch import stakes
    from tests.test_workable import ema
    s, lg = _world(tmp_path, kind, monkeypatch)

    def submitted(n: int, svc: str, day_: str) -> None:
        to = dict(payer="BLUE CROSS TEST", payer_id="BCT01", patient_id=f"EMA{n}", service_date=svc)
        ema(s.conn, F.claim_id(n), bill_created=day_, **to)
        ema(s.conn, F.claim_id(n), family="claim_status", claim_status="Submitted", claim_submission_date=day_, **to)
        s.conn.commit()
    submitted(584, "2026-04-30", "2026-05-01")
    _paid_codes(s, tmp_path, [("99213", "150.00", "70.00")], n=6, pay_date="20260708")
    load(s, lg, tmp_path, activity(D(2026, 7, 9), 641, lag=10))
    _slower(monkeypatch, 30)
    run(s, lg, today="2026-07-10")
    was = chases(s)[F.claim_id(584)]
    assert (was["work_state"], json.loads(was["evidence"])["answer_due"]) == ("work_now", "2026-05-31"), was["state_basis"]
    submitted(585, "2026-06-30", "2026-07-01")
    _paid_codes(s, tmp_path, [("99213", "150.00", "70.00")], n=3, start=40, pay_date="20260808")
    load(s, lg, tmp_path, activity(D(2026, 8, 9), 651, lag=10))
    _slower(monkeypatch, 120, on_file)
    det = run(s, lg, today="2026-08-10")
    got = chases(s)
    if on_file:
        assert F.claim_id(584) not in got and det.retired[was["finding_id"]] == stakes.PAPER_WAIT and _kept(s) == 0
        lg.close()
        s.close()
        return
    f = got[F.claim_id(584)]
    assert (f["finding_id"], f["work_state"], json.loads(f["evidence"])["answer_due"], f["hint"]) == (
        was["finding_id"], "work_now", "2026-05-31", was["hint"]), (f["work_state"], f["state_basis"], f["hint"])
    assert _kept(s) == 0 and F.claim_id(585) not in got
    lg.close()
    s.close()


def test_a_claim_on_two_items_is_due_by_the_earlier_of_their_days():
    """The weekly exports' pass and the claim files' pass can each have left an item for one send: the claim was called late on the first
    day of the two. A send of another day, a stale item and a day not known change nothing, and a claim due sooner by now stays so."""
    import sqlite3

    from remitwatch.detect import Detector
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE findings (patient_control_number TEXT, signal TEXT, stale INTEGER, evidence TEXT)")
    conn.executemany("INSERT INTO findings VALUES ('C1', ?, ?, ?)", [
        ("NO_ANSWER", 0, json.dumps({"sent": "2026-05-01", "answer_due": day})) for day in ("2026-06-20", "2026-05-31", "2026-06-10")] + [
        ("NO_ANSWER", 0, json.dumps({"sent": "2026-07-01", "answer_due": "2026-07-31"})), ("NO_ANSWER", 0, json.dumps({"sent": "2026-05-01"})),
        ("NO_ANSWER", 1, json.dumps({"sent": "2026-05-01", "answer_due": "2026-05-02"})), ("NO_ANSWER", 0, None)])
    det = Detector.__new__(Detector)
    det.conn, det._listed_due = conn, None
    assert det._due_as_listed("C1", "2026-05-01", "2026-08-29") == "2026-05-31"
    assert det._due_as_listed("C1", "2026-05-01", "2026-05-15") == "2026-05-15"
    assert det._due_as_listed("C1", "2026-07-01", "2026-08-29") == "2026-07-31"
    assert det._due_as_listed("C2", "2026-05-01", "2026-08-29") == "2026-08-29" and det._due_as_listed("C1", "2026-05-01", None) is None


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_called_late_stays_on_the_list_when_its_payer_has_grown_slower(tmp_path, kind, monkeypatch):
    """Claims 581 and 582 went to Blue Cross on May 1, and its remittances reach July 8 with no answer: both listed, due since May 31. By
    August the payer usually takes 120 days, which would be August 29 for them. 581 stays listed by the day it was listed by, and nothing had
    to put it back. 582 was sent again on July 6: it waits for that send. 583, sent on July 1 and never listed, is given the 120 days."""
    from tests.test_837_sends import clm837, send
    s, lg = _world(tmp_path, kind, monkeypatch)
    to = dict(payer=("BLUE CROSS TEST", "BCT01"))
    one = lambda n, day_: clm837(F.claim_id(n), [("99213", "150.00", day_)], who=_who(n), member=f"MB{n:08d}", **to)      # noqa: E731
    send(s, tmp_path, [one(581, "20260501"), one(582, "20260501")], "20260501")
    _paid_codes(s, tmp_path, [("99213", "150.00", "70.00")], n=6, pay_date="20260708")
    load(s, lg, tmp_path, activity(D(2026, 7, 9), 641, lag=10))
    _slower(monkeypatch, 30)
    run(s, lg, today="2026-07-10")
    was = {n: chases(s)[F.claim_id(n)] for n in (581, 582)}
    assert {(f["signal"], f["work_state"], json.loads(f["evidence"])["answer_due"]) for f in was.values()} == {
        ("NO_ANSWER", "work_now", "2026-05-31")}, [(f["work_state"], f["state_basis"]) for f in was.values()]
    send(s, tmp_path, [one(582, "20260501")], "20260706")
    send(s, tmp_path, [one(583, "20260630")], "20260701")
    _paid_codes(s, tmp_path, [("99213", "150.00", "70.00")], n=3, start=40, pay_date="20260808")
    load(s, lg, tmp_path, activity(D(2026, 8, 9), 651, lag=10))
    _slower(monkeypatch, 120)
    run(s, lg, today="2026-08-10")
    got = chases(s)
    f = got[F.claim_id(581)]
    assert (f["finding_id"], f["work_state"], json.loads(f["evidence"])["answer_due"], f["hint"]) == (
        was[581]["finding_id"], "work_now", "2026-05-31", was[581]["hint"]), (f["work_state"], f["state_basis"], f["hint"])
    assert _kept(s) == 0
    assert F.claim_id(582) not in got or got[F.claim_id(582)]["work_state"] == "waiting", got[F.claim_id(582)]["state_basis"]
    assert F.claim_id(583) not in got
    lg.close()
    s.close()
