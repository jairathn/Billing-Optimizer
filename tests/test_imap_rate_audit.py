"""The insurer map's rate audit: every fee or fee policy RemitWatch reads is read in the line's rate base (its payer group
with the line of business its contract class names), while each claim's windows stay its payer group's (the insurer
map's open question 5).

Each test builds a payer whose plan is filed under another claim filing indicator than its line of business, so the
plan's rate base is not its payer group, and checks one reading: the windows of the claims of an item keyed by a rate
base, the product key, the PA and NP rule, the multiple-procedure share, the office state behind the Medicare yardstick,
the own-rate test of a claim no payer answered, the E/M-with-25 policy, and the size of a claim no payer answered.

Everything here is invented: payer and plan names, payer ids, NPIs, claim ids, member numbers and amounts. Each test that
runs detection runs on both kinds of store: the server's file and the serverless image held in memory."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import codes  # noqa: E402
from tests.test_plan_rates import DR, many, pcn, types, visit  # noqa: E402
from tests.test_sizes_and_rates import DOC, World  # noqa: E402

ANTHEM = dict(payer="ANTHEM", payer_id="ANTTEST")
MA_PPO = "TEST MEDICARE ADVANTAGE PPO"      # a Medicare Advantage plan's contract class, filed as a commercial PPO (12)


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


# =============================================================================================== windows of a rate base
def test_a_routine_amount_keyed_by_a_rate_base_dates_each_claim_by_its_payer_groups_window(tmp_path, kind):
    """Anthem-like: 25 Medicare Advantage visits filed 16 pay 99214 $117.60; six visits of a Medicare Advantage PPO filed
    as a commercial PPO (12) are paid $100.00. One routine-rate review, keyed by the plan's rate base (Anthem's Medicare
    Advantage base). Its claims' payer group is Anthem's commercial group, whose window (the Claim Payment Dispute's two
    years) is not the base's (180 days, the default for the payer kind): each claim's due date and last day, and the
    item's, are the payer group's, as a one-off item of the same claim is dated."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(many(100, 25, "99214", "223.65", "117.60", cfi="16") + many(200, 6, "99214", "223.65", "100.00", cfi="12", cls=MA_PPO),
            "20260601", **ANTHEM)
    w.run(today="2026-06-15")
    item = w.one("signal='SECOND_RATE'")
    base, _bkind = codes.payer_group_kind("ANTHEM", "16")
    grp, gkind = codes.payer_group_kind("ANTHEM", "12")
    assert item["ev"]["key_parts"][1] == base and item["payer_group"] == grp, (item["ev"]["key_parts"], item["payer_group"])
    facts = dict(payer_name="ANTHEM", payer_id="ANTTEST", cfi="12", carc="45", paid=True, code="99214")
    mine = codes.appeal_rule(grp, gkind, MA_PPO, **facts)
    theirs = codes.appeal_rule(base, gkind, MA_PPO, **facts)
    due, last = codes.window_end("2026-06-01", mine), codes.legal_deadline("2026-06-01", mine)
    # the test has teeth: the base's rule gives another date
    assert codes.window_end("2026-06-01", theirs) != due
    want = [due] + ([last] if last and last > due else [])
    assert [c[3:] for c in item["ev"]["claims"]] == [want] * 6, item["ev"]["claims"]
    assert item["ev"]["deadlines"] == [want[:1] + [6, 6 * 1760] + want[1:]], item["ev"]["deadlines"]
    assert item["appeal_deadline"] == due, (item["appeal_deadline"], due)
    w.store.close()


# =============================================================================================== a: the product's own amount
def test_a_plans_line_is_judged_by_its_own_rate_bases_product_not_another_bases_lines_filed_alike(tmp_path, kind):
    """Anthem-like: its commercial lines filed 12 pay 99214 $100.00 (25 lines); its Medicare Advantage plan pays $117.60 (25
    lines filed 16). A visit of a Medicare Advantage PPO filed as a commercial PPO (12) paid $100.00 is short $17.60 against
    its plan's rate base. The commercial lines filed 12 share its payer group and filing indicator, but they are another
    rate base's product: they never make the visit "paid its own product's amount" (before: read by the payer group, the
    visit was dropped as paid its product's own amount and its $17.60 left off the list). Control: a commercial visit paid
    $100.00 is paid its rate and listed nowhere."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))            # (Medicare's carrier that day: the office is in Kentucky)
    w.remit(many(100, 25, "99214", "223.65", "117.60", cfi="16") + many(200, 25, "99214", "223.65", "100.00", cfi="12"),
            "20260420", **ANTHEM)
    w.remit([visit(800, "99214", "223.65", "100.00", cfi="12", cls=MA_PPO), visit(801, "99214", "223.65", "100.00", cfi="12")],
            "20260425", **ANTHEM)
    det = w.run(today="2026-06-15")
    got = {r["patient_control_number"]: (r["expected_cents"], r["shortfall_cents"]) for r in w.rows("category='underpayment'")}
    assert got == {pcn(800): (11760, 1760)}, got
    assert not det.ema_counts.get("paid_product_own_amount"), dict(det.ema_counts)
    w.store.close()


# =============================================================================================== b: the PA and NP rule by the 837
def test_the_pa_np_rule_a_line_its_837_names_an_np_is_held_to_is_its_rate_bases(tmp_path, kind):
    """A visit whose remittance names no clinician and whose 837 names a PA or NP is no underpayment when it was paid the
    payer's PA/NP rate (_paid_np_rate_by_837). That rule is its rate base's: a payer group's rule for its commercial lines is
    another base's and never decides a Medicare Advantage plan's visit filed as a commercial PPO. (The rule learned from the
    remittances is 'in full' or '85 percent' today, and 85 percent is always accepted, so no verdict moves yet; the test sets a
    rule by hand to pin which base is read.)"""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(many(100, 25, "99214", "223.65", "117.60", cfi="16") + many(200, 25, "99214", "223.65", "100.00", cfi="12")
            + [visit(800, "99214", "223.65", "82.32", cfi="12", cls=MA_PPO)], "20260420", **ANTHEM)
    det = w.run(today="2026-06-15")
    line = next(x for x in det.lines if x.get("patient_control_number") == pcn(800))
    base, grp = line.get("rate_base"), line.get("payer_group")
    assert base and grp and base != grp, (base, grp)
    det._np_by_837 = {line["line_key"]: "nonphysician"}
    key = {"payer_key": (base, "2026", "99214", "office", "")}
    det.np_ratio, det.np_votes = {(grp, "2026"): 0.70}, {}        # a rule of the payer group's commercial lines only
    assert det._paid_np_rate_by_837(line, 11760, 8232, key) is False
    assert det._paid_np_rate_by_837(line, 11760, 8232, None) is False
    det.np_ratio = {(base, "2026"): 0.70}                         # the rate base's own rule is read
    assert det._paid_np_rate_by_837(line, 11760, 8232, key) is True
    assert det._paid_np_rate_by_837(line, 11760, 8232, None) is True
    w.store.close()
