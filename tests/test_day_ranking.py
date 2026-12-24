"""
Procedures of one person's day on separate claims (detect.Detector._settle_mppr_candidates, _rank_day,
_every_procedure_cut): the review of the top 600 Work now items of 2026-12-01, clusters K12 and K13.

K12: a second procedure rightly paid at the payer's share was listed short because the day's higher-valued procedure was
not found or not weighed. The day is now the person's procedures that day on every claim and setting, with the same
clinician (or the group, where a claim names no clinician), the same payer: the same person is the same bill, or the
same member number with the same first name, or the same whole name (a member id written with a suffix on one remittance
splits nothing). Each line is ranked by its own setting's rate (a claim billed from a surgery center and allowed the
payer's facility rate, or its share of it, is a facility line, whatever place of service its remittance echoes). And the
day is judged by its total: a line is short only when the day is short, never because the payer took the second
procedure's reduction from another line. An item the old rule listed that the day now settles leaves the list by a route
the self-check knows (Detector.retired), unless a person worked it (then it stays, with their work).

K13: every procedure of the day cut to the second-procedure share. The item names the top procedure's claim and line and
lists its missing half, sized from the payer's own rate for its setting and its service year (that year's rate record, or
three or more of that year's lines agreeing on it, its halves counted), never another year's. Only where the top
procedure's rate is weak does the item fall back to the lesser of the two missing halves, on the other line, and its
title says so. The item keeps its id when it moves to the top procedure's line, so a person's work on it stays with it.

The EMA side of K12: a line only EMA shows, denied in part (a small non-routine write-off), whose payer paid it at its
second-procedure share beside a higher procedure it paid in full on the same EMA claim, is paid, not denied
(ema_checks.ema_denials ranks the claim's procedures of the day).

Every name, member number, NPI, claim id, amount and date here is invented. Each detection test runs on the server's store
file and on the compact in-memory store the serverless cycle analyses.
"""
from __future__ import annotations

import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import _fid  # noqa: E402
from tests.test_plan_rates import DR, World, _site_837, claim, many, pcn, types, visit  # noqa: E402
from tests.test_sizes_and_rates import DOC, sv  # noqa: E402

DOC2 = "1555555553"         # another invented physician
HUM = dict(payer="HUMANA", payer_id="HUMTEST")
MONEY_SIGNALS = "('UNDERPAID_VS_OWN_RATE', 'SECOND_RATE', 'MPPR_EXCESS')"


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def short_items(w: World) -> list[tuple]:
    """The rate items listed: (signal, claim id, code, expected, shortfall)."""
    return sorted((r["signal"], r["patient_control_number"], r["procedure_code"], r["expected_cents"], r["shortfall_cents"])
                  for r in w.rows(f"signal IN {MONEY_SIGNALS}"))


def line_key(w: World, i: int, code: str) -> str:
    return w.store.conn.execute("SELECT line_key FROM lines WHERE patient_control_number=? AND procedure_code=? ORDER BY line_key",
                                (pcn(i), code)).fetchone()[0]


def no_clinician(c: str) -> str:
    """The claim with no rendering clinician named (no NM1*82): billed under the group, which the payee NPI names."""
    head, rest = c.split("NM1*82*", 1)
    return head + rest.split("~", 1)[1]


def other_first(c: str, pat: int, first: str) -> str:
    """The claim naming the patient's first name another way (the remittance's NM1*QC)."""
    return c.replace(f"NM1*QC*1*PATIENT*P{pat:05d}*", f"NM1*QC*1*PATIENT*{first}*")


# ==================================================================================================== K12: the day's members
def _anthem_day(w: World, repair_claim: str) -> None:
    types(w, (DOC, "127.80", DR, 1))
    w.remit(many(100, 100, "17311", "1500.00", "660.00"), "20260301")       # Anthem: 17311 $660.00 on 100 lines
    w.remit([visit(800, "17311", "1500.00", "330.00", pat=800, dos="20260302"), repair_claim], "20260410")


def test_a_mohs_at_half_beside_a_repair_paid_in_full_under_a_suffixed_member_id_is_the_payers_share(tmp_path, kind):
    """The review's 5e2bd146 and a3613c56 (K12). One person, one day, one clinician: the office claim's 17311 allowed
    $330.00 (Anthem's rate $660.00 on 100 lines) and the surgery center's 14021 allowed $743.19 in full, on a remittance
    that writes the member id with a two-digit suffix, the name the same. The 14021 is the day's higher-valued procedure:
    half is Anthem's share for the Mohs, nothing is owed. Before, the same-person key compared the member ids first, split
    the day in two and listed the Mohs $330 short."""
    w = World(tmp_path, kind)
    site = visit(801, "14021", "1200.00", "743.19", pat=800, dos="20260302", pos="24").replace("MI*M00000800~", "MI*M0000080001~")
    _anthem_day(w, site)
    w.run(today="2026-06-15")
    assert short_items(w) == []
    w.store.close()


def test_the_same_day_under_another_persons_name_still_leaves_the_mohs_short(tmp_path, kind):
    """A guard: the 14021 belongs to someone else (another first name, and the member id differs), so the Mohs at half is
    the day's only procedure and is listed $330 short."""
    w = World(tmp_path, kind)
    site = other_first(visit(801, "14021", "1200.00", "743.19", pat=800, dos="20260302", pos="24").replace(
        "MI*M00000800~", "MI*M0000080001~"), 800, "Q00800")
    _anthem_day(w, site)
    w.run(today="2026-06-15")
    assert short_items(w) == [("UNDERPAID_VS_OWN_RATE", pcn(800), "17311", 66000, 33000)]
    w.store.close()


@pytest.mark.parametrize("member, one_person", [
    ("M000008001", True),           # a person code of one digit after the member number
    ("M0000080002", True),          # of two digits
    ("M00000800123", False),        # three more characters: another number, not a person code
    ("M00000801", False),           # another member number of the same length
    ("Q55500800", False),           # another member number altogether
])
def test_the_same_whole_name_is_one_persons_day_only_under_a_related_member_number(tmp_path, kind, member, one_person):
    """Two people can share a name: the same whole name joins the day only where the member numbers are one person's
    (the same core, or one the other's with a person code of one or two digits after it). Under another member number the
    14021 is someone else's, and the Mohs at half is the day's only procedure: $330 short."""
    w = World(tmp_path, kind)
    site = visit(801, "14021", "1200.00", "743.19", pat=800, dos="20260302", pos="24").replace("MI*M00000800~", f"MI*{member}~")
    _anthem_day(w, site)
    w.run(today="2026-06-15")
    assert short_items(w) == ([] if one_person else [("UNDERPAID_VS_OWN_RATE", pcn(800), "17311", 66000, 33000)])
    w.store.close()


def _humana_second_rate_world(w: World) -> None:
    """Humana Medicare Advantage: 17311 $574.99 at the office, 14060 $662.44 there; five other patients' Mohs paid $287.50
    as second procedures beside a 14060 (so $287.50 is an amount the payer uses often: a routine-rate review groups a
    lone line at it)."""
    types(w, (DOC, "127.80", DR, 1))
    w.remit(many(100, 25, "17311", "900.00", "574.99", cfi="16", dos="20260105")
            + many(200, 25, "14060", "900.00", "662.44", cfi="16", dos="20260105"), "20260201", **HUM)
    days = []
    for k in range(5):
        days += [visit(300 + 2 * k, "17311", "900.00", "287.50", cfi="16", pat=300 + k, dos="20260303"),
                 visit(301 + 2 * k, "14060", "900.00", "662.44", cfi="16", pat=300 + k, dos="20260303")]
    w.remit(days, "20260320", **HUM)


def test_a_bill_answered_twice_under_two_spellings_of_the_first_name_is_one_patients_day(tmp_path, kind):
    """The review's 35d83208 (K12). One bill answered twice: first its 14060, paid in full ($662.44), on a remittance that
    spells the patient's first name another way; then its 17311, paid $287.50, half the payer's $574.99. One claim id is
    one patient: the 14060 is the day's higher-valued procedure and the half is the payer's share. Before, the two
    spellings made two people, and the lone half joined a routine-rate review (SECOND_RATE)."""
    w = World(tmp_path, kind)
    _humana_second_rate_world(w)
    w.remit([other_first(visit(800, "14060", "900.00", "662.44", cfi="16", pat=800, dos="20260302"), 800, "MARIE")], "20260405", **HUM)
    w.remit([visit(800, "17311", "900.00", "287.50", cfi="16", pat=800, dos="20260302")], "20260410", **HUM)
    w.run(today="2026-06-15")
    assert short_items(w) == []
    w.store.close()


def test_a_bill_whose_other_procedure_was_denied_still_lists_the_mohs_at_half(tmp_path, kind):
    """A guard: the bill's 14060 was denied (nothing paid ranks nothing), so the Mohs at half was the first procedure: listed
    short its half (as a one-off, or in the payer's routine-rate review of that amount)."""
    w = World(tmp_path, kind)
    _humana_second_rate_world(w)
    den = claim(800, sv("14060", "900.00", "0", None, "1", "CAS*CO*197*900.00~", "20260302"), "900.00", "0", pat=800, cfi="16",
                dos="20260302")
    w.remit([other_first(den, 800, "MARIE")], "20260405", **HUM)
    w.remit([visit(800, "17311", "900.00", "287.50", cfi="16", pat=800, dos="20260302")], "20260410", **HUM)
    w.run(today="2026-06-15")
    got = short_items(w)
    assert [(g[2], g[4]) for g in got] == [("17311", 28749)] and got[0][0] in ("UNDERPAID_VS_OWN_RATE", "SECOND_RATE"), got
    w.store.close()


def _ranked_by_setting_world(w: World) -> None:
    """Humana Medicare Advantage 2026: 17311 $585.12 at the office; 14060 $684.48 at the office and $516.92 at the surgery
    center (both the payer's own). The day: the office 17311 paid in full; on claim 801 a 14060 allowed $258.46, half the
    facility rate, whose remittance gives place of service 13 (an office setting)."""
    types(w, (DOC, "127.80", DR, 1))
    w.remit(many(100, 25, "17311", "900.00", "585.12", cfi="16") + many(200, 25, "14060", "900.00", "684.48", cfi="16")
            + many(240, 6, "14060", "900.00", "516.92", cfi="16", pos="24"), "20260301", **HUM)
    w.remit([visit(800, "17311", "900.00", "585.12", cfi="16", pat=800, dos="20260302"),
             visit(801, "14060", "900.00", "258.46", cfi="16", pat=800, dos="20260302", pos="13")], "20260410", **HUM)


def test_a_repair_billed_from_the_surgery_center_is_ranked_at_its_facility_rate(tmp_path, kind):
    """The review's c80cceb5 (K12). The 837 billed claim 801 from the surgery center (place of service 24) and the payer
    allowed exactly half its facility rate: a facility line, worth $516.92 at its own setting's rate, less than the Mohs. It
    was rightly the second procedure. Before, its remittance's place of service made it an office line worth $684.48, the
    day's top procedure, listed $426.02 short."""
    w = World(tmp_path, kind)
    _ranked_by_setting_world(w)
    _site_837(w, [(800, "11"), (801, "24")])
    w.run(today="2026-06-15")
    assert short_items(w) == []
    w.store.close()


def test_without_the_837_a_line_the_remittance_places_in_an_office_is_ranked_at_the_office_rate(tmp_path, kind):
    """A guard: with nothing saying claim 801 was billed from the surgery center, its 14060 is an office line, the day's
    top procedure ($684.48): short, but only by what the day as a whole is short (the Mohs was paid in full, $292.56 above
    a second procedure's share): $426.02 - $292.56 = $133.46."""
    w = World(tmp_path, kind)
    _ranked_by_setting_world(w)
    w.run(today="2026-06-15")
    assert short_items(w) == [("UNDERPAID_VS_OWN_RATE", pcn(801), "14060", 68448, 13346)]
    w.store.close()


def _spread_world(w: World, repair_allowed: str) -> None:
    """Humana Medicare Advantage 2026: 17311 $585.12 at the office, 14040 $491.64 at the surgery center. The day: the
    office 17311 allowed $339.31 and the surgery center's 14040 allowed `repair_allowed`."""
    types(w, (DOC, "127.80", DR, 1))
    w.remit(many(100, 25, "17311", "900.00", "585.12", cfi="16") + many(200, 6, "14040", "1500.00", "491.64", cfi="16", pos="24"),
            "20260301", **HUM)
    w.remit([visit(800, "17311", "900.00", "339.31", cfi="16", pat=800, dos="20260302"),
             visit(801, "14040", "1500.00", repair_allowed, cfi="16", pat=800, dos="20260302", pos="24")], "20260410", **HUM)


def test_a_day_paid_in_full_plus_half_is_not_short_when_the_payer_spreads_the_cut(tmp_path, kind):
    """The review's 2be8ea08 (K12). The payer paid the day $830.95: the Mohs $339.31 and the 14040 $491.64, its full rate.
    That is the top procedure's full rate plus half the other's ($585.12 + $245.82): the payer took the 14040's reduction
    from the Mohs line. The day is not short, so no line is. Before, the Mohs was listed $245.81 short on its own."""
    w = World(tmp_path, kind)
    _spread_world(w, "491.64")
    w.run(today="2026-06-15")
    assert short_items(w) == []
    w.store.close()


def test_a_day_short_by_the_tops_missing_part_lists_it(tmp_path, kind):
    """A guard: the 14040 paid at its share ($245.82) and the Mohs at $339.31: the day is short $245.81, the Mohs's own
    missing part, listed on the Mohs."""
    w = World(tmp_path, kind)
    _spread_world(w, "245.82")
    w.run(today="2026-06-15")
    assert short_items(w) == [("UNDERPAID_VS_OWN_RATE", pcn(800), "17311", 58512, 24581)]
    w.store.close()


def _group_day(w: World, site_claim: str, mohs: str = "292.56") -> None:
    """Humana Medicare Advantage 2026: 17311 $585.12 at the office, 14060 $516.92 at the surgery center. The day: the office
    Mohs paid $292.56 (half), or `mohs`, and the surgery center's 14060 paid $516.92 in full."""
    types(w, (DOC, "127.80", DR, 1))
    w.remit(many(100, 25, "17311", "900.00", "585.12", cfi="16") + many(240, 6, "14060", "900.00", "516.92", cfi="16", pos="24"),
            "20260301", **HUM)
    w.remit([visit(800, "17311", "900.00", mohs, cfi="16", pat=800, dos="20260302"), site_claim], "20260410", **HUM)


def test_a_repair_on_a_claim_that_names_no_clinician_ranks_the_groups_day(tmp_path, kind):
    """The review's ae9f5cd8 (K13's day). The surgery center's claim names no rendering clinician: it is billed under the
    group (the payee). The group's day holds it: the Mohs ($585.12) is the day's higher-valued procedure and was owed in
    full, less what a correct ranking takes back from the 14060 paid in full ($516.92 - $258.46): $292.56 - $258.46 =
    $34.10. Before, the day was keyed by the rendering NPI alone, the 14060 was missed, and the Mohs listed $292.56."""
    w = World(tmp_path, kind)
    _group_day(w, no_clinician(visit(801, "14060", "900.00", "516.92", cfi="16", pat=800, dos="20260302", pos="24")))
    w.run(today="2026-06-15")
    assert short_items(w) == [("UNDERPAID_VS_OWN_RATE", pcn(800), "17311", 58512, 3410)]
    w.store.close()


@pytest.mark.parametrize("mohs, short", [("300.00", 2666), ("309.10", 1756), ("309.11", None)])
def test_a_day_is_short_from_the_same_three_percent_as_a_single_line(tmp_path, kind, mohs, short):
    """The same day with the Mohs paid a little more: what the day still owes on it is listed from 3 percent of its $585.12
    ($17.56), as any short payment is (the owner's decision of 22 Dec 2026; from 5 percent before)."""
    w = World(tmp_path, kind)
    _group_day(w, visit(801, "14060", "900.00", "516.92", cfi="16", pat=800, dos="20260302", pos="24"), mohs)
    w.run(today="2026-06-15")
    assert short_items(w) == ([("UNDERPAID_VS_OWN_RATE", pcn(800), "17311", 58512, short)] if short else [])
    w.store.close()


def test_another_clinicians_repair_is_not_the_mohs_surgeons_day(tmp_path, kind):
    """A guard: the 14060 was another clinician's (named on its claim): the Mohs surgeon's day holds the Mohs alone."""
    w = World(tmp_path, kind)
    _group_day(w, visit(801, "14060", "900.00", "516.92", cfi="16", pat=800, dos="20260302", pos="24", npi=DOC2))
    w.run(today="2026-06-15")
    assert short_items(w) == [("UNDERPAID_VS_OWN_RATE", pcn(800), "17311", 58512, 29256)]
    w.store.close()


# ======================================================================================= K12: an old item leaves by a route
def _old_item(w: World, i: int, code: str, shortfall: int, notes: str | None = None) -> str:
    """The item the old rule made for this line, open on Work now (as a run of the release before this one stored it)."""
    lk = line_key(w, i, code)
    ck = w.store.conn.execute("SELECT claim_key FROM lines WHERE line_key=?", (lk,)).fetchone()[0]
    fid = _fid("UNDERPAID_VS_OWN_RATE", lk)
    w.store.conn.execute("""INSERT OR REPLACE INTO findings (finding_id, signal, category, severity, actionable, title, line_key, claim_key,
                            patient_control_number, payer_group, procedure_code, service_date, expected_cents, shortfall_cents, status,
                            notes, stale, work_state, first_seen, last_seen)
                            VALUES (?, 'UNDERPAID_VS_OWN_RATE', 'underpayment', 'medium', 'appeal', ?, ?, ?, ?, 'Anthem / BCBS', ?,
                                    '2026-03-02', ?, ?, 'open', ?, 0, 'work_now', '2026-06-01', '2026-06-01')""",
                         (fid, f"{code} allowed less than usual", lk, ck, pcn(i), code, shortfall * 2, shortfall, notes))
    w.store.conn.commit()
    return fid


def test_an_item_the_day_now_settles_leaves_by_the_retired_route_and_a_worked_one_stays(tmp_path, kind):
    """The old rule listed the Mohs $330 short (the 14021 under the suffixed member id was missed). The day now settles it:
    the item is no longer made, and it leaves Work now by a route the self-check knows (retired, with the counter of the
    days settled as the payer's share), not kept as one that vanished for no reason. Where a person wrote a note on it,
    it stays listed, with the note: a person's work is never dropped by a rule."""
    w = World(tmp_path, kind)
    site = visit(801, "14021", "1200.00", "743.19", pat=800, dos="20260302", pos="24").replace("MI*M00000800~", "MI*M0000080001~")
    _anthem_day(w, site)
    w.run(today="2026-06-15")
    fid = _old_item(w, 800, "17311", 33000)
    det = w.run(today="2026-06-16")
    assert det.retired.get(fid) == "mppr_other_claim", det.retired
    row = w.store.conn.execute("SELECT stale, work_state, status FROM findings WHERE finding_id=?", (fid,)).fetchone()
    assert row is None or row["stale"] or row["work_state"] not in ("work_now", "waiting"), dict(row)
    assert (det.selfcheck or {}).get("kept", 0) == 0, det.selfcheck
    # worked: a note on it keeps it listed, the note intact
    w.store.conn.execute("DELETE FROM findings WHERE finding_id=?", (fid,))
    w.store.conn.commit()
    fid = _old_item(w, 800, "17311", 33000, notes="Called Anthem, they will reprocess")
    w.run(today="2026-06-17")
    row = w.store.conn.execute("SELECT stale, work_state, status, notes FROM findings WHERE finding_id=?", (fid,)).fetchone()
    assert row is not None and row["notes"] == "Called Anthem, they will reprocess"
    assert not row["stale"] and row["work_state"] in ("work_now", "waiting"), dict(row)
    w.store.close()


# ================================================================================================ K13: every procedure cut
def _cut_day(w: World, *, year: int = 2025, top: str = "14041", top_rate: str = "663.88", top_lines: int = 5,
             top_got: str = "331.94", mohs_rate: str = "574.99", mohs_got: str = "287.50", dos: str | None = None,
             paid_on: str | None = None, other_year: tuple[int, str] | None = None) -> None:
    """Humana Medicare Advantage: 17311 at `mohs_rate` at the office (25 lines) and the surgery center's `top` at `top_rate`
    on `top_lines` lines (too few to be an item of its own), in `year` (and, with `other_year`, the top's rate of another
    year: (year, rate) on five lines). The day: the office Mohs paid `mohs_got` (claim 800) and the surgery center's `top`
    paid `top_got` (claim 801)."""
    types(w, (DOC, "127.80", DR, 1))
    if other_year:
        w.remit(many(260, 5, top, "1800.00", other_year[1], cfi="16", pos="24", dos=f"{other_year[0]}0105"), f"{other_year[0]}0201", **HUM)
    d0 = f"{year}0105"
    w.remit(many(100, 25, "17311", "900.00", mohs_rate, cfi="16", dos=d0)
            + many(240, top_lines, top, "1800.00", top_rate, cfi="16", pos="24", dos=d0), f"{year}0201", **HUM)
    dos = dos or f"{year}0813"
    w.remit([visit(800, "17311", "900.00", mohs_got, cfi="16", pat=800, dos=dos),
             visit(801, top, "1800.00", top_got, cfi="16", pat=800, dos=dos, pos="24")], paid_on or f"{year}0910", **HUM)


def test_every_procedure_cut_lists_the_top_procedures_missing_half_on_its_own_line(tmp_path, kind):
    """The review's K13 (580e4793, 621d98e1, 8fb30bb9 and their like). Humana MA paid both procedures of a split day as
    second ones: the office 17311 $287.50 of $574.99 and the surgery center's 14041 $331.94 of $663.88 (the payer's own
    facility rate for 2025, five lines). The 14041 is the higher-valued: the payer owes its missing half, $331.94, on the
    14041's own claim and line (the one to reprocess). Before, the item sat on the 17311 at its own half, $287.49."""
    w = World(tmp_path, kind)
    _cut_day(w)
    w.run(today="2026-06-15")
    assert short_items(w) == [("UNDERPAID_VS_OWN_RATE", pcn(801), "14041", 66388, 33194)]
    f = w.one(f"signal='UNDERPAID_VS_OWN_RATE'")
    assert f["line_key"] == line_key(w, 801, "14041")
    assert f["ev"]["every_cut"] is True and f["ev"]["reprocess"]["claim"] == pcn(801) and f["ev"]["reprocess"]["code"] == "14041"
    # the item is the 14041 line's own (its id is that line's): the line to reprocess
    assert f["finding_id"] == _fid("UNDERPAID_VS_OWN_RATE", line_key(w, 801, "14041"))
    day = {d["code"]: d for d in f["ev"]["same_day"]}
    assert day["17311"]["claim"] == pcn(800) and day["14041"]["rate_cents"] == 66388
    assert "14041" in f["title"] and "$331.94" in f["ev"]["note"] and "—" not in f["title"] + f["ev"]["note"]
    w.store.close()


def test_a_cut_day_of_2026_is_sized_by_the_payers_2026_rate_never_the_2025_one(tmp_path, kind):
    """The review's 37ea4e05 and d023e038 (K13). The surgery center's 14301 is $757.52 in 2025 (five lines); in 2026 the
    payer's own lines show $693.91 (one paid in full, two halves of it: three lines agree). A 2026 day with both procedures
    cut (the Mohs $292.56 of $585.12, the 14301 $346.95) owes the 14301's 2026 missing half, $346.96, never the $410.57 the
    2025 rate would make, nor the Mohs's $292.56."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(many(240, 5, "14301", "2500.00", "757.52", cfi="16", pos="24", dos="20250601"), "20250701", **HUM)
    w.remit(many(100, 25, "17311", "900.00", "585.12", cfi="16", dos="20260105")
            + [visit(260, "14301", "2500.00", "693.91", cfi="16", dos="20260110", pos="24")]
            + many(261, 2, "14301", "2500.00", "346.96", cfi="16", dos="20260112", pos="24"), "20260201", **HUM)
    w.remit([visit(800, "17311", "900.00", "292.56", cfi="16", pat=800, dos="20260302"),
             visit(801, "14301", "2500.00", "346.95", cfi="16", pat=800, dos="20260302", pos="24")], "20260410", **HUM)
    w.run(today="2026-06-15")
    assert short_items(w) == [("UNDERPAID_VS_OWN_RATE", pcn(801), "14301", 69391, 34696)]
    w.store.close()


def test_a_cut_day_whose_top_rate_is_another_years_falls_back_to_the_lesser_half_and_says_so(tmp_path, kind):
    """The 14301's facility rate is on file only for 2025: the 2026 day's top procedure has no rate of its own year, so the
    item falls back to the lesser missing half, the Mohs's own $292.56 on its own line, and its title says why."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(many(240, 5, "14301", "2500.00", "757.52", cfi="16", pos="24", dos="20250601"), "20250701", **HUM)
    w.remit(many(100, 25, "17311", "900.00", "585.12", cfi="16"), "20260301", **HUM)
    w.remit([visit(800, "17311", "900.00", "292.56", cfi="16", pat=800, dos="20260302"),
             visit(801, "14301", "2500.00", "346.96", cfi="16", pat=800, dos="20260302", pos="24")], "20260410", **HUM)
    w.run(today="2026-06-15")
    assert short_items(w) == [("UNDERPAID_VS_OWN_RATE", pcn(800), "17311", 58512, 29256)]
    f = w.one("signal='UNDERPAID_VS_OWN_RATE'")
    assert "at the least" in f["title"] and "14301" in f["title"] and "2026" in f["title"], f["title"]
    assert "—" not in f["title"]
    w.store.close()


def test_a_cut_day_on_a_leap_day_reads_that_years_rate(tmp_path, kind):
    """Edge: a split day on 29 February 2028, every procedure cut. The 14041's 2028 facility rate ($700.00, five lines) is
    the one used; its 2027 rate is not."""
    w = World(tmp_path, kind)
    _cut_day(w, year=2028, top_rate="700.00", top_got="350.00", dos="20280229", paid_on="20280315", other_year=(2027, "640.00"))
    w.run(today="2028-06-15")
    assert short_items(w) == [("UNDERPAID_VS_OWN_RATE", pcn(801), "14041", 70000, 35000)]
    w.store.close()


def test_a_cut_day_on_the_last_day_of_the_year_reads_that_years_rate_not_the_next(tmp_path, kind):
    """Edge: a split day on 31 December 2026, every procedure cut. The 14041's 2026 facility rate ($663.88) sizes it, never
    its 2027 rate ($700.00, on file too)."""
    w = World(tmp_path, kind)
    _cut_day(w, year=2026, mohs_rate="585.12", mohs_got="292.56", dos="20261231", paid_on="20270210", other_year=(2027, "700.00"))
    w.run(today="2027-03-15")
    assert short_items(w) == [("UNDERPAID_VS_OWN_RATE", pcn(801), "14041", 66388, 33194)]
    w.store.close()


def test_a_cut_day_whose_repair_was_billed_twice_is_one_item_at_one_missing_half(tmp_path, kind):
    """Edge, a duplicate: the surgery center's claim carried the 14041 twice, one line paid $331.94 and the other denied
    as a duplicate (OA-18, nothing paid), and the day's remittance file was read twice. One procedure of the day, one item
    at the 14041's missing half."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(many(100, 25, "17311", "900.00", "574.99", cfi="16", dos="20250105")
            + many(240, 5, "14041", "1800.00", "663.88", cfi="16", pos="24", dos="20250105"), "20250201", **HUM)
    two = claim(801, sv("14041", "1800.00", "331.94", "331.94", "1", "CAS*CO*45*1468.06~", "20250813")
                + sv("14041", "1800.00", "0", None, "1", "CAS*OA*18*1800.00~", "20250813"), "3600.00", "331.94", pat=800, cfi="16",
                dos="20250813", pos="24")
    day = [visit(800, "17311", "900.00", "287.50", cfi="16", pat=800, dos="20250813"), two]
    w.remit(day, "20250910", **HUM)
    w.n -= 1
    w.remit(day, "20250910", **HUM)         # the same file again: the store reads it once
    w.run(today="2026-06-15")
    got = short_items(w)
    assert [g for g in got if g[0] == "UNDERPAID_VS_OWN_RATE"] == [("UNDERPAID_VS_OWN_RATE", pcn(801), "14041", 66388, 33194)], got
    w.store.close()


def _as_listed_before(w: World, f: dict, **work) -> str:
    """The day's item as the release before this one listed it: on the 17311 line (claim 800), under that line's id, with a
    person's work if given (status, notes, appealed_at). Returns that id."""
    mohs = line_key(w, 800, "17311")
    ck = w.store.conn.execute("SELECT claim_key FROM lines WHERE line_key=?", (mohs,)).fetchone()[0]
    old = _fid("UNDERPAID_VS_OWN_RATE", mohs)
    sets = ", ".join(f"{k}=?" for k in work)
    w.store.conn.execute(f"""UPDATE findings SET finding_id=?, line_key=?, claim_key=?, patient_control_number=?, procedure_code='17311',
                             shortfall_cents=28749, expected_cents=57499{', ' + sets if sets else ''} WHERE finding_id=?""",
                         (old, mohs, ck, pcn(800), *work.values(), f["finding_id"]))
    w.store.conn.commit()
    return old


def _rows(w: World) -> dict[str, dict]:
    return {r["finding_id"]: dict(r) for r in w.store.query("SELECT * FROM findings")}


def test_a_cut_days_item_listed_on_the_mohs_line_before_moves_to_the_top_line_by_a_route_the_self_check_knows(tmp_path, kind):
    """K13, the move. The release before listed the day on the 17311 line, at its own half ($287.49); nobody worked it. Now
    the item is the 14041's (its line's own id, $331.94): the old id leaves, named in the new item's 'folded' list, so the
    self-check's vanished test finds its route ('folded'), never an item that left the list for no reason."""
    from remitwatch import selfcheck as sc
    w = World(tmp_path, kind)
    _cut_day(w)
    w.run(today="2026-06-15")
    old = _as_listed_before(w, w.one("signal='UNDERPAID_VS_OWN_RATE'"))
    before = _rows(w)
    w.run(today="2026-06-20")
    after = _rows(w)
    new = _fid("UNDERPAID_VS_OWN_RATE", line_key(w, 801, "14041"))
    f = w.one("signal='UNDERPAID_VS_OWN_RATE'")
    assert f["finding_id"] == new and f["shortfall_cents"] == 33194
    assert [x["finding_id"] for x in f["ev"].get("folded") or []] == [old], f["ev"].get("folded")
    assert old not in after or after[old]["stale"], "the old id is no longer listed"
    got = sc.check_vanished(w.store.conn, before, after)
    assert got["info"]["routes"].get("folded") == 1 and not got.get("offenders"), got
    w.store.close()


def test_a_cut_days_item_a_person_worked_on_the_mohs_line_stays_there_with_their_work(tmp_path, kind):
    """K13, a person's work. The release before listed the day on the 17311 line and a person sent it, with a note. The
    item stays on that line under its id (their Sent and note with it), sized as the 14041's missing half ($331.94) and
    naming the 14041's claim as the one to reprocess; no second item is made on the 14041's line."""
    w = World(tmp_path, kind)
    _cut_day(w)
    w.run(today="2026-06-15")
    old = _as_listed_before(w, w.one("signal='UNDERPAID_VS_OWN_RATE'"), status="appealed", notes="Asked Humana to reprocess the day",
                            appealed_at="2026-06-15T10:00:00+00:00", status_changed_at="2026-06-15T10:00:00+00:00")
    w.run(today="2026-06-20")
    got = w.one("signal='UNDERPAID_VS_OWN_RATE'")
    assert got["finding_id"] == old and got["line_key"] == line_key(w, 800, "17311")
    assert got["status"] == "appealed" and got["notes"] == "Asked Humana to reprocess the day", (got["status"], got["notes"])
    assert got["shortfall_cents"] == 33194 and got["ev"]["reprocess"]["claim"] == pcn(801) and got["ev"].get("kept_on_worked_line")
    w.store.close()


def test_a_note_written_on_the_mohs_lines_item_while_the_run_ran_comes_to_the_moved_item(tmp_path, kind):
    """K13, two people at once: the run read the store before a person wrote a note on the day's item on the 17311 line, so
    it moved the day to the 14041's line. The note is not lost: the new item takes it (save: heir keys), and the old row
    stays on record with it."""
    from remitwatch.detect import Detector
    w = World(tmp_path, kind)
    _cut_day(w)
    w.run(today="2026-06-15")
    old = _as_listed_before(w, w.one("signal='UNDERPAID_VS_OWN_RATE'"), notes="Called Humana about the day")
    det = Detector(w.store, run_id="race", today="2026-06-20")
    det.worked_underpaid = set()            # (what the run read before the note was written)
    det.run()
    new = _fid("UNDERPAID_VS_OWN_RATE", line_key(w, 801, "14041"))
    rows = _rows(w)
    assert rows[new]["notes"] == "Called Humana about the day" and rows[new]["status"] in ("open", "in_progress")
    assert rows[old]["notes"] == "Called Humana about the day"
    w.store.close()


def test_a_cut_day_with_nothing_else_that_day_is_the_mohs_alone(tmp_path, kind):
    """Edge, empty: no other procedure that day: the Mohs at half is short its own half, as before."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(many(100, 25, "17311", "900.00", "574.99", cfi="16", dos="20250105"), "20250201", **HUM)
    w.remit([visit(800, "17311", "900.00", "287.50", cfi="16", pat=800, dos="20250813")], "20250910", **HUM)
    w.run(today="2026-06-15")
    assert short_items(w) == [("UNDERPAID_VS_OWN_RATE", pcn(800), "17311", 57499, 28749)]
    w.store.close()


def test_a_zero_or_negative_answer_on_the_day_ranks_nothing(tmp_path, kind):
    """Edge: the surgery center's 14041 answered $0 (denied) on one claim and reversed (a negative answer) on another: neither
    is a procedure the payer paid that day. Beside the reversal alone the Mohs at half was the day's first procedure and is short
    its half. The denied 14041 is worth more and is on the list at its whole price: it is the one asked for, and the Mohs beside
    it was paid right (24 Dec 2026: only one of the two can be got in full)."""
    from tests.test_plan_rates import reversal
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(many(100, 25, "17311", "900.00", "574.99", cfi="16", dos="20250105")
            + many(240, 5, "14041", "1800.00", "663.88", cfi="16", pos="24", dos="20250105"), "20250201", **HUM)
    den = claim(801, sv("14041", "1800.00", "0", None, "1", "CAS*CO*197*1800.00~", "20250813"), "1800.00", "0", pat=800, cfi="16",
                dos="20250813", pos="24")
    w.remit([visit(800, "17311", "900.00", "287.50", cfi="16", pat=800, dos="20250813"),
             reversal(802, "14041", "1800.00", "331.94", cfi="16", pat=800, dos="20250813", pos="24")], "20250910", **HUM)
    w.run(today="2026-06-15")
    got = short_items(w)
    assert ("UNDERPAID_VS_OWN_RATE", pcn(800), "17311", 57499, 28749) in got, got
    assert not [g for g in got if g[2] == "14041" and g[0] == "UNDERPAID_VS_OWN_RATE"], got
    w.remit([den], "20250911", **HUM)
    w.run(today="2026-06-15")
    assert not [g for g in short_items(w) if g[0] == "UNDERPAID_VS_OWN_RATE"], short_items(w)
    assert [r["shortfall_cents"] for r in w.rows("category='denial'") if r["patient_control_number"] == pcn(801)] == [66388]
    w.store.close()


# ======================================================================================== the EMA side of K12 (9a116d67)
@pytest.fixture
def ema_env(monkeypatch):
    from remitwatch import ema_checks as ec, ema_reports as er
    from tests import ema_fixtures as F
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    monkeypatch.setenv("REMITWATCH_EMA_STRICT", "1")
    for k in ("VERCEL", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_CLAIM_URL", "REMITWATCH_EMA_PAYER_ALIASES",
              "REMITWATCH_EMA_LEDGER", "REMITWATCH_EMA_REPORT_KEEP", "REMITWATCH_EMA_CLOSES"):
        monkeypatch.delenv(k, raising=False)
    ec._LAST_POST.clear()


def _ema_day(store, ledger, tmp_path, *, with_repair: bool = True, repair_paid: float = 684.72, payer: str | None = None):
    """EMA claim 2 (no remittance on file), Testcare Health: a 14040 charged $1,252.84, paid `repair_paid`; a 17311 charged
    $1,092.67, paid $279.59 by the payer and $74.79 by the patient, with $718.71 contractual and a $19.58 OA-274 write-off
    posted the same day. Testcare's usual rates: 17311 $660.00, 14040 $1,200.00."""
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import adj, charge, denial_world, pay
    D, P = dt.date, F.PAYERS
    payer = payer or P["commercial"]
    posted = D(2026, 4, 10)
    rows = [charge(F.link_no(2), cpt="17311", amount=1092.67, patient=1, payer=payer, primary=payer),
            pay(F.link_no(2), "PAPER-74", 279.59, cpt="17311", patient=1, payer=payer, posted=posted, primary=payer),
            adj(F.link_no(2), "CO-45", 718.71, cpt="17311", patient=1, payer=payer, posted=posted, contractual=True, primary=payer),
            adj(F.link_no(2), "OA-274", 19.58, cpt="17311", patient=1, payer=payer, posted=posted, primary=payer)]
    if with_repair:
        rows += [charge(F.link_no(2), cpt="14040", amount=1252.84, patient=1, payer=payer, primary=payer),
                 pay(F.link_no(2), "PAPER-74", repair_paid, cpt="14040", patient=1, payer=payer, posted=posted, primary=payer),
                 adj(F.link_no(2), "CO-45", 396.94, cpt="14040", patient=1, payer=payer, posted=posted, contractual=True, primary=payer)]
    denial_world(store, ledger, tmp_path, rows)


def _c5(store):
    from remitwatch import ema_checks as ec
    rates = {"17311": 66000, "14040": 120000}
    return [i for i in ec.ema_denials(store.conn, today="2026-05-03", rate=lambda g, c, y: rates.get(c))
            if i["evidence"]["lines"][0][0] in ("17311", "14040")]


@pytest.fixture
def ema_store(tmp_path, ema_env):
    from tests.test_ema_wiring import _new_store
    s = _new_store(str(tmp_path / "store.sqlite"))
    yield s
    s.close()


@pytest.fixture
def ema_ledger(tmp_path):
    from remitwatch import ema_ledger as el
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    yield lg
    lg.close()


def test_an_ema_only_second_procedure_paid_at_its_share_beside_a_higher_procedure_is_paid_not_denied(ema_store, ema_ledger, tmp_path):
    """The review's 9a116d67 (K12). EMA shows the payer paid the 14040 and, on the same claim and day, the 17311 at about its
    second-procedure share ($279.59 of the $330.00 half of $660.00), with a $19.58 OA-274 write-off. Ranked with the 14040
    (worth more), the 17311 was owed half its rate and was paid more than half of that: no EMA-only denial. Before, its
    payment was measured against the 17311's full rate and the write-off listed as a $660.00 denial."""
    _ema_day(ema_store, ema_ledger, tmp_path)
    assert _c5(ema_store) == []


def test_an_ema_only_mohs_alone_on_its_claim_is_still_measured_against_its_full_rate(ema_store, ema_ledger, tmp_path):
    """A guard: no other procedure on the EMA claim that day: $279.59 is under half of the 17311's $660.00, an item."""
    _ema_day(ema_store, ema_ledger, tmp_path, with_repair=False)
    got = _c5(ema_store)
    assert [(i["evidence"]["lines"][0][0], i["expected_cents"]) for i in got] == [("17311", 66000)], got


def test_an_ema_only_mohs_beside_a_repair_the_payer_did_not_pay_is_the_first_procedure(ema_store, ema_ledger, tmp_path):
    """A guard: the 14040 was not paid (nothing ranks a day but what the payer paid): the 17311 is the day's first."""
    _ema_day(ema_store, ema_ledger, tmp_path, repair_paid=0)
    got = _c5(ema_store)
    assert ("17311", 66000) in [(i["evidence"]["lines"][0][0], i["expected_cents"]) for i in got], got


def test_an_ema_only_item_listed_before_for_a_later_procedure_leaves_by_the_retired_route(ema_store, ema_ledger, tmp_path):
    """The whole run (Detector): Blue Cross's usual rates are on its remittances (17311 $660.00, 14040 $1,200.00). The EMA-only
    17311 paid at its share beside the paid 14040 is no item, and the item an earlier release listed for it (at its full
    rate) leaves Work now by the route the self-check knows (retired, counted under ema_paid_at_day_share), not kept as one
    that vanished for no reason."""
    import json
    from remitwatch import ema_checks as ec
    from remitwatch.detect import Detector
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import remit as remit835
    for n in range(6):
        for code, chg, allowed, tag in (("17311", 1500, 660, "M"), ("14040", 1800, 1200, "F")):
            remit835(ema_store, trace=f"7779{tag}{n:04d}", paid_on="2026-02-10", payer="BLUE CROSS TEST",
                     claims=[{"pcn": F.claim_id(600 + n, sub=2 if tag == "F" else 1), "last": f"RATE{tag}{n}", "first": "INDIA",
                              "member": f"R{tag}{n:010d}", "lines": [("2026-02-02", code, chg, allowed, [("CO", "45", chg - allowed)],
                                                                      {"allowed_cents": allowed * 100})]}])
    _ema_day(ema_store, ema_ledger, tmp_path, payer=F.PAYERS["bcbs"])
    det = Detector(ema_store, run_id="r1", today="2026-05-03")
    det.run()
    assert det.ema_errors == [], det.ema_errors
    link = F.link_no(2)
    ema_store.conn.row_factory = None
    assert not ema_store.conn.execute("SELECT 1 FROM findings WHERE signal='EMA_DENIED' AND ema_link=? AND COALESCE(stale,0)=0",
                                      (link,)).fetchall()
    lo = json.loads(ema_store.conn.execute("SELECT value FROM meta WHERE key=?", (ec.C5_LEFT_OUT_KEY,)).fetchone()[0])
    keys = lo["paid_at_day_share"]["keys"]
    assert [k[0] for k in keys] == [link], keys
    fid = _fid("EMA_DENIED", link, keys[0][1])
    ema_store.conn.execute("""INSERT OR REPLACE INTO findings (finding_id, signal, category, severity, actionable, title, ema_link,
                              payer_group, procedure_code, service_date, expected_cents, shortfall_cents, status, stale, work_state,
                              source, first_seen, last_seen)
                              VALUES (?, 'EMA_DENIED', 'denial', 'high', 'review', 'Denied in EMA', ?, 'Anthem / BCBS', '17311',
                                      '2026-03-02', 66000, 66000, 'open', 0, 'work_now', 'ema', '2026-04-20', '2026-04-20')""", (fid, link))
    ema_store.conn.commit()
    det = Detector(ema_store, run_id="r2", today="2026-05-04")
    det.run()
    assert det.retired.get(fid) == "ema_paid_at_day_share", det.retired
    assert det.ema_counts["ema_paid_at_day_share"] == 1
    row = ema_store.conn.execute("SELECT stale, work_state FROM findings WHERE finding_id=?", (fid,)).fetchone()
    assert row is None or row[0] or row[1] not in ("work_now", "waiting"), row
    assert (det.selfcheck or {}).get("kept", 0) == 0, det.selfcheck
