"""
A refused claim sent again unchanged fixes nothing, and the bill to the patient's second plan is no resend of it.

The owner had every item of the billers' list read by hand (24 Dec 2026). A visit refused inside a surgery's payment, or a
procedure refused as part of another, had been sent again as an original with the same codes, modifiers and units; months
later the item said "Follow up: ask whether it was received". The payer had answered that claim already. And where the
patient's two plans were one company's, the claim to the second plan for the share the first had left was read as the
refused claim sent again, waited for, and its answer worked as the answer to the refusal.

Now (states.resend_unchanged, copy_fixes_nothing, refused_first):
- a refusal whose fix shows on the claim's lines (a modifier, the units) or that takes a dispute is worked itself once the
  payer's usual time passed, with the two claim files as proof and one line that says not to call about the copy;
- the same where the payer's only answer to the claim sent again was "duplicate";
- a corrected claim, a changed line and a refusal that asks for something the claim files do not keep by line (a diagnosis,
  a drug's number) keep their follow-up;
- a claim that gives the same company a later place (SBR01 S or T) is no resend of a claim it refused as the first payer,
  unless the refusal says the claim is another payer's.
Invented data only, on the file store and the compact image.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import states, story, x12_837
from tests import ema_fixtures as F
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import D, charge, item, later, ledger, line_key, ln, load, pay, remit  # noqa: F401

DAY = D(2026, 2, 9)
PLAN = "BIGCO HEALTH"
VISIT = (("99213", "", 1), ("17311", "", 1))


def dd(n: int) -> str:
    return (DAY + dt.timedelta(days=n)).isoformat()


TODAY = dd(170)


def _send(s, day: str, *, freq: str = "1", lines=VISIT, resp: str = "P", payer: str = PLAN, pid: str = "BIG01", sub: int = 1) -> None:
    x12_837.ensure_schema(s.conn)
    key = f"K837-{day}-{freq}-{resp}"
    s.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, payer_name, payer_id, "
                   "payer_resp, read_version) VALUES (?,?,?,?,?,?,?,?)", (key, F.claim_id(1, sub=sub), day, freq, payer, pid, resp, x12_837.READ_VERSION))
    for i, (code, mods, units) in enumerate(lines):
        s.conn.execute("INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, modifiers, "
                       "service_date, units) VALUES (?,?,?,?,?,?,?,?)", (f"{key}-{i}", key, F.claim_id(1, sub=sub), i + 1, code, mods or None,
                                                                         DAY.isoformat(), units))
    s.conn.commit()


def _world(s, ledger, tmp_path, *, again: dict | None = None, signal: str = "EM_BUNDLED_MOD25", carc: str = "97", rarc: str | None = "M144",
           answers: list | None = None, ar: list | None = None) -> None:
    """The claim went on day 8; the plan answered on day 20 (the visit CO-{carc}, the surgery paid); it went again on day 40
    (`again`: how that one looked); answers: what the plan answered since [(day, reasons, paid)]."""
    _send(s, dd(8))
    _send(s, dd(40), **(again or {}))
    ans, tk = dd(20), None
    for n, (when, adj, paid) in enumerate([(ans, [("CO", carc, 180)], 0)] + list(answers or [])):
        got = remit(s, trace=F.check_no(1 + n), paid_on=when, payer=PLAN,
                    claims=[{"pcn": F.claim_id(1), "cfi": "12", "received": dd(8) if n == 0 else dd(40),
                             "lines": [ln("99213", 180, paid, adj, svc=DAY.isoformat(), lcn="1")]
                             + ([ln("17311", 900, 700, [("CO", "45", 200)], svc=DAY.isoformat(), lcn="2")] if n == 0 else [])}])
        tk = tk or got
    item(s, signal=signal, category="denial", carc=carc, rarc=rarc, actionable="appeal", procedure_code="99213", billed_code="99213",
         charge_cents=18000, expected_cents=9100, shortfall_cents=9100, payment_date=ans, service_date=DAY.isoformat(),
         payer_name=PLAN, payer_group="Bigco Health", payer_kind="commercial", appeal_deadline=dd(400), deadline_basis="Bigco Health: 365 days",
         evidence={"carc_group": "CO"}, line_key=line_key(s, tk), claim_key=f"{tk}-0", transaction_key=tk)
    load(s, ledger, tmp_path, [charge(F.link_no(1), cpt="99213", amount=180, svc=DAY, status="Denied", primary="Bigco Test", payer="Bigco Test"),
                               pay(F.link_no(1), F.check_no(1), 0, cpt="99213", svc=DAY, posted=D(2026, 3, 3), payer="Bigco Test", reason=f"CO-{carc}"),
                               later(posted=D(2026, 7, 20))], ar)


def _state(s, today: str = TODAY) -> dict:
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    return states.state_of(s.conn, f, today=today)


KINDS = [("EM_BUNDLED_MOD25", "97", "M144"), ("EM_BUNDLED_MOD57_MAJOR", "97", None), ("PROCEDURE_BUNDLED", "97", None),
         ("DENIED_MISSING_MODIFIER", "16", "N822"), ("DENIED_MISSING_INFO", "16", "N362"), ("DENIED_CODING", "4", None),
         ("DENIED_DUPLICATE_UNPAID", "18", None), ("CLAIM_DENIED_UNPAID", "236", None)]


@pytest.mark.parametrize("signal,carc,rarc", KINDS)
def test_the_same_claim_sent_again_is_no_fix_the_refusal_itself_is_the_work(store, ledger, tmp_path, signal, carc, rarc):
    _world(store, ledger, tmp_path, signal=signal, carc=carc, rarc=rarc)
    x = _state(store)
    assert (x["work_state"], x["rule"]) == ("work_now", states.RESEND_UNCHANGED_RULE), (x["rule"], x["state_basis"])
    assert x["appeal_block"] != "call" or signal == "DENIED_DUPLICATE_UNPAID", x["appeal_block"]     # (its own work is a call)
    assert "same codes, modifiers and units, so it fixes nothing: work the refusal itself" in x["state_basis"], x["state_basis"]
    row = next(r for r in x["evidence"] if r["source"] == "837" and r["kind"] == "sends")
    assert row["date"] == dd(40) and "as an original with the same codes, modifiers and units" in row["text"], row


def test_it_waits_while_the_payers_usual_time_runs(store, ledger, tmp_path):
    _world(store, ledger, tmp_path)
    x = _state(store, today=dd(45))
    assert (x["work_state"], x["rule"]) == ("waiting", "work_waiting"), (x["rule"], x["state_basis"])


@pytest.mark.parametrize("case", ["corrected", "modifier added", "fewer units", "a line left out", "diagnosis", "coverage"])
def test_a_claim_that_may_carry_the_fix_keeps_its_follow_up(store, ledger, tmp_path, case):
    kw = {"corrected": dict(again={"freq": "7"}), "modifier added": dict(again={"lines": (("99213", "25", 1), ("17311", "", 1))}),
          "fewer units": dict(again={"lines": (("99213", "", 1), ("17311", "", 2))}), "a line left out": dict(again={"lines": VISIT[:1]}),
          "diagnosis": dict(signal="DENIED_MISSING_INFO", carc="16", rarc="M76"), "coverage": dict(signal="DENIED_NONCOVERED", carc="96", rarc="N115")}[case]
    _world(store, ledger, tmp_path, **kw)
    x = _state(store)
    assert x["rule"] == "follow_up_due", (case, x["rule"], x["state_basis"])


@pytest.mark.parametrize("freq", ["1", "7"])
def test_the_copy_refused_as_a_duplicate_leaves_the_first_refusal_to_work(store, ledger, tmp_path, freq):
    """The payer did answer: "duplicate". Nothing better came by its usual day, so no call is due."""
    _world(store, ledger, tmp_path, again={"freq": freq}, signal="DENIED_MISSING_INFO", carc="16", rarc="M76",
           answers=[(dd(60), [("CO", "18", 180)], 0)])
    x = _state(store)
    assert (x["work_state"], x["rule"]) == ("work_now", states.RESEND_UNCHANGED_RULE), (x["rule"], x["state_basis"])
    assert "refused it as a duplicate on" in x["state_basis"] and "its first refusal stands" in x["state_basis"], x["state_basis"]
    assert any(r["kind"] == "answer" and r["date"] == dd(60) for r in x["evidence"]), x["evidence"]
    assert "no answer" not in x["state_basis"], x["state_basis"]


def test_a_duplicate_refusal_still_waits_for_the_claims_own_answer_until_the_payers_day(store, ledger, tmp_path):
    _world(store, ledger, tmp_path, again={"freq": "7"}, answers=[(dd(44), [("CO", "18", 180)], 0)])
    x = _state(store, today=dd(47))
    assert (x["work_state"], x["rule"]) == ("waiting", "work_waiting"), (x["rule"], x["state_basis"])


# ------------------------------------------------------------------ the claim sent again was rejected before the payer took it in
FIX = dict(signal="DENIED_MISSING_INFO", carc="16", rarc="M76", again={"freq": "7"})        # a diagnosis: no claim file on file shows it


def _ar(status: str = "Rejected", as_of: int = 90, coverage: str = "Primary") -> list[dict]:
    """EMA's A/R line of the visit; its report's day is the newest aging day it holds."""
    return [F.ar_row(link=F.link_no(1), claim=F.claim_id(1), status=status, cpt="99213", svc=DAY, coverage=coverage, primary="Bigco Test",
                     aging=DAY + dt.timedelta(days=as_of), follow=None)]


def _as_of(s) -> str:
    return s.conn.execute("SELECT MAX(as_of) FROM ema_ar").fetchone()[0]


@pytest.mark.parametrize("freq", ["1", "7"])
def test_a_claim_sent_again_and_rejected_leaves_the_refusal_to_work(store, ledger, tmp_path, freq):
    """The page said "Follow up on the claim sent again" of a claim the clearinghouse had turned away (four refusals of the billers' list): the
    refusal's own fix leads, after the rejection is read."""
    _world(store, ledger, tmp_path, **dict(FIX, again={"freq": freq}), ar=_ar())
    assert _as_of(store) > dd(40)
    x = _state(store)
    assert (x["work_state"], x["rule"]) == ("work_now", states.RESEND_UNCHANGED_RULE), (x["rule"], x["state_basis"])
    assert "shows it as Rejected" in x["state_basis"] and "no answer" not in x["state_basis"], x["state_basis"]
    assert any(r["source"] == "ar" and "Rejected" in r["text"] for r in x["evidence"]), x["evidence"]
    step = story.explain(store.conn, "F1", ledger=ledger, today=TODAY)["next_step"]
    assert "diagnosis" in step["action"] and "Follow up" not in step["action"], step["action"]
    assert step["steps"][0].startswith("EMA's A/R of ") and "Open that rejection in EMA first" in step["steps"][0], step["steps"][:2]


def test_a_rejected_claim_is_not_waited_for(store, ledger, tmp_path):
    _world(store, ledger, tmp_path, **FIX, ar=_ar(as_of=43))
    on = _as_of(store)
    assert dd(40) < on
    assert _state(store, today=max(on, dd(45)))["rule"] == states.RESEND_UNCHANGED_RULE


@pytest.mark.parametrize("ar", [_ar("Payment Pending"), _ar(as_of=30), _ar(coverage="Secondary"), _ar() + _ar("Payment Pending")],
                         ids=["not rejected", "an A/R from before the send", "the second payer's claim", "one line of two"])
def test_only_that_claims_own_rejection_counts(store, ledger, tmp_path, ar):
    _world(store, ledger, tmp_path, **FIX, ar=ar)
    assert _state(store)["rule"] == "follow_up_due"


def test_a_resend_for_a_missing_authorization_keeps_its_own_rules_though_ema_rejected_it(store, ledger, tmp_path):
    """What an authorization's resend has to carry is judged from the claim itself (resend_unchanged), never from EMA's status alone."""
    _world(store, ledger, tmp_path, **{**FIX, "signal": "DENIED_AUTH", "carc": "197"}, ar=_ar())
    f = dict(store.conn.execute("SELECT * FROM findings").fetchone())
    row = {"source": "837", "kind": "resubmitted", "date": dd(40)}
    fx = states.facts_of(store.conn, [f])["F1"]
    assert states.resend_rejected(fx, row) is None
    assert states.resend_rejected({**fx, "item": {**f, "signal": "DENIED_MISSING_INFO", "carc": "16"}}, row) is not None


@pytest.mark.parametrize("place", ["S", "T"])
def test_the_bill_to_the_same_companys_second_plan_is_no_resend(store, ledger, tmp_path, place):
    _world(store, ledger, tmp_path, again={"resp": place}, answers=[(dd(60), [("OA", "23", 180)], 0)])
    x = _state(store)
    assert (x["work_state"], x["rule"]) == ("work_now", "open"), (x["rule"], x["state_basis"])
    assert not any(r["source"] == "837" for r in x["evidence"]), x["evidence"]


def test_an_unchanged_copy_and_the_second_plans_answer_leave_the_first_refusal_to_work(store, ledger, tmp_path):
    """The copy went to the first plan, the bill for the share to the second, both one company's: the second plan's answer
    (the first payer's part, nothing paid) is no answer to the copy."""
    _world(store, ledger, tmp_path, answers=[(dd(62), [("OA", "23", 180)], 0)])
    _send(store, dd(45), resp="S")
    x = _state(store)
    assert (x["work_state"], x["rule"]) == ("work_now", states.RESEND_UNCHANGED_RULE), (x["rule"], x["state_basis"])


def test_a_refusal_that_names_another_payer_is_answered_by_a_claim_in_another_place(store, ledger, tmp_path):
    """The payer asked for the other payer's answer (MA04): the claim sent again as the second payer's is the work."""
    _world(store, ledger, tmp_path, again={"resp": "S"}, signal="DENIED_MISSING_INFO", carc="252", rarc="MA04")
    x = _state(store)
    assert x["rule"] == "follow_up_due", (x["rule"], x["state_basis"])


def test_a_later_payers_own_refusal_keeps_its_resend(store, ledger, tmp_path):
    """The item's payer had answered as the second payer: the same claim sent to it again as the second payer is a resend."""
    _world(store, ledger, tmp_path, again={"resp": "S"}, signal="DENIED_MISSING_INFO", carc="16", rarc="M76")
    store.conn.execute("UPDATE claims_837 SET payer_resp='S'")
    store.conn.commit()
    x = _state(store)
    assert x["rule"] == "follow_up_due", (x["rule"], x["state_basis"])


def test_the_second_payer_a_claim_file_names_another_way_keeps_its_resend(store, ledger, tmp_path):
    """Every claim file of the claim gives a later place, to a name that is not the one the payer answers under (a state's
    Medicaid for the plan that runs it): the item is a second payer's refusal, and the claim sent again is its work."""
    _world(store, ledger, tmp_path, again={"resp": "S", "payer": "STATE MEDICAID", "pid": "STMED"}, signal="DENIED_MISSING_INFO",
           carc="16", rarc="M76")
    store.conn.execute("UPDATE claims_837 SET payer_resp='S', payer_name='STATE MEDICAID', payer_id='STMED'")
    store.conn.execute("UPDATE findings SET payer_group='Bigco Medicaid', payer_name='BIGCO MEDICAID'")
    store.conn.commit()
    fx = states.facts_of(store.conn, [dict(store.conn.execute("SELECT * FROM findings").fetchone())])["F1"]
    assert not states.refused_first(fx)


@pytest.mark.parametrize("second,kind,want", [("Bigco Medicaid Plan", "commercial", False), (None, "commercial", True),
                                              ("The State's Medicaid", "medicaid", False)],
                         ids=["ema_names_it", "nothing_says_so", "medicaid_under_another_name"])
def test_a_plan_the_first_payer_passed_the_claim_on_to_is_the_second_payer(store, ledger, tmp_path, monkeypatch, second, kind, want):
    """One claim file, to the first plan; the company's second plan answered it too (its answer reads as a first payer's).
    EMA names it as the second payer: its refusal is a second payer's. Medicaid pays last, whatever name EMA gives it."""
    _world(store, ledger, tmp_path, signal="DENIED_MISSING_INFO", carc="16", rarc="M76")
    fx = states.facts_of(store.conn, [dict(store.conn.execute("SELECT * FROM findings").fetchone())])["F1"]
    fx["item"]["payer_group"], fx["item"]["payer_kind"] = "Bigco Medicaid", kind
    groups = {"Bigco Medicaid Plan": ("Bigco Medicaid", "medicaid"), "Bigco Test": ("Bigco Health", "commercial")}
    monkeypatch.setattr(states, "_grp_kind", lambda name: groups.get(name, (name, "other")))
    monkeypatch.setattr(states, "_837_payer", lambda s: ("Bigco Health", "Bigco"))
    monkeypatch.setattr(states, "row_group", lambda x: ("Bigco Health" if x["code"] == "17311" or want is None else x.get("g", "Bigco Health"), "commercial"))
    for ln_ in fx["ema"]["lines"]:
        ln_["secondary_payer"] = second
    fx["r835"]["rows"].append({**fx["r835"]["rows"][0], "g": "Bigco Medicaid"})
    monkeypatch.setattr("remitwatch.detect.payer_company", lambda g: "Bigco")
    assert states.refused_first(fx) is want


FIRST_NAME = "UHC"                     # UnitedHealthcare, the first payer, as EMA's claim names it


@pytest.mark.parametrize("payer,billed_second,read", [
    ("UNITED HEALTHCARE", False, True), ("UNITED HEALTHCARE", True, False), ("AARP MEDICARE SUPPLEMENT TEST", False, False)],
    ids=["the refusing payer under another name", "the plan EMA bills second", "another plan of the company"])
def test_only_the_refusing_payers_own_posting_answers_its_first_refusal(store, ledger, tmp_path, payer, billed_second, read):
    """EMA posts a takeback of $60 on the visit weeks after UnitedHealthcare refused it as the first payer. Posted under a name
    of UnitedHealthcare's that EMA's claim does not hold, it is still that payer's own posting. Where that name is the plan EMA
    bills second, or the posting is another plan's of the same company, it says nothing about the first refusal."""
    tk = remit(store, trace=F.check_no(1), paid_on=dd(20), payer="UNITED HEALTHCARE",
               claims=[{"pcn": F.claim_id(1), "cfi": "12", "received": dd(8), "lines": [ln("99213", 180, 0, [("CO", "97", 180)], svc=DAY.isoformat())]}])
    item(store, signal="PROCEDURE_BUNDLED", category="denial", carc="97", rarc=None, actionable="appeal", procedure_code="99213", billed_code="99213",
         charge_cents=18000, expected_cents=9100, shortfall_cents=9100, payment_date=dd(20), service_date=DAY.isoformat(),
         payer_name="UNITED HEALTHCARE", payer_group="UnitedHealthcare", payer_kind="commercial", appeal_deadline=dd(400),
         evidence={"carc_group": "CO"}, line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    two = dict(cpt="99213", svc=DAY, primary=FIRST_NAME, secondary=payer if billed_second else None)
    load(store, ledger, tmp_path, [charge(F.link_no(1), amount=180, status="Denied", payer=FIRST_NAME, **two),
                                   pay(F.link_no(1), F.check_no(9), -60, posted=DAY + dt.timedelta(days=50), payer=payer, **two),
                                   later(posted=D(2026, 7, 20))])
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    fx = states.facts_of(store.conn, [f], today=TODAY)["F1"]
    assert states.refused_first(fx) and [p["role"] for p in fx["ema"]["pays"]] == ["secondary" if billed_second else "other"], fx["ema"]["pays"]
    assert [a["paid"] for a in states._payer_answers_after(fx, dd(20))] == ([-6000] if read else [])


def test_a_place_no_claim_file_gives_changes_nothing(store, ledger, tmp_path):
    _world(store, ledger, tmp_path, signal="DENIED_MISSING_INFO", carc="16", rarc="M76")
    store.conn.execute("UPDATE claims_837 SET payer_resp=NULL")
    store.conn.commit()
    assert _state(store)["rule"] == "follow_up_due"


@pytest.mark.parametrize("times,mods,first", [(3, "25", True), (1, "25", False), (3, None, False)],
                         ids=["three times with 25 on it", "once", "three times with nothing on it"])
def test_a_visit_refused_again_and_again_for_a_modifier_it_carried_is_disputed(store, ledger, tmp_path, times, mods, first):
    """N822 says that a modifier is missing. The visit carried 25 each time it went out, and the plan refused it three times the same way
    (the reading of 24 Dec 2026): correcting it again is the one thing that cannot work, so the dispute comes first, with the claim that
    shows the modifier. Refused once, or with no modifier on it, the correction comes first."""
    more = [(dd(50 + 20 * n), [("CO", "16", 180)], 0) for n in range(times - 1)] + [(dd(110), [("CO", "18", 180)], 0)]
    _world(store, ledger, tmp_path, signal="DENIED_MISSING_MODIFIER", carc="16", rarc="N822", again={"lines": (("99213", mods or "", 1), ("17311", "", 1))}, answers=more)
    _send(store, dd(95), freq="7", lines=(("99213", mods or "", 1), ("17311", "", 1)))
    store.conn.execute("UPDATE lines_837 SET modifiers = ? WHERE procedure_code = '99213'", (mods,))
    store.conn.execute("UPDATE lines SET modifiers = ? WHERE procedure_code = '99213'", (json.dumps([mods]) if mods else None,))
    store.conn.execute("UPDATE findings SET modifiers = ?, actionable = 'correct_and_resubmit'", (mods,))
    store.conn.execute("DELETE FROM remarks")
    store.conn.execute("""INSERT INTO remarks (transaction_key, claim_key, line_key, level, qualifier, code)
                          SELECT DISTINCT l.transaction_key, l.claim_key, l.line_key, 'line', 'HE', 'N822' FROM lines l JOIN adjustments a ON a.line_key = l.line_key
                          WHERE a.reason_code = '16'""")
    store.conn.commit()
    assert _state(store)["rule"] == states.RESEND_UNCHANGED_RULE
    nx = story.explain(store.conn, "F1", today=TODAY)["next_step"]
    lead = f"Bigco Health refused 99213 {times} times for a missing modifier (CO-16 with N822), with 25 on it each time: do not send it again as it was."
    assert nx["action"].startswith(lead) is first, nx["action"]
    assert ("If the visit note supports 25, dispute the denial with the note by" in nx["action"] and "The note calls for another modifier" in " ".join(nx["steps"])) is first, nx


def test_the_step_says_what_not_to_do_and_keeps_the_refusals_own_step(store, ledger, tmp_path):
    _world(store, ledger, tmp_path)
    nx = story.explain(store.conn, "F1", today=TODAY)["next_step"]
    assert nx["steps"][0] == ("The same claim went to Bigco Health again and fixed nothing: do not call about it, and do not send it once "
                              "more unchanged."), nx["steps"][:2]
    assert "Call Bigco" not in nx["action"] and "follow up" not in nx["action"].lower(), nx["action"]
