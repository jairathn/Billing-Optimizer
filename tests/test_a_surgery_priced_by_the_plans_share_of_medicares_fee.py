"""
The price of a surgery a plan has paid in full too seldom to show one (1 Jan 2027).

A Medicare Advantage plan that allows one share of Medicare's published fee on every service has a price for a skin graft it has paid once, too. Without it
the day's procedures could not be ranked: the office's Mohs paid in full and the surgery center's dearer graft at half looked right, and a day with both at
half showed nothing owed on the graft.

Here the plan allows 90% of Medicare's Kentucky fee (80% of it to a nurse practitioner). Medicare's fees are the published ones; patients, claims, shares and
charges are invented.
"""
from __future__ import annotations

import json

import pytest

from remitwatch import fee_share, story
from remitwatch.mpfs import medicare_amount
from tests.test_day_ranking import HUM, short_items
from tests.test_plan_rates import DR, NR, _site_837, claim, pcn, types, visit
from tests.test_short_payments_of_several_units import letter
from tests.test_sizes_and_rates import DOC, NP, World, sv

TODAY = "2026-08-15"
OFFICE = ("99213", "99214", "11102", "17000", "17110", "17311", "11900")
CENTER = ("13121", "14021", "14041", "14060", "12032", "13101")
GRAFT, MOHS = "15240", "17311"


@pytest.fixture(params=["file", "compact"])
def w(request, tmp_path):
    got = World(tmp_path, request.param)
    types(got, (DOC, "127.80", DR, 1), (NP, "108.63", NR, 40))
    yield got
    got.store.close()


def fee(code, there=False, part=0.9, half=False):
    cents = int(part * medicare_amount("2026", "KY", code, facility=there) + 0.5)
    return f"{(cents / 2 if half else cents) / 100:.2f}"


def paid(i, code, *, there=False, half=False, pat=None, part=0.9, **kw):
    return visit(i, code, "2500.00", fee(code, there, part, half), cfi="16", pos="24" if there else "11", pat=pat, **kw)


def the_plan(w, *, office=4, center=3, part=0.9, off=0):
    """What the plan allowed on other patients: `off` cents away from its share on every line (a plan that prices another way)."""
    claims = [paid(200 + 10 * j + k, code, part=part) for j, code in enumerate(OFFICE) for k in range(office)]
    claims += [paid(400 + 10 * j + k, code, there=True, part=part) for j, code in enumerate(CENTER) for k in range(center)]
    if off:
        claims = [visit(200 + 10 * j + k, code, "2500.00", f"{float(fee(code)) + off * (j + 1) + k:.2f}", cfi="16") for j, code in enumerate(OFFICE) for k in range(office)]
        claims += [visit(400 + 10 * j + k, code, "2500.00", f"{float(fee(code, True)) - off * (j + 1) - k:.2f}", cfi="16", pos="24")
                   for j, code in enumerate(CENTER) for k in range(center)]
    w.remit(claims, "20260420", **HUM)


def owed(w):
    w.run(today=TODAY)
    return [(p, code, short) for _s, p, code, _e, short in short_items(w)]


def cents(x):
    return int(round(float(x) * 100))


HALF_GRAFT, HALF_MOHS = cents(fee(GRAFT, True, half=True)), cents(fee(MOHS, half=True))


def test_the_dearer_graft_at_half_beside_a_mohs_in_full(w):
    the_plan(w)
    w.remit([paid(800, MOHS, pat=800), paid(801, GRAFT, there=True, half=True, pat=800)], "20260610", **HUM)
    (who, code, short), = owed(w)
    assert (who, code) == (pcn(801), GRAFT) and abs(short - (HALF_GRAFT - HALF_MOHS)) <= 2, (who, code, short)
    f = w.one("signal = 'UNDERPAID_VS_OWN_RATE'")
    assert f["ev"]["highest_valued"] and f["ev"][fee_share.KEY]["percent"] == 90 and f["ev"][fee_share.KEY]["setting"] == "facility", f["ev"]
    assert f["ev"][fee_share.KEY]["state"] == "KY" and f["expected_cents"] == cents(fee(GRAFT, True))


def test_both_at_half_is_the_grafts_missing_half(w):
    the_plan(w)
    w.remit([paid(800, MOHS, half=True, pat=800), paid(801, GRAFT, there=True, half=True, pat=800)], "20260610", **HUM)
    (who, code, short), = owed(w)
    assert (who, code) == (pcn(801), GRAFT) and abs(short - HALF_GRAFT) <= 2, (who, code, short)


def test_the_page_and_the_letter_say_where_the_price_comes_from(w):
    the_plan(w)
    w.remit([paid(800, MOHS, half=True, pat=800), paid(801, GRAFT, there=True, half=True, pat=800)], "20260610", **HUM)
    w.run(today=TODAY)
    f = w.one("signal = 'UNDERPAID_VS_OWN_RATE'")
    said = story.explain(w.store.conn, f["finding_id"], today=TODAY)["verdict"]["sentence"]
    fee_ = f"${medicare_amount('2026', 'KY', GRAFT, facility=True) / 100:.2f}"
    for words in (f"has seldom paid {GRAFT} in full, so this price is read from Medicare's fee: in 2026 it allowed 90% of that fee", "on 19 of its 19 payments",
                  "at a surgery center or hospital", f"Medicare's fee for {GRAFT} is {fee_}", "was the highest-valued procedure of the day"):
        assert words in said, (words, said)
    text = letter(f)
    for words in (f"is ${f['expected_cents'] / 100:.2f}, 90% of the Medicare fee of {fee_}, the share the plan allowed, in full or halved", "on 19 of its 19 payments",
                  "for one service done in a facility."):
        assert words in text, (words, text)
    assert "—" not in said + text


def test_a_graft_in_the_office_is_priced_by_the_office_fee(w):
    the_plan(w)
    w.remit([paid(800, MOHS, pat=800), paid(801, GRAFT, half=True, pat=800)], "20260610", **HUM)
    (who, code, short), = owed(w)
    assert (who, code) == (pcn(801), GRAFT) and abs(short - (cents(fee(GRAFT, half=True)) - HALF_MOHS)) <= 2
    f = w.one("signal = 'UNDERPAID_VS_OWN_RATE'")
    assert f["ev"][fee_share.KEY]["setting"] == "office" and "done in the office" in letter(f)


def test_a_claim_the_surgery_center_billed_under_an_office_place_of_service(w):
    the_plan(w)
    half = visit(801, GRAFT, "2500.00", fee(GRAFT, True, half=True), cfi="16", pos="11", pat=800)
    w.remit([paid(800, MOHS, pat=800), half], "20260610", **HUM)
    _site_837(w, [(801, "24")])
    (who, code, short), = owed(w)
    assert (who, code) == (pcn(801), GRAFT) and abs(short - (HALF_GRAFT - HALF_MOHS)) <= 2, (who, code, short)


@pytest.mark.parametrize("case", ["the plan has no one share", "too few lines show it", "a cheaper repair", "not half", "add-on"])
def test_nothing_is_called_short_without_proof(w, case):
    the_plan(w, center=1 if case == "too few lines show it" else 3, off=7 if case == "the plan has no one share" else 0)
    code = {"a cheaper repair": "12051", "add-on": "14302"}.get(case, GRAFT)
    other = paid(801, code, there=True, half=True, pat=800)
    if case == "not half":
        other = visit(801, GRAFT, "2500.00", f"{float(fee(GRAFT, True)) * 0.7:.2f}", cfi="16", pos="24", pat=800)
    w.remit([paid(800, MOHS, pat=800), other], "20260610", **HUM)
    assert owed(w) == []


@pytest.mark.parametrize("case, listed", [("half", True), ("most of its payments follow no share", False), ("not half", False), ("less than half", False), ("an add-on", False)])
def test_alone_that_day_only_exactly_half_of_a_share_most_payments_follow_is_short(w, case, listed):
    """With nothing else on file that day, half of the price is money missing. Any other cut has a reason of its own, an add-on is never halved as a later
    procedure, and a share that fewer than six payments in ten follow is no price."""
    the_plan(w)
    if case == "most of its payments follow no share":
        w.remit([visit(1000 + 10 * j + k, code, "2500.00", f"{float(fee(code, True)) * (0.61 + 0.07 * k + 0.01 * j):.2f}", cfi="16", pos="24")
                 for j, code in enumerate(CENTER) for k in range(5)], "20260421", **HUM)
    code, part = ("14302" if case == "an add-on" else GRAFT), {"not half": 0.7, "less than half": 0.3}.get(case, 0.5)
    w.remit([visit(801, code, "2500.00", f"{float(fee(code, True)) * part:.2f}", cfi="16", pos="24", pat=800)], "20260610", **HUM)
    assert [x[:2] for x in owed(w)] == ([(pcn(801), GRAFT)] if listed else []), case


def odd_lines(kind, n=45):
    """Payments that say nothing of the plan's price for one service: a second insurer's part, an assistant's, two units, a part of the service."""
    out = []
    for k in range(n):
        code, i = CENTER[k % len(CENTER)], 1200 + k
        full = float(fee(code, True))
        if kind == "second insurer":
            out.append(visit(i, code, "2500.00", f"{full * 0.2:.2f}", cfi="16", pos="24", status="2"))
        elif kind == "two units":
            out.append(claim(i, sv(code, "2500.00", f"{full * 2.4:.2f}", f"{full * 2.4:.2f}", "2", f"CAS*CO*45*{2500 - full * 2.4:.2f}~"), "2500.00", f"{full * 2.4:.2f}", cfi="16", pos="24"))
        else:
            out.append(visit(i, code, "2500.00", f"{full * 0.16:.2f}", cfi="16", pos="24", mods={"assistant": "80", "a part of the service": "26"}[kind]))
    return out


@pytest.mark.parametrize("kind", ["second insurer", "two units", "assistant", "a part of the service"])
def test_payments_for_anything_but_one_whole_service_leave_the_share_as_it_is(w, kind):
    """45 such payments beside the plan's 18 ordinary ones: counted among them, no share would be followed by six in ten."""
    the_plan(w)
    w.remit(odd_lines(kind), "20260421", **HUM)
    w.remit([paid(800, MOHS, pat=800), paid(801, GRAFT, there=True, half=True, pat=800)], "20260610", **HUM)
    assert [x[:2] for x in owed(w) if x[0] in (pcn(800), pcn(801))] == [(pcn(801), GRAFT)], kind


def test_a_share_shown_on_four_codes_is_no_price(w):
    """Twelve payments on four codes agree: two codes priced alike say little of a third one."""
    claims = [paid(400 + 10 * j + k, code, there=True) for j, code in enumerate(CENTER[:4]) for k in range(4)]
    w.remit(claims, "20260420", **HUM)
    w.remit([paid(800, MOHS, pat=800), paid(801, GRAFT, there=True, half=True, pat=800)], "20260610", **HUM)
    assert owed(w) == []


def test_half_of_the_centers_price_in_the_office_is_no_half_of_the_offices(w):
    """Nothing shows that the claim was the surgery center's: the office's price is the one to hold it to, and it was not halved."""
    the_plan(w)
    w.remit([visit(801, GRAFT, "2500.00", fee(GRAFT, True, half=True), cfi="16", pos="11", pat=800)], "20260610", **HUM)
    assert owed(w) == []


def test_where_its_own_payments_agree_on_no_price_the_share_is_the_price(w):
    """It paid the graft at three prices, none of them most of the time: by itself that shows nothing short."""
    the_plan(w)
    w.remit([visit(900 + k, GRAFT, "2500.00", f"{float(fee(GRAFT, True)) * (1, 0.5, 0.42)[k % 3]:.2f}", cfi="16", pos="24") for k in range(24)], "20260420", **HUM)
    w.remit([paid(800, MOHS, pat=800), paid(801, GRAFT, there=True, half=True, pat=800)], "20260610", **HUM)
    got = [x for x in owed(w) if x[0] == pcn(801)]
    assert [x[:2] for x in got] == [(pcn(801), GRAFT)] and abs(got[0][2] - (HALF_GRAFT - HALF_MOHS)) <= 2, got


def test_two_procedures_of_one_claim_both_at_half(w):
    """A corrected claim on which the plan halved both, with nothing else that day: the dearer one is owed in full."""
    the_plan(w)
    lines = "".join(sv(c, "2500.00", fee(c, half=True), fee(c, half=True), "1", f"CAS*CO*45*{2500 - float(fee(c, half=True)):.2f}~") for c in (GRAFT, "11602"))
    w.remit([claim(801, lines, "5000.00", f"{float(fee(GRAFT, half=True)) + float(fee('11602', half=True)):.2f}", pat=800, cfi="16")], "20260610", **HUM)
    (who, code, short), = owed(w)
    assert (who, code) == (pcn(801), GRAFT) and abs(short - cents(fee(GRAFT, half=True))) <= 2
    assert w.one("signal = 'UNDERPAID_VS_OWN_RATE'")["ev"]["highest_valued"]


@pytest.mark.parametrize("cheaper", [1, 0.5])
def test_the_claims_dearer_procedure_at_half(w, cheaper):
    """The cheaper one of the claim in full: the right order takes half of it back, and the rest is owed."""
    the_plan(w)
    small = f"{float(fee('11602')) * cheaper:.2f}"
    lines = "".join(sv(c, "2500.00", got, got, "1", f"CAS*CO*45*{2500 - float(got):.2f}~") for c, got in ((GRAFT, fee(GRAFT, True, half=True)), ("11602", small)))
    w.remit([claim(801, lines, "5000.00", f"{float(fee(GRAFT, True, half=True)) + float(small):.2f}", pat=800, cfi="16", pos="24")], "20260610", **HUM)
    got = owed(w)
    assert [x[:2] for x in got] == [(pcn(801), GRAFT)] and 0 < got[0][2] <= HALF_GRAFT + 2, got


def test_a_nurse_practitioners_share_is_their_own(w):
    """The plan pays a nurse practitioner 80% of the fee: half of that is the later procedure's share, and their own price is what is owed."""
    the_plan(w)
    w.remit([paid(600 + 10 * j + k, code, part=0.8, npi=NP, prov=NR) for j, code in enumerate(OFFICE) for k in range(4)], "20260420", **HUM)
    w.remit([paid(800, "11102", pat=800, part=0.8, npi=NP, prov=NR), paid(801, "11602", half=True, pat=800, part=0.8, npi=NP, prov=NR)], "20260610", **HUM)
    (who, code, short), = owed(w)
    f = w.one("signal = 'UNDERPAID_VS_OWN_RATE'")
    assert (who, code) == (pcn(801), "11602") and f["ev"][fee_share.KEY]["percent"] == 80 and f["expected_cents"] == cents(fee("11602", part=0.8))
    assert abs(short - (cents(fee("11602", part=0.8, half=True)) - cents(fee("11102", part=0.8, half=True)))) <= 2


def in_ema(w, link, i, code, *, person=7, facility=0, status="paid", svc="2026-04-01"):
    w.store.conn.execute("INSERT INTO ema_lines (link, svc, cpt, bill, person, facility, status_class) VALUES (?, ?, ?, ?, ?, ?, ?)",
                         (link, svc, code, pcn(i)[:9], person, facility, status))
    w.store.conn.commit()


@pytest.mark.parametrize("other, short", [(dict(), False), (dict(code="99213"), True), (dict(code="17312"), True), (dict(facility=1), True), (dict(status="void"), True),
                                          (dict(person=8), True), (dict(svc="2026-04-02"), True), (None, True)])
def test_a_half_alone_that_day_is_short_unless_modmed_shows_another_procedure(w, other, short):
    """The Mohs' own answer and claim are not on file: ModMed's charge for it says what the plan can have paid as the first."""
    the_plan(w)
    w.remit([paid(801, GRAFT, there=True, half=True, pat=800)], "20260610", **HUM)
    in_ema(w, 1, 801, GRAFT)
    if other is not None:
        in_ema(w, 2, 802, **{"code": MOHS, **other})
    got = owed(w)
    assert got == ([(pcn(801), GRAFT, HALF_GRAFT)] if short else []), got


def test_an_item_an_earlier_run_listed_leaves_by_name(w):
    """Listed while nothing showed the Mohs; once ModMed's charge is on file it leaves with that reason, never in silence."""
    from remitwatch import selfcheck
    the_plan(w)
    w.remit([paid(801, GRAFT, there=True, half=True, pat=800)], "20260610", **HUM)
    in_ema(w, 1, 801, GRAFT)
    assert len(owed(w)) == 1
    in_ema(w, 2, 802, MOHS)
    assert owed(w) == []
    (checks,), = w.store.conn.execute("SELECT checks FROM selfcheck_runs ORDER BY at DESC LIMIT 1").fetchall()
    assert json.loads(checks).get("vanished") == "ok", checks
    assert selfcheck


def test_the_price_the_plans_own_payments_show_stands(w):
    """25 clean lines show another price for the graft than the share would make: that one is used."""
    the_plan(w)
    w.remit([visit(900 + k, GRAFT, "2500.00", "700.00", cfi="16", pos="24") for k in range(25)], "20260420", **HUM)
    w.remit([paid(800, MOHS, pat=800), visit(801, GRAFT, "2500.00", "350.00", cfi="16", pos="24", pat=800)], "20260610", **HUM)
    (who, code, short), = owed(w)
    f = w.one("signal = 'UNDERPAID_VS_OWN_RATE'")
    assert (who, code) == (pcn(801), GRAFT) and f["expected_cents"] == 70000 and fee_share.KEY not in f["ev"]


def test_where_its_own_payments_show_the_same_price_the_item_speaks_of_them(w):
    the_plan(w)
    w.remit([paid(900 + k, GRAFT, there=True) for k in range(25)], "20260420", **HUM)
    w.remit([paid(800, MOHS, pat=800), paid(801, GRAFT, there=True, half=True, pat=800)], "20260610", **HUM)
    (who, code, short), = owed(w)
    f = w.one("signal = 'UNDERPAID_VS_OWN_RATE'")
    assert (who, code) == (pcn(801), GRAFT) and fee_share.KEY not in f["ev"] and f["expected_cents"] == cents(fee(GRAFT, True)), f["ev"]
