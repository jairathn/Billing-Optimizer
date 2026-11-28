"""
The owner's decision of 28 Nov 2026: "Skin subs should be flagged separately. We aren't going to get those back." Built as
an owner-approved policy, by rules only (remitwatch.states, rule skin_substitute_policy):

  - the products are HCPCS Q4100 to Q4999 and A2000 to A2999 (codes.is_skin_substitute_product): never Q40xx casting
    supplies or drugs, never C9xxx pass-through codes; their application codes, CPT 15271 to 15278, only on a bill that
    carries a product line on the same date of service;
  - recovery work only (denials, short payments, rate patterns); credits, takebacks, refunds and postings stay where they
    are, and so does every item a person decided (a status, a hide, a let go, a fax sent through RemitWatch); items done
    or expired keep their state;
  - the items leave Work now, Today's plan and the money ranking for the accepted state with their own rule and basis,
    findable in a list of their own, every change in the decision log;
  - the record lives in meta (policy:skin_substitutes), ON from this release ("the owner, 28 Nov 2026"); the owner's switch
    on the Write-off policy page turns it off and on again, through the journal on Vercel, each change with who and when;
  - the money counts as let go by the owner's policy (by payer and reason, with what is still recoverable), never as given
    up without a decision and never as lost to deadlines;
  - and the late-date label: a row open only under a later window shows that window's own last day, never "Window closed".

Every patient, claim, check, payer and amount is invented (tests/ema_fixtures.py and the builders of tests/test_states.py).
The states run on both store kinds: the server's file store and the compact image cloud.py builds; the pages on both
hosts: a server's store and Vercel's dashboard copy.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import sqlite3
import subprocess

import pytest

from remitwatch import actions, codes, detect, ema_ledger as el, ema_reports as er, results, selfcheck, states
from remitwatch.detect import Detector
from remitwatch.store import Store
from tests import ema_fixtures as F
from tests.test_states import TODAY, event, item, line_key, ln, remit
from tests.test_states import _env as _states_env  # noqa: F401  (the same environment as test_states)

SALT_HEX = "ef" * 32
XHR = {"X-Requested-With": "remitwatch"}
SKIN = states.SKIN_RULE
BASIS = "Not pursued: the owner's decision for skin substitutes (28 Nov 2026)"
MONEY_CATS = "denial,bundling,downcoding,underpayment"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(ROOT, "remitwatch", "static")


# ---------------------------------------------------------------------------------------------- both store kinds
def _schema(s: Store) -> Store:
    er.ensure_schema(s.conn)
    detect.ensure_schema(s.conn)
    actions.ensure_fax_tables(s.conn)
    s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (SALT_HEX,))
    s.conn.commit()
    return s


def compact_store() -> Store:
    """The serverless store, made the way cloud.load_raw makes a first one: a compact image held in memory."""
    blank = Store(":memory:", compact=True)
    image = blank.to_bytes()
    blank.close()
    return _schema(Store.from_bytes(image))


@pytest.fixture(params=["file", "compact"])
def store(request, tmp_path):
    s = _schema(Store(str(tmp_path / "store.sqlite"))) if request.param == "file" else compact_store()
    yield s
    s.close()


def state(store, fid="F1", today=TODAY) -> dict:
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone())
    return states.state_of(store.conn, f, today=today)


def set_policy(conn, on: bool, by: str = "Owner Test", at: str = "2026-11-28T15:00:00+00:00") -> None:
    assert actions.apply(conn, {"kind": "skin_policy", "on": on, "actor": by, "at": at}) is True
    conn.commit()


def skin_claim(store, *, pcn=None, code="Q4186", charge=3000, trace="T1", paid_on="2026-03-28", reason=("CO", "50"), svc=None,
               extra=()) -> str:
    """A claim whose line `code` the payer denied, with any other lines (ln(...)) beside it."""
    lines = [ln(code, charge, 0, [(reason[0], reason[1], charge)], lcn="1", **({"svc": svc} if svc else {}))] + list(extra)
    return remit(store, trace=trace, paid_on=paid_on, claims=[{"pcn": pcn or F.claim_id(1), "lines": lines}])


def skin_item(store, tk, *, fid="F1", code="Q4186", j=0, **kw) -> dict:
    base = dict(finding_id=fid, signal="DENIED_MEDICAL_NECESSITY", carc="50", procedure_code=code, billed_code=code,
                charge_cents=300000, shortfall_cents=300000, expected_cents=300000, line_key=line_key(store, tk, 0, j),
                claim_key=f"{tk}-0", transaction_key=tk)
    base.update(kw)
    return item(store, **base)


# ------------------------------------------------------------------------------------------------------ the codes
@pytest.mark.parametrize("code", ["Q4100", "Q4186", "Q4999", "A2000", "A2001", "A2999", "q4186", " Q4186 "])
def test_skin_substitute_products_are_q4100_to_q4999_and_a2000_to_a2999(code):
    assert codes.is_skin_substitute_product(code)


@pytest.mark.parametrize("code", ["Q4001", "Q4050", "Q4099", "C9250", "C9363", "J3490", "15275", "A4649", "Q41", "Q41000", "", None])
def test_casting_supplies_drugs_pass_through_codes_and_others_are_not_products(code):
    """codes.SKIN_SUBSTITUTE_RE also matches Q40xx and C9xxx (its pricing family): the owner's policy never widens to them."""
    assert not codes.is_skin_substitute_product(code)


def test_the_application_codes_are_15271_to_15278():
    assert all(codes.is_skin_substitute_application(str(c)) for c in range(15271, 15279))
    assert not any(codes.is_skin_substitute_application(c) for c in ("15270", "15279", "Q4186", "", None))


# ----------------------------------------------------------------------------------------------------- the states
def test_a_skin_substitute_product_denial_is_not_pursued_by_the_owners_policy(store):
    tk = skin_claim(store)
    skin_item(store, tk)
    st = state(store)
    assert (st["work_state"], st["rule"], st["route"], st["person"]) == ("accepted", SKIN, "nothing", False)
    assert st["state_basis"] == BASIS and st["owner_policy"] == "skin_substitute"
    assert st["evidence"] and st["evidence"][0]["kind"] == "policy" and "Q4186" in st["evidence"][0]["text"]


@pytest.mark.parametrize("code", ["Q4100", "Q4999", "A2000", "A2999"])
def test_every_product_of_the_range_is_covered(store, code):
    tk = skin_claim(store, code=code)
    skin_item(store, tk, code=code)
    assert state(store)["rule"] == SKIN


@pytest.mark.parametrize("code", ["Q4001", "Q4099", "C9250", "J3490"])
def test_casting_supplies_pass_through_codes_and_drugs_stay_on_work_now(store, code):
    tk = skin_claim(store, code=code)
    skin_item(store, tk, code=code)
    st = state(store)
    assert (st["work_state"], st["rule"]) == ("work_now", "open") and st.get("owner_policy") is None


def test_an_application_on_the_bill_and_day_of_a_product_is_covered(store):
    tk = skin_claim(store, extra=[ln("15275", 250, 0, [("CO", "50", 250)], lcn="2")])
    skin_item(store, tk, fid="F2", code="15275", j=1, shortfall_cents=25000)
    st = state(store, "F2")
    assert (st["work_state"], st["rule"]) == ("accepted", SKIN)
    assert "15275" in st["evidence"][0]["text"] and "Q4186" in st["evidence"][0]["text"]


def test_an_application_with_the_product_on_a_later_submission_of_the_same_bill_is_covered(store):
    tk = remit(store, trace="T1", paid_on="2026-03-28", claims=[{"pcn": F.claim_id(1), "lines": [ln("15275", 250, 0, [("CO", "50", 250)], lcn="1")]}])
    remit(store, trace="T2", paid_on="2026-04-10", claims=[{"pcn": F.claim_id(1, sub=2), "lines": [ln("Q4186", 3000, 0, [("CO", "50", 3000)], lcn="1")]}])
    skin_item(store, tk, code="15275", shortfall_cents=25000)
    assert state(store)["rule"] == SKIN


@pytest.mark.parametrize("where", ["alone", "other_day", "other_bill"])
def test_an_application_without_a_product_on_its_bill_and_day_stays_on_work_now(store, where):
    """15271 to 15278 are in scope only where the same bill (same claim, same visit) carries a product line."""
    other = [ln("Q4186", 3000, 0, [("CO", "50", 3000)], lcn="2", svc="2026-03-09")] if where == "other_day" else []
    tk = remit(store, trace="T1", paid_on="2026-03-28", claims=[{"pcn": F.claim_id(1), "lines": [ln("15275", 250, 0, [("CO", "50", 250)], lcn="1")] + other}])
    if where == "other_bill":
        remit(store, trace="T2", paid_on="2026-03-28", claims=[{"pcn": F.claim_id(5), "lines": [ln("Q4186", 3000, 0, [("CO", "50", 3000)], lcn="1")]}])
    skin_item(store, tk, code="15275", shortfall_cents=25000)
    st = state(store)
    assert (st["work_state"], st["rule"]) == ("work_now", "open")


def test_an_application_the_837s_show_billed_with_a_product_is_covered(store):
    """The product line may never have reached an 835 (EMA's own denial, a line the payer dropped): the bill's 837 sends say
    what was billed on it."""
    from remitwatch import x12_837
    x12_837.ensure_schema(store.conn)
    tk = remit(store, trace="T1", paid_on="2026-03-28", claims=[{"pcn": F.claim_id(1), "lines": [ln("15275", 250, 0, [("CO", "50", 250)], lcn="1")]}])
    c = store.conn
    c.execute("INSERT INTO claims_837 (claim_837_key, bht_created, patient_control_number, payer_name) VALUES ('K1', '2026-03-03', ?, 'BLUE CROSS TEST')",
              (F.claim_id(1),))
    for i, code in enumerate(("Q4186", "15275")):
        c.execute("INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, service_date) "
                  "VALUES (?, 'K1', ?, ?, ?, '2026-03-02')", (f"K1-{i}", F.claim_id(1), i + 1, code))
    c.commit()
    skin_item(store, tk, code="15275", shortfall_cents=25000)
    assert state(store)["rule"] == SKIN


def test_a_claim_level_item_is_covered_only_when_every_code_on_it_is(store):
    item(store, finding_id="F3", signal="CLAIM_DENIED_UNPAID", line_key=None, procedure_code=None, billed_code=None, carc="50",
         evidence={"codes": ["Q4186", "15275"]}, shortfall_cents=325000)
    item(store, finding_id="F4", signal="CLAIM_DENIED_UNPAID", line_key=None, procedure_code=None, billed_code=None, carc="50",
         patient_control_number=F.claim_id(6), evidence={"codes": ["99213", "Q4186"]}, shortfall_cents=309000)
    assert state(store, "F3")["rule"] == SKIN
    st = state(store, "F4")
    assert st["work_state"] == "work_now" and st["rule"] != SKIN      # the visit's money is still worth chasing


@pytest.mark.parametrize("signal,category", [("UNDERPAID_VS_OWN_RATE", "underpayment"), ("SECOND_RATE", "underpayment"),
                                             ("DOWNCODE_RATE", "downcoding"), ("PROCEDURE_BUNDLED", "bundling")])
def test_short_payments_rate_patterns_and_bundling_on_a_product_line_are_covered(store, signal, category):
    tk = remit(store, trace="T1", paid_on="2026-03-28", claims=[{"pcn": F.claim_id(1), "lines": [ln("Q4186", 3000, 1000, [("CO", "45", 2000)], lcn="1")]}])
    skin_item(store, tk, signal=signal, category=category, carc="45", paid_cents=100000, shortfall_cents=90000, actionable="appeal")
    assert state(store)["rule"] == SKIN


@pytest.mark.parametrize("signal", ["CREDIT_BALANCE", "TAKEBACK", "REMIT_NOT_POSTED", "FEE_SKIM"])
def test_credits_takebacks_postings_and_fees_on_a_product_line_stay_where_they_are(store, signal):
    """Money the practice may owe back or must post in EMA is never the policy's: only recovery work is."""
    tk = remit(store, trace="T1", paid_on="2026-03-28", claims=[{"pcn": F.claim_id(1), "lines": [ln("Q4186", 3000, 3000)]}])
    cat = {"CREDIT_BALANCE": "refund", "TAKEBACK": "fees", "FEE_SKIM": "fees"}.get(signal, "denial")
    skin_item(store, tk, signal=signal, category=cat, carc=None, paid_cents=300000, shortfall_cents=147000,
              evidence={"credit_cents": 147000} if signal == "CREDIT_BALANCE" else {})
    st = state(store)
    assert st["rule"] != SKIN and st["work_state"] != "accepted"
    assert st.get("owner_policy") is None


@pytest.mark.parametrize("status,kind,rule", [("appealed", "manual", "Sent"), ("dismissed", "manual", "person_let_go"),
                                              ("lost", "manual", "person_lost"), ("in_progress", "manual", "person_started"),
                                              ("dismissed", "hidden", "hidden_rule"), ("resolved", "manual", "person_paid")])
def test_a_persons_decision_is_never_overwritten(store, status, kind, rule):
    tk = skin_claim(store)
    skin_item(store, tk, status=status, status_changed_at="2026-04-02T10:00:00", appealed_at="2026-04-02T10:00:00" if status == "appealed" else None)
    event(store, "F1", kind, at="2026-04-02T10:00:00", frm="open", to=status if kind == "manual" else None, note="checked with the payer")
    st = state(store)
    assert st["rule"] != SKIN and st["person"] is True
    if rule != "Sent":
        assert st["rule"] == rule


def test_a_persons_status_with_no_event_on_file_is_still_theirs(store):
    """A status a person set before the events were kept (or a bulk mark that wrote none): the rules call it a person's
    (states: Sent is a person's), and the policy never takes it."""
    tk = skin_claim(store)
    skin_item(store, tk, status="appealed", status_changed_at="2026-04-02T10:00:00", appealed_at="2026-04-02T10:00:00")
    st = state(store)
    assert st["person"] is True and st["rule"] != SKIN and st["work_state"] != "accepted"


def test_a_fax_sent_through_remitwatch_is_a_persons_work_the_policy_leaves_alone(store):
    tk = skin_claim(store)
    skin_item(store, tk)
    store.conn.execute("INSERT INTO faxes (fax_key, direction, finding_id, payer_group, purpose, status, created_at, sent_at) "
                       "VALUES ('FX1', 'out', 'F1', ?, 'appeal', 'sent', '2026-04-01T10:00:00', '2026-04-01T10:05:00')", ("Anthem / BCBS",))
    store.conn.commit()
    assert state(store)["rule"] != SKIN


def test_done_and_expired_items_keep_their_state(store):
    tk = skin_claim(store)
    remit(store, trace="T2", paid_on="2026-04-20", claims=[{"pcn": F.claim_id(1, sub=2), "received": "2026-04-05",
                                                            "lines": [ln("Q4186", 3000, 2600, [("CO", "45", 400)], lcn="1")]}])
    skin_item(store, tk)
    assert state(store)["work_state"] == "done"
    tk2 = skin_claim(store, pcn=F.claim_id(8), trace="T3", paid_on="2024-01-10")
    skin_item(store, tk2, fid="F8", patient_control_number=F.claim_id(8), payment_date="2024-01-10", appeal_deadline="2024-07-08",
              service_date="2024-01-02")
    st = state(store, "F8")
    assert st["work_state"] == "expired" and st["rule"] == "expired"


def test_the_switch_turns_the_policy_off_and_on_again_with_who_and_when(store):
    tk = skin_claim(store)
    skin_item(store, tk)
    rec = states.skin_policy(store.conn)
    assert rec["on"] is True and rec["default"] is True and rec["by"] == "the owner" and rec["at"] == "2026-11-28"
    set_policy(store.conn, False, at="2026-11-29T15:00:00+00:00")
    st = state(store)
    assert (st["work_state"], st["rule"]) == ("work_now", "open") and st.get("owner_policy") is None
    set_policy(store.conn, True, by="Owner Two", at="2026-11-30T15:00:00+00:00")
    assert state(store)["rule"] == SKIN
    rec = states.skin_policy(store.conn)
    assert rec["on"] is True and rec["by"] == "Owner Two" and rec["at"] == "2026-11-30T15:00:00+00:00" and not rec["default"]
    assert [(h["on"], h["by"]) for h in rec["history"]] == [(False, "Owner Test"), (True, "Owner Two")]
    # a replay, or an older entry read after a newer one, changes nothing but the history it already holds
    set_policy(store.conn, False, at="2026-11-29T15:00:00+00:00")
    rec = states.skin_policy(store.conn)
    assert rec["on"] is True and len(rec["history"]) == 2
    set_policy(store.conn, False, by="Owner Three", at="2026-11-29T18:00:00+00:00")     # older than the newest, read last
    rec = states.skin_policy(store.conn)
    assert rec["on"] is True and rec["by"] == "Owner Two" and len(rec["history"]) == 3
    assert [h["by"] for h in rec["history"]] == ["Owner Test", "Owner Three", "Owner Two"]


def _caught(monkeypatch) -> list:
    """The steps runlog.caught is called with (CLAUDE.md: no exception is caught without being logged)."""
    from remitwatch import runlog
    seen: list = []
    monkeypatch.setattr(runlog, "caught", lambda exc, step=None, **kw: seen.append(step))
    return seen


def test_a_switch_record_that_does_not_read_is_logged_and_the_switch_still_kept(store, monkeypatch):
    seen = _caught(monkeypatch)
    store.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (states.SKIN_KEY, "{not json"))
    store.conn.commit()
    set_policy(store.conn, False, at="2026-12-01T15:00:00+00:00")
    rec = states.skin_policy(store.conn)
    assert rec["on"] is False and [h["at"] for h in rec["history"]] == ["2026-12-01T15:00:00+00:00"]
    assert seen == ["actions:skin_policy"]


def test_the_switch_travels_in_the_store_image_and_the_dashboards_copy(tmp_path):
    """The record lives in meta: the serverless store image carries it, and so does the dashboard's copy
    (cloud.build_serving keeps every meta row but the sync cursor, the caches and the key salt)."""
    from remitwatch import cloud
    s = compact_store()
    try:
        set_policy(s.conn, False, by="Owner Test", at="2026-12-01T15:00:00+00:00")
        image = Store.from_bytes(s.to_bytes())
    finally:
        s.close()
    try:
        rec = states.skin_policy(image.conn)
        assert (rec["on"], rec["by"], len(rec["history"])) == (False, "Owner Test", 1)
        path = str(tmp_path / "serving.sqlite")
        cloud.build_serving(image.conn, path)
    finally:
        image.close()
    c = sqlite3.connect(path)
    try:
        rec = states.skin_policy(c)
        assert (rec["on"], rec["by"], len(rec["history"])) == (False, "Owner Test", 1)
    finally:
        c.close()


def test_the_panel_says_the_basis_and_where_the_switch_is(store):
    from remitwatch import story
    tk = skin_claim(store)
    skin_item(store, tk)
    out = story.explain(store.conn, "F1", today=TODAY)
    assert out["verdict"]["state"] == "accepted" and out["verdict"]["sentence"].startswith(BASIS)
    n = out["next_step"]
    assert n["action"].startswith("Nothing to do: " + BASIS)
    assert any("Write-off policy" in s_ and "owner" in s_ for s_ in n["steps"]), n["steps"]


# --------------------------------------------------------------------------------- after its last window closes
LATER = "2029-06-01"            # every window of the items above has closed


def test_an_item_the_policy_holds_stays_let_go_by_it_after_its_last_window_closes(store):
    """The owner let it go: its window closing later is the policy's, never a deadline missed (never 'Expired', never lost to
    the deadline), and it stays so when the owner turns the policy off after that day."""
    tk = skin_claim(store)
    skin_item(store, tk)
    st = state(store, today=LATER)
    assert (st["work_state"], st["rule"], st["state_basis"], st["route"]) == ("accepted", SKIN, BASIS, "nothing")
    assert st["closed_on"] and states.SKIN_DECIDED <= st["closed_on"] < "2029-03-01"
    assert "closed on" in st["evidence"][0]["text"]
    set_policy(store.conn, False, at="2029-03-01T15:00:00+00:00")
    st = state(store, today=LATER)
    assert (st["work_state"], st["rule"]) == ("accepted", SKIN)
    assert (state(store)["work_state"], state(store)["rule"]) == ("work_now", "open")     # still inside its window: back to work


def test_an_item_whose_window_closed_while_the_policy_was_off_is_expired(store):
    tk = skin_claim(store)
    skin_item(store, tk)
    closed = state(store, today=LATER)["closed_on"]
    set_policy(store.conn, False, at="2027-01-01T15:00:00+00:00")
    set_policy(store.conn, True, by="Owner Two", at="2029-01-01T15:00:00+00:00")
    assert "2027-01-01" < closed < "2029-01-01"
    st = state(store, today=LATER)
    assert (st["work_state"], st["rule"]) == ("expired", "expired")


def test_the_policy_on_a_day_follows_the_switches_on_the_practices_calendar():
    pol = {"on": True, "history": [{"on": False, "by": "Owner Test", "at": "2027-01-01T03:00:00+00:00"},   # 10 PM Dec 31, Eastern
                                   {"on": True, "by": "Owner Test", "at": "2027-02-01T15:00:00+00:00"}]}
    assert states.skin_on_at(pol, "2026-11-27") is False          # before the owner decided
    assert states.skin_on_at(pol, "2026-11-28") is True
    assert states.skin_on_at(pol, "2026-12-30") is True
    assert states.skin_on_at(pol, "2026-12-31") is False          # switched off that evening, the practice's day
    assert states.skin_on_at(pol, "2027-01-31") is False
    assert states.skin_on_at(pol, "2027-02-01") is True
    assert states.skin_on_at({"on": True, "history": []}, "2030-01-01") is True
    assert states.skin_on_at(pol, None) is False and states.skin_on_at(pol, "") is False


def test_every_switch_is_kept_so_a_closed_window_reads_the_policy_of_its_own_day(store):
    """Which closed items the policy let go depends on every switch since the owner decided: none is ever dropped."""
    base = dt.datetime(2027, 1, 1, 15, tzinfo=dt.timezone.utc)
    for i in range(120):
        set_policy(store.conn, i % 2 == 1, at=(base + dt.timedelta(days=i)).isoformat(timespec="seconds"))
    rec = states.skin_policy(store.conn)
    assert len(rec["history"]) == 120 and rec["on"] is True
    assert states.skin_on_at(rec, "2026-12-31") is True and states.skin_on_at(rec, "2027-01-01") is False
    assert states.skin_on_at(rec, "2027-01-02") is True and states.skin_on_at(rec, "2027-04-30") is True


def test_the_panel_of_an_item_let_go_after_its_window_closed_never_says_lost(store):
    from remitwatch import story
    tk = skin_claim(store)
    skin_item(store, tk)
    n = story.explain(store.conn, "F1", today=LATER)["next_step"]
    assert n["action"].startswith("Nothing to do: " + BASIS)
    words = " ".join([n["action"]] + list(n["steps"]))
    assert "lost to the deadline" not in words and "go back to their ordinary rules" not in words
    assert any("closed on" in s_ and "turned off" in s_ for s_ in n["steps"]), n["steps"]


def test_a_run_after_the_windows_close_keeps_the_policys_items_and_counts_no_loss(store):
    skin_world(store)
    Detector(store, run_id="r1", today=TODAY).run()
    results.update_registry(store.conn, TODAY)
    held = {r[0] for r in store.conn.execute("SELECT finding_id FROM findings WHERE state_rule=?", (SKIN,))}
    assert len(held) == 3
    Detector(store, run_id="r2", today=LATER).run()
    results.update_registry(store.conn, LATER)
    got = {r[0]: (r[1], r[2]) for r in store.conn.execute("SELECT finding_id, work_state, state_rule FROM findings WHERE COALESCE(stale,0)=0")}
    assert {fid for fid, v in got.items() if v == ("accepted", SKIN)} == held, got
    assert {v for fid, v in got.items() if fid not in held} == {("expired", "expired")}      # the others were lost to it
    lost = {r[0]: r[1] for r in store.conn.execute("SELECT finding_id, COALESCE(lost_cents, 0) FROM results_items WHERE expired_on IS NOT NULL")}
    assert not set(lost) & held and set(lost) == set(got) - held
    assert not store.conn.execute(f"""SELECT COUNT(*) FROM item_decisions WHERE run_id='r2' AND kind='state'
                                      AND finding_id IN ({','.join('?' * len(held))})""", sorted(held)).fetchone()[0]


# ------------------------------------------------------------------------------------------- the detection run
def skin_world(store):
    """Four claims of one day: a product denied with its application (and a visit paid), an application alone, a casting
    supply and a pass-through code, an A2 product."""
    remit(store, trace="T1", paid_on="2026-03-28", claims=[{"pcn": F.claim_id(1), "lines": [
        ln("Q4186", 3000, 0, [("CO", "50", 3000)], lcn="1"), ln("15275", 250, 0, [("CO", "50", 250)], lcn="2"),
        ln("99213", 150, 90, [("CO", "45", 60)], lcn="3")]}])
    remit(store, trace="T2", paid_on="2026-03-28", claims=[{"pcn": F.claim_id(2), "lines": [ln("15275", 250, 0, [("CO", "50", 250)], lcn="1")]}])
    remit(store, trace="T3", paid_on="2026-03-28", claims=[{"pcn": F.claim_id(3), "lines": [
        ln("Q4001", 80, 0, [("CO", "50", 80)], lcn="1"), ln("C9250", 400, 0, [("CO", "50", 400)], lcn="2")]}])
    remit(store, trace="T4", paid_on="2026-03-28", claims=[{"pcn": F.claim_id(4), "lines": [ln("A2001", 2000, 0, [("CO", "50", 2000)], lcn="1")]}])


def _by_code(conn) -> dict:
    return {(bill, code): (ws, rule) for bill, code, ws, rule in conn.execute(
        "SELECT patient_control_number, procedure_code, work_state, state_rule FROM findings WHERE COALESCE(stale,0)=0")}


def test_the_run_moves_the_items_and_logs_each_change_with_its_rule(store):
    skin_world(store)
    set_policy(store.conn, False, at="2026-04-01T12:00:00+00:00")
    Detector(store, run_id="r1", today=TODAY).run()
    got = _by_code(store.conn)
    assert all(ws == "work_now" for ws, _r in got.values()), got
    set_policy(store.conn, True, at="2026-04-02T12:00:00+00:00")
    Detector(store, run_id="r2", today=TODAY).run()
    got = _by_code(store.conn)
    moved = {k for k, (ws, rule) in got.items() if (ws, rule) == ("accepted", SKIN)}
    assert moved == {(F.claim_id(1), "Q4186"), (F.claim_id(1), "15275"), (F.claim_id(4), "A2001")}, got
    assert {k: v for k, v in got.items() if k not in moved} == {(F.claim_id(1), "99213"): got.get((F.claim_id(1), "99213")),
                                                               (F.claim_id(2), "15275"): ("work_now", "open"),
                                                               (F.claim_id(3), "Q4001"): ("work_now", "open"),
                                                               (F.claim_id(3), "C9250"): ("work_now", "open")} if (F.claim_id(1), "99213") in got \
        else {(F.claim_id(2), "15275"): ("work_now", "open"), (F.claim_id(3), "Q4001"): ("work_now", "open"), (F.claim_id(3), "C9250"): ("work_now", "open")}
    ids = [r[0] for r in store.conn.execute("SELECT finding_id FROM findings WHERE state_rule=?", (SKIN,))]
    rows = store.conn.execute(f"""SELECT finding_id, kind, rule, rule_version, change, evidence FROM item_decisions
                                  WHERE run_id='r2' AND finding_id IN ({','.join('?' * len(ids))})""", ids).fetchall()
    assert {r[0] for r in rows} == set(ids)
    for fid, kind, rule, version, change, ev in rows:
        assert (kind, rule, version) == ("state", "states:" + SKIN, detect.DETECT_VERSION)
        assert json.loads(change)["work_state"] == ["work_now", "accepted"]
        ev = json.loads(ev)
        # (the log keeps no exact date: the scrubber masks it, runlog._evidence_refs)
        assert any(e.get("line_key") for e in ev) and any(e.get("source") == "states" and e.get("basis", "").startswith(
            "Not pursued: the owner's decision for skin substitutes") for e in ev)
    # off again: back to their ordinary rules at the next run, logged the same way
    set_policy(store.conn, False, at="2026-04-03T12:00:00+00:00")
    Detector(store, run_id="r3", today=TODAY).run()
    assert {k: v for k, v in _by_code(store.conn).items() if k in moved} == {k: ("work_now", "open") for k in moved}
    back = {r[0] for r in store.conn.execute("SELECT DISTINCT rule FROM item_decisions WHERE run_id='r3' AND kind='state'")}
    assert "states:open" in back


def test_a_switch_saved_after_a_run_asks_for_the_next_one(tmp_path):
    from remitwatch import pipeline
    s = _schema(Store(str(tmp_path / "store.sqlite")))
    try:
        skin_world(s)
        Detector(s, run_id="r1", today=TODAY).run()
        assert not pipeline.people_changed_since_detection(s.conn)
        later = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=5)).isoformat(timespec="seconds")
        set_policy(s.conn, False, at=later)
        assert pipeline.people_changed_since_detection(s.conn)
    finally:
        s.close()


def test_a_switch_record_that_does_not_read_asks_no_run_and_is_logged(tmp_path, monkeypatch):
    from remitwatch import pipeline
    s = _schema(Store(str(tmp_path / "store.sqlite")))
    try:
        skin_world(s)
        Detector(s, run_id="r1", today=TODAY).run()
        seen = _caught(monkeypatch)
        s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (states.SKIN_KEY, "{not json"))
        s.conn.commit()
        assert not pipeline.people_changed_since_detection(s.conn)
        assert "pipeline:skin_policy" in seen
    finally:
        s.close()


def test_the_run_stores_the_late_window_of_an_item_open_only_under_it(store):
    """The row's Due column reads the late route's own last day from the item (late_until, late_kind): a Medicare denial a
    reopening can fix, past its redetermination limit, is open until the reopening's year ends."""
    from tests.test_story import _medicare_item
    _medicare_item(store, signal="DENIED_NONCOVERED", carc="114", rarc="M51", code="J3301", group="Medicare IN (WPS J8)")
    det = Detector(store, run_id="r1", today="2026-10-01")
    row = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    det._set_states([row])
    assert (row["state_rule"], row["late_until"], row["late_kind"]) == ("open_late", "2027-03-20", "reopening")
    _medicare_item(store, signal="DENIED_NONCOVERED", carc="114", rarc="M51", code="J3301", group="Medicare IN (WPS J8)")
    row = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    det = Detector(store, run_id="r2", today="2026-05-01")
    det._set_states([row])
    assert row["state_rule"] == "open" and row["late_until"] is None and row["late_kind"] is None


# ------------------------------------------------------------------------------------------------------ the money
def money_world(store):
    """Priced items: two the policy holds (one still inside a window), one expired product written off by EMA before the
    decision, one after it, and an ordinary denial EMA wrote off at posting."""
    skin_world(store)
    Detector(store, run_id="m1", today=TODAY).run()
    c = store.conn
    price = {"Q4186": 300000, "A2001": 200000, "15275": 25000, "Q4001": 8000, "C9250": 40000, "99213": 6000}
    for code, cents in price.items():
        c.execute("UPDATE findings SET shortfall_cents=?, expected_cents=? WHERE procedure_code=?", (cents, cents, code))
    # an EMA write-off at posting on the A2 product (the policy's) and on the casting supply (an ordinary denial)
    c.execute("UPDATE findings SET written_off_cents=200000, written_off_on='2026-04-01', written_off_when='at_posting' WHERE procedure_code='A2001'")
    c.execute("UPDATE findings SET written_off_cents=8000, written_off_on='2026-04-01', written_off_when='at_posting' WHERE procedure_code='Q4001'")
    c.commit()


def test_the_policys_money_is_let_go_by_the_owner_by_payer_and_reason_with_what_is_still_recoverable(store):
    money_world(store)
    fig = results.skin_policy_figure(store.conn, TODAY)
    assert (fig["n"], fig["cents"]) == (3, 525000)
    assert fig["recoverable_cents"] == 525000 and fig["recoverable_n"] == 3        # every window still open on May 3
    assert fig["on"] is True and fig["basis"].startswith("Not pursued: the owner's decision for skin substitutes")
    assert [(r["payer_group"], r["n"], r["cents"]) for r in fig["by_payer"]] == [("Anthem / BCBS", 3, 525000)]
    assert [(r["reason"], r["n"], r["cents"]) for r in fig["by_reason"]] == [("50", 3, 525000)]
    later = results.skin_policy_figure(store.conn, "2028-04-01")      # every window closed: nothing left to recover
    assert (later["n"], later["recoverable_cents"]) == (3, 0)


def test_the_policys_money_is_never_given_up_without_a_decision_nor_lost_to_deadlines(store):
    money_world(store)
    live = results.live_figures(store.conn, TODAY)
    assert (live["given_up"]["n"], live["given_up"]["cents"]) == (1, 8000)        # the casting supply only
    gu = selfcheck.given_up(store.conn, today=TODAY, save=False)
    assert (gu["items"], gu["cents"]) == (1, 8000)
    # every item due within the at-risk window: the work is at risk, never the policy's items
    store.conn.execute("UPDATE findings SET appeal_deadline='2026-05-10', legal_deadline=NULL WHERE COALESCE(stale,0)=0")
    store.conn.commit()
    w, p = results.live_sql("at_risk", TODAY)
    risk = {r[0]: r[1] for r in store.conn.execute(f"SELECT f.procedure_code, f.state_rule FROM findings f WHERE {w}", p)}
    assert risk and SKIN not in risk.values() and "Q4186" not in risk and "A2001" not in risk, risk
    assert results.scoreboard(store.conn, TODAY)["counts"]["at_risk"] == len(risk)


def test_past_weeks_keep_the_write_offs_dated_before_the_decision(store):
    """Past weeks of the scoreboard do not change: a product written off in EMA before 28 Nov 2026 stays in that week's
    'given up' (it was given up then); one written off from the decision date on counts under the policy."""
    money_world(store)
    c = store.conn
    weeks = {r["week"]: r["cents"] for r in results._given_up_weeks(c, TODAY)}
    assert weeks == {results.week_of("2026-04-01"): 208000}       # A2001 and Q4001, both written off on Apr 1
    c.execute("UPDATE findings SET written_off_on='2026-12-01' WHERE procedure_code='A2001'")
    c.commit()
    weeks = {r["week"]: r["cents"] for r in results._given_up_weeks(c, "2026-12-03")}
    assert weeks == {results.week_of("2026-04-01"): 8000}


def test_todays_plan_and_the_work_counts_leave_the_policys_items_out(store):
    from remitwatch import insights
    money_world(store)
    w = insights.work(store.conn, TODAY)
    assert w["total"]["cents"] == 25000 + 8000 + 40000           # the application alone, the casting supply, the pass-through code
    assert sum(b["cents"] for b in insights.batches(store.conn, TODAY)) == 25000 + 8000 + 40000


def test_the_deadline_alert_leaves_the_policys_items_out(store):
    """The weekly 'reaches its filing deadline' alert is work to do before a window closes: never the policy's items, nor the
    claims of a rate pattern it holds."""
    from remitwatch import alerts
    money_world(store)
    c = store.conn
    c.execute("UPDATE findings SET appeal_deadline='2026-05-20', actionable='appeal' WHERE COALESCE(stale,0)=0")
    c.execute("UPDATE findings SET shortfall_cents=140000 WHERE procedure_code='C9250'")
    item(store, finding_id="P1", signal="SECOND_RATE", category="underpayment", procedure_code="Q4186", billed_code="Q4186",
         shortfall_cents=500000, evidence={"deadlines": [["2026-05-20", 4, 500000]]})
    c.execute("UPDATE findings SET work_state='accepted', state_rule=? WHERE finding_id='P1'", (SKIN,))
    c.commit()
    eng = alerts.AlertEngine(c, today=TODAY)
    eng.deadline_rule()
    [a] = [a for a in eng.active.values() if a["kind"] == "DEADLINE"]
    assert (a["n_recent"], a["cents_recent"]) == (3, 25000 + 8000 + 140000)


def test_the_weekly_report_counts_the_policys_money_apart(store, monkeypatch):
    from remitwatch import report, runtime
    monkeypatch.setattr(runtime, "practice_today", lambda days=0: (dt.date.fromisoformat(TODAY) + dt.timedelta(days=days)).isoformat())
    money_world(store)
    text = report.build_report(store)
    assert "## Skin substitutes, not pursued (the owner's policy)" in text
    part = text.split("## Skin substitutes, not pursued (the owner's policy)", 1)[1].split("\n## ", 1)[0]
    assert "3 items" in part and "$5,250" in part and "Anthem / BCBS" in part and "| 50: " in part
    due = text.split("## Open, still appealable, by payer", 1)[1].split("\n## ", 1)[0]
    assert "$730" in due and "$5,980" not in due                # 15275 + Q4001 + C9250 still to work; never the policy's


def test_the_weekly_report_still_counts_what_the_policy_let_go_after_it_is_turned_off(store, monkeypatch):
    """Turned off after the windows closed: the report says when (the practice's day of the switch), and still counts the
    items the policy let go, by payer and reason."""
    from remitwatch import report, runtime
    monkeypatch.setattr(runtime, "practice_today", lambda days=0: (dt.date.fromisoformat(LATER) + dt.timedelta(days=days)).isoformat())
    skin_world(store)
    Detector(store, run_id="r1", today=TODAY).run()
    Detector(store, run_id="r2", today=LATER).run()              # every window closed while the policy held them
    set_policy(store.conn, False, at="2029-03-02T02:00:00+00:00")  # 9 PM on Mar 1, Eastern
    Detector(store, run_id="r3", today=LATER).run()
    text = report.build_report(store)
    part = text.split("## Skin substitutes, not pursued (the owner's policy)", 1)[1].split("\n## ", 1)[0]
    assert "turned the policy off on Mar 1, 2029" in part
    assert "3 items" in part and "stay let go by it" in part and "| Anthem / BCBS | 3 |" in part and "| 50: " in part


# ------------------------------------------------------------------------------------------------ both hosts
TODAY_SITE = TODAY


def build_site_world(path: str) -> None:
    s = _schema(Store(path))
    try:
        money_world(s)
        c = s.conn
        # a row open only under a later window, as the run stores it (late_until, late_kind)
        f = dict(c.execute("SELECT * FROM findings WHERE procedure_code='C9250'").fetchone())
        c.execute("UPDATE findings SET appeal_deadline='2026-04-20', legal_deadline=NULL, state_rule='open_late', late_until='2026-11-01', "
                  "late_kind='reopening', state_basis=? WHERE finding_id=?",
                  ("Past its deadline of Apr 20, 2026, but a Medicare reopening is open until Nov 1, 2026", f["finding_id"]))
        ago = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=1)).isoformat(timespec="seconds")
        c.execute("UPDATE findings SET status_changed_at=NULL, last_seen=?", (ago,))
        c.execute("UPDATE detection_runs SET started_at=?", (ago,))
        c.commit()
    finally:
        s.close()
    el.Ledger.open(os.path.join(os.path.dirname(path), "ema_ledger.sqlite")).close()


@pytest.fixture(scope="module")
def site_world(tmp_path_factory):
    old = os.environ.get("REMITWATCH_MODE")
    os.environ["REMITWATCH_MODE"] = "server"
    saved = er.CLAIM_HOST_SUFFIX
    er.CLAIM_HOST_SUFFIX = F.HOST_SUFFIX
    try:
        d = tmp_path_factory.mktemp("skinworld")
        path = str(d / "store.sqlite")
        build_site_world(path)
        yield path
    finally:
        er.CLAIM_HOST_SUFFIX = saved
        if old is None:
            os.environ.pop("REMITWATCH_MODE", None)
        else:
            os.environ["REMITWATCH_MODE"] = old


@pytest.fixture(params=["server", "serverless"])
def site(request, site_world, tmp_path, monkeypatch):
    from tests.test_ema_pages import _site
    return _site(site_world, tmp_path, monkeypatch, request.param)


def _items(site, **params):
    p = {"status": "all", "limit": 2000, "live": 1, "category": MONEY_CATS}
    p.update(params)
    r = site.c.get("/api/findings", params=p)
    assert r.status_code == 200, r.text
    return r.json()


def test_the_work_page_flags_skin_substitutes_apart_and_the_count_is_the_list(site):
    desk = site.c.get("/api/desk", params={"category": MONEY_CATS, "tileset": "state"}).json()
    t = desk["tiles"]["skin_policy"]
    assert (t["n"], t["cents"]) == (3, 525000)
    got = _items(site, state="skin_policy")
    assert (got["total"], got["shortfall_cents"]) == (3, 525000)
    assert sorted(r["procedure_code"] for r in got["items"]) == ["15275", "A2001", "Q4186"]
    assert all(r["work_state"] == "accepted" and r["state_rule"] == SKIN for r in got["items"])
    todo = _items(site, state="todo")
    assert not any(r["state_rule"] == SKIN for r in todo["items"])
    assert desk["tiles"]["todo"]["cents"] == todo["shortfall_cents"]
    everything = _items(site)                                           # every live item, whatever its state
    assert everything["total"] and not any(r["state_rule"] == SKIN for r in everything["items"])
    accepted = _items(site, state="accepted")
    assert {r["procedure_code"] for r in accepted["items"] if r["state_rule"] == SKIN} == {"15275", "A2001", "Q4186"}
    assert desk["tiles"]["accepted"]["n"] == accepted["total"]
    b = site.c.get("/api/brief").json()
    assert (b["skin_policy"]["n"], b["skin_policy"]["cents"]) == (3, 525000)
    assert b["work"]["total"]["cents"] == 25000 + 8000              # (the pass-through code is past its own date in this world)
    sb = site.c.get("/api/results/scoreboard")
    assert sb.status_code == 200, sb.text
    assert (sb.json()["skin_policy"]["n"], sb.json()["skin_policy"]["cents"]) == (3, 525000)


def test_the_policys_items_stay_findable_by_find_a_claim_and_their_own_link(site):
    """Off every work list, never out of sight: Find a claim shows them on their bill, and their own link opens them with
    the policy's basis."""
    held = _items(site, state="skin_policy")["items"]
    q4186 = next(r for r in held if r["procedure_code"] == "Q4186")
    found = site.c.get("/api/claims/search", headers={"X-Search": F.claim_id(1)}).json()["items"]
    assert found
    view = site.c.get("/api/claims/view", headers={"X-Claim": F.claim_id(1)})
    assert view.status_code == 200, view.text
    assert q4186["finding_id"] in {f["finding_id"] for f in view.json()["findings"]}
    one = site.c.get(f"/api/findings/{q4186['finding_id']}")
    assert one.status_code == 200, one.text
    f = one.json().get("finding") or one.json()
    assert f["state_rule"] == SKIN and f["state_basis"] == BASIS


def test_the_late_window_rides_on_the_row_on_both_hosts(site):
    rows = [r for r in _items(site, state="todo")["items"] if r["state_rule"] == "open_late"]
    assert [(r["procedure_code"], r["late_until"], r["late_kind"]) for r in rows] == [("C9250", "2026-11-01", "reopening")]


def test_the_policy_page_shows_the_record_and_only_the_owner_switches_it(site, monkeypatch):
    pol = site.c.get("/api/ema/policy").json()["skin"]
    assert pol["on"] is True and pol["by"] == "the owner" and pol["at"] == "2026-11-28" and pol["default"] is True
    assert (pol["items"]["n"], pol["items"]["cents"]) == (3, 525000)
    r = site.c.post("/api/ema/policy/skin", json={"on": False})
    assert r.status_code == 400                                           # no X-Requested-With: a cross-site form
    monkeypatch.setattr(site.api, "OWNER_PASSWORD", "owner-pass-for-tests-2026")
    r = site.c.post("/api/ema/policy/skin", json={"on": False}, headers=XHR)
    assert r.status_code == 403 and "owner" in r.json()["detail"].lower()
    r = site.c.post("/api/ema/policy/skin", json={"on": False}, headers=dict(XHR, **{"X-Owner-Password": "not-it"}))
    assert r.status_code == 403
    r = site.c.post("/api/ema/policy/skin", json={"on": "no"}, headers=dict(XHR, **{"X-Owner-Password": "owner-pass-for-tests-2026"}))
    assert r.status_code == 400
    r = site.c.post("/api/ema/policy/skin", json={"on": False, "name": "Owner Test"},
                    headers=dict(XHR, **{"X-Owner-Password": "owner-pass-for-tests-2026"}))
    assert r.status_code == 200, r.text
    assert r.json()["on"] is False and r.json()["applies"] == "next run" and "Owner Test" in r.json()["by"]
    pol = site.c.get("/api/ema/policy", headers={"X-Owner-Password": "owner-pass-for-tests-2026"}).json()["skin"]
    assert pol["on"] is False and "Owner Test" in pol["by"] and pol["pending"] is True and len(pol["history"]) == 1
    if site.mode == "serverless":
        st = os.path.join(str(site.tmp), "state", "actions")
        kinds = [json.load(open(os.path.join(st, n))).get("kind") for n in os.listdir(st)]
        assert kinds == ["skin_policy"]
    else:
        c = sqlite3.connect(site.db)
        try:
            from remitwatch import pipeline
            assert json.loads(c.execute("SELECT value FROM meta WHERE key=?", (states.SKIN_KEY,)).fetchone()[0])["on"] is False
            assert pipeline.people_changed_since_detection(c)
        finally:
            c.close()


@pytest.mark.parametrize("site", ["serverless"], indirect=True)       # the journal is the serverless host's
def test_a_switch_the_serverless_storage_cannot_keep_answers_503_and_is_logged(site, monkeypatch):
    assert site.mode == "serverless"
    from remitwatch import cloud

    def refuse(_action):
        raise RuntimeError("no state folder")
    monkeypatch.setattr(cloud.SERVING_COPY, "record", refuse)
    seen = _caught(monkeypatch)
    r = site.c.post("/api/ema/policy/skin", json={"on": False}, headers=XHR)
    assert r.status_code == 503 and "/setup" in r.json()["detail"]
    assert seen == ["api:skin_policy"]


# ------------------------------------------------------------------------------------------------------ the pages
def test_the_due_column_shows_the_late_routes_own_last_day():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    r = subprocess.run([node, os.path.join(ROOT, "tests", "skin_late_row_check.js"), STATIC], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr


def test_todays_line_and_the_policy_panel_say_the_figure():
    """Today's quiet line and the Write-off policy panel, drawn from the figure (tests/skin_pages_check.js): the total, the
    part still inside a window, the switch, who and when; turned off, the items whose windows closed while it was on are
    still named as let go by it."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    r = subprocess.run([node, os.path.join(ROOT, "tests", "skin_pages_check.js"), STATIC], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr


def test_the_pages_carry_the_flag_the_line_and_the_switch():
    desk = open(os.path.join(STATIC, "desk.js"), encoding="utf-8").read()
    assert "skin_policy" in desk and "Skin substitutes, not pursued" in desk
    today = open(os.path.join(STATIC, "today.js"), encoding="utf-8").read()
    assert "skin_policy" in today and "not pursued" in today
    pol = open(os.path.join(STATIC, "policy.js"), encoding="utf-8").read()
    assert "/api/ema/policy/skin" in pol and "X-Owner-Password" in pol
