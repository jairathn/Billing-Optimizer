"""
Sweep fix 2 (the sweep of every item on the billers' Work now, 2 Dec 2026): items already handled that the rules missed.
No item on Work now may already be worked, paid or settled, and nothing that truly needs work may leave it.

  P1  a person's clean-up of denied lines in EMA (one reason, the whole charge of many patients' unpaid lines, weeks after
      the payer's answer) is that person's decision, never a bulk posting nobody decided (settled.batch_days);
  P2  a whole denied line a person wrote off is a person's decision at any size, never a small-balance clean-up;
  P3  a second payer's share the patient's spending account paid through the first payer (PR-187): an open item an earlier
      release raised leaves the list as done, with its proof, never kept by the self-check;
  P4  money a remittance added to a line and took back on the same remittance (PLB WO): nothing to post;
  P5  a claim filed late, shown by EMA's own charge-entry date when no 837 is on file;
  P6  an authorization denial past its dispute window when the claim carried an authorization number.

The story says 'owner policy: pursue' only where the owner chose it. Every patient, claim, payer and amount here is
invented (tests/ema_fixtures.py and the builders of tests/test_states.py). Each test runs on the server's file store and
on the compact in-memory image the serverless site builds.
"""
from __future__ import annotations

import datetime as dt

from remitwatch import actions, settled, states, story
from tests import ema_fixtures as F
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import (_env, adj, charge, item, later, ledger, line_key, ln, load, pay,  # noqa: F401
                               remit)

D = dt.date


def st(s, today: str, fid: str = "F1") -> dict:
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone())
    return states.state_of(s.conn, f, today=today)


def listed(x: dict, today: str) -> bool:
    return x["work_state"] == "work_now" or (x["work_state"] == "waiting" and (x.get("follow_up_on") or "") <= today)


# ====================================================================== P1: a person's clean-up is a person's decision
HUM = "HUMANA TEST"                     # an 835 payer the Humana Medicare Advantage group reads (claim filing indicator 16)
HUM_GROUP = "Humana Medicare Advantage"
HUM_EMA = "Humana Test Gold Plus"       # the same plan as EMA names it
ANSWER = "2026-03-28"                   # D: the payer's CO-16 N822 on 99214-57
EMA_ZERO = D(2026, 4, 3)                # D+6: EMA posts the payer's $0 answer, with its check
SWEEP = D(2026, 5, 7)                   # D+40: a person writes the whole charge off on every line at once
TODAY = "2026-05-20"
PATTERN = f"{HUM_GROUP}|99214|57|CO-16"


def _who(i: int) -> dict:
    """Patient i: one of the invented names with a birth date of its own (another person to EMA's keyed hash)."""
    return {"patient": i % 4, "dob": D(1950, 1, i) if i <= 31 else D(1951, 2, i - 31)}


def sweep_world(s, ledger, tmp_path, n: int = 10, *, extra_items: bool = False, swept: bool = True, extra=()) -> None:
    """n patients, each with a 99214-57 Humana Medicare Advantage line answered CO-16 N822 (an 835 and EMA's $0 posting
    with the check six days later). With `swept`, a person writes off each whole charge (CO-16) on one day weeks later,
    no payment posted that day. With `extra_items`, the control: ten more patients whose lines the payer paid $80, a $3
    CO-45 residue written off that same day on each (a real bulk posting)."""
    rows = []
    for i in range(1, n + 1):
        lk = F.link_no(i)
        tk = remit(s, trace=F.check_no(100 + i), paid_on=ANSWER, payer=HUM, claims=[
            {"pcn": F.claim_id(i), "cfi": "16", "received": "2026-03-05",
             "lines": [ln("99214", 180, 0, [("CO", "16", 180)], rmk=("N822",), mods='["57"]')]}])
        item(s, finding_id=f"F{i}", signal="DENIED_MISSING_MODIFIER", category="denial", carc="16", rarc="N822",
             procedure_code="99214", billed_code="99214", modifiers="57", charge_cents=18000, expected_cents=9500,
             shortfall_cents=9500, payer_name=HUM, payer_group=HUM_GROUP, payer_kind="medicare_advantage", payment_date=ANSWER,
             line_key=line_key(s, tk), claim_key=f"{tk}-0", transaction_key=tk, patient_control_number=F.claim_id(i),
             evidence={"ema_link": lk})
        rows += [charge(lk, cpt="99214", amount=180, **_who(i)),
                 pay(lk, F.check_no(100 + i), 0, cpt="99214", posted=EMA_ZERO, payer=HUM_EMA, **_who(i))]
        if swept:
            rows.append(adj(lk, "CO-16", 180, cpt="99214", posted=SWEEP, payer=HUM_EMA, status="Resolved/Other", **_who(i)))
    if extra_items:
        for i in range(21, 31):
            lk = F.link_no(i)
            rows += [charge(lk, cpt="99213", amount=83, **_who(i)),
                     pay(lk, F.check_no(100 + i), 80, cpt="99213", posted=EMA_ZERO, **_who(i)),
                     adj(lk, "CO-45", 3, cpt="99213", posted=SWEEP, contractual=True, status="Resolved/Paid", **_who(i))]
    load(s, ledger, tmp_path, rows + list(extra) + [later(posted=D(2026, 5, 15))])


def test_p1_a_persons_clean_up_of_unpaid_denied_lines_on_many_patients_is_their_decision(store, ledger, tmp_path):
    """The sweep's 27 Humana Medicare Advantage CO-16 items (and CO-97 on 12 and 22 patients): weeks after the payer's
    answer a person wrote the whole charge off on every unpaid line at once. The day carries one reason on ten patients'
    lines, but it is no bulk posting nobody decided: each line's write-off is that person's decision. Accepted, rule
    staff_writeoff, the write-off and the day's clean-up as proof; on the owner's list of staff write-offs."""
    sweep_world(store, ledger, tmp_path, extra_items=True)
    day = SWEEP.isoformat()
    batch = settled.batch_days(store.conn)
    assert (day, "CO", "16") not in batch, batch
    assert (day, "CO", "45") in batch, batch          # the control: a residue on paid lines is still a bulk posting
    for i in range(1, 11):
        x = st(store, TODAY, f"F{i}")
        assert (x["work_state"], x["rule"]) == ("accepted", "staff_writeoff"), (i, x["work_state"], x["rule"], x["state_basis"])
        kinds = [r["kind"] for r in x["evidence"]]
        assert {"write_off", "sweep", "answer", "reconcile"} <= set(kinds), kinds
        sweep = next(r for r in x["evidence"] if r["kind"] == "sweep")
        assert sweep["date"] == day and "10 lines" in sweep["text"] and "10 patients" in sweep["text"], sweep["text"]
        assert "clean-up of 10 patients' lines" in x["state_basis"] and "Apr 3, 2026" in x["state_basis"], x["state_basis"]
    fig = settled.staff_figure(store.conn, TODAY)
    assert fig is not None


def test_p1_on_the_store_image_the_serverless_site_loads(ledger, tmp_path):
    """The same clean-up on the compact image cloud.py builds from bytes (tests/test_runlog.py's compact_store): the
    bulk query and the states read it the same way."""
    from remitwatch import ema_reports as er
    from tests.test_runlog import compact_store
    from tests.test_states import SALT_HEX
    s = compact_store()
    er.ensure_schema(s.conn)
    s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (SALT_HEX,))
    s.conn.commit()
    try:
        sweep_world(s, ledger, tmp_path, extra_items=True)
        day = SWEEP.isoformat()
        batch, sweeps = settled.bulk_days(s.conn)
        assert (day, "CO", "45") in batch and sweeps.get((day, "CO", "16")) == {"lines": 10, "patients": 10}, (batch, sweeps)
        assert all(st(s, TODAY, f"F{i}")["rule"] == "staff_writeoff" for i in range(1, 11))
    finally:
        s.close()


def test_p1_a_residue_written_off_on_paid_lines_in_bulk_stays_nobodys_decision(store, ledger, tmp_path):
    """The control: ten patients' lines paid $80 each, a $3 CO-45 left on each written off the same day (no payment that
    day). A bulk posting: never read as a person's decision."""
    sweep_world(store, ledger, tmp_path, n=1, swept=False, extra_items=True)
    item(store, finding_id="C21", signal="UNDERPAID_VS_OWN_RATE", category="underpayment", carc="45", procedure_code="99213",
         billed_code="99213", charge_cents=8300, paid_cents=8000, expected_cents=9000, shortfall_cents=1000, payer_group="Anthem / BCBS",
         payer_kind="commercial", payment_date=ANSWER, patient_control_number=F.claim_id(21), evidence={"ema_link": F.link_no(21)})
    assert (SWEEP.isoformat(), "CO", "45") in settled.batch_days(store.conn)
    assert st(store, TODAY, "C21")["rule"] != "staff_writeoff"


def test_p1_a_later_payer_answer_or_the_owners_pursue_brings_the_items_back(store, ledger, tmp_path):
    """What brings a swept item back to Work now: a payer's answer after the clean-up (patient 1's resubmission, denied
    again ten days later), or the owner's Pursue on the pattern (all ten)."""
    sweep_world(store, ledger, tmp_path)
    assert all(st(store, TODAY, f"F{i}")["rule"] == "staff_writeoff" for i in range(1, 11))
    remit(store, trace=F.check_no(300), paid_on="2026-05-17", payer=HUM, claims=[
        {"pcn": F.claim_id(1, sub=2), "cfi": "16", "received": "2026-05-10",
         "lines": [ln("99214", 180, 0, [("CO", "16", 180)], rmk=("N822",), mods='["57"]')]}])
    x = st(store, TODAY, "F1")
    assert x["rule"] != "staff_writeoff" and listed(x, TODAY), (x["work_state"], x["rule"], x["state_basis"])
    assert st(store, TODAY, "F2")["rule"] == "staff_writeoff"
    assert actions.apply(store.conn, {"kind": "ema_policy", "pattern": PATTERN, "decision": "pursue", "actor": "Owner Test",
                                      "at": "2026-05-18T10:00:00+00:00"})
    store.conn.commit()
    for i in range(2, 11):
        y = st(store, TODAY, f"F{i}")
        assert y["rule"] != "staff_writeoff" and listed(y, TODAY), (i, y["work_state"], y["rule"], y["state_basis"])


def test_p1_a_late_filing_clean_up_is_left_to_its_own_rules(store, ledger, tmp_path):
    """The one gold item judged right on a clean-up day was a CO-29 clean-up: a write-off for late filing on many lines
    is never read as a sweep (the rule leaves code 29 out), so the day stays a bulk posting."""
    rows = []
    for i in range(1, 11):
        lk = F.link_no(40 + i)
        rows += [charge(lk, cpt="99214", amount=180, **_who(40 + i)),
                 pay(lk, F.check_no(400 + i), 0, cpt="99214", posted=EMA_ZERO, payer=HUM_EMA, **_who(40 + i)),
                 adj(lk, "CO-29", 180, cpt="99214", posted=SWEEP, payer=HUM_EMA, status="Resolved/Other", **_who(40 + i))]
    load(store, ledger, tmp_path, rows + [later(posted=D(2026, 5, 15))])
    assert (SWEEP.isoformat(), "CO", "29") in settled.batch_days(store.conn)


def test_p1_the_story_says_owner_policy_pursue_only_where_the_owner_chose_it(store, ledger, tmp_path):
    """story.py said '(owner policy: pursue)' for every item a person wrote off later, with no such policy on file. A
    person set item F1 back to To do after the write-off: it is worked as open, and the drawer says no owner's policy.
    With the owner's Pursue on its pattern, it says so."""
    sweep_world(store, ledger, tmp_path, n=1)
    actions.apply_status(store.conn, "F1", "open", actor="Biller One", at="2026-05-12T15:00:00+00:00")
    store.conn.commit()
    x = st(store, TODAY)
    assert x["work_state"] == "work_now", (x["rule"], x["state_basis"])
    out = story.explain(store.conn, "F1", ledger=None, today=TODAY)
    words = out["verdict"]["sentence"]
    assert "A person wrote this off in EMA" in words and "owner policy: pursue" not in words, words
    actions.apply(store.conn, {"kind": "ema_policy", "pattern": PATTERN, "decision": "pursue", "actor": "Owner Test",
                               "at": "2026-05-13T10:00:00+00:00"})
    store.conn.commit()
    out = story.explain(store.conn, "F1", ledger=None, today=TODAY)
    assert "owner policy: pursue" in out["verdict"]["sentence"], out["verdict"]["sentence"]


# ====================================================================== P2: a whole denied line written off, any size
J_ANSWER = "2026-03-28"


def j3301_world(s, ledger, tmp_path, *, extra=()) -> None:
    """J3301 charged $1.57, answered CO-16 N816 by Blue Cross (an 835, then EMA's $0 posting with the check five days
    later); fifteen days after that a person wrote the whole $1.57 off (CO-16), no payment posted that day."""
    tk = remit(s, trace=F.check_no(1), paid_on=J_ANSWER, claims=[
        {"pcn": F.claim_id(1), "received": "2026-03-05", "lines": [ln("J3301", 1.57, 0, [("CO", "16", 1.57)], rmk=("N816",))]}])
    item(s, signal="DENIED_MISSING_INFO", category="denial", carc="16", rarc="N816", procedure_code="J3301", billed_code="J3301",
         charge_cents=157, expected_cents=90, shortfall_cents=90, payment_date=J_ANSWER, line_key=line_key(s, tk),
         claim_key=f"{tk}-0", transaction_key=tk, evidence={"ema_link": F.link_no(1)})
    load(s, ledger, tmp_path, [charge(F.link_no(1), cpt="J3301", amount=1.57), pay(F.link_no(1), F.check_no(1), 0, cpt="J3301",
                                                                                     posted=D(2026, 4, 2)),
                               adj(F.link_no(1), "CO-16", 1.57, cpt="J3301", posted=D(2026, 4, 17), status="Resolved/Other"),
                               *extra, later(posted=D(2026, 5, 1))])


def test_p2_a_whole_denied_line_a_person_wrote_off_is_their_decision_at_any_size(store, ledger, tmp_path):
    """The sweep's five Anthem J3301 items ($1.57 each): the small-balance exit was meant for cents cleaned up beside an
    automatic write-off. The whole charge of a line the payer paid nothing on, written off weeks after its answer, is a
    person's decision: accepted, staff_writeoff, still counted on the owner's list of staff write-offs."""
    j3301_world(store, ledger, tmp_path)
    x = st(store, "2026-05-03")
    assert (x["work_state"], x["rule"]) == ("accepted", "staff_writeoff"), (x["work_state"], x["rule"], x["state_basis"])
    wo = next(r for r in x["evidence"] if r["kind"] == "write_off")
    assert "$1.57" in wo["text"] and wo["date"] == "2026-04-17"


def test_p2_a_new_answer_after_the_write_off_brings_it_back(store, ledger, tmp_path):
    j3301_world(store, ledger, tmp_path)
    remit(store, trace=F.check_no(2), paid_on="2026-04-27", claims=[
        {"pcn": F.claim_id(1, sub=2), "received": "2026-04-20", "lines": [ln("J3301", 1.57, 0, [("CO", "16", 1.57)], rmk=("N816",))]}])
    x = st(store, "2026-05-03")
    assert x["rule"] != "staff_writeoff" and listed(x, "2026-05-03"), (x["work_state"], x["rule"], x["state_basis"])


def test_p2_a_residue_on_a_paid_line_stays_a_small_balance_clean_up(store, ledger, tmp_path):
    """The control: a line paid $80, $3 of CO-45 left on it written off two weeks after the payment: a small-balance
    clean-up, never a person's decision on the item (unchanged)."""
    tk = remit(store, trace=F.check_no(1), paid_on=J_ANSWER, claims=[
        {"pcn": F.claim_id(1), "received": "2026-03-05", "lines": [ln("99213", 83, 80, [], allowed=80)]}])
    item(store, signal="UNDERPAID_VS_OWN_RATE", category="underpayment", carc="45", procedure_code="99213", billed_code="99213",
         charge_cents=8300, paid_cents=8000, expected_cents=9000, shortfall_cents=1000, payment_date=J_ANSWER,
         line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk, evidence={"ema_link": F.link_no(1)})
    load(store, ledger, tmp_path, [charge(F.link_no(1), amount=83), pay(F.link_no(1), F.check_no(1), 80, posted=D(2026, 4, 2)),
                                   adj(F.link_no(1), "CO-45", 3, posted=D(2026, 4, 17), contractual=True), later(posted=D(2026, 5, 1))])
    assert st(store, "2026-05-03")["rule"] != "staff_writeoff"


# ================================================================ P3: a share the patient's spending account paid (PR-187)
import json  # noqa: E402
import sqlite3  # noqa: E402

import pytest  # noqa: E402

from remitwatch import detect  # noqa: E402
from tests import test_billed_second_payer_closes_or_stays_listed as B  # noqa: E402

KINDS = ["file", "compact"]


def _detection_env(monkeypatch) -> None:
    """The settings of a detection run (tests/test_billed_second_payer_closes_or_stays_listed.py's own)."""
    for k, v in (("REMITWATCH_MODE", "server"), ("REMITWATCH_EMA_STRICT", "1"), ("REMITWATCH_TZ", "America/New_York")):
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(B.er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    for k in ("VERCEL", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_CLAIM_URL", "REMITWATCH_EMA_PAYER_ALIASES", "REMITWATCH_EMA_LEDGER",
              "REMITWATCH_EMA_REPORT_KEEP", "REMITWATCH_EMA_CLOSES", "REMITWATCH_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)
    B.ec._LAST_POST.clear()
    states._RESPONSE_CACHE.clear()
    states._RECOVERY_CACHE.clear()


def _account_world(s, lg, w, *, offset: bool) -> None:
    """A commercial payer allowed 99214 at $55.03 and paid it all; its 835 put $11.01 of coinsurance on the patient (PR-2)
    and, with the offset, took it off again at once (PR-187 -$11.01: the patient's spending account paid it through the
    payer). EMA holds Testcare Health as the second payer, posted the payment and the CO-45 write-down, and shows $0 open."""
    adj_ = [("CO", "45", 36.69), ("PR", "2", 11.01)] + ([("PR", "187", -11.01)] if offset else [])
    paid = 55.03 if offset else 44.02
    B.remit(s, trace="777000444", paid_on="2026-04-01",
            claims=[{"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA",
                     "lines": [(B.S, "99214", 91.72, paid, adj_, {"allowed_cents": 5503})]}])
    kw = dict(patient=2, secondary=F.PAYERS["commercial"])
    rows = [B.charge(F.link_no(8), cpt="99214", amount=91.72, **kw),
            B.pay(F.link_no(8), "777000444", paid, cpt="99214", posted=D(2026, 4, 3), **kw),
            B.adj(F.link_no(8), "CO-45", 36.69, cpt="99214", posted=D(2026, 4, 3), contractual=True, **kw)]
    if not offset:
        rows.append(B.adj(F.link_no(8), "CO-253", 11.01, cpt="99214", posted=D(2026, 4, 3), **kw))   # EMA closed the line
    ar = [F.ar_row(claim=F.claim_id(8), link=F.link_no(8), status="Payment Pending", current=0, aging=D(2026, 4, 3), svc=B.SVC,
                   patient=2, secondary=F.PAYERS["commercial"], cpt="99214")]
    B.denial_world(s, lg, w, rows, ar_rows=ar)


@pytest.mark.parametrize("kind", KINDS)
def test_p3_an_open_second_payer_item_the_spending_account_settled_goes_to_done_with_its_proof(tmp_path, monkeypatch, kind):
    """88ee2d4d, 7932af81, 149864c0: raised by a release that read PR-2 alone as the patient's share, then never raised
    again once PR-187 was counted (guard A, C21), so the self-check kept them on Work now as items that vanished with no
    reason. The next run closes such an item: done, rule share_paid_by_account, the 835's offset as its proof; never a new
    item, and never kept by the self-check."""
    _detection_env(monkeypatch)
    s, lg = B._store(tmp_path, kind, monkeypatch)
    _account_world(s, lg, tmp_path, offset=True)
    # the earlier release: PR-187 not counted, and no state that closes such an item
    monkeypatch.setattr(detect, "SNB_SHARE", ("1", "2", "3"))
    if hasattr(states, "share_paid_by_account"):
        monkeypatch.setattr(states, "share_paid_by_account", lambda fx: None)
    B._run(s, B.DAY1, 1)
    first = [f for f in B._snb(s) if not f["stale"]]
    assert len(first) == 1 and first[0]["work_state"] == "work_now", [(f["work_state"], f["state_rule"]) for f in first]
    fid = first[0]["finding_id"]
    monkeypatch.undo()
    _detection_env(monkeypatch)
    if kind == "compact":
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setenv("REMITWATCH_EMA_REPORTS", "all")
    B._run(s, "2026-05-10", 2)
    rows = {f["finding_id"]: f for f in B._snb(s)}
    f = rows[fid]
    assert not f["stale"] and (f["work_state"], f["state_rule"]) == ("done", "share_paid_by_account"), (f["work_state"], f["state_rule"], f["state_basis"])
    assert "spending account" in f["state_basis"] and "PR-187" in f["state_basis"], f["state_basis"]
    s.conn.row_factory = sqlite3.Row
    x = states.state_of(s.conn, dict(s.conn.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone()), today="2026-05-10")
    proof = x["evidence"]
    assert proof and proof[0]["source"] == "835" and "PR-2 $11.01" in proof[0]["text"] and "-$11.01" in proof[0]["text"], proof
    assert not s.conn.execute("SELECT 1 FROM finding_events WHERE finding_id=? AND kind='kept_by_selfcheck'", (fid,)).fetchone()
    from tests.test_story import plain
    out = story.explain(s.conn, fid, ledger=None, today="2026-05-10")
    plain(out)
    assert out["next_step"]["route"] == "nothing", out["next_step"]
    # stable: the next run closes it the same way
    B._run(s, "2026-05-11", 3)
    f = {x["finding_id"]: x for x in B._snb(s)}[fid]
    assert (f["work_state"], f["state_rule"]) == ("done", "share_paid_by_account") and not f["stale"]
    lg.close()


@pytest.mark.parametrize("kind", KINDS)
def test_p3_no_item_is_raised_for_the_offset_and_the_share_alone_is_still_listed(tmp_path, monkeypatch, kind):
    """A first run with the offset raises nothing (no item to close: none is made). The control: PR-2 $11.01 alone, EMA
    closed at $0 with the share written off, Testcare Health on file and never billed: still listed."""
    found = {}
    for offset in (True, False):
        d = tmp_path / f"{kind}-{offset}"
        d.mkdir()
        _detection_env(monkeypatch)
        s, lg = B._store(d, kind, monkeypatch)
        _account_world(s, lg, d, offset=offset)
        B._run(s, B.DAY1, 1)
        found[offset] = [f for f in B._snb(s) if not f["stale"]]
        lg.close()
    assert found[True] == [], [(f["work_state"], f["state_rule"]) for f in found[True]]
    assert len(found[False]) == 1 and found[False][0]["work_state"] == "work_now", [(f["work_state"], f["state_rule"]) for f in found[False]]


# ========================================================== P4: money a remittance added and took back on the same remittance
from remitwatch import ema_checks as ec  # noqa: E402
from tests import test_guard_unposted_claims as U  # noqa: E402

T1 = "880077230"                        # the payment's trace (invented)


def _unposted_store(tmp_path, monkeypatch, kind):
    """A store of either kind with the readers' settings of tests/test_guard_unposted_claims.py."""
    monkeypatch.setattr(U.er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    monkeypatch.setenv("REMITWATCH_EMA_STRICT", "1")
    for k in ("VERCEL", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_CLAIM_URL", "REMITWATCH_EMA_PAYER_ALIASES", "REMITWATCH_EMA_LEDGER",
              "REMITWATCH_EMA_REPORT_KEEP", "REMITWATCH_EMA_CLOSES"):
        monkeypatch.delenv(k, raising=False)
    ec._LAST_POST.clear()
    states._RESPONSE_CACHE.clear()
    states._RECOVERY_CACHE.clear()
    if kind == "compact":
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setenv("REMITWATCH_EMA_REPORTS", "all")
    s, lg = B._store(tmp_path, kind, monkeypatch)
    detect.ensure_schema(s.conn)
    return s, lg


def _added_and_taken_back(s, lg, tmp_path, *, ema=77.23, neg_cas=True, ref="ZZ1", other_claim=False, icn=None) -> str:
    """One payment (deposit $77.23): claim 1's line paid $150.00, its CAS CO-45 $36.63 and CO-100 -$72.77 (the payer added
    $72.77 to the line), and a PLB WO of $72.77 on the same remittance took it back. EMA linked the claim, posted `ema` from
    the payer under a check no 835 carries ('P9') six days later, and shows $0 open. Twins: no negative CAS on the line (a
    $186.63 charge paid $150.00), or the reference naming another claim on file (claim 7, paid before)."""
    if other_claim:
        U.remit(s, trace="880000071", paid_on="2026-02-10",
                claims=[{"pcn": F.claim_id(7), "lines": [U.ln("99212", 120, 72.77, [("CO", "45", 47.23)])]}])
    lines = ([U.ln("99214", 113.86, 150.00, [("CO", "45", 36.63), ("CO", "100", -72.77)])] if neg_cas else
             [U.ln("99214", 186.63, 150.00, [("CO", "45", 36.63)])])
    tk = U.remit(s, trace=T1, paid_on="2026-03-28", plb=[("WO", ref, 72.77)], claims=[{"pcn": F.claim_id(1), "icn": icn, "lines": lines}])
    rows = [U.charge(F.link_no(1), cpt="99214", amount=113.86 if neg_cas else 186.63),
            U.pay(F.link_no(1), "P9", ema, cpt="99214", posted=D(2026, 4, 3)),
            U.F.production_row(link=F.link_no(1), cpt="99214", reason="CO-45", contractual=36.63 if neg_cas else 109.40,
                               posted=D(2026, 4, 3), status="Resolved/Other")]
    if other_claim:
        rows += [U.charge(F.link_no(7), cpt="99212", amount=120), U.pay(F.link_no(7), "880000071", 72.77, cpt="99212", posted=D(2026, 2, 12))]
    U.load(s, lg, tmp_path, rows + [U.later()], U.pairs(1, 7) if other_claim else U.pairs(1))
    return tk


@pytest.mark.parametrize("kind", KINDS)
def test_p4_money_added_and_taken_back_on_the_same_remittance_is_nothing_to_post(tmp_path, monkeypatch, kind):
    """d63b9851: the payment's claim paid $150.00, but $72.77 of it the payer added to the line (CO-100 -$72.77) and took
    back on the same remittance (PLB WO $72.77, naming no claim): the deposit was $77.23, and EMA posted the $77.23 under
    another check six days later. Nothing to post: no item, the $72.77 counted apart (offset_self)."""
    s, lg = _unposted_store(tmp_path, monkeypatch, kind)
    tk = _added_and_taken_back(s, lg, tmp_path)
    U.run(s)
    assert U.unposted(s, tk) == [], [(f["title"], f["shortfall_cents"]) for f in U.unposted(s, tk)]
    got = U.summary(s)
    assert got["offset_self_n"] == 1 and got["offset_self_cents"] == 7277, got
    assert got["n"] == 0 and got["short_n"] == 0, got
    lg.close()


@pytest.mark.parametrize("kind", KINDS)
def test_p4_an_item_listed_before_is_closed_as_done_with_the_remittance_and_emas_postings_as_proof(tmp_path, monkeypatch, kind):
    """The item an earlier release listed at $72.77 ('not posted in EMA') is not dropped: the next run closes it as done
    (posted_net_of_own_offset) with the 835's add-on, the PLB that took it back and EMA's posting as its proof rows."""
    s, lg = _unposted_store(tmp_path, monkeypatch, kind)
    tk = _added_and_taken_back(s, lg, tmp_path)
    if hasattr(ec, "_own_offsets"):
        monkeypatch.setattr(ec, "_own_offsets", lambda *a, **k: {})      # the earlier release: no own offset
    U.run(s)
    before = U.unposted(s, tk)
    assert len(before) == 1 and before[0]["shortfall_cents"] == 7277 and before[0]["work_state"] == "work_now", before
    fid = before[0]["finding_id"]
    monkeypatch.undo()
    monkeypatch.setattr(U.er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_EMA_STRICT", "1")
    if kind == "compact":
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setenv("REMITWATCH_EMA_REPORTS", "all")
    U.run(s, today="2026-05-04")
    after = {f["finding_id"]: f for f in U.unposted(s, tk)}
    assert fid in after, "the item left with no state and no proof"
    f = after[fid]
    assert (f["work_state"], f["state_rule"]) == ("done", "posted_net_of_own_offset"), (f["work_state"], f["state_rule"], f["state_basis"])
    assert "$72.77" in f["state_basis"] and "PLB WO" in f["state_basis"] and "nothing to post" in f["state_basis"], f["state_basis"]
    s.conn.row_factory = sqlite3.Row
    x = states.state_of(s.conn, dict(s.conn.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone()), today="2026-05-04")
    sources = [r["source"] for r in x["evidence"]]
    assert sources.count("835") == 2 and "production" in sources, x["evidence"]
    assert any("CO-100" in r["text"] for r in x["evidence"]) and any("ending P9" in r["text"] for r in x["evidence"]), x["evidence"]
    assert not s.conn.execute("SELECT 1 FROM finding_events WHERE finding_id=? AND kind='kept_by_selfcheck'", (fid,)).fetchone()
    from tests.test_story import plain
    out = story.explain(s.conn, fid, ledger=None, today="2026-05-04")
    plain(out)
    assert out["next_step"]["route"] == "nothing", out["next_step"]
    lg.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("twin, cents", [("ema_short", 3723), ("other_claim", 7277), ("no_cas", 7277)])
def test_p4_the_twins_that_must_still_be_listed(tmp_path, monkeypatch, kind, twin, cents):
    """EMA posted only $40.00: $37.23 is still to post. The PLB names another claim on file (claim 7): a recoupment of
    that claim, never this line's add-on: listed. No negative CAS on the line: the PLB took back something else: listed."""
    s, lg = _unposted_store(tmp_path, monkeypatch, kind)
    kw = {"ema_short": dict(ema=40.00), "other_claim": dict(other_claim=True, ref=F.claim_id(7)), "no_cas": dict(neg_cas=False)}[twin]
    tk = _added_and_taken_back(s, lg, tmp_path, **kw)
    U.run(s)
    got = U.unposted(s, tk)
    assert len(got) == 1 and got[0]["shortfall_cents"] == cents and got[0]["work_state"] == "work_now", \
        [(f["title"], f["shortfall_cents"], f["work_state"]) for f in got]
    lg.close()


@pytest.mark.parametrize("kind", KINDS)
def test_p4_a_reversals_negative_cas_is_no_add_on(tmp_path, monkeypatch, kind):
    """The payer paid claim 1 $77.23 on Mar 10 (CO-45 $72.77). Its payment of Mar 28 reverses that answer (status 22, the
    CO-45 coming back as -$72.77), pays the claim $150.00 in full, and takes $72.77 back with a PLB WO naming no claim: a
    $0 deposit. The reversal's negative CAS undoes an earlier answer, it adds no money, so the PLB is no add-on taken back.
    EMA holds only the Mar 10 money: the $72.77 the new answer added on the claim is still to post (on the claim's line)."""
    s, lg = _unposted_store(tmp_path, monkeypatch, kind)
    U.remit(s, trace="880000310", paid_on="2026-03-10", claims=[{"pcn": F.claim_id(1), "lines": [U.ln("99214", 150, 77.23, [("CO", "45", 72.77)])]}])
    tk = U.remit(s, trace=T1, paid_on="2026-03-28", plb=[("WO", "ZZ1", 72.77)], claims=[
        {"pcn": F.claim_id(1), "status": "22", "lines": [U.ln("99214", -150, -77.23, [("CO", "45", -72.77)])]},
        {"pcn": F.claim_id(1), "lines": [U.ln("99214", 150, 150.00, [])]}])
    rows = [U.charge(F.link_no(1), cpt="99214", amount=150), U.pay(F.link_no(1), "880000310", 77.23, cpt="99214", posted=D(2026, 3, 12))]
    U.load(s, lg, tmp_path, rows + [U.later()], U.pairs(1))
    U.run(s)
    got = U.unposted(s, tk)
    assert len(got) == 1 and got[0]["shortfall_cents"] == 7277, [(f["title"], f["shortfall_cents"]) for f in got]
    lg.close()


@pytest.mark.parametrize("kind", KINDS)
def test_p4_a_plb_naming_the_payments_own_claim_takes_that_claims_money_back(tmp_path, monkeypatch, kind):
    """The PLB WO names the payment's own claim (claim 1) and no line carries a negative CAS: the payer paid the claim
    $150.00 and took $72.77 of it back on the same remittance. EMA holds the $77.23 it kept: nothing to post."""
    s, lg = _unposted_store(tmp_path, monkeypatch, kind)
    tk = _added_and_taken_back(s, lg, tmp_path, neg_cas=False, ref=F.claim_id(1))
    U.run(s)
    assert U.unposted(s, tk) == [], [(f["title"], f["shortfall_cents"]) for f in U.unposted(s, tk)]
    assert U.summary(s)["offset_self_cents"] == 7277
    lg.close()


@pytest.mark.parametrize("kind", KINDS)
def test_p4_a_plb_is_matched_by_its_own_payments_lines_never_by_another_payment_of_the_same_bill(tmp_path, monkeypatch, kind):
    """Two payments of the same bill (claim 1 and its resubmission), each with a PLB WO, both judged in one pass. The
    earlier one added $52.77 to its line (CO-100 -$52.77) and took it back by its own PLB: its own offset. The later one
    added $20.00 and took $72.77 back: its add-on does not match its PLB, so its $72.77 is no add-on taken back, however
    the two payments' add-ons sum ($72.77). No EMA claim is on file: what each payment kept and did not take back itself
    is missing."""
    s, lg = _unposted_store(tmp_path, monkeypatch, kind)
    early = U.remit(s, trace="880000310", paid_on="2026-03-10", plb=[("WO", "ZZ2", 52.77)], claims=[
        {"pcn": F.claim_id(1, sub=2), "lines": [U.ln("99214", 150, 100.00, [("CO", "45", 102.77), ("CO", "100", -52.77)])]}])
    late = U.remit(s, trace=T1, paid_on="2026-03-28", plb=[("WO", "ZZ1", 72.77)], claims=[
        {"pcn": F.claim_id(1), "lines": [U.ln("99214", 186.63, 150.00, [("CO", "45", 56.63), ("CO", "100", -20.00)])]}])
    got = ec._claims_unposted(s.conn, [{"tk": early, "paid_on": "2026-03-10"}, {"tk": late, "paid_on": "2026-03-28"}])
    assert (got[early]["offset_self"], got[early]["missing"]) == (5277, 4723), got[early]
    assert (got[late]["offset_self"], got[late]["missing"]) == (0, 15000), got[late]
    lg.close()


# ========================================================== P5: filed late, shown by EMA's own charge-entry date
from remitwatch import codes as C  # noqa: E402
from tests.test_guard_jlm import _send837, _tables_837  # noqa: E402

VA_GROUP, VA_835 = "VA Community Care", "VA CCN OPTUM"


def _va_limit(dos: str) -> str:
    return C.window_end(dos, C.filing_rule(VA_GROUP, "va"))


def same_day_visit(dos: D, link: int = 61) -> dict:
    """Another patient's visit on the same day, charged the next: in a file with it, EMA's Production reads as an export by
    service date (its postings start with its services), which holds every posting of the service up to its as_of."""
    return charge(F.link_no(link), cpt="99212", patient=3, svc=dos, posted=dos + dt.timedelta(days=1))


def ema_denied_late(s, ledger, tmp_path, *, dos: D, entered: D, denied: D, extra=(), patient=1, reach=True, write_off=True):
    """An EMA_DENIED item (no 835, no 837): VA Community Care's CO-29 posted in EMA on `denied` for 99213 of `dos`, whose
    charge first went into EMA on `entered`. With `reach`, EMA's Production on file is an export by service date that holds
    every posting of the service; without it, an export by posted date that starts with that charge entry (an entry made
    before it, then voided, is not in it). Without `write_off`, EMA holds the payer's $0 and no write-off of the charge."""
    lk = F.link_no(1)
    item(s, signal="EMA_DENIED", category="denial", carc="29", procedure_code="99213", billed_code="99213",
         service_date=dos.isoformat(), payment_date=None, line_key=None, claim_key=None, transaction_key=None,
         payer_name=F.PAYERS["va"], payer_group=VA_GROUP, payer_kind="va", ema_link=lk, charge_cents=15000,
         expected_cents=9000, shortfall_cents=9000, appeal_deadline=(denied + dt.timedelta(days=120)).isoformat(),
         patient_control_number=F.claim_id(1), evidence={"ema_link": lk, "lines": [["99213", dos.isoformat(), 15000]]})
    who = {"patient": patient, "svc": dos, "payer": F.PAYERS["va"], "primary": F.PAYERS["va"]}
    rows = [charge(lk, posted=entered, primary=F.PAYERS["va"], patient=patient, svc=dos), pay(lk, "VA-CHK-1", 0, posted=denied, **who)]
    if write_off:
        rows.append(adj(lk, "CO-29", 150, posted=denied, status="Denied", **who))
    load(s, ledger, tmp_path, rows + ([same_day_visit(dos)] if reach else []) + list(extra)
         + [later(posted=denied + dt.timedelta(days=10))])


def test_p5_an_ema_denial_whose_charge_went_into_ema_after_the_limit_is_lost(store, ledger, tmp_path):
    """The sweep's seven VA Community Care items: no 837 and no 835 on file, so the rule that dates the first send by the
    837 could prove nothing. EMA's own charge entry bounds the first send (the practice bills from EMA): entered on
    Aug 23, 2025, after VA's 180 days from Jan 10 (Jul 9). Expired, filed_late, with the charge entry, the limit and the
    CO-29 as its three proof rows."""
    from remitwatch import ema_reports as er
    ema_denied_late(store, ledger, tmp_path, dos=D(2025, 1, 10), entered=D(2025, 8, 23), denied=D(2025, 9, 4))
    assert [b["scope"] for b in er.coverage(store.conn)["production"]] == ["service"]     # it holds every posting of the service
    x = st(store, "2025-10-01")
    assert (x["work_state"], x["rule"]) == ("expired", "filed_late"), (x["work_state"], x["rule"], x["state_basis"])
    assert [r["source"] for r in x["evidence"]] == ["production", "codes", "production"], x["evidence"]
    assert "Charge first entered in EMA on Aug 23, 2025" in x["evidence"][0]["text"], x["evidence"]
    assert "Jul 9, 2025" in x["state_basis"] and "CO-29 is right" in x["state_basis"], x["state_basis"]
    assert x["closed_on"] == "2025-07-09"


def test_p5_a_charge_entry_proves_nothing_where_emas_reports_do_not_hold_the_service_back_to_its_date(store, ledger, tmp_path):
    """EMA's Production on file is an export by posted date that starts with the charge entry of Aug 23, 2025: an entry
    made inside VA's limit and voided before that day would not be in it, so the entry EMA shows after the limit proves no
    late filing. Listed. (The same entry in an export by service date, which holds every posting of the service, is lost:
    the test above.)"""
    from remitwatch import ema_reports as er
    ema_denied_late(store, ledger, tmp_path, dos=D(2025, 1, 10), entered=D(2025, 8, 23), denied=D(2025, 9, 4), reach=False)
    assert [b["scope"] for b in er.coverage(store.conn)["production"]] == ["posted"]
    x = st(store, "2025-10-01")
    assert x["rule"] != "filed_late" and listed(x, "2025-10-01"), (x["work_state"], x["rule"], x["state_basis"])


def test_p5_how_far_emas_reports_hold_every_posting_of_a_service():
    """An export by service date holds the service's postings up to its as_of; exports by posted date carry that on while
    they meet, in any order; a gap stops it; an export that starts after the service, or ends before it, holds none."""
    from remitwatch.stakes import _held_through
    svc = {"scope": "service", "svc_lo": "2025-01-02", "svc_hi": "2025-12-31", "as_of": "2025-06-30"}
    p1 = {"scope": "posted", "posted_lo": "2025-07-01", "posted_hi": "2025-09-30"}
    p2 = {"scope": "posted", "posted_lo": "2025-10-01", "posted_hi": "2025-12-31"}
    gap = {"scope": "posted", "posted_lo": "2025-10-05", "posted_hi": "2025-12-31"}
    assert _held_through([svc], "2025-01-10") == "2025-06-30"
    assert _held_through([p2, svc, p1], "2025-01-10") == "2025-12-31"
    assert _held_through([svc, p1, gap], "2025-01-10") == "2025-09-30"        # Oct 1 to 4 is on no report
    assert _held_through([svc], "2024-12-30") is None                          # a service before the export's first day
    assert _held_through([p1], "2025-01-10") is None                           # an export by posted date that starts later
    assert _held_through([{"scope": "posted", "posted_lo": "2024-01-01", "posted_hi": "2024-12-31"}], "2025-01-10") is None
    assert _held_through([{"scope": "posted", "posted_lo": "2025-01-01", "posted_hi": "2025-03-31"}], "2025-01-10") == "2025-03-31"
    assert _held_through([], "2025-01-10") is None
    leap = {"scope": "service", "svc_lo": "2024-02-29", "svc_hi": "2024-12-31", "as_of": "2025-01-15"}
    assert _held_through([leap], "2024-02-29") == _held_through([leap], "2024-12-31") == "2025-01-15"
    assert _held_through([leap], "2025-01-01") is None


def test_p5_a_charge_entered_in_time_or_an_earlier_voided_claim_in_time_keeps_it_listed(store, ledger, tmp_path):
    """Entered six days after the service: the CO-29 may be wrong, listed. And the same code entered for the same person
    and day on an earlier EMA claim, inside the limit, then voided: the first send could be that one's, listed."""
    ema_denied_late(store, ledger, tmp_path, dos=D(2025, 1, 10), entered=D(2025, 1, 16), denied=D(2025, 9, 4))
    x = st(store, "2025-10-01")
    assert x["rule"] != "filed_late" and listed(x, "2025-10-01"), (x["work_state"], x["rule"], x["state_basis"])


def test_p5_an_earlier_voided_ema_claim_of_the_same_person_and_day_inside_the_limit_keeps_it_listed(store, ledger, tmp_path):
    early = F.link_no(2)
    ema_denied_late(store, ledger, tmp_path, dos=D(2025, 1, 10), entered=D(2025, 8, 23), denied=D(2025, 9, 4),
                    extra=[charge(early, patient=1, svc=D(2025, 1, 10), posted=D(2025, 2, 3), primary=F.PAYERS["va"]),
                           charge(early, patient=1, svc=D(2025, 1, 10), amount=-150, units=-1.0, posted=D(2025, 8, 20),
                                  primary=F.PAYERS["va"])])
    x = st(store, "2025-10-01")
    assert x["rule"] != "filed_late" and listed(x, "2025-10-01"), (x["work_state"], x["rule"], x["state_basis"])


def test_p5_an_837_of_the_bill_inside_the_limit_keeps_it_listed(store, ledger, tmp_path):
    """An 837 of the bill to another payer inside VA's limit (the first send): proof of timely filing, listed."""
    _tables_837(store)
    _send837(store, "K0", F.claim_id(1), "2025-01-20", [("99213", "", 1, "2025-01-10")], payer="MEDICARE KY", payer_id="15102",
             sub="M-VA-1")
    ema_denied_late(store, ledger, tmp_path, dos=D(2025, 1, 10), entered=D(2025, 8, 23), denied=D(2025, 9, 4))
    x = st(store, "2025-10-01")
    assert x["rule"] != "filed_late" and listed(x, "2025-10-01"), (x["work_state"], x["rule"], x["state_basis"])


@pytest.mark.parametrize("sent, reach, rule", [("2025-08-28", True, "filed_late"), ("2025-08-28", False, None), ("2025-01-20", True, None)],
                         ids=["sent_after_it", "an_entry_voided_before_the_report_begins", "sent_inside_it"])
def test_p5_a_claim_on_file_sent_after_the_limit_leaves_the_charge_entry_its_proof(store, ledger, tmp_path, sent, reach, rule):
    """The only 837 on file is this claim's own, five days after its charge went into EMA, and the 837s on file begin that day: an earlier
    send could lie before them, so they alone prove nothing. EMA's charge entry does, as it does where no 837 is on file (1 Jan 2027: once the
    page of a refusal only EMA shows read our own claim, six lost treatments came back on the list). Not where EMA's reports could hide an
    earlier entry, nor where the claim left inside the limit."""
    _tables_837(store)
    _send837(store, "K0", F.claim_id(1), sent, [("99213", "", 1, "2025-01-10")], payer=VA_835, payer_id="VACCN", sub="M-VA-1")
    ema_denied_late(store, ledger, tmp_path, dos=D(2025, 1, 10), entered=D(2025, 8, 23), denied=D(2025, 9, 4), reach=reach)
    store.conn.execute("UPDATE findings SET payment_date = '2025-09-04'")       # (the day EMA posted the refusal, as detection gives it)
    store.conn.commit()
    x = st(store, "2025-10-01")
    if rule:
        assert (x["work_state"], x["rule"], x["closed_on"]) == ("expired", rule, "2025-07-09"), (x["work_state"], x["rule"], x["state_basis"])
        assert "the charge first went into EMA on Aug 23, 2025" in x["state_basis"], x["state_basis"]
    else:
        assert x["rule"] != "filed_late" and listed(x, "2025-10-01"), (x["work_state"], x["rule"], x["state_basis"])


def test_p5_a_claim_sent_in_time_with_no_member_number_still_says_so(store, ledger, tmp_path):
    """This claim's own file, sent ten days after the visit, names no member number, so no search by the member finds it. It went out in time: EMA's later
    charge entry (the charge was entered anew) proves nothing."""
    _tables_837(store)
    _send837(store, "K0", F.claim_id(1), "2025-01-20", [("99213", "", 1, "2025-01-10")], payer=VA_835, payer_id="VACCN", sub="M-VA-1")
    store.conn.execute("UPDATE claims_837 SET subscriber_id = NULL")
    store.conn.commit()
    ema_denied_late(store, ledger, tmp_path, dos=D(2025, 1, 10), entered=D(2025, 8, 23), denied=D(2025, 9, 4))
    store.conn.execute("UPDATE findings SET payment_date = '2025-09-04'")
    store.conn.commit()
    x = st(store, "2025-10-01")
    assert x["rule"] != "filed_late" and listed(x, "2025-10-01"), (x["work_state"], x["rule"], x["state_basis"])


def test_p5_another_patients_claim_whose_id_starts_with_this_bill_is_not_one_of_its_sends(store, ledger, tmp_path):
    """P5 counts every 837 of the bill's subscribers for the code and day as a send. Another patient's claim whose id
    starts with this bill, sent inside VA's limit, is not one: this claim (no 837 of its own) is still lost on EMA's
    charge entry."""
    _tables_837(store)
    _send837(store, "O1", J.LONG, "2025-01-20", [("99213", "", 1, "2025-01-10")], payer="MEDICARE KY", payer_id="15102",
             sub="M-VA-9")
    ema_denied_late(store, ledger, tmp_path, dos=D(2025, 1, 10), entered=D(2025, 8, 23), denied=D(2025, 9, 4))
    x = st(store, "2025-10-01")
    assert (x["work_state"], x["rule"]) == ("expired", "filed_late"), (x["work_state"], x["rule"], x["state_basis"])


def test_p5_a_whole_claim_denial_with_no_code_dated_by_emas_charge_entry(store, ledger, tmp_path):
    """The sweep's five Anthem whole-claim CO-29 denials (no procedure code on the item): Anthem's 90 days from Mar 2,
    2026; the charge went into EMA 108 days after the service. Expired, filed_late."""
    dos = D(2026, 3, 2)
    entered = dos + dt.timedelta(days=108)
    tk = remit(store, trace=F.check_no(1), paid_on="2026-07-10", claims=[
        {"pcn": F.claim_id(1), "status": "4", "received": None,
         "lines": [ln("99213", 150, 0, [("CO", "29", 150)]), ln("17110", 210, 0, [("CO", "29", 210)])]}])
    item(store, signal="CLAIM_DENIED_UNPAID", category="denial", carc="29", procedure_code=None, billed_code=None, line_key=None,
         claim_key=f"{tk}-0", transaction_key=tk, payment_date="2026-07-10", charge_cents=36000, ema_link=F.link_no(1),
         evidence={"codes": ["99213", "17110"], "unpaid": [["17110", dos.isoformat()], ["99213", dos.isoformat()]],
                   "ema_link": F.link_no(1)})
    load(store, ledger, tmp_path, [charge(F.link_no(1), posted=entered), charge(F.link_no(1), cpt="17110", amount=210, posted=entered),
                                   same_day_visit(dos), later(posted=D(2026, 7, 20))])
    x = st(store, "2026-08-01")
    assert (x["work_state"], x["rule"]) == ("expired", "filed_late"), (x["work_state"], x["rule"], x["state_basis"])
    assert x["evidence"][0]["source"] == "production" and x["evidence"][-1]["source"] == "835", x["evidence"]
    # the payer's own 835 says it received the claim inside its 90 days (a send EMA's dates cannot show): listed
    store.conn.execute("UPDATE claims SET received_date = ? WHERE transaction_key = ?", ((dos + dt.timedelta(days=80)).isoformat(), tk))
    store.conn.commit()
    y = st(store, "2026-08-01")
    assert y["rule"] != "filed_late" and listed(y, "2026-08-01"), (y["work_state"], y["rule"], y["state_basis"])


def test_p5_leap_day_and_year_end_services_turn_on_the_limits_last_day(store, ledger, tmp_path):
    """Services on Feb 29, 2024 and Dec 31, 2024 (VA's 180 days): a charge entered the day after the limit is lost; one
    entered on the limit's last day is listed."""
    for n, dos in ((1, D(2024, 2, 29)), (2, D(2024, 12, 31))):
        lim = D.fromisoformat(_va_limit(dos.isoformat()))
        for on, late in ((lim + dt.timedelta(days=1), True), (lim, False)):
            store.conn.execute("DELETE FROM findings")
            store.conn.commit()
            sub = tmp_path / f"{n}-{late}"
            sub.mkdir()
            from remitwatch import ema_ledger as el
            lg = el.Ledger.open(str(sub / "ema_ledger.sqlite"))
            try:
                for t in ("ema_lines", "ema_line_payments", "ema_line_reasons", "ema_link_map", "ema_link_events"):
                    store.conn.execute(f"DELETE FROM {t}")
                store.conn.commit()
                ema_denied_late(store, lg, sub, dos=dos, entered=on, denied=lim + dt.timedelta(days=20))
                today = (lim + dt.timedelta(days=40)).isoformat()
                x = st(store, today)
                assert (x["rule"] == "filed_late") is late, (dos, on, x["work_state"], x["rule"], x["state_basis"])
            finally:
                lg.close()


# ========================================== P6: an authorization denial past its window when the claim carried the number
from tests import test_guard_jlm as J  # noqa: E402

AUTH_DOS, AUTH_ANSWER, AUTH_TODAY = "2024-12-10", "2025-01-01", "2025-12-01"


def _auth_world(s, *, prior_auth: str | None, carc: str = "197", rmk=()) -> None:
    """Anthem's Medicare Advantage plan denied 11102 CO-197 (or CO-`carc`, with the remarks `rmk`) on Jan 1, 2025 (its 120
    days to dispute end May 1, 2025); a corrected claim may go within a year of the Dec 10, 2024 service (Dec 10, 2025).
    The bill's 837 carried authorization `prior_auth` (or none)."""
    _tables_837(s)
    _send837(s, "A0", F.claim_id(9), "2024-11-01", [("99212", "", 1, "2024-10-30")], sub="OTHER")    # the 837s reach back
    _send837(s, "A1", F.claim_id(1), "2024-12-12", [("11102", "", 1, AUTH_DOS)], payer="ANTHEM BLUE CROSS", payer_id="00560",
             sub="M-AUTH-1", prior_auth=prior_auth)
    remit(s, trace=F.check_no(1), paid_on=AUTH_ANSWER, payer="ANTHEM BLUE CROSS", claims=[
        {"pcn": F.claim_id(1), "cfi": "16", "received": "2024-12-16",
         "lines": [ln("11102", 180, 0, [("CO", carc, 180)], svc=AUTH_DOS, rmk=rmk)]}])


def _auth_item(s) -> dict:
    rows = [r for r in J.run(s, "r1", AUTH_TODAY).values() if r["signal"] == "DENIED_AUTH"]
    assert len(rows) == 1, [(r["signal"], r["work_state"]) for r in J.run(s, "r1b", AUTH_TODAY).values()]
    return rows[0]


@pytest.mark.parametrize("kind", KINDS)
def test_p6_an_authorization_denial_past_its_window_when_the_claim_carried_one_is_lost(tmp_path, kind):
    """The sweep's four items: the corrected-claim route ('a corrected claim with what was missing, such as the
    authorization number, can still go') kept them listed past the dispute window, though every claim sent carried an
    authorization number: a corrected claim has nothing new to add. Expired (auth_on_claim), with the 837, the CO-197 and
    the dispute window as its proof."""
    s = J._store(tmp_path, kind)
    _auth_world(s, prior_auth="A1")
    f = _auth_item(s)
    assert "corrected claim" not in (f.get("deadline_basis") or ""), f["deadline_basis"]
    assert (f["work_state"], f["state_rule"]) == ("expired", "auth_on_claim"), (f["work_state"], f["state_rule"], f["state_basis"])
    assert "May 1, 2025" in f["state_basis"] and "nothing new to add" in f["state_basis"], f["state_basis"]
    s.conn.row_factory = sqlite3.Row
    x = states.state_of(s.conn, dict(s.conn.execute("SELECT * FROM findings WHERE finding_id=?", (f["finding_id"],)).fetchone()),
                        today=AUTH_TODAY)
    assert [r["source"] for r in x["evidence"]] == ["837", "835", "codes"], x["evidence"]
    assert "authorization number" in x["evidence"][0]["text"] and "CO-197" in x["evidence"][1]["text"], x["evidence"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("theirs", ["A99999", None])
def test_p6_another_patients_claim_whose_id_starts_with_this_bill_is_not_one_of_its_sends(tmp_path, kind, theirs):
    """P6 counts the bill's sends and the numbers they carried. Another patient's claim whose id starts with this bill
    (one day earlier, with a number or without one) is not a send of it: this claim, sent once with its number, is lost
    the same way, its own send the proof (never 'every one of its 2 sends', never the other claim's day)."""
    s = J._store(tmp_path, kind)
    _auth_world(s, prior_auth="A1")
    _send837(s, "O1", J.LONG, "2024-12-11", [("11102", "", 1, AUTH_DOS)], payer="ANTHEM BLUE CROSS", payer_id="00560",
             sub="M-AUTH-9", prior_auth=theirs)
    f = _auth_item(s)
    assert (f["work_state"], f["state_rule"]) == ("expired", "auth_on_claim"), (f["work_state"], f["state_rule"], f["state_basis"])
    s.conn.row_factory = sqlite3.Row
    x = states.state_of(s.conn, dict(s.conn.execute("SELECT * FROM findings WHERE finding_id=?", (f["finding_id"],)).fetchone()),
                        today=AUTH_TODAY)
    first = x["evidence"][0]
    assert first["source"] == "837" and first["date"] == "2024-12-12" and "every one" not in first["text"], x["evidence"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_p6_no_number_on_the_claim_or_a_persons_retro_authorization_keeps_the_corrected_route(tmp_path, kind):
    """No authorization number on the 837: a corrected claim with one is a real route, listed until Dec 10, 2025. And a
    person who recorded a retro authorization on the item (an action on it): the corrected route reopens, listed."""
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    s = J._store(tmp_path / "a", kind)
    _auth_world(s, prior_auth=None)
    f = _auth_item(s)
    assert f["work_state"] == "work_now" and f["state_rule"] != "auth_on_claim", (f["work_state"], f["state_rule"], f["state_basis"])
    s.close()
    s = J._store(tmp_path / "b", kind)
    _auth_world(s, prior_auth="A1")
    fid = _auth_item(s)["finding_id"]
    assert actions.apply_event(s.conn, {"finding_id": fid, "event": "note", "note": "Retro authorization R-77 issued by the plan",
                                        "actor": "Biller One", "at": "2025-11-20T15:00:00+00:00"})
    s.conn.commit()
    f = J.run(s, "r2", AUTH_TODAY)[fid]
    assert f["work_state"] == "work_now" and f["state_rule"] != "auth_on_claim", (f["work_state"], f["state_rule"], f["state_basis"])
    assert "corrected claim" in (f.get("deadline_basis") or ""), f["deadline_basis"]
    s.close()


def test_p6_an_appeal_recorded_in_emas_ar_keeps_the_item_with_its_work(store, ledger, tmp_path):
    """Work recorded in EMA's A/R after the denial (a billing note: the plan called, an appeal sent) is a person's work on
    the item, whoever did it: the corrected route stays open and the item is decided by its work, never closed as lost by
    this rule. Without the note the same item is expired (auth_on_claim)."""
    _auth_world(store, prior_auth="A1")
    tk = store.conn.execute("SELECT transaction_key FROM transactions WHERE trace_number=?", (F.check_no(1),)).fetchone()[0]
    item(store, signal="DENIED_AUTH", carc="197", procedure_code="11102", billed_code="11102", service_date=AUTH_DOS,
         payment_date=AUTH_ANSWER, payer_name="ANTHEM BLUE CROSS", payer_group="Anthem / BCBS Medicare Advantage",
         payer_kind="medicare_advantage", charge_cents=18000, line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk,
         appeal_deadline="2025-05-01")
    x = st(store, AUTH_TODAY)
    assert (x["work_state"], x["rule"]) == ("expired", "auth_on_claim"), (x["work_state"], x["rule"], x["state_basis"])
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="11102", amount=180, svc=D(2024, 12, 10), posted=D(2024, 12, 11)),
                                   later(posted=D(2025, 11, 20))],
         ar_rows=[F.ar_row(claim=F.claim_id(1), link=F.link_no(1), status="Denied", denial=180, current=180, aging=D(2025, 11, 20),
                           svc=D(2024, 12, 10), cpt="11102", note="11/18/2025 called the plan, appeal sent with the retro authorization")])
    y = st(store, AUTH_TODAY)
    assert y["rule"] != "auth_on_claim" and y["work_state"] in ("work_now", "waiting"), (y["work_state"], y["rule"], y["state_basis"])


def test_the_new_states_read_plainly_in_the_drawer(store, ledger, tmp_path):
    """The drawer's story, verdict and next step of a clean-up (P1), a filed-late EMA denial (P5) and an authorization
    denial whose window closed (P6) keep the wording rules (no em dashes, no ISO dates, zero as $0) and offer no work."""
    from tests.test_story import plain
    sweep_world(store, ledger, tmp_path, n=10)
    out = story.explain(store.conn, "F1", ledger=None, today=TODAY)
    plain(out)
    assert out["next_step"]["route"] == "nothing", out["next_step"]
    store.conn.execute("DELETE FROM findings")
    store.conn.commit()
    sub = tmp_path / "p5"
    sub.mkdir()
    from remitwatch import ema_ledger as el
    lg = el.Ledger.open(str(sub / "ema_ledger.sqlite"))
    try:
        for t in ("ema_lines", "ema_line_payments", "ema_line_reasons", "ema_link_map", "ema_link_events"):
            store.conn.execute(f"DELETE FROM {t}")
        store.conn.commit()
        ema_denied_late(store, lg, sub, dos=D(2025, 1, 10), entered=D(2025, 8, 23), denied=D(2025, 9, 4))
        assert st(store, "2025-10-01")["rule"] == "filed_late"
        out = story.explain(store.conn, "F1", ledger=None, today="2025-10-01")
        plain(out)
        assert out["next_step"]["route"] == "nothing", out["next_step"]
    finally:
        lg.close()
    store.conn.execute("DELETE FROM findings")
    store.conn.commit()
    _auth_world(store, prior_auth="A1")
    tk = store.conn.execute("SELECT transaction_key FROM transactions WHERE trace_number=?", (F.check_no(1),)).fetchone()[0]
    item(store, signal="DENIED_AUTH", carc="197", procedure_code="11102", billed_code="11102", service_date=AUTH_DOS,
         payment_date=AUTH_ANSWER, payer_name="ANTHEM BLUE CROSS", payer_group="Anthem / BCBS Medicare Advantage",
         payer_kind="medicare_advantage", charge_cents=18000, line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk,
         appeal_deadline="2025-05-01")
    assert st(store, AUTH_TODAY)["rule"] == "auth_on_claim"
    out = story.explain(store.conn, "F1", ledger=None, today=AUTH_TODAY)
    plain(out)
    assert out["next_step"]["route"] == "nothing", out["next_step"]


# ============================================== the independent check of 3 Dec: nothing that truly needs work leaves the list
# (1) P5 and P6 closed an item as lost before the release's later rules read the money on EMA's line or a note that says the
# payer paid; (2) a newer answer of the claim by the payer did not bring P4's payment back; (3) P6 closed a denial whose own
# remittance says the number on the claim was invalid
from tests.test_guard_jlm import _timely_item  # noqa: E402
from tests.test_states import S, SVC, patient_pay  # noqa: E402

AUTH_SVC = D(2024, 12, 10)


def _auth_item_on_file(s, *, carc: str = "197", rmk=()) -> None:
    """The P6 item as detection saves it: Anthem's Medicare Advantage plan denied 11102 CO-197 (or CO-`carc` with the
    remarks `rmk`) on Jan 1, 2025 (its window to dispute closed May 1, 2025, the only deadline saved), and the bill's 837
    carried authorization A1."""
    _auth_world(s, prior_auth="A1", carc=carc, rmk=rmk)
    tk = s.conn.execute("SELECT transaction_key FROM transactions WHERE trace_number=?", (F.check_no(1),)).fetchone()[0]
    item(s, signal="DENIED_AUTH", carc=carc, rarc=",".join(rmk) or None, procedure_code="11102", billed_code="11102",
         service_date=AUTH_DOS, payment_date=AUTH_ANSWER, payer_name="ANTHEM BLUE CROSS", payer_group="Anthem / BCBS Medicare Advantage",
         payer_kind="medicare_advantage", charge_cents=18000, line_key=line_key(s, tk), claim_key=f"{tk}-0", transaction_key=tk,
         appeal_deadline="2025-05-01")


def _read_as_paid(s) -> None:
    """The A/R note reader read the line's billing note as saying the payer paid (note_kind 'paid'), as the model stores it."""
    s.conn.execute("UPDATE ema_ar SET note_kind = 'paid' WHERE has_note = 1")
    s.conn.commit()


@pytest.mark.parametrize("on_file", ["patient_paid", "note_paid"])
def test_m1_an_authorization_denial_the_patient_paid_or_a_note_calls_paid_is_never_closed_as_lost(store, ledger, tmp_path, on_file):
    """The check's probes 1 and 3. The P6 item (the claim carried the number, every window closed), and either EMA shows
    the payer's $0 and the patient's payment of the whole $180 with the line closed, or the line's billing note was read
    as saying the payer paid. CO-197 leaves the service on the practice: what the patient paid may be owed back ('appeal
    it, or refund the patient', patient_paid_co), and a note that says paid is checked in EMA first (note_says_paid). The
    release lists both; neither is closed as lost (auth_on_claim)."""
    _auth_item_on_file(store)
    if on_file == "patient_paid":
        load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="11102", amount=180, svc=AUTH_SVC, posted=D(2024, 12, 11)),
                                       pay(F.link_no(1), F.check_no(1), 0, cpt="11102", svc=AUTH_SVC, posted=D(2025, 1, 6)),
                                       patient_pay(180, cpt="11102", svc=AUTH_SVC, posted=D(2025, 2, 3)), later(posted=D(2025, 11, 20))])
    else:
        load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="11102", amount=180, svc=AUTH_SVC, posted=D(2024, 12, 11)),
                                       later(posted=D(2025, 11, 20))],
             ar_rows=[F.ar_row(claim=F.claim_id(1), link=F.link_no(1), status="Denied", denial=180, current=180,
                               aging=D(2025, 11, 20), svc=AUTH_SVC, cpt="11102", note="11/14/2025 payment issued per the plan")])
        _read_as_paid(store)
    x = st(store, AUTH_TODAY)
    want = {"patient_paid": "patient_paid_co", "note_paid": "note_says_paid"}[on_file]
    assert (x["work_state"], x["rule"]) == ("work_now", want), (x["work_state"], x["rule"], x["state_basis"])
    from tests.test_story import plain
    out = story.explain(store.conn, "F1", ledger=None, today=AUTH_TODAY)
    plain(out)
    assert out["next_step"]["route"] != "nothing", out["next_step"]         # the drawer offers the work: a refund, a check of EMA


def _whole_claim_late(s, *, dos: D) -> None:
    """Anthem's whole-claim CO-29 of Jul 10, 2026 (no code on the item, no 837): 99213 of `dos`, its charge entered in EMA
    108 days after the service, past Anthem's 90 days."""
    tk = remit(s, trace=F.check_no(1), paid_on="2026-07-10", claims=[
        {"pcn": F.claim_id(1), "status": "4", "received": None, "lines": [ln("99213", 150, 0, [("CO", "29", 150)], svc=dos.isoformat())]}])
    item(s, signal="CLAIM_DENIED_UNPAID", category="denial", carc="29", procedure_code=None, billed_code=None, line_key=None,
         claim_key=f"{tk}-0", transaction_key=tk, payment_date="2026-07-10", charge_cents=15000, ema_link=F.link_no(1),
         service_date=dos.isoformat(), evidence={"codes": ["99213"], "unpaid": [["99213", dos.isoformat()]], "ema_link": F.link_no(1)})


@pytest.mark.parametrize("route", ["ema_denied", "whole_claim", "837"])
def test_m1_what_the_patient_paid_on_a_claim_filed_late_stays_owed_back_never_lost(store, ledger, tmp_path, route):
    """The check's probe 2. A late filing leaves the service on the practice (CO-29): what the patient paid for it may be
    owed back, so EMA's line closed by the patient's payment keeps the item listed ('appeal it, or refund the patient',
    patient_paid_co), whatever proves the filing late: EMA's charge entry for VA's EMA denial (P5) or for Anthem's
    whole-claim denial (P5, the check's probe), or the 837 sent after UnitedHealthcare's 90 days (the release's own route,
    which closed it as lost too). Without the payment each is lost (the P5 tests, test_guard_jlm's O tests)."""
    if route == "ema_denied":
        dos = D(2025, 1, 10)
        ema_denied_late(store, ledger, tmp_path, dos=dos, entered=D(2025, 8, 23), denied=D(2025, 9, 4), write_off=False,
                        extra=[patient_pay(150, patient=1, svc=dos, posted=D(2025, 9, 15))])
        today = "2025-10-01"
    elif route == "whole_claim":
        dos = D(2026, 3, 2)
        _whole_claim_late(store, dos=dos)
        load(store, ledger, tmp_path, [charge(F.link_no(1), posted=dos + dt.timedelta(days=108)), same_day_visit(dos),
                                       patient_pay(150, posted=D(2026, 7, 15)), later(posted=D(2026, 7, 20))])
        today = "2026-08-01"
    else:
        _tables_837(store)
        _send837(store, "K0", F.claim_id(9), "2026-01-10", [("99212", "", 1, "2026-01-05")], sub="OTHER")   # the 837s reach back
        _timely_item(store, dos=S, paid_on="2026-06-15")
        _send837(store, "K1", F.claim_id(1), (SVC + dt.timedelta(days=92)).isoformat(), [("99213", "", 1, S)],
                 payer="UNITEDHEALTHCARE", payer_id="87726")
        load(store, ledger, tmp_path, [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 0, posted=D(2026, 6, 18)),
                                       patient_pay(150, posted=D(2026, 6, 25)), later(posted=D(2026, 6, 28))])
        today = "2026-07-01"
    x = st(store, today)
    assert (x["work_state"], x["rule"]) == ("work_now", "patient_paid_co"), (x["work_state"], x["rule"], x["state_basis"])
    assert "the patient is owed this back" in x["state_basis"], x["state_basis"]


def test_m1_a_note_read_as_paid_on_a_claim_filed_late_is_checked_in_ema_first(store, ledger, tmp_path):
    """VA's EMA denial filed late by EMA's charge entry (P5), and the line's billing note read as saying the payer paid:
    a person checks EMA first (note_says_paid), as the release lists it; never closed as lost on the note's line."""
    dos = D(2025, 1, 10)
    ema_denied_late(store, ledger, tmp_path, dos=dos, entered=D(2025, 8, 23), denied=D(2025, 9, 4), write_off=False)
    assert st(store, "2025-10-01")["rule"] == "filed_late"
    load(store, ledger, tmp_path, [], ar_rows=[F.ar_row(claim=F.claim_id(1), link=F.link_no(1), status="Denied", denial=150, current=150,
                                                        aging=D(2025, 9, 20), svc=dos, cpt="99213", patient=1,
                                                        note="9/18/2025 payment issued per the plan")])
    _read_as_paid(store)
    x = st(store, "2025-10-01")
    assert (x["work_state"], x["rule"]) == ("work_now", "note_says_paid"), (x["work_state"], x["rule"], x["state_basis"])


def _newer_answer(s, lg, tmp_path, *, payer: str = "BLUE CROSS TEST") -> None:
    """After the P4 payment (claim 1 paid $150.00 with CO-100 -$72.77, the PLB WO of $72.77 taking it back, EMA posting
    the $77.23 under P9): the same payer's remittance of Apr 20 reverses claim 1's $150.00 (status 22) and pays it again at
    $77.23 (CO-45 $36.63), with claim 2 ($100) on it, and EMA posts both under its check four days later (claim 1 net
    -$72.77), on a newer A/R and Production (EMA's whole export again, the earlier postings with the new). The payer's
    money on claim 1 is then $4.46 against its final word of $77.23. With another `payer`, that remittance is another
    company's answer of the same claims."""
    U.remit(s, trace="880000420", paid_on="2026-04-20", payer=payer, claims=[
        {"pcn": F.claim_id(1), "status": "22", "lines": [U.ln("99214", -113.86, -150.00, [("CO", "45", -36.63), ("CO", "100", 72.77)])]},
        {"pcn": F.claim_id(1), "lines": [U.ln("99214", 113.86, 77.23, [("CO", "45", 36.63)])]},
        {"pcn": F.claim_id(2), "lines": [U.ln("99213", 150, 100.00, [("CO", "45", 50.00)])]}])
    ar = [F.ar_row(claim=F.claim_id(n), link=F.link_no(n), svc=U.SVC, current=0, aging=D(2026, 4, 29)) for n in (1, 2)]
    U.load(s, lg, tmp_path, [U.charge(F.link_no(1), cpt="99214", amount=113.86), U.pay(F.link_no(1), "P9", 77.23, cpt="99214", posted=D(2026, 4, 3)),
                             U.F.production_row(link=F.link_no(1), cpt="99214", reason="CO-45", contractual=36.63, posted=D(2026, 4, 3),
                                                status="Resolved/Other"),
                             U.pay(F.link_no(1), "880000420", -72.77, cpt="99214", posted=D(2026, 4, 24)),
                             U.charge(F.link_no(2), amount=150), U.pay(F.link_no(2), "880000420", 100.00, posted=D(2026, 4, 24)),
                             U.later(posted=D(2026, 5, 2))], ar)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("newer", ["same_payer", "other_payer", "paper_copy"])
def test_m2_a_newer_answer_of_the_claim_by_the_payer_brings_the_add_on_back_to_the_list(tmp_path, monkeypatch, kind, newer):
    """The check's P4 probe: after the payment that added $72.77 and took it back by PLB, the payer reversed the claim's
    whole $150.00 and paid it again at $77.23. The add-on was taken back twice, so $72.77 of the payer's final word is not
    in hand. A newer processing of the claim by the payer brings the payment back to the release's rules: $72.77 listed,
    never counted away as the remittance's own offset. Not a newer answer: another company's answer of the same claims,
    or the same payment again on a paper check five days later (the same claim number, status and amounts: one payment on
    two remittances). The payment is still its own offset there, nothing listed."""
    s, lg = _unposted_store(tmp_path, monkeypatch, kind)
    tk = _added_and_taken_back(s, lg, tmp_path, icn="PCN-77")
    if newer == "paper_copy":
        U.remit(s, trace="880077231", paid_on="2026-04-02", method="CHK", plb=[("WO", "ZZ1", 72.77)], claims=[
            {"pcn": F.claim_id(1), "icn": "PCN-77", "lines": [U.ln("99214", 113.86, 150.00, [("CO", "45", 36.63), ("CO", "100", -72.77)])]}])
    else:
        _newer_answer(s, lg, tmp_path, payer="BLUE CROSS TEST" if newer == "same_payer" else "TESTCARE HEALTH")
    U.run(s, today="2026-05-04")
    got = U.unposted(s, tk)
    if newer != "same_payer":
        assert got == [] and U.summary(s)["offset_self_cents"] >= 7277, ([(f["title"], f["shortfall_cents"]) for f in got], U.summary(s))
        lg.close()
        return
    assert len(got) == 1 and got[0]["shortfall_cents"] == 7277 and got[0]["work_state"] == "work_now", \
        [(f["title"], f["shortfall_cents"], f["work_state"], f["state_rule"]) for f in got]
    assert "own_offset" not in json.loads(got[0]["evidence"] or "{}"), got[0]["evidence"]
    assert U.summary(s)["offset_self_cents"] == 0, U.summary(s)
    lg.close()


@pytest.mark.parametrize("kind", KINDS)
def test_m2_an_item_closed_as_posted_net_comes_back_when_the_payer_answers_the_claim_again(tmp_path, monkeypatch, kind):
    """The item P4 closed as done (posted_net_of_own_offset) is back on Work now with its $72.77 once the payer's newer
    answer of the claim (the reversal and the new payment of Apr 20) is on file: worked once is never done."""
    s, lg = _unposted_store(tmp_path, monkeypatch, kind)
    tk = _added_and_taken_back(s, lg, tmp_path)
    monkeypatch.setattr(ec, "_own_offsets", lambda *a, **k: {})          # the earlier release listed it
    U.run(s)
    fid = U.unposted(s, tk)[0]["finding_id"]
    monkeypatch.undo()
    monkeypatch.setattr(U.er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_EMA_STRICT", "1")
    if kind == "compact":
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setenv("REMITWATCH_EMA_REPORTS", "all")
    U.run(s, today="2026-04-10")
    f = {x["finding_id"]: x for x in U.unposted(s, tk)}[fid]
    assert (f["work_state"], f["state_rule"]) == ("done", "posted_net_of_own_offset"), (f["work_state"], f["state_rule"], f["state_basis"])
    _newer_answer(s, lg, tmp_path)
    U.run(s, today="2026-05-04")
    f = {x["finding_id"]: x for x in U.unposted(s, tk)}[fid]
    assert (f["work_state"], f["shortfall_cents"]) == ("work_now", 7277), (f["work_state"], f["state_rule"], f["shortfall_cents"], f["state_basis"])
    lg.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("carc, rmk", [("15", ()), ("197", ("M62",)), ("197", ("N54",))])
def test_m3_a_denial_that_says_the_number_on_the_claim_was_invalid_keeps_the_corrected_route(tmp_path, kind, carc, rmk):
    """The check's third finding. The claim carried authorization A1, but the payer's answer says the number was missing,
    invalid or did not apply (CO-15), or that the authorization code was invalid (M62), or that the claim does not match
    the services authorized (N54): a corrected claim with the right number is what that answer asks for, so its window
    stays a route, listed until Dec 10, 2025 as the release lists it; never closed as lost with 'nothing new to add'."""
    s = J._store(tmp_path, kind)
    _auth_world(s, prior_auth="A1", carc=carc, rmk=rmk)
    f = _auth_item(s)
    assert f["work_state"] == "work_now" and f["state_rule"] != "auth_on_claim", (f["work_state"], f["state_rule"], f["state_basis"])
    assert "corrected claim" in (f.get("deadline_basis") or ""), f["deadline_basis"]
    s.close()


@pytest.mark.parametrize("carc, rmk", [("15", ()), ("197", ("M62",)), ("197", ("N54",))])
def test_m3_the_state_reads_the_answers_codes_itself_for_an_item_saved_without_the_corrected_route(store, carc, rmk):
    """The same answers on an item saved with the dispute window as its only deadline (as a run of P6 before the check
    saved it): the state reads the answer's reason and remarks itself and keeps the corrected claim's window, listed until
    Dec 10, 2025; never closed as lost (auth_on_claim)."""
    _auth_item_on_file(store, carc=carc, rmk=rmk)
    x = st(store, AUTH_TODAY)
    assert x["work_state"] == "work_now" and x["rule"] != "auth_on_claim", (x["work_state"], x["rule"], x["state_basis"])
    assert (x.get("last_window") or {}).get("date") == "2025-12-10", x.get("last_window")



def test_m3_what_reads_as_a_number_questioned():
    """CO-15, M62 and N54 in any case, alone or in a list, on the reasons or the remarks they belong to; nothing else, and
    no code read inside another (M620, 150), nor anything from empty, missing or malformed input."""
    from remitwatch.stakes import number_questioned
    assert number_questioned(["197", "15"], []) and number_questioned(["197"], ["N54"]) and number_questioned([None, "197"], ["ma01, m62"])
    assert number_questioned(["co-15"], None)
    assert not number_questioned(["197", "198", "150", "0015"], ["M620", "N540", "MA01"])
    assert not number_questioned([], []) and not number_questioned(None, None) and not number_questioned([""], [" , ;"])
    assert not number_questioned(["M62"], ["15"])           # a remark is no reason, a reason no remark
