"""
Money owed that no item listed (the owner, 1-2 Dec 2026: no money left on the table; anything that needs work is
listed). The independent auditor (plans/tools/claim_audit_a17.py) lists every owed unit of service no item of RemitWatch
lists; a sample of its list was judged unit by unit against its evidence (plans/progress/guard-ML.md), and each real gap
is a group here, with the rule that should have listed it:

  D1   a code billed on two lines of one bill (two lesions), the payer paid one line and denied the other as a duplicate
       on an answer of its own: the paid line was read as covering the denied one, because only the denied answer's
       own lines were counted. What the bill's claim file (837) billed for the code and date is what must be paid.
  D2   a line the payer priced (its allowed amount reported) and paid nothing for a reason of its own: the zero-paid
       line rule read only lines allowed nothing, the underpayment rule only paid lines.
  E1   a denial only EMA saw, from the visit's first payer, beside an 835 that is only the second payer's answer: any
       835 line of the bill and date counted as the denial's own remittance.
  E2   a line with nothing posted, open with insurance, long after the payer paid the claim's other lines, no 835 on
  N1   file; and a line the payer's own write-down answered with nothing paid, the rest open with insurance: the
       answered rule calls the claim answered and the EMA denial rule read only lines with a reason or the A/R's Denied.

Every claim, member number, amount and date here is invented (tests/test_remitwatch.remit, tests/test_features.svc).
Each test runs on the server's store file and on the compact in-memory store the serverless cycle builds and analyses.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.actions import apply_status  # noqa: E402
from remitwatch.detect import Detector  # noqa: E402
from remitwatch.x12_837 import DDL as DDL_837  # noqa: E402
from tests.test_features import NPI, claim, svc  # noqa: E402
from tests.test_listed_once import KINDS, MEDICARE_KY, MEDIGAP, _add, _store  # noqa: E402

BILL = "CB0000500C017"
SHAVE, CHARGE, RATE = "11302", "120.85", "60.00"


def _day(dos: str, days: int, iso: bool = False) -> str:
    """The day `days` after the visit (before it, when negative), as the 835 writes dates (or ISO)."""
    d = dt.date(int(dos[:4]), int(dos[4:6]), int(dos[6:])) + dt.timedelta(days=days)
    return d.isoformat() if iso else d.strftime("%Y%m%d")


def _usual(dos: str) -> list[str]:
    """25 visits with shaves the payer paid at its usual rate a week before the visit below: the rate a denial is sized by
    (another patient and day, so that no rule reads them as the visit's own payments). Five of them had two lesions shaved,
    two lines each, as real days do: a shave is no code paid at most once a day."""
    co = f"{float(CHARGE) - float(RATE):.2f}"
    before = _day(dos, -7)
    one = svc(SHAVE, CHARGE, RATE, RATE, f"CAS*CO*45*{co}~", dos=before)
    return [claim(1 + i, one * (2 if i < 5 else 1), dos=before) for i in range(25)]


def _answer(paid: bool, dos: str, cid: str = BILL, status: str = "1") -> str:
    """The payer's answer to one shave line of the bill: paid at its rate, or denied as an exact duplicate (OA-18)."""
    if paid:
        line = svc(SHAVE, CHARGE, RATE, RATE, f"CAS*CO*45*{float(CHARGE) - float(RATE):.2f}~", dos=dos)
    else:
        line = svc(SHAVE, CHARGE, "0.00", None, f"CAS*OA*18*{CHARGE}~", dos=dos)
    return (f"CLP*{cid}*{status}*{CHARGE}*{RATE if paid else '0.00'}*0.00*12*PCN{cid[4:9]}*11~NM1*QC*1*SAMPLE*PAT****MI*M00000500~"
            f"NM1*82*2*TEST PROVIDER*****XX*{NPI}~DTM*232*{dos}~{line}")


def _send(store, dos: str, lines: int, key: str = "s1", day: str | None = None, cid: str = BILL) -> None:
    """The bill's claim file: one send of `lines` shave lines of the same day (two lesions are two lines)."""
    iso = f"{dos[:4]}-{dos[4:6]}-{dos[6:]}"
    store.conn.executescript(DDL_837)
    store.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, payer_name, payer_id, "
                       "total_charge_cents, service_date, line_count) VALUES (?,?,?,?,?,?,?,?,?)",
                       (key, cid, day or iso, "1", "ANTHEM", "ANTHM", 12085 * lines, iso, lines))
    store.conn.executemany("INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, modifiers, "
                           "charge_cents, units, service_date) VALUES (?,?,?,?,?,?,?,?,?)",
                           [(f"{key}-{i}", key, cid, i + 1, SHAVE, "", 12085, 1, iso) for i in range(lines)])
    store.conn.commit()


def _dups(store) -> list[dict]:
    return store.query("SELECT finding_id, status, work_state, state_rule, state_basis, shortfall_cents, auto_note FROM findings "
                       "WHERE signal='DENIED_DUPLICATE_UNPAID' AND patient_control_number=?", (BILL,))


def _visit(tmp_path, kind: str, dos: str, *, billed: int, second_paid: bool = False, sends: int = 1, paid_first: bool = False):
    """The baseline, the bill's claim file (`billed` shave lines; `sends` sends of it), the payer's duplicate denial of one
    line on an answer of its own, then its payment of the other line on a second answer a week later (`paid_first`: the
    payment a week before the denial). `second_paid`: the payer pays the denied lesion too, on the practice's corrected
    claim, a month later."""
    s = _store(tmp_path, kind)
    _add(s, tmp_path, _usual(dos), pay_date=dos)
    for n in range(sends):
        _send(s, dos, billed, key=f"s{n + 1}", day=_day(dos, 2 + 9 * n, iso=True))
    for paid, day in ((True, 10), (False, 17)) if paid_first else ((False, 17), (True, 24)):
        _add(s, tmp_path, [_answer(paid, dos)], pay_date=_day(dos, day))
    if second_paid:
        _add(s, tmp_path, [_answer(True, dos, cid="CB0000500C024")], pay_date=_day(dos, 55))
    return s


def _run(s, dos: str, run_id: str = "t", after: int = 71) -> None:
    Detector(s, run_id=run_id, today=_day(dos, after, iso=True)).run()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("dos", ["20260914", "20280229", "20261231"])
def test_d1_a_second_lesion_denied_as_a_duplicate_of_the_first_is_listed(tmp_path, kind, dos):
    """The bill's claim file billed the shave twice (two lesions); the payer denied one line as an exact duplicate on an
    answer of its own and paid the other on the next: one lesion is unpaid, and the denial is listed (open) for the
    corrected claim with a distinguishing modifier. The other lesion was paid in full, so this one is the day's second
    procedure and counts at half of its $60.00 (refused_day). (A leap day and a year end as the visit.)"""
    s = _visit(tmp_path, kind, dos, billed=2)
    _run(s, dos)
    got = _dups(s)
    assert len(got) == 1 and got[0]["status"] == "open" and got[0]["shortfall_cents"] == 3000
    assert got[0]["work_state"] == "work_now"       # on the billers' list: the other lesion's payment is not its own
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("worked", [False, True])
def test_d1_the_lesion_paid_since_on_a_corrected_claim_closes_it(tmp_path, kind, worked):
    """The listed denial; then the practice's corrected claim gets the second lesion paid: every unit the claim file
    billed is paid, and the next run takes the denial off the list (the decision log says why). A denial a person worked
    (appealed) waits on that person's decision, never overwritten: it shows the later remittance and says to mark it Paid.
    Paid before the first run, nothing is listed."""
    s = _visit(tmp_path, kind, "20260914", billed=2)
    _run(s, "20260914", "t1", after=40)
    first = _dups(s)
    assert [(r["status"], r["work_state"]) for r in first] == [("open", "work_now")]
    if worked:
        apply_status(s.conn, first[0]["finding_id"], "appealed", "corrected claim sent with modifier 59", actor="biller")
        s.conn.commit()
    _add(s, tmp_path, [_answer(True, "20260914", cid="CB0000500C024")], pay_date=_day("20260914", 55))
    _run(s, "20260914", "t2")
    got = _dups(s)
    assert not [r for r in got if r["work_state"] == "work_now"]
    if worked:
        assert len(got) == 1 and got[0]["status"] == "appealed" and got[0]["work_state"] == "waiting"
        assert "Paid on a later remittance" in got[0]["state_basis"] and "mark it Paid" in got[0]["state_basis"]
    else:
        logged = s.query("SELECT rule FROM item_decisions WHERE finding_id=? ORDER BY id", (first[0]["finding_id"],))
        assert got == [] and logged[-1]["rule"] == "detect:duplicate_of_a_payment"
    s.close()
    (tmp_path / "paid_before").mkdir()
    s = _visit(tmp_path / "paid_before", kind, "20260914", billed=2, second_paid=True)
    _run(s, "20260914")
    assert not [r for r in _dups(s) if r["status"] == "open"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_d1_emas_payment_of_the_first_lesion_does_not_close_the_second(tmp_path, kind):
    """EMA's charge export and ERA lines show the shave paid on the bill that day (the first lesion's $60.00): with two
    lesions on the claim file, EMA's figure for the code cannot say which lesion it paid, so it closes nothing and the
    denial stays on the billers' list."""
    s = _visit(tmp_path, kind, "20260914", billed=2)
    s.conn.executemany("""INSERT INTO ema_rows (row_fingerprint, family, source_name, row_index, service_date, claim_id, cpt, units,
                          charges_cents, activity_type, insurance_payments_cents, payments_cents, transaction_date, patient_id)
                          VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                       [("f1", "charge_lines", "Encounter & Charge Lines.xlsx", 1, "2026-09-14", BILL, SHAVE, 2, 24170, "Charge", 6000,
                         None, None, None),
                        ("e1", "era_lines", "ERA & Payment Lines.xlsx", 1, "2026-09-14", BILL, SHAVE, 1, 12085, None, None, 6000,
                         "2026-10-08", None)])
    s.conn.commit()
    _run(s, "20260914")
    got = _dups(s)
    assert [(r["status"], r["work_state"]) for r in got] == [("open", "work_now")]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("paid_first", [False, True])
def test_d1_control_one_lesion_billed_and_its_copy_denied_is_not_listed(tmp_path, kind, paid_first):
    """Guard: the claim file billed the shave once; the payer denied a copy of the line as a duplicate and paid the line
    (after the denial or before it): nothing is unpaid, and no denial is listed (the paid line covers the copy, as before)."""
    s = _visit(tmp_path, kind, "20260914", billed=1, paid_first=paid_first)
    _run(s, "20260914")
    assert not [r for r in _dups(s) if r["status"] == "open"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("paid_first", [False, True])
def test_d1_control_the_bill_sent_twice_with_one_lesion_is_one_lesion(tmp_path, kind, paid_first):
    """Guard: the bill went out twice, each send billing the shave once (a resend, not a second lesion): the largest single
    send is what was billed, never the sum of the sends, so the paid line covers the denied copy."""
    s = _visit(tmp_path, kind, "20260914", billed=1, sends=2, paid_first=paid_first)
    _run(s, "20260914")
    assert not [r for r in _dups(s) if r["status"] == "open"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_d1_control_without_the_claim_file_nothing_changes(tmp_path, kind):
    """Guard: with no claim file for the bill, what was billed is what the payer's answers show (one line each): the paid
    line covers the denied one, as before."""
    s = _store(tmp_path, kind)
    _add(s, tmp_path, _usual("20260914"), pay_date="20260914")
    _add(s, tmp_path, [_answer(False, "20260914")], pay_date="20261001")
    _add(s, tmp_path, [_answer(True, "20260914")], pay_date="20261008")
    _run(s, "20260914")
    assert not [r for r in _dups(s) if r["status"] == "open"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_d1_a_persons_decision_on_the_listed_denial_stands(tmp_path, kind):
    """A person decides the listed denial (lost: the note shows one lesion only); the next run never reopens it."""
    s = _visit(tmp_path, kind, "20260914", billed=2)
    _run(s, "20260914", "t1")
    fid = _dups(s)[0]["finding_id"]
    apply_status(s.conn, fid, "lost", "the visit note shows one lesion", actor="biller")
    s.conn.commit()
    _run(s, "20260914", "t2", after=72)
    assert [r["status"] for r in _dups(s)] == ["lost"]
    s.close()


# ------------------------------------------------------------------------------------------------------ D1, the mend
# An independent check of D1 found two faults. The run's critical self-check ('No item to work was already paid after its
# denial') and the weekly self-audit matched a payment to an item by bill, date and code only, so the first lesion's
# payment read as payment of the listed second lesion (five such items on the private copy put the run at the check's
# limit). And a code billed on ONE claim-file line of several units (11103 x 2, 17003 x 7) was read as several lesions
# whenever the payer's answer left its units unreported (SVC05 0 or empty, as denials often are): another payer's payment
# of that line no longer closed the denial. A second lesion is a second LINE of the claim file; the units of one line are
# what one answer of that line answers.

def _one_line(store, code: str, cents: int, units: int, dos: str = "20260914") -> None:
    """The bill's claim file: one send billing `code` on ONE line of `units` units (11103 x 2: two more lesions, one line)."""
    iso = f"{dos[:4]}-{dos[4:6]}-{dos[6:]}"
    store.conn.executescript(DDL_837)
    store.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, payer_name, payer_id, "
                       "total_charge_cents, service_date, line_count) VALUES (?,?,?,?,?,?,?,?,?)",
                       ("u1", BILL, _day(dos, 2, iso=True), "1", "KY MEDICARE", "MCRKY", cents, iso, 1))
    store.conn.execute("INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, modifiers, "
                       "charge_cents, units, service_date) VALUES (?,?,?,?,?,?,?,?,?)", ("u1-0", "u1", BILL, 1, code, "", cents, units, iso))
    store.conn.commit()


def _one_claim(status: str, charge: str, paid: str, line: str, dos: str = "20260914") -> str:
    return (f"CLP*{BILL}*{status}*{charge}*{paid}*0.00*12*PCN{BILL[4:9]}*11~NM1*QC*1*SAMPLE*PAT****MI*M00000500~"
            f"NM1*82*2*TEST PROVIDER*****XX*{NPI}~DTM*232*{dos}~{line}")


def _guard(s) -> dict:
    from remitwatch import selfcheck
    return selfcheck.run_checks(s.conn, today="2026-11-24", only=["precision_guard"])[0]


@pytest.mark.parametrize("kind", KINDS)
def test_d1_mend_the_listed_second_lesion_passes_the_runs_precision_guard(tmp_path, kind):
    """The listed second lesion still lacks its money: the first lesion's payment a week after the denial is the first
    lesion's own, and the run's critical self-check agrees with the list. The check is not blinded: once the corrected
    claim's payment of the second lesion is on file (read after the run listed it), the listed denial is its offender."""
    s = _visit(tmp_path, kind, "20260914", billed=2)
    _run(s, "20260914")
    assert [(r["status"], r["work_state"]) for r in _dups(s)] == [("open", "work_now")]
    got = _guard(s)
    assert (got["status"], got["n"]) == ("ok", 0), (got["status"], got["n"], got["info"].get("by_signal"))
    _add(s, tmp_path, [_answer(True, "20260914", cid="CB0000500C024")], pay_date=_day("20260914", 55))
    got = _guard(s)
    assert (got["status"], got["n"], got["info"]["by_signal"]) == ("fail", 1, {"DENIED_DUPLICATE_UNPAID": 1})
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["another_payers_share", "taken_back"])
def test_d1_mend_the_guard_counts_only_the_second_lesions_own_money(tmp_path, kind, case):
    """The guard counts the units the item's own payer paid, net of what it took back: another payer's share of the first
    lesion (a secondary paying its part) pays no second lesion, and a payment of the second lesion the payer then reversed
    is no payment. Either way the listed denial still lacks its money and the check stays clear."""
    s = _visit(tmp_path, kind, "20260914", billed=2)
    _run(s, "20260914")
    assert [(r["status"], r["work_state"]) for r in _dups(s)] == [("open", "work_now")]
    if case == "another_payers_share":
        _add(s, tmp_path, [_answer(True, "20260914", status="2")], pay_date=_day("20260914", 30), **MEDIGAP)
    else:
        cid = "CB0000500C024"
        _add(s, tmp_path, [_answer(True, "20260914", cid=cid)], pay_date=_day("20260914", 55))
        co = f"{float(CHARGE) - float(RATE):.2f}"
        back = (f"CLP*{cid}*22*-{CHARGE}*-{RATE}*0.00*12*PCN{cid[4:9]}*11~NM1*QC*1*SAMPLE*PAT****MI*M00000500~"
                f"NM1*82*2*TEST PROVIDER*****XX*{NPI}~DTM*232*20260914~"
                f"SVC*HC:{SHAVE}*-{CHARGE}*-{RATE}**-1~DTM*472*20260914~CAS*CO*45*-{co}~AMT*B6*-{RATE}~")
        _add(s, tmp_path, [back], pay_date=_day("20260914", 62))
    got = _guard(s)
    assert (got["status"], got["n"]) == ("ok", 0), (got["status"], got["n"], got["info"].get("by_signal"))
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_d1_mend_the_weekly_audit_reads_the_first_lesions_payment_as_its_own(tmp_path, kind):
    """The weekly self-audit's test of the Work now list (its 'paid after' reading) takes the first lesion's payment, made
    a week after the second lesion's denial, as the first lesion's: the listed denial is no item already paid."""
    from remitwatch import selfcheck
    s = _visit(tmp_path, kind, "20260914", billed=2)
    _run(s, "20260914")
    listed = [r["finding_id"] for r in _dups(s) if r["work_state"] == "work_now"]
    assert len(listed) == 1
    assert not [x for x in selfcheck._precision(s.conn, "2026-11-24") if x["finding_id"] in listed]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_d1_mend_control_lesions_answered_together_keep_the_guards_reading(tmp_path, kind):
    """Guard: the payer answered both lesions on one answer (the first denied for missing information, the second allowed
    on the deductible), then paid the shave on its next answer. Nothing says which lesion that payment is for, so the
    guard's reading of later money (selfcheck.later_payments, the run's check and the weekly audit) counts it for the
    denial as it always did: only lesions the payer answered apart are read as D1."""
    from remitwatch import selfcheck
    s = _store(tmp_path, kind)
    _add(s, tmp_path, _usual("20260914"), pay_date="20260914")
    _send(s, "20260914", 2, day=_day("20260914", 2, iso=True))
    co = f"{float(CHARGE) - float(RATE):.2f}"
    both = (f"SVC*HC:{SHAVE}*{CHARGE}*0.00**1~DTM*472*20260914~CAS*CO*16*{CHARGE}~"
            f"SVC*HC:{SHAVE}*{CHARGE}*0.00**1~DTM*472*20260914~CAS*CO*45*{co}~CAS*PR*1*{RATE}~AMT*B6*{RATE}~")
    _add(s, tmp_path, [_one_claim("1", "241.70", "0.00", both)], pay_date=_day("20260914", 17))
    _run(s, "20260914")
    _add(s, tmp_path, [_answer(True, "20260914", cid="CB0000500C024")], pay_date=_day("20260914", 40))
    item = dict(s.query("SELECT * FROM findings WHERE patient_control_number=? AND carc='16'", (BILL,))[0])
    assert selfcheck.later_payments(s.conn, [item])[item["finding_id"]]["r835"] == 6000
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("units", ["", "0", "1"])
def test_d1_mend_another_plans_denial_of_a_two_unit_line_medicare_paid_stays_done(tmp_path, kind, units):
    """One claim-file line of 11103 x 2. Medicare paid both units on that line (SVC05 2) and forwarded the claim; the
    supplement then answered the same line as if it were primary and denied it (OA-A1), its units reported as 0, 1 or not
    at all. The line is one service: Medicare's payment is its own, and the denial stays done (paid before by another
    payer), as it was before D1."""
    s = _store(tmp_path, kind)
    _one_line(s, "11103", 8988, 2)
    paid = "SVC*HC:11103*89.88*61.12**2~DTM*472*20260914~CAS*CO*45*13.48~CAS*PR*2*15.28~AMT*B6*76.40~"
    _add(s, tmp_path, [_one_claim("19", "89.88", "61.12", paid)], pay_date=_day("20260914", 17), **MEDICARE_KY)
    denied = f"SVC*HC:11103*89.88*0.00{'**' + units if units else ''}~DTM*472*20260914~CAS*OA*A1*89.88~"
    _add(s, tmp_path, [_one_claim("1", "89.88", "0.00", denied)], pay_date=_day("20260914", 24), **MEDIGAP)
    _run(s, "20260914")
    got = s.query("SELECT work_state, state_rule FROM findings WHERE patient_control_number=? AND carc='A1'", (BILL,))
    assert got and all((r["work_state"], r["state_rule"]) == ("done", "paid_before_other_payer") for r in got), got
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_d1_mend_the_same_payers_later_denial_of_a_seven_unit_line_it_paid_is_not_listed(tmp_path, kind):
    """One claim-file line of 17003 x 7, paid by the payer (SVC05 7); the payer then answered another copy of the claim with
    a missing-information denial whose units are reported as 0: its payment stands and nothing more is owed."""
    s = _store(tmp_path, kind)
    _one_line(s, "17003", 4130, 7)
    paid = "SVC*HC:17003*41.30*35.14**7~DTM*472*20260914~CAS*CO*45*6.16~AMT*B6*35.14~"
    _add(s, tmp_path, [_one_claim("1", "41.30", "35.14", paid)], pay_date=_day("20260914", 17))
    denied = "SVC*HC:17003*41.30*0.00**0~DTM*472*20260914~CAS*CO*16*41.30~"
    _add(s, tmp_path, [_one_claim("1", "41.30", "0.00", denied)], pay_date=_day("20260914", 40))
    _run(s, "20260914")
    got = s.query("SELECT work_state FROM findings WHERE patient_control_number=? AND carc='16'", (BILL,))
    assert not [r for r in got if r["work_state"] == "work_now"], got
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_d1_mend_control_the_lines_own_payment_before_its_duplicate_denial_still_closes_it(tmp_path, kind):
    """Guard: two lesions on the claim file, the second never answered yet. The payer paid the first lesion's line (its
    line control number 1) and later denied a copy of that same line (number 1) as a duplicate: the payment names the
    line, so the denial is of a line already paid (the archive's rule 1 says so with its proof), and nothing is listed.
    (A second lesion denied as a duplicate after the first was paid, with no line number to tell them apart, is left to
    a follow-up: plans/progress/guard-ML.md, the mend.)"""
    from remitwatch.archive_rules import same_payer_paid_before
    s = _store(tmp_path, kind)
    _add(s, tmp_path, _usual("20260914"), pay_date="20260914")
    _send(s, "20260914", 2, day=_day("20260914", 2, iso=True))
    co = f"{float(CHARGE) - float(RATE):.2f}"
    paid = f"SVC*HC:{SHAVE}*{CHARGE}*{RATE}**1~DTM*472*20260914~CAS*CO*45*{co}~REF*6R*1~AMT*B6*{RATE}~"
    denied = f"SVC*HC:{SHAVE}*{CHARGE}*0.00**1~DTM*472*20260914~CAS*OA*18*{CHARGE}~REF*6R*1~"
    _add(s, tmp_path, [_one_claim("1", CHARGE, RATE, paid)], pay_date=_day("20260914", 10))
    _add(s, tmp_path, [_one_claim("1", CHARGE, "0.00", denied)], pay_date=_day("20260914", 17))
    _run(s, "20260914")
    assert not [r for r in _dups(s) if r["work_state"] == "work_now"], [dict(r) for r in _dups(s)]
    items = [dict(r) for r in s.query("SELECT * FROM findings WHERE signal='DENIED_DUPLICATE_UNPAID' AND patient_control_number=?", (BILL,))]
    assert [(x["reclass"], x["state_hint"]) for x in same_payer_paid_before(s.conn, items)] == [("paid_before", "done")]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_d1_mend_one_service_the_payer_answered_on_two_lines_is_paid_by_its_later_payment(tmp_path, kind):
    """The claim file billed 17263-79 once; the payer's answer carried it twice, both denied CO-4 (the modifier), so the
    answer alone cannot say which service a later payment pays. The claim file says there was one: the payer's payment of
    17263 on its next answer pays every unit billed, and the denial is done (paid later), never on the billers' list."""
    s = _store(tmp_path, kind)
    _one_line(s, "17263", 17206, 1)
    s.conn.execute("UPDATE lines_837 SET modifiers='79' WHERE line_837_key='u1-0'")
    s.conn.commit()
    denied = "SVC*HC:17263:79*172.06*0.00**1~DTM*472*20260914~CAS*CO*4*172.06~"
    _add(s, tmp_path, [_one_claim("1", "344.12", "0.00", denied * 2)], pay_date=_day("20260914", 20))
    paid = "SVC*HC:17263*172.06*120.99**1~DTM*472*20260914~CAS*CO*45*8.60*253*2.47~CAS*PR*3*40.00~AMT*B6*163.59~"
    _add(s, tmp_path, [_one_claim("1", "172.06", "120.99", paid)], pay_date=_day("20260914", 68))
    _run(s, "20260914", after=80)
    got = s.query("SELECT work_state, state_rule FROM findings WHERE patient_control_number=? AND carc='4'", (BILL,))
    assert got and not [r for r in got if r["work_state"] == "work_now"], [dict(r) for r in got]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_d1_mend_the_claim_file_counts_a_second_line_not_a_lines_units(tmp_path, kind):
    """archive_rules.claim_file_units: a code the claim file billed on two lines of one send (two lesions) counts both; a
    code billed on one line, whatever its units, counts nothing (the payer's answer of that line answers its units)."""
    from remitwatch.archive_rules import bill_of, claim_file_units
    s = _store(tmp_path, kind)
    _one_line(s, "11103", 8988, 2)
    _send(s, "20260914", 2)
    assert claim_file_units(s.conn, bill_of(BILL), "11103", "2026-09-14") == 0
    assert claim_file_units(s.conn, bill_of(BILL), SHAVE, "2026-09-14") == 2
    s.close()


# ============================================================================================================ D2
# A denial with the payer's allowed amount reported: the payer priced the service (AMT*B6) and paid nothing for a reason
# of its own (CO-97 bundled into the same-day procedure, with remark N525), nothing on the patient. The zero-paid line rule
# read only lines allowed nothing, so the line fell through every rule and no item listed it.
from tests.test_listed_once import DOS, _clp, _line, _usual as _usual_rate  # noqa: E402

VISIT = "CB0000600C017"


def _bundled(tmp_path, kind: str, cas: str, allowed: str | None = "38.37", status: str = "1", em_paid: bool = False):
    """The payer's baseline for 99213 and 17110, then one visit: 99213-25 answered with `cas` and `allowed`, 17110 paid."""
    s = _store(tmp_path, kind)
    _add(s, tmp_path, _usual_rate("12", "76.15", code="99213", charge="156.66") + _usual_rate("12", "24.84", code="17110", charge="177.56",
                                                                                             start=40), pay_date="20260908")
    em = _line("38.37" if em_paid else "0.00", cas, allowed, code="99213", charge="156.66", mods="25")
    proc = _line("24.84", "CAS*CO*45*152.72~", "24.84", code="17110", charge="177.56")
    _add(s, tmp_path, [_clp(VISIT, status, em + proc, paid="24.84", charge="334.22")], pay_date="20260928")
    return s


def _em_items(s) -> list[dict]:
    return s.query("SELECT signal, status, work_state, expected_cents, shortfall_cents FROM findings WHERE patient_control_number=? "
                   "AND procedure_code='99213'", (VISIT,))


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("cas, words, drawer", [
    ("CAS*CO*97*156.66~", "the payer's own price on this answer, $38.37: the amount it says it allowed, none of it paid; below",
     "the price the payer put on it on its own answer (the amount it says it allowed, none of it paid)"),
    ("CAS*CO*45*118.29~CAS*CO*97*38.37~", "the charge of $156.66 less its contractual reduction (CO-45) of $118.29, the rest denied; below",
     "the 835's allowed amount (the charge of $156.66 less its contractual reduction (CO-45) of $118.29)")])
def test_d2_a_bundling_denial_with_the_allowed_amount_reported_is_listed(tmp_path, kind, cas, words, drawer):
    """99213-25 priced at $38.37 by the payer and paid nothing, CO-97 taking the whole charge (or the allowed part beside
    the contractual reduction): the visit's bundling denial, listed for the appeal (significant, separately identifiable).
    The answer itself prices the visit, by its reduction (CO-45; the check of 11 Dec 2026) or by the allowed amount it names
    (AMT*B6; the read of every item, 24 Dec 2026: this was sized at the payer's usual $76.15 for the visit): reversing the
    denial pays $38.37, so the item is worth that. The list and the drawer say how a person finds the figure on the
    remittance; with no CO-45 on it, "the charge less a reduction of $0.00" was no such sum."""
    from remitwatch import story
    s = _bundled(tmp_path, kind, cas)
    Detector(s, run_id="t", today="2026-11-24").run()
    got = _em_items(s)
    assert [(r["signal"], r["status"], r["work_state"]) for r in got] == [("EM_BUNDLED_MOD25", "open", "work_now")]
    assert got[0]["expected_cents"] == got[0]["shortfall_cents"] == 3837
    [f] = s.query("SELECT finding_id, evidence FROM findings WHERE patient_control_number=? AND procedure_code='99213'", (VISIT,))
    assert words in json.loads(f["evidence"])["basis"], f["evidence"]
    step = story.next_step(s.conn, f["finding_id"], today="2026-11-24")
    assert (step["expected_cents"], step["expected_basis"]) == (3837, drawer), step["expected_basis"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("cas", ["CAS*CO*45*118.29~CAS*PR*1*38.37~",           # the allowed amount on the deductible
                                 "CAS*CO*45*118.29~CAS*OA*23*38.37~",           # a second payer applying the first's answer
                                 "CAS*CO*18*156.66~",                           # an exact duplicate: the duplicate rule's
                                 "CAS*CO*45*128.29~CAS*CO*97*10.00~"])          # a reason short of the allowed amount
def test_d2_control_lines_the_payer_priced_for_another_reason_are_not_this_denial(tmp_path, kind, cas):
    """Guards: the allowed amount on the patient (no denial), a second payer's OA-23 (no reason of its own), a duplicate
    (its own rule reads the payments of the service) and a denial reason that does not take what the payer allowed: no
    new bundling item."""
    s = _bundled(tmp_path, kind, cas)
    Detector(s, run_id="t", today="2026-11-24").run()
    assert not [r for r in _em_items(s) if r["signal"] == "EM_BUNDLED_MOD25"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_d2_a_persons_decision_on_the_listed_bundling_denial_stands(tmp_path, kind):
    """A person decides the listed bundling denial (lost: the visit note shows no separate visit); the next run never
    reopens it."""
    s = _bundled(tmp_path, kind, "CAS*CO*97*156.66~")
    Detector(s, run_id="t1", today="2026-11-24").run()
    got = s.query("SELECT finding_id FROM findings WHERE patient_control_number=? AND signal='EM_BUNDLED_MOD25' AND status='open'", (VISIT,))
    assert len(got) == 1
    apply_status(s.conn, got[0]["finding_id"], "lost", "the visit note shows no separate visit", actor="biller")
    s.conn.commit()
    Detector(s, run_id="t2", today="2026-11-25").run()
    assert [r["status"] for r in _em_items(s) if r["signal"] == "EM_BUNDLED_MOD25"] == ["lost"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_d2_control_a_visit_paid_on_its_line_is_no_denial(tmp_path, kind):
    """Guard: the visit paid at the allowed amount (nothing denied): no item."""
    s = _bundled(tmp_path, kind, "CAS*CO*45*118.29~", em_paid=True)
    Detector(s, run_id="t", today="2026-11-24").run()
    assert not [r for r in _em_items(s) if r["signal"] == "EM_BUNDLED_MOD25"]
    s.close()


# ============================================================================================================ E1
# A denial only EMA saw, from the visit's first payer, while the only remittance on file for the line is the second payer's
# (processed as secondary, CLP02 2: nothing paid, OA-23 for the first payer's decision). The EMA denial rule counted any
# 835 line of the bill (or of the patient), date and code as the denial's own remittance, so the first payer's denial was
# never listed; and no 835 rule lists a second payer's OA-23 either (sample DE11: a visit with 24 and 57 the first payer
# denied in EMA, the second payer's 835 on file).
from remitwatch import ema_checks as ec, ema_ledger as el, ema_reports as er  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests import ema_fixtures as F, test_ema_wiring as TW  # noqa: E402

P = F.PAYERS
LINK = F.link_no(2)


@pytest.fixture
def ema_env(monkeypatch):
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    monkeypatch.setenv("REMITWATCH_EMA_STRICT", "1")
    for k in ("VERCEL", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_CLAIM_URL", "REMITWATCH_EMA_PAYER_ALIASES",
              "REMITWATCH_EMA_LEDGER", "REMITWATCH_EMA_REPORT_KEEP", "REMITWATCH_EMA_CLOSES"):
        monkeypatch.delenv(k, raising=False)
    ec._LAST_POST.clear()


def _ema_world(tmp_path, kind: str):
    s = _store(tmp_path, kind)
    er.ensure_schema(s.conn)
    s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (TW.SALT_HEX,))
    s.conn.commit()
    return s, el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))


def _second_answer(s, svc: dt.date, *, status: str = "2", paid: float = 0.0, reasons=(("OA", "23", 150),),
                   payer: str = "BLUE CROSS TEST") -> None:
    """The second payer's 835 for the visit's 99213 (EMA claim 2's claim id, paid three weeks after the visit), and the
    claim id tied to EMA claim 2 (the A/R's pairs)."""
    on = (svc + dt.timedelta(days=21)).isoformat()
    TW.remit(s, trace="SECOND-1", paid_on=on, status=status, payer=payer,
             claims=[{"pcn": F.claim_id(2), "last": "SAMPLE", "first": "BRAVO", "lines": [(svc.isoformat(), "99213", 150, paid, list(reasons))]}])
    s.conn.execute("INSERT INTO ema_claim_links (claim_id, link, bill, first_seen, last_seen) VALUES (?,?,?,?,?)",
                   (F.claim_id(2), LINK, F.bill_id(2), on, on))
    s.conn.commit()


def _first_denial(svc: dt.date, *, payer: str = P["medicare"], reason: str = "CO-97", amount: float = 150, extra=()) -> list[dict]:
    """EMA claim 2: the visit's 99213 (first payer Medicare, second Blue Cross), answered in EMA by `payer` 39 days after:
    its $0 answer under its paper check, with its denial reason posted that day."""
    kw = dict(patient=1, svc=svc, primary=P["medicare"], secondary=P["bcbs"])
    on = svc + dt.timedelta(days=39)
    return [TW.charge(LINK, payer=P["medicare"], **kw), TW.pay(LINK, "FIRST-PAPER-1", 0, posted=on, payer=payer, **kw),
            TW.adj(LINK, reason, amount, posted=on, payer=payer, **kw)] + list(extra)


def _load(s, lg, tmp_path, svc: dt.date, rows: list[dict], ar_rows=None) -> None:
    """EMA's reports of the visit (and a later charge of another patient that carries Production's date 60 days on)."""
    later = TW.charge(F.link_no(99), cpt="99212", patient=3, svc=svc + dt.timedelta(days=18), posted=svc + dt.timedelta(days=60),
                      status="Payment Pending")
    TW.load(s, lg, tmp_path, rows + [later], ar_rows)
    ec.classify_checks(s.conn)


def _c5(s, svc: dt.date) -> list[dict]:
    today = (svc + dt.timedelta(days=62)).isoformat()
    return [i for i in ec.ema_denials(s.conn, today=today) if i["key_parts"][0] == LINK]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("svc", [dt.date(2026, 3, 2), dt.date(2024, 2, 29), dt.date(2025, 12, 31)])
@pytest.mark.parametrize("shape", ["reason", "ar_denied"])
def test_e1_the_first_payers_ema_denial_beside_only_the_second_payers_835_is_listed(tmp_path, kind, svc, shape, ema_env):
    """The first payer's denial in EMA (its CO-97 posted with its $0 answer; or, as in the sample, the A/R's Denied row
    with the denial's amount and no reason posted); the only 835 for the line is the second payer's, processed as
    secondary with nothing paid (OA-23): the denial is EMA's to show, and it is listed, the first payer's. (A leap day and
    a year end as the visit: EMA's readers take no posting dated after today.)"""
    s, lg = _ema_world(tmp_path, kind)
    try:
        _second_answer(s, svc)
        if shape == "reason":
            _load(s, lg, tmp_path, svc, _first_denial(svc))
        else:
            kw = dict(patient=1, svc=svc, primary=P["medicare"], secondary=P["bcbs"])
            ar = [F.ar_row(claim=F.claim_id(2), link=LINK, status="Denied", denial=150, current=150, svc=svc, patient=1,
                           primary=P["medicare"], secondary=P["bcbs"])]
            _load(s, lg, tmp_path, svc, [TW.charge(LINK, payer=P["medicare"], status="Denied", **kw)], ar_rows=ar)
        got = _c5(s, svc)
        assert len(got) == 1, got
        assert got[0]["signal"] == "EMA_DENIED" and got[0]["claim"]["payer_group"] == er.payer_group_of(s.conn, P["medicare"])[0]
    finally:
        lg.close()
        s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["first_payers_835", "first_payers_own_835_as_secondary", "second_payers_own_denial",
                                  "second_payers_own_denial_after_the_first_paid", "a_later_payers_denial_under_another_name",
                                  "paid_since", "reversed", "nets_to_zero"])
def test_e1_control_a_denial_the_835_on_file_answers_or_paid_since_is_not_listed(tmp_path, kind, case, ema_env):
    """Guards: the 835 on file is a payer's answer as primary (CLP02 1: the 835 decides, as before); the first payer's own
    835 on file, though it processed the claim as secondary (CO-22); EMA's denial is the second payer's own, and its 835 is
    on file (with nothing paid by the first payer, and after the first payer paid its share); a later payer's denial under
    a name the 835's payer is not (only the first payer's own denial is EMA's to show); the second payer paid the line
    since (EMA posted its payment after the denial); the first payer's denial reversed in EMA; a denial that nets to $0."""
    svc = dt.date(2026, 3, 2)
    s, lg = _ema_world(tmp_path, kind)
    try:
        later = svc + dt.timedelta(days=45)
        kw = dict(patient=1, svc=svc, primary=P["medicare"], secondary=P["bcbs"])
        if case == "first_payers_835":
            _second_answer(s, svc, status="1", reasons=(("CO", "97", 150),), payer="MEDICARE TEST REGION")
            rows = _first_denial(svc)
        elif case == "first_payers_own_835_as_secondary":
            _second_answer(s, svc, reasons=(("CO", "22", 150),), payer="MEDICARE TEST REGION")
            rows = _first_denial(svc)
        elif case == "second_payers_own_denial":
            _second_answer(s, svc, reasons=(("CO", "197", 150),))
            rows = _first_denial(svc, payer=P["bcbs"], reason="CO-197")
        elif case == "second_payers_own_denial_after_the_first_paid":
            _second_answer(s, svc, reasons=(("CO", "197", 70),))
            paid = svc + dt.timedelta(days=20)
            rows = _first_denial(svc, payer=P["bcbs"], reason="CO-197", amount=70, extra=[
                TW.pay(LINK, "FIRST-PAPER-0", 80, posted=paid, payer=P["medicare"], **kw)])
        elif case == "a_later_payers_denial_under_another_name":
            _second_answer(s, svc, reasons=(("CO", "197", 70),))
            paid = svc + dt.timedelta(days=20)
            rows = _first_denial(svc, payer=P["commercial"], reason="CO-197", amount=70, extra=[
                TW.pay(LINK, "FIRST-PAPER-0", 80, posted=paid, payer=P["medicare"], **kw)])
        elif case == "paid_since":
            _second_answer(s, svc, paid=100.0, reasons=(("OA", "23", 50),))
            rows = _first_denial(svc, extra=[TW.pay(LINK, "SECOND-1", 100, posted=later, payer=P["bcbs"], **kw)])
        elif case == "reversed":
            _second_answer(s, svc)
            rows = _first_denial(svc, extra=[TW.adj(LINK, "CO-97", -150, posted=later, payer=P["medicare"], **kw)])
        else:
            _second_answer(s, svc)
            rows = _first_denial(svc, amount=0)
        _load(s, lg, tmp_path, svc, rows)
        assert _c5(s, svc) == []
    finally:
        lg.close()
        s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_e1_listed_on_the_billers_list_and_a_persons_decision_stands(tmp_path, kind, ema_env):
    """The detection run lists the first payer's denial on the billers' list (an EMA_DENIED item, work now); a person
    decides it (lost: the first payer's denial upheld), and the next run never reopens it."""
    svc = dt.date(2026, 3, 2)
    s, lg = _ema_world(tmp_path, kind)
    try:
        _second_answer(s, svc)
        TW.denial_world(s, lg, tmp_path, _first_denial(svc))
        TW.run(s, today="2026-05-03")
        got = s.query("SELECT finding_id, status, work_state FROM findings WHERE signal='EMA_DENIED' AND ema_link=? AND COALESCE(stale,0)=0",
                      (LINK,))
        assert [(r["status"], r["work_state"]) for r in got] == [("open", "work_now")], got
        apply_status(s.conn, got[0]["finding_id"], "lost", "the first payer's denial was upheld", actor="biller")
        s.conn.commit()
        TW.run(s, today="2026-05-04")
        again = s.query("SELECT status FROM findings WHERE signal='EMA_DENIED' AND ema_link=? AND COALESCE(stale,0)=0", (LINK,))
        assert [r["status"] for r in again] == ["lost"]
    finally:
        lg.close()
        s.close()


# ============================================================================================================ E2 and N1
# A line EMA shows open with insurance, nothing paid on it, no reason posted and nothing on the patient, long after the
# visit's payer answered, with no remittance on file: E2, the payer paid the claim's other lines and nothing at all was
# posted on this one (sample DE7: a biopsy beside a paid shave and visit); N1, the payer's own answer of the line (its
# write-down under its check) left the rest open, nothing paid (sample NE7: a new patient visit of a Medicaid plan). The
# answered rule calls the claim answered and the EMA denial rule read only lines with a denial reason or the A/R's Denied
# row: no rule listed the money.
LINK_E2, LINK_N1 = F.link_no(3), F.link_no(4)


def _e2_rows(svc: dt.date, *, answered: int = 30, charged: dt.date | None = None, biopsy: float = 152.86,
             status: str = "Payment Pending", extra=()) -> list[dict]:
    """EMA claim 3, one visit of patient 2 (first payer Testcare): the payer paid the visit (99214) and the shave (11312)
    `answered` days after it, with its write-downs; nothing at all is posted on the biopsy (11102)."""
    kw = dict(patient=2, svc=svc, primary=P["commercial"], status=status)
    on = svc + dt.timedelta(days=answered)
    rows = [TW.charge(LINK_E2, cpt="99214", amount=223.65, payer=P["commercial"], **kw),
            TW.charge(LINK_E2, cpt="11312", amount=242.80, payer=P["commercial"], **kw),
            TW.charge(LINK_E2, cpt="11102", amount=biopsy, payer=P["commercial"], posted=charged, **kw),
            TW.pay(LINK_E2, "PAPER-E2", 80.02, cpt="99214", posted=on, payer=P["commercial"], **kw),
            TW.adj(LINK_E2, "CO-45", 108.63, cpt="99214", posted=on, contractual=True, payer=P["commercial"], **kw),
            TW.pay(LINK_E2, "PAPER-E2", 124.87, cpt="11312", posted=on, payer=P["commercial"], **kw),
            TW.adj(LINK_E2, "CO-45", 117.93, cpt="11312", posted=on, contractual=True, payer=P["commercial"], **kw)]
    return rows + list(extra)


def _n1_rows(svc: dt.date, *, answered: int = 40, by: str = P["optum"], extra=()) -> list[dict]:
    """EMA claim 4, a new patient visit of patient 0 (99204, first payer Optum): the payer's $0 answer under its check with
    its write-down (CO-45) `answered` days after the visit; nothing paid, $84.20 left open with insurance."""
    kw = dict(patient=0, svc=svc, primary=P["optum"], status="Payment Pending")
    on = svc + dt.timedelta(days=answered)
    return [TW.charge(LINK_N1, cpt="99204", amount=293.16, payer=P["optum"], **kw),
            TW.pay(LINK_N1, "PAPER-N1", 0, cpt="99204", posted=on, payer=by, **kw),
            TW.adj(LINK_N1, "CO-45", 208.96, cpt="99204", posted=on, contractual=True, payer=by, **kw)] + list(extra)


def _unpaid(s, link: int, today: dt.date) -> list[dict]:
    return [i for i in ec.ema_denials(s.conn, today=today.isoformat()) if i["key_parts"][0] == link]


def _n1_taken_back(svc: dt.date) -> list[dict]:
    """N1 paid and taken back: the payer paid the visit's $84.20 with its write-down 40 days after the visit, then took the
    payment back 20 days later; nothing paid since."""
    kw = dict(patient=0, svc=svc, primary=P["optum"], status="Payment Pending")
    return _n1_rows(svc, extra=[TW.pay(LINK_N1, "PAPER-N1", 84.20, cpt="99204", posted=svc + dt.timedelta(days=40), payer=P["optum"], **kw),
                                TW.pay(LINK_N1, "PAPER-N1C", -84.20, cpt="99204", posted=svc + dt.timedelta(days=60), payer=P["optum"], **kw)])


# shape -> (EMA claim, the rows, what the line holds open, the day of the payer's answer after the visit, today after the
# visit, the line's reason on the item, the title's words)
SHAPES = {
    "E2": (LINK_E2, lambda svc: _e2_rows(svc), 15286, 30, 120, ec.NOTHING_PAID, "the payer answered the visit and paid nothing"),
    "E2_denied": (LINK_E2, lambda svc: _e2_rows(svc, status="Denied"), 15286, 30, 40, ec.NOTHING_PAID,
                  "the payer answered the visit and paid nothing"),
    "N1": (LINK_N1, lambda svc: _n1_rows(svc), 8420, 40, 130, ec.NOTHING_PAID, "the payer answered the visit and paid nothing"),
    "N1_taken_back": (LINK_N1, _n1_taken_back, 8420, 60, 150, ec.TAKEN_BACK, "the payer took its payment back and has not paid again"),
}


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("svc", [dt.date(2026, 3, 2), dt.date(2024, 2, 29), dt.date(2025, 12, 31)])
@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_e2_n1_a_line_left_unpaid_after_the_payer_answered_is_listed(tmp_path, kind, svc, shape, ema_env):
    """E2: the biopsy, nothing posted, the payer's payment of the visit's other lines 90 days old (or, EMA showing the
    line Denied with no reason posted, 10 days old: no wait); N1: the visit, the payer's write-down 90 days old and
    nothing paid, or its payment taken back 90 days ago and nothing paid since. Each is listed (an EMA_DENIED item, no
    remittance on file), sized at no more than the line still holds open, and says what happened. (A leap day and a year
    end as the visit.)"""
    link, rows, bal, answered, after, reason, words = SHAPES[shape]
    s, lg = _ema_world(tmp_path, kind)
    try:
        _load(s, lg, tmp_path, svc, rows(svc))
        got = _unpaid(s, link, svc + dt.timedelta(days=after))
        assert len(got) == 1, got
        it = got[0]
        assert it["signal"] == "EMA_DENIED" and it["title"].startswith(f"Not paid in EMA ({words}"), it["title"]
        assert [x[0] for x in it["evidence"]["lines"]] == (["11102"] if link == LINK_E2 else ["99204"])
        assert it["evidence"]["lines"][0][3] == reason
        assert 0 < it["expected_cents"] <= bal
        assert it["evidence"]["first_denial_posted"] == (svc + dt.timedelta(days=answered)).isoformat()
    finally:
        lg.close()
        s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["answered_recently", "an_835_on_file", "the_visits_835_without_the_line", "the_patients_share",
                                  "charged_after_the_answer", "paid_since", "under_a_dollar", "settled_in_ema",
                                  "rejected_before_the_payer", "the_payment_taken_back", "n1_answered_recently",
                                  "n1_another_payers_write_down", "n1_paid_since", "n1_taken_back_recently", "n1_taken_back_and_paid_again",
                                  "n1_another_payers_payment_taken_back"])
def test_e2_n1_control_a_line_answered_paid_moved_or_too_recent_is_not_listed(tmp_path, kind, case, ema_env):
    """Guards: the payer's answer under UNPAID_WAIT_DAYS old (EMA may still post the rest); the visit's 835 on file (it
    decides), with the line or without it (EMA's postings of the other lines are that 835's payment); the patient paid part
    of the line (the payer's answer went to the patient); the line charged after the payer answered the others (a late
    charge the payer has not seen); the payer paid the line since; under $1 open; the claim settled in EMA; rejected before
    it reached the payer (its own rule's); the payer took its payment of the other lines back (no answer of the biopsy
    stands: those lines are their own N1 story). N1: answered recently; the write-down posted by another payer than the
    first; paid since; taken back recently; taken back and paid again; another payer's payment taken back (not the first
    payer's answer)."""
    svc = dt.date(2026, 3, 2)
    s, lg = _ema_world(tmp_path, kind)
    try:
        kw = dict(patient=2, svc=svc, primary=P["commercial"], status="Payment Pending")
        today, link = svc + dt.timedelta(days=120), LINK_E2
        if case == "answered_recently":
            rows, today = _e2_rows(svc), svc + dt.timedelta(days=30 + 45)
        elif case == "an_835_on_file":
            TW.remit(s, trace="E2-835", paid_on=(svc + dt.timedelta(days=28)).isoformat(), claims=[{
                "pcn": F.claim_id(3), "lines": [(svc.isoformat(), "99214", 223.65, 80.02, [("CO", "45", 108.63)]),
                                                (svc.isoformat(), "11312", 242.80, 124.87, [("CO", "45", 117.93)]),
                                                (svc.isoformat(), "11102", 152.86, 0, [("CO", "97", 152.86)])]}])
            on = (svc + dt.timedelta(days=28)).isoformat()
            s.conn.execute("INSERT INTO ema_claim_links (claim_id, link, bill, first_seen, last_seen) VALUES (?,?,?,?,?)",
                           (F.claim_id(3), LINK_E2, F.bill_id(3), on, on))
            s.conn.commit()
            rows = _e2_rows(svc)
        elif case == "the_visits_835_without_the_line":
            on = (svc + dt.timedelta(days=30)).isoformat()
            TW.remit(s, trace="PAPER-E2", paid_on=on, payer="TESTCARE HEALTH", claims=[{
                "pcn": F.claim_id(3), "lines": [(svc.isoformat(), "99214", 223.65, 80.02, [("CO", "45", 108.63)]),
                                                (svc.isoformat(), "11312", 242.80, 124.87, [("CO", "45", 117.93)])]}])
            s.conn.execute("INSERT INTO ema_claim_links (claim_id, link, bill, first_seen, last_seen) VALUES (?,?,?,?,?)",
                           (F.claim_id(3), LINK_E2, F.bill_id(3), on, on))
            s.conn.commit()
            rows = _e2_rows(svc)
        elif case == "the_patients_share":
            rows = _e2_rows(svc, extra=[F.production_row(payer="Patient", link=None, cpt="11102", patient=2, svc=svc,
                                                         posted=svc + dt.timedelta(days=50), pat_paid=20)])
        elif case == "charged_after_the_answer":
            rows = _e2_rows(svc, charged=svc + dt.timedelta(days=40))
        elif case == "paid_since":
            rows = _e2_rows(svc, extra=[TW.pay(LINK_E2, "PAPER-E2B", 70, cpt="11102", posted=svc + dt.timedelta(days=95),
                                               payer=P["commercial"], **kw)])
        elif case == "under_a_dollar":
            rows = _e2_rows(svc, biopsy=0.90)
        elif case == "settled_in_ema":
            rows = _e2_rows(svc, status="Resolved/Other")
        elif case == "rejected_before_the_payer":
            rows = _e2_rows(svc, status="Rejected")
        elif case == "the_payment_taken_back":
            back = svc + dt.timedelta(days=50)
            rows = _e2_rows(svc, extra=[TW.pay(LINK_E2, "PAPER-E2", -80.02, cpt="99214", posted=back, payer=P["commercial"], **kw),
                                        TW.pay(LINK_E2, "PAPER-E2", -124.87, cpt="11312", posted=back, payer=P["commercial"], **kw)])
            _load(s, lg, tmp_path, svc, rows)
            got = _unpaid(s, link, today)
            assert "11102" not in [x[0] for i in got for x in i["evidence"]["lines"]]
            assert sorted(x[0] for i in got for x in i["evidence"]["lines"]) == ["11312", "99214"]
            assert {x[3] for i in got for x in i["evidence"]["lines"]} == {ec.TAKEN_BACK}
            return
        else:
            link, today = LINK_N1, svc + dt.timedelta(days=40 + 90)
            nkw = dict(patient=0, svc=svc, primary=P["optum"], status="Payment Pending")
            if case == "n1_answered_recently":
                rows, today = _n1_rows(svc), svc + dt.timedelta(days=40 + 30)
            elif case == "n1_another_payers_write_down":
                rows = _n1_rows(svc, by=P["bcbs"])
            elif case == "n1_paid_since":
                rows = _n1_rows(svc, extra=[TW.pay(LINK_N1, "PAPER-N1B", 84.20, cpt="99204", posted=svc + dt.timedelta(days=100),
                                                   payer=P["optum"], **nkw)])
            elif case == "n1_taken_back_recently":
                rows, today = _n1_taken_back(svc), svc + dt.timedelta(days=60 + 30)
            elif case == "n1_another_payers_payment_taken_back":
                rows = _n1_rows(svc, extra=[TW.pay(LINK_N1, "PAPER-N1E", 30, cpt="99204", posted=svc + dt.timedelta(days=45), payer=P["bcbs"], **nkw),
                                            TW.pay(LINK_N1, "PAPER-N1F", -30, cpt="99204", posted=svc + dt.timedelta(days=50), payer=P["bcbs"], **nkw)])
            else:
                rows = _n1_taken_back(svc) + [TW.pay(LINK_N1, "PAPER-N1D", 84.20, cpt="99204", posted=svc + dt.timedelta(days=90),
                                                     payer=P["optum"], **nkw)]
                today = svc + dt.timedelta(days=200)
        _load(s, lg, tmp_path, svc, rows)
        assert _unpaid(s, link, today) == []
    finally:
        lg.close()
        s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_e2_listed_on_the_billers_list_and_a_persons_decision_stands(tmp_path, kind, ema_env):
    """The detection run lists the biopsy left unpaid on the billers' list (work now); a person decides it (written off:
    the payer's bundling edit upheld on the portal's EOB), and the next run never reopens it."""
    svc = dt.date(2026, 3, 2)
    s, lg = _ema_world(tmp_path, kind)
    try:
        _load(s, lg, tmp_path, svc, _e2_rows(svc))
        TW.run(s, today="2026-07-01")
        got = s.query("SELECT finding_id, status, work_state FROM findings WHERE signal='EMA_DENIED' AND ema_link=? AND COALESCE(stale,0)=0",
                      (LINK_E2,))
        assert [(r["status"], r["work_state"]) for r in got] == [("open", "work_now")], got
        apply_status(s.conn, got[0]["finding_id"], "lost", "the payer's bundling edit was upheld", actor="biller")
        s.conn.commit()
        TW.run(s, today="2026-07-02")
        again = s.query("SELECT status FROM findings WHERE signal='EMA_DENIED' AND ema_link=? AND COALESCE(stale,0)=0", (LINK_E2,))
        assert [r["status"] for r in again] == ["lost"]
    finally:
        lg.close()
        s.close()
