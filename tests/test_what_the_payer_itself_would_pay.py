"""What a cut, a lowered visit or a refusal only EMA shows is worth to the practice (24 Dec 2026, the hand read of the billers' list).

A cut is asked for as the cut alone: not a bonus the payer shows apart, and not the 2 percent Medicare keeps. A patient who is a
Qualified Medicare Beneficiary owes no share, so only the payer's part counts. A refusal EMA alone shows is priced by what the payer
allowed on the same claim, and a visit paid at a lower level is short of the rest, not of the whole price.

Everything here is invented: names, member numbers, claim ids, traces and amounts. The remittance tests run on both kinds of store."""
from __future__ import annotations

import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import part_cut, states, story  # noqa: E402
from tests.test_bundled_in_part import KY, SIG, TODAY, bill, cut_line, full_line  # noqa: E402
from tests.test_ema_wiring import adj, charge, pay  # noqa: E402
from tests.test_every_dollar_listed import LINK, KINDS, P, SVC, _items, _load, _ema_world, ema_env  # noqa: E402,F401
from tests.test_sizes_and_rates import World, clean, kind, sv  # noqa: E402,F401

HUMANA = dict(payer="HUMANA", payer_id="61101")


# ============================================================================================================= the cut alone
def cut_world(w, others="", paid="150.00", pr="0.00", *, allowed="150.00", cut="90.00", visit_on="20260415", usual="240.00", mods=""):
    """Medicare allows 77280 at `usual`; one patient's was allowed $150.00 with the day's $90.00 visit taken off it as bundled."""
    w.remit(clean(100, 30, "77280", "300.00", usual, cfi="MB"), "20260301", **KY)
    w.remit([bill(901, 1, full_line("99213", "150.00", "90.00", mods=mods), "150.00", "90.00")], visit_on, **KY)
    w.remit([bill(902, 1, cut_line("77280", "300.00", allowed, cut, others=others, paid=paid), "300.00", paid, pr=pr)], "20260415", **KY)
    w.run(TODAY)
    return w.one(f"signal = '{SIG}'")


def test_the_two_percent_medicare_keeps_comes_off_a_cut(tmp_path, kind):  # noqa: F811
    """$90.00 cut. The line was paid $117.60: 80 percent of its $150.00 less 2 percent ($2.40). Given back, the cut brings $88.56."""
    w = World(tmp_path, kind)
    f = cut_world(w, others="CAS*PR*2*30.00~CAS*CO*253*2.40~", paid="117.60", pr="30.00")
    assert (f["shortfall_cents"], f["expected_cents"]) == (8856, 23856), (f["shortfall_cents"], f["ev"])
    assert "2 percent" in f["ev"]["basis"] and "$88.56 of it owed" in f["title"], (f["title"], f["ev"]["basis"])
    w.store.close()


def test_a_bonus_is_no_part_of_a_cut(tmp_path, kind):  # noqa: F811
    """The usual $250.00 holds the bonus the payer shows apart on this line ($10.00 under a negative CO-144): the price before the cut is
    $240.00, and the cut's $90.00 is all that is missing. With no bonus on the line, its price is $10.00 low as well."""
    w = World(tmp_path, kind)
    f = cut_world(w, others="CAS*CO*144*-10.00~", paid="160.00", usual="250.00")
    assert f["shortfall_cents"] == 9000 and "under_usual" not in f["ev"]["part_cut"], (f["shortfall_cents"], f["ev"])
    w.store.close()


def test_without_a_bonus_the_low_price_is_asked_for_with_the_cut(tmp_path, kind):  # noqa: F811
    w = World(tmp_path, kind)
    f = cut_world(w, usual="250.00")
    assert f["shortfall_cents"] == 10000 and f["ev"]["part_cut"]["under_usual"] == 1000, (f["shortfall_cents"], f["ev"])
    w.store.close()


@pytest.mark.parametrize("visit_on,said", [("20260310", "came first"), ("20260505", "came later")])
def test_a_reopening_runs_a_year_from_the_answer_of_the_claim_that_is_reopened(tmp_path, kind, visit_on, said):  # noqa: F811
    """The modifier 25 belongs on the visit, on a claim Medicare answered on another day than the treatment: the year to reopen it runs
    from the visit's answer."""
    w = World(tmp_path, kind)
    f = cut_world(w, visit_on=visit_on)
    item = dict(w.store.conn.execute("SELECT * FROM findings WHERE finding_id = ?", (f["finding_id"],)).fetchone())
    day = dt.date(int(visit_on[:4]), int(visit_on[4:6]), int(visit_on[6:]))
    got = [x for x in states.windows(item) if x["process"] == "reopening"]
    assert [x["date"] for x in got] == [(day + dt.timedelta(days=states.REOPENING_DAYS)).isoformat()], got
    _a, steps, _w, _b = part_cut.step(item, lambda c: f"${(c or 0) / 100:.2f}", str, "the portal")
    assert any(said in x and day.isoformat() in x for x in steps), steps
    w.store.close()


def test_a_reopening_of_the_lines_own_claim_runs_from_its_own_answer(tmp_path, kind):  # noqa: F811
    """The other service carried its modifier, and Medicare has taken back what it paid for it since: the claim to reopen is the line's."""
    w = World(tmp_path, kind)
    f = cut_world(w, visit_on="20260310")
    item = dict(w.store.conn.execute("SELECT * FROM findings WHERE finding_id = ?", (f["finding_id"],)).fetchone())
    ev = dict(f["ev"], part_cut=dict(f["ev"]["part_cut"], fix={"add": "25", "to": "99213", "done": "2026-05-01", "as": "25"}))
    assert part_cut.reopened_from(dict(item, evidence=ev)) is None
    assert part_cut.reopened_from(item) == "2026-03-10"
    w.store.close()


# ======================================================================================= a Qualified Medicare Beneficiary's payment
def test_a_cut_of_a_beneficiarys_service_is_worth_the_payers_part_alone(tmp_path, kind):  # noqa: F811
    """N782: the patient has Medicaid too and is never billed. Of the $90.00 cut Medicare pays 80 percent less its 2: $70.56, on the list
    and in the drawer."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "77280", "300.00", "240.00", cfi="MB"), "20260301", **KY)
    w.remit([bill(901, 1, full_line("99213", "150.00", "90.00"), "150.00", "90.00")], "20260415", **KY)
    w.remit([bill(902, 1, cut_line("77280", "300.00", "150.00", "90.00", others="CAS*PR*2*30.00~CAS*CO*253*2.40~", paid="117.60") + "LQ*HE*N782~",
                  "300.00", "117.60", pr="30.00")], "20260415", **KY)
    w.run(TODAY)
    f = w.one(f"signal = '{SIG}'")
    assert f["shortfall_cents"] == 7056, (f["shortfall_cents"], f["ev"])
    nxt = story.next_step(w.store.conn, f["finding_id"], today=TODAY)
    assert nxt["expected_cents"] == 7056 and "$70.56 more" in nxt["action"], (nxt["expected_cents"], nxt["action"])
    w.store.close()


@pytest.mark.parametrize("remark,short", [("LQ*HE*N782~", 2979), ("", 3800)], ids=["a beneficiary", "anyone else"])
def test_a_lowered_visit_of_a_beneficiary_is_worth_the_plans_part_of_the_gap(tmp_path, kind, remark, short):  # noqa: F811
    """A Medicare Advantage plan answered a 99214 ($118.00) as a 99213 ($80.00): $62.72 paid, $16.00 the patient's, $1.28 kept."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "99213", "150.00", "80.00", cfi="16") + clean(200, 30, "99214", "200.00", "118.00", cfi="16"), "20260301", **HUMANA)
    line = ("SVC*HC:99213*200.00*62.72**1*HC:99214~DTM*472*20260401~CAS*CO*45*120.00**253*1.28~CAS*PR*2*16.00~AMT*B6*80.00~" + remark)
    w.remit([bill(902, 1, line, "200.00", "62.72", cfi="16", pr="16.00")], "20260415", **HUMANA)
    w.run(TODAY)
    f = w.one("category = 'downcoding'")
    assert f["shortfall_cents"] == short and f["expected_cents"] == 11800, (f["shortfall_cents"], f["expected_cents"], f["ev"])
    w.store.close()


# ============================================================================================================ only EMA shows it
def ema_items(tmp_path, kind, rows, rate=None, ratio=None):  # noqa: F811
    from remitwatch import ema_checks as ec
    s, lg = _ema_world(tmp_path, kind)
    try:
        _load(s, lg, tmp_path, SVC, rows)
        return [i for i in ec.ema_denials(s.conn, today=(SVC + dt.timedelta(days=60)).isoformat(), rate=rate, ratio=ratio) if i["key_parts"][0] == LINK]
    finally:
        lg.close()
        s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_refusal_ema_shows_is_priced_by_what_the_payer_allowed_on_the_same_claim(tmp_path, kind, ema_env):  # noqa: F811
    """No usual price for 17000. On the same claim the payer allowed 99213 $60.00 of its $100.00: the refused $80.00 is worth $48.00,
    before any share it paid of the code's charges elsewhere, and never 45 percent of the charge."""
    on = SVC + dt.timedelta(days=30)
    kw = dict(patient=2, svc=SVC, primary=P["commercial"], status="Payment Pending", payer=P["commercial"])
    rows = [charge(LINK, cpt="17000", amount=80, **kw), adj(LINK, "CO-16", 80, cpt="17000", posted=on, **kw),
            charge(LINK, cpt="99213", amount=100, allowed=60, **kw), pay(LINK, "PAPER-1", 60, cpt="99213", posted=on, allowed=60, **kw),
            adj(LINK, "CO-45", 40, cpt="99213", posted=on, contractual=True, allowed=60, **kw)]
    got = ema_items(tmp_path, kind, rows, ratio=lambda g, c: 0.9)
    assert [(i["expected_cents"], i["shortfall_cents"]) for i in got] == [(4800, 4800)], [i["evidence"] for i in got]
    assert "60%" in str(got[0]["evidence"]) and "this claim" in str(got[0]["evidence"]), got[0]["evidence"]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("code, beside, allowed, worth, why", [
    ("11442", "13152", 540, 4500, "the day's repair is worth more and was paid: the second procedure's half"),
    ("11442", "17000", 27, 9000, "the day's other procedure is worth less: this one is the first"),
    ("99213", "13152", 540, 9000, "a visit is never cut as a later procedure"),
])
def test_that_price_is_a_later_procedures_beside_a_dearer_one_paid(tmp_path, kind, ema_env, code, beside, allowed, worth, why):  # noqa: F811
    """No usual price for the refused $100.00. On its claim the payer allowed 90 percent of the other procedure's charge and paid it: the
    price alone is $90.00, and beside a dearer procedure of the day the payer pays half of it (an excision stood in Work now at its whole
    price beside a repair paid in full, 29 Dec 2026)."""
    on = SVC + dt.timedelta(days=30)
    kw = dict(patient=2, svc=SVC, primary=P["commercial"], status="Payment Pending", payer=P["commercial"])
    billed = round(allowed / 0.9)
    rows = [charge(LINK, cpt=code, amount=100, **kw), adj(LINK, "CO-16", 100, cpt=code, posted=on, **kw),
            charge(LINK, cpt=beside, amount=billed, allowed=allowed, **kw), pay(LINK, "PAPER-1", allowed, cpt=beside, posted=on, allowed=allowed, **kw),
            adj(LINK, "CO-45", billed - allowed, cpt=beside, posted=on, contractual=True, allowed=allowed, **kw)]
    got = ema_items(tmp_path, kind, rows)
    assert [(i["expected_cents"], i["shortfall_cents"]) for i in got] == [(worth, worth)], (why, [i["evidence"] for i in got])


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("reason,short", [("CO-186", 7800), ("CO-16", 11800)])
def test_a_visit_ema_shows_paid_at_a_lower_level_is_short_of_the_rest_alone(tmp_path, kind, ema_env, reason, short):  # noqa: F811
    """The payer pays 99215 $118.00. It paid $40.00 at a lower level and posted the rest of the $200.00 charge under CO-186 a day later:
    $78.00 is missing. A refusal for another reason beside a payment is no lower level: what the denial took bounds it."""
    d30, d31 = SVC + dt.timedelta(days=30), SVC + dt.timedelta(days=31)
    kw = dict(cpt="99215", patient=2, svc=SVC, primary=P["commercial"], status="Payment Pending", payer=P["commercial"])
    rows = [charge(LINK, amount=200, **kw), pay(LINK, "PAPER-1", 40, posted=d30, **kw), adj(LINK, reason, 160, posted=d31, **kw)]
    got = ema_items(tmp_path, kind, rows, rate=lambda g, c, y: 11_800)
    assert [i["shortfall_cents"] for i in got] == [short], [i["evidence"] for i in got]
    assert ("lower level" in str(got[0]["evidence"])) == (reason == "CO-186"), got[0]["evidence"]
