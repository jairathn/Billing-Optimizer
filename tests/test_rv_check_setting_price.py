"""Release check of wip/rv-fix (review C's note): a claim no payer answered is priced at the rate of the setting it was
billed from, on every pass that prices one.

Commit 4bbca3f prices such a claim at the rate of its setting (_setting_of_claim: its latest 837's place of service, else
its EMA location), through price_unanswered_lines' `where` (the claim id). The 837 pass passed it. Two other callers did
not, and priced a surgery center's claim at the office rate:
  - Production's never-answered claims (Detector._g8_one_service, one item per service): the same claim was worth the
    payer's facility rate of $280.00 on the 837 pass and the office rate of $600.00 here, more than twice what the payer
    allows, and ranked above work worth more;
  - the owner's rule for a code from every payer (_emit_open_claim): a claim that holds other money too leaves the rule's
    lines out, each worth what this claim's pricing gives it ('not_pursued', the record of what was left out). Its lines
    were worth the office rate, though the claim's own lines were priced at the surgery center's.
Each now passes the claim id. Every name, number and amount is invented. Both store kinds (the server's file store and the
compact image the serverless cycle holds in memory)."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import actions, ema_reports as er  # noqa: E402
from remitwatch.detect import Detector  # noqa: E402
from remitwatch.store import Store  # noqa: E402

PCN = "CB0000S01C017"
GRP, KIND = "Anthem / BCBS", "commercial"


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    for k in ("VERCEL", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_LEDGER", "REMITWATCH_TODAY"):
        monkeypatch.delenv(k, raising=False)


def _store(tmp_path, kind: str, lines: list[tuple], rule: str | None = None) -> Store:
    """Anthem pays Mohs 17311 $600.00 in the office (25 claims) and $280.00 at the surgery center (25 claims, CLP08 24),
    and a 99214 $117.60 in the office (25 claims). Claim S01 (these `lines`) went out on an 837 that says place of service
    24, and no payer answered it. `rule`: the owner's rule for that code from every payer."""
    from tests.test_837_sends import _remits, send
    from tests.test_features import claim, svc
    from tests.test_fx_837 import clm837
    s = Store(str(tmp_path / "s.sqlite")) if kind == "file" else Store(":memory:", compact=True)
    er.ensure_schema(s.conn)
    office = [claim(500 + i, svc("17311", "900.00", "600.00", "600.00", "CAS*CO*45*300.00~")) for i in range(25)]
    asc = [claim(600 + i, svc("17311", "900.00", "280.00", "280.00", "CAS*CO*45*620.00~"), pos="24") for i in range(25)]
    visits = [claim(700 + i, svc("99214", "223.65", "117.60", "117.60", "CAS*CO*45*106.05~")) for i in range(25)]
    _remits(s, tmp_path, office + asc + visits, "20261110")
    send(s, tmp_path, [clm837(PCN, lines).replace("***11:B:1*", "***24:B:1*")], "20260915")
    if rule:
        actions.apply(s.conn, {"kind": "hide_rule", "op": "add", "payer_group": "*", "signal": "*", "code": rule, "modifier": "*",
                               "reason": "*", "actor": "Owner Test (owner's password)", "note": "Another office bills these.",
                               "at": "2026-11-19T15:00:00+00:00"})
    s.conn.commit()
    return s


def test_productions_never_answered_surgery_center_claim_is_priced_as_the_837_pass_prices_it(tmp_path, kind):
    """The reviewer's case: a Production never-answered claim of the same claim id (as ema_checks.unanswered_claims makes
    it) is worth what the 837 pass prices it at: the payer's facility rate."""
    s = _store(tmp_path, kind, [("17311", "900.00", "20260914")])
    det = Detector(s, run_id="t1", today="2026-11-20")
    det.run()
    via_837 = det.price_unanswered_lines(GRP, KIND, "2026", [("17311", "2026-09-14", 90000, 1, None)],
                                         where={"patient_control_number": PCN})
    proto = {"signal": "NO_ANSWER", "ema_link": 424242,
             "claim": {"patient_control_number": PCN, "payer_group": GRP, "payer_kind": KIND, "year": "2026", "service_date": "2026-09-14"},
             "evidence": {"source": "production", "lines": [["17311", "2026-09-14", 90000]], "codes": ["17311"]},
             "expected": 60000, "shortfall": 60000}
    out = det._g8_one_service([proto])
    s.close()
    assert via_837 == [["17311", "2026-09-14", 90000, 28000]], via_837
    assert out and out[0]["evidence"]["lines"] == [["17311", "2026-09-14", 90000, 28000]], (
        "Production's pass prices the surgery center's claim at", out and out[0]["evidence"]["lines"],
        out and out[0]["evidence"].get("line_basis"))
    assert out[0]["expected_cents"] == out[0]["shortfall_cents"] == 28000, out[0]
    assert "facility" in out[0]["evidence"]["line_basis"][0], out[0]["evidence"]["line_basis"]


def test_the_owners_rule_leaves_a_surgery_center_claims_line_out_at_the_surgery_centers_rate(tmp_path, kind):
    """The owner's rule for 17311 from every payer (invented here): claim S01 holds a 17311 and a 99214, billed from the
    surgery center. The 99214 stays listed; the 17311 is left out of the item's amount, and 'not_pursued' records it at
    what the claim's own pricing gives it there, the facility rate of $280.00, never the office rate of $600.00. The run
    prices the claim's own lines at the surgery center's rates: the record of what was left out reads the same setting."""
    s = _store(tmp_path, kind, [("17311", "900.00", "20260914"), ("99214", "223.65", "20260914")], rule="17311")
    det = Detector(s, run_id="t1", today="2026-11-20")
    assert det.owner_codes == frozenset({"17311"})
    det.run()
    rows = s.query("SELECT signal, status, shortfall_cents, evidence FROM findings WHERE patient_control_number=? "
                   "AND COALESCE(stale,0)=0", (PCN,))
    via_837 = det.price_unanswered_lines(GRP, KIND, "2026", [("17311", "2026-09-14", 90000, 1, None)],
                                         where={"patient_control_number": PCN})
    s.close()
    assert [(r["signal"], r["status"]) for r in rows] == [("NO_ANSWER", "open")], [(r["signal"], r["status"]) for r in rows]
    ev = json.loads(rows[0]["evidence"])
    assert ev["codes"] == ["99214"] and [ln[0] for ln in ev["lines"]] == ["99214"], ev
    assert "facility" in ev["line_basis"][0], ev["line_basis"]          # the claim's own line: the surgery center's rate
    assert via_837 == [["17311", "2026-09-14", 90000, 28000]], via_837
    assert ev["not_pursued"] == {"codes": ["17311"], "cents": 28000, "lines": [["17311", "2026-09-14", 28000]]}, ev["not_pursued"]
