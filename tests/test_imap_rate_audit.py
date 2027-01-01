"""The insurer map's rate audit: every fee or fee policy RemitWatch reads is read in the line's rate base (its payer group
with the line of business its contract class names), while each claim's windows are its payer group's. A Medicare Advantage
plan filed as a commercial one is in its own payer group since 1 Jan 2027 (store.own_plans).

Each test builds a payer whose plan is filed under another claim filing indicator than its line of business, so the
plan's rate base is not its payer group, and checks one reading: the windows of the claims of an item keyed by a rate
base, the product key, the PA and NP rule, the multiple-procedure share, the office state behind the Medicare yardstick,
the own-rate test of a claim no payer answered, the E/M-with-25 policy, and the size of a claim no payer answered.

Everything here is invented: payer and plan names, payer ids, NPIs, claim ids, member numbers and amounts. Each test that
runs detection runs on both kinds of store: the server's file and the serverless image held in memory."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import codes  # noqa: E402
from remitwatch.detect import _fid  # noqa: E402
from remitwatch.x12_837 import DDL as DDL_837, ensure_schema  # noqa: E402
from tests.test_plan_rates import DR, _site_837, claim, many, pcn, types, visit  # noqa: E402
from tests.test_sizes_and_rates import DOC, World, sv  # noqa: E402

ANTHEM = dict(payer="ANTHEM", payer_id="ANTTEST")
MA_PPO = "TEST MEDICARE ADVANTAGE PPO"      # a Medicare Advantage plan's contract class, filed as a commercial PPO (12): that plan's in everything (store.own_plans)
MCAID_PPO = "TEST CAPITATED MEDICAID"       # a Medicaid plan's, filed as a commercial PPO (12): its prices alone are the plan's


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


# =============================================================================================== windows of a rate base
def test_a_routine_amount_keyed_by_a_rate_base_dates_each_claim_by_its_payer_groups_window(tmp_path, kind):
    """Anthem-like: 25 Medicaid visits filed MC pay 99214 $117.60; six visits of a Medicaid plan filed
    as a commercial PPO (12) are paid $100.00. One routine-rate review, keyed by the plan's rate base (Anthem's Medicaid
    base). Its claims' payer group is Anthem's commercial group, whose window (the Claim Payment Dispute's two
    years) is not the base's: each claim's due date and last day, and the
    item's, are the payer group's, as a one-off item of the same claim is dated."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(many(100, 25, "99214", "223.65", "117.60", cfi="MC") + many(200, 6, "99214", "223.65", "100.00", cfi="12", cls=MCAID_PPO),
            "20260601", **ANTHEM)
    w.run(today="2026-06-15")
    item = w.one("signal='SECOND_RATE'")
    base, _bkind = codes.payer_group_kind("ANTHEM", "MC")
    grp, gkind = codes.payer_group_kind("ANTHEM", "12")
    assert item["ev"]["key_parts"][1] == base and item["payer_group"] == grp, (item["ev"]["key_parts"], item["payer_group"])
    facts = dict(payer_name="ANTHEM", payer_id="ANTTEST", cfi="12", carc="45", paid=True, code="99214")
    mine = codes.appeal_rule(grp, gkind, MCAID_PPO, **facts)
    theirs = codes.appeal_rule(base, gkind, MCAID_PPO, **facts)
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
    another base's and never decides a Medicaid plan's visit filed as a commercial PPO. (The rule learned from the
    remittances is 'in full' or '85 percent' today, and 85 percent is always accepted, so no verdict moves yet; the test sets a
    rule by hand to pin which base is read.)"""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(many(100, 25, "99214", "223.65", "117.60", cfi="MC") + many(200, 25, "99214", "223.65", "100.00", cfi="12")
            + [visit(800, "99214", "223.65", "82.32", cfi="12", cls=MCAID_PPO)], "20260420", **ANTHEM)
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


# =============================================================================================== c: the multiple-procedure share
def _two_procedures(i: int, second: str, *, cfi: str, cls: str | None = None, cas: str | None = None, rmk: str = "") -> str:
    """One claim: a Mohs (17311) paid $600.00 and a biopsy (11104) paid `second` ("0.00" with `cas`: denied), with the
    remark `rmk` on the biopsy when given."""
    mohs = sv("17311", "900.00", "600.00", "600.00", "1", "CAS*CO*45*300.00~")
    if cas:
        bx = sv("11104", "200.00", "0.00", None, "1", cas)
    else:
        bx = sv("11104", "200.00", second, second, "1", f"CAS*CO*45*{200 - float(second):.2f}~" + (f"LQ*HE*{rmk}~" if rmk else ""))
    return claim(i, mohs + bx, "1100.00", f"{600 + float(second):.2f}", cfi=cfi, cls=cls)


def _shares(w: World) -> None:
    """Anthem-like: its commercial plans (filed 12) pay a second procedure in full (15 days: the biopsy $150.00 beside a
    Mohs), its Medicare Advantage plan (filed 16) pays it half, as Medicare does (15 days at $75.00). Each base's biopsy rate
    is $150.00 on 25 lines of their own."""
    w.remit(many(100, 25, "11104", "200.00", "150.00", cfi="12") + many(130, 25, "11104", "200.00", "150.00", cfi="16")
            + [_two_procedures(200 + k, "150.00", cfi="12") for k in range(15)]
            + [_two_procedures(300 + k, "75.00", cfi="16") for k in range(15)], "20260420", **ANTHEM)


@pytest.mark.parametrize("cas, size, words", [
    ("CAS*CO*236*200.00~", 7500, "rank 2 -> 50% (this payer's usual practice)"),
    # priced by the payer at $120.00 before it denied it (CO-45 $80.00): above the plan's half ($75.00), so it was not
    # taken as a later procedure (never cut to the plan's half), and the price the payer put on it is what reversing the
    # denial pays: $120.00, below the full rate of $150.00 (detect.answer_price, the check of 11 Dec 2026)
    ("CAS*CO*45*80.00*CO*236*120.00~", 12000, "the payer's own price on this answer"),
])
def test_a_denied_second_procedure_is_sized_by_its_rate_bases_multiple_procedure_share(tmp_path, kind, cas, size, words):
    """A Medicare Advantage PPO filed as a commercial PPO (12) denies the biopsy beside a Mohs it paid. The biopsy is the
    day's second procedure, worth its plan's share of its rate: half of $150.00, the share its rate base (the plan's
    Medicare Advantage lines) pays, never the commercial plans' share of the same payer group (in full, which sized it at
    $150.00 before)."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    _shares(w)
    w.remit([_two_procedures(800, "0.00", cfi="12", cls=MA_PPO, cas=cas)], "20260425", **ANTHEM)
    det = w.run(today="2026-06-15")
    base, _k = codes.payer_group_kind("ANTHEM", "16")
    grp, _k = codes.payer_group_kind("ANTHEM", "12")
    assert det.mppr[(base, 2)]["pct"] == 0.5 and det.mppr[(grp, 2)]["pct"] == 1.0, det.mppr
    got = w.rows(f"patient_control_number='{pcn(800)}' AND procedure_code='11104'")
    assert [r["shortfall_cents"] for r in got] == [size], [(r["signal"], r["shortfall_cents"], r["ev"].get("basis")) for r in got]
    if words:
        assert words in got[0]["ev"]["basis"], got[0]["ev"]["basis"]
    w.store.close()


def test_a_second_procedure_billed_from_a_surgery_center_is_held_to_its_rate_bases_share_of_the_facility_rate(tmp_path, kind):
    """The same plan's biopsy beside a Mohs, billed from a surgery center (its 837 says place of service 24; its remittance
    gives an office), allowed $45.00: half the plan's own facility rate of $90.00, the share its rate base pays a second
    procedure. Priced at the facility as the plan's second procedure: no excess cut to appeal (_facility_priced). Read with
    the commercial plans' share of the same payer group (in full), it was listed as a second procedure paid 30% of the
    office rate."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    _shares(w)
    w.remit(many(400, 25, "11104", "200.00", "90.00", cfi="16", pos="24"), "20260420", **ANTHEM)
    w.remit([_two_procedures(800, "45.00", cfi="12", cls=MA_PPO)], "20260425", **ANTHEM)
    _site_837(w, [(800, "24")])
    det = w.run(today="2026-06-15")
    got = w.rows(f"patient_control_number='{pcn(800)}'")
    assert not got, [(r["signal"], r["procedure_code"], r["shortfall_cents"], r["ev"].get("basis")) for r in got]
    assert det.ema_counts.get("mppr_at_facility_rate") == 1, dict(det.ema_counts)
    w.store.close()


def _commercial_shares(w: World) -> None:
    """Anthem-like: its commercial plans (filed 12) pay a second procedure in full (15 days: the biopsy $150.00 beside a
    Mohs); its Medicare Advantage plan (filed 16) has paid no second procedure. Each base's biopsy rate is $150.00 on 25
    lines of its own."""
    w.remit(many(100, 25, "11104", "200.00", "150.00", cfi="12") + many(130, 25, "11104", "200.00", "150.00", cfi="16")
            + [_two_procedures(200 + k, "150.00", cfi="12") for k in range(15)], "20260420", **ANTHEM)


def test_a_denied_second_procedure_of_a_plan_with_no_share_of_its_own_is_sized_by_its_payer_groups_share_and_says_so(
        tmp_path, kind):
    """A Medicaid plan filed as a commercial PPO (12) denies the biopsy beside a Mohs it paid. Its rate base (the
    plan's Medicaid lines) has paid no second procedure, so it has no share of its own to learn. The biopsy is
    sized at its payer group's share (the commercial plans', in full: $150.00), as usual_rate sizes a line of a plan with
    no rate of its own by its payer's other plans, and the proof says whose share it is and why (it was sized at the usual
    half, $75.00, with no word of why). A biopsy of the same plan paid half its rate is not called short against that
    share: no line is held to another plan's figure."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    _commercial_shares(w)
    w.remit(many(160, 25, "11104", "200.00", "150.00", cfi="MC"), "20260418", **ANTHEM)
    w.remit([_two_procedures(800, "0.00", cfi="12", cls=MCAID_PPO, cas="CAS*CO*236*200.00~"),
             _two_procedures(801, "75.00", cfi="12", cls=MCAID_PPO)], "20260425", **ANTHEM)
    det = w.run(today="2026-06-15")
    base, _k = codes.payer_group_kind("ANTHEM", "MC")
    grp, _k = codes.payer_group_kind("ANTHEM", "12")
    assert (base, 2) not in det.mppr and det.mppr[(grp, 2)]["pct"] == 1.0, det.mppr
    got = w.rows(f"patient_control_number='{pcn(800)}' AND procedure_code='11104'")
    assert [r["shortfall_cents"] for r in got] == [15000], [(r["signal"], r["shortfall_cents"], r["ev"].get("basis")) for r in got]
    words = f"rank 2 -> 100% (the share {grp} pays: {base} has too few later procedures of its own to learn one from)"
    assert words in got[0]["ev"]["basis"], got[0]["ev"]["basis"]
    paid = w.rows(f"patient_control_number='{pcn(801)}'")
    assert not paid, [(r["signal"], r["procedure_code"], r["shortfall_cents"], r["ev"].get("basis")) for r in paid]
    w.store.close()


def test_a_paid_second_procedure_of_a_plan_with_no_share_of_its_own_is_never_called_short_against_its_payer_groups_share(
        tmp_path, kind):
    """The payer says it changed the biopsy's code (remark N22, no billed code reported) on a claim of the Medicare Advantage
    PPO filed as a commercial PPO (12), and paid it half its plan's rate beside a Mohs. The plan has paid no second procedure
    of its own (_commercial_shares), so its share is the usual half, and the biopsy was paid it: nothing short, no item. Its
    payer group's commercial plans pay a second procedure in full, but that share only sizes a line the payer allowed nothing
    for; a line it paid is never called short against another plan's share (it was listed $75.00 short, a change of code
    to appeal). Control: a commercial plan's biopsy paid half beside a Mohs, with the same remark, is $75.00 short of its own
    plans' share, in full."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    _commercial_shares(w)
    w.remit([_two_procedures(810, "75.00", cfi="12", cls=MA_PPO, rmk="N22"),
             _two_procedures(811, "75.00", cfi="12", rmk="N22")], "20260425", **ANTHEM)
    w.run(today="2026-06-15")
    got = {r["patient_control_number"]: (r["procedure_code"], r["shortfall_cents"]) for r in w.rows("signal='CODE_CHANGED'")}
    assert got == {pcn(811): ("11104", 7500)}, got
    w.store.close()


# =============================================================================================== d: the office state
def _facility_837(w: World, rows: list[tuple[int, str | None]]) -> None:
    """The 837s of these claims: billed from a surgery center (place of service 24) in the state given (2310C), or naming
    no state at all (None: no service facility, no billing provider's state)."""
    w.store.conn.executescript(DDL_837)
    ensure_schema(w.store.conn)
    for i, state in rows:
        w.store.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, place_of_service, service_date, "
                             "facility_name, facility_state) VALUES (?, ?, '24', '2026-04-01', ?, ?)",
                             (f"k837-{i}", pcn(i), "TEST SURGERY CENTER" if state else None, state))
    w.store.conn.commit()


def _repairs(w: World) -> None:
    """Anthem-like commercial lines: a repair (13132) is $1,000.00 at the office (25 lines); the payer has no facility rate
    of its own for it, so a surgery center's claim is held to the office rate at the fee schedule's facility share."""
    w.remit(many(100, 25, "13132", "1500.00", "1000.00"), "20260420", **ANTHEM)


def test_a_surgery_centers_repair_is_held_to_the_facility_share_of_its_offices_state(tmp_path, kind):
    """A repair billed from a surgery center in Indiana (its 837 names the center's state), its remittance giving an office,
    allowed $547.42: the payer's office rate at Indiana's fee schedule facility share (54.7 percent). Priced at the facility,
    it is not short. The payer group's name names no state, which used to mean Kentucky's share ($562.21), so the repair was
    listed as $452.58 short of the office rate. (The clinician's Medicare claims that day went to Kentucky's carrier: the
    837's state comes first.)"""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    _repairs(w)
    w.remit([visit(800, "13132", "1500.00", "547.42")], "20260425", **ANTHEM)
    _facility_837(w, [(800, "IN")])
    det = w.run(today="2026-06-15")
    line = next(x for x in det.lines if x.get("patient_control_number") == pcn(800))
    assert det._office_state(line) == "IN"
    got = w.rows(f"patient_control_number='{pcn(800)}'")
    assert not got, [(r["signal"], r["shortfall_cents"], r["ev"].get("basis")) for r in got]
    w.store.close()


def test_a_surgery_center_claim_of_no_known_state_has_no_fee_schedule_share(tmp_path, kind):
    """The same repair, its 837 naming no state, on a day the clinician sent Medicare nothing and with no EMA location: its
    office's state is not known. No state is assumed for it: the payer's own figure for the facility setting is not made from
    one state's fee schedule share (it was held to Kentucky's share before). A line paid either state's share was priced at
    the facility and is held to that share (tests/test_imap_r2_office_state.py)."""
    w = World(tmp_path, kind)
    _repairs(w)
    w.remit([visit(800, "13132", "1500.00", "562.21")], "20260425", **ANTHEM)
    _facility_837(w, [(800, None)])
    det = w.run(today="2026-06-15")
    line = next(x for x in det.lines if x.get("patient_control_number") == pcn(800))
    assert det._office_state(line) is None
    assert det._facility_figure(line, "13132", "") is None
    w.store.close()


def test_a_medicare_or_medicaid_group_that_names_its_state_keeps_it_when_the_office_is_not_known(tmp_path, kind):
    """The name is the last thing read: a line of a payer group whose name carries its state ('Medicaid IN') and whose
    office's state nothing else tells is priced by that state's fee schedule share; a line whose 837 names its office's
    state is priced by the office's."""
    w = World(tmp_path, kind)
    w.remit(many(100, 25, "13132", "1500.00", "1000.00", cfi="MC"), "20260420", payer="INDIANA MEDICAID", payer_id="INTEST")
    w.remit([visit(800, "13132", "1500.00", "547.42", cfi="MC"), visit(801, "13132", "1500.00", "562.21", cfi="MC")],
            "20260425", payer="INDIANA MEDICAID", payer_id="INTEST")
    _facility_837(w, [(800, None), (801, "KY")])
    det = w.run(today="2026-06-15")
    lines = {x["patient_control_number"]: x for x in det.lines if x.get("patient_control_number") in (pcn(800), pcn(801))}
    assert lines[pcn(800)]["payer_group"] == "Medicaid IN", lines[pcn(800)]["payer_group"]
    assert det._facility_figure(lines[pcn(800)], "13132", "")[0] == 54742
    assert det._facility_figure(lines[pcn(801)], "13132", "")[0] == 56221
    w.store.close()


@pytest.mark.parametrize("state, size, words", [
    ("IN", 54742, "facility share of it (55%)"),
    ("KY", 56221, "facility share of it (56%)"),
    (None, 56221, "the office's state is not known"),
])
def test_a_denied_surgery_center_repair_is_sized_at_its_offices_states_facility_share(tmp_path, kind, state, size, words):
    """A repair the surgery center billed (the remittance says place of service 24) is denied. The payer has no facility
    rate for it, so its size is the payer's office rate at the fee schedule's facility share, of the state its 837 names for
    the center: Indiana's 54.7 percent ($547.42), Kentucky's 56.2 percent ($562.21). It was Kentucky's for every office. An
    837 naming no state, with nothing else placing the office: never the office figure, which no surgery center is paid, but
    Kentucky's share, as before, and the size says the office's state is not known."""
    w = World(tmp_path, kind)
    _repairs(w)
    w.remit([claim(800, sv("13132", "1500.00", "0.00", None, "1", "CAS*CO*50*1500.00~"), "1500.00", "0.00", pos="24")],
            "20260425", **ANTHEM)
    _facility_837(w, [(800, state)])
    w.run(today="2026-06-15")
    got = w.rows(f"patient_control_number='{pcn(800)}'")
    assert [r["expected_cents"] for r in got] == [size], [(r["signal"], r["expected_cents"], r["ev"].get("basis")) for r in got]
    assert words in got[0]["ev"]["basis"], got[0]["ev"]["basis"]
    w.store.close()


# =============================================================================================== e: a never-answered line's own rate
def test_a_never_answered_line_priced_by_its_rate_bases_own_amounts_counts_them_as_the_payers_own(tmp_path, kind):
    """A claim no payer answered, of Anthem's commercial payer group (no remittance of that group is on file) whose rate base
    is the payer's Medicare Advantage plan: that plan's three biopsies paid $95.00 are the plan's own amounts, too few for a
    rate but agreeing (usual_rate writes them as the rate base's own). They size the line. Read against the payer group's
    name, they were not taken as the payer's own, and the line was left with no yardstick at all (ranked last, no dollars)."""
    w = World(tmp_path, kind)
    w.remit(many(100, 3, "11104", "200.00", "95.00", cfi="16"), "20260420", **ANTHEM)
    det = w.run(today="2026-06-15")
    base, _bkind = codes.payer_group_kind("ANTHEM", "16")
    grp, gkind = codes.payer_group_kind("ANTHEM", "12")
    assert base != grp and det._has_835(base) and not det._has_835(grp)
    line = {"payer_group": grp, "payer_kind": gkind, "rate_base": base, "year": "2026", "provider_tier": "unknown",
            "pos_class": "office", "modifiers_list": [], "service_date": "2026-05-01"}
    rate, basis = det._unanswered_rate(line, "11104", None)
    assert rate == 9500 and basis.startswith(f"{base}'s own 2026 amount for 11104"), (rate, basis)
    w.store.close()


# =============================================================================================== g: the E/M-with-25 policy
def _visit_25(i: int, allowed: str, *, cfi: str, cls: str | None = None) -> str:
    """One claim: a visit (99214) with modifier 25 paid `allowed`, beside a minor procedure (17000, a 10-day global) paid
    $40.00."""
    em = sv("99214", "223.65", allowed, allowed, "1", f"CAS*CO*45*{223.65 - float(allowed):.2f}~", mods="25")
    proc = sv("17000", "61.33", "40.00", "40.00", "1", "CAS*CO*45*21.33~")
    return claim(i, em + proc, "284.98", f"{float(allowed) + 40:.2f}", cfi=cfi, cls=cls)


HALVED = ("58.80", "58.70", "58.90", "58.60", "58.75")        # each within a hundredth of half the plan's $117.60


@pytest.mark.parametrize("n16", [2, 3])
def test_a_plans_routine_half_rate_for_a_visit_with_25_is_one_owners_question_whatever_indicator_it_was_filed_under(
        tmp_path, kind, n16):
    """Anthem-like: its Medicaid plan pays 99214 $117.60 (25 visits filed MC) and halves a visit with 25 beside a
    minor procedure on five of seven such visits: some filed MC, the rest filed as a commercial PPO (12) under the plan's
    contract class, as are the two it paid in full. Its commercial plans pay $100.00 and pay six such visits in full. The
    plan's cut is its routine: one owner's question for the plan (its rate base), with all five visits and their dollars,
    weighed against the plan's own seven visits, never one-off appeals. Pooled by payer group, the visits filed 12 were
    weighed against the commercial plans' visits paid in full (chance), and the plan's visits filed MC alone were too few
    (two) or made a question without the others (three)."""
    w = World(tmp_path, kind)
    w.remit(many(100, 25, "99214", "223.65", "117.60", cfi="MC") + many(200, 25, "99214", "223.65", "100.00", cfi="12")
            + [_visit_25(300 + k, a, cfi="MC") for k, a in enumerate(HALVED[:n16])]
            + [_visit_25(310 + k, a, cfi="12", cls=MCAID_PPO) for k, a in enumerate(HALVED[n16:])]
            + [_visit_25(320 + k, "100.00", cfi="12") for k in range(6)]
            + [_visit_25(330 + k, "117.60", cfi="12", cls=MCAID_PPO) for k in range(2)], "20260420", **ANTHEM)
    w.run(today="2026-06-15")
    base, _bkind = codes.payer_group_kind("ANTHEM", "MC")
    grp, _gkind = codes.payer_group_kind("ANTHEM", "12")
    item = w.one("signal='EM25_REDUCTION_POLICY'")
    gaps = [11760 - int(round(float(a) * 100)) for a in HALVED]
    assert item["finding_id"] == _fid("EM25_REDUCTION_POLICY", "EM25_REDUCTION_POLICY", base, "2026"), (item["title"], item["ev"].get("line_keys"))
    assert (item["ev"]["lines"], item["ev"]["listed_lines"], item["ev"]["halved_of_visits_by_code"]) == (5, 5, {"99214": [5, 7]})
    assert item["shortfall_cents"] == sum(gaps), (item["shortfall_cents"], sum(gaps))
    assert item["title"] == (f"{base} 2026: a visit with modifier 25 beside a minor procedure allowed at half the payer's own "
                             "rate on 5 of 7 such visits"), item["title"]
    # its payer group is the one most of its claims carry (a Medicaid plan filed as a PPO keeps its payer group's windows, routes and filters)
    assert item["payer_group"] == (base if n16 > 5 - n16 else grp), item["payer_group"]
    assert not w.rows("signal='UNDERPAID_VS_OWN_RATE' AND procedure_code='99214'"), \
        [(r["patient_control_number"], r["shortfall_cents"]) for r in w.rows("signal='UNDERPAID_VS_OWN_RATE'")]
    w.store.close()


def test_where_each_lines_rate_base_is_its_payer_group_the_em25_question_keeps_its_id_title_and_dollars(tmp_path, kind):
    """Most lines: a payer whose every plan's rate base is its payer group (no contract class names another line of
    business). Its routine half rate for a visit with 25 (five of seven such visits) is the owner's question it was before
    the insurer map: the same id (the payer group and year), title, payer group and dollars, and no one-offs."""
    w = World(tmp_path, kind)
    w.remit(many(200, 25, "99214", "223.65", "100.00", cfi="12")
            + [_visit_25(300 + k, a, cfi="12") for k, a in enumerate(("50.00", "49.90", "50.10", "49.80", "50.20"))]
            + [_visit_25(320 + k, "100.00", cfi="12") for k in range(2)], "20260420", **ANTHEM)
    det = w.run(today="2026-06-15")
    grp, gkind = codes.payer_group_kind("ANTHEM", "12")
    assert {det._base(l) for l in det.lines} == {grp}
    item = w.one("signal='EM25_REDUCTION_POLICY'")
    assert item["finding_id"] == _fid("EM25_REDUCTION_POLICY", "EM25_REDUCTION_POLICY", grp, "2026")
    assert (item["payer_group"], item["payer_kind"], item["payer_name"]) == (grp, gkind, grp)
    assert item["title"] == (f"{grp} 2026: a visit with modifier 25 beside a minor procedure allowed at half the payer's own "
                             "rate on 5 of 7 such visits"), item["title"]
    assert item["shortfall_cents"] == 5 * 10000 - (5000 + 4990 + 5010 + 4980 + 5020)
    assert (item["ev"]["lines"], item["ev"]["listed_lines"], item["ev"]["halved_of_visits_by_code"]) == (5, 5, {"99214": [5, 7]})
    assert not w.rows("signal='UNDERPAID_VS_OWN_RATE'")
    w.store.close()


# =============================================================================================== f: a never-answered claim's plan
def _sent_837(w: World, rows: list[tuple[int, str | None]], payer: str = "ANTHEM") -> None:
    """The 837s of claims no payer answered, read before detection: (claim number, claim filing indicator SBR09 or None),
    each sent once to `payer` on 2 May 2026 for an office visit of 1 May."""
    w.store.conn.executescript(DDL_837)
    ensure_schema(w.store.conn)
    for i, cfi in rows:
        w.store.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, payer_name, payer_id, filing_indicator, "
                             "bht_created, frequency_code, place_of_service, service_date) "
                             "VALUES (?, ?, ?, 'ANTTEST', ?, '2026-05-02', '1', '11', '2026-05-01')", (f"f837-{i}", pcn(i), payer, cfi))
    w.store.conn.commit()


@pytest.mark.parametrize("cfi, sizes", [("16", [7500, 60000]), ("12", [15000, 60000]), (None, [15000, 60000])])
def test_a_never_answered_claims_second_procedure_takes_the_share_of_the_plan_its_837_bills(tmp_path, kind, cfi, sizes):
    """Anthem-like (_shares): its commercial plans pay a second procedure in full, its Medicare Advantage plan pays half. A
    claim no payer answered holds a Mohs (17311) and a biopsy (11104); the never-answered passes name its payer group from
    the payer's name, Anthem's commercial group. Its 837 says which plan it went to: filed 16, it is the Medicare Advantage
    plan's claim, and the biopsy, the day's second procedure, is worth that plan's half of $150.00 (it was sized at the
    commercial plans' share, in full, before). Filed 12, or naming no filing indicator, it is the payer group's claim: in
    full, as before."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    _shares(w)
    _sent_837(w, [(900, cfi)])
    det = w.run(today="2026-06-15")
    grp, gkind = codes.payer_group_kind("ANTHEM", "12")
    base, _k = codes.payer_group_kind("ANTHEM", "16")
    assert det.mppr[(base, 2)]["pct"] == 0.5 and det.mppr[(grp, 2)]["pct"] == 1.0, det.mppr
    bases: list = []
    got = det.price_unanswered_lines(grp, gkind, "2026", [("17311", "2026-05-01", 90000, 1, None), ("11104", "2026-05-01", 20000, 1, None)],
                                     bases=bases, where={"patient_control_number": pcn(900)})
    assert [x[3] for x in got] == sizes, (got, bases)                  # in code order: the biopsy, then the Mohs
    if cfi == "16":
        assert all(b.startswith(f"{base} usual") and f"the claim's 837 bills {base}" in b for b in bases), bases
        assert f"rank 2 -> 50% (the share {base} pays)" in bases[0], bases
    else:
        assert all(b.startswith(f"{grp} usual") and "837" not in b for b in bases), bases
    w.store.close()


def test_a_never_answered_second_procedure_of_a_plan_with_no_share_of_its_own_takes_its_payer_groups_share_and_says_so(
        tmp_path, kind):
    """Anthem-like (_commercial_shares): its Medicare Advantage plan has paid no second procedure, its commercial plans pay
    one in full. A claim no payer answered, its 837 filed 16, holds a Mohs and a biopsy. The biopsy is the plan's (its own
    $150.00), and with no share of the plan's own to learn, its rank is sized at the payer group's share, in full, as it was
    sized before; the proof says whose share it is and why. The Mohs, which the plan has no amount of its own for, is sized as
    the payer group's, and says so."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    _commercial_shares(w)
    _sent_837(w, [(900, "16")])
    det = w.run(today="2026-06-15")
    grp, gkind = codes.payer_group_kind("ANTHEM", "12")
    base, _k = codes.payer_group_kind("ANTHEM", "16")
    assert (base, 2) not in det.mppr and det.mppr[(grp, 2)]["pct"] == 1.0, det.mppr
    bases: list = []
    got = det.price_unanswered_lines(grp, gkind, "2026", [("17311", "2026-05-01", 90000, 1, None), ("11104", "2026-05-01", 20000, 1, None)],
                                     bases=bases, where={"patient_control_number": pcn(900)})
    assert [x[3] for x in got] == [15000, 60000], (got, bases)                 # in code order: the biopsy, then the Mohs
    assert bases[0].startswith(f"{base} usual") and (
        f"rank 2 -> 100% (the share {grp} pays: {base} has too few later procedures of its own to learn one from)") in bases[0], bases
    assert f"the claim's 837 bills {base}, so the line is sized at that plan's own amount" in bases[0], bases
    assert bases[1].startswith(f"{grp} usual") and f"{base}, which has too few paid lines of its own for 17311" in bases[1], bases
    w.store.close()


@pytest.mark.parametrize("cfi, cents", [("16", 11760), ("CI", 10000)])
def test_a_never_answered_visit_is_sized_at_the_rate_of_the_plan_its_837_bills(tmp_path, kind, monkeypatch, cfi, cents):
    """Anthem-like: its Medicare Advantage plan pays 99214 $117.60 (25 visits filed 16), its commercial plans $100.00 (25
    visits filed 12). A visit no payer answered went out on an 837 to Anthem; the 837 pass names the claim's payer group
    from the payer's name (Anthem's commercial group: no answered claim of the member or of the payer id says otherwise).
    The 837's claim filing indicator says which plan it was billed to: filed 16, it is the Medicare Advantage plan's visit,
    worth that plan's $117.60 (it was sized at the commercial plans' $100.00 before); filed CI, the commercial plans'
    $100.00, as before. Its payer group, and so its windows and routes, stay the payer group's: our own claims name their plan's kind by
    this indicator so seldom that it says nothing of the plan where no remittance and no EMA charge names it."""
    from remitwatch import ema_reports as er
    from remitwatch.detect import Detector
    from remitwatch.store import Store
    from tests.test_837_sends import _remits, send
    from tests.test_features import claim as claim_835, svc
    from tests.test_fx_837 import clm837
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    for k in ("VERCEL", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_LEDGER", "REMITWATCH_TODAY"):
        monkeypatch.delenv(k, raising=False)
    claim_id = "CB0000M01C017"
    s = Store(str(tmp_path / "s.sqlite")) if kind == "file" else Store(":memory:", compact=True)
    er.ensure_schema(s.conn)
    ma = [claim_835(500 + i, svc("99214", "223.65", "117.60", "117.60", "CAS*CO*45*106.05~"), cfi="16") for i in range(25)]
    com = [claim_835(600 + i, svc("99214", "223.65", "100.00", "100.00", "CAS*CO*45*123.65~"), cfi="12") for i in range(25)]
    _remits(s, tmp_path, ma + com, "20261110")
    send(s, tmp_path, [clm837(claim_id, [("99214", "223.65", "20260914")], cfi=cfi)], "20260915")
    Detector(s, run_id="t1", today="2026-11-20").run()
    rows = [dict(r) for r in s.query("SELECT signal, payer_group, expected_cents, evidence FROM findings "
                                     "WHERE patient_control_number=? AND COALESCE(stale,0)=0", (claim_id,))]
    s.close()
    grp, _gkind = codes.payer_group_kind("ANTHEM", "12")
    base, _bkind = codes.payer_group_kind("ANTHEM", "16")
    assert [(r["signal"], r["payer_group"], r["expected_cents"]) for r in rows] == [("NO_ANSWER", grp, cents)], \
        [(r["signal"], r["payer_group"], r["expected_cents"], json.loads(r["evidence"]).get("line_basis")) for r in rows]
    why = json.loads(rows[0]["evidence"])["line_basis"][0]
    assert (f"the claim's 837 bills {base}" in why) == (cfi == "16"), why


def test_a_never_answered_line_its_837s_plan_has_no_amount_for_is_sized_as_its_payer_groups_and_says_so(tmp_path, kind):
    """The plan an 837 bills may have too few paid lines to learn a rate from. Anthem-like: its Medicare Advantage plan has
    paid only office visits (25 visits filed 16 at $117.60); its commercial plans pay 99214 $100.00 and a biopsy (11104)
    $150.00 (25 lines each). A claim no payer answered, billed on an 837 filed 16, holds a visit and a biopsy: the visit is
    worth its plan's $117.60, and the biopsy, which its plan has no amount of its own for, is sized as the payer group's
    ($150.00), as usual_rate sizes a line of a plan that shows no rate of its own; the proof says so. Medicare's fee for the
    biopsy is on file ($95.00, the figure a Medicare Advantage plan's own yardstick reaches next): it is not the plan's own
    amount, so it does not size the line, which keeps its size of before. The same claim billed to Anthem's Medicaid plan
    (filed MC), of which no paid line is on file, is sized as the payer group's on both lines, and the proof says that too."""
    w = World(tmp_path, kind)
    w.remit(many(100, 25, "99214", "223.65", "117.60", cfi="16") + many(200, 25, "99214", "223.65", "100.00", cfi="12")
            + many(300, 25, "11104", "200.00", "150.00", cfi="12"), "20260420", **ANTHEM)
    w.remit(many(400, 25, "11104", "200.00", "95.00", cfi="MB"), "20260301", payer="KY MEDICARE", payer_id="15102")
    _sent_837(w, [(900, "16"), (901, "MC")])
    det = w.run(today="2026-06-15")
    grp, gkind = codes.payer_group_kind("ANTHEM", "12")
    ma, _k = codes.payer_group_kind("ANTHEM", "16")
    mcd, _k = codes.payer_group_kind("ANTHEM", "MC")
    assert len({grp, ma, mcd}) == 3 and det._has_835(ma) and not det._has_835(mcd)
    # the test has teeth: read in the plan's own base, the biopsy would reach Medicare's fee
    plan = det._plan_of_837(grp, pcn(900))
    mine = {"payer_group": grp, "payer_kind": gkind, "iprod": plan[0], "rate_base": plan[1], "procedure_code": "11104",
            "year": "2026", "pos_class": "office", "service_date": "2026-05-01", "modifiers_list": []}
    assert det._unanswered_rate(mine, "11104", None)[0] == 9500, det._unanswered_rate(mine, "11104", None)
    billed = [("99214", "2026-05-01", 22365, 1, None), ("11104", "2026-05-01", 20000, 1, None)]
    b900: list = []
    b901: list = []
    got900 = det.price_unanswered_lines(grp, gkind, "2026", billed, bases=b900, where={"patient_control_number": pcn(900)})
    got901 = det.price_unanswered_lines(grp, gkind, "2026", billed, bases=b901, where={"patient_control_number": pcn(901)})
    assert [x[3] for x in got900] == [15000, 11760], (got900, b900)    # in code order: the biopsy, then the visit
    assert b900[1].startswith(f"{ma} usual") and f"the claim's 837 bills {ma}" in b900[1], b900
    assert b900[0].startswith(f"{grp} usual") and f"{ma}, which has too few paid lines of its own for 11104" in b900[0], b900
    assert [x[3] for x in got901] == [15000, 10000], (got901, b901)
    assert all(b.startswith(f"{grp} usual") and f"{mcd}, which has no paid line on file" in b for b in b901), b901
    w.store.close()


def test_a_never_answered_claim_the_payers_answers_name_as_a_plan_keeps_that_plan_whatever_its_837_was_filed_as(tmp_path, kind):
    """The other way round: a claim whose payer group the remittances gave (the same member's answered claims, or most claims
    sent under the payer id, were Anthem's Medicare Advantage plan's) went out on an 837 filed as commercial (CI, what an
    office may write for any plan). The payer's own answers name its plan better than the filing indicator the office wrote:
    the claim is sized as the Medicare Advantage plan's, as before, and its proof names no other plan."""
    w = World(tmp_path, kind)
    w.remit(many(100, 25, "99214", "223.65", "117.60", cfi="16") + many(200, 25, "99214", "223.65", "100.00", cfi="12"),
            "20260420", **ANTHEM)
    _sent_837(w, [(900, "CI")])
    det = w.run(today="2026-06-15")
    ma, makind = codes.payer_group_kind("ANTHEM", "16")
    bases: list = []
    got = det.price_unanswered_lines(ma, makind, "2026", [("99214", "2026-05-01", 22365, 1, None)], bases=bases,
                                     where={"patient_control_number": pcn(900)})
    assert [x[3] for x in got] == [11760] and "837" not in bases[0], (got, bases)
    w.store.close()
