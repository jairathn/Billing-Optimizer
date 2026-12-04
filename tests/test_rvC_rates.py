"""Review C (rates and sizes in detect.py): failing tests with invented data, both store kinds. Every name, number and
amount here is made up."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.test_sizes_and_rates import World, clean  # noqa: E402


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def test_a_visit_is_not_called_short_against_the_next_years_rate(tmp_path, kind):
    """A commercial payer pays 99213 at $89.52 on 25 visits of 2026 (its 2026 schedule) and at $83.30 on two visits of
    December 2025 (its 2025 schedule): two lines are too few for a 2025 rate of its own, and no 2024 rate is on file. The
    2025 visits were paid the payer's own 2025 amount; nothing says they were owed 2026's raise. fix7c found exactly this
    for a plan read apart ("a plan's 2026 rate held its 2025 visits short") and fixed it for plans only (_own_rate's
    exact); a payer group still reads the year after's rate (_own_yard), so each 2025 visit is listed as a one-off
    underpayment to appeal ($6.22 each, 7 percent: over the $2 and 5 percent bar)."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 25, "99213", "156.66", "89.52", dos="20260112"), "20260130")
    w.remit(clean(200, 2, "99213", "156.66", "83.30", dos="20251215"), "20251231")
    w.run(today="2026-02-15")
    got = [(r["patient_control_number"], r["signal"], r["expected_cents"], r["shortfall_cents"], r["ev"].get("basis"))
           for r in w.rows("category='underpayment'")]
    assert got == [], got
    w.store.close()


def test_a_rightly_second_procedure_on_another_claim_paid_above_its_share_is_not_short_of_the_full_rate(tmp_path, kind):
    """The payer's rates: Mohs 17311 $600.00 and a repair 14040 $800.00 (25 single-procedure claims each). One patient's
    day, one clinician, two claims: the 14040 on one, paid $800.00 in full; the 17311 on the other, paid $400.00. The
    14040 is worth more, so the 17311 is rightly the day's second procedure (the payer's share, 50 percent: $300.00), and
    it was paid more than that. Nothing is owed on it. On the same claim (rank 2) this is no item; on a split day
    _rank_day returns ('usual',) for anything not within $1 of the share or 7 points under it, and _settle_mppr_candidates
    lists a one-off underpayment of the whole gap to the full rate ($200.00)."""
    from tests.test_sizes_and_rates import clm, sv
    w = World(tmp_path, kind)
    w.remit(clean(100, 25, "17311", "900.00", "600.00") + clean(200, 25, "14040", "1100.00", "800.00"), "20260301")
    day = [clm("CB0000900C017", "1", "900.00", "400.00", sv("17311", "900.00", "400.00", "400.00", "1", "CAS*CO*45*500.00~"), i=900),
           clm("CB0000901C017", "1", "1100.00", "800.00", sv("14040", "1100.00", "800.00", "800.00", "1", "CAS*CO*45*300.00~"), i=900)]
    w.remit(day, "20260420")
    w.run(today="2026-06-15")
    got = [(r["patient_control_number"], r["procedure_code"], r["signal"], r["expected_cents"], r["shortfall_cents"])
           for r in w.rows("category='underpayment'")]
    assert got == [], got
    w.store.close()


def test_control_the_same_day_on_one_claim_is_no_item(tmp_path, kind):
    """Control for the test above: the same two procedures on one claim, 17311 ranked second by what was allowed and paid
    $400.00 (above its $300.00 share): no item (run_line_rules' rank-2 branch)."""
    from tests.test_sizes_and_rates import clm, sv
    w = World(tmp_path, kind)
    w.remit(clean(100, 25, "17311", "900.00", "600.00") + clean(200, 25, "14040", "1100.00", "800.00"), "20260301")
    one = clm("CB0000900C017", "1", "2000.00", "1200.00",
              sv("14040", "1100.00", "800.00", "800.00", "1", "CAS*CO*45*300.00~")
              + sv("17311", "900.00", "400.00", "400.00", "1", "CAS*CO*45*500.00~"), i=900)
    w.remit([one], "20260420")
    w.run(today="2026-06-15")
    got = [(r["patient_control_number"], r["procedure_code"], r["signal"], r["expected_cents"], r["shortfall_cents"])
           for r in w.rows("category='underpayment'")]
    assert got == [], got
    w.store.close()


def test_a_never_answered_surgery_center_claim_is_sized_at_the_payers_facility_rate(tmp_path, kind):
    """Anthem pays Mohs 17311 at $600.00 in the office (25 claims, CLP08 11) and $280.00 at the surgery center (25 claims,
    CLP08 24): fix7c reads the two settings apart. A claim the 837 sent from the surgery center (CLM05 place of service 24)
    with a 17311 charged $900.00 has no answer from any payer. It is worth the payer's facility rate, $280.00; the
    never-answered pricing (price_unanswered_lines) prices every line at the office rate ('pos_class': 'office'), $600.00,
    more than twice what the payer would allow."""
    from tests.test_837_sends import _chased, _remits, send
    from tests.test_features import claim, svc
    from tests.test_fx_837 import clm837
    from remitwatch.store import Store
    s = Store(str(tmp_path / "s.sqlite")) if kind == "file" else Store(":memory:", compact=True)
    office = [claim(500 + i, svc("17311", "900.00", "600.00", "600.00", "CAS*CO*45*300.00~")) for i in range(25)]
    asc = [claim(600 + i, svc("17311", "900.00", "280.00", "280.00", "CAS*CO*45*620.00~"), pos="24") for i in range(25)]
    visits = [claim(700 + i, svc("99214", "223.65", "117.60", "117.60", "CAS*CO*45*106.05~")) for i in range(25)]
    _remits(s, tmp_path, office + asc + visits, "20261110")
    one = clm837("CB0000S01C017", [("17311", "900.00", "20260914")]).replace("***11:B:1*", "***24:B:1*")
    assert "***24:B:1*" in one
    send(s, tmp_path, [one], "20260915")
    found = _chased(s, "t1")
    got = found.get("CB0000S01C017")
    assert got is not None, sorted(found)
    assert got["shortfall_cents"] == 28000, (got["shortfall_cents"], got["expected_cents"], got["title"])
    s.close()


def test_a_routine_rate_reviews_claims_keep_their_payers_own_windows(tmp_path, kind):
    """A Kentucky Medicaid managed care plan (WellCare of Kentucky) pays 99213 at $60.00 on 25 visits and at $50.00 on six
    (no reason the remittances give): one routine-rate review (SECOND_RATE) of six claims, each with its own filing window
    in the evidence ('claims', 'deadlines': what the due list, the summary, the alerts and the weekly report count). A
    one-off item of the same payer is dated with the line's plan facts (rule_facts: the payer's name gives Kentucky) and
    the payer's own last day (KRS 205.534: 125 days). _emit_pattern dates each claim with appeal_rule(group, kind, plan)
    alone: no payer name, so no state, so the Medicaid default of 90 days, and no last day. A claim is shown closed on day
    90 while the payer takes it until day 125.
    Each claim is now dated exactly as a one-off item of it is (release check F1): due on the plan's own appeal date (60
    days), with the payer's own last day (125 days) kept beside it, never put in its place. The item is due when its last
    claim is, and keeps the last of its claims' own last days."""
    from remitwatch import codes
    w = World(tmp_path, kind)
    w.remit(clean(100, 25, "99213", "156.66", "60.00", cfi="MC"), "20260601", payer="WELLCARE OF KENTUCKY", payer_id="WCKY1")
    w.remit(clean(200, 6, "99213", "156.66", "50.00", cfi="MC"), "20260601", payer="WELLCARE OF KENTUCKY", payer_id="WCKY1")
    w.run(today="2026-06-15")
    sr = w.one("signal='SECOND_RATE'")
    due, last = _wellcare_dates("2026-06-01", 5000)
    assert (due, last) == ("2026-07-31", "2026-10-04"), (due, last)
    shown = sorted({(c[3], c[4] if len(c) > 4 else None) for c in sr["ev"]["claims"]})
    assert shown == [(due, last)], (shown, due, last)
    assert sr["ev"]["deadlines"] == [[due, 6, 6 * 1000, last]], sr["ev"]["deadlines"]
    assert (sr["appeal_deadline"], sr["legal_deadline"]) == (due, last), (sr["appeal_deadline"], sr["legal_deadline"])
    w.store.close()


# ---------------------------------------------------------------- added with the fixes: what an earlier release listed, and edges


def test_an_item_listed_against_the_next_years_rate_leaves_by_a_known_route_and_a_worked_one_stays(tmp_path, kind):
    """An earlier release listed a December 2025 visit as $6.22 short of the payer's 2026 rate (the first test's case). These
    rules no longer make it: it leaves Work now by the retired route, with the counter that holds it, never kept as an item
    that vanished for no reason. With a person's note on it, it stays listed, the note intact."""
    from tests.test_expected_amounts import _old_listed
    w = World(tmp_path, kind)
    w.remit(clean(100, 25, "99213", "156.66", "89.52", dos="20260112"), "20260130")
    w.remit(clean(200, 2, "99213", "156.66", "83.30", dos="20251215"), "20251231")
    w.run(today="2026-02-15")
    fid = _old_listed(w, "CB0000200C017", "99213", "UNDERPAID_VS_OWN_RATE", "Anthem / BCBS", 622)
    det = w.run(today="2026-02-15")
    assert det.retired.get(fid) == "later_year_rate", det.retired
    row = w.store.conn.execute("SELECT stale, work_state FROM findings WHERE finding_id=?", (fid,)).fetchone()
    assert row is None or row["stale"] or row["work_state"] not in ("work_now", "waiting"), dict(row)
    assert (det.selfcheck or {}).get("kept", 0) == 0, det.selfcheck
    w.store.conn.execute("DELETE FROM findings WHERE finding_id=?", (fid,))
    w.store.conn.commit()
    fid = _old_listed(w, "CB0000200C017", "99213", "UNDERPAID_VS_OWN_RATE", "Anthem / BCBS", 622, notes="Asked the payer to reprocess")
    w.run(today="2026-02-15")
    row = w.store.conn.execute("SELECT stale, work_state, notes FROM findings WHERE finding_id=?", (fid,)).fetchone()
    assert row is not None and row["notes"] == "Asked the payer to reprocess"
    assert not row["stale"] and row["work_state"] in ("work_now", "waiting"), dict(row)
    w.store.close()


def test_a_visit_is_still_called_short_against_its_own_years_rate(tmp_path, kind):
    """Control for the first test: with 25 visits of 2025 at $83.30 on file, the payer has a 2025 rate of its own, and a 2025
    visit paid $70.00 is $13.30 short of it (one item, held to the 2025 rate, not to 2026's $89.52)."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 25, "99213", "156.66", "89.52", dos="20260112"), "20260130")
    w.remit(clean(200, 25, "99213", "156.66", "83.30", dos="20251110"), "20251130")
    w.remit(clean(300, 1, "99213", "156.66", "70.00", dos="20251215"), "20251231")
    w.run(today="2026-02-15")
    got = [(r["patient_control_number"], r["signal"], r["expected_cents"], r["shortfall_cents"])
           for r in w.rows("category='underpayment'")]
    assert got == [("CB0000300C017", "UNDERPAID_VS_OWN_RATE", 8330, 1330)], got
    w.store.close()


def _setting_world(tmp_path, kind):
    """Anthem pays 17311 at $600.00 in the office (25 claims, CLP08 11) and $280.00 at the surgery center (25 claims, CLP08
    24), as in the surgery center test above."""
    from remitwatch.store import Store
    from tests.test_837_sends import _remits
    from tests.test_features import claim, svc
    s = Store(str(tmp_path / "s.sqlite")) if kind == "file" else Store(":memory:", compact=True)
    office = [claim(500 + i, svc("17311", "900.00", "600.00", "600.00", "CAS*CO*45*300.00~")) for i in range(25)]
    asc = [claim(600 + i, svc("17311", "900.00", "280.00", "280.00", "CAS*CO*45*620.00~"), pos="24") for i in range(25)]
    _remits(s, tmp_path, office + asc, "20261110")
    return s


def test_a_never_answered_office_claim_keeps_the_office_rate(tmp_path, kind):
    """Control for the surgery center test: the same claim sent from the office (CLM05 11) is worth the office rate, $600.00."""
    from tests.test_837_sends import _chased, send
    from tests.test_fx_837 import clm837
    s = _setting_world(tmp_path, kind)
    send(s, tmp_path, [clm837("CB0000S01C017", [("17311", "900.00", "20260914")])], "20260915")
    got = _chased(s, "t1").get("CB0000S01C017")
    assert got is not None and got["shortfall_cents"] == 60000, got and (got["shortfall_cents"], got["title"])
    s.close()


def test_a_never_answered_claims_setting_comes_from_its_ema_location_where_no_837_names_it(tmp_path, kind):
    """No 837 on file names where a claim was billed from; EMA puts it at a location whose answered claims all came from the
    surgery center (25 of 25 at place of service 24): it is priced at the payer's facility rate, $280.00, as an answered
    line of that location whose remittance names no place of service is held to it (_fill_setting). A claim at the office's
    location, one at no location, and one with no claim id keep the office rate, $600.00."""
    from remitwatch.detect import Detector
    s = _setting_world(tmp_path, kind)
    rows = ([(f"o{i}", f"CB{500 + i:07d}C017", "TEST OFFICE") for i in range(25)]
            + [(f"a{i}", f"CB{600 + i:07d}C017", "TEST SURGERY CENTER") for i in range(25)]
            + [("q1", "CB0000901C017", "TEST SURGERY CENTER"), ("q2", "CB0000902C017", "TEST OFFICE")])
    s.conn.executemany("INSERT INTO ema_rows (row_fingerprint, claim_id, location) VALUES (?, ?, ?)", rows)
    s.conn.commit()
    det = Detector(s, run_id="t1", today="2026-11-20")
    det.run()

    def worth(pcn):
        return det.price_unanswered_lines("Anthem / BCBS", "commercial", "2026", [("17311", "2026-09-14", 90000, 1, None)],
                                          where={"patient_control_number": pcn})[0][3]
    assert [worth(p) for p in ("CB0000901C017", "CB0000902C017", "CB0000903C017", None)] == [28000, 60000, 60000, 60000]
    s.close()


def _wellcare_dates(paid: str, paid_cents: int) -> tuple[str, str]:
    """When an appeal to WellCare of Kentucky of a claim paid on `paid` is due (its own appeal date) and the last day the
    payer takes it (KRS 205.534), as a one-off item of that claim is dated."""
    from remitwatch import codes
    grp, knd = codes.payer_group_kind("WELLCARE OF KENTUCKY", "MC")
    rule = codes.appeal_rule(grp, knd, **codes.rule_facts({"payer_name": "WELLCARE OF KENTUCKY", "claim_filing_indicator": "MC",
                                                           "paid_cents": paid_cents}))
    return codes.window_end(paid, rule), codes.legal_deadline(paid, rule)


WCKY = {"payer": "WELLCARE OF KENTUCKY", "payer_id": "WCKY1"}


def test_a_repricing_requests_claims_keep_their_payers_own_windows(tmp_path, kind):
    """The same for a repricing request (OLD_FEE_SCHEDULE): WellCare of Kentucky paid 99213 $60.00 in 2025 and $66.00 on
    visits from 5 January 2026; six January visits paid on 1 June 2026 at $60.00 are one request, and each claim is dated
    by the payer's own rule (due 31 July 2026) with its last day (4 October 2026) beside it, as a one-off item of it is
    (release check F1), not by Medicaid's 90-day default."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 25, "99213", "156.66", "60.00", cfi="MC", dos="20250610"), "20250701", **WCKY)
    w.remit(clean(200, 25, "99213", "156.66", "66.00", cfi="MC", dos="20260105"), "20260310", **WCKY)
    w.remit(clean(300, 6, "99213", "156.66", "60.00", cfi="MC", dos="20260112"), "20260601", **WCKY)
    w.run(today="2026-06-15")
    item = w.one("signal='OLD_FEE_SCHEDULE'")
    due, last = _wellcare_dates("2026-06-01", 6000)
    assert (due, last) == ("2026-07-31", "2026-10-04"), (due, last)
    assert sorted({(c[5], c[6] if len(c) > 6 else None) for c in item["ev"]["claims"]}) == [(due, last)], item["ev"]["claims"]
    assert item["ev"]["deadlines"] == [[due, 6, 6 * 600, last]], item["ev"]["deadlines"]
    assert (item["appeal_deadline"], item["legal_deadline"]) == (due, last), (item["appeal_deadline"], item["legal_deadline"])
    w.store.close()


def test_a_clinicians_rate_reviews_claims_keep_their_payers_own_windows(tmp_path, kind):
    """The same for a clinician's rate review (PROVIDER_RATE_GAP): WellCare of Kentucky pays a biopsy $112.74 to one
    physician (25 claims) and $90.99 to another on all 12 of his, paid 1 June 2026. Each claim is dated by the payer's own
    rule (due 31 July 2026) with its last day (4 October 2026) beside it, as a one-off item of it is (release check F1); on
    1 September 2026, past Medicaid's 90-day default (30 August) and past the due date, every claim is still inside the
    payer's own last day, as a one-off item of it would still be in Work now, so the review still holds every claim's
    dollars."""
    from tests.test_sizes_and_rates import DOC, DOC2, medicare_em
    w = World(tmp_path, kind)
    w.remit(medicare_em(1, 25, DOC, "127.80", "1*DOCTOR*ONE") + medicare_em(40, 25, DOC2, "127.80", "1*DOCTOR*TWO"),
            "20260301", payer="KY MEDICARE", payer_id="15102")
    w.remit(clean(100, 25, "11102", "150.00", "112.74", cfi="MC") + clean(200, 12, "11102", "150.00", "90.99", npi=DOC2,
                                                                          prov="1*DOCTOR*TWO", cfi="MC"), "20260601", **WCKY)
    due, last = _wellcare_dates("2026-06-01", 9099)
    assert (due, last) == ("2026-07-31", "2026-10-04"), (due, last)
    for today in ("2026-06-15", "2026-09-01"):
        w.run(today=today)
        gap = w.one("signal='PROVIDER_RATE_GAP'")
        assert sorted({(c[3], c[4] if len(c) > 4 else None) for c in gap["ev"]["claims"]}) == [(due, last)], (today, gap["ev"]["claims"])
        assert gap["ev"]["lines_open"] == 12 and gap["shortfall_cents"] == 12 * (11274 - 9099), (today, gap["ev"]["lines_open"],
                                                                                                gap["shortfall_cents"])
    w.store.close()
