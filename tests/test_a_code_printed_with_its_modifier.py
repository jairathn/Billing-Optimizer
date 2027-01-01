"""
A procedure's code printed with its modifier inside it (1 Jan 2027).

One administrator of Medicare supplements writes "99213 25" where a remittance has a place of its own for each: the code, then the modifier. The
visit it paid read as a service nobody had billed, and the share it had paid as one it never answered. The code and its modifiers are taken apart
where the remittance is read, and on the answers a store already holds at the start of each analysis (store.own_codes); what was printed is kept.
Every row is invented; each test runs on the server's file store and on the compact in-memory one.
"""
from __future__ import annotations

import json

import pytest

from remitwatch import detect, store as st
from remitwatch.x12_835 import parse_835_bytes, parse_procedure
from tests import test_features as TF
from tests.test_audit_second_payer_more import check
from tests.test_detect_second_payer_more import S, SUP, W, _env, ema_medicare, late, medicare_crossed  # noqa: F401
from tests.test_second_payer_read_by_hand import D, second_835

PRINTED = [("99213 25", "99213", ["25"]), ("99213-25", "99213", ["25"]), ("Q4280 JZ", "Q4280", ["JZ"]), ("11755-T5", "11755", ["T5"]),
           ("17263 76 59", "17263", ["76", "59"]), ("17263-76-59", "17263", ["76", "59"]),
           ("17263 76 5", "17263", ["76"]), ("69100 59 L", "69100", ["59"])]           # (cut at the tenth character: half a modifier says nothing)
AS_THEY_ARE = ["99213", "Q4280", "55555444401", "55555-4444-01", "INTEREST", "MEDICAL", "9999", "ALCREFUND", "99213  ", "99213 A", "99213_25"]


@pytest.fixture(params=["file", "compact"])
def w(request, tmp_path, monkeypatch):
    got = W(request.param, tmp_path, monkeypatch)
    yield got
    got.close()


@pytest.mark.parametrize("printed,code,mods", PRINTED)
def test_the_reader_takes_the_code_and_its_modifiers_apart(printed, code, mods):
    got = parse_procedure(["HC", printed])
    assert (got["code"], got["modifiers"]) == (code, mods)
    # a remittance that names the modifier in its own place as well says it once
    assert parse_procedure(["HC", printed, mods[0]])["modifiers"] == mods


@pytest.mark.parametrize("printed", AS_THEY_ARE)
def test_a_drugs_package_code_a_word_and_half_a_code_stay_as_printed(printed):
    got = parse_procedure(["HC", printed])
    assert (got["code"], got["modifiers"]) == (printed, [])


def test_a_whole_file_is_read_that_way():
    visit = TF.svc("99213", "150.00", "90.00", "120.00", "CAS*CO*45*30.00~CAS*PR*2*30.00~")
    data = TF.remit(TF.claim(1, visit), "90.00", seg_count=99)
    assert data.count(b"HC:99213") == 1
    lines = parse_835_bytes(data.replace(b"HC:99213", b"HC:99213 25")).lines
    assert [(x["procedure_code"], x["modifiers"], x["modifier_1"]) for x in lines] == [("99213", ["25"], "25")]


def as_stored_before(w, tk, printed="99213 25"):
    """An answer a store holds from before the rule."""
    w.conn.execute("UPDATE lines SET procedure_code = ?, modifiers = NULL, modifier_1 = NULL WHERE transaction_key = ?", (printed, tk))
    w.conn.commit()


@pytest.mark.parametrize("printed,code,mods", PRINTED)
def test_an_answer_stored_before_is_taken_apart_once_and_keeps_what_was_printed(w, printed, code, mods):
    tk = second_835(w, 1, "2026-04-20", [(S, "99213", 150, 18, [("CO", "45", 132)])], status="1", payer=SUP)
    other = second_835(w, 2, "2026-04-21", [(S, "11102", 150, 0, [("CO", "45", 150)])], status="1", payer=SUP)
    as_stored_before(w, tk, printed)
    assert len(st.own_codes(w.conn)) == 1 and not st.own_codes(w.conn)
    row = w.conn.execute("SELECT procedure_code, modifiers, modifier_1, modifier_2, other_refs FROM lines WHERE transaction_key = ?", (tk,)).fetchone()
    assert (row[0], json.loads(row[1]), row[2], row[3]) == (code, mods, mods[0], (mods + [None])[1])
    assert json.loads(row[4])[st.CODE_AS_READ] == printed
    assert w.conn.execute("SELECT procedure_code FROM lines WHERE transaction_key = ?", (other,)).fetchone()[0] == "11102"


@pytest.mark.parametrize("paid", [18, 0])
def test_a_share_the_second_insurer_answered_that_way_is_answered(w, paid):
    """Medicare sent the claim on; the supplement paid the share, or said nothing was due, on a remittance EMA has not posted yet."""
    medicare_crossed(w, 8)
    tk = second_835(w, 1, "2026-04-20", [(S, "99213", 150, paid, [("CO", "45", 150 - paid)])], status="1", payer=SUP)
    w.load(ema_medicare(8) + [late(D(2026, 7, 8))])
    w.run("2026-07-10")
    clean = [(f["signal"], f["work_state"], f["state_rule"], f["shortfall_cents"]) for f in w.items("COALESCE(stale, 0) = 0")]
    as_stored_before(w, tk)
    w.run("2026-07-10")
    assert [(f["signal"], f["work_state"], f["state_rule"], f["shortfall_cents"]) for f in w.items("COALESCE(stale, 0) = 0")] == clean
    assert not [f for f in w.items("signal = 'SECONDARY_NOT_BILLED' AND COALESCE(stale, 0) = 0 AND work_state = 'work_now'")]


@pytest.mark.parametrize("paid", [18, 0])
def test_what_the_old_reading_listed_leaves_by_name(w, paid, monkeypatch):
    """The release before could not match the supplement's answer to the service: it listed the share as never billed, and held the answer itself for
    another service. Both leave for a reason the self-check knows, instead of staying on the list in red."""
    medicare_crossed(w, 8)
    tk = second_835(w, 1, "2026-04-20", [(S, "99213", 150, paid, [("CO", "45", 150 - paid)])], status="1", payer=SUP)
    w.load(ema_medicare(8) + [late(D(2026, 7, 8))])
    as_stored_before(w, tk)
    with monkeypatch.context() as m:
        m.setattr(detect, "own_codes", lambda conn: set())
        w.run("2026-07-10")
    before = {f["finding_id"]: f["signal"] for f in w.items("COALESCE(stale, 0) = 0")}
    assert before, "the old reading lists something"
    det = w.run("2026-07-11")
    after = {f["finding_id"] for f in w.items("COALESCE(stale, 0) = 0")}
    gone = {det.retired.get(fid) for fid in before if fid not in after}
    assert gone and None not in gone, {fid: (sig, det.retired.get(fid)) for fid, sig in before.items() if fid not in after}
    for cid in ("vanished", "left_record"):
        assert check(w, cid)["status"] == "ok", check(w, cid)
