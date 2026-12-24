"""
A refusal that answers the practice's own cancellation of a claim is no work.

The read of the billers' list, 24 Dec 2026: a visit was paid, the practice sent a cancellation of that claim (a void,
frequency 8) two months later, and the payer answered it twice with a refusal of the claim number (CO-129) and took its
payment back. The refusal stood on Work now, asking who had paid it. Detection closed a refusal only when the practice
cancelled the claim after it; here the refusal is the answer to the cancellation. When the newest send of a claim is the
practice's own cancellation, with nothing sent since, its refusal is done, whichever came first; EMA still showing the
payment the payer took back is said, because that takeback has to be posted.

Every name, member number, claim id, payer claim number, trace, payer id and amount here is invented.
"""
from __future__ import annotations

import json

import pytest

from tests.review3.r3helpers import clm, sv, visit_denied_line, visit_paid, visit_reversed
from tests.test_837_sends import clm837, send
from tests.test_features import clean_visits
from tests.test_rv_b import BILL, World, kind  # noqa: F401  (kind: the file store and the compact image)

PCN = f"{BILL}C017"
VISIT = [("99214", "223.65", "20260401")]


def _refused_number(pcn=PCN, code="99214", charge="223.65") -> str:
    """The payer's answer to a void: the whole claim refused under its own number (claim status 4, CO-129)."""
    return clm(pcn, "4", charge, "0.00", sv(code, charge, "0.00", 1, f"CAS*CO*129*{charge}~", "20260401"), payer_ctl="PC300A")


def _world(tmp_path, kind, sends, *, paid=True) -> World:
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    for day, freq, pcn in sends:
        send(w.store, tmp_path, [clm837(pcn, VISIT, freq=freq)], day)
    if paid:
        w.remit([visit_paid(PCN, payer_ctl="PC300A")], "20260410")
    w.remit([_refused_number()], "20260620")
    w.remit([*([visit_reversed(PCN, payer_ctl="PC300A")] if paid else []), _refused_number()], "20260810")
    return w


def _refusals(w: World) -> list[dict]:
    return w.rows(f"patient_control_number = '{PCN}' AND category IN ('denial', 'bundling') AND COALESCE(stale, 0) = 0")


def test_the_answer_to_the_practices_own_cancellation_is_done(tmp_path, kind):
    w = _world(tmp_path, kind, [("20260402", "1", PCN), ("20260605", "8", PCN)])
    w.run("r1", today="2026-09-20")
    rows = _refusals(w)
    assert rows, "the refusal is an item, closed with its proof"
    for r in rows:
        assert (r["work_state"], r["state_rule"]) == ("done", "archive_voided"), (r["signal"], r["work_state"], r["state_rule"], r["state_basis"])
        proof = (json.loads(r["evidence"]).get("archive_rule") or {}).get("proof") or []
        assert [p["date"] for p in proof] == ["2026-06-05"] and proof[0]["source"] == "837", proof
        # the cancellation came before this refusal: the words never say the practice cancelled after it
        assert "after the payer's denial" not in r["state_basis"] and "answers that" in r["state_basis"], r["state_basis"]
    assert not w.rows(f"patient_control_number = '{PCN}' AND work_state = 'work_now' AND COALESCE(stale, 0) = 0")
    w.store.close()


def test_a_refusal_the_practice_cancelled_after_keeps_its_words(tmp_path, kind):
    """The rule as it was: refused first, cancelled later."""
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    send(w.store, tmp_path, [clm837(PCN, VISIT)], "20260402")
    w.remit([visit_denied_line(PCN, carc="16", payer_ctl="PC300A")], "20260415")
    send(w.store, tmp_path, [clm837(PCN, VISIT, freq="8")], "20260420")
    w.run("r1", today="2026-09-20")
    rows = _refusals(w)
    assert rows and all((r["work_state"], r["state_rule"]) == ("done", "archive_voided") for r in rows)
    assert all("after the payer's denial" in r["state_basis"] for r in rows), [r["state_basis"] for r in rows]
    w.store.close()


@pytest.mark.parametrize("again", [("20260606", "1", PCN), ("20260610", "1", f"{BILL}C024"), ("20260605", "1", PCN)],
                         ids=["same_claim_sent_again", "under_a_new_claim_id", "the_same_day"])
def test_a_claim_sent_again_after_the_cancellation_is_not_cancelled(tmp_path, kind, again):
    w = _world(tmp_path, kind, [("20260402", "1", PCN), ("20260605", "8", PCN), again])
    w.run("r1", today="2026-09-20")
    assert all(r["state_rule"] != "archive_voided" for r in _refusals(w)), [(r["state_rule"], r["state_basis"]) for r in _refusals(w)]
    w.store.close()


def test_a_cancellation_sent_before_the_claim_went_out_again_is_not_the_last_word(tmp_path, kind):
    """Cancelled in June, billed again in July, refused in August: the refusal answers the new send."""
    w = _world(tmp_path, kind, [("20260402", "1", PCN), ("20260605", "8", PCN), ("20260710", "1", PCN)], paid=False)
    w.run("r1", today="2026-09-20")
    rows = _refusals(w)
    assert rows and all(r["state_rule"] != "archive_voided" for r in rows), [(r["state_rule"], r["state_basis"]) for r in rows]
    w.store.close()


def test_a_cancellation_of_another_payers_claim_withdraws_nothing_here(tmp_path, kind):
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    send(w.store, tmp_path, [clm837(f"{BILL}C024", VISIT, payer=("KY MEDICARE", "MCRKY"), freq="8")], "20260405")
    send(w.store, tmp_path, [clm837(PCN, VISIT)], "20260402")
    w.remit([visit_denied_line(PCN, carc="16", payer_ctl="PC300A")], "20260415")
    w.run("r1", today="2026-09-20")
    rows = _refusals(w)
    assert rows and all(r["state_rule"] != "archive_voided" for r in rows), [(r["state_rule"], r["state_basis"]) for r in rows]
    w.store.close()
