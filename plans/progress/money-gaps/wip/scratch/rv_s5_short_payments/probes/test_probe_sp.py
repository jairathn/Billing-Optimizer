"""Reviewer's probes of the short-payment audit fixes (short_payments-1 and -2). Invented data only.

Each probe builds a world, reads the audit with no item, runs the real detection, and reads the audit again. Run it from
the worktree's root with RW_REPO set to that root.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.environ.get("RW_REPO") or os.getcwd())

import tests.conftest  # noqa: E402,F401  (the suite's settings)
from tests.conftest import _no_live_ai, _own_scratch_folder  # noqa: E402,F401
from remitwatch.detect import Detector  # noqa: E402
from tests.test_audit_money_rules import (SP_PAID, SP_SVC, SP_TODAY, _env, _plan_line,  # noqa: E402,F401
                                          _short_gaps, _sent_837, audit, gaps, kind, usual)
from tests.test_selfcheck import remit  # noqa: E402

RATE_ITEMS = ("UNDERPAID_VS_OWN_RATE", "SECOND_RATE", "PROVIDER_RATE_GAP", "OLD_FEE_SCHEDULE", "MPPR_EXCESS")
MD, NP = "1111111116", "2222222224"


def _detect(kind) -> None:
    Detector(kind.store, "review-probe", today=SP_TODAY).run()
    kind.reopen()


def _items(c) -> list[tuple]:
    return sorted((tuple(r) for r in c.execute(f"""SELECT signal, patient_control_number, shortfall_cents, work_state, status
                                FROM findings WHERE signal IN ({','.join('?' * len(RATE_ITEMS))}) AND COALESCE(stale, 0) = 0""",
                                                RATE_ITEMS)), key=lambda x: (x[0], str(x[1])))


def _row(kind) -> dict:
    kind.reopen()
    r = audit(kind.conn, SP_TODAY)["rows"]["short_payments"]
    return {k: r.get(k) for k in ("listed_n", "listed_cents", "listed_owner_n", "listed_owner_cents", "gap_n", "gap_cents",
                                  "thin_rate_n", "thin_rate_cents")}


def _visit(c, n, code, paid, *, npi=None, group=None, state=None, allowed=None, adj=None, svc=SP_SVC, paid_on=SP_PAID,
           payer="TESTCARE HEALTH", payer_id="TC001", cfi="CI", charge=250) -> str:
    pcn = f"ZZ00T{n:04d}C001"
    al = paid if allowed is None else allowed
    adj = adj if adj is not None else [("CO", "45", round(charge - al, 2))]
    extra = {} if allowed is None else {"allowed": allowed}
    lk = remit(c, paid_on, pcn, [(code, charge, paid, adj, svc, extra)], npi=npi, payer=payer, payer_id=payer_id, cfi=cfi)[0]
    if group:
        c.execute("UPDATE claims SET group_number = ? WHERE claim_key = (SELECT claim_key FROM lines WHERE line_key = ?)",
                  (group, lk))
    if state:
        from remitwatch import x12_837
        x12_837.ensure_schema(c)
        c.execute("""INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, payer_name,
                     payer_id, facility_name, facility_state, billing_state) VALUES (?,?,?,?,?,?,?,?,?)""",
                  (f"K837-{pcn}", pcn, svc, "1", payer, payer_id, "TEST OFFICE", state, "KY"))
    c.commit()
    return lk


def _type_clinicians(c, start=9000) -> None:
    """Medicare's payments type the two invented clinicians: the physician's 99213 and 99214 at $100 and $140, the PA's at
    85 percent."""
    n = start
    for npi, share in ((MD, 1.0), (NP, 0.85)):
        for code, amt in (("99213", 100), ("99214", 140)):
            for _ in range(5):
                _visit(c, n, code, round(amt * share, 2), npi=npi, payer="MEDICARE", payer_id="MED01", cfi="MB",
                       svc="2026-02-01", paid_on="2026-02-05")
                n += 1


# ===================================================================== SP1: a group whose PA visits make its "own amounts"
def test_p1_a_group_read_apart_on_its_pa_visits_hides_a_physicians_short_visit(kind):
    """The payer's rates: 99213 $120, 99214 $170, its PAs paid 85% ($102, $144.50), Medicare's payments typing the
    clinicians. An employer group's visits are mostly its PA's (seven of ten of each code at 85%), three of each the
    physician's at the payer's rate. Detection reads the group's own amounts on its physicians' lines only: they agree
    with the payer's, so the group is no schedule of its own, and the physician's visit of the group allowed $110 is $10
    short of $120 (Work now). The audit reads the group's own amounts on every line, the PA's 85% among them: two codes
    differ, it reads the group apart, holds the visit to $102 and drops it."""
    c = kind.conn
    _type_clinicians(c)
    n = 1000
    for code, full in (("99213", 120), ("99214", 170)):
        for _ in range(60):
            _visit(c, n, code, full, npi=MD, svc="2026-02-01", paid_on="2026-02-05"); n += 1
        for _ in range(10):
            _visit(c, n, code, round(full * 0.85, 2), npi=NP, svc="2026-02-01", paid_on="2026-02-05"); n += 1
        for _ in range(7):
            _visit(c, n, code, round(full * 0.85, 2), npi=NP, group="BIG777"); n += 1
        for _ in range(3):
            _visit(c, n, code, full, npi=MD, group="BIG777"); n += 1
    _visit(c, 31, "99213", 110, npi=MD, group="BIG777")
    before = _row(kind)
    _detect(kind)
    items = _items(kind.conn)
    after = _row(kind)
    print("P1", kind.kind, "before", before, "items", items, "after", after)
    assert ("UNDERPAID_VS_OWN_RATE", "ZZ00T0031C001", 1000, "work_now", "open") in items, items
    assert (before["gap_n"], before["gap_cents"]) == (1, 1000), before
    assert (after["listed_n"], after["listed_cents"]) == (1, 1000), after


# ===================================================================== SP1: K12 read without the lines on the deductible
def test_p2_a_products_own_amount_counts_its_lines_on_the_deductible_as_detection_does(kind):
    """Eighty visits in Kentucky's offices allowed $120. In Indiana's offices one visit allowed $108 and paid it, and two
    allowed $108 and paid nothing (all of it on the deductible): three lines of the product there, all at $108. Detection's
    test of a product's own amount (K12) counts every line allowed above zero: the paid visit is at its product's own
    amount, no item. The audit reads the product's lines from the paid ones only (SHORT_PAY_SQL): one line, too few, and
    the $12 is counted as money on the table, a gap nobody should work."""
    c = kind.conn
    for i in range(80):
        _plan_line(c, 400 + i, 120, paid_on="2026-02-05", svc="2026-02-01", state="KY")
    _plan_line(c, 31, 108, state="IN")
    for n in (32, 33):
        _visit(c, n, "99213", 0, allowed=108, adj=[("PR", "1", 108), ("CO", "45", 142)], state="IN")
    before = _row(kind)
    _detect(kind)
    items = _items(kind.conn)
    after = _row(kind)
    print("P2", kind.kind, "before", before, "items", items, "after", after)
    assert items == [], items
    assert (before["gap_n"], before["gap_cents"]) == (0, 0), before


# ===================================================================== SP1: the routine-rate guard reads a plan read apart
def test_p3_the_routine_rate_guard_reads_the_payers_lines_as_detection_does(kind):
    """The payer's rates in Kentucky's offices: 99213 $120 and 99214 $170 on 120 visits each. An employer group pays its own
    schedule in Indiana's offices ($108 and $150 on eleven visits each): read apart by detection and by the audit. One
    visit of no group in Indiana's offices allowed $108: detection measures it by the payer's lines less the group's
    ($108 on one line: no routine-rate question), and the product in Indiana (the group's visits and it) pays $108 on
    every line: its own amount (K12), no item. The audit's routine-rate guard counts the group's eleven visits as the
    payer's own $108 lines and keeps the $12 in the money, a gap nobody should work."""
    c = kind.conn
    n = 1000
    for code, full in (("99213", 120), ("99214", 170)):
        for _ in range(120):
            _visit(c, n, code, full, state="KY", svc="2026-02-01", paid_on="2026-02-05"); n += 1
    for code, own in (("99213", 108), ("99214", 150)):
        for _ in range(11):
            _visit(c, n, code, own, group="BIG888", state="IN"); n += 1
    _visit(c, 31, "99213", 108, state="IN")
    before = _row(kind)
    _detect(kind)
    items = _items(kind.conn)
    after = _row(kind)
    print("P3", kind.kind, "before", before, "items", items, "after", after)
    assert items == [], items
    assert (before["gap_n"], before["gap_cents"]) == (0, 0), before


# ===================================================================== SP2: a claim the payer split on one remittance (MA15)
BILL = "ZZ00T0991"
LATER = "2026-05-20"
L59 = {"mods": '["59"]'}
A_LINE = ("11402", 250, 100, [("CO", "45", 150)], SP_SVC)
B_DENIED = ("11402", 250, 0, [("CO", "16", 250)], SP_SVC, L59)
B_PAID_75 = ("11402", 250, 75, [("CO", "45", 175)], SP_SVC, L59)


def _second_claim(c, line_key: str, pcn: str, lines: list) -> list[str]:
    """Another claim (CLP) of the same claim id on the same remittance as `line_key`'s: the payer split the claim (MA15)."""
    tk, trace, paid_on = c.execute("""SELECT l.transaction_key, t.trace_number, l.payment_date FROM lines l
                                      JOIN transactions t ON t.transaction_key = l.transaction_key WHERE l.line_key = ?""",
                                   (line_key,)).fetchone()
    ck = f"{tk}-C1"
    cents = lambda v: int(round(v * 100))  # noqa: E731
    c.execute("""INSERT INTO claims (claim_key, transaction_key, patient_control_number, claim_status_code, charge_cents, paid_cents,
                 claim_filing_indicator, payer_name, payer_id, payment_date, trace_number, statement_from, statement_to)
                 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
              (ck, tk, pcn, "1", sum(cents(x[1]) for x in lines), sum(cents(x[2]) for x in lines), "CI", "TESTCARE HEALTH",
               "TC001", paid_on, trace, SP_SVC, SP_SVC))
    keys = []
    for j, x in enumerate(lines):
        lk = f"{ck}-L{j}"
        extra = x[5] if len(x) > 5 else {}
        c.execute("""INSERT INTO lines (line_key, claim_key, transaction_key, procedure_code, charge_cents, paid_cents, allowed_cents,
                     paid_units, service_date, patient_control_number, claim_status_code, payer_name, payer_id, payment_date,
                     modifiers) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (lk, ck, tk, x[0], cents(x[1]), cents(x[2]), cents(x[2]) if x[2] else None, 1, x[4], pcn, "1",
                   "TESTCARE HEALTH", "TC001", paid_on, extra.get("mods")))
        for g, r, a in x[3]:
            c.execute("""INSERT INTO adjustments (transaction_key, claim_key, line_key, level, group_code, reason_code, amount_cents)
                         VALUES (?,?,?,?,?,?,?)""", (tk, ck, lk, "line", g, r, cents(a)))
        keys.append(lk)
    for k in (ck, c.execute("SELECT claim_key FROM lines WHERE line_key = ?", (line_key,)).fetchone()[0]):
        c.execute("INSERT INTO remarks (transaction_key, claim_key, line_key, level, qualifier, code) VALUES (?,?,?,?,?,?)",
                  (tk, k, None, "claim", "MOA", "MA15"))
    c.commit()
    return keys


def _item_of(c, line_key: str):
    r = c.execute("SELECT signal, shortfall_cents, work_state, status, state_basis FROM findings WHERE line_key = ? "
                  "AND signal = 'UNDERPAID_VS_OWN_RATE' AND COALESCE(stale, 0) = 0", (line_key,)).fetchone()
    return tuple(r) if r else None


@pytest.mark.parametrize("with_837", [False, True])
def test_p4_a_second_lesion_split_onto_a_claim_of_its_own_then_paid_never_makes_up_the_first(kind, with_837):
    """The payer split bill 991's claim on its first remittance (MA15): the first excision on one claim, allowed $100
    against its $150 ($50 short), the second lesion (11402-59) on the other, denied. Later it pays the second lesion $75
    alone. The $75 is the second lesion's: the first stays $50 short."""
    c = kind.conn
    usual(c, code="11402", paid=150, charge=250, n=25)
    a = remit(c, SP_PAID, BILL + "C001", [A_LINE])[0]
    _second_claim(c, a, BILL + "C001", [B_DENIED])
    remit(c, LATER, BILL + "C001", [B_PAID_75])
    if with_837:
        _sent_837(c, "K837-991", BILL + "C001", SP_SVC, [("11402", 250), ("11402", 250)])
    got, lines = _short_gaps(kind)
    _detect(kind)
    item = _item_of(kind.conn, a)
    after = _row(kind)
    print("P4", kind.kind, with_837, "before", got, lines, "item", item, "after", after)
    assert got == (1, 5000), (got, lines, item)


def test_p5_a_first_lesion_answered_alone_while_the_claim_file_billed_three(kind):
    """The claim file billed three excisions of one size (11402, 11402-59, 11402-XS). The payer answered the first alone
    on one remittance ($100 against $150, $50 short), and the other two on a later one: the second paid $75, the third
    denied. Two of three lesions paid: the states keep the first lesion's item open (paid_proof: the claim file billed the
    code three times and only two are paid). The $75 is the second lesion's."""
    c = kind.conn
    usual(c, code="11402", paid=150, charge=250, n=25)
    a = remit(c, SP_PAID, BILL + "C001", [A_LINE])[0]
    remit(c, LATER, BILL + "C001", [B_PAID_75, ("11402", 250, 0, [("CO", "16", 250)], SP_SVC, {"mods": '["XS"]'})])
    _sent_837(c, "K837-991", BILL + "C001", SP_SVC, [("11402", 250), ("11402", 250), ("11402", 250)])
    got, lines = _short_gaps(kind)
    _detect(kind)
    item = _item_of(kind.conn, a)
    after = _row(kind)
    print("P5", kind.kind, "before", got, lines, "item", item, "after", after)
    assert got == (1, 5000), (got, lines, item)


# ===================================================================== causation checks (monkeypatched rules)
def test_p1_cause_the_read_apart_test(kind, monkeypatch):
    """P1's world with the audit's read-apart test switched off: the $10 comes back as a gap."""
    import remitwatch.selfcheck as sc
    monkeypatch.setattr(sc, "_read_apart", lambda *a, **k: False)
    c = kind.conn
    _type_clinicians(c)
    n = 1000
    for code, full in (("99213", 120), ("99214", 170)):
        for _ in range(60):
            _visit(c, n, code, full, npi=MD, svc="2026-02-01", paid_on="2026-02-05"); n += 1
        for _ in range(10):
            _visit(c, n, code, round(full * 0.85, 2), npi=NP, svc="2026-02-01", paid_on="2026-02-05"); n += 1
        for _ in range(7):
            _visit(c, n, code, round(full * 0.85, 2), npi=NP, group="BIG777"); n += 1
        for _ in range(3):
            _visit(c, n, code, full, npi=MD, group="BIG777"); n += 1
    _visit(c, 31, "99213", 110, npi=MD, group="BIG777")
    before = _row(kind)
    print("P1cause", kind.kind, before)
    assert (before["gap_n"], before["gap_cents"]) == (1, 1000), before


def test_p3_cause_the_routine_guard(kind, monkeypatch):
    """P3's world with the routine-rate guard never met: the audit agrees with detection (no gap)."""
    import remitwatch.selfcheck as sc
    monkeypatch.setattr(sc, "ROUTINE_MIN_LINES", 10 ** 9)
    c = kind.conn
    n = 1000
    for code, full in (("99213", 120), ("99214", 170)):
        for _ in range(120):
            _visit(c, n, code, full, state="KY", svc="2026-02-01", paid_on="2026-02-05"); n += 1
    for code, own in (("99213", 108), ("99214", 150)):
        for _ in range(11):
            _visit(c, n, code, own, group="BIG888", state="IN"); n += 1
    _visit(c, 31, "99213", 108, state="IN")
    before = _row(kind)
    print("P3cause", kind.kind, before)
    assert (before["gap_n"], before["gap_cents"]) == (0, 0), before


# ===================================================================== SP1: a type read apart on the lines its group holds
def test_p6_a_product_type_read_apart_on_its_employer_groups_lines_hides_a_short_visit(kind):
    """The payer's PPO visits (CLP06 12): 99213 $120 and 99214 $170 on 120 each. An HMO employer group (CLP06 HM, twelve of
    each at $108 and $150) pays its own schedule: detection reads it apart first. The payer's other HMO visits are seven:
    detection reads the HMO type apart only on ten lines no group holds, so they stay in the payer's base, and an HMO
    visit of no group allowed $110 is $10 short of $120 (Work now). The audit reads the HMO type on every HMO line, the
    group's among them: it differs on two codes, the visit is held to the group's $108 and dropped."""
    c = kind.conn
    n = 1000
    for code, full in (("99213", 120), ("99214", 170)):
        for _ in range(120):
            _visit(c, n, code, full, cfi="12", svc="2026-02-01", paid_on="2026-02-05"); n += 1
    for code, own in (("99213", 108), ("99214", 150)):
        for _ in range(12):
            _visit(c, n, code, own, group="BIG555", cfi="HM"); n += 1
    for code, full in (("99213", 120), ("99214", 170)):
        for _ in range(3):
            _visit(c, n, code, full, cfi="HM"); n += 1
    _visit(c, 31, "99213", 110, cfi="HM")
    before = _row(kind)
    _detect(kind)
    items = _items(kind.conn)
    after = _row(kind)
    print("P6", kind.kind, "before", before, "items", items, "after", after)
    assert ("UNDERPAID_VS_OWN_RATE", "ZZ00T0031C001", 1000, "work_now", "open") in items, items
    assert (before["gap_n"], before["gap_cents"]) == (1, 1000), before


def test_p6_cause_the_read_apart_test(kind, monkeypatch):
    """P6's world with the type keys left out of the plans a line can be read apart by: the group is still read apart (its
    own key), and the HMO visit of no group is held to the payer's rate: the $10 is a gap."""
    import remitwatch.selfcheck as sc
    real = sc._Plans.split
    monkeypatch.setattr(sc._Plans, "split", lambda self, *a: tuple(k for k in real(self, *a) if k[0] != "t"))
    c = kind.conn
    n = 1000
    for code, full in (("99213", 120), ("99214", 170)):
        for _ in range(120):
            _visit(c, n, code, full, cfi="12", svc="2026-02-01", paid_on="2026-02-05"); n += 1
    for code, own in (("99213", 108), ("99214", 150)):
        for _ in range(12):
            _visit(c, n, code, own, group="BIG555", cfi="HM"); n += 1
    for code, full in (("99213", 120), ("99214", 170)):
        for _ in range(3):
            _visit(c, n, code, full, cfi="HM"); n += 1
    _visit(c, 31, "99213", 110, cfi="HM")
    before = _row(kind)
    print("P6cause", kind.kind, before)
    assert (before["gap_n"], before["gap_cents"]) == (1, 1000), before
