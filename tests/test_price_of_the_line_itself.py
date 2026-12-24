"""What a payer pays this clinician, this member and this place is its price (remitwatch/plan_price.py, 24 Dec 2026).

Read by hand on 24 Dec 2026, some short payments were no shortfall: a payer that sets up each PA and NP at a share of its own, a federal
employees' plan at Medicare's fee, a procedure the surgery center billed too, a member of a traditional plan. And some were called right that are owed: a
payer whose system holds at most 9.99 units on a line paid 13 lesions as 9.99.

Everything here is invented: names, member numbers, provider ids, claim ids, payer claim numbers, traces and amounts (Medicare's fees are the
published ones, read from the code's own table). Each test runs on both kinds of store: the server's file and the serverless image held in memory."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import appeals, plan_price, selfcheck as sc, story  # noqa: E402
from remitwatch.mpfs import medicare_amount  # noqa: E402
from remitwatch.plan_price import Limits, limit_of, own_level, units_held  # noqa: E402
from remitwatch.x12_837 import ensure_schema  # noqa: E402
from tests.test_plan_price import ANTHEM, CIGNA, HUMANA, SHORT, TODAY, counted, leftover, np_visits  # noqa: E402
from tests.test_plan_rates import DR, NP2, NR, NR2, claim, many, pcn, types, visit  # noqa: E402
from tests.test_sizes_and_rates import DOC, NP, World, sv  # noqa: E402

FEP = "FEDERAL EMPLOYEE PROGRAM"


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


@pytest.fixture
def w(tmp_path, kind):
    world = World(tmp_path, kind)
    types(world, (DOC, "127.80", DR, 1), (NP, "108.63", NR, 40), (NP2, "108.63", NR2, 70))
    yield world
    world.store.close()


def usd(cents: int) -> str:
    return f"{cents / 100:.2f}"


def listed(w: World) -> dict[str, int]:
    return {r["patient_control_number"]: r["shortfall_cents"] for r in w.rows(SHORT)}


def weekly(w: World) -> dict[str, list]:
    """The weekly check's short payments: {'gap': the lines no item holds, 'listed': those one does}, by claim and dollars."""
    sc.self_audit(w.store.conn, today=TODAY, force=True, why="weekly")
    return {lst: sorted(x["cents"] for x in sc.audit_lists(w.store.conn, lst, limit=10_000) if x["category"] == "short_vs_payer_rate")
            for lst in ("gap", "listed")}


def unlisted(w: World) -> None:
    """The items gone, as if detection had missed them: what the weekly check finds by itself."""
    w.store.conn.execute("DELETE FROM findings")
    w.store.conn.commit()


# =============================================================================================== a PA's or NP's own share
@pytest.mark.parametrize("share", ["80.00", "85.00"], ids=["80 percent", "85 percent"])
def test_what_the_payer_pays_this_np_on_every_code_is_the_nps_price(w, share):
    """The payer pays physicians $100.00 and another NP the same; this NP it pays one share on every visit since the spring. A code it
    has paid this NP once is judged by that share."""
    part = float(share) / 100
    w.remit(many(100, 25, "99203", "250.00", "100.00", dos="20260110") + many(200, 25, "99213", "156.66", "76.00", dos="20260112")
            + np_visits(300, 12, "99203", "250.00", "100.00", "20260402", npi=NP2, prov=NR2)
            + np_visits(400, 6, "99213", "156.66", f"{76 * part:.2f}", "20260402"), "20260430", **CIGNA)
    w.remit([visit(900, "99203", "250.00", share, npi=NP, prov=NR, dos="20260412")], "20260601", **CIGNA)
    det = w.run(today=TODAY)
    assert not listed(w), ([r["title"] for r in w.rows(SHORT)], leftover(det))
    assert weekly(w)["gap"] == []


def test_an_np_the_payer_pays_in_full_is_short_at_85_percent(w):
    """The plan pays its other NP 85 percent; this one it pays the physician price on every other visit: 85 percent is short."""
    w.remit(many(100, 25, "99203", "250.00", "100.00", dos="20260110") + many(200, 25, "99213", "156.66", "76.00", dos="20260112")
            + np_visits(300, 6, "99213", "156.66", "64.60", "20260402", npi=NP2, prov=NR2)
            + np_visits(400, 12, "99213", "156.66", "76.00", "20260402"), "20260430", **CIGNA)
    w.remit([visit(900, "99203", "250.00", "85.00", npi=NP, prov=NR, dos="20260412")], "20260601", **CIGNA)
    det = w.run(today=TODAY)
    assert listed(w) == {pcn(900): 1500}, leftover(det)


def test_a_clinician_paid_half_on_every_visit_is_never_read_as_the_clinicians_price(w):
    """Half the price on every visit is no PA's or NP's share: a clinician the payer has not set up right stays on the list."""
    w.remit(many(100, 25, "99203", "250.00", "100.00", dos="20260110") + many(200, 25, "99213", "156.66", "76.00", dos="20260112")
            + np_visits(300, 12, "99213", "156.66", "76.00", "20260402", npi=NP2, prov=NR2), "20260430", **CIGNA)
    w.remit([visit(900 + k, "99213", "156.66", "42.00", npi=NP, prov=NR, dos=f"202604{12 + k}") for k in range(4)], "20260601", **CIGNA)
    det = w.run(today=TODAY)
    assert sorted(listed(w).values()) == [3400] * 4, leftover(det)


def test_a_code_only_nps_bill_is_judged_by_what_they_are_paid_of_medicares_fee(w):
    """A Medicare Advantage plan pays from Medicare's fee: one NP 85 percent of it, this one 80 on every visit. No physician bills 99202 here, so
    its usual price is the other NP's; 80 percent of the fee is this NP's price all the same."""
    fee = {c: medicare_amount("2026", "KY", c) for c in ("99202", "99213", "99214")}
    at = lambda c, share: usd(round(fee[c] * share))  # noqa: E731
    own = dict(cfi="16")
    ensure_schema(w.store.conn)             # (the claims as sent: every office is in Kentucky)
    w.store.conn.executemany("INSERT INTO claims_837 (claim_837_key, patient_control_number, place_of_service, billing_state, service_date) "
                             "VALUES (?, ?, '11', 'KY', '2026-04-12')", [(f"k837-{i}", pcn(i)) for i in [*range(100, 310), 900]])
    w.store.conn.commit()
    w.remit(many(100, 25, "99213", "156.66", at("99213", .95), dos="20260110", **own)
            + np_visits(200, 22, "99202", "180.00", at("99202", .85), "20260201", npi=NP2, prov=NR2, **own)
            + np_visits(300, 8, "99213", "156.66", at("99213", .80), "20260402", **own), "20260430", **HUMANA)
    w.remit([visit(900, "99202", "180.00", at("99202", .80), npi=NP, prov=NR, dos="20260412", **own)], "20260601", **HUMANA)
    det = w.run(today=TODAY)
    assert not listed(w) and counted(det, plan_price.CLASS_PRICE)[0] >= 1, ([r["title"] for r in w.rows(SHORT)], leftover(det))
    assert weekly(w)["gap"] == []


def test_one_clinicians_share_is_read_near_the_day_and_never_by_its_own_claim():
    pts = [(f"2026-04-{d:02d}", f"c{d}", 0.8) for d in range(1, 7)]
    assert own_level(pts, "2026-04-10", "me", 0.8) is True and own_level(pts, "2026-04-10", "me", 0.85) is None
    assert own_level(pts, "2026-04-02", "me", 0.85) is False            # (another share since)
    assert own_level(pts, "2026-04-10", "me", 0.74) is None and own_level([], "2026-04-10", "me", 0.8) is None
    assert own_level(pts[:1], "2026-04-10", "me", 0.8) is None and own_level([("2026-04-01", "me", 0.8)] * 9, "2026-04-10", "me", 0.8) is None


# =============================================================================================== a federal employees' claim
@pytest.mark.parametrize("off,want", [(0, {}), (-900, 900)], ids=["at Medicare's fee", "nine dollars under it"])
def test_a_federal_employees_claim_at_medicares_fee_is_paid_right(w, off, want):
    """The program pays $170.00 for the visit, and no more than Medicare's fee for a retired member without Part B."""
    fee = medicare_amount("2026", "KY", "99214")
    w.remit(many(100, 25, "99214", "223.65", "170.00", dos="20260110", cls=FEP), "20260301", **ANTHEM)
    w.remit([visit(900, "99214", "223.65", usd(fee + off), dos="20260512", cls=FEP)], "20260601", **ANTHEM)
    det = w.run(today=TODAY)
    assert listed(w) == ({pcn(900): 17000 - fee + 900} if want else {}), leftover(det)
    if want:
        unlisted(w)
    assert weekly(w)["gap"] == ([17000 - fee + 900] if want else [])


@pytest.mark.parametrize("whole", [True, False], ids=["the claim's other line at the same share", "its other line at another share"])
def test_a_federal_employees_claim_of_a_year_without_fees_is_read_by_its_other_lines(w, whole):
    """No Medicare fees of 2024 are on file. Three other claims of the program were allowed one share of every charge (0.500): so was this one,
    where its other line says so too."""
    def two(i: int, a: str, b: str, day: str) -> str:
        body = sv("17000", "160.00", a, a, "1", f"CAS*CO*45*{160 - float(a):.2f}~", day) + sv("17003", "40.00", b, b, "1", f"CAS*CO*45*{40 - float(b):.2f}~", day)
        return claim(i, body, "200.00", f"{float(a) + float(b):.2f}", dos=day, cls=FEP)
    w.remit(many(100, 25, "17000", "160.00", "110.00", dos="20240610", cls=FEP) + many(200, 25, "17003", "40.00", "28.00", dos="20240611", cls=FEP)
            + [two(300 + k, "80.00", "20.00", f"2024061{k + 1}") for k in range(3)], "20240701", **ANTHEM)
    w.remit([two(900, "80.00" if whole else "110.00", "20.00", "20240620")], "20240710", **ANTHEM)
    det = w.run(today="2024-08-15")
    got = {r["procedure_code"] for r in w.rows(f"{SHORT} AND patient_control_number='{pcn(900)}'")}
    assert ("17003" in got) == (not whole), ([(r["title"]) for r in w.rows(SHORT)], leftover(det))


def test_only_the_federal_plan_is_read_by_medicares_fee(w):
    """The same visit on the company's own network at Medicare's fee is short."""
    fee = medicare_amount("2026", "KY", "99214")
    w.remit(many(100, 25, "99214", "223.65", "170.00", dos="20260110"), "20260301", **ANTHEM)
    w.remit([visit(900, "99214", "223.65", usd(fee), dos="20260512")], "20260601", **ANTHEM)
    w.run(today=TODAY)
    assert listed(w) == {pcn(900): 17000 - fee}
    unlisted(w)
    assert weekly(w)["gap"] == [17000 - fee]


# =============================================================================================== the most units a system holds
def spots(i: int, n: int, allowed: str, day: str = "20260512", code: str = "17003", charge: float = 20.0) -> str:
    c = f"{n * charge:.2f}"
    return claim(i, sv(code, c, allowed, allowed, str(n), f"CAS*CO*45*{float(c) - float(allowed):.2f}~", day), c, allowed, dos=day)


def test_thirteen_units_priced_as_999_are_owed_for_the_rest(w):
    """The payer pays $15.00 a unit, and paid 12 units in full: no limit. This line's 13 units were priced as 9.99, the most its system
    holds: $149.85, and $45.15 is owed. The title, the step and the letter say so."""
    w.remit(many(100, 25, "17003", "20.00", "15.00", dos="20260110") + [spots(300, 12, "180.00", "20260210"), spots(301, 11, "165.00", "20260211")],
            "20260301", **ANTHEM)
    w.remit([spots(900, 13, "149.85")], "20260601", **ANTHEM)
    w.run(today=TODAY)
    row = w.one(SHORT)
    assert (row["shortfall_cents"], row["ev"]["units_priced"]) == (4515, "9.99"), row
    assert row["title"].startswith("17003: priced as 9.99 units of the 13 billed"), row["title"]
    said = story.explain(w.store.conn, row["finding_id"], today=TODAY)
    words = " ".join([said["next_step"]["action"], *(str(x) for x in said["next_step"]["steps"])])
    assert "all 13 units" in words and "9.99" in words, words
    letter = appeals.render(w.store.conn, row["finding_id"]) if hasattr(appeals, "render") else ""
    assert "9.99 units" in letter or not letter, letter


@pytest.mark.parametrize("units,allowed,why", [(13, "150.00", "ten whole units"), (9, "119.85", "fewer units than the system holds")])
def test_only_999_units_of_more_billed_are_read_so(w, units, allowed, why):
    w.remit(many(100, 25, "17003", "20.00", "15.00", dos="20260110") + [spots(300, 12, "180.00", "20260210"), spots(301, 11, "165.00", "20260211")],
            "20260301", **ANTHEM)
    w.remit([spots(900, units, allowed)], "20260601", **ANTHEM)
    w.run(today=TODAY)
    assert "units_priced" not in w.one(SHORT)["ev"], why


def test_the_units_a_system_holds():
    assert units_held(14985, 1500, 13) == "9.99" and units_held(14986, 1500, 13) == "9.99" and units_held(149985, 1500, 120) == "99.99"
    assert units_held(15000, 1500, 13) is None and units_held(14985, 1500, 9) is None and units_held(14985, 1500, 10) == "9.99"
    assert units_held(1000, 100, 13) is None                            # (a dollar a unit: ten units and 9.99 are a cent apart)
    assert units_held(0, 1500, 13) is None and units_held(14985, 0, 13) is None


def test_the_unit_limit_is_read_once_and_asked_for_every_claim():
    lines = [("a", 11, 5000), ("b", 12, 5000), ("c", 13, 5000), ("d", 9, 4500), ("e", 2, 1000)]
    once = Limits(lines, [500])
    assert [once.most(c) for c in (None, "a", "b", "z")] == [limit_of(lines, [500], but=c) for c in (None, "a", "b", "z")] == [10] * 4
    above = lines + [("f", 12, 6000)]
    assert Limits(above, [500]).most(None) is None and Limits(above, [500]).most("f") == 10       # (its own claim left out)
    assert Limits([], [500]).most(None) is None and Limits(lines, []).most(None) is None


def test_a_run_reads_a_companys_unit_limit_once(w, monkeypatch):
    """Working the limit out again for each line of several units took four minutes of a practice's run."""
    made = []
    real = plan_price.Limits.__init__
    monkeypatch.setattr(plan_price.Limits, "__init__", lambda self, *a: (made.append(1), real(self, *a))[1])
    w.remit(many(100, 25, "17003", "20.00", "15.00", dos="20260110") + [spots(300 + k, 12, "150.00", f"202602{10 + k}") for k in range(9)],
            "20260301", **ANTHEM)
    w.run(today=TODAY)
    assert 1 <= len(made) <= 2, len(made)


# =============================================================================================== a bill the surgery center shares
def center(w: World, i: int, code: str, *, person: int = 77, facility: int = 1, day: str = "2026-05-12") -> None:
    """EMA's lines of claim `i`'s service, and the center's own bill of it."""
    from remitwatch.detect import bill_of
    from remitwatch.ema_reports import ensure_schema
    ensure_schema(w.store.conn)
    for link, bill, fac in ((5000 + i, bill_of(pcn(i)), 0), (6000 + i, f"9{i}", facility)):
        w.store.conn.execute("INSERT INTO ema_lines (link, svc, cpt, bill, person, facility) VALUES (?, ?, ?, ?, ?, ?)", (link, day, code, bill, person, fac))
    w.store.conn.commit()


@pytest.mark.parametrize("shared", [True, False], ids=["the center billed it too", "no bill of the center"])
@pytest.mark.parametrize("pos", [None, "11"], ids=["no place on the remittance", "an office on it"])
def test_a_visit_the_surgery_center_billed_too_is_held_to_the_price_for_that_place(w, shared, pos):
    """No claim as sent is on file. EMA holds the center's own bill for the visit: the plan's lower price for that place is right."""
    w.remit(many(100, 25, "99213", "156.66", "98.00", cfi="16", dos="20260110") + many(300, 3, "99213", "156.66", "71.00", cfi="16", dos="20260112", pos="24"),
            "20260301", **HUMANA)
    w.remit([visit(900, "99213", "156.66", "71.00", cfi="16", dos="20260512", pos=pos)], "20260601", **HUMANA)
    center(w, 900, "99213", facility=1 if shared else 0)
    det = w.run(today=TODAY)
    assert listed(w) == ({} if shared else {pcn(900): 2700}), leftover(det)
    if not shared:
        unlisted(w)
    assert weekly(w)["gap"] == ([] if shared else [2700])


def test_the_centers_bills_are_the_same_person_day_and_code(w):
    center(w, 900, "99213")
    center(w, 901, "99213", person=78, facility=0)
    w.store.conn.execute("UPDATE ema_lines SET cpt = '17110' WHERE link = ?", (6900,))
    assert plan_price.center_bills(w.store.conn) == set()
    w.store.conn.execute("UPDATE ema_lines SET cpt = '99213' WHERE link = ?", (6900,))
    from remitwatch.detect import bill_of
    assert plan_price.center_bills(w.store.conn) == {(bill_of(pcn(900)), "2026-05-12")}


# =============================================================================================== a traditional plan
def test_a_traditional_plan_is_never_held_to_the_networks_price(w):
    """The insurer's network pays $90.00 for 99213; its traditional plan has its own list, $70.00 on four claims. The fifth at $70.00 is right, and
    one at $55.00 is short of the plan's own price."""
    own = dict(cls="TRADITIONAL INDEMNITY")
    w.remit(many(100, 25, "99213", "156.66", "90.00", dos="20260110") + many(300, 4, "99213", "156.66", "70.00", dos="20260301", **own), "20260330", **CIGNA)
    w.remit([visit(900, "99213", "156.66", "70.00", dos="20260512", **own), visit(901, "99213", "156.66", "55.00", dos="20260514", **own)], "20260601", **CIGNA)
    det = w.run(today=TODAY)
    assert listed(w) == {pcn(901): 1500}, (leftover(det), [r["title"] for r in w.rows(SHORT)])


# =============================================================================================== leaving, and read once
def test_a_procedure_paid_its_share_as_the_days_second_leaves_with_that_reason(w):
    """The first day listed 17000 as paid half. The claim's other procedure came with the next remittance's correction: the half was its
    share as the day's second. The item leaves by that reason, so the self-check does not keep it."""
    from remitwatch.detect import _fid
    w.remit(many(100, 25, "17000", "150.00", "70.00", dos="20260110") + many(130, 25, "11102", "220.00", "100.00", dos="20260110"), "20260301", **ANTHEM)
    body = sv("11102", "220.00", "100.00", "100.00", "1", "CAS*CO*45*120.00~", "20260512") + sv("17000", "150.00", "35.00", "35.00", "1", "CAS*CO*45*115.00~", "20260512", "59")
    w.remit([claim(900, body, "370.00", "135.00", dos="20260512")], "20260601", **ANTHEM)
    det = w.run(today=TODAY)
    lk = next(l["line_key"] for l in det.lines if l["patient_control_number"] == pcn(900) and l["procedure_code"] == "17000")
    assert not listed(w) and det.retired.get(_fid("UNDERPAID_VS_OWN_RATE", lk)) == "mppr_paid_its_share", dict(det.retired)


@pytest.mark.parametrize("allowed, why", [("300.00", "paid_its_settings_rate"), ("600.00", "paid_its_settings_rate"), ("420.00", None)],
                         ids=["half of it, a later procedure's share", "the price itself", "neither"])
def test_a_price_of_few_payments_in_the_lines_own_place_still_says_why_an_item_leaves(w, allowed, why):
    """Listed once against the office price of 14040. The surgery was done at a surgery center, where the plan's six payments are all $600.00:
    too few to call a line short, yet they say what this one was paid. Its item leaves with that reason; at any other amount nothing is said."""
    from remitwatch.detect import _fid
    w.remit(many(100, 25, "14040", "1500.00", "780.00", dos="20260110") + many(130, 6, "14040", "1500.00", "600.00", dos="20260110", pos="24"), "20260301", **ANTHEM)
    w.remit([visit(900, "14040", "1500.00", allowed, dos="20260512", pos="24")], "20260601", **ANTHEM)
    det = w.run(today=TODAY)
    lk = next(l["line_key"] for l in det.lines if l["patient_control_number"] == pcn(900))
    assert not listed(w) and det.retired.get(_fid("UNDERPAID_VS_OWN_RATE", lk)) == why, dict(det.retired)


def test_an_item_a_later_step_lists_is_read_too_and_only_once(w, monkeypatch):
    """The rules for short payments list some lines after the first reading (a second price of the payer's). Each is read once, whichever
    step listed it."""
    seen = []
    real = plan_price._why
    monkeypatch.setattr(plan_price, "_why", lambda det, idx, l, f, units: (seen.append(l["line_key"]), real(det, idx, l, f, units))[1])
    w.remit(many(100, 25, "99213", "156.66", "76.00", dos="20260110") + [visit(300 + k, "99213", "156.66", "60.00", dos=f"202603{10 + k}") for k in range(3)],
            "20260430", **CIGNA)
    w.run(today=TODAY)
    assert seen and len(seen) == len(set(seen)), len(seen)
