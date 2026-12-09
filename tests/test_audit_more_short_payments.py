"""
Money on the table: the weekly self-audit's short-payment rule (selfcheck._cov_short_pay) reads three more things about a
line as detection reads them, so it never counts as money on no list a line detection rightly leaves alone:

- SP3, the place of service. A service in a facility setting (a hospital, a surgery center, a telehealth visit: codes.
  FACILITY_POS) is paid the payer's lower facility rate. The audit read no place of service and held such a line to the
  payer's office rate. It now reads the place of service as detection does (the remittance's CLP08, else the claim id's
  latest 837: a correction first, then the newest file) and keys the payer's rates by setting. A facility line with no
  facility rate of its own is counted apart, never a line in the gap.

Invented data only: made-up claim ids (ZZ00T....), payers, plans and amounts (tests/test_selfcheck.py's builders). Every
test runs on the server's file store, the compact store of the serverless host and that store's image opened again (the
fixture `kind`).
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import selfcheck as sc  # noqa: E402
from tests.test_audit_money_rules import (OTHER, SP_PAID, SP_SVC, SP_TODAY, TC, _env, audit, gaps, kind, plus,  # noqa: E402,F401
                                          usual)
from tests.test_selfcheck import remit  # noqa: E402

OTHER_PAYER = dict(payer=OTHER["payer"], payer_id=OTHER["payer_id"])


# ------------------------------------------------------------------------------------------------------------ the world
def _visit(c, n: int, code: str, paid: float, *, pos: str | None = None, charge: float = 150, svc: str = SP_SVC,
           paid_on: str = SP_PAID, payer: dict | None = None, group: str | None = None, adj: list | None = None) -> str:
    """One paid one-unit line of bill ZZ00T<n>, seen on `svc` and allowed what it paid (the rest contractual unless `adj`
    says otherwise): its claim's place of service (CLP08) and employer group (REF*1L) as given."""
    adj = [("CO", "45", round(charge - paid, 2))] if adj is None else adj
    lk = remit(c, paid_on, f"ZZ00T{n:04d}C001", [(code, charge, paid, adj, svc)], **(payer or {}))[0]
    if pos or group:
        c.execute("UPDATE claims SET facility_type_code = ?, group_number = ? WHERE claim_key = (SELECT claim_key FROM lines "
                  "WHERE line_key = ?)", (pos, group, lk))
        c.commit()
    return lk


def _rate(c, code: str, paid: float, n: int, *, start: int, pos: str | None = None, svc: str = "2026-02-01",
          paid_on: str = "2026-02-05", **kw) -> None:
    """The payer's rate for a code in a setting: n lines allowed `paid`, before the lines judged."""
    for i in range(n):
        _visit(c, start + i, code, paid, pos=pos, svc=svc, paid_on=paid_on, **kw)


def _sent_at(c, n: int, pos: str, *, freq: str = "1", made: str = "2026-04-02") -> None:
    """An 837 for bill ZZ00T<n>'s claim id that names a place of service (a correction when `freq` is 7)."""
    from remitwatch import x12_837
    x12_837.ensure_schema(c)
    k = c.execute("SELECT COUNT(*) FROM claims_837").fetchone()[0]
    c.execute("""INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, place_of_service,
                 payer_name, payer_id) VALUES (?,?,?,?,?,?,?)""", (f"K837-{k:04d}", f"ZZ00T{n:04d}C001", made, freq, pos,
                                                                  "TESTCARE HEALTH", "TC001"))
    c.commit()


def _short(kind, today: str = SP_TODAY) -> tuple[dict, list, str]:
    """The short payments row of an audit run now, its gap lines (key, cents) and its words."""
    kind.reopen()
    r = audit(kind.conn, today)["rows"]["short_payments"]
    lines = sorted((x["key"], x["cents"]) for x in gaps(kind.conn, "short_payments"))
    words = " ".join(next(x for x in sc.money_table(kind.conn, today)["latest"]["rows"] if x["key"] == "short_payments")["notes"])
    return r, lines, words


def _key(n: int, code: str, svc: str = SP_SVC) -> str:
    return f"ZZ00T{n:04d}|{svc}|{code}"


# ============================================================================== SP3: the place of service
FACILITY_CASES = {
    # case: (code, the payer's office rate on sixty lines, what four lines in the setting were allowed, the place of service)
    "hospital_outpatient": ("11102", 100, 70, "22"),
    "telehealth": ("99213", 90, 80, "02"),
}


@pytest.mark.parametrize("case", sorted(FACILITY_CASES))
def test_a_facility_line_with_no_facility_rate_of_its_own_is_counted_apart_never_a_gap(kind, case):
    """Sixty office visits (place of service 11) allowed the payer's office rate, and four in a facility setting (a
    hospital outpatient department, 22, or a telehealth visit, 02) allowed less: the payer's facility rate, which
    Medicare and the contracts that follow it pay a facility setting. Four lines are too few for a facility rate of the
    payer's own, so nothing proves them short: detection makes no item (usual_rate: the office figure is good enough to
    size a denial, never to call a line underpaid). The audit held them to the office rate and counted each short. They
    are counted apart now, with what they fall below the office rate (the most they could be short), never a gap."""
    c = kind.conn
    code, office, fac, pos = FACILITY_CASES[case]
    _rate(c, code, office, 60, start=400, pos="11")
    for n in range(31, 35):
        _visit(c, n, code, fac, pos=pos)
    r, lines, words = _short(kind)
    assert (r["gap_n"], r["gap_cents"], lines) == (0, 0, []), lines
    assert (r.get("no_facility_rate_n"), r.get("no_facility_rate_cents")) == (4, 4 * (office - fac) * 100), r
    assert (f"4 lines in a facility setting whose payer has no facility rate of its own on file: up to "
            f"${4 * (office - fac)} below its office rate") in words, words
    assert "not counted" in words


def test_a_facility_line_is_held_to_the_payers_facility_rate_and_an_office_line_to_its_office_rate(kind):
    """The payer's facility rate for 11102 is $70 (twenty-five lines in a hospital outpatient department) and its office
    rate $100 (sixty office lines). A facility line allowed $70 is paid in full; one allowed $50 is $20 short of the
    facility rate, never $50 short of the office rate; an office line allowed $78 is $22 short of the office rate. (The
    audit pooled the settings: the facility amount on a tenth of the lines read as another schedule of the payer's, and
    the facility line at $50 was counted $50 short.)"""
    c = kind.conn
    _rate(c, "11102", 100, 60, start=400, pos="11")
    _rate(c, "11102", 70, 25, start=500, pos="22")
    _visit(c, 31, "11102", 70, pos="22")
    _visit(c, 32, "11102", 50, pos="22")
    _visit(c, 33, "11102", 78, pos="11")
    r, lines, _w = _short(kind)
    assert lines == [(_key(32, "11102"), 2000), (_key(33, "11102"), 2200)], lines
    assert (r["gap_n"], r["gap_cents"]) == (2, 4200) and not r.get("no_facility_rate_n")


def test_the_place_of_service_is_the_remittances_else_the_latest_837s(kind):
    """A remittance that names no place of service (CLP08) leaves it to the claim id's latest 837, as detection reads it
    (_fill_setting): a correction (frequency 7) over the claim first sent whatever their dates, then the newest file. The
    office rate is $100 on sixty lines, and five lines were allowed $70, the payer's facility amount:
    - bill 31: no CLP08, its 837 says 22: a facility line with no facility rate of its own, counted apart;
    - bill 32: no CLP08, its 837 said 22 and its correction, sent before that file, says 11: an office line, $30 short;
    - bill 33: no CLP08, an 837 said 11 and a newer one says 22: a facility line, counted apart;
    - bill 34: CLP08 says 11 and its 837 says 22: the remittance's own place of service stands, $30 short;
    - bill 35: no CLP08 and no 837: an office line, as before, $30 short;
    - bill 36: no CLP08, its 837 says 22 and its correction names no place of service: the 837 that names one, 22;
    - bill 37: no CLP08, two 837s made the same day, neither a correction, say 11 and 22: the one detection reads (the
      higher store key), 22."""
    c = kind.conn
    _rate(c, "11102", 100, 60, start=400, pos="11")
    for n in range(31, 38):
        _visit(c, n, "11102", 70, pos="11" if n == 34 else None)
    _sent_at(c, 31, "22")
    _sent_at(c, 32, "22", made="2026-04-05")
    _sent_at(c, 32, "11", freq="7", made="2026-04-03")
    _sent_at(c, 33, "11", made="2026-04-02")
    _sent_at(c, 33, "22", made="2026-04-05")
    _sent_at(c, 34, "22")
    _sent_at(c, 36, "22", made="2026-04-02")
    _sent_at(c, 36, " ", freq="7", made="2026-04-05")
    _sent_at(c, 37, "11", made="2026-04-02")
    _sent_at(c, 37, "22", made="2026-04-02")
    r, lines, _w = _short(kind)
    assert lines == [(_key(32, "11102"), 3000), (_key(34, "11102"), 3000), (_key(35, "11102"), 3000)], lines
    assert (r.get("no_facility_rate_n"), r.get("no_facility_rate_cents")) == (4, 12000), r


def test_a_facility_rate_of_another_year_never_holds_a_line(kind):
    """The payer's facility rate of 2025 ($70 on twenty-five lines, the last on Dec 31) never holds a facility line of
    2026 (Jan 1): 2026 has only its office rate ($100 on sixty lines), so the line allowed $60 is counted apart ($40 below
    the office rate), never $10 short of 2025's facility rate, and never a gap."""
    c = kind.conn
    _rate(c, "11102", 70, 25, start=500, pos="22", svc="2025-12-31", paid_on="2026-01-20")
    _rate(c, "11102", 100, 60, start=400, pos="11", svc="2026-01-01", paid_on="2026-01-20")
    _visit(c, 31, "11102", 60, pos="22", svc="2026-01-01", paid_on="2026-02-10")
    r, lines, _w = _short(kind, "2026-03-01")
    assert lines == [] and r["gap_n"] == 0, lines
    assert (r.get("no_facility_rate_n"), r.get("no_facility_rate_cents")) == (1, 4000), r


def test_a_facility_line_of_another_payer_is_never_held_to_this_payers_facility_rate(kind):
    """Testcare pays a facility rate of $70 (twenty-five lines). Another payer pays $100 in the office (sixty lines) and has
    no facility rate of its own: its four facility lines allowed $70 are counted apart, never judged by Testcare's."""
    c = kind.conn
    _rate(c, "11102", 70, 25, start=500, pos="22")
    _rate(c, "11102", 100, 60, start=400, pos="11", payer=OTHER_PAYER)
    for n in range(31, 35):
        _visit(c, n, "11102", 70, pos="22", payer=OTHER_PAYER)
    r, lines, _w = _short(kind)
    assert lines == [] and (r.get("no_facility_rate_n"), r.get("no_facility_rate_cents")) == (4, 12000), (lines, r)


def test_a_plans_own_facility_rate_is_read_apart_from_its_office_rate(kind):
    """An employer group (REF*1L) pays its own facility rate: $70 on four facility lines, beside six office visits at $108.
    The payer's facility rate is $80 (forty lines). A facility line of the group allowed $70 is paid the group's own
    facility rate: no short payment. (Read with its office lines, the group has no rate of its own and the line was held
    to the payer's $80.)"""
    c = kind.conn
    _rate(c, "11102", 120, 80, start=400, pos="11")
    _rate(c, "11102", 80, 40, start=500, pos="22")
    _rate(c, "11102", 108, 6, start=600, pos="11", group="BIG001")
    _rate(c, "11102", 70, 3, start=700, pos="22", group="BIG001")
    _visit(c, 31, "11102", 70, pos="22", group="BIG001")
    r, lines, _w = _short(kind)
    assert lines == [] and r["gap_n"] == 0 and not r.get("no_facility_rate_n"), (lines, r)


def test_a_facility_line_past_its_window_is_not_counted_apart(kind):
    """A facility line with no facility rate of its own whose window has closed is not counted apart, and never past its
    window either: nothing proves it short."""
    c = kind.conn
    _rate(c, "11102", 100, 60, start=400, pos="11")
    _visit(c, 31, "11102", 70, pos="22")
    deadline = sc._appeal_end("Testcare Health", "other", SP_PAID, SP_SVC, **TC, paid=True)
    kind.reopen()
    a = audit(kind.conn, plus(deadline, 10))
    r = a["rows"]["short_payments"]
    assert not r.get("no_facility_rate_n") and r["gap_n"] == 0 and not (a.get("past_window") or {}).get("short_payments"), r


def test_a_surgery_centers_own_bill_is_still_left_alone(kind):
    """A bill of the practice's own surgery center (an F bill) is the center's, priced on its own schedule: never judged
    and never counted apart, whatever place of service it names."""
    c = kind.conn
    _rate(c, "11102", 100, 60, start=400, pos="11")
    remit(c, SP_PAID, "FZZ00T0031C001", [("11102", 150, 70, [("CO", "45", 80)], SP_SVC)])
    r, lines, _w = _short(kind)
    assert lines == [] and r["gap_n"] == 0 and not r.get("no_facility_rate_n"), (lines, r)
