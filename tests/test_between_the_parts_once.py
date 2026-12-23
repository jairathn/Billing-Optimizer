"""Where the parts of the release meet: every dollar is asked for once, and of the right party.

Each part was built and tested alone: lines of several units paid short, payments taken back in part, a physician paid at the
lower price for PAs and NPs, and the share a second payer refused. Here two of them fall on one service.

Everything here is invented: names, member numbers, provider ids, claim ids, payer claim numbers, traces and amounts. Each
test runs on both kinds of store: the server's file and the serverless image held in memory."""
from __future__ import annotations

import json
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import story  # noqa: E402
from tests import test_deductible_with_medicaid_second as medicaid  # noqa: E402
from tests import test_detect_second_payer_more as second  # noqa: E402
from tests import test_physician_paid_the_pa_price as doctor  # noqa: E402
from tests.review3.r3helpers import clean_visits  # noqa: E402
from tests.test_a_payment_taken_back_in_part import CLAIM, WHO, World, clm, paid, priced, sv, take  # noqa: E402
from tests.test_detect_second_payer_more import _env  # noqa: E402, F401  (a fixture)
from tests.test_remitwatch import remit  # noqa: E402
from tests.test_second_payer_denies_the_share import audited  # noqa: E402

CIGNA = {"payer": "CIGNA HEALTHCARE", "payer_id": "CIGNA"}
SHORT, TAKEN = "UNDERPAID_VS_OWN_RATE", "TAKEBACK"


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


@pytest.fixture
def slides(tmp_path, kind):
    """Anthem pays 88305 $70.00 a unit, and has paid six units of it in full on two visits."""
    w = World(tmp_path, kind)
    w.remit(clean_visits(200, 25, "88305", "140.00", "70.00"), "20260301")
    for k in (3, 4):
        w.remit([paid("420.00", pcn=f"CB000060{k}C017", ctl=f"PCX{k}", code="88305", charge="840.00", units=6,
                      who=f"XX*Y{k}****MI*W5559990{k}")], "20260301")
    yield w
    w.store.close()


@pytest.fixture
def visits(tmp_path, kind):
    """Anthem pays the visit $120.00."""
    w = priced(World(tmp_path, kind))
    yield w
    w.store.close()


@pytest.fixture
def doctors(tmp_path, kind):
    """Cigna pays the visit $80.00 to a physician and $68.00 to a PA or NP."""
    w = World(tmp_path, kind)
    doctor.types(w, (doctor.DOC, "100.00", doctor.DR, 1), (doctor.NP, "85.00", doctor.NR, 40))
    doctor.visits(w, 100, 40, "68.00", doctor.NP)
    doctor.visits(w, 200, 12, "80.00", doctor.DOC)
    yield w
    w.store.close()


def six(allowed: str, ctl: str = "PC300") -> str:
    """The service of these tests: six slides, allowed and paid `allowed` for all of them ($420.00 is the full price)."""
    return paid(allowed, code="88305", charge="840.00", units=6, ctl=ctl)


def held(w, claim: str = CLAIM) -> dict[str, list[tuple]]:
    """What the store holds of the service: {signal: [(state, dollars asked, dollars recovered)]}, but for the items at $0 that are done."""
    out: dict[str, list[tuple]] = {}
    for r in w.rows(f"patient_control_number = '{claim}' AND COALESCE(stale, 0) = 0"):
        if r["work_state"] != "done" or r["shortfall_cents"]:
            out.setdefault(r["signal"], []).append((r["work_state"], (r["shortfall_cents"] or 0) / 100, (r["recovered_cents"] or 0) / 100))
    return out


def vanished(det) -> dict:
    return next(c for c in det.selfcheck["checks"] if c["id"] == "vanished")


# ------------------------------------------------------------------------------- several units, paid short and then taken back
@pytest.mark.parametrize("listed_before", [True, False])
def test_units_left_out_are_still_asked_for_when_part_of_the_payment_is_taken_back(slides, listed_before):
    """Six slides worth $420.00: Anthem paid four ($280.00), then took back $100.00. It owes $240.00: $140.00 for the two slides it left
    out and the $100.00 it took. (Only the $100.00 was asked for, and the $140.00 was on no item and in no count.)"""
    w = slides
    w.remit([six("280.00")], "20260415")
    if listed_before:
        w.run("r0", today="2026-05-01")
        assert held(w) == {SHORT: [("work_now", 140.0, 0.0)]}
    take(w, "100.00", day="20260603")
    for day in ("2026-06-20", "2026-06-27"):
        w.run(f"r{day}", today=day)
        assert held(w) == {SHORT: [("work_now", 140.0, 0.0)], TAKEN: [("work_now", 100.0, 0.0)]}
    # Anthem pays the two slides, then gives back what it took: each item closes with its own money
    w.remit([six("140.00", "PC301")], "20260705")
    w.run("r3", today="2026-07-15")
    w.remit([six("100.00", "PC302")], "20260805")
    w.run("r4", today="2026-08-15")
    assert held(w) == {SHORT: [("done", 140.0, 140.0)], TAKEN: [("done", 100.0, 100.0)]}


@pytest.mark.parametrize("took,counted", [("30.00", 5000), ("150.00", None)])
def test_units_that_are_only_counted_stay_counted_when_part_of_the_payment_is_taken_back(tmp_path, kind, took, counted):
    """Two shaves of one code on one line, paid $150.00 where two full prices are $200.00: Medicare's rule cuts a second one, so the
    $50.00 is on no item and in a count. A take of $30.00 leaves it there. An answer taken back whole is no count."""
    w = World(tmp_path, kind)
    w.remit(clean_visits(200, 25, "11301", "250.00", "100.00"), "20260301")
    w.remit([paid("200.00", pcn="CB0000603C017", ctl="PCX3", code="11301", charge="500.00", units=2, who="XX*Y3****MI*W55599903")], "20260301")
    w.remit([paid("150.00", code="11301", charge="500.00", units=2)], "20260415")
    assert w.run("r0", today="2026-05-01").ema_counts.get("several_units_surgical_cents") == 5000
    take(w, took, day="20260603")
    det = w.run("r1", today="2026-06-20")
    assert det.ema_counts.get("several_units_surgical_cents") == counted and SHORT not in held(w), (dict(det.ema_counts), held(w))
    w.store.close()


def test_units_left_out_and_paid_on_a_corrected_answer_are_counted_as_recovered(slides):
    """Anthem reversed its $280.00 for the six slides and paid all six, $420.00: the $140.00 on the list came in. (The item left the
    store without a word, and the $140.00 was counted nowhere.)"""
    w = slides
    w.remit([six("280.00")], "20260415")
    w.run("r0", today="2026-05-01")
    undone = clm(CLAIM, "22", "-840.00", "-280.00", sv("88305", "-840.00", "-280.00", -6, "CAS*CO*45*-560.00~"), WHO, "PC300")
    w.remit([undone, six("420.00", "PC301")], "20260603")
    for day in ("2026-06-20", "2026-06-27"):
        w.run(f"r{day}", today=day)
        assert held(w) == {SHORT: [("done", 140.0, 140.0)]}


# ----------------------------------------------------------------------------- paid again after a part was taken back
@pytest.mark.parametrize("again,left", [("40.00", 20.0), ("50.00", 10.0), ("60.00", 0.0)])
def test_a_payment_after_a_partial_takeback_is_no_second_payment_of_the_service(visits, again, left):
    """A visit worth $120.00: Anthem paid $100.00, took back $40.00, then paid `again`. What is still owed is asked for once, and nobody is
    told that the visit may be overpaid. (At $40.00 the $20.00 left was on two items. At $50.00 and $60.00 a new item said "Paid twice
    by this payer: possible overpayment".)"""
    w = visits
    w.remit([paid("100.00")], "20260415")
    w.run("r0", today="2026-05-01")
    take(w, "40.00", day="20260603")
    w.run("r1", today="2026-06-20")
    w.remit([paid(again, ctl="PC301")], "20260705")
    for day in ("2026-07-15", "2026-07-22"):
        w.run(f"r{day}", today=day)
        rows = w.rows(f"patient_control_number = '{CLAIM}' AND COALESCE(stale, 0) = 0")
        todo = [r for r in rows if r["work_state"] == "work_now"]
        assert sum(r["shortfall_cents"] or 0 for r in todo) == left * 100, held(w)
        assert len(todo) == (1 if left else 0), held(w)
        assert not [r for r in todo if "overpayment" in (r["state_basis"] or "")], held(w)
    if left:
        w.remit([paid(f"{left:.2f}", ctl="PC302")], "20260805")
        w.run("r4", today="2026-08-15")
    # what came back counts as recovered once: the $20.00 that was missing, and the $40.00 it had taken, in however many payments
    assert held(w) == {SHORT: [("done", 20.0, 20.0)], TAKEN: [("done", 40.0, 40.0)]}


def test_money_given_back_in_two_payments_is_all_counted_as_recovered(visits):
    """Anthem took back $40.00 of a visit it had paid in full, then gave it back in two payments of $20.00. $40.00 came back. (The item
    shrank to $20.00 at the first payment and closed at the second with $20.00: the first $20.00 is counted nowhere. A short
    payment made good in two payments is counted whole.)"""
    w = visits
    w.remit([paid("120.00")], "20260415")
    take(w, "40.00", day="20260503")
    w.run("r1", today="2026-05-20")
    for n, day in ((1, "20260605"), (2, "20260705")):
        w.remit([paid("20.00", ctl=f"PC30{n}")], day)
        w.run(f"p{n}", today=f"{day[:4]}-{day[4:6]}-20")
    rows = w.rows(f"patient_control_number = '{CLAIM}'")
    assert [r["work_state"] for r in rows if r["signal"] == TAKEN] == ["done"], held(w)
    assert sum(r["recovered_cents"] or 0 for r in rows) == 4000, held(w)


# ----------------------------------------------------------------------------------- a physician paid the lower price
def _took(w, i: int, dollars: str, day: str) -> None:
    """Cigna took `dollars` of claim `i` back, on a later check to another patient."""
    w.n += 1
    p = w.tmp / f"r{w.n:04d}.RMT"
    p.write_bytes(remit(doctor.one(5000 + w.n, "68.00"), "100.00", payer=CIGNA["payer"], payer_id=CIGNA["payer_id"], seg_count=99,
                        isa_ctrl=f"{w.n:09d}", pay_date=day, plb=f"PLB*1777777772*20261231*WO:{doctor.pcn(i)}*{dollars}~"))
    w.store.ingest_835_paths([str(p)])


def test_a_physicians_difference_is_still_asked_for_when_part_of_the_payment_is_taken_back(doctors):
    """Cigna paid a physician's visit $68.00 of $80.00, then took back $20.00: it owes the $12.00 and the $20.00. (The $12.00 left the list
    without a word.)"""
    w = doctors
    doctor.visits(w, 900, 1, "68.00", doctor.DOC, "20260520")
    w.run("r1", today="2026-06-01")
    assert held(w, doctor.pcn(900)) == {SHORT: [("work_now", 12.0, 0.0)]}
    _took(w, 900, "20.00", "20260605")
    for day in ("2026-06-15", "2026-06-22"):
        w.run(f"r{day}", today=day)
        assert held(w, doctor.pcn(900)) == {SHORT: [("work_now", 12.0, 0.0)], TAKEN: [("work_now", 20.0, 0.0)]}


def test_a_physicians_difference_paid_later_is_no_second_payment(doctors):
    """Cigna paid a physician's visit $68.00 of $80.00, then the $12.00 left. Nothing is owed and nothing is overpaid. (The $12.00 made a
    new item on Work now: "Paid twice by this payer: possible overpayment".)"""
    w = doctors
    doctor.visits(w, 900, 1, "68.00", doctor.DOC, "20260520")
    w.run("r1", today="2026-05-30")
    w.remit([doctor.one(900, "12.00")], "20260601", **CIGNA)
    for day in ("2026-06-15", "2026-06-22"):
        w.run(f"r{day}", today=day)
        rows = w.rows(f"patient_control_number = '{doctor.pcn(900)}'")
        assert [r["state_basis"] for r in rows if r["work_state"] == "work_now"] == []
        assert held(w, doctor.pcn(900)) == {SHORT: [("done", 12.0, 12.0)]}


# ------------------------------------------------------------------------------------- a second payer's refused share
@pytest.mark.parametrize("status", ["2", "4"])
def test_a_refused_share_leaves_by_name_when_the_first_payer_takes_its_payment_back(visits, status):
    """Anthem paid $90.00 of a $120.00 visit, Cigna refused the $30.00 left, then Anthem took its $90.00 back. Until Anthem answers again
    nothing is left to ask Cigna for: the item leaves, and the run says why. (It stayed on Work now, and the check of items that go
    without a word failed on every run.) Once Anthem pays again, the $30.00 is asked of Cigna again."""
    w = visits
    w.remit([paid("120.00", share=30)], "20260415")
    w.remit([clm(CLAIM, status, "240.00", "0.00", sv("99214", "240.00", "0.00", 1, "CAS*CO*16*30.00~CAS*OA*23*210.00~"), WHO, "CI1")],
            "20260510", **CIGNA)
    w.run("r1", today="2026-05-20")
    cigna = lambda: [(r["work_state"], r["shortfall_cents"]) for r in w.rows(f"patient_control_number = '{CLAIM}'")      # noqa: E731
                     if r["payer_group"] == "Cigna" and not r["stale"] and r["work_state"] != "done"]
    assert cigna() == [("work_now", 3000)]
    take(w, "90.00", day="20260603")
    for n, day in enumerate(("2026-06-20", "2026-06-27")):
        det = w.run(f"r{day}", today=day)
        assert vanished(det)["status"] == "ok", vanished(det)
        assert cigna() == [], held(w)
        assert held(w)[TAKEN] == [("work_now", 90.0, 0.0)]
        if not n:
            assert (det.ema_counts["share_first_payer_took_back"], det.ema_counts["share_first_payer_took_back_cents"]) == (1, 3000)
    w.remit([paid("120.00", share=30, ctl="PC301")], "20260705")
    w.run("r4", today="2026-07-15")
    assert cigna() == [("work_now", 3000)], held(w)


def test_a_payment_given_back_whole_is_counted_beside_a_refusal_of_the_share(visits):
    """The same visit, refused by Cigna as a whole claim (claim status 4): Anthem's $90.00 went and came back. It counts as recovered once.
    (Cigna's claim item closed on Anthem's payment with $0.00, and the takeback's item closed with $0.00 too: counted nowhere.)"""
    w = visits
    w.remit([paid("120.00", share=30)], "20260415")
    w.remit([clm(CLAIM, "4", "240.00", "0.00", sv("99214", "240.00", "0.00", 1, "CAS*CO*16*30.00~CAS*OA*23*210.00~"), WHO, "CI1")],
            "20260510", **CIGNA)
    w.run("r1", today="2026-05-20")
    take(w, "90.00", day="20260603")
    w.run("r2", today="2026-06-20")
    w.remit([paid("120.00", share=30, ctl="PC301")], "20260705")
    w.run("r3", today="2026-07-15")
    assert held(w)[TAKEN] == [("done", 90.0, 90.0)], held(w)


# --------------------------------------------------------------- a bill wholly on the deductible, with Medicaid second
@pytest.mark.parametrize("status", ["2", "4", "1"])
def test_medicaids_refusal_of_a_bill_left_on_the_deductible_is_still_somebodys_work(tmp_path, kind, monkeypatch, _env, status):  # noqa: F811
    """The first payer put a visit of $120.00 wholly on the deductible, and Medicaid (second) usually pays $70.00 for it: listed at $70.00.
    Medicaid was asked and refused it for missing information (CO-16). The $70.00 can still be had: the refusal is the work now, whatever
    claim status it came with. (With claim status 2, the one a second payer sends, it left every list and was counted as answered.)"""
    w = second.W(kind, tmp_path, monkeypatch)
    medicaid.open_bill(w, price=70)
    w.run(medicaid.TODAY)
    mine = lambda: [(f["work_state"], f["shortfall_cents"]) for f in w.items("patient_control_number LIKE 'ZZ00T0008%'")      # noqa: E731
                    if f["work_state"] == "work_now"]
    assert mine() == [("work_now", 7000)]
    medicaid.answers(w, 0, status=status, adj_=[("CO", "16", 150)], on="2026-05-28", allowed=0)
    det = w.run("2026-06-01")
    assert mine() == [("work_now", 7000)], {k: v for k, v in det.ema_counts.items() if v and k.endswith("_cents")}
    # the weekly check finds the money on that item, and no sentence of the item says to bill the patient, who has Medicaid
    seen = [x for x in audited(w, "2026-06-01") if x[2] and x[0] in ("gap", "listed")]
    assert [(x[0], x[2]) for x in seen] == [("listed", 7000)], seen
    f, = [f for f in w.items("patient_control_number LIKE 'ZZ00T0008%'") if f["work_state"] == "work_now"]
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    said = json.dumps([f["title"], f["state_basis"], story.explain(w.conn, f["finding_id"], today="2026-06-01")], default=str)
    w.conn.row_factory = was
    assert not medicaid.sends_to_the_patient(said), medicaid.sends_to_the_patient(said)
    w.close()
