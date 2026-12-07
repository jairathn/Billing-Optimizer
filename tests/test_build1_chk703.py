"""Build 1 against the independent check of 5 Dec 2026 (plans/review_tests/chk703_2026-12-05/README.md).

Build 1 is the owner's rule of 5 Dec: a line the payer allowed below its own rate, with all of the allowed amount on the
patient's deductible, coinsurance or copay (paid $0), is listed at the gap. The check found seven high and six medium
problems with the rule switched on; each test below is one of them (its number in the README), copied from the check's
rt_chk703.py, and some carry a guard of their own:

 1. a later answer paying the same allowed amount is no recovery of the gap, also on an item a person appealed;
 2. a second payer's answer on the first payer's leftover deductible is no underpayment;
 3. a plan whose lines all go to the deductible is not listed line by line (the plan rule);
 4. a capitated visit (CO-24, the copay as its allowed amount) is no underpayment;
 5. the same allowed amount split another way between deductible and coinsurance is one item;
 6. a copy of the payer's answer after a person's appeal is no second, unworked item;
 7. a multiple-procedure item a person appealed stays listed when the payer answers again, with no fresh item beside it;
 8. visits on the deductible count in the payer's share of halved visits (the owner's E/M-25 question);
 9. the letter for a line on the patient never asks the payer to pay the difference, nor says "paid at";
10. an add-on cut by CO-59 on the patient carries the cost share;
11. the rebuilt titles (a split day's highest-valued procedure, the same claim's, a facility rate's, a cut day's) keep the
    words;
12. the drawer's verdict for a line paid $0 does not say "Paid short";
13. a visit on the deductible allowed exactly a lower level's rate is a downcode, as a paid one is.

The rule is switched on for every test here (detect.ON_PATIENT_RATE), whatever the release holds. Invented data only
(claim ids CB<n>C017, members M<n>, the builders of tests/test_rate_to_patient.py, tests/test_plan_rates.py,
tests/test_sizes_and_rates.py and tests/test_guard_jlm.py); each test runs on the server's file store and on the compact
in-memory image the serverless cycle analyses."""
from __future__ import annotations

import json

import pytest

from remitwatch import appeals, detect, story
from tests.test_837_sends import _remits
from tests.test_features import NPI, svc
from tests.test_guard_jlm import KINDS, _store, _visits, by_signal, ev, run
from tests.test_rate_to_patient import base, bill, one

TODAY = "2026-06-01"
ON_DEDUCTIBLE = "CAS*PR*1*76.00~CAS*CO*45*80.00~"          # a 99213 allowed $76.00, all of it on the deductible


@pytest.fixture(autouse=True)
def _rule_on(monkeypatch):
    """These tests check the rule switched on, whatever the release holds."""
    monkeypatch.setattr(detect, "ON_PATIENT_RATE", True)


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


def appeal(conn, fid: str, day: str) -> None:
    """A person marked the item sent (appealed) on `day`."""
    conn.execute("UPDATE findings SET status='appealed', appealed_at=?, status_changed_at=? WHERE finding_id=?",
                 (f"{day}T10:00:00", f"{day}T10:00:00", fid))
    conn.commit()


def biopsy_day(w) -> tuple[str, str]:
    """Anthem's 11102 $100.00 and 11642 $250.00 (25 lines each), and the claim of one day: 11642 paid its usual $250.00,
    the biopsy 11102 second, allowed $20.00, all of it on the deductible (the second procedure's share is $50.00)."""
    from tests.test_plan_rates import DR, claim, many, types
    from tests.test_sizes_and_rates import DOC, sv
    types(w, (DOC, "127.80", DR, 1))
    w.remit(many(100, 25, "11102", "150.00", "100.00") + many(200, 25, "11642", "400.00", "250.00"), "20260301")
    lines = (sv("11642", "400.00", "250.00", "250.00", "1", "CAS*CO*45*150.00~", "20260302")
             + sv("11102", "150.00", "0.00", "20.00", "1", "CAS*PR*1*20.00~CAS*CO*45*130.00~", "20260302"))
    return lines, claim(900, lines, "550.00", "250.00", pat=900, dos="20260302")


# ============================================================================================ money and items (high)
@pytest.mark.parametrize("kind", KINDS)
def test_1_a_later_answer_paying_the_same_allowed_amount_is_no_recovery_of_the_gap(tmp_path, kind):
    """The payer answers the line again at the same $76.00 and pays it (deductible met): none of the $18.00 gap came in, so
    no recovery is counted and the gap is listed once (on the payer's newer answer)."""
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
def test_1_a_person_appealed_item_answered_again_at_the_same_amount_and_paid_is_no_recovery(tmp_path, kind):
    """A person appealed the $18.00 item; the payer answered again at the same $76.00 and paid it. The person's item stays
    with their work (a later answer never replaces it), the payment is no recovery of the gap (it paid the amount it
    had allowed, not the gap: archive_rules.units_split no longer reads it as the denied unit's payment, and the item's
    state no longer tells the person to mark it Paid), and no second $18.00 item is listed for the newer answer."""
    s = _store(tmp_path, kind)
    base(s, tmp_path)
    _remits(s, tmp_path, [bill(605, svc("99213", "156.00", "0.00", "76.00", ON_DEDUCTIBLE), pr="76.00")], "20260515")
    first = one(run(s, "r1", today=TODAY), 605)
    assert len(first) == 1
    appeal(s.conn, first[0]["finding_id"], "2026-05-20")
    _remits(s, tmp_path, [bill(605, svc("99213", "156.00", "76.00", "76.00", "CAS*CO*45*80.00~"), paid="76.00", ctl="PC605B")],
            "20260610")
    rows = run(s, "r2", today="2026-06-20")
    assert [r["finding_id"] for r in mine(rows, 605) if r["category"] == "underpayment"] == [first[0]["finding_id"]], show(mine(rows, 605))
    assert sum(r.get("recovered_cents") or 0 for r in mine(rows, 605)) == 0, show(mine(rows, 605))
    kept = rows[first[0]["finding_id"]]
    assert (kept["status"], kept["work_state"], kept["shortfall_cents"]) == ("appealed", "work_now", 1800), show([kept])
    assert "mark it Paid" not in kept["state_basis"] and "Paid again" not in kept["state_basis"], kept["state_basis"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("later", ["paid", "on_patient"])
def test_1_5_a_later_answer_still_below_the_rate_is_one_item_at_its_own_gap(tmp_path, kind, later):
    """A guard found with the rule on (the family of problems 1 and 5): the payer answers the line again, no reversal, at
    $80.00, paid or again all of it on the deductible. The newer answer carries the gap: one item, $14.00, never the first
    answer's item beside it (partly topped up to the same $14.00), never a possible overpayment the payer did not make (the
    first answer paid $0), and nothing recovered."""
    s = _store(tmp_path, kind)
    base(s, tmp_path)
    _remits(s, tmp_path, [bill(606, svc("99213", "156.00", "0.00", "76.00", ON_DEDUCTIBLE), pr="76.00")], "20260515")
    first = one(run(s, "r1", today=TODAY), 606)
    assert len(first) == 1
    again = (bill(606, svc("99213", "156.00", "80.00", "80.00", "CAS*CO*45*76.00~"), paid="80.00", ctl="PC606B") if later == "paid" else
             bill(606, svc("99213", "156.00", "0.00", "80.00", "CAS*PR*1*80.00~CAS*CO*45*76.00~"), pr="80.00", ctl="PC606B"))
    _remits(s, tmp_path, [again], "20260610")
    rows = run(s, "r2", today="2026-06-20")
    listed = [r for r in mine(rows, 606) if r["category"] == "underpayment"]
    assert [(r["shortfall_cents"], r["work_state"]) for r in listed] == [(1400, "work_now")], show(mine(rows, 606))
    assert first[0]["finding_id"] not in rows and not ev(listed[0]).get("archive_rule"), show(listed)
    assert sum(r.get("recovered_cents") or 0 for r in mine(rows, 606)) == 0, show(mine(rows, 606))
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_1_a_later_answer_paying_the_usual_rate_closes_the_item_with_the_gap_recovered(tmp_path, kind):
    """A guard found with the rule on: the payer answers the line again, no reversal, and pays its usual $94.00. The $18.00
    gap came in: the item closes as paid, $18.00 recovered, never read as a possible overpayment of $76.00 (the first
    answer paid $0, so only one payment stands)."""
    s = _store(tmp_path, kind)
    base(s, tmp_path)
    _remits(s, tmp_path, [bill(607, svc("99213", "156.00", "0.00", "76.00", ON_DEDUCTIBLE), pr="76.00")], "20260515")
    first = one(run(s, "r1", today=TODAY), 607)
    assert len(first) == 1
    _remits(s, tmp_path, [bill(607, svc("99213", "156.00", "94.00", "94.00", "CAS*CO*45*62.00~"), paid="94.00", ctl="PC607B")],
            "20260610")
    rows = run(s, "r2", today="2026-06-20")
    f = rows[first[0]["finding_id"]]
    assert (f["work_state"], f["recovered_cents"]) == ("done", 1800), show([f])
    assert "overpaid" not in json.dumps(ev(f).get("archive_rule") or {}), ev(f).get("archive_rule")
    assert not [r for r in work_now(rows, 607)], show(mine(rows, 607))
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_1_a_person_appealed_item_answered_again_below_the_rate_and_paid_is_partly_topped_up(tmp_path, kind):
    """A guard: a person appealed the $18.00 item; the payer answered again at $80.00 and paid it. The person's item keeps
    the gap left, $14.00, and is never read as a possible overpayment of the $80.00 (the first answer paid $0)."""
    s = _store(tmp_path, kind)
    base(s, tmp_path)
    _remits(s, tmp_path, [bill(608, svc("99213", "156.00", "0.00", "76.00", ON_DEDUCTIBLE), pr="76.00")], "20260515")
    first = one(run(s, "r1", today=TODAY), 608)
    appeal(s.conn, first[0]["finding_id"], "2026-05-20")
    _remits(s, tmp_path, [bill(608, svc("99213", "156.00", "80.00", "80.00", "CAS*CO*45*76.00~"), paid="80.00", ctl="PC608B")],
            "20260610")
    rows = run(s, "r2", today="2026-06-20")
    assert [r["finding_id"] for r in mine(rows, 608) if r["category"] == "underpayment"] == [first[0]["finding_id"]], show(mine(rows, 608))
    f = rows[first[0]["finding_id"]]
    rule = ev(f).get("archive_rule") or {}
    assert (rule.get("reclass"), f["shortfall_cents"], f["status"]) == ("partly_topped_up", 1400, "appealed"), (rule, show([f]))
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_2_a_second_payers_answer_on_the_first_payers_leftover_deductible_is_not_an_underpayment(tmp_path, kind):
    """A second payer (claim status 1, OA-23 on its line) that allowed the $76.00 the primary left and put it on its
    deductible did not allow a service below its rate: no underpayment item, and never one of $76.00."""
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
def test_3_a_product_whose_lines_all_go_to_the_deductible_is_not_listed_line_by_line(tmp_path, kind):
    """A product that allows 99213 $76.00 on 12 lines, all on the deductible, pays a rate of its own: no 12 one-off
    underpayments (the plan rule, detect._plan_amount_repeats)."""
    s = _store(tmp_path, kind)
    base(s, tmp_path)                                                       # the payer's other product: $94.00 on 25 lines
    _remits(s, tmp_path, [claim_of(700 + k, svc("99213", "156.00", "0.00", "76.00", ON_DEDUCTIBLE), pr="76.00", plan="HDHP")
                          for k in range(12)], "20260515")
    rows = run(s, today=TODAY)
    ones = [r for k in range(12) for r in mine(rows, 700 + k) if r["signal"] == "UNDERPAID_VS_OWN_RATE"]
    assert not ones, (len(ones), sum(r["shortfall_cents"] for r in ones))
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_4_a_capitated_visit_with_the_copay_as_its_allowed_amount_is_not_an_underpayment(tmp_path, kind):
    """An HMO visit covered under capitation (CO-24) whose allowed amount is the $25.00 copay (PR-3) is not a rate the payer
    owes $69.00 of: no underpayment item. A line with any reason beside the payer's pricing and the cost share is not
    read as allowed below the rate (detect._to_patient reads it the same way)."""
    s = _store(tmp_path, kind)
    base(s, tmp_path)
    _remits(s, tmp_path, [claim_of(620, svc("99213", "156.00", "0.00", "25.00", "CAS*CO*24*131.00~CAS*PR*3*25.00~"), pr="25.00",
                                   cfi="HM", plan="HMO")], "20260515")
    rows = run(s, today=TODAY)
    assert not [r for r in mine(rows, 620) if r["category"] == "underpayment"], show(mine(rows, 620))
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_5_a_later_answer_with_the_same_allowed_amount_split_another_way_is_one_item(tmp_path, kind):
    """Answered again at the same $76.00 with the cost share split otherwise ($50.00 deductible, $26.00 coinsurance), no
    reversal: the service is $18.00 short once, one item."""
    s = _store(tmp_path, kind)
    base(s, tmp_path)
    _remits(s, tmp_path, [bill(630, svc("99213", "156.00", "0.00", "76.00", ON_DEDUCTIBLE), pr="76.00")], "20260515")
    _remits(s, tmp_path, [bill(630, svc("99213", "156.00", "0.00", "76.00", "CAS*PR*1*50.00~CAS*PR*2*26.00~CAS*CO*45*80.00~"),
                               pr="76.00", ctl="PC630B")], "20260610")
    rows = run(s, today="2026-06-20")
    assert [r["shortfall_cents"] for r in work_now(rows, 630)] == [1800], show(mine(rows, 630))
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_6_a_copy_of_the_answer_to_a_line_a_person_appealed_is_not_a_second_item(tmp_path, kind):
    """A person appealed the $18.00 item; the payer answered the claim again alike (no reversal): the worked item carries
    the answer, and no second $18.00 item is listed beside it."""
    s = _store(tmp_path, kind)
    base(s, tmp_path)
    once = svc("99213", "156.00", "0.00", "76.00", ON_DEDUCTIBLE)
    _remits(s, tmp_path, [bill(640, once, pr="76.00")], "20260515")
    first = one(run(s, "r1", today=TODAY), 640)
    assert len(first) == 1
    appeal(s.conn, first[0]["finding_id"], "2026-05-20")
    _remits(s, tmp_path, [bill(640, once, pr="76.00", ctl="PC640B")], "20260610")
    rows = run(s, "r2", today="2026-06-20")
    assert [r["finding_id"] for r in work_now(rows, 640)] == [first[0]["finding_id"]], show(mine(rows, 640))
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_7_a_multiple_procedure_item_a_person_appealed_stays_listed_when_the_payer_answers_again(tmp_path, kind):
    """A person appealed the $30.00 MPPR_EXCESS item of a biopsy on the deductible; the payer reversed the claim and
    answered it again alike: the appealed item stays on the list, never a stale row beside a fresh unworked one."""
    from tests.test_plan_rates import claim
    from tests.test_sizes_and_rates import World
    w = World(tmp_path, kind)
    lines, day = biopsy_day(w)
    w.remit([day], "20260410")
    w.run(today="2026-06-15")
    got = w.rows("signal = 'MPPR_EXCESS'")
    assert len(got) == 1
    fid = got[0]["finding_id"]
    appeal(w.store.conn, fid, "2026-06-16")
    rev = ("SVC*HC:11642*-400.00*-250.00**-1~DTM*472*20260302~CAS*CO*45*-150.00~AMT*B6*-250.00~"
           "SVC*HC:11102*-150.00*0.00**-1~DTM*472*20260302~CAS*PR*1*-20.00~CAS*CO*45*-130.00~AMT*B6*-20.00~")
    w.remit([claim(900, rev, "-550.00", "-250.00", pat=900, dos="20260302", status="22"),
             claim(900, lines, "550.00", "250.00", pat=900, dos="20260302")], "20260701")
    w.run(today="2026-07-10")
    row = dict(w.store.query("SELECT status, COALESCE(stale, 0) AS stale, work_state FROM findings WHERE finding_id=?", (fid,))[0])
    fresh = [(r["signal"], r["shortfall_cents"], r["status"]) for r in w.rows("category = 'underpayment'") if r["finding_id"] != fid]
    w.store.close()
    assert row["stale"] == 0 and row["status"] == "appealed", row
    assert not fresh, fresh


@pytest.mark.parametrize("kind", KINDS)
def test_8_halved_visits_on_the_deductible_count_in_the_payers_share_of_such_visits(tmp_path, kind):
    """Ambetter halved 3 of its 9 visits with 25 beside 17000 (the 3 on the deductible, 6 paid in full): 33 percent is under
    the 40 percent of a routine cut, so no owner's question ('3 of 6' before)."""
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
def test_9_the_letter_for_a_line_on_the_patient_never_asks_the_payer_to_pay_the_difference(tmp_path, kind):
    """The letter for a line paid $0 with all of it on the deductible asks for a reprocess only: never 'pay the difference'
    in its body, never 'paid at' a share."""
    from tests.test_sizes_and_rates import World
    s = _store(tmp_path, kind)
    base(s, tmp_path)
    _remits(s, tmp_path, [bill(650, svc("99213", "156.00", "0.00", "76.00", ON_DEDUCTIBLE), pr="76.00")], "20260515")
    letter = letter_of(one(run(s, today=TODAY), 650)[0])
    s.close()
    assert "pay the difference" not in letter, letter[letter.find("CPT"):][:700]
    assert "reprocess" in letter and "recalculate" in letter, letter[letter.find("CPT"):][:700]
    (tmp_path / "w").mkdir()
    w = World(tmp_path / "w", kind)
    _lines, day = biopsy_day(w)
    w.remit([day], "20260410")
    w.run(today="2026-06-15")
    got = w.rows("signal = 'MPPR_EXCESS'")
    assert len(got) == 1
    mppr = letter_of(got[0])
    w.store.close()
    assert "paid at" not in mppr and "pay the difference" not in mppr, mppr[mppr.find("CPT"):][:900]
    assert "allowed at 20%" in mppr, mppr[mppr.find("CPT"):][:900]


@pytest.mark.parametrize("kind", KINDS)
def test_10_an_add_on_cut_by_59_on_the_patient_carries_the_cost_share(tmp_path, kind):
    """An add-on (11103) cut by CO-59 with the rest of its allowed amount on the deductible is listed as on the patient:
    to_patient in its evidence, its title says so, its letter asks for a reprocess. A guard: the letter of an add-on cut by
    CO-59, on the patient or paid, reads as an add-on's (its item has no rank: never 'paid at 0% ... procedure #None'), and
    the paid one still asks the payer to pay the difference."""
    from tests.test_plan_rates import DR, claim, many, types
    from tests.test_sizes_and_rates import DOC, World, sv
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(many(100, 25, "11102", "150.00", "100.00") + many(300, 25, "11103", "60.00", "40.00"), "20260301")
    w.remit([claim(910, sv("11102", "150.00", "100.00", "100.00", "1", "CAS*CO*45*50.00~", "20260302")
                   + sv("11103", "60.00", "0.00", "20.00", "1", "CAS*CO*59*20.00~CAS*PR*1*20.00~CAS*CO*45*20.00~", "20260302"),
                   "210.00", "100.00", pat=910, dos="20260302"),
             claim(911, sv("11102", "150.00", "100.00", "100.00", "1", "CAS*CO*45*50.00~", "20260303")
                   + sv("11103", "60.00", "20.00", "20.00", "1", "CAS*CO*59*20.00~CAS*CO*45*20.00~", "20260303"),
                   "210.00", "120.00", pat=911, dos="20260303")], "20260410")
    w.run(today="2026-06-15")
    got = {r["patient_control_number"]: r for r in w.rows("signal = 'MPPR_EXCESS'")}
    assert sorted((k, r["procedure_code"]) for k, r in got.items()) == [("CB0000910C017", "11103"), ("CB0000911C017", "11103")], (
        [(r["signal"], r["patient_control_number"], r["procedure_code"]) for r in w.rows()])
    f, paid = got["CB0000910C017"], got["CB0000911C017"]
    letter, paid_letter = letter_of(f), letter_of(paid)
    ok = (json.loads(f["evidence"]).get("to_patient"), "deductible" in f["title"], "pay the difference" in letter)
    w.store.close()
    assert ok == ({"deductible": 2000}, True, False), (ok, f["title"])
    for text in (letter, paid_letter):
        assert "#None" not in text and "paid at 0%" not in text and "add-on code was reduced" in text, text[text.find("CPT"):][:900]
    assert "deductible" not in paid["title"] and "pay the difference of $20.00" in paid_letter, (paid["title"], paid_letter[-600:])


@pytest.mark.parametrize("kind", KINDS)
def test_11_the_highest_valued_procedure_of_a_split_day_on_the_patient_says_so_in_its_title(tmp_path, kind):
    """The day's Mohs cut as a second procedure, all of its $292.56 on the deductible: its title says the allowed amount is
    on the patient's deductible, as a one-off's does."""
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
def test_11_the_highest_valued_procedure_of_its_own_claim_on_the_patient_says_so_in_its_title(tmp_path, kind):
    """One claim: the 14040 paid in full ($491.64) and the Mohs allowed $330.00, all of it on the deductible, so ranked
    second by what was allowed; on five other claims the payer allowed the Mohs more than the 14040, so the Mohs is the
    highest-valued (PM case C28). Its title says it was cut as a second procedure and that the allowed amount is on the
    patient's deductible."""
    from tests.test_plan_rates import DR, claim, many, types
    from tests.test_sizes_and_rates import DOC, World, sv
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    both = [claim(300 + k, sv("17311", "1500.00", "660.00", "660.00", "1", "CAS*CO*45*840.00~", "20260202")
                  + sv("14040", "1500.00", "245.82", "245.82", "1", "CAS*CO*45*1254.18~", "20260202"),
                  "3000.00", "905.82", dos="20260202") for k in range(5)]
    w.remit(many(100, 25, "17311", "1500.00", "660.00") + many(200, 25, "14040", "1500.00", "491.64") + both, "20260301")
    w.remit([claim(920, sv("17311", "1500.00", "0.00", "330.00", "1", "CAS*PR*1*330.00~CAS*CO*45*1170.00~", "20260302")
                   + sv("14040", "1500.00", "491.64", "491.64", "1", "CAS*CO*45*1008.36~", "20260302"),
                   "3000.00", "491.64", pat=920, dos="20260302")], "20260410")
    w.run(today="2026-06-15")
    got = [(r["procedure_code"], r["ev"].get("to_patient"), r["ev"].get("highest_valued"), r["title"])
           for r in w.rows("category='underpayment' AND patient_control_number='CB0000920C017'")]
    w.store.close()
    assert [g[:3] for g in got] == [("17311", {"deductible": 33000}, True)], got
    assert "highest-valued" in got[0][3] and "on the patient's deductible" in got[0][3], got[0][3]


@pytest.mark.parametrize("kind", KINDS)
def test_11_a_line_held_to_its_facility_rate_on_the_patient_says_so_in_its_title(tmp_path, kind):
    """A 14060 billed from the surgery center (the 837 says place of service 24; its remittance gives 13, an office) and
    allowed $258.46, half the payer's facility rate, all of it on the deductible: held to the facility rate ($516.92),
    its title keeps the words that the allowed amount is on the patient's deductible."""
    from tests.test_plan_rates import DR, _site_837, claim, many, types
    from tests.test_sizes_and_rates import DOC, World, sv
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    hum = dict(payer="HUMANA", payer_id="HUMTEST")
    w.remit(many(200, 25, "14060", "900.00", "684.48", cfi="16") + many(240, 6, "14060", "900.00", "516.92", cfi="16", pos="24"),
            "20260301", **hum)
    w.remit([claim(801, sv("14060", "900.00", "0.00", "258.46", "1", "CAS*PR*1*258.46~CAS*CO*45*641.54~", "20260302"),
                   "900.00", "0.00", pat=801, cfi="16", dos="20260302", pos="13")], "20260410", **hum)
    _site_837(w, [(801, "24")])
    w.run(today="2026-06-15")
    got = [(r["procedure_code"], r["expected_cents"], r["ev"].get("to_patient"), r["title"]) for r in w.rows("category='underpayment'")]
    w.store.close()
    assert [g[:3] for g in got] == [("14060", 51692, {"deductible": 25846})], got
    assert "on the patient's deductible" in got[0][3], got[0][3]


@pytest.mark.parametrize("kind", KINDS)
def test_11_a_cut_day_listed_at_the_lesser_half_on_the_patients_line_says_so_in_its_title(tmp_path, kind):
    """Every procedure of the day cut (K13): the office Mohs allowed $292.56, half its $585.12, all of it on the deductible,
    and the surgery center's 14301 at half its rate, which is on file only for 2025. The item falls back to the lesser
    half, on the Mohs's line (_every_procedure_cut), and its title keeps the words that the allowed amount is on the
    patient's deductible."""
    from tests.test_plan_rates import DR, claim, many, types, visit
    from tests.test_sizes_and_rates import DOC, World, sv
    hum = dict(payer="HUMANA", payer_id="HUMTEST")
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(many(240, 5, "14301", "2500.00", "757.52", cfi="16", pos="24", dos="20250601"), "20250701", **hum)
    w.remit(many(100, 25, "17311", "900.00", "585.12", cfi="16"), "20260301", **hum)
    w.remit([claim(800, sv("17311", "900.00", "0.00", "292.56", "1", "CAS*PR*1*292.56~CAS*CO*45*607.44~", "20260302"),
                   "900.00", "0.00", pat=800, cfi="16", dos="20260302"),
             visit(801, "14301", "2500.00", "346.96", cfi="16", pat=800, dos="20260302", pos="24")], "20260410", **hum)
    w.run(today="2026-06-15")
    got = [(r["patient_control_number"], r["procedure_code"], r["shortfall_cents"], r["ev"].get("to_patient"), r["title"])
           for r in w.rows("category='underpayment'")]
    w.store.close()
    assert [g[:4] for g in got] == [("CB0000800C017", "17311", 29256, {"deductible": 29256})], got
    assert "at the least" in got[0][4] and "on the patient's deductible" in got[0][4], got[0][4]


@pytest.mark.parametrize("kind", KINDS)
def test_11_a_cut_days_top_procedure_on_the_patient_carries_its_own_cost_share(tmp_path, kind):
    """Every procedure of the day cut (K13): the office Mohs paid $287.50, half its $574.99, and the surgery center's 14041
    allowed $331.94, half its 2025 facility rate, all of it on the deductible. The day's item is the 14041's missing half,
    on the 14041's own line (_every_procedure_cut): it carries that line's cost share and its title says so (the Mohs's
    own answer, paid, has none)."""
    from tests.test_plan_rates import DR, claim, many, types, visit
    from tests.test_sizes_and_rates import DOC, World, sv
    hum = dict(payer="HUMANA", payer_id="HUMTEST")
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(many(100, 25, "17311", "900.00", "574.99", cfi="16", dos="20250105")
            + many(240, 5, "14041", "1800.00", "663.88", cfi="16", pos="24", dos="20250105"), "20250201", **hum)
    w.remit([visit(800, "17311", "900.00", "287.50", cfi="16", pat=800, dos="20250813"),
             claim(801, sv("14041", "1800.00", "0.00", "331.94", "1", "CAS*PR*1*331.94~CAS*CO*45*1468.06~", "20250813"),
                   "1800.00", "0.00", pat=800, cfi="16", dos="20250813", pos="24")], "20250910", **hum)
    w.run(today="2026-06-15")
    got = [(r["patient_control_number"], r["procedure_code"], r["shortfall_cents"], r["ev"].get("to_patient"), r["title"])
           for r in w.rows("category='underpayment'")]
    w.store.close()
    assert [g[:4] for g in got] == [("CB0000801C017", "14041", 33194, {"deductible": 33194})], got
    assert "was the day's first" in got[0][4] and "on the patient's deductible" in got[0][4], got[0][4]


@pytest.mark.parametrize("kind", KINDS)
def test_12_the_verdict_of_a_line_paid_nothing_does_not_say_paid_short(tmp_path, kind):
    """The drawer's verdict for a line the payer paid $0 on, all of its allowed amount on the deductible, says so; it does
    not call the line 'Paid short'."""
    s = _store(tmp_path, kind)
    base(s, tmp_path)
    _remits(s, tmp_path, [bill(660, svc("99213", "156.00", "0.00", "76.00", ON_DEDUCTIBLE), pr="76.00")], "20260515")
    f = one(run(s, today=TODAY), 660)[0]
    sentence = story.explain(s.conn, f["finding_id"], today=TODAY)["verdict"]["sentence"]
    s.close()
    assert not sentence.startswith("Paid short") and "deductible" in sentence, sentence
    assert "$76.00" in sentence and "$18.00" in sentence, sentence


@pytest.mark.parametrize("kind", KINDS)
def test_13_a_visit_on_the_deductible_allowed_at_a_lower_levels_rate_is_a_downcode_as_a_paid_one_is(tmp_path, kind):
    """A 99213 allowed exactly the payer's 99212 rate ($60.00), all of it on the deductible, is the same level cut a paid
    one is (DOWNCODE_RATE, appealed with the note), never a rate reprocess request. The item says the allowed amount is on
    the patient's deductible and carries that cost share, and its letter asks for the visit to be reprocessed as billed
    with the member's cost share recalculated, never for the payer to pay the difference."""
    s = _store(tmp_path, kind)
    base(s, tmp_path)                                                       # 99213: $94.00
    _remits(s, tmp_path, _visits(1100, 25, "99212", "120.00", "60.00"), "20260415")
    _remits(s, tmp_path, [bill(670, svc("99213", "156.00", "60.00", "60.00", "CAS*CO*45*96.00~"), paid="60.00"),
                          bill(671, svc("99213", "156.00", "0.00", "60.00", "CAS*PR*1*60.00~CAS*CO*45*96.00~"), pr="60.00")],
            "20260515")
    rows = run(s, today=TODAY)
    got = {i: [r["signal"] for r in mine(rows, i)] for i in (670, 671)}
    assert got == {670: ["DOWNCODE_RATE"], 671: ["DOWNCODE_RATE"]}, got
    f = mine(rows, 671)[0]
    letter = letter_of(f)
    s.close()
    assert (ev(f).get("to_patient"), f["shortfall_cents"]) == ({"deductible": 6000}, 3400), (ev(f), f["shortfall_cents"])
    assert "on the patient's deductible" in f["title"], f["title"]
    assert "pay the difference" not in letter and "recalculate" in letter, letter[letter.find("Requested"):][:400]


@pytest.mark.parametrize("kind", KINDS)
def test_13_a_visit_on_the_deductible_at_its_plans_own_amount_is_no_downcode(tmp_path, kind):
    """A guard: two other bills of the patient's narrow plan (contract class NARROW) were allowed 99213 at $60.00, which is
    also the payer's 99212 rate. A 99213 of that plan on the deductible at $60.00 is the plan's own amount (the plan rule
    of build 1, detect._plan_amount_repeats), never a level cut to appeal nor a rate gap."""
    s = _store(tmp_path, kind)
    base(s, tmp_path)                                                       # 99213: $94.00, contract class PPO
    _remits(s, tmp_path, _visits(1100, 25, "99212", "120.00", "60.00"), "20260415")
    _remits(s, tmp_path, [claim_of(680 + k, svc("99213", "156.00", "60.00", "60.00", "CAS*CO*45*96.00~"), paid="60.00", plan="NARROW")
                          for k in range(2)]
            + [claim_of(682, svc("99213", "156.00", "0.00", "60.00", "CAS*PR*1*60.00~CAS*CO*45*96.00~"), pr="60.00", plan="NARROW")],
            "20260515")
    rows = run(s, today=TODAY)
    assert not [r for r in mine(rows, 682) if r["category"] in ("downcoding", "underpayment")], show(mine(rows, 682))
    s.close()
