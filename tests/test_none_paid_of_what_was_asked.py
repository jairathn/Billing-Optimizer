"""
"The payer has paid none of N earlier items like this" (story._recovery_step) told a biller that asking was pointless. N was every item
ever listed with the same payer, code and reason, though nobody had asked the payer about most of them: an item nobody worked says
nothing of what the payer does when asked (the hand read of 25 Dec 2026). It counts only the items taken back to the payer that it
answered, or had the time to answer (states.was_asked).

Every patient, claim, payer and amount is invented. Each test runs on the server's file store and on the compact in-memory image.
"""
from __future__ import annotations

import pytest

from remitwatch import states, story
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import denied, item, line_key

TODAY = "2026-06-05"
OPEN = dict(status="open", work_state="work_now", state_rule="open")
SENT = dict(status="appealed", appealed_at="2026-03-02T15:00:00+00:00", work_state="work_now", state_rule="follow_up_due")


@pytest.fixture(autouse=True)
def read_afresh():
    """The record of the patterns is worked out once a store state (states._RECOVERY_CACHE), and two tests' stores can look alike to it."""
    states._RECOVERY_CACHE.clear()
    yield
    states._RECOVERY_CACHE.clear()


def listed(s, n: int, *, start: int = 0, **kw) -> None:
    """`n` earlier items of the pattern (Anthem, 99213, CO-97)."""
    for i in range(start, start + n):
        item(s, **{**dict(finding_id=f"P{i:03d}", signal="PROCEDURE_BUNDLED", category="bundling", carc="97"), **kw})


def step(s, **kw) -> tuple[dict, str]:
    """(the payer's record for the pattern, the item's steps in one text) of a new item like the earlier ones."""
    tk = denied(s, reason=("CO", "97"))
    item(s, signal="PROCEDURE_BUNDLED", category="bundling", carc="97", line_key=line_key(s, tk), claim_key=f"{tk}-0", transaction_key=tk, **kw)
    n = story.next_step(s.conn, "F1", today=TODAY)
    return n["recovery"], " ".join(n["steps"])


def test_items_nobody_worked_do_not_say_the_payer_refuses(store):
    """Twenty-two earlier items, all still to do: nobody asked, so nothing is said of what asking brings."""
    listed(store, 22, **OPEN)
    rec, said = step(store)
    assert (rec["n"], rec["paid"], rec["asked"], rec["rate"]) == (22, 0, 0, 0.0), rec
    assert "has paid none" not in said and "unlikely" not in said, said


def test_ten_that_were_asked_and_none_paid_says_so_with_their_number(store):
    """Ten of the 22 went back to the payer and it paid none: said of those ten, never of 22."""
    listed(store, 12, **OPEN)
    listed(store, 10, start=12, **SENT)
    rec, said = step(store)
    assert (rec["n"], rec["asked"]) == (22, 10), rec
    assert ("Anthem / BCBS was asked again about 10 earlier items like this (99213 with 97) and has paid none: unless this one differs, the money is "
            "unlikely to come") in said, said


def test_nine_are_too_few_to_say_it(store):
    listed(store, 20, **OPEN)
    listed(store, 9, start=20, **SENT)
    rec, said = step(store)
    assert rec["asked"] == 9 and "has paid none" not in said, (rec, said)


@pytest.mark.parametrize("how, counts", [
    (dict(status="lost", appealed_at="2026-03-02T15:00:00+00:00", work_state="accepted", state_rule="person_lost"), 1),       # the payer said no again
    (dict(status="lost", work_state="accepted", state_rule="person_lost"), 0),                                  # given up, and never sent
    (dict(status="open", work_state="work_now", state_rule="work_answered"), 1),                                # sent outside the app, and answered
    (dict(status="open", work_state="work_now", state_rule="work_stale"), 1),                                   # ... and never answered
    (dict(status="open", work_state="work_now", state_rule=states.CORRECTED_AGAIN_RULE), 1),                    # a corrected claim refused again
    (dict(status="resolved", appealed_at="2026-03-02T15:00:00+00:00", work_state="done", state_rule="person_done"), 1),
    (dict(status="appealed", appealed_at="2026-05-28T15:00:00+00:00", work_state="waiting", state_rule="work_waiting"), 0),   # no answer due yet
    (dict(status="appealed", appealed_at="2026-03-02T15:00:00+00:00", work_state="work_now", state_rule="patient_unpaid",
          notes="Billed the patient: statement 1"), 0),                                                          # the patient's bill, no request
    (dict(status="dismissed", work_state="accepted", state_rule="person_let_go"), 0),                            # let go, never asked
    (dict(status="in_progress", work_state="work_now", state_rule="person_started"), 0),
], ids=["sent, then lost", "lost, never sent", "answered again", "no answer in time", "corrected claim refused", "sent, then done", "still waiting", "the patient billed", "let go", "started"])
def test_what_counts_as_asked(store, how, counts):
    listed(store, 6, **OPEN)
    listed(store, 1, start=6, **how)
    rec, _said = step(store)
    assert (rec["n"], rec["asked"]) == (7, counts), rec


def test_the_item_itself_is_left_out(store):
    listed(store, 6, **SENT)
    rec, _said = step(store, **SENT)
    assert (rec["n"], rec["asked"]) == (6, 6), rec


def test_a_short_payment_says_it_the_same_way(store):
    """The sentence of a short payment: said of the items the payer was asked about, not of those nobody worked."""
    short = dict(signal="UNDERPAID_VS_OWN_RATE", category="underpayment", carc=None)
    listed(store, 11, **OPEN, **short)
    f = dict(item(store, **short))
    assert story._recovery_step(f, states.recovery_of(store.conn, f)) is None
    listed(store, 10, start=11, **SENT, **short)
    said = story._recovery_step(f, states.recovery_of(store.conn, f))
    assert said == ("Anthem / BCBS was asked again about 10 earlier items like this (99213, paid short) and has paid none: unless this one differs, it is "
                    "unlikely to change the amount."), said


@pytest.mark.parametrize("group, name, paid, said", [
    ("Self-funded plan TPAs", "TESTPLAN ADMINISTRATORS", 5,
     "Payers of its kind later paid 5 of 10 earlier items like this (11102 with 96): ask TESTPLAN ADMINISTRATORS to reprocess this one the same way, and list the "
     "others still open with it in the same request."),
    ("Self-funded plan TPAs", "TESTPLAN ADMINISTRATORS", 0,
     "Payers of its kind were asked again about 10 earlier items like this (11102 with 96) and have paid none: unless this one differs, the money is unlikely to come"),
    ("Cigna", "CIGNA TEST", 5,
     "Cigna later paid 5 of 10 earlier items like this (11102 with 96): ask it to reprocess this one the same way, and list the others still open in the same request."),
], ids=["many companies, half of them paid", "many companies, none paid", "one company"])
def test_the_record_of_many_companies_is_never_told_as_one_companys(group, name, paid, said):
    """Eight earlier items of a group of plan administrators, four of them paid: the page said this very company had paid them."""
    f = {"payer_group": group, "payer_name": name, "payer_kind": "commercial", "category": "denial", "procedure_code": "11102", "carc": "96"}
    got = story._recovery_step(f, {"n": 10, "paid": paid, "rate": paid / 10, "asked": 10, "agreed": paid})
    assert got.startswith(said), got


@pytest.mark.parametrize("note, patient", [
    ("Billed the patient", True), ("Billed the patient: statement of Nov 20", True), ("Billed the patient's share", True), ("Billed the patients", True),
    ("Billed the patient's Medicare Advantage plan", False), ("Billed the patients secondary insurance", False),
    ("Billed: the right plan", False), ("Sent the letter", False), (None, False)])
def test_a_claim_to_the_patients_plan_is_no_bill_to_the_patient(note, patient):
    """A biller's own words beside Sent. A claim to the patient's plan waits for that plan's answer, not for the patient's money."""
    assert states.billed_patient_note(note) is patient

