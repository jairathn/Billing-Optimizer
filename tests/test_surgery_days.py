"""
A visit or a procedure refused as part of a surgery's payment: the step names the surgeries around it and the modifiers the claim
did not carry (remitwatch/surgery_days.py).

The reads of 24 Dec 2026 found half of all wrong steps in one case: a visit that carried 57 for the day's flap was refused, the
Mohs beside it needs 25, and the page argued 57 again. The rules below hold for every payer, for the day's other bill, for an
earlier surgery's follow-up period, and for a refusal only EMA holds. Invented data only.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3

import pytest

from remitwatch import answer_steps, appeals, states, story, surgery_days
from remitwatch.states import day
from tests import ema_fixtures as F
from tests.test_guard_a import send_837
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import adj, charge, item, later, line_key, ln, load, pay, remit
from tests.test_step_by_answer import ANT, HOSTS, HUM, INDIANA, MED, REDETERMINATION, dd, kept_back, told, words
from tests.test_story import _env, ledger  # noqa: F401  (fixtures, as the suite imports them)

SERVICE = dt.date(2026, 3, 2)
CFI = {"medicare": "MB", "medicare_advantage": "16", "medicaid": "MC"}
VISIT, PROCEDURE = "99213", "17000"


def refused(store, code=VISIT, *, payer=HUM, mods=None, carc="97", rarc="M144", signal="EM_BUNDLED_MOD57_MAJOR", actionable="appeal", category="bundling",
            beside=(), other=(), before=(), answered=20, deadline=None, basis=None, group="CO", evidence=None, **kw) -> str:
    """The item: `code` refused on its own bill. beside: procedures paid on the same bill; other: procedures paid the same day on
    the patient's other bill; before: (days before, code) surgeries paid on bills of their own."""
    cfi = CFI.get(payer["payer_kind"], "12")
    paid = lambda c, n, i: ln(c, 900, 300, [("CO", "45", 600)], svc=dd(n), lcn=str(i), allowed=300)      # noqa: E731
    bill = lambda sub, n, lines: {"pcn": F.claim_id(sub), "status": "1", "cfi": cfi, "received": dd(n + 5), "lines": lines}      # noqa: E731
    lines = [ln(code, 210, 0, [(group, carc, 210)], svc=dd(0), lcn="1", rmk=[x for x in rarc.split(",") if x], mods=mods)]
    tk = remit(store, trace=F.check_no(1), paid_on=dd(answered), payer=payer["payer_name"],
               claims=[bill(1, 0, lines + [paid(c, 0, i) for i, c in enumerate(beside, 2)])])
    if other:
        remit(store, trace=F.check_no(2), paid_on=dd(21), payer=payer["payer_name"], claims=[bill(2, 0, [paid(c, 0, i) for i, c in enumerate(other, 1)])])
    for k, (n, c) in enumerate(before, 3):
        remit(store, trace=F.check_no(k), paid_on=dd(20 - n), payer=payer["payer_name"], claims=[bill(k, -n, [paid(c, -n, 1)])])
    medicare = payer["payer_kind"] == "medicare"
    item(store, signal=signal, category=category, carc=carc, carc_group=group, rarc=rarc or None, actionable=actionable, title="Refused",
         procedure_code=code, billed_code=code, modifiers=mods, charge_cents=21000, expected_cents=9900, shortfall_cents=9900,
         payment_date=dd(answered), service_date=dd(0), appeal_deadline=deadline or dd(answered + 125 if medicare else answered + 180),
         deadline_basis=basis or (REDETERMINATION if medicare else "the plan's window to dispute"), line_key=line_key(store, tk),
         claim_key=f"{tk}-0", transaction_key=tk, evidence=dict({"same_day_codes": sorted(beside)}, **(evidence or {})), **payer, **kw)
    return tk


def run_keeps(store) -> None:
    """What a run keeps with the items (surgery_days.keep): the dashboard's copy reads the patient's other bills from it alone."""
    from types import SimpleNamespace

    from remitwatch import surgery_days
    was, store.conn.row_factory = store.conn.row_factory, sqlite3.Row
    rows = {r["finding_id"]: dict(r) for r in store.conn.execute("SELECT * FROM findings")}
    surgery_days.keep(SimpleNamespace(conn=store.conn, findings=rows))
    store.conn.executemany("UPDATE findings SET evidence = ? WHERE finding_id = ?", [(f["evidence"], fid) for fid, f in rows.items()])
    store.conn.commit()
    store.conn.row_factory = was


def step(store, ledger, tmp_path, host="server", today=60) -> tuple[dict, str]:
    out = told(store, ledger, tmp_path, host, dd(today))
    return out, words(out)


# ------------------------------------------------------------------------------------- N: 25 beside the 57 the claim carried
@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("mods", ["57", "24,57"])
def test_medicare_is_asked_to_add_25_beside_the_57_the_visit_carried(store, ledger, tmp_path, host, mods):
    refused(store, payer=MED, mods=mods, beside=("14060", "17311"))
    out, all_ = step(store, ledger, tmp_path, host)
    action = out["next_step"]["action"]
    # (the decision for the flap is the first thing the note has to show, the problem of its own beside the Mohs the second)
    assert ("shows that the decision for 14060 (on this bill) was made at this visit, and a problem of its own, beside 17311 (on this bill), "
            "ask Medicare KY (CGS J15) for a reopening to add 25 to 99213, by Jul 25, 2026") in action, action
    assert "57 was on the claim and answers 14060" in all_ and "naming 57 for 14060 and 25 for 17311" in all_, all_
    assert "file a redetermination with the note by Jul 25, 2026" in all_, all_
    assert "send a corrected claim" not in all_.lower() and "in place of 57" not in all_ and "57 to 25" not in all_, all_
    # the reopening does not stop the appeal's clock, and its refusal cannot be appealed: the page is dated by the appeal, which ends first
    assert out["next_step"]["deadline"] == dd(145) and "If the reopening is refused, an appeal has to go in by Jul 25, 2026." in out["verdict"]["sentence"]
    assert "Do not wait: Medicare takes one until Mar 22, 2027, but if it refuses, the appeal has to go in by Jul 25, 2026." in all_, all_


@pytest.mark.parametrize("payer", [HUM, ANT])
@pytest.mark.parametrize("host", HOSTS)
def test_a_plan_gets_a_corrected_claim_with_57_and_25(store, ledger, tmp_path, host, payer):
    refused(store, payer=payer, mods="57", rarc="", beside=("14060", "17311"))
    out, all_ = step(store, ledger, tmp_path, host)
    assert "send a corrected claim with 57 and 25 on 99213" in out["next_step"]["action"], all_
    assert "frequency 7" in all_ and "naming 57 for 14060 and 25 for 17311" in all_, all_
    assert "57 was on the claim and answers 14060" in all_, all_
    assert "Appeal to" not in out["next_step"]["action"] and "in place of 57" not in all_, all_


@pytest.mark.parametrize("payer", [HUM, ANT, MED])
@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("mods", ["57", "25,57"])
def test_the_page_names_one_last_day_the_one_of_the_request_its_step_asks_for(store, ledger, tmp_path, host, payer, mods):
    """A corrected claim or a reopening has a day of its own, and the dispute another. With 25 still to add the first is asked for, and with
    both on the claim the dispute: the day beside the step and the sentence above it are that request's (the second read of the pages, 24
    Dec 2026: 133 pages of refused visits named one day in the step and another beside it). A Medicare appeal ends long before the year a
    reopening has, so there the one day is the appeal's in both cases."""
    late = dd(145) if payer is MED else dd(565)
    refused(store, payer=payer, mods=mods, rarc="", beside=("14060", "17311"), deadline=late)
    out, all_ = step(store, ledger, tmp_path, host)
    nx, said = out["next_step"], out["verdict"]["sentence"]
    asked = {"Humana": dd(365), "Anthem / BCBS": dd(90)}.get(payer["payer_group"], late) if mods == "57" else late
    other = late if mods == "57" and payer is not MED else dd(20 + 365) if payer is MED else None
    assert nx["deadline"] == asked, (nx["deadline"], asked, all_)
    assert day(asked) in said and not (other and day(other) in said), (day(asked), said)
    if mods == "25,57":
        assert f"by {day(late)}" in nx["action"] and "corrected claim can go" not in said, (nx["action"], said)


@pytest.mark.parametrize("payer", [HUM, MED])
@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("mods", ["57", "25,57"])
def test_the_decision_for_the_flap_alone_is_argued_on_57_alone(store, ledger, tmp_path, host, payer, mods):
    """The note may show only that the flap was decided at this visit, with no other problem beside the Mohs. The visit is still owed on 57,
    and the page said to let it go or to prove both (11 rows of the second read)."""
    refused(store, payer=payer, mods=mods, rarc="", beside=("14060", "17311"))
    _out, all_ = step(store, ledger, tmp_path, host)
    until = day(dd(145) if payer is MED else dd(200))
    ask = "file a redetermination with the note" if payer is MED else "dispute the denial with the note"
    assert f"The note shows only that 14060 was decided at this visit, and no problem of its own: {ask}, on 57 alone, by {until}." in all_, all_
    assert "The visit at which a surgery with a 90-day period is decided is paid beside it." in all_, all_


@pytest.mark.parametrize("payer", [HUM, MED])
@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("mods", ["", "25", None])
def test_a_57_the_claim_did_not_carry_is_added_and_never_disputed_on(store, ledger, tmp_path, host, payer, mods):
    """No dispute can argue a modifier that never went out: where 57 was left off, the correction adds it (the third comparison with the hand
    read, 25 Dec 2026: 29 pages said to dispute "on 57 alone" though the claim had no 57)."""
    refused(store, payer=payer, mods=mods, rarc="", beside=("14060", "17311"), signal="EM_BUNDLED_MOD25" if mods else "EM_BUNDLED_NO_MODIFIER")
    _out, all_ = step(store, ledger, tmp_path, host)
    ask = "ask for the reopening" if payer is MED else "send the corrected claim"
    alone = f"The note shows only that 14060 was decided at this visit, and no problem of its own: {ask} to add 57" + (" all the same" if mods else ", and not 25")
    assert alone + "." in all_ and "on 57 alone" not in all_, all_


@pytest.mark.parametrize("payer", [HUM, MED])
@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("mods", ["24,57", "57"])
def test_a_visit_in_an_earlier_surgerys_period_keeps_its_24_beside_the_57(store, ledger, tmp_path, host, payer, mods):
    """57 alone is refused again inside the earlier surgery's follow-up period: 24 goes with it (67 pages left it out). Added first where
    the claim did not carry it."""
    refused(store, payer=payer, mods=mods, rarc="", beside=("14060", "17311"), before=[(40, "14040")])
    run_keeps(store)
    _out, all_ = step(store, ledger, tmp_path, host)
    until = day(dd(145) if payer is MED else dd(200))
    says = "The note shows only that 14060 was decided at this visit, and no problem of its own (14060 itself has nothing to do with the 14040 of Jan 21, 2026): "
    ask = "file a redetermination with the note" if payer is MED else "dispute the denial with the note"
    want = (f"{ask}, on 57 and 24, by {until}." if "24" in mods else
            f"{'ask for the reopening' if payer is MED else 'send the corrected claim'} to add 24, and not 25.")
    assert says + want in all_ and "on 57 alone" not in all_, all_


def test_a_flap_in_an_earlier_period_with_nothing_smaller_has_no_lesser_way(store, ledger, tmp_path):
    """24 and 57 are all the day calls for: the step argues both, and no second sentence drops one of them."""
    refused(store, payer=HUM, mods="24,57", rarc="", beside=("14060",), before=[(40, "14040")])
    _out, all_ = step(store, ledger, tmp_path)
    assert "24" in all_ and "57" in all_ and "The note shows only that" not in all_, all_


@pytest.mark.parametrize("payer", [HUM, MED])
@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("how", ["refused anew", "kept back by a later check", "never paid"])
def test_a_visit_paid_and_taken_back_argues_with_the_payers_own_payment(store, ledger, tmp_path, host, payer, how):
    """The payer paid the visit, took the payment back and refused it beside the day's surgery. The page argued the modifiers and never said
    that the payer had paid it once (four pages of the third comparison with the hand read, 25 Dec 2026): that payment is part of the proof."""
    one = {"pcn": F.claim_id(1), "status": "1", "cfi": CFI.get(payer["payer_kind"], "12"), "received": dd(5)}
    visit = lambda sign: ln(VISIT, 210 * sign, 77 * sign, [("CO", "45", 133 * sign)], svc=dd(0), lcn="1", mods="57")      # noqa: E731
    paid = 10 if how == "refused anew" else 30
    tk = remit(store, trace=F.check_no(7), paid_on=dd(paid), payer=payer["payer_name"], claims=[dict(one, lines=[visit(1)])]) if how != "never paid" else None
    if how == "refused anew":
        remit(store, trace=F.check_no(8), paid_on=dd(20), payer=payer["payer_name"], claims=[dict(one, status="22", lines=[visit(-1)])])
    kept = kept_back(store, tk, 7700, 30, on=40, payer=payer) if how == "kept back by a later check" else None
    refused(store, payer=payer, mods="57", rarc="", beside=("14060", "17311"), evidence=kept)
    out, all_ = step(store, ledger, tmp_path, host)
    name, back = payer["payer_group"], dd(20) if how == "refused anew" else dd(40)
    first = (f"{name} paid it $77.00 on {day(dd(paid))} and took the payment back on {day(back)}: ask why, and send its own remittance of "
             f"{day(dd(paid))} with the note.")
    assert (first in out["next_step"]["steps"]) is (how != "never paid"), all_
    says = out["verdict"]["sentence"]
    assert says.startswith("Paid, then taken back:") is (how != "never paid"), says
    assert "25" in out["next_step"]["action"] and "99213" in out["next_step"]["action"], out["next_step"]["action"]     # (what to argue stays the step)


def test_a_day_without_a_major_surgery_has_no_57_to_argue_alone(store, ledger, tmp_path):
    refused(store, payer=HUM, mods="25", rarc="", beside=("17000",), signal="EM_BUNDLED_MOD25")
    _out, all_ = step(store, ledger, tmp_path)
    assert "on 57 alone" not in all_, all_


@pytest.mark.parametrize("mods,signal", [("57", "EM_BUNDLED_MOD57_MAJOR"), ("25", "EM_BUNDLED_MOD25")])
def test_a_day_with_the_flap_and_nothing_smaller_argues_57_once(store, ledger, tmp_path, mods, signal):
    """57 is all the day calls for, on the claim or left off it: the step argues it already, and says it no second time as the lesser way
    out."""
    refused(store, payer=HUM, mods=mods, rarc="", beside=("14060",), signal=signal)
    _out, all_ = step(store, ledger, tmp_path)
    assert "57" in all_ and "on 57 alone" not in all_ and "The note shows only that" not in all_, all_
    assert mods == "57" or f"send a corrected claim with 25 and 57 on {VISIT}" in all_, all_


@pytest.mark.parametrize("own,want", [
    ({"until": dd(365), "basis": "its corrected-claim limit"}, (dd(365), "its corrected-claim limit")),
    ({"until": dd(365)}, (dd(365), "the last day of the request the step asks for first")),
    ({"until": dd(20)}, (dd(500), "the item's own")), ({}, (dd(500), "the item's own")),
    ({"until": dd(365), "basis": "its corrected-claim limit", "over": True}, (None, None))],
    ids=["the request's day", "a request that names no basis", "a request whose day has passed", "a step with no day", "the first answer's window has ended"])
def test_the_one_day_of_a_page(own, want):
    """The page is dated by the request its step asks for, while that day is ahead; by nothing where the payer counts from an answer whose
    window has ended (it goes now); else by the item's own day. An item with no day is given none."""
    assert story._one_day(own, dd(500), "the item's own", dd(60)) == want
    assert story._one_day(own, None, None, dd(60)) == (None, None)


ONE, OTHER = "1777777772", "1999999999"          # invented clinicians


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("who", ["same", "another", "not known"])
def test_who_did_the_earlier_surgery_decides_what_a_refused_79_calls_for(store, ledger, tmp_path, host, who):
    """79 is only for the surgeon of the earlier surgery, or one of the same group and specialty. The page was headed "79 is right: dispute"
    above a step that took it off, whoever did that surgery (seven rows of the second read, 24 Dec 2026)."""
    refused(store, "17000", payer=HUM, mods="79", carc="4", rarc="", signal="DENIED_CODING", category="denial", actionable="correct_and_resubmit",
            before=((30, "14040"),))
    if who != "not known":
        store.conn.execute("UPDATE claims SET rendering_provider_npi = ?", (ONE,))
        if who == "another":
            store.conn.execute("UPDATE claims SET rendering_provider_npi = ? WHERE patient_control_number LIKE ?", (OTHER, F.claim_id(3) + "%"))
        store.conn.commit()
    run_keeps(store)
    out = told(store, ledger, tmp_path, host, dd(60))
    nx, all_, said = out["next_step"], words(out), out["verdict"]["sentence"]
    act = nx["action"]
    assert "the 14040 of Jan 31, 2026" in act, all_
    if who == "same":
        assert act.startswith("Modifier 79 is right for a new lesion on 17000-79: the same clinician did the 14040"), act
        # (Humana's own time for a dispute runs past the year a corrected claim has)
        assert f"Dispute the denial with the note by {day(nx['deadline'])}" in act and nx["deadline"] > dd(365), (nx["deadline"], act)
        assert "without 79" not in all_, all_
        assert "The denial can be disputed until" in said, said
        return
    assert act.startswith("Check who did the 14040") and "Not of that specialty: send 17000 without 79, and send a corrected claim." in act, act
    assert ("another clinician did it" in act) == (who == "another"), act
    assert "79 is right for a new lesion. Dispute the denial with the note by" in all_ and "Modifier 79 is right" not in all_, all_
    assert nx["deadline"] == dd(365) and day(dd(365)) in said, (nx["deadline"], said)


def test_the_mohs_on_the_days_other_bill_counts_and_is_named_with_its_bill(store, ledger, tmp_path):
    refused(store, payer=MED, mods="57", beside=("14060",), other=("17311",))
    out, all_ = step(store, ledger, tmp_path)
    assert f"beside 17311 (on the day's other bill, {states.bill_of(F.claim_id(2))}), ask Medicare KY" in out["next_step"]["action"], all_
    assert "naming 57 for 14060 and 25 for 17311" in all_, all_


@pytest.mark.parametrize("payer", [MED, HUM])
def test_an_earlier_surgerys_period_calls_for_24_too(store, ledger, tmp_path, payer):
    refused(store, payer=payer, mods="57", beside=("14060", "17311"), before=[(30, "13132"), (40, "14040")])
    out, all_ = step(store, ledger, tmp_path)
    assert "Read the visit note of Mar 2, 2026, then" in out["next_step"]["action"], all_
    assert "24 if the note shows a problem unrelated to the 13132 of Jan 31, 2026" not in all_, "13132 has a 10-day period: over by then"
    assert "24 if the note shows a problem unrelated to the 14040 of Jan 21, 2026, whose 90-day follow-up period this day falls in" in all_, all_
    assert "naming 24 for the 14040 of Jan 21, 2026, 57 for 14060 and 25 for 17311" in all_, all_


def test_a_surgery_no_payer_took_starts_no_period_and_one_over_ends_it(store, ledger, tmp_path):
    refused(store, payer=HUM, mods="57", beside=("14060", "17311"), before=[(91, "14040")])
    remit(store, trace=F.check_no(9), paid_on=dd(1), payer="HUMANA TEST", claims=[
        {"pcn": F.claim_id(9), "status": "4", "cfi": "16", "lines": [ln("14021", 900, 0, [("CO", "50", 900)], svc=dd(-20), lcn="1")]}])
    _out, all_ = step(store, ledger, tmp_path)
    assert "14040" not in all_ and "24" not in all_.replace("2024", ""), all_
    # (the practice still saw the patient that day: a surgery of this day may have been planned then)
    assert "was made at this visit, not already on Feb 10, 2026 (14021), and" in all_ and all_.count("14021") == 1, all_


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("mods, named", [("24,25", True), ("25", False)])
def test_the_24_a_visit_carried_answers_a_surgery_no_payer_took_yet(store, ledger, tmp_path, host, mods, named):
    """The repair of nine days before was refused itself, so no payer's record starts its period. The practice still did it, and the 24 on
    the visit speaks of it: the page names it (the read of 24 Dec 2026). A visit without 24 is not asked for one on a refused surgery."""
    refused(store, payer=HUM, mods=mods, rarc="", signal="EM_BUNDLED_MOD25", beside=("29580",))
    remit(store, trace=F.check_no(9), paid_on=dd(1), payer="HUMANA TEST", claims=[
        {"pcn": F.claim_id(9), "status": "1", "cfi": "16", "lines": [ln("13121", 900, 0, [("CO", "236", 900)], svc=dd(-9), lcn="1")]}])
    run_keeps(store)
    out, all_ = step(store, ledger, tmp_path, host)
    assert ("unrelated to the 13121 of Feb 21, 2026" in all_) == named, all_
    if named:
        assert "a problem of its own, beside 29580 (on this bill)" in all_, all_
    assert not out["next_step"].get("error"), out["next_step"]


@pytest.mark.parametrize("host", HOSTS)
def test_every_earlier_surgery_still_in_its_period_is_named_with_its_day(store, ledger, tmp_path, host):
    """24 is argued against each of them, never the newest alone, and "24 for 14060, 57 for 14060" says of each which day it means
    (the read of 24 Dec 2026, 19 visits)."""
    refused(store, payer=HUM, mods="24,57", rarc="", beside=("14060", "17311"), before=[(20, "14060"), (50, "15240")])
    run_keeps(store)
    out, all_ = step(store, ledger, tmp_path, host)
    both = "the 14060 of Feb 10, 2026 and the 15240 of Jan 11, 2026"
    assert f"a problem unrelated to {both}, whose follow-up periods this day falls in" in out["next_step"]["action"], all_
    assert f"naming 24 for {both}, 57 for 14060 and 25 for 17311" in all_, all_


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("code,planned", [("99214", True), ("11102", True), ("88305", False)])
def test_the_last_visit_before_the_surgery_is_named(store, ledger, tmp_path, host, code, planned):
    """A surgery decided at an earlier visit makes this one its care before surgery (the read of 24 Dec 2026, 15 visits): the page names
    the last day the practice saw the patient, and says when to let the visit go. A slide read that day is no visit."""
    refused(store, payer=HUM, mods="57", rarc="", beside=("14060", "17311"), before=[(14, code), (30, "99213")])
    run_keeps(store)
    out, all_ = step(store, ledger, tmp_path, host)
    said = "Feb 16, 2026 (" + code + ")" if planned else "Jan 31, 2026 (99213)"
    assert f"was made at this visit, not already on {said}, and a problem of its own" in out["next_step"]["action"], all_
    assert f"The same where the surgery was already planned on {said.split(' (')[0]}" in all_, all_


def test_the_letter_to_the_payer_never_raises_the_earlier_visit(store, ledger, tmp_path):
    from remitwatch import surgery_days
    refused(store, payer=HUM, mods="57", rarc="", beside=("14060", "17311"), before=[(14, "99214")])
    out, all_ = step(store, ledger, tmp_path)
    run_keeps(store)
    f = dict(store.conn.execute("SELECT * FROM findings").fetchone())
    assert json.loads(f["evidence"])["around"]["before"] == ["2026-02-16", ["99214"]]
    body = surgery_days.letter(f, None, "$99.00")["body"]
    assert "not already on Feb 16, 2026 (99214)" in all_ and "Modifier 57" in body and "Feb 16" not in body and "already" not in body, body


@pytest.mark.parametrize("gap,named", [(60, True), (61, False)])
def test_a_visit_long_before_is_not_asked_about(store, ledger, tmp_path, gap, named):
    refused(store, payer=HUM, mods="57", rarc="", beside=("14060", "17311"), before=[(gap, "99214")])
    _out, all_ = step(store, ledger, tmp_path)
    assert ("not already on" in all_) == named, all_


def test_another_patients_surgery_is_never_counted(store, ledger, tmp_path):
    refused(store, payer=HUM, mods="57", beside=("14060",))
    remit(store, trace=F.check_no(9), paid_on=dd(21), payer="HUMANA TEST", claims=[
        {"pcn": F.claim_id(9), "status": "1", "cfi": "16", "patient_id": "MEMBER-TEST-2",
         "lines": [ln("17311", 900, 300, [("CO", "45", 600)], svc=dd(0), lcn="1", allowed=300)]}])
    out, all_ = step(store, ledger, tmp_path)
    act = out["next_step"]["action"]
    assert "17311" not in all_ and "the decision for the 90-day procedure (14060) was made at this visit" in act and "appeal to Humana for modifier 57" in act, all_


def test_past_the_corrected_claims_limit_the_dispute_names_both(store, ledger, tmp_path):
    """Anthem takes a corrected claim for less long than a dispute: past it the dispute asks for 57 and 25, each with its procedure."""
    refused(store, payer=HUM, mods="57", beside=("14060", "17311"), deadline=dd(200))
    out, all_ = step(store, ledger, tmp_path, today=400)
    assert "57 for 14060 and 25 for 17311" in all_, all_
    assert "send a corrected claim with" not in out["next_step"]["action"], all_


@pytest.mark.parametrize("payer", [MED, HUM])
def test_with_25_and_57_on_the_claim_the_refusal_is_argued_as_billed(store, ledger, tmp_path, payer):
    """Everything the day calls for was on the claim: the note answers it, and each modifier is argued with its own surgery (U1)."""
    refused(store, payer=payer, mods="25,57", signal="EM_BUNDLED_MOD25", beside=("14060", "17311"))
    out, all_ = step(store, ledger, tmp_path)
    act = out["next_step"]["action"]
    # what the note has to show comes first: nobody has read it yet (29 Dec 2026)
    assert act.startswith(f"If the visit note of {states.day(dd(0))} shows that the decision for 14060 (on this bill) was made at this visit, and a problem of its own, "
                          "beside 17311 (on this bill), " + ("file a redetermination with it by" if payer == MED else "dispute the denial with it by")), all_
    assert "99213 went out with 25 and 57, so the note is what answers it" in act and "to add 25" not in all_ and "send a corrected claim" not in all_, all_
    assert "57 for 14060: that the decision" in all_ and "25 for 17311: a problem of its own" in all_, all_


@pytest.mark.parametrize("payer", [MED, HUM])
def test_a_visit_that_needs_three_modifiers_has_each_of_them_argued(store, ledger, tmp_path, payer):
    """24, 57 and 25 all on the claim, a graft's follow-up period running, a flap and a Mohs that day (U1): the item's signal knows
    one of them only, so the step names the three, each with the surgery it answers."""
    refused(store, payer=payer, mods="24,25,57", signal="EM_BUNDLED_MOD24", beside=("14060", "17311"), before=[(40, "15240")])
    out, all_ = step(store, ledger, tmp_path)
    act = out["next_step"]["action"]
    assert "the decision for 14060 (on this bill) was made at this visit" in act and "a problem unrelated to the 15240 of" in act, all_
    assert "a problem of its own, beside 17311" in act and "to add 25" not in all_ and "send a corrected claim" not in all_, all_
    assert "57 for 14060: " in all_ and "24 for the 15240 of" in all_ and "25 for 17311: " in all_, all_


@pytest.mark.parametrize("payer", [MED, HUM])
def test_past_the_last_day_to_add_one_the_dispute_says_which_the_claim_did_not_carry(store, ledger, tmp_path, payer):
    refused(store, payer=payer, mods="57", beside=("14060", "17311"), before=[(40, "15240")])
    out, all_ = step(store, ledger, tmp_path, today=390 if payer == HUM else 60)
    act = out["next_step"]["action"]
    if payer == HUM:
        assert "Dispute it with Humana" in act and "The claim did not carry 24 and 25." in all_, all_
        assert "reprocess 99213 with 24 for the 15240 of Jan 21, 2026, 57 for 14060 and 25 for 17311" in act, all_
    else:
        assert "for a reopening to add to 99213 what the note supports" in act and "24 if the note shows" in act and "25 if the note shows" in act, all_
        assert "that is what 24 and 25 are for" in all_, all_


@pytest.mark.parametrize("other,want", [(("14060",), "send a corrected claim with 57 and 25 on 99213"),
                                        ((), "Change modifier 57 to 25 on 99213")])
def test_the_57_stays_only_while_a_90_day_surgery_of_the_day_calls_for_it(store, ledger, tmp_path, other, want):
    """A visit with 57 beside a Mohs alone takes 25 in place of the 57; with a flap on the day's other bill it needs both."""
    refused(store, payer=HUM, mods="57", rarc="", signal="EM_BUNDLED_MOD57_MINOR", actionable="correct_and_resubmit", beside=("17311",), other=other)
    out, all_ = step(store, ledger, tmp_path)
    assert want in out["next_step"]["action"], all_
    assert ("naming 57 for 14060 and 25 for 17311" in all_) == bool(other), all_


def answered_again(store, ledger, tmp_path, *, mods: str | None = None, freq: str = "1", carc: str = "97") -> None:
    """A person's appeal of the item (Apr 10), and the payer's answer to it: the same claim refused again, or a claim sent
    again with other modifiers."""
    from tests.test_states import event
    event(store, "F1", "manual", at="2026-04-10T15:00:00", frm="open", to="appealed")
    store.conn.execute("UPDATE findings SET status='appealed', appealed_at='2026-04-10'")
    f = store.conn.execute("SELECT payer_name, payer_kind, modifiers FROM findings").fetchone()
    remit(store, trace=F.check_no(8), paid_on=dd(54), payer=f["payer_name"], claims=[
        {"pcn": F.claim_id(1), "status": "1", "cfi": CFI.get(f["payer_kind"], "12"), "received": dd(45), "freq": freq,
         "lines": [ln(VISIT, 210, 0, [("CO", carc, 210)], svc=dd(0), lcn="1", mods=mods or f["modifiers"], rmk=["M144"] if carc == "97" else [])]}])


@pytest.mark.parametrize("host", HOSTS)
def test_an_answer_to_earlier_work_ends_in_the_step_that_answers_it(store, ledger, tmp_path, host):
    """'Work that answer' names no step (three rows of the read): the appeal argued 57, and 25 is what is missing."""
    refused(store, payer=HUM, mods="57", beside=("14060", "17311"))
    answered_again(store, ledger, tmp_path)
    out, all_ = step(store, ledger, tmp_path, host, today=70)
    assert out["state"]["rule"] == "work_answered", out["state"]
    assert "without paying (CO-97" in out["next_step"]["action"] and "send a corrected claim with 57 and 25 on 99213" in out["next_step"]["action"], all_
    assert "work that answer" not in all_, all_


def test_a_modifier_a_later_claim_already_added_is_never_asked_for_again(store, ledger, tmp_path):
    refused(store, payer=HUM, mods="57", beside=("14060", "17311"))
    answered_again(store, ledger, tmp_path, mods="25,57", freq="7")
    out, all_ = step(store, ledger, tmp_path, today=70)
    assert "send a corrected claim with 57 and 25" not in all_ and "99213 went out with 25 and 57" in all_, all_
    assert "57 for 14060" in all_ and "25 for 17311" in all_, all_


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("payer,want", [(MED, "for a reopening to add 25 to 99213"), (HUM, "send a corrected claim with 57 and 25 on 99213")])
def test_an_unread_note_ends_in_the_same_step(store, ledger, tmp_path, host, payer, want):
    refused(store, payer=payer, mods="57", beside=("14060", "17311"))
    ar = [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), svc=SERVICE, cpt=VISIT, current=210, denial=210, status="Denied",
                   note="see scanned letter", aging=dt.date(2026, 4, 28))]
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt=VISIT, amount=210, svc=SERVICE, status="Denied"), later(posted=dt.date(2026, 4, 28))], ar_rows=ar)
    out, all_ = step(store, ledger, tmp_path, host)
    assert out["state"]["rule"] == "note_unread", out["state"]
    assert "billing note" in out["next_step"]["action"] and want in out["next_step"]["action"], all_
    assert "57 was on the claim and answers 14060" in all_, all_


# ------------------------------------------------------------------------------- what a run keeps with the item, and the letter
def a_run(store, *, payer="BLUE CROSS TEST", mods="57", day=("14060",), other=("17311",), before=(), rarc=(), refused_code=VISIT) -> dict:
    """A whole analysis over the refused visit, the day's procedures on this bill and the other one, and earlier surgeries: the item."""
    from tests import test_ema_wiring as W
    paid = lambda c, n: (dd(n), c, 900, 300, [("CO", "45", 600)], {"allowed_cents": 30000})      # noqa: E731
    bill = lambda n, lines: {"pcn": F.claim_id(n), "lines": lines}      # noqa: E731
    W.remit(store, trace=F.check_no(1), paid_on=dd(20), payer=payer, claims=[bill(1, [
        (dd(0), refused_code, 210, 0, [("CO", "97", 210)], {"modifiers": json.dumps(mods.split(","))} if mods else {}), *[paid(c, 0) for c in day]])])
    lk = store.conn.execute("SELECT line_key, claim_key, transaction_key FROM lines WHERE procedure_code=?", (refused_code,)).fetchone()
    for code in rarc:
        store.conn.execute("INSERT INTO remarks (transaction_key, claim_key, line_key, level, qualifier, code) VALUES (?,?,?,'line','HE',?)", (lk[2], lk[1], lk[0], code))
    if other:
        W.remit(store, trace=F.check_no(2), paid_on=dd(21), payer=payer, claims=[bill(2, [paid(c, 0) for c in other])])
    for k, (n, c) in enumerate(before, 3):
        W.remit(store, trace=F.check_no(k), paid_on=dd(20 - n), payer=payer, claims=[bill(k, [paid(c, -n)])])
    W.run(store, today=dd(60))
    return W.one(store, "procedure_code=? AND category IN ('denial','bundling')", refused_code)


def test_a_run_keeps_the_surgeries_with_the_item_for_its_row_its_letter_and_the_copy(store, tmp_path):
    f = a_run(store)
    kept = states._ev(f)["around"]
    assert [x[0] for x in kept["day"]] == ["14060", "17311"] and [x[2] for x in kept["day"]] == [1, 0] and kept["mods"] == ["57"], kept
    row = answer_steps.one_line(f, dd(60))
    assert row and "send a corrected claim with 57 and 25 on 99213" in row and "17311 (on the day's other bill" in row, row
    server = story.explain(store.conn, f["finding_id"], today=dd(60))["next_step"]
    from tests.test_story import dashboard_copy
    mem = dashboard_copy(store, tmp_path)
    try:
        copy = story.explain(mem.conn, f["finding_id"], today=dd(60))["next_step"]
    finally:
        mem.close()
    assert (copy["action"], copy["steps"]) == (server["action"], server["steps"])
    pack = appeals.build_packet({"finding": dict(f, evidence=states._ev(f)), "remit": {}, "claim": {}, "lines": []})
    letter = pack["letter"]
    assert "Modifier 57, for 14060:" in letter and "Modifier 25, for 17311:" in letter and "25 was left off" in letter, letter
    assert "reprocess CPT 99213 with modifiers 57 and 25" in letter, letter
    store.conn.rollback()
    # a second run with nothing new keeps the same, and a visit no surgery stands beside keeps nothing
    from tests import test_ema_wiring as W
    W.run(store, today=dd(61))
    assert states._ev(W.one(store, "finding_id=?", f["finding_id"]))["around"] == kept


def test_the_letter_of_one_modifier_on_the_claim_stays_its_signals_own(store):
    f = a_run(store, mods="25", day=("17311",), other=())
    letter = appeals.build_packet({"finding": dict(f, evidence=states._ev(f)), "remit": {}, "claim": {}, "lines": []})["letter"]
    assert "Modifier 25 identifies a significant, separately identifiable" in letter and "Modifier 57" not in letter, letter


# ------------------------------------------------------------------ a visit the surgery's payment holds, beside a note nobody has read
CARE = {"package": {"why": "after", "own": True, "closes": "care", "visit": ["Z48.817"], "other": [], "before": None, "needs": ["24"],
                    "of": [{"code": "14060", "date": dd(-6), "global_days": 90, "claim": None, "dx": ["C44.311"]}]}}
DECIDED = {"package": {"why": "same_day", "own": True, "closes": "decision", "visit": ["B07.9"], "other": [], "before": None, "needs": ["25"],
                       "of": [{"code": "17110", "date": dd(0), "global_days": 10, "claim": None, "dx": ["B07.9"]}]}}
# what the claim's own words leave to the note: nothing here closes the visit
ASKED = {"the surgery's cancer alone": {"package": dict(CARE["package"], closes="", visit=["C44.311"])},
         "a biopsy came first": {"preop": {"date": dd(-21), "kind": "biopsy", "codes": ["11102"], "days_before": 21}}}


def _noted(store, ledger, tmp_path, *, note=None, follow=None) -> None:
    ar = [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), svc=SERVICE, cpt=VISIT, current=210, denial=210, status="Denied",
                   note=note, aging=dt.date(2026, 4, 28), follow=follow)]
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt=VISIT, amount=210, svc=SERVICE, status="Denied"), later(posted=dt.date(2026, 4, 28))], ar_rows=ar)


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("evidence", [CARE, DECIDED], ids=["its follow-up care", "the decision for a small procedure"])
@pytest.mark.parametrize("note,follow", [("see scanned letter", None), (None, dt.date(2026, 4, 29)), ("see scanned letter", dt.date(2026, 4, 29))],
                         ids=["an unread note", "a follow-up day that passed", "both"])
def test_a_visit_the_surgerys_payment_holds_is_closed_beside_an_unread_note(store, ledger, tmp_path, host, evidence, note, follow):
    """Nothing is owed for it whatever the note says, and nothing went out for a passed follow-up day to be about (the hand read of 24 Dec
    2026: four such visits stood on the list as "read the note first"). The note stays beside the proof."""
    refused(store, mods="57", beside=("14060",), evidence=evidence)
    _noted(store, ledger, tmp_path, note=note, follow=follow)
    out, all_ = step(store, ledger, tmp_path, host)
    assert (out["state"]["work_state"], out["state"]["rule"]) == ("done", "surgery_package"), out["state"]
    f = dict(zip([c[1] for c in store.conn.execute("PRAGMA table_info(findings)")], store.conn.execute("SELECT * FROM findings").fetchone()))
    st = states.state_of(store.conn, f, today=dd(60))
    kinds = {e["kind"] for e in st["evidence"]}
    assert kinds >= {"proof"} | ({"note"} if note else set()) | ({"follow_up"} if follow else set()), st["evidence"]
    assert "press Started" in st["state_basis"], st


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("evidence", list(ASKED.values()), ids=list(ASKED))
@pytest.mark.parametrize("note,follow,rule", [(None, None, "open"), ("see scanned letter", None, "note_unread")], ids=["no note", "an unread note"])
def test_a_visit_only_the_note_can_give_to_the_surgery_stays_on_the_list(store, ledger, tmp_path, host, evidence, note, follow, rule):
    """The claim names only what the surgery treated, or a biopsy came first: neither says the payer owes nothing (30 Dec 2026)."""
    refused(store, mods="57", beside=("14060",), evidence=evidence)
    _noted(store, ledger, tmp_path, note=note, follow=follow)
    out, all_ = step(store, ledger, tmp_path, host)
    assert (out["state"]["work_state"], out["state"]["rule"]) == ("work_now", rule), out["state"]
    assert "nothing is owed" not in str(out["state"]).lower() and "press Started" not in str(out["state"]), out["state"]


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("evidence", [CARE, DECIDED], ids=["its follow-up care", "the decision for a small procedure"])
@pytest.mark.parametrize("why", ["a follow-up day still ahead", "a person put it back"])
def test_a_person_at_work_on_it_keeps_it_open(store, ledger, tmp_path, host, evidence, why):
    """A follow-up day a person set in EMA is waited for; and one a person put back to To do has its note read first."""
    refused(store, mods="57", beside=("14060",), evidence=evidence)
    ahead = why.startswith("a follow-up")
    _noted(store, ledger, tmp_path, note="see scanned letter", follow=dt.date(2026, 5, 20) if ahead else None)
    if not ahead:
        fid = store.conn.execute("SELECT finding_id FROM findings").fetchone()[0]
        store.conn.execute("INSERT INTO finding_events (finding_id, at, kind, from_status, to_status, actor) VALUES (?, ?, 'manual', 'dismissed', 'open', 'Biller One')",
                           (fid, dd(58) + "T12:00:00"))
        store.conn.commit()
    out, all_ = step(store, ledger, tmp_path, host)
    assert out["state"]["work_state"] != "done", out["state"]
    assert out["state"]["rule"] == ("ema_follow_up" if ahead else "note_unread"), out["state"]


# ------------------------------------------------------------------------------------- a claim whose modifiers are on no file here
@pytest.mark.parametrize("mods,says,never", [
    (None, "If EMA shows the claim did not carry 25, ask for 99213 with it", "The claim did not carry"),
    (set(), "The claim did not carry 25: ask for 99213 with it", "If EMA shows"),
])
def test_what_a_claim_lacked_is_only_said_where_the_claim_is_on_file(mods, says, never):
    """A refusal EMA alone holds, past the plan's own limit for a corrected claim: the page said "the claim did not carry 25" beside "what it went
    out with is not on file here" (the second comparison with the hand read, 24 Dec 2026)."""
    f = dict(finding_id="F1", signal="EMA_DENIED", category="bundling", actionable="appeal", carc="97", carc_group="CO", rarc=None, procedure_code=VISIT,
             billed_code=VISIT, service_date=dd(0), payment_date=dd(20), appeal_deadline=dd(200), deadline_basis="the plan's window to dispute",
             evidence="{}", expected_cents=9900, shortfall_cents=9900, charge_cents=21000, **HUM)
    around = dict(day=[{"code": PROCEDURE, "days": 10, "here": True, "bill": None, "date": dd(0)}], next=[], earlier=[], before={}, mods=mods)
    got = surgery_days._visit(f, dict(item=f, around=around, r835=dict(rows=[], bill_rows=[]), ema=dict(lines=[], pays=[], reasons=[]), s837=[]), dd(400))
    assert got["do"].startswith("If the visit note of ") and "dispute the denial by " in got["do"], got["do"]
    assert says in got["do"] and never not in got["do"], got["do"]


# ------------------------------------------------------------------- the patient under two member numbers
@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("number, first, found", [("the first answer's", "ALPHA", True), ("nobody's", "ALPHA", False), ("the first answer's", "BETA", False)])
def test_a_surgery_filed_under_the_patients_former_member_number_is_the_patients(store, ledger, tmp_path, host, number, first, found):
    """The plan paid the visit, then took the payment back and refused it under a new member number (a row of the hand read of 29 Dec 2026).
    The repair of nine days before stands under the old number, and the page said none was on file. Our claim's own first answer
    names the old number, so the repair is this patient's; a relative's under the same number is not."""
    refused(store, payer=ANT, rarc="", signal="CLAIM_DENIED_UNPAID", before=[(9, "12032")], evidence={
        "unpaid": [[VISIT, dd(0)]], "codes": [VISIT], "refused_lines": [[VISIT, dd(0), "", "CO", "97", [], 21000]]})
    c = store.conn
    mine = c.execute("SELECT claim_key FROM findings WHERE finding_id='F1'").fetchone()[0]
    c.execute("UPDATE claims SET patient_id = 'MEMBER-TEST-NEW' WHERE claim_key = ?", (mine,))
    c.execute("UPDATE findings SET line_key = NULL, procedure_code = NULL, modifiers = NULL")
    for k, on, status, sign, member in ((20, 10, "1", 1, "MEMBER-TEST-1" if number == "the first answer's" else "MEMBER-TEST-NEW"),
                                        (21, 20, "22", -1, "MEMBER-TEST-NEW")):
        remit(store, trace=F.check_no(k), paid_on=dd(on), payer=ANT["payer_name"], claims=[
            {"pcn": F.claim_id(1), "status": status, "cfi": "12", "patient_id": member,
             "lines": [ln(VISIT, 210 * sign, 51 * sign, [("CO", "45", 159 * sign)], svc=dd(0), lcn="1", allowed=51 * sign)]}])
    c.execute("UPDATE claims SET patient_first = ? WHERE patient_control_number = ?", (first, F.claim_id(3)))
    c.commit()
    run_keeps(store)
    out, all_ = step(store, ledger, tmp_path, host)
    assert ("12032" in all_ and "24" in all_) is found, (found, all_)
    assert ("is on file here" in all_) is not found, all_


# ------------------------------------------------------ past the appeal's last day, inside the limit for a corrected claim: what the claim can still change
@pytest.mark.parametrize("mods,beside,before,adds", [
    ("24,57", ("15260", "17311"), [(14, "14040")], "25"), ("57", ("15260", "17311"), [(14, "14040")], "24 and 25"), ("24,25,57", ("15260", "17311"), [(14, "14040")], None),
    ("25", ("17000",), [], None)])
def test_a_corrected_claim_adds_the_modifier_the_day_calls_for_and_the_visit_lacked(store, mods, beside, before, adds):
    """A visit with 24 and 57 on it, refused on the day of a graft and a Mohs layer: the claim can still go with 25 for the Mohs, and the step
    spoke of the graft's diagnosis alone (the reading of 24 Dec 2026, $127.80). A visit that carried every modifier keeps its step."""
    signal = "EM_BUNDLED_MOD25" if mods == "25" else "EM_BUNDLED_MOD57_MAJOR"
    refused(store, "99214", payer=ANT, mods=mods, rarc="", beside=beside, before=before, signal=signal)
    run_keeps(store)
    store.conn.row_factory = sqlite3.Row
    f = dict(store.conn.execute("SELECT * FROM findings").fetchone())
    fx = states.facts_of(store.conn, [f], today=dd(300))[f["finding_id"]]
    said = story._corrected_change(f, fx)
    assert said.startswith(f"Read the visit note of {day(dd(0))}. If it "), said
    if adds:
        assert f", add {adds} to 99214: the claim went out without " in said and "a problem of its own, beside 17311 (on this bill)" in said, said
        assert said.endswith("; if not, a corrected claim changes nothing: let it go") and "diagnosis to 99214" not in said, said
    else:
        assert "point it there" in said and "went out without" not in said, said
