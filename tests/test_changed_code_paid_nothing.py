"""
A line the payer answered under another code, or at a lower level than was billed, and allowed nothing is worth what the
billed code's plain denial is worth (the gate review of the branch, r1left-7).

A payer's lines of a code in a year that agree on no amount are no usual rate where a denial is sized: the denial is worth
their middle (Detector.denial_sizing). A line answered under another code was sized outside it even where the payer allowed
nothing, by the record made for judging paid lines, whose amount is only the highest of the tied ones. So a biopsy answered
as another code at $0.00 was listed at $200.00 beside the same biopsy's plain denial at $70.00, for the same work: the
amount asked for in the appeal and the rank on the list were both wrong.

A line the payer did allow something for is judged as a paid line, as before (tests/test_no_majority_paid_lines.py, N1).

Every payer, claim, amount and date here is invented (tests/test_features's builders). Each test runs on the server's store
file and on the compact in-memory store the serverless cycle builds.
"""
from __future__ import annotations

import csv
import io

import pytest

from remitwatch import api_chat, ask_items, story
from remitwatch.x12_837 import DDL as DDL_837
from tests.test_dispute_after_corrected_limit import _send_site
from tests.test_expected_amounts import KINDS, World, ev
from tests.test_features import claim, svc
from tests.test_no_majority_paid_lines import BIGCO, DOS, TODAY, paid

SPLIT = ["50.00", "60.00", "70.00", "80.00", "200.00"]          # the payer's five 2026 lines of the billed code
CHANGED, PLAIN = "CB0000900C017", "CB0000901C017"
# how the line shows another code was billed: (billed, answered as, the signal, how the billed code is known)
CASES = {"a lower level": ("99214", "99213", "DOWNCODE_SVC06", "the remittance"),
         "another code": ("11102", "11104", "CODE_CHANGED", "the remittance"),
         "the claim file's level": ("99214", "99213", "DOWNCODE_VS_BILLED", "the claim file"),
         "the charge's level": ("99214", "99213", "DOWNCODE_CHARGE", "the charge")}


def _world(tmp_path, kind: str, case: str, allowed: str | None = None) -> World:
    """The payer's five lines of the billed code at five amounts; one line billed as that code and answered as the other, at
    $0.00 with a missing authorization (CO-197), or allowed `allowed`; and the billed code's plain denial for the same
    reason."""
    billed, answered, _signal, known = CASES[case]
    w = World(tmp_path, kind)
    got, cas = (allowed, f"CAS*CO*45*{250 - float(allowed):.2f}~") if allowed else ("0.00", "CAS*CO*197*250.00~")
    line = svc(answered, "250.00", got, allowed, cas, dos=DOS, orig=billed if known == "the remittance" else "")
    lines = [paid(100 + i, billed, "250.00", a) for i, a in enumerate(SPLIT)]
    lines += [paid(200 + i, answered, "150.00", "40.00") for i in range(25)]       # the answered code's own fee and rate
    lines += [claim(900, line, cfi="CI", plan="", dos=DOS),
              claim(901, svc(billed, "250.00", "0.00", None, "CAS*CO*197*250.00~", dos=DOS), cfi="CI", plan="", dos=DOS)]
    w.remit(lines, "20260410", **BIGCO)
    if known == "the charge":       # twelve lines at one charge make it the practice's fee: another payer's, at its own rate
        w.remit([paid(300 + i, billed, "250.00", "90.00") for i in range(12)], "20260411", payer="OTHERCO HEALTH", payer_id="OTH01")
    if known == "the claim file":
        w.store.conn.executescript(DDL_837)
        w.store.conn.execute("INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, "
                             "charge_cents, units, service_date) VALUES ('k1','c1',?,1,?,25000,1,'2026-03-10')", (CHANGED, billed))
        w.store.conn.commit()
    w.run(today=TODAY)
    return w


def _one(w: World, pcn: str) -> dict:
    got = w.rows("patient_control_number=?", pcn)
    assert len(got) == 1, [(r["signal"], r["procedure_code"], r["shortfall_cents"]) for r in got]
    return got[0]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", CASES)
def test_a_code_changed_and_allowed_nothing_is_worth_the_billed_codes_plain_denial(tmp_path, kind, case):
    billed, answered, signal, _known = CASES[case]
    w = _world(tmp_path, kind, case)
    f, plain = _one(w, CHANGED), _one(w, PLAIN)
    assert (f["signal"], f["procedure_code"], plain["signal"]) == (signal, answered, "DENIED_AUTH"), (f["signal"], plain["signal"])
    assert (f["expected_cents"], f["shortfall_cents"]) == (plain["expected_cents"], plain["shortfall_cents"]) == (7000, 7000), \
        (f["expected_cents"], f["shortfall_cents"], ev(f).get("basis"))
    assert f"own 2026 median for {billed}" in (ev(f).get("basis") or ""), ev(f).get("basis")
    assert f["work_state"] == "work_now"
    assert story.next_step(w.store.conn, f["finding_id"], today=TODAY)["expected_cents"] == 7000
    w.store.close()


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_the_list_the_drawer_the_export_and_ask_show_that_amount(host, tmp_path, monkeypatch):
    """(the export names the changed code by its pair, so its row is found by the claim)"""
    w = _world(tmp_path, "file" if host == "server" else "compact", "another code")
    f = _one(w, CHANGED)
    c = _send_site(w, host, tmp_path, monkeypatch, TODAY)
    monkeypatch.setattr(api_chat, "_MASKER", {"at": 0.0, "db": None, "names": frozenset(), "keep": frozenset()})
    page = c.get(f"/api/findings/{f['finding_id']}?story=1").json()
    row = next(x for x in c.get("/api/findings?status=open,in_progress&limit=200").json()["items"] if x["finding_id"] == f["finding_id"])
    rows = [x for x in csv.DictReader(io.StringIO(c.get("/api/findings.csv?view=worklist").text)) if x["Claim ID"] == CHANGED]
    assert len(rows) == 1, rows
    got = {"list": row["shortfall_cents"], "drawer": page["explain"]["next_step"]["expected_cents"],
           "export": round(float(rows[0]["Amount ($)"]) * 100), "ask": round(ask_items.item_answer(f["finding_id"], "all")["dollars"] * 100)}
    assert got == {"list": 7000, "drawer": 7000, "export": 7000, "ask": 7000}, got


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", CASES)
def test_a_code_changed_and_allowed_something_is_judged_as_a_paid_line_as_before(tmp_path, kind, case):
    """The payer allowed $40.00 for the lower code: the year's own record judges it, as the gate's N1 keeps it listed."""
    billed, _answered, signal, _known = CASES[case]
    w = _world(tmp_path, kind, case, allowed="40.00")
    f = _one(w, CHANGED)
    assert (f["signal"], f["expected_cents"], f["shortfall_cents"]) == (signal, 20000, 16000), (f["signal"], f["expected_cents"], f["shortfall_cents"])
    assert "usual 2026 rate" in (ev(f).get("basis") or ""), ev(f).get("basis")
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_whole_claim_refused_under_another_code_is_listed_once_at_what_was_billed(tmp_path, kind):
    """One refusal stood on the list twice (the reading of 29 Dec 2026): as the visit's line, answered under a treatment's code, at the visit's price, and
    as the whole claim, at the treatment's price, which is dearer, so the claim's item did not wait under its line's."""
    w = World(tmp_path, kind)
    never = svc("G2211", "30.00", "0.00", None, "CAS*CO*97*30.00~", dos=DOS)            # (an add-on this payer never pays)
    w.remit([claim(100 + i, svc("99214", "250.00", "60.00", "60.00", "CAS*CO*45*190.00~", dos=DOS) + never, cfi="CI", plan="", dos=DOS) for i in range(25)]
            + [paid(200 + i, "96910", "150.00", "75.00") for i in range(25)], "20260410", **BIGCO)
    refused = claim(900, svc("96910", "250.00", "0.00", None, "CAS*CO*97*250.00~", dos=DOS, orig="99214") + never, cfi="CI", plan="", dos=DOS, status="4")
    w.remit([refused], "20260420", **BIGCO)
    w.run(today=TODAY)
    got = {r["signal"]: r for r in w.rows("patient_control_number=?", CHANGED)}
    assert set(got) == {"CODE_CHANGED", "CLAIM_DENIED_UNPAID"}, {k: (r["work_state"], r["shortfall_cents"]) for k, r in got.items()}
    line, whole = got["CODE_CHANGED"], got["CLAIM_DENIED_UNPAID"]
    assert (line["work_state"], line["shortfall_cents"]) == ("work_now", 6000), (line["shortfall_cents"], line["state_basis"])
    assert ev(whole)["rate_expected"] == {"96910 2026-03-10": 6000} and ev(whole)["never_paid"] == ["G2211"], ev(whole)
    assert (whole["work_state"], whole["state_rule"]) == ("waiting", "listed_under"), (whole["shortfall_cents"], whole["state_basis"])

