"""
A visit of a patient whose name an insurer spells otherwise (1 Jan 2027).

EMA's postings are tied to a remittance's claim by the check, the day, the code, the amount and the patient's name. Where several patients of one check had the
same visit, only the name tells them apart; and an insurer's remittance may give a married name, a second surname or a short first name that EMA does not hold.
Such a visit was tied to nothing, and the site saw nothing of what EMA shows of it: four rows told billers to bill a second insurer that had paid in full, and
one to bill a patient who owed nothing. The claim the practice sent for that very bill names the patient as EMA does.

An answer without the practice's claim number gets its number at the start of an analysis: what EMA shows of its visit has to follow in that same run.

Invented patients, claims and amounts only.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import x12_837
from tests import ema_fixtures as F
from tests.test_an_answer_without_our_claim_number import sent
from tests.test_detect_second_payer_more import CAN_SERIALIZE, MED835, S, SUP, W, ema_medicare, late
from tests.test_ema_wiring import charge, pay, remit

D = dt.date
TODAY = "2026-07-10"
AS_SENT = F.x12_name(1)                     # the patient as the practice's claim and EMA name them
AS_ANSWERED = ("STONE", "B")                # as this insurer's remittance does
CHECK = F.check_no(700)


@pytest.fixture(params=["file", "compact", "image"])
def w(request, tmp_path, monkeypatch):
    if request.param == "image" and not CAN_SERIALIZE:
        pytest.skip("this SQLite build cannot serialize a store image")
    got = W(request.param, tmp_path, monkeypatch)
    x12_837.ensure_schema(got.conn)
    yield got
    got.close()


def two_patients(w, *, named=AS_ANSWERED, number=F.claim_id(8), paid=72):
    """Medicare pays the same visit of two patients on one check and sends both on to the supplement: bill 8's, whose name it gives as `named`, and bill 9's."""
    line = (S, "99213", 150, paid, [("CO", "45", 60), ("PR", "2", 90 - paid)], {"allowed_cents": 9000})
    return remit(w.s, trace=CHECK, paid_on="2026-04-01", payer=MED835, claims=[
        {"pcn": number, "last": named[0], "first": named[1], "crossover": SUP, "lines": [line]},
        {"pcn": F.claim_id(9), "last": F.x12_name(3)[0], "first": F.x12_name(3)[1], "crossover": SUP, "lines": [line]}], status="19")


def in_ema(*, second_paid=18, **kw):
    """EMA's two claims; the supplement has paid its share of bill 8's."""
    rows = ema_medicare(8, patient=1, check=CHECK, **kw) + ema_medicare(9, patient=3, check=CHECK, **kw) + [late(D(2026, 7, 9))]
    if second_paid:
        rows.append(pay(F.link_no(8), "SUP0008", second_paid, patient=1, posted=D(2026, 4, 20), payer=SUP, primary=F.PAYERS["medicare"], secondary=SUP))
    return rows


def open_shares(w):
    return sorted((f["patient_control_number"], f["shortfall_cents"]) for f in w.items(
        "signal = 'SECONDARY_NOT_BILLED' AND work_state IN ('work_now', 'waiting', 'cant_check') AND COALESCE(stale, 0) = 0"))


def tied(w, n):
    """The bill EMA's claim n is tied to, and how."""
    return tuple(w.conn.execute("SELECT bill, method FROM ema_link_map WHERE link = ?", (F.link_no(n),)).fetchone() or (None, None))


NINE = (F.claim_id(9), 1800)


def test_the_claim_as_sent_ties_the_visit_and_the_second_insurers_payment_is_seen(w):
    """Both visits are alike on Medicare's check, and its remittance names the first patient as EMA does not: the practice's own claim does."""
    sent(w, F.claim_id(8), "99213", who=AS_SENT, payer="MEDICARE KY")
    two_patients(w)
    w.load(in_ema())
    w.run(TODAY)
    assert tied(w, 8) == (F.bill_id(8), "payment") and tied(w, 9) == (F.bill_id(9), "payment")
    assert open_shares(w) == [NINE]             # (the other patient's share: nobody paid it)


@pytest.mark.parametrize("who, bill", [(("OTHER", "ZULU"), 8), (AS_SENT, 30)], ids=["the claim names neither", "another bill's claim"])
def test_without_a_claim_that_says_so_nothing_is_tied(w, who, bill):
    """The name proves nothing where the practice's claim for that bill does not give EMA's name either, or another bill's claim does."""
    sent(w, F.claim_id(bill), "99213", who=who, payer="MEDICARE KY")
    two_patients(w)
    w.load(in_ema())
    w.run(TODAY)
    assert tied(w, 8) == (None, None) and tied(w, 9) == (F.bill_id(9), "payment")
    assert open_shares(w) == [(F.claim_id(8), 1800), NINE]


def test_the_name_as_sent_picks_the_bill_when_only_the_amounts_differ(w):
    """Two bills of that day answered on one check, and EMA posted another amount than either: the name alone says whose it is."""
    sent(w, F.claim_id(8), "99213", who=AS_SENT, payer="MEDICARE KY")
    two_patients(w)
    w.load(in_ema(paid=70))
    assert tied(w, 8) == (F.bill_id(8), "payment")


@pytest.mark.parametrize("links, want", [(1, (F.bill_id(8), "patient_day")), (2, (None, None))], ids=["one visit in EMA", "two alike"])
def test_a_refusal_nobody_posted_is_tied_by_the_claim_as_sent(w, links, want):
    """The insurer refused the visit and nobody posted it: the day, the code, the charge and the patient's name tie it, the name as sent too. Two claims of EMA
    that fit alike tie to neither."""
    sent(w, F.claim_id(8), "99213", who=AS_SENT)
    remit(w.s, trace=CHECK, paid_on="2026-04-01", payer="AETNA", claims=[
        {"pcn": F.claim_id(8), "last": AS_ANSWERED[0], "first": AS_ANSWERED[1], "lines": [(S, "99213", 150, 0, [("PR", "96", 90), ("CO", "45", 60)])]}])
    w.load([charge(F.link_no(8 + i), patient=1, primary="AETNA") for i in range(links)] + [late(D(2026, 7, 9))])
    assert tied(w, 8) == want


@pytest.mark.parametrize("code", ["11102", "99213"], ids=["another code", "the same code at another charge"])
def test_the_name_as_sent_never_ties_another_service(w, code):
    sent(w, F.claim_id(8), "99213", who=AS_SENT)
    remit(w.s, trace=CHECK, paid_on="2026-04-01", payer="AETNA", claims=[
        {"pcn": F.claim_id(8), "last": AS_ANSWERED[0], "first": AS_ANSWERED[1], "lines": [(S, "99213", 150, 0, [("PR", "96", 90), ("CO", "45", 60)])]}])
    w.load([charge(F.link_no(8), cpt=code, amount=150 if code != "99213" else 220, patient=1, primary="AETNA"), late(D(2026, 7, 9))])
    assert tied(w, 8) == (None, None)


def test_what_ema_shows_follows_the_number_an_answer_is_given_in_the_same_run(w):
    """Medicare answered the claim under 0. The analysis gives the answer its number by the patient's name; EMA's claim is tied to the bill before any rule
    reads it, and the supplement's payment is seen in that very run."""
    sent(w, F.claim_id(8), "99213", who=AS_SENT, payer="MEDICARE KY")
    two_patients(w, named=AS_SENT, number="0")
    w.load(in_ema())
    assert tied(w, 8)[0] != F.bill_id(8)
    w.run(TODAY)
    assert tied(w, 8) == (F.bill_id(8), "payment") and open_shares(w) == [NINE]


def test_the_map_is_made_again_only_when_an_answer_was_given_its_number(w, monkeypatch):
    from remitwatch import ema_ledger
    sent(w, F.claim_id(8), "99213", who=AS_SENT, payer="MEDICARE KY")
    two_patients(w, named=AS_SENT, number="0")
    w.load(in_ema())
    made = []
    real = ema_ledger.refresh
    monkeypatch.setattr(ema_ledger, "refresh", lambda *a, **k: made.append(k.get("parts")) or real(*a, **k))
    w.run(TODAY)
    w.run("2026-07-11")
    assert made == ["B"]


def test_a_run_that_maps_emas_claims_anew_still_sees_an_item_vanish(w):
    """Mapping anew in the middle of a run deleted the copy of the worklist detection had taken before it, and the check that no open item disappears without
    a reason was skipped: an item could leave the list and nobody would have known."""
    two_patients(w)
    w.load(in_ema(second_paid=0))
    w.run(TODAY)
    item = w.items("signal = 'SECONDARY_NOT_BILLED' AND patient_control_number = ?", F.claim_id(8))[0]
    gone = "f" * 24                                                     # an open item of a line no rule lists any more
    cols = [r[1] for r in w.conn.execute("PRAGMA table_info(findings)")]
    w.conn.execute(f"INSERT INTO findings ({', '.join(cols)}) SELECT {', '.join({'finding_id': '?', 'line_key': '?', 'patient_control_number': '?'}.get(c, c) for c in cols)}"
                   " FROM findings WHERE finding_id = ?",
                   [{"finding_id": gone, "line_key": "no-such-line", "patient_control_number": F.claim_id(77)}[c]
                    for c in cols if c in ("finding_id", "line_key", "patient_control_number")] + [item["finding_id"]])
    w.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:map_dirty', '1')")
    w.conn.commit()
    w.run("2026-07-11")
    checks = json.loads(w.conn.execute("SELECT checks FROM selfcheck_runs ORDER BY rowid DESC LIMIT 1").fetchone()[0])
    assert w.conn.execute("SELECT 1 FROM meta WHERE key = 'ema:map_dirty'").fetchone() is None and checks["vanished"] == "fail"
    assert [f["finding_id"] for f in w.items("finding_id = ? AND work_state = 'work_now' AND COALESCE(stale, 0) = 0", gone)] == [gone]
