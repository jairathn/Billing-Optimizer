"""
Each dollar listed once (unit CI of the already-worked guard; the review of 1,200 Work now items, 1 and 2 Dec 2026).

  K10  A takeback that is part of a correction. The payer paid the claim, paid its corrected claim (or reprocessed it under
       another code), and took the first payment back. Every processing of the service day is netted before a takeback is
       work: a day that still nets the payer's newest full payment had a duplicate taken back (done, the netting as proof).
       Where the 835s on file net short, EMA's postings (the takebacks posted, the newest payment held, nothing open) are
       the proof, and the difference is named on the item.
  C12  A second payer's share taken back after the first payer's final answer left nothing on the patient: correct. A
       service paid whole on one bill and again in its parts on two others, the parts taken back: netted across the bills.
  C10, F, Q  One piece of work, one item: a claim nobody answered under the denial carrying its money (even a decided
       one), an item under the credit balance of its line, two answers to one unit of an EMA line under the newest.
  C03  A credit balance sized from the payers' 835s: a credit only EMA's postings made is a posting to fix (nobody is
       owed); a payer that paid twice owes back one payment; insurer money in EMA with no 835 keeps today's sizing.

Controls: a takeback that leaves the day short of the newest payment stays listed (835s and EMA agree), and EMA holding
less than the newest payment keeps it listed. Every patient, claim, payer and amount is invented (tests/ema_fixtures.py and
the builders of tests/test_guard_unposted_claims.py); each test runs on the server's file store and on the compact
in-memory image the serverless site builds.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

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
    $1,000.34. It took the original's two payments, 17311's and 14040's, each to the cent. Both services still hold the corrected
    claim's payment, so nothing is listed of it (it was 'Overpayment recovery of $888.48'), and the run counts it by its name."""
    store, _lg = world
    svc, cid = D(2026, 1, 5), F.claim_id(1)
    first_and_corrected(store, cid, svc)
    recoup(store, "880000103", svc + dt.timedelta(days=69), f"PC100 {cid}", 888.48)
    det = run(store, today="2026-09-01")
    assert items(store, "TAKEBACK") == [], brief(items(store, "TAKEBACK"))
    assert sorted((p["procedure_code"], cents, str(p["payment_date"])) for p, _d, cents, _e in det.plb_took) == [
        ("14040", 60673, "2026-01-16"), ("17311", 28175, "2026-01-16")]
    assert (det.ema_counts["takeback_on_its_services"], det.ema_counts["takeback_on_its_services_cents"]) == (1, 88848), det.ema_counts


def test_k10_a_part_of_the_first_payment_taken_back_after_the_corrected_claim_paid_is_no_work(world):
    """The same recoupment at $850.00, which is no payment of the claim: it keeps a listing of its own. The services it took from (the
    original's 17311 and 14040, netted per service, never the day) still net more than the corrected claim's payments of
    them, $922.78: done, with the netting as its proof."""
    store, _lg = world
    svc, cid = D(2026, 1, 5), F.claim_id(1)
    first_and_corrected(store, cid, svc)
    recoup(store, "880000103", svc + dt.timedelta(days=69), f"PC100 {cid}", 850.00)
    run(store, today="2026-09-01")
    assert listed(store, "TAKEBACK") == [], brief(items(store, "TAKEBACK"))
    done = items(store, "TAKEBACK")
    assert done and all((r["work_state"], r["state_rule"]) == ("done", "takeback_netted") for r in done), brief(done)
    ev = json.loads(done[0]["evidence"])["netted"]
    assert (ev["kind"], ev["net_cents"], ev["full_cents"], ev["processings"]) == ("835", 96126, 92278, 2), ev
    assert ev["codes"] == ["14040", "17311"] and ev["services"] == 2, ev
    assert "duplicate" in done[0]["state_basis"], done[0]["state_basis"]
    from remitwatch import story
    store.conn.row_factory = None
    v = story.explain(store.conn, done[0]["finding_id"], today="2026-09-01")["verdict"]
    assert "returned a duplicate payment" in v["sentence"], v["sentence"]


def test_k10_control_both_payments_taken_back_stays_listed(world):
    """Control: the payer took back both payments ($1,888.82). Nothing of the day stands: the takeback is work. The practice is
    owed each service once, so each has one item, its newest payment's, with the first payment named on it (the review of
    release 3; it was two items a service, $1,811.26 for services worth $922.78)."""
    store, _lg = world
    svc, cid = D(2026, 1, 5), F.claim_id(1)
    first_and_corrected(store, cid, svc)
    recoup(store, "880000103", svc + dt.timedelta(days=69), f"PC100 {cid}", 1888.82)
    run(store, today="2026-09-01")
    got = listed(store, "TAKEBACK")
    # 14040 and 17311 are listed (99213's payment is named on its own denial item of the original claim)
    assert sorted(r["procedure_code"] for r in got) == ["14040", "17311"], brief(items(store, "TAKEBACK"))
    assert sum(r["shortfall_cents"] for r in got) == 92278, brief(got)
    assert sorted(b["cents"] for r in got for b in json.loads(r["evidence"])["taken_back"]["before"]) == [28175, 60673], brief(got)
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


@pytest.mark.parametrize("under,settled", [("HAND-1", True), ("880000104", False)], ids=["on a check of its own", "under the recoupment's own check"])
def test_k10_ema_holding_the_newest_payment_after_posting_the_takebacks_proves_it_at_a_year_end(world, tmp_path, under, settled):
    """The 835s on file net short ($888.48 and $923.48 withheld from $1,888.82), but EMA posted both takebacks and holds
    the corrected claim's $1,000.34 with nothing open: the money came again on a check no 835 on file shows. EMA's books prove
    each service paid once; the $923.48 between them is named on the item. Each recoupment nets the services of the answer
    it names: PC100's 17311 and 14040, each with an item of its own (it took both payments to the cent), PC200's three lines.
    The recoupments come across a year end.
    Posted again under the recoupment's own check, it is no money: that remittance is on file and withheld it, so a person
    took the takeback's posting off. The payer has the $923.48 and EMA shows the visit paid: work (the read of 29 Dec 2026: a
    surgery visit paid three times and taken back three times, about $890 short, closed as settled on such a posting)."""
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
             pay(link, under, 641.73, "14040", svc=svc, posted=D(2026, 2, 9)), pay(link, under, 281.75, "17311", svc=svc, posted=D(2026, 2, 9)),
             later(posted=D(2026, 2, 20))]
    load(store, lg, tmp_path, rows, [F.ar_row(claim=cid, link=link, svc=svc, current=0, aging=D(2026, 2, 15))])
    run(store, today="2026-03-01")
    if not settled:
        got = listed(store, "TAKEBACK")
        assert got and not any(r["state_rule"] == "takeback_netted" for r in items(store, "TAKEBACK")), brief(items(store, "TAKEBACK"))
        return
    assert listed(store, "TAKEBACK") == [], brief(items(store, "TAKEBACK"))
    done = items(store, "TAKEBACK")
    assert done and all(r["state_rule"] == "takeback_netted" for r in done), brief(done)
    by_ref = {(json.loads(r["evidence"])["reference"].split()[0], r["procedure_code"]): r for r in done}
    assert {k: r["shortfall_cents"] for k, r in by_ref.items()} == {("PC100", "14040"): 60673, ("PC100", "17311"): 28175, ("PC200", None): 92348}, brief(done)
    n = json.loads(by_ref["PC200", None]["evidence"])["netted"]
    assert (n["kind"], n["ema_cents"], n["full_cents"], n["net_cents"], n["gap_cents"]) == ("ema", 100034, 100034, 7686, 92348), n
    assert "$923.48" in by_ref["PC200", None]["state_basis"] and "no 835 on file" in by_ref["PC200", None]["state_basis"], by_ref["PC200", None]["state_basis"]
    for code, cents in (("14040", 64103), ("17311", 28175)):
        n = json.loads(by_ref["PC100", code]["evidence"])["netted"]
        assert (n["kind"], n["ema_cents"], n["full_cents"], n["codes"]) == ("ema", cents, cents, [code]), n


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


@pytest.mark.parametrize("posted", [False, True], ids=["nobody posted it", "posted, and the money posted again"])
def test_k10_a_payment_withheld_on_its_own_remittance_is_work_until_ema_posts_the_withholding(world, tmp_path, posted):
    """Medicare paid a visit $60.00, took it back and refused it, then took the refusal back, paid the visit again $60.25 and
    withheld the same $60.25 on that very remittance (a PLB J1: the check was $0). EMA posted the payment and not what was withheld, so its books show the visit
    paid with nothing open, and the item was done: "EMA posted the takebacks". The payer has the money: it is work, a call that asks for
    the payment it approved (returned.NOT_PAID; "dispute the takeback" until 28 Dec 2026). Once EMA
    has posted the withholding, and a person posted the money again, EMA's books are the proof they were."""
    store, lg = world
    svc, cid, link = D(2026, 1, 6), F.claim_id(12), F.link_no(12)
    s = svc.isoformat()
    remit(store, trace=F.check_no(1201), paid_on="2026-01-20", claims=[{"pcn": cid, "icn": "PC950", "lines": [ln("99213", 95, 60.00, [("CO", "45", 35)], svc=s)]}])
    remit(store, trace=F.check_no(1202), paid_on="2026-03-02", claims=[
        {"pcn": cid, "icn": "PC951", "status": "22", "lines": [ln("99213", -95, -60.00, [("CO", "45", -35)], svc=s)]},
        {"pcn": cid, "icn": "PC951", "lines": [ln("99213", 95, 0, [("CO", "97", 95)], svc=s)]}])
    remit(store, trace=F.check_no(1203), paid_on="2026-04-20", plb=[("J1", cid, 60.25)], claims=[
        {"pcn": cid, "icn": "PC952", "status": "22", "lines": [ln("99213", -95, 0, [("CO", "97", -95)], svc=s)]},
        {"pcn": cid, "icn": "PC952", "lines": [ln("99213", 95, 60.25, [("CO", "45", 34.75)], svc=s)]}])
    rows = [charge(link, "99213", 95, svc=svc, contractual=34.75), pay(link, F.check_no(1201), 60.00, "99213", svc=svc, posted=D(2026, 1, 22)),
            pay(link, F.check_no(1202), -60.00, "99213", svc=svc, posted=D(2026, 3, 4)), pay(link, F.check_no(1203), 60.25, "99213", svc=svc, posted=D(2026, 4, 21))]
    if posted:
        rows += [pay(link, F.check_no(1203), -60.25, "99213", svc=svc, posted=D(2026, 4, 28)), pay(link, "HAND-7", 60.25, "99213", svc=svc, posted=D(2026, 5, 4))]
    load(store, lg, tmp_path, rows + [later(posted=D(2026, 5, 20))], [F.ar_row(claim=cid, link=link, svc=svc, current=0, aging=D(2026, 5, 15))])
    run(store, today="2026-06-01")
    got = [(r["shortfall_cents"], r["work_state"], r["state_rule"]) for r in items(store, "TAKEBACK")]
    if posted:
        assert got == [(6025, "done", "takeback_netted")], brief(items(store, "TAKEBACK"))
    else:
        assert got == [(6025, "work_now", "approved_not_paid")], brief(items(store, "TAKEBACK"))


@pytest.mark.parametrize("posted", [False, True], ids=["nobody posted the recoupment", "posted"])
def test_k10_a_reversal_ema_posted_with_its_repayment_as_one_amount_is_posted(world, tmp_path, posted):
    """The payer reversed a visit's $60.00 and paid $62.00 in its place on one remittance, which EMA posted as one amount ($2.00).
    It took the $62.00 back later and paid it again on a check EMA alone shows. Of the two takebacks the reversal needs no posting
    of its own; the recoupment does: posted, EMA's books show the visit paid and settled; not posted, they hold money twice."""
    store, lg = world
    svc, cid, link = D(2026, 1, 6), F.claim_id(12), F.link_no(12)
    s = svc.isoformat()
    remit(store, trace=F.check_no(1211), paid_on="2026-01-20", claims=[{"pcn": cid, "icn": "PC960", "lines": [ln("99213", 95, 60.00, [("CO", "45", 35)], svc=s)]}])
    remit(store, trace=F.check_no(1212), paid_on="2026-03-02", claims=[
        {"pcn": cid, "icn": "PC961", "status": "22", "lines": [ln("99213", -95, -60.00, [("CO", "45", -35)], svc=s)]},
        {"pcn": cid, "icn": "PC961", "lines": [ln("99213", 95, 62.00, [("CO", "45", 33)], svc=s)]}])
    recoup(store, F.check_no(1213), D(2026, 4, 20), cid, 62.00)
    rows = [charge(link, "99213", 95, svc=svc, contractual=33), pay(link, F.check_no(1211), 60.00, "99213", svc=svc, posted=D(2026, 1, 22)),
            pay(link, F.check_no(1212), 2.00, "99213", svc=svc, posted=D(2026, 3, 4)), pay(link, "HAND-8", 62.00, "99213", svc=svc, posted=D(2026, 5, 4))]
    if posted:
        rows.append(pay(link, F.check_no(1213), -62.00, "99213", svc=svc, posted=D(2026, 4, 22)))
    load(store, lg, tmp_path, rows + [later(posted=D(2026, 5, 20))], [F.ar_row(claim=cid, link=link, svc=svc, current=0, aging=D(2026, 5, 15))])
    run(store, today="2026-06-01")
    got = [("netted" in json.loads(r["evidence"]), r["shortfall_cents"]) for r in items(store, "TAKEBACK")]
    assert got == [(posted, 6200)], brief(items(store, "TAKEBACK"))


# Whether EMA's books miss a takeback is read as sums, remittance by remittance (once._not_taken_back), never by counting the takebacks EMA
# shows: it shows none where it posted a payment and its takeback as one amount or a person left both out, and one posted under another number
# is a takeback too (the readers of 23 Dec 2026: settled money came back as work, and a recoupment nobody posted read as settled).
# {case: (remittances: (check, day, [(claim status, what it paid)], what a PLB took and why), EMA's postings: (check, dollars, day, the payer
# where it is another), settled)}
REFUSED = [(1, "2026-01-20", [("1", 60)], None), (2, "2026-03-02", [("22", -60), ("1", 0)], None), (3, "2026-04-20", [("22", 0), ("1", 60)], ("J1", 60))]
REFUSED_BOOKS = [(1, 60, D(2026, 1, 22)), (2, -60, D(2026, 3, 4)), ("PAPER-7", 60, D(2026, 4, 10))]        # (paid on paper too: no 835 on file)
CORRECTED = [(1, "2026-01-20", [("1", 60)], None), (2, "2026-03-02", [("1", 62)], ("WO", 60)), (3, "2026-04-20", [], ("WO", 62))]
CORRECTED_BOOKS = [(1, 60, D(2026, 1, 22)), (2, 62, D(2026, 3, 4)), ("PAPER-7", 62, D(2026, 3, 25)), (3, -62, D(2026, 4, 22))]
LEFT_OUT = [(1, "2026-01-20", [("1", 60)], None), (2, "2026-01-27", [("22", -60)], None), (3, "2026-03-02", [("1", 62)], None), (4, "2026-04-20", [], ("WO", 62))]
LEFT_OUT_BOOKS = [(3, 62, D(2026, 3, 4)), ("PAPER-7", 62, D(2026, 3, 25)), (4, -62, D(2026, 4, 22))]
AGAIN_THAT_DAY = [(1, "2026-01-20", [("1", 60)], None), (2, "2026-03-02", [("22", -60), ("1", 60)], None), (4, "2026-04-20", [], ("WO", 60))]
POSTED_AS_SUMS = {
    "a withheld payment, both halves posted, on two days": (REFUSED, REFUSED_BOOKS + [(3, 60, D(2026, 4, 21)), (3, -60, D(2026, 4, 28))], True),
    "a withheld payment, both halves posted as one amount": (REFUSED, REFUSED_BOOKS + [(3, 60, D(2026, 4, 21)), (3, -60, D(2026, 4, 21))], True),
    "a withheld payment, neither half posted": (REFUSED, REFUSED_BOOKS, True),
    "a withheld payment, the withholding posted under another number": (REFUSED, REFUSED_BOOKS + [(3, 60, D(2026, 4, 21)), ("HAND-9", -60, D(2026, 4, 28))], True),
    "a corrected payment and the recoupment of the first beside it, on two days": (CORRECTED, CORRECTED_BOOKS + [(2, -60, D(2026, 3, 5))], True),
    "a corrected payment and the recoupment of the first beside it, as one amount": (CORRECTED, CORRECTED_BOOKS + [(2, -60, D(2026, 3, 4))], True),
    "a payment and its reversal, both posted": (LEFT_OUT, LEFT_OUT_BOOKS + [(1, 60, D(2026, 1, 22)), (2, -60, D(2026, 1, 29))], True),
    "a payment and its reversal, both left out": (LEFT_OUT, LEFT_OUT_BOOKS, True),
    "a recoupment nobody posted, beside a reversal paid again that day": (
        AGAIN_THAT_DAY, [(1, 60, D(2026, 1, 22)), (2, -60, D(2026, 3, 4)), (2, 60, D(2026, 3, 5))], False),
    "the same, the reversal and the payment on two remittances of one day": (
        [AGAIN_THAT_DAY[0], (2, "2026-03-02", [("22", -60)], None), (3, "2026-03-02", [("1", 60)], None), AGAIN_THAT_DAY[2]],
        [(1, 60, D(2026, 1, 22)), (2, -60, D(2026, 3, 4)), (3, 60, D(2026, 3, 4))], False),
    "the same, a second insurer's payment and takeback posted on the line": (
        AGAIN_THAT_DAY, [(1, 60, D(2026, 1, 22)), (2, -60, D(2026, 3, 4)), (2, 60, D(2026, 3, 5)), ("SECOND-1", 60, D(2026, 4, 1), "commercial"),
                         ("SECOND-2", -60, D(2026, 4, 22), "commercial")], False),
    "a withholding nobody posted, beside a posting moved to its right check": (
        REFUSED, REFUSED_BOOKS[:2] + [("WRONG-1", 60, D(2026, 4, 21)), ("WRONG-1", -60, D(2026, 4, 23)), (3, 60, D(2026, 4, 23))], False),
}


@pytest.mark.parametrize("case", POSTED_AS_SUMS)
def test_k10_a_takeback_is_missing_from_emas_books_only_where_their_sums_say_so(world, tmp_path, case):
    store, lg = world
    sends, books, settled = POSTED_AS_SUMS[case]
    svc, cid, link = D(2026, 1, 6), F.claim_id(12), F.link_no(12)
    check = lambda n: F.check_no(1220 + n) if isinstance(n, int) else n      # noqa: E731
    for n, day, answers, plb in sends:
        claims = [{"pcn": cid, "icn": f"PC97{n}", "status": st, "lines": [
            ln("99213", -100 if st == "22" else 100, paid, [("CO", "45", (-40 if st == "22" else 40))] if paid else [("CO", "97", -100 if st == "22" else 100)],
               svc=svc.isoformat())]} for st, paid in answers]
        # (a recoupment's remittance pays another patient)
        claims = claims or [{"pcn": F.claim_id(9), "last": "OTHERPATIENT", "lines": [ln("99212", 90, 50, [("CO", "45", 40)], svc=day)]}]
        remit(store, trace=check(n), paid_on=day, claims=claims, plb=[(plb[0], cid, plb[1])] if plb else ())
    rows = [charge(link, "99213", 100, svc=svc, contractual=40), later(posted=D(2026, 5, 20))]
    rows += [pay(link, check(n), dollars, "99213", svc=svc, posted=on, payer=F.PAYERS[(by or ["bcbs"])[0]]) for n, dollars, on, *by in books]
    load(store, lg, tmp_path, rows, [F.ar_row(claim=cid, link=link, svc=svc, current=0, aging=D(2026, 5, 15))])
    run(store, today="2026-06-01")
    got = items(store, "TAKEBACK")
    # (approved again with the new payment withheld beside it: a call for that payment, not a takeback to dispute)
    work = ("work_now", "approved_not_paid" if sends is REFUSED else "fees")
    assert got and {(r["work_state"], r["state_rule"]) for r in got} == {("done", "takeback_netted") if settled else work}, brief(got)


def test_k10_a_code_paid_again_as_a_lower_one_whose_payment_was_recouped_is_listed_once(world, tmp_path):
    """The payer reversed 14301's $900 and paid the service as 14021, $800, on one remittance, which EMA posted on the two lines. It took the
    $800 back since, and nobody posted that. The $800 is on an item of its own; the $900 the payer replaced is settled, never asked for too."""
    store, lg = world
    svc, cid, link = D(2026, 1, 6), F.claim_id(12), F.link_no(12)
    s = svc.isoformat()
    remit(store, trace=F.check_no(1231), paid_on="2026-01-20", claims=[{"pcn": cid, "icn": "PC981", "lines": [ln("14301", 1400, 900, [("CO", "45", 500)], svc=s)]}])
    remit(store, trace=F.check_no(1232), paid_on="2026-03-02", claims=[
        {"pcn": cid, "icn": "PC981", "status": "22", "lines": [ln("14301", -1400, -900, [("CO", "45", -500)], svc=s)]},
        {"pcn": cid, "icn": "PC981", "lines": [ln("14021", 1150, 800, [("CO", "45", 350)], svc=s)]}])
    recoup(store, F.check_no(1234), D(2026, 4, 20), cid, 800)
    rows = [charge(link, "14021", 1150, svc=svc, contractual=350), charge(link, "14301", 0.01, svc=svc, contractual=0.01), later(posted=D(2026, 5, 20)),
            pay(link, F.check_no(1231), 900, "14301", svc=svc, posted=D(2026, 1, 22)), pay(link, F.check_no(1232), -900, "14301", svc=svc, posted=D(2026, 3, 4)),
            pay(link, F.check_no(1232), 800, "14021", svc=svc, posted=D(2026, 3, 4))]
    load(store, lg, tmp_path, rows, [F.ar_row(claim=cid, link=link, svc=svc, current=0, aging=D(2026, 5, 15))])
    run(store, today="2026-06-01")
    got = items(store, "TAKEBACK")
    assert [(r["procedure_code"], r["shortfall_cents"]) for r in got if r["work_state"] == "work_now"] == [("14021", 80000)], brief(got)


# K10 is netted per service, never per day (the independent check of 2 Dec 2026): a takeback is a duplicate returned only
# when its own code, or the code that replaced it when the payer reversed and replaced the same claim, still has a standing
# payment. Another code's payment on the same bill and day is no payment of it.
def split_claim(store, cid, svc):
    """One bill and day answered under two payer claim numbers (the payer split the claim): PC500 paid 17311 $281.75 and,
    ten days later, PC501 paid 11102 $100.00. Neither answer corrects the other."""
    s = svc.isoformat()
    remit(store, trace="880000501", paid_on=(svc + dt.timedelta(days=14)).isoformat(), claims=[{"pcn": cid, "icn": "PC500", "lines": [
        ln("17311", 605.25, 281.75, [("CO", "45", 323.50)], svc=s)]}])
    remit(store, trace="880000502", paid_on=(svc + dt.timedelta(days=24)).isoformat(), claims=[{"pcn": cid, "icn": "PC501", "lines": [
        ln("11102", 150.00, 100.00, [("CO", "45", 50.00)], svc=s)]}])


def still_work(store, code):
    got = [r for r in items(store, "TAKEBACK") if r["procedure_code"] == code]
    assert got and all(r["state_rule"] != "takeback_netted" and r["work_state"] == "work_now" for r in got), brief(items(store, "TAKEBACK"))
    assert all("netted" not in json.loads(r["evidence"] or "{}") for r in got), brief(got)
    assert {r["finding_id"] for r in got} <= {r["finding_id"] for r in listed(store, "TAKEBACK", today="2026-06-01")}
    return got


def test_k10_a_recoupment_of_one_split_claims_payment_is_work_whatever_the_other_paid(world):
    """The checker's probe: a PLB WO naming PC500 took 17311's $281.75 back and nothing paid 17311 again. The day still
    nets $100.00, but that is 11102's payment on the other payer claim number: 17311 has no standing payment, so its
    takeback is work (it was closed as 'returned a duplicate payment')."""
    store, _lg = world
    svc, cid = D(2026, 3, 2), F.claim_id(5)
    split_claim(store, cid, svc)
    recoup(store, "880000503", D(2026, 4, 30), f"PC500 {cid}", 281.75)
    run(store, today="2026-05-15")
    got = still_work(store, "17311")
    assert sum(r["shortfall_cents"] for r in got) == 28175, brief(got)


def test_k10_a_reversal_of_one_split_claim_with_nothing_paying_its_code_again_is_work_at_a_year_end(world):
    """The checker's second probe: the payer reversed PC500 (status 22) across a year end and paid 17311 nowhere again. The
    other payer claim number's 11102 payment is not 17311's."""
    store, _lg = world
    svc, cid = D(2025, 11, 17), F.claim_id(5)
    split_claim(store, cid, svc)
    remit(store, trace="880000504", paid_on="2026-01-02", claims=[{"pcn": cid, "icn": "PC500", "status": "22", "lines": [
        ln("17311", -605.25, -281.75, [("CO", "45", -323.50)], svc=svc.isoformat())]}])
    run(store, today="2026-01-20")
    still_work(store, "17311")


def test_k10_a_replacement_that_dropped_the_taken_back_code_leaves_its_takeback_work(world):
    """37805959's shape: the claim paid 99213 $51.00 and denied the patch tests (95044, CO-222). The payer reversed it and
    paid the replacement, under the same claim number in the same remittance, for 95044 alone ($335.75). 95044 was on
    the reversed claim too, so it replaces nothing: 99213's $51.00 stands nowhere and its takeback is work."""
    store, _lg = world
    svc, cid = "2026-02-09", F.claim_id(7)
    remit(store, trace="880000701", paid_on="2026-02-27", claims=[{"pcn": cid, "icn": "PC700", "lines": [
        ln("99213", 145.78, 51.00, [("CO", "45", 94.78)], svc=svc), ln("95044", 672.30, 0, [("CO", "222", 672.30)], svc=svc)]}])
    remit(store, trace="880000702", paid_on="2026-04-10", claims=[
        {"pcn": cid, "icn": "PC700", "status": "22", "lines": [
            ln("99213", -145.78, -51.00, [("CO", "45", -94.78)], svc=svc), ln("95044", -672.30, 0, [("CO", "222", -672.30)], svc=svc)]},
        {"pcn": cid, "icn": "PC700", "lines": [ln("95044", 590.13, 335.75, [("CO", "45", 254.38)], svc=svc)]}])
    run(store, today="2026-05-01")
    got = still_work(store, "99213")
    assert sum(r["shortfall_cents"] for r in got) == 5100, brief(got)


def test_k10_a_recode_whose_reversal_carries_another_payer_claim_number_is_still_a_correction(world):
    """1e30ea08 and 36ff95ce's shape (the measurement of the mend): the payer reversed the claim under a new payer claim
    number and paid the replacement, under a third, in the same remittance: 14301 ($707.83) answered again as 14001
    ($590.14). The reversal reverses 14301's payment line for line, so the replacement is the same claim's: the takeback is
    part of a correction (it was listed as lost)."""
    store, _lg = world
    svc, cid = "2026-01-14", F.claim_id(3)
    remit(store, trace="880000301", paid_on="2026-01-29", claims=[{"pcn": cid, "icn": "PC910", "lines": [
        ln("99213", 108.64, 54.75, [("CO", "45", 53.89)], svc=svc), ln("14301", 1404.43, 707.83, [("CO", "45", 696.60)], svc=svc)]}])
    remit(store, trace="880000302", paid_on="2026-05-28", claims=[
        {"pcn": cid, "icn": "PC911", "status": "22", "lines": [
            ln("99213", -108.64, -54.75, [("CO", "45", -53.89)], svc=svc), ln("14301", -1404.43, -707.83, [("CO", "45", -696.60)], svc=svc)]},
        {"pcn": cid, "icn": "PC912", "lines": [
            ln("99213", 108.64, 60.84, [("CO", "45", 47.80)], svc=svc), ln("14001", 1053.82, 590.14, [("CO", "45", 463.68)], svc=svc)]}])
    run(store, today="2026-07-01")
    got = [r for r in items(store, "TAKEBACK") if r["procedure_code"] == "14301"]
    assert [(r["work_state"], r["state_rule"]) for r in got] == [("done", "takeback_netted")], brief(items(store, "TAKEBACK"))
    n = json.loads(got[0]["evidence"])["netted"]
    assert (n["replaced"], n["net_cents"], n["full_cents"]) == ({"14301": ["14001"]}, 59014, 59014), n
    assert "14301 paid again as 14001" in got[0]["state_basis"], got[0]["state_basis"]


def test_k10_a_one_line_recode_is_tied_to_its_claim_only_by_the_reversal_of_its_payment(world):
    """The same with one line: the claim billed only 14301 ($707.83), so nothing else ties the replacement to it. The payer
    reversed that payment line for line under a new payer claim number and, in the same remittance, paid the replacement
    under a third: 14021 ($645.08). The reversal of the payment is the tie: 14301 paid again as 14021."""
    store, _lg = world
    svc, cid = "2026-02-17", F.claim_id(11)
    remit(store, trace="880001101", paid_on="2026-03-04", claims=[{"pcn": cid, "icn": "PC940", "lines": [
        ln("14301", 1404.43, 707.83, [("CO", "45", 696.60)], svc=svc)]}])
    remit(store, trace="880001102", paid_on="2026-09-28", claims=[
        {"pcn": cid, "icn": "PC941", "status": "22", "lines": [ln("14301", -1404.43, -707.83, [("CO", "45", -696.60)], svc=svc)]},
        {"pcn": cid, "icn": "PC942", "lines": [ln("14021", 1151.94, 645.08, [("CO", "45", 506.86)], svc=svc)]}])
    run(store, today="2026-10-15")
    got = [r for r in items(store, "TAKEBACK") if r["procedure_code"] == "14301"]
    assert [(r["work_state"], r["state_rule"]) for r in got] == [("done", "takeback_netted")], brief(items(store, "TAKEBACK"))
    assert json.loads(got[0]["evidence"])["netted"]["replaced"] == {"14301": ["14021"]}


def test_k10_a_corrected_claim_answered_after_the_recoupment_with_the_code_recoded_is_a_correction(world):
    """20985a3f's shape: the payer recouped 14301's $379.26 naming the claim, and the corrected claim (a new payer claim
    number, no reversal) answered the same visit again, 99213 and 14021 ($616.66) in place of 14301. It carries the first
    answer's other code, so it answers the same claim again as a whole: 14301 paid again as 14021."""
    store, _lg = world
    svc, cid = D(2025, 6, 2), F.claim_id(4)
    s = svc.isoformat()
    remit(store, trace="880000401", paid_on="2025-06-18", claims=[{"pcn": cid, "icn": "PC920", "lines": [
        ln("14301", 1404.43, 379.26, [("CO", "45", 1025.17)], svc=s), ln("99213", 108.64, 0, [("CO", "97", 108.64)], svc=s)]}])
    recoup(store, "880000402", D(2025, 12, 3), f"PC920 {cid}", 379.26)
    remit(store, trace="880000403", paid_on="2026-02-22", claims=[{"pcn": cid, "icn": "PC921", "freq": "7", "lines": [
        ln("99213", 108.64, 0, [("CO", "97", 108.64)], svc=s), ln("14021", 1151.94, 616.66, [("CO", "45", 535.28)], svc=s)]}])
    run(store, today="2026-03-10")
    got = [r for r in items(store, "TAKEBACK") if r["procedure_code"] == "14301"]
    assert [(r["work_state"], r["state_rule"]) for r in got] == [("done", "takeback_netted")], brief(items(store, "TAKEBACK"))
    assert json.loads(got[0]["evidence"])["netted"]["replaced"] == {"14301": ["14021"]}


def test_k10_emas_books_alone_never_net_a_payment_the_835s_show_paid_once(world, tmp_path):
    """50c8b5d6 and 8b438c60's shape: 17262 paid once ($137.14) and reversed; nothing on the 835s paid it again. EMA
    posted the takeback and holds the payment again with nothing open, on a check no 835 on file carries. That is no
    correction the 835s show (paid once, taken back once): EMA's postings never net it alone (it was closed as 'part of a
    correction')."""
    store, lg = world
    svc, cid, link = D(2026, 1, 21), F.claim_id(10), F.link_no(10)
    remit(store, trace="880001001", paid_on="2026-02-19", claims=[{"pcn": cid, "icn": "PC930", "lines": [
        ln("17262", 290.00, 137.14, [("CO", "45", 152.86)], svc=svc.isoformat())]}])
    remit(store, trace="880001002", paid_on="2026-04-27", claims=[{"pcn": cid, "icn": "PC930", "status": "22", "lines": [
        ln("17262", -290.00, -137.14, [("CO", "45", -152.86)], svc=svc.isoformat())]}])
    rows = [charge(link, "17262", 290.00, svc=svc, contractual=152.86),
            pay(link, "880001001", 137.14, "17262", svc=svc, posted=D(2026, 2, 23)),
            pay(link, "880001002", -137.14, "17262", svc=svc, posted=D(2026, 4, 29)),
            pay(link, "880001099", 137.14, "17262", svc=svc, posted=D(2026, 5, 12)),
            later(posted=D(2026, 5, 20))]
    load(store, lg, tmp_path, rows, [F.ar_row(claim=cid, link=link, svc=svc, current=0, aging=D(2026, 5, 15))])
    run(store, today="2026-06-01")
    got = [r for r in items(store, "TAKEBACK") if r["procedure_code"] == "17262"]
    assert got and not any(r["state_rule"] == "takeback_netted" for r in got), brief(got)
    assert all("netted" not in json.loads(r["evidence"] or "{}") for r in got), brief(got)


class _Det:
    """The parts of a detection run correction_net reads: its 835 lines, what still stands of each payment, and a store
    holding the payer's claim numbers (no EMA lines)."""
    def __init__(self, lines, standing, numbers):
        import sqlite3
        self.lines, self.standing, self.plb_unapplied = lines, standing, {}
        self.conn = sqlite3.connect(":memory:")
        self.conn.execute("CREATE TABLE claims (claim_key TEXT, payer_claim_control_number TEXT)")
        self.conn.executemany("INSERT INTO claims VALUES (?, ?)", sorted(numbers.items()))


def _pay(ck, code, cents, on, n, pcn=F.claim_id(8)):
    return {"line_key": f"{ck}-{n}", "claim_key": ck, "transaction_key": f"T{ck}", "procedure_code": code, "service_date": "2026-01-05",
            "patient_control_number": pcn, "claim_status_code": "1", "payer_group": "Anthem / BCBS", "payer_name": "ANTHEM TEST",
            "paid_cents": cents, "payment_date": on}


def test_k10_a_service_paid_once_and_taken_back_is_never_covered_by_another_services_surplus():
    """correction_net on its own, as a recoupment listing reaches it: the recoupment took the first answer's 17311 ($450.00)
    and 11102 ($100.00). 17311 was paid again twice and neither payment was taken back: it stands at $900.00, $450.00 above
    its newest full payment. 11102 was never paid again. Pooled, the two services read $900.00 against $550.00; per
    service, 11102 has no standing payment, so the recoupment is work. Without 11102 the same takeback is netted."""
    from remitwatch import once
    o = [_pay("C1", "17311", 45000, "2026-01-20", 0), _pay("C1", "11102", 10000, "2026-01-20", 1)]
    lines = o + [_pay("C2", "17311", 45000, "2026-02-20", 0), _pay("C3", "17311", 45000, "2026-03-20", 0)]
    det = _Det(lines, {"C2-0": 45000, "C3-0": 45000}, {"C1": "PC1", "C2": "PC2", "C3": "PC3"})
    comp = once._company_of("Anthem / BCBS")
    from remitwatch.detect import bill_of
    bill = bill_of(F.claim_id(8))
    assert bill != F.claim_id(8) and once.correction_net(det, bill, o, comp) is None
    det = _Det(lines, {"C2-0": 45000, "C3-0": 45000}, {"C1": "PC1", "C2": "PC2", "C3": "PC3"})
    n = once.correction_net(det, bill, o[:1], comp)
    assert n and (n["kind"], n["net_cents"], n["full_cents"], n["codes"]) == ("835", 90000, 45000, ["17311"]), n


def test_k10_a_service_whose_every_payment_was_taken_back_is_never_covered_by_another_services_surplus():
    """correction_net on its own: the recoupment named the first answer (17311 $450.00 and 11102 $500.00). 17311 was paid
    again by the corrected claim, and both of its payments were taken back: nothing of it stands. 11102 was paid three
    times and none was taken back: $1,500.00 stands against its newest $500.00. Pooled, $1,500.00 passes the $950.00 of
    newest payments; per service, 17311 has no standing payment, so the recoupment is work."""
    from remitwatch import once
    from remitwatch.detect import bill_of
    o = [_pay("C1", "17311", 45000, "2026-01-20", 0), _pay("C1", "11102", 50000, "2026-01-20", 1)]
    lines = o + [_pay("C2", "17311", 45000, "2026-02-20", 0), _pay("C2", "11102", 50000, "2026-02-20", 1),
                 _pay("C3", "11102", 50000, "2026-03-20", 0)]
    det = _Det(lines, {"C1-1": 50000, "C2-1": 50000, "C3-0": 50000}, {"C1": "PC1", "C2": "PC2", "C3": "PC3"})
    assert once.correction_net(det, bill_of(F.claim_id(8)), o, once._company_of("Anthem / BCBS")) is None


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


# --------------------------------------------------------------------------- C10 and F: one piece of work, one item
def row(fid, signal, category="denial", code="88305", svc="2026-03-02", cents=6508, pcn=None, payer="Medicare KY (CGS J15)",
        status="open", paid_on="2026-04-01", ev=None, ocode=None, line=True):
    return {"finding_id": fid, "signal": signal, "category": category, "procedure_code": code, "original_procedure_code": ocode,
            "service_date": svc, "shortfall_cents": cents, "patient_control_number": pcn or F.claim_id(5), "payer_group": payer,
            "status": status, "stale": 0, "payment_date": paid_on, "line_key": f"L-{fid}" if line else None,
            "evidence": json.dumps(ev or {})}


def decided(state="work_now", rule="open", person=False):
    return {"work_state": state, "rule": rule, "state_basis": "decided alone", "follow_up_on": None, "person": person}


def test_c10_a_claim_nobody_answered_waits_under_the_denial_ema_shows_for_the_same_service():
    """c264170b: NO_ANSWER for 88305 beside EMA_DENIED for the same 88305 ($65.08 each): one stays on Work now."""
    from remitwatch import once
    items = [row("a" * 24, "NO_ANSWER", line=False, ev={"codes": ["88305"]}), row("b" * 24, "EMA_DENIED", line=False)]
    got = {"a" * 24: decided(rule="note_unread"), "b" * 24: decided(rule="note_unread")}
    assert once.listed_once(items, got) == 1
    assert (got["a" * 24]["work_state"], got["a" * 24]["rule"], got["a" * 24]["listed_under"]) == ("waiting", "listed_under", "b" * 24)
    assert "b" * 24 in got["a" * 24]["state_basis"] and got["a" * 24]["follow_up_on"] > "2026-04-01"
    assert got["b" * 24]["work_state"] == "work_now"


def test_c10_a_claim_whose_evidence_names_the_item_carrying_its_remainder_waits_under_it():
    """77e83f2c: a second payer's NO_ANSWER whose remainder is already on an EMA_DENIED item (remainder_also_on)."""
    from remitwatch import once
    items = [row("a" * 24, "NO_ANSWER", code="99213", cents=0, line=False,
                 ev={"codes": ["99213", "96904"], "remainder_also_on": [{"finding_id": "c" * 24, "signal": "EMA_DENIED", "cents": 5880}]}),
             row("c" * 24, "EMA_DENIED", code="96904", cents=5880, line=False)]
    got = {"a" * 24: decided(), "c" * 24: decided()}
    assert once.listed_once(items, got) == 1 and got["a" * 24]["listed_under"] == "c" * 24
    # control: money of its own left after the named item ($40.00): it stays listed for that
    items[0] = dict(items[0], shortfall_cents=4000)
    got = {"a" * 24: decided(), "c" * 24: decided()}
    assert once.listed_once(items, got) == 0 and got["a" * 24]["work_state"] == "work_now"


def test_c10_a_claim_with_a_code_no_denial_covers_stays_listed():
    """Control: the NO_ANSWER lists 88305 and 88312; only 88305 has a denial. The other code is still unanswered."""
    from remitwatch import once
    items = [row("a" * 24, "NO_ANSWER", line=False, cents=13000, ev={"codes": ["88305", "88312"]}), row("b" * 24, "EMA_DENIED", line=False)]
    got = {"a" * 24: decided(), "b" * 24: decided()}
    assert once.listed_once(items, got) == 0 and got["a" * 24]["work_state"] == "work_now"


def test_f_a_denial_whose_state_is_the_credit_on_its_line_waits_under_the_credit_item():
    """F: the patient paid a charge EMA zeroed; the credit balance item lists the refund. The denial (appeal it, or refund
    the patient) is the same money: it waits under the credit item, whatever its own windows."""
    from remitwatch import once
    credit = row("d" * 24, "CREDIT_BALANCE", category="refund", code="99213", cents=15664, line=False,
                 ev={"lines": [["99213", "2026-03-02", -8952, 0], ["17000", "2026-03-02", -6133, 0], ["17003", "2026-03-02", -579, 0]]})
    items = [credit, row("e" * 24, "DENIED_MISSING_INFO", code="99213", cents=8952), row("f" * 24, "DENIED_MISSING_INFO", code="17000", cents=6133),
             row("9" * 24, "DENIED_MISSING_INFO", code="17003", cents=579)]
    got = {"d" * 24: decided(rule="credit_refund"), "e" * 24: decided(rule="patient_paid_co"), "f" * 24: decided(rule="patient_paid_co"),
           "9" * 24: decided(rule="credit_refund")}
    assert once.listed_once(items, got) == 3
    assert {got[k]["listed_under"] for k in ("e" * 24, "f" * 24, "9" * 24)} == {"d" * 24}
    assert got["d" * 24]["work_state"] == "work_now"


def test_f_a_persons_status_and_a_closed_credit_keep_the_denial_as_decided():
    """A person's In progress on the denial is never overwritten; a credit item no longer listed carries nothing; a stale
    credit carries nothing; an empty run does nothing."""
    from remitwatch import once
    credit = row("d" * 24, "CREDIT_BALANCE", category="refund", code="99213", cents=8952, line=False, ev={"lines": [["99213", "2026-03-02", -8952, 0]]})
    worked = row("e" * 24, "DENIED_MISSING_INFO", code="99213", cents=8952, status="in_progress")
    got = {"d" * 24: decided(rule="credit_refund"), "e" * 24: decided(rule="patient_paid_co", person=True)}
    assert once.listed_once([credit, worked], got) == 0 and got["e" * 24]["rule"] == "patient_paid_co"
    alone = row("e" * 24, "DENIED_MISSING_INFO", code="99213", cents=8952)
    got = {"d" * 24: decided(state="done", rule="moved_to_patient"), "e" * 24: decided(rule="patient_paid_co")}
    assert once.listed_once([credit, alone], got) == 0
    got = {"d" * 24: decided(rule="credit_refund"), "e" * 24: decided(rule="patient_paid_co")}
    assert once.listed_once([dict(credit, stale=1), alone], got) == 0
    assert once.listed_once([], {}) == 0


def test_c10_a_takeback_waits_under_the_credit_its_posted_takeback_made_but_not_while_ema_still_holds_the_payment():
    """5a6b38fb: the payer took back $98.00 of 88305 and EMA posted it; the patient's $190.00 is now a credit (the credit
    balance item). The takeback waits under the credit. Control: EMA still holds the $98.00 (the takeback not posted):
    the credit is a posting to fix, the takeback stays its own work."""
    from remitwatch import once
    tb = row("t" * 24, "TAKEBACK", category="fees", cents=9800, payer="Anthem / BCBS",
             ev={"taken_back": {"cents": 9800, "date": "2026-05-29", "paid": {"date": "2026-03-22", "cents": 9800}}})
    credit = row("d" * 24, "CREDIT_BALANCE", category="refund", cents=19000, line=False, payer="Anthem / BCBS",
                 ev={"lines": [["88305", "2026-03-02", -19000, 0]]})
    got = {"t" * 24: decided(rule="fees"), "d" * 24: decided(rule="credit_refund")}
    assert once.listed_once([tb, credit], got) == 1 and got["t" * 24]["listed_under"] == "d" * 24
    # control: a denial of the service by the payer answered before the takeback (another unit's) is other money
    early = row("u" * 24, "DENIED_DUPLICATE_UNPAID", payer="Anthem / BCBS", paid_on="2026-04-01", cents=9800)
    got = {"t" * 24: decided(rule="fees"), "u" * 24: decided()}
    assert once.listed_once([tb, early], got) == 0 and got["t" * 24]["work_state"] == "work_now"
    held = dict(credit, evidence=json.dumps({"lines": [["88305", "2026-03-02", -9800, 9800]]}))
    got = {"t" * 24: decided(rule="fees"), "d" * 24: decided(rule="credit_unposted_takeback")}
    assert once.listed_once([tb, held], got) == 0 and got["t" * 24]["work_state"] == "work_now"


def test_c10_a_takeback_of_a_payment_the_payer_reprocessed_into_a_denial_waits_under_the_denial(world):
    """08210ed1, through a detection run on both store kinds: the payer paid the visit as 99213 (billed 99214, its own
    recode) $74.57, then reversed it and denied the billed 99214 (CO-97). The denial is the work; the takeback of its
    first payment waits under it, named, at $0 in the totals."""
    store, _lg = world
    svc, cid = "2026-02-02", F.claim_id(6)
    remit(store, trace="880000601", paid_on="2026-03-03", claims=[{"pcn": cid, "icn": "PC601", "lines": [
        ln("99213", 127.80, 74.57, [("CO", "186", 51.71), ("CO", "253", 1.52)], svc=svc)]}])
    store.conn.execute("UPDATE lines SET original_procedure_code='99214' WHERE patient_control_number=? AND procedure_code='99213'", (cid,))
    store.conn.commit()
    run(store, today="2026-03-10")          # the run before the takeback: the self-checks' last good run
    remit(store, trace="880000602", paid_on="2026-07-01", claims=[
        {"pcn": cid, "icn": "PC602", "status": "22", "lines": [ln("99213", -127.80, -74.57, [("CO", "186", -51.71), ("CO", "253", -1.52)], svc=svc)]},
        {"pcn": cid, "icn": "PC603", "lines": [ln("99214", 127.80, 0, [("CO", "97", 127.80)], svc=svc)]}])
    store.conn.execute("UPDATE lines SET original_procedure_code='99214' WHERE patient_control_number=? AND procedure_code='99213'", (cid,))
    store.conn.commit()
    run(store, today="2026-08-01")
    tb = items(store, "TAKEBACK")
    den = [r for r in items(store) if r["category"] in ("denial", "bundling") and r["procedure_code"] == "99214"]
    assert len(tb) == 1 and len(den) == 1, (brief(tb), brief(den))
    assert (tb[0]["work_state"], tb[0]["state_rule"]) == ("waiting", "listed_under"), brief(tb)
    assert den[0]["finding_id"] in tb[0]["state_basis"] and den[0]["work_state"] == "work_now", (tb[0]["state_basis"], brief(den))
    assert (tb[0]["expected_value_cents"] or 0) == 0, tb[0]["expected_value_cents"]
    assert listed(store, "TAKEBACK", today="2026-08-01") == []
    # every waiting item keeps its follow-up day (a critical self-check: without it the run is held in safe mode)
    from remitwatch import selfcheck
    assert tb[0]["follow_up_on"] and tb[0]["follow_up_on"] > "2026-08-01", tb[0]["follow_up_on"]
    assert selfcheck.check_followup_date(store.conn, "2026-08-01")["n"] == 0
    assert not selfcheck.safe_mode(store.conn).get("on"), selfcheck.safe_mode(store.conn)
    # the drawer says where it is worked, and never that the newest data would list it alone
    from remitwatch import story
    store.conn.row_factory = None
    v = story.explain(store.conn, tb[0]["finding_id"], today="2026-08-01")["verdict"]
    assert v["sentence"].startswith("Waiting: Listed under the payer's denial item") and "would say" not in v["sentence"], v["sentence"]


# ---------------------------------------------------------------------------------------- K4: the -59 twin
def twin_claim(store, *, twin_mods='["59"]', twin_paid=357.48, svc="2026-01-12"):
    """An Anthem claim: 77600 answered as 77436 (CO-97, N19) and paid nothing, 77436 paid, and the practice's 77600-59 line
    paid $357.48 in the same answer. Two earlier claims set the payer's own rate for 77600."""
    for n, day in ((5, "2026-01-02"), (7, "2026-01-05"), (8, "2026-01-08")):
        remit(store, trace=f"88000070{n}", paid_on="2026-02-01", claims=[{"pcn": F.claim_id(n), "lines": [ln("77600", 900, 357.48, [("CO", "45", 542.52)], svc=day)]}])
    remit(store, trace="880000709", paid_on="2026-02-10", claims=[{"pcn": F.claim_id(9), "icn": "PC709", "lines": [
        ln("77436", 900, 0, [("CO", "97", 900)], svc=svc), ln("77436", 300, 47.90, [("CO", "45", 252.10)], svc=svc),
        ln("77600", 900, twin_paid, [("CO", "45", 900 - twin_paid)], svc=svc)]}])
    c = store.conn
    c.execute("UPDATE lines SET allowed_cents = paid_cents WHERE paid_cents > 0")
    ck = c.execute("SELECT claim_key FROM claims WHERE patient_control_number = ?", (F.claim_id(9),)).fetchone()[0]
    keys = [r[0] for r in c.execute("SELECT line_key FROM lines WHERE claim_key = ? ORDER BY line_key", (ck,))]
    c.execute("UPDATE lines SET original_procedure_code = '77600', code_changed = 1 WHERE line_key = ?", (keys[0],))
    c.execute("INSERT INTO remarks (transaction_key, claim_key, line_key, level, code) SELECT transaction_key, claim_key, line_key, 'line', 'N19' "
              "FROM lines WHERE line_key = ?", (keys[0],))
    c.execute("UPDATE lines SET modifiers = ?, modifier_1 = ? WHERE line_key = ?", (twin_mods, (json.loads(twin_mods) or [None])[0], keys[2]))
    c.commit()
    return keys


def test_k4_a_recoded_line_whose_59_twin_was_paid_in_the_same_answer_is_not_open(world):
    """The cluster's test 2: 77600 changed to 77436 and denied, while the 77600-59 line of the same claim was paid $357.48
    in the same answer. The service is paid: no open item for the first line."""
    store, _lg = world
    keys = twin_claim(store)
    run(store, today="2026-04-01")
    mine = items(store, where=f"line_key = '{keys[0]}'")
    assert mine and not [r for r in mine if r["status"] == "open" and r["work_state"] == "work_now"], brief(mine)


def test_k4_control_a_twin_without_the_modifier_or_unpaid_leaves_the_denial_open(world):
    """Controls: the second 77600 line carries no distinct-service modifier (a repeat line, not the -59 twin), or the -59
    line was paid nothing: the recoded line stays open."""
    for mods, paid in (("[]", 357.48), ('["59"]', 0)):
        store, _lg = world
        store.conn.execute("DELETE FROM findings")
        for t in ("lines", "claims", "transactions", "adjustments", "remarks", "plb"):
            store.conn.execute(f"DELETE FROM {t}")
        store.conn.commit()
        keys = twin_claim(store, twin_mods=mods, twin_paid=paid)
        run(store, today="2026-04-01")
        mine = [r for r in items(store, where=f"line_key = '{keys[0]}'") if r["status"] == "open" and r["work_state"] == "work_now"]
        assert mine, (mods, paid, brief(items(store)))


# ------------------------------------------------------------ K16: the visit paid on another claim; K15: a global period
def rates_for(store, code, paid, charge, n0=20, day="2026-01-05"):
    """Three earlier claims of other patients that set the payer's own 2026 amount for a code."""
    for i in range(3):
        remit(store, trace=f"8800{n0 + i:05d}", paid_on="2026-02-01", claims=[{"pcn": F.claim_id(n0 + i), "last": f"RATEPATIENT{i}",
              "lines": [ln(code, charge, paid, [("CO", "45", charge - paid)], svc=day)]}])


def set_npi(store, pcn, npi):
    store.conn.execute("UPDATE claims SET rendering_provider_npi = ? WHERE patient_control_number = ?", (npi, pcn))
    store.conn.execute("UPDATE lines SET rendering_provider_npi = ? WHERE patient_control_number = ?", (npi, pcn))
    store.conn.execute("UPDATE lines SET allowed_cents = paid_cents WHERE paid_cents > 0 AND allowed_cents IS NULL")
    store.conn.commit()


def two_visits(store, *, npi_paid="1999999980", denied="99214", paid_code="99213", procedure=None):
    """The same patient and day: claim 10's visit denied CO-97 (G2211 beside it, CO-18); claim 11's visit and G2211 paid."""
    rates_for(store, "99214", 110.0, 180.0, n0=30)
    rates_for(store, "99213", 73.63, 140.0, n0=40)
    svc = "2026-02-02"
    lines0 = [ln(denied, 180, 0, [("CO", "97", 180)], svc=svc), ln("G2211", 20, 0, [("CO", "18", 20)], svc=svc)]
    if procedure:
        lines0.append(ln(procedure, 200, 90, [("CO", "45", 110)], svc=svc))
    remit(store, trace="880000810", paid_on="2026-03-01", claims=[{"pcn": F.claim_id(10), "lines": lines0}])
    remit(store, trace="880000811", paid_on="2026-03-01", claims=[{"pcn": F.claim_id(11), "lines": [
        ln(paid_code, 140, 73.63, [("CO", "45", 66.37)], svc=svc), ln("G2211", 20, 15.00, [("CO", "45", 5.00)], svc=svc)]}])
    set_npi(store, F.claim_id(10), "1999999980")
    set_npi(store, F.claim_id(11), npi_paid)


def test_k16_a_second_visit_the_same_day_by_the_same_clinician_paid_on_another_claim_is_done(world):
    """254ad863: 99214 denied CO-97 with only G2211 beside it, while 99213 and G2211 of the same patient, day and clinician
    were paid on another claim. The visit is paid; the 99214 item is done, the paid line as proof, the level difference
    named (owed only if the note supports 99214)."""
    store, _lg = world
    two_visits(store)
    run(store, today="2026-04-01")
    mine = [r for r in items(store, where=f"patient_control_number = '{F.claim_id(10)}' AND procedure_code = '99214'")]
    assert mine and all(r["work_state"] == "done" and r["state_rule"] == "visit_paid_other_claim" for r in mine), brief(mine)
    assert "99213" in mine[0]["state_basis"] and "only if the note supports 99214" in mine[0]["state_basis"], mine[0]["state_basis"]


def test_k16_controls_another_clinician_or_a_procedure_that_day_keep_the_visit_denial(world):
    """Controls: the paid visit is another clinician's (each may bill a visit), or the denied claim carries a procedure
    that day (whether the visit was separate is the modifier's question): the denial is decided as before."""
    for kw in ({"npi_paid": "1999999991"}, {"procedure": "11102"}):
        store, _lg = world
        store.conn.execute("DELETE FROM findings")
        for t in ("lines", "claims", "transactions", "adjustments", "remarks", "plb"):
            store.conn.execute(f"DELETE FROM {t}")
        store.conn.commit()
        two_visits(store, **kw)
        run(store, today="2026-04-01")
        mine = items(store, where=f"patient_control_number = '{F.claim_id(10)}' AND procedure_code = '99214'")
        assert not any(r["state_rule"] == "visit_paid_other_claim" for r in mine), (kw, brief(mine))


def test_k15_a_wound_closed_again_inside_another_clinicians_global_period_is_not_owed(world):
    """3097fcfd: a nonphysician's 13160 (the wound closed again) seven days after the physician's 13101, inside its 10-day
    global period, denied CO-B7. That care is part of the surgery's fee: done, the period named. Control: the same
    denial eleven days after (past the period) is decided as before."""
    store, _lg = world
    rates_for(store, "13160", 380.0, 700.0, n0=50)
    remit(store, trace="880000901", paid_on="2026-03-20", claims=[{"pcn": F.claim_id(12), "lines": [
        ln("13101", 900, 284.16, [("CO", "45", 615.84)], svc="2026-03-02")]}])
    remit(store, trace="880000902", paid_on="2026-03-25", claims=[{"pcn": F.claim_id(13), "lines": [
        ln("13160", 703.95, 0, [("CO", "B7", 703.95)], svc="2026-03-09")]}])
    remit(store, trace="880000903", paid_on="2026-03-30", claims=[{"pcn": F.claim_id(14), "lines": [
        ln("13160", 703.95, 0, [("CO", "B7", 703.95)], svc="2026-03-13")]}])
    set_npi(store, F.claim_id(12), "1999999980")
    set_npi(store, F.claim_id(13), "1999999991")
    set_npi(store, F.claim_id(14), "1999999991")
    run(store, today="2026-04-15")
    inside = items(store, where=f"patient_control_number = '{F.claim_id(13)}'")
    assert inside and all((r["work_state"], r["state_rule"]) == ("done", "inside_global_period") for r in inside), brief(inside)
    assert "10-day global period of 13101" in inside[0]["state_basis"], inside[0]["state_basis"]
    past = items(store, where=f"patient_control_number = '{F.claim_id(14)}'")
    assert past and not any(r["state_rule"] == "inside_global_period" for r in past), brief(past)


def test_k15_one_claim_level_item_per_bill_the_newest_answer_carries_it():
    """c24e9ef0: the bill was answered PR-243 on 14301, then (after a resend) PR-243 on 14301 and 14041: one open whole-claim
    item, the newest; the older waits under it. Control: an older answer listing a code the newest does not keeps its item."""
    from remitwatch import once
    old = row("1" * 24, "CLAIM_DENIED_UNPAID", code=None, line=False, paid_on="2026-04-28", cents=93212, ev={"codes": ["14301"]})
    new = row("2" * 24, "CLAIM_DENIED_UNPAID", code=None, line=False, paid_on="2027-04-05", cents=174253, ev={"codes": ["14301", "14041"]})
    got = {"1" * 24: decided(rule="work_answered"), "2" * 24: decided()}
    assert once.listed_once([old, new], got) == 1
    assert (got["1" * 24]["rule"], got["1" * 24]["listed_under"], got["2" * 24]["work_state"]) == ("listed_under", "2" * 24, "work_now")
    wider = dict(old, evidence=json.dumps({"codes": ["14301", "17000"]}))
    got = {"1" * 24: decided(rule="work_answered"), "2" * 24: decided()}
    assert once.listed_once([wider, new], got) == 0
    # the newest answer's item cannot be checked yet (EMA's reports do not cover the visit): the older one is no work before it is, either
    # (29 Dec 2026: $602.12 stood on the list beside the same claim's $1,337.32 under "Can't be checked")
    got = {"1" * 24: decided(rule="work_answered"), "2" * 24: decided(state="cant_check", rule="cant_check_patient")}
    assert once.listed_once([old, new], got) == 1 and got["1" * 24]["listed_under"] == "2" * 24 and got["2" * 24]["work_state"] == "cant_check"
    for state in ("done", "accepted", "expired"):       # (decided: the older refusal keeps the verdict of its own)
        got = {"1" * 24: decided(rule="work_answered"), "2" * 24: decided(state=state, rule="x")}
        assert once.listed_once([old, new], got) == 0, state
    same_day = dict(new, finding_id="3" * 24)          # two answers on one day: the higher id carries it, the other waits
    got = {"2" * 24: decided(), "3" * 24: decided()}
    assert once.listed_once([new, same_day], got) == 1 and got["2" * 24]["listed_under"] == "3" * 24


# ------------------------------------------------- C10, F and Q: the rest of "the same money once" (second pass)
def test_c10_a_claim_whose_remainder_sits_on_a_decided_denial_is_not_listed_for_it_again():
    """77e83f2c: the second payer never answered; its claim's only value ($58.80 of 96904) is the first payer's denial EMA
    shows, which expired before the review. Nothing of the claim's own is left: it waits under that denial, named, at $0,
    and is decided again every run. Controls: money of its own left keeps it listed; a named item that is no longer on
    file (stale) carries nothing."""
    from remitwatch import once
    no_answer = row("a" * 24, "NO_ANSWER", code="99213", cents=0, line=False,
                    ev={"codes": ["99213", "96904"], "remainder_also_on": [{"finding_id": "c" * 24, "signal": "EMA_DENIED", "cents": 5880}]})
    denial = row("c" * 24, "EMA_DENIED", code="96904", cents=5880, line=False)
    got = {"a" * 24: decided(), "c" * 24: decided(state="expired", rule="expired")}
    assert once.listed_once([no_answer, denial], got, today="2026-11-24") == 1
    a = got["a" * 24]
    assert (a["work_state"], a["rule"], a["listed_under"]) == ("waiting", "listed_under", "c" * 24), a
    assert "c" * 24 in a["state_basis"] and "expired" in a["state_basis"] and a["follow_up_on"] == "2026-12-24", a
    assert len(a["state_basis"]) <= 300 and "—" not in a["state_basis"]
    assert got["c" * 24]["work_state"] == "expired"                     # the denial's own verdict is untouched
    got = {"a" * 24: decided(), "c" * 24: decided(state="expired", rule="expired")}
    assert once.listed_once([dict(no_answer, shortfall_cents=4000), denial], got) == 0 and got["a" * 24]["work_state"] == "work_now"
    got = {"a" * 24: decided(), "c" * 24: decided(state="expired", rule="expired")}
    assert once.listed_once([no_answer, dict(denial, stale=1)], got) == 0 and got["a" * 24]["work_state"] == "work_now"
    got = {"a" * 24: decided()}
    assert once.listed_once([no_answer], got) == 0 and got["a" * 24]["work_state"] == "work_now"
    # control (tests/test_gap_unseen.py, review gapfix r1-4): a remainder a person wrote off in EMA (accepted, on the owner's
    # list of staff write-offs, still recoverable) is no answer from the second payer: its claim stays work
    got = {"a" * 24: decided(), "c" * 24: decided(state="accepted", rule="staff_writeoff")}
    assert once.listed_once([no_answer, denial], got) == 0 and got["a" * 24]["work_state"] == "work_now"


def test_f_any_item_whose_state_is_the_credit_on_its_line_waits_under_the_credit_item():
    """F beyond denials: an underpayment whose state is the credit on its line (credit_refund: insurance paid more than the
    line was owed) and a whole-claim denial decided as the patient's payment of it (patient_paid_co, its codes in its
    evidence, no line of its own) are the refund the credit balance item lists: they wait under it."""
    from remitwatch import once
    credit = row("d" * 24, "CREDIT_BALANCE", category="refund", code="17311", cents=6596, line=False,
                 ev={"lines": [["17311", "2026-03-02", -6596, 39596], ["99213", "2026-03-02", -2000, 0]]})
    under = row("e" * 24, "UNDERPAID_VS_OWN_RATE", category="underpayment", code="17311", cents=33000)
    whole = row("f" * 24, "CLAIM_DENIED_UNPAID", code=None, line=False, cents=2000, ev={"codes": ["99213"]})
    got = {"d" * 24: decided(rule="credit_refund"), "e" * 24: decided(rule="credit_refund"), "f" * 24: decided(rule="patient_paid_co")}
    assert once.listed_once([credit, under, whole], got) == 2
    assert got["e" * 24]["listed_under"] == "d" * 24 and got["f" * 24]["listed_under"] == "d" * 24
    assert got["d" * 24]["work_state"] == "work_now"
    # control: the same underpayment decided on its own (no credit on its line) stays listed
    got = {"d" * 24: decided(rule="credit_refund"), "e" * 24: decided(rule="fees")}
    assert once.listed_once([credit, under], got) == 0 and got["e" * 24]["work_state"] == "work_now"


def two_answers(store, lg, tmp_path, *, n, svc, code="77437", charge_usd=97.40, units=(1,), ema_written_off=False):
    """One claim whose line the payer denied CO-96 on its first answer, which a biller worked (a note: archive rule 7 never
    folds a worked listing away), and again on the corrected claim's answer (frequency 7, a new payer claim number) six
    weeks later; the claim is paired with its EMA claim, whose line holds the charge. units=(1, 1) bills the code on two
    lines instead (two units, each denied once, nobody's note)."""
    cid, link = F.claim_id(n), F.link_no(n)
    day = svc.isoformat()
    first = [ln(code, charge_usd, 0, [("CO", "96", charge_usd)], svc=day) for _u in units] + [ln("77436", 72.67, 65.87, [("CO", "45", 6.80)], svc=day)]
    remit(store, trace=f"88000{n}01", paid_on=(svc + dt.timedelta(days=14)).isoformat(), claims=[{"pcn": cid, "icn": f"PC{n}01", "lines": first}])
    ema = round(charge_usd * len(units), 2)
    adj = {"noncontractual": ema} if ema_written_off else {}
    rows = [charge(link, code, ema, svc=svc, units=len(units), **adj), charge(link, "77436", 72.67, svc=svc, contractual=6.80),
            pay(link, f"88000{n}01", 65.87, "77436", svc=svc, posted=svc + dt.timedelta(days=16)),
            charge(F.link_no(99), cpt="99212", patient=3, svc=svc, posted=svc + dt.timedelta(days=70), status="Payment Pending")]
    load(store, lg, tmp_path, rows, [F.ar_row(claim=cid, link=link, svc=svc, current=0 if ema_written_off else ema,
                                              aging=svc + dt.timedelta(days=65))])
    if len(units) == 1:
        run(store, today=(svc + dt.timedelta(days=20)).isoformat())
        store.conn.execute("UPDATE findings SET notes = 'Called the payer: corrected claim sent' WHERE patient_control_number = ? AND procedure_code = ?",
                           (cid, code))
        store.conn.commit()
        remit(store, trace=f"88000{n}02", paid_on=(svc + dt.timedelta(days=58)).isoformat(), claims=[{"pcn": cid, "icn": f"PC{n}02", "freq": "7", "lines": [
            ln(code, charge_usd, 0, [("CO", "96", charge_usd)], svc=day)]}])
    return cid


def test_q_two_answers_to_one_unit_claim_it_once_the_newest_answer_carries_it(world, tmp_path):
    """Q (77437 answered CO-96 on the claim and again on its corrected claim): two denial items for one unit of service
    claimed twice its $97.40. The newest answer's item stays listed; the older waits under it, named, at $0. Through a
    detection run on both store kinds, across a leap day."""
    store, lg = world
    cid = two_answers(store, lg, tmp_path, n=31, svc=D(2024, 2, 29))
    run(store, today="2024-06-01")
    mine = [r for r in items(store, where=f"patient_control_number = '{cid}'") if r["procedure_code"] == "77437"]
    on = [r for r in mine if r in listed(store, today="2024-06-01")]
    assert len(mine) == 2 and len(on) == 1, brief(mine)
    old = next(r for r in mine if r is not on[0] and r["finding_id"] != on[0]["finding_id"])
    assert (old["work_state"], old["state_rule"]) == ("waiting", "listed_under"), brief(mine)
    assert on[0]["finding_id"] in old["state_basis"] and (old["expected_value_cents"] or 0) == 0, old["state_basis"]
    assert str(on[0]["payment_date"]) > str(old["payment_date"]), (on[0]["payment_date"], old["payment_date"])
    from remitwatch import selfcheck
    assert old["follow_up_on"] and old["follow_up_on"] > "2024-06-01"
    assert selfcheck.check_followup_date(store.conn, "2024-06-01")["n"] == 0


def test_q_controls_two_units_each_denied_once_and_a_line_ema_wrote_off_keep_both_items(world, tmp_path):
    """Controls: the code billed on two lines (two units, $97.40 each, each denied once) is $194.80 the EMA line can still
    be owed: both items stay listed. And a line EMA wrote off (balance $0) is still money a denial can recover: the cap
    is what the line was never paid, never only its open balance (rule 2)."""
    store, lg = world
    cid = two_answers(store, lg, tmp_path, n=32, svc=D(2025, 12, 31), units=(1, 1), ema_written_off=True)
    run(store, today="2026-03-01")
    mine = [r for r in items(store, where=f"patient_control_number = '{cid}'") if r["procedure_code"] == "77437"]
    assert len(mine) == 2 and all(r["state_rule"] != "listed_under" for r in mine), brief(mine)


# ------------------------------------------------------------------- C03: a credit sized from the payers' 835s
def credit_claim(store, lg, tmp_path, *, n, svc, twice=False, ema_only=0.0, copy_denied=False, second_paid=60, reversed_first=False,
                 patient_paid=0):
    """A $100.00 visit. The first payer allowed $80.00 (CO-45 $20.00, PR-2 $20.00 on the patient) and paid $60.00; the
    second payer paid nothing (CO-B7). EMA posted the payment, the contractual, the second payer's CO-B7 as a $20.00
    adjustment and a $20.00 patient adjustment: a $20.00 credit nobody paid (3703, 3813). twice: the first payer paid the
    claim again under a second claim number with no reversal, and EMA posted both payments. ema_only: dollars of insurer
    money EMA posted that no 835 on file carries (a hand-keyed payment). copy_denied: the claim sent again later, which the
    first payer denied as a copy of the one it paid (CO-18): its payment stands. With twice: second_paid is the second
    claim number's payment (another amount: an increment, not the same payment twice), and reversed_first reverses the first
    payment (status 22) before it. patient_paid: dollars the patient paid in EMA (with twice)."""
    cid, link = F.claim_id(n), F.link_no(n)
    day = svc.isoformat()
    line = lambda: [ln("99213", 100, 60, [("CO", "45", 20), ("PR", "2", 20)], svc=day)]
    remit(store, trace=f"88300{n}01", paid_on=(svc + dt.timedelta(days=12)).isoformat(), claims=[{"pcn": cid, "icn": f"PC{n}01", "lines": line()}])
    remit(store, trace=f"88300{n}02", paid_on=(svc + dt.timedelta(days=30)).isoformat(), payer="TESTCARE HEALTH",
          claims=[{"pcn": cid, "icn": f"SC{n}01", "status": "2", "lines": [ln("99213", 100, 0, [("CO", "B7", 100)], svc=day)]}])
    rows = [charge(link, "99213", 100, svc=svc, contractual=20, noncontractual=20, pat_adj=20),
            pay(link, f"88300{n}01", 60, "99213", svc=svc, posted=svc + dt.timedelta(days=14))]
    if twice:
        again = [{"pcn": cid, "icn": f"PC{n}02", "lines": [ln("99213", 100, second_paid, [("CO", "45", 20), ("PR", "2", 20)], svc=day)]}]
        if reversed_first:
            again.insert(0, {"pcn": cid, "icn": f"PC{n}01", "status": "22", "lines": [ln("99213", -100, 0, [("CO", "45", -20), ("PR", "2", -20)], svc=day)]})
        remit(store, trace=f"88300{n}03", paid_on=(svc + dt.timedelta(days=40)).isoformat(), claims=again)
        rows = [charge(link, "99213", 100, svc=svc, contractual=20, pat_paid=patient_paid),
                pay(link, f"88300{n}01", 60, "99213", svc=svc, posted=svc + dt.timedelta(days=14)),
                pay(link, f"88300{n}03", second_paid, "99213", svc=svc, posted=svc + dt.timedelta(days=42))]
    if ema_only:
        rows.append(pay(link, f"88300{n}09", ema_only, "99213", svc=svc, posted=svc + dt.timedelta(days=20)))
    if copy_denied:
        remit(store, trace=f"88300{n}04", paid_on=(svc + dt.timedelta(days=45)).isoformat(), claims=[{"pcn": cid, "icn": f"PC{n}04", "lines": [
            ln("99213", 100, 0, [("CO", "18", 100)], svc=day)]}])
    rows.append(charge(F.link_no(99), cpt="99212", patient=3, svc=svc, posted=svc + dt.timedelta(days=60), status="Payment Pending"))
    load(store, lg, tmp_path, rows, [F.ar_row(claim=cid, link=link, svc=svc, current=0, aging=svc + dt.timedelta(days=50))])
    return cid


def credit_item(store, cid):
    got = [r for r in items(store, "CREDIT_BALANCE") if r["patient_control_number"] in (cid, cid.rsplit("C", 1)[0])]
    assert len(got) == 1, brief(items(store, "CREDIT_BALANCE"))
    return got[0], json.loads(got[0]["evidence"])


def test_c03_a_credit_only_emas_postings_made_is_a_posting_to_fix_and_nobody_is_owed(world, tmp_path):
    """3703 and 3813 (the cluster's failing test): the payers' 835s show the first payer paid exactly what it owed and the
    patient paid nothing; EMA's own postings made the $20.00 credit. No payer is named, nothing is owed back, the step
    says to fix EMA's posting, and it ranks at $0. Both store kinds, across a year end."""
    store, lg = world
    cid = credit_claim(store, lg, tmp_path, n=41, svc=D(2025, 12, 22))
    run(store, today="2026-03-02")
    r, ev = credit_item(store, cid)
    assert ev["insurance_over_cents"] == 0 and ev["patient_over_cents"] == 0, ev
    assert ev["by_835"]["posting_gap_cents"] == 2000 and ev["by_835"]["payer_over"] == {}, ev["by_835"]
    assert (r["work_state"], r["state_rule"]) == ("work_now", "credit_posting_gap"), (r["state_rule"], r["state_basis"])
    assert "fix the posting" in r["state_basis"].lower() and "nobody is owed" in r["state_basis"], r["state_basis"]
    assert "paid more than" not in r["title"] and "—" not in r["state_basis"], (r["title"], r["state_basis"])
    assert (r["expected_value_cents"] or 0) == 0
    from remitwatch import story
    store.conn.row_factory = None
    nxt = story.explain(store.conn, r["finding_id"], today="2026-03-02")["next_step"]
    assert "posting" in nxt["action"].lower() and "refund" not in nxt["action"].lower().replace("do not refund", ""), nxt["action"]
    assert nxt["expected_cents"] == 0, nxt


def test_c03_a_payer_that_paid_the_claim_twice_owes_back_one_payment(world, tmp_path):
    """The first payer paid the claim twice under two claim numbers and never reversed either: one payment ($60.00) is its
    own, whatever EMA's credit shows ($40.00, the patient's $20.00 share still open in EMA). A commercial plan's own money
    since 24 Dec 2026: nothing is sent, so the item is done, with no day, at what the plan has to ask for."""
    store, lg = world
    cid = credit_claim(store, lg, tmp_path, n=42, svc=D(2026, 1, 5), twice=True)
    run(store, today="2026-04-01")
    r, ev = credit_item(store, cid)
    assert ev["credit_cents"] == 4000 and ev["by_835"]["payer_over_cents"] == 6000, ev
    assert ev["insurance_over_cents"] == 6000 and r["shortfall_cents"] == 6000, (ev["insurance_over_cents"], r["shortfall_cents"])
    assert (r["work_state"], r["state_rule"]) == ("done", "insurer_has_to_ask"), r["state_basis"]
    assert ev["insurer_asks"] == {"cents": 6000, "by": [["Anthem / BCBS", 6000]]} and r["appeal_deadline"] is None, ev["insurer_asks"]
    assert "paid $60.00 more than it was owed. Nothing to send: it has to ask for it" in r["state_basis"], r["state_basis"]


def test_c03_insurer_money_in_ema_with_no_835_counts_and_the_rest_is_emas_own_posting(world, tmp_path):
    """EMA holds $15.00 of insurer money no 835 on file carries (a hand-keyed payment, CHAMPVA or Tricare never on an 835): the
    835s alone cannot size the credit, and EMA's $35.00 was read as the plan's. It paid $15.00 beyond its answer, a commercial
    plan's own money, which it has to ask for; the other $20.00 is EMA's own posting (25 Dec 2026, once.really_overpaid)."""
    store, lg = world
    cid = credit_claim(store, lg, tmp_path, n=43, svc=D(2026, 1, 12), ema_only=15)
    run(store, today="2026-04-01")
    r, ev = credit_item(store, cid)
    assert "by_835" not in ev and ev["credit_cents"] == 3500, (sorted(ev), ev["credit_cents"])
    assert (r["state_rule"], r["shortfall_cents"], ev["insurer_asks"]["cents"]) == ("credit_posting_gap", 2000, 1500), brief([r])


def test_c03_a_copy_the_payer_denied_as_a_duplicate_is_not_its_answer(world, tmp_path):
    """The claim was sent again and the first payer denied the copy (CO-18, a duplicate of the claim it paid): its $60.00
    payment stands, so it owes nothing back; the credit is still EMA's own posting."""
    store, lg = world
    cid = credit_claim(store, lg, tmp_path, n=44, svc=D(2026, 1, 19), copy_denied=True)
    run(store, today="2026-04-15")
    r, ev = credit_item(store, cid)
    assert ev["by_835"]["payer_over_cents"] == 0 and r["state_rule"] == "credit_posting_gap", (ev.get("by_835"), r["state_rule"])


# ------------------------------------------- C12: a service voided and billed again in parts on other bills, netted
def billed_in_parts(store, *, n, svc, recoup_global=False, other_patient=False):
    """9f9967a7 and 3e168b9c: the payer paid 88305 whole ($42.88) on one bill; the practice billed it again in its two
    parts on two other bills, professional (-26, $23.61) and technical (-TC, $19.27), which the payer paid too; then a
    recoupment took both parts back. recoup_global: it took the whole service's payment back as well. other_patient: the
    whole service was another patient's."""
    whole, pro, tech = F.claim_id(n), F.claim_id(n + 1), F.claim_id(n + 2)
    day = svc.isoformat()
    who = {"last": "OTHERPATIENT"} if other_patient else {}
    remit(store, trace=f"88400{n}01", paid_on=(svc + dt.timedelta(days=18)).isoformat(), claims=[
        dict({"pcn": whole, "icn": f"PW{n}", "lines": [ln("88305", 190.00, 42.88, [("CO", "45", 147.12)], svc=day)]}, **who)])
    remit(store, trace=f"88400{n}02", paid_on=(svc + dt.timedelta(days=53)).isoformat(), claims=[
        {"pcn": pro, "icn": f"PP{n}", "lines": [ln("88305", 59.75, 23.61, [("CO", "45", 36.14)], svc=day)]},
        {"pcn": tech, "icn": f"PT{n}", "lines": [ln("88305", 54.58, 19.27, [("CO", "45", 35.31)], svc=day)]}])
    for pcn, mod in ((pro, "26"), (tech, "TC")):
        store.conn.execute("UPDATE lines SET modifiers = ? WHERE patient_control_number = ?", (json.dumps([mod]), pcn))
    store.conn.commit()
    plb = [("WO", f"PP{n} {pro}", 23.61), ("WO", f"PT{n} {tech}", 19.27)] + ([("WO", f"PW{n} {whole}", 42.88)] if recoup_global else [])
    remit(store, trace=f"88400{n}03", paid_on=(svc + dt.timedelta(days=95)).isoformat(), plb=plb,
          claims=[{"pcn": F.claim_id(9), "last": "SOMEONEELSE", "lines": [ln("99212", 90, 50, [("CO", "45", 40)], svc=day)]}])
    return pro, tech


def test_c12_parts_of_a_service_paid_whole_on_another_bill_taken_back_are_no_work(world):
    """The whole service's $42.88 still stands, so the service is paid once: taking both parts back returned duplicates.
    Neither part's takeback is work (done, netted across the bills, the netting as proof). Both store kinds."""
    store, _lg = world
    pro, tech = billed_in_parts(store, n=61, svc=D(2026, 2, 2))
    run(store, today="2026-06-01")
    tb = [r for r in items(store, "TAKEBACK") if r["patient_control_number"] in (pro, tech)]
    assert len(tb) == 2 and all((r["work_state"], r["state_rule"]) == ("done", "takeback_netted") for r in tb), brief(tb)
    n = json.loads(tb[0]["evidence"])["netted"]
    assert (n["kind"], n["net_cents"], n["full_cents"], n["bills"]) == ("835", 4288, 4288, 3), n
    assert "$42.88" in tb[0]["state_basis"], tb[0]["state_basis"]


def test_c12_controls_everything_recouped_or_another_patients_service_keep_the_takebacks(world):
    """Controls: the whole service's payment was taken back too (nothing of the service stands): both takebacks stay work.
    And a whole service paid to another patient nets nothing for this one."""
    store, _lg = world
    pro, tech = billed_in_parts(store, n=71, svc=D(2026, 2, 9), recoup_global=True)
    pro2, tech2 = billed_in_parts(store, n=81, svc=D(2026, 2, 16), other_patient=True)
    run(store, today="2026-06-15")
    for ids in ((pro, tech), (pro2, tech2)):
        tb = [r for r in items(store, "TAKEBACK") if r["patient_control_number"] in ids]
        assert len(tb) == 2 and all(r["state_rule"] != "takeback_netted" for r in tb), brief(tb)


def test_c03_controls_a_reversal_or_a_second_payment_of_another_amount_keep_todays_sizing(world, tmp_path):
    """Controls: the first payment reversed (its reversal's lines carry no amounts, as some payers send them) and the claim
    paid again; and a second payment of another amount ($10.00, an increment, not the same payment twice). The 835s cannot
    tell an overpayment from a correction there without more: the credit keeps today's sizing and words."""
    store, lg = world
    rev = credit_claim(store, lg, tmp_path, n=45, svc=D(2026, 1, 26), twice=True, reversed_first=True)
    (tmp_path / "b").mkdir()
    inc = credit_claim(store, lg, tmp_path / "b", n=46, svc=D(2026, 2, 2), twice=True, second_paid=10, patient_paid=40)
    run(store, today="2026-05-01")
    for cid in (rev, inc):
        r, ev = credit_item(store, cid)
        assert "by_835" not in ev, sorted(ev)
        # whose money it is, since 24 Dec 2026: the plan's own is for the plan to ask for, the patient's goes back to them
        got = (r["state_rule"], r["shortfall_cents"], ev["insurer_asks"]["cents"], ev["credit_cents"])
        assert got == (("insurer_has_to_ask", 4000, 4000, 4000) if cid == rev else ("credit_refund", 2000, 1000, 3000)), (got, r["state_basis"])


def test_c12_control_the_same_part_on_two_bills_is_two_units_never_netted(world):
    """Control: 88305 billed whole on two bills the same day (two specimens), both paid, one taken back. The service is
    not billed again in its parts: the payment that stands is the other unit's, so the takeback stays work."""
    store, _lg = world
    one, two = F.claim_id(91), F.claim_id(92)
    remit(store, trace="884009101", paid_on="2026-03-20", claims=[
        {"pcn": one, "icn": "PU91", "lines": [ln("88305", 190.00, 42.88, [("CO", "45", 147.12)], svc="2026-03-02")]},
        {"pcn": two, "icn": "PU92", "lines": [ln("88305", 190.00, 42.88, [("CO", "45", 147.12)], svc="2026-03-02")]}])
    remit(store, trace="884009103", paid_on="2026-05-20", plb=[("WO", f"PU91 {one}", 42.88)],
          claims=[{"pcn": F.claim_id(9), "last": "SOMEONEELSE", "lines": [ln("99212", 90, 50, [("CO", "45", 40)], svc="2026-05-01")]}])
    run(store, today="2026-07-01")
    tb = [r for r in items(store, "TAKEBACK") if r["patient_control_number"] == one]
    assert len(tb) == 1 and tb[0]["state_rule"] != "takeback_netted", brief(items(store, "TAKEBACK"))


def test_c03_control_two_payers_paying_one_share_keeps_todays_sizing(world, tmp_path):
    """01d391ee: the first payer paid $60.00 and left $20.00 on the patient; the second payer paid that $20.00, and a third
    plan, processing the claim as if it were first, paid the same $20.00 again. The money above what was owed ($20.00) is
    one of two payers' to refund, which the 835s alone cannot tell: the credit keeps today's sizing and words (never
    "nobody is owed")."""
    store, lg = world
    n, svc = 47, D(2026, 2, 9)
    cid, link, day = F.claim_id(n), F.link_no(n), svc.isoformat()
    remit(store, trace=f"88300{n}01", paid_on=(svc + dt.timedelta(days=12)).isoformat(), claims=[{"pcn": cid, "icn": f"PC{n}01", "lines": [
        ln("99213", 100, 60, [("CO", "45", 20), ("PR", "2", 20)], svc=day)]}])
    remit(store, trace=f"88300{n}02", paid_on=(svc + dt.timedelta(days=20)).isoformat(), payer="TESTCARE HEALTH", claims=[
        {"pcn": cid, "icn": f"SC{n}01", "status": "2", "lines": [ln("99213", 20, 20, [], svc=day)]}])
    remit(store, trace=f"88300{n}03", paid_on=(svc + dt.timedelta(days=30)).isoformat(), payer="OPTUM TEST NETWORK", claims=[
        {"pcn": cid, "icn": f"TC{n}01", "lines": [ln("99213", 100, 20, [("CO", "45", 20), ("PR", "2", 60)], svc=day)]}])
    rows = [charge(link, "99213", 100, svc=svc, contractual=20),
            pay(link, f"88300{n}01", 60, "99213", svc=svc, posted=svc + dt.timedelta(days=14)),
            pay(link, f"88300{n}02", 20, "99213", svc=svc, posted=svc + dt.timedelta(days=22), payer=P["commercial"]),
            pay(link, f"88300{n}03", 20, "99213", svc=svc, posted=svc + dt.timedelta(days=32), payer=P["optum"]),
            charge(F.link_no(99), cpt="99212", patient=3, svc=svc, posted=svc + dt.timedelta(days=60), status="Payment Pending")]
    load(store, lg, tmp_path, rows, [F.ar_row(claim=cid, link=link, svc=svc, current=0, aging=svc + dt.timedelta(days=50))])
    run(store, today="2026-05-01")
    r, ev = credit_item(store, cid)
    assert ev["credit_cents"] == 2000 and "by_835" not in ev and r["shortfall_cents"] == 2000, (sorted(ev), r["shortfall_cents"])
    # (both are commercial plans: whichever it was has to ask for it, so nothing is left to do and no payer is accused)
    assert r["state_rule"] == "insurer_has_to_ask" and ev["insurer_asks"]["cents"] == 2000, (r["state_rule"], ev.get("insurer_asks"))
    assert " or " in r["state_basis"] and "Nothing to send" in r["state_basis"], r["state_basis"]


def test_c03_control_a_second_payers_own_reading_of_the_share_keeps_todays_sizing(world, tmp_path):
    """0bfcd587: the first payer left $20.00 on the patient; the second payer paid $10.00 of it but its own answer still
    puts $20.00 on the patient, which the patient paid. Whether the second payer or the patient paid $10.00 too much is
    the two answers' disagreement, not the 835s' arithmetic: the credit keeps today's sizing and words."""
    store, lg = world
    n, svc = 48, D(2026, 2, 16)
    cid, link, day = F.claim_id(n), F.link_no(n), svc.isoformat()
    remit(store, trace=f"88300{n}01", paid_on=(svc + dt.timedelta(days=12)).isoformat(), claims=[{"pcn": cid, "icn": f"PC{n}01", "lines": [
        ln("99213", 100, 60, [("CO", "45", 20), ("PR", "2", 20)], svc=day)]}])
    remit(store, trace=f"88300{n}02", paid_on=(svc + dt.timedelta(days=20)).isoformat(), payer="TESTCARE HEALTH", claims=[
        {"pcn": cid, "icn": f"SC{n}01", "status": "2", "lines": [ln("99213", 100, 10, [("CO", "45", 70), ("PR", "2", 20)], svc=day)]}])
    rows = [charge(link, "99213", 100, svc=svc, contractual=20, pat_paid=20),
            pay(link, f"88300{n}01", 60, "99213", svc=svc, posted=svc + dt.timedelta(days=14)),
            pay(link, f"88300{n}02", 10, "99213", svc=svc, posted=svc + dt.timedelta(days=22), payer=P["commercial"]),
            charge(F.link_no(99), cpt="99212", patient=3, svc=svc, posted=svc + dt.timedelta(days=60), status="Payment Pending")]
    load(store, lg, tmp_path, rows, [F.ar_row(claim=cid, link=link, svc=svc, current=0, aging=svc + dt.timedelta(days=50))])
    run(store, today="2026-05-01")
    r, ev = credit_item(store, cid)
    assert ev["credit_cents"] == 1000 and "by_835" not in ev and r["state_rule"] == "credit_refund", (sorted(ev), r["state_rule"])


# C03's patient side (the independent check of 2 Dec 2026): every amount the first payer's newest answer put on the patient
# (group PR, whatever its reason) is the patient's share, and a patient's refund is never sized above EMA's credit.
def patient_owed_claim(store, lg, tmp_path, *, n, svc, reason="96", stray=50, contractual_posted=None):
    """17110 billed $200.00. The first payer paid nothing and put all of it on the patient as PR-`reason` (96: not covered;
    204: not covered under the current plan). The patient paid $200.00, and EMA holds a stray $`stray` contractual: EMA's
    credit is that stray amount."""
    cid, link, day = F.claim_id(n), F.link_no(n), svc.isoformat()
    remit(store, trace=f"88400{n}01", paid_on=(svc + dt.timedelta(days=12)).isoformat(), claims=[{"pcn": cid, "icn": f"PC{n}01", "lines": [
        ln("17110", 200, 0, [("PR", reason, 200)], svc=day)]}])
    rows = [charge(link, "17110", 200, svc=svc, contractual=stray, pat_paid=200),
            charge(F.link_no(99), cpt="99212", patient=3, svc=svc, posted=svc + dt.timedelta(days=60), status="Payment Pending")]
    load(store, lg, tmp_path, rows, [F.ar_row(claim=cid, link=link, svc=svc, current=0, aging=svc + dt.timedelta(days=50))])
    return cid


@pytest.mark.parametrize("reason", ["96", "204"])
def test_c03_a_share_the_first_payer_put_on_the_patient_under_any_pr_reason_is_theirs_never_refunded(world, tmp_path, reason):
    """The checker's probe: PR-96 (and PR-204) put the whole $200.00 on the patient, who paid it. The patient paid no
    more than their share, so nobody is owed: the $50.00 credit is EMA's stray contractual, a posting to fix. It was sized
    a $200.00 refund to the patient, four times EMA's credit. On a leap day."""
    store, lg = world
    cid = patient_owed_claim(store, lg, tmp_path, n=51, svc=D(2024, 2, 29), reason=reason)
    run(store, today="2024-05-01")
    r, ev = credit_item(store, cid)
    assert ev["credit_cents"] == 5000, ev
    assert ev["by_835"]["patient_over_cents"] == 0 and ev["by_835"]["patient_share_cents"] == 20000, ev["by_835"]
    assert ev["by_835"]["posting_gap_cents"] == 5000 and ev["patient_over_cents"] == 0, ev
    assert (r["work_state"], r["state_rule"]) == ("work_now", "credit_posting_gap"), (r["state_rule"], r["state_basis"])
    assert "$200.00 more than their share" not in r["state_basis"] and (r["expected_value_cents"] or 0) == 0, r["state_basis"]


def test_c03_a_patients_refund_the_835s_read_above_emas_credit_keeps_todays_sizing(world, tmp_path):
    """Control for the cap: the first payer allowed $100.00 of $300.00, paid nothing and put $100.00 on the patient's
    deductible (PR-1); the patient paid $250.00. The 835s read $150.00 paid above the share, but EMA posted only $100.00 of
    the $200.00 contractual, so its credit is $50.00. A refund is never sized above EMA's credit from the 835s: the credit
    keeps today's sizing ($50.00) and words. Across a year end."""
    store, lg = world
    n, svc = 53, D(2025, 12, 31)
    cid, link, day = F.claim_id(n), F.link_no(n), svc.isoformat()
    remit(store, trace=f"88400{n}01", paid_on="2026-01-12", claims=[{"pcn": cid, "icn": f"PC{n}01", "lines": [
        ln("11102", 300, 0, [("CO", "45", 200), ("PR", "1", 100)], svc=day)]}])
    rows = [charge(link, "11102", 300, svc=svc, contractual=100, pat_paid=250),
            charge(F.link_no(99), cpt="99212", patient=3, svc=svc, posted=svc + dt.timedelta(days=60), status="Payment Pending")]
    load(store, lg, tmp_path, rows, [F.ar_row(claim=cid, link=link, svc=svc, current=0, aging=svc + dt.timedelta(days=50))])
    run(store, today="2026-03-15")
    r, ev = credit_item(store, cid)
    assert ev["credit_cents"] == 5000 and "by_835" not in ev, (sorted(ev), ev.get("by_835"))
    assert r["shortfall_cents"] == 5000 and r["state_rule"] == "credit_refund", (r["shortfall_cents"], r["state_rule"])


def test_a_change_to_these_rules_reanalyses_the_archive_on_both_hosts():
    """once.py holds detection rules (the takeback netting, the credit sizing, one item per piece of work): a change to it
    must change the rules version, as a change to detect.py does, or neither host analyses again after a deploy until new
    data arrives."""
    from remitwatch import detect
    assert "once.py" in detect.RULE_FILES
