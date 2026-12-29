"""
Work already done, the patient's side, and Medicare's reopening (the item-by-item review of 1 Dec 2026, clusters K6, K7
and K11): the billers must never open an item a person already worked, a payer already settled or the patient owes.

K6. A Medicare medical-necessity denial gets the one-year reopening of a clerical error (42 CFR 405.980) only when its
    reason can be clerical. Never when a remark says the records were reviewed or missing (M25, M127 and the like), nor
    when the denial is Medicare's own re-adjudication after it paid the line (a post-payment review). A supplement that
    only followed Medicare's answer (OA-23) has nothing of its own to dispute once Medicare's windows close.
K7. A person's work on file makes the item wait for the payer's answer to that work; a person's later follow-up date in
    EMA holds it; a rebill's answer is found whatever payer group or claim id it came under.
K11. A whole claim the payer put on the patient goes to the patient's side; a processing that applied the allowed amount
    to the patient's deductible, coinsurance or copay settles the claim; a paper answer EMA posted answers a claim.

Every patient, claim, payer and amount is invented (the builders of tests/test_states.py). Each test runs on the server's
file store and on the compact in-memory image the serverless site builds (the store fixture of test_scoreboard_year).
"""
from __future__ import annotations

import datetime as dt

from remitwatch import codes, states, story
from tests import ema_fixtures as F
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import SVC, S, _env, item, line_key, ln, remit  # noqa: F401  (_env: the readers' settings)
from tests.test_story import plain

MEDICARE, MCARE = "KY MEDICARE TEST", "Medicare KY (CGS J15)"
SUPPLEMENT = "BLUE CROSS TEST"          # Anthem / BCBS, here as Medicare's supplement (a crossover)
MBASIS = codes.APPEAL_DEFAULTS["medicare"][1]


def d(n: int) -> str:
    """The day n days after the date of service (S, Mar 2, 2026)."""
    return (SVC + dt.timedelta(days=n)).isoformat()


def state(s, today: str, fid: str = "F1") -> dict:
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone())
    return states.state_of(s.conn, f, today=today)


def medicare_item(s, tk: str, *, rarc: str | None, pay: str, i: int = 0, code: str = "Q4205", charge: int = 1000) -> dict:
    """The item: Medicare's CO-50 answer of the line (claim i of the remittance tk), its deadline 120 days after it."""
    return item(s, signal="DENIED_MEDICAL_NECESSITY", carc="50", rarc=rarc, procedure_code=code, billed_code=code,
                charge_cents=charge * 100, expected_cents=charge * 100, shortfall_cents=charge * 100, payer_name=MEDICARE,
                payer_group=MCARE, payer_kind="medicare", payment_date=pay,
                appeal_deadline=(dt.date.fromisoformat(pay) + dt.timedelta(days=120)).isoformat(), deadline_basis=MBASIS,
                line_key=line_key(s, tk, i=i), claim_key=f"{tk}-{i}", transaction_key=tk)


def paid_then_reviewed(s, *, rmk=("M25",), crmk=(), crossover=None, code="Q4205", charge=1000, paid=784) -> str:
    """Medicare paid the line on day 30, reversed that payment on day 300 after a review of the records and answered it
    again CO-50, then recouped the money (PLB FB the same day, WO on day 320). Returns the day-300 remittance's key."""
    pcn = F.claim_id(1)
    share = charge - paid - 16
    remit(s, trace=F.check_no(1), paid_on=d(30), payer=MEDICARE, claims=[
        {"pcn": pcn, "cfi": "MB", "received": d(5), "crossover": crossover,
         "lines": [ln(code, charge, paid, [("PR", "2", share), ("CO", "253", 16)], allowed=charge, lcn="1")]}])
    tk = remit(s, trace=F.check_no(2), paid_on=d(300), payer=MEDICARE, plb=[("FB", pcn, -paid)], claims=[
        {"pcn": pcn, "status": "22", "cfi": "MB", "received": d(5),
         "lines": [ln(code, -charge, -paid, [("PR", "2", -share), ("CO", "253", -16)], allowed=-charge, lcn="1")]},
        {"pcn": pcn, "cfi": "MB", "received": d(275), "crossover": crossover,
         "lines": [ln(code, charge, 0, [("CO", "50", charge)], lcn="1", rmk=rmk)]}])
    remit(s, trace=F.check_no(3), paid_on=d(320), payer=MEDICARE, plb=[("WO", pcn, paid)], claims=[])
    return tk


# ============================================================================================================ K6
def test_k6_a_records_review_after_payment_expires_when_the_redetermination_window_closes(store):
    """The review's case (8 items, $29,699 of skin substitutes): Medicare paid, reversed the payment after reviewing the
    records and answered CO-50 with M25, then recouped. The redetermination window (120 days, its own limit 125) closed on
    day 425. A reopening fixes a clerical error only, so on day 430 nothing is left: expired, never 'open late'."""
    tk = paid_then_reviewed(store)
    medicare_item(store, tk, rarc="M25", pay=d(300), i=1)
    inside = state(store, d(410))
    assert (inside["work_state"], inside["rule"]) == ("work_now", "open"), inside["state_basis"]
    st = state(store, d(430))
    assert (st["work_state"], st["rule"]) == ("expired", "expired"), st["state_basis"]
    assert st["closed_on"] < d(430) and "reopening" not in st["state_basis"]
    assert not [w for w in states.windows(dict(store.conn.execute("SELECT * FROM findings").fetchone()))
                if w["process"] == "reopening"]


def test_k6_a_missing_records_m127_get_no_reopening_without_any_payment_before(store):
    """M127 (the records Medicare asked for never came): a redetermination with the records is the only route; once its
    window closed the item is expired, whatever a reopening's year would say."""
    tk = remit(store, trace=F.check_no(1), paid_on=d(30), payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": d(5), "lines": [ln("Q4205", 1000, 0, [("CO", "50", 1000)], lcn="1",
                                                                            rmk=("M127",))]}])
    medicare_item(store, tk, rarc="M127", pay=d(30))
    st = state(store, d(160))
    assert (st["work_state"], st["rule"]) == ("expired", "expired"), st["state_basis"]


def test_k6_a_a_post_payment_re_adjudication_gets_no_reopening_even_with_no_records_remark(store):
    """Medicare reversed its own payment and denied the line again (MA01 alone, no M25): its review of the paid claim is
    no clerical error either."""
    tk = paid_then_reviewed(store, rmk=("MA01",))
    medicare_item(store, tk, rarc="MA01", pay=d(300), i=1)
    st = state(store, d(430))
    assert (st["work_state"], st["rule"]) == ("expired", "expired"), st["state_basis"]


def test_k6_a_a_diagnosis_remark_keeps_the_reopening(store):
    """M76 (a missing or invalid diagnosis): a corrected diagnosis is a clerical fix, so the reopening's year stands
    (C24), and so it does for a CO-50 with no remark at all (the 29 Nov Medicare rule's own tests)."""
    for rmk in (("M76",), ()):
        tk = remit(store, trace=F.check_no(1), paid_on=d(30), payer=MEDICARE, claims=[
            {"pcn": F.claim_id(1), "cfi": "MB", "received": d(5),
             "lines": [ln("Q4205", 1000, 0, [("CO", "50", 1000)], lcn="1", rmk=rmk)]}])
        medicare_item(store, tk, rarc=",".join(rmk) or None, pay=d(30))
        st = state(store, d(160))
        assert (st["work_state"], st["rule"]) == ("work_now", "open_late"), (rmk, st["state_basis"])
        assert st["late_window"]["process"] == "reopening"
        store.conn.execute("DELETE FROM findings")
        for t in ("transactions", "claims", "lines", "adjustments", "remarks", "plb"):
            store.conn.execute(f"DELETE FROM {t}")
        store.conn.commit()


def test_k6_a_the_argument_offers_no_reopening_for_a_records_review(store):
    """The appeal's words follow the same rule: a records review is answered with the records, never with a reopening."""
    tk = paid_then_reviewed(store)
    medicare_item(store, tk, rarc="M25", pay=d(300), i=1)
    out = story.explain(store.conn, "F1", ledger=None, today=d(310))
    plain(out)
    assert out["next_step"]["route"] == "appeal"
    assert "reopening" not in repr(out["next_step"]).lower(), out["next_step"]


def supplement_followed(s, *, own_reason=("OA", "23")) -> str:
    """Medicare paid on day 16 and crossed the claim to the supplement (MA18), which paid the 20% as second payer; Medicare
    reversed its payment on day 258 after a records review (CO-50, M25) and crossed that over too; the supplement reversed
    its share on day 261 and answered with only `own_reason` for the whole charge. Returns Medicare's day-258 remittance."""
    pcn = F.claim_id(1)
    remit(s, trace=F.check_no(1), paid_on=d(16), payer=MEDICARE, claims=[
        {"pcn": pcn, "cfi": "MB", "received": d(2), "crossover": SUPPLEMENT,
         "lines": [ln("Q4259", 1000, 784, [("PR", "2", 200), ("CO", "253", 16)], allowed=1000, lcn="1", rmk=())]}])
    remit(s, trace=F.check_no(4), paid_on=d(21), payer=SUPPLEMENT, claims=[
        {"pcn": pcn, "status": "2", "cfi": "13", "received": d(17),
         "lines": [ln("Q4259", 1000, 200, [("OA", "23", 800)], allowed=200, lcn="1")]}])
    tk = remit(s, trace=F.check_no(2), paid_on=d(258), payer=MEDICARE, plb=[("FB", pcn, -784)], claims=[
        {"pcn": pcn, "status": "22", "cfi": "MB", "received": d(2),
         "lines": [ln("Q4259", -1000, -784, [("PR", "2", -200), ("CO", "253", -16)], allowed=-1000, lcn="1")]},
        {"pcn": pcn, "cfi": "MB", "received": d(229), "crossover": SUPPLEMENT,
         "lines": [ln("Q4259", 1000, 0, [("CO", "50", 1000)], lcn="1", rmk=("M25", "MA18"))]}])
    remit(s, trace=F.check_no(5), paid_on=d(261), payer=SUPPLEMENT, claims=[
        {"pcn": pcn, "status": "22", "cfi": "13", "received": d(17),
         "lines": [ln("Q4259", -1000, -200, [("OA", "23", -800)], allowed=-200, lcn="1")]},
        {"pcn": pcn, "status": "1", "cfi": "13", "received": d(259),
         "lines": [ln("Q4259", 1000, 0, [(own_reason[0], own_reason[1], 1000)], lcn="1")]}])
    return tk


def test_k6_b_a_supplement_that_only_followed_medicares_answer_leaves_nothing_once_medicares_window_closed(store):
    """The review's two supplement cases: the supplement reversed its 20% and answered OA-23 (the prior payer's
    adjudication) after Medicare's records review. While Medicare's redetermination is open the item is Medicare's own
    denial (the 29 Nov rule); after it closed (day 383) the supplement's answer has nothing of its own to dispute."""
    tk = supplement_followed(store)
    medicare_item(store, tk, rarc="M25", code="Q4259", pay=d(258), i=1)
    early = state(store, d(300))
    assert (early["work_state"], early["rule"]) == ("work_now", "medicare_open"), early["state_basis"]
    st = state(store, d(400))
    assert (st["work_state"], st["rule"]) == ("expired", "expired"), st["state_basis"]
    assert st["closed_on"] <= d(383) and "OA-23" in st["state_basis"]


def test_k6_b_a_supplement_answer_with_a_reason_of_its_own_is_still_worked_after_medicares_window(store):
    """Control: the supplement answered with its own reason (CO-197, no authorization): that answer is worked while its
    own window is open, as the 29 Nov rule says."""
    tk = supplement_followed(store, own_reason=("CO", "197"))
    medicare_item(store, tk, rarc="M25", code="Q4259", pay=d(258), i=1)
    st = state(store, d(400))
    assert (st["work_state"], st["rule"]) == ("work_now", "work_answered"), st["state_basis"]


# ============================================================================================================ K7
from tests.test_states import D, P, charge, denied, later, ledger, load, pay  # noqa: E402,F401  (ledger: the posting ledger)


# The tests that post EMA reports run a year earlier: the Production reader takes no posting dated after the real day
E0D = dt.date(2025, 1, 2)
E0 = E0D.isoformat()


def e(n: int) -> str:
    """The day n days after Jan 2, 2025 (a date of service whose EMA postings are all in the past)."""
    return (E0D + dt.timedelta(days=n)).isoformat()


def send_837(s, *, day: str, payer: str, payer_id: str, sub: int = 1, freq: str = "1", code: str = "99213", svc: str = S,
             units: float | None = None) -> None:
    """One 837 claim the practice sent (claims_837 and its line), as x12_837 keeps it."""
    from remitwatch import x12_837
    x12_837.ensure_schema(s.conn)
    cid = F.claim_id(1, sub=sub)
    key = f"K837-{day}-{payer_id}-{freq}-{sub}"
    s.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, payer_name, payer_id) "
                   "VALUES (?,?,?,?,?,?)", (key, cid, day, freq, payer, payer_id))
    s.conn.execute("INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, service_date, "
                   "units) VALUES (?,?,?,?,?,?,?)", (key + "-1", key, cid, 1, code, svc, units))
    s.conn.commit()


def ar_line(s, ledger, tmp_path, *, note=None, follow=None, aging=D(2026, 4, 28), status="Denied", cpt="99213", amount=150,
            action=None, rows=()):
    """The first A/R (and a Production report of the same day): the item's line with its billing note, its follow-up date
    and EMA's claim action. The A/R reader reads what the note says (its kinds, date and stated wait)."""
    ar = [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), svc=SVC, cpt=cpt, current=amount, denial=amount, status=status,
                   note=note, follow=follow, aging=aging, action=action)]
    load(s, ledger, tmp_path, [charge(F.link_no(1), cpt=cpt, amount=amount, status=status, action=action), *rows,
                               later(posted=aging)], ar_rows=ar)


def test_k7_a_a_call_note_of_unknown_date_waits_from_the_report_that_first_showed_it(store, ledger, tmp_path):
    """6b24c57a: an A/R note says a person called and to allow 5 days. Its own date is unknown (it was on the first A/R)
    and the payer had been quiet for a month before that report. That is a person's work on file: the item waits from the
    report that first showed it, for the 5 days the note gives, never 'check where it stands' at once."""
    tk = denied(store, reason=("CO", "B15"))
    item(store, signal="PROCEDURE_BUNDLED", category="bundling", carc="B15", line_key=line_key(store, tk), claim_key=f"{tk}-0",
         transaction_key=tk)
    ar_line(store, ledger, tmp_path, note="spoke with rep, sent for reprocessing, allow 5 days")
    st = state(store, "2026-04-30")
    assert (st["work_state"], st["rule"], st["follow_up_on"]) == ("waiting", "work_waiting", "2026-05-03"), st["state_basis"]
    # (nothing came by that day is a fact only on reports that run to it: remitwatch.silence, 29 Dec 2026)
    assert state(store, "2026-05-05")["rule"] == "cant_check_files_end"
    ar_line(store, ledger, tmp_path, note="spoke with rep, sent for reprocessing, allow 5 days", aging=D(2026, 5, 4))
    due = state(store, "2026-05-05")
    assert (due["work_state"], due["rule"]) == ("work_now", "follow_up_due"), due["state_basis"]


def test_k7_b_an_appeal_emas_claim_action_still_shows_in_process_waits_whatever_an_earlier_repeat_says(store, ledger, tmp_path):
    """bac3f222 (the cluster's test c): EMA's claim action says 'Appeal In Process' on the newest report. The payer had
    answered the same claim again with the same reason before that report, but that is no answer to the appeal: the
    person's own record says it is in process, so the item waits for the payer's answer to it."""
    remit(store, trace=F.check_no(1), paid_on="2026-03-28", claims=[{"pcn": F.claim_id(1), "pccn": "PCN-A", "received": "2026-03-05",
                                                                    "lines": [ln("17311", 600, 0, [("CO", "97", 600)], lcn="1")]}])
    tk = remit(store, trace=F.check_no(2), paid_on="2026-04-20", claims=[{"pcn": F.claim_id(1), "pccn": "PCN-A", "received": "2026-03-05",
                                                                         "lines": [ln("17311", 600, 0, [("CO", "97", 600)])]}])
    item(store, signal="PROCEDURE_BUNDLED", category="bundling", carc="97", procedure_code="17311", billed_code="17311",
         payment_date="2026-04-20", line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="17311", amount=600, action="Appeal In Process", status="Denied"),
                                   pay(F.link_no(1), F.check_no(1), 0, cpt="17311"), later()])
    st = state(store, "2026-05-03")
    assert (st["work_state"], st["rule"]) == ("waiting", "work_waiting"), st["state_basis"]
    assert st["follow_up_on"] > "2026-05-03" and not (st.get("answered") or {}).get("inferred")


def test_k7_c_a_follow_up_date_a_person_set_after_the_payers_answer_holds_the_item(store, ledger, tmp_path):
    """c1b43bf3 (the cluster's test b): the corrected claim was answered CO-18 on May 8; months later the A/R shows a note
    and a follow-up date 60 days ahead, set after that answer. The person is working the answer: the item waits until that
    day, then comes back."""
    tk = denied(store, reason=("CO", "236"), paid_on="2026-03-18")
    item(store, signal="PROCEDURE_BUNDLED", category="bundling", carc="236", payment_date="2026-03-18", line_key=line_key(store, tk),
         claim_key=f"{tk}-0", transaction_key=tk)
    send_837(store, day="2026-04-25", payer="BLUE CROSS TEST", payer_id="BCBS1", freq="7")
    remit(store, trace=F.check_no(3), paid_on="2026-05-08", claims=[{"pcn": F.claim_id(1), "freq": "7", "received": "2026-04-25",
                                                                    "lines": [ln("99213", 150, 0, [("CO", "18", 150)], lcn="1")]}])
    ar_line(store, ledger, tmp_path, note="called, rep says resubmit, follow up", follow=D(2027, 1, 19), aging=D(2026, 11, 20))
    st = state(store, "2026-11-24")
    assert (st["work_state"], st["follow_up_on"]) == ("waiting", "2027-01-19"), (st["rule"], st["state_basis"])
    back = state(store, "2027-01-20")
    assert back["work_state"] == "work_now", back["state_basis"]


def test_k7_d_a_bill_sent_to_the_payer_that_pays_first_after_a_cob_denial_waits_on_that_payer(store):
    """05a57172, 9368963a: the plan denied OA-A1 with N479 (another payer's EOB is missing) on day 29, and again on day
    141 after a resend. On day 140 the practice billed Medicare as the payer that pays first. That bill is the work: the
    item waits on Medicare's answer (the plan's day-141 repeat answered the resend, not Medicare's bill)."""
    plan = "UMWA HEALTH AND RETIREMENT FUNDS"
    remit(store, trace=F.check_no(1), paid_on=d(29), payer=plan, claims=[{"pcn": F.claim_id(1), "received": d(22), "cfi": "15",
                                                                         "lines": [ln("15260", 900, 0, [("OA", "A1", 900)], rmk=("N479",))]}])
    send_837(store, day=d(131), payer=plan, payer_id="UMWA1", code="15260")
    send_837(store, day=d(140), payer=MEDICARE, payer_id="MCR15", sub=2, code="15260")
    tk = remit(store, trace=F.check_no(2), paid_on=d(141), payer=plan, claims=[{"pcn": F.claim_id(1), "received": d(134), "cfi": "15",
                                                                               "lines": [ln("15260", 900, 0, [("OA", "A1", 900)], rmk=("N479",))]}])
    item(store, signal="DENIED_MISSING_PRIMARY", carc="A1", rarc="N479", procedure_code="15260", billed_code="15260", charge_cents=90000,
         payer_name=plan, payer_group="UMWA Health & Retirement Funds", payer_kind="commercial", payment_date=d(141),
         appeal_deadline=d(321), line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    st = state(store, d(145))
    assert (st["work_state"], st["rule"]) == ("waiting", "work_waiting"), st["state_basis"]
    assert "Medicare" in st["state_basis"] and st["follow_up_on"] > d(145)


def test_k7_d_a_rebills_answer_under_another_group_and_claim_id_is_reae(store, ledger, tmp_path):
    """2271b385, 796df002 (the cluster's test a): Medicare answered OA-109 (another payer's: the patient is in a Medicare
    Advantage plan). 155 days later the practice billed Anthem's Medicare Advantage plan (837, claim id C024); Anthem
    answered that claim under its own group with PR-26 (coverage not in effect: the patient's), and EMA wrote the whole
    share off on the patient's side and closed the line. Nothing waits on any payer: never 'no answer, follow up'."""
    tk = remit(store, trace=F.check_no(1), paid_on=e(8), payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": e(1), "lines": [ln("17311", 615.62, 0, [("OA", "109", 615.62)], lcn="1", svc=E0)]}])
    store.conn.execute("INSERT INTO remarks (transaction_key, claim_key, line_key, level, qualifier, code) VALUES (?,?,NULL,'claim','MOA','MA01')",
                       (tk, f"{tk}-0"))
    item(store, signal="DENIED_NONCOVERED", carc="109", procedure_code="17311", billed_code="17311", charge_cents=61562,
         expected_cents=61562, shortfall_cents=61562, payer_name=MEDICARE, payer_group=MCARE, payer_kind="medicare", payment_date=e(8), service_date=E0,
         appeal_deadline=e(128), deadline_basis=MBASIS, line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    send_837(store, day=e(163), payer="ANTHEM MEDICARE ADVANTAGE", payer_id="ANTMA", sub=24, code="17311", svc=E0)
    remit(store, trace=F.check_no(2), paid_on=e(178), payer="BLUE CROSS TEST", claims=[
        {"pcn": F.claim_id(1, sub=24), "status": "4", "cfi": "12", "received": e(163),
         "lines": [ln("17311", 615.62, 0, [("PR", "26", 615.62)], svc=E0)]}])
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="17311", amount=615.62, status="Resolved/Paid", svc=E0D),
                                   pay(F.link_no(1), F.check_no(2), 0, cpt="17311", svc=E0D, posted=dt.date.fromisoformat(e(183))),
                                   F.production_row(link=F.link_no(1), cpt="17311", svc=E0D, pat_adj=615.62, posted=dt.date.fromisoformat(e(183)),
                                                    payer=P["bcbs"], status="Resolved/Paid"),
                                   later(posted=dt.date.fromisoformat(e(305)))])
    st = state(store, e(309))
    assert st["work_state"] != "work_now" and st["rule"] != "follow_up_due", (st["rule"], st["state_basis"])
    assert "PR-26" in st["state_basis"], st["state_basis"]


def test_k7_e_a_corrected_claim_that_recoded_the_service_and_was_paid_settles_it(store):
    """9ff9def5: 14301 was denied CO-97 N525; a resend with 79 was paid, then the payer reversed that payment when the
    practice's corrected claim recoded the repair as 14021-79, which it paid. No 14301 money is left to ask for: done,
    the corrected claim's payment as the proof (and never 'work its answer' on a reversal years after every window)."""
    tk = remit(store, trace=F.check_no(1), paid_on=d(43), claims=[{"pcn": F.claim_id(1), "received": d(28), "cfi": "16",
                                                                  "lines": [ln("14301", 807.07, 0, [("CO", "97", 807.07)], lcn="1", rmk=("N525",))]}])
    item(store, signal="PROCEDURE_BUNDLED", category="bundling", carc="97", rarc="N525", procedure_code="14301", billed_code="14301",
         charge_cents=80707, payment_date=d(43), appeal_deadline=d(409), line_key=line_key(store, tk), claim_key=f"{tk}-0",
         transaction_key=tk)
    send_837(store, day=d(194), payer="BLUE CROSS TEST", payer_id="BCBS1", code="14301")
    remit(store, trace=F.check_no(2), paid_on=d(218), claims=[{"pcn": F.claim_id(1), "received": d(194), "cfi": "16",
                                                              "lines": [ln("14301", 807.07, 590.72, [("CO", "45", 53.61), ("PR", "2", 150.69),
                                                                                                    ("CO", "253", 12.05)], mods="79")]}])
    remit(store, trace=F.check_no(3), paid_on=d(645), plb=[("WO", F.claim_id(1), -111.04)], claims=[
        {"pcn": F.claim_id(1), "status": "22", "received": d(194), "cfi": "16",
         "lines": [ln("14301", -807.07, -590.72, [("CO", "45", -53.61), ("PR", "2", -150.69), ("CO", "253", -12.05)], mods="79")]},
        {"pcn": F.claim_id(1), "freq": "7", "received": d(630), "cfi": "16",
         "lines": [ln("14021", 807.07, 479.68, [("CO", "45", 205.00), ("PR", "2", 122.39)], mods="79"),
                   ln("99213", 150, 57.05, [("CO", "45", 78.00), ("PR", "2", 14.95)])]}])
    st = state(store, d(1098))
    assert st["work_state"] == "done", (st["rule"], st["state_basis"])
    assert "14021" in st["state_basis"] and st["evidence"]


def test_k7_f_a_units_denial_is_settled_by_the_paid_corrected_claim_with_fewer_units(store):
    """842dcb29: 95044 billed for 90 units was denied CO-222 N640 (more units than allowed); the practice's corrected
    claim billed 79 and the payer reversed the denial and paid the 79. The practice billed what is payable and was paid:
    done, never 'find which payer paid'."""
    tk = remit(store, trace=F.check_no(1), paid_on=d(18), claims=[{"pcn": F.claim_id(1), "received": d(8),
                                                                  "lines": [ln("95044", 672.30, 0, [("CO", "222", 672.30)], lcn="1", rmk=("N640",),
                                                                               units=90)]}])
    item(store, signal="DENIED_FREQUENCY", carc="222", rarc="N640", procedure_code="95044", billed_code="95044", charge_cents=67230,
         expected_cents=27708, shortfall_cents=27708, payment_date=d(18), appeal_deadline=d(748), line_key=line_key(store, tk),
         claim_key=f"{tk}-0", transaction_key=tk)
    send_837(store, day=d(24), payer="BLUE CROSS TEST", payer_id="BCBS1", freq="7", code="95044", units=79)
    remit(store, trace=F.check_no(2), paid_on=d(60), claims=[
        {"pcn": F.claim_id(1), "status": "22", "received": d(8),
         "lines": [ln("95044", -672.30, 0, [("CO", "222", -672.30)], lcn="1", units=90)]},
        {"pcn": F.claim_id(1), "received": d(8),
         "lines": [ln("95044", 590.13, 335.75, [("CO", "45", 254.38)], lcn="1", units=79, allowed=335.75)]}])
    st = state(store, d(340))
    assert st["work_state"] == "done", (st["rule"], st["state_basis"])
    assert "79" in st["state_basis"]


def fees(s, *, payer: str, months: list[tuple[str, int]], payments: list[str]):
    """A payer's EFT vendor fees (PLB CS 'ZELIS TRANSACTION FEE') on payments of the given days, and payments with no fee."""
    for day_, cents in months:
        remit(s, trace=f"T{day_}", paid_on=day_, payer=payer, plb=[("CS", "ZELIS TRANSACTION FEE", cents / 100)], claims=[])
    for day_ in payments:
        remit(s, trace=f"P{day_}", paid_on=day_, payer=payer, claims=[])


def test_k7_g_a_fee_item_is_done_once_the_payers_payments_carry_no_fee(store):
    """79e27a38's rule: a payer's vendor fees of June are done when its payments of the 60 days before the run carried no
    fee (the opt-out to standard EFT took hold); a payer still taking fees keeps its item."""
    fees(store, payer="BLUE CROSS TEST", months=[("2026-06-10", 4500), ("2026-06-20", 3000)], payments=["2026-10-05", "2026-11-02"])
    item(store, signal="FEE_SKIM", category="fees", carc=None, line_key=None, claim_key=None, transaction_key=None,
         patient_control_number=None, procedure_code=None, billed_code=None, payment_date="2026-06-10", appeal_deadline="2027-06-10",
         shortfall_cents=7500, expected_cents=None, service_date=None)
    st = state(store, "2026-11-24")
    assert st["work_state"] == "done", (st["rule"], st["state_basis"])
    fees(store, payer="BLUE CROSS TEST", months=[("2026-11-10", 120)], payments=[])
    again = state(store, "2026-11-24")
    assert (again["work_state"], again["rule"]) == ("work_now", "fees"), again["state_basis"]


def test_k7_h_records_sent_on_a_facility_claim_no_source_carries_is_cant_check_not_work_now(store, ledger, tmp_path):
    """bee93582: the surgery center's facility line was denied in EMA; the A/R note dates the records sent on May 10.
    The facility's remittances go to another payee and EMA posted nothing since, so no source can show the payer's answer
    to the records: past the follow-up it is can't check (with its dollars), never Work now."""
    item(store, signal="EMA_DENIED", category="denial", carc=None, line_key=None, claim_key=None, transaction_key=None,
         payment_date="2026-03-15", appeal_deadline="2026-09-11", procedure_code="14021", billed_code="14021", charge_cents=94999,
         shortfall_cents=78663, evidence={"ema_link": F.link_no(1)})
    ar_line(store, ledger, tmp_path, note="05/10 medical records sent to payer", aging=D(2026, 11, 20), cpt="14021", amount=949.99)
    store.conn.execute("UPDATE ema_lines SET facility=1")
    store.conn.commit()
    st = state(store, "2026-11-24")
    assert st["work_state"] == "cant_check", (st["rule"], st["state_basis"])
    assert "records" in st["state_basis"]


# ============================================================================================================ K11
def test_k11_a_whole_claim_the_payer_put_on_the_patient_goes_to_the_patients_side(store, ledger, tmp_path):
    """3af85bb1 (the cluster's test): Anthem paid, then reversed the claim and answered PR-200 (a lapse in coverage) on
    every line; EMA shows the patient paying part. The claim is the patient's (the owner's decision 2): bill the patient
    what is left, never a payer denial ranked for an appeal."""
    pcn = F.claim_id(1)
    remit(store, trace=F.check_no(1), paid_on=e(21), claims=[{"pcn": pcn, "received": e(8), "lines": [
        ln("17311", 1059.19, 330, [("CO", "45", 729.19)], lcn="1", svc=E0), ln("99214", 205.80, 35.16, [("PR", "3", 40), ("CO", "45", 130.64)], lcn="2", svc=E0)]}])
    tk = remit(store, trace=F.check_no(2), paid_on=e(90), plb=[("FB", pcn, -365.16)], claims=[
        {"pcn": pcn, "status": "22", "received": e(8), "lines": [
            ln("17311", -1059.19, -330, [("CO", "45", -729.19)], lcn="1", svc=E0), ln("99214", -205.80, -35.16, [("PR", "3", -40), ("CO", "45", -130.64)], lcn="2", svc=E0)]},
        {"pcn": pcn, "status": "4", "received": e(8), "lines": [
            ln("17311", 1059.19, 0, [("PR", "200", 1059.19)], lcn="1", svc=E0), ln("99214", 205.80, 0, [("PR", "200", 205.80)], lcn="2", svc=E0)]}])
    item(store, signal="CLAIM_DENIED_UNPAID", carc="200", procedure_code=None, billed_code=None, charge_cents=126499,
         expected_cents=36516, shortfall_cents=36516, payment_date=e(90), appeal_deadline=e(820), line_key=None, claim_key=f"{tk}-1",
         transaction_key=tk, service_date=E0, evidence={"codes": ["17311", "99214"], "unpaid": [["17311", E0], ["99214", E0]], "carc_group": "PR"})
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="17311", amount=1059.19, svc=E0D), charge(F.link_no(1), cpt="99214", amount=205.80, svc=E0D),
                                   F.production_row(payer="Patient", link=None, cpt="99214", svc=E0D, pat_paid=205.80, posted=dt.date.fromisoformat(e(120))),
                                   later(posted=dt.date.fromisoformat(e(400)))])
    st = state(store, e(404))
    assert st["rule"] in states.PATIENT_SIDE_RULES, (st["rule"], st["state_basis"])
    assert "patient" in st["state_basis"].lower() and "PR-200" in st["state_basis"]
    assert states.patient_denial(dict(store.conn.execute("SELECT * FROM findings").fetchone()))


def test_k11_b_a_processing_that_applied_the_allowed_amount_to_the_deductible_settles_the_claim(store):
    """c648848a: the payer processed the claim (status 1): every line allowed and all of it the patient's deductible (PR-1),
    paying nothing. Its later answers to copies of the claim (CO-129, OA-18, a PR-1 status 4) do not reopen it: done,
    with that processing as the proof."""
    remit(store, trace=F.check_no(1), paid_on=d(75), claims=[{"pcn": F.claim_id(1, sub=24), "received": d(33), "lines": [
        ln("11102", 159.16, 0, [("PR", "1", 62.19), ("CO", "45", 96.97)], allowed=62.19),
        ln("99214", 210.74, 0, [("PR", "1", 63.89), ("CO", "45", 146.85)], allowed=63.89)]}])
    tk = remit(store, trace=F.check_no(2), paid_on=d(103), claims=[{"pcn": F.claim_id(1), "status": "4", "received": d(49), "lines": [
        ln("11102", 159.16, 0, [("PR", "1", 159.16)]), ln("99214", 210.74, 0, [("PR", "1", 210.74)])]}])
    item(store, signal="CLAIM_DENIED_UNPAID", carc=None, procedure_code=None, billed_code=None, charge_cents=36990,
         expected_cents=12608, shortfall_cents=12608, payment_date=d(103), appeal_deadline=d(833), line_key=None, claim_key=f"{tk}-0",
         transaction_key=tk, evidence={"codes": ["11102", "99214"], "unpaid": [["11102", S], ["99214", S]]})
    st = state(store, d(753))
    assert st["work_state"] == "done", (st["rule"], st["state_basis"])
    assert "deductible" in st["state_basis"] and st["evidence"]


def test_k11_b_the_right_payers_processing_to_the_patients_share_settles_a_wrong_payers_coverage_denial(store):
    """55a9aee2: the plan that covered the day processed 17311 (status 1): allowed $374.73, all of it the patient's copay
    (PR-3). The claim later went to Medicare and to Anthem, which each said the patient was not their member (PR-26,
    PR-200). Medicare's denial is not money owed: done, the covering plan's processing as the proof."""
    remit(store, trace=F.check_no(1), paid_on=d(51), payer="TESTCARE HEALTH", claims=[{"pcn": F.claim_id(1), "received": d(31), "cfi": "ZZ",
                                                                                     "lines": [ln("17311", 1110.24, 0, [("PR", "3", 374.73), ("CO", "45", 735.51)],
                                                                                                  allowed=374.73)]}])
    tk = remit(store, trace=F.check_no(2), paid_on=d(211), payer="IN MEDICARE TEST", claims=[
        {"pcn": F.claim_id(1, sub=24), "received": d(207), "cfi": "MB", "lines": [ln("17311", 1110.24, 0, [("PR", "26", 1110.24)], lcn="1",
                                                                                     rmk=("N30",))]}])
    item(store, signal="DENIED_COVERAGE_DATES", carc="26", carc_group="PR", rarc="N30", procedure_code="17311", billed_code="17311",
         charge_cents=111024, payer_name="IN MEDICARE TEST", payer_group="Medicare IN (WPS J8)", payer_kind="medicare", payment_date=d(211),
         appeal_deadline=d(336), deadline_basis=MBASIS, line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk,
         patient_control_number=F.claim_id(1, sub=24), evidence={"carc_group": "PR"})
    remit(store, trace=F.check_no(3), paid_on=d(227), claims=[{"pcn": F.claim_id(1, sub=31), "status": "2", "received": d(214), "cfi": "15",
                                                              "lines": [ln("17311", 1110.24, 0, [("PR", "200", 1110.24)])]}])
    st = state(store, d(883))
    assert st["work_state"] == "done", (st["rule"], st["state_basis"])
    assert "PR-3" in st["state_basis"] or "copay" in st["state_basis"]


def test_k11_c_a_paper_answer_emas_posting_shows_answers_a_claim_no_835_carries(store, ledger, tmp_path):
    """2b7a3afa, 5dd57a05: the plan sends no 835s. EMA posted its answer on day 28: an allowed amount per line, the rest
    taken off as contractual (CO-45), nothing paid by the plan; the patient has paid part. That is the payer's answer on
    paper: no 'no answer, call the payer'; the rest is the patient's."""
    item(store, signal="NO_ANSWER", category="denial", carc=None, line_key=None, claim_key=None, transaction_key=None,
         payment_date=None, service_date=E0, procedure_code="13121", billed_code="13121", charge_cents=77563, shortfall_cents=50892,
         evidence={"sent": e(3), "answer_due": e(33), "lines": [["13121", E0], ["11402", E0]], "ema_link": F.link_no(1)})
    posted = dt.date.fromisoformat(e(28))
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="13121", amount=456.55 + 226.60, status="Resolved/Paid", svc=E0D),
                                   charge(F.link_no(1), cpt="11402", amount=186.33 + 92.48, status="Resolved/Paid", svc=E0D),
                                   F.production_row(link=F.link_no(1), cpt="13121", svc=E0D, contractual=226.60, allowed=456.55, check="EOB1",
                                                    posted=posted, status="Resolved/Paid"),
                                   F.production_row(link=F.link_no(1), cpt="11402", svc=E0D, contractual=92.48, allowed=186.33, check="EOB1",
                                                    posted=posted, status="Resolved/Paid"),
                                   F.production_row(payer="Patient", link=None, cpt="13121", svc=E0D, pat_paid=215, posted=dt.date.fromisoformat(e(40))),
                                   later(posted=dt.date.fromisoformat(e(500)))])
    st = state(store, e(504))
    assert st["work_state"] != "work_now", (st["rule"], st["state_basis"])
    assert "paper" in st["state_basis"] or "posted" in st["state_basis"]
