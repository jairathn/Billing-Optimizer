"""Review probes (scratch, never committed): cases the review doubts, run on the file store, the compact store and its image.
Each test prints what the audit counted; asserts say what is right by the money."""
from __future__ import annotations

import datetime as dt

import pytest

from tests import ema_fixtures as F
import tests.test_guard_unposted_claims as G
from tests.test_audit_unposted_more import (  # noqa: F401
    OTHER, TODAY, World, _env, big_check, c4, frame, gap, held, items, lk, moved, observe, one_run, to_post_of, world,
)

D = dt.date


def show(tag, o, w=None):
    print(f"\n[{tag}] items={o.get('items')} gaps={o['gaps']} lines={held(o)} row={o['row']} elsewhere={o['elsewhere']}"
          + (f" c4={c4(w)}" if w is not None else ""))


# ------------------------------------------------------------------ P1: NP12, a big check with a vendor fee, one bill unlinked
def test_p1_np12_a_small_fee_on_a_big_check_with_one_bill_not_linked(world, monkeypatch):
    """The $10,000 check of big_check with a $40 vendor fee (PLB CS naming no claim) that EMA posted as the deposit, $40
    short on claim 200. One bill of the check (219) has its link in conflict, so the audit trusts no link for the payment
    and reads no K8 (no fee explained). Right by the money: the $40 never arrived; nothing to post."""
    w = world
    rows, pcns = [], []
    big_check(w.s, rows, pcns, fee=40)
    frame(w.s, rows, pcns)
    G.load(w.s, w.lg, w.tmp, rows, G.pairs(*sorted(set(pcns))))
    w.s.conn.execute("UPDATE ema_link_map SET conflict = 1 WHERE bill = ?", (F.claim_id(219)[:-4],))
    w.s.conn.commit()
    G.run(w.s, today=TODAY)
    o = observe(w, TODAY, monkeypatch)
    o["items"] = items(w)
    show("P1", o, w)
    assert o["gaps"] == [], "the vendor's fee is counted as money to post"


# ------------------------------------------------------------------ P2: NP7, two payers, EMA's payer group matches neither 835
def two_payers_group_mismatch(s, rows, pcns, *, ema_payer="Medicare Test Region"):
    """Payer A (BLUE CROSS TEST) paid claim 11 $100 on paper number PAPER0779 (18 Mar); payer B (OTHERPLAN HEALTH) paid
    claim 12 $70 under the same number (26 Mar). EMA posted A's $100 on claim 11 under the number, naming a payer whose
    group is neither 835's (`ema_payer`). B's $70 was never posted: money to post."""
    a = G.remit(s, trace="PAPER0779", paid_on="2026-03-18", method="CHK",
                claims=[{"pcn": F.claim_id(11), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]}])
    b = G.remit(s, trace="PAPER0779", paid_on="2026-03-26", method="CHK", payer=OTHER,
                claims=[{"pcn": F.claim_id(12), "lines": [G.ln("99213", 150, 70, [("CO", "45", 80)])]}])
    rows += [G.charge(F.link_no(11), primary=ema_payer), G.charge(F.link_no(12), status="Payment Pending"),
             G.pay(F.link_no(11), "PAPER0779", 100, posted=D(2026, 3, 22), payer=ema_payer, primary=ema_payer)]
    pcns += [11, 12]
    return {"a": a, "b": b}


@pytest.mark.parametrize("ema_payer", ["Medicare Test Region", "Blue Cross Test Plan"], ids=["mismatch", "control"])
def test_p2_np7_two_payers_one_number_ema_payer_group_matches_neither(world, monkeypatch, ema_payer):
    o = one_run(world, monkeypatch, lambda s, r, p: two_payers_group_mismatch(s, r, p, ema_payer=ema_payer))
    tk = world.s.conn.execute("SELECT trace_key, payer_group FROM ema_checks WHERE check_no = 'PAPER0779'").fetchall()
    print("ema_checks:", tk, "tks:", o["tks"])
    show("P2 " + ema_payer, o, world)
    assert [(g[0], g[2]) for g in o["gaps"]] == [(lk(12), 7000)], "claim 12's $70 is never posted: money to post"


# ------------------------------------------------------------------ P3: NP8 (3), an informational remittance of a reversal only
def informational_reversal_only(s, rows, pcns, *, plb=(("CS", "ADJ 0002", 10),)):
    """The administrator's NON remittance reports only claim 72 reversed (-$50): no money moved. The plan's own check paid
    bill 72 $100 and EMA posted $50 of it: $50 to post."""
    G.remit(s, trace="ADMIN0043", paid_on="2026-03-20", payer=OTHER, method="NON", deposit=0, plb=list(plb),
            claims=[{"pcn": F.claim_id(72), "status": "22", "lines": [G.ln("99214", 400, -50, [("CO", "45", -350)])]}])
    out = G.remit(s, trace="880000072", paid_on="2026-03-22",
                  claims=[{"pcn": F.claim_id(72), "lines": [G.ln("99214", 400, 100, [("CO", "45", 300)])]}])
    rows += [G.charge(F.link_no(72), cpt="99214", amount=400),
             G.pay(F.link_no(72), "880000072", 50, cpt="99214", posted=D(2026, 3, 26))]
    pcns += [72]
    return {"short": out}


@pytest.mark.parametrize("plb", [(("CS", "ADJ 0002", 10),), ()], ids=["cs", "no_plb"])
def test_p3_np8_3_an_informational_reversal_alone_never_hides_the_bills_short_posting(world, monkeypatch, plb):
    o = one_run(world, monkeypatch, lambda s, r, p: informational_reversal_only(s, r, p, plb=plb))
    show("P3", o, world)
    assert [(k, c) for k, c, _h in held(o)] == [(lk(72, cpt="99214"), 5000)], "the informational reversal hides $50"


# ------------------------------------------------------------------ P5: NP7, one payer used the number in two years, both in the span
def same_payer_two_years(s, rows, pcns, *, posted_old=True):
    """BLUE CROSS TEST used paper number PAPER0880 twice inside the span: 9 Mar 2026 (claim 15, $100) and 20 Apr 2026
    (claim 16, $70). EMA posted the older check only (or, with posted_old False, the newer only). The other is money to post."""
    a = G.remit(s, trace="PAPER0880", paid_on="2026-03-09", method="CHK",
                claims=[{"pcn": F.claim_id(15), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]}])
    b = G.remit(s, trace="PAPER0880", paid_on="2026-03-30", method="CHK",
                claims=[{"pcn": F.claim_id(16), "lines": [G.ln("99213", 150, 70, [("CO", "45", 80)])]}])
    if posted_old:
        rows += [G.charge(F.link_no(15)), G.charge(F.link_no(16), status="Payment Pending"),
                 G.pay(F.link_no(15), "PAPER0880", 100, posted=D(2026, 3, 12))]
    else:
        rows += [G.charge(F.link_no(15), status="Payment Pending"), G.charge(F.link_no(16)),
                 G.pay(F.link_no(16), "PAPER0880", 70, posted=D(2026, 4, 2))]
    pcns += [15, 16]
    return {"a": a, "b": b}


@pytest.mark.parametrize("posted_old", [True, False], ids=["older_posted", "newer_posted"])
def test_p5_np7_one_payer_one_number_two_checks_in_the_span(world, monkeypatch, posted_old):
    o = one_run(world, monkeypatch, lambda s, r, p: same_payer_two_years(s, r, p, posted_old=posted_old))
    show("P5 " + str(posted_old), o, world)
    want = (16, 7000) if posted_old else (15, 10000)
    assert [(g[0], g[2]) for g in o["gaps"]] + [(k, c) for k, c, h in held(o) if h == "listed"] == [(lk(want[0]), want[1])]


# ------------------------------------------------------------------ P7: NP8 (3) review, the ledger gave EMA's check to the NON copy
def non_copy_first(s, rows, pcns):
    """The world of test_np8_3_a_remittance_that_moved_no_money_is_no_part_of_a_check_judged_whole, with the NON copy written
    first: same payer, same number, same day, so the ledger's tie-break (the lower transaction key) gives EMA's check to the
    copy, not to the funded 835. EMA posted the funded check in full ($150, all on claim 91): claim 92's $50 is a posting to
    move, never money to post."""
    out = {"copy": G.remit(s, trace="880000191", paid_on="2026-03-20", method="NON", deposit=0,
                           claims=[{"pcn": F.claim_id(193), "lines": [G.ln("99213", 150, 80, [("CO", "45", 70)])]}]),
           "funded": G.remit(s, trace="880000191", paid_on="2026-03-20",
                             claims=[{"pcn": F.claim_id(191), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]},
                                     {"pcn": F.claim_id(192), "lines": [G.ln("99212", 120, 50, [("CO", "45", 70)])]}])}
    rows += [G.charge(F.link_no(191)), G.charge(F.link_no(192), cpt="99212", amount=120),
             G.pay(F.link_no(191), "880000191", 150, posted=D(2026, 3, 24))]
    pcns += [191, 192]
    return out


def test_p7_np8_3_the_ledger_gave_emas_check_to_the_non_copy(world, monkeypatch):
    o = one_run(world, monkeypatch, non_copy_first)
    tk = world.s.conn.execute("SELECT trace_key FROM ema_checks WHERE check_no = '880000191'").fetchone()[0]
    print("trace_key is the copy:", tk == o["tks"]["copy"], "funded:", tk == o["tks"]["funded"])
    show("P7", o, world)
    assert o["gaps"] == [] and o["lines"] == [], "claim 192's $50 is a posting to move"


# ------------------------------------------------------------------ P8: NP8 (3), the same payer's NON copy under the funded number
def same_number_copy_first(s, rows, pcns):
    """The same payer sent a NON copy of its own payment under the payment's own number, the same day, and the copy comes
    first (the ledger's tie-break gives it EMA's check). EMA posted the $90 on claim 171: nothing to post, nothing moved."""
    out = {"copy": G.remit(s, trace="880000171", paid_on="2026-03-21", method="NON", deposit=0,
                           claims=[{"pcn": F.claim_id(171), "lines": [G.ln("99213", 150, 90, [("CO", "45", 60)])]}]),
           "funded": G.remit(s, trace="880000171", paid_on="2026-03-21",
                             claims=[{"pcn": F.claim_id(171), "lines": [G.ln("99213", 150, 90, [("CO", "45", 60)])]}])}
    rows += [G.charge(F.link_no(171)), G.pay(F.link_no(171), "880000171", 90, posted=D(2026, 3, 25))]
    pcns += [171]
    return out


def test_p8_np8_3_the_same_payers_copy_under_the_funded_number_matched_first(world, monkeypatch):
    o = one_run(world, monkeypatch, same_number_copy_first)
    tk = world.s.conn.execute("SELECT trace_key FROM ema_checks WHERE check_no = '880000171'").fetchone()[0]
    print("trace_key is the copy:", tk == o["tks"]["copy"])
    show("P8", o, world)
    assert o["gaps"] == [] and o["lines"] == [] and not moved(o)[0], "no money to post"



def test_p2b_np7_a_realistic_spelling_humana_and_humana_gold_plus(world, monkeypatch):
    """P2 with the two vocabularies of one company: the 835 names the payer HUMANA (group Humana), EMA names its MA plan
    Humana Gold Plus (Humana Medicare Advantage); OTHERPLAN HEALTH used the same paper number later and was never posted."""
    def build(s, rows, pcns):
        a = G.remit(s, trace="PAPER0781", paid_on="2026-03-18", method="CHK", payer="HUMANA",
                    claims=[{"pcn": F.claim_id(17), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]}])
        b = G.remit(s, trace="PAPER0781", paid_on="2026-03-26", method="CHK", payer=OTHER,
                    claims=[{"pcn": F.claim_id(18), "lines": [G.ln("99213", 150, 70, [("CO", "45", 80)])]}])
        rows += [G.charge(F.link_no(17), primary="Humana Gold Plus"), G.charge(F.link_no(18), status="Payment Pending"),
                 G.pay(F.link_no(17), "PAPER0781", 100, posted=D(2026, 3, 22), payer="Humana Gold Plus", primary="Humana Gold Plus")]
        pcns += [17, 18]
        return {"a": a, "b": b}
    o = one_run(world, monkeypatch, build)
    show("P2b", o, world)
    assert [(g[0], g[2]) for g in o["gaps"]] == [(lk(18), 7000)], "claim 18's $70 is never posted: money to post"


# ------------------------------------------------------------------ P9: NP8 (4), a takeback of a payment made before the span
def takeback_of_a_payment_before_the_span(s, rows, pcns):
    """Bill 86 (no EMA line): paid $100 on 20 Feb 2026, before Production's first posting (8 Mar: counted unchecked); taken
    back on 25 Mar by a WO naming claim 86 on a check EMA posted (bill 87's); paid $100 again on 20 Mar by a check EMA never
    posted. EMA holds nothing of bill 86: the $100 the payer finally kept is to post."""
    G.remit(s, trace="880000186", paid_on="2026-02-20",
            claims=[{"pcn": F.claim_id(86), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]}])
    again = G.remit(s, trace="880000286", paid_on="2026-03-20",
                    claims=[{"pcn": F.claim_id(86), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]}])
    G.remit(s, trace="880000087", paid_on="2026-03-25", plb=[("WO", F.claim_id(86), 100)],
            claims=[{"pcn": F.claim_id(87), "lines": [G.ln("99214", 400, 300, [("CO", "45", 100)])]}])
    rows += [G.charge(F.link_no(87), cpt="99214", amount=400),
             G.pay(F.link_no(87), "880000087", 300, cpt="99214", posted=D(2026, 3, 28))]
    pcns += [87]
    return {"again": again}


def test_p9_np8_4_a_takeback_of_a_payment_before_the_span_on_a_bill_with_no_ema_line(world, monkeypatch):
    o = one_run(world, monkeypatch, takeback_of_a_payment_before_the_span)
    show("P9", o, world)
    assert to_post_of(o, 86) == [(lk(86), 10000)], "the $100 paid again is to post"


def test_p9b_the_same_on_a_bill_ema_has_a_line_for(world, monkeypatch):
    """P9 with EMA's charge for bill 86 (nothing paid on it, the A/R pairs it): the comparison of a bill with lines."""
    def build(s, rows, pcns):
        out = takeback_of_a_payment_before_the_span(s, rows, pcns)
        rows += [G.charge(F.link_no(86), status="Payment Pending")]
        pcns += [86]
        return out
    o = one_run(world, monkeypatch, build)
    show("P9b", o, world)
    assert to_post_of(o, 86) == [(lk(86), 10000)], "the $100 paid again is to post"


def test_p2c_np7_invented_names_company_on_the_835_and_its_ma_plan_in_ema(world, monkeypatch):
    """P2 with invented names: the 835 names BLUE CROSS TEST (family '=anthem / bcbs'); EMA posted its check under the plan
    'Blue Cross Test Medicare Advantage' (family 'anthem|ma'); OTHERPLAN HEALTH used the number later and was never posted."""
    ema = "Blue Cross Test Medicare Advantage"
    o = one_run(world, monkeypatch, lambda s, r, p: two_payers_group_mismatch(s, r, p, ema_payer=ema))
    show("P2c", o, world)
    assert [(g[0], g[2]) for g in o["gaps"]] == [(lk(12), 7000)], "claim 12's $70 is never posted: money to post"
