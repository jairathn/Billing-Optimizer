"""
A payer that refused a claim again, and asked for nothing new, is answered by one request, and the first line names it.

The hand read of 24 Dec 2026 marked these pages wrong: "Anthem answered the resubmitted claim without paying (CO-97): work that answer" says
nothing a biller can do, and the request stood last among the steps (29 Dec 2026: 8 of the 23 items a payer had answered again). A list or its
export shows only that first line. Three more words of the same pages were wrong: a payment that left part of the price unpaid said to close the
item if it settled it, though the item's amount is what it left; Aetna's 60 days to appeal its second answer, once over, gave way to the longer
window that no longer counts; and an answer to Medicare's crossover ended in "work that answer" too.

Every claim, patient, payer and amount here is invented. Each test runs detection on the server's store file and on the compact in-memory
store the serverless cycle builds.
"""
from __future__ import annotations

import pytest

from remitwatch import actions, states, story
from tests.review3.r3helpers import clm, sv
from tests.test_expected_amounts import World, who
from tests.test_the_appeal_ends_first import AETNA, DOS, KINDS, MEDICARE, VISIT, _item, _refused, after

COMMERCIAL = ({"payer": "ANTHEM", "payer_id": "ANTHM"}, "12")
SAME = "CAS*CO*97*260.00~LQ*HE*M144~"


def _again(w: World, payer: tuple, cas: str, n: int, *, mods: str = "25", paid: str = "0.00") -> None:
    """The payer's answer to the same claim, `n` days after its first one."""
    lines = sv("99215", "260.00", paid, 1, cas, DOS, mods=mods)
    one = clm(VISIT, "1", "260.00", paid, lines, who=who(900), payer_ctl="UH900B", dos=DOS)
    w.remit([one.replace("*0.00*12*", f"*0.00*{payer[1]}*", 1)], after(n).replace("-", ""), **payer[0])


def _marked(w: World, fid: str, status: str, note: str = "") -> None:
    actions.apply(w.store.conn, {"kind": "status", "finding_id": fid, "status": status, "note": note, "actor": "Biller", "at": after(21) + "T15:00:00"})


def _page(w: World, n: int) -> tuple[dict, dict, str]:
    f = _item(w)
    page = story.next_step(w.store.conn, f["finding_id"], today=after(n))
    return f, page, story.list_line(f, page)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("payer, ask", [(COMMERCIAL, "dispute the denial"), (MEDICARE, "file a redetermination")], ids=["commercial", "Medicare"])
def test_the_first_line_says_what_to_send_and_the_list_when_not_to(tmp_path, kind, payer, ask):
    w = World(tmp_path, kind)
    _refused(w, payer, SAME, mods="25")
    w.run(today=after(20))
    _marked(w, _item(w)["finding_id"], "appealed")
    _again(w, payer, SAME, 50)
    w.run(run_id="r2", today=after(60))
    f, page, line = _page(w, 60)
    assert (f["work_state"], f["state_rule"]) == ("work_now", "work_answered"), f["state_basis"]
    said = page["action"]
    assert "without paying (CO-97). If that was an appeal, take it to the next level; if it was the claim sent again, " + ask + (
        ", only if the visit note shows a separate problem evaluated and managed beyond") in said, said
    assert "work that answer" not in said and "The case for it" not in " ".join(page["steps"]), page
    # what the line leaves to the steps: open the answer first, what the request needs, and the whole argument
    assert page["steps"][0].startswith(f"Open the payer's answer of {states.day(after(50))} (CO-97)") and "fix that and send it again instead" in page["steps"][0], page["steps"]
    assert any(s.startswith("It needs the visit note of Mar 2, 2026") for s in page["steps"]), page["steps"]
    assert said.endswith(", for modifier 25. It shows none: let it go with that reason.") and line == said, line
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_second_level_that_has_ended_is_said_and_asked_about_first(tmp_path, kind):
    """Aetna gives 60 days to appeal its answer to a dispute. The day after, the page went back to "by Oct 3", the first level's window."""
    w = World(tmp_path, kind)
    _refused(w, AETNA, SAME, mods="25")
    w.run(today=after(20))
    _marked(w, _item(w)["finding_id"], "appealed")
    _again(w, AETNA, SAME, 50)
    w.run(run_id="r2", today=after(110))                                # the last of the 60 days
    f, page, line = _page(w, 110)
    assert "to appeal that answer ended" not in line and page["deadline"] == after(110), (page["deadline"], line)
    assert any(f"within 60 days of that answer: by {states.day(after(110))}." in s for s in page["steps"]), page["steps"]
    w.run(run_id="r3", today=after(111))
    f, page, line = _page(w, 111)
    assert (f["work_state"], f["state_rule"]) == ("work_now", "work_answered"), f["state_basis"]
    assert (f"without paying (CO-97), and its 60 days to appeal that answer ended on {states.day(after(110))}. Read the claim's notes in EMA for an appeal sent by then. "
            "None: ask Aetna whether it still takes one before anybody writes it; if it does not, let it go.") in page["action"], page["action"]
    assert line == page["action"], line
    assert any(s.startswith("It still takes one: ") and "only if the visit note shows a separate problem" in s for s in page["steps"]), page["steps"]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_payment_that_left_part_of_the_price_asks_for_the_rest(tmp_path, kind):
    """"Close the item if that settles it", of a payment whose rest is the item's own amount: the biller gives the rest away."""
    w = World(tmp_path, kind)
    _refused(w, COMMERCIAL, SAME, mods="25")
    w.run(today=after(20))
    fid = _item(w)["finding_id"]
    _marked(w, fid, "appealed")
    _again(w, COMMERCIAL, "CAS*CO*45*200.00~", 50, paid="60.00")
    w.run(run_id="r2", today=after(60))
    f, page, line = _page(w, 60)
    assert (f["state_rule"], f["shortfall_cents"]) == ("work_answered", 9000) and f["hint"].startswith("Partly paid on claim " + VISIT), f
    assert "$60.00 of the $150.00 this service brings, $90.00 left" in line and "at its rate for the $90.00 left (a reconsideration of that answer)" in line, line
    assert "if its contract pays this service no more than that, let it go with that reason" in line, line
    assert "Close the item if that settles it" not in line and page["steps"][0].endswith("it paid $60.00."), page
    w.store.close()
