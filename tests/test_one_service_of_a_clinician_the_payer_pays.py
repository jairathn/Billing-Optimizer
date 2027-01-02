"""A refusal over one service of a clinician the payer pays for the rest, and the care of a surgery's wound (2 Jan 2027).

The site closed a wound complication's care (drained, or closed again) refused inside a surgery's follow-up period as "part of the surgery's fee". Over
three years the practice sent every one of six such refusals again with the modifier its note supported, and every one was paid. One more stood open and
hidden. It is work now: the page names the surgery, and the two notes decide between 78, 58, 79 and letting it go.

That one was refused because the clinician "was not eligible to be paid for this service on this day" (CO-B7), and its page would have sent credentialing
after an enrollment nothing was wrong with: the payer paid the same clinician for hundreds of other services in those weeks. Medicare paid 87 of 96 such
refusals later, 12 of them by itself. Where the payer paid the clinician around the day, the page asks it why, and for the service to be worked again.

Every patient, clinician, claim and amount is invented. Each test runs on the server's file store and on the serverless site's compact image.
"""
from __future__ import annotations

import json

import pytest

from remitwatch import appeals, stakes, story
from tests import ema_fixtures as F
from tests.test_guard_ci import items, rates_for, set_npi
from tests.test_guard_unposted_claims import _env, kind, ln, remit, run, world  # noqa: F401

MED, PLAN = "MEDICARE TEST REGION", "BLUE CROSS TEST"
SURGEON, CLINICIAN, ANOTHER = "1999999980", "1999999991", "1999999975"
SURGERY, VISIT, ANSWERED = "2026-03-02", "2026-03-09", "2026-03-25"
TODAY = "2026-04-15"


def remark(store, pcn, code, rarc):
    """The payer's remark beside a refused line."""
    store.conn.execute("""INSERT INTO remarks (transaction_key, claim_key, line_key, level, qualifier, code)
                          SELECT transaction_key, claim_key, line_key, 'line', 'HE', ? FROM lines WHERE patient_control_number = ? AND procedure_code = ?""", (rarc, pcn, code))
    store.conn.commit()


def strangers(store):
    """The claims of other patients carry member numbers and first names of their own."""
    store.conn.execute("""UPDATE claims SET patient_id = 'MEMBER-' || patient_control_number, patient_first = 'OTHER'
                          WHERE patient_last LIKE 'RATEPATIENT%' OR patient_last LIKE 'OTHERPATIENT%'""")
    store.conn.commit()


def refused(store, code="13160", *, group="CO", reason="B7", remarks=(), payer=MED, charge=700, mods=None, surgery="13101", visit=VISIT, beside=()):
    """A service the payer refused, seven days after a surgery of the same patient by another clinician of the practice, paid on its own claim. `beside`:
    the codes the payer paid on the same claim."""
    rates_for(store, code, charge * 0.6, charge, n0=50)
    strangers(store)
    if surgery:
        remit(store, trace="880000901", paid_on="2026-03-20", payer=payer, claims=[{"pcn": F.claim_id(12), "lines": [
            ln(surgery, 900, 284, [("CO", "45", 616)], svc=SURGERY)]}])
        set_npi(store, F.claim_id(12), SURGEON)
    remit(store, trace="880000902", paid_on=ANSWERED, payer=payer, claims=[{"pcn": F.claim_id(13), "lines": [
        ln(code, charge, 0, [(group, reason, charge)], svc=visit), *[ln(x, 150, 80, [("CO", "45", 70)], svc=visit) for x in beside]]}])
    set_npi(store, F.claim_id(13), CLINICIAN)
    if mods:
        store.conn.execute("UPDATE lines SET modifiers = ? WHERE patient_control_number = ?", (json.dumps(mods), F.claim_id(13)))
    for r in remarks:
        remark(store, F.claim_id(13), code, r)
    store.conn.commit()


def paid_to(store, npi, n, *, payer=MED, day="2026-03-05", code="99213", first=70, paid=80):
    """`n` services of other patients the payer paid that clinician for."""
    for i in range(n):
        remit(store, trace=f"8801{first + i:05d}", paid_on="2026-03-28", payer=payer, claims=[{"pcn": F.claim_id(first + i), "last": f"OTHERPATIENT{i}", "lines": [
            ln(code, 150, paid, [("CO", "45", 150 - paid)], svc=day)]}])
        set_npi(store, F.claim_id(first + i), npi)
    strangers(store)


def the_item(store, today=TODAY):
    run(store, today=today)
    got = [r for r in items(store, where=f"patient_control_number = '{F.claim_id(13)}'") if r["status"] == "open"]
    assert len(got) == 1, [(r["signal"], r["state_rule"]) for r in got]
    return got[0]


def page(store, f, today=TODAY):
    store.conn.row_factory = None
    got = story.explain(store.conn, f["finding_id"], today=today)["next_step"]
    return got["action"], "\n".join([got["action"], *got["steps"]])


# --------------------------------------------------------------------------------------------- the care of a surgery's wound
@pytest.mark.parametrize("code", ["10140", "10180", "12020", "12021", "13160"])
def test_the_care_of_a_wound_inside_the_surgerys_follow_up_period_is_work(world, code):
    store, _lg = world
    refused(store, code, reason="97", remarks=["M144"])
    f = the_item(store)
    assert (f["work_state"], f["state_rule"]) == ("work_now", "open"), (f["state_rule"], f["state_basis"])
    action, all_ = page(store, f)
    assert "Compare the note of Mar 9, 2026 with the note of the 13101 of Mar 2, 2026" in action and f"adds 79 to {code}" in action and "or 58 if" in action, all_
    assert "A return to the operating or procedure room for a complication takes 78" in all_ and "let it go" in all_, all_


# ------------------------------------------------------------------------------------ the clinician is paid for everything else
def test_a_refusal_over_one_service_asks_the_payer_why_and_leaves_the_enrollment_alone(world):
    store, _lg = world
    refused(store)
    paid_to(store, CLINICIAN, 3)
    f = the_item(store)
    assert (f["work_state"], f["signal"]) == ("work_now", "DENIED_PROVIDER"), (f["state_rule"], f["state_basis"])
    got = json.loads(f["evidence"])["clinician_paid"]
    assert {k: got[k] for k in ("n", "same", "first", "last")} == {"n": 3, "same": 0, "first": "2026-03-05", "last": "2026-03-05"}, got
    assert (got["after"]["code"], got["after"]["date"], got["after"]["global_days"]) == ("13101", "2026-03-02", 10), got
    assert f["title"] == "13160 denied: the payer says the clinician could not be paid for it that day (B7)", f["title"]
    action, all_ = page(store, f)
    assert action.startswith(f"Ask {MED} why it refused 13160, and for a reopening, by Jul 28, 2026: it says the clinician"), action
    assert "could not be paid for it on Mar 9, 2026 (CO-B7)" in action and "it paid the same clinician for 3 other services within a month of that day" in action, action
    assert "redentialing confirm" not in all_ and "start date" not in all_, all_


def test_the_page_of_a_wounds_care_names_the_surgery_before_it(world):
    store, _lg = world
    refused(store)
    paid_to(store, CLINICIAN, 3)
    _action, all_ = page(store, the_item(store))
    assert f"13160 came 7 days after the 13101 of Mar 2, 2026, on claim {F.claim_id(12)}" in all_ and "covers the care around it for 10 days" in all_, all_
    assert all(w in all_ for w in ("78 if", "58 if", "79 if", "None fits: let it go")), all_


@pytest.mark.parametrize("code, surgery", [("13160", None), ("17000", "13101")])
def test_no_surgery_is_named_where_none_came_before_or_the_service_is_no_wounds_care(world, code, surgery):
    store, _lg = world
    refused(store, code, surgery=surgery)
    paid_to(store, CLINICIAN, 3)
    f = the_item(store)
    action, all_ = page(store, f)
    assert "why it refused" in action and "came 7 days after" not in all_ and "78 if" not in all_, all_


@pytest.mark.parametrize("why", ["two services", "another clinician's", "another payer's", "two months before", "taken back", "a remark names the enrollment",
                                 "a remark names the taxonomy"])
def test_without_that_proof_the_enrollment_is_looked_up_first(world, why):
    store, _lg = world
    refused(store, remarks={"a remark names the enrollment": ["N570"], "a remark names the taxonomy": ["N288"]}.get(why, []))
    paid_to(store, ANOTHER if why == "another clinician's" else CLINICIAN, 2 if why == "two services" else 3, payer=PLAN if why == "another payer's" else MED,
            day="2026-01-06" if why == "two months before" else "2026-03-05")
    if why == "taken back":
        remit(store, trace="880000990", paid_on="2026-04-05", payer=MED, claims=[{"pcn": F.claim_id(70 + i), "last": f"OTHERPATIENT{i}", "status": "22", "lines": [
            ln("99213", -150, -80, [("CO", "45", -70)], svc="2026-03-05")]} for i in range(3)])
        for i in range(3):
            set_npi(store, F.claim_id(70 + i), CLINICIAN)
    f = the_item(store)
    assert "clinician_paid" not in json.loads(f["evidence"]), f["evidence"]
    action, _all = page(store, f)
    assert "credentialing confirm" in action and "why it refused" not in action, action


def test_another_payer_is_asked_to_work_the_claim_again_and_disputed_if_it_will_not(world):
    store, _lg = world
    refused(store, payer=PLAN)
    paid_to(store, CLINICIAN, 4, payer=PLAN)
    f = the_item(store)
    action, all_ = page(store, f)
    assert "why it refused 13160, and to process it again" in action and "for 4 other services within a month" in action, action
    assert "dispute the denial" in all_ and "reopening" not in all_ and "orrected claim" not in all_ and "redentialing confirm" not in all_, all_


def test_the_letter_says_what_the_payer_paid_the_same_clinician(world):
    store, _lg = world
    refused(store, payer=PLAN)
    paid_to(store, CLINICIAN, 4, payer=PLAN)
    f = the_item(store)
    text = appeals.build_packet({"finding": {**f, "evidence": json.loads(f["evidence"])}, "remit": {}, "claim": {}, "lines": []})["letter"]
    assert "paid the same clinician for 4 other services" in text and "effective date ___" not in text, text


@pytest.mark.parametrize("payer", [MED, PLAN])
def test_no_other_part_of_the_page_sends_staff_after_the_enrollment(world, payer):
    """The page's papers, its route and its list row say the same as its step."""
    store, _lg = world
    refused(store, payer=payer)
    paid_to(store, CLINICIAN, 4, payer=payer)
    f = the_item(store)
    store.conn.row_factory = None
    got = story.explain(store.conn, f["finding_id"], today=TODAY)
    text = json.dumps({k: v for k, v in got.items() if k != "story"})
    for wrong in ("enrollment record", "covers the date of service", "effective date", "rendering clinician as enrolled", "Fix the clinician's enrollment", "not enrolled"):
        assert wrong not in text, (wrong, text[max(0, text.find(wrong) - 300):text.find(wrong) + 200])
    assert "why it refused 13160" in text


def test_a_whole_claim_refused_this_way_is_asked_about_too(world):
    """The refusal stands on the claim, not on its line (claim status 4, the reason at claim level)."""
    store, _lg = world
    refused(store)
    store.conn.execute("DELETE FROM adjustments WHERE line_key IN (SELECT line_key FROM lines WHERE patient_control_number = ?)", (F.claim_id(13),))
    store.conn.execute("UPDATE claims SET claim_status_code = '4' WHERE patient_control_number = ?", (F.claim_id(13),))
    store.conn.execute("""INSERT INTO adjustments (transaction_key, claim_key, line_key, level, group_code, reason_code, amount_cents)
                          SELECT transaction_key, claim_key, NULL, 'claim', 'CO', 'B7', 70000 FROM claims WHERE patient_control_number = ?""", (F.claim_id(13),))
    store.conn.commit()
    paid_to(store, CLINICIAN, 3)
    f = the_item(store)
    assert f["signal"] == "CLAIM_DENIED_UNPAID" and json.loads(f["evidence"])["clinician_paid"]["n"] == 3, (f["signal"], f["evidence"])
    action, _all = page(store, f)
    assert "why it refused 13160" in action and "for 3 other services within a month of that day" in action, action


def test_a_number_that_stands_for_the_practice_says_nothing_of_the_clinician(world):
    """The payer names the practice where it should name the clinician: what it paid under that number is everybody's."""
    store, _lg = world
    refused(store)
    paid_to(store, CLINICIAN, 3)
    for table in ("claims", "lines"):
        store.conn.execute(f"UPDATE {table} SET rendering_provider_npi = ? WHERE rendering_provider_npi = ?", ("1999999967", CLINICIAN))
    store.conn.execute("UPDATE transactions SET payee_npi = '1999999967'")
    store.conn.commit()
    f = the_item(store)
    assert "clinician_paid" not in json.loads(f["evidence"]), f["evidence"]


def test_what_it_paid_on_the_same_claim_counts_too(world):
    """Three other services of the visit paid to the same clinician show it as well as another patient's."""
    store, _lg = world
    refused(store, beside=["99213", "11102", "96372"])
    f = the_item(store)
    assert json.loads(f["evidence"])["clinician_paid"]["n"] == 3, f["evidence"]
    action, _all = page(store, f)
    assert "why it refused 13160" in action and "for 3 other services" in action, action


@pytest.mark.parametrize("others, asked", [(2, "credentialing confirm"), (3, "why it refused")])
def test_the_service_paid_first_and_taken_back_is_no_other_service_and_the_page_names_that_payment(world, others, asked):
    """The payer paid the 13160, took the payment back and refused it CO-B7 on the same remittance: that payment is told first, and is never counted."""
    store, _lg = world
    refused(store)
    remit(store, trace="880000899", paid_on="2026-03-18", payer=MED, claims=[{"pcn": F.claim_id(13), "lines": [
        ln("13160", 700, 420, [("CO", "45", 280)], svc=VISIT)]}])
    remit(store, trace="880000900", paid_on=ANSWERED, payer=MED, claims=[{"pcn": F.claim_id(13), "status": "22", "lines": [
        ln("13160", -700, -420, [("CO", "45", -280)], svc=VISIT)]}])
    set_npi(store, F.claim_id(13), CLINICIAN)
    paid_to(store, CLINICIAN, others)
    run(store, today=TODAY)
    got = [r for r in items(store, where=f"patient_control_number = '{F.claim_id(13)}'") if r["status"] == "open" and r["signal"] == "DENIED_PROVIDER"]
    assert len(got) == 1, [(r["signal"], r["state_rule"]) for r in items(store)]
    _action, all_ = page(store, got[0])
    assert asked in all_, all_
    assert "paid it $420.00 on Mar 18, 2026 and took the payment back on Mar 25, 2026: ask why" in all_, all_


@pytest.mark.parametrize("held", ["second_share", "asked_share"])
def test_a_second_insurers_refusal_of_a_share_keeps_its_own_step(world, held):
    """The part the first insurer left, refused by the next one: whether that plan takes the clinician is asked as before (medicaid_second's record)."""
    store, _lg = world
    refused(store)
    paid_to(store, CLINICIAN, 3)
    det = run(store, today=TODAY)
    f = next(x for x in det.findings.values() if x["signal"] == "DENIED_PROVIDER")
    ev = json.loads(f["evidence"])
    assert ev.pop(stakes.PAID_NEAR)["n"] == 3
    f["evidence"] = json.dumps(ev)
    assert stakes.paid_near(det) == 1
    f["evidence"] = json.dumps({**ev, held: {"first": "MEDICARE", "cents": 1800}})
    assert stakes.paid_near(det) == 0 and stakes.PAID_NEAR not in f["evidence"]
