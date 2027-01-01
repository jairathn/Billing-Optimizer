"""
One plan entered twice in EMA, as the patient's first insurer and as the second (1 Jan 2027).

A visit's claim went to the patient's Medicare Advantage plan, which paid it and left a $30 copay. EMA listed the same company again as the second
insurer, so the office sent that one a claim too. The company answered it as a copy of the first claim (OA-18), as the insurer that pays first: it knows one
plan, not two. The list still told staff to bill the second one for the copay. The copay is the patient's.

A real second plan of the company answers as the second payer, or pays: that share is still asked for. Invented patients, claims and amounts only.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tests import ema_fixtures as F
from tests.test_detect_second_payer_more import S, W, ema_claim, late
from tests.test_ema_wiring import remit
from tests.test_second_payer_read_by_hand import sent

D = dt.datetime
TODAY = "2026-07-10"
AETNA_MA, AETNA = "Aetna Medicare Advantage", "Aetna"
PLAN = "ESA - MEDICARE MA (TESTPLAN)"


@pytest.fixture(params=["file", "compact", "image"])
def w(request, tmp_path, monkeypatch):
    got = W(request.param, tmp_path, monkeypatch)
    yield got
    got.close()


def answer(w, k, *why, paid=0, on="2026-04-01", status="1", allowed=12000):
    tk = remit(w.s, trace=F.check_no(100 + k), paid_on=on, payer="AETNA", status=status,
               claims=[{"pcn": F.claim_id(8, sub=k), "last": "SAMPLE", "first": "DELTA",
                        "lines": [(S, "99213", 150, paid, list(why), {"allowed_cents": allowed})]}])
    w.conn.execute("UPDATE claims SET claim_filing_indicator = '16', contract_class = ? WHERE transaction_key = ?", (PLAN, tk))
    w.conn.commit()
    return tk


def visit(w, *copies, sent_on="2026-04-20", second=AETNA):
    """The plan paid $90 and left a $30 copay; each of `copies` is a later answer of the company: (its reasons, what it paid, its claim status)."""
    answer(w, 1, ("CO", "45", 30), ("PR", "3", 30), paid=90)
    if sent_on:
        sent(w, F.claim_id(8, sub=2), sent_on, payer="AETNA")
        w.conn.execute("UPDATE claims_837 SET payer_resp = 'S'")
        w.conn.commit()
    for k, (why, paid, status) in enumerate(copies, 2):
        answer(w, k, *why, paid=paid, on=f"2026-05-{k:02d}", status=status, allowed=0)
    w.load(ema_claim(8, second=second, primary=AETNA_MA, payer=AETNA_MA, check=F.check_no(101)) + [late(D(2026, 7, 8))])
    w.run(TODAY)
    return w.items("signal = 'SECONDARY_NOT_BILLED'")


COPY = ([("OA", "18", 150)], 0, "1")


def left_out(w):
    counts = w.wiring()
    return counts.get("snb_same_plan"), counts.get("snb_same_plan_cents")


@pytest.mark.parametrize("copies", [[COPY], [COPY, COPY], [([("CO", "18", 150)], 0, "4")]])
def test_a_claim_the_company_took_for_a_copy_of_the_first_leaves_the_copay_to_the_patient(w, copies):
    assert visit(w, *copies) == [] and left_out(w) == (1, 3000), (w.snb(), w.wiring())


def test_an_item_listed_before_the_copy_came_back_leaves_by_that_rule(w):
    f = visit(w)
    assert [(x["shortfall_cents"]) for x in f] == [3000], f
    answer(w, 2, ("OA", "18", 150), on="2026-07-08", allowed=0)
    w.run("2026-07-12")
    gone = w.conn.execute("SELECT rule FROM item_decisions WHERE kind = 'gone' AND finding_id = ?", (f[0]["finding_id"],)).fetchall()
    assert w.items("signal = 'SECONDARY_NOT_BILLED'") == [] and [tuple(r) for r in gone] == [("detect:snb_same_plan",)], gone


@pytest.mark.parametrize("case", ["never sent", "the copy came before we sent it", "another reason beside it", "another insurer", "it paid"])
def test_any_other_answer_still_asks_the_second_insurer(w, case):
    got = visit(w, *{"another reason beside it": [([("OA", "18", 50), ("CO", "16", 100)], 0, "1")], "it paid": []}.get(case, [COPY]),
                sent_on={"never sent": None, "the copy came before we sent it": "2026-06-20"}.get(case, "2026-04-20"),
                second="CIGNA TEST PLAN" if case == "another insurer" else AETNA)
    assert [(x["shortfall_cents"]) for x in got] == [3000] and left_out(w) == (None, None), (got, w.wiring())
