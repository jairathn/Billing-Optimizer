"""
Medicare answers a service again, and the second insurer takes its old payment of the share back: that is no answer to the share Medicare leaves now
(2 Jan 2027). The share is open with nobody asked for it, so it is a row, and the page says what the second insurer needs: Medicare's new answer. The
supplement mostly pays the new share in the same remittance, for the whole claim with no service lines at times: then nothing is open.

In ModMed's postings a takeback stands for weeks or months as the payment it took back, for it is posted late.

Every row is invented; the remittances and EMA's reports go through the real loaders and the Detector, on the server's store, the compact one and its
image.
"""
from __future__ import annotations

import datetime as dt
import sqlite3

import pytest

from remitwatch import story
from tests import ema_fixtures as F
from tests.test_detect_second_payer_more import S, SUP, _env, remit, w  # noqa: F401
from tests.test_the_second_payer_has_only_the_old_answer import PAID, TODAY, agrees, back, in_ema, medicare, none, one, posting, supplement

D = dt.date
LESS = [(S, "99213", 150, 40, [("CO", "45", 100), ("PR", "2", 10)], {"allowed_cents": 5000})]


def takes(w, how, on="2026-05-05", k=9, whole=0):
    """The supplement takes its $18.00 back: out of a later check (beside a claim of another patient), or by reversing its answer. `whole`: the
    dollars it pays the claim anew on that remittance, naming no service."""
    claims = [{"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA", "status": "2", "lines": [(S, "99213", 150, whole, [("OA", "23", 150 - whole)])]}] if whole else []
    if how == "a reversal":
        claims.append({"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA", "status": "22",
                       "lines": back([(S, "99213", 150, 18, [("OA", "23", 132)])])})
    else:
        claims.append({"pcn": F.claim_id(50 + k), "last": "OTHER", "first": "ECHO", "lines": [("2026-03-05", "99212", 90, 0, [("PR", "1", 90)])]})
    tk = remit(w.s, trace=F.check_no(700 + k), paid_on=on, payer=SUP, claims=claims)
    if how != "a reversal":
        w.conn.execute("INSERT INTO plb (transaction_key, payer_name, payment_date, reason_code, reference, amount_cents) VALUES (?, ?, ?, 'WO', ?, 1800)",
                       (tk, SUP, on, F.claim_id(8)))
    if whole:
        lk, = w.conn.execute("SELECT l.line_key FROM lines l JOIN claims c USING (claim_key) WHERE c.transaction_key = ? AND c.claim_status_code = '2'", (tk,)).fetchone()
        w.conn.execute("UPDATE adjustments SET line_key = NULL, level = 'claim' WHERE line_key = ?", (lk,))
        w.conn.execute("DELETE FROM lines WHERE line_key = ?", (lk,))
    w.conn.commit()


def anew(w, on, lines=PAID):
    medicare(w, on, back(PAID), status="22", k=2)
    medicare(w, on, lines, k=3)


def both_paid(w):
    medicare(w, "2026-04-01", PAID)
    supplement(w, "2026-04-15", ("OA", "23", 132), paid=18)


WAS = posting(D(2026, 4, 17), 18, k=1)
OFF = posting(D(2026, 5, 7), -18, k=9)


@pytest.mark.parametrize("medicare_on", ["2026-04-25", "2026-05-20"], ids=["before the takeback", "after it"])
@pytest.mark.parametrize("posted", [True, False], ids=["in ModMed", "not in ModMed yet"])
@pytest.mark.parametrize("how", ["a later check", "a reversal"])
@pytest.mark.parametrize("lines,cents", [(PAID, 1800), (LESS, 1000)], ids=["the same share", "less"])
def test_the_share_medicare_leaves_now_is_a_row(w, lines, cents, how, posted, medicare_on):
    both_paid(w)
    anew(w, medicare_on, lines)
    takes(w, how)
    w.load(in_ema(WAS, *([OFF] if posted else [])))
    w.run(TODAY)
    f = one(w)
    assert (f["work_state"], f["state_rule"], f["shortfall_cents"]) == ("work_now", "second_needs_new_answer", cents), f
    agrees(w, cents)


def test_the_page_says_what_became_of_the_old_payment(w):
    both_paid(w)
    anew(w, "2026-04-25")
    takes(w, "a later check")
    w.load(in_ema(WAS, OFF))
    w.run(TODAY)
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    out = story.explain(w.conn, one(w)["finding_id"], today=TODAY)
    w.conn.row_factory = was
    said = " ".join([out["verdict"]["sentence"], out["next_step"]["action"], *out["next_step"]["steps"]])
    for part in ("TEST MEDIGAP LIFE answered on Apr 15, 2026, before MEDICARE TEST REGION paid: it has not seen that payment",
                 "ask it to process the coinsurance ($18.00) again",
                 "Say that it took its payment back, and that MEDICARE TEST REGION has paid the claim again since"):
        assert part in said, (part, said)


# ============================================================ the share is paid all the same
@pytest.mark.parametrize("how", ["a later check", "a reversal"])
def test_the_new_share_paid_for_the_whole_claim_is_paid(w, how):
    """It took the old $18.00 back and paid $18.00 for the claim on the same remittance, naming no service: 31 services of the last year were so."""
    both_paid(w)
    anew(w, "2026-04-25")
    takes(w, how, whole=18)
    w.load(in_ema(WAS, posting(D(2026, 5, 7), 0, k=9)))
    w.run(TODAY)
    none(w)
    agrees(w)


@pytest.mark.parametrize("how", ["a later check", "a reversal"])
def test_the_new_share_paid_by_a_check_only_modmed_shows_is_paid(w, how):
    both_paid(w)
    anew(w, "2026-04-25")
    takes(w, how)
    w.load(in_ema(WAS, OFF, posting(D(2026, 6, 1), 18, k=20)))
    w.run(TODAY)
    none(w)
    agrees(w)


def test_the_new_share_paid_by_the_service_is_paid(w):
    both_paid(w)
    anew(w, "2026-04-25", LESS)
    takes(w, "a reversal")
    supplement(w, "2026-05-05", ("OA", "23", 140), paid=10, k=10)
    w.load(in_ema(WAS, OFF, posting(D(2026, 5, 7), 10, k=10)))
    w.run(TODAY)
    none(w)
    agrees(w)


# ============================================================ Medicare refused a copy of the claim: its payment, and the share, are as they were
COPY = [(S, "99213", 150, 0, [("OA", "18", 150)])]


@pytest.mark.parametrize("modmed", [True, False], ids=["in ModMed", "not in ModMed"])
@pytest.mark.parametrize("how", ["a later check", "a reversal"])
def test_medicares_refusal_of_a_copy_does_not_answer_the_takeback(w, how, modmed):
    both_paid(w)
    medicare(w, "2026-04-20", COPY, k=2)
    takes(w, how)
    if modmed:
        w.load(in_ema(WAS, OFF))
    w.run(TODAY)
    got = w.items("work_state IN ('work_now', 'waiting', 'cant_check') AND COALESCE(stale, 0) = 0")
    assert [(f["signal"], f["work_state"], f["state_rule"], f["shortfall_cents"]) for f in got] == [("TAKEBACK", "work_now", "bill_patient", 1800)], got


@pytest.mark.parametrize("how", ["a later check", "a reversal"])
def test_medicares_refusal_after_it_took_its_payment_back_does(w, how):
    """Medicare took its own payment back and refused the service: the supplement took back what it did not owe, and the refusal is the work."""
    both_paid(w)
    medicare(w, "2026-04-20", back(PAID), status="22", k=2)
    medicare(w, "2026-04-20", [(S, "99213", 150, 0, [("CO", "16", 150)])], k=3)
    takes(w, how)
    w.load(in_ema(WAS, OFF))
    w.run(TODAY)
    got = w.items("work_state IN ('work_now', 'waiting', 'cant_check') AND COALESCE(stale, 0) = 0")
    assert [f["signal"] for f in got if f["signal"] in ("TAKEBACK", "SECONDARY_NOT_BILLED")] == [] and any(f["category"] == "denial" for f in got), got
