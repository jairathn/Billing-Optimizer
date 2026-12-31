"""
A drug the practice billed at a token charge, and bills at its price too, and is paid for (remitwatch/token_drug.py).

A cent a unit, or a dollar a line, is how a drug the practice did not buy goes on a claim: the maker gave it free, or the patient's pharmacy
supplied it. The payer pays the few cents, nothing is short and nothing is refused, so no list ever shows such a line. Where the practice did
buy the drug, the same line lost its whole price. The one sign is the practice's own billing: the same code went out at a real price on other
doses, and an insurer paid it (the owner's question of 25 Dec 2026).

One question for the owner per drug and payer, never a row per claim and never in the billers' work: how many doses went out at the token
charge, what a dose is paid at the real price (the insurer's part and the second payer's), the claims that can still be corrected, each with
its last day, and what makes the token charge right. A drug that is always billed at the token charge raises nothing, and a person's answer
holds from then on.

Every drug code, claim, patient and amount here is invented. The runs go through the server's store file and the compact in-memory store the
serverless cycle builds, and the pages through both hosts.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import os
import re

import pytest

from remitwatch import answer_steps, appeals, ask_items, codes, detect, insights, runtime, states, story, token_drug
from remitwatch.detect import _fid
from remitwatch.store import Store
from tests.test_837_sends import _remits, clm837, send
from tests.test_guard_jlm import KINDS, _store, by_signal, clp, ev, run
from tests.test_owner_work import hosts
from tests.test_states import _env, ledger  # noqa: F401  (fixtures, as the suite imports them)

SIGNAL = "DRUG_TOKEN_CHARGE"
DRUG, OTHER_DRUG = "J7777", "J6666"          # invented codes
TODAY = "2026-12-01"
PRICE = 1_500_000                            # the practice's own charge for a dose
TOKEN = 100                                  # and the token charge: a dollar for the line
KYM = dict(payer="KENTUCKY MEDICARE", payer_id="15102")
HUM = dict(payer="HUMANA", payer_id="61101")
ANT = dict(payer="ANTHEM", payer_id="ANTHM")
SECOND = dict(payer="RIVERBEND HEALTH NETWORK", payer_id="90210")
MEDICARE = "Medicare KY (CGS J15)"
XHR = {"X-Requested-With": "remitwatch"}


@pytest.fixture(autouse=True)
def _no_step_fails_quietly(monkeypatch):
    """A step of a run that fails is logged and the run goes on (Detector._ema_step): here it is an error, as in the other tests of the run."""
    monkeypatch.setenv("REMITWATCH_EMA_STRICT", "1")


def usd(cents: int) -> str:
    return f"{cents / 100:.2f}"


def pcn(n: int, claim: str = "C017") -> str:
    return f"CB{n:07d}{claim}"


def line(charge: int, paid: int, *, left: int = 0, units: int = 1, code: str = DRUG, dos: str = "2026-04-01", mods: str = "", remark: str = "") -> str:
    """One line of an answer: what the payer paid, what it left to the patient or the second payer (PR-2), and the rest its write-down."""
    d, off = dos.replace("-", ""), charge - paid - left
    return (f"SVC*HC:{code}{':' + mods if mods else ''}*{usd(charge)}*{usd(paid)}**{units}~DTM*472*{d}~"
            + (f"CAS*CO*{16 if remark else 45}*{usd(off)}~" if off else "") + (f"CAS*PR*2*{usd(left)}~" if left else "")
            + (f"AMT*B6*{usd(paid + left)}~" if paid else "") + "".join(f"LQ*HE*{r}~" for r in remark.split(",") if r))


def answer(s, tmp_path, n: int, charge: int, paid: int, on: str, *, who: dict = KYM, cfi: str = "MB", status: str = "1", claim: str = "C017",
           dos: str = "2026-04-01", member: str | None = None, extra: str = "", **kw) -> None:
    """One answer of a payer to bill n: its one line of the drug."""
    _remits(s, tmp_path, [clp(pcn(n, claim), member or f"W{n:05d}00", line(charge, paid, dos=dos, **kw) + extra, status=status, cfi=cfi,
                              dos=dos.replace("-", ""), charge=usd(charge), paid=usd(paid))], on.replace("-", ""), **who)


def bought(s, tmp_path, n: int, first: int, second: int, dos: str, on: str, *, units: int = 1, charge: int = PRICE, code: str = DRUG, who: dict = KYM,
           cfi: str = "MB", member: str | None = None) -> None:
    """A dose at its price: the first payer's payment, and the second payer's of what it left."""
    answer(s, tmp_path, n, charge, first, on, left=second, dos=dos, units=units, code=code, who=who, cfi=cfi, member=member)
    if second:
        answer(s, tmp_path, n, charge, second, on, who=SECOND, cfi="12", status="2", dos=dos, units=units, code=code, member=member)


def patient(n: int) -> str:
    """The member number of the patient of bill n."""
    return f"W{n:05d}00"


def prices(s, tmp_path) -> None:
    """Three doses at the price. The middle one brought $12,000.00: $9,600.00 of Medicare's and $2,400.00 of the second payer's. Their patients are those
    of bills 4, 5 and 6, whose doses the tests bill at the token charge: the practice bought the drug for the same patient on another day, so a
    slip is likely and the question counts money. (One about patients who never had it at its price counts none, `world(same=False)`: what such a
    question says is in tests/test_a_drugs_price_is_that_of_its_quarter.py.)"""
    bought(s, tmp_path, 1, 940_000, 235_000, "2026-04-01", "2026-04-20", member=patient(4))
    bought(s, tmp_path, 2, 960_000, 240_000, "2026-05-01", "2026-05-20", member=patient(5))
    bought(s, tmp_path, 3, 980_000, 245_000, "2026-06-01", "2026-06-20", member=patient(6))


def tokens(s, tmp_path, same: bool = True) -> None:
    """Three doses at $1.00: two Medicare can still be asked to reopen, and one whose year has passed. `same`: of the patients of `prices`, else of
    three who never had the drug at its price."""
    for n, dos, on in ((4, "2026-03-02", "2026-03-20"), (5, "2026-09-10", "2026-09-28"), (6, "2025-10-06", "2025-10-24")):
        answer(s, tmp_path, n, TOKEN, 80, on, dos=dos, member=patient(n if same else n + 700))


def world(tmp_path, kind: str = "file", same: bool = True):
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    tokens(s, tmp_path, same)
    return s


def questions(rows: dict) -> list[dict]:
    return sorted(by_signal(rows, SIGNAL), key=lambda f: (f["procedure_code"], f["payer_group"]))


def of(rows: dict, group: str = MEDICARE, code: str = DRUG, same: bool | None = None) -> dict:
    """The one question on the drug and payer group: of the kind asked for (`same`: whose patients had the drug at its price too), where there are two."""
    got = [f for f in questions(rows) if (f["payer_group"], f["procedure_code"]) == (group, code) and same in (None, bool(ev(f).get("same_patient")))]
    assert len(got) == 1, [(f["payer_group"], f["procedure_code"], f["title"]) for f in questions(rows)]
    return got[0]


def said(f: dict, today: str = TODAY) -> str:
    """Everything the item's own words say: its title, what to do, the steps, the row."""
    st = token_drug.step(f, today)
    return " ".join([f["title"], st["do"], *st["steps"], *st["needs"], st["line"]])


# ----------------------------------------------------------------------------------------- the question itself
@pytest.mark.parametrize("kind", KINDS)
def test_one_question_with_the_doses_the_price_and_each_claims_last_day(tmp_path, kind):
    s = world(tmp_path, kind)
    rows = run(s, today=TODAY)
    f = of(rows)
    e = ev(f)
    assert len(questions(rows)) == 1 and f["finding_id"] == _fid(SIGNAL, DRUG, MEDICARE, token_drug.SAME)
    assert (f["category"], f["status"], f["work_state"], f["state_rule"]) == ("info", "open", "work_now", "owner_decision"), f["state_basis"]
    # how many doses went out at the token charge, and how many can still be corrected
    assert (e["doses"], e["open"], e["passed"], e["token_cents"]) == (3, 2, 1, TOKEN)
    # what a dose is paid at the price: the middle one of the three, the insurer's part and the second payer's, and which claim it was
    assert (e["price_cents"], e["price_first_cents"], e["price_second_cents"], e["price_doses"]) == (1_200_000, 960_000, 240_000, 3)
    assert (e["price_claim"], e["price_day"], e["charge_cents"]) == (pcn(2), "2026-05-01", PRICE)
    # the claims that can still be corrected, the first to close first, each with its last day (a year from Medicare's answer) and what it would add
    assert e["claims"] == [[pcn(4), "2026-03-02", 1_199_920, "2027-03-20"], [pcn(5), "2026-09-10", 1_199_920, "2027-09-28"]]
    assert f["shortfall_cents"] == 2 * 1_199_920 and f["appeal_deadline"] == "2027-09-28"
    words = said(f)
    for w in ("3 doses", "$1.00", "$12,000.00", "$9,600.00", "$2,400.00", "2 claims", "Mar 20, 2027", "Sep 28, 2027", "gave it free", "pharmacy", "Let go"):
        assert w in words, (w, words)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_drug_always_billed_at_the_token_charge_raises_nothing(tmp_path, kind):
    """The practice never buys it: 150 units at a cent a unit, every time. Beside it, another drug that is billed both ways."""
    s = world(tmp_path, kind)
    for n in range(20, 26):
        answer(s, tmp_path, n, 150, 120, "2026-09-28", dos=f"2026-09-{n - 10}", units=150, code=OTHER_DRUG)
    assert [f["procedure_code"] for f in questions(run(s, today=TODAY))] == [DRUG]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_price_no_insurer_paid_is_no_price(tmp_path, kind):
    """Billed at its price and refused, or paid and taken back: nothing shows what a dose is paid, so there is nothing to ask."""
    s = _store(tmp_path, kind)
    tokens(s, tmp_path)
    answer(s, tmp_path, 7, PRICE, 0, "2026-05-20", dos="2026-05-01")
    answer(s, tmp_path, 8, PRICE, 960_000, "2026-05-20", dos="2026-05-02")
    _remits(s, tmp_path, [clp(pcn(8), "W0000800", "SVC*HC:J7777*-15000.00*-9600.00**-1~DTM*472*20260502~CAS*CO*45*-5400.00~", status="22", cfi="MB",
                              dos="20260502", charge="-15000.00", paid="-9600.00")], "20260620", **KYM)
    assert not questions(run(s, today=TODAY))
    answer(s, tmp_path, 8, PRICE, 240_000, "2026-06-20", who=SECOND, cfi="12", status="2", dos="2026-05-02")      # a second payer's part alone is none either
    assert not questions(run(s, "r1b", today=TODAY))
    bought(s, tmp_path, 9, 960_000, 0, "2026-05-03", "2026-06-20")          # and one that stands is one
    assert ev(of(run(s, "r2", today=TODAY)))["price_doses"] == 1
    s.close()


@pytest.mark.parametrize("charge, units, token", [(100, 1, True), (1, 1, True), (150, 150, True), (75, 150, True), (100, 40, True),
                                                  (101, 1, False), (151, 150, False), (300, 3, False), (0, 1, False), (None, 1, False), (-100, 1, False)])
def test_a_token_charge_is_a_cent_a_unit_or_a_dollar_a_line(charge, units, token):
    assert token_drug.token(charge, units) is token


@pytest.mark.parametrize("kind", KINDS)
def test_a_cheap_drug_at_its_own_small_price_is_no_token_charge(tmp_path, kind):
    """A drug of $1.80 a unit billed once at $1.00 is a price keyed wrong, not a drug nobody bought: a token charge is a tenth of the
    practice's usual charge for a unit, or less."""
    s = _store(tmp_path, kind)
    for n in range(30, 34):
        answer(s, tmp_path, n, 180 * 4, 300, "2026-05-20", dos=f"2026-05-{n - 25:02d}", units=4, code=OTHER_DRUG)
    answer(s, tmp_path, 35, 100, 60, "2026-09-28", dos="2026-09-10", code=OTHER_DRUG)
    assert not questions(run(s, today=TODAY))
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_cent_a_unit_beside_the_same_units_at_the_price(tmp_path, kind):
    """150 units at $1.50, where 150 units at the price are paid $3,000.00 and a double dose twice that: the dose of the same size is the price."""
    s = _store(tmp_path, kind)
    for n, (units, paid) in enumerate([(150, 290_000), (150, 300_000), (150, 310_000), (300, 600_000), (300, 600_000), (300, 600_000), (300, 600_000)], 40):
        bought(s, tmp_path, n, paid, 0, f"2026-05-{n - 30:02d}", "2026-06-20", units=units, charge=4_000 * units)
    answer(s, tmp_path, 50, 150, 120, "2026-09-28", dos="2026-09-10", units=150)
    e = ev(of(run(s, today=TODAY)))
    assert (e["price_cents"], e["price_doses"], e["token_cents"], e["units"]) == (300_000, 3, 150, 150), e
    assert e["claims"] == [[pcn(50), "2026-09-10", 300_000 - 120, "2027-09-28"]]
    s.close()


def filed(s, tmp_path, n: int, cents: int, units: int, dos: str, *, code: str = DRUG) -> None:
    """The claim file of bill n: the drug with its units."""
    send(s, tmp_path, [clm837(pcn(n), [(code, usd(cents), dos.replace("-", ""), "", units)])], dos.replace("-", ""))


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("remitted", ["", "1"])
@pytest.mark.parametrize("who_says", ["the claim file", "a dose of that size", "the claim file, and an amount is left open"])
def test_a_cent_a_unit_is_no_price_where_the_remittance_names_no_units(tmp_path, kind, who_says, remitted):
    """Some insurers leave the units out of a remittance, or write one for any drug. 150 units at a cent each were read as one unit at $1.50,
    a price a hundred and fifty times the cent other doses went out at, and the owner was asked about cents (seen on 25 Dec 2026, before the
    rule was live). The claim file says the units; where there is none, a dose of as many units at a cent each does."""
    s = _store(tmp_path, kind)
    for n in (20, 21, 22):
        answer(s, tmp_path, n, 1, 1, "2026-09-28", dos=f"2026-09-{n - 10}", code=OTHER_DRUG)
    left = 15 if "left open" in who_says else 0        # (a remittance whose reasons do not add up to the charge)
    d = "20260915"
    _remits(s, tmp_path, [clp(pcn(25), "W0002500", f"SVC*HC:{OTHER_DRUG}*1.50*0.75**{remitted}~DTM*472*{d}~CAS*CO*45*{usd(75 - left)}~", dos=d, charge="1.50", paid="0.75")],
            "20260928", **SECOND)
    if "claim file" in who_says:
        filed(s, tmp_path, 25, 150, 150, "2026-09-15", code=OTHER_DRUG)
    else:
        answer(s, tmp_path, 26, 180, 144, "2026-09-28", dos="2026-09-16", units=180, code=OTHER_DRUG)
    assert not questions(run(s, today=TODAY))
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_price_is_of_the_size_the_claim_file_says(tmp_path, kind):
    """The dose at the price came back with no units: by its claim file it was 150, as the dose at a cent a unit. A dose of 300 beside it is
    of another size."""
    s = _store(tmp_path, kind)
    d = "20260510"
    _remits(s, tmp_path, [clp(pcn(40), "W0004000", f"SVC*HC:{DRUG}*6000.00*3000.00~DTM*472*{d}~CAS*CO*45*3000.00~AMT*B6*3000.00~", cfi="MB", dos=d,
                              charge="6000.00", paid="3000.00")], "20260620", **KYM)
    filed(s, tmp_path, 40, 600_000, 150, "2026-05-10")
    bought(s, tmp_path, 41, 600_000, 0, "2026-05-11", "2026-06-20", units=300, charge=1_200_000)
    answer(s, tmp_path, 50, 150, 120, "2026-09-28", dos="2026-09-10", units=150)
    e = ev(of(run(s, today=TODAY)))
    assert (e["price_cents"], e["price_doses"], e["price_same_size"], e["units"]) == (300_000, 1, True, 150), e
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_the_most_units_a_claim_file_says_count(tmp_path, kind):
    """The claim went out with 150 units and, by mistake, once with one, for the same $1.50, and the payer names no units: a cent each, and
    no price."""
    s = _store(tmp_path, kind)
    answer(s, tmp_path, 20, 1, 1, "2026-09-28", dos="2026-09-10", code=OTHER_DRUG)
    d = "20260915"
    _remits(s, tmp_path, [clp(pcn(25), "W0002500", f"SVC*HC:{OTHER_DRUG}*1.50*1.50~DTM*472*{d}~", dos=d, charge="1.50", paid="1.50")], "20260928", **SECOND)
    filed(s, tmp_path, 25, 150, 150, "2026-09-15", code=OTHER_DRUG)
    filed(s, tmp_path, 25, 150, 1, "2026-09-15", code=OTHER_DRUG)
    assert not questions(run(s, today=TODAY))
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_files_units_are_those_of_the_same_drug_and_charge(tmp_path, kind):
    """One bill, no units on its remittance. 50 units went at the price and 100, thrown away, at a cent each: 150 in all. Beside them
    another drug at the same charge as the 50 units, in 9,000 units, says nothing of this one. The dose asked about has 150 units, and neither paid
    dose is of that size: the middle one brought $32.00 a unit."""
    s = _store(tmp_path, kind)
    d, bill = "20260510", pcn(40)
    mine = [(DRUG, 200_000, 160_000, 50), (DRUG, 100, 80, 100), (OTHER_DRUG, 200_000, 160_000, 9_000)]
    _remits(s, tmp_path, [clp(bill, "W0004000", "".join(f"SVC*HC:{c}{':JW' if ch == 100 else ''}*{usd(ch)}*{usd(pd)}~DTM*472*{d}~CAS*CO*45*{usd(ch - pd)}~AMT*B6*{usd(pd)}~"
                                                        for c, ch, pd, _n in mine),
                              cfi="MB", dos=d, charge=usd(sum(x[1] for x in mine)), paid=usd(sum(x[2] for x in mine)))], "20260620", **KYM)
    send(s, tmp_path, [clm837(bill, [(c, usd(ch), d, "", n) for c, ch, _pd, n in mine])], d)
    bought(s, tmp_path, 41, 900_000, 0, "2026-05-11", "2026-06-20", units=200, charge=1_200_000)
    answer(s, tmp_path, 50, 150, 120, "2026-09-28", dos="2026-09-10", units=150)
    e = ev(of(run(s, today=TODAY)))
    assert (e["price_cents"], e["price_doses"], e["price_same_size"], e["units"], e["charge_cents"]) == (480_000, 2, False, 150, 600_000), e
    assert "reckoned by the units given" in said(of(run(s, "r2", today=TODAY)))
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_small_price_with_no_units_on_file_stays_a_price(tmp_path, kind):
    """A drug of $1.80 whose remittances name no units, and no dose of it ever went out at a cent a unit: one unit at its own price. A dose of
    200 units at that price says nothing else."""
    s = _store(tmp_path, kind)
    for n in range(30, 34):
        d = f"202605{n - 25:02d}"
        _remits(s, tmp_path, [clp(pcn(n), f"W{n:05d}00", f"SVC*HC:{OTHER_DRUG}*1.80*1.20~DTM*472*{d}~CAS*CO*45*0.60~", dos=d, charge="1.80", paid="1.20")],
                "20260620", **SECOND)
    answer(s, tmp_path, 35, 1, 1, "2026-09-28", dos="2026-09-10", code=OTHER_DRUG, who=SECOND, cfi="12")
    answer(s, tmp_path, 36, 36_000, 24_000, "2026-06-20", dos="2026-05-20", units=200, code=OTHER_DRUG, who=SECOND, cfi="12")
    e = ev(questions(run(s, today=TODAY))[0])
    assert (e["price_cents"], e["price_doses"], e["token_cents"], e["charge_cents"]) == (120, 4, 1, 180), e
    s.close()


# ----------------------------------------------------------------------------------------- what is no token dose
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("how", ["answered", "on another bill"])
def test_a_dose_corrected_since_is_not_asked_about(tmp_path, kind, how):
    """The payer answered the claim again at the price, or the dose on another bill of the same patient: only the other dose is left to ask
    about. When both are corrected, the question leaves by its own rule."""
    s = world(tmp_path, kind)
    first = of(run(s, today=TODAY))
    assert ev(first)["open"] == 2

    def correct(n: int, dos: str) -> None:
        if how == "answered":
            answer(s, tmp_path, n, PRICE, 960_000, "2026-11-20", dos=dos, claim="C024", left=240_000)
        else:
            answer(s, tmp_path, n + 100, PRICE, 960_000, "2026-11-20", dos=dos, member=f"W{n:05d}00", left=240_000)
    correct(4, "2026-03-02")
    f = of(run(s, "r2", today=TODAY))
    e = ev(f)
    assert f["finding_id"] == first["finding_id"] and [c[0] for c in e["claims"]] == [pcn(5)] and e["doses"] == 2, e
    correct(5, "2026-09-10")
    det = detect.Detector(s, run_id="r3", today=TODAY)
    det.run()
    assert not [r for r in s.query("SELECT 1 FROM findings WHERE signal=?", (SIGNAL,))]
    assert det.retired.get(first["finding_id"]) == token_drug.SETTLED and det.ema_counts[token_drug.SETTLED] == 1
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_token_line_beside_a_priced_one_is_the_same_dose(tmp_path, kind):
    """The dose is billed at its price on one line and the rest of the vial for nothing on the next: the drug was bought and billed."""
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    answer(s, tmp_path, 10, PRICE, 960_000, "2026-09-28", dos="2026-09-10", extra=line(1, 0, dos="2026-09-10", mods="JW"))
    assert not questions(run(s, today=TODAY))
    s.close()


@pytest.mark.parametrize("code, asked", [("Q4186", False), ("Q0112", False), ("99213", False), ("A4550", False), ("J3490", True), ("Q5107", True)])
def test_only_a_drugs_code_is_asked_about(tmp_path, code, asked):
    """A skin substitute, a slide, a visit and a tray are no drugs. A code that stands for any drug without one of its own is, and its question says
    to make sure that the paid doses were the same drug."""
    s = _store(tmp_path, "file")
    bought(s, tmp_path, 1, 960_000, 0, "2026-05-01", "2026-05-20", code=code)
    answer(s, tmp_path, 5, 1, 1, "2026-09-28", dos="2026-09-10", code=code)
    got = questions(run(s, today=TODAY))
    assert [f["procedure_code"] for f in got] == ([code] if asked else [])
    assert not asked or ("same drug" in said(got[0])) == (code == "J3490"), said(got[0])
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_an_answer_of_the_second_payer_alone_dates_nothing(tmp_path, kind):
    """The first payer's answer is not on file: whose claim it is and when it closes cannot be read, so the dose is counted for the run alone."""
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    answer(s, tmp_path, 11, TOKEN, 20, "2026-09-28", dos="2026-09-10", who=SECOND, cfi="12", status="2")
    det = detect.Detector(s, run_id="r1", today=TODAY)
    det.run()
    assert not by_signal({r["finding_id"]: dict(r) for r in s.query("SELECT * FROM findings")}, SIGNAL)
    assert det.ema_counts["drug_token_second_only"] == 1
    s.close()


# ----------------------------------------------------------------------------------------- payer by payer, and the last day
@pytest.mark.parametrize("kind", KINDS)
def test_each_payer_has_its_own_question_and_its_own_last_days(tmp_path, kind):
    """Humana's Medicare Advantage plan takes a corrected claim within a year of the service and never paid a dose at the price: its question says
    whose payments the price comes from. Anthem's limit is in the practice's contract: its claims are listed with no day, those of the last year."""
    s = world(tmp_path, kind)
    answer(s, tmp_path, 12, TOKEN, 100, "2026-08-20", dos="2026-08-03", who=HUM, cfi="16")
    answer(s, tmp_path, 13, TOKEN, 100, "2026-08-20", dos="2026-08-04", who=ANT, cfi="12")
    answer(s, tmp_path, 14, TOKEN, 100, "2025-08-20", dos="2025-08-04", who=ANT, cfi="12")
    rows = run(s, today=TODAY)
    assert {f["payer_group"] for f in questions(rows)} == {MEDICARE, "Humana Medicare Advantage", "Anthem / BCBS"}
    hum, ant = of(rows, "Humana Medicare Advantage"), of(rows, "Anthem / BCBS")
    assert ev(hum)["claims"] == [[pcn(12), "2026-08-03", 1_199_900, "2027-08-03"]] and hum["appeal_deadline"] == "2027-08-03"
    assert hum["title"].endswith("is paid $12,000.00 by other payers") and of(rows)["title"].endswith("is paid $12,000.00"), hum["title"]
    assert ev(hum)["price_from"] == "all" and "other payers" in said(hum) and "corrected claim" in said(hum) and "reopening" not in said(hum), said(hum)
    assert ev(ant)["claims"] == [[pcn(13), "2026-08-04", 1_199_900, None]] and ant["appeal_deadline"] is None and ant["work_state"] == "work_now"
    assert (ev(ant)["doses"], ev(ant)["open"], ev(ant)["passed"]) == (2, 1, 1) and "contract" in said(ant), said(ant)
    med = of(rows)
    assert ev(med)["price_from"] == "payer" and "reopening" in said(med) and "corrected claim (frequency 7)" not in said(med), said(med)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_dose_medicare_returned_goes_again_as_a_new_claim_within_a_year_of_the_service(tmp_path, kind):
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    answer(s, tmp_path, 15, TOKEN, 0, "2026-09-28", dos="2026-09-10", remark="N822,MA130")
    f = of(run(s, today=TODAY))
    assert ev(f)["claims"] == [[pcn(15), "2026-09-10", 1_200_000, "2027-09-10"]] and ev(f)["returned"] == 1 and "a new claim" in said(f), said(f)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_the_year_to_reopen_runs_from_medicares_first_answer(tmp_path, kind):
    """Medicare worked the claim out again in November at the same dollar: the year still runs from its first answer in March."""
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    answer(s, tmp_path, 16, TOKEN, 80, "2026-03-20", dos="2026-03-02")
    answer(s, tmp_path, 16, TOKEN, 78, "2026-11-20", dos="2026-03-02")
    assert [c[3] for c in ev(of(run(s, today=TODAY)))["claims"]] == ["2027-03-20"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_question_expires_with_its_last_claim_and_none_starts_past_it(tmp_path, kind):
    """The day after the last claim closes, the question on file is expired and says so; a first run on that day raises none."""
    s = world(tmp_path, kind)
    fid = of(run(s, today=TODAY))["finding_id"]
    late = run(s, "r2", today="2027-09-29")
    assert (late[fid]["work_state"], late[fid]["status"]) == ("expired", "open"), late[fid]["state_basis"]
    assert "past its filing window" in late[fid]["state_basis"] and ev(late[fid])["open"] == 0 and late[fid]["shortfall_cents"] == 0
    s.close()
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    s = world(fresh, kind)
    assert not questions(run(s, today="2027-09-29"))
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_where_only_the_contract_gives_the_limit_a_question_ends_a_year_after_the_last_service(tmp_path, kind):
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    answer(s, tmp_path, 13, TOKEN, 100, "2026-08-20", dos="2026-08-04", who=ANT, cfi="12")
    fid = of(run(s, today=TODAY), "Anthem / BCBS")["finding_id"]
    assert run(s, "r2", today="2027-08-04")[fid]["work_state"] == "work_now"
    assert run(s, "r3", today="2027-08-05")[fid]["work_state"] == "expired"
    s.close()


# ----------------------------------------------------------------------------------------- a person's answer
@pytest.mark.parametrize("kind", KINDS)
def test_a_persons_answer_holds_whatever_goes_out_later(tmp_path, kind):
    """The owner let it go ("the pharmacy supplies it"): patients who never had the drug at its price. New doses at the token charge, new payments and
    later runs never bring it back."""
    s = world(tmp_path, kind, same=False)
    fid = of(run(s, today=TODAY))["finding_id"]
    s.conn.execute("UPDATE findings SET status='dismissed', notes='The pharmacy supplies it', status_changed_at='2026-12-01T15:00:00+00:00' WHERE finding_id=?", (fid,))
    s.conn.commit()
    answer(s, tmp_path, 17, TOKEN, 80, "2026-12-10", dos="2026-12-02")
    bought(s, tmp_path, 18, 990_000, 247_500, "2026-12-03", "2026-12-20")
    for n, day in enumerate(("2026-12-21", "2027-03-01", "2027-10-01"), 2):
        rows = run(s, f"r{n}", today=day)
        f = of(rows)
        assert (f["finding_id"], f["status"], f["notes"]) == (fid, "dismissed", "The pharmacy supplies it"), (day, f["status"], f["notes"])
        assert f["work_state"] not in ("work_now", "waiting", "expired"), (day, f["work_state"], f["state_basis"])
    # and still when every dose is corrected later: the answer stays on file, off the lists
    for m, dos in ((4, "2026-03-02"), (5, "2026-09-10"), (6, "2025-10-06"), (17, "2026-12-02")):
        answer(s, tmp_path, m, PRICE, 960_000, "2027-02-20", dos=dos, claim="C024", left=240_000)
    run(s, "r9", today="2027-03-02")
    kept = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone())
    assert (kept["status"], kept["notes"], kept["stale"]) == ("dismissed", "The pharmacy supplies it", 1)
    # ... and for the next dose that goes out at the token charge after that
    answer(s, tmp_path, 27, TOKEN, 80, "2027-04-20", dos="2027-04-02")
    f = of(run(s, "r10", today="2027-04-21"))
    assert (f["finding_id"], f["status"], f["notes"], f["work_state"]) == (fid, "dismissed", "The pharmacy supplies it", "accepted"), f["state_basis"]
    s.close()


# ----------------------------------------------------------------------------------------- never the billers' work
@pytest.mark.parametrize("kind", KINDS)
def test_nothing_else_a_run_lists_changes(tmp_path, kind, monkeypatch):
    """The same store analysed with the rule and without it: every other item is the same, to the cent and the state."""
    def listed(sub: str, on: bool) -> dict:
        (tmp_path / sub).mkdir()
        s = world(tmp_path / sub, kind)
        answer(s, tmp_path / sub, 19, 150, 0, "2026-09-28", dos="2026-09-11", units=150, remark="N822")     # a refused token line
        with monkeypatch.context() as mp:
            if not on:
                mp.setattr(token_drug, "raise_questions", lambda det: None)
            rows = run(s, today=TODAY)
        s.close()
        return {(f["signal"], f["patient_control_number"], f["title"]): (f["shortfall_cents"], f["work_state"], f["state_rule"], f["status"])
                for f in rows.values() if f["signal"] != SIGNAL}
    with_it, without = listed("a", True), listed("b", False)
    assert with_it == without and any(p == pcn(19) for _s, p, _t in with_it), with_it


def test_a_claim_with_no_known_day_leaves_the_question_with_none(tmp_path, monkeypatch):
    """One of the two claims has a last day and the other's is in a contract: the question never expires on the first one's day, and says "the first by"."""
    s = world(tmp_path)
    real = token_drug._last_day
    monkeypatch.setattr(token_drug, "_last_day", lambda det, first, newest: dict(
        real(det, first, newest), **({"due": None, "later": None, "label": None} if newest["patient_control_number"] == pcn(5) else {})))
    f = of(run(s, today=TODAY))
    s.close()
    assert [c[3] for c in ev(f)["claims"]] == ["2027-03-20", None] and f["appeal_deadline"] is None and f["work_state"] == "work_now", ev(f)["claims"]
    st = token_drug.step(f, TODAY)
    assert "2 claims that can still be corrected, the first by Mar 20, 2027. They" in " ".join(st["steps"]) and "contract" in " ".join(st["steps"]), st["steps"]
    assert "2 claims, the first by Mar 20, 2027" in st["line"], st["line"]


def test_a_claim_whose_day_passed_since_the_run_is_counted_out_on_the_day_it_is_read(tmp_path):
    """The words are read with the day: the run saw two claims open, and the first closed in March."""
    s = world(tmp_path)
    f = of(run(s, today=TODAY))
    s.close()
    then, now = token_drug.step(f, "2027-03-20"), token_drug.step(f, "2027-03-21")
    assert (then["open"], now["open"], token_drug.step(f, "2027-09-29")["open"]) == (2, 1, 0)
    assert "2 claims, the first by Mar 20, 2027" in then["line"] and "1 claim, by Sep 28, 2027" in now["line"], (then["line"], now["line"])
    assert "$11,999.20 more" in " ".join(now["steps"]) and "2 more doses" in " ".join(now["steps"]), now["steps"]


def test_it_is_the_owners_work_with_a_label_of_its_own():
    assert SIGNAL == token_drug.SIGNAL and SIGNAL in detect.OWNER_WORK_SIGNALS and SIGNAL in states.CONTRACT
    label, to_do = insights.SIGNAL_LABELS[SIGNAL]
    assert "token" in label.lower() and "bought" in to_do and len(insights.SHORT_LABELS[SIGNAL].split()) <= 6
    assert not answer_steps.kind({"signal": SIGNAL, "category": "info", "procedure_code": DRUG, "payer_kind": "medicare"})
    assert codes.corrected_rule(MEDICARE, "medicare", "", SIGNAL)["days"] == 365


# ----------------------------------------------------------------------------------------- the pages, the export and Ask, on both hosts
@pytest.fixture
def practice_day(monkeypatch):
    clock(monkeypatch, TODAY)


def clock(monkeypatch, day: str) -> None:
    """The practice's day, as the pages read it."""
    midday = dt.datetime.fromisoformat(day + "T17:00:00+00:00")
    monkeypatch.setattr(runtime, "_utc_now", lambda: midday)


def _site(tmp_path, same: bool = True):
    s = world(tmp_path, same=same)
    fid = of(run(s, today=TODAY))["finding_id"]
    s.close()
    return str(tmp_path / "s.sqlite"), fid


def test_the_page_the_row_the_export_and_ask_say_the_same(tmp_path, monkeypatch, practice_day):
    db, fid = _site(tmp_path)
    for host, c in hosts(monkeypatch, db, tmp_path):
        lst = c.get("/api/findings", params={"category": "denial,bundling,downcoding,underpayment,owner", "live": 1, "state": "todo", "status": "all",
                                             "limit": 500}).json()
        mine = [r for r in lst["items"] if r["finding_id"] == fid]
        assert len(mine) == 1 and mine[0]["owner_work"] is True and mine[0]["shortfall_cents"] == 2_399_840, (host, mine)
        # never a biller's row, count or dollar
        out = c.get("/api/findings", params={"category": "denial,bundling,downcoding,underpayment", "live": 1, "state": "todo", "status": "all",
                                             "limit": 500}).json()
        assert not [r for r in out["items"] if r["signal"] == SIGNAL], host
        brief = c.get("/api/brief").json()
        assert (brief["owner_work"]["n"], brief["owner_work"]["cents"]) == (1, 2_399_840), (host, brief["owner_work"])
        # its page: the question, both answers, each claim's last day
        x = c.get(f"/api/findings/{fid}/explain").json()["explain"]
        nx = x["next_step"]
        act, all_ = nx["action"], " ".join([nx["action"], *nx["steps"], *nx["needs"]])
        assert nx["who"] == "Owner" and {"let_go", "copy_instructions"} <= set(nx["buttons"]), (host, nx)
        # (by the day of the next of its claims to close: test_a_drug_question_closes_dose_by_dose)
        assert "Did the practice buy" in act and DRUG in act and nx["deadline"] == "2027-03-20", (host, act, nx["deadline"])
        for w in ("$12,000.00", "$9,600.00", "$2,400.00", "reopening", "Mar 20, 2027", "Let go"):
            assert w in all_, (host, w, all_)
        # its row, the export and Ask: the same question in one line
        page = c.get(f"/api/findings/{fid}").json()["finding"]
        row = page["next_step"]
        assert row and "Did the practice buy" in row and "2 claims" in row and "Mar 20, 2027" in row and len(row) < 420, (host, len(row), row)
        table = list(csv.DictReader(io.StringIO(c.get("/api/findings.csv", params={"category": "owner", "status": "all"}).text)))
        sheet = [r for r in table if r["signal"] == SIGNAL]
        assert len(sheet) == 1 and sheet[0]["claims"] == (f"{pcn(4)} (2026-03-02, file by 2027-03-20); {pcn(5)} (2026-09-10, file by 2027-09-28)"), (host, sheet)
        got = json.dumps(ask_items.item_answer(fid), ensure_ascii=False)
        assert "Did the practice buy" in got and "$12,000.00" in got and "In EMA put the practice's price" in got, (host, got[:1500])
        assert not [p for p in map(pcn, range(1, 7)) if p in got or p in all_ + row], (host, "a claim number belongs in the drawer's table and the export")
        # the context lines are for information: a question with a line of its own is not said there again
        assert not [r for r in c.get("/api/summary").json()["info"] if r["signal"] == SIGNAL], host


def _read(s) -> None:
    """EMA's A/R report has been read (one row of another claim): a run then keeps each item's state, which the pages' figures read."""
    s.conn.execute("INSERT INTO ema_report_files (file_id, report, status, as_of, live_rows) VALUES ('ar', 'ar', 'current', ?, 1)", (TODAY,))
    s.conn.execute("INSERT INTO ema_ar (file_id, row_no, as_of, svc_year, claim_id, balance_cents) VALUES ('ar', 1, ?, '2026', 'CB0009999C017', 100)", (TODAY,))
    s.conn.commit()


def _leaves(x, at=()):
    if isinstance(x, (dict, list)):
        for k, v in (x.items() if isinstance(x, dict) else enumerate(x)):
            yield from _leaves(v, at + (str(k),))
    else:
        yield at, x


CLAIMS = "denial,bundling,downcoding,underpayment"
FIGURES = ("/api/brief", "/api/summary", "/api/progress", "/api/payers", "/api/providers", "/api/worklist/counts", "/api/alerts", "/api/results",
           "/api/results/scoreboard", "/api/ema/today", f"/api/desk?category={CLAIMS},owner&live=1&state=todo&status=all&tiles=1&tileset=all",
           f"/api/desk?category={CLAIMS}&live=1&state=todo&status=all&tiles=1&tileset=all", "/api/desk?category=underpayment,owner&live=1&status=all&tiles=1")


@pytest.mark.parametrize("day, when", [("2027-09-23", "closes in 5 days"), ("2027-09-29", "ran out"), ("2027-09-23", "let go")])
def test_every_figure_of_every_page_is_the_same_with_it_and_without_it_but_the_owners_own_line(tmp_path, monkeypatch, day, when):
    """The question is the owner's: with 5 days left on its last claim, once the claims ran out and once it is let go, no count of the billers' work, of
    what closes soon, of money at risk, lost or given up moves by an item or a cent, on either host, in the alerts or in the weekly report. Only the
    owner's own line holds it, while it is open. The same store three times: with the rule, and twice without it (what differs there is the clock's)."""
    from remitwatch.alerts import run_alerts
    from remitwatch.report import build_report
    clock(monkeypatch, day)
    seen: list[dict] = []
    for sub, on in (("with", True), ("without", False), ("again", False)):
        d = tmp_path / sub
        d.mkdir()
        s = world(d)
        for n in range(60, 67):                 # and a biller's work beside it: a procedure paid six times and refused once, its window open and closing
            answer(s, d, n, 20_000, 0 if n == 66 else 9_000, "2027-08-20", dos=f"2027-08-{n - 55:02d}", code="17110", remark="M51" if n == 66 else "")
        _read(s)
        with monkeypatch.context() as mp:
            if not on:
                mp.setattr(token_drug, "raise_questions", lambda det: None)
            run(s, today=TODAY)
            if when == "let go":
                s.conn.execute("UPDATE findings SET status='dismissed', notes='The pharmacy supplies it' WHERE signal=?", (SIGNAL,))
                s.conn.commit()
            rows = run(s, "r2", today=day)
        run_alerts(s.conn, today=day)
        # (the report's first line is its title with the minute it was made)
        got = {"mail": build_report(s, today=day).splitlines()[1:], "alerts": [tuple(r) for r in s.conn.execute("SELECT kind, title, detail FROM alerts ORDER BY 1, 2")]}
        s.close()
        assert (len(questions(rows)), any(f["signal"] != SIGNAL and f["work_state"] == "work_now" for f in rows.values())) == (int(on), True)
        for host, c in hosts(monkeypatch, str(d / "s.sqlite"), d):
            for url in FIGURES:
                r = c.get(url)
                assert r.status_code == 200, (host, url, r.text[:300])
                got.update({(host, url, *at): x for at, x in _leaves(r.json())})
        seen.append(got)
    with_it, without, again = seen
    clocks = {k for k in without.keys() | again.keys() if without.get(k, "none") != again.get(k, "none")}
    moved = {k: (without.get(k, "none"), with_it.get(k, "none")) for k in with_it.keys() | without.keys() if with_it.get(k, "none") != without.get(k, "none")} 
    moved = {k: x for k, x in moved.items() if k not in clocks and k not in ("mail", "alerts") and k[1] != "/api/alerts"}
    assert not {k: x for k, x in moved.items() if not any("owner" in str(part) for part in k)}, {k: x for k, x in moved.items() if not any("owner" in str(p) for p in k)}
    # ... nor does the alert on deadlines, but for its own part: "Contract questions for the owner", with the claims that close within the month
    news = [a for a in with_it["alerts"] if a not in without["alerts"]]
    assert [a for a in without["alerts"] if a not in with_it["alerts"]] == [] and len(news) == (when == "closes in 5 days"), news
    if news:
        kind, words, detail = news[0]
        about = json.loads(detail)
        assert kind == "DEADLINE" and words.startswith("Contract questions for the owner: 1 with $11,999 of claims reach their filing windows by "), words
        assert (about["count"], about["cents"], about["owner_work"]) == (0, 0, {"n": 1, "cents": 1_199_920}), about
    for host in ("server", "serverless"):       # ... and the page lists that one beside the others, each as it was
        listed, before = (sorted(x for k, x in got.items() if k[:2] == (host, "/api/alerts") and k[-1] == "title") for got in (with_it, without))
        assert listed == sorted(before + [a[1] for a in news]), (host, listed, before)
    lines = [x for x in with_it["mail"] if x not in without["mail"]]
    owner = {k[1].split("?")[0]: x[1] for k, x in moved.items() if k[-1] == "n"}
    if when == "closes in 5 days":
        # (the owner's line of the email, and the alert named in it)
        assert "## For the owner" in lines and f"- [high] {news[0][1]}" in lines and len(lines) == 3 and \
            any(x.startswith("Contract questions for the owner: 1, $11,999") for x in lines), lines
        assert {"/api/brief", "/api/summary", "/api/progress", "/api/results", "/api/desk"} <= set(owner) and set(owner.values()) == {1}, owner
    else:
        assert not lines and not moved, (lines, moved)


def test_let_go_on_the_page_is_an_answer(tmp_path, monkeypatch, practice_day):
    """Pressed on the site with its reason, kept through the next analysis, and out of the owner's open questions."""
    db, fid = _site(tmp_path, same=False)
    c = next(hosts(monkeypatch, db, tmp_path))[1]
    r = c.post(f"/api/findings/{fid}/status", json={"status": "dismissed", "notes": "We never buy it: the pharmacy supplies it", "seen_status": "open"}, headers=XHR)
    assert r.status_code == 200, r.text
    s = Store(db)
    answer(s, tmp_path, 17, TOKEN, 80, "2026-11-25", dos="2026-11-10")
    f = of(run(s, "r2", today=TODAY))
    assert (f["finding_id"], f["status"]) == (fid, "dismissed") and "We never buy it" in f["notes"] and f["work_state"] == "accepted", (f["status"], f["work_state"])
    s.close()
    assert c.get("/api/brief").json()["owner_work"]["n"] == 0


def test_the_drawers_table_and_the_help_text_know_the_signal():
    """The claims stand in the drawer with their last days (features.js), and the Overview's table says what the signal means."""
    static = os.path.join(os.path.dirname(token_drug.__file__), "static")
    js, page = (open(os.path.join(static, n), encoding="utf-8").read() for n in ("features.js", "index.html"))
    table = js[js.index("const drug = "):js.index("const openWindow")]
    assert SIGNAL in table and "Claims that can still be corrected" in table and "Correct by" in table
    assert re.search(rf"\b{SIGNAL}:'[^']*token charge", page)


def test_the_list_and_the_panel_in_a_browser(tmp_path):
    """The Worklist and the question's panel in Chromium, on the app itself (tests/token_drug_page.js). RW_SHOTS=<folder> keeps the picture."""
    import subprocess
    import time
    import urllib.request
    from tests.test_contract_questions import BROWSER, HERE, NODE, free_port, serve
    if not BROWSER:
        pytest.skip("needs node and Playwright for node")
    s = world(tmp_path)
    answer(s, tmp_path, 12, 100, 100, "2026-08-20", dos="2026-08-03", who=HUM, cfi="16")
    _read(s)
    run(s, today=TODAY)
    s.close()
    port = free_port()
    site = serve(str(tmp_path / "s.sqlite"), port, tmp_path)
    try:
        for _ in range(300):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1).close()
                break
            except OSError:
                time.sleep(0.1)
        r = subprocess.run([NODE, os.path.join(HERE, "token_drug_page.js"), str(port), "staff", "pw-invented-7", *filter(None, [os.environ.get("RW_SHOTS")])],
                           capture_output=True, text=True, timeout=200)
    finally:
        site.terminate()
        site.wait(timeout=10)
    assert r.stdout.strip(), r.stderr[-2000:]
    got = json.loads(r.stdout.strip().splitlines()[-1])
    assert got["wrong"] == {} and got["checks"] == 12 and r.returncode == 0, json.dumps(got["wrong"], indent=1)


@pytest.mark.parametrize("host", ["server", "copy"])
def test_a_question_whose_claims_ran_out_asks_nothing(tmp_path, ledger, host, monkeypatch):  # noqa: F811
    clock(monkeypatch, "2027-09-29")
    s = world(tmp_path)
    fid = of(run(s, today=TODAY))["finding_id"]
    run(s, "r2", today="2027-09-29")
    out = story.explain(s.conn, fid, ledger=ledger if host == "server" else None, today="2027-09-29")
    act = out["next_step"]["action"]
    assert out["verdict"]["state"] == "expired" and "Did the practice buy" not in act and "correct the charge" not in act, act
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone())
    assert "Did the practice buy" not in (appeals.next_step(f) or ""), appeals.next_step(f)
    s.close()
