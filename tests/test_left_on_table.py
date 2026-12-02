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

Every claim, member number, amount and date here is invented (tests/test_remitwatch.remit, tests/test_features.svc).
Each test runs on the server's store file and on the compact in-memory store the serverless cycle builds and analyses.
"""
from __future__ import annotations

import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.actions import apply_status  # noqa: E402
from remitwatch.detect import Detector  # noqa: E402
from remitwatch.x12_837 import DDL as DDL_837  # noqa: E402
from tests.test_features import NPI, claim, svc  # noqa: E402
from tests.test_listed_once import KINDS, _add, _store  # noqa: E402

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


def _visit(tmp_path, kind: str, dos: str, *, billed: int, second_paid: bool = False, sends: int = 1):
    """The baseline, the bill's claim file (`billed` shave lines; `sends` sends of it), the payer's duplicate denial of one
    line on an answer of its own, then its payment of the other line on a second answer a week later. `second_paid`: the
    payer pays the denied lesion too, on the practice's corrected claim, a month later."""
    s = _store(tmp_path, kind)
    _add(s, tmp_path, _usual(dos), pay_date=dos)
    for n in range(sends):
        _send(s, dos, billed, key=f"s{n + 1}", day=_day(dos, 2 + 9 * n, iso=True))
    _add(s, tmp_path, [_answer(False, dos)], pay_date=_day(dos, 17))
    _add(s, tmp_path, [_answer(True, dos)], pay_date=_day(dos, 24))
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
    corrected claim with a distinguishing modifier. (A leap day and a year end as the visit.)"""
    s = _visit(tmp_path, kind, dos, billed=2)
    _run(s, dos)
    got = _dups(s)
    assert len(got) == 1 and got[0]["status"] == "open" and got[0]["shortfall_cents"] == 6000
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
        assert got == [] and logged[-1]["rule"] == "detect:no_longer_raised"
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
def test_d1_control_one_lesion_billed_and_its_copy_denied_is_not_listed(tmp_path, kind):
    """Guard: the claim file billed the shave once; the payer denied a copy of the line as a duplicate and paid the line:
    nothing is unpaid, and no denial is listed (the paid line covers the copy, as before)."""
    s = _visit(tmp_path, kind, "20260914", billed=1)
    _run(s, "20260914")
    assert not [r for r in _dups(s) if r["status"] == "open"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_d1_control_the_bill_sent_twice_with_one_lesion_is_one_lesion(tmp_path, kind):
    """Guard: the bill went out twice, each send billing the shave once (a resend, not a second lesion): the largest single
    send is what was billed, never the sum of the sends, so the paid line covers the denied copy."""
    s = _visit(tmp_path, kind, "20260914", billed=1, sends=2)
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
@pytest.mark.parametrize("cas", ["CAS*CO*97*156.66~", "CAS*CO*45*118.29~CAS*CO*97*38.37~"])
def test_d2_a_bundling_denial_with_the_allowed_amount_reported_is_listed(tmp_path, kind, cas):
    """99213-25 priced at $38.37 by the payer and paid nothing, CO-97 taking the whole charge (or the allowed part beside
    the contractual reduction): the visit's bundling denial, listed for the appeal (significant, separately identifiable),
    sized at the payer's usual rate for the visit."""
    s = _bundled(tmp_path, kind, cas)
    Detector(s, run_id="t", today="2026-11-24").run()
    got = _em_items(s)
    assert [(r["signal"], r["status"], r["work_state"]) for r in got] == [("EM_BUNDLED_MOD25", "open", "work_now")]
    assert got[0]["expected_cents"] == 7615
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
