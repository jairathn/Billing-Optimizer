"""The question on a drug billed at a token charge: the price is the one of the dose's own time, and money is counted only where a slip is likely.

On 31 Dec 2026 the page named the middle of three years' paid doses as the price to put on a claim: 10% too much, because Medicare sets a
drug's limit anew each calendar quarter and the practice's price moves with it. It also counted every dose at a dollar as money that would
come back, though 14 of the 15 were of patients who had never had the drug at its price: most likely the maker or a pharmacy supplied it.

Now each dose is measured by those paid at the price in its own quarter, or the nearest one, and the table names the price to bill for each
claim. The practice is asked two questions: about the doses of patients who had the drug at its price on another day (a slip is likely, and
the item counts what they would bring), and about those of patients who never did (the item counts no money and says what it could be).

Every claim, person, drug code, payer's answer and amount here is invented."""
from __future__ import annotations

import csv
import io
import json
import re
from types import SimpleNamespace

import pytest

from remitwatch import api_chat, ask_items, detect, token_drug as T
from remitwatch.detect import _fid
from tests.test_837_sends import _remits, clm837, send
from tests.test_a_dose_sent_again_at_its_price import WORTH, drawer, refused
from tests.test_a_drug_at_a_token_charge_and_at_its_price import (  # noqa: F401
    DRUG, HUM, KINDS, KYM, MEDICARE, PRICE, SECOND, SIGNAL, TODAY, TOKEN, _no_step_fails_quietly, _store, answer, bought, clock, clp, ev, hosts, line, of,
    patient, pcn, practice_day, prices, questions, run, said, usd, world)
from tests.test_drug_question_rules import look, the_line
from tests.test_states import _env, ledger  # noqa: F401  (fixtures, as the suite imports them)

HUMANA = "Humana Medicare Advantage"
NEVER = ("W0009100", "W0009200")            # two patients who never had the drug at its price


def quarters(s, tmp_path) -> None:
    """The practice's price and what a dose brings, quarter by quarter: both go down. Three doses in the last quarter of 2025."""
    bought(s, tmp_path, 1, 1_000_000, 250_000, "2025-05-06", "2025-05-24", charge=1_600_000)
    bought(s, tmp_path, 2, 900_000, 225_000, "2025-11-04", "2025-11-24", charge=1_450_000)
    bought(s, tmp_path, 3, 880_000, 220_000, "2025-11-18", "2025-12-08", charge=1_450_000)
    bought(s, tmp_path, 7, 860_000, 215_000, "2025-12-16", "2026-01-05", charge=1_450_000)
    bought(s, tmp_path, 8, 800_000, 200_000, "2026-02-03", "2026-02-23", charge=1_300_000)


def never(s, tmp_path) -> None:
    """Three doses at $1.00 of two patients who never had the drug at its price: two of the first one's, one of the other's."""
    for n, member, dos in ((21, NEVER[0], "2026-07-07"), (22, NEVER[0], "2026-08-04"), (23, NEVER[1], "2026-08-11")):
        answer(s, tmp_path, n, TOKEN, 80, "2026-08-28", dos=dos, member=member)


def facts(f: dict) -> list[list]:
    """What the item keeps of each claim beside its money and its day: [claim, day, the patient's number, the price to bill, the claim it is
    from, its day, the patient's other doses at the price, the last of them]."""
    return ev(f)["claim_facts"]


# ------------------------------------------------------------------------------------------------------------- the price of its quarter
@pytest.mark.parametrize("kind", KINDS)
def test_each_dose_is_measured_by_the_paid_doses_of_its_own_quarter(tmp_path, kind):
    """December 2025 by the middle one of its three, March 2026 by the one of its quarter, September by the nearest quarter that has one."""
    s = _store(tmp_path, kind)
    quarters(s, tmp_path)
    for n, member, dos, on in ((4, 1, "2025-12-02", "2025-12-20"), (5, 2, "2026-03-10", "2026-03-28"), (6, 3, "2026-09-10", "2026-09-28")):
        answer(s, tmp_path, n, TOKEN, 80, on, dos=dos, member=f"W{member:05d}00")
    f = of(run(s, today=TODAY))
    e = ev(f)
    assert e["claims"] == [[pcn(4), "2025-12-02", 1_100_000 - 80, "2026-12-20"], [pcn(5), "2026-03-10", 1_000_000 - 80, "2027-03-28"],
                           [pcn(6), "2026-09-10", 1_000_000 - 80, "2027-09-28"]], e["claims"]
    assert f["shortfall_cents"] == 1_100_000 + 2 * 1_000_000 - 3 * 80 and f["expected_cents"] == 3_100_000
    # the price to put on each claim is the practice's own of that time, and which paid dose it is read from
    assert [x[3:6] for x in facts(f)] == [[1_450_000, pcn(3), "2025-11-18"], [1_300_000, pcn(8), "2026-02-03"], [1_300_000, pcn(8), "2026-02-03"]]
    # the item's own words take the newest claim's price, and say of which months it is
    assert (e["price_cents"], e["price_first_cents"], e["price_second_cents"], e["price_doses"], e["price_claim"], e["charge_cents"]) == (
        1_000_000, 800_000, 200_000, 1, pcn(8), 1_300_000)
    words = said(f)
    assert "the one paid dose of January to March 2026" in words and "$13,000.00 to $14,500.00" in words and "$16,000.00" not in words, words
    s.close()


@pytest.mark.parametrize("dos, day", [("2026-04-14", "2026-08-04"), ("2026-06-16", "2026-08-04"), ("2025-08-05", "2026-02-03"), ("2026-12-01", "2026-08-04"),
                                      ("2026-01-01", "2026-02-03"), ("2026-03-31", "2026-02-03"), ("2025-12-31", "2026-02-03"), ("", "2026-08-04"),
                                      ("not a day", "2026-08-04")])
def test_the_nearest_quarter_and_of_two_as_near_the_later(dos, day):
    """Paid doses in the first and the third quarter of 2026. One whose own day nobody knows is measured by the newest."""
    paid = [{"day": d, "paid": c, "claim": d} for d, c in (("2026-02-03", 1), ("2026-08-04", 2), ("", 3))]
    assert [p["day"] for p in T._nearest(paid, T._quarter(dos))] == [day]


def test_doses_of_no_known_day_are_all_there_is():
    paid = [{"day": "", "paid": 1}, {"day": "2026-13-40", "paid": 2}]
    assert T._nearest(paid, T._quarter("2026-04-14")) == paid and T._nearest([], None) == []


@pytest.mark.parametrize("kind", KINDS)
def test_the_quarter_comes_before_the_size(tmp_path, kind):
    """150 units went out two years ago for $6,000.00, and 300 units this quarter for $4,000.00: a dose of 150 today is half of that."""
    s = _store(tmp_path, kind)
    bought(s, tmp_path, 1, 480_000, 0, "2024-08-06", "2024-08-24", units=150, charge=600_000)
    bought(s, tmp_path, 2, 320_000, 0, "2026-08-04", "2026-08-24", units=300, charge=400_000)
    answer(s, tmp_path, 5, 150, 120, "2026-09-28", dos="2026-09-10", units=150, member="W0000100")
    f = of(run(s, today=TODAY))
    assert (ev(f)["price_cents"], ev(f)["price_same_size"], ev(f)["charge_cents"], facts(f)[0][3]) == (160_000, False, 200_000, 200_000), ev(f)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_payers_own_paid_doses_come_first_and_the_price_to_bill_is_the_practices_nearest(tmp_path, kind):
    """Humana paid one dose, in 2025, and Medicare one this quarter: what Humana would pay is read from its own, the price to bill from the newer one."""
    s = _store(tmp_path, kind)
    bought(s, tmp_path, 1, 900_000, 0, "2025-02-04", "2025-02-24", charge=1_600_000, who=HUM, cfi="16")
    bought(s, tmp_path, 2, 800_000, 200_000, "2026-08-04", "2026-08-24", charge=1_300_000)
    answer(s, tmp_path, 5, TOKEN, 100, "2026-09-28", dos="2026-09-10", who=HUM, cfi="16", member="W0000100")
    f = of(run(s, today=TODAY), HUMANA)
    assert (ev(f)["price_from"], ev(f)["price_claim"], ev(f)["claims"][0][2]) == ("payer", pcn(1), 900_000 - 100), ev(f)
    assert facts(f)[0][3:6] == [1_300_000, pcn(2), "2026-08-04"] and "$13,000.00" in said(f) and "of January to March 2025" in said(f), said(f)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_of_one_quarters_doses_the_price_to_bill_is_the_payers_own(tmp_path, kind):
    """Two payers paid a dose of the quarter, and the practice billed them at two prices."""
    s = _store(tmp_path, kind)
    bought(s, tmp_path, 1, 900_000, 0, "2026-08-04", "2026-08-24", charge=1_250_000, who=HUM, cfi="16")
    bought(s, tmp_path, 2, 800_000, 200_000, "2026-08-11", "2026-08-31", charge=1_300_000)
    answer(s, tmp_path, 5, TOKEN, 100, "2026-09-28", dos="2026-09-10", who=HUM, cfi="16", member="W0000100")
    answer(s, tmp_path, 6, TOKEN, 80, "2026-09-28", dos="2026-09-11", member="W0000200")
    rows = run(s, today=TODAY)
    assert [facts(of(rows, g))[0][3:5] for g in (HUMANA, MEDICARE)] == [[1_250_000, pcn(1)], [1_300_000, pcn(2)]]
    s.close()


# ------------------------------------------------------------------------------------------------------ what is left to the second payer
@pytest.mark.parametrize("kind", KINDS)
def test_where_no_second_payers_answer_is_on_file_the_price_holds_what_was_left_to_it(tmp_path, kind):
    """Medicare paid $9,600.00 and left $2,400.00 to the second payer, whose remittances never reached the files."""
    s = _store(tmp_path, kind)
    answer(s, tmp_path, 1, PRICE, 960_000, "2026-08-24", left=240_000, dos="2026-08-04")
    answer(s, tmp_path, 5, TOKEN, 80, "2026-09-28", dos="2026-09-10", member="W0000100")
    f = of(run(s, today=TODAY))
    e = ev(f)
    assert (e["price_cents"], e["price_first_cents"], e["price_second_cents"], e["price_second_left"]) == (1_200_000, 960_000, 240_000, True), e
    assert f"$9,600.00 by {MEDICARE} and $2,400.00 left to the second payer or the patient" in T.step(f, TODAY)["do"], T.step(f, TODAY)["do"]
    assert "$9,600.00 by the insurer and $2,400.00 left to the second payer or the patient" in drawer(tmp_path, f, TODAY)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("second", [100_000, 0])
def test_what_a_second_payer_answered_is_what_it_paid(tmp_path, kind, second):
    """It paid $1,000.00 of the $2,400.00 it was left, or none: the rest is no money the dose brought."""
    s = _store(tmp_path, kind)
    answer(s, tmp_path, 1, PRICE, 960_000, "2026-08-24", left=240_000, dos="2026-08-04")
    answer(s, tmp_path, 1, PRICE, second, "2026-08-30", who=SECOND, cfi="12", status="2", dos="2026-08-04")
    answer(s, tmp_path, 5, TOKEN, 80, "2026-09-28", dos="2026-09-10", member="W0000100")
    e = ev(of(run(s, today=TODAY)))
    assert (e["price_cents"], e["price_second_cents"], "price_second_left" in e) == (960_000 + second, second, False), e
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("code", [DRUG, f"{DRUG} JZ"])
def test_a_supplement_that_answers_as_if_it_paid_first_is_still_the_second(tmp_path, kind, code):
    """A Medicare supplement never pays first. One of them says "processed as primary" on every answer, with no word of Medicare's payment but the
    part it does not cover (PI-96), and prints the modifier inside the code: the dose is Medicare's, and the supplement's money its second part."""
    s = _store(tmp_path, kind)
    answer(s, tmp_path, 1, PRICE, 960_000, "2026-08-24", left=240_000, dos="2026-08-04")
    _remits(s, tmp_path, [clp(pcn(1), "W0000100", f"SVC*HC:{code}*{usd(PRICE)}*{usd(230_000)}**1~DTM*472*20260804~CAS*CO*45*{usd(PRICE - 1_200_000)}~"
                              f"CAS*PI*96*{usd(960_000)}~CAS*PR*2*{usd(10_000)}~AMT*B6*{usd(1_200_000)}~", status="1", cfi="12", dos="20260804",
                              charge=usd(PRICE), paid=usd(230_000))], "20260830", payer="TESTGAP SUPPLEMENT", payer_id="90211")
    answer(s, tmp_path, 5, TOKEN, 80, "2026-09-28", dos="2026-09-10", member="W0000100")
    f = of(run(s, today=TODAY))
    e = ev(f)
    assert f["payer_group"] == MEDICARE and (e["price_first_cents"], e["price_second_cents"], e["price_doses"]) == (960_000, 230_000, 1), e
    s.close()


def test_only_the_share_on_the_answer_that_paid_is_left():
    """The payer refused the claim first, with $2,000.00 on the patient's coinsurance, then paid it: what it left then counts, and never the reasons
    that are no share of the patient's (its write-down, a service it calls not covered)."""
    lines = [{"line_key": k, "claim_key": k, "payer_group": MEDICARE, "patient_control_number": pcn(1), "charge_cents": PRICE, "paid_cents": p}
             for k, p in (("refused", 0), ("paid", 960_000))]
    det = SimpleNamespace(standing={"refused": 0, "paid": 960_000}, adj={
        "refused": [("PR", "2", 200_000)], "paid": [("PR", "1", 40_000), ("PR", "2", 200_000), ("PR", "96", 7_000), ("CO", "2", 9_000), ("CO", "45", 300_000)]})
    c = T._Code(lines, {"refused": 1.0, "paid": 1.0}, T.Scale(1, float(PRICE), PRICE), {"refused": False, "paid": False})
    d = {"day": "2026-08-04", "lines": lines, "first": lines, "line": lines[1], "real": lines[1:], "small": []}
    got = T._paid_at_price(det, c, d)
    assert (got["paid"], got["first_cents"], got["second_cents"], got["second_left"]) == (1_200_000, 960_000, 240_000, True), got


# ----------------------------------------------------------------------------------------------------------- two questions, not one
def both(tmp_path, kind: str = "file"):
    """Three doses at $1.00 of patients who had the drug at its price on another day, and three of two patients who never did."""
    s = world(tmp_path, kind)
    never(s, tmp_path)
    return s


@pytest.mark.parametrize("kind", KINDS)
def test_only_the_doses_of_patients_who_had_it_at_its_price_are_money(tmp_path, kind):
    s = both(tmp_path, kind)
    rows = run(s, today=TODAY)
    assert len(questions(rows)) == 2
    slip, free = of(rows, same=True), of(rows, same=False)
    assert (slip["finding_id"], free["finding_id"]) == (_fid(SIGNAL, DRUG, MEDICARE, T.SAME), _fid(SIGNAL, DRUG, MEDICARE))
    assert (ev(slip)["doses"], ev(slip)["open"], slip["shortfall_cents"], slip["expected_cents"]) == (3, 2, 2 * WORTH, 2_400_000)
    assert (ev(free)["doses"], ev(free)["open"], free["shortfall_cents"], free["expected_cents"], ev(free)["if_bought_cents"]) == (3, 3, None, None, 3 * WORTH)
    # each keeps its claims, with their days and what they would bring, and each is the owner's
    assert [c[:3] for c in ev(free)["claims"]] == [[pcn(21), "2026-07-07", WORTH], [pcn(22), "2026-08-04", WORTH], [pcn(23), "2026-08-11", WORTH]]
    assert sum(x[2] for x in ev(slip)["deadlines"]) == 2 * WORTH and [x[1:3] for x in ev(free)["deadlines"]] == [[3, 0]]
    assert {(f["work_state"], f["state_rule"], f["category"]) for f in (slip, free)} == {("work_now", "owner_decision", "info")}
    # the patients are told apart by a number, and what the first question rests on is on each of its claims
    assert [x[2] for x in facts(slip)] == [1, 2] and [x[2] for x in facts(free)] == [1, 1, 2]
    assert [x[6:] for x in facts(slip)] == [[1, "2026-04-01"], [1, "2026-05-01"]] and [x[6:] for x in facts(free)] == [[0, None]] * 3
    s.close()


def test_the_words_of_the_two_questions(tmp_path):
    s = both(tmp_path)
    rows = run(s, today=TODAY)
    slip, free = of(rows, same=True), of(rows, same=False)
    s.close()
    a, b = T.step(slip, TODAY), T.step(free, TODAY)
    assert slip["title"] == f"{DRUG} went to {MEDICARE} at $1.00 on 3 doses, though the same patients had it at its price: a dose is paid $12,000.00"
    assert free["title"] == f"{DRUG} went to {MEDICARE} at $1.00 on 3 doses of patients who never had it at its price. A dose at its price is paid $12,000.00"
    assert "though the same patients had it at its price on other days" in a["do"] and "never" not in a["do"], a["do"]
    assert "None of these patients ever had it at its price, as far as the files show: that points to a drug the practice did not buy." in b["do"], b["do"]
    # the money of the first is said as what it would bring, of the second as what it could at most
    assert "would bring $23,998.40 more" in a["steps"][1] and "would bring up to $35,997.60 more" in b["steps"][1], (a["steps"], b["steps"])
    # and what Let go settles
    assert "That settles the doses listed here: a later one is asked about again." in a["steps"][0], a["steps"][0]
    assert f"{DRUG} at {MEDICARE} is not asked about again, unless the patient had it at its price within a year of the dose." in b["steps"][0], b["steps"][0]
    assert "These 3 claims are of 2 patients, numbered in the table: one answer for each patient settles them." in b["steps"], b["steps"]
    # the row: the first says where the patients had it, the second what is likely, with no more than what it could bring
    assert a["line"].startswith(f"Did the practice buy the {DRUG} it billed at $1.00? The same patients had it at its price on other days. If it did, correct the "
                                "charge on 2 claims, the first by Mar 20, 2027 (a dose is paid $12,000.00)."), a["line"]
    assert b["line"].startswith(f"Did the practice buy the {DRUG} it billed at $1.00? None of these patients ever had it at its price, so probably not: then press "
                                "Let go. If it did, correct the charge on 3 claims, by Aug 28, 2027 (up to $35,997.60 more)."), b["line"]
    assert max(len(a["line"]), len(b["line"])) < 420


@pytest.mark.parametrize("n, says", [(1, "It is of one patient"), (2, "They are all of one patient, so one answer settles them.")])
def test_the_claims_of_one_patient_take_one_answer(tmp_path, n, says):
    s = _store(tmp_path, "file")
    prices(s, tmp_path)
    for i in range(n):
        answer(s, tmp_path, 21 + i, TOKEN, 80, "2026-08-28", dos=f"2026-08-{4 + 7 * i:02d}", member=NEVER[0])
    steps = T.step(of(run(s, today=TODAY)), TODAY)["steps"]
    s.close()
    assert [x for x in steps if "one patient" in x] == ([says] if n > 1 else []), steps


def test_the_page_speaks_of_every_doses_patients_and_the_row_of_those_whose_claims_are_open(tmp_path):
    """Doses of two patients went out at $1.00, and only one patient's claim can still be corrected. "2 doses went out, and this patient never had it at
    its price" would say that both were one patient's."""
    s = _store(tmp_path, "file")
    prices(s, tmp_path)
    for n, member, dos, on in ((21, NEVER[0], "2025-10-07", "2025-10-28"), (22, NEVER[1], "2026-08-04", "2026-08-28"),
                               (4, patient(4), "2025-10-06", "2025-10-28"), (5, patient(5), "2026-08-05", "2026-08-28")):
        answer(s, tmp_path, n, TOKEN, 80, on, dos=dos, member=member)
    rows = run(s, today=TODAY)
    s.close()
    slip, free = (of(rows, same=x) for x in (True, False))
    assert [(ev(f)["doses"], ev(f)["open"], ev(f)["patients"]) for f in (slip, free)] == [(2, 1, 2)] * 2
    a, b = T.step(slip, TODAY), T.step(free, TODAY)
    assert "2 doses went out at that charge, though the same patients had it at its price on other days." in a["do"], a["do"]
    assert " The same patient had it at its price on other days. If it did, correct the charge on 1 claim," in a["line"], a["line"]
    assert "2 doses went out at that charge. None of these patients ever had it at its price, as far as the files show" in b["do"], b["do"]
    assert " The patient never had it at its price, so probably not: then press Let go." in b["line"], b["line"]


@pytest.mark.parametrize("kind", KINDS)
def test_a_patient_is_the_same_one_under_another_insurer(tmp_path, kind):
    """The patient had the drug at its price under Medicare, moved to Humana's plan with a new member number, and the next dose went out at $1.00.
    The claim files name the patient with a birth date on both claims. Beside it, someone of the same name, born on another day."""
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    for n, member, dos, born in ((1, patient(4), "20260401", "19510102"), (12, "H77000012", "20260803", "19510102"), (13, "H77000013", "20260804", "19510103")):
        sent = clm837(pcn(n), [(DRUG, "15000.00" if n == 1 else "1.00", dos)], member=member, who=("QUILLFEATHER", "PAT"))
        assert f"*MI*{member}~" in sent
        send(s, tmp_path, [sent.replace(f"*MI*{member}~", f"*MI*{member}~DMG*D8*{born}*F~", 1)], dos)
    for n in (12, 13):
        answer(s, tmp_path, n, TOKEN, 100, "2026-08-20", dos=f"2026-08-{n - 9:02d}", who=HUM, cfi="16", member=f"H770000{n}")
    rows = run(s, today=TODAY)
    slip, free = of(rows, HUMANA, same=True), of(rows, HUMANA, same=False)
    assert [x[0] for x in facts(slip)] == [pcn(12)] and facts(slip)[0][6:] == [1, "2026-04-01"] and [x[0] for x in facts(free)] == [pcn(13)], (facts(slip), facts(free))
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("then, slip", [(None, True), ("2026-11-20", False)], ids=["no answer yet", "and then at the dollar"])
def test_the_last_word_on_another_dose_is_its_newest_claim(tmp_path, kind, then, slip):
    """The patient's November dose went out at the price and no payer has answered: the practice buys that patient's drug. Where its claim went out
    once more at $1.00, the practice said of it that it did not."""
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    answer(s, tmp_path, 21, TOKEN, 80, "2026-08-28", dos="2026-08-04", member=NEVER[0])
    for cents, on in ((PRICE, "2026-11-10"), (TOKEN, then)):
        if on:
            send(s, tmp_path, [clm837(pcn(25), [(DRUG, usd(cents), "20261103")], payer=(KYM["payer"], KYM["payer_id"]), member=NEVER[0])], on.replace("-", ""))
    f, = questions(run(s, today=TODAY))
    assert (bool(ev(f).get("same_patient")), facts(f)[0][6:]) == (slip, [1, "2026-11-03"] if slip else [0, None]), ev(f)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("priced, dos, near", [("2025-07-07", "2026-07-07", True), ("2025-07-06", "2026-07-07", False), ("2026-08-04", "2025-12-15", True)])
def test_a_dose_at_the_price_more_than_a_year_away_makes_no_slip(tmp_path, kind, priced, dos, near):
    """The practice bought the patient's drug once, and every dose since went out at $1.00: somebody else has supplied it for more than a year. The
    question counts no money for it, says why, and its table shows the day of that dose."""
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    bought(s, tmp_path, 7, 960_000, 240_000, priced, "2026-08-24" if priced > "2026" else "2025-07-28", member=NEVER[0])
    answer(s, tmp_path, 21, TOKEN, 80, "2026-08-28" if dos > "2026-03" else "2026-01-05", dos=dos, member=NEVER[0])
    f, = questions(run(s, today=TODAY))
    assert (ev(f).get("same_patient"), ev(f).get("never_priced"), f["shortfall_cents"]) == ((True, None, WORTH) if near else (None, True, None)), ev(f)
    assert facts(f)[0][6:] == [1, priced], facts(f)
    if not near:
        words = T.step(f, TODAY)
        assert f["title"].startswith(f"{DRUG} went to {MEDICARE} at $1.00 on 1 dose of a patient who had it at its price on no day within a year. "), f["title"]
        assert ("The patient did not have it at its price within a year of this dose, as far as the files show: that points to a drug the practice did not "
                "buy.") in words["do"], words["do"]
        assert "The patient did not have it at its price within a year, so probably not: then press Let go." in words["line"], words["line"]
        assert " ever " not in said(f) and " never " not in said(f), said(f)
    s.close()


def test_one_patient_with_an_old_dose_at_the_price_changes_the_words_for_all_of_them(tmp_path):
    s = _store(tmp_path, "file")
    prices(s, tmp_path)
    never(s, tmp_path)
    bought(s, tmp_path, 7, 960_000, 240_000, "2025-03-03", "2025-03-24", member=NEVER[1])
    f, = questions(run(s, today=TODAY))
    assert "None of these patients had it at its price within a year of these doses, as far as the files show" in T.step(f, TODAY)["do"], said(f)
    assert [x[6:] for x in facts(f)] == [[0, None], [0, None], [1, "2025-03-03"]]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_dose_corrected_down_says_nothing_of_the_patients_others(tmp_path, kind):
    """Medicare refused the patient's dose at the price, and the practice sent it again at $1.00: that drug was not its own, and no other is by that."""
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    answer(s, tmp_path, 21, TOKEN, 80, "2026-08-28", dos="2026-08-04", member=NEVER[0])
    answer(s, tmp_path, 22, PRICE, 0, "2026-07-28", dos="2026-07-07", member=NEVER[0], remark="N822")
    answer(s, tmp_path, 22, TOKEN, 80, "2026-08-28", dos="2026-07-07", member=NEVER[0], claim="C024")
    f, = questions(run(s, today=TODAY))
    assert not ev(f).get("same_patient") and (f["shortfall_cents"], ev(f)["doses"], ev(f)["down"]) == (None, 1, 1), ev(f)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_dose_corrected_down_is_told_once(tmp_path, kind):
    """By the open question about patients who never had the drug at its price, where there is one; by the other once a person has answered that."""
    s = both(tmp_path, kind)
    answer(s, tmp_path, 24, PRICE, 0, "2026-07-28", dos="2026-07-14", member=NEVER[1], remark="N822")
    answer(s, tmp_path, 24, TOKEN, 80, "2026-08-28", dos="2026-07-14", member=NEVER[1], claim="C024")
    rows = run(s, today=TODAY)
    slip, free = of(rows, same=True), of(rows, same=False)
    assert (ev(slip).get("down"), ev(free)["down"]) == (None, 1), (ev(slip), ev(free))
    assert "corrected it down" in said(free) and "corrected it down" not in said(slip)
    s.conn.execute("UPDATE findings SET status='dismissed', status_changed_at='2026-11-20T15:00:00+00:00' WHERE finding_id=?", (free["finding_id"],))
    s.conn.commit()
    assert ev(of(run(s, "r2", today=TODAY), same=True))["down"] == 1
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_dose_the_practice_sent_again_at_the_price_is_money_whoever_the_patient_is(tmp_path, kind):
    """The practice corrected the claim itself. It waits for the answer, on the question that counts money, and says nothing of other doses."""
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    answer(s, tmp_path, 21, TOKEN, 80, "2026-09-28", dos="2026-09-10", member=NEVER[0])
    send(s, tmp_path, [clm837(pcn(21, "C024"), [(DRUG, usd(PRICE), "20260910")], payer=(KYM["payer"], KYM["payer_id"]), freq="7", member=NEVER[0])], "20261010")
    f, = questions(run(s, today="2026-10-20"))
    assert (f["work_state"], f["shortfall_cents"], ev(f)["same_patient"]) == ("waiting", WORTH, True), ev(f)
    assert "other days" not in said(f, "2026-10-20"), said(f, "2026-10-20")
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_dose_partly_at_its_price_is_money_and_no_other_day_of_its_patients(tmp_path, kind):
    """Two syringes of one dose, one at the price and one at $1.00, for a patient with no other dose: the practice bought the drug for that very dose,
    so the rest of it counts money. Beside it a dose of a patient who had the drug at its price in April: only that one says so."""
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    _remits(s, tmp_path, [clp(pcn(21), NEVER[0], line(PRICE, 1_200_000, dos="2026-08-04") + line(TOKEN, 80, dos="2026-08-04"), status="1", cfi="MB",
                              dos="20260804", charge=usd(PRICE + TOKEN), paid="12000.80")], "20260828", **KYM)
    f, = questions(run(s, today=TODAY))
    assert (f["shortfall_cents"], ev(f)["same_patient"], facts(f)[0][6:]) == (WORTH, True, [0, None]), ev(f)
    assert "other days" not in said(f) and "never" not in said(f), said(f)
    answer(s, tmp_path, 4, TOKEN, 80, "2026-08-28", dos="2026-08-05")
    f, = questions(run(s, "r2", today=TODAY))
    assert [x[2] for x in facts(f)] == [1, 2] and [x[6] for x in facts(f)] == [0, 1], facts(f)
    assert "2 doses went out at that charge, and 1 of the 2 claims listed here is of a patient who had it at its price on other days." in said(f), said(f)
    s.close()


def test_two_names_that_a_later_dose_joins_are_one_patient():
    """A member number on one answer, the keyed name on the next one's claim file, and a third dose that holds both."""
    a, b, c = ("W1", "PAT"), ("person", "k1"), ("W2", "PAT")
    assert T._patients([{"names": n} for n in ({a}, {c}, {b}, set(), {a, b}, {b})]) == [1, 2, 1, None, 1, 1]


# --------------------------------------------------------------------------------------------------------------- a person's answer
@pytest.mark.parametrize("kind", KINDS)
def test_let_go_holds_for_every_dose_of_a_patient_who_never_had_it_and_only_for_the_listed_ones_of_the_others(tmp_path, kind):
    s = both(tmp_path, kind)
    rows = run(s, today=TODAY)
    slip, free = of(rows, same=True), of(rows, same=False)
    s.conn.execute("UPDATE findings SET status='dismissed', notes='The pharmacy supplied it' WHERE signal=?", (SIGNAL,))
    s.conn.commit()
    answer(s, tmp_path, 24, TOKEN, 80, "2026-11-28", dos="2026-11-10", member=NEVER[1])
    answer(s, tmp_path, 26, TOKEN, 80, "2026-11-28", dos="2026-11-11", member=patient(6))
    rows = run(s, "r2", today=TODAY)
    now = {f["finding_id"]: f for f in questions(rows)}
    assert len(now) == 3 and {now[x["finding_id"]]["status"] for x in (slip, free)} == {"dismissed"}, [(f["title"], f["status"]) for f in now.values()]
    # (of the first kind the answer is said of the two doses it listed: the one past its last day was none of them)
    assert ev(now[free["finding_id"]])["doses"] == 4 and ev(now[slip["finding_id"]])["doses"] == 2
    asked, = [f for k, f in now.items() if k not in (slip["finding_id"], free["finding_id"])]
    assert (asked["finding_id"], asked["status"], [c[0] for c in ev(asked)["claims"]], asked["shortfall_cents"]) == (
        _fid(SIGNAL, DRUG, MEDICARE, T.SAME, "continuation", 2), "open", [pcn(26)], WORTH), ev(asked)
    s.close()


def answered(s, fid: str, status: str) -> None:
    s.conn.execute("UPDATE findings SET status=?, notes='Said on the page' WHERE finding_id=?", (status, fid))
    s.conn.commit()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("status", ["dismissed", "appealed"])
def test_an_answered_dose_is_never_asked_about_again_though_its_patient_had_the_drug_at_its_price_since(tmp_path, kind, status):
    """The pharmacy supplied the patient's August dose, and the practice buys the drug for the same patient from October. The answer stands, on every
    later run, and the next dose at the token charge is asked about."""
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    answer(s, tmp_path, 21, TOKEN, 80, "2026-08-28", dos="2026-08-04", member=NEVER[0])
    fid = questions(run(s, today=TODAY))[0]["finding_id"]
    answered(s, fid, status)
    answer(s, tmp_path, 22, PRICE, 960_000, "2026-10-24", dos="2026-10-06", member=NEVER[0], left=240_000)
    for n in (2, 3):
        f, = questions(run(s, f"r{n}", today=TODAY))
        assert (f["finding_id"], f["status"], [c[0] for c in ev(f)["claims"]]) == (fid, status, [pcn(21)]), (n, f["title"])
        assert "never" not in said(f) and "None of these" not in said(f), said(f)
    answer(s, tmp_path, 23, TOKEN, 80, "2026-11-20", dos="2026-11-03", member=NEVER[0])
    now = {f["finding_id"]: [c[0] for c in ev(f)["claims"]] for f in questions(run(s, "r4", today=TODAY))}
    assert now == {fid: [pcn(21)], _fid(SIGNAL, DRUG, MEDICARE, T.SAME): [pcn(23)]}, now
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("status, cents", [("dismissed", None), ("appealed", 5 * WORTH), ("resolved", 5 * WORTH), ("lost", 5 * WORTH)])
def test_an_answer_to_the_one_question_of_an_earlier_release_holds_for_all_it_listed(tmp_path, kind, status, cents):
    """Until this release one question listed the doses of both kinds. Whatever a person said of it, nothing it listed is asked again."""
    s = both(tmp_path, kind)
    rows = run(s, today=TODAY)
    slip, free = of(rows, same=True), of(rows, same=False)
    old = {k: v for k, v in ev(free).items() if k not in ("never_priced", "if_bought_cents", "patients", "claim_facts")}
    old.update(line_keys=sorted(ev(slip)["line_keys"] + ev(free)["line_keys"]), claims=ev(slip)["claims"] + ev(free)["claims"], doses=6, open=5)
    s.conn.execute("DELETE FROM findings WHERE finding_id=?", (slip["finding_id"],))
    s.conn.execute("UPDATE findings SET evidence=?, status=?, shortfall_cents=?, notes='Said on the page' WHERE finding_id=?",
                   (json.dumps(old), status, 5 * WORTH, free["finding_id"]))
    s.conn.commit()
    for n in (2, 3):
        f, = [f for f in questions(run(s, f"r{n}", today=TODAY)) if f["status"] != "open"]
        assert (f["finding_id"], f["status"], f["shortfall_cents"], len(ev(f)["claims"])) == (free["finding_id"], status, cents, 5), ev(f)
        assert "never" not in said(f) and "None of these" not in said(f) and "the same patient" not in said(f), said(f)
    # (the dose of October 2025, past its last day, was on no list: nothing asks about it either)
    assert len(questions(run(s, "r4", today=TODAY))) == 1
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_marked_sent_a_question_without_dollars_shows_them(tmp_path, kind):
    """The owner found that the practice had bought them and sent the corrected claims: what was a guess is money now, on the doses it listed alone."""
    s = both(tmp_path, kind)
    fid = of(run(s, today=TODAY), same=False)["finding_id"]
    answered(s, fid, "in_progress")
    assert of(run(s, "r2", today=TODAY), same=False)["shortfall_cents"] is None
    answered(s, fid, "appealed")
    answer(s, tmp_path, 24, TOKEN, 80, "2026-11-28", dos="2026-11-10", member=NEVER[1])
    rows = run(s, "r3", today=TODAY)
    f = rows[fid]
    assert (f["status"], f["shortfall_cents"], f["expected_cents"], ev(f)["doses"]) == ("appealed", 3 * WORTH, 3_600_000, 3), ev(f)
    assert "would bring $35,997.60 more" in said(f) and "up to" not in said(f), said(f)
    more = of(rows, same=False) if len(questions(rows)) == 2 else next(f for f in questions(rows) if ev(f).get("never_priced"))
    assert (more["finding_id"], [c[0] for c in ev(more)["claims"]], more["shortfall_cents"]) == (_fid(SIGNAL, DRUG, MEDICARE, "continuation", 2), [pcn(24)], None)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_patients_first_dose_at_the_price_makes_the_earlier_ones_a_question_of_the_other_kind(tmp_path, kind):
    s = both(tmp_path, kind)
    free = of(run(s, today=TODAY), same=False)
    bought(s, tmp_path, 27, 960_000, 240_000, "2026-10-06", "2026-10-24")
    answer(s, tmp_path, 28, PRICE, 960_000, "2026-10-24", dos="2026-10-06", member=NEVER[1], left=240_000)
    rows = run(s, "r2", today=TODAY)
    assert [c[0] for c in ev(of(rows, same=True))["claims"]] == [pcn(4), pcn(23), pcn(5)], ev(of(rows, same=True))["claims"]
    assert of(rows, same=False)["finding_id"] == free["finding_id"] and [c[0] for c in ev(of(rows, same=False))["claims"]] == [pcn(21), pcn(22)]
    s.close()


# --------------------------------------------------------------------------------------------------------- a refused claim at the price
@pytest.mark.parametrize("kind", KINDS)
def test_a_refused_correction_is_worth_a_dose_of_its_own_quarter(tmp_path, kind):
    s = _store(tmp_path, kind)
    quarters(s, tmp_path)
    answer(s, tmp_path, 5, TOKEN, 80, "2025-12-20", dos="2025-12-02")
    answer(s, tmp_path, 5, 1_450_000, 0, "2026-02-10", dos="2025-12-02", claim="C024", remark="M51")
    det, _rows = look(s)
    cents, basis, first = T.corrected(det, the_line(det, pcn(5, "C024"), 1_450_000))
    assert (cents, basis, len(first)) == (1_100_000 - 80, "what a dose is paid: the middle of 3 paid doses of October to December 2025", 1)
    s.close()


# ----------------------------------------------------------------------------------------------------------------- the pages
def _sheet(c, **ask) -> list[dict]:
    return list(csv.DictReader(io.StringIO(c.get("/api/findings.csv", params=ask).text)))


def test_the_pages_the_export_and_ask_count_no_money_on_the_second_question(tmp_path, monkeypatch, practice_day):
    s = both(tmp_path)
    rows = run(s, today=TODAY)
    slip, free = of(rows, same=True)["finding_id"], of(rows, same=False)["finding_id"]
    s.close()
    for host, c in hosts(monkeypatch, str(tmp_path / "s.sqlite"), tmp_path):
        lst = c.get("/api/findings", params={"category": "denial,bundling,downcoding,underpayment,owner", "live": 1, "state": "todo", "status": "all",
                                             "limit": 500}).json()
        got = {r["finding_id"]: r for r in lst["items"] if r["signal"] == SIGNAL}
        assert {k: r["shortfall_cents"] for k, r in got.items()} == {slip: 2 * WORTH, free: None}, (host, got)
        got_row = got[free]
        assert (got[free]["expected_value_cents"] or 0, got[slip]["expected_value_cents"]) == (0, 2 * WORTH), host
        brief = c.get("/api/brief").json()["owner_work"]
        assert (brief["n"], brief["cents"]) == (2, 2 * WORTH), (host, brief)
        page = c.get(f"/api/findings/{free}/explain").json()["explain"]
        nx = page["next_step"]
        assert nx["expected_cents"] is None and "up to $35,997.60" in " ".join(nx["steps"]) and nx["deadline"] == "2027-08-28", (host, nx)
        assert "$35,997.60" in nx["expected_basis"] and "no money is counted" in nx["expected_basis"], (host, nx["expected_basis"])
        assert "Nothing at stake" not in json.dumps(page) and not re.search(r"\bNone\b(?! of these patients)", json.dumps(nx)), (host, nx)
        line, = [r for r in _sheet(c, view="worklist", category="denial,bundling,downcoding,underpayment,owner", live=1, state="todo", status="all")
                 if r["Code"] == DRUG and "ever had it" in r["What to do"]]
        assert line["Amount ($)"] in ("", "0.00") and "(up to $35,997.60 more)" in line["What to do"], (host, line)
        told = json.dumps(ask_items.item_answer(free), ensure_ascii=False)
        assert "None of these patients ever had it at its price" in told and "Nothing at stake" not in told, (host, told[:1500])
        got = json.loads(told)
        assert (got["dollars"], got["next_step"]["expected_dollars"], api_chat._row(dict(got_row, said={}))["dollars"]) == (None, None, None), (host, told[:1500])
        if host != "serverless":            # (that site's copy holds the claims of single items alone)
            view = c.get("/api/claims/view", headers={"X-Claim": pcn(23)}).json()
            mine, = [f for f in view["findings"] if f["finding_id"] == free]
            assert (mine["claim_cents"], mine["claim_deadline"]) == (None, "2027-08-28"), mine


def test_the_drawers_table_names_the_price_to_bill_and_tells_the_patients_apart(tmp_path):
    s = both(tmp_path)
    bought(s, tmp_path, 9, 880_000, 220_000, "2026-08-18", "2026-08-30", charge=1_400_000)
    rows = run(s, today=TODAY)
    slip, free = drawer(tmp_path, of(rows, same=True), TODAY), drawer(tmp_path, of(rows, same=False), TODAY)
    s.close()
    assert "Price to bill" in slip and "Would add" in slip and "if bought" not in slip and "Would add if bought" in free, (slip, free)
    assert f"{pcn(4)} patient 1 of 2, at its price on 1 other day, the last on 2026-04-01" in slip, slip
    assert f"{pcn(5)} patient 2 of 2, at its price on 1 other day, the last on 2026-05-01" in slip, slip
    # March is nearest to the spring's doses, another quarter's; September is of August's own
    assert "$15,000.00 as on the dose of 2026-05-01, of another quarter: check it" in slip and re.search(r"\$14,000\.00 as on the dose of 2026-08-18 [^,]", slip), slip
    assert [free.count(f"patient {k} of 2") for k in (1, 2)] == [2, 1] and "at its price on" not in free, free
    assert "Each claim is measured by the paid doses of its own quarter, or of the nearest one that has any. For the newest claim here, the price is what claim" in slip
    assert f"claim {pcn(9)} of 2026-08-18 was paid: $8,800.00 by the insurer and $2,200.00 by the second payer." in slip, slip


def test_the_price_of_another_quarter_is_said_to_be_one(tmp_path):
    """No dose was paid at its price in the claim's own quarter: the page says where its price comes from, and to check it."""
    s = _store(tmp_path, "file")
    prices(s, tmp_path)                                     # (April, May and June 2026)
    answer(s, tmp_path, 5, TOKEN, 80, "2026-09-28", dos="2026-09-10")
    one = T.step(of(run(s, today=TODAY)), TODAY)["steps"]
    answer(s, tmp_path, 6, TOKEN, 80, "2026-06-28", dos="2026-06-10")
    two = T.step(of(run(s, "r2", today=TODAY)), TODAY)["steps"]
    bought(s, tmp_path, 9, 960_000, 240_000, "2026-07-01", "2026-07-20")
    none = T.step(of(run(s, "r3", today=TODAY)), TODAY)["steps"]
    s.close()
    rest = "so the price named is that of the nearest one: check the practice's price for that quarter first."
    assert f"No paid dose is on file for the quarter of this claim, {rest}" in one and f"No paid dose is on file for the quarter of 1 of them, {rest}" in two, (one, two)
    assert "($15,000.00, as on the dose of May 1, 2026)" in one[1] and not [x for x in none if "No paid dose is on file" in x], (one, none)


def test_a_question_an_earlier_release_saved_reads_as_it_did(tmp_path):
    """Until the first run of these rules the store holds the question as it was: its words, its table and its dollars."""
    e = {"doses": 1, "open": 1, "token_cents": TOKEN, "units": 1, "price_cents": 1_200_000, "price_first_cents": 960_000, "price_second_cents": 240_000,
         "price_doses": 3, "price_from": "payer", "price_same_size": True, "charge_cents": PRICE, "price_claim": pcn(2), "price_day": "2026-05-01",
         "claims": [[pcn(5), "2026-09-10", WORTH, "2027-09-28"]]}
    f = {"signal": SIGNAL, "procedure_code": DRUG, "payer_group": MEDICARE, "payer_kind": "medicare", "work_state": "work_now", "status": "open",
         "evidence": json.dumps(e)}
    got = T.step(f, TODAY)
    assert "had it at its price" not in str(got) and "($15,000.00 on the dose that was paid)" in got["steps"][1], got
    assert "would bring $11,999.20 more" in got["steps"][1] and "(the middle of 3 paid doses)" in got["do"], got
    table = drawer(tmp_path, f, TODAY)
    assert "The price is what claim" in table and "$11,999.20" in table and "undefined" not in table and "NaN" not in table, table


def test_the_deadline_alert_counts_only_what_a_slip_would_cost(tmp_path, monkeypatch):
    """With five days left on the last claim of each question, the owner's part of the alert is the money of the first one."""
    from remitwatch.alerts import run_alerts
    s = _store(tmp_path, "file")
    prices(s, tmp_path)
    answer(s, tmp_path, 5, TOKEN, 80, "2026-09-28", dos="2026-09-10")
    answer(s, tmp_path, 21, TOKEN, 80, "2026-09-28", dos="2026-09-11", member=NEVER[0])
    clock(monkeypatch, "2027-09-23")
    run(s, today="2027-09-23")
    run_alerts(s.conn, today="2027-09-23")
    detail, = [json.loads(r[0]) for r in s.conn.execute("SELECT detail FROM alerts WHERE kind='DEADLINE'")]
    assert detail["owner_work"]["cents"] == WORTH, detail
    assert {r[0]: r[5] for r in detect.pattern_windows(s.conn, today="2027-09-23")} == {
        _fid(SIGNAL, DRUG, MEDICARE, T.SAME): WORTH, _fid(SIGNAL, DRUG, MEDICARE): 0}
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_refusal_at_the_price_stays_on_the_question_that_counts_money(tmp_path, kind):
    """Humana refused the corrected claim as a duplicate, naming no service: the dose is still open, and the practice said itself that it bought it."""
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    answer(s, tmp_path, 5, TOKEN, 80, "2026-08-28", dos="2026-08-10", who=HUM, cfi="16")
    send(s, tmp_path, [clm837(pcn(5, "C024"), [(DRUG, usd(PRICE), "20260810")], payer=(HUM["payer"], HUM["payer_id"]), freq="7")], "20261010")
    _remits(s, tmp_path, [refused("18", claim_level=True)], "20261110", **HUM)
    f, = questions(run(s, today=TODAY))
    assert (f["shortfall_cents"], ev(f)["same_patient"], ev(f)["refused"][0][2]) == (WORTH, True, "CO-18"), ev(f)
    s.close()
