"""Medicare gave a claim's money back by a 72 on 2 July, 17 days after it approved the claim again. A month later the item closes as paid, rightly: the
only other claim with $120.00 withheld had no approval, and one can be the 72's for 30 days only (returned.APPROVAL_DAYS, docs/OPERATIONS.md:
"A claim with no approval on file yet can be the one for 30 days after the entry").

That other claim is approved on 25 August, 54 days after the 72. From then on it counts as one the 72 can be for, and the first claim's item, closed as
paid for three weeks, is back in Work now: "we have no payment for it: $120.00 is missing. Call and ask". The $120.00 it had recovered is gone from the
figures too. Nothing about the first claim is new. Invented data only."""
import pytest

from tests.test_medicare_gives_money_back import (C, C2, World, approved, every_page_agrees, others, own_number,  # noqa: F401
                                                  paid_then_withheld, recovered, usual)


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_an_item_closed_as_paid_stays_closed_when_another_claim_is_approved_long_after_the_entry(tmp_path, kind):
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w)
    paid_then_withheld(w, C2, at=10, on="20260620")
    w.run("r1", today="2026-06-30")
    w.remit([others(5)], "20260702", [("72", own_number(5), -120.0)], amount="240.00")
    w.run("r2", today="2026-08-05")
    f = w.takeback(C)
    assert (f["status"], f["work_state"], recovered(w)) == ("resolved", "done", 12000), f
    approved(w, C2, at=10, on="20260825")
    w.run("r3", today="2026-08-26")
    f = w.takeback(C)
    assert (f["status"], f["work_state"], recovered(w)) == ("resolved", "done", 12000), (f["status"], f["work_state"], f["state_basis"])
