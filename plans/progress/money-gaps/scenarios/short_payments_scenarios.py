"""Scratch (never committed): reproduce, with invented data, each mechanism a reader named for the self-audit's
short_vs_payer_rate gap (money row short_payments), and try to refute it. Each test builds an invented world of 835s,
runs the real Detector, then selfcheck.self_audit(force=True), and checks what the audit counts and how it holds it.

Run: env -u ANTHROPIC_BASE_URL python3 -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=failed -s <this file>"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import ema_reports as er  # noqa: E402
from remitwatch import selfcheck as sc  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.gapdiag_sp_helpers import (CAN_SERIALIZE, DOC, DOC2, DR, DR2, NP, NR, World, audit, bill, claim, items, many,  # noqa: E402,F401
                                      meta, pcn, reversal, show, sv, visit)

TODAY = "2026-06-15"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    for k in ("VERCEL", "VERCEL_ENV", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_PAYER_ALIASES", "REMITWATCH_EMA_LEDGER",
              "REMITWATCH_TODAY", "REMITWATCH_MEMORY_BUDGET_MB", "REMITWATCH_MAX_SECONDS", "REMITWATCH_CYCLE_BUDGET_SECONDS",
              "REMITWATCH_STALE_DAYS", "REMITWATCH_AUDIT_WASTED_ITEMS", "REMITWATCH_AUDIT_GAP_CENTS", "REMITWATCH_STATE_DIR",
              "DROPBOX_APP_KEY", "DROPBOX_APP_SECRET", "DROPBOX_REFRESH_TOKEN", "SMTP_HOST", "REPORT_TO", "ALERT_WEBHOOK_URL",
              "TRIZETTO_SFTP_USER", "SRFAX_ACCESS_ID", "CRON_SECRET"):
        monkeypatch.delenv(k, raising=False)
    sc._GROUPS.clear()


@pytest.fixture(params=["file", "compact", "image"])
def kind(request):
    if request.param == "image" and not CAN_SERIALIZE:
        pytest.skip("this SQLite build cannot serialize a store image")
    return request.param


def run_world(tmp_path, kind, build, today=TODAY, name="?"):
    w = World(tmp_path, "compact" if kind == "image" else kind)
    w.kind = kind
    build(w)
    det = w.detect(today)
    w.reopen()
    a = audit(w, today)
    its = items(w.conn, "category IN ('underpayment','contract','downcoding','denial','bundling') OR signal IN "
                        "('SECOND_RATE','OLD_FEE_SCHEDULE','PROVIDER_RATE_GAP','UNDERPAID_VS_OWN_RATE','MPPR_EXCESS')")
    wiring = meta(w.conn, "ema:wiring")
    past_due = meta(w.conn, "detect:rate_past_due")
    counts = (wiring.get("counts") if isinstance(wiring, dict) else None) or {}
    show(name, kind, a, its, {"past_due": past_due, "wiring_counts": {k: v for k, v in (counts or {}).items() if v}
                                                                     if isinstance(counts, dict) else counts})
    return w, det, a, its, wiring, past_due


# ================================================================================================== control (SP16)
def b_oneoff(w):
    w.remit(many(100, 60, "99213", "150.00", "90.00") + [visit(900, "99213", "150.00", "70.00")], "20260415")


def test_control_a_one_off_short_line_is_listed(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_oneoff, name="control_oneoff")
    sp = [x for x in a["lines"] if x["key"] == f"{bill(900)}|2026-04-01|99213"]
    assert [(x["list"], x["cents"]) for x in sp] == [("listed", 2000)], sp
    assert [(i["signal"], i["work_state"]) for i in its if i["pcn"] == pcn(900)] == [("UNDERPAID_VS_OWN_RATE", "work_now")]
    w.close()


def sp(a, key):
    """The audit's short_vs_payer_rate lines of one service key."""
    return [x for x in a["lines"] if x["key"] == key]


def gap_summary(a):
    return sorted((g["key"], g["cents"], g["held_as"]) for g in a["gaps"])


def no_rate_items(its):
    return [i for i in its if i["category"] in ("underpayment", "contract") or i["signal"] in
            ("SECOND_RATE", "OLD_FEE_SCHEDULE", "PROVIDER_RATE_GAP", "UNDERPAID_VS_OWN_RATE", "MPPR_EXCESS")]


# ================================================================================================== SP1: a plan's own schedule
def b_plan_split(w):
    lines = []
    for k in range(12):
        g = f"NET{k:03d}"
        lines += many(1000 + 20 * k, 10, "99214", "223.65", "120.00", group=g)
        lines += many(2000 + 20 * k, 10, "99213", "156.66", "90.00", group=g)
    lines += many(3000, 12, "99214", "223.65", "108.00", group="BIG001") + many(3100, 12, "99213", "156.66", "80.00", group="BIG001")
    w.remit(lines, "20260415", payer="UMR", payer_id="UMRTEST")


def test_sp1_plan_split_employer_group_paid_its_own_schedule(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_plan_split, name="SP1_plan_split")
    want = sorted([(f"{bill(3000 + k)}|2026-04-01|99214", 1200, "no_item") for k in range(12)]
                  + [(f"{bill(3100 + k)}|2026-04-01|99213", 1000, "no_item") for k in range(12)])
    assert gap_summary(a) == want, gap_summary(a)
    assert not no_rate_items(its), its
    w.close()


def b_k12(w):
    """An HMO product (REF*CE) paying 17311 its own amount on 4 lines among 60 at the payer's other amount; the office state
    known from the clinician's Medicare KY claims of the day (detect._office_state)."""
    w.remit(many(1, 25, "99214", "223.65", "127.80", cfi="MB"), "20260301", payer="KY MEDICARE", payer_id="15102")
    w.remit(many(100, 60, "17311", "900.00", "660.00") + many(200, 4, "17311", "900.00", "511.54", cls="TEST HMO PLAN"), "20260415")


def test_sp1_k12_product_own_amount(tmp_path, kind):
    w, det, a, its, wiring, _ = run_world(tmp_path, kind, b_k12, name="SP1_k12_product")
    want = sorted([(f"{bill(200 + k)}|2026-04-01|17311", 14846, "no_item") for k in range(4)])
    assert gap_summary(a) == want, gap_summary(a)
    assert not no_rate_items(its), its
    assert (wiring.get("counts") or {}).get("paid_product_own_amount") == 4, wiring.get("counts")
    w.close()


def b_plan_one_code(w):
    """Refutation probe: the employer plan differs on ONE code only (PLAN_DIFFER_MIN is 2): not read apart."""
    lines = []
    for k in range(12):
        g = f"NET{k:03d}"
        lines += many(1000 + 20 * k, 10, "99214", "223.65", "120.00", group=g)
        lines += many(2000 + 20 * k, 10, "99213", "156.66", "90.00", group=g)
    lines += many(3000, 12, "99214", "223.65", "108.00", group="BIG001") + many(3100, 12, "99213", "156.66", "90.00", group="BIG001")
    w.remit(lines, "20260415", payer="UMR", payer_id="UMRTEST")


def test_sp1_variant_plan_differs_on_one_code(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_plan_one_code, name="SP1_variant_one_code")
    # observed: not read apart; its 12 lines at one amount become the owner's SECOND_RATE, a gap by SP2's route
    assert gap_summary(a) == sorted([(f"{bill(3000 + k)}|2026-04-01|99214", 1200, "no_item") for k in range(12)]), gap_summary(a)
    assert [(i["signal"], i["work_state"], i["state_rule"]) for i in no_rate_items(its)] == [("SECOND_RATE", "work_now", "owner_decision")]
    w.close()


# ================================================================================================== SP2: owner's / repricing items
def b_second_rate(w):
    w.remit(many(100, 60, "99213", "150.00", "90.00") + many(200, 6, "99213", "150.00", "70.00"), "20260415")


def test_sp2a_second_rate_lines_are_unfindable(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_second_rate, name="SP2a_second_rate")
    want = sorted([(f"{bill(200 + k)}|2026-04-01|99213", 2000, "no_item") for k in range(6)])
    assert gap_summary(a) == want, gap_summary(a)
    sr = [i for i in its if i["signal"] == "SECOND_RATE"]
    assert [(i["work_state"], i["state_rule"], i["status"], i["pcn"], i["svc"], i["code"]) for i in sr] == \
        [("work_now", "owner_decision", "open", None, None, "99213")], sr
    assert sr[0]["ev_line_keys"] == 6, sr
    # the index files it under (None, '', code): no line key reaches it
    idx = sc._item_index(w.conn)
    assert [k for k, v in idx["service"].items() if any(e[3] == "SECOND_RATE" for e in v)] == [(None, "", "99213")]
    # the owner decides (lets it go): still a gap, no_item (the audit cannot find the decision either)
    w.conn.execute("UPDATE findings SET status='dismissed', work_state='accepted' WHERE signal='SECOND_RATE'")
    w.conn.commit()
    a2 = audit(w, TODAY)
    show("SP2a_second_rate_after_owner_decision", kind, a2, items(w.conn, "signal='SECOND_RATE'"))
    assert gap_summary(a2) == want, gap_summary(a2)
    w.close()


def b_provider_gap(w):
    w.remit(many(100, 120, "99213", "150.00", "90.00") + many(400, 12, "99213", "150.00", "80.00", npi=DOC2, prov=DR2), "20260415")


def test_sp2b_provider_rate_gap_lines_are_unfindable(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_provider_gap, name="SP2b_provider_gap")
    want = sorted([(f"{bill(400 + k)}|2026-04-01|99213", 1000, "no_item") for k in range(12)])
    assert gap_summary(a) == want, gap_summary(a)
    pg = [i for i in its if i["signal"] == "PROVIDER_RATE_GAP"]
    assert [(i["work_state"], i["state_rule"], i["status"], i["pcn"], i["svc"]) for i in pg] == \
        [("work_now", "owner_decision", "open", None, None)], pg
    w.close()


def b_old_schedule(w):
    w.remit(many(50, 30, "99214", "223.65", "110.00", dos="20250601"), "20250615")
    w.remit(many(100, 60, "99214", "223.65", "120.00", dos="20260201"), "20260215")
    w.remit(many(900, 5, "99214", "223.65", "110.00", dos="20260401"), "20260415")


def test_sp2c_old_fee_schedule_lines_are_unfindable(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_old_schedule, name="SP2c_old_schedule")
    want = sorted([(f"{bill(900 + k)}|2026-04-01|99214", 1000, "no_item") for k in range(5)])
    assert gap_summary(a) == want, gap_summary(a)
    ofs = [i for i in its if i["signal"] == "OLD_FEE_SCHEDULE"]
    assert [(i["work_state"], i["state_rule"], i["status"], i["pcn"], i["svc"]) for i in ofs] == \
        [("work_now", "repricing", "open", None, None)], ofs
    w.close()


# ================================================================================================== SP3: facility setting
def b_facility(w):
    w.remit(many(100, 60, "11102", "150.00", "100.00", pos="11") + many(200, 4, "11102", "150.00", "70.00", pos="22"), "20260415")


def test_sp3_facility_pos(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_facility, name="SP3_facility_pos22")
    want = sorted([(f"{bill(200 + k)}|2026-04-01|11102", 3000, "no_item") for k in range(4)])
    assert gap_summary(a) == want, gap_summary(a)
    assert not no_rate_items(its), its
    w.close()


def b_telehealth(w):
    w.remit(many(100, 60, "99213", "150.00", "90.00", pos="11") + many(200, 4, "99213", "150.00", "80.00", pos="02"), "20260415")


def test_sp3_telehealth_pos02(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_telehealth, name="SP3_telehealth_pos02")
    want = sorted([(f"{bill(200 + k)}|2026-04-01|99213", 1000, "no_item") for k in range(4)])
    assert gap_summary(a) == want, gap_summary(a)
    assert not no_rate_items(its), its
    w.close()


# ================================================================================================== SP4: B6 repeats the payment
def b_b6_paid(w):
    lines = many(100, 60, "99213", "150.00", "90.00")
    for k in range(3):
        lines.append(claim(300 + k, sv("99213", "150.00", "50.00", "50.00", "1", "CAS*CO*45*60.00~CAS*PR*3*40.00~"), "150.00", "50.00",
                           pr="40.00"))
    w.remit(lines, "20260415")


def test_sp4_b6_repeats_paid_beside_patient_share(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_b6_paid, name="SP4_b6_paid")
    want = sorted([(f"{bill(300 + k)}|2026-04-01|99213", 4000, "no_item") for k in range(3)])
    assert gap_summary(a) == want, gap_summary(a)
    assert not no_rate_items(its), its
    w.close()


def b_b6_true(w):
    """Control: the same lines with AMT*B6 the true allowed amount ($90.00)."""
    lines = many(100, 60, "99213", "150.00", "90.00")
    for k in range(3):
        lines.append(claim(300 + k, sv("99213", "150.00", "50.00", "90.00", "1", "CAS*CO*45*60.00~CAS*PR*3*40.00~"), "150.00", "50.00",
                           pr="40.00"))
    w.remit(lines, "20260415")


def test_sp4_control_b6_true_allowed(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_b6_true, name="SP4_control_b6_true")
    assert gap_summary(a) == [], gap_summary(a)
    w.close()


def b_b6_missing(w):
    """Variant: no AMT*B6 at all on the copay lines (the parser's allowed is then what? read it)."""
    lines = many(100, 60, "99213", "150.00", "90.00")
    for k in range(3):
        lines.append(claim(300 + k, sv("99213", "150.00", "50.00", None, "1", "CAS*CO*45*60.00~CAS*PR*3*40.00~"), "150.00", "50.00",
                           pr="40.00"))
    w.remit(lines, "20260415")


def test_sp4_variant_no_b6(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_b6_missing, name="SP4_variant_no_b6")
    got = w.conn.execute("SELECT allowed_cents, paid_cents FROM lines WHERE patient_control_number LIKE 'ZZ00T030%'").fetchall()
    print("allowed of the copay lines:", got)
    # observed: no AMT*B6 leaves allowed NULL: the audit's short-pay rule skips the line (and leaves it out of its modes)
    assert got == [(None, 5000)] * 3 and gap_summary(a) == [], (got, gap_summary(a))
    w.close()


# ================================================================================================== SP5: paid since
def b_repriced(w):
    w.remit(many(100, 60, "99213", "150.00", "90.00") + [visit(900, "99213", "150.00", "70.00")], "20260415")
    w.remit([reversal(900, "99213", "150.00", "70.00"), visit(900, "99213", "150.00", "90.00")], "20260520")


def test_sp5_reversed_and_paid_again(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_repriced, name="SP5_repriced")
    assert gap_summary(a) == [(f"{bill(900)}|2026-04-01|99213", 2000, "closed_by_remitwatch")], gap_summary(a)
    u = [i for i in its if i["pcn"] == pcn(900)]
    assert [(i["signal"], i["work_state"], i["status"], i["state_rule"], bool(i["auto_note"])) for i in u] == \
        [("UNDERPAID_VS_OWN_RATE", "done", "resolved", "auto_closed", True)], u
    w.close()


def b_corrected_claim(w):
    """Variant: the payer pays the corrected claim (a new suffix, C002) at $90.00; no reversal of the first answer."""
    w.remit(many(100, 60, "99213", "150.00", "90.00") + [visit(900, "99213", "150.00", "70.00")], "20260415")
    w.remit([visit(900, "99213", "150.00", "90.00", sfx="C002")], "20260520")


def test_sp5_variant_corrected_claim_paid(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_corrected_claim, name="SP5_variant_corrected_claim")
    # observed: no gap. The first answer's item stays in Work now as a possible overpayment (shortfall $0: paid twice), and
    # the audit counts that line listed, short $20.00 (the audit reads no later answer)
    assert gap_summary(a) == [] and [(x["list"], x["cents"]) for x in a["lines"]] == [("listed", 2000)], a["lines"]
    assert [(i["signal"], i["work_state"], i["state_rule"], i["shortfall"]) for i in its if i["pcn"] == pcn(900)] == \
        [("UNDERPAID_VS_OWN_RATE", "work_now", "possible_overpayment", 0)], its
    w.close()


def b_supplemental(w):
    """Variant: a supplemental payment of the $20.00 difference on the same claim (status 1; the line's B6 the full $90.00
    allowed, OA-B13 for what was paid before)."""
    w.remit(many(100, 60, "99213", "150.00", "90.00") + [visit(900, "99213", "150.00", "70.00")], "20260415")
    w.remit([claim(900, sv("99213", "150.00", "20.00", "90.00", "1", "CAS*CO*45*60.00~CAS*OA*B13*70.00~"), "150.00", "20.00")], "20260520")


def test_sp5_variant_supplemental_payment(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_supplemental, name="SP5_variant_supplemental")
    # observed: the supplemental payment closes the item (done, auto_closed); the audit still counts the first answer
    assert gap_summary(a) == [(f"{bill(900)}|2026-04-01|99213", 2000, "closed_by_remitwatch")], gap_summary(a)
    assert [(i["signal"], i["work_state"], i["state_rule"]) for i in its if i["pcn"] == pcn(900)] == \
        [("UNDERPAID_VS_OWN_RATE", "done", "auto_closed")], its
    w.close()


# ================================================================================================== SP6: a thin rate
def b_thin(w):
    w.remit(many(100, 15, "17110", "180.00", "100.00") + [visit(900, "17110", "180.00", "80.00")], "20260415")


def test_sp6_thin_rate(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_thin, name="SP6_thin_16_lines")
    assert gap_summary(a) == [(f"{bill(900)}|2026-04-01|17110", 2000, "no_item")], gap_summary(a)
    assert not no_rate_items(its), its
    w.close()


def b_thick(w):
    """Control: the same odd line among 25 lines at $100.00 (detection's 20-line rule met)."""
    w.remit(many(100, 25, "17110", "180.00", "100.00") + [visit(900, "17110", "180.00", "80.00")], "20260415")


def test_sp6_control_rate_on_26_lines(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_thick, name="SP6_control_26_lines")
    assert [(x["list"], x["cents"]) for x in a["lines"]] == [("listed", 2000)], a["lines"]
    w.close()


# ================================================================================================== SP7: another line of business
def b_lob(w):
    w.remit(many(1, 25, "99214", "223.65", "127.80", cfi="MB"), "20260301", payer="KY MEDICARE", payer_id="15102")
    ma = "TEST MEDICARE ADVANTAGE PPO"
    w.remit(many(100, 120, "99214", "223.65", "120.00", cfi="12") + many(400, 25, "99214", "223.65", "95.00", cfi="16")
            + many(500, 6, "99214", "223.65", "95.00", cfi="12", cls=ma), "20260420")


def test_sp7_ma_plan_filed_as_commercial(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_lob, name="SP7_lob")
    want = sorted([(f"{bill(500 + k)}|2026-04-01|99214", 2500, "no_item") for k in range(6)])
    assert gap_summary(a) == want, gap_summary(a)
    assert not no_rate_items(its), its
    w.close()


# ================================================================================================== SP8: a multiple-procedure share
def b_mppr(w):
    two = (sv("11602", "400.00", "250.00", "250.00", "1", "CAS*CO*45*150.00~")
           + sv("11402", "300.00", "90.00", "90.00", "1", "CAS*CO*45*100.00~CAS*CO*59*110.00~"))
    w.remit(many(100, 60, "11402", "300.00", "200.00") + many(200, 60, "11602", "400.00", "250.00")
            + [claim(950, two, "700.00", "340.00")], "20260415")


def test_sp8_second_procedure_at_45_percent(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_mppr, name="SP8_mppr_45pct")
    assert gap_summary(a) == [(f"{bill(950)}|2026-04-01|11402", 11000, "no_item")], gap_summary(a)
    assert not [i for i in its if i["pcn"] == pcn(950)], its
    w.close()


# ================================================================================================== SP9: short by 3 to 5 percent
def b_band(w):
    w.remit(many(100, 60, "99214", "180.00", "100.00") + [visit(900, "99214", "180.00", "96.00")], "20260415")


def test_sp9_short_by_4_percent(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_band, name="SP9_band_4pct")
    assert gap_summary(a) == [(f"{bill(900)}|2026-04-01|99214", 400, "no_item")], gap_summary(a)
    assert not no_rate_items(its), its
    w.close()


# ================================================================================================== SP10: past the target, inside the last day
def b_late(w):
    w.remit(many(100, 60, "99213", "150.00", "90.00", cfi="16") + [visit(900, "99213", "150.00", "70.00", cfi="16")], "20260410",
            payer="DEVOTED HEALTH", payer_id="DEVTEST")


def test_sp10_rate_item_past_target_not_made(tmp_path, kind):
    w, det, a, its, wiring, past_due = run_world(tmp_path, kind, b_late, today="2026-06-12", name="SP10_late")
    assert gap_summary(a) == [(f"{bill(900)}|2026-04-01|99213", 2000, "no_item")], gap_summary(a)
    assert not no_rate_items(its), its
    w.close()


def test_sp10_control_before_target(tmp_path, kind):
    w, det, a, its, wiring, past_due = run_world(tmp_path, kind, b_late, today="2026-06-05", name="SP10_control_before_target")
    assert [(x["list"], x["cents"]) for x in a["lines"]] == [("listed", 2000)], a["lines"]
    w.close()


def test_sp10_control_after_last_day(tmp_path, kind):
    w, det, a, its, wiring, past_due = run_world(tmp_path, kind, b_late, today="2026-06-16", name="SP10_control_after_last_day")
    print("past_window lines:", [x for x in a["lines"] if x["list"] == "past_window"])
    assert [(x["list"], x["cents"]) for x in a["lines"]] == [("past_window", 2000)], a["lines"]
    assert (past_due.get("items"), past_due.get("open_items")) == (1, 0), past_due
    w.close()


# ================================================================================================== SP11: charge below the rate
def b_charge(w):
    w.remit(many(100, 60, "99213", "150.00", "90.00") + [visit(900, "99213", "80.00", "80.00")], "20260415")


def test_sp11_allowed_equals_charge(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_charge, name="SP11_charge")
    assert gap_summary(a) == [(f"{bill(900)}|2026-04-01|99213", 1000, "no_item")], gap_summary(a)
    assert not no_rate_items(its), its
    w.close()


def b_charge_cap(w):
    """Variant: the charge ($85.00) above the allowed ($80.00) and below the rate ($90.00): short only up to the charge."""
    w.remit(many(100, 60, "99213", "150.00", "90.00") + [visit(900, "99213", "85.00", "80.00")], "20260415")


def test_sp11_variant_short_up_to_the_charge(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_charge_cap, name="SP11_variant_charge_cap")
    # observed: listed; detection sizes it $5.00 (capped at the charge), the audit $10.00
    assert [(x["list"], x["cents"]) for x in a["lines"]] == [("listed", 1000)], a["lines"]
    assert [(i["signal"], i["expected"], i["shortfall"]) for i in its if i["pcn"] == pcn(900)] == [("UNDERPAID_VS_OWN_RATE", 8500, 500)]
    w.close()


# ================================================================================================== SP12: a partial bundling cut
def b_partial_97(w):
    w.remit(many(100, 60, "11102", "150.00", "100.00")
            + [claim(900, sv("11102", "150.00", "70.00", "70.00", "1", "CAS*CO*45*50.00~CAS*CO*97*30.00~"), "150.00", "70.00")],
            "20260415")


def test_sp12_partial_97_cut(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_partial_97, name="SP12_partial_97")
    assert gap_summary(a) == [(f"{bill(900)}|2026-04-01|11102", 3000, "no_item")], gap_summary(a)
    assert not w.conn.execute("SELECT COUNT(*) FROM findings WHERE patient_control_number = ?", (pcn(900),)).fetchone()[0]
    w.close()


# ================================================================================================== SP13: a recoded line (SVC06)
def b_recoded(w):
    line = "SVC*HC:99213*150.00*70.00**1*HC:99214~DTM*472*20260401~CAS*CO*45*80.00~AMT*B6*70.00~"
    w.remit(many(100, 60, "99213", "150.00", "90.00") + [claim(900, line, "150.00", "70.00")], "20260415")


def test_sp13_recoded_line(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_recoded, name="SP13_recoded")
    print("recoded line:", w.conn.execute("SELECT procedure_code, original_procedure_code, allowed_cents, paid_cents FROM lines "
                                          "WHERE patient_control_number = ?", (pcn(900),)).fetchall())
    # observed (the reader's own SP13 scenario): NOT a gap. Detection lists the downcode (DOWNCODE_SVC06, Work now) and the
    # audit's index finds it under the paid code
    assert gap_summary(a) == [] and [(x["list"], x["cents"]) for x in a["lines"]] == [("listed", 2000)], a["lines"]
    assert [(i["signal"], i["work_state"]) for i in its if i["pcn"] == pcn(900)] == [("DOWNCODE_SVC06", "work_now")], its
    w.close()


# ================================================================================================== SP14: loaded after the analysis
def test_sp14_line_loaded_after_the_newest_analysis(tmp_path, kind):
    w = World(tmp_path, "compact" if kind == "image" else kind)
    w.kind = kind
    w.remit(many(100, 60, "99213", "150.00", "90.00"), "20260415")
    w.detect(TODAY)
    w.remit([visit(900, "99213", "150.00", "70.00")], "20260416")       # loaded, never analysed
    w.reopen()
    a = audit(w, TODAY)
    show("SP14_before_analysis", kind, a, items(w.conn, f"patient_control_number = '{pcn(900)}'"))
    assert gap_summary(a) == [(f"{bill(900)}|2026-04-01|99213", 2000, "no_item")], gap_summary(a)
    w.detect(TODAY)
    a2 = audit(w, TODAY)
    show("SP14_after_analysis", kind, a2, items(w.conn, f"patient_control_number = '{pcn(900)}'"))
    assert [(x["list"], x["cents"]) for x in a2["lines"]] == [("listed", 2000)], a2["lines"]
    w.close()
