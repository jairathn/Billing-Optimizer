"""A line the payer allowed below its own usual rate and put wholly on the patient (the owner, 5 Dec 2026).

The payer allowed $76.00 for a 99213 it usually allows at $94.00 and put all $76.00 on the patient's deductible: it paid
$0. The rate gate used to need a payment, so the line was never rated. The $18.00 is the practice's all the same (from
the patient, or from the payer once the deductible is met), so the line is listed at the gap like a paid line below the
rate, with every check the gate makes, and its next step asks the payer to reprocess at its usual rate. Such a line is
listed from a dollar up, as every item is; the 5 percent test stays. A later answer of the payer at the rate, reversed and
answered again or answered again alone, takes the item off the list.

Invented data only; both store kinds (the server's file store and the compact in-memory image)."""
from __future__ import annotations

import pytest

from remitwatch import detect, states, story
from tests.test_837_sends import _remits
from tests.test_features import NPI, svc
from tests.test_guard_jlm import KINDS, _store, _visits, by_signal, ev, run

TODAY = "2026-06-01"


@pytest.fixture(autouse=True)
def _rule_on(monkeypatch):
    """These tests check the rule switched on (detect.ON_PATIENT_RATE), whatever the release holds."""
    monkeypatch.setattr(detect, "ON_PATIENT_RATE", True)


def bill(i: int, lines: str, status: str = "1", charge: str = "156.00", paid: str = "0.00", pr: str = "0.00",
         ctl: str | None = None, dos: str = "20260401") -> str:
    """One claim of bill i (claim id CB<i>C017, member M<i>), with its totals."""
    return (f"CLP*CB{i:07d}C017*{status}*{charge}*{paid}*{pr}*12*{ctl or f'PC{i}'}*11~NM1*QC*1*SAMPLE*PAT****MI*M{i:08d}~"
            f"NM1*82*2*TEST PROVIDER*****XX*{NPI}~REF*CE*PPO~DTM*232*{dos}~{lines}")


def back(code: str, charge: str, allowed: str, cas: str, units: str = "-1", dos: str = "20260401") -> str:
    """The reversal of a line the payer paid $0 on (claim status 22): every amount negated."""
    return f"SVC*HC:{code}*-{charge}*0.00**{units}~DTM*472*{dos}~{cas}AMT*B6*-{allowed}~"


def base(s, tmp_path) -> None:
    """25 clean 99213 visits at $94.00 allowed: the payer's usual rate, backed by 25 lines."""
    _remits(s, tmp_path, _visits(300, 25, "99213", "156.00", "94.00"), "20260415")


def one(rows: dict, i: int, sig: str = "UNDERPAID_VS_OWN_RATE") -> list[dict]:
    return [r for r in by_signal(rows, sig) if r["patient_control_number"] == f"CB{i:07d}C017"]


@pytest.mark.parametrize("kind", KINDS)
def test_a_line_allowed_below_the_rate_and_put_on_the_deductible_is_listed_at_the_gap(tmp_path, kind):
    s = _store(tmp_path, kind)
    base(s, tmp_path)
    _remits(s, tmp_path, [bill(400, svc("99213", "156.00", "0.00", "76.00", "CAS*PR*1*76.00~CAS*CO*45*80.00~"), pr="76.00")],
            "20260515")
    rows = run(s, today=TODAY)
    it = one(rows, 400)
    assert len(it) == 1, [(r["signal"], r["patient_control_number"]) for r in rows.values()]
    f = it[0]
    assert (f["shortfall_cents"], f["expected_cents"], f["category"]) == (1800, 9400, "underpayment"), f
    assert ev(f)["to_patient"] == {"deductible": 7600}, ev(f)
    st = states.state_of(s.conn, f, today=TODAY)
    assert st["work_state"] == "work_now", st["state_basis"]
    n = story.next_step(s.conn, f["finding_id"], today=TODAY)
    assert n["route"] == "rate" and "reprocess 99213 at its usual rate ($94.00)" in n["action"], n["action"]
    words = " ".join([n["action"]] + list(n.get("steps") or []))
    assert "deductible" in words and "$76.00" in words, words
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_while_the_rule_is_held_a_line_on_the_deductible_is_not_listed(tmp_path, kind, monkeypatch):
    """Held (detect.ON_PATIENT_RATE False, as it was until the check of 5 Dec was mended): the line of the first test
    makes no item, as before 5 Dec, and nothing else on the bill changes."""
    monkeypatch.setattr(detect, "ON_PATIENT_RATE", False)
    s = _store(tmp_path, kind)
    base(s, tmp_path)
    _remits(s, tmp_path, [bill(400, svc("99213", "156.00", "0.00", "76.00", "CAS*PR*1*76.00~CAS*CO*45*80.00~"), pr="76.00")],
            "20260515")
    rows = run(s, today=TODAY)
    assert not one(rows, 400) and not one(rows, 400, "MPPR_EXCESS"), [(r["signal"], r["patient_control_number"]) for r in rows.values()]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_line_allowed_below_the_rate_and_put_on_the_copay_is_listed_at_the_gap(tmp_path, kind):
    s = _store(tmp_path, kind)
    base(s, tmp_path)
    _remits(s, tmp_path, [bill(401, svc("99213", "156.00", "0.00", "25.00", "CAS*PR*3*25.00~CAS*CO*45*131.00~"), pr="25.00")],
            "20260515")
    rows = run(s, today=TODAY)
    it = one(rows, 401)
    assert len(it) == 1 and it[0]["shortfall_cents"] == 6900 and ev(it[0])["to_patient"] == {"copay": 2500}, it
    words = " ".join([story.next_step(s.conn, it[0]["finding_id"], today=TODAY)["action"]]
                     + list(story.next_step(s.conn, it[0]["finding_id"], today=TODAY).get("steps") or []))
    assert "copay" in words, words
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_the_rate_rules_still_hold_for_a_line_on_the_patient(tmp_path, kind):
    """Allowed at the full rate on the deductible: nothing short. Below the rate by under 3 percent: no item, as for a paid
    line; by 4 percent it is listed, as a paid line is (the owner's decision of 22 Dec 2026: from 3 percent, not 5). A part
    of the allowed amount on the patient and the rest denied ($0 paid, PR-1 short of the allowed amount): not a rate
    question for this rule."""
    s = _store(tmp_path, kind)
    base(s, tmp_path)
    _remits(s, tmp_path, [
        bill(410, svc("99213", "156.00", "0.00", "94.00", "CAS*PR*1*94.00~CAS*CO*45*62.00~"), pr="94.00"),
        bill(411, svc("99213", "156.00", "0.00", "91.50", "CAS*PR*1*91.50~CAS*CO*45*64.50~"), pr="91.50"),
        bill(413, svc("99213", "156.00", "0.00", "90.00", "CAS*PR*1*90.00~CAS*CO*45*66.00~"), pr="90.00"),
        bill(412, svc("99213", "156.00", "0.00", "76.00", "CAS*PR*1*40.00~CAS*CO*45*80.00~CAS*CO*16*36.00~"), pr="40.00"),
    ], "20260515")
    rows = run(s, today=TODAY)
    for i in (410, 411, 412):
        assert not one(rows, i), (i, one(rows, i))
    assert [x["shortfall_cents"] for x in one(rows, 413)] == [400], one(rows, 413)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_line_on_the_patient_is_listed_from_a_dollar_as_a_paid_line_is(tmp_path, kind):
    """The rule changed: this line was listed at $0.50 below a $3.00 rate, for the owner had set no dollar floor for it. The owner's
    decision of 22 Dec 2026 holds for every item since: from $1 up everything is listed, and less is rounding (detect.ITEM_MIN_CENTS).
    So $1.00 below the rate is listed, on the patient or paid, and $0.50 is not; the patient's is counted with its cents."""
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, _visits(300, 25, "36415", "10.00", "3.00"), "20260415")
    _remits(s, tmp_path, [
        bill(420, svc("36415", "10.00", "0.00", "2.50", "CAS*PR*1*2.50~CAS*CO*45*7.50~"), charge="10.00", pr="2.50"),
        bill(421, svc("36415", "10.00", "2.50", "2.50", "CAS*CO*45*7.50~"), charge="10.00", paid="2.50"),
        bill(422, svc("36415", "10.00", "0.00", "2.00", "CAS*PR*1*2.00~CAS*CO*45*8.00~"), charge="10.00", pr="2.00"),
        bill(423, svc("36415", "10.00", "2.00", "2.00", "CAS*CO*45*8.00~"), charge="10.00", paid="2.00"),
    ], "20260515")
    det = detect.Detector(s, run_id="r1", today=TODAY)
    det.run()
    rows = {r["finding_id"]: r for r in map(dict, s.query("SELECT * FROM findings"))}
    assert [[r["shortfall_cents"] for r in one(rows, n)] for n in (420, 421, 422, 423)] == [[], [], [100], [100]]
    assert (det.ema_counts["under_a_dollar"], det.ema_counts["under_a_dollar_cents"]) == (1, 50)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_reprocessed_at_the_rate_by_a_reversal_and_a_new_answer_leaves_work_now(tmp_path, kind):
    """The payer reverses its answer and answers again at $94.00, all of it on the deductible: the item is no longer work."""
    s = _store(tmp_path, kind)
    base(s, tmp_path)
    _remits(s, tmp_path, [bill(430, svc("99213", "156.00", "0.00", "76.00", "CAS*PR*1*76.00~CAS*CO*45*80.00~"), pr="76.00")],
            "20260515")
    first = one(run(s, "r1", today=TODAY), 430)
    assert len(first) == 1, first
    _remits(s, tmp_path, [
        bill(430, back("99213", "156.00", "76.00", "CAS*PR*1*-76.00~CAS*CO*45*-80.00~"), status="22", charge="-156.00",
             pr="-76.00"),
        bill(430, svc("99213", "156.00", "0.00", "94.00", "CAS*PR*1*94.00~CAS*CO*45*62.00~"), pr="94.00", ctl="PC430B"),
    ], "20260610")
    rows = run(s, "r2", today="2026-06-20")
    left = [r for r in one(rows, 430) if r["work_state"] == "work_now"]
    assert not left, [(r["signal"], r["work_state"], r["state_basis"]) for r in left]
    still = [r for r in rows.values() if r["finding_id"] == first[0]["finding_id"]]
    assert all(r["work_state"] != "work_now" for r in still), [(r["work_state"], r["state_basis"]) for r in still]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_reprocessed_at_the_rate_by_a_new_answer_alone_leaves_work_now(tmp_path, kind):
    """The payer answers the line again at $94.00 with no reversal, all of it on the deductible: no longer work."""
    s = _store(tmp_path, kind)
    base(s, tmp_path)
    _remits(s, tmp_path, [bill(440, svc("99213", "156.00", "0.00", "76.00", "CAS*PR*1*76.00~CAS*CO*45*80.00~"), pr="76.00")],
            "20260515")
    first = one(run(s, "r1", today=TODAY), 440)
    assert len(first) == 1, first
    _remits(s, tmp_path, [bill(440, svc("99213", "156.00", "0.00", "94.00", "CAS*PR*1*94.00~CAS*CO*45*62.00~"), pr="94.00",
                               ctl="PC440B")], "20260610")
    rows = run(s, "r2", today="2026-06-20")
    left = [r for r in rows.values() if r["patient_control_number"] == "CB0000440C017" and r["work_state"] == "work_now"]
    assert not left, [(r["signal"], r["work_state"], r["state_basis"]) for r in left]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_reprocessed_and_paid_at_the_rate_closes_as_paid(tmp_path, kind):
    """The deductible was met later: the payer reverses and pays $94.00. The item closes on that payment."""
    s = _store(tmp_path, kind)
    base(s, tmp_path)
    _remits(s, tmp_path, [bill(450, svc("99213", "156.00", "0.00", "76.00", "CAS*PR*1*76.00~CAS*CO*45*80.00~"), pr="76.00")],
            "20260515")
    first = one(run(s, "r1", today=TODAY), 450)
    assert len(first) == 1, first
    _remits(s, tmp_path, [
        bill(450, back("99213", "156.00", "76.00", "CAS*PR*1*-76.00~CAS*CO*45*-80.00~"), status="22", charge="-156.00",
             pr="-76.00"),
        bill(450, svc("99213", "156.00", "94.00", "94.00", "CAS*CO*45*62.00~"), paid="94.00", ctl="PC450B"),
    ], "20260610")
    rows = run(s, "r2", today="2026-06-20")
    left = [r for r in rows.values() if r["patient_control_number"] == "CB0000450C017" and r["work_state"] == "work_now"]
    assert not left, [(r["signal"], r["work_state"], r["state_basis"]) for r in left]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_the_letter_asks_for_a_reprocess_with_the_cost_share_recalculated(tmp_path, kind):
    """The packet for a line on the patient asks the payer to reprocess at the expected allowed amount and recalculate the
    member's cost share, not to 'pay the difference' (the payer owes nothing more until it reprocesses)."""
    import json

    from remitwatch import appeals
    s = _store(tmp_path, kind)
    base(s, tmp_path)
    _remits(s, tmp_path, [bill(460, svc("99213", "156.00", "0.00", "76.00", "CAS*PR*1*76.00~CAS*CO*45*80.00~"), pr="76.00")],
            "20260515")
    f = one(run(s, today=TODAY), 460)[0]
    fd = dict(f, evidence=json.loads(f["evidence"]))
    letter = appeals.build_packet({"finding": fd, "remit": {}, "claim": {}, "lines": []})["letter"]
    assert "applied to the member's deductible" in letter and "recalculated" in letter, letter
    assert "pay the difference of" not in letter, letter
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_line_on_the_patient_the_payer_reversed_and_denied_is_not_rated(tmp_path, kind):
    """The payer's $76.00 answer on the deductible was reversed (claim status 22) and the claim denied for want of an
    authorization: the reversed answer is no longer the payer's word, so its rate is not asked about (before, the reversed
    answer was listed, then read as replaced by the denial at the whole $94.00, beside the denial's own item). The denial
    is the work."""
    s = _store(tmp_path, kind)
    base(s, tmp_path)
    _remits(s, tmp_path, [bill(470, svc("99213", "156.00", "0.00", "76.00", "CAS*PR*1*76.00~CAS*CO*45*80.00~"), pr="76.00")],
            "20260515")
    _remits(s, tmp_path, [
        bill(470, back("99213", "156.00", "76.00", "CAS*PR*1*-76.00~CAS*CO*45*-80.00~"), status="22", charge="-156.00",
             pr="-76.00"),
        bill(470, svc("99213", "156.00", "0.00", "0.00", "CAS*CO*197*156.00~"), status="4", ctl="PC470B"),
    ], "20260610")
    rows = run(s, today="2026-06-20")
    assert not one(rows, 470), [(r["signal"], r["work_state"], r["shortfall_cents"]) for r in one(rows, 470)]
    mine = [r for r in rows.values() if r["patient_control_number"] == "CB0000470C017"]
    assert mine and all(r["category"] != "underpayment" for r in mine), [(r["signal"], r["category"]) for r in mine]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_line_on_the_patient_reversed_and_answered_again_below_the_rate_is_one_item_at_the_new_gap(tmp_path, kind):
    """Reversed and answered again at $80.00, all of it on the deductible: one item, the new answer's $14.00, never the
    reversed answer's $18.00 beside it."""
    s = _store(tmp_path, kind)
    base(s, tmp_path)
    _remits(s, tmp_path, [bill(471, svc("99213", "156.00", "0.00", "76.00", "CAS*PR*1*76.00~CAS*CO*45*80.00~"), pr="76.00")],
            "20260515")
    _remits(s, tmp_path, [
        bill(471, back("99213", "156.00", "76.00", "CAS*PR*1*-76.00~CAS*CO*45*-80.00~"), status="22", charge="-156.00",
             pr="-76.00"),
        bill(471, svc("99213", "156.00", "0.00", "80.00", "CAS*PR*1*80.00~CAS*CO*45*76.00~"), pr="80.00", ctl="PC471B"),
    ], "20260610")
    rows = run(s, today="2026-06-20")
    it = one(rows, 471)
    assert [(r["shortfall_cents"], ev(r)["to_patient"]) for r in it] == [(1400, {"deductible": 8000})], (
        [(r["shortfall_cents"], r["work_state"], ev(r).get("to_patient")) for r in it])
    assert it[0]["work_state"] == "work_now", it[0]["state_basis"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_line_on_the_patient_answered_the_same_way_twice_with_no_reversal_is_one_item(tmp_path, kind):
    """A guard: the payer answered the line twice alike (a copy of its answer on a later remittance, no reversal): the line
    is short once, and the item stays work."""
    s = _store(tmp_path, kind)
    base(s, tmp_path)
    once = svc("99213", "156.00", "0.00", "76.00", "CAS*PR*1*76.00~CAS*CO*45*80.00~")
    _remits(s, tmp_path, [bill(472, once, pr="76.00")], "20260515")
    _remits(s, tmp_path, [bill(472, once, pr="76.00", ctl="PC472B")], "20260610")
    rows = run(s, today="2026-06-20")
    it = [r for r in one(rows, 472) if r["work_state"] == "work_now"]
    assert [r["shortfall_cents"] for r in it] == [1800], [(r["shortfall_cents"], r["work_state"]) for r in one(rows, 472)]
    s.close()


def test_a_second_procedure_on_the_patient_below_the_payers_share_says_where_the_gap_goes(tmp_path):
    """The day's 14021 at the surgery center was allowed $743.19 in full; the office's Mohs 17311 (Anthem's rate $660.00
    on 100 lines) was allowed $200.00, 30 percent, all of it on the deductible. As the day's second procedure its share was
    half, $330.00: $130.00 short (MPPR_EXCESS). The item carries the cost share the payer put it on, so its letter asks
    for a reprocess with the member's cost share recalculated and its next step says the patient or the payer owes the
    gap, as for a one-off on the patient."""
    import json

    from remitwatch import appeals
    from tests.test_plan_rates import DR, claim, many, types, visit
    from tests.test_sizes_and_rates import DOC, World, sv
    for kind in KINDS:
        (tmp_path / kind).mkdir()
        w = World(tmp_path / kind, kind)
        types(w, (DOC, "127.80", DR, 1))
        w.remit(many(100, 100, "17311", "1500.00", "660.00"), "20260301")
        mohs = claim(800, sv("17311", "1500.00", "0.00", "200.00", "1", "CAS*PR*1*200.00~CAS*CO*45*1300.00~", "20260302"),
                     "1500.00", "0.00", pat=800, dos="20260302")
        site = visit(801, "14021", "1200.00", "743.19", pat=800, dos="20260302", pos="24")
        w.remit([mohs, site], "20260410")
        w.run(today="2026-06-15")
        got = w.rows("signal = 'MPPR_EXCESS'")
        assert [(r["procedure_code"], r["shortfall_cents"]) for r in got] == [("17311", 13000)], (
            kind, [(r["signal"], r["procedure_code"], r["shortfall_cents"]) for r in w.rows()])
        f = got[0]
        assert json.loads(f["evidence"])["to_patient"] == {"deductible": 20000}, (kind, f["evidence"])
        assert "on the patient's deductible" in f["title"] and "paid at" not in f["title"], (kind, f["title"])
        n = story.next_step(w.store.conn, f["finding_id"], today="2026-06-15")
        words = " ".join([n["action"]] + list(n.get("steps") or []))
        assert "deductible" in words, (kind, words)
        letter = appeals.build_packet({"finding": dict(f, evidence=json.loads(f["evidence"])), "remit": {}, "claim": {},
                                       "lines": []})["letter"]
        assert "recalculated" in letter and "pay the difference of" not in letter, (kind, letter)
        w.store.close()


def test_a_second_procedure_on_the_same_claim_on_the_patient_says_where_the_gap_goes(tmp_path):
    """One claim of two procedures: 11642 allowed its usual $250.00 (paid), and the biopsy 11102 (usual $100.00 on 25
    lines) allowed $20.00 as the second procedure, all of it on the deductible. Standard policy allows a second procedure
    half its rate, $50.00: $30.00 short (MPPR_EXCESS, the claim's own day). The item says the allowed amount went to the
    patient's deductible and carries that cost share, so its letter asks for a reprocess with the member's cost share
    recalculated, never for the payer to pay the difference."""
    import json

    from remitwatch import appeals
    from tests.test_plan_rates import DR, claim, many, types
    from tests.test_sizes_and_rates import DOC, World, sv
    for kind in KINDS:
        (tmp_path / kind).mkdir()
        w = World(tmp_path / kind, kind)
        types(w, (DOC, "127.80", DR, 1))
        w.remit(many(100, 25, "11102", "150.00", "100.00") + many(200, 25, "11642", "400.00", "250.00"), "20260301")
        two = claim(900, sv("11642", "400.00", "250.00", "250.00", "1", "CAS*CO*45*150.00~", "20260302")
                    + sv("11102", "150.00", "0.00", "20.00", "1", "CAS*PR*1*20.00~CAS*CO*45*130.00~", "20260302"),
                    "550.00", "250.00", pat=900, dos="20260302")
        w.remit([two], "20260410")
        w.run(today="2026-06-15")
        got = w.rows("signal = 'MPPR_EXCESS'")
        assert [(r["procedure_code"], r["shortfall_cents"]) for r in got] == [("11102", 3000)], (
            kind, [(r["signal"], r["procedure_code"], r["shortfall_cents"]) for r in w.rows()])
        f = got[0]
        assert json.loads(f["evidence"])["to_patient"] == {"deductible": 2000}, (kind, f["evidence"])
        assert "on the patient's deductible" in f["title"] and "paid at" not in f["title"], (kind, f["title"])
        n = story.next_step(w.store.conn, f["finding_id"], today="2026-06-15")
        words = " ".join([n["action"]] + list(n.get("steps") or []))
        assert "deductible" in words, (kind, words)
        letter = appeals.build_packet({"finding": dict(f, evidence=json.loads(f["evidence"])), "remit": {}, "claim": {},
                                       "lines": []})["letter"]
        assert "recalculated" in letter and "pay the difference of" not in letter, (kind, letter)
        w.store.close()
