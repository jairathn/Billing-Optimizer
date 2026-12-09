"""Kept for reading: deeper probes of the short_vs_payer_rate gap mechanisms (SP1, SP3, SP6, SP7, SP9 yardsticks;
SP5's split and EMA variants; SP13's recoded lines that get no item; SP15's window facts). Invented data only.

Run: env -u ANTHROPIC_BASE_URL python3 -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=failed -s <this file>"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import ema_reports as er  # noqa: E402
from remitwatch import selfcheck as sc  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.gapdiag_sp_helpers import (CAN_SERIALIZE, DOC, DR, World, audit, bill, claim, items, many, meta, pcn, show,  # noqa: E402,F401
                                      sv, visit, yard)
from tests.test_scratch_gapdiag_short_payments import (b_b6_paid, b_facility, b_k12, b_lob, b_mppr, b_band, b_plan_split,  # noqa: E402
                                                       b_telehealth, b_thin, gap_summary, no_rate_items, run_world)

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


def _yard_of(w, pcns, today=TODAY):
    got = yard(w, today, pcns)
    for g in got:
        print("YARD", g)
    return got


# ================================================================================ what detection holds each gap line to
def test_yardsticks_of_the_gap_lines(tmp_path):
    """For each world on the file store: the rate detection's usual_rate gives the audit's gap lines (fresh Detector, nothing
    saved), beside the audit's own rate (the group mode)."""
    cases = {
        "SP1_plan_split": (b_plan_split, [pcn(3000), pcn(3100)]),
        "SP1_k12": (b_k12, [pcn(200)]),
        "SP3_facility": (b_facility, [pcn(200)]),
        "SP3_telehealth": (b_telehealth, [pcn(200)]),
        "SP4_b6_paid": (b_b6_paid, [pcn(300)]),
        "SP6_thin": (b_thin, [pcn(900)]),
        "SP7_lob": (b_lob, [pcn(500)]),
        "SP8_mppr": (b_mppr, [pcn(950)]),
        "SP9_band": (b_band, [pcn(900)]),
    }
    res = {}
    for name, (build, pcns) in cases.items():
        d = tmp_path / name
        d.mkdir()
        w = World(d, "file")
        build(w)
        res[name] = _yard_of(w, pcns)
        print("==", name, res[name])
        w.close()
    # SP1: the plan's own rate, the line at it
    for g in res["SP1_plan_split"]:
        assert g["rate"] == g["allowed"] and "plan" in (g["basis"] or "").lower(), g
    # SP3: no rate of the facility's own: r None (sized only)
    for name in ("SP3_facility", "SP3_telehealth"):
        for g in res[name]:
            assert g["r"] is None, (name, g)
    # SP4: allowed read as the charge less CO/OA/PI ($90.00), at the rate
    for g in res["SP4_b6_paid"]:
        assert g["allowed"] == 9000 and g["rate"] == 9000, g
    # SP6: a rate fewer than 20 lines back
    for g in res["SP6_thin"]:
        assert g["r"] and g["backed"] is False, g
    # SP7: the MA plan's own rate
    for g in res["SP7_lob"]:
        assert g["rate"] == g["allowed"] == 9500, g
    # SP9: the payer's rate, 4 percent above
    for g in res["SP9_band"]:
        assert g["rate"] == 10000 and g["allowed"] == 9600, g


# ================================================================================ SP5: the payer split the line (MA15)
def _split_claim(i, charge, paid, lcn="1"):
    line = (f"SVC*HC:99213*{charge}*{paid}**1~DTM*472*20260401~CAS*CO*45*{float(charge) - float(paid):.2f}~REF*6R*{lcn}~"
            f"AMT*B6*{paid}~")
    return (f"CLP*{pcn(i)}*1*{charge}*{paid}*0.00*12*PZS{i:06d}*11~NM1*QC*1*PATIENT*P{i:05d}****MI*M{i:08d}~"
            f"NM1*82*{DR}****XX*{DOC}~MOA***MA15~DTM*232*20260401~{line}")


def b_split(w):
    """One service split by the payer across two claims of one remittance (MA15), sharing the line control number:
    allowed $70.00 and $20.00, $90.00 together (the rate)."""
    w.remit(many(100, 60, "99213", "150.00", "90.00") + [_split_claim(900, "100.00", "70.00"), _split_claim(900, "50.00", "20.00")],
            "20260415")


def test_sp5_variant_ma15_split(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_split, name="SP5_variant_ma15_split")
    print("split lines:", w.conn.execute("SELECT allowed_cents, paid_cents, line_control_number FROM lines WHERE patient_control_number=?",
                                         (pcn(900),)).fetchall())
    # observed: both pieces' items closed (paid_in_full_split); the audit keeps one piece (the first): $20.00
    assert gap_summary(a) == [(f"{bill(900)}|2026-04-01|99213", 2000, "closed_by_remitwatch")], gap_summary(a)
    assert sorted((i["work_state"], i["state_rule"]) for i in its if i["pcn"] == pcn(900)) == [("done", "auto_closed")] * 2, its
    w.close()


def b_split_reversed(w):
    """The same split with the smaller piece first in the remittance."""
    w.remit(many(100, 60, "99213", "150.00", "90.00") + [_split_claim(900, "50.00", "20.00"), _split_claim(900, "100.00", "70.00")],
            "20260415")


def test_sp5_variant_ma15_split_smaller_piece_first(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_split_reversed, name="SP5_variant_ma15_split_smaller_first")
    # observed: the audit keeps the smaller piece ($20.00 allowed, a $50.00 charge) and counts $70.00 short of the $90.00
    # rate, past its charge: the same service counted $20.00 or $70.00 by the order of the remittance's claims
    assert gap_summary(a) == [(f"{bill(900)}|2026-04-01|99213", 7000, "closed_by_remitwatch")], gap_summary(a)
    w.close()


# ================================================================================ SP10: a Kentucky Medicaid plan's band
def b_late_ky_mco(w):
    """WellCare of Kentucky Medicaid: target 60 days from the remittance, the payer's own last day (KRS 205.534) later."""
    w.remit(many(100, 60, "99213", "150.00", "90.00", cfi="MC") + [visit(900, "99213", "150.00", "70.00", cfi="MC")], "20260415",
            payer="WELLCARE OF KENTUCKY", payer_id="WCKTEST")


def test_sp10_variant_ky_medicaid_plan_band(tmp_path, kind):
    w, det, a, its, wiring, past_due = run_world(tmp_path, kind, b_late_ky_mco, today="2026-07-20", name="SP10_variant_wellcare_ky")
    print("past due:", past_due)
    # observed: past the 60-day target (Jun 14), inside the last day (Aug 18): no item (T-N4), counted on the Data tab, a gap
    assert gap_summary(a) == [(f"{bill(900)}|2026-04-01|99213", 2000, "no_item")], gap_summary(a)
    assert not no_rate_items(its) and (past_due.get("open_items"), past_due.get("open_cents")) == (1, 2000), past_due
    w.close()


# ================================================================================ SP2: found, the item would hold the line
def test_sp2_the_owner_item_would_hold_its_lines_if_found(tmp_path):
    from tests.test_scratch_gapdiag_short_payments import b_second_rate
    w = World(tmp_path, "file")
    b_second_rate(w)
    w.detect(TODAY)
    idx = sc._item_index(w.conn)
    ents = idx["service"][(None, "", "99213")]
    print("SP2 entries:", ents, "covered:", sc._covered(ents))
    assert sc._covered(ents) == "listed"
    w.close()


# ================================================================================ SP1: a PA/NP paid 85% of its plan's rate
def b_plan_np(w):
    """The employer plan's NP visits at 85% of the plan's own rate ($68.00 of $80.00): 0.756 of the group mode, outside the
    audit's 0.85 skip."""
    from tests.gapdiag_sp_helpers import NP, NR
    w.remit(many(1, 25, "99214", "223.65", "127.80", cfi="MB") + many(40, 25, "99214", "223.65", "108.63", cfi="MB", npi=NP, prov=NR),
            "20260301", payer="KY MEDICARE", payer_id="15102")
    lines = []
    for k in range(12):
        g = f"NET{k:03d}"
        lines += many(1000 + 20 * k, 10, "99214", "223.65", "120.00", group=g)
        lines += many(2000 + 20 * k, 10, "99213", "156.66", "90.00", group=g)
    lines += many(3000, 12, "99214", "223.65", "108.00", group="BIG001") + many(3100, 12, "99213", "156.66", "80.00", group="BIG001")
    lines += many(3200, 3, "99213", "156.66", "68.00", group="BIG001", npi=NP, prov=NR)
    w.remit(lines, "20260415", payer="UMR", payer_id="UMRTEST")


def test_sp1_variant_np_at_85_percent_of_plan_rate(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_plan_np, name="SP1_variant_np_85_of_plan")
    np_gaps = [(g["key"], g["cents"], g["held_as"]) for g in a["gaps"] if g["key"].startswith("ZZ00T320")]
    print("NP lines:", np_gaps)
    assert np_gaps == [(f"{bill(3200 + k)}|2026-04-01|99213", 2200, "no_item") for k in range(3)], np_gaps
    assert not no_rate_items(its), its
    w.close()


# ================================================================================ SP8: control, a cut deeper than the policy
def b_mppr_deep(w):
    two = (sv("11602", "400.00", "250.00", "250.00", "1", "CAS*CO*45*150.00~")
           + sv("11402", "300.00", "80.00", "80.00", "1", "CAS*CO*45*100.00~CAS*CO*59*120.00~"))
    w.remit(many(100, 60, "11402", "300.00", "200.00") + many(200, 60, "11602", "400.00", "250.00")
            + [claim(950, two, "700.00", "330.00")], "20260415")


def test_sp8_control_cut_to_40_percent_is_listed(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_mppr_deep, name="SP8_control_mppr_40pct")
    assert [(x["list"], x["cents"]) for x in a["lines"]] == [("listed", 12000)], a["lines"]
    assert [(i["signal"], i["work_state"], i["expected"], i["shortfall"]) for i in its if i["pcn"] == pcn(950)] == \
        [("MPPR_EXCESS", "work_now", 10000, 2000)], its
    w.close()


# ================================================================================ the reader's note: a physician at 85 percent
def b_doc_85(w):
    """A physician's visit (the clinician's Medicare visits set the type) allowed 85% of the payer's rate: the audit's 0.85
    skip reads no clinician type."""
    w.remit(many(1, 25, "99214", "223.65", "127.80", cfi="MB"), "20260301", payer="KY MEDICARE", payer_id="15102")
    w.remit(many(100, 60, "99214", "180.00", "100.00") + [visit(900, "99214", "180.00", "85.00")], "20260415")


def test_note_physician_at_85_percent_is_listed_but_never_counted_by_the_audit(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_doc_85, name="NOTE_physician_85pct")
    assert [x for x in a["lines"] if x["key"] == f"{bill(900)}|2026-04-01|99214"] == [], a["lines"]
    assert [(i["signal"], i["work_state"], i["shortfall"]) for i in its if i["pcn"] == pcn(900)] == \
        [("UNDERPAID_VS_OWN_RATE", "work_now", 1500)], its
    w.close()


# ================================================================================ other: a short line with no AMT*B6
def b_b6_missing_short(w):
    """A line truly short ($30.00 paid + $40.00 patient share = $70.00 against the payer's $90.00) carrying no AMT*B6."""
    w.remit(many(100, 60, "99213", "150.00", "90.00")
            + [claim(900, sv("99213", "150.00", "30.00", None, "1", "CAS*CO*45*80.00~CAS*PR*3*40.00~"), "150.00", "30.00",
                     pr="40.00")], "20260415")


def test_other_short_line_with_no_b6(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_b6_missing_short, name="OTHER_short_no_b6")
    got = w.conn.execute("SELECT allowed_cents, paid_cents FROM lines WHERE patient_control_number = ?", (pcn(900),)).fetchall()
    mine = [(i["signal"], i["work_state"], i["state_rule"], i["allowed"], i["expected"], i["shortfall"]) for i in its
            if i["pcn"] == pcn(900)]
    print("stored:", got, "items:", mine, "audit lines:", a["lines"])
    # observed: allowed stays NULL, detection's rate rules need allowed > 0 and the audit's needs allowed > 0: the $20.00 is on
    # no list and outside the audit's count of short lines
    assert got == [(None, 3000)] and mine == [] and a["lines"] == [], (got, mine, a["lines"])
    w.close()


# ================================================================================ SP13: recoded lines with no item
def b_recoded_up(w):
    """The payer recodes 99212 (billed) to 99213 and allows $70.00: more than the billed code's own rate ($60.00), less than
    99213's ($90.00). CODE_CHANGED needs the billed code's rate above the allowed: no item."""
    line = "SVC*HC:99213*150.00*70.00**1*HC:99212~DTM*472*20260401~CAS*CO*45*80.00~AMT*B6*70.00~"
    w.remit(many(100, 60, "99213", "150.00", "90.00") + many(300, 60, "99212", "120.00", "60.00")
            + [claim(900, line, "150.00", "70.00")], "20260415")


def test_sp13_variant_recoded_up_no_item(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_recoded_up, name="SP13_variant_recoded_up")
    assert gap_summary(a) == [(f"{bill(900)}|2026-04-01|99213", 2000, "no_item")], gap_summary(a)
    assert not [i for i in its if i["pcn"] == pcn(900)], its
    w.close()


def b_recoded_b13(w):
    """A recoded line on a reprocessed claim (OA-B13: part paid before): detection skips a re-adjudication's code change."""
    line = "SVC*HC:99213*150.00*70.00**1*HC:99214~DTM*472*20260401~CAS*CO*45*60.00~CAS*OA*B13*20.00~AMT*B6*70.00~"
    w.remit(many(100, 60, "99213", "150.00", "90.00") + [claim(900, line, "150.00", "70.00")], "20260415")


def test_sp13_variant_recoded_on_reprocessed_claim(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_recoded_b13, name="SP13_variant_recoded_b13")
    assert gap_summary(a) == [(f"{bill(900)}|2026-04-01|99213", 2000, "no_item")], gap_summary(a)
    assert not [i for i in its if i["pcn"] == pcn(900)], its
    w.close()


def b_mod_only_in_svc06(w):
    """Billed 11102-52 (reduced service); the payer's SVC01 drops the modifier (SVC06 carries it) and pays $60.00."""
    line = "SVC*HC:11102*150.00*60.00**1*HC:11102:52~DTM*472*20260401~CAS*CO*45*90.00~AMT*B6*60.00~"
    w.remit(many(100, 60, "11102", "150.00", "100.00") + [claim(900, line, "150.00", "60.00")], "20260415")


def test_sp13_variant_modifier_only_in_svc06(tmp_path, kind):
    w, det, a, its, *_ = run_world(tmp_path, kind, b_mod_only_in_svc06, name="SP13_variant_mod_only_in_svc06")
    print("line:", w.conn.execute("SELECT procedure_code, original_procedure_code, modifiers, original_modifiers FROM lines "
                                  "WHERE patient_control_number=?", (pcn(900),)).fetchall())
    # observed: NOT a gap. SVC06 repeating the paid code is no recode for detection, whose pricing modifier is SVC01's: it
    # rates the line as an unmodified one and lists it (as the audit judges it)
    assert gap_summary(a) == [] and [(x["list"], x["cents"]) for x in a["lines"]] == [("listed", 4000)], a["lines"]
    assert [(i["signal"], i["work_state"]) for i in its if i["pcn"] == pcn(900)] == [("UNDERPAID_VS_OWN_RATE", "work_now")], its
    w.close()


# ================================================================================ SP15: window facts the audit does not pass
def b_clinical(w):
    """Anthem, a plan naming Kentucky (Anthem's own member): a visit cut $20.00 as not medically necessary (CO-50) beside
    the contractual adjustment. The item carries CARC 50: the clinical appeal's 180 days (185 the last day); the audit,
    which passes no reason code, dates it by the payment dispute's two years."""
    line = sv("99213", "150.00", "70.00", "70.00", "1", "CAS*CO*45*60.00~CAS*CO*50*20.00~")
    w.remit(many(100, 60, "99213", "150.00", "90.00", cls="KENTUCKY PPO") + [claim(900, line, "150.00", "70.00", cls="KENTUCKY PPO")],
            "20260415")


def test_sp15_item_expired_on_its_reason_codes_window(tmp_path, kind):
    w = World(tmp_path, "compact" if kind == "image" else kind)
    w.kind = kind
    b_clinical(w)
    w.detect("2026-06-15")
    first = items(w.conn, f"patient_control_number = '{pcn(900)}'")
    print("first run:", [(i["signal"], i["work_state"], i["state_rule"], i["deadline"]) for i in first])
    w.detect("2026-11-02")
    w.reopen()
    a = audit(w, "2026-11-02")
    its = items(w.conn, f"patient_control_number = '{pcn(900)}'")
    show("SP15_expired_on_carc_window", kind, a, its)
    print("audit lines:", a["lines"])
    # observed: made in window (deadline Oct 12, the clinical appeal's 180 days), expired by Nov 2 (past the 185-day last day);
    # the audit, with no reason code, dates the line by the two-year dispute (Apr 15, 2028): a gap held as expired
    assert [(i["signal"], i["work_state"], i["deadline"]) for i in first] == [("UNDERPAID_VS_OWN_RATE", "work_now", "2026-10-12")]
    assert [(i["work_state"], i["state_rule"]) for i in its] == [("expired", "expired")], its
    assert [(g["key"], g["cents"], g["held_as"], g["deadline"]) for g in a["gaps"]] == \
        [(f"{bill(900)}|2026-04-01|99213", 2000, "expired", "2028-04-15")], a["gaps"]
    w.close()
