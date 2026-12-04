"""Two needs of fx-people's review still open after it (invented data only), on both store kinds where a store is read."""
import pytest

from remitwatch import codes


def test_a_humana_plan_filed_as_medicaid_is_one_group_whatever_its_835_name():
    """F8 need (codes.payer_group_kind): Humana's Medicaid plan reaches the practice under two 835 names. With the claim
    filing indicator MC the plain company name is grouped "Humana Medicaid", but the name the payer rules read as Humana's
    Medicare Advantage brand ("HUMANA CARE PLAN") became "Humana Medicare Advantage Medicaid": one plan split into two
    payer groups (its piles, patterns and rates) and a step that named the member's plan with both words. The kind was
    right (medicaid); the name was not. A Medicare Advantage claim (16) and a Medicare one stay as they were."""
    assert codes.payer_group_kind("HUMANA", "MC") == ("Humana Medicaid", "medicaid")
    assert codes.payer_group_kind("HUMANA CARE PLAN", "MC") == ("Humana Medicaid", "medicaid")
    assert codes.payer_group_kind("HUMANA CARE PLAN", "16") == ("Humana Medicare Advantage", "medicare_advantage")
    assert codes.payer_group_kind("HUMANA", "16") == ("Humana Medicare Advantage", "medicare_advantage")


@pytest.mark.parametrize("kind", ["file", "compact"])
@pytest.mark.parametrize("first", ["co50", "pr"])
def test_a_second_payers_takeback_title_says_bill_the_patient_only_when_the_first_payer_left_it_on_the_patient(tmp_path, kind, first):
    """F1 need (detect._emit_taken_back, the TAKEBACK item's title): a second payer's payment taken back in full was titled
    "<code>: <payer> paid its share as second payer, then took it back on <day>: bill the patient, or dispute the takeback"
    for every claim status 2 or 3, while the item's state bills the patient only as far as the first payer's standing
    answer left the amount on the patient. Here the first payer denied 99214 CO-50 (nothing on the patient): the title
    says find out why, as the state does. Control: the first payer left $16.00 on the patient (PR-2): the title still says
    bill the patient. On the world copy of 11-24, 1 of the 11 second-payer takebacks ($63.64) was the first case."""
    from tests.review3.r3helpers import clm, sv, visit_paid
    from tests.test_features import clean_visits
    from tests.test_fx_ledger import GAP, KY, OTHER, World
    w = World(tmp_path, kind)
    try:
        pcn = "CB0000302C017"
        w.remit(clean_visits(1, 25, "99214", "223.65", "80.00"), "20260301", **KY)
        if first == "co50":
            primary = sv("99214", "223.65", "0.00", 1, "CAS*CO*50*223.65~")
            w.remit([clm(pcn, "1", "223.65", "0.00", primary, payer_ctl="MC1")], "20260415", **KY)
        else:
            primary = sv("99214", "223.65", "64.00", 1, "CAS*CO*45*143.65~CAS*PR*2*16.00~")
            w.remit([clm(pcn, "1", "223.65", "64.00", primary, payer_ctl="MC1")], "20260415", **KY)
        w.remit([clm(pcn, "2", "223.65", "16.00", sv("99214", "223.65", "16.00", 1, "CAS*OA*23*207.65~"), payer_ctl="GP1")],
                "20260425", **GAP)
        w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="GP9", paid="16.00")], "20260803",
                plb=f"PLB*1777777772*20261231*WO:5550001 {pcn}*16.00~", **GAP)
        w.run("r1", today="2026-09-20")
        (r,) = w.rows("signal='TAKEBACK' AND COALESCE(stale, 0) = 0")
        if first == "co50":
            assert "bill the patient" not in (r["state_basis"] or ""), r["state_basis"]
            assert "bill the patient" not in r["title"] and "find out why" in r["title"], r["title"]
        else:
            assert "bill the patient, or dispute the takeback" in r["title"], (r["title"], r["state_basis"])
    finally:
        w.store.close()
