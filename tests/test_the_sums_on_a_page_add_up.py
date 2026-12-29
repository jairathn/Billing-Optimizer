"""
The first sentence of a short payment's page, and the words under its amount, say sums a biller can check (29 Dec 2026).

The amounts were right and the sentence was not: "allowed $250.00 against its usual $500.00, $160.00 less" of a surgery whose correction
costs the day's other procedure $90.00; "allowed $0 against its usual, $30.00 less" of a visit whose remittance is not on file; "for None"
of a request for thirty services at once; "paid short" of a visit refused outright; and the usual price of the lower code named as the
price of a lowered visit. Every item here is invented, told on the server's store and on the dashboard's copy.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import part_cut, states, story, unanswered
from tests import ema_fixtures as F
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import SVC, adj, charge, item, later, line_key, ln, load, pay, remit
from tests.test_step_by_answer import ANT, HOSTS, HUM, dd, told
from tests.test_story import _env, ledger  # noqa: F401  (fixtures, as the suite imports them)
from tests.test_what_the_payer_itself_would_pay import HUMANA, World, bill, clean, kind  # noqa: F401  (kind: the server's store and the compact one)
from tests.test_who_paid_from_the_remittances import CODE, LINK, _denied_item, _share_refused, _two_lesions

D = dt.date
DAY = "2026-06-10"
GRP = HUM["payer_group"]


def short_payment(store, *, code="17313", usual=50000, allowed=25000, paid=20000, short=None, evidence=None, payer=HUM, signal="UNDERPAID_VS_OWN_RATE",
                  category="underpayment", original=None, billed=None, carc="45", reasons=None, title="Paid short", expected=None, beside=(), **kw) -> None:
    """One line on one remittance, listed as detection lists it."""
    mine = reasons if reasons is not None else [("CO", "45", 90000 - allowed)] + ([("PR", "2", allowed - paid)] if allowed > paid else [])
    tk = remit(store, trace=F.check_no(1), paid_on=dd(20), payer=payer["payer_name"], claims=[
        {"pcn": F.claim_id(1), "status": "1", "received": dd(5), "pccn": "PCN-1",
         "lines": [ln(code, 900, paid / 100, [(g, c, a / 100) for g, c, a in mine], svc=dd(0), lcn="1", ocode=original, allowed=allowed / 100 or None),
                   *beside]}])
    item(store, signal=signal, category=category, carc=carc, carc_group="CO", rarc=None, actionable="appeal", title=title, procedure_code=code,
         billed_code=billed or original or code, original_procedure_code=original, charge_cents=90000, paid_cents=paid, allowed_cents=allowed or None,
         expected_cents=expected or usual, shortfall_cents=usual - allowed if short is None else short, payment_date=dd(20), service_date=dd(0),
         appeal_deadline=dd(400), deadline_basis="the plan's window to dispute", line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk,
         evidence=evidence or {}, **payer, **kw)


def page(store, ledger, tmp_path, host) -> tuple[str, str]:
    out = told(store, ledger, tmp_path, host, dd(60))
    return out["verdict"]["sentence"], out["next_step"]["expected_basis"] or ""


def other(code, allowed, due, rate=None, share=0.5) -> dict:
    return {"code": code, "claim": F.claim_id(2), "setting": "office", "allowed_cents": allowed, "rate_cents": rate or allowed or due * 2, "share": share,
            "due_cents": due}


NET = {
    "one cheaper procedure": ([other("13121", 18000, 9000)], 9000,
        "With 17313 paid in full, the day's cheaper 13121 is the one to cut, and {0} can take $90.00 back there: $160.00 is owed in all."),
    "two of them": ([other("13121", 12000, 6000), other("17000", 6000, 3000)], 9000,
        "With 17313 paid in full, the day's cheaper 13121 and 17000 are the ones to cut, and {0} can take $90.00 back there: $160.00 is owed in all."),
    "one of them paid right already": ([other("13121", 18000, 9000), other("17000", 3000, 3000)], 9000,
        "With 17313 paid in full, the day's cheaper 13121 is the one to cut, and {0} can take $90.00 back there: $160.00 is owed in all."),
    "its answer is not on file": ([other("13121", None, 9000, rate=18000)], 9000,
        "With 17313 paid in full, the day's cheaper 13121 is the one to cut. If {0} paid it in full too (its answer is not on file), it can take $90.00 back "
        "there, and at least $160.00 is owed."),
    "on the same claim": (None, 9000,
        "With 17313 paid in full, the claim's cheaper procedure is the one to cut, and {0} can take $90.00 back there: $160.00 is owed in all."),
}


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("name", sorted(NET))
def test_a_surgery_cut_in_the_wrong_order_says_what_comes_off_the_other_one(store, ledger, tmp_path, host, name):
    rows, back, says = NET[name]
    short_payment(store, short=25000 - back, evidence={"back_cents": back, "net_cents": 25000 - back, **({"same_day": rows} if rows else {"highest_valued": True})})
    said, basis = page(store, ledger, tmp_path, host)
    assert f"{GRP} allowed $250.00 for 17313 against its usual $500.00 (row " in said and "), $250.00 less. " + says.format(GRP) in said, said
    at = "the claim's cheaper procedure" if rows is None else "the day's 13121 and 17000" if name == "two of them" else "the day's 13121"
    assert basis == ("RemitWatch's estimate: the payer's usual rate for 17313 less what it allowed (the patient's part included), and less the $90.00 it can take "
                     f"back from {at}"), basis


@pytest.mark.parametrize("host", HOSTS)
def test_a_surgery_sent_on_another_claim_without_an_answer_is_no_day_of_one_procedure(store, ledger, tmp_path, host):
    """The argument for the payer said "the only procedure of the day" of a day with another surgery on it, two pages of 29 Dec 2026."""
    short_payment(store, short=16000, evidence={"back_cents": 9000, "net_cents": 16000, "same_day": [other("13121", None, 9000, rate=18000)]})
    out = told(store, ledger, tmp_path, host, dd(60))
    said = " ".join([out["verdict"]["sentence"], out["next_step"]["action"], *out["next_step"]["steps"]])
    assert "the only procedure of the day" not in said, said
    assert "17313 was the highest-valued procedure of the day (the others: 13121 (its answer is not on file)) and was still paid at about half" in said, said


@pytest.mark.parametrize("host", HOSTS)
def test_a_procedure_refused_beside_it_is_called_refused(store, ledger, tmp_path, host):
    """Its answer is on file and says no: neither "allowed $0" nor "its answer is not on file" tells the payer that."""
    short_payment(store, beside=[ln("12001", 300, 0, [("CO", "97", 300)], svc=dd(0), lcn="2"),
                                 ln("11102", 200, 60, [("CO", "45", 140)], svc=dd(0), lcn="3", allowed=60)])
    said, _basis = page(store, ledger, tmp_path, host)
    assert "17313 was the highest-valued procedure of the day (the others: 11102 (allowed $60.00), 12001 (refused)) and was still paid at about half" in said, said


CONTRACT = dict(signal="DENIED_CONTRACT_RATE", category="denial", carc="147", title="Denied: no contract rate on file", payer=ANT, code="17311", usual=30000)


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("allowed,paid,mine", [
    (24000, 10000, [("CO", "147", 66000), ("PR", "1", 14000)]), (24000, 0, [("CO", "147", 66000), ("PR", "1", 24000)])], ids=["part of it paid", "all of it on the deductible"])
def test_a_line_priced_without_the_contract_is_not_unpaid(store, ledger, tmp_path, host, allowed, paid, mine):
    """The payer priced it lower and says why (CO-147). Eleven pages opened "Unpaid and nobody has worked it" beside its payment of $259."""
    short_payment(store, allowed=allowed, paid=paid, reasons=mine, **CONTRACT)
    said, _basis = page(store, ledger, tmp_path, host)
    assert said.startswith("Paid short: Anthem / BCBS allowed $240.00 for 17311 against its usual $300.00 (row "), said
    assert "), $60.00 less. Anthem / BCBS gives CO-147 as its reason." in said and "npaid" not in said, said


@pytest.mark.parametrize("host", HOSTS)
def test_a_line_refused_for_its_contract_is_unpaid(store, ledger, tmp_path, host):
    short_payment(store, allowed=0, paid=0, reasons=[("CO", "147", 90000)], **CONTRACT)
    said, _basis = page(store, ledger, tmp_path, host)
    assert said.startswith("Unpaid") and "answered CO-147" in said and "Paid short" not in said, said


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("allowed", [30000, 24000], ids=["at its usual price", "below it"])
def test_a_line_priced_and_put_on_the_patient_is_unpaid(store, ledger, tmp_path, host, allowed):
    """The payer allowed a price and put all of it on the patient for a reason that is no share: the amount is the price itself."""
    short_payment(store, allowed=allowed, paid=0, short=allowed, reasons=[("CO", "45", 90000 - allowed), ("PR", "204", allowed)],
                  **{**CONTRACT, "signal": "DENIED_PLAN_EXCLUSION", "carc": "204", "title": "Not in the plan"})
    said, _basis = page(store, ledger, tmp_path, host)
    assert "Paid short" not in said and "against its usual" not in said, said


@pytest.mark.parametrize("host", HOSTS)
def test_a_plain_short_payment_says_nothing_of_another_procedure(store, ledger, tmp_path, host):
    short_payment(store)
    said, basis = page(store, ledger, tmp_path, host)
    assert "$250.00 less." in said and "in full, the" not in said and "owed in all" not in said, said
    assert basis == "RemitWatch's estimate: the payer's usual rate for 17313 less what it allowed (the patient's part included)", basis


@pytest.mark.parametrize("host", HOSTS)
def test_what_others_paid_of_the_difference_is_said(store, ledger, tmp_path, host):
    """The item holds $100.00 of a $250.00 gap for a reason its evidence does not name: the sentence still adds up."""
    short_payment(store, short=10000)
    said, _basis = page(store, ledger, tmp_path, host)
    assert ", $250.00 less. $100.00 of that is still open." in said, said


# ------------------------------------------------------------------------------------------------------------ a lowered visit
LOWERED = dict(category="downcoding", signal="DOWNCODE_SVC06", carc="186", title="Paid at a lower level", usual=13000, payer=ANT)


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("paid,share", [(9000, ""), (7000, " (the patient's part included)")], ids=["all of it paid", "a copay beside it"])
def test_a_lowered_visit_names_both_prices(store, ledger, tmp_path, host, paid, share):
    """The sentence gave what was paid and a difference counted from what was allowed; the words under the amount named the lower code's price."""
    short_payment(store, **LOWERED, code="99213", original="99214", allowed=9000, paid=paid)
    said, basis = page(store, ledger, tmp_path, host)
    assert ("Paid at a lower level: 99214 was billed, and Anthem / BCBS allowed $90.00 for 99213 against its usual $130.00 for 99214 (row "
            in said) and "), $40.00 less." in said, said
    assert basis == f"RemitWatch's estimate: the payer's usual rate for 99214 less what it allowed for 99213{share}", basis


@pytest.mark.parametrize("host", HOSTS)
def test_a_lowered_visit_all_on_the_deductible_was_not_paid(store, ledger, tmp_path, host):
    short_payment(store, **LOWERED, code="99203", billed="99204", allowed=9000, paid=0, reasons=[("CO", "45", 81000), ("PR", "1", 9000)])
    said, _basis = page(store, ledger, tmp_path, host)
    assert ("Allowed at a lower level, all of it on the patient's deductible: 99204 was billed, and Anthem / BCBS allowed $90.00 for 99203 against its "
            "usual $130.00 for 99204 (row ") in said and "), $40.00 less, and paid $0." in said, said


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("short,left", [(13000, ""), (3000, " $30.00 of that is still open.")], ids=["the whole visit", "the share another insurer left"])
def test_a_visit_answered_as_another_code_and_not_paid_says_so(store, ledger, tmp_path, host, short, left):
    short_payment(store, **dict(LOWERED, signal="CODE_CHANGED", carc="97"), code="96910", original="99214", allowed=0, paid=0, reasons=[("CO", "97", 90000)],
                  short=short)
    said, basis = page(store, ledger, tmp_path, host)
    assert "Not paid: 99214 was billed, and Anthem / BCBS answered it as 96910 and paid nothing (row " in said, said
    assert f"). Its usual price for 99214 is $130.00.{left}" in said and "Paid at a lower level" not in said and "($0)" not in said, said
    assert "for 99214" in basis and "96910" not in basis, basis


@pytest.mark.parametrize("host", HOSTS)
def test_a_visit_refused_for_its_level_is_not_paid_short(store, ledger, tmp_path, host):
    short_payment(store, **dict(LOWERED, signal="DOWNCODE_LEVEL_DENIED", carc="150"), code="99214", allowed=0, paid=0, reasons=[("CO", "150", 90000)])
    said, _basis = page(store, ledger, tmp_path, host)
    assert "Not paid: Anthem / BCBS refused 99214 for its level (CO-150) and paid nothing (row " in said, said
    assert "). Its usual price for 99214 is $130.00." in said and "Paid short" not in said and "allowed $0" not in said, said


def only_in_ema(store, ledger, tmp_path, *, paid: int, patient: int, short: int) -> None:
    """A 99204 whose usual price is $130.00, lowered (CO-186) by a payer whose remittance is not on file: what EMA shows paid and left."""
    link, on = F.link_no(1), D.fromisoformat(dd(25))
    made = {"line_worth": [13000], "line_paid_with": [paid], "line_patient_part": [patient], "line_expected": [short]} if paid + patient else {}
    item(store, signal="EMA_DENIED", category="downcoding", carc="186", rarc=None, actionable="appeal", title="Denied in EMA", procedure_code="99204",
         billed_code="99204", charge_cents=21000, allowed_cents=None, paid_cents=None, expected_cents=13000, shortfall_cents=short, payment_date=dd(25),
         service_date=dd(0), appeal_deadline=dd(400), deadline_basis="the plan's window to dispute", ema_link=link, line_key=None, claim_key=None,
         transaction_key=None, evidence={"lines": [["99204", dd(0)]], "ema_link": link, "reason_class": "level", "source": "ema", **made}, **ANT)
    cut = 210 - (paid + patient) // 100
    load(store, ledger, tmp_path, [charge(link, cpt="99204", amount=210), pay(link, "PAPER-1", paid // 100, cpt="99204", posted=on),
                                   adj(link, "CO-186", cut, cpt="99204", contractual=True, posted=on), later()])


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("paid,patient,says", [
    (2000, 7000, "$20.00 paid and $70.00 left to the patient"), (9000, 0, "$90.00 paid"), (0, 9000, "$90.00 left to the patient")],
    ids=["a copay", "no share", "all of it the patient's"])
def test_a_visit_only_ema_shows_lowered_says_what_it_shows(store, ledger, tmp_path, host, paid, patient, says):
    """No remittance on file: "allowed $0 against its usual $130.00, $40.00 less" is no sum, and a biller can check what EMA shows."""
    only_in_ema(store, ledger, tmp_path, paid=paid, patient=patient, short=4000)
    said, basis = page(store, ledger, tmp_path, host)
    assert said.startswith(f"Paid at a lower level: Anthem / BCBS lowered 99204 (CO-186). EMA shows {says}, against its usual $130.00: $40.00 less. Its "
                           "remittance is not on file."), said
    assert " ," not in said and "allowed $0" not in said, said
    assert basis == f"RemitWatch's estimate: the payer's usual rate for 99204 less what EMA shows ({says})", basis


@pytest.mark.parametrize("host", HOSTS)
def test_a_visit_only_ema_shows_refused_for_its_level_is_not_paid_short(store, ledger, tmp_path, host):
    only_in_ema(store, ledger, tmp_path, paid=0, patient=0, short=13000)
    said, _basis = page(store, ledger, tmp_path, host)
    assert said.startswith("Not paid: Anthem / BCBS refused 99204 for its level (CO-186), by what EMA shows; its remittance is not on file. Its usual price for "
                           "99204 is $130.00."), said


@pytest.mark.parametrize("host", HOSTS)
def test_one_request_for_many_services_names_the_two_price_lists(store, ledger, tmp_path, host):
    item(store, signal="OLD_FEE_SCHEDULE", category="underpayment", carc=None, carc_group=None, rarc=None, actionable="appeal", title="Paid on the old schedule",
         procedure_code=None, billed_code=None, charge_cents=None, allowed_cents=None, paid_cents=None, expected_cents=90000, shortfall_cents=4500,
         payment_date=None, service_date=None, appeal_deadline=dd(400), deadline_basis="the first of the claims' windows", line_key=None, claim_key=None,
         transaction_key=None, patient_control_number=None,
         evidence={"year": "2026", "previous_year": "2025", "lines": 14, "lines_open": 12, "gap_live_cents": 4500, "codes": {"17000": 12}}, **HUM)
    said, _basis = page(store, ledger, tmp_path, host)
    assert said.startswith(f"Paid at last year's prices: {GRP} paid 12 services of 2026 at its 2025 prices, $45.00 less than its 2026 prices bring."), said
    assert "None" not in said and " ," not in said, said


# -------------------------------------------------------------------------------- a patient who is never billed for a share of it
def test_a_beneficiarys_short_visit_says_why_less_than_the_difference_counts_and_is_never_cut_twice(tmp_path, kind):  # noqa: F811
    """Answered as a 99213 ($80.00) in place of a 99214 ($118.00): $38.00 less, and the plan's own part of that is $29.79. The page decided
    the item again from its own size, and took the plan's part of the plan's part."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "99213", "150.00", "80.00", cfi="16") + clean(200, 30, "99214", "200.00", "118.00", cfi="16"), "20260301", **HUMANA)
    line = "SVC*HC:99213*200.00*62.72**1*HC:99214~DTM*472*20260401~CAS*CO*45*120.00**253*1.28~CAS*PR*2*16.00~AMT*B6*80.00~LQ*HE*N782~"
    w.remit([bill(902, 1, line, "200.00", "62.72", cfi="16", pr="16.00")], "20260415", **HUMANA)
    w.run(DAY)
    f = w.one("category = 'downcoding'")
    assert f["shortfall_cents"] == 2979 and f["ev"][states.QMB_PART] == {"size_before_cents": 3800}, (f["shortfall_cents"], f["ev"])
    item_ = dict(w.store.conn.execute("SELECT * FROM findings WHERE finding_id = ?", (f["finding_id"],)).fetchone())
    assert states.state_of(w.store.conn, item_, today=DAY)["size_cents"] == 2979
    out = story.explain(w.store.conn, f["finding_id"], today=DAY)
    out = out.get("explain") or out
    said, nxt = out["verdict"]["sentence"], out["next_step"]
    assert "allowed $80.00 for 99213 against its usual $118.00 for 99214 (row " in said and "), $38.00 less. The patient is a Qualified Medicare Beneficiary" in said, said
    assert "cannot be billed for a share of it, so only Humana Medicare Advantage's own part counts: $29.79." in said, said
    assert nxt["expected_cents"] == 2979 and nxt["expected_basis"].startswith("the payer's own part of what is missing"), nxt["expected_basis"]
    w.store.close()


# --------------------------------------------------------------------------------------------- a line cut in part as bundled
def test_a_cut_in_part_says_what_is_still_missing_of_it():
    f = {"signal": part_cut.SIGNAL, "category": "underpayment", "procedure_code": "17312", "allowed_cents": 40000, "expected_cents": 50000, "shortfall_cents": 9000, "carc": "236",
         "payer_group": "Medicare KY (CGS J15)", "payer_name": "KY MEDICARE TEST", "payer_kind": "medicare", "service_date": dd(0),
         "evidence": json.dumps({"part_cut": {"cents": 10100, "carc": "236", "price": 50100, "withheld": 100},
                                 "rest_missing": {"size_before_cents": 10000, "left_cents": 9000}})}
    def says(x):
        return part_cut.head(x, states.usd, "(row 3)", story._sum_words(x, "Medicare KY (CGS J15)"))
    assert ("allowed $400.00 for 17312 where $500.00 was due (row 3), $100.00 less. With what others paid on the service since, $90.00 of that is still "
            "missing. It looks like a normal write-down") in says(f), says(f)
    assert "$500.00 was due (row 3), $100.00 less. It looks like" in says(dict(f, shortfall_cents=10000))


# -------------------------------------------------------------------------------------- one full stop after a remark in brackets
@pytest.mark.parametrize("said,ends", [
    ("Send it by May 1, 2026. (That limit is not confirmed for Testcare Health: check it with them.)", "check it with them)"),
    ("Send it by May 1, 2026.", "by May 1, 2026"), ("Send it", "Send it"), ("", "")])
def test_a_text_as_the_end_of_another_keeps_no_stop_of_its_own(said, ends):
    got = states.unstopped(said)
    assert got.endswith(ends) and not got.endswith((".", ".)")), got


@pytest.mark.parametrize("host", HOSTS)
def test_the_step_after_an_unread_note_ends_with_one_full_stop(store, ledger, tmp_path, host):
    """Five pages read "check it with them.)." where the step of a claim that never reached its payer follows the note's."""
    f = {"signal": "NO_ANSWER", "category": "denial", "payer_group": "Testcare Health", "payer_name": "TESTCARE HEALTH", "payer_kind": "commercial",
         "service_date": dd(0), "procedure_code": "99213",
         "evidence": json.dumps({"ema_status": "Invalid", "never_reached": True, "codes": ["99213"], "lines": [["99213", dd(0), 21000]]})}
    said = unanswered.own_work(f, dd(90), dd(40))
    assert "not confirmed" in said and said.endswith("check it with them)"), said


# ------------------------------------------------------------------------------------ the money EMA shows on a refused line
def verdict(store) -> str:
    return story.explain(store.conn, "F1", today="2026-05-03")["verdict"]["sentence"]


def test_a_refused_line_beside_a_paid_one_of_its_code_says_whose_money_ema_shows(store, ledger, tmp_path):
    """EMA keeps one line for a claim's code and day. A page said "closed with no payment on it" of a line EMA shows $80.00 on."""
    tk = _two_lesions(store)
    _denied_item(store, tk)
    load(store, ledger, tmp_path, [charge(LINK, cpt=CODE, amount=400), pay(LINK, F.check_no(1), 80, cpt=CODE),
                                   adj(LINK, "CO-45", 120, cpt=CODE, contractual=True), adj(LINK, "CO-16", 200, cpt=CODE), later()])
    said = verdict(store)
    assert f"The $80.00 EMA shows on it paid the other {CODE} of that day, not this one." in said, said
    assert "no payment on it" not in said and "paid nothing for it" not in said or "Anthem / BCBS paid nothing" in said, said


def test_ema_posting_the_refusal_under_another_code_puts_no_word_in_the_payers_mouth(store, ledger, tmp_path):
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28", claims=[{"pcn": F.claim_id(1), "pccn": "PCN-A", "received": "2026-03-05",
        "lines": [ln(CODE, 200, 0, [("CO", "119", 200)], lcn="1")]}])
    _denied_item(store, tk, signal="DENIED_FREQUENCY", carc="119")
    load(store, ledger, tmp_path, [charge(LINK, cpt=CODE, amount=200), pay(LINK, F.check_no(1), 0, cpt=CODE), adj(LINK, "CO-97", 200, cpt=CODE), later()])
    said = verdict(store)
    assert "wrote off the denial (CO-119, CO-97, $200.00)" in said, said           # (what EMA did, under its own code)
    store.conn.execute("UPDATE ema_lines SET balance = 20000, noncontractual = 0, contractual = 0")
    store.conn.execute("UPDATE ema_line_reasons SET noncontractual = 0, contractual = 0")
    store.conn.commit()
    said = verdict(store)
    assert "answered CO-119 (row" in said and "CO-97" not in said, said


def test_money_posted_on_the_wrong_line_is_named(store, ledger, tmp_path):
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28", claims=[{"pcn": F.claim_id(1), "pccn": "PCN-A", "received": "2026-03-05",
        "lines": [ln(CODE, 200, 0, [("CO", "16", 200)], lcn="1"), ln("88305", 150, 60, [("CO", "45", 90)], lcn="2")]}])
    _denied_item(store, tk)
    load(store, ledger, tmp_path, [charge(LINK, cpt=CODE, amount=200), pay(LINK, F.check_no(1), 60, cpt=CODE),
                                   adj(LINK, "CO-45", 140, cpt=CODE, contractual=True), later()])
    said = verdict(store)
    assert "The $60.00 EMA shows on it is from Anthem / BCBS's check on Mar 28, 2026, which paid nothing on this service: move it to its own line in EMA." in said, said
    assert "no payment on it" not in said, said


def test_what_the_first_payer_paid_is_named_beside_the_second_ones_refusal(store, ledger, tmp_path):
    _share_refused(store, ledger, tmp_path, named=F.PAYERS["medicare"])
    said = verdict(store)
    assert "paid its $140.00 as first payer, and this is the part it left." in said, said
    assert "; the payer paid nothing" not in said and "no payment on it" not in said, said


def test_a_payer_that_paid_part_of_the_line_did_not_pay_nothing(store, ledger, tmp_path):
    """The second payer paid $5.00 of the $40.00 it was left and refused the rest: the page said "the payer paid nothing"."""
    gap = "Test Medigap Life"
    item(store, signal="EMA_DENIED", carc="274", actionable="appeal", title="Denied in EMA", procedure_code=CODE, billed_code=CODE, charge_cents=20000,
         expected_cents=3500, shortfall_cents=3500, payment_date="2026-03-19", ema_link=LINK, payer_name=gap, payer_group="Medicare Supplement carriers",
         payer_kind="supplement", evidence={"lines": [[CODE, SVC.isoformat()]], "ema_link": LINK, "source": "ema", "first_denial_posted": "2026-03-19",
                                            "expected_basis": ["the balance left by the payer before it"], "line_worth": [4000], "line_paid_with": [500],
                                            "line_expected": [3500]})
    both = {"primary": F.PAYERS["medicare"], "secondary": gap}
    load(store, ledger, tmp_path, [charge(LINK, cpt=CODE, amount=200, payer=F.PAYERS["medicare"], **both),
                                   pay(LINK, "MCR0001", 140, cpt=CODE, posted=D(2026, 3, 12), payer=F.PAYERS["medicare"], **both),
                                   adj(LINK, "CO-253", 20, cpt=CODE, contractual=True, posted=D(2026, 3, 12), payer=F.PAYERS["medicare"], **both),
                                   pay(LINK, "GAP0001", 5, cpt=CODE, posted=D(2026, 3, 19), payer=gap, **both),
                                   adj(LINK, "OA-274", 35, cpt=CODE, posted=D(2026, 3, 19), payer=gap, **both), later()])
    said = verdict(store)
    assert "paid $5.00 of it on Mar 19, 2026" in said and "paid its $140.00 as first payer, and this is the part it left" in said, said
    assert "paid nothing" not in said, said


@pytest.mark.parametrize("carc,signal", [("50", "DENIED_MEDICAL_NECESSITY"), ("16", "DENIED_MISSING_INFO")], ids=["a refusal", "asked for something"])
def test_a_payment_taken_back_since_is_no_line_the_payer_paid_nothing_on(store, ledger, tmp_path, carc, signal):
    """EMA wrote the line off the day the refusal posted. The payer had paid it and took the money back: the page said it "paid nothing"."""
    remit(store, trace=F.check_no(1), paid_on="2026-03-12", claims=[{"pcn": F.claim_id(1), "pccn": "PCN-A", "received": "2026-03-05",
          "lines": [ln(CODE, 200, 90, [("CO", "45", 110)], lcn="1")]}])
    tk = remit(store, trace=F.check_no(2), paid_on="2026-04-10", claims=[
        {"pcn": F.claim_id(1), "status": "22", "pccn": "PCN-A", "received": "2026-03-05", "lines": [ln(CODE, -200, -90, [("CO", "45", -110)], lcn="1")]},
        {"pcn": F.claim_id(1), "pccn": "PCN-B", "received": "2026-03-05", "lines": [ln(CODE, 200, 0, [("CO", carc, 200)], lcn="1")]}])
    _denied_item(store, tk, i=1, payment_date="2026-04-10", signal=signal, carc=carc)
    load(store, ledger, tmp_path, [charge(LINK, cpt=CODE, amount=200), pay(LINK, F.check_no(1), 90, cpt=CODE, posted=D(2026, 3, 14)),
                                   adj(LINK, "CO-45", 110, cpt=CODE, contractual=True, posted=D(2026, 3, 14)),
                                   pay(LINK, F.check_no(1), -90, cpt=CODE, posted=D(2026, 4, 12)), pay(LINK, F.check_no(2), 0, cpt=CODE, posted=D(2026, 4, 12)),
                                   adj(LINK, f"CO-{carc}", 90, cpt=CODE, posted=D(2026, 4, 12)), later()])
    said = verdict(store)
    assert said.startswith("Paid, then taken back: Anthem / BCBS paid 11402 ") and "paid nothing" not in said, said


def _paid_only_in_ema(store, ledger, tmp_path, *, off: str, named: bool) -> str:
    """EMA shows a payment and its takeback, from a check no remittance on file carries; `named`: the refusal's remittance recoups it by name."""
    tk = remit(store, trace=F.check_no(2), paid_on="2026-04-10", plb=[("WO", f"PCN-B {F.claim_id(1)}", 90)] if named else (), claims=[
        {"pcn": F.claim_id(1), "pccn": "PCN-B", "received": "2026-03-05", "lines": [ln(CODE, 200, 0, [("CO", "97", 200)], lcn="1")]},
        {"pcn": F.claim_id(5), "pccn": "PCN-Z", "received": "2026-03-20", "lines": [ln("99213", 150, 100, [("CO", "45", 50)], lcn="1")]}])
    _denied_item(store, tk, signal="PROCEDURE_BUNDLED", category="bundling", carc="97", payment_date="2026-04-10")
    load(store, ledger, tmp_path, [charge(LINK, cpt=CODE, amount=200), pay(LINK, "NOERA07", 90, cpt=CODE, posted=D(2026, 3, 14)),
                                   adj(LINK, "CO-45", 110, cpt=CODE, contractual=True, posted=D(2026, 3, 14)),
                                   pay(LINK, F.check_no(2), -90, cpt=CODE, posted=D(2026, 4, 10)),
                                   adj(LINK, off, 90, cpt=CODE, contractual=off == "CO-45", posted=D(2026, 4, 10)), later()])
    return verdict(store)


@pytest.mark.parametrize("off", ["CO-45", "CO-97"])
def test_a_payment_and_its_takeback_that_only_ema_shows_are_no_line_paid_nothing(store, ledger, tmp_path, off):
    said = _paid_only_in_ema(store, ledger, tmp_path, off=off, named=True)
    assert "paid $90.00 on Mar 14, 2026 and took it back on Apr 10, 2026" in said, said
    assert "paid nothing" not in said and "no payment on it" not in said, said


@pytest.mark.parametrize("off", ["CO-45", "CO-97"])
def test_a_posting_taken_off_again_is_named_and_nobody_is_said_to_have_paid(store, ledger, tmp_path, off):
    """No remittance says whether the payer paid and took it back, or somebody corrected an entry: the page says what EMA shows, no more."""
    said = _paid_only_in_ema(store, ledger, tmp_path, off=off, named=False)
    assert "EMA shows $90.00 from insurance on it, taken off again since." in said and "took it back" not in said, said


def test_a_claim_taken_back_without_a_reason_has_no_empty_brackets(store, ledger, tmp_path):
    remit(store, trace=F.check_no(1), paid_on="2026-03-12", claims=[{"pcn": F.claim_id(1), "pccn": "PCN-A", "received": "2026-03-05",
          "lines": [ln(CODE, 200, 90, [("CO", "45", 110)], lcn="1")]}])
    tk = remit(store, trace=F.check_no(2), paid_on="2026-04-10", claims=[
        {"pcn": F.claim_id(1), "status": "22", "pccn": "PCN-A", "received": "2026-03-05", "lines": [ln(CODE, -200, -90, [("CO", "45", -110)], lcn="1")]},
        {"pcn": F.claim_id(1), "status": "4", "pccn": "PCN-B", "received": "2026-03-05", "lines": [ln(CODE, 200, 0, [("CO", "45", 200)], lcn="1")]}])
    _denied_item(store, tk, i=1, payment_date="2026-04-10", signal="CLAIM_DENIED_UNPAID", carc=None, line_key=None, procedure_code=None, billed_code=None,
                 evidence={"unpaid": [[CODE, SVC.isoformat()]], "codes": [CODE]})
    load(store, ledger, tmp_path, [charge(LINK, cpt=CODE, amount=200), later()])
    said = verdict(store)
    assert "took the payment back" in said and "the denial" not in said and "()" not in said, said


def test_a_line_nobody_paid_still_says_so(store, ledger, tmp_path):
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28", claims=[{"pcn": F.claim_id(1), "pccn": "PCN-A", "received": "2026-03-05",
        "lines": [ln(CODE, 200, 0, [("CO", "50", 200)], lcn="1")]}])
    _denied_item(store, tk, signal="DENIED_MEDICAL_NECESSITY", carc="50")
    load(store, ledger, tmp_path, [charge(LINK, cpt=CODE, amount=200), pay(LINK, F.check_no(1), 0, cpt=CODE), adj(LINK, "CO-50", 200, cpt=CODE), later()])
    said = verdict(store)
    assert "paid nothing" in said and "EMA shows on it" not in said and "from insurance on it" not in said, said


def test_a_second_payer_that_answered_another_code_is_asked_for_the_share(store, ledger, tmp_path):
    """The service's price is no amount to name where the first payer paid all but $24.00 of it."""
    short_payment(store, category="downcoding", signal="CODE_CHANGED", carc="97", title="Answered as another code", usual=2400, allowed=0, paid=0, payer=ANT,
                  code="96910", original="99214", reasons=[("CO", "97", 90000)], short=2400)
    both, svc = {"primary": F.PAYERS["medicare"], "secondary": F.PAYERS["bcbs"]}, D.fromisoformat(dd(0))
    first = {**both, "payer": F.PAYERS["medicare"], "cpt": "99214", "svc": svc, "posted": D.fromisoformat(dd(9))}
    load(store, ledger, tmp_path, [charge(LINK, cpt="99214", amount=900, svc=svc, payer=F.PAYERS["medicare"], **both), pay(LINK, "MCR0001", 96, **first),
                                   adj(LINK, "CO-45", 780, contractual=True, **first), later()])
    said = verdict(store)
    assert said.startswith("Not paid: 99214 was billed, and Anthem / BCBS answered it as 96910 and paid nothing (row "), said
    assert "). $24.00 is asked for: Medicare Test Region paid its $96.00 as first payer, and this is the part it left." in said and "usual price" not in said, said
