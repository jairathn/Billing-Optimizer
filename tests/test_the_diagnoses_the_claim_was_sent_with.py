"""
The diagnoses a claim was sent with (837P: HI of the claim, SV1-07 of each line).

Every claim file carries them, and the reader kept only the pointers: a visit refused as part of a surgery said "no diagnosis on file,
read the note" unless EMA's weekly export, which reaches a few months back, held the charge (30 Dec 2026: 167 rows of the billers' list,
of which the claims' own diagnoses show 61 to be the surgery's own visit, with nothing to send).

- The reader keeps the claim's list in its order; a line's own are the ones it points at, the first of them what it was billed for first.
  A claim read before has none on file: unknown, never absent, and its file is read again once.
- The newest send of a bill that is no void speaks for the charge; EMA's own export, where it holds the charge, speaks first.
- The surgery rule, the steps that name a diagnosis, the weekly check, the page's evidence, Ask and the dashboard's copy all read them.

Every claim, member number, name, amount and date here is invented; the rules run on the server's store file and on the compact
in-memory store.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import answer_steps, cloud, routes, states, surgery_package, x12_837  # noqa: E402
from remitwatch.detect import Detector  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests.review3.r3helpers import NPI  # noqa: E402
from tests.test_837_sends import clm837, send  # noqa: E402
from tests.test_837_v5 import billing, clm, file837, subscriber  # noqa: E402
from tests.test_expected_amounts import KINDS, _with_clinician  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.test_followup import CLAIM, DAY, HUMANA, MEMBER, OTHER, PLANS, PRICE, TODAY, WHO, answer, item, line, run, world  # noqa: E402
from tests.test_scoreboard_year import store  # noqa: E402,F401  (store: the file store and the compact image)
from tests.test_step_by_answer import HOSTS, MED, dd, refused, told, words  # noqa: E402
from tests.test_story import _env, ledger  # noqa: E402,F401  (fixtures, as the suite imports them)
from tests.test_surgery_package import KERATOSIS, LIP, MONTH_AGO, NOSE, RASH, SUN, WART, asks, billed, biopsied, done, missed, stays  # noqa: E402

A, B = "CB0000D01C017", "CB0000D02C017"


# ================================================================================================================ the reader
def told_hi(claim: str, *hi: str) -> str:
    """The claim with these HI segments where the guide puts them: after its CLM, before its clinician and its lines."""
    at = claim.index("~", claim.index("CLM*")) + 1
    return claim[:at] + "".join(h + "~" for h in hi) + claim[at:]


def lines(claim: str, *points: str) -> str:
    """The claim with one line for each pointer given ('1:3', '' for none), in place of its one line."""
    head = claim[:claim.index("LX*1~")]
    return head + "".join(f"LX*{n}~SV1*HC:{code}*90*UN*1***{p}~DTP*472*D8*20260915~"
                          for n, (code, p) in enumerate(zip(("99213", "17000", "11102", "17110"), points), 1))


def read(*claims: str) -> dict:
    return x12_837.parse_837_bytes(file837(billing() + subscriber(2) + "".join(claims)))


def test_the_claims_diagnoses_are_kept_in_their_order():
    got = {c["patient_control_number"]: c["diagnoses"] for c in read(
        told_hi(clm(A), "HI*ABK:C44311*ABF:L570*ABF:Z85828"), told_hi(clm(B), "HI*ABK:l409"), clm("CB0000D03C017"),
        told_hi(clm("CB0000D04C017"), "HI*ABK:C44311*ABF:L570", "HI*ABF:Z85828"), told_hi(clm("CB0000D05C017"), "HI*ABK:"))["claims"]}
    assert got == {A: "C44311,L570,Z85828", B: "L409", "CB0000D03C017": None, "CB0000D04C017": "C44311,L570,Z85828", "CB0000D05C017": None}


def test_only_the_diagnoses_are_read_of_what_the_segment_can_carry():
    """HI also gives the procedure an anesthesia is for (BP, BO) and condition codes (BG); a claim can write a code with its dot, and leave a
    place empty: the places after it keep their numbers."""
    c = told_hi(clm(A), "HI*ABK:C44.311*ABF:*ABF:L570", "HI*BP:11102", "HI*BG:AA")
    got = read(lines(c, "3:1", "2", "4"))
    assert got["claims"][0]["diagnoses"] == "C44311,,L570"
    points = [x12_837.line_diagnoses(got["claims"][0]["diagnoses"], ln["diagnosis_pointers"]) for ln in got["lines"]]
    assert points == [["L570", "C44311"], [], []]


def test_a_line_has_the_diagnoses_it_points_at_in_its_own_order():
    assert x12_837.line_diagnoses("C44311,L570,Z85828", "3,1") == ["Z85828", "C44311"]
    assert x12_837.line_diagnoses("C44311,L570", "2,2,0,9,x, 1") == ["L570", "C44311"]
    assert x12_837.line_diagnoses("C44311,L570", "0,1") == ["C44311"]           # (there is no place 0)
    assert x12_837.line_diagnoses("C44311,L570", None) == x12_837.line_diagnoses("C44311", "") == x12_837.line_diagnoses(None, "1") == []


def test_another_payers_loop_and_the_next_claim_never_share_a_diagnosis():
    got = {c["patient_control_number"]: c["diagnoses"] for c in read(
        told_hi(clm(A, other=True), "HI*ABK:C44311"), clm(B, other=True), told_hi(clm("CB0000D03C017"), "HI*ABK:L409"))["claims"]}
    assert got == {A: "C44311", B: None, "CB0000D03C017": "L409"}


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_a_store_made_before_gains_the_column_and_reads_its_files_again_once(tmp_path, kind):
    s = Store(str(tmp_path / "s.sqlite")) if kind == "file" else Store(":memory:", compact=True)
    try:
        data = file837(billing() + subscriber(2) + told_hi(clm(A), "HI*ABK:C44311*ABF:L570") + clm(B))
        path = tmp_path / "claims.837"
        path.write_bytes(data)
        assert x12_837.ingest_837_file(s, str(path))["claims"] == 2
        rows = lambda: dict(s.conn.execute("SELECT patient_control_number, diagnoses FROM claims_837"))      # noqa: E731
        assert rows() == {A: "C44311,L570", B: None} and not x12_837.files_to_reread(s.conn)
        s.conn.execute("ALTER TABLE claims_837 DROP COLUMN diagnoses")          # as the reader of version 7 left the store
        s.conn.execute("UPDATE claims_837 SET read_version = 7")
        s.conn.commit()
        x12_837.ensure_schema(s.conn)
        assert rows() == {A: None, B: None} and len(x12_837.files_to_reread(s.conn)) == 1
        assert x12_837.reread_837_bytes(s.conn, data)["updated"] == 2
        assert rows() == {A: "C44311,L570", B: None} and not x12_837.files_to_reread(s.conn)
    finally:
        s.close()


def test_the_version_that_reads_them():
    """A claim read before it has none on file, which says nothing of what it was sent with."""
    assert x12_837.READ_VERSION >= x12_837.DIAGNOSES_SINCE == 8


# ========================================================================================================= whose word it is
def sends(w, tmp_path, claim: str, listed: str, *rows: tuple, on: str = "20260404", freq: str = "1", plan: str = "humana", dos: str = DAY) -> None:
    """The practice's claim as sent `on`, with the diagnoses `listed` ('C44.311, L57.0'; '' for none); each row a charge: (code, modifiers,
    the places of the list its line points at, '1:2')."""
    built = clm837(claim, [(code, f"{PRICE[code] * 2:.2f}", dos, mods) for code, mods, _p in rows], payer=PLANS[plan][2], member=MEMBER,
                   who=WHO, freq=freq)
    for _code, _mods, places in rows:
        built = built.replace("***1~DTP", f"***{places}~ DTP", 1)
    dx = surgery_package.codes_in(listed)
    if dx:
        built = told_hi(built, "HI*" + "*".join(("ABF:" if n else "ABK:") + c for n, c in enumerate(dx)))
    send(w.store, tmp_path, [_with_clinician(built.replace("~ DTP", "~DTP"), NPI)], on)


def of(w, code: str, claim: str = CLAIM) -> list[str] | None:
    bill = claim[:9]
    return x12_837.sent_diagnoses(w.store.conn, [bill, ""]).get((bill, f"{DAY[:4]}-{DAY[4:6]}-{DAY[6:]}", code))


@pytest.mark.parametrize("kind", KINDS)
def test_the_newest_claim_that_is_no_void_says_what_a_charge_was_billed_for(tmp_path, kind):
    w = world(tmp_path, kind, "humana", "99213", "17110")
    sends(w, tmp_path, CLAIM, f"{WART}, {RASH}", ("99213", "25", "2:1"), ("17110", "", "1"))
    assert (of(w, "99213"), of(w, "17110"), of(w, "17000")) == (["L309", "B079"], ["B079"], None)
    sends(w, tmp_path, CLAIM, WART, ("99213", "25", "1"), on="20260420", freq="7")          # corrected: the visit alone, for the wart alone
    assert (of(w, "99213"), of(w, "17110")) == (["B079"], ["B079"])
    sends(w, tmp_path, CLAIM, RASH, ("99213", "25", "1"), on="20260425", freq="8")          # a void says nothing of the visit
    assert of(w, "99213") == ["B079"]
    sends(w, tmp_path, CLAIM, "", ("99213", "25", "1"), on="20260428", freq="7")            # nor does a claim with none on file
    assert of(w, "99213") == ["B079"]
    sends(w, tmp_path, CLAIM, f"{RASH}, {WART}", ("99213", "25", "4"), on="20260429", freq="7")     # nor one whose line points at none of them
    assert of(w, "99213") == ["B079"]
    sends(w, tmp_path, "CB0000961C024", f"{WART}, {RASH}", ("99213", "25", "2"), on="20260502")     # the visit's next claim, to a second payer
    assert of(w, "99213") == ["L309"]
    w.store.conn.execute("UPDATE claims_837 SET diagnoses = NULL")          # read before the reader kept them
    assert of(w, "99213") is None
    w.store.close()


def test_two_lines_of_one_code_on_a_claim_are_one_charge_for_both(tmp_path):
    w = world(tmp_path, "file", "humana", "17000")
    sends(w, tmp_path, CLAIM, f"{NOSE}, {LIP}, {WART}", ("17000", "", "3:1"), ("17000", "59", "1:2"))
    assert of(w, "17000") == ["B079", "C44311", "C4402"]
    w.store.close()


def test_a_claim_number_that_begins_with_another_is_another_claim(tmp_path):
    """Claim numbers that are not EMA's have no fixed length: '7001' and '70015' are two patients' claims."""
    w = world(tmp_path, "file", "humana", "17000")
    sends(w, tmp_path, "70015", NOSE, ("17000", "", "1"))
    assert x12_837.sent_diagnoses(w.store.conn, ["7001"]) == {}
    assert list(x12_837.sent_diagnoses(w.store.conn, ["7001", "70015"]).values()) == [["C44311"]]
    w.store.close()


def test_a_store_with_no_claim_files_has_none():
    c = sqlite3.connect(":memory:")
    assert x12_837.sent_diagnoses(c, ["CB0000961"]) == {}
    c.executescript(x12_837.DDL)            # the tables as the first release made them
    assert x12_837.sent_diagnoses(c, ["CB0000961"]) == {}


# ================================================================================================= a visit refused as part of a surgery
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("dx, places, own", [(NOSE, "1", True), (f"{NOSE}, {LIP}", "1", True), (f"{NOSE}, {LIP}", "1:2", False)],
                         ids=["the cancer alone", "the lip is another line's", "and the lip"])
def test_the_claim_as_sent_says_whether_a_planned_surgerys_visit_names_another_problem(tmp_path, kind, dx, places, own):
    """No export of EMA's holds the visit. A biopsy came before the flap; the claim says what the visit was for."""
    w = world(tmp_path, kind, "humana", "99204", "14040", "17000")
    biopsied(w, "humana", MONTH_AGO)
    sends(w, tmp_path, CLAIM, dx, ("99204", "57", places), ("14040", "", "1"), *([("17000", "59", "2")] if "," in dx else []))
    w.remit([answer("humana", CLAIM, line("99204", "57", "CO*97", "N19"), line("14040"))], "20260421", **HUMANA)
    run(w)
    if own:
        r = asks(w, "99204", 16000, NOSE, "that the surgery was decided at this visit",
                 "the same clinician's biopsy of Mar 2, 2026 (11102) came 30 days before", letter="Modifier 57 identifies")
        assert json.loads(r["evidence"])[surgery_package.KEY]["sent"] is True, r["evidence"]
    else:
        stays(w, "99204", 16000, LIP, "send a corrected claim with modifier 25 on 99204, in place of 57", "14040")
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("dx, places, own", [(WART, "1", True), (f"{WART}, {RASH}", "1:2", False)], ids=["the wart alone", "and a rash"])
def test_beside_a_small_procedure_too(tmp_path, kind, dx, places, own):
    """Billed with 57, the decision for surgery: for the procedure's own problem alone that decision is in the procedure's payment."""
    w = world(tmp_path, kind, "humana", "99213", "17110")
    sends(w, tmp_path, CLAIM, dx, ("99213", "57", places), ("17110", "", "1"))
    w.remit([answer("humana", CLAIM, line("99213", "57", "CO*97", "N19"), line("17110"))], "20260421", **HUMANA)
    run(w)
    if own:
        r = done(w, "99213", f"names only what the 17110 of that day treated ({WART})")
        rows = [x for x in states.state_of(w.store.conn, r, today=TODAY)["evidence"] if x["kind"] == "diagnosis"]
        assert [(x["source"], x["text"]) for x in rows] == [("837", f"Diagnoses the claim was sent with for 99213: {WART}")]
    else:
        stays(w, "99213", 9000, RASH, "17110")
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_beside_a_small_procedure_with_25_the_note_decides(tmp_path, kind):
    """25 says the visit was more than the decision for the wart: the claim as sent names only the wart, and only the note can tell."""
    w = world(tmp_path, kind, "humana", "99213", "17110")
    sends(w, tmp_path, CLAIM, WART, ("99213", "25", "1"), ("17110", "", "1"))
    w.remit([answer("humana", CLAIM, line("99213", "25", "CO*97", "N19"), line("17110"))], "20260421", **HUMANA)
    run(w)
    asks(w, "99213", 9000, WART, "more than the decision to do the 17110")
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("marks", ["25", "57"])
def test_a_visit_for_what_the_small_procedure_names_second_is_left_to_the_note(tmp_path, kind, marks):
    """The order of the claim's pointers is the order the charge was billed in: the keratosis first, the sun damage second."""
    w = world(tmp_path, kind, "humana", "99213", "17000")
    sends(w, tmp_path, CLAIM, f"{SUN}, {KERATOSIS}", ("99213", marks, "1"), ("17000", "", "2:1"))
    w.remit([answer("humana", CLAIM, line("99213", marks, "CO*97", "N19"), line("17000"))], "20260421", **HUMANA)
    run(w)
    r = item(w, "99213")
    assert (r["work_state"], json.loads(r["evidence"])[surgery_package.KEY].get("unknown")) == ("work_now", "second"), r["state_rule"]
    missed(w, r)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("export, sent, own", [(WART, f"{WART}, {RASH}", True), (f"{WART}, {RASH}", WART, False)])
def test_emas_own_export_speaks_first_where_it_holds_the_charge(tmp_path, kind, export, sent, own):
    """EMA holds the charge as it stands now: a diagnosis taken off, or put on, after the claim went out."""
    w = world(tmp_path, kind, "humana", "99213", "17110")
    sends(w, tmp_path, CLAIM, sent, ("99213", "57", "1:2" if "," in sent else "1"), ("17110", "", "1"))
    w.remit([answer("humana", CLAIM, line("99213", "57", "CO*97", "N19"), line("17110"))], "20260421", **HUMANA)
    billed(w, (CLAIM, "99213", DAY, export), (CLAIM, "17110", DAY, WART))
    run(w)
    if own:
        r = done(w, "99213", WART)
        assert "Diagnoses EMA billed on 99213" in str(states.state_of(w.store.conn, r, today=TODAY)["evidence"])
    else:
        stays(w, "99213", 9000, RASH, "17110")
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_surgery_on_another_claim_brings_its_own_diagnoses(tmp_path, kind):
    """The flap of the week before is on another bill, sent with the cancer it treated: the visit in its follow-up period names only that."""
    w = world(tmp_path, kind, "humana", "99213", "14040")
    sends(w, tmp_path, OTHER, NOSE, ("14040", "", "1"), on="20260328", dos="20260325")
    w.remit([answer("humana", OTHER, line("14040", dos="20260325"), dos="20260325")], "20260410", **HUMANA)
    sends(w, tmp_path, CLAIM, NOSE, ("99213", "24", "1"))
    w.remit([answer("humana", CLAIM, line("99213", "24", "CO*97", "M144"))], "20260421", **HUMANA)
    run(w)
    asks(w, "99213", 9000, NOSE, "a problem or spot that surgery did not treat", "14040 of Mar 25, 2026", letter="Modifier 24 identifies")
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_read_before_the_reader_kept_them_is_as_one_with_none_on_file(tmp_path, kind):
    """Until its file is read again its diagnoses are unknown: the note decides, as before."""
    w = world(tmp_path, kind, "humana", "99213", "17110")
    sends(w, tmp_path, CLAIM, WART, ("99213", "25", "1"), ("17110", "", "1"))
    w.store.conn.execute("UPDATE claims_837 SET diagnoses = NULL, read_version = 7")
    w.store.conn.commit()
    w.remit([answer("humana", CLAIM, line("99213", "25", "CO*97", "N19"), line("17110"))], "20260421", **HUMANA)
    run(w)
    r = item(w, "99213")
    assert r["work_state"] == "work_now" and json.loads(r["evidence"])[surgery_package.KEY].get("unknown") == "visit", r["state_rule"]
    w.store.close()


# ====================================================================================== the pages: what the claim was billed for, by any item
def went(store, tmp_path, *charges: tuple, listed: str, claim: int = 1, on: str = "20260304") -> None:   # noqa: F811
    """The practice's claim as sent: each charge (code, the places its line points at)."""
    built = clm837(F.claim_id(claim), [(code, "210.00", dd(0).replace("-", "")) for code, _p in charges], payer=("KY MEDICARE TEST", "15102"))
    for _code, places in charges:
        built = built.replace("***1~DTP", f"***{places}~ DTP", 1)
    codes = surgery_package.codes_in(listed)
    send(store, tmp_path, [told_with(built.replace("~ DTP", "~DTP"), codes)], on)


def told_with(claim: str, codes: list[str]) -> str:
    return told_hi(claim, "HI*" + "*".join(("ABF:" if n else "ABK:") + c for n, c in enumerate(codes)))


@pytest.mark.parametrize("host", HOSTS)
def test_a_policy_refusal_names_the_diagnosis_the_claim_was_sent_with(store, ledger, tmp_path, host):   # noqa: F811
    """No export of EMA's reaches the visit: the step still says which diagnosis to compare, and the proof shows it on the claim sent."""
    refused(store, "17000", "50", "N115", payer=MED, signal="DENIED_MEDICAL_NECESSITY", actionable="appeal")
    went(store, tmp_path, ("17110", "1"), ("17000", "2:3"), listed="B07.0, K13.21, D22.5")
    went(store, tmp_path, ("17000", "1"), listed="L82.0", claim=5)                    # another claim's
    out = told(store, ledger, tmp_path, host, dd(60))
    action, all_ = out["next_step"]["action"], words(out)
    assert action.startswith("Compare the diagnosis billed for 17000 (K13.21 and D22.5) with the coverage policy"), action
    assert "the claim has to point L57.0 to it. This one sent K13.21 and D22.5." in all_, all_
    assert "B07.0" not in all_ and "L82.0" not in all_, all_
    (sent,) = [r["text"] for r in out["story"]["rows"] if "Sent electronically" in r["text"]]
    assert "17000 on Mar 2, 2026 billed $210.00 for K13.21 and D22.5" in sent and "B07.0" not in sent, sent


@pytest.mark.parametrize("host", HOSTS)
def test_emas_export_is_named_before_the_claim(store, ledger, tmp_path, host):       # noqa: F811
    refused(store, "17000", "50", "N115", payer=MED, signal="DENIED_MEDICAL_NECESSITY", actionable="appeal")
    went(store, tmp_path, ("17000", "1"), listed="K13.21")
    store.conn.execute("INSERT INTO ema_rows (row_fingerprint, row_index, family, claim_id, service_date, cpt, icd10) VALUES ('dx-1',1,'charge_lines',?,?,?,?)",
                       (F.claim_id(1), dd(0), "17000", "D48.5"))
    store.conn.commit()
    out = told(store, ledger, tmp_path, host, dd(60))
    assert out["next_step"]["action"].startswith("Compare the diagnosis billed for 17000 (D48.5) with"), out["next_step"]["action"]


def test_a_payers_form_gets_its_diagnosis_codes_from_the_claim(store, tmp_path):     # noqa: F811
    refused(store, "17000", "50", "N115", payer=MED, signal="DENIED_MEDICAL_NECESSITY", actionable="appeal")
    assert routes._ema_facts(store.conn, F.claim_id(1), "17000") == {"diagnosis": "", "authorization": "", "group_number": ""}
    went(store, tmp_path, ("17110", "1"), ("17000", "2:3"), listed="B07.0, K13.21, D22.5")
    assert routes._ema_facts(store.conn, F.claim_id(1), "17000")["diagnosis"] == "K13.21, D22.5"
    assert routes._ema_facts(store.conn, F.claim_id(1), None)["diagnosis"] == "B07.0, K13.21, D22.5"        # a whole claim's


@pytest.mark.parametrize("kind", KINDS)
def test_each_item_keeps_the_first_diagnosis_its_service_was_billed_for(tmp_path, kind):
    """The Explore page and Ask count items by diagnosis: an item of a year ago has one too."""
    w = world(tmp_path, kind, "humana", "99213", "17110")
    sends(w, tmp_path, CLAIM, f"{WART}, {RASH}", ("99213", "25", "2:1"), ("17110", "", "1"))
    w.remit([answer("humana", CLAIM, line("99213", "25", "CO*97", "N19"), line("17110"))], "20260421", **HUMANA)
    run(w)
    assert item(w, "99213")["diagnosis"] == RASH
    w.store.close()


def test_a_diagnosis_emas_export_gave_an_item_stays(tmp_path):
    w = world(tmp_path, "file", "humana", "99213", "17110")
    sends(w, tmp_path, CLAIM, f"{WART}, {RASH}", ("99213", "25", "2:1"), ("17110", "", "1"))
    day = f"{DAY[:4]}-{DAY[4:6]}-{DAY[6:]}"
    held = {"patient_control_number": CLAIM, "service_date": day, "procedure_code": "99213"}
    items = {"a": dict(held, diagnosis="L40.0"), "b": dict(held), "c": dict(held, service_date=None), "d": dict(held, procedure_code=None),
             "e": dict(held, procedure_code="17000")}
    Detector._billed_for(SimpleNamespace(conn=w.store.conn, findings=items))
    assert {k: x.get("diagnosis") for k, x in items.items()} == {"a": "L40.0", "b": RASH, "c": None, "d": None, "e": None}
    w.store.close()


def test_the_dashboards_copy_is_made_again_with_them():
    """A copy an earlier build made holds no diagnosis of a claim sent: its pages would read otherwise than the server's."""
    assert int(cloud.SERVING_BUILD) >= 24
    assert "diagnoses" in cloud.CLAIMS_837_COLUMNS.split(",") and "diagnosis_pointers" in cloud.LINES_837_COLUMNS.split(",")


def test_the_diagnoses_of_an_item_with_no_bill_or_no_tables_are_none(store):         # noqa: F811
    f = {"patient_control_number": F.claim_id(1), "service_date": dd(0), "procedure_code": "17000"}
    assert answer_steps.billed_diagnoses(store.conn, f) == []
    assert answer_steps.billed_diagnoses(store.conn, dict(f, patient_control_number=None)) == []
    assert answer_steps.billed_diagnoses(sqlite3.connect(":memory:"), f) == []
