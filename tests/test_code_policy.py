"""
The owner's rule for a code from every payer (the owner's decision of 1 Dec 2026: "Just ignore all the 77600s. We are not
supposed to chase any of those. That's a new rule."): code 77600 is never pursued, from any payer.

The hide machinery gains "every payer" for a rule that names a code (never for a whole reason with no code). The owner
makes it (the owner's password where the site has one, 403 and never 401), with a typed reason kept in the history. What it
does to items:
  - an item whose money is wholly on the rule's codes goes to Let go with the rule as its reason, now and every run after;
  - a claim-level item whose claim holds those codes among other lines leaves the rule's lines out of its amount and stays
    listed for the rest (with nothing left it goes to Let go the same way);
  - money owed back (a credit balance, a refund, a payment to post) is never the rule's: it hides only what the practice
    would chase;
  - a person's newer decision on an item is never overwritten.
What it lets go is an owner-approved policy: counted on its own line ("Not pursued by the owner's rule: N items, $X"),
never as given up without a decision, never as lost to a deadline or at risk. Show again undoes it.

Invented data only: claim ids, member numbers, payers' amounts and dates are made up (tests/review3/r3helpers,
tests/test_remitwatch.remit). Both store kinds (the server's file store and the compact image the serverless cycle holds in
memory) and both hosts (the server's store and the serverless journal folded by the next run).
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import actions, archive_rules as ar, results  # noqa: E402
from remitwatch.detect import ensure_schema  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests.m1_ledger_helpers import World  # noqa: E402
from tests.review3.r3helpers import clm, sv  # noqa: E402
from tests.test_remitwatch import remit  # noqa: E402

DOS = "20260401"
CODE = "77600"
WORDS = "We are not to chase these: another office bills them."
OWNER_PW = "OwnerSecret12345"
XHR = {"X-Requested-With": "remitwatch"}
PAYERS = (("ANTHEM", "ANTHM", 100, "Anthem / BCBS"), ("AETNA", "AETNA", 200, "Aetna"), ("HUMANA", "HUMAN", 300, "Humana"))
RULE = {"kind": "hide_rule", "op": "add", "payer_group": "*", "signal": "*", "code": CODE, "modifier": "*", "reason": "*",
        "actor": "Owner Test (owner's password)", "note": WORDS}


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    for k in ("VERCEL", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_LEDGER", "REMITWATCH_TODAY"):
        monkeypatch.delenv(k, raising=False)


# ------------------------------------------------------------------------------------------------- the invented files
def _who(pcn: str) -> str:
    """Each claim its own invented patient: one patient's claims of one day are one day of procedures, ranked together (K12)."""
    return f"ELM*P{pcn[2:9]}****MI*W{pcn[2:9]}"


def _paid(pcn: str, code: str, charge: str, allowed: str) -> str:
    co = f"{float(charge) - float(allowed):.2f}"
    return clm(pcn, "1", charge, allowed, sv(code, charge, allowed, 1, f"CAS*CO*45*{co}~", DOS, allowed=allowed), who=_who(pcn), dos=DOS)


def _files(payers=PAYERS) -> list[tuple]:
    """(payer, payer id, pay date, claims) per remittance: for each payer, twelve paid 77600s ($150 allowed) and twelve paid
    17311s ($500) for its usual rates, then four answers: a 77600 line denied, a whole claim denied with a 77600 and a 17311,
    a whole claim denied with a 77600 alone, and a 17311 line denied."""
    out = []
    for payer, pid, base, _grp in payers:
        claims = [_paid(f"CB{base + i:07d}C017", CODE, "400.00", "150.00") for i in range(12)]
        claims += [_paid(f"CB{base + 20 + i:07d}C017", "17311", "900.00", "500.00") for i in range(12)]
        out.append((payer, pid, "20260410", claims))
        b = [f"CB{base + n:07d}C017" for n in (50, 51, 52, 53)]
        out.append((payer, pid, "20260420", [
            clm(b[0], "1", "400.00", "0.00", sv(CODE, "400.00", "0.00", 1, "CAS*CO*50*400.00~", DOS), who=_who(b[0]), dos=DOS),
            clm(b[1], "4", "1300.00", "0.00", sv(CODE, "400.00", "0.00", 1, "CAS*CO*16*400.00~", DOS)
                + sv("17311", "900.00", "0.00", 1, "CAS*CO*16*900.00~", DOS), who=_who(b[1]), dos=DOS),
            clm(b[2], "4", "400.00", "0.00", sv(CODE, "400.00", "0.00", 1, "CAS*CO*16*400.00~", DOS), who=_who(b[2]), dos=DOS),
            clm(b[3], "1", "900.00", "0.00", sv("17311", "900.00", "0.00", 1, "CAS*CO*50*900.00~", DOS), who=_who(b[3]), dos=DOS)]))
    return out


def _world(tmp_path, kind: str) -> World:
    w = World(tmp_path, kind)
    for payer, pid, day, claims in _files():
        w.remit(claims, day, payer=payer, payer_id=pid)
    w.run("r1", today="2026-05-01")
    return w


def _by_pcn(w: World) -> dict[str, dict]:
    return {f"{r['patient_control_number']}|{r['signal']}": r for r in w.rows("COALESCE(stale,0)=0")}


def _ev(r: dict) -> dict:
    return json.loads(r.get("evidence") or "{}")


def _events(conn, fid: str) -> list[tuple]:
    return [tuple(x) for x in conn.execute("SELECT kind, from_status, to_status, actor, note FROM finding_events WHERE finding_id=? "
                                           "ORDER BY id", (fid,))]


def _add_rule(conn, at: str, **kw) -> None:
    actions.apply(conn, dict(RULE, at=at, **kw))
    conn.commit()


# ------------------------------------------------------------------------------------------------ the rule's shape
def test_a_rule_for_every_payer_names_its_codes_and_matches_by_them():
    r = ar.hide_rule("*", code=CODE)
    assert r["payer_group"] == "*" and ar.every_payer(r) and not ar.every_payer(ar.hide_rule("Aetna", code=CODE))
    assert ar.rule_codes(r) == frozenset({CODE}) and ar.rule_codes(ar.hide_rule("*", code="77600, 77610")) == frozenset({"77600", "77610"})
    line = {"signal": "DENIED_AUTH", "payer_group": "Aetna", "procedure_code": CODE, "line_key": "L1"}
    assert ar.hide_match(r, line) and ar.hide_match(r, dict(line, payer_group="Humana"))
    assert ar.hide_match(r, dict(line, procedure_code="77436", billed_code=CODE))         # billed 77600, answered under another code
    assert not ar.hide_match(r, dict(line, procedure_code="17311"))
    # a whole claim: the codes its money is on (its evidence), never only the code that names it
    claim = {"signal": "NO_ANSWER", "payer_group": "Aetna", "procedure_code": CODE, "line_key": None,
             "evidence": json.dumps({"codes": [CODE], "lines": [[CODE, "2026-04-01", 40000, 15000]]})}
    assert ar.hide_match(r, claim)                       # a claim nobody answered is chased too: never chased for 77600
    mixed = dict(claim, evidence=json.dumps({"codes": [CODE, "17311"], "lines": [[CODE, "2026-04-01", 40000, 15000],
                                                                              ["17311", "2026-04-01", 90000, 50000]]}))
    assert not ar.hide_match(r, mixed)
    assert ar.hide_match(r, {"signal": "MA_BELOW_MEDICARE", "payer_group": "Humana", "procedure_code": CODE, "line_key": None,
                             "evidence": json.dumps({"lines": 40, "payer_rate_cents": 12000})})      # a contract question on the code
    assert ar.hide_match(ar.hide_rule("*", code="G2211"), {"signal": "G2211_DENIED", "payer_group": "Aetna", "procedure_code": None})
    # money owed back is never the rule's: it hides only what the practice would chase
    assert not ar.hide_match(r, dict(claim, signal="CREDIT_BALANCE"))
    assert not ar.hide_match(r, dict(line, signal="REMIT_NOT_POSTED"))
    assert not ar.hide_match(r, dict(line, state_rule="credit_refund"))
    # a rule for every payer with no code hides nothing
    assert not ar.hide_match(ar.hide_rule("*"), line) and not ar.hide_match(ar.hide_rule("*", signal="DENIED_AUTH"), line)
    assert not ar.hide_match(ar.hide_rule("*", code="@radiation"), line)


# -------------------------------------------------------------------- the run: whole items let go, claims keep the rest
def test_the_rule_for_every_payer_lets_go_every_whole_77600_item_of_three_payers(tmp_path, kind):
    w = _world(tmp_path, kind)
    conn = w.store.conn
    before = _by_pcn(w)
    whole = [k for k, r in before.items() if r["procedure_code"] == CODE or _ev(r).get("codes") == [CODE]]
    assert len(whole) == 6 and {before[k]["payer_group"] for k in whole} == {g for *_x, g in PAYERS}
    _add_rule(conn, "2026-05-02T15:00:00+00:00")
    after = _by_pcn(w)
    for k in whole:                                      # let go now, by the rule, with the owner's words
        assert after[k]["status"] == "dismissed", k
        ev = _events(conn, after[k]["finding_id"])
        assert ev[-1][0] == "hidden" and ev[-1][3] == actions.HIDE_ACTOR and CODE in ev[-1][4] and WORDS in ev[-1][4], ev
    kept = [k for k in after if k not in whole]
    assert len(kept) == 6 and all(after[k]["status"] == "open" for k in kept)
    # every run after: let go items stay let go, their state says why; a new one of another payer is let go too
    w.remit([clm("CB0000460C017", "1", "400.00", "0.00", sv(CODE, "400.00", "0.00", 1, "CAS*CO*50*400.00~", DOS), dos=DOS)],
            "20260425", payer="CIGNA", payer_id="CIGNA")
    w.run("r2", today="2026-05-03")
    again = _by_pcn(w)
    for k in whole + ["CB0000460C017|DENIED_MEDICAL_NECESSITY"]:
        assert again[k]["status"] == "dismissed" and again[k]["work_state"] == "accepted", (k, again[k]["status"], again[k]["work_state"])
        # the state names the owner's rule, never the item's own payer (a payer's hide says "the rule for <payer>")
        basis = again[k]["state_basis"] or ""
        assert basis == f"Hidden by the rule for every payer: Not pursued, the owner's rule for code {CODE} from every payer: {WORDS}", basis
        assert again[k]["payer_group"] not in basis, basis
    assert again["CB0000460C017|DENIED_MEDICAL_NECESSITY"]["payer_group"] == "Cigna"
    for k in kept:
        assert again[k]["status"] == "open" and again[k]["work_state"] == "work_now", k


def test_a_run_whose_hide_pass_lets_an_item_go_passes_its_own_self_check(tmp_path, kind):
    """New 77600 items arrive with most weeks' remittances, and every run's hide pass (after the save) lets them go. The
    self-check that the Progress page's counts for the run equal the items ('counts_lists') must not fail for that: the run's
    snapshot is taken before its hide pass (the swing alarm counts the pass's let-go as a change after the run, as a
    person's), so the check counts what the pass moved where the snapshot saw it. Seen on the private copy: the check failed
    on the run right after the rule. A count that really differs still fails."""
    from remitwatch import selfcheck
    w = _world(tmp_path, kind)
    _add_rule(w.store.conn, "2026-05-02T15:00:00+00:00")
    w.remit([clm("CB0000460C017", "1", "400.00", "0.00", sv(CODE, "400.00", "0.00", 1, "CAS*CO*50*400.00~", DOS), dos=DOS)],
            "20260425", payer="CIGNA", payer_id="CIGNA")
    w.run("r2", today="2026-05-03")
    assert _by_pcn(w)["CB0000460C017|DENIED_MEDICAL_NECESSITY"]["status"] == "dismissed"      # let go by the run's hide pass
    got = {x["id"]: x for x in (w.meta("selfcheck:last") or {}).get("checks") or []}
    assert got["counts_lists"]["status"] != "fail", got["counts_lists"]
    assert selfcheck.check_counts_lists(w.store.conn, "2026-05-03", "r2")["status"] != "fail"
    # a snapshot that does not match the items is still caught
    w.store.conn.execute("UPDATE progress_snapshots SET n = n + 1 WHERE run_id='r2' AND category='denial' AND status='open'")
    w.store.conn.commit()
    assert selfcheck.check_counts_lists(w.store.conn, "2026-05-03", "r2")["status"] == "fail"
    w.store.close()


@pytest.mark.parametrize("today,once", [("2026-05-03", "open"), ("2029-05-03", "past its last day")], ids=["in time", "past its last day"])
def test_an_item_the_rule_lets_go_reads_so_from_its_first_run(tmp_path, kind, today, once):
    """An item made and hidden by the same run, whose last day to act had passed already, read "expired" until the next run changed it to "let go by
    the rule" (1 Jan 2027: the live version run a second time on its own result moved five such items). A second run changes nothing."""
    w = World(tmp_path, kind)
    conn = w.store.conn
    _add_rule(conn, "2026-05-02T15:00:00+00:00")
    w.remit([clm("CB0000460C017", "1", "400.00", "0.00", sv(CODE, "400.00", "0.00", 1, "CAS*CO*50*400.00~", DOS), dos=DOS)],
            "20260425", payer="CIGNA", payer_id="CIGNA")
    seen = []
    for run in ("r1", "r2"):
        w.run(run, today=today)
        f, = _by_pcn(w).values()
        seen.append((f["status"], f["work_state"], f["state_rule"]))
    assert seen == [("dismissed", "accepted", "hidden_rule")] * 2, (once, seen)
    w.store.close()


def test_a_claim_with_77600_and_17311_leaves_77600_out_and_keeps_17311s_money(tmp_path, kind):
    w = _world(tmp_path, kind)
    mixed = [k for k, r in _by_pcn(w).items() if r["signal"] == "CLAIM_DENIED_UNPAID" and len(_ev(r).get("codes") or []) == 2]
    assert len(mixed) == 3 and all(_by_pcn(w)[k]["shortfall_cents"] == 65000 for k in mixed)     # $150 + $500 before the rule
    _add_rule(w.store.conn, "2026-05-02T15:00:00+00:00")
    assert all(_by_pcn(w)[k]["status"] == "open" for k in mixed)      # not let go: it holds other money
    w.run("r2", today="2026-05-03")
    rows = _by_pcn(w)
    for k in mixed:
        r = rows[k]
        ev = _ev(r)
        assert (r["shortfall_cents"], r["expected_cents"]) == (50000, 50000), (k, r["shortfall_cents"])
        assert ev["codes"] == ["17311"] and ev["unpaid"] == [["17311", "2026-04-01"]], ev
        assert CODE not in (r["title"] or "")
        np = ev["not_pursued"]
        assert np["codes"] == [CODE] and np["cents"] == 15000 and np["lines"] == [[CODE, "2026-04-01", 15000]], np
        assert r["status"] == "open" and r["work_state"] == "work_now"
    # the 17311 line items of the same payers are untouched
    assert sorted(r["shortfall_cents"] for r in rows.values() if r["procedure_code"] == "17311" and r["line_key"]) == [50000] * 3
    # Show again: the next run gives the claims their 77600 back
    actions.apply(w.store.conn, dict(RULE, op="remove", at="2026-05-04T15:00:00+00:00"))
    w.store.conn.commit()
    w.run("r3", today="2026-05-05")
    rows = _by_pcn(w)
    assert all(rows[k]["shortfall_cents"] == 65000 and "not_pursued" not in _ev(rows[k]) for k in mixed)


def test_a_claim_no_payer_answered_with_77600_and_17311_is_chased_for_17311_alone(tmp_path, kind):
    """The never-answered pass (EMA's weekly exports, the 837s): a claim to Anthem with a 77600 ($400) and a 17311 ($900)
    that no payer answered is sized at Anthem's usual $150 + $500 before the rule; after it, at the 17311's $500, its
    evidence saying the 77600 was left out. A claim of a 77600 alone is let go whole."""
    from tests.test_837_sends import _remits
    from tests.test_features import claim, svc as svc_
    from tests.test_workable import ema
    store = Store(str(tmp_path / "s.sqlite")) if kind == "file" else Store(":memory:", compact=True)
    rates = [claim(500 + i, svc_(CODE, "400.00", "150.00", "150.00", "CAS*CO*45*250.00~")) for i in range(25)]
    rates += [claim(600 + i, svc_("17311", "900.00", "500.00", "500.00", "CAS*CO*45*400.00~")) for i in range(25)]
    _remits(store, tmp_path, rates, "20261110")
    ema(store.conn, "CB0000Z01C017", cpt=CODE, charges_cents=40000)
    ema(store.conn, "CB0000Z01C017", cpt="17311", charges_cents=90000)
    ema(store.conn, "CB0000Z02C017", cpt=CODE, charges_cents=40000)
    # a 77600 beside a post-operative visit billed at nothing: its money is wholly on the code
    ema(store.conn, "CB0000Z03C017", cpt=CODE, charges_cents=40000)
    ema(store.conn, "CB0000Z03C017", cpt="99024", charges_cents=0)
    store.conn.commit()

    def chased(run: str) -> dict:
        from remitwatch.detect import Detector
        Detector(store, run_id=run).run()
        return {r["patient_control_number"]: dict(r) for r in store.query(
            "SELECT * FROM findings WHERE signal IN ('NO_ANSWER','REJECTED_PRE_PAYER') AND COALESCE(stale,0)=0")}
    before = chased("t1")
    assert (before["CB0000Z01C017"]["shortfall_cents"], before["CB0000Z02C017"]["shortfall_cents"]) == (65000, 15000)
    _add_rule(store.conn, "2026-11-30T15:00:00+00:00")
    assert store.query("SELECT status FROM findings WHERE patient_control_number='CB0000Z02C017'")[0]["status"] == "dismissed"
    after = chased("t2")
    z1, z2 = after["CB0000Z01C017"], after["CB0000Z02C017"]
    ev = _ev(z1)
    assert (z1["shortfall_cents"], z1["procedure_code"], ev["codes"]) == (50000, "17311", ["17311"]), (z1["shortfall_cents"], ev)
    assert [ln[0] for ln in ev["lines"]] == ["17311"] and CODE not in z1["title"]
    assert ev["not_pursued"] == {"codes": [CODE], "cents": 15000, "lines": [[CODE, "2026-09-14", 15000]]}
    assert z1["status"] == "open" and z2["status"] == "dismissed" and z2["shortfall_cents"] == 15000
    # the claim whose other line is nothing lists the code's line alone and is let go by the rule (never left in Work now
    # with the code's money because a $0 line beside it is not the code)
    z3 = after["CB0000Z03C017"]
    assert before["CB0000Z03C017"]["shortfall_cents"] == 15000 and before["CB0000Z03C017"]["status"] == "open"
    assert z3["status"] == "dismissed" and _ev(z3)["codes"] == [CODE] and "not_pursued" not in _ev(z3), (z3["status"], _ev(z3))
    assert _events(store.conn, z3["finding_id"])[-1][0] == "hidden"
    store.close()


def test_a_whole_claim_whose_other_line_is_nothing_to_appeal_is_let_go_whole(tmp_path, kind):
    """A whole claim denied with a 77600 and a G2211 (nothing to appeal on its own, as on a line: run_claim_rules' trivial
    codes) has its money wholly on 77600: the next analysis lists its 77600 alone and the rule lets it go. Never a claim of
    the G2211 alone, with no money, left in Work now."""
    w = World(tmp_path, kind)
    w.remit([_paid(f"CB{700 + i:07d}C017", CODE, "400.00", "150.00") for i in range(12)], "20260410")
    pcn = "CB0000760C017"
    w.remit([clm(pcn, "4", "430.00", "0.00", sv(CODE, "400.00", "0.00", 1, "CAS*CO*16*400.00~", DOS)
                 + sv("G2211", "30.00", "0.00", 1, "CAS*CO*16*30.00~", DOS), dos=DOS)], "20260420")
    w.run("r1", today="2026-05-01")
    item = _by_pcn(w)[f"{pcn}|CLAIM_DENIED_UNPAID"]
    assert item["status"] == "open" and set(_ev(item)["codes"]) == {CODE, "G2211"}, _ev(item)
    _add_rule(w.store.conn, "2026-05-02T15:00:00+00:00")
    w.run("r2", today="2026-05-03")
    mine = [r for r in w.rows("COALESCE(stale,0)=0") if r["patient_control_number"] == pcn]
    assert [(r["signal"], r["status"]) for r in mine] == [("CLAIM_DENIED_UNPAID", "dismissed")], \
        [(r["signal"], r["status"], r["shortfall_cents"], r["title"]) for r in mine]
    ev = _ev(mine[0])
    assert ev["codes"] == [CODE] and ev["unpaid"] == [[CODE, "2026-04-01"]] and "not_pursued" not in ev, ev
    assert mine[0]["shortfall_cents"] == 15000 and mine[0]["work_state"] == "accepted"
    assert _events(w.store.conn, mine[0]["finding_id"])[-1][0] == "hidden"


# ------------------------------------------------------------------- the owner's work: contract questions
def test_a_clinicians_rate_gap_leaves_77600_out_of_its_codes_and_dollars(tmp_path, kind):
    """A clinician's discount no rule explains (PROVIDER_RATE_GAP, a contract question for the owner) on a biopsy and on
    77600: once the rule is made, the next analysis leaves 77600 out of its per-code table, its claims and its dollars, and
    says what was left out; it stays listed for the biopsies. Show again gives it its 77600s back."""
    from tests.test_sizes_and_rates import DOC, DOC2, World as RateWorld, clean, medicare_em
    w = RateWorld(tmp_path, kind)
    w.remit(medicare_em(1, 25, DOC, "127.80", "1*DOCTOR*ONE") + medicare_em(40, 25, DOC2, "127.80", "1*DOCTOR*TWO"),
            "20260301", payer="KY MEDICARE", payer_id="15102")
    w.remit(clean(100, 25, "11102", "150.00", "112.74") + clean(200, 12, "11102", "150.00", "90.99", npi=DOC2, prov="1*DOCTOR*TWO")
            + clean(300, 25, CODE, "400.00", "150.00") + clean(400, 12, CODE, "400.00", "120.00", npi=DOC2, prov="1*DOCTOR*TWO"),
            "20260601")
    w.run()
    gap = w.one("signal='PROVIDER_RATE_GAP'")
    both = 12 * (11274 - 9099) + 12 * (15000 - 12000)
    assert set(gap["ev"]["codes"]) == {"11102", CODE} and gap["shortfall_cents"] == both, (gap["ev"]["codes"], gap["shortfall_cents"])
    _add_rule(w.store.conn, "2026-06-02T15:00:00+00:00")
    assert w.one("signal='PROVIDER_RATE_GAP'")["status"] == "open"         # it holds the biopsies' money too
    w.run()
    gap = w.one("signal='PROVIDER_RATE_GAP'")
    assert list(gap["ev"]["codes"]) == ["11102"] and gap["ev"]["lines"] == 12, gap["ev"]["codes"]
    assert gap["shortfall_cents"] == 12 * (11274 - 9099) and gap["status"] == "open" and gap["work_state"] == "work_now"
    assert len(gap["ev"]["claims"]) == 12 and len(gap["ev"]["line_keys"]) == 12 and CODE not in gap["title"]
    np = gap["ev"]["not_pursued"]
    assert np["codes"] == [CODE] and np["cents"] == 12 * 3000 and len(np["lines"]) == 12, np
    actions.apply(w.store.conn, dict(RULE, op="remove", at="2026-06-03T15:00:00+00:00"))
    w.store.conn.commit()
    w.run()
    gap = w.one("signal='PROVIDER_RATE_GAP'")
    assert set(gap["ev"]["codes"]) == {"11102", CODE} and gap["shortfall_cents"] == both and "not_pursued" not in gap["ev"]
    w.store.close()


def test_a_payers_multiple_procedure_question_leaves_the_rules_codes_out_of_its_dollars(tmp_path, kind):
    """MPPR_POLICY (a payer's routine share for third and later procedures below 50 percent: a contract question) counts
    each such procedure up to half the payer's usual rate. A code the owner's rule names (here a destruction, 17000: a rule
    may name any code) is left out of its codes and dollars and said apart; with only such lines it lists them alone, so the
    rule lets it go."""
    from remitwatch.detect import Detector
    store = _store(tmp_path, kind)
    det = Detector(store, run_id="m1", today="2026-12-01")

    def line(i: int, code: str, allowed: int, grp: str = "Aetna") -> dict:
        return {"line_key": f"L{i}", "payer_group": grp, "surg_rank": 3, "procedure_code": code, "claim_status_code": "1",
                "paid_cents": allowed, "allowed_cents": allowed, "service_date": "2026-10-01"}
    det.lines = [line(1, "11102", 2000), line(2, "11102", 2500), line(3, "17000", 1000), line(4, "11102", 9000),
                 line(5, "17000", 1500, "Humana")]
    det.usual_rate = lambda l, code: ({"11102": 10000, "17000": 6000}[code], "the payer's rate", {"n": 20})
    assert det._mppr_policy_gap("Aetna") == ((5000 - 2000) + (5000 - 2500) + (3000 - 1000), ["11102", "17000"], 3, None)
    actions.apply(store.conn, dict(RULE, code="17000", at="2026-11-30T15:00:00+00:00"))
    store.conn.commit()
    det = Detector(store, run_id="m2", today="2026-12-01")
    det.lines = [line(1, "11102", 2000), line(2, "11102", 2500), line(3, "17000", 1000), line(4, "11102", 9000),
                 line(5, "17000", 1500, "Humana")]
    det.usual_rate = lambda l, code: ({"11102": 10000, "17000": 6000}[code], "the payer's rate", {"n": 20})
    assert det._mppr_policy_gap("Aetna") == (5500, ["11102"], 2, {"codes": ["17000"], "cents": 2000, "lines": 1})
    # a payer whose short procedures are all the rule's: listed on them alone (the rule lets it go whole)
    assert det._mppr_policy_gap("Humana") == (1500, ["17000"], 1, None)
    assert ar.hide_match(ar.hide_rule("*", code="17000"), {"signal": "MPPR_POLICY", "line_key": None,
                                                         "evidence": json.dumps({"codes": ["17000"], "lines": 40})})
    store.close()


def _c7_store(tmp_path, monkeypatch):
    """A file store and a posting ledger as EMA's checks read them (C7 reads EMA's Production report, which only the server
    reads), and a builder of one line EMA posted as a contractual write-off."""
    from remitwatch import ema_checks as ec, ema_ledger as el, ema_reports as er
    from tests import ema_fixtures as F
    from tests.test_ema_checks import SALT_HEX, adj, charge
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    ec._LAST_POST.clear()
    store = Store(str(tmp_path / "store.sqlite"))
    er.ensure_schema(store.conn)
    store.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (SALT_HEX,))
    store.conn.commit()
    ledger = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))

    def posted(link: int, code: str, dollars: float, reason: str, i: int, charged: float | None = None) -> list:
        return [charge(F.link_no(link), cpt=code, amount=dollars if charged is None else charged, patient=i % 4),
                adj(F.link_no(link), reason, dollars, cpt=code, patient=i % 4, contractual=True)]
    return store, ledger, posted


def test_a_reason_ema_posts_as_contractual_leaves_77600_out_of_its_codes_and_dollars(tmp_path, monkeypatch):
    """C7 (EMA_DENIAL_AS_CONTRACTUAL: a payer's denial reason EMA posts as contractual, one item per payer, reason and year,
    a question for the owner's write-off policy) reads EMA's Production report, which only the server reads (the file store
    here). A reason whose lines hold 77600 among other codes leaves 77600 out of its per-code table and dollars and says
    what was left out; C7's totals say the 77600 dollars apart, so none drops. A reason wholly on 77600 lists 77600 alone,
    so the rule lets it go. One with a G2211 beside its 77600s stays listed for the G2211 (C7 lists a reason on G2211
    alone: its write-offs are something to decide on, whatever the amount)."""
    from remitwatch import ema_checks as ec
    from tests.test_ema_checks import BCBS, TODAY, denial_world
    store, ledger, posted = _c7_store(tmp_path, monkeypatch)
    rows = []
    for i in range(10):
        rows += posted(10 + i, CODE, 400, "CO-97", i) + posted(30 + i, "17311", 900, "CO-97", i)    # 77600 among 17311s
        rows += posted(50 + i, CODE, 400, "CO-50", i) + posted(70 + i, CODE, 400, "CO-16", i)       # 77600 beside a G2211; alone
    rows += posted(60, "G2211", 50, "CO-50", 0)
    denial_world(store, ledger, tmp_path, rows)
    by = {it["key_parts"][1]: it for it in ec.denial_as_contractual(store.conn, today=TODAY)}
    assert sorted(by) == ["CO-16", "CO-50", "CO-97"] and by["CO-97"]["evidence"]["codes"] == ["17311", CODE]
    by = {it["key_parts"][1]: it for it in ec.denial_as_contractual(store.conn, today=TODAY, skip_codes={CODE})}
    assert sorted(by) == ["CO-16", "CO-50", "CO-97"] and all(it["key_parts"][0] == BCBS for it in by.values())
    rule = ar.hide_rule("*", code=CODE)

    def covered(ev: dict) -> bool:
        return ar.hide_match(rule, {"signal": "EMA_DENIAL_AS_CONTRACTUAL", "line_key": None, "evidence": json.dumps(ev)})
    ev = by["CO-97"]["evidence"]
    assert ev["codes"] == ["17311"] and ev["top_codes"] == [["17311", 900000]] and ev["written_off_cents"] == 900000, ev
    assert ev["lines"] == 10 and ev["not_pursued"] == {"codes": [CODE], "cents": 400000, "lines": 10} and not covered(ev)
    ev = by["CO-50"]["evidence"]                # the G2211's $50 is left: listed for it, its 77600s left out
    assert ev["codes"] == ["G2211"] and ev["written_off_cents"] == 5000 and ev["lines"] == 1, ev
    assert ev["not_pursued"] == {"codes": [CODE], "cents": 400000, "lines": 10} and not covered(ev), ev
    ev = by["CO-16"]["evidence"]                # wholly the rule's: listed on 77600 alone, nothing left out
    assert ev["codes"] == [CODE] and ev["written_off_cents"] == 400000 and ev["lines"] == 10, ev
    assert "not_pursued" not in ev and covered(ev)
    meta = json.loads(store.conn.execute("SELECT value FROM meta WHERE key=?", (ec.C7_KEY,)).fetchone()[0])
    assert meta["not_pursued_cents"] == 3 * 400000 and meta["cents"] == 900000 + 5000, meta
    ledger.close()
    store.close()


def test_a_reason_ema_posts_as_contractual_is_let_go_only_when_nothing_but_77600_is_left(tmp_path, monkeypatch):
    """The rule leaves out only its own codes, and lets a reason go whole only when nothing else is left (the independent
    check's case: a reason's G2211 write-offs, $9,104.50 on the private copy, went with its 77600s). C7 lists a reason on
    G2211 alone, so a reason's G2211, 99024 or token-charge write-offs beside its 77600s are something left: it stays
    listed for them, its 77600s left out of its codes and dollars, and the rule does not cover it. Only a reason where no
    other code holds a written-off dollar (no other line, or a write-off and its reversal on another line) lists 77600 alone
    and is let go; judged code by code, so a reversal on a 17311 never cancels a G2211's write-off. Every dollar of C7's
    totals is either listed or said apart as not pursued."""
    from remitwatch import ema_checks as ec
    from tests.test_ema_checks import TODAY, denial_world
    store, ledger, posted = _c7_store(tmp_path, monkeypatch)
    rows = []
    for i in range(10):
        rows += posted(100 + i, CODE, 400, "CO-50", i) + posted(120 + i, "G2211", 150, "CO-50", i)   # 77600 beside G2211s
        rows += posted(140 + i, "G2211", 150, "CO-18", i)                                           # G2211 alone
        rows += posted(160 + i, CODE, 400, "CO-11", i)                                              # 77600 beside cents
        rows += posted(180 + i, CODE, 400, "CO-4", i)                                               # 77600, a G2211 reversed
        rows += posted(200 + i, CODE, 400, "CO-16", i)                                              # 77600 alone
        rows += posted(220 + i, CODE, 400, "CO-96", i)                                              # 77600, a G2211, a reversal
    rows += posted(170, "99024", 0.11, "CO-11", 0, charged=0)            # a post-op visit billed at nothing, $0.11 written off
    for i in range(3):
        rows += posted(171 + i, "J3590", 1, "CO-11", i, charged=1)        # token drug lines, $1 each
    rows += posted(190, "G2211", 150, "CO-4", 0) + posted(191, "G2211", -150, "CO-4", 1, charged=150)   # reversed on another line
    # a G2211 written off beside a 17311's reversal on another line: the reason's other lines net below zero, the G2211's do not
    rows += posted(240, "G2211", 150, "CO-96", 0) + posted(241, "17311", -300, "CO-96", 1, charged=900)
    denial_world(store, ledger, tmp_path, rows)
    by = {it["key_parts"][1]: it for it in ec.denial_as_contractual(store.conn, today=TODAY, skip_codes={CODE})}
    assert sorted(by) == ["CO-11", "CO-16", "CO-18", "CO-4", "CO-50", "CO-96"], sorted(by)
    rule = ar.hide_rule("*", code=CODE)

    def covered(ev: dict) -> bool:
        return ar.hide_match(rule, {"signal": "EMA_DENIAL_AS_CONTRACTUAL", "line_key": None, "evidence": json.dumps(ev)})
    left_out = {"codes": [CODE], "cents": 400000, "lines": 10}
    ev = by["CO-50"]["evidence"]                # the independent check's case: its G2211s are listed, its 77600s left out
    assert (ev["codes"], ev["top_codes"], ev["written_off_cents"], ev["lines"]) == (["G2211"], [["G2211", 150000]], 150000, 10), ev
    assert ev["not_pursued"] == left_out and not covered(ev), ev
    assert CODE not in by["CO-50"]["title"] and "$1,500.00 on 10 lines" in by["CO-50"]["title"], by["CO-50"]["title"]
    ev = by["CO-18"]["evidence"]                # the same G2211s with no 77600: C7 lists them (they are work, not nothing)
    assert (ev["codes"], ev["written_off_cents"], ev["lines"]) == (["G2211"], 150000, 10) and "not_pursued" not in ev, ev
    ev = by["CO-11"]["evidence"]                # cents on a post-op visit and token charges are left too: listed for them
    assert (ev["codes"], ev["written_off_cents"], ev["lines"]) == (["99024", "J3590"], 311, 4), ev
    assert ev["not_pursued"] == left_out and not covered(ev), ev
    ev = by["CO-96"]["evidence"]                # the G2211's $150 is left, whatever the 17311's reversal: listed, code by code
    assert (ev["codes"], ev["written_off_cents"], ev["lines"]) == (["17311", "G2211"], 15000 - 30000, 2), ev
    assert ev["not_pursued"] == left_out and not covered(ev), ev
    for reason in ("CO-4", "CO-16"):            # nothing left beside the 77600s: listed on them alone, the rule's whole
        ev = by[reason]["evidence"]
        assert (ev["codes"], ev["written_off_cents"], ev["lines"]) == ([CODE], 400000, 10), (reason, ev)
        assert "not_pursued" not in ev and covered(ev), (reason, ev)
    meta = json.loads(store.conn.execute("SELECT value FROM meta WHERE key=?", (ec.C7_KEY,)).fetchone()[0])
    assert meta["not_pursued_cents"] == 5 * 400000 and meta["cents"] == 150000 + 150000 + 311 + 0 + (15000 - 30000), meta
    ledger.close()
    store.close()


def _wiring_env(monkeypatch) -> None:
    """What tests/test_ema_wiring.py's runs expect (a strict run: an EMA step that fails fails the test)."""
    from remitwatch import ema_checks as ec, ema_reports as er
    from tests import ema_fixtures as F
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_EMA_STRICT", "1")
    for k in ("REMITWATCH_EMA_CLAIM_URL", "REMITWATCH_EMA_PAYER_ALIASES", "REMITWATCH_EMA_REPORT_KEEP", "REMITWATCH_EMA_CLOSES"):
        monkeypatch.delenv(k, raising=False)
    ec._LAST_POST.clear()


def test_a_run_keeps_a_reasons_g2211s_listed_and_lists_again_a_reason_that_gains_other_money(tmp_path, monkeypatch):
    """The whole run (EMA's Production report through the posting ledger, the analysis, its save and its hide pass) on the
    server's store (C7 reads Production, which only the server reads). After the rule, a reason with $1,500 of G2211
    write-offs beside its 77600s stays in Work now for the G2211s, and a reason wholly on 77600 is let go. A later export
    posts G2211 write-offs under the reason the rule let go, in the same year: the rule lets go only what is wholly on its
    codes, so the next run lists that reason again for them, and its history and the decision log say why."""
    import datetime as dt

    from remitwatch import ema_ledger as el, story
    from tests import ema_fixtures as F, test_ema_wiring as W
    _wiring_env(monkeypatch)
    store = W._new_store(str(tmp_path / "store.sqlite"))
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))

    def posted(link: int, code: str, dollars: int, reason: str, i: int, on=None) -> list:
        when = {"posted": on} if on else {}
        return [W.charge(F.link_no(link), cpt=code, amount=dollars, patient=i % 4, **when),
                W.adj(F.link_no(link), reason, dollars, cpt=code, patient=i % 4, contractual=True, **when)]
    rows = []
    for i in range(10):
        rows += posted(100 + i, CODE, 400, "CO-50", i) + posted(120 + i, "G2211", 150, "CO-50", i) + posted(140 + i, CODE, 400, "CO-16", i)
    W.denial_world(store, lg, tmp_path, rows)
    W.run(store)

    def c7() -> dict[str, dict]:
        return {_ev(r)["reason"]: r for r in W.items(store, "signal='EMA_DENIAL_AS_CONTRACTUAL' AND COALESCE(stale,0)=0")}
    assert {k: r["status"] for k, r in c7().items()} == {"CO-50": "open", "CO-16": "open"}
    _add_rule(store.conn, "2026-05-03T15:00:00+00:00")
    assert {k: r["status"] for k, r in c7().items()} == {"CO-50": "open", "CO-16": "dismissed"}    # wholly 77600: at once
    W.run(store)
    got = c7()
    kept, ev = got["CO-50"], _ev(got["CO-50"])
    assert (kept["status"], kept["work_state"]) == ("open", "work_now"), (kept["status"], kept["work_state"], ev.get("codes"))
    assert (ev["codes"], ev["written_off_cents"], ev["lines"]) == (["G2211"], 150000, 10), ev
    assert ev["not_pursued"] == {"codes": [CODE], "cents": 400000, "lines": 10}, ev
    assert (got["CO-16"]["status"], got["CO-16"]["work_state"]) == ("dismissed", "accepted")
    let_go = got["CO-16"]["finding_id"]
    assert let_go in actions.owner_rule_ids(store.conn) and kept["finding_id"] not in actions.owner_rule_ids(store.conn)
    assert [e[0] for e in _events(store.conn, let_go)] == ["hidden"]      # a run that finds nothing new writes nothing to it
    # a later export: G2211 write-offs under the reason the rule let go, posted in May of the same year
    later = []
    for i in range(10):
        later += posted(160 + i, "G2211", 150, "CO-16", i, on=dt.date(2026, 5, 2))
    W.load(store, lg, tmp_path, later)
    W.run(store)
    back = c7()["CO-16"]
    ev = _ev(back)
    assert back["finding_id"] == let_go
    assert (back["status"], back["work_state"]) == ("open", "work_now"), (back["status"], back["work_state"], ev.get("codes"))
    assert (ev["codes"], ev["written_off_cents"], ev["lines"]) == (["G2211"], 150000, 10), ev
    assert ev["not_pursued"] == {"codes": [CODE], "cents": 400000, "lines": 10}, ev
    last = _events(store.conn, let_go)[-1]
    assert last[:4] == ("reopened", "dismissed", "open", "system") and last[4] == actions.owner_rule_back_note(CODE), last
    assert let_go not in actions.owner_rule_ids(store.conn)          # no longer on the owner's line in the counts
    run = store.conn.execute("SELECT run_id FROM detection_runs ORDER BY finished_at DESC, rowid DESC LIMIT 1").fetchone()[0]
    rules = [tuple(r) for r in store.conn.execute("SELECT kind, rule FROM item_decisions WHERE finding_id=? AND run_id=?", (let_go, run))]
    assert ("reopened", actions.OWNER_RULE_BACK_RULE) in rules, rules
    texts = [r.get("text") for r in story.explain(store.conn, let_go, today=W.TODAY)["story"]["rows"]]
    assert actions.owner_rule_back_note(CODE) in texts, texts
    W.run(store)                                                      # and the run after leaves it listed, once
    assert c7()["CO-16"]["status"] == "open" and [e[0] for e in _events(store.conn, let_go)] == ["hidden", "reopened"]
    lg.close()
    store.close()


def test_an_item_the_rule_let_go_is_listed_again_when_it_gains_money_on_another_code(tmp_path, kind):
    """The rule lets an item go only while its money is wholly on its codes, every run after too. A claim no payer answered,
    of a 77600 alone, is let go; EMA's next weekly export adds a 17311 to the same claim (a charge entered late): the next run
    lists it again (To do, in Work now) for the 17311 alone, its 77600 left out, its history and the decision log saying
    why. A person's own decision after the rule stands: a biller's own Let go of the same kind of claim is kept. Both store
    kinds (the server's file store and the compact image the serverless cycle holds)."""
    from remitwatch.detect import Detector
    from tests.test_837_sends import _remits
    from tests.test_features import claim, svc as svc_
    from tests.test_workable import ema
    store = Store(str(tmp_path / "s.sqlite")) if kind == "file" else Store(":memory:", compact=True)
    rates = [claim(500 + i, svc_(CODE, "400.00", "150.00", "150.00", "CAS*CO*45*250.00~")) for i in range(25)]
    rates += [claim(600 + i, svc_("17311", "900.00", "500.00", "500.00", "CAS*CO*45*400.00~")) for i in range(25)]
    _remits(store, tmp_path, rates, "20261110")
    mine, theirs = "CB0000Z05C017", "CB0000Z06C017"
    for pcn in (mine, theirs):
        ema(store.conn, pcn, cpt=CODE, charges_cents=40000)
    store.conn.commit()

    def chased(run: str) -> dict:
        Detector(store, run_id=run).run()
        return {r["patient_control_number"]: dict(r) for r in store.query(
            "SELECT * FROM findings WHERE signal IN ('NO_ANSWER','REJECTED_PRE_PAYER') AND COALESCE(stale,0)=0")}
    before = chased("t1")
    assert [(before[p]["status"], before[p]["shortfall_cents"]) for p in (mine, theirs)] == [("open", 15000)] * 2
    _add_rule(store.conn, "2026-11-30T15:00:00+00:00")
    assert [r["status"] for r in chased("t2").values()] == ["dismissed"] * 2          # the run after keeps them let go
    for pcn in (mine, theirs):                  # and writes nothing to their history: nothing new holds other money
        assert [e[0] for e in _events(store.conn, before[pcn]["finding_id"])] == ["hidden"], pcn
    assert actions.apply_status(store.conn, before[theirs]["finding_id"], "dismissed", notes="Checked: billed by another office",
                                actor="Biller Test", at="2026-11-30T16:00:00+00:00", seen="dismissed")
    store.conn.commit()
    for pcn in (mine, theirs):
        ema(store.conn, pcn, cpt="17311", charges_cents=90000)        # a charge entered late on the same claim
    store.conn.commit()
    after = chased("t3")
    z, ev = after[mine], _ev(after[mine])
    assert z["finding_id"] == before[mine]["finding_id"]
    assert (z["status"], z["work_state"], z["shortfall_cents"]) == ("open", "work_now", 50000), (z["status"], z["work_state"], z["shortfall_cents"])
    assert ev["codes"] == ["17311"] and ev["not_pursued"] == {"codes": [CODE], "cents": 15000, "lines": [[CODE, "2026-09-14", 15000]]}, ev
    last = _events(store.conn, z["finding_id"])[-1]
    assert last[:4] == ("reopened", "dismissed", "open", "system") and last[4] == actions.owner_rule_back_note(CODE), last
    when = store.conn.execute("SELECT at FROM finding_events WHERE finding_id=? AND kind='reopened'", (z["finding_id"],)).fetchone()[0]
    assert z["status_changed_at"] == when, (z["status_changed_at"], when)
    got = [tuple(r) for r in store.conn.execute("SELECT kind, rule FROM item_decisions WHERE finding_id=? AND run_id='t3'",
                                                 (z["finding_id"],))]
    assert ("reopened", actions.OWNER_RULE_BACK_RULE) in got, got
    assert z["finding_id"] not in actions.owner_rule_ids(store.conn)
    from remitwatch import story
    ex = story.explain(store.conn, z["finding_id"], today="2026-12-01")
    assert actions.owner_rule_back_note(CODE) in [r.get("text") for r in ex["story"]["rows"]], [r.get("text") for r in ex["story"]["rows"]]
    assert (ex["state"]["work_state"], ex["state"]["rule"]) != ("accepted", "hidden_rule"), ex["state"]
    # the person's own Let go stands, though the claim holds a 17311 now too
    t = after[theirs]
    assert (t["status"], t["work_state"], t["state_rule"]) == ("dismissed", "accepted", "person_let_go"), (t["status"], t["state_rule"])
    again = chased("t4")                                              # the run after changes neither
    assert (again[mine]["status"], again[theirs]["status"]) == ("open", "dismissed")
    assert [e[0] for e in _events(store.conn, z["finding_id"])] == ["hidden", "reopened"]
    store.close()


def test_the_contract_levers_leave_77600_out_of_each_payers_lines_and_dollars(tmp_path, kind):
    """Bigger wins and Contracts compare each payer's office rates with Medicare's over a year of volume, in dollars (a
    contract question for the owner): a code the owner's rule names is left out of the lines and the dollars."""
    from remitwatch import insights
    store = _store(tmp_path, kind)
    c = store.conn
    for code, mode, med in ((CODE, 10000, 15000), ("99214", 9000, 10000)):
        c.execute("""INSERT INTO payer_rates (payer_group, payer_kind, year, code, tier, mode_cents, n, medicare_cents, pos_class)
                     VALUES ('Aetna', 'commercial', '2025', ?, 'physician', ?, 50, ?, 'office')""", (code, mode, med))
        c.execute("""INSERT INTO exposure (month, payer_group, payer_kind, npi, tier, code, pos_class, plan, lines)
                     VALUES ('2025-06', 'Aetna', 'commercial', '1', 'physician', ?, 'office', '', 300)""", (code,))
    c.commit()
    got = insights.contract_levers(c, "2026-06-01")["payers"]
    assert [(p["lines"], p["gap_cents"]) for p in got] == [(600, 300 * 5000 + 300 * 1000)], got
    _add_rule(c, "2026-11-30T15:00:00+00:00")
    got = insights.contract_levers(c, "2026-06-01")["payers"]
    assert [(p["lines"], p["gap_cents"], p["pct_of_medicare"]) for p in got] == [(300, 300 * 1000, 0.9)], got
    store.close()


def test_the_report_checks_claims_and_emas_denials_leave_77600_out(tmp_path, kind):
    """EMA's report checks (a claim EMA shows never sent or rejected, one Production shows no payer answered) and the
    denials only EMA saw carry their lines in their evidence: the lines of the owner's codes leave a claim that holds other
    money, with their own amounts; a claim wholly on them, or whose other lines are nothing (a token charge), is kept whole
    (the rule lets it go after the save)."""
    from remitwatch.detect import Detector
    store = _store(tmp_path, kind)
    _add_rule(store.conn, "2026-11-30T15:00:00+00:00")
    det = Detector(store, run_id="u1", today="2026-12-01")
    assert det.owner_codes == frozenset({CODE})
    claim = {"patient_control_number": "CB0000Y01C017", "payer_group": "Aetna", "payer_kind": "commercial", "procedure_code": "17311",
             "charge_cents": 130000, "service_date": "2026-09-14"}
    denied = {"signal": "EMA_DENIED", "title": "Denied in EMA (CO-50: medical necessity), no remittance on file: 17311, 77600 on 2026-09-14",
              "claim": claim, "expected_cents": 65000, "shortfall_cents": 65000,
              "evidence": {"lines": [[CODE, "2026-09-14", 40000, "CO-50", "2026-10-01", 0], ["17311", "2026-09-14", 90000, "CO-50", "2026-10-01", 0]],
                           "line_expected": [15000, 50000]}}
    got = det._owner_split_proto(denied)
    assert (got["expected_cents"], got["shortfall_cents"]) == (50000, 50000)
    assert got["evidence"]["lines"] == [["17311", "2026-09-14", 90000, "CO-50", "2026-10-01", 0]]
    assert got["evidence"]["line_expected"] == [50000]
    assert got["evidence"]["not_pursued"] == {"codes": [CODE], "cents": 15000, "lines": [[CODE, "2026-09-14", 15000]]}
    assert got["claim"]["charge_cents"] == 90000 and got["claim"]["procedure_code"] == "17311"
    assert got["title"].endswith("no remittance on file: 17311 on 2026-09-14"), got["title"]
    # a denial that took a part of each line: the 17311 keeps what it asks for ($386) and what it should bring in all ($650), and
    # the 77600 leaves with both of its own
    part = dict(denied, expected_cents=80000, shortfall_cents=53600,
                evidence=dict(denied["evidence"], line_expected=[15000, 38600], line_worth=[15000, 65000]))
    got = det._owner_split_proto(part)
    assert (got["expected_cents"], got["shortfall_cents"]) == (65000, 38600), got
    assert (got["evidence"]["line_expected"], got["evidence"]["line_worth"]) == ([38600], [65000]), got["evidence"]
    assert got["evidence"]["not_pursued"]["cents"] == 15000
    unsent = {"signal": "NOT_SENT", "title": "Never left EMA: Batched for Printing since 2026-09-15: 17311, 77600", "claim": dict(claim),
              "expected_cents": None, "shortfall_cents": None,
              "evidence": {"codes": ["17311", CODE], "lines": [["17311", "2026-09-14", 90000], [CODE, "2026-09-14", 40000]],
                           "balance_cents": 130000}}
    got = det._owner_split_proto(unsent)
    assert got["evidence"]["codes"] == ["17311"] and got["evidence"]["lines"] == [["17311", "2026-09-14", 90000]]
    assert got["evidence"]["balance_cents"] == 90000 and got["title"].endswith(": 17311")
    assert got["evidence"]["not_pursued"]["codes"] == [CODE]
    whole = dict(unsent, evidence={"codes": [CODE], "lines": [[CODE, "2026-09-14", 40000]], "balance_cents": 40000})
    assert det._owner_split_proto(whole) is whole
    # a claim whose other line is nothing (a token charge) is wholly on the code: it lists the code's lines alone, so the
    # rule lets it go after the save (kept whole, it would list 99024 too, which the rule never covers: it would stay in
    # Work now with the code's money)
    token = dict(unsent, title="Never left EMA: Batched for Printing since 2026-09-15: 77600, 99024",
                 evidence={"codes": [CODE, "99024"], "lines": [[CODE, "2026-09-14", 40000], ["99024", "2026-09-14", 1]],
                           "balance_cents": 40001})
    got = det._owner_split_proto(token)
    assert got["evidence"]["codes"] == [CODE] and got["evidence"]["lines"] == [[CODE, "2026-09-14", 40000]], got["evidence"]
    assert "not_pursued" not in got["evidence"] and got["evidence"]["balance_cents"] == 40000
    assert got["title"].endswith(f"since 2026-09-15: {CODE}") and got["claim"]["charge_cents"] == 40000, got["title"]
    rule = ar.hide_rule("*", code=CODE)
    assert ar.hide_match(rule, {"signal": "NOT_SENT", "line_key": None, "evidence": json.dumps(got["evidence"])})
    assert not ar.hide_match(rule, {"signal": "NOT_SENT", "line_key": None, "evidence": json.dumps(token["evidence"])})
    # the generic split: a dict of services or a list, the lines of the owner's codes out with their own amounts
    kept, left = det._owner_split({(CODE, "2026-09-14"): [1, 15000], ("17311", "2026-09-14"): [1, 50000]}, lambda k: k[0],
                                  lambda k, v: (k[0], k[1], v[1]))
    assert kept == {("17311", "2026-09-14"): [1, 50000]} and left["cents"] == 15000
    alone = [(CODE, 1)]
    assert det._owner_split(alone, lambda x: x[0], lambda x: (x[0], None, 0)) == (alone, None)
    assert det._owner_split(alone, lambda x: x[0], lambda x: (x[0], None, 0))[0] is alone       # unchanged: the very list
    # a claim whose other lines are all nothing (here a $0 post-op visit) lists the code's lines alone: nothing left out
    got = det._owner_split([(CODE, "2026-09-14", 40000), ("99024", "2026-09-14", 0)], lambda x: x[0],
                           lambda x: (x[0], x[1], 15000), money=lambda x, _v: x[2] >= 100)
    assert got == ([(CODE, "2026-09-14", 40000)], None), got
    # the analysis wires it: each report check's claim goes through the split on its way to an item (_emit_proto), and C7 is
    # asked for its reasons without the rule's codes (run_ema_contractual)
    seen: dict = {}
    det._emit = lambda *a, **k: seen.update(args=a, kw=k)        # noqa: E731  (what the item would be made of)
    det._emit_proto(dict(denied, category="denial", severity="medium", actionable="review", key_parts=("CB0000Y01C017", "2026-09-14"),
                         carc="50", source="ema"))
    assert seen["args"][6:8] == (50000, 50000) and seen["args"][10]["not_pursued"]["codes"] == [CODE], seen["args"][6:11]
    from remitwatch import ema_checks as ec
    asked: dict = {}
    real = ec.denial_as_contractual
    try:
        ec.denial_as_contractual = lambda conn, **kw: asked.update(kw) or []      # noqa: E731
        det.ema_on = True
        det.run_ema_contractual()
    finally:
        ec.denial_as_contractual = real
    assert asked["skip_codes"] == frozenset({CODE}), asked
    store.close()


# ------------------------------------------------------------------------------------------- items set out by hand
def _store(tmp_path, kind: str) -> Store:
    store = Store(str(tmp_path / "s.sqlite")) if kind == "file" else Store(":memory:", compact=True)
    ensure_schema(store.conn)
    return store


ROW_COLS = ("finding_id", "signal", "category", "payer_group", "procedure_code", "line_key", "claim_key", "evidence", "shortfall_cents",
            "expected_cents", "status", "stale", "work_state", "state_rule", "appeal_deadline", "service_date", "first_seen",
            "written_off_cents", "written_off_on", "written_off_when", "status_changed_at")


def _row(conn, fid, signal, pg, code, cents, *, line=True, codes=None, category="denial", **extra) -> None:
    r = {"finding_id": fid, "signal": signal, "category": category, "payer_group": pg, "procedure_code": code,
         "line_key": f"L-{fid}" if line else None, "claim_key": None if line else f"C-{fid}",
         "evidence": json.dumps({"codes": codes, "lines": [[c, "2026-10-01", 100, cents] for c in codes]} if codes else {}),
         "shortfall_cents": cents, "expected_cents": cents, "status": "open", "stale": 0, "work_state": "work_now",
         "state_rule": "unworked", "appeal_deadline": "2027-03-01", "service_date": "2026-10-01",
         "first_seen": "2026-10-20T12:00:00+00:00"}
    r.update(extra)
    conn.execute(f"INSERT INTO findings ({', '.join(r)}) VALUES ({', '.join('?' * len(r))})", tuple(r.values()))


def test_money_owed_back_stays_listed(tmp_path, kind):
    """A credit balance on a 77600 line (a refund the practice owes), an 835 payment EMA never posted, and an item whose next
    step is a refund are never the rule's: it hides only what the practice would chase."""
    store = _store(tmp_path, kind)
    c = store.conn
    _row(c, "credit", "CREDIT_BALANCE", "Aetna", CODE, 12000, line=False, codes=[CODE], category="refund")
    _row(c, "unposted", "REMIT_NOT_POSTED", "Aetna", None, 15000, line=False, category="fees")
    _row(c, "refund", "DENIED_DUPLICATE_UNPAID", "Humana", CODE, 15000, state_rule="credit_refund")
    _row(c, "denied", "DENIED_AUTH", "Humana", CODE, 15000)
    c.commit()
    _add_rule(c, "2026-12-01T15:00:00+00:00")
    got = dict(c.execute("SELECT finding_id, status FROM findings"))
    assert got == {"credit": "open", "unposted": "open", "refund": "open", "denied": "dismissed"}
    assert actions.apply_hide_rules(c) == 0                 # the run after changes nothing either
    assert dict(c.execute("SELECT finding_id, status FROM findings")) == got


def test_an_item_already_done_or_held_by_another_owners_policy_is_left_as_it_is(tmp_path, kind):
    """Nothing is left to chase on an item that is done (EMA shows it paid, or the patient or a second payer settled it):
    the rule does not let it go, so its money is never counted as not pursued; and an item another owner's policy accepted
    (the write-off policy, the skin substitute policy) stays that policy's."""
    store = _store(tmp_path, kind)
    c = store.conn
    _row(c, "paid", "DENIED_AUTH", "Aetna", CODE, 15000, work_state="done", state_rule="paid_in_ema")
    _row(c, "policy", "DENIED_NONCOVERED", "Humana", CODE, 15000, work_state="accepted", state_rule="writeoff_policy")
    _row(c, "open", "DENIED_AUTH", "Cigna", CODE, 15000)
    c.commit()
    _add_rule(c, "2026-12-01T15:00:00+00:00")
    assert dict(c.execute("SELECT finding_id, status FROM findings")) == {"paid": "open", "policy": "open", "open": "dismissed"}
    assert results.owner_rule_figure(c, "2026-12-01")["n"] == 1


def test_a_persons_newer_decision_is_kept(tmp_path, kind):
    store = _store(tmp_path, kind)
    c = store.conn
    for fid in ("worked", "hid", "plain"):
        _row(c, fid, "DENIED_MEDICAL_NECESSITY", "Aetna", CODE, 15000)
    c.commit()
    # a biller started the first before the rule: that item is theirs
    assert actions.apply_status(c, "worked", "in_progress", actor="Biller Test", at="2026-11-30T15:00:00+00:00")
    _add_rule(c, "2026-12-01T15:00:00+00:00")
    assert dict(c.execute("SELECT finding_id, status FROM findings")) == {"worked": "in_progress", "hid": "dismissed", "plain": "dismissed"}
    # a person takes one back after the rule (Started), another back to To do: the next run does not let either go again,
    # nor does the rule's entry read again
    assert actions.apply_status(c, "hid", "in_progress", actor="Biller Test", at="2026-12-01T16:00:00+00:00", seen="dismissed")
    assert actions.apply_status(c, "plain", "open", actor="Biller Test", at="2026-12-01T16:05:00+00:00", seen="dismissed")
    assert actions.apply_hide_rules(c) == 0
    _add_rule(c, "2026-12-01T15:00:00+00:00")             # the journal folded again (a serverless instance, a cycle that retried)
    assert dict(c.execute("SELECT finding_id, status FROM findings")) == {"worked": "in_progress", "hid": "in_progress", "plain": "open"}


def test_a_rule_for_every_payer_that_names_no_code_hides_nothing(tmp_path, kind):
    """The API refuses such a rule; a journal entry that names none (an old page, a hand-made entry) hides nothing either."""
    store = _store(tmp_path, kind)
    c = store.conn
    _row(c, "a", "DENIED_MEDICAL_NECESSITY", "Aetna", CODE, 15000)
    _row(c, "b", "DENIED_AUTH", "Humana", "17311", 50000)
    c.commit()
    for made in ({"code": "*"}, {"code": "*", "signal": "DENIED_AUTH"}, {"code": "*", "reason": "CO-50"}, {"code": "@radiation"}):
        actions.apply(c, dict(RULE, at="2026-12-01T15:00:00+00:00", **made))
        assert dict(c.execute("SELECT finding_id, status FROM findings")) == {"a": "open", "b": "open"}, made
    assert actions.apply_hide_rules(c) == 0
    # never stored either: no Hidden list row, no rule for the analysis or the counts to read
    assert not c.execute("SELECT 1 FROM hide_rules WHERE payer_group='*'").fetchone()
    assert actions.owner_codes(c) == frozenset() and not actions.owner_rule_ever(c)


# ------------------------------------------------------------------------------------------------------ the counts
def test_what_the_rule_lets_go_is_counted_on_its_own_line_never_given_up_lost_or_at_risk(tmp_path, kind):
    store = _store(tmp_path, kind)
    c = store.conn
    t = "2026-12-01"
    # at risk (Work now, its window closes in a week), given up (EMA wrote it off at posting, no decision), lost (its window
    # closed in October with nobody's decision), and a 17311 like each, which stay where they are counted
    for code, tag in ((CODE, "x"), ("17311", "y")):
        _row(c, f"risk{tag}", "DENIED_AUTH", "Aetna", code, 15000, appeal_deadline="2026-12-08")
        _row(c, f"wo{tag}", "DENIED_MEDICAL_NECESSITY", "Humana", code, 20000, written_off_cents=20000,
             written_off_on="2026-11-02", written_off_when="at_posting", work_state="work_now")
        _row(c, f"lost{tag}", "DENIED_OTHER", "Cigna", code, 30000, appeal_deadline="2026-10-15", work_state="expired",
             state_rule="expired")
    _row(c, "claim", "NO_ANSWER", "Aetna", CODE, 40000, line=False, codes=[CODE, "17311"],
         evidence=json.dumps({"codes": ["17311"], "lines": [["17311", "2026-10-01", 90000, 40000]],
                              "not_pursued": {"codes": [CODE], "cents": 15000, "lines": [[CODE, "2026-10-01", 15000]]}}))
    c.commit()
    live = results.live_figures(c, t)
    sb = results.scoreboard(c, t)
    assert (live["at_risk"]["cents"], live["given_up"]["cents"], sb["lost_cents"]) == (30000, 40000, 60000)
    _add_rule(c, "2026-12-01T15:00:00+00:00")
    # the run restates what the rule let go (accepted: Let go by a rule), as Detector._restate_closed does
    c.execute("UPDATE findings SET work_state='accepted', state_rule='hidden_rule' WHERE status='dismissed'")
    c.commit()
    assert {r[0] for r in c.execute("SELECT finding_id FROM findings WHERE status='dismissed'")} == {"riskx", "wox", "lostx"}
    fig = results.owner_rule_figure(c, t)
    assert (fig["n"], fig["cents"]) == (3, 65000), fig
    assert (fig["parts_n"], fig["parts_cents"]) == (1, 15000), fig
    assert fig["codes"] == [CODE] and fig["words"].startswith("Not pursued by the owner's rule: 3 items, $650.00"), fig["words"]
    live = results.live_figures(c, t)
    sb = results.scoreboard(c, t)
    assert (live["at_risk"]["cents"], live["given_up"]["cents"], sb["lost_cents"]) == (15000, 20000, 30000)
    assert sb["owner_rule"]["n"] == 3 and sb["owner_rule"]["cents"] == 65000
    # Show again: the line is empty, and what it held is counted where it was before
    actions.apply(c, dict(RULE, op="remove", at="2026-12-01T17:00:00+00:00"))
    # (the next run restates what came back: in Work now, and the one whose window closed in October, expired)
    c.execute("UPDATE findings SET work_state=CASE WHEN finding_id='lostx' THEN 'expired' ELSE 'work_now' END "
              "WHERE finding_id IN ('riskx', 'wox', 'lostx')")
    c.commit()
    assert results.owner_rule_figure(c, t)["n"] == 0
    assert results.scoreboard(c, t)["lost_cents"] == 60000


# --------------------------------------------------------------------------------------------- the pages, both hosts
def _site(tmp_path, monkeypatch, mode: str, owner: str = OWNER_PW):
    """The dashboard over a copy of the invented store after one run: on a server (its store) or on Vercel (the dashboard's
    copy in a local state folder, people's changes journaled)."""
    from fastapi.testclient import TestClient

    import remitwatch.api as api
    from remitwatch import cloud
    from remitwatch.state import LocalState
    w = _world(tmp_path / "w", "file")
    w.store.close()
    db = str(tmp_path / "store.sqlite")
    shutil.copy(str(tmp_path / "w" / "s.sqlite"), db)
    for k in ("DROPBOX_APP_KEY", "DROPBOX_APP_SECRET", "DROPBOX_REFRESH_TOKEN", "REMITWATCH_STATE_DIR", "SRFAX_ACCESS_ID",
              "SRFAX_ACCESS_PWD", "ANTHROPIC_API_KEY", "MODMED_CLIENT_ID", "VERCEL", "VERCEL_ENV", "CRON_SECRET"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(api, "PASSWORD", "")
    monkeypatch.setattr(api, "OWNER_PASSWORD", owner)
    monkeypatch.setattr(api, "SHOW_PHI", False)
    monkeypatch.setattr(api, "DB_PATH", db)
    monkeypatch.setattr(api, "_day", lambda off: "2026-05-03")
    api.ensure_server_schema(db)
    state = None
    if mode == "serverless":
        state = LocalState(str(tmp_path / "state"))
        conn = sqlite3.connect(db)
        try:
            cloud.save_serving(state, conn)
        finally:
            conn.close()
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setenv("REMITWATCH_STATE_DIR", str(tmp_path / "state"))
        monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    return type("Site", (), {"c": TestClient(api.app), "api": api, "db": db, "mode": mode, "state": state})


@pytest.fixture(params=["server", "serverless"])
def site(request, tmp_path, monkeypatch):
    return _site(tmp_path, monkeypatch, request.param)


def _items(site) -> dict[str, dict]:
    r = site.c.get("/api/findings", params={"status": "all", "limit": 2000})
    assert r.status_code == 200, r.text
    return {i["finding_id"]: i for i in r.json()["items"]}


def _every_payer(site, owner: str | None = OWNER_PW, **body):
    """What the owner's form sends: the code, the reason in the owner's words, and the count it was shown (the preview)."""
    q = {"payer_group": "*", "code": CODE}
    q.update({k: v for k, v in body.items() if k in ("payer_group", "code", "signal", "modifier", "reason")})
    p = site.c.get("/api/hide/preview", params=q)
    h = dict(XHR, **({site.api.OWNER_HEADER: owner} if owner else {}))
    return site.c.post("/api/hide", json=dict({"payer_group": "*", "code": CODE, "note": WORDS,
                                               "confirm": p.json().get("n", 0) if p.status_code == 200 else 0}, **body), headers=h)


def test_the_rule_needs_the_owner_where_an_owner_password_is_set(site):
    whole = {fid for fid, i in _items(site).items() if i["status"] == "open" and (i["procedure_code"] == CODE and i["line_key"]
                                                                                 or (i.get("title") or "").endswith(f"never paid: {CODE}"))}
    assert len(whole) == 6
    p = site.c.get("/api/hide/preview", params={"payer_group": "*", "code": CODE})
    assert p.status_code == 200 and (p.json()["n"], p.json()["cents"]) == (6, 90000), p.text
    for owner in (None, "not-the-owner-1234"):
        r = _every_payer(site, owner=owner)
        assert r.status_code == 403, (owner, r.status_code, r.text)          # never 401: the browser keeps its sign-in
    assert all(i["status"] == "open" for fid, i in _items(site).items() if fid in whole)
    r = _every_payer(site)
    assert r.status_code == 200 and r.json()["hidden"] == 6, r.text
    assert {fid for fid, i in _items(site).items() if i["status"] == "dismissed"} == whole
    rules = site.c.get("/api/hide").json()["rules"]
    assert len(rules) == 1 and rules[0]["payer_group"] == "*" and rules[0]["code"] == CODE
    assert rules[0]["label"] == f"Every payer: code {CODE} (not pursued, the owner's rule)", rules[0]["label"]
    assert (rules[0]["n"], rules[0]["cents"], rules[0]["note"]) == (6, 90000, WORDS)
    assert "(owner's password)" in rules[0]["actor"]
    if site.mode == "serverless":
        from remitwatch import cloud
        journal = [json.loads(site.state.get(m["name"])) for m in site.state.list(cloud.ACTIONS)]
        mine = [a for a in journal if a.get("kind") == "hide_rule"]
        assert len(mine) == 1 and (mine[0]["payer_group"], mine[0]["code"], mine[0]["op"], mine[0]["note"]) == ("*", CODE, "add", WORDS)
    # Show again is the owner's too, and brings back what the rule let go
    rm = {"payer_group": "*", "signal": "*", "code": CODE, "modifier": "*", "reason": "*", "remove": True}
    assert site.c.post("/api/hide", json=rm, headers=XHR).status_code == 403
    r = site.c.post("/api/hide", json=rm, headers=dict(XHR, **{site.api.OWNER_HEADER: OWNER_PW}))
    assert r.status_code == 200, r.text
    assert all(i["status"] == "open" for fid, i in _items(site).items() if fid in whole)
    assert site.c.get("/api/hide").json()["rules"] == []


def test_with_no_owner_password_set_a_signed_in_person_makes_the_rule(tmp_path, monkeypatch):
    s = _site(tmp_path, monkeypatch, "server", owner="")
    r = _every_payer(s, owner=None)
    assert r.status_code == 200 and r.json()["hidden"] == 6, r.text


def test_a_rule_for_every_payer_must_name_a_code(site):
    for made in ({"code": ""}, {"code": "", "reason": "CO-50"}, {"code": "", "signal": "DENIED_AUTH"},
                 {"code": "@radiation"}, {"code": CODE, "signal": "DENIED_AUTH"}, {"code": CODE, "modifier": "25"}):
        q = dict({"payer_group": "*"}, **{k: v for k, v in made.items() if v})
        assert site.c.get("/api/hide/preview", params=q).status_code == 400, made
        r = site.c.post("/api/hide", json=dict({"payer_group": "*", "note": WORDS, "confirm": 0}, **made),
                        headers=dict(XHR, **{site.api.OWNER_HEADER: OWNER_PW}))
        assert r.status_code == 400, (made, r.status_code, r.text)
    r = site.c.post("/api/hide", json={"payer_group": "*", "code": CODE, "confirm": 6},
                    headers=dict(XHR, **{site.api.OWNER_HEADER: OWNER_PW}))
    assert r.status_code == 400                             # a typed reason, the owner's words
    assert all(i["status"] == "open" for i in _items(site).values())


def test_today_and_the_scoreboard_say_what_the_rule_lets_go(site):
    assert _every_payer(site).status_code == 200
    b = site.c.get("/api/brief").json()
    assert b["owner_rule"]["n"] == 6 and b["owner_rule"]["cents"] == 90000, b.get("owner_rule")
    assert b["owner_rule"]["words"].startswith("Not pursued by the owner's rule: 6 items, $900.00")


def test_the_write_off_policy_page_shows_the_rule_and_the_preview_counts_the_claims_kept(site):
    """What the owner reads before and after: the preview counts the claims that stay listed for their other codes (the three
    claims of 77600 and 17311); the Write-off policy page lists the rule with the owner's words and what it lets go."""
    p = site.c.get("/api/hide/preview", params={"payer_group": "*", "code": CODE}).json()
    assert (p["n"], p["claims"], p["every_payer"], p["owner"]) == (6, 3, True, True), p
    before = site.c.get("/api/ema/policy").json()["codes"]
    assert before["rules"] == [] and before["owner_set"] is True and before["figure"]["n"] == 0, before
    assert _every_payer(site).status_code == 200
    k = site.c.get("/api/ema/policy").json()["codes"]
    assert [(r["code"], r["note"]) for r in k["rules"]] == [(CODE, WORDS)] and "(owner's password)" in k["rules"][0]["actor"]
    assert [(x["code"], x["n"], x["cents"]) for x in k["by_code"]] == [(CODE, 6, 90000)], k["by_code"]
    assert k["figure"]["words"].startswith("Not pursued by the owner's rule: 6 items, $900.00"), k["figure"]


def test_the_rule_is_said_in_the_story_the_decision_log_the_weekly_summary_and_the_email(tmp_path, kind, monkeypatch):
    """Each item the rule lets go says so in its history, with the owner's words; a claim kept for its 17311 says in its
    story what was left out of its amount, so the amount reconciles with the claim; the decision log names the rule for an
    item a run let go; the weekly summary and the email count it on its own line."""
    from remitwatch import report, story
    w = World(tmp_path, kind)
    for payer, pid, day, claims in _files():
        w.remit(claims, day, payer=payer, payer_id=pid)
    # and a whole claim of a 77600 beside a G2211 (nothing to appeal on its own): the rule covers it only once the next run
    # lists its 77600 alone, so that run's hide pass lets it go, and its decision log names the rule
    w.remit([clm("CB0000160C017", "4", "430.00", "0.00", sv(CODE, "400.00", "0.00", 1, "CAS*CO*16*400.00~", DOS)
                 + sv("G2211", "30.00", "0.00", 1, "CAS*CO*16*30.00~", DOS), dos=DOS)], "20260421", payer="ANTHEM", payer_id="ANTHM")
    w.run("r1", today="2026-05-01")
    conn = w.store.conn
    _add_rule(conn, "2026-05-02T15:00:00+00:00")
    w.remit([clm("CB0000460C017", "1", "400.00", "0.00", sv(CODE, "400.00", "0.00", 1, "CAS*CO*50*400.00~", DOS), dos=DOS)],
            "20260425", payer="CIGNA", payer_id="CIGNA")
    w.run("r2", today="2026-05-03")
    rows = _by_pcn(w)
    g2211 = rows["CB0000160C017|CLAIM_DENIED_UNPAID"]
    assert g2211["status"] == "dismissed" and _ev(g2211)["codes"] == [CODE], (g2211["status"], _ev(g2211))
    got = [tuple(r) for r in conn.execute("SELECT kind, rule FROM item_decisions WHERE finding_id=? AND run_id='r2' AND kind='hidden'",
                                          (g2211["finding_id"],))]
    assert got == [("hidden", "hide_rule:every payer|the owner's code rule")], got
    new = rows["CB0000460C017|DENIED_MEDICAL_NECESSITY"]
    assert new["status"] == "dismissed" and new["work_state"] == "accepted"
    said = f"Let go: Not pursued, the owner's rule for code {CODE} from every payer: {WORDS}"
    for k in ("CB0000460C017|DENIED_MEDICAL_NECESSITY", "CB0000150C017|DENIED_MEDICAL_NECESSITY"):
        ex = story.explain(conn, rows[k]["finding_id"], today="2026-05-03")
        assert said in [r.get("text") for r in ex["story"]["rows"]], (k, [r.get("text") for r in ex["story"]["rows"]])
        assert (ex["state"]["work_state"], ex["state"]["rule"]) == ("accepted", "hidden_rule"), ex["state"]
    mixed = rows["CB0000151C017|CLAIM_DENIED_UNPAID"]
    ex = story.explain(conn, mixed["finding_id"], today="2026-05-03")
    note = f"Code {CODE} ($150.00) is left out of this item's amount: it is not pursued from any payer, the owner's rule."
    assert any(n.startswith(note) for n in ex["story"]["notes"]), ex["story"]["notes"]
    text = report.build_report(w.store)
    words = (f"Not pursued by the owner's rule: 8 items, $1,200.00, and $450.00 left out of 3 items kept for their other codes "
             f"(code {CODE} from every payer).")
    assert "## Not pursued by the owner's rule" in text and words in text, text
    monkeypatch.setattr(results, "recovered_lines", lambda *_a, **_k: ["Recovered through work in RemitWatch: $0.00 on 0 items."])
    lines = results.email_lines(conn, "2026-05-03")
    assert words[:-1] + "; let go by the owner's rule, never counted as given up or lost." in lines, lines
    w.store.close()


# ------------------------------------------------------------------------- the serverless host: journal, then the run
def test_the_journal_carries_the_rule_to_the_serverless_run(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from remitwatch import api, cloud
    from remitwatch.state import DropboxState
    from tests.fakes import FakeDropbox
    from tests.test_cloud import DATA, PW, cycle, raw_conn
    for k in ("DROPBOX_APP_KEY", "DROPBOX_APP_SECRET", "DROPBOX_REFRESH_TOKEN", "SMTP_HOST", "ALERT_WEBHOOK_URL", "REPORT_TO",
              "CRON_SECRET", "REMITWATCH_STATE_DIR", "ANTHROPIC_API_KEY", "VERCEL", "VERCEL_ENV", "VERCEL_PROJECT_PRODUCTION_URL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("DROPBOX_ROOT_PATH", f"/{DATA}")
    from remitwatch import selfcheck
    monkeypatch.setattr(selfcheck, "audit_due", lambda *a, **k: False)
    root = tmp_path / "dbx"
    client = FakeDropbox(str(root))
    state = DropboxState(client, "/RemitWatch-state")
    (root / DATA).mkdir(parents=True)
    for n, (payer, pid, day, claims) in enumerate(_files()):
        (root / DATA / f"r{n:03d}.RMT").write_bytes(remit("".join(claims), "100.00", payer=payer, payer_id=pid, seg_count=99,
                                                          isa_ctrl=f"{n + 1:09d}", pay_date=day))
    assert "error" not in cycle(state, client)
    monkeypatch.setenv("REMITWATCH_MODE", "serverless")
    monkeypatch.setenv("REMITWATCH_STATE_DIR", str(root / "RemitWatch-state"))
    monkeypatch.setattr(api, "PASSWORD", PW)
    monkeypatch.setattr(api, "OWNER_PASSWORD", OWNER_PW)
    monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    import base64
    h = dict(XHR, Authorization="Basic " + base64.b64encode(f"oda:{PW}".encode()).decode())
    c = TestClient(api.app)
    time.sleep(1.05)                # the owner acts after the run's second (a rule's time is compared with the run's start)
    p = c.get("/api/hide/preview", params={"payer_group": "*", "code": CODE}, headers=h).json()
    assert p["n"] == 6, p
    r = c.post("/api/hide", json={"payer_group": "*", "code": CODE, "note": WORDS, "confirm": p["n"]},
               headers=dict(h, **{api.OWNER_HEADER: OWNER_PW}))
    assert r.status_code == 200 and r.json()["hidden"] == 6, r.text
    assert len(state.list(cloud.ACTIONS)) == 1                        # journaled: it lasts, and reaches the next run
    # a biller takes one of them back (Started) on this host after the rule: journaled too, and the run that folds both
    # keeps the person's decision (the rule never lets go again an item a person changed)
    let_go = sorted(i["finding_id"] for i in c.get("/api/findings", params={"status": "all", "limit": 100}, headers=h).json()["items"]
                    if i["status"] == "dismissed")
    assert len(let_go) == 6
    r = c.post(f"/api/findings/{let_go[0]}/status", json={"status": "in_progress", "seen_status": "dismissed"}, headers=h)
    assert r.status_code == 200, r.text
    assert len(state.list(cloud.ACTIONS)) == 2
    time.sleep(1.05)
    out = cycle(state, client)
    assert "error" not in out and out["actions_folded"] == 2 and "detect" in out, out
    conn = raw_conn(state)
    assert [tuple(r) for r in conn.execute("SELECT payer_group, code, note FROM hide_rules WHERE removed_at IS NULL")] == [("*", CODE, WORDS)]
    st = dict(conn.execute("SELECT status, COUNT(*) FROM findings WHERE COALESCE(stale,0)=0 GROUP BY status").fetchall())
    assert st == {"dismissed": 5, "in_progress": 1, "open": 6}, st
    assert conn.execute("SELECT status FROM findings WHERE finding_id=?", (let_go[0],)).fetchone()[0] == "in_progress"
    mixed = conn.execute("SELECT shortfall_cents, evidence FROM findings WHERE signal='CLAIM_DENIED_UNPAID' AND status='open'").fetchall()
    assert len(mixed) == 3 and all(s == 50000 and json.loads(e)["not_pursued"]["codes"] == [CODE] for s, e in mixed)
    fresh = cloud.ServingCopy().connection()        # the dashboard's copy, on an instance that starts now
    assert dict(fresh.execute("SELECT status, COUNT(*) FROM findings WHERE COALESCE(stale,0)=0 GROUP BY status").fetchall()) == st
    fresh.close()
