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
def _paid(pcn: str, code: str, charge: str, allowed: str) -> str:
    co = f"{float(charge) - float(allowed):.2f}"
    return clm(pcn, "1", charge, allowed, sv(code, charge, allowed, 1, f"CAS*CO*45*{co}~", DOS, allowed=allowed), dos=DOS)


def _files(payers=PAYERS) -> list[tuple]:
    """(payer, payer id, pay date, claims) per remittance: for each payer, twelve paid 77600s ($150 allowed) and twelve paid
    17311s ($500) for its usual rates, then four answers: a 77600 line denied, a whole claim denied with a 77600 and a 17311,
    a whole claim denied with a 77600 alone, and a 17311 line denied."""
    out = []
    for payer, pid, base, _grp in payers:
        claims = [_paid(f"CB{base + i:07d}C017", CODE, "400.00", "150.00") for i in range(12)]
        claims += [_paid(f"CB{base + 20 + i:07d}C017", "17311", "900.00", "500.00") for i in range(12)]
        out.append((payer, pid, "20260410", claims))
        out.append((payer, pid, "20260420", [
            clm(f"CB{base + 50:07d}C017", "1", "400.00", "0.00", sv(CODE, "400.00", "0.00", 1, "CAS*CO*50*400.00~", DOS), dos=DOS),
            clm(f"CB{base + 51:07d}C017", "4", "1300.00", "0.00", sv(CODE, "400.00", "0.00", 1, "CAS*CO*16*400.00~", DOS)
                + sv("17311", "900.00", "0.00", 1, "CAS*CO*16*900.00~", DOS), dos=DOS),
            clm(f"CB{base + 52:07d}C017", "4", "400.00", "0.00", sv(CODE, "400.00", "0.00", 1, "CAS*CO*16*400.00~", DOS), dos=DOS),
            clm(f"CB{base + 53:07d}C017", "1", "900.00", "0.00", sv("17311", "900.00", "0.00", 1, "CAS*CO*50*900.00~", DOS), dos=DOS)]))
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
        assert "every payer" in (again[k]["state_basis"] or "") and CODE in again[k]["state_basis"], again[k]["state_basis"]
    assert again["CB0000460C017|DENIED_MEDICAL_NECESSITY"]["payer_group"] == "Cigna"
    for k in kept:
        assert again[k]["status"] == "open" and again[k]["work_state"] == "work_now", k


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
    token = dict(unsent, evidence={"codes": ["99024", CODE], "lines": [["99024", "2026-09-14", 1], [CODE, "2026-09-14", 40000]]})
    assert det._owner_split_proto(token) is token
    # the generic split: a dict of services or a list, the lines of the owner's codes out with their own amounts
    kept, left = det._owner_split({(CODE, "2026-09-14"): [1, 15000], ("17311", "2026-09-14"): [1, 50000]}, lambda k: k[0],
                                  lambda k, v: (k[0], k[1], v[1]))
    assert kept == {("17311", "2026-09-14"): [1, 50000]} and left["cents"] == 15000
    assert det._owner_split([(CODE, 1)], lambda x: x[0], lambda x: (x[0], None, 0)) == ([(CODE, 1)], None)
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
    time.sleep(1.05)
    out = cycle(state, client)
    assert "error" not in out and out["actions_folded"] == 1 and "detect" in out, out
    conn = raw_conn(state)
    assert [tuple(r) for r in conn.execute("SELECT payer_group, code, note FROM hide_rules WHERE removed_at IS NULL")] == [("*", CODE, WORDS)]
    st = dict(conn.execute("SELECT status, COUNT(*) FROM findings WHERE COALESCE(stale,0)=0 GROUP BY status").fetchall())
    assert st == {"dismissed": 6, "open": 6}, st
    mixed = conn.execute("SELECT shortfall_cents, evidence FROM findings WHERE signal='CLAIM_DENIED_UNPAID' AND status='open'").fetchall()
    assert len(mixed) == 3 and all(s == 50000 and json.loads(e)["not_pursued"]["codes"] == [CODE] for s, e in mixed)
    fresh = cloud.ServingCopy().connection()        # the dashboard's copy, on an instance that starts now
    assert fresh.execute("SELECT COUNT(*) FROM findings WHERE status='dismissed'").fetchone()[0] == 6
    fresh.close()
