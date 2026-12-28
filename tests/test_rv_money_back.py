"""Review of "Money Medicare gives back by an entry of its own" (returned.py, detect.py): cases where the new code closes an item whose
money did not come back, keeps one whose money did, or says something that did not happen. Each test fails on the code under review.

Every name, claim id, insurer's number, member number, trace and amount here is invented."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import archive  # noqa: E402
from tests.review3.r3helpers import WHO, clm, sv  # noqa: E402
from tests.test_archive import freeze_all  # noqa: E402
from tests.test_features import clean_visits  # noqa: E402
from tests.test_medicare_gives_money_back import (  # noqa: E402,F401
    C, C2, FULL, LATER, World, approved, every_page_agrees, kind, member, names, number, others, own_number, paid_then_withheld, panel,
    recovered, standing, told, usual, visit, withheld)

C3 = "CB0000600C017"


def item(w: World, claim: str, signal: str = "TAKEBACK") -> tuple:
    """(status, work state) of a claim's item, and what the claim's items count as recovered, all together (None: nothing)."""
    f = w.one(f"signal = '{signal}' AND patient_control_number = '{claim}'")
    return f["status"], f["work_state"], recovered(w, claim) or f["recovered_cents"]


def reversed_and_withheld(w: World, claim: str, n: int, rev: str = "20260502", on: str = "20260516") -> None:
    """A payment reversed with no new answer, its balance carried forward and withheld two weeks later. Never approved again."""
    w.remit([visit("1", FULL, n, claim)], "20260410")
    w.remit([visit("22", FULL, n, claim)], rev, [("FB", names(n, claim), -120.0)], amount="0.00")
    w.remit([others(n)], on, [("WO", withheld(n, claim), 120.0)], amount="0.00")


# ================================================================================ closed although the money did not come back
@pytest.mark.parametrize("settled_by", ["WO", "FB"])
def test_the_practices_own_refund_acknowledged_by_a_72_that_names_the_claim_brings_nothing(tmp_path, kind, settled_by):
    """Medicare reverses the payment and carries the balance forward. The practice pays it by a check of its own. On Jun 5 Medicare's
    remittance acknowledges that check (72, $120.00, below zero) and settles the balance with it (WO or FB, $120.00, above zero), both
    naming the claim. The two cancel on that check: no money came to the practice."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([visit("1", FULL, 1)], "20260410")
    w.remit([visit("22", FULL, 1)], "20260501", [("FB", names(1), -120.0)], amount="0.00")
    w.run("r1", today="2026-05-20")
    assert item(w, C) == ("open", "work_now", None)
    w.remit([others(3)], "20260605", [("72", names(1), -120.0), (settled_by, names(1), 120.0)], amount="120.00")
    w.run("r2", today="2026-06-20")
    f = w.takeback()
    assert (f["status"], f["recovered_cents"]) == ("open", None), f["auto_note"]


@pytest.mark.parametrize("today", ["2026-06-25", "2026-08-10"])
def test_the_72_of_a_claim_withheld_over_two_checks_closes_no_other_claim(tmp_path, kind, today):
    """C's $120.00 is withheld in two parts ($70.00 on one check, $50.00 on the next), the claim is approved again, and a 72 of $120.00
    sends it back. C2's payment of $120.00 was reversed, never answered again, and withheld in one piece: nothing came for it."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([visit("1", FULL, 1)], "20260410")
    w.remit([visit("22", FULL, 1), visit("1", "0.00", 2)], "20260501", [("FB", names(2), -120.0)], amount="0.00")
    w.remit([others(1)], "20260515", [("WO", withheld(2), 70.0)], amount="50.00")
    w.remit([others(2)], "20260518", [("WO", withheld(2), 50.0)], amount="70.00")
    approved(w)
    reversed_and_withheld(w, C2, 11)
    w.run("r1", today="2026-06-16")
    assert item(w, C2) == ("open", "work_now", None)
    w.remit([others(5)], "20260620", [("72", own_number(5), -120.0)], amount="240.00")
    w.run("r2", today=today)
    f = w.takeback(C2)
    assert (f["status"], f["recovered_cents"]) == ("open", None), f["auto_note"]


def test_a_refund_of_one_service_of_another_claim_closes_nothing(tmp_path, kind):
    """C was approved again and its $120.00 never came. The practice refunds one of the two services of another patient's claim, $120.00
    of $210.00. Medicare's remittance takes the claim back ($210.00), pays the other service again ($90.00) and acknowledges the refund
    with a 72 of $120.00: its amounts cancel, and no money moved but the other patient's visit."""
    other = "CB0000700C017"

    def two(status: str, visit_paid: float, n: int, s: int = 1) -> str:
        cas = f"CAS*CO*45*{s * 120:.2f}~" if visit_paid else "CAS*CO*97*240.00~"
        return clm(other, status, f"{s * 440:.2f}", f"{s * (visit_paid + 90):.2f}",
                   sv("99214", f"{s * 240:.2f}", f"{s * visit_paid:.2f}", s, cas, "20260402", allowed=FULL if s > 0 and visit_paid else None)
                   + sv("11102", f"{s * 200:.2f}", f"{s * 90:.2f}", s, f"CAS*CO*45*{s * 110:.2f}~", "20260402", allowed="90.00" if s > 0 else None),
                   who="ELM*DD****MI*W55500700", payer_ctl=number(n))
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w)
    w.remit([two("1", 120, 61)], "20260420", amount="210.00")
    w.run("r1", today="2026-07-18")
    assert item(w, C) == ("open", "work_now", None)
    w.remit([two("22", 120, 61, -1), two("1", 0, 62), others(5)], "20260720", [("72", own_number(5), -120.0)], amount="120.00")
    w.run("r2", today=LATER)
    f = w.takeback()
    assert (f["status"], f["recovered_cents"]) == ("open", None), f["auto_note"]


def _another_copy(w: World, edit) -> None:
    """The remittance written last, on file once more as the payer sent it again: the same check, day and trace, `edit` of its words."""
    body = (w.tmp / f"r{w.n:04d}.RMT").read_bytes()
    w.n += 1
    p = w.tmp / f"r{w.n:04d}.RMT"
    assert edit(body) != body
    p.write_bytes(edit(body).replace(b"*260904*0909*", b"*260905*0909*"))
    w.store.ingest_835_paths([str(p)])


def test_a_corrected_copy_of_a_remittance_does_not_use_its_72_twice(tmp_path, kind):
    """One 72 and two claims it can be for: neither closes. The payer sends the same remittance again (same check, day and trace) with
    another patient's claim number corrected, and both copies stand on file. It is still one 72 of $120.00, on one check."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w), paid_then_withheld(w, C2, at=10), approved(w, C2, at=10)
    w.remit([others(5)], "20260620", [("72", own_number(5), -120.0)], amount="240.00")
    w.run("r1", today="2026-06-25")
    assert [w.takeback(c)["status"] for c in (C, C2)] == ["open", "open"]
    _another_copy(w, lambda b: b.replace(number(905).encode(), number(906).encode()))
    w.run("r2", today="2026-06-26")
    got = [(w.takeback(c)["status"], w.takeback(c)["auto_note"]) for c in (C, C2)]
    assert [s for s, _note in got] == ["open", "open"], got


def test_the_72_of_a_claim_taken_back_again_is_not_another_claims(tmp_path, kind):
    """C was approved again and its 72 came: closed. C2, reversed only, had $120.00 withheld and nothing came. In August Medicare takes C
    back a second time and carries the balance forward. The June 72 was C's money: it is not C2's now."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w), reversed_and_withheld(w, C2, 11)
    w.run("r0", today="2026-06-16")
    w.remit([others(5)], "20260620", [("72", own_number(5), -120.0)], amount="240.00")
    w.run("r1", today="2026-08-01")
    assert (item(w, C), item(w, C2)) == (("resolved", "done", 12000), ("open", "work_now", None))
    w.remit([visit("22", FULL, 3), visit("1", "0.00", 4)], "20260805", [("FB", names(4), -120.0)], amount="0.00")
    w.run("r2", today="2026-08-06")
    f = w.takeback(C2)
    assert (f["status"], f["recovered_cents"]) == ("open", None), f["auto_note"]


def test_an_approval_that_brings_nothing_after_a_withholding_nobody_can_name_is_not_paid(tmp_path, kind):
    """Medicare refuses the claim and carries $120.00 forward, then withholds exactly $120.00 under a number no claim on file has and the
    patient's own number, then approves the claim again and holds the payment back (J1). No money came since. The item of a claim that is
    only reversed reads such a withholding as that balance (test_a_withholding_that_names_nothing_can_be_the_balance_carried_forward)."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([visit("1", FULL, 1)], "20260410")
    w.remit([visit("22", FULL, 1), visit("1", "0.00", 2)], "20260501", [("FB", names(2), -120.0)], amount="0.00")
    w.remit([others(1)], "20260515", [("WO", withheld(77, member()), 120.0)], amount="0.00")
    approved(w)
    w.run("r1", today=LATER)
    closed = [(r["signal"], r["auto_note"]) for r in w.rows(f"patient_control_number = '{C}'") if r["work_state"] == "done"]
    assert not closed, closed


# ================================================================================ the money came back, and it is still listed
@pytest.mark.parametrize("beside", ["a correction", "an approval", "a balance taken from the claim's own new payment"])
def test_a_72_is_money_though_its_check_also_answers_another_claim_of_the_same_amount(tmp_path, kind, beside):
    """The check that brings C's $120.00 also answers C2 again, a visit paid at the same fee: reversed and paid at the new fee; or approved
    with its new payment held back (J1); or paid again, the balance carried forward taken out of that payment. Each of them nets to
    nothing for C2 (or adds $1.50), so the 72 added $120.00 to the check."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w)
    entries, amount = [("72", own_number(5), -120.0)], "240.00"
    if beside == "a correction":
        w.remit([visit("1", FULL, 21, C2)], "20260411")
        answers, amount = [visit("22", FULL, 21, C2), visit("1", "121.50", 22, C2)], "241.50"
    elif beside == "an approval":
        paid_then_withheld(w, C2, at=20)
        w.remit([others(6)], "20260601", [("WO", withheld(22, C2), -120.0)], amount="240.00")        # (C2's own money is back already)
        answers = [visit("22", "0.00", 22, C2), visit("1", FULL, 23, C2)]
        entries.append(("J1", names(22, C2), 120.0))
    else:
        w.remit([visit("1", FULL, 21, C2)], "20260411")
        w.remit([visit("22", FULL, 21, C2), visit("1", "0.00", 22, C2)], "20260610", [("FB", names(22, C2), -120.0)], amount="0.00")
        answers = [visit("22", "0.00", 22, C2), visit("1", FULL, 23, C2)]
        entries.append(("FB", names(22, C2), 120.0))
    w.run("r1", today="2026-06-18")
    w.remit(answers + [others(5)], "20260620", entries, amount=amount)
    det = w.run("r2", today="2026-08-25")
    f = w.takeback()
    assert (f["status"], standing(det)) == ("resolved", 12000), f["state_basis"]


@pytest.mark.parametrize("later", ["another claim is approved", "another 72 of the same amount comes"])
def test_an_item_its_72_closed_is_not_opened_again_by_what_happens_to_other_claims(tmp_path, kind, later):
    """C, approved again, was closed by the June 72: 30 days after the entry no claim not yet approved can be the one any more. In August
    or September something happens to other patients' claims of the same amount. C's money did not leave."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), paid_then_withheld(w, C2, at=10), paid_then_withheld(w, C3, at=20), approved(w)
    w.run("r0", today="2026-06-16")
    w.remit([others(5)], "20260620", [("72", own_number(5), -120.0)], amount="240.00")
    w.run("r1", today="2026-08-10")
    assert item(w, C) == ("resolved", "done", 12000)
    if later == "another claim is approved":
        approved(w, C2, at=10, on="20260901")
    else:
        w.remit([others(6)], "20260901", [("72", own_number(6), -120.0)], amount="240.00")
    w.run("r2", today="2026-09-05")
    f = w.takeback()
    assert f["status"] == "resolved", f["state_basis"]


def test_a_claim_paid_again_on_a_check_is_not_one_a_later_72_can_be_for(tmp_path, kind):
    """C2's money was withheld, and then Medicare paid the claim again on an ordinary check: nothing is missing for it. C3's payment was
    reversed and withheld, and a 72 of that amount comes: it can only be C3's."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w, C2, at=10)
    w.remit([visit("22", "0.00", 12, C2), visit("1", FULL, 13, C2)], "20260610", amount="120.00")
    reversed_and_withheld(w, C3, 21)
    w.run("r0", today="2026-06-16")
    w.remit([others(5)], "20260620", [("72", own_number(5), -120.0)], amount="240.00")
    w.run("r1", today="2026-08-25")
    f = w.takeback(C3)
    assert f["status"] == "resolved", f["state_basis"]


def test_the_allowance_beside_a_72_that_came_before_the_approval_is_the_rest(tmp_path, kind):
    """The 72 of what was withheld and the C5 of $1.50 come on one check, ten days before the remittance that approves the claim at $121.50.
    Both are this claim's money, and nothing is missing."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w)
    w.remit([others(5)], "20260605", [("72", own_number(5), -120.0), ("C5", own_number(6), -1.5)], amount="241.50")
    approved(w, paid="121.50")
    det = w.run("r1", today=LATER)
    listed = [(r["signal"], r["shortfall_cents"], r["state_basis"]) for r in w.rows(f"patient_control_number = '{C}'") if r["work_state"] == "work_now"]
    assert not listed and standing(det) == 12150, listed


def test_a_refusal_whose_money_came_back_is_not_asked_for_again(tmp_path, kind):
    """The 72 that sends the withheld $120.00 back is on file before the remittance that approves the claim. The analysis gives the 72 to
    this claim, so the practice has its $120.00: the refusal is no longer $120.00 to appeal."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w)
    w.remit([others(5)], "20260605", [("72", own_number(5), -120.0)], amount="240.00")
    det = w.run("r1", today="2026-07-20")
    assert [r[1:3] for r in det.returned_rows] == [(C, 12000)]
    f = w.one(f"patient_control_number = '{C}'")
    assert f["work_state"] != "work_now", (f["title"], f["state_basis"])


# ================================================================================ words that say what did not happen
def test_a_balance_withheld_in_two_parts_under_a_number_not_on_file_is_not_never_taken(tmp_path, kind):
    """$120.00 is carried forward, and the next two checks withhold $70.00 and $50.00 under one number no claim on file has. Withheld in one
    piece, the item does not say that no check took it."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([visit("1", FULL, 1)], "20260410")
    w.remit([visit("22", FULL, 1)], "20260501", [("FB", names(1), -120.0)], amount="0.00")
    w.remit([others(3)], "20260515", [("WO", withheld(77, member()), 70.0)], amount="50.00")
    w.remit([others(4)], "20260518", [("WO", withheld(77, member()), 50.0)], amount="70.00")
    w.run("r1", today=LATER)
    f = w.takeback()
    assert f["state_rule"] != "carried_never_taken", f["state_basis"]


def test_the_first_return_is_not_named_for_money_withheld_a_second_time(tmp_path, kind):
    """C's $120.00 came back in June. In September Medicare took it again, in October it approved the claim again and sent nothing: the
    whole $120.00 is missing, and no part of that came in June."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w)
    w.remit([others(5)], "20260620", [("72", own_number(5), -120.0)], amount="240.00")
    w.run("r1", today="2026-06-25")
    w.remit([visit("22", FULL, 3), visit("1", "0.00", 4)], "20260901", [("FB", names(4), -120.0)], amount="0.00")
    w.remit([others(6)], "20260915", [("WO", withheld(4), 120.0)], amount="0.00")
    w.remit([visit("22", "0.00", 4), visit("1", FULL, 5)], "20261010", [("J1", names(4), 120.0)], amount="0.00")
    w.run("r2", today="2026-12-10")
    f = w.takeback()
    assert f["shortfall_cents"] == 12000 and "came back" not in f["state_basis"], f["state_basis"]


# ================================================================================ the second reading of the same errors
def second_round(w: World, paid: str, entries: list, amount: str) -> None:
    """C, paid again in June, is refused a second time, $120.00 withheld, approved again at `paid`, and the money comes by `entries`."""
    w.remit([visit("22", FULL, 3), visit("1", "0.00", 4)], "20260901", [("FB", names(4), -120.0)], amount="0.00")
    w.remit([others(6)], "20260915", [("WO", withheld(4), 120.0)], amount="0.00")
    w.remit([visit("22", "0.00", 4), visit("1", paid, 5)], "20261010", [("J1", names(4), float(paid))], amount="0.00")
    w.remit([others(7)], "20261015", entries, amount=amount)


def test_a_second_round_paid_a_little_more_lets_go_of_the_first_72(tmp_path, kind):
    """C was taken back twice and paid again twice: $120.00 by the June 72, $121.50 by a WO naming it in October. C2, reversed only, had
    $120.00 withheld and nothing came. C is owed nothing, and C2 still is."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w), reversed_and_withheld(w, C2, 11)
    w.run("r0", today="2026-06-16")
    w.remit([others(5)], "20260620", [("72", own_number(5), -120.0)], amount="240.00")
    w.run("r1", today="2026-08-01")
    assert (item(w, C), item(w, C2)) == (("resolved", "done", 12000), ("open", "work_now", None))
    second_round(w, "121.50", [("WO", withheld(5), -121.5)], "241.50")
    w.run("r2", today="2026-11-20")
    f = w.takeback(C2)
    assert (f["status"], f["recovered_cents"]) == ("open", None), f["auto_note"]


def test_a_claim_paid_again_twice_is_not_asked_for_once_more(tmp_path, kind):
    """The same two rounds, with no other claim on file: both came back in full, so nothing is missing."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w)
    w.remit([others(5)], "20260620", [("72", own_number(5), -120.0)], amount="240.00")
    w.run("r1", today="2026-08-01")
    second_round(w, "121.50", [("WO", withheld(5), -121.5)], "241.50")
    w.run("r2", today="2026-11-20")
    listed = [(r["signal"], r["shortfall_cents"], r["state_basis"]) for r in w.rows(f"patient_control_number = '{C}'") if r["work_state"] == "work_now"]
    assert not listed, listed


@pytest.mark.parametrize("offset_by", ["the visits taken back", "an entry for each visit"])
def test_one_refund_for_two_other_claims_closes_nothing(tmp_path, kind, offset_by):
    """C was approved again and its $120.00 never came. The practice refunds two other patients' visits, $70.00 and $50.00, with one check.
    Medicare's remittance acknowledges the refund with one 72 of $120.00 and offsets it: it takes both visits back there, or (taken back
    on an earlier remittance, the balances carried forward) by a WO above zero for each. No money moved."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w)
    two = [("CB0000700C017", "70.00", "140.00", "99213", 61), ("CB0000800C017", "50.00", "100.00", "99212", 62)]
    w.remit([visit("1", paid, n, claim, charge, code) for claim, paid, charge, code, n in two], "20260420", amount="120.00")
    taken = [visit("22", paid, n, claim, charge, code) for claim, paid, charge, code, n in two]
    entries = [("72", own_number(5), -120.0)]
    if offset_by == "an entry for each visit":
        w.remit(taken, "20260701", [("FB", names(n, claim), -float(paid)) for claim, paid, _charge, _code, n in two], amount="0.00")
        entries, taken = entries + [("WO", withheld(n, claim), float(paid)) for claim, paid, _charge, _code, n in two], []
    w.run("r1", today="2026-07-18")
    assert item(w, C) == ("open", "work_now", None)
    w.remit(taken + [others(5)], "20260720", entries, amount="120.00")
    w.run("r2", today=LATER)
    f = w.takeback()
    assert (f["status"], f["recovered_cents"]) == ("open", None), f["auto_note"]


@pytest.mark.parametrize("left, amount, asked", [(-45.0, "45.00", 12000), (-120.0, "120.00", 12000)])
def test_what_a_payer_could_not_take_yet_is_not_money_it_gave_back(tmp_path, kind, left, amount, asked):
    """Humana reverses the payment and says by a WO below zero that it takes the money later. On the next check it writes the whole balance
    (WO, $120.00) and, beside it, what that check could not cover (WO below zero): the rest is still to be taken, and none of it came back."""
    humana = {"payer": "HUMANA", "payer_id": "61101"}
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "240.00", FULL), "20260301", **humana)
    w.remit([visit("1", FULL, 1)], "20260410", **humana)
    w.remit([visit("22", FULL, 1)], "20260501", [("WO", names(1), -120.0)], amount="0.00", **humana)
    w.run("r1", today="2026-05-10")
    w.remit([others(3)], "20260515", [("WO", names(1), 120.0), ("WO", names(1), left)], amount=amount, **humana)
    w.run("r2", today="2026-06-20")
    f = w.takeback()
    assert (f["status"], f["shortfall_cents"], f["recovered_cents"]) == ("open", asked, None), (f["title"], f["auto_note"])


def visit_and_biopsy(status: str, n: int, visit_paid: float) -> str:
    """One claim of two services: the visit, and a biopsy paid $90.00 in every answer."""
    s = -1 if status == "22" else 1
    cas = f"CAS*CO*45*{s * (240 - visit_paid):.2f}~" if visit_paid else f"CAS*CO*97*{s * 240:.2f}~"
    return clm(C, status, f"{s * 440:.2f}", f"{s * (visit_paid + 90):.2f}",
               sv("99214", f"{s * 240:.2f}", f"{s * visit_paid:.2f}", s, cas, "20260401", allowed=FULL if s > 0 and visit_paid else None)
               + sv("11102", f"{s * 200:.2f}", f"{s * 90:.2f}", s, f"CAS*CO*45*{s * 110:.2f}~", "20260401", allowed="90.00" if s > 0 else None),
               who=WHO, payer_ctl=number(n))


def test_a_visit_refused_beside_a_paid_biopsy_says_where_its_money_came(tmp_path, kind):
    """The visit of a claim with a biopsy is refused, its $120.00 withheld, approved again on a remittance of $0 (J1), and sent by a 72 on
    another check. The item closes; its proof is the check that brought the money, not the one of $0.00."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([visit_and_biopsy("1", 1, 120)], "20260410", amount="210.00")
    w.remit([visit_and_biopsy("22", 1, 120), visit_and_biopsy("1", 2, 0)], "20260501", [("FB", names(2), -120.0)], amount="0.00")
    w.remit([others(1)], "20260515", [("WO", withheld(2), 120.0)], amount="0.00")
    w.run("r1", today="2026-05-20")
    w.remit([visit_and_biopsy("22", 2, 0), visit_and_biopsy("1", 3, 120)], "20260615", [("J1", names(2), 120.0)], amount="0.00")
    w.remit([others(2)], "20260620", [("72", own_number(5), -120.0)], amount="240.00")
    w.run("r2", today="2026-08-20")
    f = w.one(f"patient_control_number = '{C}'")
    assert f["status"] == "resolved" and "2026-06-20" in (f["auto_note"] or ""), f["auto_note"]


def test_a_refusal_whose_second_takeback_came_back_is_not_asked_for(tmp_path, kind):
    """C was refused, withheld, approved and paid by a WO in June. In August Medicare reverses that payment, withholds it, and gives it back
    in September: the takeback item closes, and the practice has its $120.00. The old refusal is not $120.00 to chase."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w)
    w.remit([others(5)], "20260620", [("WO", withheld(3), -120.0)], amount="240.00")
    w.run("r1", today="2026-07-01")
    w.remit([visit("22", FULL, 3)], "20260827", [("FB", names(3), -120.0)], amount="0.00")
    w.remit([others(6)], "20260912", [("WO", withheld(3), 120.0)], amount="0.00")
    w.run("r2", today="2026-09-15")
    w.remit([others(7)], "20260919", [("WO", withheld(3), -120.0)], amount="240.00")
    w.run("r3", today="2026-10-20")
    assert item(w, C) == ("resolved", "done", 12000)
    listed = [(r["signal"], r["shortfall_cents"], r["state_basis"]) for r in w.rows(f"patient_control_number = '{C}'") if r["work_state"] == "work_now"]
    assert not listed, listed


def test_a_reversal_whose_recovery_is_put_off_is_not_told_as_money_given_back(tmp_path, kind):
    """Humana's remittance reverses the payment and puts the recovery off by a WO below zero naming the claim (the 835 guide's own way): its
    check is $0.00 and no money moved. The story does not say that the payer gave $120.00 back that day."""
    humana = {"payer": "HUMANA", "payer_id": "61101"}
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "240.00", FULL), "20260301", **humana)
    w.remit([visit("1", FULL, 1)], "20260410", **humana)
    w.remit([visit("22", FULL, 1)], "20260501", [("WO", names(1), -120.0)], amount="0.00", **humana)
    w.run("r1", today="2026-05-20")
    entries = [r["text"] for r in told(w, "2026-05-20")["story"]["rows"] if "provider-level adjustment" in r["text"]]
    assert len(entries) == 1 and "gave back" not in entries[0], entries


def test_a_member_number_of_thirteen_digits_is_not_kept(tmp_path, kind):
    """Alabama's and Louisiana's Medicaid give thirteen-digit member numbers. A withholding whose reference is the member's number and
    nothing else is listed on its own: the item must not hold that number."""
    medicaid, who = {"payer": "ALABAMA MEDICAID", "payer_id": "752548221"}, "".join(["5300", "0412", "34567"])
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "240.00", FULL), "20260301", **medicaid)
    w.remit([others(1)], "20260515", [("WO", who, 700.0)], amount="0.00", **medicaid)
    w.run("r1", today="2026-05-20")
    f = w.one("signal = 'TAKEBACK'")
    assert who not in (f["evidence"] or ""), "the item holds the member's number"


def test_an_archived_claims_page_keeps_the_entries_that_took_and_gave_its_money(tmp_path, monkeypatch):
    """The claim's page lists the balance carried forward, the withholding, the payment held back and the 72 that sent the money. Once the
    claim is in the archive its page lists the same."""
    w = World(tmp_path, "file")
    usual(w), paid_then_withheld(w, who=member()), approved(w)
    w.remit([others(5)], "20260620", [("72", own_number(5), -120.0)], amount="240.00")
    w.run("r1", today="2026-07-01"), w.run("r2", today="2030-01-20")
    entries = lambda: [(p["reason_code"], p["amount_cents"], p["payment_date"]) for p in panel(w, "file", monkeypatch)["taken_back"]]      # noqa: E731
    before = entries()
    freeze_all(w.store, years=("2025", "2026", "2027"))
    res = archive.run(w.store.conn, sink=archive.DirSink(archive.archive_dir(str(w.tmp / "s.sqlite"))), today="2030-01-20", run_id="a1", mode="file")
    assert res["bills"] and not res["errors"] and not w.store.conn.execute("SELECT 1 FROM claims WHERE patient_control_number = ?", (C,)).fetchone()
    assert [e[0] for e in before] == ["FB", "WO", "J1", "72"] and entries() == before, entries()


@pytest.mark.parametrize("why", ["the remittance that withheld it never arrived", "its first answer paid nothing"])
def test_a_refusal_paid_by_an_entry_that_names_it_does_not_say_that_nothing_was_missing(tmp_path, kind, why):
    """The refused claim is approved on a remittance of $0 (J1), and five days later a WO below zero that names it adds its $120.00 to a
    check. The money came on that day, and it is $120.00 recovered: the insurer would not send money it had never held."""
    w = World(tmp_path, kind)
    usual(w)
    if why == "its first answer paid nothing":
        w.remit([visit("1", "0.00", 2)], "20260501", amount="0.00")
    else:
        w.remit([visit("1", FULL, 1)], "20260410")
        w.remit([visit("22", FULL, 1), visit("1", "0.00", 2)], "20260501", [("FB", names(2), -120.0)], amount="0.00")
    w.run("r1", today="2026-05-20")
    approved(w)
    w.remit([others(5)], "20260620", [("WO", withheld(3), -120.0)], amount="240.00")
    w.run("r2", today=LATER)
    f = w.one(f"patient_control_number = '{C}'")
    assert (f["status"], f["recovered_cents"], "none was missing" in (f["auto_note"] or "")) == ("resolved", 12000, False), f["auto_note"]


def test_an_approval_held_back_for_a_claim_never_paid_is_a_call_and_is_not_lost(tmp_path, kind):
    """The claim was refused at $0, then approved on a remittance of $0 whose new payment is held back (J1), and nothing came. Nothing was
    taken back and nothing is left to dispute: it is a payment to ask for, with no last day."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([visit("1", "0.00", 2)], "20260501", amount="0.00")
    w.run("r1", today="2026-05-20")
    approved(w)
    w.run("r2", today=LATER)
    f = w.one(f"patient_control_number = '{C}' AND status = 'open'")
    assert f["work_state"] == "work_now", (f["title"], f["state_basis"])


@pytest.mark.parametrize("settled_by", ["WO", "FB"])
def test_a_refund_the_practice_sent_is_not_the_money_of_a_later_approval(tmp_path, kind, settled_by):
    """The claim is refused and its $120.00 carried forward. The practice pays it by a check of its own, which Medicare acknowledges on
    Jun 5 (72, below zero) and sets against the balance (WO or FB, above zero), both naming the claim. On Jul 15 Medicare approves the
    claim again on a remittance of $0 (J1) and sends nothing: it owes $120.00, and the day the refund arrived is not the day it paid."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([visit("1", FULL, 1)], "20260410")
    w.remit([visit("22", FULL, 1), visit("1", "0.00", 2)], "20260501", [("FB", names(2), -120.0)], amount="0.00")
    w.run("r1", today="2026-05-20")
    w.remit([others(3)], "20260605", [("72", names(2), -120.0), (settled_by, names(2), 120.0)], amount="120.00")
    approved(w, on="20260715")
    w.run("r2", today=LATER)
    closed = [(r["signal"], r["auto_note"]) for r in w.rows(f"patient_control_number = '{C}'") if r["work_state"] == "done"]
    assert not closed, closed


def test_a_72_on_the_approvals_own_remittance_is_the_claims_money(tmp_path, kind):
    """Medicare approves the claim again and sends the money the same day, on one remittance: the new payment, the J1 that holds it back and
    the 72 that releases it. The check is $120.00, all of it this claim's."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w)
    w.run("r1", today="2026-05-20")
    w.remit([visit("22", "0.00", 2), visit("1", FULL, 3)], "20260615", [("J1", names(2), 120.0), ("72", own_number(5), -120.0)], amount="120.00")
    det = w.run("r2", today=LATER)
    listed = [(r["signal"], r["shortfall_cents"], r["state_basis"]) for r in w.rows(f"patient_control_number = '{C}'") if r["work_state"] == "work_now"]
    assert not listed and standing(det) == 12000, listed


@pytest.mark.parametrize("until", ["before the approval", "approved", "the rest taken"])
def test_a_72_of_all_that_was_withheld_is_the_claims_though_the_approval_grants_less(tmp_path, kind, until):
    """The remittances of spring 2026: $120.00 withheld, all of it sent back by a 72, then the claim approved at $80.00 with that payment held
    back beside itself (the money is here already), and the $40.00 too much withheld under the newest number. Nothing is missing on any day."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w)
    w.remit([others(5)], "20260601", [("72", own_number(5), -120.0)], amount="240.00")
    if until != "before the approval":
        approved(w, paid="80.00")
    if until == "the rest taken":
        w.remit([others(6)], "20260710", [("WO", withheld(3), 40.0)], amount="80.00")
    det = w.run("r1", today={"before the approval": "2026-06-10", "approved": "2026-06-20", "the rest taken": "2026-07-20"}[until])
    rows = w.rows(f"patient_control_number = '{C}'")
    open_ = [(r["signal"], r["shortfall_cents"], r["state_basis"]) for r in rows if r["work_state"] != "done"]
    # (the visit is usually paid $120.00: that the new answer pays less is a question of its own)
    assert [x[:2] for x in open_] == ([] if until == "before the approval" else [("UNDERPAID_VS_OWN_RATE", 4000)]), open_
    if until != "before the approval":
        closed, = (r for r in rows if r["work_state"] == "done")
        assert closed["recovered_cents"] == 8000 and "it came on 2026-06-01" in closed["auto_note"], closed["auto_note"]
    assert standing(det) == (0 if until == "before the approval" else 8000), standing(det)
    assert w.store.conn.execute("SELECT claim_id, returned_cents, settled FROM ledger_returned").fetchall()[0][:] == (C, 12000, 1)


@pytest.mark.parametrize("other", [False, True])
def test_a_claim_sent_again_and_paid_can_still_get_what_was_withheld_back(tmp_path, kind, other):
    """The practice sent the claim again and Medicare paid that claim $120.00 on a check; the next day it gave back what it had withheld of the first one
    (a remittance of May 2026 holds both). The 72 is that claim's where no other fits. Where another one does, it can be for either:
    the other's item stays open and says so. (An answer that takes the refusal's place is another matter: the payment is that money.)"""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w, C2, at=10)
    if other:
        reversed_and_withheld(w, C3, 21)
    w.remit([visit("1", FULL, 13, C2)], "20260618", amount="120.00")
    w.remit([others(5)], "20260620", [("72", own_number(5), -120.0)], amount="240.00")
    det = w.run("r1", today="2026-08-25")
    settled = [tuple(r) for r in w.store.conn.execute("SELECT claim_id, returned_cents FROM ledger_returned WHERE settled = 1")]
    assert standing(det, C2) == 12000 and settled == ([] if other else [(C2, 12000)]), (standing(det, C2), settled)
    if other:
        f = w.takeback(C3)
        assert (f["status"], f["work_state"]) == ("open", "work_now") and "named no claim" in f["state_basis"], f["state_basis"]
