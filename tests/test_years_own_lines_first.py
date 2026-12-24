"""
What sizes a denial when the payer has five or more lines of its own for the code in the year of the service: those lines,
never the rate of another year or of another plan (the gate review of the branch, r1left-2).

The rule against the highest of tied amounts (Detector.denial_sizing) read a year whose lines show no clear majority as
a year with too few lines, so the usual rate of the year before or after came first. After a contract cut that sized a
denial at an amount the payer allowed on none of the year's lines: 58 of 100 visits allowed at $84.00, the other 42 at
$80.00, and the denial was worth 2025's $120.00. After a raise it was too low. A code's 26 part, an employer plan's own
schedule and the lines of the year before had the same fault: the denial was sized by the payer's share of charges, by its
other plans' rate or by its level against the fee schedule, above anything it had allowed.

The order now, where a denial is sized: the year's own five or more lines first. The amount more than half of them share is
the payer's usual rate; with none, their middle (of an even count, the lower of the two middle amounts), never the highest.
Of a year with fewer lines, the few that agree on one amount come next (two or more, more than half of them: since the hand
read of the billers' list, 24 Dec 2026, tests/test_service_year_price.py), then the usual rate of the year before or after,
then its own few lines that do not agree, then the payer's own lines of another year (its agreeing amounts, else the middle
of the five or more of the year before or after), and only then another payer's amounts. Paid lines are judged as before
(tests/test_no_majority_paid_lines.py).

Every payer, plan, clinician, claim id, member id, amount and date here is invented (the builders of tests/test_features.py
and tests/test_plan_rates.py). Each test runs on the server's store file and on the compact in-memory store the serverless
cycle builds.
"""
from __future__ import annotations

import pytest

from remitwatch import story
from tests.test_expected_amounts import KINDS, LOWER, World, ev, one_amount
from tests.test_features import claim, svc

BIGCO = {"payer": "BIGCO HEALTH", "payer_id": "BIG01"}
DOS, OLD, TODAY = "20260310", "20250610", "2026-05-01"
APART = ["50.00", "60.00", "70.00", "80.00", "200.00"]


def _paid(i: int, code: str, allowed: str, dos: str, mods: str = "", pos: str = "11") -> str:
    """One clean one-unit line of a commercial plan (filed CI), charged $210.00, allowed and paid `allowed`."""
    return claim(i, svc(code, "210.00", allowed, allowed, f"CAS*CO*45*{210 - float(allowed):.2f}~", dos=dos, mods=mods),
                 cfi="CI", plan="", dos=dos, pos=pos)


def _denial(tmp_path, kind: str, year: list[str], before: list[str] = (), code: str = "99203", mods: str = "",
            pos: str = "11") -> tuple[World, dict]:
    """25 visits of another code, the code's 2026 lines allowed at `year` and its 2025 lines at `before`, and one 2026 line
    denied for a missing authorization (CO-197). (the World, the item)."""
    w = World(tmp_path, kind)
    if before:
        w.remit([_paid(1 + i, code, a, OLD, mods, pos) for i, a in enumerate(before)], "20250701", **BIGCO)
    lines = [_paid(500 + i, "99214", "117.60", DOS) for i in range(25)] + [_paid(100 + i, code, a, DOS, mods, pos)
                                                                          for i, a in enumerate(year)]
    lines.append(claim(300, svc(code, "210.00", "0.00", None, "CAS*CO*197*210.00~", dos=DOS, mods=mods), cfi="CI", plan="",
                       dos=DOS, pos=pos))
    w.remit(lines, "20260410", **BIGCO)
    w.run(today=TODAY)
    got = w.rows("signal='DENIED_AUTH' AND procedure_code=?", code)
    assert len(got) == 1, got
    return w, got[0]


def _worth(w: World, f: dict, cents: int, words: str, never: str = "no words") -> None:
    """The item is worth `cents` in the list and the drawer, its basis says `words` and never `never`."""
    basis = ev(f).get("basis") or ""
    assert (f["expected_cents"], f["shortfall_cents"]) == (cents, cents), (f["expected_cents"], f["shortfall_cents"], basis)
    assert story.next_step(w.store.conn, f["finding_id"], today=TODAY)["expected_cents"] == cents
    assert words in basis and never not in basis, basis
    w.store.close()


# ======================================================================== more than half of the year's lines at one amount
MAJORITY = {
    "a cut, 58 of 100": (["84.00"] * 58 + ["80.00"] * 42, 8400),
    "a cut, 11 of 20": (["84.00"] * 11 + ["80.00"] * 9, 8400),
    "a raise, 11 of 20": (["150.00"] * 11 + ["156.00"] * 9, 15000),
}


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", MAJORITY, ids=str)
def test_an_amount_more_than_half_of_the_years_lines_share_is_the_payers_usual_rate(tmp_path, kind, case):
    """The review's case: 25 visits at $120.00 in 2025, and in 2026 more than half, but under 60 percent, at one amount. The
    denial of 2026 is worth that amount, the payer's usual 2026 rate, as before; never 2025's $120.00, which no 2026 line
    was allowed (too high after the cut, too low after the raise)."""
    year, cents = MAJORITY[case]
    w, f = _denial(tmp_path, kind, year, ["120.00"] * 25)
    _worth(w, f, cents, "usual 2026 rate for 99203", "2025")


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_the_list_the_drawer_the_export_and_ask_show_the_years_usual_rate(host, tmp_path, monkeypatch):
    w, f = _denial(tmp_path, "file" if host == "server" else "compact", MAJORITY["a cut, 11 of 20"][0], ["120.00"] * 25)
    got = one_amount(w, host, tmp_path, monkeypatch, f["finding_id"], today=TODAY)
    assert got == {"list": 8400, "drawer": 8400, "export": 8400, "ask": 8400}, got


# ======================================================================== no amount on more than half of the year's lines
SPLIT = {
    "half and half": (["84.00"] * 10 + ["80.00"] * 10, 8000, f"the middle of its 20 lines that year{LOWER}, too far apart"),
    "three amounts": (["84.00"] * 4 + ["80.00"] * 3 + ["96.00"] * 2, 8400, "the middle of its 9 lines that year, too far apart"),
    "all apart": (APART, 7000, "the middle of its 5 lines that year, too far apart"),
}


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", SPLIT, ids=str)
@pytest.mark.parametrize("before", [["120.00"] * 25, ["40.00"] * 25], ids=["a cut", "a raise"])
def test_a_year_whose_lines_agree_on_no_amount_is_sized_by_their_middle_before_another_years_rate(tmp_path, kind, case, before):
    """No amount holds more than half of the year's lines (half and half after a fee change in the year, say). The year
    before has a usual rate, $120.00 or $40.00, that no line of the year was allowed. The denial is worth the middle of the
    year's own lines, and the basis says so: never the other year's rate, and never the highest of the tied amounts."""
    year, cents, words = SPLIT[case]
    w, f = _denial(tmp_path, kind, year, before)
    _worth(w, f, cents, words, "2025")


# ======================================================================== the same order for a part of a code, a setting, a plan
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("code,mods,pos", [("88305", "26", "11"), ("99203", "", "22")], ids=["the 26 part", "a facility"])
def test_the_part_and_the_setting_of_the_line_are_read_the_same_way(tmp_path, kind, code, mods, pos):
    """Five lines of a pathology read's 26 part, or of a visit at a hospital, at five amounts: the denied line of the same
    part and setting is worth their middle, $70.00 (the 26 part was sized by the payer's share of charges, above four of the
    five)."""
    w, f = _denial(tmp_path, kind, APART, code=code, mods=mods, pos=pos)
    _worth(w, f, 7000, "the middle of its 5 lines that year, too far apart")


@pytest.mark.parametrize("kind", KINDS)
def test_a_plan_with_a_schedule_of_its_own_is_sized_by_its_own_lines_before_the_payers_other_plans(tmp_path, kind):
    """Six small employer plans are paid $112.74 for a biopsy and $76.15 for a visit; one large plan pays a schedule of its
    own ($91.72 and $94.00), and its destructions were allowed at $50.00, $55.00, $60.00, $65.00 and $66.00, where the others pay
    $73.45. Its denied destruction is worth the middle of its own lines, $60.00, never the other plans' rate, which it has
    never paid."""
    from tests.test_plan_rates import DR, NR, many, types, visit
    from tests.test_plan_rates import claim as plan_claim
    from tests.test_sizes_and_rates import DOC, NP, sv
    from tests.test_sizes_and_rates import World as PlanWorld
    w = PlanWorld(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1), (NP, "108.63", NR, 40))
    lines = []
    for k in range(6):
        g = f"NET{k:03d}"
        lines += (many(100 + 10 * k, 4, "11102", "150.00", "112.74", group=g) + many(1000 + 10 * k, 5, "99213", "156.66", "76.15", group=g)
                  + many(2000 + 10 * k, 4, "17000", "90.00", "73.45", group=g))
    lines += many(300, 14, "11102", "150.00", "91.72", group="BIG001") + many(330, 14, "99213", "156.66", "94.00", group="BIG001")
    lines += [visit(360 + i, "17000", "90.00", a, group="BIG001") for i, a in enumerate(["50.00", "55.00", "60.00", "65.00", "66.00"])]
    lines.append(plan_claim(900, sv("17000", "90.00", "0.00", None, "1", "CAS*CO*197*90.00~"), "90.00", "0.00", group="BIG001"))
    w.remit(lines, "20260415", payer="UMR", payer_id="UMRTEST")
    w.run(today="2026-06-15")
    f = w.one("signal='DENIED_AUTH'")
    basis = f["ev"].get("basis") or ""
    assert (f["expected_cents"], f["shortfall_cents"]) == (6000, 6000), (f["expected_cents"], basis)
    assert "the middle of its 5 lines that year, too far apart" in basis and "other plans" not in basis, basis
    assert story.next_step(w.store.conn, f["finding_id"], today="2026-06-15")["expected_cents"] == 6000
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("code,mods", [("17000", ""), ("88305", "26")], ids=["a whole code", "the 26 part"])
def test_a_plan_with_no_lines_of_its_own_takes_the_payers_lines_of_the_year_before_its_rate_of_the_year_before(tmp_path, kind, code, mods):
    """The large plan has no line of its own for the service (a destruction, or a pathology read's 26 part). The payer's other
    plans allowed it at $73.45 on twelve lines of 2026 and at $70.00 on twelve, and at $90.00 on 24 lines of 2025. The plan's
    denied one is worth the middle of the 2026 lines, $70.00, never 2025's $90.00."""
    from tests.test_plan_rates import DR, many, types
    from tests.test_plan_rates import claim as plan_claim
    from tests.test_sizes_and_rates import DOC, sv
    from tests.test_sizes_and_rates import World as PlanWorld
    w = PlanWorld(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    lines, old = [], []
    for k in range(6):
        g = f"NET{k:03d}"
        lines += (many(100 + 10 * k, 4, "11102", "150.00", "112.74", group=g) + many(1000 + 10 * k, 5, "99213", "156.66", "76.15", group=g)
                  + many(2000 + 10 * k, 4, code, "95.00", "73.45" if k % 2 else "70.00", group=g, mods=mods))
        old += many(3000 + 10 * k, 4, code, "95.00", "90.00", group=g, dos=OLD, mods=mods)
    lines += many(300, 14, "11102", "150.00", "91.72", group="BIG001") + many(330, 14, "99213", "156.66", "94.00", group="BIG001")
    lines.append(plan_claim(900, sv(code, "95.00", "0.00", None, "1", "CAS*CO*197*95.00~", mods=mods), "95.00", "0.00", group="BIG001"))
    w.remit(old, "20250701", payer="UMR", payer_id="UMRTEST")
    w.remit(lines, "20260415", payer="UMR", payer_id="UMRTEST")
    w.run(today="2026-06-15")
    f = w.one("signal='DENIED_AUTH'")
    basis = f["ev"].get("basis") or ""
    assert (f["expected_cents"], f["shortfall_cents"]) == (7000, 7000), (f["expected_cents"], basis)
    assert "own 2026 median" in basis and "2025" not in basis, basis
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_part_split_from_the_whole_code_is_split_from_the_years_middle(tmp_path, kind):
    """A pathology read's 26 part with no lines of its own is split from the payer's rate for the whole code, as the fee
    schedule splits it (38 of 65 here). In 2026 the whole code was allowed at $84.00 on ten lines and at $80.00 on ten; in
    2025 at $120.00 on 25. The part is split from the middle of 2026's lines, $80.00, never from 2025's rate."""
    from tests.test_sizes_and_rates import clean
    w = World(tmp_path, kind)
    w.remit(clean(400, 6, "88305", "65.00", "65.00", cfi="MB") + clean(410, 6, "88305", "38.00", "38.00", mods="26", cfi="MB")
            + clean(420, 6, "88305", "27.00", "27.00", mods="TC", cfi="MB"), "20260301", payer="KY MEDICARE", payer_id="15102")
    w.remit([_paid(1 + i, "88305", "120.00", OLD) for i in range(25)], "20250701", **BIGCO)
    w.remit([_paid(100 + i, "88305", "84.00" if i < 10 else "80.00", DOS) for i in range(20)]
            + [claim(300, svc("88305", "210.00", "0.00", None, "CAS*CO*197*210.00~", dos=DOS, mods="26"), cfi="CI", plan="", dos=DOS)],
            "20260410", **BIGCO)
    w.run(today=TODAY)
    f, = w.rows("signal='DENIED_AUTH'")
    _worth(w, f, round(8000 * 3800 / 6500), "the 26 part of the middle of its 20 lines of 88305 that year, $80.00, as the 2026 fee "
                                            "schedule splits it", "2025")


PA_NP = {
    "her own amount": (["68.00"] * 6, "for a PA or NP, the middle of its 6 PA/NP lines"),
    "two amounts of hers": (["71.40"] * 3 + ["68.00"] * 3, "for a PA or NP, the middle of its 6 PA/NP lines"),
    "none of the code": ([], "at the PA/NP 85 percent this payer pays on its other codes"),
}


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", PA_NP, ids=str)
def test_a_pa_or_np_is_sized_by_what_the_payer_pays_one_never_by_the_physicians_middle(tmp_path, kind, case):
    """Five physicians' visits at $84.00 and five at $80.00. The physician's denied visit is worth the middle of them, $80.00.
    The nurse practitioner's is worth what the payer pays one: the middle of its PA/NP lines for the visit ($68.00, and never
    the higher of two amounts it paid her as often), or with none the 85 percent it pays one on its other codes, $68.00."""
    from tests.test_plan_rates import DR, NR, many, types
    from tests.test_plan_rates import claim as plan_claim
    from tests.test_sizes_and_rates import DOC, NP, sv
    from tests.test_sizes_and_rates import World as PlanWorld
    hers, words = PA_NP[case]
    w = PlanWorld(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1), (NP, "108.63", NR, 40))
    lines = many(100, 5, "99213", "156.66", "84.00") + many(110, 5, "99213", "156.66", "80.00")
    for i, a in enumerate(hers):
        lines += many(120 + i, 1, "99213", "156.66", a, npi=NP, prov=NR)
    lines += many(200, 12, "99214", "223.65", "117.60") + many(220, 12, "99214", "223.65", "99.96", npi=NP, prov=NR)
    lines += [plan_claim(900 + i, sv("99213", "156.66", "0.00", None, "1", "CAS*CO*197*156.66~"), "156.66", "0.00", npi=npi, prov=prov)
              for i, (npi, prov) in enumerate([(DOC, DR), (NP, NR)])]
    w.remit(lines, "20260415", payer="BIGCO HEALTH", payer_id="BIG01")
    w.run(today="2026-06-15")
    got = {r["patient_control_number"]: (r["expected_cents"], r["ev"].get("basis") or "") for r in w.rows("signal='DENIED_AUTH'")}
    md, np_ = got["CB0000900C017"], got["CB0000901C017"]
    assert md[0] == 8000 and "the middle of its 10 lines that year" + LOWER + ", too far apart" in md[1], got
    assert np_[0] == 6800 and words in np_[1], got
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("office,cents", [("KY", 14000), ("IN", 11900)])
def test_a_payer_that_pays_pas_by_the_offices_state_sizes_the_middle_at_the_states_share(tmp_path, kind, office, cents):
    """The payer pays the PA in full at the Kentucky office and 85 percent at the Indiana one. Its five physicians' lines for a
    longer visit are at five amounts, $140.00 in the middle. The PA's denied visit is worth $140.00 in Kentucky and 85
    percent of it, $119.00, in Indiana."""
    from tests.test_list_amounts import DOC, PLAN_C, _visit837, clm837, medicare_em, p_claim, s_clean, s_sv, send
    from tests.test_office_state_837 import IN_FACILITY, PA, PA_PROV
    from tests.test_sizes_and_rates import World as PlanWorld
    w = PlanWorld(tmp_path, kind)
    w.remit(medicare_em(1, 25, DOC, "127.80", "1*DOCTOR*ONE") + medicare_em(40, 25, PA, "108.63", PA_PROV), "20260301",
            payer="KY MEDICARE", payer_id="15102")
    ky, ind = range(200, 212), range(300, 312)
    lines = s_clean(100, 25, "99213", "156.66", "100.00", dos="20260410")
    for ids, amount, dos in ((ky, "100.00", "20260411"), (ind, "85.00", "20260412")):
        lines += [x for i in ids for x in s_clean(i, 1, "99213", "156.66", amount, npi=PA, prov=PA_PROV, dos=dos)]
    for i, amount in enumerate(["130.00", "136.00", "140.00", "150.00", "156.00"]):
        lines += s_clean(400 + i, 1, "99214", "230.00", amount, dos="20260413")
    w.remit(lines, "20260501", **PLAN_C)
    w.remit([p_claim(801, s_sv("99214", "230.00", "0.00", None, "1", "CAS*CO*197*230.00~", "20260504"), "230.00", "0.00", npi=PA,
                     prov=PA_PROV, dos="20260504")], "20260520", **PLAN_C)
    to = lambda c: c.replace("NM1*PR*2*AETNA*****PI*60054", "NM1*PR*2*CIGNA*****PI*CIGTST")  # noqa: E731
    send(w, [to(clm837(f"CB{i:07d}C017", "20260411", facility=None, npi=PA, hl=2 + k)) for k, i in enumerate(ky)]
         + [to(clm837(f"CB{i:07d}C017", "20260412", facility=IN_FACILITY, npi=PA, hl=20 + k)) for k, i in enumerate(ind)]
         + [_visit837("CB0000801C017", "20260504", [("99214", "", "230.00")], facility=IN_FACILITY if office == "IN" else None, hl=40)], 1)
    w.run(today="2026-06-15")
    f = w.one("signal='DENIED_AUTH'")
    basis = f["ev"].get("basis") or ""
    assert (f["expected_cents"], f["shortfall_cents"]) == (cents, cents), (f["expected_cents"], basis)
    assert "the middle of its 5 lines that year" in basis and "it pays a PA or NP by the office's state" in basis, basis
    w.store.close()


# ======================================================================== the payer's own lines of the year before
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("year,cents,words", [
    ([], 7000, "none of its own for 2026"),
    (["64.00"], 7000, "its one line of 2026 is too few on its own"),
    (["64.00", "62.00"], 7000, "its 2 lines of 2026 agree on no amount"),
], ids=["no line this year", "one", "two that differ"])
def test_five_lines_of_the_year_before_that_agree_on_no_amount_come_before_another_payers(tmp_path, kind, year, cents, words):
    """Five lines in 2025 at five amounts, and none, one or two that differ in 2026 (too few to size anything). The denial is
    worth the middle of the payer's own 2025 lines, $70.00, and the basis says of which year. It was sized by the payer's
    level against the fee schedule, above four of its five lines."""
    w, f = _denial(tmp_path, kind, year, APART)
    _worth(w, f, cents, f"own 2025 median for 99203 (unknown): the middle of its 5 lines that year, too far apart for a rate of its own; "
                        f"{words}")


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("year,cents,words", [
    (["64.00", "64.00"], 6400, "own 2026 amount for 99203"),
    (["64.00", "62.00", "66.00"], 6400, "the middle of its 3 lines that year, too few and too far apart"),
], ids=["two that agree", "three that differ"])
def test_the_years_own_few_lines_come_before_the_middle_of_the_year_before(tmp_path, kind, year, cents, words):
    """The guard: 2026's own lines, though fewer than five, say more about 2026 than 2025's five that agree on no amount."""
    w, f = _denial(tmp_path, kind, year, APART)
    _worth(w, f, cents, words, "2025")


@pytest.mark.parametrize("kind", KINDS)
def test_a_year_with_fewer_than_five_lines_still_takes_the_usual_rate_of_the_year_before(tmp_path, kind):
    """The guard: three lines of 2026 that differ, and 2025's usual rate of $80.00 on ten lines: that rate, as before."""
    w, f = _denial(tmp_path, kind, ["64.00", "62.00", "66.00"], ["80.00"] * 10)
    _worth(w, f, 8000, "usual 2025 rate for 99203")
