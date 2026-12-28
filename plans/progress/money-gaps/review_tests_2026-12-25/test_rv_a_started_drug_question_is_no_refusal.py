"""The owner starts on the drug's question (Started: they look for the invoice). From then on its page says "Unpaid: Medicare refused it". Medicare
refused nothing: it paid each $1.00 line in full, and the question is whether the practice bought the drug. Invented data only."""
import pytest

from remitwatch import actions, story
from tests.test_a_drug_at_a_token_charge_and_at_its_price import KINDS, TODAY, _no_step_fails_quietly, of, run, world  # noqa: F401


@pytest.mark.parametrize("kind", KINDS)
def test_a_question_the_owner_started_on_does_not_become_a_refusal(tmp_path, kind):
    s = world(tmp_path, kind)
    fid = of(run(s, today=TODAY))["finding_id"]
    actions.apply_status(s.conn, fid, "in_progress", actor="oda", at=TODAY + "T12:00:00")
    s.conn.commit()
    f = of(run(s, today=TODAY))
    got = story.explain(s.conn, fid, today=TODAY)
    says = (got.get("explain") or got)["verdict"]["sentence"]
    s.close()
    assert (f["status"], f["state_rule"]) == ("in_progress", "person_started")
    assert "refused it" not in says and "Unpaid" not in says, says
