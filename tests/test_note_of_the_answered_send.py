"""
An A/R note about a resubmission, of unknown date, holds nothing when the 837s show it is the claim the payer answered.

The judge's reads of 11 Dec 2026: a Medicaid plan denied a new patient's visit and a biopsy for a missing referral (PR-288),
five days after the claim went to the plan's own payer id. Earlier sends to another payer id had no answer, nothing went
after the denial, and the 837s on file ran months past it. The only A/R on file carried a billing note read as
"resubmitted", already there on that first A/R (its own date unknown). The item waited a month from that A/R as if the
resubmission were work done after the denial, though the note most likely recorded the send the denial answered. The
member is a Medicaid member: the work is a retroactive referral and a corrected claim inside the plan's year.

Now such a note holds nothing (states.note_of_answered_send) while the 837 feed runs from before the answer to the A/R
that first showed the note, carries the claim the payer answered, and holds no claim of the bill sent after it: the
denial's own work is due, and the step first asks to check EMA's claim history (a fix through the payer's portal leaves
no 837). A claim sent after the answer, a feed that ends before that A/R, and a note that records a call too keep their
rules. Invented data only (the builders of tests/test_states.py), on the file store and the compact image, and the drawer
on the server and on the dashboard's copy.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import states, story, x12_837
from tests import ema_fixtures as F
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import D, charge, item, later, ledger, line_key, ln, load, new_store, pay, remit  # noqa: F401
from tests.test_story import dashboard_copy

PLAN_835 = "BIGCO HEALTH"                  # filed as Medicaid (CLP06 MC): the group "Bigco Health Medicaid"
PLAN_EMA = "Bigco Community Plan Test"
VISIT = D(2025, 11, 3)
AR_DAY = D(2026, 9, 10)


def dd(n: int) -> str:
    return (VISIT + dt.timedelta(days=n)).isoformat()


TODAY = dd(318)


def _send(s, *, day: str, payer: str, pid: str, sub: int = 1, freq: str = "1") -> None:
    """One 837 claim of the bill with the visit and the biopsy."""
    x12_837.ensure_schema(s.conn)
    cid = F.claim_id(1, sub=sub)
    key = f"K837-{day}-{pid}-{freq}-{sub}"
    s.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, payer_name, payer_id) "
                   "VALUES (?,?,?,?,?,?)", (key, cid, day, freq, payer, pid))
    for i, code in enumerate(("99203", "11104")):
        s.conn.execute("INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, "
                       "service_date, units) VALUES (?,?,?,?,?,?,?)", (f"{key}-{i}", key, cid, i + 1, code, VISIT.isoformat(), 1))
    s.conn.commit()


def _world(s, ledger, tmp_path, *, resent: str | None = None, feed_to: str = dd(314), note: str = "resubmitted claim") -> None:
    """Sends to another payer id on day 25 and 70, to the plan's own on day 180; the plan answers on day 185 (PR-288 on
    both lines); EMA posts the denial on day 230; the only A/R (day 311) carries the note. The 837 feed runs to feed_to."""
    _send(s, day=dd(25), payer="KY MEDICAID TEST", pid="MCDKY")
    _send(s, day=dd(70), payer="KY MEDICAID TEST", pid="MCDKY")
    _send(s, day=dd(180), payer=PLAN_835, pid="BIG01")
    if resent:
        _send(s, day=resent, payer=PLAN_835, pid="BIG01", sub=2, freq="7")
    s.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, payer_name, payer_id) "
                   "VALUES (?,?,?,?,?,?)", ("K837-ANOTHER-BILL", F.claim_id(7), feed_to, "1", PLAN_835, "BIG01"))
    s.conn.commit()
    ans = dd(185)
    tk = remit(s, trace=F.check_no(1), paid_on=ans, payer=PLAN_835,
               claims=[{"pcn": F.claim_id(1), "cfi": "MC", "received": dd(180),
                        "lines": [ln("99203", 210, 0, [("PR", "288", 210)], svc=VISIT.isoformat(), lcn="1", mods="25"),
                                  ln("11104", 165, 0, [("PR", "288", 165)], svc=VISIT.isoformat(), lcn="2")]}])
    ev = {"carc_group": "PR", "patient_share": {"cents": 21000, "pr": [["PR-288", 21000]], "charge_cents": 21000, "payers_paid_cents": 0}}
    item(s, signal="DENIED_REFERRAL", category="denial", carc="288", actionable="correct_and_resubmit", procedure_code="99203",
         billed_code="99203", modifiers="25", charge_cents=21000, expected_cents=21000, shortfall_cents=21000, payment_date=ans,
         service_date=VISIT.isoformat(), payer_name=PLAN_835, payer_group="Bigco Health Medicaid", payer_kind="medicaid",
         appeal_deadline=dd(365), deadline_basis="Bigco Health Medicaid: corrected claim within 365 days of the date of service",
         evidence=ev, line_key=line_key(s, tk), claim_key=f"{tk}-0", transaction_key=tk)
    ar = [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), svc=VISIT, cpt="99203", current=210, denial=210, status="Denied",
                   note=note, aging=AR_DAY, primary=PLAN_EMA)]
    load(s, ledger, tmp_path, [charge(F.link_no(1), cpt="99203", amount=210, svc=VISIT, status="Denied", primary=PLAN_EMA, payer=PLAN_EMA),
                               pay(F.link_no(1), F.check_no(1), 0, cpt="99203", svc=VISIT, posted=D(2026, 6, 23), payer=PLAN_EMA,
                                   reason="PR-288"),
                               later(posted=AR_DAY)], ar_rows=ar)


def _state(s) -> dict:
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    return states.state_of(s.conn, f, today=TODAY)


def test_an_undated_resubmission_note_the_837s_place_at_the_answered_claim_holds_nothing(store, ledger, tmp_path):
    _world(store, ledger, tmp_path)
    x = _state(store)
    assert (x["work_state"], x["rule"]) == ("work_now", "bill_patient_denial"), (x["rule"], x["state_basis"])
    assert "retroactive referral" in x["state_basis"] and "never a bill to the patient" in x["state_basis"], x["state_basis"]
    row = next(r for r in x["evidence"] if r["source"] == "837" and r["kind"] == "sends")
    assert row["date"] == dd(180) and "no date of its own" in row["text"], row
    assert x["note_answered"] == {"answer": dd(185), "sent": dd(180), "feed_to": dd(314)}, x["note_answered"]


@pytest.mark.parametrize("case", ["resent", "feed_ends_early", "call_too"])
def test_a_send_after_the_answer_a_short_feed_or_a_call_in_the_note_keep_the_note_holding(store, ledger, tmp_path, case):
    kw = {"resent": dict(resent=dd(200)), "feed_ends_early": dict(feed_to=dd(250)),
          "call_too": dict(note="called the plan, rep says resubmitted claim")}[case]
    _world(store, ledger, tmp_path, **kw)
    x = _state(store)
    assert "note_answered" not in x, (case, x.get("note_answered"))
    if case == "resent":
        # the corrected claim the 837s show after the answer is the work, followed up as any send is
        assert (x["work_state"], x["rule"]) == ("work_now", "follow_up_due"), (x["rule"], x["state_basis"])
        assert "a replacement claim" in x["state_basis"], x["state_basis"]
    else:
        assert (x["work_state"], x["rule"]) == ("waiting", "work_waiting"), (case, x["rule"], x["state_basis"])


@pytest.mark.parametrize("host", ["server", "dashboard copy"])
def test_the_drawer_says_to_check_the_claim_history_then_fix_the_referral(tmp_path, host):
    from remitwatch import ema_ledger as el
    s = new_store(str(tmp_path / "store.sqlite"))
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    try:
        _world(s, lg, tmp_path)
        if host == "server":
            out = story.explain(s.conn, "F1", ledger=lg, today=TODAY)
        else:
            st = _state(s)
            s.conn.execute("UPDATE findings SET work_state=?, follow_up_on=?, state_basis=?, state_rule=?, appeal_block=? "
                           "WHERE finding_id='F1'", (st["work_state"], st["follow_up_on"], st["state_basis"], st["rule"], st["appeal_block"]))
            s.conn.commit()
            states.save_span_837(s.conn)        # as the detection run keeps it for the copy (detect._set_states)
            mem = dashboard_copy(s, tmp_path)
            try:
                out = story.explain(mem.conn, "F1", today=TODAY)
            finally:
                mem.close()
    finally:
        lg.close()
        s.close()
    n = out["next_step"]
    assert out["state"]["work_state"] == "work_now", out["state"]
    assert "retroactive referral" in n["action"] and "never billed" in n["action"], n["action"]
    words = " ".join(n["steps"])
    assert "corrected claim" in words, words
    # on both hosts (the review of 11 Dec 2026, L3: the copy, which keeps only the items' own bills of the 837s, read the 837
    # feed's span from them and never set the note aside, so its first step was the referral, never the claim history)
    assert n["steps"][0].startswith("First check the claim's history in EMA"), (host, n["steps"])
    assert "none sent after it" in n["steps"][0] and f"they run to {story.day(dd(314))}" in n["steps"][0], n["steps"][0]


def test_the_dashboards_copy_reads_the_837_feeds_span_the_analysis_stored(store):
    """The run keeps the 837 feed's span, read from the whole store (states.save_span_837); the dashboard's copy (meta
    cache:built) reads it from there, and a store that is no copy reads its own 837s whatever is stored."""
    x12_837.ensure_schema(store.conn)
    for key, day_ in (("K837-A", dd(-20)), ("K837-B", dd(314))):
        store.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, payer_name, "
                           "payer_id) VALUES (?,?,?,?,?,?)", (key, F.claim_id(1), day_, "1", PLAN_835, "BIG01"))
    store.conn.commit()
    assert states.save_span_837(store.conn) == (dd(-20), dd(314))
    store.conn.execute("DELETE FROM claims_837 WHERE claim_837_key = 'K837-B'")
    store.conn.commit()
    assert states.span_837(store.conn) == (dd(-20), dd(-20)), "the full store reads its own 837s"
    store.conn.execute("INSERT INTO meta (key, value) VALUES ('cache:built', '1')")
    store.conn.commit()
    assert states.span_837(store.conn) == (dd(-20), dd(314)), "the copy reads the span the analysis stored"


def test_the_detection_run_keeps_the_837_feeds_span_for_the_copy(tmp_path):
    """detect._set_states stores the span once a run, before the states, as it stores the payers' answer times (a store
    with no 837 on file keeps an empty span: the copy then knows none either)."""
    import json

    from tests.test_dispute_after_corrected_limit import BOOK, CLAIM, PAY
    from tests.test_payer_windows import _run
    got = _run(tmp_path, False, BOOK + [CLAIM], PAY, "HUMANA", "61101", today="2026-02-20")
    s = got.pop("_store")
    try:
        row = s.conn.execute("SELECT value FROM meta WHERE key=?", (states.SPAN_837_KEY,)).fetchone()
        assert row is not None and json.loads(row[0]) == [None, None], row
    finally:
        s.close()
