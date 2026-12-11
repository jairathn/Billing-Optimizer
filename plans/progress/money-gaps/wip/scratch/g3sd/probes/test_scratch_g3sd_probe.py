"""Scratch probes for the review of the second-payer detection commits (never committed). Invented data only: the
builders of tests/test_detect_second_payer_more.py."""
from __future__ import annotations

import json

import pytest

from tests.test_detect_second_payer_more import (  # noqa: F401  (fixtures by name)
    CLAIM_SIG, D, F, ME, NAMESAKE, P, S, SEC, SUP, W, _env, adj, charge, claim_items, ema_claim, ema_medicare, first_payer,
    forced_conflict, late, medicare_crossed, other_claim, patient_paid, pay, remit, second_ar, second_paid, w)


def _show(w, label):
    rows = [(f["signal"], f["procedure_code"], f["work_state"], f["state_rule"], f["status"], f["payer_group"],
             (f["state_basis"] or "")[:160]) for f in w.items("COALESCE(stale,0)=0")]
    print("\n##", label)
    for r in rows:
        print("  ", r)
    return rows


# ---------------------------------------------------------------- P1: NEW1, the first payer's 835 dated after the A/R's status
@pytest.mark.parametrize("status", ["Rejected"])
def test_p1_first_payers_835_dated_after_the_reports_status(w, status):
    """EMA posted Blue Cross's EOB on May 4 (before its 835's payment date, May 9, an EFT that settles later); the claim
    to Cigna was sent and rejected; the A/R of May 8 shows it Rejected. Blue Cross's payment is the first payer's money:
    it must never close the claim to Cigna."""
    first_payer(w, 8, paid_on="2026-05-09")
    w.load(ema_claim(8, posted=D(2026, 5, 4)) + [late(D(2026, 5, 8))], second_ar(8, status))
    w.run("2026-05-10")
    got = _show(w, "p1 run 1")
    mine = [x for x in got if x[0] == CLAIM_SIG[status]]
    # a newer A/R (May 12) still shows the claim to Cigna Rejected
    w.load([late(D(2026, 5, 12))], second_ar(8, status, as_of=D(2026, 5, 12)))
    w.run("2026-05-14")
    got2 = _show(w, "p1 run 2")
    mine2 = [x for x in got2 if x[0] == CLAIM_SIG[status]]
    assert [x[2] for x in mine] == ["work_now"], mine
    assert [x[2] for x in mine2] == ["work_now"], mine2


# ---------------------------------------------------------------- P2: NEW1, the first payer reprocessed to the deductible
@pytest.mark.parametrize("status", ["Rejected", "Batched for Printing"])
def test_p2_first_payer_reprocessed_to_the_deductible_after_the_status(w, status):
    """Blue Cross reversed its Apr 1 payment on May 9 and reprocessed the claim with all of it on the deductible (paid $0,
    PR-1 $120): Cigna's share grew; the claim to Cigna is still Cigna's to answer, never settled by Blue Cross's move."""
    first_payer(w, 8)
    remit(w.s, trace=F.check_no(300), paid_on="2026-05-09", payer="BLUE CROSS TEST", claims=[
        {"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA", "status": "22",
         "lines": [(S, "99213", -150, -90, [("CO", "45", -30), ("PR", "2", -30)], {"allowed_cents": -12000})]},
        {"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA", "status": "1",
         "lines": [(S, "99213", 150, 0, [("CO", "45", 30), ("PR", "1", 120)], {"allowed_cents": 12000})]}])
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], second_ar(8, status))
    w.run("2026-05-10")
    got = _show(w, "p2")
    mine = [x for x in got if x[0] == CLAIM_SIG[status]]
    assert [x[2] for x in mine] == ["work_now"], mine


# ---------------------------------------------------------------- P3: SB13, EMA voided the code billed and charged the code paid
def test_p3_sb13_ema_voided_the_code_billed_and_charged_the_code_paid(w):
    lines = [(S, "99212", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000, "original_procedure_code": "99213"})]
    first_payer(w, 8, lines=lines)
    kk = dict(patient=2, secondary=SEC, primary=P["bcbs"])
    rows = [charge(F.link_no(8), cpt="99213", amount=150, **kk),
            charge(F.link_no(8), cpt="99213", amount=-150, posted=D(2026, 4, 2), status="Void", **kk),
            charge(F.link_no(8), cpt="99212", amount=150, posted=D(2026, 4, 2), **kk),
            pay(F.link_no(8), F.check_no(108), 90, cpt="99212", posted=D(2026, 4, 3), **kk),
            adj(F.link_no(8), "CO-45", 30, cpt="99212", posted=D(2026, 4, 3), contractual=True, **kk),
            late(D(2026, 5, 8))]
    w.load(rows, [F.ar_row(claim=F.claim_id(8), link=F.link_no(8), current=30, aging=D(2026, 4, 3), svc=D(2026, 3, 2), patient=2,
                           primary=P["bcbs"], secondary=SEC, cpt="99212")])
    print([tuple(r) for r in w.conn.execute("SELECT cpt, charges, ins_paid, contractual, balance, flags, status FROM ema_lines WHERE link=?",
                                             (F.link_no(8),))])
    w.run("2026-05-10")
    _show(w, "p3")
    f = w.items("signal = 'SECONDARY_NOT_BILLED'")
    ev = [json.loads(x["evidence"]) for x in f]
    print([(x["shortfall_cents"], x["title"]) for x in f], [(e.get("ema_wrote_off_share"), e.get("ema_balance_cents")) for e in ev])
    assert [x["shortfall_cents"] for x in f] == [3000]
    assert [e.get("ema_wrote_off_share") for e in ev] == [False], ev


# ---------------------------------------------------------------- P4: NEW1, the primary's own claim, its own payer paid before
def test_p4_the_primary_claim_in_the_print_batch_its_own_payer_paid_before_the_status(w):
    """The claim to Blue Cross as primary sits in EMA's print batch (May 8); Blue Cross's 835 paid it on Apr 1 (EMA never
    posted it). Before NEW1 the claim item closed on that payment; now it is dated from the status."""
    first_payer(w, 8)
    arr = [F.ar_row(claim=F.claim_id(8), link=F.link_no(8), coverage="Primary", status="Batched for Printing", current=150.0,
                    aging=D(2026, 5, 8), patient=2, svc=D(2026, 3, 2), cpt="99213", primary=P["bcbs"], secondary=SEC)]
    w.load(ema_claim(8, paid=None, co45=0) + [late(D(2026, 5, 8))], arr)
    w.run("2026-05-10")
    _show(w, "p4")


# ---------------------------------------------------------------- P3b: SB13 void line, a person billed it, Cigna paid in EMA
def _void_world(w):
    lines = [(S, "99212", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000, "original_procedure_code": "99213"})]
    first_payer(w, 8, lines=lines)
    kk = dict(patient=2, secondary=SEC, primary=P["bcbs"])
    rows = [charge(F.link_no(8), cpt="99213", amount=150, **kk),
            charge(F.link_no(8), cpt="99213", amount=-150, posted=D(2026, 4, 2), status="Void", **kk),
            charge(F.link_no(8), cpt="99212", amount=150, posted=D(2026, 4, 2), **kk),
            pay(F.link_no(8), F.check_no(108), 90, cpt="99212", posted=D(2026, 4, 3), **kk),
            adj(F.link_no(8), "CO-45", 30, cpt="99212", posted=D(2026, 4, 3), contractual=True, **kk),
            late(D(2026, 5, 8))]
    w.load(rows, [F.ar_row(claim=F.claim_id(8), link=F.link_no(8), current=30, aging=D(2026, 4, 3), svc=D(2026, 3, 2), patient=2,
                           primary=P["bcbs"], secondary=SEC, cpt="99212")])
    return kk


def test_p3b_sb13_void_line_billed_item_closes_on_cignas_ema_payment(w):
    from remitwatch import actions
    kk = _void_world(w)
    w.run("2026-05-10")
    fid = w.items("signal = 'SECONDARY_NOT_BILLED'")[0]["finding_id"]
    assert actions.apply_status(w.conn, fid, "appealed", "Billed: Cigna", None, "Biller One")
    w.conn.commit()
    w.load([pay(F.link_no(8), "CIGNA-8", 30, cpt="99212", posted=D(2026, 5, 20), payer=SEC, **kk), late(D(2026, 5, 22))])
    w.run("2026-05-25")
    f = w.items("finding_id = ?", fid)[0]
    print("\n## p3b", f["status"], f["work_state"], f["state_rule"], f["recovered_cents"], (f["state_basis"] or "")[:200])
    assert (f["status"], f["recovered_cents"]) == ("resolved", 3000), (f["status"], f["work_state"], f["state_rule"], f["recovered_cents"])


# ---------------------------------------------------------------- P5: the builder's deductible case, which rule and basis
@pytest.mark.parametrize("status", ["Rejected", "Batched for Printing"])
def test_p5_deductible_case_rule(w, status):
    first_payer(w, 8, lines=[(S, "99213", 150, 0, [("CO", "45", 30), ("PR", "1", 120)], {"allowed_cents": 12000})])
    w.load(ema_claim(8, paid=None) + [late(D(2026, 5, 8))], second_ar(8, status, lines=(("99213", 120.0),)))
    w.run("2026-05-10")
    _show(w, "p5 deductible only")


# ---------------------------------------------------------------- P6: NEW1, the first payer's payment only in EMA (a paper check)
@pytest.mark.parametrize("status", ["Rejected", "Batched for Printing"])
def test_p6_first_payers_payment_only_in_ema_never_shows_the_second_payers_claim_paid(w, status):
    """As the builder's EMA test, with Blue Cross's payment on a paper check EMA posted (no 835 at all): the person marked
    the claim to Cigna sent, the patient then paid the $30 share. EMA's posting of Blue Cross's $90 is no proof Cigna paid."""
    from remitwatch import actions
    w.load(ema_claim(8, check="PAPER-8") + [late(D(2026, 5, 8))], second_ar(8, status))
    w.run("2026-05-10")
    f = w.items("signal = ?", CLAIM_SIG[status])
    _show(w, "p6 day one")
    assert [x["work_state"] for x in f] == ["work_now"]
    assert actions.apply_status(w.conn, f[0]["finding_id"], "appealed", "Sent to Cigna", None, "Biller One",
                                at="2026-05-10T15:00:00+00:00")
    w.conn.commit()
    w.load([patient_paid(8, 3000, posted=D(2026, 5, 12), primary=P["bcbs"], secondary=SEC), late(D(2026, 5, 12))])
    w.run("2026-05-14")
    got = _show(w, "p6 after the patient paid")
    f = w.items("finding_id = ?", f[0]["finding_id"])[0]
    assert "BLUE CROSS" not in (f["state_basis"] or "").upper() and "mark it paid" not in (f["state_basis"] or "").lower(), f["state_basis"]


@pytest.mark.parametrize("status", ["Rejected", "Batched for Printing"])
def test_p6b_first_payers_payment_only_in_ema_nobody_worked_it(w, status):
    """The same with nobody marking the claim to Cigna: the patient paid the $30 share. The claim to Cigna is never closed
    as paid on Blue Cross's EMA posting."""
    w.load(ema_claim(8, check="PAPER-8") + [late(D(2026, 5, 8))], second_ar(8, status))
    w.run("2026-05-10")
    w.load([patient_paid(8, 3000, posted=D(2026, 5, 12), primary=P["bcbs"], secondary=SEC), late(D(2026, 5, 12))])
    w.run("2026-05-14")
    got = _show(w, "p6b after the patient paid")
    mine = [x for x in got if x[0] == CLAIM_SIG[status]]
    assert all("BLUE CROSS" not in x[6].upper() for x in mine), mine


@pytest.mark.parametrize("status", ["Rejected", "Batched for Printing"])
def test_p6c_first_payers_835_and_patient_paid_nobody_worked_it(w, status):
    """The builder's case (Blue Cross's 835 and its EMA posting) with nobody marking the claim: the patient paid the share."""
    first_payer(w, 8)
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], second_ar(8, status))
    w.run("2026-05-10")
    w.load([patient_paid(8, 3000, posted=D(2026, 5, 12), primary=P["bcbs"], secondary=SEC), late(D(2026, 5, 12))])
    w.run("2026-05-14")
    got = _show(w, "p6c after the patient paid")
    mine = [x for x in got if x[0] == CLAIM_SIG[status]]
    assert all("BLUE CROSS" not in x[6].upper() for x in mine), mine


# ---------------------------------------------------------------- P7: SB9's natural case, what the audit says
def test_p7_sb9_natural_case_audit(w):
    first_payer(w, 28, trace=F.check_no(108), last=ME[0], first=ME[1])
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [F.ar_row(claim=F.claim_id(8), link=F.link_no(8), status="Payment Pending", current=30,
                                                          aging=D(2026, 4, 3), svc=D(2026, 3, 2), patient=2, primary=P["bcbs"], secondary=SEC)])
    w.run("2026-05-10")
    print("\n## p7 snb", w.snb())
    print("## p7 audit", w.audit("2026-05-10"))


# ---------------------------------------------------------------- P8: SB18 with EMA posting both payments of the group
def test_p8_sb18_ema_posted_both_payments(w):
    first_payer(w, 8)
    first_payer(w, 8, paid_on="2026-04-10", payer="ANTHEM BLUE CROSS TEST", trace=F.check_no(408))
    kk = dict(patient=2, secondary=SEC, primary=P["bcbs"])
    w.load(ema_claim(8) + [pay(F.link_no(8), F.check_no(408), 90, posted=D(2026, 4, 12), **kk), late(D(2026, 5, 18))],
           [F.ar_row(claim=F.claim_id(8), link=F.link_no(8), status="Payment Pending", current=-60, aging=D(2026, 4, 12),
                     svc=D(2026, 3, 2), patient=2, primary=P["bcbs"], secondary=SEC)])
    print([tuple(r) for r in w.conn.execute("SELECT cpt, charges, ins_paid, contractual, balance FROM ema_lines WHERE link=?", (F.link_no(8),))])
    w.run("2026-05-20")
    _show(w, "p8")
    f = w.items("signal = 'SECONDARY_NOT_BILLED'")
    print([(x["shortfall_cents"], x["title"]) for x in f])


# ---------------------------------------------------------------- P9: the builder's case: Cigna paid before the status: what the item says
def test_p9_what_the_item_says_when_the_second_payer_paid_before_the_status(w):
    from remitwatch import story as st_
    first_payer(w, 8)
    second_paid(w, 8, 30, on="2026-04-20")
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], second_ar(8, "Batched for Printing"))
    w.run("2026-05-10")
    f = w.items("signal = 'NOT_SENT'")[0]
    print("\n## p9 basis:", f["state_basis"])
    print("## p9 hint:", f.get("hint"))
    print("## p9 title:", f["title"])
    _show(w, "p9")
