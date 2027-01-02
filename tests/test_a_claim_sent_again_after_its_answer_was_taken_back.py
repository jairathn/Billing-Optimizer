"""
An insurer puts a visit on the patient's deductible and months later takes that answer back: another insurer comes first. The office bills that one, and
nobody answers. RemitWatch took the first answer for the claim's answer, reversal or not, so the open claim was on no list (the read of the past days,
2 Jan 2027: two visits of 2025 whose commercial plan took its answer back before Medicare got the claim; Medicare answered both in time).

An answer taken back with nothing in its place is no answer. Money taken back has an item of its own, so such a service is not listed twice.

Invented data only, on the server's store and the compact image.
"""
from __future__ import annotations

import json

import pytest

from tests.test_837_sends import HUMANA, _chased, _remits, _store, answer, clm837, send
from tests.test_features import claim, svc

KINDS = ["file", "compact"]
BILL = "CB0000T01C017"
VISIT = [("99214", "223.65", "20260504")]
DEDUCTIBLE = "CAS*CO*45*106.05~CAS*PR*1*117.60~"
TAKEN_OFF = "CAS*CO*45*-106.05~CAS*PR*1*-117.60~"


def visits(store, tmp_path, day: str, start: int) -> None:
    """Humana pays 99214 at $117.60 on other claims: its usual price, and its remittances reach that day."""
    _remits(store, tmp_path, [claim(i, svc("99214", "223.65", "117.60", "117.60", "CAS*CO*45*106.05~")) for i in range(start, start + 25)], day,
            payer="HUMANA", payer_id="61101")


def first_answer(**kw) -> str:
    return answer(BILL, paid="0.00", dos="20260504", cas=DEDUCTIBLE, **kw)


def taken_back() -> str:
    return answer(BILL, status="22", paid="0.00", charge="-223.65", dos="20260504", cas=TAKEN_OFF)


@pytest.fixture(params=KINDS)
def sent_on(request, tmp_path):
    """The visit went to Anthem, which put it on the deductible on Jun 1; what comes next is the test's."""
    s = _store(tmp_path, request.param)
    send(s, tmp_path, [clm837(BILL, VISIT)], "20260506")
    _remits(s, tmp_path, [first_answer()], "20260601")
    yield s, tmp_path
    s.close()


def test_a_claim_whose_only_answer_was_taken_back_is_chased(sent_on):
    s, tmp_path = sent_on
    _remits(s, tmp_path, [taken_back()], "20260803")
    send(s, tmp_path, [clm837(BILL, VISIT, payer=HUMANA)], "20260810")
    visits(s, tmp_path, "20261110", 600)
    found = _chased(s, "t1", "2026-11-12")
    assert set(found) == {BILL}, sorted(found)
    f = found[BILL]
    assert json.loads(f["evidence"])["codes"] == ["99214"] and f["payer_group"] == "Humana" and f["shortfall_cents"] == 11760, dict(f)
    assert f["work_state"] == "work_now", (f["work_state"], f["state_rule"], f["state_basis"])


def test_it_waits_for_its_answer_first(sent_on):
    s, tmp_path = sent_on
    _remits(s, tmp_path, [taken_back()], "20260803")
    send(s, tmp_path, [clm837(BILL, VISIT, payer=HUMANA)], "20260810")
    visits(s, tmp_path, "20260812", 600)
    assert not _chased(s, "t1", "2026-08-14")


@pytest.mark.parametrize("how", ["answered again on the same day", "answered again later", "never taken back", "answered by the other insurer"])
def test_an_answer_that_stands_is_the_claims_answer(sent_on, how):
    s, tmp_path = sent_on
    if how != "never taken back":
        _remits(s, tmp_path, [taken_back()] + ([first_answer()] if "same day" in how else []), "20260803")
    if how == "answered again later":
        _remits(s, tmp_path, [first_answer()], "20260820")
    send(s, tmp_path, [clm837(BILL, VISIT, payer=HUMANA if how.endswith("insurer") else ("Anthem BCBS", "ANTHM"))], "20260810")
    if how.endswith("insurer"):
        _remits(s, tmp_path, [answer(BILL, dos="20260504")], "20260901", payer="HUMANA", payer_id="61101")
    visits(s, tmp_path, "20261110", 600)
    _remits(s, tmp_path, [claim(i, svc("99214", "223.65", "117.60", "117.60", "CAS*CO*45*106.05~")) for i in range(700, 725)], "20261110")
    assert not _chased(s, "t1", "2026-11-12"), how


@pytest.mark.parametrize("kind", KINDS)
def test_money_taken_back_keeps_its_own_item(tmp_path, kind):
    """A payment taken back is a takeback item, which waits for the claim sent again: no second row for the service."""
    s = _store(tmp_path, kind)
    send(s, tmp_path, [clm837(BILL, VISIT)], "20260506")
    _remits(s, tmp_path, [answer(BILL, dos="20260504")], "20260601")
    _remits(s, tmp_path, [answer(BILL, status="22", paid="-117.60", charge="-223.65", dos="20260504", cas="CAS*CO*45*-106.05~")], "20260803")
    send(s, tmp_path, [clm837(BILL, VISIT, payer=HUMANA)], "20260810")
    visits(s, tmp_path, "20261110", 600)
    assert not _chased(s, "t1", "2026-11-12")
    rows = [dict(r) for r in s.query("SELECT signal, work_state FROM findings WHERE patient_control_number = ? AND COALESCE(stale,0)=0", (BILL,))]
    assert [(r["signal"], r["work_state"]) for r in rows] == [("TAKEBACK", "work_now")], rows
    s.close()
