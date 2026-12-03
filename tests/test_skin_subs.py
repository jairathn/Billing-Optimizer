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
  - the record lives in meta (policy:skin_substitutes); the owner's switch on the Write-off policy page turns it on and off,
    through the journal on Vercel, each change with who and when. Since the owner's newer decision of 29 Nov 2026 it is OFF
    until the owner turns it on (no record: off; tests/test_skin_label.py holds that and the label), so every test of the
    policy here turns it on explicitly first: owner_turns_it_on, the owner's switch on at the decision day, 2026-11-28,
    before the detection runs (the store fixture, the site world; bare_store has no record);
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
from tests.test_states import TODAY, charge, denied, event, item, later, line_key, ln, load, pay, patient_pay, remit
from tests.test_states import _env as _states_env  # noqa: F401  (the same environment as test_states)
from tests.test_states import ledger  # noqa: F401  (a fixture: EMA's postings ledger beside the store)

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


def owner_turns_it_on(conn, at: str = "2026-11-28T15:00:00+00:00", by: str = states.SKIN_BY) -> None:
    """The owner's switch on, at the decision day (28 Nov 2026, 10 AM Eastern), before the detection runs: since the owner's
    decision of 29 Nov 2026 the policy is off until the owner turns it on, so every test of the policy turns it on first."""
    assert actions.apply(conn, {"kind": "skin_policy", "on": True, "actor": by, "at": at}) is True
    conn.commit()


@pytest.fixture(params=["file", "compact"])
def bare_store(request, tmp_path):
    """Both store kinds with no switch on file: the policy as the owner left it on 29 Nov 2026 (off)."""
    s = _schema(Store(str(tmp_path / "store.sqlite"))) if request.param == "file" else compact_store()
    yield s
    s.close()


@pytest.fixture
def store(bare_store):
    """Both store kinds with the owner's switch on at the decision day (owner_turns_it_on)."""
    owner_turns_it_on(bare_store.conn)
    return bare_store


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
    assert st["state_basis"] == BASIS
    assert st["evidence"] and st["evidence"][0]["kind"] == "policy" and "Q4186" in st["evidence"][0]["text"]
    # owner_policy marks a write-off made while the policy was in force (review s-2): none on file, none marked
    assert st.get("owner_policy") is None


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


def test_the_switch_turns_the_policy_off_and_on_again_with_who_and_when(bare_store):
    """Off by default since the owner's decision of 29 Nov 2026 (it asserted on by default before that decision): with no
    switch on file nothing is held; the owner's switch turns it on, off and on again, each change with who and when."""
    store = bare_store
    tk = skin_claim(store)
    skin_item(store, tk)
    rec = states.skin_policy(store.conn)
    assert rec["on"] is False and rec["default"] is True and rec["by"] == "" and rec["at"] == "" and rec["history"] == []
    st = state(store)
    assert (st["work_state"], st["rule"]) == ("work_now", "open") and st.get("owner_policy") is None
    set_policy(store.conn, True, at="2026-11-28T15:00:00+00:00")
    assert state(store)["rule"] == SKIN
    set_policy(store.conn, False, at="2026-11-29T15:00:00+00:00")
    st = state(store)
    assert (st["work_state"], st["rule"]) == ("work_now", "open") and st.get("owner_policy") is None
    set_policy(store.conn, True, by="Owner Two", at="2026-11-30T15:00:00+00:00")
    assert state(store)["rule"] == SKIN
    rec = states.skin_policy(store.conn)
    assert rec["on"] is True and rec["by"] == "Owner Two" and rec["at"] == "2026-11-30T15:00:00+00:00" and not rec["default"]
    assert [(h["on"], h["by"]) for h in rec["history"]] == [(True, "Owner Test"), (False, "Owner Test"), (True, "Owner Two")]
    # a replay, or an older entry read after a newer one, changes nothing but the history it already holds
    set_policy(store.conn, False, at="2026-11-29T15:00:00+00:00")
    rec = states.skin_policy(store.conn)
    assert rec["on"] is True and len(rec["history"]) == 3
    set_policy(store.conn, False, by="Owner Three", at="2026-11-29T18:00:00+00:00")     # older than the newest, read last
    rec = states.skin_policy(store.conn)
    assert rec["on"] is True and rec["by"] == "Owner Two" and len(rec["history"]) == 4
    assert [h["by"] for h in rec["history"]] == ["Owner Test", "Owner Test", "Owner Three", "Owner Two"]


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
    """Off until the owner switches it on (the owner's decision of 29 Nov 2026: it was on while no switch was made before),
    then as the newest switch on or before the day left it."""
    pol = {"on": True, "history": [{"on": True, "by": "the owner", "at": "2026-11-28T15:00:00+00:00"},
                                   {"on": False, "by": "Owner Test", "at": "2027-01-01T03:00:00+00:00"},   # 10 PM Dec 31, Eastern
                                   {"on": True, "by": "Owner Test", "at": "2027-02-01T15:00:00+00:00"}]}
    assert states.skin_on_at(pol, "2026-11-27") is False          # before the owner decided
    assert states.skin_on_at(pol, "2026-11-28") is True
    assert states.skin_on_at(pol, "2026-12-30") is True
    assert states.skin_on_at(pol, "2026-12-31") is False          # switched off that evening, the practice's day
    assert states.skin_on_at(pol, "2027-01-31") is False
    assert states.skin_on_at(pol, "2027-02-01") is True
    assert states.skin_on_at(pol, None) is False and states.skin_on_at(pol, "") is False
    # no switch on file: off on every day (the record as skin_policy gives it, and one that says on with no switch in it)
    for d in ("2026-11-28", "2026-11-29", "2027-06-01", "2030-01-01"):
        assert states.skin_on_at({"on": False, "history": []}, d) is False
        assert states.skin_on_at({"on": True, "history": []}, d) is False
    # turned on later than the decision day: off before that day, on from it (the practice's day of the switch)
    late = {"on": True, "history": [{"on": True, "by": "the owner", "at": "2026-12-15T04:00:00+00:00"}]}     # 11 PM Dec 14
    assert states.skin_on_at(late, "2026-12-13") is False and states.skin_on_at(late, "2026-12-14") is True


def test_every_switch_is_kept_so_a_closed_window_reads_the_policy_of_its_own_day(store):
    """Which closed items the policy let go depends on every switch since the owner decided: none is ever dropped."""
    base = dt.datetime(2027, 1, 1, 15, tzinfo=dt.timezone.utc)
    for i in range(120):
        set_policy(store.conn, i % 2 == 1, at=(base + dt.timedelta(days=i)).isoformat(timespec="seconds"))
    rec = states.skin_policy(store.conn)
    assert len(rec["history"]) == 121 and rec["on"] is True         # the owner's switch on at the decision day, and these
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


def test_the_run_moves_the_items_and_logs_each_change_with_its_rule(bare_store):
    store = bare_store              # (its switches are dated before the decision day: no switch of the fixture's in the way)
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
        owner_turns_it_on(s.conn)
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
        owner_turns_it_on(s.conn)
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
STATE_COLS = ("work_state", "state_rule", "state_basis", "owner_policy", "follow_up_on", "late_until", "late_kind")


def restate(store, today: str, run_id: str = "rs") -> list[dict]:
    """The run's own state step (detect.Detector._set_states) on the rows as stored, written back: what a run does after it
    read EMA's write-offs (these worlds have no EMA rows, so a write-off is set by hand first, as money_world does)."""
    rows = [dict(r) for r in store.conn.execute("SELECT * FROM findings WHERE COALESCE(stale,0)=0")]
    Detector(store, run_id=run_id, today=today)._set_states(rows)
    store.conn.executemany(f"UPDATE findings SET {', '.join(c + '=?' for c in STATE_COLS)} WHERE finding_id=?",
                           [tuple(r.get(c) for c in STATE_COLS) + (r["finding_id"],) for r in rows])
    store.conn.commit()
    return rows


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
    'given up' (it was given up then); one written off from the decision date on counts under the policy. The run reads
    EMA's write-off before it decides the states (detect: step 11, then the save), so the write-off is set, then the
    run's own state step runs (restate)."""
    money_world(store)
    c = store.conn
    weeks = {r["week"]: r["cents"] for r in results._given_up_weeks(c, TODAY)}
    assert weeks == {results.week_of("2026-04-01"): 208000}       # A2001 and Q4001, both written off on Apr 1
    c.execute("UPDATE findings SET written_off_on='2026-12-01' WHERE procedure_code='A2001'")
    c.commit()
    restate(store, "2026-12-03")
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
        owner_turns_it_on(s.conn)
        money_world(s)
        c = s.conn
        # a row open only under a later window, as the run stores it (late_until, late_kind; and closes_on, the last day any
        # of its windows stays open, states.last_window: here its reopening, its only later window)
        f = dict(c.execute("SELECT * FROM findings WHERE procedure_code='C9250'").fetchone())
        c.execute("UPDATE findings SET appeal_deadline='2026-04-20', legal_deadline=NULL, state_rule='open_late', late_until='2026-11-01', "
                  "closes_on='2026-11-01', late_kind='reopening', state_basis=? WHERE finding_id=?",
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


def test_the_work_page_flags_skin_substitutes_apart_and_the_count_is_the_list(site, monkeypatch):
    from remitwatch import insights
    monkeypatch.setattr(insights, "utc_today", lambda *a, **k: TODAY)    # Today's plan on the site's own day (api._day)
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
    # their group is their one count on the page: never in "Accepted" as well, whose count is its list (review b-8)
    accepted = _items(site, state="accepted")
    assert not any(r["state_rule"] == SKIN for r in accepted["items"])
    assert desk["tiles"]["accepted"]["n"] == accepted["total"]
    b = site.c.get("/api/brief").json()
    assert (b["skin_policy"]["n"], b["skin_policy"]["cents"]) == (3, 525000)
    assert b["work"]["total"]["cents"] == 25000 + 8000              # (the pass-through code is past its own date in this world)
    # and the whole count is the list it stands for: Work's valid list, which leaves the policy's items out too
    # (tests/test_whole_count.py: the valid list keeps our target date, orchestrator decision 2)
    valid = _items(site, deadline="valid", status="open,in_progress")
    assert not any(r["state_rule"] == SKIN for r in valid["items"])
    assert (b["work"]["total"]["n"], b["work"]["total"]["cents"]) == (valid["total"], valid["shortfall_cents"] or 0)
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
    # the owner's switch on at the decision day (the site world's; off by default since the owner's decision of 29 Nov 2026)
    assert pol["on"] is True and pol["by"] == "the owner" and pol["at"].startswith("2026-11-28") and pol["default"] is False
    assert len(pol["history"]) == 1 and pol["pending"] is False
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
    assert pol["on"] is False and "Owner Test" in pol["by"] and pol["pending"] is True and len(pol["history"]) == 2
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
    monkeypatch.setattr(site.api, "OWNER_PASSWORD", "owner-pass-for-tests-2026")     # the switch is the owner's alone (b-7)
    seen = _caught(monkeypatch)
    r = site.c.post("/api/ema/policy/skin", json={"on": False}, headers=dict(XHR, **{"X-Owner-Password": "owner-pass-for-tests-2026"}))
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



# ------------------------------------------------------------------------ the review round of 90fd509 (two reviews)
# Each case failed at 90fd509 and is the reviewers' own (s-1 to s-8, b-1 to b-8), on invented data, on both store kinds
# where the states run and on both hosts where a page reads them.

def test_a_denial_the_patient_paid_that_the_payer_put_on_the_practice_stays_owed_back(store, ledger, tmp_path):
    """Review s-1. EMA shows the patient paid the product's $3,000 and the line settled, while the payer's CO-50 puts the
    service on the practice: appeal it, or refund the patient (patient_paid_co). Not pursuing the appeal would leave the
    refund owed, so the policy never takes it: what the practice may owe back stays in Work now."""
    tk = denied(store, code="Q4186", charge_=3000, reason=("CO", "50"))
    skin_item(store, tk)
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="Q4186", amount=3000, status="Resolved/Paid"),
                                   pay(F.link_no(1), F.check_no(1), 0, cpt="Q4186", status="Resolved/Paid"),
                                   patient_pay(3000, cpt="Q4186", posted=dt.date(2026, 4, 10)), later()])
    set_policy(store.conn, False, at="2026-11-28T16:00:00+00:00")
    assert state(store)["rule"] == "patient_paid_co"              # control: the ordinary rule, appeal it or refund the patient
    set_policy(store.conn, True, at="2026-11-28T17:00:00+00:00")
    st = state(store)
    assert (st["work_state"], st["rule"]) == ("work_now", "patient_paid_co"), st["state_basis"]
    assert st.get("owner_policy") is None


# the money: a write-off EMA made while the policy was in force is the policy's, whatever comes later; one made on any other
# day stays where it was counted (reviews s-2, b-2)
def _write_off(store, code: str, cents: int, on: str) -> None:
    store.conn.execute("UPDATE findings SET shortfall_cents=?, expected_cents=?, written_off_cents=?, written_off_on=?, "
                       "written_off_when='at_posting' WHERE procedure_code=?", (cents, cents, cents, on, code))
    store.conn.commit()


def _run_written_off(store, run_id: str, today: str, code: str, cents: int, on: str) -> None:
    """A detection run that sees EMA's write-off of `code` on `on` (step 11 reads it before the states are decided)."""
    Detector(store, run_id=run_id, today=today).run()
    _write_off(store, code, cents, on)
    restate(store, today, run_id + "s")


def _weeks(conn, today: str) -> dict:
    return {r["week"]: r["cents"] for r in results._given_up_weeks(conn, today)}


def _row(store, code: str) -> tuple:
    return tuple(store.conn.execute("SELECT work_state, state_rule, owner_policy FROM findings WHERE procedure_code=? "
                                    "AND COALESCE(stale,0)=0", (code,)).fetchone())


def test_turning_the_policy_off_never_moves_a_write_off_made_under_it_back_to_given_up(store):
    """Review s-2 (a). EMA wrote off the A2 product on Dec 2, 2026 while the policy held it: that week's 'given up without
    a decision' is $0. The owner turns the policy off on Jan 10, 2027 and the next run puts the item back on its ordinary
    rules: the week of Dec 2 still says $0, and the write-off is counted under the policy, never given up."""
    skin_world(store)
    _run_written_off(store, "r1", "2026-12-10", "A2001", 200000, "2026-12-02")
    assert _row(store, "A2001") == ("accepted", SKIN, "skin_substitute")
    week = results.week_of("2026-12-02")
    assert _weeks(store.conn, "2026-12-10").get(week, 0) == 0
    set_policy(store.conn, False, at="2027-01-10T15:00:00+00:00")
    _run_written_off(store, "r2", "2027-01-12", "A2001", 200000, "2026-12-02")
    ws, rule, mark = _row(store, "A2001")
    assert rule != SKIN and mark == "skin_substitute", (ws, rule, mark)
    assert _weeks(store.conn, "2027-01-12").get(week, 0) == 0
    sb = {w["week"]: w["given_up_cents"] for w in results.scoreboard(store.conn, "2027-01-12")["weeks"]}
    assert sb.get(week, 0) == 0
    assert results.live_figures(store.conn, "2027-01-12")["given_up"]["cents"] == 0
    assert selfcheck.given_up(store.conn, today="2027-01-12", save=False)["cents"] == 0
    fig = results.skin_policy_figure(store.conn, "2027-01-12")
    assert (fig["other_written_off_n"], fig["other_written_off_cents"]) == (1, 200000) and fig["written_off_cents"] >= 200000


def test_turning_the_policy_on_again_never_takes_a_write_off_made_while_it_was_off_out_of_its_week(store):
    """Review s-2 (b). The policy is off from Dec 1, 2026; EMA writes the A2 product off on Dec 15 with nobody deciding:
    given up without a decision, in that week. The owner turns the policy on again on Jan 10, 2027: the week of Dec 15
    keeps its $2,000, and the write-off carries no mark of the policy (it was not in force that day)."""
    skin_world(store)
    set_policy(store.conn, False, at="2026-12-01T15:00:00+00:00")
    _run_written_off(store, "r1", "2026-12-20", "A2001", 200000, "2026-12-15")
    week = results.week_of("2026-12-15")
    assert _weeks(store.conn, "2026-12-20").get(week, 0) == 200000
    set_policy(store.conn, True, at="2027-01-10T15:00:00+00:00")
    _run_written_off(store, "r2", "2027-01-12", "A2001", 200000, "2026-12-15")
    assert _row(store, "A2001")[2] is None
    assert _weeks(store.conn, "2027-01-12").get(week, 0) == 200000


def _expired_pair(store, run: str = "2026-12-01") -> None:
    """A skin substitute product and a biopsy Medicare denied in early 2025, both past every window (the reopening year
    ended Mar 1, 2026) long before the owner decided, each written off by EMA at posting (nobody decided)."""
    for i, code, amt in ((9, "Q4186", 3000), (10, "11102", 300)):
        remit(store, trace=f"T{i}", paid_on="2025-03-01", payer="MEDICARE PART B TEST", claims=[{
            "pcn": F.claim_id(i), "cfi": "MB", "received": "2025-02-25",
            "lines": [ln(code, amt, 0, [("CO", "50", amt)], lcn="1", svc="2025-02-20")]}])
    Detector(store, run_id="e1", today=run).run()
    for code, cents in (("Q4186", 300000), ("11102", 30000)):
        _write_off(store, code, cents, "2025-03-01")
    restate(store, run, "e1s")


def test_a_write_off_made_before_the_decision_on_an_item_already_expired_stays_given_up(store):
    """Reviews s-2 (c) and b-2. The product expired in March 2026, long before the owner decided; EMA wrote it off at
    posting in March 2025 with nobody deciding. The policy never held it and its write-off was not made under it: it stays
    in 'given up without a decision' (the live figure and the self-check), never in no figure at all."""
    _expired_pair(store)
    assert _row(store, "Q4186") == ("expired", "expired", None) and _row(store, "11102")[:2] == ("expired", "expired")
    live = results.live_figures(store.conn, "2026-12-01")["given_up"]
    gu = selfcheck.given_up(store.conn, today="2026-12-01", save=False)
    fig = results.skin_policy_figure(store.conn, "2026-12-01")
    assert (live["n"], live["cents"]) == (2, 330000) and gu["cents"] == 330000
    assert (fig["n"], fig["written_off_cents"], fig["other_written_off_cents"]) == (0, 0, 0)


def test_a_write_off_after_the_decision_on_an_item_the_policy_does_not_hold_counts_under_the_policy(store):
    """Review b-2. EMA writes off the expired product on Dec 1, 2026, the policy in force: let go by the owner's policy,
    never given up without a decision, and never in no figure. The item keeps its Expired (the policy never held it)."""
    _expired_pair(store)
    _write_off(store, "Q4186", 300000, "2026-12-01")
    restate(store, "2026-12-01", "e2s")
    assert _row(store, "Q4186") == ("expired", "expired", "skin_substitute")
    live = results.live_figures(store.conn, "2026-12-01")["given_up"]
    gu = selfcheck.given_up(store.conn, today="2026-12-01", save=False)
    assert (live["cents"], gu["cents"]) == (30000, 30000)          # the biopsy alone
    fig = results.skin_policy_figure(store.conn, "2026-12-01")
    assert (fig["other_written_off_n"], fig["other_written_off_cents"], fig["written_off_cents"]) == (1, 300000, 300000)
    results.refresh(store.conn, today="2026-12-01", force=True)       # the Results tab's figures, as the run keeps them
    said = [x for x in results.email_lines(store.conn, "2026-12-01") if "written off in EMA while the owner's policy was in force" in x]
    assert len(said) == 1 and "$3,000" in said[0] and "1 item " in said[0], said
    from remitwatch import report
    part = " ".join(report.skin_section(store, "2026-12-01"))
    assert "EMA wrote off $3,000" in part and "1 item the policy does not hold" in part, part


# rate patterns (reviews s-3, b-1): a pattern has no line and no date of service of its own
@pytest.mark.parametrize("code,held", [("Q4186", True), ("11102", False)])
def test_a_routine_rate_review_the_detector_makes_on_a_product_is_not_pursued(tmp_path, code, held):
    """Review b-1: the Detector's own routine-rate review (SECOND_RATE, line_key and service_date NULL) of the payer's
    lower rate for Q4186 is the product's money: the policy holds it. The same pattern on a biopsy stays Work now."""
    from tests.test_rate_reviews_expire_past_every_window import World
    from tests.test_sizes_and_rates import DOC, clean, medicare_em
    for kind in ("file", "compact"):
        (tmp_path / kind).mkdir()
        w = World(tmp_path / kind, kind)
        w.remit(medicare_em(1, 25, DOC, "127.80", "1*DOCTOR*ONE"), "20261001", payer="KY MEDICARE", payer_id="15102")
        w.remit(clean(100, 25, code, "3000.00", "1176.00") + clean(200, 6, code, "3000.00", "1000.00"), "20261101")
        owner_turns_it_on(w.store.conn)
        w.run("2026-12-01")
        got = [dict(r) for r in w.store.query("SELECT * FROM findings WHERE COALESCE(stale,0)=0 AND signal='SECOND_RATE'")]
        assert got and got[0]["procedure_code"] == code and got[0]["line_key"] is None and got[0]["service_date"] is None
        st = (got[0]["work_state"], got[0]["state_rule"])
        assert st == ("accepted", SKIN) if held else st[0] == "work_now", (kind, st)
        w.store.close()


def _pattern(store, fid: str, signal: str, codes_: list, procedure_code=None, **ev) -> None:
    evidence = {"lines": 4, "lines_open": 4, "deadlines": [["2026-09-24", 4, 36000]], "line_keys": [f"LK-{i}" for i in range(4)]}
    evidence.update(ev)
    item(store, finding_id=fid, signal=signal, category="underpayment", actionable="review" if signal == "SECOND_RATE" else "appeal",
         line_key=None, claim_key=None, patient_control_number=None, service_date=None, procedure_code=procedure_code,
         billed_code=procedure_code, charge_cents=None, expected_cents=120000, shortfall_cents=36000, carc=None,
         appeal_deadline="2026-09-24", evidence=evidence)


def test_rate_patterns_are_the_policys_only_when_every_code_they_name_is_a_product(store):
    """Review s-3: a routine-rate review as detect writes it (its claims [claim, date, allowed, due] carry no code, its one
    code is procedure_code) and a repricing request (its codes as keys, its claims [claim, date, code, ...]). Covered
    only when every code is a product: a repricing request that also lists a visit, or an application code's pattern
    (whose bills would each need a product the same day), stays with the ordinary rules."""
    claims4 = [[F.claim_id(i), "2026-03-02", 21000, "2026-09-24"] for i in (1, 2, 3, 4)]
    _pattern(store, "P1", "SECOND_RATE", ["Q4186"], "Q4186", claims=claims4, key_parts=["SECOND_RATE", "Anthem / BCBS", "2026", "Q4186"])
    _pattern(store, "P2", "OLD_FEE_SCHEDULE", ["Q4186", "A2001"], None, codes={"Q4186": 2, "A2001": 2},
             claims=[[F.claim_id(i), "2026-03-02", c, 1000, 1200, "2026-09-24"] for i, c in ((1, "Q4186"), (2, "A2001"))])
    _pattern(store, "P3", "OLD_FEE_SCHEDULE", ["Q4186", "99213"], None, codes={"Q4186": 1, "99213": 3},
             claims=[[F.claim_id(i), "2026-03-02", c, 1000, 1200, "2026-09-24"] for i, c in ((1, "Q4186"), (2, "99213"))])
    _pattern(store, "P4", "SECOND_RATE", ["15275"], "15275", claims=claims4)
    got = {fid: (state(store, fid)["work_state"], state(store, fid)["rule"]) for fid in ("P1", "P2", "P3", "P4")}
    assert got["P1"] == ("accepted", SKIN) and got["P2"] == ("accepted", SKIN), got
    assert got["P3"][1] != SKIN and got["P4"][1] != SKIN, got


# a person's work and decisions recorded in EMA (reviews s-4, b-5)
def test_an_appeal_a_person_sent_from_ema_stays_waiting_on_the_payer(store, ledger, tmp_path):
    """Reviews s-4 and b-5. A biller appealed the product's denial in EMA ('Initial Appeal Electronic' on the Production
    report): the rules wait for the payer's answer and date its follow-up. The policy never takes that pending appeal off
    Waiting, as it never takes an appeal faxed through RemitWatch."""
    tk = denied(store, code="Q4186", charge_=3000, reason=("CO", "50"))
    skin_item(store, tk)
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="Q4186", amount=3000, status="Denied"),
                                   pay(F.link_no(1), F.check_no(1), 0, cpt="Q4186", status="Denied"), later()])
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="Q4186", amount=3000, status="Denied", action="Initial Appeal Electronic"),
                                   pay(F.link_no(1), F.check_no(1), 0, cpt="Q4186", status="Denied", action="Initial Appeal Electronic"),
                                   later(posted=dt.date(2026, 5, 20))])
    set_policy(store.conn, False, at="2026-11-28T16:00:00+00:00")
    off = state(store, today="2026-05-25")
    assert (off["work_state"], off["rule"]) == ("waiting", "work_waiting"), off["state_basis"]
    set_policy(store.conn, True, at="2026-11-28T17:00:00+00:00")
    st = state(store, today="2026-05-25")
    assert (st["work_state"], st["rule"]) == ("waiting", "work_waiting"), st["state_basis"]


@pytest.mark.parametrize("note_kind,rule", [("no_appeal,decision_only", "decided_no_appeal"), ("no_appeal", "decided_no_appeal"),
                                            (None, "note_unread")])
def test_a_decision_or_a_note_a_person_recorded_on_the_ar_stays_theirs(store, ledger, tmp_path, note_kind, rule):
    """Review s-4 (b). A billing note on EMA's A/R that records the decision not to appeal is a person's decision, and a
    note RemitWatch cannot read is read by a person first: the policy never rewrites either as the owner's."""
    from tests.test_states import SVC
    tk = denied(store, code="Q4186", charge_=3000, reason=("CO", "50"))
    skin_item(store, tk)
    ar = [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), svc=SVC, cpt="Q4186", current=3000, denial=3000, status="Denied",
                   note="Test note: reviewed", aging=dt.date(2026, 4, 28))]
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="Q4186", amount=3000, status="Denied"),
                                   pay(F.link_no(1), F.check_no(1), 0, cpt="Q4186", status="Denied"), later()], ar_rows=ar)
    store.conn.execute("UPDATE ema_ar SET note_kind=?", (note_kind,))
    store.conn.commit()
    set_policy(store.conn, False, at="2026-11-28T16:00:00+00:00")
    assert state(store)["rule"] == rule                           # control: the person's decision, or their note to read
    set_policy(store.conn, True, at="2026-11-28T17:00:00+00:00")
    st = state(store)
    # the decision not to appeal the keywords read alone is the person's, accepted off Work now (P2 of the sweep, Dec 2, 2026);
    # a reading without that mark (one kept before the mend of Dec 3) and the note to read stay on Work now for a person
    assert (st["work_state"], st["rule"]) == ("accepted" if note_kind == "no_appeal,decision_only" else "work_now", rule), st["state_basis"]


def test_an_item_already_lost_to_its_deadline_is_never_turned_into_the_policys(store, monkeypatch):
    """Review s-5. The product's last window closed on Nov 28, 2026 (the payer's two-year limit) while it sat in Work now
    under the code before this release, which expired it on Nov 29 and recorded it lost to the deadline. The release's
    first run keeps it Expired: the same dollars are never both lost to a deadline and let go by the policy."""
    remit(store, trace="T9", paid_on="2024-11-28", claims=[{"pcn": F.claim_id(9), "lines": [
        ln("Q4186", 3000, 0, [("CO", "50", 3000)], lcn="1", svc="2024-11-20")]}])
    release = states._skin_policy
    monkeypatch.setattr(states, "_skin_policy", lambda fx, res: None)          # the code before this release
    for run_id, day_ in (("o1", "2026-11-27"), ("o2", "2026-11-29")):
        Detector(store, run_id=run_id, today=day_).run()
        # the product's usual rate (this world has no rate table): $3,000 short, as money_world prices its items
        store.conn.execute("UPDATE findings SET shortfall_cents=300000, expected_cents=300000 WHERE procedure_code='Q4186'")
        store.conn.commit()
        results.update_registry(store.conn, day_)
    assert tuple(store.conn.execute("SELECT work_state, legal_deadline FROM findings WHERE procedure_code='Q4186'").fetchone()) == ("expired", "2026-11-28")
    assert results._lost(results.load_registry(store.conn))[0]["n"] == 1
    monkeypatch.setattr(states, "_skin_policy", release)              # the release
    Detector(store, run_id="n1", today="2026-12-01").run()
    store.conn.execute("UPDATE findings SET shortfall_cents=300000, expected_cents=300000 WHERE procedure_code='Q4186'")
    store.conn.commit()
    results.update_registry(store.conn, "2026-12-01")
    assert _row(store, "Q4186")[:2] == ("expired", "expired")
    lost = results._lost(results.load_registry(store.conn))[0]
    fig = results.skin_policy_figure(store.conn, "2026-12-01")
    assert (lost["n"], lost["cents"]) == (1, 300000) and (fig["n"], fig["cents"]) == (0, 0)


def test_the_skin_list_never_says_window_closed_over_items_still_inside_a_window():
    """Review s-6. The Work page's fold for the policy's own list words each kind of work: never 'Window closed: nothing to
    send.' (some of these items are still inside a window, as Today, the policy page and Results say), but the policy."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    import re
    src = open(os.path.join(STATIC, "desk.js"), encoding="utf-8").read()
    closed = re.search(r"const closed = [^\n]*\n", src).group(0)
    skin = re.search(r"const sk = t\(SKIN_STATE\)[^\n]*\n", src).group(0)
    dotext = re.search(r"const doText = [^\n]*\n", src).group(0)
    js = ("const SKIN_STATE='skin_policy'; const f={state:'skin_policy', deadline:''}; const waiting=false;"
          "const t=()=>({n:3, cents:525000}); const kindLine=()=>'Appeal with the visit note.'; const b={};"
          + closed + skin + dotext + "console.log(doText('note'));")
    out = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert "Window closed" not in out.stdout and "Not pursued" in out.stdout, out.stdout


def test_an_item_a_person_starts_is_in_todays_plan_as_it_is_in_work_now(site, monkeypatch):
    """Review s-7. OPERATIONS says: to work one held item anyway, press Started on it. Work now counts it at once (a
    person's newer status decides, api._state_expr), and so do Today's plan, its batches, the deadline alert and the
    weekly report (insights.skin_held_sql), on both hosts, without waiting for the next analysis."""
    from remitwatch import insights
    monkeypatch.setattr(insights, "utc_today", lambda *a, **k: TODAY)    # Today's plan on the site's own day (api._day)
    held = _items(site, state="skin_policy")["items"]
    q = next(r for r in held if r["procedure_code"] == "Q4186")
    todo = lambda: site.c.get("/api/desk", params={"category": MONEY_CATS, "tileset": "state"}).json()["tiles"]["todo"]["cents"]
    plan = lambda: site.c.get("/api/brief").json()["work"]["total"]["cents"]
    before = (todo(), plan())
    r = site.c.post(f"/api/findings/{q['finding_id']}/status", json={"status": "in_progress"}, headers=XHR)
    assert r.status_code == 200, r.text
    after = (todo(), plan())
    assert after[0] - before[0] == q["shortfall_cents"]
    assert after[1] - before[1] == q["shortfall_cents"], (before, after)
    # and it leaves the policy's own count at once, on the Work page's group and in Today's line alike (one held definition)
    tile = site.c.get("/api/desk", params={"category": MONEY_CATS, "tileset": "state"}).json()["tiles"]["skin_policy"]
    line = site.c.get("/api/brief").json()["skin_policy"]
    assert (tile["n"], tile["cents"]) == (line["n"], line["cents"]) == (2, 525000 - q["shortfall_cents"]), (tile, line)


# the late window in every count (reviews s-8, b-3): the row says "Reopen by <date>, late"; the counts date it the same way
SOON = (dt.date.fromisoformat(TODAY) + dt.timedelta(days=3)).isoformat()


@pytest.fixture(scope="module")
def late_world(site_world, tmp_path_factory):
    """The site world with the row open only under its reopening closing in 3 days (TODAY + 3)."""
    d = tmp_path_factory.mktemp("skinlate")
    path = str(d / "store.sqlite")
    shutil.copy(site_world, path)
    shutil.copy(os.path.join(os.path.dirname(site_world), "ema_ledger.sqlite"), str(d / "ema_ledger.sqlite"))
    c = sqlite3.connect(path)
    try:
        c.execute("UPDATE findings SET late_until=?, closes_on=? WHERE state_rule='open_late'", (SOON, SOON))
        assert c.execute("SELECT COUNT(*) FROM findings WHERE state_rule='open_late' AND work_state='work_now'").fetchone()[0] == 1
        c.commit()
    finally:
        c.close()
    return path


@pytest.fixture(params=["server", "serverless"])
def late_site(request, late_world, tmp_path, monkeypatch):
    from tests.test_ema_pages import _site
    return _site(late_world, tmp_path, monkeypatch, request.param)


def test_a_row_open_only_under_its_reopening_is_dated_by_it_in_every_count(late_site, monkeypatch):
    """Reviews s-8 and b-3. The row says 'Reopen by <date>, late, in 3 days'. Closes in 7 days and the filing-date tile
    count it, 'the window closed' never does, Due soonest puts it first, Today's step dates it, and its money is at risk in
    the next 14 days (Results), on both hosts: one last day for the row and every count above it."""
    site = late_site
    late = [r for r in _items(site, state="todo")["items"] if r["state_rule"] == "open_late"]
    assert [r["late_until"] for r in late] == [SOON]
    cents = late[0]["shortfall_cents"]
    tiles = site.c.get("/api/desk", params={"category": MONEY_CATS}).json()["tiles"]
    assert tiles["todo_week"]["n"] >= 1 and tiles["week"]["n"] >= 1 and tiles["todo_week"]["cents"] >= cents, tiles["todo_week"]
    assert tiles["expired"]["n"] == 0, tiles["expired"]
    first = _items(site, state="todo", sort="deadline")["items"][0]
    assert first["state_rule"] == "open_late", first["procedure_code"]
    from remitwatch import api_results
    monkeypatch.setattr(api_results, "_today", lambda: TODAY)          # the Results tab on the site's own day
    sb = site.c.get("/api/results/scoreboard").json()
    assert sb["at_risk_cents"] >= cents, sb["at_risk_cents"]
    c = sqlite3.connect(site.db)
    c.row_factory = sqlite3.Row
    try:
        from remitwatch import insights
        assert insights.work(c, TODAY)["total"]["due7_cents"] >= cents          # Today's step: falls due in 7 days
        assert results.live_figures(c, TODAY)["at_risk"]["cents"] >= cents
        assert [r[0] for r in results.list_entries(c, "at_risk", TODAY)][0] == late[0]["finding_id"]
        # Today's 'windows that closed in the last 30 days' (missed): its own dates passed inside those 30 days, its
        # reopening has not, so it is not among them; without the reopening (the control) it is
        gone = insights.missed(c, TODAY)
        c.execute("UPDATE findings SET late_until=NULL, closes_on=NULL WHERE finding_id=?", (late[0]["finding_id"],))
        assert insights.missed(c, TODAY)["cents"] == gone["cents"] + cents, gone
    finally:
        c.close()


def test_the_one_last_day_follows_the_late_window_in_python_and_sql():
    """The row's later window dates it in every count: the last day is our target until it passes, then the last day any
    of its windows stays open (closes_on, the run's states.last_window, which counts the later window it is open under),
    and once that passes too the item closed that day (states.last_day, reviews e-1 and uiv-m-1)."""
    for appeal, legal, closes, want in (("2026-04-20", None, "2026-05-06", "2026-05-06"),      # past its own: the late window
                                        ("2026-04-20", "2026-05-10", "2026-05-10", "2026-05-10"),  # the payer's own limit last
                                        ("2026-06-20", None, "2026-05-06", "2026-06-20"),      # its own date still ahead
                                        ("2026-04-20", None, "2026-05-01", "2026-05-01"),      # the late window passed too: closed then
                                        (None, None, "2026-05-06", None)):
        assert states.last_day(appeal, legal, TODAY, closes) == want
        c = sqlite3.connect(":memory:")
        c.execute("CREATE TABLE findings (appeal_deadline TEXT, legal_deadline TEXT, closes_on TEXT)")
        c.execute("INSERT INTO findings VALUES (?,?,?)", (appeal, legal, closes))
        assert c.execute(f"SELECT {states.last_day_sql(TODAY, has_closes=True)} FROM findings").fetchone()[0] == want
        assert c.execute(f"SELECT {states.last_day_sql(TODAY)} FROM findings").fetchone()[0] == states.last_day(appeal, legal, TODAY)
        c.close()


# the owner's switch (reviews b-7, b-8)
def test_without_an_owners_password_nobody_can_turn_the_owners_decision_off(site):
    """Review b-7. With no owner's password set, require_owner lets every login through (the Providers tab's rule); the
    owner's decision is the owner's alone, so the switch is refused to everyone until one is set, and the panel says so."""
    assert not site.api.OWNER_PASSWORD                           # control: none set
    r = site.c.post("/api/ema/policy/skin", json={"on": False, "name": "Biller One"}, headers=XHR)
    assert r.status_code == 403 and "REMITWATCH_OWNER_PASSWORD" in r.json()["detail"], r.text
    pol = site.c.get("/api/ema/policy").json()["skin"]
    assert pol["owner_set"] is False and pol["on"] is True and len(pol["history"]) == 1        # the owner's switch on, alone


def test_the_pages_keep_the_policys_items_apart_and_word_the_switch():
    """Review b-8: 'Any state' says it leaves the policy's items to their own list; the password is asked in a plain line,
    never in the red error line; Cancel says the password was not given; the switch keeps the keyboard's focus."""
    desk = open(os.path.join(STATIC, "desk.js"), encoding="utf-8").read()
    assert "['','Any state but skin substitutes']" in desk and "write-off policy'" in desk
    pol = open(os.path.join(STATIC, "policy.js"), encoding="utf-8").read()
    assert 'id="polSkinAsk"' in pol and "ask || err" in pol and "the owner's password was not given." in pol
    assert "nothing was changed." not in pol and "nb.focus()" in pol


def _browser_ready() -> bool:
    node = shutil.which("node")
    return bool(node) and subprocess.run([node, "-e", "require('playwright')"], capture_output=True).returncode == 0


@pytest.mark.skipif(not _browser_ready(), reason="needs node and Playwright for node")
def test_the_policys_list_and_the_owners_switch_in_a_browser(tmp_path):
    """Reviews b-6 and b-8 in a browser on a server (invented data, tests/skin_policy_page.js). The policy's own list on
    the Work page: each row's "Not pursued" mark is whole (never cut to "Not pursu") and its Due cell never calls for
    work. The Write-off policy page: the owner's password is asked in a plain line, never the red error line; Cancel says
    the password was not given; turned off, the switch keeps the keyboard's focus; no browser box opens."""
    import socket
    import sys
    import time
    import urllib.request
    path = str(tmp_path / "store.sqlite")
    build_site_world(path)
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DROPBOX_", "TRIZETTO_", "SRFAX_", "ANTHROPIC_", "SMTP_", "MODMED_"))
           and k not in ("REPORT_TO", "ALERT_WEBHOOK_URL", "REMITWATCH_MODE", "REMITWATCH_OWNER_PASSWORD", "REMITWATCH_SHOW_PHI",
                         "REMITWATCH_SYNC_INTERVAL_MINUTES", "REMITWATCH_ALLOW_OPEN", "VERCEL", "VERCEL_ENV", "REMITWATCH_STATE_DIR")}
    owner = "ownerskinpass2026"
    env.update(REMITWATCH_PASSWORD="skin-test-password-41", REMITWATCH_USER="oda", REMITWATCH_DB=path, REMITWATCH_MODE="server",
               REMITWATCH_OWNER_PASSWORD=owner, REMITWATCH_TMP=str(tmp_path / "scratch"), PYTHONDONTWRITEBYTECODE="1")
    srv = subprocess.Popen([sys.executable, "-B", "-m", "uvicorn", "remitwatch.api:app", "--host", "127.0.0.1", "--port", str(port),
                            "--log-level", "warning"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        for _ in range(150):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        got = subprocess.run([shutil.which("node"), os.path.join(ROOT, "tests", "skin_policy_page.js"), str(port), "oda",
                              "skin-test-password-41", owner], capture_output=True, text=True, timeout=240, cwd=ROOT)
    finally:
        srv.terminate()
        srv.wait(timeout=20)
    assert got.returncode == 0, got.stderr[-2000:]
    out = json.loads(got.stdout.strip().splitlines()[-1])
    assert out["errors"] == [] and out["failed"] == [] and out["boxes"] == [], (out["errors"], out["failed"], out["boxes"])
    rows = out["rows"]
    assert len(rows) == 3 and all(r["mark"] == "Not pursued" and not r["cut"] for r in rows), rows
    assert all(not r["red"] and r["due"].startswith("Window ") for r in rows), rows
    assert out["asked_in_plain_line"] is True
    assert out["cancel_words"] == "Not changed: the owner's password was not given.", out["cancel_words"]
    assert out["after"]["head"] == "Skin substitutes: pursued" and out["after"]["focus"] == "polSkinSwitch", out["after"]
    assert "Turned off by" in out["after"]["said"] and "The next analysis applies the change." in out["after"]["said"]
