"""
A payment the payer sent to the patient (reason 100): whose money it is, and what a biller may ask the patient for.

The read of 29 Dec 2026: four visits of 2024 said "bill the patient" for $92.45 that Medicare had approved and sent to the patients. Medicare
does that on an assigned claim only where the claim said the patient had already paid (28 of its 28 such claims on file had been sent again
with the patient's payment on them). So the practice has the patient's money, or had reported their share of the visit's other services, and
either way nobody may bill the patient for Medicare's part: on an assigned claim the patient owes the deductible and the coinsurance, no more
(42 CFR 424.55). And no EMA report covered those visits, so nobody could tell from here whether the patient had paid.

- With no EMA line and no report that covers the visit it cannot be checked, whoever the payer is: its dollars show, and nobody bills a
  patient on a guess.
- Where EMA shows the line, Medicare's part is never billed to the patient: with no payment of theirs on it the practice manager decides
  whether to ask them for Medicare's, else the payment is looked up. Another payer's is billed.
- The list, the export and Ask say the same as the drawer, never the old denial's fix.

Invented patients, claims, checks and amounts only, on the file store and on the compact image.
"""
from __future__ import annotations

import pytest

from remitwatch import answer_steps, appeals, insights, states, story
from remitwatch.detect import Detector
from tests import ema_fixtures as F
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import (D, _env, adj, charge, item, later, ledger, line_key, ln, load, pay, remit, state)  # noqa: F401

LINK, CODE, TODAY = F.link_no(1), "87101", "2026-05-03"
MEDICARE = dict(payer_group="Medicare KY (CGS J15)", payer_kind="medicare", payer_name="KY MEDICARE TEST")
MEDICAID = dict(payer_group="Medicaid KY", payer_kind="medicaid", payer_name="KY MEDICAID TEST")
OTHER = dict(payer_group="Freedom Life Test", payer_kind="commercial", payer_name="FREEDOM LIFE TEST")


def _sent(store, who: dict, *, coins: float = 0, supplement: float = 0, rmk: tuple = ()) -> None:
    """The payer returned the lab test for a missing detail (CO-16), then allowed $40.00 and sent its part to the patient, leaving `coins`,
    of which a second insurer has paid `supplement`. rmk: the remarks of that second answer."""
    cfi = {"medicare": "MB", "medicaid": "MC"}.get(who["payer_kind"], "12")
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28", payer=who["payer_name"], claims=[{"pcn": F.claim_id(1), "cfi": cfi, "pccn": "PCN-A",
        "received": "2026-03-05", "lines": [ln(CODE, 60, 0, [("CO", "16", 60)], lcn="1", rmk=["MA130", "N286"])]}])
    share = [("PR", "2", coins)] if coins else []
    remit(store, trace=F.check_no(2), paid_on="2026-04-10", payer=who["payer_name"], claims=[{"pcn": F.claim_id(1), "cfi": cfi, "pccn": "PCN-B",
        "received": "2026-04-01", "lines": [ln(CODE, 60, 0, [("CO", "45", 20), ("OA", "100", 40 - coins), *share], lcn="1", allowed=40, rmk=list(rmk))]}])
    if supplement:
        remit(store, trace=F.check_no(3), paid_on="2026-04-20", payer="TEST MEDIGAP LIFE", claims=[{"pcn": F.claim_id(1), "status": "2",
            "pccn": "SUP-A", "received": "2026-04-12", "lines": [ln(CODE, 60, supplement, [("OA", "23", 60 - supplement)], lcn="1")]}])
    item(store, signal="DENIED_MISSING_INFO", carc="16", rarc="MA130,N286", actionable="correct_and_resubmit", title="Denied: missing information",
         procedure_code=CODE, billed_code=CODE, charge_cents=6000, expected_cents=4000, shortfall_cents=4000, line_key=line_key(store, tk),
         claim_key=f"{tk}-0", transaction_key=tk, payment_date="2026-03-28", appeal_deadline="2027-03-02", **who)


def _ema(store, ledger, tmp_path) -> None:
    """EMA covers the visit and shows the line open: the second answer posted at $0, nothing from the patient on it."""
    load(store, ledger, tmp_path, [charge(LINK, cpt=CODE, amount=60), pay(LINK, F.check_no(2), 0, cpt=CODE, posted=D(2026, 4, 12)),
                                   adj(LINK, "CO-45", 20, cpt=CODE, contractual=True, posted=D(2026, 4, 12)), later()])


def _drawer(store, ledger=None) -> dict:
    x = story.explain(store.conn, "F1", ledger=ledger, today=TODAY)
    return (x.get("explain") or x)["next_step"]


def _list_says(store, st: dict) -> str:
    """What the export, Ask and the item's box say, on the row as the run stores it."""
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone(), work_state=st["work_state"], state_rule=st["rule"],
             state_basis=st["state_basis"])
    return str(insights.due_now(f["signal"], f["actionable"], f["carc"], st["rule"], st["state_basis"], st["work_state"], f, TODAY)
               or appeals.next_step(f) or "")


@pytest.mark.parametrize("who", [MEDICARE, OTHER], ids=["medicare", "another_payer"])
def test_with_no_ema_report_for_the_visit_nobody_can_tell_whether_the_patient_paid(store, who):  # noqa: F811
    _sent(store, who)
    st = state(store, today=TODAY)
    assert (st["work_state"], st["rule"]) == ("cant_check", "cant_check_patient"), (st["rule"], st["state_basis"])
    assert "sent its $40.00 to the patient" in st["state_basis"] and "bill the patient" not in st["state_basis"], st["state_basis"]
    n = _drawer(store)
    words = " ".join([n["action"], *n["steps"]])
    assert n["expected_cents"] == 4000 and "$40.00" in n["action"] and "in EMA" in n["action"], n
    assert ("Never bill the patient" in words and "deductible" in words) == (who is MEDICARE), words
    assert "PR-16" not in words and "$0.00" not in words, words


def test_medicares_part_is_looked_up_never_billed_to_the_patient(store, ledger, tmp_path):  # noqa: F811
    _sent(store, MEDICARE)
    _ema(store, ledger, tmp_path)
    st = state(store, today=TODAY)
    assert (st["work_state"], st["size_cents"]) == ("work_now", 4000), (st["rule"], st["state_basis"])
    n = _drawer(store, ledger)
    for words in (st["state_basis"], n["action"], _list_says(store, st)):
        assert "bill the patient" not in words.lower() and "practice manager" in words and "no payment by the patient" in words, words
    assert "mark_billed" not in n["buttons"], n["buttons"]
    assert "their own share" not in " ".join(n["steps"]), n["steps"]          # (nothing of it was the patient's)


def test_another_payers_part_is_billed_and_the_list_says_so_too(store, ledger, tmp_path):  # noqa: F811
    """An insurer the practice has no contract with pays its member: the patient holds the money and owes it. The export and Ask said to put
    the missing detail on a new claim, the first answer's fix, weeks after the payer had paid."""
    _sent(store, OTHER)
    _ema(store, ledger, tmp_path)
    st = state(store, today=TODAY)
    assert (st["work_state"], st["rule"]) == ("work_now", "bill_patient"), (st["rule"], st["state_basis"])
    assert _drawer(store, ledger)["action"].startswith("Bill the patient $40.00"), _drawer(store, ledger)["action"]
    said = _list_says(store, st)
    assert "bill the patient" in said and "claim" not in said.lower(), said


@pytest.mark.parametrize("supplement,share", [(0, 8), (8, 0)], ids=["share_open", "share_paid_by_the_supplement"])
def test_the_patients_own_share_beside_medicares_part_is_theirs(store, ledger, tmp_path, supplement, share):  # noqa: F811
    """$32.00 of Medicare's went to the patient and $8.00 is their coinsurance: the $8.00 may be billed until the supplement pays it."""
    _sent(store, MEDICARE, coins=8, supplement=supplement)
    _ema(store, ledger, tmp_path)
    st = state(store, today=TODAY)
    n = _drawer(store, ledger)
    words = " ".join([n["action"], *n["steps"]])
    assert "sent its $32.00 to the patient" in st["state_basis"], st["state_basis"]
    assert ("$8.00" in words and "their own share" in words) == bool(share), words


def test_a_medicare_claim_the_practice_took_no_assignment_for_is_the_patients_to_pay(store, ledger, tmp_path):  # noqa: F811
    """MA28: Medicare pays the patient because the practice did not take assignment for the claim. The patient owes the practice then."""
    _sent(store, MEDICARE, rmk=("MA28",))
    _ema(store, ledger, tmp_path)
    st = state(store, today=TODAY)
    assert (st["work_state"], st["rule"]) == ("work_now", "bill_patient"), (st["rule"], st["state_basis"])
    assert _drawer(store, ledger)["action"].startswith("Bill the patient $40.00"), _drawer(store, ledger)["action"]


def test_a_medicaid_member_is_never_billed_for_what_medicaid_sent_them(store):  # noqa: F811
    _sent(store, MEDICAID)
    st = state(store, today=TODAY)
    assert (st["work_state"], st["rule"]) == ("cant_check", "cant_check_patient"), (st["rule"], st["state_basis"])
    n = _drawer(store)
    words = " ".join([n["action"], *n["steps"]])
    assert "Never bill a Medicaid member beyond the copay" in words and "next statement" not in words, words


def test_emas_line_on_file_decides_whatever_days_the_reports_say_they_cover(store, ledger, tmp_path, monkeypatch):  # noqa: F811
    """The line itself shows what is open on the visit: nothing is missing to judge it by."""
    _sent(store, MEDICARE)
    _ema(store, ledger, tmp_path)
    monkeypatch.setattr(states, "_covered", lambda ctx, svc: False)
    st = state(store, today=TODAY)
    assert (st["work_state"], st["rule"]) == ("work_now", states.SENT_TO_PATIENT_RULE), (st["rule"], st["state_basis"])


def test_a_report_that_covers_the_visit_is_enough_to_look_the_payment_up(store, ledger, tmp_path):  # noqa: F811
    """EMA's report covers the day of the visit and matches no line to this claim: whether the patient paid can be looked up in EMA today."""
    _sent(store, MEDICARE)
    load(store, ledger, tmp_path, [charge(F.link_no(8), cpt="99213", patient=2, svc=D(2026, 3, 2)), later()])
    st = state(store, today=TODAY)
    assert (st["work_state"], st["rule"]) == ("work_now", states.SENT_TO_PATIENT_RULE), (st["rule"], st["state_basis"])


def _closed_in_ema(store, ledger, tmp_path, *more, off: float = 32) -> None:
    """EMA's posting took what Medicare sent to the patient for a discount, posted the supplement's $8.00 (no remittance of it is on file) and
    closed the line. What the patient paid that day stands on the visit's other service."""
    load(store, ledger, tmp_path, [
        charge(LINK, cpt=CODE, amount=60), pay(LINK, F.check_no(2), 0, cpt=CODE, posted=D(2026, 4, 12)),
        adj(LINK, "CO-45", 20 + off, cpt=CODE, contractual=True, posted=D(2026, 4, 12)),
        pay(LINK, F.check_no(9), 8, cpt=CODE, posted=D(2026, 4, 22), payer=F.PAYERS["commercial"], secondary=F.PAYERS["commercial"], status="Resolved/Paid"),
        charge(LINK, cpt="99213", amount=90), F.production_row(payer="Patient", link=None, cpt="99213", svc=D(2026, 3, 2), posted=D(2026, 3, 9), pat_paid=90),
        *more, later()])


def _stored(store) -> dict:
    """The row as the run's own state step keeps it."""
    row = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    Detector(store, run_id="r1", today=TODAY)._set_states([row])
    return row


def test_what_ema_already_shows_is_said_not_looked_for(store, ledger, tmp_path):  # noqa: F811
    """The read of 29 Dec 2026: six Medicare payments ($450.50) had gone to the patients and EMA had closed the lines as a discount. The patients
    had paid for the visits' other services alone, and EMA shows it, so nobody has to look: the practice manager decides whether to ask them.
    The list says the $32.00 that is missing, never the supplement's paid share with it, and nothing is about sending a claim."""
    _sent(store, MEDICARE, coins=8)
    _closed_in_ema(store, ledger, tmp_path)
    row = _stored(store)
    assert (row["work_state"], row["state_rule"], row["shortfall_cents"]) == ("work_now", states.SENT_TO_PATIENT_RULE, 3200), (row["state_rule"], row["state_basis"])
    assert row["expected_cents"] == 4000 and row["title"] == "87101: Medicare KY (CGS J15) sent its payment to the patient, not to the practice", row["title"]
    assert "EMA shows no payment by the patient for it" in row["state_basis"], row["state_basis"]
    assert answer_steps.label(row) == "The payer paid the patient, not the practice" and insights.what_happened(row) == answer_steps.label(row)
    n = _drawer(store, ledger)
    assert n["action"].startswith("Tell the practice manager: Medicare KY (CGS J15) sent its $32.00 for 87101 to the patient on Apr 10, 2026"), n["action"]
    assert "EMA shows no payment by the patient for 87101" in n["action"], n["action"]
    words = " ".join(n["steps"])
    assert "Never put it on a statement as their share" in words and "their own share, may go" not in words, words
    assert "reverse EMA's write-off" not in words and "Accept this pattern" not in words and "accept_pattern" not in n["buttons"], n
    x = story.explain(store.conn, "F1", ledger=ledger, today=TODAY)
    assert (x.get("explain") or x)["verdict"]["sentence"].startswith("Paid to the patient, not to the practice: "), x


@pytest.mark.parametrize("paid", [32, 5], ids=["all_of_it", "a_part"])
def test_a_payment_of_the_patients_on_the_service_is_said_or_settles_it(store, ledger, tmp_path, paid):  # noqa: F811
    """EMA holds the patient's payment for the service itself: all Medicare sent them settles it; a part is told, and the rest is looked for."""
    _sent(store, MEDICARE, coins=8)
    _closed_in_ema(store, ledger, tmp_path, F.production_row(payer="Patient", link=None, cpt=CODE, svc=D(2026, 3, 2), posted=D(2026, 4, 25), pat_paid=paid),
                   off=32 - paid)
    st = state(store, today=TODAY)
    if paid == 32:
        assert st["work_state"] == "done", (st["rule"], st["state_basis"])
        return
    assert (st["work_state"], st["rule"], st["size_cents"]) == ("work_now", states.SENT_TO_PATIENT_RULE, 2700), (st["rule"], st["state_basis"])
    n = _drawer(store, ledger)
    assert n["action"].startswith("Look for the patient's payment of 87101 in EMA") and "EMA shows $5.00 of it" in n["action"], n["action"]


def test_what_cannot_be_checked_is_worth_what_went_to_the_patient(store):  # noqa: F811
    """No EMA report covers the visit: under "Can't be checked" the amount is still the $32.00 the patient was sent, not the denial's $40.00."""
    _sent(store, MEDICARE, coins=8, supplement=8)
    row = _stored(store)
    assert (row["work_state"], row["state_rule"], row["shortfall_cents"], row["expected_cents"]) == ("cant_check", "cant_check_patient", 3200, 4000), row
