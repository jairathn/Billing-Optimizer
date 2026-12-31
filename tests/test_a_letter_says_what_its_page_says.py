"""
An item's letter asks for what its own page tells the biller to ask for (remitwatch/answer_letters.py).

The reading of 31 Dec 2026: each of the 935 letters the billers' list offers, beside its page. 306 said something else. The page of a refused
radiation session said "one letter for the 14 lines of the course", and the letter had one line; a claim refused until the record comes was argued
as "medically necessary"; a payment taken back was not mentioned; a refusal as too many units was answered as "a covered benefit"; a price of $0
had no ground at all. Each kind of answer below is an invented item, told on the server's store and on the dashboard's copy. Invented data only.
"""
from __future__ import annotations

import io
import json
import re
import sqlite3

import pytest

from remitwatch import answer_letters, answer_steps, appeals, fax, notes, states, x12_837
from remitwatch.archive_rules import ANY_PAYER
from tests import ema_fixtures as F
from tests.test_guard_a import send_837
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import item, line_key, ln, remit
from tests.test_step_by_answer import ANT, HOSTS, HUM, KYM, MED, dd, refused, told, words
from tests.test_step_of_every_refusal import other_day, run_keeps, step, whole
from tests.test_story import _env, dashboard_copy, ledger  # noqa: F401  (fixtures, as the suite imports them)

UHC = dict(payer_name="UHC TEST", payer_group="UnitedHealthcare", payer_kind="commercial")
UMR = dict(payer_name="UMR TEST", payer_group="UMR (UnitedHealthcare TPA)", payer_kind="commercial")


def packet(store, tmp_path, host="server", today=60, clinical=None) -> dict:
    """The item's letter as the site builds it: from the item and the facts its page reads."""
    if host != "server":
        run_keeps(store)
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    f["evidence"] = states._ev(f)

    def build(conn):
        d = {"finding": f, "remit": {}, "claim": {}, "lines": []}
        d.update(answer_letters.facts(conn, f, dd(today)))
        return appeals.build_packet(d, clinical=clinical)
    if host == "server":
        return build(store.conn)
    mem = dashboard_copy(store, tmp_path)
    try:
        return build(mem.conn)
    finally:
        mem.close()


def letter(store, tmp_path, host="server", **kw) -> str:
    """The letter's text from its subject to the action it asks for: the part that argues this item."""
    text = packet(store, tmp_path, host, **kw)["letter"]
    return text[text.index("Re: "):text.index("\n", text.index("Requested action:"))]


def numbered(text: str) -> list[str]:
    return re.findall(r"^  \d+\. (.*)$", text, re.M)


def never(text: str, *said: str) -> None:
    for x in said:
        assert x not in text, (x, text)


# -------------------------------------------------------------------------- one letter for the whole course
def course(store, days: int, payer=HUM, carc="197", code="G6001") -> None:
    """A course of `days` more sessions after the item's own, each refused as not authorized on a claim of its own, and one paid before them."""
    other_day(store, 2, -4, code, paid=80, payer=payer)
    for n in range(1, days + 1):
        other_day(store, 10 + n, n, code, reason=carc, payer=payer)
    refused(store, code, carc, signal="DENIED_AUTH", actionable="appeal", payer=payer)


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("n", (3, 16))
def test_the_page_and_the_letter_of_a_course_count_every_session_refused(store, ledger, tmp_path, host, n):
    """Pages said 13 where the remittances held 14 to 17: the list a run keeps was cut at twelve other days, and the letter had one line."""
    course(store, n)
    action, _all = step(store, ledger, tmp_path, host)
    assert f"in one letter for the {n + 1} lines of the course it refused so" in action, action
    text = letter(store, tmp_path)
    rows = numbered(text)
    assert len(rows) == n + 1 and rows[0].startswith("HCPCS G6001 on Mar 2, 2026") and f"{n + 1} services" in text.split("\n")[0], text
    assert rows[-1].startswith(f"HCPCS G6001 on {states.day(dd(n))}") and f"reprocess the {n + 1} services listed above" in text, text
    assert "The plan paid HCPCS G6001 of Feb 26, 2026 for the same patient on its remittance of Mar 18, 2026" in text, text
    assert "[authorization number" in text and "of the course" in text, text
    never(text, "$0.00", "did not require prior authorization", "[State the basis")


def test_each_session_of_the_letter_names_its_claim_its_charge_and_its_refusal(store, ledger, tmp_path):
    course(store, 2)
    text = letter(store, tmp_path)
    second = numbered(text)[1]
    assert "billed $600.00" in second and f"account number {F.claim_id(11)}" in second and f"remittance of {states.day(dd(21))}" in second, second
    assert f"Patient account (claim) number: {F.claim_id(1)} and those listed below" in text, text
    assert f"Dates of service: {dd(0)} to {dd(2)}, each listed below" in text, text


def test_the_dashboards_copy_lists_the_sessions_a_run_kept(store, tmp_path):
    """The copy holds no line of the patient's other claims: the letter still lists each session by its code and day."""
    course(store, 3)
    text = letter(store, tmp_path, "dashboard copy")
    assert [x.split(" (")[0].split(",")[0] for x in numbered(text)] == [f"HCPCS G6001 on {states.day(dd(n)).split(',')[0]}" for n in range(4)], text
    assert "The plan paid HCPCS G6001 of Feb 26, 2026" in text, text


def test_a_course_asks_for_the_sum_where_every_session_has_its_price(store, tmp_path):
    course(store, 2)
    keys = [r[0] for r in store.conn.execute("SELECT line_key FROM lines WHERE service_date > ? AND paid_cents = 0 ORDER BY service_date", (dd(0),))]
    for i, k in enumerate(keys):
        item(store, finding_id=f"G{i}", signal="DENIED_AUTH", procedure_code="G6001", carc="197", expected_cents=9900, line_key=k, claim_key=k.rsplit("-", 1)[0],
             service_date=dd(i + 1), patient_control_number=F.claim_id(11 + i), **HUM)
    assert "pay the allowed amount of each, $297.00 in all" in letter(store, tmp_path)
    store.conn.execute("UPDATE findings SET expected_cents=NULL WHERE finding_id='G1'")
    text = letter(store, tmp_path)
    assert "pay the plan's allowed amount for each" in text, text
    never(text, "in all")


def test_one_session_alone_keeps_its_own_day_and_price(store, tmp_path):
    refused(store, "G6001", "197", signal="DENIED_AUTH", actionable="appeal")
    text = letter(store, tmp_path)
    assert "HCPCS G6001 on the date of service above was denied with reason code 197" in text and "course of radiation treatment" in text, text
    assert not numbered(text) and "pay the allowed amount of $99.00" in text and "Date of service: 2026-03-02" in text, text


def test_a_code_the_owner_set_aside_is_not_asked_for(store, ledger, tmp_path):
    """The owner's rule for hyperthermia: nobody chases it, so neither the page's count nor the letter holds it."""
    from remitwatch import actions
    other_day(store, 11, 1, "77436")
    other_day(store, 12, 1, "77600")
    refused(store, "77437", "197", signal="DENIED_AUTH", actionable="appeal")
    action, _all = step(store, ledger, tmp_path)
    assert "for the 3 lines" in action and "77600" in action, action
    actions.apply_hide_rule(store.conn, {"payer_group": ANY_PAYER, "signal": "*", "code": "77600", "actor": "the owner", "at": dd(1)})
    assert actions.owner_codes(store.conn) == {"77600"}
    action, _all = step(store, ledger, tmp_path)
    assert "for the 2 lines" in action and "77600" not in action, action
    text = letter(store, tmp_path)
    assert len(numbered(text)) == 2 and "77600" not in text, text


def test_an_injection_refused_as_not_authorized_speaks_of_its_drug(store, tmp_path):
    refused(store, "96372", "197", signal="DENIED_AUTH", actionable="appeal", beside=(ln("J2327", 900, 0, [("CO", "197", 900)], svc=dd(0), lcn="2"),))
    text = letter(store, tmp_path)
    assert "CPT 96372 is the injection of J2327" in text and "[authorization number" in text, text
    never(text, "session", "radiation")


# ------------------------------------------------------------------ several lines of one claim refused as too many
@pytest.mark.parametrize("host", HOSTS)
def test_one_letter_asks_for_every_line_the_payer_called_too_many(store, ledger, tmp_path, host):
    other_day(store, 2, -7, "77436", paid=60, payer=MED)
    refused(store, "77436", "151", payer=MED, signal="DENIED_FREQUENCY", actionable="appeal", units=2,
            beside=(ln("77436", 200, 0, [("CO", "151", 200)], svc=dd(0), lcn="2", mods="59"), ln("77437", 300, 0, [("CO", "151", 300)], svc=dd(0), lcn="3", mods="KX"),
                    ln("99213", 150, 70, [("CO", "45", 80)], svc=dd(0), lcn="4", allowed=70)))
    action, _all = step(store, ledger, tmp_path, host)
    assert "for every line it refused so on this claim" in action, action
    text = letter(store, tmp_path, host)
    if host == "server":
        rows = numbered(text)
        assert [x.split(",")[0] for x in rows] == ["CPT 77436", "CPT 77436-59", "CPT 77437-KX"] and "2 units" in rows[0], text
        assert "3 services" in text.split("\n")[0] and text.split("\n")[0].startswith("Re: Request for redetermination"), text
        assert "each unit" in text and "[the site and size of each lesion" in text, text
    assert "paid CPT 77436 of Feb 23, 2026 for the same patient" in text, text
    never(text, "99213", "fractions or sessions and the policy", "$0.00")


def test_extra_mohs_stages_are_counted_by_the_maps(store, tmp_path):
    refused(store, "17312", "151", payer=MED, signal="DENIED_FREQUENCY", actionable="appeal", units=3)
    text = letter(store, tmp_path)
    assert "counts the stages after the first of each tumor" in text and "3 extra stages" in text and "maps" in text, text
    never(text, "lesion of its own")


def test_a_reviewed_note_takes_the_place_of_the_prompt(store, tmp_path):
    refused(store, "17000", "151", payer=MED, signal="DENIED_FREQUENCY", actionable="appeal")
    text = letter(store, tmp_path, clinical=["A new scaly lesion on the left ear."])
    assert "  A new scaly lesion on the left ear." in text and not fax.letter_blanks(text.split("Requested action")[0].split("Remittance:")[1].split("\n", 1)[1]), text


# --------------------------------------------------------------------------------------- the whole charge as a reduction
@pytest.mark.parametrize("host", HOSTS)
def test_a_price_of_nothing_is_one_request_to_price_every_line(store, tmp_path, host):
    refused(store, "17000", "45", payer=ANT, signal="DENIED_OTHER", beside=(
        ln("17003", 150, 0, [("CO", "45", 150)], svc=dd(0), lcn="2"), ln("99213", 210, 90, [("CO", "45", 120)], svc=dd(0), lcn="3", allowed=90)))
    text = letter(store, tmp_path, host)
    if host == "server":
        assert [x.split(",")[0] for x in numbered(text)] == ["CPT 17000", "CPT 17003"], text
    assert "allowed nothing" in text and "gave no other reason" in text and "fee schedule in effect on the date of service" in text, text
    assert "no rate is loaded" in text, text
    never(text, "[State the basis", "99213", "medically necessary")


def test_a_code_no_remittance_shows_paid_quotes_the_fee_schedule_and_no_usual_price(store, tmp_path):
    refused(store, "11401", "45", payer=ANT, signal="DENIED_OTHER", evidence={"payer_has_no_rate": True})
    text = letter(store, tmp_path)
    never(text, "$99.00", "other payments", "[State the basis")
    assert "at the plan's rate" in text, text


def test_the_letter_works_the_payers_newest_answer_as_the_page_does(store, ledger, tmp_path):
    """Refused as filed late, then answered again with the whole charge as the contract's reduction: the page asks for the price."""
    refused(store, "17311", "29", payer=ANT, signal="DENIED_TIMELY_FILING", actionable="review")
    remit(store, trace=F.check_no(8), paid_on=dd(45), payer=ANT["payer_name"], claims=[{"pcn": F.claim_id(1, sub=1), "status": "1", "cfi": "12", "pccn": "PCN-NEW", "lines": [
        ln("17311", 210, 0, [("CO", "45", 210)], svc=dd(0), lcn="1")]}])
    action, _all = step(store, ledger, tmp_path)
    assert "price 17311" in action, action
    got = packet(store, tmp_path)["letter"]
    assert "allowed nothing" in got and "Time limit" not in got and f"dated {dd(45)}" in got and "Payer claim number: PCN-NEW" in got, got


# ------------------------------------------------------------------------------------------------ the paper it asked for
@pytest.mark.parametrize("host", HOSTS)
def test_a_request_for_the_record_is_answered_with_the_record(store, tmp_path, host):
    refused(store, "17000", "252", "M127", payer=ANT, signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit")
    got = packet(store, tmp_path, host)
    text = got["letter"]
    assert "Records the plan asked for: CPT 17000" in text and "remark M127: Missing patient medical record" in text, text
    assert "It asked for the medical record. Attached: the visit note and the procedure note of Mar 2, 2026." in text and "It is not a corrected claim" in text, text
    assert any("he visit note and the procedure note of Mar 2, 2026" in x for x in got["attachments"]), got["attachments"]
    never(text, "medically necessary", "supports the service billed:", "first-level provider payment dispute", "Provider Appeals")


def test_original_medicare_gets_the_record_with_a_redetermination(store, tmp_path):
    refused(store, "17000", "252", "M127", payer=MED, signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit")
    text = letter(store, tmp_path)
    assert text.startswith("Re: Request for redetermination") and "Attached: the visit note" in text, text


@pytest.mark.parametrize("host", HOSTS)
def test_a_request_for_the_first_insurers_answer_names_it_and_what_it_paid(store, ledger, tmp_path, host):
    remit(store, trace=F.check_no(5), paid_on=dd(12), payer=MED["payer_name"], claims=[{"pcn": F.claim_id(1), "status": "1", "cfi": "MB", "lines": [
        ln("17000", 210, 60, [("CO", "45", 135), ("PR", "2", 15)], svc=dd(0), lcn="1", allowed=75)]}])
    refused(store, "17000", "252", "MA04", payer=ANT, signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit", answers=(30,))
    got = packet(store, tmp_path, host)
    text = got["letter"]
    if host == "server":
        assert "answered this claim first, on Mar 14, 2026: it paid $60.00 and left $15.00. Its remittance is attached" in text, text
        assert any("remittance of Mar 14, 2026" in x for x in got["attachments"]), got["attachments"]
    assert "It asked for the other insurer's answer" in text, text
    never(text, "medically necessary", "the visit note and the procedure note", *(("explanation of benefits",) if host == "server" else ()))


def test_a_paper_nobody_named_is_left_to_the_person(store, tmp_path):
    whole(store, [("17000", None, "226", ["N706"], 210)], "226", "N706", payer=ANT, actionable="correct_and_resubmit")
    text = letter(store, tmp_path)
    assert "[the paper" in text and "N706" in text, text
    never(text, "[State the basis")


# ------------------------------------------------------------------------------------------------ paid, then taken back
def turned(store, code: str, carc: str | None, rmk=(), *, payer=ANT, mods=None, paid=120.0) -> None:
    """Paid on day 20, taken back on day 70 and refused then for `carc` (None: no reason given)."""
    cfi = {"medicare": "MB", "medicare_advantage": "16"}.get(payer["payer_kind"], "12")
    remit(store, trace=F.check_no(1), paid_on=dd(20), payer=payer["payer_name"], claims=[{"pcn": F.claim_id(1), "status": "1", "cfi": cfi, "received": dd(8), "lines": [
        ln(code, 210, paid, [("CO", "45", 210 - paid)], svc=dd(0), lcn="1", allowed=paid, mods=mods)]}])
    remit(store, trace=F.check_no(2), paid_on=dd(70), payer=payer["payer_name"], claims=[
        {"pcn": F.claim_id(1), "status": "22", "cfi": cfi, "lines": [ln(code, -210, -paid, [("CO", "45", -(210 - paid))], svc=dd(0), lcn="1", mods=mods)]}])
    tk = remit(store, trace=F.check_no(3), paid_on=dd(70), payer=payer["payer_name"], claims=[
        {"pcn": F.claim_id(1), "status": "4", "cfi": cfi, "lines": [ln(code, 210, 0, [("CO", carc or "A1", 210)], svc=dd(0), lcn="1", rmk=list(rmk), mods=mods)]}])
    item(store, signal="DENIED_TIMELY_FILING" if carc == "29" else "DENIED_OTHER", category="denial", carc=carc, carc_group="CO", rarc=",".join(rmk) or None,
         actionable="review", title="Denied", procedure_code=code, billed_code=code, modifiers=mods, charge_cents=21000, expected_cents=9900, shortfall_cents=9900,
         payment_date=dd(70), service_date=dd(0), appeal_deadline=dd(250), line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk, **payer)


@pytest.mark.parametrize("host", HOSTS)
def test_a_payment_taken_back_as_late_is_its_own_proof(store, ledger, tmp_path, host):
    turned(store, "88305", "29")
    action, _all = step(store, ledger, tmp_path, host, today=90)
    assert "took the payment back" in action, action
    text = letter(store, tmp_path, host, today=90)
    assert "The plan paid $120.00 for CPT 88305 of the date of service above on its remittance of Mar 22, 2026" in text, text
    assert "took the payment back" in text and "May 11, 2026" in text and "the proof of timely filing" in text, text
    assert "received on Mar 10, 2026" in text and "restore the payment of $120.00" in text, text
    never(text, "Clearinghouse acceptance", "277CA")


def test_a_payment_taken_back_over_a_missing_modifier_names_the_modifier(store, ledger, tmp_path):
    turned(store, "14021", "97", ["N19"], payer=HUM)
    text = letter(store, tmp_path, today=90)
    assert "took the payment back" in text and "remark N19" in text and "restore the payment of $120.00" in text, text
    assert "[what the note shows" in text, text
    never(text, "National Correct Coding Initiative procedure-to-procedure edit")


# ------------------------------------------------------------------------------------------------ filed too late
def test_the_payers_own_earlier_answer_is_the_proof_of_filing(store, ledger, tmp_path):
    refused(store, "99203", "16", "N290", payer=ANT, signal="DENIED_MISSING_INFO")
    store.conn.execute("DELETE FROM findings")
    refused(store, "99203", "29", payer=ANT, signal="DENIED_TIMELY_FILING", answers=(120,))
    action, _all = step(store, ledger, tmp_path, today=140)
    assert "it answered an earlier claim for this service itself on Mar 22, 2026" in action, action
    text = letter(store, tmp_path, today=140)
    assert "The plan answered an earlier claim for this service itself on its remittance of Mar 22, 2026" in text and "PCN-0" in text, text
    never(text, "277CA", "medically necessary")


def test_a_claim_first_filed_with_another_payer_never_says_it_came_in_time(store, ledger, tmp_path):
    refused(store, "99203", "109", payer=MED, signal="DENIED_NONCOVERED")
    store.conn.execute("DELETE FROM findings")
    refused(store, "99203", "29", payer=UHC, signal="DENIED_TIMELY_FILING", answers=(150,))
    action, _all = step(store, ledger, tmp_path, today=160)
    assert "was first filed with" in action, action
    text = letter(store, tmp_path, today=160)
    assert "was first filed with" in text and "refused it on Mar 22, 2026" in text and "count its filing limit from that day" in text, text
    never(text, "within the filing limit", "277CA", "in time")


def test_a_claim_sent_inside_the_limit_names_the_day_and_the_report(store, ledger, tmp_path):
    refused(store, "99203", "29", payer=ANT, signal="DENIED_TIMELY_FILING", answers=(120,))
    send_837(store, day=dd(5), payer="BLUE CROSS TEST", payer_id="BCT01", code="99203", svc=dd(0))
    action, _all = step(store, ledger, tmp_path, today=140)
    assert "277CA" in action and "Mar 7, 2026" in action + _all, action
    text = letter(store, tmp_path, today=140)
    assert "was first sent on Mar 7, 2026" in text and "277CA" in text and "[the day the report shows" in text, text
    never(text, "medically necessary")


# ------------------------------------------------------------------------------------ units, place, the main service
@pytest.mark.parametrize("host", HOSTS)
def test_too_many_days_is_answered_with_why_the_day_was_needed(store, ledger, tmp_path, host):
    other_day(store, 2, -10, "77280", paid=200, payer=UHC)
    refused(store, "77280", "96", "N362", payer=UHC, signal="DENIED_NONCOVERED")
    action, _all = step(store, ledger, tmp_path, host)
    assert "why 77280 was needed again on Mar 2, 2026" in action, action
    text = letter(store, tmp_path, host)
    assert "CPT 77280 was needed again on that day: [" in text and "The plan paid CPT 77280 of Feb 20, 2026" in text, text
    never(text, "covered benefit", "bill the patient", "billed to the patient")


def test_several_units_are_counted_in_the_letter(store, tmp_path):
    refused(store, "J7345", "96", "N362", signal="DENIED_NONCOVERED", units=50)
    text = letter(store, tmp_path)
    assert "50 units" in text and "[how many" in text, text
    never(text, "covered benefit")


@pytest.mark.parametrize("host", HOSTS)
def test_a_service_said_to_be_the_facilitys_says_that_there_was_no_stay(store, tmp_path, host):
    refused(store, "88305", "97", "M97", payer=MED, signal="PROCEDURE_BUNDLED", actionable="appeal", category="bundling")
    text = letter(store, tmp_path, host)
    assert "was not staying in a hospital or a nursing facility" in text and "eligibility" in text and "in the office" in text, text
    never(text, "National Correct Coding Initiative", "see remittance")


@pytest.mark.parametrize("host", HOSTS)
def test_an_add_on_quotes_the_payment_of_its_main_service(store, ledger, tmp_path, host):
    refused(store, "77439", "B15", signal="DENIED_MISSING_PRIMARY", actionable="review", beside=(ln("77436", 200, 90, [("CO", "45", 110)], svc=dd(0), lcn="2", allowed=90),))
    action, _all = step(store, ledger, tmp_path, host)
    assert "paid 77436" in action, action
    text = letter(store, tmp_path, host)
    assert "The plan paid CPT 77436" in text and "on the same claim" in text and "Mar 22, 2026" in text, text
    never(text, "is also being appealed", "$0.00")


def test_a_drug_with_no_code_of_its_own_is_named(store, tmp_path):
    refused(store, "J3490", "45", payer=ANT, signal="DENIED_OTHER")
    store.conn.execute("UPDATE findings SET expected_cents=NULL, shortfall_cents=NULL")
    text = letter(store, tmp_path)
    assert "[name" in text and "National Drug Code" in text and "invoice" in text, text
    never(text, "$0.00", "[State the basis")


def test_an_office_visit_needs_no_authorization_of_its_own(store, tmp_path):
    refused(store, "99214", "197", signal="DENIED_AUTH", actionable="appeal", mods="25", beside=(ln("J2327", 900, 0, [("CO", "197", 900)], svc=dd(0), lcn="2"),))
    text = letter(store, tmp_path)
    assert "An office visit needs no authorization of its own" in text and "J2327" in text, text
    never(text, "retroactive", "authorized under reference number")


@pytest.mark.parametrize("host", HOSTS)
def test_a_missing_laboratory_certificate_is_given_by_its_number(store, tmp_path, host):
    refused(store, "81025", "16", "MA120", payer=UHC, signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit", state_rule="open_late", late_kind="appeal")
    text = letter(store, tmp_path, host)
    assert "CLIA" in text and "[the laboratory's CLIA certificate number]" in text and "with that certificate number" in text, text
    never(text, "The claim was billed correctly", "as billed")


# ------------------------------------------------------------------------------------------------ whole claims
@pytest.mark.parametrize("host", HOSTS)
def test_a_whole_claim_refused_as_part_of_another_service_says_why_its_line_stands_alone(store, tmp_path, host):
    whole(store, [("88305", None, "231", [], 190)], "231", payer=ANT, kept=True)
    text = letter(store, tmp_path, host)
    assert "the reading of a specimen of its own" in text and "CPT 88305" in text, text
    never(text, "[State the basis")


def test_a_whole_claims_letter_names_its_services(store, tmp_path):
    whole(store, [("99213", None, "50", [], 210), ("17000", None, "50", [], 90)], "50", payer=ANT, kept=True)
    text = letter(store, tmp_path)
    assert "CPT 99213" in text and "CPT 17000" in text, text
    never(text, "The service(s) on the date of service above")


# ------------------------------------------------------------------------------------------- words every letter shares
def test_every_remark_is_given_with_its_own_words(store, tmp_path):
    refused(store, "17000", "96", "N115,N386", signal="DENIED_NONCOVERED")
    text = letter(store, tmp_path)
    assert "remarks N115: Decision based on a Local Coverage Determination (LCD); N386: Decision based on a National Coverage Determination (NCD)" in text, text


@pytest.mark.parametrize("ev, want", [
    ({"basis": "Humana usual 2026 rate for 17000 (physician, n=48)", "usual_n": 48}, "as 48 of its other payments to this practice in 2026 show"),
    ({"basis": "Humana usual 2026 rate for 17000 (nonphysician, n=9); this clinician's own rate, the PA/NP 85% of it (n=9)", "usual_n": 9},
     "as its other payments to this practice in 2026 show, at the 85% of it this plan pays a physician assistant or nurse practitioner"),
    ({"basis": "Humana's own 2026 rate for 17000 in its setting (facility)"}, "as its other payments to this practice in 2026 show for a service done in a facility"),
])
def test_the_usual_price_is_told_in_plain_words(store, tmp_path, ev, want):
    item(store, signal="UNDERPAID_VS_OWN_RATE", category="underpayment", procedure_code="17000", billed_code="17000", carc=None, allowed_cents=5000, paid_cents=4000,
         expected_cents=9900, shortfall_cents=4900, service_date=dd(0), payment_date=dd(20), evidence=ev, **HUM)
    text = letter(store, tmp_path)
    assert want in text, text
    never(text, "n=", "(physician", "nonphysician", "usual 2026 rate for")


def test_a_second_procedures_half_is_not_called_the_usual_price(store, tmp_path):
    item(store, signal="MPPR_EXCESS", category="underpayment", procedure_code="17000", billed_code="17000", modifiers="59", carc="59", allowed_cents=1200, paid_cents=960,
         expected_cents=2450, shortfall_cents=1250, service_date=dd(0), payment_date=dd(20),
         evidence={"basis": "Humana usual 2026 rate for 17000 (physician, n=30)", "rank": 2, "pct_of_usual": 0.245, "policy_pct": 0.5}, **HUM)
    text = letter(store, tmp_path)
    assert "half of the plan's usual $49.00" in text and "n=30" not in text, text
    never(text, "The plan's usual allowed amount for this code and provider type is $24.50")


def test_a_bundled_line_never_names_itself_or_sends_the_reader_to_the_remittance(store, tmp_path):
    refused(store, "69100", "97", signal="PROCEDURE_BUNDLED", actionable="appeal", category="bundling", evidence={"same_day_codes": ["69100", "11102"]})
    text = letter(store, tmp_path)
    assert "another service (11102)" in text, text
    store.conn.execute("DELETE FROM findings")
    refused(store, "69100", "97", signal="PROCEDURE_BUNDLED", actionable="appeal", category="bundling", evidence={"same_day_codes": []})
    never(letter(store, tmp_path), "see remittance", "()")


def test_no_letter_asks_for_nothing(store, tmp_path):
    item(store, signal="DOWNCODE_LEVEL_DENIED", category="downcoding", procedure_code="99214", billed_code="99214", carc="150", allowed_cents=0, paid_cents=0,
         expected_cents=None, shortfall_cents=None, service_date=dd(0), payment_date=dd(20), **HUM)
    never(letter(store, tmp_path), "$0.00")


# --------------------------------------------------------------------------------- the second insurer, the clinician
def test_a_letter_to_the_second_insurer_encloses_the_firsts_remittance(store, tmp_path):
    remit(store, trace=F.check_no(5), paid_on=dd(12), payer=MED["payer_name"], claims=[{"pcn": F.claim_id(1), "status": "1", "cfi": "MB", "lines": [
        ln("17000", 210, 60, [("CO", "45", 135), ("PR", "1", 15)], svc=dd(0), lcn="1", allowed=75)]}])
    refused(store, "17000", "50", payer=ANT, signal="DENIED_MEDICAL_NECESSITY", actionable="appeal", answers=(30,))
    got = packet(store, tmp_path)
    assert "answered this claim first, on Mar 14, 2026: it paid $60.00 and left $15.00" in got["letter"], got["letter"]
    assert any("remittance of Mar 14, 2026" in x for x in got["attachments"]), got["attachments"]


def clinician(store, npi="1777777772", name=("TESTDOC", "ANNA")) -> None:
    """The claim as sent names its clinician; the remittance of another claim names them too, so the number is a person's."""
    x12_837.ensure_schema(store.conn)
    store.conn.execute("INSERT INTO claims_837 (claim_837_key, file_sha256, patient_control_number, frequency_code, bht_created, rendering_npi, service_date) "
                       "VALUES ('C837-1', 'f', ?, '1', ?, ?, ?)", (F.claim_id(1), dd(3).replace("-", ""), npi, dd(0)))
    tk = remit(store, trace=F.check_no(9), paid_on=dd(9), claims=[{"pcn": F.claim_id(9), "status": "1", "lines": [ln("99213", 150, 90, [("CO", "45", 60)], svc=dd(1), lcn="1", allowed=90)]}])
    if npi:
        store.conn.execute("UPDATE claims SET rendering_provider_npi=?, rendering_provider_last=?, rendering_provider_first=? WHERE transaction_key=?", (npi, *name, tk))
    store.conn.commit()


def practice(store, npi: str) -> None:
    """Remittances that give the practice's own number, under its own name, as the clinician of three other claims."""
    for i in range(3):
        tk = remit(store, trace=F.check_no(20 + i), paid_on=dd(9), claims=[{"pcn": F.claim_id(20 + i), "status": "1", "lines": [
            ln("99213", 150, 90, [("CO", "45", 60)], svc=dd(1), lcn="1", allowed=90)]}])
        store.conn.execute("UPDATE claims SET rendering_provider_npi=?, rendering_provider_last='A PRACTICE LLC', rendering_provider_first=NULL WHERE transaction_key=?", (npi, tk))
    store.conn.commit()


@pytest.mark.parametrize("held", (None, "1999999999"))
def test_a_letter_names_the_clinician_of_the_claim_as_sent(store, tmp_path, held):
    """Kentucky Medicaid's remittances give the practice's own number as the clinician, and others none at all."""
    refused(store, "17000", "96", "N198", payer=KYM, signal="DENIED_ENROLLMENT", rendering_provider_npi=held, rendering_provider_name="A PRACTICE LLC" if held else None)
    clinician(store)
    if held:
        practice(store, held)
    text = letter(store, tmp_path)
    assert "NPI 1777777772" in text and "TESTDOC" in text.upper(), text
    never(text, "1999999999", "NPI [NPI]")


@pytest.fixture
def site(store, tmp_path, monkeypatch):
    """The site over a copy of the store: nobody to sign in, no names."""
    from fastapi.testclient import TestClient

    from remitwatch import api

    def open_():
        store.conn.commit()
        path = str(tmp_path / "site.sqlite")
        with sqlite3.connect(path) as out:
            store.conn.backup(out)
        monkeypatch.setattr(api, "DB_PATH", path)
        monkeypatch.setattr(api, "PASSWORD", "")
        monkeypatch.setattr(api, "SHOW_PHI", False)
        monkeypatch.setattr(api, "_day", lambda off: dd(60 + off))
        api.ensure_server_schema(path)
        return type("Site", (), {"c": TestClient(api.app), "api": api, "db": path})
    return open_


def test_the_site_builds_the_same_letter(store, site):
    """GET /api/appeal/{id} gives the letter its page asks for: the facts reach the builder."""
    course(store, 14)
    text = site().c.get("/api/appeal/F1").json()["letter"]
    assert len(numbered(text)) == 15, text


def test_a_packet_built_from_a_note_and_a_fax_carry_the_same_letter(store, site):
    """The packet kept for the fax run goes through the same door as the panel's letter (api._with_payer_rules)."""
    course(store, 14)
    s = site()
    got = s.api._store_packet(s.api.finding_detail("F1", "ok"), None, "note.txt", None, "Session given today. Dose as planned.", False, ident={"ok": True})
    kept = s.api._stored_packet(got["packet_id"])
    text = kept.get("letter") or got["letter"]
    assert len(numbered(text)) == 15, text
    assert kept["pdf"][:4] == b"%PDF"


def test_facts_that_cannot_be_read_leave_a_prompt_and_never_a_silent_letter(store, site, monkeypatch):
    course(store, 2)
    s = site()
    monkeypatch.setattr(answer_letters, "facts", lambda *a, **k: 1 / 0)
    text = s.c.get("/api/appeal/F1").json()["letter"]
    assert appeals.UNREAD in text and any("could not read" in x for x in fax.letter_blanks(text)), text


def test_the_panel_names_the_clinician_of_the_claim_as_sent(store, site):
    refused(store, "17000", "50", signal="DENIED_MEDICAL_NECESSITY", actionable="appeal")
    clinician(store)
    f = site().api.finding_detail("F1", "ok")["finding"]
    assert (f["rendering_provider_npi"], f["rendering_provider_name"]) == ("1777777772", "Testdoc, Anna"), f


@pytest.mark.parametrize("host", HOSTS)
def test_the_enrollment_step_says_whose_enrollment_it_is(store, ledger, tmp_path, host):
    refused(store, "17000", "96", "N198", payer=KYM, signal="DENIED_ENROLLMENT", rendering_provider_npi="1999999999", rendering_provider_name="A PRACTICE LLC")
    clinician(store)
    practice(store, "1999999999")
    action, everything = step(store, ledger, tmp_path, host)
    # (the dashboard's copy holds no claim files: it names nobody there, and never the practice as its own clinician)
    whose = "the clinician (Testdoc, Anna)" if host == "server" else "the clinician"
    assert action.startswith(f"Have credentialing confirm that {whose} and the practice were enrolled with"), action
    assert "PRACTICE" not in everything.upper().replace("THE PRACTICE", ""), everything


def test_a_clinician_the_remittance_names_stands(store):
    """The payer's own record of who did it is never replaced by the claim's."""
    from remitwatch.activity import with_clinician
    refused(store, "17000", "50", signal="DENIED_MEDICAL_NECESSITY", rendering_provider_npi="1000000011", rendering_provider_name="OTHERDOC BEN")
    clinician(store)
    f = dict(store.conn.execute("SELECT * FROM findings").fetchone())
    assert with_clinician(store.conn, f) is f


def test_the_practices_number_is_nobodys(store):
    """The claim names no clinician and the remittance only the practice: the letter leaves the number to the person, never the practice's."""
    from remitwatch.activity import with_clinician
    refused(store, "17000", "50", signal="DENIED_MEDICAL_NECESSITY", rendering_provider_npi="1999999999", rendering_provider_name="A PRACTICE LLC")
    clinician(store, npi=None)
    practice(store, "1999999999")
    f = with_clinician(store.conn, dict(store.conn.execute("SELECT * FROM findings").fetchone()))
    assert (f["rendering_provider_npi"], f["rendering_provider_name"]) == (None, None), f


def test_a_course_kept_before_its_lines_were_counted_still_lists_its_days(store, tmp_path):
    """The evidence a run of the older rules kept has the days alone: the letter lists them until the next run."""
    refused(store, "G6001", "197", signal="DENIED_AUTH", actionable="appeal", evidence={"other_days": {"refused": [[dd(1), "G6001"]], "paid": [], "kx": []}})
    text = letter(store, tmp_path)
    assert numbered(text)[1] == "HCPCS G6001 on Mar 3, 2026", text


def test_the_steps_and_the_letters_share_one_list_of_kinds():
    """A kind of answer with a letter of its own is one the page knows."""
    assert set(answer_letters.LETTERS) <= set(answer_steps._STEPS) | {"no_reason"}, set(answer_letters.LETTERS) - set(answer_steps._STEPS)


def test_told_is_the_same_whether_the_letter_was_built_or_not(store, ledger, tmp_path):
    """Drawing a letter changes nothing on file."""
    course(store, 2)
    was = words(told(store, ledger, tmp_path, "server", dd(60)))
    before = json.dumps([tuple(r) for r in store.conn.execute("SELECT * FROM findings")], default=str)
    letter(store, tmp_path)
    assert words(told(store, ledger, tmp_path, "server", dd(60))) == was
    assert json.dumps([tuple(r) for r in store.conn.execute("SELECT * FROM findings")], default=str) == before


# ------------------------------------------------------------- what the second reading found, each wording beside its page
@pytest.mark.parametrize("code, want", [("G6001", "HCPCS G6001"), ("G6001-59", "HCPCS G6001-59"), ("J7345-JZ", "HCPCS J7345-JZ"), ("17000-59", "CPT 17000-59"), ("17000", "CPT 17000"),
                                        ("0042T", "CPT 0042T"), ("", "CPT ")])
def test_a_code_is_called_by_its_own_name_with_a_modifier_too(code, want):
    assert answer_letters.cpt(code) == want


TWO = [("13101", None), ("11402", None)]


def two(store, reason, rarc=(), **kw) -> None:
    whole(store, [(c, m, reason, list(rarc), 300) for c, m in TWO], reason, ",".join(rarc), **{"payer": ANT, "kept": True, **kw})


@pytest.mark.parametrize("reason, rarc", [("29", ()), ("252", ("M127",)), ("231", ())])
def test_a_whole_claims_letter_speaks_of_all_its_services(store, tmp_path, reason, rarc):
    """The amount is the whole claim's, so the action names every service, and several services "were" denied."""
    two(store, reason, rarc)
    text = letter(store, tmp_path)
    assert "CPT 11402 and CPT 13101" in text.split("Requested action:")[1] and "the allowed amount of each, $300.00 in all" in text, text
    never(text, "CPT 11402 and CPT 13101 on the date of service above was", "reprocess CPT 11402 and pay", "reprocess CPT 13101 and pay", "the service be")


def test_one_service_alone_keeps_the_singular(store, tmp_path):
    whole(store, [("13101", None, "29", [], 300)], "29", payer=ANT, kept=True)
    text = letter(store, tmp_path)
    assert "CPT 13101 on the date of service above was denied" in text and "reprocess CPT 13101 and pay the allowed amount of $300.00." in text, text
    never(text, "in all", "were denied")


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("reason", ("45", "253"))
def test_a_payment_taken_back_with_no_reason_but_a_reduction_was_given_no_reason(store, ledger, tmp_path, host, reason):
    turned(store, "17000", reason)
    action, _all = step(store, ledger, tmp_path, host, today=90)
    assert "gives no reason for it" in action, action
    text = letter(store, tmp_path, host, today=90)
    assert f"and gave no reason but reason code {reason}: " in text and "No written notice of the takeback reached us" in text, text
    assert "The service was done as billed" in text and f"({reason})" not in text.split("\n")[0], text
    never(text, "answers the reason given", "with reason code")


def test_a_takeback_a_recovery_audit_decided_answers_the_audit(store, tmp_path):
    turned(store, "17000", "45", ["N432"])
    text = letter(store, tmp_path, today=90)
    assert "a recovery audit decided it" in text and "[what its decision says" in text, text
    never(text, "No written notice")


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("second", (54, 0))
def test_a_whole_claim_taken_back_counts_every_payment_of_it(store, ledger, tmp_path, host, second):
    """The visit and the biopsy were paid, taken back and refused together: the page gave the visit's payment alone, and the letter gave that amount for both."""
    kept = [("CO", "45", 210 - second)] if second else [("CO", "97", 210)]
    paid = lambda sign: [ln("99203", sign * 310, sign * 70, [("CO", "45", sign * 240)], svc=dd(0), lcn="1", mods="25", allowed=70),        # noqa: E731
                         ln("11102", sign * 210, sign * second, [(g, r, sign * a) for g, r, a in kept], svc=dd(0), lcn="2", allowed=second)]
    remit(store, trace=F.check_no(1), paid_on=dd(20), payer=ANT["payer_name"], claims=[{"pcn": F.claim_id(1), "status": "1", "cfi": "12", "received": dd(8), "lines": paid(1)}])
    remit(store, trace=F.check_no(2), paid_on=dd(70), payer=ANT["payer_name"], claims=[{"pcn": F.claim_id(1), "status": "22", "cfi": "12", "lines": paid(-1)}])
    tk = remit(store, trace=F.check_no(3), paid_on=dd(70), payer=ANT["payer_name"], claims=[{"pcn": F.claim_id(1), "status": "4", "cfi": "12", "lines": [
        ln("99203", 310, 0, [("CO", "45", 310)], svc=dd(0), lcn="1", mods="25"), ln("11102", 210, 0, [("CO", "45", 210)], svc=dd(0), lcn="2")]}])
    item(store, signal="CLAIM_DENIED_UNPAID", category="denial", carc=None, carc_group=None, rarc=None, actionable="appeal", title="Claim denied and never paid", procedure_code=None,
         billed_code=None, modifiers=None, charge_cents=42000, expected_cents=12400, shortfall_cents=12400, payment_date=dd(70), service_date=dd(0), line_key=None, claim_key=f"{tk}-0",
         transaction_key=tk, appeal_deadline=dd(250), deadline_basis="the plan's window to dispute", evidence={"codes": ["11102", "99203"], "unpaid": [["11102", dd(0)], ["99203", dd(0)]]}, **ANT)
    action, _all = step(store, ledger, tmp_path, host, today=90)
    if host != "server":
        return assert_told(action)
    text = letter(store, tmp_path, today=90)
    if second:
        assert "it paid 99203 and 11102 $124.00 on Mar 22, 2026" in action, action
        assert "The plan paid $124.00 for CPT 99203-25 and CPT 11102 of the date of service above" in text and "restore the payment of $124.00 for CPT 99203-25 and CPT 11102" in text, text
        never(text, "with it. We ask")
    else:
        assert "it paid 99203 $70.00 on Mar 22, 2026" in action, action
        assert "The plan paid $70.00 for CPT 99203-25 of the date of service above" in text and "restore the payment of $70.00 for CPT 99203-25 and" in text, text
        assert "The plan denied CPT 11102 of the same claim with it. We ask that it be reprocessed as well." in text, text


def assert_told(action: str) -> None:
    assert "took the payment back" in action and "$" in action, action


PAYS = {"basis": "what BLUE CROSS TEST pays its physicians for 17003 in 2025, $16.00 on 155 of its 458 lines (the others' price is $14.00) x 13 units billed"}
TYPICAL = {"basis": "typical 2026 allowed for 88305-26 among commercial plans (unknown, n=17)"}


@pytest.mark.parametrize("code, ev, says", [("17003", PAYS, "The plan has a rate for CPT 17003, as 155 of its other payments to this practice in 2025 show."),
                                            ("88305", TYPICAL, None), ("17000", {}, None)])
def test_the_plans_rate_is_told_only_where_its_own_payments_show_it(store, tmp_path, code, ev, says):
    """Two letters told a plan that it had a rate, from what other plans pay."""
    refused(store, code, "45", payer=ANT, signal="DENIED_OTHER", evidence=ev)
    got = packet(store, tmp_path)
    text = got["letter"]
    if says:
        assert says in text and f"price CPT {code} and pay the allowed amount of $99.00." in text and f"A remittance on which the plan paid {code}" in got["attachments"], text
    else:
        assert f"price CPT {code} at the plan's rate and pay it." in text, text
        never(text, "has a rate for", "$99.00.")
        assert not any("on which the plan paid" in x for x in got["attachments"]), got["attachments"]


def test_a_whole_claim_priced_at_nothing_never_calls_its_total_one_codes_rate(store, tmp_path):
    two(store, "45")
    text = letter(store, tmp_path)
    assert "allowed nothing" in text and "2 services listed above" in text, text
    never(text, "has a rate for")


def test_a_second_payer_that_wrote_the_charge_down_to_nothing_owes_what_the_first_left(store, ledger, tmp_path):
    remit(store, trace=F.check_no(5), paid_on=dd(12), payer=MED["payer_name"], claims=[{"pcn": F.claim_id(1), "status": "1", "cfi": "MB", "lines": [
        ln("17311", 210, 60, [("CO", "45", 135), ("PR", "2", 15)], svc=dd(0), lcn="1", allowed=75)]}])
    refused(store, "17311", "45", payer=ANT, signal="DENIED_OTHER", answers=(30,), evidence={"basis": "the patient's share KY MEDICARE left", "second_share": 1500})
    store.conn.execute("UPDATE findings SET expected_cents=1500, shortfall_cents=1500")
    got = packet(store, tmp_path)
    text = got["letter"]
    assert "process CPT 17311 as the second payer and pay the $15.00 the first plan left." in text and "it paid $60.00 and left $15.00" in text, text
    assert got["attachments"] == ["KY Medicare Test's remittance of Mar 14, 2026"] or any("remittance of Mar 14, 2026" in x for x in got["attachments"]), got["attachments"]
    never(text, "has a rate for", "If no rate is loaded")


def test_an_earlier_claim_is_not_called_the_one_the_later_corrects(store, ledger, tmp_path):
    """Nothing on file says that the later claim corrects the earlier one: only that both are for the service."""
    refused(store, "99203", "16", "N290", payer=ANT, signal="DENIED_MISSING_INFO")
    store.conn.execute("DELETE FROM findings")
    refused(store, "99203", "29", payer=ANT, signal="DENIED_TIMELY_FILING", answers=(120,))
    text = letter(store, tmp_path, today=140)
    assert "The claim now denied is for the same service, and the filing limit counts to the first claim." in text, text
    never(text, "a correction of")


def test_a_request_for_another_insurers_answer_names_the_refusal_the_page_names(store, ledger, tmp_path):
    """The other insurer refused the service: its remittance is the answer asked for, and the letter names it as the page does."""
    remit(store, trace=F.check_no(5), paid_on=dd(12), payer="BIGCO HEALTH", claims=[{"pcn": F.claim_id(1), "status": "4", "cfi": "12", "lines": [
        ln("99212", 210, 0, [("PR", "27", 210)], svc=dd(0), lcn="1")]}])
    refused(store, "99212", "A1", "N480", payer=UMR, group="PR", signal="DENIED_OTHER", actionable="correct_and_resubmit", answers=(30,))
    action, _all = step(store, ledger, tmp_path)
    got = packet(store, tmp_path)
    named = "remittance of Mar 14, 2026" in action
    assert named, action
    assert "remittance of Mar 14, 2026, its answer for this service." in got["letter"] and any("remittance of Mar 14, 2026" in x for x in got["attachments"]), got["letter"]
    never(got["letter"], "[the insurer that pays first]")


def test_two_lines_of_one_unit_are_a_day_that_was_needed_never_two_units(store, ledger, tmp_path):
    """The simulation billed twice that day, one unit on each line: EMA holds them as one line of two units, the page asks why the day was needed."""
    refused(store, "77280", "96", "N362", payer=UHC, signal="DENIED_NONCOVERED", beside=(ln("77280", 210, 0, [("CO", "96", 210)], svc=dd(0), lcn="2", mods="59", rmk=["N362"]),))
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    f["evidence"] = states._ev(f)
    d = {"finding": f, "remit": {}, "claim": {}, "lines": [], **answer_letters.facts(store.conn, f, dd(60))}
    d["fx"]["ema"]["lines"] = [{"cpt": "77280", "svc": dd(0), "units": 2}]
    assert answer_steps.units_billed(f, d["fx"]) == 2 and "was needed again on" in answer_steps.own(f, d["fx"], dd(60))["do"]
    text = appeals.build_packet(d)["letter"]
    assert "CPT 77280 was needed again on that day" in text, text
    never(text, "2 units")


# ------------------------------------------------------------------------------------------ the page of evidence that goes with it
@pytest.mark.parametrize("basis, want", [
    ("what HUMANA pays its PAs and NPs for 17000 in 2026, $70.00 on 1000 of its 2000 lines (the others' price is $85.00)", "as 1000 of its other payments to this practice in 2026 show"),
    ("what HUMANA pays its physicians for 17000 in 2026, $70.00 on 40 of its 60 lines (the others' price is $60.00); counted at half: the payer pays the second procedure of a day at half",
     "as 40 of its other payments to this practice in 2026 show, at half as a later procedure of the day"),
    ("HUMANA usual 2026 rate for 17000 (physician, n=48)", "as 48 of its other payments to this practice in 2026 show"),
    ("the plan's own price for the code, $6.00 a unit, which its other payments agree on; the company's usual price is $16.00 a unit", "as its other payments to this practice show for this member's own plan"),
    ("typical 2026 allowed for 17000 among commercial plans (physician, n=9)", None),
    ("the patient's share KY MEDICARE left (coinsurance, $15.00), less what the patient paid, at most EMA's balance: what this payer can owe as second payer", None),
    ("HUMANA's own 2026 amount for 17000 (physician): 2 of its 2 lines, too few for a rate of its own", None),
    ("no rate of HUMANA's own for 17000: the charge x what HUMANA allowed of the charges on its 900 paid lines in 2025 (89%)", None),
    ("no baseline", None)])
def test_the_payers_page_of_evidence_tells_only_what_its_own_payments_show(store, tmp_path, basis, want):
    """The page goes to the payer: it said what the plan pays others, that the practice had too few lines for a rate, and what EMA still holds open."""
    refused(store, "17000", "50", signal="DENIED_MEDICAL_NECESSITY", actionable="appeal", evidence={"basis": basis})
    got = packet(store, tmp_path)
    line = [x.strip() for x in got["evidence"].split("\n") if "Expected amount basis" in x]
    assert line == ([f"Expected amount basis: {want}"] if want else []), got["evidence"]
    never(got["evidence"] + got["letter"], "the others' price", "too few", "typical", "EMA's balance", "no rate of", "no baseline")
    assert "Expected allowed: $99.00" in got["evidence"], got["evidence"]


def test_the_payers_page_of_evidence_never_gives_the_status_a_claim_has_in_ema(store, tmp_path):
    refused(store, "17000", "50", signal="DENIED_MEDICAL_NECESSITY", actionable="appeal")
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    f["evidence"] = states._ev(f)
    got = appeals.build_packet({"finding": f, "remit": {}, "claim": {}, "lines": [], "ema": [
        {"family": "charge_lines", "activity_type": "Charge", "service_date": dd(0), "cpt": "17000", "modifiers": '["59"]', "units": 1.0, "charges_cents": 21000, "claim_status": "Resolved/Paid"}]})
    assert "17000-59 units 1.0 charge $210.00" in got["evidence"], got["evidence"]
    never(got["evidence"], "Resolved", "status R")


# ------------------------------------------------------------------------------------------------------------- the visits
@pytest.mark.parametrize("signal, mods, paper", [("EM_BUNDLED_MOD24", "24", "Operative note of the earlier surgery"), ("EM_BUNDLED_MOD57_MAJOR", "57", "Operative note of the surgery decided on"),
                                                 ("EM_BUNDLED_MOD25", "25", "Procedure note for the same-day procedure")])
def test_a_visits_letter_encloses_the_note_its_modifier_speaks_of(store, tmp_path, signal, mods, paper):
    """24 answers a surgery done before: the letter enclosed "the same-day procedure", and there was none."""
    refused(store, "99213", "97", "N525", signal=signal, actionable="appeal", category="bundling", mods=mods)
    got = packet(store, tmp_path)
    assert got["attachments"][-1] == paper, got["attachments"]
    assert ("on the same day" in got["letter"].split("Modifier")[0]) is (mods != "24"), got["letter"]


def test_a_visits_letter_names_the_other_claim_as_a_claim(store, ledger, tmp_path):
    from remitwatch import surgery_days
    assert surgery_days.for_payer("57 for 14060 (on this bill) and 25 for 17311 (on the day's other bill, AB12CDEF3)") == "57 for 14060 and 25 for 17311 (on our claim AB12CDEF3)"
    assert surgery_days.for_payer("25 for 17311 (on the day's other bill), done the same day") == "25 for 17311, done the same day"
    f = {"finding_id": "F1", "signal": "EM_BUNDLED_MOD57_MAJOR", "category": "bundling", "procedure_code": "99213", "modifiers": "57", "carc": "97", "rarc": "M144,N525", "payer_group": "Humana",
         "payer_kind": "medicare_advantage", "service_date": dd(0), "payment_date": dd(20),
         "evidence": {"around": {"day": [["14060", 90, 1, None, dd(0)], ["17311", 0, 0, "AB12CDEF3", dd(0)]], "next": [], "earlier": [], "mods": ["57"]}}}
    got = surgery_days.letter(f, None, "$99.00")
    assert "remarks M144 and N525" in got["body"] and "Modifier 57, for 14060:" in got["body"], got["body"]
    never(got["body"] + got["ask"], "on this bill", "other bill")


@pytest.mark.parametrize("host", HOSTS)
def test_a_visit_written_down_to_nothing_beside_a_procedure_answers_both_readings(store, ledger, tmp_path, host):
    """The whole charge as the contract's reduction, with 25 on the claim: the plan counted the visit in the procedure, or has no price for it."""
    refused(store, "99214", "45", payer=ANT, signal="DENIED_OTHER", mods="25", beside=(ln("11900", 300, 60, [("CO", "45", 240)], svc=dd(0), lcn="2", allowed=60),))
    action, _all = step(store, ledger, tmp_path, host)
    assert "as where it counts a visit in the day's surgery" in action, action
    text = letter(store, tmp_path, host)
    assert "CPT 99214-25" in text.split("\n")[0] or "99214-25 written down to $0 beside 11900" in text.split("\n")[0], text
    assert "If the plan counted the visit in 11900" in text and "Modifier 25, on the claim, says so" in text and "[the problem" in text, text
    assert "If it did not: a contract's reduction cannot be the whole charge of a covered visit" in text and "reprocess CPT 99214-25 and pay the allowed amount of $99.00" in text, text
    never(text, "on this bill", "[State the basis")


def test_a_strap_beside_a_surgery_ends_with_the_payers_own_remarks(store, tmp_path):
    refused(store, "29580", "96", "N180,N16", signal="PROCEDURE_BUNDLED", actionable="appeal", category="bundling", evidence={"strap_with": "14021"})
    text = letter(store, tmp_path)
    assert "CPT 29580 on the date of service above, beside CPT 14021 on the same claim, which the plan paid, was denied with reason code 96" in text, text
    never(text, "met, beside")


# ------------------------------------------------------------------------------- a modifier the claim had, a level refused
def test_a_missing_modifier_the_claim_carried_is_shown_and_never_added(store, tmp_path):
    refused(store, "99213", "16", "N822", signal="DENIED_MISSING_MODIFIER", mods="25")
    text = letter(store, tmp_path)
    assert "The line went out with modifier 25, as the copy of the claim shows." in text and "reprocess CPT 99213-25 as billed" in text and "[describe what the note shows" in text, text
    never(text, "[State the basis", "(see RARC)")


def test_a_visit_refused_outright_was_not_paid_at_a_lower_level(store, tmp_path):
    item(store, signal="DOWNCODE_LEVEL_DENIED", category="downcoding", procedure_code="99214", billed_code="99214", carc="150", allowed_cents=0, paid_cents=0,
         expected_cents=8000, shortfall_cents=8000, service_date=dd(0), payment_date=dd(20), **UHC)
    text = letter(store, tmp_path)
    assert "The visit was denied without a request for records" in text and "if the denial is upheld" in text and "pay the allowed amount of $80.00" in text, text
    never(text, "adjudicated at a lower level", "versus $0.00", "level reduction")


@pytest.mark.parametrize("carc", ("16", "96", "234"))
def test_no_letter_sends_the_payer_to_its_own_remarks(store, tmp_path, carc):
    refused(store, "17000", carc, "N115", signal="DENIED_NONCOVERED")
    got = packet(store, tmp_path)
    never(got["letter"] + got["subject"], "(see RARC)")


def test_a_finished_item_nobody_paid_never_says_that_money_came(store):
    """No coverage on the day: the page of a finished item said "Close it as Paid with $0 recovered: the money came before this item was listed"."""
    from remitwatch import story
    from tests.test_answered_or_done_already import _lapse
    _lapse(store, again=None)
    fid = store.conn.execute("SELECT finding_id FROM findings").fetchone()[0]
    got = story.explain(store.conn, fid, today=dd(300))["next_step"]
    said = " ".join([got["action"], *got["steps"]])
    assert "the patient had no coverage that day" in said and "nothing recovered" in said, said
    never(said, "the money came", "Close it as Paid")


# ------------------------------------------------------------------- what else speaks of the item: a payer's form, the note's reader
@pytest.mark.parametrize("held", (None, "1999999999"))
def test_a_payers_form_asks_for_the_clinician_of_the_claim_as_sent(store, tmp_path, held):
    """Aetna's form wants the "servicing NPI on the claim": it showed none, or the practice's own number."""
    from remitwatch import routes
    refused(store, "17000", "16", "N290", payer={"payer_name": "AETNA", "payer_group": "Aetna", "payer_kind": "commercial"}, signal="DENIED_MISSING_INFO", rendering_provider_npi=held,
            rendering_provider_name="A PRACTICE LLC" if held else None)
    clinician(store)
    if held:
        practice(store, held)
    got = routes.card(store.conn, "F1", explain={"next_step": {"route": "call", "action": "Ask"}, "state": {"work_state": "work_now", "rule": "open"}}, today=dd(60))
    said = json.dumps(got)
    assert "1777777772" in said, said[:1500]
    never(said, "1999999999", "A PRACTICE LLC")


def test_the_reader_of_a_note_is_asked_about_the_answer_the_page_works(store):
    """Refused as filed late, answered since with the whole charge written down: the note has to meet the newer answer, not the first."""
    from remitwatch import notes
    refused(store, "17000", "29", payer=ANT, signal="DENIED_TIMELY_FILING")
    remit(store, trace=F.check_no(7), paid_on=dd(40), payer=ANT["payer_name"], claims=[{"pcn": F.claim_id(1), "status": "4", "cfi": "12", "lines": [
        ln("17000", 210, 0, [("CO", "45", 210)], svc=dd(0), lcn="1", mods="59")]}])
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    f["evidence"] = states._ev(f)
    d = {"finding": f, "lines": [], **answer_letters.facts(store.conn, f, dd(60))}
    assert d["answer"] and d["answer"]["carc"] == "45", d["answer"] and d["answer"]["carc"]
    got = notes.dispute_context(d)
    assert got["issue"] == "The payer's newest answer denies 17000." and got["payer_reason"].startswith("45 "), got
    assert notes.dispute_context({"finding": f})["payer_reason"].startswith("29 "), "without a newer answer the item's own"


# ------------------------------------------------------------------------------- the words beside the letter: a corrected claim or none
@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("remark", ("M127", "MA04"))
def test_the_answer_to_a_request_is_never_offered_as_a_corrected_claim_too(store, tmp_path, host, remark):
    """The page sends the record; the packet's own line below said to "resubmit (corrected claim or attachment, per the payer's instructions)"."""
    refused(store, "17000", "252", remark, payer=ANT, signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit")
    got = packet(store, tmp_path, host)
    assert "It is not a corrected claim" in got["letter"] and got["corrected_claim_instructions"] is None, got["corrected_claim_instructions"]


@pytest.mark.parametrize("answers", ((20, 40, 55), (20,)))
def test_a_corrected_claim_is_offered_after_three_refusals_only_where_the_note_asks_for_it(store, ledger, tmp_path, answers):
    refused(store, "99213", "16", "N822", payer=HUM, signal="DENIED_MISSING_MODIFIER", actionable="correct_and_resubmit", mods="25", answers=answers)
    action, _all = step(store, ledger, tmp_path)
    said = packet(store, tmp_path)["corrected_claim_instructions"]
    if len(answers) > 1:
        assert "do not send it again as it was" in action, action
        assert said.startswith("Only where the note calls for another modifier: add or correct the modifier on 99213"), said
    else:
        assert "do not send it again" not in action and said.startswith("Add or correct the modifier on 99213"), (action, said)


# ------------------------------------------------------------------------------------------- the lines one letter asks for
def test_the_letter_of_a_repeat_lists_the_refused_lines_of_that_reason_alone(store, tmp_path):
    """Of one claim: two lines refused as too many, one the plan paid in part though it cut some units for that reason, one refused for another reason."""
    refused(store, "17003", "151", payer=MED, signal="DENIED_FREQUENCY", actionable="appeal", mods="59", beside=(
        ln("17003", 210, 0, [("CO", "151", 210)], svc=dd(0), lcn="2", mods="59,76"),
        ln("17110", 210, 60, [("CO", "151", 70), ("CO", "45", 80)], svc=dd(0), lcn="3", allowed=60),
        ln("11102", 210, 0, [("CO", "97", 210)], svc=dd(0), lcn="4")))
    text = letter(store, tmp_path)
    assert len(numbered(text)) == 2 and all("17003" in x for x in numbered(text)), text
    never(text, "17110", "11102")


def test_a_request_to_price_lists_only_lines_written_down_whole(store, tmp_path):
    """The other line of the code lost part of its charge to another reason: its answer is not "no price"."""
    refused(store, "17000", "45", payer=ANT, signal="DENIED_OTHER", beside=(
        ln("17000", 210, 0, [("CO", "45", 100), ("CO", "97", 110)], svc=dd(0), lcn="2", mods="59"),
        ln("17003", 210, 0, [("CO", "45", 210)], svc=dd(0), lcn="3")))
    text = letter(store, tmp_path)
    assert len(numbered(text)) == 2 and "17000 and 17003" in text.replace("CPT ", ""), text
    never(text, "17000-59")


@pytest.mark.parametrize("cents", (0, None))
def test_a_letter_never_asks_for_an_amount_nobody_knows(store, tmp_path, cents):
    refused(store, "17000", "29", payer=ANT, signal="DENIED_TIMELY_FILING")
    store.conn.execute("UPDATE findings SET expected_cents=?, shortfall_cents=?", (cents, cents))
    text = letter(store, tmp_path)
    assert "reprocess CPT 17000 and pay the plan's allowed amount." in text, text
    never(text, "$0.00", "None")


@pytest.mark.parametrize("cents", (0, None))
def test_nor_for_a_whole_claim(store, tmp_path, cents):
    two(store, "29")
    store.conn.execute("UPDATE findings SET expected_cents=?, shortfall_cents=?", (cents, cents))
    text = letter(store, tmp_path)
    assert "reprocess CPT 11402 and CPT 13101 and pay the plan's allowed amount for each." in text, text
    never(text, "$0.00", "None")


# ------------------------------------------------------------------------------------------ the edges of a takeback and of a late claim
def test_a_takeback_answered_since_argues_the_newest_reason(store, tmp_path):
    """Refused first, paid on a second look, taken back and refused for another reason: that last reason is the one to answer."""
    cl = {"pcn": F.claim_id(1), "cfi": "12", "received": dd(8)}
    refused(store, "17000", "50", payer=ANT, signal="DENIED_MEDICAL_NECESSITY", actionable="appeal", claims=[dict(cl, status="1", lines=[
        ln("17000", 210, 0, [("CO", "50", 210)], svc=dd(0), lcn="1")])])
    remit(store, trace=F.check_no(7), paid_on=dd(40), payer=ANT["payer_name"], claims=[dict(cl, status="1", lines=[ln("17000", 210, 90, [("CO", "45", 120)], svc=dd(0), lcn="1", allowed=90)])])
    remit(store, trace=F.check_no(8), paid_on=dd(70), payer=ANT["payer_name"], claims=[
        dict(cl, status="22", lines=[ln("17000", -210, -90, [("CO", "45", -120)], svc=dd(0), lcn="1")]),
        dict(cl, status="4", lines=[ln("17000", 210, 0, [("CO", "204", 210)], svc=dd(0), lcn="1")])])
    text = letter(store, tmp_path, today=90)
    assert "The plan paid $90.00 for CPT 17000" in text and "on May 11, 2026 and denied it, with reason code 204: " in text, text
    never(text, "reason code 50")


@pytest.mark.parametrize("payer", (HUM, ANT), ids=("medicare advantage", "commercial"))
def test_a_visits_payment_taken_back_over_a_modifier_asks_for_the_modifier_and_cites_the_law(store, tmp_path, payer):
    cl = {"pcn": F.claim_id(1), "cfi": "16" if payer is HUM else "12", "received": dd(8)}
    biopsy = ln("11102", 210, 60, [("CO", "45", 150)], svc=dd(0), lcn="2", allowed=60)
    remit(store, trace=F.check_no(1), paid_on=dd(20), payer=payer["payer_name"], claims=[dict(cl, status="1", lines=[ln("99213", 210, 70, [("CO", "45", 140)], svc=dd(0), lcn="1", allowed=70), biopsy])])
    tk = remit(store, trace=F.check_no(3), paid_on=dd(70), payer=payer["payer_name"], claims=[
        dict(cl, status="22", lines=[ln("99213", -210, -70, [("CO", "45", -140)], svc=dd(0), lcn="1"), ln("11102", -210, -60, [("CO", "45", -150)], svc=dd(0), lcn="2")]),
        dict(cl, status="1", lines=[ln("99213", 210, 0, [("CO", "16", 210)], svc=dd(0), lcn="1", rmk=["N822"]), biopsy])])
    item(store, signal="DENIED_MISSING_MODIFIER", category="denial", carc="16", carc_group="CO", rarc="N822", actionable="correct_and_resubmit", title="Denied", procedure_code="99213",
         billed_code="99213", charge_cents=21000, expected_cents=7000, shortfall_cents=7000, payment_date=dd(70), service_date=dd(0), appeal_deadline=dd(250),
         line_key=line_key(store, tk), claim_key=f"{tk}-1", transaction_key=tk, **payer)
    text = letter(store, tmp_path, today=90)
    assert "The plan paid $70.00 for CPT 99213" in text and "with reason code 16: " in text, text
    assert "The claim went out without modifier 25, which belongs on CPT 99213 beside 11102." in text and "restore the payment of $70.00 for CPT 99213 with modifier 25" in text, text
    # (Kentucky's law on overpayments goes with a takeback of a plan it covers, never with a Medicare Advantage plan's)
    assert ("304.17A-714" in packet(store, tmp_path, today=90)["letter"]) is (payer is ANT)


@pytest.mark.parametrize("got, proof", ((60, True), (150, False)))
def test_an_earlier_answer_proves_the_filing_only_where_that_claim_came_in_time(store, tmp_path, got, proof):
    """The first claim itself reached the plan after the limit (90 days): its answer proves nothing."""
    remit(store, trace=F.check_no(5), paid_on=dd(200), payer=ANT["payer_name"], claims=[{"pcn": F.claim_id(1), "status": "4", "cfi": "12", "received": dd(got), "lines": [
        ln("99203", 210, 0, [("CO", "16", 210)], svc=dd(0), lcn="1", rmk=["N290"])]}])
    refused(store, "99203", "29", payer=ANT, signal="DENIED_TIMELY_FILING", answers=(300,))
    text = letter(store, tmp_path, today=310)
    assert ("is the proof of timely filing" in text) is proof and ("277CA" in text) is not proof, text


def test_a_claim_first_sent_after_the_limit_is_not_called_in_time(store, tmp_path):
    refused(store, "99203", "29", payer=ANT, signal="DENIED_TIMELY_FILING", answers=(150,))
    send_837(store, day=dd(120), payer="BLUE CROSS TEST", payer_id="BCT01", code="99203", svc=dd(0))
    text = letter(store, tmp_path, today=160)
    assert "[the day the report shows, which has to be May 31, 2026 or before]" in text, text
    never(text, "inside the filing limit", "was first sent on")


def test_a_code_the_plan_answered_under_another_says_what_was_billed(store, tmp_path):
    refused(store, "17000", "45", payer=ANT, signal="DENIED_OTHER", original_procedure_code="17003")
    text = letter(store, tmp_path)
    assert "wrote down the whole charge of CPT 17000, billed as CPT 17003, on the date of service above" in text, text


def test_the_records_asked_for_go_with_the_right_diagnosis_where_the_plan_says_it_is_wrong(store, tmp_path):
    refused(store, "17000", "252", "M127,MA63", payer=ANT, signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit")
    text = letter(store, tmp_path)
    assert "The remittance also says that the first diagnosis on the claim is missing, incomplete or not valid (MA63). The diagnosis of this service is [the code" in text, text


def test_a_day_the_plan_paid_on_a_second_look_is_named_in_the_letter(store, ledger, tmp_path):
    """The same service of another day, refused at first and paid once it was asked again: what happened there is an argument here."""
    refused(store, "77280", "96", "N362", payer=UHC, signal="DENIED_NONCOVERED")
    ev = {"other_days": {"paid": [], "refused": [], "kx": [], "again": [[dd(-10), dd(40)]]}}
    store.conn.execute("UPDATE findings SET evidence=?", (json.dumps(ev),))
    text = letter(store, tmp_path)
    assert "The plan refused CPT 77280 of Feb 20, 2026 for this patient at first, and paid it on Apr 11, 2026." in text, text


def test_a_slide_stands_on_its_own_report_and_a_procedure_on_its_note(store, tmp_path):
    whole(store, [("88305", None, "97", [], 300)], "97", payer=ANT, kept=True)
    text = letter(store, tmp_path)
    assert "CPT 88305" in text and "[" not in text.split("Rendering provider")[1].split("Remittance")[1].split("Requested action")[0].replace("[check or EFT number]", ""), text


def test_a_payment_taken_back_is_said_beside_an_argument_of_another_kind(store, ledger, tmp_path):
    """The page of a visit refused beside a surgery starts with the payment the plan took back; the letter argued the modifier and left it out."""
    cl = {"pcn": F.claim_id(1), "cfi": "16", "received": dd(8)}
    surgery = ln("14060", 900, 600, [("CO", "45", 300)], svc=dd(0), lcn="2", allowed=600)
    remit(store, trace=F.check_no(1), paid_on=dd(20), payer=HUM["payer_name"], claims=[dict(cl, status="1", lines=[
        ln("99213", 210, 70, [("CO", "45", 140)], svc=dd(0), lcn="1", mods="57", allowed=70), surgery])])
    tk = remit(store, trace=F.check_no(3), paid_on=dd(70), payer=HUM["payer_name"], claims=[
        dict(cl, status="22", lines=[ln("99213", -210, -70, [("CO", "45", -140)], svc=dd(0), lcn="1", mods="57"), ln("14060", -900, -600, [("CO", "45", -300)], svc=dd(0), lcn="2")]),
        dict(cl, status="1", lines=[ln("99213", 210, 0, [("CO", "97", 210)], svc=dd(0), lcn="1", mods="57"), surgery])])
    item(store, signal="EM_BUNDLED_MOD57_MAJOR", category="bundling", carc="97", carc_group="CO", rarc=None, actionable="appeal", title="Denied", procedure_code="99213", modifiers="57",
         billed_code="99213", charge_cents=21000, expected_cents=7000, shortfall_cents=7000, payment_date=dd(70), service_date=dd(0), appeal_deadline=dd(250),
         line_key=line_key(store, tk), claim_key=f"{tk}-1", transaction_key=tk, evidence={"same_day_codes": ["14060"]}, **HUM)
    got = packet(store, tmp_path, today=90)
    assert "The plan first paid this service, $70.00 on its remittance of Mar 22, 2026, and took the payment back on May 11, 2026. Please send us its reason in writing." in got["letter"], got["letter"]
    assert "The plan's remittance of Mar 22, 2026, which paid the service" in got["attachments"], got["attachments"]


@pytest.mark.parametrize("by", ("835", "837", "ema"))
def test_the_day_of_the_first_insurers_answer_is_told_only_from_its_own_remittance(monkeypatch, by):
    """The claim file knows the day the claim went on, EMA the day a payment was posted: neither is the day of the remittance the letter encloses."""
    from remitwatch import second_payer
    monkeypatch.setattr(second_payer, "behind", lambda fx: {"first": "Medicare KY", "on": dd(12), "paid": 6000, "share": 1500, "by": by, "kind": "medicare", "of": None})
    said, paper = answer_letters.first_payer({"fx": {}})
    assert "it paid $60.00 and left $15.00" in said and "Medicare KY" in paper, (said, paper)
    assert ("Mar 14, 2026" in said, "Mar 14, 2026" in paper) == (by == "835", by == "835"), (said, paper)


# ------------------------------------------------------------------------------------------ the edges of a course, of units and of the clinician
def test_a_code_the_owner_set_aside_is_not_asked_for_where_the_payer_names_no_member(store, ledger, tmp_path):
    """The same rule for a payer whose remittances carry no member number: the patient's other days come by EMA's person there."""
    from remitwatch import actions
    from tests.test_words_other_refusals import one_persons_days, sister
    refused(store, "77437", "197", payer=UHC, signal="DENIED_AUTH", actionable="appeal")
    sister(store, 2, 1, "77436", 0, 21, reason=("197", ""))
    sister(store, 3, 2, "77600", 0, 22, reason=("197", ""))
    one_persons_days(store, ledger, tmp_path, (2, 1, 0), (3, 2, 0))
    action, _all = step(store, ledger, tmp_path)
    assert "for the 3 lines" in action and "77600" in action, action
    actions.apply_hide_rule(store.conn, {"payer_group": ANY_PAYER, "signal": "*", "code": "77600", "actor": "the owner", "at": dd(1)})
    action, _all = step(store, ledger, tmp_path)
    assert "for the 2 lines" in action and "77600" not in action, action


def test_a_payment_taken_back_on_another_day_is_no_part_of_the_one_the_letter_answers(store, ledger, tmp_path):
    """One service went back weeks before the other: the letter's payment, and its day, are the main service's alone."""
    billed = {"13101": 400, "11402": 300}
    pay_ = lambda code, paid, lcn, sign=1: ln(code, sign * billed[code], sign * paid, [("CO", "45", sign * (billed[code] - paid))], svc=dd(0), lcn=lcn,      # noqa: E731
                                              allowed=paid if sign > 0 else None)
    no = lambda code, lcn: ln(code, billed[code], 0, [("CO", "45", billed[code])], svc=dd(0), lcn=lcn)      # noqa: E731
    say = lambda k, on, *claims: remit(store, trace=F.check_no(k), paid_on=dd(on), payer=ANT["payer_name"], claims=[      # noqa: E731
        dict(c, pcn=F.claim_id(1), cfi="12", received=dd(8)) for c in claims])
    say(1, 20, {"status": "1", "lines": [pay_("13101", 200, "1"), pay_("11402", 60, "2")]})
    say(2, 50, {"status": "22", "lines": [pay_("11402", 60, "2", -1)]}, {"status": "4", "lines": [no("11402", "2")]})
    say(3, 70, {"status": "22", "lines": [pay_("13101", 200, "1", -1)]})
    tk = say(4, 70, {"status": "4", "lines": [no("13101", "1"), no("11402", "2")]})
    item(store, signal="CLAIM_DENIED_UNPAID", category="denial", carc=None, carc_group=None, rarc=None, actionable="appeal", title="Claim denied and never paid", procedure_code=None,
         billed_code=None, modifiers=None, charge_cents=60000, expected_cents=26000, shortfall_cents=26000, payment_date=dd(70), service_date=dd(0), line_key=None, claim_key=f"{tk}-0",
         transaction_key=tk, appeal_deadline=dd(250), deadline_basis="the plan's window to dispute", evidence={"codes": ["11402", "13101"], "unpaid": [["11402", dd(0)], ["13101", dd(0)]]}, **ANT)
    action, _all = step(store, ledger, tmp_path, today=90)
    assert "it paid 13101 $200.00 on Mar 22, 2026" in action and "$260.00" not in action, action
    text = letter(store, tmp_path, today=90)
    assert "The plan paid $200.00 for CPT 13101" in text and "$260.00" not in text, text


def test_a_line_whose_units_nobody_gave_is_not_called_one_a_day(store, ledger, tmp_path):
    refused(store, "J7345", "96", "N362", payer=UHC, signal="DENIED_NONCOVERED", units=None)
    store.conn.execute("UPDATE lines SET paid_units=NULL")
    action, _all = step(store, ledger, tmp_path)
    assert action.startswith("Compare the units billed for J7345"), action


def test_the_practices_own_number_on_the_claim_as_sent_is_no_clinician(store, tmp_path):
    """The claim itself went out under the practice's number, and the remittance names nobody: the letter leaves the name to the person."""
    refused(store, "17000", "50", payer=ANT, signal="DENIED_MEDICAL_NECESSITY", actionable="appeal")
    clinician(store, npi="1999999999", name=("A PRACTICE LLC", None))
    practice(store, "1999999999")
    text = letter(store, tmp_path)
    never(text, "1999999999", "A PRACTICE LLC")
    assert "Rendering provider: [" in text, text


def test_a_void_names_no_clinician(store, tmp_path):
    """The last thing sent for the claim cancelled it under another clinician's number: the claim that was answered names its own."""
    refused(store, "17000", "50", payer=ANT, signal="DENIED_MEDICAL_NECESSITY", actionable="appeal")
    clinician(store)
    store.conn.execute("INSERT INTO claims_837 (claim_837_key, file_sha256, patient_control_number, frequency_code, bht_created, rendering_npi, service_date) "
                       "VALUES ('C837-2', 'f', ?, '8', ?, '1000000011', ?)", (F.claim_id(1), dd(12).replace("-", ""), dd(0)))
    text = letter(store, tmp_path)
    assert "NPI 1777777772" in text and "1000000011" not in text, text


# ------------------------------------------------------------------------------------------ the card that says where to send it
def card(store, ledger, today=60) -> tuple[dict | None, str]:
    """The item's card as the panel shows it, with the page's instruction."""
    from remitwatch import routes
    out = told(store, ledger, None, "server", dd(today))
    return routes.card(store.conn, "F1", explain=out, today=dd(today)), out["next_step"]["action"]


CARDS = {
    # what the payer said: (code, carc, rarc, payer, signal, actionable, more) -> (the page's words, the card's request, the second one beside it)
    "papers it asked for": (("17000", "252", "M127", ANT, "DENIED_MISSING_INFO", "correct_and_resubmit", {}), "it asked for the medical record", "records_or_attachments",
                            "reconsideration_or_first_appeal"),
    "papers Medicare asked for": (("17000", "252", "M127", MED, "DENIED_MISSING_INFO", "correct_and_resubmit", {}), "redetermination", "medicare_redetermination", None),
    "the patient's own answer": (("17000", "16", "N179", ANT, "DENIED_MISSING_INFO", "correct_and_resubmit", {}), "Call the patient", "claim_status_or_reprocess", None),
    "a diagnosis to correct": (("17000", "16", "M76", HUM, "DENIED_MISSING_INFO", "correct_and_resubmit", {}), "send a corrected claim", "corrected_claim", None),
    "a diagnosis Medicare reopens": (("17000", "50", "N115", MED, "DENIED_MEDICAL_NECESSITY", "appeal", {}), "ask for a reopening to correct it; if it was right, file a redetermination",
                                     "medicare_reopening", "medicare_redetermination"),
    "a policy, no rule of its own": (("17000", "96", "N115,N386", HUM, "DENIED_NONCOVERED", "review", {}), "send a corrected claim; if it was right, dispute the denial", "corrected_claim",
                                     "reconsideration_or_first_appeal"),
    "a course": (("G6001", "197", "", ANT, "DENIED_AUTH", "review", {}), "dispute the denial", "reconsideration_or_first_appeal", None),
    "too many days": (("77280", "96", "N362", UHC, "DENIED_NONCOVERED", "review", {}), "Dispute the denial", "reconsideration_or_first_appeal", None),
    "filed too late": (("99203", "29", "", ANT, "DENIED_TIMELY_FILING", "review", {}), "came too late", "timely_filing_proof", None),
    "another plan's claim": (("17000", "109", "", MED, "DENIED_NONCOVERED", "review", {}), "Find the plan that covered the patient", None, None),
    "the practice's enrollment": (("17000", "96", "N198", KYM, "DENIED_ENROLLMENT", "review", {}), "enrolled", None, None),
}


@pytest.mark.parametrize("name", CARDS)
def test_the_card_that_says_where_to_send_it_follows_the_pages_own_step(store, ledger, name):
    """The card called the papers a payer had asked for a corrected claim, sent a Medicare reopening as a redetermination, and was missing where a page
    disputes a denial its signal has no rule for (about 260 pages, 31 Dec 2026)."""
    (code, carc, rarc, payer, signal, actionable, kw), says, request, beside = CARDS[name]
    if name == "a course":
        other_day(store, 11, 1, code, reason=carc, payer=payer)
    refused(store, code, carc, rarc, payer=payer, signal=signal, actionable=actionable, **kw)
    got, action = card(store, ledger)
    assert says in action, action
    assert (got or {}).get("request") == request, (got or {}).get("request")
    if request:
        assert ((got.get("also") or {}).get("request")) == beside, got.get("also")
        assert got["request_why"] and (not beside or got["also"]["why"]), got["request_why"]


def test_papers_go_the_way_of_a_dispute_where_no_way_of_their_own_is_on_file(store, ledger):
    """Ten cards of a health fund lost the checked way they had, for "no checked route for this payer yet"."""
    from remitwatch import routes
    fund = dict(payer_name="TESTCARE FUND", payer_group="UMWA Health & Retirement Funds", payer_kind="commercial")
    assert not [r for r in routes.table()["routes"] if r["group"] == fund["payer_group"] and r["request"] == "records_or_attachments"]
    refused(store, "17000", "252", "M127", payer=fund, signal="DENIED_MISSING_INFO", actionable="appeal")
    got, action = card(store, ledger)
    assert "it asked for the medical record" in action, action
    assert got["request"] == "reconsideration_or_first_appeal" and got["best"] and not got["fallback"] and "also" not in got, got
    assert got["sent_words"] == "a first-level appeal" and got["request_why"].startswith("The payer asked for papers"), got


def test_a_visit_medicare_refused_beside_a_surgery_asks_for_the_reopening_its_page_names(store, ledger):
    refused(store, "99213", "97", payer=MED, signal="EM_BUNDLED_MOD57_MAJOR", actionable="appeal", mods="57", category="bundling",
            beside=(ln("14060", 900, 600, [("CO", "45", 300)], svc=dd(0), lcn="2", allowed=600), ln("17311", 700, 400, [("CO", "45", 300)], svc=dd(0), lcn="3", allowed=400)))
    got, action = card(store, ledger)
    assert "for a reopening to add 25" in action, action
    assert got["request"] == "medicare_reopening" and got["also"]["request"] == "medicare_redetermination", got
    assert got["also"]["why"] == "Only if Medicare turns the reopening down.", got["also"]


def test_a_billing_note_to_read_first_has_no_card_yet(store, ledger, monkeypatch):
    """Where the page starts with something else to look at, nothing goes to the payer yet."""
    refused(store, "77280", "96", "N362", payer=UHC, signal="DENIED_NONCOVERED")
    got, _action = card(store, ledger)
    assert got["request"] == "reconsideration_or_first_appeal"
    out = told(store, ledger, None, "server", dd(60))
    from remitwatch import routes
    out["next_step"].pop("asks")
    assert routes.card(store.conn, "F1", explain=out, today=dd(60)) is None


# ---- a short payment the plan cut as a later procedure although it was the day's dearest

MOHS_REPAIR = [("17313", 604.0, 302.0), ("13121", 285.0, 142.0)]


def halved(store, services=None, short=30200, ev=None, share=None, other_claim=(), reason="45", tmp=None, **kw) -> str:
    """The first service was allowed at about half: a claim with the day's other procedures, some of them on another claim of the patient."""
    services = services or MOHS_REPAIR
    code, usual, allowed = services[0]
    lines = [ln(c, 1000, a, [("CO", reason if n == 0 else "45", 1000 - a)], lcn=str(n + 1), allowed=a) for n, (c, _u, a) in enumerate(services)]
    more = [{"pcn": F.claim_id(2), "patient_id": "MEMBER-TEST-1", "lines": [ln(c, 1000, a, [("CO", "45", 1000 - a)], allowed=a) for c, a in other_claim]}] if other_claim else []
    tk = remit(store, trace=F.check_no(1), paid_on=dd(26), claims=[{"pcn": F.claim_id(1), "pccn": "PCN-A", "patient_id": "MEMBER-TEST-1", "received": dd(3), "lines": lines}, *more],
               payer=kw.pop("payer", HUM)["payer_name"])
    evidence = {"basis": f"Humana usual 2026 rate for {code} (physician, n=48)", "highest_valued": True, **(ev or {}), **({"to_patient": share} if share else {})}
    item(store, signal=kw.pop("signal", "UNDERPAID_VS_OWN_RATE"), category="underpayment", carc=None, carc_group=None, rarc=None, procedure_code=code, billed_code=code,
         charge_cents=100000, allowed_cents=int(allowed * 100), paid_cents=int(allowed * 100), expected_cents=int(usual * 100), shortfall_cents=short, payment_date=dd(26),
         line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk, evidence=json.dumps(evidence), **{**HUM, **kw})
    return tk


ORDER = "(CMS Claims Processing Manual, chapter 12, section 40.6)"


@pytest.mark.parametrize("host", HOSTS)
def test_the_days_dearest_procedure_cut_as_a_later_one_is_argued_by_the_days_order(store, ledger, tmp_path, host):
    """The page gives the argument (only the lower-valued procedures take that reduction), and 58 letters said instead that nothing on the
    remittance explained the lower amount (31 Dec 2026)."""
    halved(store)
    got = packet(store, tmp_path, host)
    text = " ".join(got["letter"].split())
    assert "CPT 17313 on the date of service above was allowed at $302.00. The plan's usual allowed amount for this code and provider type is $604.00, as 48 of" in text, text
    assert ("CPT 17313 was the highest-valued procedure of that day, beside CPT 13121 (allowed at $142.00), and it was allowed at about half, as if it were a later one. A "
            "multiple-procedure reduction applies to the lower-valued procedures of a day: the highest-valued one is paid in full " + ORDER + ".") in text, text
    assert "Please reprocess the day in that order and pay the difference, or send the plan's written multiple-procedure policy and the order it used." in text, text
    assert "Requested action: allow CPT 17313 at its full amount of $604.00 and pay the $302.00 still owed." in text, text
    never(text, "No multiple-procedure reduction", "reconcile the allowed amount", "reason code 59", "the reduction belongs on", "own part", "None")
    assert "Shortfall: $302.00\n" in got["evidence"] + "\n" and "for the day" not in got["evidence"], got["evidence"]
    out = told(store, ledger, tmp_path, "server", dd(60))
    assert "17313 was the highest-valued procedure of the day" in words(out), words(out)


BACK = {"same_day": [{"code": "14040", "claim": F.claim_id(2), "setting": "facility", "allowed_cents": 49000, "rate_cents": 49000, "share": 0.5, "due_cents": 24500}],
        "net_cents": 4700, "back_cents": 24500}


def test_a_procedure_of_the_same_claim_is_not_said_to_be_on_another(store, tmp_path):
    halved(store, ev={"same_day": [{"code": "13121", "claim": F.claim_id(1), "setting": "facility", "allowed_cents": 14200, "rate_cents": 28500, "share": 0.5, "due_cents": 14250}]})
    text = letter(store, tmp_path)
    assert "beside CPT 13121 (allowed at $142.00)" in text, text
    never(text, "on our claim")


def test_a_cheaper_procedure_paid_in_full_is_counted_against_what_is_owed(store, tmp_path):
    """The letter named two prices $292.00 apart and asked for $47.00, without a word on why."""
    halved(store, [("17311", 584.0, 292.0)], short=4700, ev=BACK, other_claim=[("14040", 490)])
    got = packet(store, tmp_path)
    text = " ".join(got["letter"].split())
    assert f"beside CPT 14040 (on our claim {F.claim_id(2)}, allowed at $490.00), and it was allowed at about half" in text, text
    assert "With CPT 17311 allowed in full, the reduction belongs on CPT 14040 and takes $245.00 off the amount allowed there. For the day, $47.00 is still owed." in text, text
    assert "allow CPT 17311 at its full amount of $584.00, with any reduction on the lower-valued procedure instead, and pay the $47.00 still owed." in text, text
    never(text, "at least", "own part")
    assert "Shortfall: $47.00 for the day, with the reduction on the lower-valued procedure" in got["evidence"], got["evidence"]


def test_a_procedure_whose_answer_we_do_not_have_is_named_without_our_gap(store, tmp_path):
    ev = dict(BACK, same_day=[dict(BACK["same_day"][0], allowed_cents=None, answer="not on file")])
    halved(store, [("17311", 584.0, 292.0)], short=4700, ev=ev)
    got = packet(store, tmp_path)
    text = " ".join(got["letter"].split())
    assert f"beside CPT 14040 (on our claim {F.claim_id(2)}), and it was" in text and "For the day, at least $47.00 is still owed." in text, text
    never(text + got["evidence"], "not on file", "allowed at $0.00", "refused")


def test_two_cheaper_procedures_share_the_reduction(store, tmp_path):
    ev = {"net_cents": 9000, "back_cents": 20200}
    halved(store, [("17311", 584.0, 292.0), ("13121", 285, 285.0), ("12032", 119, 119.0)], short=9000, ev=ev)
    text = letter(store, tmp_path)
    assert "beside CPT 13121 (allowed at $285.00) and CPT 12032 (allowed at $119.00), and it was" in " ".join(text.split()), text
    assert "the reduction belongs on the lower-valued procedures and takes $202.00 off the amount allowed there. For the day, $90.00 is still owed." in text, text


@pytest.mark.parametrize("back", [0, 24500])
def test_only_the_plans_own_part_is_asked_for_where_the_member_may_not_be_billed(store, tmp_path, back):
    """A member the state's Medicaid program pays the cost share of: the rest of the difference is no money the plan owes."""
    ev = dict(BACK, back_cents=back, net_cents=4700 if back else 29200)
    halved(store, [("17311", 584.0, 292.0)], short=3700, ev=ev, other_claim=[("14040", 490 if back else 245)])
    text = letter(store, tmp_path)
    assert f"The plan's own part of {'that' if back else 'the difference'} is $37.00." in text and "pay the $37.00 still owed" in text, text


def test_a_refused_procedure_of_the_day_is_named_as_refused(store, tmp_path):
    halved(store, [("17313", 604.0, 302.0), ("13121", 285, 0)])
    text = " ".join(letter(store, tmp_path).split())
    assert "beside CPT 13121 (refused), and it was" in text, text


def test_the_only_procedure_of_the_day_is_no_second_one(store, ledger, tmp_path):
    halved(store, [("17313", 604.0, 302.0), ("99213", 90, 90.0)])
    text = " ".join(letter(store, tmp_path).split())
    assert ("CPT 17313 was the only procedure of that day a multiple-procedure reduction can apply to, and it was allowed at about half. The reduction starts with a day's second "
            "procedure " + ORDER + ".") in text, text
    assert "Please reprocess the line at its full amount and pay the difference" in text, text
    never(text, "99213", "the day in that order")
    assert "17313 was the only procedure of the day" in words(told(store, ledger, tmp_path, "server", dd(60)))


def test_an_add_on_code_takes_no_such_reduction(store, tmp_path):
    halved(store, [("17312", 360.0, 180.0), ("17311", 584, 584.0)], short=18000, ev={"highest_valued": False})
    text = " ".join(letter(store, tmp_path).split())
    assert "CPT 17312 is an add-on code: it is priced in full beside its primary procedure, never reduced as a later procedure. It was allowed at about half." in text, text
    never(text, "highest-valued", "40.6")


def test_the_plans_own_reason_for_the_cut_is_named_where_it_gives_one(store, tmp_path):
    halved(store, reason="59")
    text = " ".join(letter(store, tmp_path).split())
    assert "The remittance gives reason code 59 (multiple or concurrent procedure rules) for the cut." in text, text


def test_a_share_on_the_member_is_worked_out_again_and_no_difference_is_asked_for(store, tmp_path):
    halved(store, share={"deductible": 30200})
    text = " ".join(letter(store, tmp_path).split())
    assert "Please reprocess the day in that order, or send the plan's written" in text and "recalculate the member's cost share" in text, text
    assert "Requested action: reprocess at the expected allowed amount of $604.00, with the member's cost share" in text, text
    never(text, "pay the difference", "still owed")


def test_a_later_procedure_of_the_day_makes_no_such_argument(store, tmp_path):
    """A dearer procedure was paid in full that day: the cut is the plan's rule, and the page says to check first."""
    halved(store, [("13121", 285.0, 142.0), ("17313", 604, 604.0)], short=14300, ev={"highest_valued": False})
    never(letter(store, tmp_path), "highest-valued", "40.6", "only procedure")


@pytest.mark.parametrize("percent, tail", [("100", False), ("85", True)])
def test_a_plan_that_pays_a_clinician_the_whole_price_is_not_told_of_a_share(percent, tail):
    said = appeals.usual_words({"basis": f"Humana usual 2026 rate for 99214 (physician, n=48), {percent}% of it for a PA or NP"})
    assert ("% of it this plan pays" in said) is tail and said.startswith("as "), said


# ---- what a page's step asks for, and the card that follows it, at the edges

@pytest.mark.parametrize("kind", ["wrong_payer", "no_coverage", "not_member", "returned", "enrollment"])
def test_work_that_goes_to_nobody_or_to_another_plan_asks_this_one_for_nothing(kind):
    said = {"kind": kind, "do": "Find the plan that covered the patient that day. If it is this one, dispute the denial.", "packet": True}
    assert answer_steps.asks_for(said) == [] and answer_steps.asks_for(dict(said, kind="course")) == ["dispute"]
    assert answer_steps.asks_for(None) == [] and answer_steps.asks_for({"do": "dispute the denial"}) == []


def test_original_medicare_takes_a_redetermination_where_a_plan_takes_a_dispute():
    from remitwatch import routes
    assert routes._as_the_page(["dispute"], True)[0] == "medicare_redetermination" and routes._as_the_page(["dispute"], False)[0] == "reconsideration_or_first_appeal"
    assert routes._as_the_page(["corrected", "dispute"], True)[2] == "medicare_redetermination"


@pytest.mark.parametrize("route", ["appeal", "decide"])
def test_a_late_filing_sends_its_proof_whatever_the_pages_route(store, route):
    from remitwatch import routes
    refused(store, "99203", "29", payer=ANT, signal="DENIED_TIMELY_FILING")
    f = dict(store.conn.execute("SELECT * FROM findings").fetchone())
    got = routes._request(store.conn, f, {}, {"route": route, "asks": ["dispute"]}, dd(60))
    assert got["request"] == "timely_filing_proof", got
    assert route == "appeal" or routes._request(store.conn, f, {}, {"route": route}, dd(60))["request"] is None


# ---- the plan's own payment of the code on another day: an argument only where the two days are alike

HMA = dict(HUM, payer_group="Humana Medicare Advantage")          # (the group an answer of this payer's reads as: its filing code is 16)


def another_day(store, n: int, *lines, k: int = 2, payer=HMA) -> None:
    """The same patient's claim of the day `n` days from the item's: (code, modifiers, paid, units) each."""
    remit(store, trace=F.check_no(k), paid_on=dd(n + 20), payer=payer["payer_name"], claims=[
        {"pcn": F.claim_id(k), "status": "1", "cfi": "16", "patient_id": "MEMBER-TEST-1", "lines": [
            ln(c, 600, p, [("CO", "45", 600 - p)], svc=dd(n), lcn=str(i), mods=m, units=u, allowed=p) for i, (c, m, p, u) in enumerate(lines, 1)]}])


EAR, SKIN, LIGHT = ("69100", "59", 40, 1), ("11102", "59", 80, 1), ("17000", "59", 30, 1)
paid_line = lambda c, m=None, p=80, u=1, n=2, adj=None: ln(c, 600, p, adj or [("CO", "45", 600 - p)], svc=dd(0), lcn=str(n), mods=m, units=u, allowed=p or 80)      # noqa: E731
ALIKE = {
    # (the other day's lines, what the plan paid on the item's day beside it, whether that day answers the refusal)
    "the same procedures": ([EAR, SKIN], [paid_line("11102", "59")], True),
    "more procedures than on this day": ([EAR, SKIN, LIGHT], [paid_line("11102", "59")], True),
    "the other side": ([("69100", "59,LT", 40, 1), SKIN], [paid_line("11102", "59")], True),
    "a visit and a slide are no company": ([EAR, SKIN], [paid_line("11102", "59"), paid_line("99213", "25", n=3), paid_line("88305", n=4)], True),
    "nothing beside it on either day": ([EAR], [], True),
    "the code alone": ([EAR], [paid_line("11102", "59")], False),
    "another procedure in its place": ([EAR, LIGHT], [paid_line("11102", "59")], False),
    "one the plan left to the patient": ([EAR], [paid_line("11102", "59", p=0, adj=[("CO", "45", 520), ("PR", "1", 80)])], False),
    "with a modifier this line lacks": ([("69100", "58,59", 40, 1), SKIN], [paid_line("11102", "59")], False),
    "one of the code, as on this day": ([EAR, SKIN], [paid_line("11102", "59"), paid_line("69100", "59", p=40, n=3)], False),
    "two of the code, one on this day": ([("69100", "59", 80, 2), SKIN], [paid_line("11102", "59"), paid_line("69100", "59", p=40, n=3)], True),
}


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("case", list(ALIKE))
def test_a_payment_on_another_day_is_an_argument_only_where_the_days_are_alike(store, ledger, tmp_path, case, host):
    """Six pages told the biller that the plan had paid the code on another day "with nothing different": an ear biopsy paid where it was the
    day's only one, a strap paid on days with no surgery (the reading of 31 Dec 2026). The page and its letter say it where it is so."""
    other, beside, alike = ALIKE[case]
    another_day(store, -30, *other)
    refused(store, "69100", "97", "M15", payer=HMA, signal="PROCEDURE_BUNDLED", actionable="appeal", category="bundling", mods="59,RT", beside=tuple(beside))
    said = step(store, ledger, tmp_path, host)[1]
    alike = alike and host == "server"              # (the dashboard's copy has none of the patient's other claims: page and letter say nothing of them)
    assert ("paid 69100 for this patient on 1 other date (Jan 31, 2026) with nothing different" in said) is alike, said
    got = packet(store, tmp_path, host)
    assert ("The plan paid CPT 69100 for the same patient on Jan 31, 2026, with the same services beside it." in got["letter"]) is alike, got["letter"]
    assert ("The plan's remittance that paid 69100 on that day" in got["attachments"]) is alike, got["attachments"]


def test_a_procedure_of_the_patients_other_claim_that_day_is_company_too(store, ledger, tmp_path):
    another_day(store, -30, EAR)
    another_day(store, 0, ("14040", None, 300, 1), k=5)
    refused(store, "69100", "97", "M15", payer=HMA, signal="PROCEDURE_BUNDLED", actionable="appeal", category="bundling", mods="59")
    assert "nothing different" not in step(store, ledger, tmp_path)[1]


def test_several_such_days_are_all_named(store, ledger, tmp_path):
    for k, n in enumerate((-60, -30, -20), 2):
        another_day(store, n, EAR, SKIN, k=k)
    refused(store, "69100", "97", "M15", payer=HMA, signal="PROCEDURE_BUNDLED", actionable="appeal", category="bundling", mods="59", beside=(paid_line("11102", "59"),))
    assert "on 3 other dates (Jan 1, 2026, Jan 31, 2026, Feb 10, 2026) with nothing different" in step(store, ledger, tmp_path)[1]
    got = packet(store, tmp_path)
    assert "for the same patient on Jan 1, 2026, Jan 31, 2026 and Feb 10, 2026, with the same services beside it." in got["letter"], got["letter"]
    assert "The plan's remittances that paid 69100 on those days" in got["attachments"], got["attachments"]


def test_a_refusal_over_need_asks_for_the_same_only_where_the_diagnosis_was_the_same(store, ledger, tmp_path):
    """What the claim of the other day said the service was for is not compared, so the page does not say that nothing differed. What was done
    beside it has no part in such a refusal: the day counts whatever its company."""
    another_day(store, -30, ("17000", None, 50, 1))
    refused(store, "17000", "50", payer=HMA, signal="DENIED_MEDICAL_NECESSITY", actionable="appeal", beside=(paid_line("11102", "59"),))
    said = step(store, ledger, tmp_path)[1]
    assert "paid 17000 for this patient on 1 other date (Jan 31, 2026): where it went out with the same diagnosis, ask it to pay this one the same way." in said, said
    assert "nothing different" not in said, said


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("paid", [True, False])
def test_a_treatment_day_refused_under_a_policy_names_the_day_the_plan_paid(store, ledger, tmp_path, paid, host):
    """The page says "though it paid 77437 of the 8th for the same patient"; the letter left out the best argument it had (two letters)."""
    if paid:
        other_day(store, 2, 8, "77437", paid=300, mods="KX")
    refused(store, "77437", "96", "N115,N386", signal="DENIED_NONCOVERED", mods="KX")
    action = step(store, ledger, tmp_path, host)[0]
    got = packet(store, tmp_path, host)
    assert ("though it paid 77437 of Mar 10, 2026 for the same patient" in action) is paid, action
    assert ("The plan paid CPT 77437 of Mar 10, 2026 for the same patient on its remittance of Mar 30, 2026." in got["letter"]) is paid, got["letter"]
    assert any("on which it paid 77437 of Mar 10, 2026" in x for x in got["attachments"]) is paid, got["attachments"]
    assert "meet the coverage policy the plan cites (N115 and N386)" in got["letter"], got["letter"]


# ---- words that fit the claim

@pytest.mark.parametrize("code, beside, mohs", [("69100", ["11102", "17000"], False), ("11102", ["17311", "69100"], True), ("17312", ["14040"], True), ("14040", ["17311"], True),
                                                ("11102", [], False)])
def test_mohs_surgery_is_spoken_of_only_where_there_was_any(store, tmp_path, code, beside, mohs):
    refused(store, code, "236", signal="PROCEDURE_BUNDLED", actionable="appeal", category="bundling", mods="59", evidence={"same_day_codes": beside})
    text = letter(store, tmp_path)
    assert ("Mohs micrographic surgery stages" in text) is mohs, text
    assert "There is no National Correct Coding Initiative procedure-to-procedure edit" in text and "separate lesion" in text, text


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("signal", ["PROCEDURE_BUNDLED", "ADDON_BUNDLED"])
def test_a_frozen_section_counted_in_a_surgery_is_argued_by_its_specimen(store, ledger, tmp_path, signal, host):
    """The page: "88331 is separately reportable: it is the reading of a specimen of its own, as the pathology report shows"."""
    refused(store, "88331", "236", signal=signal, actionable="appeal", category="bundling", mods="59", beside=(paid_line("17311", p=300), paid_line("11102", n=3)),
            evidence={"same_day_codes": ["11102", "17311"]})
    said = "it is the reading of a specimen of its own, as the pathology report shows"
    assert said in step(store, ledger, tmp_path, host)[1]
    text = letter(store, tmp_path, host)
    assert f"CPT 88331 is separately reportable: {said}." in text and "The day's other services: 11102 and 17311." in text, text
    never(text, "separate lesion", "Mohs micrographic", "stage(s)")


@pytest.mark.parametrize("carc, rarc, counted", [("96", "N130", False), ("A1", "N130", False), ("96", "M144,N130", True), ("97", "", True), ("97", "M144", True)])
def test_a_plan_that_names_only_its_own_rules_is_not_said_to_have_counted_the_visit_in(store, ledger, tmp_path, carc, rarc, counted):
    """A1 or 96 with N130 says "see the plan's rules" and no more: two letters told the plan that it had denied the visit "as part of a procedure's payment"."""
    another_day(store, -20, ("14021", None, 600, 1))
    refused(store, "99213", carc, rarc, signal="DENIED_NONCOVERED" if carc != "97" else "EM_BUNDLED_MOD24", actionable="appeal", mods="24,25",
            beside=(paid_line("17000", "59"),))
    run_keeps(store)
    text = letter(store, tmp_path)
    assert "Modifier 24, for the 14021 of Feb 10, 2026" in text and "Modifier 25, for 17000" in text, text
    assert ("was denied as part of a procedure's payment (reason code" in text) is counted, text
    assert (f"was denied with reason code {carc}, remark N130, which names no reason but the plan's own rules. If the plan counted the visit as part of a "
            "procedure's payment, it was not part of one:" in text) is not counted, text
    assert (f"visit 99213 denied as part of a procedure's payment ({carc})" in text.split("\n")[0]) is counted, text


@pytest.mark.parametrize("host", HOSTS)
def test_a_drug_goes_by_its_code_never_by_the_number_on_its_package(store, ledger, tmp_path, host):
    drug = ln("00011122233", 900, 0, [("CO", "197", 900)], svc=dd(0), lcn="2", ocode="J2327")
    given = ln("96372", 60, 0, [("CO", "197", 60)], svc=dd(0), lcn="3")
    refused(store, "99214", "197", signal="DENIED_AUTH", actionable="appeal", mods="25", beside=(drug, given))
    action, text = step(store, ledger, tmp_path, host)[0], letter(store, tmp_path, host)
    assert "with 96372 and J2327 given or done the same day" in action and "00011122233" not in action, action
    assert "96372 and J2327, given or done the same day, are questions apart from the visit" in text and "00011122233" not in text, text


# ---- on paper ----------------------------------------------------------------------------------------------------------------------------------------

def printed(p: dict) -> list[str]:
    """The words of each page of the PDF that goes to the plan."""
    from pypdf import PdfReader
    return [x.extract_text() for x in PdfReader(io.BytesIO(notes.render_pdf(p))).pages]


def test_no_line_of_the_evidence_page_runs_off_the_paper(store, tmp_path):
    """The lines were printed as they are: on 563 of 935 letters one ended at the paper's edge, in the middle of the reason or the price (31 Dec 2026)."""
    halved(store, [("17311", 584.0, 292.0)], short=4700, ev=BACK, other_claim=[("14040", 490)])
    p = packet(store, tmp_path)
    assert max(len(x) for x in p["evidence"].split("\n")) > 123, p["evidence"]            # (more characters than the paper is wide)
    page = next(x for x in printed(p) if x.startswith("Remittance evidence"))
    block = page.split("Enclosures")[0].replace("Remittance evidence", "", 1)
    assert max(len(x) for x in block.split("\n")) <= 97, block
    assert block.split() == p["evidence"].split(), block                                   # (every word of it, in its order)


def test_a_line_that_goes_on_is_set_in_below_its_start():
    text = "HEAD\n         RARC M97: " + "not paid to the practitioner " * 6 + "\n  Payer: X   Payer ID: 1"
    got = notes._wrap(text, 60, hang=4).split("\n")
    assert got[0] == "HEAD" and got[1].startswith("         RARC M97: not") and got[-1] == "  Payer: X   Payer ID: 1", got
    assert len(got) == 6 and all(x.startswith(" " * 13) and x[13] != " " and len(x) <= 60 for x in got[2:-1]), got
    assert notes._wrap("  a note " + "word " * 30, 60).split("\n")[1].startswith("word"), "a visit note stays as it was"
