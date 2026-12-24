"""
The service split (task 718, plans/HANDOFF.md "Next to build"). The owner counts skin substitutes and radiation as money
that will not come back, for their own analysis only; the app keeps listing and working them, so the dashboard shows each
money figure in parts of its own (CLAUDE.md, "The dashboard is the answer"):

  A. one rule per code: codes.is_radiation_code reads a code's base the way the Skin substitute label reads a code (an HC:
     prefix and modifiers dropped); codes.service_family_of_code gives skin_substitute, radiation or other (None for no
     code). code_category and activity's families give what they gave for every code, and story's bundled-radiation appeal
     wording covers every radiation code (77336 too);
  B. one rule per item: states.service_family is skin_substitute exactly when the Skin substitute label is set (the two
     never disagree), else radiation when any code the label reads is one, else other;
  C. every item the run saves carries it (findings.service_family), on both store kinds, with EMA's reports and without;
     NULL means "not labeled yet", a part of its own until the next analysis, never guessed;
  D. a label only: no state, amount, ranking, figure or decision row moves with it;
  E. the API: a `family` filter on every Worklist endpoint (an unknown name is a 400); the parts of Today's Work now and of
     the owner's line, which add up to the whole to the cent, each the count of the list its link opens (the list's count
     line, its export, the page's tiles and the counts); "Appeal everything appealable" under the filter; a Service column
     in both exports. On a server's store and Vercel's dashboard copy: labeled, not labeled yet, and with no column at all;
  F. the pages: Today's line under Work now and the owner's parts, in whole dollars that add up to the whole shown, exact
     cents on hover, each a link to its own list; the Worklist's Service select, carried on every call.

Every patient, claim, payer and amount is invented (tests/ema_fixtures.py and the builders of tests/test_states.py and
tests/test_skin_subs.py).
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import itertools
import json
import os
import re
import shutil
import sqlite3
import string
import subprocess

import pytest

from remitwatch import activity, codes, detect, insights, runlog, runtime, states, story
from remitwatch import ema_ledger as el
from remitwatch import ema_reports as er
from remitwatch.detect import Detector
from remitwatch.store import Store
from tests import ema_fixtures as F
from tests.test_skin_label import LABEL_COLS, _priced, figures
from tests.test_skin_subs import STATIC, _schema, compact_store, skin_world
from tests.test_states import SVC, TODAY, adj, charge, item, later, ln, load, remit
from tests.test_states import _env as _states_env  # noqa: F401  (the same environment as test_states)
from tests.test_states import ledger  # noqa: F401  (a fixture: EMA's postings ledger beside the store)

D = dt.date
P = F.PAYERS
SPLIT_COLS = LABEL_COLS + ("service_family",)


@pytest.fixture(params=["file", "compact"])
def store(request, tmp_path):
    """Both store kinds: the server's file store and the compact in-memory image the serverless cycle builds."""
    s = _schema(Store(str(tmp_path / "store.sqlite"))) if request.param == "file" else compact_store()
    yield s
    s.close()


def restate(store, today: str = TODAY, run_id: str = "rs") -> dict:
    """The run's own state step (detect.Detector._set_states, where the save labels every item) on the rows as stored,
    written back with the labels: {finding_id: row}."""
    rows = [dict(r) for r in store.conn.execute("SELECT * FROM findings WHERE COALESCE(stale,0)=0")]
    Detector(store, run_id=run_id, today=today)._set_states(rows)
    store.conn.executemany(f"UPDATE findings SET {', '.join(c + '=?' for c in SPLIT_COLS)} WHERE finding_id=?",
                           [tuple(r.get(c) for c in SPLIT_COLS) + (r["finding_id"],) for r in rows])
    store.conn.commit()
    return {r["finding_id"]: r for r in rows}


# ------------------------------------------------------------------------------------------------ A. one rule per code
FAMILY_EDGES = [
    # radiation: the code's base, read as the Skin substitute label reads a code
    ("77401", "radiation"), ("77401 GC", "radiation"), ("HC:77401:GC", "radiation"), ("hc:77401:gc", "radiation"),
    (" 77401 ", "radiation"), ("77401-GC", "radiation"), ("g6001", "radiation"), ("G6017", "radiation"), ("0394T", "radiation"),
    ("0395t", "radiation"), ("77336", "radiation"), ("77417", "radiation"), ("77299", "radiation"), ("77600", "radiation"),
    # skin substitutes: the label's own rule (codes.skin_substitute_kind)
    ("Q4101", "skin_substitute"), ("q4186-kx", "skin_substitute"), ("a2005", "skin_substitute"), ("A2999", "skin_substitute"),
    ("15271", "skin_substitute"), ("15278", "skin_substitute"), ("C5271", "skin_substitute"), ("HC:Q4101", "skin_substitute"),
    # neither (C9363 is in code_category's skin substitute pricing family, but no skin substitute: the label's rule decides)
    ("C9363", "other"), ("C9250", "other"), ("Q4001", "other"), ("Q4099", "other"), ("15270", "other"), ("15279", "other"),
    ("C5270", "other"), ("G6018", "other"), ("0396T", "other"), ("99213", "other"), ("17311", "other"), ("J3490", "other"),
    ("JUNK!!", "other"), ("#$%", "other"), ("Q41000", "other"), ("7", "other"),
    # no code at all
    ("", None), ("   ", None), (None, None),
]


@pytest.mark.parametrize("code,family", FAMILY_EDGES)
def test_the_family_of_a_code_at_every_edge(code, family):
    assert codes.service_family_of_code(code) == family
    assert codes.is_radiation_code(code) is (family == "radiation")
    # the code as a line item's own billed code, and as the one code of an item with no line: an item is always labeled
    assert states.service_family({"line_key": "LK-1", "billed_code": code}) == (family or "other")
    assert states.service_family({"line_key": None, "procedure_code": code, "billed_code": code, "evidence": {}}) == (family or "other")


def _five_char_codes():
    """Every five-character code a remittance carries: CPT (five digits), HCPCS (a letter and four digits) and the
    Category III codes (four digits and a letter)."""
    return itertools.chain((f"{n:05d}" for n in range(100000)), (f"{a}{n:04d}" for a in string.ascii_uppercase for n in range(10000)),
                           (f"{n:04d}{a}" for a in "FTMU" for n in range(10000)))


def _messy_codes():
    """Codes as a file may write them: any case, spaces around, a modifier after, an HC: prefix; and junk."""
    out = ["", " ", "7", "77", "770", "JUNK!!", "#$%", "Q41", "Q41000", "None", "\t77401\n", "77401GC", None]
    for c in ("77401", "77336", "G6001", "0394T", "Q4101", "A2005", "99213", "15271", "C5271", "C9363", "J3490", "17311", "88305",
              "96910", "G2211", "99024", "11102", "12032"):
        out += [c.lower(), f" {c} ", f"{c} GC", f"{c}-59", f"HC:{c}:GC", f"HC:{c}", f"{c},25"]
    return out


def _code_category_as_built(code):
    """codes.code_category as on main 0acc5ab, before the split: the reference every code is checked against."""
    if not code:
        return "other"
    if code in codes.EM_CODES:
        return "em"
    if code in codes.RADIATION_CODES or code.startswith("77"):
        return "radiation"
    if codes.SKIN_SUBSTITUTE_RE.match(code):
        return "skin_substitute"
    if codes.DRUG_RE.match(code):
        return "drug"
    if code.startswith("1731") or code in ("17312", "17313", "17314", "17315"):
        return "mohs"
    if code.startswith("1110"):
        return "biopsy"
    if code.startswith("170") or code.startswith("171"):
        return "destruction"
    if code.startswith("114") or code.startswith("116") or code.startswith("113") or code.startswith("112"):
        return "excision"
    if code.startswith("12") or code.startswith("13") or code.startswith("14") or code.startswith("15"):
        return "repair"
    if code.startswith("88"):
        return "pathology"
    if code.startswith("969") or code.startswith("9691"):
        return "phototherapy"
    if code.startswith("119"):
        return "injection"
    if code == "G2211":
        return "g2211"
    if code == "99024":
        return "postop"
    return "other"


def _activity_family_as_built(code):
    """activity.service_family as on main 0acc5ab, before the split."""
    c = code or ""
    if c in activity.EM_NEW:
        return "new_visit"
    if c in activity.EM_EST:
        return "est_visit"
    if c in activity.BIOPSY:
        return "biopsy"
    if c in ("17000", "17003", "17004"):
        return "destruction_premalignant"
    if c in ("17110", "17111", "17106", "17107", "17108", "17250"):
        return "destruction_benign"
    if c.startswith("172"):
        return "destruction_malignant"
    if c.startswith("1731"):
        return "mohs"
    if c[:3] in ("112", "113", "114", "116"):
        return "excision"
    if len(c) == 5 and c.isdigit() and c[:2] in ("12", "13", "14", "15"):
        return "repair"
    if c in codes.RADIATION_CODES or c.startswith("77"):
        return "radiation"
    if len(c) == 5 and c.isdigit() and c[0] == "8":
        return "pathology"
    if codes.SKIN_SUBSTITUTE_RE.match(c):
        return "skin_substitute"
    if codes.DRUG_RE.match(c):
        return "drug"
    if c in ("11900", "11901"):
        return "injection"
    if c == "96372":
        return "therapy_injection"
    if c.startswith("969"):
        return "phototherapy"
    if c == "G2211":
        return "visit_addon"
    if c == "99024":
        return "postop"
    return "other"


def test_code_category_gives_what_it_gave_for_every_code_and_its_radiation_is_the_one_rule():
    """The radiation rule lives in one place (codes.is_radiation_code): code_category's verdict is unchanged for every code
    it can be given, and on every clean code its radiation is exactly that rule's."""
    changed = [c for c in itertools.chain(_five_char_codes(), _messy_codes()) if codes.code_category(c) != _code_category_as_built(c)]
    assert not changed, changed[:20]
    differ = [c for c in _five_char_codes() if (codes.code_category(c) == "radiation") is not codes.is_radiation_code(c)]
    assert not differ, differ[:20]


def test_activitys_families_are_what_they_were_for_every_code():
    """The provider tables' families (activity.service_family, a different grouping) read radiation by the same rule and
    give what they gave for every code."""
    changed = [c for c in itertools.chain(_five_char_codes(), _messy_codes()) if activity.service_family(c) != _activity_family_as_built(c)]
    assert not changed, changed[:20]


def test_no_code_is_both_a_skin_substitute_and_radiation_and_the_families_are_three():
    assert codes.SERVICE_FAMILIES == ("skin_substitute", "radiation", "other")
    both = [c for c in itertools.chain(_five_char_codes(), _messy_codes()) if codes.skin_substitute_kind(c) and codes.is_radiation_code(c)]
    assert not both, both[:20]
    assert {codes.service_family_of_code(c) for c in itertools.chain(_five_char_codes(), _messy_codes())} <= set(codes.SERVICE_FAMILIES) | {None}


RADIATION_NEEDS = ["the treatment record of the course (each fraction and what was delivered)", "the physician's order for the course"]


@pytest.mark.parametrize("code", ["77336", "77427", "G6012", "0394T", "77417", "77401 GC", "g6001"])
def test_a_bundled_radiation_service_gets_the_radiation_appeal_wording_for_every_radiation_code(code):
    """story.py's own shorter radiation list is gone: its bundled-radiation appeal wording covers every radiation code
    (codes.is_radiation_code), 77336 among them, which the old list left to the procedure-note wording."""
    conn = sqlite3.connect(":memory:")
    try:
        needs, why = story._appeal_needs(conn, {"signal": "PROCEDURE_BUNDLED", "procedure_code": code, "service_date": "2026-03-02",
                                                "carc": "97", "rarc": None, "evidence": "{}", "payer_group": "Test Payer"}, {})
        other, biopsy = (story._appeal_needs(conn, {"signal": "PROCEDURE_BUNDLED", "procedure_code": c, "service_date": "2026-03-02",
                                                    "carc": "97", "rarc": None, "evidence": "{}", "payer_group": "Test Payer"}, {})
                         for c in ("17110", "11102"))
    finally:
        conn.close()
    assert needs == RADIATION_NEEDS
    assert why.startswith(f"{code} is a service separate from the radiation delivery it was bundled into"), why
    assert other[0] != RADIATION_NEEDS and other[0][0] == "the operative or procedure note"         # (the control)
    # (a biopsy has papers of its own since the read of 24 Dec 2026, also where no remittance row is at hand)
    assert biopsy[0] != RADIATION_NEEDS and "with the site of each lesion marked" in biopsy[0][0], biopsy
    assert not hasattr(story, "RADIATION_CODES")


# ------------------------------------------------------------------------------------------------ B. one rule per item
SHAPES = [
    ("a line: its own billed code", {"line_key": "LK-1", "billed_code": "77336", "procedure_code": "77336"}, "radiation"),
    ("a line: a code with a modifier", {"line_key": "LK-1", "billed_code": "77401 GC", "procedure_code": "77401"}, "radiation"),
    ("a line: a product", {"line_key": "LK-1", "billed_code": "Q4101", "procedure_code": "Q4101"}, "skin_substitute"),
    ("a line: an application", {"line_key": "LK-1", "billed_code": "15271", "procedure_code": "15271"}, "skin_substitute"),
    ("a line: a pass-through code", {"line_key": "LK-1", "billed_code": "C9363", "procedure_code": "C9363"}, "other"),
    ("a line goes by its billed code", {"line_key": "LK-1", "billed_code": "99213", "procedure_code": "77336"}, "other"),
    ("a line with no billed code", {"line_key": "LK-1", "billed_code": None, "original_procedure_code": "G6001", "procedure_code": "99213"},
     "radiation"),
    ("a line with no code at all", {"line_key": "LK-1", "billed_code": None, "procedure_code": None}, "other"),
    ("a whole claim with radiation among its services", {"line_key": None, "evidence": {"codes": ["99213", "77336"]}}, "radiation"),
    ("a whole claim with a product and radiation: skin first", {"line_key": None, "evidence": {"codes": ["77336", "Q4101"]}},
     "skin_substitute"),
    ("a whole claim of visits", {"line_key": None, "evidence": {"codes": ["99213", "11102"]}}, "other"),
    ("a claim's unpaid services", {"line_key": None, "evidence": {"unpaid": [["77401", "2026-03-02"], ["99213", "2026-03-02"]]}},
     "radiation"),
    ("an item from EMA alone", {"line_key": None, "evidence": {"lines": [["G6001", "2026-03-02", 1, 3000]]}}, "radiation"),
    ("a repricing request: its codes as keys", {"line_key": None, "evidence": {"codes": {"77336": 2, "99213": 1}}}, "radiation"),
    ("a repricing request: its claims' codes", {"line_key": None, "evidence": {"claims": [["C1", "2026-03-02", "77336", 1000, 1200,
                                                                                           "2026-09-24"]]}}, "radiation"),
    ("a routine-rate review: its one code", {"line_key": None, "signal": "SECOND_RATE", "procedure_code": "77336", "billed_code": "77336",
                                             "evidence": {"claims": [["C1", "2026-03-02", 21000, "2026-09-24"]]}}, "radiation"),
    ("a routine-rate review of a product", {"line_key": None, "signal": "SECOND_RATE", "procedure_code": "A2005", "billed_code": "A2005",
                                            "evidence": {"claims": [["C1", "2026-03-02", 21000, "2026-09-24"]]}}, "skin_substitute"),
    ("no code anywhere", {"line_key": None, "evidence": {}}, "other"),
    ("evidence that does not read", {"line_key": None, "evidence": "not json"}, "other"),
]


@pytest.mark.parametrize("name,it,family", SHAPES, ids=[s[0] for s in SHAPES])
def test_an_items_family_by_its_shape(name, it, family):
    raw = it.get("evidence", {})
    for ev in ((raw, json.dumps(raw)) if not isinstance(raw, str) else (raw,)):     # as the run holds it, and as the store keeps it
        x = dict(it, evidence=ev, service_date="2026-03-02")
        assert states.service_family(x) == family, x
        assert (family == "skin_substitute") is bool(states.skin_kind(x)), x


def test_skin_substitute_exactly_when_the_skin_label_is_set_for_every_shape_and_code():
    """The two labels never disagree, and radiation is any code the label reads that is one, whatever an item's shape."""
    edge = [c for c, _f in FAMILY_EDGES]
    seen = set()
    for a in edge:
        items = [{"line_key": "LK-1", "billed_code": a}, {"line_key": "LK-1", "billed_code": None, "procedure_code": a},
                 {"line_key": "LK-1", "billed_code": None, "original_procedure_code": a, "procedure_code": "99213"}]
        for b in edge:
            items.append({"line_key": None, "evidence": {"codes": [a, b]}})
            items.append({"line_key": None, "procedure_code": a, "evidence": {"unpaid": [[b, "2026-03-02"]]}})
        for it in items:
            fam = states.service_family(it)
            seen.add(fam)
            assert fam in codes.SERVICE_FAMILIES, it
            assert (fam == "skin_substitute") is bool(states.skin_kind(it)), it
            if fam != "skin_substitute":
                assert (fam == "radiation") is any(codes.is_radiation_code(c) for c in states._skin_label_codes(it)), it
    assert seen == set(codes.SERVICE_FAMILIES)


# ------------------------------------------------------------------------------------- C. the run labels every item
def radiation_world(store):
    """Two claims of one day: a medical physics consultation (77336) and a treatment delivery (G6001) denied, and a
    treatment delivery bundled (77401) beside a visit denied (99213)."""
    remit(store, trace="T5", paid_on="2026-03-28", claims=[{"pcn": F.claim_id(5), "lines": [
        ln("77336", 400, 0, [("CO", "50", 400)], lcn="1"), ln("G6001", 300, 0, [("CO", "50", 300)], lcn="2")]}])
    remit(store, trace="T6", paid_on="2026-03-28", claims=[{"pcn": F.claim_id(6), "lines": [
        ln("77401", 200, 0, [("CO", "97", 200)], lcn="1"), ln("99213", 150, 0, [("CO", "50", 150)], lcn="2")]}])


WANT = {"Q4186": "skin_substitute", "15275": "skin_substitute", "A2001": "skin_substitute", "Q4001": "other", "C9250": "other",
        "77336": "radiation", "G6001": "radiation", "77401": "radiation", "99213": "other"}


def _rows(store) -> list[dict]:
    return [dict(r) for r in store.conn.execute("SELECT * FROM findings")]


def test_the_run_labels_every_item_it_saves_by_the_one_rule(store):
    skin_world(store)
    radiation_world(store)
    Detector(store, run_id="r1", today=TODAY).run()
    got = _rows(store)
    assert got and not [r["finding_id"] for r in got if r["service_family"] is None]
    for r in got:
        assert r["service_family"] == states.service_family(r), r["finding_id"]
        assert (r["service_family"] == "skin_substitute") is bool(r["skin_kind"]), r["finding_id"]
    lines = {(r["patient_control_number"], r["procedure_code"]): r["service_family"] for r in got if r["line_key"] and not r["stale"]}
    want = {(F.claim_id(1), "Q4186"): "skin_substitute", (F.claim_id(1), "15275"): "skin_substitute",
            (F.claim_id(2), "15275"): "skin_substitute", (F.claim_id(3), "Q4001"): "other", (F.claim_id(3), "C9250"): "other",
            (F.claim_id(4), "A2001"): "skin_substitute", (F.claim_id(5), "77336"): "radiation", (F.claim_id(5), "G6001"): "radiation",
            (F.claim_id(6), "77401"): "radiation", (F.claim_id(6), "99213"): "other"}
    assert {k: lines.get(k) for k in want} == want, lines


def test_with_emas_reports_the_items_from_ema_alone_are_labeled_too(store, ledger, tmp_path):
    """EMA's reports read (an A/R-less Production file through the real readers): the denials only EMA saw are items of
    their own (source 'ema'), labeled by their codes like every other."""
    radiation_world(store)
    rows, ar = [], []
    # EMA claims 7 to 10, denied in EMA alone: no remittance answers them (radiation_world's claims are patient 0's 77336,
    # G6001, 77401 and 99213, so EMA's 77336 is another patient's)
    for link, cpt, pat in ((7, "77336", 1), (8, "G6012", 2), (9, "99214", 3), (10, "15275", 0)):
        rows += [charge(F.link_no(link), cpt=cpt, amount=400, patient=pat, payer=P["commercial"], primary=P["commercial"]),
                 adj(F.link_no(link), "CO-50", 400, cpt=cpt, patient=pat, posted=D(2026, 4, 10), payer=P["commercial"],
                     primary=P["commercial"])]
        ar.append(F.ar_row(claim=F.claim_id(link), link=F.link_no(link), status="Denied", denial=400, current=0,
                           aging=D(2026, 4, 25), svc=SVC, patient=pat, primary=P["commercial"]))
    load(store, ledger, tmp_path, rows + [later()], ar)
    Detector(store, run_id="e1", today=TODAY).run()
    got = _rows(store)
    ema = {r["procedure_code"]: r["service_family"] for r in got if r["source"] == "ema"}
    assert ema, "control: EMA's reports add items of their own"
    assert not [r["finding_id"] for r in got if r["service_family"] is None]
    for r in got:
        assert r["service_family"] == states.service_family(r), r["finding_id"]
    assert ema == {"77336": "radiation", "G6012": "radiation", "99214": "other", "15275": "skin_substitute"}, ema


# ------------------------------------------------------------------------------------------------ D. a label only
TRACKED_AS_BUILT = ("status", "work_state", "follow_up_on", "appeal_deadline", "legal_deadline", "signal", "stale", "shortfall_cents",
                    "expected_cents", "expected_value_cents", "recovery_rate", "ema_outcome")
CARRIED_AS_BUILT = ("line_key", "claim_key", "category", "payer_group")


def test_the_label_is_never_tracked_and_a_run_that_only_labels_writes_no_decision_row(store):
    """A run that only adds the label (a store saved before the column: the first run after the deploy) writes no
    decision row, and the decision log tracks what it tracked."""
    assert runlog.TRACKED == TRACKED_AS_BUILT and runlog.CARRIED == CARRIED_AS_BUILT
    skin_world(store)
    radiation_world(store)
    Detector(store, run_id="r1", today=TODAY).run()
    store.conn.execute("UPDATE findings SET service_family=NULL")       # as a store saved before the column holds it
    store.conn.commit()
    before = store.conn.execute("SELECT COUNT(*) FROM item_decisions").fetchone()[0]
    Detector(store, run_id="r2", today=TODAY).run()
    assert not store.conn.execute("SELECT COUNT(*) FROM findings WHERE service_family IS NULL").fetchone()[0]
    assert store.conn.execute("SELECT COUNT(*) FROM findings WHERE service_family='radiation'").fetchone()[0] >= 3
    rows = store.conn.execute("SELECT kind, rule, change FROM item_decisions WHERE run_id='r2'").fetchall()
    assert not rows and store.conn.execute("SELECT COUNT(*) FROM item_decisions").fetchone()[0] == before, rows
    assert not store.conn.execute("SELECT COUNT(*) FROM item_decisions WHERE change LIKE '%service_family%'").fetchone()[0]


def _by_id(store) -> dict:
    return {r["finding_id"]: r for r in _rows(store)}


def test_nothing_but_the_label_moves_when_the_label_says_otherwise(store, monkeypatch):
    """The same store analysed with the rule, then with a rule that calls everything radiation: every column of every item
    but the label is what it was (states, amounts, deadlines, ranking, ids), and no decision row is written. The flags read
    the label (remitwatch.flags: SKIN SUB and RADIATION are the service family's), so they follow it, and nothing else."""
    skin_world(store)
    radiation_world(store)
    Detector(store, run_id="r1", today=TODAY).run()
    a = _by_id(store)
    Detector(store, run_id="r2", today=TODAY).run()
    b = _by_id(store)
    # what two runs of the same store differ in by themselves (the run's own marks), and the clock's columns
    volatile = {k for fid, r in b.items() for k in r if a.get(fid, {}).get(k) != r[k]}
    volatile |= {k for r in b.values() for k in r if k.endswith(("_seen", "_at")) or k in ("run_id",)}
    decisions = store.conn.execute("SELECT COUNT(*) FROM item_decisions").fetchone()[0]
    assert {r["service_family"] for r in b.values()} > {"radiation"}
    monkeypatch.setattr(states, "service_family", lambda it: "radiation")
    Detector(store, run_id="r3", today=TODAY).run()
    c = _by_id(store)
    assert {r["service_family"] for r in c.values()} == {"radiation"}           # (the rule the run used is the patched one)
    from remitwatch import flags
    rad = {fid for fid, r in c.items() if {"radiation", "radiation_77600"} & set((r["item_flags"] or "").split(","))}
    assert rad == {fid for fid, r in c.items() if not flags._owed(r)} and rad, {fid: r["item_flags"] for fid, r in c.items()}
    skip = volatile | {"service_family", "item_flags"}
    assert set(c) == set(b)
    assert {fid: {k: v for k, v in r.items() if k not in skip} for fid, r in c.items()} == \
        {fid: {k: v for k, v in r.items() if k not in skip} for fid, r in b.items()}
    assert store.conn.execute("SELECT COUNT(*) FROM item_decisions").fetchone()[0] == decisions


def test_every_figure_is_what_it_was_with_the_label_emptied_wrong_or_gone(store, monkeypatch):
    """Today's plan, Results' figures and scoreboard, the deadline alert, the weekly report and each item's state and
    ranking (tests/test_skin_label.figures): the same with the label as the run stores it, emptied (a store saved before
    the column), wrong everywhere, and with no column at all."""
    monkeypatch.setattr(runtime, "practice_today", lambda days=0: (D.fromisoformat(TODAY) + dt.timedelta(days=days)).isoformat())
    skin_world(store)
    radiation_world(store)
    Detector(store, run_id="r1", today=TODAY).run()
    _priced(store)
    restate(store, run_id="r1s")
    want = figures(store)
    assert want["work"]["total"]["cents"] > 0
    store.conn.execute("UPDATE findings SET service_family=NULL")
    store.conn.commit()
    assert figures(store) == want
    monkeypatch.setattr(states, "service_family", lambda it: "skin_substitute")
    got = restate(store, run_id="r1w")
    assert {r["service_family"] for r in got.values()} == {"skin_substitute"}
    assert figures(store) == want
    store.conn.execute("ALTER TABLE findings DROP COLUMN service_family")
    store.conn.commit()
    assert figures(store) == want


# --------------------------------------------------------------------------- E. the API, on both hosts and three stores
PRICES = {"Q4186": 300050, "A2001": 200049, "15275": 25025, "Q4001": 8099, "C9250": 40001, "99213": 6037, "77336": 33851,
          "G6001": 12351, "77401": 4567}


def build_split_world(path: str) -> None:
    """The skin substitute world and the radiation world analysed, priced in odd cents (the parts' rounding shows), with a
    whole-claim denial whose services include a radiation code and two of the owner's routine-rate reviews (radiation, with
    a claim due within 7 days and one later; a product): the date ranges count a review by its claims in range."""
    s = _schema(Store(path))
    try:
        skin_world(s)
        radiation_world(s)
        Detector(s, run_id="w1", today=TODAY).run()
        c = s.conn
        for code, cents in PRICES.items():
            c.execute("UPDATE findings SET shortfall_cents=?, expected_cents=? WHERE procedure_code=?", (cents, cents, code))
        c.execute("UPDATE findings SET appeal_deadline='2026-05-07', legal_deadline=NULL, actionable='appeal' WHERE COALESCE(stale,0)=0")
        c.execute("UPDATE findings SET appeal_deadline='2026-05-20' WHERE procedure_code IN ('15275', 'A2001', 'G6001', 'C9250')")
        c.commit()
        item(s, finding_id="WHOLE_RAD", signal="CLAIM_DENIED_UNPAID", line_key=None, procedure_code=None, billed_code=None, carc="50",
             patient_control_number=F.claim_id(5), evidence={"codes": ["99213", "77336"]}, shortfall_cents=45677, expected_cents=45677,
             appeal_deadline="2026-05-20", actionable="appeal")
        item(s, finding_id="RATE_RAD", signal="SECOND_RATE", category="underpayment", actionable="review", line_key=None, claim_key=None,
             patient_control_number=None, service_date=None, procedure_code="77336", billed_code="77336", shortfall_cents=36000,
             expected_cents=None, appeal_deadline="2026-07-01",
             evidence={"claims": [[F.claim_id(5), "2026-03-02", 21000, "2026-05-08"], [F.claim_id(8), "2026-01-05", 21000, "2026-07-01"]],
                       "deadlines": [["2026-05-08", 1, 20000], ["2026-07-01", 1, 16000]]})
        item(s, finding_id="RATE_SKIN", signal="SECOND_RATE", category="underpayment", actionable="review", line_key=None, claim_key=None,
             patient_control_number=None, service_date=None, procedure_code="A2001", billed_code="A2001", shortfall_cents=36001,
             expected_cents=None, appeal_deadline="2026-09-24",
             evidence={"claims": [[F.claim_id(4), "2026-03-02", 21000, "2026-09-24"]], "deadlines": [["2026-09-24", 1, 36001]]})
        restate(s, run_id="w1s")
        ago = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=1)).isoformat(timespec="seconds")
        c.execute("UPDATE findings SET status_changed_at=NULL, last_seen=?", (ago,))
        c.execute("UPDATE detection_runs SET started_at=?", (ago,))
        c.commit()
    finally:
        s.close()
    el.Ledger.open(os.path.join(os.path.dirname(path), "ema_ledger.sqlite")).close()


@pytest.fixture(scope="module")
def split_world(tmp_path_factory):
    """The world as the run labeled it, the same store saved before the label (the column empty) and before the column."""
    old = os.environ.get("REMITWATCH_MODE")
    os.environ["REMITWATCH_MODE"] = "server"
    saved = er.CLAIM_HOST_SUFFIX
    er.CLAIM_HOST_SUFFIX = F.HOST_SUFFIX
    try:
        d = tmp_path_factory.mktemp("splitworld")
        path = str(d / "store.sqlite")
        build_split_world(path)
        out = {"labeled": path}
        for name, sql in (("unlabeled", "UPDATE findings SET service_family=NULL"),
                          ("no-column", "ALTER TABLE findings DROP COLUMN service_family")):
            dd = tmp_path_factory.mktemp("splitworld_" + name.replace("-", "_"))
            shutil.copy(path, str(dd / "store.sqlite"))
            shutil.copy(os.path.join(str(d), "ema_ledger.sqlite"), str(dd / "ema_ledger.sqlite"))
            c = sqlite3.connect(str(dd / "store.sqlite"))
            try:
                c.execute(sql)
                c.commit()
            finally:
                c.close()
            out[name] = str(dd / "store.sqlite")
        yield out
    finally:
        er.CLAIM_HOST_SUFFIX = saved
        if old is None:
            os.environ.pop("REMITWATCH_MODE", None)
        else:
            os.environ["REMITWATCH_MODE"] = old


def _open_site(world, tmp_path, monkeypatch, mode, saved):
    from tests.test_ema_pages import _site
    if saved == "no-column" and mode == "serverless":
        # the dashboard's copy a release before this one built (cloud.SERVING_BUILD 17): no column at all
        kept = detect.EXTRA_FINDING_COLS.pop("service_family")
        try:
            s = _site(world[saved], tmp_path, monkeypatch, mode)
        finally:
            detect.EXTRA_FINDING_COLS["service_family"] = kept
    else:
        s = _site(world[saved], tmp_path, monkeypatch, mode)
        if saved == "no-column":
            # a server adds the column, empty, when it starts (api.ensure_server_schema); taken away again to see a store
            # without it answer
            c = sqlite3.connect(s.db)
            try:
                c.execute("ALTER TABLE findings DROP COLUMN service_family")
                c.commit()
            finally:
                c.close()
    s.saved = saved
    monkeypatch.setattr(insights, "utc_today", lambda *a, **k: TODAY)     # Today's plan on the site's own day (api._day)
    return s


SITES = [(m, s) for s in ("labeled", "unlabeled", "no-column") for m in ("server", "serverless")]


@pytest.fixture(params=SITES, ids=["-".join(p) for p in SITES])
def site(request, split_world, tmp_path, monkeypatch):
    return _open_site(split_world, tmp_path, monkeypatch, *request.param)


@pytest.fixture(params=["server", "serverless"])
def labeled_site(request, split_world, tmp_path, monkeypatch):
    return _open_site(split_world, tmp_path, monkeypatch, request.param, "labeled")


def _gos():
    from remitwatch import api, api_ema
    return {"work now": dict(api_ema.TODO_GO), "the owner's line": dict(api.OWNER_GO),
            "work now, closes in 7 days": {"state": "todo", "status": "open,in_progress", "deadline": "week", "sort": "deadline"},
            "the owner's line, closes in 7 days": dict(api.OWNER_GO, deadline="week"),
            "the owner's line, closes in 30 days": dict(api.OWNER_GO, deadline="month"),
            "everything to do, window open": {"status": "open,in_progress", "deadline": "valid", "owner": "only"}}


def _families(site) -> dict:
    """Each item's family as the store holds it ('unlabeled' for none)."""
    c = sqlite3.connect(site.db)
    try:
        cols = {r[1] for r in c.execute("PRAGMA table_info(findings)")}
        expr = "COALESCE(service_family, 'unlabeled')" if "service_family" in cols else "'unlabeled'"
        return dict(c.execute(f"SELECT finding_id, {expr} FROM findings"))
    finally:
        c.close()


def test_each_figures_parts_add_up_to_it_to_the_cent_and_each_is_the_count_of_its_own_filter(site):
    from remitwatch import api, api_ema
    seen_delta = False
    for name, go in _gos().items():
        whole = api_ema.count(dict(go))
        parts = api_ema.split(dict(go))
        fams = [p["family"] for p in parts]
        assert fams == [f for f in api.SPLIT_ORDER if f in fams], (name, fams)
        assert all(p["n"] > 0 for p in parts), (name, parts)
        assert (sum(p["n"] for p in parts), sum(p["cents"] for p in parts)) == (whole["n"], whole["cents"]), (name, whole, parts)
        for p in parts:
            own = api_ema.count(dict(go, family=p["family"]))
            assert (own["n"], own["cents"]) == (p["n"], p["cents"]), (name, p)
            assert p["go"] == dict(go, family=p["family"]) and p["label"] == api.FAMILY_WORDS[p["family"]]
        for f in set(api.FAMILY_FILTERS) - set(fams):            # a family with no item there counts nothing
            assert api_ema.count(dict(go, family=f))["n"] == 0, (name, f)
        # several families at once: the sum of their parts
        if len(parts) > 1:
            two = api_ema.count(dict(go, family=",".join(fams[:2])))
            assert (two["n"], two["cents"]) == (parts[0]["n"] + parts[1]["n"], parts[0]["cents"] + parts[1]["cents"])
        c = sqlite3.connect(site.db)
        try:
            w, params = api_ema._where(c, dict(go))
        finally:
            c.close()
        plain = sum(r["shortfall_cents"] or 0 for r in api.rows(f"SELECT shortfall_cents FROM findings{w}", tuple(params)))
        seen_delta = seen_delta or plain != whole["cents"]
    assert seen_delta, "control: a routine-rate review counted by its claims in range moves a figure off its rows' sum"
    work = [p["family"] for p in api_ema.split(dict(api_ema.TODO_GO))]
    owner = [p["family"] for p in api_ema.split(dict(api.OWNER_GO))]
    if site.saved == "labeled":
        assert work == ["other", "radiation", "skin_substitute"] and owner == ["radiation", "skin_substitute"], (work, owner)
    else:
        assert work == owner == ["unlabeled"]        # never guessed: a part of its own until the next analysis


def worklist_params(go: dict) -> dict:
    """The Worklist's list for a goWork filter, as desk.js asks for it (deskTab's listUrl): the four claim pages and the
    owner's work, live items, the owner's work last; qs leaves out what is empty."""
    from remitwatch import api
    p = {"category": api.WORKLIST_CATEGORIES, "live": 1, "status": go.get("status"), "deadline": go.get("deadline"),
         "state": go.get("state"), "family": go.get("family"), "sort": go.get("sort") or "value", "limit": 2000, "offset": 0,
         "owner_last": 1, "owner": go.get("owner")}
    return {k: v for k, v in p.items() if v not in ("", None)}


def _csv(site, params) -> list[dict]:
    r = site.c.get("/api/findings.csv", params=params)
    assert r.status_code == 200, r.text
    return list(csv.DictReader(io.StringIO(r.text)))


def test_each_part_is_the_list_its_link_opens_its_count_line_export_tiles_and_counts(site):
    """A part's link opens the Worklist under its go: the list's count line, its export, the page's tiles and the counts
    by kind of work each say the part's own figure, and the parts' lists split the whole list with nothing left out."""
    from remitwatch import api, api_ema
    words = {"skin_substitute": "Skin substitute", "radiation": "Radiation", "other": "Other", "unlabeled": "Not labeled yet"}
    fam = _families(site)
    for go in (dict(api_ema.TODO_GO), dict(api.OWNER_GO)):
        owner = go.get("owner") == "only"
        whole = site.c.get("/api/findings", params=worklist_params(go)).json()
        listed = []
        for p in api_ema.split(dict(go)):
            pg, f = p["go"], p["family"]
            res = site.c.get("/api/findings", params=worklist_params(pg))
            assert res.status_code == 200, res.text
            res = res.json()
            line = res["owner_work"] if owner else res["work"]
            assert (line["n"], line["cents"]) == (p["n"], p["cents"]), (pg, line, p)
            assert res["total"] == len(res["items"]) and {fam[r["finding_id"]] for r in res["items"]} == {f}, (pg, res["items"])
            listed += [r["finding_id"] for r in res["items"]]
            rows = _csv(site, dict({k: v for k, v in worklist_params(pg).items() if k not in ("sort", "limit", "offset", "owner_last")},
                                   view="worklist"))
            assert len(rows) == res["total"] and {r["Service"] for r in rows} == {words[f]}, (pg, rows)
            tiles = site.c.get("/api/desk", params={"category": api.WORKLIST_CATEGORIES, "tileset": "state", "family": f}).json()["tiles"]
            t = tiles["owner"] if owner else tiles["todo"]
            assert (t["n"], t["cents"]) == (p["n"], p["cents"]), (pg, t, p)
            counts = site.c.get("/api/worklist/counts", params=dict({"category": api.WORKLIST_CATEGORIES, "live": 1, "status": "all",
                                                                     "state": pg["state"], "family": f}, **({"owner": "only"} if owner else {})))
            assert counts.status_code == 200, counts.text
            assert (counts.json()["n"], counts.json()["cents"]) == (p["n"], p["cents"]), (pg, counts.json(), p)
        assert sorted(listed) == sorted(r["finding_id"] for r in whole["items"]) and len(set(listed)) == len(listed)


def test_todays_work_now_and_the_owners_line_carry_their_parts_and_the_brief_says_the_same(site):
    from remitwatch import api, api_ema
    td = site.c.get("/api/ema/today")
    assert td.status_code == 200, td.text
    td = td.json()
    b = site.c.get("/api/brief")
    assert b.status_code == 200, b.text
    b = b.json()
    todo, own = td["states"]["todo"], td["owner"]
    for fig in (todo, own, b["owner_work"]):
        assert fig["parts"] and (sum(p["n"] for p in fig["parts"]), sum(p["cents"] for p in fig["parts"])) == (fig["n"], fig["cents"])
    assert [p["go"] for p in todo["parts"]] == [dict(api_ema.TODO_GO, family=p["family"]) for p in todo["parts"]]
    assert [p["go"] for p in own["parts"]] == [dict(api.OWNER_GO, family=p["family"]) for p in own["parts"]]
    assert own["parts"] == b["owner_work"]["parts"] and (own["n"], own["cents"]) == (b["owner_work"]["n"], b["owner_work"]["cents"])


ENDPOINTS = [("/api/findings", {"status": "all"}), ("/api/findings.csv", {"status": "all"}),
             ("/api/findings.csv", {"status": "all", "view": "worklist"}), ("/api/worklist/counts", {"status": "all"}),
             ("/api/desk", {"category": "denial"}), ("/api/appeals/appealable", {})]


@pytest.mark.parametrize("bad", ["bogus", "radiation,bogus", "Radiation", "skin substitute"])
def test_an_unknown_family_is_refused_on_every_endpoint_that_takes_one(labeled_site, bad):
    from fastapi import HTTPException

    from remitwatch import api_ema
    for path, params in ENDPOINTS:
        r = labeled_site.c.get(path, params=dict(params, family=bad))
        assert r.status_code == 400, (path, r.status_code, r.text[:200])
        assert bad not in r.text, (path, r.text)             # a value a person typed is never said back
    with pytest.raises(HTTPException) as e:
        api_ema.count(dict(api_ema.TODO_GO, family=bad))
    assert e.value.status_code == 400


def test_an_empty_family_filters_nothing(labeled_site):
    base = labeled_site.c.get("/api/findings", params={"status": "all", "limit": 2000}).json()
    for empty in ("", ",", " , "):
        got = labeled_site.c.get("/api/findings", params={"status": "all", "limit": 2000, "family": empty})
        assert got.status_code == 200, got.text
        assert (got.json()["total"], got.json()["shortfall_cents"]) == (base["total"], base["shortfall_cents"])


def test_appeal_everything_appealable_under_a_service_sends_that_service_only(labeled_site, monkeypatch):
    """The bulk list under the Worklist's Service filter: only that service's items, and what it leaves out only theirs;
    the services together are the whole list."""
    from remitwatch import api
    monkeypatch.setenv("REMITWATCH_BULK_APPEAL", "1")
    fam = _families(labeled_site)

    def ids(a):
        return {i["finding_id"] for i in a["items"]} | {i["finding_id"] for i in a["left_out"]["items"]}
    whole = labeled_site.c.get("/api/appeals/appealable").json()
    every = ids(whole)
    assert len({fam[i] for i in every}) >= 2, every
    assert whole["items"], "control: the bulk list holds items a letter settles"
    got: set = set()
    for f in api.FAMILY_FILTERS:
        a = labeled_site.c.get("/api/appeals/appealable", params={"family": f})
        assert a.status_code == 200, a.text
        mine = ids(a.json())
        assert all(fam[i] == f for i in mine), (f, {i: fam[i] for i in mine})
        assert not (mine & got)
        got |= mine
    assert got == every


def test_both_exports_have_a_service_column(site):
    from remitwatch import api
    words = {"skin_substitute": "Skin substitute", "radiation": "Radiation", "other": "Other"}
    for view in ("raw", "worklist"):
        rows = _csv(site, {"status": "all", "category": api.WORKLIST_CATEGORIES, "live": 1, "view": view})
        assert rows and "Service" in rows[0] and "service_family" not in rows[0], (view, list(rows[0]))
        if site.saved == "labeled":
            assert {r["Service"] for r in rows} == set(words.values()), view
            if view == "raw":
                by = {r["procedure_code"]: r["Service"] for r in rows if r["line_key"]}
                assert {c: by[c] for c in ("77336", "Q4186", "C9250") if c in by} == {"77336": "Radiation", "Q4186": "Skin substitute",
                                                                                     "C9250": "Other"}, by
        else:
            assert {r["Service"] for r in rows} == {"Not labeled yet"}, view


def test_the_lists_carry_each_items_family_as_stored_never_guessed(site):
    rows = site.c.get("/api/findings", params={"status": "all", "limit": 2000, "live": 1}).json()["items"]
    fam = _families(site)
    assert rows
    for r in rows:
        assert r["service_family"] == (None if fam[r["finding_id"]] == "unlabeled" else fam[r["finding_id"]]), r["finding_id"]


def test_the_api_and_the_pages_use_one_set_of_words():
    from remitwatch import api
    assert api.FAMILY_FILTERS == codes.SERVICE_FAMILIES + ("unlabeled",)
    assert api.SPLIT_ORDER == ("other", "radiation", "skin_substitute", "unlabeled")
    assert api.FAMILY_WORDS == {"other": "Without skin substitutes and radiation", "radiation": "Radiation",
                                "skin_substitute": "Skin substitutes", "unlabeled": "Not labeled yet"}
    today = open(os.path.join(STATIC, "today.js"), encoding="utf-8").read()
    m = re.search(r"const SERVICE_WORDS = \{([^}]*)\};", today)
    assert m, "today.js names the parts in its own words"
    assert dict(re.findall(r"(\w+):\s*'([^']*)'", m.group(1))) == api.FAMILY_WORDS
    assert "—" not in m.group(0)


def test_the_dashboards_copy_is_built_again_for_the_label():
    from remitwatch import cloud
    assert int(cloud.SERVING_BUILD) >= 18           # 18 made the copy again for the label; a later build keeps it
    assert detect.EXTRA_FINDING_COLS["service_family"] == "TEXT"


# --------------------------------------------------------------------------------------------------- F. the pages
def test_the_worklist_carries_the_service_filter_on_every_call():
    """desk.js: the Service select in the Filters fold, its chip, and the filter on the list, its counts, the page's
    tiles, the export (the list's scope) and Appeal everything appealable."""
    desk = open(os.path.join(STATIC, "desk.js"), encoding="utf-8").read()
    assert re.search(r"const DESK_DEFAULTS = \{[^}]*family:''", desk)
    scope = re.search(r"const scope = \{([^}]*)\};", desk).group(1)
    assert "family:f.family" in scope.replace(" ", "")
    assert re.search(r"api\('/api/desk\?'\+qs\(\{[^}]*family:f\.family", desk)
    assert "exportCsv(Object.assign({}, scope," in desk                     # (the export is the list's scope)
    assert re.search(r"appealEverything\(\{payer: f\.payer \|\| '', family: f\.family \|\| ''", desk)
    assert "sel('family','Service'," in desk and "chip('family'," in desk


SPLIT_PAGE_JS = r"""
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /function qs\(o\)\{[^\n]*\n/,
  /const SIGNAL_HELP = \{[\s\S]*?\n\};/].map(re => grab(html, re)).join('\n') + '\n';
const unesc = s => String(s).replace(/&(amp|lt|gt|quot|#39);/g, (m, k) => ({ amp: '&', lt: '<', gt: '>', quot: '"', '#39': "'" }[k]));
const camel = k => k.replace(/-([a-z])/g, (m, c) => c.toUpperCase());
class El {
  constructor(tag, o = {}, parent = null) { Object.assign(this, { tag, id: o.id || '', cls: o.cls || [], dataset: o.data || {}, parent, kids: [], _html: '' }); if (parent) parent.kids.push(this); }
  set innerHTML(h) {
    this._html = String(h); this.kids = [];
    for (const m of this._html.matchAll(/<([a-zA-Z][\w-]*)((?:\s+[\w-]+(?:="[^"]*")?)*)\s*\/?>/g)) {
      const a = m[2], attr = n => { const x = a.match(new RegExp('\\s' + n + '="([^"]*)"')); return x ? unesc(x[1]) : undefined; };
      const data = {}; for (const d of a.matchAll(/\sdata-([\w-]+)(?:="([^"]*)")?/g)) data[camel(d[1])] = d[2] === undefined ? '' : unesc(d[2]);
      new El(m[1].toLowerCase(), { id: attr('id') || '', cls: (attr('class') || '').split(/\s+/).filter(Boolean), data }, this);
    }
  }
  get innerHTML() { return this._html; }
  matches(sel) {
    const tag = (sel.match(/^[a-z]+/) || [''])[0], id = (sel.match(/#([\w-]+)/) || [])[1], cls = [...sel.matchAll(/\.([\w-]+)/g)].map(m => m[1]);
    const data = [...sel.matchAll(/\[data-([\w-]+)(?:="([^"]*)")?\]/g)];
    return (!tag || tag === this.tag) && (!id || id === this.id) && cls.every(c => this.cls.includes(c))
      && data.every(([, k, val]) => camel(k) in this.dataset && (val === undefined || this.dataset[camel(k)] === val));
  }
  all() { return this.kids.flatMap(k => [k, ...k.all()]); }
  querySelectorAll(sel) { return this.all().filter(e => e.matches(sel)); }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  closest(sel) { for (let e = this; e; e = e.parent) if (e.matches(sel)) return e; return null; }
}
const make = h => { const e = new El('div'); e.innerHTML = h; return e; };
const called = [], went = [];
const ctx = { console, Promise, setTimeout: fn => fn(), state: { filt: {}, page: {}, lim: {}, meta: {} }, location: { hash: '' },
  render: async () => {}, RWShell: { say() {}, ask: async () => false }, CSS: { escape: s => s }, navigator: { clipboard: { writeText() {} } },
  api: async p => { called.push(p); throw new Error('no server here'); } };
vm.createContext(ctx);
for (const src of [helpers, read('features.js'), read('today.js'), read('desk.js'), read('faxes.js')]) vm.runInContext(src, ctx);
ctx.goWork = f => { went.push(f); };
const said = [];
ctx.faxModal = () => ({ querySelector: () => ({ set textContent(t) { said.push(t); } }) });
const links = (h, attr) => [...h.matchAll(new RegExp('<a href="#" data-' + attr + '="([^"]*)" title="([^"]*)">([^<]*)</a>', 'g'))]
  .map(m => ({ family: unesc(m[1]), title: unesc(m[2]), text: unesc(m[3]) }));
const TODO = { state: 'todo', status: 'all', deadline: '' };
const part = (family, n, cents, label) => ({ family, label: label || family, n, cents, go: Object.assign({}, TODO, { family }) });
const td = (parts, whole) => { whole = whole || { n: parts.reduce((s, p) => s + p.n, 0), cents: parts.reduce((s, p) => s + p.cents, 0) };
  return { ready: true, basis: {}, states: { todo: Object.assign({ go: TODO, parts, due7: { n: 0, cents: 0 } }, whole), followup_due: { n: 0, cents: 0 } } }; };
const out = {};
const show = c => vm.runInContext('money(' + Number(c) + ')', ctx);      // the page's own figure (a const, not on ctx)
const strip = (name, parts, whole) => { const t = td(parts, whole), h = ctx.tdStripHtml(t, { done: {}, score_week: null });
  out[name] = { whole: show(t.states.todo.cents), parts: links(h, 'td-part'), raw: h }; return { t, h }; };
strip('spec', [part('other', 1875, 18220149), part('radiation', 330, 3384351), part('skin_substitute', 3, 1399800)]);
strip('halves', [part('other', 1, 150), part('radiation', 1, 150), part('skin_substitute', 1, 150)]);
strip('negative', [part('other', 1, -150), part('radiation', 1, 50)]);
strip('not labeled yet alone', [part('unlabeled', 5, 12345)]);
strip('one part', [part('other', 5, 12345)]);
strip('radiation alone', [part('radiation', 4, 12345)]);
strip('skin alone', [part('skin_substitute', 1, 50049)]);
strip('does not add up', [part('other', 2, 200), part('radiation', 1, 100)], { n: 4, cents: 300 });
strip('escaped', [part('radiation', 1, 100, '<img src=x>'), part('<b>x</b>', 1, 100, '<i>y</i>')]);
// a click on a part opens its own list (goWork with the part's filter)
const { t, h } = strip('click', [part('other', 2, 200), part('radiation', 1, 100)]);
const el = make(h); ctx.tdBindCounts(el, t);
el.querySelector('[data-td-part="radiation"]').onclick({ preventDefault() {} });
out.click_went = went.slice();
// the owner's line: its parts that are not zero, each a link to its list
const OWNER = { state: 'work_now,waiting', status: 'all', deadline: '', owner: 'only', sort: 'value' };
const opart = (family, n, cents) => ({ family, label: family, n, cents, go: Object.assign({}, OWNER, { family }) });
const b = { owner_work: { n: 3, cents: 30101, label: 'Contract questions for the owner', go: OWNER,
  parts: [opart('radiation', 1, 10050), opart('skin_substitute', 2, 20051)] } };
const oh = ctx.tdOwnerHtml(b);
out.owner = { whole: show(30101), parts: links(oh, 'owner-part'), raw: oh };
went.length = 0;
const ov = make(oh); ctx.tdBindOwner(ov, b);
ov.querySelector('[data-owner-part="skin_substitute"]').onclick({ preventDefault() {} });
ov.querySelector('[data-owner-go]').onclick({ preventDefault() {} });
out.owner_went = went.slice();
out.owner_alone = links(ctx.tdOwnerHtml({ owner_work: Object.assign({}, b.owner_work, { n: 1, cents: 10050, parts: [opart('radiation', 1, 10050)] }) }), 'owner-part');
out.owner_rest_alone = links(ctx.tdOwnerHtml({ owner_work: Object.assign({}, b.owner_work, { n: 1, cents: 10050, parts: [opart('other', 1, 10050)] }) }), 'owner-part');
// Appeal everything appealable asks for the list under the Worklist's Service filter
(async () => {
  for (const opts of [{ payer: 'Test Payer One', family: 'radiation' }, { payer: 'Test Payer One' }, {}, { family: 'skin_substitute' }]) await ctx.appealEverything(opts);
  out.appealable = called.slice();
  out.said = said.slice();
  console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack || e); process.exit(1); });
"""


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    d = tmp_path_factory.mktemp("splitpage")
    script = d / "split_page.js"
    script.write_text(SPLIT_PAGE_JS, encoding="utf-8")
    res = subprocess.run(["node", str(script), STATIC], capture_output=True, text=True, timeout=120)
    assert res.returncode == 0, res.stderr[-3000:]
    return json.loads(res.stdout)


def _dollars(text: str) -> int:
    m = re.search(r"(-?)\$([\d,]+) \(", text)
    assert m, text
    return int(m.group(2).replace(",", "")) * (-1 if m.group(1) else 1)


def _whole(s: str) -> int:
    """A figure as money() shows it ("$230,043", "-$1") in whole dollars."""
    return int(s.lstrip("-").lstrip("$").replace(",", "")) * (-1 if s.startswith("-") else 1)


def test_todays_line_under_work_now_adds_up_to_the_whole_shown(page):
    spec = page["spec"]
    assert [(p["family"], p["text"]) for p in spec["parts"]] == [
        ("other", "Without skin substitutes and radiation $182,201 (1,875)"), ("radiation", "Radiation $33,844 (330)"),
        ("skin_substitute", "Skin substitutes $13,998 (3)")], spec["parts"]
    assert sum(_dollars(p["text"]) for p in spec["parts"]) == _whole(spec["whole"]) == 230043
    assert [p["title"] for p in spec["parts"]] == ["$182,201.49", "$33,843.51", "$13,998.00"]          # exact cents on hover
    assert " · " in spec["raw"] and "—" not in spec["raw"]
    # three parts of $1.50 each: the whole shows $5 (not $6, nor three $2): the dollars go by the largest remainder
    halves = page["halves"]
    assert [_dollars(p["text"]) for p in halves["parts"]] == [2, 2, 1] and halves["whole"] == "$5"
    neg = page["negative"]
    assert sum(_dollars(p["text"]) for p in neg["parts"]) == -1 and neg["whole"] == "-$1", neg


def test_todays_line_shows_a_part_alone_that_names_a_service_and_nothing_for_the_rest_alone_or_parts_that_do_not_add_up(page):
    alone = page["not labeled yet alone"]["parts"]
    assert [(p["family"], p["text"]) for p in alone] == [("unlabeled", "Not labeled yet $123 (5)")]
    assert "next analysis" in alone[0]["title"]
    # a Work now made of one service says which one (the review's finding of 7 Dec 2026); the rest alone is the figure again
    assert [(p["family"], p["text"]) for p in page["radiation alone"]["parts"]] == [("radiation", "Radiation $123 (4)")]
    assert [(p["family"], p["text"]) for p in page["skin alone"]["parts"]] == [("skin_substitute", "Skin substitutes $500 (1)")]
    assert page["one part"]["parts"] == [] and "td-split" not in page["one part"]["raw"]
    assert page["does not add up"]["parts"] == [] and "td-split" not in page["does not add up"]["raw"]


def test_todays_line_escapes_every_value_and_uses_its_own_words(page):
    esc = page["escaped"]
    assert "<img" not in esc["raw"] and "<b>x" not in esc["raw"] and "<i>y" not in esc["raw"], esc["raw"]
    assert [(p["family"], p["text"]) for p in esc["parts"]] == [("radiation", "Radiation $1 (1)"), ("<b>x</b>", "<i>y</i> $1 (1)")]


def test_a_part_opens_its_own_list(page):
    assert page["click_went"] == [{"state": "todo", "status": "all", "deadline": "", "family": "radiation"}]


def test_the_owners_line_shows_its_parts_each_a_link_to_its_list(page):
    own = page["owner"]
    assert [(p["family"], p["text"]) for p in own["parts"]] == [("radiation", "Radiation $100 (1)"), ("skin_substitute", "Skin substitutes $201 (2)")]
    assert sum(_dollars(p["text"]) for p in own["parts"]) == _whole(own["whole"]) == 301
    assert [p["title"] for p in own["parts"]] == ["$100.50", "$200.51"]
    assert page["owner_went"] == [dict(state="work_now,waiting", status="all", deadline="", owner="only", sort="value", family="skin_substitute"),
                                  dict(state="work_now,waiting", status="all", deadline="", owner="only", sort="value")]
    # a part alone is shown when it names a service the line does not; the rest alone is the line's own figure again
    assert [(p["family"], p["text"]) for p in page["owner_alone"]] == [("radiation", "Radiation $101 (1)")]
    assert page["owner_rest_alone"] == []


def test_appeal_everything_appealable_asks_under_the_service_filter(page):
    assert page["appealable"] == ["/api/appeals/appealable?payer=Test%20Payer%20One&family=radiation",
                                  "/api/appeals/appealable?payer=Test%20Payer%20One", "/api/appeals/appealable",
                                  "/api/appeals/appealable?family=skin_substitute"]
    assert all(s.startswith("Could not count them") for s in page["said"]), page["said"]
