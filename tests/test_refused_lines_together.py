"""
Two refused lines of one claim are two services, worked together; an item no list shows is never named (the read of the list
against its raw rows, 24 Dec 2026).

A claim that billed a biopsy three times and had two lines refused said "Listed twice: the same service is also listed as..." on
both items, though each is a biopsy of its own: the item says it is one of the claim's refused lines, and to appeal them together.
Where another item really is the same service, it is named only while a biller can find it on a list. Every claim, member number,
name, amount and date here is invented; the claims run on the server's store file and on the compact in-memory store.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import story  # noqa: E402
from tests.test_expected_amounts import DOS, KINDS, World  # noqa: E402
from tests.test_twin_lines import CLAIM, HUMANA, KY, TODAY, answer, line, sent, world  # noqa: E402
from tests.review3.r3helpers import sv  # noqa: E402

BIOPSY, PRICE = "69100", 90.0


def refused(mods: str, code: str = BIOPSY, price: float = PRICE) -> str:
    return sv(code, f"{price * 2:.2f}", "0.00", 1, f"CAS*CO*97*{price * 2:.2f}~LQ*HE*M15~", DOS, mods=mods)


def items(w: World, code: str = BIOPSY, claim: str = CLAIM) -> list[dict]:
    return w.rows("patient_control_number=? AND procedure_code=? AND status='open' AND category IN ('denial','bundling')", claim, code)


def sentence(w: World, r: dict) -> str:
    return story.explain(w.store.conn, r["finding_id"], today=TODAY)["verdict"]["sentence"]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("mods, named", [(("59,RT", "59,LT"), f" ({BIOPSY}-59,RT and {BIOPSY}-59,LT)"), (("59,RT", "59,RT"), "")],
                         ids=["two sides", "one side twice"])
def test_two_refused_lines_of_one_claim_are_appealed_together(tmp_path, kind, mods, named):
    """Three biopsies billed on three lines, one paid, two refused as bundled on the same answer."""
    w = world(tmp_path, kind, "humana", (BIOPSY, PRICE))
    sent(w, tmp_path, "humana", CLAIM, (BIOPSY, PRICE, "RT"), (BIOPSY, PRICE, mods[0]), (BIOPSY, PRICE, mods[1]))
    w.remit([answer("humana", CLAIM, line(BIOPSY, PRICE, "RT"), refused(mods[0]), refused(mods[1]))], "20260421", **HUMANA)
    w.run(today=TODAY)
    got = items(w)
    assert len(got) == 2, [(r["signal"], r["modifiers"]) for r in got]
    for r in got:
        said = sentence(w, r)
        assert "Listed twice" not in said and f"One of 2 refused lines of this claim for {BIOPSY}" in said, said
        assert said.endswith(": appeal them together."), said
        if named:
            assert all(x in said for x in (f"{BIOPSY}-59,RT", f"{BIOPSY}-59,LT")), said
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("lines_sent, listed_twice", [(3, False), (1, True)], ids=["as many lines as answers", "one line answered twice"])
def test_lines_refused_on_two_answers_are_told_apart_by_the_claim_as_sent(tmp_path, kind, lines_sent, listed_twice):
    """The payer answered the lines on two remittances. The claim file says whether they are two lines, or one answered twice."""
    w = world(tmp_path, kind, "humana", (BIOPSY, PRICE))
    sent(w, tmp_path, "humana", CLAIM, *[(BIOPSY, PRICE, "59")] * lines_sent)
    w.remit([answer("humana", CLAIM, refused("59"))], "20260421", **HUMANA)
    w.run(today=TODAY)
    # the item of the other answer, as a store that lists both holds it
    w.store.conn.execute("""INSERT INTO findings (finding_id, signal, category, status, work_state, patient_control_number, procedure_code,
                              service_date, payment_date, line_key, claim_key, modifiers)
                            SELECT 'e' || substr(finding_id, 2), signal, category, 'open', 'work_now', patient_control_number, procedure_code,
                              service_date, '2026-04-28', line_key || 'x', claim_key || 'x', modifiers FROM findings WHERE finding_id = ?""",
                         (items(w)[0]["finding_id"],))
    got = items(w)
    assert len(got) == 2
    for r in got:
        said = sentence(w, r)
        assert ("Listed twice" in said) is listed_twice and ("One of 2 refused lines" in said) is not listed_twice, said
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("state, rule, told", [("expired", "window_closed", False), ("done", "paid_later", False), ("accepted", "policy", False),
                                               ("cant_check", "blind", False), ("waiting", "listed_under", False),
                                               ("waiting", "person_sent", True), ("work_now", None, True), (None, None, True)])
def test_another_item_of_the_same_service_is_named_only_while_a_list_shows_it(tmp_path, kind, state, rule, told):
    """The same service has a second item: one that expired, was settled, let go, cannot be checked or waits under this one is on no
    list a biller works, so nothing sends them to look for it. The visit's other services are named by the same rule."""
    w = world(tmp_path, kind, "humana", (BIOPSY, PRICE))
    sent(w, tmp_path, "humana", CLAIM, (BIOPSY, PRICE, "59"))
    w.remit([answer("humana", CLAIM, refused("59"))], "20260421", **HUMANA)
    w.run(today=TODAY)
    r = items(w)[0]
    for i, (code, signal) in enumerate(((BIOPSY, "DENIED_TIMELY"), ("11102", "DENIED_OTHER"))):
        w.store.conn.execute("""INSERT INTO findings (finding_id, signal, category, status, work_state, state_rule, patient_control_number,
                                  procedure_code, service_date, payment_date, shortfall_cents) VALUES (?,?,'denial','open',?,?,?,?,?,'2026-04-21',4000)""",
                             (f"{i}" * 24, signal, state, rule, CLAIM, code, r["service_date"]))
    out = story.explain(w.store.conn, r["finding_id"], today=TODAY)
    assert ("Listed twice" in out["verdict"]["sentence"]) is told, out["verdict"]["sentence"]
    # (one that waits for its answer is named, and nobody is told to work it with this one)
    says = f"Also {'listed' if state == 'waiting' else 'open'} on this visit: 11102"
    assert any(says in s for s in out["next_step"]["steps"]) is told, out["next_step"]["steps"]
    w.store.close()
