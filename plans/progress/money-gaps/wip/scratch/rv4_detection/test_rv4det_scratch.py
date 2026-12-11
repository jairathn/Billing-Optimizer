"""Fourth review of the detection group (3b28f73): scratch worlds, never committed. Invented data only: the payers
TESTCARE HEALTH, OTHERPLAN HEALTH, KY MEDICARE and TESTGAP SUPPLEMENT (the repository's invented names), invented payer
ids, claim ids ZZ00T....C...

Run inside a tree copy's tests/ directory. Prints what each world gives (RV4 ...); the comparisons between trees are read
from the printed lines."""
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
SUPP2 = dict(payer="OTHERGAP SUPPLEMENT", payer_id="OGAP1")
COLS = ("pcn", "signal", "work_state", "state_rule", "status", "shortfall_cents", "expected_cents", "recovered_cents", "hint",
        "evidence")
KEY = "ZZ00T0141|2026-09-10|99213"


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


def audit(c, key: str = KEY, category: str = "denial_in_window") -> list[tuple]:
    sc.self_audit(c, today=TODAY, force=True, why="measure")
    return sorted((lst, x["cents"]) for lst in ("gap", "listed", "held")
                  for x in sc.audit_lists(c, lst, limit=10_000) if x["key"] == key and x["category"] == category)


def bad_checks(det) -> list:
    return [(x["id"], x.get("status"), x.get("n")) for x in det.selfcheck["checks"]
            if x.get("status") in ("fail", "error") and x["id"] != "feed_835"]


def show(tag: str, kind, its, extra=None) -> None:
    print(f"\nRV4 {tag} [{kind.kind}]")
    for i in its:
        print("   item", i["pcn"], i["signal"], i["work_state"], i["state_rule"], i["status"], "size", i["shortfall_cents"],
              "exp", i["expected_cents"], "rec", i["recovered_cents"], "| hint", (i["hint"] or "")[:110],
              "| ps", (i["evidence"].get("paid_short") or {}).get("left_cents"),
              "| basis", str(i["evidence"].get("basis"))[-120:], "| reclass", (i["evidence"].get("archive_rule") or {}).get("reclass"))
    if extra is not None:
        print("   extra", extra)


def usual(c, payer=KYM, n: int = 4, start: int = 900) -> None:
    for i in range(n):
        remit(c, "2026-02-05", f"ZZ00T{start + i:04d}C001",
              [("99213", 150, 72, [("PR", "2", 18), ("CO", "45", 60)], "2026-02-01", {"allowed": 90})], **payer)


def denial(c, payer=KYM, carc: str = "16", on: str = "2026-09-25", pcn: str = "ZZ00T0141C001") -> None:
    remit(c, on, pcn, [("99213", 150, 0, [("CO", carc, 150)], SVC)], **payer)


# ------------------------------------------------ 1. Medicare's own token under another payer id, beside the supplement's share
@pytest.mark.parametrize("token_id", ["MCRKY", "MCRKY2"], ids=["own_id", "other_id"])
@pytest.mark.parametrize("status", ["1", "2"], ids=["share_status_1", "share_status_2"])
def test_token_under_another_id_with_the_share(kind, token_id, status):
    """Medicare denied (CO-16). On the corrected claim Medicare paid a token $3.50 of the $4.38 it allowed (PR-2 $0.88),
    under its own payer id or another one of its ids (the same name, the same payer group), and the supplement paid the
    $0.88 with OA-23 (claim status 1 or 2). 684a1d1's own world gives $85.62 with Medicare's own id."""
    c = kind.conn
    usual(c)
    denial(c)
    remit(c, "2026-10-20", "ZZ00T0141C002", [("99213", 150, 3.50, [("PR", "2", 0.88), ("CO", "45", 145.62)], SVC, {"allowed": 4.38})],
          **dict(KYM, payer_id=token_id))
    remit(c, "2026-10-27", "ZZ00T0141C002", [("99213", 150, 0.88, [("OA", "23", 149.12)], SVC)], status=status, **SUPP)
    det = run(kind)
    c = kind.conn
    its = items(c, "ZZ00T0141")
    show(f"token_{token_id}_share_status_{status}", kind, its, {"bad_checks": bad_checks(det)})
    print("   audit", audit(c))


# ------------------------------------------------------------ 2. the share alone, of half the full amount or more
@pytest.mark.parametrize("paid", [45, 60, 90, 36, 35.99, 18])
@pytest.mark.parametrize("status", ["1", "2"], ids=["share_status_1", "share_status_2"])
def test_share_alone_amounts(kind, paid, status):
    """Medicare denied (CO-16); only the supplement's answer of the corrected claim, $paid with OA-23 for the rest."""
    c = kind.conn
    usual(c)
    denial(c)
    remit(c, "2026-10-27", "ZZ00T0141C002", [("99213", 150, paid, [("OA", "23", round(150 - paid, 2))], SVC)], status=status, **SUPP)
    det = run(kind)
    c = kind.conn
    its = items(c, "ZZ00T0141")
    show(f"share_alone_{paid}_status_{status}", kind, its, {"bad_checks": bad_checks(det)})
    print("   audit", audit(c))


# ------------------------------------------------------------- 3. an employer plan billed after Medicare's CO-22 denial
@pytest.mark.parametrize("paid", [30, 60])
@pytest.mark.parametrize("status", ["1", "2"], ids=["status_1", "status_2"])
def test_plan_after_medicares_co22(kind, paid, status):
    """Medicare denied CO-22 (another payer covers it first). OTHERPLAN HEALTH then paid the claim with OA-23 for the rest
    (Medicare's adjudication sent in the claim's other-payer loop), claim status 1 or 2."""
    c = kind.conn
    usual(c)
    denial(c, carc="22")
    remit(c, "2026-10-27", "ZZ00T0141C002", [("99213", 150, paid, [("OA", "23", round(150 - paid, 2))], SVC, {"allowed": paid})],
          status=status, **OTHER)
    det = run(kind)
    c = kind.conn
    its = items(c, "ZZ00T0141")
    show(f"plan_after_co22_{paid}_status_{status}", kind, its, {"bad_checks": bad_checks(det)})
    print("   audit", audit(c))


# --------------------------------------- 4. two shares: the status 1 share earlier than a primary payment and a status 2 share
def test_three_payers_first_sec(kind):
    """TESTCARE denied (CO-16) on 9/25. TESTGAP SUPPLEMENT's status 1 share with OA-23 on 10/01; OTHERPLAN's own payment
    as primary (status 1, no CARC 22 or 23) on 10/10; OTHERGAP SUPPLEMENT's status 2 share with OA-23 on 10/15."""
    c = kind.conn
    for i in range(4):
        remit(c, "2026-02-05", f"ZZ00T{900 + i:04d}C001",
              [("99213", 150, 72, [("PR", "2", 18), ("CO", "45", 60)], "2026-02-01", {"allowed": 90})], **TC)
    denial(c, payer=TC)
    remit(c, "2026-10-01", "ZZ00T0141C002", [("99213", 150, 2, [("OA", "23", 148)], SVC)], status="1", **SUPP)
    remit(c, "2026-10-10", "ZZ00T0141C003", [("99213", 150, 30, [("CO", "45", 120)], SVC, {"allowed": 30})], status="1", **OTHER)
    remit(c, "2026-10-15", "ZZ00T0141C003", [("99213", 150, 3, [("OA", "23", 147)], SVC)], status="2", **SUPP2)
    det = run(kind)
    c = kind.conn
    its = items(c, "ZZ00T0141")
    show("three_payers_first_sec", kind, its, {"bad_checks": bad_checks(det)})


# ------------------------------------------------------ 5. Medicare's own payment of the service under another payer id, alone
@pytest.mark.parametrize("status", ["1", "2"], ids=["share_status_1", "share_status_2"])
def test_medicare_paid_in_full_under_another_id_with_share(kind, status):
    """Medicare denied (CO-16); on the corrected claim Medicare paid $72 of $90 under another of its payer ids (PR-2 $18),
    and the supplement paid the $18 with OA-23. Everything was paid: the denial closes."""
    c = kind.conn
    usual(c)
    denial(c)
    remit(c, "2026-10-20", "ZZ00T0141C002", [("99213", 150, 72, [("PR", "2", 18), ("CO", "45", 60)], SVC, {"allowed": 90})],
          **dict(KYM, payer_id="MCRKY2"))
    remit(c, "2026-10-27", "ZZ00T0141C002", [("99213", 150, 18, [("OA", "23", 132)], SVC)], status=status, **SUPP)
    det = run(kind)
    c = kind.conn
    its = items(c, "ZZ00T0141")
    show(f"medicare_full_other_id_share_status_{status}", kind, its, {"bad_checks": bad_checks(det)})
    print("   audit", audit(c))


# ------------------------------------------- 6. Medicare's token under another id, a half-paying share: what closes, and on what
@pytest.mark.parametrize("token_id", ["MCRKY", "MCRKY2"], ids=["own_id", "other_id"])
@pytest.mark.parametrize("status", ["1", "2"], ids=["share_status_1", "share_status_2"])
def test_token_and_twenty_percent_share(kind, token_id, status):
    """Medicare denied (CO-16); on the corrected claim Medicare paid $3.50 (allowed $4.38, PR-2 $0.88) under its own or
    another payer id; the supplement then paid $18 with OA-23 (its usual 20 percent of $90, as if Medicare had allowed $90)."""
    c = kind.conn
    usual(c)
    denial(c)
    remit(c, "2026-10-20", "ZZ00T0141C002", [("99213", 150, 3.50, [("PR", "2", 0.88), ("CO", "45", 145.62)], SVC, {"allowed": 4.38})],
          **dict(KYM, payer_id=token_id))
    remit(c, "2026-10-27", "ZZ00T0141C002", [("99213", 150, 18, [("OA", "23", 132)], SVC)], status=status, **SUPP)
    det = run(kind)
    c = kind.conn
    its = items(c, "ZZ00T0141")
    show(f"token_{token_id}_share18_status_{status}", kind, its, {"bad_checks": bad_checks(det)})
    print("   audit", audit(c))


# ------------------------------------------ 7. Medicare's corrected-claim answer on file: all on the deductible; the plan pays it
@pytest.mark.parametrize("status", ["1", "2"], ids=["share_status_1", "share_status_2"])
def test_deductible_then_supplement_pays_it(kind, status):
    """Medicare denied (CO-16). On the corrected claim Medicare allowed $90 and put all of it on the deductible (PR-1, paid
    $0); the supplement (a plan that pays the Part B deductible) then paid the $90 with OA-23 for the rest."""
    c = kind.conn
    usual(c)
    denial(c)
    remit(c, "2026-10-20", "ZZ00T0141C002", [("99213", 150, 0, [("PR", "1", 90), ("CO", "45", 60)], SVC, {"allowed": 90})], **KYM)
    remit(c, "2026-10-27", "ZZ00T0141C002", [("99213", 150, 90, [("OA", "23", 60)], SVC)], status=status, **SUPP)
    det = run(kind)
    c = kind.conn
    its = items(c, "ZZ00T0141")
    show(f"deductible_then_supp90_status_{status}", kind, its, {"bad_checks": bad_checks(det)})
    print("   audit", audit(c))


# ------------------------------------------------------------- 8. Medicare paid in full under its own id, the share after it
@pytest.mark.parametrize("status", ["1", "2"], ids=["share_status_1", "share_status_2"])
def test_medicare_paid_in_full_own_id_with_share(kind, status):
    c = kind.conn
    usual(c)
    denial(c)
    remit(c, "2026-10-20", "ZZ00T0141C002", [("99213", 150, 72, [("PR", "2", 18), ("CO", "45", 60)], SVC, {"allowed": 90})], **KYM)
    remit(c, "2026-10-27", "ZZ00T0141C002", [("99213", 150, 18, [("OA", "23", 132)], SVC)], status=status, **SUPP)
    det = run(kind)
    c = kind.conn
    its = items(c, "ZZ00T0141")
    show(f"medicare_full_own_id_share_status_{status}", kind, its, {"bad_checks": bad_checks(det)})
    print("   audit", audit(c))


# --------------------------------------- 9. the share before the denial, then Medicare's own token under another id after it
@pytest.mark.parametrize("token_id", [None, "MCRKY", "MCRKY2"], ids=["no_token", "own_id", "other_id"])
@pytest.mark.parametrize("status", ["1", "2"], ids=["share_status_1", "share_status_2"])
def test_share_before_denial_then_token(kind, status, token_id):
    c = kind.conn
    usual(c)
    remit(c, "2026-09-15", "ZZ00T0141C001", [("99213", 150, 18, [("OA", "23", 132)], SVC)], status=status, **SUPP)
    denial(c)
    if token_id:
        remit(c, "2026-10-20", "ZZ00T0141C002", [("99213", 150, 3.50, [("PR", "2", 0.88), ("CO", "45", 145.62)], SVC, {"allowed": 4.38})],
              **dict(KYM, payer_id=token_id))
    det = run(kind)
    c = kind.conn
    its = items(c, "ZZ00T0141")
    show(f"share_before_{status}_token_{token_id}", kind, its, {"bad_checks": bad_checks(det)})
    print("   audit", audit(c))


# ------------------------------------------- 10. Medicare's own part payment under another of its ids, the supplement's share
@pytest.mark.parametrize("token_id", ["MCRKY", "MCRKY2"], ids=["own_id", "other_id"])
@pytest.mark.parametrize("status", ["1", "2"], ids=["share_status_1", "share_status_2"])
def test_part_payment_other_id_with_share(kind, status, token_id):
    """Medicare denied (CO-16); on the corrected claim Medicare allowed $50 (its usual $90) and paid $40 (PR-2 $10), under its
    own or another of its payer ids; the supplement paid the $10 with OA-23."""
    c = kind.conn
    usual(c)
    denial(c)
    remit(c, "2026-10-20", "ZZ00T0141C002", [("99213", 150, 40, [("PR", "2", 10), ("CO", "45", 100)], SVC, {"allowed": 50})],
          **dict(KYM, payer_id=token_id))
    remit(c, "2026-10-27", "ZZ00T0141C002", [("99213", 150, 10, [("OA", "23", 140)], SVC)], status=status, **SUPP)
    det = run(kind)
    c = kind.conn
    its = items(c, "ZZ00T0141")
    show(f"part40_{token_id}_share_status_{status}", kind, its, {"bad_checks": bad_checks(det)})
    print("   all items", [(r[0], r[1], r[2], r[3], r[4]) for r in c.execute(
        "SELECT signal, work_state, status, shortfall_cents, patient_control_number FROM findings WHERE COALESCE(stale,0)=0 "
        "AND patient_control_number LIKE 'ZZ00T0141%' ORDER BY 1")])
    print("   audit", audit(c), audit(c, KEY, "short_payments"))
