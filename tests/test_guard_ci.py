"""
Each dollar listed once (unit CI of the already-worked guard; the review of 1,200 Work now items, 1 and 2 Dec 2026).

  K10  A takeback that is part of a correction. The payer paid the claim, paid its corrected claim (or reprocessed it under
       another code), and took the first payment back. Every processing of the service day is netted before a takeback is
       work: a day that still nets the payer's newest full payment had a duplicate taken back (done, the netting as proof).
       Where the 835s on file net short, EMA's postings (the takebacks posted, the newest payment held, nothing open) are
       the proof, and the difference is named on the item.
  C12  A second payer's share taken back after the first payer's final answer left nothing on the patient: correct.

Controls: a takeback that leaves the day short of the newest payment stays listed (835s and EMA agree), and EMA holding
less than the newest payment keeps it listed. Every patient, claim, payer and amount is invented (tests/ema_fixtures.py and
the builders of tests/test_guard_unposted_claims.py); each test runs on the server's file store and on the compact
in-memory image the serverless site builds.
"""
from __future__ import annotations

import datetime as dt
import json

from tests import ema_fixtures as F
from tests.test_guard_unposted_claims import _env, charge, kind, later, ln, load, pairs, pay, remit, run, world  # noqa: F401

D = dt.date
P = F.PAYERS
LISTED = ("work_now",)


def items(store, signal=None, where="1=1"):
    store.conn.row_factory = None
    cols = [r[1] for r in store.conn.execute("PRAGMA table_info(findings)")]
    rows = [dict(zip(cols, r)) for r in store.conn.execute(f"SELECT * FROM findings WHERE COALESCE(stale, 0) = 0 AND {where}")]
    return [r for r in rows if signal is None or r["signal"] == signal]


def listed(store, signal=None, today="2026-12-31"):
    """What the billers are shown as work: Work now, or Waiting past its day."""
    return [r for r in items(store, signal) if r["status"] in ("open", "in_progress", "appealed")
            and (r["work_state"] == "work_now" or (r["work_state"] == "waiting" and (r["follow_up_on"] or "9999") <= today))]


def brief(rows):
    return [(r["signal"], r["procedure_code"], r["shortfall_cents"], r["work_state"], r["state_rule"]) for r in rows]


# --------------------------------------------------------------------------------------- K10: the corrected claim
def first_and_corrected(store, cid, svc):
    """The original claim paid $888.48 (14040 and 17311; 99213 denied for information), and its corrected claim (frequency
    7, the payer's new claim number) paid $1,000.34 for the same three lines."""
    remit(store, trace="880000101", paid_on=(svc + dt.timedelta(days=11)).isoformat(), claims=[{"pcn": cid, "icn": "PC100", "lines": [
        ln("17311", 605.25, 281.75, [("CO", "45", 317.75), ("CO", "253", 5.75)], svc=svc.isoformat()),
        ln("99213", 83.30, 0, [("CO", "16", 83.30)], svc=svc.isoformat()),
        ln("14040", 688.54, 606.73, [("PR", "3", 35.00), ("CO", "253", 12.38), ("CO", "45", 34.43)], svc=svc.isoformat())]}])
    remit(store, trace="880000102", paid_on=(svc + dt.timedelta(days=57)).isoformat(), claims=[{"pcn": cid, "icn": "PC200", "freq": "7", "lines": [
        ln("17311", 605.25, 281.75, [("CO", "45", 317.75), ("CO", "253", 5.75)], svc=svc.isoformat()),
        ln("99213", 83.30, 77.56, [("CO", "45", 4.16), ("CO", "253", 1.58)], svc=svc.isoformat()),
        ln("14040", 688.54, 641.03, [("CO", "253", 13.08), ("CO", "45", 34.43)], svc=svc.isoformat())]}])


def recoup(store, trace, day, ref, dollars):
    """A recoupment (PLB WO) on a check that pays another patient's claim."""
    remit(store, trace=trace, paid_on=day.isoformat(), plb=[("WO", ref, dollars)],
          claims=[{"pcn": F.claim_id(9), "last": "OTHERPATIENT", "lines": [ln("99212", 90, 50, [("CO", "45", 40)], svc=day.isoformat())]}])


def test_k10_the_first_payment_taken_back_after_the_corrected_claim_paid_is_no_work(world):
    """The cluster's test: the payer withheld the original's $888.48 naming the claim after the corrected claim paid
    $1,000.34. The day still nets the newest full payment: no item to work (it was 'Overpayment recovery of $888.48')."""
    store, _lg = world
    svc, cid = D(2026, 1, 5), F.claim_id(1)
    first_and_corrected(store, cid, svc)
    recoup(store, "880000103", svc + dt.timedelta(days=69), f"PC100 {cid}", 888.48)
    run(store, today="2026-09-01")
    assert listed(store, "TAKEBACK") == [], brief(items(store, "TAKEBACK"))
    done = items(store, "TAKEBACK")
    assert done and all((r["work_state"], r["state_rule"]) == ("done", "takeback_netted") for r in done), brief(done)
    ev = json.loads(done[0]["evidence"])["netted"]
    assert (ev["kind"], ev["net_cents"], ev["full_cents"], ev["processings"]) == ("835", 100034, 100034, 2), ev
    assert "duplicate" in done[0]["state_basis"], done[0]["state_basis"]


def test_k10_control_both_payments_taken_back_stays_listed(world):
    """Control: the payer took back both payments ($1,888.82). Nothing of the day stands: the takeback is work."""
    store, _lg = world
    svc, cid = D(2026, 1, 5), F.claim_id(1)
    first_and_corrected(store, cid, svc)
    recoup(store, "880000103", svc + dt.timedelta(days=69), f"PC100 {cid}", 1888.82)
    run(store, today="2026-09-01")
    got = listed(store, "TAKEBACK")
    # every payment of 14040 and 17311 is listed (99213's is named on its own denial item of the original claim)
    assert sorted(r["procedure_code"] for r in got) == ["14040", "14040", "17311", "17311"], brief(items(store, "TAKEBACK"))
    assert sum(r["shortfall_cents"] for r in got) == 181126, brief(got)
    assert not any(r["state_rule"] == "takeback_netted" for r in items(store, "TAKEBACK"))


def test_k10_a_reversal_whose_replacement_paid_another_code_is_no_work_on_a_leap_day(world):
    """The payer reversed the claim and paid it again the same day, recoding the repair: 14301 ($957.80) became 14021
    ($1,032.60). The reversal of 14301 is part of that replacement. The visit is on a leap day."""
    store, _lg = world
    svc, cid = D(2028, 2, 29), F.claim_id(2)
    s = svc.isoformat()
    remit(store, trace="880000201", paid_on="2028-03-22", claims=[{"pcn": cid, "icn": "PC300", "lines": [
        ln("99213", 108.64, 36.30, [("CO", "45", 72.34)], svc=s), ln("14301", 1404.43, 957.80, [("CO", "45", 446.63)], svc=s)]}])
    remit(store, trace="880000202", paid_on="2028-09-26", claims=[
        {"pcn": cid, "icn": "PC300", "status": "22", "lines": [
            ln("99213", -108.64, -36.30, [("CO", "45", -72.34)], svc=s), ln("14301", -1404.43, -957.80, [("CO", "45", -446.63)], svc=s)]},
        {"pcn": cid, "icn": "PC300", "lines": [
            ln("99213", 108.64, 36.30, [("CO", "45", 72.34)], svc=s), ln("14021", 1151.94, 1032.60, [("CO", "45", 119.34)], svc=s)]}])
    run(store, today="2028-12-01")
    assert listed(store, "TAKEBACK") == [], brief(items(store, "TAKEBACK"))
    got = [r for r in items(store, "TAKEBACK") if r["procedure_code"] == "14301"]
    assert [(r["work_state"], r["state_rule"]) for r in got] == [("done", "takeback_netted")], brief(got)


def test_k10_ema_holding_the_newest_payment_after_posting_the_takebacks_proves_it_at_a_year_end(world, tmp_path):
    """The 835s on file net short ($888.48 and $923.48 withheld from $1,888.82), but EMA posted both takebacks and holds
    the corrected claim's $1,000.34 with nothing open (a person reposted the second recoupment, which no 835 on file
    explains). EMA's books prove the day paid once; the $923.48 between them is named on the item. The recoupments come
    across a year end."""
    store, lg = world
    svc, cid = D(2025, 10, 20), F.claim_id(1)
    first_and_corrected(store, cid, svc)
    recoup(store, "880000103", D(2025, 12, 31), f"PC100 {cid}", 888.48)
    recoup(store, "880000104", D(2026, 1, 2), f"PC200 {cid}", 923.48)
    link = F.link_no(1)
    rows = [charge(link, "14040", 688.54, svc=svc, contractual=47.51), charge(link, "17311", 605.25, svc=svc, contractual=323.50),
            charge(link, "99213", 83.30, svc=svc, contractual=5.74)]
    rows += [pay(link, "880000101", 606.73, "14040", svc=svc, posted=D(2025, 11, 3)), pay(link, "880000101", 281.75, "17311", svc=svc, posted=D(2025, 11, 3)),
             pay(link, "880000102", 641.03, "14040", svc=svc, posted=D(2025, 12, 18)), pay(link, "880000102", 281.75, "17311", svc=svc, posted=D(2025, 12, 18)),
             pay(link, "880000102", 77.56, "99213", svc=svc, posted=D(2025, 12, 18)),
             pay(link, "880000103", -606.73, "14040", svc=svc, posted=D(2026, 1, 4)), pay(link, "880000103", -281.75, "17311", svc=svc, posted=D(2026, 1, 4)),
             pay(link, "880000104", -641.73, "14040", svc=svc, posted=D(2026, 1, 5)), pay(link, "880000104", -281.75, "17311", svc=svc, posted=D(2026, 1, 5)),
             pay(link, "880000104", 641.73, "14040", svc=svc, posted=D(2026, 2, 9)), pay(link, "880000104", 281.75, "17311", svc=svc, posted=D(2026, 2, 9)),
             later(posted=D(2026, 2, 20))]
    load(store, lg, tmp_path, rows, [F.ar_row(claim=cid, link=link, svc=svc, current=0, aging=D(2026, 2, 15))])
    run(store, today="2026-03-01")
    assert listed(store, "TAKEBACK") == [], brief(items(store, "TAKEBACK"))
    done = items(store, "TAKEBACK")
    assert done and all(r["state_rule"] == "takeback_netted" for r in done), brief(done)
    n = json.loads(done[0]["evidence"])["netted"]
    assert (n["kind"], n["ema_cents"], n["full_cents"], n["net_cents"], n["gap_cents"]) == ("ema", 100034, 100034, 7686, 92348), n
    assert "$923.48" in done[0]["state_basis"] and "no 835 on file" in done[0]["state_basis"], done[0]["state_basis"]


def test_k10_ema_holding_less_than_the_newest_payment_keeps_the_takeback_listed(world, tmp_path):
    """Control: EMA posted both takebacks and nothing since: it holds $76.86 of the $1,000.34. The takeback is work."""
    store, lg = world
    svc, cid = D(2025, 10, 20), F.claim_id(1)
    first_and_corrected(store, cid, svc)
    recoup(store, "880000103", D(2025, 12, 31), f"PC100 {cid}", 888.48)
    recoup(store, "880000104", D(2026, 1, 2), f"PC200 {cid}", 923.48)
    link = F.link_no(1)
    rows = [charge(link, "14040", 688.54, svc=svc, contractual=47.51), charge(link, "17311", 605.25, svc=svc, contractual=323.50),
            charge(link, "99213", 83.30, svc=svc, contractual=5.74)]
    rows += [pay(link, "880000101", 606.73, "14040", svc=svc, posted=D(2025, 11, 3)), pay(link, "880000101", 281.75, "17311", svc=svc, posted=D(2025, 11, 3)),
             pay(link, "880000102", 641.03, "14040", svc=svc, posted=D(2025, 12, 18)), pay(link, "880000102", 281.75, "17311", svc=svc, posted=D(2025, 12, 18)),
             pay(link, "880000102", 77.56, "99213", svc=svc, posted=D(2025, 12, 18)),
             pay(link, "880000103", -606.73, "14040", svc=svc, posted=D(2026, 1, 4)), pay(link, "880000103", -281.75, "17311", svc=svc, posted=D(2026, 1, 4)),
             pay(link, "880000104", -641.73, "14040", svc=svc, posted=D(2026, 1, 5)), pay(link, "880000104", -281.75, "17311", svc=svc, posted=D(2026, 1, 5)),
             later(posted=D(2026, 2, 20))]
    load(store, lg, tmp_path, rows, [F.ar_row(claim=cid, link=link, svc=svc, current=923.48, aging=D(2026, 2, 15))])
    run(store, today="2026-03-01")
    got = listed(store, "TAKEBACK")
    assert got and not any(r["state_rule"] == "takeback_netted" for r in items(store, "TAKEBACK")), brief(items(store, "TAKEBACK"))


# ------------------------------------------------------------------------- C12: a second payer's share taken back
def test_c12_a_second_payers_share_taken_back_after_the_first_payer_left_nothing_on_the_patient_is_correct(world):
    """The first payer's final answer of 17312 is CO-150 with nothing on the patient. The second payer paid $152.48 as
    second payer anyway and reversed it the next day: it owed no share, so the takeback is correct, never work."""
    store, _lg = world
    svc, cid = D(2026, 2, 3), F.claim_id(3)
    s = svc.isoformat()
    remit(store, trace="880000301", paid_on="2026-03-01", payer="STATE MEDICAID TEST", claims=[{"pcn": cid, "icn": "MC1", "lines": [
        ln("17312", 771.46, 0, [("CO", "150", 771.46)], svc=s)]}])
    remit(store, trace="880000302", paid_on="2026-04-10", claims=[{"pcn": cid, "icn": "SC1", "status": "2", "lines": [
        ln("17312", 771.46, 152.48, [("OA", "23", 618.98)], svc=s)]}])
    remit(store, trace="880000303", paid_on="2026-04-11", claims=[{"pcn": cid, "icn": "SC1", "status": "22", "lines": [
        ln("17312", -771.46, -152.48, [("OA", "23", -618.98)], svc=s)]}])
    run(store, today="2026-06-01")
    got = items(store, "TAKEBACK")
    assert listed(store, "TAKEBACK") == [], brief(got)
    assert [(r["work_state"], r["state_rule"]) for r in got] == [("done", "second_share_taken_back_correctly")], brief(got)
    assert "CO-150" in got[0]["state_basis"] and "nothing on the patient" in got[0]["state_basis"], got[0]["state_basis"]


def test_c12_control_a_share_the_first_payer_left_on_the_patient_stays_work(world):
    """Control: the first payer left $154.29 on the patient (PR-2). The second payer's takeback of its share is work (bill
    the patient, or dispute it)."""
    store, _lg = world
    svc, cid = D(2026, 2, 3), F.claim_id(3)
    s = svc.isoformat()
    remit(store, trace="880000301", paid_on="2026-03-01", payer="STATE MEDICAID TEST", claims=[{"pcn": cid, "icn": "MC1", "lines": [
        ln("17312", 771.46, 617.17, [("PR", "2", 154.29)], svc=s)]}])
    remit(store, trace="880000302", paid_on="2026-04-10", claims=[{"pcn": cid, "icn": "SC1", "status": "2", "lines": [
        ln("17312", 771.46, 154.29, [("OA", "23", 617.17)], svc=s)]}])
    remit(store, trace="880000303", paid_on="2026-04-11", claims=[{"pcn": cid, "icn": "SC1", "status": "22", "lines": [
        ln("17312", -771.46, -154.29, [("OA", "23", -617.17)], svc=s)]}])
    run(store, today="2026-06-01")
    got = listed(store, "TAKEBACK")
    assert len(got) == 1 and got[0]["state_rule"] != "second_share_taken_back_correctly", brief(items(store, "TAKEBACK"))
