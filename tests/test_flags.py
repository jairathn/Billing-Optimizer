"""
The flags and the default order (the owner's orders of 8 Dec 2026): "Bill the patient should stay in work but have a
separate category that can be filtered out and have a separate flag that indicates this very obviously"; "flag IN THE
HOMEPAGE the ones I told you likely wouldn't get paid, like skin subs and radiation from UHC ... some red box saying
"SKIN SUB" and "77600 RADIATION""; "the default "organization" on the homepage should be likely wins ... ranked in
order of likelihood to win"; "every flagged item should have a button that basically removes from the worklist with one
click".

  A. one definition (remitwatch.flags): the four flags, each a label in capitals and one plain sentence; the code rule
     (the service family's own) at every edge; UnitedHealthcare's words on UHC's groups only; the run's flags; the SQL
     and the rows say the same for stored, older and missing columns;
  B. the run stores them on both store kinds (a Medicaid member's missing referral is never BILL THE PATIENT, money owed
     back is never flagged), and the cases each recovery rate rests on (findings.recovery_n); a label only: nothing else
     the run saves moves;
  C. the likelihood: the low end of a 90% Wilson interval (2 of 2 never outranks 95 of 100), certain wins first, no rate
     on record after every rate, flagged after unflagged, the owner's work last; each row says its chance in words;
  D. the `flag` filter on every endpoint the Worklist and Today use (the list, its count line, its tiles and counts, its
     export with a Flags column, appeal everything appealable), each flag's count the list it opens, on both hosts;
  E. Today's brief: the flagged part of Work now, the list its link opens;
  F. the one press: Let go with the flag's reason, or Billed the patient, a person's decision (who and when, the item's
     history, never overwritten by a run, undone from the panel, let go by a person on Results), on both hosts (Vercel
     through the journal);
  G. Ask: the flag filter and the new order, each item's flags and chance in words;
  H. every figure but the default order stays as it was.

Every patient, claim, payer and amount is invented (tests/ema_fixtures.py and the builders of tests/test_states.py,
tests/test_skin_subs.py and tests/test_bill_patient_in_ema.py).
"""
from __future__ import annotations

import csv
import io
import json
import os
import shutil
import sqlite3

import pytest

from remitwatch import detect, insights, states
from remitwatch import ema_ledger as el
from remitwatch import ema_reports as er
from remitwatch.detect import Detector
from remitwatch.store import Store
from tests import ema_fixtures as F
from tests.test_ema_pages import TODAY, _site
from tests.test_skin_subs import _schema, compact_store, skin_world
from tests.test_states import _env, item, ln, remit  # noqa: F401  (_env: the states tests' own environment, autouse)

H = {"X-Requested-With": "remitwatch"}
ANCHOR = "2026-05-02T08:00:00+00:00"           # the newest run's start: statuses set after it decide the lists' state
WORKLIST = "denial,bundling,downcoding,underpayment,owner"


def fid(name: str) -> str:
    """An item id in the store's shape (24 hex characters), one per name."""
    return format(abs(hash_of(name)) % (16 ** 24), "024x")


def hash_of(name: str) -> int:
    import hashlib
    return int(hashlib.sha256(name.encode()).hexdigest()[:24], 16)


# ------------------------------------------------------------------------------------------------------------ the world
# The Work now list of an invented practice, as the run saves it: each row its state, its stored flags and the recovery
# rate with the past cases it rests on (None: a row saved before the run counted them). Dollars in cents.
ROWS = {
    # unflagged, a certain win: a second payer paid what a person billed it (its money is in)
    "CERT": dict(signal="SECONDARY_NOT_BILLED", state_rule="person_billed_paid", status="appealed", status_changed_at="2026-04-20T15:00:00+00:00",
                 shortfall_cents=5_000, appeal_deadline="2026-08-01", recovery_rate=None, recovery_n=None, item_flags=""),
    # rates on record: 95 of 100 above 2 of 2 whatever the dollars; equal chances by dollars, then by the day due
    "R95": dict(recovery_rate=0.95, recovery_n=100, shortfall_cents=10_000, appeal_deadline="2026-06-12", item_flags=""),
    "R22": dict(recovery_rate=1.0, recovery_n=2, shortfall_cents=90_000, appeal_deadline="2026-06-12", item_flags=""),
    "R90A": dict(recovery_rate=0.9, recovery_n=50, shortfall_cents=30_000, appeal_deadline="2026-06-12", item_flags=""),
    "R90B": dict(recovery_rate=0.9, recovery_n=50, shortfall_cents=20_000, appeal_deadline="2026-07-20", item_flags=""),
    "R90C": dict(recovery_rate=0.9, recovery_n=50, shortfall_cents=20_000, appeal_deadline="2026-05-06", item_flags=""),
    "OLD80": dict(recovery_rate=0.8, recovery_n=None, shortfall_cents=15_000, appeal_deadline="2026-06-12", item_flags=""),
    "R10": dict(recovery_rate=0.1, recovery_n=40, shortfall_cents=500_000, appeal_deadline="2026-06-12", item_flags=""),
    "R00": dict(recovery_rate=0.0, recovery_n=30, shortfall_cents=800_000, appeal_deadline="2026-06-12", item_flags=""),
    # no rate on record: an even chance on little evidence (flags.PRIOR_LOW): after a strong record, before 1 of 10 and 0 of
    # 30; by dollars among themselves. Nothing to win (owed back): off the billers' list
    "NONE_BIG": dict(signal="UNDERPAID_VS_OWN_RATE", category="underpayment", carc="45", recovery_rate=None, recovery_n=None,
                     shortfall_cents=1_000_000, appeal_deadline="2026-06-12", item_flags=""),
    "OWED": dict(signal="DENIED_MEDICAL_NECESSITY", carc="50", procedure_code="Q4186", billed_code="Q4186", service_family="skin_substitute",
                 skin_kind="product", state_rule="patient_paid_co", recovery_rate=0.0, recovery_n=None, shortfall_cents=7_000,
                 appeal_deadline="2026-06-12", item_flags=""),
    "NONE_SMALL": dict(signal="DENIED_NONCOVERED", carc="96", recovery_rate=None, recovery_n=None, shortfall_cents=4_000,
                       appeal_deadline="2026-06-12", item_flags=""),
    "MEDICAID": dict(signal="DENIED_REFERRAL", carc="288", payer_name="STATE MEDICAID TEST", payer_group="Medicaid (other)", payer_kind="medicaid",
                     state_rule="bill_patient_denial", recovery_rate=None, recovery_n=None, shortfall_cents=12_000,
                     appeal_deadline="2026-06-12", item_flags=""),
    "OLD_288": dict(signal="DENIED_REFERRAL", carc="288", state_rule="bill_patient_denial", recovery_rate=None, recovery_n=None,
                    shortfall_cents=6_000, appeal_deadline="2026-06-12", item_flags=None),
    # flagged
    "F_SKIN": dict(signal="DENIED_MEDICAL_NECESSITY", carc="50", procedure_code="Q4186", billed_code="Q4186", service_family="skin_substitute",
                   skin_kind="product", recovery_rate=0.97, recovery_n=200, shortfall_cents=300_000, appeal_deadline="2026-06-12",
                   item_flags="skin_sub"),
    "F_77600_UHC": dict(signal="DENIED_MEDICAL_NECESSITY", carc="50", procedure_code="77600", billed_code="77600", service_family="radiation",
                        payer_name="UNITEDHEALTHCARE", payer_group="UnitedHealthcare", recovery_rate=None, recovery_n=None,
                        shortfall_cents=50_000, appeal_deadline="2026-06-12", item_flags="radiation_77600"),
    "F_77600_BC": dict(signal="DENIED_MEDICAL_NECESSITY", carc="50", procedure_code="77600", billed_code="77600", service_family="radiation",
                       recovery_rate=0.5, recovery_n=20, shortfall_cents=45_000, appeal_deadline="2026-06-12", item_flags="radiation_77600"),
    "F_RAD": dict(signal="DENIED_MEDICAL_NECESSITY", carc="50", procedure_code="77336", billed_code="77336", service_family="radiation",
                  recovery_rate=0.6, recovery_n=30, shortfall_cents=33_851, appeal_deadline="2026-06-12", item_flags="radiation"),
    "F_BILL": dict(signal="DENIED_PLAN_EXCLUSION", carc="204", state_rule="bill_patient_denial", recovery_rate=None, recovery_n=None,
                   shortfall_cents=18_000, appeal_deadline="2026-06-12", item_flags="bill_patient"),
    "OLD_SKIN": dict(signal="DENIED_MEDICAL_NECESSITY", carc="50", procedure_code="Q4101", billed_code="Q4101", service_family="skin_substitute",
                     skin_kind="product", recovery_rate=None, recovery_n=None, shortfall_cents=21_000, appeal_deadline="2026-06-12",
                     item_flags=None),
    "OLD_BILL": dict(signal="DENIED_PLAN_EXCLUSION", carc="204", state_rule="bill_patient_denial", recovery_rate=None, recovery_n=None,
                     shortfall_cents=9_000, appeal_deadline="2026-06-12", item_flags=None),
    "OLD_77600": dict(signal="DENIED_MEDICAL_NECESSITY", carc="50", procedure_code="77600", billed_code="77600", service_family="radiation",
                      recovery_rate=None, recovery_n=None, shortfall_cents=8_000, appeal_deadline="2026-06-12", item_flags=None),
    # off Work now: a person's Billed the patient since the run (it waits on the patient), and an item waiting on the payer
    "F_BILL_SENT": dict(signal="DENIED_PLAN_EXCLUSION", carc="204", state_rule="bill_patient_denial", status="appealed",
                        status_changed_at="2026-05-02T15:00:00+00:00", notes="Billed the patient", recovery_rate=None, recovery_n=None,
                        shortfall_cents=11_000, appeal_deadline="2026-06-12", item_flags="bill_patient"),
    "WAIT": dict(work_state="waiting", follow_up_on="2026-06-30", recovery_rate=0.9, recovery_n=50, shortfall_cents=40_000,
                 appeal_deadline="2026-06-12", item_flags=""),
    # the owner's work: after every item a biller works
    "OWNER": dict(signal="CONTRACT_RATE_GAP", category="underpayment", actionable="review", carc="45", recovery_rate=None, recovery_n=None,
                  shortfall_cents=2_000_000, appeal_deadline="2026-06-12", item_flags=""),
}
# the billers' Work now in the default order: certain, then by the Wilson bound (equal: dollars, then the day due), a rate
# not on record as an even chance on little evidence (flags.PRIOR_LOW, by dollars); flagged after every unflagged item, in
# the same order among themselves. Money owed back (OWED) is on the refunds list (remitwatch.refunds, 24 Dec 2026)
UNFLAGGED_ORDER = ["CERT", "R95", "R90A", "R90C", "R90B", "OLD80", "R22", "NONE_BIG", "MEDICAID", "OLD_288", "NONE_SMALL", "R10", "R00"]
FLAGGED_ORDER = ["F_SKIN", "F_RAD", "F_77600_BC", "F_77600_UHC", "OLD_SKIN", "F_BILL", "OLD_BILL", "OLD_77600"]
FLAGS_OF = {"F_SKIN": ["skin_sub"], "F_77600_UHC": ["radiation_77600"], "F_77600_BC": ["radiation_77600"], "F_RAD": ["radiation"],
            "F_BILL": ["bill_patient"], "OLD_SKIN": ["skin_sub"], "OLD_BILL": ["bill_patient"], "OLD_77600": ["radiation_77600"]}


def build_world(path: str) -> None:
    s = _schema(Store(path))
    try:
        for n, (name, kw) in enumerate(ROWS.items(), 1):
            row = dict(finding_id=fid(name), patient_control_number=F.claim_id(n), work_state="work_now", state_rule="open",
                       service_family="other", skin_kind="", title=f"Invented item {n}", first_seen="2026-04-01",
                       last_seen=ANCHOR, payment_date="2026-03-28")
            row.update(kw)
            item(s, **row)
        s.conn.execute("INSERT INTO detection_runs (run_id, started_at, finished_at, version, lines, findings, summary) "
                       "VALUES ('w1', ?, ?, 'test', 0, ?, '{}')", (ANCHOR, ANCHOR, len(ROWS)))
        s.conn.execute("INSERT INTO finding_events (finding_id, at, kind, from_status, to_status, actor, note) VALUES (?,?,?,?,?,?,?)",
                       (fid("F_BILL_SENT"), ROWS["F_BILL_SENT"]["status_changed_at"], "manual", "open", "appealed", "Biller One",
                        "Billed the patient"))
        s.conn.commit()
    finally:
        s.close()
    el.Ledger.open(os.path.join(os.path.dirname(path), "ema_ledger.sqlite")).close()


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    old = os.environ.get("REMITWATCH_MODE")
    os.environ["REMITWATCH_MODE"] = "server"
    saved = er.CLAIM_HOST_SUFFIX
    er.CLAIM_HOST_SUFFIX = F.HOST_SUFFIX
    try:
        d = tmp_path_factory.mktemp("flagworld")
        path = str(d / "store.sqlite")
        build_world(path)
        yield path
    finally:
        er.CLAIM_HOST_SUFFIX = saved
        if old is None:
            os.environ.pop("REMITWATCH_MODE", None)
        else:
            os.environ["REMITWATCH_MODE"] = old


def _open(world, tmp_path, monkeypatch, mode):
    s = _site(world, tmp_path, monkeypatch, mode)
    monkeypatch.setattr(insights, "utc_today", lambda *a, **k: TODAY)
    return s


@pytest.fixture(params=["server", "serverless"])
def site(request, world, tmp_path, monkeypatch):
    return _open(world, tmp_path, monkeypatch, request.param)


@pytest.fixture()
def server(world, tmp_path, monkeypatch):
    return _open(world, tmp_path, monkeypatch, "server")


NAMES = {fid(n): n for n in ROWS}


def names(items) -> list[str]:
    return [NAMES.get(i["finding_id"], i["finding_id"]) for i in items]


def worklist(site, **extra) -> dict:
    """The Worklist's own list call (desk.js deskTab's listUrl) on its default view: Work now and the follow-ups due."""
    p = {"category": WORKLIST, "live": 1, "status": "all", "state": "todo", "sort": "likely", "limit": 200, "offset": 0, "owner_last": 1}
    p.update({k: v for k, v in extra.items() if v is not None})
    r = site.c.get("/api/findings", params=p)
    assert r.status_code == 200, r.text
    return r.json()


# ================================================================================================ A. one definition
def test_the_four_flags_each_a_label_in_capitals_and_one_plain_sentence():
    from remitwatch import flags
    assert flags.KEYS == ("skin_sub", "radiation_77600", "radiation", "bill_patient")
    assert [f["label"] for f in flags.FLAGS] == ["SKIN SUB", "77600 RADIATION", "RADIATION", "BILL THE PATIENT"]
    for f in flags.FLAGS:
        assert f["label"] == f["label"].upper()
        for w in [f["words"]] + ([f["uhc_words"]] if "uhc_words" in f else []):
            assert w.endswith(".") and w.count(". ") == 0 and "—" not in w and "false positive" not in w.lower(), w
        assert f["action"] in flags.ACTIONS
    assert "under payer audit" in flags.BY_KEY["skin_sub"]["words"] and "often" in flags.BY_KEY["skin_sub"]["words"]
    assert "UnitedHealthcare does not pay 77600" in flags.BY_KEY["radiation_77600"]["uhc_words"]
    assert flags.BY_KEY["radiation_77600"]["uhc_note"] == "Not pursued: UHC does not pay 77600"
    assert flags.ACTIONS["billed_patient"] == {"status": "appealed", "button": "Billed the patient", "said": "Billed the patient",
                                              "note": states.BILLED_PATIENT}
    assert flags.ACTIONS["let_go"]["status"] == "dismissed"
    from remitwatch import selfcheck
    assert flags.FLOOR_CASES == selfcheck.RATE_MIN_CASES


CODE_EDGES = [
    ({"line_key": "L", "billed_code": "Q4186"}, "skin_sub"), ({"line_key": "L", "billed_code": "15275"}, "skin_sub"),
    ({"line_key": "L", "billed_code": "a2001"}, "skin_sub"), ({"line_key": "L", "billed_code": "77600"}, "radiation_77600"),
    ({"line_key": "L", "billed_code": "77600-GC"}, "radiation_77600"), ({"line_key": "L", "billed_code": "hc:77600:gc"}, "radiation_77600"),
    ({"line_key": "L", "billed_code": " 77600 "}, "radiation_77600"), ({"line_key": "L", "billed_code": "77605"}, "radiation"),
    ({"line_key": "L", "billed_code": "77336"}, "radiation"), ({"line_key": "L", "billed_code": "G6001"}, "radiation"),
    ({"line_key": "L", "billed_code": "776000"}, "radiation"), ({"line_key": "L", "billed_code": "99213"}, None),
    ({"line_key": "L", "billed_code": ""}, None), ({"line_key": "L", "billed_code": None}, None),
    # a whole claim: any of its codes (a skin substitute wins, as the family does)
    ({"line_key": None, "procedure_code": None, "evidence": {"codes": ["99213", "77600"]}}, "radiation_77600"),
    ({"line_key": None, "procedure_code": None, "evidence": {"codes": ["99213", "77336"]}}, "radiation"),
    ({"line_key": None, "procedure_code": None, "evidence": {"codes": ["Q4186", "77600"]}}, "skin_sub"),
    ({"line_key": None, "procedure_code": None, "evidence": {"codes": ["99213"]}}, None),
]


@pytest.mark.parametrize("it,want", CODE_EDGES)
def test_the_code_flag_follows_the_service_family_at_every_edge(it, want):
    from remitwatch import flags
    it = dict(it, evidence=json.dumps(it["evidence"])) if isinstance(it.get("evidence"), dict) else it
    assert flags.code_flag(it) == want
    fam = states.service_family(it)
    assert (want == "skin_sub") is (fam == "skin_substitute") and (want in ("radiation", "radiation_77600")) is (fam == "radiation")


def test_unitedhealthcares_words_are_on_uhcs_groups_as_the_payer_rules_name_them():
    from remitwatch import codes, flags
    uhc = {codes.payer_group_kind(n, cfi)[0] for n, cfi in (("UNITEDHEALTHCARE", "CI"), ("UNITEDHEALTHCARE", "16"), ("UNITEDHEALTHCARE", "MC"),
                                                             ("UHC MEDICARE SOLUTIONS", "16"), ("OPTUM", "CI"), ("SUREST", "CI"))}
    assert {"UnitedHealthcare", "UnitedHealthcare Medicare Advantage", "UnitedHealthcare Medicaid", "UHC Medicare Advantage",
            "Optum (UHC)", "Surest (UHC)"} <= uhc, uhc
    assert all(flags.is_uhc(g) for g in uhc)
    others = {codes.payer_group_kind(n, "CI")[0] for n in ("BLUE CROSS TEST", "AETNA", "HUMANA", "CIGNA", "MEDICARE TEST REGION")}
    assert not [g for g in others if flags.is_uhc(g)], others
    row = {"item_flags": "radiation_77600", "work_state": "work_now"}
    on_uhc = flags.item_flags(dict(row, payer_group="UnitedHealthcare"))[0]
    elsewhere = flags.item_flags(dict(row, payer_group="Anthem / BCBS"))[0]
    assert on_uhc["label"] == elsewhere["label"] == "77600 RADIATION"
    assert "UnitedHealthcare does not pay 77600" in on_uhc["words"] and on_uhc["words"] != elsewhere["words"]
    assert "UnitedHealthcare" not in elsewhere["words"]          # another payer's item never names UHC's rule
    assert flags.flag_action(dict(row, payer_group="UHC Medicare Advantage"))["note"] == "Not pursued: UHC does not pay 77600"
    assert flags.flag_action(dict(row, payer_group="Anthem / BCBS"))["note"] == "Not pursued: 77600 radiation, seldom paid"


def test_the_run_flags_bill_the_patient_only_in_work_now_for_a_patient_who_may_be_billed():
    from remitwatch import flags
    line = {"line_key": "L", "billed_code": "99213", "signal": "DENIED_PLAN_EXCLUSION", "category": "denial"}
    for rule in sorted(states.BILL_PATIENT_RULES):
        assert flags.run_flags(line, {"work_state": "work_now", "rule": rule, "bills_patient": True}) == "bill_patient"
        assert flags.run_flags(line, {"work_state": "work_now", "rule": rule, "bills_patient": False}) == ""
        assert flags.run_flags(line, {"work_state": "work_now", "rule": rule}) == ""
        assert flags.run_flags(line, {"work_state": "waiting", "rule": rule, "bills_patient": True}) == ""
    assert flags.run_flags(line, {"work_state": "work_now", "rule": "billed_patient", "bills_patient": True}) == ""
    skin = dict(line, billed_code="Q4186")
    assert flags.run_flags(skin, {"work_state": "work_now", "rule": "bill_patient_denial", "bills_patient": True}) == "skin_sub,bill_patient"
    assert flags.run_flags(skin, None) == "skin_sub"
    # money owed back or to post is never flagged as not worth the time (states.skin_owed)
    for rule in sorted(states.SKIN_OWE_RULES):
        assert flags.run_flags(skin, {"work_state": "work_now", "rule": rule}) == "", rule
    assert flags.run_flags(dict(skin, signal="CREDIT_BALANCE"), None) == ""
    assert flags.run_flags(dict(skin, category="refund"), None) == ""
    assert flags.flag_action({"item_flags": "skin_sub,bill_patient", "work_state": "work_now"})["kind"] == "billed_patient"


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_the_lists_sql_and_the_rows_say_the_same_flags_for_stored_older_and_missing_columns(kind, tmp_path):
    """has_sql / any_sql / filter_sql (the lists) and keys_of (each row's red boxes) agree on every row of a grid: flags
    stored by the run, a row saved before them (NULL: derived from the family, the code and the rule), and a store with no
    column at all; BILL THE PATIENT only in Work now as the lists read it."""
    from remitwatch import flags
    s = _schema(Store(str(tmp_path / "s.sqlite"))) if kind == "file" else compact_store()
    try:
        grid = []
        n = 0
        for stored in (None, "", "skin_sub", "radiation_77600", "radiation", "bill_patient", "skin_sub,bill_patient", "junk,radiation"):
            for fam, code in (("skin_substitute", "Q4186"), ("radiation", "77600"), ("radiation", "hc:77600:gc"), ("radiation", "77336"),
                              ("other", "99213"), (None, "77600")):
                for rule, ws, pk, carc in (("open", "work_now", "commercial", "50"), ("bill_patient_denial", "work_now", "commercial", "204"),
                                           ("bill_patient_denial", "waiting", "commercial", "204"), ("bill_patient_denial", "work_now", "medicaid", "204"),
                                           ("patient_unpaid", "work_now", "commercial", "288"), ("patient_paid_co", "work_now", "commercial", "50"),
                                           ("bill_patient_denial", None, "commercial", "204")):      # a state the lists cannot read
                    n += 1
                    grid.append(dict(finding_id=f"G{n:05d}", item_flags=stored, service_family=fam, billed_code=code, procedure_code=code,
                                     state_rule=rule, work_state=ws, payer_kind=pk, carc=carc, line_key=f"L{n}"))
        for g in grid:
            item(s, **g)
        cols = {r[1] for r in s.conn.execute("PRAGMA table_info(findings)")}
        assert "item_flags" in cols
        ws = "work_state"
        for want_cols in (cols, cols - {"item_flags"}):
            for k in flags.KEYS:
                got = {r[0] for r in s.conn.execute(f"SELECT finding_id FROM findings WHERE {flags.has_sql(k, want_cols, ws)}")}
                rows = [dict(g, item_flags=g["item_flags"] if "item_flags" in want_cols else None) for g in grid]
                assert got == {g["finding_id"] for g in rows if k in flags.keys_of(g)}, k
            flagged = {r[0] for r in s.conn.execute(f"SELECT finding_id FROM findings WHERE {flags.any_sql(want_cols, ws)}")}
            out = {r[0] for r in s.conn.execute(f"SELECT finding_id FROM findings WHERE {flags.filter_sql('out', want_cols, ws)}")}
            assert flagged | out == {g["finding_id"] for g in grid} and not flagged & out
        # a row saved before the flags: its family and its own code, a missing referral waits for the run
        assert flags.keys_of({"item_flags": None, "service_family": "radiation", "billed_code": "HC:77600:GC", "work_state": "work_now"}) == ["radiation_77600"]
        assert flags.keys_of({"item_flags": None, "state_rule": "bill_patient_denial", "carc": "288", "work_state": "work_now"}) == []
        assert flags.keys_of({"item_flags": None, "state_rule": "bill_patient_denial", "payer_kind": "medicaid", "carc": "204",
                              "work_state": "work_now"}) == []
        assert flags.keys_of({"item_flags": "junk,radiation", "work_state": "work_now"}) == ["radiation"]
        for bad in ("nope", "OUT", "x" * 41, "skin_sub,radiation"):
            with pytest.raises(ValueError):
                flags.filter_sql(bad, cols, ws)
        assert flags.filter_sql("", cols, ws) is None and flags.filter_sql(None, cols, ws) is None
    finally:
        s.close()


# ======================================================================================= B. the run stores them
@pytest.fixture(params=["file", "compact"])
def store(request, tmp_path):
    s = _schema(Store(str(tmp_path / "store.sqlite"))) if request.param == "file" else compact_store()
    yield s
    s.close()


def run_world(s):
    """Skin substitutes and radiation (77600 at UnitedHealthcare and at Blue Cross, 77336) denied, a visit denied, a Medicaid
    member's missing referral, analysed by the run."""
    skin_world(s)
    remit(s, trace="T5", paid_on="2026-03-28", claims=[{"pcn": F.claim_id(5), "lines": [ln("77336", 400, 0, [("CO", "50", 400)], lcn="1")]}])
    remit(s, trace="T7", paid_on="2026-03-28", payer="UNITEDHEALTHCARE", claims=[{"pcn": F.claim_id(7), "cfi": "CI", "lines": [
        ln("77600", 500, 0, [("CO", "50", 500)], lcn="1")]}])
    remit(s, trace="T8", paid_on="2026-03-28", claims=[{"pcn": F.claim_id(8), "lines": [ln("77600", 450, 0, [("CO", "50", 450)], lcn="1")]}])
    remit(s, trace="T10", paid_on="2026-03-28", payer="STATE MEDICAID TEST", claims=[{"pcn": F.claim_id(10), "cfi": "MC", "lines": [
        ln("99213", 120, 0, [("PR", "288", 120)], lcn="1")]}])
    Detector(s, run_id="r1", today="2026-05-03").run()


def test_the_run_stores_each_items_flags_by_the_one_rule(store):
    from remitwatch import flags
    run_world(store)
    got = {(r["patient_control_number"], r["procedure_code"]): r for r in map(dict, store.conn.execute(
        "SELECT * FROM findings WHERE COALESCE(stale,0)=0"))}
    assert got and all(r["item_flags"] is not None for r in got.values())
    want = {(F.claim_id(1), "Q4186"): "skin_sub", (F.claim_id(1), "15275"): "skin_sub", (F.claim_id(2), "15275"): "skin_sub",
            (F.claim_id(3), "Q4001"): "", (F.claim_id(3), "C9250"): "", (F.claim_id(4), "A2001"): "skin_sub",
            (F.claim_id(5), "77336"): "radiation", (F.claim_id(7), "77600"): "radiation_77600", (F.claim_id(8), "77600"): "radiation_77600",
            (F.claim_id(10), "99213"): ""}
    assert {k: got[k]["item_flags"] for k in want if k in got} == want, {k: (r["item_flags"], r["work_state"]) for k, r in got.items()}
    # a Medicaid member's missing referral is in Work now under a bill-the-patient rule, never BILL THE PATIENT
    med = got[(F.claim_id(10), "99213")]
    assert (med["work_state"], med["state_rule"], med["payer_kind"]) == ("work_now", "bill_patient_denial", "medicaid"), med
    uhc = got[(F.claim_id(7), "77600")]
    assert uhc["payer_group"] == "UnitedHealthcare" and flags.is_uhc(uhc["payer_group"])
    for r in got.values():
        assert r["item_flags"] == flags.run_flags(r, {"work_state": r["work_state"], "rule": r["state_rule"]}) or "bill_patient" in r["item_flags"]


def test_bill_the_patient_is_stored_for_a_patient_who_may_be_billed_and_never_for_a_medicaid_members_referral(store, ledger_store):
    """The owner's examples of the bill-the-patient category: a patient-group denial EMA still holds on the insurance side is
    Work now, BILL THE PATIENT; a Medicaid member's missing referral in Work now is fixed with the plan, never billed."""
    from tests.test_bill_patient_in_ema import denial, ema, insurance_row, other_row
    ledger, tmp = ledger_store
    denial(store)
    ema(store, ledger, tmp, ar=[insurance_row(), other_row()])
    rows = [dict(r) for r in store.conn.execute("SELECT * FROM findings WHERE COALESCE(stale,0)=0")]
    Detector(store, run_id="rs", today="2026-11-25")._set_states(rows)
    f1 = next(r for r in rows if r["finding_id"] == "F1")
    assert (f1["work_state"], f1["state_rule"]) == ("work_now", "bill_patient_denial"), f1["state_basis"]
    assert f1["item_flags"] == "bill_patient"
    store.conn.execute("UPDATE findings SET carc='288', signal='DENIED_REFERRAL', payer_kind='medicaid', payer_group='Medicaid (other)', "
                       "appeal_deadline='2027-03-01' WHERE finding_id='F1'")      # a referral's window still open
    store.conn.commit()
    rows = [dict(r) for r in store.conn.execute("SELECT * FROM findings WHERE COALESCE(stale,0)=0")]
    Detector(store, run_id="rt", today="2026-11-25")._set_states(rows)
    f1 = next(r for r in rows if r["finding_id"] == "F1")
    assert (f1["work_state"], f1["state_rule"]) == ("work_now", "bill_patient_denial"), f1["state_basis"]
    assert f1["item_flags"] == ""


@pytest.fixture()
def ledger_store(tmp_path):
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    yield lg, tmp_path
    lg.close()


def test_the_flags_are_a_label_only_nothing_else_the_run_saves_moves(store, monkeypatch):
    """The same store analysed again with the flags and with run_flags giving nothing: every column but item_flags is the
    same (the time each run saw an item aside)."""
    from remitwatch import flags
    run_world(store)
    cols = [r[1] for r in store.conn.execute("PRAGMA table_info(findings)") if r[1] not in ("item_flags", "last_seen", "run_id")]

    def snap():
        return ([tuple(r) for r in store.conn.execute(f"SELECT {', '.join(cols)} FROM findings ORDER BY finding_id")],
                {r[0] for r in store.conn.execute("SELECT DISTINCT item_flags FROM findings WHERE COALESCE(stale,0)=0")})
    Detector(store, run_id="r2", today="2026-05-03").run()
    rows, kinds = snap()
    with monkeypatch.context() as m:
        m.setattr(flags, "run_flags", lambda item, st=None: "")
        Detector(store, run_id="r3", today="2026-05-03").run()
        rows_plain, kinds_plain = snap()
    assert rows == rows_plain
    assert kinds_plain == {""} and {"skin_sub", "radiation", "radiation_77600"} <= kinds


def test_the_run_stores_the_cases_each_rate_rests_on():
    """findings.recovery_n: the past cases of the level that gave the rate (the run's facts' answers, or the denials of the
    level); a whole claim's mixed codes the fewest of its codes that have a rate; None where no rate on record speaks."""
    from remitwatch import selfcheck as sc
    lv = {"gcrm": {}, "gcr": {"Testplan|11102|197": {"n": 40, "paid_n": 30, "rate": 0.75, "denied_cents": 1, "paid_cents": 1,
                                                       "median_days": None, "ema_n": 0},
                             "Testplan|17000|197": {"n": 12, "paid_n": 3, "rate": 0.25, "denied_cents": 1, "paid_cents": 1,
                                                    "median_days": None, "ema_n": 0}},
          "gc": {}, "gr": {}, "r": {"197": {"n": 300, "paid_n": 150, "rate": 0.5, "denied_cents": 1, "paid_cents": 1,
                                             "median_days": None, "ema_n": 0}}}
    rates = {"levels": lv, "all": {"n": 900, "paid_n": 300, "rate": 0.33, "denied_cents": 1, "paid_cents": 1, "median_days": None,
                                   "ema_n": 0}, "facts": {}}
    line = {"category": "denial", "signal": "DENIED_AUTH", "carc": "CO-197", "payer_group": "Testplan", "procedure_code": "11102",
            "shortfall_cents": 10_000}
    assert sc.expected_value_cases(line, rates) == (7_500, 0.75, sc.expected_value(line, rates)[2], 40)
    assert sc.expected_value_cases(dict(line, procedure_code="99999"), rates)[1:4:2] == (0.5, 300)     # every payer's, for the reason
    assert sc.expected_value_cases(dict(line, category="underpayment", signal="UNDERPAID_VS_OWN_RATE"), rates)[1::2] == (None, None)
    assert sc.expected_value_cases(dict(line, signal="CREDIT_BALANCE", category="refund"), rates)[1::2] == (0.0, None)
    whole = {"category": "denial", "signal": "CLAIM_DENIED_UNPAID", "carc": "197", "payer_group": "Testplan", "claim_key": "CK1",
             "line_key": None, "procedure_code": None, "shortfall_cents": 20_000, "service_date": "2026-03-02",
             "evidence": json.dumps({"codes": ["11102", "17000"]}), "claim_charges": {("11102", "2026-03-02"): 100, ("17000", "2026-03-02"): 100}}
    cents, rate, _basis, n = sc.expected_value_cases(whole, rates)
    assert rate == 0.5 and n == 12, (rate, n)                 # the fewer cases of its two codes
    for it in (line, whole, dict(line, procedure_code="99999")):
        assert sc.expected_value_cases(it, rates)[:3] == sc.expected_value(it, rates)


def test_apply_expected_values_writes_the_cases_beside_the_rate(store):
    """The run's save (selfcheck.apply_expected_values) writes recovery_n beside the rate and its basis, on both store
    kinds; an item no rate on record speaks for keeps none."""
    from remitwatch import selfcheck as sc
    lv = {"gcrm": {}, "gcr": {"Testplan|11102|197": {"n": 40, "paid_n": 30, "rate": 0.75, "denied_cents": 1, "paid_cents": 1,
                                                       "median_days": None, "ema_n": 0}}, "gc": {}, "gr": {}, "r": {}}
    rates = {"levels": lv, "all": None, "facts": {}}
    item(store, finding_id="RATED", payer_group="Testplan", procedure_code="11102", billed_code="11102", carc="197", shortfall_cents=10_000)
    item(store, finding_id="PLAIN", signal="UNDERPAID_VS_OWN_RATE", category="underpayment", carc="45", shortfall_cents=5_000)
    sc.apply_expected_values(store.conn, rates)
    got = {r[0]: r[1:] for r in store.conn.execute("SELECT finding_id, expected_value_cents, recovery_rate, recovery_n, recovery_basis FROM findings")}
    assert got["RATED"][:3] == (7_500, 0.75, 40) and "30 of 40" in got["RATED"][3], got["RATED"]
    assert got["PLAIN"][1:3] == (None, None), got["PLAIN"]


# ========================================================================================== C. the likelihood
def test_the_wilson_bound_ranks_many_cases_above_few():
    from remitwatch import flags
    w = flags.wilson_low
    assert w(1.0, 2) < w(0.95, 100) < w(0.97, 200)
    assert abs(w(1.0, 2) - 0.425) < 0.01 and abs(w(0.95, 100) - 0.901) < 0.01
    assert w(0.9, 50) > w(0.9, 10) > w(0.9, 2)
    assert w(0.0, 30) == 0.0 and w(0.5, 0) == 0.0 and w(None, 3) is None and w(0.5, None) is None
    assert all(0.0 <= w(p / 20, n) <= p / 20 + 1e-9 for p in range(21) for n in (1, 2, 5, 10, 100, 10_000))
    assert w(1.7, 5) == w(1.0, 5) and w(-1, 5) == 0.0 and w("x", 5) is None
    assert [flags.paid_words(x) for x in (0.0, 0.04, 0.05, 0.14, 0.5, 0.9, 0.94, 0.95, 1.0)] == [
        "Not paid so far", "Seldom paid", "Paid 1 time in 10", "Paid 1 time in 10", "Paid 5 times in 10", "Paid 9 times in 10",
        "Paid 9 times in 10", "Nearly always paid", "Nearly always paid"]


def test_the_default_order_is_the_likeliest_win_first_on_both_hosts(site):
    got = names(worklist(site)["items"])
    billers = [n for n in got if n != "OWNER"]
    assert billers == UNFLAGGED_ORDER + FLAGGED_ORDER, billers
    assert got[-1] == "OWNER"                                   # the owner's work after every item a biller works
    assert "F_BILL_SENT" not in got and "WAIT" not in got
    # what a patient paid for a service the payer put on the practice goes back: it is on the refunds list alone
    assert "OWED" not in got and names(worklist(site, state="refunds", category=None)["items"]) == ["OWED"]


def test_each_row_says_its_chance_in_words_with_its_basis(site):
    rows = {NAMES[i["finding_id"]]: i for i in worklist(site)["items"] if i["finding_id"] in NAMES}
    assert rows["CERT"]["likely"]["words"] == "Money received" and rows["CERT"]["likely"]["group"] == 0
    assert rows["R95"]["likely"]["words"] == "Nearly always paid" and "from 100 past cases" in rows["R95"]["likely"]["basis"]
    assert rows["R90A"]["likely"]["words"] == "Paid 9 times in 10" and rows["R22"]["likely"]["words"] == "Nearly always paid"
    assert "from 2 past cases" in rows["R22"]["likely"]["basis"] and rows["R22"]["likely"]["low"] < rows["R95"]["likely"]["low"]
    assert "until the next analysis counts them" in rows["OLD80"]["likely"]["basis"]
    assert rows["R00"]["likely"]["words"] == "Not paid so far" and rows["R00"]["likely"]["group"] == 1
    assert rows["NONE_BIG"]["likely"]["words"] == "Chance not known" and rows["NONE_BIG"]["likely"]["group"] == 2
    # a chance not known is an even chance on little evidence: below a strong record, above 1 of 10 and 0 of 30
    from remitwatch import flags
    assert rows["NONE_BIG"]["likely"]["low"] == flags.PRIOR_LOW and 0.25 < flags.PRIOR_LOW < 0.3
    assert rows["R22"]["likely"]["low"] > flags.PRIOR_LOW > rows["R10"]["likely"]["low"] >= rows["R00"]["likely"]["low"] == 0.0
    assert "even chance" in rows["NONE_BIG"]["likely"]["basis"]
    owed = site.c.get(f"/api/findings/{fid('OWED')}").json()["finding"]["likely"]
    assert owed["low"] == 0.0 and owed["words"] == "Nothing to win"
    assert all("—" not in r["likely"]["basis"] for r in rows.values())


def test_the_other_orders_stay_as_they_were_and_the_plans_lists_put_flagged_items_last(site):
    for sort in ("value", "shortfall", "deadline", "payer_money", "payer"):
        plain = names(worklist(site, sort=sort)["items"])
        last = names(worklist(site, sort=sort, flags_last=1)["items"])
        assert sorted(plain) == sorted(last)
        flagged = set(FLAGGED_ORDER)
        cut = [n for n in last if n != "OWNER"]
        assert cut == [n for n in plain if n not in flagged and n != "OWNER"] + [n for n in plain if n in flagged], sort
    by_dollars = names(worklist(site, sort="shortfall")["items"])
    assert by_dollars.index("F_SKIN") < by_dollars.index("R95")         # the menu's own orders mix flagged items in, as before


# ============================================================================== D. the `flag` filter everywhere
def _csv(site, **params) -> list[dict]:
    r = site.c.get("/api/findings.csv", params=params)
    assert r.status_code == 200, r.text
    return list(csv.DictReader(io.StringIO(r.text)))


def test_each_flag_filter_lists_what_it_names_and_its_count_line_tiles_counts_and_export_agree(site):
    from remitwatch import flags
    base = worklist(site)
    whole = base["work"]
    listed = {}
    for value in ("out", "only") + flags.KEYS:
        res = worklist(site, flag=value)
        got = [n for n in names(res["items"]) if n != "OWNER"]
        if value == "out":
            assert got == UNFLAGGED_ORDER, value
        elif value == "only":
            assert got == FLAGGED_ORDER, value
        else:
            assert got == [n for n in FLAGGED_ORDER if value in FLAGS_OF[n]], value
        listed[value] = res["work"]
        tiles = site.c.get("/api/desk", params={"category": WORKLIST, "tileset": "state", "flag": value}).json()["tiles"]
        assert (tiles["todo"]["n"], tiles["todo"]["cents"]) == (res["work"]["n"], res["work"]["cents"]), value
        counts = site.c.get("/api/worklist/counts", params={"category": WORKLIST, "live": 1, "status": "all", "state": "todo", "flag": value})
        assert counts.status_code == 200, counts.text
        assert (counts.json()["n"], counts.json()["cents"]) == (res["work"]["n"], res["work"]["cents"]), value
        rows = _csv(site, category=WORKLIST, live=1, status="all", state="todo", flag=value, owner="out", view="worklist")
        assert len(rows) == res["work"]["n"], value
        labels = {r["Flags"] for r in rows}
        if value == "out":
            assert labels == {""}
        elif value in flags.KEYS:
            assert all(flags.LABELS[value] in x for x in labels), labels
    # hide and only split the whole to the item and the cent; the kinds add up when no item has two flags
    assert listed["out"]["n"] + listed["only"]["n"] == whole["n"] and listed["out"]["cents"] + listed["only"]["cents"] == whole["cents"]
    assert sum(listed[k]["n"] for k in flags.KEYS) == listed["only"]["n"]
    # the counts beside the filter: each the list it opens, under the page's other filters, whatever flag is chosen
    for chosen in ("", "out", "skin_sub"):
        dk = site.c.get("/api/desk", params={"category": WORKLIST, "tileset": "state", "state": "todo", "status": "all", "flag": chosen}).json()
        assert {k: (v["n"], v["cents"]) for k, v in dk["flags"].items()} == {k: (v["n"], v["cents"]) for k, v in listed.items() if k != "out"}
        # each kind carries its label, so the Worklist's Flags filter keeps no list of its own
        assert {k: v.get("label") for k, v in dk["flags"].items()} == dict({"only": None}, **flags.LABELS)
    raw = _csv(site, category=WORKLIST, live=1, status="all", state="todo", owner="out")
    by = {r["finding_id"]: r["Flags"] for r in raw}
    assert by[fid("F_SKIN")] == "SKIN SUB" and by[fid("F_BILL")] == "BILL THE PATIENT" and by[fid("R95")] == ""
    assert "item_flags" not in raw[0]


def test_an_unknown_flag_filter_is_refused_on_every_endpoint_and_never_said_back(site):
    for path, extra in (("/api/findings", {}), ("/api/findings.csv", {}), ("/api/desk", {"category": WORKLIST}),
                        ("/api/worklist/counts", {"category": WORKLIST}), ("/api/appeals/appealable", {})):
        for bad in ("nope<script>", "x" * 500, "OUT"):
            r = site.c.get(path, params=dict(extra, flag=bad))
            assert r.status_code == 400, (path, bad, r.status_code)
            assert bad not in r.text and "flag" in r.text.lower(), r.text
        assert site.c.get(path, params=dict(extra, flag="")).status_code == 200, path


def test_appeal_everything_appealable_takes_the_flag_filter(site, monkeypatch):
    monkeypatch.setattr(site.api, "bulk_appeals_on", lambda: True)
    every = site.c.get("/api/appeals/appealable").json()
    hidden = site.c.get("/api/appeals/appealable", params={"flag": "out"}).json()
    only = site.c.get("/api/appeals/appealable", params={"flag": "only"}).json()
    ids = lambda a: {i["finding_id"] for i in a["items"]} | {i["finding_id"] for i in a["left_out"]["items"]}   # noqa: E731
    assert ids(hidden) | ids(only) == ids(every) and not ids(hidden) & ids(only)
    assert ids(only) and all(NAMES.get(i) in FLAGGED_ORDER for i in ids(only)), [NAMES.get(i) for i in ids(only)]


# ================================================================================================ E. Today's brief
def test_the_brief_says_the_flagged_part_of_work_now_and_the_likely_list_it_leads_with(site):
    from remitwatch import api_ema, flags
    b = site.c.get("/api/brief").json()
    fl, lk = b["flags"], b["likely"]
    only = worklist(site, flag="only")["work"]
    assert (fl["n"], fl["cents"]) == (only["n"], only["cents"]) and fl["n"] == len(FLAGGED_ORDER)
    whole = api_ema.count(dict(api_ema.TODO_GO))
    assert (lk["n"], lk["cents"]) == (whole["n"], whole["cents"]) == (worklist(site)["work"]["n"], worklist(site)["work"]["cents"])
    assert fl["go"] == {"state": "todo", "status": "all", "deadline": "", "flag": "only"}
    assert lk["go"]["sort"] == "likely" and lk["go"]["state"] == "todo"
    kinds = {k["key"]: k for k in fl["kinds"]}
    assert set(kinds) == set(flags.KEYS)
    for k, v in kinds.items():
        own = worklist(site, flag=k)["work"]
        assert (v["n"], v["cents"]) == (own["n"], own["cents"]) and v["label"] == flags.LABELS[k] and v["words"]


def test_the_flag_counts_in_one_pass_equal_each_kind_under_its_own_filter(site, monkeypatch):
    """Today's plan and the Worklist's counts count every kind of flag in one pass (api.flag_counts: one query, not one a
    kind, so the panel's next item is not kept waiting after a change). A list that holds a routine-rate pattern counts each
    kind under its own filter instead (its claims in range). Forced down that path, the counts are the same."""
    from remitwatch import api, flags
    w, params = api._filters(None, api.WORKLIST_CATEGORIES, None, None, "all", None, None, None, None, None, None, None, None, None, None,
                             True, 0, 0, state="todo", owner="out")
    one_pass = api.flag_counts(w, params, None)
    assert one_pass["only"]["n"] == len(FLAGGED_ORDER) and all(one_pass[k]["n"] for k in flags.KEYS)
    real = api._pattern_cents
    monkeypatch.setattr(api, "_pattern_cents", lambda ww, pp, dl: (0, {"a pattern": 1}) if ww == w else real(ww, pp, dl))
    assert api.flag_counts(w, params, None) == one_pass


def test_the_items_panel_carries_its_flags_and_its_one_press(site):
    f = site.c.get(f"/api/findings/{fid('F_77600_UHC')}").json()["finding"]
    assert [x["label"] for x in f["flags"]] == ["77600 RADIATION"] and "UnitedHealthcare does not pay 77600" in f["flags"][0]["words"]
    assert f["flag_action"]["status"] == "dismissed" and f["flag_action"]["note"] == "Not pursued: UHC does not pay 77600"
    assert f["likely"]["words"] == "Chance not known"
    sent = site.c.get(f"/api/findings/{fid('F_BILL_SENT')}").json()["finding"]
    assert sent["work_state"] == "waiting" and sent["flags"] == [] and sent["flag_action"] is None
    plain = site.c.get(f"/api/findings/{fid('R95')}").json()["finding"]
    assert plain["flags"] == [] and plain["flag_action"] is None


# ================================================================================================ F. the one press
def _press(site, name, who="Quorvalda Tisbenwick"):
    f = site.c.get(f"/api/findings/{fid(name)}").json()["finding"]
    a = f["flag_action"]
    r = site.c.post(f"/api/findings/{fid(name)}/status", json={"status": a["status"], "notes": a["note"], "seen_status": f["status"]},
                    headers=dict(H, **{"x-remitwatch-person": who}))
    assert r.status_code == 200, r.text
    return a, r.json()


def _history(db, name):
    c = sqlite3.connect(db)
    try:
        return c.execute("SELECT kind, from_status, to_status, actor, note, at FROM finding_events WHERE finding_id=? ORDER BY id",
                         (fid(name),)).fetchall()
    finally:
        c.close()


def test_one_press_lets_a_skin_substitute_go_with_its_reason_and_it_leaves_work_now_on_both_hosts(site):
    a, out = _press(site, "F_SKIN")
    assert a == {"flag": "skin_sub", "kind": "let_go", "status": "dismissed", "note": "Not pursued: skin substitute, often unpaid or under payer audit",
                 "button": "Let go", "said": "Let go", "title": a["title"]}
    assert out["change"]
    assert "F_SKIN" not in names(worklist(site)["items"])
    f = site.c.get(f"/api/findings/{fid('F_SKIN')}").json()["finding"]
    assert (f["status"], f["work_state"]) == ("dismissed", "accepted") and f["flags"] == [{"key": "skin_sub", "label": "SKIN SUB",
                                                                                            "words": f["flags"][0]["words"]}]
    assert site.c.get("/api/brief").json()["flags"]["n"] == len(FLAGGED_ORDER) - 1
    if site.mode == "serverless":
        from remitwatch import cloud
        from remitwatch.state import LocalState
        entries = cloud.read_actions(LocalState(str(site.tmp / "state")))
        assert [e["kind"] for _n, e in entries] == ["status"]
        (_n, e), = entries
        assert (e["finding_id"], e["status"], e["notes"], e["actor"]) == (fid("F_SKIN"), "dismissed", a["note"], "Quorvalda Tisbenwick")
        # the next run folds the journal into the store: the same status, note, person and history there
        c = sqlite3.connect(site.db)
        try:
            cloud.apply_actions(c, entries)
        finally:
            c.close()
    hist = _history(site.db, "F_SKIN")
    assert hist and hist[-1][:5] == ("manual", "open", "dismissed", "Quorvalda Tisbenwick", a["note"])


def test_one_press_bills_the_patient_and_the_item_waits_on_the_patient(server):
    a, _ = _press(server, "F_BILL")
    assert (a["kind"], a["status"], a["note"], a["button"]) == ("billed_patient", "appealed", states.BILLED_PATIENT, "Billed the patient")
    assert "F_BILL" not in names(worklist(server)["items"])
    f = server.c.get(f"/api/findings/{fid('F_BILL')}").json()["finding"]
    assert (f["status"], f["work_state"]) == ("appealed", "waiting") and f["flags"] == [] and f["flag_action"] is None
    assert _history(server.db, "F_BILL")[-1][:5] == ("manual", "open", "appealed", "Quorvalda Tisbenwick", "Billed the patient")


def test_the_press_is_undone_from_the_panel_as_any_status_is(server):
    _a, out = _press(server, "F_77600_UHC")
    assert "F_77600_UHC" not in names(worklist(server)["items"])
    r = server.c.post(f"/api/findings/{fid('F_77600_UHC')}/status", json={"undo_of": out["change"]}, headers=H)
    assert r.status_code == 200, r.text
    assert "F_77600_UHC" in names(worklist(server)["items"])
    _a, out = _press(server, "F_77600_UHC")
    r = server.c.post(f"/api/findings/{fid('F_77600_UHC')}/status", json={"status": "open", "notes": "Back to To do", "seen_status": "dismissed"},
                      headers=H)
    assert r.status_code == 200, r.text
    assert "F_77600_UHC" in names(worklist(server)["items"])


def test_a_run_never_overwrites_the_press_and_results_count_it_as_let_go_by_a_person(store):
    """The one press is a person's status: the next run keeps it (accepted, let go by that person, with the reason; the
    bill waits on the patient), and Results counts the let go among what a person let go, never as given up without a
    decision."""
    from remitwatch import actions, flags, results
    run_world(store)
    c = store.conn
    skin = c.execute("SELECT * FROM findings WHERE item_flags='skin_sub' AND COALESCE(stale,0)=0 ORDER BY finding_id LIMIT 1").fetchone()
    a = flags.flag_action(dict(skin))
    assert actions.apply_status(c, skin["finding_id"], a["status"], a["note"], None, "Quorvalda Tisbenwick", "2026-05-03T15:00:00+00:00",
                                "open")
    c.commit()
    Detector(store, run_id="r2", today="2026-05-04").run()
    after = dict(c.execute("SELECT * FROM findings WHERE finding_id=?", (skin["finding_id"],)).fetchone())
    assert (after["status"], after["work_state"], after["state_rule"]) == ("dismissed", "accepted", "person_let_go"), after["state_basis"]
    assert a["note"] in after["state_basis"] and "Quorvalda Tisbenwick" in after["state_basis"]
    assert results._closure({}, after, 0) == "let_go"
    _figs, got = results.compute(c, "2026-05-04")
    assert [skin["finding_id"], 0] in got["lists"]["work:let_go"]
    # the run's decision log names the person's rule for the state it came to, never an automatic one
    rows = c.execute("SELECT kind, rule FROM item_decisions WHERE finding_id=?", (skin["finding_id"],)).fetchall()
    assert all("person" in (r[1] or "") or r[0] in ("raised",) for r in rows), rows


# ========================================================================================================== G. Ask
def _ask(site, monkeypatch, calls):
    from remitwatch import api_chat
    from tests.test_chat import FakeClient, text, tool_results, tool_use
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    for name in ("REMITWATCH_CHAT", "REMITWATCH_CHAT_MODEL", "REMITWATCH_CHAT_EFFORT"):
        monkeypatch.delenv(name, raising=False)
    fake = FakeClient([([tool_use(n, a, f"tu{i}") for i, (n, a) in enumerate(calls)], "tool_use"), ([text("ok")], "end_turn")])
    monkeypatch.setattr(api_chat, "_client", lambda: fake)
    r = site.c.post("/api/chat", json={"messages": [{"role": "user", "text": "What is flagged?"}]}, headers=H)
    assert r.status_code == 200, r.text
    return tool_results(fake.sent)


def test_ask_counts_groups_and_lists_with_the_flag_filter_and_the_new_order(site, monkeypatch):
    from remitwatch import api_ema
    got = _ask(site, monkeypatch, [("count", {"list": "work_now", "flag": "out"}), ("count", {"list": "work_now"}),
                                   ("group", {"list": "work_now", "by": "payer", "flag": "only"}),
                                   ("list_items", {"list": "work_now", "limit": 25}),
                                   ("list_items", {"list": "work_now", "flag": "bill_patient"}),
                                   ("count", {"list": "work_now", "flag": "nope"}),
                                   ("item", {"id": fid("F_BILL_SENT")}), ("item", {"id": fid("F_BILL")})])
    (e1, hide), (e2, every), (e3, grouped), (e4, listed), (e5, bill), (e6, bad), (e7, sent), (e8, owed) = got
    assert not (e1 or e2 or e3 or e4 or e5 or e7 or e8) and e6
    # one item reads its state as the lists do: a person's Billed the patient since the run, waiting on the patient, unflagged
    assert (sent["state"], sent["flags"]) == ("waiting", []) and (owed["state"], owed["flags"]) == ("work_now", ["BILL THE PATIENT"])
    own = api_ema.count(dict(api_ema.TODO_GO, flag="out"))
    assert (hide["items"], hide["dollars"]) == (own["n"], round(own["cents"] / 100, 2))
    assert every["flagged"]["items"] == len(FLAGGED_ORDER) and every["items"] - every["flagged"]["items"] == hide["items"]
    assert {x["flag"] for x in every["flagged"]["by_flag"]} == {"SKIN SUB", "77600 RADIATION", "RADIATION", "BILL THE PATIENT"}
    assert sum(g["items"] for g in grouped["groups"]) + grouped.get("other_groups", {"items": 0})["items"] == len(FLAGGED_ORDER)
    rows = listed["items"]
    assert [NAMES[r["id"]] for r in rows] == (UNFLAGGED_ORDER + FLAGGED_ORDER)[:25][:len(rows)]
    assert rows[0]["likelihood"] == "Money received" and rows[0]["flags"] == []
    skin = next(r for r in rows if NAMES[r["id"]] == "F_SKIN")
    assert skin["flags"] == ["SKIN SUB"]
    assert [NAMES[r["id"]] for r in bill["items"]] == ["F_BILL", "OLD_BILL"] and all(r["flags"] == ["BILL THE PATIENT"] for r in bill["items"])
    assert "flag" in json.dumps(bad).lower()


# ============================================================================ H. every other figure stays as it was
def test_every_figure_but_the_default_order_is_what_it_was_without_the_flags(world, tmp_path, monkeypatch):
    """Today's strip and plan, the tiles, the counts by kind, the badges, Results' figures, the weekly email and the weekly
    self-audit: the same with the flags stored and with them emptied; only the default order and the rows' words differ."""
    def figures(site):
        b = site.c.get("/api/brief").json()
        out = {k: b.get(k) for k in ("work", "batches", "decide", "missed", "done", "follow_ups", "badges", "owner_work", "written_off",
                                     "no_answer", "score_week", "skin_policy", "owner_rule")}
        out["today"] = site.c.get("/api/ema/today").json().get("states")
        out["desk"] = site.c.get("/api/desk", params={"category": WORKLIST, "tileset": "all"}).json()
        out["results"] = {k: v for k, v in site.c.get("/api/results/scoreboard").json().items() if k != "as_of"}    # the moment it was worked out
        # the weekly email (its first line is the moment it was written) and the weekly self-audit (its id, time and run time aside)
        from remitwatch import report, selfcheck
        st = Store(site.db)
        try:
            out["weekly"] = report.build_report(st).splitlines()[1:]
            out["audit"] = {k: v for k, v in selfcheck.self_audit(st.conn, today=TODAY, force=True).items() if k not in ("audit_id", "at", "seconds")}
        finally:
            st.close()
        assert out["weekly"] and out["audit"].get("precision"), out
        return json.loads(json.dumps(out, sort_keys=True, default=str))
    for d in ("a", "b"):
        (tmp_path / d).mkdir()
    with_flags = figures(_open(world, tmp_path / "a", monkeypatch, "server"))
    bare = tmp_path / "bare"
    bare.mkdir()
    shutil.copy(world, str(bare / "store.sqlite"))
    shutil.copy(os.path.join(os.path.dirname(world), "ema_ledger.sqlite"), str(bare / "ema_ledger.sqlite"))
    c = sqlite3.connect(str(bare / "store.sqlite"))
    c.execute("UPDATE findings SET item_flags=''")
    c.commit()
    c.close()
    without = figures(_open(str(bare / "store.sqlite"), tmp_path / "b", monkeypatch, "server"))
    for key in with_flags:
        if key == "desk":
            with_flags[key].pop("flags", None)
            without[key].pop("flags", None)
        assert with_flags[key] == without[key], key


def test_the_dashboards_copy_is_built_again_for_the_flags_and_the_cases():
    from remitwatch import cloud
    assert int(cloud.SERVING_BUILD) >= 19           # 19 made the copy again for the flags; a later build keeps it
    assert detect.EXTRA_FINDING_COLS["item_flags"] == "TEXT" and detect.EXTRA_FINDING_COLS["recovery_n"] == "INTEGER"
    # a change to the flags' rule is saved on every item by the next analysis (the rules hash moves with flags.py)
    assert "flags.py" in detect.RULE_FILES
    from remitwatch import runlog
    assert "item_flags" not in runlog.TRACKED and "recovery_n" not in runlog.TRACKED
