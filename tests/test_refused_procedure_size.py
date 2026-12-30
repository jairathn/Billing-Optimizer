"""
What a refused procedure is worth beside the patient's other procedures of that day (the read of the list's first claims
against their raw rows, 24 Dec 2026). The payer pays the day's dearest procedure in full and every other one at its share
for a later procedure, usually half. So, whatever the reason the payer refused it for:

- beside a dearer procedure of the day, a refused procedure is worth the later procedure's share: paid, refused too, or only
  on a claim as sent (its answer is not on file), its own claim or another bill of the patient that day;
- as the day's dearest, it is worth its full price less what the payer then takes back from the procedure it had paid in
  full as the first: what the day still brings, never the full price;
- and a payment that comes later is measured by that size: paid at half as the second procedure, the refusal is settled.

A code the payer does not cut as a later procedure (an add-on, a visit, pathology, wound preparation) keeps its price.
The size says all this in a biller's words. Every claim, member number, name, amount and date here is invented; each test
runs on the server's store file and on the compact in-memory store.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.review3.r3helpers import NPI, clm, sv  # noqa: E402
from tests.test_837_sends import clm837, send  # noqa: E402
from tests.test_expected_amounts import DOS, KINDS, World, _with_clinician, ev, one_amount, usual  # noqa: E402

PLAN = {"payer": "HUMANA", "payer_id": "61101"}
MEMBER, WHO = "Z00000901", ("PATIENT901", "TEST")
CLAIM, OTHER = "CB0000901C017", "CB0000902C017"
SHAVE, BIOPSY, FREEZE = "11102", "69100", "17000"          # $120.00, $110.00 and $70.00 at this plan
REASONS = [("CO", "4", ""), ("CO", "16", "N822"), ("OA", "18", ""), ("CO", "96", "N180"), ("CO", "97", "M144"), ("CO", "236", ""),
           ("CO", "B15", "")]


def rates(w: World, *pairs: tuple[str, str], n: int = 25) -> None:
    """The plan's usual rate for each (code, amount): `n` other patients' lines paid at it."""
    claims = []
    for i, (code, amount) in enumerate(pairs):
        claims += usual(code, f"{float(amount) * 2:.2f}", amount, 100 + 30 * i, n=n, payer_cfi="16")
    w.remit(claims, "20260320", **PLAN)


def paid(code: str, amount: str, share: float = 1.0, mods: str = "", dos: str = DOS) -> str:
    """A line the plan paid at `share` of its rate `amount` (charged twice the rate)."""
    got, charge = float(amount) * share, float(amount) * 2
    return sv(code, f"{charge:.2f}", f"{got:.2f}", 1, f"CAS*CO*45*{charge - got:.2f}~", dos, allowed=f"{got:.2f}", mods=mods)


def refused(code: str, amount: str, reason: tuple[str, str, str] = ("CO", "236", ""), mods: str = "", dos: str = DOS) -> str:
    """A line the plan refused whole, for `reason` (group, code, remark), charged twice its rate `amount`."""
    group, carc, rarc = reason
    return (sv(code, f"{float(amount) * 2:.2f}", "0.00", 1, f"CAS*{group}*{carc}*{float(amount) * 2:.2f}~", dos, mods=mods)
            + (f"LQ*HE*{rarc}~" if rarc else ""))


def answer(claim: str, *lines: str, who: tuple[str, str] = WHO, member: str = MEMBER, status: str = "1", npi: str = NPI) -> str:
    """The plan's answer to one claim of the patient."""
    text = "".join(lines)
    total = sum(float(s.split("*")[3]) for s in text.split("~") if s.startswith("SVC*"))
    charge = sum(float(s.split("*")[2]) for s in text.split("~") if s.startswith("SVC*"))
    return clm(claim, status, f"{charge:.2f}", f"{total:.2f}", text, who=f"{who[0]}*{who[1]}****MI*{member}", payer_ctl="PC" + claim[4:9],
               dos=DOS).replace("*0.00*12*", "*0.00*16*", 1).replace(f"XX*{NPI}~", f"XX*{npi}~")


def sent(w: World, tmp_path, claim: str, *lines: tuple, who: tuple[str, str] = WHO, member: str = MEMBER, npi: str = NPI,
         day: str = "20260403") -> None:
    """The practice's claim as sent (837): lines of (code, rate, modifiers), charged twice the rate."""
    rows = [(code, f"{float(amount) * 2:.2f}", DOS, mods) for code, amount, mods in lines]
    send(w.store, tmp_path, [_with_clinician(clm837(claim, rows, payer=("HUMANA", "61101"), member=member, who=who), npi)], day)


def item(w: World, code: str, claim: str = CLAIM) -> dict:
    """The one item of the claim's refused line of `code`."""
    got = [r for r in w.rows("patient_control_number=? AND procedure_code=?", claim, code) if r["category"] in ("denial", "bundling")]
    assert len(got) == 1, [(r["signal"], r["shortfall_cents"], r["work_state"], r["status"]) for r in got]
    return got[0]


def size(w: World, code: str, claim: str = CLAIM) -> int:
    r = item(w, code, claim)
    assert r["expected_cents"] == r["shortfall_cents"], (r["expected_cents"], r["shortfall_cents"])
    return r["shortfall_cents"]


# ===================================================================== 1. the day's dearest procedure, beside one paid in full
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("reason", REASONS)
def test_the_days_dearest_procedure_is_worth_what_it_adds_beside_one_paid_in_full(tmp_path, kind, reason):
    """The plan paid the 69100 in full ($110.00) as the day's only procedure and refused the 11102 ($120.00), for any reason.
    Paid now, the 11102 is the day's first and the 69100 its second: $120.00 and $55.00 are $175.00 for the day, less the
    $110.00 already allowed: $65.00 (before: the full $120.00)."""
    w = World(tmp_path, kind)
    rates(w, (SHAVE, "120.00"), (BIOPSY, "110.00"))
    w.remit([answer(CLAIM, paid(BIOPSY, "110.00"), refused(SHAVE, "120.00", reason, mods="59"))], "20260420", **PLAN)
    w.run()
    assert size(w, SHAVE) == 6500, ev(item(w, SHAVE)).get("basis")
    w.store.close()


def two_prices(w: World, code: str, amount: str, start: int, n: int = 6) -> None:
    """The plan pays the code at two prices, `amount` to the physician and 85 percent of it to the physician assistant (PA), on `n`
    other patients' claims each: a refusal is sized at its own clinician's price (plan_price.class_price)."""
    np = f"{float(amount) * 0.85:.2f}"
    w.remit(usual(code, f"{float(amount) * 2:.2f}", amount, start, n=n, payer_cfi="16")
            + [c.replace(f"XX*{NPI}~", f"XX*{PA}~") for c in usual(code, f"{float(amount) * 2:.2f}", np, start + 40, n=n, payer_cfi="16")],
            "20260321", **PLAN)


PA = "1999999999"


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("beside, worth, said", [
    (paid(BIOPSY, "110.00"), 6500, "less the $55.00 the payer then takes off the 69100"),
    (paid(BIOPSY, "110.00", 0.5), 12000, None),                   # already allowed at half: nothing to take back
    (paid("14060", "900.00"), 6000, "multiple-procedure rank 2"),       # a dearer procedure: the later one's half
], ids=["the day's dearest", "beside one allowed at half", "beside a dearer one"])
def test_a_clinicians_own_price_takes_its_place_in_the_day_too(tmp_path, kind, beside, worth, said):
    """The plan pays the 11102 at two prices, $120.00 to physicians and $102.00 to PAs. The physician's 11102 was refused beside a 69100
    the plan had paid in full: the day brings $120.00 and $55.00, less the $110.00 allowed, so $65.00. Priced at the physician's own
    price, it stood in Work now for the full $120.00, as though the payer would leave the 69100 whole (three of the billers' rows,
    read by hand on 29 Dec 2026)."""
    w = World(tmp_path, kind)
    rates(w, (BIOPSY, "110.00"), ("14060", "900.00"))
    two_prices(w, SHAVE, "120.00", 400)
    w.remit([answer(CLAIM, beside, refused(SHAVE, "120.00", mods="59"))], "20260420", **PLAN)
    w.run()
    got, basis = size(w, SHAVE), str(ev(item(w, SHAVE)).get("basis"))
    assert got == worth and (said is None or said in basis), (got, basis)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_pas_own_price_can_make_the_refused_procedure_the_second(tmp_path, kind):
    """The same day under the PA, whose 11102 the plan prices at $102.00, below the 69100 it paid in full ($110.00): the 11102 is the
    day's second procedure, worth half of the PA's price, $51.00."""
    w = World(tmp_path, kind)
    rates(w, (BIOPSY, "110.00"))
    two_prices(w, SHAVE, "120.00", 400)
    w.remit([answer(CLAIM, paid(BIOPSY, "110.00"), refused(SHAVE, "120.00", mods="59"), npi=PA)], "20260420", **PLAN)
    w.run()
    got, basis = size(w, SHAVE), str(ev(item(w, SHAVE)).get("basis"))
    assert got == 5100 and "multiple-procedure rank 2" in basis, (got, basis)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("prices", ["the clinician's own", "one claim that priced it"])
def test_a_refused_line_is_worth_the_same_each_time_it_is_asked(tmp_path, kind, prices):
    """Several rules ask what one refused line is worth in a run. Its place in the day is kept from the first time: the answers after
    it left the place out, and gave the procedure's whole price."""
    w = World(tmp_path, kind)
    rates(w, (BIOPSY, "130.00"))
    if prices == "the clinician's own":
        two_prices(w, SHAVE, "120.00", 400)
    else:
        w.remit(usual(SHAVE, "240.00", "120.00", 400, n=1, payer_cfi="16"), "20260320", **PLAN)
    w.remit([answer(CLAIM, paid(BIOPSY, "130.00"), refused(SHAVE, "120.00", mods="59"))], "20260420", **PLAN)
    det = w.run()
    line = next(x for x in det.lines if x["patient_control_number"] == CLAIM and x["procedure_code"] == SHAVE)
    assert [det.line_expected(line)[0] for _ in range(3)] == [6000] * 3, [det.line_expected(line) for _ in range(3)]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_clinicians_own_price_keeps_medicares_same_day_cut_from_2027(tmp_path, kind):
    """From January 1, 2027 Medicare pays every service of a visit-and-procedure day but the dearest at 80 percent. A refused visit
    ($100.00 to physicians, $85.00 to PAs) beside a 0-day procedure of $110.00 is worth $80.00, priced at its clinician's own price too."""
    w, day = World(tmp_path, kind), "20270115"
    w.remit(usual(BIOPSY, "220.00", "110.00", 100, payer_cfi="16", dos="20270108"), "20270120", **PLAN)
    w.remit(usual("99213", "200.00", "100.00", 400, payer_cfi="16", dos="20270108")
            + [c.replace(f"XX*{NPI}~", f"XX*{PA}~") for c in usual("99213", "200.00", "85.00", 440, n=6, payer_cfi="16", dos="20270108")],
            "20270121", **PLAN)
    w.remit([answer(CLAIM, paid(BIOPSY, "110.00", dos=day), refused("99213", "100.00", ("CO", "97", ""), mods="25", dos=day))
             .replace(f"DTM*232*{DOS}~", f"DTM*232*{day}~")], "20270201", **PLAN)
    w.run(today="2027-02-10")
    got, basis = size(w, "99213"), str(ev(item(w, "99213")).get("basis"))
    assert got == 8000 and "same-day visit and procedure rule" in basis, (got, basis)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_what_the_payer_already_cut_or_refused_takes_nothing_back(tmp_path, kind):
    """Three days beside the refused 11102 ($120.00, the day's dearest).
    1. The 69100 paid in full and a second 69100 at half: the day is $120.00 + $55.00 + $55.00 less $165.00 allowed: $65.00.
    2. The 69100 already allowed at half, as a second procedure: nothing to take back, the full $120.00.
    3. The 69100 refused too: the 11102 is the first ($120.00) and the 69100 the second ($55.00)."""
    w = World(tmp_path, kind)
    rates(w, (SHAVE, "120.00"), (BIOPSY, "110.00"))
    w.remit([answer("CB0000911C017", paid(BIOPSY, "110.00"), paid(BIOPSY, "110.00", 0.5, mods="59"), refused(SHAVE, "120.00", mods="59"),
                    who=("PATIENT911", "TEST"), member="Z00000911"),
             answer("CB0000912C017", paid(BIOPSY, "110.00", 0.5), refused(SHAVE, "120.00", mods="59"), who=("PATIENT912", "TEST"),
                    member="Z00000912"),
             answer("CB0000913C017", refused(BIOPSY, "110.00"), refused(SHAVE, "120.00", mods="59"), who=("PATIENT913", "TEST"),
                    member="Z00000913")], "20260420", **PLAN)
    w.run()
    assert [size(w, SHAVE, c) for c in ("CB0000911C017", "CB0000912C017", "CB0000913C017")] == [6500, 12000, 12000]
    assert size(w, BIOPSY, "CB0000913C017") == 5500
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("other, worth, why", [
    (dict(), 6500, "the patient's other bill of that day, paid in full"),
    (dict(who=("PATIENT901", "OTHER")), 12000, "a family member under the same number"),
    (dict(npi="1999999995"), 12000, "another clinician's bill"),
])
def test_the_first_procedure_can_be_on_another_bill_of_the_day(tmp_path, kind, other, worth, why):
    """The 69100 the plan paid in full is on another bill of the patient that day: the same size as on one claim. Never for a
    bill of another person or of another clinician."""
    w = World(tmp_path, kind)
    rates(w, (SHAVE, "120.00"), (BIOPSY, "110.00"))
    w.remit([answer(CLAIM, refused(SHAVE, "120.00", mods="59")), answer(OTHER, paid(BIOPSY, "110.00"), **other)], "20260420", **PLAN)
    w.run()
    assert size(w, SHAVE) == worth, (why, ev(item(w, SHAVE)).get("basis"))
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("code, amount", [("11103", "60.00"), ("88305", "75.00"), ("99213", "95.00"), ("15004", "300.00")])
def test_a_code_the_payer_never_cuts_keeps_its_price(tmp_path, kind, code, amount):
    """An add-on, a pathology reading, a visit and a wound preparation (15004: Medicare's fee schedule cuts none of them as a
    later procedure) refused beside a dearer procedure paid in full (15260, $800.00) or a cheaper one: their own price."""
    w = World(tmp_path, kind)
    rates(w, ("15260", "800.00"), (FREEZE, "70.00"), (code, amount))
    w.remit([answer(CLAIM, paid("15260", "800.00"), refused(code, amount, ("CO", "16", "N822"), mods="25" if code == "99213" else "")),
             answer("CB0000921C017", paid(FREEZE, "70.00"), refused(code, amount, ("CO", "16", "N822"), mods="25" if code == "99213" else ""),
                    who=("PATIENT921", "TEST"), member="Z00000921")], "20260420", **PLAN)
    w.run()
    want = int(float(amount) * 100)
    assert [size(w, code, c) for c in (CLAIM, "CB0000921C017")] == [want, want]
    w.store.close()


# ===================================================================== 2. a dearer procedure only on a claim as sent
@pytest.mark.parametrize("kind", KINDS)
def test_one_of_several_same_lines_is_a_later_procedure_while_the_others_have_no_answer(tmp_path, kind):
    """The claim as sent holds the 17263 three times (one plain, two with 76); the plan's one answer on file refuses one of
    them as a duplicate (OA-18). It is the day's second or third procedure: half of $200.00 (before: $200.00)."""
    w = World(tmp_path, kind)
    rates(w, ("17263", "200.00"))
    sent(w, tmp_path, CLAIM, ("17263", "200.00", ""), ("17263", "200.00", "76"), ("17263", "200.00", "76"))
    w.remit([answer(CLAIM, refused("17263", "200.00", ("OA", "18", ""), mods="76"))], "20260420", **PLAN)
    w.run()
    assert size(w, "17263") == 10000, ev(item(w, "17263")).get("basis")
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("lines, worth", [
    ((("14060", "900.00", ""), ("17311", "700.00", "59")), 35000),       # a dearer line of the claim, its answer not on file
    ((("17000", "70.00", ""), ("17311", "700.00", "59")), 70000),        # a cheaper one: this is the day's first
    ((("88305", "70.00", ""), ("17311", "700.00", "59")), 70000),        # no procedure the payer ranks
    ((("17311", "700.00", "59"),), 70000),                                # the line alone, as answered
])
def test_a_dearer_line_of_the_claim_as_sent_makes_the_refused_one_the_second(tmp_path, kind, lines, worth):
    """The plan answered one line of the claim (17311, $700.00) and refused it; the claim's other lines have no answer on file.
    Beside a dearer 14060 the 17311 is the day's second procedure: half."""
    w = World(tmp_path, kind)
    rates(w, ("14060", "900.00"), ("17311", "700.00"), ("17000", "70.00"), ("88305", "70.00"))
    sent(w, tmp_path, CLAIM, *lines)
    w.remit([answer(CLAIM, refused("17311", "700.00", ("CO", "16", "N822"), mods="59"))], "20260420", **PLAN)
    w.run()
    assert size(w, "17311") == worth, ev(item(w, "17311")).get("basis")
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("other, worth, why", [
    (dict(), 30000, "the patient's other bill, sent and never answered, holds two dearer procedures"),
    (dict(who=("PATIENT901", "OTHER")), 60000, "a family member under the same number"),
    (dict(npi="1999999995"), 60000, "another clinician's bill"),
    (dict(member="Z00000777"), 60000, "another member number"),
])
def test_a_dearer_procedure_on_another_bill_only_sent_makes_the_refused_one_a_later_one(tmp_path, kind, other, worth, why):
    """A 17313 ($600.00) refused for its modifier (CO-4). The patient's other bill of that day, sent and not answered, holds a
    14060 and a 17311, both dearer: half."""
    w = World(tmp_path, kind)
    rates(w, ("14060", "900.00"), ("17311", "700.00"), ("17313", "600.00"))
    sent(w, tmp_path, CLAIM, ("17313", "600.00", "79"))
    sent(w, tmp_path, OTHER, ("14060", "900.00", ""), ("17311", "700.00", ""), **other)
    w.remit([answer(CLAIM, refused("17313", "600.00", ("CO", "4", ""), mods="79"))], "20260420", **PLAN)
    w.run()
    assert size(w, "17313") == worth, (why, ev(item(w, "17313")).get("basis"))
    w.store.close()


# ===================================================================== 3. a payment that comes later is measured by the same size
AGAIN = "CB0000901C018"


def at_half(code: str, amount: str, mods: str = "79", on_patient: bool = True) -> str:
    """A line the plan paid at half of its rate `amount` (charged twice the rate), a fifth of that on the patient."""
    charge, half = float(amount) * 2, float(amount) / 2
    pt = half * 0.2 if on_patient else 0.0
    return sv(code, f"{charge:.2f}", f"{half - pt:.2f}", 1, f"CAS*CO*45*{charge - half:.2f}~" + (f"CAS*PR*2*{pt:.2f}~" if pt else ""), DOS,
              allowed=f"{half:.2f}", mods=mods)


def open_items(w: World) -> list[tuple]:
    return sorted((r["patient_control_number"], r["procedure_code"], r["signal"], r["shortfall_cents"])
                  for r in w.rows("patient_control_number IN (?,?) AND status='open'", CLAIM, AGAIN))


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("later, left", [((FREEZE, "70.00"), []), ((SHAVE, "120.00"), [(AGAIN, SHAVE, "UNDERPAID_VS_OWN_RATE", 500)])])
def test_a_refused_second_procedure_paid_later_at_half_is_settled(tmp_path, kind, later, left):
    """The day's first procedure (69100, $110.00) was paid in full and the second refused for a missing detail (CO-16). Sent
    again, the plan paid it at exactly half, as the second procedure it is, a fifth of it on the patient: the refusal closes
    as paid later and nothing is left to ask for. In the second case the refused one is the dearer by $10.00: the day should
    bring $120.00 and $55.00 and brought $110.00 and $60.00, so the refusal closes too, and the $5.00 that are missing are
    the payment's own item."""
    w = World(tmp_path, kind)
    rates(w, (SHAVE, "120.00"), (BIOPSY, "110.00"), (FREEZE, "70.00"))
    w.remit([answer(CLAIM, paid(BIOPSY, "110.00"), refused(*later, ("CO", "16", "N822"), mods="59"))], "20260420", **PLAN)
    code, amount = later
    w.remit([answer(AGAIN, at_half(code, amount, mods="59"))], "20260601", **PLAN)
    w.run()
    got = item(w, code)
    assert got["payer_kind"] == "medicare_advantage" and (got["carc"], got["rarc"]) == ("16", "N822"), got["payer_kind"]
    assert (got["status"], got["work_state"]) == ("resolved", "done"), (got["status"], got["shortfall_cents"], got["hint"])
    assert open_items(w) == left, open_items(w)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("on_file", [True, False], ids=["the payment is on file", "it is not"])
def test_a_refused_second_procedure_paid_at_half_never_asks_who_paid(tmp_path, kind, on_file):
    """EMA shows the refused line paid by insurance with nothing open. With the plan's later payment at half on file the item is
    done and says so: the page still asked which payer had paid it. Only without that remittance does it send the biller to the
    payment in EMA."""
    from remitwatch import ema_reports as er
    from tests.test_expected_amounts import _ema_line
    w = World(tmp_path, kind)
    er.ensure_schema(w.store.conn)
    rates(w, (BIOPSY, "110.00"), (FREEZE, "70.00"))
    w.remit([answer(CLAIM, paid(BIOPSY, "110.00"), refused(FREEZE, "70.00", ("CO", "16", "N822"), mods="59"))], "20260420", **PLAN)
    if on_file:
        w.remit([answer(AGAIN, at_half(FREEZE, "70.00", mods="59"))], "20260601", **PLAN)
    svc = f"{DOS[:4]}-{DOS[4:6]}-{DOS[6:]}"
    _ema_line(w.store.conn, 9011, FREEZE, 3500, group="Humana Test Plan", person=7, svc=svc, charges=14000)
    w.store.conn.execute("UPDATE ema_lines SET ins_paid=2800, contractual=10500 WHERE link=9011")
    w.store.conn.execute("INSERT INTO ema_link_map (link, bill, claim_id, method, votes, total, conflict, facility) "
                         "VALUES (9011, ?, ?, 'ar', 3, 3, 0, 0)", (CLAIM[:9], CLAIM))
    w.store.conn.commit()
    w.run()
    got = item(w, FREEZE)
    asks = "look at that payment in EMA" in str(got["state_basis"])
    assert (got["work_state"], got["state_rule"] == "settled_in_ema", asks) == (("done", False, False) if on_file else ("work_now", True, True)), \
        (got["work_state"], got["state_rule"], got["state_basis"])
    w.store.close()


REPAIR, EXCISION = "13132", "11642"          # $500.00 and $240.00 at this plan


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("on_patient", [True, False], ids=["a fifth on the patient", "nothing on the patient"])
@pytest.mark.parametrize("lines", [25, 6, 3])
def test_two_procedures_refused_together_and_paid_later_at_half_leave_the_first_ones_other_half(tmp_path, kind, lines, on_patient):
    """A repair ($500.00) and an excision ($240.00), both refused CO-97; sent again with 79, the plan paid both at half. The
    excision was rightly the second procedure: settled. The repair is the day's first and is owed in full: one item for its
    other half, $250.00, which says that every procedure of that day was paid at half. So with the plan's rate resting on 25
    lines (the payment's own item carries it then) or on a few, and with or without a part on the patient: exactly half of
    its price paid by the plan closed the repair, and its other half was on no list."""
    w = World(tmp_path, kind)
    rates(w, (REPAIR, "500.00"), (EXCISION, "240.00"), n=lines)
    w.remit([answer(CLAIM, refused(REPAIR, "500.00", ("CO", "97", "M144")), refused(EXCISION, "240.00", ("CO", "97", "M144")))], "20260420", **PLAN)
    w.remit([answer(AGAIN, at_half(REPAIR, "500.00", on_patient=on_patient), at_half(EXCISION, "240.00", on_patient=on_patient))],
            "20260601", **PLAN)
    w.run()
    got = open_items(w)
    assert [(code, cents) for _claim, code, _sig, cents in got] == [(REPAIR, 25000)], got
    assert item(w, EXCISION)["status"] == "resolved"
    left = w.rows("procedure_code=? AND status='open'", REPAIR)[0]
    said = " ".join([left["title"], left["hint"] or "", str(ev(left).get("note") or ""), str(ev(left).get("basis") or "")])
    assert "every procedure of that day" in said.lower() and "in full" in said, said
    if left["signal"] != "UNDERPAID_VS_OWN_RATE":
        # the refusal itself carries the rest: its step asks for it, and never says to let it go as the contract's price
        from remitwatch import story
        nxt = story.explain(w.store.conn, left["finding_id"], today="2026-06-20")["next_step"]
        assert "$250.00 left" in nxt["action"] and "every procedure of that day at half" in nxt["action"], nxt["action"]
        assert "its contract pays" not in nxt["action"] and "under half" not in " ".join(nxt["steps"]), nxt
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("known", [1, 2])
def test_a_second_procedure_the_plan_priced_on_a_claim_or_two_takes_its_place_too(tmp_path, kind, known):
    """The same day, and the plan paid the excision in full on one or two other claims only: no usual rate, so its size comes from the few
    answers that priced it. It is still the day's second procedure: half of its price pays it (the first 200 rows of the list, read by hand
    on 24 Dec 2026: the excision stood in Work now for the half its place never brings, beside the repair that is owed the other half)."""
    w = World(tmp_path, kind)
    rates(w, (REPAIR, "500.00"), n=6)
    w.remit(usual(EXCISION, "480.00", "240.00", 400, n=known, payer_cfi="16"), "20260320", **PLAN)
    w.remit([answer(CLAIM, refused(REPAIR, "500.00", ("CO", "97", "")), refused(EXCISION, "240.00", ("CO", "97", "")))], "20260420", **PLAN)
    w.remit([answer(AGAIN, at_half(REPAIR, "500.00"), at_half(EXCISION, "240.00", on_patient=False))], "20260601", **PLAN)
    w.run()
    got = item(w, EXCISION)
    assert (got["expected_cents"], got["status"]) == (12000, "resolved"), (got["expected_cents"], got["shortfall_cents"], ev(got).get("basis"))
    assert [(code, cents) for _claim, code, _sig, cents in open_items(w)] == [(REPAIR, 25000)], open_items(w)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_two_units_of_a_procedure_priced_on_one_claim_only_are_two_places_of_the_day(tmp_path, kind):
    """Refused beside a dearer repair the plan paid in full, billed on two units: each is a later procedure of the day, at half."""
    w = World(tmp_path, kind)
    rates(w, (REPAIR, "500.00"), n=6)
    w.remit(usual(EXCISION, "480.00", "240.00", 400, n=1, payer_cfi="16"), "20260320", **PLAN)
    two = sv(EXCISION, "960.00", "0.00", 2, "CAS*CO*97*960.00**2~", DOS)
    w.remit([answer(CLAIM, paid(REPAIR, "500.00"), two)], "20260420", **PLAN)
    w.run()
    assert item(w, EXCISION)["expected_cents"] == 24000, ev(item(w, EXCISION)).get("basis")
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("lines", [25, 6])
def test_the_first_ones_other_half_closes_when_the_payer_pays_it(tmp_path, kind, lines):
    """The same day, and the plan paid the repair's other half since on one more answer: nothing is left on the list."""
    w = World(tmp_path, kind)
    rates(w, (REPAIR, "500.00"), (EXCISION, "240.00"), n=lines)
    w.remit([answer(CLAIM, refused(REPAIR, "500.00", ("CO", "97", "M144")), refused(EXCISION, "240.00", ("CO", "97", "M144")))], "20260420", **PLAN)
    w.remit([answer(AGAIN, at_half(REPAIR, "500.00", on_patient=False), at_half(EXCISION, "240.00", on_patient=False))], "20260601", **PLAN)
    w.remit([answer("CB0000901C019", paid(REPAIR, "500.00", 0.5))], "20260610", **PLAN)
    w.run()
    assert open_items(w) == [], open_items(w)
    assert item(w, REPAIR)["work_state"] == "done", item(w, REPAIR)["work_state"]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_first_procedure_paid_later_at_half_is_settled_where_another_was_paid_as_the_first_or_none_is_known(tmp_path, kind):
    """The repair refused and paid later at half, with too few lines behind its rate for an item of the payment's own.
    1. The excision of that day was paid in full: the plan took it as the first. The day misses little: closed.
    2. No other procedure is known that day: half of the price or more settles a refusal, as before."""
    w = World(tmp_path, kind)
    rates(w, (REPAIR, "500.00"), ("14060", "490.00"), n=6)
    w.remit([answer(CLAIM, paid("14060", "490.00"), refused(REPAIR, "500.00", ("CO", "16", "N822"))),
             answer("CB0000931C017", refused(REPAIR, "500.00", ("CO", "16", "N822")), who=("PATIENT931", "TEST"), member="Z00000931")],
            "20260420", **PLAN)
    w.remit([answer(AGAIN, at_half(REPAIR, "500.00", on_patient=False)),
             answer("CB0000931C018", at_half(REPAIR, "500.00", on_patient=False), who=("PATIENT931", "TEST"), member="Z00000931")],
            "20260601", **PLAN)
    w.run()
    assert [item(w, REPAIR, c)["status"] for c in (CLAIM, "CB0000931C017")] == ["resolved", "resolved"]
    w.store.close()


# ===================================================================== 4. several units, no rate of the payer's own, a claim entered again
@pytest.mark.parametrize("kind", KINDS)
def test_each_unit_of_a_refused_line_is_a_procedure_of_the_day(tmp_path, kind):
    """One refused line of three shave removals ($120.00 each): the first in full and two at half, $240.00. Beside a repair
    paid in full: all three at half, $180.00."""
    w = World(tmp_path, kind)
    rates(w, ("11301", "120.00"), (REPAIR, "500.00"))
    three = sv("11301", "900.00", "0.00", 3, "CAS*CO*16*900.00~", DOS) + "LQ*HE*N822~"
    w.remit([answer(CLAIM, three), answer("CB0000941C017", paid(REPAIR, "500.00"), three, who=("PATIENT941", "TEST"), member="Z00000941")],
            "20260420", **PLAN)
    w.run()
    assert [size(w, "11301", c) for c in (CLAIM, "CB0000941C017")] == [24000, 18000], ev(item(w, "11301")).get("basis")
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_refused_procedure_with_no_rate_of_the_payers_own_takes_its_place_too(tmp_path, kind):
    """The plan never paid an 11302: its size is the plan's own level against the fee schedule. Beside a repair paid in full it
    is the day's second procedure: half of what it is alone."""
    w = World(tmp_path, kind)
    rates(w, (REPAIR, "500.00"))
    line = sv("11302", "300.00", "0.00", 1, "CAS*CO*16*300.00~", DOS) + "LQ*HE*N822~"
    w.remit([answer(CLAIM, line), answer("CB0000951C017", paid(REPAIR, "500.00"), line, who=("PATIENT951", "TEST"), member="Z00000951")],
            "20260420", **PLAN)
    w.run()
    alone, second = size(w, "11302"), size(w, "11302", "CB0000951C017")
    assert alone > 0 and "no rate of" in ev(item(w, "11302"))["basis"], ev(item(w, "11302"))
    assert abs(2 * second - alone) <= 1, (alone, second)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("n", [0, 6, 25], ids=["no rate of its own", "six lines behind the rate", "25 lines behind the rate"])
def test_two_refused_lines_of_one_code_are_the_days_first_and_second_procedure(tmp_path, kind, n):
    """Two 17311 of one claim, both refused: one at the price of the first procedure and one at half, however many lines are
    behind the plan's rate for the code (with few or none, each was ranked by an estimate above its own price, and both came
    out as the day's second)."""
    w = World(tmp_path, kind)
    rates(w, (FREEZE, "70.00"))
    if n:
        rates_of = [usual("17311", "1400.00", "700.00", 200, n=n, payer_cfi="16")]
        w.remit(rates_of[0], "20260321", **PLAN)
    line = sv("17311", "1400.00", "0.00", 1, "CAS*CO*96*1400.00~", DOS)
    w.remit([answer(CLAIM, line, line)], "20260420", **PLAN)
    w.run()
    got = sorted(r["shortfall_cents"] for r in w.rows("procedure_code='17311' AND status='open'"))
    assert len(got) == 2 and got[1] > 0 and abs(2 * got[0] - got[1]) <= 1, got
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_three_refused_procedures_of_one_claim_are_the_days_first_and_later_ones(tmp_path, kind):
    """The read's claim with 25075 twice and 27327, all refused for a missing modifier (CO-16 with N822): the dearest counts whole and
    each of the others at half."""
    w = World(tmp_path, kind)
    rates(w, ("27327", "600.00"), ("25075", "300.00"))
    why = ("CO", "16", "N822")
    w.remit([answer(CLAIM, refused("25075", "300.00", why, mods="LT"), refused("25075", "300.00", why, mods="RT"),
                    refused("27327", "600.00", why, mods="LT"))], "20260420", **PLAN)
    w.run()
    got = sorted((r["procedure_code"], r["expected_cents"]) for r in w.rows("patient_control_number=?", CLAIM))
    assert got == [("25075", 15000), ("25075", 15000), ("27327", 60000)], got
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("other, worth, why", [
    ((("17311", "700.00", ""), ("14060", "900.00", "")), 70000, "the same claim under another number, a repair added"),
    ((("17311", "700.00", ""),), 70000, "the same claim under another number"),
    ((("14060", "900.00", ""),), 35000, "another claim of that day"),
])
def test_the_same_claim_entered_again_is_no_second_procedure(tmp_path, kind, other, worth, why):
    """The refused 17311 is also on another bill of the patient that day, sent and never answered. Where that bill holds this
    claim's own procedure it is most often the claim entered again under a new number: the 17311 keeps its price. A bill
    with another, dearer procedure only makes it the day's second."""
    w = World(tmp_path, kind)
    rates(w, ("14060", "900.00"), ("17311", "700.00"))
    sent(w, tmp_path, CLAIM, ("17311", "700.00", ""))
    sent(w, tmp_path, OTHER, *other)
    w.remit([answer(CLAIM, refused("17311", "700.00", ("CO", "16", "N822")))], "20260420", **PLAN)
    w.run()
    assert size(w, "17311") == worth, (why, ev(item(w, "17311")).get("basis"))
    w.store.close()


# ===================================================================== 5. what a biller reads
@pytest.mark.parametrize("host", ["server", "serverless"])
def test_the_item_says_why_it_is_counted_at_half_and_the_drawer_shows_the_same_amount(host, tmp_path, monkeypatch):
    """The refused 17000 ($70.00) beside the 69100 paid in full: the item, its hint and the drawer say it is counted at half
    because the payer pays the second procedure of a day at half. The refused 11102 ($120.00), the dearer one: its price less
    the $55.00 the payer then takes off the 69100. The list, the drawer, the export and Ask show one amount."""
    w = World(tmp_path, "file" if host == "server" else "compact")
    rates(w, (SHAVE, "120.00"), (BIOPSY, "110.00"), (FREEZE, "70.00"))
    w.remit([answer(CLAIM, paid(BIOPSY, "110.00"), refused(FREEZE, "70.00", mods="59")),
             answer("CB0000961C017", paid(BIOPSY, "110.00"), refused(SHAVE, "120.00", mods="59"), who=("PATIENT961", "TEST"),
                    member="Z00000961")], "20260420", **PLAN)
    w.run()
    half, first = item(w, FREEZE), item(w, SHAVE, "CB0000961C017")
    said = "ounted at half: the payer pays the second procedure of a day at half"
    assert said in half["hint"] and said in ev(half)["basis"], (half["hint"], ev(half)["basis"])
    assert "69100" in half["hint"] and "$110.00" in half["hint"], half["hint"]
    assert "$55.00" in first["hint"] and "69100" in first["hint"] and "second procedure of a day at half" in first["hint"], first["hint"]
    from remitwatch import story
    for r, want in ((half, ("half of the payer's usual $70.00 for 17000", "69100")), (first, ("$120.00", "less the $55.00", "69100"))):
        nxt = story.explain(w.store.conn, r["finding_id"], today="2026-06-01")["next_step"]
        assert nxt["expected_cents"] == r["shortfall_cents"], nxt
        assert all(x in nxt["expected_basis"] for x in want), nxt["expected_basis"]
    got = one_amount(w, host, tmp_path, monkeypatch, first["finding_id"], today="2026-06-01")
    assert got == {"list": 6500, "drawer": 6500, "export": 6500, "ask": 6500}, got


# ===================================================================== the charge an insurer prints as "allowed" on a refused line
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("group,why", [("CO", "16"), ("PR", "227"), ("PR", "204"), ("OA", "18")])
def test_the_charge_printed_as_allowed_on_a_refused_line_is_no_price(tmp_path, kind, group, why):
    """Some insurers print the whole charge as the amount allowed on a line they refuse. Three such answers for a visit charged at $300.00
    outvoted the one that paid it at $150.00, so a refusal of the same visit was listed at the charge (30 Dec 2026)."""
    w = World(tmp_path, kind)
    w.remit(usual("99204", "300.00", "150.00", 100, n=1, payer_cfi="16"), "20260320", **PLAN)
    for n in range(3):
        line = sv("99204", "300.00", "0.00", 1, f"CAS*{group}*{why}*300.00~", DOS, allowed="300.00")
        w.remit([answer(f"CB000095{n}C017", line, who=(f"PATIENT95{n}", "TEST"), member=f"Z0000095{n}")], "20260410", **PLAN)
    w.remit([answer(CLAIM, refused("99204", "150.00", ("CO", "16", "N822")))], "20260420", **PLAN)
    w.run()
    assert size(w, "99204") == 15000, ev(item(w, "99204")).get("basis")
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_code_only_refused_lines_print_an_amount_for_has_no_price_of_the_payers(tmp_path, kind):
    """Nobody paid the visit yet: the charge three refusals print as allowed is not what the payer pays for it, and is not said to be. A visit left
    whole to the patient's deductible at $150.00 is a price."""
    w = World(tmp_path, kind)
    for n in range(3):
        line = sv("99204", "300.00", "0.00", 1, "CAS*PR*227*300.00~", DOS, allowed="300.00")
        w.remit([answer(f"CB000095{n}C017", line, who=(f"PATIENT95{n}", "TEST"), member=f"Z0000095{n}")], "20260410", **PLAN)
    w.remit([answer(CLAIM, refused("99204", "150.00", ("CO", "16", "N822")))], "20260420", **PLAN)
    w.run()
    r = item(w, "99204")
    assert (r["expected_cents"] or 0) < 30000 and "own price for 99204" not in (ev(r).get("basis") or ""), (r["expected_cents"], ev(r).get("basis"))
    line = sv("99204", "300.00", "0.00", 1, "CAS*CO*45*150.00~CAS*PR*1*150.00~", DOS, allowed="150.00")
    w.remit([answer("CB0000960C017", line, who=("PATIENT960", "TEST"), member="Z00000960")], "20260421", **PLAN)
    w.run(run_id="r2")
    assert size(w, "99204") == 15000, ev(item(w, "99204")).get("basis")
    w.store.close()
