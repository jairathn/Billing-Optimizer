"""
Work now items about a second payer that needed no work yet, or other work (the judges' read of 11 Dec 2026: 162 sampled
Work now items read against every raw row, 56 wrong; these are the second payer's).

  W1  A second payer never billed, listed five days after the first payer paid (not a crossover), before EMA had even
      posted that payment: the practice bills the second payer when EMA posts the first payer's payment, a median four
      days after it. Not work yet: it waits states.SECOND_BILL_DAYS from the first payer's payment, then is "bill it" as
      before.

Every patient, claim, payer, code and amount is invented (tests/ema_fixtures.py and the builders of
tests/test_sweep_fix3.py); each test runs detection on the server's file store and on the compact in-memory image the
serverless site builds.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import actions, states, story
from tests import ema_fixtures as F
from tests.test_sweep_fix3 import (_env, brief, charge, items, kind, later, ln, load, pay, remit, run,  # noqa: F401
                                   state_now, world)

D = dt.date
P = F.PAYERS


# ====================================================== W1: the second payer is billed when EMA posts the first payment
def w1_rows(store, *, n: int, svc: D, paid_after: int = 13, posted_after: int | None = None, report_after: int = 14,
            crossover: bool = False, second_ar: bool = False, second: str = P["commercial"],
            reproc_after: int | None = None, wrote_off: bool = False) -> tuple[str, list, list]:
    """Medicare (MEDICARE TEST, claim status 1, or 19 with a carrier named when crossover) paid two lines of EMA claim n
    `paid_after` days after the visit and left 20 percent coinsurance (PR-2) on each. EMA holds `second` (Testcare Health)
    as the second payer. With `reproc_after`, Medicare took that payment back that many days after the visit and paid the
    lines again, the same coinsurance left (a reprocessing). EMA's Production report reaches `report_after` days after the
    visit; it posted Medicare's payment `posted_after` days after the visit, or not at all (None). The A/R of the report's
    day holds the lines on the Primary coverage, or (second_ar) the share on the second payer's own claim, Payment
    Pending. With `wrote_off`, EMA's posting of the payment wrote each line's coinsurance off the same day (PR-2,
    noncontractual, nobody's decision) and the A/R holds nothing of the lines. The remittance goes in the store; returns
    EMA's claim id, the Production rows and the A/R rows (load them once: a newer report supersedes an older one that
    covers less)."""
    cid, link, s = F.claim_id(n), F.link_no(n), svc.isoformat()
    after = lambda d: svc + dt.timedelta(days=d)      # noqa: E731
    lines = [ln("11102", 160, 72.00, [("CO", "45", 70.00), ("PR", "2", 18.00)], svc=s, allowed=90.00),
             ln("17000", 120, 48.00, [("CO", "45", 60.00), ("PR", "2", 12.00)], svc=s, allowed=60.00)]
    remit(store, trace=f"5512{n:02d}01", paid_on=after(paid_after).isoformat(), payer="MEDICARE TEST", claims=[
        {"pcn": cid, "cfi": "MB", "status": "19" if crossover else "1", "crossover": "TESTCARE HEALTH" if crossover else None,
         "lines": lines}])
    if reproc_after is not None:
        back = [dict(x, charge=-x["charge"], paid=-x["paid"], allowed=-x["allowed"], adj=[(g, r, -a) for g, r, a in x["adj"]])
                for x in lines]
        remit(store, trace=f"5512{n:02d}02", paid_on=after(reproc_after).isoformat(), payer="MEDICARE TEST", claims=[
            {"pcn": cid, "cfi": "MB", "status": "22", "lines": back}, {"pcn": cid, "cfi": "MB", "lines": lines}])
    kw = dict(svc=svc, primary=P["medicare"], secondary=second)
    rows = [charge(link, "11102", 160, posted=after(2), status="Payment Pending", **kw),
            charge(link, "17000", 120, posted=after(2), status="Payment Pending", **kw)]
    if posted_after is not None:
        rows += [pay(link, f"5512{n:02d}01", 72.00, "11102", posted=after(posted_after), payer=P["medicare"], **kw),
                 pay(link, f"5512{n:02d}01", 48.00, "17000", posted=after(posted_after), payer=P["medicare"], **kw),
                 F.production_row(link=link, cpt="11102", reason="CO-45", contractual=70.00, posted=after(posted_after),
                                  check=f"5512{n:02d}01", payer=P["medicare"], **kw),
                 F.production_row(link=link, cpt="17000", reason="CO-45", contractual=60.00, posted=after(posted_after),
                                  check=f"5512{n:02d}01", payer=P["medicare"], **kw)]
        if wrote_off:
            rows += [F.production_row(link=link, cpt=c, reason="PR-2", noncontractual=amt, posted=after(posted_after),
                                      check=f"5512{n:02d}01", payer=P["medicare"], **kw) for c, amt in (("11102", 18.00), ("17000", 12.00))]
    rows.append(later(svc, after(report_after)))
    if wrote_off:
        ar = []
    elif second_ar:
        ar = [F.ar_row(claim=F.claim_id(n, sub=2), link=link, svc=svc, cpt=c, coverage="Secondary", current=amt,
                       aging=after(report_after), primary=P["medicare"], secondary=second)
              for c, amt in (("11102", 18.00), ("17000", 12.00))]
    else:
        open_ = 88.00 if posted_after is None else 18.00
        ar = [F.ar_row(claim=cid, link=link, svc=svc, cpt="11102", current=160.00 if posted_after is None else open_,
                       aging=after(2), primary=P["medicare"], secondary=second),
              F.ar_row(claim=cid, link=link, svc=svc, cpt="17000", current=120.00 if posted_after is None else 12.00,
                       aging=after(2), primary=P["medicare"], secondary=second)]
    return cid, rows, ar


def w1_world(store, lg, tmp_path, **kw) -> str:
    cid, rows, ar = w1_rows(store, **kw)
    load(store, lg, tmp_path, rows, ar)
    return cid


def newer(store, lg, tmp_path, rows, ar, svc: D, day: str) -> None:
    """EMA's next reports, of `day`: the same lines, still open, with nothing posted since. "Nothing came by the day it was due" is a fact
    only on reports that run to that day (29 Dec 2026, remitwatch.silence)."""
    on = D.fromisoformat(day)
    load(store, lg, tmp_path, rows[:-1] + [later(svc, on)], ar + [F.ar_row(claim=F.claim_id(98), link=F.link_no(98), svc=svc, cpt="99212",
                                                                          aging=on, patient=3)])


def held(rows) -> bool:
    """Whether every item is off Work now until a newer report of EMA's says whether the answer came."""
    return bool(rows) and all((r["work_state"], r["state_rule"]) == ("cant_check", "cant_check_files_end") for r in rows)


def snb(store, cid):
    return sorted((r for r in items(store, "SECONDARY_NOT_BILLED") if r["patient_control_number"] == cid),
                  key=lambda r: r["procedure_code"])


def drawer(store, r, today):
    store.conn.row_factory = None
    return story.explain(store.conn, r["finding_id"], today=today)


SVC_W1 = D(2026, 3, 2)


def test_w1_a_second_payer_is_not_work_until_the_practice_usually_bills_it(world, tmp_path):
    """The judges' case: Medicare paid on day 13 (no crossover), EMA's report reaches day 14 and has not posted the payment,
    and today is day 18. Each line's share is waiting, not Work now, until 30 days after Medicare's payment (day 43):
    the step says it is not work yet, to post Medicare's payment (which sends the second claim), and to check then that
    Testcare Health was billed. The list's amount and the drawer's are the share. On day 43 with nothing on file it is
    Work now, "bill it", as before."""
    store, lg = world
    cid, rows, ar = w1_rows(store, n=61, svc=SVC_W1)
    load(store, lg, tmp_path, rows, ar)
    today = (SVC_W1 + dt.timedelta(days=18)).isoformat()
    follow = (SVC_W1 + dt.timedelta(days=13 + states.SECOND_BILL_DAYS)).isoformat()
    run(store, today)
    got = snb(store, cid)
    assert [(r["procedure_code"], r["shortfall_cents"], r["work_state"], r["state_rule"], r["follow_up_on"]) for r in got] == [
        ("11102", 1800, "waiting", "second_bill_wait", follow), ("17000", 1200, "waiting", "second_bill_wait", follow)], brief(got)
    b = got[0]["state_basis"]
    assert "Not due yet" in b and "EMA has not posted it yet" in b and "Testcare Health" in b, b
    out = drawer(store, got[0], today)
    nxt = out["next_step"]
    assert nxt["route"] == "wait" and nxt["action"].startswith("Not work yet"), nxt["action"]
    assert "check that Testcare Health was billed" in nxt["action"], nxt["action"]
    assert any(s.startswith("Post MEDICARE TEST's payment of ") for s in nxt["steps"]), nxt["steps"]
    assert nxt["expected_cents"] == got[0]["shortfall_cents"] == 1800, (nxt["expected_cents"], nxt["expected_basis"])
    assert nxt["expected_basis"] == "the share the first payer left (its 835)", nxt["expected_basis"]
    assert "within 30 days" in nxt["basis"], nxt["basis"]
    # the wait has passed with nothing on file: nobody can tell while EMA's reports end before that day; once they reach it, never billed, Work now
    run(store, follow)
    assert held(snb(store, cid)), brief(snb(store, cid))
    newer(store, lg, tmp_path, rows, ar, SVC_W1, follow)
    run(store, follow)
    due = snb(store, cid)
    assert [(r["work_state"], r["state_rule"]) for r in due] == [("work_now", "open")] * 2, brief(due)
    assert drawer(store, due[0], follow)["next_step"]["action"].startswith("Bill Testcare Health"), \
        drawer(store, due[0], follow)["next_step"]["action"]


def test_w1_ema_posted_the_payment_and_the_year_turns_while_it_waits(world, tmp_path):
    """Medicare paid on Dec 20; EMA posted it on Dec 23. The wait runs into the new year (Jan 19); the step no longer asks
    for the posting."""
    store, lg = world
    svc = D(2025, 12, 7)
    cid = w1_world(store, lg, tmp_path, n=62, svc=svc, paid_after=13, posted_after=16, report_after=17)
    today = (svc + dt.timedelta(days=19)).isoformat()
    run(store, today)
    got = snb(store, cid)
    assert [(r["work_state"], r["state_rule"], r["follow_up_on"]) for r in got] == [("waiting", "second_bill_wait", "2026-01-19")] * 2, \
        brief(got)
    assert "EMA has posted it" in got[0]["state_basis"], got[0]["state_basis"]
    nxt = drawer(store, got[0], today)["next_step"]
    assert not any(s.lower().startswith("post medicare") for s in nxt["steps"]), nxt["steps"]


def test_w1_controls_an_old_payment_work_on_file_a_person_and_a_crossover_decide_as_before(world, tmp_path):
    """Controls that stay as they were: Medicare paid 40 days ago (Work now, bill it); EMA's A/R shows the share on
    Testcare Health's own claim, Payment Pending (billed: it waits for that payer's answer, second_pending_in_ema); a
    person marked the item Sent (the person decides); a crossover (claim status 19) waits 45 days in detection and is
    then a carrier to chase, never held by this wait."""
    store, lg = world
    rows, ar, cids = [], [], {}
    for name, kw in (("old", dict(n=63, svc=SVC_W1, paid_after=13, posted_after=15, report_after=58)),
                     ("billed", dict(n=64, svc=SVC_W1, paid_after=13, posted_after=15, report_after=17, second_ar=True)),
                     ("crossed", dict(n=65, svc=SVC_W1, paid_after=10, posted_after=12, report_after=58, crossover=True)),
                     ("late", dict(n=66, svc=SVC_W1 + dt.timedelta(days=37), paid_after=13, posted_after=15, report_after=16))):
        cids[name], r_, a_ = w1_rows(store, **kw)
        rows += r_
        ar += a_
    load(store, lg, tmp_path, rows, ar)
    today = (SVC_W1 + dt.timedelta(days=58)).isoformat()
    run(store, today)
    mine = snb(store, cids["billed"])
    assert [(r["work_state"], r["state_rule"]) for r in mine] == [("waiting", "second_pending_in_ema")] * 2, brief(mine)
    old = snb(store, cids["old"])
    assert [(r["work_state"], r["state_rule"]) for r in old] == [("work_now", "open")] * 2, brief(old)
    cx = snb(store, cids["crossed"])
    assert cx and all(r["state_rule"] != "second_bill_wait" for r in cx), brief(cx)
    # a person's Sent on an item still inside the wait decides it, never this rule
    when = SVC_W1 + dt.timedelta(days=58)
    r = snb(store, cids["late"])[0]
    assert r["state_rule"] == "second_bill_wait", brief(snb(store, cids["late"]))
    assert actions.apply_status(store.conn, r["finding_id"], "appealed", "Billed: Testcare Health", None, "Biller One",
                                at=f"{when.isoformat()}T15:00:00+00:00")
    store.conn.commit()
    x = state_now(store, dict(r, status="appealed"), when.isoformat())
    assert x["work_state"] == "waiting" and x["rule"] != "second_bill_wait" and x["person"], (x["rule"], x["state_basis"])


def test_w1_a_share_ema_wrote_off_when_it_posted_the_payment_is_work_now_not_a_wait(world, tmp_path):
    """The release review's patient-1. Medicare paid on day 13; EMA posted the payment on day 15 and, the same day, wrote
    each line's coinsurance off (nobody's decision), so EMA's balance is $0 with nothing from the patient or Testcare
    Health. The wait rests on posting the payment sending the second claim; here the posting closed the share instead,
    and nothing will bill Testcare Health. Work now at once (bill it, and reverse the write-off first), never "Not due
    yet: ... EMA has posted it" for 30 days. The control, EMA posted and still holds the share open, still waits."""
    store, lg = world
    rows, ar, cids = [], [], {}
    for name, kw in (("wrote_off", dict(n=68, wrote_off=True)), ("open", dict(n=69))):
        cids[name], r_, a_ = w1_rows(store, svc=SVC_W1, paid_after=13, posted_after=15, report_after=17, **kw)
        rows += r_
        ar += a_
    load(store, lg, tmp_path, rows, ar)
    today = (SVC_W1 + dt.timedelta(days=19)).isoformat()
    run(store, today)
    got = snb(store, cids["wrote_off"])
    assert [(r["procedure_code"], r["shortfall_cents"]) for r in got] == [("11102", 1800), ("17000", 1200)], brief(got)
    assert all(json.loads(r["evidence"]).get("ema_wrote_off_share") for r in got), brief(got)
    assert [(r["work_state"], r["state_rule"]) for r in got] == [("work_now", "open")] * 2, brief(got)
    nxt = drawer(store, got[0], today)["next_step"]
    assert nxt["route"] == "bill_secondary" and nxt["action"].startswith("Bill Testcare Health"), nxt["action"]
    assert any("reverse that write-off" in s for s in nxt["steps"]), nxt["steps"]
    assert nxt["expected_cents"] == got[0]["shortfall_cents"] == 1800, (nxt["expected_cents"], nxt["expected_basis"])
    held = snb(store, cids["open"])
    assert [(r["work_state"], r["state_rule"]) for r in held] == [("waiting", "second_bill_wait")] * 2, brief(held)
    assert "EMA has posted it" in held[0]["state_basis"], held[0]["state_basis"]


SVC_W1L = D(2026, 4, 6)


@pytest.mark.parametrize("case", ["limit_90", "paid_after_the_margin", "limit_year", "reprocessed"])
def test_w1_the_wait_never_takes_the_share_past_the_second_payers_limit(world, tmp_path, case):
    """The wait ends two weeks before the second payer's filing limit at the latest (states.margin_cap, as every wait on work
    nobody can confirm), and never later than 30 days after the first payer's first payment of the service. Blue Cross
    Test Plan's limit is 90 days from the date of service (codes: Anthem / BCBS, no later day from the remittance), so
    Medicare's payment on day 66 leaves a wait to day 76, then Work now, never Waiting until day 96 with the limit gone on
    day 90. A payment after day 76 is Work now at once. Testcare Health's year (a visit of Nov 3, 2025): Medicare's
    payment on day 342 waits to day 351. Medicare paid on day 13 and reprocessed the claim on day 40: the second payer was
    due 30 days after the first payment (day 43), not after the reprocessing. The list's state and the drawer's step
    agree, and the step's day is before the limit."""
    store, lg = world
    svc, kw, wait_to, today = {
        "limit_90": (SVC_W1L, dict(second=P["bcbs"], paid_after=66, posted_after=69, report_after=70), 76, 72),
        "paid_after_the_margin": (SVC_W1L, dict(second=P["bcbs"], paid_after=80, posted_after=82, report_after=83), None, 84),
        "limit_year": (D(2025, 11, 3), dict(paid_after=342, posted_after=344, report_after=345), 351, 346),
        "reprocessed": (SVC_W1L, dict(paid_after=13, posted_after=15, reproc_after=40, report_after=41), 43, 41)}[case]
    on = lambda d: (svc + dt.timedelta(days=d)).isoformat()      # noqa: E731
    cid, rows, ar = w1_rows(store, n=67, svc=svc, **kw)
    load(store, lg, tmp_path, rows, ar)
    run(store, on(today))
    got = snb(store, cid)
    assert len(got) == 2, brief(got)
    limit = got[0]["appeal_deadline"]
    if wait_to is None:
        assert [(r["work_state"], r["state_rule"]) for r in got] == [("work_now", "open")] * 2, brief(got)
        return
    assert [(r["work_state"], r["state_rule"], r["follow_up_on"]) for r in got] == [
        ("waiting", "second_bill_wait", on(wait_to))] * 2, (brief(got), [r["follow_up_on"] for r in got], limit)
    assert on(wait_to) < limit, (wait_to, limit)
    nxt = drawer(store, got[0], on(today))["next_step"]
    assert f"On {story.day(on(wait_to))}" in " ".join(nxt["steps"]), nxt["steps"]
    # the wait's last day passed with nothing on file: Work now, bill it, before the limit
    newer(store, lg, tmp_path, rows, ar, svc, on(wait_to))
    run(store, on(wait_to))
    due = snb(store, cid)
    assert [(r["work_state"], r["state_rule"]) for r in due] == [("work_now", "open")] * 2, brief(due)


# ================================================== S1: a second payer whose every earlier answer for the patient paid $0
#   S1  A second payer billed for the share, with no answer yet, whose answers to the patient's earlier bills come under
#       another payer's name (matched to it by claim number: the bill's 837 went to it as the second payer) and each paid
#       $0, leaving the share to the patient, over years. At its follow-up the item said "ask the second payer"; the
#       share is the patient's. Waiting, it says to expect a $0 answer; due, it is a bill to the patient (EMA's reports
#       read first), never a call.
SHARE_837 = ("TESTSHARE HEALTH PLAN", "TSH01")      # the second payer the 837s name (invented)
SHARE_EMA = "Testshare Health Plan"                 # the same, as EMA names it
UNDER = "TESTCARRIER ONE"                           # the name its answers come under on the 835s (invented)
SVC_S1 = D(2026, 3, 2)


def sent837(store, *, cid: str, day: str, svc: str, payer: tuple = SHARE_837, resp: str = "S", code: str = "99213") -> None:
    """One 837 claim the practice sent (claims_837 and its line, as x12_837 keeps them), to `payer` as payer `resp`."""
    from remitwatch import x12_837
    x12_837.ensure_schema(store.conn)
    key = f"K837-S1-{cid}-{day}-{payer[1]}"
    store.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, payer_name, payer_id, "
                       "payer_resp) VALUES (?,?,?,?,?,?,?)", (key, cid, day, "1", payer[0], payer[1], resp))
    store.conn.execute("INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, service_date) "
                       "VALUES (?,?,?,?,?,?)", (key + "-1", key, cid, 1, code, svc))
    store.conn.commit()


def s1_world(store, lg, tmp_path, *, reads: list | None = None, earlier=(D(2024, 3, 11), D(2024, 9, 16), D(2025, 2, 17), D(2025, 8, 4)), paid_once: float = 0.0,
             earlier_to: tuple | None = None, current_837: bool = True, n0: int = 40, second: tuple = (SHARE_837, SHARE_EMA),
             deductible_before: bool = False, answer: str = "share") -> str:
    """The patient's earlier visits (`earlier`): Medicare paid each 99213 ($80.00, $20.00 coinsurance left; with
    deductible_before, $0.00 with the whole $100.00 allowed on the deductible), the bill went to Testshare Health Plan as
    the second payer (its 837, or to `earlier_to`), and the answer came on an 835 under Testcarrier One's name as second
    payer (claim status 2) paying $0 (the first one `paid_once`). `answer`: what each answer did with the share Medicare
    left: put it on the patient (share, PR), wrote it off as contractual (contractual, CO-45: the patient may not be
    billed), or asked for the first payer's payment information (info, CO-16 with remark MA04: send the claim again; info_on_patient,
    the same filed under PR), for the patient's own answer (patient_asked, PR-227; asked_on_the_claim, its reason on the claim itself) or for
    another plan (another_first, PR-22); or
    only the first bill's answer wrote it off (one_contractual); or the first bill's answer put it on the patient and ten
    days later the payer reversed that answer and answered again, writing it off (reprocessed); or the first bill's answer
    wrote it off and ten days later the payer reversed that answer and answered again, putting it on the patient
    (reversed_then_left); or the first bill's answer put it on the patient and ten days later the payer answered again,
    writing it off, with no reversal (answered_twice); or the first bill's answer put it on the patient and ten days later
    the payer reversed that answer and gave none since (reversed_only); or the first bill held a 99213 and a 17000, Medicare
    left $12.00 and $8.00 of coinsurance on them, and the payer answered them in two claims, each putting its part on the
    patient (split). This visit (Mar 2, 2026): Medicare paid on Mar 18 and left $20.00 of coinsurance; EMA posted it on Mar
    20 and holds Testshare Health Plan as the second payer; its 837 went to Testshare on Mar 23 (`current_837`), and
    nothing answered it. `second`: the second payer as the 837s name it and as EMA does. EMA's rows go into `reads` too, for a
    newer report of the same lines (s1_due). Returns this visit's claim id."""
    to837, to_ema = second
    for i, when in enumerate(earlier):
        cid, s = F.claim_id(n0 + i), when.isoformat()
        if answer == "split" and i == 0:
            # Medicare left $12.00 on the 99213 and $8.00 on the 17000; the second payer answered each in a claim of its own
            remit(store, trace=f"6610{n0 + i:02d}1", paid_on=(when + dt.timedelta(days=16)).isoformat(), payer="MEDICARE TEST",
                  claims=[{"pcn": cid, "cfi": "MB", "lines": [
                      ln("99213", 150, 48.00, [("CO", "45", 90.00), ("PR", "2", 12.00)], svc=s, allowed=60.00),
                      ln("17000", 110, 32.00, [("CO", "45", 70.00), ("PR", "2", 8.00)], svc=s, allowed=40.00)]}])
            sent837(store, cid=cid, day=(when + dt.timedelta(days=20)).isoformat(), svc=s, payer=earlier_to or to837)
            remit(store, trace=f"6620{n0 + i:02d}1", paid_on=(when + dt.timedelta(days=35)).isoformat(), payer=UNDER,
                  claims=[{"pcn": cid, "status": "2", "lines": [ln("99213", 150, 0.0, [("OA", "23", 138.00), ("PR", "1", 12.00)], svc=s)]},
                          {"pcn": cid, "status": "2", "lines": [ln("17000", 110, 0.0, [("OA", "23", 102.00), ("PR", "1", 8.00)], svc=s)]}])
            continue
        first = ([("CO", "45", 50.00), ("PR", "1", 100.00)] if deductible_before else [("CO", "45", 50.00), ("PR", "2", 20.00)])
        remit(store, trace=f"6610{n0 + i:02d}1", paid_on=(when + dt.timedelta(days=16)).isoformat(), payer="MEDICARE TEST",
              claims=[{"pcn": cid, "cfi": "MB", "lines": [ln("99213", 150, 0.00 if deductible_before else 80.00, first, svc=s,
                                                             allowed=100.00)]}])
        sent837(store, cid=cid, day=(when + dt.timedelta(days=20)).isoformat(), svc=s, payer=earlier_to or to837)
        pay_ = paid_once if i == 0 else 0.0
        left = (100.00 if deductible_before else 20.00) - pay_
        how = {"one_contractual": "contractual" if i == 0 else "share", "reprocessed": "share", "answered_twice": "share",
               "reversed_only": "share",
               "reversed_then_left": "contractual" if i == 0 else "share", "split": "share"}.get(answer, answer)
        kinds = {"share": ([("OA", "23", 150.00 - left - pay_), ("PR", "1", left)], ()),
                 "contractual": ([("OA", "23", 150.00 - left - pay_), ("CO", "45", left)], ()),
                 "info": ([("CO", "16", 150.00 - pay_)], ("MA04",)),
                 "info_on_patient": ([("PR", "16", 150.00 - pay_)], ("MA04",)), "patient_asked": ([("PR", "227", 150.00 - pay_)], ("N179",)),
                 "another_first": ([("PR", "22", 150.00 - pay_)], ()), "asked_on_the_claim": ([("PR", "227", 150.00 - pay_)], ("N179",))}
        adj_, rmk_ = kinds[how]
        tk_ = remit(store, trace=f"6620{n0 + i:02d}1", paid_on=(when + dt.timedelta(days=35)).isoformat(), payer=UNDER,
                    claims=[{"pcn": cid, "status": "2", "lines": [ln("99213", 150, pay_, adj_, svc=s, rmk=rmk_)]}])
        if how == "asked_on_the_claim":
            store.conn.execute("UPDATE adjustments SET line_key = NULL, level = 'claim' WHERE transaction_key = ?", (tk_,))
        if answer in ("reprocessed", "reversed_then_left") and i == 0:
            back = [(g, r, -a) for g, r, a in adj_]
            again = kinds["contractual" if answer == "reprocessed" else "share"][0]
            remit(store, trace=f"6620{n0 + i:02d}2", paid_on=(when + dt.timedelta(days=45)).isoformat(), payer=UNDER,
                  claims=[{"pcn": cid, "status": "22", "lines": [ln("99213", -150, -pay_, back, svc=s)]},
                          {"pcn": cid, "status": "2", "lines": [ln("99213", 150, pay_, again, svc=s)]}])
        if answer == "reversed_only" and i == 0:
            remit(store, trace=f"6620{n0 + i:02d}2", paid_on=(when + dt.timedelta(days=45)).isoformat(), payer=UNDER,
                  claims=[{"pcn": cid, "status": "22", "lines": [ln("99213", -150, -pay_, [(g, r, -a) for g, r, a in adj_], svc=s)]}])
        if answer == "answered_twice" and i == 0:
            remit(store, trace=f"6620{n0 + i:02d}2", paid_on=(when + dt.timedelta(days=45)).isoformat(), payer=UNDER,
                  claims=[{"pcn": cid, "status": "2", "lines": [ln("99213", 150, pay_, kinds["contractual"][0], svc=s)]}])
    cid, link, s = F.claim_id(n0 + 9), F.link_no(n0 + 9), SVC_S1.isoformat()
    remit(store, trace=f"6610{n0 + 9:02d}1", paid_on="2026-03-18", payer="MEDICARE TEST",
          claims=[{"pcn": cid, "cfi": "MB", "lines": [ln("99213", 150, 80.00, [("CO", "45", 50.00), ("PR", "2", 20.00)], svc=s,
                                                         allowed=100.00)]}])
    if current_837:
        sent837(store, cid=cid, day="2026-03-23", svc=s, payer=to837)
    kw = dict(svc=SVC_S1, primary=P["medicare"], secondary=to_ema)
    rows = [charge(link, "99213", 150, posted=D(2026, 3, 4), **kw),
            pay(link, f"6610{n0 + 9:02d}1", 80.00, "99213", posted=D(2026, 3, 20), payer=P["medicare"], **kw),
            F.production_row(link=link, cpt="99213", reason="CO-45", contractual=50.00, posted=D(2026, 3, 20),
                             check=f"6610{n0 + 9:02d}1", payer=P["medicare"], **kw),
            later(SVC_S1, D(2026, 4, 27))]
    ar = [F.ar_row(claim=F.claim_id(n0 + 9, sub=2), link=link, svc=SVC_S1, cpt="99213", coverage="Secondary", current=20.00,
                   aging=D(2026, 4, 27), primary=P["medicare"], secondary=to_ema)] if not current_837 else \
        [F.ar_row(claim=cid, link=link, svc=SVC_S1, cpt="99213", current=20.00, aging=D(2026, 3, 4), primary=P["medicare"],
                  secondary=to_ema)]
    load(store, lg, tmp_path, rows, ar)
    if reads is not None:
        reads += [rows, ar]
    return cid


def s1_due(store, lg, tmp_path, reads: list, r: dict) -> str:
    """The day after the item's follow-up day, once EMA's reports run to it with nothing from the second payer. Before they are loaded
    nobody can tell whether it answered, and the item is on nobody's list."""
    due = (D.fromisoformat(r["follow_up_on"]) + dt.timedelta(days=1)).isoformat()
    run(store, due)
    assert held([s1_item(store, r["patient_control_number"])]), brief([s1_item(store, r["patient_control_number"])])
    newer(store, lg, tmp_path, reads[0], reads[1], SVC_S1, due)
    run(store, due)
    return due


def s1_item(store, cid):
    got = [r for r in items(store, "SECONDARY_NOT_BILLED") if r["patient_control_number"] == cid]
    assert len(got) == 1, brief(items(store))
    return got[0]


@pytest.mark.parametrize("how", ["837", "ema_ar"])
def test_s1_a_second_payer_that_paid_nothing_on_every_earlier_bill_is_a_patient_balance_at_its_follow_up(world, tmp_path, how):
    """The judges' case (the skeptic's reading): four earlier bills over two years, each answered by the second payer under
    another payer's name with $0 and the share left to the patient. This visit was billed to it (its 837, or its claim
    pending on EMA's A/R). Waiting: the step says to expect a $0 answer and, when it posts or at the follow-up, to move the
    share to the patient and send one statement, never to call. At the follow-up with nothing from it: Work now as a bill
    to the patient for the share (route bill_patient), never "ask the second payer"."""
    store, lg = world
    reads: list = []
    cid = s1_world(store, lg, tmp_path, reads=reads, current_837=(how == "837"))
    run(store, "2026-04-29")
    r = s1_item(store, cid)
    h = json.loads(r["evidence"]).get("second_history")
    assert h and (h["n"], h["paid_cents"], h["years"], h["under"], h.get("left_n")) == (4, 0, ["2024", "2025"], [UNDER], 4), h
    assert r["work_state"] == "waiting" and r["follow_up_on"], brief([r])
    nxt = drawer(store, r, "2026-04-29")["next_step"]
    assert nxt["action"].startswith("Expect a $0 answer from Testshare Health Plan"), nxt["action"]
    assert "do not call" in nxt["action"] and "send one statement" in nxt["action"], nxt["action"]
    due = s1_due(store, lg, tmp_path, reads, r)
    r = s1_item(store, cid)
    assert (r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("work_now", "second_pays_nothing", 2000), brief([r])
    assert "Do not call" in r["state_basis"] and "each paid $0" in r["state_basis"], r["state_basis"]
    nxt = drawer(store, r, due)["next_step"]
    assert nxt["route"] == "bill_patient" and nxt["action"].startswith("Bill the patient $20.00"), nxt["action"]
    assert nxt["expected_cents"] == r["shortfall_cents"] == 2000, (nxt["expected_cents"], nxt["expected_basis"])
    assert not nxt["action"].startswith("Ask"), nxt["action"]
    # the lists call it a check first (what to do: the bill to the patient), never a follow-up call
    assert states.WORK_AGAIN.get(r["state_rule"]) == "check", "a bill to the patient, never a follow-up call"


def test_s1_every_surface_says_to_bill_the_patient_never_the_second_payer(world, tmp_path, monkeypatch):
    """The critic's review of 14 Dec 2026 (critic-2): at the follow-up, the item's panel said "Bill the patient ... Do not call
    the second payer", while the Worklist's export, Ask's item, the row's kind and due words and Today's counts said "Bill
    the second payer: send the claim to the second payer", the work the person had done weeks before. Every surface says
    what is due now: the kind is a check first (insights.work_type, kind_sql, the brief's work_again the pages read), and
    what to do is the state's own words (insights.due_now: the export, Ask, the What to do box), the panel's step."""
    from remitwatch import ask_items, insights
    monkeypatch.setattr(ask_items, "mask_question", lambda t: (t, 0))     # no site here: no names to mask in fixed words
    store, lg = world
    reads: list = []
    cid = s1_world(store, lg, tmp_path, reads=reads, current_837=True)
    run(store, "2026-04-29")
    r = s1_item(store, cid)
    due = s1_due(store, lg, tmp_path, reads, r)
    r = s1_item(store, cid)
    assert (r["work_state"], r["state_rule"]) == ("work_now", "second_pays_nothing"), brief([r])
    nxt = drawer(store, r, due)["next_step"]
    assert nxt["route"] == "bill_patient" and nxt["action"].startswith("Bill the patient $20.00"), nxt["action"]
    # the kind: the row, the export's Kind of work, Today's counts and the list each count opens
    k = insights.work_type(r["signal"], r["actionable"], r["carc"], r["state_rule"], r.get("late_kind"))
    labels = {t["key"]: t["label"] for t in insights.WORK_TYPES}
    assert k == "check" and labels[k] != "Bill the second payer", (k, labels.get(k))
    cols = {x[1] for x in store.conn.execute("PRAGMA table_info(findings)")}
    for key in ("bill", "check"):
        cond, params = insights.kind_sql(key, cols)
        got = {x[0] for x in store.conn.execute(f"SELECT finding_id FROM findings WHERE {cond}", params)}
        assert (r["finding_id"] in got) == (key == "check"), (key, sorted(got))
    # the pages' rows (desk.js dueOf, today.js kindFor) read the brief's work_again: "Check first", never "Bill by"
    store.conn.row_factory = None
    assert insights.brief(store.conn, due)["work_again"].get(r["state_rule"]) == "check"
    # what to do: the export's and the What to do box's words, and Ask's, the panel's step, never the second payer's bill
    what = insights.due_now(r["signal"], r["actionable"], r["carc"], r["state_rule"], r["state_basis"])
    ask = ask_items._base(r, ())
    for said in (what, ask["what_to_do"]):
        assert said and said.startswith("Bill the patient $20.00") and "Do not call Testshare Health Plan" in said, said
        assert "Send the claim to the second payer" not in said, said
    assert ask["kind_of_work"]["key"] == "check", ask["kind_of_work"]


@pytest.mark.parametrize("case", ["paid_once", "two_only", "one_year", "other_payer"])
def test_s1_controls_a_second_payer_that_may_pay_is_followed_up_as_before(world, tmp_path, case):
    """Controls that are asked about their claim as before (follow_up_due): one earlier answer paid $5.00; only two earlier
    bills; all four in one calendar year (a deductible not met yet pays $0 too); the earlier bills went to another payer
    (their $0 answers are not this payer's)."""
    store, lg = world
    kw = {"paid_once": dict(paid_once=5.00), "two_only": dict(earlier=(D(2024, 9, 16), D(2025, 8, 4))),
          "one_year": dict(earlier=(D(2025, 2, 17), D(2025, 5, 12), D(2025, 8, 4), D(2025, 10, 6))),
          "other_payer": dict(earlier_to=("TESTOTHER HEALTH", "TOH01"))}[case]
    reads: list = []
    cid = s1_world(store, lg, tmp_path, reads=reads, **kw)
    run(store, "2026-04-29")
    r = s1_item(store, cid)
    assert r["work_state"] == "waiting", brief([r])
    due = s1_due(store, lg, tmp_path, reads, r)
    r = s1_item(store, cid)
    assert (r["work_state"], r["state_rule"]) == ("work_now", "follow_up_due"), (case, brief([r]))
    assert drawer(store, r, due)["next_step"]["action"].startswith("Ask Testshare Health Plan"), case


GAP_837 = ("TESTGAP SUPPLEMENT", "TGS01")           # a Medigap carrier (codes: Medicare Supplement carriers; invented)
GAP_EMA = "Testgap Supplement"
# a Medigap carrier with a payer group of its own (codes: AARP Medicare Supplement (UHC), kind supplement; payer id invented)
OWN_GAP_837 = ("AARP MEDICARE SUPPLEMENT", "AMS01")
OWN_GAP_EMA = "AARP Medicare Supplement"
TPA_837 = ("TESTSHARE BENEFIT PLAN", "TSB01")       # a self-funded plan's administrator (codes: Self-funded plan TPAs)
TPA_EMA = "Testshare Benefit Plan"


@pytest.mark.parametrize("case", ["deductible_only_before", "across_one_year_end", "supplement", "supplement_own_group",
                                  "many_insurers"])
def test_s1_a_zero_answer_that_says_nothing_of_this_share_keeps_the_follow_up(world, tmp_path, case):
    """The review of 11 Dec 2026 (F4): a $0 answer counts only where the first payer left the same kind of share on that bill,
    and over a year or more, and never for a Medigap carrier, which pays the coinsurance Medicare leaves by design, nor for
    a group of many insurers. Each case is followed up with the payer as before, never a bill to the patient: the earlier
    bills each left only the Part B deductible (a supplement pays $0 on it, and pays coinsurance), this visit's share being
    coinsurance; three bills six weeks apart across one year's end (two calendar years, 84 days); a Medigap carrier whose
    answers paid $0 on the coinsurance of bills over two years (a lapsed policy or a misread answer is the payer's to
    explain, never the patient's to pay on a guess); the same with a Medigap carrier that has a payer group of its own
    (AARP Medicare Supplement), which only the kind of payer leaves out (the second review of 11 Dec 2026, R2-5: the other
    carrier's group, Medicare Supplement carriers, is also a group of many insurers); and a self-funded plan's
    administrator, whose group's answers on the patient's earlier bills may be another plan's."""
    store, lg = world
    kw = {"deductible_only_before": dict(deductible_before=True),
          "across_one_year_end": dict(earlier=(D(2024, 12, 2), D(2025, 1, 13), D(2025, 2, 24))),
          "supplement": dict(second=(GAP_837, GAP_EMA)), "supplement_own_group": dict(second=(OWN_GAP_837, OWN_GAP_EMA)),
          "many_insurers": dict(second=(TPA_837, TPA_EMA))}[case]
    reads: list = []
    cid = s1_world(store, lg, tmp_path, reads=reads, **kw)
    run(store, "2026-04-29")
    r = s1_item(store, cid)
    if case == "supplement_own_group":
        ev = json.loads(r["evidence"])
        h = ev.get("second_history") or {}
        assert (ev.get("second_payer"), ev.get("second_payer_kind")) == ("AARP Medicare Supplement (UHC)", "supplement"), ev
        assert (h.get("n"), h.get("left_n"), h.get("paid_cents")) == (4, 4, 0), h   # only the kind of payer leaves it out
    assert r["work_state"] == "waiting", brief([r])
    assert not drawer(store, r, "2026-04-29")["next_step"]["action"].startswith("Expect a $0 answer"), case
    due = s1_due(store, lg, tmp_path, reads, r)
    r = s1_item(store, cid)
    assert (r["work_state"], r["state_rule"]) == ("work_now", "follow_up_due"), (case, brief([r]), r["state_basis"])
    assert drawer(store, r, due)["next_step"]["action"].startswith("Ask "), case


@pytest.mark.parametrize("answer", ["contractual", "info", "info_on_patient", "patient_asked", "asked_on_the_claim", "another_first", "one_contractual", "reprocessed"])
def test_s1_a_zero_answer_that_did_not_leave_the_share_to_the_patient_keeps_the_follow_up(world, tmp_path, answer):
    """The second review of 11 Dec 2026 (R2-2): the rule read only what the second payer's earlier answers paid, never what
    they did with the share, yet its words say each "left the share to the patient". The four earlier bills over two
    years, each answered with $0 that left nothing on the patient: the second payer wrote the $20.00 off as contractual
    (CO-45: the patient may not be billed for it), or asked for Medicare's payment information (CO-16 with MA04: the claim
    is to be sent again). The evidence counts no bill that left the share to the patient, and the item is followed up with
    the payer as before, never "expect a $0 answer" or a bill to the patient with "Do not call". One such answer among the
    four is enough to keep the follow-up: the first bill's answer wrote the share off, or put it on the patient and was
    reversed and answered again writing it off (the two answers' shares are not added together). An answer that only asks for
    something left nobody anything, also where it is filed under the patient's group (30 Dec 2026)."""
    store, lg = world
    reads: list = []
    cid = s1_world(store, lg, tmp_path, reads=reads, answer=answer)
    run(store, "2026-04-29")
    r = s1_item(store, cid)
    h = json.loads(r["evidence"]).get("second_history")
    left_n = 3 if answer in ("one_contractual", "reprocessed") else 0
    assert h and (h["n"], h["paid_cents"], h.get("left_n")) == (4, 0, left_n), h
    assert r["work_state"] == "waiting", brief([r])
    assert not drawer(store, r, "2026-04-29")["next_step"]["action"].startswith("Expect a $0 answer"), answer
    due = s1_due(store, lg, tmp_path, reads, r)
    r = s1_item(store, cid)
    assert (r["work_state"], r["state_rule"]) == ("work_now", "follow_up_due"), (answer, brief([r]), r["state_basis"])
    assert "Do not call" not in r["state_basis"], r["state_basis"]
    nxt = drawer(store, r, due)["next_step"]
    assert nxt["action"].startswith("Ask Testshare Health Plan") and nxt["route"] != "bill_patient", (answer, nxt["action"])


def test_s1_a_share_past_its_safe_date_goes_again_with_the_proof_of_its_first_send(world, tmp_path):
    """Nobody confirms how some second payers count a claim they get second: the safe date runs from the date of service. Past it, sent again as
    it was, the claim looks late: the step has the proof of its first send go with it (30 Dec 2026: seven such shares, about $120). The payer had
    it in time and never answered, so it stays open as long as any claim no payer answered: a year from the visit and the time to dispute
    (remitwatch.usual_limit, 1 Jan 2027; before, it closed on the later day counted from the first payer's remittance, March 18)."""
    store, lg = world
    reads: list = []
    cid = s1_world(store, lg, tmp_path, reads=reads, answer="contractual")
    run(store, "2026-04-29")
    due = s1_due(store, lg, tmp_path, reads, s1_item(store, cid))
    plain = "Not on file: send it again to Testshare Health Plan now, with the first payer's remittance attached."
    late = ("Not on file: send it again to Testshare Health Plan now, with the first payer's remittance and proof that it was first sent on Mar 23, 2026 "
            "(the clearinghouse acceptance report or EMA's submission date): the filing limit passed on Mar 2, 2027.")
    for day, said in ((due, plain), ("2027-03-02", plain), ("2027-03-03", late), ("2027-03-19", late), ("2027-08-29", late)):
        run(store, day)
        r = s1_item(store, cid)
        assert (r["work_state"], r["state_rule"], r["appeal_deadline"]) == ("work_now", "follow_up_due", "2027-03-02"), (day, brief([r]))
        assert said in drawer(store, r, day)["next_step"]["steps"], (day, drawer(store, r, day)["next_step"]["steps"])
    run(store, "2027-08-30")
    assert s1_item(store, cid)["work_state"] == "expired"


@pytest.mark.parametrize("answer", ["reversed_then_left", "split", "answered_twice", "reversed_only"])
def test_s1_a_bill_whose_standing_answers_put_the_share_on_the_patient_counts_however_they_came(world, tmp_path, answer):
    """The third review of 11 Dec 2026 (L1): each answer the second payer gave to an earlier bill had to carry the whole
    share as the patient's, one by one. So a bill the payer last answered by putting the share on the patient counted as
    not left when a different answer came first (reversed_then_left: the first answer wrote the $20.00 off as
    contractual; ten days later the payer reversed it and answered again, PR $20.00), and so did a bill the payer answered
    in two claims (split: PR $12.00 on the 99213 and PR $8.00 on the 17000, the $20.00 Medicare left). Each such bill
    counts now (left_n 4), and at the follow-up the share is a bill to the patient, as in the judges' case. What counts is
    the payer's last answer to each service. The controls are followed up with the payer: (answered_twice) the first answer
    put the share on the patient, then ten days later another wrote it off with no reversal, and the last answer did not
    leave it; (reversed_only) the payer reversed its answer that put the share on the patient and gave none since, so no
    answer of its stands on the bill (it counted before)."""
    store, lg = world
    reads: list = []
    cid = s1_world(store, lg, tmp_path, reads=reads, answer=answer)
    run(store, "2026-04-29")
    r = s1_item(store, cid)
    h = json.loads(r["evidence"]).get("second_history")
    left_n = 3 if answer in ("answered_twice", "reversed_only") else 4
    assert h and (h["n"], h["paid_cents"], h.get("left_n")) == (4, 0, left_n), h
    assert r["work_state"] == "waiting" and r["follow_up_on"], brief([r])
    due = s1_due(store, lg, tmp_path, reads, r)
    r = s1_item(store, cid)
    nxt = drawer(store, r, due)["next_step"]
    if answer in ("answered_twice", "reversed_only"):
        assert (r["work_state"], r["state_rule"]) == ("work_now", "follow_up_due"), (answer, brief([r]), r["state_basis"])
        assert nxt["action"].startswith("Ask Testshare Health Plan") and nxt["route"] != "bill_patient", nxt["action"]
        return
    assert (r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("work_now", "second_pays_nothing", 2000), brief([r])
    assert nxt["route"] == "bill_patient" and nxt["action"].startswith("Bill the patient $20.00"), nxt["action"]
    assert nxt["expected_cents"] == r["shortfall_cents"] == 2000, (nxt["expected_cents"], nxt["expected_basis"])


def test_a_second_payer_of_a_group_of_many_insurers_is_named_by_its_own_name(world, tmp_path):
    """The review of 11 Dec 2026 (F7): the list's words named the second payer by its group, so for a group of many insurers
    they said "leaving $18.00 for Medicare Supplement carriers". The list names it as the drawer does, by EMA's own name
    for it (Testgap Supplement), never the group alone."""
    store, lg = world
    cid = w1_world(store, lg, tmp_path, n=68, svc=SVC_W1, second=GAP_EMA)
    today = (SVC_W1 + dt.timedelta(days=18)).isoformat()
    run(store, today)
    got = snb(store, cid)
    assert [(r["work_state"], r["state_rule"]) for r in got] == [("waiting", "second_bill_wait")] * 2, brief(got)
    b = got[0]["state_basis"]
    assert "for Testgap Supplement" in b and "for Medicare Supplement carriers" not in b, b
    assert "check that Testgap Supplement (one of the Medicare Supplement carriers) was billed" in \
        drawer(store, got[0], today)["next_step"]["action"]
