"""
What a payer pays a PA or NP is not what it pays a physician (85 percent of it, at most payers), so where a denial is sized
from the payer's own lines, a physician's denial never takes a PA's or NP's amount, a PA's or NP's own amount is never cut a
second time, and lines that agree on no amount are read by their middle before an older year's few (the review of 22 Dec
2026). Each case runs on the server's file store and on the serverless compact store. Invented data only.
"""
from __future__ import annotations

import json

import pytest

from tests.test_plan_rates import DR, NR, claim, many, types
from tests.test_sizes_and_rates import DOC, NP, World, sv

SPLIT = [("100.00", 4), ("95.00", 3), ("98.00", 3)]         # ten physicians' lines that agree on no amount: the middle is $98.00
PAYER = {"payer": "BIGCO HEALTH", "payer_id": "BIG01"}


def denials(tmp_path, kind: str, old=(), old_np=(), new=(), new_np=(), code: str = "11102", charge: str = "250.00", np_visit: str = "68.00",
            words: bool = False, older=()) -> tuple:
    """What the denial of a physician's line and of a PA's or NP's line of `code` in February 2026 are each worth, in cents.
    `old` and `new`: [(amount allowed, lines)] the payer paid physicians for it in June 2025 and January 2026; `old_np` and
    `new_np`: the same for PAs and NPs. In 2026 the payer pays them 85 percent of a physician's rate for a visit (`np_visit`:
    $80.00 is the physicians' own). `older`: what it paid physicians in June 2024. `words`: what each amount rests on, too."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1), (NP, "108.63", NR, 40))
    at = [1000]

    def paid(rows, dos, **kw):
        out = []
        for amount, n in rows:
            out += many(at[0], n, code, charge, amount, dos=dos, **kw)
            at[0] += n
        return out
    by_np = {"npi": NP, "prov": NR}
    if older:
        w.remit(paid(older, "20240610"), "20240701", **PAYER)
    before = paid(old, "20250610") + paid(old_np, "20250610", **by_np)
    if before:
        w.remit(before, "20250701", **PAYER)
    w.remit(many(3000, 25, "99213", "150.00", "80.00", dos="20260120") + many(3100, 15, "99213", "150.00", np_visit, dos="20260120", **by_np)
            + paid(new, "20260120") + paid(new_np, "20260120", **by_np), "20260201", **PAYER)
    day = "20260210"
    line = lambda: sv(code, charge, "0.00", None, "1", f"CAS*CO*197*{charge}~", day)      # noqa: E731
    w.remit([claim(5000, line(), charge, "0.00", dos=day), claim(5001, line(), charge, "0.00", dos=day, **by_np)], "20260310", **PAYER)
    w.run(today="2026-04-01")
    got = {r["patient_control_number"]: (r["shortfall_cents"], json.dumps(json.loads(r["evidence"]))) for r in w.rows("signal LIKE 'DENIED%'")}
    w.store.close()
    return tuple(got[k] if words else got[k][0] for k in sorted(got))


@pytest.mark.parametrize("kind", ["file", "compact"])
@pytest.mark.parametrize("case,want", [
    # last year's physicians agree on no amount and most of its lines are a PA's or NP's
    (dict(old=SPLIT, old_np=[("85.00", 40)]), (9800, 8500)),
    # this year's only lines are a PA's or NP's: two of them, or four
    (dict(old=SPLIT, new_np=[("85.00", 2)]), (9800, 8500)),
    (dict(old=SPLIT, new_np=[("85.00", 4)]), (9800, 8500)),
    # one physician's line beside three of a PA's or NP's
    (dict(old=SPLIT, new=[("101.00", 1)], new_np=[("85.00", 3)]), (9800, 8500)),
], ids=["last_year", "two_this_year", "four_this_year", "one_physician_among_them"])
def test_a_physicians_denial_never_takes_a_pa_or_np_amount_and_theirs_is_never_cut_twice(tmp_path, kind, case, want):
    assert denials(tmp_path, kind, **case) == want


IN_FULL = {"np_visit": "80.00"}                             # a payer that pays its PAs and NPs the physicians' amount


@pytest.mark.parametrize("kind", ["file", "compact"])
@pytest.mark.parametrize("case,want", [
    # one physician's line and one of a PA's or NP's at the same amount: two lines that agree, this year's or last year's
    (dict(IN_FULL, new=[("100.00", 1)], new_np=[("100.00", 1)]), (10000, 10000)),
    (dict(IN_FULL, old=[("100.00", 1)], old_np=[("100.00", 1)]), (10000, 10000)),
    # the second procedures of the day, paid at half: read beside the full amounts of the others
    (dict(IN_FULL, new=[("100.00", 2)], new_np=[("50.00", 2)]), (10000, 10000)),
    (dict(IN_FULL, new=[("50.00", 2)], new_np=[("100.00", 2)]), (10000, 10000)),
    (dict(new=[("100.00", 2)], new_np=[("42.50", 2)]), (10000, 8500)),
    (dict(new=[("50.00", 2)], new_np=[("85.00", 2)]), (8500, 8500)),
], ids=["one_of_each", "one_of_each_last_year", "np_halves_in_full", "physicians_halves_in_full", "np_halves", "physicians_halves"])
def test_few_lines_of_both_are_read_beside_each_other(tmp_path, kind, case, want):
    """Read apart, a payer's few lines lost what they say together: a payer that pays its PAs and NPs in full had no amount of
    its own from one line of each, and two second procedures paid at half stood for the full amount ($50.00 for $100.00)."""
    assert denials(tmp_path, kind, **case) == want


@pytest.mark.parametrize("kind", ["file", "compact"])
@pytest.mark.parametrize("case,want", [
    # a PA's or NP's two lines of last year, and physicians' of the year before
    (dict(older=[("64.40", 2)], old_np=[("81.60", 2)]), (6440, 8160)),
    # last year's seven lines agree on nothing: a PA's or NP's one second procedure at half ($40.80) is no rate for theirs
    (dict(old=[("91.20", 1), ("48.00", 2), ("96.00", 1)], old_np=[("77.52", 1), ("81.60", 1), ("40.80", 1)]), (7752, 7752)),
], ids=["their_own_nearer_year", "one_half_is_no_rate"])
def test_what_too_few_lines_cannot_say(tmp_path, kind, case, want):
    assert denials(tmp_path, kind, **case) == want


@pytest.mark.parametrize("kind", ["file", "compact"])
@pytest.mark.parametrize("plan_np,want", [((), 5100), ((("52.00", 2),), 5200)], ids=["the plan paid physicians alone", "the plan paid them too"])
def test_a_plans_own_lines_come_before_another_plans_pa_np_lines(tmp_path, kind, plan_np, want):
    """An employer plan pays 60 percent of the payer's network rates, on a schedule of its own, and allowed three physicians $60.00 for a
    biopsy; two PAs of the network were allowed $85.00. The plan's denial of a PA's biopsy is worth 85 percent of its own $60.00, or
    what it paid PAs itself: never the network's $85.00, more than the plan pays a physician."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1), (NP, "108.63", NR, 40))
    day, group, at, book = "20260120", "00GRP777", 3000, []
    by_np = {"npi": NP, "prov": NR}
    for code, charge, full in (("99213", "150.00", 80), ("99214", "223.65", 120), ("99203", "250.00", 110)):
        for share, plan in ((1, {}), (0.6, {"group": group})):
            for tier, n, who in ((1, 25, {}), (0.85, 12, by_np)):
                book += many(at, n, code, charge, f"{full * share * tier:.2f}", dos=day, **plan, **who)
                at += n
    for rows, more in (((("60.00", 3),), {"group": group}), (plan_np, {"group": group, **by_np}), ((("85.00", 2),), by_np)):
        for amount, n in rows:
            book += many(at, n, "11102", "250.00", amount, dos=day, **more)
            at += n
    w.remit(book, "20260201", **PAYER)
    denied = sv("11102", "250.00", "0.00", None, "1", "CAS*CO*197*250.00~", "20260210")
    w.remit([claim(5000, denied, "250.00", "0.00", dos="20260210", group=group),
             claim(5001, denied, "250.00", "0.00", dos="20260210", group=group, **by_np)], "20260310", **PAYER)
    w.run(today="2026-04-01")
    got = {r["patient_control_number"]: r["shortfall_cents"] for r in w.rows("signal LIKE 'DENIED%'")}
    w.store.close()
    assert sorted(got.values()) == sorted([6000, want]), got


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_the_words_say_whose_lines_an_amount_rests_on(tmp_path, kind):
    """Physicians were paid $100.00 and $95.00, which agree on nothing; two PA or NP lines $85.00. Both denials rest on those
    two, and the words say so: never that the payer's lines are all a PA's or NP's."""
    for cents, why in denials(tmp_path, kind, new=[("100.00", 1), ("95.00", 1)], new_np=[("85.00", 2)], words=True):
        assert cents == 8500 and "2 of its 2 PA/NP lines" in why and "all a PA" not in why, why


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_pa_and_np_lines_alone_are_still_the_payers_own_money(tmp_path, kind):
    """The payer's only lines of the code are a PA's or NP's: what it pays them sizes both denials, before any other payer's
    amount, and their own is not cut again."""
    assert denials(tmp_path, kind, new_np=[("85.00", 2)]) == (8500, 8500)


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_last_years_middle_comes_before_an_older_years_few_lines(tmp_path, kind):
    """Last year's 40 lines agree on no amount (the middle is $84.00); two lines of the year before paid $70.00. The denial is
    worth last year's middle, never two older lines' price."""
    w = World(tmp_path, kind)
    n = 1000
    for year, rows in (("2024", [("70.00", 2)]), ("2025", [("84.00", 18), ("80.00", 16), ("90.00", 6)])):
        cl = []
        for amount, k in rows:
            cl += many(n, k, "99203", "250.00", amount, dos=f"{year}0610")
            n += k
        w.remit(cl, f"{year}0701", **PAYER)
    day = "20260210"
    w.remit([claim(5000, sv("99203", "250.00", "0.00", None, "1", "CAS*CO*197*250.00~", day), "250.00", "0.00", dos=day)], "20260310", **PAYER)
    w.run(today="2026-04-01")
    (f,) = w.rows("signal LIKE 'DENIED%'")
    w.store.close()
    assert f["shortfall_cents"] == 8400, json.loads(f["evidence"]).get("expected_basis")
