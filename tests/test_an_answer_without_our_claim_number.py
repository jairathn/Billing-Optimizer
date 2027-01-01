"""
An insurer's answer that comes back without the practice's claim number (1 Jan 2027).

A claim typed into an insurer's own portal, or sent on paper, is answered under 0, a word or the patient's name. Every rule ties an answer to its claim by
the number, so a claim an insurer had answered stood on the list as one nobody had answered, and a refusal was an item of no visit. The patient's name and
every day and code of the answer find the bill in the practice's own claim files, where one bill alone fits them.

Invented patients, claims and amounts only.
"""
from __future__ import annotations

import json

import pytest

from remitwatch import notes, store, x12_837
from tests import ema_fixtures as F
from tests.test_audit_second_payer_more import check
from tests.test_detect_second_payer_more import S, W
from tests.test_ema_wiring import remit

TODAY = "2026-07-10"
WHO = ("SAMPLE", "DELTA")


@pytest.fixture(params=["file", "compact"])
def w(request, tmp_path, monkeypatch):
    got = W(request.param, tmp_path, monkeypatch)
    x12_837.ensure_schema(got.conn)
    yield got
    got.close()


def sent(w, pcn, *codes, who=WHO, on="2026-03-04", day=S, payer="AETNA"):
    key = f"K{pcn}{on}"
    w.conn.execute("""INSERT INTO claims_837 (claim_837_key, bht_created, patient_control_number, total_charge_cents, frequency_code, payer_name, payer_resp,
                      service_date, filing_indicator, patient_last, patient_first) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                   (key, f"{on}T10:00:00", pcn, 15000, "1", payer, "P", day, "CI", *who))
    for j, code in enumerate(codes):
        w.conn.execute("""INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, charge_cents, units, service_date)
                          VALUES (?,?,?,?,?,?,?,?)""", (f"{key}L{j}", key, pcn, j + 1, code, 15000, 1, day))
    w.conn.commit()


def answered(w, number, *codes, who=WHO, k=1, on="2026-04-01", why=("CO", "16", 150), day=S, paid=0):
    return remit(w.s, trace=F.check_no(400 + k), paid_on=on, payer="AETNA",
                 claims=[{"pcn": number, "last": who[0], "first": who[1], "lines": [(day, code, 150, paid, [why]) for code in codes]}])


def numbers(w, tk):
    (own, refs), = w.conn.execute("SELECT patient_control_number, other_refs FROM claims WHERE transaction_key = ?", (tk,)).fetchall()
    of_lines = {n for (n,) in w.conn.execute("SELECT patient_control_number FROM lines WHERE transaction_key = ?", (tk,))}
    assert of_lines == {own}, (own, of_lines)
    return own, json.loads(refs or "{}").get(store.NOT_OURS)


OURS = F.claim_id(8)


@pytest.mark.parametrize("printed", ["0", "UNKNOWN", "SAMPLE/DELTA", "112233", ""])
def test_the_answer_gets_the_number_of_the_one_bill_it_fits(w, printed):
    sent(w, OURS, "99213", "17110")
    tk = answered(w, printed, "99213", "17110")
    w.run(TODAY)
    assert numbers(w, tk) == (OURS, printed)
    assert [f["patient_control_number"] for f in w.items("category = 'denial'")][:1] == [OURS], w.items("category = 'denial'")
    assert store.numbers_by_name(w.conn) == set() and numbers(w, tk) == (OURS, printed)


def test_an_item_people_had_goes_with_it(w):
    tk = answered(w, "0", "99213")
    w.run(TODAY)
    before = {f["finding_id"] for f in w.items("category = 'denial'")}
    assert before and numbers(w, tk) == ("0", None)
    sent(w, OURS, "99213")
    w.run("2026-07-11")
    got = w.items("category = 'denial'")
    assert {f["finding_id"] for f in got} == before and {f["patient_control_number"] for f in got} == {OURS}, got


def test_what_it_answers_leaves_by_name(w):
    """A visit Aetna paid in April. Its refusal of the copy a portal sent came back under 0, and stood as the refusal of a claim nobody knew. Read by
    its number it is a copy of a paid claim: no item, and the self-check knows why it left."""
    sent(w, OURS, "99213", on="2026-03-04", payer="AETNA")
    answered(w, OURS, "99213", k=2, on="2026-04-01", why=("CO", "45", 60), paid=90)
    tk = remit(w.s, trace=F.check_no(403), paid_on="2026-05-01", payer="AETNA", status="4",
               claims=[{"pcn": "0", "last": WHO[0], "first": WHO[1], "lines": [(S, "99213", 150, 0, [("OA", "18", 150)])]}])
    with pytest.MonkeyPatch.context() as m:
        m.setattr("remitwatch.detect.numbers_by_name", lambda conn: set())          # (the release before)
        w.run(TODAY)
    before = w.items("patient_control_number = '0'")
    assert [f["signal"] for f in before] == ["CLAIM_DENIED_UNPAID"], before
    det = w.run("2026-07-11")
    assert numbers(w, tk) == (OURS, "0") and w.items("patient_control_number = '0'") == []
    assert det.retired.get(before[0]["finding_id"]) == "number_read_anew" and det.ema_counts["number_read_anew"] == 1, det.retired
    for which in ("vanished", "left_record"):
        assert check(w, which)["status"] == "ok", check(w, which)


def test_an_item_a_person_worked_keeps_its_work_under_the_number(w):
    """The same copy, which a person had sent an appeal for: the item stays theirs, and its page reads the claim by its own number from now on."""
    from remitwatch import actions
    sent(w, OURS, "99213", on="2026-03-04", payer="AETNA")
    answered(w, OURS, "99213", k=2, on="2026-04-01", why=("CO", "45", 60), paid=90)
    remit(w.s, trace=F.check_no(403), paid_on="2026-05-01", payer="AETNA", status="4",
          claims=[{"pcn": "0", "last": WHO[0], "first": WHO[1], "lines": [(S, "99213", 150, 0, [("OA", "18", 150)])]}])
    with pytest.MonkeyPatch.context() as m:
        m.setattr("remitwatch.detect.numbers_by_name", lambda conn: set())          # (the release before)
        w.run(TODAY)
    fid = w.items("patient_control_number = '0'")[0]["finding_id"]
    actions.apply_status(w.conn, fid, "appealed", "sent", None, "Biller One", at="2026-07-10T15:00:00+00:00")
    w.run("2026-07-11")
    assert [f["patient_control_number"] for f in w.items(f"finding_id = '{fid}'")] == [OURS], w.items(f"finding_id = '{fid}'")


def test_the_newest_number_sent_by_the_day_of_the_answer(w):
    for sub, on in ((17, "2026-03-04"), (18, "2026-03-20"), (19, "2026-06-01")):
        sent(w, F.claim_id(8, sub=sub), "99213", on=on)
    assert numbers(w, answered(w, "0", "99213")) == ("0", None) and len(store.numbers_by_name(w.conn)) == 1
    assert w.conn.execute("SELECT patient_control_number FROM claims").fetchone()[0] == F.claim_id(8, sub=18)


def test_a_day_that_stands_on_the_claim_alone(w):
    sent(w, OURS, "99213")
    tk = answered(w, "0", "99213")
    w.conn.execute("UPDATE claims SET statement_from = ?", (S,))
    w.conn.execute("UPDATE lines SET service_date = NULL")
    assert len(store.numbers_by_name(w.conn)) == 1 and numbers(w, tk) == (OURS, "0")


@pytest.mark.parametrize("case", ["two bills", "a code no bill holds", "another day", "a namesake", "no first name", "no first name on either", "a number we sent",
                                  "a claim numbered another way", "no claim files"])
def test_nothing_is_changed_where_it_is_not_certain(w, case):
    printed = "77-1" if case == "a number we sent" else "0"
    sent(w, "VISIT-77-12" if case == "a claim numbered another way" else OURS, "99213",
         who=("SAMPLE", "ECHO") if case == "a namesake" else ("SAMPLE", "") if case == "no first name on either" else WHO)
    if case == "two bills":
        sent(w, F.claim_id(9), "99213")
    if case == "a number we sent":
        sent(w, printed, "11102")
    if case == "no claim files":
        w.conn.execute("DROP TABLE claims_837")
    tk = answered(w, printed, *(["99213", "17110"] if case == "a code no bill holds" else ["99213"]), day="2026-03-09" if case == "another day" else S,
                  who=("SAMPLE", "") if case.startswith("no first name") else WHO)
    assert store.numbers_by_name(w.conn) == set() and numbers(w, tk) == (printed, None)


def test_a_zero_is_no_name_to_hide_in_a_letter():
    claim = {"patient_last": "SAMPLE", "other_refs": json.dumps({store.NOT_OURS: "0", "SY": "11"})}
    assert notes.identifiers_for({"finding": {}}, claim) == ["SAMPLE", "11"]
    claim["other_refs"] = json.dumps({store.NOT_OURS: "SAMPLE/DELTA"})
    assert notes.identifiers_for({"finding": {}}, claim) == ["SAMPLE", "SAMPLE/DELTA"]
