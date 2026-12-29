"""
What a page says of the claim that went out, and of the work done on it since.

The read of 29 Dec 2026 held every open page against the claim files. Six pages told a biller to add the 25, the 57 or the 24 the claim
had gone out with: those payers repeat one modifier of a line on their remittance, or none. Two pages called "79 in place of 58" the
fix of repairs the payer had refused with 79 on them first. And pages of claims sent two and three times said that nobody had worked
the line. Invented data only.
"""
from __future__ import annotations

import sqlite3

import pytest

from remitwatch import states, story, surgery_days
from remitwatch.states import day
from tests import ema_fixtures as F
from tests.test_expected_amounts import World, who
from tests.test_global_period_79 import DAY, DOS, KINDS, PLAN, _graft_days, _item, _words
from tests.test_guard_a import send_837
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import ln, remit
from tests.test_step_by_answer import ANT, HOSTS, HUM, dd
from tests.test_story import _env, ledger  # noqa: F401  (fixtures, as the suite imports them)
from tests.test_surgery_days import refused, run_keeps, step
from tests.review3.r3helpers import clm, sv

VISIT = "99213"


def went_out(store, n: int, *mods: str) -> None:
    """The visit's claim in the claim files, sent on day n: one line for each entry of `mods`."""
    for i, m in enumerate(mods):
        send_837(store, day=dd(n), payer="TEST PLAN", payer_id="THP01", code=VISIT, svc=dd(0), freq="1")
        key = store.conn.execute("SELECT line_837_key FROM lines_837 ORDER BY rowid DESC LIMIT 1").fetchone()[0]
        store.conn.execute("UPDATE lines_837 SET modifiers = ? WHERE line_837_key = ?", (m, key))
    store.conn.commit()


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("payer", [HUM, ANT])
@pytest.mark.parametrize("shown, sent, says", [("24", "24,25", "24 and 25"), ("24", "24", "24"), (None, "24,25", "24 and 25"), ("24", None, "24")],
                         ids=["one of two", "all of them", "none of them", "no claim file"])
def test_a_modifier_the_remittance_leaves_out_was_on_the_claim(store, ledger, tmp_path, host, payer, shown, sent, says):
    refused(store, payer=payer, mods=shown, rarc="", signal="EM_BUNDLED_MOD24", beside=("17000",), before=((30, "14040"),))
    if sent:
        went_out(store, 5, sent)
    run_keeps(store)
    out, all_ = step(store, ledger, tmp_path, host)
    assert f"99213 went out with {says}" in all_, all_
    if says == "24":
        assert "with 24 and 25 on 99213" in out["next_step"]["action"], all_         # 25 is what it lacked
    else:
        assert "corrected claim with" not in all_ and "did not carry" not in all_ and "that is what 25 is for" not in all_, all_
        assert "24 because the visit had nothing to do with" in all_ or "24 for" in all_, all_
        assert "answers it" in out["next_step"]["action"] and "25 for 17000" in all_, all_      # disputed with the note, as billed


@pytest.mark.parametrize("own, sends, want", [
    ("24", [(5, "24,25")], {"24", "25"}),
    (None, [(5, "24")], {"24"}),
    ("24", [(5, "24")], {"24"}),
    ("58", [(5, "79")], {"58"}),                                # changed on another way than a claim file: what the remittance shows
    (None, [(5, "59"), (5, None)], set()),                      # two lines of the code on one claim, and the refused one had none
    (None, [(5, "59,LT"), (5, "59,RT")], {"59"}),               # what both of them had
    ("24", [(5, "24,25"), (9, "24")], {"24"}),                  # corrected before the answer: the newest claim is the one answered
    ("24", [(5, "24"), (9, "24,25")], {"24", "25"}),
    ("24", [(20, "24,25")], {"24", "25"}),                      # sent on the day of the answer
    ("24", [(5, "24"), (30, "24,57")], {"24", "57"}),           # sent since the answer, as before
    ("24", [], {"24"}),
])
def test_which_claim_says_what_the_line_carried(own, sends, want):
    f = {"signal": "DENIED_MEDICAL_NECESSITY", "procedure_code": VISIT, "service_date": dd(0), "payment_date": dd(20),
         "modifiers": own}
    s837 = [{"date": dd(n), "freq": "1", "lines": [(dd(0), VISIT, m)]} for n, m in sends]
    assert surgery_days._modifiers(f, s837, None, None) == want


# --------------------------------------------------------------------------------------- 58 and 79, one after the other
def _twice(tmp_path, kind, first: str, then: str, *, code: str = "97") -> World:
    """The site preparation of tests/test_global_period_79 refused with `first` on it on Apr 14, and with `then` on Apr 28."""
    w = World(tmp_path, kind)
    _graft_days(w, PLAN, graft_mods="", line_mods=first, remark="N525")
    prep = sv("15002", "400.00", "0.00", 1, f"CAS*CO*{code}*400.00~LQ*HE*N525~", DOS, mods=then)
    w.remit([clm(DAY, "1", "400.00", "0.00", prep, who=who(950), payer_ctl="MC951A", dos=DOS)], "20260428", **PLAN)
    w.run(today="2026-05-04")
    return w


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("first, then", [("79", "58"), ("58", "79"), ("79", "78")])
def test_a_modifier_the_payer_refused_already_is_not_called_the_fix_alone(tmp_path, kind, first, then):
    w = _twice(tmp_path, kind, first, then)
    f = _item(w)
    assert f["modifiers"] and then in f["modifiers"], f["modifiers"]
    words = _words(story.next_step(w.store.conn, f["finding_id"], today="2026-05-04"))
    assert (f"{first} in place of {then} is the fix (UHC Medicare Advantage refused it with {first} on Apr 14, 2026, so send the note "
            "with it)") in words, words
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_modifier_nobody_tried_is_the_fix(tmp_path, kind):
    w = _twice(tmp_path, kind, "58", "58")
    words = _words(story.next_step(w.store.conn, _item(w)["finding_id"], today="2026-05-04"))
    assert "with 79 in place of 58 is the fix; if it shows" in words and "refused it with 79" not in words, words
    w.store.close()


@pytest.mark.parametrize("held, other", [("79", "58"), ("58", "79"), ("78", "79")])
@pytest.mark.parametrize("tried", [True, False])
def test_a_corrected_claim_past_the_appeal_says_it_too(monkeypatch, held, other, tried):
    from remitwatch import answer_steps
    monkeypatch.setattr(answer_steps, "refused_with", lambda f, fx, mod: "2026-04-14" if tried and mod == other else None)
    f = {"signal": "PROCEDURE_BUNDLED", "procedure_code": "15002", "carc": "97", "rarc": "N525", "modifiers": held, "payer_name": "HUMANA TEST",
         "payer_group": "Humana Medicare Advantage", "payer_kind": "medicare_advantage", "evidence": "{}"}
    said = story._corrected_change(f, dict(item=f, r835=dict(rows=[], bill_rows=[]), ema=dict(lines=[], pays=[], reasons=[]), s837=[]), "")
    assert f"put {other} in place of {held}" in said, said
    assert ("(Humana Medicare Advantage refused it with " + other + " on Apr 14, 2026, so send the note with it)" in said) is tried, said


@pytest.mark.parametrize("row, want", [
    ({}, "2026-04-14"),
    ({"modifiers": '["58"]'}, None),                                        # another modifier
    ({"adj": [("CO", "16", 40000)]}, None),                                 # refused for another reason
    ({"adj": [], "cadj": [("CO", "97", 40000)]}, "2026-04-14"),             # the reason stands on the claim
    ({"paid": 100}, None),
    ({"status": "22"}, None),                                               # a payment or a refusal taken back is no answer
    ({"payer": "KY MEDICARE TEST"}, None),                                  # another insurer
    ({"code": "15004"}, None),
    ({"date": None}, None),
])
def test_which_answers_refused_a_modifier(row, want):
    from remitwatch import answer_steps
    f = {"signal": "PROCEDURE_BUNDLED", "procedure_code": "15002", "service_date": "2026-03-10", "carc": "97", "rarc": "N525", "modifiers": "58",
         "payer_name": "HUMANA TEST", "payer_group": "Humana", "payment_date": "2026-04-28", "evidence": "{}"}
    x = dict({"date": "2026-04-14", "status": "1", "svc": "2026-03-10", "code": "15002", "payer": "HUMANA TEST", "paid": 0, "modifiers": '["79"]',
              "adj": [("CO", "97", 40000)], "cadj": [], "rmk": [], "crmk": [], "cfi": "16"}, **row)
    fx = {"item": f, "r835": {"rows": [x], "bill_rows": []}}
    assert answer_steps.refused_with(f, fx, "79") == want
    assert answer_steps.answered_before(f, fx) is (row.get("status") != "22" and "payer" not in row and "code" not in row and x["date"] is not None)
    assert answer_steps.refused_with(f, None, "79") is None and answer_steps.answered_before(f, None) is False
    fx["r835"]["rows"].append(dict(x, date="2026-04-20", status="1", svc="2026-03-10", code="15002", payer="HUMANA TEST", paid=0,
                                   modifiers='["79"]', adj=[("CO", "97", 40000)]))
    assert answer_steps.refused_with(f, fx, "79") == "2026-04-20"           # the newest of them


# ------------------------------------------------------------------------------------------- what nobody did is after the last answer
def _asked_first(store) -> None:
    """The payer's first answer to the visit, before the item's own: it asked for information (CO-16)."""
    remit(store, trace=F.check_no(40), paid_on=dd(12), payer=HUM["payer_name"], claims=[
        {"pcn": F.claim_id(1), "status": "1", "cfi": "16", "received": dd(5), "lines": [ln(VISIT, 210, 0, [("CO", "16", 210)], svc=dd(0), lcn="1")]}])


def _basis(store) -> str:
    store.conn.row_factory = sqlite3.Row
    return states.state_of(store.conn, dict(store.conn.execute("SELECT * FROM findings").fetchone()), today=dd(60))["state_basis"]


@pytest.mark.parametrize("before", [False, True])
def test_a_line_answered_twice_is_said_to_wait_since_the_last_answer(store, ledger, tmp_path, before):
    if before:
        _asked_first(store)
    refused(store, payer=HUM, carc="50", rarc="", signal="DENIED_MEDICAL_NECESSITY", category="denial")
    got, _all = step(store, ledger, tmp_path)
    said = got["verdict"]["sentence"]
    assert said.startswith("Unpaid and nobody has worked it" + (" since the last answer" if before else "") + ": Humana answered CO-50"), said
    assert _basis(store).startswith("Not paid and nobody has worked it" + (" since the last answer" if before else "")), _basis(store)


@pytest.mark.parametrize("before", [False, True])
def test_a_write_off_by_rule_says_nobody_worked_the_last_answer(store, ledger, tmp_path, before):
    from tests.test_story import TODAY, auto_writeoff_world
    if before:
        remit(store, trace=F.check_no(40), paid_on="2026-03-15", claims=[
            {"pcn": F.claim_id(1), "received": "2026-03-05", "lines": [ln("99213", 150, 0, [("CO", "16", 150)], lcn="1")]}])
    auto_writeoff_world(store, ledger, tmp_path, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY", carc="50")
    said = story.item_verdict(store.conn, "F1", ledger=ledger, today=TODAY)["sentence"]
    assert said.startswith("EMA shows this claim as Resolved, but nobody worked this line" + (" after the last answer" if before else "")
                           + ". EMA's posting rule wrote off the denial (CO-50, $150.00)"), said
    basis = _basis(store)
    assert ("the day the remittance posted; nobody worked it" in basis) is not before, basis
    assert ("nobody has worked it since the last answer; EMA's posting rule wrote it off" in basis) is before, basis
