"""
An insurer that refuses a visit, takes the refusal back and refuses it again has given one answer after another of the same money: the newest one is the
work, and the older ones are part of its item.

The insurer's last word can be the refusal of a copy ("exact duplicate"). That answer replaced the one before it, and a copy's refusal is never the
answer to work, so each of the two was sent to the other's item. An older refusal sent to the member that went was then left on the list, beside the
newest one and for the same money, or not, by the order of the items' ids.

A claim one insurer refused as a whole and the practice then sent to the next one, which refused it too, is one item as well: the newest refusal's.
"""
from __future__ import annotations

import json

import pytest

from remitwatch.detect import Detector
from tests.review3.r3helpers import clm, sv
from tests.test_a_second_plan_of_the_same_insurer import HUMANA, _world
from tests.test_expected_amounts import who

TODAY = "2026-06-20"
CHARGE = "210.00"


def _answer(pcn: str, ctl: str, why: str, *, back: bool = False) -> str:
    """The insurer's refusal of the visit, or (back) its reversal."""
    group, reason = why.split("*")
    sign = "-" if back else ""
    return clm(pcn, "22" if back else "19", f"{sign}{CHARGE}", "0", sv("99214", f"{sign}{CHARGE}", "0", 1, f"CAS*{group}*{reason}*{sign}{CHARGE}~", "20260310"),
               who=who(900), payer_ctl=ctl, dos="20260310")


@pytest.mark.parametrize("kind", ("file", "compact"))
@pytest.mark.parametrize("visit", range(900, 908))
def test_the_newest_refusal_is_the_one_item_whatever_the_order_of_the_ids(tmp_path, kind, visit):
    w, pcn = _world(tmp_path / "world", kind), f"CB0000{visit}C017"
    w.remit([_answer(pcn, "K0", "CO*45")], "20260409")
    w.remit([_answer(pcn, "K1", "CO*97")], "20260418")
    w.remit([_answer(pcn, "K1", "CO*97", back=True), _answer(pcn, "K2", "CO*29")], "20260503")
    w.remit([_answer(pcn, "K2", "CO*29", back=True), _answer(pcn, "K3", "OA*18")], "20260512")
    w.run("r1", TODAY)
    mine = w.rows("patient_control_number=? AND category IN ('denial', 'bundling')", pcn)
    assert [(f["signal"], f["payment_date"], f["work_state"]) for f in mine] == [("DENIED_TIMELY_FILING", "2026-05-03", "work_now")]


@pytest.mark.parametrize("kind", ("file", "compact"))
def test_the_next_insurers_refusal_takes_the_first_ones_item_over(tmp_path, kind, monkeypatch):
    """The first insurer refused the whole claim (another plan pays first). The next one refused its line for a paper it filed under the patient's name, which an
    earlier release did not read as a refusal: that release kept the first one's item. The rules that read it list the second refusal alone. The item
    it takes the place of is named on it: with nothing to say why it had left, the self-check put it back beside the other, for the same money."""
    w, first, second = _world(tmp_path / "world", kind), "CB0000900C017", "CB0000900C024"
    refused = lambda pcn, status, ctl, cas: clm(pcn, status, CHARGE, "0", sv("99214", CHARGE, "0", 1, cas, "20260310"), who=who(900), payer_ctl=ctl, dos="20260310")   # noqa: E731
    w.remit([refused(first, "4", "K0", f"CAS*CO*22*{CHARGE}~")], "20260401")
    w.remit([refused(second, "1", "K1", f"CAS*PR*A1*{CHARGE}~LQ*HE*N480~")], "20260525", *HUMANA)
    mine = lambda: w.rows("substr(patient_control_number, 1, 9)=? AND category IN ('denial', 'bundling')", first[:9])         # noqa: E731
    with monkeypatch.context() as m:
        m.setattr(Detector, "_asks_under_patient", lambda self, l, adj: None)
        w.run("r1", TODAY)
        old, = mine()
        assert (old["signal"], old["work_state"]) == ("CLAIM_DENIED_UNPAID", "work_now")
    w.run("r2", TODAY)
    new, = mine()
    assert (new["patient_control_number"], new["work_state"]) == (second, "work_now") and "self-check" not in (new["hint"] or "")
    assert old["finding_id"] in {x["finding_id"] for x in json.loads(new["evidence"]).get("folded") or []}


@pytest.mark.parametrize("kind", ("file", "compact"))
def test_a_claim_that_never_had_an_item_is_named_on_none(tmp_path, kind):
    w, first, second = _world(tmp_path / "world", kind), "CB0000900C017", "CB0000900C024"
    refused = lambda pcn, status, ctl, cas: clm(pcn, status, CHARGE, "0", sv("99214", CHARGE, "0", 1, cas, "20260310"), who=who(900), payer_ctl=ctl, dos="20260310")   # noqa: E731
    w.remit([refused(first, "4", "K0", f"CAS*CO*22*{CHARGE}~")], "20260401")
    w.remit([refused(second, "1", "K1", f"CAS*PR*A1*{CHARGE}~LQ*HE*N480~")], "20260525", *HUMANA)
    w.run("r1", TODAY)
    new, = w.rows("substr(patient_control_number, 1, 9)=? AND category IN ('denial', 'bundling')", first[:9])
    assert new["patient_control_number"] == second and not json.loads(new["evidence"]).get("folded")


def test_a_claim_other_claims_of_the_visit_settled_leaves_with_that_reason():
    det = Detector.__new__(Detector)
    det.findings, det.closed_lines, det.retired = {}, set(), {}
    det._claim_settled_elsewhere({"claim_key": "c1"}, {("99214", "2026-03-10"): ("processed to the patient", "CB0000900C024")}, [])
    assert list(det.retired.values()) == ["claim_settled_elsewhere"]
    det.retired.clear()
    det._claim_settled_elsewhere({"claim_key": "c1"}, {}, [])
    assert not det.retired, "every service of it paid: that payment closes it"
