"""
SCRATCH (never committed): the gap mechanisms a reader found for the self-audit's kind denial_in_window (DN1 to DN14),
each rebuilt with invented rows, run through the real detection (Detector.run: the items, their work_state and
state_rule come from the code) and then the weekly self-audit (selfcheck.self_audit, force=True). Each test prints one
OBS line (what detection made, how the audit counted and held the line) and asserts what the run showed.

Invented data only: claim ids ZZ00T....C..., the payers TESTCARE HEALTH and OTHERPLAN SUPPLEMENT, member ids ZZM.......
"""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import actions  # noqa: E402
from remitwatch import ema_reports as er  # noqa: E402
from remitwatch import selfcheck as sc  # noqa: E402
from remitwatch.detect import Detector  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.test_selfcheck import CAN_SERIALIZE, Kind, ema_line, remit  # noqa: E402

T = "2026-11-22"            # the audit's today (tests/test_selfcheck.TODAY)
S = "2026-09-10"            # the date of service of the scenarios
TC = dict(payer="TESTCARE HEALTH", payer_id="TC001")
OP = dict(payer="OTHERPLAN SUPPLEMENT", payer_id="OP001")


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    for k in ("VERCEL", "VERCEL_ENV", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_PAYER_ALIASES", "REMITWATCH_EMA_LEDGER",
              "REMITWATCH_TODAY", "REMITWATCH_MEMORY_BUDGET_MB", "REMITWATCH_MAX_SECONDS", "REMITWATCH_CYCLE_BUDGET_SECONDS",
              "REMITWATCH_STALE_DAYS", "REMITWATCH_AUDIT_WASTED_ITEMS", "REMITWATCH_STATE_DIR", "DROPBOX_APP_KEY",
              "DROPBOX_APP_SECRET", "DROPBOX_REFRESH_TOKEN", "SMTP_HOST", "REPORT_TO", "ALERT_WEBHOOK_URL", "TRIZETTO_SFTP_USER",
              "SRFAX_ACCESS_ID", "CRON_SECRET", "ANTHROPIC_BASE_URL"):
        monkeypatch.delenv(k, raising=False)
    sc._GROUPS.clear()


@pytest.fixture(params=["file", "compact"])
def kind(request, tmp_path):
    k = Kind(request.param, tmp_path)
    yield k
    k.store.close()


@pytest.fixture
def filek(tmp_path):
    k = Kind("file", tmp_path)
    yield k
    k.store.close()


# --------------------------------------------------------------------------------------------------------- the world
def usual(c, code: str, allowed: float, charge: float, n: int = 4, start: int = 900, payer: dict = TC, cfi: str = "CI",
          plan: str | None = None, dos: str = "2026-02-01", paid_on: str = "2026-02-05", mods: str | None = None) -> None:
    """The payer's usual amount for a code: n paid one-unit lines, allowed `allowed` (paid 80%, PR-2 the rest of it,
    CO-45 the charge above it)."""
    paid = round(allowed * 0.8, 2)
    for i in range(n):
        pcn = f"ZZ00T{start + i:04d}C001"
        extra = {"allowed": allowed}
        if mods:
            extra["mods"] = mods
        remit(c, paid_on, pcn, [(code, charge, paid, [("PR", "2", round(allowed - paid, 2)), ("CO", "45", round(charge - allowed, 2))],
                                 dos, extra)], cfi=cfi, **payer)
        if plan:
            c.execute("UPDATE claims SET contract_class=? WHERE patient_control_number=?", (plan, pcn))
    c.commit()


def who(c, pcn: str, member: str, last: str, first: str) -> None:
    c.execute("UPDATE claims SET patient_id=?, patient_last=?, patient_first=?, insured_id=? WHERE patient_control_number=?",
              (member, last, first, member, pcn))
    c.commit()


def claim_adj(c, pcn: str, group: str, reason: str, dollars: float) -> None:
    """A claim-level adjustment (no line named) on the newest claim of this claim id."""
    ck, tk = c.execute("SELECT claim_key, transaction_key FROM claims WHERE patient_control_number=? ORDER BY claim_key DESC",
                       (pcn,)).fetchone()
    c.execute("""INSERT INTO adjustments (transaction_key, claim_key, line_key, level, group_code, reason_code, amount_cents)
                 VALUES (?,?,?,?,?,?,?)""", (tk, ck, None, "claim", group, reason, int(round(dollars * 100))))
    c.commit()


def sent837(c, key: str, pcn: str, day: str, freq: str, lines: list, payer: str = "TESTCARE HEALTH") -> None:
    """An 837 the practice sent: lines are (code, charge dollars, units, date of service)."""
    from remitwatch import x12_837
    x12_837.ensure_schema(c)
    c.execute("""INSERT INTO claims_837 (claim_837_key, bht_created, patient_control_number, total_charge_cents, frequency_code,
                 payer_name, service_date, filing_indicator) VALUES (?,?,?,?,?,?,?,?)""",
              (key, day + "T10:00:00", pcn, int(sum(x[1] for x in lines) * 100), freq, payer, lines[0][3], "CI"))
    for j, (code, charge, units, dos) in enumerate(lines):
        c.execute("""INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code,
                     charge_cents, units, service_date) VALUES (?,?,?,?,?,?,?,?)""",
                  (f"{key}L{j}", key, pcn, j + 1, code, int(charge * 100), units, dos))
    c.commit()


def detect(k: Kind, today: str = T, rid: str = "d1") -> Detector:
    det = Detector(k.store, rid, today=today)
    det.run()
    return det


def audit(c, today: str = T) -> dict:
    return sc.self_audit(c, today=today, force=True, why="measure")


ITEM_COLS = ("finding_id", "patient_control_number", "procedure_code", "signal", "work_state", "state_rule", "status",
             "auto", "stale", "appeal_deadline", "payment_date", "shortfall_cents", "payer_group")


def items(c, prefix: str = "") -> list[dict]:
    rows = c.execute(f"""SELECT finding_id, patient_control_number, procedure_code, signal, work_state, state_rule, status,
                                auto_note IS NOT NULL, COALESCE(stale, 0), appeal_deadline, payment_date, shortfall_cents,
                                payer_group FROM findings WHERE COALESCE(patient_control_number, '') LIKE ? ORDER BY finding_id""",
                     (prefix + "%",)).fetchall()
    return [dict(zip(ITEM_COLS, tuple(r))) for r in rows]


def lines(c, summary: dict, prefix: str = "", category: str | None = "denial_in_window") -> list[dict]:
    """The audit's stored lines of these bills (every list: gap, listed, held, past_window), a gap with its held_as."""
    idx = sc._item_index(c)
    out = []
    for lst, key, fid, cat, reason, cents, deadline in c.execute(
            """SELECT list, key, finding_id, category, reason, cents, deadline FROM selfcheck_audit_items
               WHERE audit_id=? AND key LIKE ? ORDER BY list, key""", (summary["audit_id"], prefix + "%")).fetchall():
        if category and cat != category:
            continue
        d = {"list": lst, "key": key, "fid": fid, "category": cat, "reason": reason, "cents": cents, "deadline": deadline}
        if lst == "gap":
            d["held_as"] = sc._held_as(sc._line_entries(idx, {"key": key, "category": cat}))[0]
        out.append(d)
    return out


def obs(name: str, k: Kind, c, summary: dict, prefix: str, extra: dict | None = None) -> dict:
    got = {"test": name, "store": k.kind, "items": [{x: i[x] for x in ("procedure_code", "signal", "work_state", "state_rule",
                                                                          "status", "auto", "stale", "appeal_deadline", "payment_date",
                                                                          "patient_control_number")} for i in items(c, prefix)],
           "audit": lines(c, summary, prefix, category=None), "gaps_by_holding": summary.get("gaps_by_holding"),
           "coverage": {x: summary["coverage"][x] for x in ("lines", "listed", "held_by_reason", "missed", "missed_cents", "missed_by")}}
    if extra:
        got.update(extra)
    print("OBS " + json.dumps(got, default=str, sort_keys=True))
    return got


def one(c, summary: dict, prefix: str, category: str = "denial_in_window") -> dict:
    got = [x for x in lines(c, summary, prefix, category) if x["list"] in ("gap", "listed", "held", "past_window")]
    assert len(got) == 1, got
    return got[0]


# =========================================================================================== DN1: a copy of a service
# the payer had already answered onto the patient's share
def test_dn1a_copy_of_a_service_the_deductible_took_whole(kind):
    c = kind.conn
    usual(c, "99213", 90, 150)
    remit(c, "2026-09-25", "ZZ00T0101C001", [("99213", 150, 0, [("PR", "1", 90), ("CO", "45", 60)], S, {"allowed": 90})], **TC)
    remit(c, "2026-10-01", "ZZ00T0101C002", [("99213", 150, 0, [("CO", "18", 150)], S)], **TC)
    detect(kind)
    a = audit(c)
    o = obs("dn1a", kind, c, a, "ZZ00T0101")
    it = [i for i in items(c, "ZZ00T0101")]
    assert [(i["signal"], i["work_state"], i["state_rule"]) for i in it] == [("DENIED_DUPLICATE_UNPAID", "done", "applied_to_patient_share")]
    g = one(c, a, "ZZ00T0101")
    assert (g["list"], g["reason"], g["cents"], g.get("held_as")) == ("gap", "18", 9000, "done"), o


def test_dn1b_copy_of_a_service_paid_under_half_the_rest_on_the_deductible(kind):
    c = kind.conn
    usual(c, "99213", 90, 150)
    remit(c, "2026-09-25", "ZZ00T0102C001", [("99213", 150, 30, [("PR", "1", 60), ("CO", "45", 60)], S, {"allowed": 90})], **TC)
    remit(c, "2026-10-01", "ZZ00T0102C002", [("99213", 150, 0, [("CO", "18", 150)], S)], **TC)
    detect(kind)
    a = audit(c)
    o = obs("dn1b", kind, c, a, "ZZ00T0102")
    assert items(c, "ZZ00T0102") == []
    g = one(c, a, "ZZ00T0102")
    assert (g["list"], g["reason"], g["cents"], g.get("held_as")) == ("gap", "18", 6000, "no_item"), o


def test_dn1c_status4_duplicate_of_a_service_the_deductible_took_whole(kind):
    c = kind.conn
    usual(c, "11102", 100, 180)
    remit(c, "2026-09-25", "ZZ00T0108C001", [("11102", 180, 0, [("PR", "1", 100), ("CO", "45", 80)], S, {"allowed": 100})], **TC)
    remit(c, "2026-10-01", "ZZ00T0108C002", [("11102", 180, 0, [("CO", "18", 180)], S)], status="4", **TC)
    detect(kind)
    a = audit(c)
    o = obs("dn1c", kind, c, a, "ZZ00T0108")
    assert items(c, "ZZ00T0108") == []
    g = one(c, a, "ZZ00T0108")
    assert (g["list"], g["reason"], g["cents"], g.get("held_as")) == ("gap", "18", 10000, "no_item"), o


def test_dn1d_the_copy_answered_on_the_same_day_as_the_original(filek):
    """Refutation try: the audit's moved counts PR only on answers dated after the denial; a copy denied the same day."""
    c = filek.conn
    usual(c, "99213", 90, 150)
    remit(c, "2026-09-25", "ZZ00T0109C001", [("99213", 150, 0, [("PR", "1", 90), ("CO", "45", 60)], S, {"allowed": 90})], **TC)
    remit(c, "2026-09-25", "ZZ00T0109C002", [("99213", 150, 0, [("OA", "18", 150)], S)], **TC)
    detect(filek)
    a = audit(c)
    obs("dn1d", filek, c, a, "ZZ00T0109")
    g = one(c, a, "ZZ00T0109")
    assert (g["list"], g["cents"]) == ("gap", 9000)


def test_dn1e_ema_shows_the_claim_resolved_paid(filek):
    """Caveat: with EMA's line of the service at status Resolved/Paid, the audit leaves the copy out (the real data carry
    EMA's lines; the mechanism lives only where EMA's claim status is not paid)."""
    c = filek.conn
    usual(c, "99213", 90, 150)
    remit(c, "2026-09-25", "ZZ00T0110C001", [("99213", 150, 0, [("PR", "1", 90), ("CO", "45", 60)], S, {"allowed": 90})], **TC)
    remit(c, "2026-10-01", "ZZ00T0110C002", [("99213", 150, 0, [("CO", "18", 150)], S)], **TC)
    ema_line(c, 110, svc=S, cpt="99213", bill="ZZ00T0110", charges=15000, ins_charges=15000, ins_paid=0, contractual=6000,
             balance=9000, status_class="paid", status="Resolved/Paid")
    detect(filek)
    a = audit(c)
    obs("dn1e", filek, c, a, "ZZ00T0110")
    assert [x for x in lines(c, a, "ZZ00T0110") if x["list"] == "gap"] == []


# =========================================================================================== DN2: a later answer settled
# the denial, split between the payer's payment and the patient's share (or paid at a lower rate)
def test_dn2a_later_answer_paid_part_and_put_the_rest_on_the_deductible(kind):
    c = kind.conn
    usual(c, "99213", 90, 150)
    remit(c, "2026-09-25", "ZZ00T0103C001", [("99213", 150, 0, [("CO", "16", 150)], S)], **TC)
    remit(c, "2026-10-20", "ZZ00T0103C002", [("99213", 150, 35, [("PR", "1", 55), ("CO", "45", 60)], S, {"allowed": 90})], **TC)
    detect(kind)
    a = audit(c)
    o = obs("dn2a", kind, c, a, "ZZ00T0103")
    it = items(c, "ZZ00T0103")
    assert [(i["patient_control_number"][9:], i["signal"], i["work_state"], i["state_rule"], i["status"], i["auto"]) for i in it] == \
        [("C001", "DENIED_MISSING_INFO", "done", "auto_closed", "resolved", 1)], o
    g = one(c, a, "ZZ00T0103")
    assert (g["list"], g["reason"], g["cents"], g.get("held_as")) == ("gap", "16", 5500, "closed_by_remitwatch"), o


def test_dn2b_later_token_payment_with_the_rest_contractual(kind):
    """The subset the reader says the audit is right on: the later money is a token ($3.50 allowed and paid, CO-45 the
    rest). Does detection close the denial on it, and does any short-payment item hold the line?"""
    c = kind.conn
    usual(c, "99213", 90, 150)
    remit(c, "2026-09-25", "ZZ00T0111C001", [("99213", 150, 0, [("CO", "16", 150)], S)], **TC)
    remit(c, "2026-10-20", "ZZ00T0111C002", [("99213", 150, 3.50, [("CO", "45", 146.50)], S, {"allowed": 3.50})], **TC)
    detect(kind)
    a = audit(c)
    obs("dn2b", kind, c, a, "ZZ00T0111", {"all_lines": lines(c, a, "ZZ00T0111", category=None)})


@pytest.mark.parametrize("plan", ["MEDICAID HMO", "PLAN-H"])
def test_dn2c_later_payment_at_a_lower_plans_own_rate_inside_the_group(filek, plan):
    """The reader's variant (not run by the reader): a lower-paying product inside the payer group pays the service in full
    at its own rate. TESTCARE HEALTH filed CI: 30 lines at $90 with no contract class, 12 at $40 under the contract class
    `plan`. 'MEDICAID HMO' moves the insurer map's rate base to 'Testcare Health Medicaid' (detection's rate for the
    paying line), while the audit's group stays 'Testcare Health' (by name and CLP06); 'PLAN-H' moves nothing."""
    c = filek.conn
    usual(c, "99213", 90, 150, n=30, start=800)
    usual(c, "99213", 40, 150, n=12, start=850, plan=plan)
    remit(c, "2026-09-25", "ZZ00T0112C001", [("99213", 150, 0, [("CO", "16", 150)], S)], **TC)
    remit(c, "2026-10-20", "ZZ00T0112C002", [("99213", 150, 32, [("PR", "2", 8), ("CO", "45", 110)], S, {"allowed": 40})], **TC)
    c.execute("UPDATE claims SET contract_class=? WHERE patient_control_number LIKE 'ZZ00T0112%'", (plan,))
    c.commit()
    detect(filek)
    a = audit(c)
    obs(f"dn2c plan={plan}", filek, c, a, "ZZ00T0112", {"usual": sc._usual_rates(c).get(("Testcare Health", "99213")),
                                                       "all_lines": lines(c, a, "ZZ00T0112", category=None)})


def test_dn2a24_the_split_answer_with_an_established_rate(filek):
    """dn2a with 24 lines of the payer's $90: the later answer allowed the full rate, so no short-payment item can hold it."""
    c = filek.conn
    usual(c, "99213", 90, 150, n=24, start=800)
    remit(c, "2026-09-25", "ZZ00T0103C001", [("99213", 150, 0, [("CO", "16", 150)], S)], **TC)
    remit(c, "2026-10-20", "ZZ00T0103C002", [("99213", 150, 35, [("PR", "1", 55), ("CO", "45", 60)], S, {"allowed": 90})], **TC)
    detect(filek)
    a = audit(c)
    o = obs("dn2a24", filek, c, a, "ZZ00T0103", {"all_lines": lines(c, a, "ZZ00T0103", category=None)})
    g = one(c, a, "ZZ00T0103")
    assert (g["list"], g["cents"], g.get("held_as")) == ("gap", 5500, "closed_by_remitwatch"), o


def test_dn2d_later_payment_by_the_medicaid_product_of_the_same_company(filek):
    """The reader's Medicaid variant: the same company's Medicaid product (CLP06 MC) pays $40 in full. Its group is its own
    ('Testcare Health Medicaid'), so the audit's usual is the denying group's ($90)."""
    c = filek.conn
    usual(c, "99213", 90, 150)
    remit(c, "2026-09-25", "ZZ00T0113C001", [("99213", 150, 0, [("CO", "16", 150)], S)], **TC)
    remit(c, "2026-10-20", "ZZ00T0113C002", [("99213", 150, 40, [("CO", "45", 110)], S, {"allowed": 40})], cfi="MC", **TC)
    detect(filek)
    a = audit(c)
    obs("dn2d", filek, c, a, "ZZ00T0113", {"all_lines": lines(c, a, "ZZ00T0113", category=None)})


# =========================================================================================== DN3: a whole claim denied
# again after a resend: the first submission's item carries it and expires by its own date
def _dn3(k: Kind, payer: dict = TC, cfi: str = "CI", n: int = 303) -> None:
    c = k.conn
    usual(c, "11102", 100, 180, payer=payer, cfi=cfi)
    remit(c, "2026-02-20", f"ZZ00T{n:04d}C001", [("11102", 180, 0, [("CO", "16", 180)], "2026-02-02")], status="4", cfi=cfi, **payer)


def test_dn3a_whole_claim_denied_again_after_a_resend_two_runs(kind):
    _dn3(kind)
    c = kind.conn
    detect(kind, today="2026-03-01", rid="d1")
    first = items(c, "ZZ00T0303")
    remit(c, "2026-10-15", "ZZ00T0303C002", [("11102", 180, 0, [("CO", "16", 180)], "2026-02-02")], status="4", **TC)
    detect(kind, today=T, rid="d2")
    a = audit(c)
    o = obs("dn3a", kind, c, a, "ZZ00T0303", {"run1_items": [(i["patient_control_number"], i["signal"], i["work_state"],
                                                              i["appeal_deadline"]) for i in first]})
    it = items(c, "ZZ00T0303")
    assert [(i["patient_control_number"][9:], i["signal"], i["work_state"]) for i in it] == [("C001", "CLAIM_DENIED_UNPAID", "expired")], o
    g = one(c, a, "ZZ00T0303")
    assert (g["list"], g["reason"], g["cents"], g.get("held_as"), g["deadline"]) == ("gap", "16", 10000, "expired", "2027-04-13"), o


def test_dn3b_the_same_two_denials_read_in_one_run(filek):
    """Refutation try: both denials on file at the first run. The carrier is the newest submission."""
    _dn3(filek)
    c = filek.conn
    remit(c, "2026-10-15", "ZZ00T0303C002", [("11102", 180, 0, [("CO", "16", 180)], "2026-02-02")], status="4", **TC)
    detect(filek, today=T)
    a = audit(c)
    obs("dn3b", filek, c, a, "ZZ00T0303")


def test_dn3c_the_carrier_worked_before_the_repeat(filek):
    """The reader: a worked carrier is spared (the repeat after the person's change is listed on its own)."""
    _dn3(filek)
    c = filek.conn
    detect(filek, today="2026-03-01", rid="d1")
    fid = items(c, "ZZ00T0303")[0]["finding_id"]
    actions.apply_status(c, fid, "appealed", notes="Corrected claim sent", actor="biller@example.test", at="2026-03-02T15:00:00+00:00")
    c.commit()
    remit(c, "2026-10-15", "ZZ00T0303C002", [("11102", 180, 0, [("CO", "16", 180)], "2026-02-02")], status="4", **TC)
    detect(filek, today=T, rid="d2")
    a = audit(c)
    obs("dn3c", filek, c, a, "ZZ00T0303")


def test_dn3d_a_payer_whose_window_runs_from_the_initial_decision(filek):
    """The reader: for a payer whose rule counts from the initial decision (Aetna's words) the expiry is right and the
    audit, dating from the newest denial, overcounts."""
    AE = dict(payer="AETNA LIFE INSURANCE", payer_id="AE001")
    _dn3(filek, payer=AE, n=304)
    c = filek.conn
    detect(filek, today="2026-03-01", rid="d1")
    remit(c, "2026-10-15", "ZZ00T0304C002", [("11102", 180, 0, [("CO", "16", 180)], "2026-02-02")], status="4", **AE)
    detect(filek, today=T, rid="d2")
    a = audit(c)
    obs("dn3d", filek, c, a, "ZZ00T0304")


def test_dn3e_initial_decision_payer_both_denials_in_one_run(filek):
    """Control for dn3d: with the newest submission as the carrier, does an initial-decision payer's window still date
    the item from the first denial (states.first_denial)?"""
    AE = dict(payer="AETNA LIFE INSURANCE", payer_id="AE001")
    _dn3(filek, payer=AE, n=305)
    c = filek.conn
    remit(c, "2026-10-15", "ZZ00T0305C002", [("11102", 180, 0, [("CO", "16", 180)], "2026-02-02")], status="4", **AE)
    detect(filek, today=T)
    a = audit(c)
    obs("dn3e", filek, c, a, "ZZ00T0305")


def test_dn2e_control_a_token_payment_with_no_denial_before_it(filek):
    """Control for dn2b: the same $3.50 answer with no denial before it. Does any rule list it as short?"""
    c = filek.conn
    usual(c, "99213", 90, 150)
    remit(c, "2026-10-20", "ZZ00T0114C002", [("99213", 150, 3.50, [("CO", "45", 146.50)], S, {"allowed": 3.50})], **TC)
    detect(filek)
    a = audit(c)
    obs("dn2e", filek, c, a, "ZZ00T0114", {"all_lines": lines(c, a, "ZZ00T0114", category=None)})


def test_dn2f_control_the_lower_payment_with_no_lower_plan_on_file(filek):
    """Control for dn2c: the same $40 allowed payment when only the $90 plan's lines are on file."""
    c = filek.conn
    usual(c, "99213", 90, 150, n=6, start=900, plan="PLAN-P")
    remit(c, "2026-09-25", "ZZ00T0115C001", [("99213", 150, 0, [("CO", "16", 150)], S)], **TC)
    remit(c, "2026-10-20", "ZZ00T0115C002", [("99213", 150, 32, [("PR", "2", 8), ("CO", "45", 110)], S, {"allowed": 40})], **TC)
    c.execute("UPDATE claims SET contract_class='PLAN-H' WHERE patient_control_number LIKE 'ZZ00T0115%'")
    c.commit()
    detect(filek)
    a = audit(c)
    obs("dn2f", filek, c, a, "ZZ00T0115", {"all_lines": lines(c, a, "ZZ00T0115", category=None)})


@pytest.mark.parametrize("n_usual", [4, 24])
@pytest.mark.parametrize("denied_first", [True, False])
@pytest.mark.parametrize("allowed", [40.0, 9.0, 3.5])
def test_dn2g_short_later_payment_with_and_without_a_denial_before_it(filek, denied_first, allowed, n_usual):
    """Does detection list a short payment (below the payer's $90) on the same bill, and does a denial before it change
    that? No plans (contract classes) on file. With 4 or 24 lines of the payer's usual $90."""
    c = filek.conn
    usual(c, "99213", 90, 150, n=n_usual, start=800)
    if denied_first:
        remit(c, "2026-09-25", "ZZ00T0116C001", [("99213", 150, 0, [("CO", "16", 150)], S)], **TC)
    paid = round(allowed * 0.8, 2)
    remit(c, "2026-10-20", "ZZ00T0116C002", [("99213", 150, paid, [("PR", "2", round(allowed - paid, 2)), ("CO", "45", 150 - allowed)], S,
                                              {"allowed": allowed})], **TC)
    detect(filek)
    a = audit(c)
    obs(f"dn2g denied_first={denied_first} allowed={allowed}", filek, c, a, "ZZ00T0116",
        {"all_lines": lines(c, a, "ZZ00T0116", category=None)})


@pytest.mark.parametrize("n_usual", [5, 6, 8, 10, 12, 15, 20])
def test_dn2h_how_much_history_detection_needs_to_call_the_later_payment_short(filek, n_usual):
    """dn2g's threshold: the fewest one-unit lines of the payer's $90 at which a later $40 payment of a denied service gets
    an UNDERPAID item (which then holds the denial's line)."""
    c = filek.conn
    usual(c, "99213", 90, 150, n=n_usual, start=800)
    remit(c, "2026-09-25", "ZZ00T0116C001", [("99213", 150, 0, [("CO", "16", 150)], S)], **TC)
    remit(c, "2026-10-20", "ZZ00T0116C002", [("99213", 150, 32, [("PR", "2", 8), ("CO", "45", 110)], S, {"allowed": 40})], **TC)
    detect(filek)
    a = audit(c)
    it = items(c, "ZZ00T0116")
    print("THRESH", n_usual, [(i["patient_control_number"][9:], i["signal"], i["work_state"]) for i in it],
          [(x["list"], x["category"], x["cents"], x.get("held_as")) for x in lines(c, a, "ZZ00T0116", category=None)])


# =========================================================================================== DN4: paid on another bill
# of the same patient
def _patients(c, n: int = 24, start: int = 700) -> None:
    """99213 paid once per patient and date: n invented patients, one paid 99213 each (detect.once_codes needs 20)."""
    for i in range(n):
        pcn = f"ZZ00T{start + i:04d}C001"
        remit(c, "2026-02-05", pcn, [("99213", 150, 72, [("PR", "2", 18), ("CO", "45", 60)], "2026-02-01", {"allowed": 90})], **TC)
        who(c, pcn, f"ZZM00007{i:02d}", f"TESTPERSON{chr(65 + i)}", "BETA")


def _dn4(c, paid: float = 72, pr: float = 18) -> None:
    remit(c, "2026-09-25", "ZZ00T0301C001", [("99213", 150, 0, [("CO", "16", 150)], S)], **TC)
    allowed = round(paid + pr, 2)
    remit(c, "2026-10-20", "ZZ00T0302C001", [("99213", 150, paid, [("PR", "2", pr), ("CO", "45", round(150 - allowed, 2))], S,
                                              {"allowed": allowed})], **TC)
    who(c, "ZZ00T0301C001", "ZZM0000301", "TESTPERSON", "ALPHA")
    who(c, "ZZ00T0302C001", "ZZM0000301", "TESTPERSON", "ALPHA")


def test_dn4a_denial_paid_on_another_bill_of_the_same_patient(kind):
    c = kind.conn
    _patients(c)
    _dn4(c)
    detect(kind)
    a = audit(c)
    o = obs("dn4a", kind, c, a, "ZZ00T030")
    it = items(c, "ZZ00T0301")
    assert [(i["signal"], i["work_state"], i["state_rule"], i["status"], i["auto"]) for i in it] == \
        [("DENIED_MISSING_INFO", "done", "auto_closed", "resolved", 1)], o
    g = one(c, a, "ZZ00T0301")
    assert (g["list"], g["reason"], g["cents"], g.get("held_as")) == ("gap", "16", 9000, "closed_by_remitwatch"), o


def test_dn4b_without_a_once_per_patient_date_population(filek):
    """Refutation try: the same two bills, with 99213 not known as paid once per patient and date (4 usual lines only)."""
    c = filek.conn
    usual(c, "99213", 90, 150)
    _dn4(c)
    detect(filek)
    a = audit(c)
    obs("dn4b", filek, c, a, "ZZ00T030")


def test_dn4c_the_other_bills_payment_is_a_token(filek):
    """The subset the reader says the audit is right on: the other bill paid $9 (allowed $9). Does resolve_elsewhere close
    the denial with no rate check?"""
    c = filek.conn
    _patients(c)
    _dn4(c, paid=9, pr=0)
    detect(filek)
    a = audit(c)
    obs("dn4c", filek, c, a, "ZZ00T030", {"all_lines": lines(c, a, "ZZ00T030", category=None)})


@pytest.mark.parametrize("ema_bill", ["ZZ00T0123", "ZZ00T0124"])
def test_dn4d_emas_posting_of_the_payment(filek, ema_bill):
    """Refutation try for DN4's EMA part: EMA's line holds the payer's $72 for the denied service, on the denied bill's own
    EMA claim, or on another EMA claim (another bill) of the patient."""
    c = filek.conn
    usual(c, "99213", 90, 150)
    remit(c, "2026-09-25", "ZZ00T0123C001", [("99213", 150, 0, [("CO", "16", 150)], S)], **TC)
    ema_line(c, 123, svc=S, cpt="99213", bill=ema_bill, claim_id=ema_bill + "C001", primary_payer="TESTCARE HEALTH",
             charges=15000, ins_charges=15000, ins_paid=7200, contractual=6000, balance=1800, status_class="pending",
             first_charge_posted="2026-09-12", as_of="2026-11-20")
    detect(filek)
    a = audit(c)
    obs(f"dn4d ema_bill={ema_bill}", filek, c, a, "ZZ00T012")


# =========================================================================================== DN5: billed again under
# another code or date, or answered as part of a paid global
def test_dn5a_whole_claim_denial_of_99214_then_billed_again_as_99213(kind):
    c = kind.conn
    usual(c, "99214", 120, 220, start=900)
    usual(c, "99213", 90, 150, start=910)
    remit(c, "2026-09-25", "ZZ00T0204C001", [("99214", 220, 0, [("CO", "16", 220)], S)], status="4", **TC)
    remit(c, "2026-10-20", "ZZ00T0204C002", [("99213", 150, 72, [("PR", "2", 18), ("CO", "45", 60)], S, {"allowed": 90})], **TC)
    detect(kind)
    a = audit(c)
    o = obs("dn5a", kind, c, a, "ZZ00T0204")
    assert items(c, "ZZ00T0204") == [], o
    g = one(c, a, "ZZ00T0204")
    assert (g["list"], g["key"].split("|")[2], g["cents"], g.get("held_as")) == ("gap", "99214", 12000, "no_item"), o


def test_dn5b_line_denial_of_99214_then_billed_again_as_99213(filek):
    """Refutation try: the same with the first answer a line denial (status 1), not a whole claim."""
    c = filek.conn
    usual(c, "99214", 120, 220, start=900)
    usual(c, "99213", 90, 150, start=910)
    remit(c, "2026-09-25", "ZZ00T0207C001", [("99214", 220, 0, [("CO", "16", 220)], S)], **TC)
    remit(c, "2026-10-20", "ZZ00T0207C002", [("99213", 150, 72, [("PR", "2", 18), ("CO", "45", 60)], S, {"allowed": 90})], **TC)
    detect(filek)
    a = audit(c)
    obs("dn5b", filek, c, a, "ZZ00T0207")


def test_dn5c_line_denial_then_an_837_recodes_it_no_answer_yet(filek):
    """The reader's test: 'a recode with no answer yet is held by the chase, not a gap'. A line denial of 99214, then an
    837 of the bill sends 99213 for the date (no answer yet)."""
    c = filek.conn
    usual(c, "99214", 120, 220, start=900)
    usual(c, "99213", 90, 150, start=910)
    sent837(c, "K0208A", "ZZ00T0208C001", "2026-09-12", "1", [("99214", 220, 1, S)])
    remit(c, "2026-09-25", "ZZ00T0208C001", [("99214", 220, 0, [("CO", "16", 220)], S)], **TC)
    sent837(c, "K0208B", "ZZ00T0208C002", "2026-10-05", "7", [("99213", 150, 1, S)])
    detect(filek)
    a = audit(c)
    obs("dn5c", filek, c, a, "ZZ00T0208")


def test_dn5e_line_denial_then_an_837_recodes_it_and_the_payer_pays(kind):
    """settled.recoded_on_837: a line denial of 99214, then a corrected 837 of the bill sends 99213 for the date, which the
    payer pays: done recoded."""
    c = kind.conn
    usual(c, "99214", 120, 220, start=900)
    usual(c, "99213", 90, 150, start=910)
    sent837(c, "K0213A", "ZZ00T0213C001", "2026-09-12", "1", [("99214", 220, 1, S)])
    remit(c, "2026-09-25", "ZZ00T0213C001", [("99214", 220, 0, [("CO", "16", 220)], S)], **TC)
    sent837(c, "K0213B", "ZZ00T0213C002", "2026-10-05", "7", [("99213", 150, 1, S)])
    remit(c, "2026-10-20", "ZZ00T0213C002", [("99213", 150, 72, [("PR", "2", 18), ("CO", "45", 60)], S, {"allowed": 90})], **TC)
    detect(kind)
    a = audit(c)
    obs("dn5e", kind, c, a, "ZZ00T0213")


def test_dn5d_whole_claim_denial_then_billed_again_under_another_date(filek):
    c = filek.conn
    usual(c, "11102", 100, 180)
    remit(c, "2026-09-25", "ZZ00T0209C001", [("11102", 180, 0, [("CO", "16", 180)], S)], status="4", **TC)
    remit(c, "2026-10-20", "ZZ00T0209C002", [("11102", 180, 80, [("PR", "2", 20), ("CO", "45", 80)], "2026-09-11", {"allowed": 100})], **TC)
    detect(filek)
    a = audit(c)
    obs("dn5d", filek, c, a, "ZZ00T0209")


# =========================================================================================== DN6: G2211
def _g2211_history(c, paid_n: int, zero_n: int = 0, zero_carc: str = "97", start: int = 600, day: str = "2026-06-01") -> None:
    """The payer's 2026 G2211 answers on other bills: each a paid 99213 and a G2211, paid_n of them paid ($16 allowed),
    zero_n denied with zero_carc."""
    for i in range(paid_n + zero_n):
        g = (("G2211", 20, 12.8, [("PR", "2", 3.2), ("CO", "45", 4)], day, {"allowed": 16}) if i < paid_n
             else ("G2211", 20, 0, [("CO", zero_carc, 20)], day))
        remit(c, "2026-06-20", f"ZZ00T{start + i:04d}C001",
              [("99213", 150, 72, [("PR", "2", 18), ("CO", "45", 60)], day, {"allowed": 90}), g], **TC)


def _g2211_claim(c, pcn: str, carc: str, mod25: bool, procedure: bool = True) -> None:
    lines_ = [("99213", 150, 72, [("PR", "2", 18), ("CO", "45", 60)], S, {"allowed": 90, **({"mods": "[\"25\"]"} if mod25 else {})}),
              ("G2211", 20, 0, [("CO", carc, 20)], S)]
    if procedure:
        lines_.append(("11102", 180, 80, [("PR", "2", 20), ("CO", "45", 80)], S, {"allowed": 100}))
    remit(c, "2026-09-25", pcn, lines_, **TC)


def test_dn6a_readers_scenario_g2211_co97_beside_a_25_visit(kind):
    c = kind.conn
    usual(c, "99213", 90, 150, start=900)
    usual(c, "G2211", 16, 20, start=910)
    usual(c, "11102", 100, 180, start=920)
    _g2211_claim(c, "ZZ00T0106C001", "97", mod25=True)
    detect(kind)
    a = audit(c)
    o = obs("dn6a", kind, c, a, "ZZ00T0106", {"g2211_questions": [tuple(r) for r in c.execute(
        "SELECT signal, payer_group, work_state FROM findings WHERE signal='G2211_DENIED'")]})
    assert items(c, "ZZ00T0106") == []
    g = one(c, a, "ZZ00T0106")
    assert (g["list"], g["key"].split("|")[2], g["reason"], g["cents"], g.get("held_as")) == ("gap", "G2211", "97", 1600, "no_item"), o


@pytest.mark.parametrize("carc,mod25,procedure", [("16", True, True), ("16", False, False), ("97", False, False), ("97", True, True)])
def test_dn6b_g2211_at_a_payer_that_pays_g2211(filek, carc, mod25, procedure):
    """The payer paid G2211 on 12 of 12 answers in 2026 (so its G2211 is no payer policy). A G2211 denied with carc, beside
    a 99213 with or without modifier 25 (and a same-day 11102 when procedure)."""
    c = filek.conn
    _g2211_history(c, paid_n=12)
    usual(c, "11102", 100, 180, start=920)
    _g2211_claim(c, "ZZ00T0117C001", carc, mod25=mod25, procedure=procedure)
    detect(filek)
    a = audit(c)
    obs(f"dn6b carc={carc} mod25={mod25} procedure={procedure}", filek, c, a, "ZZ00T0117", {"g2211_questions": [tuple(r) for r in c.execute(
        "SELECT signal, payer_group, work_state, shortfall_cents FROM findings WHERE signal='G2211_DENIED'")]})


def test_dn6c_g2211_under_the_payers_g2211_policy(filek):
    """The payer paid G2211 on 10 and denied it (CO-97) on 16 of its 26 answers in 2026: detection raises the owner's
    question G2211_DENIED (25 or more answers, half or more denied). The audit's own policy rule (5% of 20) does not drop
    a code paid on 38% of its lines. The scenario's own denial is one more."""
    c = filek.conn
    _g2211_history(c, paid_n=10, zero_n=16, start=600, day="2026-08-03")
    _g2211_claim(c, "ZZ00T0118C001", "97", mod25=False, procedure=False)
    detect(filek)
    a = audit(c)
    g2 = [x for x in lines(c, a, "ZZ00T0", category="denial_in_window") if x["key"].endswith("|G2211")]
    obs("dn6c", filek, c, a, "ZZ00T0118", {"g2211_questions": [tuple(r) for r in c.execute(
        "SELECT signal, payer_group, work_state, state_rule, shortfall_cents FROM findings WHERE signal='G2211_DENIED'")],
        "g2211_lines": {"n": len(g2), "by": sorted({(x["list"], x.get("held_as")) for x in g2}), "cents": sum(x["cents"] for x in g2)}})


# =========================================================================================== DN7: a second payer's $0
# answer with a denial reason on the share the first payer left
def _dn7(c, pcn: str = "ZZ00T0105C001", second: dict = OP, cfi: str = "CI") -> None:
    usual(c, "99213", 90, 150)
    remit(c, "2026-09-25", pcn, [("99213", 150, 72, [("PR", "2", 18), ("CO", "45", 60)], S, {"allowed": 90})], **TC)
    remit(c, "2026-10-05", pcn, [("99213", 150, 0, [("CO", "16", 18), ("OA", "23", 132)], S)], status="2", cfi=cfi, **second)


def test_dn7a_second_payers_denial_of_the_coinsurance(kind):
    c = kind.conn
    _dn7(c)
    detect(kind)
    a = audit(c)
    o = obs("dn7a", kind, c, a, "ZZ00T0105")
    assert items(c, "ZZ00T0105") == [], o
    g = one(c, a, "ZZ00T0105")
    assert (g["list"], g["reason"], g["cents"], g.get("held_as")) == ("gap", "16", 1800, "no_item"), o


@pytest.mark.parametrize("status_class,balance,pat_paid", [("denied", 1800, 0), ("settled", 0, 1800), ("paid", 0, 1800),
                                                          ("pending", 1800, 0)])
def test_dn7b_second_payers_denial_with_emas_line(filek, status_class, balance, pat_paid):
    """EMA's line of the service: the share still open (balance $18), or paid by the patient (balance $0). Does any rule
    list the open share; does the audit still count the paid one?"""
    c = filek.conn
    _dn7(c, pcn="ZZ00T0119C001")
    ema_line(c, 119, svc=S, cpt="99213", bill="ZZ00T0119", claim_id="ZZ00T0119C001", primary_payer="TESTCARE HEALTH",
             secondary_payer="OTHERPLAN SUPPLEMENT", charges=15000, ins_charges=15000, ins_paid=7200, contractual=6000,
             balance=balance, pat_paid_joined=pat_paid, status_class=status_class, ins_answer_rows=2,
             first_charge_posted="2026-09-12", as_of="2026-11-20")
    detect(filek)
    a = audit(c)
    obs(f"dn7b status={status_class} balance={balance}", filek, c, a, "ZZ00T0119",
        {"all_lines": lines(c, a, "ZZ00T0119", category=None)})


def test_dn7c_a_medicaid_second_payer(filek):
    """A Medicaid plan as the second payer (its member is never billed: payment in full)."""
    c = filek.conn
    _dn7(c, pcn="ZZ00T0120C001", second=dict(payer="TESTSTATE MEDICAID", payer_id="MD001"), cfi="MC")
    detect(filek)
    a = audit(c)
    obs("dn7c", filek, c, a, "ZZ00T0120", {"all_lines": lines(c, a, "ZZ00T0120", category=None)})


# =========================================================================================== DN8: the owner's codes and
# accepted payer-policy patterns on lines with no item
def _hide_77600(c) -> None:
    actions.ensure_hide_rules(c)
    c.execute("""INSERT INTO hide_rules (payer_group, signal, code, modifier, reason, actor, at, note)
                 VALUES ('*','*','77600','*','*','owner@example.test','2026-11-01T00:00:00+00:00','not pursued')""")
    c.commit()


def test_dn8_owner_rule_77600(kind):
    c = kind.conn
    usual(c, "77600", 200, 400)
    remit(c, "2026-09-25", "ZZ00T0401C001", [("77600", 400, 0, [("CO", "197", 400)], S)], **TC)
    remit(c, "2026-09-25", "ZZ00T0402C001", [("77600", 400, 160, [("PR", "2", 40), ("CO", "45", 200)], S, {"allowed": 200})], **TC)
    remit(c, "2026-10-05", "ZZ00T0402C001", [("77600", 400, 0, [("CO", "16", 40), ("OA", "23", 360)], S)], status="2", **OP)
    remit(c, "2026-09-25", "ZZ00T0403C001", [("77600", 400, 0, [("PR", "3", 20), ("CO", "24", 380)], S)], **TC)
    _hide_77600(c)
    assert sorted(actions.owner_codes(c)) == ["77600"]
    detect(kind)
    a = audit(c)
    o = obs("dn8", kind, c, a, "ZZ00T040")
    got = {x["key"][:9]: (x["list"], x["cents"], x.get("held_as")) for x in lines(c, a, "ZZ00T040")}
    assert got == {"ZZ00T0401": ("held", 20000, None), "ZZ00T0402": ("gap", 4000, "no_item"),
                   "ZZ00T0403": ("gap", 20000, "no_item")}, o


def test_dn8d_an_accepted_payer_policy_pattern(filek):
    """The owner accepted a payer-policy pattern (rarely_paid's research covers Anthem's 77600): detection deletes its
    items (fold_payer_policy, with EMA's reports on file). Anthem paid 77600 on 4 lines (Feb 2026), so the audit's own
    5%-of-20 rule does not drop it."""
    from remitwatch import ema_checks as ec
    from remitwatch import rarely_paid as rp
    c = filek.conn
    AN = dict(payer="ANTHEM BLUE CROSS AND BLUE SHIELD", payer_id="AN001")
    usual(c, "77600", 200, 400, payer=AN)
    remit(c, "2026-09-25", "ZZ00T0404C001", [("77600", 400, 0, [("CO", "96", 400)], S)], **AN)
    ema_line(c, 991, svc="2026-01-05", cpt="99213", bill="ZZ00T0991")       # EMA's reports on file (detect.ema_on)
    key = rp.pattern_key("Anthem / BCBS", "77600", S)
    detect(filek, rid="d1")
    before = items(c, "ZZ00T0404")
    ec.set_policy(c, key, "accept", "owner@example.test")
    detect(filek, rid="d2")
    a = audit(c)
    obs("dn8d", filek, c, a, "ZZ00T0404", {"pattern_key": key, "before_accept": [(i["signal"], i["work_state"]) for i in before]})


# =========================================================================================== DN9: voided after the denial,
# an answer to a void, or EMA's charge taken off
def test_dn9a_the_practice_voided_the_claim_after_the_denial(kind):
    c = kind.conn
    usual(c, "11102", 100, 180)
    sent837(c, "K0205A", "ZZ00T0205C001", "2026-08-30", "1", [("11102", 180, 1, S)])
    remit(c, "2026-09-25", "ZZ00T0205C001", [("11102", 180, 0, [("CO", "16", 180)], S)], **TC)
    sent837(c, "K0205B", "ZZ00T0205C002", "2026-10-05", "8", [("11102", 180, 1, S)])
    detect(kind)
    a = audit(c)
    o = obs("dn9a", kind, c, a, "ZZ00T0205")
    assert [(i["signal"], i["work_state"], i["state_rule"]) for i in items(c, "ZZ00T0205")] == [("DENIED_MISSING_INFO", "done", "archive_voided")], o
    g = one(c, a, "ZZ00T0205")
    assert (g["list"], g["cents"], g.get("held_as")) == ("gap", 10000, "done"), o


def test_dn9b_the_payers_answer_to_a_voided_claim(filek):
    """An 835 claim with CLP09 8 (the payer's answer to the practice's void) that pays nothing with CO-16."""
    c = filek.conn
    usual(c, "11102", 100, 180)
    remit(c, "2026-09-25", "ZZ00T0210C002", [("11102", 180, 0, [("CO", "16", 180)], S)], **TC)
    c.execute("UPDATE claims SET claim_frequency_code='8' WHERE patient_control_number='ZZ00T0210C002'")
    c.commit()
    detect(filek)
    a = audit(c)
    obs("dn9b", filek, c, a, "ZZ00T0210")


@pytest.mark.parametrize("rebill", [False, True])
def test_dn9c_emas_charge_taken_off_the_claim(filek, rebill):
    """EMA's line of the denied service holds no charge and no units (the charge reversed): charge_removed, or charge_moved
    when the service is billed again under another claim id (an 837)."""
    c = filek.conn
    usual(c, "11102", 100, 180)
    remit(c, "2026-09-25", "ZZ00T0211C001", [("11102", 180, 0, [("CO", "16", 180)], S)], **TC)
    c.execute("INSERT INTO ema_link_map (link, bill, claim_id, method, conflict, facility) VALUES (211, 'ZZ00T0211', 'ZZ00T0211C001', 'test', 0, 0)")
    ema_line(c, 211, svc=S, cpt="11102", bill="ZZ00T0211", claim_id="ZZ00T0211C001", charges=0, ins_charges=0, units=0, balance=0,
             first_charge_posted="2026-09-12", last_posted="2026-10-02", status_class="void", as_of="2026-11-20")
    if rebill:
        sent837(c, "K0212A", "ZZ00T0212C001", "2026-10-03", "1", [("11102", 180, 1, S)])
    c.commit()
    detect(filek)
    a = audit(c)
    obs(f"dn9c rebill={rebill}", filek, c, a, "ZZ00T0211")


# =========================================================================================== DN10: the patient's share on
# the denying answer itself (CO-24 with a copay; a claim-level reason over a line put on the deductible)
def test_dn10a_capitation_with_a_copay(kind):
    c = kind.conn
    usual(c, "99213", 90, 150)
    remit(c, "2026-09-25", "ZZ00T0107C001", [("99213", 150, 0, [("PR", "3", 20), ("CO", "24", 130)], S)], **TC)
    detect(kind)
    a = audit(c)
    o = obs("dn10a", kind, c, a, "ZZ00T0107")
    assert items(c, "ZZ00T0107") == [], o
    g = one(c, a, "ZZ00T0107")
    assert (g["list"], g["reason"], g["cents"], g.get("held_as")) == ("gap", "24", 9000, "no_item"), o


def test_dn10b_capitation_with_no_copay(filek):
    c = filek.conn
    usual(c, "99213", 90, 150)
    remit(c, "2026-09-25", "ZZ00T0121C001", [("99213", 150, 0, [("CO", "24", 150)], S)], **TC)
    detect(filek)
    a = audit(c)
    obs("dn10b", filek, c, a, "ZZ00T0121")


def test_dn10c_a_claim_level_reason_over_a_line_the_deductible_took(filek):
    """A claim-level CO-16 (no line named) on a claim whose only line was allowed $90 and put on the deductible (PR-1 90,
    CO-45 60: no reason of its own the audit counts)."""
    c = filek.conn
    usual(c, "99213", 90, 150)
    remit(c, "2026-09-25", "ZZ00T0122C001", [("99213", 150, 0, [("PR", "1", 90), ("CO", "45", 60)], S, {"allowed": 90})], **TC)
    claim_adj(c, "ZZ00T0122C001", "CO", "16", 0.01)
    detect(filek)
    a = audit(c)
    obs("dn10c", filek, c, a, "ZZ00T0122")


# =========================================================================================== DN11: a person's decision on
# an item the rules no longer produce (kept stale)
def test_dn11_a_let_go_item_kept_stale(kind):
    c = kind.conn
    usual(c, "99213", 90, 150)
    remit(c, "2026-10-01", "ZZ00T0304C002", [("99213", 150, 0, [("CO", "18", 150)], S)], **TC)
    detect(kind, today="2026-10-05", rid="d1")
    first = items(c, "ZZ00T0304")
    assert [(i["signal"], i["work_state"]) for i in first] == [("DENIED_DUPLICATE_UNPAID", "work_now")], first
    actions.apply_status(c, first[0]["finding_id"], "dismissed", notes="Copy of the claim", actor="biller@example.test",
                         at="2026-10-06T15:00:00+00:00")
    c.commit()
    remit(c, "2026-09-25", "ZZ00T0304C001", [("99213", 150, 30, [("PR", "1", 60), ("CO", "45", 60)], S, {"allowed": 90})], **TC)
    detect(kind, today=T, rid="d2")
    a = audit(c)
    o = obs("dn11", kind, c, a, "ZZ00T0304")
    it = items(c, "ZZ00T0304")
    assert [(i["status"], i["stale"]) for i in it] == [("dismissed", 1)], o
    g = one(c, a, "ZZ00T0304")
    assert (g["list"], g["cents"], g.get("held_as")) == ("gap", 6000, "no_item"), o


# =========================================================================================== DN12: a B11 forward with no
# answer from the carrier on file
def test_dn12_forwarded_to_another_carrier(kind):
    c = kind.conn
    usual(c, "99213", 90, 150)
    remit(c, "2026-08-25", "ZZ00T0206C001", [("99213", 150, 0, [("OA", "B11", 150)], "2026-08-10")], **TC)
    detect(kind)
    a = audit(c)
    o = obs("dn12", kind, c, a, "ZZ00T0206")
    assert [(i["signal"], i["work_state"], i["state_rule"]) for i in items(c, "ZZ00T0206")] == [("FORWARDED_TO_CARRIER", "cant_check", "cant_check_carrier")], o
    g = one(c, a, "ZZ00T0206")
    assert (g["list"], g["reason"], g["cents"], g.get("held_as")) == ("gap", "B11", 9000, "cant_check"), o


# =========================================================================================== DN13: a $0 line whose code
# the payer changed (SVC06 not SVC01), left without an item by the code-change branch
def _dn13(c, pcn: str, b13: bool, charge: float = 220, orig: str = "99214", code: str = "99213") -> None:
    usual(c, "99214", 120, 220, start=900)
    usual(c, "99213", 90, 150, start=910)
    usual(c, "11102", 100, 180, start=920)
    ls = [(code, charge, 0, [("CO", "16", charge)], S)]
    if b13:
        ls.append(("11102", 180, 65, [("PR", "2", 20), ("CO", "45", 80), ("CO", "B13", 15)], S, {"allowed": 85}))
    remit(c, "2026-10-01", pcn, ls, **TC)
    c.execute("UPDATE lines SET original_procedure_code=? WHERE patient_control_number=? AND procedure_code=?", (orig, pcn, code))
    c.commit()


@pytest.mark.parametrize("b13,charge", [(True, 220), (False, 220), (False, 15)])
def test_dn13_code_changed_and_paid_nothing(filek, b13, charge):
    c = filek.conn
    _dn13(c, "ZZ00T0501C002", b13, charge)
    detect(filek)
    a = audit(c)
    obs(f"dn13 b13={b13} charge={charge}", filek, c, a, "ZZ00T0501", {"all_lines": lines(c, a, "ZZ00T0501", category=None)})


# =========================================================================================== DN14: a claim id outside
# EMA's shape that ends in C and digits
@pytest.mark.parametrize("pcn", ["Q1234567C5", "ZZ00T0601C001", "ZZ00T0601C0001", "ZZ00T0601c001"])
def test_dn14_a_claim_id_outside_emas_shape(kind, pcn):
    c = kind.conn
    usual(c, "99213", 90, 150)
    remit(c, "2026-09-25", pcn, [("99213", 150, 0, [("CO", "197", 150)], S)], **TC)
    detect(kind)
    a = audit(c)
    sql_bill = c.execute(f"SELECT {sc._bill_sql('x')} FROM (SELECT ? AS x)", (pcn,)).fetchone()[0]
    obs(f"dn14 pcn={pcn}", kind, c, a, pcn[:6], {"py_bill": sc.bill_of(pcn), "sql_bill": sql_bill})
