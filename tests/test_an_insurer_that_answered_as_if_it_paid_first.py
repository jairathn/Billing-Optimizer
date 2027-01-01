"""
A second insurer that answers as if it paid first (1 Jan 2027).

The first insurer paid and left a copay or coinsurance. The claim went to the second insurer as the second one, and its answer comes back with claim status 1:
it took the claim for one nobody had paid yet, found the service not covered by its own plan (PR-96), and paid nothing. It never looked at the share. Such an
answer read as the answer to it, so the share was on no list, and once every refusal put on the patient was listed the page said to bill the patient the whole
price of a visit the first insurer had paid. In the practice's files one plan did so 33 times: it answered 22 of them again, and paid all 22, as second.

Every row is invented. Each story runs on the server's file store, the compact in-memory store, and that store's image opened again.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import actions, flags, second_payer
from tests.test_detect_second_payer_more import MED835, S, SEC, SUP, _env, ema_claim, late, pay, w  # noqa: F401
from tests.test_detect_second_payer_more import F, P, SVC
from tests.test_second_payer_read_by_hand import said, sent, state
from tests.test_the_second_payer_has_only_the_old_answer import OPEN, PAID, TODAY, _remark, agrees, back, medicare, none, one
from tests.test_words_second_payers import second_835

D = dt.date
NOT_COVERED = ("PR", "96", 150)


def first_paid(w, on="2026-05-01", lines=PAID, **kw):
    medicare(w, on, lines, **kw)


def second_said(w, *why, on="2026-05-20", status="1", payer=SEC, paid=0, remark="N130", k=1):
    """The second insurer's answer of the whole visit, by default as if it paid first."""
    tk = second_835(w, k, on, [(S, "99213", 150, paid, list(why))], status=status, payer=payer)
    if remark:
        _remark(w.s, tk, remark)
    return tk


def in_ema(w, *more, second=SEC, paid=72, co45=60):
    w.load(ema_claim(8, second=second, posted=D(2026, 5, 3), paid=paid, co45=co45, primary=P["medicare"], payer=P["medicare"]) + list(more) + [late(D(2026, 7, 8))])


def posted(on, cents=0, *, second=SEC, k=1):
    return pay(F.link_no(8), F.check_no(700 + k), cents, cpt="99213", svc=SVC, posted=on, payer=second, patient=2, secondary=second, primary=P["medicare"])


@pytest.mark.parametrize("reason", ["96", "204", "50"])
@pytest.mark.parametrize("entered", [False, True], ids=["EMA holds no answer", "EMA posted it with $0"])
def test_it_is_asked_to_work_the_claim_as_the_second_insurer(w, reason, entered):
    first_paid(w)
    second_said(w, ("PR", reason, 150))
    in_ema(w, *([posted(D(2026, 5, 22))] if entered else []))
    w.run(TODAY)
    f = one(w)
    assert state(w) == ("work_now", "second_needs_new_answer", 1800), (w.snb(), w.wiring())
    verdict, action, steps, title, basis = said(w, TODAY)
    assert action.startswith("Ask Cigna to work the claim again as the second insurer") and "($18.00, coinsurance)" in action, action
    assert f"its answer of May 20, 2026 took it for a claim nobody had paid yet (PR-{reason})" in action, action
    assert f"{MED835}'s remittance of May 1, 2026" in action + steps, (action, steps)
    assert "answered on May 20, 2026 as if it paid first" in verdict and "answered as if it paid first" in title, (verdict, title)
    assert "as if it paid first" in basis and "$18.00" in basis, basis
    for wrong in ("never billed", "nothing was left", "old answer", "earlier answer", "bill the patient $150"):
        assert wrong not in " ".join([verdict, action, steps, title, basis]), (wrong, verdict, action, steps, title, basis)
    assert flags.BILL not in flags.keys_of(f) and "new remittance" not in f["hint"], (flags.keys_of(f), f["hint"])
    assert second_payer.label(f) == ("The second payer answered as if it paid first", "Second payer answered as if first"), second_payer.label(f)
    before = json.loads(f["evidence"])["second_before"]
    assert (before["on"], before["paid"], before["known"], before["as_first"]) == ("2026-05-20", 0, 0, f"PR-{reason}"), before
    agrees(w, 1800)


def test_a_deductible_it_took_for_a_new_claim_is_asked_for_too(w):
    first_paid(w, lines=[(S, "99213", 150, 0, [("CO", "45", 60), ("PR", "1", 90)], {"allowed_cents": 9000})])
    second_said(w, NOT_COVERED)
    in_ema(w, paid=0)
    w.run(TODAY)
    one(w)
    assert state(w) == ("work_now", "second_needs_new_answer", 9000), (w.snb(), w.wiring())
    agrees(w, 9000)


SETTLED = {"it answered as the second insurer": dict(status="2"),
           "it saw what the first one had paid": dict(more=[("OA", "23", 132)], why=("PR", "96", 18)),
           "the patient had no cover with it": dict(why=("PR", "27", 150), remark=None),
           "a deductible of its own": dict(why=("PR", "1", 150), remark=None),
           "a Medicare supplement": dict(payer=SUP),
           "a Medicare supplement that covers no such service": dict(payer=SUP, why=("PR", "274", 150), remark=None)}


@pytest.mark.parametrize("case", list(SETTLED))
def test_any_other_answer_to_the_share_settles_it_as_before(w, case):
    how = dict(SETTLED[case])
    first_paid(w)
    second_said(w, how.pop("why", NOT_COVERED), *how.pop("more", []), **how)
    in_ema(w, second=how.get("payer") or SEC)
    w.run(TODAY)
    assert w.snb() == [], (w.snb(), w.wiring())


def test_a_medicaid_plan_that_follows_another_insurer_is_left_as_it_was(w):
    first_paid(w)
    second_said(w, ("CO", "96", 150), payer="KENTUCKY MEDICAID TEST")
    in_ema(w, second=P.get("medicaid", "KENTUCKY MEDICAID TEST"))
    w.run(TODAY)
    assert not [f for f in w.items(OPEN) if f["signal"] == "SECONDARY_NOT_BILLED"], w.wiring()


@pytest.mark.parametrize("paid", [18, 0], ids=["and paid", "and paid nothing"])
def test_once_it_has_answered_as_the_second_insurer_that_answer_counts(w, paid):
    first_paid(w)
    second_said(w, NOT_COVERED)
    second_said(w, ("OA", "23", 132), *([] if paid else [("PR", "1", 18)]), on="2026-06-15", status="2", paid=paid, remark=None, k=2)
    in_ema(w, posted(D(2026, 5, 22)), posted(D(2026, 6, 17), paid, k=2))
    w.run(TODAY)
    none(w)
    agrees(w)


def test_an_answer_from_before_the_first_insurers_is_the_refusal_it_always_was(w):
    """It got the claim first, by mistake, and refused it; then Medicare paid. That is the older rule's (it has only the old answer)."""
    second_said(w, NOT_COVERED, on="2026-04-10")
    first_paid(w)
    in_ema(w)
    w.run(TODAY)
    got = w.items(OPEN)
    assert len(got) == 1 and not (json.loads(got[0]["evidence"]).get("second_before") or {}).get("as_first"), [(f["signal"], f["state_rule"]) for f in got]


def test_a_payment_the_first_insurer_took_back_leaves_no_share_to_ask_for(w):
    first_paid(w)
    second_said(w, NOT_COVERED)
    medicare(w, "2026-06-01", back(PAID), status="22", k=3)
    in_ema(w)
    w.run(TODAY)
    assert not [f for f in w.items(OPEN) if f["signal"] == "SECONDARY_NOT_BILLED"], w.wiring()


# ------------------------------------------------------------------------------------------- our own claim to it is in the claim files
def our_claim(w, on="2026-06-21"):
    """The practice's own claim to the second insurer, as the second one (SBR01 S)."""
    sent(w, F.claim_id(8, 2), on, payer=SEC)
    w.conn.execute("UPDATE claims_837 SET payer_resp = 'S'")
    w.conn.commit()


def marked_billed(w, on):
    fid = w.items(OPEN)[0]["finding_id"]
    actions.apply_status(w.conn, fid, "appealed", "sent to the second insurer", None, "Biller One", at=on + "T15:00:00+00:00")
    return fid


@pytest.mark.parametrize("marked", [False, True], ids=["seen in the claim files", "marked billed by a person too"])
def test_its_answer_to_our_own_claim_never_bills_the_patient_the_whole_visit(w, marked):
    """1 Jan 2027: three rows said "Bill the patient" the whole of a visit the first insurer had paid all but a copay of, for the second insurer's
    refusal of the whole charge had come after our own claim to it."""
    first_paid(w)
    in_ema(w)
    w.run("2026-06-20")
    fid = marked_billed(w, "2026-06-20") if marked else None
    our_claim(w)
    second_said(w, NOT_COVERED, on="2026-07-01")
    w.run(TODAY)
    f = one(w)
    assert state(w) == ("work_now", "second_needs_new_answer", 1800), (w.snb(), w.wiring())
    verdict, action, steps, title, basis = said(w, TODAY)
    assert action.startswith("Ask Cigna to work the claim again as the second insurer") and "($18.00, coinsurance)" in action, action
    everything = " ".join([verdict, action, steps, title, basis])
    assert "150" not in everything and "Bill the patient" not in everything and flags.BILL not in flags.keys_of(f), everything
    assert f["status"] == ("appealed" if marked else "open") and (not marked or f["finding_id"] == fid), "a person's word stays"
    w.run("2026-07-11")
    assert state(w) == ("work_now", "second_needs_new_answer", 1800), "a second run, with nothing new to read"


def test_once_a_person_has_asked_it_again_the_row_waits_for_its_new_answer(w):
    first_paid(w)
    in_ema(w)
    our_claim(w, "2026-06-02")
    second_said(w, NOT_COVERED, on="2026-06-15")
    w.run("2026-06-20")
    assert state(w)[1] == "second_needs_new_answer", w.snb()
    marked_billed(w, "2026-06-22")
    w.run(TODAY)
    assert state(w)[0] == "waiting" and "Cigna" in one(w)["state_basis"] and "Jun 22, 2026" in one(w)["state_basis"], w.snb()
    # it answers as the second one: paid in full, and the row is finished
    second_said(w, ("OA", "23", 132), on="2026-07-20", status="2", paid=18, remark=None, k=2)
    w.run("2026-07-25")
    assert not w.items(OPEN), w.snb()


def test_it_answers_our_new_claim_the_same_way_again(w):
    """Asked again, it refuses the whole visit once more: the row comes back, and says what to ask."""
    first_paid(w)
    in_ema(w)
    our_claim(w, "2026-06-02")
    second_said(w, NOT_COVERED, on="2026-06-15")
    w.run("2026-06-20")
    marked_billed(w, "2026-06-22")
    second_said(w, NOT_COVERED, on="2026-07-05", k=2)
    w.run(TODAY)
    assert state(w) == ("work_now", "second_needs_new_answer", 1800), w.snb()
    assert "its answer of Jul 5, 2026 took it for a claim nobody had paid yet" in said(w, TODAY)[1], said(w, TODAY)[1]
