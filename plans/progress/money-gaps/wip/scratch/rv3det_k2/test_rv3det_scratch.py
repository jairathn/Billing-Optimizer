"""Third review of the detection group: scratch worlds (never committed). Invented data only: the payers TESTCARE HEALTH,
OTHERPLAN HEALTH, KY MEDICARE and TESTGAP SUPPLEMENT (the repository's invented names), claim ids ZZ00T....C...

Run inside a tree copy's tests/ directory. Prints what each world gives, and asserts only what the run must keep (the
per-run checks); the comparisons between trees are read from the printed lines (RV3 ...)."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import actions  # noqa: E402
from remitwatch import selfcheck as sc  # noqa: E402
from remitwatch.detect import Detector  # noqa: E402
from tests.test_audit_money_rules import _env, kind  # noqa: E402,F401
from tests.test_selfcheck import TODAY, remit  # noqa: E402

SVC = "2026-09-10"
TC = dict(payer="TESTCARE HEALTH", payer_id="TC001")
OTHER = dict(payer="OTHERPLAN HEALTH", payer_id="OP001")
KYM = dict(payer="KY MEDICARE", payer_id="MCRKY", cfi="MB")
SUPP = dict(payer="TESTGAP SUPPLEMENT", payer_id="TGAP1")
COLS = ("pcn", "signal", "work_state", "state_rule", "status", "shortfall_cents", "expected_cents", "recovered_cents", "hint",
        "evidence")


def run(kind, today: str = TODAY) -> Detector:
    kind.reopen()
    det = Detector(kind.store, "d1", today=today)
    det.run()
    return det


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


def open_items(c) -> list[tuple]:
    return [tuple(r) for r in c.execute("""SELECT signal, work_state, status, shortfall_cents, patient_control_number FROM findings
                                           WHERE COALESCE(stale, 0) = 0 AND work_state IN ('work_now', 'waiting')
                                           ORDER BY signal, patient_control_number""")]


def audit(c, key: str, category: str = "denial_in_window") -> list[tuple]:
    sc.self_audit(c, today=TODAY, force=True, why="measure")
    return sorted((lst, x["cents"]) for lst in ("gap", "listed", "held")
                  for x in sc.audit_lists(c, lst, limit=10_000) if x["key"] == key and x["category"] == category)


def bad_checks(det) -> list:
    return [(x["id"], x.get("status"), x.get("n")) for x in det.selfcheck["checks"]
            if x.get("status") not in ("ok", "skipped", "skip", "info") and x["id"] != "feed_835"]


def show(tag: str, kind, its, extra=None) -> None:
    print(f"\nRV3 {tag} [{kind.kind}]")
    for i in its:
        print("   item", i["pcn"], i["signal"], i["work_state"], i["status"], "size", i["shortfall_cents"], "exp", i["expected_cents"],
              "rec", i["recovered_cents"], "hint", (i["hint"] or "")[:150], "ps", i["evidence"].get("paid_short"),
              "basis", str(i["evidence"].get("basis"))[:160])
    if extra is not None:
        print("   extra", extra)


def _visits(c, allowed: float, n: int, start: int, svc: str = "2026-02-01", paid_on: str = "2026-02-05", payer: dict = TC,
            status: str = "1") -> None:
    paid = round(allowed * 0.8, 2)
    for i in range(n):
        remit(c, paid_on, f"ZZ00T{start + i:04d}C001",
              [("99213", 150, paid, [("PR", "2", round(allowed - paid, 2)), ("CO", "45", round(150 - allowed, 2))], svc,
                {"allowed": allowed})], status=status, **payer)


# ---------------------------------------------------------------------------------- 1. a worked review's line paid more since
@pytest.mark.parametrize("status", ["in_progress", "lost"])
@pytest.mark.parametrize("more", ["token_5", "token_5_allowed_45"])
def test_worked_review_line_paid_more_since(kind, status, more):
    """The routine world: $90 on 24 visits, $40 on six (SECOND_RATE). The visit denied CO-16, the corrected claim C002 paid
    $32 (allowed $40, PR-2 $8): the review lists C002, the denial closes. A person works the review. Then the payer pays
    $5 more on the service (C003, status 1): C002 leaves the review ('paid more since'). $37 paid and $8 on the patient
    is still under half and under 80% of $90. Where is the $45 left?"""
    c = kind.conn
    _visits(c, 90, 24, 800)
    _visits(c, 40, 6, 850)
    remit(c, "2026-09-25", "ZZ00T0118C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **TC)
    lk = remit(c, "2026-10-20", "ZZ00T0118C002", [("99213", 150, 32, [("PR", "2", 8), ("CO", "45", 110)], SVC, {"allowed": 40})], **TC)[0]
    run(kind)
    c = kind.conn
    fid = c.execute("SELECT finding_id FROM findings WHERE signal = 'SECOND_RATE' AND COALESCE(stale, 0) = 0").fetchone()[0]
    assert actions.apply_status(c, fid, status, notes="Raised with the payer", actor="tester")
    c.commit()
    if more == "token_5":
        remit(c, "2026-11-10", "ZZ00T0118C003", [("99213", 150, 5, [("CO", "45", 145)], SVC, {"allowed": 5})], **TC)
    else:
        remit(c, "2026-11-10", "ZZ00T0118C003", [("99213", 150, 5, [("CO", "45", 105), ("OA", "23", 40)], SVC, {"allowed": 45})], **TC)
    det = run(kind, today="2026-11-23")
    c = kind.conn
    its = items(c, "ZZ00T0118")
    st, ev = c.execute("SELECT status, evidence, shortfall_cents FROM findings WHERE finding_id = ?", (fid,)).fetchone()[:2]
    ev = json.loads(ev)
    show(f"worked_review_paid_more {more} {status}", kind, its,
         {"review_status": st, "lk_in_review": lk in ev.get("line_keys", []), "left": ev.get("left"),
          "open": open_items(c), "bad_checks": bad_checks(det)})
    print("   audit", audit(c, "ZZ00T0118|2026-09-10|99213"), audit(c, "ZZ00T0118|2026-09-10|99213", "short_payments"))


# ----------------------------------------------------------------------- 2. another payer as primary with OA-23, under half
@pytest.mark.parametrize("carc, paid", [("22", 40), ("16", 40), ("22", 44.99), ("22", 45)])
def test_another_payer_status_1_oa23_under_half_after_denial(kind, carc, paid):
    """TESTCARE denied the visit (CO-<carc>: 22, another payer covers it first; 16, information missing). OTHERPLAN then
    paid the claim with claim status 1 and OA-23 on its line (processed after TESTCARE's answer), $paid of its own allowed,
    under or at half of TESTCARE's $90. TESTCARE paid nothing since."""
    c = kind.conn
    _visits(c, 90, 4, 900)
    remit(c, "2026-09-25", "ZZ00T0121C001", [("99213", 150, 0, [("CO", carc, 150)], SVC)], **TC)
    remit(c, "2026-10-20", "ZZ00T0121C002", [("99213", 150, paid, [("OA", "23", round(150 - paid, 2))], SVC, {"allowed": paid})], **OTHER)
    det = run(kind)
    c = kind.conn
    its = items(c, "ZZ00T0121")
    show(f"other_payer_status1_oa23 CO-{carc} paid {paid}", kind, its, {"open": open_items(c), "bad_checks": bad_checks(det)})
    print("   audit", audit(c, "ZZ00T0121|2026-09-10|99213"))


# ---------------------------------------------------------------------- 3. the supplement's share alone: status 1 or 2
@pytest.mark.parametrize("status", ["1", "2"])
def test_supplement_share_alone(kind, status):
    """Medicare's usual $90, its denial (CO-16), and then only the supplement's answer of the corrected claim: $0.88 with
    OA-23, claim status 1 or 2. Medicare's answer of that claim is not on file."""
    c = kind.conn
    _visits(c, 90, 4, 900, payer=KYM)
    remit(c, "2026-09-25", "ZZ00T0141C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **KYM)
    remit(c, "2026-10-27", "ZZ00T0141C002", [("99213", 150, 0.88, [("OA", "23", 149.12)], SVC)], status=status, **SUPP)
    det = run(kind)
    c = kind.conn
    its = items(c, "ZZ00T0141")
    show(f"supplement_share_alone status {status}", kind, its, {"open": open_items(c), "bad_checks": bad_checks(det)})
    print("   audit", audit(c, "ZZ00T0141|2026-09-10|99213"))


# ------------------------------------------------- 4. the supplement has a usual amount of its own: is its share line rated?
@pytest.mark.parametrize("share_allowed", [None, 4.38])
def test_supplement_with_usual_amounts(kind, share_allowed):
    """As the commit's own world (Medicare's token $3.50 of $4.38, PR-2 $0.88; the supplement's $0.88 with status 1 and
    OA-23), where the supplement has 24 answers of its own on file (status 1, OA-23, allowed $90 and paid $18: its usual
    answer after Medicare's)."""
    c = kind.conn
    _visits(c, 90, 24, 900, payer=KYM)
    for i in range(24):
        remit(c, "2026-02-12", f"ZZ00T{900 + i:04d}C001", [("99213", 150, 18, [("OA", "23", 132)], "2026-02-01", {"allowed": 90})],
              **SUPP)
    remit(c, "2026-09-25", "ZZ00T0141C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **KYM)
    remit(c, "2026-10-20", "ZZ00T0141C002", [("99213", 150, 3.50, [("PR", "2", 0.88), ("CO", "45", 145.62)], SVC, {"allowed": 4.38})],
          **KYM)
    extra = {"allowed": share_allowed} if share_allowed else {}
    remit(c, "2026-10-27", "ZZ00T0141C002", [("99213", 150, 0.88, [("OA", "23", 149.12)], SVC, extra)], **SUPP)
    det = run(kind)
    c = kind.conn
    its = items(c, "ZZ00T0141")
    show(f"supplement_with_usual share_allowed {share_allowed}", kind, its, {"open": open_items(c), "bad_checks": bad_checks(det)})
    print("   audit", audit(c, "ZZ00T0141|2026-09-10|99213"))


# ---------------------------------------------- 5. the commit's own world: per-run checks and the person's decision on the denial
@pytest.mark.parametrize("person", [None, "lost", "appealed"])
def test_commit_world_checks_and_person(kind, person):
    """The commit's own world (Medicare's token and the supplement's share with status 1 and OA-23). The per-run checks
    stay green. With a person's status on the denial after the first run, the next run keeps it."""
    c = kind.conn
    _visits(c, 90, 4, 900, payer=KYM)
    remit(c, "2026-09-25", "ZZ00T0141C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **KYM)
    remit(c, "2026-10-20", "ZZ00T0141C002", [("99213", 150, 3.50, [("PR", "2", 0.88), ("CO", "45", 145.62)], SVC, {"allowed": 4.38})],
          **KYM)
    remit(c, "2026-10-27", "ZZ00T0141C002", [("99213", 150, 0.88, [("OA", "23", 149.12)], SVC)], **SUPP)
    det = run(kind)
    c = kind.conn
    assert bad_checks(det) == [], bad_checks(det)
    its = items(c, "ZZ00T0141")
    if person:
        assert actions.apply_status(c, [r[0] for r in c.execute(
            "SELECT finding_id FROM findings WHERE patient_control_number = 'ZZ00T0141C001' AND COALESCE(stale, 0) = 0")][0],
            person, notes="Called Medicare", actor="tester")
        c.commit()
        det = run(kind, today="2026-11-23")
        c = kind.conn
        its = items(c, "ZZ00T0141")
        assert bad_checks(det) == [], bad_checks(det)
        assert [i["status"] for i in its] == [person], its
    show(f"commit_world person {person}", kind, its, {"open": open_items(c), "bad_checks": bad_checks(det)})


# ---------------------------------------------------------------- 6. a worked review, the denial itself worked by a person
@pytest.mark.parametrize("status", ["in_progress", "lost"])
def test_worked_denial_beside_review(kind, status):
    """The routine world, the denial closed on the payment by the review (first run). A person had worked the denial
    before (Sent) and the review now (Started or Lost). The denial keeps the person's status."""
    c = kind.conn
    _visits(c, 90, 24, 800)
    _visits(c, 40, 6, 850)
    remit(c, "2026-09-25", "ZZ00T0118C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **TC)
    run(kind, today="2026-10-01")
    c = kind.conn
    den = c.execute("SELECT finding_id FROM findings WHERE patient_control_number = 'ZZ00T0118C001' AND COALESCE(stale, 0) = 0").fetchone()[0]
    assert actions.apply_status(c, den, "appealed", notes="Sent the corrected claim", actor="tester")
    c.commit()
    remit(c, "2026-10-20", "ZZ00T0118C002", [("99213", 150, 32, [("PR", "2", 8), ("CO", "45", 110)], SVC, {"allowed": 40})], **TC)
    det = run(kind)
    c = kind.conn
    fid = c.execute("SELECT finding_id FROM findings WHERE signal = 'SECOND_RATE' AND COALESCE(stale, 0) = 0").fetchone()[0]
    assert actions.apply_status(c, fid, status, notes="Raised with the payer", actor="tester")
    c.commit()
    det = run(kind, today="2026-11-23")
    c = kind.conn
    its = items(c, "ZZ00T0118")
    show(f"worked_denial_beside_review {status}", kind, its, {"open": open_items(c), "bad_checks": bad_checks(det)})


# ------------------------------------------------- 7. the builder's worked-review worlds: the per-run checks and the proof
@pytest.mark.parametrize("status", ["in_progress", "appealed", "lost", "dismissed", "resolved"])
@pytest.mark.parametrize("world, signal, allowed", [("routine", "SECOND_RATE", 40), ("one_plan", "SECOND_RATE", 40),
                                                    ("clinician", "PROVIDER_RATE_GAP", 36), ("old_schedule", "OLD_FEE_SCHEDULE", 40)])
def test_worked_review_checks(kind, world, signal, allowed, status):
    from tests.test_detect_more_money_gaps import _paid_in_a_review
    lk, paid = _paid_in_a_review(kind.conn, world, allowed)
    det = run(kind)
    assert bad_checks(det) == [], bad_checks(det)
    c = kind.conn
    fid = c.execute("SELECT finding_id FROM findings WHERE signal = ? AND COALESCE(stale, 0) = 0", (signal,)).fetchone()[0]
    kw = {"recovered_cents": 5000} if status == "resolved" else {}
    assert actions.apply_status(c, fid, status, notes="Raised with the payer's representative", actor="tester", **kw)
    c.commit()
    det = run(kind, today="2026-11-23")
    c = kind.conn
    its = items(c, "ZZ00T0118")
    assert [(i["signal"], i["work_state"], i["status"]) for i in its] == [("DENIED_MISSING_INFO", "done", "resolved")], its
    assert its[0]["evidence"].get("paid_later", {}).get("payment_date") == "2026-10-20", its[0]["evidence"]
    assert bad_checks(det) == [], bad_checks(det)
    st = c.execute("SELECT status FROM findings WHERE finding_id = ?", (fid,)).fetchone()[0]
    assert st == status
    show(f"worked_review_checks {world} {status}", kind, its, {"open": open_items(c)})


# ------------------------------------------------------ 8. the builder's supplement worlds: the per-run checks stay green
@pytest.mark.parametrize("share, status, at_claim, token", [
    ([("99213", 150, 0.88, [("OA", "23", 149.12)], SVC)], "1", None, True),
    ([("99213", 150, 0.88, [("OA", "22", 149.12)], SVC)], "1", None, True),
    ([("99213", 150, 0.88, [("CO", "45", 149.12)], SVC)], "1", ("OA", "23", 3.50), True),
    ([("99213", 150, 0.88, [("OA", "23", 149.12)], SVC)], "2", None, True),
    ([("99213", 150, 0.88, [("CO", "45", 149.12)], SVC)], "1", None, True),
    ([("99213", 150, 45, [("OA", "23", 105)], SVC)], "1", None, True),
    ([("99213", 150, 0.88, [("OA", "23", 149.12)], SVC)], "1", None, False),
])
def test_supplement_worlds_checks(kind, share, status, at_claim, token):
    from tests.test_detect_more_money_gaps import _medicares_token_then
    _medicares_token_then(kind.conn, share, status, at_claim, token=token)
    det = run(kind)
    assert bad_checks(det) == [], bad_checks(det)
    # and the next day's run, the image saved and opened again
    det = run(kind, today="2026-11-23")
    assert bad_checks(det) == [], bad_checks(det)


# ----------------------------------------- 9. the follow-up's failing test: the share alone reads alike with status 1 and 2
def test_share_alone_reads_alike_with_claim_status_1_and_2(kind):
    """Medicare's CO-16 denial, then only the supplement's $0.88 with OA-23 on the corrected claim (Medicare's own answer of
    it is not on file). With claim status 2 the denial is sized at Medicare's 80 percent ($72, K14) with the hint to look
    up the primary's payment (archive_rules.second_payer_share). The same answer with claim status 1 is the same second
    payer's share (fx-ledger-r1-3): the same item."""
    got = {}
    for status, start in (("1", 900), ("2", 950)):
        c = kind.conn
        _visits(c, 90, 4, start, payer=KYM)
        pcn = f"ZZ00T{start + 41:04d}"
        remit(c, "2026-09-25", pcn + "C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **KYM)
        remit(c, "2026-10-27", pcn + "C002", [("99213", 150, 0.88, [("OA", "23", 149.12)], SVC)], status=status, **SUPP)
    run(kind)
    c = kind.conn
    for status, start in (("1", 900), ("2", 950)):
        its = items(c, f"ZZ00T{start + 41:04d}")
        got[status] = [(i["signal"], i["work_state"], i["status"], i["shortfall_cents"],
                        (i["hint"] or "").split(" paid $0.88 as secondary")[0]) for i in its]
    assert got["2"] == [("DENIED_MISSING_INFO", "work_now", "open", 7200, "TESTGAP SUPPLEMENT")], got
    assert got["1"] == got["2"], got


# ------------------------------------- 10. the review was worked before the corrected claim was paid at its routine amount
@pytest.mark.parametrize("status", ["appealed", "lost", "dismissed"])
def test_review_worked_before_the_paying_claim(kind, status):
    c = kind.conn
    _visits(c, 90, 24, 800)
    _visits(c, 40, 7, 850, svc="2026-08-01", paid_on="2026-08-05")
    remit(c, "2026-09-25", "ZZ00T0118C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **TC)
    run(kind)
    c = kind.conn
    fid = c.execute("SELECT finding_id FROM findings WHERE signal = 'SECOND_RATE' AND COALESCE(stale, 0) = 0").fetchone()[0]
    assert actions.apply_status(c, fid, status, notes="Raised with the payer", actor="tester")
    c.commit()
    lk = remit(c, "2026-10-20", "ZZ00T0118C002", [("99213", 150, 32, [("PR", "2", 8), ("CO", "45", 110)], SVC, {"allowed": 40})], **TC)[0]
    det = run(kind, today="2026-11-23")
    c = kind.conn
    its = items(c, "ZZ00T0118")
    revs = [(r[0], r[1], r[2], r[3], lk in json.loads(r[4]).get("line_keys", [])) for r in c.execute(
        "SELECT finding_id, status, work_state, shortfall_cents, evidence FROM findings WHERE signal = 'SECOND_RATE' AND COALESCE(stale, 0) = 0")]
    show(f"review_worked_before {status}", kind, its, {"reviews": revs, "open": open_items(c), "bad_checks": bad_checks(det)})
    assert bad_checks(det) == []
    assert [(i["signal"], i["work_state"], i["status"]) for i in its] == [("DENIED_MISSING_INFO", "done", "resolved")], its
    assert sum(1 for r in revs if r[4] and r[2] in ("work_now", "waiting")) == 1, revs


# ------------------------------------------- 11. what the self-audit says of the denial's line beside a worked review
@pytest.mark.parametrize("status", [None, "in_progress", "lost"])
def test_audit_beside_worked_review(kind, status):
    if kind.kind != "file":
        return
    from tests.test_detect_more_money_gaps import _paid_in_a_review
    _paid_in_a_review(kind.conn, "routine", 40)
    run(kind)
    c = kind.conn
    if status:
        fid = c.execute("SELECT finding_id FROM findings WHERE signal = 'SECOND_RATE' AND COALESCE(stale, 0) = 0").fetchone()[0]
        assert actions.apply_status(c, fid, status, notes="Raised", actor="tester")
        c.commit()
    run(kind, today="2026-11-23")
    c = kind.conn
    print("\nRV3 audit_beside_worked_review", status, audit(c, "ZZ00T0118|2026-09-10|99213"),
          audit(c, "ZZ00T0118|2026-09-10|99213", "short_payments"))
