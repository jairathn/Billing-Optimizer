"""
Money on the table, the denials the weekly self-audit counted that no one can recover (plans/progress/money-gaps.md, the
denials group): a claim the practice voided after the denial, or whose charge EMA voided, moved to another claim or
removed (DN9), and a takeback of a voided claim's payment (TB12); a reason written at the claim's level over a line the
same answer put on the patient's share (DN10); a denial paid on another bill of the same patient, by an 835 or in EMA
(DN4); a denial billed again on the same bill under the corrected code or date and paid there (DN5); a denial the payer
repeated on a later remittance, dated from its first decision where the payer's rule counts from that (DN3), and, on the
states' side, a whole claim denied again after a resend that a first analysis had listed, or a line's denial whose
service the payer denied again as a whole claim, kept in Work now under the payer's new answer's window where its window
runs from each remittance (DN3).

Invented data only (tests/test_selfcheck.py's builders): made-up claim ids, payers and amounts. Every rule test runs on the
server's file store, the compact store of the serverless host and that store's image opened again.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import selfcheck as sc  # noqa: E402
from remitwatch.detect import Detector  # noqa: E402
from tests.limits import confirm_appeal  # noqa: E402
from tests.test_audit_money_rules import (SVC, _env, _paid_then_taken, audit, denial, gaps, kind, usual)  # noqa: E402,F401
from tests.test_selfcheck import TODAY, ema_line, remit  # noqa: E402

BILL = "ZZ00T0951"
CLAIM = BILL + "C001"
KEY = f"{BILL}|{SVC}|99213"
TB_TODAY, TB_SVC = "2026-06-01", "2026-03-02"
TB_KEY = f"ZZ00T0021|{TB_SVC}|99213"


def send(c, key: str, pcn: str, day: str, freq: str = "1", codes: tuple = ("99213",), payer: str = "TESTCARE HEALTH",
         ref: str | None = None, svc: str = SVC) -> None:
    """A claim file (837) the practice sent on `day`: one $150 line per code on `svc`, `freq` its frequency (1 a new claim, 7
    a replacement, 8 a void), `ref` the payer's claim number it names."""
    from remitwatch import x12_837
    x12_837.ensure_schema(c)
    c.execute("""INSERT INTO claims_837 (claim_837_key, bht_created, patient_control_number, total_charge_cents, frequency_code,
                 payer_name, service_date, filing_indicator, original_reference_number) VALUES (?,?,?,?,?,?,?,?,?)""",
              (key, day + "T10:00:00", pcn, 15000 * len(codes), freq, payer, svc, "CI", ref))
    for j, code in enumerate(codes):
        c.execute("""INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code,
                     charge_cents, units, service_date) VALUES (?,?,?,?,?,?,?,?)""", (f"{key}L{j}", key, pcn, j + 1, code, 15000, 1, svc))
    c.commit()


def void_answer(c, line_key: str) -> None:
    """The payer's answer of this line's claim is its answer to the practice's void (CLP09 8)."""
    c.execute("UPDATE claims SET claim_frequency_code = '8' WHERE claim_key = (SELECT claim_key FROM lines WHERE line_key = ?)",
              (line_key,))
    c.commit()


def _denied(c) -> str:
    """The payer's usual $90 for 99213, and its CO-16 denial of the Sep 20 visit on Oct 1 (no item works it: a gap today)."""
    usual(c)
    return denial(c, 951, carc="16")


def _row(kind, today: str = TODAY, row: str = "denials") -> dict:
    kind.reopen()
    return audit(kind.conn, today)["rows"][row]


def _words(kind, today: str = TODAY, row: str = "denials") -> str:
    return " ".join(next(x for x in sc.money_table(kind.conn, today)["latest"]["rows"] if x["key"] == row)["notes"])


def _apart(r: dict) -> tuple:
    """(gap lines, gap dollars, lines counted apart as withdrawn, their dollars)."""
    return r["gap_n"], r["gap_cents"], r.get("withdrawn_n", 0), r.get("withdrawn_cents", 0)


# ======================================================================== DN9: the practice's void of the denied claim
@pytest.mark.parametrize("sends, apart", [
    ([("K1", CLAIM, "2026-09-22", "1"), ("K2", CLAIM, "2026-10-05", "8")], True),
    ([("K2", CLAIM, "2026-10-01", "8")], True),                                     # the void the day of the denial
    ([("K2", CLAIM, "2026-09-25", "8")], False),                                    # a void before the denial withdraws nothing it says
    ([("K2", CLAIM, "2026-10-05", "8"), ("K3", CLAIM, "2026-10-09", "1")], False),  # voided, then sent again
    ([("K2", CLAIM, "2026-10-05", "8"), ("K3", BILL + "C002", "2026-10-05", "1")], False),   # a void and a new claim that day
    ([("K2", BILL + "C002", "2026-10-05", "8")], True),                             # another claim id to the payer, listing it
    ([("K2", BILL + "C002", "2026-10-05", "8", ("99213",), "OTHERPLAN HEALTH")], False),     # another payer's claim voided
    ([("K2", BILL + "C002", "2026-10-05", "8", ("99214",))], False),                # a void of another service
    ([("K2", "ZZ00T09512C001", "2026-10-05", "8")], False),                         # another bill whose id begins with this one
    ([("K2", BILL + "C003", "2026-10-05", "8", ("99214",), "OTHERPLAN HEALTH", "ZZPCCN0951")], True),   # names the payer's number
], ids=["void_after", "void_the_same_day", "void_before", "void_then_sent_again", "void_and_a_new_claim_the_same_day",
        "void_under_another_claim_id", "void_to_another_payer", "void_of_another_service", "another_bill", "void_by_reference"])
def test_a_denial_of_a_claim_the_practice_voided_since_is_counted_apart_never_a_gap(kind, sends, apart):
    """The newest 837 send since the denial that names the claim (its claim id, the payer's claim number, or a send to the
    same payer listing the service) is a void with nothing sent after it (a void and a new claim the same day is a
    replacement): the claim is withdrawn, as detection's _voided_services reads it. Counted apart in the row, at the line's
    worth, never a gap; anything else leaves the denial a gap as before."""
    c = kind.conn
    _denied(c)
    c.execute("UPDATE claims SET payer_claim_control_number = 'ZZPCCN0951' WHERE patient_control_number = ?", (CLAIM,))
    c.commit()
    for s in sends:
        send(c, *s)
    r = _row(kind)
    assert _apart(r) == ((0, 0, 1, 9000) if apart else (1, 9000, 0, 0))
    assert [x["key"] for x in gaps(kind.conn, "denials")] == ([] if apart else [KEY])
    assert kind.conn.execute("SELECT COUNT(*) FROM selfcheck_audit_items WHERE key = ?", (KEY,)).fetchone()[0] == (0 if apart else 1)


def test_the_row_says_the_voided_denials_and_their_dollars(kind):
    c = kind.conn
    _denied(c)
    send(c, "K2", CLAIM, "2026-10-05", "8")
    r = _row(kind)
    assert (r["withdrawn_n"], r["withdrawn_cents"], r["withdrawn_charge_cents"]) == (1, 9000, 0)
    words = _words(kind)
    assert "1 line on claims the practice voided" in words and "($90)" in words and "not counted" in words, words
    t = audit(kind.conn)["totals"]
    assert (t["on_table_cents"], t["withdrawn_n"], t["withdrawn_cents"]) == (0, 1, 9000)


def test_a_voided_denial_with_no_usual_payment_is_counted_apart_with_its_charge(kind):
    c = kind.conn
    denial(c, 951, carc="16")               # no usual payment on file: never sized, counted with its charge
    send(c, "K2", CLAIM, "2026-10-05", "8")
    r = _row(kind)
    assert (r["gap_n"], r["withdrawn_n"], r["withdrawn_cents"], r["withdrawn_charge_cents"]) == (0, 1, 0, 15000)
    assert "($150 charged)" in _words(kind)


def test_a_voided_denial_past_its_window_is_neither_lost_nor_counted_apart(kind):
    """A claim the practice withdrew is no money lost to a deadline, and the row counts apart only what is inside its window
    (as its other notes do)."""
    c = kind.conn
    usual(c)
    denial(c, 951, svc="2025-03-03", paid_on="2025-03-20", carc="16")
    send(c, "K2", CLAIM, "2025-04-01", "8", svc="2025-03-03")
    kind.reopen()
    a = audit(kind.conn)
    r = a["rows"]["denials"]
    assert (r["gap_n"], r["withdrawn_n"], r["withdrawn_cents"]) == (0, 0, 0)
    assert "denials" not in a["past_window"]


def test_the_payers_answer_to_the_void_withdraws_the_claim(kind):
    """dn9b: the denying answer is the payer's answer to the practice's void (CLP09 8): detection makes no item of it (T-N5)
    and nothing in it is owed. Counted apart, never a gap."""
    c = kind.conn
    void_answer(c, _denied(c))
    assert _apart(_row(kind)) == (0, 0, 1, 9000)


@pytest.mark.parametrize("after, apart", [(None, True), ("another_claim_answered", False), ("another_payers_void", False)])
def test_a_later_answer_to_the_void_of_the_claim_withdraws_it(kind, after, apart):
    """Archive rule h: the payer answered the practice's void (CLP09 8) of the denied claim id after the denial, and nothing
    on the bill was answered since (but a void or a reversal): withdrawn. Another claim of the bill answered after the void,
    or a void another payer answered, leaves the denial standing."""
    c = kind.conn
    _denied(c)
    payer = dict(payer="OTHERPLAN HEALTH", payer_id="OP001") if after == "another_payers_void" else {}
    void_answer(c, remit(c, "2026-10-20", CLAIM, [("99213", 150, 0, [], SVC)], **payer)[0])
    if after == "another_claim_answered":
        remit(c, "2026-11-02", BILL + "C002", [("99212", 120, 50, [("CO", "45", 70)], SVC)])
    assert _apart(_row(kind)) == ((0, 0, 1, 9000) if apart else (1, 9000, 0, 0))


def test_a_second_payers_denial_of_a_claim_voided_since_is_counted_apart(kind):
    """A second payer's denial of the share the first payer left it (_second_denials) reads the same void."""
    c = kind.conn
    usual(c)
    remit(c, "2026-10-01", CLAIM, [("99213", 150, 72, [("PR", "2", 18), ("CO", "45", 60)], SVC, {"allowed": 90})])
    remit(c, "2026-10-15", CLAIM, [("99213", 150, 0, [("CO", "16", 18)], SVC)], payer="OTHERPLAN HEALTH", payer_id="OP001",
          status="2")
    assert _apart(_row(kind)) == (1, 1800, 0, 0)
    send(kind.conn, "K2", CLAIM, "2026-10-20", "8", payer="OTHERPLAN HEALTH")
    assert _apart(_row(kind)) == (0, 0, 1, 1800)


# ========================================================================== DN9: EMA's charge voided, moved or removed
def _ema(c, link: int = 951, bill: str = BILL, **kw) -> None:
    row = dict(svc=SVC, cpt="99213", bill=bill, claim_id=bill + "C001", charges=0, ins_charges=0, units=0, balance=0,
               first_charge_posted="2026-09-21", last_posted="2026-10-03", status="Payment Pending", status_class="pending",
               person=951001)
    row.update(kw)
    ema_line(c, link, **row)


@pytest.mark.parametrize("ema, apart", [
    (dict(status="Inactive/Voided", status_class="void"), True),                                 # EMA's charge voided
    (dict(status="Inactive/Voided", status_class="void", charges=15000, balance=15000, units=1), False),   # the charge stands
])
def test_a_denial_whose_charge_ema_voided_is_counted_apart(kind, ema, apart):
    """Every EMA line of the service a void and the charges netting to nothing: the charge is withdrawn (_voided_services'
    EMA branch). A void status over a charge that still stands withdraws nothing."""
    c = kind.conn
    _denied(c)
    _ema(c, **ema)
    r = _row(kind)
    assert _apart(r) == ((0, 0, 1, 9000) if apart else (1, 9000, 0, 0))
    assert (r["held_n"], r["held_cents"]) == (0, 0)


@pytest.mark.parametrize("how", ["ema_line_of_the_same_patient", "837_under_another_claim_id"])
def test_a_denial_whose_charge_ema_moved_to_another_claim_is_counted_apart(kind, how):
    """EMA's line holds no charge, no units and no money, and the service is billed again: the same patient's line of the
    day and code on another EMA claim, or an 837 of the bill under another claim id (settled.charge_reversed's
    charge_moved). Its money is followed on the new bill: counted apart, never a gap."""
    c = kind.conn
    _denied(c)
    _ema(c)
    if how == "ema_line_of_the_same_patient":
        _ema(c, link=952, bill="ZZ00T0952", charges=15000, ins_charges=15000, units=1, balance=15000, first_charge_posted="2026-10-03")
    else:
        send(c, "K3", BILL + "C002", "2026-10-03", "1")
    assert _apart(_row(kind)) == (0, 0, 1, 9000)


def test_a_denial_whose_charge_a_person_removed_in_ema_is_held_by_that_decision(kind):
    """EMA's line holds no charge, no units and no money, and no new bill of the service is on file: a person removed the
    charge (charge_removed, on the owner's report of staff write-offs). Held by that decision, never a gap."""
    c = kind.conn
    _denied(c)
    _ema(c)
    # another patient's line of the day and code on another claim is no new bill of this one
    _ema(c, link=953, bill="ZZ00T0953", charges=15000, ins_charges=15000, units=1, balance=15000, person=953001)
    r = _row(kind)
    assert (r["gap_n"], r["held_n"], r["held_cents"], r["withdrawn_n"]) == (0, 1, 9000, 0)
    assert [x["key"] for x in gaps(kind.conn, "denials", "held")] == [KEY]


@pytest.mark.parametrize("ema", [
    dict(units=1),                                                       # units left on the line: no reversal
    dict(contractual=6000),                                              # an adjustment on it
    dict(balance=-500),                                                  # a credit on it
    dict(first_charge_posted=None),                                      # never carried the charge, not a moved reason
])
def test_a_zero_charge_line_that_is_no_reversal_leaves_the_denial_a_gap(kind, ema):
    c = kind.conn
    _denied(c)
    _ema(c, **ema)
    r = _row(kind)
    assert (r["gap_n"], r["gap_cents"], r["held_n"], r["withdrawn_n"]) == (1, 9000, 0, 0)


@pytest.mark.parametrize("carc, moved", [("22", True), ("16", False)])
def test_a_line_that_never_carried_the_charge_is_moved_only_on_a_moved_reason_and_a_new_bill(kind, carc, moved):
    """A line with no first charge holds no posting of a person's: only a reason naming another payer (CO-22) with a new bill
    on file shows a move (charge_moved); with no new bill, or another reason (CO-16), nothing is read from it."""
    c = kind.conn
    usual(c)
    denial(c, 951, carc=carc)
    _ema(c, first_charge_posted=None)
    assert _apart(_row(kind)) == (1, 9000, 0, 0)
    send(kind.conn, "K3", BILL + "C002", "2026-10-03", "1", payer="OTHERPLAN HEALTH")
    assert _apart(_row(kind)) == ((0, 0, 1, 9000) if moved else (1, 9000, 0, 0))


RESENT = ("2026-09-22", "2026-09-28", "2026-10-02", "2026-10-10")     # C001 sent, C001 denied, C002 sent, C002 denied


def _resent_then_removed(c, third: str | None = None, first_file: bool = True, svc: str = SVC, days: tuple = RESENT,
                         posted: tuple = ("2026-09-21", "2026-10-20", "2026-11-20")) -> None:
    """The claim's first submission (C001, its claim file sent Sep 22) denied CO-16 on Sep 28, sent again as C002 (Oct 2)
    and denied again on Oct 10; then a person took the charge off in EMA (no charge, no units and no money left on the
    line, which carried the charge first: `posted`, its first and newest posting and the report's day). `first_file`: C001's
    claim file is on file. `third`: the day a claim file under a third claim id of the bill (C003) listed the service."""
    sent1, denied1, sent2, denied2 = days
    usual(c)
    if first_file:
        send(c, "K1", CLAIM, sent1, "1", svc=svc)
    remit(c, denied1, CLAIM, [("99213", 150, 0, [("CO", "16", 150)], svc)])
    send(c, "K2", BILL + "C002", sent2, "1", svc=svc)
    remit(c, denied2, BILL + "C002", [("99213", 150, 0, [("CO", "16", 150)], svc)])
    if third:
        send(c, "K3", BILL + "C003", third, "1", svc=svc)
    _ema(c, svc=svc, claim_id=BILL + "C002", first_charge_posted=posted[0], last_posted=posted[1], as_of=posted[2])


@pytest.mark.parametrize("first_file, third, moved", [
    (True, None, False),                    # C001's own claim file, sent before the denial: the claim's earlier submission
    (False, None, False),                   # the same without it on file
    (True, "2026-10-09", False),            # a claim file under another claim id sent the day before the denial
    (True, "2026-10-10", True),             # one sent the day of the denial: the service billed again
    (True, "2026-10-15", True),             # or later
], ids=["first_submissions_claim_file", "no_claim_file_before", "another_claim_id_before_the_denial",
        "another_claim_id_the_day_of_the_denial", "another_claim_id_after_the_denial"])
def test_a_charge_removed_after_a_resend_is_held_never_moved_by_a_claim_file_sent_before_the_denial(kind, first_file, third,
                                                                                                      moved):
    """EMA gives each submission of a bill its own claim id (C001, C002...): the claim's first submission's claim file is
    no new bill of the service the payer denied again after the resend. Only a claim file of the bill under another claim
    id sent on or after the denial is the service billed again (moved: counted apart). Before it, the charge a person
    removed in EMA is that person's decision (charge_removed, on the owner's report of staff write-offs): held, never
    counted apart and never a gap."""
    c = kind.conn
    _resent_then_removed(c, third, first_file)
    r = _row(kind)
    if moved:
        assert (r["gap_n"], r["held_n"], r["withdrawn_n"], r["withdrawn_cents"]) == (0, 0, 1, 9000)
        return
    assert (r["gap_n"], r["held_n"], r["held_cents"], r.get("withdrawn_n", 0)) == (0, 1, 9000, 0)
    assert [x["key"] for x in gaps(kind.conn, "denials", "held")] == [KEY]


@pytest.mark.parametrize("third, moved", [("2026-12-30", False), ("2027-01-02", True)])
def test_a_charge_removed_after_a_resend_across_a_years_end(kind, third, moved):
    """The same across a year's end: C001 sent Dec 16 and denied Dec 22, C002 sent Dec 28 and denied Dec 31, the charge
    taken off in EMA on Jan 10. A claim file under a third claim id sent Dec 30 is no new bill (held); one sent Jan 2 is
    (counted apart)."""
    c = kind.conn
    svc = "2026-12-15"
    _resent_then_removed(c, third, svc=svc, days=("2026-12-16", "2026-12-22", "2026-12-28", "2026-12-31"),
                         posted=("2026-12-15", "2027-01-10", "2027-01-20"))
    r = _row(kind, "2027-02-01")
    assert (r["gap_n"], r["held_n"], r["held_cents"], r.get("withdrawn_n", 0), r.get("withdrawn_cents", 0)) == \
        ((0, 0, 0, 1, 9000) if moved else (0, 1, 9000, 0, 0))


# ======================================================== detection and the audit read the same void (both store kinds)
def test_detection_closes_the_voided_denial_and_the_audit_counts_it_apart(kind):
    c = kind.conn
    _denied(c)
    send(c, "K2", CLAIM, "2026-10-05", "8")
    Detector(kind.store, "d1", today=TODAY).run()
    got = c.execute("SELECT work_state, state_rule FROM findings WHERE patient_control_number = ?", (CLAIM,)).fetchall()
    assert [tuple(x) for x in got] == [("done", "archive_voided")]
    assert _apart(_row(kind)) == (0, 0, 1, 9000)


def test_detection_makes_no_takeback_of_a_voided_claims_payment_and_the_audit_counts_it_apart(kind):
    c = kind.conn
    _paid_then_taken(c)
    send(c, "K1", "ZZ00T0021C001", "2026-04-15", "8", svc=TB_SVC)
    Detector(kind.store, "d1", today=TB_TODAY).run()
    assert c.execute("SELECT COUNT(*) FROM findings WHERE signal = 'TAKEBACK'").fetchone()[0] == 0
    assert _apart(_row(kind, TB_TODAY, "takebacks")) == (0, 0, 1, 9000)


@pytest.mark.parametrize("third, rule", [(None, "charge_removed"), ("2026-10-10", "charge_moved")],
                         ids=["resent_then_removed", "billed_again_the_day_of_the_denial"])
def test_detection_and_the_audit_read_the_same_charge_removed_after_a_resend(kind, third, rule):
    """The states read EMA's line by its claim link (ema_link_map, as a live store has it). The first submission's claim
    file (C001, Sep 22) is no new bill of the service the payer denied again on Oct 10: the item is done as a charge a
    person removed (charge_removed, on the owner's report of staff write-offs), and the audit holds the line by that
    decision. A claim file under another claim id sent the day of the denial is the service billed again: done as moved
    (charge_moved, naming that claim file), and the audit counts the line apart."""
    c = kind.conn
    _resent_then_removed(c, third)
    c.execute("INSERT INTO ema_link_map (link, bill, claim_id, method, conflict, facility) VALUES (951, ?, ?, 'test', 0, 0)",
              (BILL, BILL + "C002"))
    c.commit()
    Detector(kind.store, "d1", today=TODAY).run()
    kind.reopen()
    got = [tuple(x) for x in kind.conn.execute("""SELECT patient_control_number, work_state, state_rule, state_basis FROM findings
                                                   WHERE patient_control_number LIKE ? AND procedure_code = '99213'""", (BILL + "%",))]
    assert [x[:3] for x in got] == [(BILL + "C002", "done", rule)], got
    r = _row(kind)
    if third:
        assert "billed again on Oct 10, 2026 under another claim id" in got[0][3], got[0][3]
        assert (r["gap_n"], r["held_n"], r["withdrawn_n"], r["withdrawn_cents"]) == (0, 0, 1, 9000)
    else:
        assert "billed again" not in got[0][3] and "owner's report of staff write-offs" in got[0][3], got[0][3]
        assert (r["gap_n"], r["listed_n"], r["held_n"], r["held_cents"], r.get("withdrawn_n", 0)) == (0, 0, 1, 9000, 0)


# =========================================================================== TB12: a takeback of a voided claim's payment
@pytest.mark.parametrize("sends, apart", [
    ([("K1", "ZZ00T0021C001", "2026-04-15", "8")], True),                     # voided, then the payer took its payment back
    ([("K1", "ZZ00T0021C001", "2026-05-10", "8")], True),                     # the void after the takeback
    ([("K1", "ZZ00T0021C001", "2026-03-05", "8")], False),                    # a void before the payment
    ([("K1", "ZZ00T0021C001", "2026-04-15", "8"), ("K2", "ZZ00T0021C001", "2026-04-20", "7")], False),   # then sent again
    ([("K1", "ZZ00T0021C002", "2026-04-15", "8", ("99213",), "OTHERPLAN HEALTH")], False),             # another payer's claim
], ids=["void_then_takeback", "void_after_the_takeback", "void_before_the_payment", "void_then_sent_again", "another_payer"])
def test_a_takeback_of_a_voided_claims_payment_is_counted_apart_never_a_gap(kind, sends, apart):
    """TB12: the practice voided the claim of the payment taken back after the payment, and sent nothing for it since: the
    takeback answers the void (detect._voided_services, read with the payment taken back). Counted apart in the takebacks
    row, never a gap."""
    c = kind.conn
    _paid_then_taken(c)
    for s in sends:
        send(c, *s, svc=TB_SVC)
    r = _row(kind, TB_TODAY, "takebacks")
    assert _apart(r) == ((0, 0, 1, 9000) if apart else (1, 9000, 0, 0))
    if apart:
        assert "1 line on claims the practice voided" in _words(kind, TB_TODAY, "takebacks")


@pytest.mark.parametrize("ema, apart", [(dict(status="Inactive/Voided", status_class="void"), True),
                                        (dict(status="Inactive/Voided", status_class="void", charges=15000, balance=15000), False),
                                        (dict(), False)])           # a charge removed is no void of the payment's claim
def test_a_takeback_whose_charge_ema_voided_is_counted_apart(kind, ema, apart):
    c = kind.conn
    _paid_then_taken(c)
    _ema(c, link=21, bill="ZZ00T0021", svc=TB_SVC, first_charge_posted="2026-03-03", **ema)
    assert _apart(_row(kind, TB_TODAY, "takebacks")) == ((0, 0, 1, 9000) if apart else (1, 9000, 0, 0))


TBB = "ZZ00T0021"
TB_OTHER = dict(payer="OTHERPLAN HEALTH", payer_id="OP001")


def _takebacks(kind) -> tuple:
    """Detection, then the audit, on Jun 1: the bill's items as (signal, work state), and the audit's takebacks row."""
    Detector(kind.store, "d1", today=TB_TODAY).run()
    kind.reopen()
    items = [tuple(x) for x in kind.conn.execute("SELECT signal, work_state FROM findings WHERE patient_control_number LIKE ?",
                                                 (TBB + "%",))]
    return items, audit(kind.conn, TB_TODAY)["rows"]["takebacks"]


def _paid(c, day: str, pcn: str, dollars: float, status: str = "1", **payer) -> None:
    remit(c, day, pcn, [("99213", 150, dollars, [("CO", "45", 150 - dollars)], TB_SVC)], status=status, **payer)


def _taken(c, day: str, pcn: str, dollars: float, **payer) -> None:
    """The payer's reversal (claim status 22) of its payment of `dollars`."""
    remit(c, day, pcn, [("99213", -150, -dollars, [("CO", "45", dollars - 150)], TB_SVC)], status="22", **payer)


@pytest.mark.parametrize("case", ["second_payers_own_claim_voided", "another_payer_paid_between_the_void_and_the_takeback"])
def test_the_void_is_read_against_the_payment_taken_back(kind, case):
    """TB12's second review: the void is read against the payment the payer took back, as detection reads it
    (detect._voided_services), never against another payer's payment. TESTCARE paid $90 on Mar 10 (C001) and took it back
    on May 1. The wrong second payer, OTHERPLAN, billed under its own claim id (C002), paid $18 on Apr 1, and the practice
    voided C002 on Apr 5: nothing TESTCARE paid was withdrawn, so its takeback is real, listed by detection and held by
    that item, never counted apart. Or the practice voided C001 on Mar 20, after TESTCARE's payment and before OTHERPLAN's
    $18 of Mar 25 under the same claim id: TESTCARE's takeback answers the void (no item), counted apart, never a gap.
    Either way the line is worth the whole $90: a second payer's share under half of it repays none of what TESTCARE took
    back (gate L2, _others_shares)."""
    c = kind.conn
    _paid(c, "2026-03-10", TBB + "C001", 90)
    if case == "second_payers_own_claim_voided":
        _paid(c, "2026-04-01", TBB + "C002", 18, status="2", **TB_OTHER)
        send(c, "K2", TBB + "C002", "2026-04-05", "8", payer="OTHERPLAN HEALTH", svc=TB_SVC)
    else:
        send(c, "K2", TBB + "C001", "2026-03-20", "8", svc=TB_SVC)
        _paid(c, "2026-03-25", TBB + "C001", 18, status="2", **TB_OTHER)
    _taken(c, "2026-05-01", TBB + "C001", 90)
    items, r = _takebacks(kind)
    if case == "second_payers_own_claim_voided":
        assert items == [("TAKEBACK", "work_now")]
        assert (r["gap_n"], r["listed_n"], r["listed_cents"], r.get("withdrawn_n", 0)) == (0, 1, 9000, 0)
    else:
        assert items == []
        assert (r["gap_n"], r.get("withdrawn_n", 0), r.get("withdrawn_cents", 0)) == (0, 1, 9000)


def test_a_takeback_of_a_claim_that_stands_keeps_the_line_counted_beside_another_payers_takeback_of_a_voided_claim(kind):
    """Both payers took their payments back: OTHERPLAN its $18 on Apr 20 (the wrong second payer, billed under its own claim
    id C002, which the practice voided on Apr 5: that takeback answers the void) and TESTCARE its $90 on May 1 (C001 stands:
    a real takeback). Detection lists TESTCARE's takeback and makes no item of OTHERPLAN's. One takeback of a claim that
    stands keeps the line counted: held by that item at $90, never counted apart."""
    c = kind.conn
    _paid(c, "2026-03-10", TBB + "C001", 90)
    _paid(c, "2026-04-01", TBB + "C002", 18, status="2", **TB_OTHER)
    send(c, "K2", TBB + "C002", "2026-04-05", "8", payer="OTHERPLAN HEALTH", svc=TB_SVC)
    _taken(c, "2026-04-20", TBB + "C002", 18, **TB_OTHER)
    _taken(c, "2026-05-01", TBB + "C001", 90)
    items, r = _takebacks(kind)
    assert items == [("TAKEBACK", "work_now")]
    assert (r["gap_n"], r["listed_n"], r["listed_cents"], r.get("withdrawn_n", 0)) == (0, 1, 9000, 0)


def test_a_payer_that_took_its_payment_back_under_another_of_its_names_answers_the_void(kind):
    """UNITEDHEALTHCARE paid $90 on Mar 10 and took it back on May 1 as UNITED HEALTHCARE: one payer (one payer group, one
    payer id). The practice voided the claim on Apr 15, so the takeback answers the void: detection makes no item, and the
    audit counts the line apart, never a gap."""
    c = kind.conn
    _paid(c, "2026-03-10", TBB + "C001", 90, payer="UNITEDHEALTHCARE", payer_id="UH001")
    send(c, "K1", TBB + "C001", "2026-04-15", "8", payer="UNITEDHEALTHCARE", svc=TB_SVC)
    _taken(c, "2026-05-01", TBB + "C001", 90, payer="UNITED HEALTHCARE", payer_id="UH001")
    items, r = _takebacks(kind)
    assert items == []
    assert (r["gap_n"], r.get("withdrawn_n", 0), r.get("withdrawn_cents", 0)) == (0, 1, 9000)


def test_a_takeback_no_payment_of_its_payer_explains_keeps_the_line_counted(kind):
    """TESTCARE's takeback of May 1 answers the practice's void of C001 (Apr 15), but OTHERPLAN also took $18 back on May 5
    and no payment of OTHERPLAN's is on file to read it against (detection counts it among the takebacks of payments not
    on file, and lists nothing). Nothing shows that takeback answers the void: the line stays counted, a gap, never apart."""
    c = kind.conn
    _paid(c, "2026-03-10", TBB + "C001", 90)
    send(c, "K1", TBB + "C001", "2026-04-15", "8", svc=TB_SVC)
    _taken(c, "2026-05-01", TBB + "C001", 90)
    _taken(c, "2026-05-05", TBB + "C001", 18, **TB_OTHER)
    items, r = _takebacks(kind)
    assert items == []
    assert (r["gap_n"], r.get("withdrawn_n", 0)) == (1, 0)


@pytest.mark.parametrize("send_payer, listed", [("TESTCARE HEALTH", False), ("TESTCARE", True)],
                         ids=["sends_list_the_service_for_the_payer", "sends_name_the_payer_otherwise"])
def test_a_takeback_is_read_against_the_payment_under_its_own_claim_id_first(kind, send_payer, listed):
    """TB12's third review. TESTCARE paid the visit's claim (C001) $90 on Mar 10 and a duplicate of it (C002) $90 on Apr 1.
    The practice voided the duplicate on Apr 5; TESTCARE took back C002's payment on Apr 20 (its answer to the void), then
    C001's on May 1. Detection pairs a takeback with the payment under its own claim id first: C001 stands, so its takeback
    is real, listed in Work now, and the audit counts the line as listed. Read against the payer's newest payment (C002's,
    voided), the audit counted the line apart, off the table, while detection listed it. Where the claim files name the
    payer so that the duplicate's void lists the service for its payer group, detection reads C001 voided too (no item),
    and the audit counts the line apart."""
    c = kind.conn
    send(c, "K1", TBB + "C001", "2026-03-05", "1", payer=send_payer, svc=TB_SVC)
    _paid(c, "2026-03-10", TBB + "C001", 90)
    send(c, "K2", TBB + "C002", "2026-03-25", "1", payer=send_payer, svc=TB_SVC)
    _paid(c, "2026-04-01", TBB + "C002", 90)
    send(c, "K3", TBB + "C002", "2026-04-05", "8", payer=send_payer, svc=TB_SVC)
    _taken(c, "2026-04-20", TBB + "C002", 90)
    _taken(c, "2026-05-01", TBB + "C001", 90)
    items, r = _takebacks(kind)
    if listed:
        assert items == [("TAKEBACK", "work_now")]
        assert (r["gap_n"], r["listed_n"], r["listed_cents"], r.get("withdrawn_n", 0)) == (0, 1, 9000, 0)
    else:
        assert items == []
        assert (r["gap_n"], r.get("withdrawn_n", 0), r.get("withdrawn_cents", 0)) == (0, 1, 9000)


# ======================================================= DN10: a claim-level reason over a line put on the patient's share
def _claim_reason(c, pcn: str, carc: str = "16", dollars: float = 0.01) -> None:
    """A reason the payer wrote at the claim's level only (no line named), on the newest answer of this claim id."""
    ck, tk = c.execute("SELECT claim_key, transaction_key FROM claims WHERE patient_control_number = ? ORDER BY claim_key DESC",
                       (pcn,)).fetchone()
    c.execute("""INSERT INTO adjustments (transaction_key, claim_key, line_key, level, group_code, reason_code, amount_cents)
                 VALUES (?,?,?,?,?,?,?)""", (tk, ck, None, "claim", "CO", carc, int(round(dollars * 100))))
    c.commit()


@pytest.mark.parametrize("pr", ["1", "2", "3"])
def test_a_claim_level_reason_never_denies_a_line_the_same_answer_put_on_the_patients_share(kind, pr):
    """dn10c: the line was allowed $90 and the same answer put it on the deductible (PR-1), the coinsurance (PR-2) or the
    copay (PR-3), CO-45 the rest; a reason the payer wrote at the claim's level only (CO-16) is no denial of that line:
    its PR 1-3 is the patient's share of an allowed service. Never a gap."""
    c = kind.conn
    usual(c)
    remit(c, "2026-10-01", CLAIM, [("99213", 150, 0, [("PR", pr, 90), ("CO", "45", 60)], SVC, {"allowed": 90})])
    _claim_reason(c, CLAIM)
    r = _row(kind)
    assert (r["gap_n"], r["gap_cents"], r["listed_n"], r["held_n"]) == (0, 0, 0, 0)


def test_a_claim_level_reason_still_denies_the_line_beside_it_with_nothing_on_the_patient(kind):
    """The same claim's other line, paid nothing with no reason of its own and nothing on the patient, takes the claim's
    reason as before: a denial."""
    c = kind.conn
    usual(c)
    usual(c, code="99212", paid=50, charge=120, start=500)
    remit(c, "2026-10-01", CLAIM, [("99213", 150, 0, [("PR", "1", 90), ("CO", "45", 60)], SVC, {"allowed": 90}),
                                   ("99212", 120, 0, [], SVC)])
    _claim_reason(c, CLAIM, dollars=120)
    r = _row(kind)
    assert (r["gap_n"], r["gap_cents"]) == (1, 5000)
    assert [x["key"] for x in gaps(kind.conn, "denials")] == [f"{BILL}|{SVC}|99212"]


@pytest.mark.parametrize("pr, gap", [(0, (1, 9000)), (-90, (1, 9000))])
def test_a_line_with_no_patients_share_on_the_answer_takes_the_claims_reason(kind, pr, gap):
    """Nothing on the patient (no PR, or a PR that nets below zero: a reversal's own) leaves the claim's reason over the line:
    a denial as before."""
    c = kind.conn
    usual(c)
    adj = [("CO", "45", 60)] + ([("PR", "1", pr)] if pr else [])
    remit(c, "2026-10-01", CLAIM, [("99213", 150, 0, adj, SVC)])
    _claim_reason(c, CLAIM, dollars=90)
    r = _row(kind)
    assert (r["gap_n"], r["gap_cents"]) == gap


def test_a_capitation_denial_with_a_copay_on_the_line_is_left_to_the_owners_question(kind):
    """dn10a: the line's own CO-24 (capitation) beside a $20 copay (PR-3) is the owner's question (is the practice capitated
    with that plan?), never decided by this rule: the audit counts it as before."""
    c = kind.conn
    usual(c)
    remit(c, "2026-10-01", CLAIM, [("99213", 150, 0, [("PR", "3", 20), ("CO", "24", 130)], SVC)])
    r = _row(kind)
    assert (r["gap_n"], r["gap_cents"]) == (1, 9000)
    assert [(x["key"], x["reason"].split(":")[0]) for x in gaps(kind.conn, "denials")] == [(KEY, "24")]


# =================================================== DN4: paid on another bill of the same patient, or posted paid in EMA
DEN_BILL, OTHER_BILL = "ZZ00T0961", "ZZ00T0962"


def who(c, pcn: str, member: str = "ZZM0000961", last: str = "TESTPERSON", first: str = "ALPHA", middle: str | None = None) -> None:
    """The invented patient on every answer of this claim id: member id, last, first and middle name."""
    c.execute("""UPDATE claims SET patient_id = ?, patient_last = ?, patient_first = ?, patient_middle = ?, insured_id = ?
                 WHERE patient_control_number = ?""", (member, last, first, middle, member, pcn))
    c.commit()


def _once(c, n: int = 24, start: int = 700) -> None:
    """99213 paid once per patient and date: n invented patients with one paid 99213 each (allowed $90: $72 paid, $18
    coinsurance), so the payer's usual amount is $90."""
    for i in range(n):
        pcn = f"ZZ00T{start + i:04d}C001"
        remit(c, "2026-02-05", pcn, [("99213", 150, 72, [("PR", "2", 18), ("CO", "45", 60)], "2026-02-01", {"allowed": 90})])
        who(c, pcn, member=f"ZZM00007{i:02d}", last=f"TESTPERSON{chr(65 + i)}", first="BETA")


def _paid_elsewhere(c, paid: float = 72, pr: float = 18, on: str = "2026-10-20", once: bool = True, svc: str = SVC,
                    denied_on: str = "2026-10-01", payer: str = "TESTCARE HEALTH", **patient) -> None:
    """The denial (CO-16, `denied_on`) of the visit on bill 961, and the same visit paid on bill 962 on `on`."""
    if once:
        _once(c)
    else:
        usual(c)
    denial(c, 961, svc=svc, paid_on=denied_on, carc="16")
    allowed = round(paid + pr, 2)
    remit(c, on, OTHER_BILL + "C001", [("99213", 150, paid, [("PR", "2", pr), ("CO", "45", round(150 - allowed, 2))], svc,
                                       {"allowed": allowed})], payer=payer, payer_id="OP001" if payer != "TESTCARE HEALTH" else "TC001")
    who(c, DEN_BILL + "C001")
    who(c, OTHER_BILL + "C001", **patient)


@pytest.mark.parametrize("case", ["same_patient", "member_id_with_its_plan_prefix", "sent_to_another_payer", "year_end"])
def test_a_denial_paid_on_another_bill_of_the_same_patient_is_settled(kind, case):
    """dn4a: a code paid once per patient and date, denied on one bill and paid on another bill of the same patient (the
    member id's core and the name) after the denial: the service is paid, nothing to recover on the denial. The same with
    the member id written with the payer's plan prefix on one answer only, with the claim sent to another payer, and
    across a year's end."""
    c = kind.conn
    today = TODAY
    if case == "member_id_with_its_plan_prefix":
        _paid_elsewhere(c, member="100000961")
        who(c, DEN_BILL + "C001", member="ZZM100000961")
    elif case == "sent_to_another_payer":
        _paid_elsewhere(c, payer="OTHERPLAN HEALTH")
    elif case == "year_end":
        _paid_elsewhere(c, svc="2025-12-20", denied_on="2025-12-30", on="2026-01-05")
        today = "2026-02-15"
    else:
        _paid_elsewhere(c)
    r = _row(kind, today)
    assert (r["gap_n"], r["gap_cents"], r["listed_n"]) == (0, 0, 0)


@pytest.mark.parametrize("case", ["token_payment", "paid_before_the_denial", "another_patient", "another_member_id",
                                  "another_middle_initial", "not_paid_once_a_day", "paid_twice_a_day_often", "taken_back_since",
                                  "year_end_before"])
def test_a_payment_on_another_bill_that_does_not_settle_the_denial_leaves_it_counted(kind, case):
    """A $9 payment there (10% of the usual $90) leaves $81 to recover; a payment before the denial (across a year's end
    too), another patient (first name, member id or middle initial), a code with no population paid once per patient and
    date, or one often paid twice in a patient's day (5 of 25 patient-dates: a second line can be another service), or a
    payment taken back since settles nothing: the denial is counted at its usual $90."""
    c = kind.conn
    today = TODAY
    kw = {"token_payment": dict(paid=9, pr=0), "paid_before_the_denial": dict(on="2026-09-25"),
          "another_patient": dict(first="GAMMA"), "another_member_id": dict(member="ZZM0000999"),
          "another_middle_initial": dict(middle="Q"), "not_paid_once_a_day": dict(once=False), "paid_twice_a_day_often": {},
          "taken_back_since": {}, "year_end_before": dict(svc="2025-12-20", denied_on="2026-01-05", on="2025-12-30")}[case]
    _paid_elsewhere(c, **kw)
    if case == "another_middle_initial":
        who(c, DEN_BILL + "C001", middle="R")
    if case == "paid_twice_a_day_often":
        for i in range(5):              # five of the population's patients paid 99213 on a second bill that day too
            pcn = f"ZZ00T{780 + i:04d}C001"
            remit(c, "2026-02-06", pcn, [("99213", 150, 72, [("PR", "2", 18), ("CO", "45", 60)], "2026-02-01", {"allowed": 90})])
            who(c, pcn, member=f"ZZM00007{i:02d}", last=f"TESTPERSON{chr(65 + i)}", first="BETA")
    if case == "taken_back_since":
        remit(c, "2026-11-02", OTHER_BILL + "C001", [("99213", -150, -72, [("PR", "2", -18), ("CO", "45", -60)], SVC)], status="22")
        who(c, OTHER_BILL + "C001")
    if case == "year_end_before":
        today = "2026-02-15"
    r = _row(kind, today)
    assert (r["gap_n"], r["gap_cents"]) == ((1, 8100) if case == "token_payment" else (1, 9000))


def test_another_patients_payment_the_same_day_settles_only_that_patients_denial(kind):
    """Two patients' visits denied the same day for the same code; the second patient's visit was paid on another bill
    after: that settles the second patient's denial only. The first patient's is counted at its usual $90."""
    c = kind.conn
    _paid_elsewhere(c, member="ZZM0000963", first="GAMMA")
    denial(c, 963, carc="16")
    who(c, "ZZ00T0963C001", member="ZZM0000963", first="GAMMA")
    r = _row(kind)
    assert (r["gap_n"], r["gap_cents"]) == (1, 9000)
    assert [x["key"] for x in gaps(kind.conn, "denials")] == [f"{DEN_BILL}|{SVC}|99213"]


def test_a_payment_on_the_denied_bill_itself_is_counted_once(kind):
    """The denied bill's own next claim id paid $9 after the denial: that money is the bill's own, counted with its own
    answers, never again as paid elsewhere. $81 is left."""
    c = kind.conn
    _once(c)
    denial(c, 961, carc="16")
    remit(c, "2026-10-20", DEN_BILL + "C002", [("99213", 150, 9, [("CO", "45", 141)], SVC, {"allowed": 9})])
    who(c, DEN_BILL + "C001")
    who(c, DEN_BILL + "C002")
    r = _row(kind)
    assert (r["gap_n"], r["gap_cents"]) == (1, 8100)


def _ema_person(c, link: int, bill: str, person: int, **kw) -> None:
    row = dict(svc=SVC, cpt="99213", bill=bill, claim_id=bill + "C001", charges=15000, ins_charges=15000, units=1, balance=15000,
               first_charge_posted="2026-09-21", status="Payment Pending", status_class="pending", person=person)
    row.update(kw)
    ema_line(c, link, **row)


@pytest.mark.parametrize("person, posted, settled", [(961001, "2026-10-22", True), (962001, "2026-10-22", False),
                                                     (961001, "2026-09-28", False)],
                         ids=["same_patient_after", "another_patient", "posted_before_the_denial"])
def test_emas_insurance_money_on_the_patients_other_bill_settles_the_denial(kind, person, posted, settled):
    """EMA's line of the same visit on another bill of the same patient (EMA's own patient key) holds the payer's $72,
    posted after the denial: paid there. Another patient's line, or money posted before the denial, settles nothing."""
    c = kind.conn
    _once(c)
    denial(c, 961, carc="16")
    who(c, DEN_BILL + "C001")
    _ema_person(c, 961, DEN_BILL, 961001)
    _ema_person(c, 962, OTHER_BILL, person, ins_paid=7200, contractual=6000, balance=1800, last_ins_paid=posted,
                first_ins_paid=posted, status="Resolved/Paid", status_class="paid")
    r = _row(kind)
    assert (r["gap_n"], r["gap_cents"]) == ((0, 0) if settled else (1, 9000))


def test_emas_money_on_another_bill_the_835s_tie_to_the_patient_settles_the_denial(kind):
    """The other bill's own answer ties it to the same patient but paid nothing (denied); EMA's line of that bill holds the
    payer's $72 posted after this denial (a payment no 835 on file carries): paid there."""
    c = kind.conn
    _once(c)
    denial(c, 961, carc="16")
    denial(c, 962, paid_on="2026-10-20", carc="16")
    who(c, DEN_BILL + "C001")
    who(c, OTHER_BILL + "C001")
    _ema_person(c, 962, OTHER_BILL, 962001, ins_paid=7200, contractual=6000, balance=1800, last_ins_paid="2026-10-24",
                status="Resolved/Paid", status_class="paid")
    r = _row(kind)
    assert (r["gap_n"], r["gap_cents"]) == (0, 0)


@pytest.mark.parametrize("carc, case, gap", [
    ("18", "paid_before", (0, 0)), ("B13", "paid_before", (0, 0)),          # the payer paid the service there already
    ("18", "ema_posted_before", (0, 0)),                                    # EMA posted the payer's money there before
    ("18", "another_patient", (1, 9000)), ("18", "not_paid_once_a_day", (1, 9000)),
    ("18", "token_payment", (1, 8100)),                                     # $9 of a usual $90 there: $81 left
    ("16", "paid_before", (1, 9000)),                                       # not a copy: a payment before may be another's
])
def test_a_copys_denial_of_a_service_paid_before_on_another_bill_of_the_patient_is_settled(kind, carc, case, gap):
    """The visit billed twice: paid on bill 962 on Sep 25, then denied on bill 961 on Oct 1 as a copy (CO-18, an exact
    duplicate; B13, paid before). The payer says it paid that service already, and it did, on the patient's other bill:
    the money came in before the denial, which a copy's denial counts, as detection's resolve_elsewhere reads a duplicate
    (its item is done, 'already paid'). Another patient, a code with no population paid once per patient and date, or a
    token payment there leave the denial counted (the token's rest, $81); a denial that is no copy (CO-16) counts only a
    payment after it, as before."""
    c = kind.conn
    if case == "not_paid_once_a_day":
        usual(c)
    else:
        _once(c)
    paid = 9 if case == "token_payment" else 72
    if case == "ema_posted_before":
        denial(c, 962, paid_on="2026-09-24", carc="16")
        _ema_person(c, 962, OTHER_BILL, 961001, ins_paid=7200, contractual=6000, balance=1800, last_ins_paid="2026-09-26",
                    status="Resolved/Paid", status_class="paid")
        _ema_person(c, 961, DEN_BILL, 961001)
    else:
        remit(c, "2026-09-25", OTHER_BILL + "C001", [("99213", 150, paid, [("PR", "2", 0 if case == "token_payment" else 18),
                                                                           ("CO", "45", 141 if case == "token_payment" else 60)],
                                                     SVC, {"allowed": paid + (0 if case == "token_payment" else 18)})])
    denial(c, 961, carc=carc)
    who(c, DEN_BILL + "C001")
    who(c, OTHER_BILL + "C001", **(dict(first="GAMMA") if case == "another_patient" else {}))
    r = _row(kind)
    assert (r["gap_n"], r["gap_cents"]) == gap


def test_detection_and_the_audit_read_the_same_copy_paid_on_another_bill(kind):
    """dn4's copy: detection closes the duplicate's denial (already paid under the other claim) and the audit counts nothing."""
    c = kind.conn
    _once(c)
    remit(c, "2026-09-25", OTHER_BILL + "C001", [("99213", 150, 72, [("PR", "2", 18), ("CO", "45", 60)], SVC, {"allowed": 90})])
    denial(c, 961, carc="18")
    who(c, DEN_BILL + "C001")
    who(c, OTHER_BILL + "C001")
    Detector(kind.store, "d1", today=TODAY).run()
    got = [tuple(x) for x in c.execute("SELECT signal, work_state FROM findings WHERE patient_control_number = ?", (DEN_BILL + "C001",))]
    assert got == [("DENIED_DUPLICATE_UNPAID", "done")]
    r = _row(kind)
    assert (r["gap_n"], r["gap_cents"], r["listed_n"], r["held_n"]) == (0, 0, 0, 0)


def test_a_copys_denial_paid_before_on_another_bill_across_a_years_end(kind):
    """Paid on bill 962 on Dec 20, 2025; denied as a copy on bill 961 on Jan 5, 2026 (the visit of Dec 15): settled."""
    c = kind.conn
    _once(c)
    remit(c, "2025-12-20", OTHER_BILL + "C001", [("99213", 150, 72, [("PR", "2", 18), ("CO", "45", 60)], "2025-12-15",
                                                  {"allowed": 90})])
    denial(c, 961, svc="2025-12-15", paid_on="2026-01-05", carc="18")
    who(c, DEN_BILL + "C001")
    who(c, OTHER_BILL + "C001")
    r = _row(kind, "2026-02-15")
    assert (r["gap_n"], r["gap_cents"]) == (0, 0)


# ======================================= DN5: billed again under another code or another date on the same bill, and paid
RB = "ZZ00T0971"


def _recoded(c, status: str = "4", new: str = "99213", on: str = "2026-10-20", svc: str = SVC, paid: float = 72) -> None:
    """The payer's usual $120 for 99214 and $90 for 99213; its CO-16 denial of the visit's 99214 on Oct 1 (the claim denied
    as a whole, status 4, or the line, status 1), then the visit billed again as `new` on the bill's next claim id and paid
    on `on`."""
    usual(c)
    usual(c, code="99214", paid=120, charge=220, start=600)
    remit(c, "2026-10-01", RB + "C001", [("99214", 220, 0, [("CO", "16", 220)], SVC)], status=status)
    if new:
        remit(c, on, RB + "C002", [(new, 150, paid, [("PR", "2", 18), ("CO", "45", round(150 - paid - 18, 2))], svc,
                                    {"allowed": paid + 18})])


@pytest.mark.parametrize("status", ["4", "1"], ids=["whole_claim", "line"])
def test_a_denial_billed_again_under_another_code_and_paid_is_settled(kind, status):
    """dn5a, dn5b: the visit's 99214 denied (the whole claim, or the line), then billed again as 99213 on the bill's next
    claim id, which the payer paid after the denial: the visit was paid under the corrected code (detection: 'billed
    again as 99213'). Nothing is left on the 99214; the 99213's money is its own."""
    c = kind.conn
    _recoded(c, status)
    r = _row(kind)
    assert (r["gap_n"], r["gap_cents"]) == (0, 0)


def test_a_denial_billed_again_under_another_date_and_paid_is_settled(kind):
    """dn5d: the claim had 99214 on one date only; the bill's next claim id billed it under the day after, which the payer
    paid after the denial: billed again under another date. Nothing is left on the first date."""
    c = kind.conn
    _recoded(c, new="99214", svc="2026-09-21", paid=96)
    r = _row(kind)
    assert (r["gap_n"], r["gap_cents"]) == (0, 0)


@pytest.mark.parametrize("case", ["another_kind_of_service", "paid_before_the_denial", "taken_back_since",
                                  "the_old_code_answered_again_since", "nothing_paid"])
def test_a_line_that_is_no_recode_of_the_denied_one_leaves_it_counted(kind, case):
    """Another kind of service paid that day (a biopsy beside a visit), a payment before the denial, one taken back since,
    the denied code sent again and denied again since (the practice wants it paid), or a recode the payer paid nothing on:
    the denial is counted at its usual $120."""
    c = kind.conn
    if case == "another_kind_of_service":
        usual(c, code="11102", paid=100, charge=180, start=620)
        _recoded(c, "1", new="11102", paid=82)
    elif case == "paid_before_the_denial":
        _recoded(c, "1", on="2026-09-25")
    elif case == "taken_back_since":
        _recoded(c, "1")
        remit(c, "2026-11-02", RB + "C002", [("99213", -150, -72, [("PR", "2", -18), ("CO", "45", -60)], SVC)], status="22")
    elif case == "the_old_code_answered_again_since":
        _recoded(c, "1")
        remit(c, "2026-11-05", RB + "C003", [("99214", 220, 0, [("CO", "16", 220)], SVC)])
    else:
        _recoded(c, "1", paid=0)
    r = _row(kind)
    assert (r["gap_n"], r["gap_cents"]) == (1, 12000)
    assert [x["key"] for x in gaps(kind.conn, "denials")] == [f"{RB}|{SVC}|99214"]


def test_a_code_billed_beside_the_denied_one_is_another_service_never_its_recode(kind):
    """The claim billed two biopsies that day (11102, and 11103 for the second lesion, paid); the bill's next claim id is
    answered for 11103 again after the denial: a second lesion billed beside the first, never the first one's recode. The
    11102 denial is counted at its usual $100."""
    c = kind.conn
    usual(c, code="11102", paid=100, charge=180, start=620)
    remit(c, "2026-10-01", RB + "C001", [("11102", 180, 0, [("CO", "16", 180)], SVC),
                                         ("11103", 90, 40, [("CO", "45", 50)], SVC)])
    remit(c, "2026-10-20", RB + "C002", [("11103", 90, 40, [("CO", "45", 50)], SVC)])
    r = _row(kind)
    assert (r["gap_n"], r["gap_cents"]) == (1, 10000)


def test_a_code_the_claim_had_on_two_dates_is_never_moved_to_another_date(kind):
    """The denied claim had 99214 on two dates (both denied); the bill's next claim id pays the second date's: that pays the
    second date's line, never the first one's (billed on two dates, not moved). The first date's denial is counted."""
    c = kind.conn
    usual(c)
    usual(c, code="99214", paid=120, charge=220, start=600)
    remit(c, "2026-10-01", RB + "C001", [("99214", 220, 0, [("CO", "16", 220)], SVC),
                                         ("99214", 220, 0, [("CO", "16", 220)], "2026-09-21")])
    remit(c, "2026-10-20", RB + "C002", [("99214", 220, 96, [("PR", "2", 24), ("CO", "45", 100)], "2026-09-21", {"allowed": 120})])
    r = _row(kind)
    assert (r["gap_n"], r["gap_cents"]) == (1, 12000)
    assert [x["key"] for x in gaps(kind.conn, "denials")] == [f"{RB}|{SVC}|99214"]


def test_a_code_the_claim_file_billed_beside_the_denied_one_is_never_its_recode(kind):
    """The claim file (837) billed 11102 and 11103 that day; the payer answered the 11102 (denied) on its own and the 11103
    on the bill's next claim id after: a second lesion the claim file billed beside the first, never its recode. The 11102
    denial is counted at its usual $100."""
    c = kind.conn
    usual(c, code="11102", paid=100, charge=180, start=620)
    send(c, "K971", RB + "C001", "2026-09-22", codes=("11102", "11103"))
    remit(c, "2026-10-01", RB + "C001", [("11102", 180, 0, [("CO", "16", 180)], SVC)])
    remit(c, "2026-10-20", RB + "C002", [("11103", 90, 40, [("CO", "45", 50)], SVC)])
    r = _row(kind)
    assert (r["gap_n"], r["gap_cents"]) == (1, 10000)


def test_another_drug_paid_that_day_is_never_the_denied_drugs_recode(kind):
    """Only an office visit's level or a skin procedure's size or method is corrected so (detection's whole-claim rule):
    another drug paid that day on the bill's next claim id is another service. The denied drug is counted at its usual."""
    c = kind.conn
    usual(c, code="J3301", paid=12, charge=30, start=640)
    remit(c, "2026-10-01", RB + "C001", [("J3301", 30, 0, [("CO", "16", 30)], SVC)])
    remit(c, "2026-10-20", RB + "C002", [("J1100", 20, 5, [("CO", "45", 15)], SVC)])
    r = _row(kind)
    assert (r["gap_n"], r["gap_cents"]) == (1, 1200)


def test_the_denied_code_answered_again_since_is_worked_as_that_answer_never_a_recode(kind):
    """After the denial the bill's next claim id paid 99213, then a later claim id answered 99214 itself again ($10 paid):
    the practice sent the old code again, so it is that answer's work, never a recode. Counted at what is left: $110."""
    c = kind.conn
    _recoded(c, "1")
    remit(c, "2026-11-05", RB + "C003", [("99214", 220, 10, [("CO", "45", 210)], SVC, {"allowed": 10})])
    r = _row(kind)
    assert (r["gap_n"], r["gap_cents"]) == (1, 11000)


@pytest.mark.parametrize("how", ["whole_claim", "corrected_claim_file", "recode_sent_not_answered_yet"])
def test_detection_and_the_audit_read_the_same_recode(kind, how):
    """dn5a: the whole claim's 99214 denied, then billed again as 99213 on the bill's next claim id and paid: detection makes
    no item ('billed again as 99213'). dn5e: the line's 99214 denied, then a corrected claim file (frequency 7) sends the date
    with 99213 and no 99214, which the payer paid: detection's item is done (recoded). The audit counts nothing on the 99214
    either way. dn5c: the corrected claim file sent and not answered yet: the denial's own item stays in Work now, and the
    audit counts the 99214 there (listed, never a gap)."""
    c = kind.conn
    if how == "whole_claim":
        _recoded(c, "4")
    else:
        usual(c)
        usual(c, code="99214", paid=120, charge=220, start=600)
        send(c, "K971A", RB + "C001", "2026-09-22", codes=("99214",))
        remit(c, "2026-10-01", RB + "C001", [("99214", 220, 0, [("CO", "16", 220)], SVC)])
        send(c, "K971B", RB + "C002", "2026-10-05", "7", codes=("99213",))
        if how == "corrected_claim_file":
            remit(c, "2026-10-20", RB + "C002", [("99213", 150, 72, [("PR", "2", 18), ("CO", "45", 60)], SVC, {"allowed": 90})])
    Detector(kind.store, "d1", today=TODAY).run()
    got = [tuple(x) for x in c.execute("""SELECT procedure_code, work_state, state_rule FROM findings
                                           WHERE patient_control_number LIKE ? ORDER BY 1""", (RB + "%",))]
    r = _row(kind)
    if how == "recode_sent_not_answered_yet":
        assert [(code, ws) for code, ws, _rule in got] == [("99214", "work_now")]
        assert (r["gap_n"], r["listed_n"], r["listed_cents"]) == (0, 1, 12000)
        return
    assert got == ([] if how == "whole_claim" else [("99214", "done", "recoded")])
    assert (r["gap_n"], r["gap_cents"], r["listed_n"], r["held_n"]) == (0, 0, 0, 0)


@pytest.mark.parametrize("status, gap", [("1", (0, 0)), ("2", (1, 12000))], ids=["as_primary", "as_secondary"])
def test_a_recode_another_payer_paid_settles_the_denial_only_as_primary(kind, status, gap):
    """Two payers: the first payer denied the visit's 99214; the bill's next claim id billed it as 99213 to another payer,
    which paid it as primary after the denial: the visit was paid under the corrected code. Paid as a second payer, the
    recode pays only what a first payer left: no recode of the denied line (detection reads a recode from a first payer's
    payment too). The denial is counted at its usual $120."""
    c = kind.conn
    usual(c)
    usual(c, code="99214", paid=120, charge=220, start=600)
    remit(c, "2026-10-01", RB + "C001", [("99214", 220, 0, [("CO", "16", 220)], SVC)], status="4")
    remit(c, "2026-10-20", RB + "C002", [("99213", 150, 72, [("PR", "2", 18), ("CO", "45", 60)], SVC, {"allowed": 90})],
          payer="OTHERPLAN HEALTH", payer_id="OP001", status=status)
    r = _row(kind)
    assert (r["gap_n"], r["gap_cents"]) == gap


@pytest.mark.parametrize("paid_on, gap", [("2026-01-12", (0, 0)), ("2025-12-20", (1, 12000))], ids=["after", "before"])
def test_a_recode_across_a_years_end(kind, paid_on, gap):
    """A year's end: the visit of Dec 15, 2025, its 99214 denied on Dec 30; the 99213 paid on Jan 12, 2026 settles it; one
    paid on Dec 20, before the denial, settles nothing."""
    c = kind.conn
    usual(c)
    usual(c, code="99214", paid=120, charge=220, start=600)
    remit(c, "2025-12-30", RB + "C001", [("99214", 220, 0, [("CO", "16", 220)], "2025-12-15")], status="4")
    remit(c, paid_on, RB + "C002", [("99213", 150, 72, [("PR", "2", 18), ("CO", "45", 60)], "2025-12-15", {"allowed": 90})])
    r = _row(kind, "2026-02-15")
    assert (r["gap_n"], r["gap_cents"]) == gap


def _moved(c, status: str = "4", answer: str = "denied", on: str = "2026-10-20", denied_on: str = "2026-10-01", svc: str = SVC,
           new_svc: str = "2026-09-21") -> None:
    """The payer's usual $120 for 99214; its CO-16 denial on `denied_on` of the visit's 99214 of `svc` (`status` 4: the claim
    denied as a whole, 1: the line), then the 99214 billed again under `new_svc` on the bill's next claim id and answered on
    `on` with nothing paid: denied again (CO-16), or allowed and put on the patient's deductible (PR-1)."""
    usual(c, code="99214", paid=120, charge=220, start=600)
    remit(c, denied_on, RB + "C001", [("99214", 220, 0, [("CO", "16", 220)], svc)], status=status)
    adj = [("CO", "16", 220)] if answer == "denied" else [("PR", "1", 120), ("CO", "45", 100)]
    remit(c, on, RB + "C002", [("99214", 220, 0, adj, new_svc, {"allowed": 120} if answer != "denied" else {})])


@pytest.mark.parametrize("answer, counted", [("denied", [f"{RB}|2026-09-21|99214"]), ("on_the_patients_share", [])])
@pytest.mark.parametrize("status", ["4", "1"], ids=["whole_claim", "line"])
def test_a_denial_billed_again_under_another_date_and_answered_there_is_that_dates_money(kind, status, answer, counted):
    """dn5d with nothing paid: the claim had 99214 on Sep 20 only; after its denial the bill's next claim id billed it under
    Sep 21, and the payer answered that with nothing paid. The service was billed again under its right date (detection's
    whole-claim rule: 'billed again under another date'), whose own answer carries its money: denied there, the Sep 21 line
    is the one denial counted ($120, once, never twice); put on the patient's deductible there, nothing is the payer's."""
    c = kind.conn
    _moved(c, status, answer)
    r = _row(kind)
    assert [x["key"] for x in gaps(kind.conn, "denials")] == counted
    assert (r["gap_n"], r["gap_cents"]) == (len(counted), 12000 * len(counted))


@pytest.mark.parametrize("dated_by", ["service_period", "statement"])
def test_a_denied_line_dated_by_its_period_and_billed_again_under_another_date_is_settled(kind, dated_by):
    """DN5 beside NA10. The 835 gives the denied 99214 no date of service of its own, only a one-day service period, or
    only its claim's one-day statement: Sep 20, the day detection and the audit give the line. Billed again under Sep 21
    and paid there after the denial, nothing is left on Sep 20, as where the line carries its date itself: detection makes
    no item of the denial, and the audit no line. Before the two rules met, the claim's dates were read from the lines'
    own date alone, so such a denial stayed a $120 gap beside the payment of the same visit."""
    c = kind.conn
    _recoded(c, new="99214", svc="2026-09-21", paid=96)
    day = (SVC, SVC) if dated_by == "service_period" else (None, None)
    c.execute("UPDATE lines SET service_date = NULL, service_period_start = ?, service_period_end = ? WHERE patient_control_number = ?",
              (*day, RB + "C001"))
    c.execute("UPDATE claims SET statement_from = ?, statement_to = ? WHERE patient_control_number = ?", (SVC, SVC, RB + "C001"))
    c.commit()
    r = _row(kind)
    assert (r["gap_n"], r["gap_cents"], r["listed_n"], r["held_n"]) == (0, 0, 0, 0), gaps(kind.conn, "denials")
    Detector(kind.store, "d1", today=TODAY).run()
    assert kind.conn.execute("""SELECT COUNT(*) FROM findings WHERE patient_control_number = ? AND work_state = 'work_now'""",
                             (RB + "C001",)).fetchone()[0] == 0


def test_a_denial_billed_under_another_date_before_it_is_another_service(kind):
    """The bill's next claim id answered 99214 of Sep 21 (denied) on Sep 25, before the payer denied Sep 20's on Oct 1: billed
    beside it, never its date corrected after the denial. Both denials are counted."""
    c = kind.conn
    _moved(c, "4", on="2026-09-25")
    r = _row(kind)
    assert sorted(x["key"] for x in gaps(kind.conn, "denials")) == [f"{RB}|{SVC}|99214", f"{RB}|2026-09-21|99214"]
    assert (r["gap_n"], r["gap_cents"]) == (2, 24000)


def test_detection_and_the_audit_read_the_same_date_moved_and_denied_again(kind):
    """dn5d with nothing paid, both read: detection makes no item of Sep 20's whole-claim denial ('billed again under another
    date') and lists Sep 21's denial on its own line item. The audit counts that line, listed, and nothing on Sep 20."""
    c = kind.conn
    _moved(c, "4")
    Detector(kind.store, "d1", today=TODAY).run()
    got = [tuple(x) for x in c.execute("""SELECT patient_control_number, service_date, work_state FROM findings
                                           WHERE patient_control_number LIKE ? ORDER BY 1""", (RB + "%",))]
    assert got == [(RB + "C002", "2026-09-21", "work_now")]
    r = _row(kind)
    assert (r["gap_n"], r["listed_n"], r["listed_cents"]) == (0, 1, 12000)


@pytest.mark.parametrize("how", ["whole_service_denied_then_its_two_parts_paid", "a_part_denied_then_the_whole_service_paid"])
def test_a_service_billed_again_as_its_parts_or_whole_on_the_same_bill_is_settled(kind, how):
    """The whole pathology service (88305, no modifier) denied, then billed again on the bill's next claim id as its two parts
    (26 and TC), both paid; or its professional part (26) denied, then the whole service paid there. The service's key
    carries no modifier, so the parts' money is the whole service's and the whole service's money is the part's: settled,
    as detection closes the item (paid on a later remittance)."""
    c = kind.conn
    usual(c, code="88305", paid=100, charge=200, start=640)
    if how == "whole_service_denied_then_its_two_parts_paid":
        remit(c, "2026-10-01", RB + "C001", [("88305", 200, 0, [("CO", "16", 200)], SVC)])
        remit(c, "2026-10-20", RB + "C002", [("88305", 80, 40, [("CO", "45", 40)], SVC, {"mods": '["26"]'}),
                                             ("88305", 120, 55, [("CO", "45", 65)], SVC, {"mods": '["TC"]'})])
    else:
        remit(c, "2026-10-01", RB + "C001", [("88305", 80, 0, [("CO", "16", 80)], SVC, {"mods": '["26"]'})])
        remit(c, "2026-10-20", RB + "C002", [("88305", 200, 95, [("CO", "45", 105)], SVC)])
    Detector(kind.store, "d1", today=TODAY).run()
    got = [tuple(x) for x in c.execute("SELECT work_state FROM findings WHERE patient_control_number LIKE ?", (RB + "%",))]
    assert got == [("done",)]
    r = _row(kind)
    assert (r["gap_n"], r["gap_cents"], r["listed_n"], r["held_n"]) == (0, 0, 0, 0)


def test_a_date_moved_and_denied_again_across_a_years_end(kind):
    """The visit of Dec 15, 2025, its 99214 denied as a whole claim on Dec 30; billed again under Dec 16 and denied on Jan 5,
    2026: only the Dec 16 line is counted."""
    c = kind.conn
    _moved(c, "4", on="2026-01-05", denied_on="2025-12-30", svc="2025-12-15", new_svc="2025-12-16")
    r = _row(kind, "2026-02-15")
    assert [x["key"] for x in gaps(kind.conn, "denials")] == [f"{RB}|2025-12-16|99214"]
    assert (r["gap_n"], r["gap_cents"]) == (1, 12000)


# ========================================== DN3: a denial repeated by a payer whose window runs from its first decision
RS = "ZZ00T0981"
RS_KEY = f"{RS}|2026-03-02|99213"
AE = dict(payer="AETNA", payer_id="AE001")
TC = dict(payer="TESTCARE HEALTH", payer_id="TC001")


def _repeated(c, status: str = "4", first: dict = AE, again: dict = AE, carc: str = "16", on: tuple = ("2026-03-20", "2026-10-15"),
              svc: str = "2026-03-02") -> None:
    """The usual $90 for 99213 of the payer that answers the claim sent again (`again`); `first`'s CO-16 denial of the visit
    on the bill's first claim id, then `again`'s CO-<carc> denial of the claim sent again under the bill's next claim id
    (`status` 4: the claim denied as a whole, 1: the line)."""
    usual(c, payer=again["payer"], payer_id=again["payer_id"])
    remit(c, on[0], RS + "C001", [("99213", 150, 0, [("CO", "16", 150)], svc)], status=status, **first)
    remit(c, on[1], RS + "C002", [("99213", 150, 0, [("CO", carc, 150)], svc)], status=status, **again)


def _dated(kind, today: str = TODAY) -> tuple:
    """(the denials' gap lines, the denials past their window that closed in the last 90 days, a second payer's of its share
    among them), each line as (key, dollars, last day)."""
    kind.reopen()
    audit(kind.conn, today)
    return ([(x["key"], x["cents"], x["deadline"]) for x in gaps(kind.conn, "denials")],
            [(x["key"], x["cents"], x["deadline"]) for x in gaps(kind.conn, lst="past_window")
             if x["category"] in ("denial_in_window", "second_payer_denied")])


@pytest.mark.parametrize("payer, pid, dated", [
    ("AETNA", "AE001", ([], [(RS_KEY, 9000, "2026-09-16")])),                    # 180 days from the initial claim decision
    ("UNITEDHEALTHCARE", "UH001", ([(RS_KEY, 9000, "2027-03-20")], [])),         # 12 months from the original EOB
], ids=["closed", "open"])
@pytest.mark.parametrize("status", ["4", "1"], ids=["whole_claim", "line"])
def test_a_denial_repeated_by_a_payer_that_counts_from_its_first_decision_is_dated_by_the_first(kind, status, payer, pid, dated):
    """dn3d: the payer denied the visit (CO-16) on Mar 20, then denied the claim sent again the same way on Oct 15. A payer
    whose rule counts from its original or initial determination dates the denial from Mar 20, as the product's own
    windows do (states.first_denial): Aetna's 180 days from the initial claim decision closed on Sep 16 (past its window,
    never a gap), UnitedHealthcare's 12 months from the original EOB run to Mar 20, 2027. Dated from Oct 15, both read as
    gaps open until 2027-04-13 and 2027-10-15."""
    c = kind.conn
    who = dict(payer=payer, payer_id=pid)
    _repeated(c, status, first=who, again=who)
    assert _dated(kind) == dated


@pytest.mark.parametrize("how", ["window_from_the_remittance", "another_reason", "another_payer", "reversed_since",
                                 "answered_the_same_day"])
def test_a_repeated_denial_stays_dated_by_the_newest_answer(kind, how):
    """dn3a's payer, whose window runs from each remittance (TESTCARE HEALTH: 180 days), dates the claim sent again and
    denied on Oct 15 from that answer: open until 2027-04-13, a gap here where no item holds it (detection's item, the
    first claim id's, stays in Work now under that answer's window: DN3's states side, below). Aetna counts from its first
    decision of the same service with the same reason, so a first answer that gave another reason (CO-16, then CO-50), a
    first denial by another payer, a first denial the payer has reversed since (it reprocessed the claim: that decision no
    longer stands) and a copy of the denial on the same remittance each leave the denial dated from Oct 15."""
    c = kind.conn
    if how == "window_from_the_remittance":
        _repeated(c, first=TC, again=TC)
    elif how == "another_reason":
        _repeated(c, carc="50")
    elif how == "another_payer":
        _repeated(c, first=dict(payer="OTHERPLAN HEALTH", payer_id="OP001"))
    elif how == "reversed_since":
        _repeated(c)
        remit(c, "2026-05-04", RS + "C001", [("99213", -150, 0, [("CO", "16", -150)], "2026-03-02")], status="22", **AE)
    else:
        _repeated(c, on=("2026-10-15", "2026-10-15"))
    assert _dated(kind) == ([(RS_KEY, 9000, "2027-04-13")], [])


@pytest.mark.parametrize("how, last_day", [("denied_again_before", "2026-09-16"), ("reprocessed", "2026-10-31"),
                                           ("another_payers_reversal", "2026-09-16")])
def test_a_denial_repeated_twice_is_dated_by_the_first_decision_that_stands(kind, how, last_day):
    """Aetna denied the visit on Mar 20 and again on May 4, then denied the claim sent again on Oct 15: dated from Mar 20,
    its first decision, whose 180 days closed on Sep 16. When the May 4 answer came with a reversal of the first (the
    payer reprocessed the claim), the decision that stands is May 4's, and its 180 days closed on Oct 31. Another payer's
    reversal of the service on May 4 leaves Aetna's first decision standing: Sep 16. Past its window each time, never a
    gap."""
    c = kind.conn
    _repeated(c)
    if how == "another_payers_reversal":
        remit(c, "2026-05-04", RS + "C001", [("99213", -150, 0, [("CO", "16", -150)], "2026-03-02")], status="22",
              payer="OTHERPLAN HEALTH", payer_id="OP001")
    else:
        if how == "reprocessed":
            remit(c, "2026-05-04", RS + "C001", [("99213", -150, 0, [("CO", "16", -150)], "2026-03-02")], status="22", **AE)
        remit(c, "2026-05-04", RS + "C001", [("99213", 150, 0, [("CO", "16", 150)], "2026-03-02")], status="4", **AE)
    assert _dated(kind) == ([], [(RS_KEY, 9000, last_day)])


def test_a_repeated_denial_across_a_years_end_is_dated_by_the_first(kind):
    """Aetna denied the visit of Dec 15, 2025 on Dec 30, then the claim sent again on Mar 2, 2026: its 180 days ran from
    Dec 30 to Jun 28, 2026, so on Jul 1 the denial is past its window (dated from Mar 2 it read as open until Aug 29)."""
    c = kind.conn
    _repeated(c, on=("2025-12-30", "2026-03-02"), svc="2025-12-15")
    assert _dated(kind, "2026-07-01") == ([], [(f"{RS}|2025-12-15|99213", 9000, "2026-06-28")])


@pytest.mark.parametrize("second, dated", [
    (AE, ([], [(RS_KEY, 1800, "2026-09-16")])),
    (dict(payer="OTHERPLAN HEALTH", payer_id="OP001"), ([(RS_KEY, 1800, "2027-04-13")], [])),
], ids=["initial_decision", "from_the_remittance"])
def test_a_second_payers_repeated_denial_is_dated_as_the_first_payers_is(kind, second, dated):
    """_second_denials: the first payer paid $72 on Mar 10 and left $18 on the patient's share; the second payer denied
    that share (CO-16) on Mar 20, then again on Oct 15. Aetna counts from its initial decision: past its window since Sep
    16. A payer whose window runs from each remittance: a gap of $18 until 2027-04-13."""
    c = kind.conn
    usual(c)
    remit(c, "2026-03-10", RS + "C001", [("99213", 150, 72, [("PR", "2", 18), ("CO", "45", 60)], "2026-03-02", {"allowed": 90})])
    for day in ("2026-03-20", "2026-10-15"):
        remit(c, day, RS + "C001", [("99213", 150, 0, [("CO", "16", 18)], "2026-03-02")], status="2", **second)
    assert _dated(kind) == dated


def test_detection_and_the_audit_agree_on_a_repeated_denial_past_the_first_decisions_window(kind):
    """dn3d, two runs: detection's item for Aetna's Mar 20 denial is listed on Apr 1; the claim sent again is denied the
    same way on Oct 15, and on Nov 22 the item has expired (Aetna's 180 days from the initial claim decision closed on Sep
    16). The audit dates the line the same way: past its window, never a gap."""
    c = kind.conn
    usual(c, payer="AETNA", payer_id="AE001")
    remit(c, "2026-03-20", RS + "C001", [("99213", 150, 0, [("CO", "16", 150)], "2026-03-02")], status="4", **AE)
    Detector(kind.store, "d1", today="2026-04-01").run()
    remit(c, "2026-10-15", RS + "C002", [("99213", 150, 0, [("CO", "16", 150)], "2026-03-02")], status="4", **AE)
    Detector(kind.store, "d2", today=TODAY).run()
    got = [tuple(x) for x in c.execute("""SELECT substr(patient_control_number, 10), work_state FROM findings
                                           WHERE patient_control_number LIKE ? ORDER BY 1""", (RS + "%",))]
    assert got == [("C001", "expired")]
    kind.reopen()
    a = audit(kind.conn)
    r = a["rows"]["denials"]
    assert (r["gap_n"], r["listed_n"], r["held_n"]) == (0, 0, 0)
    assert (a["past_window"]["denials"]["n"], a["past_window"]["denials"]["cents"]) == (1, 9000)
    assert _dated(kind) == ([], [(RS_KEY, 9000, "2026-09-16")])


def _reprocessed(c, how: str, status: str = "1", on: tuple = ("2026-03-20", "2026-10-15"), svc: str = "2026-03-02") -> None:
    """Aetna's first answer to the visit's claim on Mar 20 (CO-16; or `how` 'deductible_first', the visit allowed onto the
    patient's deductible), then on Oct 15 its denial of the visit for another reason (CO-50): the same claim processed again
    (its own claim number, or the same claim id received the same day), or a claim it received again."""
    usual(c, **AE)
    first = [("PR", "1", 90), ("CO", "45", 60)] if how == "deductible_first" else [("CO", "16", 150)]
    a = remit(c, on[0], RS + "C001", [("99213", 150, 0, first, svc)], status="1" if how == "deductible_first" else status, **AE)[0]
    b = remit(c, on[1], RS + "C001", [("99213", 150, 0, [("CO", "50", 150)], svc)], status=status, **AE)[0]
    marks = {"same_received_date": ((None, "2026-03-06"), (None, "2026-03-06")),
             "received_again": (("PC-ONE", "2026-03-06"), ("PC-TWO", "2026-09-20")),
             "nothing_names_the_claim": ((None, None), (None, None))}
    for lk, (number, received) in zip((a, b), marks.get(how, (("PC-ONE", None), ("PC-ONE", None)))):
        c.execute("""UPDATE claims SET payer_claim_control_number = ?, received_date = ?
                     WHERE claim_key = (SELECT claim_key FROM lines WHERE line_key = ?)""", (number, received, lk))
    if how == "reversed_since":
        remit(c, "2026-05-04", RS + "C001", [("99213", -150, 0, [("CO", "16", -150)], svc)], status="22", **AE)
    c.commit()


@pytest.mark.parametrize("how, by_the_first", [
    ("same_claim_number", True), ("same_received_date", True), ("deductible_first", True),
    ("received_again", False), ("nothing_names_the_claim", False), ("reversed_since", False)])
def test_a_claim_the_payer_reprocessed_for_another_reason_is_dated_by_its_first_answer(kind, how, by_the_first):
    """DN3 beside release 1's rule for the item (states.first_denial: tests/test_original_determination.py). A payer whose
    window runs from its initial decision answered the visit's claim on Mar 20, then processed the very same claim again on
    Oct 15 and denied the visit for another reason: that is no new initial decision, so the denial is past its window since
    Sep 16, as its item is, never a gap open until Apr 13. The same claim: the payer's own claim number, or the same claim
    id received the same day; its first answer counts whatever it said, the deductible included. A claim it received again
    (a corrected claim), an answer nothing ties to the first claim, and a first answer the payer reversed since leave the
    denial dated from Oct 15."""
    c = kind.conn
    _reprocessed(c, how)
    assert _dated(kind) == (([], [(RS_KEY, 9000, "2026-09-16")]) if by_the_first else ([(RS_KEY, 9000, "2027-04-13")], []))


def test_a_second_payers_reprocessing_of_the_same_claim_is_dated_by_its_first_answer(kind):
    """_second_denials reads the window's start the same way: the first payer left $18 on the patient's share; Aetna as the
    second payer denied it on Mar 20 (CO-16), then processed the same claim again on Oct 15 for another reason (CO-50)."""
    c = kind.conn
    usual(c)
    remit(c, "2026-03-10", RS + "C001", [("99213", 150, 72, [("PR", "2", 18), ("CO", "45", 60)], "2026-03-02", {"allowed": 90})])
    for day, carc in (("2026-03-20", "16"), ("2026-10-15", "50")):
        lk = remit(c, day, RS + "C001", [("99213", 150, 0, [("CO", carc, 18)], "2026-03-02")], status="2", **AE)[0]
        c.execute("""UPDATE claims SET payer_claim_control_number = 'PC-ONE'
                     WHERE claim_key = (SELECT claim_key FROM lines WHERE line_key = ?)""", (lk,))
    c.commit()
    assert _dated(kind) == ([], [(RS_KEY, 1800, "2026-09-16")])


@pytest.mark.parametrize("number, status, adjs, left", [
    ("PC-ONE", "1", [("CO", "45", 70), ("PR", "1", 80)], []),                       # the very claim it had refused, answered again as if it paid first
    ("PC-ONE", "2", [("CO", "45", 70), ("PR", "1", 80)], []),
    ("PC-TWO", "1", [("CO", "45", 70), ("PR", "1", 80)], []),                       # on another claim of its own
    ("PC-ONE", "1", [("CO", "16", 150)], [("second_payer_denied", 9000)]),          # refused again: the share the first one left, still
], ids=["as the first payer", "as the second", "another claim", "refused again"])
def test_a_second_plan_that_answers_its_refused_claim_again_has_answered_the_share(kind, number, status, adjs, left):
    """Two plans of one company share a payer id. The first put its $90 on the patient's deductible. The second refused the claim for a paper it wanted (A1), then
    answered the same claim of its own again and put what it allows on the patient, this time under the first payer's status: its refusal asks for nothing more
    (2 Jan 2027: the weekly check named it as money on no list)."""
    c = kind.conn
    usual(c)
    one = dict(payer="UMR", payer_id="PP001", cfi="12")
    two = dict(payer="UHC INTEGRATED SERVICES", payer_id="PP001", cfi="12")
    remit(c, "2026-08-10", RS + "C001", [("99213", 150, 0, [("PR", "1", 90), ("CO", "45", 60)], "2026-07-20", {"allowed": 90})], **one)
    for day, st, adj, no in (("2026-09-20", "2", [("CO", "A1", 150)], "PC-ONE"), ("2026-10-02", "1", [("OA", "18", 150)], "PC-COPY"),
                             ("2026-10-15", status, adjs, number)):
        lk = remit(c, day, RS + "C002", [("99213", 150, 0, adj, "2026-07-20")], status=st, **two)[0]
        c.execute("UPDATE claims SET payer_claim_control_number = ? WHERE claim_key = (SELECT claim_key FROM lines WHERE line_key = ?)", (no, lk))
    c.commit()
    audit(c)
    assert [(x["category"], x["cents"]) for x in gaps(c)] == left, gaps(c)


def test_a_claim_reprocessed_across_a_years_end_is_dated_by_its_first_answer(kind):
    """The visit of Dec 15, 2025 answered on Dec 30, its claim processed again on Mar 2, 2026: Aetna's 180 days ran from Dec
    30 to Jun 28, 2026."""
    c = kind.conn
    _reprocessed(c, "same_claim_number", on=("2025-12-30", "2026-03-02"), svc="2025-12-15")
    assert _dated(kind, "2026-07-01") == ([], [(f"{RS}|2025-12-15|99213", 9000, "2026-06-28")])


@pytest.mark.parametrize("how, state", [("same_claim_number", "expired"), ("received_again", "work_now")])
def test_detection_and_the_audit_agree_on_a_claim_the_payer_reprocessed(kind, how, state):
    """One analysis on Nov 22: the item of the Oct 15 denial has expired when that answer is the payer's reprocessing of the
    claim it first answered on Mar 20, and the audit counts the line past its window, never a gap; when the payer received
    the claim again, both keep it open."""
    c = kind.conn
    _reprocessed(c, how)
    Detector(kind.store, "d1", today=TODAY).run()
    got = [tuple(x) for x in c.execute("SELECT payment_date, work_state FROM findings WHERE patient_control_number LIKE ?", (RS + "%",))]
    assert got == [("2026-10-15", state)], got
    kind.reopen()
    a = audit(kind.conn)
    r, past = a["rows"]["denials"], a["past_window"].get("denials") or {}
    assert (r["gap_n"], r["listed_n"], past.get("n", 0), past.get("cents", 0)) == ((0, 0, 1, 9000) if state == "expired" else (0, 1, 0, 0))


# ================================ DN3: the states' side, a whole claim denied again after a resend, read by two analyses
RA = "ZZ00T0986"
OP = dict(payer="OTHERPLAN HEALTH", payer_id="OP001")


def _resent(kind, case: str = "the_same_reason", who: dict = TC, on: tuple = ("2026-03-20", "2026-10-15"), svc: str = "2026-03-02",
            runs: tuple = ("2026-04-01", TODAY)) -> list:
    """`who`'s usual $90 for 99213 and its CO-16 denial of the whole claim on the bill's first claim id, which a first
    analysis lists (none when runs[0] is None); then the claim sent again (under the bill's next claim id, or its own) and
    denied again, which a second analysis reads. The serverless host's image is saved and loaded again after each analysis.
    Each item of the bill as (its claim id's last part, work state, state rule, the later window it is open under)."""
    c = kind.conn
    usual(c, payer=who["payer"], payer_id=who["payer_id"])
    remit(c, on[0], RA + "C001", [("99213", 150, 0, [("CO", "16", 150)], svc)], status="4", **who)
    if runs[0]:
        Detector(kind.store, "d1", today=runs[0]).run()
        kind.reopen()
    c = kind.conn
    again = RA + ("C001" if case == "under_its_own_claim_id" else "C002")
    lines = [("99213", 150, 0, [("CO", {"another_reason": "50", "a_copy": "18"}.get(case, "16"), 150)], svc)]
    if case == "a_new_service_beside_it":
        usual(c, code="11102", paid=100, charge=180, start=620)
        lines.append(("11102", 180, 0, [("CO", "16", 180)], svc))
    remit(c, on[1], again, lines, status="4", **who)
    if case in ("reprocessed", "reversed_since"):
        remit(c, "2026-11-10", again, [("99213", -150, 0, [("CO", "16", -150)], svc)], status="22", **who)
        if case == "reprocessed":
            remit(c, "2026-11-10", again, [("99213", 150, 0, [("CO", "16", 150)], svc)], status="4", **who)
    elif case == "another_payer_too":
        remit(c, "2026-11-01", again, [("99213", 150, 0, [("CO", "16", 150)], svc)], status="4", **OP)
    Detector(kind.store, "d2", today=runs[1]).run()
    kind.reopen()
    return [tuple(x) for x in kind.conn.execute("""SELECT substr(patient_control_number, 10), work_state, state_rule, late_until
                                                   FROM findings WHERE patient_control_number LIKE ? ORDER BY 1""", (RA + "%",))]


def _dispute_windows(kind, claim: str, today: str = TODAY) -> list:
    """The payer's dispute windows states.windows gives the bill's item of this claim id: (last day, the words that say it
    is counted from the payer's answer to the claim sent again, or None)."""
    from remitwatch import states
    item = dict(kind.conn.execute("SELECT * FROM findings WHERE patient_control_number = ?", (RA + claim,)).fetchone())
    fx = states.facts_of(kind.conn, [item], today=today)[item["finding_id"]]
    wins = states.windows(item, item["appeal_deadline"], item["deadline_basis"], fx)
    return [(w["date"], w["basis"].partition(". Counted from ")[2] or None) for w in wins if w["what"] == "the payer's dispute window"]


@pytest.mark.parametrize("case, late_until", [
    ("the_same_reason", "2027-04-13"), ("another_reason", "2027-04-13"), ("a_copy", "2027-04-13"),
    ("under_its_own_claim_id", "2027-04-13"), ("reprocessed", "2027-05-09"), ("reversed_since", "2027-04-13"),
    ("another_payer_too", "2027-04-13")])
def test_a_whole_claim_denied_again_after_a_resend_stays_in_work_now_under_the_new_answers_window(kind, case, late_until):
    """dn3a: TESTCARE HEALTH, whose window runs from each remittance (180 days), denied the whole claim on Mar 20, and a first
    analysis listed it on Apr 1. The claim sent again was denied again on Oct 15 (the same reason, another reason, as a copy,
    under the bill's next claim id or its own), and the second analysis, on Nov 22, keeps the first claim id's item as the
    claim's carrier. Its own deadline passed on Sep 16, but the payer's new answer opened a window until Apr 13, 2027, as
    when one analysis reads both answers (the newest submission carries the claim): the item stays in Work now under that
    window, and the audit finds the line listed. The payer reprocessed the claim sent again on Nov 10 (reversed and denied
    it again): its window runs from Nov 10. A reversal is no answer of its own. Another payer's denial of the claim since
    (Nov 1) is that payer's own item, never this one's window: as when one analysis reads every answer, the bill's newest
    whole-claim denial carries the bill (K15) and this item waits under it, open until Apr 13 (expired before)."""
    got = _resent(kind, case)
    state = ("waiting", "listed_under") if case == "another_payer_too" else ("work_now", "open_late")
    assert got[0] == ("C001", *state, late_until)
    answered = "Nov 10, 2026" if case == "reprocessed" else "Oct 15, 2026"
    assert _dispute_windows(kind, "C001") == [(late_until, f"the payer's answer of {answered} to the claim sent again")]
    if case == "another_payer_too":
        assert got[1:] == [("C002", "work_now", "open", None)]
    r = _row(kind)
    assert (r["gap_n"], r["gap_cents"]) == (0, 0)


def test_a_resend_that_adds_a_service_keeps_the_first_claims_item_open_under_the_new_answer(kind):
    """The claim sent again on Oct 15 bills a biopsy beside the visit and the payer denies both: the second analysis lists the
    biopsy on the new claim id's own item and keeps the visit on the first claim id's, whose own deadline passed on Sep 16.
    The payer's new answer of the visit keeps that item in Work now until Apr 13, 2027."""
    got = _resent(kind, "a_new_service_beside_it")
    assert got == [("C001", "work_now", "open_late", "2027-04-13"), ("C002", "work_now", "open", None)]
    r = _row(kind)
    assert (r["gap_n"], r["gap_cents"]) == (0, 0)


def test_a_whole_claim_denied_again_across_a_years_end(kind):
    """The visit of Dec 15, 2025, denied as a whole claim on Dec 30 and listed on Jan 5; the claim sent again was denied on
    Jan 20, 2026. On Jul 10 the first answer's 180 days have closed (Jun 28), the new answer's run to Jul 19: Work now."""
    got = _resent(kind, on=("2025-12-30", "2026-01-20"), svc="2025-12-15", runs=("2026-01-05", "2026-07-10"))
    assert got == [("C001", "work_now", "open_late", "2026-07-19")]
    words = "the payer's answer of Jan 20, 2026 to the claim sent again"
    assert _dispute_windows(kind, "C001", "2026-07-10") == [("2026-07-19", words)]


@pytest.mark.parametrize("again, today, state, words", [
    (None, "2027-01-10", ("work_now", "open_late", "2027-03-02", "corrected"), "window to appeal closed on Jul 18, 2026."),
    ("2026-05-15", "2026-08-01", ("work_now", "open_late", "2026-09-12", "appeal"), None),
    ("2026-05-15", "2027-01-10", ("work_now", "open_late", "2027-03-02", "corrected"), "window to appeal closed on Sep 12, 2026."),
    ("2026-12-15", "2027-01-10", ("work_now", "open_late", "2027-04-14", "appeal"), None),
    ("2026-12-15", "2027-03-10", ("work_now", "open_late", "2027-04-14", "appeal"), None),
    ("2026-12-15", "2027-04-20", ("expired", "expired", None, None), None),
], ids=["not_sent_again", "new_window_open", "new_window_closed", "new_window_outlives_the_corrected_limit", "after_the_corrected_limit",
        "every_window_closed"])
def test_an_item_to_appeal_stays_an_appeal_while_the_window_of_the_answer_to_the_resend_is_open(kind, again, today, state, words):
    """Release 1 dates an item to appeal by its payer's window to appeal and keeps the payer's corrected-claim limit behind it
    (states.legal_route); this group dates the same item by the payer's new answer to the claim sent again. Read together:
    Anthem's Medicare Advantage plan (120 days from each remittance to appeal, a corrected claim within 365 days of the date
    of service, Mar 2, 2027) denied the visit of Mar 2, 2026 on Mar 20 (CO-B7), and a first analysis listed it on Apr 1.
    Never sent again: from Jul 19 only a corrected claim can go, and the words say the window to appeal closed on Jul 18.
    Denied again on May 15: an appeal until Sep 12, then the corrected claim, and the words name Sep 12, the day the newest
    window closed (Jul 18 before). Denied again on Dec 15: an appeal until Apr 14, 2027, though the corrected-claim limit
    closes first (the words said "Do not appeal" while the new answer's window was open)."""
    from remitwatch import story
    ma = dict(payer="ANTHEM BLUE CROSS", payer_id="ZZ016", cfi="16")
    usual(kind.conn, payer=ma["payer"], payer_id=ma["payer_id"])
    denied = lambda day, pcn, status: remit(kind.conn, day, RA + pcn, [("99213", 150, 0, [("CO", "B7", 150)], "2026-03-02")],  # noqa: E731
                                            status=status, **ma)
    denied("2026-03-20", "C001", "1")
    Detector(kind.store, "d1", today="2026-04-01").run()
    kind.reopen()
    if again:
        denied(again, "C002", "4")
    Detector(kind.store, "d2", today=today).run()
    kind.reopen()
    items = [tuple(x) for x in kind.conn.execute("""SELECT finding_id, work_state, state_rule, late_until, late_kind FROM findings
                                                    WHERE patient_control_number LIKE ? AND COALESCE(stale, 0) = 0""", (RA + "%",))]
    assert [x[1:] for x in items] == [state]
    step = story.next_step(kind.conn, items[0][0], today=today)["instructions"]
    assert ("Do not appeal" in step) == bool(words)
    if words:
        assert words in step and "A corrected claim can still go until Mar 2, 2027" in step


@pytest.mark.parametrize("case, items, windows", [
    ("one_analysis", [("C002", "work_now", "open", None)], ("C002", [("2027-04-13", None)])),
    ("initial_decision", [("C001", "expired", "expired", None)], ("C001", [("2026-09-16", None)])),
])
def test_a_resend_read_in_one_analysis_or_by_a_payer_counting_from_its_first_decision_is_dated_as_before(kind, case, items, windows):
    """One analysis that reads both answers lists the claim on the newest submission, dated from its own answer (Oct 15):
    no later answer, nothing counted from a resend. Aetna counts from its initial claim decision: the first claim id's item
    keeps the window from Mar 20 and has expired (the audit counts the line past its window: DN3's audit side)."""
    runs = (None, TODAY) if case == "one_analysis" else ("2026-04-01", TODAY)
    got = _resent(kind, who=AE if case == "initial_decision" else TC, runs=runs)
    assert got == items
    assert _dispute_windows(kind, windows[0]) == windows[1]


def _line_resent(kind, runs: tuple = ("2026-04-01", TODAY), again: dict = TC) -> list:
    """TESTCARE HEALTH paid the biopsy of Mar 2 and denied the visit beside it (CO-16) on Mar 20, which a first analysis lists
    (none when runs[0] is None); the visit sent again alone (the bill's next claim id) was denied as a whole claim on Oct
    15 by `again`, and a second analysis reads it. Each item of the bill as (claim id's last part, code, signal, work
    state, state rule, the later window it is open under)."""
    c = kind.conn
    usual(c)
    usual(c, code="11102", paid=100, charge=180, start=620)
    remit(c, "2026-03-20", RA + "C001", [("99213", 150, 0, [("CO", "16", 150)], "2026-03-02"),
                                         ("11102", 180, 100, [("CO", "45", 80)], "2026-03-02")], status="1", **TC)
    if runs[0]:
        Detector(kind.store, "d1", today=runs[0]).run()
        kind.reopen()
    remit(kind.conn, "2026-10-15", RA + "C002", [("99213", 150, 0, [("CO", "16", 150)], "2026-03-02")], status="4", **again)
    Detector(kind.store, "d2", today=runs[1]).run()
    kind.reopen()
    return [tuple(x) for x in kind.conn.execute("""SELECT substr(patient_control_number, 10), procedure_code, signal, work_state,
                                                          state_rule, late_until FROM findings
                                                   WHERE patient_control_number LIKE ? ORDER BY 1, 2""", (RA + "%",))]


@pytest.mark.parametrize("runs", [("2026-04-01", TODAY), (None, TODAY)], ids=["two_analyses", "one_analysis"])
def test_a_line_denied_then_sent_again_and_denied_as_a_whole_claim_stays_in_work_now_under_the_new_answer(kind, runs):
    """DN3 in a line's form: the payer paid the biopsy and denied the visit on Mar 20; the visit sent again alone was denied as
    a whole claim on Oct 15. Detection lists that denial on the visit's own line item (denied again as a line: one service,
    one listing), dated by Mar 20's answer, whose 180 days closed on Sep 16. The payer's new answer opened a window until
    Apr 13, 2027: the item stays in Work now under it, whether one analysis or two read the answers, and the audit finds
    the line listed (before, the item expired and the audit counted $90 nobody worked)."""
    assert _line_resent(kind, runs) == [("C001", "99213", "DENIED_MISSING_INFO", "work_now", "open_late", "2027-04-13")]
    r = _row(kind)
    assert (r["gap_n"], r["gap_cents"], r["listed_n"]) == (0, 0, 1)


def test_another_payers_whole_claim_denial_since_never_dates_a_lines_denial(kind, monkeypatch):
    """The visit sent again went to OTHERPLAN HEALTH, which denied the whole claim on Oct 15: that answer is no answer of
    TESTCARE HEALTH's, so TESTCARE's line item keeps its own window (Sep 16, confirmed here) and has expired."""
    confirm_appeal(monkeypatch, "Testcare Health")
    got = _line_resent(kind, again=OP)
    assert got[0] == ("C001", "99213", "DENIED_MISSING_INFO", "expired", "expired", None)


TC_MA = dict(TC, cfi="16")      # TESTCARE HEALTH's payer id answering as its Medicare Advantage product (another group by name)


def _resent_as(kind, form: str, today: str = TODAY) -> tuple:
    """TESTCARE HEALTH (TC001) denied the visit on Mar 20, the whole claim (`form` 'whole_claim') or the visit's line beside
    a biopsy it paid ('line'), and a first analysis listed it on Apr 1. The visit was sent again (C002) and TC001 denied
    the whole claim on Oct 15 as its Medicare Advantage product (filing indicator 16: the payer group 'Testcare Health
    Medicare Advantage', whose conservative window is 60 days, to Dec 14, and its own limit 65, to Dec 19). A second
    analysis on `today`. Returns the bill's items that list the visit as (claim id's last part, work state, state rule, the
    later window it is open under), the payer's dispute windows of the first item and the audit's denials row."""
    if form == "line":
        got = _line_resent(kind, ("2026-04-01", today), again=TC_MA)
        got = [(x[0], *x[3:]) for x in got if x[1] == "99213"]
    else:
        c = kind.conn
        usual(c)
        remit(c, "2026-03-20", RA + "C001", [("99213", 150, 0, [("CO", "16", 150)], "2026-03-02")], status="4", **TC)
        Detector(kind.store, "d1", today="2026-04-01").run()
        kind.reopen()
        remit(kind.conn, "2026-10-15", RA + "C002", [("99213", 150, 0, [("CO", "16", 150)], "2026-03-02")], status="4", **TC_MA)
        Detector(kind.store, "d2", today=today).run()
        kind.reopen()
        got = [tuple(x) for x in kind.conn.execute("""SELECT substr(patient_control_number, 10), work_state, state_rule, late_until
                                                       FROM findings WHERE patient_control_number LIKE ? AND COALESCE(stale, 0) = 0
                                                       ORDER BY 1""", (RA + "%",))]
    return got, _dispute_windows(kind, "C001", today), _row(kind, today)


@pytest.mark.parametrize("form", ["whole_claim", "line"])
def test_the_same_payer_id_denying_the_resend_as_another_of_its_products_dates_the_item_by_that_products_window(kind, form):
    """Detection folds a bill's whole-claim denials by the payer id (else its name), so TC001's denial of the claim sent
    again, given as its Medicare Advantage product, is listed on the first claim id's item (the whole claim's carrier, or
    the line's denial it is folded into), never on an item of its own. That answer opened a window: the item stays in Work
    now under it, counted from Oct 15 by that product's own rule (60 days, its own limit 65: Dec 19), as the audit dates
    the line, which finds it listed. Before, the states read the payer by payer group only: the item expired by its own
    first window (Sep 16) and the audit counted the money nobody worked."""
    got, wins, r = _resent_as(kind, form)
    assert got == [("C001", "work_now", "open_late", "2026-12-19")], got
    assert wins == [("2026-12-19", "the payer's answer of Oct 15, 2026 to the claim sent again")]
    assert (r["gap_n"], r["listed_n"]) == (0, 1)


@pytest.mark.parametrize("form", ["whole_claim", "line"])
def test_past_the_other_products_window_the_item_expires_and_the_audit_counts_it_past_its_window(kind, form, monkeypatch):
    """Guard: the window that answer opened is that product's own (Dec 19), never the first product's 180 days from it (Apr
    13, 2027). On Dec 21 the item has expired, and the audit counts the line past its window, never a gap. (Both products'
    windows are confirmed here: a limit nobody confirmed closes nothing by itself.)"""
    confirm_appeal(monkeypatch, "Testcare Health")
    confirm_appeal(monkeypatch, "Testcare Health Medicare Advantage", 60, legal=65)
    got, wins, r = _resent_as(kind, form, today="2026-12-21")
    assert got == [("C001", "expired", "expired", None)], got
    assert wins == [("2026-12-19", "the payer's answer of Oct 15, 2026 to the claim sent again")]
    assert (r["gap_n"], r["listed_n"]) == (0, 0)


def test_only_the_same_payers_whole_claim_denial_since_dates_a_denial_from_that_answer():
    """states.answered_again, answer by answer, for TESTCARE HEALTH's whole-claim denial of Mar 20 (a window from each
    remittance): its own answer, an answer before it, a reversal, another payer's answer and a claim the payer processed
    since (a line's own item carries that one, or a payment settles it) date nothing; the payer's whole claim denied again
    since does, the newest of them, with or without service lines. A line's denial counts a line of its service only, and
    an underpayment (its line was paid) or an item of another kind never; nor does a payer whose window runs from its
    initial decision (first_denial), nor an item without its facts."""
    from remitwatch import states
    item = dict(signal="CLAIM_DENIED_UNPAID", category="denial", payment_date="2026-03-20", payer_group="Testcare Health",
                line_key=None, paid_cents=0)
    rule = {"label": "Default 180 days"}

    def row(day: str, status: str = "4", payer: str = "TESTCARE HEALTH", line: str | None = "L1") -> dict:
        return {"date": day, "status": status, "payer": payer, "cfi": "CI", "line_key": line}

    def again(rows: list, **kw) -> str | None:
        return states.answered_again({"item": dict(item, **kw), "r835": {"rows": rows}}, rule)

    assert again([row("2026-03-20"), row("2026-02-01")]) is None
    assert again([row("2026-10-15")]) == "2026-10-15"
    assert again([row("2027-01-04"), row("2026-10-15")]) == "2027-01-04"
    assert again([row("2026-10-15"), row("2026-11-10", "22")]) == "2026-10-15"
    assert again([row("2026-10-15", "1"), row("2026-10-16", "19"), row("2026-10-17", "2")]) is None
    assert again([row("2026-10-15", payer="OTHERPLAN HEALTH")]) is None
    assert again([row("2026-10-15", line=None)]) == "2026-10-15"
    assert again([row("2026-10-15", None)]) is None
    line = dict(signal="DENIED_MISSING_INFO", line_key="LK1")
    assert again([row("2026-10-15")], **line) == "2026-10-15"
    assert again([row("2026-10-15", line=None)], **line) is None
    assert again([row("2026-10-15")], **dict(line, paid_cents=5000)) is None
    assert again([row("2026-10-15")], **dict(line, signal="UNDERPAID", category="underpayment")) is None
    assert again([row("2026-10-15")], signal="NO_ANSWER", category="no_answer") is None
    assert states.answered_again({"item": item, "r835": {"rows": [row("2026-10-15")]}},
                                 {"label": "Within 180 days of the initial claim decision"}) is None
    assert states.answered_again(None, rule) is None


def test_the_same_payer_id_as_another_product_dates_a_denial_from_its_answer_by_that_products_rule():
    """states.again_answer, answer by answer: the item's own answer is TC001's (TESTCARE HEALTH, a commercial plan). A later
    whole-claim denial under TC001 as its Medicare Advantage product (filing indicator 16, another payer group by name) is
    the same payer, as detection groups a bill's denials by the payer id, else its name: it dates the item, by that
    product's own rule. Another payer id of another group, or another payer's name with no id, dates nothing. Where the
    item's own payer counts from its initial decision, the other product's answer still opens that product's window; where
    that product's own rule counts from its first decision, its first answer since is the one counted."""
    from remitwatch import states
    first = {"label": "Within 180 days of the initial claim decision"}
    rule = {"label": "Default 180 days"}

    def row(day: str, ck: str = "K2", cfi: str = "16", pid: str | None = "TC001", payer: str = "TESTCARE HEALTH",
            status: str = "4", line: str | None = "L2") -> dict:
        return {"date": day, "status": status, "payer": payer, "payer_id": pid, "cfi": cfi, "line_key": line, "claim_key": ck}

    own = row("2026-03-20", ck="K1", cfi="CI", line="L1")

    def again(rows: list, r: dict = rule, **kw) -> tuple:
        item = dict(signal="CLAIM_DENIED_UNPAID", category="denial", payment_date="2026-03-20", payer_group="Testcare Health",
                    payer_kind="other", line_key=None, claim_key="K1", paid_cents=0, payer_name="TESTCARE HEALTH",
                    payer_id="TC001", claim_filing_indicator="CI")
        d, got = states.again_answer({"item": dict(item, **kw), "r835": {"rows": [own] + rows}}, r)
        return d, str(got.get("label") or "")[:17]

    assert again([row("2026-10-15")]) == ("2026-10-15", "Medicare Advantag")
    assert again([row("2026-10-15", line=None)]) == ("2026-10-15", "Medicare Advantag")
    assert again([row("2026-10-15"), row("2026-11-02", cfi="CI")]) == ("2026-11-02", "Default 180 days")
    assert again([row("2026-11-02"), row("2026-10-15", cfi="CI")]) == ("2026-11-02", "Medicare Advantag")
    assert again([row("2026-10-15", status="22"), row("2026-10-16", status="1")]) == (None, "Default 180 days")
    assert again([row("2026-10-15", pid="TC002")]) == (None, "Default 180 days")
    assert again([row("2026-10-15", pid=None, payer="OTHERPLAN HEALTH", cfi="CI")]) == (None, "Default 180 days")
    assert again([row("2026-10-15")], first) == ("2026-10-15", "Medicare Advantag")
    assert again([row("2026-10-15", cfi="CI")], first) == (None, "Within 180 days o")
    # a line's item: the payer id of its own line, a line of its service only
    line = dict(signal="DENIED_MISSING_INFO", line_key="L1", claim_key="K1")
    assert again([row("2026-10-15")], **line) == ("2026-10-15", "Medicare Advantag")
    assert again([row("2026-10-15", line=None)], **line) == (None, "Default 180 days")
    assert states.answered_again({"item": dict(signal="CLAIM_DENIED_UNPAID", payment_date="2026-03-20", payer_group="Testcare Health",
                                               line_key=None, claim_key="K1", paid_cents=0),
                                  "r835": {"rows": [own, row("2026-10-15")]}}, rule) == "2026-10-15"



# ============================= DN9 on the states' side: a charge removed after the resend the first submission's item carries
def _bare_denial(c, day: str, pcn: str, svc: str, who: dict = TC, carc: str = "16") -> None:
    """`who`'s denial of the whole claim with no service lines: a claim-level CO-`carc` only (CO-16 by default)."""
    lk = remit(c, day, pcn, [("99213", 150, 0, [], svc)], status="4", **who)[0]
    c.execute("DELETE FROM lines WHERE line_key = ?", (lk,))
    _claim_reason(c, pcn, carc, 150)


def _carried_then_removed(kind, form: str = "whole_claim", runs: tuple = ("2026-04-01", TODAY), work: str | None = None,
                          work_at: str = "2026-05-01T15:00:00+00:00", again: dict = TC, status: str = "4", beside: bool = False,
                          bare: bool = False, svc: str = "2026-03-02", kept: bool = False, biopsy_in_ema: bool = False,
                          bare_carc: str = "16", first_carc: str = "16", days: tuple = ("2026-03-05", "2026-03-20", "2026-10-01", "2026-10-15", "2026-10-20", "2026-11-20")) -> tuple:
    """TESTCARE HEALTH denied the visit's first submission (C001, its claim file sent days[0]) on days[1]: the whole claim
    (`form` 'whole_claim') or the visit's line beside a biopsy it paid ('line'), and a first analysis lists it (none when
    runs[0] is None). A person may have worked that item (`work`: 'note', a note on it at `work_at`; 'sent_then_to_do',
    marked Sent on May 1, then set back to To do on May 2; 'notes_before_and_after', a note on May 1 and another on Oct
    17). The visit was sent again under the bill's next claim id (C002,
    its claim file sent days[2] to `again`, with a biopsy beside it when `beside`), and `again` answered it on days[3]
    (claim status `status`: 4 the whole claim denied, 1 the visit's line denied; `bare`: a whole-claim denial with no
    service lines, its claim-level reason CO-`bare_carc`). `first_carc`: the reason of the first answer's visit line (97, a
    bundled line, allowed $90 and paid nothing). Then a person took the charge off in EMA (no charge, no units and no money left on the line, which
    carried the charge first; its newest posting days[4], the report's day days[5]; `kept`: the charge still stands on the
    line, $150 open; `biopsy_in_ema`: EMA's claim, which keeps one link for every submission of the bill, also holds the
    biopsy, charged and paid), and a second analysis (runs[1]) reads
    it all; the serverless host's image is saved and loaded again after each step. Returns the bill's items that list the
    visit, as (claim id's last part, work state, state rule), the audit's denials row and the owner's report of staff
    write-offs, as (items, cents), all on runs[1]."""
    from remitwatch import actions, settled
    c = kind.conn
    usual(c)
    first = [("99213", 150, 0, [("CO", first_carc, 150)], svc) + (({"allowed": 90},) if first_carc == "97" else ())]
    if form == "line" or beside:
        usual(c, code="11102", paid=100, charge=180, start=620)
    if form == "line":
        first.append(("11102", 180, 100, [("CO", "45", 80)], svc))
    send(c, "K1", RA + "C001", days[0], "1", codes=tuple(x[0] for x in first), svc=svc)
    remit(c, days[1], RA + "C001", first, status="1" if form == "line" else "4", **TC)
    if runs[0]:
        Detector(kind.store, "d1", today=runs[0]).run()
        kind.reopen()
    c = kind.conn
    if work:
        fid = c.execute("""SELECT finding_id FROM findings WHERE patient_control_number = ? AND COALESCE(procedure_code, '99213') = '99213'""",
                        (RA + "C001",)).fetchone()[0]
        if work == "note":
            actions.apply_status(c, fid, "open", notes="Sent again", actor="biller", at=work_at)
        elif work == "notes_before_and_after":
            actions.apply_status(c, fid, "open", notes="Sent again", actor="biller", at="2026-05-01T15:00:00+00:00")
            actions.apply_status(c, fid, "open", notes="Denied again", actor="biller", at="2026-10-17T15:00:00+00:00")
        else:
            actions.apply_status(c, fid, "appealed", actor="biller", at="2026-05-01T15:00:00+00:00")
            actions.apply_status(c, fid, "open", actor="biller", at="2026-05-02T15:00:00+00:00")
        c.commit()
    again_lines = [("99213", 150, 0, [("CO", "16", 150)], svc)] + ([("11102", 180, 0, [("CO", "16", 180)], svc)] if beside else [])
    send(c, "K2", RA + "C002", days[2], "1", codes=tuple(x[0] for x in again_lines), payer=again["payer"], svc=svc)
    if bare:
        _bare_denial(c, days[3], RA + "C002", svc, again, bare_carc)
    else:
        remit(c, days[3], RA + "C002", again_lines, status=status, **again)
    _ema(c, link=986, bill=RA, svc=svc, claim_id=RA + "C002", first_charge_posted=days[0], last_posted=days[4], as_of=days[5],
         person=986001, **(dict(charges=15000, ins_charges=15000, units=1, balance=15000) if kept else {}))
    if biopsy_in_ema:
        ema_line(c, 986, svc=svc, cpt="11102", bill=RA, claim_id=RA + "C002", charges=18000, ins_charges=18000, units=1,
                 ins_paid=10000, contractual=8000, balance=0, first_charge_posted=days[0], last_posted="2026-03-25",
                 as_of=days[5], person=986001, status="Paid", status_class="paid")
    c.execute("INSERT INTO ema_link_map (link, bill, claim_id, method, conflict, facility) VALUES (986, ?, ?, 'test', 0, 0)",
              (RA, RA + "C002"))
    c.commit()
    Detector(kind.store, "d2", today=runs[1]).run()
    kind.reopen()
    got = [tuple(x) for x in kind.conn.execute("""SELECT substr(patient_control_number, 10), work_state, state_rule FROM findings
                                                   WHERE patient_control_number LIKE ? AND COALESCE(procedure_code, '99213') = '99213'
                                                     AND COALESCE(stale, 0) = 0 ORDER BY 1""", (RA + "%",))]
    staff = settled.staff_figure(kind.conn, runs[1])
    return got, audit(kind.conn, runs[1])["rows"]["denials"], (staff["items"], staff["cents"])


@pytest.mark.parametrize("form, runs, work, work_at", [
    ("whole_claim", ("2026-04-01", TODAY), None, None),
    ("line", ("2026-04-01", TODAY), None, None),
    ("line", (None, TODAY), None, None),
    ("line", ("2026-04-01", TODAY), "note", "2026-05-01T15:00:00+00:00"),         # a line's item carries it whatever was done
    ("whole_claim", ("2026-04-01", TODAY), "note", "2026-10-15T19:00:00+00:00"),  # a note the day of the denial
    ("whole_claim", ("2026-04-01", TODAY), "notes_before_and_after", None),        # their newest change is after it
], ids=["whole_claim_two_analyses", "line_two_analyses", "line_one_analysis", "line_a_person_worked",
        "whole_claim_noted_the_day_of_the_denial", "whole_claim_noted_before_and_after_the_denial"])
def test_a_charge_removed_after_the_resend_the_first_submissions_item_carries_is_removed_never_moved(kind, form, runs, work,
                                                                                                    work_at):
    """DN9's second review: the first submission's item carries the payer's denial of the claim sent again (DN3: a whole
    claim denied again after a resend, read by two analyses; a line's denial whose visit was sent again alone and denied
    as a whole claim, read by one analysis or two, whatever a person did on the line's item; a whole claim's item a person
    last changed the day of that denial, 3 PM Eastern, or after it). The resend's claim file (C002, Oct 1) is the submission that Oct
    15 denial answered, never a new bill: the charge a person then took off in EMA is done as charge_removed, on the
    owner's report of staff write-offs once, and the audit holds the line by that decision. Before, the item was done as
    charge_moved ('its money is followed on that bill') while nothing followed that bill, and the person's write-off was
    on no report."""
    got, r, staff = _carried_then_removed(kind, form, runs, work=work, work_at=work_at or "")
    assert got == [("C001", "done", "charge_removed")], got
    assert (r["gap_n"], r["held_n"], r["held_cents"], r.get("withdrawn_n", 0)) == (0, 1, 9000, 0)
    assert staff == (1, 9000)


def test_a_whole_claim_denied_again_with_no_service_lines_is_carried_and_its_charge_removed_is_on_the_report(kind):
    """The payer denied the claim sent again as a whole with no service lines (a claim-level CO-16 only): detection folds
    that denial into the whole claim's item, which carries it, so the resend's claim file is no new bill and the charge a
    person took off is done as charge_removed, on the owner's report once."""
    got, _r, staff = _carried_then_removed(kind, bare=True)
    assert got == [("C001", "done", "charge_removed")], got
    assert staff == (1, 9000)


def test_a_charge_removed_after_a_resend_the_first_item_carries_across_a_years_end(kind):
    """The same across a year's end: the whole claim denied on Dec 18, 2026 and listed on Dec 21, sent again on Dec 28 and
    denied again on Jan 4, 2027, the charge taken off in EMA on Jan 8: done as charge_removed on Feb 1, 2027."""
    got, r, staff = _carried_then_removed(kind, runs=("2026-12-21", "2027-02-01"), svc="2026-12-09",
                                          days=("2026-12-10", "2026-12-18", "2026-12-28", "2027-01-04", "2027-01-08", "2027-01-20"))
    assert got == [("C001", "done", "charge_removed")], got
    assert (r["gap_n"], r["held_n"], r["held_cents"], r.get("withdrawn_n", 0)) == (0, 1, 9000, 0)
    assert staff == (1, 9000)


def test_a_resend_that_adds_a_service_leaves_the_visit_on_the_first_item_and_its_charge_removed_on_the_report(kind):
    """The claim sent again bills a biopsy beside the visit and the payer denies both: the biopsy is listed on the resend's
    own item (C002), the visit stays on the first claim id's item, which carries that denial of it. The charge a person
    took off is done as charge_removed there, on the owner's report once (before, charge_moved, on no report)."""
    got, r, staff = _carried_then_removed(kind, beside=True)
    assert got == [("C001", "done", "charge_removed"), ("C002", "work_now", "open")], got
    assert r["gap_n"] == 0
    assert staff == (1, 9000)


@pytest.mark.parametrize("work, work_at", [("note", "2026-05-01T15:00:00+00:00"), ("sent_then_to_do", ""),
                                           ("note", "2026-10-15T01:30:00+00:00")],
                         ids=["note", "sent_then_to_do", "note_the_evening_before_the_denial"])
def test_a_resend_denied_after_a_person_worked_the_first_item_is_its_own_item_and_the_first_is_moved(kind, work, work_at):
    """A person worked the whole claim's item before the payer denied the claim sent again (Oct 15): a note on it (May 1, or
    9:30 PM Eastern on Oct 14, which is Oct 15 in UTC); or they marked it Sent and set it back to To do. Detection lists
    that denial on an item of its own (C002's: a submission denied after the last change someone made on a worked
    carrier), so the first item carries no later answer. Its money is followed on C002's item: the first is done as
    charge_moved, naming the resend's claim file, and C002's as charge_removed. The person's write-off is on the owner's
    report once, never twice."""
    got, r, staff = _carried_then_removed(kind, work=work, work_at=work_at)
    assert got == [("C001", "done", "charge_moved"), ("C002", "done", "charge_removed")], got
    assert (r["gap_n"], r["held_n"], r["held_cents"]) == (0, 1, 9000)
    assert staff == (1, 9000)


@pytest.mark.parametrize("form", ["whole_claim", "line"])
def test_a_resend_whose_line_the_payer_denied_is_its_own_item_and_the_first_is_moved(kind, form):
    """The payer processed the claim sent again and denied the visit's line (claim status 1): that line is an item of its
    own (C002's), whatever a person did on the first item, which they kept with a note. The first carries no later answer:
    done as charge_moved, its money followed on C002's item, done as charge_removed. On the owner's report once."""
    got, r, staff = _carried_then_removed(kind, form, work="note", status="1")
    assert got == [("C001", "done", "charge_moved"), ("C002", "done", "charge_removed")], got
    assert (r["gap_n"], r["held_n"], r["held_cents"]) == (0, 1, 9000)
    assert staff == (1, 9000)


def test_a_resend_denied_with_no_service_lines_is_its_own_item_beside_a_lines_denial(kind):
    """The visit's line was denied beside a paid biopsy, and the payer denied the claim sent again as a whole with no
    service lines: detection lists that denial on an item of its own (C002's), never on the line's item. The line's item
    carries no later answer: done as charge_moved, its money followed on C002's item. C002's item names no service, so it
    reads EMA's lines of its own claim id: the charge a person took off there is done as charge_removed, on the owner's
    report of staff write-offs once, with no dollars (detection gives a claim denied with no service lines no amount).
    Before, C002's item never read the removal: it stayed in Work now asking for money a person had taken off, and the
    write-off was on no report."""
    got, r, staff = _carried_then_removed(kind, "line", bare=True)
    assert got == [("C001", "done", "charge_moved"), ("C002", "done", "charge_removed")], got
    assert r["gap_n"] == 0
    assert staff == (1, 0)


def test_another_payers_denial_of_the_resend_with_no_service_lines_reads_the_charge_removed_on_its_own_claim(kind):
    """The whole claim sent again went to OTHERPLAN HEALTH, which denied it with no service lines: its own item (C002's)
    reads EMA's lines of its claim id, so the charge a person took off is done as charge_removed there, and the first item
    is done as charge_moved, its money followed on C002's. On the owner's report once."""
    got, r, staff = _carried_then_removed(kind, bare=True, again=OP)
    assert got == [("C001", "done", "charge_moved"), ("C002", "done", "charge_removed")], got
    assert r["gap_n"] == 0
    assert staff == (1, 0)


@pytest.mark.parametrize("first_carc", ["16", "97"], ids=["denied_outright", "bundled"])
def test_a_resend_denied_as_a_duplicate_with_no_service_lines_is_carried_by_the_lines_item(kind, first_carc):
    """Gate review GD1-N3: the visit's line was denied beside a paid biopsy (outright, or bundled: allowed $90, paid
    nothing), the visit was sent again alone (C002) and the payer denied that claim as a whole with no service lines, as a
    duplicate (claim-level CO-18). Detection makes no item of it: a duplicate's denial while a primary payment of the bill
    (the biopsy's) stands. The line's item carried no claim without lines, so the resend's claim file (Oct 1) read as a new
    bill: the item was done as charge_moved, nothing followed that bill, and the charge a person took off was on no report,
    while the audit showed no gap. The line's item now carries that answer: the claim file is the submission it answered,
    so the item is done as charge_removed, on the owner's report of staff write-offs once."""
    got, r, staff = _carried_then_removed(kind, "line", bare=True, bare_carc="18", first_carc=first_carc)
    assert got == [("C001", "done", "charge_removed")], got
    assert r["gap_n"] == 0
    assert staff == (1, 9000), (got, staff)


def _bill_paid_on_another_date(kind, biopsy_paid: bool = True) -> tuple:
    """TESTCARE HEALTH denied the visit's line (99213, Mar 2, CO-16) on the bill's first submission (C001, its claim files
    sent Mar 12) and paid the biopsy of the same bill done a week later (11102, Mar 9, $100; denied CO-16 when not
    `biopsy_paid`) on Mar 20, and a first analysis lists the visit on Apr 1. The visit was sent again alone (C002, its claim
    file sent Oct 1), and the payer denied that claim as a whole with no service lines, as a duplicate (claim-level CO-18),
    on Oct 15. A person took the visit's charge off in EMA (newest posting Oct 20). Returns, after a second analysis on Nov
    22, the bill's items as (claim id's last part, signal, work state, state rule), the audit's denials row and the owner's
    report of staff write-offs as (items, cents)."""
    from remitwatch import settled
    c = kind.conn
    usual(c)
    usual(c, code="11102", paid=100, charge=180, start=620)
    send(c, "K1", RA + "C001", "2026-03-12", "1", codes=("99213",), svc="2026-03-02")
    send(c, "K1B", RA + "C001", "2026-03-12", "1", codes=("11102",), svc="2026-03-09")
    remit(c, "2026-03-20", RA + "C001", [("99213", 150, 0, [("CO", "16", 150)], "2026-03-02"),
                                         ("11102", 180, 100 if biopsy_paid else 0,
                                          [("CO", "45", 80)] if biopsy_paid else [("CO", "16", 180)], "2026-03-09")], status="1", **TC)
    Detector(kind.store, "d1", today="2026-04-01").run()
    kind.reopen()
    c = kind.conn
    send(c, "K2", RA + "C002", "2026-10-01", "1", svc="2026-03-02")
    _bare_denial(c, "2026-10-15", RA + "C002", "2026-03-02", TC, "18")
    _ema(c, link=986, bill=RA, svc="2026-03-02", claim_id=RA + "C002", first_charge_posted="2026-03-12", last_posted="2026-10-20",
         as_of="2026-11-20", person=986001)
    c.execute("INSERT INTO ema_link_map (link, bill, claim_id, method, conflict, facility) VALUES (986, ?, ?, 'test', 0, 0)",
              (RA, RA + "C002"))
    c.commit()
    Detector(kind.store, "d2", today=TODAY).run()
    kind.reopen()
    got = [tuple(x) for x in kind.conn.execute("""SELECT substr(patient_control_number, 10), signal, work_state, state_rule FROM findings
                                                   WHERE patient_control_number LIKE ? AND COALESCE(stale, 0) = 0 ORDER BY 1, 2""",
                                               (RA + "%",))]
    staff = settled.staff_figure(kind.conn, TODAY)
    return got, audit(kind.conn, TODAY)["rows"]["denials"], (staff["items"], staff["cents"])


def test_a_resend_denied_as_a_duplicate_with_no_service_lines_is_carried_when_the_bill_is_paid_on_another_date(kind):
    """The same duplicate's denial with no service lines, where the payment that stands on the bill is the biopsy's on
    another date (Mar 9, the visit Mar 2). Detection reads the bill as a whole (a primary payment of any of its dates), so
    it makes no item of that answer. The line's item read only its own date's answers: it found no payment, carried
    nothing, read the resend's claim file as a new bill and was done as charge_moved, while nothing followed that bill and
    the charge a person took off was on no report (the audit showed no gap). The item now reads every answer of the bill:
    done as charge_removed, on the owner's report of staff write-offs once."""
    got, r, staff = _bill_paid_on_another_date(kind)
    assert got == [("C001", "DENIED_MISSING_INFO", "done", "charge_removed")], (got, staff)
    assert (r["gap_n"], r["gap_cents"]) == (0, 0), r
    assert staff == (1, 9000), (got, staff)


def test_a_resend_denied_as_a_duplicate_with_no_service_lines_is_its_own_item_when_nothing_on_the_bill_is_paid(kind):
    """Guard: nothing on the bill was paid, on any date (the biopsy denied too). Detection lists the duplicate's denial
    without service lines on an item of its own, which reads the charge removed. The line's item carries nothing: its
    money is followed on that item, and the removal is on the owner's report once."""
    got, r, staff = _bill_paid_on_another_date(kind, biopsy_paid=False)
    assert ("C001", "DENIED_MISSING_INFO", "done", "charge_moved") in got, (got, staff)
    assert ("C002", "CLAIM_DENIED_UNPAID", "done", "charge_removed") in got, (got, staff)
    assert staff[0] == 1, (got, staff)


def test_a_resend_denied_with_no_service_lines_reads_only_the_services_it_sent_on_emas_claim(kind):
    """Gate review GD1-N2: the same, with EMA's claim also holding the biopsy, charged and paid on the first submission. A
    resend keeps EMA's claim and its link, so the link holds every service of the bill. C002's item read every line of
    it: the biopsy's charge stood, so the visit's removal was never read, C002 stayed in Work now asking for money a person
    had taken off, and the write-off was on no report. It now reads the lines of the services its own claim file (837)
    sent, the visit alone: done as charge_removed, on the owner's report once."""
    got, r, staff = _carried_then_removed(kind, "line", bare=True, biopsy_in_ema=True)
    assert got == [("C001", "done", "charge_moved"), ("C002", "done", "charge_removed")], got
    assert r["gap_n"] == 0
    assert staff == (1, 0)


def test_a_resend_denied_with_no_service_lines_stays_in_work_now_while_a_service_it_sent_holds_its_charge(kind):
    """Guard: the resend's claim file sent the biopsy beside the visit, and EMA's line of the biopsy still holds its charge.
    The visit's charge was taken off, but the denial still answers a service whose charge stands: C002's item stays in
    Work now, and nothing is on the report."""
    got, r, staff = _carried_then_removed(kind, "line", bare=True, beside=True, biopsy_in_ema=True)
    assert got[-1] == ("C002", "work_now", "open"), got
    assert staff == (0, 0)


@pytest.mark.parametrize("form", ["line", "whole_claim_another_payer"])
def test_a_resend_denied_with_no_service_lines_stays_in_work_now_while_its_charge_stands(kind, form):
    """Guard: the same, but EMA's line of the claim sent again still carries the charge ($150 open). Nothing was taken off:
    C002's item stays in Work now, as before (another payer's bare denial of a whole claim's resend too)."""
    if form == "line":
        got, r, staff = _carried_then_removed(kind, "line", bare=True, kept=True)
    else:
        got, r, staff = _carried_then_removed(kind, bare=True, kept=True, again=OP)
    assert got[-1] == ("C002", "work_now", "open"), got
    assert staff == (0, 0)


def test_another_payers_denial_of_the_resend_is_its_own_item_and_the_first_is_moved(kind):
    """The visit was sent again to OTHERPLAN HEALTH, which denied the whole claim: that answer is no answer of TESTCARE's,
    the first item's payer. It is OTHERPLAN's own item, done as charge_removed; the first is done as charge_moved. On the
    owner's report once."""
    got, r, staff = _carried_then_removed(kind, again=OP)
    assert got == [("C001", "done", "charge_moved"), ("C002", "done", "charge_removed")], got
    assert r["gap_n"] == 0
    assert staff[0] == 1


TC2 = dict(payer="TESTCARE HEALTH", payer_id="TC002")


def _whole_claim_resent_bare(kind, again: dict, bare_carc: str, first_carc: str, biopsy: dict | None,
                             biopsy_paid_on: str | None) -> tuple:
    """TESTCARE HEALTH (TC001) denied the visit's claim as a whole (C001, its claim file sent Mar 5; the visit's line
    CO-`first_carc`) on Mar 20, and a first analysis lists it on Apr 1. A biopsy of the same bill and day went on C003 to
    `biopsy` (none when None), paid $100 as primary on `biopsy_paid_on`. The visit was sent again on C002 (its claim file
    sent Oct 1) to `again`, which denied that claim as a whole with no service lines (a claim-level CO-`bare_carc` only)
    on Oct 15. A person took the visit's charge off in EMA (newest posting Oct 20), and a second analysis on Nov 22 reads
    it all. Returns the bill's items as (claim id's last part, signal, work state, state rule), the audit's denials row
    and the owner's report of staff write-offs as (items, cents)."""
    from remitwatch import settled
    c = kind.conn
    usual(c)
    if again["payer_id"] != TC["payer_id"]:
        usual(c, payer=again["payer"], payer_id=again["payer_id"], start=660)
    if biopsy:
        usual(c, code="11102", paid=100, charge=180, start=680, payer=biopsy["payer"], payer_id=biopsy["payer_id"])
    send(c, "K1", RA + "C001", "2026-03-05", "1", svc=TB_SVC)
    remit(c, "2026-03-20", RA + "C001", [("99213", 150, 0, [("CO", first_carc, 150)], TB_SVC)], status="4", **TC)

    def biopsy_paid() -> None:
        remit(kind.conn, biopsy_paid_on, RA + "C003", [("11102", 180, 100, [("CO", "45", 80)], TB_SVC)], status="1", **biopsy)

    if biopsy:
        send(c, "K3", RA + "C003", "2026-03-10", "1", codes=("11102",), payer=biopsy["payer"], svc=TB_SVC)
        if biopsy_paid_on < "2026-04-01":
            biopsy_paid()
    Detector(kind.store, "d1", today="2026-04-01").run()
    kind.reopen()
    c = kind.conn
    send(c, "K2", RA + "C002", "2026-10-01", "1", payer=again["payer"], svc=TB_SVC)
    _bare_denial(c, "2026-10-15", RA + "C002", TB_SVC, again, bare_carc)
    if biopsy and biopsy_paid_on >= "2026-04-01":
        biopsy_paid()
    _ema(c, link=986, bill=RA, svc=TB_SVC, claim_id=RA + "C002", first_charge_posted="2026-03-05", last_posted="2026-10-20",
         as_of="2026-11-20", person=986001)
    c.execute("INSERT INTO ema_link_map (link, bill, claim_id, method, conflict, facility) VALUES (986, ?, ?, 'test', 0, 0)",
              (RA, RA + "C002"))
    c.commit()
    Detector(kind.store, "d2", today=TODAY).run()
    kind.reopen()
    got = [tuple(x) for x in kind.conn.execute("""SELECT substr(patient_control_number, 10), signal, work_state, state_rule FROM findings
                                                   WHERE patient_control_number LIKE ? AND COALESCE(stale, 0) = 0 ORDER BY 1, 2""",
                                               (RA + "%",))]
    staff = settled.staff_figure(kind.conn, TODAY)
    return got, audit(kind.conn, TODAY)["rows"]["denials"], (staff["items"], staff["cents"])


@pytest.mark.parametrize("again, bare_carc, first_carc, biopsy, biopsy_paid_on", [
    (OP, "31", "27", OP, "2026-10-20"),
    (OP, "18", "27", OP, "2026-03-25"),
    (TC2, "18", "16", TC, "2026-03-20"),
], ids=["another_payer_paid_the_bill_since", "another_payer_duplicate_while_the_bill_stands_paid",
        "another_payer_id_duplicate_while_the_bill_stands_paid"])
def test_a_whole_claims_item_carries_another_payers_denial_of_the_resend_with_no_service_lines_that_detection_settles(
        kind, again, bare_carc, first_carc, biopsy, biopsy_paid_on):
    """Gate review 2, W: the whole claim's item read a denial with no service lines of the claim sent again only from its
    own payer (TC001). When another payer (OTHERPLAN), or another payer id of the same company (TC002), gave it and a
    payment settles it (a payment of the bill made after it, or a duplicate's denial while a payment of the bill stands),
    detection makes no item of it, so nothing followed the resend: its claim file read as a new bill, the item was done as
    charge_moved ('its money is followed on that bill'), and the charge a person took off was on no report while the
    audit showed no gap. The whole claim's item now carries that answer, as a line's item does: done as charge_removed,
    on the owner's report of staff write-offs once."""
    got, r, staff = _whole_claim_resent_bare(kind, again, bare_carc, first_carc, biopsy, biopsy_paid_on)
    assert got == [("C001", "CLAIM_DENIED_UNPAID", "done", "charge_removed")], (got, staff)
    assert (r["gap_n"], r["gap_cents"]) == (0, 0), r
    assert staff == (1, 9000), (got, staff)


@pytest.mark.parametrize("again", [OP, TC2], ids=["another_payer", "another_payer_id"])
def test_another_payers_denial_of_the_resend_with_no_service_lines_and_no_payment_stays_its_own_item(kind, again):
    """Guard for W: the same denial with no service lines (CO-31) with no payment of the bill anywhere. Detection lists it on
    an item of its own (C002's), which reads the charge removed; the whole claim's item carries nothing and is done as
    charge_moved, its money followed on C002's. On the owner's report once."""
    got, r, staff = _whole_claim_resent_bare(kind, again, "31", "27", None, None)
    assert got == [("C001", "CLAIM_DENIED_UNPAID", "done", "charge_moved"), ("C002", "CLAIM_DENIED_UNPAID", "done", "charge_removed")], got
    assert r["gap_n"] == 0
    assert staff[0] == 1, (got, staff)


# ====== DN9's third review: the answer an item carries is the one detection folds into it (detect.run_claim_rules): a line's
# item, a whole-claim denial of its service by any payer where the payer denied its own line outright as primary (denied
# again as a line); a whole claim's item, the same payer's denials as detection groups them, by the payer id, else its name
def _coordination(kind, first_carc: str, again_carc: str, runs: tuple) -> tuple:
    """TESTCARE HEALTH processed the visit's claim (C001, its claim file sent Mar 5) and denied its only line on Mar 20
    (`first_carc`: 22, another payer pays first; 27, the coverage had ended), which a first analysis lists (none when
    runs[0] is None). The visit was billed to OTHERPLAN HEALTH (C002, its claim file sent Oct 1), which denied the whole
    claim on Oct 15 (`again_carc`); then a person took the charge off in EMA (newest posting Oct 20), and a second analysis
    (runs[1]) reads it all; the serverless host's image is saved and loaded again after each analysis. Returns the bill's
    items as (claim id's last part, work state, state rule), the audit's denials row and the owner's report of staff
    write-offs as (items, cents), on runs[1]."""
    from remitwatch import settled
    c = kind.conn
    usual(c)
    send(c, "K1", RA + "C001", "2026-03-05", "1", svc=TB_SVC)
    remit(c, "2026-03-20", RA + "C001", [("99213", 150, 0, [("CO", first_carc, 150)], TB_SVC)], status="1", **TC)
    if runs[0]:
        Detector(kind.store, "d1", today=runs[0]).run()
        kind.reopen()
    c = kind.conn
    send(c, "K2", RA + "C002", "2026-10-01", "1", payer=OP["payer"], svc=TB_SVC)
    remit(c, "2026-10-15", RA + "C002", [("99213", 150, 0, [("CO", again_carc, 150)], TB_SVC)], status="4", **OP)
    _ema(c, link=986, bill=RA, svc=TB_SVC, claim_id=RA + "C002", first_charge_posted="2026-03-05", last_posted="2026-10-20",
         as_of="2026-11-20", person=986001)
    c.execute("INSERT INTO ema_link_map (link, bill, claim_id, method, conflict, facility) VALUES (986, ?, ?, 'test', 0, 0)",
              (RA, RA + "C002"))
    c.commit()
    Detector(kind.store, "d2", today=runs[1]).run()
    kind.reopen()
    got = [tuple(x) for x in kind.conn.execute("""SELECT substr(patient_control_number, 10), work_state, state_rule FROM findings
                                                   WHERE patient_control_number LIKE ? AND COALESCE(stale, 0) = 0 ORDER BY 1""",
                                               (RA + "%",))]
    staff = settled.staff_figure(kind.conn, runs[1])
    return got, audit(kind.conn, runs[1])["rows"]["denials"], (staff["items"], staff["cents"])


@pytest.mark.parametrize("first_carc, again_carc, runs", [("22", "31", ("2026-04-01", TODAY)), ("27", "16", (None, TODAY))],
                         ids=["another_payer_first_two_analyses", "coverage_ended_one_analysis"])
def test_a_lines_denial_billed_to_another_payer_and_denied_there_as_a_whole_claim_is_removed_never_moved(kind, first_carc,
                                                                                                       again_carc, runs):
    """The usual coordination of benefits: the payer denied the visit's line because another payer pays first (CO-22), or
    because the coverage had ended (CO-27); the visit was billed to the other payer, which denied the whole claim. Detection
    reads that denial as the line denied again (one service, one listing: the first line's item, whoever sent it), so the
    resend's claim file (Oct 1) is the submission that denial answered, never a new bill: the charge a person then took off
    in EMA is done as charge_removed, on the owner's report of staff write-offs once, and the audit holds the line by that
    decision. Before, the item was done as charge_moved ('its money is followed on that bill') while no item followed that
    bill, and the person's write-off was on no report."""
    got, r, staff = _coordination(kind, first_carc, again_carc, runs)
    assert got == [("C001", "done", "charge_removed")], got
    assert (r["gap_n"], r["held_n"], r.get("withdrawn_n", 0)) == (0, 1, 0)
    assert staff == (1, 9000)


def test_the_visit_sent_again_alone_to_another_payer_beside_a_paid_biopsy_is_removed_never_moved(kind):
    """The payer paid the biopsy and denied the visit beside it; the visit was sent again alone to OTHERPLAN HEALTH, which
    denied the whole claim. Detection folds that denial into the visit's line item (denied again as a line, from any
    payer): the charge a person then took off is done as charge_removed there, on the owner's report once."""
    got, r, staff = _carried_then_removed(kind, "line", again=OP)
    assert got == [("C001", "done", "charge_removed")], got
    assert (r["gap_n"], r["held_n"]) == (0, 1)
    assert staff == (1, 9000)


def test_the_resend_answered_under_the_same_payer_id_as_another_of_its_products_is_carried(kind):
    """The payer answered the claim sent again under the same payer id as its Medicare Advantage product (filing indicator
    16, another payer group by name). Detection groups a bill's whole-claim denials by the payer id, so the first claim
    id's item carries that denial: the charge a person took off is done as charge_removed, on the owner's report once
    (before, charge_moved, and on no report)."""
    got, r, staff = _carried_then_removed(kind, again=dict(payer="TESTCARE HEALTH", payer_id="TC001", cfi="16"))
    assert got == [("C001", "done", "charge_removed")], got
    assert (r["gap_n"], r["held_n"]) == (0, 1)
    assert staff == (1, 9000)


def test_the_resend_answered_under_another_payer_id_of_the_group_is_its_own_item_and_on_the_report_once(kind):
    """The claim sent again was denied under another payer id of the same payer group (TC002): detection lists that denial
    on the resend's own item, so the first carries nothing later. The first is done as charge_moved (its money followed on
    the resend's item), the resend's as charge_removed: the person's write-off is on the owner's report once (before, both
    were charge_removed, and the report showed $180 for a $90 write-off)."""
    got, r, staff = _carried_then_removed(kind, again=dict(payer="TESTCARE HEALTH", payer_id="TC002"))
    assert got == [("C001", "done", "charge_moved"), ("C002", "done", "charge_removed")], got
    assert (r["gap_n"], r["held_n"], r["held_cents"]) == (0, 1, 9000)
    assert staff == (1, 9000)


def _line_then_resent(kind, case: str, again: dict) -> tuple:
    """TESTCARE HEALTH answered the visit (C001, its claim file sent Mar 5) on Mar 20 and a first analysis lists the visit's
    line item on Apr 1: `case` 'reversed', the visit's only line denied (CO-22) and that answer reversed on May 1 with
    nothing in its place; 'allowed', the visit bundled into the biopsy it paid (CO-97), with $90 allowed and nothing paid.
    The visit was sent again alone (C002, Oct 1) to `again`, whose usual $90 is on file, and `again` denied the whole claim
    on Oct 15; then a person took the charge off in EMA (newest posting Oct 20). Returns, after a second analysis on Nov 22,
    the bill's items as (claim id's last part, work state, state rule), the audit's denials row and the owner's report of
    staff write-offs as (items, cents)."""
    from remitwatch import settled
    c = kind.conn
    usual(c)
    if again["payer_id"] != TC["payer_id"]:
        usual(c, payer=again["payer"], payer_id=again["payer_id"], start=640)
    first = [("99213", 150, 0, [("CO", "22", 150)], TB_SVC)]
    if case == "allowed":
        usual(c, code="11102", paid=100, charge=180, start=620)
        first = [("99213", 150, 0, [("CO", "97", 150)], TB_SVC, {"allowed": 90}), ("11102", 180, 100, [("CO", "45", 80)], TB_SVC)]
    send(c, "K1", RA + "C001", "2026-03-05", "1", codes=tuple(x[0] for x in first), svc=TB_SVC)
    remit(c, "2026-03-20", RA + "C001", first, status="1", **TC)
    Detector(kind.store, "d1", today="2026-04-01").run()
    kind.reopen()
    c = kind.conn
    if case == "reversed":
        remit(c, "2026-05-01", RA + "C001", [("99213", -150, 0, [("CO", "22", -150)], TB_SVC)], status="22", **TC)
    send(c, "K2", RA + "C002", "2026-10-01", "1", payer=again["payer"], svc=TB_SVC)
    remit(c, "2026-10-15", RA + "C002", [("99213", 150, 0, [("CO", "16", 150)], TB_SVC)], status="4", **again)
    _ema(c, link=986, bill=RA, svc=TB_SVC, claim_id=RA + "C002", first_charge_posted="2026-03-05", last_posted="2026-10-20",
         as_of="2026-11-20", person=986001)
    c.execute("INSERT INTO ema_link_map (link, bill, claim_id, method, conflict, facility) VALUES (986, ?, ?, 'test', 0, 0)",
              (RA, RA + "C002"))
    c.commit()
    Detector(kind.store, "d2", today=TODAY).run()
    kind.reopen()
    got = [tuple(x) for x in kind.conn.execute("""SELECT substr(patient_control_number, 10), work_state, state_rule FROM findings
                                                   WHERE patient_control_number LIKE ? AND COALESCE(procedure_code, '99213') = '99213'
                                                     AND COALESCE(stale, 0) = 0 ORDER BY 1""", (RA + "%",))]
    staff = settled.staff_figure(kind.conn, TODAY)
    return got, audit(kind.conn, TODAY)["rows"]["denials"], (staff["items"], staff["cents"])


@pytest.mark.parametrize("case, again", [("reversed", TC), ("reversed", OP), ("allowed", TC)],
                         ids=["reversed_then_the_same_payer", "reversed_then_another_payer", "allowed_then_the_same_payer"])
def test_a_line_the_payer_reversed_or_allowed_carries_no_whole_claim_denial_since_and_is_on_the_report_once(kind, case, again):
    """Detection reads a whole-claim denial of a line's service as the line denied again only where the payer denied that
    line outright as primary (nothing paid or allowed, nothing on the patient) and has not reversed that answer since. A
    line the payer reversed since, or one it allowed $90 for and paid nothing (bundled), settles nothing there: the claim
    sent again and denied as a whole claim, by the same payer or another, is an item of its own. So the line's item carries
    no later answer: it is done as charge_moved (its money followed on the resend's item), the resend's as charge_removed,
    and the person's write-off is on the owner's report once (before, the same payer's denial was carried by both items and
    the report showed $180 for a $90 write-off)."""
    got, r, staff = _line_then_resent(kind, case, again)
    assert got == [("C001", "done", "charge_moved"), ("C002", "done", "charge_removed")], got
    assert r["gap_n"] == 0
    assert staff == (1, 9000)


def test_the_answer_an_item_carries_is_the_one_detection_folds_into_it():
    """settled._carried_answer, answer by answer (dates of Mar 20, the item's own answer, and Oct 15). A line's item whose own
    line the payer denied outright as primary (claim status 1 or 19, nothing paid or allowed, nothing on the patient, not
    reversed since) carries a whole-claim denial of its service since by any payer, and so does a line the payer paid as
    primary whose payment still stands (detection's paid_cover settles that denial); a line paid and reversed since or
    taken back in full, allowed, put on the patient, answered as secondary or reversed carries none. A whole claim's item carries the
    same payer's denials as detection groups them: by the payer id (its answer as another of the payer's products too),
    else the payer's name, never another payer id of the group nor another payer. An item none of whose own answers is on
    file carries its payer group's. A claim processed since, a reversal, an answer before the item's own and a
    claim-level denial beside a line's item never carry."""
    from remitwatch import settled

    def row(day: str, status: str = "4", payer: str = "TESTCARE HEALTH", pid: str | None = "TC001", line: str | None = "L2",
            ck: str = "K2", cfi: str = "CI", **kw) -> dict:
        return dict({"date": day, "status": status, "payer": payer, "payer_id": pid, "cfi": cfi, "line_key": line, "claim_key": ck,
                     "paid": 0, "allowed": None, "adj": [("CO", "16", 15000)]}, **kw)

    def carried(item: dict, rows: list) -> str:
        return settled._carried_answer({"item": dict(item, payment_date="2026-03-20", payer_group="Testcare Health"),
                                        "r835": {"rows": rows}})

    line = dict(line_key="L1", claim_key="K1")
    mine = row("2026-03-20", "1", line="L1", ck="K1")
    other = row("2026-10-15", payer="OTHERPLAN HEALTH", pid="OP001")
    assert carried(line, [mine, other]) == "2026-10-15"
    assert carried(line, [mine, row("2026-10-15")]) == "2026-10-15"
    assert carried(line, [dict(mine, status="19"), other]) == "2026-10-15"
    for no in (row("2026-10-15", line=None), row("2026-10-15", "1"), row("2026-10-15", "22"), row("2026-02-01")):
        assert carried(line, [mine, no]) == "2026-03-20", no
    for kw in (dict(allowed=9000), dict(adj=[("CO", "16", 13000), ("PR", "3", 2000)]), dict(status="2"),
               dict(status="2", paid=4000), dict(paid=4000, taken=4000), dict(paid=4000, taken=6000)):
        assert carried(line, [dict(mine, **kw), other, row("2026-10-15")]) == "2026-03-20", kw
    # a line paid as primary, its payment standing (in part taken back too): paid_cover settles the claim sent again and
    # denied as a whole, by any payer, so the line's item (a short payment's) carries that answer; nothing else
    for kw in (dict(paid=4000), dict(paid=4000, taken=1000), dict(paid=4000, allowed=9000), dict(status="19", paid=4000)):
        paid = dict(mine, **kw)
        for yes in (other, row("2026-10-15"), dict(other, adj=[("CO", "18", 15000)])):
            assert carried(line, [paid, yes]) == "2026-10-15", (kw, yes)
        for no in (row("2026-10-15", line=None), row("2026-10-15", "1"), row("2026-10-15", "22"), row("2026-02-01")):
            assert carried(line, [paid, no]) == "2026-03-20", (kw, no)
    # reversed since: a status-22 row of the same claim id, code and date by the same payer id (else name), after the line,
    # as detection's reversed_at reads it; one under another payer id of the group leaves the line denied there
    mine2 = dict(mine, pcn="P1", code="99213", svc="2026-03-02")
    rev = row("2026-05-01", "22", line="L9", ck="K9", pcn="P1", code="99213", svc="2026-03-02")
    assert carried(line, [mine2, rev, other, row("2026-10-15")]) == "2026-03-20"
    assert carried(line, [mine2, dict(rev, payer_id=None), other]) == "2026-10-15"
    assert carried(line, [dict(mine2, payer_id=None), dict(rev, payer_id=None), other]) == "2026-03-20"
    for still in (dict(rev, payer_id="TC002"), dict(rev, pcn="P2"), dict(rev, code="99214"), dict(rev, svc="2026-03-03"),
                  dict(rev, date="2026-03-19")):
        assert carried(line, [mine2, still, other]) == "2026-10-15", still
    # a payment reversed since stands no more: the line's item carries no later denial; one reversed under another payer id
    # of the group, or before the payment, still stands
    assert carried(line, [dict(mine2, paid=4000), rev, other, row("2026-10-15")]) == "2026-03-20"
    for still in (dict(rev, payer_id="TC002"), dict(rev, date="2026-03-19")):
        assert carried(line, [dict(mine2, paid=4000), still, other]) == "2026-10-15", still
    # (with no ledger of this build on the store) the states' own pairing reads it reversed too
    assert carried(line, [dict(mine2, paid=4000, reversed_by="L9"), other]) == "2026-03-20"
    # with detection's ledger on file (ledger_reversed: 'rev_taken'), a payment stands while anything is left of it once
    # its reversals and recoupments are taken off, as paid_cover reads it, whatever reversal rows are beside it: a payer
    # that reversed under another of its ids cancelled it, one of another amount cancelled nothing (GD1-N1, T-I5)
    for kw, stands in ((dict(rev_taken=0), True), (dict(rev_taken=1000), True), (dict(rev_taken=4000), False),
                       (dict(rev_taken=1000, taken=3000), False), (dict(rev_taken=0, reversed_by="L9"), True)):
        for beside in ([], [rev], [dict(rev, payer_id="TC002")]):
            assert carried(line, [dict(mine2, paid=4000, **kw), *beside, other]) == ("2026-10-15" if stands else "2026-03-20"), \
                (kw, beside)
    # a standing primary payment of the line's service on another line (a payment reversed and made again the same day, the
    # item left on the reversed line) carries as the line's own would (gate review L2); one of another code, reversed,
    # taken back or as secondary does not
    svc_item = dict(line, service_date="2026-03-02", procedure_code="99213")
    allowed = dict(mine2, allowed=9000)
    again_paid = dict(mine2, line_key="L7", claim_key="K7", paid=6000, date="2026-05-01", rev_taken=0)
    assert carried(svc_item, [allowed, again_paid, row("2026-10-15")]) == "2026-10-15"
    for no in (dict(again_paid, code="99214"), dict(again_paid, svc="2026-03-03"), dict(again_paid, rev_taken=6000),
               dict(again_paid, taken=6000), dict(again_paid, status="2")):
        assert carried(svc_item, [allowed, no, row("2026-10-15")]) == "2026-03-20", no
    # a line allowed (or put on the patient) and not paid carries the same payer's duplicate denial of the resend only
    dup = row("2026-10-15", adj=[("CO", "18", 15000)])
    for kw in (dict(allowed=9000), dict(adj=[("CO", "16", 13000), ("PR", "3", 2000)])):
        assert carried(line, [dict(mine, **kw), dup]) == "2026-10-15", kw
        assert carried(line, [dict(mine, **kw), dict(dup, cadj=[("CO", "B13", 1)], adj=[])]) == "2026-10-15", kw
        for no in (dict(dup, payer="OTHERPLAN HEALTH", payer_id="OP001"), dict(dup, payer_id="TC002"),
                   dict(dup, adj=[("CO", "18", 5000), ("CO", "16", 10000), ("CO", "16", 1)]), dict(dup, status="1")):
            assert carried(line, [dict(mine, **kw), no]) == "2026-03-20", (kw, no)
        assert carried(line, [dict(mine, **kw, status="2"), dup]) == "2026-03-20", kw
        assert carried(line, [dict(mine2, **kw), rev, dup]) == "2026-03-20", kw
        assert carried(line, [dict(mine2, **kw), dict(rev, payer_id="TC002"), dup]) == "2026-10-15", kw
    # that claim's top reason is read from every line of it, as detection reads it, where states._r835 gives the bill's
    # lines ('bill_rows'): a duplicate's reason on the item's date outnumbered by another reason on the claim's lines of
    # another date is no duplicate's denial, and that claim is an item of its own (gate review 2, LDUP)
    week_on = [dict(dup, line_key=n, svc="2026-03-09", code="17000", adj=[("CO", "16", 15000)]) for n in ("L5", "L6")]

    def on_bill(rows: list, bill: list) -> str:
        return settled._carried_answer({"item": dict(line, payment_date="2026-03-20", payer_group="Testcare Health"),
                                        "r835": {"rows": rows, "day_rows": [], "bill_rows": rows + bill}})

    allowed_line = dict(mine, allowed=9000)
    assert on_bill([allowed_line, dup], week_on) == "2026-03-20"
    assert on_bill([allowed_line, dup], []) == "2026-10-15"
    assert on_bill([allowed_line, dup], [dict(x, claim_key="K9") for x in week_on]) == "2026-10-15"
    assert carried(line, [allowed_line, dup]) == "2026-10-15"            # the item's own answers where the bill's are not given
    assert carried(line, [other, row("2026-10-15")]) == "2026-10-15"
    assert carried(line, [other]) == "2026-03-20"
    whole = dict(line_key=None, claim_key="K1")
    first = row("2026-03-20", line="L1", ck="K1")
    for yes in (row("2026-10-15"), row("2026-10-15", cfi="16"), row("2026-10-15", line=None)):
        assert carried(whole, [first, yes]) == "2026-10-15", yes
    by_name = row("2026-03-20", pid=None, line="L1", ck="K1")
    assert carried(whole, [by_name, row("2026-10-15", pid=None)]) == "2026-10-15"
    for no in (row("2026-10-15", pid="TC002"), other, row("2026-10-15", "1"), row("2026-10-15", "22"), row("2026-10-15", pid=None)):
        assert carried(whole, [first, no]) == "2026-03-20", no
    assert carried(whole, [row("2026-10-15", pid="TC002")]) == "2026-10-15"
    assert carried(whole, [other]) == "2026-03-20"



def test_a_lines_item_carries_a_whole_claim_denial_without_lines_that_detection_settles_with_no_item():
    """settled._carried_answer and _bare_settled, answer by answer (GD1-N3). The visit's line (99213, Mar 2) was denied on
    Mar 20; the visit was sent again (C002, its claim file carrying it) and denied as a whole claim with no service lines on
    Oct 15. A line's item carries that answer only where detection makes no item of it (run_claim_rules): its top reason a
    duplicate's (CO-18, B13) while a primary payment of the bill stands (the biopsy's, on the first submission), another
    payer's payment standing on C002's claim id, or a primary payment of the bill standing dated after it. Not carried:
    another reason with no later payment (its own item), a duplicate's with no payment of the bill standing (or one
    reversed, taken back, or paid as secondary), a payment before it for the later-payment reading, a claim file of C002
    that did not carry the visit or none on file, an answer before the item's own. A whole claim's item carries it alike,
    whoever gave it (gate review 2, W)."""
    from remitwatch import settled

    def row(day: str, status: str, pcn: str, line: str | None, **kw) -> dict:
        return dict({"date": day, "status": status, "payer": "TESTCARE HEALTH", "payer_id": "TC001", "pcn": pcn, "line_key": line,
                     "claim_key": "K" + pcn, "svc": "2026-03-02", "code": "99213" if line else None, "paid": 0, "allowed": None,
                     "adj": [], "cadj": [], "rev_taken": 0}, **kw)

    visit = row("2026-03-20", "1", "C001", "L1", adj=[("CO", "16", 15000)])
    biopsy = row("2026-03-20", "1", "C001", "L2", code="11102", paid=10000)
    sends = [{"claim_id": "C002", "date": "2026-10-01", "services": {("2026-03-02", "99213")}}]

    def carried(rows: list, day_rows: list = (), s837: list = sends, item: dict | None = None) -> str:
        it = dict(item or {"line_key": "L1", "claim_key": "KC001"}, payment_date="2026-03-20", service_date="2026-03-02",
                  procedure_code="99213", payer_group="Testcare Health")
        return settled._carried_answer({"item": it, "r835": {"rows": [visit, *rows], "day_rows": list(day_rows)}, "s837": s837})

    def bare(carc: str = "18", day: str = "2026-10-15", **kw) -> dict:
        return row(day, "4", "C002", None, cadj=[("CO", carc, 15000)], **kw)

    assert carried([bare()], [biopsy]) == "2026-10-15"
    assert carried([bare("B13")], [biopsy]) == "2026-10-15"
    assert carried([bare("16")], [biopsy]) == "2026-03-20"                       # its own item
    for gone in (dict(rev_taken=10000), dict(taken=10000), dict(status="2"), dict(paid=0)):
        assert carried([bare()], [dict(biopsy, **gone)]) == "2026-03-20", gone
    # another payer's payment standing on C002's claim id, or a primary payment of the bill after it: settled, any reason
    other = row("2026-10-20", "2", "C002", "L3", payer="OTHERPLAN HEALTH", payer_id="OP001", paid=2000)
    assert carried([bare("16"), other]) == "2026-10-15"
    assert carried([bare("16"), dict(other, payer="TESTCARE HEALTH", payer_id="TC001")]) == "2026-03-20"
    later = dict(biopsy, date="2026-10-20", pcn="C003", line_key="L4")
    assert carried([bare("16")], [later]) == "2026-10-15"
    assert carried([bare("16")], [biopsy]) == "2026-03-20"
    # C002's claim file must have carried the visit
    for s837 in ([], [dict(sends[0], services={("2026-03-02", "11102")})], [dict(sends[0], claim_id="C003")]):
        assert carried([bare()], [biopsy], s837=s837) == "2026-03-20", s837
    assert carried([bare(day="2026-03-19")], [biopsy]) == "2026-03-20"
    assert carried([bare(), bare(day="2026-10-25")], [biopsy]) == "2026-10-25"
    # another payer's duplicate denial without lines that detection settles is carried by the line's item and by a whole
    # claim's item alike: nothing else follows the resend it denied (gate review 2, W). One detection lists on an item of
    # its own (another reason, no later payment) is carried by neither
    theirs = bare(payer="OTHERPLAN HEALTH", payer_id="OP001")
    whole = {"line_key": None, "claim_key": "KC001"}
    assert carried([theirs], [biopsy]) == "2026-10-15"
    assert carried([theirs], [biopsy], item=whole) == "2026-10-15"
    assert carried([dict(theirs, payer_id="TC002", payer="TESTCARE HEALTH")], [biopsy], item=whole) == "2026-10-15"
    assert carried([bare("16", payer="OTHERPLAN HEALTH", payer_id="OP001")], [biopsy], item=whole) == "2026-03-20"
    assert carried([theirs], [biopsy], s837=[], item=whole) == "2026-03-20"
    # every answer of the bill is read where states._r835 gives it ('bill_rows'), as detection reads the bill: a primary
    # payment of another date of the bill stands for a duplicate's denial; only the item's own dates are read without it
    week_on = dict(biopsy, svc="2026-03-09")

    def on_bill(rows: list, bill: list) -> str:
        it = {"line_key": "L1", "claim_key": "KC001", "payment_date": "2026-03-20", "service_date": "2026-03-02",
              "procedure_code": "99213", "payer_group": "Testcare Health"}
        return settled._carried_answer({"item": it, "r835": {"rows": [visit, *rows], "day_rows": [],
                                                             "bill_rows": [visit, *rows, *bill]}, "s837": sends})

    assert carried([bare()]) == "2026-03-20"
    assert on_bill([bare()], [week_on]) == "2026-10-15"
    assert on_bill([bare()], []) == "2026-03-20"
    assert on_bill([bare("16")], [week_on]) == "2026-03-20"                     # its own item
    # a payment of the bill sent without service lines stands until its payer reverses that claim id, with lines or without
    lineless = row("2026-03-20", "1", "C001", None, claim_paid=10000)
    assert on_bill([bare()], [lineless]) == "2026-10-15"
    for rev in (row("2026-05-01", "22", "C001", "L9", paid=-10000), row("2026-05-01", "22", "C001", None, claim_paid=-10000)):
        assert on_bill([bare()], [lineless, rev]) == "2026-03-20", rev
    assert on_bill([bare()], [lineless, row("2026-05-01", "22", "C001", "L9", paid=-10000, payer_id="TC002")]) == "2026-10-15"
    # another payer's payment on C002 counts only as detection's ledger keeps it: a processed claim (1, 19, 2 or 3)
    for st, settles in (("2", True), ("3", True), ("20", False), ("21", False)):
        assert carried([bare("16"), dict(other, status=st)]) == ("2026-10-15" if settles else "2026-03-20"), st


def _rv4_items(kind) -> list:
    return [tuple(x) for x in kind.conn.execute("""SELECT substr(patient_control_number, 10), signal, work_state, state_rule
                                                    FROM findings WHERE patient_control_number LIKE ? AND COALESCE(stale, 0) = 0
                                                    ORDER BY 1, 2""", (RA + "%",))]


def _rv4_removed(kind) -> tuple:
    """After C002's answer: a person took the charge off in EMA (newest posting Oct 20), and a second analysis on TODAY."""
    from remitwatch import settled
    c = kind.conn
    _ema(c, link=986, bill=RA, svc=TB_SVC, claim_id=RA + "C002", first_charge_posted="2026-03-05", last_posted="2026-10-20",
         as_of="2026-11-20", person=986001)
    c.execute("INSERT INTO ema_link_map (link, bill, claim_id, method, conflict, facility) VALUES (986, ?, ?, 'test', 0, 0)",
              (RA, RA + "C002"))
    c.commit()
    Detector(kind.store, "d2", today=TODAY).run()
    kind.reopen()
    staff = settled.staff_figure(kind.conn, TODAY)
    return _rv4_items(kind), audit(kind.conn, TODAY)["rows"]["denials"], (staff["items"], staff["cents"])


def _bundled_then_resent(kind, again: dict, again_carc: str, other_date: bool = False) -> tuple:
    """TESTCARE HEALTH (TC001) answered the visit (C001, sent Mar 5) on Mar 20: the visit bundled into the biopsy it paid
    (CO-97, $90 allowed, nothing paid), and a first analysis lists the visit's line item on Apr 1. The visit was sent again
    alone (C002, Oct 1) to `again`, which denied the whole claim on Oct 15 (CO-`again_carc`); then a person took the charge
    off in EMA. `other_date`: C002 also sent a destruction (17000) done a week later (Mar 9) on two lines, each denied
    CO-16 on that answer, and the person took the destruction's charge off too."""
    c = kind.conn
    usual(c)
    if again["payer_id"] != TC["payer_id"]:
        usual(c, payer=again["payer"], payer_id=again["payer_id"], start=640)
    usual(c, code="11102", paid=100, charge=180, start=620)
    if other_date:
        usual(c, code="17000", paid=70, charge=150, start=660)
    first = [("99213", 150, 0, [("CO", "97", 150)], TB_SVC, {"allowed": 90}), ("11102", 180, 100, [("CO", "45", 80)], TB_SVC)]
    send(c, "K1", RA + "C001", "2026-03-05", "1", codes=("99213", "11102"), svc=TB_SVC)
    remit(c, "2026-03-20", RA + "C001", first, status="1", **TC)
    Detector(kind.store, "d1", today="2026-04-01").run()
    kind.reopen()
    c = kind.conn
    send(c, "K2", RA + "C002", "2026-10-01", "1", payer=again["payer"], svc=TB_SVC)
    again_lines = [("99213", 150, 0, [("CO", again_carc, 150)], TB_SVC)]
    if other_date:
        send(c, "K2B", RA + "C002", "2026-10-01", "1", codes=("17000", "17000"), payer=again["payer"], svc="2026-03-09")
        again_lines += [("17000", 150, 0, [("CO", "16", 150)], "2026-03-09")] * 2
        _ema(c, link=986, bill=RA, svc="2026-03-09", cpt="17000", claim_id=RA + "C002", first_charge_posted="2026-03-12",
             last_posted="2026-10-20", as_of="2026-11-20", person=986001)
    remit(c, "2026-10-15", RA + "C002", again_lines, status="4", **again)
    return _rv4_removed(kind)


@pytest.mark.parametrize("again_carc", ["18", "B13"])
def test_the_same_payers_duplicate_denial_of_the_resend_of_a_bundled_line_is_carried_and_on_the_report_once(kind, again_carc):
    """Detection reads the same payer's duplicate denial (CO-18, B13) of the visit sent again as the service 'processed to
    the patient' on the line it allowed and did not pay (run_claim_rules' settled(), dup): no item of its own. The line's
    item carries it, so the resend's claim file is no new bill: the charge a person took off is done as charge_removed, on
    the owner's report of staff write-offs once (before, charge_moved, and the write-off was on no report)."""
    got, r, staff = _bundled_then_resent(kind, TC, again_carc)
    assert got == [("C001", "EM_BUNDLED_NO_MODIFIER", "done", "charge_removed")], got
    assert (r["gap_n"], r["held_n"], r["held_cents"]) == (0, 1, 9000)
    assert staff == (1, 9000), (got, staff)


def test_a_duplicate_reason_on_the_resend_that_is_not_its_top_reason_is_its_own_item_and_on_the_report_once(kind):
    """Gate review 2, LDUP: the visit sent again (C002) beside a destruction of another date on two lines, and the same
    payer denied C002 as a whole: the visit CO-18, each destruction line CO-16; a person took both charges off in EMA.
    Detection reads the claim's top reason from every line of it (CO-16, two against one): no duplicate's denial, so C002
    is an item of its own. The bundled line's item read only its own date's lines (CO-18), carried the answer as a
    duplicate's, and was done as charge_removed beside C002's: the visit's removal on the owner's report of staff
    write-offs twice. It now reads every line of that claim, as detection does: the line's item is done as charge_moved,
    its money followed on C002's item, and the removal is on the report once."""
    got, r, staff = _bundled_then_resent(kind, TC, "18", other_date=True)
    assert got == [("C001", "EM_BUNDLED_NO_MODIFIER", "done", "charge_moved"),
                   ("C002", "CLAIM_DENIED_UNPAID", "done", "charge_removed")], (got, staff)
    assert r["gap_n"] == 0, r
    assert staff[0] == 1, (got, staff)


def test_another_payers_duplicate_denial_of_the_resend_of_a_bundled_line_is_its_own_item_and_on_the_report_once(kind):
    """Guard: 'processed to the patient' reads the same payer only, so another payer's duplicate denial of the resend is an
    item of its own; the bundled line's item carries none of it, and the write-off is on the report once."""
    got, r, staff = _bundled_then_resent(kind, OP, "18")
    assert got == [("C001", "EM_BUNDLED_NO_MODIFIER", "done", "charge_moved"),
                   ("C002", "CLAIM_DENIED_UNPAID", "done", "charge_removed")], got
    assert staff == (1, 9000), (got, staff)


def _reversed_then_resent(kind, rev_payer: dict, again: dict) -> tuple:
    """TESTCARE HEALTH (TC001) denied the visit's only line (CO-22, C001) on Mar 20, listed Apr 1; a reversal of that answer
    came May 1 under `rev_payer`, nothing in its place; the visit was sent again (C002, Oct 1) to `again`, which denied the
    whole claim (CO-16) on Oct 15; then a person took the charge off in EMA."""
    c = kind.conn
    usual(c)
    if again["payer_id"] != TC["payer_id"]:
        usual(c, payer=again["payer"], payer_id=again["payer_id"], start=640)
    send(c, "K1", RA + "C001", "2026-03-05", "1", svc=TB_SVC)
    remit(c, "2026-03-20", RA + "C001", [("99213", 150, 0, [("CO", "22", 150)], TB_SVC)], status="1", **TC)
    Detector(kind.store, "d1", today="2026-04-01").run()
    kind.reopen()
    c = kind.conn
    remit(c, "2026-05-01", RA + "C001", [("99213", -150, 0, [("CO", "22", -150)], TB_SVC)], status="22", **rev_payer)
    send(c, "K2", RA + "C002", "2026-10-01", "1", payer=again["payer"], svc=TB_SVC)
    remit(c, "2026-10-15", RA + "C002", [("99213", 150, 0, [("CO", "16", 150)], TB_SVC)], status="4", **again)
    return _rv4_removed(kind)


@pytest.mark.parametrize("again", [TC, OP], ids=["resend_same_payer", "resend_other_payer"])
def test_a_reversal_under_another_payer_id_of_the_group_is_read_as_detection_reads_it(kind, again):
    """The payer reversed its denial of the line under another payer id of its group (TC002). Detection keys a reversal by
    claim id, code, date and payer id, else name (run_claim_rules' reversed_at): the line stays denied there, and the
    resend's whole-claim denial is folded into the line's item (no item of its own). The line's item carries it too:
    charge_removed, on the owner's report of staff write-offs once (before, charge_moved and on no report)."""
    got, r, staff = _reversed_then_resent(kind, dict(payer="TESTCARE HEALTH", payer_id="TC002"), again)
    assert got == [("C001", "DENIED_OTHER", "done", "charge_removed")], got
    assert staff == (1, 9000), (got, staff)


# ====== DN9, a paid line: detection's paid_cover settles a later whole-claim denial of a service whose payment still stands
def _short_paid_then_resent(kind, again: str) -> tuple:
    """TESTCARE HEALTH (TC001), whose usual $90 for 99213 is on 25 lines, paid the visit (C001, its claim file sent Mar 5)
    $60 on Mar 20, $30 short, and a first analysis lists the short payment on Apr 1. The visit was sent again (C002, Oct 1)
    and denied as a whole claim on Oct 15: `again` 'a_copy', by TC001 as a copy (CO-18); 'same_payer', by TC001 with
    CO-16; 'another_payer', by OTHERPLAN HEALTH with CO-16; 'reversed', by TC001 with CO-16 after it reversed its payment
    on May 1 with nothing in its place; 'two_units', by TC001 for two units with CO-16. Then a person took the charge off
    in EMA (newest posting Oct 20). Returns, after a second analysis on Nov 22, the bill's items as (claim id's last part,
    signal, work state, state rule) and the owner's report of staff write-offs as (items, cents)."""
    from remitwatch import settled
    c = kind.conn
    usual(c, n=25)
    send(c, "K1", RA + "C001", "2026-03-05", "1", svc=TB_SVC)
    remit(c, "2026-03-20", RA + "C001", [("99213", 150, 60, [("CO", "45", 90)], TB_SVC)], status="1", **TC)
    Detector(kind.store, "d1", today="2026-04-01").run()
    kind.reopen()
    c = kind.conn
    if again == "reversed":
        remit(c, "2026-05-01", RA + "C001", [("99213", -150, -60, [("CO", "45", -90)], TB_SVC)], status="22", **TC)
    send(c, "K2", RA + "C002", "2026-10-01", "1", svc=TB_SVC)
    line = ("99213", 150, 0, [("CO", "18" if again == "a_copy" else "16", 150)], TB_SVC, {"units": 2} if again == "two_units" else {})
    remit(c, "2026-10-15", RA + "C002", [line], status="4", **(OP if again == "another_payer" else TC))
    _ema(c, link=986, bill=RA, svc=TB_SVC, claim_id=RA + "C002", first_charge_posted="2026-03-05", last_posted="2026-10-20",
         as_of="2026-11-20", person=986001)
    c.execute("INSERT INTO ema_link_map (link, bill, claim_id, method, conflict, facility) VALUES (986, ?, ?, 'test', 0, 0)",
              (RA, RA + "C002"))
    c.commit()
    Detector(kind.store, "d2", today=TODAY).run()
    kind.reopen()
    got = [tuple(x) for x in kind.conn.execute("""SELECT substr(patient_control_number, 10), signal, work_state, state_rule FROM findings
                                                   WHERE patient_control_number LIKE ? AND COALESCE(stale, 0) = 0 ORDER BY 1""",
                                               (RA + "%",))]
    staff = settled.staff_figure(kind.conn, TODAY)
    return got, (staff["items"], staff["cents"])


@pytest.mark.parametrize("again", ["a_copy", "same_payer", "another_payer", "two_units"])
def test_a_short_paid_line_sent_again_and_denied_as_a_whole_claim_then_removed_is_on_the_report_once(kind, again):
    """The payer paid the visit $30 short; the claim sent again was denied as a whole claim (a copy, or another reason, by
    the same payer or another). Detection reads the visit as paid (paid_cover: a payment still standing) and makes no item
    of that denial, so the short payment's item carries it: the resend's claim file (Oct 1) is the submission that denial
    answered, never a new bill. The charge a person then took off is done as charge_removed, on the owner's report of
    staff write-offs once ($30). Before, it was done as charge_moved ('its money is followed on that bill') while nothing
    followed that bill, and the write-off was on no report. Denied for two units, the unit the payment does not cover is
    C002's own item, which the states close as paid before by the same payer: the short payment's item still carries the
    denial, and the write-off is on the report once."""
    got, staff = _short_paid_then_resent(kind, again)
    rest = [("C002", "CLAIM_DENIED_UNPAID", "done", "paid_before_same_payer")] if again == "two_units" else []
    assert got == [("C001", "UNDERPAID_VS_OWN_RATE", "done", "charge_removed")] + rest, got
    assert staff == (1, 3000)


def test_a_paid_line_reversed_since_carries_no_later_denial_and_the_resend_is_its_own_item(kind):
    """Guard: the payer reversed its payment on May 1 with nothing in its place, so no payment stands: detection lists the
    resend's denial on an item of its own (C002's). The short payment's item carries nothing later: done as charge_moved,
    its money followed on C002's item, done as charge_removed. On the owner's report once."""
    got, staff = _short_paid_then_resent(kind, "reversed")
    assert got == [("C001", "UNDERPAID_VS_OWN_RATE", "done", "charge_moved"), ("C002", "CLAIM_DENIED_UNPAID", "done", "charge_removed")], got
    assert staff == (1, 9000)


# ====== DN9, a paid line's payment reversed: the states read it as detection's ledger reads it (gate review GD1-N1)
AB = dict(payer="ANTHEM BLUE CROSS", payer_id="AB001")


def _paid_reversed_then_resent(kind, rev: dict, rev_paid: float = -60, pay: dict = TC, repay: bool = False) -> tuple:
    """`pay` paid the visit (C001, its claim file sent Mar 5) $60 on Mar 20 against its usual $90 on 25 lines, and a first
    analysis lists the short payment on Apr 1. On May 1 `rev` reversed $`-rev_paid` of it on C001 (with a new payment of
    $60 by `pay` the same day when `repay`). The visit was sent again (C002, Oct 1) and `pay` denied that claim as a whole
    (CO-16) on Oct 15. Then a person took the charge off in EMA (newest posting Oct 20). Returns, after a second analysis
    on Nov 22, the bill's items as (claim id's last part, signal, work state, state rule), the owner's report of staff
    write-offs as (items, cents) and the audit's denials row."""
    from remitwatch import settled
    c = kind.conn
    usual(c, payer=pay["payer"], payer_id=pay["payer_id"], n=25)
    send(c, "K1", RA + "C001", "2026-03-05", "1", svc=TB_SVC, payer=pay["payer"])
    remit(c, "2026-03-20", RA + "C001", [("99213", 150, 60, [("CO", "45", 90)], TB_SVC)], status="1", **pay)
    Detector(kind.store, "d1", today="2026-04-01").run()
    kind.reopen()
    c = kind.conn
    remit(c, "2026-05-01", RA + "C001", [("99213", -150, rev_paid, [("CO", "45", -150 - rev_paid)], TB_SVC)], status="22", **rev)
    if repay:
        remit(c, "2026-05-01", RA + "C001", [("99213", 150, 60, [("CO", "45", 90)], TB_SVC)], status="1", **pay)
    send(c, "K2", RA + "C002", "2026-10-01", "1", svc=TB_SVC, payer=pay["payer"])
    remit(c, "2026-10-15", RA + "C002", [("99213", 150, 0, [("CO", "16", 150)], TB_SVC)], status="4", **pay)
    _ema(c, link=986, bill=RA, svc=TB_SVC, claim_id=RA + "C002", first_charge_posted="2026-03-05", last_posted="2026-10-20",
         as_of="2026-11-20", person=986001)
    c.execute("INSERT INTO ema_link_map (link, bill, claim_id, method, conflict, facility) VALUES (986, ?, ?, 'test', 0, 0)",
              (RA, RA + "C002"))
    c.commit()
    Detector(kind.store, "d2", today=TODAY).run()
    kind.reopen()
    got = [tuple(x) for x in kind.conn.execute("""SELECT substr(patient_control_number, 10), signal, work_state, state_rule FROM findings
                                                   WHERE patient_control_number LIKE ? AND COALESCE(stale, 0) = 0 ORDER BY 1""",
                                               (RA + "%",))]
    staff = settled.staff_figure(kind.conn, TODAY)
    return got, (staff["items"], staff["cents"]), audit(kind.conn, TODAY)["rows"]["denials"]


def test_a_paid_line_reversed_under_another_payer_id_of_the_same_payer_is_on_the_report_once(kind):
    """GD1-N1: TESTCARE HEALTH paid the visit $60 under TC001 (a short payment, listed) and reversed it on May 1 under
    TC002, its other payer id, by the same name. Detection's ledger joins a payer's ids and names seen together on the
    claim, so no payment stands: the resend's whole-claim denial is C002's own item. The states read the reversal by payer
    id only, so the short payment's item carried that denial too: both items were done as charge_removed and the owner's
    report of staff write-offs showed two removals, $180, for one $90 charge taken off. Now the short payment's item reads
    the payment as the ledger does (reversed): it is done as charge_moved, its money followed on C002's item, and the
    removal is on the report once."""
    got, staff, r = _paid_reversed_then_resent(kind, dict(payer="TESTCARE HEALTH", payer_id="TC002"))
    assert got == [("C001", "UNDERPAID_VS_OWN_RATE", "done", "charge_moved"),
                   ("C002", "CLAIM_DENIED_UNPAID", "done", "charge_removed")], (got, staff)
    assert staff == (1, 9000), (got, staff)
    assert (r["gap_n"], r["gap_cents"]) == (0, 0), r


@pytest.mark.parametrize("shape", ["another_name_of_the_group", "another_amount"])
def test_a_reversal_the_ledger_never_pairs_with_the_payment_leaves_it_standing_and_the_report_once(kind, shape):
    """Guards, both the ledger's: a payment stands where detection's ledger cancels nothing, so detection settles the
    resend's whole-claim denial by it (no item of its own) and the short payment's item carries that denial: done as
    charge_removed, on the owner's report once ($30). 'another_name_of_the_group': the reversal came under another payer id
    and another name of the same payer group (ANTHEM HEALTHKEEPERS for ANTHEM BLUE CROSS's payment), with no payer claim
    number: the ledger never joins them, while the states' own pairing (by group) would read the payment reversed and lose
    the write-off. 'another_amount': the reversal was of $50, an amount no payment on file has (trace finding T-I5): the
    ledger cancels nothing, as another version's payment (gate review L2, its second shape). The report shows the item's
    own amount: detection sized the Anthem item at the whole $90 once the reversal came (its rate rule reads the reversal
    by the payer group, its ledger does not), the other at the $30 short."""
    rev, rev_paid, pay, cents = {"another_name_of_the_group": (dict(payer="ANTHEM HEALTHKEEPERS", payer_id="AH002"), -60, AB, 9000),
                                 "another_amount": (TC, -50, TC, 3000)}[shape]
    got, staff, r = _paid_reversed_then_resent(kind, rev, rev_paid, pay)
    assert got == [("C001", "UNDERPAID_VS_OWN_RATE", "done", "charge_removed")], (got, staff)
    assert staff == (1, cents), (got, staff)
    assert (r["gap_n"], r["gap_cents"]) == (0, 0), r



def test_a_payment_reversed_and_paid_again_still_pays_the_service_and_the_report_has_the_removal_once(kind):
    """Gate review L2, its first shape: TESTCARE HEALTH reversed its $60 payment on May 1 and paid it again the same day on a
    new line, while the short payment's item stays on the reversed line. Detection's paid_cover counts the new payment, so
    it settles the resend's whole-claim denial (no item of its own). The item read only its own line (reversed) and
    carried nothing: done as charge_moved, nothing followed that bill, and the removal was on no report. A line's item now
    carries the later denial where any primary payment of its service stands: done as charge_removed, on the report once."""
    got, staff, r = _paid_reversed_then_resent(kind, TC, repay=True)
    assert got == [("C001", "UNDERPAID_VS_OWN_RATE", "done", "charge_removed")], (got, staff)
    assert staff == (1, 3000), (got, staff)
    assert (r["gap_n"], r["gap_cents"]) == (0, 0), r

def test_the_dashboards_copy_reads_a_payments_standing_as_the_server_does(tmp_path):
    """The serverless host: the dashboard's copy carries ledger_reversed's rows of its own lines (cloud.SERVING_TABLES),
    so the drawer's state there reads a payment's standing as the server does. ANTHEM BLUE CROSS's payment, with a
    reversal under ANTHEM HEALTHKEEPERS that the ledger never pairs with it, stands: the short payment's item carries the
    resend's denial and is done as charge_removed on both. Without the table, the copy's states would read the payment by
    their own pairing (by payer group: reversed) and the drawer would say charge_moved."""
    from remitwatch import cloud, story
    from remitwatch.store import Store
    from tests.test_selfcheck import Kind
    k = Kind("file", tmp_path)
    try:
        got, _staff, _r = _paid_reversed_then_resent(k, dict(payer="ANTHEM HEALTHKEEPERS", payer_id="AH002"), pay=AB)
        assert got == [("C001", "UNDERPAID_VS_OWN_RATE", "done", "charge_removed")], got
        (fid,) = k.conn.execute("SELECT finding_id FROM findings WHERE patient_control_number = ? AND COALESCE(stale, 0) = 0",
                                (RA + "C001",)).fetchone()
        copy = str(tmp_path / "serving.sqlite")
        cloud.build_serving(k.conn, copy)
        served = Store(copy)
        try:
            here = story.explain(k.conn, fid, today=TODAY)["state"]
            there = story.explain(served.conn, fid, today=TODAY)["state"]
            assert (here["work_state"], here["rule"]) == ("done", "charge_removed"), here
            assert (there["work_state"], there["rule"]) == (here["work_state"], here["rule"]), there
        finally:
            served.close()
    finally:
        k.store.close()


# ============== the denials these rules close, beside release 1's and release 2's other rules that read the same denial
def _wrote_off(c, n: int = 951, svc: str = SVC, posted: str = "2026-10-03", status: str = "Denied", status_class: str = "denied") -> None:
    """EMA's posting rule wrote the whole $150 visit of claim `n` off the day it posted Testcare's CO-16 denial."""
    from tests.test_audit_money_rules import _written_off
    _written_off(c, n, svc, posted, code="16", cls="info", group="Testcare Health", payer="TESTCARE HEALTH", status_class=status_class)
    c.execute("UPDATE ema_lines SET status = ? WHERE link = ?", (status, n))
    c.commit()


def _both(kind, today: str = TODAY) -> tuple:
    """The audit's denials and takebacks rows, and every line of them it counts as (category, key, dollars)."""
    kind.reopen()
    rows = audit(kind.conn, today)["rows"]
    return rows["denials"], rows["takebacks"], [(x["category"], x["key"], x["cents"]) for x in gaps(kind.conn)
                                                if x["category"] in ("denial_in_window", "auto_written_off_appealable",
                                                                     "taken_back_in_window")]


@pytest.mark.parametrize("case, apart", [
    ("voided", 1), ("voided_and_ema_shows_it", 1), ("the_payers_answer_to_the_void", 1),
    ("paid_under_the_corrected_code", 0), ("paid_on_another_bill", 0)])
def test_emas_own_write_off_of_a_denial_that_left_nothing_to_recover_is_no_line_of_its_own(kind, case, apart):
    """EMA's posting rule wrote the visit off the day it posted the payer's denial, so the write-off rule reads the same
    denial after the denial rule. Where that rule found nothing to recover (the practice voided the claim: DN9; the visit
    paid under the corrected code: DN5; or paid on another bill of the patient: DN4), the write-off is the same money and
    no line of its own. The row says a withdrawn claim once, as withdrawn, and never as a write-off EMA shows voided while
    its charge stays on the line."""
    c = kind.conn
    n = 951
    if case == "paid_on_another_bill":
        _paid_elsewhere(c)
        n = 961
    else:
        lk = _denied(c)
        if case == "the_payers_answer_to_the_void":
            void_answer(c, lk)
        elif case == "paid_under_the_corrected_code":
            remit(c, "2026-10-20", CLAIM, [("99212", 120, 70, [("CO", "45", 50)], SVC)])
        else:
            send(c, "K2", CLAIM, "2026-10-05", "8")
    _wrote_off(c, n, **(dict(status="Inactive/Voided", status_class="void") if case == "voided_and_ema_shows_it" else {}))
    d, _t, lines = _both(kind)
    assert lines == []
    assert (d["withdrawn_n"], d["withdrawn_cents"], d["voided_n"]) == (apart, 9000 * apart, 0)


@pytest.mark.parametrize("case", ["the_denial_stands", "another_payers_claim_voided"])
def test_emas_write_off_of_a_denial_that_stands_is_a_line(kind, case):
    """Beside it: a denial nothing settled stays one line. And Testcare's denial of Oct 1, written off by EMA, stands when
    the practice then billed another payer under the bill's next claim id, that payer denied the visit on Oct 20 and the
    practice voided that claim: the void withdrew the other payer's claim, never the one Testcare denied."""
    c = kind.conn
    _denied(c)
    if case == "another_payers_claim_voided":
        remit(c, "2026-10-20", BILL + "C002", [("99213", 150, 0, [("CO", "16", 150)], SVC)], **TB_OTHER)
        send(c, "K5", BILL + "C002", "2026-10-25", "8", payer="OTHERPLAN HEALTH")
    _wrote_off(c)
    d, _t, lines = _both(kind)
    assert [(k, cents) for _cat, k, cents in lines] == [(KEY, 9000)], lines
    assert d["withdrawn_n"] == (0 if case == "the_denial_stands" else 1)


@pytest.mark.parametrize("settled", [True, False])
def test_emas_write_off_under_another_claim_id_reads_the_denial_of_the_835_it_posted(kind, settled):
    """EMA's A/R names claim ZZ00T0681C001 for the line, and the 835 whose check EMA posted on it answered claim
    ZZ00T0691C001 of the same patient: one denial under two bills. The practice voided the claim the payer denied: nothing
    is left under either bill, and the row says it once."""
    from tests.test_audit_more_writeoffs import BC, BC_EMA, answered, posted, written_off
    c = kind.conn
    usual(c, code="11102", paid=100, charge=200, **BC)
    tk = answered(c, 691)
    written_off(c, 681, code="11102", payer=BC_EMA, reasons=(("CO", "97", "bundling"),), charges=20000, written=20000)
    posted(c, 681, tk)
    if settled:
        send(c, "K1", "ZZ00T0691C001", "2026-04-02", "8", codes=("11102",), payer="BLUE CROSS TEST", svc="2026-03-02")
    d, _t, lines = _both(kind, "2026-05-03")
    assert (len(lines), d["withdrawn_n"], d["withdrawn_cents"]) == ((0, 1, 10000) if settled else (1, 0, 0)), lines


@pytest.mark.parametrize("case, denials, takebacks", [
    ("stands", (1, 9000, 0), (0, 0, 0)),                        # the denial rule's line (TB10)
    ("voided", (0, 0, 1), (0, 0, 0)),                           # withdrawn: counted apart once, in the denials row
    ("moved_in_ema", (0, 0, 1), (0, 0, 0)),
    ("billed_again_under_another_date", (0, 0, 0), (0, 0, 0)),  # paid there: nothing is left on the first date
    ("another_payers_claim_voided", (0, 0, 1), (1, 9000, 0))])  # Testcare's own takeback stays the work
def test_a_takeback_answered_with_a_denial_that_left_nothing_to_recover_is_no_line_of_its_own(kind, case, denials, takebacks):
    """TB10 beside DN4, DN5 and DN9. Testcare paid the visit $90 on Mar 10, then took it back on May 1 and denied it (CO-16)
    in the same remittance: its denial is the work, so the takeback is no line. That holds when the denial rule closed the
    denial: the practice voided the claim, EMA moved its charge to another claim, or the visit was billed again under
    another date and paid there. Only a denial the taking payer gave counts: when another payer then denied the visit and
    the practice voided that payer's claim, Testcare's takeback stays on the table."""
    c = kind.conn
    usual(c)
    _paid_then_taken(c)
    remit(c, "2026-05-01", TBB + "C001", [("99213", 150, 0, [("CO", "16", 150)], TB_SVC)])
    if case == "voided":
        send(c, "K1", TBB + "C001", "2026-05-10", "8", svc=TB_SVC)
    elif case == "moved_in_ema":
        _ema(c, link=21, bill=TBB, svc=TB_SVC, first_charge_posted="2026-03-03")
        send(c, "K1", TBB + "C002", "2026-05-10", "1", svc=TB_SVC)
    elif case == "billed_again_under_another_date":
        remit(c, "2026-05-20", TBB + "C002", [("99213", 150, 90, [("CO", "45", 60)], "2026-03-03")])
    elif case == "another_payers_claim_voided":
        remit(c, "2026-05-15", TBB + "C002", [("99213", 150, 0, [("CO", "16", 150)], TB_SVC)], **TB_OTHER)
        send(c, "K1", TBB + "C002", "2026-05-20", "8", payer="OTHERPLAN HEALTH", svc=TB_SVC)
    d, t, lines = _both(kind, TB_TODAY)
    assert (d["gap_n"], d["gap_cents"], d["withdrawn_n"]) == denials, lines
    assert (t["gap_n"], t["gap_cents"], t["withdrawn_n"]) == takebacks, lines


def test_one_service_withdrawn_is_said_once_whatever_rules_read_it(kind):
    """Testcare denied the visit on Mar 5, paid it on Mar 10, and the practice voided the claim on Apr 15; Testcare took the
    payment back on May 1. The denial rule and the takeback rule both read the void: one visit, said once."""
    c = kind.conn
    usual(c)
    remit(c, "2026-03-05", TBB + "C001", [("99213", 150, 0, [("CO", "16", 150)], TB_SVC)])
    _paid_then_taken(c)
    send(c, "K1", TBB + "C001", "2026-04-15", "8", svc=TB_SVC)
    d, t, lines = _both(kind, TB_TODAY)
    assert lines == []
    assert (d["withdrawn_n"] + t["withdrawn_n"], d["withdrawn_cents"] + t["withdrawn_cents"]) == (1, 9000)


def test_one_claim_withdrawn_is_said_for_each_payers_own_money(kind):
    """Testcare paid $72 of the visit on Mar 10 and left $18 coinsurance, which the second payer (Otherplan) denied on Mar
    25; the practice voided the claim on Apr 15, and Testcare took its $72 back on May 1. The $72 is the first payer's
    money and the $18 the second payer's (critic-4): each is counted apart as withdrawn in its own row, neither hidden by
    the other."""
    c = kind.conn
    usual(c)
    share = [("CO", "45", 60), ("PR", "2", 18)]
    remit(c, "2026-03-10", TBB + "C001", [("99213", 150, 72, share, TB_SVC)])
    remit(c, "2026-03-25", TBB + "C001", [("99213", 150, 0, [("OA", "23", 132), ("CO", "16", 18)], TB_SVC)], status="2",
          payer="OTHERPLAN HEALTH", payer_id="OP001")
    send(c, "K1", TBB + "C001", "2026-04-15", "8", svc=TB_SVC)
    remit(c, "2026-05-01", TBB + "C001", [("99213", -150, -72, [(g, r, -x) for g, r, x in share], TB_SVC)], status="22")
    d, t, lines = _both(kind, TB_TODAY)
    assert lines == []
    assert (d["withdrawn_n"], d["withdrawn_cents"], t["withdrawn_n"], t["withdrawn_cents"]) == (1, 1800, 1, 7200)


@pytest.mark.parametrize("voided", [True, False], ids=["voided", "the_claim_stands"])
@pytest.mark.parametrize("case", ["no_filing_indicator", "by_claim_number_within_the_company", "under_another_code"])
def test_a_takeback_answers_the_void_of_the_payment_the_takeback_rule_pairs_it_with(kind, case, voided):
    """TB12 beside the takeback rule's own pairing (TB14, the reviews of takebacks-2): the payer's reversal names no filing
    indicator; its administrator reversed under its former name, naming the payment's own claim number; or it filed the
    reversal under the code it billed. The takeback is read against the payment that rule says it took: counted apart when
    the practice voided that payment's claim, else a gap."""
    from tests.test_audit_more_takebacks import UMR, WAUSAU, back, billed_as, claim_number, line
    c = kind.conn
    code, dollars, key = "99213", 90, TB_KEY
    if case == "no_filing_indicator":
        uhc = dict(payer="UNITEDHEALTHCARE", payer_id="UH001")
        remit(c, "2026-03-10", TBB + "C001", [line(c)], cfi="16", **uhc)
        remit(c, "2026-05-01", TBB + "C001", [back(c)], status="22", cfi=None, **uhc)
    elif case == "by_claim_number_within_the_company":
        claim_number(c, remit(c, "2026-03-10", TBB + "C001", [line(c)], **UMR)[0], "PC300B")
        claim_number(c, remit(c, "2026-05-01", TBB + "C001", [back(c)], status="22", **WAUSAU)[0], "PC300B")
    else:
        code, dollars, key = "17311", 200, f"{TBB}|{TB_SVC}|17311"
        remit(c, "2026-03-10", TBB + "C001", [line(c, "17311", paid=200, charge=300)])
        billed_as(c, remit(c, "2026-05-01", TBB + "C001", [back(c, "17311", paid=200, charge=300)], status="22")[0], "17312")
    if voided:
        send(c, "K1", TBB + "C001", "2026-04-15", "8", codes=(code,), svc=TB_SVC)
    _d, t, lines = _both(kind, TB_TODAY)
    assert lines == ([] if voided else [("taken_back_in_window", key, dollars * 100)])
    assert (t["withdrawn_n"], t["withdrawn_cents"]) == ((1, dollars * 100) if voided else (0, 0))
