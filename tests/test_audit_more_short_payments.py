"""
Money on the table: the weekly self-audit's short-payment rule (selfcheck._cov_short_pay) reads three more things about
a line as detection reads them, so it never counts as money on no list a line detection rightly leaves alone:

- SP3, the setting. A service in a facility setting (a hospital, a surgery center, a telehealth visit: codes.
  FACILITY_POS) is paid the payer's lower facility rate. The audit read no place of service and held such a line to the
  payer's office rate. It now reads the place of service as detection does (the remittance's CLP08, else the claim id's
  latest 837: a correction first, then the newest file; else the claim's EMA location, where the remittances show the
  location is one setting) and keys the payer's rates by setting. A line nothing places that the payer allowed its own
  facility amount is held to that amount: the amount of detection's facility rate record, on five facility lines or
  more whatever their share, of the line's year, else the year before's, else the year after's. A facility line is held
  to the payer's facility rate of its year, else, where the year has fewer than five facility lines, of the year before,
  never of a later year. A facility line with no facility rate of its own either year is counted apart, never a line
  in the gap.
- SP8, a later procedure's share. A payer pays a claim's second and later reducible procedures (codes.MPPR_CODES) a
  share of their rate: the usual half, or the share its own remittances teach. The audit read no ranking: it held a
  later procedure to the full rate, with a band of two points around 50, 75 and 25 percent, and counted a line paid 45
  percent, or a learned share's cut, as short, and a line short of its share at the full rate's gap. It now ranks a
  claim's reducible procedures as detection does (highest allowed first), reads the payer's rates on first procedures
  only, and holds a second or later one, or one cut under the payer's multiple-procedure reason (CARC 59), to the payer's
  share for that year and rank, less seven points (detection's MPPR_EXCESS starts below that): short of it, it is
  counted at what it is short of the share.
- SP6, a rate too few lines show. Detection calls no line short on a rate the payer's lines do not prove (_backed and
  FULL_SHARE: trace finding T-N4): twenty or more of its clean first procedures of the code, those under a modifier that
  does not price them apart (25 beside a procedure, 59 or XS for a distinct lesion, RT for a side) among them, 60% of
  them at the rate. The audit read a rate from 8 lines and counted every line short of it as money no list holds. A
  line short of a rate the payer's lines do not prove is now counted apart (the row's note), never a line in the gap.

Invented data only: made-up claim ids (ZZ00T....), payers, plans and amounts (tests/test_selfcheck.py's builders). Every
test runs on the server's file store, the compact store of the serverless host and that store's image opened again (the
fixture `kind`).
"""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import selfcheck as sc  # noqa: E402
from tests.limits import every_limit_confirmed
from tests.test_audit_money_rules import (OTHER, SP_PAID, SP_SVC, SP_TODAY, TC, _env, audit, gaps, kind, plus,  # noqa: E402,F401
                                          usual)
from tests.test_selfcheck import add_item, remit  # noqa: E402

OTHER_PAYER = dict(payer=OTHER["payer"], payer_id=OTHER["payer_id"])


# ------------------------------------------------------------------------------------------------------------ the world
def _visit(c, n: int, code: str, paid: float, *, pos: str | None = None, charge: float = 150, svc: str = SP_SVC,
           paid_on: str = SP_PAID, payer: dict | None = None, group: str | None = None, adj: list | None = None,
           mods: list | None = None) -> str:
    """One paid one-unit line of bill ZZ00T<n>, seen on `svc` and allowed what it paid (the rest contractual unless `adj`
    says otherwise): its claim's place of service (CLP08) and employer group (REF*1L) as given, under the modifiers `mods`
    where given."""
    adj = [("CO", "45", round(charge - paid, 2))] if adj is None else adj
    extra = {"mods": json.dumps(mods)} if mods else {}
    lk = remit(c, paid_on, f"ZZ00T{n:04d}C001", [(code, charge, paid, adj, svc, extra)], **(payer or {}))[0]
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


# the days the lines of a year are seen and paid on, read on Mar 1, 2026 (inside every window)
YEAR_DAYS = {2025: ("2025-12-15", "2026-01-10"), 2026: ("2026-01-15", "2026-02-05")}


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


YEAR_BEFORE_CASES = {
    # case: the payer's facility lines for 11102 (how many, what each was allowed, their modifiers, their year); what the
    # facility line judged was allowed and its year; the gap it leaves; the facility lines counted apart as having no
    # facility rate of their own and as short of a rate too few lines prove, with their dollars (the office rate is $100
    # on sixty lines of the line's year)
    "the_year_before": ([(25, 70, None, 2025)], 55, 2026, 1500, (0, 0, 0, 0)),
    "the_year_before_beside_four_lines_of_its_own": ([(25, 70, None, 2025), (2, 65, None, 2026), (1, 60, None, 2026)], 45,
                                                     2026, 2500, (0, 0, 0, 0)),
    "five_lines_of_its_own": ([(25, 70, None, 2025), (2, 65, None, 2026), (2, 60, None, 2026)], 45, 2026, 0,
                              (5, 20500, 0, 0)),
    "five_of_its_own_naming_a_distinct_lesion": ([(25, 70, None, 2025), (4, 65, ["XS"], 2026)], 45, 2026, 0, (1, 5500, 0, 0)),
    "a_rate_of_the_year_before_too_few_lines_prove": ([(12, 70, None, 2025)], 55, 2026, 0, (0, 0, 1, 1500)),
    "the_year_after_never": ([(25, 70, None, 2026)], 55, 2025, 0, (1, 4500, 0, 0)),
    "its_own_years_rate_first": ([(25, 70, None, 2025), (25, 80, None, 2026)], 55, 2026, 2500, (0, 0, 0, 0)),
}


@pytest.mark.parametrize("case", sorted(YEAR_BEFORE_CASES))
def test_a_facility_line_is_held_to_the_payers_facility_rate_of_the_year_before(kind, case):
    """Detection reads a payer's facility rate for the line's year, else the year before's (_own_yard: a later year's rate
    sizes a line but never calls it short), and its record of a year rests on five clean lines or more. Testcare's
    facility rate for 11102 is $70 on twenty-five lines of 2025, and 2026 has its office rate only ($100 on sixty lines):
    a 2026 facility line allowed $55 is $15 short of the facility rate, as detection lists it. The audit read the line's
    year only and counted the line apart as one whose payer has no facility rate of its own, words the page showed for a
    line detection lists. Four facility lines of 2026 (no two in three at one amount, so no plan rate of their own) are
    no record of the year's: the year before's rate holds the line, $25 short. Five are, plain or naming a distinct lesion,
    and detection lists nothing on so few: counted apart. A rate of the year before that twelve lines show proves
    nothing: counted apart as such. A 2025 line is never held to 2026's rate: counted apart. A year with a rate of its own
    ($80) holds its line to it, $25 short."""
    c = kind.conn
    fac, allowed, yr, gap, (nf_n, nf_cents, thin_n, thin_cents) = YEAR_BEFORE_CASES[case]
    svc, paid_on = YEAR_DAYS[yr]
    _rate(c, "11102", 100, 60, start=400, pos="11", svc=svc, paid_on=paid_on)
    start = 500
    for n, paid, mods, y in fac:
        _rate(c, "11102", paid, n, start=start, pos="22", svc=YEAR_DAYS[y][0], paid_on=YEAR_DAYS[y][1], mods=mods)
        start += 50
    _visit(c, 31, "11102", allowed, pos="22", svc=svc, paid_on=paid_on)
    r, lines, _w = _short(kind, "2026-03-01")
    assert [x for x in lines if x[0].startswith("ZZ00T0031")] == ([(_key(31, "11102", svc), gap)] if gap else []), (case, lines)
    assert (r.get("no_facility_rate_n") or 0, r.get("no_facility_rate_cents") or 0, r.get("thin_rate_n") or 0,
            r.get("thin_rate_cents") or 0) == (nf_n, nf_cents, thin_n, thin_cents), (case, r)


def test_a_facility_line_an_item_lists_against_the_year_befores_facility_rate_stays_listed(kind):
    """The 2026 facility line held to 2025's facility rate with detection's item on it ($15): listed, never counted apart
    (the audit's words had called its payer one with no facility rate of its own, and the listed money left the
    measure)."""
    c = kind.conn
    _rate(c, "11102", 100, 60, start=400, pos="11", svc="2026-01-01", paid_on="2026-01-20")
    _rate(c, "11102", 70, 25, start=500, pos="22", svc="2025-12-31", paid_on="2026-01-20")
    _visit(c, 31, "11102", 55, pos="22", svc="2026-01-01", paid_on="2026-02-10")
    add_item(c, "F-yb-031", signal="UNDERPAID_VS_OWN_RATE", category="underpayment", patient_control_number="ZZ00T0031C001",
             service_date="2026-01-01", procedure_code="11102", payment_date="2026-02-10", expected_cents=7000,
             shortfall_cents=1500, paid_cents=5500)
    r, lines, words = _short(kind, "2026-03-01")
    assert (r["listed_n"], r["listed_cents"], r["gap_n"], r.get("no_facility_rate_n") or 0) == (1, 1500, 0, 0), r
    assert "no facility rate of its own" not in words, words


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


def test_a_facility_line_past_its_window_is_not_counted_apart(kind, monkeypatch):
    """A facility line with no facility rate of its own whose window has closed is not counted apart, and never past its
    window either: nothing proves it short."""
    every_limit_confirmed(monkeypatch)
    c = kind.conn
    _rate(c, "11102", 100, 60, start=400, pos="11")
    _visit(c, 31, "11102", 70, pos="22")
    deadline = sc._appeal_end("Testcare Health", "other", SP_PAID, SP_SVC, **TC, paid=True)
    kind.reopen()
    a = audit(kind.conn, plus(deadline, 10))
    r = a["rows"]["short_payments"]
    assert not r.get("no_facility_rate_n") and r["gap_n"] == 0 and not (a.get("past_window") or {}).get("short_payments"), r


def _at(c, n: int, location: str, rows: int = 1) -> None:
    """EMA's rows for bill ZZ00T<n>'s claim id, naming the practice's location it was seen at."""
    k = c.execute("SELECT COUNT(*) FROM ema_rows").fetchone()[0]
    c.executemany("INSERT INTO ema_rows (row_fingerprint, family, claim_id, location) VALUES (?,?,?,?)",
                  [(f"zzloc{k + i:05d}", "charge_lines", f"ZZ00T{n:04d}C001", location) for i in range(rows)])
    c.commit()


SITE, OFFICE = "TEST SURGICAL SUITE", "TEST CLINIC"


def test_a_line_nothing_places_is_read_in_its_ema_locations_setting(kind):
    """A remittance and an 837 that name no place of service leave it, as detection reads it (_fill_setting), to the
    claim's EMA location where the remittances that do name one show the location is one setting: 90% of 20 claims or
    more. Twenty-five claims seen at the surgical suite name 24 (an ambulatory surgery center), and the payer's facility
    rate for 11102 is $70 on them; its office rate is $100 on sixty office claims. Lines no remittance or 837 places:
    - bill 31, at the surgical suite, allowed $78: a facility line, above its facility rate: no short payment (held to
      the office rate it was $22 short);
    - bill 32, at the surgical suite, allowed $50: $20 short of the facility rate, never $50 short of the office rate;
    - bill 33, at the surgical suite, its 837 naming the office (11): an 837's place of service stands, $22 short;
    - bill 34, at the clinic, whose claims the remittances never place: an office line, $22 short."""
    c = kind.conn
    _rate(c, "11102", 100, 60, start=400, pos="11")
    _rate(c, "11102", 70, 25, start=500, pos="24")
    for i in range(25):
        _at(c, 500 + i, SITE)
    _visit(c, 31, "11102", 78)
    _visit(c, 32, "11102", 50)
    _visit(c, 33, "11102", 78)
    _visit(c, 34, "11102", 78)
    for n in (31, 32, 33):
        _at(c, n, SITE)
    _at(c, 34, OFFICE)
    _sent_at(c, 33, "11")
    r, lines, _w = _short(kind)
    assert lines == [(_key(32, "11102"), 2000), (_key(33, "11102"), 2200), (_key(34, "11102"), 2200)], lines
    assert not r.get("no_facility_rate_n"), r


LOCATION_CASES = {
    # case: (claims at the location naming 24, naming 11; what a line there nothing else places is short)
    "twenty_claims_all_24": (20, 0, 0),
    "nineteen_claims": (19, 0, 2200),            # too few claims to say the location is one setting
    "ninety_percent": (18, 2, 0),
    "eighty_five_percent": (17, 3, 2200),        # not one setting: the office rate holds
}


@pytest.mark.parametrize("case", sorted(LOCATION_CASES))
def test_a_location_is_one_setting_on_twenty_claims_ninety_percent_of_them_named_so(kind, case):
    """Detection reads a location as one setting where 20 or more of its claims carry a place of service on their
    remittance and 90% of them name one. The payer's facility rate for 11102 is $70 (forty claims elsewhere, named 24)
    and its office rate $100: a line at the location that nothing else places, allowed $78, is paid in full where the
    location is one setting, else $22 short of the office rate. A claim votes once, however many lines it has and EMA
    rows name it; a claim of a remittance the store superseded, or one with no lines, never votes."""
    c = kind.conn
    fac, off, short = LOCATION_CASES[case]
    _rate(c, "11102", 100, 60, start=400, pos="11")
    _rate(c, "11102", 70, 40, start=500, pos="24")
    for i, pos in enumerate(["24"] * fac + ["11"] * off):
        # one claim of two lines, its claim id named on two EMA rows: one vote
        lk = remit(c, "2026-02-05", f"ZZ00T{600 + i:04d}C001", [("99213", 150, 90, [("CO", "45", 60)], "2026-02-01"),
                                                                 ("99212", 100, 60, [("CO", "45", 40)], "2026-02-01")])[0]
        c.execute("UPDATE claims SET facility_type_code = ? WHERE claim_key = (SELECT claim_key FROM lines WHERE line_key = ?)",
                  (pos, lk))
        c.commit()
        _at(c, 600 + i, SITE, rows=2)
    # a claim on a remittance the store superseded and a claim with no lines left: neither votes
    for n, gone in ((690, "superseded"), (691, "lines")):
        lk = remit(c, "2026-02-05", f"ZZ00T{n:04d}C001", [("99213", 150, 90, [("CO", "45", 60)], "2026-02-01")],
                   superseded=int(gone == "superseded"))[0]
        ck = c.execute("SELECT claim_key FROM lines WHERE line_key = ?", (lk,)).fetchone()[0]
        c.execute("UPDATE claims SET facility_type_code = '24' WHERE claim_key = ?", (ck,))
        if gone == "lines":
            c.execute("DELETE FROM adjustments WHERE claim_key = ?", (ck,))
            c.execute("DELETE FROM lines WHERE claim_key = ?", (ck,))
        c.commit()
        _at(c, n, SITE)
    _visit(c, 31, "11102", 78)
    _at(c, 31, SITE)
    r, lines, _w = _short(kind)
    assert [x for x in lines if x[0].startswith("ZZ00T0031")] == ([(_key(31, "11102"), short)] if short else []), (case, lines)


def test_a_claims_location_is_the_one_most_of_its_ema_rows_name(kind):
    """A claim whose EMA rows name two locations is read at the one most of them name, as detection reads it (a tie to
    the first by name). Bill 31's rows name the surgical suite twice and the clinic once: a facility line, allowed $78
    above its $70 facility rate. Bill 32's name the clinic twice and the suite once: an office line, $22 short. Bill 33's
    name each once: the first by name, the clinic, $22 short."""
    c = kind.conn
    _rate(c, "11102", 100, 60, start=400, pos="11")
    _rate(c, "11102", 70, 25, start=500, pos="24")
    for i in range(25):
        _at(c, 500 + i, SITE)
    _visit(c, 31, "11102", 78)
    _at(c, 31, SITE, rows=2)
    _at(c, 31, OFFICE)
    _visit(c, 32, "11102", 78)
    _at(c, 32, OFFICE, rows=2)
    _at(c, 32, SITE)
    _visit(c, 33, "11102", 78)
    _at(c, 33, SITE)
    _at(c, 33, OFFICE)
    r, lines, _w = _short(kind)
    assert lines == [(_key(32, "11102"), 2200), (_key(33, "11102"), 2200)], lines


UNPLACED_CASES = {
    # case: what the line was allowed, its place of service (CLP08), its 837's, the gap it leaves
    "at_the_facility_rate": (70, None, None, 0),
    "a_cent_above_it": (70.01, None, None, 0),
    "two_cents_below_it": (69.98, None, None, 3002),
    "below_the_facility_rate": (60, None, None, 4000),
    "the_remittance_names_the_office": (70, "11", None, 3000),
    "its_837_names_the_office": (70, None, "11", 3000),
}


@pytest.mark.parametrize("case", sorted(UNPLACED_CASES))
def test_a_line_nothing_places_allowed_the_payers_facility_rate_is_held_to_it(kind, case):
    """A line nothing places (no place of service on its remittance or an 837, no location that tells) that the payer
    allowed its own facility rate for, to the cent, was priced at the facility: detection holds it to that rate
    (usual_rate), no short payment. The payer's office rate for 11102 is $100 (sixty claims) and its facility rate $70
    (twenty-five claims, named 22). Allowed $70 or $70.01, such a line is paid. Allowed $69.98 or $60 it is not at the
    facility rate: held to the office rate, $30.02 or $40 short. A line its remittance or its 837 places in the office,
    allowed $70, is $30 short. (Reading the place of service apart, the audit counted the line at $70 short of the office
    rate; with the settings pooled, the facility amount on a fifth of the lines passed it as another schedule.)"""
    c = kind.conn
    allowed, pos, pos837, gap = UNPLACED_CASES[case]
    _rate(c, "11102", 100, 60, start=400, pos="11")
    _rate(c, "11102", 70, 25, start=500, pos="22")
    _visit(c, 31, "11102", allowed, pos=pos)
    if pos837:
        _sent_at(c, 31, pos837)
    r, lines, _w = _short(kind)
    assert lines == ([(_key(31, "11102"), gap)] if gap else []), (case, lines)


UNPLACED_RECORD_CASES = {
    # case: the payer's facility lines for 11102 (how many, what each was allowed, their modifiers, their year); what the
    # line nothing places was allowed and its year; the gap it leaves (the office rate is $100 on sixty lines of its year)
    "six_lines": ([(6, 70, None, 2026)], 70, 2026, 0),
    "five_lines": ([(5, 70, None, 2026)], 70, 2026, 0),
    "four_lines": ([(4, 70, None, 2026)], 70, 2026, 3000),
    "a_tie_goes_to_the_higher_amount": ([(5, 70, None, 2026), (5, 65, None, 2026)], 70, 2026, 0),
    "the_lower_amount_of_a_tie": ([(5, 70, None, 2026), (5, 65, None, 2026)], 65, 2026, 3500),
    "lines_naming_a_distinct_lesion": ([(3, 70, None, 2026), (3, 70, ["XS"], 2026)], 70, 2026, 0),
    "lines_priced_apart": ([(3, 70, None, 2026), (3, 70, ["52"], 2026)], 70, 2026, 3000),
    "the_year_before": ([(25, 70, None, 2025)], 70, 2026, 0),
    "the_year_after": ([(25, 70, None, 2026)], 70, 2025, 0),
    "the_years_own_amount_first": ([(6, 65, None, 2026), (25, 70, None, 2025)], 70, 2026, 3000),
}


@pytest.mark.parametrize("case", sorted(UNPLACED_RECORD_CASES))
def test_a_line_nothing_places_is_held_to_a_facility_amount_five_of_the_payers_lines_show(kind, case):
    """Detection keeps a payer's facility rate record for a code on five of its clean facility lines or more, whatever
    their share, a tie going to the higher amount (_build_yardsticks), those under a modifier that does not price them
    apart among them. It holds a line nothing places to the record's amount where the payer allowed it that amount, to
    the cent (usual_rate), reading the record of the line's year, else the year before's, else the year after's
    (_own_yard): the first it finds, whatever the others say. The audit read a facility rate on eight lines, 60% at one
    amount, of the line's year only, and counted such a line $30 short of the $100 office rate: money no list holds
    (the base's pooled 10% rule had passed it). Four facility lines are no record: the office rate holds the line. Of a
    tie, the lower amount is not the record's. Lines the payer prices apart (52) are no part of it. Where the line's
    year has a record of its own ($65), the year before's ($70) is never read."""
    c = kind.conn
    fac, allowed, yr, gap = UNPLACED_RECORD_CASES[case]
    svc, paid_on = YEAR_DAYS[yr]
    _rate(c, "11102", 100, 60, start=400, pos="11", svc=svc, paid_on=paid_on)
    start = 500
    for n, paid, mods, y in fac:
        _rate(c, "11102", paid, n, start=start, pos="22", svc=YEAR_DAYS[y][0], paid_on=YEAR_DAYS[y][1], mods=mods)
        start += 50
    _visit(c, 31, "11102", allowed, svc=svc, paid_on=paid_on)
    r, lines, _w = _short(kind, "2026-03-01")
    assert [x for x in lines if x[0].startswith("ZZ00T0031")] == ([(_key(31, "11102", svc), gap)] if gap else []), (case, lines)


def test_a_surgery_centers_own_bill_is_still_left_alone(kind):
    """A bill of the practice's own surgery center (an F bill) is the center's, priced on its own schedule: never judged
    and never counted apart, whatever place of service it names."""
    c = kind.conn
    _rate(c, "11102", 100, 60, start=400, pos="11")
    remit(c, SP_PAID, "FZZ00T0031C001", [("11102", 150, 70, [("CO", "45", 80)], SP_SVC)])
    r, lines, _w = _short(kind)
    assert lines == [] and r["gap_n"] == 0 and not r.get("no_facility_rate_n"), (lines, r)


# ============================================================================== SP8: a later procedure's share
EXC, EXC_RATE, EXC_CHARGE = "11602", 250, 400     # an excision: the claim's first procedure, paid its rate in full
LES, LES_RATE, LES_CHARGE = "11402", 200, 300     # a smaller excision the payer cuts as the claim's second procedure


def _day(c, n: int, lines: list, *, svc: str = SP_SVC, paid_on: str = SP_PAID, payer: dict | None = None,
         group: str | None = None) -> list[str]:
    """One claim of bill ZZ00T<n> with several one-unit lines seen on `svc`: (code, charge, paid, adjustments[, allowed or
    the line's other fields]) each, allowed what it paid unless given; what the charge leaves above the payment and the
    adjustments given is contractual (CO-45). Its employer group (REF*1L) as given."""
    rows = []
    for code, charge, paid, more, *extra in lines:
        rest = round(charge - paid - sum(a for _g, _r, a in more), 2)
        rows.append((code, charge, paid, ([("CO", "45", rest)] if rest else []) + list(more), svc,
                     (extra[0] if isinstance(extra[0], dict) else {"allowed": extra[0]}) if extra else {}))
    keys = remit(c, paid_on, f"ZZ00T{n:04d}C001", rows, **(payer or {}))
    if group:
        c.execute("UPDATE claims SET group_number = ? WHERE claim_key = (SELECT claim_key FROM lines WHERE line_key = ?)",
                  (group, keys[0]))
        c.commit()
    return keys


def _first(paid: float = EXC_RATE) -> tuple:
    """The larger excision, allowed `paid` (its $250 rate unless given)."""
    return (EXC, EXC_CHARGE, paid, [])


def _second(paid: float, cut: bool = True) -> tuple:
    """The smaller excision allowed `paid`, the rest of its $200 rate cut under the payer's multiple-procedure reason
    (CO-59) unless `cut` is False."""
    return (LES, LES_CHARGE, paid, [("CO", "59", LES_RATE - paid)] if cut and paid < LES_RATE else [])


def _rates(c, *, start: int = 400, **kw) -> None:
    """The payer's rates: $200 for the smaller excision and $250 for the larger, sixty claims each, one procedure each."""
    _rate(c, LES, LES_RATE, 60, start=start, charge=LES_CHARGE, **kw)
    _rate(c, EXC, EXC_RATE, 60, start=start + 100, charge=EXC_CHARGE, **kw)


def _learned(c, paid: float, *, n: int = 15, start: int = 800, svc: str = "2026-02-01", paid_on: str = "2026-02-05",
             payer: dict | None = None, third: float | None = None, mods: list | None = None) -> None:
    """Fifteen claims (or n) on which the payer allowed the smaller excision `paid` beside the larger one (and a second
    lesion `third` as the third procedure, where given), under the modifiers `mods` where given: the share of its rate the
    payer allows a second (and a third) procedure, learned from its own remittances."""
    later = (lambda p: _second(p) + ({"mods": json.dumps(mods)},)) if mods else _second
    for i in range(n):
        _day(c, start + i, [_first(), later(paid)] + ([later(third)] if third else []), svc=svc, paid_on=paid_on,
             payer=payer)


MPPR_CASES = {
    # case: what the second excision was allowed (its rate $200, the rest cut under CO-59), the gap it leaves
    "at_45_percent": (90, 0),       # within seven points of the payer's share (the usual half): its multiple-procedure cut
    "at_half": (100, 0),
    "at_40_percent": (80, 2000),    # $20 short of its half, never $120 short of the full rate
    "in_full": (200, 0),
}


@pytest.mark.parametrize("case", sorted(MPPR_CASES))
def test_a_later_procedure_is_judged_against_the_payers_multiple_procedure_share(kind, case):
    """A claim with two excisions: the larger paid its $250 rate, the smaller cut under the payer's multiple-procedure
    reason (CO-59) as the claim's second procedure. Detection holds a second procedure to the payer's share of its rate
    (the usual half, where the payer's remittances teach none of its own), seven points either way: allowed $90 (45%) or
    $100 is that cut, no short payment. The audit read the full rate, with a band of two points around a half, and
    counted the $90 line $110 short. Allowed $80 (40%) is $20 short of the half (detection's MPPR_EXCESS), never $120
    short."""
    c = kind.conn
    _rates(c)
    allowed, gap = MPPR_CASES[case]
    _day(c, 31, [_first(), _second(allowed)])
    r, lines, _w = _short(kind)
    assert lines == ([(_key(31, LES), gap)] if gap else []), (case, lines)


def test_a_later_procedure_an_item_lists_is_counted_at_what_it_is_short_of_the_share(kind):
    """The second excision allowed $80 (40% of its rate) is listed by detection's MPPR_EXCESS at $20, what it is short of
    the half. The audit counted it listed at $120, the full rate's gap, and so overstated the money the lists hold."""
    c = kind.conn
    _rates(c)
    _day(c, 31, [_first(), _second(80)])
    add_item(c, "F-mppr-031", signal="MPPR_EXCESS", category="underpayment", carc="59", patient_control_number="ZZ00T0031C001",
             service_date=SP_SVC, procedure_code=LES, payment_date=SP_PAID, expected_cents=10000, shortfall_cents=2000,
             paid_cents=8000)
    kind.reopen()
    r = audit(kind.conn, SP_TODAY)["rows"]["short_payments"]
    assert (r["listed_n"], r["listed_cents"], r["gap_n"], r["gap_cents"]) == (1, 2000, 0, 0), r


RANK_CASES = {
    # case: the claim's lines; the gap lines it leaves (code, cents). The smaller excision names no multiple-procedure
    # reason (CO-59) here: its rank alone makes it the claim's second procedure
    "the_smaller_one_listed_first": ([_second(90, cut=False), _first()], []),
    "two_lesions_of_one_code": ([_second(200), _second(95, cut=False)], []),
    "a_procedure_on_the_deductible_ranks": ([(EXC, EXC_CHARGE, 0, [("PR", "1", EXC_RATE)], EXC_RATE),
                                             _second(95, cut=False)], []),
    "a_denied_procedure_never_ranks": ([(EXC, EXC_CHARGE, 0, [("CO", "197", EXC_CHARGE)]), _second(90, cut=False)],
                                       [(LES, 11000)]),
    "a_visit_is_never_a_later_procedure": ([_first(), ("99213", 150, 45, [])], [("99213", 4500)]),
}


@pytest.mark.parametrize("case", sorted(RANK_CASES))
def test_a_claims_procedures_rank_by_what_the_payer_allowed(kind, case):
    """A claim's reducible procedures (codes.MPPR_CODES) rank by what the payer allowed, highest first, as detection ranks
    them, whether or not the payer names its multiple-procedure reason: the smaller excision listed before the larger one
    is still the second procedure, the second of two lesions of one code is the second procedure, and a procedure allowed
    in full but paid nothing (the patient's deductible) is the first: beside each, the smaller excision allowed $90 or $95
    is the payer's cut of a second procedure. A procedure the
    payer denied (allowed nothing) ranks no other below it: the smaller excision beside it, allowed $90 with no
    multiple-procedure reason, is the claim's only paid procedure, $110 short of its rate. A visit (99213) is never a
    procedure a payer cuts so: beside an excision, allowed $45 of its $90 rate, it is $45 short."""
    c = kind.conn
    _rates(c)
    _rate(c, "99213", 90, 60, start=600)
    claim, want = RANK_CASES[case]
    _day(c, 31, claim)
    r, lines, _w = _short(kind)
    assert lines == [(_key(31, code), cents) for code, cents in want], (case, lines)


def test_an_add_on_code_is_never_a_later_procedure(kind, monkeypatch):
    """An add-on code (codes.ADD_ON_CODES: a biopsy's each additional lesion, 11103) is paid on its own, never ranked as
    a later procedure (detection's is_surgical), even were the fee schedule to give it a multiple-procedure indicator:
    beside an excision, allowed $25 of its $60 rate with $35 cut under the multiple-procedure reason, it is $35 short (the
    cut detection lists as a multiple-procedure reduction applied to an add-on code), never $5 short of a half."""
    from remitwatch import codes
    monkeypatch.setattr(codes, "MPPR_CODES", codes.MPPR_CODES | {"11103"})
    c = kind.conn
    _rates(c)
    _rate(c, "11103", 60, 60, start=600, charge=100)
    _day(c, 31, [_first(), ("11103", 100, 25, [("CO", "59", 35)])])
    r, lines, _w = _short(kind)
    assert lines == [(_key(31, "11103"), 3500)], lines


def test_a_procedure_the_payer_cut_under_its_multiple_procedure_reason_is_judged_against_the_share(kind):
    """The day's larger procedure can be on another claim: the smaller excision alone on its claim, allowed $95 under the
    payer's own multiple-procedure reason (CO-59, $105), is judged against the payer's share: its cut, no short payment.
    The same line allowed $95 with no such reason is its claim's only procedure, $105 short of its rate."""
    c = kind.conn
    _rates(c)
    _day(c, 31, [_second(95)])
    _day(c, 32, [_second(95, cut=False)])
    r, lines, _w = _short(kind)
    assert lines == [(_key(32, LES), 10500)], lines


def test_a_learned_share_is_the_payers_own(kind):
    """Testcare allows a second excision 75% of its rate (fifteen claims): its own share, learned from its remittances as
    detection learns it. Its second excision allowed $100 (half) is $50 short of that share, and one allowed $140 (70%,
    within seven points) is its cut, while one alone on its claim allowed $100 under the payer's multiple-procedure
    reason is held to the same share: $50 short. Another payer with no share of its own is held to the usual half: its
    second excision allowed $100 is paid. (The audit's band of two points around 50, 75 and 25 percent counted the $140
    line $60 short and passed the $100 lines.)"""
    c = kind.conn
    _rates(c)
    _learned(c, 150)
    _rates(c, start=1000, payer=OTHER_PAYER)
    _day(c, 31, [_first(), _second(100)])
    _day(c, 32, [_first(), _second(140)])
    _day(c, 33, [_first(), _second(100)], payer=OTHER_PAYER)
    _day(c, 34, [_second(100)])          # alone on its claim, cut under CO-59: held to the second procedure's share
    r, lines, _w = _short(kind)
    assert lines == [(_key(31, LES), 5000), (_key(34, LES), 5000)], lines


SNAP_CASES = {
    # case: what fifteen claims allowed the smaller excision as their second procedure, what the line judged was allowed,
    # the gap it leaves
    "in_full_is_a_share": (200, 150, 5000),          # a payer that pays a later procedure in full: $150 is $50 short
    "72_percent_reads_as_three_quarters": (144, 100, 5000),
    "64_percent_is_no_share": (128, 100, 0),         # eleven points from 75%: no share of its own, the usual half holds
}


@pytest.mark.parametrize("case", sorted(SNAP_CASES))
def test_a_learned_share_is_one_of_the_usual_shares(kind, case):
    """Detection reads a payer's share as the median of what it allowed its later procedures, snapped to the nearest of
    100, 75, 50 and 25 percent within eight points, else no share of its own. A payer that pays a later procedure in full
    holds a second excision allowed $150 to its full rate: $50 short. One that allows 72% is read at 75%: a line allowed
    $100 is $50 short. One that allows 64% has no share of its own: the usual half holds and the line is paid."""
    c = kind.conn
    _rates(c)
    learned, allowed, gap = SNAP_CASES[case]
    _learned(c, learned)
    _day(c, 31, [_first(), _second(allowed)])
    r, lines, _w = _short(kind)
    assert lines == ([(_key(31, LES), gap)] if gap else []), (case, lines)


def test_a_learned_share_is_the_median_a_few_deep_cuts_never_set_it(kind):
    """The share is the median of what the payer allowed its later procedures: eleven claims at 75% of the rate and five
    at 25% teach 75% (the five are $100 short of it each), and a second excision allowed $100 is $50 short. (Their mean,
    59%, would teach no share of its own.)"""
    c = kind.conn
    _rates(c)
    _learned(c, 150, n=11)
    _learned(c, 50, n=5, start=820)
    _day(c, 31, [_first(), _second(100)])
    r, lines, _w = _short(kind)
    assert lines == [(_key(31, LES), 5000)] + [(_key(820 + i, LES, "2026-02-01"), 10000) for i in range(5)], lines


def test_a_share_is_learned_from_procedures_ranked_second_on_their_claim(kind):
    """Detection learns a share from procedures ranked second or later on their own claim. Fifteen such claims teach
    Testcare's 75%; sixteen excisions alone on their claims, allowed half under the payer's multiple-procedure reason
    (the day's larger procedure out of sight), teach nothing: each is $50 short of the 75% share, as is a second
    excision allowed half. (Learned from all thirty-one, the share would be the usual half.)"""
    c = kind.conn
    _rates(c)
    _learned(c, 150)
    for i in range(16):
        _day(c, 900 + i, [_second(100)])
    _day(c, 31, [_first(), _second(100)])
    r, lines, _w = _short(kind)
    assert lines == [(_key(31, LES), 5000)] + [(_key(900 + i, LES), 5000) for i in range(16)], lines


LEARN_MODS = {
    # case: the modifiers the fifteen later procedures that teach the share carry; whether they teach it
    "a_distinct_lesion": (["59"], True),
    "a_side_and_a_distinct_lesion": (["RT", "XS"], True),
    "multiple_procedures_priced_apart": (["51"], False),
    "a_reduced_service": (["XS", "52"], False),
}


@pytest.mark.parametrize("case", sorted(LEARN_MODS))
def test_a_share_is_learned_from_later_procedures_under_a_modifier_that_does_not_price_them(kind, case):
    """Detection learns a payer's share from its later procedures that carry no modifier pricing them apart: one that
    names a distinct lesion (59, XS) or a side (RT) teaches it, one the payer prices apart (51, a reduced service 52)
    does not. Fifteen claims on which Testcare allowed the smaller excision 75% of its rate as their second procedure
    under a distinct lesion's modifier teach 75%: a second excision with no modifier allowed half is $50 short. Under 51
    or 52 they teach nothing: the usual half holds and the line is paid. (The audit learned from lines with no modifier
    only, so a payer whose later procedures name their lesions had no share of its own.) The modified lines are never
    judged themselves."""
    c = kind.conn
    _rates(c)
    mods, teaches = LEARN_MODS[case]
    _learned(c, 150, mods=mods)
    _day(c, 31, [_first(), _second(100)])
    r, lines, _w = _short(kind)
    assert lines == ([(_key(31, LES), 5000)] if teaches else []), (case, lines)


def test_a_later_procedure_short_of_its_share_by_less_than_a_dollar_is_no_money(kind):
    """The audit's floor holds for a later procedure's share as for a rate: $1 and 3% of the rate (the owner's decisions of 22
    Dec 2026; $2 until then). A second procedure whose rate is $10 allowed $4.05 is 95 cents short of its half: no money. One
    allowed $3.80 is $1.20 short."""
    c = kind.conn
    _rate(c, LES, 10, 60, start=400, charge=30)
    _rate(c, EXC, EXC_RATE, 60, start=500, charge=EXC_CHARGE)
    _day(c, 31, [_first(), (LES, 30, 4.05, [("CO", "59", 5.95)])])
    _day(c, 32, [_first(), (LES, 30, 3.8, [("CO", "59", 6.2)])])
    r, lines, _w = _short(kind)
    assert lines == [(_key(32, LES), 120)], lines


@pytest.mark.parametrize("taught", [14, 13])
def test_a_share_is_learned_from_fifteen_later_procedures(kind, taught):
    """Detection learns a payer's share from fifteen later procedures or more. Fourteen claims on which Testcare allowed
    the smaller excision 75% of its rate, and the line judged (allowed half), make fifteen: the share is 75% and the line
    $50 short. Thirteen and the line make fourteen, too few: the usual half holds and the line is paid."""
    c = kind.conn
    _rates(c)
    _learned(c, 150, n=taught)
    _day(c, 31, [_first(), _second(100)])
    r, lines, _w = _short(kind)
    assert lines == ([(_key(31, LES), 5000)] if taught == 14 else []), (taught, lines)


@pytest.mark.parametrize("rate_lines", [10, 9])
def test_a_share_is_learned_against_a_rate_of_ten_lines_or_more(kind, rate_lines):
    """Detection learns a share only against a rate that rests on ten lines or more. With the smaller excision's $200
    rate on ten claims, fifteen claims allowing it $150 as a second procedure teach a share of 75%, and a second
    procedure of another excision (11403, its $240 rate on sixty claims) allowed $120 is $60 short of that share. With
    the rate on nine claims (a rate still, too few to learn a share against), the usual half holds and the line is
    paid."""
    c = kind.conn
    _rate(c, LES, LES_RATE, rate_lines, start=400, charge=LES_CHARGE)
    _rate(c, EXC, EXC_RATE, 60, start=500, charge=EXC_CHARGE)
    _rate(c, "11403", 240, 60, start=600, charge=350)
    _learned(c, 150)
    _day(c, 31, [_first(), ("11403", 350, 120, [("CO", "59", 120)])])
    r, lines, _w = _short(kind)
    assert lines == ([(_key(31, "11403"), 6000)] if rate_lines == 10 else []), (rate_lines, lines)


def test_a_later_procedure_is_owed_no_more_than_its_charge(kind):
    """A payer allows the lesser of the charge and what its rule allows: the smaller excision charged $90 as the claim's
    second procedure, below its half of the $200 rate, is owed $90. Allowed $60, it is $30 short (never $40 short of the
    half, nor short of nothing at the half of its charge)."""
    c = kind.conn
    _rates(c)
    _day(c, 31, [_first(), (LES, 90, 60, [])])
    r, lines, _w = _short(kind)
    assert lines == [(_key(31, LES), 3000)], lines


def test_a_learned_share_is_the_years_own(kind):
    """Testcare allowed a second excision half its rate in 2025 and 75% in 2026 (fifteen claims each year): each year's
    share is its own. A second excision of Dec 31, 2025 allowed $100 (half) is that year's cut; the same on Jan 1, 2026
    is $50 short of 2026's share."""
    c = kind.conn
    _rates(c, start=400, svc="2025-06-02", paid_on="2025-06-16")
    _rates(c, start=600, svc="2026-01-05", paid_on="2026-01-20")
    _learned(c, 100, start=800, svc="2025-06-02", paid_on="2025-06-16")
    _learned(c, 150, start=900, svc="2026-01-05", paid_on="2026-01-20")
    _day(c, 31, [_first(), _second(100)], svc="2025-12-31", paid_on="2026-01-20")
    _day(c, 32, [_first(), _second(100)], svc="2026-01-01", paid_on="2026-01-20")
    r, lines, _w = _short(kind, "2026-03-01")
    assert lines == [(_key(32, LES, "2026-01-01"), 5000)], lines


def test_a_year_with_no_share_of_its_own_takes_the_payers_share_of_its_other_years(kind):
    """Testcare's 2026 remittances teach a share of 75% (fifteen claims); its 2025 ones hold too few later procedures to
    teach one. A second excision of Dec 31, 2025 allowed $100 is held to the share the payer's other years teach, as
    detection reads a payer's share across its years: $50 short, as on Jan 1, 2026. Another payer that teaches no share
    in any year is held to the usual half: its line allowed $100 is paid."""
    c = kind.conn
    _rates(c, start=400, svc="2025-06-02", paid_on="2025-06-16")
    _rates(c, start=600, svc="2026-01-05", paid_on="2026-01-20")
    _learned(c, 150, start=900, svc="2026-01-05", paid_on="2026-01-20")
    _rates(c, start=1000, svc="2025-06-02", paid_on="2025-06-16", payer=OTHER_PAYER)
    _day(c, 31, [_first(), _second(100)], svc="2025-12-31", paid_on="2026-01-20")
    _day(c, 32, [_first(), _second(100)], svc="2026-01-01", paid_on="2026-01-20")
    _day(c, 33, [_first(), _second(100)], svc="2025-12-31", paid_on="2026-01-20", payer=OTHER_PAYER)
    r, lines, _w = _short(kind, "2026-03-01")
    assert lines == [(_key(31, LES, "2025-12-31"), 5000), (_key(32, LES, "2026-01-01"), 5000)], lines


def test_a_third_procedures_share_is_learned_apart_from_a_seconds(kind):
    """Testcare allows a second excision half its rate and a third a quarter (fifteen claims of three procedures):
    detection learns the two shares apart. A third procedure allowed $50 is its quarter's cut; a second allowed $50 is
    $50 short of its half. (The audit's band passed both: a quarter of the rate.)"""
    c = kind.conn
    _rates(c)
    _learned(c, 100, third=50)
    _day(c, 31, [_first(), _second(100), _second(50)])
    _day(c, 32, [_first(), _second(50)])
    r, lines, _w = _short(kind)
    assert lines == [(_key(32, LES), 5000)], lines


def test_a_later_procedure_at_a_pa_or_nps_85_percent_of_the_share_is_no_short_payment(kind):
    """A PA's or NP's second excision allowed $85: 85 percent of the half of its rate, the payer's rate for the clinician
    and its multiple-procedure cut together. No short payment (the audit read it $115 short of the full rate)."""
    c = kind.conn
    _rates(c)
    _day(c, 31, [_first(), _second(85)])
    r, lines, _w = _short(kind)
    assert lines == [], lines


def test_the_payers_rate_is_read_on_its_first_procedures(kind):
    """A procedure the payer cut as a later one is no evidence of its full rate: twenty claims paid the smaller excision
    $200 as their only procedure, fourteen more paid it $100 as their second, and fourteen paid it $100 alone under the
    payer's multiple-procedure reason (the day's larger procedure on another claim). The rate is $200 (twenty lines, all
    at it), as detection reads it on full-rate lines; read with either kind of cut line, no amount held 60% of the lines
    and the excision paid $140 as its claim's only procedure was never judged: it is $60 short."""
    c = kind.conn
    _rate(c, LES, LES_RATE, 20, start=400, charge=LES_CHARGE)
    _rate(c, EXC, EXC_RATE, 20, start=500, charge=EXC_CHARGE)
    for i in range(14):
        _day(c, 600 + i, [_first(), _second(100)], svc="2026-02-01", paid_on="2026-02-05")
        _day(c, 700 + i, [_second(100)], svc="2026-02-01", paid_on="2026-02-05")
    _day(c, 31, [_second(140, cut=False)])
    r, lines, _w = _short(kind)
    assert lines == [(_key(31, LES), 6000)], lines


def test_a_later_procedure_of_a_plan_is_held_to_its_plans_own_rate_and_share(kind):
    """An employer group (REF*1L) pays the smaller excision its own rate: $160 on six claims where it was the only
    procedure; on six more it was the second, allowed $80, half of the group's rate. Its second excision allowed $64 (40%
    of the group's rate) is $16 short of the group's half: never $36 short of the payer's half of $200, nor $96 short of
    the group's full rate. One allowed $72 (45% of the group's rate) is the group's cut. (Read with its second
    procedures, the group had no rate of its own.)"""
    c = kind.conn
    _rates(c)
    for i in range(6):
        _visit(c, 600 + i, LES, 160, charge=LES_CHARGE, group="BIG001")
        _day(c, 700 + i, [_first(), _second(80)], group="BIG001")
    _day(c, 31, [_first(), _second(64)], group="BIG001")
    _day(c, 32, [_first(), _second(72)], group="BIG001")
    r, lines, _w = _short(kind)
    assert lines == [(_key(31, LES), 1600)], lines


# ============================================================================== SP6: a rate too few lines show
THIN_CASES = {
    # case: lines the payer allowed the destruction its $100 (the line judged, allowed $80, is one more of its lines); the
    # gap the line leaves; the lines counted apart
    "twenty_five_lines": (25, 2000, 0),
    "twenty_lines_with_the_line_judged": (19, 2000, 0),
    "nineteen_lines_with_the_line_judged": (18, 0, 1),
    "sixteen_lines": (15, 0, 1),
}


@pytest.mark.parametrize("case", sorted(THIN_CASES))
def test_a_line_short_of_a_rate_fewer_than_twenty_lines_show_is_counted_apart_never_a_gap(kind, case):
    """Detection calls no line short on a rate fewer than 20 of the payer's clean lines back (_backed: trace finding T-N4,
    the owner's rule on rate evidence), so it lists none of them. Testcare allowed 17110 $100 on fifteen lines and $80 on
    one: the audit read a rate from 8 lines and counted the $80 line $20 short, money no list holds. A rate fewer than
    20 lines show now proves no line short: the line is counted apart, with the $20 it falls short of that rate (the
    row's note), never in the gap. With twenty lines or more (the line judged among them) the rate is proven and the
    line is $20 short."""
    c = kind.conn
    n, gap, apart = THIN_CASES[case]
    _rate(c, "17110", 100, n, start=400, charge=180)
    _visit(c, 31, "17110", 80, charge=180)
    r, lines, words = _short(kind)
    assert lines == ([(_key(31, "17110"), gap)] if gap else []), (case, lines)
    assert (r.get("thin_rate_n"), r.get("thin_rate_cents")) == (apart, 2000 * apart), (case, r)
    if apart:
        assert ("1 line below a rate fewer than 20 of the payer's own lines show, or under 60% of them: up to $20 short. Too "
                "few lines prove that rate, so nothing proves it short: not counted.") in words, words
    else:
        assert "fewer than 20" not in words, words


PROOF_CASES = {
    # case: the modifiers of more of the payer's destructions, how many, what they were allowed; the gap the line judged
    # (plain, allowed $80 of the $100 rate fifteen plain lines show) leaves; the lines counted apart
    "ten_naming_a_distinct_lesion": (["59"], 10, 100, 2000, 0),
    "ten_naming_a_side_and_a_distinct_lesion": (["RT", "XS"], 10, 100, 2000, 0),
    "four_naming_a_distinct_lesion": (["59"], 4, 100, 2000, 0),        # twenty lines with the line judged
    "three_naming_a_distinct_lesion": (["59"], 3, 100, 0, 1),          # nineteen
    "ten_reduced_services": (["52"], 10, 100, 0, 1),                    # priced apart: no proof of the rate
    "ten_at_another_amount": (["59"], 10, 60, 0, 1),                    # $100 on fifteen of twenty-six lines: 58%
}


@pytest.mark.parametrize("case", sorted(PROOF_CASES))
def test_a_rate_is_proven_by_the_payers_lines_under_a_modifier_that_does_not_price_them(kind, case):
    """Detection proves a payer's rate on all its clean first procedures of the code (_rate_line, _backed): those with no
    modifier and those under one that does not price the service apart (59 or XS for a distinct lesion, RT for a side,
    25 for a visit beside a procedure), and it needs twenty of them, 60% of them at the rate (FULL_SHARE). Testcare
    allowed 17110 $100 on fifteen plain lines: with ten more naming a distinct lesion or a side, allowed $100 too, a
    plain line allowed $80 is $20 short of a rate twenty-six lines prove, and detection lists it. The audit counted the
    plain lines only, sixteen, and called the rate thin: the line was counted apart and an item listing it left the
    measure. Four more make twenty with the line judged: proven; three make nineteen: not. Lines the payer prices apart
    (a reduced service, 52) prove nothing, and ten at $60 leave $100 on fifteen of twenty-six lines, under 60%: no rate
    is proven (detection lists nothing), and the line is counted apart, never a gap."""
    c = kind.conn
    mods, more, paid, gap, apart = PROOF_CASES[case]
    _rate(c, "17110", 100, 15, start=400, charge=180)
    _rate(c, "17110", paid, more, start=500, charge=180, mods=mods)
    _visit(c, 31, "17110", 80, charge=180)
    r, lines, _w = _short(kind)
    assert lines == ([(_key(31, "17110"), gap)] if gap else []), (case, lines)
    assert (r.get("thin_rate_n") or 0, r.get("thin_rate_cents") or 0) == (apart, 2000 * apart), (case, r)


@pytest.mark.parametrize("listed", [False, True])
def test_a_rate_proven_with_visits_beside_a_procedure_holds_a_plain_visit(kind, listed):
    """Testcare allowed 99213 $90 on fifteen plain visits and on ten more beside a procedure (modifier 25): twenty-six
    lines prove the rate, and detection lists a plain visit allowed $70 $20 short. The audit called the rate thin: the
    line was counted apart, and with detection's item on it the listed $20 left the measure. It is $20 short: a gap with
    no item, listed with one."""
    c = kind.conn
    _rate(c, "99213", 90, 15, start=400)
    _rate(c, "99213", 90, 10, start=500, mods=["25"])
    _visit(c, 31, "99213", 70)
    if listed:
        add_item(c, "F-mod-031", signal="UNDERPAID_VS_OWN_RATE", category="underpayment",
                 patient_control_number="ZZ00T0031C001", service_date=SP_SVC, procedure_code="99213", payment_date=SP_PAID,
                 expected_cents=9000, shortfall_cents=2000, paid_cents=7000)
    r, lines, _w = _short(kind)
    assert (r["listed_n"], r["listed_cents"], r["gap_n"], r["gap_cents"]) == ((1, 2000, 0, 0) if listed else (0, 0, 1, 2000)), r
    assert not r.get("thin_rate_n"), r


def test_a_rate_most_of_the_payers_lines_do_not_show_proves_no_line_short(kind):
    """A rate needs 60% of the payer's clean lines of the code, those under a modifier that does not price them among
    them, however many show it. Testcare allowed 99213 $90 on twenty-five plain visits and $45 on twenty beside a
    procedure (modifier 25: its cut of such visits): $90 is on twenty-five of forty-six lines, 54%, and detection reads
    no rate it can prove, so it lists a plain visit allowed $70 nowhere. The audit read the plain visits only and counted
    the line $20 short, in the gap. It is counted apart now, and the page says why."""
    c = kind.conn
    _rate(c, "99213", 90, 25, start=400)
    _rate(c, "99213", 45, 20, start=500, mods=["25"])
    _visit(c, 31, "99213", 70)
    r, lines, words = _short(kind)
    assert lines == [] and (r["gap_n"], r.get("thin_rate_n"), r.get("thin_rate_cents")) == (0, 1, 2000), (lines, r)
    assert ("1 line below a rate fewer than 20 of the payer's own lines show, or under 60% of them: up to $20 short."
            in words), words


def test_the_payers_later_procedures_never_prove_its_rate(kind):
    """Detection reads and proves a rate on first procedures only. Testcare allowed the smaller excision its $200 on
    fifteen claims of its own and on ten more as the second procedure beside the larger excision: sixteen first
    procedures (the line judged among them) prove nothing, so one allowed $160 is counted apart ($40), never a gap."""
    c = kind.conn
    _rate(c, LES, LES_RATE, 15, start=400, charge=LES_CHARGE)
    _rate(c, EXC, EXC_RATE, 60, start=500, charge=EXC_CHARGE)
    for i in range(10):
        _day(c, 700 + i, [_first(), _second(LES_RATE)])
    _visit(c, 31, LES, 160, charge=LES_CHARGE)
    r, lines, _w = _short(kind)
    assert lines == [] and (r.get("thin_rate_n"), r.get("thin_rate_cents")) == (1, 4000), (lines, r)


@pytest.mark.parametrize("rate_lines", [8, 7])
def test_a_rate_is_still_read_on_eight_lines_or_more(kind, rate_lines):
    """The audit still reads a rate on eight lines or more (60% of them at one amount), to count apart the lines short of
    it: the smaller excision's $200 rate on eight claims holds a second excision allowed $80 (40%) $20 short of its half,
    counted apart. On seven claims no rate is read, and nothing is counted. (A later procedure is judged here: an odd
    amount on one of so few first procedures is a tenth of them, another schedule of the payer's.)"""
    c = kind.conn
    _rate(c, LES, LES_RATE, rate_lines, start=400, charge=LES_CHARGE)
    _rate(c, EXC, EXC_RATE, 60, start=500, charge=EXC_CHARGE)
    _day(c, 31, [_first(), _second(80)])
    r, lines, _w = _short(kind)
    apart = 1 if rate_lines == 8 else 0
    assert lines == [] and (r.get("thin_rate_n"), r.get("thin_rate_cents")) == (apart, 2000 * apart), (rate_lines, lines, r)


def test_a_rate_fewer_than_twenty_lines_show_proves_no_line_an_item_lists_either(kind):
    """A line short of a rate fewer than 20 lines show is counted apart even where an item lists it (one an earlier
    release made): no rule proves it short, so it is never counted as listed money either."""
    c = kind.conn
    _rate(c, "17110", 100, 15, start=400, charge=180)
    _visit(c, 31, "17110", 80, charge=180)
    add_item(c, "F-thin-031", signal="UNDERPAID_VS_OWN_RATE", category="underpayment", patient_control_number="ZZ00T0031C001",
             service_date=SP_SVC, procedure_code="17110", payment_date=SP_PAID, expected_cents=10000, shortfall_cents=2000,
             paid_cents=8000)
    kind.reopen()
    r = audit(kind.conn, SP_TODAY)["rows"]["short_payments"]
    assert (r["listed_n"], r["gap_n"], r["thin_rate_n"], r["thin_rate_cents"]) == (0, 0, 1, 2000), r


def test_a_line_short_of_a_rate_too_few_lines_show_past_its_window_is_not_counted_apart(kind, monkeypatch):
    """A line short of a rate fewer than 20 lines show whose window has closed is not counted apart, and never past its
    window either: nothing proves it short."""
    every_limit_confirmed(monkeypatch)
    c = kind.conn
    _rate(c, "17110", 100, 15, start=400, charge=180)
    _visit(c, 31, "17110", 80, charge=180)
    deadline = sc._appeal_end("Testcare Health", "other", SP_PAID, SP_SVC, **TC, paid=True)
    kind.reopen()
    a = audit(kind.conn, plus(deadline, 10))
    r = a["rows"]["short_payments"]
    assert not r.get("thin_rate_n") and r["gap_n"] == 0 and not (a.get("past_window") or {}).get("short_payments"), r


def test_a_facility_rate_too_few_lines_show_counts_its_lines_apart(kind):
    """The payer's facility rate for 11102 is $70 on twelve facility lines (and its office rate $100 on sixty): too few
    to prove it. A facility line allowed $50 is counted apart as short of a rate too few lines show ($20), never a gap,
    and never as a line with no facility rate of its own."""
    c = kind.conn
    _rate(c, "11102", 100, 60, start=400, pos="11")
    _rate(c, "11102", 70, 12, start=500, pos="22")
    _visit(c, 31, "11102", 50, pos="22")
    r, lines, _w = _short(kind)
    assert lines == [] and (r.get("thin_rate_n"), r.get("thin_rate_cents")) == (1, 2000), (lines, r)
    assert not r.get("no_facility_rate_n"), r


def test_a_later_procedure_short_of_its_share_of_a_rate_too_few_lines_show_is_counted_apart(kind):
    """The smaller excision's $200 rate rests on fifteen lines: too few to prove it. A second excision allowed $80 (40%)
    is $20 short of its half of that rate: counted apart, never a gap (detection lists no multiple-procedure item on a
    rate fewer than 20 lines back)."""
    c = kind.conn
    _rate(c, LES, LES_RATE, 15, start=400, charge=LES_CHARGE)
    _rate(c, EXC, EXC_RATE, 60, start=500, charge=EXC_CHARGE)
    _day(c, 31, [_first(), _second(80)])
    r, lines, _w = _short(kind)
    assert lines == [] and (r.get("thin_rate_n"), r.get("thin_rate_cents")) == (1, 2000), (lines, r)


def test_a_facility_line_with_no_facility_rate_is_counted_apart_as_such_whatever_its_office_rate_rests_on(kind):
    """A facility line whose payer has no facility rate of its own is counted apart as such, even where the office rate
    it falls below rests on fewer than 20 lines: the setting is why nothing proves it short, and it is counted once."""
    c = kind.conn
    _rate(c, "11102", 100, 15, start=400, pos="11")
    _visit(c, 31, "11102", 70, pos="22")
    r, lines, _w = _short(kind)
    assert lines == [] and (r.get("no_facility_rate_n"), r.get("no_facility_rate_cents")) == (1, 3000), (lines, r)
    assert not r.get("thin_rate_n"), r
