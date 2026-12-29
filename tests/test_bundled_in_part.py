"""
A line the payer paid in part and cut the rest of as "bundled" (the owner's decision of 22 Dec 2026, question 3: "Yes and explain
the cuts clearly for a biller to read it and not think it was just 'fine'").

The payer allows a service, then takes an amount off it under a bundling reason (CO-97, CO-B10, CO-234, CO-236). The lists passed
over every such line until then. What is held here:

- The money: what the payer itself allowed the service before the cut, never more than its usual amount for the units billed, never
  more than a later procedure's share where the day's procedures make it one, never more than the charge.
- The service it was bundled with: the one of the same person that day, on any bill, that the payer allowed exactly the cut; and the
  modifier the pair lacked (25 on a visit, 59 or XS on a pathology reading or another procedure).
- The window: a missing modifier is a clerical error Medicare reopens for a year; with the modifiers right it is a dispute.
- The words: the verdict, the step, the letter and the row say what was cut, why it looks normal, when it is right and what to do.
- What closes it: the payer's or another insurer's later payment of the rest.

Everything here is invented: payers' amounts, claim ids, patients, member numbers. Both store kinds.
"""
from __future__ import annotations

import os
import re
import sys
from datetime import date, timedelta

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import detect, story  # noqa: E402
from remitwatch import selfcheck as sc  # noqa: E402
from tests.test_sizes_and_rates import DDL_837, DOC, DOC2, World, clean, clm, kind, sv  # noqa: E402,F401

SIG = "BUNDLED_IN_PART"
DOS, TODAY = "20260401", "2026-05-20"
KY = dict(payer="KY MEDICARE", payer_id="15102")
ANTHEM_MA = dict(payer="ANTHEM MEDICARE ADVANTAGE", payer_id="ANTHMA")
KY_MEDICAID = dict(payer="KENTUCKY MEDICAID", payer_id="KYMCD")


def cut_line(code, charge, allowed, cut, *, carc="236", units="1", mods="", dos=DOS, others="", paid=None, later="0", group="CO"):
    """A line allowed `allowed` with `cut` taken off under `carc` (of `group`), `later` as a later procedure of the day (CO-59) and
    what is over them written down (CO-45)."""
    down = float(charge) - float(allowed) - float(cut) - float(later)
    cas = ((f"CAS*CO*45*{down:.2f}~" if down > 0.004 else "") + (f"CAS*CO*59*{later}~" if float(later) else "") + f"CAS*{group}*{carc}*{cut}~"
           + others)
    return sv(code, charge, allowed if paid is None else paid, allowed, units, cas, dos, mods)


def full_line(code, charge, allowed, *, units="1", mods="", dos=DOS):
    down = float(charge) - float(allowed)
    return sv(code, charge, allowed, allowed, units, f"CAS*CO*45*{down:.2f}~" if down > 0.004 else "", dos, mods)


def bill(n, i, lines, charge, paid, *, cfi="MB", dos=DOS, status="1", npi=None, pr="0.00"):
    """Bill `n` of patient `i`: a person's day can be spread over several bills."""
    kw = {"npi": npi} if npi else {}
    return clm(f"CB{n:07d}C017", status, charge, paid, lines, i=i, cfi=cfi, dos=dos, pr=pr, **kw)


def treatment_and_visit(w, *, mods="", carc="236", paid_on="20260415", day2=None):
    """Medicare allows 77280 at $240.00 (thirty lines). One patient has a visit that day on a bill of its own, allowed $90.00,
    and 77280 allowed $150.00: $90.00 taken off it as bundled."""
    w.remit(clean(100, 30, "77280", "300.00", "240.00", cfi="MB"), "20260301", **KY)
    w.remit([bill(901, 1, full_line("99213", "150.00", "90.00", mods=mods), "150.00", "90.00")], day2 or paid_on, **KY)
    w.remit([bill(902, 1, cut_line("77280", "300.00", "150.00", "90.00", carc=carc), "300.00", "150.00")], paid_on, **KY)


def items(w, where="1=1"):
    return w.rows(f"signal IN ('{SIG}', 'UNDERPAID_VS_OWN_RATE') AND ({where})")


# =============================================================================================== the money and the pair
def test_a_visit_taken_out_of_the_treatment_of_that_day_is_listed_with_its_name(tmp_path, kind):  # noqa: F811
    """The whole point: $90.00 off 77280 under CO-236 is exactly what the payer allowed for the 99213 of that day, on another
    bill, with no modifier 25. One item of $90.00, on the line that was cut, naming the visit, its bill and the modifier."""
    w = World(tmp_path, kind)
    treatment_and_visit(w)
    w.run(TODAY)
    f = w.one(f"signal = '{SIG}'")
    assert (f["procedure_code"], f["patient_control_number"]) == ("77280", "CB0000902C017")
    assert (f["expected_cents"], f["allowed_cents"], f["shortfall_cents"]) == (24000, 15000, 9000)
    assert (f["category"], f["carc"], f["work_state"], f["actionable"]) == ("underpayment", "236", "work_now", "correct_and_resubmit")
    got = f["ev"]["part_cut"]
    assert (got["cents"], got["carc"], got["price"]) == (9000, "236", 24000)
    assert got["with"] == {"code": "99213", "modifiers": "", "allowed": 9000, "bill": "CB0000901C017", "same_bill": False}
    assert got["fix"] == {"add": "25", "to": "99213"}
    assert "99213" in f["title"] and "bundled" in f["title"] and "$90.00" in f["title"], f["title"]
    assert len(items(w)) == 1
    w.store.close()


def test_the_same_line_keeps_one_id_whichever_way_it_is_short(tmp_path, kind):  # noqa: F811
    """The line's item has the id a short payment of the line has, so a rule that settles or retires one settles the other."""
    from remitwatch.detect import _fid
    w = World(tmp_path, kind)
    treatment_and_visit(w)
    w.run(TODAY)
    f = w.one(f"signal = '{SIG}'")
    assert f["finding_id"] == _fid("UNDERPAID_VS_OWN_RATE", f["line_key"])
    w.store.close()


@pytest.mark.parametrize("carc", ["97", "B10", "234", "236"])
def test_a_cut_that_names_nothing_is_still_listed(tmp_path, kind, carc):  # noqa: F811
    """Sixty biopsies allowed $100 and one billed at $200 paid $20: $80 written down as the contract's, $100 cut as bundled. The
    remittance would have allowed $120; the payer usually allows $100: $80 short, a dispute, with no service to name."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 60, "11102", "200.00", "100.00"), "20260301")
    w.remit([bill(901, 1, cut_line("11102", "200.00", "20.00", "100.00", carc=carc), "200.00", "20.00", cfi="12")], "20260415")
    w.run(TODAY)
    f = w.one(f"signal = '{SIG}'")
    assert (f["expected_cents"], f["shortfall_cents"], f["carc"], f["actionable"]) == (10000, 8000, carc, "appeal")
    assert f["ev"]["part_cut"] == {"cents": 10000, "carc": carc, "price": 12000}
    w.store.close()


def test_the_payers_own_price_before_the_cut_bounds_it(tmp_path, kind):  # noqa: F811
    """A line priced $98 by the payer where its usual amount is $100, with $30 of it cut: $30 was taken. The other $2 is under the 3
    percent any short payment is asked for from, so it is not asked for here either."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 60, "11102", "150.00", "100.00"), "20260301")
    w.remit([bill(901, 1, cut_line("11102", "150.00", "68.00", "30.00", carc="97"), "150.00", "68.00", cfi="12")], "20260415")
    w.run(TODAY)
    f = w.one(f"signal = '{SIG}'")
    assert (f["expected_cents"], f["shortfall_cents"]) == (9800, 3000)
    assert "under_usual" not in f["ev"]["part_cut"]
    w.store.close()


def priced_and_cut(w, price, cut, *, visit="90.00"):
    """Medicare's usual amount for 77280 is $240.00 (thirty lines). Here it priced one at `price` (CO-45) and took `cut` off that as
    bundled, beside a visit of its own bill allowed `visit`."""
    allowed = f"{float(price) - float(cut):.2f}"
    w.remit(clean(100, 30, "77280", "300.00", "240.00", cfi="MB"), "20260301", **KY)
    w.remit([bill(901, 1, full_line("99213", "150.00", visit), "150.00", visit)], "20260415", **KY)
    w.remit([bill(902, 1, cut_line("77280", "300.00", allowed, cut, carc="97"), "300.00", allowed)], "20260415", **KY)


@pytest.mark.parametrize("cut,denied,signal", [("5.00", "233.00", "DENIED_AUTH"), ("40.00", "198.00", SIG)], ids=["a_small_cut", "a_larger_cut"])
def test_a_line_denied_for_authorization_and_cut_a_little_asks_for_all_that_is_missing(tmp_path, kind, cut, denied, signal):  # noqa: F811
    """Medicare usually allows 77280 $240.00. It allowed $2.00: $233.00 denied for authorization (CO-197) and $5.00 cut as bundled. That is a
    denial, and asks for the $238.00. (The cut's item took its place and asked for the $5.00; the $233.00 was on no list, and the
    weekly check read the line as listed.) A larger cut has the item, for the same $238.00."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "77280", "300.00", "240.00", cfi="MB"), "20260301", **KY)
    line = cut_line("77280", "300.00", "2.00", cut, carc="97", later="0", others=f"CAS*CO*197*{denied}~", paid="2.00")
    w.remit([bill(902, 1, line.replace(f"CAS*CO*45*{298 - float(cut):.2f}~", "CAS*CO*45*60.00~"), "300.00", "2.00")], "20260415", **KY)
    w.run(TODAY)
    f = w.one("procedure_code = '77280' AND COALESCE(stale, 0) = 0")
    assert (f["signal"], f["expected_cents"], f["shortfall_cents"], f["work_state"]) == (signal, 24000, 23800, "work_now"), f["title"]


@pytest.mark.parametrize("price,under,checked", [("200.00", 4000, 9000), ("180.00", 6000, 15000)], ids=["200", "180"])
def test_a_price_below_the_usual_amount_is_asked_for_with_the_cut(tmp_path, kind, price, under, checked):  # noqa: F811
    """Priced at $200.00 where the payer usually allows $240.00, with $90.00 of that cut as bundled: $130.00 is missing, $90.00 for the
    cut and $40.00 for the price. One item asks for both and says which is which. It listed the $90.00 and named the $40.00 nowhere.
    The weekly check reads the two on one line as well (at $200.00, 83 percent, its own rule takes the price for a PA's or NP's and
    counts the cut alone, as it does for a payment with no cut)."""
    w = World(tmp_path, kind)
    priced_and_cut(w, price, "90.00")
    w.run(TODAY)
    (f,) = items(w)
    assert (f["signal"], f["expected_cents"], f["shortfall_cents"]) == (SIG, 24000, 9000 + under)
    got = f["ev"]["part_cut"]
    assert (got["cents"], got["price"], got["under_usual"], got["with"]["code"]) == (9000, 24000 - under, under, "99213")
    assert "$90.00" in f["title"] and f"${under / 100:.2f}" in f["title"], f["title"]
    assert "usual" in f["ev"]["basis"], f["ev"]["basis"]
    r, lines, _said = _audited(w)
    assert lines == {"gap": [], "listed": [("77280", checked)], "past_window": []}, lines
    assert (r["part_cut_n"], r["part_cut_low_n"], r["part_cut_low_cents"]) == (1, 1, checked), r
    w.store.close()


@pytest.mark.parametrize("others,at,since,missing,under", [(6, "94.00", DOS, 3150, 350), (6, "90.50", DOS, 2800, None),
                                                           (0, "", "20260410", 2800, None)],
                         ids=["a slip", "the plan's own price", "before a raise"])
def test_a_price_a_few_percent_low_is_asked_for_only_where_it_is_certain(tmp_path, kind, others, at, since, missing, under):  # noqa: F811
    """The payer usually allows 99213 at $94.00. One visit of an employer plan was priced at $90.50, $3.50 less, and $28.00 of it was cut as
    bundled. Where the plan's other visits were allowed the usual $94.00, the $3.50 is missing too and the one item asks for both.
    Where they were allowed $90.50 as well, or the payer paid $94.00 only for later visits, $90.50 was the price: the item asks for the
    cut alone."""
    from tests.test_plan_rates import claim, many
    w = World(tmp_path, kind)
    own = dict(group="TESTGRP77")
    line = sv("99213", "156.00", "62.50", "62.50", "1", "CAS*CO*45*65.50~CAS*CO*97*28.00~", DOS)
    w.remit(many(1000, 40, "99213", "156.00", "94.00", dos=since) + many(2000, others, "99213", "156.00", at, **own)
            + [claim(1, line, "156.00", "62.50", **own)], "20260415")
    w.run(TODAY)
    (f,) = items(w)
    assert (f["signal"], f["shortfall_cents"], f["ev"]["part_cut"]["cents"], f["ev"]["part_cut"].get("under_usual")) == (SIG, missing, 2800, under), f
    _r, lines, _said = _audited(w)
    assert (lines["gap"], lines["listed"]) == ([], [("99213", missing)]), lines       # the weekly check asks for the same dollars
    w.store.close()


@pytest.mark.parametrize("others,since,rule", [(3, DOS, "small_short_plan_price"), (0, "20260410", "small_short_other_day")],
                         ids=["the plan's own price", "before a raise"])
def test_an_item_the_cut_lists_is_not_on_record_as_let_go_for_its_price(tmp_path, kind, monkeypatch, others, since, rule):  # noqa: F811
    """A visit is priced $90.50 where the payer usually allows $94.00, and $90.50 is its right price (its plan's own, or the price before
    a raise): the rule for short payments lets it go and names its item as let go on purpose. $28.00 of that price was then cut as
    bundled, so the line has an item after all, under the same id. If a mistake in a later step loses that item, the self-check has to
    miss it and put it back. With the item still on record as let go for its price, the self-check read its going as meant, and the
    $28.00 left the billers' list with no word to anyone."""
    from tests.test_plan_rates import claim, many
    w = World(tmp_path, kind)
    own = dict(group="TESTGRP77")
    line = sv("99213", "156.00", "62.50", "62.50", "1", "CAS*CO*45*65.50~CAS*CO*97*28.00~", DOS)
    w.remit(many(1000, 40, "99213", "156.00", "94.00", dos=since) + many(2000, others, "99213", "156.00", "90.50", **own)
            + [claim(1, line, "156.00", "62.50", **own)], "20260415")
    let_go = []
    asked = detect.Detector._retire
    monkeypatch.setattr(detect.Detector, "_retire", lambda self, fid, why: (let_go.append((fid, why)), asked(self, fid, why))[1])
    det = w.run(TODAY)
    (f,) = items(w)
    fid = f["finding_id"]
    assert (f["signal"], f["shortfall_cents"], f["work_state"]) == (SIG, 2800, "work_now")
    assert (fid, rule) in let_go, "the price's own rule did not let the line go: this test would show nothing"
    assert fid not in det.retired, det.retired[fid]

    def loses_it(self):
        assert self.findings.pop(fid)["signal"] == SIG
    monkeypatch.setattr(detect.Detector, "hook_fold", loses_it)
    det = w.run(TODAY)
    van = next(c for c in det.selfcheck["checks"] if c["id"] == "vanished")
    assert (van["status"], van["n"], van["cents"], det.selfcheck["kept"]) == ("fail", 1, 2800, 1), van
    (kept,) = items(w)
    assert (kept["finding_id"], kept["shortfall_cents"], kept["work_state"]) == (fid, 2800, "work_now")
    w.store.close()


def test_a_unit_refused_as_bundled_is_a_cut(tmp_path, kind):  # noqa: F811
    """Three readings billed, two paid at the usual $65.00 and the third refused as not paid together with another service: that
    $65.00 is asked for. The line was held to two readings, the ones paid, and nothing was short."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 40, "88305", "150.00", "65.00", cfi="MB"), "20260301", **KY)
    line = sv("88305", "450.00", "130.00", "130.00", "2", "CAS*CO*236*65.00**45*255.00~", DOS, billed_units="3")
    w.remit([bill(901, 1, line, "450.00", "130.00")], "20260415", **KY)
    w.run(TODAY)
    (f,) = items(w)
    assert (f["signal"], f["expected_cents"], f["shortfall_cents"]) == (SIG, 19500, 6500)
    _r, lines, _said = _audited(w)
    assert (lines["gap"], lines["listed"]) == ([], [("88305", 6500)]), lines
    w.store.close()


@pytest.mark.parametrize("price,cut,short", [("150.00", "1.00", 9100), ("150.00", "0.60", 9060), ("238.00", "2.00", None)],
                         ids=["a_dollar", "sixty_cents", "both_too_small"])
def test_a_cut_too_small_to_ask_for_leaves_the_line_to_the_other_rule(tmp_path, kind, price, cut, short):  # noqa: F811
    """A dollar cut as bundled off a line priced $90.00 under the usual amount: the cut is nothing to ask for, and the line is still a
    short payment. The rule for bundled cuts kept it and listed nothing."""
    w = World(tmp_path, kind)
    priced_and_cut(w, price, cut)
    w.run(TODAY)
    got = items(w)
    assert [(f["signal"], f["shortfall_cents"]) for f in got] == ([("UNDERPAID_VS_OWN_RATE", short)] if short else []), got
    r, lines, _said = _audited(w)
    assert lines == {"gap": [], "listed": [("77280", short)] if short else [], "past_window": []}, lines
    assert r["part_cut_n"] == 1
    w.store.close()


def test_a_first_procedure_halved_and_cut_is_owed_both(tmp_path, kind):  # noqa: F811
    """The day's only procedure, taken for a second one (CO-59 $350.00 of $700.00) and $30.00 of the rest cut as bundled: $380.00 is
    missing. The short-payment rule lists the $350.00 of a line with no other cut; with one, only the $30.00 was listed."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 40, "14041", "1500.00", "700.00"), "20260301")
    w.remit([bill(901, 1, cut_line("14041", "1500.00", "320.00", "30.00", carc="97", later="350.00"), "1500.00", "320.00", cfi="12")],
            "20260415")
    w.run(TODAY)
    (f,) = items(w)
    assert (f["signal"], f["expected_cents"], f["shortfall_cents"], f["ev"]["part_cut"].get("under_usual")) == (SIG, 70000, 38000, 35000)
    w.store.close()


@pytest.mark.parametrize("why", ["the_older_fee_schedule", "a_second_price_of_the_payers", "under_3_percent", "another_plans_price",
                                 "too_few_lines"])
def test_a_price_the_other_rule_would_not_list_is_no_part_of_the_cut(tmp_path, kind, why):  # noqa: F811
    """The price before the cut is asked for only where the rule for short payments would list it by itself. A price of the payer's
    own (last year's schedule, one it pays routinely, a rate only a few lines show, a hair under the usual) is no mistake to
    appeal: the item asks for the cut alone."""
    w = World(tmp_path, kind)
    price = "236.00" if why == "under_3_percent" else "200.00"
    if why == "the_older_fee_schedule":
        w.remit(clean(300, 30, "77280", "300.00", "200.00", cfi="MB", dos="20250401"), "20250501", **KY)
    if why == "a_second_price_of_the_payers":
        w.remit(clean(300, 6, "77280", "300.00", "200.00", cfi="MB"), "20260301", **KY)
    if why == "another_plans_price":
        w.remit(clean(400, 12, "77280", "300.00", "200.00", cfi="MB"), "20260301", **KY)
    if why == "too_few_lines":
        w.remit(clean(100, 8, "77280", "300.00", "240.00", cfi="MB"), "20260301", **KY)
        w.remit([bill(901, 1, full_line("99213", "150.00", "90.00"), "150.00", "90.00")], "20260415", **KY)
        w.remit([bill(902, 1, cut_line("77280", "300.00", "110.00", "90.00", carc="97"), "300.00", "110.00")], "20260415", **KY)
    else:
        priced_and_cut(w, price, "90.00")
    w.run(TODAY)
    f = w.one(f"line_key IS NOT NULL AND signal IN ('{SIG}', 'UNDERPAID_VS_OWN_RATE')")
    assert (f["signal"], f["expected_cents"], f["shortfall_cents"]) == (SIG, int(float(price) * 100), 9000), (why, f["ev"])
    assert "under_usual" not in f["ev"]["part_cut"]
    # nor is the line on the owner's review or on a repricing request beside its own item
    assert [x["signal"] for x in w.rows("line_key IS NULL") if f["line_key"] in (x["ev"].get("line_keys") or [])] == []
    w.store.close()


def test_a_code_the_payer_never_paid_otherwise_is_worth_its_price_before_the_cut(tmp_path, kind):  # noqa: F811
    """No usual amount on file: the payer's own price for the line (what it allowed and what it cut) is all there is to read."""
    w = World(tmp_path, kind)
    w.remit([bill(901, 1, cut_line("77290", "500.00", "340.00", "55.00"), "500.00", "340.00")], "20260415", **KY)
    w.run(TODAY)
    f = w.one(f"signal = '{SIG}'")
    assert (f["expected_cents"], f["shortfall_cents"]) == (39500, 5500)
    w.store.close()


def test_several_units_are_worth_the_rate_of_each(tmp_path, kind):  # noqa: F811
    """Two units of 17312 allowed $610.00 where each brings $370.00, $130.00 cut for two pathology readings of that day."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "17312", "500.00", "370.00", cfi="MB"), "20260301", **KY)
    w.remit([bill(901, 1, full_line("88305", "200.00", "130.00", units="2"), "200.00", "130.00")], "20260415", **KY)
    w.remit([bill(902, 1, full_line("17311", "900.00", "610.00") + cut_line("17312", "1000.00", "610.00", "130.00", units="2"),
                  "1900.00", "1220.00")], "20260415", **KY)
    w.run(TODAY)
    f = w.one(f"signal = '{SIG}'")
    assert (f["procedure_code"], f["expected_cents"], f["shortfall_cents"]) == ("17312", 74000, 13000)
    assert f["ev"]["part_cut"]["with"]["code"] == "88305" and f["ev"]["part_cut"]["fix"] == {"add": "59 or XS", "to": "88305"}
    w.store.close()


@pytest.mark.parametrize("code,mods,fix,act", [
    ("99213", "", {"add": "25", "to": "99213"}, "correct_and_resubmit"),
    ("99213", "57", {"add": "25", "to": "99213"}, "correct_and_resubmit"),     # 57 is the flap's, not the Mohs surgery's
    ("99213", "25", None, "appeal"),
    ("88305", "", {"add": "59 or XS", "to": "88305"}, "correct_and_resubmit"),
    ("88305", "59", None, "appeal"),
    ("88305", "XS", None, "appeal"),
])
def test_what_the_pair_lacked_decides_a_correction_or_a_dispute(tmp_path, kind, code, mods, fix, act):  # noqa: F811
    """A modifier missing on the other service is an error on the claim; with it there, the payer had what it needs and only a
    dispute with the note can change its mind."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "17313", "900.00", "570.00", cfi="MB"), "20260301", **KY)
    w.remit([bill(901, 1, full_line(code, "150.00", "65.00", mods=mods), "150.00", "65.00")], "20260415", **KY)
    w.remit([bill(902, 1, cut_line("17313", "900.00", "505.00", "65.00", carc="B10"), "900.00", "505.00")], "20260415", **KY)
    w.run(TODAY)
    f = w.one(f"signal = '{SIG}'")
    assert f["ev"]["part_cut"].get("fix") == fix and f["actionable"] == act
    assert f["ev"]["part_cut"]["with"]["code"] == code
    w.store.close()


def test_a_visit_cut_beside_a_procedure_takes_its_own_modifier(tmp_path, kind):  # noqa: F811
    """The line that was cut is the visit: the modifier is its own, whatever took the money."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "99214", "250.00", "130.00"), "20260301")
    w.remit([bill(901, 1, full_line("17110", "200.00", "80.00") + cut_line("99214", "250.00", "50.00", "80.00", carc="97"),
                  "450.00", "130.00", cfi="12")], "20260415")
    w.run(TODAY)
    f = w.one(f"signal = '{SIG}'")
    assert (f["procedure_code"], f["shortfall_cents"]) == ("99214", 8000)
    assert f["ev"]["part_cut"]["with"]["code"] == "17110" and f["ev"]["part_cut"]["with"]["same_bill"] is True
    assert f["ev"]["part_cut"]["fix"] == {"add": "25", "to": "99214"}
    w.store.close()


# =============================================================================================== what is no item
def test_a_later_procedures_usual_half_is_no_cut_to_ask_about(tmp_path, kind):  # noqa: F811
    """The day's flap on another bill is worth more than the first Mohs stage: the payer pays the Mohs at half and calls the other
    half bundled. That is its usual price for a later procedure: no item, though half the money carries CO-97."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "17311", "900.00", "620.00") + clean(200, 30, "14041", "1500.00", "700.00"), "20260301")
    w.remit([bill(901, 1, full_line("14041", "1500.00", "700.00"), "1500.00", "700.00", cfi="12")], "20260415")
    w.remit([bill(902, 1, cut_line("17311", "900.00", "310.00", "310.00", carc="97"), "900.00", "310.00", cfi="12")], "20260415")
    w.run(TODAY)
    assert items(w) == []
    w.store.close()


def no_clinician(claim):
    """The same claim with no rendering clinician named: billed under the group."""
    return re.sub(r"NM1\*82\*[^~]*~", "", claim)


def sent_837(w, n, i, code, charge, npi=DOC):
    """Bill `n` of patient `i` as the practice's own claim file shows it, with no answer on file."""
    c = w.store.conn
    c.executescript(DDL_837)
    c.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, subscriber_id, place_of_service, rendering_npi, service_date) "
              "VALUES (?, ?, ?, '11', ?, '2026-04-01')", (f"k837-{n}", f"CB{n:07d}C017", f"M{i:08d}", npi))
    c.execute("INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, charge_cents, units, "
              "rendering_npi, service_date) VALUES (?, ?, ?, 1, ?, ?, 1, ?, '2026-04-01')",
              (f"l837-{n}", f"k837-{n}", f"CB{n:07d}C017", code, int(float(charge) * 100), npi))
    c.commit()


@pytest.mark.parametrize("flap,listed", [("names_no_clinician", False), ("neither_names_one", False), ("only_on_the_837", False),
                                         ("another_clinicians", True)])
def test_the_days_larger_procedure_is_found_as_the_other_rule_finds_it(tmp_path, kind, flap, listed):  # noqa: F811
    """The Mohs allowed at half and the other half called bundled, the day's flap ($700.00) on another bill: billed under the group
    with no clinician named, or seen only on the practice's claim file. The rule for short payments ranks the day by the payee and
    the claim files, so it calls the Mohs a second procedure; the rule for bundled cuts did not, and listed $310.00 nobody owes.
    A flap by another clinician takes no half off this one."""
    w = World(tmp_path, kind)
    first, second = clean(100, 40, "17311", "900.00", "620.00"), clean(200, 40, "14041", "1500.00", "700.00")
    theirs = bill(901, 1, full_line("14041", "1500.00", "700.00"), "1500.00", "700.00", cfi="12", npi=DOC2 if listed else None)
    mohs = bill(902, 1, cut_line("17311", "900.00", "310.00", "310.00", carc="97"), "900.00", "310.00", cfi="12")
    if flap == "neither_names_one":
        first, second, mohs = [no_clinician(x) for x in first], [no_clinician(x) for x in second], no_clinician(mohs)
    w.remit(first + second, "20260301")
    if flap == "only_on_the_837":
        sent_837(w, 901, 1, "14041", "1500.00")
    else:
        w.remit([theirs if listed else no_clinician(theirs)], "20260415")
    w.remit([mohs], "20260415")
    w.run(TODAY)
    assert [(f["procedure_code"], f["shortfall_cents"]) for f in items(w)] == ([("17311", 31000)] if listed else []), items(w)
    w.store.close()


@pytest.mark.parametrize("mohs,flap,due", [
    ("cut", "cut", 35000),              # both halves called bundled: the flap was the day's first
    ("cut", "written_down", 35000),     # the flap's half inside its write-down
    ("written_down", "cut", 35000),     # the Mohs' half inside its write-down
    ("paid_in_full", "cut", 4000),      # the Mohs paid in full: $350.00 less the $310.00 a right order of the day takes back
])
@pytest.mark.parametrize("bills", [1, 2])
def test_a_day_with_no_procedure_paid_in_full_owes_its_first_one_once(tmp_path, kind, mohs, flap, due, bills):  # noqa: F811
    """The flap ($700.00) and the Mohs ($620.00) of one day, whichever way the payer wrote their halves: the flap was the first, and
    the day owes its other half, once. Where the payer paid the Mohs in full instead, the day is short by the difference alone."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 40, "17311", "900.00", "620.00") + clean(200, 40, "14041", "1500.00", "700.00"), "20260301")
    how = {"cut": lambda c, ch, full: cut_line(c, ch, f"{full / 2:.2f}", f"{full / 2:.2f}", carc="97"),
           "written_down": lambda c, ch, full: full_line(c, ch, f"{full / 2:.2f}"),
           "paid_in_full": lambda c, ch, full: full_line(c, ch, f"{full:.2f}")}
    a, b = how[flap]("14041", "1500.00", 700.0), how[mohs]("17311", "900.00", 620.0)
    of_b = "620.00" if mohs == "paid_in_full" else "310.00"
    if bills == 1:
        w.remit([bill(901, 1, a + b, "2400.00", f"{350 + float(of_b):.2f}", cfi="12")], "20260415")
    else:
        w.remit([bill(901, 1, a, "1500.00", "350.00", cfi="12")], "20260415")
        w.remit([bill(902, 1, b, "900.00", of_b, cfi="12")], "20260415")
    w.run(TODAY)
    assert [(f["procedure_code"], f["shortfall_cents"]) for f in items(w)] == [("14041", due)], [(f["title"], f["ev"]) for f in items(w)]
    w.store.close()


@pytest.mark.parametrize("bills", [1, 2])
@pytest.mark.parametrize("codes", [("17311", "17311"), ("14041", "17311")])
@pytest.mark.parametrize("cut_on", ["the_first", "the_second", "both"])
def test_two_procedures_of_one_price_owe_the_missing_half_once(tmp_path, kind, codes, cut_on, bills):  # noqa: F811
    """Two lesions under one code, or two procedures the payer allows the same $620.00, both halved, $40.00 more taken off one of
    them or off each. Which of the two was the first is a toss, and each used to be the first in its own reading: the day's missing
    half was asked for twice, $310.00 too much."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "17311", "900.00", "620.00") + ([] if codes[0] == codes[1] else clean(200, 30, "14041", "900.00", "620.00")), "20260301")
    line = {True: lambda c, m: cut_line(c, "900.00", "270.00", "40.00", carc="97", mods=m), False: lambda c, m: full_line(c, "900.00", "310.00", mods=m)}
    a, b = line[cut_on != "the_second"](codes[0], ""), line[cut_on != "the_first"](codes[1], "59")
    of_a, of_b = (270 if cut_on != "the_second" else 310), (270 if cut_on != "the_first" else 310)
    if bills == 1:
        w.remit([bill(901, 1, a + b, "1800.00", f"{of_a + of_b:.2f}", cfi="12")], "20260415")
    else:
        w.remit([bill(901, 1, a, "900.00", f"{of_a:.2f}", cfi="12"), bill(902, 1, b, "900.00", f"{of_b:.2f}", cfi="12")], "20260415")
    w.run(TODAY)
    got = [(f["signal"], f["procedure_code"], f["shortfall_cents"]) for f in items(w, "status = 'open'")]
    assert sum(cents for _s, _c, cents in got) == 93000 - 100 * (of_a + of_b), got
    w.store.close()


@pytest.mark.parametrize("bills", [1, 2])
@pytest.mark.parametrize("price,cut,short,under", [
    ("700.00", "500.00", 50000, None),      # the flap was paid as the day's first, the Mohs at its half: the cut alone is owed
    ("350.00", "200.00", 55000, 35000),     # both halved: the flap is owed its other half as well
], ids=["paid_as_the_first", "both_halved"])
def test_a_large_cut_never_makes_the_lesser_procedure_the_days_first(tmp_path, kind, price, cut, short, under, bills):  # noqa: F811
    """A flap ($700.00) cut below the Mohs beside it, which was rightly allowed its half ($310.00). On one claim the order goes by
    what was allowed, so the Mohs read as the claim's first procedure and was asked for in full: $310.00 nobody owes."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "17311", "900.00", "620.00") + clean(200, 30, "14041", "1500.00", "700.00"), "20260301")
    left = f"{float(price) - float(cut):.2f}"
    mohs, flap = full_line("17311", "900.00", "310.00"), cut_line("14041", "1500.00", left, cut, carc="97")
    if bills == 1:
        w.remit([bill(901, 1, mohs + flap, "2400.00", f"{310 + float(left):.2f}", cfi="12")], "20260415")
    else:
        w.remit([bill(901, 1, mohs, "900.00", "310.00", cfi="12"), bill(902, 1, flap, "1500.00", left, cfi="12")], "20260415")
    w.run(TODAY)
    assert [(f["signal"], f["procedure_code"], f["shortfall_cents"], f["ev"].get("part_cut", {}).get("under_usual")) for f in items(w, "status = 'open'")] == \
        [(SIG, "14041", short, under)], [(f["title"], f["shortfall_cents"]) for f in items(w)]
    w.store.close()


@pytest.mark.parametrize("bills", [1, 2])
@pytest.mark.parametrize("cut,short", [("500.00", 50000), ("310.00", 31000), ("310.00 beside one in full", None)])
def test_the_first_of_two_lesions_is_the_one_priced_in_full(tmp_path, kind, cut, short, bills):  # noqa: F811
    """Two lesions under one code: the first priced in full ($620.00) and then cut to what the second got, or under it. It is still
    the day's first and owed in full. Beside one the payer did pay in full, the same line is the second, at its usual half: nothing
    is owed, whatever the payer calls the rest."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 40, "17311", "900.00", "620.00"), "20260301")
    cents, other = float(cut.split()[0]), 620.0 if short is None else 310.0
    first, second = cut_line("17311", "900.00", f"{620 - cents:.2f}", f"{cents:.2f}", carc="97"), full_line("17311", "900.00", f"{other:.2f}", mods="59")
    if bills == 1:
        w.remit([bill(901, 1, first + second, "1800.00", f"{620 - cents + other:.2f}", cfi="12")], "20260415")
    else:
        w.remit([bill(901, 1, first, "900.00", f"{620 - cents:.2f}", cfi="12"), bill(902, 1, second, "900.00", f"{other:.2f}", cfi="12")], "20260415")
    w.run(TODAY)
    assert [(f["signal"], f["shortfall_cents"]) for f in items(w, "status = 'open'")] == ([(SIG, short)] if short else []), \
        [(f["title"], f["ev"]["basis"]) for f in items(w)]
    w.store.close()


@pytest.mark.parametrize("bills", [1, 2])
def test_two_lesions_priced_in_full_and_both_cut_owe_one_in_full_and_one_half(tmp_path, kind, bills):  # noqa: F811
    """$500.00 taken off one and $100.00 off the other, both priced at $620.00. The one with more left is the day's first and owed
    its $100.00; the other is owed up to its half ($310.00 less the $120.00 left): $290.00 in all, what the day is short of."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 40, "17311", "900.00", "620.00"), "20260301")
    a, b = cut_line("17311", "900.00", "120.00", "500.00", carc="97"), cut_line("17311", "900.00", "520.00", "100.00", carc="97", mods="59")
    if bills == 1:
        w.remit([bill(901, 1, a + b, "1800.00", "640.00", cfi="12")], "20260415")
    else:
        w.remit([bill(901, 1, a, "900.00", "120.00", cfi="12"), bill(902, 1, b, "900.00", "520.00", cfi="12")], "20260415")
    w.run(TODAY)
    assert sorted((f["allowed_cents"], f["shortfall_cents"]) for f in items(w, "status = 'open'")) == [(12000, 19000), (52000, 10000)], \
        [(f["title"], f["ev"]["basis"]) for f in items(w)]
    w.store.close()


@pytest.mark.parametrize("cut_first", [False, True])
def test_the_first_lesion_paid_in_full_is_not_the_rest_of_the_seconds_half(tmp_path, kind, cut_first):  # noqa: F811
    """Two lesions under one code on one claim: $620.00 for the first, and $270.00 for the second, $40.00 of its $310.00 half taken
    as bundled. The first one's payment is its own: the $40.00 was made an item and closed in the same run, "Not short: $890.00 on
    this claim, spread over 2 lines"."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "17311", "900.00", "620.00"), "20260301")
    mods = ("59", "") if cut_first else ("", "59")
    lines = [full_line("17311", "900.00", "620.00", mods=mods[0]), cut_line("17311", "900.00", "270.00", "40.00", carc="97", mods=mods[1])]
    w.remit([bill(901, 1, "".join(reversed(lines) if cut_first else lines), "1800.00", "890.00", cfi="12")], "20260415")
    w.run(TODAY)
    assert [(f["signal"], f["status"], f["shortfall_cents"]) for f in items(w)] == [(SIG, "open", 4000)], [(f["title"], f["ev"]) for f in items(w)]
    w.store.close()


def test_one_service_paid_over_two_lines_is_not_short(tmp_path, kind):  # noqa: F811
    """The opposite: two units of an add-on code the payer never reduces, billed as two lines. It allowed $195.00 on one and $65.00
    on the other, $65.00 cut as bundled: its usual $260.00 for the two, spread over the lines."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "17312", "400.00", "130.00"), "20260301")
    a, b = full_line("17312", "400.00", "195.00"), cut_line("17312", "400.00", "65.00", "65.00", carc="97", mods="59")
    w.remit([bill(901, 1, a + b, "800.00", "260.00", cfi="12")], "20260415")
    w.run(TODAY)
    assert not items(w, "status = 'open'")
    w.store.close()


def test_a_half_the_payer_made_good_since_is_never_asked_for_with_the_cut(tmp_path, kind):  # noqa: F811
    """The flap and the Mohs of one day, $700.00 each, were both halved, and $40.00 more came off the flap as bundled. The payer then
    took the Mohs payment back and paid it in full: the day's missing half came in, and only the $40.00 is still owed."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "17311", "900.00", "700.00") + clean(200, 30, "14041", "1500.00", "700.00"), "20260301")
    w.remit([bill(901, 1, full_line("17311", "900.00", "350.00"), "900.00", "350.00", cfi="12")], "20260415")
    w.remit([bill(902, 1, cut_line("14041", "1500.00", "310.00", "40.00", carc="97"), "1500.00", "310.00", cfi="12")], "20260415")
    w.run("2026-05-01")
    assert sum(f["shortfall_cents"] for f in items(w, "status = 'open'")) == 39000
    w.remit([bill(901, 1, sv("17311", "-900.00", "-350.00", None, "1", "CAS*CO*45*-550.00~", DOS), "-900.00", "-350.00", status="22", cfi="12"),
             bill(901, 1, full_line("17311", "900.00", "700.00"), "900.00", "700.00", cfi="12")], "20260505")
    w.run(TODAY)
    assert [(f["signal"], f["procedure_code"], f["shortfall_cents"]) for f in items(w, "status = 'open'")] == [(SIG, "14041", 4000)], \
        [(f["title"], f["ev"].get("part_cut")) for f in items(w)]
    w.store.close()


def test_a_later_procedure_cut_below_its_half_is_short_by_the_rest(tmp_path, kind):  # noqa: F811
    """The same day with the Mohs allowed $260.00: $50.00 under the half it is owed, never the $360.00 the reason took."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "17311", "900.00", "620.00") + clean(200, 30, "14041", "1500.00", "700.00"), "20260301")
    w.remit([bill(901, 1, full_line("14041", "1500.00", "700.00"), "1500.00", "700.00", cfi="12")], "20260415")
    w.remit([bill(902, 1, cut_line("17311", "900.00", "260.00", "360.00", carc="97"), "900.00", "260.00", cfi="12")], "20260415")
    w.run(TODAY)
    f = w.one(f"signal = '{SIG}'")
    assert (f["expected_cents"], f["shortfall_cents"]) == (31000, 5000)
    w.store.close()


@pytest.mark.parametrize("known", ["usual_rate", "two_prices", "never_seen"])
@pytest.mark.parametrize("allowed,cut,later,short", [
    ("303.00", "128.00", "175.00", None),       # the two together are the half it takes off a second procedure: paid as usual
    ("239.00", "192.00", "175.00", 6400),       # $64.00 more than that half
    ("303.00", "303.00", "0", None),            # the half itself, called bundled
], ids=["at_its_half", "under_its_half", "the_half_called_bundled"])
def test_a_cut_inside_the_half_of_a_second_procedure_is_owed_nothing(tmp_path, kind, known, allowed, cut, later, short):  # noqa: F811
    """A Mohs stage priced at $606.00 beside a flap of $700.00 on the same bill: the payer took off $175.00 as a second procedure
    (CO-59) and $128.00 as bundled, and allowed $303.00, exactly the half a second procedure is paid. Without the bundled cut it
    would have brought the same, so nothing is owed, whatever the payer's other prices for the code say."""
    w = World(tmp_path, kind)
    if known != "never_seen":
        w.remit(clean(100, 60, "17311", "606.00", "606.00", cfi="MB"), "20260301", **KY)
    if known == "two_prices":
        w.remit(clean(300, 60, "17311", "606.00", "570.00", cfi="MB"), "20260302", **KY)
    w.remit([bill(901, 1, full_line("88305", "128.00", "128.00", units="2"), "128.00", "128.00")], "20260415", **KY)
    w.remit([bill(902, 1, full_line("14060", "700.00", "700.00")
                  + cut_line("17311", "606.00", allowed, cut, later=later, mods="51"), "1306.00", f"{700.00 + float(allowed):.2f}")],
            "20260415", **KY)
    w.run(TODAY)
    assert [x["shortfall_cents"] for x in items(w)] == ([short] if short else []), items(w)
    w.store.close()


@pytest.mark.parametrize("case", ["one_bill", "two_bills", "a_biopsy", "a_few_lines_show_the_rate"])
def test_a_cut_off_a_procedure_already_paid_at_its_half_is_owed(tmp_path, kind, case):  # noqa: F811
    """The payer often takes its half for a later procedure inside its write-down: it priced the Mohs at $310.00 of its usual $620.00
    beside a flap of $700.00, then cut the $65.00 of the pathology reading out of that. The half is taken once, so the $65.00 is
    owed. The rule halved the $310.00 again and listed nothing."""
    w = World(tmp_path, kind)
    n = 4 if case == "a_few_lines_show_the_rate" else 80
    w.remit(clean(100, n, "17311", "900.00", "620.00") + clean(300, 80, "14041", "1500.00", "700.00")
            + clean(500, 30, "11102", "200.00", "100.00"), "20260301")
    w.remit([bill(901, 1, full_line("88305", "150.00", "65.00"), "150.00", "65.00", cfi="12")], "20260415")
    if case == "a_biopsy":
        # a biopsy priced at $50.00, half of its $100.00, and $20.00 of that cut, beside a wart treatment paid in full
        w.remit([bill(902, 1, full_line("14041", "1500.00", "700.00") + cut_line("11102", "200.00", "30.00", "20.00", carc="97"),
                      "1700.00", "730.00", cfi="12")], "20260415")
    elif case == "two_bills":
        w.remit([bill(902, 1, full_line("14041", "1500.00", "700.00"), "1500.00", "700.00", cfi="12")], "20260415")
        w.remit([bill(903, 1, cut_line("17311", "900.00", "245.00", "65.00", carc="97"), "900.00", "245.00", cfi="12")], "20260415")
    else:
        w.remit([bill(902, 1, full_line("14041", "1500.00", "700.00") + cut_line("17311", "900.00", "245.00", "65.00", carc="97"),
                      "2400.00", "945.00", cfi="12")], "20260415")
    w.run(TODAY)
    (f,) = items(w)
    if case == "a_biopsy":
        assert (f["procedure_code"], f["expected_cents"], f["shortfall_cents"]) == ("11102", 5000, 2000)
    else:
        assert (f["procedure_code"], f["expected_cents"], f["shortfall_cents"]) == ("17311", 31000, 6500)
        assert (f["ev"]["part_cut"]["with"]["code"], f["ev"]["part_cut"]["fix"]) == ("88305", {"add": "59 or XS", "to": "88305"})
    _r, lines, _said = _audited(w)
    assert (lines["gap"], lines["listed"]) == ([], [(f["procedure_code"], f["shortfall_cents"])]), lines
    w.store.close()


@pytest.mark.parametrize("beside,paid", [("", "240.00"), ("CAS*CO*253*4.80~", "235.20"), ("CAS*CO*144*2.40~", "237.60")],
                         ids=["nothing", "sequestration", "an_incentive_payments_reduction"])
def test_a_reason_that_took_the_whole_rest_of_the_charge_names_no_price(tmp_path, kind, beside, paid):  # noqa: F811
    """Billed at $900.00, allowed $240.00 and all the rest under the bundling reason: the usual write-down is inside the cut, so what
    the payer allowed and cut together is the practice's charge, no price of the payer's. The line is worth what a denial of the
    code would be. Medicare's 2 percent off the payment (sequestration, CO-253) is no write-down of the price, so it changes
    nothing. The payer has two prices for the code, half and half, so no usual amount speaks for it either."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 60, "17311", "900.00", "606.00", cfi="MB"), "20260301", **KY)
    w.remit(clean(300, 60, "17311", "900.00", "570.00", cfi="MB"), "20260302", **KY)
    w.remit([bill(902, 1, cut_line("17311", "900.00", "240.00", "660.00", carc="97", others=beside, paid=paid), "900.00", paid)],
            "20260415", **KY)
    w.run(TODAY)
    f = w.one(f"signal = '{SIG}'")
    assert f["expected_cents"] <= 60600 and f["shortfall_cents"] == f["expected_cents"] - 24000, (f["expected_cents"], f["ev"]["basis"])
    assert f["ev"]["part_cut"]["cents"] == 66000
    w.store.close()


CIGNA = dict(payer="CIGNA", payer_id="62308")


def split_as_bundled(start, n, allowed="80.00", cut="40.00", *, code="17110", charge="200.00"):
    """`n` claims of a code, each of a patient of its own: allowed `allowed`, `cut` of the charge under CO-97, the rest under CO-45."""
    return [bill(start + k, start + k, cut_line(code, charge, allowed, cut, carc="97"), charge, allowed, cfi="12") for k in range(n)]


@pytest.mark.parametrize("case", ["the_whole_write_down", "a_part_of_it_each_time", "three_paid_without_the_reason", "one_paid_without_it",
                                  "its_product_pays_it"])
def test_a_payers_own_price_is_no_cut_whatever_it_calls_the_rest(tmp_path, kind, case):  # noqa: F811
    """Cigna allows $80.00 for 17110 every time. Where it puts the write-down, or $40.00 of it, under CO-97, the $80.00 is still its
    price: nothing is short. The list held it to what other insurers allow ($120.00), or to the $120.00 before the "cut": an item of
    $40.00 for every wart treatment it paid. The weekly check reads its answers the same way, by its own count."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "17110", "200.00", "120.00"), "20260301")        # (another insurer's amounts)
    if case == "the_whole_write_down":
        w.remit(split_as_bundled(600, 30, cut="120.00"), "20260415", **CIGNA)
    elif case == "a_part_of_it_each_time":
        w.remit(split_as_bundled(600, 12), "20260415", **CIGNA)
    elif case == "its_product_pays_it":
        # an insurer whose usual amount is $120.00 and one of whose products pays $80.00 (Medicare's visits place the office)
        w.remit(clean(800, 25, "99214", "223.65", "127.80", cfi="MB"), "20260301", **KY)
        w.remit(clean(700, 4, "17110", "200.00", "80.00", cfi="HM"), "20260301")
        w.remit([c.replace("*12*PC", "*HM*PC") for c in split_as_bundled(600, 1)], "20260415")
    else:
        w.remit(clean(700, 3 if case == "three_paid_without_the_reason" else 1, "17110", "200.00", "80.00"), "20260301", **CIGNA)
        w.remit(split_as_bundled(600, 1), "20260415", **CIGNA)
    w.run(TODAY)
    assert items(w) == [], [(f["title"], f["ev"]["basis"]) for f in items(w)][:3]
    if case != "its_product_pays_it":
        _r, lines, _said = _audited(w)
        assert (lines["gap"], lines["listed"]) == ([], []), lines
    w.store.close()


def test_a_cut_that_took_the_whole_rest_is_never_sized_by_another_insurer(tmp_path, kind):  # noqa: F811
    """Two answers of a code Cigna has never paid otherwise, everything over $80.00 of the $200.00 charge under CO-97. Nothing of
    Cigna's says what the code brings, and what other insurers allow does not either: no item. The weekly check counts the two and
    says that it cannot judge them."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "17110", "200.00", "120.00"), "20260301")
    w.remit(split_as_bundled(600, 2, cut="120.00"), "20260415", **CIGNA)
    w.run(TODAY)
    assert items(w) == [], [(f["title"], f["ev"]["basis"]) for f in items(w)]
    r, lines, said = _audited(w)
    assert (lines["gap"], lines["listed"]) == ([], []), lines
    assert (r["part_cut_n"], r["part_cut_unpriced_n"], r["part_cut_unpriced_cents"]) == (2, 2, 24000), r
    assert "On 2 of them ($240 cut)" in said, said
    w.store.close()


def test_the_same_visit_taken_out_of_every_treatment_is_still_a_cut(tmp_path, kind):  # noqa: F811
    """Six treatments, each with a visit of that day and each short by exactly the visit's $90.00. The payer never paid the code
    otherwise, so its six answers agree, but on what the cut left: a cut that equals another service of the day is a cut however
    often it comes. Six items, each naming its visit."""
    w = World(tmp_path, kind)
    for k in range(6):
        w.remit([bill(900 + 2 * k, 50 + k, full_line("99213", "150.00", "90.00"), "150.00", "90.00"),
                 bill(901 + 2 * k, 50 + k, cut_line("77290", "500.00", "305.00", "90.00"), "500.00", "305.00")], "20260415", **KY)
    w.run(TODAY)
    got = items(w)
    assert [(f["signal"], f["expected_cents"], f["shortfall_cents"], f["ev"]["part_cut"]["with"]["code"]) for f in got] \
        == [(SIG, 39500, 9000, "99213")] * 6, got
    _r, lines, _said = _audited(w)
    assert (lines["gap"], len(lines["listed"])) == ([], 6), lines
    w.store.close()


def halved_visits(start, n, carc=None):
    """`n` visits with modifier 25 beside a destruction on the same claim, allowed $45.00 of the usual $90.00: the other half inside
    the write-down, or under `carc`."""
    visit = (lambda: cut_line("99213", "150.00", "45.00", "45.00", carc=carc, mods="25")) if carc else \
        (lambda: full_line("99213", "150.00", "45.00", mods="25"))
    return [bill(start + k, start + k, visit() + full_line("17000", "120.00", "70.00"), "270.00", "115.00", cfi="12") for k in range(n)]


@pytest.mark.parametrize("called,plain", [("97", 0), ("B10", 0), ("97", 20)], ids=["CO-97", "CO-B10", "five_of_twenty_five"])
def test_a_visit_halved_beside_a_procedure_is_the_owners_one_question(tmp_path, kind, called, plain):  # noqa: F811
    """Twenty-five visits with modifier 25 paid at half beside a minor procedure: the owner has one question about the payer's
    practice, never an item a visit. The reason the half is under changes nothing: under CO-97 it made 25 items, and with five of
    the 25 under CO-97 the question counted 25 and asked for 20."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 60, "99213", "150.00", "90.00") + clean(200, 60, "17000", "120.00", "70.00"), "20260301")
    w.remit(halved_visits(600, plain) + halved_visits(700, 25 - plain, called), "20260415")
    w.run(TODAY)
    assert items(w) == [], len(items(w))
    f = w.one("signal = 'EM25_REDUCTION_POLICY'")
    assert (f["ev"]["lines"], f["ev"]["listed_lines"], f["shortfall_cents"]) == (25, 25, 25 * 4500), f["ev"]
    _r, lines, _said = _audited(w)
    assert lines["gap"] == [], lines
    w.store.close()


@pytest.mark.parametrize("case", ["now_and_then", "a_rate_few_lines_show"])
def test_a_visit_halved_now_and_then_keeps_its_own_item(tmp_path, kind, case):  # noqa: F811
    """One visit of many at half: no practice of the payer's, so the cut is the visit's own item, as before. The same where so few
    lines show the payer's usual amount that no question can rest on it: the payer's own price before the cut still says what is
    missing."""
    w = World(tmp_path, kind)
    n = 60 if case == "now_and_then" else 12
    w.remit(clean(100, n, "99213", "150.00", "90.00") + clean(200, 60, "17000", "120.00", "70.00"), "20260301")
    w.remit(halved_visits(700, 1, "97"), "20260415")
    w.run(TODAY)
    (f,) = items(w)
    assert (f["signal"], f["procedure_code"], f["expected_cents"], f["shortfall_cents"]) == (SIG, "99213", 9000, 4500)
    assert w.rows("signal = 'EM25_REDUCTION_POLICY'") == []
    w.store.close()


@pytest.mark.parametrize("allowed,cut,short", [
    ("100.00", "0.50", None),          # paid its usual amount: fifty cents of the charge carry the reason
    ("97.01", "2.99", None),           # under 3 percent
    ("97.00", "3.00", 300),            # 3 percent to the cent
])
def test_the_same_cutoffs_as_any_short_payment(tmp_path, kind, allowed, cut, short):  # noqa: F811
    w = World(tmp_path, kind)
    w.remit(clean(100, 60, "11102", "150.00", "100.00"), "20260301")
    w.remit([bill(901, 1, cut_line("11102", "150.00", allowed, cut, carc="97"), "150.00", allowed, cfi="12")], "20260415")
    w.run(TODAY)
    assert [f["shortfall_cents"] for f in items(w)] == ([short] if short else [])
    w.store.close()


def test_a_service_of_another_person_or_day_is_never_named(tmp_path, kind):  # noqa: F811
    """A visit allowed exactly the cut, but another patient's, and one of this patient's on another day: neither is the service it
    was bundled with, so the item names none and stays a dispute."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "77280", "300.00", "240.00", cfi="MB"), "20260301", **KY)
    w.remit([bill(901, 2, full_line("99213", "150.00", "90.00"), "150.00", "90.00"),
             bill(903, 1, full_line("99213", "150.00", "90.00", dos="20260325"), "150.00", "90.00", dos="20260325")], "20260415", **KY)
    w.remit([bill(902, 1, cut_line("77280", "300.00", "150.00", "90.00"), "300.00", "150.00")], "20260415", **KY)
    w.run(TODAY)
    f = w.one(f"signal = '{SIG}'")
    assert "with" not in f["ev"]["part_cut"] and f["actionable"] == "appeal"
    w.store.close()


def test_a_second_payers_share_is_never_rated(tmp_path, kind):  # noqa: F811
    """A second payer's answer (CLP02 2) that takes part of its share off as bundled is no short payment of the service."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 60, "11102", "150.00", "100.00"), "20260301")
    w.remit([bill(901, 1, cut_line("11102", "150.00", "20.00", "30.00", carc="97"), "150.00", "20.00", cfi="12", status="2")], "20260415")
    w.run(TODAY)
    assert items(w) == []
    w.store.close()


@pytest.mark.parametrize("on", [True, False])
def test_a_cut_on_a_line_left_wholly_to_the_deductible_is_listed_too(tmp_path, kind, monkeypatch, on):  # noqa: F811
    """Paid $0, $150.00 on the patient's deductible and $90.00 taken off as bundled: the cut is the same, and once it is put right
    the difference is the patient's or the payer's to pay. Short payments on the patient's share are held as a whole until the
    judges read them (detect.ON_PATIENT_RATE), and this one with them."""
    monkeypatch.setattr(detect, "ON_PATIENT_RATE", on)
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "77280", "300.00", "240.00", cfi="MB"), "20260301", **KY)
    w.remit([bill(901, 1, full_line("99213", "150.00", "90.00"), "150.00", "90.00")], "20260415", **KY)
    line = cut_line("77280", "300.00", "150.00", "90.00", others="CAS*PR*1*150.00~", paid="0.00")
    w.remit([bill(902, 1, line, "300.00", "0.00", pr="150.00")], "20260415", **KY)
    w.run(TODAY)
    if not on:
        assert items(w) == []
        return
    f = w.one(f"signal = '{SIG}'")
    assert (f["expected_cents"], f["shortfall_cents"], f["paid_cents"]) == (24000, 9000, 0)
    assert f["ev"]["to_patient"] == {"deductible": 15000}
    w.store.close()


@pytest.mark.parametrize("worked", [False, True])
def test_a_cut_left_to_the_deductible_and_answered_the_same_again_is_one_item(tmp_path, kind, monkeypatch, worked):  # noqa: F811
    """The rule for the patient's share switched on: the payer answers the claim again the same way. One item: on the newer answer,
    or the one a person started, which carries every later answer (their work is never doubled nor dropped)."""
    from remitwatch import actions
    monkeypatch.setattr(detect, "ON_PATIENT_RATE", True)
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "77280", "300.00", "240.00", cfi="MB"), "20260301", **KY)
    cut = [bill(902, 1, cut_line("77280", "300.00", "150.00", "90.00", others="CAS*PR*1*150.00~", paid="0.00"), "300.00", "0.00", pr="150.00")]
    w.remit(cut, "20260415", **KY)
    w.run(TODAY)
    first = w.one(f"signal = '{SIG}'")
    if worked:
        assert actions.apply_status(w.store.conn, first["finding_id"], "in_progress", actor="Biller One", at="2026-05-21T10:00:00")
        w.store.conn.commit()
    w.remit(cut, "20260601", **KY)
    w.run("2026-06-10")
    f = w.one(f"signal = '{SIG}'")
    assert (f["finding_id"] == first["finding_id"], f["status"], f["shortfall_cents"]) == (worked, "in_progress" if worked else "open", 9000)
    w.store.close()


# =============================================================================================== answered again, paid since
def test_the_same_cut_answered_again_is_one_item(tmp_path, kind):  # noqa: F811
    """The payer took its answer back and gave it again with the same cut: one item, on the answer that stands."""
    w = World(tmp_path, kind)
    treatment_and_visit(w)
    back = clm("CB0000902C017", "22", "-300.00", "-150.00",
               sv("77280", "-300.00", "-150.00", None, "1", "CAS*CO*45*-60.00~CAS*CO*236*-90.00~"), i=1, cfi="MB")
    w.remit([back, bill(902, 1, cut_line("77280", "300.00", "150.00", "90.00"), "300.00", "150.00")], "20260501", **KY)
    w.run(TODAY)
    todo = [f for f in items(w) if f["work_state"] == "work_now"]
    assert [(f["payment_date"], f["shortfall_cents"]) for f in todo] == [("2026-05-01", 9000)]
    w.store.close()


@pytest.mark.parametrize("case,left", [("the_payer_paid_the_rest", None), ("another_insurer_paid_the_rest", None),
                                       ("another_insurer_paid_part", 7000)])
def test_the_rest_paid_since_closes_it(tmp_path, kind, case, left):  # noqa: F811
    """"Make sure 100% they haven't been paid elsewhere": the payer's own later answer in full, or another insurer's payment that
    brings the service to its usual amount, closes the item; where it paid a part ($20.00 of the $90.00), the item asks for the
    rest."""
    w = World(tmp_path, kind)
    treatment_and_visit(w)
    if case == "the_payer_paid_the_rest":
        back = clm("CB0000902C017", "22", "-300.00", "-150.00",
                   sv("77280", "-300.00", "-150.00", None, "1", "CAS*CO*45*-60.00~CAS*CO*236*-90.00~"), i=1, cfi="MB")
        w.remit([back, bill(902, 1, full_line("77280", "300.00", "240.00"), "300.00", "240.00")], "20260501", **KY)
    else:
        got = "90.00" if case == "another_insurer_paid_the_rest" else "20.00"
        w.remit([bill(902, 1, sv("77280", "300.00", got, got, "1", f"CAS*OA*23*{300 - float(got):.2f}~"), "300.00", got, cfi="12",
                      status="2")], "20260501", payer="OTHER INSURER", payer_id="OTHER")
    w.run(TODAY)
    todo = [f["shortfall_cents"] for f in items(w) if f["work_state"] == "work_now"]
    assert todo == ([left] if left else []), items(w)
    w.store.close()


# =============================================================================================== the window
@pytest.mark.parametrize("mods,today,state", [
    ("", "2026-10-20", "work_now"),            # six months on: a missing modifier is reopened for a year
    ("", "2027-04-14", "work_now"),
    ("25", "2026-08-10", "work_now"),          # nothing missing: a redetermination, 125 days from the remittance
])
def test_medicare_reopens_a_missing_modifier_for_a_year(tmp_path, kind, mods, today, state):  # noqa: F811
    w = World(tmp_path, kind)
    treatment_and_visit(w, mods=mods)
    w.run(today)
    f = w.one(f"signal = '{SIG}'")
    assert f["work_state"] == state
    assert f["appeal_deadline"] == ("2026-08-18" if mods else "2027-04-15"), f["deadline_basis"]
    w.store.close()


@pytest.mark.parametrize("payer,cfi,ask", [(KY, "MB", "reopening"), (ANTHEM_MA, "16", "corrected claim")])
def test_a_cut_that_names_no_service_can_still_have_lacked_a_modifier(tmp_path, kind, payer, cfi, ask):  # noqa: F811
    """No service of the day was allowed what was cut, so a modifier can still be what the claim needs. Past the dispute's window the
    item stays on the list for that alone: Medicare reopens a claim for a year, and a plan takes a corrected claim as long as its own
    limit runs."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "77280", "300.00", "240.00", cfi=cfi), "20260301", **payer)
    w.remit([bill(902, 1, cut_line("77280", "300.00", "150.00", "90.00", carc="97"), "300.00", "150.00", cfi=cfi)], "20260415", **payer)
    w.run(TODAY)
    f = w.one(f"signal = '{SIG}'")
    assert not f["ev"]["part_cut"].get("with"), f["ev"]
    day = (date.fromisoformat(f["appeal_deadline"]) + timedelta(days=10)).isoformat()     # the dispute has closed
    assert day < "2027-04-01", f["deadline_basis"]
    w.run(day)
    f, _out, step = _drawer(w, day)
    assert f["work_state"] == "work_now", (f["work_state"], f["state_basis"])
    said = " ".join([step["action"], *step["steps"]])
    assert ask in step["action"] and "modifier" in said and "ispute the cut" not in step["action"], said
    w.store.close()


@pytest.mark.parametrize("mods,today", [("", "2027-04-16"), ("25", "2027-04-16")])
def test_a_cut_found_past_its_window_is_never_new(tmp_path, kind, mods, today):  # noqa: F811
    w = World(tmp_path, kind)
    treatment_and_visit(w, mods=mods)
    w.run(today)
    assert items(w) == []
    w.store.close()


def test_a_cut_already_listed_expires_with_its_window(tmp_path, kind):  # noqa: F811
    w = World(tmp_path, kind)
    treatment_and_visit(w)
    w.run(TODAY)
    fid = w.one(f"signal = '{SIG}'")["finding_id"]
    w.run("2027-04-20")
    f = w.one(f"signal = '{SIG}'")
    assert (f["finding_id"], f["work_state"]) == (fid, "expired")
    w.store.close()


# =============================================================================================== the words
def _drawer(w, today=TODAY):
    f = w.one(f"signal = '{SIG}'")
    out = story.explain(w.store.conn, f["finding_id"], today=today)
    step = story.next_step(w.store.conn, f["finding_id"], today=today)
    return f, out, step


def _said(w, f, today):
    """The drawer's verdict and step, the row's line and the letter's packet of an item."""
    from remitwatch import appeals, part_cut
    out = story.explain(w.store.conn, f["finding_id"], today=today)
    step = story.next_step(w.store.conn, f["finding_id"], today=today)
    pack = appeals.build_packet({"finding": dict(f, evidence=f["ev"]), "remit": {}, "claim": {}, "lines": []})
    return out["verdict"]["sentence"], " ".join([step["action"], *step["steps"]]), part_cut.next_step(dict(f, evidence=f["ev"])), pack


def test_the_drawer_says_what_was_cut_why_it_looks_fine_and_what_to_do(tmp_path, kind):  # noqa: F811
    """A biller reads the verdict and knows: money was taken off, for which service, that it is no normal write-down, when the cut
    is right, and the exact request that gets it back."""
    w = World(tmp_path, kind)
    treatment_and_visit(w)
    w.run(TODAY)
    f, out, step = _drawer(w)
    said = out["verdict"]["sentence"]
    for words in ("$150.00", "$240.00", "$90.00", "bundled", "CO-236", "99213", "modifier 25", "looks like a normal write-down"):
        assert words in said, (words, said)
    act = step["action"] + " " + " ".join(step["steps"])
    for words in ("99213", "separate", "reopening", "modifier 25", "myCGS", "$90.00", "Let it go", "CB0000901C017"):
        assert words in act, (words, act)
    assert "usual rate" not in step["action"] and "appeal" not in step["action"].lower()
    w.store.close()


def test_a_pathology_reading_asks_which_specimen_it_read(tmp_path, kind):  # noqa: F811
    """Slides of the Mohs layers are part of the Mohs surgery; a biopsy of another spot is not: the step says how to tell, and names
    the biopsy the day's claims carry."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "17313", "900.00", "570.00", cfi="MB"), "20260301", **KY)
    w.remit([bill(901, 1, full_line("88305", "150.00", "65.00"), "150.00", "65.00")], "20260415", **KY)
    w.remit([bill(902, 1, cut_line("17313", "900.00", "505.00", "65.00") + full_line("11102", "150.00", "45.00", mods="59"),
                  "1050.00", "550.00")], "20260415", **KY)
    w.run(TODAY)
    _f, out, step = _drawer(w)
    act = step["action"] + " " + " ".join(step["steps"])
    for words in ("88305", "59 or XS", "11102", "specimen", "Mohs", "reopening"):
        assert words in act, (words, act)
    assert "88305" in out["verdict"]["sentence"]
    w.store.close()


def test_a_cut_of_about_half_never_reads_as_a_second_procedures_price(tmp_path, kind):  # noqa: F811
    """A second procedure cut to about half beside a larger one of the day. A short payment of that size says to check first whether the
    payer's own reduction explains it; here the remittance gives the reason (bundled), and the verdict leads with it."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "11102", "200.00", "100.00", cfi="MB") + clean(200, 30, "17311", "900.00", "610.00", cfi="MB"), "20260301", **KY)
    w.remit([bill(901, 1, full_line("17311", "900.00", "610.00"), "900.00", "610.00")], "20260415", **KY)
    w.remit([bill(902, 1, cut_line("11102", "200.00", "36.00", "64.00", carc="97"), "200.00", "36.00")], "20260415", **KY)
    w.run(TODAY)
    f, out, _step = _drawer(w)
    said = out["verdict"]["sentence"]
    assert f["procedure_code"] == "11102" and said.startswith("Paid in part, and the rest cut as bundled: "), said
    assert "Check first" not in said and "second procedure" not in said, said
    w.store.close()


def test_with_nothing_to_name_the_step_says_how_to_find_it(tmp_path, kind):  # noqa: F811
    w = World(tmp_path, kind)
    w.remit(clean(100, 60, "11102", "150.00", "100.00"), "20260301")
    w.remit([bill(901, 1, cut_line("11102", "150.00", "70.00", "30.00", carc="97"), "150.00", "70.00", cfi="12")], "20260415")
    w.run(TODAY)
    _f, out, step = _drawer(w)
    act = step["action"] + " " + " ".join(step["steps"])
    for words in ("$30.00", "other claims", "separate", "Let it go"):
        assert words in act, (words, act)
    assert "does not say" in out["verdict"]["sentence"], out["verdict"]["sentence"]
    w.store.close()


def test_the_letter_argues_the_cut_and_never_denies_a_reason_was_given(tmp_path, kind):  # noqa: F811
    """The rate letter says no reason on the remittance explains the lower amount. Here one does: the letter names it, the service it
    was bundled with, the modifier, and asks for the money that was taken."""
    from remitwatch import appeals
    w = World(tmp_path, kind)
    treatment_and_visit(w)
    w.run(TODAY)
    f = w.one(f"signal = '{SIG}'")
    pack = appeals.build_packet({"finding": dict(f, evidence=f["ev"]), "remit": {}, "claim": {}, "lines": []})
    text = pack["letter"]
    for words in ("$90.00", "99213", "modifier 25", "reopen", "236"):
        assert words.lower() in text.lower(), (words, text)
    assert "No multiple-procedure reduction" not in text and "usual allowed amount" not in text
    assert "modifier 25 to 99213" in pack["corrected_claim_instructions"], pack["corrected_claim_instructions"]
    w.store.close()


def test_the_words_say_both_parts_and_which_one_the_note_decides(tmp_path, kind):  # noqa: F811
    """$90.00 cut as bundled off a price already $40.00 under the usual amount: the drawer, the row and the letter ask for both and
    say that only the $90.00 rests on the note. With the cut right, the $40.00 is still asked for: the item is not let go."""
    from remitwatch import appeals, part_cut
    w = World(tmp_path, kind)
    priced_and_cut(w, "200.00", "90.00")
    w.run(TODAY)
    f, out, step = _drawer(w)
    said = out["verdict"]["sentence"]
    for words in ("$130.00", "$90.00", "$40.00", "$200.00", "owed either way"):
        assert words in said, (words, said)
    act = step["action"]
    assert "$130.00 more" in act and "ask for the $40.00 alone" in act and "Let it go" not in act, act
    assert "ask only for the part its price is below the usual amount" in part_cut.next_step(dict(f, evidence=f["ev"]))
    pack = appeals.build_packet({"finding": dict(f, evidence=f["ev"]), "remit": {}, "claim": {}, "lines": []})
    for words in ("$90.00", "$200.00", "$40.00", "$130.00", "fee schedule"):
        assert words in pack["letter"], (words, pack["letter"])
    w.store.close()


@pytest.mark.parametrize("group", ["CO", "PI", "OA"])
def test_the_reason_is_quoted_with_its_own_group(tmp_path, kind, group):  # noqa: F811
    """A payer can take the cut off under PI or OA. The biller looks for the reason on the remittance and the payer reads it in the
    letter: both have to see it as it was sent, never as CO."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "77280", "300.00", "240.00", cfi="12"), "20260301")
    w.remit([bill(901, 1, full_line("99213", "150.00", "90.00"), "150.00", "90.00", cfi="12")], "20260415")
    w.remit([bill(902, 1, cut_line("77280", "300.00", "150.00", "90.00", carc="97", group=group), "300.00", "150.00", cfi="12")], "20260415")
    w.run(TODAY)
    f = w.one(f"signal = '{SIG}'")
    said, _act, _row, pack = _said(w, f, TODAY)
    for text in (said, pack["letter"]):
        assert re.findall(r"\b[A-Z]{2}-97\b", text) == [f"{group}-97"], text
    w.store.close()


@pytest.mark.parametrize("today,past", [("2026-05-20", False), ("2026-07-15", True), ("2026-08-20", True)])
def test_no_corrected_claim_is_advised_after_its_limit(tmp_path, kind, today, past):  # noqa: F811
    """UnitedHealthcare takes a corrected claim for 90 days from the service, to Jun 30, 2026. A cut that names no service can be
    a missing modifier on the other one: until that day a corrected claim adds it. After it the step says the limit is over, and
    the missing modifier goes into the dispute, which is still open."""
    uhc = dict(payer="UNITEDHEALTHCARE", payer_id="87726")
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "77280", "300.00", "240.00", cfi="12"), "20260301", **uhc)
    w.remit([bill(902, 1, cut_line("77280", "300.00", "150.00", "90.00", carc="97"), "300.00", "150.00", cfi="12")], "20260415", **uhc)
    w.run("2026-05-01")
    w.run(today)
    f = w.one(f"signal = '{SIG}'")
    _verdict, act, _row, _pack = _said(w, f, today)
    assert f["work_state"] == "work_now" and "ispute the cut" in act and "25 on a visit" in act, act
    assert ("send a corrected claim that adds it" in act) != past, act
    assert ("limit for a corrected claim passed on Jun 30, 2026" in act and "say so in the dispute" in act) == past, act
    w.store.close()


@pytest.mark.parametrize("on_file", [True, False])
def test_two_reasons_on_one_line_are_looked_for_one_by_one(tmp_path, kind, on_file):  # noqa: F811
    """The visit's $90.00 and the pathology reading's $65.00 came off one Mohs line under two reasons of their own. $155.00 is the
    price of nothing that day: the step names each service with its amount where it is on file, else both amounts to look for."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "17311", "900.00", "620.00", cfi="12"), "20260301")
    if on_file:
        w.remit([bill(901, 1, full_line("99213", "150.00", "90.00") + full_line("88305", "150.00", "65.00"), "300.00", "155.00", cfi="12")], "20260415")
    w.remit([bill(902, 1, cut_line("17311", "900.00", "465.00", "90.00", carc="97", others="CAS*CO*236*65.00~"), "900.00", "465.00", cfi="12")],
            "20260415")
    w.run(TODAY)
    f = w.one(f"signal = '{SIG}'")
    assert (f["shortfall_cents"], f["ev"]["part_cut"]["cents"]) == (15500, 15500)
    said, act, _row, _pack = _said(w, f, TODAY)
    assert "$90.00" in act and "$65.00" in act and "allowed at $155.00" not in act, act
    if on_file:
        for text in (said, act):
            assert "99213" in text and "88305" in text, text
    w.store.close()


def test_each_reasons_own_amount_is_looked_for_before_their_sum(tmp_path, kind):  # noqa: F811
    """The same two amounts, and by chance a light treatment of that day allowed $155.00, their sum: the visit and the reading are
    what was taken out, each at its own reason's amount, never the light treatment."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "17311", "900.00", "620.00", cfi="12"), "20260301")
    w.remit([bill(901, 1, full_line("99213", "150.00", "90.00") + full_line("88305", "150.00", "65.00") + full_line("96910", "250.00", "155.00"),
                  "550.00", "310.00", cfi="12")], "20260415")
    w.remit([bill(902, 1, cut_line("17311", "900.00", "465.00", "90.00", carc="97", others="CAS*CO*236*65.00~"), "900.00", "465.00", cfi="12")],
            "20260415")
    w.run(TODAY)
    f = w.one(f"signal = '{SIG}'")
    said, act, _row, pack = _said(w, f, TODAY)
    for text in (said, act, pack["letter"]):
        assert "99213" in text and "88305" in text and "96910" not in text, text
    assert f["shortfall_cents"] == 15500, f["title"]
    w.store.close()


CASES = {
    # case: (payer, claim filing code, the visit's modifiers, the row's request, the step's own words in the letter's side papers)
    "medicare_no_25": (KY, "MB", "", "Add modifier 25 to 99213 by a Medicare reopening."),
    "medicare_has_25": (KY, "MB", "25", "File a redetermination with the note."),
    "advantage_no_25": (ANTHEM_MA, "16", "", "Add modifier 25 to 99213 on a corrected claim, and ask the payer to pay 77280 in full."),
    "advantage_has_25": (ANTHEM_MA, "16", "25", "Dispute the cut with the note."),
    "commercial_no_25": (dict(payer="ANTHEM", payer_id="ANTHM"), "12", "",
                         "Add modifier 25 to 99213 on a corrected claim, and ask the payer to pay 77280 in full."),
    "kentucky_medicaid_no_25": (KY_MEDICAID, "MC", "", "Add modifier 25 to 99213 on a corrected claim, and ask the payer to pay 77280 in full."),
    "kentucky_medicaid_has_25": (KY_MEDICAID, "MC", "25", "Send a corrected or new claim with the note."),
}


def _case(w, case):
    """The treatment cut by the visit of the day, at the payer and with the modifiers of the case: its item after the run."""
    payer, cfi, mods, _said = CASES[case]
    w.remit(clean(100, 30, "77280", "300.00", "240.00", cfi=cfi), "20260301", **payer)
    w.remit([bill(901, 1, full_line("99213", "150.00", "90.00", mods=mods), "150.00", "90.00", cfi=cfi)], "20260415", **payer)
    w.remit([bill(902, 1, cut_line("77280", "300.00", "150.00", "90.00", carc="97"), "300.00", "150.00", cfi=cfi)], "20260415", **payer)
    w.run(TODAY)
    return w.one(f"signal = '{SIG}'")


# the same request as the item's page words it, which is what the lists say (29 Dec 2026)
PAGE_ASKS = {
    "medicare_no_25": "If yes, ask Medicare for a reopening on myCGS or by phone: add modifier 25 to 99213 (claim CB0000901C017), and pay the 77280 without the cut",
    "medicare_has_25": "If yes, file a redetermination with the note, and ask Medicare to pay the 77280 without the cut",
    "advantage_no_25": "If yes, add modifier 25 to 99213 (claim CB0000901C017), send that as a corrected claim (frequency 7), and ask Anthem Medicare Advantage to pay",
    "advantage_has_25": "If yes, dispute the cut with the note, and ask Anthem Medicare Advantage to pay the 77280 without the cut",
    "commercial_no_25": "If yes, add modifier 25 to 99213 (claim CB0000901C017), send that as a corrected claim (frequency 7), and ask Anthem / BCBS to pay",
    "kentucky_medicaid_no_25": "If yes, add modifier 25 to 99213 (claim CB0000901C017), send that as a corrected claim (frequency 7), and ask Medicaid KY to pay",
    "kentucky_medicaid_has_25": "If yes, send a corrected or new claim with the note, and ask Medicaid KY to pay the 77280 without the cut",
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_the_row_and_the_export_say_the_note_first_then_the_one_request(tmp_path, kind, monkeypatch, case):  # noqa: F811
    """The export's "What to do" is the page's: read the note, then the request this payer takes for what the pair lacked, and when to let it
    go. A store no run has worded yet has the short form of the same (part_cut.next_step)."""
    import csv
    import io

    from remitwatch import part_cut
    from tests.test_dispute_after_corrected_limit import _page_line, _send_site
    w = World(tmp_path, kind)
    f = _case(w, case)
    assert part_cut.next_step(dict(f, evidence=f["ev"])) == (f"Read the note: if 77280 and 99213 were separate services, the cut is owed. {CASES[case][3]} If one was "
                                                             "part of the other, let it go.")
    c = _send_site(w, "server" if kind == "file" else "serverless", tmp_path, monkeypatch, TODAY)
    got = [(r["What happened"], r["What to do"]) for r in csv.DictReader(io.StringIO(c.get("/api/findings.csv?view=worklist").text))
           if r["Claim ID"] == "CB0000902C017"]
    assert got == [("Paid in part, the rest cut as bundled with another service", _page_line(c, f["finding_id"]))], got
    said = got[0][1]
    assert said.startswith("Read the note of Apr 1, 2026: was the 99213 about a problem separate from the 77280") and PAGE_ASKS[case] in said, said
    assert "$90.00 more" in said and "Let it go with the reason" in said, said


@pytest.mark.parametrize("case", sorted(CASES))
def test_the_packet_goes_by_the_payer_and_by_what_the_pair_lacked(tmp_path, kind, case):  # noqa: F811
    """The papers beside the step: a corrected claim's words where the payer takes one, Medicare's reopening where it does not, none
    where the pair was billed right; Kentucky's law on errors in payment for a commercial plan only; and the note's review asked the
    same question the step asks (was the visit apart from the treatment), never the generic one."""
    from remitwatch import appeals, codes, notes
    w = World(tmp_path, kind)
    f = _case(w, case)
    d = {"finding": dict(f, evidence=f["ev"]), "remit": {}, "claim": {}, "lines": []}
    pack = appeals.build_packet(d)
    fix = pack["corrected_claim_instructions"] or ""
    if case.endswith("has_25"):
        assert not fix, fix
    elif case.startswith("medicare"):
        assert "Add modifier 25 to 99213 (claim CB0000901C017), so that 77280 is paid without the reduction." in fix and "reopening" in fix, fix
    else:
        assert fix.startswith("Add modifier 25 to 99213 (claim CB0000901C017) and submit a corrected claim (frequency code 7"), fix
        assert "ask the payer to pay 77280 without the reduction" in fix, fix
    asks = ("The claims were billed with the modifier that says so. Please pay 77280 without the reduction." if case.endswith("has_25") else
            "Modifier 25 was left off 99213. Please reopen the claim to add it, a clerical error, and pay 77280 without the reduction."
            if case.startswith("medicare") else
            "Modifier 25 belongs on 99213. Please read the claim with it and pay 77280 without the reduction.")
    assert asks in pack["letter"], pack["letter"]
    # (a reopening for a missing modifier takes no records: its letter encloses no note)
    assert ("as the enclosed note shows" in pack["letter"]) == (case != "medicare_no_25"), pack["letter"]
    assert (codes.LEGAL["KRS_708"] in pack["letter"]) == case.startswith("commercial"), pack["letter"]
    assert codes.LEGAL["KRS_714"] not in pack["letter"], pack["letter"]
    ctx = notes.dispute_context(d)
    assert "took a part off 77280 as bundled with 99213" in ctx["issue"] and "separate services" in ctx["issue"], ctx["issue"]
    assert ctx["mode"] == "modifier_25", ctx
    w.store.close()


@pytest.mark.parametrize("code,beside,said", [("17313", "88305", "88305"), ("11102", "17000", "17000"),
                                              ("11102", None, "another service of that day the remittance does not name")])
def test_the_notes_review_reads_a_procedure_where_no_visit_is_in_the_pair(code, beside, said):
    """A pathology reading, another procedure, or nothing the remittance names: the review is of the procedures, not of a visit."""
    from remitwatch import notes
    cut = {"cents": 6500, "carc": "97", **({"with": {"code": beside, "modifiers": ""}} if beside else {})}
    ctx = notes.dispute_context({"finding": {"signal": SIG, "procedure_code": code, "evidence": {"part_cut": cut}}, "lines": []})
    assert ctx["mode"] == "procedure" and f"took a part off {code} as bundled with {said}." in ctx["issue"], ctx


@pytest.mark.parametrize("case,asked", [("kentucky_medicaid_has_25", "send a corrected or new claim with the note, and ask Medicaid KY to pay"),
                                        ("advantage_has_25", "dispute the cut with the note, and ask Anthem Medicare Advantage to pay")])
def test_a_pair_billed_right_is_asked_for_as_its_payer_hears_it(tmp_path, kind, case, asked):  # noqa: F811
    """Kentucky Medicaid hears no dispute of an ordinary claim: the claim goes again with the note, and nothing beside it says a
    corrected claim changes nothing (it said both). A plan that hears disputes gets one, and there a corrected claim changes nothing."""
    w = World(tmp_path, kind)
    _case(w, case)
    f, _out, step = _drawer(w)
    said = " ".join([step["action"], *step["steps"]])
    assert asked in step["action"], step["action"]
    again = case.startswith("kentucky")
    assert ("a corrected claim changes nothing" in said) != again and ("ispute" in said) != again, said
    assert "the note has to show the two were separate" in said, said
    assert ("build_packet" in str(step["buttons"])) != again, step["buttons"]
    assert f["work_state"] == "work_now" and f["shortfall_cents"] == 9000
    w.store.close()


def test_the_row_and_the_bulk_appeal_treat_it_as_a_decision(tmp_path, kind):  # noqa: F811
    """Its row says what happened in its own words, its kind of work is a check of the note, and no bulk appeal takes it: a person
    reads the note first."""
    from remitwatch import insights
    w = World(tmp_path, kind)
    treatment_and_visit(w)
    w.run(TODAY)
    f = w.one(f"signal = '{SIG}'")
    assert f["appeal_block"] == "check_first"
    label, what = insights.SIGNAL_LABELS[SIG]
    assert "bundled" in label.lower() and "note" in what.lower()
    assert SIG in insights.SHORT_LABELS and insights.work_type(SIG, f["actionable"]) == "check"
    w.store.close()


# =============================================================================================== other payers
def test_a_medicare_advantage_plan_takes_a_corrected_claim(tmp_path, kind):  # noqa: F811
    """No reopening outside Medicare: the visit's claim is corrected (frequency 7) with modifier 25, and the payer asked to pay the
    treatment again with it."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "77280", "300.00", "240.00", cfi="16"), "20260301", **ANTHEM_MA)
    w.remit([bill(901, 1, full_line("99213", "150.00", "90.00"), "150.00", "90.00", cfi="16")], "20260415", **ANTHEM_MA)
    w.remit([bill(902, 1, cut_line("77280", "300.00", "150.00", "90.00", carc="97"), "300.00", "150.00", cfi="16")], "20260415", **ANTHEM_MA)
    w.run(TODAY)
    f, _out, step = _drawer(w)
    act = step["action"] + " " + " ".join(step["steps"])
    assert f["actionable"] == "correct_and_resubmit" and "reopening" not in act and "corrected claim" in act, act
    w.store.close()


def test_another_clinicians_visit_is_named_as_such(tmp_path, kind):  # noqa: F811
    """The visit was with another clinician of the practice: the pair is still the payer's reason (it reads one group and specialty as
    one doctor), so it is named."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "77280", "300.00", "240.00", cfi="MB"), "20260301", **KY)
    w.remit([bill(901, 1, full_line("99213", "150.00", "90.00"), "150.00", "90.00", npi=DOC2)], "20260415", **KY)
    w.remit([bill(902, 1, cut_line("77280", "300.00", "150.00", "90.00"), "300.00", "150.00")], "20260415", **KY)
    w.run(TODAY)
    f = w.one(f"signal = '{SIG}'")
    assert f["ev"]["part_cut"]["with"]["code"] == "99213"
    w.store.close()


@pytest.mark.parametrize("mods,first", [("", "medicare_reopening"), ("25", "medicare_redetermination")])
def test_after_a_call_the_first_request_is_still_the_right_one(tmp_path, kind, mods, first):  # noqa: F811
    """Once work was sent and the payer answered, the item is a call, and the next level follows from the first request: a
    reopening for a missing modifier, a redetermination for a pair billed right. Other short payments are always reopened."""
    from remitwatch import routes
    w = World(tmp_path, kind)
    treatment_and_visit(w, mods=mods)
    w.run(TODAY)
    f = w.one(f"signal = '{SIG}'")
    assert routes._medicare_first(dict(f, evidence=f["ev"]), "call")[0] == first
    w.store.close()


@pytest.mark.parametrize("mods", ["57", "25"])
def test_a_visit_billed_with_57_asks_whether_the_surgery_was_decided_there(tmp_path, kind, mods):  # noqa: F811
    """The visit where a flap was decided went out with 57, and its $130.00 came off the flap as bundled. Whether the visit was about
    another problem is the wrong question, and its answer lets go of money that is owed: a visit where a 90-day surgery is decided is
    not in the surgery's payment. The step, the verdict, the row, the letter and the note review ask that. With 25 the ordinary
    question stays."""
    from remitwatch import notes
    anthem = dict(payer="ANTHEM", payer_id="ANTHM")
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "14041", "1500.00", "700.00", cfi="12"), "20260301", **anthem)
    w.remit([bill(901, 1, full_line("99214", "300.00", "130.00", mods=mods) + cut_line("14041", "1500.00", "570.00", "130.00", carc="97"),
                  "1800.00", "700.00", cfi="12")], "20260415", **anthem)
    w.run(TODAY)
    f = w.one(f"signal = '{SIG}'")
    assert (f["procedure_code"], f["shortfall_cents"], f["actionable"]) == ("14041", 13000, "appeal")
    said, act, row, pack = _said(w, f, TODAY)
    review = notes.dispute_context({"finding": dict(f, evidence=f["ev"]), "lines": []})["issue"]
    if mods == "25":
        assert "about a problem separate from the 14041" in act and "If the two were separate services" in said, act
        assert "say what makes the 99214 separate" in pack["letter"] and "another problem" in review
    else:
        for text in (act, row, review):
            assert "decided at" in text and "planned before that visit" in text, text
            assert "separate" not in text, text
        assert "decided at that visit (modifier 57)" in said and "separate" not in said, said
        assert "$130.00 more" in act and "Let it go" in act, act
        for words in ("modifier 57", "90-day global period", "decision for 14041", "$130.00"):
            assert words in pack["letter"], (words, pack["letter"])
        assert "another lesion" not in pack["letter"], pack["letter"]
    w.store.close()


# =============================================================================================== the other service, answered again since
def visit_gone_over(w, on, payer=KY, cfi="MB", *, again=None, denied=False):
    """The payer goes over the visit's claim (bill 901) again: its $90.00 taken back, then paid the same with the modifiers `again`,
    or denied as bundled, or neither."""
    out = [bill(901, 1, sv("99213", "-150.00", "-90.00", None, "1", "CAS*CO*45*-60.00~", DOS), "-150.00", "-90.00", status="22", cfi=cfi)]
    if again is not None:
        out.append(bill(901, 1, full_line("99213", "150.00", "90.00", mods=again), "150.00", "90.00", cfi=cfi))
    if denied:
        out.append(bill(901, 1, sv("99213", "150.00", "0.00", None, "1", "CAS*CO*97*150.00~", DOS), "150.00", "0.00", status="4", cfi=cfi))
    w.remit(out, on, **payer)


@pytest.mark.parametrize("today,listed_before", [("2026-05-20", True), ("2026-10-20", True), ("2026-10-20", False)])
def test_a_visit_corrected_since_leaves_the_cut_its_year(tmp_path, kind, today, listed_before):  # noqa: F811
    """The biller did what the step asks: the visit's claim was reopened and paid again with modifier 25 on May 10. The cut still
    stands on the treatment's claim. Medicare made it before the 25 was there, so a reopening of the treatment's own claim can take
    it off, for a year from its remittance: listed all that time, on a first run too, and in the weekly check. Until now the pair
    read as billed right all along: a redetermination of 120 days, then lost to the deadline."""
    w = World(tmp_path, kind)
    treatment_and_visit(w)
    if listed_before:
        w.run("2026-05-01")
    visit_gone_over(w, "20260510", again="25")
    w.run(today)
    f = w.one(f"signal = '{SIG}'")
    assert (f["work_state"], f["actionable"], f["shortfall_cents"]) == ("work_now", "correct_and_resubmit", 9000), f["state_rule"]
    # (due by the redetermination's last day while that can still go: a reopening does not stop its 120 days. 25 Dec 2026)
    early = today < "2026-08-18"
    assert f["appeal_deadline"] == ("2026-08-18" if early else "2027-04-15") and (not early or f["legal_deadline"] == "2027-04-15"), dict(f)
    said, act, row, pack = _said(w, f, today)
    assert "went out without modifier 25" in said and "99213-25" in said, said
    for words in ("reopening of the 77280's own claim", "99213-25", "May 10, 2026", "$90.00 more", "Read the note"):
        assert words in act, (words, act)
    for words in ("changes nothing", "redetermination", "add modifier 25", "came first"):
        assert words not in act, (words, act)
    assert "reopen the 77280's own claim" in row and "Add modifier" not in row, row
    assert "added since" in pack["letter"] and "reopen the claim for 77280" in pack["letter"], pack["letter"]
    assert "Add modifier 25" not in pack["corrected_claim_instructions"], pack["corrected_claim_instructions"]
    _row, lines, _words = _audited(w, today)
    assert (lines["listed"], lines["gap"], lines["past_window"]) == ([("77280", 9000)], [], [])
    w.store.close()


def test_a_visit_corrected_since_sends_the_cut_claim_again_outside_medicare(tmp_path, kind):  # noqa: F811
    """No reopening at a Medicare Advantage plan: the treatment's own claim goes again as a corrected claim, now that the visit is on
    file with 25. Nothing says to correct the visit a second time."""
    w = World(tmp_path, kind)
    _case(w, "advantage_no_25")
    visit_gone_over(w, "20260510", ANTHEM_MA, "16", again="25")
    w.run(TODAY)
    f = w.one(f"signal = '{SIG}'")
    _verdict, act, row, pack = _said(w, f, TODAY)
    assert "send the 77280's own claim again as a corrected claim (frequency 7)" in act and "99213-25" in act, act
    assert "reopening" not in act and "add modifier" not in act.lower(), act
    assert "77280's own claim again" in row and "Add modifier" not in row, row
    assert "added since" in pack["letter"] and "reopen" not in pack["letter"], pack["letter"]
    w.store.close()


@pytest.mark.parametrize("today", ["2026-05-20", "2026-10-20"])
def test_a_visit_corrected_before_the_cut_was_billed_right(tmp_path, kind, today):  # noqa: F811
    """The other way round: the visit was answered first without 25, then taken back and paid with it, and the treatment was cut the
    day after. The payer had the 25 when it made the cut, so it is a dispute: no reopening to add what is there. Once the dispute's
    window closes, the weekly check counts it as past its time, never as money no item holds."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "77280", "300.00", "240.00", cfi="MB"), "20260301", **KY)
    w.remit([bill(901, 1, full_line("99213", "150.00", "90.00"), "150.00", "90.00")], "20260410", **KY)
    visit_gone_over(w, "20260414", again="25")
    w.remit([bill(902, 1, cut_line("77280", "300.00", "150.00", "90.00"), "300.00", "150.00")], "20260415", **KY)
    w.run("2026-05-01")
    w.run(today)
    f = w.one(f"signal = '{SIG}'")
    assert f["actionable"] == "appeal" and "fix" not in f["ev"]["part_cut"], f["ev"]["part_cut"]
    _row, lines, _words = _audited(w, today)
    assert lines["gap"] == [], lines
    assert (lines["listed"] if today == TODAY else lines["past_window"]) in ([("77280", 9000)], [9000]), lines
    w.store.close()


@pytest.mark.parametrize("payer,cfi,asked", [(KY, "MB", "File a redetermination"), (dict(payer="ANTHEM", payer_id="ANTHM"), "12", "Dispute the cut")])
@pytest.mark.parametrize("denied", [False, True])
@pytest.mark.parametrize("mods", ["", "25"])
def test_a_visit_taken_back_since_leaves_nothing_to_bundle(tmp_path, kind, payer, cfi, asked, denied, mods):  # noqa: F811
    """$90.00 came off the treatment because the payer had paid the visit $90.00. On May 10 it took the visit's payment back, and
    denied it or not: it pays nothing for the visit now and still keeps its price out of the treatment. The $90.00 is owed whatever
    the note says: the words name the visit, ask for the money and never say to let it go."""
    from remitwatch import notes
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "77280", "300.00", "240.00", cfi=cfi), "20260301", **payer)
    w.remit([bill(901, 1, full_line("99213", "150.00", "90.00", mods=mods), "150.00", "90.00", cfi=cfi)], "20260415", **payer)
    w.remit([bill(902, 1, cut_line("77280", "300.00", "150.00", "90.00", carc="97"), "300.00", "150.00", cfi=cfi)], "20260415", **payer)
    w.run("2026-05-01")
    visit_gone_over(w, "20260510", payer, cfi, denied=denied)
    w.run(TODAY)
    f = w.one(f"signal = '{SIG}'")
    assert (f["work_state"], f["shortfall_cents"], f["ev"]["part_cut"]["with"]["code"]) == ("work_now", 9000, "99213")
    said, act, row, pack = _said(w, f, TODAY)
    for text in (said, act, row):
        assert "whatever the note says" in text and "99213" in text, text
    assert asked in act and "$90.00 more" in act, act
    for text in (act, row):
        assert "Read the note" not in text and "et it go" not in text and "odifier" not in text, text
    assert "taken back its payment for 99213" in pack["letter"] and "say what makes" not in pack["letter"], pack["letter"]
    assert "taken back" in notes.dispute_context({"finding": dict(f, evidence=f["ev"]), "lines": []})["issue"]
    if payer is KY:
        w.run("2026-10-20")                 # past the 120 days Medicare still reopens the claim, for a year
        f = w.one(f"signal = '{SIG}'")
        _verdict, act, row, _pack = _said(w, f, "2026-10-20")
        assert f["work_state"] == "work_now" and "reopening" in act and "odifier" not in act and "Read the note" not in act, act
    w.store.close()


@pytest.mark.parametrize("case", ["names_nothing", "taken_back", "billed_right"])
def test_a_first_run_late_in_the_year_still_lists_what_medicare_reopens(tmp_path, kind, case):  # noqa: F811
    """The first run reads a remittance six months old. The 120 days of a redetermination are over, so a pair billed right is past its
    time and makes no item. A cut whose claim Medicare still reopens (it names no service, so a modifier can be missing; or the
    visit was taken back since) is listed, as it is when it was found in time: the weekly check counted it as money no item holds."""
    today = "2026-10-20"
    w = World(tmp_path, kind)
    treatment_and_visit(w, mods="25") if case != "names_nothing" else w.remit(
        clean(100, 30, "77280", "300.00", "240.00", cfi="MB")
        + [bill(902, 1, cut_line("77280", "300.00", "150.00", "90.00"), "300.00", "150.00")], "20260415", **KY)
    if case == "taken_back":
        visit_gone_over(w, "20260510")
    w.run(today)
    got = items(w)
    _row, lines, _words = _audited(w, today)
    if case == "billed_right":
        assert got == [] and (lines["gap"], lines["past_window"]) == ([], [9000]), lines
    else:
        f = w.one(f"signal = '{SIG}'")
        assert (f["work_state"], f["late_kind"], f["late_until"], f["shortfall_cents"]) == ("work_now", "reopening", "2027-04-15", 9000)
        assert "reopening" in story.next_step(w.store.conn, f["finding_id"], today=today)["action"]
        assert (lines["listed"], lines["gap"]) == ([("77280", 9000)], []), lines
    w.store.close()


# =============================================================================================== the weekly check
def _audited(w, today=TODAY):
    """The short payments' row of the weekly check, its lines by list, and its words."""
    a = sc.self_audit(w.store.conn, today=today, force=True, why="weekly")
    lines = {lst: [(x["key"].split("|")[2], x["cents"]) for x in sc.audit_lists(w.store.conn, lst, limit=10_000)
                   if x["category"] == "short_vs_payer_rate"] for lst in ("gap", "listed")}
    past = (a.get("past_window") or {}).get("short_payments") or {}
    lines["past_window"] = [past["cents"]] * past["n"] if past else []
    said = next(x for x in sc.money_table(w.store.conn, today)["latest"]["rows"] if x["key"] == "short_payments")["notes"]
    return a["rows"]["short_payments"], lines, " ".join(said)


def test_the_weekly_check_counts_every_cut_and_shows_the_total(tmp_path, kind):  # noqa: F811
    """Two payments with a part cut as bundled: 77280 $90.00 under its usual amount (listed), and a Mohs at its usual half for a
    later procedure. Both are counted with what was cut, one of them as below the usual amount."""
    w = World(tmp_path, kind)
    treatment_and_visit(w)
    w.remit(clean(300, 80, "17311", "900.00", "620.00") + clean(400, 80, "14041", "1500.00", "700.00"), "20260301")
    w.remit([bill(911, 2, full_line("14041", "1500.00", "700.00"), "1500.00", "700.00", cfi="12")], "20260415")
    w.remit([bill(912, 2, cut_line("17311", "900.00", "310.00", "310.00", carc="97"), "900.00", "310.00", cfi="12")], "20260415")
    w.run(TODAY)
    r, lines, said = _audited(w)
    assert (r["part_cut_n"], r["part_cut_cents"], r["part_cut_low_n"], r["part_cut_low_cents"]) == (2, 9000 + 31000, 1, 9000), r
    assert lines == {"gap": [], "listed": [("77280", 9000)], "past_window": []}
    assert ('2 payments since January 2025 had a part cut as "bundled" with another service ($400 in all). It reads like a normal '
            "write-down, but it is money taken off the service. 1 of them came out below what the payer usually pays, by $90: each one "
            "still in time is on a list or counted above.") in said, said
    w.store.close()


@pytest.mark.parametrize("case,code,cents", [("one_unit", "77280", 9000), ("two_units", "17312", 6500), ("a_modifier", "77280", 9000)])
def test_the_weekly_check_finds_a_cut_the_lists_missed(tmp_path, kind, monkeypatch, case, code, cents):  # noqa: F811
    """Were the rule to list nothing, the check's own rules would still see the money: a line of several units and one billed with a
    modifier as well, by what the payer allowed before the cut and its usual amount."""
    from remitwatch import part_cut
    monkeypatch.setattr(part_cut, "read", lambda *a, **k: True)
    w = World(tmp_path, kind)
    if case == "two_units":
        w.remit(clean(100, 80, "17312", "600.00", "380.00", cfi="MB"), "20260301", **KY)
        w.remit([bill(902, 1, cut_line("17312", "1200.00", "695.00", "65.00", carc="B10", units="2"), "1200.00", "695.00")], "20260415", **KY)
    else:
        w.remit(clean(100, 80, "77280", "300.00", "240.00", cfi="MB"), "20260301", **KY)
        w.remit([bill(902, 1, cut_line("77280", "300.00", "150.00", "90.00", mods="" if case == "one_unit" else "59"), "300.00", "150.00")],
                "20260415", **KY)
    w.run(TODAY)
    assert items(w) == []
    r, lines, _said = _audited(w)
    assert lines["gap"] == [(code, cents)], lines
    assert (r["part_cut_n"], r["part_cut_low_n"], r["part_cut_low_cents"]) == (1, 1, cents)
    w.store.close()


def test_the_weekly_check_reads_a_cut_by_its_own_price_and_never_as_a_short_payment_too(tmp_path, kind, monkeypatch):  # noqa: F811
    """The payer priced the 77280 at $200.00 (its usual amount is $240.00) and cut $90.00 of it: $90.00 is missing, never the $130.00 to
    the usual amount, which the rule of the short payments would count. And the check leaves no table of its own behind."""
    from remitwatch import part_cut
    monkeypatch.setattr(part_cut, "read", lambda *a, **k: True)
    w = World(tmp_path, kind)
    w.remit(clean(100, 80, "77280", "300.00", "240.00", cfi="MB"), "20260301", **KY)
    w.remit([bill(902, 1, cut_line("77280", "300.00", "110.00", "90.00"), "300.00", "110.00")], "20260415", **KY)
    w.run(TODAY)
    assert items(w) == []
    r, lines, _said = _audited(w)
    assert lines["gap"] == [("77280", 9000)] and r["part_cut_low_cents"] == 9000, (lines, r)
    assert [n for (n,) in w.store.conn.execute("SELECT name FROM sqlite_temp_master WHERE name LIKE 'sc!_%' ESCAPE '!'")] == []
    w.store.close()


def test_a_habit_of_bundled_cuts_shows_among_the_causes_that_come_back(tmp_path, kind):  # noqa: F811
    from remitwatch import insights
    w = World(tmp_path, kind)
    treatment_and_visit(w)
    w.run(TODAY)
    w.store.conn.row_factory = None
    got = [c for c in insights.denial_causes(w.store.conn, "2026-05-01") if c["signal"] == SIG]
    assert [(c["label"], c["n90"], c["cents90"]) for c in got] == [("Part cut as bundled", 1, 9000)], got
    w.store.close()


def test_the_weekly_check_keeps_a_reopening_inside_its_year(tmp_path, kind):  # noqa: F811
    """Medicare reopens a missing modifier for a year: seven months on, the item is on the list and the check counts it as listed,
    never as money past its window."""
    w = World(tmp_path, kind)
    treatment_and_visit(w)
    w.run("2026-11-20")
    _r, lines, _said = _audited(w, "2026-11-20")
    assert (lines["listed"], lines["past_window"]) == ([("77280", 9000)], []), lines
    w.store.close()


@pytest.mark.parametrize("mods,lst", [("", "gap"), ("25", "past_window")])
def test_the_weekly_check_reads_which_window_a_cut_has(tmp_path, kind, monkeypatch, mods, lst):  # noqa: F811
    """With no item of it on file, seven months after the remittance: a visit that lacked modifier 25 can still be put right by a
    reopening, so the cut is missed money; a visit billed with it had only the dispute, 120 days, and is past its window."""
    from remitwatch import part_cut
    monkeypatch.setattr(part_cut, "read", lambda *a, **k: True)
    w = World(tmp_path, kind)
    treatment_and_visit(w, mods=mods)
    w.run("2026-11-20")
    _r, lines, _said = _audited(w, "2026-11-20")
    assert (lines["gap"], lines["past_window"]) == (([("77280", 9000)], []) if lst == "gap" else ([], [9000])), lines
    w.store.close()


def test_a_cut_answered_twice_counts_once(tmp_path, kind):  # noqa: F811
    """The claim corrected for something else and answered with the same cut: one cut, by its newest answer."""
    w = World(tmp_path, kind)
    treatment_and_visit(w)
    w.remit([bill(902, 1, cut_line("77280", "300.00", "150.00", "90.00"), "300.00", "150.00")], "20260520", **KY)
    w.run(TODAY)
    r, lines, _said = _audited(w)
    assert (r["part_cut_n"], r["part_cut_cents"], r["part_cut_low_cents"]) == (1, 9000, 9000), r
    assert lines["listed"] == [("77280", 9000)]
    w.store.close()
