"""Review: a token dose the insurer REFUSED (no authorization, or the patient is not its member) is asked about as if it had been paid cents:
"the charge was wrong on 1 claim that can still be corrected ... would bring $12,000.00 more. Send a corrected claim". The price alone brings
nothing there: the same claim comes back refused for the same reason. Nothing on the question says that the payer refused it, or why, and no
other item lists the refusal."""
from __future__ import annotations

import re

import pytest

from remitwatch import story, token_drug
from tests.test_a_drug_at_a_token_charge_and_at_its_price import (  # noqa: F401
    DRUG, HUM, KINDS, TODAY, _no_step_fails_quietly, _remits, _store, clp, pcn, prices, questions, run)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("carc", ["197", "109", "27"], ids=["no authorization (CO-197)", "another insurer covers the patient (CO-109)",
                                                         "the coverage had ended (CO-27)"])
def test_the_question_says_that_the_payer_refused_the_dose_and_why(tmp_path, kind, carc):
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    line = f"SVC*HC:{DRUG}*1.00*0.00**1~DTM*472*20260910~CAS*CO*{carc}*1.00~"
    _remits(s, tmp_path, [clp(pcn(5), "W0000500", line, status="1", cfi="16", dos="20260910", charge="1.00", paid="0.00")], "20260928", **HUM)
    rows = run(s, today=TODAY)
    assert {f["signal"] for f in rows.values()} == {token_drug.SIGNAL}, "the question is the only item that shows this claim"
    f, = questions(rows)
    page = story.explain(s.conn, f["finding_id"], today=TODAY)
    said = " ".join([f["title"], page["verdict"]["sentence"], page["next_step"]["action"], *page["next_step"]["steps"], *page["next_step"]["needs"]])
    assert re.search(r"refused|denied|authoriz|not its member|another insurer|coverage", said), \
        f"${f['shortfall_cents'] / 100:,.2f} asked for: " + page["next_step"]["steps"][1]
