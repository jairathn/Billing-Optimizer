"""A service the first insurer left unpaid, hidden behind the second insurer's refusal (2 Jan 2027).

A plan paid two services of a visit and posted $0.00 on the third, a repair of several hundred dollars, with no reason. Its remittance never reached
RemitWatch: only ModMed shows it. The practice had sent the claim on to Medicaid as the second insurer, which refused it whole, as a claim of its own. That
refusal was the only remittance on file for the visit, and RemitWatch took it for the first plan's answer: the repair stood on no list, though the plan
takes a dispute for a year. The site's own weekly check named it without an amount.

- A remittance of the insurer ModMed holds as the patient's second one is that insurer's word, however it filed the claim: refused (4) or as if it
  came first (1). It says nothing of what the first one decided.
- Nor is the item made from it an item of the first one's refusal.
- The first insurer's own remittance, on file, decides as before.

Invented data only; on the server's store file, the compact store and its image.
"""
from __future__ import annotations

import pytest

from remitwatch import ema_checks
from tests import ema_fixtures as F
from tests.test_detect_second_payer_more import _env, P, S, SEC, SVC, D, adj, ar, charge, first_payer, late, pay, remit, w  # noqa: F401
from tests.test_second_payer_read_by_hand import MCD

FIRST, TODAY = P["bcbs"], "2026-07-20"
REPAIR, VISIT = "13101", "99213"


def claim_in_ema(n: int = 8, *, second=MCD, zero: bool = True, primary=FIRST) -> list:
    """ModMed's claim: a visit the first plan paid, and a repair it left at $0.00 on the same check, with no reason."""
    kk = dict(patient=2, secondary=second, primary=primary, svc=SVC, status="Payment Pending")
    rows = [charge(F.link_no(n), cpt=VISIT, amount=150, **kk), charge(F.link_no(n), cpt=REPAIR, amount=360, **kk),
            pay(F.link_no(n), F.check_no(100 + n), 90, cpt=VISIT, posted=D(2026, 4, 3), payer=primary, **kk),
            adj(F.link_no(n), "CO-45", 60, cpt=VISIT, posted=D(2026, 4, 3), contractual=True, payer=primary, **kk)]
    if zero:
        rows.append(pay(F.link_no(n), F.check_no(100 + n), 0, cpt=REPAIR, posted=D(2026, 4, 3), payer=primary, **kk))
    return rows


def its_number() -> dict:
    """The A/R's row of the repair: it says which of the practice's claims ModMed's claim is."""
    return ar(8, second=MCD, current=360, cpt=REPAIR)


def medicaid(w, *, status: str = "4", on: str = "2026-05-20", payer: str = MCD, n: int = 8, lines=None) -> None:
    """The second insurer's answer to the whole claim: refused, nothing paid."""
    lines = lines or [(S, VISIT, 150, 0, [("CO", "96", 150)]), (S, REPAIR, 360, 0, [("CO", "96", 360)])]
    remit(w.s, trace=F.check_no(300 + n), paid_on=on, payer=payer, status=status,
          claims=[{"pcn": F.claim_id(n, 2), "last": "SAMPLE", "first": "DELTA", "lines": lines}])


def theirs(w) -> list:
    return [(f["signal"], f["work_state"], f["procedure_code"], f["payer_group"]) for f in w.items("COALESCE(stale, 0) = 0") if f["signal"] == "EMA_DENIED"]


@pytest.mark.parametrize("status", ["4", "2"], ids=["refused", "answered as the second"])
def test_the_service_the_first_insurer_left_unpaid_is_listed(w, status):
    medicaid(w, status=status)
    w.load(claim_in_ema() + [late(D(2026, 7, 8))], [its_number()])
    w.run(TODAY)
    assert theirs(w) == [("EMA_DENIED", "work_now", REPAIR, "Anthem / BCBS")], [(f["signal"], f["state_rule"], f["payer_group"], f["work_state"]) for f in w.items()]


def test_answered_as_if_it_came_first_it_is_no_word_of_the_first_one_either(w):
    """Two items then ask for the one sum: one of them is listed, the other waits under it."""
    medicaid(w, status="1")
    w.load(claim_in_ema() + [late(D(2026, 7, 8))], [its_number()])
    w.run(TODAY)
    got = [(f["payer_group"], f["work_state"]) for f in w.items("procedure_code = '13101' AND COALESCE(stale, 0) = 0")]
    assert sorted(got) == [("Anthem / BCBS", "waiting"), ("Medicaid KY", "work_now")], got


def test_the_first_insurers_own_remittance_decides_as_before(w):
    first_payer(w, 8, paid_on="2026-04-01", lines=[(S, VISIT, 150, 90, [("CO", "45", 60)]), (S, REPAIR, 360, 0, [("CO", "97", 360)])])
    medicaid(w)
    w.load(claim_in_ema() + [late(D(2026, 7, 8))], [its_number()])
    w.run(TODAY)
    assert theirs(w) == []
    got = [(f["signal"], f["work_state"]) for f in w.items("COALESCE(stale, 0) = 0 AND procedure_code = '13101' AND payer_group LIKE 'Anthem%'")]
    assert len(got) == 1 and got[0][1] == "work_now", got


@pytest.mark.parametrize("first, second, payer, cfi, its", [
    (FIRST, MCD, MCD, "MC", True), (FIRST, MCD, SEC, "CI", False), (FIRST, MCD, FIRST, "BL", False), (FIRST, None, MCD, "MC", False),
    (FIRST, "ANTHEM KENTUCKY MEDICAID", "ANTHEM KENTUCKY MEDICAID", "MC", False)],
    ids=["the second insurer", "a third one", "the first one", "no second one on file", "one company's two plans"])
def test_whose_remittance_it_is(w, first, second, payer, cfi, its):
    """One company answers for both its plans under either name, so its remittance can be the first plan's word."""
    assert ema_checks._its_second_insurers(w.conn, {"primary_payer": first, "secondary_payer": second}, payer, cfi) is its


def test_a_third_insurers_refusal_says_nothing_of_who_it_speaks_for(w):
    medicaid(w, payer=SEC)
    w.load(claim_in_ema() + [late(D(2026, 7, 8))], [its_number()])
    w.run(TODAY)
    assert theirs(w) == []


# ---------------------------------------------------------------------------- the second insurer paid since, and ModMed has not posted it
def deductible(n: int = 8) -> list:
    """ModMed's claim: the first plan priced the visit at $136.00, took $14.00 off and paid nothing (the patient's deductible)."""
    kk = dict(patient=2, secondary=MCD, primary=FIRST, svc=SVC, status="Denied")
    return [charge(F.link_no(n), cpt=VISIT, amount=150, **kk),
            pay(F.link_no(n), F.check_no(100 + n), 0, cpt=VISIT, posted=D(2026, 4, 3), payer=FIRST, allowed=136, **kk),
            adj(F.link_no(n), "CO-45", 14, cpt=VISIT, posted=D(2026, 4, 3), contractual=True, payer=FIRST, **kk)]


def paid_by_medicaid(w, cents: int = 32, *, on: str = "2026-07-06", code: str = VISIT, charged: int = 150, status: str = "2", n: int = 8) -> None:
    remit(w.s, trace=F.check_no(400 + n + cents), paid_on=on, payer=MCD, status=status, claims=[{"pcn": F.claim_id(n, 2), "last": "SAMPLE", "first": "DELTA",
          "lines": [(S, code, charged, cents, [("CO", "45", charged - 14 - cents), ("OA", "23", 14)])]}])


def listed(w) -> list:
    return sorted((f["signal"], f["payer_group"]) for f in w.items("COALESCE(stale, 0) = 0 AND work_state IN ('work_now', 'waiting')"))


def test_what_the_first_insurer_left_to_the_patient_is_asked_of_the_second_one_once(w):
    """Medicaid refused the claim while the first plan's answer was missing: its own item asks for the deductible. Once Medicaid has paid it at its own
    price, $32.00 of $136.00, nothing is left, though ModMed has not posted that payment. (On the real files two such visits came onto the list, with the
    step to send Medicaid the claim it had just paid.)"""
    medicaid(w, lines=[(S, VISIT, 150, 0, [("CO", "22", 150)])])
    w.load(deductible() + [late(D(2026, 7, 8))], [ar(8, second=MCD, current=136, cpt=VISIT)])
    w.run("2026-07-10")
    assert listed(w) == [("CLAIM_DENIED_UNPAID", "Medicaid KY")], listed(w)
    paid_by_medicaid(w, on="2026-07-13")
    w.run(TODAY)
    assert listed(w) == [], listed(w)


@pytest.mark.parametrize("back, left", [(0, []), (80, [("EMA_DENIED", "Anthem / BCBS")])], ids=["paid", "paid and taken back"])
def test_a_service_the_second_insurer_has_paid_since_is_no_silent_refusal(w, back, left):
    """The repair the first plan left at $0.00 with no reason: the second insurer's remittance pays $80.00 for it, and ModMed has not posted it."""
    paid_by_medicaid(w, 80, on="2026-07-01", code=REPAIR, charged=360)
    if back:
        remit(w.s, trace=F.check_no(501), paid_on="2026-07-06", payer=MCD, status="22", claims=[{"pcn": F.claim_id(8, 2), "last": "SAMPLE", "first": "DELTA",
              "lines": [(S, REPAIR, -360, -80, [("CO", "45", -266), ("OA", "23", -14)])]}])
        w.conn.execute("UPDATE claims SET claim_status_code = '2' WHERE claim_status_code = '22'")      # (some plans print a takeback as an answer of its own)
        w.conn.commit()
    w.load(claim_in_ema() + [late(D(2026, 7, 8))], [its_number()])
    w.run(TODAY)
    assert [x for x in listed(w) if x[0] == "EMA_DENIED"] == left, listed(w)
