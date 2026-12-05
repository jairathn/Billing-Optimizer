"""An independent check of build 1 and build 2 (5 Dec 2026): lines the payer allowed below its own rate and put wholly on the patient (PR-1, 2, 3),
and the owner's E/M-25 item on a thin rate. Each test names a problem found and fails for that reason with the rule switched on (README.md beside this file).

Invented data only (claim ids CB<n>C017, members M<n>, the builders of tests/test_rate_to_patient.py, tests/test_plan_rates.py,
tests/test_sizes_and_rates.py and tests/test_guard_jlm.py); both store kinds wherever the code runs on both."""
from __future__ import annotations

import json

import pytest

from remitwatch import appeals, detect, story
from tests.test_837_sends import _remits
from tests.test_features import NPI, svc
from tests.test_guard_jlm import KINDS, _store, _visits, by_signal, ev, run
from tests.test_rate_to_patient import base, bill, one

TODAY = "2026-06-01"


@pytest.fixture(autouse=True)
def _rule_on(monkeypatch):
    """The rule is held in the release (detect.ON_PATIENT_RATE); these tests check it switched on."""
    monkeypatch.setattr(detect, "ON_PATIENT_RATE", True)
ON_DEDUCTIBLE = "CAS*PR*1*76.00~CAS*CO*45*80.00~"          # a 99213 allowed $76.00, all of it on the deductible


def mine(rows: dict, i: int) -> list[dict]:
    return [r for r in rows.values() if r["patient_control_number"] == f"CB{i:07d}C017"]


def work_now(rows: dict, i: int) -> list[dict]:
    return [r for r in mine(rows, i) if r["category"] == "underpayment" and r["work_state"] == "work_now"]


def show(rows: list[dict]) -> list:
    return [(r["signal"], r["payer_group"], r["work_state"], r["shortfall_cents"], r.get("recovered_cents"), r["state_basis"])
            for r in rows]


def claim_of(i: int, lines: str, status: str = "1", paid: str = "0.00", pr: str = "0.00", ctl: str | None = None,
             cfi: str = "12", plan: str = "PPO") -> str:
    """bill() of tests/test_rate_to_patient.py with a chosen claim filing indicator and product (REF*CE)."""
    return (f"CLP*CB{i:07d}C017*{status}*156.00*{paid}*{pr}*{cfi}*{ctl or f'PC{i}'}*11~NM1*QC*1*SAMPLE*PAT****MI*M{i:08d}~"
            f"NM1*82*2*TEST PROVIDER*****XX*{NPI}~REF*CE*{plan}~DTM*232*20260401~{lines}")


def letter_of(f: dict) -> str:
    return appeals.build_packet({"finding": dict(f, evidence=json.loads(f["evidence"])), "remit": {}, "claim": {}, "lines": []})["letter"]


# ============================================================================================ money and items (high)
@pytest.mark.parametrize("kind", KINDS)
def test_a_later_answer_paying_the_same_allowed_amount_is_no_recovery_of_the_gap(tmp_path, kind):
    """The payer answers the line again at the same $76.00 and pays it (deductible met): none of the $18.00 gap came in, so no recovery is counted and the gap is listed once."""
    s = _store(tmp_path, kind)
    base(s, tmp_path)
    _remits(s, tmp_path, [bill(600, svc("99213", "156.00", "0.00", "76.00", ON_DEDUCTIBLE), pr="76.00")], "20260515")
    assert len(one(run(s, "r1", today=TODAY), 600)) == 1
    _remits(s, tmp_path, [bill(600, svc("99213", "156.00", "76.00", "76.00", "CAS*CO*45*80.00~"), paid="76.00", ctl="PC600B")],
            "20260610")
    rows = run(s, "r2", today="2026-06-20")
    assert sum(r.get("recovered_cents") or 0 for r in mine(rows, 600)) == 0, show(mine(rows, 600))
    assert sum(r["shortfall_cents"] for r in work_now(rows, 600)) == 1800, show(mine(rows, 600))
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_second_payers_answer_on_the_first_payers_leftover_deductible_is_not_an_underpayment(tmp_path, kind):
    """A second payer (claim status 1, OA-23 on its line) that allowed the $76.00 the primary left and put it on its deductible did not allow a service below its rate: no underpayment item, and never one of $76.00."""
    s = _store(tmp_path, kind)
    base(s, tmp_path)                                                       # Anthem's 99213: $94.00
    _remits(s, tmp_path, _visits(1000, 25, "99213", "156.00", "94.00"), "20260415", payer="AETNA", payer_id="60054")
    _remits(s, tmp_path, [bill(610, svc("99213", "156.00", "18.00", "94.00", "CAS*PR*1*76.00~CAS*CO*45*62.00~"), paid="18.00",
                               pr="76.00")], "20260515")
    _remits(s, tmp_path, [bill(610, svc("99213", "156.00", "0.00", "76.00", "CAS*OA*23*18.00~CAS*PR*1*76.00~CAS*CO*45*62.00~"),
                               pr="76.00", ctl="PC610S")], "20260601", payer="AETNA", payer_id="60054")
    rows = run(s, today="2026-06-20")
    assert not [r for r in mine(rows, 610) if r["category"] == "underpayment"], show(mine(rows, 610))
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_product_whose_lines_all_go_to_the_deductible_is_not_listed_line_by_line(tmp_path, kind):
    """A product that allows 99213 $76.00 on 12 lines, all on the deductible, pays a rate of its own: no 12 one-off underpayments (paid lines at that amount make one routine-rate review)."""
    s = _store(tmp_path, kind)
    base(s, tmp_path)                                                       # the payer's other product: $94.00 on 25 lines
    _remits(s, tmp_path, [claim_of(700 + k, svc("99213", "156.00", "0.00", "76.00", ON_DEDUCTIBLE), pr="76.00", plan="HDHP")
                          for k in range(12)], "20260515")
    rows = run(s, today=TODAY)
    ones = [r for k in range(12) for r in mine(rows, 700 + k) if r["signal"] == "UNDERPAID_VS_OWN_RATE"]
    assert not ones, (len(ones), sum(r["shortfall_cents"] for r in ones))
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_capitated_visit_with_the_copay_as_its_allowed_amount_is_not_an_underpayment(tmp_path, kind):
    """An HMO visit covered under capitation (CO-24) whose allowed amount is the $25.00 copay (PR-3) is not a rate the payer owes $69.00 of: no underpayment item."""
    s = _store(tmp_path, kind)
    base(s, tmp_path)
    _remits(s, tmp_path, [claim_of(620, svc("99213", "156.00", "0.00", "25.00", "CAS*CO*24*131.00~CAS*PR*3*25.00~"), pr="25.00",
                                   cfi="HM", plan="HMO")], "20260515")
    rows = run(s, today=TODAY)
    assert not [r for r in mine(rows, 620) if r["category"] == "underpayment"], show(mine(rows, 620))
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_later_answer_with_the_same_allowed_amount_split_another_way_is_one_item(tmp_path, kind):
    """Answered again at the same $76.00 with the cost share split otherwise ($50.00 deductible, $26.00 coinsurance), no reversal: the service is $18.00 short once, one item."""
    s = _store(tmp_path, kind)
    base(s, tmp_path)
    _remits(s, tmp_path, [bill(630, svc("99213", "156.00", "0.00", "76.00", ON_DEDUCTIBLE), pr="76.00")], "20260515")
    _remits(s, tmp_path, [bill(630, svc("99213", "156.00", "0.00", "76.00", "CAS*PR*1*50.00~CAS*PR*2*26.00~CAS*CO*45*80.00~"),
                               pr="76.00", ctl="PC630B")], "20260610")
    rows = run(s, today="2026-06-20")
    assert [r["shortfall_cents"] for r in work_now(rows, 630)] == [1800], show(mine(rows, 630))
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_copy_of_the_answer_to_a_line_a_person_appealed_is_not_a_second_item(tmp_path, kind):
    """A person appealed the $18.00 item; the payer answered the claim again alike (no reversal): the worked item carries the answer, and no second $18.00 item is listed beside it."""
    s = _store(tmp_path, kind)
    base(s, tmp_path)
    once = svc("99213", "156.00", "0.00", "76.00", ON_DEDUCTIBLE)
    _remits(s, tmp_path, [bill(640, once, pr="76.00")], "20260515")
    first = one(run(s, "r1", today=TODAY), 640)
    assert len(first) == 1
    s.conn.execute("UPDATE findings SET status='appealed', appealed_at='2026-05-20T10:00:00', status_changed_at='2026-05-20T10:00:00' "
                   "WHERE finding_id=?", (first[0]["finding_id"],))
    s.conn.commit()
    _remits(s, tmp_path, [bill(640, once, pr="76.00", ctl="PC640B")], "20260610")
    rows = run(s, "r2", today="2026-06-20")
    assert [r["finding_id"] for r in work_now(rows, 640)] == [first[0]["finding_id"]], show(mine(rows, 640))
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_multiple_procedure_item_a_person_appealed_stays_listed_when_the_payer_answers_again(tmp_path, kind):
    """A person appealed the $30.00 MPPR_EXCESS item of a biopsy on the deductible; the payer reversed the claim and answered it again alike: the appealed item stays on the list, never a stale row beside a fresh unworked one."""
    from tests.test_plan_rates import DR, claim, many, types
    from tests.test_sizes_and_rates import DOC, World, sv
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(many(100, 25, "11102", "150.00", "100.00") + many(200, 25, "11642", "400.00", "250.00"), "20260301")
    lines = (sv("11642", "400.00", "250.00", "250.00", "1", "CAS*CO*45*150.00~", "20260302")
             + sv("11102", "150.00", "0.00", "20.00", "1", "CAS*PR*1*20.00~CAS*CO*45*130.00~", "20260302"))
    w.remit([claim(900, lines, "550.00", "250.00", pat=900, dos="20260302")], "20260410")
    w.run(today="2026-06-15")
    got = w.rows("signal = 'MPPR_EXCESS'")
    assert len(got) == 1
    fid = got[0]["finding_id"]
    w.store.conn.execute("UPDATE findings SET status='appealed', appealed_at='2026-06-16T10:00:00', "
                         "status_changed_at='2026-06-16T10:00:00' WHERE finding_id=?", (fid,))
    w.store.conn.commit()
    rev = ("SVC*HC:11642*-400.00*-250.00**-1~DTM*472*20260302~CAS*CO*45*-150.00~AMT*B6*-250.00~"
           "SVC*HC:11102*-150.00*0.00**-1~DTM*472*20260302~CAS*PR*1*-20.00~CAS*CO*45*-130.00~AMT*B6*-20.00~")
    w.remit([claim(900, rev, "-550.00", "-250.00", pat=900, dos="20260302", status="22"),
             claim(900, lines, "550.00", "250.00", pat=900, dos="20260302")], "20260701")
    w.run(today="2026-07-10")
    row = dict(w.store.query("SELECT status, COALESCE(stale, 0) AS stale, work_state FROM findings WHERE finding_id=?", (fid,))[0])
    w.store.close()
    assert row["stale"] == 0, row


@pytest.mark.parametrize("kind", KINDS)
def test_halved_visits_on_the_deductible_count_in_the_payers_share_of_such_visits(tmp_path, kind):
    """Ambetter halved 3 of its 9 visits with 25 beside 17000 (the 3 on the deductible, 6 paid in full): 33 percent is under the 40 percent of a routine cut, so no owner's question ('3 of 6')."""
    from tests.test_guard_jlm import claim as gclaim
    s = _store(tmp_path, kind)
    proc = svc("17000", "61.33", "40.00", "40.00", "CAS*CO*45*21.33~")
    proc_pt = svc("17000", "61.33", "0.00", "40.00", "CAS*CO*45*21.33~CAS*PR*1*40.00~")
    full = [gclaim(500 + k, svc("99214", "150.00", "108.63", "108.63", "CAS*CO*45*41.37~", mods="25") + proc) for k in range(6)]
    cut = [gclaim(400 + k, svc("99214", "150.00", "0.00", "54.32", "CAS*CO*45*95.68~CAS*PR*1*54.32~", mods="25") + proc_pt)
           for k in range(3)]
    _remits(s, tmp_path, _visits(300, 25, "99214", "150.00", "108.63") + full + cut, "20260515", payer="AMBETTER", payer_id="68069")
    rows = run(s, today=TODAY)
    pol = by_signal(rows, "EM25_REDUCTION_POLICY")
    assert not pol, [(p["title"], ev(p)["halved_of_visits_by_code"]) for p in pol]
    s.close()


# ===================================================================================================== words (medium)
@pytest.mark.parametrize("kind", KINDS)
def test_the_letter_for_a_line_on_the_patient_never_asks_the_payer_to_pay_the_difference(tmp_path, kind):
    """The letter for a line paid $0 with all of it on the deductible asks for a reprocess only: never 'pay the difference' in its body, never 'paid at' a share."""
    from tests.test_plan_rates import DR, claim, many, types
    from tests.test_sizes_and_rates import DOC, World, sv
    s = _store(tmp_path, kind)
    base(s, tmp_path)
    _remits(s, tmp_path, [bill(650, svc("99213", "156.00", "0.00", "76.00", ON_DEDUCTIBLE), pr="76.00")], "20260515")
    letter = letter_of(one(run(s, today=TODAY), 650)[0])
    s.close()
    assert "pay the difference" not in letter, letter[letter.find("CPT"):][:700]
    (tmp_path / "w").mkdir()
    w = World(tmp_path / "w", kind)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(many(100, 25, "11102", "150.00", "100.00") + many(200, 25, "11642", "400.00", "250.00"), "20260301")
    w.remit([claim(900, sv("11642", "400.00", "250.00", "250.00", "1", "CAS*CO*45*150.00~", "20260302")
                   + sv("11102", "150.00", "0.00", "20.00", "1", "CAS*PR*1*20.00~CAS*CO*45*130.00~", "20260302"),
                   "550.00", "250.00", pat=900, dos="20260302")], "20260410")
    w.run(today="2026-06-15")
    got = w.rows("signal = 'MPPR_EXCESS'")
    assert len(got) == 1
    mppr = letter_of(got[0])
    w.store.close()
    assert "paid at" not in mppr and "pay the difference" not in mppr, mppr[mppr.find("CPT"):][:900]


@pytest.mark.parametrize("kind", KINDS)
def test_an_add_on_cut_by_59_on_the_patient_carries_the_cost_share(tmp_path, kind):
    """An add-on (11103) cut by CO-59 with the rest of its allowed amount on the deductible is listed as on the patient: to_patient in its evidence, its title says so, its letter asks for a reprocess."""
    from tests.test_plan_rates import DR, claim, many, types
    from tests.test_sizes_and_rates import DOC, World, sv
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(many(100, 25, "11102", "150.00", "100.00") + many(300, 25, "11103", "60.00", "40.00"), "20260301")
    w.remit([claim(910, sv("11102", "150.00", "100.00", "100.00", "1", "CAS*CO*45*50.00~", "20260302")
                   + sv("11103", "60.00", "0.00", "20.00", "1", "CAS*CO*59*20.00~CAS*PR*1*20.00~CAS*CO*45*20.00~", "20260302"),
                   "210.00", "100.00", pat=910, dos="20260302")], "20260410")
    w.run(today="2026-06-15")
    got = w.rows("signal = 'MPPR_EXCESS'")
    assert [r["procedure_code"] for r in got] == ["11103"], [(r["signal"], r["procedure_code"]) for r in w.rows()]
    f = got[0]
    ok = (json.loads(f["evidence"]).get("to_patient"), "deductible" in f["title"], "pay the difference of" in letter_of(f))
    w.store.close()
    assert ok == ({"deductible": 2000}, True, False), (ok, f["title"])


@pytest.mark.parametrize("kind", KINDS)
def test_the_highest_valued_procedure_of_a_split_day_on_the_patient_says_so_in_its_title(tmp_path, kind):
    """The day's Mohs cut as a second procedure, all of its $292.56 on the deductible: its title says the allowed amount is on the patient's deductible, as a one-off's does."""
    from tests.test_plan_rates import DR, claim, many, types, visit
    from tests.test_sizes_and_rates import DOC, World, sv
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    hum = dict(payer="HUMANA", payer_id="HUMTEST")
    w.remit(many(100, 25, "17311", "900.00", "585.12", cfi="16") + many(200, 6, "14040", "1500.00", "491.64", cfi="16", pos="24"),
            "20260301", **hum)
    mohs = claim(800, sv("17311", "900.00", "0.00", "292.56", "1", "CAS*PR*1*292.56~CAS*CO*45*607.44~", "20260302"),
                 "900.00", "0.00", pat=800, cfi="16", dos="20260302")
    w.remit([mohs, visit(801, "14040", "1800.00", "245.82", cfi="16", pat=800, dos="20260302", pos="24")], "20260410", **hum)
    w.run(today="2026-06-15")
    got = [(r["procedure_code"], r["ev"].get("to_patient"), r["title"]) for r in w.rows("category='underpayment'")]
    w.store.close()
    assert len(got) == 1 and got[0][1] == {"deductible": 29256}, got
    assert "on the patient's deductible" in got[0][2], got[0][2]


@pytest.mark.parametrize("kind", KINDS)
def test_a_visit_on_the_deductible_allowed_at_a_lower_levels_rate_is_a_downcode_as_a_paid_one_is(tmp_path, kind):
    """A 99213 allowed exactly the payer's 99212 rate ($60.00), all of it on the deductible, is the same level cut a paid one is (DOWNCODE_RATE, appealed with the note), never a rate reprocess request."""
    s = _store(tmp_path, kind)
    base(s, tmp_path)                                                       # 99213: $94.00
    _remits(s, tmp_path, _visits(1100, 25, "99212", "120.00", "60.00"), "20260415")
    _remits(s, tmp_path, [bill(670, svc("99213", "156.00", "60.00", "60.00", "CAS*CO*45*96.00~"), paid="60.00"),
                          bill(671, svc("99213", "156.00", "0.00", "60.00", "CAS*PR*1*60.00~CAS*CO*45*96.00~"), pr="60.00")],
            "20260515")
    rows = run(s, today=TODAY)
    got = {i: [r["signal"] for r in mine(rows, i)] for i in (670, 671)}
    s.close()
    assert got == {670: ["DOWNCODE_RATE"], 671: ["DOWNCODE_RATE"]}, got


@pytest.mark.parametrize("kind", KINDS)
def test_the_verdict_of_a_line_paid_nothing_does_not_say_paid_short(tmp_path, kind):
    """The drawer's verdict for a line the payer paid $0 on, all of its allowed amount on the deductible, says so; it does not call the line 'Paid short'."""
    s = _store(tmp_path, kind)
    base(s, tmp_path)
    _remits(s, tmp_path, [bill(660, svc("99213", "156.00", "0.00", "76.00", ON_DEDUCTIBLE), pr="76.00")], "20260515")
    f = one(run(s, today=TODAY), 660)[0]
    sentence = story.explain(s.conn, f["finding_id"], today=TODAY)["verdict"]["sentence"]
    s.close()
    assert not sentence.startswith("Paid short") and "deductible" in sentence, sentence
