"""
A refusal a modifier answers: the surgeries on file name the modifier (remitwatch/surgery_days.modifier_for).

The read of every claim (24 Dec 2026) compared the page's step with the one written by hand. Where the payer said that a modifier was
missing, wrong or did not go with the code, the page listed "the usual ones" beside a flap or an earlier surgery it had on file, said
that 79 was right on days no follow-up period was running, asked why a payment was taken back where a missing 24, 25 or 79 explains it,
and told a follow-up to "send it again" as it was. Invented data only.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import surgery_days
from tests import ema_fixtures as F
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import SVC, charge, item, later, line_key, ln, load, pay, remit
from tests.test_step_by_answer import HOSTS, HUM, MED, dd
from tests.test_story import _env, denied, ledger  # noqa: F401  (fixtures, as the suite imports them)
from tests.test_surgery_days import refused, run_keeps, step

D = dt.date
MISSING = dict(signal="DENIED_MISSING_MODIFIER", category="denial", actionable="correct_and_resubmit", carc="16")


# ------------------------------------------------------------------------- a modifier missing or wrong (N822, N823)
@pytest.mark.parametrize("host", HOSTS)
def test_a_visit_with_25_beside_a_flap_lacks_57(store, ledger, tmp_path, host):
    """The remark says only that a modifier is missing. The flap on the day's other bill says which: 57 beside the 25 the visit carried."""
    refused(store, payer=HUM, mods="25", rarc="N822", beside=("17311",), other=("14060",), before=[(30, "99212")], **MISSING)
    run_keeps(store)
    out, all_ = step(store, ledger, tmp_path, host)
    act = out["next_step"]["action"]
    assert "dd 57 to 99213 if the note shows that the decision for 14060 (on the day's other bill" in act, all_
    assert "was made at this visit, not already on Jan 31, 2026 (99212), then send a corrected claim" in act and "a modifier is missing (N822)" in act, all_
    assert "The usual ones" not in all_ and "frequency 7" in all_, all_


@pytest.mark.parametrize("host", HOSTS)
def test_a_visit_that_lacks_two_names_both(store, ledger, tmp_path, host):
    refused(store, payer=HUM, mods=None, rarc="N822", beside=("17311", "14060"), **MISSING)
    out, all_ = step(store, ledger, tmp_path, host)
    act = out["next_step"]["action"]
    assert "add to 99213 what the note supports" in act.lower() and "57 if the note shows" in act and "25 if the note shows" in act, all_


@pytest.mark.parametrize("host", HOSTS)
def test_a_visit_that_carried_all_the_day_calls_for_is_not_told_to_add_one(store, ledger, tmp_path, host):
    refused(store, payer=HUM, mods="25,57", rarc="N823", beside=("17311", "14060"), **MISSING)
    out, all_ = step(store, ledger, tmp_path, host)
    assert "add 57" not in all_.lower() and "add 25" not in all_.lower(), all_


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("mods,want,never", [
    (None, "add 79 to 14001 if the note shows it had nothing to do with the 14041 of Feb 16, 2026, whose follow-up period this day falls in, or 58", "change 79"),
    ("79", "change 79 on 14001 to 58 if the note shows it was planned at the 14041 of Feb 16, 2026, whose follow-up period this day falls in", "add 79"),
    ("58", "change 58 on 14001 to 79 if the note shows it had nothing to do with the 14041 of Feb 16, 2026", "add 79"),
])
def test_a_procedure_in_an_earlier_surgerys_period_names_that_surgery(store, ledger, tmp_path, host, mods, want, never):
    refused(store, "14001", payer=HUM, mods=mods, rarc="N823", before=[(14, "14041")], **MISSING)
    run_keeps(store)
    out, all_ = step(store, ledger, tmp_path, host)
    assert want in out["next_step"]["action"][0].lower() + out["next_step"]["action"][1:] and never not in all_, all_
    assert "let it go" in all_ and "send a corrected claim" in all_, all_


def test_with_no_surgery_around_the_remark_keeps_its_usual_words(store, ledger, tmp_path):
    refused(store, "17000", payer=HUM, rarc="N822", **MISSING)
    out, all_ = step(store, ledger, tmp_path)
    assert "79" not in out["next_step"]["action"] or "whose follow-up period" not in all_, all_
    assert surgery_days.modifier_for(dict(store.conn.execute("SELECT * FROM findings").fetchone()), None) is None


@pytest.mark.parametrize("mods,side", [(None, True), ("59", True), ("RT", False), ("LT,59", False), ("50", False)])
def test_an_excision_of_an_arm_or_leg_with_no_side_is_asked_for_its_side(store, ledger, tmp_path, mods, side):
    """Three excisions of a growth under the skin went out with no side; 59 was asked for on each. 59 belongs on the second line of one
    code only."""
    refused(store, "25075", payer=HUM, mods=mods, rarc="N822", beside=("27327",), **MISSING)
    out, all_ = step(store, ledger, tmp_path)
    assert ("dd RT or LT to 25075, for the side the note records" in out["next_step"]["action"]) == side, all_
    if side:
        assert "59 or XS too, on the second line" in all_ and "on the one claim" in all_, all_


# ------------------------------------------------------------------------- 79 refused as not going with the code (CO-4)
CO4 = dict(signal="DENIED_CODING", category="denial", actionable="correct_and_resubmit", carc="4", rarc="")


@pytest.mark.parametrize("host", HOSTS)
def test_79_names_the_surgery_whose_period_it_answers(store, ledger, tmp_path, host):
    refused(store, payer=HUM, code="17000", mods="79", before=[(21, "14041"), (43, "14040")], **CO4)
    run_keeps(store)
    out, all_ = step(store, ledger, tmp_path, host)
    act = out["next_step"]["action"]
    assert act.startswith("Check who did the 14041 of Feb 9, 2026 and the 14040 of Jan 18, 2026, whose follow-up period Mar 2, 2026 falls in"), all_
    assert "Not of that specialty: send 17000 without 79" in act and "The same surgeon, or one of the same group and specialty: 79 is right" in all_, all_


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("before", [(), ((95, "14040"),), ((12, "17311"),)])
def test_79_with_no_period_running_is_taken_off(store, ledger, tmp_path, host, before):
    """No surgery on file, one 95 days before, or a Mohs alone (no follow-up period): 79 answers nothing."""
    refused(store, payer=HUM, code="17000", mods="79", beside=("11102",), before=list(before), **CO4)
    run_keeps(store)
    out, all_ = step(store, ledger, tmp_path, host)
    act = out["next_step"]["action"]
    assert act.startswith("Look in the chart for an earlier surgery whose follow-up period Mar 2, 2026 falls in: none is on file here"), all_
    assert "send 17000 without 79 (with 59 or XS instead, if the note shows another lesion or site than the day's 11102)" in act, all_
    assert "Modifier 79 is right" not in all_, all_


# ------------------------------------------------------------------------- a payment taken back that a modifier explains
def taken_back(store, code, carc, *, payer, mods=None, beside=(), before=(), **kw):
    """Paid on day 20, taken back on day 60 and refused that day."""
    cfi = "MB" if payer["payer_kind"] == "medicare" else "16"
    one = {"pcn": F.claim_id(1), "cfi": cfi, "received": dd(5), "pccn": "PCN-A"}
    remit(store, trace=F.check_no(11), paid_on=dd(20), payer=payer["payer_name"], claims=[
        dict(one, status="1", lines=[ln(code, 210, 90, [("CO", "45", 120)], svc=dd(0), lcn="1", mods=mods, allowed=90)])])
    remit(store, trace=F.check_no(12), paid_on=dd(60), payer=payer["payer_name"], claims=[
        dict(one, status="22", lines=[ln(code, -210, -90, [("CO", "45", -120)], svc=dd(0), lcn="1", mods=mods)])])
    for k, (n, c) in enumerate(before, 3):
        remit(store, trace=F.check_no(k), paid_on=dd(20 - n), payer=payer["payer_name"], claims=[
            {"pcn": F.claim_id(k), "status": "1", "cfi": cfi, "received": dd(5 - n),
             "lines": [ln(c, 900, 300, [("CO", "45", 600)], svc=dd(-n), lcn="1", allowed=300)]}])
    tk = remit(store, trace=F.check_no(1), paid_on=dd(60), payer=payer["payer_name"], claims=[
        dict(one, status="1", lines=[ln(code, 210, 0, [("CO", carc, 210)], svc=dd(0), lcn="1", mods=mods)] + [
            ln(c, 900, 300, [("CO", "45", 600)], svc=dd(0), lcn=str(i), allowed=300) for i, c in enumerate(beside, 2)])])
    item(store, category="denial", carc=carc, carc_group="CO", title="Refused", procedure_code=code, billed_code=code, modifiers=mods, charge_cents=21000,
         expected_cents=9000, shortfall_cents=9000, payment_date=dd(60), service_date=dd(0), appeal_deadline=dd(185 if cfi == "MB" else 240),
         line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk, evidence={"same_day_codes": sorted(beside)}, **payer, **kw)


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("code,before,want", [
    ("11606", "11602", "Add 79 to 11606 if the note shows it had nothing to do with the 11602 of Feb 23, 2026"),
    ("99212", "15260", "Add 24 to 99212 if the note shows a problem unrelated to the 15260 of Feb 23, 2026"),
])
def test_a_takeback_an_earlier_surgery_explains_leads_with_its_modifier(store, ledger, tmp_path, host, code, before, want):
    taken_back(store, code, "B15", payer=MED, before=[(7, before)], signal="DENIED_MISSING_PRIMARY", actionable="review",
               deadline_basis="Medicare redetermination, 120 days after the remittance")
    run_keeps(store)
    out, all_ = step(store, ledger, tmp_path, host, today=80)
    act = out["next_step"]["action"]
    assert act.startswith(want) and "for a reopening" in act and "took the payment back on May 1, 2026" in act, all_
    assert "The line was right as it was billed: file a redetermination" in all_ and "Look for" not in all_, all_
    assert "post the takeback in EMA" in all_, all_


def test_a_takeback_no_surgery_explains_is_still_asked_about(store, ledger, tmp_path):
    taken_back(store, "11606", "B15", payer=MED, signal="DENIED_MISSING_PRIMARY", actionable="review")
    out, all_ = step(store, ledger, tmp_path, today=80)
    assert out["next_step"]["action"].startswith("Ask Medicare KY (CGS J15) why it took its payment back"), all_


# ------------------------------------------------------------------------- a visit priced at nothing beside a surgery (CO-45)
@pytest.mark.parametrize("host", HOSTS)
def test_a_visit_priced_at_nothing_beside_a_graft_may_be_counted_in_it(store, ledger, tmp_path, host):
    refused(store, payer=HUM, carc="45", rarc="", mods="57", signal="DENIED_OTHER", category="denial", actionable="review", beside=("15260", "17311"))
    out, all_ = step(store, ledger, tmp_path, host)
    act = out["next_step"]["action"]
    assert act.startswith("If the visit note of ") and "25 " in act or act.startswith("Read the visit note of ") and "25 if the note shows" in act, act
    assert "99213 went out with 57" in act and "57 was on the claim and answers 15260" in all_, all_
    assert "took the whole charge as the contract's reduction (CO-45), allowed nothing and gave no other reason" in act, act
    # whether a rate is loaded is asked after the note, not before it
    assert "Humana says it counted the visit in nothing, and has no rate for 99213: ask it to price the visit by its fee schedule" in all_, all_
    assert "Ask Humana to price 99213" not in act, act


def test_a_procedure_priced_at_nothing_is_only_asked_for_its_price(store, ledger, tmp_path):
    refused(store, "17000", payer=HUM, carc="45", rarc="", signal="DENIED_OTHER", category="denial", actionable="review", beside=("15260", "17311"))
    out, all_ = step(store, ledger, tmp_path)
    assert out["next_step"]["action"].startswith("Ask Humana to price 17000") and "counted the visit" not in all_, all_


# ------------------------------------------------------------------------- the title of a visit with 57 beside a small procedure
@pytest.mark.parametrize("beside,mods,title", [
    (("14060", "17311"), "57", "99213 refused beside the day's surgeries: 57 stays for 14060, 25 is missing"),
    (("14060", "17311"), "25,57", "99213 refused beside the day's surgeries: 57 stays for 14060"),
    (("17311",), "57", "Refused"),
])
def test_the_title_keeps_a_57_a_flap_of_the_day_calls_for(store, beside, mods, title):
    """Detection titles the item from its own claim: "57 is wrong, use 25", beside a flap the 57 belongs to."""
    refused(store, payer=HUM, mods=mods, rarc="", signal="EM_BUNDLED_MOD57_MINOR", actionable="correct_and_resubmit", beside=beside)
    from types import SimpleNamespace
    f = dict(zip([c[1] for c in store.conn.execute("PRAGMA table_info(findings)")], store.conn.execute("SELECT * FROM findings").fetchone()))
    surgery_days.keep(SimpleNamespace(conn=store.conn, findings={f["finding_id"]: f}))
    assert f["title"] == title and json.loads(f["evidence"])["around"], f["title"]


# ------------------------------------------------------------------------- a follow-up whose claim was never fixed
@pytest.mark.parametrize("carc,signal,kind,fallback", [
    ("50", "DENIED_MEDICAL_NECESSITY", "appeal", "dispute the denial by Dec 31, 2027"),
    ("16", "DENIED_MISSING_INFO", "correct_and_resubmit", None),
])
def test_a_follow_up_on_a_refusal_ends_with_the_refusals_own_work(store, ledger, tmp_path, carc, signal, kind, fallback):
    """EMA's follow-up day passed. If nothing was sent, the refusal's own work is due: the same claim again would be refused again."""
    from remitwatch import story
    tk = denied(store, reason=("CO", carc))
    item(store, signal=signal, carc=carc, actionable=kind, line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    ar = [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), svc=SVC, cpt="99213", current=150, denial=150, status="Denied",
                   follow=D(2026, 5, 20), aging=D(2026, 4, 28))]
    load(store, ledger, tmp_path, [charge(F.link_no(1), status="Denied"), pay(F.link_no(1), F.check_no(1), 0, status="Denied"),
                                   later(posted=D(2026, 5, 21))], ar_rows=ar)
    out = story.explain(store.conn, "F1", ledger=ledger, today="2026-05-25")
    assert out["state"]["rule"] == "follow_up_due", out["state"]
    act, steps = out["next_step"]["action"], " ".join(out["next_step"]["steps"])
    assert "If the notes show that nothing was sent, or Anthem / BCBS has nothing on file, " in act, act
    assert fallback is None or act.endswith(fallback + "."), act
    assert "send it again now" not in act.lower() + steps.lower(), (act, steps)


def test_a_follow_up_whose_own_work_depends_on_the_note_says_if_once(store, ledger, tmp_path):
    """"If the notes show that nothing was sent, or Medicare has nothing on file, if the visit note shows ...": the two conditions are one sentence."""
    from remitwatch import story
    refused(store, payer=MED, mods="57", beside=("14060", "17311"))
    ar = [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), svc=D.fromisoformat(dd(0)), cpt="99213", current=210, denial=210, status="Denied",
                   follow=D.fromisoformat(dd(40)), aging=D.fromisoformat(dd(20)))]
    load(store, ledger, tmp_path, [charge(F.link_no(1), status="Denied", svc=D.fromisoformat(dd(0)), amount=210),
                                   later(posted=D.fromisoformat(dd(50)))], ar_rows=ar)
    out = story.explain(store.conn, "F1", ledger=ledger, today=dd(60))
    assert out["state"]["rule"] == "follow_up_due", out["state"]
    act = out["next_step"]["action"]
    assert "If the notes show that nothing was sent, or Medicare KY (CGS J15) has nothing on file, and the visit note of " in act, act
    assert "shows that the decision for 14060 (on this bill) was made at this visit" in act and ", if the " not in act, act
