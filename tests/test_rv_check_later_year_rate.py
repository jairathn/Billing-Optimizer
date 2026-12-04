"""Release check of wip/rv-fix (review C's note): no line is called short against a payer's rate of a later year than its
service's, on every rule that compares a line with a rate.

Commit 584f8b6: a payer's rate of a later year (none of its own for the service's year or the year before, _yardstick's
later_year mark) sizes a line, and its basis says which year it comes from, but no line is called short against it. The
underpayment loop follows that: no item is made, and an item an earlier release listed so leaves by the route the
self-check knows (Detector.retired, counter later_year_rate), while an item a person worked stays. Three other rules
read the same rate without the mark:
  - remark N22 on a procedure (CODE_CHANGED): a biopsy the payer paid its own 2025 amount was listed short of its 2026
    rate, the item's own basis saying "not called short against it";
  - a level reason or remark on a visit (DOWNCODE_LEVEL_REDUCED), where the payer gives no level adjustment of its own:
    a 99214 paid its own 2025 amount was listed "paid at a reduced level" against the 2026 rate;
  - a payer's routine share for third and later procedures (MPPR_POLICY): each such procedure under half the payer's
    rate counted in the item's dollars, a 2025 procedure against half the 2026 rate.
Each now follows the underpayment loop's rule. A visit paid exactly the payer's own rate for a lower level
(DOWNCODE_RATE, and a level-reduced visit paid so) is a downcode on the payer's own year: it stays listed, sized by the
later year's rate, and its evidence now says which rate and year its amount rests on, in the underpayment items' keys and
words ('basis', 'usual_share', 'usual_n'). Every name, number and amount is invented. Both store kinds (the server's
file store and the compact image the serverless cycle holds in memory)."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import _fid  # noqa: E402
from tests.test_sizes_and_rates import World, clean, clm, sv  # noqa: E402

LATER_WORDS = "none of its own for 2025, so the line is sized by its 2026 rate"
MONEY = "category IN ('underpayment', 'downcoding')"


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    for k in ("VERCEL", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_LEDGER", "REMITWATCH_TODAY"):
        monkeypatch.delenv(k, raising=False)


def _listed(w: World, where: str = MONEY) -> list[tuple]:
    return [(r["signal"], r["patient_control_number"], r["expected_cents"], r["shortfall_cents"], r.get("work_state"), r["ev"].get("basis"))
            for r in w.rows(where)]


def _old_listed(w: World, pc: str, code: str, signal: str, shortfall: int, notes: str | None = None) -> str:
    """The downcoding item an earlier release made for this line, open on Work now (as that release's run stored it)."""
    lk, ck, dos = w.store.conn.execute("SELECT line_key, claim_key, service_date FROM lines WHERE patient_control_number=? AND procedure_code=?",
                                       (pc, code)).fetchone()
    fid = _fid(signal, lk)
    w.store.conn.execute("""INSERT OR REPLACE INTO findings (finding_id, signal, category, severity, actionable, title, line_key, claim_key,
                            patient_control_number, payer_group, procedure_code, service_date, expected_cents, shortfall_cents, status,
                            notes, stale, work_state, first_seen, last_seen)
                            VALUES (?, ?, 'downcoding', 'medium', 'review', ?, ?, ?, ?, 'Anthem / BCBS', ?, ?, ?, ?, 'open', ?, 0,
                                    'work_now', '2026-01-05', '2026-01-05')""",
                         (fid, signal, f"{code} paid less than usual", lk, ck, pc, code, dos, shortfall * 10, shortfall, notes))
    w.store.conn.commit()
    return fid


# ---------------------------------------------------------------------------------------------------- remark N22 (CODE_CHANGED)
def _n22_world(tmp_path, kind: str, own_2025: bool) -> World:
    """The reviewer's case: the payer's 2026 rate for a biopsy 11102 is $112.74 (25 claims). A biopsy of December 2025 with
    remark N22 was paid $105.00 (its own 2025 amount, also paid on a twin claim with no remark). `own_2025`: the payer's own
    2025 rate of $105.00 is on file (25 claims)."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 25, "11102", "150.00", "112.74", dos="20260112"), "20260130")
    if own_2025:
        w.remit(clean(300, 25, "11102", "150.00", "105.00", dos="20250612"), "20250630")
    n22 = clm("CB0000900C017", "1", "150.00", "105.00",
              sv("11102", "150.00", "105.00", "105.00", "1", "CAS*CO*45*45.00~LQ*HE*N22~", dos="20251215"), i=900, dos="20251215")
    twin = clm("CB0000901C017", "1", "150.00", "105.00",
               sv("11102", "150.00", "105.00", "105.00", "1", "CAS*CO*45*45.00~", dos="20251216"), i=901, dos="20251216")
    w.remit([n22, twin], "20251231")
    w.run(today="2026-02-15")
    return w


def test_an_n22_line_paid_its_own_years_amount_is_not_called_short_against_the_next_years_rate(tmp_path, kind):
    w = _n22_world(tmp_path, kind, own_2025=False)
    got = _listed(w)
    w.store.close()
    assert got == [], got


def test_n22_control_with_the_payers_own_2025_rate_nothing_is_listed(tmp_path, kind):
    w = _n22_world(tmp_path, kind, own_2025=True)
    got = _listed(w)
    w.store.close()
    assert got == [], got


def test_an_n22_line_short_of_its_own_years_rate_is_still_listed(tmp_path, kind):
    """Control: with the payer's own 2025 rate of $105.00 on file, an N22 biopsy of December 2025 paid $95.00 is $10.00 short
    of it: one CODE_CHANGED item, held to the 2025 rate."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 25, "11102", "150.00", "112.74", dos="20260112"), "20260130")
    w.remit(clean(300, 25, "11102", "150.00", "105.00", dos="20250612"), "20250630")
    w.remit([clm("CB0000900C017", "1", "150.00", "95.00",
                 sv("11102", "150.00", "95.00", "95.00", "1", "CAS*CO*45*55.00~LQ*HE*N22~", dos="20251215"), i=900, dos="20251215")],
            "20251231")
    w.run(today="2026-02-15")
    got = [(r["signal"], r["patient_control_number"], r["expected_cents"], r["shortfall_cents"]) for r in w.rows(MONEY)]
    w.store.close()
    assert got == [("CODE_CHANGED", "CB0000900C017", 10500, 1000)], got


# ------------------------------------------------------------------------------------- a visit's level (DOWNCODE_LEVEL_REDUCED)
def _visit_world(tmp_path, kind: str, cas: str, own_2025: bool = False, lower_2025: bool = False) -> World:
    """The reviewer's case: the payer's 2026 rate for 99214 is $127.00 (25 visits). A 99214 of December 2025 was allowed
    $118.00, with `cas` (its adjustments and remarks). `own_2025`: the payer's own 2025 rate for 99214, $118.00, is on file;
    `lower_2025`: its own 2025 rate for 99213 is $118.00 (25 visits)."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 25, "99214", "223.65", "127.00", dos="20260112"), "20260130")
    if own_2025:
        w.remit(clean(300, 25, "99214", "223.65", "118.00", dos="20250612"), "20250630")
    if lower_2025:
        w.remit(clean(400, 25, "99213", "156.66", "118.00", dos="20250612"), "20250630")
    w.remit([clm("CB0000900C017", "1", "223.65", "118.00", sv("99214", "223.65", "118.00", "118.00", "1", cas, dos="20251215"),
                 i=900, dos="20251215")], "20251231")
    w.run(today="2026-02-15")
    return w


@pytest.mark.parametrize("remark", ["M25", "N22"])
def test_a_visit_paid_its_own_years_amount_is_not_called_reduced_against_the_next_years_rate(tmp_path, kind, remark):
    w = _visit_world(tmp_path, kind, f"CAS*CO*45*105.65~LQ*HE*{remark}~")
    got = _listed(w)
    w.store.close()
    assert got == [], got


@pytest.mark.parametrize("remark", ["M25", "N22"])
def test_level_control_with_the_payers_own_2025_rate_nothing_is_listed(tmp_path, kind, remark):
    w = _visit_world(tmp_path, kind, f"CAS*CO*45*105.65~LQ*HE*{remark}~", own_2025=True)
    got = _listed(w)
    w.store.close()
    assert got == [], got


def test_a_visit_reduced_by_the_payers_own_level_adjustment_is_still_listed_at_that_adjustment(tmp_path, kind):
    """Control: the payer's own level-of-care adjustment (CO-186, $5.00) sizes the item, not the later year's rate: the visit
    is still listed, short exactly that adjustment."""
    w = _visit_world(tmp_path, kind, "CAS*CO*45*100.65**186*5.00~")
    got = [(r["signal"], r["expected_cents"], r["shortfall_cents"], r["ev"].get("level_adjustment_cents")) for r in w.rows(MONEY)]
    w.store.close()
    assert got == [("DOWNCODE_LEVEL_REDUCED", 12300, 500, 500)], got


@pytest.mark.parametrize("remark", ["M25", ""])
def test_a_visit_paid_exactly_the_lower_levels_own_rate_is_a_downcode_sized_by_the_later_year_and_says_so(tmp_path, kind, remark):
    """A 99214 of December 2025 allowed $118.00, exactly the payer's own 2025 rate for 99213 (25 visits), with or without a
    level remark: a downcode on the payer's own year (the visit was paid as the lower level). It stays listed, sized by the
    payer's 2026 rate for 99214 ($127.00; it has none of its own for 2025), and its evidence says which rate and year its
    amount rests on, in the keys and words of the underpayment items. A level remark does not change the verdict."""
    w = _visit_world(tmp_path, kind, "CAS*CO*45*105.65~" + (f"LQ*HE*{remark}~" if remark else ""), lower_2025=True)
    rows = w.rows(MONEY)
    w.store.close()
    got = [(r["signal"], r["expected_cents"], r["shortfall_cents"], r["ev"].get("paid_like")) for r in rows]
    want_sig = "DOWNCODE_LEVEL_REDUCED" if remark else "DOWNCODE_RATE"
    assert got == [(want_sig, 12700, 900, "99213")], got
    ev = rows[0]["ev"]
    assert "Anthem / BCBS usual 2026 rate for 99214" in ev["basis"] and LATER_WORDS in ev["basis"], ev


# ------------------------------------------------------------------------------------------------------------ DOWNCODE_RATE
def test_a_downcode_sized_by_the_next_years_rate_says_which_rate_and_year(tmp_path, kind):
    """The reviewer's case: a 99214 of December 2025 allowed $89.00, exactly the payer's own 2025 rate for 99213 (25 visits).
    The item stays, sized by the payer's 2026 rate for 99214 ($127.00, short $38.00); its evidence says so, as an
    underpayment item's does: the rate, its year, how many lines and what share of them it rests on."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 25, "99214", "223.65", "127.00", dos="20260112"), "20260130")
    w.remit(clean(300, 25, "99213", "156.66", "89.00", dos="20250612"), "20250630")
    w.remit([clm("CB0000901C017", "1", "223.65", "89.00", sv("99214", "223.65", "89.00", "89.00", "1", "CAS*CO*45*134.65~",
                                                               dos="20251216"), i=901, dos="20251216")], "20251231")
    w.run(today="2026-02-15")
    item = w.one("signal='DOWNCODE_RATE'")
    w.store.close()
    assert (item["expected_cents"], item["shortfall_cents"]) == (12700, 12700 - 8900), item
    ev = item["ev"]
    basis = str(ev.get("basis") or "")
    assert "2026" in basis and "2025" in basis, ("the item is sized by the payer's 2026 rate and its evidence says nothing of it", ev)
    assert basis.startswith("Anthem / BCBS usual 2026 rate for 99214 (") and LATER_WORDS in basis, basis
    assert ev.get("usual_n") == 25 and ev.get("usual_share") == 1.0 and ev.get("paid_like") == "99213", ev


def test_a_downcode_on_its_own_years_rate_names_that_rate(tmp_path, kind):
    """Control: with the payer's own 2025 rate for 99214 on file ($120.00), the same visit is sized by it, and its basis
    names it and no later year."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 25, "99214", "223.65", "127.00", dos="20260112"), "20260130")
    w.remit(clean(200, 25, "99214", "223.65", "120.00", dos="20250612"), "20250630")
    w.remit(clean(300, 25, "99213", "156.66", "89.00", dos="20250612"), "20250630")
    w.remit([clm("CB0000901C017", "1", "223.65", "89.00", sv("99214", "223.65", "89.00", "89.00", "1", "CAS*CO*45*134.65~",
                                                               dos="20251216"), i=901, dos="20251216")], "20251231")
    w.run(today="2026-02-15")
    item = w.one("signal='DOWNCODE_RATE'")
    w.store.close()
    assert (item["expected_cents"], item["shortfall_cents"]) == (12000, 12000 - 8900), item
    assert item["ev"]["basis"].startswith("Anthem / BCBS usual 2025 rate for 99214 (") and "2026" not in item["ev"]["basis"], item["ev"]


# ---------------------------------------------------------------------------------- an item an earlier release listed so
@pytest.mark.parametrize("case", ["n22", "level"])
def test_an_item_listed_against_the_next_years_rate_leaves_by_a_known_route_and_a_worked_one_stays(tmp_path, kind, case):
    """An earlier release listed the N22 biopsy (CODE_CHANGED, $7.74 short) or the M25 visit (DOWNCODE_LEVEL_REDUCED, $9.00
    short) against the payer's 2026 rate. These rules no longer make it: it leaves Work now by the retired route, with the
    counter that holds it, as the underpayment loop's one-offs do, never kept as an item that vanished for no reason. With a
    person's note on it, it stays listed, the note intact."""
    if case == "n22":
        w, pc, code, signal, short = _n22_world(tmp_path, kind, own_2025=False), "CB0000900C017", "11102", "CODE_CHANGED", 774
    else:
        w, pc, code, signal, short = _visit_world(tmp_path, kind, "CAS*CO*45*105.65~LQ*HE*M25~"), "CB0000900C017", "99214", \
            "DOWNCODE_LEVEL_REDUCED", 900
    fid = _old_listed(w, pc, code, signal, short)
    det = w.run(today="2026-02-15")
    assert det.retired.get(fid) == "later_year_rate", det.retired
    assert det.ema_counts.get("later_year_rate", 0) >= 1, dict(det.ema_counts)
    row = w.store.conn.execute("SELECT stale, work_state FROM findings WHERE finding_id=?", (fid,)).fetchone()
    assert row is None or row["stale"] or row["work_state"] not in ("work_now", "waiting"), dict(row)
    assert (det.selfcheck or {}).get("kept", 0) == 0, det.selfcheck
    w.store.conn.execute("DELETE FROM findings WHERE finding_id=?", (fid,))
    w.store.conn.commit()
    fid = _old_listed(w, pc, code, signal, short, notes="Asked the payer to reprocess")
    det = w.run(today="2026-02-15")
    row = w.store.conn.execute("SELECT stale, work_state, notes FROM findings WHERE finding_id=?", (fid,)).fetchone()
    w.store.close()
    assert fid not in det.retired, det.retired
    assert row is not None and row["notes"] == "Asked the payer to reprocess"
    assert not row["stale"] and row["work_state"] in ("work_now", "waiting"), dict(row)


# --------------------------------------------------------------------------------- a payer's routine share (MPPR_POLICY)
def _day(i: int, dos: str, mohs: str, repair: str, biopsy: str) -> str:
    """One claim of three procedures on one day: Mohs 17311, a repair 12032 and a biopsy 11102, allowed as given."""
    lines = (sv("17311", "900.00", mohs, mohs, "1", f"CAS*CO*45*{900 - float(mohs):.2f}~", dos=dos)
             + sv("12032", "400.00", repair, repair, "1", f"CAS*CO*45*{400 - float(repair):.2f}~", dos=dos)
             + sv("11102", "150.00", biopsy, biopsy, "1", f"CAS*CO*45*{150 - float(biopsy):.2f}~", dos=dos))
    paid = f"{float(mohs) + float(repair) + float(biopsy):.2f}"
    return clm(f"CB{i:07d}C017", "1", "1450.00", paid, lines, i=i, dos=dos)


def test_a_payers_routine_share_for_later_procedures_counts_none_short_against_the_next_years_rate(tmp_path, kind):
    """The payer's 2026 rates: Mohs 17311 $600.00, a repair 12032 $200.00, a biopsy 11102 $80.00 (25 claims each). On 16
    days of 2026 with all three, it allows the repair half its rate and the biopsy a quarter ($20.00): its routine share for
    third and later procedures is 25 percent, below the standard 50 (MPPR_POLICY), each such biopsy $20.00 short of half its
    rate. On two days of December 2025 it allowed the same amounts; it has no 2025 or 2024 rates of its own, so their biopsy
    is held to its 2026 rate, and is not called short against it: the item counts the 16 biopsies of 2026 only."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 25, "17311", "900.00", "600.00", dos="20260112") + clean(200, 25, "12032", "400.00", "200.00", dos="20260112")
            + clean(300, 25, "11102", "150.00", "80.00", dos="20260112"), "20260130")
    w.remit([_day(500 + i, "20260302", "600.00", "100.00", "20.00") for i in range(16)], "20260320")
    w.remit([_day(600 + i, "20251215", "600.00", "100.00", "20.00") for i in range(2)], "20251231")
    det = w.run(today="2026-04-15")
    gap, codes, n, left = det._mppr_policy_gap("Anthem / BCBS")
    pol = w.one("signal='MPPR_POLICY'")
    w.store.close()
    assert det.mppr.get(("Anthem / BCBS", 3), {}).get("pct") == 0.25, det.mppr
    assert (gap, codes, n, left) == (16 * 2000, ["11102"], 16, None), (gap, codes, n, left)
    assert pol["shortfall_cents"] == 16 * 2000 and pol["ev"]["lines_below_half"] == 16, (pol["shortfall_cents"], pol["ev"])
