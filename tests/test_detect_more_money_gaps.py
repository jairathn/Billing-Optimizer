"""
Detection's part of the money on the table (plans/progress/money-gaps.md, the catalog of ways a line lands on no list):
the rules that make the items the billers work (remitwatch/detect.py) for money the weekly self-audit counts and no item
held.

- DN2 and AW7b: a later payment closes a denial only when it settles it. What the payer that denied the service paid on
  its later answers must reach half of what the service brings, or with what those answers put on the patient's share
  (PR 1-3) 80% of it: the self-audit's own test for the same money (selfcheck._cov_denials). A token payment ($3.50 of
  $90) or $40 of $90 leaves the denial listed, sized at the rest, the payment its evidence and a hint to check it. Another
  payer's payment as primary (another payer group, the company's Medicaid or Medicare Advantage product among them, or
  another payer name in a group of many payers) is that payer's answer at its own rate and closes it as before. A
  supplement's share sent with claim status 1 after the denying payer's answer (CARC 22 or 23) is a second payer's share,
  read as the same share sent with claim status 2, never another payer's payment as primary. Where only such a share came
  (a supplement's or any other payer's, under half), the denial is the same item as with that share sent with claim
  status 2: 'Check first', with the hint to look up the primary's payment, and a Medicare denial sized at Medicare's 80
  percent; so is a Medicare denial such a share came before, with no Medicare payment standing under any of its payer
  ids, while the share stays under half of Medicare's 80 percent (a larger one is no coinsurance: the whole worth, never
  closed by a payment under half of it). Where the paying line's own
  short payment is listed, or a rate review for many claims lists it (a review a person worked, too: Started, Sent, Lost
  or Let go), that item carries the rest and the denial closes. The precision checks (the per-run guard and the weekly
  list precision) and the item states (a level denial is settled at 95% of its size) read that payment as counted in the
  rest, never as paying it.
- TB7: a payment the payer took back, then an answer of the same payer paying $0 with a reason no rule lists. The whole
  charge as CO-45: the payment taken back answers nothing, so the CO-45 is listed as the payer's denial with the takeback
  named on it. OA-23 (another payer adjudicated it) with no other payer's answer on file: the takeback stays listed. A
  standing payment, the patient's share, a second payer's payment or another payer's answer on file is an answer as before.
- DN13: a visit the payer answered under another code (SVC06) and paid nothing on, with no restatement (B13) of its own,
  on a claim where the payer restated another line it had paid. The code-change rule leaves a restated claim's lines to
  the payer's re-adjudication, which left this one on no list: its own denial is now read by the rule for lines paid
  nothing. A token charge under $20, a line paid something or put on the patient's share, a B13 on the line or on the
  claim, and a visit the payer paid before stay as they were.
- DN7: a second payer's $0 answer (claim status 2, 3, 20 or 21) that denies the patient's share the first payer left
  (CO-16 on the coinsurance) is listed as that payer's denial, worth the share less what second payers paid of it, at
  most EMA's balance less what the patient paid, and dated by its own window from its answer. Never for a Medicaid second
  payer, an answer that applies the first payer's adjudication only, puts the share on the patient or pays it, a first
  payer that left no share or denied the service, a share the patient paid or EMA closed, or a service whose second payer
  a person billed from its SECONDARY_NOT_BILLED item (that item works the answer).

Invented data only: claim ids ZZ00T....C..., the payers TESTCARE HEALTH, OTHERPLAN HEALTH, KY MEDICARE and TESTGAP
SUPPLEMENT (tests/test_fx_ledger.py's) and the 835 builder's ANTHEM, invented payer ids, patients, amounts and dates.
Every test runs on the server's file store, the compact store of the serverless host and that store's image opened again.
"""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import actions  # noqa: E402
from remitwatch import selfcheck as sc  # noqa: E402
from remitwatch.detect import Detector  # noqa: E402
from tests.test_audit_money_rules import _env, kind  # noqa: E402,F401  (the three store kinds, the clean environment)
from tests.test_selfcheck import TODAY, add_item, ema_line, remit  # noqa: E402
from tests.test_sizes_and_rates import DOC, DOC2  # noqa: E402  (two invented clinicians)

SVC = "2026-09-10"                  # the date of service of the denied visit
TC = dict(payer="TESTCARE HEALTH", payer_id="TC001")
OTHER = dict(payer="OTHERPLAN HEALTH", payer_id="OP001")
COLS = ("pcn", "signal", "work_state", "state_rule", "status", "shortfall_cents", "expected_cents", "recovered_cents", "hint",
        "evidence")


# ------------------------------------------------------------------------------------------------------------ the world
def usual(c, code: str = "99213", allowed: float = 90, charge: float = 150, n: int = 4, start: int = 900,
          payer: dict = TC) -> None:
    """The payer's usual amount for a code: n paid one-unit lines allowed `allowed` (80% paid, PR-2 the rest of it, CO-45
    the charge above it)."""
    paid = round(allowed * 0.8, 2)
    for i in range(n):
        remit(c, "2026-02-05", f"ZZ00T{start + i:04d}C001",
              [(code, charge, paid, [("PR", "2", round(allowed - paid, 2)), ("CO", "45", round(charge - allowed, 2))], "2026-02-01",
                {"allowed": allowed})], **payer)


def remark(c, line_key: str, code: str) -> None:
    """A remark code (RARC) on one line."""
    tk, ck = c.execute("SELECT transaction_key, claim_key FROM lines WHERE line_key = ?", (line_key,)).fetchone()
    c.execute("INSERT INTO remarks (transaction_key, claim_key, line_key, level, qualifier, code) VALUES (?,?,?,?,?,?)",
              (tk, ck, line_key, "line", "HE", code))
    c.commit()


def detect(kind, today: str = TODAY) -> None:
    """The analysis on this store kind (the image: saved and opened again first, as the serverless host's next run)."""
    kind.reopen()
    Detector(kind.store, "d1", today=today).run()


def items(c, prefix: str) -> list[dict]:
    rows = c.execute("""SELECT patient_control_number, signal, work_state, state_rule, status, shortfall_cents, expected_cents,
                               recovered_cents, hint, evidence FROM findings
                        WHERE patient_control_number LIKE ? AND COALESCE(stale, 0) = 0 ORDER BY finding_id""",
                     (prefix + "%",)).fetchall()
    out = []
    for r in rows:
        d = dict(zip(COLS, tuple(r)))
        d["evidence"] = json.loads(d["evidence"] or "{}")
        out.append(d)
    return out


def audit_line(c, key: str, category: str = "denial_in_window", today: str = TODAY) -> list[tuple]:
    """The weekly self-audit's lists that hold this service's line of the kind: [(list, cents)]."""
    sc.self_audit(c, today=today, force=True, why="measure")
    return sorted((lst, cents) for lst in ("gap", "listed", "held")
                  for x in sc.audit_lists(c, lst, limit=10_000) if x["key"] == key and x["category"] == category
                  for cents in [x["cents"]])


# ============================================================================== DN2 and AW7b: a later payment under half
def _denied_then(c, later: list, payer: dict = TC, svc: str = SVC, denied_on: str = "2026-09-25", paid_on: str = "2026-10-20",
                 code: str = "99213", carc: str = "16") -> None:
    """The payer's usual $90 for the visit, its denial (CO-<carc>, nothing paid) and a later answer of the bill (`later`'s
    lines, under claim id C002, from `payer`)."""
    usual(c, code)
    remit(c, denied_on, "ZZ00T0111C001", [(code, 150, 0, [("CO", carc, 150)], svc)], **TC)
    remit(c, paid_on, "ZZ00T0111C002", later, **payer)


@pytest.mark.parametrize("later, paid, moved", [
    ([("99213", 150, 3.50, [("CO", "45", 146.50)], SVC, {"allowed": 3.50})], 350, 0),                 # a token (dn2b)
    ([("99213", 150, 40, [("CO", "45", 110)], SVC, {"allowed": 40})], 4000, 0),                       # $40 of $90 (AW7b)
    ([("99213", 150, 44.99, [("CO", "45", 105.01)], SVC, {"allowed": 44.99})], 4499, 0),             # a cent under half
    ([("99213", 150, 20, [("PR", "2", 10), ("CO", "45", 120)], SVC, {"allowed": 30})], 2000, 1000),  # with the coinsurance
    ([("99213", 150, 30, [("PR", "1", 41.99), ("CO", "45", 78.01)], SVC, {"allowed": 71.99})], 3000, 4199),  # a cent under 80%
], ids=["token", "forty", "under_half", "with_coinsurance", "under_80"])
def test_a_later_payment_under_half_leaves_the_denial_listed_at_the_rest(kind, later, paid, moved):
    """The payer's later answer brought under half of the $90 the visit brings at its rate (and, with what it put on the
    patient, under 80% of it): the denial stays in Work now, worth the rest, the payment named in its evidence and its
    hint; the self-audit finds the line held by it (before: closed as paid on any payment, a gap of the rest)."""
    c = kind.conn
    _denied_then(c, later)
    detect(kind)
    c = kind.conn
    got = items(c, "ZZ00T0111")
    assert [(i["pcn"], i["signal"], i["work_state"], i["status"]) for i in got] == \
        [("ZZ00T0111C001", "DENIED_MISSING_INFO", "work_now", "open")], got
    it, rest = got[0], 9000 - paid - moved
    assert (it["shortfall_cents"], it["expected_cents"], it["recovered_cents"] or 0) == (rest, 9000, 0), it
    assert it["evidence"]["paid_short"] == {"claim": "ZZ00T0111C002", "payment_date": "2026-10-20", "paid_cents": paid,
                                            "patient_cents": moved, "expected_cents": 9000, "left_cents": rest,
                                            "size_before_cents": 9000, "trace": it["evidence"]["paid_short"]["trace"],
                                            "claims": ["ZZ00T0111C002"]}, it
    assert it["hint"].startswith("Partly paid on claim ZZ00T0111C002 (2026-10-20): ") and "units" not in it["hint"], it
    assert "paid_later" not in it["evidence"], it
    assert audit_line(c, "ZZ00T0111|2026-09-10|99213") == [("listed", rest)]


@pytest.mark.parametrize("later, paid", [
    ([("99213", 150, 45, [("CO", "45", 105)], SVC, {"allowed": 45})], 4500),                             # half: settles alone
    ([("99213", 150, 35, [("PR", "1", 55), ("CO", "45", 60)], SVC, {"allowed": 90})], 3500),             # with the deductible (dn2a)
    ([("99213", 150, 30, [("PR", "1", 42), ("CO", "45", 78)], SVC, {"allowed": 72})], 3000),             # 80% with the patient's
    ([("99213", 150, 72, [("PR", "2", 18), ("CO", "45", 60)], SVC, {"allowed": 90})], 7200),             # the usual amount
    ([("99213", 150, 150, [], SVC, {"allowed": 150})], 9000),                                            # more than the rate
    ([("99213", 150, 44.10, [("CO", "59", 105), ("CO", "253", 0.90)], SVC, {"allowed": 45})], 4410),     # half, less the federal 2%
], ids=["half", "with_deductible", "80_with_patient", "usual", "more", "half_before_the_federal_cut"])
def test_a_later_payment_of_half_or_with_the_patients_share_still_closes_the_denial(kind, later, paid):
    """The guards: a later answer that brought half the visit's $90, or with the patient's share 80% of it, settles the
    denial as before (the payment its proof, what it brought recovered up to the item's size); the self-audit counts
    nothing."""
    c = kind.conn
    _denied_then(c, later)
    detect(kind)
    c = kind.conn
    got = items(c, "ZZ00T0111")
    assert [(i["signal"], i["work_state"], i["state_rule"], i["status"], i["recovered_cents"], i["hint"]) for i in got] == \
        [("DENIED_MISSING_INFO", "done", "auto_closed", "resolved", min(paid, 9000), None)], got
    assert "paid_short" not in got[0]["evidence"] and got[0]["shortfall_cents"] == 9000, got
    assert audit_line(c, "ZZ00T0111|2026-09-10|99213") == []


def test_two_later_payments_that_together_reach_half_close_the_denial(kind):
    """What the payer paid on its later answers counts together: $25 on the corrected claim and $25 more on a third answer
    of the bill reach half the visit's $90."""
    c = kind.conn
    _denied_then(c, [("99213", 150, 25, [("CO", "45", 125)], SVC, {"allowed": 25})])
    remit(c, "2026-11-02", "ZZ00T0111C003", [("99213", 150, 25, [("CO", "45", 125)], SVC, {"allowed": 25})], **TC)
    detect(kind)
    got = items(kind.conn, "ZZ00T0111")
    assert [(i["work_state"], i["status"], i["hint"]) for i in got] == [("done", "resolved", None)], got
    assert "paid_short" not in got[0]["evidence"], got


def test_two_later_payments_under_half_together_leave_the_denial_listed_and_name_both_claims(kind):
    """$10 on the corrected claim and $10 more on a third answer of the bill: $20 of the visit's $90 together, so the denial
    stays listed at $70, both claims named."""
    c = kind.conn
    _denied_then(c, [("99213", 150, 10, [("CO", "45", 140)], SVC, {"allowed": 10})])
    remit(c, "2026-11-02", "ZZ00T0111C003", [("99213", 150, 10, [("CO", "45", 140)], SVC, {"allowed": 10})], **TC)
    detect(kind)
    got = items(kind.conn, "ZZ00T0111")
    assert [(i["work_state"], i["status"], i["shortfall_cents"]) for i in got] == [("work_now", "open", 7000)], got
    ps = got[0]["evidence"]["paid_short"]
    assert (ps["claim"], ps["payment_date"], ps["paid_cents"], ps["claims"]) == \
        ("ZZ00T0111C002", "2026-10-20", 2000, ["ZZ00T0111C002", "ZZ00T0111C003"]), ps
    assert got[0]["hint"].startswith("Partly paid on claims ZZ00T0111C002, ZZ00T0111C003 (the first on 2026-10-20): $20.00 of the "
                                     "$90.00 this service brings, $70.00 left"), got[0]["hint"]


def test_the_page_says_the_payment_settles_nothing_and_what_to_ask_for(kind):
    """The item's verdict and next step: the later payment is under half of what the service brings, so the denial stands
    for the rest; the biller opens that answer and asks the payer to reprocess it at its rate for the rest, or lets it go
    if the contract pays no more. Never "mark this item Paid with that payment", which would drop the rest. No bulk appeal
    takes it (route decide)."""
    from remitwatch import story
    c = kind.conn
    _denied_then(c, [("99213", 150, 3.50, [("CO", "45", 146.50)], SVC, {"allowed": 3.50})])
    detect(kind)
    c = kind.conn
    fid = c.execute("SELECT finding_id FROM findings WHERE patient_control_number = 'ZZ00T0111C001' AND COALESCE(stale, 0) = 0").fetchone()[0]
    x = story.explain(c, fid, today=TODAY)
    v, n = x["verdict"], x["next_step"]
    assert "Partly paid on claim ZZ00T0111C002" in v["sentence"] and \
        "under half of what the service brings, so the denial stands for the rest" in v["sentence"], v["sentence"]
    assert "proof was not complete" not in v["sentence"], v["sentence"]
    assert n["route"] == "decide" and n["action"].startswith("Check first: Partly paid on claim ZZ00T0111C002 (Oct 20, 2026): $3.50 of "
                                                              "the $90.00 this service brings, $86.50 left"), n
    assert "to reprocess claim ZZ00T0111C002 at its rate for the $86.50 left" in n["action"], n["action"]
    assert "mark this item Paid" not in n["action"] and "let_go" in n["buttons"], n
    assert any("does not settle the denial" in s for s in n["steps"]), n["steps"]


def test_a_later_payment_whose_own_short_payment_is_listed_closes_the_denial_on_it(kind):
    """With 25 paid lines at its rate, the payer's $40 of $90 on the corrected claim is measured as a short payment of
    that line (UNDERPAID_VS_OWN_RATE, $50): that item carries the rest, so the denial closes on the payment as before and
    the money is on one item, never two (the re-adjudication of tests/review3/test_r3_wo_claimlevel.py)."""
    c = kind.conn
    usual(c, n=25)
    remit(c, "2026-09-25", "ZZ00T0115C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **TC)
    remit(c, "2026-10-20", "ZZ00T0115C002", [("99213", 150, 40, [("CO", "45", 110)], SVC, {"allowed": 40})], **TC)
    detect(kind)
    got = items(kind.conn, "ZZ00T0115")
    assert sorted((i["pcn"], i["signal"], i["work_state"], i["status"], i["shortfall_cents"]) for i in got) == [
        ("ZZ00T0115C001", "DENIED_MISSING_INFO", "done", "resolved", 9000),
        ("ZZ00T0115C002", "UNDERPAID_VS_OWN_RATE", "work_now", "open", 5000)], got
    den = next(i for i in got if i["signal"] == "DENIED_MISSING_INFO")
    assert "paid_short" not in den["evidence"] and den["evidence"]["paid_later"]["payment_date"] == "2026-10-20", den
    # closed by detection on the payment, its recovery the $40 that came (as before), never by the archive's "paid on this
    # line" with nothing recovered
    assert den["recovered_cents"] == 4000, den
    assert audit_line(kind.conn, "ZZ00T0115|2026-09-10|99213") == [("listed", 5000)]


def test_another_payers_payment_as_primary_closes_the_denial_at_any_amount(kind):
    """The claim sent to the payer that pays first: its payment is its own answer at its own rate, never measured against
    the denying payer's $90. It closes the denial as before."""
    c = kind.conn
    _denied_then(c, [("99213", 150, 30, [("CO", "45", 120)], SVC, {"allowed": 30})], payer=OTHER)
    detect(kind)
    got = items(kind.conn, "ZZ00T0111")
    assert [(i["pcn"], i["work_state"], i["status"], i["recovered_cents"], i["hint"]) for i in got] == \
        [("ZZ00T0111C001", "done", "resolved", 3000, None)], got


def test_a_token_payment_reversed_since_is_no_later_payment(kind):
    """The token was taken back (claim status 22): no payment stands, so none is named as a part payment; the denial stays
    listed as the rule for a payment taken back has it (answered_worth, its own hint), as before."""
    c = kind.conn
    _denied_then(c, [("99213", 150, 3.50, [("CO", "45", 146.50)], SVC, {"allowed": 3.50})])
    remit(c, "2026-11-02", "ZZ00T0111C002", [("99213", -150, -3.50, [("CO", "45", -146.50)], SVC, {"allowed": -3.50})], status="22", **TC)
    detect(kind)
    got = items(kind.conn, "ZZ00T0111")
    assert [(i["work_state"], i["status"]) for i in got] == [("work_now", "open")], got
    assert "paid_short" not in got[0]["evidence"] and "taken back" in got[0]["hint"], got


def test_a_token_payment_across_the_year_end(kind):
    """Denied in late December, the token paid in January: the same rule on both sides of the year end."""
    c = kind.conn
    _denied_then(c, [("99213", 150, 3.50, [("CO", "45", 146.50)], "2025-12-15", {"allowed": 3.50})], svc="2025-12-15",
                 denied_on="2025-12-29", paid_on="2026-01-06")
    detect(kind, today="2026-02-15")
    got = items(kind.conn, "ZZ00T0111")
    assert [(i["work_state"], i["shortfall_cents"], i["evidence"]["paid_short"]["payment_date"]) for i in got] == \
        [("work_now", 8650, "2026-01-06")], got


def test_a_level_denial_paid_a_token_later_stays_listed(kind):
    """The level-of-service denial (CO-150 on an unpaid visit, DOWNCODE_LEVEL_DENIED) is a denial like any other: a later
    $10 of the visit's $130 leaves it listed at the rest."""
    c = kind.conn
    usual(c, "99214", allowed=130, charge=220)
    remit(c, "2026-09-25", "ZZ00T0112C001", [("99214", 220, 0, [("CO", "150", 220)], SVC)], **TC)
    remit(c, "2026-10-20", "ZZ00T0112C002", [("99214", 220, 10, [("CO", "45", 210)], SVC, {"allowed": 10})], **TC)
    detect(kind)
    got = items(kind.conn, "ZZ00T0112")
    assert [(i["signal"], i["work_state"], i["shortfall_cents"], i["expected_cents"]) for i in got] == \
        [("DOWNCODE_LEVEL_DENIED", "work_now", 12000, 13000)], got
    assert got[0]["evidence"]["paid_short"]["paid_cents"] == 1000


def test_a_modifier_question_on_a_procedure_day_paid_a_token_later_stays_listed(kind):
    """CO-16 N657 on a visit with 57 (DENIED_MISSING_MODIFIER under the level rule's id): a later $5 leaves it listed."""
    c = kind.conn
    usual(c)
    lk = remit(c, "2026-09-25", "ZZ00T0113C001", [("99213", 150, 0, [("CO", "16", 150)], SVC, {"mods": '["57"]'})], **TC)[0]
    remark(c, lk, "N657")
    remit(c, "2026-10-20", "ZZ00T0113C002", [("99213", 150, 5, [("CO", "45", 145)], SVC, {"allowed": 5, "mods": '["57"]'})], **TC)
    detect(kind)
    got = items(kind.conn, "ZZ00T0113")
    assert [(i["signal"], i["work_state"], i["shortfall_cents"]) for i in got] == [("DENIED_MISSING_MODIFIER", "work_now", 8500)], got


def test_the_whole_charge_taken_as_contractual_paid_a_token_later_stays_listed(kind):
    """The whole charge taken as CO-45 with nothing allowed (DENIED_OTHER, a denial in all but name): a later $3.50 of the
    payer's $90 leaves it listed at the rest."""
    c = kind.conn
    usual(c)
    remit(c, "2026-09-25", "ZZ00T0114C001", [("99213", 150, 0, [("CO", "45", 150)], SVC, {"allowed": 0})], **TC)
    remit(c, "2026-10-20", "ZZ00T0114C002", [("99213", 150, 3.50, [("CO", "45", 146.50)], SVC, {"allowed": 3.50})], **TC)
    detect(kind)
    got = items(kind.conn, "ZZ00T0114")
    assert [(i["signal"], i["work_state"], i["shortfall_cents"]) for i in got] == [("DENIED_OTHER", "work_now", 8650)], got
    assert got[0]["evidence"].get("whole_charge_co45") is True


def test_the_59_twins_payment_is_another_units_money(kind):
    """The biopsy billed twice on one claim: the line with 59 paid $100 in the denial's own answer, the other line denied as
    bundled (CO-97, worth $50 as a second procedure). The twin's $100 is another unit's money (once.twin_paid): only what
    came for the denied unit counts, a later $3.50, so the denial stays listed at $46.50 (before: closed on the token)."""
    c = kind.conn
    usual(c, "11102", allowed=100, charge=180)
    remit(c, "2026-09-25", "ZZ00T0116C001", [("11102", 180, 0, [("CO", "97", 180)], SVC),
                                             ("11102", 180, 100, [("CO", "45", 80)], SVC, {"allowed": 100, "mods": '["59"]'})], **TC)
    remit(c, "2026-10-20", "ZZ00T0116C002", [("11102", 180, 3.50, [("CO", "45", 176.50)], SVC, {"allowed": 3.50})], **TC)
    detect(kind)
    got = [i for i in items(kind.conn, "ZZ00T0116") if i["signal"] == "PROCEDURE_BUNDLED"]
    assert [(i["work_state"], i["status"], i["shortfall_cents"]) for i in got] == [("work_now", "open", 4650)], got
    ps = got[0]["evidence"]["paid_short"]
    assert (ps["claims"], ps["paid_cents"], ps["expected_cents"]) == (["ZZ00T0116C002"], 350, 5000), ps


def test_the_59_twin_paid_for_both_units_closes_the_denial_as_before(kind):
    """The twin with 59 paid both units of the biopsy in the denial's own answer (once.twin_paid): no later payment is
    left to judge, the units are paid, and the bundling denial closes as before (never a part payment of nothing)."""
    c = kind.conn
    usual(c, "11102", allowed=100, charge=180)
    keys = remit(c, "2026-09-25", "ZZ00T0117C001", [("11102", 180, 0, [("CO", "97", 180)], SVC),
                                                    ("11102", 180, 200, [], SVC, {"allowed": 200, "mods": '["59"]', "units": 2})], **TC)
    c.execute("UPDATE lines SET original_units = 1 WHERE line_key = ?", (keys[1],))
    c.commit()
    detect(kind)
    got = [i for i in items(kind.conn, "ZZ00T0117") if i["signal"] == "PROCEDURE_BUNDLED"]
    assert [(i["work_state"], i["status"], i["shortfall_cents"], i["hint"]) for i in got] == [("done", "resolved", 5000, None)], got
    assert "paid_short" not in got[0]["evidence"], got


def test_a_later_answer_that_denies_the_rest_again_lists_that_rest_on_its_own(kind):
    """The corrected claim paid $20 and denied the rest again (CO-16): that rest is an item of its own on the new answer
    (_emit_rests, $70), and the first denial closes on the $20 that came. The money is on one item, never on two, and the
    self-audit finds the line held by it."""
    c = kind.conn
    _denied_then(c, [("99213", 150, 20, [("CO", "16", 100), ("CO", "45", 30)], SVC, {"allowed": 20})])
    detect(kind)
    got = items(kind.conn, "ZZ00T0111")
    assert sorted((i["pcn"], i["signal"], i["work_state"], i["status"], i["shortfall_cents"], i["recovered_cents"]) for i in got) == [
        ("ZZ00T0111C001", "DENIED_MISSING_INFO", "done", "resolved", 9000, 2000),
        ("ZZ00T0111C002", "DENIED_MISSING_INFO", "work_now", "open", 7000, None)], got
    assert not any("paid_short" in i["evidence"] for i in got), got
    rest = next(i for i in got if i["pcn"] == "ZZ00T0111C002")
    assert "rest_denied" in rest["evidence"], rest
    assert audit_line(kind.conn, "ZZ00T0111|2026-09-10|99213") == [("listed", 7000)]


def test_a_denial_the_payer_put_on_the_patient_since_stays_settled(kind):
    """A token on the corrected claim, then the payer's third answer of the visit: allowed $90, all of it on the patient's
    deductible. That answer settles the denial (_settled_by_answer, to the patient), and the part payment rule leaves the
    closed item as it is: no rest, no 'Partly paid' hint."""
    c = kind.conn
    _denied_then(c, [("99213", 150, 3.50, [("CO", "45", 146.50)], SVC, {"allowed": 3.50})])
    remit(c, "2026-11-02", "ZZ00T0111C003", [("99213", 150, 0, [("PR", "1", 90), ("CO", "45", 60)], SVC, {"allowed": 90})], **TC)
    detect(kind)
    got = items(kind.conn, "ZZ00T0111")
    assert [(i["pcn"], i["work_state"], i["status"], i["shortfall_cents"]) for i in got] == \
        [("ZZ00T0111C001", "done", "resolved", 9000)], got
    assert "paid_short" not in got[0]["evidence"] and not str(got[0]["hint"] or "").startswith("Partly paid"), got
    assert audit_line(kind.conn, "ZZ00T0111|2026-09-10|99213") == []


def test_what_carries_the_rest_of_a_part_paid_denial(kind):
    """_note_paid_short's guards, read on the token world's own analysis (the payment, the denial's line and its paying
    line as detection found them): the paying line's own short payment carries the rest (the denial closes on the
    payment); an item on that line sized at nothing, or of another kind than a short payment of it (an underpayment or a
    downcode), carries nothing (the denial stays listed at the rest); a denial an earlier rule sized at nothing is left as
    it is."""
    c = kind.conn
    _denied_then(c, [("99213", 150, 3.50, [("CO", "45", 146.50)], SVC, {"allowed": 3.50})])
    kind.reopen()
    det = Detector(kind.store, "d1", today=TODAY)
    det.run()
    lk = next(k for k, v in det.paid_short.items() if v[5].get("patient_control_number") == "ZZ00T0111C001")
    paying = det.paid_short[lk][4].wants[0][2][0][8]
    assert paying != lk

    def denial(**kw) -> dict:
        return dict({"finding_id": "den", "line_key": lk, "category": "denial", "shortfall_cents": 9000, "expected_cents": 9000,
                     "evidence": json.dumps({"basis": "invented"}), "hint": None, "auto_status": None, "auto_notes": None,
                     "patient_control_number": "ZZ00T0111C001", "recovered_cents": None}, **kw)

    def on_paying(category: str, cents: int, **kw) -> dict:
        return dict({"finding_id": "pay", "line_key": paying, "category": category, "shortfall_cents": cents, "auto_status": None}, **kw)

    def note(*more: dict) -> dict:
        det.findings = {f["finding_id"]: f for f in (denial(),) + more}
        det._note_paid_short()
        return det.findings["den"]

    f = note(on_paying("underpayment", 5000))
    assert (f["auto_status"], f["shortfall_cents"], f["hint"]) == ("resolved", 9000, None), f
    for other in (on_paying("underpayment", 0), on_paying("downcoding", 5000, auto_status="resolved"), on_paying("fees", 5000),
                  on_paying("denial", 5000)):
        f = note(other)
        assert (f["auto_status"], f["shortfall_cents"]) == (None, 8650), (other, f)
        assert f["hint"].startswith("Partly paid on claim ZZ00T0111C002"), (other, f)
    det.findings = {"den": denial(shortfall_cents=0)}
    det._note_paid_short()
    assert (det.findings["den"]["shortfall_cents"], det.findings["den"]["hint"]) == (0, None), det.findings["den"]
    assert "paid_short" not in json.loads(det.findings["den"]["evidence"])


@pytest.mark.parametrize("later, rest", [
    ([("99213", 150, 44.99, [("CO", "45", 105.01)], SVC, {"allowed": 44.99})], 4501),                     # a cent under half
    ([("99213", 150, 30, [("PR", "1", 41.99), ("CO", "45", 78.01)], SVC, {"allowed": 71.99})], 1801),     # a cent under 80%
], ids=["under_half", "under_80"])
def test_the_part_payment_a_denial_is_sized_net_of_is_no_new_money_to_the_precision_checks(kind, later, rest):
    """DN2's rest, read by the precision checks: the denial is listed at what the later payment left ($45.01, or $18.01 with
    the patient's share), so that payment ($44.99, $30) is already counted in its size. The per-run precision guard ('No
    item to work was already paid after its denial', a critical check that holds the run past 5 items) and the weekly
    self-audit's list precision (gate 2, paid after) count only money beyond it: the item is no item already paid. Before:
    the payment, at or above 95% of the rest it had left, read as paying the item (the guard failed; the audit counted it
    as wasted)."""
    c = kind.conn
    _denied_then(c, later)
    kind.reopen()
    det = Detector(kind.store, "d1", today=TODAY)
    det.run()
    guard = next(x for x in det.selfcheck["checks"] if x["id"] == "precision_guard")
    assert guard["status"] == "ok" and not guard.get("n"), guard
    c = kind.conn
    fid, short = c.execute("""SELECT finding_id, shortfall_cents FROM findings WHERE patient_control_number = 'ZZ00T0111C001'
                              AND COALESCE(stale, 0) = 0""").fetchone()
    assert short == rest
    assert [x for x in sc._precision(c, TODAY) if x["finding_id"] == fid] == []
    # new money beyond the part payment still counts: the payer paid the rest on a third answer
    remit(c, "2026-11-02", "ZZ00T0111C003", [("99213", 150, rest / 100, [("CO", "45", 150 - rest / 100)], SVC, {"allowed": rest / 100})], **TC)
    got = sc.later_payments(c, [dict(r) for r in sc._work_now_money(c) if r["finding_id"] == fid])
    assert (got[fid]["total"], got[fid]["same_payer"]) == (rest, rest), got


# ---------------------------------------------- DN2 review: who carries the rest, whose answer it is, the level denial's rest
def _visits(c, allowed: float, n: int, start: int, svc: str = "2026-02-01", paid_on: str = "2026-02-05", plan: str | None = None,
            **kw) -> None:
    """n visits (99213, charged $150) the payer allowed `allowed`: 80% of it paid, PR-2 the rest, CO-45 the charge above it.
    `plan`: the claims' contract class; kw: remit's (the clinician's npi)."""
    paid = round(allowed * 0.8, 2)
    for i in range(n):
        pcn = f"ZZ00T{start + i:04d}C001"
        remit(c, paid_on, pcn, [("99213", 150, paid, [("PR", "2", round(allowed - paid, 2)), ("CO", "45", round(150 - allowed, 2))],
                                svc, {"allowed": allowed})], **dict(TC, **kw))
        if plan:
            c.execute("UPDATE claims SET contract_class = ? WHERE patient_control_number = ?", (plan, pcn))
    c.commit()


def _rate_world(c, world: str) -> dict:
    """The payer's amounts for the visit in each world, and what the denied bill's claims carry with them (the plan, the
    clinician)."""
    if world == "routine":          # its routine lower amount: $40 on six visits beside its $90 on 24
        _visits(c, 90, 24, 800)
        _visits(c, 40, 6, 850)
        return {}
    if world == "one_plan":         # one plan's own amount: $40 on the 12 visits of PLAN-H (the readers' dn2c)
        _visits(c, 90, 30, 800)
        _visits(c, 40, 12, 850, plan="PLAN-H")
        return {"plan": "PLAN-H"}
    if world == "clinician":        # one clinician's own level: $36 on her 10 visits, $90 to the other clinician
        _visits(c, 90, 30, 800, npi=DOC)
        _visits(c, 36, 10, 850, npi=DOC2)
        return {"npi": DOC2}
    _visits(c, 40, 20, 700, svc="2025-03-01", paid_on="2025-03-05")       # its previous year's schedule: $40 in 2025,
    _visits(c, 90, 24, 800)                                                 # $90 since February 2026
    return {}


def _paid_in_a_review(c, world: str, allowed: int) -> tuple[str, float]:
    """The world's amounts (_rate_world), the visit denied (CO-16), then the corrected claim paid 80% of `allowed` (PR-2 the
    rest), an amount the rate rules send to the world's review for many claims. (The paying line's key, its payment.)"""
    who = _rate_world(c, world)
    plan = who.pop("plan", None)
    paid = round(allowed * 0.8, 2)
    remit(c, "2026-09-25", "ZZ00T0118C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **dict(TC, **who))
    lk = remit(c, "2026-10-20", "ZZ00T0118C002", [("99213", 150, paid, [("PR", "2", round(allowed - paid, 2)), ("CO", "45", 150 - allowed)],
                                                  SVC, {"allowed": allowed})], **dict(TC, **who))[0]
    if plan:
        c.execute("UPDATE claims SET contract_class = ? WHERE patient_control_number LIKE 'ZZ00T0118%'", (plan,))
    # the remittances name the clinicians (their own levels are read for named clinicians only)
    c.execute("""UPDATE claims SET rendering_provider_first = 'ONE', rendering_provider_last = 'DOCTOR'
                 WHERE rendering_provider_npi IS NOT NULL""")
    c.commit()
    return lk, paid


REVIEW_WORLDS = [("routine", "SECOND_RATE", 40), ("one_plan", "SECOND_RATE", 40), ("clinician", "PROVIDER_RATE_GAP", 36),
                 ("old_schedule", "OLD_FEE_SCHEDULE", 40)]


@pytest.mark.parametrize("world, signal, allowed", REVIEW_WORLDS)
def test_a_part_payment_a_rate_review_lists_closes_the_denial_on_it(kind, world, signal, allowed):
    """The corrected claim was paid an amount the rate rules send to one review for many claims, which is made after the
    line rules: the payer's routine lower amount (SECOND_RATE), one plan's (SECOND_RATE, the readers' dn2c), a clinician's
    own level (PROVIDER_RATE_GAP) or the payer's previous year's schedule (OLD_FEE_SCHEDULE). That review lists the paying
    line with its gap, so the denial closes on the payment as before 97699fa, which left it listed at the same rest: two
    items on Work now ($100 shown for $50 of money)."""
    lk, paid = _paid_in_a_review(kind.conn, world, allowed)
    detect(kind)
    c = kind.conn
    got = items(c, "ZZ00T0118")
    assert [(i["signal"], i["work_state"], i["status"], i["recovered_cents"], i["hint"]) for i in got] == \
        [("DENIED_MISSING_INFO", "done", "resolved", int(round(paid * 100)), None)], got
    assert "paid_short" not in got[0]["evidence"] and got[0]["evidence"]["paid_later"]["payment_date"] == "2026-10-20", got[0]
    # the money is on one item: the review, with the paying line and its gap
    open_ = [(r[0], r[1]) for r in c.execute("""SELECT signal, shortfall_cents FROM findings WHERE COALESCE(stale, 0) = 0
                                                AND work_state IN ('work_now', 'waiting')""")]
    assert open_ == [(signal, 9000 - allowed * 100)], open_
    ev = json.loads(c.execute("SELECT evidence FROM findings WHERE signal = ? AND COALESCE(stale, 0) = 0", (signal,)).fetchone()[0])
    assert lk in ev["line_keys"], ev


@pytest.mark.parametrize("status", ["in_progress", "appealed", "lost", "dismissed"], ids=["started", "sent", "lost", "let_go"])
@pytest.mark.parametrize("world, signal, allowed", REVIEW_WORLDS)
def test_a_rate_review_a_person_worked_still_carries_the_rest(kind, world, signal, allowed, status):
    """The review that lists the corrected claim's line carries the denial's rest, and the denial closes on that payment
    (the test above). A person then works the review, with a note: Started, Sent, Lost or Let go. A routine-rate review a
    person worked keeps the claims it was sent with in pattern_lines, a repricing request in old_worked_lines, never in the
    groups the first run read. So the next day's run listed the denial again, 'Partly paid', at the same rest beside the
    review: $100 on the lists for $50 of money, the same money in Work now and in Waiting, and beside a review marked Lost
    or Let go, money a person gave up listed again. The denial stays closed on the payment, and the review keeps the
    person's status and the paying line with its gap (sized by its own rule: a clinician's review a person worked counts
    every claim it had): the money is on one item, and a person's decision stands. (A clinician's review keeps its lines
    in provider_gaps however it is worked: a guard.)"""
    lk, paid = _paid_in_a_review(kind.conn, world, allowed)
    detect(kind)
    c = kind.conn
    fid = c.execute("SELECT finding_id FROM findings WHERE signal = ? AND COALESCE(stale, 0) = 0", (signal,)).fetchone()[0]
    assert actions.apply_status(c, fid, status, notes="Raised with the payer's representative", actor="tester")
    c.commit()
    detect(kind, today="2026-11-23")
    c = kind.conn
    got = items(c, "ZZ00T0118")
    assert [(i["signal"], i["work_state"], i["status"], i["recovered_cents"], i["hint"]) for i in got] == \
        [("DENIED_MISSING_INFO", "done", "resolved", int(round(paid * 100)), None)], got
    assert "paid_short" not in got[0]["evidence"], got[0]
    st, ev = c.execute("SELECT status, evidence FROM findings WHERE finding_id = ?", (fid,)).fetchone()
    assert st == status and lk in json.loads(ev)["line_keys"], (st, ev)
    open_ = [r[0] for r in c.execute("""SELECT signal FROM findings WHERE COALESCE(stale, 0) = 0
                                        AND work_state IN ('work_now', 'waiting')""")]
    assert open_ == ([] if status in ("lost", "dismissed") else [signal]), open_


@pytest.mark.parametrize("cfi", ["MC", "16"], ids=["medicaid_product", "medicare_advantage_product"])
def test_the_companys_other_product_paying_its_own_rate_closes_the_denial(kind, cfi):
    """The readers' dn2d: the corrected claim came back from the same payer id under another product of the company (CLP06
    MC, the payer group 'Testcare Health Medicaid', or 16, its Medicare Advantage plan), which paid its own $40 in full.
    That is another payer group's answer as the payer that pays first, at its own rate, never a token of the denying
    plan's $90: the denial closes on it, as before 97699fa (which compared payer ids alone and listed $50 'Partly paid')."""
    _denied_then(kind.conn, [("99213", 150, 40, [("CO", "45", 110)], SVC, {"allowed": 40})], payer=dict(TC, cfi=cfi))
    detect(kind)
    got = items(kind.conn, "ZZ00T0111")
    assert [(i["pcn"], i["signal"], i["work_state"], i["status"], i["recovered_cents"], i["hint"]) for i in got] == \
        [("ZZ00T0111C001", "DENIED_MISSING_INFO", "done", "resolved", 4000, None)], got
    assert "paid_short" not in got[0]["evidence"], got


def test_a_token_from_the_same_company_under_another_payer_id_leaves_the_denial_listed(kind):
    """The token came under another payer id of the company (TC002, the same payer group 'Testcare Health'): the denying
    payer's own answer, measured like any of its answers. Before: another payer id read as another payer, and the token
    closed the denial while the self-audit counted the rest."""
    _denied_then(kind.conn, [("99213", 150, 3.50, [("CO", "45", 146.50)], SVC, {"allowed": 3.50})], payer=dict(TC, payer_id="TC002"))
    detect(kind)
    got = items(kind.conn, "ZZ00T0111")
    assert [(i["work_state"], i["status"], i["shortfall_cents"]) for i in got] == [("work_now", "open", 8650)], got
    assert got[0]["evidence"]["paid_short"]["paid_cents"] == 350, got
    assert audit_line(kind.conn, "ZZ00T0111|2026-09-10|99213") == [("listed", 8650)]


@pytest.mark.parametrize("payer, want", [
    (dict(payer="TEST BENEFIT ADMINISTRATORS", payer_id="TB001"), ("done", "resolved", 9000)),
    (dict(payer="TPA TEST ADMINISTRATORS", payer_id="TT002"), ("work_now", "open", 6000)),
], ids=["another_administrator", "the_same_administrator_under_another_id"])
def test_in_a_group_of_many_payers_the_payers_name_says_whose_answer_it_is(kind, payer, want):
    """The self-funded plans' administrators are one payer group of many payers (MANY_PAYER_GROUPS). The claim sent to
    another administrator, which paid $30 as the payer that pays first, is that payer's answer at its own rate: the
    denial closes on it. The denying administrator's own $30 under another payer id is its answer, measured like any: $30
    of its $90 leaves $60 listed."""
    c = kind.conn
    tpa = dict(payer="TPA TEST ADMINISTRATORS", payer_id="TT001")
    usual(c, payer=tpa)
    remit(c, "2026-09-25", "ZZ00T0111C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **tpa)
    remit(c, "2026-10-20", "ZZ00T0111C002", [("99213", 150, 30, [("CO", "45", 120)], SVC, {"allowed": 30})], **payer)
    detect(kind)
    got = items(kind.conn, "ZZ00T0111")
    assert [(i["pcn"], i["work_state"], i["status"], i["shortfall_cents"]) for i in got] == [("ZZ00T0111C001",) + want], got
    assert ("paid_short" in got[0]["evidence"]) == (want[0] == "work_now"), got


def test_the_run_lets_go_of_its_index_of_lines_by_key(kind):
    """_paid_short reads who paid a later answer through an index of the lines by key, built once a run when first asked:
    the line rules let go of it when they end, as of every index only they read (the serverless host's memory)."""
    _denied_then(kind.conn, [("99213", 150, 3.50, [("CO", "45", 146.50)], SVC, {"allowed": 3.50})])
    kind.reopen()
    det = Detector(kind.store, "d1", today=TODAY)
    det.run()
    assert det.paid_short and "_line_by_key" not in det.__dict__


@pytest.mark.parametrize("paid, pr", [(44, 0), (31, 27)], ids=["44_alone", "31_and_27_on_the_patient"])
def test_a_level_denial_sized_at_the_rest_is_never_settled_by_the_payment_it_is_sized_net_of(kind, paid, pr):
    """The level denial (DOWNCODE_LEVEL_DENIED) is a downcoding, which the item states settle at 95% of its size, and its
    size is what the later payment left: $46 of the visit's $90 after $44, $32 after $31 and $27 on the patient's share.
    That payment is in its size already, so it never pays the rest. Before, it read as 95% of the rest it left: the
    states closed the item (done, paid_later_835) and the self-audit counted the rest as a gap. Money beyond it settles it:
    the payer paid the rest on a third answer."""
    c = kind.conn
    usual(c)
    remit(c, "2026-09-25", "ZZ00T0119C001", [("99213", 150, 0, [("CO", "150", 150)], SVC)], **TC)
    adj = [("CO", "45", 150 - paid - pr)] + ([("PR", "2", pr)] if pr else [])
    remit(c, "2026-10-20", "ZZ00T0119C002", [("99213", 150, paid, adj, SVC, {"allowed": paid + pr})], **TC)
    detect(kind)
    c = kind.conn
    got = items(c, "ZZ00T0119")
    rest = 9000 - 100 * (paid + pr)
    assert [(i["signal"], i["work_state"], i["state_rule"], i["shortfall_cents"]) for i in got] == \
        [("DOWNCODE_LEVEL_DENIED", "work_now", "open", rest)], got
    assert got[0]["evidence"]["paid_short"]["paid_cents"] == 100 * paid, got
    assert audit_line(c, "ZZ00T0119|2026-09-10|99213") == [("listed", rest)]
    remit(c, "2026-11-02", "ZZ00T0119C003", [("99213", 150, rest / 100, [("CO", "45", 150 - rest / 100)], SVC, {"allowed": rest / 100})],
          **TC)
    detect(kind)
    got = items(kind.conn, "ZZ00T0119")
    assert [(i["signal"], i["work_state"]) for i in got] == [("DOWNCODE_LEVEL_DENIED", "done")], got
    assert audit_line(kind.conn, "ZZ00T0119|2026-09-10|99213") == []


@pytest.mark.parametrize("status", ["in_progress", "appealed"], ids=["started", "sent"])
@pytest.mark.parametrize("more, rest", [
    ([("99213", 150, 5, [("CO", "45", 145)], SVC, {"allowed": 5})], 4500),
    ([("99213", 150, 5, [("CO", "45", 105), ("OA", "23", 40)], SVC, {"allowed": 45})], 4500),
], ids=["five_more", "five_more_allowed_45"])
def test_a_worked_review_whose_claims_were_all_paid_more_since_closes_with_its_proof(kind, status, more, rest):
    """DN2 fourth review (a problem already on the base): a person works the routine-rate review that lists the corrected
    claim C002 ($32 of $40 allowed, the denial closed on it), Started or Sent, then the payer pays $5 more on the service
    (C003). Every claim of the review was paid more since, so detection closes the review as paid on that money
    (_emit_pattern_settled, as a Sent item closes when the payer pays), but its paid_later named no claim and no trace:
    the critical per-run check that every automatic closure carries its proof failed on it. That put the run in safe
    mode, which holds every automatic closure of the practice and kept the review listed at its $50 beside C003's own
    underpayment of $45 (allowed $45): $95 on the lists for $45 of money. The closure now names the newest payment that
    answered the review's claims again (its claim and trace): the checks pass, the review is paid with the $5 it brought,
    and the rest is on C003's own item alone, as when the review is marked Lost. The rest is $45 whichever way the payer states
    the $5: as an allowed amount of its own beside the $40 (the two payments add up, the owner's decision 2 of 22 Dec 2026:
    until then that case left an open item of $0) or as $45 in all."""
    _paid_in_a_review(kind.conn, "routine", 40)
    detect(kind)
    c = kind.conn
    fid = c.execute("SELECT finding_id FROM findings WHERE signal = 'SECOND_RATE' AND COALESCE(stale, 0) = 0").fetchone()[0]
    assert actions.apply_status(c, fid, status, notes="Raised with the payer's representative", actor="tester")
    c.commit()
    remit(c, "2026-11-10", "ZZ00T0118C003", more, **TC)
    det = _run(kind, today="2026-11-23")
    c = kind.conn
    assert failing_checks(det) == []
    st, rec, ev = c.execute("SELECT status, recovered_cents, evidence FROM findings WHERE finding_id = ?", (fid,)).fetchone()
    pl = json.loads(ev)["paid_later"]
    assert (st, rec, pl["claim"], pl["payment_date"], pl["paid_cents"]) == ("resolved", 500, "ZZ00T0118C003", "2026-11-10", 500), pl
    assert pl["trace"], pl
    open_ = [(r[0], r[1]) for r in c.execute("""SELECT signal, shortfall_cents FROM findings WHERE COALESCE(stale, 0) = 0
                                                AND work_state IN ('work_now', 'waiting')""")]
    assert open_ == [("UNDERPAID_VS_OWN_RATE", rest)], open_


# the words hold for every status a person may have left: a review marked Lost or Let go is closed, by that person, never as
# paid (gate L1: 'so it was not closed' was untrue of those)
TAKEN_BACK_HINT = ("Every claim of this review was taken back since, and the payer pays no more on any of them than it first did. "
                   "Nothing was recovered, so it was not closed as paid. Each claim's own item shows what the payer did: check there "
                   "before asking the payer about this review")


@pytest.mark.parametrize("status, state", [("in_progress", "work_now"), ("appealed", "waiting"), ("lost", "accepted"),
                                           ("dismissed", "accepted")], ids=["started", "sent", "lost", "let_go"])
@pytest.mark.parametrize("repaid", [None, 20], ids=["nothing_paid_since", "paid_again_less"])
def test_a_worked_review_whose_claims_were_all_taken_back_stays_as_the_person_left_it(kind, status, state, repaid):
    """N1 of the gate (a problem already on the base): a person works the routine-rate review that lists the corrected
    claim C002 ($32 of $40 allowed, the denial closed on it), then the payer takes C002's payment back (claim status 22)
    and pays nothing on it since, or pays it again for less ($20 of $25 allowed). Every claim of the review left it as
    taken back, so detection closed it as paid (_emit_pattern_settled) with $0 recovered and no payment to name: the
    critical per-run check that every automatic closure carries its proof failed on every run, and safe mode held every
    automatic closure of the practice. The review kept its $50 in Work now, and the denial C001 stayed Done with $32
    'recovered' that the payer had taken back. A review marked Lost or Let go read 'A later payment was found', though
    none was. Nothing was recovered, so nothing closes: the review stays as the person left it, with a note that its
    claims were taken back. The checks pass. The takeback is worked where the takeback rules put it: the denial, listed
    again with the takeback named, or the payer's new answer, listed short of its rate. A payment that brings more on
    the claim since closes the review as paid with its proof, as before."""
    _lk, paid = _paid_in_a_review(kind.conn, "routine", 40)
    detect(kind)
    c = kind.conn
    fid = c.execute("SELECT finding_id FROM findings WHERE signal = 'SECOND_RATE' AND COALESCE(stale, 0) = 0").fetchone()[0]
    assert actions.apply_status(c, fid, status, notes="Raised with the payer's representative", actor="tester")
    c.commit()
    remit(c, "2026-11-10", "ZZ00T0118C002", [("99213", -150, -paid, [("PR", "2", -8), ("CO", "45", -110)], SVC, {"allowed": -40})],
          status="22", **TC)
    if repaid:
        remit(c, "2026-11-12", "ZZ00T0118C002", [("99213", 150, repaid, [("PR", "2", 5), ("CO", "45", 125)], SVC, {"allowed": 25})], **TC)
    for day in ("2026-11-23", "2026-11-24"):
        det = _run(kind, today=day)
        assert failing_checks(det) == [], day
        assert not (det.selfcheck.get("safe_mode") or {}).get("on"), det.selfcheck.get("safe_mode")
    c = kind.conn
    row = c.execute("""SELECT status, work_state, shortfall_cents, recovered_cents, auto_note, hint, evidence FROM findings
                       WHERE finding_id = ? AND COALESCE(stale, 0) = 0""", (fid,)).fetchone()
    assert row is not None
    st, ws, short, rec, auto_note, hint, ev = row = tuple(row)
    assert (st, ws, short, rec, auto_note, hint) == (status, state, 5000, None, None, TAKEN_BACK_HINT), row
    ev = json.loads(ev)
    assert "paid_later" not in ev and [x[2] for x in ev["left"]] == ["taken back"], ev
    got = {(r[0], r[1]): r[2:] for r in c.execute("""SELECT signal, patient_control_number, work_state, status, shortfall_cents, hint
                                                     FROM findings WHERE patient_control_number LIKE 'ZZ00T0118%'
                                                     AND COALESCE(stale, 0) = 0""")}
    if repaid is None:
        # the denial carries the service again, the takeback named on it
        ws_d, st_d, _short_d, hint_d = got[("DENIED_MISSING_INFO", "ZZ00T0118C001")]
        assert (ws_d, st_d) == ("work_now", "open") and hint_d.endswith("then taken back by Testcare Health on 2026-11-10: this "
                                                                         "denial stands"), got
        assert len(got) == 1, got
    else:
        # the payer's new answer, $25 allowed of its usual $90, is listed short of its rate
        assert got[("UNDERPAID_VS_OWN_RATE", "ZZ00T0118C002")][:3] == ("work_now", "open", 6500), got
    # the payer pays the claim at its usual rate since: the review closes as paid, with that payment as its proof
    remit(c, "2026-12-01", "ZZ00T0118C002", [("99213", 150, 72, [("PR", "2", 18), ("CO", "45", 60)], SVC, {"allowed": 90})], **TC)
    det = _run(kind, today="2026-12-03")
    assert failing_checks(det) == []
    c = kind.conn
    st, rec, ev = c.execute("SELECT status, recovered_cents, evidence FROM findings WHERE finding_id = ?", (fid,)).fetchone()
    if status in ("lost", "dismissed"):
        assert (st, rec) == (status, None), (st, rec)       # a person's decision stands
        return
    pl = json.loads(ev)["paid_later"]
    assert (st, pl["claim"], pl["payment_date"]) == ("resolved", "ZZ00T0118C002", "2026-12-01") and rec > 0 and pl["trace"], (st, rec, pl)


def test_a_sent_review_whose_six_claims_were_all_taken_back_stays_sent_beside_their_takebacks(kind):
    """N1 of the gate in a review of ordinary claims: TESTCARE HEALTH paid six visits at its routine $40 (its usual is $90),
    one review of $300 a person marked Sent. The payer then took back all six payments and paid nothing since. Before,
    the review closed as paid with $0 recovered and no payment to name, and safe mode held the practice's closures. Now
    it stays Sent, with the note, and each takeback is its own item at what the payer took back."""
    c = kind.conn
    _visits(c, 90, 24, 800)
    _visits(c, 40, 6, 850, svc="2026-09-01", paid_on="2026-09-05")
    detect(kind)
    c = kind.conn
    fid, short = c.execute("SELECT finding_id, shortfall_cents FROM findings WHERE signal = 'SECOND_RATE' AND COALESCE(stale, 0) = 0").fetchone()
    assert short == 30000
    assert actions.apply_status(c, fid, "appealed", notes="Asked the payer to reprice", actor="tester")
    c.commit()
    for i in range(6):
        remit(c, "2026-11-10", f"ZZ00T{850 + i:04d}C001", [("99213", -150, -32, [("PR", "2", -8), ("CO", "45", -110)], "2026-09-01",
                                                          {"allowed": -40})], status="22", **TC)
    det = _run(kind, today="2026-11-23")
    assert failing_checks(det) == []
    c = kind.conn
    got = sorted(tuple(r) for r in c.execute("""SELECT signal, work_state, status, shortfall_cents, hint FROM findings
                                                WHERE category <> 'info' AND COALESCE(stale, 0) = 0"""))
    assert got == [("SECOND_RATE", "waiting", "appealed", 30000, TAKEN_BACK_HINT)] + [("TAKEBACK", "work_now", "open", 3200, None)] * 6, got


# ------------------------------------------- DN2 second review: a supplement's share sent with claim status 1 is no first payer
KYM = dict(payer="KY MEDICARE", payer_id="MCRKY", cfi="MB")         # tests/test_fx_ledger.py's invented Medicare
SUPP = dict(payer="TESTGAP SUPPLEMENT", payer_id="TGAP1")           # ... and its invented supplement (a group of many payers)
SUPP_KEY = "ZZ00T0141|2026-09-10|99213"


def _medicares_token_then(c, share: list, status: str = "1", at_claim: tuple | None = None, token: bool = True) -> None:
    """Medicare's usual $90 for the visit and its denial (CO-16, claim C001); then on the corrected claim (C002) Medicare's
    token ($3.50 of the $4.38 it allowed, the $0.88 coinsurance on the patient: PR-2), and a week later the supplement's
    answer of that claim: `share`'s lines, with claim status `status` and `at_claim` (group, reason, dollars) written at the
    claim's level. `token` False: Medicare paid nothing since, only the supplement answered."""
    usual(c, payer=KYM)
    remit(c, "2026-09-25", "ZZ00T0141C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **KYM)
    if token:
        remit(c, "2026-10-20", "ZZ00T0141C002", [("99213", 150, 3.50, [("PR", "2", 0.88), ("CO", "45", 145.62)], SVC, {"allowed": 4.38})],
              **KYM)
    lk = remit(c, "2026-10-27", "ZZ00T0141C002", share, status=status, **SUPP)[0]
    if at_claim:
        tk, ck = c.execute("SELECT transaction_key, claim_key FROM lines WHERE line_key = ?", (lk,)).fetchone()
        c.execute("""INSERT INTO adjustments (transaction_key, claim_key, line_key, level, group_code, reason_code, amount_cents)
                     VALUES (?, ?, NULL, 'claim', ?, ?, ?)""", (tk, ck, at_claim[0], at_claim[1], int(round(at_claim[2] * 100))))
        c.commit()


@pytest.mark.parametrize("share, status, at_claim", [
    ([("99213", 150, 0.88, [("OA", "23", 149.12)], SVC)], "1", None),                 # the prior payer's adjudication (OA-23)
    ([("99213", 150, 0.88, [("OA", "22", 149.12)], SVC)], "1", None),                 # covered by another payer (OA-22)
    ([("99213", 150, 0.88, [("CO", "45", 149.12)], SVC)], "1", ("OA", "23", 3.50)),   # OA-23 on the claim: Medicare's $3.50
    ([("99213", 150, 0.88, [("OA", "23", 149.12)], SVC)], "2", None),                 # the same share as status 2: as before
], ids=["status_1_oa23", "status_1_oa22", "status_1_oa23_on_the_claim", "status_2"])
def test_a_supplements_share_sent_with_claim_status_1_is_no_other_payers_payment(kind, share, status, at_claim):
    """Medicare denied the visit (CO-16), then paid $3.50 on the corrected claim and put the $0.88 coinsurance on the
    patient, which the supplement paid with claim status 1 and CARC 22 or 23 on its line or its claim: processed after
    Medicare's answer, a second payer's share (fx-ledger-r1-3, _after_other_payer), never another payer's payment as the
    payer that pays first. The denial stays listed 'Partly paid' at $85.62, the same item as with the share sent with
    claim status 2: Medicare's $90 less the $4.38 it allowed, its $3.50 and the coinsurance the supplement paid, counted
    once. Before: the share read as another payer's answer at its own rate, the denial closed (done, $4.38 recovered) and
    the self-audit counted the rest as a gap. The self-audit finds the line held by the item (its own dollars count the
    supplement's $0.88 beside the coinsurance it paid, as they do for the share sent with claim status 2)."""
    c = kind.conn
    _medicares_token_then(c, share, status, at_claim)
    detect(kind)
    c = kind.conn
    got = items(c, "ZZ00T0141")
    assert [(i["pcn"], i["signal"], i["work_state"], i["status"], i["shortfall_cents"], i["recovered_cents"] or 0) for i in got] == \
        [("ZZ00T0141C001", "DENIED_MISSING_INFO", "work_now", "open", 8562, 0)], got
    ps = got[0]["evidence"]["paid_short"]
    assert (ps["claims"], ps["paid_cents"], ps["patient_cents"], ps["left_cents"]) == (["ZZ00T0141C002"], 350, 88, 8562), ps
    assert got[0]["hint"].startswith("Partly paid on claim ZZ00T0141C002 (2026-10-20): $3.50 and $0.88 on the patient's share of "
                                     "the $90.00 this service brings, $85.62 left"), got[0]["hint"]
    assert [lst for lst, _cents in audit_line(c, SUPP_KEY)] == ["listed"]


@pytest.mark.parametrize("share, token, closed", [
    ([("99213", 150, 0.88, [("CO", "45", 149.12)], SVC)], True, True),       # no CARC 22 or 23: the payer that pays first
    ([("99213", 150, 45, [("OA", "23", 105)], SVC)], True, True),            # a share of half the $90 or more
    ([("99213", 150, 0.88, [("OA", "23", 149.12)], SVC)], False, False),     # its share alone: Medicare paid nothing since
], ids=["as_the_payer_that_pays_first", "half_or_more", "the_share_alone"])
def test_what_a_supplements_status_1_answer_does_to_medicares_denial(kind, share, token, closed):
    """The guards: the supplement's status 1 answer with no CARC 22 or 23 is its answer as the payer that pays first, at its
    own rate, and closes the denial at any amount, as before. Its share of half the expected amount or more pays the
    denial, as paid_cover counts a secondary's: closed, as before. Its $0.88 share alone, Medicare having paid nothing
    since, is no later payment of Medicare's denial, as the same share sent with claim status 2 is not: the denial stays
    listed, never 'Partly paid' by it. Before: closed on the supplement's $0.88."""
    _medicares_token_then(kind.conn, share, token=token)
    detect(kind)
    got = items(kind.conn, "ZZ00T0141")
    if closed:
        assert [(i["work_state"], i["status"]) for i in got] == [("done", "resolved")], got
        return
    assert [(i["work_state"], i["status"], i["recovered_cents"] or 0) for i in got] == [("work_now", "open", 0)], got
    assert "paid_short" not in got[0]["evidence"] and "paid_later" not in got[0]["evidence"], got
    assert not str(got[0]["hint"] or "").startswith("Partly paid"), got
    assert [lst for lst, _cents in audit_line(kind.conn, SUPP_KEY)] == ["listed"]


def test_the_denying_payers_own_answer_after_another_payers_is_its_own_payment(kind):
    """Whose share it is: TESTCARE HEALTH denied the visit as the payer that pays first, then answered the corrected claim
    itself with claim status 1 and OA-23 (processed after another payer's answer, none on file), paying $3.50. That is the
    denying payer's own payment, measured like any of its answers: $86.50 left, listed. Only another payer's answer
    processed after another payer's is a second payer's share."""
    _denied_then(kind.conn, [("99213", 150, 3.50, [("OA", "23", 146.50)], SVC, {"allowed": 3.50})])
    detect(kind)
    got = items(kind.conn, "ZZ00T0111")
    assert [(i["work_state"], i["status"], i["shortfall_cents"]) for i in got] == [("work_now", "open", 8650)], got
    assert got[0]["evidence"]["paid_short"]["paid_cents"] == 350, got


# ------------------------------- DN2 third review: another payer's share alone reads the same with claim status 1 as with 2
SHARE = [("99213", 150, 0.88, [("OA", "23", 149.12)], SVC)]      # the supplement's $0.88 coinsurance, OA-23 for the rest
SECOND_HINT = ("{who} paid {paid} as secondary on {on}, and its remittance says a prior payer settled {prior} of this service: "
               "no such payment is on file. Look it up before appealing this denial; "
               "the secondary's share is not an underpayment.")      # archive_rules.second_payer_share's words


def _run(kind, today: str = TODAY) -> Detector:
    """detect's run, the Detector returned for its per-run checks."""
    kind.reopen()
    det = Detector(kind.store, "d1", today=today)
    det.run()
    return det


def failing_checks(det: Detector) -> list[tuple]:
    """The run's checks that failed, or could not run (the 835 feed's age aside: these worlds' remittances are weeks old)."""
    return [(x["id"], x["status"], x.get("n")) for x in det.selfcheck["checks"]
            if x["status"] in ("fail", "error") and x["id"] != "feed_835"]


@pytest.mark.parametrize("status", ["1", "19", "2"], ids=["status_1", "status_19", "status_2"])
def test_a_supplements_share_alone_reads_the_same_with_claim_status_1_or_2(kind, status):
    """Medicare denied the visit (CO-16; its usual $90), then only the supplement's $0.88 with OA-23 came on the corrected
    claim: Medicare's own answer of that claim is not on file. A Medigap pays the coinsurance only on a service Medicare
    approved, so Medicare most likely paid on a remittance that is not on file. Sent with claim status 2, the denial is
    worth Medicare's 80 percent ($72: the supplement's 20 percent stands, answered_worth's K14), with the hint to look up
    the primary's payment before appealing (archive_rules.second_payer_share), 'Check first', never in a bulk appeal. Sent
    with claim status 1 or 19 after Medicare's answer (CARC 22 or 23: fx-ledger-r1-3) it is the same share: the same item.
    Before: listed at $90 with no hint (684a1d1 kept it listed, never closed on the $0.88, and the page said nothing). The
    self-audit finds the line held by the item, and the run's checks pass."""
    c = kind.conn
    _medicares_token_then(c, SHARE, status, token=False)
    det = _run(kind)
    c = kind.conn
    got = items(c, "ZZ00T0141")
    assert [(i["pcn"], i["signal"], i["work_state"], i["state_rule"], i["status"], i["shortfall_cents"], i["expected_cents"])
            for i in got] == [("ZZ00T0141C001", "DENIED_MISSING_INFO", "work_now", "check_first", "open", 7200, 7200)], got
    assert got[0]["hint"] == SECOND_HINT.format(who="TESTGAP SUPPLEMENT", paid="$0.88", on="2026-10-27", prior="$149.12"), got[0]
    ev = got[0]["evidence"]
    assert ev["basis"].endswith("Medicare's 80 percent of it ($72.00): another payer paid the coinsurance on this service ($0.88), "
                                "so only Medicare's share is missing"), ev["basis"]
    assert ev["archive_rule"]["reclass"] == "secondary_paid", ev
    assert "paid_short" not in ev and "paid_later" not in ev, ev
    assert audit_line(c, SUPP_KEY) == [("listed", 8912)]
    assert failing_checks(det) == []


@pytest.mark.parametrize("status", ["1", "2"], ids=["status_1", "status_2"])
@pytest.mark.parametrize("carc, signal", [("16", "DENIED_MISSING_INFO"), ("22", "DENIED_OTHER")],
                         ids=["information_missing", "another_payer_first"])
def test_another_payers_share_under_half_reads_the_same_with_claim_status_1_or_2(kind, carc, signal, status):
    """Not only a supplement's: TESTCARE HEALTH denied the visit (CO-16, information missing; or CO-22, another payer covers
    it first), then OTHERPLAN HEALTH paid $40 on the corrected claim with OA-23 for the $110 a prior payer settled, under
    half of TESTCARE's $90. Sent with claim status 2, TESTCARE's denial keeps its $90 (no Medicare denial: no 80 percent)
    with the hint to look up the primary's payment; sent with claim status 1 after another payer's answer, the same.
    Before: the status 1 share left the denial at $90 with no hint."""
    _denied_then(kind.conn, [("99213", 150, 40, [("OA", "23", 110)], SVC, {"allowed": 40})], payer=dict(OTHER, status=status),
                 carc=carc)
    det = _run(kind)
    got = items(kind.conn, "ZZ00T0111")
    assert [(i["signal"], i["work_state"], i["state_rule"], i["status"], i["shortfall_cents"], i["expected_cents"]) for i in got] == \
        [(signal, "work_now", "check_first", "open", 9000, 9000)], got
    assert got[0]["hint"] == SECOND_HINT.format(who="OTHERPLAN HEALTH", paid="$40.00", on="2026-10-20", prior="$110.00"), got[0]
    assert failing_checks(det) == []


@pytest.mark.parametrize("status", ["1", "2"], ids=["status_1", "status_2"])
def test_a_supplements_share_before_medicares_denial_sizes_it_at_medicares_share_with_either_status(kind, status):
    """The other side of K14's reading: the supplement's $0.88 with OA-23 came before Medicare's denial of the claim (on
    Medicare's earlier answer, not on file), and no Medicare payment of the service stands. Sent with claim status 2, the
    denial is sized at Medicare's 80 percent ($72): the supplement's 20 percent stands, so only Medicare's share is
    missing. Sent with claim status 1 after another payer's answer, it is the same share, sized the same (before: $90).
    It came before the denial, so it is no later payment of it: no hint, nothing closed."""
    c = kind.conn
    usual(c, payer=KYM)
    remit(c, "2026-09-15", "ZZ00T0141C001", SHARE, status=status, **SUPP)
    remit(c, "2026-09-25", "ZZ00T0141C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **KYM)
    det = _run(kind)
    got = items(kind.conn, "ZZ00T0141")
    assert [(i["signal"], i["work_state"], i["state_rule"], i["shortfall_cents"], i["expected_cents"], i["hint"]) for i in got] == \
        [("DENIED_MISSING_INFO", "work_now", "open", 7200, 7200, None)], got
    assert "Medicare's 80 percent of it ($72.00): another payer paid the coinsurance on this service ($0.88)" in got[0]["evidence"]["basis"]
    assert failing_checks(det) == []


@pytest.mark.parametrize("share, status, want", [
    ([("99213", 150, 0.88, [("CO", "45", 149.12)], SVC)], "1", ("done", "resolved", 9000, 9000, 88)),
    ([("99213", 150, 40, [("OA", "23", 110)], SVC)], "1", ("work_now", "open", 9000, 9000, None)),
    ([("99213", 150, 40, [("OA", "23", 110)], SVC)], "2", ("work_now", "open", 9000, 9000, None)),
], ids=["no_carc_22_or_23", "forty_status_1", "forty_status_2"])
def test_what_the_supplements_answer_alone_does_to_the_size_of_medicares_denial(kind, share, status, want):
    """K14's guards, Medicare having paid nothing since. The supplement's status 1 answer with no CARC 22 or 23 is its answer
    as the payer that pays first, never a coinsurance paid on Medicare's answer: the denial closes on it at its own rate
    (as before) and keeps Medicare's $90 as its size. Its $40 share with OA-23 is under half of the $90 but half of
    Medicare's 80 percent or more: no coinsurance (K14 resizes only where the share stays under half of Medicare's 80
    percent), so the denial keeps its $90 and stays listed, with either claim status (DN2 fourth review; fa73754 sized it
    at $72 and closed it on the supplement's $40 as paid, and so did the share sent with claim status 2 before)."""
    _medicares_token_then(kind.conn, share, status, token=False)
    det = _run(kind)
    got = items(kind.conn, "ZZ00T0141")
    assert [(i["work_state"], i["status"], i["shortfall_cents"], i["expected_cents"], i["recovered_cents"]) for i in got] == [want], got
    assert failing_checks(det) == []


@pytest.mark.parametrize("status", ["1", "2"], ids=["status_1", "status_2"])
@pytest.mark.parametrize("paid", [36, 44.99], ids=["half_of_medicares_share", "a_cent_under_half"])
def test_a_supplements_share_of_half_medicares_80_percent_alone_stays_listed_at_the_whole_worth(kind, paid, status):
    """DN2 fourth review: the supplement's share alone with OA-23, at least half of Medicare's 80 percent ($36 of $72) but
    under half of the $90. Read as the coinsurance (K14) it sized the denial at $72, and then the share itself was half of
    that size and closed Medicare's denial as paid: Medicare's $72 dropped off the list with nothing of Medicare's on
    file, and the self-audit counted a gap. A supplement's payment never pays Medicare's share. K14 resizes only where the
    share stays a share at the new size (under half of it), so here the denial keeps its $90, stays in Work now, 'Check
    first', with the hint to look up the primary's payment, and the self-audit finds the line listed. Both claim statuses
    read alike (status 2 closed it too before)."""
    _medicares_token_then(kind.conn, [("99213", 150, paid, [("OA", "23", round(150 - paid, 2))], SVC)], status, token=False)
    det = _run(kind)
    c = kind.conn
    got = items(c, "ZZ00T0141")
    assert [(i["work_state"], i["state_rule"], i["status"], i["shortfall_cents"], i["expected_cents"]) for i in got] == \
        [("work_now", "check_first", "open", 9000, 9000)], got
    assert got[0]["hint"] == SECOND_HINT.format(who="TESTGAP SUPPLEMENT", paid=f"${paid:,.2f}", on="2026-10-27",
                                                prior=f"${150 - paid:,.2f}"), got[0]
    assert "80 percent" not in got[0]["evidence"]["basis"], got[0]
    assert [lst for lst, _cents in audit_line(c, SUPP_KEY)] == ["listed"]
    assert failing_checks(det) == []


@pytest.mark.parametrize("status", ["1", "2"], ids=["status_1", "status_2"])
def test_a_supplements_share_under_half_medicares_80_percent_alone_is_still_sized_at_medicares_share(kind, status):
    """The other side of the guard: the supplement's $18 share alone (the usual coinsurance of the $90), under half of
    Medicare's $72: the denial is sized at Medicare's 80 percent, 'Check first', with the hint, as the $0.88 share is."""
    _medicares_token_then(kind.conn, [("99213", 150, 18, [("OA", "23", 132)], SVC)], status, token=False)
    det = _run(kind)
    got = items(kind.conn, "ZZ00T0141")
    assert [(i["work_state"], i["state_rule"], i["status"], i["shortfall_cents"], i["expected_cents"]) for i in got] == \
        [("work_now", "check_first", "open", 7200, 7200)], got
    assert "Medicare's 80 percent of it ($72.00): another payer paid the coinsurance on this service ($18.00)" in \
        got[0]["evidence"]["basis"], got[0]
    assert failing_checks(det) == []


@pytest.mark.parametrize("status", ["1", "2"], ids=["status_1", "status_2"])
def test_another_payers_payment_of_the_whole_worth_closes_medicares_denial_with_all_it_brought(kind, status):
    """Another payer's payment with OA-23 of half Medicare's $90 or more is no coinsurance: the denial closes on it, keeps its
    $90 and records the $90 it brought. Before (fa73754, and with claim status 2 before it): sized at $72, the recovery
    capped at $72, and the basis said 'another payer paid the coinsurance on this service ($90.00)'."""
    _medicares_token_then(kind.conn, [("99213", 150, 90, [("OA", "23", 60)], SVC)], status, token=False)
    det = _run(kind)
    got = items(kind.conn, "ZZ00T0141")
    assert [(i["work_state"], i["status"], i["expected_cents"], i["recovered_cents"]) for i in got] == \
        [("done", "resolved", 9000, 9000)], got
    assert "80 percent" not in got[0]["evidence"]["basis"], got[0]
    assert failing_checks(det) == []


def test_a_plan_that_pays_medicares_deductible_closes_the_denial_with_all_it_brought(kind):
    """Medicare's corrected answer allowed the $90 and put it all on the deductible (PR-1, paid nothing), then a plan that
    pays the Part B deductible paid the $90 with claim status 1 and OA-23: the denial closes and the service brought $90.
    Before (fa73754): sized at $72, $72 recovered."""
    c = kind.conn
    usual(c, payer=KYM)
    remit(c, "2026-09-25", "ZZ00T0141C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **KYM)
    remit(c, "2026-10-20", "ZZ00T0141C002", [("99213", 150, 0, [("PR", "1", 90), ("CO", "45", 60)], SVC, {"allowed": 90})], **KYM)
    remit(c, "2026-10-27", "ZZ00T0141C002", [("99213", 150, 90, [("OA", "23", 60)], SVC)], status="1", **SUPP)
    det = _run(kind)
    got = items(kind.conn, "ZZ00T0141")
    assert [(i["work_state"], i["status"], i["expected_cents"], i["recovered_cents"]) for i in got] == \
        [("done", "resolved", 9000, 9000)], got
    assert failing_checks(det) == []


def test_medicares_own_answer_under_another_payer_id_is_never_another_payers_share(kind):
    """Whose share it is, for K14 too: Medicare denied the visit, then answered the corrected claim itself under another
    payer id (the same payer group), with claim status 1 and OA-23, paying $3.50. That is Medicare's own payment, measured
    like any of its answers ($86.50 left, 'Partly paid'), never another payer's coinsurance that would size the denial at
    Medicare's 80 percent: by its payer group, as later_payment reads who answered, never by the payer id alone."""
    c = kind.conn
    usual(c, payer=KYM)
    remit(c, "2026-09-25", "ZZ00T0141C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **KYM)
    remit(c, "2026-10-20", "ZZ00T0141C002", [("99213", 150, 3.50, [("OA", "23", 146.50)], SVC, {"allowed": 3.50})],
          **dict(KYM, payer_id="MCRKY2"))
    det = _run(kind)
    got = items(kind.conn, "ZZ00T0141")
    assert [(i["work_state"], i["status"], i["shortfall_cents"], i["expected_cents"]) for i in got] == \
        [("work_now", "open", 8650, 9000)], got
    assert got[0]["evidence"]["paid_short"]["paid_cents"] == 350 and "80 percent" not in got[0]["evidence"]["basis"], got[0]
    assert failing_checks(det) == []


@pytest.mark.parametrize("status", ["1", "19", "2"], ids=["share_status_1", "share_status_19", "share_status_2"])
def test_medicares_token_under_another_of_its_payer_ids_beside_the_supplements_share(kind, status):
    """DN2 fourth review: 'Medicare paid the service again since' (K14's `again`) reads Medicare's own payment by its
    payer group, as `other` does. Medicare's CO-16 denial, then its token ($3.50 of the $4.38 it allowed, PR-2 $0.88)
    under another of its payer ids (MCRKY2: the same name and payer group), and the supplement's $0.88 with OA-23.
    Medicare's own payment stands, so the denial keeps its whole worth: $85.62 left, as with its own payer id. Before: the
    share sized the denial at Medicare's 80 percent and left $67.62 ($18 under), with claim status 1, 19 or 2."""
    c = kind.conn
    usual(c, payer=KYM)
    remit(c, "2026-09-25", "ZZ00T0141C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **KYM)
    remit(c, "2026-10-20", "ZZ00T0141C002", [("99213", 150, 3.50, [("PR", "2", 0.88), ("CO", "45", 145.62)], SVC, {"allowed": 4.38})],
          **dict(KYM, payer_id="MCRKY2"))
    remit(c, "2026-10-27", "ZZ00T0141C002", SHARE, status=status, **SUPP)
    det = _run(kind)
    got = items(kind.conn, "ZZ00T0141")
    assert [(i["work_state"], i["status"], i["shortfall_cents"], i["expected_cents"]) for i in got] == \
        [("work_now", "open", 8562, 9000)], got
    assert got[0]["evidence"]["paid_short"]["left_cents"] == 8562 and "80 percent" not in got[0]["evidence"]["basis"], got[0]
    assert failing_checks(det) == []


@pytest.mark.parametrize("status", ["1", "2"], ids=["share_status_1", "share_status_2"])
def test_medicares_payment_under_another_of_its_payer_ids_beside_the_share_recovers_the_whole_worth(kind, status):
    """Medicare's CO-16 denial, then Medicare paid the corrected claim in full under another of its payer ids ($72, PR-2
    $18) and the supplement paid the $18 with OA-23: the denial closes, and the service brought $90, as with Medicare's own
    payer id. Before: the share sized the denial at $72 and the closure recorded $72 recovered."""
    c = kind.conn
    usual(c, payer=KYM)
    remit(c, "2026-09-25", "ZZ00T0141C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **KYM)
    remit(c, "2026-10-20", "ZZ00T0141C002", [("99213", 150, 72, [("PR", "2", 18), ("CO", "45", 60)], SVC, {"allowed": 90})],
          **dict(KYM, payer_id="MCRKY2"))
    remit(c, "2026-10-27", "ZZ00T0141C002", [("99213", 150, 18, [("OA", "23", 132)], SVC)], status=status, **SUPP)
    det = _run(kind)
    got = items(kind.conn, "ZZ00T0141")
    assert [(i["work_state"], i["status"], i["expected_cents"], i["recovered_cents"]) for i in got] == \
        [("done", "resolved", 9000, 9000)], got
    assert failing_checks(det) == []


def test_medicares_part_payment_under_another_of_its_payer_ids_beside_a_status_2_share_stays_listed(kind):
    """Medicare's CO-16 denial, then Medicare paid $40 of the $50 it allowed under another of its payer ids (PR-2 $10) and
    the supplement paid the $10 with claim status 2: Medicare's $40 of its $90 settles nothing, so the denial stays in
    Work now, 'Partly paid', at the $40 its payment and the patient's share leave. Before: the share sized it at $72, on
    which Medicare's $40 is half or more, and the denial closed as paid."""
    c = kind.conn
    usual(c, payer=KYM)
    remit(c, "2026-09-25", "ZZ00T0141C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **KYM)
    remit(c, "2026-10-20", "ZZ00T0141C002", [("99213", 150, 40, [("PR", "2", 10), ("CO", "45", 100)], SVC, {"allowed": 50})],
          **dict(KYM, payer_id="MCRKY2"))
    remit(c, "2026-10-27", "ZZ00T0141C002", [("99213", 150, 10, [("OA", "23", 140)], SVC)], status="2", **SUPP)
    det = _run(kind)
    got = items(kind.conn, "ZZ00T0141")
    assert [(i["work_state"], i["status"], i["shortfall_cents"], i["expected_cents"]) for i in got] == \
        [("work_now", "open", 4000, 9000)], got
    assert str(got[0]["hint"]).startswith("Partly paid"), got[0]
    assert failing_checks(det) == []


@pytest.mark.parametrize("status", ["1", "2"], ids=["share_status_1", "share_status_2"])
@pytest.mark.parametrize("medicare_id", ["MCRKY", "MCRKY2"], ids=["its_own_payer_id", "another_of_its_payer_ids"])
def test_medicares_part_payment_beside_the_supplements_share_stays_listed_with_either_status(kind, status, medicare_id):
    """DN2 fourth review (a problem already on the base, in the states): Medicare's CO-16 denial, then Medicare paid $40 of
    the $50 it allowed (PR-2 $10) and the supplement paid the $10 with OA-23. Detection lists the denial 'Partly paid' at
    the $40 left. The states' later-payment proof (states.paid_proof) left out another payer's share sent with claim status
    2, but counted the same share sent with claim status 1 after Medicare's answer: $40 and $10 reached half of the $90,
    and the item went to Done (paid_later_835) with $40 left and its status open. Both statuses now read alike: in Work
    now, 'Partly paid', at $40."""
    c = kind.conn
    usual(c, payer=KYM)
    remit(c, "2026-09-25", "ZZ00T0141C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **KYM)
    remit(c, "2026-10-20", "ZZ00T0141C002", [("99213", 150, 40, [("PR", "2", 10), ("CO", "45", 100)], SVC, {"allowed": 50})],
          **dict(KYM, payer_id=medicare_id))
    remit(c, "2026-10-27", "ZZ00T0141C002", [("99213", 150, 10, [("OA", "23", 140)], SVC)], status=status, **SUPP)
    det = _run(kind)
    got = items(kind.conn, "ZZ00T0141")
    assert [(i["work_state"], i["status"], i["shortfall_cents"], i["expected_cents"]) for i in got] == \
        [("work_now", "open", 4000, 9000)], got
    assert str(got[0]["hint"]).startswith("Partly paid"), got[0]
    assert failing_checks(det) == []


@pytest.mark.parametrize("status", ["1", "2"], ids=["share_status_1", "share_status_2"])
@pytest.mark.parametrize("medicare, share, left", [
    ((40, 50), 10, 4000),           # $40 of the $50 Medicare allowed, the supplement's $10
    ((44, 55), 11, 3500),
    ((36, 45), 9, 4500),
    ((30, 37.5), 7.5, 5250),        # listed before too, at $45: the share counted beside the coinsurance it paid
], ids=["40_of_50", "44_of_55", "36_of_45", "30_of_37_50"])
def test_the_self_audit_counts_medicares_part_payment_beside_the_supplements_share_as_detection_lists_it(kind, status, medicare,
                                                                                                         share, left):
    """N3 of the gate: Medicare's CO-16 denial, then Medicare paid part of the visit (PR-2 the rest of what it allowed) and
    the supplement paid that coinsurance (OA-23, claim status 1 or 2). Detection lists the denial 'Partly paid' at what
    Medicare's payment and the patient's share leave of the usual $90: the supplement's share never counts toward
    settling it. The weekly self-audit added every payer's money, so while Medicare allowed 50 to 62.5 percent of the
    usual amount, its payment and the share reached half of $90, and the audit left the line out as settled: the item's
    money was in no figure. Now the audit leaves the share out too, unless it reaches half on its own, and finds the line
    held by the item at the item's dollars."""
    c = kind.conn
    usual(c, payer=KYM)
    paid, allowed = medicare
    remit(c, "2026-09-25", "ZZ00T0141C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **KYM)
    remit(c, "2026-10-20", "ZZ00T0141C002", [("99213", 150, paid, [("PR", "2", round(allowed - paid, 2)), ("CO", "45", round(150 - allowed, 2))],
                                             SVC, {"allowed": allowed})], **KYM)
    remit(c, "2026-10-27", "ZZ00T0141C002", [("99213", 150, share, [("OA", "23", 150 - share)], SVC)], status=status, **SUPP)
    det = _run(kind)
    assert failing_checks(det) == []
    c = kind.conn
    got = items(c, "ZZ00T0141")
    assert [(i["work_state"], i["status"], i["shortfall_cents"]) for i in got] == [("work_now", "open", left)], got
    assert audit_line(c, SUPP_KEY) == [("listed", left)]


@pytest.mark.parametrize("medicare, share, closed", [
    ((72, 90), 18, True),           # Medicare's own $72 settles it
    ((20, 25), 50, True),           # the share of half the $90 or more settles it, as detection closes it
    (None, 18, False),              # the share alone: Medicare's 80 percent, as detection sizes it
], ids=["medicare_paid_in_full", "a_share_of_half_or_more", "the_share_alone"])
def test_the_self_audit_still_counts_a_supplements_share_where_detection_does(kind, medicare, share, closed):
    """The guards of the rule above: where Medicare paid its 80 percent, or the other payer's share is half the usual
    amount or more, the line is settled for the audit and detection closes the denial; where only the share came, the
    audit counts it as before, at Medicare's 80 percent, the item's own size."""
    c = kind.conn
    usual(c, payer=KYM)
    remit(c, "2026-09-25", "ZZ00T0141C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **KYM)
    if medicare:
        paid, allowed = medicare
        remit(c, "2026-10-20", "ZZ00T0141C002", [("99213", 150, paid, [("PR", "2", round(allowed - paid, 2)), ("CO", "45", round(150 - allowed, 2))],
                                                 SVC, {"allowed": allowed})], **KYM)
    remit(c, "2026-10-27", "ZZ00T0141C002", [("99213", 150, share, [("OA", "23", 150 - share)], SVC)], status="1", **SUPP)
    det = _run(kind)
    assert failing_checks(det) == []
    c = kind.conn
    got = items(c, "ZZ00T0141")
    if closed:
        assert [(i["work_state"], i["status"]) for i in got] == [("done", "resolved")], got
        assert audit_line(c, SUPP_KEY) == []
        return
    assert [(i["work_state"], i["shortfall_cents"]) for i in got] == [("work_now", 7200)], got
    assert audit_line(c, SUPP_KEY) == [("listed", 7200)]


TB2_KEY = "ZZ00T0147|2026-09-10|99213"


def _taken_back_beside_a_share(c, world: str, status: str, share_after: bool, share: float | None = None) -> None:
    """A payment taken back (claim status 22) beside another payer's share as second payer of the same service (OA-23,
    claim status `status`), the share before the takeback or after it (`share_after`). 'denial': Medicare's CO-16 denial,
    then its $40 of the $50 it allowed (PR-2 $10), the supplement's $10, Medicare's $40 taken back. 'medicare': Medicare's
    $72 of $90 and the supplement's $18, Medicare's $72 taken back. 'plan': TESTCARE HEALTH's $72 of $90 and OTHERPLAN
    HEALTH's $18, TESTCARE's $72 taken back. `share`: the share's dollars, if not the coinsurance."""
    if world == "plan":
        _visits(c, 90, 24, 800)
        first, second, paid, allowed = TC, OTHER, 72, 90
    else:
        usual(c, payer=KYM, n=24)
        first, second = KYM, SUPP
        paid, allowed = (40, 50) if world == "denial" else (72, 90)
        if world == "denial":
            remit(c, "2026-09-25", "ZZ00T0147C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **KYM)
    pr, co = round(allowed - paid, 2), round(150 - allowed, 2)
    share = pr if share is None else share
    remit(c, "2026-10-01", "ZZ00T0147C002", [("99213", 150, paid, [("PR", "2", pr), ("CO", "45", co)], SVC, {"allowed": allowed})], **first)
    remit(c, "2026-10-27" if share_after else "2026-10-08", "ZZ00T0147C002",
          [("99213", 150, share, [("OA", "23", round(150 - share, 2))], SVC)], status=status, **second)
    remit(c, "2026-10-20", "ZZ00T0147C002", [("99213", -150, -paid, [("PR", "2", -pr), ("CO", "45", -co)], SVC, {"allowed": -allowed})],
          status="22", **first)


@pytest.mark.parametrize("status", ["1", "2"], ids=["share_status_1", "share_status_2"])
@pytest.mark.parametrize("share_after", [False, True], ids=["share_before", "share_after"])
@pytest.mark.parametrize("world, want", [
    ("denial", ("ZZ00T0147C001", "DENIED_MISSING_INFO", 4000)),
    ("medicare", ("ZZ00T0147C002", "TAKEBACK", 7200)),
    ("plan", ("ZZ00T0147C002", "TAKEBACK", 7200)),
], ids=["medicares_denial_paid_then_taken_back", "medicare_taken_back", "a_plan_taken_back"])
def test_the_self_audit_counts_no_second_payers_share_as_money_back_for_a_takeback(kind, world, want, share_after, status):
    """Gate L2 (round B): Medicare paid $40 of the $50 it allowed on a visit it had denied, the supplement paid the $10
    coinsurance (OA-23, claim status 1 or 2), and Medicare took its $40 back. Detection lists the denial again with the
    takeback named, at the $40 taken back. The weekly self-audit's takeback rule counted the supplement's $10 as money
    that came back for the takeback and counted $30: the patient's coinsurance read as Medicare's money. The same with
    Medicare's $72 taken back beside the supplement's $18 ($54 for detection's $72), and with a plan's $72 taken back
    beside another plan's $18 share. Now the audit leaves another payer's share as second payer out of what came back,
    unless it reaches half of the payment's worth on its own (then detection counts it as paying the service too), and
    finds the line held at detection's own dollars, with the share before the takeback or after it."""
    c = kind.conn
    _taken_back_beside_a_share(c, world, status, share_after)
    det = _run(kind)
    assert failing_checks(det) == []
    c = kind.conn
    got = [(i["pcn"], i["signal"], i["shortfall_cents"]) for i in items(c, "ZZ00T0147") if i["work_state"] == "work_now"]
    assert got == [want], got
    assert audit_line(c, TB2_KEY, "taken_back_in_window") == [("listed", want[2])]


@pytest.mark.parametrize("share_after", [False, True], ids=["share_before", "share_after"])
def test_a_supplements_share_after_the_takeback_is_no_payment_as_primary_for_the_audit(kind, share_after):
    """Gate L2, the same reading where the share sizes the worth: the supplement sends its $18 shares with claim status 1
    and OA-23 and reports no allowed amount, so its usual amount on file is the $18 itself. Medicare's $72 is taken back
    and the supplement's $18 for the visit comes after the takeback: the audit's takeback rule read that share as a
    payment as primary since the takeback (paid again, or the right primary paid) and sized the service at the
    supplement's usual $18, which the $18 then settled: no line, while detection lists the $72 taken back. A share is
    never a payment as primary: the audit finds the line held at $72, as with the share before the takeback."""
    c = kind.conn
    for i in range(24):
        remit(c, "2026-02-12", f"ZZ00T{900 + i:04d}C001", [("99213", 150, 18, [("OA", "23", 132)], "2026-02-01")], **SUPP)
    _taken_back_beside_a_share(c, "medicare", "1", share_after)
    det = _run(kind)
    assert failing_checks(det) == []
    c = kind.conn
    got = [(i["pcn"], i["signal"], i["shortfall_cents"]) for i in items(c, "ZZ00T0147") if i["work_state"] == "work_now"]
    assert got == [("ZZ00T0147C002", "TAKEBACK", 7200)], got
    assert audit_line(c, TB2_KEY, "taken_back_in_window") == [("listed", 7200)]


@pytest.mark.parametrize("status", ["1", "2"], ids=["share_status_1", "share_status_2"])
def test_a_second_payers_share_of_half_the_worth_still_answers_the_takeback_for_the_audit(kind, status):
    """The guard of the rule above: OTHERPLAN HEALTH paid $50 as second payer (OA-23) beside TESTCARE HEALTH's $72 that
    TESTCARE took back. $50 is half of the $72 or more, so detection reads the service as still paid and lists no
    takeback, and the audit counts that money as come back: no line, before and after the fix."""
    c = kind.conn
    _taken_back_beside_a_share(c, "plan", status, False, share=50)
    det = _run(kind)
    assert failing_checks(det) == []
    c = kind.conn
    assert [i for i in items(c, "ZZ00T0147") if i["work_state"] == "work_now"] == []
    assert audit_line(c, TB2_KEY, "taken_back_in_window") == []


REVERSES = pytest.mark.parametrize("carc", [("CO", "45"), ("OA", "23")], ids=["co45", "oa23"])


@REVERSES
def test_a_share_taken_back_is_no_share_beside_a_part_paid_denial_for_the_audit(kind, carc):
    """Medicare denied the visit, then paid $40 of the $50 it allowed; the supplement paid the $10 left, then took it back (claim
    status 22). Detection lists the denial at the $40 that Medicare's payment and the patient's share leave of $90. The self-audit
    read the reversal as the share's only where it carries CO/OA-22 or 23: with CO-45 alone the $10 still counted as paid by
    another payer, and the line was $50 (the review of the detection merge, 21 Dec 2026)."""
    c = kind.conn
    usual(c, payer=KYM)
    remit(c, "2026-09-25", "ZZ00T0141C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **KYM)
    remit(c, "2026-10-20", "ZZ00T0141C002", [("99213", 150, 40, [("PR", "2", 10), ("CO", "45", 100)], SVC, {"allowed": 50})], **KYM)
    remit(c, "2026-10-27", "ZZ00T0141C002", [("99213", 150, 10, [(*carc, 140)], SVC)], status="2", **SUPP)
    remit(c, "2026-11-05", "ZZ00T0141C002", [("99213", -150, -10, [(*carc, -140)], SVC)], status="22", **SUPP)
    _run(kind)
    c = kind.conn
    got = sorted((i["signal"], i["shortfall_cents"]) for i in items(c, "ZZ00T0141") if i["work_state"] == "work_now")
    assert got == [("DENIED_MISSING_INFO", 4000), ("TAKEBACK", 1000)], got
    # two insurers' money on one service: a line each (2 Jan 2027: the check names a share taken back too, _cov_shares_taken)
    assert audit_line(c, SUPP_KEY + "|denials") == [("listed", 4000)]
    assert audit_line(c, SUPP_KEY + "|takebacks|next", "taken_back_in_window") == [("listed", 1000)]


@REVERSES
@pytest.mark.parametrize("back", [False, True], ids=["the_share_stands", "the_share_taken_back"])
def test_a_share_taken_back_is_no_money_beside_the_first_payers_takeback_for_the_audit(kind, carc, back):
    """Medicare paid $72, the supplement its $18, then Medicare took the $72 back and paid $30. What is still out is $42, whether the
    supplement's $18 stands or was taken back: it is no part of Medicare's money. With the reversal's CO-45 alone the audit
    counted $60."""
    c = kind.conn
    usual(c, payer=KYM, n=24)
    remit(c, "2026-10-01", "ZZ00T0147C002", [("99213", 150, 72, [("PR", "2", 18), ("CO", "45", 60)], SVC, {"allowed": 90})], **KYM)
    remit(c, "2026-10-08", "ZZ00T0147C002", [("99213", 150, 18, [(*carc, 132)], SVC)], status="2", **SUPP)
    if back:
        remit(c, "2026-10-15", "ZZ00T0147C002", [("99213", -150, -18, [(*carc, -132)], SVC)], status="22", **SUPP)
    remit(c, "2026-10-20", "ZZ00T0147C002", [("99213", -150, -72, [("PR", "2", -18), ("CO", "45", -60)], SVC, {"allowed": -90})],
          status="22", **KYM)
    remit(c, "2026-10-28", "ZZ00T0147C003", [("99213", 150, 30, [("CO", "45", 120)], SVC, {"allowed": 30})], **KYM)
    _run(kind)
    assert audit_line(kind.conn, TB2_KEY, "taken_back_in_window") == [("listed", 4200)]


def test_a_payer_that_was_first_then_second_keeps_its_share_for_the_audit():
    """_others_shares: OTHERPLAN HEALTH paid $72 as first payer, took it back when it learned it was second, and paid its $18
    share. The reversal takes the $72, whatever reason it gives, never the share. A reversal no first payment covers is the
    share's, and no payer's share is ever below nothing or lent to another's."""
    def rows(*r):
        return [(day, paid, status, name, "CI", 0, f"l{i}") for i, (day, paid, status, name) in enumerate(r)]
    mine, other, third = "TESTCARE HEALTH", "OTHERPLAN HEALTH", "THIRDPLAN HEALTH"
    never = lambda lk: False        # noqa: E731    (no line carries CO/OA-22 or 23)
    total = lambda *r: sc._others_shares(rows(*r), "Testcare Health", never)    # noqa: E731
    assert total(("2026-09-01", 7200, "1", other), ("2026-09-20", -7200, "22", other), ("2026-10-01", 1800, "2", other)) == 1800
    assert total(("2026-09-01", 1800, "2", other), ("2026-09-20", -1800, "22", other)) == 0
    assert total(("2026-09-01", 1800, "2", other), ("2026-09-20", -1800, "22", other), ("2026-10-01", 1800, "2", other)) == 1800
    assert total(("2026-09-01", 1000, "2", other), ("2026-09-20", -1800, "22", other), ("2026-10-01", 800, "3", third)) == 800
    assert total(("2026-09-01", 4000, "1", mine), ("2026-09-20", -4000, "22", mine), ("2026-10-01", 800, "3", third)) == 800
    # both on one day: the payment is read before the reversal that takes it
    assert total(("2026-09-01", -7200, "22", other), ("2026-09-01", 7200, "1", other), ("2026-10-01", 1800, "2", other)) == 1800


@pytest.mark.parametrize("status, carc", [("2", ("CO", "45")), ("2", ("OA", "23")), ("1", ("OA", "23"))],
                         ids=["status_2_co45", "status_2_oa23", "status_1_oa23"])
def test_another_second_payers_payment_answers_a_share_taken_back_for_the_audit(kind, status, carc):
    """OTHERPLAN HEALTH paid the $20 share as second payer and took it back; THIRDPLAN HEALTH had paid $8 of the same share. What
    is out is $12, the takeback's own item. The audit left every second payer's money out of what came back, as beside a first
    payer's takeback, and counted $20 (the review of the detection merge, 21 Dec 2026). A share sent with claim status 1 is
    known by its CO/OA-23 alone."""
    c = kind.conn
    remit(c, "2026-10-01", "ZZ00T0147C002", [("99213", 150, 8, [("OA", "23", 142)], SVC)], status="2", payer="THIRDPLAN HEALTH", payer_id="TP001")
    remit(c, "2026-10-05", "ZZ00T0147C002", [("99213", 150, 20, [(*carc, 130)], SVC)], status=status, **OTHER)
    remit(c, "2026-10-28", "ZZ00T0147C002", [("99213", -150, -20, [(*carc, -130)], SVC)], status="22", **OTHER)
    _run(kind)
    c = kind.conn
    got = [(i["signal"], i["shortfall_cents"]) for i in items(c, "ZZ00T0147") if i["work_state"] == "work_now"]
    assert got == [("TAKEBACK", 1200)], got
    assert audit_line(c, TB2_KEY, "taken_back_in_window") == [("listed", 1200)]


@pytest.mark.parametrize("medicare_id", ["MCRKY", "MCRKY2"], ids=["its_own_payer_id", "another_of_its_payer_ids"])
def test_medicares_own_status_2_answer_under_another_payer_id_is_no_other_payers_coinsurance(kind, medicare_id):
    """DN2 fourth review (already on the base): K14 read a payment sent with claim status 2 as another payer's coinsurance
    by its payer id alone. Medicare denied the visit, then answered the corrected claim itself with claim status 2 (as
    second payer) and OA-23, paying $3.50, under another of its payer ids: that is Medicare's own answer, never another
    payer's coinsurance, so the denial keeps its $90 worth, as under Medicare's own payer id (the states read the answer
    as Medicare paying as second payer, which it then only owed: done, C64, under either id). Before: sized at $72."""
    c = kind.conn
    usual(c, payer=KYM)
    remit(c, "2026-09-25", "ZZ00T0141C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **KYM)
    remit(c, "2026-10-20", "ZZ00T0141C002", [("99213", 150, 3.50, [("OA", "23", 146.50)], SVC)], status="2",
          **dict(KYM, payer_id=medicare_id))
    det = _run(kind)
    got = items(kind.conn, "ZZ00T0141")
    assert [(i["work_state"], i["shortfall_cents"], i["expected_cents"]) for i in got] == [("done", 9000, 9000)], got
    assert "80 percent" not in got[0]["evidence"]["basis"], got[0]
    assert failing_checks(det) == []


@pytest.mark.parametrize("person", ["appealed", "lost"], ids=["sent", "lost"])
def test_a_persons_decision_on_the_share_alone_item_stands(kind, person):
    """A person works the status 1 share-alone item (Sent, or Lost): the next day's run keeps the person's status on it, sized
    at Medicare's share with the hint as before, and the run's checks pass."""
    _medicares_token_then(kind.conn, SHARE, "1", token=False)
    _run(kind)
    c = kind.conn
    fid = c.execute("""SELECT finding_id FROM findings WHERE patient_control_number = 'ZZ00T0141C001'
                       AND COALESCE(stale, 0) = 0""").fetchone()[0]
    assert actions.apply_status(c, fid, person, notes="Asked Medicare for its answer of the corrected claim", actor="tester")
    c.commit()
    det = _run(kind, today="2026-11-23")
    got = items(kind.conn, "ZZ00T0141")
    assert [(i["status"], i["shortfall_cents"], i["hint"]) for i in got] == \
        [(person, 7200, SECOND_HINT.format(who="TESTGAP SUPPLEMENT", paid="$0.88", on="2026-10-27", prior="$149.12"))], got
    assert failing_checks(det) == []


# --------------------------------- DN2 fourth review: a supplement's status 1 share is never rated against the supplement's rate
def _supplement_with_usual_answers(c) -> None:
    """Medicare's usual $90 (24 visits) and the supplement's usual answer after it on each (status 1, OA-23, allowed $90,
    paid the $18 coinsurance). Those answers back no price of the supplement's any more (Detector._second_answer_lines: what it
    allowed after Medicare is Medicare's amount), so 24 visits of other patients, who have the supplement as their first
    insurer, give it a usual amount of its own on file, also $90."""
    usual(c, payer=KYM, n=24)
    for i in range(24):
        remit(c, "2026-02-12", f"ZZ00T{900 + i:04d}C001", [("99213", 150, 18, [("OA", "23", 132)], "2026-02-01", {"allowed": 90})],
              **SUPP)
    usual(c, payer=SUPP, n=24, start=950)


@pytest.mark.parametrize("allowed", [None, 4.38], ids=["share_allowed_as_paid", "share_allowed_as_medicare"])
def test_a_supplements_status_1_share_line_is_no_underpayment_of_its_own(kind, allowed):
    """The supplement's share sent with claim status 1 after Medicare's answer (OA-23) is a second payer's share, never a
    payment as the payer that pays first (fx-ledger-r1-3). The rate rules leave out a second payer's answer sent with claim
    status 2; they rated this one against the supplement's own usual amount: Medicare's token ($3.50 of $4.38) and the
    supplement's $0.88 on claim C002 carried two underpayments, $85.62 (Medicare's) and $89.12 (the supplement's), for
    the $85.62 Medicare owes. Now one item holds that money: Medicare's."""
    c = kind.conn
    _supplement_with_usual_answers(c)
    remit(c, "2026-09-25", "ZZ00T0141C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **KYM)
    remit(c, "2026-10-20", "ZZ00T0141C002", [("99213", 150, 3.50, [("PR", "2", 0.88), ("CO", "45", 145.62)], SVC, {"allowed": 4.38})],
          **KYM)
    remit(c, "2026-10-27", "ZZ00T0141C002", [("99213", 150, 0.88, [("OA", "23", 149.12)], SVC, {"allowed": allowed} if allowed else {})],
          **SUPP)
    det = _run(kind)
    c = kind.conn
    got = [(r[0], r[1], r[2], r[3]) for r in c.execute(
        """SELECT signal, payer_name, work_state, shortfall_cents FROM findings WHERE patient_control_number LIKE 'ZZ00T0141%'
           AND COALESCE(stale, 0) = 0 AND work_state IN ('work_now', 'waiting') ORDER BY finding_id""")]
    assert got == [("UNDERPAID_VS_OWN_RATE", "KY MEDICARE", "work_now", 8562)], got
    assert failing_checks(det) == []


def test_a_supplements_status_1_answer_with_no_carc_22_or_23_is_still_rated(kind):
    """The guard: the supplement's status 1 answer with no CARC 22 or 23 is its answer as the payer that pays first, rated
    against its own usual amount as before: $40 allowed of its usual $90 is $50 short."""
    c = kind.conn
    _supplement_with_usual_answers(c)
    remit(c, "2026-10-20", "ZZ00T0142C001", [("99213", 150, 32, [("PR", "2", 8), ("CO", "45", 110)], SVC, {"allowed": 40})], **SUPP)
    det = _run(kind)
    c = kind.conn
    got = [(r[0], r[1], r[2]) for r in c.execute(
        """SELECT signal, work_state, shortfall_cents FROM findings WHERE patient_control_number LIKE 'ZZ00T0142%'
           AND COALESCE(stale, 0) = 0""")]
    assert got == [("UNDERPAID_VS_OWN_RATE", "work_now", 5000)], got
    assert failing_checks(det) == []


def test_a_payers_own_answer_with_carc_23_and_no_other_payer_is_still_rated(kind):
    """The guard of the rule above: TESTCARE HEALTH's own answer with claim status 1 and OA-23 (its reprocessing naming
    its own earlier adjudication), and no other payer's answer of the service on file, is its own answer: $45 allowed of
    its usual $90 is $45 short, an underpayment as before. Only an answer of another payer than one that answered the
    service is a second payer's share. (8b7b169 left out every answer with CARC 22 or 23, this one too.)"""
    c = kind.conn
    _visits(c, 90, 24, 800)
    remit(c, "2026-10-20", "ZZ00T0143C001", [("99213", 150, 36, [("PR", "2", 9), ("CO", "45", 65), ("OA", "23", 40)], SVC,
                                             {"allowed": 45})], **TC)
    det = _run(kind)
    c = kind.conn
    got = [(r[0], r[1], r[2]) for r in c.execute(
        """SELECT signal, work_state, shortfall_cents FROM findings WHERE patient_control_number LIKE 'ZZ00T0143%'
           AND COALESCE(stale, 0) = 0""")]
    assert got == [("UNDERPAID_VS_OWN_RATE", "work_now", 4500)], got
    assert failing_checks(det) == []


def test_another_payers_zero_answer_that_names_another_payer_first_is_no_prior_payers_answer(kind):
    """N2 of the gate: OTHERPLAN HEALTH denied the visit CO-22 ($0: another payer pays first), then TESTCARE HEALTH answered
    it with claim status 1 and OA-23: $45 allowed of its usual $90, $36 paid. b9fc2704 counted OTHERPLAN's $0 answer as
    the other payer's answer that makes TESTCARE's a second payer's share, so no item rated it, while the same answer
    closed OTHERPLAN's denial as a payment made as the payer that pays first, and the self-audit counted the $45 short of
    TESTCARE's rate as money no item held. A $0 answer that says another payer pays first adjudicated nothing before
    that payer's answer: TESTCARE's answer is its own, $45 short, listed as on the base, and the self-audit finds it held."""
    c = kind.conn
    _visits(c, 90, 24, 800)
    remit(c, "2026-09-25", "ZZ00T0143C001", [("99213", 150, 0, [("CO", "22", 150)], SVC)], **OTHER)
    remit(c, "2026-10-20", "ZZ00T0143C002", [("99213", 150, 36, [("PR", "2", 9), ("CO", "45", 65), ("OA", "23", 40)], SVC,
                                             {"allowed": 45})], **TC)
    det = _run(kind)
    assert failing_checks(det) == []
    c = kind.conn
    got = [(i["pcn"], i["signal"], i["work_state"], i["shortfall_cents"], i["recovered_cents"]) for i in items(c, "ZZ00T0143")]
    assert sorted(got) == [("ZZ00T0143C001", "DENIED_OTHER", "done", 3600, 3600),
                           ("ZZ00T0143C002", "UNDERPAID_VS_OWN_RATE", "work_now", 4500, None)], got
    assert audit_line(c, "ZZ00T0143|2026-09-10|99213", "short_vs_payer_rate") == [("listed", 4500)]


# ------------------- gate M1: another payer's $0 'another payer pays first' answer is read one way by the denial and rate rules
M1_KEY = "ZZ00T0145|2026-09-10|99213"


def _co22_world(c, *, denier: dict = OTHER, denier_usual: bool = True, status: str = "1", answer_first: bool = False,
                later: tuple = ("99213", 150, 36, [("PR", "2", 9), ("CO", "45", 65), ("OA", "23", 40)], SVC, {"allowed": 45}),
                later_payer: dict = TC) -> None:
    """TESTCARE HEALTH's usual $90 for the visit (24 visits) and, with `denier_usual`, OTHERPLAN HEALTH's too; the denying
    payer's $0 answer CO-22 (another payer pays first, claim status `status`, claim C001) on 2026-09-25 and the later
    answer of the bill (claim C002, `later_payer`) on 2026-10-20: by default TESTCARE's, claim status 1 with OA-23, $36
    paid of $45 allowed. `answer_first`: the paid answer came first (2026-09-25) and the $0 CO-22 answer after it."""
    _visits(c, 90, 24, 800)
    if denier_usual:
        _visits(c, 90, 24, 950, **OTHER)
    days = ("2026-10-20", "2026-09-25") if answer_first else ("2026-09-25", "2026-10-20")
    remit(c, days[0], "ZZ00T0145C001", [("99213", 150, 0, [("CO", "22", 150)], SVC)], status=status, **denier)
    remit(c, days[1], "ZZ00T0145C002", [later], **later_payer)


def _m1_items(c) -> list[tuple]:
    return sorted((i["pcn"], i["signal"], i["work_state"], i["state_rule"], i["shortfall_cents"], i["recovered_cents"])
                  for i in items(c, "ZZ00T0145"))


@pytest.mark.parametrize("world, want", [
    ("plan_usual", [("ZZ00T0145C001", "DENIED_OTHER", "work_now", "check_first", 9000, None)]),
    ("a_cent_under_half", [("ZZ00T0145C001", "DENIED_OTHER", "work_now", "check_first", 9000, None)]),
    ("status_19", [("ZZ00T0145C001", "DENIED_OTHER", "work_now", "check_first", 9000, None)]),
    ("another_plans_share", [("ZZ00T0145C001", "DENIED_OTHER", "work_now", "check_first", 9000, None)]),
    ("answer_first", [("ZZ00T0145C001", "DENIED_OTHER", "work_now", "open", 9000, None)]),
], ids=lambda v: v if isinstance(v, str) else "")
def test_another_payers_zero_co22_answer_whose_denial_stays_listed_makes_the_later_answer_a_share(kind, world, want):
    """Gate M1 (round B): OTHERPLAN HEALTH denied the visit CO-22 ($0: another payer pays first), then TESTCARE HEALTH
    answered it with claim status 1 and OA-23, $36 paid of $45 allowed. OTHERPLAN's own usual $90 is on file, so its
    denial is worth $90, and $36 is under half of it: the denial rules read TESTCARE's answer as a second payer's share
    (later_payment, archive_rules.second_payer_share), so the denial stays listed, 'Check first', with the hint that the
    secondary's share is not an underpayment. The N2 rule (aed70ea) left OTHERPLAN's $0 answer out of the other
    payers' answers all the same, so the rate rule read the same answer as TESTCARE's own and listed it $45 short beside the
    denial: one service twice, and the two items contradicting each other. Now the $0 answer counts wherever its denial
    stays listed, and only the denial is listed. The same with $44.99 (a cent under half), with the $0 answer sent with
    claim status 19, with TESTCARE denying CO-22 and OTHERPLAN's $18 status 1 share with OA-23 after it (rated $72 short
    of OTHERPLAN's usual before), and with the $0 CO-22 answer coming after the paid one (which no later payment can
    settle: the denial alone, as round A listed it). The self-audit finds the service held by the denial and counts no
    short payment of its own."""
    c = kind.conn
    if world == "plan_usual":
        _co22_world(c)
    elif world == "a_cent_under_half":
        _co22_world(c, later=("99213", 150, 44.99, [("PR", "2", 11.25), ("CO", "45", 53.76), ("OA", "23", 40)], SVC, {"allowed": 56.24}))
    elif world == "status_19":
        _co22_world(c, status="19")
    elif world == "another_plans_share":
        _co22_world(c, denier=TC, later=("99213", 150, 18, [("OA", "23", 132)], SVC), later_payer=OTHER)
    else:
        _co22_world(c, answer_first=True)
    det = _run(kind)
    assert failing_checks(det) == []
    c = kind.conn
    assert _m1_items(c) == want
    assert [lst for lst, _cents in audit_line(c, M1_KEY)] == ["listed"]
    assert audit_line(c, M1_KEY, "short_vs_payer_rate") == []


def test_a_supplements_share_after_medicares_zero_co22_answer_is_not_rated_beside_the_denial(kind):
    """Gate M1, case (c): Medicare denied the visit CO-22 ($0: another payer pays first), then the supplement paid $18 with
    claim status 1 and OA-23. Medicare's denial is worth its 80 percent ($72: the supplement's $18 is the coinsurance), and
    the $18 is under half of it: the denial stays listed, 'Check first', the $18 read as the supplement's share. The rate
    rule read the same $18 as the supplement's own answer and listed it $72 short of the supplement's usual amount beside
    the denial. Now only Medicare's denial is listed."""
    c = kind.conn
    _supplement_with_usual_answers(c)
    remit(c, "2026-09-25", "ZZ00T0141C001", [("99213", 150, 0, [("CO", "22", 150)], SVC)], **KYM)
    remit(c, "2026-10-27", "ZZ00T0141C002", [("99213", 150, 18, [("OA", "23", 132)], SVC)], **SUPP)
    det = _run(kind)
    assert failing_checks(det) == []
    c = kind.conn
    got = [tuple(r) for r in c.execute("""SELECT patient_control_number, signal, payer_name, work_state, state_rule, shortfall_cents
                                           FROM findings WHERE patient_control_number LIKE 'ZZ00T0141%' AND COALESCE(stale, 0) = 0""")]
    assert got == [("ZZ00T0141C001", "DENIED_OTHER", "KY MEDICARE", "work_now", "check_first", 7200)], got
    assert [lst for lst, _cents in audit_line(c, SUPP_KEY)] == ["listed"]
    assert audit_line(c, SUPP_KEY, "short_vs_payer_rate") == []


@pytest.mark.parametrize("world, want", [
    # a later payment of half the denial's $90 or more settles it: the denial closes on it, and TESTCARE's answer is its own
    ("half", [("ZZ00T0145C001", "DENIED_OTHER", "done", "auto_closed", 9000, 4500),
              ("ZZ00T0145C002", "UNDERPAID_VS_OWN_RATE", "work_now", "open", 3375, None)]),
    ("forty_eight", [("ZZ00T0145C001", "DENIED_OTHER", "done", "auto_closed", 9000, 4800),
                     ("ZZ00T0145C002", "UNDERPAID_VS_OWN_RATE", "work_now", "open", 3000, None)]),
    # OTHERPLAN has no usual amount: its denial has none to measure by, and any later payment settles it (N2's own world)
    ("no_plan_usual", [("ZZ00T0145C001", "DENIED_OTHER", "done", "auto_closed", 3600, 3600),
                       ("ZZ00T0145C002", "UNDERPAID_VS_OWN_RATE", "work_now", "open", 4500, None)]),
    # ... the same with the paid answer first: the denial, with no amount, is listed, and TESTCARE's $45 carries the dollars
    ("no_plan_usual_answer_first", [("ZZ00T0145C001", "DENIED_OTHER", "work_now", "open", None, None),
                                    ("ZZ00T0145C002", "UNDERPAID_VS_OWN_RATE", "work_now", "open", 4500, None)]),
    # a $0 CO-22 answer sent as second payer says itself that the other plan comes first: that plan's payment closes it, whatever it names on it
    ("status_2", [("ZZ00T0145C001", "DENIED_OTHER", "done", "auto_closed", 9000, 3600),
                  ("ZZ00T0145C002", "UNDERPAID_VS_OWN_RATE", "work_now", "open", 4500, None)]),
    # ... and the same with the paid answer first: another plan had answered, so nothing says that nobody did
    ("status_2_answer_first", [("ZZ00T0145C002", "UNDERPAID_VS_OWN_RATE", "work_now", "open", 4500, None)]),
], ids=lambda v: v if isinstance(v, str) else "")
def test_where_the_denial_rules_settle_a_zero_co22_answer_the_later_answer_is_rated(kind, world, want):
    """The guards of gate M1 (they pass before and after the fix): where the denial rules close OTHERPLAN's $0 CO-22 answer
    on TESTCARE's later answer (half of the denial's worth or more, no worth to measure by, or OTHERPLAN answered as second payer), or
    where the $0 answer makes no denial item at all, TESTCARE's answer is its own and is rated as N2 rates it; the self-audit finds the
    short payment listed, never a gap."""
    c = kind.conn
    if world == "half":
        _co22_world(c, later=("99213", 150, 45, [("PR", "2", 11.25), ("CO", "45", 53.75), ("OA", "23", 40)], SVC, {"allowed": 56.25}))
    elif world == "forty_eight":
        _co22_world(c, later=("99213", 150, 48, [("PR", "2", 12), ("CO", "45", 50), ("OA", "23", 40)], SVC, {"allowed": 60}))
    elif world == "no_plan_usual":
        _co22_world(c, denier_usual=False)
    elif world == "no_plan_usual_answer_first":
        _co22_world(c, denier_usual=False, answer_first=True)
    else:
        _co22_world(c, status="2", answer_first=world.endswith("answer_first"))
    det = _run(kind)
    assert failing_checks(det) == []
    c = kind.conn
    assert _m1_items(c) == want
    short = [w[4] for w in want if w[1] == "UNDERPAID_VS_OWN_RATE"][0]
    assert [cents for lst, cents in audit_line(c, M1_KEY, "short_vs_payer_rate") + audit_line(c, M1_KEY) if lst == "gap"] == []
    assert ("listed", short) in audit_line(c, M1_KEY, "short_vs_payer_rate") + audit_line(c, M1_KEY), short


@pytest.mark.parametrize("status", ["2", "20"])
def test_a_supplements_share_does_not_answer_a_refusal_given_as_second_payer(kind, status):
    """Medicare refused the visit as second payer because another plan pays first, and nobody had answered before it. The supplement then paid
    its $18 share: that is no answer of the plan that pays first, so the refusal stays on the list at Medicare's own $72."""
    c = kind.conn
    _supplement_with_usual_answers(c)
    remit(c, "2026-09-25", "ZZ00T0141C001", [("99213", 150, 0, [("CO", "22", 150)], SVC)], status=status, **KYM)
    remit(c, "2026-10-27", "ZZ00T0141C002", [("99213", 150, 18, [("OA", "23", 132)], SVC)], **SUPP)
    det = _run(kind)
    assert failing_checks(det) == []
    got = [(i["pcn"], i["signal"], i["work_state"], i["shortfall_cents"]) for i in items(kind.conn, "ZZ00T0141")]
    assert got == [("ZZ00T0141C001", "DENIED_OTHER", "work_now", 7200)], got


@pytest.mark.parametrize("on_claim", [False, True], ids=["one line refused", "the whole claim refused"])
@pytest.mark.parametrize("first_refused", ["2026-09-20", "2026-09-25", "2026-10-20"], ids=["before it", "the same day", "after it"])
def test_the_first_plans_own_refusal_is_the_work_where_it_came_first(kind, first_refused, on_claim):
    """OTHERPLAN refused the visit as second payer because another plan pays first. Where TESTCARE had refused it by then as the plan that pays
    first (missing information), that refusal is the work: nothing says that nobody answered first, and the visit is listed once."""
    c = kind.conn
    _visits(c, 90, 24, 800)
    _visits(c, 90, 24, 950, **OTHER)
    remit(c, first_refused, "ZZ00T0145C002", [("99213", 150, 0, [("CO", "16", 150)], SVC)], status="4" if on_claim else "1", **TC)
    remit(c, "2026-09-25", "ZZ00T0145C001", [("99213", 150, 0, [("CO", "22", 150)], SVC)], status="2", **OTHER)
    det = _run(kind)
    assert failing_checks(det) == []
    got = {i["pcn"]: (i["work_state"], i["shortfall_cents"]) for i in items(kind.conn, "ZZ00T0145")}
    after = first_refused > "2026-09-25"        # (then its item was there first: it stays, as the one of a refusal with claim status 1 does)
    assert got == {"ZZ00T0145C002": ("work_now", 9000), **({"ZZ00T0145C001": ("work_now", 9000)} if after else {})}, got


# ================================================================== TB7: taken back, then answered again with $0 and no reason
# The payer's remittances as 835 text (the ledger pairs a reversal with the payment it takes back by the payer, the claim's
# payer number and the amount; the claims carry a patient, as every real remittance does)
WHO = "ELM*BO****MI*W55500302"          # an invented patient (name and member id)
TB_CH, TB_PAY = "1800.00", "1200.00"     # a procedure-sized charge and payment (17311)
TB_KEY = "ZZ00T0001|2026-06-01|17311"    # the audit's key of the service (bill, date of service, code)
TB_TODAY = "2026-11-24"


def _sv(code, charge, paid, units=1, cas="", dos="20260601", allowed=None):
    """One service line (SVC, DTM 472, its CAS, AMT B6)."""
    return f"SVC*HC:{code}*{charge}*{paid}**{units}~DTM*472*{dos}~{cas}" + (f"AMT*B6*{allowed}~" if allowed else "")


def _clm(pcn, status, charge, paid, lines, who=WHO, ctl="PCX1", dos="20260601", cfi="12"):
    """One claim (CLP): status is CLP02, ctl the payer's claim number (CLP07), cfi the filing indicator (CLP06)."""
    from tests.test_features import NPI
    return (f"CLP*{pcn}*{status}*{charge}*{paid}*0.00*{cfi}*{ctl}*11*1~NM1*QC*1*{who}~NM1*82*2*TEST PROVIDER*****XX*{NPI}~"
            f"DTM*232*{dos}~{lines}")


def _paid(pcn, paid=TB_PAY, ctl="PCX1", status="1"):
    co = f"{float(TB_CH) - float(paid):.2f}"
    return _clm(pcn, status, TB_CH, paid, _sv("17311", TB_CH, paid, 1, f"CAS*CO*45*{co}~", allowed=paid), ctl=ctl)


def _reversal(pcn, paid=TB_PAY, ctl="PCX1"):
    co = f"{float(TB_CH) - float(paid):.2f}"
    return _clm(pcn, "22", f"-{TB_CH}", f"-{paid}", _sv("17311", f"-{TB_CH}", f"-{paid}", -1, f"CAS*CO*45*-{co}~"), ctl=ctl)


def _zero(pcn, cas, ctl="PCX2", status="1", allowed=None):
    """The payer's answer paying $0, with these CAS segments on the line."""
    return _clm(pcn, status, TB_CH, "0.00", _sv("17311", TB_CH, "0.00", 1, cas, allowed=allowed), ctl=ctl)


class Feed:
    """Remittance files fed one at a time into the store of `kind` (the image: built in a compact store, opened again
    before the analysis, as detect() does)."""

    def __init__(self, kind):
        self.kind, self.n = kind, 0

    def remit(self, claims: list[str], pay_date: str, payer: str = "ANTHEM", payer_id: str = "ANTHM") -> None:
        from tests.test_remitwatch import remit as remit_text
        self.n += 1
        p = self.kind.tmp / f"r{self.n:04d}.RMT"
        p.write_bytes(remit_text("".join(claims), "100.00", payer=payer, payer_id=payer_id, seg_count=99, isa_ctrl=f"{self.n:09d}",
                                 pay_date=pay_date))
        self.kind.store.ingest_835_paths([str(p)])

    def usual(self) -> None:
        """Anthem's usual payment for 17311 is $1,200: 25 invented patients' paid one-unit lines (DOS 2026-02-01)."""
        co = f"{float(TB_CH) - float(TB_PAY):.2f}"
        self.remit([_clm(f"ZZ00T{900 + i:04d}C001", "1", TB_CH, TB_PAY, _sv("17311", TB_CH, TB_PAY, 1, f"CAS*CO*45*{co}~", "20260201",
                                                                             allowed=TB_PAY),
                         who=f"U{i}*X****MI*W5550{900 + i:04d}", ctl=f"U{900 + i}", dos="20260201") for i in range(25)], "20260215")

    def paid_then_taken(self, *answers: str, on: str = "20260901") -> None:
        """Anthem pays ZZ00T0001C001's 17311 $1,200 on 2026-06-15, then reverses it (CLP02 22) with these answers beside."""
        self.usual()
        self.remit([_paid("ZZ00T0001C001")], "20260615")
        self.remit([_reversal("ZZ00T0001C001"), *answers], on)


def tb_items(c) -> list[tuple]:
    """The live items on the scenario's bill: (signal, claim id, work state, cents)."""
    return sorted((i["signal"], i["pcn"], i["work_state"], i["shortfall_cents"]) for i in items(c, "ZZ00T0001"))


def tb_audit(c) -> list[tuple]:
    """The self-audit's lists that hold the service's taken-back line: [(list, cents)]."""
    return audit_line(c, TB_KEY, "taken_back_in_window", today=TB_TODAY)


def test_taken_back_then_the_whole_charge_as_contractual_is_listed_with_the_takeback_named(kind):
    """TB7: Anthem paid $1,200, took it back, and answered the claim again paying $0 with the whole charge as CO-45. The
    only answer 'elsewhere' was the payment the reversal took back, which pays nothing now: the $0 answer is a denial in all
    but name (DENIED_OTHER at the payer's $1,200), the takeback named on it as on any denial that carries one. Before: no
    item, a gap of $1,200."""
    f = Feed(kind)
    f.paid_then_taken(_zero("ZZ00T0001C001", f"CAS*CO*45*{TB_CH}~"))
    detect(kind, today=TB_TODAY)
    c = kind.conn
    assert tb_items(c) == [("DENIED_OTHER", "ZZ00T0001C001", "work_now", 120000)], items(c, "ZZ00T0001")
    it = items(c, "ZZ00T0001")[0]
    assert it["evidence"]["taken_back"]["date"] == "2026-09-01" and it["evidence"]["taken_back"]["paid"]["cents"] == 120000, it
    assert it["hint"].startswith("Paid on 2026-06-15 ($1,200.00), then taken back by "), it["hint"]
    assert tb_audit(c) == [("listed", 120000)]


def test_taken_back_then_a_prior_payers_adjustment_with_no_other_payer_on_file_lists_the_takeback(kind):
    """TB7: the same, answered again with $0 and OA-23 (another payer's adjudication) at the whole charge, and no other payer
    has answered the service: no rule lists that answer, so it is no answer of the service. The TAKEBACK is listed (find out
    why, then dispute or bill the right payer), the reversal its proof. Before: no item, a gap of $1,200."""
    f = Feed(kind)
    f.paid_then_taken(_zero("ZZ00T0001C001", f"CAS*OA*23*{TB_CH}~"))
    detect(kind, today=TB_TODAY)
    c = kind.conn
    assert tb_items(c) == [("TAKEBACK", "ZZ00T0001C001", "work_now", 120000)], items(c, "ZZ00T0001")
    it = items(c, "ZZ00T0001")[0]
    assert it["evidence"]["taken_back"]["date"] == "2026-09-01", it
    assert tb_audit(c) == [("listed", 120000)]


def test_taken_back_then_a_prior_payers_adjustment_written_on_the_claim_lists_the_takeback_the_same(kind):
    """TB7: the OA-23 written at the claim's level, the line carrying no reason of its own: the same answer, the same
    TAKEBACK."""
    f = Feed(kind)
    zero = _zero("ZZ00T0001C001", "").replace("DTM*232*20260601~", f"DTM*232*20260601~CAS*OA*23*{TB_CH}~")
    f.paid_then_taken(zero)
    detect(kind, today=TB_TODAY)
    assert tb_items(kind.conn) == [("TAKEBACK", "ZZ00T0001C001", "work_now", 120000)], items(kind.conn, "ZZ00T0001")


def test_a_whole_charge_co45_piece_of_a_restatement_before_the_takeback_is_no_denial(kind):
    """The guard: the payer restated its payment in pieces before it took the payment back (the $1,200 marked B13 on one
    $0 line, the whole charge of another piece as CO-45), then reversed it. That CO-45 answered while the payment stood: it
    is a piece of the restatement, never the payer's answer after the takeback. The TAKEBACK is listed, as before (TB7
    reads only a CO-45 dated on or after the takeback)."""
    f = Feed(kind)
    f.usual()
    f.remit([_paid("ZZ00T0001C001")], "20260615")
    pieces = _clm("ZZ00T0001C001", "1", TB_CH, "0.00", _sv("17311", "600.00", "0.00", 1, "CAS*CO*45*600.00~")
                  + _sv("17311", TB_PAY, "0.00", 1, f"CAS*CO*B13*{TB_PAY}~"), ctl="PCX1")
    f.remit([pieces], "20260620")
    f.remit([_reversal("ZZ00T0001C001")], "20260901")
    detect(kind, today=TB_TODAY)
    c = kind.conn
    assert ("TAKEBACK", "ZZ00T0001C001", "work_now", 120000) in tb_items(c), items(c, "ZZ00T0001")
    assert not [i for i in items(c, "ZZ00T0001") if i["signal"] == "DENIED_OTHER"], items(c, "ZZ00T0001")
    assert tb_audit(c) == [("listed", 120000)]


TB7_ANSWERS = pytest.mark.parametrize("cas, signal", [(f"CAS*CO*45*{TB_CH}~", "DENIED_OTHER"), (f"CAS*OA*23*{TB_CH}~", "TAKEBACK")],
                                      ids=["whole_charge_co45", "prior_payer_oa23"])


@TB7_ANSWERS
def test_the_zero_answer_sent_twice_is_one_item(kind, cas, signal):
    """TB7 edge: the payer sent its $0 answer again (a second remittance, under another payer claim number): one item,
    sized once."""
    f = Feed(kind)
    f.paid_then_taken(_zero("ZZ00T0001C001", cas))
    f.remit([_zero("ZZ00T0001C001", cas, ctl="PCX3")], "20260920")
    detect(kind, today=TB_TODAY)
    assert tb_items(kind.conn) == [(signal, "ZZ00T0001C001", "work_now", 120000)], items(kind.conn, "ZZ00T0001")
    assert tb_audit(kind.conn) == [("listed", 120000)]


@TB7_ANSWERS
def test_taken_back_on_the_last_day_of_the_year_then_answered_with_nothing_in_the_new_year(kind, cas, signal):
    """TB7 edge: the reversal alone on 31 December, the $0 answer on a remittance of its own in January: the same item, the
    takeback dated 2026-12-31."""
    f = Feed(kind)
    f.usual()
    f.remit([_paid("ZZ00T0001C001")], "20260615")
    f.remit([_reversal("ZZ00T0001C001")], "20261231")
    f.remit([_zero("ZZ00T0001C001", cas)], "20270104")
    detect(kind, today="2027-01-20")
    c = kind.conn
    assert tb_items(c) == [(signal, "ZZ00T0001C001", "work_now", 120000)], items(c, "ZZ00T0001")
    assert items(c, "ZZ00T0001")[0]["evidence"]["taken_back"]["date"] == "2026-12-31"
    assert audit_line(c, TB_KEY, "taken_back_in_window", today="2027-01-20") == [("listed", 120000)]


def test_a_prior_payers_adjustment_with_the_other_payers_answer_on_file_answers_the_service(kind):
    """The guard: the other payer answered the service as primary before Anthem paid it (OTHERPLAN HEALTH put it on the
    patient's deductible), so Anthem's OA-23 applies that answer: the takeback is a coordination of benefits, answered, as
    before. No TAKEBACK."""
    f = Feed(kind)
    f.usual()
    f.remit([_zero("ZZ00T0001C002", "CAS*PR*1*1200.00~CAS*CO*45*600.00~", ctl="OP1", allowed="1200.00")], "20260610",
            payer="OTHERPLAN HEALTH", payer_id="OP001")
    f.remit([_paid("ZZ00T0001C001")], "20260615")
    f.remit([_reversal("ZZ00T0001C001"), _zero("ZZ00T0001C001", f"CAS*OA*23*{TB_CH}~")], "20260901")
    detect(kind, today=TB_TODAY)
    assert not [i for i in items(kind.conn, "ZZ00T0001") if i["signal"] == "TAKEBACK"], items(kind.conn, "ZZ00T0001")


@pytest.mark.parametrize("cas, allowed", [("CAS*PR*1*1200.00~CAS*CO*45*600.00~", "1200.00"),
                                          ("CAS*OA*23*600.00~CAS*PR*1*1200.00~", None)], ids=["deductible", "prior_payer_and_deductible"])
def test_taken_back_then_put_on_the_patients_deductible_is_answered(kind, cas, allowed):
    """The guard: the payer's new answer put the service on the patient's deductible (TB4), alone or beside another payer's
    adjudication: the patient owes it, nothing is listed, as before."""
    f = Feed(kind)
    f.paid_then_taken(_zero("ZZ00T0001C001", cas, allowed=allowed))
    detect(kind, today=TB_TODAY)
    assert tb_items(kind.conn) == [], items(kind.conn, "ZZ00T0001")


def test_taken_back_then_paid_as_second_payer_is_an_answer_as_before(kind):
    """The guard: the payer answered again as second payer and paid $100, the rest as another payer's adjudication (OA-23):
    an answer that pays is the payer's answer of the service, as before (TB7 is the answer that pays nothing)."""
    f = Feed(kind)
    f.paid_then_taken(_clm("ZZ00T0001C001", "2", TB_CH, "100.00", _sv("17311", TB_CH, "100.00", 1, "CAS*OA*23*1100.00~CAS*CO*45*600.00~"),
                           ctl="PCX2"))
    detect(kind, today=TB_TODAY)
    assert not [i for i in items(kind.conn, "ZZ00T0001") if i["signal"] == "TAKEBACK"], items(kind.conn, "ZZ00T0001")


def test_taken_back_then_the_claim_paid_at_its_own_level_is_paid(kind):
    """The guard: the payer's new answer took the line's whole charge as CO-45 and paid the claim $1,200 at the claim's own
    level (its CLP04): the service is paid there (co45_claim_level_paid), nothing is listed, as before."""
    f = Feed(kind)
    f.paid_then_taken(_clm("ZZ00T0001C001", "1", TB_CH, TB_PAY, _sv("17311", TB_CH, "0.00", 1, f"CAS*CO*45*{TB_CH}~"), ctl="PCX2"))
    detect(kind, today=TB_TODAY)
    assert tb_items(kind.conn) == [], items(kind.conn, "ZZ00T0001")


@pytest.mark.parametrize("status", ["1", "20"], ids=["first_payer", "second_payer_forwarding"])
def test_the_whole_charge_as_contractual_beside_a_standing_answer_of_the_payer_is_no_denial(kind, status):
    """The guard: the payer still allows the service on another of its answers (its payment of the corrected claim stands),
    so its whole-charge CO-45 on the first claim is no denial (co45_answered_elsewhere), as before. A payment the ledger
    never held (claim status 20: paid as second payer, the claim forwarded on) was never taken back either: it answers the
    service as before."""
    f = Feed(kind)
    f.usual()
    f.remit([_zero("ZZ00T0001C001", f"CAS*CO*45*{TB_CH}~")], "20260901")
    f.remit([_paid("ZZ00T0001C002", ctl="PCX3", status=status)], "20260915")
    detect(kind, today=TB_TODAY)
    assert not [i for i in items(kind.conn, "ZZ00T0001") if i["signal"] == "DENIED_OTHER"], items(kind.conn, "ZZ00T0001")


def test_an_answer_saying_nothing_that_a_rule_lists_is_that_items_work(kind):
    """_taken_back_items' guard, read on the OA-23 world's own analysis: where a rule lists the payer's $0 answer itself (an
    item on its line), that item is the work, as for any answer since: no TAKEBACK beside it."""
    f = Feed(kind)
    f.paid_then_taken(_zero("ZZ00T0001C001", f"CAS*OA*23*{TB_CH}~"))
    kind.reopen()
    det = Detector(kind.store, "d1", today=TB_TODAY)
    det.run()
    zero = next(l for l in det.lines if l["patient_control_number"] == "ZZ00T0001C001" and l.get("claim_status_code") == "1"
                and not (l.get("paid_cents") or 0))
    took = [fid for fid, g in det.findings.items() if g.get("signal") == "TAKEBACK"]
    assert len(took) == 1
    for fid in took:
        det.findings.pop(fid)
    det.findings["planted"] = {"finding_id": "planted", "line_key": zero["line_key"], "signal": "DENIED_OTHER", "category": "denial",
                               "auto_status": "resolved", "patient_control_number": "ZZ00T0001C001"}
    det._taken_back_items()
    assert not [g for g in det.findings.values() if g.get("signal") == "TAKEBACK"]
    det.findings.pop("planted")
    det._taken_back_items()
    assert [g["signal"] for g in det.findings.values() if g.get("signal") == "TAKEBACK"] == ["TAKEBACK"]


# ================================================================== DN13: a code changed on a line paid nothing, beside a
# line the payer restated
def _changed(c, pcn: str, *, b13: str | None, charge: float = 220, paid: float = 0, adj: list | None = None,
             on: str = "2026-10-01", allowed: float | None = None) -> str:
    """The payer's usual amounts (99214 $120, 99213 $90, 11102 $100); a visit billed 99214 that it answered as 99213 (SVC06
    99214), paying `paid` with `adj` (CO-16 on the whole charge by default); `b13` puts the payer's restatement (CO-B13) on
    another line of the claim ('other'), on this line ('own'), at the claim's level beside the other line's ('claim'), or
    nowhere (None). Returns the visit's line key."""
    usual(c, "99214", allowed=120, charge=220, start=900)
    usual(c, "99213", allowed=90, charge=150, start=910)
    usual(c, "11102", allowed=100, charge=180, start=920)
    adj = adj if adj is not None else [("CO", "16", charge)] + ([("CO", "B13", 1)] if b13 == "own" else [])
    ls = [("99213", charge, paid, adj, SVC) + (({"allowed": allowed},) if allowed is not None else ())]
    if b13 in ("other", "claim"):
        ls.append(("11102", 180, 65, [("PR", "2", 20), ("CO", "45", 80), ("CO", "B13", 15)], SVC, {"allowed": 85}))
    lk = remit(c, on, pcn, ls, **TC)[0]
    c.execute("UPDATE lines SET original_procedure_code = '99214' WHERE line_key = ?", (lk,))
    if b13 == "claim":
        tk, ck = c.execute("SELECT transaction_key, claim_key FROM lines WHERE line_key = ?", (lk,)).fetchone()
        c.execute("""INSERT INTO adjustments (transaction_key, claim_key, line_key, level, group_code, reason_code, amount_cents)
                     VALUES (?,?,NULL,'claim','CO','B13',500)""", (tk, ck))
    c.commit()
    return lk


def test_a_changed_code_paid_nothing_beside_a_restated_line_is_listed_as_the_denial_it_is(kind):
    """DN13: the visit billed 99214, answered as 99213 and denied (CO-16), on a claim where the payer restated another line
    it had paid (CO-B13 on the biopsy): the restatement is that line's, never this one's. The code-change rule leaves such
    a claim's lines to the payer's re-adjudication, so the line's own denial is read by the rule for lines paid nothing: it
    is listed, worth the payer's rate for the code it answered ($90), the billed code on the item; the self-audit finds
    the service held. Before: no item, a gap of $120."""
    c = kind.conn
    _changed(c, "ZZ00T0121C001", b13="other")
    detect(kind)
    c = kind.conn
    got = [i for i in items(c, "ZZ00T0121") if i["work_state"] != "done"]
    assert [(i["signal"], i["work_state"], i["shortfall_cents"]) for i in got] == [("DENIED_MISSING_INFO", "work_now", 9000)], got
    row = c.execute("""SELECT procedure_code, original_procedure_code FROM findings WHERE patient_control_number = 'ZZ00T0121C001'
                       AND signal = 'DENIED_MISSING_INFO'""").fetchone()
    assert tuple(row) == ("99213", "99214"), tuple(row)
    assert audit_line(c, "ZZ00T0121|2026-09-10|99214") == [("listed", 12000)]


@pytest.mark.parametrize("b13, charge, paid, adj, want", [
    ("own", 220, 0, None, []),                                                  # the line restates itself: the payer's own copy
    (None, 220, 0, None, [("DOWNCODE_SVC06", "work_now", 12000)]),              # no restatement: the code change rule, as before
    ("other", 15, 0, None, []),                                                 # a token charge under $20: a piece, as before
    ("other", 220, 40, [("CO", "45", 180)], []),                                # paid: the re-adjudication's, as before
    ("other", 220, 0, [("PR", "1", 50), ("CO", "45", 170)], []),                # on the patient's deductible: the patient's, as before
    ("claim", 220, 0, None, []),                                                # a B13 on the claim restates the claim, as before
    ("other", 220, 0, [("CO", "18", 220)], []),                                 # a duplicate's reason of its own: a restatement
], ids=["b13_on_the_line", "no_b13", "token_charge", "paid", "patients_share", "b13_on_the_claim", "duplicate_reason"])
def test_the_code_change_rule_keeps_its_own_lines(kind, b13, charge, paid, adj, want):
    """The guards: B13 on the line itself is the payer restating it; with no B13 on the claim the code-change rule lists it
    as a downcode at the billed code's rate; a charge under $20 is a token piece; a line paid something, or put on the
    patient's share (allowed $50, all of it the deductible), is the re-adjudication's; a B13 at the claim's level restates
    the whole claim; a duplicate's reason of its own (CO-18) is the payer restating the visit (_restates). Each as before."""
    c = kind.conn
    _changed(c, "ZZ00T0122C001", b13=b13, charge=charge, paid=paid, adj=adj, allowed=50 if adj and adj[0][0] == "PR" else None)
    detect(kind)
    got = [i for i in items(kind.conn, "ZZ00T0122") if i["work_state"] != "done"]
    assert [(i["signal"], i["work_state"], i["shortfall_cents"]) for i in got] == want, got


def test_a_restated_claim_whose_visit_the_payer_paid_before_lists_nothing_new(kind):
    """DN13 edge: the payer paid the visit (99214, $96) on the bill's first answer, then restated the claim: the biopsy's
    payment marked B13 and the visit answered again as 99213, paid nothing (CO-16). The visit's earlier payment stands, so
    the denial the rule for lines paid nothing reads on the restated visit line is closed as paid before, that payment
    its proof: nothing new is listed."""
    c = kind.conn
    remit(c, "2026-09-25", "ZZ00T0123C001", [("99214", 220, 96, [("PR", "2", 24), ("CO", "45", 100)], SVC, {"allowed": 120})], **TC)
    _changed(c, "ZZ00T0123C002", b13="other")
    detect(kind)
    got = [i for i in items(kind.conn, "ZZ00T0123") if i["signal"].startswith("DENIED")]
    want = [("DENIED_MISSING_INFO", "done", "paid_before_same_payer")]
    assert [(i["signal"], i["work_state"], i["state_rule"]) for i in got] == want, got



@pytest.mark.parametrize("first", [True, False], ids=["paid_on_file", "payment_not_on_file"])
@pytest.mark.parametrize("pieces, changed", [
    ([("99213", 96, 0, [("CO", "B13", 96)]), ("99213", 100, 0, [("CO", "45", 100)])], (0, 1)),     # the contractual part
    ([("99213", 96, 0, [("CO", "B13", 96)]), ("99213", 100, 0, [("CO", "18", 100)])], (0, 1)),     # a duplicate's reason
    ([("99214", 96, 0, [("CO", "B13", 96)]), ("99213", 100, 0, [("CO", "16", 100)])], (1,)),       # B13 under the billed code
    ([("99213", 96, 0, [("CO", "B13", 96)]), ("99212", 100, 0, [("CO", "16", 100)])], (0, 1)),     # under another answered code
], ids=["contractual_piece", "duplicate_piece", "b13_under_the_billed_code", "b13_under_another_answered_code"])
def test_a_piece_of_the_visits_own_restatement_stays_the_code_change_rules(kind, pieces, changed, first):
    """DN13's limit: a B13 on another line of the same service (its date, and its billed or its answered code) is the payer
    restating this visit itself, split in pieces: the payment marked B13, and the contractual part, a duplicate's reason or
    another answer on lines of their own (_restates). Those pieces stay with the code-change rule, which leaves a restated
    claim to the payer's re-adjudication: nothing is listed for them, as before, whether the payment restated is on file
    (the visit paid $96 as 99214 on the bill's first answer) or not. The restatement answers the visit as 99213 (SVC06
    99214) on the lines `changed` names. (A B13 under the billed code whose payment is not on file is the duplicate rule's
    own item, as before: not these pieces'.)"""
    c = kind.conn
    usual(c, "99214", allowed=120, charge=220, start=900)
    usual(c, "99213", allowed=90, charge=150, start=910)
    if first:
        remit(c, "2026-09-25", "ZZ00T0125C001", [("99214", 220, 96, [("PR", "2", 24), ("CO", "45", 100)], SVC, {"allowed": 120})], **TC)
    lks = remit(c, "2026-10-01", "ZZ00T0125C002", [p + (SVC,) for p in pieces], **TC)
    for i in changed:
        c.execute("UPDATE lines SET original_procedure_code = '99214' WHERE line_key = ?", (lks[i],))
    c.commit()
    detect(kind)
    keys = [lks[i] for i in changed]
    got = kind.conn.execute(f"""SELECT signal, work_state, state_rule, shortfall_cents FROM findings WHERE COALESCE(stale, 0) = 0
                                AND line_key IN ({','.join('?' * len(keys))})""", keys).fetchall()
    assert [tuple(r) for r in got] == [], [tuple(r) for r in got]


def test_a_b13_on_another_days_visit_is_that_visits_own(kind):
    """DN13 across days: one claim with two visits, the one of September 10 billed 99214, answered as 99213 and denied
    (CO-16), the one of September 17 paid with the payer's restatement (CO-B13) on it. The same code on another date is
    another service: its B13 restates that visit, never this one, so this visit's denial is listed as in the first test."""
    c = kind.conn
    usual(c, "99214", allowed=120, charge=220, start=900)
    usual(c, "99213", allowed=90, charge=150, start=910)
    lks = remit(c, "2026-10-01", "ZZ00T0126C001", [("99213", 220, 0, [("CO", "16", 220)], SVC),
                                                   ("99214", 220, 81, [("PR", "2", 24), ("CO", "45", 100), ("CO", "B13", 15)],
                                                    "2026-09-17", {"allowed": 120})], **TC)
    c.execute("UPDATE lines SET original_procedure_code = '99214' WHERE line_key = ?", (lks[0],))
    c.commit()
    detect(kind)
    got = [i for i in items(kind.conn, "ZZ00T0126") if i["work_state"] != "done"]
    assert [(i["signal"], i["work_state"], i["shortfall_cents"]) for i in got] == [("DENIED_MISSING_INFO", "work_now", 9000)], got


def test_what_the_code_change_rule_lets_fall_through(kind):
    """_restated_beside, read on the DN13 world's own lines: only a line paid nothing, with nothing on the patient's share,
    no B13 of its own and a charge of $20 or more falls through to the rule for lines paid nothing. The others stay the
    code-change rule's (the re-adjudication's pieces), and their rate bookkeeping is never touched."""
    c = kind.conn
    lk = _changed(c, "ZZ00T0124C001", b13="other")
    kind.reopen()
    det = Detector(kind.store, "d1", today=TODAY)
    det.run()
    l = next(x for x in det.lines if x["line_key"] == lk)
    adj = [("CO", "16", 22000)]
    assert det._restated_beside(l, adj, 0, 0) is True
    assert det._restated_beside(l, adj, 4000, 0) is False                       # paid something
    assert det._restated_beside(l, adj, 0, 5000) is False                       # on the patient's share
    assert det._restated_beside(l, adj + [("CO", "B13", 100)], 0, 0) is False   # it restates itself
    assert det._restated_beside(dict(l, charge_cents=1999), adj, 0, 0) is False  # a token piece under $20
    assert det._restated_beside(dict(l, charge_cents=2000), adj, 0, 0) is True   # $20 is no token


# ================================================================== DN7: a second payer's $0 answer that denies the share
SECOND = dict(payer="OTHERPLAN HEALTH", payer_id="OP001")
DN7_KEY = "ZZ00T0131|2026-09-10|99213"       # the audit's key of the service (bill, date of service, code)


def _share_denied(c, pcn: str = "ZZ00T0131C001", *, second: dict = SECOND, status: str = "2", adj: list | None = None,
                  paid: float = 0, first: list | None = None, first_paid: float = 72, on: str = "2026-10-05") -> tuple[str, str]:
    """The payer's usual $90 for the visit. TESTCARE HEALTH pays it $72 on 2026-09-25 and leaves the $18 coinsurance (PR-2;
    `first` for other adjustments), then the second payer answers the same claim id on `on` with claim status `status`,
    paying `paid` with `adj` (CO-16 on the coinsurance and OA-23, the first payer's adjudication, for the rest by default).
    Returns (the first payer's line key, the second payer's)."""
    usual(c)
    one = remit(c, "2026-09-25", pcn, [("99213", 150, first_paid, first if first is not None else [("PR", "2", 18), ("CO", "45", 60)],
                                        SVC, {"allowed": 90})], **TC)[0]
    two = remit(c, on, pcn, [("99213", 150, paid, adj if adj is not None else [("CO", "16", 18), ("OA", "23", 132)], SVC)],
                status=status, **second)[0]
    return one, two


def second_items(c, line_key: str) -> list[tuple]:
    """The live items on a line: (signal, payer group, work state, cents, expected cents)."""
    return [tuple(r) for r in c.execute("""SELECT signal, payer_group, work_state, shortfall_cents, expected_cents FROM findings
                                           WHERE line_key = ? AND COALESCE(stale, 0) = 0 ORDER BY finding_id""", (line_key,))]


@pytest.mark.parametrize("status, allowed", [("2", None), ("20", None), ("3", None), ("21", None), ("2", 90)],
                         ids=["second", "second_forwarded", "third", "third_forwarded", "second_with_its_allowed_amount"])
def test_a_second_payers_zero_answer_denying_the_share_is_listed_at_the_share(kind, status, allowed):
    """DN7: TESTCARE HEALTH paid $72 and left the $18 coinsurance; OTHERPLAN HEALTH, answering as second (or third) payer,
    paid nothing and denied the share (CO-16: the first payer's EOB missing, for one). That denial is listed as the second
    payer's, in Work now, worth the $18 share (never its rate for the visit), the first payer's payment and the share in
    its evidence; the self-audit finds the line held. Before: no item (the line rules read only the answers of a payer as
    primary, and the second payer rule ends on any answer of the second payer, $0 included), a gap of $18."""
    c = kind.conn
    _one, two = _share_denied(c, status=status)
    if allowed:
        # the second payer reports the first payer's allowed amount on its answer (AMT*B6), as many do
        c.execute("UPDATE lines SET allowed_cents = ? WHERE line_key = ?", (allowed * 100, two))
        c.commit()
    detect(kind)
    c = kind.conn
    assert second_items(c, two) == [("DENIED_MISSING_INFO", "Otherplan Health", "work_now", 1800, 1800)], items(c, "ZZ00T0131")
    it = next(i for i in items(c, "ZZ00T0131") if i["signal"] == "DENIED_MISSING_INFO")
    ss = it["evidence"]["second_share"]
    assert (ss["first_payer"], ss["first_paid_cents"], ss["first_paid_on"], ss["share_cents"], ss["left_cents"]) == \
        ("Testcare Health", 7200, "2026-09-25", 1800, 1800), ss
    assert "share" in it["evidence"]["basis"], it["evidence"]["basis"]
    assert audit_line(c, DN7_KEY, "second_payer_denied") == [("listed", 1800)] and audit_line(c, DN7_KEY) == []


@pytest.mark.parametrize("adj, want", [
    ([("CO", "16", 18), ("OA", "23", 132)], 1800),          # no price of its own: the share
    ([("CO", "45", 60), ("CO", "16", 90)], 1800),           # its price, $90, is above the share
    ([("CO", "45", 132), ("CO", "16", 18)], 1800),          # its price is the share
    ([("CO", "45", 140), ("CO", "16", 10)], 1000),          # its price, $10, is under the share
], ids=["no_price", "price_above_the_share", "price_is_the_share", "price_under_the_share"])
def test_the_share_is_never_worth_more_than_the_second_payers_own_price(kind, adj, want):
    """The share is held to the price the second payer put on its own line (the charge less its CO-45, the rest denied), as every
    denial is, and as the drawer reads it: with CO-45 $140 of the $150 charge and CO-16 on the last $10, the item is worth $10 on
    the list as in the drawer. It was listed at $18 (the review of the detection merge, 21 Dec 2026)."""
    from remitwatch import story
    _one, two = _share_denied(kind.conn, adj=adj)
    detect(kind)
    c = kind.conn
    assert second_items(c, two) == [("DENIED_MISSING_INFO", "Otherplan Health", "work_now", want, want)], items(c, "ZZ00T0131")
    fid = c.execute("SELECT finding_id FROM findings WHERE line_key = ? AND COALESCE(stale, 0) = 0", (two,)).fetchone()[0]
    assert story.explain(c, fid, today=TODAY)["next_step"]["expected_cents"] == want


def test_the_second_payers_denial_is_dated_by_its_own_window_from_its_answer(kind):
    """DN7: the item is the second payer's, dated by OTHERPLAN HEALTH's window from its own answer: the same last day as
    that payer's denial of another visit it answered as primary on the same day (a control on another bill)."""
    c = kind.conn
    _share_denied(c)
    remit(c, "2026-10-05", "ZZ00T0132C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **SECOND)
    detect(kind)
    c = kind.conn
    got = {pcn: d for pcn, d in c.execute("""SELECT patient_control_number, appeal_deadline FROM findings WHERE signal = 'DENIED_MISSING_INFO'
                                             AND COALESCE(stale, 0) = 0""")}
    assert got.get("ZZ00T0131C001") and got["ZZ00T0131C001"] == got.get("ZZ00T0132C001"), got
    assert got["ZZ00T0131C001"] > "2026-10-05", got


@pytest.mark.parametrize("second, adj, paid, first, first_paid", [
    (dict(payer="KENTUCKY MEDICAID", payer_id="KYMCD"), None, 0, None, 72),         # Medicaid: its member is never billed
    (SECOND, [("OA", "23", 150)], 0, None, 72),                                     # only the first payer's adjudication
    (SECOND, [("PR", "1", 18), ("OA", "23", 132)], 0, None, 72),                    # put on the patient's deductible
    (SECOND, [("OA", "23", 132)], 18, None, 72),                                    # paid the share
    (SECOND, None, 0, [("CO", "45", 60)], 90),                                      # the first payer left no share
    (SECOND, None, 0, [("PR", "2", 1), ("CO", "45", 60)], 89),                      # a share of $1
], ids=["medicaid_second_payer", "prior_payer_only", "to_the_patient", "paid", "no_share", "share_of_a_dollar"])
def test_what_is_no_denial_of_the_share(kind, second, adj, paid, first, first_paid):
    """DN7's guards: a Medicaid second payer (it pays the share only up to its own rate, and its member is never billed);
    an answer that only applies the first payer's adjudication (OA-23), one that put the share on the patient, or one that
    paid it; no share left by the first payer (paid in full), or a share of $1. No item on the second payer's answer, as
    before."""
    c = kind.conn
    _one, two = _share_denied(c, second=second, adj=adj, paid=paid, first=first, first_paid=first_paid)
    detect(kind)
    assert second_items(kind.conn, two) == [], items(kind.conn, "ZZ00T0131")


def test_a_first_payer_that_denied_the_service_is_the_line_never_a_share(kind):
    """DN7's guard: the first payer paid nothing (CO-16 on the whole visit) and the second payer denied too. The first payer's
    denial is the service's item, as before; nothing is listed on the second payer's answer (no share was left)."""
    c = kind.conn
    one, two = _share_denied(c, first=[("CO", "16", 150)], first_paid=0)
    detect(kind)
    c = kind.conn
    assert [x[:3] for x in second_items(c, one)] == [("DENIED_MISSING_INFO", "Testcare Health", "work_now")], items(c, "ZZ00T0131")
    assert second_items(c, two) == [], items(c, "ZZ00T0131")


@pytest.mark.parametrize("since, left", [(10, None), (8, 1000)], ids=["half_or_more", "under_half"])
@pytest.mark.parametrize("status", ["2", "20"], ids=["as_second_payer", "as_second_payer_forwarding"])
@pytest.mark.parametrize("reason", ["OA-23", "CO-45"], ids=["applying_the_first_answer", "contractual_only"])
def test_what_second_payers_paid_of_the_share_before_the_denial(kind, since, left, status, reason):
    """DN7: another second payer paid part of the $18 share before OTHERPLAN HEALTH's denial (claim status 2, or 20, which
    the ledger never holds; the rest as the first payer's adjudication, OA-23, or as contractual): half or more of it
    settles the share, as the self-audit reads it, so the denial lists nothing; under half, the denial is worth the rest.
    That payment as second payer is never read as the first payer's (only an answer as primary leaves the share)."""
    c = kind.conn
    usual(c)
    remit(c, "2026-09-25", "ZZ00T0131C001", [("99213", 150, 72, [("PR", "2", 18), ("CO", "45", 60)], SVC, {"allowed": 90})], **TC)
    grp, rc = reason.split("-")
    remit(c, "2026-09-30", "ZZ00T0131C001", [("99213", 150, since, [(grp, rc, 150 - since)], SVC)], status=status,
          payer="THIRDPLAN HEALTH", payer_id="TP001")
    two = remit(c, "2026-10-05", "ZZ00T0131C001", [("99213", 150, 0, [("CO", "16", 18), ("OA", "23", 132)], SVC)], status="2",
                **SECOND)[0]
    detect(kind)
    got = second_items(kind.conn, two)
    assert got == ([] if left is None else [("DENIED_MISSING_INFO", "Otherplan Health", "work_now", left, left)]), got


def test_the_second_payer_paying_the_share_later_closes_its_denial(kind):
    """DN7: the second payer paid the $18 on a later answer of the claim: its denial closes on that payment, its recovery the
    $18 that came (the payment rules, as for any denial); the self-audit counts nothing."""
    c = kind.conn
    _one, two = _share_denied(c)
    remit(c, "2026-11-02", "ZZ00T0131C001", [("99213", 150, 18, [("OA", "23", 132)], SVC)], status="2", **SECOND)
    detect(kind)
    c = kind.conn
    den = [i for i in items(c, "ZZ00T0131") if i["signal"] == "DENIED_MISSING_INFO"]
    assert [(i["work_state"], i["status"], i["recovered_cents"]) for i in den] == [("done", "resolved", 1800)], items(c, "ZZ00T0131")
    assert audit_line(c, DN7_KEY) == []


@pytest.mark.parametrize("more", [8, 80], ids=["under_half_the_share", "half_the_share_or_more"])
def test_what_a_later_payment_of_the_first_payer_does_to_the_second_payers_denial(kind, more):
    """DN7: the first payer paid the service again after the second payer's denial, on another claim id of the bill: $8 or $80
    more. Either is its own part of the service, so the second payer's denial stays listed at the $18 share. $80 used to close
    it as Paid, $18 recovered, though the second payer paid nothing: the per-run precision guard read the first payer's money
    as money on the share, and reads it so no more (the review of release 2, 21 Dec 2026)."""
    c = kind.conn
    _one, two = _share_denied(c)
    remit(c, "2026-11-02", "ZZ00T0131C002", [("99213", 150, more, [("CO", "45", 150 - more)], SVC, {"allowed": more})], **TC)
    detect(kind)
    c = kind.conn
    got = [(i["work_state"], i["status"], i["recovered_cents"]) for i in items(c, "ZZ00T0131") if i["signal"] == "DENIED_MISSING_INFO"]
    assert got == [("work_now", "open", None)], items(c, "ZZ00T0131")
    assert [x[3] for x in second_items(c, two)] == [1800]
    guard = next(r for r in sc.run_checks(c, today=TODAY) if r["id"] == "precision_guard")
    assert (guard["status"], guard["n"]) == ("ok", 0), guard


def test_a_second_payer_bill_a_person_sent_carries_the_answer(kind):
    """DN7's guard: a person billed OTHERPLAN HEALTH from the service's SECONDARY_NOT_BILLED item (marked Sent): that item
    works the second payer's answer (_snb_billed_answer), so no denial item is made beside it: the money is on one item."""
    c = kind.conn
    one, two = _share_denied(c)
    add_item(c, "snb-billed", signal="SECONDARY_NOT_BILLED", category="denial", status="appealed", line_key=one,
             patient_control_number="ZZ00T0131C001", service_date=SVC, procedure_code="99213", shortfall_cents=1800,
             expected_cents=1800, payment_date="2026-09-25", evidence={"second_payer": "Otherplan Health"})
    detect(kind)
    assert second_items(kind.conn, two) == [], items(kind.conn, "ZZ00T0131")


@pytest.mark.parametrize("balance, pat_paid, other, left", [(1800, 0, 0, 1800), (1000, 800, 0, 1000), (0, 1800, 0, None),
                                                            (0, 0, 0, None), (1800, 1800, 0, None), (800, 0, 1000, None),
                                                            (1800, 0, 500, 1300)],
                         ids=["open", "patient_paid_part", "patient_paid", "closed", "patient_paid_balance_left",
                              "another_payer_paid_half_in_ema", "another_payer_paid_under_half_in_ema"])
def test_emas_line_of_the_service_sizes_or_settles_the_share(kind, balance, pat_paid, other, left):
    """DN7 with EMA's line of the service on file: the share is listed at most at EMA's balance, less what the patient paid
    and what another payer posted on the line off the 835s; not at all when the patient paid the share, EMA's balance is
    $0, or another payer's money there reaches half the share."""
    c = kind.conn
    _one, two = _share_denied(c)
    c.execute("""INSERT INTO ema_link_map (link, bill, claim_id, method, votes, total, conflict, mapped_at, facility)
                 VALUES (731, 'ZZ00T0131', 'ZZ00T0131C001', 'exact', 1, 1, 0, '2026-10-06', 0)""")
    ema_line(c, 731, svc=SVC, cpt="99213", bill="ZZ00T0131", claim_id="ZZ00T0131C001", primary_payer="TESTCARE HEALTH",
             secondary_payer="OTHERPLAN HEALTH", ins_paid=7200 + other, contractual=6000, balance=balance, pat_paid_joined=pat_paid,
             status_class="pending", first_charge_posted="2026-09-11")
    if other:
        c.execute("""INSERT INTO ema_line_payments (link, svc, cpt, check_no, posted, payer, payer_group, role, ins_paid, rows, in_835)
                     VALUES (731, ?, '99213', '880000777', '2026-10-20', 'THIRDPLAN HEALTH', 'Thirdplan Health', 'secondary', ?, 1, 0)""",
                  (SVC, other))
        c.commit()
    detect(kind)
    got = second_items(kind.conn, two)
    assert got == ([] if left is None else [("DENIED_MISSING_INFO", "Otherplan Health", "work_now", left, left)]), got


def test_the_page_says_whose_denial_it_is_and_what_it_is_worth(kind):
    """DN7 on the page: the second payer's answer is the one to work (a corrected claim to it, inside its window), the item
    worth the share the first payer left, said in those words, and the archive's reading names the first payer's payment
    (archive_rules.other_payer_paid_first)."""
    from remitwatch import story
    c = kind.conn
    _one, two = _share_denied(c)
    detect(kind)
    c = kind.conn
    fid, hint = c.execute("SELECT finding_id, hint FROM findings WHERE line_key = ? AND COALESCE(stale, 0) = 0", (two,)).fetchone()
    assert hint.startswith("Paid by TESTCARE HEALTH as primary on 2026-09-25 ($72.00): this denial by OTHERPLAN HEALTH is about the "
                           "patient's share the primary left, $18.00"), hint
    x = story.explain(c, fid, today=TODAY)
    v, n = x["verdict"], x["next_step"]
    assert "Otherplan Health answered CO-16" in v["sentence"], v["sentence"]
    assert n["route"] == "corrected" and n["expected_cents"] == 1800, n
    assert n["expected_basis"] == "the patient's share Testcare Health left (coinsurance, $18.00): what this payer can owe as second payer", n


def test_a_level_reason_on_the_share_is_the_share_never_the_payers_rate(kind):
    """DN7: the second payer denied the share with a level-of-service reason (CO-150) on a visit, and it has a rate of its own
    for the visit ($90 on 25 paid lines): the denial is worth the $18 share, never its rate for the visit (the rule for
    level denials of an unpaid visit reads the answers of a payer as primary only)."""
    c = kind.conn
    usual(c, n=25, start=940, payer=SECOND)
    _one, two = _share_denied(c, adj=[("CO", "150", 18), ("OA", "23", 132)])
    detect(kind)
    assert second_items(kind.conn, two) == [("DENIED_LEVEL_OF_SERVICE", "Otherplan Health", "work_now", 1800, 1800)], \
        items(kind.conn, "ZZ00T0131")


def test_a_supplements_answer_after_another_payers_is_no_first_payer(kind):
    """DN7's guard: the only payment as 'primary' (claim status 1) carries OA-23, the prior payer's adjudication: a supplement
    paying its share after another payer's answer, never the first payer whose share a second payer owes
    (_after_other_payer). With no first payer's answer on file, nothing is listed on the second payer's denial."""
    c = kind.conn
    _one, two = _share_denied(c, first=[("PR", "2", 18), ("OA", "23", 60)])
    detect(kind)
    assert second_items(kind.conn, two) == [], items(kind.conn, "ZZ00T0131")


def test_what_reads_a_second_payers_answer_as_a_denial_of_the_share(kind):
    """_second_share_denied, read on the DN7 world's own lines: only an answer as second or third payer that paid nothing,
    put nothing on the patient, gives a reason of its own and charges more than $1, from a payer that is not Medicaid,
    beside another payer's standing payment as primary on or before it, is read as a denial of the share."""
    c = kind.conn
    one, two = _share_denied(c)
    kind.reopen()
    det = Detector(kind.store, "d1", today=TODAY)
    det.run()
    l = next(x for x in det.lines if x["line_key"] == two)
    first = next(x for x in det.lines if x["line_key"] == one)
    assert det._second_share_denied(l, "16", 0, 0)[0] == 1800
    assert det._second_share_denied(l, "16", 500, 0) is None                                   # it paid something
    assert det._second_share_denied(l, "16", 0, 1800) is None                                  # it put the share on the patient
    assert det._second_share_denied(l, None, 0, 0) is None                                     # no reason of its own
    assert det._second_share_denied(dict(l, charge_cents=100), "16", 0, 0) is None             # a $1 charge
    assert det._second_share_denied(dict(l, claim_status_code="1"), "16", 0, 0) is None        # an answer as primary
    assert det._second_share_denied(dict(l, payer_kind="medicaid"), "16", 0, 0) is None        # a Medicaid second payer
    assert det._second_share_denied(dict(l, payment_date="2026-09-24"), "16", 0, 0) is None    # before the first payer paid
    # the first payer's own answer is never its own first payer, by its payer id or by its group
    assert det._second_share_denied(dict(l, payer_id=first["payer_id"]), "16", 0, 0) is None
    assert det._second_share_denied(dict(l, payer_group=first["payer_group"]), "16", 0, 0) is None


# ------------------------------------------- a claim Medicare returned was never decided: a new claim within a year of the service, no appeal
@pytest.mark.parametrize("asked", ("first", "second"))
@pytest.mark.parametrize("served, answered, still", [
    ("2025-10-20", "2026-08-01", False),            # refused 113 days ago, but the year for a new claim is over
    ("2026-03-10", "2026-04-01", True)])            # past the 120 days of an appeal, and the year runs until March
def test_the_weekly_check_dates_a_returned_claim_by_the_new_claims_limit(kind, served, answered, still, asked):
    """The remark MA130 says so. 30 Dec 2026: the check called a visit of over a year ago missed, by the last day of an appeal nobody can make."""
    c = kind.conn
    usual(c, payer=KYM)
    usual(c, start=950)
    key, cents = f"ZZ00T0150|{served}|99213", 9000
    if asked == "second":
        remit(c, served[:8] + "28", "ZZ00T0150C001", [("99213", 150, 72, [("PR", "2", 18), ("CO", "45", 60)], served, {"allowed": 90})], **TC)
        cents = 1800
    lk = remit(c, answered, "ZZ00T0150C001", [("99213", 150, 0, [("CO", "16", 150 if asked == "first" else 18), *([("OA", "23", 132)] if asked == "second" else [])], served)],
               status="2" if asked == "second" else "1", **KYM)[0]
    remark(c, lk, "MA130")
    detect(kind)
    c = kind.conn
    mine = [x for x in items(c, "ZZ00T0150") if x["signal"] == "DENIED_MISSING_INFO"]
    assert [x["work_state"] for x in mine] == ["work_now" if still else "expired"]
    assert audit_line(c, key, "denial_in_window" if asked == "first" else "second_payer_denied") == [("listed", cents)] * still


# ============================================================================== a cut a plan takes off everything it pays (1 Jan 2027)
def _pays(c, n: int, cut: float, *, start: int = 700, reason: str = "96", payer: dict = TC, allowed: float = 100.0, on: str = "2026-03-05") -> None:
    """`n` visits the plan paid at `allowed`, less `cut` of it under `reason`."""
    for i in range(n):
        off = round(allowed * cut, 2)
        remit(c, on, f"ZZ00T{start + i:04d}C001",
              [("99214", 250, round(allowed - off, 2), [("CO", "45", 250 - allowed)] + ([("CO", reason, off)] if off else []), "2026-03-01", {"allowed": allowed})],
              **payer)


@pytest.mark.parametrize("always, cut, rest", [
    (0.02, 0.02, 0),            # the plan takes 2% off all it pays: a term of the plan
    (0.02, 0.20, 2000),         # ten times that: a part it refused
    (0, 0.02, 200),             # a plan that takes nothing off its other payments
], ids=["the plan's 2 percent", "a part refused", "this service alone"])
def test_a_share_the_plan_takes_off_everything_is_no_part_it_refused(kind, always, cut, rest):
    """The plan refused a visit as not covered and paid it when asked again, less the 2% it takes off every payment under the same reason. That is no second
    refusal a biller can work: one question to the plan covers them all (three rows of $1.66 to $6.20)."""
    c = kind.conn
    _pays(c, 12, always)
    remit(c, "2026-09-25", "ZZ00T0111C001", [("99214", 250, 0, [("CO", "96", 250)], SVC)], **TC)
    off = round(100 * cut, 2)
    remit(c, "2026-10-20", "ZZ00T0111C002", [("99214", 250, 100 - off, [("CO", "45", 150), ("CO", "96", off)], SVC, {"allowed": 100})], **TC)
    detect(kind)
    got = sorted((i["work_state"], i["shortfall_cents"]) for i in items(kind.conn, "ZZ00T0111") if i["work_state"] != "done")
    assert got == ([("work_now", rest)] if rest else []), items(kind.conn, "ZZ00T0111")


@pytest.mark.parametrize("n, often, listed", [(9, 9, False), (8, 8, True), (26, 12, True), (25, 12, False)],
                         ids=["ten with this one", "nine with this one", "under half of them", "half of them"])
def test_such_a_share_has_to_be_the_plans_habit(kind, n, often, listed):
    """Ten payments or more, and half of all it paid that year, show the habit."""
    c = kind.conn
    _pays(c, often, 0.02)
    _pays(c, n - often, 0, start=600)
    remit(c, "2026-09-25", "ZZ00T0111C001", [("99214", 250, 0, [("CO", "96", 250)], SVC)], **TC)
    remit(c, "2026-10-20", "ZZ00T0111C002", [("99214", 250, 98, [("CO", "45", 150), ("CO", "96", 2)], SVC, {"allowed": 100})], **TC)
    detect(kind)
    assert bool([i for i in items(kind.conn, "ZZ00T0111") if i["work_state"] == "work_now"]) == listed, items(kind.conn, "ZZ00T0111")


def test_an_item_made_of_that_share_before_leaves_by_name(kind, monkeypatch):
    """An older version had listed the 2% as a rest the plan refused. The run that knows the habit says why the item is gone."""
    from remitwatch import detect as dt
    from remitwatch import selfcheck as sc
    c = kind.conn
    _pays(c, 12, 0.02)
    remit(c, "2026-09-25", "ZZ00T0111C001", [("99214", 250, 0, [("CO", "96", 250)], SVC)], **TC)
    remit(c, "2026-10-20", "ZZ00T0111C002", [("99214", 250, 98, [("CO", "45", 150), ("CO", "96", 2)], SVC, {"allowed": 100})], **TC)
    with monkeypatch.context() as m:
        m.setattr(dt, "HABIT_LINES", 10 ** 6)
        detect(kind)
    old = [i for i in items(kind.conn, "ZZ00T0111") if i["work_state"] == "work_now"]
    assert [i["shortfall_cents"] for i in old] == [200]
    sc._save_facts(kind.conn)
    detect(kind)
    assert [i for i in items(kind.conn, "ZZ00T0111") if i["work_state"] == "work_now"] == []
    rules = [tuple(r)[0] for r in kind.conn.execute("SELECT DISTINCT rule FROM item_decisions ORDER BY 1")]
    assert "detect:plan_takes_a_share" in rules, rules
