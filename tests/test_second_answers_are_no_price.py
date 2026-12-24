"""What a payer allowed on a line it answered after another payer is no price of its own.

A payer that pays second often answers with claim status 1, as if it were the only payer, and says so in a reason (CARC 22 or
23). The amount it allows there is what the first payer left, or a price of the two plans together. The short payment rule
has long left such an answer out of what it judges. The rates it judges by left it in: a few of them moved a payer's usual
amount, and every line of the code was then measured against a price the payer never set.

Everything here is invented: names, member numbers, provider ids, claim ids, payer claim numbers, traces and amounts. Each
test runs on both kinds of store: the server's file and the serverless image held in memory."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import insurer_map  # noqa: E402
from remitwatch.detect import Detector  # noqa: E402
from tests.test_plan_rates import DR, claim, many, pcn, types, visit  # noqa: E402
from tests.test_sizes_and_rates import DOC, World, sv  # noqa: E402

CIGNA = {"payer": "CIGNA HEALTHCARE", "payer_id": "CIGNA"}
TODAY = "2026-06-15"


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


@pytest.fixture
def w(tmp_path, kind):
    world = World(tmp_path, kind)
    types(world, (DOC, "100.00", DR, 1))
    yield world
    world.store.close()


def after(i: int, code: str, charge: str, first: str, allowed: str, *, at: str = "OA*23", mods: str = "", **kw) -> str:
    """A payer's answer after another payer, sent with claim status 1: it allowed `allowed`, paid it, and says what was settled before
    it (`first`) with CARC 23."""
    rest = float(charge) - float(first) - float(allowed)
    cas = f"CAS*{at}*{float(first):.2f}~" + (f"CAS*CO*45*{rest:.2f}~" if rest else "")
    return claim(i, sv(code, charge, allowed, allowed, "1", cas, "20260401", mods), charge, allowed, **kw)


def second(w: World, start: int, n: int, code: str, charge: str, first: str, allowed: str, **kw) -> None:
    """`n` services Cigna paid first and Anthem answered after it (`after`), on the same bill, code and date."""
    w.remit([visit(start + k, code, charge, first, cfi="CI") for k in range(n)], "20260410", **CIGNA)
    w.remit([after(start + k, code, charge, first, allowed, **kw) for k in range(n)], "20260425")


def left_out(det) -> tuple[int, int]:
    return det.ema_counts.get("second_answers_not_rates", 0), det.ema_counts.get("second_answers_not_rates_cents", 0)


def key(det, code: str, group: str = "Anthem / BCBS") -> dict:
    return det.yard[(group, "2026", code, "office", "")]


def test_a_payers_answers_after_another_payer_set_no_usual_amount(w):
    """Anthem allowed a biopsy $100.00 on 24 lines of its own, and $40.00 on 60 lines Cigna had paid first. Its usual amount is the
    $100.00: a line of its own allowed $60.00 is $40.00 short. (Read on all 84 lines the usual amount was $40.00, and the line was on
    no list.)"""
    w.remit(many(100, 24, "11102", "200.00", "100.00"), "20260420")
    second(w, 200, 60, "11102", "200.00", "90.00", "40.00")
    w.remit([visit(900, "11102", "200.00", "60.00")], "20260520")
    det = w.run(today=TODAY)
    row = w.one("signal='UNDERPAID_VS_OWN_RATE'")
    assert (row["patient_control_number"], row["expected_cents"], row["shortfall_cents"]) == (pcn(900), 10000, 4000), row["title"]
    assert row["ev"]["usual_n"] == 25, row["ev"]            # its own 24 lines and the short one
    assert left_out(det) == (60, 60 * 4000)
    # neither the table of usual rates, nor the median of every payer's lines
    rate = det.rates[("Anthem / BCBS", "2026", "11102", "physician", "office")]
    assert (rate["mode"], rate["n"]) == (10000, 25)
    market = det.market[("2026", "11102", "physician", "office")]
    assert (market["median"], market["n"]) == (9000, 25 + 60), "Cigna's own 60 lines count, Anthem's after them do not"


def test_the_share_a_payer_allows_a_second_procedure_is_read_on_its_own_answers(w):
    """Anthem pays the day's second procedure half: 16 biopsies beside a Mohs at $75.00 of its $150.00. On 40 more, which Cigna had paid
    first, it allowed the biopsy $150.00, what Cigna left. Its share for a second procedure is half, not all."""
    def two(i: int, biopsy: str, *, first: str = "0.00", **kw) -> str:
        cut = float("200.00") - float(biopsy) - float(first)
        reasons = (f"CAS*OA*23*{first}~" if float(first) else "") + f"CAS*CO*45*{cut:.2f}~"
        return claim(i, sv("17311", "900.00", "600.00", "600.00", "1", "CAS*CO*45*300.00~")
                     + sv("11104", "200.00", biopsy, biopsy, "1", reasons), "1100.00", f"{600 + float(biopsy):.2f}", **kw)
    w.remit(many(100, 25, "11104", "200.00", "150.00") + [two(200 + k, "75.00") for k in range(16)], "20260420")
    w.remit([two(300 + k, "40.00", cfi="CI") for k in range(40)], "20260410", **CIGNA)
    w.remit([two(300 + k, "150.00", first="40.00") for k in range(40)], "20260425")
    det = w.run(today=TODAY)
    assert det.mppr[("Anthem / BCBS", 2)]["pct"] == 0.5 and det.mppr[("Anthem / BCBS", 2)]["n"] == 16, det.mppr
    assert left_out(det) == (40, 40 * 15000), "the Mohs beside each names no other payer"


def test_the_same_reason_with_no_other_payers_answer_on_file_is_the_payers_own_price(w):
    """24 lines name an earlier settlement (CARC 23), and nobody else's answer of those services is on file: they are Anthem's own
    answers, worked out again, and its usual amount rests on them."""
    w.remit([after(100 + k, "11102", "200.00", "20.00", "100.00") for k in range(24)], "20260425")
    det = w.run(today=TODAY)
    assert (key(det, "11102")["mode"], key(det, "11102")["n"]) == (10000, 24) and left_out(det) == (0, 0)


def test_a_payer_worked_out_again_after_a_second_payer_answered_is_still_the_first(w):
    """Anthem paid 24 biopsies again and named its own first settlement (CARC 23). Cigna's answers of them on file were sent as second
    payer (claim status 2), so Anthem came first: the $100.00 is its own price."""
    w.remit([after(100 + k, "11102", "200.00", "90.00", "10.00", status="2", cfi="CI") for k in range(24)], "20260410", **CIGNA)
    w.remit([after(100 + k, "11102", "200.00", "20.00", "100.00") for k in range(24)], "20260425")
    det = w.run(today=TODAY)
    assert (key(det, "11102")["mode"], key(det, "11102")["n"]) == (10000, 24) and left_out(det) == (0, 0)


@pytest.mark.parametrize("at", ["OA*23", "CO*22"])
def test_an_answer_after_another_payers_refusal_sets_no_price_either(w, at):
    """Cigna refused 30 visits because another payer pays first (CARC 22, $0.00), and Anthem's answers of them name another payer too:
    whichever paid first, the $40.00 is no price to measure others by."""
    refused = [claim(200 + k, sv("11102", "200.00", "0.00", None, "1", "CAS*CO*22*200.00~"), "200.00", "0.00", cfi="CI") for k in range(30)]
    w.remit(many(100, 24, "11102", "200.00", "100.00"), "20260420")
    w.remit(refused, "20260410", **CIGNA)
    w.remit([after(200 + k, "11102", "200.00", "20.00", "40.00", at=at) for k in range(30)], "20260425")
    det = w.run(today=TODAY)
    assert (key(det, "11102")["mode"], key(det, "11102")["n"]) == (10000, 24) and left_out(det) == (30, 30 * 4000)


def test_an_answer_that_names_no_allowed_amount_never_was_a_price(w):
    """Three answers after Cigna that say what was paid and allow nothing by name: no rate was ever read on them, so they are not counted
    among the answers left out."""
    w.remit([visit(200 + k, "11102", "200.00", "90.00", cfi="CI") for k in range(3)], "20260410", **CIGNA)
    w.remit([claim(200 + k, sv("11102", "200.00", "40.00", None, "1", "CAS*OA*23*160.00~"), "200.00", "40.00") for k in range(3)], "20260425")
    det = w.run(today=TODAY)
    assert [x.get("allowed_cents") or 0 for x in det.lines if x["payer_group"] == "Anthem / BCBS"] == [0, 0, 0]
    assert left_out(det) == (0, 0)


def test_a_products_own_amount_is_read_on_the_payers_own_answers(w):
    """Anthem's HMO (claim filing indicator HM): a line of its own allowed $60.00, and nine lines Cigna had paid first at the same
    $60.00. The nine are no price of the product, so the one line is short of Anthem's $100.00 (it was passed over as the product's own
    amount). The HMO pays its visits Anthem's price, so its shave is held to Anthem's too."""
    w.remit(many(100, 24, "11102", "200.00", "100.00") + many(130, 24, "99213", "150.00", "90.00")
            + many(160, 3, "99213", "150.00", "90.00", cfi="HM"), "20260420")
    second(w, 200, 9, "11102", "200.00", "90.00", "60.00", cfi="HM")
    w.remit([visit(900, "11102", "200.00", "60.00", cfi="HM")], "20260520")
    det = w.run(today=TODAY)
    row = w.one("signal='UNDERPAID_VS_OWN_RATE'")
    assert (row["patient_control_number"], row["shortfall_cents"]) == (pcn(900), 4000), row["title"]
    assert not det.ema_counts.get("paid_product_own_amount")


def test_the_insurer_map_reads_its_prices_on_the_same_lines(w, kind):
    """The map takes its prices from detection's own lines: none is missed, its list has the $100.00 on Anthem's own 24 lines, and the 60
    lines after Cigna are still counted as a second insurer's."""
    w.remit(many(100, 24, "11102", "200.00", "100.00"), "20260420")
    second(w, 200, 60, "11102", "200.00", "90.00", "40.00")
    det = Detector(w.store, run_id="map", today=TODAY)
    det.keep_rate_lines = True
    det.run()
    built = insurer_map._Build(det)
    built.run()
    assert {c["name"]: c["missed"] for c in built.checks} == {"lines and cents": 0, "lines behind prices": 0, "rows and plans": 0,
                                                             "items on a plan": 0}
    c = w.store.conn
    said = c.execute("SELECT price_cents, lines, lines_all FROM imap_list_prices WHERE code = '11102' AND price_cents <> 9000").fetchall()
    assert [tuple(r) for r in said] == [(10000, 24, 24)]
    assert c.execute("SELECT SUM(lines) FROM imap_uses WHERE use = 'second'").fetchone()[0] == 60
