"""A visit with 25 halved beside a minor procedure, at a code whose usual rate rests on fewer than 20 lines (the owner, 5 Dec
2026).

A payer that halves a visit with modifier 25 beside a minor procedure as a routine is the owner's question
(EM25_REDUCTION_POLICY, guard JLM's K14), weighed code by code on codes whose usual rate 20 or more lines back (T-N4). A
new-patient visit (99204) or a PA's or NP's visit has fewer lines behind its rate, so a halved one was left off that
question and listed nowhere (the hand-check of the auditor's money, pick 40: a PA/NP 99204-25 allowed $71.20, half of the
payer's PA/NP rate of $142.39). The owner's question now takes every E/M code the payer halves with 25 beside a minor
procedure, each line at its clinician tier's own rate, once the payer's routine cut is established on codes with a backed
rate. Such a line is never a one-off on its own (a rate on fewer than 20 lines calls no line short), and without the
payer's routine cut it stays unlisted, as before.

Invented data only; both store kinds (the server's file store and the compact in-memory image)."""
from __future__ import annotations

import pytest

from remitwatch.codes import EM_CODES
from tests.test_837_sends import _remits
from tests.test_features import svc
from tests.test_guard_jlm import KINDS, _store, by_signal, ev, run

DOC, NP = "1555555551", "1777777771"          # invented individual NPIs: a physician and a nurse practitioner
DOC_PROV, NP_PROV = "1*DOCTOR*QUINN", "1*CLINICIAN*TWO"
AMB = ("AMBETTER", "68069")
TODAY = "2026-06-01"
# invented usual rates per code (cents)
RATE = {"99202": 7240, "99203": 11086, "99204": 16752, "99205": 22014, "99211": 2310, "99212": 5736,
        "99213": 7612, "99214": 10863, "99215": 15218}


def usd(c: int) -> str:
    return f"{c / 100:.2f}"


def half(c: int) -> int:
    return (c + 1) // 2


def line(code: str, allowed: int, mods: str = "", **day) -> str:
    """A paid line of the code at its own charge (twice its rate: each code its own fee, as a practice's fee schedule has)."""
    charge = 2 * RATE[code]
    return svc(code, usd(charge), usd(allowed), usd(allowed), f"CAS*CO*45*{usd(charge - allowed)}~", mods=mods, **day)


PROC = svc("17000", "61.33", "40.00", "40.00", "CAS*CO*45*21.33~")      # a minor procedure (10-day global) beside the visit


def visit(i: int, lines: str, npi: str = DOC, prov: str = DOC_PROV, dos: str = "20260401") -> str:
    """One claim of bill i (claim id CB<i>C017, member M<i>) rendered by a named clinician."""
    return (f"CLP*CB{i:07d}C017*1*400.00*100.00*0.00*12*PC{i}*11~NM1*QC*1*SAMPLE*PAT****MI*M{i:08d}~"
            f"NM1*82*{prov}****XX*{npi}~REF*CE*PPO~DTM*232*{dos}~{lines}")


def routine_cut(start: int, code: str = "99214") -> list[str]:
    """The payer's routine cut on a code with a backed rate: 25 plain visits at its rate, then 5 of 7 visits with 25 beside
    17000 allowed at half of it (K14's owner's question)."""
    r = RATE[code]
    out = [visit(start + i, line(code, r)) for i in range(25)]
    out += [visit(start + 100 + i, line(code, half(r), mods="25") + PROC) for i in range(5)]
    out += [visit(start + 200 + i, line(code, r, mods="25") + PROC) for i in range(2)]
    return out


def thin(start: int, code: str, n: int = 6, npi: str = DOC, prov: str = DOC_PROV) -> list[str]:
    """n plain visits at the code's rate: a usual rate fewer than 20 lines back."""
    return [visit(start + i, line(code, RATE[code]), npi=npi, prov=prov) for i in range(n)]


def items_of(rows: dict, i: int) -> list[dict]:
    return [r for r in rows.values() if r["patient_control_number"] == f"CB{i:07d}C017"]


def line_key_of(s, i: int, code: str) -> str:
    return s.conn.execute("SELECT line_key FROM lines WHERE patient_control_number = ? AND procedure_code = ?",
                          (f"CB{i:07d}C017", code)).fetchone()[0]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("code", sorted(EM_CODES))
def test_every_em_code_the_payer_halves_with_25_joins_its_routine_cut_at_its_own_rate(tmp_path, kind, code):
    """Ambetter halves 99214-25 beside 17000 on 5 of 7 visits (the owner's question). Its rate for `code` rests on 6
    lines; one visit of that code with 25 beside 17000 was allowed half of it: that line joins the owner's question with
    its own gap, and is no one-off item."""
    anchor = "99213" if code == "99214" else "99214"
    s = _store(tmp_path, kind)
    claims = routine_cut(300, anchor) + thin(700, code) + [visit(900, line(code, half(RATE[code]), mods="25") + PROC)]
    _remits(s, tmp_path, claims, "20260515", payer=AMB[0], payer_id=AMB[1])
    rows = run(s, today=TODAY)
    pol = by_signal(rows, "EM25_REDUCTION_POLICY")
    assert len(pol) == 1, [(r["signal"], r["title"]) for r in pol]
    e = ev(pol[0])
    lk = line_key_of(s, 900, code)
    assert code in e["codes"] and lk in e["line_keys"], e
    assert e["halved_of_visits_by_code"][code] == [1, 1], e["halved_of_visits_by_code"]
    gap = RATE[code] - half(RATE[code])
    assert dict(e["cents_by_line"])[lk] == gap, e["cents_by_line"]
    assert pol[0]["shortfall_cents"] == 5 * (RATE[anchor] - half(RATE[anchor])) + gap, pol[0]["shortfall_cents"]
    assert (e["listed_lines"], e["lines"]) == (6, 6), e
    assert not [r for r in items_of(rows, 900) if r["signal"] != "EM25_REDUCTION_POLICY"], \
        [(r["signal"], r["title"]) for r in items_of(rows, 900)]
    s.close()


def _tiers(start: int) -> list[str]:
    """Medicare visits that tell the clinicians' tiers: the nurse practitioner paid 85 percent of the physician's 99213."""
    return [visit(start + i, line("99213", 9000)) for i in range(3)] + \
           [visit(start + 10 + i, line("99213", 7650), npi=NP, prov=NP_PROV) for i in range(3)]


@pytest.mark.parametrize("kind", KINDS)
def test_a_pa_or_np_visit_halved_with_25_joins_at_the_pa_np_rate(tmp_path, kind):
    """Pick 40's shape: Ambetter pays its PAs and NPs 85 percent (12 of the NP's 99214 visits at $92.34 against $108.63)
    and halves 99214-25 beside 17000 as a routine. Its 99204 rate ($167.52) rests on 6 visits; the NP's 99204-25 beside
    17000 was allowed $71.20, half of the PA/NP rate of $142.39: it joins the owner's question at $71.19, never at the
    physician's rate."""
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, _tiers(100), "20260510", payer="MEDICARE KY", payer_id="15102")
    np_rate = round(RATE["99204"] * 0.85)
    assert np_rate == 14239
    claims = routine_cut(300) + thin(700, "99204") \
        + [visit(800 + i, line("99214", 9234), npi=NP, prov=NP_PROV) for i in range(12)] \
        + [visit(900, line("99204", 7120, mods="25") + PROC, npi=NP, prov=NP_PROV)]
    _remits(s, tmp_path, claims, "20260515", payer=AMB[0], payer_id=AMB[1])
    rows = run(s, today=TODAY)
    pol = by_signal(rows, "EM25_REDUCTION_POLICY")
    assert len(pol) == 1, pol
    e = ev(pol[0])
    lk = line_key_of(s, 900, "99204")
    assert dict(e["cents_by_line"]).get(lk) == np_rate - 7120 == 7119, e["cents_by_line"]
    assert pol[0]["shortfall_cents"] == 5 * (10863 - 5432) + 7119
    assert not [r for r in items_of(rows, 900) if r["signal"] != "EM25_REDUCTION_POLICY"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_without_the_payers_routine_cut_a_halved_visit_on_a_thin_rate_stays_unlisted(tmp_path, kind):
    """Aetna pays 99214-25 beside 17000 in full on all 7 visits: no routine cut, no owner's question. Its 99204 rate rests
    on 6 visits and one 99204-25 beside 17000 was allowed half of it: no item of any kind (a rate on fewer than 20 lines
    calls no line short, T-N4)."""
    s = _store(tmp_path, kind)
    r = RATE["99214"]
    claims = [visit(300 + i, line("99214", r)) for i in range(25)] \
        + [visit(500 + i, line("99214", r, mods="25") + PROC) for i in range(7)] \
        + thin(700, "99204") + [visit(900, line("99204", half(RATE["99204"]), mods="25") + PROC)]
    _remits(s, tmp_path, claims, "20260515", payer="AETNA", payer_id="60054")
    rows = run(s, today=TODAY)
    assert not by_signal(rows, "EM25_REDUCTION_POLICY")
    assert not items_of(rows, 900), [(x["signal"], x["title"]) for x in items_of(rows, 900)]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_only_a_visit_at_half_its_rate_beside_a_minor_procedure_joins(tmp_path, kind):
    """Beside Ambetter's routine cut: a 99204-25 beside 17000 paid in full, one allowed 60 percent, one halved with no
    procedure beside it, one allowed $8.00 with an authorization denial for the rest, and a 99205-25 halved beside 17000
    whose rate only 2 visits show. None joins the owner's question, and none is an item of its own from a rate fewer than
    20 lines back (T-N4: such a rate is read only for the payer's half-rate cut)."""
    s = _store(tmp_path, kind)
    r4, r5 = RATE["99204"], RATE["99205"]
    auth = svc("99204", usd(2 * r4), "8.00", "8.00", f"CAS*CO*197*{usd(r4 - 800)}~CAS*CO*45*{usd(r4)}~", mods="25")
    claims = routine_cut(300) + thin(700, "99204") + thin(750, "99205", n=2) + [
        visit(900, line("99204", r4, mods="25") + PROC),
        visit(901, line("99204", round(r4 * 0.6), mods="25") + PROC),
        visit(902, line("99204", half(r4), mods="25")),
        visit(903, line("99205", half(r5), mods="25") + PROC),
        visit(904, auth + PROC),
    ]
    _remits(s, tmp_path, claims, "20260515", payer=AMB[0], payer_id=AMB[1])
    rows = run(s, today=TODAY)
    pol = by_signal(rows, "EM25_REDUCTION_POLICY")
    assert len(pol) == 1 and ev(pol[0])["codes"] == ["99214"], [ev(p) for p in pol]
    assert pol[0]["shortfall_cents"] == 5 * (10863 - 5432)
    for i in (900, 901, 902, 903, 904):
        assert not items_of(rows, i), (i, [(x["signal"], x["title"]) for x in items_of(rows, i)])
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_the_owners_question_keeps_its_id_when_a_thin_rate_visit_joins_it(tmp_path, kind):
    """The owner's question was listed for 99214 alone; a later answer halves a 99204-25 beside 17000: the same item (its
    id) carries the new line and its dollars."""
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, routine_cut(300) + thin(700, "99204"), "20260515", payer=AMB[0], payer_id=AMB[1])
    first = by_signal(run(s, "r1", today=TODAY), "EM25_REDUCTION_POLICY")
    assert len(first) == 1 and first[0]["shortfall_cents"] == 5 * 5431, first
    _remits(s, tmp_path, [visit(900, line("99204", half(RATE["99204"]), mods="25") + PROC)], "20260601",
            payer=AMB[0], payer_id=AMB[1])
    again = by_signal(run(s, "r2", today="2026-06-10"), "EM25_REDUCTION_POLICY")
    assert [p["finding_id"] for p in again] == [first[0]["finding_id"]], again
    assert again[0]["shortfall_cents"] == 5 * 5431 + RATE["99204"] - half(RATE["99204"])
    assert ev(again[0])["codes"] == ["99204", "99214"]
    s.close()


# ----------------------------------------------------------------------------------------------- half of the price of the year before
def last_years(start: int, code: str, price: int, n: int = 25) -> list[str]:
    """n plain visits of 2025 at the price the payer had for the code then."""
    return [visit(start + i, line(code, price, dos="20251001"), dos="20251001") for i in range(n)]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("allowed, joins", [(3550, True), (3551, True), (3300, False)], ids=["half of last year's price", "its half cent up", "half of no price"])
def test_a_visit_still_priced_by_last_years_fee_is_halved_like_the_others(tmp_path, kind, allowed, joins):
    """1 Jan 2027: the payer paid its January visits by the fees of the year before. Two of them, halved like every visit with 25 beside a minor procedure, stood on
    the billers' list as short payments, and the owner's question about that habit left them out."""
    s = _store(tmp_path, kind)
    claims = routine_cut(1, "99213") + last_years(500, "99213", 7101) + [visit(900, line("99213", allowed, mods="25") + PROC)]
    _remits(s, tmp_path, claims, "20260415", *AMB)
    rows = run(s, "r1", today=TODAY)
    (pol,) = [p for p in by_signal(rows, "EM25_REDUCTION_POLICY")]
    mine = [r for r in items_of(rows, 900) if r["signal"] == "UNDERPAID_VS_OWN_RATE"]
    assert (line_key_of(s, 900, "99213") in ev(pol)["line_keys"]) == joins and bool(mine) == (not joins), (pol["title"], [(r["signal"], r["title"]) for r in mine])
    assert pol["shortfall_cents"] == 5 * (RATE["99213"] - half(RATE["99213"])) + (RATE["99213"] - allowed if joins else 0), pol["shortfall_cents"]


@pytest.mark.parametrize("kind", KINDS)
def test_half_of_last_years_price_at_a_payer_with_no_such_habit_is_a_short_payment(tmp_path, kind):
    s = _store(tmp_path, kind)
    plain = [visit(1 + i, line("99213", RATE["99213"])) for i in range(25)]
    _remits(s, tmp_path, plain + last_years(500, "99213", 7101) + [visit(900, line("99213", 3550, mods="25") + PROC)], "20260415", *AMB)
    rows = run(s, "r1", today=TODAY)
    assert not by_signal(rows, "EM25_REDUCTION_POLICY")
    assert [r["signal"] for r in items_of(rows, 900)] == ["UNDERPAID_VS_OWN_RATE"], [(r["signal"], r["title"]) for r in items_of(rows, 900)]


# ------------------------------------------------------------------------------------------------- the cut is never the usual price
def new_visits(price: int, cut_to: int, mods: str = "25", beside: str = PROC) -> list[str]:
    """Six new visits at the price and eight at `cut_to`: most of the code's visits."""
    return [visit(700 + i, line("99203", price)) for i in range(6)] + [visit(900 + i, line("99203", cut_to, mods=mods) + beside) for i in range(8)]


def learned(s, code: str = "99203") -> tuple:
    """(usual amount, lines behind it) of a code of this year, as the run wrote it."""
    (row,) = s.conn.execute("SELECT mode_cents, n FROM payer_rates WHERE code = ? AND year = '2026'", (code,)).fetchall()
    return tuple(row)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("price, cut_to", [(11086, 5543), (11087, 5543), (11087, 5544)], ids=["half", "half a cent less", "half a cent more"])
def test_a_price_read_mostly_off_halved_visits_is_the_whole_price(tmp_path, kind, price, cut_to):
    """1 Jan 2027: a plan halved most of a physician's new visits with 25 beside a procedure, so half of the price became its usual price: no such visit was
    short, the owner's question left them out, and a refused one was sized at half. What a payer allows at half of its own price for such a visit is no price."""
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, routine_cut(1, "99213") + new_visits(price, cut_to), "20260415", *AMB)
    rows = run(s, "r1", today=TODAY)
    (pol,) = by_signal(rows, "EM25_REDUCTION_POLICY")
    keys = {line_key_of(s, 900 + i, "99203") for i in range(8)}
    assert learned(s) == (price, 6)
    assert keys < set(ev(pol)["line_keys"]) and ev(pol)["halved_of_visits_by_code"]["99203"] == [8, 8], ev(pol)["halved_of_visits_by_code"]
    assert dict(ev(pol)["cents_by_line"])[min(keys)] == price - cut_to


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("beside, mods, cut_to", [("", "25", 5543), (PROC, "", 5543), (PROC, "25", 5243), (PROC, "25", 5541)],
                         ids=["nothing beside it", "no modifier 25", "three dollars less than half", "two cents less than half"])
def test_a_low_price_of_a_visit_that_was_not_halved_beside_a_procedure_stays_a_price(tmp_path, kind, beside, mods, cut_to):
    """Half of another price is the payer's cut only on a visit with 25 beside a minor procedure, and only when it is the half: any other amount is a price it
    allows, and its most common one counts."""
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, routine_cut(1, "99213") + new_visits(11086, cut_to, mods, beside), "20260415", *AMB)
    run(s, "r1", today=TODAY)
    assert learned(s) == (cut_to, 14)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("habit", [True, False], ids=["the payer's habit", "no such habit"])
def test_a_halved_visit_of_a_code_whose_fee_moved_in_the_year_joins_the_question(tmp_path, kind, habit):
    """The plan changed its fee for the code twice in the year, so no amount is its usual one. A visit allowed half of one of them is the plan's cut all the
    same: the owner's question holds it. Where the payer has no such habit it stays unlisted (nothing says what it usually pays), and is counted."""
    s = _store(tmp_path, kind)
    fees = [11000, 11050, 11100]
    plain = [visit(700 + 10 * k + i, line("99203", p)) for k, p in enumerate(fees) for i in range(6)]
    cut = [visit(900 + k, line("99203", p // 2, mods="25") + PROC) for k, p in enumerate(fees)]
    other = routine_cut(1, "99213") if habit else [visit(1 + i, line("99213", RATE["99213"])) for i in range(25)]
    _remits(s, tmp_path, other + plain + cut, "20260415", *AMB)
    rows = run(s, "r1", today=TODAY)
    assert not [r for k in range(3) for r in items_of(rows, 900 + k) if r["signal"] != "EM25_REDUCTION_POLICY"]
    if not habit:
        assert not by_signal(rows, "EM25_REDUCTION_POLICY")
        return
    (pol,) = by_signal(rows, "EM25_REDUCTION_POLICY")
    gaps = dict(ev(pol)["cents_by_line"])
    assert [gaps.get(line_key_of(s, 900 + k, "99203")) for k in range(3)] == [p // 2 for p in fees]
    assert ev(pol)["halved_of_visits_by_code"] == {"99203": [3, 3], "99213": [5, 7]} and ev(pol)["lines"] == ev(pol)["listed_lines"] == 8
    assert pol["shortfall_cents"] == 5 * (RATE["99213"] - half(RATE["99213"])) + sum(p // 2 for p in fees)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("habit, allowed, joins", [(True, 5543, True), (True, 5490, False), (False, 5543, False)],
                         ids=["exactly half beside the habit", "about half beside the habit", "exactly half, no habit"])
def test_a_code_the_payer_halves_now_and_then_follows_its_habit_on_the_others(tmp_path, kind, habit, allowed, joins):
    """One of nine visits of a code was halved. Beside the owner's question about the payer's habit, the visit it allowed exactly half of its price for is the
    same cut and joins it, rather than stand on the billers' list as a short payment. Any other low one, and one of a payer with no such habit, is listed."""
    s = _store(tmp_path, kind)
    price = RATE["99203"]
    plain = [visit(700 + i, line("99203", price)) for i in range(25)] + [visit(800 + i, line("99203", price, mods="25") + PROC) for i in range(8)]
    other = routine_cut(1, "99213") if habit else [visit(1 + i, line("99213", RATE["99213"])) for i in range(25)]
    _remits(s, tmp_path, other + plain + [visit(900, line("99203", allowed, mods="25") + PROC)], "20260415", *AMB)
    rows = run(s, "r1", today=TODAY)
    mine = [r["signal"] for r in items_of(rows, 900)]
    pol = by_signal(rows, "EM25_REDUCTION_POLICY")
    assert mine == ([] if joins else ["UNDERPAID_VS_OWN_RATE"]) and len(pol) == int(habit)
    if habit:
        assert (line_key_of(s, 900, "99203") in ev(pol[0])["line_keys"]) == joins
        assert ev(pol[0])["halved_of_visits_by_code"] == ({"99203": [1, 9], "99213": [5, 7]} if joins else {"99213": [5, 7]})
