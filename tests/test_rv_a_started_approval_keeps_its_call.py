"""Medicare took a payment back, approved the claim again on a remittance of $0.00 and never sent the money: the item says to call and ask on
which check it sent it. The biller calls, and writes down what Medicare said with the item's own button ("Log what happened", features.js
xpOutcome): every answer but "Paid" and "In process" makes the item Started, "In process" makes it Sent.

Started, the page says the opposite of what happened: Medicare "took the payment back on Jun 15, 2026 and left it refused (the denial)", which is
the day it approved it, and the step is to dispute the takeback or post it in EMA as one. Sent, the follow-up asks about "the appeal or claim marked
Sent", though none was sent, and says to send it again. The words hang on the state's rule, which a person's status replaces; every analysis
after it says the same. Invented data only."""
import pytest

from remitwatch import actions, story
from tests.test_medicare_gives_money_back import LATER, World, approved, paid_then_withheld, usual


def words(w: World, today: str) -> tuple[str, str, str]:
    got = story.explain(w.store.conn, w.takeback()["finding_id"], today=today)
    got = got.get("explain") or got
    return w.takeback()["state_rule"], got["verdict"]["sentence"], " ".join([got["next_step"]["action"], *got["next_step"]["steps"]])


def logged(tmp_path, kind: str, status: str, note: str) -> World:
    """The call is asked for on 20 July; the biller makes it that day and logs the answer; the next analysis is months later."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w)
    w.run("r1", today="2026-07-20")
    rule, says, step = words(w, "2026-07-20")
    assert rule == "approved_not_paid" and "approved it again on Jun 15, 2026" in says and "Ask on which date and check it sent the $120.00" in step
    actions.apply_status(w.store.conn, w.takeback()["finding_id"], status, note, actor="oda", at="2026-07-20T12:00:00")
    w.store.conn.commit()
    w.run("r2", today=LATER)
    return w


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_started_does_not_turn_the_call_for_the_money_into_a_dispute(tmp_path, kind):
    w = logged(tmp_path, kind, "in_progress", "Call or portal check: no claim on file: fix it and send it again. Reference 4471")
    rule, says, step = words(w, LATER)
    assert rule == "person_started"
    assert "dispute" not in step and "left it refused" not in says, (says, step)


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_the_follow_up_of_the_call_asks_for_the_money_not_for_an_appeal_nobody_sent(tmp_path, kind):
    w = logged(tmp_path, kind, "appealed", "Call or portal check: in process. Reference 4471")
    rule, _says, step = words(w, LATER)
    assert rule == "follow_up_due"
    assert "send it again now" not in step and "the appeal or claim marked Sent" not in step, step
