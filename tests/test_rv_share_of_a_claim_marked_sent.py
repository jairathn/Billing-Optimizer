"""Anthem refused a visit (CO-96); the step says to send the claim to the right payer. The biller sent it to Medicare and marked the item Sent on
March 10. Medicare answered on April 2: $58.20 allowed, all of it on the patient's deductible. An item nobody touched says so ("Bill the patient
$58.20"). The item marked Sent says "Follow up with Anthem / BCBS on the appeal or claim marked Sent: no answer by Apr 24, 2026": the answer is on
file, nothing went to Anthem, and nobody is told to bill the patient. Rule 3. Invented data, on both kinds of store."""
from __future__ import annotations

import pytest

from remitwatch import actions
from tests.test_bill_the_share_another_payer_left import NO, YES, read, two_answers
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import ledger  # noqa: F401


@pytest.mark.parametrize("status, note", [(None, ""), ("appealed", "Sent the claim to Medicare"), ("in_progress", "Sending the claim to Medicare")],
                         ids=["nobody touched it", "marked Sent", "marked Started"])
def test_the_share_the_right_payer_left_is_billed_to_the_patient(store, ledger, tmp_path, status, note):
    two_answers(store, ledger, tmp_path)
    if status:
        actions.apply_status(store.conn, "F1", status, note, actor="Biller One", at="2026-03-10T15:00:00+00:00")
        store.conn.commit()
    x, n = read(store)
    said = " ".join([n["action"], *map(str, n["steps"])])
    assert YES in said and "$58.20" in said and f"Follow up with {NO}" not in said, (x["work_state"], x["rule"], n["action"])
