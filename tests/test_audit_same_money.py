"""
The weekly self-audit counts the money the lists count: it drops no line without a word, and a line is worth in it what
detection's item for it is worth. The release review found where the two differed:

- H6: EMA voided a claim and entered it again under the same bill. The never-answered rule left the whole service out, since
  one of its EMA claims was voided, so the claim that stands, its balance open and never answered, was in no figure.
- H25: the first payer first answered as the second payer (CO-22), then paid as the first and left a share. The rule for a
  second payer never billed read the first payer's own earlier answer as the second payer's, so the share was in no figure.
- H21: the next payer answered with $0 as the second payer, the way it always does, on a remittance EMA never posted. No line,
  no figure and no note said so. The audit also added the share that payer put on its own deductible to the share the first
  payer left: the same money twice.
- H19, H20: the first payer's payment is known to EMA alone. The audit counted all of EMA's balance as the second payer's
  share, where detection's item is worth no more than the first payer's allowed amount leaves, and counted a balance of
  cents as a line.
- H22: a payer answered some lines of a claim and left one out. Detection waits 60 days for the rest before it lists that
  line. The audit called it a gap no list held from the day the claim's own answer was due.

Invented data only (the builders of tests/test_selfcheck.py, tests/test_audit_money_rules.py,
tests/test_detect_second_payer_more.py and tests/test_detect_line_left_out.py). Every rule is tested on the server's file
store, the serverless host's compact store and that store's image opened again.
"""
from __future__ import annotations

import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import selfcheck as sc  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests import test_detect_line_left_out as left_out  # noqa: E402
from tests.test_audit_money_rules import _env, audit, gaps, kind, usual  # noqa: E402,F401  (kind, _env: fixtures)
from tests.test_detect_second_payer_more import (P, SEC, adj, ar, charge, ema_claim, first_payer, late, patient_paid, pay,  # noqa: E402,F401
                                                 w)  # (w: a fixture)
from tests.test_selfcheck import add_item, ema_line, payment, remit  # noqa: E402

D = dt.date
SVC = "2026-03-02"
UNANSWERED = "unanswered_in_filing_limit"


def lines(c, category: str | None = None) -> list[tuple]:
    """Every line of the audit's newest run (of one category): (its list, its key, its cents, the item that holds it)."""
    return sorted((lst, x["key"], x["cents"], x["finding_id"]) for lst in ("gap", "listed", "held", "unseen", "past_window")
                  for x in gaps(c, lst=lst) if category in (None, x["category"]))


# ============================================================================ H6: a claim EMA voided and entered again
BILL_81 = "ZZ00T0081"
KEY_81 = f"{BILL_81}|{SVC}|99213"
VOIDED = dict(charges=0, ins_charges=0, balance=0, status_class="void")


def _entered_again(c, voided: dict | None = None, **stands) -> None:
    """Bill 81's visit: EMA's claim 800, charged on March 3 and voided, and claim 801, charged on March 10 under the same bill,
    never answered. Testcare usually pays $90 of the $150 visit."""
    usual(c, paid=90)
    ema_line(c, 800, svc=SVC, bill=BILL_81, **{**VOIDED, "first_charge_posted": "2026-03-03", **(voided or {})})
    ema_line(c, 801, svc=SVC, bill=BILL_81, **{**dict(first_charge_posted="2026-03-10"), **stands})


@pytest.mark.parametrize("voided", [
    {},                                                                                  # its charge taken back
    dict(charges=15000, ins_charges=15000, balance=15000),                               # its charge not taken back yet
    dict(ins_answer_rows=1),                                                             # its payer had answered it
    dict(payer_group="Cigna", primary_payer="CIGNA TEST PLAN"),                          # entered under the wrong payer first
], ids=["taken_back", "still_charged", "answered", "another_payer"])
def test_a_claim_entered_again_after_a_void_and_never_answered_is_counted(kind, voided):
    """The claim that stands is never answered: $90, under its own payer, dated by its own charge. It was in no line and in no
    figure, because EMA had voided the first claim of the bill."""
    c = kind.conn
    _entered_again(c, voided)
    kind.reopen()
    a = audit(kind.conn, "2026-05-10")
    assert lines(kind.conn, UNANSWERED) == [("gap", KEY_81, 9000, None)], (lines(kind.conn), a["rows"]["never_answered"])
    ln, = gaps(kind.conn, "never_answered")
    assert (ln["payer_group"], ln["deadline"]) == ("Testcare Health", _last_day(kind, "2026-03-10")), ln


def _last_day(kind, first_charge: str) -> str:
    """The last day the audit gives the same line where EMA holds one claim for it, first charged on this day."""
    c = kind.conn
    ema_line(c, 881, svc=SVC, bill="ZZ00T0088", first_charge_posted=first_charge)
    audit(c, "2026-05-10")
    ln, = [x for x in gaps(c, "never_answered") if x["key"].startswith("ZZ00T0088")]
    return ln["deadline"]


def test_the_item_of_a_claim_entered_again_holds_its_line(kind):
    c = kind.conn
    _entered_again(c)
    add_item(c, "F-801", signal="NO_ANSWER", category="denial", payer_group="Testcare Health", patient_control_number=BILL_81 + "C002",
             ema_link=801, service_date=SVC, procedure_code="99213")
    kind.reopen()
    a = audit(kind.conn, "2026-05-10")
    assert lines(kind.conn, UNANSWERED) == [("listed", KEY_81, 9000, "F-801")] and a["rows"]["never_answered"]["listed_cents"] == 9000


@pytest.mark.parametrize("stands", [
    VOIDED,                                             # voided as well: nothing stands
    dict(ins_answer_rows=1),                            # the claim that stands was answered
    dict(balance=0),                                    # nothing is open on it
    dict(facility=1),                                   # the surgery center's claim: not this rule's
], ids=["voided_too", "answered", "nothing_open", "facility"])
def test_a_claim_entered_again_that_owes_nothing_is_no_line(kind, stands):
    c = kind.conn
    _entered_again(c, dict(charges=15000, ins_charges=15000, balance=15000), **stands)
    kind.reopen()
    row = audit(kind.conn, "2026-05-10")["rows"]["never_answered"]
    assert lines(kind.conn, UNANSWERED) == [] and (row["gap_n"], row["unsized_n"], row["waiting_n"]) == (0, 0, 0), row


def test_a_claim_entered_again_no_usual_payment_sizes_shows_its_own_charge_once(kind):
    """No usual payment is on file for the code. The voided claim's charge is not taken back yet: the line shows the $150 of the
    claim that stands, not the $300 of both."""
    c = kind.conn
    ema_line(c, 800, svc=SVC, bill=BILL_81, **{**VOIDED, **dict(charges=15000, ins_charges=15000, balance=15000)})
    ema_line(c, 801, svc=SVC, bill=BILL_81, first_charge_posted="2026-03-10")
    kind.reopen()
    a = audit(kind.conn, "2026-05-10")
    row = a["rows"]["never_answered"]
    assert (row["unsized_n"], row["unsized_charge_cents"]) == (1, 15000), row


def test_a_claim_entered_again_is_listed_and_counted_alike(w):
    """The whole path. EMA voided the visit's claim of March 4 on March 18 and entered it again on March 20 under the same bill;
    Blue Cross never answered it. Detection lists the claim that stands, and the audit counts its line as listed."""
    who = dict(patient=2, secondary="", primary=P["bcbs"])
    for i in range(8):          # what Blue Cross usually pays for the visit: $90
        first_payer(w, 30 + i, last="OTHER", first="PAT" + chr(65 + i), lines=[("2026-02-02", "99213", 150, 90, [("CO", "45", 60)], {"allowed_cents": 9000})])
    rows = [charge(F.link_no(8), cpt="99213", amount=150, svc=D(2026, 3, 2), posted=D(2026, 3, 4), status="Voided", **who),
            charge(F.link_no(8), cpt="99213", amount=-150, svc=D(2026, 3, 2), posted=D(2026, 3, 18), status="Voided", **who),
            charge(F.link_no(9), cpt="99213", amount=150, svc=D(2026, 3, 2), posted=D(2026, 3, 20), status="Payment Pending", **who),
            # Blue Cross answers other claims meanwhile, so its answers are on file up to May 20
            charge(F.link_no(60), cpt="99212", amount=80, svc=D(2026, 5, 1), posted=D(2026, 5, 4), patient=3, primary=P["bcbs"]),
            pay(F.link_no(60), F.check_no(660), 60, cpt="99212", svc=D(2026, 5, 1), posted=D(2026, 5, 20), payer=P["bcbs"],
                patient=3, primary=P["bcbs"]), late(D(2026, 5, 22))]
    w.load(rows, [F.ar_row(claim=F.claim_id(8, 1), link=F.link_no(8), status="Voided", current=0.01, aging=D(2026, 3, 4),
                           svc=D(2026, 3, 2), **who),
                  F.ar_row(claim=F.claim_id(8, 2), link=F.link_no(9), status="Payment Pending", current=150, aging=D(2026, 3, 20),
                           svc=D(2026, 3, 2), **who)])
    w.run("2026-05-25")
    item, = w.items("signal = 'NO_ANSWER' AND COALESCE(stale, 0) = 0")
    assert (item["work_state"], item["ema_link"], item["shortfall_cents"]) == ("work_now", F.link_no(9), 9000), item
    sc.self_audit(w.conn, today="2026-05-25", force=True)
    assert lines(w.conn, UNANSWERED) == [("listed", f"{F.bill_id(8)}|{SVC}|99213", 9000, item["finding_id"])], lines(w.conn)


@pytest.mark.parametrize("written_down", [False, True], ids=["payment", "payment_and_reduction"])
def test_a_payment_left_on_the_voided_claim_pays_the_one_entered_again(w, written_down):
    """Blue Cross paid the visit $90 on a paper check. EMA then voided the claim and entered it again, and the payment stayed on
    the voided one. The visit is paid: detection lists no claim never answered, and the audit names no gap beside the credit."""
    for i in range(8):
        first_payer(w, 30 + i, last="OTHER", first="PAT" + chr(65 + i), lines=[("2026-02-02", "99213", 150, 90, [("CO", "45", 60)], {"allowed_cents": 9000})])
    who = dict(patient=2, secondary="", primary=P["bcbs"])
    other = dict(cpt="99212", svc=D(2026, 5, 1), patient=3, primary=P["bcbs"])
    void, stands = F.link_no(8), F.link_no(9)

    def on(n):
        return dict(cpt="99213", svc=D(2026, 3, 2), posted=D(2026, 3, n), **who)
    rows = [charge(void, amount=150, status="Voided", **on(4)), charge(void, amount=-150, status="Voided", **on(28)),
            pay(void, F.check_no(208), 90, payer=P["bcbs"], status="Voided", **on(24)),
            charge(stands, amount=150, status="Payment Pending", **on(30)),
            # Blue Cross answers other claims meanwhile, so its answers are on file up to May 20
            charge(F.link_no(60), amount=80, posted=D(2026, 5, 4), **other),
            pay(F.link_no(60), F.check_no(660), 60, posted=D(2026, 5, 20), payer=P["bcbs"], **other), late(D(2026, 5, 22))]
    if written_down:
        rows.append(adj(void, "CO-45", 60, contractual=True, payer=P["bcbs"], status="Voided", **on(24)))
    w.load(rows, [F.ar_row(claim=F.claim_id(8, 1), link=void, status="Voided", current=0.01, aging=D(2026, 3, 4), svc=D(2026, 3, 2), **who),
                  F.ar_row(claim=F.claim_id(8, 2), link=stands, status="Payment Pending", current=150, aging=D(2026, 3, 30),
                           svc=D(2026, 3, 2), **who)])
    w.run("2026-05-25")
    assert w.items("COALESCE(stale, 0) = 0 AND signal = 'NO_ANSWER'") == []
    sc.self_audit(w.conn, today="2026-05-25", force=True)
    assert lines(w.conn, UNANSWERED) == [], lines(w.conn)


# ============================================================================ H25: the first payer's own answer as second payer
SHARE_KEY = f"{F.bill_id(8)}|{SVC}|99213"
NEVER_BILLED = "secondary_not_billed"
AS_SECOND = [(SVC, "99213", 150, 0, [("CO", "22", 150)], {})]              # "another payer pays first": $0, processed as second


def _shares(w) -> list[tuple]:
    """Detection's live items for a second payer's share: (work state, cents, id)."""
    return [(f["work_state"], f["shortfall_cents"], f["finding_id"]) for f in w.items(
        "COALESCE(stale, 0) = 0 AND signal = 'SECONDARY_NOT_BILLED'")]


def _audited(w, day: str) -> list[tuple]:
    sc.self_audit(w.conn, today=day, force=True)
    return lines(w.conn, NEVER_BILLED)


@pytest.mark.parametrize("on,status", [("2026-03-20", "2"), ("2026-03-20", "3"), ("2026-04-01", "2"), ("2026-04-20", "2")],
                         ids=["before", "before_as_third", "same_day", "after"])
def test_a_share_is_counted_whatever_place_its_own_first_payer_first_gave_itself(w, on, status):
    """Blue Cross answered the visit as second payer first ($0, CO-22), then as the first: it paid $90 and left the patient's
    $30, and that payment stands. Nobody billed Cigna. Detection lists the $30, and the audit counts it as listed."""
    first_payer(w, 8, paid_on=on, status=status, trace=F.check_no(150), lines=AS_SECOND)
    first_payer(w, 8)
    w.load(ema_claim(8) + [late(D(2026, 5, 22))], [ar(8)])
    w.run("2026-05-25")
    (state, cents, fid), = _shares(w)
    assert (state, cents) == ("work_now", 3000)
    assert _audited(w, "2026-05-25") == [("listed", SHARE_KEY, 3000, fid)], lines(w.conn)


def test_a_first_payer_that_took_its_payment_back_to_pay_second_leaves_no_share(w):
    """Blue Cross paid as the first payer, took that back on April 20 and answered as the second: Cigna pays first, so no share of
    Blue Cross's is left to bill. No item, and no line."""
    first_payer(w, 8)
    first_payer(w, 8, paid_on="2026-04-20", status="22", trace=F.check_no(160),
                lines=[(SVC, "99213", -150, -90, [("CO", "45", -30), ("PR", "2", -30)], {"allowed_cents": -12000})])
    first_payer(w, 8, paid_on="2026-04-20", status="2", trace=F.check_no(161), lines=AS_SECOND)
    w.load(ema_claim(8) + [late(D(2026, 5, 22))], [ar(8)])
    w.run("2026-05-25")
    assert _shares(w) == [] and _audited(w, "2026-05-25") == [], lines(w.conn)


@pytest.mark.parametrize("status", ["2", "3", "20", "21"])
def test_a_first_payer_that_only_ever_paid_as_the_second_leaves_no_share(w, status):
    """EMA names Blue Cross as the first payer, but Blue Cross paid its $90 as the second: another payer comes first, so the $30
    it left is not a second payer's to pay. Detection lists nothing, and the audit counts nothing."""
    first_payer(w, 8, status=status)
    w.load(ema_claim(8) + [late(D(2026, 5, 22))], [ar(8)])
    w.run("2026-05-25")
    assert _shares(w) == [] and _audited(w, "2026-05-25") == [], lines(w.conn)


@pytest.mark.parametrize("paid,why", [(30, [("CO", "45", 30), ("OA", "23", 90)]), (0, [("CO", "45", 30), ("OA", "23", 90), ("PR", "1", 30)])],
                         ids=["paid", "on_the_patient"])
def test_the_patients_other_plan_with_the_same_company_answers_the_share(w, paid, why):
    """Blue Cross paid the visit first and left $30; the patient's other Blue Cross plan answered a month later as the second
    payer: it paid the $30, or put it on its own deductible. The share is answered. It was listed to bill to Cigna, and counted
    as never billed."""
    first_payer(w, 8)
    first_payer(w, 8, paid_on="2026-04-20", status="2", trace=F.check_no(170), lines=[(SVC, "99213", 150, paid, why, {"allowed_cents": 12000})])
    w.load(ema_claim(8) + [late(D(2026, 5, 22))], [ar(8)])
    w.run("2026-05-25")
    assert _shares(w) == [] and _audited(w, "2026-05-25") == [], lines(w.conn)


def test_another_payers_answer_as_second_still_answers_the_share(w):
    """Cigna answered as the second payer and paid the $30: nothing to bill."""
    first_payer(w, 8)
    first_payer(w, 8, paid_on="2026-04-20", status="2", trace=F.check_no(170), payer="CIGNA TEST",
                lines=[(SVC, "99213", 150, 30, [("OA", "23", 120)], {})])
    w.load(ema_claim(8) + [late(D(2026, 5, 22))], [ar(8)])
    w.run("2026-05-25")
    assert _shares(w) == [] and _audited(w, "2026-05-25") == [], lines(w.conn)


# ============================================================================ H21: the next payer's $0 answer
# Cigna's $0 answer to the visit: the $30 Blue Cross left put on Cigna's own deductible, or refused for want of information
OWN_DEDUCTIBLE = [(SVC, "99213", 150, 0, [("CO", "45", 120), ("PR", "1", 30)], {"allowed_cents": 3000})]
REFUSED = [(SVC, "99213", 150, 0, [("CO", "16", 30), ("OA", "23", 120)], {})]
ANSWERS = [("2026-04-24", "1"), ("2026-04-24", "2"), ("2026-04-24", "3"), ("2026-03-20", "2")]
ANSWER_IDS = ["as_the_first", "as_the_second", "as_the_third", "as_the_second_before_the_first_paid"]


def _answered_with_0(w, on: str, status: str, said: list, rows: list = (), ema: dict | None = None, current: float = 30) -> dict:
    """Blue Cross paid $90 of the visit and left the patient's $30; Cigna, second on file, answered with $0 on a remittance EMA
    never posted. The audit's second payer row of May 25, with its notes."""
    first_payer(w, 8)
    first_payer(w, 8, paid_on=on, status=status, trace=F.check_no(170), payer="CIGNA TEST", lines=said)
    w.load(ema_claim(8, **(ema or {})) + [*rows, late(D(2026, 5, 22))], [ar(8, current=current)])
    w.run("2026-05-25")
    sc.self_audit(w.conn, today="2026-05-25", force=True)
    return next(r for r in sc.money_table(w.conn, "2026-05-25")["latest"]["rows"] if r["key"] == "second_payer")


@pytest.mark.parametrize("on,status", ANSWERS, ids=ANSWER_IDS)
def test_a_next_payers_0_answer_is_named_in_the_row_whatever_place_it_gave_itself(w, on, status):
    """Cigna answered, so nobody lists the $30, and nobody sees a wrong answer. The row names it with its dollars, as
    docs/OPERATIONS.md says, also where Cigna answered as the second payer (claim status 2 or 3): the way it always does. That
    answer was in no line, no figure and no note."""
    row = _answered_with_0(w, on, status, OWN_DEDUCTIBLE)
    assert _shares(w) == [] and lines(w.conn) == [], lines(w.conn)
    assert (row["second_zero_n"], row["second_zero_cents"]) == (1, 3000), row
    assert any(n.startswith("$30 on 1 line the next payer answered with $0") for n in row["notes"]), row["notes"]


@pytest.mark.parametrize("on,status", ANSWERS[:2], ids=ANSWER_IDS[:2])
def test_the_item_on_a_next_payers_denial_works_the_0_answer_the_row_names(w, on, status):
    """Cigna refused the $30 for want of information, and detection lists that denial. The row says an item works it, the same
    whatever place Cigna gave itself."""
    row = _answered_with_0(w, on, status, REFUSED)
    assert [(f["signal"], f["work_state"], f["shortfall_cents"]) for f in w.items("COALESCE(stale, 0) = 0")] == [
        ("DENIED_MISSING_INFO", "work_now", 3000)]
    held = [r for r in sc.money_table(w.conn, "2026-05-25")["latest"]["rows"] if r["key"] == "denials" and r["listed_n"]]
    assert held or (row["second_zero_n"], row["second_zero_cents"], row["second_zero_held_n"]) == (1, 3000, 1), row


@pytest.mark.parametrize("on,status", ANSWERS, ids=ANSWER_IDS)
def test_a_next_payers_own_deductible_is_never_added_to_the_share_it_answered(w, on, status):
    """EMA never posted Blue Cross's write-down, so its balance is $60. Cigna put the same $30 on its own deductible: that is the
    $30 Blue Cross left, said once more. The row names $30. It named $60."""
    row = _answered_with_0(w, on, status, OWN_DEDUCTIBLE, ema=dict(co45=0), current=60)
    assert (row["second_zero_n"], row["second_zero_cents"]) == (1, 3000), row


def test_a_share_is_worth_what_its_first_payer_left_not_what_a_next_payer_said_before_it(w):
    """Cigna first answered as if it paid first: $0, the $30 on its deductible. Then Blue Cross paid as the first and left $30, and
    nobody billed Cigna again. Detection lists $30. EMA's balance is $60, and the audit counted $60 of it as listed."""
    _answered_with_0(w, "2026-03-20", "1", OWN_DEDUCTIBLE, ema=dict(co45=0), current=60)
    (state, cents, fid), = _shares(w)
    assert (state, cents) == ("work_now", 3000)
    assert lines(w.conn, NEVER_BILLED) == [("listed", SHARE_KEY, 3000, fid)], lines(w.conn)


@pytest.mark.parametrize("on,status", [("2026-03-20", "1"), *ANSWERS], ids=["as_the_first_before_the_first_paid", *ANSWER_IDS])
def test_a_share_the_patient_paid_is_nobodys_though_the_next_payer_named_it_too(w, on, status):
    """The patient paid the $30, so nothing is left for Cigna. Cigna's own $30 beside it is the same money: no gap, and nothing to
    name in the row."""
    row = _answered_with_0(w, on, status, OWN_DEDUCTIBLE, rows=[patient_paid(8, 3000, posted=D(2026, 5, 1))], current=0.01)
    assert _shares(w) == [] and lines(w.conn) == [], lines(w.conn)
    assert row["second_zero_n"] == 0, row


# ============================================================================ H19, H20: a share known to EMA alone
IN_EMA = dict(on_link=True, secondary=SEC, primary=P["bcbs"])


@pytest.mark.parametrize("claim,patient,cents", [
    (dict(allowed=120), 0, 3000),                           # EMA's balance is the share: $150, less $90 paid and $30 written down
    (dict(co45=None, allowed=120), 0, 3000),                # EMA posted no write-down: $60 open, $30 of it the share
    (dict(co45=None, allowed=120), 1200, 1800),             # and the patient paid $12 of it
    (dict(co45=None, allowed=90), 0, 0),                    # Blue Cross allowed what it paid: no share, though $60 is open
    (dict(co45=None), 0, 6000),                             # EMA's posting has no allowed amount: the balance is all there is
    (dict(co45=59.5), 0, 0),                                # 50 cents open: no one's work
], ids=["written_down", "no_write_down", "patient_paid_some", "allowed_what_it_paid", "no_allowed_amount", "cents"])
def test_a_share_known_to_ema_alone_is_worth_what_its_item_is(w, claim, patient, cents):
    """Blue Cross's $90 for the $150 visit is in EMA alone (no remittance of it on file), and nobody billed Cigna. The audit
    counts what detection's item is worth, as listed, and no line where detection makes no item."""
    w.load(ema_claim(8, **claim) + ([patient_paid(8, patient, **IN_EMA)] if patient else []) + [late(D(2026, 5, 19))])
    w.run("2026-05-20")
    assert [(st, c) for st, c, _f in _shares(w)] == ([("work_now", cents)] if cents else []), _shares(w)
    want = [("listed", f"link:{F.link_no(8)}|{SVC}|99213", cents, _shares(w)[0][2])] if cents else []
    assert _audited(w, "2026-05-20") == want, lines(w.conn)


def _paid_in_ema_alone(c, link: int, allowed: int, paid: int = 9000, balance: int = 6000, **kw) -> None:
    """EMA claim `link` of bill 90's visit: Testcare paid $90 on April 3 by a check no 835 carries, allowing `allowed`; Cigna is
    the second payer on file."""
    ema_line(c, link, svc=SVC, bill="ZZ00T0090", primary_payer="TESTCARE HEALTH", secondary_payer="CIGNA TEST PLAN", ins_paid=paid,
             balance=balance, contractual=0, last_ins_paid="2026-04-03", first_ins_posting="2026-04-03", ins_answer_rows=1,
             **{**dict(status_class="pending", allowed=allowed), **kw})
    payment(c, link, "2026-04-03", paid, svc=SVC, check="PAPER-9")
    c.execute("UPDATE ema_line_payments SET allowed = ? WHERE link = ?", (allowed, link))
    c.commit()


def test_a_voided_claims_allowed_amount_never_raises_the_share_of_the_one_that_stands(kind):
    """EMA voided the visit's first claim, taking Testcare's payment off it, and entered it again: the $30 its allowed amount
    leaves is counted once, never up to the $60 EMA shows open."""
    c = kind.conn
    _paid_in_ema_alone(c, 890, 12000, paid=0, balance=0, charges=0, ins_charges=0, status_class="void")
    _paid_in_ema_alone(c, 891, 12000)
    kind.reopen()
    audit(kind.conn, "2026-05-20")
    assert lines(kind.conn, NEVER_BILLED) == [("gap", f"ZZ00T0090|{SVC}|99213", 3000, None)], lines(kind.conn)


def test_what_the_first_payer_still_owes_comes_off_emas_balance_never_off_the_share():
    """A line of a next payer's sized from EMA keeps only what EMA's balance leaves beyond the first payer's own line on the
    service: $100 open, $60 of it the first payer's and $30 the second's by the allowed amount. Both lines stay whole. Where
    the balance leaves less than the share, the share is what it leaves."""
    def left(balance: int) -> dict:
        first = {"key": "B|d|c", "category": "denial_in_window", "cents": 6000}
        share = {"key": "B|d|c", "category": NEVER_BILLED, "cents": 3000, "basis": "ema", "balance_cents": balance}
        return {x["category"]: x["cents"] for x in sc._one_per_kind([first, share])[0]}
    assert left(10000) == {"denial_in_window": 6000, NEVER_BILLED: 3000}
    assert left(8000) == {"denial_in_window": 6000, NEVER_BILLED: 2000}
    assert left(6000) == {"denial_in_window": 6000}


# ============================================================================ H22: a line its payer left out waits 60 days
BILL_83 = "ZZ00T0083"
KEY_83 = f"{BILL_83}|{SVC}|17110"


def _answered_but_for_the_17110(c, how: str, on: str = "2026-04-20") -> None:
    """Claim 830: a visit ($150) and a 17110 ($130) of March 2, charged on March 3. Testcare paid the visit $90 on `on`, and
    said nothing of the 17110, by a remittance on file ("835") or by a check only EMA shows ("ema"). It usually pays $100 for
    a 17110."""
    usual(c, code="17110", paid=100, charge=130)
    ema_line(c, 830, svc=SVC, bill=BILL_83, primary_payer="TESTCARE HEALTH", ins_paid=9000, contractual=6000, balance=0,
             ins_answer_rows=1, first_ins_posting=on, last_ins_paid=on)
    ema_line(c, 830, svc=SVC, cpt="17110", bill=BILL_83, primary_payer="TESTCARE HEALTH", charges=13000, ins_charges=13000, balance=13000)
    payment(c, 830, on, 9000, svc=SVC, check="PAPER-9")
    if how == "835":
        remit(c, on, BILL_83 + "C001", [("99213", 150, 90, [("CO", "45", 60)], SVC)])


@pytest.mark.parametrize("how", ["835", "ema"])
def test_a_line_its_payer_left_out_waits_60_days_and_is_then_a_gap(kind, how):
    """Testcare answered the visit on April 20: the rest may still come, so the 17110 is not yet due through June 18. It is
    counted with its $100 under the waiting words. No item lists it on June 19: a gap from that day."""
    c = kind.conn
    _answered_but_for_the_17110(c, how)
    kind.reopen()
    row = audit(kind.conn, "2026-06-18")["rows"]["never_answered"]
    assert lines(kind.conn, UNANSWERED) == [] and (row["gap_n"], row["waiting_n"], row["waiting_cents"]) == (0, 1, 10000), row
    said = next(x for x in sc.money_table(kind.conn, "2026-06-18")["latest"]["rows"] if x["key"] == "never_answered")["notes"]
    assert any("1 line billed and not yet due an answer" in w and "60 days" in w and "about $100" in w for w in said), said
    row = audit(kind.conn, "2026-06-19")["rows"]["never_answered"]
    assert lines(kind.conn, UNANSWERED) == [("gap", KEY_83, 10000, None)] and row["waiting_n"] == 0, row


@pytest.mark.parametrize("how", ["835", "ema"])
def test_a_line_left_out_waits_from_the_payers_newest_answer(kind, how):
    """Testcare answered the visit on March 28 and again on April 20: the 60 days run from April 20."""
    c = kind.conn
    _answered_but_for_the_17110(c, how, on="2026-03-28")
    payment(c, 830, "2026-04-20", 500, svc=SVC, check="PAPER-10")
    if how == "835":
        remit(c, "2026-04-20", BILL_83 + "C001", [("99213", 150, 95, [("CO", "45", 55)], SVC)])
    kind.reopen()
    row = audit(kind.conn, "2026-06-18")["rows"]["never_answered"]
    assert lines(kind.conn, UNANSWERED) == [] and row["waiting_n"] == 1, row


@pytest.mark.parametrize("day,out", [("2026-06-18", "gap"), ("2026-12-15", "gap"), ("2027-08-29", "gap"), ("2027-08-30", "past_window")])
def test_only_its_own_payers_answer_makes_a_line_wait(kind, day, out):
    """The one remittance of the bill is another payer's, of April 20. Testcare has answered nothing, so there is no rest of an
    answer to wait for: the 17110 is a gap at once, and past its last day a line past its window. That day is August 29, 2027:
    no rule knows Testcare, so its first-filing limit is the longest common one, a year from the visit, and then its 180 days
    to dispute (codes.filing_rule; the hand read of 24 Dec 2026). Before, a guess of 90 days closed the line in November 2026."""
    c = kind.conn
    _answered_but_for_the_17110(c, "ema")
    c.execute("DELETE FROM ema_line_payments")
    ema_line(c, 830, svc=SVC, bill=BILL_83, primary_payer="TESTCARE HEALTH")
    remit(c, "2026-04-20", BILL_83 + "C001", [("99213", 150, 90, [("CO", "45", 60)], SVC)], payer="OTHERPLAN HEALTH", payer_id="OP001")
    kind.reopen()
    row = audit(kind.conn, day)["rows"]["never_answered"]
    assert lines(kind.conn, UNANSWERED) == [(out, KEY_83, 10000, None)] and row["waiting_n"] == 0, row


def test_the_wait_never_moves_the_last_day_of_a_line_left_out(kind):
    """The wait says when the line is listed, never how long it can be worked: its last day is the one of the same line on a
    claim nobody answered."""
    c = kind.conn
    _answered_but_for_the_17110(c, "835")
    ema_line(c, 840, svc=SVC, cpt="17110", bill="ZZ00T0084", primary_payer="TESTCARE HEALTH", charges=13000, ins_charges=13000, balance=13000)
    kind.reopen()
    audit(kind.conn, "2026-06-19")
    days = {ln["key"].split("|")[0]: ln["deadline"] for ln in gaps(kind.conn, "never_answered")}
    assert set(days) == {BILL_83, "ZZ00T0084"} and len(set(days.values())) == 1, days


@pytest.mark.parametrize("way,answer,day,reach,where", [
    ("ema", "835", "2026-06-10", "2026-06-05", "waiting"),
    ("both", "835", "2026-06-10", "2026-06-05", "waiting"),
    ("ema", "ema", "2026-05-20", "2026-05-15", "waiting"),          # EMA's posting of March 31, no remittance on file
    ("both", "ema", "2026-05-20", "2026-05-15", "waiting"),
    ("ema", "835", "2026-06-19", "2026-06-18", "listed"),           # the 60 days are over
    ("both", "835", "2026-06-19", "2026-06-19", "listed"),
    ("ema", "ema", "2026-05-30", "2026-05-28", "listed"),
    ("both", "ema", "2026-05-30", "2026-05-28", "listed"),
    ("both", "835", "2026-06-19", "2026-06-05", "feed_behind"),     # Blue Cross's remittances stop on June 5
])
@pytest.mark.parametrize("store", left_out.KINDS)
def test_the_audit_waits_for_a_line_left_out_as_the_lists_do(tmp_path, store, monkeypatch, way, answer, day, reach, where):
    """The whole path. Blue Cross answered claim 440's visit and not its 17110: by its remittance of April 20, or by EMA's
    posting of March 31. While detection waits for the rest, the audit counts the $100 as not yet due. Once it is listed, the
    audit says listed. Where Blue Cross's remittances stop before the 60 days are over, the claim file's line is on no list, and
    the audit names it as one nothing on file can judge yet."""
    s, lg = left_out._world(tmp_path, store, monkeypatch)
    left_out._rates(s, {"17110": (130, 100)})
    left_out._visit(s, lg, tmp_path, way, 440, reach=reach)
    if answer == "835":
        left_out._answer(s, 440, [left_out.PAID], on="2026-04-20")
    left_out.run(s, lg, today=day)
    s.conn.row_factory = None
    items = [f["finding_id"] for f in left_out._items(s, 440)]      # (never answered, or left unpaid where EMA alone shows the answer)
    a = audit(s.conn, day)
    row, key = a["rows"]["never_answered"], f"{F.bill_id(440)}|{SVC}|17110"
    got = (lines(s.conn, UNANSWERED), row["waiting_n"], row["waiting_cents"], [h["held_as"] for h in a["unseen_by_holding"]])
    lg.close()
    s.close()
    assert a["gaps_by_holding"] == []
    assert len(items) == (1 if where == "listed" else 0)
    assert got == {"waiting": ([], 1, 10000, []), "listed": ([("listed", key, 10000, *items)], 0, 0, []),
                   "feed_behind": ([("unseen", key, 10000, None)], 0, 0, ["feed_behind"])}[where], got
