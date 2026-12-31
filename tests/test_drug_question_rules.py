"""The rules of the question on drugs billed at a token charge (remitwatch/token_drug.py), one condition at a time.

The tests beside this one follow whole claims through the lists and the pages. Taking the module's conditions out one by one on Dec 28, 2026
showed 31 that no test noticed. Each has a test here: a run where the store has to bring the condition about, the function alone where the
condition is a single line of it.

Every claim, person, drug code, payer's answer and amount here is invented."""
from __future__ import annotations

from collections import defaultdict
from types import SimpleNamespace

import pytest

from remitwatch import detect, token_drug as T
from tests.test_837_sends import _remits, clm837, send
from tests.test_a_dose_sent_again_at_its_price import WORTH, corrected, on_the_lists, refused
from tests.test_a_drug_at_a_token_charge_and_at_its_price import (  # noqa: F401
    DRUG, HUM, KINDS, KYM, MEDICARE, OTHER_DRUG, PRICE, SECOND, TODAY, TOKEN, _no_step_fails_quietly, _site, _store, answer, clp, ev, hosts, line, of,
    pcn, practice_day, prices, questions, usd)
from tests.test_states import _env, ledger  # noqa: F401  (fixtures, as the suite imports them)

DAY = "2026-09-10"


def look(s, today: str = TODAY, run_id: str = "r1"):
    """One analysis: the detector, which keeps what it read, and the items on the lists."""
    det = detect.Detector(s, run_id=run_id, today=today)
    det.run()
    return det, {r["finding_id"]: dict(r) for r in s.query("SELECT * FROM findings WHERE COALESCE(stale,0)=0")}


def the_line(det, claim: str, cents: int) -> dict:
    got, = [l for l in det.lines if (l["patient_control_number"], l["charge_cents"], l["procedure_code"]) == (claim, cents, DRUG)]
    return got


# ------------------------------------------------------------------------------------------------- what is a dose at a token charge
def test_a_charge_that_could_be_either_is_neither():
    """80 cents of a drug at $5.00 a unit that went out in up to 200 units: 80 units at a cent each, or a part of one unit's price."""
    scale = T.Scale(most=200, each=500.0, dose=500)
    assert (scale.says(40, None), scale.says(80, None), scale.says(600, None)) == (True, None, False)
    assert (scale.says(80, 80), scale.says(80, 1)) == (True, False)


@pytest.mark.parametrize("kind", KINDS)
def test_a_charge_nobody_can_read_is_counted_and_moves_no_price(tmp_path, kind):
    s = _store(tmp_path, kind)
    bare = lambda n, cents, paid, day: _remits(s, tmp_path, [clp(        # noqa: E731  (a payer that names no units)
        pcn(n), f"W{n:05d}00", f"SVC*HC:{OTHER_DRUG}*{usd(cents)}*{usd(paid)}~DTM*472*{day}~" + (f"CAS*CO*45*{usd(cents - paid)}~" if cents > paid else ""),
        dos=day, charge=usd(cents), paid=usd(paid))], "20260620", **SECOND)
    for n in (30, 31, 32):
        answer(s, tmp_path, n, 500, 300, "2026-06-20", dos=f"2026-05-{n - 20}", code=OTHER_DRUG)
    answer(s, tmp_path, 33, 100_000, 60_000, "2026-06-20", dos="2026-05-20", units=200, code=OTHER_DRUG)
    answer(s, tmp_path, 34, 1, 1, "2026-09-28", dos=DAY, code=OTHER_DRUG)
    bare(35, 80, 50, "20260515")
    det, rows = look(s)
    assert det.ema_counts[T.UNREAD] == 1
    e = ev(of(rows, code=OTHER_DRUG))
    assert (e["doses"], e["price_cents"], e["price_doses"]) == (1, 300, 3), e
    s.close()


def test_the_units_of_emas_charge_count_where_nothing_else_names_them():
    l = {"patient_control_number": pcn(4), "service_date": DAY, "procedure_code": DRUG, "charge_cents": 150, "payer_group": MEDICARE}
    det = SimpleNamespace(bill_units={(pcn(4), DAY, DRUG): {150: 150, 4_000: 2}}, billed_units_of=lambda _l: 1)
    assert T._units(det, l, {}, set()) == 150.0
    assert T._units(det, dict(l, charge_cents=99), {}, set()) is None


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("what", ["a void", "an estimate"])
def test_an_answer_to_a_void_and_an_estimate_are_no_doses(tmp_path, kind, what):
    """The practice took the claim back (frequency 8), or only asked what the payer would pay (status 25): nobody is billed a dollar for a drug."""
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    asked = clp(pcn(4), "W0000400", line(TOKEN, 0, dos=DAY), status="25" if what == "an estimate" else "1", cfi="MB", dos=DAY.replace("-", ""),
                charge="1.00", paid="0.00")
    _remits(s, tmp_path, [asked if what == "an estimate" else asked.replace("*11~NM1", "*11*8~NM1", 1)], "20260928", **KYM)
    assert not questions(look(s)[1])
    s.close()


# --------------------------------------------------------------------------------------------------------------- one dose or two
@pytest.mark.parametrize("kind", KINDS)
def test_an_answer_delivered_twice_is_one_dose_and_its_cents_count_once(tmp_path, kind):
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    for _ in range(2):
        answer(s, tmp_path, 5, TOKEN, 80, "2026-09-28", dos=DAY)
    det, rows = look(s)
    assert len(det.answer_copies) == 1
    f = of(rows)
    assert (ev(f)["doses"], ev(f)["claims"], len(ev(f)["line_keys"])) == (1, [[pcn(5), DAY, WORTH, "2027-09-28"]], 1), ev(f)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_two_bills_one_payer_paid_are_two_doses(tmp_path, kind):
    """The same patient and day on two bills, each paid 80 cents by Medicare: two doses. A bill Medicare paid nothing on is the other's dose."""
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    for n in (5, 15):
        answer(s, tmp_path, n, TOKEN, 80, "2026-09-28", dos=DAY, member="W0000500")
    e = ev(of(look(s)[1]))
    assert (e["doses"], [c[0] for c in e["claims"]]) == (2, [pcn(5), pcn(15)]), e
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_two_people_of_one_member_number_have_a_dose_each(tmp_path, kind):
    """A family plan writes one number for all of its members. The other one's dose at the price, on the same day, corrects nothing of this one."""
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    answer(s, tmp_path, 5, TOKEN, 80, "2026-09-28", dos=DAY, member="W0000500")
    _remits(s, tmp_path, [clp(pcn(15), "W0000500", line(PRICE, 960_000, dos=DAY), cfi="MB", dos=DAY.replace("-", ""), charge=usd(PRICE), paid=usd(960_000))
                          .replace("SAMPLE*PAT*", "SAMPLE*SAM*")], "20260928", **KYM)
    e = ev(of(look(s)[1]))
    assert (e["doses"], [c[0] for c in e["claims"]]) == (1, [pcn(5)]), e
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_doses_last_day_is_that_of_the_bill_it_is_asked_about(tmp_path, kind):
    """Medicare refused the dose on one bill in March and paid the 80 cents on another in September: the year to reopen that one runs from September."""
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    answer(s, tmp_path, 5, TOKEN, 0, "2026-03-20", dos="2026-03-02", member="W0000500")
    answer(s, tmp_path, 15, TOKEN, 80, "2026-09-28", dos="2026-03-02", member="W0000500")
    assert ev(of(look(s)[1]))["claims"] == [[pcn(15), "2026-03-02", WORTH, "2027-09-28"]]
    s.close()


# ------------------------------------------------------------------------------------------------------ the first payer's newest answer
def _answers(*rows: tuple) -> tuple:
    """(a detector that knows what stands, the drug's code, its lines) for rows of (key, status, day, standing cents, at the token charge)."""
    lines = [{"line_key": k, "claim_status_code": st, "payment_date": day} for k, st, day, _p, _t in rows]
    return (SimpleNamespace(standing={k: p for k, _s, _d, p, _t in rows}), T._Code(lines, {}, T.Scale(1, None, PRICE), {k: t for k, _s, _d, _p, t in rows}), lines)


def test_the_newest_answer_is_one_the_payer_gave_as_the_first_payer():
    """Status 23: not our claim, sent on to another payer."""
    det, c, lines = _answers(("a", "1", "2026-03-20", 80, True), ("b", "23", "2026-04-20", 0, True))
    assert T._newest(det, c, lines)["line_key"] == "a"


def test_of_one_days_answers_the_one_whose_payment_stands_is_read():
    det, c, lines = _answers(("a", "1", "2026-03-20", 80, True), ("b", "1", "2026-03-20", 0, True))
    assert T._newest(det, c, lines)["line_key"] == "a"
    det, c, lines = _answers(("a", "1", "2026-03-20", 80, True), ("b", "1", "2026-03-21", 0, True))
    assert T._newest(det, c, lines)["line_key"] == "b"


# --------------------------------------------------------------------------------------- what a refused claim at the price is worth
@pytest.mark.parametrize("kind", KINDS)
def test_a_copy_refused_after_the_dose_was_paid_at_its_price_is_worth_nothing_more(tmp_path, kind):
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    answer(s, tmp_path, 5, TOKEN, 80, "2026-09-28", dos=DAY)
    answer(s, tmp_path, 5, PRICE, 960_000, "2026-10-20", dos=DAY, claim="C024", left=240_000)
    answer(s, tmp_path, 5, PRICE, 0, "2026-11-10", dos=DAY, claim="C031", remark="M51")
    det, _rows = look(s)
    assert T.corrected(det, the_line(det, pcn(5, "C031"), PRICE)) is None
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_refused_claim_is_a_correction_only_of_an_earlier_one(tmp_path, kind):
    """Three doses. 5 went out at the token charge and then at the price: the refusal is worth a dose. 6 went out at the price first and at the
    token charge after that. 7 carries the part thrown away for a cent on its own claim. Neither of these two corrected anything."""
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    answer(s, tmp_path, 5, TOKEN, 80, "2026-09-28", dos=DAY)
    answer(s, tmp_path, 5, PRICE, 0, "2026-11-10", dos=DAY, claim="C024", remark="M51")
    answer(s, tmp_path, 6, PRICE, 0, "2026-09-28", dos="2026-09-11", remark="M51")
    answer(s, tmp_path, 6, TOKEN, 80, "2026-11-10", dos="2026-09-11", claim="C024")
    answer(s, tmp_path, 7, PRICE, 0, "2026-09-28", dos="2026-09-12", remark="M51", extra=line(1, 0, dos="2026-09-12", mods="JW"))
    det, _rows = look(s)
    assert T.corrected(det, the_line(det, pcn(5, "C024"), PRICE))[0] == WORTH
    assert [T.corrected(det, the_line(det, pcn(n), PRICE)) for n in (6, 7)] == [None, None]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("reason, signal", [("197", "DENIED_AUTH"), ("50", "DENIED_MEDICAL_NECESSITY")])
def test_a_refused_correction_is_not_closed_by_the_cents_of_the_claim_it_replaces(tmp_path, kind, reason, signal):
    """The payer's answer names the claim as a replacement (frequency 7). It paid 80 cents on the first one: that pays nothing of this one."""
    s = corrected(tmp_path, kind, refused(reason).replace("*11~NM1", "*11*7~NM1", 1))
    _det, rows = look(s)
    assert on_the_lists(rows) == [(signal, "work_now", WORTH)], on_the_lists(rows)
    s.close()


# ----------------------------------------------------------------------------------------------------------------- where a dose stands
def _dose(scale: T.Scale, *small: str, sends: dict) -> tuple:
    """A dose Medicare paid at the token charge, on the lines `small`, and its claim files {day sent: [(cents, units)]}."""
    lines = [{"line_key": k, "claim_key": "c", "claim_status_code": "1", "payment_date": "2026-09-28", "charge_cents": TOKEN, "paid_cents": 80, "payer_group": MEDICARE}
             for k in small]
    c = T._Code(lines, {k: 1.0 for k in small}, scale, {k: True for k in small})
    d = {"day": DAY, "lines": lines, "first": lines, "line": lines[-1], "real": [], "small": lines, "paid": None, "bills": {"CB0000005"}, "people": set()}
    det = SimpleNamespace(adj={}, rem={}, claim_rem={}, _token_whole=defaultdict(list), lines=lines, today="2026-10-20", ema_on=False,
                          _turnaround_days=lambda _g, paper=True: 14)
    sent = {(DRUG, "CB0000005", DAY): {(made, made): [{"cents": n, "units": u, "bill": "CB0000005"} for n, u in rows] for made, rows in sends.items()}}
    return d, T._stands(det, c, d, sent, DRUG)


def test_a_claim_sent_again_at_a_charge_that_could_be_either_waits_for_nothing():
    d, stands = _dose(T.Scale(200, 500.0, 500), "a", sends={"2026-10-10": [(80, None)]})
    assert (stands, "sent" in d) == ("asked", False)
    d, stands = _dose(T.Scale(200, 500.0, 500), "a", sends={"2026-10-10": [(500, 1)]})
    assert (stands, d["sent"]) == ("asked", ("2026-10-10", "2026-11-09", False))        # (at the price: the answer is awaited a month at least)


def test_a_dose_corrected_in_part_is_asked_about_for_the_rest():
    """Two syringes at $1.00 each. The claim went out again with one at its price and one at $1.00 still."""
    d, stands = _dose(T.Scale(1, float(PRICE), PRICE), "a", "b", sends={"2026-10-10": [(PRICE, 1), (TOKEN, 1)]})
    assert (stands, [l["line_key"] for l in d["small"]]) == ("asked", ["b"])


@pytest.mark.parametrize("kind", KINDS)
def test_a_dose_sent_at_the_price_and_then_at_the_token_charge_was_corrected_down(tmp_path, kind):
    """No answer to the first claim is on file: the claim files alone say that the practice changed the price to $1.00 itself."""
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    for cents, on in ((PRICE, "20260912"), (TOKEN, "20260920")):
        send(s, tmp_path, [clm837(pcn(5), [(DRUG, usd(cents), DAY.replace("-", ""))], payer=(KYM["payer"], KYM["payer_id"]))], on)
    answer(s, tmp_path, 5, TOKEN, 80, "2026-09-28", dos=DAY)
    assert not questions(look(s)[1])
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_refusal_of_another_service_on_the_bill_answers_no_dose(tmp_path, kind):
    """The dose went out again on Oct 10. On Nov 10 the payer refused the bill's visit, on its own claim: the drug's claim still has no answer."""
    s = corrected(tmp_path, kind, clp(pcn(5, "C031"), "W0000500", "SVC*HC:99213*150.00*0.00**1~DTM*472*20260810~CAS*CO*197*150.00~", cfi="16",
                                      dos="20260810", charge="150.00", paid="0.00"))
    f, = questions(look(s, today="2026-11-15")[1])
    assert ev(f)["sent"] and "refused" not in ev(f), ev(f)
    s.close()


# ------------------------------------------------------------------------------------------------------------------------- a refusal
@pytest.mark.parametrize("paid, adj, says", [
    ((0,), [("CO", "197", 100)], "CO-197"),
    ((0,), [("PR", "1", 100)], None),                                       # the patient's deductible took it all
    ((0,), [("CO", "45", 100)], None),                                      # the plan's write-down alone gives no reason
    ((0,), [("CO", "45", 90), ("CO", "197", 10)], "CO-197"),
    ((80, 0), [("CO", "197", 100)], None)])                                 # it paid on another line of the dose
def test_a_refusal_has_a_reason_of_its_own_and_no_payment(paid, adj, says):
    lines = [{"line_key": f"l{i}", "claim_key": "c", "paid_cents": p, "payment_date": "2026-09-28"} for i, p in enumerate(paid)]
    det = SimpleNamespace(adj={lines[-1]["line_key"]: adj}, rem={lines[-1]["line_key"]: ["N822"]}, claim_rem={})
    assert T._refusal(det, lines) == ((says, ["N822"], "2026-09-28", False) if says else None)


def test_an_answer_is_awaited_a_month_even_from_a_payer_that_takes_nine_days():
    det = SimpleNamespace(_turnaround_days=lambda _g, paper=True: 9, lines=[{"payment_date": "2026-12-01"}], ema_on=False, today="2026-10-20")
    assert T._due(det, MEDICARE, "2026-10-10") == ("2026-11-09", False)
    det._turnaround_days = lambda _g, paper=True: 45
    assert T._due(det, MEDICARE, "2026-10-10") == ("2026-11-24", False)


@pytest.mark.parametrize("kind", KINDS)
def test_doses_nobody_was_asked_about_in_time_are_counted(tmp_path, kind):
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    for n, dos in ((6, "2025-10-06"), (7, "2025-10-07")):
        answer(s, tmp_path, n, TOKEN, 80, "2025-10-24", dos=dos)
    det, rows = look(s)
    assert not questions(rows) and det.ema_counts[T.PAST] == 2
    s.close()


# --------------------------------------------------------------------------------------------------------------- what the owner reads
def asked(**more) -> dict:
    """The question as a run keeps it: two claims that Medicare can still reopen."""
    e = {"doses": 2, "open": 2, "token_cents": TOKEN, "units": 1, "price_cents": 1_200_000, "price_first_cents": 960_000, "price_second_cents": 240_000,
         "price_doses": 3, "price_from": "payer", "price_same_size": True, "charge_cents": PRICE,
         "claims": [[pcn(4), "2026-03-02", WORTH, "2027-03-20"], [pcn(5), DAY, WORTH, "2027-09-28"]]}
    return {"procedure_code": DRUG, "payer_group": MEDICARE, "payer_kind": "medicare", "evidence": {**e, **more}}


def test_the_second_payer_gets_its_claim_once_medicare_paid():
    says = "Once Medicare has paid, send the patient's second insurer, if there is one, its claim with the new remittance."
    assert says in T.step(asked(), TODAY)["steps"]
    assert says not in T.step(asked(price_first_cents=1_200_000, price_second_cents=0), TODAY)["steps"]


def test_claims_after_the_ones_listed_are_in_the_dollars():
    got = T.step(asked(doses=5, open=5, beyond={"n": 3, "cents": 3 * WORTH, "first": "2027-10-01", "last": "2027-11-01"}), TODAY)
    assert "The first 2 to close are listed here, and all of them would bring $59,996.00 more." in got["steps"][1] and got["open"] == 5, got
    assert "They are listed here, and would bring $23,998.40 more." in T.step(asked(), TODAY)["steps"][1]


@pytest.mark.parametrize("n, says", [(0, None), (1, "No paid dose is of the same size as 1 dose here: what it would bring is reckoned by the units given."),
                                     (2, "No paid dose is of the same size as 2 doses here: what they would bring is reckoned by the units given.")])
def test_a_dose_measured_by_the_unit_is_said(n, says):
    steps = [x for x in T.step(asked(by_units=n), TODAY)["steps"] if "same size" in x]
    assert steps == ([says] if says else [])


def test_a_refusal_whose_remark_names_the_missing_modifier_says_which_to_add():
    refused = [[pcn(4), "2026-03-02", "CO-16", ["N822"], "2026-03-20", False]]
    step, = [x for x in T.step(asked(refused=refused), TODAY)["steps"] if "refused" in x]
    assert "JZ on the drug where nothing of the vial was thrown away, else the part thrown away on a line of its own with JW" in step, step
    step, = [x for x in T.step(asked(refused=[[*refused[0][:3], ["M51"], *refused[0][4:]]]), TODAY)["steps"] if "refused" in x]
    assert "JZ" not in step, step


def test_the_rows_sentence_names_the_claims_that_went_out_and_need_work():
    late = [[pcn(5), DAY, "2026-10-01", "2026-11-01"]]
    more = "1 more claim went out again at the price and needs work: open the item."
    assert T.step(asked(sent=late), TODAY)["line"].endswith(more)
    assert more not in T.step(asked(), TODAY)["line"]


def test_a_claims_own_page_says_what_the_question_asks_for_on_it(tmp_path, monkeypatch, practice_day):  # noqa: F811
    db, fid = _site(tmp_path)
    for host, c in hosts(monkeypatch, db, tmp_path):
        if host == "serverless":            # (that site's copy holds the claims of single items alone)
            continue
        view = c.get("/api/claims/view", headers={"X-Claim": pcn(4)}).json()
        f, = [f for f in view["findings"] if f["finding_id"] == fid]
        assert (f["claim_cents"], f["claim_deadline"]) == (WORTH, "2027-03-20"), f
