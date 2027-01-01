"""
The words of the refusals that are not about a surgery (the hand read of the whole list, 24 Dec 2026).

The read of every claim on the billers' list found steps whose words were wrong or missing for the answer the payer gave: a
visit the payer had lowered explained by the surgery center's rate, a refusal over the number of biopsies answered as if one
lesion were in doubt, an injection asked for an authorization no authorization lists, a reason EMA wrote with every reduction
beside it told as "read the reason". Each is an invented item of its kind here, told on the server's store and on the
dashboard's copy. Invented data only.
"""
from __future__ import annotations

import datetime as dt
import json
from types import SimpleNamespace

import pytest

from remitwatch import answer_steps, codes, ema_only, story
from tests import ema_fixtures as F
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import charge, event, item, line_key, ln, load, remit
from tests.test_step_by_answer import ANT, HOSTS, HUM, INDIANA, MED, SERVICE, dd, refused, told, words
from tests.test_step_of_every_refusal import other_day, posted, step, whole
from tests.test_story import _env, ledger  # noqa: F401  (fixtures, as the suite imports them)

UHC = dict(payer_name="UNITED TEST", payer_group="UnitedHealthcare", payer_kind="commercial")
AETNA = dict(payer_name="AETNA TEST", payer_group="Aetna", payer_kind="commercial")
ANT_MA = dict(payer_name="BLUE CROSS MEDICARE TEST", payer_group="Anthem / BCBS Medicare Advantage", payer_kind="medicare_advantage")


# --------------------------------------------------------------------------- a visit whose level the payer lowered itself
def lowered(store, *, signal: str, code: str, billed: str | None, original: str | None, carc: str, paid: int, payer=ANT, place="facility",
            beside=(), **kw) -> None:
    """A visit the payer paid at a lower level (or refused for its level), on a day whose place of service is a facility. `beside`: the
    claim's other codes, each paid."""
    tk = remit(store, trace=F.check_no(1), paid_on=dd(20), payer=payer["payer_name"], claims=[
        {"pcn": F.claim_id(1), "status": "1", "cfi": "12", "received": dd(8), "pccn": "PCN-0",
         "lines": [ln(code, 210, paid, [("CO", carc, 210 - paid)], svc=dd(0), lcn="1", ocode=original, allowed=paid or None)]
         + [ln(c, 100, 60, [("CO", "45", 40)], svc=dd(0), lcn=str(2 + k), allowed=60) for k, c in enumerate(beside)]}])
    item(store, signal=signal, category="downcoding", carc=carc, carc_group="CO", actionable="appeal", title="Paid at a lower level", procedure_code=code,
         billed_code=billed, original_procedure_code=original, charge_cents=21000, paid_cents=paid * 100, allowed_cents=paid * 100, expected_cents=13000,
         shortfall_cents=13000 - paid * 100, payment_date=dd(20), service_date=dd(0), appeal_deadline=dd(200), deadline_basis="the plan's window to dispute",
         line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk, pos_class=place, **payer, **kw)


LOWERED = {
    "another code paid": dict(signal="DOWNCODE_SVC06", code="99213", billed="99214", original="99214", carc="186", paid=90),
    "refused for its level": dict(signal="DOWNCODE_LEVEL_DENIED", code="99214", billed="99214", original=None, carc="150", paid=0),
    "only the claim file names the code billed": dict(signal="DOWNCODE_VS_BILLED", code="99213", billed="99214", original=None, carc="45", paid=90),
}


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("name", sorted(LOWERED))
def test_a_visit_the_payer_lowered_is_argued_by_its_note_on_a_surgery_center_day_too(store, ledger, tmp_path, name, host):
    lowered(store, **LOWERED[name])
    out = told(store, ledger, tmp_path, host, dd(60))
    action, all_ = out["next_step"]["action"], words(out)
    assert "The note supports 99214 as billed" in action, action
    # nobody has read the note yet: a coder does first, and a note that does not hold the level ends it
    assert action.startswith("Have a coder check the visit note. ") and "It does not: let it go with that reason." in action, action
    for never in ("facility rate", "surgery-center day", "supports 99213"):
        assert never not in all_, all_


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("beside, said", [(("17000", "17110"), "17000 and 17110"), (("88305",), None), ((), None)], ids=["procedures", "a slide", "alone"])
def test_a_refused_level_counts_only_the_visits_own_work_beside_a_procedure(store, ledger, tmp_path, beside, said, host):
    """The step asked only whether the note supports the level (the third comparison with the hand read, 25 Dec 2026): the usual work around a
    procedure of the day belongs to the procedure."""
    lowered(store, **LOWERED["refused for its level"], beside=beside)
    all_ = words(told(store, ledger, tmp_path, host, dd(60)))
    if said:
        assert f"The claim also has {said} for that day: count only the visit's own work toward 99214" in all_, all_
    else:
        assert "count only the visit's own work" not in all_, all_


@pytest.mark.parametrize("host", HOSTS)
def test_a_visit_paid_short_on_a_surgery_center_day_still_says_so(store, ledger, tmp_path, host):
    """The other side of it: the same visit paid under its own code for less is what the facility's rate explains."""
    lowered(store, **dict(LOWERED["only the claim file names the code billed"], signal="UNDERPAID_VS_OWN_RATE", code="99214"))
    store.conn.execute("UPDATE findings SET category = 'underpayment' WHERE finding_id = 'F1'")
    store.conn.commit()
    assert "pays its lower facility rate" in words(told(store, ledger, tmp_path, host, dd(60)))


# --------------------------------------------------------------------------------------- too many units of one code (151)
@pytest.mark.parametrize("host", HOSTS)
def test_too_many_biopsies_are_counted_by_the_note_and_the_pathology_reports(store, ledger, tmp_path, host):
    refused(store, "11103", "151", payer=MED, signal="DENIED_FREQUENCY", actionable="appeal", units=7, beside=(
        ln("11102", 150, 90, [("CO", "45", 60)], svc=dd(0), lcn="2", allowed=90),))
    action, all_ = step(store, ledger, tmp_path, host)
    assert "with the note and the pathology report, which have to count each of the 7 biopsies billed as 11103" in action, action
    assert "the day's first biopsy is 11102" in all_ and "every other one is a unit of 11103" in all_, all_
    for never in ("one lesion", "second service", "each line of 11103"):
        assert never not in all_, all_


@pytest.mark.parametrize("host", HOSTS)
def test_too_many_mohs_stages_are_counted_on_the_maps_tumor_by_tumor(store, ledger, tmp_path, host):
    refused(store, "17314", "151", "MA01", payer=INDIANA, signal="DENIED_FREQUENCY", actionable="appeal", units=5, beside=(
        ln("17313", 900, 500, [("CO", "45", 400)], svc=dd(0), lcn="2", allowed=500, mods="51"),
        ln("17313", 900, 500, [("CO", "45", 400)], svc=dd(0), lcn="3", allowed=500, mods="76")))
    action, all_ = step(store, ledger, tmp_path, host)
    assert "with the Mohs operative note and the maps, which have to show each of the 5 extra stages, tumor by tumor" in action, action
    assert "2 tumors (2 lines of 17313)" in all_ and "they have to come to 5" in all_, all_
    for never in ("one lesion", "second service", "treatment record"):
        assert never not in all_, all_


@pytest.mark.parametrize("host", HOSTS)
def test_one_unit_said_to_be_too_many_keeps_its_own_words(store, ledger, tmp_path, host):
    refused(store, "17000", "151", payer=MED, signal="DENIED_FREQUENCY", actionable="appeal")
    action, all_ = step(store, ledger, tmp_path, host)
    assert "to count each" not in action and "one lesion, or no need for the second service" in all_, all_


# ------------------------------------------------------------------------------------ the giving of a drug, not authorized
@pytest.mark.parametrize("host", HOSTS)
def test_an_injection_refused_as_not_authorized_asks_for_the_drugs_number(store, ledger, tmp_path, host):
    refused(store, "96372", "197", signal="DENIED_AUTH", actionable="appeal", beside=(
        ln("99214", 210, 0, [("CO", "197", 210)], svc=dd(0), lcn="2", mods="25"), ln("J0585", 1300, 0, [("CO", "197", 1300)], svc=dd(0), lcn="3")))
    action, all_ = step(store, ledger, tmp_path, host)
    assert action.startswith("Find Humana's authorization for J0585, the drug injected on Mar 2, 2026"), action
    assert "96372 is only the injection" in action and "check that it lists 96372" not in all_, all_
    assert "whether the drug needs one at all" in all_, all_


@pytest.mark.parametrize("payer,due", [(ANT, 90), (HUM, 200)], ids=["the corrected claim ends first", "the dispute ends first"])
@pytest.mark.parametrize("host", HOSTS)
def test_the_drugs_number_is_due_by_the_day_that_ends_first(store, ledger, tmp_path, host, payer, due):
    """The page asks for a corrected claim with the drug's number. Anthem takes one for 90 days after the service and a dispute for longer;
    Humana takes one for a year, and the right to dispute ends before that."""
    refused(store, "96372", "197", signal="DENIED_AUTH", actionable="appeal", payer=payer, beside=(
        ln("J0585", 1300, 0, [("CO", "197", 1300)], svc=dd(0), lcn="3"),))
    out = told(store, ledger, tmp_path, host, dd(60))
    assert "send a corrected claim with its number" in out["next_step"]["action"]
    assert out["next_step"]["deadline"] == dd(due), (out["next_step"]["deadline"], dd(due))


# ------------------------------------------------------------------------- a reason EMA wrote with every reduction beside it
JOINED = {"CO-97 | CO-253 | CO-45": ("CO", "97"), "CO-16 | CO-45 | PR-3 | CO-253 | CO-45 | CO-253": ("CO", "16"), "PR-3 | OA-23 | CO-45": None,
          "CO-97 | CO-16": None, "CO-97": None, "": None, None: None, "97": None}


@pytest.mark.parametrize("text", JOINED, ids=str)
def test_the_one_refusal_among_the_reasons_ema_wrote_together(text):
    assert ema_only.the_refusal_in(text) == JOINED[text]


@pytest.mark.parametrize("host", HOSTS)
def test_a_reason_ema_wrote_with_the_reductions_beside_it_gets_that_reasons_step(store, ledger, tmp_path, host):
    posted(store, ["99214"], None, mods="25")
    kept = {"lines": [["99214", dd(0), 21000, "A/R Denied", dd(30)]], "ema_codes": {"carc": "CO-97 | CO-253 | CO-45", "grp": "", "rarc": []},
            "around": {"day": [["17110", 10, 1, None, dd(0)]], "mods": ["25"]}}            # (as a run keeps the day's procedures)
    store.conn.execute("UPDATE findings SET evidence = ? WHERE finding_id = 'F1'", (json.dumps(kept),))
    store.conn.commit()
    out = told(store, ledger, tmp_path, host, dd(60))
    action, all_ = out["next_step"]["action"], words(out)
    assert not action.startswith("Read the reason") and " | " not in all_, action
    assert action.startswith("If the visit note of ") and "shows a problem of its own, beside 17110 (on this bill), dispute the denial with it" in action, action
    assert "99214 went out with 25, so the note is what answers it" in action, action
    assert "counts the visit in another service's payment (CO-97)" in action, action


# ---------------------------------------------------------------- the guidance of a radiation treatment, counted in the day's
@pytest.mark.parametrize("host", HOSTS)
def test_radiation_guidance_counted_in_the_days_treatment_is_never_another_lesion(store, ledger, tmp_path, host):
    posted(store, ["G6001"], "97")
    action, all_ = step(store, ledger, tmp_path, host)
    assert "with the treatment record, which has to show G6001 as a service of its own" in action, action
    assert "Look in EMA for other days of the same course on which Humana paid G6001" in all_, all_
    for never in ("lesion", "specimen", "XS"):
        assert never not in all_, all_


def test_another_procedure_ema_alone_shows_bundled_keeps_the_lesion_words(store, ledger, tmp_path):
    posted(store, ["11102"], "97")
    assert "another lesion, site or specimen" in step(store, ledger, tmp_path)[0]


# ------------------------------------------- the patient's other days at a payer whose remittances name no member number
def sister(store, k: int, n: int, code: str, paid: float, on: int, *, payer=UHC, freq="1", reason=("96", "N362")) -> None:
    remit(store, trace=F.check_no(k * 10 + on), paid_on=dd(on), payer=payer["payer_name"], claims=[
        {"pcn": F.claim_id(k), "status": "1", "cfi": "12", "patient_id": None, "freq": freq, "received": dd(on - 8), "pccn": f"S-{k}-{on}", "lines": [
            ln(code, 400, paid, [("CO", "45", 400 - paid)] if paid else [("CO", reason[0], 400)], svc=dd(n), lcn="1", rmk=[] if paid else [reason[1]], allowed=paid or None)]}])


def one_persons_days(store, ledger, tmp_path, *days: tuple[int, int, int]) -> None:
    """EMA's lines of the item's claim (link 1) and of (claim, day, patient) each: EMA alone says whose they are."""
    rows = [charge(F.link_no(k), cpt="77280", amount=400, patient=who, svc=SERVICE + dt.timedelta(days=n)) for k, n, who in ((1, 0, 0), *days)]
    load(store, ledger, tmp_path, rows)
    for k, _n, _who in ((1, 0, 0), *days):
        store.conn.execute("UPDATE ema_lines SET claim_id = ? WHERE link = ?", (F.claim_id(k), F.link_no(k)))
    store.conn.execute("UPDATE claims SET patient_id = NULL")
    store.conn.execute("UPDATE findings SET ema_link = ? WHERE finding_id = 'F1'", (F.link_no(1),))
    store.conn.commit()


def sisters_kept(store) -> None:
    rows = [dict(r) for r in store.conn.execute("SELECT * FROM findings").fetchall()]
    det = SimpleNamespace(conn=store.conn, findings={f["finding_id"]: f for f in rows})
    ema_only._keep_sisters(det)
    for fid, f in det.findings.items():
        store.conn.execute("UPDATE findings SET evidence = ? WHERE finding_id = ?", (f["evidence"], fid))
    store.conn.commit()


@pytest.mark.parametrize("host", HOSTS)
def test_a_paid_day_of_the_same_course_is_named_where_the_payer_gives_no_member_number(store, ledger, tmp_path, host):
    refused(store, "77280", "96", "N362", payer=UHC, signal="DENIED_NONCOVERED")
    sister(store, 2, -2, "77280", 0, 18)
    sister(store, 2, -2, "77280", 280, 50, freq="7")                              # refused at first, paid after a replacement claim
    sister(store, 3, -1, "77280", 280, 19)                                       # another person's day
    sister(store, 4, 1, "77280", 280, 25, payer=ANT)                             # another payer's answer
    one_persons_days(store, ledger, tmp_path, (2, -2, 0), (3, -1, 1), (4, 1, 0))
    if host != "server":
        sisters_kept(store)
    out = told(store, ledger, tmp_path, host, dd(60))
    action, all_ = out["next_step"]["action"], words(out)
    assert "it paid 77280 of Feb 28, 2026 for the same patient" in action, action
    assert ("UnitedHealthcare refused 77280 of Feb 28, 2026 for this patient at first and paid it on Apr 21, 2026, after a replacement claim "
            "(frequency 7)") in all_, all_
    assert "Mar 1, 2026" not in all_ and "Mar 3, 2026" not in all_, all_


def test_a_day_no_replacement_claim_got_paid_is_not_called_one(store, ledger, tmp_path):
    refused(store, "77280", "96", "N362", payer=UHC, signal="DENIED_NONCOVERED")
    sister(store, 2, -2, "77280", 0, 18)
    sister(store, 2, -2, "77280", 280, 50)                                       # paid on its own second look: no claim went
    one_persons_days(store, ledger, tmp_path, (2, -2, 0))
    out = told(store, ledger, tmp_path, "server", dd(60))
    assert "it paid 77280 of Feb 28, 2026" in out["next_step"]["action"] and "at first" not in words(out), words(out)


def test_the_way_to_ask_follows_what_the_payer_still_takes():
    f = dict(UHC, procedure_code="77280", carc="96", carc_group="CO")
    fx = {"sisters": {"paid": [[dd(-2), [], dd(50)]], "refused": [], "kx": [], "again": [[dd(-2), dd(50)]]}}
    assert answer_steps.replaced_words(f, fx, {"way": "corrected"}).endswith("send this one the same way, and name that day.")
    assert answer_steps.replaced_words(f, fx, {"way": "dispute"}).endswith("ask for the same here, and name that day.")
    assert answer_steps.replaced_words(f, {"sisters": {}}, {"way": "dispute"}) is None


# ------------------------------------------------------------------------------------------- the diagnoses the claim sent
def sent(store, code: str, icd: str | None, *, k: int = 1, n: int = 0, claim: int = 1) -> None:
    store.conn.execute("INSERT INTO ema_rows (row_fingerprint, row_index, family, claim_id, service_date, cpt, icd10) VALUES (?,?,'charge_lines',?,?,?,?)",
                       (f"dx-{code}-{k}-{n}-{claim}", k, F.claim_id(claim), dd(n), code, icd))
    store.conn.commit()


@pytest.mark.parametrize("host", HOSTS)
def test_a_policy_refusal_names_the_diagnosis_the_claim_sent(store, ledger, tmp_path, host):
    refused(store, "17000", "50", "N115", payer=MED, signal="DENIED_MEDICAL_NECESSITY", actionable="appeal")
    sent(store, "17000", "K13.21")
    sent(store, "17110", "B07.0", k=2)                       # another line's
    sent(store, "17000", "L57.0", k=3, n=9)                  # another day's
    sent(store, "17000", "L82.0", claim=5)                   # another claim's
    action, all_ = step(store, ledger, tmp_path, host)
    assert action.startswith("Compare the diagnosis billed for 17000 (K13.21) with the coverage policy"), action
    assert "the claim has to point L57.0 to it. This one sent K13.21." in all_, all_
    for never in ("B07.0", "L82.0"):
        assert never not in all_, all_


@pytest.mark.parametrize("host", HOSTS)
def test_a_diagnosis_refusal_names_each_diagnosis_and_splits_a_pathology_line(store, ledger, tmp_path, host):
    refused(store, "88305", "16", "M76", signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit")
    sent(store, "88305", "D04.62 | L82.0, C44.42")
    _action, all_ = step(store, ledger, tmp_path, host)
    assert "The claim sent D04.62, L82.0 and C44.42 for 88305. Check each of them against the note" in all_, all_
    assert "split the line and give each specimen's line its own diagnosis" in all_, all_


@pytest.mark.parametrize("icd", [None, "", "none", "see note"])
def test_no_diagnosis_on_file_is_not_spoken_of(store, ledger, tmp_path, icd):
    refused(store, "99203", "16", "M76", signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit")
    sent(store, "99203", icd)
    action, all_ = step(store, ledger, tmp_path)
    assert action.startswith("Correct the diagnosis for 99203") and "The claim sent" not in all_ and "None" not in all_, all_


# --------------------------------------------------------------- a treatment refused for no authorization, two ends of it
@pytest.mark.parametrize("host", HOSTS)
def test_a_payer_whose_own_rule_lets_the_refusal_stand_is_not_asked_to_add_the_code(store, ledger, tmp_path, host):
    refused(store, "G6001", "197", payer=UHC, signal="DENIED_AUTH", actionable="appeal")
    for t, col in (("findings", "service_date"), ("lines", "service_date"), ("claims", "statement_from")):
        store.conn.execute(f"UPDATE {t} SET {col} = '2025-12-10'")          # (the rule on file is for the days before 2026)
    store.conn.commit()
    action, all_ = step(store, ledger, tmp_path, host)
    assert "check that it lists G6001 and Dec 10, 2025" in action, action
    assert "UnitedHealthcare's own rule lets the refusal stand" in all_ and "put the code on the next course's request" in all_, all_
    for never in ("to add it to that authorization", "the letter needs the reason nobody asked in time"):
        assert never not in all_, all_


def test_a_payer_with_no_such_rule_is_still_asked_to_add_the_code(store, ledger, tmp_path):
    refused(store, "G6001", "197", payer=HUM, signal="DENIED_AUTH", actionable="appeal")
    _action, all_ = step(store, ledger, tmp_path)
    assert "ask Humana to add it to that authorization" in all_ and "lets the refusal stand" not in all_, all_


@pytest.mark.parametrize("host", HOSTS)
def test_past_the_window_to_dispute_the_number_goes_on_one_corrected_claim(store, ledger, tmp_path, host):
    refused(store, "G6001", "197", payer=ANT_MA, signal="DENIED_AUTH", actionable="appeal", deadline=dd(80), beside=(
        ln("77280", 400, 0, [("CO", "197", 400)], svc=dd(0), lcn="2"), ln("77401", 60, 30, [("CO", "45", 30)], svc=dd(0), lcn="3", allowed=30)))
    action, all_ = step(store, ledger, tmp_path, host, today=250)
    assert "send one corrected claim with its number for the 2 lines of this claim it refused so (77280, G6001) by Mar 2, 2027" in action, action
    assert "the window to dispute that has closed" in action, action
    for never in ("one letter", "with the letter", "ispute the denial in", "77401"):
        assert never not in all_, all_


# ------------------------------------------------------------------------------------ answers that had no step of their own
KINDS = {
    "a product the FDA has not approved": (
        dict(code="J7345", carc="114", rarc="M51", payer=INDIANA, signal="DENIED_NONCOVERED"),
        ["proof that the product billed as J7345 is approved by the FDA for the condition treated", "it is not approved (CO-114)"],
        ["product's own label or approval letter", "Another product was used", "let it go"], ["Check benefits", "right payer", "bill the patient the"]),
    "a record that does not support a product": (
        dict(code="Q4316", carc="96", rarc="N163", payer=HUM, signal="DENIED_NONCOVERED", units=16),
        ["the application record of Mar 2, 2026", "the 16 units used and what was thrown away", "invoice or label", "(CO-96 with N163)"],
        ["Compare the record with what Q4316 stands for first"], ["Check benefits", "Not covered by this plan"]),
    "a record that does not support a visit": (
        dict(code="99214", carc="96", rarc="N163", payer=HUM, signal="DENIED_NONCOVERED"),
        ["with each thing 99214 stands for marked"], ["It shows another code"], ["application record", "units used"]),
    "a code not valid that day, with no appeal": (
        dict(code="99213", carc="261", rarc="N56,N704", payer=AETNA, signal="DENIED_OTHER"),
        ["Check how 99213 was entered against the note", "then send a corrected claim", "(N56)"],
        ["takes no appeal, only a corrected claim (N704)", "A letter of appeal changes nothing here"], ["dispute the denial", "Read the reason"]),
    "the records asked for, beside a diagnosis": (
        dict(code="13121", carc="252", rarc="M127,MA63,N393,N395", payer=HUM, signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit"),
        ["Send Humana the visit note and the procedure note of Mar 2, 2026"],
        ["It also says that the first diagnosis on the claim", "correct it on the claim too"], ["Correct the diagnosis for 13121"]),
}


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("name", sorted(KINDS))
def test_an_answer_with_no_step_of_its_own_now_has_one(store, ledger, tmp_path, name, host):
    kw, do, all_of, never = KINDS[name]
    kw = dict(kw)
    refused(store, kw.pop("code"), kw.pop("carc"), kw.pop("rarc"), **kw)
    action, all_ = step(store, ledger, tmp_path, host)
    for want in do:
        assert want in action, (want, action)
    for want in all_of:
        assert want in all_, (want, all_)
    for x in never:
        assert x not in all_, (x, all_)


def test_the_codes_of_these_answers_have_their_official_words():
    assert "not appeal this decision" in codes.RARC["N704"] and "does not support" in codes.RARC["N163"]


# ------------------------------------------------------------------------- the day a payer counts from its own first answer
def refused_twice(store, *, back: bool, payer=UHC) -> None:
    """Refused on D+20 and, the claim worked again, on D+100: the second remittance takes the first answer back to give the same one."""
    refused(store, "77280", "96", "N362", payer=payer, signal="DENIED_NONCOVERED", answers=(20, 100), deadline=dd(465))
    if back:
        remit(store, trace=F.check_no(9), paid_on=dd(100), payer=payer["payer_name"], claims=[
            {"pcn": F.claim_id(1, sub=0), "status": "22", "cfi": "12", "pccn": "PCN-0", "lines": [
                ln("77280", -210, 0, [("CO", "96", -210)], svc=dd(0), lcn="1", rmk=["N362"])]}])


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("back", [False, True])
def test_a_window_counted_from_the_first_answer_gives_the_step_its_day(store, ledger, tmp_path, host, back):
    refused_twice(store, back=back)
    out = told(store, ledger, tmp_path, host, dd(120))
    nx = out["next_step"]
    assert nx["action"].startswith("Dispute the denial by Mar 22, 2027"), nx["action"]
    assert "counts its window to dispute from its original answer, of Mar 22, 2026: the last day is Mar 22, 2027" in words(out), words(out)
    assert nx["deadline"] == "2027-03-22", nx["deadline"]


@pytest.mark.parametrize("host", HOSTS)
def test_a_first_window_that_has_ended_is_said_and_the_item_kept(store, ledger, tmp_path, host):
    """And no other day is named anywhere on the page: "by June 10, 2027" (a year from the newest answer) stood in its first line and
    beside it, above "that window ended: send it now" (the second read of the pages, 24 Dec 2026)."""
    refused_twice(store, back=True)
    out = told(store, ledger, tmp_path, host, dd(400))
    nx = out["next_step"]
    assert "that window ended on Mar 22, 2027: send it now, and name its newest answer in the letter" in words(out), words(out)
    assert out["state"]["work_state"] == "work_now", out["state"]
    assert nx["action"].startswith("Dispute the denial now") and nx["deadline"] is None, (nx["action"], nx["deadline"])
    assert "window to dispute, counted from its original answer, ended on Mar 22, 2027: send it now." in out["verdict"]["sentence"], out["verdict"]
    late = [x for x in ("Jun 10, 2027", "Jun 11, 2027", "Jun 15, 2027") if x in words(out)]
    assert not late, words(out)


@pytest.mark.parametrize("host", HOSTS)
def test_a_page_says_the_first_answers_day_above_the_step_too(store, ledger, tmp_path, host):
    refused_twice(store, back=False)
    said = told(store, ledger, tmp_path, host, dd(120))["verdict"]["sentence"]
    assert "Mar 22, 2027" in said and "Jun 10, 2027" not in said and "Jun 11, 2027" not in said, said


def test_a_payer_that_counts_from_each_answer_keeps_its_day(store, ledger, tmp_path):
    refused_twice(store, back=True, payer=MED)
    assert "original answer" not in words(told(store, ledger, tmp_path, "server", dd(120)))


# ------------------------------------------------------------------------ a second level with fewer days than the first
def answered_our_request(store, payer, *, on: int = 54, paid: int = 0) -> None:
    refused(store, "99213", "97", "N19", payer=payer, signal="EM_BUNDLED_MOD25", actionable="appeal", mods="25", beside=(
        ln("11102", 150, 90, [("CO", "45", 60)], svc=dd(0), lcn="2", allowed=90),))
    event(store, "F1", "manual", at="2026-04-10T15:00:00", frm="open", to="appealed")
    store.conn.execute("UPDATE findings SET status='appealed', appealed_at='2026-04-10'")
    remit(store, trace=F.check_no(8), paid_on=dd(on), payer=payer["payer_name"], claims=[
        {"pcn": F.claim_id(1), "status": "1", "cfi": "12", "received": dd(45), "pccn": "PCN-0",
         "lines": [ln("99213", 210, paid, [("CO", "97", 210 - paid)], svc=dd(0), lcn="1", mods="25", rmk=["N19"])]}])


@pytest.mark.parametrize("host", HOSTS)
def test_aetnas_second_level_is_sixty_days_from_its_answer(store, ledger, tmp_path, host):
    answered_our_request(store, AETNA)
    out = told(store, ledger, tmp_path, host, dd(70))
    nx = out["next_step"]
    assert out["state"]["rule"] == "work_answered" and nx["deadline"] == dd(114), (out["state"], nx["deadline"])
    assert "Aetna takes the appeal of its answer to a reconsideration within 60 days of that answer: by Jun 24, 2026" in words(out), words(out)
    assert "Oct 22, 2026" not in words(out), words(out)


@pytest.mark.parametrize("appealed", [False, True], ids=["a request", "an appeal"])
def test_an_appeal_the_payer_upheld_is_due_by_the_next_levels_day(store, ledger, tmp_path, monkeypatch, appealed):
    """A request the payer answered again: the step is the one its answer asks for, due by that step's own day. An appeal (EMA's note says so)
    goes to the next level instead, so its day is that level's, never the first level's."""
    refused(store, "99213", "50", "", payer=HUM, signal="DENIED_MEDICAL_NECESSITY", actionable="appeal")
    remit(store, trace=F.check_no(8), paid_on=dd(54), payer=HUM["payer_name"], claims=[
        {"pcn": F.claim_id(1), "status": "1", "cfi": "12", "received": dd(45), "pccn": "PCN-0", "lines": [ln("99213", 210, 0, [("CO", "50", 210)], svc=dd(0), lcn="1")]}])
    event(store, "F1", "manual", at="2026-04-10T15:00:00", frm="open", to="appealed")
    store.conn.execute("UPDATE findings SET status='appealed', appealed_at='2026-04-10'")
    real = story._state_of
    if appealed:
        monkeypatch.setattr(story, "_state_of", lambda *a: (lambda st: dict(st, work=dict(st["work"], kind="appeal")))(real(*a)))
    asked = {"kind": "policy", "packet": True, "until": dd(90), "do": "Send Humana the note.", "steps": ["Send it."], "who": "Biller"}
    monkeypatch.setattr(story, "_answered_own", lambda *a: asked)
    out = told(store, ledger, tmp_path, "server", dd(70))
    assert out["state"]["rule"] == "work_answered", out["state"]
    if appealed:
        assert out["next_step"]["deadline"] > dd(90) and "Take the appeal to its next level" in words(out), (out["next_step"], words(out))
    else:
        assert out["next_step"]["deadline"] == dd(90) and "Send Humana the note." in words(out), (out["next_step"], words(out))


def test_past_the_second_level_the_item_keeps_its_first_window(store, ledger, tmp_path):
    answered_our_request(store, AETNA)
    out = told(store, ledger, tmp_path, "server", dd(130))
    assert out["state"]["work_state"] == "work_now" and out["next_step"]["deadline"] == dd(54 + 180), out["next_step"]["deadline"]
    assert "within 60 days" not in words(out), words(out)


def test_a_payer_with_one_window_for_both_levels_keeps_it(store, ledger, tmp_path):
    answered_our_request(store, HUM)
    assert "within 60 days" not in words(told(store, ledger, tmp_path, "server", dd(70)))


# --------------------------------------------- a part of a slide's code counted in the code billed whole, and that claim undone
def billed_whole(store, *, back: bool = True, again: bool = False, patient="MEMBER-TEST-1", payer=ANT, mods=None) -> None:
    """88305 of the same day on a claim of its own, paid on D+18; taken back on D+60; paid again that day where `again`."""
    def put(k, on, status, paid):
        sign = -1 if status == "22" else 1
        remit(store, trace=F.check_no(k), paid_on=dd(on), payer=payer["payer_name"], claims=[
            {"pcn": F.claim_id(7), "status": status, "cfi": "12", "patient_id": patient, "pccn": f"W-{k}", "lines": [
                ln("88305", sign * 200, sign * paid, [("CO", "45", sign * (200 - paid))], svc=dd(0), lcn="1", mods=mods, allowed=sign * paid)]}])
    put(71, 18, "1", 98)
    if back:
        put(72, 60, "22", 98)
    if again:
        put(73, 60, "1", 90)


def whole_kept(store) -> None:
    rows = [dict(r) for r in store.conn.execute("SELECT * FROM findings").fetchall()]
    det = SimpleNamespace(conn=store.conn, findings={f["finding_id"]: f for f in rows})
    ema_only._keep_whole_back(det)
    for fid, f in det.findings.items():
        store.conn.execute("UPDATE findings SET evidence = ? WHERE finding_id = ?", (f["evidence"], fid))
    store.conn.commit()


def asked_again(action: str, part: str, on: int, paid: bool = True) -> bool:
    """While the payer still takes a first claim (here the 90 days from the visit that plans commonly set), the part goes out again as a new one
    (1 Jan 2027: of the parts billed again after such a refusal as many were paid as of those corrected). After that day the payer is asked to work
    the claim it has."""
    what = "payment" if paid else "answer"
    if on <= 90:
        return action.replace("Today is the last day (May 31, 2026): do it today. ", "").startswith(f"Send {part} again as a new claim by May 31, 2026: ") \
            and f"took that {what} back on May 1, 2026" in action
    return action.startswith(f"Ask Anthem / BCBS to work {part} again") and f"{'that claim' + chr(39) + 's payment' if paid else 'its answer to that claim'} back on May 1, 2026" in action


@pytest.mark.parametrize("on", [70, 90, 91], ids=["in time", "the last day for a claim", "the day after"])
@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("carc,signal", [("B20", "DENIED_OTHER"), ("97", "PROCEDURE_BUNDLED")])
def test_a_slide_counted_in_a_whole_code_taken_back_is_asked_for_again(store, ledger, tmp_path, host, carc, signal, on):
    refused(store, "88305", carc, payer=ANT, signal=signal, category="denial" if carc == "B20" else "bundling", actionable="appeal", mods="TC")
    billed_whole(store)
    if host != "server":
        whole_kept(store)
    out = told(store, ledger, tmp_path, host, dd(on))
    action, all_ = out["next_step"]["action"], words(out)
    assert asked_again(action, "88305-TC", on), action
    # (a new claim is no appeal, so no batch of appeals takes it. B20 asks whose service was counted, which is none either)
    assert out["next_step"]["appeal_ok"] is (on > 90 and carc == "97"), out["next_step"]
    for never in ("which provider's service", "specimen of its own", "modifier indicator"):
        assert never not in all_, all_


@pytest.mark.parametrize("on", [90, 91])
@pytest.mark.parametrize("host", HOSTS)
def test_a_whole_claim_for_a_reading_gets_the_same_step(store, ledger, tmp_path, host, on):
    whole(store, [("88305", "26", "97", [], 60)], "97", payer=ANT, kept=True)
    billed_whole(store)
    if host != "server":
        whole_kept(store)
    action = told(store, ledger, tmp_path, host, dd(on))["next_step"]["action"]
    assert asked_again(action, "88305-26", on), action


@pytest.mark.parametrize("name,kw", [("still paid", dict(back=False)), ("paid again since", dict(again=True)), ("another patient's", dict(patient="MEMBER-TEST-2")),
                                     ("another payer's", dict(payer=HUM)), ("itself a part", dict(mods="26"))])
def test_a_whole_code_that_stands_or_is_not_his_changes_nothing(store, ledger, tmp_path, name, kw):
    refused(store, "88305", "B20", payer=ANT, signal="DENIED_OTHER", actionable="appeal", mods="TC")
    billed_whole(store, **kw)
    all_ = words(told(store, ledger, tmp_path, "server", dd(90)))
    assert "payment back" not in all_, all_
    assert ("Answered as the whole service" if name in ("still paid", "paid again since") else "which provider's service it counted") in all_, all_


@pytest.mark.parametrize("code,carc,signal,mods,on,want", [
    ("88305", "97", "PROCEDURE_BUNDLED", "TC", 90, "Send 88305-TC again as a new claim"), ("88305", "97", "PROCEDURE_BUNDLED", "TC", 91, "work 88305-TC again"),
    ("99214", "197", "DENIED_AUTH", None, 90, "seldom needs an authorization")])
def test_a_call_on_file_does_not_hide_that_step_by_phone(store, code, carc, signal, mods, on, want):
    refused(store, code, carc, payer=ANT, signal=signal, category="bundling" if carc == "97" else "denial", actionable="appeal", mods=mods)
    billed_whole(store)
    f = story._load(store.conn, "F1")
    st = {"work_state": "work_now", "rule": "follow_up_due", "state_basis": "a call with no answer", "follow_up_on": dd(85),
          "work": dict(kind="call", source="ar", date=dd(30), dated_by="first_seen")}
    action, steps, _who = story._call_step(store.conn, f, story._gather(store.conn, f, dd(on)), st, dd(on))
    assert want in action and steps[0].startswith("Read the claim's notes in EMA first"), (action, steps[0])


@pytest.mark.parametrize("on", [90, 91])
@pytest.mark.parametrize("host", HOSTS)
def test_a_whole_code_put_on_the_deductible_and_undone_says_so(store, ledger, tmp_path, host, on):
    refused(store, "88305", "97", payer=ANT, signal="PROCEDURE_BUNDLED", category="bundling", actionable="appeal", mods="26")
    for k, day_, status, sign in ((71, 18, "1", 1), (72, 60, "22", -1)):
        remit(store, trace=F.check_no(k), paid_on=dd(day_), payer=ANT["payer_name"], claims=[
            {"pcn": F.claim_id(7), "status": status, "cfi": "12", "pccn": f"W-{k}", "lines": [
                ln("88305", sign * 200, 0, [("CO", "45", sign * 102), ("PR", "1", sign * 98)], svc=dd(0), lcn="1", allowed=sign * 98)]}])
    if host != "server":
        whole_kept(store)
    action = told(store, ledger, tmp_path, host, dd(on))["next_step"]["action"]
    assert asked_again(action, "88305-26", on, paid=False) and "so nothing is allowed for it now" in action and "payment back" not in action, action


@pytest.mark.parametrize("on", [90, 91])
def test_the_whole_code_is_found_by_emas_person_where_no_member_number_ties_them(store, ledger, tmp_path, on):
    refused(store, "88305", "97", payer=ANT, signal="PROCEDURE_BUNDLED", category="bundling", actionable="appeal", mods="TC")
    billed_whole(store)
    load(store, ledger, tmp_path, [charge(F.link_no(k), cpt="88305", amount=200, patient=0, svc=SERVICE) for k in (1, 7)])
    for k in (1, 7):
        store.conn.execute("UPDATE ema_lines SET claim_id = ? WHERE link = ?", (F.claim_id(k), F.link_no(k)))
    store.conn.execute("UPDATE claims SET patient_id = claim_key")                 # (each remittance writes the member number its own way)
    store.conn.execute("UPDATE findings SET ema_link = ?", (F.link_no(1),))
    store.conn.commit()
    action = told(store, ledger, tmp_path, "server", dd(on))["next_step"]["action"]
    assert asked_again(action, "88305-TC", on), action


# ---------------------------------------- a corrected claim refused again, a visit refused for no authorization, a biopsy
@pytest.mark.parametrize("host", HOSTS)
def test_a_second_refusal_of_a_course_is_disputed_with_the_day_the_payer_paid(store, ledger, tmp_path, host):
    other_day(store, 2, -4, "77437", paid=300)
    refused(store, "77437", "197", signal="DENIED_AUTH", actionable="appeal", answers=(20, 60), freq=("1", "7"))
    out = told_again(store, ledger, tmp_path, host)
    action, all_ = out["next_step"]["action"], words(out)
    assert "Do not send it again" in action and "with the authorization of the whole radiation course and Humana's own payment of the same code" in action, action
    assert "it paid 77437 of Feb 26, 2026 for the same patient" in action and "Attach Humana's remittance" in all_, all_


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("on_the_paid_day,asks", [("59", True), (None, False)])
def test_a_second_refusal_of_a_line_that_went_out_without_59_asks_for_it(store, ledger, tmp_path, host, on_the_paid_day, asks):
    """The image guidance of a radiation day was refused as part of the day's other services, sent again and refused the same way. The payer
    paid the same code two days later, with 59 on it: neither send carried it (the reading of 24 Dec 2026: the page said "send its own
    payment" and never named the modifier). A paid day without a modifier proves nothing about one."""
    other_day(store, 2, 2, "77437", paid=300, mods=on_the_paid_day)
    refused(store, "77437", "97", "N19", signal="PROCEDURE_BUNDLED", category="bundling", actionable="appeal", answers=(20, 60), freq=("1", "7"))
    out = told_again(store, ledger, tmp_path, host)
    action = out["next_step"]["action"]
    assert "Do not send it again" in action and "own payment of the same code" in action, action
    assert ("Neither send carried modifier 59, and Humana paid that day's 77437 with it: ask for 77437 with 59" in action) is asks, action


def test_a_second_refusal_with_nothing_paid_elsewhere_keeps_its_words(store, ledger, tmp_path):
    refused(store, "77437", "197", signal="DENIED_AUTH", actionable="appeal", answers=(20, 60), freq=("1", "7"))
    action = told_again(store, ledger, tmp_path, "server")["next_step"]["action"]
    assert "Do not send it again" in action and "If Humana is wrong, dispute the denial with the record" in action, action


def told_again(store, ledger, tmp_path, host) -> dict:
    """The item once its corrected claim was refused the same way (states.corrected_denied_again), as a run keeps it."""
    from remitwatch import x12_837
    from tests.test_states import adj, later, pay
    from tests.test_step_of_every_refusal import run_keeps
    x12_837.ensure_schema(store.conn)
    for on, freq in ((dd(2), "1"), (dd(40), "7")):
        store.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, payer_name, payer_id) VALUES (?,?,?,?,?,?)",
                           (f"K-{on}", F.claim_id(1), on, freq, HUM["payer_name"], "HUM1"))
        store.conn.execute("INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, modifiers, service_date, units) "
                           "VALUES (?,?,?,1,'77437',NULL,?,1)", (f"K-{on}-1", f"K-{on}", F.claim_id(1), dd(0)))
    store.conn.execute("UPDATE claims SET received_date = ?, claim_frequency_code = '7', patient_control_number = ? WHERE payment_date = ?",
                       (dd(41), F.claim_id(1), dd(60)))
    store.conn.execute("UPDATE claims SET received_date = ?, patient_control_number = ? WHERE payment_date = ? AND payer_claim_control_number = 'PCN-0'",
                       (dd(3), F.claim_id(1), dd(20)))
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="77437", amount=210, svc=SERVICE, status="Resolved/Other"),
                                   pay(F.link_no(1), F.check_no(2), 0, cpt="77437", svc=SERVICE, posted=SERVICE + dt.timedelta(days=62), reason="CO-197"),
                                   adj(F.link_no(1), "CO-197", 210, cpt="77437", svc=SERVICE, posted=SERVICE + dt.timedelta(days=62), check=F.check_no(2)),
                                   later(posted=SERVICE + dt.timedelta(days=80))])
    if host != "server":
        run_keeps(store)
    out = told(store, ledger, tmp_path, host, dd(90))
    assert out["state"]["rule"] == "corrected_denied_again", out["state"]
    return out


@pytest.mark.parametrize("host", HOSTS)
def test_a_visit_refused_for_no_authorization_is_not_sent_to_find_one(store, ledger, tmp_path, host):
    refused(store, "99214", "197", signal="DENIED_AUTH", actionable="appeal", mods="25", beside=(
        ln("96372", 60, 0, [("CO", "197", 60)], svc=dd(0), lcn="2"), ln("J0585", 1300, 900, [("CO", "45", 400)], svc=dd(0), lcn="3", allowed=900)))
    action, all_ = step(store, ledger, tmp_path, host)
    assert "an office visit seldom needs an authorization of its own" in action and "with 96372 and J0585 given or done the same day" in action, action
    assert "What may need the number is 96372 and J0585" in all_ and "send one corrected claim for the visit with its number" in all_, all_
    for never in ("get one after the fact", "find the authorization or referral"):
        assert never not in all_, all_


@pytest.mark.parametrize("kind", ["va", "medicaid"])
def test_a_plan_that_does_refer_its_visits_keeps_its_own_step(store, ledger, tmp_path, kind):
    refused(store, "99214", "197", payer=dict(payer_name="PLAN TEST", payer_group="Plan Test", payer_kind=kind), signal="DENIED_AUTH", actionable="appeal")
    assert "seldom needs an authorization" not in step(store, ledger, tmp_path)[1]


@pytest.mark.parametrize("host", HOSTS)
def test_a_bundled_biopsy_is_argued_by_site_specimen_and_what_was_paid(store, ledger, tmp_path, host):
    refused(store, "11102", "236", signal="PROCEDURE_BUNDLED", category="bundling", actionable="appeal", beside=(
        ln("69100", 150, 40, [("CO", "45", 110)], svc=dd(0), lcn="2", allowed=40), ln("99213", 150, 90, [("CO", "45", 60)], svc=dd(0), lcn="3", allowed=90)))
    _action, all_ = step(store, ledger, tmp_path, host)
    assert "the pathology report of that day: how many specimens it names, and the site of each" in all_, all_
    assert "Humana paid 69100 that day: the note has to show 11102 at a site of its own, not where 69100 was done" in all_, all_
    assert "ask for every biopsy line of the day in the same letter" in all_ and "paid 99213" not in all_, all_


def test_another_bundled_procedure_keeps_its_papers(store, ledger, tmp_path):
    refused(store, "17110", "236", signal="PROCEDURE_BUNDLED", category="bundling", actionable="appeal")
    all_ = step(store, ledger, tmp_path)[1]
    assert "specimen" not in all_ and "17110 is separately reportable" in all_, all_


# --------------------------------------------- an add-on whose service was paid, a drug nobody named, a visit's own level
def treated(store, paid: int, *, pcn: str | None = None) -> None:
    """77437 of the same day on another claim of the bill, paid or refused on D+25."""
    remit(store, trace=F.check_no(2), paid_on=dd(25), payer=UHC["payer_name"], claims=[
        {"pcn": pcn or F.claim_id(1, sub=3), "status": "1" if paid else "4", "cfi": "12", "lines": [
            ln("77437", 600, paid, [("CO", "45", 600 - paid)] if paid else [("CO", "197", 600)], svc=dd(0), lcn="1", allowed=paid or None)]}])


@pytest.mark.parametrize("host", HOSTS)
def test_radiation_guidance_refused_beside_a_paid_treatment_is_disputed_with_that_payment(store, ledger, tmp_path, host):
    """77439 refused because the service it depends on was not covered, while the payer had paid 77437 that day on another claim."""
    refused(store, "77439", "B15", payer=UHC, signal="DENIED_MISSING_PRIMARY", mods="59", answers=(30,))
    treated(store, 300)
    action, all_ = step(store, ledger, tmp_path, host)
    assert action.startswith("Dispute the refusal of the add-on 77439 by ") and "it paid 77437, the day's other surface radiation service, on another claim of the day" in action
    assert f"Quote its remittance of {story.day(dd(25))} with the line of 77437" in all_ and "corrected claim" not in all_, all_


@pytest.mark.parametrize("name,kw", [("nothing paid that day", dict(paid=0)), ("another patient's", dict(paid=300, pcn=F.claim_id(2)))])
def test_guidance_with_no_paid_treatment_keeps_the_add_ons_own_step(store, ledger, tmp_path, name, kw):
    refused(store, "77439", "B15", payer=UHC, signal="DENIED_MISSING_PRIMARY", mods="59", answers=(30,))
    treated(store, **kw)
    all_ = step(store, ledger, tmp_path)[1]
    assert "other surface radiation service" not in all_, all_


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("carc,did", [("45", "allowed nothing for it"), ("97", "counted it in another service")])
def test_a_drug_billed_under_an_unlisted_code_is_named_to_the_payer(store, ledger, tmp_path, host, carc, did):
    refused(store, "J3490", carc, payer=HUM, signal="DENIED_NONCOVERED" if carc == "45" else "PROCEDURE_BUNDLED", mods=None,
            category="denial" if carc == "45" else "bundling")
    action, all_ = step(store, ledger, tmp_path, host)
    assert action.startswith("Tell Humana which drug J3490 was") and did in action, action
    assert "the drug's name, strength, dose given, National Drug Code and invoice" in action and "only part of the injection" in all_, all_
    assert "modifier 59" not in all_ and "fee schedule" not in all_, all_


@pytest.mark.parametrize("code,carc,rarc", [("J3301", "97", ""), ("J3490", "252", "M127")], ids=["a drug with a code of its own", "records asked for"])
def test_other_refused_drugs_keep_their_own_step(store, ledger, tmp_path, code, carc, rarc):
    refused(store, code, carc, rarc, payer=HUM, signal="PROCEDURE_BUNDLED" if carc == "97" else "DENIED_MISSING_INFO")
    assert not step(store, ledger, tmp_path)[0].startswith("Tell Humana which drug")


@pytest.mark.parametrize("host", HOSTS)
def test_a_visit_whose_level_of_care_was_changed_is_answered_by_its_note(store, ledger, tmp_path, host):
    refused(store, "99214", "186", payer=HUM, signal="DENIED_OTHER")
    action, all_ = step(store, ledger, tmp_path, host)
    assert action.startswith("Check that the note of ") and "supports 99214" in action and "medical decision making" in action, action
    assert "place of service" not in all_ and "surgery center" not in all_, all_


def test_a_procedure_whose_level_of_care_was_changed_is_still_a_question_of_the_place(store, ledger, tmp_path):
    refused(store, "17311", "186", payer=HUM, signal="DENIED_OTHER")
    assert "medical decision making" not in step(store, ledger, tmp_path)[1]


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("part", ["both refused", "the other part paid"])
def test_two_parts_the_payer_does_not_take_apart_go_back_as_one_code(store, ledger, tmp_path, host, part):
    """TC and 26 refused with N390 (it cannot be billed separately), and the answer to the code billed whole taken back. Where the payer paid the other
    part, the same part sent once more by itself would get the same answer: the payer is asked to work the one it has."""
    refused(store, "88305", "97", "N390", payer=ANT, signal="PROCEDURE_BUNDLED", category="bundling", actionable="appeal", mods="TC", answers=(70,))
    billed_whole(store)
    other_day(store, 8, 0, "88305", payer=ANT, mods="26", on=dd(70), rmk=["N390"], reason="97", paid=0 if part == "both refused" else 40)
    if host != "server":
        whole_kept(store)
    out = told(store, ledger, tmp_path, host, dd(90))
    action, all_ = out["next_step"]["action"], words(out)
    if part == "both refused":
        # (the day the test looks is the last one a first claim can reach the plan, and the step is dated by it)
        assert action.startswith("Today is the last day (May 31, 2026): do it today. Bill 88305 once, whole, with no modifier, in place of its TC "
                                 "and 26 claims") and "with N390)" in action, action
        assert "work the other part's item with this one" in all_ and "Ask Anthem / BCBS to work 88305-TC again" not in all_, all_
    else:
        assert action.startswith("Ask Anthem / BCBS to work 88305-TC again"), action


@pytest.mark.parametrize("host", HOSTS)
def test_a_short_price_nothing_explains_is_asked_about_by_fee_schedule(store, ledger, tmp_path, host):
    tk = remit(store, trace=F.check_no(1), paid_on=dd(20), payer=HUM["payer_name"], claims=[
        {"pcn": F.claim_id(1), "status": "1", "cfi": "12", "received": dd(8), "pccn": "PCN-0",
         "lines": [ln("17000", 210, 60, [("CO", "45", 150)], svc=dd(0), lcn="1", allowed=60)]}])
    item(store, signal="UNDERPAID_VS_OWN_RATE", category="underpayment", carc=None, actionable="appeal", title="Paid below the usual rate", procedure_code="17000",
         billed_code="17000", charge_cents=21000, paid_cents=6000, allowed_cents=6000, expected_cents=9900, shortfall_cents=3900, payment_date=dd(20),
         service_date=dd(0), appeal_deadline=dd(200), deadline_basis="the plan's window to dispute", line_key=line_key(store, tk), claim_key=f"{tk}-0",
         transaction_key=tk, **HUM)
    all_ = step(store, ledger, tmp_path, host)[1]
    assert "Then ask Humana, once for the whole claim, which fee schedule priced it." in all_, all_


@pytest.mark.parametrize("carc, group, outcome, said", [
    ("119", "CO", ["CO-97"], "CO-119, CO-97"),          # EMA's outcome names the line's other reason: the item's own comes first
    ("119", "CO", ["CO-97", "CO-119"], "CO-97, CO-119"),
    ("119", "CO", [], "CO-119"),
    (None, None, ["CO-97"], "CO-97"),
])
def test_the_why_line_names_the_reason_the_step_answers(carc, group, outcome, said):
    """The page argued the units (CO-119) while its why line said the payer had answered CO-97, the line's other reason (24 Dec 2026)."""
    from remitwatch import states
    assert states._carcs_text({"item": {"carc": carc, "carc_group": group}, "outcome": {"carcs": outcome}, "r835": {"rows": []}}) == said


@pytest.mark.parametrize("carc, given, whole, outcome, said, posted", [
    ("119", [("CO", "119")], [], ["CO-97"], "CO-119", "CO-119, CO-97"),                      # EMA posted the payer's CO-119 as CO-97
    ("96", [("CO", "96")], [], ["CO-15"], "CO-96", "CO-96, CO-15"),                          # and its CO-96 as "no authorization"
    ("97", [("PI", "97")], [], ["CO-97"], "PI-97", "CO-97"),                                  # the same reason under another group
    ("16", [("CO", "16"), ("CO", "45")], [], ["CO-16", "CO-45"], "CO-16, CO-45", "CO-16, CO-45"),
    ("16", [("CO", "16")], [("CO", "B7")], ["CO-B7"], "CO-16, CO-B7", "CO-16, CO-B7"),        # a reason given for the claim as a whole
    (None, [("CO", "45")], [], ["CO-97"], "CO-97", "CO-97"),                                  # no reason of its own to name: EMA's is all there is
    (None, [("CO", "97"), ("CO", "45")], [], ["CO-15", "CO-97"], "CO-97", "CO-15, CO-97"),
])
def test_a_code_only_ema_posted_is_not_the_payers_answer(carc, given, whole, outcome, said, posted):
    """Thirteen pages said "answered CO-96, CO-15" of a line refused with CO-96 alone: a biller looked for an authorization (29 Dec 2026)."""
    from remitwatch import states
    row = {"line_key": "L1", "claim_key": "C1", "adj": [(g, c, 9000) for g, c in given], "cadj": [(g, c, 100) for g, c in whole]}
    other = {"line_key": "L2", "claim_key": "C1", "adj": [("CO", "15", 9000)], "cadj": []}
    fx = {"item": {"carc": carc, "carc_group": given[0][0], "line_key": "L1", "claim_key": "C1"}, "outcome": {"carcs": outcome}, "r835": {"rows": [other, row]}}
    assert states._carcs_text(fx) == said
    assert states._carcs_text(fx, posted=True) == posted
