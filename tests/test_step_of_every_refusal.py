"""
One reason, one step, whoever holds the refusal (remitwatch/ema_only.py, answer_steps.py; the read of 24 Dec 2026).

A line refused on a remittance, a whole claim refused, and a refusal only EMA's posting shows get the same step for the same
reason: a whole claim said "read the reason: fix and resubmit if it names an error, appeal if the payer is wrong", and EMA's
posting "get the EOB, then appeal with the record", whatever the reason was. And the reasons the read found with a wrong step or
none: the whole charge taken as a contract reduction, a claim refused as late that the payer had answered before, a payment
taken back as late, a level of care at the surgery center, a plan's network, another provider's service, a drug left off its
injection, a plan that waits for the patient. Invented data only.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from remitwatch import answer_steps, appeals, ema_only, states, story, surgery_days
from tests import ema_fixtures as F
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import charge, item, later, line_key, ln, load, remit
from tests.test_step_by_answer import ANT, HOSTS, HUM, INDIANA, KYM, MED, REDETERMINATION, SERVICE, dd, refused, row_words, told, words
from tests.test_story import _env, ledger  # noqa: F401  (fixtures, as the suite imports them)


def whole(store, lines, carc: str | None, rarc: str = "", *, payer=HUM, actionable="appeal", group="CO", answered=20, deadline=None, basis=None, kept=False, **kw) -> str:
    """A whole claim the payer refused: `lines` are its services (code, modifiers, reason, remarks, charge), each its own line of
    the remittance. kept: its lines as a run keeps them in the evidence too (what its row reads)."""
    cfi = {"medicare": "MB", "medicare_advantage": "16", "medicaid": "MC"}.get(payer["payer_kind"], "12")
    tk = remit(store, trace=F.check_no(1), paid_on=dd(answered), payer=payer["payer_name"], claims=[
        {"pcn": F.claim_id(1), "status": "4", "cfi": cfi, "received": dd(answered - 12), "pccn": "PCN-W",
         "lines": [ln(c, ch, 0, [(group, r, ch)], svc=dd(0), lcn=str(i), mods=m, rmk=list(rm)) for i, (c, m, r, rm, ch) in enumerate(lines, 1)]}])
    medicare = payer["payer_kind"] == "medicare"
    ev = {"codes": sorted(x[0] for x in lines), "unpaid": sorted([x[0], dd(0)] for x in lines)}
    if kept:
        ev["refused_lines"] = [[c, dd(0), m or "", group, r, sorted(rm), ch * 100] for c, m, r, rm, ch in lines]
    item(store, signal="CLAIM_DENIED_UNPAID", category="denial", carc=carc, carc_group=group, rarc=rarc or None, actionable=actionable,
         title=f"Claim denied ({carc}) and never paid", procedure_code=None, billed_code=None, modifiers=None, charge_cents=sum(x[4] for x in lines) * 100,
         expected_cents=30000, shortfall_cents=30000, payment_date=dd(answered), service_date=dd(0), line_key=None, claim_key=f"{tk}-0", transaction_key=tk,
         appeal_deadline=deadline or dd(answered + (125 if medicare else 180)), deadline_basis=basis or (REDETERMINATION if medicare else "the plan's window to dispute"),
         evidence=ev, **payer, **kw)
    return tk


def posted(store, lines, carc: str | None, rarc: str = "", *, payer=HUM, group="CO", mods=None) -> None:
    """A refusal EMA posted, with no remittance on file: `lines` its codes, the reason as EMA posted it, the remarks from an export."""
    ev = {"lines": [[c, dd(0), 21000, f"{group}-{carc}" if carc else "", dd(30)] for c in lines]}
    if rarc:
        ev["ema_codes"] = {"carc": carc, "grp": group, "rarc": rarc.split(",")}
    item(store, signal="EMA_DENIED", category="denial", carc=carc, carc_group=group if carc else None, rarc=None, actionable="appeal", title="Denied in EMA",
         procedure_code=lines[0] if len(lines) == 1 else None, billed_code=None, modifiers=mods, charge_cents=21000, expected_cents=9900, shortfall_cents=9900,
         payment_date=dd(20), service_date=dd(0), appeal_deadline=dd(145 if payer["payer_kind"] == "medicare" else 200),
         deadline_basis=REDETERMINATION if payer["payer_kind"] == "medicare" else "the plan's window to dispute", line_key=None, claim_key=None,
         transaction_key=None, evidence=ev, **payer)


def run_keeps(store) -> dict:
    """What a run keeps with each item of the patient's other days and bills (surgery_days.keep): the dashboard's copy holds none of
    those rows. The first item, as it is then."""
    rows = [dict(r) for r in store.conn.execute("SELECT * FROM findings").fetchall()]
    det = SimpleNamespace(conn=store.conn, findings={f["finding_id"]: f for f in rows})
    surgery_days.keep(det)
    for fid, f in det.findings.items():
        store.conn.execute("UPDATE findings SET evidence = ? WHERE finding_id = ?", (f["evidence"], fid))
    store.conn.commit()
    return rows[0]


def step(store, ledger, tmp_path, host="server", today=60) -> tuple[str, str]:
    if host != "server":
        run_keeps(store)
    out = told(store, ledger, tmp_path, host, dd(today))
    return out["next_step"]["action"], words(out)


# --------------------------------------------------------------------------------- one reason, one step (J, V1, O)
SAME = {
    "a diagnosis remark": ("17000", "16", "M76", "DENIED_MISSING_INFO", "correct_and_resubmit", "Correct the diagnosis for 17000 and send a corrected claim"),
    "a coverage policy": ("17000", "96", "N115,N386", "DENIED_NONCOVERED", "review", "Compare the diagnosis billed for 17000 with the coverage policy"),
    "a record asked for": ("17000", "252", "M127", "DENIED_MISSING_INFO", "correct_and_resubmit", "Send Humana the visit note and the procedure note"),
    "sent to the wrong payer": ("17000", "109", "", "DENIED_NONCOVERED", "review", "Find the plan that covered the patient on Mar 2, 2026 and send it the claim"),
    "the ordering provider": ("88305", "16", "N264,N265", "DENIED_MISSING_INFO", "correct_and_resubmit", "Put the ordering provider's full name and own NPI"),
    "the facility was paid": ("88305", "97", "M97", "PROCEDURE_BUNDLED", "appeal", "Find out whether the patient was staying in a hospital or nursing facility"),
    "a level not supported": ("17311", "150", "", "DENIED_LEVEL_OF_SERVICE", "appeal", "Have the coder compare the note of Mar 2, 2026 with 17311"),
    "a network question": ("17000", "242", "N130", "DENIED_PROVIDER", "review", "Check whether the clinician and the practice were in the network"),
    "another provider's service": ("17000", "B20", "M86", "PROCEDURE_BUNDLED", "appeal", "Ask Humana which provider's service it counted for 17000"),
    "an authorization": ("17311", "197", "", "DENIED_AUTH", "appeal", "find the authorization or referral for Mar 2, 2026"),
}


@pytest.mark.parametrize("name", SAME)
def test_a_line_a_whole_claim_and_emas_posting_get_the_same_step_for_one_reason(store, ledger, tmp_path, name):
    code, carc, rarc, signal, actionable, want = SAME[name]
    remarks = [x for x in rarc.split(",") if x]
    refused(store, code, carc, rarc, signal=signal, actionable=actionable, category="bundling" if signal == "PROCEDURE_BUNDLED" else "denial")
    line, _all = step(store, ledger, tmp_path)
    assert want.lower() in line.lower(), line
    store.conn.execute("DELETE FROM findings")
    whole(store, [(code, None, carc, remarks, 210)], carc, rarc, actionable=actionable)
    claim, _all = step(store, ledger, tmp_path)
    assert want.lower() in claim.lower() and "read the reason" not in claim.lower(), (line, claim)
    if signal != "DENIED_AUTH":
        assert claim == line, (claim, line)
    if carc == "150":
        return          # (a level refused by EMA's posting alone waits for the EOB: states' level_needs_record)
    store.conn.execute("DELETE FROM findings")
    posted(store, [code], carc, rarc)
    ema, _all = step(store, ledger, tmp_path)
    assert want.lower() in ema.lower() and "Get the EOB" not in ema, (line, ema)


@pytest.mark.parametrize("host", HOSTS)
def test_a_whole_claim_with_a_visit_names_the_surgeries_and_what_the_visit_lacked(store, ledger, tmp_path, host):
    """The case of a dozen rows: a visit, a Mohs and a flap refused together, the visit's 57 on the claim and no 25."""
    whole(store, [("99213", "57", "97", ["M144"], 210), ("17311", None, "97", ["M144"], 900), ("14060", None, "97", ["M144"], 1200)], "97", "M144", payer=MED)
    action, all_ = step(store, ledger, tmp_path, host)
    assert "beside 17311 (on this bill), ask Medicare KY (CGS J15) for a reopening to add 25 to 99213" in action, action
    assert "57 was on the claim and answers 14060" in all_ and "naming 57 for 14060 and 25 for 17311" in all_, all_
    assert "refused the whole claim (99213, 14060, 17311): what goes out covers every line of it" in all_, all_
    assert "Read the reason" not in all_ and "send a corrected claim" not in all_.lower(), all_


def test_an_earlier_surgery_explains_a_whole_claim_too(store, ledger, tmp_path):
    remit(store, trace=F.check_no(5), paid_on=dd(-10), payer="MEDICARE TEST", claims=[{"pcn": F.claim_id(5), "status": "1", "cfi": "MB", "lines": [
        ln("14040", 1200, 700, [("CO", "45", 500)], svc=dd(-30), lcn="1", allowed=700)]}])
    whole(store, [("99213", None, "96", ["N130"], 210), ("17000", None, "97", ["M144"], 90)], "96", "N130", payer=MED, actionable="review")
    action, all_ = step(store, ledger, tmp_path)
    assert "24 if the note shows a problem unrelated to the 14040 of Jan 31, 2026" in action and "25 if the note" in action, all_
    assert "17000 was refused for a reason of its own (CO-97 with M144)" in all_ and "79 to 17000" in all_, all_
    assert "Check benefits" not in all_ and "medical" not in all_.lower(), all_


def test_each_line_of_a_whole_claim_refused_for_its_own_reason_is_named(store, ledger, tmp_path):
    whole(store, [("17311", None, "16", ["M76"], 900), ("88305", None, "16", ["N264"], 150), ("J1100", None, "45", [], 20)], "16", "M76,N264", actionable="correct_and_resubmit")
    action, all_ = step(store, ledger, tmp_path)
    assert "Correct the diagnosis for 17311" in action, action
    assert "J1100 was refused for a reason of its own (CO-45): Ask the payer to price it" in all_, all_
    assert "refused the whole claim (17311, 88305, J1100)" in all_, all_


def test_the_row_of_a_whole_claim_says_the_same_from_what_a_run_kept(store):
    whole(store, [("99213", None, "16", [], 210), ("88305", None, "16", ["N264", "N265"], 150)], "16", "N264,N265", actionable="correct_and_resubmit", kept=True)
    said = row_words(store)
    assert "Put the ordering provider's full name and own NPI on the claim" in said and "Whole claim" in said, said
    store.conn.execute("DELETE FROM findings")
    whole(store, [("17000", None, "96", ["N115"], 90)], "96", "N115", actionable="review", kept=True)
    said = row_words(store)
    assert "Compare the diagnosis billed with the coverage policy" in said, said


def test_a_whole_claim_with_no_reason_or_no_remark_asks_the_payer_what_it_was(store, ledger, tmp_path):
    whole(store, [("99213", None, "16", [], 210)], "16", actionable="correct_and_resubmit")
    action, all_ = step(store, ledger, tmp_path)
    assert action.startswith("Ask Humana what was missing or wrong on the claim, put it right and send a corrected claim") and "EOB" not in action, all_
    store.conn.execute("DELETE FROM findings")
    whole(store, [("99213", None, "18", [], 210), ("17000", None, "18", [], 90)], "18", actionable="review")
    action, all_ = step(store, ledger, tmp_path)
    assert action.startswith("Find the claim Humana says this one repeats") and "nothing more is owed" not in all_, all_


@pytest.mark.parametrize("host", HOSTS)
def test_emas_posting_of_several_lines_names_the_code_and_the_surgeries(store, ledger, tmp_path, host):
    """O: 'the service' where EMA posted one refusal on several lines; and the code as the export's remarks explain it."""
    posted(store, ["17000", "99213"], "97")
    _action, all_ = step(store, ledger, tmp_path, host)
    assert "99213" in all_ and "the service" not in all_, all_
    store.conn.execute("DELETE FROM findings")
    posted(store, ["88305"], "16", "N264")
    action, all_ = step(store, ledger, tmp_path, host)
    assert "Put the ordering provider's full name and own NPI on the claim" in action and "No remittance reached RemitWatch" in all_, all_


def test_the_letter_of_a_whole_claim_argues_its_main_line(store):
    whole(store, [("99213", "57", "97", ["M144"], 210), ("17311", None, "97", ["M144"], 900), ("14060", None, "97", ["M144"], 1200)], "97", "M144", kept=True)
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    f["evidence"] = states._ev(f)
    text = str(appeals.build_packet({"finding": f, "claim": {}, "line": {}, "lines": []}))
    assert "Modifier 57, for 14060" in text and "Modifier 25, for 17311" in text and "[State the basis" not in text, text[:900]


# --------------------------------------------------------------------- the whole charge as a contract reduction (F, U2, V6)
@pytest.mark.parametrize("host", HOSTS)
def test_the_whole_charge_as_a_reduction_is_one_request_to_price_every_line_of_it(store, ledger, tmp_path, host):
    refused(store, "17000", "45", signal="DENIED_OTHER", beside=(ln("11102", 150, 0, [("CO", "45", 150)], svc=dd(0), lcn="2"),
                                                                 ln("99213", 210, 90, [("CO", "45", 120)], svc=dd(0), lcn="3", allowed=90)))
    action, all_ = step(store, ledger, tmp_path, host)
    assert action.startswith("Ask Humana to price 17000 and 11102 of Mar 2, 2026") and "One request covers them all" in action, action
    assert "send a payment reconsideration by" in all_ and "99213" not in action and "Do not bill the patient" in all_, all_
    assert "Read the reason" not in all_ and "price it" in row_words(store)


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("left", [18, 0])
def test_a_second_insurer_that_wrote_the_whole_charge_off_gets_the_first_ones_answer(store, ledger, tmp_path, host, left):
    """Medicare paid and left $18.00. The plan that pays second took the whole charge as its contract's reduction, as if nobody had paid before it: its page
    asked for a price, and its letter for the $18.00 (1 Jan 2027)."""
    remit(store, trace=F.check_no(9), paid_on=dd(10), payer="MEDICARE TEST", claims=[{"pcn": F.claim_id(1), "status": "1", "cfi": "MB", "lines": [
        ln("17000", 210, 72, [("CO", "45", 138 - left), *([("PR", "2", left)] if left else [])], svc=dd(0), lcn="1", allowed=72 + left)]}])
    refused(store, "17000", "45", signal="DENIED_OTHER", claims=[{"pcn": F.claim_id(1), "status": "2", "cfi": "12", "received": dd(12), "pccn": "PCN-2", "lines": [
        ln("17000", 210, 0, [("CO", "45", 210)], svc=dd(0), lcn="1")]}])
    action, all_ = step(store, ledger, tmp_path, host)
    if left:
        assert action.startswith("Send Humana MEDICARE TEST's remittance of Mar 12, 2026 by Sep 18, 2026 and ask it, as the second payer, for the $18.00 of coinsurance "
                                 "MEDICARE TEST left: Humana took"), action
        assert "took the whole charge of 17000 as the contract's reduction (CO-45)" in action and "price" not in all_ and "fee schedule" not in all_, all_
    else:
        assert action.startswith("Ask Humana to price 17000"), action


def answers(store, *each, payer=HUM, code="17000", svc=0) -> list[str]:
    """The payer's answers of one service, each (days after the service, paid, [(group, reason, dollars)], {claim fields})."""
    out = []
    for i, (n, paid, adj, more) in enumerate(each, 1):
        cfi = "MB" if payer["payer_kind"] == "medicare" else "12"
        more = dict(more)
        rmk = more.pop("rmk", ())
        out.append(remit(store, trace=F.check_no(i), paid_on=dd(n), payer=payer["payer_name"], claims=[
            {"pcn": F.claim_id(1), "status": more.pop("status", "1"), "cfi": cfi, "received": more.pop("received", dd(n - 12)), "pccn": more.pop("pccn", f"PCN-{i}"),
             "lines": [ln(code, -210 if paid < 0 else 210, paid, adj, svc=dd(svc), lcn="1", rmk=rmk, allowed=max(paid, 0))]}]))
    return out


ONE_CLAIM = {"received": dd(5), "pccn": "PCN-A"}         # each answer to one claim: a payment, its reversal, the refusal after it


def on_line(store, tk, carc, *, signal, payer=HUM, actionable="review", day=20, code="17000", deadline=None, rarc=None, **kw) -> None:
    item(store, signal=signal, category="denial", carc=carc, carc_group="CO", rarc=rarc, actionable=actionable, title="Denied", procedure_code=code, billed_code=code,
         charge_cents=21000, expected_cents=9900, shortfall_cents=9900, payment_date=dd(day), service_date=dd(0), appeal_deadline=deadline or dd(day + 180),
         deadline_basis="the plan's window to dispute", line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk, **payer, **kw)


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("resent", [True, False], ids=["sent again", "worked again by the payer"])
@pytest.mark.parametrize("carc,signal", [("29", "DENIED_TIMELY_FILING"), ("16", "DENIED_MISSING_INFO")])
def test_the_newest_answers_reason_leads_the_step(store, ledger, tmp_path, host, carc, signal, resent):
    """V6: refused as late (or for a missing detail), then answered again with the whole charge as a reduction: price it."""
    first, _second = answers(store, (20, 0, [("CO", carc, 210)], {}), (50, 0, [("CO", "45", 210)], {} if resent else {"received": dd(8), "pccn": "PCN-1"}))
    on_line(store, first, carc, signal=signal, actionable="review" if carc == "29" else "correct_and_resubmit")
    action, all_ = step(store, ledger, tmp_path, host)
    assert "Ask Humana to price 17000" in action and "acceptance report" not in all_ and "price 17000" in all_, all_
    if not resent:
        assert "Humana answered again on Apr 21, 2026 (CO-45): that answer is the one to work, not the one of Mar 22, 2026" in all_, all_
        assert "late-filing refusal" not in all_, all_


# --------------------------------------------------------------------------------------- filed too late (L, V2, V3)
@pytest.mark.parametrize("host", HOSTS)
def test_the_payers_own_earlier_answer_is_the_proof_of_filing(store, ledger, tmp_path, host):
    _first, late = answers(store, (20, 0, [("CO", "16", 210)], {"rmk": ["M76"]}), (430, 0, [("CO", "29", 210)], {}))
    on_line(store, late, "29", signal="DENIED_TIMELY_FILING", day=430)
    action, all_ = step(store, ledger, tmp_path, host, today=440)
    assert "it answered an earlier claim for this service itself on Mar 22, 2026 (received Mar 10, 2026). That remittance is the proof" in action, all_
    assert "PCN-1" in all_ and "Let go" not in action, all_


@pytest.mark.parametrize("host", HOSTS)
def test_a_late_claim_with_nothing_earlier_on_file_asks_for_the_first_filings_report(store, ledger, tmp_path, host):
    late, = answers(store, (430, 0, [("CO", "29", 210)], {}))
    on_line(store, late, "29", signal="DENIED_TIMELY_FILING", day=430)
    action, all_ = step(store, ledger, tmp_path, host, today=440)
    assert action.startswith("Find the clearinghouse's acceptance report of the first claim for Mar 2, 2026"), all_
    assert "No earlier submission is on file" in all_ and 'Let go with the reason "lost to timely filing"' in action, all_


@pytest.mark.parametrize("host", HOSTS)
def test_a_payment_taken_back_as_late_is_disputed_with_that_payment(store, ledger, tmp_path, host):
    _paid, _back, last = answers(store, (20, 90, [("CO", "45", 120)], ONE_CLAIM), (60, -90, [("CO", "45", -120)], dict(ONE_CLAIM, status="22")),
                                 (60, 0, [("CO", "29", 210)], ONE_CLAIM))
    on_line(store, last, "29", signal="DENIED_TIMELY_FILING", day=60)
    action, all_ = step(store, ledger, tmp_path, host, today=70)
    assert action.startswith("Dispute the takeback by") and "its own payment is the proof" in action and "$90.00" in action, all_
    assert "acceptance report" not in all_ and "ask why" not in all_, all_


@pytest.mark.parametrize("host", HOSTS)
def test_a_payment_taken_back_with_no_reason_asks_for_it_in_writing_and_a_recovery_audits_letter_comes_first(store, ledger, tmp_path, host):
    _paid, _back, last = answers(store, (20, 90, [("CO", "45", 120)], ONE_CLAIM), (60, -90, [("CO", "45", -120)], dict(ONE_CLAIM, status="22")),
                                 (60, 0, [("CO", "45", 210)], dict(ONE_CLAIM, rmk=["N432"])))
    on_line(store, last, "45", signal="DENIED_OTHER", day=60, rarc="N432")
    action, all_ = step(store, ledger, tmp_path, host, today=70)
    assert action.startswith("Ask Humana for the reason in writing, then dispute the takeback") and "gives no reason for it" in action, all_
    assert "N432 says a recovery audit decided it" in all_ and "to price" not in all_, all_


@pytest.mark.parametrize("host", HOSTS)
def test_after_a_takeback_the_newest_answers_reason_is_the_one_named(store, ledger, tmp_path, host):
    """S: the item rests on an older refusal; the payer paid, took it back and refused it for another reason since."""
    old, _paid, _back, _new = answers(store, (20, 0, [("CO", "96", 210)], ONE_CLAIM), (40, 90, [("CO", "45", 120)], ONE_CLAIM),
                                      (60, -90, [("CO", "45", -120)], dict(ONE_CLAIM, status="22")), (75, 0, [("CO", "50", 210)], ONE_CLAIM))
    on_line(store, old, "96", signal="DENIED_NONCOVERED")
    action, all_ = step(store, ledger, tmp_path, host, today=80)
    assert "CO-50" in action and "took its payment back" in action and "CO-96" not in action, all_


# ------------------------------------------------------------------------- where the claim goes (D, R, U6, MA130 and MA114)
def _in_ema(store, ledger, tmp_path, first: str) -> None:
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="17000", amount=210, svc=SERVICE, primary=first, payer=first, status="Denied"), later()])


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("payer,carc,rarc,signal,want", [
    (HUM, "109", "", "DENIED_NONCOVERED", "Send the claim to Aetna"),
    (MED, "16", "MA130,N382", "DENIED_MISSING_INFO", "send Aetna a new claim inside its own filing limit"),
    (MED, "24", "", "DENIED_NONCOVERED", "Send the claim to Aetna: Medicare KY (CGS J15) says a Medicare Advantage plan had the patient that day")])
def test_the_plan_ema_lists_now_is_named_when_no_claim_went_to_it(store, ledger, tmp_path, host, payer, carc, rarc, signal, want):
    refused(store, "17000", carc, rarc, payer=payer, signal=signal, actionable="correct_and_resubmit" if carc == "16" else "review")
    _in_ema(store, ledger, tmp_path, "AETNA TEST")
    action, all_ = step(store, ledger, tmp_path, host)
    assert want in action, action
    assert "EMA now lists Aetna as the first payer" in all_ and "none answered is on file here" in all_, all_


@pytest.mark.parametrize("host", HOSTS)
def test_where_the_service_was_done_belongs_to_the_other_contractor(store, ledger, tmp_path, host):
    refused(store, "17000", "16", "MA114", payer=MED, signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit")
    _in_ema(store, ledger, tmp_path, "IN MEDICARE TEST")
    action, all_ = step(store, ledger, tmp_path, host)
    assert f"send {INDIANA['payer_group']} a new claim by Mar 2, 2027" in action and "(MA130)" not in action, all_
    assert "takes only its own states' claims" in all_ and "reopening" not in action, all_


def test_with_no_other_contractor_in_ema_the_place_is_put_right_with_the_same_one(store, ledger, tmp_path):
    refused(store, "17000", "16", "MA114", payer=MED, signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit")
    action, all_ = step(store, ledger, tmp_path)
    assert "put the name and street address of the place" in action.lower() and "reopening" in action, all_


@pytest.mark.parametrize("host", HOSTS)
def test_the_covering_plan_gets_one_claim_for_the_whole_visit(store, ledger, tmp_path, host):
    refused(store, "17000", "26", payer=MED, group="PR", signal="DENIED_NONCOVERED", beside=(ln("99213", 210, 0, [("PR", "26", 210)], svc=dd(0), lcn="2"),))
    _in_ema(store, ledger, tmp_path, "AETNA TEST")
    action, all_ = step(store, ledger, tmp_path, host)
    assert action.startswith("Send Aetna one new claim for the whole visit of Mar 2, 2026, to reach it by May 31, 2026 (17000, 99213)"), all_
    assert "it proves the claim went out in time" in all_ and "Do not bill the patient" in all_ and "bill the patient, as" not in all_, all_


# --------------------------------------------------------------------------------------------------- the other answers
MORE = {
    "a level of care": (dict(code="17311", carc="186", signal="DENIED_LEVEL_OF_SERVICE", actionable="appeal"),
                        ["Check where 17311 of Mar 2, 2026 was done against the place of service"], ["the approval if one was given"], ["pathology report showing the level"]),
    "nothing allowed at a payer that never paid the code": (
        dict(code="17000", carc="45", signal="DENIED_OTHER", evidence={"payer_has_no_rate": True}), ["Ask Humana to price 17000"],
        ["No remittance on file shows it paying 17000"], ["Read the reason", "elsewhere"]),
    "a plan's network": (dict(code="17000", carc="242", rarc="N130", signal="DENIED_PROVIDER"), ["in the network of the patient's plan"],
                         ["N130 points to the plan's own papers", "participation letter", "do not bill the patient"], ["Fix the clinician's enrollment"]),
    "another provider's service": (dict(code="99213", carc="B20", rarc="M86", signal="DENIED_OTHER"), ["which provider's service it counted"],
                                   ["add 24 where the note shows another problem", "another practice's service"], ["global package"]),
    "the CLIA certificate": (dict(code="88305", carc="16", rarc="MA120", signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit"),
                             ["Put the CLIA certificate number of the laboratory"], ["a D in the third place"], []),
    "an NDC under another reason": (dict(code="J0585", carc="96", rarc="N816", signal="DENIED_NONCOVERED"),
                                    ["Put the drug's NDC on the line of J0585 (the 11 digits, the unit and the quantity given)", "send a corrected claim"],
                                    ["Send it now as a corrected claim"], ["Check benefits", "right payer"]),
    "an injection with no drug beside it": (dict(code="96372", carc="16", rarc="M67", signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit"),
                                            ["Bill the drug that was given with 96372", "the units, and its NDC"], [], ["Supply what the remark asks for"]),
    "another code left off": (dict(code="17003", carc="16", rarc="M67", signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit"),
                              ["Bill the code 17003 goes with on the same claim"], [], ["the drug that was given"]),
    "any diagnosis on the claim": (dict(code="17000", carc="16", rarc="M76", signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit"),
                                   ["Correct the diagnosis for 17000"], ["any diagnosis on the claim, not only this line's", "Excludes1"], []),
    "the patient has to answer the plan": (dict(code="99213", carc="227", rarc="N179", group="PR", signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit"),
                                           ["Call the patient: Humana will not pay until they answer it"], [], ["corrected claim"]),
    "the first payer's answer asked for": (dict(code="99213", carc="252", rarc="MA04", signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit"),
                                           ["Find out which plan Humana holds as the one that pays first, then send Humana that plan's EOB", "no other plan is on file here"],
                                           ["They had no other plan that day", "not a corrected claim"], ["the visit note", "Send Humana the other insurer's EOB"]),
    "a paper nobody names": (dict(code="99213", carc="226", rarc="N706", signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit"),
                             ["Send Humana the visit note"], ["N706 does not say which paper", "other-insurance record"], []),
}


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("name", MORE)
def test_the_step_of_each_other_answer(store, ledger, tmp_path, name, host):
    how, action_says, page_says, never = MORE[name]
    refused(store, **dict(how))
    action, all_ = step(store, ledger, tmp_path, host)
    for w in action_says:
        assert w in action, (w, action)
    for w in page_says:
        assert w in all_, (w, all_)
    for w in never:
        assert w not in all_, (w, all_)
    row = row_words(store)
    assert "\u2014" not in all_ + row and "None" not in all_ + row, all_


@pytest.mark.parametrize("host", HOSTS)
def test_a_level_of_care_at_the_surgery_center_is_about_the_place(store, ledger, tmp_path, host):
    tk = refused(store, "17311", "186", signal="DENIED_LEVEL_OF_SERVICE", actionable="appeal")
    store.conn.execute("UPDATE claims SET facility_type_code = '24' WHERE claim_key = ?", (f"{tk}-0",))
    action, all_ = step(store, ledger, tmp_path, host)
    assert "billed at the surgery center, place of service 24" in action and "It was done at the surgery center" in all_, all_


@pytest.mark.parametrize("before,want,never", [((), "25", "24"), ((30, "14040"), "24", "25")])
def test_n525_asks_for_the_modifier_of_the_surgery_that_is_there(store, ledger, tmp_path, before, want, never):
    """G: 'inside another service's follow-up period' is answered by 25 for the day's procedure, by 24 for an earlier surgery."""
    if before:
        remit(store, trace=F.check_no(5), paid_on=dd(-10), payer="HUMANA TEST", claims=[{"pcn": F.claim_id(5), "status": "1", "cfi": "16", "lines": [
            ln(before[1], 1200, 700, [("CO", "45", 500)], svc=dd(-before[0]), lcn="1", allowed=700)]}])
    beside = () if before else (ln("17000", 90, 60, [("CO", "45", 30)], svc=dd(0), lcn="2", allowed=60),)
    refused(store, "99213", "96", "N525", signal="DENIED_NONCOVERED", beside=beside)
    action, all_ = step(store, ledger, tmp_path)
    assert f"with {want} on 99213" in action and f"{never} on 99213" not in all_, all_


# ---------------------------------------------------------------------------- a date or a note, and nothing sent (K, U7)
@pytest.mark.parametrize("work,first,sent", [
    (dict(kind="follow_up"), "Read the claim's notes in EMA, then follow up with Humana", False),
    (dict(kind="appeal", note_by="keywords"), "Read EMA's billing note first: it mentions the appeal", False),
    (dict(kind="appeal", note_by="ai"), "Follow up with Humana on the appeal", True)])
def test_a_passed_follow_up_with_nothing_sent_ends_in_the_refusals_own_step(store, ledger, tmp_path, work, first, sent):
    refused(store, "17000", "96", "N115", signal="DENIED_NONCOVERED")
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    fx = story._gather(store.conn, f, dd(60))
    st = {"work_state": "work_now", "rule": "follow_up_due", "state_basis": "a follow-up date set in EMA passed", "follow_up_on": dd(55),
          "work": dict(work, source="ar", date=dd(30), dated_by="first_seen")}
    action, _steps, _who = story._call_step(store.conn, f, fx, st, dd(60))
    assert action.startswith(first), action
    own = "compare the diagnosis billed for 17000 with the coverage policy"
    assert (own in action) is not sent, action
    if not sent:
        assert "If the notes show that nothing was sent" in action and "sent Apr 1, 2026" not in action, action


@pytest.mark.parametrize("known", ["a whole claim", "EMA's posting"])
def test_a_reason_with_no_kind_of_its_own_is_appealed_by_name(store, ledger, tmp_path, known):
    """CO-50 with no remark: "Appeal it" named neither the payer nor the code, where a line's own item says both."""
    if known == "a whole claim":
        whole(store, [("17110", None, "50", [], 210)], "50", "", actionable="appeal")
    else:
        posted(store, ["17110"], "50", "")
    action, all_ = step(store, ledger, tmp_path)
    assert action.startswith("Appeal to Humana for 17110: ") and "(CO-50)" in action and "Appeal it" not in all_, all_
    assert "The appeal needs " in all_ and "the visit note of Mar 2, 2026" in all_, all_


def test_every_new_kind_of_answer_has_its_step_and_the_official_meaning_of_its_codes():
    from remitwatch import codes
    for k in ("late", "unpriced", "counted", "level", "level_of_care", "network"):
        assert k in answer_steps._STEPS
    for c in ("M67", "N432", "N706", "MA04", "N179", "MA120", "M86", "N130"):
        assert codes.RARC.get(c), c
    assert set(ema_only.STEPS) >= {"no_reason", "no_remark", "duplicate", "late"}


# ------------------------------------------------------------------------ a treatment given over many days (W1, W2, W3)
def other_day(store, k: int, n: int, code: str, *, payer=HUM, paid=0.0, reason="197", mods=None, rmk=(), patient="MEMBER-TEST-1", on=None) -> str:
    """The same patient's line of `code`, `n` days from the item's, that the payer paid or refused."""
    cfi = {"medicare": "MB", "medicare_advantage": "16"}.get(payer["payer_kind"], "12")
    return remit(store, trace=F.check_no(k), paid_on=on or dd(n + 20), payer=payer["payer_name"], claims=[
        {"pcn": F.claim_id(k), "status": "1" if paid else "4", "cfi": cfi, "patient_id": patient, "lines": [
            ln(code, 600, paid, [("CO", "45", 600 - paid)] if paid else [("CO", reason, 600)], svc=dd(n), lcn="1", mods=mods, rmk=list(rmk), allowed=paid or None)]}])


@pytest.mark.parametrize("host", HOSTS)
def test_one_authorization_covers_the_whole_course(store, ledger, tmp_path, host):
    other_day(store, 2, -5, "77437", paid=300)
    other_day(store, 3, 3, "77437")
    other_day(store, 4, 4, "77280")
    other_day(store, 5, 6, "77437", reason="50")                                    # refused for another reason
    other_day(store, 6, -3, "77437", paid=300, patient="MEMBER-TEST-2")             # another patient's
    other_day(store, 7, -2, "77437", paid=300, payer=ANT)                           # another payer's
    refused(store, "77437", "197", signal="DENIED_AUTH", actionable="appeal")
    action, all_ = step(store, ledger, tmp_path, host)
    assert action.startswith("Find Humana's authorization for the whole radiation course and check that it lists 77437 and Mar 2, 2026"), action
    assert "though it paid 77437 of Feb 25, 2026 for the same patient" in action, action
    assert "in one letter for the 3 lines of the course it refused so (77437 of Mar 2, 2026, 77437 of Mar 5, 2026, 77280 of Mar 6, 2026)" in action, action
    assert "after the fact" not in all_ and "5 days before this one" in all_ and "Feb 27, 2026" not in all_, all_


@pytest.mark.parametrize("host", HOSTS)
def test_a_course_refused_the_same_way_twice_is_disputed_and_one_paid_since_is_left_out(store, ledger, tmp_path, host):
    other_day(store, 3, 3, "G6001")
    other_day(store, 4, 3, "G6001", paid=100, on=dd(40))
    refused(store, "77436", "197", signal="DENIED_AUTH", actionable="appeal", answers=(20, 45))
    action, all_ = step(store, ledger, tmp_path, host)
    assert "Humana has refused it 2 times the same way" in all_ and "sending the same claim again changes nothing" in all_, all_
    assert "one letter" not in action and "G6001" not in action, action


def test_a_visit_needs_no_authorization_when_the_drug_beside_it_does(store, ledger, tmp_path):
    whole(store, [("99213", "25", "197", [], 210), ("J0585", None, "197", [], 1300), ("96372", None, "197", [], 60)], "197")
    action, all_ = step(store, ledger, tmp_path)
    assert "authorization for the whole drug treatment and check that it lists J0585" in action, action
    assert "The visit 99213 needs no authorization" in all_ and "Only J0585 and 96372 need the number" in all_, all_
    store.conn.execute("DELETE FROM findings")
    whole(store, [("99213", None, "197", [], 210), ("17311", None, "197", [], 1300)], "197")
    _action, all_ = step(store, ledger, tmp_path)
    assert "The visit 99213 needs no authorization" in all_ and "with 25 on it if the note shows one. Only 17311 needs the number" in all_, all_


@pytest.mark.parametrize("host", HOSTS)
def test_a_course_under_a_coverage_policy_names_the_kx_and_the_day_it_paid(store, ledger, tmp_path, host):
    other_day(store, 2, -7, "77437", payer=MED, paid=300, mods="KX")
    refused(store, "77437", "96", "N115", payer=MED, signal="DENIED_NONCOVERED")
    action, all_ = step(store, ledger, tmp_path, host)
    assert action.startswith("Ask Medicare KY (CGS J15) for a reopening to add KX to 77437, by Jul 25, 2026: the patient's other lines of the course carry it "
                             "(77437 of Feb 23, 2026)"), action
    assert "A reopening does not hold the appeal's day" in all_ and "file a redetermination with the treatment record by Jul 25, 2026" in all_, all_
    assert "Medicare takes one until Mar 22, 2027, but if it refuses, the appeal has to go in by Jul 25, 2026." in all_, all_
    assert "Compare the diagnosis" not in all_, all_


@pytest.mark.parametrize("host", HOSTS)
def test_a_plans_policy_refusal_of_a_course_is_disputed_with_the_treatment_record(store, ledger, tmp_path, host):
    other_day(store, 2, 8, "77437", paid=300)
    refused(store, "77437", "50", "N386", signal="DENIED_MEDICAL_NECESSITY", actionable="appeal")
    action, all_ = step(store, ledger, tmp_path, host)
    assert "with the treatment record by" in action and "though it paid 77437 of Mar 10, 2026 for the same patient" in action, action
    assert "8 days after this one" in all_ and "KX" not in all_, all_


@pytest.mark.parametrize("host", HOSTS)
def test_over_the_payers_most_days_is_never_not_covered(store, ledger, tmp_path, host):
    other_day(store, 2, -14, "96910", paid=80, payer=ANT)
    refused(store, "96910", "96", "N362", signal="DENIED_NONCOVERED", payer=ANT)
    action, all_ = step(store, ledger, tmp_path, host)
    assert "with the record that shows why 96910 was needed again on Mar 2, 2026" in action and "it paid 96910 of Feb 16, 2026 for the same patient" in action, action
    assert "Check benefits" not in all_ and "not covered" not in all_.lower() and "right payer" not in all_, all_


def test_what_a_run_keeps_of_the_course_is_what_its_row_reads(store):
    other_day(store, 2, -5, "77437", paid=300)
    other_day(store, 3, 3, "77437")
    refused(store, "77437", "96", "N115", signal="DENIED_NONCOVERED")
    assert "Compare the diagnosis" in row_words(store)
    kept = states._ev(run_keeps(store))["other_days"]
    assert kept["paid"] == [["2026-02-25", [], "2026-03-17"]] and kept["refused"] == [], kept
    assert "the payer paid the same code for this patient on another day" in row_words(store)


# ---------------------------------------------------------------- one letter for several lesions (W4, W5), enrollment (W6)
@pytest.mark.parametrize("host", HOSTS)
def test_two_lesions_of_one_code_go_in_one_redetermination(store, ledger, tmp_path, host):
    refused(store, "17000", "151", payer=MED, signal="DENIED_FREQUENCY", actionable="appeal", beside=(
        ln("17000", 90, 0, [("CO", "151", 90)], svc=dd(0), lcn="2", mods="59"), ln("99213", 210, 90, [("CO", "45", 120)], svc=dd(0), lcn="3", allowed=90)))
    action, all_ = step(store, ledger, tmp_path, host)
    assert "for every line it refused so on this claim (17000, 17000-59) with the treatment record of each lesion" in action, action
    assert action.startswith("File a redetermination by Jul 25, 2026") and "name each lesion by its site and size" in all_, all_


@pytest.mark.parametrize("host", HOSTS)
def test_a_second_lesion_a_plan_calls_over_the_most_it_pays_is_named_as_one(store, ledger, tmp_path, host):
    refused(store, "11102", "119", payer=ANT, signal="DENIED_FREQUENCY", actionable="appeal", mods="59", beside=(
        ln("11102", 150, 90, [("CO", "45", 60)], svc=dd(0), lcn="2", allowed=90),))
    action, all_ = step(store, ledger, tmp_path, host)
    assert "with the treatment record of each lesion" in action and "each line of 11102 is a lesion of its own" in action, action
    assert "the most it pays for in that time was reached (CO-119)" in action, action


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("carc,rarc,more", [("B7", "N570", ""), ("208", "", ""), ("185", "N767", ""), ("16", "N255,N288", "specialty code (taxonomy)")])
def test_an_enrollment_refusal_goes_to_credentialing_and_nothing_on_the_claim_changes(store, ledger, tmp_path, host, carc, rarc, more):
    refused(store, "99213", carc, rarc, payer=KYM, signal="DENIED_PROVIDER", actionable="review")
    action, all_ = step(store, ledger, tmp_path, host)
    # (the specialty codes the claim lacks are a fault of its own: the comparison of 24 Dec 2026)
    wrong = "the claim lacks the practice's and the clinician's specialty code (taxonomy)" if more else "nothing else on it is wrong"
    assert action.startswith("Have credentialing confirm that the clinician and the practice were enrolled with") and wrong in action, action
    assert "ask for a start date that goes back to it" in all_ and more in all_ and "Appeal" not in action, all_


# ------------------------------------------------------------------------------------------------ one or two rows each (W7 to W9)
@pytest.mark.parametrize("signal", ["DENIED_PLAN_EXCLUSION", "DENIED_NONCOVERED"])
def test_a_problem_visit_taken_as_a_routine_exam_starts_with_its_diagnoses(store, ledger, tmp_path, signal):
    refused(store, "99213", "49", payer=MED, group="PR", signal=signal)
    action, all_ = step(store, ledger, tmp_path)
    assert action.startswith("Look at the order of the diagnoses on 99213 first") and "ask Medicare KY (CGS J15) for a reopening" in action, all_
    assert not action.startswith("Bill the patient") and "routine" in all_, all_


@pytest.mark.parametrize("host", HOSTS)
def test_a_reading_counted_in_a_full_code_the_payer_took_back_is_asked_for_again(store, ledger, tmp_path, host):
    for k, (n, paid, status) in enumerate([(10, 80, "1"), (50, -80, "22")], 2):
        remit(store, trace=F.check_no(k), paid_on=dd(n), payer="HUMANA TEST", claims=[{"pcn": F.claim_id(1), "status": status, "cfi": "16", "pccn": "PCN-9", "lines": [
            ln("88305", 150 if paid > 0 else -150, paid, [("CO", "45", 70 if paid > 0 else -70)], svc=dd(0), lcn="1", allowed=abs(paid))]}])
    refused(store, "88305", "97", signal="PROCEDURE_BUNDLED", category="bundling", actionable="appeal", mods="26")
    # (the payer still takes a claim: the part goes out again as a new one. Past that day it is asked instead: tests/test_a_cancelled_claim_is_...)
    action, all_ = step(store, ledger, tmp_path, host)
    assert action.startswith("Send 88305-26 again as a new claim by May 31, 2026") and "took that payment back on Apr 21, 2026" in action, all_
    # paid again since, as a correction does: the full code's payment stands, and the refusal with it
    remit(store, trace=F.check_no(9), paid_on=dd(55), payer="HUMANA TEST", claims=[{"pcn": F.claim_id(1), "status": "1", "cfi": "16", "pccn": "PCN-9", "lines": [
        ln("88305", 150, 80, [("CO", "45", 70)], svc=dd(0), lcn="1", allowed=80)]}])
    action, all_ = step(store, ledger, tmp_path)
    assert "work 88305-26 again" not in all_ and "88305-26 again as a new claim" not in all_, all_


@pytest.mark.parametrize("host", HOSTS)
def test_a_line_left_without_the_59_its_paid_days_carried_gets_it(store, ledger, tmp_path, host):
    other_day(store, 2, -2, "G6001", paid=60, mods="59")
    refused(store, "G6001", "97", signal="PROCEDURE_BUNDLED", category="bundling", actionable="appeal")
    action, all_ = step(store, ledger, tmp_path, host)
    assert "modifier 59 to G6001" in action and "Humana paid G6001 of Feb 28, 2026 for the same patient with 59 on it" in action, all_


@pytest.mark.parametrize("host", HOSTS)
def test_an_add_on_said_to_have_no_main_code_names_the_one_the_payer_paid(store, ledger, tmp_path, host):
    refused(store, "17003", "16", "MA66", signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit",
            beside=(ln("17000", 90, 60, [("CO", "45", 30)], svc=dd(0), lcn="2", allowed=60),))
    action, all_ = step(store, ledger, tmp_path, host)
    assert "it paid 17000, the code 17003 adds to, on the same claim" in action, all_


@pytest.mark.parametrize("host", HOSTS)
def test_a_late_claim_first_sent_to_another_payer_rests_on_that_payers_refusal(store, ledger, tmp_path, host):
    remit(store, trace=F.check_no(5), paid_on=dd(30), payer="AETNA TEST", claims=[{"pcn": F.claim_id(1), "status": "4", "cfi": "12", "received": dd(9), "lines": [
        ln("17000", 210, 0, [("CO", "109", 210)], svc=dd(0), lcn="1")]}])
    late, = answers(store, (430, 0, [("CO", "29", 210)], {}))
    on_line(store, late, "29", signal="DENIED_TIMELY_FILING", day=430)
    action, all_ = step(store, ledger, tmp_path, host, today=440)
    assert "the claim was first filed with Aetna on Mar 11, 2026, which refused it on Apr 1, 2026. That refusal is the ground" in action, all_
    assert "acceptance report" not in action and "Never say that the claim reached Humana in time" in all_, all_


FEW = {
    "a drug with no JZ or JW": (dict(code="J0585", carc="4", signal="DENIED_CODING", actionable="correct_and_resubmit"), ["Add JZ to J0585 if the drug came from a single-dose vial"], []),
    "the practice's address": (dict(code="99213", carc="16", rarc="N258", signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit"), ["address"], ["Supply what the remark asks for"]),
    "nothing allowed on an HMO": (dict(code="99213", carc="45", signal="HMO_ZERO_ALLOWED", evidence={}, original_procedure_code="99214"),
                                  ["Ask Humana why 99213 of Mar 2, 2026 was priced at $0 (billed as 99214, answered as 99213)", "Sep 18, 2026"], ["Read the reason"]),
    "a visit folded into light treatment": (dict(code="96910", carc="97", signal="CODE_CHANGED", original_procedure_code="99213"),
                                            ["Humana counted the visit 99213 in the day's 96910", "add 25 to 99213"], ["Compare the note with both codes"]),
    "foot care for feet at risk": (dict(code="G0127", carc="96", signal="DENIED_NONCOVERED"), ["pays G0127 only for feet at risk", "if not, let it go"], ["right payer"]),
}


@pytest.mark.parametrize("name", FEW)
def test_the_step_of_the_answers_seen_once_or_twice(store, ledger, tmp_path, name):
    how, says, never = FEW[name]
    refused(store, **dict(how))
    action, all_ = step(store, ledger, tmp_path)
    for w in says:
        assert w in action, (w, action)
    for w in never:
        assert w not in all_, (w, all_)


def test_a_whole_claims_visit_that_carried_24_names_the_surgery_it_stands_against(store, ledger, tmp_path):
    remit(store, trace=F.check_no(5), paid_on=dd(-10), payer="HUMANA TEST", claims=[{"pcn": F.claim_id(5), "status": "1", "cfi": "16", "lines": [
        ln("14040", 1200, 700, [("CO", "45", 500)], svc=dd(-30), lcn="1", allowed=700)]}])
    whole(store, [("99212", "24", "97", ["M144"], 110)], "97", "M144")
    action, all_ = step(store, ledger, tmp_path)
    assert "14040 of Jan 31, 2026" in all_ and "99212 went out with 24" in all_, all_
    assert "add 24" not in all_ and action.startswith("If the visit note of Mar 2, 2026 shows a problem unrelated to the 14040") and "dispute the denial with it by" in action, action


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("payer,rarc", [(HUM, "M127"), (HUM, "N706"), (MED, "M127")], ids=["records", "documentation", "records at Medicare"])
def test_the_verdict_never_offers_a_corrected_claim_where_the_step_sends_the_records(store, ledger, tmp_path, host, payer, rarc):
    """Row 96: "You can still send a corrected claim" stood above a step that sends the records the payer asked for."""
    refused(store, "99214", "252", rarc, payer=payer, signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit")
    out = told(store, ledger, tmp_path, host, dd(60))
    says, action = out["verdict"]["sentence"], out["next_step"]["action"]
    assert "corrected claim" not in says and "corrected claim" not in action and says.count(" can still ") <= 1, (says, action)


@pytest.mark.parametrize("code,rarc,says", [("17000", "M64", "the diagnos"), ("J0585", "M119", "NDC")])
def test_the_detail_the_remark_asks_for_is_named(store, ledger, tmp_path, code, rarc, says):
    """E: M64 is about one of the further diagnoses, M119 about the drug's NDC: neither is "what the remark asks for"."""
    refused(store, code, "16", rarc, signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit")
    action, all_ = step(store, ledger, tmp_path)
    assert says in action and "what the remark asks for" not in all_ and "corrected claim" in all_, all_
