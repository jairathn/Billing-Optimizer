"""What came of sending a refused claim again, by the practice's own claims and answers (remitwatch/what_worked.py).

Insurers work by rules, and the claims sent and the answers that came back show which ones. After 2 Jan 2027's reruns on past dates two things rest on
that record: a refusal's page says what worked before, and a refusal of Medicare is not called lost the day its appeal closes, where claims sent again
after such a refusal were paid and a new claim can still go (a year from the visit).

- One try is a claim that went out after a refusal and was answered before the next one went. Another insurer's claim is none.
- How it went out again: with an authorization number (a refusal over one), other modifiers, other diagnoses or another order, or none of these changed.
- Paid is what stood in the end: a payment taken back counts for nothing.
- A refusal nobody sent again counts apart, once it has had the time to be paid another way. The files show no appeal.
- "The claim lacks information" says nothing without its remark: each remark is a refusal of its own.

Invented data only; on the server's store file and the compact image.
"""
from __future__ import annotations

import json
import sqlite3

import pytest

from remitwatch import story, what_worked
from remitwatch.what_worked import AUTHORIZED, DIAGNOSES, LEFT, MODIFIERS, PLACE, SAME, count
from tests import ema_fixtures as F
from tests.test_guard_ci import items, rates_for, set_npi
from tests.test_guard_unposted_claims import _env, kind, ln, remit, run, world  # noqa: F401

PAYER, OTHER = "Payer One", "Payer Two"
VISIT = ("BILL1", "2026-01-05", "99213")
NEWEST = "2026-12-01"


# ======================================================================================================== one service, by hand: the count alone
def claim(on: str, *, mods: str = "", dx: str = "L570", auth: str = "", payer: str = PAYER, place: str = "11") -> tuple:
    return on, payer, frozenset(mods.split()), tuple(dx.split()), auth, f"claim-{on}", place


def no(on: str, why: str = "97", payer: str = PAYER) -> tuple:
    return on, payer, 0, (why,), f"line-{on}"


def paid(on: str, payer: str = PAYER) -> tuple:
    return on, payer, 1, None, f"line-{on}"


def back(on: str, payer: str = PAYER) -> tuple:
    return on, payer, -1, None, f"line-{on}"


def tally(said: list, sent: list, service: tuple = VISIT, newest: str = NEWEST) -> dict:
    """{way: [tries, paid]} of one service's answers and claims (the day of the last paid one apart: its own test)."""
    days = {service[:2]: {c[0] for c in sent}}
    got = count({service: sorted(said, key=lambda a: (a[0], a[2] >= 0))}, {service: sorted(sent)}, days, newest)
    assert len(got) <= 1, got
    return next(({k: v[:2] for k, v in r.items() if k != "changes"} for r in got.values()), {})


@pytest.mark.parametrize("again, way", [({"mods": "25"}, MODIFIERS), ({"dx": "L820 L570"}, DIAGNOSES), ({}, SAME), ({"mods": "25", "dx": "L820"}, MODIFIERS),
                                        ({"place": "02"}, PLACE), ({"place": ""}, SAME)],
                         ids=["a modifier more", "other diagnoses", "nothing changed", "both: the modifier", "another place of service", "no place on it"])
def test_a_claim_sent_again_is_counted_by_what_it_changed(again, way):
    sent = [claim("2026-01-06"), claim("2026-02-10", **again)]
    assert tally([no("2026-02-01"), paid("2026-03-01")], sent) == {way: [1, 1]}
    assert tally([no("2026-02-01"), no("2026-03-01")], sent) == {way: [1, 0], LEFT: [1, 0]}, "the second refusal is one nobody sent again"


def test_which_modifiers_came_and_went_is_kept_with_the_count():
    service = VISIT[:2] + ("11402",)
    got = count({service: [no("2026-02-01", "4"), paid("2026-03-01")]}, {service: [claim("2026-01-06", mods="51 79"), claim("2026-02-10", mods="51 58")]},
                {service[:2]: {"2026-01-06", "2026-02-10"}}, NEWEST)
    assert got == {(PAYER, "4", "procedures"): {"changes": {(("58",), ("79",)): [1, 1, 36]}, MODIFIERS: [1, 1, 36]}}


def test_how_late_a_claim_was_still_paid_is_kept():
    """Claims sent again 60 and 36 days after the visit were paid, one sent after 300 days was not: 60."""
    answers = {("B1",) + VISIT[1:]: [no("2026-02-01"), paid("2026-04-01")], ("B2",) + VISIT[1:]: [no("2026-02-01"), paid("2026-03-01")],
               ("B3",) + VISIT[1:]: [no("2026-02-01"), no("2026-11-20")]}
    sent = {("B1",) + VISIT[1:]: [claim("2026-01-06"), claim("2026-03-06")], ("B2",) + VISIT[1:]: [claim("2026-01-06"), claim("2026-02-10")],
            ("B3",) + VISIT[1:]: [claim("2026-01-06"), claim("2026-11-01")]}
    got = count(answers, sent, {k[:2]: {c[0] for c in v} for k, v in sent.items()}, NEWEST)
    assert got[PAYER, "97", "visits"][SAME] == [3, 2, 60]


@pytest.mark.parametrize("why, was, now, way", [("197", "", "A100", AUTHORIZED), ("197", "A100", "A200", AUTHORIZED), ("197", "A100", "A100", SAME),
                                                ("197", "A100", "", SAME), ("97", "", "A100", SAME)],
                         ids=["one more", "another one", "the same one", "taken off", "a refusal over something else"])
def test_an_authorization_number_counts_where_the_refusal_was_over_one(why, was, now, way):
    got = tally([no("2026-02-01", why), paid("2026-03-01")], [claim("2026-01-06", auth=was), claim("2026-02-10", auth=now)])
    assert got == {way: [1, 1]}


def test_a_payment_taken_back_is_no_payment():
    sent = [claim("2026-01-06"), claim("2026-02-10", mods="25")]
    assert tally([no("2026-02-01"), paid("2026-03-01"), back("2026-04-01")], sent) == {MODIFIERS: [1, 0]}
    assert tally([no("2026-02-01"), paid("2026-03-01"), back("2026-04-01"), paid("2026-04-01")], sent) == {MODIFIERS: [1, 1]}


def test_each_claim_is_judged_by_the_answers_before_the_next_one():
    """Sent unchanged and refused again, then with a modifier and paid: one try each."""
    said = [no("2026-02-01"), no("2026-03-01"), paid("2026-04-01")]
    assert tally(said, [claim("2026-01-06"), claim("2026-02-10"), claim("2026-03-10", mods="25")]) == {SAME: [1, 0], MODIFIERS: [1, 1]}
    # paid and taken back before the last claim went: that try brought nothing
    said = [no("2026-02-01"), paid("2026-03-01"), back("2026-03-05"), paid("2026-04-01")]
    assert tally(said, [claim("2026-01-06"), claim("2026-02-10"), claim("2026-03-10", mods="25")]) == {SAME: [1, 0]}


def test_what_says_nothing_about_sending_it_again_is_not_counted():
    sent = [claim("2026-01-06"), claim("2026-02-10", mods="25")]
    # sent to another insurer
    assert tally([no("2026-02-01"), paid("2026-03-01", OTHER)], [sent[0], claim("2026-02-10", payer=OTHER)]) == {}
    # not answered yet
    assert tally([no("2026-02-01")], sent) == {}
    # sent again before the refusal had come, so not because of it; and what was paid then was paid on that one
    assert tally([no("2026-02-20"), paid("2026-03-01")], sent) == {}
    # refused beside a payment of the same insurer that stood already
    assert tally([paid("2026-01-20"), no("2026-02-01"), paid("2026-03-01")], sent) == {}


def test_an_answer_can_reach_the_office_shortly_before_its_payment_date():
    assert tally([no("2026-02-12"), paid("2026-03-01")], [claim("2026-01-06"), claim("2026-02-10", mods="25")]) == {MODIFIERS: [1, 1]}
    assert tally([no("2026-02-14"), paid("2026-03-01")], [claim("2026-01-06"), claim("2026-02-10", mods="25")]) == {}


def test_a_refusal_nobody_sent_again_counts_apart_once_it_had_its_time():
    sent = [claim("2026-01-06")]
    assert tally([no("2026-02-01")], sent) == {LEFT: [1, 0]}
    assert tally([no("2026-02-01"), paid("2026-05-01")], sent) == {LEFT: [1, 1]}, "an appeal, or the insurer by itself: the files do not show which"
    assert tally([no("2026-02-01")], sent, newest="2026-05-01") == {}, "89 days: too early to say"
    assert tally([no("2026-02-01")], sent, newest="2026-05-02") == {LEFT: [1, 0]}
    assert tally([no("2026-02-01")], []) == {}, "no claim on file: nobody knows whether it was sent again"


@pytest.mark.parametrize("reason, remarks, said", [
    ("16", ["N822"], ("16 and N822",)), ("250", ["M127"], ("250 and M127",)), ("A1", ["N370"], ("A1 and N370",)), ("16", [], ("16",)),
    ("97", ["N390", "M144"], ("97 and M144 and N390", "97")), ("97", None, ("97",))])
def test_a_refusal_is_counted_with_its_remarks_and_by_its_reason_alone(reason, remarks, said):
    """But for a reason that only asks for something: without its remark it says nothing."""
    assert what_worked._names(reason, remarks) == said


def test_one_refusal_counts_under_each_of_its_names():
    said = [(*no("2026-02-01")[:3], ("97 and M144", "97"), "line-1"), paid("2026-03-01")]
    got = count({VISIT: said}, {VISIT: [claim("2026-01-06"), claim("2026-02-10", mods="24")]}, {VISIT[:2]: {"2026-01-06", "2026-02-10"}}, NEWEST)
    assert {k[1]: v[MODIFIERS] for k, v in got.items()} == {"97 and M144": [1, 1, 36], "97": [1, 1, 36]}


@pytest.mark.parametrize("around, line", [([], None), (["24"], "with 24 added"), (["25"], None)],
                         ids=["no surgery around it", "a surgery's follow-up period", "a small procedure that day"])
def test_a_visits_modifier_is_named_only_where_the_day_calls_for_it(monkeypatch, around, line):
    """24 worked on visits inside a surgery's follow-up period. On a visit with none before it, it would be false."""
    from remitwatch import surgery_days
    monkeypatch.setattr(surgery_days, "_around", lambda f, fx=None: {})
    monkeypatch.setattr(surgery_days, "lacking", lambda f, ar: [{"mod": m} for m in around])
    f = {"procedure_code": "99213", "evidence": json.dumps({what_worked.KEY: {"reason": "97", "kind": "visits", MODIFIERS: [12, 11, 90],
                                                                              "changes": [[["24"], [], 12, 11, 90]]}})}
    got = what_worked.words(f, None, PAYER)
    assert (line in got and "11 of 12 paid" in got) if line else got is None, got


# ============================================================================================================================= a whole run
MED, REFUSED = "KY MEDICARE TEST", "2026-03-25"
SERVICE = "2026-03-02"


def sent(store, pcn: str, on: str, code: str, *, mods: str | None = None, dx: str = "L570", svc: str = SERVICE, auth: str | None = None, freq: str = "1",
         payer: str = MED, place: str = "11") -> None:
    """The practice's claim for one service, sent `on`."""
    from remitwatch import x12_837
    x12_837.ensure_schema(store.conn)
    key = f"c-{pcn}-{on}"
    store.conn.execute("""INSERT INTO claims_837 (claim_837_key, file_sha256, source_name, bht_created, patient_control_number, total_charge_cents, frequency_code,
                          payer_name, service_date, prior_auth, payer_resp, filing_indicator, diagnoses, line_count, place_of_service)
                          VALUES (?, 'f', 'f', ?, ?, 50000, ?, ?, ?, ?, 'P', 'MB', ?, 1, ?)""",
                       (key, on.replace("-", ""), pcn, freq, payer, svc.replace("-", ""), auth, dx, place))
    store.conn.execute("""INSERT INTO lines_837 (line_837_key, claim_837_key, line_seq, patient_control_number, procedure_code, modifiers, units, charge_cents,
                          service_date, diagnosis_pointers) VALUES (?, ?, 1, ?, ?, ?, 1, 50000, ?, '1')""",
                       (f"l-{key}", key, pcn, code, mods, svc.replace("-", "")))
    store.conn.commit()


def refusal(store, n: int, code: str, reason: str, *, paid_on: str = REFUSED, svc: str = SERVICE, paid: float = 0, remark: str | None = None, mods=()) -> None:
    """Medicare's answer to patient n's claim: refused for `reason`, or paid."""
    adj = [("CO", "45", 500 - paid)] if paid else [("CO", reason, 500)]
    remit(store, trace=f"77{n:04d}{paid_on[5:7]}{paid_on[8:]}", paid_on=paid_on, payer=MED, claims=[
        {"pcn": F.claim_id(n), "last": f"OTHERPATIENT{n}", "lines": [ln(code, 500, paid, adj, svc=svc)]}])
    set_npi(store, F.claim_id(n), "1999999991")
    store.conn.execute("UPDATE claims SET patient_id = 'MEMBER-' || patient_control_number WHERE patient_control_number = ?", (F.claim_id(n),))
    if mods:
        store.conn.execute("UPDATE lines SET modifiers = ? WHERE patient_control_number = ?", (json.dumps(list(mods)), F.claim_id(n)))
    if remark:
        store.conn.execute("""INSERT INTO remarks (transaction_key, claim_key, line_key, level, qualifier, code)
                              SELECT transaction_key, claim_key, line_key, 'line', 'HE', ? FROM lines WHERE patient_control_number = ? AND paid_cents = 0""",
                           (remark, F.claim_id(n)))
    store.conn.commit()


def history(store, code: str, reason: str, n: int, paid: int, *, first: int = 20, again: dict | None = None, remark: str | None = None) -> None:
    """`n` patients whose service Medicare refused; each claim went out again with `again` changed, and `paid` of them were paid."""
    for i in range(first, first + n):
        pcn = F.claim_id(i)
        sent(store, pcn, "2025-09-03", code, svc="2025-09-02")
        refusal(store, i, code, reason, paid_on="2025-09-25", svc="2025-09-02", remark=remark)
        sent(store, pcn, "2025-10-05", code, svc="2025-09-02", **(again or {}))
        refusal(store, i, code, reason, paid_on="2025-10-28", svc="2025-09-02", paid=300 if i < first + paid else 0, remark=remark)


def the_item(store, n: int, today: str) -> dict:
    run(store, today=today)
    got = [r for r in items(store, where=f"patient_control_number = '{F.claim_id(n)}'")]
    assert len(got) == 1, [(r["signal"], r["state_rule"]) for r in got]
    return got[0]


def page(store, f: dict, today: str) -> dict:
    was, store.conn.row_factory = store.conn.row_factory, sqlite3.Row
    got = story.explain(store.conn, f["finding_id"], today=today)
    store.conn.row_factory = was
    return got


def record_of(f: dict) -> dict | None:
    return json.loads(f["evidence"] or "{}").get(what_worked.KEY)


def test_a_run_puts_the_record_on_the_open_refusal_and_its_page_says_it(world):
    store, _ledger = world
    rates_for(store, "11402", 300, 500, n0=60)
    history(store, "11402", "97", 4, 4, again={"mods": "79"})
    sent(store, F.claim_id(13), "2026-03-04", "11402")
    refusal(store, 13, "11402", "97")
    f = the_item(store, 13, "2026-05-01")
    assert f["work_state"] == "work_now", (f["state_rule"], f["state_basis"])
    assert record_of(f) == {"reason": "97", "kind": "procedures", "modifiers": [4, 4, 33], "changes": [[["79"], [], 4, 4, 33]]}
    steps = page(store, f, "2026-05-01")["next_step"]["steps"]
    line = ("What worked before (procedures Medicare KY (CGS J15) refused with 97): sent again with 79 added, all 4 paid, sent up to 33 days after the "
            "service.")
    assert steps.count(line) == 1, steps


def test_a_refusal_older_than_every_window_carries_no_record(world):
    store, _ledger = world
    rates_for(store, "11402", 300, 500, n0=60)
    history(store, "11402", "97", 4, 4, again={"mods": "79"})
    sent(store, F.claim_id(13), "2026-03-04", "11402")
    refusal(store, 13, "11402", "97")
    assert record_of(the_item(store, 13, "2027-09-26")) is not None, "550 days after the remittance"
    assert record_of(the_item(store, 13, "2027-09-27")) is None


def test_each_remark_beside_a_reason_has_its_own_record(world):
    """Refused with 97 under two remarks: 79 brought the payment under one, and nothing under the other. Each page says its own."""
    store, _ledger = world
    rates_for(store, "11402", 300, 500, n0=60)
    history(store, "11402", "97", 4, 4, again={"mods": "79"}, remark="M144")
    history(store, "11402", "97", 3, 0, again={"mods": "79"}, remark="M15", first=40)
    for n, remark in ((13, "M144"), (14, "M15"), (15, "N20")):
        sent(store, F.claim_id(n), "2026-03-04", "11402")
        refusal(store, n, "11402", "97", remark=remark)
    run(store, today="2026-05-01")
    got = {r["patient_control_number"]: record_of(r) for r in items(store)}
    assert [(got[F.claim_id(n)]["reason"], got[F.claim_id(n)][MODIFIERS][:2]) for n in (13, 14, 15)] == [
        ("97 and M144", [4, 4]), ("97 and M15", [3, 0]), ("97", [7, 4])], "a remark no claim was sent again after: the reason alone"


def test_a_claim_sent_again_with_another_place_of_service(world):
    store, _ledger = world
    rates_for(store, "G6001", 300, 500, n0=60)
    for i in range(20, 24):
        sent(store, F.claim_id(i), "2025-09-03", "G6001", svc="2025-09-02", place="02")
        refusal(store, i, "G6001", "58", paid_on="2025-09-25", svc="2025-09-02")
        sent(store, F.claim_id(i), "2025-10-05", "G6001", svc="2025-09-02")
        refusal(store, i, "G6001", "58", paid_on="2025-10-28", svc="2025-09-02", paid=300)
    sent(store, F.claim_id(13), "2026-03-04", "G6001", place="02")
    refusal(store, 13, "G6001", "58")
    f = the_item(store, 13, "2026-05-01")
    assert record_of(f) == {"reason": "58", "kind": "radiation treatments", "place": [4, 4, 33]}
    steps = page(store, f, "2026-05-01")["next_step"]["steps"]
    assert any("refused with 58): sent again with another place of service, all 4 paid, sent up to 33 days after the service." in x for x in steps), steps


def test_two_tries_say_nothing(world):
    store, _ledger = world
    rates_for(store, "11402", 300, 500, n0=60)
    history(store, "11402", "97", 2, 2, again={"mods": "79"})
    sent(store, F.claim_id(13), "2026-03-04", "11402")
    refusal(store, 13, "11402", "97")
    f = the_item(store, 13, "2026-05-01")
    assert record_of(f) is None and not any("What worked before" in x for x in page(store, f, "2026-05-01")["next_step"]["steps"])


def test_a_reason_that_says_nothing_by_itself_is_counted_with_its_remark(world):
    store, _ledger = world
    rates_for(store, "11402", 300, 500, n0=60)
    history(store, "11402", "16", 4, 0, remark="N822")
    sent(store, F.claim_id(13), "2026-03-04", "11402")
    sent(store, F.claim_id(14), "2026-03-04", "11402")
    refusal(store, 13, "11402", "16", remark="N822")
    refusal(store, 14, "11402", "16", remark="MA130")
    run(store, today="2026-05-01")
    got = {r["patient_control_number"]: record_of(r) for r in items(store) if r["patient_control_number"] in (F.claim_id(13), F.claim_id(14))}
    assert got == {F.claim_id(13): {"reason": "16 and N822", "kind": "procedures", "same": [4, 0, 0], "left": [4, 0]}, F.claim_id(14): None}


# ================================================================================================== Medicare: the claim that can still go
def test_medicare_still_takes_a_new_claim_once_its_appeal_is_over(world):
    """Radiation Medicare refused as too frequent: sent again as it was, it was paid every time. The appeal ended 125 days after the answer; the claim
    itself can go until a year after the visit."""
    store, _ledger = world
    rates_for(store, "G6001", 300, 500, n0=60)
    history(store, "G6001", "151", 4, 4)
    sent(store, F.claim_id(13), "2026-03-04", "G6001")
    refusal(store, 13, "G6001", "151")
    f = the_item(store, 13, "2026-09-15")
    assert (f["work_state"], f["closes_on"]) == ("work_now", "2027-03-02"), (f["state_rule"], f["state_basis"], f["closes_on"])
    step = page(store, f, "2026-09-15")["next_step"]
    assert "again as a new claim by Mar 2, 2027" in step["action"] and step["deadline"] == "2027-03-02", step
    assert any("sent again with the same modifiers and diagnoses, all 4 paid" in x for x in step["steps"]), step["steps"]


def test_a_service_medicare_has_paid_to_the_patient_is_not_billed_again(world):
    store, _ledger = world
    rates_for(store, "G6001", 300, 500, n0=60)
    history(store, "G6001", "151", 4, 4)
    sent(store, F.claim_id(13), "2026-03-04", "G6001")
    refusal(store, 13, "G6001", "151")
    remit(store, trace="7800130420", paid_on="2026-04-20", payer=MED, claims=[
        {"pcn": F.claim_id(13), "last": "OTHERPATIENT13", "lines": [ln("G6001", 500, 0, [("CO", "45", 200), ("OA", "100", 240), ("PR", "2", 60)], svc=SERVICE)]}])
    f = the_item(store, 13, "2026-09-15")
    assert f["work_state"] != "expired" and "new claim" not in page(store, f, "2026-09-15")["next_step"]["action"], (f["state_rule"], f["state_basis"])
    assert f["closes_on"] != "2027-03-02", f["closes_on"]


@pytest.mark.parametrize("tries, paid, today", [(4, 2, "2026-09-15"), (2, 2, "2026-09-15"), (4, 4, "2027-03-03")],
                         ids=["half of them paid", "two tries only", "the year is over"])
def test_without_a_good_record_or_time_the_refusal_is_over_with_its_appeal(world, tries, paid, today):
    store, _ledger = world
    rates_for(store, "G6001", 300, 500, n0=60)
    history(store, "G6001", "151", tries, paid)
    sent(store, F.claim_id(13), "2026-03-04", "G6001")
    refusal(store, 13, "G6001", "151")
    f = the_item(store, 13, today)
    assert f["work_state"] == "expired", (f["state_rule"], f["state_basis"])
    assert "as a new claim" not in page(store, f, today)["next_step"]["action"], page(store, f, today)["next_step"]["action"]


@pytest.mark.parametrize("reason, remark, code, still", [("50", "M25", "17110", True), ("151", None, "G6001", False)],
                         ids=["not covered for its diagnosis", "too often"])
def test_other_diagnoses_answer_only_a_refusal_that_is_about_them(world, reason, remark, code, still):
    """Claims sent again with other diagnoses were paid every time. That says something where the diagnosis was the reason, and only there.
    (M25: decided on the records, so Medicare takes no reopening of it: the redetermination's day is over.)"""
    store, _ledger = world
    rates_for(store, code, 300, 500, n0=60)
    history(store, code, reason, 4, 4, again={"dx": "L820"}, remark=remark)
    sent(store, F.claim_id(13), "2026-03-04", code)
    refusal(store, 13, code, reason, remark=remark)
    f = the_item(store, 13, "2026-09-15")
    assert record_of(f)["diagnoses"][:2] == [4, 4], record_of(f)
    assert (f["work_state"] == "work_now") is still, (f["state_rule"], f["state_basis"])
    if still:
        act = page(store, f, "2026-09-15")["next_step"]["action"]
        assert "again as a new claim by Mar 2, 2027, with the diagnosis its policy covers, if the note supports one" in act, act


def test_while_the_appeal_can_go_the_page_asks_for_that(world):
    store, _ledger = world
    rates_for(store, "G6001", 300, 500, n0=60)
    history(store, "G6001", "151", 4, 4)
    sent(store, F.claim_id(13), "2026-03-04", "G6001")
    refusal(store, 13, "G6001", "151")
    f = the_item(store, 13, "2026-05-01")
    step = page(store, f, "2026-05-01")["next_step"]
    assert f["work_state"] == "work_now" and f["closes_on"] == "2026-07-28", (f["state_rule"], f["closes_on"])
    assert "as a new claim" not in step["action"], step["action"]


@pytest.mark.parametrize("kind, group, until", [("medicare", "Medicare KY (CGS J15)", "2027-03-02"), ("commercial", "Cigna", None)])
def test_only_original_medicare_takes_a_new_claim_for_a_year(kind, group, until):
    """Every other insurer's limit for a claim is its own, and a second one sent to it is a duplicate."""
    f = {"finding_id": "F1", "payer_kind": kind, "payer_group": group, "payer_name": group, "category": "denial", "signal": "DENIED_FREQUENCY", "carc": "151",
         "actionable": "appeal", "service_date": "2026-03-02", "payment_date": "2026-03-25", "procedure_code": "G6001", "paid_cents": 0,
         "evidence": json.dumps({what_worked.KEY: {"reason": "151", "kind": "radiation treatments", SAME: [4, 4, 90]}})}
    got = what_worked.due(f, None, "2026-12-15")
    assert (got or {}).get("until") == until, got
    assert what_worked.due(f, None, "2027-03-03") is None, "a year and a day after the visit"
