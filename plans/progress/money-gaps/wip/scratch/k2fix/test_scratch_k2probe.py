"""Scratch probe (never committed): what the share-alone worlds give. Invented data only."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import Detector  # noqa: E402
from tests.test_audit_money_rules import _env, kind  # noqa: E402,F401
from tests.test_selfcheck import TODAY, remit  # noqa: E402
from tests.test_detect_more_money_gaps import KYM, SUPP, SVC, TC, OTHER, usual, items, audit_line  # noqa: E402


def run(kind, today=TODAY):
    kind.reopen()
    det = Detector(kind.store, "d1", today=today)
    det.run()
    return det


def bad(det):
    return [(x["id"], x.get("status"), x.get("n")) for x in det.selfcheck["checks"]
            if x.get("status") not in ("ok", "skipped", "skip", "info") and x["id"] != "feed_835"]


def show(tag, kind, its, det, key=None):
    print(f"\nPROBE {tag} [{kind.kind}]")
    for i in its:
        print("   item", i["pcn"], i["signal"], i["work_state"], i["status"], "size", i["shortfall_cents"], "exp", i["expected_cents"],
              "rec", i["recovered_cents"], "rule", i["state_rule"])
        print("      hint", i["hint"])
        print("      basis", i["evidence"].get("basis"), "| ps", i["evidence"].get("paid_short"), "| pl", i["evidence"].get("paid_later"),
              "| ar", (i["evidence"].get("archive_rule") or {}).get("reclass") if isinstance(i["evidence"].get("archive_rule"), dict) else i["evidence"].get("archive_rule"))
    print("   bad", bad(det))
    if key:
        print("   audit", audit_line(kind.conn, key))


@pytest.mark.parametrize("status", ["1", "2", "19"])
def test_share_alone(kind, status):
    c = kind.conn
    usual(c, payer=KYM)
    remit(c, "2026-09-25", "ZZ00T0141C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **KYM)
    remit(c, "2026-10-27", "ZZ00T0141C002", [("99213", 150, 0.88, [("OA", "23", 149.12)], SVC)], status=status, **SUPP)
    det = run(kind)
    show(f"share_alone status {status}", kind, items(kind.conn, "ZZ00T0141"), det, "ZZ00T0141|2026-09-10|99213")


@pytest.mark.parametrize("status", ["1", "2"])
@pytest.mark.parametrize("carc", ["16", "22"])
def test_otherplan(kind, carc, status):
    c = kind.conn
    usual(c)
    remit(c, "2026-09-25", "ZZ00T0111C001", [("99213", 150, 0, [("CO", carc, 150)], SVC)], **TC)
    remit(c, "2026-10-20", "ZZ00T0111C002", [("99213", 150, 40, [("OA", "23", 110)], SVC, {"allowed": 40})], status=status, **OTHER)
    det = run(kind)
    show(f"otherplan CO-{carc} status {status}", kind, items(kind.conn, "ZZ00T0111"), det, "ZZ00T0111|2026-09-10|99213")


@pytest.mark.parametrize("status", ["1", "2"])
def test_share_before(kind, status):
    c = kind.conn
    usual(c, payer=KYM)
    remit(c, "2026-09-15", "ZZ00T0141C001", [("99213", 150, 0.88, [("OA", "23", 149.12)], SVC)], status=status, **SUPP)
    remit(c, "2026-09-25", "ZZ00T0141C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **KYM)
    det = run(kind)
    show(f"share_before status {status}", kind, items(kind.conn, "ZZ00T0141"), det, "ZZ00T0141|2026-09-10|99213")


@pytest.mark.parametrize("status", ["1", "2"])
@pytest.mark.parametrize("paid, adj", [(0.88, [("CO", "45", 149.12)]), (40, [("OA", "23", 110)]), (45, [("OA", "23", 105)])],
                         ids=["no_carc", "forty", "half"])
def test_alone_more(kind, paid, adj, status):
    c = kind.conn
    usual(c, payer=KYM)
    remit(c, "2026-09-25", "ZZ00T0141C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **KYM)
    remit(c, "2026-10-27", "ZZ00T0141C002", [("99213", 150, paid, adj, SVC)], status=status, **SUPP)
    det = run(kind)
    show(f"alone_more {paid} {adj[0]} status {status}", kind, items(kind.conn, "ZZ00T0141"), det, "ZZ00T0141|2026-09-10|99213")
